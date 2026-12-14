"""Stdio MCP companion. Set SCENECHECK_PORT and SCENECHECK_TOKEN for this Blender session."""

import json
import os
import re
import socket
import base64
from pathlib import Path
import tempfile
from datetime import datetime
import anyio
from dataclasses import asdict

from mcp.server.fastmcp import FastMCP, Image

from .contracts import SCHEMA_VERSION
from .asset_contracts import AssetSpec
from .providers.polyhaven import API_CREDIT, API_CREDIT_URL, MAX_RESULTS, search_assets as search_polyhaven
from .providers.meshy import MeshyProvider, spec_digest, generation_prompt
from .asset_transfer import checked_run_directory
from .consent import GenerationGrant, register_generation_grant
from .directions import validate_directions
from .reference import ReferenceFrame, sample_reference, reference_duration
from .rpc import MAX_REQUEST, MAX_RESPONSE, RPC_TIMEOUT


server = FastMCP("SceneCheck")
_generation_provider = MeshyProvider()


def _asset_spec(subject, style, target_dimensions, intended_use):
    return AssetSpec(subject, style, tuple(target_dimensions), intended_use)


@server.tool()
async def estimate_generation(subject: str, style: str, target_dimensions: list[float],
                              intended_use: str | None = None) -> dict:
    """Preview one Meshy charge and exact specification digest before Blender approval."""
    spec = _asset_spec(subject, style, target_dimensions, intended_use)
    estimate = _generation_provider.estimate_generation(spec)
    if _generation_provider.has_unknown(spec_digest(spec)):
        raise ValueError("Previous Meshy submission outcome unknown; recover it before another paid request")
    staged = (await _call("stage_generation", {"spec": asdict(spec)}))["result"]
    return {**asdict(estimate), "spec": asdict(spec), "spec_digest": spec_digest(spec),
            "outgoing_prompt": generation_prompt(spec), "run_budget": staged["budget"],
            "action": "One Meshy Text to 3D task sends this subject and style to Meshy",
            "approval": "Review the staged estimate in Blender's Approve One Meshy Generation dialog"}


@server.tool()
async def submit_generation(subject: str, style: str, target_dimensions: list[float],
                            intended_use: str | None = None) -> dict:
    """Submit once after Blender's exact-digest, credit-capped approval."""
    spec = _asset_spec(subject, style, target_dimensions, intended_use)
    estimate = _generation_provider.estimate_generation(spec)
    if _generation_provider.has_unknown(spec_digest(spec)):
        raise ValueError("Previous Meshy submission outcome unknown; recover it before another paid request")
    result = (await _call("consume_generation", {"digest": spec_digest(spec),
                                                  "amount": estimate.amount, "unit": estimate.unit}))["result"]
    grant = GenerationGrant(result["run_id"], result["spec_digest"], result["max_cost"],
                            result["unit"], datetime.fromisoformat(result["expires_at"]), result["nonce"])
    register_generation_grant(grant)
    job = await anyio.to_thread.run_sync(_generation_provider.submit_generation, spec, grant)
    try:
        budget = (await _call("bind_generation_job", {"nonce": grant.nonce, "job_id": job.job_id}))["result"]
    except ValueError:
        budget = None
    return {**asdict(job), "run_budget": budget}


@server.tool()
async def poll_generation(job_id: str) -> dict:
    """Read a known Meshy task's status and actual consumed credits if reported."""
    status = await anyio.to_thread.run_sync(_generation_provider.poll_generation, job_id)
    budget = None
    if status.actual_cost is not None:
        try:
            nonce = _generation_provider.reservation_nonce(job_id)
            if nonce:
                await _call("bind_generation_job", {"nonce": nonce, "job_id": job_id})
            budget = (await _call("reconcile_generation", {"job_id": job_id,
                                                           "actual_cost": status.actual_cost}))["result"]
        except ValueError:
            pass
    return {**asdict(status), "run_budget": budget}


