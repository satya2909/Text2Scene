"""Read-only inventory of Blender scene data and external references."""

from collections import defaultdict
from hashlib import file_digest
from pathlib import Path
from uuid import uuid4

import bpy


def _action_channels(action, slot):
    if action.is_action_legacy:
        yield from action.fcurves
        return
    if slot is not None:
        for layer in action.layers:
            for strip in layer.strips:
                if strip.type == "KEYFRAME":
                    channelbag = strip.channelbag(slot)
                    if channelbag is not None:
                        yield from channelbag.fcurves


def _animated_ids(scene):
    owners = {scene, scene.world}
    for obj in scene.objects:
        owners.update((obj, obj.data, getattr(obj.data, "shape_keys", None)))
        owners.update(slot.material for slot in obj.material_slots)
    owners.discard(None)
    owners.update(owner.node_tree for owner in tuple(owners) if getattr(owner, "node_tree", None))
    return sorted(owners, key=lambda owner: (owner.bl_rna.identifier, owner.name_full))


def _animation(owner, source, action, channels, keyframes, mapping):
    frames = sorted({round(frame) for frame in keyframes})
    coverage = "keyframes" if frames else "static"
    if mapping == "unknown" or (source == "nla" and not frames):
        coverage = "unknown"
    if any(curve.sampled_points for curve in channels if not curve.mute):
        coverage = "unknown"
    return {
        "owner": owner.name_full,
        "owner_type": owner.bl_rna.identifier,
        "source": source,
        "action": action.name_full if action is not None else None,
        "data_paths": sorted({curve.data_path for curve in channels}),
        "keyframes": frames,
        "keyframe_coverage": coverage,
        "mapping": mapping,
    }


def _keyframes(channels):
    return (point.co.x for curve in channels if not curve.mute for point in curve.keyframe_points)


def _nla_animation(owner, track, strip):
    action = strip.action
    channels = list(_action_channels(action, strip.action_slot)) if action is not None else []
    keyframes = []
    mapping = "unknown"
    if (
        strip.type == "CLIP"
        and action is not None
        and not strip.use_animated_time
        and strip.repeat == 1
    ):
        mapping = "scene_frames"
        start, end = strip.action_frame_start, strip.action_frame_end
        for key in _keyframes(channels):
            if start <= key <= end:
                offset = end - key if strip.use_reverse else key - start
                frame = strip.frame_start + offset * strip.scale
                if strip.frame_start <= frame <= strip.frame_end:
                    keyframes.append(frame)

    return {
        **_animation(owner, "nla", action, channels, keyframes, mapping),
        "track": track.name,
        "strip": strip.name,
        "strip_type": strip.type,
    }


def _animations(scene):
    result = []
    for owner in _animated_ids(scene):
        data = getattr(owner, "animation_data", None)
        if data is None:
            continue

        if data.action is not None:
            action = data.action
            channels = list(_action_channels(action, data.action_slot))
            if data.use_tweak_mode:
                result.append(_animation(owner, "action", action, channels, [], "unknown"))
            else:
                result.append(_animation(owner, "action", action, channels, _keyframes(channels), "scene_frames"))

        if data.drivers:
            result.append(_animation(owner, "drivers", None, data.drivers, [], "unknown"))

        if data.use_nla:
            has_solo_track = any(track.is_solo for track in data.nla_tracks)
            for track in data.nla_tracks:
                if track.mute or (has_solo_track and not track.is_solo):
                    continue
                result.extend(_nla_animation(owner, track, strip) for strip in track.strips if not strip.mute)
    return result


