#!/usr/bin/env python3
"""Share the squat avatar with the original band knee-extension scene."""

import argparse
import json
import struct
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

from verify_pushup import Asset

SCENE = "Band terminal knee extension"
MOTION_ID = "oedb-2494"
AVATAR = "Knit training kit avatar"
PROPS = {"Elastic knee band", "Fixed knee-height band anchor"}


def scene_nodes(model, roots):
    for node in roots:
        yield node
        yield from scene_nodes(model, model["nodes"][node].get("children", []))


def encode_glb(model, binary, *, ensure_ascii=False):
    assert len(binary) % 4 == 0
    model["buffers"][0]["byteLength"] = len(binary)
    manifest = json.dumps(model, ensure_ascii=ensure_ascii, separators=(",", ":")).encode()
    manifest += b" " * (-len(manifest) % 4)
    chunks = struct.pack("<I4s", len(manifest), b"JSON") + manifest + struct.pack("<I4s", len(binary), b"BIN\0") + binary
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks


def unpack_default_squat(asset):
    """Return the unmodified squat GLB from the append-only shared scene layout."""
    model = deepcopy(asset.model)
    assert model["scene"] == 0
    if len(model["scenes"]) > 1:
        assert [scene["name"] for scene in model["scenes"]] == ["Scene", SCENE]
        original_nodes = set(scene_nodes(model, model["scenes"][0]["nodes"]))
        assert original_nodes == set(range(len(original_nodes)))
        variant_nodes = set(scene_nodes(model, model["scenes"][1]["nodes"]))
        assert not original_nodes & variant_nodes
        model["scenes"] = model["scenes"][:1]
        model["nodes"] = model["nodes"][:len(original_nodes)]
        model["animations"] = [clip for clip in model["animations"]
                               if all(channel["target"]["node"] in original_nodes for channel in clip["channels"])]
        assert len(model["animations"]) == 1

        def prefix(field, indexes):
            count = max(indexes) + 1
            model[field] = model[field][:count]

        for field, collection in (("camera", "cameras"), ("mesh", "meshes"), ("skin", "skins")):
            prefix(collection, {node[field] for node in model["nodes"] if field in node})
        primitives = [primitive for mesh in model["meshes"] for primitive in mesh["primitives"]]
        prefix("materials", {primitive["material"] for primitive in primitives})
        accessors = {matrix["inverseBindMatrices"] for matrix in model["skins"]}
        for primitive in primitives:
            accessors.update((*primitive["attributes"].values(), primitive["indices"]))
        for sampler in model["animations"][0]["samplers"]:
            accessors.update((sampler["input"], sampler["output"]))
        prefix("accessors", accessors)
        prefix("bufferViews", {accessor["bufferView"] for accessor in model["accessors"]})
    last_view_end = max(view.get("byteOffset", 0) + view["byteLength"] for view in model["bufferViews"])
    binary_end = last_view_end + (-last_view_end % 4)
    return encode_glb(model, asset.binary[:binary_end], ensure_ascii=True)


def copy_buffer_views(model, source, binary):
    views = {}
    accessors = {}

    def accessor_index(index):
        if index not in accessors:
            accessor = source.model["accessors"][index].copy()
            assert "sparse" not in accessor
            view_index = accessor["bufferView"]
            if view_index not in views:
                view = source.model["bufferViews"][view_index].copy()
                start = view.get("byteOffset", 0)
                end = start + view["byteLength"]
                assert view["buffer"] == 0 and end <= len(source.binary)
                binary.extend(b"\0" * (-len(binary) % 4))
                view["byteOffset"] = len(binary)
                binary.extend(source.binary[start:end])
                views[view_index] = len(model["bufferViews"])
                model["bufferViews"].append(view)
            accessor["bufferView"] = views[view_index]
            accessors[index] = len(model["accessors"])
            model["accessors"].append(accessor)
        return accessors[index]

    return accessor_index


