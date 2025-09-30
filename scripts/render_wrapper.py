
import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
exec(compile(open(r"""scripts\generated_script.py""").read(), r"""scripts\generated_script.py""", 'exec'))

# Optional: set render engine and resolution (useful if rendering later)
bpy.context.scene.render.engine = 'BLENDER_EEVEE'
bpy.context.scene.render.resolution_x = 1024
bpy.context.scene.render.resolution_y = 1024

# Save as .blend file instead of rendering an image
bpy.ops.wm.save_as_mainfile(filepath=r"""C:\Users\mssm2\OneDrive\Desktop\text_to_3d_agent\outputs\scenes\generated_scene.blend""")
