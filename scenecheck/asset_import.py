"""Bounded glTF inspection and import into a disposable Blender preview."""
from __future__ import annotations

from dataclasses import dataclass
import base64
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
    dependencies: tuple[tuple[str, str], ...] = ()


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


def _resources(path, data, doc, limits):
    """Read each declared resource within one cumulative byte allowance."""
    remaining = limits.max_bytes - len(data)
    dependencies = {}
    def resource(uri):
        nonlocal remaining
        if uri.startswith("data:"):
            if ";base64," not in uri:
                raise ValueError("Unsupported data URI")
            raw = base64.b64decode(uri.split(",", 1)[1], validate=True)
            if len(raw) > limits.max_bytes:
                raise ValueError("Asset byte limit exceeded")
            return raw
        parsed = urlparse(uri)
        if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
            raise ValueError("External asset URI is forbidden")
        relative = Path(unquote(parsed.path))
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise ValueError("External asset path escapes run directory")
        try:
            dependent = _contained(path.parent / relative, limits.run_directory)
            with dependent.open("rb") as source:
                raw = source.read(remaining + 1)
        except (FileNotFoundError, OSError):
            raise ValueError("Missing texture or buffer") from None
        if len(raw) > remaining:
            raise ValueError("Asset byte limit exceeded")
        if str(relative) not in dependencies:
            remaining -= len(raw)
            dependencies[str(relative)] = hashlib.sha256(raw).hexdigest()
        return raw

    buffers = []
    for buffer in doc.get("buffers", []):
        uri = buffer.get("uri")
        if uri is None:
            if path.suffix.lower() != ".glb":
                raise ValueError("Missing glTF buffer URI")
            offset = 20 + struct.unpack_from("<I", data, 12)[0]
            if len(data) < offset + 8:
                raise ValueError("Missing GLB binary chunk")
            length, kind = struct.unpack_from("<II", data, offset)
            if kind != 0x004E4942 or offset + 8 + length > len(data):
                raise ValueError("Invalid GLB binary chunk")
            raw = data[offset + 8:offset + 8 + length]
        else:
            raw = resource(uri)
        declared = buffer.get("byteLength")
        if type(declared) is not int or declared < 0 or declared > len(raw) or len(raw) - declared > 3:
            raise ValueError("Invalid buffer length")
        buffers.append(raw[:declared])
    for image in doc.get("images", []):
        if image.get("uri"):
            resource(image["uri"])
    return buffers, tuple(dependencies.items()), limits.max_bytes - remaining


def _geometry(doc, buffers, limits):
    views = doc.get("bufferViews", [])
    accessors = doc.get("accessors", [])
    component = {5120: (1, "b"), 5121: (1, "B"), 5122: (2, "h"),
                 5123: (2, "H"), 5125: (4, "I"), 5126: (4, "f")}
    vector = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}

    def decoded(index):
        if type(index) is not int or not 0 <= index < len(accessors):
            raise ValueError("Mesh accessor missing")
        accessor = accessors[index]
        if "sparse" in accessor:
            raise ValueError("Sparse mesh accessors are unsupported")
        view_index = accessor.get("bufferView")
        if type(view_index) is not int or not 0 <= view_index < len(views):
            raise ValueError("Mesh buffer view missing")
        view = views[view_index]
        buffer_index = view.get("buffer")
        if type(buffer_index) is not int or not 0 <= buffer_index < len(buffers):
            raise ValueError("Mesh buffer missing")
        kind = accessor.get("componentType")
        shape = accessor.get("type")
        count = accessor.get("count")
        if kind not in component or shape not in vector or type(count) is not int or count < 0 or count > limits.max_polygons * 3:
            raise ValueError("Unsupported or excessive accessor")
        width, code = component[kind]
        item_size = width * vector[shape]
        stride = view.get("byteStride", item_size)
        start = view.get("byteOffset", 0)
        length = view.get("byteLength")
        offset = accessor.get("byteOffset", 0)
        if (any(type(v) is not int or v < 0 for v in (stride, start, length, offset))
                or stride < item_size or stride > 252 or stride % width or offset % width
                or start + length > len(buffers[buffer_index])
                or (count > 0 and offset + (count - 1) * stride + item_size > length)):
            raise ValueError("Malformed buffer view or accessor layout")
        raw = buffers[buffer_index]
        return accessor, [struct.unpack_from("<" + code * vector[shape], raw, start + offset + i * stride) for i in range(count)]

    polygons = 0
    for mesh in doc.get("meshes", []):
        for primitive in mesh.get("primitives", []):
            if primitive.get("extensions"):
                raise ValueError("Compressed mesh extensions are unsupported")
            mode = primitive.get("mode", 4)
            if mode not in (4, 5, 6):
                raise ValueError("Unsupported mesh primitive")
            position = primitive.get("attributes", {}).get("POSITION")
            position_accessor, vertices = decoded(position)
            if position_accessor.get("componentType") != 5126 or position_accessor.get("type") != "VEC3":
                raise ValueError("Positions require float VEC3")
            for vertex in vertices:
                if any(not math.isfinite(value) or abs(value) > limits.max_dimension for value in vertex):
                    raise ValueError("Non-finite or excessive decoded bounds")
            attributes = primitive.get("attributes", {})
            if type(attributes) is not dict:
                raise ValueError("Invalid mesh attributes")
            targets = primitive.get("targets", [])
            if type(targets) is not list:
                raise ValueError("Invalid morph targets")
            for group in (attributes, *targets):
                if type(group) is not dict:
                    raise ValueError("Invalid mesh or morph attributes")
                for semantic, accessor_index in group.items():
                    if semantic == "POSITION" and group is attributes:
                        continue
                    accessor, values = decoded(accessor_index)
                    if len(values) != len(vertices):
                        raise ValueError("Mesh attribute count differs from positions")
                    if any(not math.isfinite(value) or abs(value) > limits.max_dimension
                           for row in values for value in row):
                        raise ValueError("Non-finite or excessive decoded attribute")
            if "indices" in primitive:
                index_accessor, indices = decoded(primitive["indices"])
                if index_accessor.get("type") != "SCALAR" or index_accessor.get("componentType") not in (5121, 5123, 5125):
                    raise ValueError("Invalid mesh indices")
                if any(value[0] >= len(vertices) for value in indices):
                    raise ValueError("Mesh index outside position buffer")
                count = len(indices)
            else:
                count = len(vertices)
            polygons += count // 3 if mode == 4 else max(0, count - 2)
            if polygons > limits.max_polygons:
                raise ValueError("Polygon limit exceeded")
    return polygons


