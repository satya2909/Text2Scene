from core.llm_interface import generate_scene_plan


def run(prompt: str) -> dict:
    try:
        print("🧠 Calling LLM...")

        response = generate_scene_plan(prompt)

        print("📦 Raw Scene Plan:", response)

        # ✅ Validate response
        if isinstance(response, dict) and "objects" in response:
            return response

        print("⚠️ Invalid LLM response, using fallback")

    except Exception as e:
        print("❌ Interpreter Error:", e)

    # 🔥 FALLBACK (CRITICAL)
    return {
        "objects": [
            {
                "type": "cube",
                "position": [0, 0, 0],
                "scale": [1, 1, 1],
                "color": "red"
            }
        ],
        "lighting": "POINT",
        "camera": {"position": [5, -5, 5]}
    }