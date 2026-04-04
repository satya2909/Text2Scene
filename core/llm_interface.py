import requests
import json


OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL_NAME = "phi"


def generate_scene_plan(prompt: str) -> dict:
    system_prompt = (
        "You are a 3D scene planner. Based on the user's input, generate a detailed JSON structure describing the full 3D scene.\n\n"
        "Instructions:\n"
        "1. Extract all objects, including multiple instances.\n"
        "2. Assign position, scale, rotation for each.\n"
        "3. If the object type is not native to Blender, use \"type\": \"import\" and provide \"path\".\n"
        "4. Support layout patterns: grid, circle, random, inline.\n"
        "5. Return ONLY valid JSON. No explanation.\n\n"
        f"Prompt: {prompt}\n"
        "JSON:"
    )

    try:
        response = requests.post(
            OLLAMA_URL,
            json={
                "model": MODEL_NAME,
                "prompt": system_prompt,
                "stream": False
            }
        )

        result = response.json()
        text = result.get("response", "").strip()

        # Extract JSON safely
        json_start = text.find("{")
        json_end = text.rfind("}") + 1

        if json_start != -1 and json_end != -1:
            raw_json = text[json_start:json_end]
            return json.loads(raw_json)
        else:
            print("❌ No JSON found in response:")
            print(text)
            return {}

    except Exception as e:
        print(f"❌ Ollama error: {e}")
        return {}