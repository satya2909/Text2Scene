"""Local, authenticated SceneCheck RPC. Only the timer callback accesses Blender."""

from concurrent.futures import Future, TimeoutError
import base64
from dataclasses import replace
import hmac
from ipaddress import IPv4Address
import json
from queue import Empty, Full, Queue
import secrets
import socket
from socketserver import StreamRequestHandler, TCPServer, ThreadingMixIn
import threading
import tempfile
import re
import math
import hashlib
from pathlib import Path
from datetime import datetime, timezone, timedelta

from .contracts import SCHEMA_VERSION, report_to_json
from . import audit_job, consent, preview
from .edit_plan import parse_edit_plan


MAX_REQUEST = 64 * 1024
MAX_RESPONSE = 16 * 1024 * 1024
RPC_TIMEOUT = 120


def _error(code):
    return {"schema_version": SCHEMA_VERSION, "error": code}


def _result(value):
    return {"schema_version": SCHEMA_VERSION, "result": value}


class _Request(StreamRequestHandler):
    timeout = 5

    def handle(self):
        try:
            line = self.rfile.readline(MAX_REQUEST + 1)
            if len(line) > MAX_REQUEST or not line.endswith(b"\n"):
                response = _error("invalid_request")
            else:
                response = self.server.bridge.submit(json.loads(line))
            encoded = json.dumps(response, allow_nan=False).encode()
            if len(encoded) >= MAX_RESPONSE:
                encoded = json.dumps(_error("response_too_large")).encode()
            self.wfile.write(encoded + b"\n")
        except (ValueError, RecursionError):
            self.wfile.write(json.dumps(_error("invalid_request")).encode() + b"\n")
        except OSError:
            pass


class _Server(ThreadingMixIn, TCPServer):
    # ThreadingMixIn joins non-daemon handlers in server_close().
    def __init__(self, address, handler):
        super().__init__(address, handler)
        self.slots = threading.BoundedSemaphore(4)
        self.clients = set()
        self.clients_lock = threading.Lock()

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        with self.clients_lock:
            self.clients.add(request)
        try:
            super().process_request(request, client_address)
        except Exception:
            self._release_client(request)
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._release_client(request)

    def _release_client(self, request):
        with self.clients_lock:
            self.clients.discard(request)
        self.slots.release()

    def disconnect_clients(self):
        with self.clients_lock:
            for client in self.clients:
                try:
                    client.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass  # The handler already closed its socket.


