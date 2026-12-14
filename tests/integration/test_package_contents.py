"""Checks on locally built, installable SceneCheck artifacts."""
from pathlib import Path
import zipfile


ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "dist"


def test_extension_archive_is_clean_and_blender_53_compatible():
    archives = sorted(DIST.glob("scenecheck-*.zip"))
    assert archives, "Build the Blender extension into dist first"
    with zipfile.ZipFile(archives[-1]) as archive:
        names = archive.namelist()
        assert "blender_manifest.toml" in names
        assert "__init__.py" in names
        assert b'blender_version_min = "5.3.0"' in archive.read("blender_manifest.toml")
        assert not any(part.lower() in {"busyfox", "__pycache__", ".env", "renders", "cache", "logs"}
                       for name in names for part in Path(name).parts)
        assert not any(name.lower().endswith((".blend", ".blend1", ".png", ".mp4", ".log", ".pyc", ".key"))
                       for name in names)
        assert "import mcp" not in archive.read("__init__.py").decode()


def test_companion_wheel_is_separate_and_has_console_entry():
    wheels = sorted(DIST.glob("scenecheck-*.whl"))
    assert wheels, "Build the MCP companion wheel into dist first"
    with zipfile.ZipFile(wheels[-1]) as wheel:
        names = wheel.namelist()
        assert any(name.endswith("/entry_points.txt") and b"scenecheck-mcp" in wheel.read(name)
                   for name in names)
        assert "scenecheck/mcp_server.py" in names
        assert not any(part.lower() in {"busyfox", "__pycache__", ".env", "renders", "cache", "logs"}
                       for name in names for part in Path(name).parts)
        assert not any(name.lower().endswith((".blend", ".blend1", ".png", ".mp4", ".log", ".pyc", ".key"))
                       for name in names)
