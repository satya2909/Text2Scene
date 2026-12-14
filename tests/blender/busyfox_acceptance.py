"""Optional read-only local acceptance: pass .blend and renders directory after --."""
from hashlib import file_digest
from pathlib import Path
import json
import sys


def digest(path):
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def main(blend, renders, output=None):
    import bpy
    from scenecheck.audit import run_audit

    before = digest(blend)
    bpy.ops.wm.open_mainfile(filepath=str(blend), use_scripts=False, load_ui=False)
    scene = bpy.context.scene
    meshes = [obj.name_full for obj in scene.objects if obj.type == "MESH"]
    likely = [name for name in meshes if any(token in name.lower() for token in ("fox", "head", "body"))]
    subjects = likely[:8]
    report = run_audit(scene, subjects, 3, renders, source_file=str(blend),
                       sample_frames=[1, 107, 240])
    if digest(blend) != before:
        raise AssertionError("Source changed during acceptance")
    evidence = {"source_sha256": before, "scene_frames": [scene.frame_start, scene.frame_end],
                      "fps": scene.render.fps / scene.render.fps_base,
                      "scene_seconds": (scene.frame_end - scene.frame_start + 1) / (scene.render.fps / scene.render.fps_base),
                      "mesh_count": len(meshes), "subject_candidates": subjects,
                      "sampled_frames": report.sampled_frames,
                      "finding_counts": {key: sum(f.id == key for f in report.findings) for key in
                                         ("artifact.empty_frame", "artifact.missing_frame", "artifact.mp4_present")},
                      "findings": [{"id": f.id, "frames": f.frames, "evidence": f.evidence}
                                   for f in report.findings if f.id in {"artifact.empty_frame", "artifact.sequence_check",
                                                                        "artifact.mp4_present", "subject.camera_framing"}]}
    if output is not None:
        output.write_text(json.dumps(evidence, indent=2, default=str), encoding="utf-8")
    print(json.dumps(evidence, default=str))


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    arguments = sys.argv[sys.argv.index("--") + 1:]
    main(Path(arguments[0]), Path(arguments[1]), Path(arguments[2]) if len(arguments) > 2 else None)