def validate_asset_file(path: Path, limits: AssetLimits) -> AssetValidation:
    try:
        path = _contained(path, limits.run_directory)
        if path.suffix.lower() not in (".glb", ".gltf"):
            raise ValueError("Unsupported asset format")
        data = path.read_bytes()
        if not data or len(data) > limits.max_bytes:
            raise ValueError("Asset byte limit exceeded")
        doc = _gltf_document(path, data)
        buffers, dependencies, total = _resources(path, data, doc, limits)
        polygons = _geometry(doc, buffers, limits)
        for accessor in doc.get("accessors", []):
            for key in ("min", "max"):
                if key in accessor and any(type(v) not in (int, float) or not math.isfinite(v) or abs(v) > limits.max_dimension for v in accessor[key]):
                    raise ValueError("Non-finite or excessive bounds")
        for node in doc.get("nodes", []):
            for key in ("translation", "rotation", "scale", "matrix"):
                if key in node and any(type(v) not in (int, float) or not math.isfinite(v) or abs(v) > limits.max_dimension for v in node[key]):
                    raise ValueError("Non-finite or excessive node transform")
        return AssetValidation(True, "ok", hashlib.sha256(data).hexdigest(), polygons, total, dependencies)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError,
            OSError, UnicodeDecodeError, json.JSONDecodeError, struct.error,
            base64.binascii.Error) as error:
        return AssetValidation(False, str(error)[:256])


def import_asset(scene, asset: AssetFile, spec: AssetSpec, limits: AssetLimits | None = None,
                 rights_review=None) -> ImportedAsset:
    import bpy
    if limits is None:
        raise ValueError("Asset limits and run directory are required")
    result = validate_asset_file(asset.path, limits)
    if not result.valid:
        raise ValueError(result.reason)
    if result.sha256 != asset.sha256:
        raise ValueError("Asset hash mismatch")
    cc0 = asset.usage_terms.strip().upper() in {"CC0", "CC0 1.0", "CC0 1.0 UNIVERSAL"}
    if not cc0 and (rights_review is None or rights_review.file_sha256 != result.sha256
                    or rights_review.usage_terms != asset.usage_terms
                    or rights_review.intended_use != spec.intended_use
                    or not rights_review.decision_id):
        raise ValueError("Asset terms require explicit file-bound review before saved inclusion")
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
                           "spec_subject": spec.subject, "source_id": asset.source_id or asset.job_id,
                           "source_url": asset.source_url}.items():
            collection[key] = value
        if asset.actual_cost is not None:
            collection["actual_cost"] = asset.actual_cost
        if rights_review is not None:
            collection["rights_review_id"] = rights_review.decision_id
            collection["intended_use"] = rights_review.intended_use
            collection["attribution"] = rights_review.attribution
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
