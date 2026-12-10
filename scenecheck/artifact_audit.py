"""Check declared PNG sequence files without opening Blender."""

from collections.abc import Iterable
from pathlib import Path
import stat
import struct
import zlib

from .contracts import Finding


_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_BIT_DEPTHS = {0: {1, 2, 4, 8, 16}, 2: {8, 16}, 3: {1, 2, 4, 8}, 4: {8, 16}, 6: {8, 16}}


def _png_issue(source):
    """Check the chunk structure and CRCs without decoding image pixels."""
    if source.read(8) != _SIGNATURE:
        return "invalid_signature"

    color = None
    palette_seen = False
    data_seen = False
    data_ended = False
    data_size = 0
    while True:
        header = source.read(8)
        if len(header) != 8:
            return "truncated_chunk_header"
        length, kind = struct.unpack(">I4s", header)
        if length > 0x7FFFFFFF or not kind.isalpha() or not kind[2:3].isupper():
            return "invalid_chunk_header"
        if color is None and kind != b"IHDR":
            return "missing_initial_ihdr"
        if kind == b"IHDR" and (color is not None or length != 13):
            return "invalid_ihdr"
        if kind == b"IEND" and length:
            return "invalid_iend"
        if kind == b"PLTE" and (
            palette_seen or data_seen or color in {0, 4}
            or length % 3 or not 3 <= length <= 768
            or (color == 3 and length // 3 > 2**depth)
        ):
            return "invalid_palette"
        if kind == b"IDAT" and (data_ended or (color == 3 and not palette_seen)):
            return "invalid_idat_order"
        if kind not in {b"IHDR", b"PLTE", b"IDAT", b"IEND"} and kind[:1].isupper():
            return "unknown_critical_chunk"

        crc = zlib.crc32(kind)
        remaining = length
        while remaining:
            payload = source.read(min(remaining, 64 * 1024))
            if not payload:
                return "truncated_chunk_data"
            crc = zlib.crc32(payload, crc)
            remaining -= len(payload)
        if source.read(4) != struct.pack(">I", crc):
            return "invalid_chunk_crc"

        if kind == b"IHDR":
            width, height, depth, color, compression, filtering, interlace = struct.unpack(">IIBBBBB", payload)
            if (
                not 1 <= width <= 0x7FFFFFFF or not 1 <= height <= 0x7FFFFFFF
                or depth not in _BIT_DEPTHS.get(color, ())
                or compression != 0 or filtering != 0 or interlace not in {0, 1}
            ):
                return "invalid_ihdr"
        elif kind == b"PLTE":
            palette_seen = True
        elif kind == b"IDAT":
            data_seen = True
            data_size += length
        elif kind == b"IEND":
            if not data_size:
                return "missing_image_data"
            if source.read(1):
                return "trailing_data"
            return None
        elif data_seen:
            data_ended = True


def _inspect_frame(path):
    try:
        metadata = path.stat()
        if not stat.S_ISREG(metadata.st_mode):
            return "invalid_png", "not_a_regular_file"
        with path.open("rb") as source:
            if not source.peek(1):
                return "empty_frame", "zero_bytes"
            reason = _png_issue(source)
            if reason:
                return "invalid_png", reason
    except (FileNotFoundError, NotADirectoryError):
        return "missing_frame", "file_missing"
    except OSError:
        return "unreadable_frame", "file_unreadable"
    return None


def audit_png_frames(
    paths: Iterable[tuple[int, Path]], *, pattern: str, start: int, end: int, step: int,
) -> list[Finding]:
    """Inspect the declared frame paths and record the coverage of the check."""
    descriptions = {
        "missing_frame": "The expected PNG frame is missing.",
        "empty_frame": "The expected PNG frame is empty.",
        "invalid_png": "The expected frame failed the PNG structure check.",
        "unreadable_frame": "The expected PNG frame could not be read.",
    }
    findings = []
    directories = set()
    expected = passed = 0
    for frame, path in paths:
        directories.add(str(path.parent))
        expected += 1
        problem = _inspect_frame(path)
        if problem is None:
            passed += 1
            continue
        kind, reason = problem
        readable = kind != "unreadable_frame"
        findings.append(Finding(
            id=f"artifact.{kind}", kind="measured", severity="error" if readable else "warning",
            confidence=1.0 if readable else 0.0, frames=[frame], object_names=[],
            evidence={"path": str(path), "reason": reason, "status": "measured" if readable else "unknown"},
            message=descriptions[kind], suggested_action="Check the render output for this frame.",
        ))
    findings.append(Finding(
        id="artifact.sequence_check", kind="measured", severity="info", confidence=1.0,
        frames=[], object_names=[],
        evidence={
            "status": "measured",
            "directories": sorted(directories),
            "pattern": pattern,
            "frame_range": [start, end],
            "frame_step": step,
            "expected_file_count": expected,
            "passed_structure_count": passed,
            "validation_level": "png_structure_and_crc",
            "pixel_decodability": "unknown",
        },
        message=f"{passed} of {expected} expected PNG files passed structure and checksum checks.",
        suggested_action="",
    ))
    return findings


def observe_mp4_files(directory: Path) -> list[Finding]:
    """Record MP4 presence separately from any sequence inspection."""
    try:
        videos = sorted(str(path) for path in directory.iterdir() if path.suffix.lower() == ".mp4" and path.is_file())
    except (FileNotFoundError, NotADirectoryError):
        return []
    except OSError:
        return [Finding(
            id="artifact.mp4_presence_unknown", kind="measured", severity="info", confidence=0.0,
            frames=[], object_names=[], evidence={"directory": str(directory), "status": "unknown"},
            message="MP4 presence could not be checked.", suggested_action="Check access to the output directory.",
        )]
    if videos:
        return [Finding(
            id="artifact.mp4_present", kind="measured", severity="info", confidence=1.0,
            frames=[], object_names=[], evidence={"paths": videos, "integrity": "unknown", "status": "measured"},
            message="MP4 files are present in the output directory.", suggested_action="",
        )]
    return []


def audit_sequence(directory: Path, stem: str, start: int, end: int) -> list[Finding]:
    """Check the inclusive sequence declared as stem + four-digit frame + .png."""
    directory = directory.absolute()
    paths = ((frame, directory / f"{stem}{frame:04d}.png") for frame in range(start, end + 1))
    return audit_png_frames(paths, pattern=f"{stem}####.png", start=start, end=end, step=1) + observe_mp4_files(directory)
