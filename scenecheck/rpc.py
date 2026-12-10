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

from .contracts import SCHEMA_VERSION, report_to_json
from . import consent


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

    def allow_next_audit(self):
        """Grant one audit of the current scene and subsequent access to that report."""
        return self.begin_run("hosted", [])

    def begin_run(self, mode, allowed_media):
        import bpy

        self.revoke()
        grant = consent.begin_run(mode, allowed_media)
        self._replace_grant(bpy.context.scene.session_uid, grant)
        return grant

    def current_grant(self, scene_uid):
        return self._grant if scene_uid == self._scene_uid else None

    def revoke(self, *_):
        consent.end_run()
        self._replace_grant(None, None)

    def _replace_grant(self, scene_uid, grant):
        with self.queue_lock:
            self._grant_generation += 1
            self._scene_uid = scene_uid
            self._grant = grant
            self._audit_allowed = grant is not None and grant.mode == "hosted"
            self._report = None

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
        if operation not in ("get_status", "audit_scene", "get_report", "get_media"):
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
            future.set_result(response)
        return .01

    def _dispatch(self, operation, args):
        import bpy
        from .audit import run_audit

        if operation == "get_status":
            return _result({"ready": True}) if not args else _error("invalid_arguments")
        grant = self.current_grant(bpy.context.scene.session_uid)
        if grant is None or grant.mode != "hosted":
            return _error("consent_required")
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
        report = run_audit(bpy.context.scene, names, limit, None)
        self._report = replace(report, run_id=grant.run_id)
        if not consent.authorize_report(grant, self._report):
            return _error("consent_required")
        return {**_result(json.loads(report_to_json(self._report))), "allowed_media": grant.allowed_media}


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
