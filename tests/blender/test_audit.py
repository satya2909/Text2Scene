"""Run from factory startup in background Blender with auto-execution disabled."""

from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from traceback import print_exc


PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de"
    "0000000c49444154789c63606060000000040001f6173855"
    "0000000049454e44ae426082"
)


def check_non_camera_assignment():
    import bpy

    from scenecheck.audit import run_audit

    scene = bpy.context.scene
    scene.camera = scene.objects["Cube"]
    report = run_audit(scene, [], 1, None)
    assert report.inventory["camera"]["name"] == "Cube"
    assert report.inventory["camera"]["object_type"] == "MESH"
    error = next(item for item in report.findings if item.id == "scene.invalid_camera")
    assert error.severity == "error" and error.object_names == ["Cube"]
    assert report.inventory["artifact_check"]["status"] == "skipped"
    assert scene.camera == scene.objects["Cube"]


def check_render_only_array():
    import bpy

    from scenecheck.audit import run_audit

    bpy.ops.wm.read_factory_settings(use_empty=False)
    scene = bpy.context.scene
    scene.camera.location = (0, 0, 10)
    scene.camera.rotation_euler = (0, 0, 0)
    cube = scene.objects["Cube"]
    copies = cube.modifiers.new("Render copies", "ARRAY")
    copies.relative_offset_displace = (10, 0, 0)
    copies.show_viewport = False
    report = run_audit(scene, ["Cube"], 1, None)
    finding = next(item for item in report.findings if item.id == "subject.camera_framing")
    assert finding.evidence["status"] == "unknown" and finding.confidence == 0
    assert finding.evidence["reason"] == "render_geometry_unverified"
    assert finding.evidence["bounds"] is None
    assert not copies.show_viewport and copies.show_render


def check_curve_path_parent_render_hook():
    import bpy

    from scenecheck.audit import run_audit

    bpy.ops.wm.read_factory_settings(use_empty=False)
    scene = bpy.context.scene
    scene.camera.location = (0, 0, 10)
    scene.camera.rotation_euler = (0, 0, 0)
    bpy.ops.curve.primitive_bezier_curve_add()
    path = bpy.context.object
    path.data.use_path = True
    cube = scene.objects["Cube"]
    cube.parent = path
    target = bpy.data.objects.new("Render path displacement", None)
    scene.collection.objects.link(target)
    hook = path.modifiers.new("Render path hook", "HOOK")
    hook.object = target
    hook.vertex_indices_set(list(range(6)))
    hook.show_viewport = False
    target.location.x = 40
    report = run_audit(scene, [cube.name], 1, None)
    finding = next(item for item in report.findings if item.id == "subject.camera_framing")
    assert finding.evidence["framing"] == "unknown" and finding.confidence == 0
    assert finding.evidence["reason"] == "render_geometry_unverified"


def check_render_dependent_constraint():
    import bpy

    from scenecheck.audit import run_audit

    bpy.ops.wm.read_factory_settings(use_empty=False)
    scene = bpy.context.scene
    subject = scene.objects["Cube"]
    target = subject.copy()
    scene.collection.objects.link(target)
    deform = target.modifiers.new("Render displacement", "DISPLACE")
    deform.show_viewport = False
    deform.strength = 100
    constraint = subject.constraints.new("SHRINKWRAP")
    constraint.target = target
    report = run_audit(scene, [subject.name], 1, None)
    finding = next(item for item in report.findings if item.id == "subject.camera_framing")
    assert finding.evidence["status"] == "unknown" and finding.confidence == 0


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
        scene.render.filepath = "//shot_##_right"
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
        for finding in report.findings if finding.id.startswith("artifact.") and finding.frames
    }
    assert artifacts == {
        1: ("artifact.missing_frame", "shot_01_right.png"),
        3: ("artifact.empty_frame", "shot_03_right.png"),
        5: ("artifact.missing_frame", "shot_05_right.png"),
    }
    assert (scene.frame_current, scene.frame_subframe, cube.location.x) == (2, 0.25, 7)


