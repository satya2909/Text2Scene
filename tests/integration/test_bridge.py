"""Exercise the companion against an isolated headless Blender process."""

import asyncio
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import time

if __name__ != "__main__":
    import pytest


def blender_fixture(directory):
    import bpy
    import scenecheck
    from scenecheck.rpc import start_bridge
    from types import SimpleNamespace

    try:
        start_bridge("0.0.0.0")
    except ValueError:
        pass
    else:
        raise AssertionError("Accepted non-loopback bind")
    scenecheck.register()
    handle = scenecheck.get_bridge()
    clipboard = SimpleNamespace(clipboard="")
    assert scenecheck.panel.SCENECHECK_OT_copy_connection.execute(
        SimpleNamespace(report=lambda *args: None), SimpleNamespace(window_manager=clipboard)) == {"FINISHED"}
    setup = json.loads(clipboard.clipboard)
    ready = directory / "endpoint"
    ready.with_suffix(".tmp").write_text(json.dumps(setup))
    ready.with_suffix(".tmp").replace(ready)
    frame = bpy.context.scene.frame_current
    while not (directory / "stop").exists():
        if (directory / "grant").exists():
            handle.allow_next_audit()
            (directory / "grant").rename(directory / "granted")
        if (directory / "revoke").exists():
            handle.revoke()
            (directory / "revoke").rename(directory / "revoked")
        handle.dispatch_pending()
        time.sleep(.01)
    scenecheck.unregister()
    assert bpy.context.scene.frame_current == frame


def wait_file(path, process):
    deadline = time.monotonic() + 30
    while not path.exists():
        if process.poll() is not None:
            pytest.fail(process.stdout.read())
        assert time.monotonic() < deadline, f"Timeout waiting for {path.name}"
        time.sleep(.05)


def blender_binary():
    binary = (os.environ.get("BLENDER_BIN") or shutil.which("blender")
              or r"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe")
    if not Path(binary).is_file():
        pytest.skip("Set BLENDER_BIN to run the Blender integration")
    return binary


