#!/usr/bin/env python3
"""Verify planted support, the free-heel tap and framing in the exported GLB."""

import argparse
import gzip
from itertools import pairwise
import json
from math import dist
from pathlib import Path

from verify_dumbbell_bench_press import world
from verify_incline_push_up import footprint, pad_clearance
from verify_low_platform_step_up import shoe_contacts
from verify_negative_pull_up import skinned_points
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate
from verify_quad_set import mesh_data


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/forward-step-down-heel-tap.glb"
MOTION_ID = "fitnesslog-forward-step-down-heel-tap"
DURATION = 6.2
RATE = 60
PHASES = {"setup": 0.0, "reach": .60, "lower": 1.75, "tap": 2.85, "return": 3.15, "reset": 5.38}
CAMERAS = {"front": "Front · platform", "side": "Side · right", "extra": "Three-quarter · right"}
HEIGHT = .105
TREAD = ((-.310, .310), (-.242, .295))
TOLERANCE = .00035


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True, frame_rate=RATE)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert metadata["form_reference"].startswith("https://www.rnoh.nhs.uk/")
    assert metadata["alignment_reference"].startswith("https://westerntrust.hscni.net/")
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())

    platform = mesh_data(clip, "Heel tap platform")
    board = [world(start, platform.index, point) for point in platform.positions]
    top = max(point[1] for point in board)
    assert abs(top - HEIGHT) < .001 and abs(min(point[1] for point in board)) < .001
    tread = footprint([point for point in board if abs(point[1] - top) < .00001])
    assert all(dist(extent, expected) < .002 for extent, expected in zip(tread, TREAD, strict=True))
    (left, right), (near, far) = tread

    faces = mesh_faces(clip)
    legs = {side: tuple(ids[f"{bone}.{side}"] for bone in ("Thigh", "Shin", "Shoe")) for side in "RL"}
    shoes = {
        (side, part): {index for index, bind in enumerate(clip.skin)
                       if len(bind) == 1 and bind[0][0] == ids[f"{bone}.{side}"]}
        for side in "RL" for part, bone in (("heel", "Shoe"), ("toe", "Toe contact"))
    }
    support_vertices = shoes["R", "heel"] | shoes["R", "toe"]
    shoe_vertices = set().union(*shoes.values())
    shoe_faces = [face for face in faces if shoe_vertices.intersection(face)]
    initial = skinned_points(clip.skin, start)
    initial_patches = {side: shoe_contacts(clip, faces, dict(enumerate(initial)), side, top, tread)[0]
                       for side in "RL"}

    floor_clearance = platform_clearance = tap_toe_gap = tap_edge_gap = float("inf")
    support_drift = knee_error = segment_error = tap_heel_error = 0.0
    air_gap = 0.0
    knee_angles = []
    hip_heights = []
    for frame in range(round(DURATION * RATE) + 1):
        seconds = frame / RATE
        pose = asset.sample(clip.tracks, seconds)
        assert pose[platform.index] == start[platform.index], "The platform must stay still"
        points = skinned_points(clip.skin, pose)
        floor_clearance = min(floor_clearance, *(point[1] for point in points))
        platform_clearance = min(platform_clearance, pad_clearance(points, shoe_faces, tread, top, platform_clearance))
        platform_clearance = min(platform_clearance, min(
            (y - top for x, y, z in points if left <= x <= right and near <= z <= far and y < top),
            default=0,
        ))
        assert floor_clearance >= -TOLERANCE, f"Floor penetration at {seconds:.3f}s: {floor_clearance}"
        assert platform_clearance >= -TOLERANCE, f"Platform penetration at {seconds:.3f}s: {platform_clearance}"
        support_drift = max(support_drift, *(dist(points[index], initial[index]) for index in support_vertices))
        hips = pose[ids["Pelvis"]]
        hip_heights.append(hips[0][1])
        assert abs(rotate(hips[1], (1, 0, 0))[1]) < .02, "Keep the hips level"
        for side, chain in legs.items():
            hip, knee, ankle = (pose[joint][0] for joint in chain)
            knee_error = max(knee_error, abs(knee[0] - ankle[0]))
            segment_error = max(segment_error, abs(dist(hip, knee) - .395), abs(dist(knee, ankle) - .365))
            if side == "R":
                knee_angles.append(angle_between(hip, knee, ankle))

        free_heel = [points[index] for index in shoes["L", "heel"]]
        free_toe = [points[index] for index in shoes["L", "toe"]]
        if PHASES["reach"] < seconds < PHASES["tap"]:
            air_gap = max(air_gap, min(point[1] for point in free_heel + free_toe) - top)
        if PHASES["tap"] <= seconds <= PHASES["return"]:
            tap_heel_error = max(tap_heel_error, abs(min(point[1] for point in free_heel)))
            tap_toe_gap = min(tap_toe_gap, *(point[1] for point in free_toe))
            tap_edge_gap = min(tap_edge_gap, min(near - point[2] for point in free_heel))
            assert abs(hips[0][0] - pose[legs["R"][-1]][0][0]) < .035, "Keep hips over the stance leg"

    assert support_drift < .001 and knee_error < .004 and segment_error < .0001
    assert air_gap > .085 and tap_heel_error <= TOLERANCE and tap_toe_gap > .025 and tap_edge_gap > .012
    lower_at = round(PHASES["lower"] * RATE)
    tap_at = round(PHASES["tap"] * RATE)
    return_at = round(PHASES["return"] * RATE)
    reset_at = round(PHASES["reset"] * RATE)
    assert hip_heights[lower_at] - hip_heights[tap_at] > .055
    assert hip_heights[reset_at] - hip_heights[return_at] > .100
    assert knee_angles[lower_at] - knee_angles[tap_at] > 14
    assert knee_angles[reset_at] - knee_angles[return_at] > 30
    assert all(next_height <= height + .0001 for height, next_height in pairwise(hip_heights[lower_at:tap_at + 1]))
    assert all(next_height >= height - .0001 for height, next_height in pairwise(hip_heights[return_at:reset_at + 1]))
    assert max(dist(first, last) for first, last in zip(
        initial, skinned_points(clip.skin, asset.sample(clip.tracks, DURATION)), strict=True)) < .001

    front, side, diagonal = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert abs(front[0]) < .04 and front[2] > .92
    assert side[0] < -.92 and abs(side[2]) < .18
    assert diagonal[0] < -.38 and diagonal[2] > .38
    vertices = clip.vertices + [(platform.index, point) for point in platform.positions]
    weighted = [bind for bind in clip.skin if len(bind) > 1]
    bounds = camera_bounds(asset, clip.tracks, vertices, ids, CAMERAS, duration=DURATION, weighted=weighted)
    assert max(abs(value) for extent in bounds.values() for value in extent.values()) < 1.40
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    compressed = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed < 150 * 1024
    return {
        "bytes": asset.bytes, "gzipBytes": compressed, "sha256": asset.digest, "cameraBounds": bounds,
        "contactSamples": len(hip_heights), "weightedVertices": len(weighted),
        "platformHeightMm": round(1000 * top, 2), "initialPlatformSolePatchesMm2": initial_patches,
        "supportFootMaximumDriftMm": round(1000 * support_drift, 3),
        "minimumFloorClearanceMm": round(1000 * floor_clearance, 3),
        "minimumPlatformClearanceMm": round(1000 * platform_clearance, 3),
        "maximumTapHeelErrorMm": round(1000 * tap_heel_error, 3),
        "minimumTapToeClearanceMm": round(1000 * tap_toe_gap, 3),
        "minimumTapPlatformEdgeGapMm": round(1000 * tap_edge_gap, 3),
        "maximumKneeTrackingErrorMm": round(1000 * knee_error, 3),
        "maximumSegmentLengthErrorMm": round(1000 * segment_error, 3),
        "supportKneeLowerTapResetDegrees": [round(knee_angles[index], 2) for index in (lower_at, tap_at, reset_at)],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
