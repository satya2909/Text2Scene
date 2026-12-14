"""Camera-space framing evidence for explicitly selected Blender objects."""

import json
from math import isfinite
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector


_EFFECT_NAME = re.compile(r"(?<![a-z0-9])(?:effects?|vfx|fx)(?![a-z0-9])", re.IGNORECASE)


def _has_drivers(data):
    return data and data.animation_data and bool(data.animation_data.drivers)


def _viewport_transform_supported(obj):
    # Constraints, drivers, and bone/vertex parenting can sample another
    # object's geometry, even when this object's own stack is empty.
    while obj:
        if obj.constraints or _has_drivers(obj) or (obj.parent and obj.parent_type != "OBJECT"):
            return False
        if obj.parent and obj.parent.type == "CURVE" and obj.parent.data.use_path:
            # Even ordinary object parenting can follow the evaluated path.
            return False
        obj = obj.parent
    return True


def _viewport_geometry_supported(obj):
    # A plain mesh and a fixed-count Array with no external inputs use the
    # same geometry settings in both graphs. Other stacks may branch on
    # evaluation mode or depend on geometry evaluated elsewhere.
    if obj.type != "MESH" or obj.instance_type != "NONE" or not _viewport_transform_supported(obj):
        return False
    if _has_drivers(obj.data) or _has_drivers(obj.data.shape_keys):
        return False
    for modifier in obj.modifiers:
        if modifier.show_viewport != modifier.show_render:
            return False
        if modifier.show_render and not (
            modifier.type == "ARRAY" and modifier.fit_type == "FIXED_COUNT"
            and not modifier.use_object_offset and not modifier.start_cap and not modifier.end_cap
        ):
            return False
    return True


def _project_subject(scene, subjects, evidence):
    camera = scene.camera
    if camera is None:
        return {**evidence, "reason": "missing_camera"}
    if camera.type != "CAMERA":
        return {**evidence, "reason": "unsupported_camera_type"}

    depsgraph = bpy.context.evaluated_depsgraph_get()
    camera = camera.evaluated_get(depsgraph)
    if camera.data.type not in {"PERSP", "ORTHO"}:
        return {**evidence, "reason": "unsupported_camera_type"}
    if not _viewport_transform_supported(camera) or _has_drivers(camera.data):
        return {**evidence, "reason": "render_geometry_unverified", "object": camera.name_full}

    near, far = camera.data.clip_start, camera.data.clip_end
    boxes = []
    fully_inside = True
    overlaps_frame = False
    for subject in subjects:
        obj = subject.evaluated_get(depsgraph)
        if depsgraph.mode == "VIEWPORT" and not _viewport_geometry_supported(obj):
            return {**evidence, "reason": "render_geometry_unverified", "object": subject.name_full}
        corners = [tuple(corner) for corner in obj.bound_box]
        if not obj.is_evaluated or all(corner == (-1, -1, -1) for corner in corners):
            return {**evidence, "reason": "unavailable_subject_bounds"}

        points = [
            world_to_camera_view(scene, camera, obj.matrix_world @ Vector(corner))
            for corner in corners
        ]
        if not all(isfinite(value) for point in points for value in point):
            return {**evidence, "reason": "nonfinite_projection"}

        nearest = min(point.z for point in points)
        farthest = max(point.z for point in points)
        if farthest <= 0:
            fully_inside = False
            continue
        if nearest <= 0 and camera.data.type == "PERSP":
            return {**evidence, "reason": "subject_crosses_camera_plane"}

        left, right = min(point.x for point in points), max(point.x for point in points)
        bottom, top = min(point.y for point in points), max(point.y for point in points)
        boxes.append((left, bottom, right, top))
        fully_inside &= (
            0 <= left <= right <= 1 and 0 <= bottom <= top <= 1 and near <= nearest <= farthest <= far
        )
        overlaps_frame |= (
            right >= 0 and left <= 1 and top >= 0 and bottom <= 1 and farthest >= near and nearest <= far
        )

    bounds = None
    area = 0.0
    if boxes:
        left = min(box[0] for box in boxes)
        bottom = min(box[1] for box in boxes)
        right = max(box[2] for box in boxes)
        top = max(box[3] for box in boxes)
        bounds = [left, bottom, right, top]
        area = (right - left) * (top - bottom)

    return {
        **evidence,
        "status": "measured",
        "bounds": bounds,
        "in_frame": fully_inside,
        "framing": "inside" if fully_inside else "partial" if overlaps_frame else "outside",
        "projected_area": area,
    }


