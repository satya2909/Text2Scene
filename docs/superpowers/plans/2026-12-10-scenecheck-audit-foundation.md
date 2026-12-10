# SceneCheck Audit Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver an installable Blender extension that audits an open static or animated scene and shows evidence-based findings without changing the scene.

**Architecture:** New `scenecheck` package is separate from the legacy Text2Scene pipeline. It uses only Blender's bundled Python and the standard library inside Blender. The package defines a versioned JSON report contract that the later MCP companion can consume. Blender-specific inspection is isolated from pure report and artifact logic.

**Tech Stack:** Python 3.13.13 in Blender 5.3.1 for the first validated environment; `bpy`, `bpy_extras`, standard library, pytest for host tests, Blender background mode for integration tests.

**Spec:** `docs/superpowers/specs/2026-12-10-scenecheck-product-prd.md` and `docs/superpowers/specs/2026-12-10-scenecheck-evaluation-prd.md`

## Global Constraints

- The original open `.blend` must not change during audit. Record its path and a stable revision identifier in each report.
- Both static and animated scenes are inspectable; frame sampling is bounded and records chosen frames.
- Objective facts, measured defects and subjective suggestions are separate categories; unsupported checks say `unknown`.
- Initial verified target is Blender 5.3.1 on Windows. Do not claim wider compatibility from this milestone.
- Do not modify the three pre-existing uncommitted files in `agents/render_agent.py`, `core/llm_interface.py`, or `core/script_generator.py`.
- Use the E: Busyfox scene only as a local acceptance case; synthetic scenes are the automated fixtures.
- Headless Blender test scripts add the repository root to `sys.path` and run with `--disable-autoexec`.

## Review Focus

1. A scene without a camera returns a clear finding and does not crash (Task 2 test).
2. A child effect larger than the subject does not inflate the subject's camera bounds (Task 3 test).
3. A reference to a missing or zero-byte render frame is reported even when an MP4 also exists (Task 4 test).
4. Auditing an unsaved scene does not attempt to save or overwrite it (Task 5 test).
5. An animated scene with a long frame range is sampled within the configured budget (Task 2 test).

## File structure

| File | Responsibility |
| --- | --- |
| `pyproject.toml` | Host development and test setup; no runtime dependency inside Blender. |
| `scenecheck/blender_manifest.toml`, `scenecheck/__init__.py` | Blender extension metadata and registration. |
| `scenecheck/contracts.py` | Version 1 JSON report, finding, evidence and run identifiers; validation/serialization. |
| `scenecheck/frame_selection.py` | Bounded timeline-frame selection. |
| `scenecheck/inventory.py` | Read-only Blender scene snapshot and missing-link checks. |
| `scenecheck/visibility.py` | Camera projection and subject/effect separation. |
| `scenecheck/artifact_audit.py` | Render-sequence integrity checks independent of Blender. |
| `scenecheck/audit.py` | Compose inventory, timeline, visibility and artifact findings. |
| `scenecheck/panel.py` | Blender panel and Audit operator. |
| `tests/unit/`, `tests/blender/` | Host-level and headless Blender tests. |

## Tasks

### Task 1: Extension package and report contract

**Files:** Create `pyproject.toml`, `scenecheck/blender_manifest.toml`, `scenecheck/__init__.py`, `scenecheck/contracts.py`, `tests/unit/test_contracts.py`.

**Interfaces:** Produce `new_run_id() -> str`, `Finding` and `AuditReport` dataclasses, `report_to_json(report: AuditReport) -> str`, and `report_from_json(raw: str) -> AuditReport`. `AuditReport.schema_version` is `1`; each finding has `id`, `kind` (`measured`, `brief`, `visual`), `severity`, `confidence`, `frames`, `object_names`, `evidence`, `message`, and `suggested_action`. Reject unknown schema versions and invalid confidence values.

- [ ] **Step 1: Create `pyproject.toml` with a `dev` extra containing pytest.** Keep Blender runtime dependencies in the standard library.
- [ ] **Step 2: Install the dev extra with `python -m pip install -e ".[dev]"`.** Expected: `python -m pytest --version` succeeds.
- [ ] **Step 3: Write failing contract tests.** Assert JSON round-trip retains a measured finding, schema version is 1, invalid confidence and version 2 raise `ValueError`, and `import scenecheck.contracts` works outside Blender.
- [ ] **Step 4: Run `python -m pytest tests/unit/test_contracts.py -v`.** Expected: import or missing-interface failures.
- [ ] **Step 5: Implement the contract and minimal extension metadata.** Make `scenecheck.__init__` import-safe without `bpy` outside Blender. The manifest declares Blender 5.3 as its initial minimum.
- [ ] **Step 6: Run the contract tests and `python -m compileall -q scenecheck`.** Expected: pass and no syntax errors.
- [ ] **Step 7: Commit only Task 1 files.** Suggested message: `feat: establish SceneCheck extension contract`.

### Task 2: Read-only inventory and timeline sampling

**Files:** Create `scenecheck/frame_selection.py`, `scenecheck/inventory.py`, `tests/unit/test_frame_selection.py`, `tests/blender/test_inventory.py`.

**Interfaces:** Produce `select_frames(start: int, end: int, keyframes: list[int], limit: int) -> list[int]` and `capture_inventory(scene: bpy.types.Scene) -> dict`. The inventory contains file path, scene name, frame range, fps, camera, render settings, collections, objects, animations, missing file dependencies and source revision identifier. It does not call save or mutate `scene.frame_current` permanently.

