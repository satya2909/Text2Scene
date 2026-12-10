"""Exercise typed repairs in a disposable Blender process."""

from math import isclose
from pathlib import Path
import sys


def run():
    import bpy
    from mathutils import Vector

    from scenecheck.edit_actions import apply_edit_plan
    from scenecheck.edit_plan import parse_edit_plan

    def action(kind, target, property_name, value, **extra):
        return {"type": kind, "target": target, "property": property_name, "value": value, **extra}

    def apply(*actions):
        return apply_edit_plan(scene, parse_edit_plan({"schema_version": 1, "actions": list(actions)}))

    def reject(*actions):
        try:
            apply(*actions)
        except ValueError:
            return
        raise AssertionError(f"Accepted unsupported plan: {actions}")

    scene = bpy.context.scene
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
    print("Typed Blender repair checks passed")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    run()
