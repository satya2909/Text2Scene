"""Run a read-only audit on a snapshot while the interactive Blender stays responsive."""
import atexit
from dataclasses import dataclass, field, replace
import json
from pathlib import Path
import tempfile
import time

from . import consent
from .contracts import AuditReport, SCHEMA_VERSION, report_from_json
from .preview import _cleanup, _stop, launch_worker, require_safe_snapshot


@dataclass
class AuditJob:
    run_id: str
    root: Path
    scene_uid: int
    status: str = "running"
    error: str = ""
    cleaned: bool = False
    child: object = None
    started: float = field(default_factory=time.monotonic)
    report: AuditReport | None = None


_job = None
AUDIT_SECONDS = 100
MAX_SNAPSHOT_BYTES = 2**30
MAX_REPORT_BYTES = 12 * 1024 * 1024


def current():
    import bpy
    grant = consent.current_run()
    if (_job and grant and grant.run_id == _job.run_id and bpy.context.scene
            and bpy.context.scene.session_uid == _job.scene_uid):
        return _job
    return None


def discard():
    global _job
    if _job:
        _stop(_job, "cancelled", "Run ended")
        _job = None


atexit.register(discard)


def cancel(run_id):
    job = current()
    if job is None or job.run_id != run_id or job.status != "running":
        raise ValueError("No active audit for this run")
    _stop(job, "cancelled", "Audit cancelled")


def progress(job):
    marker = job.root / "phase"
    try:
        phase = marker.read_text(encoding="ascii")
    except OSError:
        phase = ""
    return {"run_id": job.run_id, "status": job.status, "operation": "audit",
            "phase": phase if phase in {"inventory", "framing", "artifacts"} else job.status}


def start(scene, subjects, frame_limit, output_root, grant):
    import bpy
    global _job
    if grant is not consent.current_run():
        raise ValueError("Run expired")
    discard()
    root = Path(tempfile.mkdtemp(prefix="scenecheck-audit-"))
    job = _job = AuditJob(grant.run_id, root, scene.session_uid)
    try:
        require_safe_snapshot()
        snapshot = root / (Path(bpy.data.filepath).name if bpy.data.filepath else "snapshot.blend")
        if bpy.data.filepath and Path(bpy.data.filepath).is_file() and Path(bpy.data.filepath).stat().st_size > MAX_SNAPSHOT_BYTES:
            raise ValueError("Scene exceeds audit snapshot budget")
        if bpy.ops.wm.save_as_mainfile(filepath=str(snapshot), copy=True,
                                       relative_remap=bool(bpy.data.filepath)) != {"FINISHED"}:
            raise ValueError("Could not snapshot scene for audit")
        if snapshot.stat().st_size > MAX_SNAPSHOT_BYTES:
            raise ValueError("Scene exceeds audit snapshot budget")
        request = root / "audit.json"
        request.write_text(json.dumps({"operation": "audit", "schema_version": SCHEMA_VERSION,
            "scene": scene.name_full, "subjects": subjects, "frame_limit": frame_limit,
            "output_root": str(output_root) if output_root else None,
            "source": bpy.data.filepath, "render_path": scene.render.filepath,
            "snapshot": snapshot.name,
            "frame": scene.frame_current, "subframe": scene.frame_subframe,
            "live_frame_handlers": bool(bpy.app.handlers.frame_change_pre or bpy.app.handlers.frame_change_post),
            "camera": scene.camera.name_full if scene.camera else None}), encoding="utf-8")
        job.child = launch_worker(bpy.app.binary_path, request)
        if not bpy.app.timers.is_registered(poll):
            bpy.app.timers.register(poll)
    except Exception as error:
        _stop(job, "failed", str(error))
        raise
    return job


def poll():
    import bpy
    job = current()
    if job is None:
        discard()
        return None
    if job.status != "running":
        return None
    try:
        if time.monotonic() - job.started >= AUDIT_SECONDS:
            raise ValueError("Audit timeout")
        code = job.child.poll()
        if code is not None:
            if code:
                error_path = job.root / "error.txt"
                raise ValueError(error_path.read_text(encoding="utf-8") if error_path.exists() else f"Audit worker exit {code}")
            path = job.root / "report.json"
            if path.stat().st_size > MAX_REPORT_BYTES:
                raise ValueError("Audit report exceeds size limit")
            job.report = replace(report_from_json(path.read_text(encoding="utf-8")), run_id=job.run_id)
            _cleanup(job)
            job.status = "complete"
    except (ValueError, OSError, KeyError, TypeError) as error:
        _stop(job, "failed", str(error))
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()
    return .15 if job.status == "running" else None
