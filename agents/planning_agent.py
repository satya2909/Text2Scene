from agents.langchain_tools import (
    interpret_scene,
    expand_scene_plan,
    generate_blender_script,
    validate_blender_script,
    run_render
)

def run_planning_agent(prompt: str):
    scene_plan = interpret_scene.invoke({"input_data": {"prompt": prompt}})

    expanded_plan = expand_scene_plan.invoke({"input_data": {"scene_plan": scene_plan}})

    blender_script_info = generate_blender_script.invoke({"input_data": {"scene_plan": expanded_plan}})

    is_valid = validate_blender_script.invoke({
        "input_data": {
            "script_path": blender_script_info["script_path"],
            "scene_plan": expanded_plan
        }
    })

    if not is_valid:
        raise ValueError("❌ Validation failed for the Blender script.")

    render_result = run_render.invoke({"input_data": {"script_path": blender_script_info["script_path"]}})

    return render_result

