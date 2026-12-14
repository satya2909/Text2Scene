"""UI-independent background save verification state."""
from dataclasses import dataclass, field
from threading import Event, Thread


@dataclass
class SaveJob:
    status: str = "running"
    phase: str = "Starting verification"
    result: dict | None = None
    error: str = ""
    stop: Event = field(default_factory=Event)


_current: SaveJob | None = None


def current():
    return _current


def start(run_id, grant):
    global _current
    if _current and _current.status == "running":
        raise ValueError("Saved-copy verification already running")
    job = SaveJob()
    _current = job

    def work():
        from .preview import save_approved_copy
        try:
            job.result = save_approved_copy(run_id, grant, progress=lambda phase: setattr(job, "phase", phase),
                                            cancelled=job.stop.is_set)
            job.status = "complete"
            job.phase = "Saved and checked"
        except (ValueError, RuntimeError, OSError) as error:
            job.error = str(error)
            job.status = "cancelled" if job.stop.is_set() else "failed"
    Thread(target=work, name="SceneCheck save verification", daemon=True).start()
    return job


def cancel():
    if _current and _current.status == "running":
        _current.stop.set()
        _current.phase = "Cancelling verification"
