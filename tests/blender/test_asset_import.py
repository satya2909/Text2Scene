"""Run with Blender: blender -b --factory-startup --python tests/blender/test_asset_import.py."""
from pathlib import Path
import hashlib
import os
import tempfile
import sys

import bpy
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scenecheck.asset_contracts import AssetSpec
from scenecheck.asset_import import AssetLimits, import_asset, place_asset, validate_asset_file
from scenecheck.edit_plan import Transform
from scenecheck.providers.meshy import AssetFile


def check():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        source = root / "source.blend"
        bpy.data.objects.remove(bpy.data.objects["Cube"], do_unlink=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(source))
        original = hashlib.sha256(source.read_bytes()).hexdigest()
        bpy.ops.mesh.primitive_cube_add()
        obj = bpy.context.object
        obj.name = "FixtureAsset"
        bpy.ops.export_scene.gltf(filepath=str(root / "asset.glb"), export_format="GLB", use_selection=True)
        bpy.data.objects.remove(obj, do_unlink=True)
        path = root / "asset.glb"
        limits = AssetLimits(root, max_bytes=8_000_000, max_polygons=100)
        assert validate_asset_file(path, limits).valid
        assert not validate_asset_file(root / "bad.obj", limits).valid
        assert not validate_asset_file(path, AssetLimits(root, max_polygons=1)).valid
        asset = AssetFile(path, hashlib.sha256(path.read_bytes()).hexdigest(), "fixture", "asset-1", "cube", "CC0", 0, 0, "credits")
        rejected = AssetFile(path, asset.sha256, "fixture", "rejected", "cube", "Review terms", 0, 0, "credits")
        try:
            import_asset(bpy.context.scene, rejected, AssetSpec("cube", "", (2, 2, 2)), limits)
        except ValueError:
            pass
        else:
            raise AssertionError("Unreviewed rights were imported")
        assert not any("rejected" in collection.name for collection in bpy.data.collections)
        bpy.ops.object.empty_add()
        empty = bpy.context.object
        bpy.ops.export_scene.gltf(filepath=str(root / "empty.glb"), export_format="GLB", use_selection=True)
        bpy.data.objects.remove(empty, do_unlink=True)
        empty_path = root / "empty.glb"
        empty_asset = AssetFile(empty_path, hashlib.sha256(empty_path.read_bytes()).hexdigest(), "fixture", "empty", "empty", "CC0", 0, 0, "credits")
        before_objects = set(bpy.data.objects)
        before_collections = set(bpy.data.collections)
        try:
            import_asset(bpy.context.scene, empty_asset, AssetSpec("empty", "", (2, 2, 2)), limits)
        except ValueError:
            pass
        else:
            raise AssertionError("Meshless asset was imported")
        assert set(bpy.data.objects) == before_objects
        assert set(bpy.data.collections) == before_collections
        imported = import_asset(bpy.context.scene, asset, AssetSpec("cube", "", (2, 2, 2)), limits)
        result = place_asset(bpy.context.scene, imported, Transform((0, 0, 0), (0, 0, 0), (1, 1, 1)))
        assert result.changes and imported.collection.name in bpy.data.collections
        assert any(o.type == "MESH" for o in imported.objects)
        scene = bpy.context.scene
        scene.render.engine = "BLENDER_EEVEE"
        scene.render.resolution_x = scene.render.resolution_y = 96
        scene.render.resolution_percentage = 100
        bpy.ops.render.render()
        rendered = bpy.data.images["Render Result"]
        output = os.environ.get("SCENECHECK_ASSET_PREVIEW")
        if output:
            rendered.save_render(output, scene=scene)
        copy = root / "preview-copy.blend"
        collection_name = imported.collection.name
        bpy.ops.wm.save_as_mainfile(filepath=str(copy), copy=True)
        bpy.ops.wm.open_mainfile(filepath=str(copy), use_scripts=False)
        assert bpy.data.collections.get(collection_name) is not None
        assert not any("rejected" in collection.name for collection in bpy.data.collections)
        assert hashlib.sha256(source.read_bytes()).hexdigest() == original


if __name__ == "__main__":
    check()
    print("asset import passed")
