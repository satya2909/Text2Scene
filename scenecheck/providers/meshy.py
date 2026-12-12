"""Meshy v2 one-call Text to 3D adapter. No Blender or scene-file dependency."""

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
import re
from pathlib import Path
from urllib.request import Request, urlopen

from .. import consent
from ..asset_contracts import AssetSpec
from ..asset_transfer import download_glb, MAX_ASSET_BYTES

API = "https://api.meshy.ai"
MODEL = "meshy-7.5"
TEXTURE_MODEL = "meshy-7"
ESTIMATED_CREDITS = 30


def spec_digest(spec: AssetSpec) -> str:
    return hashlib.sha256(json.dumps(asdict(spec), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True)
class CostEstimate:
    amount: float
    unit: str
    provider: str
    model: str
    configuration: str
    pricing_url: str
    estimated: bool = True


@dataclass(frozen=True)
class GenerationJob:
    job_id: str
    provider: str
    spec_digest: str
    estimated_cost: float
    unit: str


@dataclass(frozen=True)
class GenerationStatus:
    job_id: str
    state: str
    progress: int | None
    actual_cost: float | None
    unit: str
    error: str | None = None


@dataclass(frozen=True)
class AssetFile:
    path: Path
    sha256: str
    provider: str
    job_id: str
    prompt: str
    usage_terms: str
    estimated_cost: float
    actual_cost: float | None
    unit: str
    format: str = "glb"


def _request(method: str, path: str, payload: dict | None, key: str) -> dict:
    body = json.dumps(payload).encode() if payload is not None else None
    request = Request(API + path, data=body,
                      headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
                      method=method)
    try:
        with urlopen(request, timeout=30) as response:
            content = response.read(1024 * 1024 + 1)
    except Exception as error:
        # HTTP exception strings can include request details. Never echo them.
        raise ValueError("Meshy request failed") from None
    if len(content) > 1024 * 1024:
        raise ValueError("Meshy response too large")
    try:
        return json.loads(content) if content else {}
    except (ValueError, UnicodeDecodeError):
        raise ValueError("Invalid Meshy response") from None


class MeshyProvider:
    name = "Meshy"

    def __init__(self, request=None, api_key=None, download=None):
        self._request = request or _request
        self._api_key = api_key or (lambda: os.environ.get("MESHY_API_KEY", ""))
        self._download = download or download_glb
        self._jobs: dict[str, tuple[GenerationJob, AssetSpec]] = {}

    def estimate_generation(self, spec: AssetSpec) -> CostEstimate:
        if not isinstance(spec, AssetSpec):
            raise ValueError("Invalid asset specification")
        return CostEstimate(ESTIMATED_CREDITS, "credits", self.name, MODEL,
                            "standard geometry, 2K texture, no low-poly add-on",
                            "https://docs.meshy.ai/en/api/pricing")

    def submit_generation(self, spec: AssetSpec, grant: consent.GenerationGrant) -> GenerationJob:
        estimate = self.estimate_generation(spec)
        consent.consume_generation(grant, spec_digest(spec), estimate.amount, estimate.unit)
        key = self._api_key()
        if not key:
            raise ValueError("Meshy API key unavailable in companion environment")
        prompt = f"{spec.style.strip()} {spec.subject.strip()}".strip()
        if len(prompt) > 800:
            raise ValueError("Meshy prompt exceeds 800 characters")
        data = self._request("POST", "/openapi/v2/text-to-3d",
                             {"prompt": prompt, "ai_model": MODEL, "should_texture": True,
                              "texture_model": TEXTURE_MODEL, "texture_resolution": "2k",
                              "geometry_resolution": "standard", "add_low_poly": False,
                              "target_formats": ["glb"]}, key)
        job_id = data.get("id") if isinstance(data, dict) else None
        if not isinstance(job_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", job_id):
            raise ValueError("Meshy did not return a task ID; check provider account before retrying")
        job = GenerationJob(job_id, self.name, spec_digest(spec), estimate.amount, estimate.unit)
        self._jobs[job_id] = (job, spec)
        return job

    def _known(self, job_id: str):
        if job_id not in self._jobs:
            raise ValueError("Unknown generation job")
        return self._jobs[job_id]

    def _task(self, job_id: str) -> dict:
        self._known(job_id)
        data = self._request("GET", f"/openapi/v2/tasks/{job_id}", None, self._api_key())
        if not isinstance(data, dict) or data.get("id") != job_id:
            raise ValueError("Invalid Meshy task response")
        return data

    def poll_generation(self, job_id: str) -> GenerationStatus:
        data = self._task(job_id)
        state = {"PENDING": "pending", "IN_PROGRESS": "in_progress", "SUCCEEDED": "succeeded",
                 "FAILED": "failed", "EXPIRED": "failed", "CANCELED": "cancelled"}.get(data.get("status"), "unknown")
        progress = data.get("progress")
        if type(progress) is not int or not 0 <= progress <= 100:
            progress = None
        charge = data.get("consumed_credits")
        if type(charge) not in (int, float) or charge < 0:
            charge = None
        return GenerationStatus(job_id, state, progress, charge, "credits",
                                "Provider task failed" if state == "failed" else None)

    def cancel_generation(self, job_id: str) -> GenerationStatus:
        status = self.poll_generation(job_id)
        if status.state != "pending":
            return GenerationStatus(job_id, status.state, status.progress, status.actual_cost, "credits",
                                    "Meshy cannot cancel a started task; credits may already be charged")
        self._request("DELETE", f"/openapi/v2/tasks/{job_id}", None, self._api_key())
        return GenerationStatus(job_id, "cancelled", None, None, "credits")

    def download_generation(self, job_id: str, directory: Path) -> AssetFile:
        job, spec = self._known(job_id)
        data = self._task(job_id)
        if data.get("status") != "SUCCEEDED":
            raise ValueError("Generation is not complete")
        output = data.get("output") or {}
        url = (output.get("model_urls") or {}).get("glb")
        if not isinstance(url, str):
            raise ValueError("Generated GLB is unavailable")
        directory = Path(directory).resolve()
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{job_id}.glb"
        if path.exists():
            raise ValueError("Generated asset destination already exists")
        self._download(url, path, MAX_ASSET_BYTES)
        if path.stat().st_size > MAX_ASSET_BYTES or path.read_bytes()[:4] != b"glTF":
            path.unlink(missing_ok=True)
            raise ValueError("Generated GLB invalid or too large")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        charge = data.get("consumed_credits")
        return AssetFile(path, digest, self.name, job_id, f"{spec.style} {spec.subject}".strip(),
                         "Review Meshy account terms before inclusion in saved .blend", job.estimated_cost,
                         charge if type(charge) in (int, float) else None, "credits")


def estimate_generation(spec: AssetSpec) -> CostEstimate:
    return MeshyProvider().estimate_generation(spec)
