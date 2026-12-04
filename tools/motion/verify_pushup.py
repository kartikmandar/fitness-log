#!/usr/bin/env python3
"""Read the exported rig and check the animated palm and toe contacts."""

from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
import json
from math import acos, degrees, dist, isfinite, sqrt
from pathlib import Path
import struct

DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/push-up.glb"
COMPONENTS = {5121: "B", 5123: "H", 5125: "I", 5126: "f"}
DIMENSIONS = {"SCALAR": 1, "VEC3": 3, "VEC4": 4, "MAT4": 16}
CONTACTS = ("Palm.R", "Palm.L", "Toe contact.R", "Toe contact.L")
CAMERAS = {"front": "Front · foot end", "side": "Side · right"}


def combine(a, b):
    return tuple(x + y for x, y in zip(a, b))


def rotate(q, vector):
    x, y, z, w = q
    a, b, c = vector
    cross = (y * c - z * b, z * a - x * c, x * b - y * a)
    u, v, t = cross
    return (a + 2 * (w * u + y * t - z * v),
            b + 2 * (w * v + z * u - x * t),
            c + 2 * (w * t + x * v - y * u))


def multiply(q, r):
    x, y, z, w = q
    a, b, c, d = r
    return (w * a + x * d + y * c - z * b,
            w * b - x * c + y * d + z * a,
            w * c + x * b - y * a + z * d,
            w * d - x * a - y * b - z * c)


def rotation_rows(rotation):
    axes = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    return tuple(zip(*(rotate(rotation, axis) for axis in axes)))


def vertices_by_joint(bind_vertices):
    grouped = defaultdict(set)
    for joint, point in bind_vertices:
        # A vertex may be split into several copies by the cel palette.
        grouped[joint].add(point)
    return grouped


def inverse_bind_point(matrix, point):
    x, y, z = point
    return tuple(matrix[i] * x + matrix[i + 4] * y + matrix[i + 8] * z + matrix[i + 12] for i in range(3))


def angle_between(a, b, c):
    u = tuple(x - y for x, y in zip(a, b))
    v = tuple(x - y for x, y in zip(c, b))
    cosine = sum(x * y for x, y in zip(u, v)) / (sqrt(sum(x * x for x in u)) * sqrt(sum(x * x for x in v)))
    return degrees(acos(max(-1, min(1, cosine))))


