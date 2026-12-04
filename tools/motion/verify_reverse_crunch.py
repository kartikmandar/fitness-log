#!/usr/bin/env python3
"""Verify reverse-crunch contact, joint motion and camera framing from a GLB."""

import argparse
import gzip
from itertools import pairwise
import json
from math import dist
from pathlib import Path

from verify_hinge import verify_hinge_skin
from verify_machine_chest_press import oriented_angle
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, rotation_rows, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/reverse-crunch.glb"
MOTION_ID = "reverse-crunch"
DURATION = 4.8
FPS = 20
SAMPLE_RATE = 120
PHASES = {"setup": 0, "curl": .45, "top": 1.65, "lower": 2.0, "reset": 4.35}
CAMERAS = {"front": "Front · overhead", "side": "Side · right and elevated", "extra": "Three-quarter · right"}
MAT = "Exercise mat"
SUPPORT = ("Head", "Spine", "Palm.R", "Palm.L")
STILL_UPPER_BODY = ("Head", "Neck", "Spine", *(f"{name}.{side}" for side in "RL"
                                                   for name in ("Upper arm", "Forearm", "Palm")))
SIDES = ("R", "L")


def mm(value):
    return round(1000 * value, 3)


def fixture_geometry(clip):
    index = clip.indexes[MAT]
    mesh_index = clip.asset.model["nodes"][index]["mesh"]
    primitive, = clip.asset.model["meshes"][mesh_index]["primitives"]
    vertices = clip.asset.accessor(primitive["attributes"]["POSITION"])
    xs, ys, zs = zip(*vertices, strict=True)
    floor = max(ys)
    assert abs(floor) < .001 and .008 < floor - min(ys) < .030, "Expected a thin floor mat"
    assert max(xs) - min(xs) > .58 and max(zs) - min(zs) > 1.5
    return index, vertices, floor, (min(xs), max(xs), min(zs), max(zs))


def lowest_point(pose, joint, points):
    """Find the lowest rendered vertex attached to a rigid part of the rig."""
    origin, rotation = pose[joint]
    up = rotation_rows(rotation)[1]
    return origin[1] + min(sum(a * b for a, b in zip(up, point, strict=True)) for point in points)


def verify_cameras(clip, poses):
    model, ids = clip.asset.model, clip.indexes
    exported = {node["name"] for node in model["nodes"] if "camera" in node}
    assert exported == set(CAMERAS.values()), "Each declared camera needs its own orthographic node"
    start = poses[0]
    directions = {}
    focal = {ids[name] for name in ("Head", "Pelvis", "Palm.R", "Palm.L", "Shin.R", "Shin.L",
                                    "Toe contact.R", "Toe contact.L")}
    for key, name in CAMERAS.items():
        index = ids[name]
        center, rotation = start[index]
        axis = directions[key] = rotate(rotation, (0, 0, -1))
        projection = model["cameras"][model["nodes"][index]["camera"]]["orthographic"]
        assert projection["xmag"] > 0 and projection["ymag"] > 0
        assert not any(node == index for node, _ in clip.tracks), "Cameras remain fixed throughout the rep"
        for pose in poses:
            for joint in focal:
                depth = sum(value * (point - origin)
                            for value, point, origin in zip(axis, pose[joint][0], center, strict=True))
                assert projection["znear"] < depth < projection["zfar"]
    assert directions["front"][1] < -.995, "Front should be overhead"
    assert directions["side"][0] < -.90 and -.36 < directions["side"][1] < -.07
    assert directions["extra"][0] < -.35 and directions["extra"][1] < -.25
    assert abs(directions["extra"][2]) > .12, "Three-quarter should reveal the curl and both legs"


def verify_path(values):
    curl, top, lower, reset = (round(PHASES[name] * SAMPLE_RATE) for name in ("curl", "top", "lower", "reset"))
    assert max(abs(value - values[0]) for value in (*values[:curl + 1], *values[reset:])) < .0025
    assert max(abs(value - values[top]) for value in values[top:lower + 1]) < .0025
    ascent = [b - a for a, b in pairwise(values[curl:top + 1])]
    descent = [a - b for a, b in pairwise(values[lower:reset + 1])]
    assert min(ascent) > -.00035 and min(descent) > -.00035, "The pelvis rises and returns without reversing"
    assert max(ascent) < .005 and max(descent) < max(ascent) * .92, "Show the slower return without a jump"
    return top


