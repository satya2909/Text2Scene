"""Exercise typed repairs in a disposable Blender process."""

from math import isclose
from pathlib import Path
import sys


def _apply(scene, *actions):
    from scenecheck.edit_actions import apply_edit_plan
    from scenecheck.edit_plan import parse_edit_plan

    return apply_edit_plan(scene, parse_edit_plan({"schema_version": 1, "actions": list(actions)}))


def _action(kind, target, property_name, value, **extra):
    return {"type": kind, "target": target, "property": property_name, "value": value, **extra}


def _reject(scene, *actions):
    try:
        _apply(scene, *actions)
    except ValueError:
        return
    raise AssertionError(f"Accepted unsupported plan: {actions}")


def check_animated_properties():
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=False)
    scene = bpy.context.scene
    camera = scene.objects["Camera"]
    light = scene.objects["Light"]
    cube = scene.objects["Cube"]

    cube.location.x = 1
    assert cube.keyframe_insert(data_path="location", index=0, frame=1)
    camera.data.lens = 35
    assert camera.data.keyframe_insert(data_path="lens", frame=1)
    assert camera.keyframe_insert(data_path="rotation_euler", index=1, frame=1)
    scene["fixture_light_energy"] = 250.0
    driver = light.data.driver_add("energy").driver
    driver.type = "SUM"
    variable = driver.variables.new()
    variable.targets[0].id_type = "SCENE"
    variable.targets[0].id = scene
    variable.targets[0].data_path = '["fixture_light_energy"]'

    light.location.z = 3
    assert light.keyframe_insert(data_path="location", index=2, frame=1)
    assert light.keyframe_insert(data_path="location", index=2, frame=10)
    animation = light.animation_data
    action, slot = animation.action, animation.action_slot
    track = animation.nla_tracks.new()
    strip = track.strips.new("Fixture NLA", 1, action)
    strip.action_slot = slot
    animation.action = None

    material = bpy.data.materials.new("Animated Material")
    cube.data.materials.clear()
    cube.data.materials.append(material)
    principled = next(node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
    roughness = principled.inputs["Roughness"]
    roughness.default_value = 0.25
    assert roughness.keyframe_insert(data_path="default_value", frame=1)
    animation = material.node_tree.animation_data
    channelbag = animation.action.layers[0].strips[0].channelbag(animation.action_slot)
    channelbag.fcurves[0].data_path = 'nodes["Principled BSDF"].inputs["Roughness"].default_value'
    roughness.default_value = 0.5
    scene.frame_set(1)
    assert roughness.default_value == 0.25

    for action in (
        _action("object", "Cube", "location", [8, 0, 0]),
        _action("camera", "Camera", "lens", 80),
        _action("camera", "Camera", "target", "Cube"),
        _action("light", "Light", "energy", 400),
        _action("light", "Light", "location", [1, 1, 1]),
        _action("material", "Cube", "roughness", 0.75),
    ):
        _reject(scene, action)
    _apply(
        scene,
        _action("object", "Cube", "hide_render", True),
        _action("light", "Light", "color", [0.5, 0.25, 1]),
        _action("material", "Cube", "base_color", [0.25, 0.5, 1, 1]),
    )
    for frame in (1, 2):
        scene.frame_set(frame)
        assert cube.location.x == 1 and cube.hide_render
        assert camera.data.lens == 35
        assert light.data.energy == 250 and light.location.z == 3
        assert tuple(light.data.color) == (0.5, 0.25, 1)
        assert roughness.default_value == 0.25
        assert tuple(principled.inputs["Base Color"].default_value) == (0.25, 0.5, 1, 1)


def check_cross_id_animation():
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=False)
    scene = bpy.context.scene
    camera = scene.objects["Camera"]
    light = scene.objects["Light"]

    assert camera.keyframe_insert(data_path="location", index=0, frame=1)
    animation = camera.animation_data
    channelbag = animation.action.layers[0].strips[0].channelbag(animation.action_slot)
    curve = channelbag.fcurves[0]
    curve.data_path = "data.lens"
    curve.keyframe_points[0].co.y = 22

    driver_curve = light.driver_add("location", 0)
    driver_curve.data_path = "data.energy"
    driver = driver_curve.driver
    driver.type = "SUM"
    scene["fixture_cross_id_energy"] = 330.0
    variable = driver.variables.new()
    variable.targets[0].id_type = "SCENE"
    variable.targets[0].id = scene
    variable.targets[0].data_path = '["fixture_cross_id_energy"]'

    scene.frame_set(1)
    assert camera.data.lens == 22 and light.data.energy == 330
    _reject(scene, _action("camera", "Camera", "lens", 80))
    _reject(scene, _action("light", "Light", "energy", 400))
    _apply(scene, _action("camera", "Camera", "location", [1, 2, 3]))
    scene.frame_set(2)
    assert camera.data.lens == 22 and light.data.energy == 330
    assert tuple(camera.location) == (1, 2, 3)


