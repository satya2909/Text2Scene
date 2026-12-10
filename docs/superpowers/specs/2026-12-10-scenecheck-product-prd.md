# SceneCheck product PRD

Date: 2026-12-10
Status: Approved for implementation planning on 2026-12-10
Working name: SceneCheck

## Intent

Turn Text2Scene into a Blender extension that helps a creator and a coding assistant inspect an existing scene, identify what prevents it from meeting a brief or reference, propose a more coherent artistic direction when no reference exists, preview possible improvements, and verify any approved repair. The first audience is people directing Blender through a coding assistant. The Blender extension and its local MCP companion are both part of the first release.

The motivating case is `E:\busyfox_blender\busyfox_dive.blend`: an animated 240-frame scene with 527 meshes. Its intended result was a close recreation of `reference\dive.mp4`. The current output differs substantially in composition, environment, action and style. Early shots are obscured by clouds and effects; the saved PNG sequence ends with an empty frame 107, although a separate complete MP4 exists. The product must distinguish scene problems, artistic mismatches, and render-artifact problems.

## Users and jobs

Primary user: a Blender creator who asks a compatible coding assistant to evaluate and improve the scene currently open in Blender.

Jobs:

1. Tell me what is in this scene, what is visibly wrong, and what evidence supports each finding.
2. Compare an animated scene with a text brief and, optionally, an image or video reference.
3. Without a reference, propose distinct artistic directions grounded in existing content and automatically show preview variations.
4. Let me choose a direction or repair, including sourcing or generating missing 3D assets, apply it to a copy, and prove whether the result improved.

## Approaches considered

| Approach | Benefit | Cost or weakness | Decision |
| --- | --- | --- | --- |
| Written art directions only | Fast and cheap | Hard to judge before edits | Rejected for first release |
| Art directions with automatic preview variations on temporary copies | Concrete choices, reversible exploration | Requires preview budgeting and reliable comparison | **Selected** |
| Autonomous full redesign | Least manual effort | Can change intent, is expensive, and cannot guarantee reference fidelity | Deferred |

For distribution, a Blender extension alone would not serve the primary coding-assistant audience, while an MCP server alone would leave creators with little in-Blender review. The selected product has one shared inspection/repair contract, an extension panel, and a local MCP bridge.

## Modes

| Input | Expected output |
| --- | --- |
| Open `.blend` only | Objective scene and render-health audit, plus 2-3 proposed artistic directions with automatic low-cost preview variations. Subjective suggestions are labeled as such. |
| Open `.blend` + text brief | Audit and brief-specific checks, such as subject visibility, requested relationships, action and timing. |
| Open `.blend` + brief and/or reference media | Shot-level comparison against the supplied target, with explicit gaps in composition, timing, content, color and action. |

Reference fidelity is the goal when a reference is provided. The system must not claim that a lighting or camera change solves a gap caused by missing assets or insufficient scene detail.

## User flow

1. User opens a `.blend` file in Blender, connects a compatible coding assistant, and requests `audit`, `compare`, or `explore directions`. The extension never silently replaces the user's current file.
2. Extension builds a scene inventory: scene/version, collections, objects, cameras, lights, materials, animation, external assets and render configuration. It inspects a bounded selection of timeline frames and records why each was selected.
3. Extension produces low-cost preview frames. The assistant interprets visual evidence and the brief/reference. Objective measurements and model judgments remain separate in the report.
4. Assistant returns a ranked findings report. Each finding has category, severity, confidence, object/shot/frame identifiers, evidence, impact, and a proposed action. Unknowns are explicit.
5. In no-reference mode, assistant proposes 2-3 distinct art directions. Each specifies focal subject, shot plan, mood, palette, lighting, timing, required scene changes, asset gaps and estimated effort. It automatically creates bounded preview variations on temporary copies and recommends one with reasons.
6. When an improvement needs new content, assistant searches configured asset sources first, or generates a targeted asset through a configured provider. It records source, license or usage terms, generation prompt, provider, cost and file provenance. It checks geometry, scale, orientation, materials and fit before using the asset in a temporary scene copy.
7. User chooses a direction or proposed repair. Before changing the working scene, the assistant shows the exact edit plan, selected assets and any provider costs. The selected edits run on a copy and produce before/after previews. The user reviews the result and decides whether to keep it.
8. Extension reruns relevant checks and reports improvements, regressions, unresolved issues and the saved copy location.

## First-release capabilities

### Inspection and evidence

- Inspect an arbitrary open `.blend` file without requiring it to originate from Text2Scene. Static and animated scenes are supported for inspection.
- Report camera-space bounding boxes for named or selected subjects across sampled frames. Account for child effects separately from subject geometry.
- Detect missing external assets, invalid or empty outputs, missing frame ranges, unusable camera or render settings, and obvious scene-structure anomalies.
- Produce timeline contact sheets and per-shot evidence with timecode and source-file provenance. Check actual render artifacts separately from scene data.
- Compare reference and output at corresponding semantic shots rather than matching frames only by timestamp; report timing differences.

### Creative direction and preview

- Propose directions from scene evidence and any user brief; do not invent a required story as a measured fact.
- Generate previews automatically in isolated temporary copies. Default budget proposal: two variations plus the original, three representative frames per variation, with configurable resolution/sample/time limits and cancellation.
- Preview operations can adjust bounded camera, lighting, material, visibility, effect intensity and animation timing parameters. Preview failure must not affect the source file.
- Show visual changes beside the original with a concise explanation of what changed and what remains unresolved.