def test_bridge(tmp_path):
    binary = blender_binary()
    process = subprocess.Popen([
        binary, "--background", "--factory-startup", "--disable-autoexec",
        "--python-exit-code", "1", "--python", __file__, "--", str(tmp_path),
    ], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        wait_file(tmp_path / "endpoint", process)
        setup = json.loads((tmp_path / "endpoint").read_text())
        assert setup["command"] == "scenecheck-mcp"
        port, token = int(setup["env"]["SCENECHECK_PORT"]), setup["env"]["SCENECHECK_TOKEN"]

        def request(op, args=None, **overrides):
            payload = dict(schema_version=1, token=token, operation=op, arguments=args or {})
            payload.update(overrides)
            with socket.create_connection(("127.0.0.1", port), timeout=20) as sock:
                sock.sendall(json.dumps(payload).encode() + b"\n")
                with sock.makefile("rb") as stream:
                    return json.loads(stream.readline())

        assert request("get_status") == {"schema_version": 1, "result": {"ready": True}}
        for invalid in [None, "", "wrong"]:
            assert request("get_status", token=invalid)["error"] == "unauthorized"
        assert request("get_status", schema_version=2)["error"] == "unsupported_schema"
        assert request("execute_python")["error"] == "unknown_operation"
        args = {"subject_names": ["Cube"], "frame_limit": 1}
        assert request("audit_scene", args)["error"] == "consent_required"
        assert request("get_report", {"run_id": "unavailable"})["error"] == "consent_required"
        (tmp_path / "grant").touch()
        wait_file(tmp_path / "granted", process)
        assert request("audit_scene", {**args, "frame_limit": 1000000})["error"] == "invalid_arguments"
        report = request("audit_scene", args)["result"]
        assert report["schema_version"] == 1 and report["inventory"]["subject_names"] == ["Cube"]
        assert request("audit_scene", args)["error"] == "consent_required"
        get = {"run_id": report["run_id"]}
        assert request("get_report", get)["result"] == report
        (tmp_path / "granted").unlink()
        (tmp_path / "grant").touch()
        wait_file(tmp_path / "granted", process)
        asyncio.run(check_companion_concurrency(port, token))
        (tmp_path / "revoke").touch()
        wait_file(tmp_path / "revoked", process)
        assert request("get_report", get)["error"] == "consent_required"
        asyncio.run(check_companion(port, token))
    finally:
        (tmp_path / "stop").touch()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    assert process.returncode == 0, process.stdout.read()


async def check_companion(port, token):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    server = StdioServerParameters(command=sys.executable, args=["-m", "scenecheck.mcp_server"],
                                 env={**os.environ, "SCENECHECK_PORT": str(port), "SCENECHECK_TOKEN": token})
    async with stdio_client(server) as (reader, writer), ClientSession(reader, writer) as session:
        await session.initialize()
        assert {tool.name for tool in (await session.list_tools()).tools} == {
            "get_status", "audit_scene", "get_report", "get_media", "preview_variations",
            "get_progress", "cancel_operation", "submit_directions", "compare_reference",
            "search_assets", "estimate_generation", "submit_generation", "poll_generation",
            "cancel_generation", "download_generation", "generation_recovery_candidates", "recover_generation",
            "stage_asset", "registered_assets",
        }
        assert "explore_scene" in {prompt.name for prompt in (await session.list_prompts()).prompts}
        response = await session.call_tool("get_status", {})
        assert json.loads(response.content[0].text)["result"]["ready"]
        refused = await session.call_tool("audit_scene", {"subject_names": [], "frame_limit": 1})
        assert refused.isError and "consent_required" in refused.content[0].text
        for tool, arguments in (("get_media", {"run_id": "local", "name": "v0-1.png"}),
                                ("compare_reference", {"run_id": "local", "reference_name": "reference.mp4",
                                                       "scene_frames": []}),
                                ("search_assets", {"subject": "rock", "style": "realistic",
                                                   "target_dimensions": [1, 1, 1]})):
            denied = await session.call_tool(tool, arguments)
            assert denied.isError and "consent_required" in denied.content[0].text


async def check_companion_concurrency(port, token):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    server = StdioServerParameters(command=sys.executable, args=["-m", "scenecheck.mcp_server"],
                                 env={**os.environ, "SCENECHECK_PORT": str(port), "SCENECHECK_TOKEN": token})
    async with stdio_client(server) as (reader, writer), ClientSession(reader, writer) as session:
        await session.initialize()
        audit = asyncio.create_task(session.call_tool("audit_scene", {"subject_names": ["Cube"], "frame_limit": 1}))
        try:
            for _ in range(100):
                progress = await asyncio.wait_for(session.call_tool("get_progress", {"run_id": ""}), 3)
                if progress.isError:
                    await asyncio.sleep(.01)
                    continue
                data = json.loads(progress.content[0].text)
                if data.get("result", {}).get("status") == "running":
                    break
                await asyncio.sleep(.01)
            else:
                raise AssertionError("Audit did not become active")
            cancelled = await asyncio.wait_for(session.call_tool("cancel_operation", {"run_id": ""}), 3)
            assert json.loads(cancelled.content[0].text)["result"]["status"] == "cancelled"
            reply = await asyncio.wait_for(audit, 5)
            assert reply.isError and "audit_cancelled" in reply.content[0].text
        finally:
            if not audit.done():
                audit.cancel()


def check_queued_grant():
    from concurrent.futures import ThreadPoolExecutor
    from scenecheck.rpc import start_bridge, stop_bridge

    handle = start_bridge()
    request = dict(schema_version=1, token=handle.token, operation="audit_scene",
                   arguments={"frame_limit": 1, "subject_names": []})
    try:
        with ThreadPoolExecutor(1) as executor:
            handle.allow_next_audit()
            waiting = executor.submit(handle.submit, request)
            wait_queued(handle)
            handle.revoke()
            handle.allow_next_audit()
            handle.dispatch_pending()
            assert waiting.result().get("error") == "consent_required", "Queued audit consumed replacement grant"
            fresh = executor.submit(handle.submit, request)
            wait_queued(handle)
            deadline = time.monotonic() + 20
            while not fresh.done():
                handle.dispatch_pending()
                assert time.monotonic() < deadline
                time.sleep(.02)
            assert "result" in fresh.result()
    finally:
        stop_bridge(handle)


def wait_queued(handle):
    deadline = time.monotonic() + 3
    while handle.pending.empty():
        assert time.monotonic() < deadline, "Request did not enter dispatch queue"
        time.sleep(.01)


def check_shutdown_clients():
    from scenecheck.rpc import start_bridge, stop_bridge

    handle = start_bridge()
    baseline = set(threading.enumerate())
    with socket.create_connection(("127.0.0.1", handle.port)) as idle:
        idle.sendall(b"{")
        with socket.create_connection(("127.0.0.1", handle.port)) as queued:
            queued.sendall(json.dumps(dict(schema_version=1, token=handle.token,
                                           operation="get_status", arguments={})).encode() + b"\n")
            wait_queued(handle)
            stop_bridge(handle)
            assert not set(threading.enumerate()) - baseline, "Request handlers survived bridge shutdown"
            idle.settimeout(.5)
            try:
                assert idle.recv(1) == b""
            except ConnectionResetError:
                pass


def run_lifecycle_check(check):
    result = subprocess.run([blender_binary(), "--background", "--factory-startup", "--disable-autoexec",
                            "--python-exit-code", "1", "--python", __file__, "--", check],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def test_queued_grant():
    run_lifecycle_check("check_queued_grant")


def test_shutdown_clients():
    run_lifecycle_check("check_shutdown_clients")


if __name__ == "__main__":
    # Blender's embedded Python does not include pytest.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    if sys.argv[-1] in ("check_queued_grant", "check_shutdown_clients"):
        globals()[sys.argv[-1]]()
    else:
        blender_fixture(Path(sys.argv[-1]))
