"""Verify improving and regressing camera repairs on real Blender files."""
from pathlib import Path
import sys
import tempfile


def check():
    import bpy
    from scenecheck import consent, preview
    scene = bpy.context.scene
    cube = scene.objects["Cube"]
    for location, new_lens, expected in ((2, 20, "improvements"), (0, 100, "regressions")):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            temporary = root / "temporary"
            temporary.mkdir()
            cube.location.x = location
            scene.camera.data.lens = 50
            bpy.context.view_layer.update()
            source = root / "source.blend"
            bpy.ops.wm.save_as_mainfile(filepath=str(source))
            original = preview.digest_file(source)
            (temporary / "v0.blend").write_bytes(source.read_bytes())
            scene.camera.data.lens = new_lens
            bpy.context.view_layer.update()
            bpy.ops.wm.save_as_mainfile(filepath=str(temporary / "v1.blend"), copy=True)
            scene.camera.data.lens = 50
            bpy.context.view_layer.update()
            grant = consent.begin_run("local", [])
            digest = "a" * 64 if expected == "improvements" else "b" * 64
            run = preview.PreviewRun(grant.run_id, temporary, [1], preview.PreviewBudget(),
                                     status="complete", scene_uid=scene.session_uid,
                                     scene_name=scene.name_full, binary=bpy.app.binary_path,
                                     source_path=str(source), source_sha256=original, subjects=["Cube"])
            run.variations = [{"blend": str(temporary / "v0.blend"),
                               "blend_sha256": preview.digest_file(temporary / "v0.blend"), "plan_digest": "0" * 64},
                              {"blend": str(temporary / "v1.blend"),
                               "blend_sha256": preview.digest_file(temporary / "v1.blend"), "plan_digest": digest}]
            preview._run = run
            destination = root / "approved.blend"
            try:
                save_grant = consent.approve_save(grant.run_id, digest, str(destination))
                result = preview.save_approved_copy(grant.run_id, save_grant)
                assert result["verification"][expected] == [1], result
                assert result["verification"]["unknowns"] == [], result
                assert result["verification"]["before"][1] == ("partial" if location else "inside")
                assert preview.digest_file(destination) == run.variations[1]["blend_sha256"]
                assert preview.digest_file(source) == original
                print(expected, result["verification"])
            finally:
                preview._run = None
                consent.end_run()


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    check()
