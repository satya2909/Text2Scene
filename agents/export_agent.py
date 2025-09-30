import bpy
import os

def export_scene(format="OBJ"):
    base_path = os.path.abspath("outputs/exports")
    os.makedirs(base_path, exist_ok=True)

    if format == "OBJ":
        bpy.ops.export_scene.obj(filepath=os.path.join(base_path, "scene.obj"))
    elif format == "GLB":
        bpy.ops.export_scene.gltf(filepath=os.path.join(base_path, "scene.glb"))
    elif format == "BLEND":
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(base_path, "scene.blend"))
 