@server.tool()
async def cancel_generation(job_id: str) -> dict:
    """Delete a pending Meshy task; Meshy cannot cancel a task already in progress."""
    status = await anyio.to_thread.run_sync(_generation_provider.cancel_generation, job_id)
    if status.state == "cancelled":
        try:
            await _call("reconcile_generation", {"job_id": job_id, "actual_cost": 0})
        except ValueError:
            pass
    return asdict(status)


@server.tool()
async def generation_recovery_candidates() -> list[dict]:
    """List possible tasks for manual account review; no unknown intent is auto-bound."""
    return await anyio.to_thread.run_sync(_generation_provider.recovery_candidates)


@server.tool()
async def recover_generation(job_id: str) -> dict:
    """Read a locally known task; unknown-outcome candidates require manual account review."""
    job = await anyio.to_thread.run_sync(_generation_provider.recover_generation, job_id)
    nonce = _generation_provider.reservation_nonce(job_id)
    if nonce:
        try:
            await _call("bind_generation_job", {"nonce": nonce, "job_id": job_id})
        except ValueError:
            pass
    return asdict(job)


@server.tool()
async def download_generation(job_id: str) -> dict:
    """Download a completed GLB after separate Blender approval, capped at 64 MiB."""
    destination = (await _call("consume_asset_download", {"job_id": job_id}))["result"]
    directory = checked_run_directory(Path(destination["run_root"]), Path(destination["directory"]))
    asset = await anyio.to_thread.run_sync(_generation_provider.download_generation, job_id, directory)
    recorded = (await _call("record_generated_download", {"download_nonce": destination["download_nonce"],
                                                          "asset": {**asdict(asset), "path": str(asset.path)}}))["result"]
    if recorded["job_id"] != asset.job_id or recorded["sha256"] != asset.sha256:
        raise ValueError("Generated download registration did not match provider result")
    return {**asdict(asset), "path": str(asset.path)}


@server.tool()
async def search_assets(subject: str, style: str, target_dimensions: list[float],
                        intended_use: str | None = None, limit: int = 5) -> dict:
    """Search public Poly Haven models. Search is read-only; review format and terms before import."""
    spec = AssetSpec(subject, style, tuple(target_dimensions), intended_use)
    if type(limit) is not int or not 1 <= limit <= MAX_RESULTS:
        raise ValueError(f"limit must be 1-{MAX_RESULTS}")
    await _call("consume_asset_search", {"subject": spec.subject})
    candidates = await anyio.to_thread.run_sync(search_polyhaven, spec, limit)
    return {"provider": "Poly Haven", "api_credit": API_CREDIT,
            "api_credit_url": API_CREDIT_URL,
            "asset_license_note": "Published Poly Haven assets are CC0; this API credit is a service-use condition.",
            "candidates": [asdict(candidate) for candidate in candidates]}


def _call_sync(operation, arguments):
    try:
        port = int(os.environ["SCENECHECK_PORT"])
        token = os.environ["SCENECHECK_TOKEN"]
    except (ValueError, KeyError):
        raise ValueError("Configure SCENECHECK_PORT and SCENECHECK_TOKEN for the Blender session") from None
    request = json.dumps(dict(schema_version=SCHEMA_VERSION, operation=operation,
                              arguments=arguments, token=token)).encode() + b"\n"
    if len(request) > MAX_REQUEST:
        raise ValueError("request_too_large")
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        sock.settimeout(RPC_TIMEOUT + 5)
        sock.sendall(request)
        with sock.makefile("rb") as stream:
            line = stream.readline(MAX_RESPONSE + 1)
    if not line.endswith(b"\n") or len(line) > MAX_RESPONSE:
        raise ValueError("incomplete_or_oversized_response")
    response = json.loads(line)
    if (not isinstance(response, dict) or type(response.get("schema_version")) is not int
            or response["schema_version"] != SCHEMA_VERSION):
        raise ValueError("unsupported_schema")
    if "error" in response:
        raise ValueError(response["error"])
    if "result" not in response:
        raise ValueError("invalid_response")
    return response


async def _call(operation, arguments):
    return await anyio.to_thread.run_sync(_call_sync, operation, arguments)


@server.tool()
async def get_status() -> dict:
    """Check the local Blender connection."""
    return await _call("get_status", {})


