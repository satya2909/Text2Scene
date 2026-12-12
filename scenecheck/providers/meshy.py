"""Meshy v2 one-call Text to 3D adapter. No Blender or scene-file dependency."""

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
import re
import secrets
import tempfile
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


def generation_prompt(spec: AssetSpec) -> str:
    return f"{spec.style.strip()} {spec.subject.strip()}".strip()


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

    def __init__(self, request=None, api_key=None, download=None, store_path=None):
        self._request = request or _request
        self._api_key = api_key or (lambda: os.environ.get("MESHY_API_KEY", ""))
        self._download = download or download_glb
        self._jobs: dict[str, tuple[GenerationJob, AssetSpec]] = {}
        self._job_nonces: dict[str, str] = {}
        default_store = Path(os.environ.get("SCENECHECK_JOB_STORE") or
                             Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "SceneCheck" / "generation_jobs.json")
        self._store_path = Path(store_path) if store_path is not None else (None if request is not None else default_store)
        self._unknown: dict[str, dict] = {}
        self._load()

    def _load(self):
        path = self._store_path
        if path is None or not path.exists():
            return
        if path.stat().st_size > 256 * 1024:
            raise ValueError("Meshy job store exceeds limit")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            for item in data.get("jobs", [])[:50]:
                job = GenerationJob(**item["job"])
                spec_data = item["spec"]
                spec = AssetSpec(spec_data["subject"], spec_data["style"],
                                 tuple(spec_data["target_dimensions"]), spec_data.get("intended_use"))
                if re.fullmatch(r"[A-Za-z0-9_-]{1,128}", job.job_id):
                    self._jobs[job.job_id] = (job, spec)
                    if isinstance(item.get("reservation_nonce"), str):
                        self._job_nonces[job.job_id] = item["reservation_nonce"]
            self._unknown = {item["intent_id"]: item for item in data.get("unknown", [])[:50]
                              if isinstance(item.get("intent_id"), str)}
        except (KeyError, TypeError, ValueError):
            raise ValueError("Meshy job store is invalid") from None

    def _save(self):
        if self._store_path is None:
            return
        path = self._store_path
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {"version": 1,
                "jobs": [{"job": asdict(job), "spec": asdict(spec),
                          "reservation_nonce": self._job_nonces.get(job.job_id)}
                         for job, spec in list(self._jobs.values())[-50:]],
                "unknown": list(self._unknown.values())[-50:]}
        encoded = json.dumps(data, separators=(",", ":"))
        if len(encoded) > 256 * 1024:
            raise ValueError("Meshy job store exceeds limit")
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                         prefix=".generation-", delete=False) as temp:
            temp.write(encoded)
            temp_path = Path(temp.name)
        try:
            temp_path.replace(path)
        finally:
            temp_path.unlink(missing_ok=True)

    def estimate_generation(self, spec: AssetSpec) -> CostEstimate:
        if not isinstance(spec, AssetSpec):
            raise ValueError("Invalid asset specification")
        return CostEstimate(ESTIMATED_CREDITS, "credits", self.name, MODEL,
                            "standard geometry, 2K texture, no low-poly add-on",
                            "https://docs.meshy.ai/en/api/pricing")

    def submit_generation(self, spec: AssetSpec, grant: consent.GenerationGrant) -> GenerationJob:
        estimate = self.estimate_generation(spec)
        if self.has_unknown(spec_digest(spec)):
            raise ValueError("Previous Meshy submission outcome unknown; recover it before another paid request")
        key = self._api_key()
        if not key:
            raise ValueError("Meshy API key unavailable in companion environment")
        prompt = generation_prompt(spec)
        if len(prompt) > 800:
            raise ValueError("Meshy prompt exceeds 800 characters")
        consent.consume_generation(grant, spec_digest(spec), estimate.amount, estimate.unit)
        intent_id = secrets.token_urlsafe(12)
        self._unknown[intent_id] = {"intent_id": intent_id, "run_id": grant.run_id,
                                    "spec": asdict(spec), "estimated_cost": estimate.amount,
                                    "reservation_nonce": grant.nonce,
                                    "created_at": datetime.now(timezone.utc).isoformat()}
        self._save()
        try:
            data = self._request("POST", "/openapi/v2/text-to-3d",
                                 {"prompt": prompt, "ai_model": MODEL, "should_texture": True,
                                  "texture_model": TEXTURE_MODEL, "texture_resolution": "2k",
                                  "geometry_resolution": "standard", "add_low_poly": False,
                                  "target_formats": ["glb"]}, key)
        except Exception:
            raise ValueError("Meshy submission outcome unknown; do not resubmit. Check recovery candidates.") from None
        job_id = data.get("id") if isinstance(data, dict) else None
        if not isinstance(job_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", job_id):
            raise ValueError("Meshy submission outcome unknown; do not resubmit. Check recovery candidates.")
        job = GenerationJob(job_id, self.name, spec_digest(spec), estimate.amount, estimate.unit)
        self._jobs[job_id] = (job, spec)
        self._job_nonces[job_id] = grant.nonce
        del self._unknown[intent_id]
        self._save()
        return job

    def has_unknown(self, digest: str) -> bool:
        return any(spec_digest(AssetSpec(**item["spec"])) == digest for item in self._unknown.values())

    def reservation_nonce(self, job_id: str) -> str | None:
        return self._job_nonces.get(job_id)

    def recovery_candidates(self) -> list[dict]:
        """One bounded account-owned task page, matched to local unknown intents."""
        if not self._unknown:
            return []
        response = self._request("GET", "/openapi/v2/tasks?type=text-to-3d&page_size=20", None, self._api_key())
        rows = response.get("data", []) if isinstance(response, dict) else []
        candidates = []
        for row in rows[:20]:
            if not isinstance(row, dict) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", str(row.get("id", ""))):
                continue
            matches = self._matching_intents(row)
            if matches:
                candidates.append({"job_id": row["id"], "state": row.get("status", "unknown"),
                                   "spec_digest": spec_digest(AssetSpec(**matches[-1]["spec"]))})
        return candidates

    def _matching_intents(self, row: dict) -> list[dict]:
        input_data = row.get("input") or {}
        created_at = row.get("created_at")
        if not isinstance(input_data, dict) or type(created_at) not in (int, float):
            return []
        if input_data.get("ai_model", MODEL) != MODEL or input_data.get("texture_model", TEXTURE_MODEL) != TEXTURE_MODEL:
            return []
        matches = []
        for intent in self._unknown.values():
            try:
                intent_ms = datetime.fromisoformat(intent["created_at"]).timestamp() * 1000
                prompt = generation_prompt(AssetSpec(**intent["spec"]))
            except (KeyError, TypeError, ValueError):
                continue
            if input_data.get("prompt") == prompt and 0 <= created_at - intent_ms <= 10 * 60 * 1000:
                matches.append(intent)
        return matches

    def recover_generation(self, job_id: str) -> GenerationJob:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", job_id):
            raise ValueError("Invalid Meshy task ID")
        if job_id in self._jobs:
            return self._jobs[job_id][0]
        if not any(candidate["job_id"] == job_id for candidate in self.recovery_candidates()):
            raise ValueError("Task is not a matching account-owned recovery candidate")
        row = self._request("GET", f"/openapi/v2/tasks/{job_id}", None, self._api_key())
        if not isinstance(row, dict) or row.get("id") != job_id:
            raise ValueError("Invalid Meshy recovery task")
        matches = self._matching_intents(row)
        intent = matches[-1] if matches else None
        if intent is None:
            raise ValueError("Task does not match a pending submission")
        intent_id = intent["intent_id"]
        spec = AssetSpec(**intent["spec"])
        job = GenerationJob(job_id, self.name, spec_digest(spec), intent["estimated_cost"], "credits")
        self._jobs[job_id] = (job, spec)
        if isinstance(intent.get("reservation_nonce"), str):
            self._job_nonces[job_id] = intent["reservation_nonce"]
        del self._unknown[intent_id]
        self._save()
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
