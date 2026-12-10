"""Run from factory startup in background Blender with auto-execution disabled."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory


def check_inventory():
    import bpy

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from scenecheck.inventory import capture_inventory

    scene = bpy.context.scene
    scene.name = "Inventory Fixture"
    scene.frame_start = 1
    scene.frame_end = 240
    scene.render.fps = 24
    scene.render.resolution_x = 1280
    scene.render.resolution_y = 720
    cube = scene.objects["Cube"]
    cube.location.x = 0
    cube.keyframe_insert(data_path="location", frame=1)
    cube.location.x = 2
    cube.keyframe_insert(data_path="location", frame=107)
    scene.frame_set(35, subframe=0.25)

    with TemporaryDirectory() as directory:
        source = Path(directory) / "fixture.blend"
        missing = Path(directory) / "missing.png"
        image = bpy.data.images.new("Missing image", width=1, height=1)
        image.source = "FILE"
        image.filepath = "//missing.png"
        image.use_fake_user = True

        unsaved = capture_inventory(scene)
        assert unsaved["source_path"] is None
        assert unsaved["source_revision"] == capture_inventory(scene)["source_revision"]

        bpy.ops.wm.save_as_mainfile(filepath=str(source))
        original = source.read_bytes()
        original_mtime = source.stat().st_mtime_ns
        original_location = tuple(cube.location)
        original_dirty = bpy.data.is_dirty
        inventory = capture_inventory(scene)
        json.dumps(inventory, allow_nan=False)

        assert inventory["source_path"] == str(source)
        assert inventory["source_revision"]
        assert inventory["source_revision"] == capture_inventory(scene)["source_revision"]
        assert inventory["scene_name"] == "Inventory Fixture"
        assert inventory["frame_range"] == [1, 240]
        assert inventory["fps"] == 24
        assert inventory["camera"]["name"] == "Camera"
        assert inventory["camera"]["type"] == "PERSP"
        assert inventory["render_settings"]["resolution_x"] == 1280
        assert inventory["render_settings"]["resolution_y"] == 720
        assert any(item["name"] == "Collection" for item in inventory["collections"])
        assert any(item["name"] == "Cube" and item["type"] == "MESH" for item in inventory["objects"])
        assert inventory["keyframes"] == [1, 107]
        assert any(item["owner"] == "Cube" for item in inventory["animations"])
        assert str(missing) in inventory["missing_dependencies"]
        assert (scene.frame_current, scene.frame_subframe) == (35, 0.25)
        assert tuple(cube.location) == original_location
        assert bpy.data.is_dirty == original_dirty
        assert source.read_bytes() == original
        assert source.stat().st_mtime_ns == original_mtime

        scene.camera = None
        assert capture_inventory(scene)["camera"] is None
        assert (scene.frame_current, scene.frame_subframe) == (35, 0.25)
        assert source.read_bytes() == original
        assert source.stat().st_mtime_ns == original_mtime


if __name__ == "__main__":
    try:
        check_inventory()
    except Exception:
        # Blender's default --python handling prints errors but can exit zero.
        import traceback

        traceback.print_exc()
        sys.exit(1)
    print("SceneCheck inventory checks passed")