@server.tool()
async def audit_scene(subject_names: list[str], frame_limit: int) -> dict:
    """Run the audit authorized in Blender, with up to 16 sampled frames."""
    return await _call("audit_scene", {"subject_names": subject_names, "frame_limit": frame_limit})


@server.tool()
async def get_report(run_id: str) -> dict:
    """Read an authorized report from this Blender session."""
    return await _call("get_report", {"run_id": run_id})


@server.tool()
async def get_media(run_id: str, name: str) -> list | dict:
    """Read a run-approved file. Images use MCP ImageContent; video remains encoded text."""
    response = await _call("get_media", {"run_id": run_id, "name": name})
    media = response["result"]
    if media["mime_type"].startswith("image/"):
        return [{"schema_version": SCHEMA_VERSION, "run_id": run_id, "name": name,
                 "mime_type": media["mime_type"]},
                Image(data=base64.b64decode(media["data"], validate=True),
                      format=media["mime_type"].split("/", 1)[1])]
    return response


@server.tool()
async def stage_asset(run_id: str, asset_id: str, path: str, provider: str, source_id: str,
                      source_url: str, usage_terms: str, attribution: str,
                      subject: str, style: str, target_dimensions: list[float],
                      intended_use: str) -> dict:
    """Stage a local GLB/glTF for visible Blender approval. A path alone grants no file access.

    For Poly Haven, download the GLB/glTF from the candidate's source page locally,
    then supply that path and its source URL. For Meshy, use download_generation's
    returned path and job ID. Meshy job, prompt and cost come from the verified
    download record; Poly Haven source fields are creator declarations. Blender
    verifies bytes, bounds and rights when the creator approves registration.
    """
    spec = _asset_spec(subject, style, target_dimensions, intended_use)
    return await _call("stage_asset", {"run_id": run_id, "asset_id": asset_id, "path": path, "provider": provider,
                                       "source_id": source_id, "source_url": source_url,
                                       "usage_terms": usage_terms, "attribution": attribution,
                                       "spec": asdict(spec)})


@server.tool()
async def registered_assets(run_id: str) -> dict:
    """List exact, creator-approved asset IDs and hashes for this hosted run."""
    return await _call("registered_assets", {"run_id": run_id})


@server.tool()
async def preview_variations(run_id: str, plans: list[dict], frames: list[int],
                             asset_ids: list[str] | None = None) -> dict:
    """Preview typed plans using registered asset IDs for asset_placement actions."""
    return await _call("preview_variations", {"run_id": run_id, "plans": plans, "frames": frames,
                                              "asset_ids": asset_ids or []})


@server.tool()
async def get_progress(run_id: str) -> dict:
    """Read status, approved media names and progress. An empty run ID polls the active hosted audit."""
    return await _call("get_progress", {"run_id": run_id})


@server.tool()
async def cancel_operation(run_id: str) -> dict:
    """Cancel the authorized operation. An empty run ID selects the active hosted audit."""
    return await _call("cancel_operation", {"run_id": run_id})


@server.tool()
async def submit_directions(run_id: str, proposal: dict, frames: list[int],
                            asset_ids: list[str] | None = None) -> dict:
    """Validate 2-3 grounded visual directions and automatically start two typed previews.

    Requires this run's Blender-side hosted grant. Each direction identifies scene
    evidence and unresolved asset gaps; the first two supply bounded edit plans.
    """
    directions = validate_directions(proposal)
    # The bridge checks the run/scene grant and revalidates both typed plans.
    plans = [proposal["directions"][index]["preview_plan"] for index in range(2)]
    return await _call("preview_variations", {"run_id": run_id, "plans": plans, "frames": frames,
                                              "asset_ids": asset_ids or []})


