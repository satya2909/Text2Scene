# SceneCheck evaluation PRD

Date: 2026-12-10
Status: Approved for implementation planning on 2026-12-10; release thresholds remain proposed until measured

## Purpose

Prove that SceneCheck finds real problems in Blender scenes, gives useful artistic choices, sources or generates needed assets, preserves the source, and improves selected outcomes after repair. Evaluation is a product feature: every finding and repair should carry inspectable evidence.

This document supplements the [product PRD](2026-12-10-scenecheck-product-prd.md).

## Evaluation corpus

Create a versioned set of scenes and briefs, with source files stored or linked only when rights permit. Include:

1. Busyfox as a motivating animated case: `E:\busyfox_blender\busyfox_dive.blend`, its reference video, available renders, and a written statement that the desired result is close recreation. Keep these files local; do not publish or bundle them without the user's explicit decision. If the E: drive is unavailable in a future build environment, use a labeled synthetic fixture for automated gates and run a separate Busyfox acceptance check on the user's machine.
2. At least three simple scenes with deliberately seeded errors in placement, color, lighting and camera framing.
3. At least three animated scenes with seeded timing, subject visibility, occlusion or frame-output errors.
4. At least two scenes from outside Text2Scene with different naming and collection conventions.
5. At least two good scenes or shots, to measure false alarms and unnecessary edits.
6. At least two scenes with a known missing asset and annotated candidate criteria, including one search-based source task and one generation task.

Record Blender version, render settings, file hashes, ground-truth findings, expected unaffected properties, and acceptable repair ranges. Use multiple frames and viewpoints when a single view cannot establish a fact.

## Check categories and evidence

| Category | Example evidence | Ground truth method |
| --- | --- | --- |
| File/render integrity | Missing or zero-byte frame; output count versus declared range | File inspection and render logs |
| Structural health | Broken asset path, missing camera, invalid link | Blender data API |
| Subject presentation | Projected bounds, visible fraction, occlusion, shot duration | Blender measurements plus human review of rendered frames |
| Brief compliance | Object, action, relationship or time requirement | Human-labeled brief checklist and scene inspection |
| Reference fidelity | Shot mapping, composition, key events, color, content gap | Human-labeled reference comparison, assisted by visual model |
| Artistic direction | Coherence, distinctness, feasibility, preservation of core content | Blind human review of proposals and preview variations |
| Repair quality | Before/after evidence, targeted improvement, regressions | Re-run checks and human review |
| Asset acquisition | Candidate relevance, provenance, usage terms, geometry/material validity, cost | Source metadata, importer checks and human review |

Do not combine objective measurements and subjective assessments into one unexplained score. Each report should give thresholds and confidence or state that judgment is qualitative.

## Proposed acceptance gates

- **Source preservation:** zero modifications to the original `.blend` during audit and preview; all saved repairs have an explicit destination and provenance.
- **Authorization:** hosted-media analysis is limited to the media listed for the current run; paid asset calls require a separate cost approval; a repaired file is saved only after the exact plan and destination are approved.
- **Local-only behavior:** with no on-device model configured, the Blender-panel audit and previews work, and AI reference comparison/art direction are clearly unavailable; no scene facts or media are sent to a hosted assistant.
- **Artifact correctness:** detect every deliberately empty or missing output frame in the test corpus; never report a render as successful solely because a stale file exists.
- **Finding quality:** detect at least 90% of seeded objective defects, with at most one false high-severity finding per ten clean scenes. Report unsupported checks rather than assigning false certainty.
- **Subject tracking:** on annotated test shots, identify the specified subject and report camera-frame inclusion at the correct frames; attached trail/effects are not counted as subject geometry unless the brief says otherwise.
- **Repair verification:** for at least 80% of supported seeded repair tasks, improve the target check without regressing an annotated preservation condition. Failures are reported and copies remain available for inspection.
- **Asset workflow:** complete one end-to-end sourced-asset task and one generated-asset task through configured adapters; record provenance and cost, reject unsuitable or broken imports, and show a measurable or reviewer-confirmed improvement in the target preview.
- **Usage terms:** assets with missing or incompatible usage terms are not automatically selected; intended-use assumptions and attribution requirements are visible before an asset enters a saved copy.
- **Provider control:** never initiate a paid provider call without the configured spend limit and the user-visible authorization step. A provider failure cannot alter the original scene or produce a false success report.
- **Creative relevance:** in blind review of no-reference cases, at least 8 of 10 preferred direction proposals are judged grounded in the supplied scene, and two offered variations are meaningfully distinct. Treat this as a proposed threshold to recalibrate after the first corpus review.
- **Operational behavior:** all long operations can be cancelled; tool failure and Blender crash are surfaced with actionable diagnostics; preview budgets are enforced. Record actual runtime and cost before defining a public SLA.
- **Assistant interoperability:** demonstrate the same audit and repair workflow through the Blender UI and at least two compatible coding assistants using the local MCP bridge.

## Busyfox case expectations

- Report the scene as 240 frames at 24 fps and distinguish the 10-second scene/video from the approximately 8-second reference.
- Identify opening frames in which clouds/effects obscure the intended action; show frame/timecode examples rather than a blanket claim.
- Detect that the PNG sequence has an empty `dive_0107.png` and is incomplete for the declared range, while recognizing that a separate 240-frame MP4 exists.
- Separate fixes feasible with current assets (camera, effect and timing adjustments) from asset/environment gaps. Demonstrate at least one targeted asset search or generation proposal for the latter, while acknowledging that an imported asset alone does not guarantee close reference recreation.
- In no-reference mode, offer grounded artistic directions and automatically preview them on temporary copies without changing the source scene.

## Evaluation process

1. Label the corpus before running SceneCheck, including good cases and preservation constraints.
2. Run audit in no-reference, brief, and reference modes as applicable. Save machine-readable findings and preview artifacts with unique run IDs.
3. Have a reviewer judge findings and creative previews without seeing the assistant's preferred choice when feasible.
4. Select repair plans, apply them to copies, rerun checks, and compare before/after frames at matched camera and timeline positions.
5. Record failures by cause: scene parsing, subject identity, shot alignment, visual judgment, asset search/generation/import, edit action, render, or tool bridge.
6. Publish a concise release report with corpus limits, pass rates, examples, and known unsupported scene features.

## Builder decisions

The builder may choose exact test harnesses, image similarity aids, preview sampling algorithms and report formatting. Numeric thresholds are proposed product gates; revise them with the user's approval if the first labeled corpus reveals that they reward the wrong behavior.
