"""Bounded audit of the exact preview bytes selected for promotion."""
import json
from pathlib import Path
import subprocess
import sys
import time

_RANK = {"outside": 0, "partial": 1, "inside": 2}


def compare_frame_checks(before, after):
    result = {"improvements": [], "regressions": [], "unchanged": [], "unknowns": []}
    for frame in sorted(set(before) | set(after)):
        old, new = before.get(frame), after.get(frame)
        if old not in _RANK or new not in _RANK:
            result["unknowns"].append(frame)
        elif _RANK[new] > _RANK[old]:
            result["improvements"].append(frame)
        elif _RANK[new] < _RANK[old]:
            result["regressions"].append(frame)
        else:
            result["unchanged"].append(frame)
    return result


def _framing(report):
    return {frame: finding.evidence.get("framing", "unknown")
            for finding in report.findings if finding.id == "subject.camera_framing"
            for frame in finding.frames}


def compare_structural_findings(before, after):
    """Preserve unchanged warnings in the reviewed copy's summary."""
    return {"structural_resolved": sorted(before - after),
            "structural_new": sorted(after - before),
            "structural_unchanged": sorted(before & after)}


def verify(run, item, progress=None, cancelled=None):
    from .contracts import report_from_json
    from .preview import digest_file
    reports = []
    for index, variation in enumerate((run.variations[0], item)):
        if cancelled and cancelled():
            raise ValueError("Saved-copy verification cancelled")
        if progress:
            progress(f"Checking {'original' if index == 0 else 'variation'} ({index + 1}/2)")
        blend = Path(variation["blend"])
        if digest_file(blend) != variation["blend_sha256"]:
            raise ValueError("Reviewed preview copy has changed")
        request = run.root / f"verify-{index}.json"
        output = run.root / f"verify-{index}-report.json"
        request.write_text(json.dumps({"blend": str(blend), "scene": run.scene_name,
                                       "frames": run.frames, "subjects": run.subjects,
                                       "output": str(output)}), encoding="utf-8")
        child = subprocess.Popen([run.binary, "-b", "--factory-startup", "--disable-autoexec",
                                  "-t", "2", "--python-exit-code", "1", "--python", str(Path(__file__).resolve()),
                                  "--", str(request)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 100
        try:
            while child.poll() is None:
                if cancelled and cancelled():
                    raise ValueError("Saved-copy verification cancelled")
                if time.monotonic() >= deadline:
                    raise ValueError("Saved-copy verification timed out")
                time.sleep(0.1)
        finally:
            if child.poll() is None:
                child.kill()
            child.wait()
        if child.returncode or not output.is_file() or output.stat().st_size > 12 * 1024 * 1024:
            raise ValueError("Saved-copy verification failed")
        reports.append(report_from_json(output.read_text(encoding="utf-8")))
    before, after = map(_framing, reports)
    if cancelled and cancelled():
        raise ValueError("Saved-copy verification cancelled")
    outcome = compare_frame_checks(before, after)
    structural = [set(f.id for f in report.findings if f.id.startswith("scene.") and f.severity in {"error", "warning"})
                  for report in reports]
    if not run.subjects:
        outcome["unknowns"] = run.frames
    return {"status": "measured" if run.subjects else "unknown", "frames": run.frames,
            "before": before, "after": after, **outcome,
            **compare_structural_findings(*structural),
            "scope": "selected subject framing and structural findings; visual quality and render artifacts unknown"}


def _worker(request):
    import bpy
    from scenecheck.audit import run_audit
    from scenecheck.contracts import report_to_json
    bpy.ops.wm.open_mainfile(filepath=request["blend"], use_scripts=False, load_ui=False)
    scene = next(s for s in bpy.data.scenes if s.name_full == request["scene"])
    bpy.context.window.scene = scene
    report = run_audit(scene, request["subjects"], len(request["frames"]), None,
                       source_file=request["blend"], sample_frames=request["frames"])
    Path(request["output"]).write_text(report_to_json(report), encoding="utf-8")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    _worker(json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8")))
