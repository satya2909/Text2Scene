"""UI-independent background save verification state."""
from dataclasses import dataclass, field
from threading import Event, Lock, Thread


@dataclass
class SaveJob:
    status: str = "running"
    phase: str = "Starting verification"
    result: dict | None = None
    error: str = ""
    stop: Event = field(default_factory=Event)
    lock: Lock = field(default_factory=Lock)
    staged: object = None
    verification: dict | None = None
    inputs: tuple | None = None
    worker: Thread | None = None


_current: SaveJob | None = None


def current():
    return _current


def start(run_id, grant):
    global _current
    if _current and _current.status == "running":
        raise ValueError("Saved-copy verification already running")
    from .preview import prepare_background_save
    snapshot, item, destination = prepare_background_save(run_id, grant)
    job = SaveJob(inputs=(snapshot, item, destination, grant))
    _current = job

    def work():
        from .preview import stage_background_save
        try:
            staged, verification = stage_background_save(snapshot, item, destination,
                                                         progress=lambda phase: setattr(job, "phase", phase),
                                                         cancelled=job.stop.is_set)
            with job.lock:
                if job.stop.is_set():
                    staged.unlink(missing_ok=True)
                    job.status = "cancelled"
                    job.error = "Saved-copy verification cancelled"
                else:
                    job.staged = staged
                    job.verification = verification
                    job.status = "ready"
                    job.phase = "Ready to save"
        except (ValueError, RuntimeError, OSError) as error:
            with job.lock:
                job.error = str(error)
                job.status = "cancelled" if job.stop.is_set() else "failed"
    job.worker = Thread(target=work, name="SceneCheck save verification", daemon=True)
    job.worker.start()
    return job


def cancel():
    if _current:
        with _current.lock:
            if _current.status in {"running", "ready"}:
                _current.stop.set()
                _current.phase = "Cancelling verification"
                if _current.status == "ready":
                    _current.staged.unlink(missing_ok=True)
                    _current.staged = None
                    _current.status = "cancelled"
                    _current.error = "Saved-copy verification cancelled"


def discard():
    global _current
    job = _current
    cancel()
    _current = None
    return job if job and job.worker and job.worker.is_alive() else None


def finish():
    """Call from Blender's main-loop timer. Lock sets one cancel or publish decision."""
    job = _current
    if not job:
        return None
    with job.lock:
        if job.status != "ready":
            return job
        if job.stop.is_set():
            job.staged.unlink(missing_ok=True)
            job.status = "cancelled"
            job.error = "Saved-copy verification cancelled"
            return job
        from .preview import publish_background_save
        snapshot, item, destination, grant = job.inputs
        try:
            job.result = publish_background_save(snapshot, item, destination, grant,
                                                 job.staged, job.verification)
            job.status = "complete"
            job.phase = "Saved and checked"
        except (ValueError, RuntimeError, OSError) as error:
            job.staged.unlink(missing_ok=True)
            job.error = str(error)
            job.status = "failed"
        job.staged = None
    return job
