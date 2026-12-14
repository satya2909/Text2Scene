"""Ephemeral Blender-side consent. Only the active run may release data or approve a copy."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import hashlib
import re
import secrets
import math
from typing import Literal

from .contracts import AuditReport, new_run_id


MediaMode = Literal["local", "hosted"]
MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".webp": "image/webp", ".mp4": "video/mp4"}
MAX_MEDIA_BYTES = 8 * 1024 * 1024
MAX_MEDIA_FILES = 9
MAX_TOTAL_BYTES = 24 * 1024 * 1024


@dataclass(frozen=True)
class RunGrant:
    run_id: str
    mode: MediaMode
    allowed_media: tuple[str, ...]


@dataclass(frozen=True)
class SaveGrant:
    run_id: str
    plan_digest: str
    destination: str
    asset_review_digests: tuple[str, ...] = ()
    reviewed_assets: tuple["AssetRightsReview", ...] = ()


@dataclass(frozen=True)
class AssetRightsReview:
    run_id: str
    file_sha256: str
    intended_use: str
    usage_terms: str
    attribution: str
    decision_id: str


@dataclass(frozen=True)
class GenerationGrant:
    run_id: str
    spec_digest: str
    max_cost: float
    unit: str
    expires_at: datetime
    nonce: str


_active: RunGrant | None = None
_save: SaveGrant | None = None
_asset_reviews: dict[str, AssetRightsReview] = {}
_preview_names: set[str] = set()
_media: dict[str, tuple[str, bytes]] = {}
_generation: dict[str, GenerationGrant] = {}
_run_budget = 0.0
_reserved: dict[str, float] = {}
_job_grants: dict[str, str] = {}


def end_run() -> None:
    global _active, _save, _run_budget
    _active = _save = None
    _media.clear()
    _asset_reviews.clear()
    _preview_names.clear()
    _generation.clear()
    _reserved.clear()
    _job_grants.clear()
    _run_budget = 0.0


def approve_generation(run_id: str, spec_digest: str, max_cost: float, unit: str,
                       run_budget: float = 90) -> GenerationGrant:
    """Issue a single-use, five-minute permit from a Blender UI action."""
    if _active is None or run_id != _active.run_id:
        raise ValueError("Run expired")
    if not re.fullmatch(r"[0-9a-f]{64}", spec_digest):
        raise ValueError("Expected a SHA-256 specification digest")
    if type(max_cost) not in (int, float) or not math.isfinite(max_cost) or max_cost <= 0:
        raise ValueError("Maximum cost must be positive")
    if unit != "credits":
        raise ValueError("Meshy approvals use credits")
    global _run_budget
    if type(run_budget) not in (int, float) or not math.isfinite(run_budget) or not 1 <= run_budget <= 300:
        raise ValueError("Run budget must be 1-300 credits")
    if _run_budget and run_budget != _run_budget:
        raise ValueError("Run budget is fixed for this run")
    _run_budget = float(run_budget)
    for nonce, prior in tuple(_generation.items()):
        if prior.run_id == run_id and prior.spec_digest == spec_digest:
            del _generation[nonce]
    grant = GenerationGrant(run_id, spec_digest, float(max_cost), unit,
                            datetime.now(timezone.utc) + timedelta(minutes=5), secrets.token_urlsafe(24))
    _generation[grant.nonce] = grant
    return grant


def register_generation_grant(grant: GenerationGrant) -> None:
    """Companion registers only a permit received through the authenticated Blender RPC."""
    _generation[grant.nonce] = grant


def consume_generation(grant: GenerationGrant, digest: str, amount: float, unit: str) -> None:
    if (not isinstance(grant, GenerationGrant) or _generation.get(grant.nonce) != grant
            or grant.spec_digest != digest or grant.unit != unit or amount > grant.max_cost
            or datetime.now(timezone.utc) >= grant.expires_at):
        raise ValueError("Generation approval missing, changed, expired or over budget")
    del _generation[grant.nonce]


def release_generation(run_id: str, digest: str, amount: float, unit: str) -> GenerationGrant:
    """Release one Blender-approved permit to the companion after exact checks."""
    grant = next((item for item in reversed(tuple(_generation.values()))
                  if item.run_id == run_id and item.spec_digest == digest), None)
    if type(amount) not in (int, float) or not math.isfinite(amount) or amount <= 0:
        raise ValueError("Invalid estimate")
    if sum(_reserved.values()) + amount > _run_budget:
        raise ValueError("Run generation budget exceeded")
    consume_generation(grant, digest, amount, unit)
    _reserved[grant.nonce] = float(amount)
    return grant


def bind_generation_job(nonce: str, job_id: str) -> None:
    if nonce not in _reserved or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", job_id):
        raise ValueError("Unknown generation reservation")
    _job_grants[job_id] = nonce


def reconcile_generation(job_id: str, actual_cost: float) -> None:
    nonce = _job_grants.get(job_id)
    if nonce is None or type(actual_cost) not in (int, float) or not math.isfinite(actual_cost) or actual_cost < 0:
        raise ValueError("Unknown generation charge")
    _reserved[nonce] = float(actual_cost)


def generation_budget() -> dict:
    return {"limit": _run_budget, "reserved": sum(_reserved.values()), "unit": "credits"}


def begin_run(mode: MediaMode, allowed_media: list[str]) -> RunGrant:
    """Called from Blender. Snapshot exactly the selected files at approval time."""
    global _active
    end_run()
    if mode not in ("local", "hosted") or (mode == "local" and allowed_media):
        raise ValueError("Choose hosted analysis to share media.")
    if len(allowed_media) > MAX_MEDIA_FILES:
        raise ValueError("Select at most nine media files.")
    media = {}
    total = 0
    for filename in allowed_media:
        path = Path(filename)
        mime = MEDIA_TYPES.get(path.suffix.lower())
        if not path.is_absolute() or not mime or path.name in media or not path.is_file():
            raise ValueError("Select existing PNG, JPEG, WebP or MP4 files with distinct names.")
        limit = min(MAX_MEDIA_BYTES, MAX_TOTAL_BYTES - total)
        with path.open("rb") as source:
            data = source.read(limit + 1)
        if not data or len(data) > limit:
            raise ValueError("Select nonempty files up to 8 MiB each and 24 MiB total.")
        total += len(data)
        media[path.name] = (mime, data)
    _media.update(media)
    _active = RunGrant(new_run_id(), mode, tuple(media))
    return _active


def authorize_report(grant: RunGrant, report: AuditReport) -> bool:
    return grant is _active and grant is not None and grant.mode == "hosted" and grant.run_id == report.run_id


def read_media(grant: RunGrant, run_id: str, name: str) -> tuple[str, bytes] | None:
    if grant is _active and grant is not None and grant.mode == "hosted" and grant.run_id == run_id:
        return _media.get(name)
    return None


def approve_asset_rights(run_id: str, file_sha256: str, intended_use: str,
                         usage_terms: str, attribution: str) -> AssetRightsReview:
    """Record an explicit Blender-side inclusion decision for exact file bytes and use."""
    if _active is None or run_id != _active.run_id:
        raise ValueError("Run expired")
    if not re.fullmatch(r"[0-9a-f]{64}", file_sha256):
        raise ValueError("Expected asset SHA-256")
    if not intended_use.strip() or not usage_terms.strip() or len(intended_use) > 500 or len(usage_terms) > 2000 or len(attribution) > 2000:
        raise ValueError("Review needs intended use and full terms")
    review = AssetRightsReview(run_id, file_sha256, intended_use, usage_terms, attribution, secrets.token_urlsafe(24))
    _asset_reviews[review.decision_id] = review
    return review


def authorize_asset_rights(review: AssetRightsReview, run_id: str, file_sha256: str,
                           intended_use: str, usage_terms: str) -> bool:
    return (type(review) is AssetRightsReview and _asset_reviews.get(review.decision_id) is review
            and _active is not None and review.run_id == run_id == _active.run_id
            and review.file_sha256 == file_sha256 and review.intended_use == intended_use
            and review.usage_terms == usage_terms)


def current_asset_rights_review(file_sha256: str, intended_use: str,
                                usage_terms: str) -> AssetRightsReview | None:
    if _active is None:
        return None
    return next((review for review in reversed(tuple(_asset_reviews.values()))
                 if authorize_asset_rights(review, _active.run_id, file_sha256,
                                           intended_use, usage_terms)), None)


def approve_save(run_id: str, plan_digest: str, destination: str,
                 asset_reviews: tuple[AssetRightsReview, ...] = ()) -> SaveGrant:
    """Issue a local approval for the SHA-256 of the reviewed plan and absolute copy path."""
    global _save
    if _active is None or run_id != _active.run_id:
        raise ValueError("Run expired.")
    if not re.fullmatch("[0-9a-f]{64}", plan_digest):
        raise ValueError("Expected a SHA-256 plan digest.")
    path = Path(destination)
    if not path.is_absolute() or path.suffix.lower() != ".blend":
        raise ValueError("Choose an absolute .blend destination.")
    if any(type(review) is not AssetRightsReview or _asset_reviews.get(review.decision_id) is not review
           or review.run_id != run_id for review in asset_reviews):
        raise ValueError("Asset rights review is missing or stale")
    _save = SaveGrant(run_id, plan_digest, str(path.resolve()),
                      tuple(sorted(r.decision_id for r in asset_reviews)), asset_reviews)
    return _save


def authorize_save(grant: SaveGrant, run_id: str, plan_digest: str, destination: str) -> bool:
    return (grant is _save and grant is not None and _active is not None
            and grant.run_id == run_id == _active.run_id and grant.plan_digest == plan_digest
            and Path(destination).is_absolute() and str(Path(destination).resolve()) == grant.destination)

def current_run() -> RunGrant | None:
    """Return the active Blender-side consent, including offline local runs."""
    return _active


def share_reviewed_frames(grant: RunGrant, images: list[dict]) -> RunGrant:
    """Blender-only review of a single preview set. Keep the initial reference selection."""
    global _active
    if grant is None or grant is not _active or grant.mode != "hosted":
        raise ValueError("Start hosted analysis in Blender to share reviewed frames")
    if not 1 <= len(images) <= 3:
        raise ValueError("Choose one reviewed set of up to three frames")
    media = {name: value for name, value in _media.items() if name not in _preview_names}
    names = set()
    total = sum(len(data) for _, data in media.values())
    for image in images:
        path = Path(image["path"])
        if (not path.is_absolute() or path.suffix.lower() != ".png" or path.name in media
                or len(media) >= MAX_MEDIA_FILES):
            raise ValueError("Preview conflicts with the current media selection")
        limit = min(MAX_MEDIA_BYTES, MAX_TOTAL_BYTES - total)
        with path.open("rb") as source:
            data = source.read(limit + 1)
        if not data or len(data) > limit or hashlib.sha256(data).hexdigest() != image["sha256"]:
            raise ValueError("Reviewed frame changed or exceeds the media limit")
        media[path.name] = ("image/png", data)
        total += len(data)
        names.add(path.name)
    _media.clear()
    _media.update(media)
    _preview_names.clear()
    _preview_names.update(names)
    _active = RunGrant(grant.run_id, grant.mode, tuple(media))
    return _active
