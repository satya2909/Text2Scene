import subprocess
import os
from core.logger import log_event

def run(inputs: dict):
    script_path = inputs.get("script_path")
    if not script_path:
        raise ValueError("Missing 'script_path' in inputs")

    blend_output_path = os.path.abspath("outputs/scenes/generated_scene.blend")
    os.makedirs(os.path.dirname(blend_output_path), exist_ok=True)

    render_cmd = f'''
import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
exec(compile(open(r"""{script_path}""").read(), r"""{script_path}""", 'exec'))

bpy.context.scene.render.engine = 'BLENDER_EEVEE'
bpy.context.scene.render.resolution_x = 1024
bpy.context.scene.render.resolution_y = 1024

bpy.ops.wm.save_as_mainfile(filepath=r"""{blend_output_path}""")
'''

    render_wrapper_path = os.path.abspath("scripts/render_wrapper.py")
    os.makedirs(os.path.dirname(render_wrapper_path), exist_ok=True)
    with open(render_wrapper_path, "w") as f:
        f.write(render_cmd)

    log_event("Running Blender to generate .blend file...")
    print(f"[DEBUG] Blender will save to: {blend_output_path}")

    try:
        result = subprocess.run([
            "blender", "--background", "--python", render_wrapper_path
        ], capture_output=True, text=True)

        log_event("Blender Output:\n" + result.stdout)
        if result.stderr:
            log_event("Blender Error:\n" + result.stderr)

        print(f"[DEBUG] Blender return code: {result.returncode}")
        print(f"[DEBUG] STDOUT:\n{result.stdout}")
        print(f"[DEBUG] STDERR:\n{result.stderr}")

        if result.returncode != 0:
            print("❌ Blender execution failed. Check logs and STDERR above.")
            return None
        elif not os.path.exists(blend_output_path):
            print("⚠️ Blender ran but the .blend file was not created.")
            return None
        else:
            print(f"✅ .blend file saved successfully at:\n{blend_output_path}")
            return blend_output_path

    except FileNotFoundError:
        print("❌ Blender executable not found. Make sure it's installed and in PATH.")
        log_event("Blender not found in system PATH.")
        return None
