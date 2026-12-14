import bpy
from pathlib import Path
bpy.ops.wm.read_homefile(use_empty=True)
bpy.ops.mesh.primitive_cylinder_add(location=[0.11778419997221379, -0.7000874129151526, 10])
obj = bpy.context.active_object
obj.scale = [10, 1, 1]
obj.rotation_euler = [0, 0, 0]
bpy.ops.mesh.primitive_cone_add(location=[1.7763391456812307, 4.474869353506769, 5])
obj = bpy.context.active_object
obj.scale = [2, 1, 1]
obj.rotation_euler = [0, 0, 90]
bpy.ops.mesh.primitive_plane_add(size=20, location=(0, 0, -0.1))
bpy.ops.object.light_add(type='SUN', location=(5, 5, 5))
bpy.ops.object.camera_add(location=[5, -5, 5])
cam = bpy.context.object
bpy.context.scene.camera = cam
bpy.ops.object.empty_add(type='PLAIN_AXES', location=(0, 0, 0))
target = bpy.context.object
track_to = cam.constraints.new(type='TRACK_TO')
track_to.target = target
track_to.track_axis = 'TRACK_NEGATIVE_Z'
track_to.up_axis = 'UP_Y'
scene_path = Path("outputs/scenes/generated_scene.blend").resolve()
scene_path.parent.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=str(scene_path))
