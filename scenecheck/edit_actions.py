"""Apply validated edits to a scene supplied by the disposable preview worker."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from math import isfinite
from typing import TYPE_CHECKING

from .contracts import SCHEMA_VERSION
from .edit_plan import EditAction, EditPlan, EditValue, parse_edit_plan
from .inventory import _action_channels, _animated_ids

if TYPE_CHECKING:
    import bpy


@dataclass(frozen=True)
class EditChange:
    type: str
    target: str
    property: str
    old_value: EditValue
    new_value: EditValue
    material_slot: int | None = None


@dataclass(frozen=True)
class EditResult:
    changes: tuple[EditChange, ...]
    schema_version: int = SCHEMA_VERSION


@dataclass(frozen=True)
class _Mutation:
    property: str
    read: Callable[[], EditValue]
    write: Callable[[EditValue], None]
    desired: Callable[[EditValue], EditValue]
    report_value: Callable[[EditValue], EditValue] = lambda value: value
    verify: Callable[[], None] | None = None


_OBJECT_TYPES = {
    "EMPTY", "MESH", "CURVE", "SURFACE", "META", "FONT", "CURVES", "POINTCLOUD",
    "VOLUME", "GREASEPENCIL", "LIGHT_PROBE",
}
_EULER_MODES = {"XYZ", "XZY", "YXZ", "YZX", "ZXY", "ZYX"}
_TRANSFORM_PROPERTIES = {"location", "rotation_euler", "scale"}
_STATIC_EDIT_ATTRIBUTES = _TRANSFORM_PROPERTIES | {
    "delta_rotation_euler", "hide_render", "lens", "energy", "color", "default_value",
}
_TRANSFORM_CHANNELS = _TRANSFORM_PROPERTIES | {
    "rotation_quaternion", "rotation_axis_angle", "delta_location", "delta_rotation_euler",
    "delta_rotation_quaternion", "delta_scale",
}
_MATERIAL_SOCKETS = {
    "base_color": "Base Color",
    "roughness": "Roughness",
    "emission_strength": "Emission Strength",
}
_MAX_KEYFRAMES = 10_000
_MAX_FRAME = 1_048_574


def _resolve(scene, name):
    obj = scene.objects.get(name)
    if obj is None:
        raise ValueError(f"Object {name!r} is absent from the scene")
    return obj


def _require_editable(block):
    if not block.is_editable or block.override_library is not None:
        raise ValueError(f"{block.name!r} must be local editable data")


def _require_single_user(block):
    _require_editable(block)
    # Fake users keep an ID in the file but do not reference it from another object.
    if block.users - int(block.use_fake_user) > 1:
        raise ValueError(f"{block.name!r} is shared by multiple data blocks")


def _read_attribute(owner, name):
    value = getattr(owner, name)
    if type(value) in (float, int, bool):
        return value
    return tuple(value)


def _animation_curves(animation):
    yield from animation.drivers
    if animation.action is not None and not animation.action.is_empty:
        yield from _action_channels(animation.action, animation.action_slot)
    if animation.use_nla:
        strips = [strip for track in animation.nla_tracks for strip in track.strips]
        while strips:
            strip = strips.pop()
            if strip.action is not None and not strip.action.is_empty:
                yield from _action_channels(strip.action, strip.action_slot)
            strips.extend(strip.strips)


def _animated_properties(scene):
    # An FCurve lives on its action or driver owner, but an RNA path can reach
    # another ID (such as Camera.data) or look up a shader input by name.
    properties = set()
    for block in _animated_ids(scene):
        animation = getattr(block, "animation_data", None)
        if animation is None:
            continue
        for curve in _animation_curves(animation):
            prefix, _, attribute = curve.data_path.rpartition(".")
            if attribute not in _STATIC_EDIT_ATTRIBUTES:
                continue
            try:
                owner = block.path_resolve(prefix) if prefix else block
            except ValueError:
                continue
            if hasattr(owner, "bl_rna"):
                properties.add((owner, attribute))
    return properties


def _require_static(animated, owner, attribute):
    if (owner, attribute) in animated:
        raise ValueError(f"{attribute} is controlled by animation or a driver")


def _property_mutation(animated, owner, name, value, *, attribute=None, desired=None, verify=None):
    attribute = attribute or name
    if owner.is_property_readonly(attribute):
        raise ValueError(f"{name} is read-only")
    _require_static(animated, owner, attribute)
    return _Mutation(
        name, lambda: _read_attribute(owner, attribute),
        lambda new_value: setattr(owner, attribute, new_value),
        desired or (lambda _old: value),
        verify=verify,
    )


def _aim_camera(scene, camera, action, animated):
    target = _resolve(scene, action.value)
    if target == camera:
        raise ValueError("Camera and aim target must be different objects")
    if (
        camera.rotation_mode not in _EULER_MODES
        or camera.parent is not None
        or len(camera.constraints)
        or any(camera.delta_rotation_euler)
        or camera.scale.z <= 0
        or camera.delta_scale.z <= 0
    ):
        raise ValueError("Camera aim requires an unparented Euler camera with a direct rotation")
    _require_static(animated, camera, "delta_rotation_euler")

    def evaluated_pair(layer):
        layer.update()
        graph = layer.depsgraph
        evaluated_camera = camera.evaluated_get(graph)
        evaluated_target = target.evaluated_get(graph)
        if evaluated_camera.is_evaluated and evaluated_target.is_evaluated:
            return evaluated_camera, evaluated_target
        return None

    # The per-layer eye toggle can hide an object that Blender still evaluates.
    # A globally disabled object can instead return its original, stale data.
    layer = next(
        (
            layer for layer in scene.view_layers
            if layer.objects.get(camera.name) == camera
            and layer.objects.get(target.name) == target
            and evaluated_pair(layer) is not None
        ),
        None,
    )
    if layer is None:
        raise ValueError("Camera and aim target must be evaluated in a shared view layer")

    def evaluated_direction():
        pair = evaluated_pair(layer)
        if pair is None:
            raise ValueError("Camera and aim target must both be evaluated")
        evaluated_camera, evaluated_target = pair
        camera_matrix = evaluated_camera.matrix_world.copy()
        direction = evaluated_target.matrix_world.translation - camera_matrix.translation
        if not all(isfinite(component) for component in direction) or direction.length_squared <= 1e-12:
            raise ValueError("Camera and aim target need distinct finite positions")
        return camera_matrix, direction.normalized()

    def rotation(_old):
        _, direction = evaluated_direction()
        return tuple(direction.to_track_quat("-Z", "Y").to_euler(camera.rotation_mode))

    def verify():
        matrix, direction = evaluated_direction()
        forward = -matrix.to_3x3().col[2].normalized()
        if not forward.dot(direction) >= 0.99999:
            raise ValueError("Evaluated camera does not point at the aim target")

    return _property_mutation(animated, camera, "rotation_euler", None, desired=rotation, verify=verify)


def _material_mutation(scene, obj, action, animated):
    index = action.material_slot
    if index >= len(obj.material_slots) or obj.material_slots[index].material is None:
        raise ValueError(f"Object {obj.name!r} has no material in slot {index}")
    slot = obj.material_slots[index]
    material = slot.material
    if slot.link == "DATA":
        _require_single_user(obj.data)
    _require_single_user(material)
    tree = material.node_tree
    renderer = {"CYCLES": "CYCLES", "BLENDER_EEVEE": "EEVEE"}.get(scene.render.engine, "ALL")
    output = tree.get_output_node(renderer) if tree is not None else None
    surface = output.inputs.get("Surface") if output is not None else None
    if surface is None or len(surface.links) != 1:
        raise ValueError(f"Material {material.name!r} needs a directly connected Principled BSDF")
    link = surface.links[0]
    shader = link.from_node
    if shader.type != "BSDF_PRINCIPLED" or shader.mute or not link.is_valid or link.is_muted:
        raise ValueError(f"Material {material.name!r} needs a directly connected Principled BSDF")
    socket = shader.inputs.get(_MATERIAL_SOCKETS[action.property])
    if socket is None or socket.is_linked:
        raise ValueError(f"Material {material.name!r} needs an unlinked {action.property} input")
    return _property_mutation(animated, socket, action.property, action.value, attribute="default_value")


def _keyframe_mutation(obj, action):
    animation = obj.animation_data
    if animation is None or animation.action is None or animation.action.is_empty or len(animation.nla_tracks):
        raise ValueError("Keyframe shifts require an active action without NLA tracks")
    _require_single_user(animation.action)
    curves = tuple(_action_channels(animation.action, animation.action_slot))
    if any(
        curve.data_path not in _TRANSFORM_CHANNELS or len(curve.modifiers) or len(curve.sampled_points)
        for curve in curves
    ):
        raise ValueError("Only directly keyed object transform channels can be shifted")
    count = sum(len(curve.keyframe_points) for curve in curves)
    if not 1 <= count <= _MAX_KEYFRAMES:
        raise ValueError(f"Keyframe shifts require between 1 and {_MAX_KEYFRAMES} keyframes")

    def read():
        return tuple(
            value
            for curve in curves
            for point in curve.keyframe_points
            for value in (point.co.x, point.handle_left.x, point.handle_right.x)
        )

    def desired(old):
        shifted = tuple(value + action.value for value in old)
        if any(not isfinite(value) for value in shifted) or any(abs(time) > _MAX_FRAME for time in shifted[::3]):
            raise ValueError("Shifted keyframes exceed Blender's frame range")
        return shifted

    def write(values):
        coordinates = iter(values)
        for curve in curves:
            for point in curve.keyframe_points:
                point.co.x = next(coordinates)
                point.handle_left.x = next(coordinates)
                point.handle_right.x = next(coordinates)
            curve.update()
        animation.action.update_tag()

    return _Mutation("frames", read, write, desired, lambda values: values[::3])


def _prepare(scene, action, animated, assets=None):
    if action.type == "asset_placement":
        if assets is None or action.target not in assets:
            raise ValueError("Asset placement requires a validated asset importer")
        from .asset_import import import_asset, place_asset
        asset, spec, limits, rights_review = assets[action.target]
        state = {"imported": None}

        def read():
            imported = state["imported"]
            return () if imported is None else (tuple(imported.root.location), tuple(imported.root.rotation_euler), tuple(imported.root.scale))

        def write(value):
            if value == ():
                imported = state["imported"]
                if imported is not None:
                    import bpy
                    for obj in (*imported.objects, imported.root):
                        bpy.data.objects.remove(obj, do_unlink=True)
                    bpy.data.collections.remove(imported.collection)
                    state["imported"] = None
            else:
                imported = import_asset(scene, asset, spec, limits, rights_review)
                state["imported"] = imported
                place_asset(scene, imported, value)

        return _Mutation("transform", read, write, lambda _old: action.value)

    obj = _resolve(scene, action.target)
    _require_editable(obj)
    if len(obj.users_scene) != 1:
        raise ValueError(f"Object {obj.name!r} is shared by multiple scenes")
    allowed_types = _OBJECT_TYPES
    if action.type in ("camera", "light"):
        allowed_types = {action.type.upper()}
    elif action.type == "keyframe_shift":
        allowed_types = _OBJECT_TYPES | {"CAMERA", "LIGHT"}
    if obj.type not in allowed_types:
        raise ValueError(f"{obj.type} objects do not support {action.type} edits")

    name = action.property
    if name in _TRANSFORM_PROPERTIES or name == "hide_render":
        if name == "rotation_euler" and obj.rotation_mode not in _EULER_MODES:
            raise ValueError("Euler rotation edits require an object in Euler rotation mode")
        return _property_mutation(animated, obj, name, action.value)
    if name == "target":
        return _aim_camera(scene, obj, action, animated)
    if action.type == "material":
        return _material_mutation(scene, obj, action, animated)
    if action.type == "keyframe_shift":
        return _keyframe_mutation(obj, action)

    _require_single_user(obj.data)
    if name == "lens" and obj.data.type != "PERSP":
        raise ValueError("Lens edits require a perspective camera")
    return _property_mutation(animated, obj.data, name, action.value)


def apply_edit_plan(scene: bpy.types.Scene, plan: EditPlan, assets=None) -> EditResult:
    """Apply a plan in order and report actual Blender values before and after.

    The caller supplies an isolated scene loaded from a disposable .blend copy.
    All targets are resolved before writing. Failed writes restore earlier edits.
    """
    if type(plan) is not EditPlan:
        raise ValueError("Expected a validated EditPlan")
    plan = parse_edit_plan(asdict(plan))

    animated = set()
    if any(action.type not in ("keyframe_shift", "asset_placement") for action in plan.actions):
        animated = _animated_properties(scene)
    prepared = []
    for index, action in enumerate(plan.actions, 1):
        try:
            prepared.append(_prepare(scene, action, animated, assets))
        except ValueError as error:
            raise ValueError(f"Action {index} on {action.target!r}: {error}") from error

    changes = []
    history = []
    for index, (action, mutation) in enumerate(zip(plan.actions, prepared, strict=True), 1):
        try:
            old = mutation.read()
            new = mutation.desired(old)
            history.append((mutation, old))
            mutation.write(new)
            if mutation.verify is not None:
                mutation.verify()
            changes.append(EditChange(
                action.type, action.target, mutation.property, mutation.report_value(old),
                mutation.report_value(mutation.read()), action.material_slot,
            ))
        except Exception as error:
            rollback_errors = []
            for previous, old_value in reversed(history):
                try:
                    previous.write(old_value)
                except Exception as rollback_error:
                    rollback_errors.append(f"{previous.property}: {rollback_error}")
            if history:
                for layer in scene.view_layers:
                    if layer.depsgraph is not None:
                        try:
                            layer.update()
                        except Exception as rollback_error:
                            rollback_errors.append(f"view layer {layer.name}: {rollback_error}")
            message = f"Action {index} on {action.target!r}: {error}"
            if rollback_errors:
                raise RuntimeError(f"{message}. Rollback failed: {'; '.join(rollback_errors)}") from error
            raise ValueError(message) from error
    return EditResult(tuple(changes))
