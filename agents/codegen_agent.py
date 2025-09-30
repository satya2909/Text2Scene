import os
from jinja2 import Template

SCRIPT_TEMPLATE = Template("""
import bpy
from mathutils import Vector

# Clear default scene
bpy.ops.wm.read_homefile(use_empty=True)

{% for obj in objects %}
# Add {{ obj.type }}
bpy.ops.mesh.primitive_{{ 'uv_sphere' if obj.type == 'sphere' else obj.type }}_add(
    location={{ obj.position }},
    radius={{ obj.radius if obj.radius else 1 }}
)
obj = bpy.context.active_object
mat = bpy.data.materials.new(name="{{ obj.color }}")

{% if obj.color == 'red' %}
mat.diffuse_color = (1, 0, 0, 1)
{% elif obj.color == 'blue' %}
mat.diffuse_color = (0, 0, 1, 1)
{% elif obj.color == 'green' %}
mat.diffuse_color = (0, 1, 0, 1)
{% elif obj.color == 'pink' %}
mat.diffuse_color = (1.0, 0.4, 0.7, 1)
{% else %}
mat.diffuse_color = (0.8, 0.8, 0.8, 1)
{% endif %}

obj.data.materials.append(mat)
{% endfor %}

# Add light
bpy.ops.object.light_add(type='{{ lighting }}', location=(3, 3, 5))

# Add camera and point it at the origin
bpy.ops.object.camera_add(location={{ camera.position }})
cam = bpy.context.object
bpy.context.scene.camera = cam

# Add empty object at origin for camera to track
bpy.ops.object.empty_add(type='PLAIN_AXES', location=(0, 0, 0))
target = bpy.context.object

# Add Track To constraint so camera looks at origin
track_to = cam.constraints.new(type='TRACK_TO')
track_to.target = target
track_to.track_axis = 'TRACK_NEGATIVE_Z'
track_to.up_axis = 'UP_Y'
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
            "type": obj.get("type", "cube"),  # default to cube
            "position": obj.get("position", [0, 0, 0]),
            "color": obj.get("color", "gray"),
            "radius": obj.get("radius", 1)
        })

    # ✅ Set camera position
    camera = scene_plan.get("camera", {"position": [5, -5, 5]})
    if "position" not in camera:
        camera["position"] = [5, -5, 5]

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
