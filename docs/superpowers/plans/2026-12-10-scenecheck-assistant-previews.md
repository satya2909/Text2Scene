# SceneCheck Assistant and Previews Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let coding assistants audit an open Blender scene, compare it with a brief or reference, propose art directions, automatically render temporary variations, and save an approved repair copy.

**Architecture:** The Blender extension owns scene access and typed edits. A loopback-only, authenticated bridge exposes those operations through MCP. The assistant supplies creative interpretation and candidate edit plans; the extension validates and previews them. Preview rendering runs in separate Blender processes against temporary `.blend` copies, with no generated Python source or arbitrary-code endpoint.

**Tech Stack:** Blender 5.3.1/Python 3.13.13 extension from the foundation plan; external Python 3.11+ companion with the current MCP Python SDK; FFmpeg for bounded video-reference frame extraction; pytest and Blender background-mode tests.

**Spec:** `docs/superpowers/specs/2026-12-10-scenecheck-product-prd.md` and `docs/superpowers/specs/2026-12-10-scenecheck-evaluation-prd.md`
**Dependency:** Complete `docs/superpowers/plans/2026-12-10-scenecheck-audit-foundation.md` first.

## Global Constraints

- Schema version 1 from `scenecheck/contracts.py` is the only bridge payload version in v1; mismatches fail closed.
- Default bridge bind is `127.0.0.1`; each Blender session has a random secret; no general Python-execution tool exists.
- A hosted assistant receives no scene facts or media until the user selects hosted analysis for that run in Blender. Local-only mode remains usable for deterministic audit and preview.
- Two variations plus the original and three representative frames each are the initial automatic-preview budget; all budgets and paths are bounded and unique per run.
- Saving a repaired copy requires approval of the exact plan and destination. The source `.blend` remains unchanged.
- Do not edit legacy Text2Scene generator files with uncommitted user changes.

## Review Focus

1. An assistant connects without a session secret or with a mismatched schema: bridge rejects before reading scene data (Task 1 test).
2. The user chooses local-only mode while the assistant is hosted: no scene metadata or previews cross the bridge (Task 2 test).
3. A preview edit contains a quote, path or non-finite number: typed validation rejects it rather than generating executable code (Task 3 test).
4. Blender crashes or a preview times out: source file is unchanged and the run reports failure, not a stale image (Task 4 test).
5. Reference duration differs from Blender duration: the report retains both time bases and does not equate frames by index (Task 5 test).

## File structure

| File | Responsibility |
| --- | --- |
| `scenecheck/rpc.py` | Loopback listener, token handshake, main-thread dispatch and typed operation allowlist. |
| `scenecheck/mcp_server.py` | MCP tools, image evidence and prompts for compatible assistants. |
| `scenecheck/consent.py` | Per-run local/hosted consent and final save approval state. |
| `scenecheck/edit_plan.py` | Validated action schema and property bounds. |
| `scenecheck/edit_actions.py` | Execute only supported Blender edits. |
| `scenecheck/preview.py`, `scenecheck/preview_worker.py` | Source snapshot, bounded child-Blender render and artifact manifest. |
| `scenecheck/reference.py` | Reference image/video sampling with timecodes. |
| `scenecheck/directions.py` | Art-direction and visual-gap response schema and assistant instructions. |
| `scenecheck/panel.py` | Consent, progress, variation review and final save UI. |
| `tests/unit/`, `tests/blender/`, `tests/integration/` | Contract, Blender and bridge tests. |

## Tasks

### Task 1: Local authenticated Blender/MCP bridge

**Files:** Create `scenecheck/rpc.py`, `scenecheck/mcp_server.py`, `tests/integration/test_bridge.py`; modify `scenecheck/__init__.py`, `pyproject.toml`.

