"""Exercise the Blender-side gate through the same endpoint used by the stdio tools."""

from concurrent.futures import ThreadPoolExecutor
import asyncio
import base64
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

if __name__ != "__main__":
    from test_bridge import blender_binary, wait_file


def fixture(root):
    import bpy
    import scenecheck
    from scenecheck import preview

    # A shared object can also belong to a collection private to another scene.
    other = bpy.data.scenes.new("Second scene")
    private_collection = bpy.data.collections.new("Other scene private collection")
    other.collection.children.link(private_collection)
    private_collection.objects.link(bpy.context.scene.objects["Cube"])
    for scene, filename in ((bpy.context.scene, "approved.png"), (other, "unrelated.png")):
        image = bpy.data.images.new(filename, width=1, height=1)
        image.source = "FILE"
        image.filepath = str(root / filename)
        world = bpy.data.worlds.new(filename)
        scene.world = world
        world.node_tree.nodes.new("ShaderNodeTexEnvironment").image = image

    scenecheck.register()
    handle = scenecheck.get_bridge()
    (root / "ready.tmp").write_text(json.dumps([handle.port, handle.token]))
    (root / "ready.tmp").replace(root / "ready")
    while not (root / "stop").exists():
        if (root / "hosted").exists():
            assert bpy.ops.scenecheck.hosted_run(media_path=str(root / "chosen.png")) == {"FINISHED"}
            (root / "hosted").rename(root / "granted")
        if (root / "local").exists():
            assert bpy.ops.scenecheck.audit(frame_limit=1) == {"FINISHED"}
            (root / "local").rename(root / "audited")
        if (root / "search").exists():
            assert bpy.ops.scenecheck.authorize_asset_search(subject="mossy rock") == {"FINISHED"}
            (root / "search").rename(root / "search_granted")
        if (root / "reload").exists():
            bpy.ops.wm.read_factory_settings(use_empty=True)
            (root / "reload").rename(root / "loaded")
        handle.dispatch_pending()
        preview.poll()
        time.sleep(.01)
    scenecheck.unregister()


def test_hosted_gate(tmp_path):
    private = b"selected bytes"
    (tmp_path / "chosen.png").write_bytes(private)
    proc = subprocess.Popen([blender_binary(), "-b", "--factory-startup", "--disable-autoexec",
                             "--python-exit-code", "1", "--python", __file__, "--", str(tmp_path)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        wait_file(tmp_path / "ready", proc)
        port, token = json.loads((tmp_path / "ready").read_text())

        def request(op, **args):
            with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
                sock.sendall(json.dumps(dict(operation=op, token=token, schema_version=1,
                                             arguments=args)).encode() + b"\n")
                with sock.makefile("rb") as stream:
                    return json.loads(stream.readline())

        def action(name, marker):
            (tmp_path / name).touch()
            wait_file(tmp_path / marker, proc)

        audit = dict(subject_names=[], frame_limit=1)
        denied = {"schema_version": 1, "error": "consent_required"}
        for name in ("begin_run", "approve_save", "allow_next_audit"):
            assert request(name)["error"] == "unknown_operation"
        action("local", "audited")
        assert request("consume_asset_search", subject="mossy rock") == denied
        action("search", "search_granted")
        assert request("consume_asset_search", subject="other rock") == denied
        assert request("consume_asset_search", subject="mossy rock")["result"]["provider"] == "Poly Haven"
        assert request("consume_asset_search", subject="mossy rock") == denied
        assert request("audit_scene", **audit) == denied
        assert request("get_progress", run_id="") == denied
        assert request("get_media", run_id="guessed", name="chosen.png") == denied
        action("hosted", "granted")
        with ThreadPoolExecutor(1) as executor:
            pending = executor.submit(request, "audit_scene", **audit)
            deadline = time.monotonic() + 5
            while True:
                status = request("get_progress", run_id="")
                if status.get("result", {}).get("status") == "running":
                    break
                assert time.monotonic() < deadline, status
                time.sleep(.01)
            assert request("cancel_operation", run_id=status["result"]["run_id"])["result"]["status"] == "cancelled"
            assert pending.result()["error"] == "audit_cancelled"
        (tmp_path / "granted").unlink()
        action("hosted", "granted")
        (tmp_path / "chosen.png").write_bytes(b"replacement data")
        response = request("audit_scene", **audit)
        serialized = json.dumps(response)
        assert str(tmp_path / "approved.png") in response["result"]["inventory"]["missing_dependencies"]
        assert "unrelated.png" not in serialized, "Report disclosed another scene's texture"
        assert "Other scene private collection" not in serialized
        run = response["result"]["run_id"]
        assert response["allowed_media"] == ["chosen.png"]
        assert base64.b64decode(request("get_media", run_id=run, name="chosen.png")["result"]["data"]) == private
        asyncio.run(check_companion_media(port, token, run, private, allowed=True))
        assert request("get_media", run_id=run, name="../unlisted.png") == denied
        assert request("get_media", run_id="other", name="chosen.png") == denied
        plan = {"schema_version": 1, "actions": [
            {"type": "camera", "target": "Camera", "property": "lens", "value": 40}]}
        assert request("preview_variations", run_id="expired", plans=[plan], frames=[1]) == denied
        started = request("preview_variations", run_id=run, plans=[plan], frames=[1])
        assert started["result"]["status"] == "running"
        assert request("get_progress", run_id=run)["result"]["total_frames"] == 2
        assert request("get_media", run_id=run, name="v0-1.png") == denied
        assert request("cancel_operation", run_id=run)["result"]["status"] == "cancelled"
        (tmp_path / "audited").unlink()
        action("local", "audited")
        assert request("get_media", run_id=run, name="chosen.png") == denied
        asyncio.run(check_companion_media(port, token, run, private, allowed=False))
        assert request("get_report", run_id=run) == denied
        (tmp_path / "granted").unlink()
        action("hosted", "granted")
        run = request("audit_scene", **audit)["result"]["run_id"]
        action("reload", "loaded")
        assert request("get_report", run_id=run) == denied
        assert request("get_media", run_id=run, name="chosen.png") == denied
    finally:
        (tmp_path / "stop").touch()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    assert proc.returncode == 0, proc.stdout.read()


async def check_companion_media(port, token, run_id, expected, allowed):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.types import ImageContent

    server = StdioServerParameters(command=sys.executable, args=["-m", "scenecheck.mcp_server"],
                                   env={**os.environ, "SCENECHECK_PORT": str(port), "SCENECHECK_TOKEN": token})
    async with stdio_client(server) as (reader, writer), ClientSession(reader, writer) as session:
        await session.initialize()
        result = await session.call_tool("get_media", {"run_id": run_id, "name": "chosen.png"})
        if allowed:
            images = [item for item in result.content if isinstance(item, ImageContent)]
            assert not result.isError and len(images) == 1
            assert base64.b64decode(images[0].data) == expected
        else:
            assert result.isError and "consent_required" in result.content[0].text


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    fixture(Path(sys.argv[-1]))
