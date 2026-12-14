# SceneCheck 0.1.0 installation

## Compatibility

| Component | Tested | Status |
| --- | --- | --- |
| Blender extension | Windows, Blender 5.3.1 | Initial target; see release test report |
| MCP companion | Windows, Python 3.11 | Initial target; requires `mcp==1.9.1` and `anyio` |
| Codex CLI | Local executable available | See actual interoperability evidence in Task 5 report |
| Claude Code | Local executable available | See actual interoperability evidence in Task 5 report |
| Other Blender, Python, OS versions | — | Unverified |

1. Build locally: `blender --command extension build --source-dir scenecheck --output-dir dist` and `python -m pip wheel . --wheel-dir dist --no-build-isolation --no-deps` (the latter is an offline build; install the wheel with dependencies on a networked machine).
2. In Blender, use **Edit → Preferences → Get Extensions → Install from Disk** and select `dist/scenecheck-0.1.0.zip`. Enable SceneCheck.
3. Install the companion in your host Python environment: `python -m pip install dist/scenecheck-0.1.0-py3-none-any.whl`. Run `scenecheck-mcp` from that environment.
4. Open the **SceneCheck** sidebar in a 3D View. **Run Local Audit** and local previews require no key. For assistant use, select **Allow Hosted Analysis** for this run, then **Copy MCP Connection Setup**. Paste the copied JSON into the assistant's MCP configuration. It contains a fresh loopback port and secret token, so do not share it.

Sample shape (replace both placeholders using Blender's copied setup):

```json
{
  "mcpServers": {
    "scenecheck": {
      "command": "scenecheck-mcp",
      "env": {
        "SCENECHECK_PORT": "<port from Blender>",
        "SCENECHECK_TOKEN": "<token from Blender>"
      }
    }
  }
}
```

Run `explore_scene` in the connected assistant. Its artistic directions come from the assistant; SceneCheck's local findings and previews are deterministic. Preview saves require exact plan, destination, and rights approval in Blender. Verification runs in the background with phase progress and cancellation. A cancelled save leaves no published copy.

Poly Haven search transmits a query only after run approval and displays its API credit; retrieved assets are CC0. Meshy generation is optional, requires your credentials in the companion environment and a separate, exact credit approval in Blender. Estimated credits can vary by model/configuration; no paid request is part of installation or tests.

See [privacy](scenecheck-privacy.md) and [release notes](scenecheck-release-notes.md). The old Text2Scene generator remains a legacy demo; SceneCheck entry points do not use it.
