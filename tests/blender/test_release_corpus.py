"""Build disposable, independently labeled Blender scenes and retain audit evidence."""
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from traceback import print_exc


PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de"
    "0000000c49444154789c63606060000000040001f6173855"
    "0000000049454e44ae426082"
)


def _sha(path):
    return sha256(path.read_bytes()).hexdigest()


def _missing_image(scene, root, name, object_name):
    import bpy
    image = bpy.data.images.new(name, width=1, height=1)
    image.source = "FILE"
    image.filepath = str(root / f"{name}.png")
    material = bpy.data.materials.new(f"Material_{name}")
    node = material.node_tree.nodes.new("ShaderNodeTexImage")
    node.image = image
    scene.objects[object_name].data.materials.append(material)


def _build(label, root):
    import bpy
    bpy.ops.wm.read_factory_settings(use_empty=False)
    scene = bpy.context.scene
    camera = scene.camera
    camera.location = (0, 0, 10)
    camera.rotation_euler = (0, 0, 0)
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = 8
    scene.render.resolution_x = scene.render.resolution_y = 128
    subject = scene.objects["Cube"]
    subject.name = f"Subject_{label.seed}"
    scene.frame_start = scene.frame_end = 1
    recipe = label.recipe
    if recipe == "camera_removed":
        scene.camera = None
        subject.location = (1, 0, 0)
    elif recipe == "static_subject_outside":
        subject.location = (20, 0, 0)
        subject.scale = (0.8, 1.2, 1)
    elif recipe == "wrong_palette_and_dim_light":
        material = bpy.data.materials.new("Brief_requested_blue_but_red")
        material.diffuse_color = (1, 0.02, 0.02, 1)
        subject.data.materials.append(material)
        scene.objects["Light"].data.energy = 5
        subject.rotation_euler.z = 0.5
    elif recipe == "late_subject_entry":
        scene.frame_end = 24
        subject.location.x = 20
        subject.keyframe_insert(data_path="location", frame=1)
        subject.location.x = 0
        subject.keyframe_insert(data_path="location", frame=24)
    elif recipe == "moving_subject_exits":
        scene.frame_end = 48
        subject.location.x = 0
        subject.keyframe_insert(data_path="location", frame=1)
        subject.location.x = 20
        subject.keyframe_insert(data_path="location", frame=48)
    elif recipe == "empty_png_at_107":
        scene.frame_end = 107
        scene.render.image_settings.file_format = "PNG"
        frames = root / "frames"
        frames.mkdir()
        scene.render.filepath = str(frames / "shot_")
        for frame in range(1, 107):
            (frames / f"shot_{frame:04d}.png").write_bytes(PNG)
        (frames / "shot_0107.png").touch()
        subject.location.x = 2
        subject.keyframe_insert(data_path="location", frame=1)
        subject.location.x = 0
        subject.keyframe_insert(data_path="location", frame=107)
    elif recipe == "nested_vendor_collection":
        collection = bpy.data.collections.new("VendorSet_A")
        nested = bpy.data.collections.new("ProductGeometry")
        scene.collection.children.link(collection)
        collection.children.link(nested)
        for parent in list(subject.users_collection):
            parent.objects.unlink(subject)
        nested.objects.link(subject)
        subject.name = "VendorMesh_20"
        _missing_image(scene, root, "vendor_albedo_20", subject.name)
    elif recipe == "vendor_rig_off_camera":
        rig = bpy.data.objects.new("VendorRoot_21", None)
        scene.collection.objects.link(rig)
        subject.name = "VendorMesh_21"
        subject.parent = rig
        subject.location.x = 20
    elif recipe == "centered_still_sphere":
        bpy.data.objects.remove(subject, do_unlink=True)
        bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8)
        subject = bpy.context.object
        subject.name = "Sphere_30"
        subject.scale = (0.8, 0.8, 0.8)
    elif recipe == "centered_motion_cone":
        bpy.data.objects.remove(subject, do_unlink=True)
        bpy.ops.mesh.primitive_cone_add(vertices=12)
        subject = bpy.context.object
        subject.name = "Cone_31"
        scene.frame_end = 24
        subject.location.x = -1
        subject.keyframe_insert(data_path="location", frame=1)
        subject.location.x = 1
        subject.keyframe_insert(data_path="location", frame=24)
    elif recipe == "missing_material_image":
        _missing_image(scene, root, "searched_tree_bark_40", subject.name)
    elif recipe == "missing_backdrop_image":
        bpy.ops.mesh.primitive_plane_add(size=6, location=(0, 3, 0))
        backdrop = bpy.context.object
        backdrop.name = "GeneratedBackdropPlaceholder_41"
        _missing_image(scene, root, "generated_backdrop_41", backdrop.name)
    else:
        raise AssertionError(recipe)
    scene.frame_set(1)
    return scene, subject.name_full


def _frames(label):
    if label.recipe == "late_subject_entry":
        return [1, 24]
    if label.recipe == "moving_subject_exits":
        return [1, 48]
    if label.recipe == "empty_png_at_107":
        return [1, 107]
    if label.recipe == "centered_motion_cone":
        return [1, 24]
    return [1]


def _framing(report, frame):
    return next((f.evidence.get("framing") for f in report.findings
                 if f.id == "subject.camera_framing" and frame in f.frames), "unknown")


