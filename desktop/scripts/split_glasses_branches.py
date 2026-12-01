"""Create a front-only GLB and two hinge-pivoted temple GLBs from IRIS glasses."""
from __future__ import annotations

import copy
import json
import struct
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "assets/models/accessories/rectangular-acetate-glasses.glb"
OUTPUT = ROOT / "assets/models/accessories"
ROOT_TRANSLATION = np.array([0.0, -0.027001814916729927, 0.0], dtype=np.float32)
HINGE_PIVOTS = {
    "left": np.array([-0.060, 0.022, 0.0], dtype=np.float32),
    "right": np.array([0.060, 0.022, 0.0], dtype=np.float32),
}


def read_glb(path: Path):
    data = path.read_bytes()
    if len(data) < 20 or data[:4] != b"glTF":
        raise ValueError("not a valid GLB")
    _, version, declared = struct.unpack_from("<4sII", data, 0)
    if version != 2 or declared != len(data):
        raise ValueError("unsupported or malformed GLB")
    offset, document, binary = 12, None, b""
    while offset < len(data):
        length, kind = struct.unpack_from("<II", data, offset)
        offset += 8
        chunk = data[offset:offset + length]
        offset += length
        if kind == 0x4E4F534A:
            document = json.loads(chunk.decode("utf-8"))
        elif kind == 0x004E4942:
            binary = chunk
    if document is None:
        raise ValueError("GLB has no JSON chunk")
    return document, binary


def write_glb(path: Path, document: dict, binary: bytes):
    doc = copy.deepcopy(document)
    payload = bytearray(binary)
    while len(payload) % 4:
        payload.append(0)
    doc["buffers"][0]["byteLength"] = len(payload)
    json_chunk = json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode()
    json_chunk += b" " * ((4 - len(json_chunk) % 4) % 4)
    binary_chunk = bytes(payload)
    total = 12 + 8 + len(json_chunk) + 8 + len(binary_chunk)
    path.write_bytes(
        struct.pack("<4sII", b"glTF", 2, total)
        + struct.pack("<II", len(json_chunk), 0x4E4F534A) + json_chunk
        + struct.pack("<II", len(binary_chunk), 0x004E4942) + binary_chunk
    )


def read_accessor(document: dict, binary: bytes, accessor_index: int) -> np.ndarray:
    accessor = document["accessors"][accessor_index]
    view = document["bufferViews"][accessor["bufferView"]]
    formats = {
        5126: ("<f4", 4), 5125: ("<u4", 4), 5123: ("<u2", 2),
        5122: ("<i2", 2), 5121: ("u1", 1), 5120: ("i1", 1),
    }
    dtype, component_size = formats[accessor["componentType"]]
    width = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[accessor["type"]]
    stride = view.get("byteStride", component_size * width)
    offset = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    shape = (accessor["count"],) if width == 1 else (accessor["count"], width)
    strides = (stride,) if width == 1 else (stride, component_size)
    return np.ndarray(
        shape, dtype=np.dtype(dtype), buffer=binary, offset=offset, strides=strides
    ).copy()


def append_accessor(
    document: dict, binary: bytearray, array: np.ndarray,
    component_type: int, kind: str, target: int,
) -> int:
    while len(binary) % 4:
        binary.append(0)
    values = np.ascontiguousarray(array)
    offset = len(binary)
    raw = values.tobytes()
    binary.extend(raw)
    view_index = len(document["bufferViews"])
    document["bufferViews"].append({
        "buffer": 0, "byteOffset": offset,
        "byteLength": len(raw), "target": target,
    })
    accessor = {
        "bufferView": view_index,
        "componentType": component_type,
        "count": int(values.shape[0]),
        "type": kind,
    }
    if kind == "VEC3" and component_type == 5126:
        accessor["min"] = values.min(axis=0).astype(float).tolist()
        accessor["max"] = values.max(axis=0).astype(float).tolist()
    accessor_index = len(document["accessors"])
    document["accessors"].append(accessor)
    return accessor_index


def build_front_asset(document: dict) -> dict:
    result = copy.deepcopy(document)
    # Keep the original root transform for the front assembly, but remove
    # the combined left/right temple mesh from its children.
    root_index = result.get("scene", 0)
    scene_nodes = result["scenes"][root_index]["nodes"]
    root_node = result["nodes"][scene_nodes[0]]
    root_node["children"] = [index for index in root_node.get("children", []) if index != 4]
    result["scenes"][root_index]["nodes"] = scene_nodes
    return result


def build_temple_asset(document: dict, binary_source: bytes, side: str):
    result = copy.deepcopy(document)
    binary = bytearray(binary_source)
    original_primitive = document["meshes"][4]["primitives"][0]
    original_positions = read_accessor(
        document, binary_source, original_primitive["attributes"]["POSITION"]
    ).astype(np.float32)
    original_indices = read_accessor(
        document, binary_source, original_primitive["indices"]
    ).astype(np.int64)
    triangles = original_indices.reshape(-1, 3)
    triangle_centers_x = original_positions[triangles, 0].mean(axis=1)
    selected_triangles = triangles[
        triangle_centers_x < 0 if side == "left" else triangle_centers_x > 0
    ]
    if len(selected_triangles) == 0:
        raise ValueError(f"no triangles found for {side} temple")
    used_vertices = np.unique(selected_triangles)
    remap = np.full(len(original_positions), -1, dtype=np.int64)
    remap[used_vertices] = np.arange(len(used_vertices))
    compact_indices = remap[selected_triangles].astype("<u2").reshape(-1)

    pivot = HINGE_PIVOTS[side]
    attributes = {}
    for semantic, accessor_index in original_primitive["attributes"].items():
        source_accessor = document["accessors"][accessor_index]
        values = read_accessor(document, binary_source, accessor_index)[used_vertices]
        if semantic == "POSITION":
            # Bake the original root translation into the vertex positions,
            # then move the hinge to the generated GLB origin.
            values = values.astype(np.float32) + ROOT_TRANSLATION - pivot
        attributes[semantic] = append_accessor(
            result, binary, values,
            source_accessor["componentType"], source_accessor["type"], 34962,
        )

    new_indices = append_accessor(result, binary, compact_indices, 5123, "SCALAR", 34963)
    primitive = copy.deepcopy(original_primitive)
    primitive["attributes"] = attributes
    primitive["indices"] = new_indices
    result["meshes"][4]["primitives"] = [primitive]
    result["meshes"][4]["name"] = f"{side.title()} temple"
    result["nodes"][4]["name"] = f"{side.title()} temple (hinge pivot)"
    result["nodes"][4].pop("translation", None)
    result["nodes"][4].pop("rotation", None)
    result["nodes"][4].pop("scale", None)
    result["scenes"][result.get("scene", 0)]["nodes"] = [4]
    return result, bytes(binary), len(selected_triangles), pivot


def main():
    document, binary = read_glb(SOURCE)
    front = build_front_asset(document)
    write_glb(OUTPUT / "rectangular-acetate-glasses-front.glb", front, binary)
    print("front: original front frame, metal bridge, nose pads and lenses")

    for side in ("left", "right"):
        asset, payload, triangle_count, pivot = build_temple_asset(
            document, binary, side
        )
        destination = OUTPUT / f"rectangular-acetate-glasses-{side}-temple.glb"
        write_glb(destination, asset, payload)
        print(
            f"{side}: {triangle_count} triangles; "
            f"hinge pivot={pivot.tolist()} -> {destination.name}"
        )


if __name__ == "__main__":
    main()
