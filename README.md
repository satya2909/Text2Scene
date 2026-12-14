# SceneCheck for Blender

SceneCheck helps you inspect an existing Blender scene, identify structural and render-output problems, and explore possible improvements. It can compare a scene with a reference, propose artistic directions when no reference is available, create temporary preview variations, and verify an approved saved copy. A compatible coding assistant supplies the artistic reasoning.

SceneCheck 0.1.0 is a beta. It has been tested on Windows with Blender 5.3.1 and Python 3.11 for the optional assistant companion. Other platforms and Blender versions, real asset-provider workflows, and complete coding-assistant interoperability still need testing.

## Get started

Download `scenecheck-0.1.0.zip` from the beta package supplied by the maintainer. In Blender, choose **Edit → Preferences → Get Extensions → Install from Disk**, select the ZIP, and enable SceneCheck. Open a 3D View, press **N**, and select the **SceneCheck** tab. Choose **Run Local Audit** to inspect the open scene. No API key is needed for local audits or camera previews.

For coding-assistant use, also download `scenecheck-0.1.0-py3-none-any.whl` and follow the [installation guide](docs/scenecheck-install.md). The assistant connection is an experimental beta feature.

## What you can do

- **Audit a scene:** Check cameras, dependencies, selected-subject framing, and expected PNG render outputs. Export the findings as a JSON report.
- **Review a reference:** With an assistant connected, compare an image or video reference with the scene and ask for evidence-based directions.
- **Explore variations:** Generate temporary previews of the original and two proposed directions. Review the previews before choosing a plan.
- **Save an approved copy:** Review the exact changes and destination in Blender. SceneCheck saves a new `.blend` and reports which structural findings improved or regressed.
- **Add a missing asset:** Search Poly Haven or optionally generate through Meshy, then review the asset's source and usage terms before including it in a preview.

Audits and local previews stay on your device. A hosted assistant receives only the scene information and selected media you approve for that run. Meshy generation requires your own credentials and a separate credit approval. See [data and consent](docs/scenecheck-privacy.md) and [beta release notes](docs/scenecheck-release-notes.md).

## Beta feedback

Please include your Blender version, operating system, whether you used a coding assistant, the steps that produced the result, and a screenshot or exported report. Check a copy of a scene you know well and tell us whether the findings and proposed variations were useful. Reports may contain file paths, so review them before sharing.

The original text-to-scene generator is a legacy demo in this repository. SceneCheck does not use it.
