from agents.langchain_tools import (
    interpret_scene,
    expand_scene_plan,
    generate_blender_script,
    validate_blender_script,
    run_render
)


def run_planning_agent(prompt: str):
    print("\n🔄 Running agent pipeline...\n")

    # 🧠 Step 1: Interpret
    scene_plan = interpret_scene.invoke({"prompt": prompt})

    # 🔄 Step 2: Expand
    expanded_plan = expand_scene_plan.invoke({
        "scene_plan": scene_plan
    })

    # 📝 Step 3: Generate Script
    script_data = generate_blender_script.invoke({
        "scene_plan": expanded_plan
    })

    # 🔍 Step 4: Validate
    validation = validate_blender_script.invoke({
        "script_path": script_data["script_path"],
        "scene_plan": expanded_plan
    })

    if not validation.get("valid"):
        raise ValueError("❌ Validation failed for the Blender script.")

    # 🎬 Step 5: Render
    render_result = run_render.invoke({
        "script_path": script_data["script_path"]
    })

    return render_result