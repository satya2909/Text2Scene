# Task 5 implementation report

Base: `d02acf06be72f07e08aff269a4c1805f963daf93` on `codex/scenecheck-build`.

## Changes

- `scenecheck/reference.py`: FFmpeg/ffprobe availability guidance, bounded PNG extraction from image or MP4, actual source-frame timestamps, 480 px edge limit, 12-frame/24 MiB input/8 MiB frame/10-minute video limits and subprocess timeouts. Reference duration remains separate from Blender scene duration.
- `scenecheck/directions.py`: validate 2–3 grounded visual directions with two or more nonempty typed edit plans; reject unsupported schema/fields, ungrounded directions, measured AI judgments and explicit claims that lighting fixes a missing asset.
- MCP companion: `explore_scene` prompt; `submit_directions` validates proposals then invokes two-plan `preview_variations` automatically; `compare_reference` reads only run-authorized media and returns separate reference/scene durations and sample timecodes. Scene preview media still requires Blender-side review and sharing.
- Panel: explain reference selection in hosted consent; hide stale local reports during a hosted run; keep End Run available after scene switch. README documents companion setup, local-only behavior, reference review, preview and save approval.
- Updated bridge tool inventory assertion for the new MCP surface.

## RED/GREEN and suites

| Command | Result |
| --- | --- |
| `python -m pytest tests/unit/test_reference.py tests/unit/test_directions.py tests/integration/test_assistant_flow.py -v` (RED) | 3 collection errors: `scenecheck.reference` and `scenecheck.directions` missing. |
| Same focused command (GREEN) | 12 passed. |
| `python -m pytest tests/unit tests/integration -q` (first run) | 89 passed, 1 failed: old bridge test expected the pre-Task-5 tool set. Updated the inventory assertion and added prompt assertion. |
| `python -m pytest tests/unit tests/integration -q` (final) | 90 passed. A `pyreadline3` shutdown warning appeared after pytest exited 0. |
| `$blender='C:\Program Files\Blender Foundation\Blender 5.3\blender.exe'; $tests=@('test_inventory.py','test_audit.py','test_visibility.py','test_edit_actions.py','test_preview_copy.py','test_panel.py'); foreach($test in $tests){ & $blender --background --factory-startup --disable-autoexec --python-exit-code 1 --python "tests/blender/$test"; if($LASTEXITCODE -ne 0){ exit $LASTEXITCODE }}` | All six scripts passed; existing preview test created three copies and nine PNGs. |

## Busyfox local acceptance

- `Get-FileHash 'E:\busyfox_blender\busyfox_dive.blend' -Algorithm SHA256` before and after: `3B3A2DBCFCA692934F1BB84E2F284E1F297041D658B836B833A0E09BA12A4E0F` both times.
- `ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1 'E:\busyfox_blender\reference\dive.mp4'`: `8.041667` seconds. Background Blender read of source reported frames 1–240 at 24 fps, or 10.0 seconds.
- Background Blender preview with 160 px, one sample and one frame: three variations completed on temporary copies (original, Clouds hidden, HazeCard hidden). Temporary artifacts were discarded. The source and reference were not transmitted.
- Earlier trial plans targeting Camera lens and Sun energy were rejected because those properties are animated. A trial object edit for FoxGlow was rejected because light objects do not support object edits. These are correct typed-edit guardrails, not preview corruption.

## Limits and concerns

- Assistant art-direction quality and semantic shot mapping require human visual review; these are labeled `visual`. The automatic tests check schema, consent and flow, not artistic merit.
- `compare_reference` can return only previously approved reference media and previously shared scene PNGs. It does not automatically share preview frames; Blender review remains a separate user action.
- FFmpeg samples the closest probed source frames and uses bounded decoding. Complex or malformed videos can fail with an explicit error.
- Asset sourcing and placement remain outside this milestone. An asset gap is reported as unresolved by a lighting or camera preview.

## Fix round 1 — MCP images and distinct previews

Base: `24947dc0ac59b480bce3cb5d32b2dc702c1b0e1e`.

- The pinned `mcp==1.9.1` FastMCP converts its `Image` wrapper to `ImageContent`. `get_media` now returns an image content item for approved image media; `compare_reference` returns one metadata text item followed by reference and scene image content items. Metadata uses `content_index` to bind each timecode to its image. Approved MP4 delivery remains encoded text because MCP has no video content type in this SDK.
- The first two directions now require different validated typed edit plans. Identical plans are rejected with guidance to change a supported edit value or target before any preview request reaches Blender.
- `explore_scene` now asks for reviewed and shared scene frames before reference comparison. The FFprobe/FFmpeg `capture_output` memory-bound minor remains deferred.

| Command | Result |
| --- | --- |
| `python -m pytest tests/unit/test_directions.py tests/integration/test_assistant_flow.py -q` (RED) | 3 failures: duplicate plans accepted by validation, duplicate preview request sent, and direct FastMCP output lacked `ImageContent`. |
| Same command (GREEN) | 12 passed. |
| `python -m pytest tests/integration/test_hosted_gate.py tests/integration/test_bridge.py -q` | 4 passed in 108.91s. Real `ClientSession` received one `ImageContent` for Blender-approved hosted media and received `consent_required` after switching to local mode; bridge tests denied image/reference tools after revocation. |
| `python -m pytest tests/unit tests/integration -q` | 93 passed in 67.37s. |
| `python -m pytest tests/unit/test_reference.py tests/unit/test_directions.py tests/integration/test_assistant_flow.py -v` | 15 passed in 3.82s. |
| `$blender='C:\Program Files\Blender Foundation\Blender 5.3\blender.exe'; $tests=@('test_inventory.py','test_audit.py','test_visibility.py','test_edit_actions.py','test_preview_copy.py','test_panel.py'); foreach($test in $tests){ & $blender --background --factory-startup --disable-autoexec --python-exit-code 1 --python "tests/blender/$test"; if($LASTEXITCODE -ne 0){ exit $LASTEXITCODE }}` | All six scripts passed; preview copy test again made three copies and nine PNGs with preserved source hash. |

Host pytest exited 0 despite a `pyreadline3` interpreter shutdown warning. Busyfox source/media were not accessed in this fix round; the prior local acceptance remains recorded above.