def check_empty_action():
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=False)
    scene = bpy.context.scene
    cube = scene.objects["Cube"]
    action = bpy.data.actions.new("Empty Action")
    cube.animation_data_create().action = action
    assert action.is_empty
    result = _apply(scene, _action("object", "Cube", "hide_render", True))
    assert cube.hide_render and result.changes[0].new_value is True
    assert cube.animation_data.action == action
    _reject(scene, _action("keyframe_shift", "Cube", "frames", 5))


def check_dependent_aim(hidden=False):
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=False)
    scene = bpy.context.scene
    camera = scene.objects["Camera"]
    cube = scene.objects["Cube"]
    cube.parent = camera
    cube.location = (2, 0, 0)
    bpy.context.view_layer.update()
    original_camera = camera.matrix_world.copy()
    original_target = cube.matrix_world.copy()
    original_lens = camera.data.lens
    if hidden:
        cube.hide_viewport = True
        bpy.context.view_layer.update()
        assert cube.name in bpy.context.view_layer.objects
        assert not cube.evaluated_get(bpy.context.view_layer.depsgraph).is_evaluated
    _reject(
        scene,
        _action("camera", "Camera", "lens", 65),
        _action("camera", "Camera", "location", [0, -1, 0]),
        _action("camera", "Camera", "target", "Cube"),
    )
    assert camera.data.lens == original_lens
    assert camera.matrix_world == original_camera
    if hidden:
        cube.hide_viewport = False
        bpy.context.view_layer.update()
    assert cube.matrix_world == original_target


def check_eye_hidden_aim():
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=False)
    scene = bpy.context.scene
    layer = bpy.context.view_layer
    camera = scene.objects["Camera"]
    cube = scene.objects["Cube"]
    cube.hide_set(True, view_layer=layer)
    cube.location = (3, 2, 1)
    layer.update()
    assert not cube.visible_get(view_layer=layer)
    evaluated_target = cube.evaluated_get(layer.depsgraph)
    assert evaluated_target.is_evaluated
    assert tuple(evaluated_target.matrix_world.translation) == (3, 2, 1)

    result = _apply(scene, _action("camera", "Camera", "target", "Cube"))
    assert result.changes[0].property == "rotation_euler"
    camera_matrix = camera.evaluated_get(layer.depsgraph).matrix_world
    target_position = cube.evaluated_get(layer.depsgraph).matrix_world.translation
    forward = -camera_matrix.to_3x3().col[2].normalized()
    direction = (target_position - camera_matrix.translation).normalized()
    assert forward.dot(direction) > 0.99999
    assert cube.hide_get(view_layer=layer)


