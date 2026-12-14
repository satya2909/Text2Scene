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


def test_decoded_geometry_rejects_nonfinite_and_malformed_layout(tmp_path):
    import base64
    import json
    import struct
    raw = struct.pack("<9f", 0, 0, 0, 1, 0, 0, float("nan"), 1, 0)
    document = {"asset": {"version": "2.0"},
                "buffers": [{"uri": "data:application/octet-stream;base64," + base64.b64encode(raw).decode(), "byteLength": len(raw)}],
                "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(raw)}],
                "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]}],
                "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}]}
    path = tmp_path / "mesh.gltf"
    path.write_text(json.dumps(document), encoding="utf-8")
    assert "decoded bounds" in validate_asset_file(path, AssetLimits(tmp_path)).reason
    document["accessors"][0]["count"] = 4
    path.write_text(json.dumps(document), encoding="utf-8")
    assert "layout" in validate_asset_file(path, AssetLimits(tmp_path)).reason


def test_morph_and_other_attributes_are_checked_before_import(tmp_path):
    import base64
    import json
    import struct
    positions = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
    normal = struct.pack("<9f", 0, 0, 1, 0, 0, 1, 0, 0, float("nan"))
    raw = positions + normal
    doc = {"asset": {"version": "2.0"},
           "buffers": [{"uri": "data:application/octet-stream;base64," + base64.b64encode(raw).decode(), "byteLength": len(raw)}],
           "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 36},
                           {"buffer": 0, "byteOffset": 36, "byteLength": 36}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"},
                         {"bufferView": 1, "componentType": 5126, "count": 3, "type": "VEC3"}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1}}]}]}
    path = tmp_path / "morph.gltf"
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert "decoded attribute" in validate_asset_file(path, AssetLimits(tmp_path, max_polygons=10)).reason
    doc["meshes"][0]["primitives"][0]["attributes"] = {"POSITION": 0}
    doc["meshes"][0]["primitives"][0]["targets"] = [{"POSITION": 1}]
    doc["accessors"][1]["count"] = 100_000_000
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert "excessive accessor" in validate_asset_file(path, AssetLimits(tmp_path, max_polygons=10)).reason
    doc["accessors"][1]["count"] = 3
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert "decoded attribute" in validate_asset_file(path, AssetLimits(tmp_path, max_polygons=10)).reason


def test_glb_external_dependency_is_reported(tmp_path):
    import json
    import struct
    image = tmp_path / "color.png"
    image.write_bytes(b"texture bytes")
    payload = json.dumps({"asset": {"version": "2.0"}, "images": [{"uri": "color.png"}]}).encode()
    payload += b" " * (-len(payload) % 4)
    glb = b"glTF" + struct.pack("<II", 2, 20 + len(payload)) + struct.pack("<II", len(payload), 0x4E4F534A) + payload
    path = tmp_path / "mesh.glb"
    path.write_bytes(glb)
    result = validate_asset_file(path, AssetLimits(tmp_path))
    assert result.valid, result.reason
    assert result.dependencies[0][0] == "color.png"


def test_asset_rights_review_binds_hash_terms_and_use():
    from scenecheck import consent
    active = consent.begin_run("local", [])
    try:
        digest = "a" * 64
        review = consent.approve_asset_rights(active.run_id, digest, "local exhibit", "Reviewed license", "Artist credit")
        assert consent.authorize_asset_rights(review, active.run_id, digest, "local exhibit", "Reviewed license")
        assert not consent.authorize_asset_rights(review, active.run_id, "b" * 64, "local exhibit", "Reviewed license")
        assert not consent.authorize_asset_rights(review, active.run_id, digest, "commercial ad", "Reviewed license")
        assert not consent.authorize_asset_rights(review, active.run_id, digest, "local exhibit", "changed terms")
    finally:
        consent.end_run()
    assert not consent.authorize_asset_rights(review, active.run_id, digest, "local exhibit", "Reviewed license")
