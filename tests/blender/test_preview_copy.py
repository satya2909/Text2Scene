"""Render an animated fixture and verify the repaired file through Blender."""
from pathlib import Path
import hashlib
import struct
import sys
import tempfile
import time


def check():
    import bpy
    from scenecheck import consent, preview
    from scenecheck.edit_plan import parse_edit_plan
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        source = root / "Source {literal} shots" / "source.blend"
        source.parent.mkdir()
        scene = bpy.context.scene
        scene.frame_end = 5
        cube = scene.objects["Cube"]
        cube.keyframe_insert(data_path="location", frame=1)
        cube.location.x = 1
        cube.keyframe_insert(data_path="location", frame=5)
        scene.render.filepath = "//renders/shot_####"
        bpy.ops.wm.save_as_mainfile(filepath=str(source))
        expected_frame = Path(scene.render.frame_path(frame=1)).resolve()
        initial = hashlib.sha256(source.read_bytes()).hexdigest()
        active = consent.begin_run("local", [])
        plans = [parse_edit_plan(dict(schema_version=1, actions=[
            dict(type="camera", target="Camera", property="lens", value=value)
        ])) for value in (35, 70)]
        budget = preview.PreviewBudget(max_edge=96, samples=1)
        try:
            run = preview.preview_variations(plans, [], budget)
            while run.status == "running":
                preview.poll()
                time.sleep(.05)
            assert run.status == "complete", run.error
            assert run.run_id == active.run_id
            assert run.frames == [1, 3, 5]
            assert len({item["blend"] for item in run.variations}) == 3
            for item in run.variations:
                assert len(item["images"]) == 3
                for image in item["images"]:
                    assert preview.digest_file(image["path"]) == image["sha256"]
                    with open(image["path"], "rb") as png:
                        png.seek(16)
                        assert max(struct.unpack(">II", png.read(8))) == budget.max_edge
            assert run.variations[0]["images"][0]["sha256"] != run.variations[1]["images"][0]["sha256"]
            assert run.source_sha256 == initial
            assert run.variations[1]["changes"][0]["old_value"] == 50
            assert run.variations[1]["changes"][0]["new_value"] == 35
            assert scene.camera.data.lens == 50
            assert bpy.data.filepath == str(source)
            assert preview.digest_file(source) == initial
            destination = root / "Reviewed {literal} copies" / "approved.blend"
            destination.parent.mkdir()
            digest = run.variations[1]["plan_digest"]
            fake = consent.SaveGrant(run.run_id, digest, str(destination))
            try:
                preview.save_approved_copy(run.run_id, fake)
            except ValueError:
                pass
            else:
                raise AssertionError("Accepted forged approval")
            assert not destination.exists()
            grant = consent.approve_save(run.run_id, digest, str(destination))
            saved = preview.save_approved_copy(run.run_id, grant)
            assert saved["destination"] == grant.destination
            assert saved["verification"]["frames"] == [1, 3, 5]
            assert set(saved["verification"]["before"]) == {1, 3, 5}
            print("SAVE VERIFICATION", saved["verification"])
            bpy.ops.wm.open_mainfile(filepath=str(destination), use_scripts=False)
            assert bpy.context.scene.camera.data.lens == 35
            assert bpy.context.scene.render.resolution_x == 1920
            repaired = bpy.context.scene
            assert Path(repaired.render.frame_path(frame=1)).resolve() == expected_frame
            assert not expected_frame.exists()
            repaired.render.engine = "CYCLES"
            repaired.cycles.device = "CPU"
            repaired.cycles.samples = 1
            repaired.render.resolution_percentage = 5
            repaired.frame_start = repaired.frame_end = 1
            assert bpy.ops.render.render(animation=True) == {"FINISHED"}
            assert expected_frame.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
            assert not list(destination.parent.rglob("*.png"))
            print("Reopened approved file rendered the original frame target inside Source {literal} shots")
            assert preview.digest_file(source) == initial
            print("3 copies, 9 PNGs, frames 1/3/5, matched hashes, approved lens 35; source preserved")
        finally:
            preview.discard()
            consent.end_run()