class Asset:
    def __init__(self, path):
        data = path.read_bytes()
        magic, version, size = struct.unpack_from("<4sII", data)
        assert (magic, version, size) == (b"glTF", 2, len(data)), "Expected a glTF 2.0 binary"
        json_size, label = struct.unpack_from("<I4s", data, 12)
        assert label == b"JSON"
        self.model = json.loads(data[20:20 + json_size])
        binary_offset = 20 + json_size
        bin_size, label = struct.unpack_from("<I4s", data, binary_offset)
        assert label == b"BIN\0" and bin_size == len(data) - binary_offset - 8
        self.binary = data[binary_offset + 8:]
        self.digest = sha256(data).hexdigest()
        self.bytes = len(data)

    def accessor(self, index):
        entry = self.model["accessors"][index]
        view = self.model["bufferViews"][entry["bufferView"]]
        assert view["buffer"] == 0 and "sparse" not in entry
        format_code = "<" + str(DIMENSIONS[entry["type"]]) + COMPONENTS[entry["componentType"]]
        layout = struct.Struct(format_code)
        stride = view.get("byteStride", layout.size)
        offset = view.get("byteOffset", 0) + entry.get("byteOffset", 0)
        values = [layout.unpack_from(self.binary, offset + stride * item) for item in range(entry["count"])]
        assert all(isfinite(number) for value in values for number in value), f"Nonfinite accessor {index}"
        return values

    def track(self, sampler):
        times = tuple(value[0] for value in self.accessor(sampler["input"]))
        values = self.accessor(sampler["output"])
        assert len(times) == len(values) and times[0] == 0
        assert all(a < b for a, b in zip(times, times[1:]))
        mode = sampler.get("interpolation", "LINEAR")
        assert mode in {"LINEAR", "STEP"}
        return times, values, mode

    @staticmethod
    def track_value(track, seconds, rotation):
        times, values, mode = track
        index = max(0, bisect_right(times, seconds + 0.000001) - 1)
        if index == len(times) - 1 or mode == "STEP" or seconds <= times[index]:
            return values[index]
        # At blended times use shortest-arc normalized interpolation for the
        # tiny (< 2°) adjacent quaternion intervals in this 30 Hz asset.
        fraction = (seconds - times[index]) / (times[index + 1] - times[index])
        start, end = values[index:index + 2]
        if rotation and sum(a * b for a, b in zip(start, end)) < 0:
            end = tuple(-x for x in end)
        result = tuple(a + (b - a) * fraction for a, b in zip(start, end))
        if rotation:
            magnitude = sqrt(sum(x * x for x in result))
            return tuple(x / magnitude for x in result)
        return result

    def sample(self, tracks, seconds):
        model = self.model
        result = {}

        def visit(index, offset, orientation):
            node = model["nodes"][index]
            assert "matrix" not in node, "This verifier expects a TRS bone hierarchy"
            translation = node.get("translation", [0, 0, 0])
            rotation = node.get("rotation", [0, 0, 0, 1])
            for kind, default in (("scale", node.get("scale", [1, 1, 1])), ("translation", translation), ("rotation", rotation)):
                track = tracks.get((index, kind))
                value = self.track_value(track, seconds, kind == "rotation") if track else default
                if kind == "scale":
                    assert all(abs(n - 1) < 0.0001 for n in value), "Expected an unscaled rig"
                elif kind == "translation":
                    translation = value
                else:
                    rotation = value
            position = combine(offset, rotate(orientation, translation))
            heading = multiply(orientation, rotation)
            result[index] = (position, heading)
            for child in node.get("children", []):
                visit(child, position, heading)

        for root in model["scenes"][model["scene"]]["nodes"]:
            visit(root, (0, 0, 0), (0, 0, 0, 1))
        return result


def camera_bounds(asset, tracks, bind_vertices, indexes, cameras=CAMERAS, *, duration=4.0, weighted=()):
    vertices = vertices_by_joint(bind_vertices)
    result = {key: [float("inf"), float("inf"), float("-inf"), float("-inf")] for key in cameras}
    for frame in range(round(60 * duration) + 1):
        poses = asset.sample(tracks, frame / 60)
        blended = [skin_point(bind, poses) for bind in weighted]
        for key, name in cameras.items():
            center, (x, y, z, w) = poses[indexes[name]]
            inverse = (-x, -y, -z, w)
            left, bottom, right, top = result[key]
            for joint, points in vertices.items():
                position, orientation = poses[joint]
                local_origin = tuple(value - origin for value, origin in zip(position, center))
                offset_x, offset_y, _ = rotate(inverse, local_origin)
                (xx, xy, xz), (yx, yy, yz), _ = rotation_rows(multiply(inverse, orientation))
                for vx, vy, vz in points:
                    horizontal = offset_x + xx * vx + xy * vy + xz * vz
                    vertical = offset_y + yx * vx + yy * vy + yz * vz
                    left = min(left, horizontal)
                    bottom = min(bottom, vertical)
                    right = max(right, horizontal)
                    top = max(top, vertical)
            for point in blended:
                horizontal, vertical, _ = rotate(inverse, tuple(value - origin for value, origin in zip(point, center)))
                left, bottom = min(left, horizontal), min(bottom, vertical)
                right, top = max(right, horizontal), max(top, vertical)
            result[key] = [left, bottom, right, top]
    return {key: dict(zip(("left", "bottom", "right", "top"), (round(value, 6) for value in bounds)))
            for key, bounds in result.items()}


@dataclass(frozen=True)
class Repetition:
    asset: Asset
    indexes: dict
    tracks: dict
    poses: list
    joints: list
    vertices: list
    triangle_count: int
    skin: list


