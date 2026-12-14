# Install SceneCheck 0.1.0 beta

SceneCheck has been tested on Windows with Blender 5.3.1. Assistant use also needs Python 3.11 and a coding assistant that supports MCP. Other combinations have not yet been verified.

## Blender extension

1. Get `scenecheck-0.1.0.zip` from the beta package supplied by the maintainer.
2. In Blender, open **Edit → Preferences → Get Extensions**. From the top-right menu, choose **Install from Disk**, select the ZIP, and enable SceneCheck.
3. Open a 3D View, press **N**, and choose the **SceneCheck** tab. Click **Run Local Audit**. Local audits and **Preview Camera Lenses Locally** need no API key.

## Coding assistant connection

1. Get `scenecheck-0.1.0-py3-none-any.whl` from the same beta package. Install it with Python 3.11 or newer:

   ```powershell
   python -m pip install "path-to-downloaded-wheel\scenecheck-0.1.0-py3-none-any.whl"
   ```

2. In Blender's SceneCheck sidebar, choose **Allow Hosted Analysis** for the current run, then **Copy MCP Connection Setup**. Add the copied entry to your assistant's MCP server configuration. The `scenecheck-mcp` command must be available in the Python environment where you installed the wheel. Your assistant's configuration format may differ from the copied JSON.
3. Ask the assistant to use SceneCheck's `explore_scene` prompt. The assistant supplies artistic directions; SceneCheck performs the audit and creates temporary previews. Review any proposed save in Blender before choosing a new `.blend` destination.

The copied setup contains a private token for the current Blender session. Keep it on your device and copy a fresh setup after restarting Blender. Choose **End Run** to revoke assistant access. The coding-assistant connection is still being tested; report the assistant name and any connection error you encounter.

## Optional features

Reference-image and video review requires FFmpeg and ffprobe on your system path. Select the reference in Blender before starting the assistant run. SceneCheck asks separately before sharing preview frames with a hosted assistant.

Poly Haven searches require approval before a query is sent. Meshy generation requires your own API credentials and a separate approval of the estimated credit cost. To include a downloaded or generated model, review its source and usage terms in Blender before registering it for a preview.

See [data and consent](scenecheck-privacy.md) and [beta release notes](scenecheck-release-notes.md).