def verify_repetition(clip, poses, mat_index, floor, footprint):
    ids, start = clip.indexes, poses[0]
    vertices = vertices_by_joint(clip.vertices)
    pelvis, neck = (ids[name] for name in ("Pelvis", "Neck"))
    headward = 1 if start[neck][0][2] > start[pelvis][0][2] else -1
    pelvis_start, pelvis_rotation = start[pelvis]
    upper = [ids[name] for name in STILL_UPPER_BODY]
    legs = {side: [ids[f"{name}.{side}"] for name in ("Thigh", "Shin", "Shoe", "Toe contact")]
            for side in SIDES}
    x_min, x_max, z_min, z_max = footprint
    lifts, reaches, turns, pelvis_clearance = [], [], [], []
    supported_gap = {name: 0. for name in SUPPORT}
    knee_angles = {side: [] for side in SIDES}
    joint_heights = {side: [] for side in SIDES}
    tabletop, mirrored, upper_shift, upper_twist, sideways = 0., 0., 0., 0., 0.
    lowest_foot = float("inf")
    for sample, pose in enumerate(poses):
        assert pose[mat_index] == start[mat_index]
        position, rotation = pose[pelvis]
        lifts.append(position[1] - pelvis_start[1])
        reaches.append(headward * (position[2] - pelvis_start[2]))
        turns.append(oriented_angle(pelvis_rotation, rotation))
        sideways = max(sideways, abs(position[0] - pelvis_start[0]))
        pelvis_clearance.append(lowest_point(pose, pelvis, vertices[pelvis]) - floor)
        upper_shift = max(upper_shift, *(dist(start[joint][0], pose[joint][0]) for joint in upper))
        upper_twist = max(upper_twist, *(oriented_angle(start[joint][1], pose[joint][1]) for joint in upper))
        for name in SUPPORT:
            joint = ids[name]
            gap = lowest_point(pose, joint, vertices[joint]) - floor
            supported_gap[name] = max(supported_gap[name], abs(gap))

        leg_positions = {}
        for side, (hip_joint, knee_joint, ankle_joint, foot_joint) in legs.items():
            hip, knee, ankle, foot = (pose[joint][0] for joint in (hip_joint, knee_joint, ankle_joint, foot_joint))
            leg_positions[side] = hip, knee, ankle, foot
            joint_heights[side].append((hip[1], knee[1], ankle[1]))
            knee_angles[side].append(angle_between(hip, knee, ankle))
            assert abs(dist(hip, knee) - .395) < .004 and abs(dist(knee, ankle) - .365) < .004
            assert x_min < foot[0] < x_max and z_min < foot[2] < z_max
            lowest_foot = min(lowest_foot, lowest_point(pose, foot_joint, vertices[foot_joint]) - floor)
            if sample in (0, len(poses) - 1):
                tabletop = max(tabletop, abs(hip[2] - knee[2]), abs(knee[1] - ankle[1]))
        for right, left in zip(leg_positions["R"], leg_positions["L"], strict=True):
            mirrored = max(mirrored, dist(right, (-left[0], left[1], left[2])))

    top = verify_path(lifts)
    verify_path(reaches)
    assert .072 < lifts[top] < .107 and .045 < reaches[top] < .087
    assert 8 < turns[top] < 42 and max(turns) <= turns[top] + 1, "The pelvis curls as well as rising"
    assert max(lifts) <= lifts[top] + .003 and max(reaches) <= reaches[top] + .003
    assert abs(pelvis_clearance[0]) < .008 and pelvis_clearance[top] > .035
    assert min(pelvis_clearance) > -.005
    assert tabletop < .018 and mirrored < .007 and sideways < .006
    assert lowest_foot > .10, "Neither shoe lowers toward the mat during the curl"
    assert upper_shift < .004 and upper_twist < 1 and max(supported_gap.values()) < .008
    extrema = [angle for angles in knee_angles.values() for angle in angles]
    assert 87 < min(extrema) <= max(extrema) < 93 and max(extrema) - min(extrema) < 1
    for heights in joint_heights.values():
        initial_hip, initial_knee, _ = heights[0]
        top_hip, top_knee, _ = heights[top]
        assert .063 < top_hip - initial_hip < .115
        assert initial_knee > initial_hip + .36 and top_knee > top_hip + .27, "Thighs stay lifted above the pelvis"

    return {"pelvisRiseMm": mm(lifts[top]), "pelvisHeadwardTravelMm": mm(reaches[top]),
            "pelvisCurlDegrees": round(turns[top], 2),
            "pelvicMatClearanceMm": [mm(pelvis_clearance[0]), mm(pelvis_clearance[top])],
            "minimumFootHeightMm": mm(lowest_foot), "maximumSetupTabletopOffsetMm": mm(tabletop),
            "maximumLegSymmetryErrorMm": mm(mirrored), "maximumPelvisSideShiftMm": mm(sideways),
            "maximumUpperBodyDriftMm": mm(upper_shift), "maximumUpperBodyRotationDegrees": round(upper_twist, 3),
            "maximumMatSupportGapMm": {name: mm(gap) for name, gap in supported_gap.items()},
            "kneeAngleRangeDegrees": [round(min(extrema), 3), round(max(extrema), 3)]}


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True, frame_rate=FPS)
    asset = clip.asset
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    blended, skin_metrics = verify_hinge_skin(clip)
    mat, mat_vertices, floor, footprint = fixture_geometry(clip)
    poses = [asset.sample(clip.tracks, sample / SAMPLE_RATE)
             for sample in range(round(SAMPLE_RATE * DURATION) + 1)]
    measurements = verify_repetition(clip, poses, mat, floor, footprint)
    verify_cameras(clip, poses)
    if bounds_output:
        framed = clip.vertices + [(mat, point) for point in mat_vertices]
        bounds = camera_bounds(asset, clip.tracks, framed, clip.indexes, CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    compressed_size = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed_size < 150 * 1024, "The clip must fit the serving budget"
    return {"bytes": asset.bytes, "gzipBytes": compressed_size, "sha256": asset.digest,
            "animationSamples": len(clip.poses), "contactSamples": len(poses), **measurements, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
