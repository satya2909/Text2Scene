"""Fixed entry point for a disposable background Blender process."""
from dataclasses import asdict
import importlib.util
import json
from pathlib import Path
import sys
import time

import bpy

# An installed Blender extension can have a repository-specific package name.
package = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("scenecheck", package / "__init__.py",
                                              submodule_search_locations=[str(package)])
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)

from scenecheck.contracts import SCHEMA_VERSION
from scenecheck.edit_actions import apply_edit_plan
from scenecheck.edit_plan import parse_edit_plan
from scenecheck.preview import PreviewBudget, digest_file, plan_digest, require_new_output
from scenecheck.asset_contracts import AssetSpec
from scenecheck.asset_import import AssetLimits
from scenecheck.providers.meshy import AssetFile
from scenecheck.consent import AssetRightsReview


def render(scene, frame, path, budget):
    require_new_output(path)
    scene.frame_set(frame)
    settings = scene.render
    scale = min(1, budget.max_edge / max(settings.resolution_x, settings.resolution_y))
    settings.resolution_x = max(4, round(settings.resolution_x * scale))
    settings.resolution_y = max(4, round(settings.resolution_y * scale))
    settings.resolution_percentage = 100
    settings.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = budget.samples
    scene.cycles.use_denoising = False
    settings.use_multiview = False
    settings.use_sequencer = False
    # External compositor file outputs and sequence strips are outside this camera preview.
    if hasattr(scene, "compositing_node_group"):
        scene.compositing_node_group = None
    if hasattr(settings, "use_compositing"):
        settings.use_compositing = False
    settings.image_settings.file_format = "PNG"
    settings.image_settings.color_mode = "RGBA"
    settings.image_settings.color_depth = "8"
    if bpy.ops.render.render(scene=scene.name, write_still=False) != {"FINISHED"}:
        raise ValueError(f"Render failed at frame {frame}")
    result = bpy.data.images.get("Render Result")
    if result is None:
        raise ValueError(f"Missing render at frame {frame}")
    result.save_render(filepath=str(path), scene=scene)


def work(root, request):
    started = time.monotonic()
    if type(request["schema_version"]) is not int or request["schema_version"] != SCHEMA_VERSION:
        raise ValueError("Unsupported preview schema")
    index = request["index"]
    plan = parse_edit_plan(request["plan"])
    budget = PreviewBudget(**request["budget"])
    bpy.ops.wm.open_mainfile(filepath=str(root / "snapshot.blend"), use_scripts=False, load_ui=False)
    scene = next(s for s in bpy.data.scenes if s.name_full == request["scene"])
    bpy.context.window.scene = scene
    assets = {}
    for asset_id, item in request.get("assets", {}).items():
        if type(item) is not dict or item.keys() != {"asset", "spec", "limits", "rights_review"}:
            raise ValueError("Invalid preview asset manifest")
        record = dict(item["asset"])
        record["path"] = Path(record["path"])
        asset = AssetFile(**record)
        spec = AssetSpec(**item["spec"])
        limits = AssetLimits(root, **item["limits"])
        review = AssetRightsReview(**item["rights_review"]) if item["rights_review"] else None
        assets[asset_id] = (asset, spec, limits, review)
    before_images = set(bpy.data.images)
    changes = apply_edit_plan(scene, plan, assets)
    for image in tuple(bpy.data.images):
        if image not in before_images and image.source == "FILE":
            image.pack()
            if image.packed_file is None:
                raise ValueError(f"Could not pack imported texture {image.name}")
    # Promoted bytes can be placed in any directory. Preserve resolved asset and output locations.
    bpy.ops.file.make_paths_absolute()
    for name, filepath in request["render_paths"].items():
        next(s for s in bpy.data.scenes if s.name_full == name).render.filepath = filepath
    blend = root / f"v{index}.blend"
    require_new_output(blend)
    if bpy.ops.wm.save_as_mainfile(filepath=str(blend), copy=True, relative_remap=False) != {"FINISHED"}:
        raise ValueError("Could not save edited preview")
    original_size = scene.render.resolution_x, scene.render.resolution_y
    for frame in request["frames"]:
        scene.render.resolution_x, scene.render.resolution_y = original_size
        render(scene, frame, root / f"v{index}-{frame}.png", budget)
    receipt = {"frames": request["frames"], "plan_digest": plan_digest(request["plan"]),
               "changes": asdict(changes)["changes"], "elapsed_seconds": time.monotonic() - started,
               "render_mode": "Cycles CPU camera preview, compositor and sequencer disabled"}
    receipt["blend_sha256"] = digest_file(blend)
    if index == 0:
        receipt["snapshot_sha256"] = digest_file(root / "snapshot.blend")
        source = request["source_path"]
        receipt["source_sha256"] = digest_file(source) if source and Path(source).is_file() else None
    (root / f"result-{index}.json").write_text(json.dumps(receipt, allow_nan=False), encoding="utf-8")


def audit(root, request):
    from scenecheck.audit import run_audit
    from scenecheck.contracts import report_to_json
    if type(request["schema_version"]) is not int or request["schema_version"] != SCHEMA_VERSION:
        raise ValueError("Unsupported audit schema")
    bpy.ops.wm.open_mainfile(filepath=str(root / request["snapshot"]), use_scripts=False, load_ui=False)
    scene = next(s for s in bpy.data.scenes if s.name_full == request["scene"])
    bpy.context.window.scene = scene
    scene.frame_set(request["frame"], subframe=request["subframe"])
    scene.camera = scene.objects.get(request["camera"]) if request["camera"] else None
    output = Path(request["output_root"]) if request["output_root"] else None
    scene.render.filepath = request["render_path"]
    report = run_audit(scene, request["subjects"], request["frame_limit"], output,
                       source_file=request["source"],
                       live_frame_handlers=request.get("live_frame_handlers", False),
                       on_phase=lambda phase: (root / "phase").write_text(phase, encoding="ascii"))
    report.inventory["render_settings"]["filepath"] = request["render_path"]
    (root / "report.json").write_text(report_to_json(report), encoding="utf-8")


if __name__ == "__main__":
    path = Path(sys.argv[sys.argv.index("--") + 1])
    request = json.loads(path.read_text(encoding="utf-8"))
    try:
        if request.get("operation") == "audit":
            audit(path.parent, request)
        else:
            work(path.parent, request)
    except Exception as error:
        filename = "error.txt" if request.get("operation") == "audit" else f"error-{request['index']}.txt"
        (path.parent / filename).write_text(str(error)[:2048], encoding="utf-8")
        raise
