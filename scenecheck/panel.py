"""Local SceneCheck audit controls for the 3D View sidebar."""

from pathlib import Path
from dataclasses import replace
from textwrap import wrap

import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ExportHelper

from .audit import run_audit
from . import consent, get_bridge, get_bridge_error
from .contracts import report_to_json


_latest = None
_GEOMETRY_TYPES = {"MESH", "CURVE", "SURFACE", "META", "FONT", "CURVES", "POINTCLOUD", "VOLUME", "GREASEPENCIL"}
_SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}
_FINDINGS_LIMIT = 12


def _current_report(context):
    if _latest and context.scene and _latest[0] == context.scene.session_uid:
        return _latest[1]
    return None


@persistent
def _clear_report(_unused=None):
    global _latest
    _latest = None
    consent.end_run()


class SCENECHECK_OT_audit(bpy.types.Operator):
    """Inspect this scene and keep the report in the current Blender session"""

    bl_idname = "scenecheck.audit"
    bl_label = "Run Local Audit"

    use_selected_subjects: BoolProperty(
        name="Check Selected Geometry",
        description="Measure camera framing for explicitly selected geometry objects",
        default=False,
    )
    frame_limit: IntProperty(
        name="Maximum Sampled Frames",
        description="Bound the number of timeline samples for camera framing",
        default=3,
        min=1,
        max=12,
    )
    output_directory: StringProperty(
        name="Render Output Directory",
        description="Optional folder for MP4 discovery and for resolving unsaved relative PNG paths",
        subtype="DIR_PATH",
    )

    @classmethod
    def poll(cls, context):
        return context.scene is not None

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=420)

    def draw(self, context):
        self.layout.prop(self, "use_selected_subjects")
        if self.use_selected_subjects:
            self.layout.label(text="Framing can take several seconds per frame.")
        self.layout.prop(self, "frame_limit")
        self.layout.prop(self, "output_directory")

    def execute(self, context):
        global _latest
        bridge = get_bridge()
        grant = bridge.begin_run("local", []) if bridge else consent.begin_run("local", [])
        subjects = []
        if self.use_selected_subjects:
            subjects = [obj.name_full for obj in context.selected_objects if obj.type in _GEOMETRY_TYPES]
            if not subjects:
                self.report({"WARNING"}, "Select geometry objects to check camera framing.")
                return {"CANCELLED"}

        output_root = Path(bpy.path.abspath(self.output_directory)) if self.output_directory else None
        if context.window:
            context.window.cursor_set("WAIT")
        try:
            report = run_audit(context.scene, subjects, self.frame_limit, output_root)
        except (OSError, RuntimeError, ValueError) as error:
            self.report({"ERROR"}, f"SceneCheck audit failed: {error}")
            return {"CANCELLED"}
        finally:
            if context.window:
                context.window.cursor_set("DEFAULT")

        _latest = (context.scene.session_uid, replace(report, run_id=grant.run_id))
        self.report({"INFO"}, f"SceneCheck audited {len(report.sampled_frames)} sampled frames.")
        return {"FINISHED"}


