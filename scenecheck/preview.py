"""Manage one disposable Blender preview at a time, on Blender's main-loop timer."""
import atexit
from dataclasses import asdict, dataclass, field
import hashlib
import json
import os
import signal
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from types import MappingProxyType
from threading import Thread

from . import consent
from .artifact_audit import _inspect_frame
from .contracts import SCHEMA_VERSION
from .edit_plan import EditPlan, parse_edit_plan
from .frame_selection import select_frames


@dataclass(frozen=True)
class PreviewBudget:
    max_edge: int = 480
    samples: int = 4
    timeout_seconds: int = 180
    max_bytes: int = 1024 * 1024 * 1024

    def __post_init__(self):
        for name, low, high in (("max_edge", 16, 960), ("samples", 1, 32),
                                ("timeout_seconds", 1, 600), ("max_bytes", 1024, 2**31)):
            value = getattr(self, name)
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f"{name} must be an integer from {low} to {high}")


@dataclass
class PreviewRun:
    run_id: str
    root: Path
    frames: list[int]
    budget: PreviewBudget
    status: str = "running"
    error: str = ""
    cleaned: bool = False
    started: float = field(default_factory=time.monotonic)
    child: subprocess.Popen | None = None
    variations: list[dict] = field(default_factory=list)
    plans: list[dict] = field(default_factory=list)
    scene_uid: int = 0
    scene_name: str = ""
    render_paths: dict = field(default_factory=dict)
    binary: str = ""
    source_path: str = ""
    source_sha256: str | None = None
    snapshot_sha256: str = ""
    subjects: list[str] = field(default_factory=list)
    verification: dict | None = None
    assets: dict = field(default_factory=dict)
    asset_reviews: tuple = ()


@dataclass(frozen=True)
class SaveSnapshot:
    root: Path
    run_id: str
    scene_uid: int
    scene_name: str
    frames: tuple[int, ...]
    subjects: tuple[str, ...]
    binary: str
    variations: tuple
    source_path: str
    source_sha256: str | None


_run: PreviewRun | None = None


def digest_file(path):
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def plan_digest(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def require_new_output(path):
    if os.path.lexists(path):
        raise ValueError(f"Output already exists: {Path(path).name}")


def _kill_windows_tree(pid):
    import ctypes
    from ctypes import wintypes

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.OpenProcess.restype = wintypes.HANDLE
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    if snapshot == ctypes.c_void_p(-1).value:
        raise OSError(ctypes.get_last_error(), "Cannot enumerate worker descendants")
    children = {}
    entry = PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(entry)
    try:
        found = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while found:
            children.setdefault(entry.th32ParentProcessID, []).append(entry.th32ProcessID)
            found = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)

    def terminate(branch):
        for child in children.get(branch, []):
            terminate(child)
        handle = kernel.OpenProcess(1, False, branch)
        if handle:
            try:
                kernel.TerminateProcess(handle, 1)
            finally:
                kernel.CloseHandle(handle)
    terminate(pid)


