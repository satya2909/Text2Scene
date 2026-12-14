"""Bounded local reference sampling. Timecodes refer to the reference, never Blender."""

from dataclasses import dataclass
import json
from math import isfinite
from pathlib import Path
import shutil
import subprocess
import threading


_IMAGES = {".png", ".jpg", ".jpeg", ".webp"}
_VIDEOS = {".mp4"}
MAX_INPUT_BYTES = 24 * 1024 * 1024
MAX_FRAME_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True)
class ReferenceFrame:
    time_seconds: float
    data: bytes
    mime_type: str = "image/png"


def _tools():
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("Install FFmpeg (ffmpeg and ffprobe) and add its bin directory to PATH")
    return ffmpeg, ffprobe


def _check(path):
    path = Path(path)
    if path.suffix.lower() not in _IMAGES | _VIDEOS or not path.is_file():
        raise ValueError("Choose an existing PNG, JPEG, WebP or MP4 reference")
    if not 0 < path.stat().st_size <= MAX_INPUT_BYTES:
        raise ValueError("Reference must be nonempty and at most 24 MiB")
    return path


def _run(command, timeout, max_output=MAX_FRAME_BYTES):
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    output, errors = bytearray(), bytearray()
    overflow = threading.Event()

    def drain(stream, target, cap):
        while chunk := stream.read(65536):
            if len(target) + len(chunk) > cap:
                overflow.set()
                process.kill()
                return
            target.extend(chunk)

    workers = [threading.Thread(target=drain, args=(process.stdout, output, max_output)),
               threading.Thread(target=drain, args=(process.stderr, errors, 4096))]
    for worker in workers:
        worker.start()
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired as error:
        process.kill()
        process.wait()
        raise RuntimeError("FFmpeg reference sampling timed out") from error
    finally:
        for worker in workers:
            worker.join(timeout=2)
    if overflow.is_set():
        raise ValueError("FFmpeg reference output exceeded its byte limit")
    if process.returncode:
        raise ValueError("FFmpeg could not decode the reference: " + errors.decode(errors="replace")[-300:])
    return bytes(output)


def reference_duration(path: Path) -> float:
    """Return the source video duration in seconds; still images have duration zero."""
    _, ffprobe = _tools()
    path = _check(path)
    if path.suffix.lower() in _IMAGES:
        return 0.0
    raw = _run([ffprobe, "-v", "error", "-show_entries", "format=duration",
                "-of", "json", str(path)], 15, 64 * 1024)
    try:
        duration = float(json.loads(raw)["format"]["duration"])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("Reference video has no usable duration") from error
    if not isfinite(duration) or not 0 < duration <= 600:
        raise ValueError("Reference video must be at most 10 minutes")
    return duration


def _video_times(path: Path, count: int, duration: float, ffprobe: str) -> list[float]:
    raw = _run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                "frame=best_effort_timestamp_time", "-of", "csv=p=0", str(path)], 20, 2 * 1024 * 1024)
    if len(raw) > 2 * 1024 * 1024:
        raise ValueError("Reference contains too many frame timestamps")
    try:
        times = sorted({float(line.strip().split(",")[0]) for line in raw.decode().splitlines() if line.strip()})
    except ValueError as error:
        raise ValueError("Reference has invalid frame timestamps") from error
    if (not times or len(times) > 20000 or any(not isfinite(value) for value in times)
            or times[0] < 0 or times[-1] > duration + 1):
        raise ValueError("Reference has unusable frame timestamps")
    selected = []
    for i in range(count):
        target = duration * i / count
        stamp = min(times, key=lambda value: abs(value - target))
        if stamp not in selected:
            selected.append(stamp)
    return selected


def sample_reference(path: Path, max_frames: int) -> list[ReferenceFrame]:
    """Decode at most twelve scaled PNGs with ordered source-video timecodes."""
    ffmpeg, ffprobe = _tools()
    path = _check(path)
    if type(max_frames) is not int or not 1 <= max_frames <= 12:
        raise ValueError("max_frames must be from 1 to 12")
    duration = reference_duration(path)
    times = [0.0] if path.suffix.lower() in _IMAGES else _video_times(path, max_frames, duration, ffprobe)
    frames = []
    for seconds in times:
        command = [ffmpeg, "-v", "error", "-nostdin", "-i", str(path)]
        if seconds:
            command += ["-ss", f"{seconds:.6f}"]
        command += ["-frames:v", "1", "-vf", "scale=480:480:force_original_aspect_ratio=decrease",
                    "-f", "image2pipe", "-vcodec", "png", "-"]
        data = _run(command, 30)
        if not data.startswith(b"\x89PNG") or len(data) > MAX_FRAME_BYTES:
            raise ValueError("Reference frame missing or exceeds 8 MiB")
        frames.append(ReferenceFrame(round(seconds, 6), data))
    return frames
