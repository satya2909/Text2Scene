import bpy
bpy.ops.wm.read_homefile(use_empty=True)
bpy.ops.import_scene.obj(filepath=r"assets/tree.obj")
obj = bpy.context.selected_objects[0]
bpy.context.view_layer.objects.active = obj
obj.location = [0, 0, 0]
obj.scale = [1, 1, 1]
obj.rotation_euler = [0, 0, 0]
material = bpy.data.materials.new(name='TreeMaterial')
material.diffuse_color = [0.2, 0.6, 0.2, 1.0]
obj.data.materials.append(material)
bpy.ops.import_scene.obj(filepath=r"assets/tree.obj")
obj = bpy.context.selected_objects[0]
bpy.context.view_layer.objects.active = obj
obj.location = [2, 0, 0]
obj.scale = [1, 1, 1]
obj.rotation_euler = [0, 0, 0]
material = bpy.data.materials.new(name='TreeMaterial')
material.diffuse_color = [0.2, 0.6, 0.2, 1.0]
obj.data.materials.append(material)
bpy.ops.import_scene.obj(filepath=r"assets/tree.obj")
obj = bpy.context.selected_objects[0]
bpy.context.view_layer.objects.active = obj
obj.location = [4, 0, 0]
obj.scale = [1, 1, 1]
obj.rotation_euler = [0, 0, 0]
material = bpy.data.materials.new(name='TreeMaterial')
material.diffuse_color = [0.2, 0.6, 0.2, 1.0]
obj.data.materials.append(material)
bpy.ops.import_scene.obj(filepath=r"assets/tree.obj")
obj = bpy.context.selected_objects[0]
bpy.context.view_layer.objects.active = obj
obj.location = [6, 0, 0]
obj.scale = [1, 1, 1]
obj.rotation_euler = [0, 0, 0]
material = bpy.data.materials.new(name='TreeMaterial')
material.diffuse_color = [0.2, 0.6, 0.2, 1.0]
obj.data.materials.append(material)
bpy.ops.import_scene.obj(filepath=r"assets/tree.obj")
obj = bpy.context.selected_objects[0]
bpy.context.view_layer.objects.active = obj
obj.location = [8, 0, 0]
obj.scale = [1, 1, 1]
obj.rotation_euler = [0, 0, 0]
material = bpy.data.materials.new(name='TreeMaterial')
material.diffuse_color = [0.2, 0.6, 0.2, 1.0]
obj.data.materials.append(material)
bpy.ops.import_scene.obj(filepath=r"assets/tree.obj")
obj = bpy.context.selected_objects[0]
bpy.context.view_layer.objects.active = obj
obj.location = [0, 2, 0]
obj.scale = [1, 1, 1]
obj.rotation_euler = [0, 0, 0]
material = bpy.data.materials.new(name='TreeMaterial')
material.diffuse_color = [0.2, 0.6, 0.2, 1.0]
obj.data.materials.append(material)
bpy.ops.import_scene.obj(filepath=r"assets/tree.obj")
obj = bpy.context.selected_objects[0]
bpy.context.view_layer.objects.active = obj
obj.location = [2, 2, 0]
obj.scale = [1, 1, 1]
obj.rotation_euler = [0, 0, 0]
material = bpy.data.materials.new(name='TreeMaterial')
material.diffuse_color = [0.2, 0.6, 0.2, 1.0]
obj.data.materials.append(material)
bpy.ops.import_scene.obj(filepath=r"assets/tree.obj")
obj = bpy.context.selected_objects[0]
bpy.context.view_layer.objects.active = obj
obj.location = [4, 2, 0]
obj.scale = [1, 1, 1]
obj.rotation_euler = [0, 0, 0]
material = bpy.data.materials.new(name='TreeMaterial')
material.diffuse_color = [0.2, 0.6, 0.2, 1.0]
obj.data.materials.append(material)
bpy.ops.import_scene.obj(filepath=r"assets/tree.obj")
obj = bpy.context.selected_objects[0]
bpy.context.view_layer.objects.active = obj
obj.location = [6, 2, 0]
obj.scale = [1, 1, 1]
obj.rotation_euler = [0, 0, 0]
material = bpy.data.materials.new(name='TreeMaterial')
material.diffuse_color = [0.2, 0.6, 0.2, 1.0]
obj.data.materials.append(material)
bpy.ops.import_scene.obj(filepath=r"assets/tree.obj")
obj = bpy.context.selected_objects[0]
bpy.context.view_layer.objects.active = obj
obj.location = [8, 2, 0]
obj.scale = [1, 1, 1]
obj.rotation_euler = [0, 0, 0]
material = bpy.data.materials.new(name='TreeMaterial')
material.diffuse_color = [0.2, 0.6, 0.2, 1.0]
obj.data.materials.append(material)
bpy.ops.import_scene.obj(filepath=r"assets/house.obj")
obj = bpy.context.selected_objects[0]
bpy.context.view_layer.objects.active = obj
obj.location = [2.211633379361592, -0.38277652280662267, 0]
obj.scale = [2, 2, 2]
obj.rotation_euler = [0, 0, 0]
material = bpy.data.materials.new(name='HouseMaterial')
material.diffuse_color = [1.0, 0.0, 0.0, 1.0]
obj.data.materials.append(material)
bpy.ops.object.camera_add(location=[0, 10, 10])
cam = bpy.context.object
bpy.context.scene.camera = cam
bpy.ops.object.empty_add(type='PLAIN_AXES', location=(0, 0, 0))
target = bpy.context.object
track_to = cam.constraints.new(type='TRACK_TO')
track_to.target = target
track_to.track_axis = 'TRACK_NEGATIVE_Z'
track_to.up_axis = 'UP_Y'
bpy.ops.wm.save_as_mainfile(filepath=r"C:\Users\mssm2\OneDrive\Desktop\text_to_3d_agent\outputs\scenes\generated_scene.blend")