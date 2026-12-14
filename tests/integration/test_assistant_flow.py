import asyncio
import base64
from pathlib import Path

import pytest

from scenecheck import mcp_server
from test_directions import direction
from mcp.types import ImageContent, TextContent


def test_submit_directions_starts_two_previews(monkeypatch):
    calls = []
    async def fake_call(operation, arguments):
        calls.append((operation, arguments))
        return {"schema_version": 1, "result": {"status": "running"}}
    monkeypatch.setattr(mcp_server, "_call", fake_call)
    payload = {"schema_version": 1, "directions": [direction(), direction("Cool focus"), direction("Third focus")]}
    result = asyncio.run(mcp_server.submit_directions("run", payload, []))
    assert result["result"]["status"] == "running"
    assert calls[0][0] == "preview_variations"
    assert len(calls[0][1]["plans"]) == 2


def test_public_asset_registration_and_preview_arguments(monkeypatch):
    calls = []
    async def fake_call(operation, arguments):
        calls.append((operation, arguments))
        return {"result": {"asset_id": "candidate", "status": "running"}}
    monkeypatch.setattr(mcp_server, "_call", fake_call)
    asyncio.run(mcp_server.stage_asset("run", "candidate", "C:/model.glb", "Poly Haven", "rock",
                                      "https://polyhaven.com/a/rock", "CC0", "", "rock", "realistic",
                                      [1, 1, 1], "local scene"))
    asyncio.run(mcp_server.registered_assets("run"))
    asyncio.run(mcp_server.preview_variations("run", [], [1], ["candidate"]))
    assert [operation for operation, _ in calls] == ["stage_asset", "registered_assets", "preview_variations"]
    assert calls[-1][1]["asset_ids"] == ["candidate"]
    assert calls[0][1]["spec"]["intended_use"] == "local scene"


def test_local_only_cannot_start_hosted_flow(monkeypatch):
    async def denied(operation, arguments):
        raise ValueError("consent_required")
    monkeypatch.setattr(mcp_server, "_call", denied)
    with pytest.raises(ValueError, match="consent_required"):
        asyncio.run(mcp_server.submit_directions("local-run", {"schema_version": 1,
            "directions": [direction(), direction("Other")]}, []))


def test_reference_and_scene_keep_distinct_time_bases(monkeypatch):
    async def fake_call(operation, arguments):
        if operation == "get_report":
            return {"result": {"inventory": {"fps": 24, "frame_range": [1, 240]}}}
        if arguments["name"] == "reference.mp4":
            return {"result": {"mime_type": "video/mp4", "data": base64.b64encode(b"video").decode()}}
        return {"result": {"mime_type": "image/png", "data": base64.b64encode(b"preview").decode()}}
    monkeypatch.setattr(mcp_server, "_call", fake_call)
    monkeypatch.setattr(mcp_server, "reference_duration", lambda path: 8.0)
    monkeypatch.setattr(mcp_server, "sample_reference", lambda path, count: [
        mcp_server.ReferenceFrame(0.0, b"a"), mcp_server.ReferenceFrame(4.0, b"b")])
    result = asyncio.run(mcp_server.compare_reference("run", "reference.mp4",
                                                      [{"name": "v0-240.png", "frame": 240}], 2))[0]
    assert result["reference"]["duration_seconds"] == 8
    assert result["scene"]["duration_seconds"] == 10
    assert result["scene"]["frames"][0]["time_seconds"] == 239 / 24
    assert result["judgment_kind"] == "visual"


def test_reference_media_denied_before_local_file_creation(monkeypatch):
    async def denied(operation, arguments):
        if operation == "get_report":
            raise ValueError("consent_required")
        raise AssertionError("No media request is allowed")
    monkeypatch.setattr(mcp_server, "_call", denied)
    with pytest.raises(ValueError, match="consent_required"):
        asyncio.run(mcp_server.compare_reference("local", "reference.mp4", []))


def test_explore_prompt_calls_for_automatic_previews():
    prompt = mcp_server.explore_scene()
    assert "submit_directions" in prompt and "automatically invokes preview_variations" in prompt
    assert "local audit and camera preview remain available" in prompt


def test_duplicate_plans_never_start_preview(monkeypatch):
    async def unexpected(operation, arguments):
        raise AssertionError("Duplicate plans must not reach Blender")
    monkeypatch.setattr(mcp_server, "_call", unexpected)
    first, second = direction(), direction("Other")
    second["preview_plan"] = first["preview_plan"]
    with pytest.raises(ValueError, match="distinct.*preview plans"):
        asyncio.run(mcp_server.submit_directions("run", {"schema_version": 1,
            "directions": [first, second]}, []))


def test_direct_mcp_calls_deliver_images_as_image_content(monkeypatch):
    async def fake_call(operation, arguments):
        if operation == "get_report":
            return {"result": {"inventory": {"fps": 24, "frame_range": [1, 240]}}}
        if arguments["name"] == "reference.mp4":
            return {"result": {"mime_type": "video/mp4", "data": base64.b64encode(b"video").decode()}}
        return {"result": {"mime_type": "image/png", "data": base64.b64encode(b"\x89PNGpixels").decode()}}
    monkeypatch.setattr(mcp_server, "_call", fake_call)
    monkeypatch.setattr(mcp_server, "reference_duration", lambda path: 8.0)
    monkeypatch.setattr(mcp_server, "sample_reference", lambda path, count: [
        mcp_server.ReferenceFrame(0.0, b"\x89PNGref")])
    media = asyncio.run(mcp_server.server.call_tool("get_media", {"run_id": "run", "name": "v0-1.png"}))
    assert any(isinstance(item, ImageContent) for item in media)
    compared = asyncio.run(mcp_server.server.call_tool("compare_reference", {"run_id": "run",
        "reference_name": "reference.mp4", "scene_frames": [{"name": "v0-240.png", "frame": 240}], "max_frames": 1}))
    assert len([item for item in compared if isinstance(item, ImageContent)]) == 2
    assert any(isinstance(item, TextContent) and "duration_seconds" in item.text for item in compared)
