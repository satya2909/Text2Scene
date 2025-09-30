import copy
import random
import math
from langchain_core.tools import tool

@tool
def expand_scene(scene_plan: dict) -> dict:
    """Expands grouped scene objects (e.g. count > 1) into individual objects with calculated positions."""
    expanded_objects = []

    for obj in scene_plan.get("objects", []):
        count = obj.get("count", 1)
        layout = obj.get("layout", "random")
        base_position = obj.get("position", [0, 0, 0])

        for i in range(count):
            new_obj = copy.deepcopy(obj)

            # Position generation logic
            if layout == "grid":
                x_offset = (i % 5) * 2  # 5 items per row
                y_offset = (i // 5) * 2
                new_obj["position"] = [
                    base_position[0] + x_offset,
                    base_position[1] + y_offset,
                    base_position[2]
                ]

            elif layout == "circle":
                angle = (i / count) * 2 * math.pi
                radius = 5
                new_obj["position"] = [
                    base_position[0] + radius * math.cos(angle),
                    base_position[1] + radius * math.sin(angle),
                    base_position[2]
                ]

            else:  # default: random
                new_obj["position"] = [
                    base_position[0] + random.uniform(-3, 3),
                    base_position[1] + random.uniform(-3, 3),
                    base_position[2]
                ]

            # Remove count and layout from individual copies
            new_obj.pop("count", None)
            new_obj.pop("layout", None)

            expanded_objects.append(new_obj)

    scene_plan["objects"] = expanded_objects
    return scene_plan
