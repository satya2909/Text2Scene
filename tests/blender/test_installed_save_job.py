"""Exercise installed extension save operator and lifecycle on synthetic Blender data."""
import importlib
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace


def check():
    import bpy
    import addon_utils

    addon_utils.enable("bl_ext.scenecheck_review.scenecheck")
    addon = importlib.import_module("bl_ext.scenecheck_review.scenecheck")
    panel = addon.panel
    preview = addon.preview
    consent = addon.consent
    save_job = addon.save_job
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        source = root / "source.blend"
        bpy.ops.wm.save_as_mainfile(filepath=str(source))
        grant = consent.begin_run("local", [])

        def setup(name):
            run_root = root / name
            run_root.mkdir()
            original, edited = run_root / "original.blend", run_root / "edited.blend"
            bpy.ops.wm.save_as_mainfile(filepath=str(original), copy=True)
            bpy.ops.wm.save_as_mainfile(filepath=str(edited), copy=True)
            digest = "a" * 64
            run = preview.PreviewRun(grant.run_id, run_root, [1], preview.PreviewBudget(),
                                     status="complete", scene_uid=bpy.context.scene.session_uid,
                                     scene_name=bpy.context.scene.name_full, binary=bpy.app.binary_path,
                                     source_path=str(source), source_sha256=preview.digest_file(source),
                                     subjects=["Cube"])
            run.variations = [{"blend": str(original), "blend_sha256": preview.digest_file(original), "images": []},
                              {"blend": str(edited), "blend_sha256": preview.digest_file(edited),
                               "plan_digest": digest, "changes": [], "images": []}]
            preview._run = run
            destination = root / f"{name}.blend"
            assert bpy.ops.scenecheck.save_copy(run_id=grant.run_id, digest=digest, index=1,
                                                destination=str(destination)) == {"FINISHED"}
            return destination

        def wait_terminal():
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                panel._redraw_save_status()
                job = save_job.current()
                if job and job.status in {"complete", "cancelled", "failed"}:
                    return job
                time.sleep(.05)
            raise AssertionError("save job did not finish")

        completed = setup("completed")
        snapshot = save_job.current().inputs[0]
        assert isinstance(snapshot.frames, tuple)
        try:
            snapshot.variations[0]["blend"] = "changed"
        except TypeError:
            pass
        else:
            raise AssertionError("save snapshot is mutable")
        job = wait_terminal()
        assert job.status == "complete", job.error
        assert completed.is_file()
        assert Path(job.result["destination"]).resolve() == completed.resolve(), job.result["destination"]
        assert "structural_unchanged" in job.result["verification"]
        class Layout:
            labels = []
            def label(self, text="", **_kwargs):
                self.labels.append(text)
            def operator(self, *_args, **_kwargs):
                return SimpleNamespace()
            def row(self, **_kwargs):
                return self
        layout = Layout()
        panel._draw_jobs(layout)
        assert "Saved copy checked:" in layout.labels
        assert any("completed.blend" in text for text in layout.labels)
        assert any(text.startswith("Structural Unchanged:") for text in layout.labels)

        cancelled = setup("cancelled")
        save_job.cancel()
        job = wait_terminal()
        assert job.status == "cancelled"
        assert not cancelled.exists()

        switched = setup("switched")
        switched_job = save_job.current()
        panel._clear_report()  # load_post lifecycle callback
        switched_job.worker.join(5)
        assert save_job.current() is None
        assert not switched.exists()

        grant = consent.begin_run("local", [])
        disabled = setup("disabled")
        disabled_job = save_job.current()
        addon_utils.disable("bl_ext.scenecheck_review.scenecheck")
        disabled_job.worker.join(5)
        assert save_job.current() is None
        assert not disabled.exists()
    print("installed SceneCheck save, cancel, file-switch and disable lifecycle passed")


if __name__ == "__main__":
    check()
