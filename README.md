# SceneCheck for Blender

SceneCheck audits open Blender scenes, creates isolated preview variations and verifies approved saved copies. The initial target is Blender 5.3.1 on Windows. See the [installation and compatibility guide](docs/scenecheck-install.md), [privacy and consent guide](docs/scenecheck-privacy.md), [0.1.0 release notes](docs/scenecheck-release-notes.md) and local release test report in `.superpowers/sdd/2026-12-10-scenecheck-assets-release/task-5-report.md`.

## Install

From the repository root, build the Blender extension ZIP. Adjust the Blender executable path for your installation.

```powershell
New-Item -ItemType Directory -Force dist | Out-Null
& 'C:\Program Files\Blender Foundation\Blender 5.3\blender.exe' --command extension build --source-dir scenecheck --output-dir dist
python -m pip wheel . --wheel-dir dist --no-build-isolation --no-deps
```

In Blender, open **Edit → Preferences → Get Extensions**, choose **Install from Disk** from the menu, and select `dist/scenecheck-0.1.0.zip`. Install the separately built wheel into the Python environment that runs the MCP companion. Its `scenecheck-mcp` console script connects using the port and token copied from Blender.

## Run a local audit

1. In the 3D Viewport, press **N** and open the **SceneCheck** tab. Choose **Run Local Audit**.
2. For camera framing, select the subject's geometry in the viewport and enable **Check Selected Geometry**. You can adjust the maximum number of sampled frames. Framing runs synchronously and can take several seconds per frame. Keep the sample limit small for an interactive audit.
3. To check render artifacts, optionally select a **Render Output Directory**. SceneCheck checks the PNG sequence declared in Blender's render settings and looks for MP4 files in the selected folder. For an unsaved file with a relative PNG output path, the selected directory is the base for that path.
4. Review the sampled frames, findings, and check coverage in the sidebar. Choose **Export Report** and select a new `.json` file to save the full report, including framing evidence, frame selection reasons and source provenance. The latest report is held in memory and cleared when you open another file or disable the extension.

The local audit requires no API key and sends no data to external services. It checks for missing cameras or dependencies, measures the selected geometry's camera-space bounds, and checks expected PNGs for missing, empty or structurally invalid files. Physical occlusion, PNG pixel decoding and MP4 integrity are unknown.

## Assistant exploration and reference review

Install the companion with `python -m pip install dist/scenecheck-0.1.0-py3-none-any.whl`. Start Blender and choose **Copy MCP Connection Setup** in the SceneCheck sidebar. This copies a JSON MCP server entry with `scenecheck-mcp`, the current loopback port, and a session token. Paste it into your MCP client's server configuration. Keep the token private; it is generated again when Blender restarts. The button copies it only when clicked, and SceneCheck does not save it in the `.blend` or reports. The bridge binds to loopback only. In the SceneCheck sidebar, choose **Allow Hosted Analysis** for each run; the dialog lists the scene data and selected media that may leave the device. Select the reference image or MP4 there before starting the assistant. Each selected file is limited to 8 MiB. End Run revokes that access, including after switching scenes.

Use the `explore_scene` MCP prompt. It guides the assistant through one audit, 2–3 evidence-grounded art directions, and two typed preview plans. Submitting directions automatically starts two temporary variations plus the original. Each variation has at most three representative frames. Preview edits are limited to the supported camera, light, object, material and timing actions; an asset gap remains unresolved until a suitable asset is placed and verified. The assistant's artistic judgments are labeled `visual` and remain separate from measured audit findings.

For reference review, install FFmpeg and ffprobe on `PATH`. `compare_reference` samples up to three scaled reference frames after Blender grants access to that file. Scene preview frames must be reviewed and explicitly shared in the sidebar before the assistant can fetch them. The result preserves the reference duration and the scene frame range/fps separately; the assistant maps corresponding shots by visible content, not matching frame numbers. If hosted analysis is not enabled, the local audit and **Preview Camera Lenses Locally** remain usable in Blender without sending scene facts or media to the MCP companion.

Preview copies remain temporary until you review an exact edit plan and choose a new `.blend` destination in Blender. Saving is a separate approval. SceneCheck verifies the selected subject's camera framing and structural findings in a cancellable background job, showing its current phase in the sidebar. It reports improved, regressed, unknown, and unchanged findings. Visual quality and render artifacts still need review. The original scene file is not replaced.

## Blender-AI-tool
🧠 Text-to-3D Scene Generator with Agentic AI

This project demonstrates an Agentic AI system that generates 3D Blender scenes directly from natural language prompts.
It uses LangChain, Gemini API, and Blender to interpret text, plan a scene, expand complexity, generate a Blender script, validate it, and render the final output.

🚀 Features

Natural Language to 3D: Input text prompts like "A red cube on a green plane with a sun light".

Planning Agent: Uses an LLM to convert user prompts into a structured scene plan (JSON).

Scene Expansion Agent: Expands simple prompts into richer, more complex 3D layouts.

Script Generator: Converts scene plan into executable Blender Python scripts.

Validation Agent: Ensures generated script matches the plan.

Render Agent: Runs Blender headlessly to render .png outputs.

Modular Architecture: Easy to add new shapes, materials, or even physics simulations.
