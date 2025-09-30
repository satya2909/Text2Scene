import os

def generate_script(scene_plan: dict) -> str:
    script_lines = []
    script_lines.append("import bpy")
    script_path = "scripts/generated_script.py"
    # Start fresh scene
    script_lines.append("bpy.ops.wm.read_homefile(use_empty=True)")

    # Primitive map to bpy functions
    primitive_map = {
        "sphere": "bpy.ops.mesh.primitive_uv_sphere_add",
        "cube": "bpy.ops.mesh.primitive_cube_add",
        "cone": "bpy.ops.mesh.primitive_cone_add",
        "cylinder": "bpy.ops.mesh.primitive_cylinder_add",
        "ico_sphere": "bpy.ops.mesh.primitive_ico_sphere_add",
        "plane": "bpy.ops.mesh.primitive_plane_add",
        "torus": "bpy.ops.mesh.primitive_torus_add"
    }

    for obj in scene_plan.get("objects", []):
        obj_type = obj.get("type")
        position = obj.get("position", [0, 0, 0])
        scale = obj.get("scale", [1, 1, 1])
        rotation = obj.get("rotation", [0, 0, 0])
        radius = obj.get("radius", 1)
        path = obj.get("path", "")
        mat = obj.get("material", {})
        modifiers = obj.get("modifiers", [])

        # Add object based on type
        if obj_type in primitive_map:
            primitive_fn = primitive_map[obj_type]
            if "sphere" in obj_type:
                script_lines.append(f"{primitive_fn}(location={position}, radius={radius})")
            else:
                script_lines.append(f"{primitive_fn}(location={position})")
            script_lines.append("obj = bpy.context.active_object")
            script_lines.append("obj.scale = {}".format(scale))
            script_lines.append("obj.rotation_euler = {}".format(rotation))

        elif obj_type == "import":
            script_lines.append(f"bpy.ops.import_scene.obj(filepath=r\"{path}\")")
            script_lines.append("obj = bpy.context.selected_objects[0]")
            script_lines.append("bpy.context.view_layer.objects.active = obj")
            script_lines.append(f"obj.location = {position}")
            script_lines.append(f"obj.scale = {scale}")
            script_lines.append(f"obj.rotation_euler = {rotation}")

        else:
            script_lines.append(f"# Unsupported type: '{obj_type}' — skipped")
            continue

        # Material assignment
        if mat:
            color = mat.get("diffuse_color", [0.8, 0.8, 0.8, 1])
            name = mat.get("name", "Material")
            script_lines.append(f"material = bpy.data.materials.new(name='{name}')")
            script_lines.append(f"material.diffuse_color = {color}")
            script_lines.append("obj.data.materials.append(material)")

        # Modifiers
        for mod in modifiers:
            mtype = mod.get("type")
            mname = mod.get("name", "AutoMod")
            script_lines.append(f"modifier = obj.modifiers.new(name='{mname}', type='{mtype}')")
            for k, v in mod.items():
                if k not in ("type", "name"):
                    script_lines.append(f"modifier.{k} = {repr(v)}")

    # Add camera and track-to origin
    camera = scene_plan.get("camera", {"position": [5, -5, 5]})
    script_lines.append(f"bpy.ops.object.camera_add(location={camera['position']})")
    script_lines.append("cam = bpy.context.object")
    script_lines.append("bpy.context.scene.camera = cam")
    script_lines.append("bpy.ops.object.empty_add(type='PLAIN_AXES', location=(0, 0, 0))")
    script_lines.append("target = bpy.context.object")
    script_lines.append("track_to = cam.constraints.new(type='TRACK_TO')")
    script_lines.append("track_to.target = target")
    script_lines.append("track_to.track_axis = 'TRACK_NEGATIVE_Z'")
    script_lines.append("track_to.up_axis = 'UP_Y'")

    # Save the final scene as a .blend file
    blend_path = os.path.abspath("outputs/scenes/generated_scene.blend")
    script_lines.append(f"bpy.ops.wm.save_as_mainfile(filepath=r\"{blend_path}\")")

    # Save script
    os.makedirs("scripts", exist_ok=True)
    script_path = os.path.join("scripts", "generated_script.py")
    with open(script_path, "w") as f:
        f.write("\n".join(script_lines))

    return {
        "script_path": script_path,
        "scene_plan": scene_plan
    }
