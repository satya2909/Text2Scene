"""Bounded glTF inspection and import into a disposable Blender preview."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import struct
from urllib.parse import unquote, urlparse

from .asset_contracts import AssetSpec
from .edit_plan import Transform
from .providers.meshy import AssetFile


@dataclass(frozen=True)
class AssetLimits:
    run_directory: Path
    max_bytes: int = 64 * 1024 * 1024
    max_polygons: int = 250_000
    max_dimension: float = 1000.0

    def __post_init__(self):
        if not 0 < self.max_bytes <= 64 * 1024 * 1024 or not 0 < self.max_polygons <= 1_000_000 or not 0 < self.max_dimension <= 10_000:
            raise ValueError("Invalid asset limits")


@dataclass(frozen=True)
class AssetValidation:
    valid: bool
    reason: str
    sha256: str = ""
    polygons: int = 0
    total_bytes: int = 0


@dataclass(frozen=True)
class ImportedAsset:
    collection: object
    objects: tuple[object, ...]
    root: object
    asset: AssetFile
    original_transforms: tuple[tuple[str, tuple, tuple, tuple], ...]


def _contained(path: Path, root: Path) -> Path:
    root = Path(root).resolve(strict=True)
    path = Path(path).resolve(strict=True)
    if path != root and root not in path.parents:
        raise ValueError("Asset path escapes run directory")
    return path


def _gltf_document(path: Path, data: bytes) -> dict:
    if path.suffix.lower() == ".glb":
        if len(data) < 20 or data[:4] != b"glTF" or struct.unpack_from("<II", data, 4)[0] != 2 or struct.unpack_from("<I", data, 8)[0] != len(data):
            raise ValueError("Invalid GLB header")
        length, kind = struct.unpack_from("<II", data, 12)
        if kind != 0x4E4F534A or length > len(data) - 20:
            raise ValueError("Missing GLB JSON")
        raw = data[20:20 + length]
    else:
        raw = data
    document = json.loads(raw)
    if type(document) is not dict or document.get("asset", {}).get("version") != "2.0":
        raise ValueError("Invalid glTF document")
    return document


def validate_asset_file(path: Path, limits: AssetLimits) -> AssetValidation:
    try:
        path = _contained(path, limits.run_directory)
        if path.suffix.lower() not in (".glb", ".gltf"):
            raise ValueError("Unsupported asset format")
        data = path.read_bytes()
        if not data or len(data) > limits.max_bytes:
            raise ValueError("Asset byte limit exceeded")
        doc = _gltf_document(path, data)
        total = len(data)
        for entry in [*doc.get("buffers", []), *doc.get("images", [])]:
            uri = entry.get("uri")
            if not uri or uri.startswith("data:"):
                continue
            parsed = urlparse(uri)
            if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
                raise ValueError("External asset URI is forbidden")
            relative = Path(unquote(parsed.path))
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("External asset path escapes run directory")
            try:
                dependent = _contained(path.parent / relative, limits.run_directory)
            except (FileNotFoundError, OSError):
                raise ValueError("Missing texture or buffer") from None
            total += dependent.stat().st_size
            if total > limits.max_bytes:
                raise ValueError("Asset byte limit exceeded")
        accessors = doc.get("accessors", [])
        polygons = 0
        for mesh in doc.get("meshes", []):
            for primitive in mesh.get("primitives", []):
                mode = primitive.get("mode", 4)
                if mode not in (4, 5, 6):
                    raise ValueError("Unsupported mesh primitive")
                index = primitive.get("indices", primitive.get("attributes", {}).get("POSITION"))
                if type(index) is not int or index < 0 or index >= len(accessors):
                    raise ValueError("Mesh accessor missing")
                count = accessors[index]["count"]
                polygons += count // 3 if mode == 4 else max(0, count - 2)
                if polygons > limits.max_polygons:
                    raise ValueError("Polygon limit exceeded")
        for accessor in accessors:
            for key in ("min", "max"):
                if key in accessor and any(type(v) not in (int, float) or not math.isfinite(v) or abs(v) > limits.max_dimension for v in accessor[key]):
                    raise ValueError("Non-finite or excessive bounds")
        for node in doc.get("nodes", []):
            for key in ("translation", "rotation", "scale", "matrix"):
                if key in node and any(type(v) not in (int, float) or not math.isfinite(v) or abs(v) > limits.max_dimension for v in node[key]):
                    raise ValueError("Non-finite or excessive node transform")
        return AssetValidation(True, "ok", hashlib.sha256(data).hexdigest(), polygons, total)
    except (ValueError, KeyError, TypeError, OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        return AssetValidation(False, str(error)[:256])


def import_asset(scene, asset: AssetFile, spec: AssetSpec, limits: AssetLimits | None = None) -> ImportedAsset:
    import bpy
    if limits is None:
        raise ValueError("Asset limits and run directory are required")
    result = validate_asset_file(asset.path, limits)
    if not result.valid:
        raise ValueError(result.reason)
    if result.sha256 != asset.sha256:
        raise ValueError("Asset hash mismatch")
    if asset.usage_terms.strip().upper() not in {"CC0", "CC0 1.0", "CC0 1.0 UNIVERSAL"}:
        raise ValueError("Asset terms require explicit review before saved inclusion")
    before = set(bpy.data.objects)
    collection = bpy.data.collections.new(f"SceneCheck Asset {asset.job_id}"[:63])
    scene.collection.children.link(collection)
    try:
        bpy.ops.import_scene.gltf(filepath=str(asset.path))
        objects = tuple(obj for obj in bpy.data.objects if obj not in before)
        if not objects or not any(obj.type == "MESH" for obj in objects):
            raise ValueError("Asset contains no mesh")
        actual_polygons = sum(len(obj.data.polygons) for obj in objects if obj.type == "MESH")
        if actual_polygons > limits.max_polygons:
            raise ValueError("Polygon limit exceeded after import")
        for obj in objects:
            if any(not math.isfinite(v) or abs(v) > limits.max_dimension for corner in obj.bound_box for v in corner):
                raise ValueError("Non-finite or excessive imported bounds")
            collection.objects.link(obj)
            for other in tuple(obj.users_collection):
                if other != collection:
                    other.objects.unlink(obj)
        root = bpy.data.objects.new(f"SceneCheck {asset.job_id}"[:63], None)
        collection.objects.link(root)
        originals = tuple((obj.name, tuple(obj.location), tuple(obj.rotation_euler), tuple(obj.scale)) for obj in objects)
        for obj in objects:
            if obj.parent is None:
                obj.parent = root
        for key, value in {"provider": asset.provider, "asset_id": asset.job_id, "prompt": asset.prompt,
                           "usage_terms": asset.usage_terms, "sha256": asset.sha256, "source_file": asset.path.name,
                           "estimated_cost": asset.estimated_cost, "unit": asset.unit,
                           "spec_subject": spec.subject}.items():
            collection[key] = value
        if asset.actual_cost is not None:
            collection["actual_cost"] = asset.actual_cost
        return ImportedAsset(collection, objects, root, asset, originals)
    except Exception:
        for obj in tuple(bpy.data.objects):
            if obj not in before:
                bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.collections.remove(collection)
        raise


def place_asset(scene, imported: ImportedAsset, transform: Transform):
    from .edit_actions import EditChange, EditResult
    if imported.root.name not in scene.objects:
        raise ValueError("Imported asset is absent from scene")
    old = (tuple(imported.root.location), tuple(imported.root.rotation_euler), tuple(imported.root.scale))
    imported.root.location = transform.location
    imported.root.rotation_euler = transform.rotation_euler
    imported.root.scale = transform.scale
    new = (tuple(imported.root.location), tuple(imported.root.rotation_euler), tuple(imported.root.scale))
    imported.collection["original_transforms"] = json.dumps(imported.original_transforms)
    imported.collection["placement_original"] = json.dumps(old)
    imported.collection["placement_final"] = json.dumps(new)
    return EditResult((EditChange("asset_placement", imported.asset.job_id, "transform", old, new),))
