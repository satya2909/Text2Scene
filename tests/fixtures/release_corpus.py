"""Versioned labels for synthetic case classes; evidence is produced by test runners."""
from dataclasses import dataclass


@dataclass(frozen=True)
class CorpusLabel:
    case_id: str
    kind: str
    seed: int
    expected_findings: tuple[tuple[str, int], ...]
    preservation: dict[str, str]
    target_frame: int = 1
    asset_route: str | None = None
    expected_framing: tuple[tuple[int, str], ...] = ()


CASES = tuple(CorpusLabel(f"simple-{i}", "simple", i,
                           (("scene.missing_camera", 1),), {"source": "unchanged"}) for i in range(3)) + tuple(
    CorpusLabel(f"animated-{i}", "animated", 10 + i,
                (("subject.camera_framing", 1),), {"source": "unchanged"},
                expected_framing=((1, "outside"),)) for i in range(3)) + tuple(
    CorpusLabel(f"third-party-{i}", "third_party_style", 20 + i,
                (("scene.missing_dependencies", 0),), {"source": "unchanged"}) for i in range(2)) + tuple(
    CorpusLabel(f"good-{i}", "good", 30 + i, (), {"source": "unchanged"}) for i in range(2)) + (
    CorpusLabel("missing-source-asset", "missing_asset", 40,
                (("scene.missing_dependencies", 0),), {"source": "unchanged"}, asset_route="search"),
    CorpusLabel("missing-generated-asset", "missing_asset", 41,
                (("scene.missing_dependencies", 0),), {"source": "unchanged"}, asset_route="generation"),
)
