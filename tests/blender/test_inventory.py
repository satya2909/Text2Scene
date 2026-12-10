"""Run from factory startup in background Blender with auto-execution disabled."""

from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory


def check_inventory():
    import bpy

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
        image_empty = bpy.data.objects.new("Fixture image", None)
        scene.collection.objects.link(image_empty)
        image_empty.empty_display_type = "IMAGE"
        image_empty.data = image

        unsaved = capture_inventory(scene)
        cube.data.vertices[0].co.x += 1
        unsaved_edited = capture_inventory(scene)

        bpy.ops.wm.save_as_mainfile(filepath=str(source))
        original = source.read_bytes()
        original_mtime = source.stat().st_mtime_ns
        original_location = tuple(cube.location)
        original_dirty = bpy.data.is_dirty
        inventory = capture_inventory(scene)
        json.dumps(inventory, allow_nan=False)

        assert inventory["source_path"] == str(source)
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

        cube.data.vertices[0].co.x += 1
        assert not bpy.data.is_dirty
        edited = capture_inventory(scene)
        assert edited["source_revision"] == "unknown"
        saved_revision = f"blend-sha256:{sha256(original).hexdigest()}"
        assert inventory["source_file_revision"] == saved_revision
        assert inventory["source_revision"] == "unknown"
        assert edited["source_file_revision"] == saved_revision
        assert edited["capture_id"] != inventory["capture_id"]
        assert unsaved["source_path"] is None
        assert unsaved["source_revision"] == unsaved_edited["source_revision"] == "unknown"
        assert unsaved["source_file_revision"] is None
        assert unsaved["capture_id"] != unsaved_edited["capture_id"]

        bpy.ops.ed.undo_push(message="Edit fixture mesh")
        assert bpy.data.is_dirty
        dirty = capture_inventory(scene)
        assert dirty["source_path"] == str(source)
        assert dirty["source_revision"] == capture_inventory(scene)["source_revision"] == "unknown"
        assert dirty["source_file_revision"] == saved_revision

        scene.camera = None
        assert capture_inventory(scene)["camera"] is None
        assert (scene.frame_current, scene.frame_subframe) == (35, 0.25)
        assert source.read_bytes() == original
        assert source.stat().st_mtime_ns == original_mtime


def check_nla_keyframes():
    import bpy

    from scenecheck.inventory import capture_inventory

    bpy.ops.wm.read_factory_settings(use_empty=False)
    scene = bpy.context.scene
    cube = scene.objects["Cube"]
    for frame, x in [(1, 0), (54, 1), (120, 2)]:
        cube.location.x = x
        cube.keyframe_insert(data_path="location", frame=frame)

    animation_data = cube.animation_data
    action = animation_data.action
    track = animation_data.nla_tracks.new()
    track.name = "Fixture track"
    strip = track.strips.new("Fixture clip", 1, action)
    strip.scale = 2
    animation_data.action = None
    scene.frame_set(35, subframe=0.25)

    inventory = capture_inventory(scene)
    assert inventory["keyframes"] == [1, 107, 239]
    assert inventory["keyframe_coverage"] == "keyframes"
    nla, = inventory["animations"]
    assert nla["owner"] == "Cube"
    assert nla["track"] == "Fixture track"
    assert nla["strip"] == strip.name
    assert nla["data_paths"] == ["location"]
    assert nla["mapping"] == "scene_frames"

    strip.use_animated_time = True
    unsupported = capture_inventory(scene)
    assert unsupported["keyframe_coverage"] == "unknown"
    assert unsupported["animations"][0]["mapping"] == "unknown"
    assert unsupported["keyframes"] == []

    strip.mute = True
    muted = capture_inventory(scene)
    assert muted["animations"] == []
    assert muted["keyframe_coverage"] == "static"
    assert (scene.frame_current, scene.frame_subframe) == (35, 0.25)

    strip.mute = False
    strip.use_animated_time = False
    strip.action_frame_start = 5
    strip.action_frame_end = 10
    scene.frame_set(1)
    first_x = cube.location.x
    scene.frame_set(5)
    assert cube.location.x != first_x

    cropped = capture_inventory(scene)
    assert cropped["keyframes"] == []
    assert cropped["keyframe_coverage"] == "unknown"
    assert cropped["animations"][0]["mapping"] == "scene_frames"
    assert scene.frame_current == 5


