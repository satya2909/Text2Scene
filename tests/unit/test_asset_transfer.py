from pathlib import Path
import pytest

from scenecheck.asset_transfer import _NoRedirect, checked_run_directory, download_glb
from scenecheck.asset_import import AssetLimits, validate_asset_file


def test_directory_confined_and_symlinks_rejected(tmp_path):
    root = tmp_path / "run"
    root.mkdir()
    assert checked_run_directory(root, root / "assets") == root / "assets"
    with pytest.raises(ValueError):
        checked_run_directory(root, tmp_path / "outside")
    with pytest.raises(ValueError):
        checked_run_directory(root, root / ".." / "outside")
    outside = tmp_path / "outside"
    outside.mkdir()
    link = root / "linked"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        return
    with pytest.raises(ValueError):
        checked_run_directory(root, link)


def test_redirect_rejected_before_off_host_get(tmp_path, monkeypatch):
    assert _NoRedirect().redirect_request(None, None, 302, "Found", {},
                                          "https://evil.example/model.glb") is None
    calls = []
    class Response:
        status = 302
        headers = {"Location": "https://evil.example/steal?token=private"}
        def __enter__(self): return self
        def __exit__(self, *args): pass
    def opener(request, timeout):
        calls.append(request.full_url)
        return Response()
    monkeypatch.setattr("scenecheck.asset_transfer._open_no_redirect", opener)
    with pytest.raises(ValueError):
        download_glb("https://assets.meshy.ai/model.glb?token=private", tmp_path / "model.glb")
    assert calls == ["https://assets.meshy.ai/model.glb?token=private"]


def test_gltf_validation_rejects_missing_texture_and_nonfinite_bounds(tmp_path):
    import json
    root = tmp_path / "run"
    root.mkdir()
    path = root / "asset.gltf"
    doc = {"asset": {"version": "2.0"}, "images": [{"uri": "missing.png"}]}
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert "Missing texture" in validate_asset_file(path, AssetLimits(root)).reason
    doc = {"asset": {"version": "2.0"}, "accessors": [{"min": [float("nan")]}]}
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert "Non-finite" in validate_asset_file(path, AssetLimits(root)).reason
    assert not validate_asset_file(tmp_path / "outside.gltf", AssetLimits(root)).valid
