"""Full textured asset preview, approval, discard, and reopen check."""
from pathlib import Path
import hashlib
import sys
import tempfile
import time

import bpy
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scenecheck import consent, preview
from scenecheck.asset_contracts import AssetSpec
from scenecheck.asset_import import AssetLimits
from scenecheck.edit_plan import parse_edit_plan
from scenecheck.providers.meshy import AssetFile


def check():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        source = root / "source.blend"
        destination = root / "approved.blend"
        scene = bpy.context.scene
        bpy.data.objects.remove(bpy.data.objects["Cube"], do_unlink=True)
        scene.frame_start = scene.frame_end = 1
        scene.render.resolution_x = scene.render.resolution_y = 64
        bpy.ops.mesh.primitive_cube_add()
        cube = bpy.context.object
        texture = bpy.data.images.new("Asset Color", width=2, height=2)
        texture.pixels = [1, 0, 0, 1] * 4
        texture.filepath_raw = str(root / "color.png")
        texture.file_format = "PNG"
        texture.save()
        material = bpy.data.materials.new("Asset Material")
        material.use_nodes = True
        shader = next(node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
        node = material.node_tree.nodes.new("ShaderNodeTexImage")
        node.image = texture
        material.node_tree.links.new(node.outputs["Color"], shader.inputs["Base Color"])
        cube.data.materials.append(material)
        asset_path = root / "model.gltf"
        bpy.ops.export_scene.gltf(filepath=str(asset_path), export_format="GLTF_SEPARATE", use_selection=True)
        bpy.data.objects.remove(cube, do_unlink=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(source))
        original = hashlib.sha256(source.read_bytes()).hexdigest()
        asset = AssetFile(asset_path, hashlib.sha256(asset_path.read_bytes()).hexdigest(), "fixture", "textured", "red cube", "Compatible terms reviewed", 0, 0, "credits", "gltf")
        spec = AssetSpec("red cube", "plain", (2, 2, 2), "local scene")
        plan = parse_edit_plan({"schema_version": 1, "actions": [{"type": "asset_placement", "target": "textured", "property": "transform", "value": {"location": [0, 0, 0], "rotation_euler": [0, 0, 0], "scale": [1, 1, 1]}}]})
        active = consent.begin_run("local", [])
        try:
            review = consent.approve_asset_rights(active.run_id, asset.sha256, spec.intended_use,
                                                 asset.usage_terms, "Fixture attribution")
            run = preview.preview_variations([plan], [1], preview.PreviewBudget(max_edge=64, samples=1, timeout_seconds=120),
                                             assets={"textured": (asset, spec, AssetLimits(root, max_bytes=8_000_000), review)})
            deadline = time.monotonic() + 120
            while run.status == "running" and time.monotonic() < deadline:
                preview.poll()
                time.sleep(.1)
            assert run.status == "complete", run.error
            edited = run.variations[1]
            assert edited["changes"][0]["type"] == "asset_placement"
            incomplete = consent.approve_save(run.run_id, edited["plan_digest"], str(destination))
            try:
                preview.save_approved_copy(run.run_id, incomplete)
            except ValueError:
                pass
            else:
                raise AssertionError("Saved without rights decision")
            grant = consent.approve_save(run.run_id, edited["plan_digest"], str(destination), (review,))
            preview.save_approved_copy(run.run_id, grant)
            preview.discard()
            assert hashlib.sha256(source.read_bytes()).hexdigest() == original
            bpy.ops.wm.open_mainfile(filepath=str(destination), use_scripts=False)
            imported = bpy.data.collections.get("SceneCheck Asset textured")
            assert imported is not None
            assert imported["sha256"] == asset.sha256
            assert imported["attribution"] == "Fixture attribution"
            assert bpy.data.images["color"].packed_file is not None
            bpy.context.scene.render.engine = "BLENDER_EEVEE"
            bpy.ops.render.render()
            print("textured asset preview, approval, discard, reopen, render passed")
        finally:
            preview.discard()
            consent.end_run()


if __name__ == "__main__":
    check()
