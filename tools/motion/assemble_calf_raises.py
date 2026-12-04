"""Append the authored single-leg action to the original calf-raise GLB."""

import json
import struct

from verify_pushup import Asset


def append_single_leg_action(bilateral_path, combined_path, output_path, motion_id):
    bilateral, combined = Asset(bilateral_path), Asset(combined_path)
    model, source = bilateral.model, combined.model
    original, = model["animations"]
    single, = (clip for clip in source["animations"] if clip.get("extras", {}).get("motion_id") == motion_id)
    assert len(source["animations"]) == 2 and any(clip["name"] == original["name"] for clip in source["animations"])
    assert all(len(asset["buffers"]) == 1 and "uri" not in asset["buffers"][0] for asset in (model, source))

    # Keep the existing animation and mesh streams exactly. A second Blender
    # action can change the order and rounding of otherwise identical tracks.
    for key in ("meshes", "skins", "materials"):
        assert model[key] == source[key], f"Incompatible calf model {key}"
    static_accessors = {skin["inverseBindMatrices"] for skin in model["skins"]}
    for mesh in model["meshes"]:
        for primitive in mesh["primitives"]:
            static_accessors.update((*primitive["attributes"].values(), primitive["indices"]))
    for index in static_accessors:
        assert model["accessors"][index] == source["accessors"][index]
        view_index = model["accessors"][index]["bufferView"]
        view = model["bufferViews"][view_index]
        assert view == source["bufferViews"][view_index]
        start, length = view.get("byteOffset", 0), view["byteLength"]
        assert bilateral.binary[start:start + length] == combined.binary[start:start + length]
    assert source["nodes"][:len(model["nodes"])] == model["nodes"]
    assert source["cameras"][:len(model["cameras"])] == model["cameras"]
    additional_nodes = source["nodes"][len(model["nodes"]):]
    assert all("camera" in node and "children" not in node for node in additional_nodes)
    for old_scene, new_scene in zip(model["scenes"], source["scenes"], strict=True):
        assert new_scene["nodes"][:len(old_scene["nodes"])] == old_scene["nodes"]
        assert all(index >= len(model["nodes"]) for index in new_scene["nodes"][len(old_scene["nodes"]):])
        old_scene["nodes"] = new_scene["nodes"]
    assert all(channel["target"]["node"] in model["skins"][0]["joints"] for channel in single["channels"])
    model["nodes"].extend(additional_nodes)
    model["cameras"] = source["cameras"]

    binary = bytearray(bilateral.binary)
    view_indexes, accessor_indexes = {}, {}
    for sampler in single["samplers"]:
        for field in ("input", "output"):
            old_accessor_index = sampler[field]
            if old_accessor_index not in accessor_indexes:
                accessor = source["accessors"][old_accessor_index].copy()
                view_index = accessor["bufferView"]
                if view_index not in view_indexes:
                    view = source["bufferViews"][view_index].copy()
                    assert view["buffer"] == 0 and "target" not in view and "byteStride" not in view
                    start, length = view.get("byteOffset", 0), view["byteLength"]
                    assert start % 4 == 0 and length % 4 == 0 and start + length <= len(combined.binary)
                    view["byteOffset"] = len(binary)
                    binary.extend(combined.binary[start:start + length])
                    view_indexes[view_index] = len(model["bufferViews"])
                    model["bufferViews"].append(view)
                assert "sparse" not in accessor and accessor["componentType"] == 5126
                accessor["bufferView"] = view_indexes[view_index]
                accessor_indexes[old_accessor_index] = len(model["accessors"])
                model["accessors"].append(accessor)
            sampler[field] = accessor_indexes[old_accessor_index]

    model["animations"].append(single)
    model["buffers"][0]["byteLength"] = len(binary)
    manifest = json.dumps(model, ensure_ascii=False, separators=(",", ":")).encode()
    manifest += b" " * (-len(manifest) % 4)
    chunks = struct.pack("<I4s", len(manifest), b"JSON") + manifest + struct.pack("<I4s", len(binary), b"BIN\0") + binary
    output_path.write_bytes(struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks)