**Interfaces:** Produce `start_bridge(host: str = '127.0.0.1', port: int = 0) -> BridgeHandle`, `stop_bridge(handle: BridgeHandle) -> None`, and MCP tools `get_status()`, `audit_scene(subject_names: list[str], frame_limit: int)`, `get_report(run_id: str)`. Return schema version 1 JSON. Blender operations run on the main thread through a bounded queue; secret handshake precedes every operation.

- [ ] **Step 1: Write failing integration tests.** Start a Blender fixture session and assert valid token returns a version 1 audit, missing/wrong token rejects, unknown operation rejects, and schema version 2 rejects. Verify no listener binds a non-loopback address.
- [ ] **Step 2: Run `python -m pytest tests/integration/test_bridge.py -v`.** Expected: missing bridge interfaces.
- [ ] **Step 3: Implement loopback RPC and MCP tool adapter.** The MCP process lives outside Blender and never forwards arbitrary Python strings. Add the MCP SDK as a companion-only dependency.
- [ ] **Step 4: Rerun bridge tests and headless Blender audit tests.** Expected: pass without deadlocks or scene mutation.
- [ ] **Step 5: Commit Task 1 files.** Suggested message: `feat: expose SceneCheck audits to assistants`.

### Task 2: Run consent and report delivery

**Files:** Create `scenecheck/consent.py`, `tests/unit/test_consent.py`, `tests/integration/test_hosted_gate.py`; modify `scenecheck/panel.py`, `scenecheck/mcp_server.py`.

**Interfaces:** Produce `begin_run(mode: Literal['local','hosted'], allowed_media: list[str]) -> RunGrant` from a Blender-side user action; `authorize_report(grant: RunGrant, report: AuditReport) -> bool`; `approve_save(run_id: str, plan_digest: str, destination: str) -> SaveGrant`. The assistant cannot create either grant. Consent expires with the run.

- [ ] **Step 1: Write failing tests.** Local mode denies report and image delivery to hosted MCP; hosted mode transmits only listed media for that run; changing run ID invalidates the grant. Save grant fails when plan digest or destination changes.
- [ ] **Step 2: Run `python -m pytest tests/unit/test_consent.py tests/integration/test_hosted_gate.py -v`.** Expected: missing gate or unauthorized delivery.
- [ ] **Step 3: Implement the consent state and UI controls.** Show what will leave the device before hosted mode is enabled. Keep local audit visible in the panel.
- [ ] **Step 4: Rerun consent and bridge tests.** Expected: pass, including no data leak in local mode.
- [ ] **Step 5: Commit Task 2 files.** Suggested message: `feat: gate assistant access per run`.

### Task 3: Typed repair actions

**Files:** Create `scenecheck/edit_plan.py`, `scenecheck/edit_actions.py`, `tests/unit/test_edit_plan.py`, `tests/blender/test_edit_actions.py`.

**Interfaces:** Produce `parse_edit_plan(raw: dict) -> EditPlan` and `apply_edit_plan(scene: bpy.types.Scene, plan: EditPlan) -> EditResult`. Action types: camera transform/target/lens; light transform/energy/color; object transform/render visibility; material base color/roughness/emission; selected-object keyframe time shift; asset placement (asset task in next plan). Include target object identifiers and old/new values in results.

- [ ] **Step 1: Write failing tests.** Assert unknown property, missing target, non-finite number, out-of-range material value, arbitrary path and executable string are rejected. In Blender, apply camera and light edits to a disposable scene, assert exact property changes and rejection of mesh-topology edits.
- [ ] **Step 2: Run `python -m pytest tests/unit/test_edit_plan.py -v` and `& 'C:\Program Files\Blender Foundation\Blender 5.3\blender.exe' --background --factory-startup --disable-autoexec --python tests/blender/test_edit_actions.py`.** Expected: missing-interface failures.
- [ ] **Step 3: Implement validated action dispatch.** Edit only the explicit properties above; reject unsupported Blender data types and unresolved object names.
- [ ] **Step 4: Rerun both tests.** Expected: pass; no Python source is generated from plan values.
- [ ] **Step 5: Commit Task 3 files.** Suggested message: `feat: apply bounded Blender repair actions`.

