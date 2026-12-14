"""Search-only asset contracts. Eligibility is a filter, not a legal determination."""

from dataclasses import dataclass, replace
import math
import re


@dataclass(frozen=True)
class AssetSpec:
    subject: str
    style: str
    target_dimensions: tuple[float, float, float]
    intended_use: str | None = None

    def __post_init__(self):
        if not self.subject.strip() or len(self.subject) > 100:
            raise ValueError("subject must contain 1-100 characters")
        if len(self.style) > 100:
            raise ValueError("style must contain at most 100 characters")
        if len(self.target_dimensions) != 3 or any(
            not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0
            for value in self.target_dimensions
        ):
            raise ValueError("target_dimensions must be three positive finite numbers")


@dataclass(frozen=True)
class AssetRights:
    """Provider-verified rights for inclusion in a saved scene copy."""

    allows_commercial: bool
    allows_redistribution: bool
    requires_attribution: bool
    attribution_text: str = ""


@dataclass(frozen=True)
class AssetCandidate:
    provider: str
    asset_id: str
    name: str
    source_url: str
    usage_terms: str | None
    attribution_requirements: str
    format: str
    style: str = ""
    description: str = ""
    dimensions: tuple[float, float, float] | None = None
    ranking_reason: str = ""
    eligibility: str = "unresolved_terms"
    source_rank: int = 0
    rights: AssetRights | None = None


def eligibility_state(candidate: AssetCandidate, intended_use: str | None) -> str:
    rights = candidate.rights
    if not candidate.usage_terms or not candidate.usage_terms.strip() or rights is None:
        return "unresolved_terms"
    if not rights.allows_redistribution:
        return "incompatible_terms"
    if rights.requires_attribution and (not rights.attribution_text.strip()
                                         or rights.attribution_text.strip() != candidate.attribution_requirements.strip()):
        return "unresolved_terms"
    if not rights.allows_commercial:
        # Free-text descriptions cannot prove non-commercial use. Explicitly
        # commercial requests conflict; every other description needs review.
        use = (intended_use or "").strip().lower()
        if re.search(r"\bcommercial\b", use) and not re.search(r"\bnon[\s-]?commercial\b", use):
            return "incompatible_terms"
        return "unresolved_use"
    return "eligible"


def eligible(candidate: AssetCandidate, intended_use: str | None) -> bool:
    return eligibility_state(candidate, intended_use) == "eligible"


def rank_candidates(candidates: list[AssetCandidate], spec: AssetSpec) -> list[AssetCandidate]:
    style_words = set(re.findall(r"\w+", spec.style.lower()))

    def score(candidate):
        state = eligibility_state(candidate, spec.intended_use)
        haystack = " ".join((candidate.style, candidate.name, candidate.description)).lower()
        match = sum(word in haystack for word in style_words)
        size_fit = 0
        if candidate.dimensions:
            size_fit = -sum(abs(math.log(actual / target)) for actual, target in zip(
                candidate.dimensions, spec.target_dimensions))
        return (state == "eligible", match, candidate.dimensions is not None,
                size_fit, -candidate.source_rank)

    result = []
    for candidate in sorted(candidates, key=score, reverse=True):
        state = eligibility_state(candidate, spec.intended_use)
        style_match = bool(style_words and any(word in (
            candidate.style + " " + candidate.name + " " + candidate.description
        ).lower() for word in style_words))
        reason = ("Clear compatible terms" if state == "eligible" else "Terms or use need review")
        reason += "; style matches" if style_match else "; style not confirmed"
        reason += "; size compared with target" if candidate.dimensions else "; size unverified"
        reason += f"; source search rank {candidate.source_rank + 1}"
        result.append(replace(candidate, eligibility=state, ranking_reason=reason))
    return result