def check_split_png_and_mp4_directories():
    import bpy

    from scenecheck.audit import run_audit

    scene = bpy.context.scene
    scene.frame_start, scene.frame_end, scene.frame_step = 1, 3, 2
    scene.render.image_settings.file_format = "PNG"
    with TemporaryDirectory() as directory:
        root = Path(directory) / "renders"
        frames = root / "frames"
        frames.mkdir(parents=True)
        (frames / "dive_0001.png").write_bytes(PNG)
        empty_frame = frames / "dive_0003.png"
        empty_frame.touch()
        video = root / "dive.mp4"
        video.touch()
        scene.render.filepath = "//renders/frames/dive_"
        bpy.ops.wm.save_as_mainfile(filepath=str(Path(directory) / "fixture.blend"))

        report = run_audit(scene, [], 1, root)
        findings = {finding.id: finding.evidence for finding in report.findings}
        assert "artifact.missing_frame" not in findings, findings
        assert findings["artifact.empty_frame"]["path"] == str(empty_frame)
        assert findings["artifact.mp4_present"]["paths"] == [str(video)]
        info = findings["artifact.sequence_check"]
        assert info["directories"] == [str(frames)]
        assert info["pattern"] == "//renders/frames/dive_"
        assert info["frame_range"] == [1, 3]
        assert info["frame_step"] == 2
        assert info["expected_file_count"] == 2
        assert info["passed_structure_count"] == 1
        assert info["validation_level"] == "png_structure_and_crc"

        skipped = run_audit(scene, [], 1, None)
        assert skipped.inventory["artifact_check"]["status"] == "skipped"
        assert not any(finding.id.startswith("artifact.") for finding in skipped.findings)


def check_multiview_individual_filenames():
    import bpy

    from scenecheck.audit import run_audit

    bpy.ops.wm.read_factory_settings(use_empty=False)
    scene = bpy.context.scene
    scene.frame_start = scene.frame_end = 1
    scene.render.use_multiview = True
    scene.render.views_format = "STEREO_3D"
    scene.render.image_settings.views_format = "INDIVIDUAL"
    scene.render.image_settings.file_format = "PNG"
    with TemporaryDirectory() as directory:
        root = Path(directory)
        scene.render.filepath = "//shot_##"
        (root / "shot_01_L.png").write_bytes(PNG)

        missing = run_audit(scene, [], 1, root)
        failures = [finding for finding in missing.findings if finding.frames]
        assert [(item.id, Path(item.evidence["path"]).name) for item in failures] == [
            ("artifact.missing_frame", "shot_01_R.png"),
        ]

        (root / "shot_01_R.png").write_bytes(PNG)
        complete = run_audit(scene, [], 1, root)
        summary, = complete.findings
        assert summary.id == "artifact.sequence_check"
        assert summary.evidence["expected_file_count"] == 2
        assert summary.evidence["passed_structure_count"] == 2


def check_stereo_ignores_inactive_custom_views():
    import bpy

    from scenecheck.audit import run_audit

    bpy.ops.wm.read_factory_settings(use_empty=False)
    scene = bpy.context.scene
    scene.frame_start = scene.frame_end = 1
    render = scene.render
    render.use_multiview = True
    render.views_format = "MULTIVIEW"
    render.image_settings.file_format = "PNG"
    render.image_settings.views_format = "INDIVIDUAL"
    custom = render.views.new("extra")
    custom.file_suffix = "_extra"
    custom.use = True
    render.filepath = "//shot_##"

    with TemporaryDirectory() as directory:
        root = Path(directory)
        for suffix in ("L", "R"):
            (root / f"shot_01_{suffix}.png").write_bytes(PNG)

        multiview = run_audit(scene, [], 1, root)
        missing, = [item for item in multiview.findings if item.id == "artifact.missing_frame"]
        assert Path(missing.evidence["path"]).name == "shot_01_extra.png"

        render.views_format = "STEREO_3D"
        assert custom.use
        stereo = run_audit(scene, [], 1, root)
        assert [item.id for item in stereo.findings] == ["artifact.sequence_check"], stereo.findings
        assert stereo.findings[0].evidence["expected_file_count"] == 2
        assert stereo.findings[0].evidence["passed_structure_count"] == 2


def check_unresolved_png_pattern_keeps_video_observation():
    import bpy

    from scenecheck.audit import run_audit

    bpy.ops.wm.read_factory_settings(use_empty=False)
    scene = bpy.context.scene
    scene.frame_start = scene.frame_end = 1
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = "//{invalid_variable}/shot_##"
    with TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "shot.mp4").touch()
        report = run_audit(scene, [], 1, root)

    assert report.inventory["artifact_check"]["status"] == "unknown"
    assert {finding.id for finding in report.findings} == {
        "artifact.unresolved_sequence", "artifact.mp4_present",
    }


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    failed = False
    for check in (
        check_non_camera_assignment,
        check_render_only_array,
        check_curve_path_parent_render_hook,
        check_render_dependent_constraint,
        check_missing_camera_and_source_provenance,
        check_camera_framing_and_declared_artifacts,
        check_split_png_and_mp4_directories,
        check_multiview_individual_filenames,
        check_stereo_ignores_inactive_custom_views,
        check_unresolved_png_pattern_keeps_video_observation,
    ):
        try:
            check()
        except Exception:
            print_exc()
            failed = True
    if failed:
        sys.exit(1)
    print("SceneCheck audit checks passed (10)")
