import os

def generate_script(scene_plan: dict) -> dict:
    script_lines = []
    script_lines.append("import bpy")

    # Clear scene
    script_lines.append("bpy.ops.wm.read_homefile(use_empty=True)")

    primitive_map = {
        "sphere": "bpy.ops.mesh.primitive_uv_sphere_add",
        "cube": "bpy.ops.mesh.primitive_cube_add",
        "cone": "bpy.ops.mesh.primitive_cone_add",
        "cylinder": "bpy.ops.mesh.primitive_cylinder_add",
        "ico_sphere": "bpy.ops.mesh.primitive_ico_sphere_add",
        "plane": "bpy.ops.mesh.primitive_plane_add",
        "torus": "bpy.ops.mesh.primitive_torus_add"
    }

    objects = scene_plan.get("objects", [])

    # ✅ SAFETY fallback
    if not objects:
        objects = [{
            "type": "cube",
            "position": [0, 0, 0],
            "scale": [1, 1, 1]
        }]

    for obj in objects:
        obj_type = obj.get("type", "cube")
        position = obj.get("position", [0, 0, 0])
        scale = obj.get("scale", [1, 1, 1])
        rotation = obj.get("rotation", [0, 0, 0])
        radius = obj.get("radius", 1)
        path = obj.get("path", "")
        mat = obj.get("material", {})
        modifiers = obj.get("modifiers", [])

        # ✅ Primitive handling with fallback
        if obj_type in primitive_map:
            primitive_fn = primitive_map[obj_type]

            if "sphere" in obj_type:
                script_lines.append(f"{primitive_fn}(location={position}, radius={radius})")
            else:
                script_lines.append(f"{primitive_fn}(location={position})")

        elif obj_type == "import" and os.path.exists(path):
            script_lines.append(f"bpy.ops.import_scene.obj(filepath=r\"{path}\")")
        else:
            # 🔥 fallback instead of skip
            script_lines.append(f"# Unknown type '{obj_type}', using cube fallback")
            script_lines.append(f"bpy.ops.mesh.primitive_cube_add(location={position})")

        script_lines.append("obj = bpy.context.active_object")
        script_lines.append(f"obj.scale = {scale}")
        script_lines.append(f"obj.rotation_euler = {rotation}")

        # Material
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

    # ✅ Add ground plane (IMPORTANT)
    script_lines.append("bpy.ops.mesh.primitive_plane_add(size=20, location=(0, 0, -0.1))")

    # ✅ Add light
    script_lines.append("bpy.ops.object.light_add(type='SUN', location=(5, 5, 5))")

    # ✅ Camera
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

    # Save scene
    blend_path = os.path.abspath("outputs/scenes/generated_scene.blend")
    script_lines.append(f"bpy.ops.wm.save_as_mainfile(filepath=r\"{blend_path}\")")

    # Write script
    os.makedirs("scripts", exist_ok=True)
    script_path = os.path.join("scripts", "generated_script.py")

    with open(script_path, "w") as f:
        f.write("\n".join(script_lines))

    return {
        "script_path": script_path,
        "scene_plan": scene_plan
    }