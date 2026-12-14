"""Compose scene facts, framing evidence, and render artifact checks."""

from pathlib import Path
from typing import TYPE_CHECKING

from .artifact_audit import audit_png_frames, observe_mp4_files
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


def _subject_findings(scene, subjects, frames, live_frame_handlers=False):
    if not subjects:
        return []
    # A camera marker can provide a camera at a sampled frame even if the live frame has none.
    if scene.camera is None and not any(marker.camera for marker in scene.timeline_markers):
        return []

    findings = []
    for frame in frames:
        evidence = measure_subject(scene, subjects, frame, live_frame_handlers=live_frame_handlers)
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


def _unknown_sequence(finding_id, message, evidence):
    return [Finding(
        id=finding_id, kind="measured", severity="info", confidence=0.0,
        frames=[], object_names=[], evidence={**evidence, "status": "unknown"},
        message=message, suggested_action="",
    )]


def _inspect_artifacts(scene, output_directory, start, end, source_file=None):
    if output_directory is None:
        return {"status": "skipped", "reason": "no_output_root"}, []

    root = output_directory.absolute()
    videos = observe_mp4_files(root)
    render = scene.render
    settings = render.image_settings
    state = {"status": "unknown", "output_root": str(root)}
    if settings.file_format != "PNG":
        return state, _unknown_sequence(
            "artifact.unsupported_format", "Frame integrity checks support PNG sequences.",
            {"format": settings.file_format},
        ) + videos

    views = [""]
    if render.use_multiview:
        active_layout_views = render.stereo_views if render.views_format == "STEREO_3D" else render.views
        views = [view.name for view in active_layout_views if view.use]
        if settings.views_format != "INDIVIDUAL" or not views:
            return state, _unknown_sequence(
                "artifact.unsupported_views", "PNG inspection could not determine the files for this multiview layout.",
                {"views_format": settings.views_format, "views": views},
            ) + videos

    # Blender resolves saved-file-relative paths. Unsaved relative paths use the supplied root.
    def resolve(frame, view):
        path = Path(render.frame_path(frame=frame, view=view))
        if source_file is not None and render.filepath.startswith("//"):
            # Blender expands template tokens before resolving its own file-relative prefix.
            # Rebase that prefix from the audit snapshot to the original Blender context.
            import bpy
            import os
            parent = Path(bpy.data.filepath).parent
            base = Path(source_file).parent if source_file else root
            return (base / os.path.relpath(path, parent)).resolve()
        return root / path

    paths = ((frame, resolve(frame, view))
             for frame in range(start, end + 1, scene.frame_step) for view in views)
    try:
        sequence = audit_png_frames(paths, pattern=render.filepath, start=start, end=end, step=scene.frame_step)
    except RuntimeError as error:
        return state, _unknown_sequence(
            "artifact.unresolved_sequence", "Blender could not resolve the PNG render path.",
            {"pattern": render.filepath, "reason": str(error)},
        ) + videos
    return {**state, "status": "inspected", "views": [view for view in views if view]}, sequence + videos


def run_audit(
    scene: "bpy.types.Scene", subject_names: list[str], frame_limit: int, output_directory: Path | None,
    *, source_file=None, on_phase=None, live_frame_handlers=False, sample_frames=None,
) -> AuditReport:
    """Audit read-only, optionally checking the declared PNGs and the output root for MP4s."""
    if type(frame_limit) is not int or not 1 <= frame_limit <= 32:
        raise ValueError("frame_limit must be between 1 and 32")
    if on_phase:
        on_phase("inventory")
    inventory = capture_inventory(scene, source_file=source_file)
    subjects = sorted(set(subject_names))
    start, end = inventory["frame_range"]
    keyframes = set(inventory["keyframes"])
    frames = select_frames(start, end, inventory["keyframes"], frame_limit) if sample_frames is None else list(sample_frames)
    if sample_frames is not None and (not frames or len(frames) > 3 or len(set(frames)) != len(frames)
                                      or any(type(frame) is not int or not start <= frame <= end for frame in frames)):
        raise ValueError("Verification frames must be distinct scene frames")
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
    elif scene.camera.type != "CAMERA":
        findings.append(Finding(
            id="scene.invalid_camera", kind="measured", severity="error", confidence=1.0,
            frames=[scene.frame_current], object_names=[scene.camera.name_full],
            evidence={"camera": inventory["camera"], "status": "measured"},
            message="The assigned object cannot serve as a render camera.", suggested_action="Assign a camera object.",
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

    if on_phase:
        on_phase("framing")
    findings.extend(_subject_findings(scene, subjects, frames, live_frame_handlers))
    if on_phase:
        on_phase("artifacts")
    inventory["artifact_check"], artifact_findings = _inspect_artifacts(scene, output_directory, start, end, source_file)
    findings.extend(artifact_findings)
    return AuditReport(
        run_id=new_run_id(), source_path=inventory["source_path"], source_revision=inventory["source_revision"],
        sampled_frames=frames, findings=findings, inventory=inventory,
    )