def _measure_snapshot(scene, selected_names, evidence):
    executable = bpy.app.binary_path
    if not executable:
        return {**evidence, "reason": "blender_executable_unavailable"}

    try:
        with TemporaryDirectory(prefix="scenecheck-") as directory:
            directory = Path(directory)
            snapshot = directory / "scene.blend"
            request = directory / "request.json"
            response = directory / "response.json"
            bpy.data.libraries.write(str(snapshot), {scene}, path_remap="ABSOLUTE")
            request.write_text(
                json.dumps({
                    "scene": scene.name_full,
                    "view_layer": bpy.context.view_layer.name if bpy.context.scene == scene else None,
                    "subjects": sorted(selected_names),
                    "evidence": evidence,
                }),
                encoding="utf-8",
            )
            subprocess.run(
                [
                    executable, "--background", "--factory-startup", "--disable-autoexec",
                    str(snapshot), "--python-exit-code", "1", "--python", str(Path(__file__).resolve()),
                    "--", str(request), str(response),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return json.loads(response.read_text(encoding="utf-8"))
    except (OSError, RuntimeError, subprocess.CalledProcessError, json.JSONDecodeError):
        return {**evidence, "reason": "isolated_evaluation_failed"}


def measure_subject(scene: bpy.types.Scene, subject_names: list[str], frame: int,
                    *, live_frame_handlers: bool = False) -> dict:
    """Estimate framing from evaluated bounding boxes and the full camera frame.

    The evaluated frame comes from a temporary snapshot in a separate process.
    Active Edit Mode geometry and live frame callbacks are unsupported.
    Bounds are [left, bottom, right, top] in normalized camera coordinates.
    Projected area is the unclipped area of the enclosing rectangle in units
    of a full frame. Framing estimates use that geometry and the clip planes.
    Omitted descendants with an effect, FX, or VFX name tag are listed separately.
    """
    objects_by_name = {obj.name_full: obj for obj in scene.objects}
    selected_names = set(subject_names)
    subjects = [
        objects_by_name[name] for name in sorted(selected_names & objects_by_name.keys())
    ]
    excluded_effects = {
        child.name_full
        for subject in subjects
        for child in subject.children_recursive
        if child.name_full in objects_by_name
        and child.name_full not in selected_names
        and _EFFECT_NAME.search(child.name_full)
    }
    evidence = {
        "frame": frame,
        "evaluation_mode": "viewport",
        "status": "unknown",
        "bounds": None,
        "in_frame": None,
        "framing": "unknown",
        "projected_area": None,
        "excluded_effect_objects": sorted(excluded_effects),
        "occlusion": "unknown",
    }
    if not subject_names:
        return {**evidence, "reason": "no_subjects"}
    if selected_names - objects_by_name.keys():
        return {**evidence, "reason": "missing_subject"}

    # An edited object can affect the subject indirectly through a modifier.
    if any(obj.mode == "EDIT" for obj in bpy.data.objects):
        return {**evidence, "reason": "live_edit_mode"}
    handlers = bpy.app.handlers
    if live_frame_handlers or handlers.frame_change_pre or handlers.frame_change_post:
        return {**evidence, "reason": "live_frame_change_handlers"}

    return _measure_snapshot(scene, selected_names, evidence)


def _run_snapshot():
    request_path, response_path = sys.argv[sys.argv.index("--") + 1:]
    request = json.loads(Path(request_path).read_text(encoding="utf-8"))
    scene = next(scene for scene in bpy.data.scenes if scene.name_full == request["scene"])
    objects_by_name = {obj.name_full: obj for obj in scene.objects}
    subjects = [objects_by_name[name] for name in request["subjects"]]
    evidence = request["evidence"]
    view_layer = scene.view_layers.get(request["view_layer"]) if request["view_layer"] else None
    with bpy.context.temp_override(scene=scene, view_layer=view_layer or scene.view_layers[0]):
        scene.frame_set(evidence["frame"])
        result = _project_subject(scene, subjects, evidence)
        if bpy.app.autoexec_fail:
            result = {**evidence, "reason": "scripted_evaluation_blocked"}
    Path(response_path).write_text(json.dumps(result, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    _run_snapshot()
