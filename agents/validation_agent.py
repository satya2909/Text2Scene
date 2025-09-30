def validate_script(inputs: dict) -> bool:
    script_path = inputs.get("script_path")
    scene_plan = inputs.get("scene_plan")
    print("[Validation] scene_plan received:", scene_plan)

    if not script_path:
        print("[Validation Error] Missing 'script_path' in inputs")
        return False
    if not scene_plan:
        print("[Validation Error] Missing 'scene_plan' in inputs")
        return False

    type_to_primitive = {
        "sphere": "primitive_uv_sphere_add",
        "uv_sphere": "primitive_uv_sphere_add",
        "cube": "primitive_cube_add",
        "plane": "primitive_plane_add",
        "cone": "primitive_cone_add",
        "cylinder": "primitive_cylinder_add",
        "torus": "primitive_torus_add"
        # Add more as needed
    }

    try:
        with open(script_path, 'r') as f:
            script = f.read()

        for obj in scene_plan.get("objects", []):
            obj_type = obj.get("type", "").lower()
            primitive = type_to_primitive.get(obj_type)

            if primitive is None:
                print(f"[Validation] Unsupported object type: {obj_type}")
                return False

            if primitive not in script:
                print(f"[Validation] Missing primitive: {primitive}")
                return False

        print("[Validation] Script validated successfully.")
        return True

    except Exception as e:
        print("[Validation Error]:", e)
        return False