class SCENECHECK_OT_hosted_run(bpy.types.Operator):
    """Allow one audit of this scene and the selected media for a hosted assistant"""

    bl_idname = "scenecheck.hosted_run"
    bl_label = "Allow Hosted Analysis"

    media_path: StringProperty(name="Optional media file", subtype="FILE_PATH", options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return context.scene is not None and get_bridge() is not None

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=510)

    def draw(self, context):
        layout = self.layout
        layout.label(text="Your connected assistant can send this audit to its hosted provider.")
        layout.label(text="Includes scene and object names, camera, materials, animation,")
        layout.label(text="file paths, render settings, sampled frames and findings.")
        layout.prop(self, "media_path")
        if self.media_path:
            layout.label(text="Also shares the contents of this file (8 MiB maximum):")
            for line in wrap(bpy.path.abspath(self.media_path), width=65):
                layout.label(text=line)
        else:
            layout.label(text="Media selection is empty. Only the audit will be shared.")

    def execute(self, context):
        media = [bpy.path.abspath(self.media_path)] if self.media_path else []
        try:
            get_bridge().begin_run("hosted", media)
        except (ValueError, OSError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class SCENECHECK_OT_end_run(bpy.types.Operator):
    """Expire assistant access and save approvals for the active run"""

    bl_idname = "scenecheck.end_run"
    bl_label = "End Run"

    def execute(self, context):
        if bridge := get_bridge():
            bridge.revoke()
        else:
            consent.end_run()
        return {"FINISHED"}


class SCENECHECK_OT_export_report(bpy.types.Operator, ExportHelper):
    """Write the latest audit report to a new JSON file"""

    bl_idname = "scenecheck.export_report"
    bl_label = "Export Report"

    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return _current_report(context) is not None

    def invoke(self, context, event):
        report = _current_report(context)
        self.filepath = f"scenecheck-{report.run_id[:8]}.json"
        return ExportHelper.invoke(self, context, event)

    def execute(self, context):
        report = _current_report(context)
        if report is None:
            return {"CANCELLED"}

        destination = Path(bpy.path.abspath(self.filepath))
        if destination.suffix.lower() != self.filename_ext:
            self.report({"ERROR"}, "Choose a .json file for the audit report.")
            return {"CANCELLED"}
        try:
            payload = report_to_json(report)
            with destination.open("x", encoding="utf-8") as handle:
                handle.write(payload + "\n")
        except (OSError, ValueError) as error:
            self.report({"ERROR"}, f"Could not export the audit report: {error}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Exported report to {destination.name}.")
        return {"FINISHED"}


class SCENECHECK_PT_audit(bpy.types.Panel):
    bl_label = "SceneCheck Audit"
    bl_idname = "SCENECHECK_PT_audit"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "SceneCheck"

    def draw(self, context):
        layout = self.layout
        layout.operator(SCENECHECK_OT_audit.bl_idname)
        if bridge := get_bridge():
            grant = bridge.current_grant(context.scene.session_uid)
            layout.label(text="Hosted analysis enabled" if grant and grant.mode == "hosted" else "Local only")
            layout.operator(SCENECHECK_OT_hosted_run.bl_idname)
            if grant:
                layout.operator(SCENECHECK_OT_end_run.bl_idname)
        if error := get_bridge_error():
            layout.label(text="Assistant bridge unavailable", icon="ERROR")
            for line in wrap(error, width=32):
                layout.label(text=line)
        report = _current_report(context)
        if report is None:
            return

        inventory = report.inventory
        start, end = inventory["frame_range"]
        layout.label(text=f"Frames {start}–{end} at {inventory['fps']:g} fps")
        camera = inventory["camera"]
        layout.label(text=f"Active camera: {camera['name'] if camera else 'None'}")
        layout.label(text="Sampled Frames")
        for line in wrap(", ".join(map(str, report.sampled_frames)), width=28):
            layout.label(text=line)
        layout.operator(SCENECHECK_OT_export_report.bl_idname, icon="EXPORT")

        coverage = layout.box()
        coverage.label(text="Check Coverage")
        coverage.label(text="Occlusion: Unknown")
        if not inventory["subject_names"]:
            coverage.label(text="Subject framing: Skipped")
        if inventory["artifact_check"]["status"] == "skipped":
            coverage.label(text="Render artifacts: Skipped")
        else:
            if inventory["artifact_check"]["status"] == "unknown":
                coverage.label(text="PNG sequence: Unknown")
            coverage.label(text="Video integrity: Unknown")
            coverage.label(text="PNG pixel decoding: Unknown")
        unknown_count = sum(finding.evidence.get("status") == "unknown" for finding in report.findings)
        if unknown_count:
            coverage.label(text=f"Findings marked unknown: {unknown_count}")
        coverage.label(text="Reference comparison unavailable")
        coverage.label(text="AI art direction unavailable")

        findings = sorted(report.findings, key=lambda item: _SEVERITY_ORDER[item.severity])
        layout.label(text=f"Findings ({len(findings)})")
        for finding in findings[:_FINDINGS_LIMIT]:
            box = layout.box()
            status = "Unknown" if finding.evidence.get("status") == "unknown" else finding.severity.title()
            frames = ", ".join(map(str, finding.frames))
            box.label(text=f"{status} · Frames {frames}" if frames else status)
            for line in wrap(finding.message, width=29):
                box.label(text=line)
        if len(findings) > _FINDINGS_LIMIT:
            layout.label(text="Export JSON for all findings.")


_CLASSES = (SCENECHECK_OT_audit, SCENECHECK_OT_hosted_run, SCENECHECK_OT_end_run,
            SCENECHECK_OT_export_report, SCENECHECK_PT_audit)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.app.handlers.load_post.append(_clear_report)


def unregister():
    bpy.app.handlers.load_post.remove(_clear_report)
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
    _clear_report()
