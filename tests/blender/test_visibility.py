"""Run from factory startup in background Blender with auto-execution disabled."""

import json
from math import isclose
from pathlib import Path
import sys
import traceback


def fixture():
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=False)
    scene = bpy.context.scene
    scene.render.resolution_x = scene.render.resolution_y = 1000
    camera = scene.camera
    camera.location = (0, 0, 10)
    camera.rotation_euler = (0, 0, 0)
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = 8
    return scene, scene.objects["Cube"]


def check_animated_subject(measure_subject):
    scene, cube = fixture()
    cube.keyframe_insert(data_path="location", frame=1)
    cube.location.x = 9
    cube.keyframe_insert(data_path="location", frame=24)
    scene.frame_set(10, subframe=0.25)
    original_location = tuple(cube.location)

    centered = measure_subject(scene, [cube.name], 1)
    assert centered["status"] == "measured"
    assert centered["in_frame"] is True
    assert centered["bounds"] == [0.375, 0.375, 0.625, 0.625]
    assert isclose(centered["projected_area"], 0.0625)
    json.dumps(centered, allow_nan=False)

    outside = measure_subject(scene, [cube.name], 24)
    assert outside["in_frame"] is False
    assert outside["framing"] == "outside"
    assert outside["bounds"][0] > 1
    assert (scene.frame_current, scene.frame_subframe) == (10, 0.25)
    assert tuple(cube.location) == original_location


def check_explicit_effect_selection(measure_subject):
    import bpy

    scene, cube = fixture()
    bpy.ops.mesh.primitive_cube_add(size=8)
    effect = bpy.context.object
    effect.name = "Smoke Effect"
    effect.parent = cube

    subject_only = measure_subject(scene, [cube.name], 1)
    assert subject_only["bounds"] == [0.375, 0.375, 0.625, 0.625]
    assert subject_only["excluded_effect_objects"] == [effect.name]

    with_effect = measure_subject(scene, [cube.name, effect.name], 1)
    assert with_effect["bounds"] == [0, 0, 1, 1]
    assert with_effect["excluded_effect_objects"] == []


def check_evaluated_bounds_and_partial_framing(measure_subject):
    scene, cube = fixture()
    cube.location.x = 3.25
    copies = cube.modifiers.new("Extended bound", "ARRAY")
    copies.relative_offset_displace = (0.5, 0, 0)

    result = measure_subject(scene, [cube.name], 1)
    assert result["bounds"] == [0.78125, 0.375, 1.15625, 0.625]
    assert isclose(result["projected_area"], 0.09375)
    assert result["in_frame"] is False
    assert result["framing"] == "partial"


def check_unknown_measurements(measure_subject):
    scene, cube = fixture()
    scene.frame_set(12, subframe=0.5)

    for names in ([], ["Missing"], [cube.name, "Missing"]):
        result = measure_subject(scene, names, 1)
        assert result["status"] == "unknown"
        assert result["in_frame"] is None
        assert result["bounds"] is None
        assert result["projected_area"] is None

    scene.camera = None
    result = measure_subject(scene, [cube.name], 1)
    assert result["status"] == "unknown"
    assert result["in_frame"] is None
    assert (scene.frame_current, scene.frame_subframe) == (12, 0.5)


def check_behind_camera(measure_subject):
    scene, cube = fixture()
    scene.camera.data.type = "PERSP"
    cube.location.z = 15

    result = measure_subject(scene, [cube.name], 1)
    assert result["status"] == "measured"
    assert result["framing"] == "outside"
    assert result["in_frame"] is False
    assert result["projected_area"] == 0

    cube.location.z = 10
    result = measure_subject(scene, [cube.name], 1)
    assert result["status"] == "unknown"
    assert result["bounds"] is None


def check_camera_switch(measure_subject):
    import bpy

    scene, cube = fixture()
    original_camera = scene.camera
    alternate_camera = original_camera.copy()
    scene.collection.objects.link(alternate_camera)
    alternate_camera.location.x = 10
    scene.timeline_markers.new("First angle", frame=1).camera = original_camera
    scene.timeline_markers.new("Second angle", frame=10).camera = alternate_camera
    scene.frame_set(1, subframe=0.5)

    result = measure_subject(scene, [cube.name], 10)
    assert result["framing"] == "outside"
    assert scene.camera == original_camera
    assert (scene.frame_current, scene.frame_subframe) == (1, 0.5)


def check_unkeyed_edit_is_preserved(measure_subject):
    import bpy

    scene, cube = fixture()
    cube.keyframe_insert(data_path="location", frame=1)
    scene.frame_set(1)
    cube.location.x = 7
    frame_changes = []

    def track_live_evaluation(changed_scene, depsgraph):
        frame_changes.append(changed_scene.frame_current)

    bpy.app.handlers.frame_change_post.append(track_live_evaluation)
    try:
        result = measure_subject(scene, [cube.name], 10)
    finally:
        bpy.app.handlers.frame_change_post.remove(track_live_evaluation)

    assert result["bounds"] == [0.375, 0.375, 0.625, 0.625]
    assert cube.location.x == 7
    assert (scene.frame_current, scene.frame_subframe) == (1, 0)
    assert frame_changes == []


def check_non_camera_object(measure_subject):
    scene, cube = fixture()
    scene.camera = cube

    result = measure_subject(scene, [cube.name], 1)
    assert result["status"] == "unknown"
    assert result["reason"] == "unsupported_camera_type"
    assert result["bounds"] is None
    assert scene.camera == cube


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from scenecheck.visibility import measure_subject

    failed = False
    for check in (
        check_animated_subject,
        check_explicit_effect_selection,
        check_evaluated_bounds_and_partial_framing,
        check_unknown_measurements,
        check_behind_camera,
        check_camera_switch,
        check_unkeyed_edit_is_preserved,
        check_non_camera_object,
    ):
        try:
            check(measure_subject)
        except Exception:
            traceback.print_exc()
            failed = True
    if failed:
        sys.exit(1)
    print("SceneCheck visibility checks passed (8)")
