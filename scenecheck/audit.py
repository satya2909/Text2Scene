"""Compose scene facts, framing evidence, and render artifact checks."""

from pathlib import Path
from typing import TYPE_CHECKING

from .artifact_audit import audit_png_frames
from .contracts import AuditReport, Finding, new_run_id
from .frame_selection import select_frames
from .inventory import capture_inventory
from .visibility import measure_subject

if TYPE_CHECKING:
    import bpy


def _frame_selection_reasons(frames, start, end, keyframes):
    result = []
    for frame in frames:
        reasons = []
        if frame == start:
            reasons.append("range_start")
        if frame == end:
            reasons.append("range_end")
        if frame in keyframes:
            reasons.append("keyframe")
        result.append({"frame": frame, "reasons": reasons or ["gap_sampling"]})
    return result


def _subject_findings(scene, subjects, frames):
    if not subjects:
        return []
    # A camera marker can provide a camera at a sampled frame even if the live frame has none.
    if scene.camera is None and not any(marker.camera for marker in scene.timeline_markers):
        return []

    findings = []
    for frame in frames:
        evidence = measure_subject(scene, subjects, frame)
        unknown = evidence["status"] == "unknown"
        framing = evidence["framing"]
        message = {
            "inside": "Subject bounds are inside the camera frame and clip planes.",
            "partial": "Subject bounds extend outside the camera frame or clip planes.",
            "outside": "Subject bounds are outside the camera frame or clip planes.",
            "unknown": "Camera framing could not be measured for the selected subject.",
        }[framing]
        findings.append(Finding(
            id="subject.camera_framing", kind="measured", severity="info" if framing in {"unknown", "inside"} else "warning",
            confidence=0.0 if unknown else 1.0, frames=[frame], object_names=subjects, evidence=evidence,
            message=message, suggested_action="" if unknown or framing == "inside" else "Review camera framing at this frame.",
        ))
    return findings


def _artifact_findings(scene, output_directory, start, end):
    if scene.render.image_settings.file_format != "PNG":
        return [Finding(
            id="artifact.unsupported_format", kind="measured", severity="info", confidence=0.0,
            frames=[], object_names=[], evidence={"status": "unknown", "format": scene.render.image_settings.file_format},
            message="Frame integrity checks support PNG sequences.", suggested_action="",
        )]

    filenames = (
        (frame, Path(scene.render.frame_path(frame=frame)).name)
        for frame in range(start, end + 1, scene.frame_step)
    )
    return audit_png_frames(output_directory, filenames)


def run_audit(
    scene: "bpy.types.Scene", subject_names: list[str], frame_limit: int, output_directory: Path | None,
) -> AuditReport:
    """Audit the live scene read-only. Pass an output directory to opt into artifact checks."""
    inventory = capture_inventory(scene)
    subjects = sorted(set(subject_names))
    start, end = inventory["frame_range"]
    keyframes = set(inventory["keyframes"])
    frames = select_frames(start, end, inventory["keyframes"], frame_limit)
    inventory["frame_selection"] = _frame_selection_reasons(frames, start, end, keyframes)
    inventory["subject_names"] = subjects
    inventory["occlusion"] = "unknown"
    findings = []

    if scene.camera is None:
        findings.append(Finding(
            id="scene.missing_camera", kind="measured", severity="error", confidence=1.0,
            frames=[scene.frame_current], object_names=[], evidence={"camera": None, "status": "measured"},
            message="There is no active camera at the current frame.", suggested_action="Assign a render camera.",
        ))
    if inventory["missing_dependencies"]:
        findings.append(Finding(
            id="scene.missing_dependencies", kind="measured", severity="warning", confidence=1.0,
            frames=[], object_names=[], evidence={"paths": inventory["missing_dependencies"], "status": "measured"},
            message="The Blender file references missing external files.", suggested_action="Relink the missing dependencies.",
        ))
    if inventory["unresolved_dependencies"]:
        findings.append(Finding(
            id="scene.unresolved_dependencies", kind="measured", severity="info", confidence=0.0,
            frames=[], object_names=[], evidence={"paths": inventory["unresolved_dependencies"], "status": "unknown"},
            message="Some external references could not be verified.", suggested_action="Check these references in Blender.",
        ))

    findings.extend(_subject_findings(scene, subjects, frames))
    if output_directory is not None:
        findings.extend(_artifact_findings(scene, output_directory, start, end))
    return AuditReport(
        run_id=new_run_id(), source_path=inventory["source_path"], source_revision=inventory["source_revision"],
        sampled_frames=frames, findings=findings, inventory=inventory,
    )