### Asset sourcing and generation

- First release must support at least one searchable asset source and one asset generation provider through replaceable adapters. Availability is shown before an operation starts. The architecture must not assume that every user has an API key or paid credits.
- Search and rank candidate assets against the brief, reference, scene scale, geometry, style and license or usage constraints. State why a candidate was selected. Generated assets follow a targeted specification rather than a whole-scene free-form prompt.
- Default eligibility: source assets need clear terms permitting the user's intended use and inclusion in a saved `.blend`; when intended use is not specified, prefer assets explicitly marked for commercial use and redistribution with any attribution requirements recorded. Unknown or incompatible terms block automatic selection and require a user decision. This is a product filter, not a legal determination.
- Import selected assets into a temporary scene copy, normalize transform/orientation when required, and check geometry, materials, texture links, file size and render compatibility. Keep each imported asset in an identifiable collection with provenance metadata.
- Bound asset count, provider spend, network transfer, polygon count and preview time per run. Display any external-provider action and its expected cost before it starts. Failed or unsuitable assets do not enter the source scene.
- Compare the scene before and after asset placement. A generated or sourced model is not counted as a successful repair merely because it imported; it must improve the targeted shot or brief check.

### Repair and verification

- Expose narrow, typed actions for reading scene facts and applying bounded edits. No general arbitrary-Python tool is part of the normal SceneCheck interface.
- Minimum v1 edit set: camera transform, target and lens; light transform, energy and color; object transform and render visibility; material base color, roughness and emission strength; keyframe time shifts for selected objects; placement of sourced or generated assets. Edits to mesh topology, rigging, simulations and arbitrary shader graphs are unsupported in v1.
- Require an explicit user choice before promoting a preview plan to a saved repaired copy. Preserve the original `.blend` file.
- Recheck the relevant frames after every promoted repair. Report regressions as well as improvements.
- When a gap requires new models, source or generate targeted assets as above. Complex animation and wholesale scene rebuilding remain separate planned tasks, with explicit limits on what a single repair run can accomplish.

## Product boundaries and anti-goals

- No promise of one-click photorealistic recreation or reconstruction of arbitrary reference videos. Sourcing or generating missing assets is required, but full shot fidelity also depends on composition, animation, lighting and integration.
- No silent changes to the user's open scene or source file.
- No single opaque 'quality score' presented as an objective measure of art.
- No requirement for every Blender material, modifier, simulator or renderer to be editable in v1. Unsupported checks and edits are named explicitly.
- No always-on cloud service. Scene inspection, deterministic checks and local preview rendering work without an API key. When a connected assistant is hosted, local-only mode does not send scene facts, previews or references to that assistant; it offers a reduced Blender-panel audit and local previews. Reference comparison and AI art-direction proposals require a permitted hosted assistant or a separately configured on-device model. The extension itself does not require a separate API key for local checks.

## Architecture and release constraints

- Blender extension runs inspection and bounded edits in Blender; local MCP server exposes the same typed operations to coding assistants. A versioned JSON contract connects them.
- Initial validated environment: the user's Blender 5.3.1 on Windows. Broader version and OS compatibility is a release qualification task, not an assumed claim.
- Communication is local by default. Explicit user action is required to send scene facts, previews or reference media to a hosted assistant or to request an externally generated asset. Credentials are not stored in scene files, logs or source control. Search result usage terms and provider costs are visible before selection.
- Proposed authorization flow: the user selects local-only or hosted visual analysis for each run. The choice covers only that run and lists the media to be transmitted. Preview variation edits on temporary copies run automatically within the displayed budget. Saving a repaired copy requires one final approval of the exact edit plan, destination and asset provenance. Any paid asset-provider request needs its own cost approval before submission.
- Long operations show progress and can be cancelled. Preview directories have unique run IDs, bounded storage and cleanup rules; a chosen result is saved to an explicit destination.
- A failed render or tool call is a failure with diagnostics, never a success-shaped message. Reports identify which scene revision and render files were inspected.
- Distribution target is an installable Blender extension plus a separately installable/configurable MCP companion. Publication-channel eligibility and packaging checks are part of release work.

## Existing repository disposition

| Existing part | Decision |
| --- | --- |
| JSON scene-plan idea | Keep as inspiration for typed briefs, findings and edit plans; replace loose dictionaries with validated schemas. |
| Headless Blender runner | Keep the concept; rebuild with timeouts, unique paths, failure reporting and safe preview copies. |
| Script generator | Retain only as a legacy demo or a source of small utilities; it is not the repair engine. |
| Random scene expansion | Remove from the active product path; it alters explicit positions. |
| Substring validation agent | Replace with structural, timeline and visual checks. |
| LangChain tool wrappers and duplicate planning/codegen paths | Remove from the active path in favor of one orchestrated workflow and a stable tool contract. |
| Export agent, model download script and committed renders/logs | Archive or remove after checking provenance; replace ad hoc download logic with provenance-aware asset adapters. |

## Open product decisions

The builder may select UI layout, precise tool names, internal Python package structure, asset-provider adapter details and preview rendering defaults after measuring performance. Before public release, the team must confirm supported Blender versions/platforms, media privacy wording and distribution channel. The authorization flow above was included in the approved PRD.

Evaluation gates and test fixtures are specified in the companion [evaluation PRD](2026-12-10-scenecheck-evaluation-prd.md).