def load_repetition(path, motion_id, *, duration=4.0, joint_count=18, camera_count=3,
                    smooth_skin=False, closed_cycle=True, frame_rate=30,
                    animation_name=None, expected_animations=None):
    asset = Asset(path)
    model = asset.model
    indexes = {node["name"]: i for i, node in enumerate(model["nodes"])}
    animations = model["animations"]
    if expected_animations is None:
        assert len(animations) == 1 and animation_name is None, "Expected one animation"
        animation, = animations
    else:
        assert tuple(entry.get("name") for entry in animations) == expected_animations, "Unexpected animation names or order"
        assert animation_name in expected_animations and expected_animations.count(animation_name) == 1
        animation = animations[expected_animations.index(animation_name)]
    animation_id = animation.get("extras", {}).get("motion_id") if expected_animations is not None else None
    if animation_id is None:
        assert any(node.get("extras", {}).get("motion_id") == motion_id for node in model["nodes"]), "Wrong motion asset"
    else:
        assert animation_id == motion_id, "Wrong motion animation"
    assert len(model["skins"]) == 1
    assert len(model["cameras"]) == camera_count
    assert all(camera["type"] == "orthographic" for camera in model["cameras"])
    assert "KHR_materials_unlit" in model["extensionsUsed"]
    assert not model.get("images") and "uri" not in model["buffers"][0], "All prototype media is original geometry"
    primitive = model["meshes"][0]["primitives"][0]
    attributes = primitive["attributes"]
    positions = asset.accessor(attributes["POSITION"])
    weights = asset.accessor(attributes["WEIGHTS_0"])
    vertex_joints = asset.accessor(attributes["JOINTS_0"])
    colors = asset.accessor(attributes["COLOR_0"])
    indices = asset.accessor(primitive["indices"])
    assert len(positions) == len(weights) == len(vertex_joints) == len(colors)
    assert all(0 <= index < len(positions) for index, in indices)
    skin = model["skins"][0]
    inverse_binds = asset.accessor(skin["inverseBindMatrices"])
    assert len(skin["joints"]) == len(inverse_binds) == joint_count

    tracks = {(channel["target"]["node"], channel["target"]["path"]): asset.track(animation["samplers"][channel["sampler"]])
              for channel in animation["channels"]}
    frame_count = round(frame_rate * duration) + 1
    encoded_duration, = struct.unpack("<f", struct.pack("<f", duration))
    assert max(times[-1] for times, _, _ in tracks.values()) == encoded_duration
    assert any(len(times) == frame_count for times, _, _ in tracks.values())
    poses = [asset.sample(tracks, frame / frame_rate) for frame in range(frame_count)]
    if closed_cycle:
        for joint in skin["joints"]:
            position, rotation = poses[0][joint]
            assert dist(position, poses[-1][joint][0]) < .001
            assert abs(sum(a * b for a, b in zip(rotation, poses[-1][joint][1]))) > .99999

    rigid, bindings = [], []
    for position, joints, weight in zip(positions, vertex_joints, weights, strict=True):
        assert smooth_skin or weight == (1, 0, 0, 0), "Expected rigid segment skinning"
        assert abs(sum(weight) - 1) < .00001 and all(0 <= amount <= 1 for amount in weight)
        binds = tuple((skin["joints"][joint], inverse_bind_point(inverse_binds[joint], position), amount)
                      for joint, amount in zip(joints, weight, strict=True) if amount > 0)
        if len(binds) == 1:
            rigid.append(binds[0][:2])
        if smooth_skin:
            bindings.append(binds)
    return Repetition(asset, indexes, tracks, poses, skin["joints"], rigid, len(indices) // 3, bindings)


def skin_point(bind, poses):
    world = [0.0, 0.0, 0.0]
    for joint, point, weight in bind:
        origin, rotation = poses[joint]
        for axis, value in enumerate(combine(origin, rotate(rotation, point))):
            world[axis] += value * weight
    return tuple(world)


def verify_weighted_surfaces(repetition):
    model = repetition.asset.model
    primitive = model["meshes"][0]["primitives"][0]
    indices = [index for index, in repetition.asset.accessor(primitive["indices"])]
    vertices = repetition.skin
    blends = [index for index, bind in enumerate(vertices) if len(bind) > 1]
    assert len(blends) >= 450, "Require the surface to use substantial blended joint regions"
    edge_faces = Counter()
    for offset in range(0, len(indices), 3):
        a, b, c = indices[offset:offset + 3]
        for first, last in ((a, b), (a, c), (b, c)):
            edge_faces[tuple(sorted((first, last)))] += 1
    assert all(count == 2 for count in edge_faces.values()), "Surface tears or has non-manifold edges"
    neighbors = defaultdict(list)
    for first, last in edge_faces:
        neighbors[first].append(last)
        neighbors[last].append(first)
    for torso, limbs in (("Spine", ("Upper arm.R", "Upper arm.L")), ("Pelvis", ("Thigh.R", "Thigh.L"))):
        required = {repetition.indexes[name] for name in (torso, *limbs)}
        start = next(index for index, bind in enumerate(vertices)
                     if len(bind) == 1 and bind[0][0] == repetition.indexes[torso])
        reachable = set()
        pending = [start]
        while pending:
            index = pending.pop()
            if index not in reachable:
                reachable.add(index)
                pending.extend(neighbors[index])
        connected_joints = {vertices[index][0][0] for index in reachable if len(vertices[index]) == 1}
        assert required <= connected_joints, f"The {torso} surface needs to connect both limb surfaces"

    regions = [(f"{first}.{side}", f"{last}.{side}") for side in "RL" for first, last in (
        ("Upper arm", "Forearm"), ("Thigh", "Shin"), ("Forearm", "Palm"), ("Shoe", "Toe contact"),
    )]
    regions.extend((first, f"{last}.{side}") for side in "RL"
                   for first, last in (("Pelvis", "Thigh"), ("Spine", "Upper arm")))
    influences = [{joint for joint, _, _ in bind} for bind in vertices]
    for first, last in regions:
        pair = {repetition.indexes[first], repetition.indexes[last]}
        assert sum(influence == pair for influence in influences) >= 30, f"Need a continuous weighted {first} to {last} region"

    setup = repetition.poses[0]
    rest_points = [skin_point(bind, setup) for bind in vertices]
    deforming = [(a, b, dist(rest_points[a], rest_points[b])) for a, b in edge_faces
                 if len(vertices[a]) > 1 or len(vertices[b]) > 1]
    assert all(length > .00025 for _, _, length in deforming), "A rest edge is degenerate"
    max_expansion, min_length, floor = 1, 1, float("inf")
    palm_vertices = [[index for index, bind in enumerate(vertices) if len(bind) == 1 and bind[0][0] == joint]
                     for joint in (repetition.indexes["Palm.R"], repetition.indexes["Palm.L"])]
    palm_width, palm_length = float("inf"), float("inf")
    bounds_vertices = [vertices[index] for index in blends]
    for frame in range(241):
        pose = repetition.asset.sample(repetition.tracks, frame / 60)
        points = [skin_point(bind, pose) for bind in vertices]
        ratios = [dist(points[a], points[b]) / length for a, b, length in deforming]
        max_expansion = max(max_expansion, max(ratios))
        min_length = min(min_length, min(ratios))
        floor = min(floor, *(point[1] for point in points))
        for group in palm_vertices:
            planted = [points[index] for index in group if points[index][1] <= .002]
            assert len(planted) >= 20, "The palm and fingers need real floor contact across the hand"
            x, _, front = zip(*planted, strict=True)
            palm_width = min(palm_width, max(x) - min(x))
            palm_length = min(palm_length, max(front) - min(front))
    assert floor > -.003, f"Animated skin crossed floor by {-floor * 1000:.2f} mm"
    assert max_expansion < 2.4 and min_length > .12, f"Visible stretch or collapse ({min_length:.2f} to {max_expansion:.2f}×)"
    assert palm_width >= .066 and palm_length >= .088, "Support is concentrated at the fingertips"
    return bounds_vertices, {
        "weightedVertices": len(blends),
        "continuousJointRegions": len(regions),
        "sampledSkinEdgeScale": [round(min_length, 3), round(max_expansion, 3)],
        "minimumSkinHeightMm": round(1000 * floor, 3),
        "palmContactSpanMm": [round(1000 * palm_width, 3), round(1000 * palm_length, 3)],
    }


def contact_clearance(repetition, contact_names):
    anchors = [repetition.indexes[name] for name in contact_names]
    samples = repetition.poses
    worst_drift = max(dist(samples[0][joint][0], pose[joint][0]) for pose in samples for joint in anchors)
    assert worst_drift < .001, "A planted contact moved by 1 mm or more"

    vertices = vertices_by_joint(repetition.vertices)
    greatest_contact_height = float("-inf")
    for frame, poses in enumerate(samples):
        heights = {}
        for joint, points in vertices.items():
            position, rotation = poses[joint]
            ax, ay, az = rotation_rows(rotation)[1]
            heights[joint] = position[1] + min(ax * x + ay * y + az * z for x, y, z in points)
        assert min(heights.values()) > -.003, f"Mesh crosses the floor plane at frame {frame}"
        greatest_contact_height = max(greatest_contact_height, *(heights[joint] for joint in anchors))
    assert greatest_contact_height < .003, "A planted contact floats more than 3 mm from the floor"
    return worst_drift, greatest_contact_height


def verify(path, bounds_output=None):
    repetition = load_repetition(path, "floor-push-up", smooth_skin=True)
    asset = repetition.asset
    indexes = repetition.indexes
    poses = repetition.poses
    worst_drift, greatest_contact_height = contact_clearance(repetition, CONTACTS)
    blended, skin_report = verify_weighted_surfaces(repetition)
    metadata = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == "floor-push-up")
    phases = metadata["coach"]
    assert [(name, phase["start"]) for name, phase in phases.items()] == [
        ("setup", 0), ("lower", .4), ("bottom", 1.9), ("press", 2.3), ("reset", 3.6),
    ]
    assert all(phase["cue"].strip() for phase in phases.values())

    elbow_ranges = {}
    for side in ("R", "L"):
        joints = [indexes[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm")]
        points = [[pose[joint][0] for joint in joints] for pose in poses]
        top, bottom = angle_between(*points[0]), angle_between(*points[60])
        assert top > 155 and 75 < bottom < 105, f"Unexpected elbow excursion on {side} ({top:.1f}° / {bottom:.1f}°)"
        assert max(abs(dist(shoulder, elbow) - .309) for shoulder, elbow, palm in points) < .001
        assert max(abs(dist(elbow, palm) - .270) for shoulder, elbow, palm in points) < .001
        elbow_ranges[side] = [round(top, 2), round(bottom, 2)]
        hip, knee, ankle = [indexes[f"{name}.{side}"] for name in ("Thigh", "Shin", "Shoe")]
        for pose in poses:
            assert angle_between(*(pose[joint][0] for joint in (hip, knee, ankle))) > 175
            assert angle_between(*(pose[joint][0] for joint in (joints[0], hip, knee))) > 168

    if bounds_output:
        bounds = camera_bounds(asset, repetition.tracks, repetition.vertices, indexes, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")

    return {
        "bytes": asset.bytes,
        "sha256": asset.digest,
        "jointCount": len(repetition.joints),
        "triangleCount": repetition.triangle_count,
        "animationSamples": len(poses),
        **skin_report,
        "animationSeconds": 4.0,
        "worstJointContactDriftMm": round(1000 * worst_drift, 5),
        "greatestContactHeightMm": round(1000 * greatest_contact_height, 3),
        "topAndBottomElbowDegrees": elbow_ranges
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path, help="Write full-rep projected bounds for the web viewer")
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))


if __name__ == "__main__":
    main()
