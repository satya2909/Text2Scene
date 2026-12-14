
import bpy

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
output_path = r"C:\Users\mssm2\OneDrive\Desktop\text_to_3d_agent\outputs\renders\render.png"
bpy.context.scene.render.filepath = output_path

# Set format
bpy.context.scene.render.image_settings.file_format = 'PNG'

# Render image
bpy.ops.render.render(write_still=True)

# Save .blend (optional)
bpy.ops.wm.save_as_mainfile(filepath=r"C:\Users\mssm2\OneDrive\Desktop\text_to_3d_agent\outputs\scenes\generated_scene.blend")

print("RENDER_PATH:", output_path)
