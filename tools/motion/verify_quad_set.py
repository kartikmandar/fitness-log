#!/usr/bin/env python3
"""Verify the quad set's ankle pivot, minimal extension, and deformed towel contact."""

import argparse
from dataclasses import dataclass
import gzip
import json
from math import dist
from pathlib import Path

from verify_heel_slide import CAMERAS, verify_supine_knee_cameras
from verify_pushup import angle_between, camera_bounds, combine, inverse_bind_point, load_repetition, rotate, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/quad-set.glb"
MOTION_ID = "quad-set"
DURATION = 8.0


@dataclass(frozen=True)
class Mesh:
    index: int
    model: dict
    primitive: dict
    positions: list
    faces: list


def mesh_data(clip, name):
    index = clip.indexes[name]
    model = clip.asset.model
    mesh = model["meshes"][model["nodes"][index]["mesh"]]
    primitive, = mesh["primitives"]
    positions = clip.asset.accessor(primitive["attributes"]["POSITION"])
    indices = [value for value, in clip.asset.accessor(primitive["indices"])]
    faces = list(zip(indices[::3], indices[1::3], indices[2::3], strict=True))
    return Mesh(index, mesh, primitive, positions, faces)


def morph_data(clip, data, label):
    assert data.model["extras"]["targetNames"] == [label] and data.model["weights"] == [0]
    target, = data.primitive["targets"]
    deltas = clip.asset.accessor(target["POSITION"])
    assert len(deltas) == len(data.positions) and (data.index, "weights") in clip.tracks
    return deltas, clip.tracks[data.index, "weights"]


def slice_edges(positions, faces, plane):
    slices = []
    for triangle in faces:
        edges = []
        for a, b in zip(triangle, triangle[1:] + triangle[:1], strict=True):
            low, high = positions[a][0], positions[b][0]
            if min(low, high) < plane < max(low, high):
                edges.append((a, b, (plane - low) / (high - low)))
        if edges:
            assert len(edges) == 2
            slices.append(edges)
    return slices


def slice_profile(edges, vertex):
    section = []
    for cross in edges:
        points = []
        for a, b, amount in cross:
            _, y1, z1 = vertex(a)
            _, y2, z2 = vertex(b)
            points.append((z1 + (z2 - z1) * amount, y1 + (y2 - y1) * amount))
        section.append(sorted(points))
    return section