def check_sampled_curve_keeps_sibling_keys():
    import bpy
    from bpy_extras.anim_utils import action_get_channelbag_for_slot

    from scenecheck.inventory import capture_inventory

    bpy.ops.wm.read_factory_settings(use_empty=False)
    scene = bpy.context.scene
    cube = scene.objects["Cube"]
    for frame, value in [(1, 0), (20, 2)]:
        cube.location = (value, value, value)
        cube.keyframe_insert(data_path="location", frame=frame)

    data = cube.animation_data
    channels = action_get_channelbag_for_slot(data.action, data.action_slot).fcurves
    x_curve = channels.find("location", index=0)
    x_curve.convert_to_samples(1, 20)
    assert x_curve.sampled_points and not x_curve.keyframe_points

    inventory = capture_inventory(scene)
    assert inventory["keyframes"] == [1, 20]
    assert inventory["keyframe_coverage"] == "unknown"
    assert inventory["animations"][0]["keyframes"] == [1, 20]


def check_nested_library_paths():
    import bpy
    from scenecheck.inventory import capture_inventory

    with TemporaryDirectory() as directory:
        main = Path(directory) / "main.blend"
        outer = main.parent / "outer" / "outer.blend"
        inner = outer.parent / "inner" / "inner.blend"
        inner.parent.mkdir(parents=True)

        bpy.ops.wm.read_factory_settings(use_empty=True)
        image = bpy.data.images.new("Nested texture", width=1, height=1)
        image.source = "FILE"
        image.filepath = "//missing.png"
        material = bpy.data.materials.new("Nested material")
        material.node_tree.nodes.new("ShaderNodeTexImage").image = image
        material.use_fake_user = True
        bpy.ops.wm.save_as_mainfile(filepath=str(inner))

        bpy.ops.wm.read_factory_settings(use_empty=True)
        mesh = bpy.data.meshes.new("Outer mesh")
        obj = bpy.data.objects.new("Outer object", mesh)
        bpy.context.scene.collection.objects.link(obj)
        with bpy.data.libraries.load(str(inner), link=True) as (_, linked):
            linked.materials = ["Nested material"]
        mesh.materials.append(linked.materials[0])
        bpy.ops.wm.save_as_mainfile(filepath=str(outer))
        bpy.data.libraries[0].filepath = bpy.path.relpath(str(inner))
        bpy.ops.wm.save_mainfile()

        bpy.ops.wm.read_factory_settings(use_empty=True)
        with bpy.data.libraries.load(str(outer), link=True) as (_, linked):
            linked.objects = ["Outer object"]
        bpy.context.scene.collection.objects.link(linked.objects[0])
        bpy.ops.wm.save_as_mainfile(filepath=str(main))
        linked.objects[0].library.filepath = bpy.path.relpath(str(outer))
        bpy.ops.wm.save_mainfile()
        bpy.ops.wm.open_mainfile(filepath=str(main), use_scripts=False)
        indirect, = (lib for lib in bpy.data.libraries if lib.parent is not None)
        assert indirect.filepath.startswith("//")
        missing = capture_inventory(bpy.context.scene)["missing_dependencies"]
        assert missing == [str(inner.with_name("missing.png"))], missing


if __name__ == "__main__":
    import traceback

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    failed = False
    for check in (check_inventory, check_nla_keyframes, check_sampled_curve_keeps_sibling_keys,
                  check_nested_library_paths):
        try:
            check()
        except Exception:
            traceback.print_exc()
            failed = True
    if failed:
        # Blender's default --python handling prints errors but can exit zero.
        sys.exit(1)
    print("SceneCheck inventory checks passed")