def prove_shared_avatar(base, source):
    old, new = base.model, source.model
    assert len(old["skins"]) == len(new["skins"]) == 1 and old["skins"] == new["skins"]
    assert old["meshes"][0] == new["meshes"][0]
    joint_count = len(old["skins"][0]["joints"])
    assert old["nodes"][:joint_count] == new["nodes"][:joint_count]
    for model in (old, new):
        assert model["nodes"][joint_count + 1]["name"] == AVATAR
    assert old["nodes"][joint_count + 1] == new["nodes"][joint_count + 1]
    assert {key: value for key, value in old["nodes"][joint_count].items() if key != "extras"} == {
        key: value for key, value in new["nodes"][joint_count].items() if key != "extras"
    }
    accessors = {old["skins"][0]["inverseBindMatrices"]}
    for primitive in old["meshes"][0]["primitives"]:
        accessors.update((*primitive["attributes"].values(), primitive["indices"]))
    for index in accessors:
        assert old["accessors"][index] == new["accessors"][index]
        view_id = old["accessors"][index]["bufferView"]
        view = old["bufferViews"][view_id]
        assert view == new["bufferViews"][view_id]
        start = view.get("byteOffset", 0)
        end = start + view["byteLength"]
        assert base.binary[start:end] == source.binary[start:end]


def combine_standing_demos(squat, knee_extension, output):
    original = Asset(squat)
    base = Asset(SimpleNamespace(read_bytes=lambda: unpack_default_squat(original)))
    source = Asset(knee_extension)
    prove_shared_avatar(base, source)
    model = base.model
    clip = deepcopy(source.model["animations"][0])
    assert len(model["animations"]) == len(source.model["animations"]) == 1
    assert clip["extras"]["motion_id"] == MOTION_ID
    assert all(channel["target"]["node"] in model["skins"][0]["joints"] for channel in clip["channels"])
    assert all(len(item["scenes"]) == 1 and len(item["buffers"]) == 1 and "uri" not in item["buffers"][0]
               for item in (model, source.model))
    binary = bytearray(base.binary)
    copy_accessor = copy_buffer_views(model, source, binary)

    joint_count = len(model["skins"][0]["joints"])
    rig_and_avatar = joint_count + 2
    new_nodes = {index: len(model["nodes"]) + index for index in range(rig_and_avatar)}
    source_skin = deepcopy(source.model["skins"][0])
    source_skin["joints"] = [new_nodes[index] for index in source_skin["joints"]]
    model["skins"].append(source_skin)
    source_skin_index = len(model["skins"]) - 1
    # Keep one mesh and inverse-bind stream, with a different skeleton in each scene.
    for node in deepcopy(source.model["nodes"][:rig_and_avatar]):
        if "children" in node:
            node["children"] = [new_nodes[index] for index in node["children"]]
        if "skin" in node:
            node["skin"] = source_skin_index
        model["nodes"].append(node)
    for sampler in clip["samplers"]:
        for field in ("input", "output"):
            sampler[field] = copy_accessor(sampler[field])
    for channel in clip["channels"]:
        channel["target"]["node"] = new_nodes[channel["target"]["node"]]
    model["animations"].append(clip)

    roots = [new_nodes[joint_count], new_nodes[joint_count + 1]]
    additions = [deepcopy(source.model["nodes"][index]) for index in source.model["scenes"][0]["nodes"]
                 if index not in new_nodes]
    assert len(additions) == 5
    assert {node["name"] for node in additions if "mesh" in node} == PROPS
    for node in additions:
        assert "children" not in node
        if "camera" in node:
            model["cameras"].append(deepcopy(source.model["cameras"][node["camera"]]))
            node["camera"] = len(model["cameras"]) - 1
        else:
            mesh = deepcopy(source.model["meshes"][node["mesh"]])
            for primitive in mesh["primitives"]:
                material = source.model["materials"][primitive["material"]]
                assert {key: value for key, value in material.items() if key != "name"} == {
                    key: value for key, value in model["materials"][0].items() if key != "name"
                }
                primitive["material"] = 0
                primitive["attributes"] = {key: copy_accessor(value) for key, value in primitive["attributes"].items()}
                primitive["indices"] = copy_accessor(primitive["indices"])
            model["meshes"].append(mesh)
            node["mesh"] = len(model["meshes"]) - 1
            if "skin" in node:
                node["skin"] = source_skin_index
        roots.append(len(model["nodes"]))
        model["nodes"].append(node)
    model["scenes"].append({"name": SCENE, "nodes": roots})

    binary.extend(b"\0" * (-len(binary) % 4))
    output.write_bytes(encode_glb(model, binary))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("squat", type=Path, help="Original squat GLB or the existing shared GLB")
    parser.add_argument("knee_extension", type=Path)
    parser.add_argument("output", type=Path)
    paths = parser.parse_args()
    combine_standing_demos(paths.squat, paths.knee_extension, paths.output)
