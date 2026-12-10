"""Ephemeral Blender-side consent. Only the active run may release data or approve a copy."""

from dataclasses import dataclass
from pathlib import Path
import re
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


_active: RunGrant | None = None
_save: SaveGrant | None = None
_media: dict[str, tuple[str, bytes]] = {}


def end_run() -> None:
    global _active, _save
    _active = _save = None
    _media.clear()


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


def approve_save(run_id: str, plan_digest: str, destination: str) -> SaveGrant:
    """Issue a local approval for the SHA-256 of the reviewed plan and absolute copy path."""
    global _save
    if _active is None or run_id != _active.run_id:
        raise ValueError("Run expired.")
    if not re.fullmatch("[0-9a-f]{64}", plan_digest):
        raise ValueError("Expected a SHA-256 plan digest.")
    path = Path(destination)
    if not path.is_absolute() or path.suffix.lower() != ".blend":
        raise ValueError("Choose an absolute .blend destination.")
    _save = SaveGrant(run_id, plan_digest, str(path.resolve()))
    return _save


def authorize_save(grant: SaveGrant, run_id: str, plan_digest: str, destination: str) -> bool:
    return (grant is _save and grant is not None and _active is not None
            and grant.run_id == run_id == _active.run_id and grant.plan_digest == plan_digest
            and Path(destination).is_absolute() and str(Path(destination).resolve()) == grant.destination)
