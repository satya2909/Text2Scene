import subprocess
import os
from core.logger import log_event


def run(script_path: str):
    if not script_path:
        raise ValueError("Missing script_path")

    blend_output_path = os.path.abspath("outputs/scenes/generated_scene.blend")
    os.makedirs(os.path.dirname(blend_output_path), exist_ok=True)

    render_cmd = f'''
import bpy

# Reset scene
bpy.ops.wm.read_factory_settings(use_empty=True)

# Execute generated script
exec(compile(open(r"""{script_path}""").read(), r"""{script_path}""", 'exec'))

# Set render engine
bpy.context.scene.render.engine = 'CYCLES'

# Set resolution
bpy.context.scene.render.resolution_x = 1024
bpy.context.scene.render.resolution_y = 1024

# Output path
output_path = r"{os.path.abspath('outputs/renders/render.png')}"
bpy.context.scene.render.filepath = output_path

# Set format
bpy.context.scene.render.image_settings.file_format = 'PNG'

# Render image
bpy.ops.render.render(write_still=True)

# Save .blend (optional)
bpy.ops.wm.save_as_mainfile(filepath=r"{os.path.abspath('outputs/scenes/generated_scene.blend')}")

print("RENDER_PATH:", output_path)
'''

    render_wrapper_path = os.path.abspath("scripts/render_wrapper.py")
    os.makedirs(os.path.dirname(render_wrapper_path), exist_ok=True)

    with open(render_wrapper_path, "w") as f:
        f.write(render_cmd)

    log_event("Running Blender to generate .blend file...")
    print(f"[DEBUG] Blender will save to: {blend_output_path}")

    try:
        result = subprocess.run(
            ["blender", "--background", "--python", render_wrapper_path],
            capture_output=True,
            text=True
        )

        print(f"[DEBUG] Return code: {result.returncode}")
        print(f"[DEBUG] STDOUT:\n{result.stdout}")
        print(f"[DEBUG] STDERR:\n{result.stderr}")

        if result.returncode != 0:
            print("❌ Blender execution failed.")
            log_event(result.stderr)
            return None

        if not os.path.exists(blend_output_path):
            print("⚠️ .blend file not created.")
            return None

        print(f"✅ Scene saved at:\n{blend_output_path}")
        return blend_output_path

    except FileNotFoundError:
        print("❌ Blender not found. Add it to PATH.")
        log_event("Blender not found")
        return None