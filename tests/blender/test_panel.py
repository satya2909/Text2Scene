"""Exercise SceneCheck registration and audit operators in background Blender."""

import json
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory


def check_panel():
    import bpy
    import scenecheck

    scenecheck.register()
    try:
        assert hasattr(bpy.types, "SCENECHECK_PT_audit"), "SceneCheck panel was not registered"
        bridge = scenecheck.get_bridge()
        assert bridge is not None
        assert bpy.ops.scenecheck.copy_connection.poll()
        from types import SimpleNamespace
        clipboard = SimpleNamespace(clipboard="")
        context = SimpleNamespace(window_manager=clipboard)
        assert scenecheck.panel.SCENECHECK_OT_copy_connection.execute(
            SimpleNamespace(report=lambda *args: None), context) == {"FINISHED"}
        setup = json.loads(clipboard.clipboard)
        assert setup["command"] == "scenecheck-mcp"
        assert setup["env"] == {"SCENECHECK_PORT": str(bridge.port), "SCENECHECK_TOKEN": bridge.token}
        assert not bpy.ops.scenecheck.export_report.poll()
        assert not bpy.ops.scenecheck.authorize_asset_search.poll()

        class LayoutStub:
            labels = []
            operators = []

            def label(self, text="", **kwargs):
                self.labels.append(text)

            def operator(self, name, **kwargs):
                self.operators.append(name)
                return SimpleNamespace()

            def prop(self, obj, name, **kwargs):
                pass

            def box(self):
                return self

        bridge.begin_run("hosted", [])
        layout = LayoutStub()
        scenecheck.panel.SCENECHECK_PT_audit.draw(SimpleNamespace(layout=layout), bpy.context)
        assert "Powered by Poly Haven" in layout.labels
        assert "scenecheck.authorize_asset_search" in layout.operators
        from scenecheck.asset_contracts import AssetSpec
        from scenecheck.providers.meshy import spec_digest
        spec = AssetSpec("chair", "painted", (1, 1, 1))
        staged = bridge._dispatch("stage_generation", {"spec": {
            "subject": spec.subject, "style": spec.style,
            "target_dimensions": list(spec.target_dimensions), "intended_use": None}})
        assert staged["result"]["spec_digest"] == spec_digest(spec)
        assert bpy.ops.scenecheck.approve_generation.poll()
        approval_layout = LayoutStub()
        scenecheck.panel.SCENECHECK_OT_approve_generation.draw(
            SimpleNamespace(layout=approval_layout, run_budget=60, max_cost=30), bpy.context)
        assert any("estimate 30 credits" in label for label in approval_layout.labels)
        assert "painted chair" in approval_layout.labels
        assert spec_digest(spec)[:32] in approval_layout.labels
        assert bpy.ops.scenecheck.approve_generation(max_cost=30, run_budget=60,
                                                     expected_digest=spec_digest(spec)) == {"FINISHED"}
        from scenecheck import consent
        released = consent.release_generation(bridge.current_grant(bpy.context.scene.session_uid).run_id,
                                               spec_digest(spec), 30, "credits")
        assert released.spec_digest == spec_digest(spec)
        assert consent.generation_budget()["reserved"] == 30
        bridge.revoke()

        scene = bpy.context.scene
        scene.frame_start, scene.frame_end = 1, 3
        scene.render.filepath = "//shot_"
        scene.render.image_settings.file_format = "PNG"
        scene.frame_set(2, subframe=0.25)
        cube = scene.objects["Cube"]
        cube.location.x = 7
        camera = scene.camera
        active = bpy.context.view_layer.objects.active
        assert active == cube
        dirty = bpy.data.is_dirty

        with TemporaryDirectory() as directory:
            root = Path(directory)
            assert bpy.ops.scenecheck.audit(frame_limit=2, use_selected_subjects=False) == {"FINISHED"}
            assert bpy.ops.scenecheck.authorize_asset_search.poll()
            assert bpy.ops.scenecheck.authorize_asset_search(subject="mossy rock") == {"FINISHED"}
            assert bridge._asset_search_subject == "mossy rock"
            assert scenecheck.panel.API_CREDIT == "Powered by Poly Haven"
            assert not bpy.data.filepath
            assert bpy.data.is_dirty == dirty
            assert (scene.frame_current, scene.frame_subframe, scene.camera, cube.location.x) == (2, 0.25, camera, 7)
            assert bpy.context.view_layer.objects.active == active
            assert not list(root.iterdir())

            report = export_report(bpy, root / "unsaved.json")
            assert report["schema_version"] == 1
            assert report["source_path"] is None
            assert report["sampled_frames"] == [1, 3]
            assert report["inventory"]["occlusion"] == "unknown"

            source = root / "fixture.blend"
            bpy.ops.wm.save_as_mainfile(filepath=str(source))
            original = source.read_bytes()
            modified_at = source.stat().st_mtime_ns
            dirty = bpy.data.is_dirty
            empty = root / "shot_0002.png"
            empty.touch()
            assert bpy.ops.scenecheck.audit(frame_limit=1, use_selected_subjects=True, output_directory=str(root)) == {
                "FINISHED",
            }
            assert (scene.frame_current, scene.frame_subframe, scene.camera, cube.location.x) == (2, 0.25, camera, 7)
            assert bpy.context.view_layer.objects.active == active
            assert bpy.data.is_dirty == dirty
            assert set(root.iterdir()) == {source, empty, root / "unsaved.json"}

            report = export_report(bpy, root / "saved.json")
            assert bridge.token not in json.dumps(report)
            assert bridge.token.encode() not in source.read_bytes()
            assert report["schema_version"] == 1
            assert report["source_path"] == str(source)
            assert report["inventory"]["source_file_revision"] == f"blend-sha256:{sha256(original).hexdigest()}"
            assert report["inventory"]["subject_names"] == ["Cube"]
            assert report["sampled_frames"] == [1]
            findings = {item["id"]: item for item in report["findings"]}
            assert findings["subject.camera_framing"]["evidence"]["status"] == "measured"
            assert findings["artifact.empty_frame"]["frames"] == [2]
            assert Path(findings["artifact.empty_frame"]["evidence"]["path"]) == empty
            assert source.read_bytes() == original and source.stat().st_mtime_ns == modified_at

            # An explicit export path cannot overwrite the source file.
            try:
                bpy.ops.scenecheck.export_report(filepath=str(source))
            except RuntimeError:
                pass
            assert source.read_bytes() == original and source.stat().st_mtime_ns == modified_at
            assert not (root / "fixture.json").exists()

            scene.camera = cube
            assert bpy.ops.scenecheck.audit(frame_limit=1, use_selected_subjects=False) == {"FINISHED"}
            invalid = export_report(bpy, root / "invalid-camera.json")
            assert invalid["inventory"]["camera"]["name"] == cube.name
            assert any(f["id"] == "scene.invalid_camera" for f in invalid["findings"])
            assert scene.camera == cube
            # Loading another file must invalidate the prior report.
            bpy.ops.wm.open_mainfile(filepath=str(source), use_scripts=False)
            assert not bpy.ops.scenecheck.export_report.poll()
    finally:
        scenecheck.unregister()

    assert not hasattr(bpy.types, "SCENECHECK_PT_audit")
    assert "audit" not in dir(bpy.ops.scenecheck)
    assert "export_report" not in dir(bpy.ops.scenecheck)


def export_report(bpy, path):
    assert bpy.ops.scenecheck.export_report(filepath=str(path)) == {"FINISHED"}
    return json.loads(path.read_text(encoding="utf-8"))


def check_local_audit_after_bind_failure():
    from unittest.mock import patch
    import bpy
    import scenecheck

    with patch("socket.socket.bind", side_effect=OSError("Loopback unavailable")):
        scenecheck.register()
    try:
        assert scenecheck.get_bridge() is None
        assert "Loopback unavailable" in scenecheck.get_bridge_error()
        assert bpy.ops.scenecheck.audit(frame_limit=1) == {"FINISHED"}
        assert bpy.ops.scenecheck.export_report.poll()
    finally:
        scenecheck.unregister()


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    check_panel()
    check_local_audit_after_bind_failure()
    print("SceneCheck panel and operators passed (saved and unsaved scenes)")
