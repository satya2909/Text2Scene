def test_codegen_valid_script():
    from agents import codegen_agent
    scene_plan = {
        "objects": [
            {"type": "cube", "color": "red", "position": [0, 0, 1], "size": 1}
        ],
        "lighting": "point",
        "camera": {"position": [5, -5, 5]}
    }
    path = codegen_agent.run(scene_plan)
    with open(path, 'r') as f:
        script = f.read()
    assert "bpy.ops.mesh.primitive_cube_add" in script
    assert "bpy.ops.object.camera_add" in script