def heights_at(section, depth):
    return [y1 + (y2 - y1) * (depth - z1) / (z2 - z1)
            for (z1, y1), (z2, y2) in section if z1 <= depth < z2]


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, camera_count=4)
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    phases = metadata["coach"]
    expected_order = ["setup", "press", "hold", "release", "reset"]
    assert sorted(phases, key=lambda phase: phases[phase]["start"]) == expected_order
    press, hold, release, reset = (round(60 * phases[name]["start"]) for name in expected_order[1:])
    assert release - hold == 300 and all(phase["cue"].strip() for phase in phases.values())

    indexes = clip.indexes
    start = clip.poses[0]
    vertices = vertices_by_joint(clip.vertices)
    avatar = mesh_data(clip, "Training avatar")
    towel = mesh_data(clip, "Small rolled towel")
    mat = mesh_data(clip, "Exercise mat")
    avatar_deltas, thigh_track = morph_data(clip, avatar, "Right thigh engages")
    towel_deltas, towel_track = morph_data(clip, towel, "Towel compression")
    assert start[mat.index] == start[towel.index] == ((0, 0, 0), (0, 0, 0, 1))
    assert max(y for _, y, _ in mat.positions) == 0
    changed = [length for (joint, _), delta in zip(clip.vertices, avatar_deltas, strict=True)
               if (length := dist(delta, (0, 0, 0))) > 1e-6 and joint == indexes["Thigh.R"]]
    assert len(changed) == sum(dist(delta, (0, 0, 0)) > 1e-6 for delta in avatar_deltas)
    assert len(changed) > 30 and .003 < max(changed) < .006

    def world(pose, joint, point):
        origin, rotation = pose[joint]
        return combine(origin, rotate(rotation, point))

    def nearest(joint, point):
        actual = min(vertices[joint], key=lambda vertex: dist(point, vertex))
        assert dist(actual, point) < 1e-5, "Expected a real sole vertex"
        return actual

    heel_joint = indexes["Toe contact.R"]
    heel = nearest(heel_joint, (0, -.129, -.016))
    heel_home = world(start, heel_joint, heel)
    left = indexes["Toe contact.L"]
    planted_left = [nearest(left, point) for point in ((0, -.097, -.026), (0, .103, -.026))]
    active = {indexes[name] for name in ("Thigh.R", "Shin.R", "Shoe.R", "Toe contact.R")}
    stationary = set(clip.joints) - active
    active_thigh, active_shin = indexes["Thigh.R"], indexes["Shin.R"]
    active_faces = [face for face in avatar.faces
                    if all(clip.vertices[index][0] in (active_thigh, active_shin) for index in face)]
    slices = [start[active_shin][0][0] + distance for distance in (-.023, .0025, .020)]
    skin_edges = [slice_edges(avatar.positions, active_faces, slice_x) for slice_x in slices]
    towel_edges = [slice_edges(towel.positions, towel.faces, slice_x) for slice_x in slices]
    roll_depth = sum(minmax(towel.positions, 2)) / 2
    depths = [roll_depth + offset * .002 for offset in range(-22, 23)]

    right_knee_height, knee_flexion, roll_heights, roll_widths = [], [], [], []
    heel_drift, foot_clearance, body_drift = 0, 0, 0
    peak_gaps = []
    for frame in range(round(60 * DURATION) + 1):
        seconds = frame / 60
        pose = clip.asset.sample(clip.tracks, seconds)
        assert pose[mat.index] == start[mat.index] and pose[towel.index] == start[towel.index]
        for joint in stationary:
            body_drift = max(body_drift, dist(pose[joint][0], start[joint][0]))
            assert abs(sum(a * b for a, b in zip(pose[joint][1], start[joint][1]))) > .99999
        current_heel = world(pose, heel_joint, heel)
        heel_drift = max(heel_drift, dist(heel_home, current_heel))
        foot_clearance = max(foot_clearance, abs(current_heel[1]), *(abs(world(pose, left, p)[1]) for p in planted_left))
        assert min(world(pose, heel_joint, point)[1] for point in vertices[heel_joint]) > -.001

        hip, knee, ankle = [pose[indexes[f"{name}.R"]][0] for name in ("Thigh", "Shin", "Shoe")]
        assert max(hip[0], knee[0], ankle[0]) - min(hip[0], knee[0], ankle[0]) < .001
        assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
        assert angle_between(*(pose[indexes[f"{name}.L"]][0] for name in ("Thigh", "Shin", "Shoe"))) < 130
        right_knee_height.append(knee[1])
        knee_flexion.append(180 - angle_between(hip, knee, ankle))

        weight, = clip.asset.track_value(towel_track, seconds, False)
        thigh_weight, = clip.asset.track_value(thigh_track, seconds, False)
        assert abs(weight - thigh_weight) < 1e-6 and -1e-6 <= weight <= 1 + 1e-6
        if frame <= press or frame >= reset:
            assert weight < .001
        if hold <= frame <= release:
            assert weight > .999

        cloth = [combine(point, tuple(weight * value for value in delta))
                 for point, delta in zip(towel.positions, towel_deltas, strict=True)]
        bottom, top = minmax(cloth, 1)
        assert abs(bottom) < .001, "The towel must stay supported by the mat"
        roll_heights.append(top)
        low, high = minmax(cloth, 2)
        roll_widths.append(high - low)

        # Compare actual mesh sections beneath the right knee. The near-knee
        # garment points are outside the front-thigh morph's affected region.
        def knee_vertex(index):
            joint, point = clip.vertices[index]
            return world(pose, joint, point)

        gaps = []
        for skin, roll in zip(skin_edges, towel_edges, strict=True):
            garment = slice_profile(skin, knee_vertex)
            cloth_section = slice_profile(roll, cloth.__getitem__)
            for depth in depths:
                garment_y, cloth_y = heights_at(garment, depth), heights_at(cloth_section, depth)
                if garment_y and cloth_y:
                    gaps.append(min(garment_y) - max(cloth_y))
        assert gaps, "Expected world-space contact under the working knee"
        peak_gaps.append(min(gaps))

    knee_drop = right_knee_height[0] - right_knee_height[hold]
    compression = roll_heights[0] - roll_heights[hold]
    broaden = roll_widths[hold] - roll_widths[0]
    assert .004 < knee_drop < .010 and abs(compression - knee_drop) < .001
    assert .006 < broaden < .014
    assert 4 < knee_flexion[hold] < 6 and 7 < knee_flexion[0] < 9
    assert max(heel_drift, foot_clearance, body_drift) < .001
    assert max(peak_gaps) < .003 and min(peak_gaps) > -.003, (min(peak_gaps), max(peak_gaps))
    assert all(roll_heights[i] >= roll_heights[i + 1] - 1e-5 for i in range(press, hold))
    assert max(roll_heights[hold:release + 1]) - min(roll_heights[hold:release + 1]) < 1e-5
    assert max(right_knee_height[hold:release + 1]) - min(right_knee_height[hold:release + 1]) < 1e-5
    assert all(roll_heights[i] <= roll_heights[i + 1] + 1e-5 for i in range(release, reset))
    assert abs(roll_heights[0] - roll_heights[-1]) < 1e-6

    views = verify_supine_knee_cameras(clip)
    if bounds_output:
        names = {"Pelvis", *(f"{name}.{side}" for name in ("Palm", "Thigh", "Shin", "Shoe", "Toe contact") for side in "RL")}
        focus = {indexes[name] for name in names}
        framed = [vertex for vertex in clip.vertices if vertex[0] in focus]
        skin = clip.asset.model["skins"][0]
        inverse_binds = clip.asset.accessor(skin["inverseBindMatrices"])
        inverse_thigh = inverse_binds[skin["joints"].index(active_thigh)]
        framed += [(active_thigh, inverse_bind_point(inverse_thigh, combine(point, delta)))
                   for point, delta in zip(avatar.positions, avatar_deltas, strict=True) if any(delta)]
        framed += [(towel.index, point) for point in towel.positions]
        framed += [(towel.index, combine(point, delta)) for point, delta in zip(towel.positions, towel_deltas, strict=True)]
        bounds = camera_bounds(clip.asset, clip.tracks, framed, indexes, CAMERAS, duration=DURATION)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    gzip_bytes = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert gzip_bytes < 150 * 1024
    return {
        "bytes": clip.asset.bytes,
        "sha256": clip.asset.digest,
        "gzipBytes": gzip_bytes,
        "cameraNodes": views,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": len(peak_gaps),
        "holdSeconds": (release - hold) / 60,
        "heelClearanceMm": round(1000 * foot_clearance, 3),
        "heelDriftMm": round(1000 * heel_drift, 3),
        "bodyDriftMm": round(1000 * body_drift, 3),
        "kneeDropMm": round(1000 * knee_drop, 3),
        "towelCompressionMm": round(1000 * compression, 3),
        "towelBroadeningMm": round(1000 * broaden, 3),
        "rightThighContourMm": round(1000 * max(changed), 3),
        "towelSurfaceContactGapMm": [round(1000 * value, 3) for value in (min(peak_gaps), max(peak_gaps))],
        "startAndHoldKneeFlexionDegrees": [round(knee_flexion[index], 2) for index in (0, hold)],
    }


def minmax(points, axis):
    values = [point[axis] for point in points]
    return min(values), max(values)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
