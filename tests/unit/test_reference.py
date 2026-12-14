from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from scenecheck.reference import sample_reference, reference_duration
from scenecheck.reference import _run


def test_reference_output_is_capped_while_child_runs():
    with pytest.raises(ValueError, match="byte limit"):
        _run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'x' * 131072)"], 5, 1024)


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg unavailable")
def test_video_frames_have_ordered_source_timecodes(tmp_path):
    path = tmp_path / "eight.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=64x64:rate=2:duration=8",
                    "-c:v", "mpeg4", str(path)], check=True)
    frames = sample_reference(path, 3)
    assert len(frames) == 3
    assert [frame.time_seconds for frame in frames] == sorted(frame.time_seconds for frame in frames)
    assert frames[0].time_seconds == 0
    assert frames[-1].time_seconds < 8
    assert all(frame.time_seconds * 2 == int(frame.time_seconds * 2) for frame in frames)
    assert all(frame.data.startswith(b"\x89PNG") for frame in frames)
    assert 7.5 <= reference_duration(path) <= 8.1
    scene_duration = (240 - 1 + 1) / 24
    assert scene_duration == 10 and reference_duration(path) != scene_duration


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg unavailable")
def test_image_has_one_frame_at_zero(tmp_path):
    path = tmp_path / "still.png"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=64x64",
                    "-frames:v", "1", str(path)], check=True)
    frames = sample_reference(path, 3)
    assert len(frames) == 1 and frames[0].time_seconds == 0


def test_missing_ffmpeg_gives_setup_guidance(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="Install FFmpeg"):
        sample_reference(tmp_path / "still.png", 1)
