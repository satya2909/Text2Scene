"""Camera-space framing evidence for explicitly selected Blender objects."""

from math import isfinite
import re

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector


_EFFECT_NAME = re.compile(r"(?<![a-z0-9])(?:effects?|vfx|fx)(?![a-z0-9])", re.IGNORECASE)


def _project_subject(scene, subjects, evidence):
    camera = scene.camera
    if camera is None:
        return {**evidence, "reason": "missing_camera"}

    depsgraph = bpy.context.evaluated_depsgraph_get()
    camera = camera.evaluated_get(depsgraph)
    if camera.data.type not in {"PERSP", "ORTHO"}:
        return {**evidence, "reason": "unsupported_camera_type"}

    near, far = camera.data.clip_start, camera.data.clip_end
    boxes = []
    fully_inside = True
    overlaps_frame = False
    for subject in subjects:
        obj = subject.evaluated_get(depsgraph)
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


def measure_subject(scene: bpy.types.Scene, subject_names: list[str], frame: int) -> dict:
    """Estimate framing from evaluated bounding boxes and the full camera frame.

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

    original_frame, original_subframe = scene.frame_current, scene.frame_subframe
    original_camera = scene.camera
    with bpy.context.temp_override(scene=scene):
        try:
            scene.frame_set(frame)
            return _project_subject(scene, subjects, evidence)
        finally:
            scene.frame_set(original_frame, subframe=original_subframe)
            if scene.camera != original_camera:
                scene.camera = original_camera
