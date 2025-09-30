from core.llm_interface import generate_scene_plan

def run(prompt: str) -> dict:
    try:
        response = generate_scene_plan(prompt)
        return response if isinstance(response, dict) else {}
    except Exception as e:
        print("[Interpreter Error]: Failed to parse scene plan.")
        return {}
