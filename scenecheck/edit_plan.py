"""Versioned data contract for bounded SceneCheck repairs.

Transforms use local Blender units, Euler angles in radians, and positive
scale factors. Object references use exact names; assets use opaque IDs.
"""

from dataclasses import dataclass
from math import isfinite, tau
import re
from typing import Literal, cast
from unicodedata import category

from .contracts import SCHEMA_VERSION


ActionType = Literal["camera", "light", "object", "material", "keyframe_shift", "asset_placement"]
Vector3 = tuple[float, float, float]
MAX_ACTIONS = 64


@dataclass(frozen=True)
class Transform:
    location: Vector3
    rotation_euler: Vector3
    scale: Vector3


EditValue = float | int | bool | str | tuple[float, ...] | Transform


@dataclass(frozen=True)
class EditAction:
    type: ActionType
    target: str
    property: str
    value: EditValue
    material_slot: int | None = None


@dataclass(frozen=True)
class EditPlan:
    actions: tuple[EditAction, ...]
    schema_version: int = SCHEMA_VERSION


def _number(value: object, lower: float, upper: float) -> float:
    if type(value) not in (int, float) or not lower <= value <= upper or not isfinite(value):
        raise ValueError(f"Expected a finite number in [{lower}, {upper}]")
    return float(value)


def _integer(value: object, lower: int, upper: int) -> int:
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError(f"Expected an integer in [{lower}, {upper}]")
    return value


def _vector(value: object, size: int, lower: float, upper: float) -> tuple[float, ...]:
    if type(value) not in (list, tuple) or len(value) != size:
        raise ValueError(f"Expected a vector with {size} components")
    return tuple(_number(component, lower, upper) for component in value)


def _object_name(value: object) -> str:
    if (
        type(value) is not str
        or not 1 <= len(value) <= 255
        or not value.strip()
        or value in (".", "..")
        or any(not (category(char)[0] in "LMN" or char in " _.-") for char in value)
    ):
        raise ValueError("Expected a Blender object name using letters, numbers, spaces, periods, hyphens or underscores")
    return value


def _boolean(value: object) -> bool:
    if type(value) is not bool:
        raise ValueError("Expected a boolean")
    return value


_TRANSFORM = {
    "location": lambda value: _vector(value, 3, -10_000, 10_000),
    "rotation_euler": lambda value: _vector(value, 3, -tau, tau),
    "scale": lambda value: _vector(value, 3, 0.001, 100),
}


def _asset_transform(value: object) -> Transform:
    if type(value) is not dict or value.keys() != _TRANSFORM.keys():
        raise ValueError("Asset transform requires location, rotation_euler and scale")
    return Transform(**{name: validate(value[name]) for name, validate in _TRANSFORM.items()})


_PROPERTIES = {
    "camera": {
        **_TRANSFORM,
        "target": _object_name,
        "lens": lambda value: _number(value, 1, 250),
    },
    "light": {
        **_TRANSFORM,
        "energy": lambda value: _number(value, 0, 100_000),
        "color": lambda value: _vector(value, 3, 0, 1),
    },
    "object": {**_TRANSFORM, "hide_render": _boolean},
    "material": {
        "base_color": lambda value: _vector(value, 4, 0, 1),
        "roughness": lambda value: _number(value, 0, 1),
        "emission_strength": lambda value: _number(value, 0, 100),
    },
    "keyframe_shift": {"frames": lambda value: _integer(value, -1000, 1000)},
    "asset_placement": {"transform": _asset_transform},
}
_ACTION_FIELDS = {"type", "target", "property", "value"}
_ASSET_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")


def _parse_action(raw: object) -> EditAction:
    if type(raw) is not dict or not _ACTION_FIELDS <= raw.keys() <= _ACTION_FIELDS | {"material_slot"}:
        raise ValueError("Each edit needs type, target, property and value")
    kind, name = raw["type"], raw["property"]
    if type(kind) is not str or kind not in _PROPERTIES:
        raise ValueError("Unsupported edit type")
    if type(name) is not str or name not in _PROPERTIES[kind]:
        raise ValueError(f"Unsupported property for {kind}")
    target = raw["target"]
    if kind == "asset_placement":
        if type(target) is not str or _ASSET_ID.fullmatch(target) is None:
            raise ValueError("Asset placement requires an opaque asset ID")
    else:
        target = _object_name(target)
    slot = raw.get("material_slot")
    if kind == "material":
        slot = _integer(raw.get("material_slot", 0), 0, 32766)
    elif slot is not None:
        raise ValueError("material_slot is only valid for material edits")
    return EditAction(cast(ActionType, kind), target, name, _PROPERTIES[kind][name](raw["value"]), slot)


def parse_edit_plan(raw: dict) -> EditPlan:
    """Validate a versioned plan and normalize JSON arrays to immutable values."""
    version = raw.get("schema_version") if type(raw) is dict else None
    if type(version) is not int or version != SCHEMA_VERSION:
        raise ValueError("Unsupported edit plan schema version")
    if raw.keys() != {"schema_version", "actions"}:
        raise ValueError("An edit plan requires only schema_version and actions")
    actions = raw["actions"]
    if type(actions) not in (list, tuple) or len(actions) > MAX_ACTIONS:
        raise ValueError(f"Expected an array of up to {MAX_ACTIONS} edit actions")
    validated = []
    for index, action in enumerate(actions):
        try:
            validated.append(_parse_action(action))
        except ValueError as error:
            raise ValueError(f"Action {index + 1}: {error}") from error
    return EditPlan(tuple(validated))
