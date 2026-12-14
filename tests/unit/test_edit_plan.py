from dataclasses import asdict

import pytest

from scenecheck.edit_plan import parse_edit_plan


def parse(action):
    return parse_edit_plan({"schema_version": 1, "actions": [action]})


@pytest.mark.parametrize(
    ("kind", "property_name", "value", "expected"),
    [
        ("camera", "target", "Focus.001", "Focus.001"),
        ("camera", "lens", 55, 55.0),
        ("light", "color", [1, 0.5, 0], (1, 0.5, 0)),
        ("object", "location", [1, -2, 3], (1, -2, 3)),
        ("object", "hide_render", True, True),
        ("material", "base_color", [1, 0, 0, 1], (1, 0, 0, 1)),
        ("material", "emission_strength", 1.5, 1.5),
        ("keyframe_shift", "frames", -2, -2),
    ],
)
def test_typed_action_round_trips_as_versioned_data(kind, property_name, value, expected):
    action = {"type": kind, "target": "Sujét 01", "property": property_name, "value": value}
    plan = parse(action)
    assert plan.actions[0].target == "Sujét 01"
    assert plan.actions[0].value == expected
    assert parse_edit_plan(asdict(plan)) == plan


def test_asset_placement_accepts_identifier_and_bounded_transform():
    action = {
        "type": "asset_placement", "target": "asset-42", "property": "transform",
        "value": {"location": [1, 2, 3], "rotation_euler": [0, 0, 0], "scale": [1, 1, 1]},
    }
    plan = parse(action)
    assert plan.actions[0].value.scale == (1, 1, 1)
    assert parse_edit_plan(asdict(plan)) == plan


@pytest.mark.parametrize(
    "action",
    [
        {"type": "object", "target": "Cube", "property": "vertices", "value": [0, 0, 0]},
        {"type": "rigging", "target": "Armature", "property": "scale", "value": [1, 1, 1]},
        {"type": "camera", "property": "lens", "value": 55},
        {"type": "camera", "target": "Camera", "property": "lens", "value": float("inf")},
        {"type": "camera", "target": "Camera", "property": "lens", "value": 10 ** 500},
        {"type": "light", "target": "Light", "property": "color", "value": [float("nan"), 1, 1]},
        {"type": "material", "target": "Cube", "property": "roughness", "value": 1.1},
        {"type": "material", "target": "Cube", "property": "roughness", "value": True},
        {"type": "material", "target": "Cube", "property": "roughness", "value": 0.5, "material_slot": -1},
        {"type": "object", "target": "Cube", "property": "hide_render", "value": 1},
        {"type": "light", "target": "C:/Light.blend", "property": "energy", "value": 5},
        {"type": "camera", "target": "Camera", "property": "target", "value": "__import__('os')"},
        {"type": "asset_placement", "target": "../model.glb", "property": "transform", "value": {}},
        {"type": "camera", "target": "Camera", "property": "lens", "value": 55, "file": "fixture.blend"},
        {"type": "keyframe_shift", "target": "Cube", "property": "frames", "value": 1001},
    ],
)
def test_rejects_unsupported_fields_and_values(action):
    with pytest.raises(ValueError):
        parse(action)


@pytest.mark.parametrize("version", [None, True, 1.0, 2])
def test_requires_exact_schema_version(version):
    with pytest.raises(ValueError, match="schema version"):
        parse_edit_plan({"schema_version": version, "actions": []})
