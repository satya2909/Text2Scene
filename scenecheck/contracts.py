"""Versioned JSON reports shared by Blender and host Python."""

from dataclasses import asdict, dataclass, field
import json
from math import isfinite
from typing import Any, Literal
from uuid import uuid4


SCHEMA_VERSION = 1


def new_run_id() -> str:
    """Generate a unique identifier for an audit run."""
    return uuid4().hex


@dataclass(frozen=True)
class Finding:
    id: str
    kind: Literal["measured", "brief", "visual"]
    severity: str
    confidence: float
    frames: list[int]
    object_names: list[str]
    evidence: dict[str, Any]
    message: str
    suggested_action: str

    def __post_init__(self) -> None:
        if self.kind not in ("measured", "brief", "visual"):
            raise ValueError(f"Unsupported finding kind: {self.kind!r}")
        if type(self.confidence) not in (int, float) or not 0 <= self.confidence <= 1:
            raise ValueError("Finding confidence must be a number between 0 and 1")


@dataclass(frozen=True)
class AuditReport:
    run_id: str
    source_path: str | None
    source_revision: str
    sampled_frames: list[int]
    findings: list[Finding] = field(default_factory=list)
    inventory: dict[str, Any] = field(default_factory=dict)
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        _check_schema_version(self.schema_version)


def _check_schema_version(version: object) -> None:
    if type(version) is not int or version != SCHEMA_VERSION:
        raise ValueError(f"Unsupported report schema version: {version!r}")


def report_to_json(report: AuditReport) -> str:
    """Serialize a report as strict JSON."""
    return json.dumps(asdict(report), indent=2, sort_keys=True, allow_nan=False)


def _finite_float(token: str) -> float:
    value = float(token)
    if not isfinite(value):
        raise ValueError(f"Nonfinite JSON number: {token}")
    return value


def report_from_json(raw: str) -> AuditReport:
    """Deserialize a supported report and validate its findings."""
    payload = json.loads(raw, parse_float=_finite_float, parse_constant=_finite_float)
    if not isinstance(payload, dict):
        raise ValueError("Audit report JSON must be an object")
    _check_schema_version(payload.get("schema_version"))
    payload["findings"] = [Finding(**finding) for finding in payload["findings"]]
    return AuditReport(**payload)