def _scene_paths(scene, unsaved=False):
    # user_map points from each dependency to its consumers; follow the inverse
    # from the authorized scene, stopping at references to other scenes.
    dependencies = defaultdict(set)
    for dependency, users in bpy.data.user_map().items():
        if not isinstance(dependency, bpy.types.Scene):
            for user in users:
                dependencies[user].add(dependency)
    reachable = {scene}
    pending = [scene]
    while pending:
        new = dependencies[pending.pop()] - reachable
        reachable.update(new)
        pending.extend(new)

    for owner, paths in bpy.data.file_path_map(subset=list(reachable)).items():
        library = owner.library
        if library and not library.packed_file:
            # Blender rebases indirect Library.filepath values to the open file.
            yield bpy.path.abspath(library.filepath)
        if getattr(owner, "packed_file", None):
            continue
        for path in paths:
            if path:
                if unsaved and library is None and path.startswith("//"):
                    yield path[2:]
                else:
                    yield bpy.path.abspath(path, library=library)


def _external_dependencies(scene, unsaved=False):
    missing = set()
    unresolved = set()
    for reference in _scene_paths(scene, unsaved):
        if not reference:
            continue
        path = Path(reference)
        if not path.is_absolute() or "<" in path.name or "#" in path.name:
            unresolved.add(reference)
            continue
        try:
            path.stat()
        except (FileNotFoundError, NotADirectoryError):
            missing.add(str(path))
        except (OSError, ValueError):
            unresolved.add(reference)
    return sorted(missing), sorted(unresolved)


def _source_file_revision(source_path):
    if not source_path:
        return None
    try:
        with Path(source_path).open("rb") as source:
            return f"blend-sha256:{file_digest(source, 'sha256').hexdigest()}"
    except OSError:
        return None


def _camera_info(camera):
    if camera is None:
        return None
    if camera.type != "CAMERA":
        return {"name": camera.name_full, "object_type": camera.type}
    data = camera.data
    return {
        "name": camera.name_full,
        "type": data.type,
        "lens": data.lens,
        "clip_start": data.clip_start,
        "clip_end": data.clip_end,
    }


def capture_inventory(scene: bpy.types.Scene, *, source_file=None) -> dict:
    """Capture JSON-ready facts without evaluating another frame or saving."""
    render = scene.render
    source_path = (bpy.data.filepath if source_file is None else source_file) or None
    collections = {scene.collection, *scene.collection.children_recursive}
    animations = _animations(scene)
    keyframes = sorted({frame for animation in animations for frame in animation["keyframes"]})
    coverage = "keyframes" if keyframes else "static"
    if any(animation["keyframe_coverage"] == "unknown" for animation in animations):
        coverage = "unknown"
    missing, unresolved = _external_dependencies(scene, source_path is None)
    return {
        "source_path": source_path,
        "source_file_revision": _source_file_revision(source_path),
        # Disk bytes and the dirty flag cannot establish a revision for live Blender data.
        "source_revision": "unknown",
        "capture_id": uuid4().hex,
        "scene_name": scene.name_full,
        "frame_range": [scene.frame_start, scene.frame_end],
        "fps": render.fps / render.fps_base,
        "camera": _camera_info(scene.camera),
        "render_settings": {
            "engine": render.engine,
            "resolution_x": render.resolution_x,
            "resolution_y": render.resolution_y,
            "resolution_percentage": render.resolution_percentage,
            "filepath": render.filepath,
            "file_format": render.image_settings.file_format,
            "film_transparent": render.film_transparent,
        },
        "collections": [
            {
                "name": collection.name_full,
                "children": sorted(child.name_full for child in collection.children),
            }
            for collection in sorted(collections, key=lambda item: item.name_full)
        ],
        "objects": [
            {
                "name": obj.name_full,
                "type": obj.type,
                "parent": obj.parent.name_full if obj.parent else None,
                "collections": sorted(c.name_full for c in obj.users_collection if c in collections),
                "hide_render": obj.hide_render,
            }
            for obj in sorted(scene.objects, key=lambda item: item.name_full)
        ],
        "animations": animations,
        "keyframes": keyframes,
        "keyframe_coverage": coverage,
        "missing_dependencies": missing,
        "unresolved_dependencies": unresolved,
    }
