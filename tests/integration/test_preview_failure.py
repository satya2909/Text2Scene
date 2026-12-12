"""Verify preview subprocess supervision independently of Blender's renderer."""
import subprocess
import os
import sys
import time

import pytest

from scenecheck.preview import PreviewBudget, PreviewRun, poll_child, require_new_output


def test_cancel_kills_nested_visibility_process_before_temp_cleanup(tmp_path):
    from scenecheck.preview import _stop
    marker = tmp_path.parent / (tmp_path.name + "-orphan")
    child_code = ("import pathlib,time; time.sleep(2); pathlib.Path(" + repr(str(marker)) + ").write_text('orphan')")
    parent_code = ("import pathlib,subprocess,sys,time; subprocess.Popen([sys.executable,'-c'," +
                   repr(child_code) + "]); pathlib.Path('ready').write_text('yes'); time.sleep(60)")
    run = PreviewRun("run", tmp_path / "audit", [1], PreviewBudget())
    run.root.mkdir()
    run.child = subprocess.Popen([sys.executable, "-c", parent_code], cwd=run.root,
                                 start_new_session=os.name != "nt",
                                 creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    run.child._scenecheck_group = True
    try:
        deadline = time.monotonic() + 5
        while not (run.root / "ready").exists():
            assert time.monotonic() < deadline
            time.sleep(.01)
        _stop(run, "cancelled", "test")
        time.sleep(2.3)
        assert not marker.exists() and not run.root.exists() and run.cleaned
    finally:
        if run.child and run.child.poll() is None:
            run.child.kill()
        marker.unlink(missing_ok=True)


def test_timeout_cleans_child_and_partial_files(tmp_path):
    run = PreviewRun("run", tmp_path / "run", [1], PreviewBudget(timeout_seconds=1))
    run.root.mkdir()
    (run.root / "partial.blend").touch()
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        run.child = child
        run.started = time.monotonic() - 2
        poll_child(run)
        assert run.status == "failed" and "timeout" in run.error.lower()
        assert child.poll() is not None and run.cleaned and not run.root.exists()
    finally:
        child.kill()
        child.wait()


def test_existing_image_is_rejected(tmp_path):
    stale = tmp_path / "frame.png"
    stale.write_bytes(b"old pixels")
    with pytest.raises(ValueError, match="already exists"):
        require_new_output(stale)


@pytest.mark.parametrize("option,value", [("max_edge", 20000), ("samples", 9999),
                                           ("timeout_seconds", float("nan")), ("samples", True)])
def test_budget_is_bounded(option, value):
    with pytest.raises(ValueError):
        PreviewBudget(**{option: value})

def test_new_preview_media_needs_local_review_and_exact_bytes(tmp_path):
    import hashlib
    from scenecheck import consent
    image = tmp_path / "v0-1.png"
    image.write_bytes(b"reviewed preview")
    selected = [{"path": str(image), "sha256": hashlib.sha256(image.read_bytes()).hexdigest()}]
    try:
        local = consent.begin_run("local", [])
        with pytest.raises(ValueError):
            consent.share_reviewed_frames(local, selected)
        hosted = consent.begin_run("hosted", [])
        assert consent.read_media(hosted, hosted.run_id, image.name) is None
        image.write_bytes(b"other")
        with pytest.raises(ValueError):
            consent.share_reviewed_frames(hosted, selected)
        image.write_bytes(b"reviewed preview")
        renewed = consent.share_reviewed_frames(hosted, selected)
        assert renewed.run_id == hosted.run_id and renewed.allowed_media == (image.name,)
        image.unlink()
        assert consent.read_media(renewed, renewed.run_id, image.name)[1] == b"reviewed preview"
        assert consent.read_media(hosted, hosted.run_id, image.name) is None
    finally:
        consent.end_run()

def test_failed_worker_cannot_claim_a_stale_frame(tmp_path):
    run = PreviewRun("run", tmp_path / "failed", [1], PreviewBudget())
    run.root.mkdir()
    (run.root / "v0-1.png").write_bytes(b"stale output")
    run.child = subprocess.Popen([sys.executable, "-c", "raise SystemExit(2)"])
    run.child.wait(timeout=10)
    poll_child(run)
    assert run.status == "failed" and "worker exit 2" in run.error
    assert run.variations == [] and run.cleaned and not run.root.exists()
