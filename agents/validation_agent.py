def validate_script(inputs: dict) -> bool:
    script_path = inputs.get("script_path")
    scene_plan = inputs.get("scene_plan")

    print("[Validation] scene_plan received:", scene_plan)

    if not script_path:
        print("[Validation Error] Missing script_path")
        return False

    if not scene_plan or "objects" not in scene_plan:
        print("[Validation Error] Invalid scene_plan")
        return False

    if len(scene_plan.get("objects", [])) == 0:
        print("[Validation Error] No objects in scene_plan")
        return False

    type_to_primitive = {
        "sphere": "primitive_uv_sphere_add",
        "uv_sphere": "primitive_uv_sphere_add",
        "cube": "primitive_cube_add",
        "plane": "primitive_plane_add",
        "cone": "primitive_cone_add",
        "cylinder": "primitive_cylinder_add",
        "torus": "primitive_torus_add"
    }

    try:
        with open(script_path, 'r') as f:
            script = f.read()

        if not script.strip():
            print("[Validation Error] Script is empty")
            return False

        found_any_object = False

        for obj in scene_plan.get("objects", []):
            obj_type = obj.get("type", "cube").lower()

            primitive = type_to_primitive.get(obj_type)

            # ✅ fallback handling
            if primitive is None:
                print(f"[Validation] Unknown type '{obj_type}', assuming cube fallback")
                primitive = "primitive_cube_add"

            if primitive in script:
                found_any_object = True

        # ✅ Ensure at least one valid object exists
        if not found_any_object:
            print("[Validation Error] No valid primitives found in script")
            return False

        print("[Validation] Script validated successfully.")
        return True

    except Exception as e:
        print("[Validation Error]:", e)
        return False