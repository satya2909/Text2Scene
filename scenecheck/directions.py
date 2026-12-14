"""Validation for assistant-authored visual directions and typed preview plans."""

from dataclasses import dataclass
import re

from .contracts import SCHEMA_VERSION
from .edit_plan import EditPlan, parse_edit_plan


@dataclass(frozen=True)
class ArtDirection:
    name: str
    focal_subject: str
    shot_plan: str
    mood: str
    palette: str
    lighting: str
    timing: str
    required_scene_changes: tuple[str, ...]
    asset_gaps: tuple[str, ...]
    estimated_effort: str
    scene_evidence: tuple[str, ...]
    preview_plan: EditPlan
    judgment_kind: str = "visual"


_TEXT = ("name", "focal_subject", "shot_plan", "mood", "palette", "lighting", "timing", "estimated_effort")
_LIST = ("required_scene_changes", "asset_gaps", "scene_evidence")
_FIX = re.compile(r"\b(fix(?:es|ed)?|resolv(?:e|es|ed)|replace(?:s|d)?|add(?:s|ed)?)\b", re.I)
_MISSING = re.compile(r"\b(missing|absent|asset gap|asset gaps)\b", re.I)
_LIGHT = re.compile(r"\b(light|lighting|exposure|shadow)\b", re.I)


def validate_directions(raw: dict) -> list[ArtDirection]:
    if type(raw) is not dict or type(raw.get("schema_version")) is not int or raw["schema_version"] != SCHEMA_VERSION:
        raise ValueError("Unsupported directions schema version")
    items = raw.get("directions")
    if type(items) is not list or not 2 <= len(items) <= 3:
        raise ValueError("Propose two or three directions")
    directions = []
    names = set()
    for item in items:
        if type(item) is not dict or set(item) != set(_TEXT + _LIST + ("preview_plan", "judgment_kind")):
            raise ValueError("Direction fields are incomplete or unsupported")
        for key in _TEXT:
            if type(item[key]) is not str or not 1 <= len(item[key].strip()) <= 500:
                raise ValueError(f"Direction {key} requires concise text")
        for key in _LIST:
            value = item[key]
            if type(value) is not list or len(value) > 12 or any(type(v) is not str or not 1 <= len(v.strip()) <= 500 for v in value):
                raise ValueError(f"Direction {key} requires concise text entries")
        if not item["scene_evidence"]:
            raise ValueError("Each direction requires scene evidence")
        if item["judgment_kind"] != "visual":
            raise ValueError("Assistant judgments must be labeled visual")
        if item["name"] in names:
            raise ValueError("Directions need distinct names")
        names.add(item["name"])
        claims = " ".join([item["shot_plan"], item["lighting"], *item["required_scene_changes"]])
        if item["asset_gaps"] and _FIX.search(claims) and _MISSING.search(claims) and _LIGHT.search(claims):
            raise ValueError("Lighting cannot fix a missing asset")
        plan = parse_edit_plan(item["preview_plan"])
        if not plan.actions:
            raise ValueError("Each direction needs a nonempty typed preview plan")
        directions.append(ArtDirection(**{key: item[key] for key in _TEXT},
                                       **{key: tuple(item[key]) for key in _LIST},
                                       preview_plan=plan))
    if directions[0].preview_plan == directions[1].preview_plan:
        raise ValueError("The first two directions need distinct typed preview plans; change a supported edit value or target")
    return directions
