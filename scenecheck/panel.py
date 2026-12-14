"""Local SceneCheck audit controls for the 3D View sidebar."""

from pathlib import Path
import json
import time
import bpy.utils.previews
from textwrap import wrap

import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ExportHelper

from . import audit_job, preview, save_job
from .edit_plan import parse_edit_plan
from . import consent, get_bridge, get_bridge_error
from .contracts import report_to_json
from .providers.polyhaven import API_CREDIT
from .providers.meshy import generation_prompt


_latest = None
_icons = None
_icon_run = None
_GEOMETRY_TYPES = {"MESH", "CURVE", "SURFACE", "META", "FONT", "CURVES", "POINTCLOUD", "VOLUME", "GREASEPENCIL"}
_SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}
_FINDINGS_LIMIT = 12


def _current_report(context):
    grant = consent.current_run()
    if grant is None or grant.mode != "local":
        return None
    job = audit_job.current()
    if job and job.status == "complete" and job.run_id == grant.run_id:
        return job.report
    if (_latest and context.scene and _latest[0] == context.scene.session_uid
            and _latest[1].run_id == grant.run_id):
        return _latest[1]
    return None


@persistent
def _clear_report(_unused=None):
    global _latest
    _latest = None
    audit_job.discard()
    preview.discard()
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
        try:
            job = audit_job.start(context.scene, subjects, self.frame_limit, output_root, grant)
            # Background callers have no UI event loop.
            if bpy.app.background:
                while job.status == "running":
                    audit_job.poll()
                    time.sleep(.02)
                if job.status != "complete":
                    raise ValueError(job.error)
                _latest = (context.scene.session_uid, job.report)
        except (OSError, RuntimeError, ValueError) as error:
            self.report({"ERROR"}, f"SceneCheck audit failed: {error}")
            return {"CANCELLED"}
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
        layout.label(text="Allows one preview set: original + two edits, up to 9 frames at 480 px.")
        layout.label(text="Preview limits: 4 samples, 180 seconds, 1 GiB. Frames are reviewed locally.")
        layout.label(text="For reference comparison, select one image or MP4 (8 MiB maximum).")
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


