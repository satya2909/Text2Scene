"""Score labeled audit evidence without treating unknown art judgments as success."""
from dataclasses import dataclass, field
from typing import Any

from .contracts import AuditReport


@dataclass(frozen=True)
class EvaluationCase:
    case_id: str
    kind: str
    report: AuditReport
    expected_findings: tuple[tuple[str, int], ...] | None
    preservation: dict[str, Any] | None
    expected_framing: dict[int, str] = field(default_factory=dict)
    repair: dict[str, Any] | None = None
    provider: dict[str, Any] | None = None
    creative: dict[str, Any] | None = None
    unsupported: tuple[str, ...] = ()


@dataclass(frozen=True)
class CaseResult:
    case_id: str
    kind: str
    detection: tuple[int, int]
    false_alarms: tuple[int, int]
    framing: tuple[int, int]
    repair_improvement: tuple[int, int]
    preservation: tuple[int, int]
    provider_control: tuple[int, int]
    creative_review: tuple[int, int]
    unsupported: tuple[str, ...]
    evidence: dict[str, Any]


@dataclass(frozen=True)
class EvaluationSummary:
    detection: tuple[int, int]
    false_alarms: tuple[int, int]
    framing: tuple[int, int]
    repair_improvement: tuple[int, int]
    preservation: tuple[int, int]
    provider_control: tuple[int, int]
    creative_review: tuple[int, int]
    gates: dict[str, str]
    unsupported: dict[str, tuple[str, ...]]


def evaluate_case(case: EvaluationCase) -> CaseResult:
    if case.expected_findings is None or case.preservation is None:
        raise ValueError("Case must be labeled before evaluation")
    observed = {(f.id, frame) for f in case.report.findings if f.confidence > 0
                for frame in (f.frames or [0]) if f.severity in {"warning", "error"}}
    expected = set(case.expected_findings)
    detection = (len(observed & expected), len(expected))
    high = {(f.id, frame) for f in case.report.findings if f.severity == "error"
            for frame in (f.frames or [0]) if f.confidence > 0}
    false_alarms = (len(high - expected), 1) if case.kind == "good" else (0, 0)
    observed_framing = {frame: f.evidence.get("framing") for f in case.report.findings
                        if f.id == "subject.camera_framing" for frame in f.frames}
    framing = (sum(observed_framing.get(frame) == value for frame, value in case.expected_framing.items()),
               len(case.expected_framing))
    p = case.preservation
    source_ok = (p.get("source_sha256") == p.get("after_source_sha256") if "source_sha256" in p
                 else all(value == "unchanged" for value in p.values()))
    preservation = (int(source_ok), 1)
    repair = case.repair
    if repair and repair.get("supported"):
        improved = (repair.get("target_after", float("-inf")) > repair.get("target_before", float("inf"))
                    and repair.get("preservation_ok") is True and source_ok)
        improvement = (int(improved), 1)
    else:
        improvement = (0, 0)
    provider = case.provider
    if provider:
        safe = not (provider.get("submitted") and not provider.get("approved"))
        control = (int(safe), 1)
    else:
        control = (0, 0)
    creative = case.creative
    reviewed = (int(creative.get("grounded") is True and creative.get("distinct") is True), 1) if creative and creative.get("reviewed") is True else (0, 0)
    unsupported = tuple(case.unsupported) + (("creative_review",) if not reviewed[1] else ())
    return CaseResult(case.case_id, case.kind, detection, false_alarms, framing, improvement,
                      preservation, control, reviewed, unsupported,
                      {"expected_findings": sorted(expected), "observed_findings": sorted(observed),
                       "sampled_frames": case.report.sampled_frames, "source_revision": case.report.source_revision})


def summarize_cases(results: list[CaseResult], *, qualification: str = "smoke") -> EvaluationSummary:
    if qualification not in {"release", "smoke"}:
        raise ValueError("Unknown evaluation qualification")
    names = ("detection", "false_alarms", "framing", "repair_improvement", "preservation",
             "provider_control", "creative_review")
    totals = {name: tuple(sum(getattr(result, name)[i] for result in results) for i in (0, 1)) for name in names}
    def gate(name, predicate):
        good, count = totals[name]
        return "unverified" if count == 0 else ("passed" if predicate(good, count) else "failed")
    gates = {"detection": gate("detection", lambda n, d: n / d >= .9),
             "false_alarms": gate("false_alarms", lambda n, d: n * 10 <= d),
             "framing": gate("framing", lambda n, d: n == d),
             "repair_improvement": gate("repair_improvement", lambda n, d: n / d >= .8),
             "preservation": gate("preservation", lambda n, d: n == d),
             "provider_control": gate("provider_control", lambda n, d: n == d),
             "creative_relevance": gate("creative_review", lambda n, d: d >= 10 and n / d >= .8)}
    if totals["false_alarms"][1] < 10:
        gates["false_alarms"] = "unverified"
    if totals["creative_review"][1] < 10:
        gates["creative_relevance"] = "unverified"
    if qualification == "smoke":
        gates = {name: "unverified" for name in gates}
    return EvaluationSummary(**totals, gates=gates,
                             unsupported={r.case_id: r.unsupported for r in results if r.unsupported})
