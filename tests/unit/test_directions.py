import pytest

from scenecheck.directions import validate_directions


def direction(name="Warm focus"):
    lens = 45 if name == "Warm focus" else 50
    return {"name": name, "focal_subject": "Cube", "shot_plan": "Keep Cube centered",
            "mood": "calm", "palette": "amber", "lighting": "warm key", "timing": "hold opening",
            "required_scene_changes": ["adjust key light"], "asset_gaps": ["forest backdrop"],
            "estimated_effort": "small", "scene_evidence": ["Cube in inventory at frame 1"],
            "preview_plan": {"schema_version": 1, "actions": [
                {"type": "camera", "target": "Camera", "property": "lens", "value": lens}]},
            "judgment_kind": "visual"}


def test_grounded_directions_with_typed_plans():
    result = validate_directions({"schema_version": 1, "directions": [direction(), direction("Cool focus")]})
    assert len(result) == 2 and result[0].judgment_kind == "visual"


def test_scene_evidence_required():
    item = direction()
    item["scene_evidence"] = []
    with pytest.raises(ValueError, match="scene evidence"):
        validate_directions({"schema_version": 1, "directions": [item, direction("Other")]})


def test_lighting_does_not_fix_missing_asset():
    item = direction()
    item["required_scene_changes"] = ["Lighting fixes missing forest backdrop"]
    with pytest.raises(ValueError, match="missing asset"):
        validate_directions({"schema_version": 1, "directions": [item, direction("Other")]})


def test_model_judgment_cannot_be_measured():
    item = direction()
    item["judgment_kind"] = "measured"
    with pytest.raises(ValueError, match="visual"):
        validate_directions({"schema_version": 1, "directions": [item, direction("Other")]})


def test_duplicate_typed_plans_rejected_despite_distinct_prose():
    first, second = direction(), direction("Cool focus")
    second["preview_plan"] = first["preview_plan"]
    with pytest.raises(ValueError, match="distinct.*preview plans"):
        validate_directions({"schema_version": 1, "directions": [first, second]})
