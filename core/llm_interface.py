import os
import google.generativeai as genai
import json

# Configure Gemini API Key
api_key = os.getenv("GEMINI_API_KEY")
genai.configure(api_key=api_key)

# Choose model
model = genai.GenerativeModel("models/gemini-2.5-flash-lite-preview-06-17")


def generate_scene_plan(prompt: str) -> dict:
    system_prompt = (
        "You are a 3D scene planner. Based on the user's input, generate a detailed JSON structure describing the full 3D scene.\n\n"
        "Instructions:\n"
        "1. Extract all objects, including multiple instances (e.g., 10 trees → 10 objects).\n"
        "2. Assign position, scale, rotation for each.\n"
        "3. If the object type is not native to Blender, use \"type\": \"import\" and provide \"path\" (e.g., \"assets/soldier.obj\").\n"
        "4. Support layout patterns: \"grid\", \"circle\", \"random\", or \"inline\".\n"
        "5. Include \"count\" for grouped elements before expansion (optional).\n\n"
        "Your JSON should look like this:\n"
        "{\n"
        "  \"objects\": [\n"
        "    {\n"
        "      \"type\": \"cube\" | \"sphere\" | \"torus\" | \"plane\" | \"import\",\n"
        "      \"count\": 1,  // optional, for repeated objects\n"
        "      \"layout\": \"grid\" | \"circle\" | \"random\",\n"
        "      \"position\": [x, y, z],\n"
        "      \"scale\": [x, y, z],\n"
        "      \"rotation\": [x, y, z],\n"
        "      \"path\": \"assets/example.obj\",  // if type is import\n"
        "      \"material\": {\n"
        "        \"name\": \"MaterialName\",\n"
        "        \"diffuse_color\": [r, g, b, a]\n"
        "      },\n"
        "      \"modifiers\": [\n"
        "        { \"type\": \"SUBSURF\", \"levels\": 2 }\n"
        "      ]\n"
        "    }\n"
        "  ],\n"
        "  \"lighting\": \"SUN\" | \"SPOT\" | \"POINT\" | \"AREA\",\n"
        "  \"camera\": { \"position\": [x, y, z] }\n"
        "}\n\n"
        "Do NOT include comments in your output. Return only valid JSON.\n\n"
        f"Prompt: {prompt}\n"
        "JSON:"
    )

    try:
        response = model.generate_content(system_prompt)
        text = response.text.strip()

        json_start = text.find("{")
        json_end = text.rfind("}") + 1

        if json_start != -1 and json_end != -1:
            raw_json = text[json_start:json_end]
            scene_plan = json.loads(raw_json)
            return scene_plan
        else:
            print("❌ No JSON found in response.")
            return {}

    except Exception as e:
        print(f"❌ Gemini API error: {e}")
        return {}
