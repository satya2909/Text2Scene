import copy
import random
import math
from langchain_core.tools import tool

@tool
def expand_scene(scene_plan: dict) -> dict:
    """Expands grouped scene objects into individual objects with safe defaults."""

    # ✅ SAFETY: handle empty input
    if not scene_plan or "objects" not in scene_plan:
        print("⚠️ Empty scene_plan received, using fallback")
        return {
            "objects": [{
                "type": "cube",
                "position": [0, 0, 0],
                "scale": [1, 1, 1],
                "color": "gray"
            }],
            "lighting": "POINT",
            "camera": {"position": [5, -5, 5]}
        }

    expanded_objects = []

    for obj in scene_plan.get("objects", []):
        count = max(1, obj.get("count", 1))  # ✅ avoid 0
        layout = obj.get("layout", "random")
        base_position = obj.get("position", [0, 0, 0])

        for i in range(count):
            new_obj = copy.deepcopy(obj)

            # ✅ Ensure defaults (VERY IMPORTANT)
            new_obj["type"] = new_obj.get("type", "cube")
            new_obj["scale"] = new_obj.get("scale", [1, 1, 1])
            new_obj["color"] = new_obj.get("color", "gray")

            # 🔥 Position logic
            if layout == "grid":
                x_offset = (i % 5) * 2
                y_offset = (i // 5) * 2

                new_obj["position"] = [
                    base_position[0] + x_offset,
                    base_position[1] + y_offset,
                    base_position[2]
                ]

            elif layout == "circle":
                angle = (i / count) * 2 * math.pi
                radius = 4

                new_obj["position"] = [
                    base_position[0] + radius * math.cos(angle),
                    base_position[1] + radius * math.sin(angle),
                    base_position[2]
                ]

            else:  # safer random
                new_obj["position"] = [
                    base_position[0] + random.uniform(-2, 2),
                    base_position[1] + random.uniform(-2, 2),
                    max(0, base_position[2])  # ✅ prevent underground objects
                ]

            # Remove grouping fields
            new_obj.pop("count", None)
            new_obj.pop("layout", None)

            expanded_objects.append(new_obj)

    # ✅ RETURN NEW OBJECT (avoid mutation bugs)
    return {
        "objects": expanded_objects,
        "lighting": scene_plan.get("lighting", "POINT"),
        "camera": scene_plan.get("camera", {"position": [5, -5, 5]})
    }