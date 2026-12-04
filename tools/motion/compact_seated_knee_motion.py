#!/usr/bin/env python3
"""Remove numerical zero noise from the exported seated knee models."""

import argparse
import json
from pathlib import Path
import struct


MOTION_IDS = {"oedb-2495", "oedb-369"}
ZERO_TOLERANCE = 1e-10
FLOAT_ZERO = b"\0" * 4
OUTPUT_COMPONENTS = {"rotation": ("VEC4", 4), "translation": ("VEC3", 3)}


def compact_seated_knee_asset(path):
    data = bytearray(path.read_bytes())
    magic, version, file_size, json_size, json_type = struct.unpack_from("<4sIIII", data)
    if (magic, version, file_size, json_type) != (b"glTF", 2, len(data), 0x4E4F534A):
        raise ValueError(f"{path}: expected a complete glTF 2.0 binary")
    model = json.loads(data[20:20 + json_size])
    binary_size, binary_type = struct.unpack_from("<II", data, 20 + json_size)
    binary_start = 28 + json_size
    if binary_type != 0x004E4942 or binary_start + binary_size != len(data):
        raise ValueError(f"{path}: expected one embedded binary chunk")
    if not any(node.get("extras", {}).get("motion_id") in MOTION_IDS for node in model["nodes"]):
        raise ValueError(f"{path}: expected a seated knee animation")

    animation, = model["animations"]
    processed = set()
    for channel in animation["channels"]:
        target = channel["target"]["path"]
        if target not in OUTPUT_COMPONENTS:
            continue
        sampler = animation["samplers"][channel["sampler"]]
        index = sampler["output"]
        output = model["accessors"][index]
        if output["count"] <= 2 or index in processed:
            continue
        processed.add(index)
        value_type, components = OUTPUT_COMPONENTS[target]
        view = model["bufferViews"][output["bufferView"]]
        if (output["type"] != value_type or output["componentType"] != 5126
                or "sparse" in output or "target" in view or "byteStride" in view
                or view["buffer"] != 0):
            raise ValueError(f"{path}: expected a packed float animation output")
        offset = output.get("byteOffset", 0)
        length = output["count"] * components * 4
        view_start = view.get("byteOffset", 0)
        if offset + length > view["byteLength"] or view_start + view["byteLength"] > binary_size:
            raise ValueError(f"{path}: animation output outside its binary buffer view")
        start = binary_start + view_start + offset
        # The rig solver leaves small numerical residues on axes that are
        # effectively zero. Keep the key times and every meaningful component.
        for value_offset in range(start, start + length, 4):
            value, = struct.unpack_from("<f", data, value_offset)
            if abs(value) < ZERO_TOLERANCE:
                data[value_offset:value_offset + 4] = FLOAT_ZERO
    path.write_bytes(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="+", type=Path)
    for asset in parser.parse_args().asset:
        compact_seated_knee_asset(asset)