def _cleanup(run):
    if run.child is not None:
        if run.child.poll() is None:
            if getattr(run.child, "_scenecheck_group", False) and os.name == "nt":
                _kill_windows_tree(run.child.pid)
            elif getattr(run.child, "_scenecheck_group", False):
                try:
                    os.killpg(run.child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if run.child.poll() is None:
                run.child.kill()
        run.child.wait(timeout=5)
        run.child = None
    if run.root.exists():
        shutil.rmtree(run.root)
    run.cleaned = True


def _stop(run, status, message):
    run.status, run.error = status, message
    try:
        _cleanup(run)
    except (OSError, subprocess.TimeoutExpired) as error:
        run.error += f"; cleanup incomplete: {error}"


def discard():
    global _run
    from . import save_job
    pending = save_job.discard()
    run = _run
    _run = None
    if run is None:
        return
    if pending:
        def cleanup_after_worker():
            pending.worker.join()
            _cleanup(run)
        Thread(target=cleanup_after_worker, name="SceneCheck preview cleanup", daemon=True).start()
    else:
        _cleanup(run)


def discard_run(run):
    """Clean one captured run, leaving any newer run alone."""
    global _run
    if run is not None:
        _cleanup(run)
        if _run is run:
            _run = None


atexit.register(discard)


def current():
    import bpy
    grant = consent.current_run()
    if (_run and grant and grant.run_id == _run.run_id and bpy.context.scene
            and _run.scene_uid == bpy.context.scene.session_uid):
        return _run
    return None


def cancel(run_id):
    run = current()
    if run is None or run.run_id != run_id or run.status != "running":
        raise ValueError("No matching running preview")
    _stop(run, "cancelled", "Cancelled by user")


def progress(run):
    # Counts only. Output paths, diagnostics and image bytes stay in Blender.
    count = len(run.variations) * len(run.frames)
    if run.status == "running":
        count += len(list(run.root.glob(f"v{len(run.variations)}-*.png")))
    return {"run_id": run.run_id, "status": run.status, "completed_frames": count,
            "total_frames": len(run.plans) * len(run.frames)}


def _launch(run):
    index = len(run.variations)
    request = run.root / f"request-{index}.json"
    data = {"schema_version": SCHEMA_VERSION, "index": index, "scene": run.scene_name, "render_paths": run.render_paths,
            "frames": run.frames, "plan": run.plans[index], "budget": asdict(run.budget), "source_path": run.source_path,
            "assets": run.assets}
    request.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")
    run.child = launch_worker(run.binary, request)


def launch_worker(binary, request):
    worker = Path(__file__).with_name("preview_worker.py").resolve()
    child = subprocess.Popen([binary, "-b", "--factory-startup", "--disable-autoexec",
                                  "-t", "2", "--python-exit-code", "1", "--python", str(worker),
                                  "--", str(request)], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=os.name != "nt",
                                 creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    child._scenecheck_group = True
    return child


def require_safe_snapshot():
    import bpy
    if bpy.app.handlers.save_pre:
        raise ValueError("Snapshot unavailable while live save_pre handlers are registered")


def poll_child(run):
    """Check the total wall-clock and storage limits, then collect a finished worker."""
    if run.status != "running":
        return
    try:
        if time.monotonic() - run.started >= run.budget.timeout_seconds:
            raise ValueError("Preview timeout")
        if sum(p.stat().st_size for p in run.root.rglob("*") if p.is_file()) > run.budget.max_bytes:
            raise ValueError("Preview storage limit exceeded")
        code = run.child.poll()
        if code is None:
            return
        run.child = None
        index = len(run.variations)
        if code:
            diagnostic = run.root / f"error-{index}.txt"
            reason = diagnostic.read_text(encoding="utf-8") if diagnostic.exists() else f"worker exit {code}"
            raise ValueError(reason)
        receipt = json.loads((run.root / f"result-{index}.json").read_text(encoding="utf-8"))
        if receipt["frames"] != run.frames or receipt["plan_digest"] != plan_digest(run.plans[index]):
            raise ValueError("Worker returned mismatched preview evidence")
        if index == 0:
            run.snapshot_sha256 = receipt["snapshot_sha256"]
            run.source_sha256 = receipt["source_sha256"]
        images = []
        for frame in run.frames:
            path = run.root / f"v{index}-{frame}.png"
            if issue := _inspect_frame(path):
                raise ValueError(f"Worker returned an invalid PNG: {issue}")
            images.append({"frame": frame, "path": str(path), "sha256": digest_file(path)})
        blend = run.root / f"v{index}.blend"
        run.variations.append({**receipt, "blend": str(blend), "blend_sha256": receipt["blend_sha256"],
                               "images": images})
        if len(run.variations) < len(run.plans):
            _launch(run)
        else:
            manifest = {"schema_version": SCHEMA_VERSION, "run_id": run.run_id,
                        "source_path": run.source_path, "source_sha256": run.source_sha256,
                        "snapshot_sha256": run.snapshot_sha256, "frames": run.frames,
                        "elapsed_seconds": time.monotonic() - run.started, "budget": asdict(run.budget),
                        "plans": run.plans, "variations": run.variations}
            (run.root / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            run.status = "complete"
    except (ValueError, OSError, KeyError, TypeError) as error:
        _stop(run, "failed", str(error))


def poll():
    import bpy
    if _run and current() is None:
        discard()
        return None
    if _run and _run.status == "running":
        poll_child(_run)
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()
        return .15
    return None


def _portable_render_template(scene):
    import bpy
    template = scene.render.filepath
    if not template.startswith("//"):
        return template
    # Blender expands tokens before resolving //. Once the directory becomes part of
    # the template, its literal braces must be escaped while the authored tokens survive.
    directory = bpy.path.abspath("//", library=scene.library)
    if not directory:
        return template
    return directory.replace("{", "{{").replace("}", "}}") + template[2:]


def preview_variations(plans: list[EditPlan], frames: list[int], budget: PreviewBudget, assets: dict | None = None) -> PreviewRun:
    import bpy
    global _run
    if not isinstance(budget, PreviewBudget) or not 1 <= len(plans) <= 2:
        raise ValueError("Supply one or two typed variations and a bounded preview budget")
    payloads = []
    for plan in plans:
        if type(plan) is not EditPlan or not plan.actions:
            raise ValueError("Each variation requires a nonempty typed edit plan")
        payloads.append(asdict(parse_edit_plan(asdict(plan))))
    scene = bpy.context.scene
    frames = list(frames) if frames else select_frames(scene.frame_start, scene.frame_end, [], 3)
    if (not 1 <= len(frames) <= 3 or any(type(f) is not int or not scene.frame_start <= f <= scene.frame_end
                                         for f in frames) or len(set(frames)) != len(frames)):
        raise ValueError("Choose up to three distinct frames in the current scene range")
    grant = consent.current_run()
    if grant is None:
        raise ValueError("Start a Blender analysis run first")
    if _run and _run.run_id == grant.run_id:
        raise ValueError("Start a new analysis run for another preview")
    discard()
    root = Path(tempfile.mkdtemp(prefix="scenecheck-preview-"))
    run = PreviewRun(grant.run_id, root, frames, budget, plans=[asdict(EditPlan(())), *payloads],
                     scene_uid=scene.session_uid, scene_name=scene.name_full,
                     binary=bpy.app.binary_path, source_path=bpy.data.filepath,
                     subjects=sorted(obj.name_full for obj in bpy.context.selected_objects
                                     if obj.type in {"MESH", "CURVE", "SURFACE", "FONT", "META"})[:16],
                     render_paths={s.name_full: _portable_render_template(s)
                                   for s in bpy.data.scenes if s.library is None})
    _run = run
    try:
        if assets:
            from .asset_import import AssetLimits, validate_asset_file, _contained
            from .providers.meshy import AssetFile
            from .asset_contracts import AssetSpec
            from .consent import AssetRightsReview
            reviews = []
            for asset_id, item in assets.items():
                if (type(asset_id) is not str or type(item) is not tuple or len(item) not in (3, 4)
                        or type(item[0]) is not AssetFile or type(item[1]) is not AssetSpec or type(item[2]) is not AssetLimits):
                    raise ValueError("Invalid preview asset input")
                asset, spec, limits = item[:3]
                review = (item[3] if len(item) == 4 else
                          consent.current_asset_rights_review(asset.sha256, spec.intended_use, asset.usage_terms))
                checked = validate_asset_file(asset.path, limits)
                if not checked.valid or checked.sha256 != asset.sha256:
                    raise ValueError(checked.reason if not checked.valid else "Asset hash mismatch")
                if review is not None:
                    if not consent.authorize_asset_rights(review, grant.run_id, asset.sha256,
                                                           spec.intended_use, asset.usage_terms):
                        raise ValueError("Asset rights review is missing or changed")
                    reviews.append(review)
                folder = root / f"asset-{len(run.assets)}"
                folder.mkdir()
                destination = folder / ("asset" + asset.path.suffix.lower())
                remaining = limits.max_bytes
                def bounded_copy(source_path, target_path, expected):
                    nonlocal remaining
                    digest = hashlib.sha256()
                    with source_path.open("rb") as source, target_path.open("xb") as target:
                        while chunk := source.read(min(1024 * 1024, remaining + 1)):
                            remaining -= len(chunk)
                            if remaining < 0:
                                raise ValueError("Asset changed or exceeded byte limit during staging")
                            digest.update(chunk)
                            target.write(chunk)
                    if digest.hexdigest() != expected:
                        raise ValueError("Asset changed during staging")
                bounded_copy(asset.path, destination, asset.sha256)
                if digest_file(destination) != asset.sha256:
                    raise ValueError("Asset changed during staging")
                for name, expected in checked.dependencies:
                    relative = Path(name)
                    original = _contained(asset.path.parent / relative, limits.run_directory)
                    staged = folder / relative
                    staged.parent.mkdir(parents=True, exist_ok=True)
                    bounded_copy(original, staged, expected)
                record = asdict(asset)
                record["path"] = str(destination)
                run.assets[asset_id] = {"asset": record, "spec": asdict(spec),
                                        "limits": {"max_bytes": limits.max_bytes, "max_polygons": limits.max_polygons,
                                                   "max_dimension": limits.max_dimension},
                                        "rights_review": asdict(review) if review else None}
            run.asset_reviews = tuple(reviews)
            if sum(p.stat().st_size for p in root.rglob("*") if p.is_file()) > budget.max_bytes:
                raise ValueError("Preview storage limit exceeded")
        require_safe_snapshot()
        if bpy.app.handlers.frame_change_pre or bpy.app.handlers.frame_change_post:
            raise ValueError("Preview unavailable while live frame-change handlers are registered")
        if run.source_path and Path(run.source_path).is_file():
            source = Path(run.source_path)
            if source.stat().st_size * (len(run.plans) + 1) > budget.max_bytes:
                raise ValueError("Scene exceeds preview storage budget")
        snapshot = root / "snapshot.blend"
        if bpy.ops.wm.save_as_mainfile(filepath=str(snapshot), copy=True, relative_remap=True) != {"FINISHED"}:
            raise ValueError("Could not snapshot the open scene")
        if snapshot.stat().st_size * (len(run.plans) + 1) > budget.max_bytes:
            raise ValueError("Snapshot exceeds preview storage budget")
        _launch(run)
        if not bpy.app.timers.is_registered(poll):
            bpy.app.timers.register(poll)
    except Exception as error:
        _stop(run, "failed", str(error))
        raise
    return run


def save_approved_copy(run_id: str, grant: consent.SaveGrant, progress=None, cancelled=None) -> dict:
    run = current()
    if run is None or run.run_id != run_id or run.status != "complete" or type(grant) is not consent.SaveGrant:
        raise ValueError("No completed preview for the active run")
    destination = Path(grant.destination)
    item = next((v for v in run.variations[1:] if v["plan_digest"] == grant.plan_digest), None)
    if item is None or not consent.authorize_save(grant, run_id, item["plan_digest"], str(destination)):
        raise ValueError("Exact plan and destination approval required")
    if grant.asset_review_digests != tuple(sorted(r.decision_id for r in run.asset_reviews)):
        raise ValueError("Save approval must include exact asset rights reviews")
    require_new_output(destination)
    if destination.resolve().is_relative_to(run.root) or (run.source_path and destination.resolve() == Path(run.source_path).resolve()):
        raise ValueError("Choose a new permanent destination")
    from .verification import verify
    verification = verify(run, item, progress=progress, cancelled=cancelled)
    if cancelled and cancelled():
        raise ValueError("Saved-copy verification cancelled")
    if run.source_sha256 and digest_file(run.source_path) != run.source_sha256:
        raise ValueError("Source file changed during preview verification")
    # Stage on the destination volume. Publish atomically without replacing an existing file.
    with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".scenecheck-", delete=False) as stage:
        staged = Path(stage.name)
    try:
        shutil.copyfile(item["blend"], staged)
        if digest_file(staged) != item["blend_sha256"]:
            raise ValueError("Reviewed preview copy has changed")
        if cancelled and cancelled():
            raise ValueError("Saved-copy verification cancelled")
        if not consent.authorize_save(grant, run_id, item["plan_digest"], str(destination)):
            raise ValueError("Save approval expired")
        if os.name == "nt":
            os.rename(staged, destination)  # Windows refuses an existing destination.
        else:
            os.link(staged, destination)
    finally:
        staged.unlink(missing_ok=True)
    run.verification = verification
    return {"destination": str(destination), "verification": verification}


def prepare_background_save(run_id: str, grant: consent.SaveGrant):
    """Capture and validate Blender-owned state on the UI thread."""
    run = current()
    if run is None or run.run_id != run_id or run.status != "complete" or type(grant) is not consent.SaveGrant:
        raise ValueError("No completed preview for the active run")
    destination = Path(grant.destination)
    item = next((v for v in run.variations[1:] if v["plan_digest"] == grant.plan_digest), None)
    if item is None or not consent.authorize_save(grant, run_id, item["plan_digest"], str(destination)):
        raise ValueError("Exact plan and destination approval required")
    if grant.asset_review_digests != tuple(sorted(r.decision_id for r in run.asset_reviews)):
        raise ValueError("Save approval must include exact asset rights reviews")
    require_new_output(destination)
    if destination.resolve().is_relative_to(run.root) or (run.source_path and destination.resolve() == Path(run.source_path).resolve()):
        raise ValueError("Choose a new permanent destination")
    # The worker sees only detached values; current() and bpy remain on the UI thread.
    original = MappingProxyType({key: run.variations[0][key] for key in ("blend", "blend_sha256")})
    reviewed = MappingProxyType({key: item[key] for key in ("blend", "blend_sha256", "plan_digest")})
    snapshot = SaveSnapshot(root=Path(run.root), run_id=run.run_id, scene_uid=run.scene_uid,
                            scene_name=run.scene_name, frames=tuple(run.frames), subjects=tuple(run.subjects),
                            binary=run.binary, variations=(original, reviewed),
                            source_path=run.source_path, source_sha256=run.source_sha256)
    return snapshot, reviewed, destination


def stage_background_save(snapshot, item, destination, progress, cancelled):
    """Verify and stage filesystem bytes without touching Blender or live run state."""
    from .verification import verify
    verification = verify(snapshot, item, progress=progress, cancelled=cancelled)
    if cancelled():
        raise ValueError("Saved-copy verification cancelled")
    if snapshot.source_sha256 and digest_file(snapshot.source_path) != snapshot.source_sha256:
        raise ValueError("Source file changed during preview verification")
    with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".scenecheck-", delete=False) as stage:
        staged = Path(stage.name)
    try:
        shutil.copyfile(item["blend"], staged)
        if digest_file(staged) != item["blend_sha256"]:
            raise ValueError("Reviewed preview copy has changed")
        if cancelled():
            raise ValueError("Saved-copy verification cancelled")
        return staged, verification
    except Exception:
        staged.unlink(missing_ok=True)
        raise


def publish_background_save(snapshot, item, destination, grant, staged, verification):
    """Commit the staged copy after main-thread run and scene checks."""
    run = current()
    if run is None or run.run_id != snapshot.run_id or run.scene_uid != snapshot.scene_uid or run.status != "complete":
        raise ValueError("Reviewed variation expired")
    if not consent.authorize_save(grant, run.run_id, item["plan_digest"], str(destination)):
        raise ValueError("Save approval expired")
    if run.source_sha256 and digest_file(run.source_path) != run.source_sha256:
        raise ValueError("Source file changed during preview verification")
    require_new_output(destination)
    try:
        if os.name == "nt":
            os.rename(staged, destination)
        else:
            os.link(staged, destination)
    finally:
        staged.unlink(missing_ok=True)
    run.verification = verification
    return {"destination": str(destination), "verification": verification}
