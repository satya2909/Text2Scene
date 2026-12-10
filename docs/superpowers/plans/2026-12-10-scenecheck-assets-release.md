# SceneCheck Assets and Release Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete the v1 asset-source and generation workflow, verify improvements with a labeled evaluation corpus, and package the Blender extension and MCP companion for release.

**Architecture:** Provider adapters run in the external companion, so network clients and API keys stay out of Blender's bundled Python. The Blender extension imports a validated asset only into a preview copy and records provenance. Evaluation runs synthetic fixtures automatically and Busyfox locally; release packaging produces an installable Blender extension and a companion package.

**Tech Stack:** Python 3.11+ companion with MCP SDK and HTTP client; Blender 5.3.1 extension/Python 3.13.13; Poly Haven search API as first source; Meshy Text to 3D API v2 as first generation provider; pytest, FFmpeg and Blender background mode. Verify provider API versions and terms immediately before implementation because they change.

**Spec:** `docs/superpowers/specs/2026-12-10-scenecheck-product-prd.md` and `docs/superpowers/specs/2026-12-10-scenecheck-evaluation-prd.md`
**Dependency:** Complete `docs/superpowers/plans/2026-12-10-scenecheck-audit-foundation.md` and `docs/superpowers/plans/2026-12-10-scenecheck-assistant-previews.md` first.

## Global Constraints

- Search and generation use replaceable adapters; no key is required for local audit. A provider action and its cost are disclosed before submission.
- Default asset filtering requires clear usage terms compatible with inclusion in the saved `.blend`; unknown or incompatible terms need user decision.
- Generated or sourced assets remain outside the original scene until the final approved copy. Provenance, terms, provider, prompt, file hash and cost are recorded.
- No remote asset or media transfer occurs in local-only mode without a separate user action. Credentials never enter scene files, logs or source control.
- Busyfox files on E: remain local and are not bundled with public tests or release artifacts.
- Preserve existing uncommitted legacy source files and do not remove them as part of this plan.

## Review Focus

1. Search returns a candidate without usage terms: candidate is not auto-selected or imported (Task 1 test).
2. A generation provider charges or submits before cost approval: request is rejected locally (Task 2 test).
3. An asset downloads but has broken textures, excessive geometry or wrong scale: import fails validation or remains a preview-only candidate (Task 3 test).
4. A generated asset imports successfully but does not improve the target shot: report says unsuccessful repair (Task 4 test).
5. The public extension package accidentally contains Busyfox media, API keys or stale renders: release gate fails (Task 5 test).

## File structure

| File | Responsibility |
| --- | --- |
| `scenecheck/asset_contracts.py` | Asset specification, candidate, rights, cost and provenance records. |
| `scenecheck/providers/base.py` | Search and generation adapter interfaces. |
| `scenecheck/providers/polyhaven.py` | First searchable source adapter. |
| `scenecheck/providers/meshy.py` | First targeted text-to-3D generation adapter. |
| `scenecheck/asset_transfer.py` | Bounded authenticated download and integrity checks. |
| `scenecheck/asset_import.py` | Blender import, normalization, scene-fit validation and provenance collection. |
| `scenecheck/evaluation.py` | Corpus runner and categorized result metrics. |
| `tests/fixtures/`, `tests/unit/`, `tests/blender/`, `tests/integration/` | Synthetic data, provider mocks, import and end-to-end tests. |
| `README.md`, `docs/scenecheck-install.md`, `docs/scenecheck-privacy.md` | Installation, usage, privacy and release limits. |

## Tasks

### Task 1: Searchable asset source and eligibility

**Files:** Create `scenecheck/asset_contracts.py`, `scenecheck/providers/base.py`, `scenecheck/providers/polyhaven.py`, `tests/unit/test_asset_eligibility.py`, `tests/integration/test_polyhaven_adapter.py`; modify `scenecheck/mcp_server.py`.

**Interfaces:** Produce `AssetSpec(subject: str, style: str, target_dimensions: tuple[float,float,float], intended_use: str | None)`, `AssetCandidate`, `eligible(candidate: AssetCandidate, intended_use: str | None) -> bool`, and `search_assets(spec: AssetSpec, limit: int) -> list[AssetCandidate]`. MCP exposes `search_assets` and returns source URL, usage terms, attribution requirements, format and reason for ranking. Poly Haven is the first adapter; show its required API credit in the UI when live results are used.

