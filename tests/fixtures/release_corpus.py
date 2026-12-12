"""Versioned, independently annotated recipes for disposable Blender fixtures."""
from dataclasses import dataclass


@dataclass(frozen=True)
class CorpusLabel:
    case_id: str
    kind: str
    recipe: str
    seed: int
    expected_findings: tuple[tuple[str, int], ...]
    preservation: dict[str, str]
    expected_framing: tuple[tuple[int, str], ...] = ()
    unsupported: tuple[str, ...] = ()
    repair_action: tuple[str, str, str, tuple[float, ...] | float] | None = None
    asset_route: str | None = None


CASES = (
    CorpusLabel("simple-camera", "simple", "camera_removed", 1,
                (("scene.missing_camera", 1),), {"source": "unchanged", "subject": "unchanged"}),
    CorpusLabel("simple-placement", "simple", "static_subject_outside", 2,
                (("subject.camera_framing", 1),), {"source": "unchanged", "camera": "unchanged"},
                ((1, "outside"),), repair_action=("object", "Subject_2", "location", (0.0, 0.0, 0.0))),
    CorpusLabel("simple-color-light", "simple", "wrong_palette_and_dim_light", 3,
                (), {"source": "unchanged", "camera": "unchanged"},
                unsupported=("color_brief_compliance", "lighting_brief_compliance")),
    CorpusLabel("animated-timing", "animated", "late_subject_entry", 10,
                (("subject.camera_framing", 1),), {"source": "unchanged", "camera": "unchanged"},
                ((1, "outside"), (24, "inside")), unsupported=("timing_brief_compliance",)),
    CorpusLabel("animated-visibility", "animated", "moving_subject_exits", 11,
                (("subject.camera_framing", 48),), {"source": "unchanged", "camera": "unchanged"},
                ((1, "inside"), (48, "outside")), unsupported=("occlusion",)),
    CorpusLabel("animated-empty-107", "animated", "empty_png_at_107", 12,
                (("artifact.empty_frame", 107),), {"source": "unchanged", "camera": "unchanged"},
                unsupported=("action_timing",)),
    CorpusLabel("third-party-collection", "third_party_style", "nested_vendor_collection", 20,
                (("scene.missing_dependencies", 0),), {"source": "unchanged", "camera": "unchanged"}),
    CorpusLabel("third-party-rig", "third_party_style", "vendor_rig_off_camera", 21,
                (("subject.camera_framing", 1),), {"source": "unchanged", "camera": "unchanged"},
                ((1, "outside"),), repair_action=("object", "VendorMesh_21", "location", (0.0, 0.0, 0.0))),
    CorpusLabel("good-still", "good", "centered_still_sphere", 30,
                (), {"source": "unchanged", "camera": "unchanged"}, ((1, "inside"),)),
    CorpusLabel("good-motion", "good", "centered_motion_cone", 31,
                (), {"source": "unchanged", "camera": "unchanged"}, ((1, "inside"), (24, "inside"))),
    CorpusLabel("missing-source-asset", "missing_asset", "missing_material_image", 40,
                (("scene.missing_dependencies", 0),), {"source": "unchanged", "camera": "unchanged"},
                asset_route="search"),
    CorpusLabel("missing-generated-asset", "missing_asset", "missing_backdrop_image", 41,
                (("scene.missing_dependencies", 0),), {"source": "unchanged", "camera": "unchanged"},
                unsupported=("asset_fit",), asset_route="generation"),
)
