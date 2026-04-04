from agents.langchain_tools import (
    interpret_scene,
    expand_scene_plan,
    generate_blender_script,
    validate_blender_script,
    run_render
)

def main():
    prompt = input("🧠 Describe your 3D scene: ").strip()

    if not prompt:
        print("❌ Prompt is empty.")
        return

    print("\n🔄 Running agent pipeline...\n")

    try:
                # 🧠 Step 1: Interpret
        scene_plan = interpret_scene.invoke({"prompt": prompt})

        expanded_plan = expand_scene_plan.invoke({
            "scene_plan": scene_plan
        })

        script_data = generate_blender_script.invoke({
            "scene_plan": expanded_plan
        })

        validation = validate_blender_script.invoke({
            "script_path": script_data["script_path"],  # ✅ FIX
            "scene_plan": expanded_plan
        })

        run_render.invoke({
            "script_path": script_data["script_path"]
        })
    except Exception as e:
        print("❌ Pipeline crashed:", e)


if __name__ == "__main__":
    main()