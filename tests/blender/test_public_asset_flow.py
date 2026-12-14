"""Exercise run-bound asset registration and RPC preview for source and generation."""
from pathlib import Path
import hashlib
import sys
import tempfile
import time
import shutil
from dataclasses import asdict

import bpy
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scenecheck import preview
from scenecheck.rpc import start_bridge, stop_bridge
from scenecheck.providers.meshy import AssetFile


def check():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        bpy.data.objects.remove(bpy.data.objects["Cube"], do_unlink=True)
        bpy.context.scene.frame_start = bpy.context.scene.frame_end = 1
        bpy.context.scene.render.resolution_x = bpy.context.scene.render.resolution_y = 64
        bpy.ops.mesh.primitive_cube_add()
        asset_path = root / "candidate.glb"
        bpy.ops.export_scene.gltf(filepath=str(asset_path), export_format="GLB", use_selection=True)
        bpy.data.objects.remove(bpy.context.object, do_unlink=True)
        source = root / "source.blend"
        bpy.ops.wm.save_as_mainfile(filepath=str(source))
        source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        bridge = start_bridge()
        try:
            for provider, source_id, url in (("Poly Haven", "candidate", "https://polyhaven.com/a/candidate"),
                                             ("Meshy", "mock-job", "")):
                grant = bridge.begin_run("hosted", [])
                asset_id = "sourced" if provider == "Poly Haven" else "generated"
                current_path = asset_path
                if provider == "Meshy":
                    bridge.authorize_asset_download(source_id)
                    ticket = bridge._dispatch("consume_asset_download", {"job_id": source_id})["result"]
                    current_path = Path(ticket["directory"]) / (source_id + ".glb")
                    current_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(asset_path, current_path)
                    generated = AssetFile(current_path, hashlib.sha256(current_path.read_bytes()).hexdigest(),
                                          "Meshy", source_id, "plain cube", "Review Meshy terms", 30, 24, "credits")
                    record = {**asdict(generated), "path": str(current_path)}
                    assert bridge._dispatch("record_generated_download", {"download_nonce": "wrong", "asset": record})["error"] == "download_record_invalid"
                    assert bridge._dispatch("record_generated_download", {"download_nonce": ticket["download_nonce"],
                                                                           "asset": record})["result"]["job_id"] == source_id
                args = {
                    "run_id": grant.run_id, "asset_id": asset_id, "path": str(current_path),
                    "provider": provider, "source_id": source_id, "source_url": url,
                    "usage_terms": "CC0" if provider == "Poly Haven" else "Mock compatible terms",
                    "attribution": "", "spec": {"subject": "cube", "style": "plain",
                    "target_dimensions": [2, 2, 2], "intended_use": "local test scene"}}
                if provider == "Meshy":
                    assert bridge._dispatch("stage_asset", {**args, "source_id": "spoof"})["error"] == "download_record_invalid"
                    assert bridge._dispatch("stage_asset", {**args, "path": str(asset_path)})["error"] == "download_record_invalid"
                staged = bridge._dispatch("stage_asset", args)
                assert staged["result"]["asset_id"] == asset_id
                assert bridge._dispatch("registered_assets", {"run_id": grant.run_id})["result"] == []
                registered = bridge.approve_asset_registration()
                assert registered["sha256"] == hashlib.sha256(asset_path.read_bytes()).hexdigest()
                assert bridge._dispatch("registered_assets", {"run_id": grant.run_id})["result"][0]["asset_id"] == asset_id
                plan = {"schema_version": 1, "actions": [{"type": "asset_placement", "target": asset_id,
                    "property": "transform", "value": {"location": [0, 0, 0],
                    "rotation_euler": [0, 0, 0], "scale": [1, 1, 1]}}]}
                denied = bridge._dispatch("preview_variations", {"run_id": grant.run_id,
                    "plans": [plan], "frames": [1], "asset_ids": []})
                assert denied["error"] == "invalid_or_unavailable_preview"
                started = bridge._dispatch("preview_variations", {"run_id": grant.run_id,
                    "plans": [plan], "frames": [1], "asset_ids": [asset_id]})
                assert started["result"]["status"] == "running", started
                run = preview.current()
                deadline = time.monotonic() + 120
                while run.status == "running" and time.monotonic() < deadline:
                    preview.poll()
                    time.sleep(.1)
                assert run.status == "complete", run.error
                item = run.variations[1]
                from scenecheck import consent
                destination = root / (asset_id + ".blend")
                save_grant = consent.approve_save(run.run_id, item["plan_digest"], str(destination), run.asset_reviews)
                preview.save_approved_copy(run.run_id, save_grant)
                assert destination.is_file()
                assert hashlib.sha256(source.read_bytes()).hexdigest() == source_hash
                bridge.revoke()
            bpy.ops.wm.open_mainfile(filepath=str(root / "generated.blend"), use_scripts=False)
            collection = bpy.data.collections["SceneCheck Asset generated"]
            assert collection["provider"] == "Meshy"
            assert collection["source_id"] == "mock-job"
            assert collection["prompt"] == "plain cube"
            assert collection["estimated_cost"] == 30
            assert collection["actual_cost"] == 24
            assert collection["sha256"] == hashlib.sha256(asset_path.read_bytes()).hexdigest()
            print("public source and generated asset RPC preview/save passed")
        finally:
            stop_bridge(bridge)


if __name__ == "__main__":
    check()