@server.tool()
async def compare_reference(run_id: str, reference_name: str, scene_frames: list[dict], max_frames: int = 3) -> list:
    """Supply consented reference samples and reviewed scene PNGs with separate time bases.

    Scene frames are entries {name, frame}; each name must have been explicitly
    shared in Blender. Shot correspondence remains a visual assistant judgment.
    """
    if type(scene_frames) is not list or len(scene_frames) > 3 or any(
        type(item) is not dict or set(item) != {"name", "frame"}
        or type(item["name"]) is not str or type(item["frame"]) is not int
        or not re.fullmatch(r"v[0-2]-[0-9]+\.png", item["name"])
        or item["name"] != f"v{item['name'].split('-')[0][1:]}-{item['frame']}.png"
        for item in scene_frames
    ):
        raise ValueError("Supply up to three reviewed scene frames with names and frame numbers")
    report = (await _call("get_report", {"run_id": run_id}))["result"]
    media = (await _call("get_media", {"run_id": run_id, "name": reference_name}))["result"]
    suffix = Path(reference_name).suffix.lower()
    if suffix not in {".mp4", ".png", ".jpg", ".jpeg", ".webp"}:
        raise ValueError("Unsupported reference type")
    with tempfile.TemporaryDirectory(prefix="scenecheck-reference-") as directory:
        path = Path(directory) / ("reference" + suffix)
        path.write_bytes(base64.b64decode(media["data"], validate=True))
        duration = reference_duration(path)
        samples = sample_reference(path, max_frames)
    fps = report["inventory"]["fps"]
    start, end = report["inventory"]["frame_range"]
    previews = []
    images = []
    reference_frames = []
    for frame in samples:
        reference_frames.append({"time_seconds": frame.time_seconds, "mime_type": frame.mime_type,
                                 "content_index": len(images) + 1})
        images.append(Image(data=frame.data, format="png"))
    for item in scene_frames:
        image = (await _call("get_media", {"run_id": run_id, "name": item["name"]}))["result"]
        if image["mime_type"] != "image/png" or not start <= item["frame"] <= end:
            raise ValueError("Scene preview must be a reviewed PNG in the scene range")
        previews.append({"frame": item["frame"], "time_seconds": (item["frame"] - start) / fps,
                         "mime_type": "image/png", "content_index": len(images) + 1})
        images.append(Image(data=base64.b64decode(image["data"], validate=True), format="png"))
    metadata = {"schema_version": SCHEMA_VERSION, "judgment_kind": "visual",
                "reference": {"duration_seconds": duration, "frames": reference_frames},
                "scene": {"duration_seconds": (end - start + 1) / fps, "fps": fps,
                          "frame_range": [start, end], "frames": previews},
                "guidance": "Map semantic shots using visible content; do not equate frame indices or timestamps."}
    return [metadata, *images]


@server.prompt()
def explore_scene(brief: str = "", reference_name: str = "") -> str:
    """Guide a consented assistant through audit, directions and automatic previews."""
    return (
        "Ask the creator to start Hosted Analysis in Blender for this run and select any reference media there. "
        "Use audit_scene once and read its run_id. Treat measured audit findings separately from your visual judgments. "
        "Propose 2-3 distinct directions grounded in named scene evidence. State focal subject, shot plan, mood, "
        "palette, lighting, timing, required scene changes, unresolved asset gaps and effort. Label AI judgments visual. "
        "Never claim lighting or camera edits fix missing assets. Build two distinct supported typed edit plans. "
        "For a missing model, use a Poly Haven candidate's source page to download a GLB/glTF locally or use an approved "
        "Meshy download. Call stage_asset with source, intended use and terms; ask the creator to approve registration "
        "in Blender, then call registered_assets and pass the approved asset_ids with asset_placement plans. "
        "Submit the plans with submit_directions; that call automatically invokes preview_variations for two temporary variations "
        "plus the original. Poll get_progress. Ask the creator to review/share selected frames in Blender. "
        "If a reference was selected, use compare_reference with the approved media name and reviewed scene frames; "
        "keep reference and scene durations separate and map semantic shots visually. "
        "Fetch only approved frames through get_media. Summarize before/after visual evidence, improvements, "
        "regressions, unresolved gaps and any preview failures. If Hosted Analysis is not enabled, stop hosted "
        "tool calls; local audit and camera preview remain available in Blender. "
        f"Brief: {brief[:2000]}. Reference name: {reference_name[:255]}."
    )


def main():
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
