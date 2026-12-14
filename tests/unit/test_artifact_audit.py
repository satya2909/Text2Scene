import struct
import zlib

from scenecheck.artifact_audit import audit_sequence


SIGNATURE = b"\x89PNG\r\n\x1a\n"


def chunk(kind, payload):
    return (
        struct.pack(">I", len(payload))
        + kind
        + payload
        + struct.pack(">I", zlib.crc32(kind + payload))
    )


HEADER = chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
PIXELS = chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00"))
END = chunk(b"IEND", b"")
PNG = SIGNATURE + HEADER + PIXELS + END


def test_declared_sequence_reports_empty_truncated_and_missing_frames(tmp_path):
    for frame, content in [(1, PNG), (2, PNG), (3, b""), (4, PNG[:-2])]:
        (tmp_path / f"shot_{frame:04d}.png").write_bytes(content)
    other_video = tmp_path / "unrelated.mp4"
    other_video.write_bytes(b"unverified video")
    (tmp_path / "other_0005.png").write_bytes(PNG)

    findings = audit_sequence(tmp_path, "shot_", 1, 5)

    assert {tuple(finding.frames): finding.id for finding in findings if finding.frames} == {
        (3,): "artifact.empty_frame",
        (4,): "artifact.invalid_png",
        (5,): "artifact.missing_frame",
    }
    assert all(finding.kind == "measured" for finding in findings)
    video = next(finding for finding in findings if finding.id == "artifact.mp4_present")
    assert video.evidence["paths"] == [str(other_video)]
    assert video.evidence["integrity"] == "unknown"


def test_png_requires_chunk_crc_and_structure(tmp_path):
    broken_crc = PIXELS[:-1] + bytes([PIXELS[-1] ^ 1])
    invalid = [
        SIGNATURE + HEADER + broken_crc + END,
        SIGNATURE + HEADER + END,
        SIGNATURE + PIXELS + HEADER + END,
        PNG + b"extra data",
    ]
    for frame, content in enumerate(invalid, start=1):
        (tmp_path / f"shot_{frame:04d}.png").write_bytes(content)

    findings = audit_sequence(tmp_path, "shot_", 1, 4)

    assert [(finding.frames, finding.id) for finding in findings if finding.frames] == [
        ([1], "artifact.invalid_png"),
        ([2], "artifact.invalid_png"),
        ([3], "artifact.invalid_png"),
        ([4], "artifact.invalid_png"),
    ]


def test_complete_sequence_records_coverage_and_container_validation(tmp_path):
    # The second frame has correct chunk CRCs but cannot be decoded as image pixels.
    undecodable = SIGNATURE + HEADER + chunk(b"IDAT", b"not a zlib stream") + END
    (tmp_path / "shot_0004.png").write_bytes(PNG)
    (tmp_path / "shot_0005.png").write_bytes(undecodable)

    summary, = audit_sequence(tmp_path, "shot_", 4, 5)

    assert summary.id == "artifact.sequence_check"
    assert summary.evidence == {
        "status": "measured",
        "directories": [str(tmp_path.resolve())],
        "pattern": "shot_####.png",
        "frame_range": [4, 5],
        "frame_step": 1,
        "expected_file_count": 2,
        "passed_structure_count": 2,
        "validation_level": "png_structure_and_crc",
        "pixel_decodability": "unknown",
    }