def run():
    import bpy
    from mathutils import Vector

    scene = bpy.context.scene

    action = _action

    def apply(*actions):
        return _apply(scene, *actions)

    def reject(*actions):
        _reject(scene, *actions)

    camera = scene.objects["Camera"]
    light = scene.objects["Light"]
    cube = scene.objects["Cube"]
    pointers = [obj.as_pointer() for obj in (camera, light, cube)]
    old_lens, old_energy = camera.data.lens, light.data.energy
    result = apply(
        action("camera", "Camera", "location", [0, -6, 2]),
        action("camera", "Camera", "target", "Cube"),
        action("camera", "Camera", "lens", 55),
        action("light", "Light", "location", [2, 2, 3]),
        action("light", "Light", "energy", 200),
        action("light", "Light", "color", [1, 0.5, 0.25]),
        action("object", "Cube", "scale", [0.5, 1, 2]),
        action("object", "Cube", "hide_render", True),
    )
    assert [obj.as_pointer() for obj in (camera, light, cube)] == pointers
    bpy.context.view_layer.update()
    camera_forward = camera.matrix_world.to_quaternion() @ Vector((0, 0, -1))
    direction = (cube.matrix_world.translation - camera.matrix_world.translation).normalized()
    assert camera_forward.dot(direction) > 0.99999
    assert tuple(camera.location) == (0, -6, 2)
    assert result.changes[1].property == "rotation_euler"
    assert result.changes[1].new_value == tuple(camera.rotation_euler)
    assert camera.data.lens == 55
    assert result.changes[2].target == "Camera"
    assert (result.changes[2].old_value, result.changes[2].new_value) == (old_lens, 55)
    assert tuple(light.location) == (2, 2, 3)
    assert light.data.energy == 200
    assert (result.changes[4].old_value, result.changes[4].new_value) == (old_energy, 200)
    assert tuple(light.data.color) == (1, 0.5, 0.25)
    assert tuple(cube.scale) == (0.5, 1, 2)
    assert cube.hide_render

    reject(action("camera", "Camera", "lens", 65), action("light", "Missing", "energy", 1))
    assert camera.data.lens == 55
    # The targets resolve, but the first edit moves the camera to the aim point.
    reject(
        action("camera", "Camera", "lens", 65),
        action("camera", "Camera", "location", [0, 0, 0]),
        action("camera", "Camera", "target", "Cube"),
    )
    assert camera.data.lens == 55
    assert tuple(camera.location) == (0, -6, 2)
    assert tuple(camera.matrix_world.translation) == (0, -6, 2)
    reject(action("object", "Cube", "vertices", [0, 0, 0]))
    reject(action("camera", "Cube", "lens", 60))
    reject(action("camera", "Camera", "target", "Camera"))
    reject(action("asset_placement", "asset-42", "transform", {
        "location": [1, 2, 3], "rotation_euler": [0, 0, 0], "scale": [1, 1, 1],
    }))

    material = bpy.data.materials.new("Repair Material")
    cube.data.materials.clear()
    cube.data.materials.append(material)
    principled = next(node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
    old_roughness = principled.inputs["Roughness"].default_value
    result = apply(
        action("material", "Cube", "base_color", [0.25, 0.5, 1, 1]),
        action("material", "Cube", "roughness", 0.25, material_slot=0),
        action("material", "Cube", "emission_strength", 2),
    )
    assert tuple(principled.inputs["Base Color"].default_value) == (0.25, 0.5, 1, 1)
    assert principled.inputs["Roughness"].default_value == 0.25
    assert principled.inputs["Emission Strength"].default_value == 2
    assert result.changes[1].material_slot == 0
    assert result.changes[1].old_value == old_roughness
    node = material.node_tree.nodes.new("ShaderNodeValue")
    material.node_tree.links.new(node.outputs[0], principled.inputs["Roughness"])
    reject(action("material", "Cube", "roughness", 0.75))
    assert principled.inputs["Roughness"].is_linked

    other = bpy.data.objects.new("Other Cube", cube.data)
    scene.collection.objects.link(other)
    reject(action("material", "Cube", "base_color", [1, 1, 1, 1]))
    assert tuple(principled.inputs["Base Color"].default_value) == (0.25, 0.5, 1, 1)

    cube.location.x = 0
    cube.keyframe_insert(data_path="location", index=0, frame=1)
    cube.location.x = 5
    cube.keyframe_insert(data_path="location", index=0, frame=10)
    anim = cube.animation_data
    curve = anim.action.layers[0].strips[0].channelbag(anim.action_slot).fcurves[0]
    key = curve.keyframe_points[0]
    key.handle_left_type = key.handle_right_type = "FREE"
    key.handle_left = (-0.5, 0)
    key.handle_right = (2.5, 0)
    result = apply(action("keyframe_shift", "Cube", "frames", 3))
    assert [tuple(point.co) for point in curve.keyframe_points] == [(4, 0), (13, 5)]
    assert isclose(key.handle_left.x, 2.5) and isclose(key.handle_right.x, 5.5)
    assert result.changes[0].old_value == (1, 10)
    assert result.changes[0].new_value == (4, 13)
    apply(action("keyframe_shift", "Cube", "frames", -3))
    assert [tuple(point.co) for point in curve.keyframe_points] == [(1, 0), (10, 5)]


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    run()
    check_animated_properties()
    check_cross_id_animation()
    check_empty_action()
    check_dependent_aim()
    check_dependent_aim(hidden=True)
    check_eye_hidden_aim()
    print("Typed Blender repair checks passed")
