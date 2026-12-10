import json
from pathlib import Path
import subprocess
import sys

import pytest

from scenecheck.contracts import AuditReport, Finding, new_run_id, report_from_json, report_to_json


@pytest.fixture
def measured_report() -> AuditReport:
    return AuditReport(
        run_id="test-run",
        source_path="C:/scenes/dive.blend",
        source_revision="scene-revision-1",
        sampled_frames=[1, 24, 48],
        findings=[Finding(
            id="subject.out_of_frame",
            kind="measured",
            severity="warning",
            confidence=0.95,
            frames=[24],
            object_names=["Diver"],
            evidence={"bounds": [1.1, 0.3, 1.3, 0.6], "in_frame": False},
            message="The diver is outside the camera frame.",
            suggested_action="Reframe the diver at frame 24.",
        )],
    )


def test_report_json_round_trip_preserves_measured_finding(measured_report):
    encoded = report_to_json(measured_report)
    wire_report = json.loads(encoded)
    assert wire_report["source_path"] == "C:/scenes/dive.blend"
    assert wire_report["source_revision"] == "scene-revision-1"
    assert wire_report["sampled_frames"] == [1, 24, 48]
    assert wire_report["findings"][0]["kind"] == "measured"
    assert report_from_json(encoded) == measured_report


def test_report_uses_schema_version_one(measured_report):
    assert measured_report.schema_version == 1
    assert json.loads(report_to_json(measured_report))["schema_version"] == 1


@pytest.mark.parametrize("version", [2, "1", True, 1.0, None])
def test_report_rejects_unknown_schema_version(measured_report, version):
    payload = json.loads(report_to_json(measured_report))
    payload["schema_version"] = version
    with pytest.raises(ValueError, match="schema version"):
        report_from_json(json.dumps(payload))


@pytest.mark.parametrize("confidence", [-0.1, 1.1, float("nan"), float("inf"), True, "0.9", None])
def test_report_rejects_invalid_confidence(measured_report, confidence):
    payload = json.loads(report_to_json(measured_report))
    payload["findings"][0]["confidence"] = confidence
    with pytest.raises(ValueError, match="confidence|Nonfinite JSON number"):
        report_from_json(json.dumps(payload))


@pytest.mark.parametrize("confidence", [0, 1])
def test_report_accepts_confidence_endpoints(measured_report, confidence):
    payload = json.loads(report_to_json(measured_report))
    payload["findings"][0]["confidence"] = confidence
    report = report_from_json(json.dumps(payload))
    assert report.findings[0].confidence == confidence


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999", "-1e999"])
@pytest.mark.parametrize("container", ["inventory", "evidence"])
def test_report_rejects_nested_nonfinite_numbers(measured_report, number, container):
    payload = json.loads(report_to_json(measured_report))
    target = payload["inventory"] if container == "inventory" else payload["findings"][0]["evidence"]
    target["nested"] = [{"value": "NUMBER"}]
    raw = json.dumps(payload).replace('"NUMBER"', number)
    with pytest.raises(ValueError):
        report_from_json(raw)


def test_contracts_import_in_plain_python():
    subprocess.run(
        [sys.executable, "-S", "-c", "import scenecheck.contracts; import sys; assert 'bpy' not in sys.modules"],
        cwd=Path(__file__).resolve().parents[2],
        check=True,
    )


def test_new_run_id_distinguishes_runs():
    first_run_id = new_run_id()
    assert isinstance(first_run_id, str)
    assert first_run_id
    assert first_run_id != new_run_id()