- [ ] **Step 1: Write failing tests.** A candidate with clear compatible terms ranks above a style-mismatched candidate; missing terms are ineligible; unknown usage returns a visible unresolved state. Mock the Poly Haven HTTP response and assert bounded result count, metadata and no asset download during search.
- [ ] **Step 2: Run `python -m pytest tests/unit/test_asset_eligibility.py tests/integration/test_polyhaven_adapter.py -v`.** Expected: missing interfaces.
- [ ] **Step 3: Implement contracts, eligibility and Poly Haven adapter.** Use current official API documentation and rate/credit requirements; do not hard-code assumptions from old API samples.
- [ ] **Step 4: Rerun tests; perform one live read-only search as a smoke check.** Expected: valid candidates with provenance, no Blender changes.
- [ ] **Step 5: Commit Task 1 files.** Suggested message: `feat: search eligible scene assets`.

### Task 2: Targeted generated asset with explicit cost approval

**Files:** Create `scenecheck/providers/meshy.py`, `scenecheck/asset_transfer.py`, `tests/unit/test_generation_approval.py`, `tests/integration/test_meshy_adapter.py`; modify `scenecheck/consent.py`, `scenecheck/mcp_server.py`.

**Interfaces:** Produce `estimate_generation(spec: AssetSpec) -> CostEstimate` with amount and unit, `approve_generation(run_id: str, spec_digest: str, max_cost: float, unit: str) -> GenerationGrant` from a Blender-side user action, `submit_generation(spec: AssetSpec, grant: GenerationGrant) -> GenerationJob`, `poll_generation(job_id: str) -> GenerationStatus`, `download_generation(job_id: str, directory: Path) -> AssetFile`. Expose status and cancellation; never return credential values. Use Meshy API v2 as the first provider, with provider model name/configuration isolated in its adapter.

- [ ] **Step 1: Write failing tests.** No grant, changed spec digest, expired grant or estimate exceeding max cost prevents network submission; one valid grant submits once. Mock pending, success, failed and timeout responses; assert no secret appears in report JSON or logs.
- [ ] **Step 2: Run `python -m pytest tests/unit/test_generation_approval.py tests/integration/test_meshy_adapter.py -v`.** Expected: missing interfaces.
- [ ] **Step 3: Implement estimate, Blender-side approval and provider task lifecycle.** Keep key in companion environment or secure local settings; report any actual charge separately from estimate. Use current official Meshy API documentation at implementation time.
- [ ] **Step 4: Rerun tests.** A paid live smoke task is allowed only with user-provided credentials and approval; mocked integration is the default CI gate.
- [ ] **Step 5: Commit Task 2 files.** Suggested message: `feat: generate targeted assets with cost control`.

### Task 3: Safe asset import into a preview copy

**Files:** Create `scenecheck/asset_import.py`, `tests/blender/test_asset_import.py`, `tests/unit/test_asset_transfer.py`; modify `scenecheck/edit_actions.py`, `scenecheck/preview_worker.py`.

**Interfaces:** Produce `validate_asset_file(path: Path, limits: AssetLimits) -> AssetValidation`, `import_asset(scene: bpy.types.Scene, asset: AssetFile, spec: AssetSpec) -> ImportedAsset`, and `place_asset(scene: bpy.types.Scene, imported: ImportedAsset, transform: Transform) -> EditResult`. Initially support `.glb`/`.gltf`; keep imported objects in a named provenance collection. Reject unsupported formats, missing textures, non-finite bounds, configured size/polygon-limit violations and file paths outside the run directory.

- [ ] **Step 1: Write failing tests.** Valid small GLB imports into a copied scene with metadata; invalid path, unsupported extension, missing texture and excessive polygon-count fixtures fail with a reason. Confirm original scene hash is unchanged and rejected assets are absent from the saved copy.
- [ ] **Step 2: Run `python -m pytest tests/unit/test_asset_transfer.py -v` and the Blender import test.** Expected: missing interfaces.
- [ ] **Step 3: Implement bounded transfer and Blender import/placement.** Normalize scale and orientation only by explicit plan values; record original and final transforms. No downloaded script or executable content is run.
- [ ] **Step 4: Rerun tests and inspect a rendered preview.** Expected: successful asset is visible and labeled; rejected asset leaves no scene change.
- [ ] **Step 5: Commit Task 3 files.** Suggested message: `feat: validate and place scene assets`.