class SCENECHECK_OT_authorize_asset_search(bpy.types.Operator):
    """Approve one exact public search query for this Blender run"""

    bl_idname = "scenecheck.authorize_asset_search"
    bl_label = "Allow One Asset Search"

    subject: StringProperty(name="Search subject", options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        bridge = get_bridge()
        return context.scene is not None and bridge is not None and bridge.current_grant(context.scene.session_uid) is not None

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=440)

    def draw(self, context):
        self.layout.label(text="Send this search subject to Poly Haven's public API?")
        self.layout.label(text="One query, one use; no scene file or media is sent.")
        self.layout.label(text=API_CREDIT)
        self.layout.prop(self, "subject")

    def execute(self, context):
        try:
            get_bridge().authorize_asset_search(self.subject)
        except (AttributeError, ValueError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class SCENECHECK_OT_approve_generation(bpy.types.Operator):
    """Approve one Meshy task for a reviewed exact specification digest"""

    bl_idname = "scenecheck.approve_generation"
    bl_label = "Approve One Meshy Generation"

    max_cost: IntProperty(name="Maximum credits for this task", default=1, min=1, max=300, options={"SKIP_SAVE"})
    run_budget: IntProperty(name="Total run budget (credits)", default=90, min=1, max=300,
                            options={"SKIP_SAVE"})
    expected_digest: StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        bridge = get_bridge()
        return context.scene is not None and bridge is not None and bridge.current_generation_offer(context.scene.session_uid) is not None

    def invoke(self, context, event):
        offer = get_bridge().current_generation_offer(context.scene.session_uid)
        self.expected_digest = offer["digest"]
        self.max_cost = int(offer["estimate"].amount)
        budget = consent.generation_budget()["limit"]
        self.run_budget = int(budget or 90)
        return context.window_manager.invoke_props_dialog(self, width=470)

    def draw(self, context):
        self.layout.label(text="Send one targeted prompt to Meshy and start a paid task?")
        offer = get_bridge().current_generation_offer(context.scene.session_uid)
        if offer is None:
            return
        estimate = offer["estimate"]
        self.layout.label(text=f"{estimate.provider} {estimate.model}: estimate {estimate.amount:g} {estimate.unit}")
        for line in wrap(estimate.configuration, width=62):
            self.layout.label(text=line)
        self.layout.label(text="Outgoing prompt:")
        for line in wrap(generation_prompt(offer["spec"]), width=62):
            self.layout.label(text=line)
        self.layout.label(text=f"Target dimensions (m): {offer['spec'].target_dimensions}")
        self.layout.label(text=f"Intended use: {offer['spec'].intended_use or 'unspecified'}")
        self.layout.label(text="Specification SHA-256:")
        self.layout.label(text=offer["digest"][:32])
        self.layout.label(text=offer["digest"][32:])
        self.layout.label(text="Pro plan or higher and available credits are required.")
        budget = consent.generation_budget()
        self.layout.label(text=f"Run reserved: {budget['reserved']:g} / {budget['limit'] or self.run_budget:g} credits")
        self.layout.prop(self, "max_cost")
        self.layout.prop(self, "run_budget")

    def execute(self, context):
        try:
            get_bridge().authorize_generation(self.max_cost, self.run_budget, self.expected_digest)
        except (AttributeError, ValueError, TypeError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class SCENECHECK_OT_authorize_asset_download(bpy.types.Operator):
    """Approve one bounded Meshy result download"""

    bl_idname = "scenecheck.authorize_asset_download"
    bl_label = "Allow One Meshy Download"

    job_id: StringProperty(name="Meshy job ID", options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        bridge = get_bridge()
        return context.scene is not None and bridge is not None and bridge.current_grant(context.scene.session_uid) is not None

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=440)

    def draw(self, context):
        self.layout.label(text="Download one Meshy GLB to a local run directory (64 MiB limit)?")
        self.layout.prop(self, "job_id")

    def execute(self, context):
        try:
            get_bridge().authorize_asset_download(self.job_id)
        except (AttributeError, ValueError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class SCENECHECK_OT_end_run(bpy.types.Operator):
    """Expire assistant access and save approvals for the active run"""

    bl_idname = "scenecheck.end_run"
    bl_label = "End Run"

    def execute(self, context):
        save_job.cancel()
        if bridge := get_bridge():
            bridge.revoke()
        else:
            consent.end_run()
        return {"FINISHED"}


class SCENECHECK_OT_copy_connection(bpy.types.Operator):
    """Copy this session's MCP client setup after an explicit local click"""

    bl_idname = "scenecheck.copy_connection"
    bl_label = "Copy MCP Connection Setup"

    @classmethod
    def poll(cls, context):
        return get_bridge() is not None

    def execute(self, context):
        bridge = get_bridge()
        if bridge is None:
            return {"CANCELLED"}
        context.window_manager.clipboard = json.dumps({"command": "scenecheck-mcp", "env": {
            "SCENECHECK_PORT": str(bridge.port), "SCENECHECK_TOKEN": bridge.token}}, indent=2)
        self.report({"INFO"}, "MCP setup copied. Keep the token private; it expires when Blender closes.")
        return {"FINISHED"}


class SCENECHECK_OT_local_preview(bpy.types.Operator):
    """Compare two camera lenses on temporary copies at three representative frames"""

    bl_idname = "scenecheck.local_preview"
    bl_label = "Preview Camera Lenses Locally"

    max_edge: IntProperty(name="Maximum image edge (px)", default=480, min=16, max=960)
    samples: IntProperty(name="Cycles samples", default=4, min=1, max=32)
    timeout_seconds: IntProperty(name="Total time limit (seconds)", default=180, min=1, max=600)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        self.layout.label(text="Original + two lens variations, up to three frames each")
        self.layout.label(text="Temporary storage limit: 1 GiB")
        for name in ("max_edge", "samples", "timeout_seconds"):
            self.layout.prop(self, name)

    def execute(self, context):
        camera = context.scene.camera
        if camera is None or camera.type != "CAMERA" or camera.data.type != "PERSP":
            self.report({"ERROR"}, "Choose an active perspective camera.")
            return {"CANCELLED"}
        try:
            plans = [parse_edit_plan({"schema_version": 1, "actions": [
                {"type": "camera", "target": camera.name_full, "property": "lens",
                 "value": max(1, min(250, camera.data.lens * factor))}]}) for factor in (.75, 1.3)]
            if bridge := get_bridge():
                bridge.begin_run("local", [])
            else:
                consent.begin_run("local", [])
            budget = preview.PreviewBudget(max_edge=self.max_edge, samples=self.samples,
                                           timeout_seconds=self.timeout_seconds)
            preview.preview_variations(plans, [], budget)
        except (ValueError, RuntimeError, OSError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class SCENECHECK_OT_cancel(bpy.types.Operator):
    bl_idname = "scenecheck.cancel_operation"
    bl_label = "Cancel Operation"

    def execute(self, context):
        if (job := save_job.current()) and job.status in {"running", "ready"}:
            save_job.cancel()
        elif (job := audit_job.current()) and job.status == "running":
            audit_job.cancel(job.run_id)
        elif run := preview.current():
            preview.cancel(run.run_id)
        return {"FINISHED"}


class SCENECHECK_OT_review_asset_rights(bpy.types.Operator):
    """Record the terms the user reviewed for exact asset bytes and intended use."""

    bl_idname = "scenecheck.review_asset_rights"
    bl_label = "Review Asset Terms"

    file_sha256: StringProperty(name="Asset SHA-256", options={"SKIP_SAVE"})
    intended_use: StringProperty(name="Intended use", options={"SKIP_SAVE"})
    usage_terms: StringProperty(name="Full usage terms", options={"SKIP_SAVE"})
    attribution: StringProperty(name="Required attribution", options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return context.scene is not None and consent.current_run() is not None

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=640)

    def draw(self, context):
        for name in ("file_sha256", "intended_use", "usage_terms", "attribution"):
            self.layout.prop(self, name)
        self.layout.label(text="Approval applies only to these bytes, terms, and intended use.")

    def execute(self, context):
        try:
            consent.approve_asset_rights(consent.current_run().run_id, self.file_sha256,
                                         self.intended_use, self.usage_terms, self.attribution)
        except ValueError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, "Asset terms recorded for this run")
        return {"FINISHED"}


class SCENECHECK_OT_register_asset(bpy.types.Operator):
    """Approve one staged local asset and rights decision for this run."""

    bl_idname = "scenecheck.register_asset"
    bl_label = "Review and Register Asset"

    @classmethod
    def poll(cls, context):
        bridge = get_bridge()
        return bridge is not None and bridge.current_asset_offer(context.scene.session_uid) is not None

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=700)

    def draw(self, context):
        offer = get_bridge().current_asset_offer(context.scene.session_uid)
        if not offer:
            return
        for label, value in (("Asset ID", offer["asset_id"]), ("Local file", offer["path"]),
                             ("Source", offer["provider"] + " / " + offer["source_id"]),
                             ("Source URL", offer["source_url"]),
                             ("Intended use", offer["spec"]["intended_use"]),
                             ("Terms", offer["usage_terms"]),
                             ("Attribution", offer["attribution"] or "None")):
            self.layout.label(text=label + ":")
            for line in wrap(value, width=75):
                self.layout.label(text=line)
        if offer["provider"] == "Meshy":
            verified = get_bridge().current_generated_download(context.scene.session_uid, offer["source_id"])
            if verified:
                self.layout.label(text="Verified Meshy download: " + verified.sha256[:16])
                self.layout.label(text="Prompt: " + verified.prompt)
                self.layout.label(text=f"Estimated / actual: {verified.estimated_cost} / {verified.actual_cost} credits")
        self.layout.label(text="Approval copies validated bytes into this run and binds their SHA-256.")

    def execute(self, context):
        try:
            result = get_bridge().approve_asset_registration()
        except ValueError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Registered {result['asset_id']} ({result['sha256'][:12]})")
        return {"FINISHED"}


class SCENECHECK_OT_save_copy(bpy.types.Operator):
    bl_idname = "scenecheck.save_copy"
    bl_label = "Approve and Save Reviewed Copy"

    index: IntProperty(min=1, max=2)
    run_id: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    digest: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    destination: StringProperty(name="New .blend file", subtype="FILE_PATH", options={"SKIP_SAVE"})

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=600)

    def draw(self, context):
        run = preview.current()
        if run and run.run_id == self.run_id and self.index < len(run.plans):
            self.layout.label(text=f"Variation {self.index} - exact edit plan")
            for action in run.plans[self.index]["actions"]:
                for line in wrap(json.dumps(action, ensure_ascii=False), width=75):
                    self.layout.label(text=line)
            for review in run.asset_reviews:
                self.layout.label(text=f"Asset SHA-256: {review.file_sha256}")
                for line in wrap(f"Use: {review.intended_use}; terms: {review.usage_terms}; attribution: {review.attribution}", width=75):
                    self.layout.label(text=line)
            if any("{blend_name}" in value for value in run.render_paths.values()):
                self.layout.label(text="Render paths use {blend_name}; the saved copy's name changes their output.", icon="INFO")
            self.layout.prop(self, "destination")

    def execute(self, context):
        run = preview.current()
        if (not run or run.run_id != self.run_id or run.status != "complete"
                or self.index >= len(run.variations) or run.variations[self.index]["plan_digest"] != self.digest):
            self.report({"ERROR"}, "Reviewed variation expired.")
            return {"CANCELLED"}
        try:
            grant = consent.approve_save(run.run_id, self.digest, bpy.path.abspath(self.destination), run.asset_reviews)
            save_job.start(run.run_id, grant)
            bpy.app.timers.register(_redraw_save_status, first_interval=0.2)
        except (ValueError, RuntimeError, OSError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, "Verification started; check SceneCheck progress in the sidebar")
        return {"FINISHED"}


def _redraw_save_status():
    save_job.finish()
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()
    job = save_job.current()
    return 0.2 if job and job.status in {"running", "ready"} else None


class SCENECHECK_OT_share_preview(bpy.types.Operator):
    bl_idname = "scenecheck.share_preview"
    bl_label = "Share These Frames With Hosted Assistant"

    index: IntProperty(min=0, max=2)
    run_id: StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=540)

    def draw(self, context):
        run = preview.current()
        if run and run.run_id == self.run_id and self.index < len(run.variations):
            self.layout.label(text="Allow your hosted assistant to read these PNG files for this run:")
            for image in run.variations[self.index]["images"]:
                self.layout.label(text=Path(image["path"]).name)
            self.layout.label(text="This replaces the previously shared preview set and keeps selected references.")

    def execute(self, context):
        try:
            get_bridge().share_preview(self.run_id, self.index)
        except (OSError, ValueError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


def _draw_jobs(layout):
    global _icon_run
    save = save_job.current()
    if save and save.status in {"running", "ready"}:
        layout.label(text=f"Save: {save.phase}")
        layout.operator(SCENECHECK_OT_cancel.bl_idname, text="Cancel Save Verification")
        return
    if save and save.status in {"failed", "cancelled"}:
        layout.label(text=f"Save {save.status}: {save.error}")
    if save and save.status == "complete":
        layout.label(text="Saved copy checked:")
        layout.label(text=Path(save.result["destination"]).name)
        for line in wrap(save.result["destination"], width=45):
            layout.label(text=line)
        for key in ("structural_resolved", "structural_new", "structural_unchanged"):
            values = save.result["verification"].get(key, [])
            layout.label(text=f"{key.replace('_', ' ').title()}: {len(values)}")
            for value in values:
                for line in wrap(value, width=40):
                    layout.label(text=line)
    job = audit_job.current()
    if job and job.status == "running":
        layout.label(text=f"Audit: {audit_job.progress(job)['phase']}")
        layout.operator(SCENECHECK_OT_cancel.bl_idname)
        return
    if job and job.status in {"failed", "cancelled"}:
        layout.label(text=job.error)
    run = preview.current()
    if not run or run.status != "running":
        layout.operator(SCENECHECK_OT_local_preview.bl_idname)
    if not run:
        return
    counts = preview.progress(run)
    layout.label(text=f"Preview {run.status}: {counts['completed_frames']}/{counts['total_frames']} frames")
    if run.status == "running":
        layout.operator(SCENECHECK_OT_cancel.bl_idname)
    if run.error:
        for line in wrap(run.error, width=36):
            layout.label(text=line)
    if run.status != "complete":
        return
    if run.verification:
        result = run.verification
        layout.label(text=f"Saved check: {len(result['improvements'])} improved, "
                     f"{len(result['regressions'])} regressed, {len(result['unknowns'])} unknown")
        for key in ("improvements", "regressions", "unknowns"):
            if result[key]:
                layout.label(text=f"{key.title()}: {', '.join(map(str, result[key]))}")
        if result["status"] == "measured":
            for frame in result["frames"]:
                layout.label(text=f"Frame {frame}: {result['before'].get(frame, 'unknown')} → "
                             f"{result['after'].get(frame, 'unknown')}")
    if _icon_run != run.run_id:
        _icons.clear()
        _icon_run = run.run_id
    layout.label(text="Cycles camera previews - compositor and sequencer off")
    for index, item in enumerate(run.variations):
        layout.label(text=f"Variation {index}" if index else "Original")
        row = layout.row(align=True)
        for image in item["images"]:
            path = image["path"]
            if path not in _icons:
                _icons.load(path, path, "IMAGE")
            column = row.column()
            column.template_icon(icon_value=_icons[path].icon_id, scale=3)
            column.label(text=str(image["frame"]))
        if get_bridge() and consent.current_run().mode == "hosted":
            op = layout.operator(SCENECHECK_OT_share_preview.bl_idname)
            op.index, op.run_id = index, run.run_id
        if index:
            for change in item["changes"]:
                for line in wrap(f"{change['target']} {change['property']}: {change['old_value']} to {change['new_value']}", 36):
                    layout.label(text=line)
            op = layout.operator(SCENECHECK_OT_save_copy.bl_idname, text=f"Review and Save Variation {index}")
            op.index, op.run_id, op.digest = index, run.run_id, item["plan_digest"]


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
        _draw_jobs(layout)
        if bridge := get_bridge():
            layout.operator(SCENECHECK_OT_copy_connection.bl_idname)
            grant = bridge.current_grant(context.scene.session_uid)
            active = consent.current_run()
            if active and not grant:
                layout.label(text="Run belongs to another scene", icon="INFO")
            else:
                layout.label(text="Hosted analysis enabled" if grant and grant.mode == "hosted" else "Local only")
            layout.operator(SCENECHECK_OT_hosted_run.bl_idname)
            if grant:
                search = layout.box()
                search.label(text=API_CREDIT)
                search.label(text="One search sends your subject to Poly Haven.")
                search.operator(SCENECHECK_OT_authorize_asset_search.bl_idname)
                generation = layout.box()
                generation.label(text="Meshy generation: estimate 30 credits")
                offer = bridge.current_generation_offer(context.scene.session_uid)
                if offer:
                    generation.operator(SCENECHECK_OT_approve_generation.bl_idname).expected_digest = offer["digest"]
                else:
                    generation.label(text="Estimate an asset with the connected assistant first.")
                generation.operator(SCENECHECK_OT_authorize_asset_download.bl_idname)
                if bridge.current_asset_offer(context.scene.session_uid):
                    generation.operator(SCENECHECK_OT_register_asset.bl_idname)
                generation.operator(SCENECHECK_OT_review_asset_rights.bl_idname)
            if active:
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
        coverage.label(text="Reference and AI directions: hosted run only" if consent.current_run().mode == "local"
                       else "Reference comparison requires reviewed frames")

        findings = sorted(report.findings, key=lambda item: (item.id.startswith("artifact."),
                                                              _SEVERITY_ORDER[item.severity]))
        layout.label(text=f"Findings ({len(findings)})")
        groups = {}
        for finding in findings:
            groups.setdefault((finding.id, finding.severity, finding.message), []).append(finding)
        for (_, _, _), related in list(groups.items())[:_FINDINGS_LIMIT]:
            finding = related[0]
            box = layout.box()
            status = "Unknown" if finding.evidence.get("status") == "unknown" else finding.severity.title()
            all_frames = sorted({frame for item in related for frame in item.frames})
            frames = ", ".join(map(str, all_frames[:5]))
            if len(all_frames) > 5:
                frames += f" +{len(all_frames) - 5} more"
            if len(related) > 1:
                status += f" ({len(related)} findings)"
            box.label(text=f"{status} · Frames {frames}" if frames else status)
            for line in wrap(finding.message, width=29):
                box.label(text=line)
        if len(groups) > _FINDINGS_LIMIT:
            layout.label(text="Export JSON for all findings.")


_CLASSES = (SCENECHECK_OT_audit, SCENECHECK_OT_hosted_run, SCENECHECK_OT_authorize_asset_search,
            SCENECHECK_OT_approve_generation, SCENECHECK_OT_authorize_asset_download,
            SCENECHECK_OT_end_run, SCENECHECK_OT_copy_connection,
            SCENECHECK_OT_local_preview, SCENECHECK_OT_cancel, SCENECHECK_OT_review_asset_rights,
            SCENECHECK_OT_register_asset,
            SCENECHECK_OT_save_copy, SCENECHECK_OT_share_preview,
            SCENECHECK_OT_export_report, SCENECHECK_PT_audit)


def register():
    global _icons
    _icons = bpy.utils.previews.new()
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.app.handlers.load_post.append(_clear_report)


def unregister():
    global _icons, _icon_run
    bpy.utils.previews.remove(_icons)
    _icons = _icon_run = None
    bpy.app.handlers.load_post.remove(_clear_report)
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
    _clear_report()
