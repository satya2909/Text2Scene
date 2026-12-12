"""Release gate for the labeled, local-only evaluation fixtures."""
from hashlib import sha256

from scenecheck.contracts import AuditReport, Finding
from scenecheck.evaluation import EvaluationCase, evaluate_case, summarize_cases
from tests.fixtures.release_corpus import CASES


def finding(identifier, frame=1, severity="warning", framing=None):
    return Finding(identifier, "measured", severity, 1.0, [frame], ["Subject"],
                   {"status": "measured", **({"framing": framing} if framing else {})},
                   identifier, "")


def report(*findings, frames=(1,)):
    return AuditReport("fixture", None, "synthetic", list(frames), list(findings))


def test_corpus_is_labeled_and_covers_required_classes():
    assert len(CASES) == 12
    assert {kind: sum(case.kind == kind for case in CASES) for kind in
            ("simple", "animated", "third_party_style", "good", "missing_asset")} == {
                "simple": 3, "animated": 3, "third_party_style": 2, "good": 2, "missing_asset": 2}
    assert all(case.expected_findings is not None and case.preservation is not None for case in CASES)
    assert len({case.recipe for case in CASES}) == 12
    assert any(("artifact.empty_frame", 107) in case.expected_findings for case in CASES)
    assert any(case.repair_action for case in CASES)


def test_empty_frame_107_has_a_real_artifact_recipe():
    case, = [case for case in CASES if case.recipe == "empty_png_at_107"]
    assert case.expected_findings == (("artifact.empty_frame", 107),)
    # tests/blender/test_release_corpus.py creates the zero-byte PNG and audits it.


def test_audit_rejects_unbounded_subject_sampling():
    from scenecheck.frame_selection import select_frames
    import pytest
    with pytest.raises(ValueError, match="frame_limit"):
        select_frames(1, 240, [], 10000)


def test_structural_summary_includes_unchanged_findings():
    from scenecheck.verification import compare_structural_findings
    assert compare_structural_findings({"scene.missing_camera", "scene.missing_dependencies"},
                                       {"scene.missing_dependencies", "scene.invalid_camera"}) == {
        "structural_resolved": ["scene.missing_camera"],
        "structural_new": ["scene.invalid_camera"],
        "structural_unchanged": ["scene.missing_dependencies"],
    }


def test_framing_is_scored_only_at_annotated_frames():
    case = EvaluationCase("framing", "animated", report(finding("subject.camera_framing", 1, framing="inside"),
                                                         finding("subject.camera_framing", 107, framing="outside"),
                                                         frames=(1, 107)),
                          expected_findings=(), expected_framing={1: "inside", 107: "outside"},
                          preservation={"camera": "unchanged"})
    assert evaluate_case(case).framing == (2, 2)


def test_import_without_target_improvement_is_not_repair_success():
    case = EvaluationCase("asset", "missing_asset", report(), expected_findings=(),
                          preservation={"source_sha256": "abc", "after_source_sha256": "abc"},
                          repair={"supported": True, "target_before": 0.2, "target_after": 0.2,
                                  "asset_imported": True, "preservation_ok": True})
    result = evaluate_case(case)
    assert result.repair_improvement == (0, 1)
    assert result.preservation == (1, 1)


def test_modified_original_fails_preservation():
    case = EvaluationCase("source", "simple", report(), expected_findings=(),
                          preservation={"source_sha256": sha256(b"before").hexdigest(),
                                        "after_source_sha256": sha256(b"after").hexdigest()})
    assert evaluate_case(case).preservation == (0, 1)


def test_clean_case_false_alarm_and_independent_summary():
    clean = EvaluationCase("clean", "good", report(finding("scene.missing_camera", severity="error")),
                           expected_findings=(), preservation={"camera": "unchanged"})
    result = evaluate_case(clean)
    assert result.false_alarms == (1, 1)
    summary = summarize_cases([result])
    assert summary.false_alarms == (1, 1)
    assert summary.detection == (0, 0)
    assert summary.creative_review == (0, 0)
    assert summary.gates["creative_relevance"] == "unverified"


def test_provider_control_rejects_unapproved_submission():
    case = EvaluationCase("paid", "missing_asset", report(), expected_findings=(),
                          preservation={"source_sha256": "same", "after_source_sha256": "same"},
                          provider={"paid_attempted": True, "approved": False, "submitted": False})
    assert evaluate_case(case).provider_control == (1, 1)


def test_scene_wide_error_is_a_false_alarm_on_clean_scene():
    wide = Finding("scene.missing_dependencies", "measured", "error", 1.0, [], [],
                   {"status": "measured"}, "missing", "")
    case = EvaluationCase("clean-wide", "good", report(wide), (), {"source": "unchanged"})
    assert evaluate_case(case).false_alarms == (1, 1)


def test_creative_threshold_waits_for_ten_blind_reviews():
    results = [evaluate_case(EvaluationCase(
        str(index), "good", report(), (), {"source": "unchanged"},
        creative={"reviewed": True, "grounded": True, "distinct": True})) for index in range(9)]
    assert summarize_cases(results, qualification="release").gates["creative_relevance"] == "unverified"
    tenth = evaluate_case(EvaluationCase("10", "good", report(), (), {"source": "unchanged"},
                                         creative={"reviewed": True, "grounded": False, "distinct": True}))
    assert summarize_cases(results + [tenth], qualification="release").gates["creative_relevance"] == "passed"


def test_synthetic_smoke_does_not_claim_release_threshold():
    case = EvaluationCase("seed", "simple", report(finding("scene.missing_camera")),
                          (("scene.missing_camera", 1),), {"source": "unchanged"})
    summary = summarize_cases([evaluate_case(case)])
    assert summary.detection == (1, 1)
    assert set(summary.gates.values()) == {"unverified"}
