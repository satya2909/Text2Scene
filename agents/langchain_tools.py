from langchain_core.tools import tool
from pydantic import BaseModel
from typing import Dict, Any

from core.script_generator import generate_script
from agents.validation_agent import validate_script
from agents.render_agent import run as render_script
from agents.interpreter_agent import generate_scene_plan
from agents.scene_expansion_agent import expand_scene


# ------------------------- Input Schemas -------------------------

class PromptInput(BaseModel):
    prompt: str

class ScenePlanInput(BaseModel):
    scene_plan: Dict[str, Any]

class ScriptValidationInput(BaseModel):
    script_path: str
    scene_plan: Dict[str, Any]

class ScriptPathInput(BaseModel):
    script_path: str


# ---------------------------- Tools -------------------------------------

@tool
def interpret_scene(prompt: str) -> Dict[str, Any]:
    """Uses LLM to interpret a scene from a prompt."""
    print("🧠 Interpreting scene...")

    scene_plan = generate_scene_plan(prompt)

    # ✅ SAFETY fallback
    if not scene_plan or "objects" not in scene_plan:
        print("⚠️ Invalid scene plan, using fallback")
        scene_plan = {
            "objects": [{
                "type": "cube",
                "position": [0, 0, 0],
                "scale": [1, 1, 1],
                "color": "red"
            }],
            "lighting": "POINT",
            "camera": {"position": [5, -5, 5]}
        }

    print("✅ Scene Plan:", scene_plan)
    return scene_plan


@tool
def expand_scene_plan(scene_plan: Dict[str, Any]) -> Dict[str, Any]:
    """Expands abstract group descriptions into individual objects."""
    print("🔄 Expanding scene...")

    expanded = expand_scene.invoke({
        "scene_plan": scene_plan
    })

    print("✅ Expanded Scene:", expanded)
    return expanded


@tool
def generate_blender_script(scene_plan: Dict[str, Any]) -> Dict[str, Any]:
    """Generates Blender script from scene plan."""

    result = generate_script(scene_plan)

    # 🔥 Flatten structure (CRITICAL FIX)
    return {
        "script_path": result["script_path"],
        "scene_plan": scene_plan
    }

@tool
def run_render(script_path: str) -> str:
    """Runs Blender and renders an image."""
    output = render_script(script_path)
    return (f"✅ Rendered image at: {output}")

@tool
def validate_blender_script(script_path: str, scene_plan: Dict[str, Any]) -> Dict[str, Any]:
    """Validates the generated Blender script against the scene plan."""

    print("🔍 Validating script...")

    is_valid = validate_script({
        "script_path": script_path,
        "scene_plan": scene_plan
    })

    return {
        "valid": is_valid,
        "script_path": script_path,
        "scene_plan": scene_plan
    }
