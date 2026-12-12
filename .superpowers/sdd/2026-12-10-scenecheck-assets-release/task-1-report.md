# Task 1 implementation report

Base: `b681b32be439bafeb6d286e083a7c271b8c3a4da` on `codex/scenecheck-build`.

## Scope

Added typed search contracts, explicit eligibility states, a replaceable provider protocol, a bounded Poly Haven model search adapter, and an MCP `search_assets` tool. The MCP result carries source URL, CC0 usage terms, asset attribution requirement, format state, ranking reason, and visible `Powered by Poly Haven` API credit. Search requests send `SceneCheck/0.1 (Text2Scene asset search)` as User-Agent. File format remains `unverified` until a later file metadata and import step; search fetches no file links or asset bytes. Poly Haven dimensions are converted from documented millimetres to metres for ranking. No Blender files were changed by search.

Official sources checked 2026-12-12:

- https://polyhaven.com/our-api — live API credit and unique User-Agent; CC0 asset terms are separate from API service credit.
- https://github.com/Poly-Haven/Public-API/blob/master/swagger.yml — `/search` ranked `results` with `slug`, `/info/{id}` metadata, model type 2, dimensions in millimetres, and query parameters.

## TDD and verification

| Command | Result |
| --- | --- |
| `python -m pytest tests/unit/test_asset_eligibility.py tests/integration/test_polyhaven_adapter.py -v` before implementation | RED: 2 collection errors, `ModuleNotFoundError: scenecheck.asset_contracts`. |
| Same focused command after initial implementation | GREEN: 5 passed. |
| `python -m pytest tests/unit/test_asset_eligibility.py::test_dimensions_break_ties_when_known -q` before scale ranking | RED: 1 failed, far sized candidate ranked first. |
| Focused command after final change | GREEN: 7 passed. |
| `python -m pytest tests/unit tests/integration -q` before updating existing MCP tool-list expectation | 1 failed, 98 passed; `test_bridge` expected the prior tool set. |
| `python -m pytest tests/unit tests/integration -q` after updating expectation, before final scale change | 100 passed in 53.19s. |
| `python -m pytest tests/unit tests/integration -q` after final scale change | 101 passed in 52.90s. |
| `python -m pytest tests/blender -q` | No tests collected; Blender scripts are run directly below. |
| `$blender='C:\Program Files\Blender Foundation\Blender 5.3\blender.exe'; $tests=@('test_inventory.py','test_audit.py','test_visibility.py','test_edit_actions.py','test_preview_copy.py','test_panel.py','test_save_verification.py'); foreach($test in $tests){ Write-Output "RUN $test"; & $blender --background --factory-startup --disable-autoexec --python-exit-code 1 --python "tests/blender/$test"; if($LASTEXITCODE -ne 0){ exit $LASTEXITCODE }}` | Exit 0; all seven Blender 5.3.1 scripts passed, including source preservation and save verification. |
| `python -c "from scenecheck.asset_contracts import AssetSpec; from scenecheck.providers.polyhaven import search_assets; x=search_assets(AssetSpec('mossy rock','realistic',(1,1,1),None),2); print([(a.asset_id,a.eligibility,a.format,a.source_url) for a in x])"` | First restricted attempt failed at DNS resolution (`getaddrinfo failed`), before any response. Authorized read-only retry outside restricted networking returned `rock_face_02` and `rock_moss_set_01`, both `eligible`, format `unverified`, each with a Poly Haven source URL. No asset download. |

The host pytest process also printed an existing `pyreadline3` shutdown exception after its passing summary; it did not alter the test result.

## Self-review

- Missing/unknown terms and limited-use terms never auto-select. Unknown intended use is visible as `unresolved_use` for restrictive terms; CC0 remains eligible regardless of intended use.
- Search is bounded to 20 results and metadata reads are limited to returned slugs. It does not call `/files` or a download host.
- Poly Haven metadata itself has no file-format list. Reporting `unverified` avoids guessing `.glb` or `.blend` support before file validation.
- The MCP tool exposes API credit separately from the asset attribution field. The Blender panel does not display live search results in Task 1; that UI belongs to later integration.
- Legacy edits in `agents/render_agent.py`, `core/llm_interface.py`, `core/script_generator.py`, and untracked caches were preserved.

## Review fixes (2026-12-12)

Addressed all three findings in `task-1-review.md`:

1. The Blender sidebar renders `Powered by Poly Haven` next to the one-search authorization control. Its confirmation dialog repeats the credit and states that the subject query will go to Poly Haven. The MCP payload retains the credit and distinguishes it from CC0 asset attribution.
2. The Blender operator approves one normalized subject in the active scene/run. The MCP tool must consume that exact query through the Blender bridge before contacting the provider. A mismatch, absent grant, expired run, or second use fails `consent_required`; a local-only run can permit this one separate provider action. No scene data or media is sent.
3. `AssetRights` carries provider-verified commercial, redistribution and attribution properties. Unknown rights stay ineligible; non-CC0 terms can qualify when those properties and displayed attribution are clear. The Poly Haven adapter supplies structured CC0 rights only for published models.

| Command | Result |
| --- | --- |
| `python -m pytest tests/unit/test_asset_eligibility.py tests/integration/test_polyhaven_adapter.py -v` | 9 passed in 1.16s. |
| `python -m pytest tests/integration/test_bridge.py tests/integration/test_hosted_gate.py -q` | 4 passed in 50.69s. |
| `& 'C:\Program Files\Blender Foundation\Blender 5.3\blender.exe' --background --factory-startup --disable-autoexec --python-exit-code 1 --python tests/blender/test_panel.py` | Exit 0; `SceneCheck panel and operators passed (saved and unsaved scenes)` on Blender 5.3.1. |
| `python -m pytest tests/unit tests/integration -q` | 103 passed in 53.74s. |

Self-review: the provider request is now downstream of a Blender-side one-use grant. The panel test invokes its draw method with a recording layout and asserts the credit is actually rendered with the search control. Bridge integration tests assert a subject mismatch cannot consume the grant and a matching request consumes it once. The MCP denial test proves provider search is not invoked after a consent failure. Source `.blend` files and legacy edits were not changed.

## Scoped re-review fix (2026-12-12)

For rights that prohibit commercial use, free-text `intended_use` cannot prove compatibility. Explicitly commercial text is `incompatible_terms`; all other text, including `advertisement`, `personal project`, and `non-commercial film`, stays `unresolved_use` and cannot auto-select. This is conservative until a structured use classification exists.

| Command | Result |
| --- | --- |
| `python -m pytest tests/unit/test_asset_eligibility.py::test_restricted_rights_need_confirmed_use_classification -q` before fix | RED: 1 failed; `advertisement` incorrectly returned `eligible`. |
| `python -m pytest tests/unit/test_asset_eligibility.py tests/integration/test_polyhaven_adapter.py -q` | 10 passed in 1.10s. |
| `python -m pytest tests/unit tests/integration -q` | 104 passed in 58.39s. |

The existing `pyreadline3` shutdown exception appeared after the passing summaries. No Blender UI or asset-download path changed in this scoped fix.
