from langchain_core.tools import tool
from pydantic import BaseModel
from typing import Dict, Any

from core.script_generator import generate_script
from agents.validation_agent import validate_script
from agents.render_agent import run as render_script
from agents.interpreter_agent import generate_scene_plan
from agents.scene_expansion_agent import expand_scene

# ------------------------- Input/Output Schemas -------------------------

class PromptInput(BaseModel):
    prompt: str

class ScenePlanInput(BaseModel):
    scene_plan: Dict[str, Any]

class ScriptValidationInput(BaseModel):
    script_path: str
    scene_plan: Dict[str, Any]

class ScriptPathInput(BaseModel):
    script_path: str

class BlenderScriptOutput(BaseModel):
    script_path: str
    scene_plan: Dict[str, Any]

# ---------------------------- Tools -------------------------------------

@tool
def interpret_scene(input_data: PromptInput) -> Dict[str, Any]:
    """Uses LLM to interpret a scene from a prompt."""
    return generate_scene_plan(input_data.prompt)

@tool
def expand_scene_plan(input_data: ScenePlanInput) -> Dict[str, Any]:
    """Expands abstract group descriptions into individual positioned objects."""
    return expand_scene(input_data.scene_plan)

@tool
def generate_blender_script(input_data: ScenePlanInput) -> BlenderScriptOutput:
    """Generates a Blender Python script from a scene plan."""
    return generate_script(input_data.scene_plan)

@tool
def validate_blender_script(input_data: ScriptValidationInput) -> bool:
    """Validates the generated Blender script against the plan."""
    return validate_script({
        "script_path": input_data.script_path,
        "scene_plan": input_data.scene_plan
    })

@tool
def run_render(input_data: ScriptPathInput) -> str:
    """Runs Blender and renders the image."""
    render_script(input_data.script_path)
    return "Render complete!"