- [ ] **Step 1: Write failing tests.** For `1..240` with keyframes `[1, 107, 240]` and limit `12`, assert endpoints and 107 are present, all results are sorted and unique, and length is at most 12. In Blender, make a synthetic animated cube and assert object/camera metadata and the original frame remain unchanged; repeat with no camera and expect `camera: null` in the inventory for Task 4 to report.
- [ ] **Step 2: Run `python -m pytest tests/unit/test_frame_selection.py -v` and the headless Blender test.** Blender command: `& 'C:\Program Files\Blender Foundation\Blender 5.3\blender.exe' --background --factory-startup --disable-autoexec --python tests/blender/test_inventory.py`. Expected: failures for missing interfaces.
- [ ] **Step 3: Implement frame selection and Blender inventory.** Use Blender data paths to collect keyframes where available; handle layered actions in Blender 5.3. Guard absent camera and external paths.
- [ ] **Step 4: Rerun both tests.** Expected: pass, no source-scene save, at most 12 sampled frames.
- [ ] **Step 5: Commit Task 2 files.** Suggested message: `feat: inspect Blender scenes and sample timelines`.

### Task 3: Camera-space subject evidence

**Files:** Create `scenecheck/visibility.py`, `tests/blender/test_visibility.py`.

**Interfaces:** Produce `measure_subject(scene: bpy.types.Scene, subject_names: list[str], frame: int) -> dict`. Return camera-normalized bounds, camera-frame inclusion, estimated projected area and named excluded effect objects. Restore frame after measuring. Use `bpy_extras.object_utils.world_to_camera_view` and evaluated object bounds; do not claim occlusion from projection alone.

- [ ] **Step 1: Write failing Blender tests.** A centered cube is in-frame; a cube moved outside the camera is out-of-frame. Add a large child object named as an effect and assert it does not enlarge bounds when omitted from `subject_names`. A missing subject returns an explicit unknown result.
- [ ] **Step 2: Run `& 'C:\Program Files\Blender Foundation\Blender 5.3\blender.exe' --background --factory-startup --disable-autoexec --python tests/blender/test_visibility.py`.** Expected: missing-interface failure.
- [ ] **Step 3: Implement `measure_subject` in `scenecheck/visibility.py`.** Accept explicit subjects; leave automatic subject choice to the later assistant workflow.
- [ ] **Step 4: Rerun the Blender test.** Expected: all assertions pass and frame state is restored.
- [ ] **Step 5: Commit Task 3 files.** Suggested message: `feat: measure animated subject framing`.

### Task 4: Artifact audit and finding composition

**Files:** Create `scenecheck/artifact_audit.py`, `scenecheck/audit.py`, `tests/unit/test_artifact_audit.py`, `tests/blender/test_audit.py`.

**Interfaces:** Produce `audit_sequence(directory: Path, stem: str, start: int, end: int) -> list[Finding]` and `run_audit(scene: bpy.types.Scene, subject_names: list[str], frame_limit: int, output_directory: Path | None) -> AuditReport`. Artifact checks use the declared sequence, not just existence of any output file. `run_audit` composes findings and records all sampled frames.

- [ ] **Step 1: Write failing tests.** In a temporary directory, create frames 1 and 2 as valid PNGs, frame 3 as empty, frame 4 as a nonempty truncated PNG, and an unrelated MP4; assert frames 3 and 4 are invalid and frame 5 missing. In Blender, run against a synthetic scene and assert report provenance, selected frames and missing-camera finding without any scene save.
- [ ] **Step 2: Run `python -m pytest tests/unit/test_artifact_audit.py -v` and the Blender audit test.** Expected: missing-interface failures.
- [ ] **Step 3: Implement artifact checking and report composition.** Validate filename sequence and PNG structure/chunk integrity with standard-library code; keep the MP4 observation separate. Do not label camera-space coverage as physical occlusion.
- [ ] **Step 4: Rerun both tests.** Expected: pass with measured findings and stable report JSON.
- [ ] **Step 5: Commit Task 4 files.** Suggested message: `feat: audit scene and render artifacts`.

### Task 5: In-Blender audit panel and first acceptance run

**Files:** Create `scenecheck/panel.py`, `tests/blender/test_panel.py`; modify `scenecheck/__init__.py` and `README.md`.

**Interfaces:** Produce Blender operator `scenecheck.audit` and panel `SCENECHECK_PT_audit`. The operator calls `run_audit` and stores the latest report in an in-memory session state; it does not save or change the scene. UI shows findings, sampled frames, unsupported checks and report export to a user-selected path.

- [ ] **Step 1: Write failing Blender tests.** Register the extension, execute the audit operator in a saved and an unsaved synthetic scene, assert no `.blend` write occurred, and unregister cleanly. Assert panel registration and report schema version 1.
- [ ] **Step 2: Run the headless panel test.** Expected: missing operator or registration failure.
- [ ] **Step 3: Implement registration, panel and operator.** Document installation and the reduced no-key audit in README. Keep this milestone's UI read-only.
- [ ] **Step 4: Rerun all unit and Blender tests.** Then load Busyfox in headless Blender with auto-execution disabled and record an audit report in a temporary output directory; verify 240 frames at 24 fps, camera and subject data, and the empty `dive_0107.png` finding. Do not save Busyfox.
- [ ] **Step 5: Commit Task 5 files.** Suggested message: `feat: show read-only SceneCheck audit in Blender`.

## Milestone exit

The extension can be installed locally and audited on synthetic and Busyfox scenes. A report can be exported and inspected. Reference comparison, art-direction previews, MCP access, repairs and assets remain in the next plans.
