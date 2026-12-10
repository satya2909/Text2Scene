"""Run from factory startup in background Blender with auto-execution disabled."""

from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory


def check_missing_camera_and_source_provenance():
    import bpy

    from scenecheck.audit import run_audit
    from scenecheck.contracts import report_from_json, report_to_json

    scene = bpy.context.scene
    scene.camera = None
    scene.frame_start, scene.frame_end = 1, 240
    cube = scene.objects["Cube"]
    cube.keyframe_insert(data_path="location", frame=107)
    scene.frame_set(35, subframe=0.25)

    unsaved = run_audit(scene, ["Cube"], 3, None)
    assert unsaved.source_path is None
    assert unsaved.source_revision == "unknown"
    assert unsaved.inventory["source_file_revision"] is None
    assert not bpy.data.filepath

    with TemporaryDirectory() as directory:
        source = Path(directory) / "fixture.blend"
        bpy.ops.wm.save_as_mainfile(filepath=str(source))
        original = source.read_bytes()
        modified_at = source.stat().st_mtime_ns
        dirty = bpy.data.is_dirty
        report = run_audit(scene, ["Cube"], 3, None)

        assert report.source_path == str(source)
        assert report.source_revision == "unknown"
        assert report.inventory["source_file_revision"] == f"blend-sha256:{sha256(original).hexdigest()}"
        assert report.sampled_frames == [1, 107, 240]
        assert report.inventory["frame_selection"] == [
            {"frame": 1, "reasons": ["range_start"]},
            {"frame": 107, "reasons": ["keyframe"]},
            {"frame": 240, "reasons": ["range_end"]},
        ]
        missing = next(finding for finding in report.findings if finding.id == "scene.missing_camera")
        assert missing.kind == "measured"
        assert missing.frames == [35]
        assert report_to_json(report_from_json(report_to_json(report))) == report_to_json(report)
        assert (scene.frame_current, scene.frame_subframe, scene.camera) == (35, 0.25, None)
        assert bpy.data.is_dirty == dirty
        assert source.read_bytes() == original
        assert source.stat().st_mtime_ns == modified_at
        assert list(Path(directory).iterdir()) == [source]


def check_camera_framing_and_declared_artifacts():
    import bpy

    from scenecheck.audit import run_audit

    bpy.ops.wm.read_factory_settings(use_empty=False)
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end, scene.frame_step = 1, 5, 2
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = "//renders/shot_##_right"
    camera = scene.camera
    camera.location = (0, 0, 10)
    camera.rotation_euler = (0, 0, 0)
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = 8
    scene.render.resolution_x = scene.render.resolution_y = 100
    cube = scene.objects["Cube"]
    for frame, x in [(1, 0), (5, 20)]:
        cube.location.x = x
        cube.keyframe_insert(data_path="location", frame=frame)
    scene.frame_set(2, subframe=0.25)
    cube.location.x = 7

    with TemporaryDirectory() as directory:
        directory = Path(directory)
        (directory / "shot_03_right.png").touch()
        report = run_audit(scene, ["Cube"], 2, directory)

    assert report.sampled_frames == [1, 5]
    measurements = {
        finding.frames[0]: finding.evidence
        for finding in report.findings if finding.id == "subject.camera_framing"
    }
    assert {frame: evidence["framing"] for frame, evidence in measurements.items()} == {
        1: "inside", 5: "outside",
    }
    assert all(evidence["occlusion"] == "unknown" for evidence in measurements.values())
    artifacts = {
        finding.frames[0]: (finding.id, Path(finding.evidence["path"]).name)
        for finding in report.findings if finding.id.startswith("artifact.")
    }
    assert artifacts == {
        1: ("artifact.missing_frame", "shot_01_right.png"),
        3: ("artifact.empty_frame", "shot_03_right.png"),
        5: ("artifact.missing_frame", "shot_05_right.png"),
    }
    assert (scene.frame_current, scene.frame_subframe, cube.location.x) == (2, 0.25, 7)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    check_missing_camera_and_source_provenance()
    check_camera_framing_and_declared_artifacts()
    print("SceneCheck audit checks passed (2)")