### Task 4: Isolated automatic preview and approved save

**Files:** Create `scenecheck/preview.py`, `scenecheck/preview_worker.py`, `tests/blender/test_preview_copy.py`, `tests/integration/test_preview_failure.py`; modify `scenecheck/panel.py`, `scenecheck/mcp_server.py`.

**Interfaces:** Produce `preview_variations(plans: list[EditPlan], frames: list[int], budget: PreviewBudget) -> PreviewRun` and `save_approved_copy(run_id: str, grant: SaveGrant) -> str`. Each preview saves the open scene with Blender's copy option to a unique temporary `.blend`, applies one plan in a child Blender process, renders only selected frames, and records file hashes and timing. Expose cancel and progress tools.

- [ ] **Step 1: Write failing tests.** Assert two plans plus original yield three separate previews, three frames each by default, unique paths, source file hash and active Blender filepath unchanged, and a denied save grant creates no output. Simulate child-process timeout and stale image; assert failure and cleanup status.
- [ ] **Step 2: Run the Blender preview and integration tests.** Expected: missing preview interface.
- [ ] **Step 3: Implement copy, worker, timeout, cancellation, manifest and final-save flow.** Pass JSON data to a fixed worker script; never interpolate plans into Python code. Include before/after evidence in result.
- [ ] **Step 4: Rerun tests and manually preview three frames of a synthetic animated scene.** Expected: pass, source unchanged, failed renders not reported as successes.
- [ ] **Step 5: Commit Task 4 files.** Suggested message: `feat: preview scene repairs on isolated copies`.

### Task 5: Reference and art-direction assistant workflow

**Files:** Create `scenecheck/reference.py`, `scenecheck/directions.py`, `tests/unit/test_reference.py`, `tests/unit/test_directions.py`, `tests/integration/test_assistant_flow.py`; modify `scenecheck/mcp_server.py`, `scenecheck/panel.py`, `README.md`.

**Interfaces:** Produce `sample_reference(path: Path, max_frames: int) -> list[ReferenceFrame]` with source timecodes for video and one frame at time zero for images; `validate_directions(raw: dict) -> list[ArtDirection]`; MCP prompt `explore_scene` instructs the connected assistant to audit, propose 2-3 grounded directions, submit two edit plans to `preview_variations`, and summarize before/after evidence. `compare_reference` supplies reference frames and scene previews with distinct time bases for assistant shot mapping.

- [ ] **Step 1: Write failing tests.** A short reference clip returns ordered timestamped frames within the budget; an image returns one frame at time zero; an 8-second reference and 10-second scene remain distinct. Direction validation rejects a proposal without scene evidence or one that claims a missing asset was fixed by lighting. Scripted assistant flow calls preview automatically after producing plans; local-only mode does not call hosted tools.
- [ ] **Step 2: Run `python -m pytest tests/unit/test_reference.py tests/unit/test_directions.py tests/integration/test_assistant_flow.py -v`.** Expected: missing interfaces.
- [ ] **Step 3: Implement bounded FFmpeg extraction, schemas, MCP prompt and visual-result delivery.** Check FFmpeg availability and fail with actionable setup guidance. Keep model-generated judgments labeled `visual`, not `measured`.
- [ ] **Step 4: Rerun tests, then use Busyfox as a local manual check.** Expect source/reference durations of 10 and about 8 seconds, preview variations on copies, and no source modification.
- [ ] **Step 5: Commit Task 5 files.** Suggested message: `feat: guide reference review and art direction`.

## Milestone exit

A coding assistant can inspect and compare an open scene, produce two temporary art-direction variations with preview frames, and save an approved bounded repair as a new file. Asset sourcing/generation, full evaluation corpus and public-release packaging follow in the final plan.