class BridgeHandle:
    def __init__(self, server):
        self.server = server
        self.port = server.server_address[1]
        self.token = secrets.token_urlsafe(32)
        self.pending = Queue(maxsize=4)
        self.closed = threading.Event()
        self.queue_lock = threading.Lock()
        self._grant_generation = 0
        self._scene_uid = None
        self._grant = None
        self._audit_allowed = False
        self._report = None
        self._audit_reply = None
        self._asset_search_subject = None
        self._asset_download_job = None
        self._asset_download_root = None
        self._download_ticket = None
        self._generated_downloads = {}
        self._generation_offer = None
        self._asset_offer = None
        self._registered_assets = {}

    def allow_next_audit(self):
        """Grant one hosted analysis run for the current scene."""
        return self.begin_run("hosted", [])

    def begin_run(self, mode, allowed_media):
        import bpy

        self.revoke()
        grant = consent.begin_run(mode, allowed_media)
        self._replace_grant(bpy.context.scene.session_uid, grant)
        return grant

    def current_grant(self, scene_uid):
        return self._grant if scene_uid == self._scene_uid else None

    def authorize_asset_search(self, subject):
        """Blender UI grants one exact public search query for this scene/run."""
        import bpy
        if (self.current_grant(bpy.context.scene.session_uid) is None
                or not isinstance(subject, str) or not 0 < len(subject.strip()) <= 100):
            raise ValueError("Start a run and enter a search subject")
        with self.queue_lock:
            self._asset_search_subject = subject.strip().lower()

    def current_generation_offer(self, scene_uid):
        return self._generation_offer if self.current_grant(scene_uid) is not None else None

    def authorize_generation(self, max_cost, run_budget, expected_digest):
        """Called only by the Blender operator after showing Meshy and its cost."""
        import bpy
        grant = self.current_grant(bpy.context.scene.session_uid)
        offer = self.current_generation_offer(bpy.context.scene.session_uid)
        if grant is None or offer is None or datetime.now(timezone.utc) >= offer["expires_at"]:
            raise ValueError("Estimate this asset first in the connected assistant")
        if expected_digest != offer["digest"]:
            raise ValueError("The staged asset estimate changed; review it again")
        if max_cost < offer["estimate"].amount:
            raise ValueError("Maximum cost is below the current estimate")
        return consent.approve_generation(grant.run_id, offer["digest"], max_cost,
                                          offer["estimate"].unit, run_budget=run_budget)

    def authorize_asset_download(self, job_id):
        import bpy
        if self.current_grant(bpy.context.scene.session_uid) is None or not job_id:
            raise ValueError("Start a run and enter a job ID")
        self._asset_download_job = job_id
        grant = self.current_grant(bpy.context.scene.session_uid)
        root = Path(tempfile.gettempdir()) / "scenecheck-assets" / grant.run_id
        root.mkdir(parents=True, exist_ok=True)
        self._asset_download_root = root

    def current_asset_offer(self, scene_uid):
        return self._asset_offer if self.current_grant(scene_uid) is not None else None

    def current_generated_download(self, scene_uid, job_id):
        return self._generated_downloads.get(job_id) if self.current_grant(scene_uid) is not None else None

    def approve_asset_registration(self):
        """Called from the visible Blender dialog after the creator reviews the offer."""
        import bpy
        from .asset_import import AssetLimits, validate_asset_file
        from .providers.meshy import AssetFile
        from .asset_contracts import AssetSpec
        from . import consent
        import hashlib
        import shutil
        from .asset_transfer import checked_run_directory
        grant = self.current_grant(bpy.context.scene.session_uid)
        offer = self.current_asset_offer(bpy.context.scene.session_uid)
        if grant is None or grant.mode != "hosted" or offer is None:
            raise ValueError("No asset registration is staged for this run")
        if offer["asset_id"] in self._registered_assets:
            raise ValueError("Asset ID already registered")
        source = Path(offer["path"])
        if not source.is_file() or source.is_symlink() or source.suffix.lower() not in {".glb", ".gltf"}:
            raise ValueError("Choose an existing GLB or glTF file")
        root = Path(tempfile.gettempdir()) / "scenecheck-assets" / grant.run_id
        root.mkdir(parents=True, exist_ok=True)
        checked_run_directory(root, root)
        # Validate source and its local dependencies before copying into the run.
        source_limits = AssetLimits(source.parent.resolve())
        checked = validate_asset_file(source, source_limits)
        if not checked.valid:
            raise ValueError(checked.reason)
        verified = None
        if offer["provider"] == "Meshy":
            verified = self._generated_downloads.get(offer["source_id"])
            if (verified is None or source.resolve() != verified.path.resolve()
                    or checked.sha256 != verified.sha256):
                raise ValueError("Meshy file does not match the approved download")
        folder = checked_run_directory(root, root / "registered" / offer["asset_id"])
        if folder.exists():
            raise ValueError("Asset ID already staged")
        folder.mkdir(parents=True)
        try:
            remaining = 64 * 1024 * 1024
            def copy_checked(original, target, expected):
                nonlocal remaining
                digest = hashlib.sha256()
                with original.open("rb") as reader, target.open("xb") as writer:
                    while chunk := reader.read(min(1024 * 1024, remaining + 1)):
                        remaining -= len(chunk)
                        if remaining < 0:
                            raise ValueError("Asset exceeded registration byte limit")
                        digest.update(chunk)
                        writer.write(chunk)
                if digest.hexdigest() != expected:
                    raise ValueError("Asset changed during registration")
            destination = folder / ("asset" + source.suffix.lower())
            copy_checked(source, destination, checked.sha256)
            for relative, expected in checked.dependencies:
                original = source.parent / relative
                target = folder / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                copy_checked(original, target, expected)
            staged = validate_asset_file(destination, AssetLimits(folder))
            if not staged.valid or staged.sha256 != checked.sha256:
                raise ValueError("Staged asset failed validation")
            spec = AssetSpec(**offer["spec"])
            review = consent.approve_asset_rights(grant.run_id, checked.sha256,
                                                  spec.intended_use or "", offer["usage_terms"],
                                                  offer["attribution"])
            asset = AssetFile(destination, checked.sha256, offer["provider"],
                              offer["asset_id"], "", offer["usage_terms"], 0, None,
                              "credits", source.suffix.lower()[1:], offer["source_id"], offer["source_url"])
            if verified is not None:
                asset = replace(verified, path=destination, job_id=offer["asset_id"],
                                usage_terms=offer["usage_terms"], source_id=verified.job_id,
                                source_url="")
            self._registered_assets[offer["asset_id"]] = (asset, spec, AssetLimits(folder), review)
            self._asset_offer = None
            return {"asset_id": offer["asset_id"], "sha256": checked.sha256, "run_id": grant.run_id}
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise

    def share_preview(self, run_id, index):
        """Only called after the user reviews the listed images in Blender."""
        import bpy
        run = preview.current()
        grant = self.current_grant(bpy.context.scene.session_uid)
        if (run is None or run.run_id != run_id or run.status != "complete"
                or type(index) is not int or not 0 <= index < len(run.variations)):
            raise ValueError("Reviewed preview expired")
        with self.queue_lock:
            self._grant = consent.share_reviewed_frames(grant, run.variations[index]["images"])
            self._grant_generation += 1
        return self._grant

    def revoke(self, *_):
        if self._audit_reply is not None:
            self._audit_reply.set_result(_error("consent_required"))
            self._audit_reply = None
        audit_job.discard()
        preview.discard()
        consent.end_run()
        self._replace_grant(None, None)

    def _replace_grant(self, scene_uid, grant):
        with self.queue_lock:
            self._grant_generation += 1
            self._scene_uid = scene_uid
            self._grant = grant
            self._audit_allowed = grant is not None and grant.mode == "hosted"
            self._report = None
            self._asset_search_subject = None
            self._asset_download_job = None
            self._asset_download_root = None
            self._download_ticket = None
            self._generated_downloads = {}
            self._generation_offer = None
            self._asset_offer = None
            self._registered_assets = {}

    def submit(self, request):
        if not isinstance(request, dict):
            return _error("invalid_request")
        token = request.get("token")
        if not isinstance(token, str) or not token.isascii() or not hmac.compare_digest(token, self.token):
            return _error("unauthorized")
        version = request.get("schema_version")
        if type(version) is not int or version != SCHEMA_VERSION:
            return _error("unsupported_schema")
        operation = request.get("operation")
        if operation not in ("get_status", "audit_scene", "get_report", "get_media",
                              "preview_variations", "get_progress", "cancel_operation",
                              "consume_asset_search", "stage_generation", "consume_generation",
                              "consume_asset_download", "bind_generation_job", "reconcile_generation",
                              "stage_asset", "registered_assets", "record_generated_download"):
            return _error("unknown_operation")
        args = request.get("arguments")
        if not isinstance(args, dict):
            return _error("invalid_arguments")
        future = Future()
        try:
            with self.queue_lock:
                if self.closed.is_set():
                    return _error("bridge_closed")
                self.pending.put_nowait((operation, args, self._grant_generation, future))
            return future.result(timeout=RPC_TIMEOUT)
        except Full:
            return _error("busy")
        except TimeoutError:
            future.cancel()
            return _error("timeout")

    def dispatch_pending(self):
        """Process at most one request per main-loop turn."""
        if threading.current_thread() is not threading.main_thread():
            raise RuntimeError("Blender dispatch requires the main thread")
        if self.closed.is_set():
            return None
        if self._audit_reply is not None:
            audit_job.poll()
            job = audit_job.current()
            if job is None or job.status != "running":
                if job and job.status == "complete" and consent.authorize_report(self._grant, job.report):
                    self._report = job.report
                    response = {**_result(json.loads(report_to_json(job.report))),
                                "allowed_media": self._grant.allowed_media}
                else:
                    response = _error("audit_" + job.status if job else "consent_required")
                self._audit_reply.set_result(response)
                self._audit_reply = None
        try:
            operation, args, generation, future = self.pending.get_nowait()
        except Empty:
            return .05
        if future.set_running_or_notify_cancel():
            try:
                if operation != "get_status" and generation != self._grant_generation:
                    response = _error("consent_required")
                else:
                    response = self._dispatch(operation, args)
            except Exception:
                response = _error("blender_operation_failed")
            if isinstance(response, audit_job.AuditJob):
                self._audit_reply = future
            else:
                future.set_result(response)
        return .01

    def _dispatch(self, operation, args):
        import bpy

        if operation == "get_status":
            return _result({"ready": True}) if not args else _error("invalid_arguments")
        grant = self.current_grant(bpy.context.scene.session_uid)
        if grant is None:
            return _error("consent_required")
        if operation == "stage_asset":
            if grant.mode != "hosted" or set(args) != {"run_id", "asset_id", "path", "provider", "source_id",
                                                     "source_url", "usage_terms", "attribution", "spec"}:
                return _error("invalid_arguments")
            if args["run_id"] != grant.run_id:
                return _error("consent_required")
            asset_id, path = args["asset_id"], args["path"]
            if (type(asset_id) is not str or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", asset_id)
                    or asset_id in self._registered_assets or type(path) is not str or len(path) > 1024
                    or not Path(path).is_absolute() or Path(path).suffix.lower() not in {".glb", ".gltf"}
                    or any(type(args[key]) is not str or len(args[key]) > 2000 for key in
                           ("provider", "source_id", "source_url", "usage_terms", "attribution"))
                    or not all(args[key].strip() for key in ("provider", "source_id", "usage_terms"))):
                return _error("invalid_arguments")
            from .asset_contracts import AssetSpec
            try:
                spec = AssetSpec(**args["spec"])
                if not spec.intended_use or not spec.intended_use.strip():
                    raise ValueError("Intended use required")
            except (TypeError, ValueError, AttributeError):
                return _error("invalid_arguments")
            if args["provider"].strip().lower() == "meshy":
                verified = self._generated_downloads.get(args["source_id"])
                if (args["provider"] != "Meshy" or verified is None
                        or Path(path) != verified.path or args["source_url"]):
                    return _error("download_record_invalid")
            self._asset_offer = dict(args)
            return _result({"run_id": grant.run_id, "asset_id": asset_id,
                            "approval": "Review and approve this local file and its terms in Blender"})
        if operation == "registered_assets":
            if set(args) != {"run_id"} or args["run_id"] != grant.run_id or grant.mode != "hosted":
                return _error("consent_required")
            return _result([{"asset_id": key, "sha256": item[0].sha256, "path": str(item[0].path),
                             "provider": item[0].provider, "source_id": item[0].source_id or item[0].job_id}
                            for key, item in self._registered_assets.items()])
        if operation == "consume_asset_search":
            if (set(args) != {"subject"} or not isinstance(args["subject"], str)
                    or args["subject"].strip().lower() != self._asset_search_subject):
                return _error("consent_required")
            self._asset_search_subject = None
            return _result({"run_id": grant.run_id, "provider": "Poly Haven"})
        if operation == "stage_generation":
            from .asset_contracts import AssetSpec
            from .providers.meshy import MeshyProvider, spec_digest
            from dataclasses import asdict
            if set(args) != {"spec"} or not isinstance(args["spec"], dict):
                return _error("invalid_arguments")
            try:
                spec = AssetSpec(**args["spec"])
                estimate = MeshyProvider(request=lambda *_: None).estimate_generation(spec)
            except (TypeError, ValueError):
                return _error("invalid_arguments")
            self._generation_offer = {"spec": spec, "estimate": estimate,
                                      "digest": spec_digest(spec),
                                      "expires_at": datetime.now(timezone.utc) + timedelta(minutes=5)}
            return _result({"run_id": grant.run_id, "spec": asdict(spec),
                            "estimate": asdict(estimate), "spec_digest": spec_digest(spec),
                            "budget": consent.generation_budget()})
        if operation == "consume_generation":
            from dataclasses import asdict
            if set(args) != {"digest", "amount", "unit"} or args["unit"] != "credits":
                return _error("invalid_arguments")
            try:
                approved = consent.release_generation(grant.run_id, args["digest"], args["amount"], args["unit"])
            except (TypeError, ValueError):
                return _error("generation_approval_required")
            value = asdict(approved)
            value["expires_at"] = approved.expires_at.isoformat()
            return _result(value)
        if operation == "consume_asset_download":
            if set(args) != {"job_id"} or args["job_id"] != self._asset_download_job:
                return _error("download_approval_required")
            self._asset_download_job = None
            from .asset_transfer import checked_run_directory
            try:
                directory = checked_run_directory(self._asset_download_root, self._asset_download_root / "assets")
            except ValueError:
                return _error("download_directory_invalid")
            self._asset_download_root = None
            ticket = secrets.token_urlsafe(24)
            self._download_ticket = {"nonce": ticket, "run_id": grant.run_id,
                                     "job_id": args["job_id"], "directory": directory}
            return _result({"job_id": args["job_id"], "run_id": grant.run_id,
                            "run_root": str(directory.parent), "directory": str(directory),
                            "download_nonce": ticket})
        if operation == "record_generated_download":
            from .providers.meshy import AssetFile
            from .asset_transfer import checked_run_directory
            ticket = self._download_ticket
            if (set(args) != {"download_nonce", "asset"} or ticket is None
                    or args["download_nonce"] != ticket["nonce"] or ticket["run_id"] != grant.run_id
                    or type(args["asset"]) is not dict):
                return _error("download_record_invalid")
            try:
                record = dict(args["asset"])
                record["path"] = Path(record["path"])
                asset = AssetFile(**record)
                expected = ticket["directory"] / (ticket["job_id"] + ".glb")
                checked_run_directory(ticket["directory"].parent, ticket["directory"])
                if (asset.provider != "Meshy" or asset.job_id != ticket["job_id"]
                        or asset.path != expected or asset.path.is_symlink() or not asset.path.is_file()
                        or asset.source_id or asset.source_url
                        or asset.format != "glb" or not re.fullmatch(r"[0-9a-f]{64}", asset.sha256)
                        or type(asset.prompt) is not str or not 0 < len(asset.prompt) <= 800
                        or type(asset.estimated_cost) not in (int, float)
                        or not math.isfinite(asset.estimated_cost) or asset.estimated_cost < 0
                        or (asset.actual_cost is not None and
                            (type(asset.actual_cost) not in (int, float) or
                             not math.isfinite(asset.actual_cost) or asset.actual_cost < 0))
                        or asset.unit != "credits" or asset.path.stat().st_size > 64 * 1024 * 1024):
                    return _error("download_record_invalid")
                digest = hashlib.sha256()
                with asset.path.open("rb") as stream:
                    while chunk := stream.read(1024 * 1024):
                        digest.update(chunk)
                if digest.hexdigest() != asset.sha256:
                    return _error("download_record_invalid")
            except (KeyError, TypeError, ValueError, OSError):
                return _error("download_record_invalid")
            self._generated_downloads[asset.job_id] = asset
            self._download_ticket = None
            return _result({"run_id": grant.run_id, "job_id": asset.job_id,
                            "sha256": asset.sha256, "path": str(asset.path)})
        if operation == "bind_generation_job":
            if set(args) != {"nonce", "job_id"}:
                return _error("invalid_arguments")
            try:
                consent.bind_generation_job(args["nonce"], args["job_id"])
            except (TypeError, ValueError):
                return _error("unknown_generation_reservation")
            return _result(consent.generation_budget())
        if operation == "reconcile_generation":
            if set(args) != {"job_id", "actual_cost"}:
                return _error("invalid_arguments")
            try:
                consent.reconcile_generation(args["job_id"], args["actual_cost"])
            except (TypeError, ValueError):
                return _error("unknown_generation_charge")
            return _result(consent.generation_budget())
        if grant.mode != "hosted":
            return _error("consent_required")
        if operation in ("preview_variations", "get_progress", "cancel_operation"):
            if args.get("run_id") != grant.run_id and not (operation in ("get_progress", "cancel_operation")
                    and args.get("run_id") == "" and audit_job.current() is not None):
                return _error("consent_required")
            if operation == "preview_variations":
                if audit_job.current() and audit_job.current().status == "running":
                    return _error("audit_running")
                if (set(args) not in ({"run_id", "plans", "frames", "asset_ids"},
                                      {"run_id", "plans", "frames"}) or type(args["plans"]) is not list
                        or not 1 <= len(args["plans"]) <= 2 or type(args["frames"]) is not list):
                    return _error("invalid_arguments")
                try:
                    plans = [parse_edit_plan(plan) for plan in args["plans"]]
                    ids = args.get("asset_ids", [])
                    if (type(ids) is not list or len(ids) > 4
                            or any(type(asset_id) is not str or asset_id not in self._registered_assets
                                   for asset_id in ids) or len(ids) != len(set(ids))):
                        return _error("invalid_or_unavailable_preview")
                    used = {action.target for plan in plans for action in plan.actions
                            if action.type == "asset_placement"}
                    if used != set(ids):
                        return _error("invalid_or_unavailable_preview")
                    assets = {asset_id: self._registered_assets[asset_id] for asset_id in ids}
                    run = preview.preview_variations(plans, args["frames"], preview.PreviewBudget(), assets)
                except ValueError:
                    return _error("invalid_or_unavailable_preview")
                return _result(preview.progress(run))
            if set(args) != {"run_id"}:
                return _error("invalid_arguments")
            job = audit_job.current()
            if job and (job.status == "running" or preview.current() is None):
                if operation == "cancel_operation":
                    if job.status != "running":
                        return _error("no_running_operation")
                    audit_job.cancel(job.run_id)
                return _result(audit_job.progress(job))
            run = preview.current()
            if run is None:
                return _error("no_operation")
            if operation == "cancel_operation":
                if run.status != "running":
                    return _error("no_running_operation")
                preview.cancel(run.run_id)
            return _result({**preview.progress(run), "allowed_media": grant.allowed_media})
        if operation == "get_media":
            if set(args) != {"run_id", "name"} or not all(isinstance(v, str) for v in args.values()):
                return _error("invalid_arguments")
            media = consent.read_media(grant, args["run_id"], args["name"])
            if media is None:
                return _error("consent_required")
            mime, data = media
            return _result({"mime_type": mime, "data": base64.b64encode(data).decode("ascii")})
        if operation == "get_report":
            if set(args) != {"run_id"} or not isinstance(args["run_id"], str):
                return _error("invalid_arguments")
            if (self._report is None or self._report.run_id != args["run_id"]
                    or not consent.authorize_report(grant, self._report)):
                return _error("consent_required")
            return _result(json.loads(report_to_json(self._report)))
        if not self._audit_allowed:
            return _error("consent_required")
        names, limit = args.get("subject_names"), args.get("frame_limit")
        if (set(args) != {"subject_names", "frame_limit"} or not isinstance(names, list)
                or len(names) > 64 or not all(isinstance(n, str) and 0 < len(n) <= 1024 for n in names)
                or type(limit) is not int or not 1 <= limit <= 16):
            return _error("invalid_arguments")
        self._audit_allowed = False
        return audit_job.start(bpy.context.scene, names, limit, None, grant)


