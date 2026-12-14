from scenecheck.verification import compare_frame_checks
from scenecheck import save_job
import time
from threading import Event, Thread, current_thread
from pathlib import Path


def test_frame_check_comparison_marks_improvement_regression_and_unknown():
    before = {1: "outside", 2: "inside", 3: "unknown"}
    after = {1: "inside", 2: "outside", 3: "inside"}
    result = compare_frame_checks(before, after)
    assert result["improvements"] == [1]
    assert result["regressions"] == [2]
    assert result["unknowns"] == [3]


def test_background_save_reports_phase_and_cancels(monkeypatch):
    from scenecheck import preview
    main = current_thread()

    def prepare(_run_id, _grant):
        assert current_thread() is main
        return object(), {}, Path("synthetic.blend")

    def slow_stage(_snapshot, _item, _destination, progress, cancelled):
        assert current_thread() is not main
        progress("Checking original (1/2)")
        while not cancelled():
            time.sleep(0.01)
        raise ValueError("Saved-copy verification cancelled")

    monkeypatch.setattr(preview, "prepare_background_save", prepare)
    monkeypatch.setattr(preview, "stage_background_save", slow_stage)
    job = save_job.start("run", object())
    deadline = time.monotonic() + 2
    while job.phase == "Starting verification" and time.monotonic() < deadline:
        time.sleep(0.01)
    assert job.phase == "Checking original (1/2)"
    save_job.cancel()
    while job.status == "running" and time.monotonic() < deadline:
        time.sleep(0.01)
    assert job.status == "cancelled"
    assert job.result is None
    save_job.discard()


def test_cancel_at_publish_boundary_reports_committed_result(monkeypatch, tmp_path):
    from scenecheck import preview
    ready = Event()
    release = Event()
    destination = tmp_path / "approved.blend"
    staged = tmp_path / "staged.blend"
    staged.write_bytes(b"synthetic")
    monkeypatch.setattr(preview, "prepare_background_save",
                        lambda run_id, grant: (object(), {}, destination))
    monkeypatch.setattr(preview, "stage_background_save",
                        lambda *args, **kwargs: (staged, {"structural_unchanged": ["scene.camera"]}))

    def publish(*args):
        ready.set()
        assert release.wait(2)
        staged.rename(destination)
        return {"destination": str(destination), "verification": args[-1]}

    monkeypatch.setattr(preview, "publish_background_save", publish)
    job = save_job.start("run", object())
    deadline = time.monotonic() + 2
    while job.status == "running" and time.monotonic() < deadline:
        time.sleep(0.01)
    assert job.status == "ready"
    finisher = Thread(target=save_job.finish)
    finisher.start()
    assert ready.wait(2)
    canceller = Thread(target=save_job.cancel)
    canceller.start()
    release.set()
    finisher.join(2)
    canceller.join(2)
    assert job.status == "complete"
    assert destination.read_bytes() == b"synthetic"
    assert job.result["verification"]["structural_unchanged"] == ["scene.camera"]
    save_job.discard()


def test_cancel_ready_prevents_publication(monkeypatch, tmp_path):
    from scenecheck import preview
    staged = tmp_path / "staged.blend"
    staged.write_bytes(b"synthetic")
    monkeypatch.setattr(preview, "prepare_background_save",
                        lambda run_id, grant: (object(), {}, tmp_path / "approved.blend"))
    monkeypatch.setattr(preview, "stage_background_save", lambda *args, **kwargs: (staged, {}))
    monkeypatch.setattr(preview, "publish_background_save", lambda *args: (_ for _ in ()).throw(AssertionError("published")))
    job = save_job.start("run", object())
    deadline = time.monotonic() + 2
    while job.status == "running" and time.monotonic() < deadline:
        time.sleep(0.01)
    assert job.status == "ready"
    save_job.cancel()
    save_job.finish()
    assert job.status == "cancelled"
    assert not staged.exists()
    assert not (tmp_path / "approved.blend").exists()
    save_job.discard()