def _repair(label, source, subject, before_report, source_hash, frames):
    import bpy
    from scenecheck.audit import run_audit
    from scenecheck.edit_actions import apply_edit_plan
    from scenecheck.edit_plan import parse_edit_plan
    from scenecheck.contracts import report_to_json

    bpy.ops.wm.open_mainfile(filepath=str(source), use_scripts=False, load_ui=False)
    scene = bpy.context.scene
    camera_before = (tuple(scene.camera.location), tuple(scene.camera.rotation_euler),
                     scene.camera.data.lens) if scene.camera else None
    light_before = scene.objects["Light"].data.energy
    kind, target, prop, value = label.repair_action
    plan = parse_edit_plan({"schema_version": 1, "actions": [
        {"type": kind, "target": target, "property": prop, "value": value}]})
    changes = apply_edit_plan(scene, plan)
    preview = source.with_name(source.stem + "-preview.blend")
    approved = source.with_name(source.stem + "-approved.blend")
    bpy.ops.wm.save_as_mainfile(filepath=str(preview), copy=True)
    shutil.copyfile(preview, approved)
    preview_hash = _sha(preview)
    bpy.ops.wm.open_mainfile(filepath=str(approved), use_scripts=False, load_ui=False)
    reopened = bpy.context.scene
    after_report = run_audit(reopened, [subject], len(frames), None, source_file=str(approved),
                             sample_frames=frames)
    camera_after = (tuple(reopened.camera.location), tuple(reopened.camera.rotation_euler),
                    reopened.camera.data.lens) if reopened.camera else None
    checks = {"source_hash": _sha(source) == source_hash,
              "approved_hash": _sha(approved) == preview_hash,
              "camera": camera_after == camera_before,
              "light": reopened.objects["Light"].data.energy == light_before}
    preserved = all(checks.values())
    target_frame = 1
    before_state, after_state = _framing(before_report, target_frame), _framing(after_report, target_frame)
    return {"supported": True, "target_before": int(before_state == "inside"),
            "target_after": int(after_state == "inside"), "preservation_ok": preserved,
            "target_states": {"before": before_state, "after": after_state},
            "plan": asdict(plan), "changes": asdict(changes),
            "preview_sha256": preview_hash, "approved_sha256": _sha(approved),
            "after_report": json.loads(report_to_json(after_report)),
            "unaffected": checks,
            "copy_reopened": True}


def check_corpus(output=None):
    import bpy
    from scenecheck.audit import run_audit
    from scenecheck.contracts import report_to_json
    from scenecheck.evaluation import EvaluationCase, evaluate_case, summarize_cases
    from tests.fixtures.release_corpus import CASES

    results, evidence = [], []
    # Blender treats braces in sandbox TEMP paths as render-template variables.
    with TemporaryDirectory(dir=Path.cwd()) as directory:
        root = Path(directory)
        for label in CASES:
            case_root = root / label.case_id
            case_root.mkdir()
            scene, subject = _build(label, case_root)
            source = case_root / "source.blend"
            bpy.ops.wm.save_as_mainfile(filepath=str(source))
            original = _sha(source)
            frames = _frames(label)
            output_root = case_root if label.recipe == "empty_png_at_107" else None
            report = run_audit(scene, [subject], len(frames), output_root,
                               source_file=str(source), sample_frames=frames)
            if label.recipe == "empty_png_at_107":
                artifact_errors = [(finding.id, finding.frames) for finding in report.findings
                                   if finding.id.startswith("artifact.") and finding.severity == "error"]
                assert artifact_errors == [("artifact.empty_frame", [107])], artifact_errors
            after = _sha(source)
            render_settings = {"fps": scene.render.fps / scene.render.fps_base,
                               "resolution": [scene.render.resolution_x, scene.render.resolution_y]}
            repair = _repair(label, source, subject, report, original, frames) if label.repair_action else None
            case = EvaluationCase(label.case_id, label.kind, report, label.expected_findings,
                                  {"source_sha256": original, "after_source_sha256": after},
                                  expected_framing=dict(label.expected_framing), repair=repair,
                                  unsupported=label.unsupported + ("human_creative_review",))
            result = evaluate_case(case)
            assert result.detection == (len(label.expected_findings), len(label.expected_findings)), (label.case_id, result)
            assert result.framing == (len(label.expected_framing), len(label.expected_framing)), (label.case_id, result)
            assert result.preservation == (1, 1), label.case_id
            if repair:
                assert result.repair_improvement == (1, 1), (label.case_id, repair)
            results.append(result)
            evidence.append({"label": asdict(label), "recipe_module": "tests.fixtures.release_corpus",
                             "blender_version": bpy.app.version_string,
                             "render_settings": render_settings,
                             "source_sha256": original, "after_source_sha256": after,
                             "audit_report": json.loads(report_to_json(report)),
                             "repair": repair, "result": asdict(result)})
    summary = summarize_cases(results, qualification="smoke")
    assert summary.detection[1] >= 7 and summary.repair_improvement == (2, 2)
    assert summary.preservation == (12, 12)
    assert set(summary.gates.values()) == {"unverified"}
    if output is not None:
        output.write_text(json.dumps({"corpus_version": 2, "qualification": "synthetic_smoke",
                                      "cases": evidence, "summary": asdict(summary)}, indent=2), encoding="utf-8")
    print("SceneCheck synthetic corpus:", summary)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    try:
        arguments = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
        check_corpus(Path(arguments[0]) if arguments else None)
    except Exception:
        print_exc()
        sys.exit(1)
