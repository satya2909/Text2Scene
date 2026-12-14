
import bpy
from pathlib import Path

# Reset scene
bpy.ops.wm.read_factory_settings(use_empty=True)

# Execute generated script
exec(compile(open(r"""scripts\generated_script.py""").read(), r"""scripts\generated_script.py""", 'exec'))

# Set render engine
bpy.context.scene.render.engine = 'CYCLES'

# Set resolution
bpy.context.scene.render.resolution_x = 1024
bpy.context.scene.render.resolution_y = 1024

# Output path
output_path = Path("outputs/renders/render.png").resolve()
output_path.parent.mkdir(parents=True, exist_ok=True)
bpy.context.scene.render.filepath = str(output_path)

# Set format
bpy.context.scene.render.image_settings.file_format = 'PNG'

# Render image
bpy.ops.render.render(write_still=True)

# Save .blend (optional)
scene_path = Path("outputs/scenes/generated_scene.blend").resolve()
scene_path.parent.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=str(scene_path))

print("RENDER_PATH:", output_path)