### Task 4: Evaluation corpus and improvement checks

**Files:** Create `scenecheck/evaluation.py`, synthetic fixture scripts under `tests/fixtures/`, `tests/integration/test_release_gates.py`; modify `scenecheck/preview.py`, `scenecheck/audit.py`.

**Interfaces:** Produce `evaluate_case(case: EvaluationCase) -> CaseResult` and `summarize_cases(results: list[CaseResult]) -> EvaluationSummary`. Track detection, false alarms, subject framing, repair improvement, preservation, provider-control and creative-review results separately; do not collapse them into one art score.

- [ ] **Step 1: Write failing release-gate tests.** Include at least three seeded simple scenes, three animated, two third-party-style, two good scenes, and two missing-asset cases. Assert empty frame detection, bounded subject sampling, original preservation and that an imported asset without target improvement is not a success. Add Busyfox as a local-only, optional acceptance path.
- [ ] **Step 2: Run `python -m pytest tests/integration/test_release_gates.py -v`.** Expected: missing evaluator or failing metrics.
- [ ] **Step 3: Implement corpus runner, evidence manifests and metric summary.** Record explicit unsupported cases and separate human-review judgments. Use the evaluation PRD's proposed thresholds as gates once the corpus is labeled.
- [ ] **Step 4: Rerun release-gate tests and a local Busyfox acceptance pass.** Expected: documented outcomes for reference and no-reference modes, including correct 240-frame scene/8-second reference distinction, empty frame 107, and at least one targeted asset proposal.
- [ ] **Step 5: Commit Task 4 files.** Suggested message: `test: evaluate SceneCheck against labeled scenes`.

### Task 5: Package, document and qualify the release

**Files:** Create `docs/scenecheck-install.md`, `docs/scenecheck-privacy.md`, `tests/integration/test_package_contents.py`; modify `README.md`, `pyproject.toml`, `scenecheck/blender_manifest.toml`, `.gitignore`.

**Interfaces:** Produce a Blender extension `.zip`, a separately installable MCP companion, a compatibility matrix, sample assistant configuration, versioned release notes and a test report. Old Text2Scene source remains available as a legacy demo until its user's uncommitted changes are resolved; new entry points use SceneCheck only.

- [ ] **Step 1: Write failing package tests.** Assert release archive contains manifest and addon entry point, imports without provider SDKs inside Blender, excludes Busyfox files, keys, caches, logs and generated renders, and records the supported Blender version.
- [ ] **Step 2: Run `python -m pytest tests/integration/test_package_contents.py -v`.** Expected: packaging failures.
- [ ] **Step 3: Build the extension and companion package; write installation, consent, provider-cost and limitations documentation.** On the initial Windows target, run `& 'C:\Program Files\Blender Foundation\Blender 5.3\blender.exe' --command extension build --source-dir scenecheck --output-dir dist` and `python -m pip wheel . --wheel-dir dist`. Expose the companion as a console script in `pyproject.toml`. Add only new-generated-output patterns to `.gitignore`; avoid deleting legacy tracked artifacts in this task.
- [ ] **Step 4: Rerun all unit, Blender and integration tests.** Install the produced extension in a clean Blender profile; verify the complete workflow through the Blender UI and two compatible coding assistants. Record actual runtime, provider cost and acceptance results before claiming release readiness.
- [ ] **Step 5: Commit Task 5 files.** Suggested message: `chore: package SceneCheck extension and companion`.

## Milestone exit

The asset search and generation paths, safe import, evaluation report and installable artifacts are complete. Public publication is a separate final action after release evidence and the user's decision on distribution channel.

## Provider references to verify during execution

- Poly Haven API and terms: https://polyhaven.com/our-api and https://github.com/Poly-Haven/Public-API
- Meshy Text to 3D API v2: https://docs.meshy.ai/en/api/v2/text-to-3d
- Blender extension packaging: https://developer.blender.org/docs/handbook/extensions/addon_dev_setup/
