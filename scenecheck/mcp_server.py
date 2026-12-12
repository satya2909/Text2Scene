"""Stdio MCP companion. Set SCENECHECK_PORT and SCENECHECK_TOKEN for this Blender session."""

import json
import os
import socket
import anyio

from mcp.server.fastmcp import FastMCP

from .contracts import SCHEMA_VERSION
from .rpc import MAX_REQUEST, MAX_RESPONSE, RPC_TIMEOUT


server = FastMCP("SceneCheck")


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
async def get_media(run_id: str, name: str) -> dict:
    """Read a file listed in this audit's allowed_media. Returns MIME type and base64 data."""
    return await _call("get_media", {"run_id": run_id, "name": name})


@server.tool()
async def preview_variations(run_id: str, plans: list[dict], frames: list[int]) -> dict:
    """Start one or two typed variations plus the original. Empty frames selects three samples."""
    return await _call("preview_variations", {"run_id": run_id, "plans": plans, "frames": frames})


@server.tool()
async def get_progress(run_id: str) -> dict:
    """Read status, approved media names and progress. An empty run ID polls the active hosted audit."""
    return await _call("get_progress", {"run_id": run_id})


@server.tool()
async def cancel_operation(run_id: str) -> dict:
    """Cancel the authorized operation. An empty run ID selects the active hosted audit."""
    return await _call("cancel_operation", {"run_id": run_id})


def main():
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
