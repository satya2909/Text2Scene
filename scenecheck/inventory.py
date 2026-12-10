"""Read-only inventory of Blender scene data and external references."""

from hashlib import file_digest, sha256
import json
from pathlib import Path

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


def _animations(scene):
    result = []
    for owner in _animated_ids(scene):
        data = owner.animation_data
        if data is None or data.action is None:
            continue

        action = data.action
        channels = list(_action_channels(action, data.action_slot))
        result.append({
            "owner": owner.name_full,
            "owner_type": owner.bl_rna.identifier,
            "action": action.name_full,
            "data_paths": sorted({curve.data_path for curve in channels}),
            "keyframes": sorted({round(point.co.x) for curve in channels for point in curve.keyframe_points}),
        })
    return result


def _external_dependencies():
    missing = set()
    unresolved = set()
    for reference in bpy.utils.blend_paths(absolute=True, packed=False, local=False):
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


def _source_revision(inventory):
    source_path = inventory["source_path"]
    if source_path:
        try:
            with Path(source_path).open("rb") as source:
                saved_digest = file_digest(source, "sha256").hexdigest()
        except OSError:
            saved_digest = None
        if saved_digest is not None and not bpy.data.is_dirty:
            return f"blend-sha256:{saved_digest}"
    else:
        saved_digest = None

    snapshot = json.dumps([saved_digest, inventory], sort_keys=True).encode()
    return f"inventory-sha256:{sha256(snapshot).hexdigest()}"


def _camera_info(camera):
    if camera is None:
        return None
    data = camera.data
    return {
        "name": camera.name_full,
        "type": data.type,
        "lens": data.lens,
        "clip_start": data.clip_start,
        "clip_end": data.clip_end,
    }


def capture_inventory(scene: bpy.types.Scene) -> dict:
    """Capture JSON-ready facts without evaluating another frame or saving."""
    render = scene.render
    collections = {scene.collection, *scene.collection.children_recursive}
    animations = _animations(scene)
    missing, unresolved = _external_dependencies()
    inventory = {
        "source_path": bpy.data.filepath or None,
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
                "collections": sorted(collection.name_full for collection in obj.users_collection),
                "hide_render": obj.hide_render,
            }
            for obj in sorted(scene.objects, key=lambda item: item.name_full)
        ],
        "animations": animations,
        "keyframes": sorted({frame for animation in animations for frame in animation["keyframes"]}),
        "missing_dependencies": missing,
        "unresolved_dependencies": unresolved,
    }
    inventory["source_revision"] = _source_revision(inventory)
    return inventory