def start_bridge(host: str = "127.0.0.1", port: int = 0) -> BridgeHandle:
    import bpy

    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError("Start the bridge on Blender's main thread")
    address = IPv4Address(host)
    if not address.is_loopback:
        raise ValueError("A loopback address is required")
    server = _Server((str(address), port), _Request)
    handle = BridgeHandle(server)
    server.bridge = handle
    handle.timer = handle.dispatch_pending

    def before_load(*_):
        handle.revoke()

    handle.before_load = bpy.app.handlers.persistent(before_load)
    bpy.app.handlers.load_pre.append(handle.before_load)
    bpy.app.timers.register(handle.timer, persistent=True)
    handle.thread = threading.Thread(target=server.serve_forever, args=(.05,), daemon=True)
    handle.thread.start()
    return handle


def stop_bridge(handle: BridgeHandle) -> None:
    import bpy

    if handle.closed.is_set():
        return
    with handle.queue_lock:
        handle.closed.set()
    handle.revoke()
    if bpy.app.timers.is_registered(handle.timer):
        bpy.app.timers.unregister(handle.timer)
    if handle.before_load in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(handle.before_load)
    handle.server.shutdown()
    handle.thread.join()
    handle.server.disconnect_clients()
    while True:
        try:
            _, _, _, future = handle.pending.get_nowait()
        except Empty:
            break
        if future.set_running_or_notify_cancel():
            future.set_result(_error("bridge_closed"))
    handle.server.server_close()
