from scenecheck.verification import compare_frame_checks
from scenecheck import save_job
import time


def test_frame_check_comparison_marks_improvement_regression_and_unknown():
    before = {1: "outside", 2: "inside", 3: "unknown"}
    after = {1: "inside", 2: "outside", 3: "inside"}
    result = compare_frame_checks(before, after)
    assert result["improvements"] == [1]
    assert result["regressions"] == [2]
    assert result["unknowns"] == [3]


def test_background_save_reports_phase_and_cancels(monkeypatch):
    from scenecheck import preview

    def slow_save(_run_id, _grant, progress, cancelled):
        progress("Checking original (1/2)")
        while not cancelled():
            time.sleep(0.01)
        raise ValueError("Saved-copy verification cancelled")

    monkeypatch.setattr(preview, "save_approved_copy", slow_save)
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
