"""Run the labeled synthetic corpus in Blender, without network or paid providers."""
from hashlib import sha256
from dataclasses import asdict
from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory
from traceback import print_exc


def check_corpus(output=None):
    import bpy
    from scenecheck.audit import run_audit
    from scenecheck.evaluation import EvaluationCase, evaluate_case, summarize_cases
    from tests.fixtures.release_corpus import CASES

    results = []
    evidence = []
    with TemporaryDirectory() as directory:
        root = Path(directory)
        for label in CASES:
            bpy.ops.wm.read_factory_settings(use_empty=False)
            scene = bpy.context.scene
            cube = scene.objects["Cube"]
            scene.frame_start = scene.frame_end = 1
            if label.kind == "simple":
                scene.camera = None
            elif label.kind == "animated":
                scene.camera.location = (0, 0, 10)
                scene.camera.rotation_euler = (0, 0, 0)
                cube.location.x = 100
                cube.keyframe_insert(data_path="location", frame=1)
            elif label.kind in {"third_party_style", "missing_asset"}:
                cube.name = f"ExternalRig_{label.seed}"
                image = bpy.data.images.new(f"MissingTexture_{label.seed}", width=1, height=1)
                image.source = "FILE"
                image.filepath = str(root / f"absent-{label.seed}.png")
                material = bpy.data.materials.new(f"ExternalMat_{label.seed}")
                material.use_nodes = True
                node = material.node_tree.nodes.new("ShaderNodeTexImage")
                node.image = image
                cube.data.materials.append(material)
            source = root / f"{label.case_id}.blend"
            bpy.ops.wm.save_as_mainfile(filepath=str(source))
            before = sha256(source.read_bytes()).hexdigest()
            report = run_audit(scene, [cube.name], 2, None, source_file=str(source))
            after = sha256(source.read_bytes()).hexdigest()
            repair = None
            if label.kind == "animated":
                cube.location.x = 0
                cube.keyframe_insert(data_path="location", frame=1)
                bpy.context.view_layer.update()
                repaired = run_audit(scene, [cube.name], 2, None, source_file=str(source))
                before_framing = next(f.evidence["framing"] for f in report.findings
                                      if f.id == "subject.camera_framing")
                after_framing = next(f.evidence["framing"] for f in repaired.findings
                                     if f.id == "subject.camera_framing")
                repair = {"supported": True, "target_before": int(before_framing == "inside"),
                          "target_after": int(after_framing == "inside"),
                          "preservation_ok": sha256(source.read_bytes()).hexdigest() == before}
            # Dependency findings carry paths rather than a frame.
            expected = tuple((item, frame) for item, frame in label.expected_findings)
            case = EvaluationCase(label.case_id, label.kind, report, expected,
                                  {"source_sha256": before, "after_source_sha256": after},
                                  expected_framing=dict(label.expected_framing), repair=repair,
                                  unsupported=("human_creative_review",))
            result = evaluate_case(case)
            if label.kind in {"third_party_style", "missing_asset"}:
                assert any(f.id == "scene.missing_dependencies" for f in report.findings), label.case_id
            elif label.kind != "good":
                assert result.detection == (1, 1), (label.case_id, result)
            assert result.preservation == (1, 1)
            results.append(result)
            evidence.append({"label": asdict(label), "blender_version": bpy.app.version_string,
                             "render_settings": {"fps": scene.render.fps / scene.render.fps_base,
                                                 "resolution": [scene.render.resolution_x, scene.render.resolution_y]},
                             "source_sha256": before, "after_source_sha256": after,
                             "audit_run_id": report.run_id, "result": asdict(result)})
    summary = summarize_cases(results)
    assert summary.preservation == (12, 12)
    assert summary.framing == (3, 3)
    assert summary.repair_improvement == (3, 3)
    assert summary.creative_review == (0, 0)
    assert summary.gates["creative_relevance"] == "unverified"
    if output is not None:
        output.write_text(json.dumps({"corpus_version": 1, "cases": evidence,
                                      "summary": asdict(summary)}, indent=2), encoding="utf-8")
    print("SceneCheck synthetic corpus:", summary)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    try:
        arguments = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
        check_corpus(Path(arguments[0]) if arguments else None)
    except Exception:
        print_exc()
        sys.exit(1)
