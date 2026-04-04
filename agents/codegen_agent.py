import os
from jinja2 import Template

SCRIPT_TEMPLATE = Template("""
import bpy
from mathutils import Vector

# Clear scene
bpy.ops.wm.read_homefile(use_empty=True)

def add_object(obj):
    obj_type = obj["type"]

    if obj_type == "cube":
        bpy.ops.mesh.primitive_cube_add(location=obj["position"])
    elif obj_type == "sphere":
        bpy.ops.mesh.primitive_uv_sphere_add(location=obj["position"])
    elif obj_type == "plane":
        bpy.ops.mesh.primitive_plane_add(location=obj["position"])
    else:
        # fallback to cube
        bpy.ops.mesh.primitive_cube_add(location=obj["position"])

    new_obj = bpy.context.active_object

    # Apply scale
    new_obj.scale = obj.get("scale", (1, 1, 1))

    # Material
    mat = bpy.data.materials.new(name="mat")

    color_map = {
        "red": (1, 0, 0, 1),
        "blue": (0, 0, 1, 1),
        "green": (0, 1, 0, 1),
        "pink": (1.0, 0.4, 0.7, 1)
    }

    mat.diffuse_color = color_map.get(obj.get("color", "gray"), (0.8, 0.8, 0.8, 1))
    new_obj.data.materials.append(mat)


# Add objects
{% for obj in objects %}
add_object({
    "type": "{{ obj.type }}",
    "position": {{ obj.position }},
    "scale": {{ obj.scale }},
    "color": "{{ obj.color }}"
})
{% endfor %}

# Add ground (IMPORTANT for visibility)
bpy.ops.mesh.primitive_plane_add(size=20, location=(0, 0, -0.1))

# Add light
bpy.ops.object.light_add(type='{{ lighting }}', location=(5, 5, 5))

# Add camera
bpy.ops.object.camera_add(location={{ camera.position }})
cam = bpy.context.object
bpy.context.scene.camera = cam

# Look at origin
direction = Vector((0, 0, 0)) - cam.location
cam.rotation_euler = direction.to_track_quat('-Z', 'Y').to_euler()
""")

def run(scene_plan: dict) -> str:
    # ✅ Validate lighting
    valid_lights = {"POINT", "SUN", "SPOT", "AREA"}
    raw_lighting = scene_plan.get("lighting", "POINT").upper()
    lighting = raw_lighting if raw_lighting in valid_lights else "POINT"

    # ✅ Sanitize object list
    objects = []
    for obj in scene_plan.get("objects", []):
        objects.append({
        "type": obj.get("type", "cube"),
        "position": obj.get("position", [0, 0, 0]),
        "scale": obj.get("scale", [1, 1, 1]),   # ✅ ADD THIS
        "color": obj.get("color", "gray")
    })

    # ✅ Set camera position
    camera = scene_plan.get("camera", {"position": [5, -5, 5]})
    if "position" not in camera:
        camera["position"] = [5, -5, 5]
    if not objects:
        print("⚠️ No objects found, adding default cube")
        objects.append({
            "type": "cube",
            "position": [0, 0, 0],
            "scale": [1, 1, 1],
            "color": "gray"
        })
    # ✅ Render the script
    script_code = SCRIPT_TEMPLATE.render(
        objects=objects,
        lighting=lighting,
        camera=camera
    )

    os.makedirs("scripts", exist_ok=True)
    script_path = os.path.join("scripts", "temp_model_001.py")
    with open(script_path, "w") as f:
        f.write(script_code)

    return script_path