def check_audit_cancellation():
    import bpy
    from scenecheck import audit_job, consent
    grant = consent.begin_run("local", [])
    job = audit_job.start(bpy.context.scene, ["Cube"], 3, None, grant)
    try:
        child = job.child
        audit_job.cancel(grant.run_id)
        assert job.status == "cancelled" and child.poll() is not None
        assert not job.root.exists()
    finally:
        audit_job.discard()
        consent.end_run()


def check_live_handlers():
    import bpy
    from scenecheck import audit_job, consent, preview
    from scenecheck.edit_plan import parse_edit_plan

    scene = bpy.context.scene
    lens = scene.camera.data.lens
    def change_lens(_):
        scene.camera.data.lens = lens + 1
    bpy.app.handlers.save_pre.append(change_lens)
    grant = consent.begin_run("local", [])
    plan = parse_edit_plan({"schema_version": 1, "actions": [
        {"type": "camera", "target": scene.camera.name_full, "property": "lens", "value": 35}]})
    try:
        for start in (lambda: audit_job.start(scene, ["Cube"], 1, None, grant),
                      lambda: preview.preview_variations([plan], [1], preview.PreviewBudget())):
            try:
                start()
            except ValueError as error:
                assert "save_pre" in str(error)
            else:
                raise AssertionError("Live save handler ran during snapshot")
            assert scene.camera.data.lens == lens
    finally:
        bpy.app.handlers.save_pre.remove(change_lens)
        audit_job.discard()
        preview.discard()
        consent.end_run()

    def move_cube(_):
        scene.objects["Cube"].location.x = 10
    bpy.app.handlers.frame_change_post.append(move_cube)
    grant = consent.begin_run("local", [])
    try:
        job = audit_job.start(scene, ["Cube"], 1, None, grant)
        while job.status == "running":
            audit_job.poll()
            time.sleep(.05)
        assert job.status == "complete", job.error
        framing = next(f for f in job.report.findings if f.id == "subject.camera_framing")
        assert framing.evidence["status"] == "unknown"
        assert framing.evidence["reason"] == "live_frame_change_handlers"
        try:
            preview.preview_variations([plan], [1], preview.PreviewBudget())
        except ValueError as error:
            assert "frame-change" in str(error)
        else:
            raise AssertionError("Preview ignored live frame handler")
    finally:
        bpy.app.handlers.frame_change_post.remove(move_cube)
        audit_job.discard()
        preview.discard()
        consent.end_run()


def check_linked_scene_strip():
    import bpy
    from scenecheck import consent, preview
    from scenecheck.edit_plan import parse_edit_plan
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        linked_source = bpy.data.scenes.new("Linked source scene")
        bpy.data.libraries.write(str(root / "linked.blend"), {linked_source})
        bpy.data.scenes.remove(linked_source)
        with bpy.data.libraries.load(str(root / "linked.blend"), link=True) as (source, target):
            target.scenes = [source.scenes[0]]
        linked = target.scenes[0]
        scene = bpy.context.scene
        editor = scene.sequence_editor_create()
        editor.strips.new_scene("Linked strip", linked, channel=1, frame_start=1)
        grant = consent.begin_run("local", [])
        plan = parse_edit_plan({"schema_version": 1, "actions": [
            {"type": "camera", "target": scene.camera.name_full, "property": "lens", "value": 35}]})
        try:
            run = preview.preview_variations([plan], [1], preview.PreviewBudget(max_edge=32, samples=1))
            while run.status == "running":
                preview.poll()
                time.sleep(.05)
            assert run.status == "complete", run.error
            assert linked.library is not None
        finally:
            preview.discard()
            consent.end_run()
            for strip in list(editor.strips):
                editor.strips.remove(strip)
            bpy.data.scenes.remove(linked)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    check_audit_cancellation()
    check_live_handlers()
    check_linked_scene_strip()
    check()
