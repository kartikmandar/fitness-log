#!/usr/bin/env python3
"""Verify the low-platform step-up's planted support, clearance, and alignment."""

import argparse
import gzip
from itertools import pairwise
import json
from math import dist, hypot
from pathlib import Path

from verify_dumbbell_bench_press import world
from verify_incline_push_up import footprint, pad_clearance, support_patch
from verify_negative_pull_up import skinned_points
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate
from verify_quad_set import mesh_data


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/low-platform-step-up.glb"
MOTION_ID = "fitnesslog-low-platform-step-up"
DURATION = 7.2
SAMPLE_RATE = 60
PHASES = {"setup": 0.0, "step_up": 1.22, "balance": 2.76, "step_down": 3.72}
PLATFORM = "Low platform"
CAMERAS = {"front": "Front · platform", "side": "Side · right", "extra": "Three-quarter · right"}
PLATFORM_HEIGHT = .150
PLATFORM_FOOTPRINT = ((-.32, .32), (-.78, -.245))
LEAD_SUPPORT_END = 5.55
TERRAIN_TOLERANCE = .00035


def shoe_contacts(clip, faces, points, side, height, region=None):
    support = {}
    vertices = set()
    for portion, name in (("heel", "Shoe"), ("forefoot", "Toe contact")):
        joint = clip.indexes[f"{name}.{side}"]
        area, planted = support_patch(clip, faces, points, joint, height, region)
        assert area > .0012 and len(planted) >= 3, (side, portion, height, area)
        support[portion] = round(area * 1_000_000, 1)
        vertices.update(planted)
    return support, vertices


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True, frame_rate=SAMPLE_RATE)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())

    platform = mesh_data(clip, PLATFORM)
    board = [world(start, platform.index, point) for point in platform.positions]
    top = max(point[1] for point in board)
    assert abs(top - PLATFORM_HEIGHT) < .001 and abs(min(point[1] for point in board)) < .001
    tread = footprint([point for point in board if abs(point[1] - top) < .00001])
    assert all(dist(extent, expected) < .002 for extent, expected in zip(tread, PLATFORM_FOOTPRINT, strict=True))
    assert all(dist(extent, edge) < .01
               for extent, edge in zip(footprint(board), tread, strict=True)), "Platform sides stay below the tread"
    (left_edge, right_edge), (near_edge, far_edge) = tread

    faces = mesh_faces(clip)
    legs = {side: tuple(ids[f"{name}.{side}"] for name in ("Thigh", "Shin", "Shoe")) for side in "RL"}
    shoe_joints = {side: {ids[f"{name}.{side}"] for name in ("Shoe", "Toe contact")} for side in "RL"}
    shoes = {side: {index for index, bind in enumerate(clip.skin)
                    if len(bind) == 1 and bind[0][0] in joints}
             for side, joints in shoe_joints.items()}
    shoe_vertices = shoes["R"] | shoes["L"]
    shoe_faces = [face for face in faces if shoe_vertices.intersection(face)]
    floor = dict(enumerate(skinned_points(clip.skin, start)))
    ground_patches = {side: shoe_contacts(clip, faces, floor, side, 0)[0] for side in "RL"}
    support_start = round((PHASES["step_up"] + .07) * SAMPLE_RATE)
    support_stop = round((LEAD_SUPPORT_END - .05) * SAMPLE_RATE)
    contact_pose = asset.sample(clip.tracks, support_start / SAMPLE_RATE)
    support_points = dict(enumerate(skinned_points(clip.skin, contact_pose)))
    elevated_patches, planted = shoe_contacts(clip, faces, support_points, "R", top, tread)
    balance_start = round((PHASES["balance"] + .07) * SAMPLE_RATE)
    balance_stop = round((PHASES["step_down"] - .07) * SAMPLE_RATE)

    floor_clearance = step_clearance = hovering_gap = float("inf")
    drift = knee_error = segment_error = 0
    lead_angles, balance_angles, hip_height = [], [], []
    for frame in range(round(SAMPLE_RATE * DURATION) + 1):
        pose = asset.sample(clip.tracks, frame / SAMPLE_RATE)
        assert pose[platform.index] == start[platform.index], "The platform must stay still"
        points = skinned_points(clip.skin, pose)
        floor_clearance = min(floor_clearance, min(point[1] for point in points))
        step_clearance = min(step_clearance, pad_clearance(points, shoe_faces, tread, top, step_clearance))
        mesh_clearance = min((y - top for x, y, z in points if left_edge <= x <= right_edge
                              and near_edge <= z <= far_edge and y < top), default=0)
        step_clearance = min(step_clearance, mesh_clearance)
        assert floor_clearance >= -TERRAIN_TOLERANCE, f"The avatar entered the floor at frame {frame}"
        assert step_clearance >= -TERRAIN_TOLERANCE, f"The avatar entered the platform at frame {frame}"

        pelvis = pose[ids["Pelvis"]][0]
        hip_height.append(pelvis[1])
        hips_axis = rotate(pose[ids["Pelvis"]][1], (1, 0, 0))
        assert abs(hips_axis[1]) < .045, f"Keep the pelvis level at frame {frame}"
        for side, (hip_joint, knee_joint, ankle_joint) in legs.items():
            hip, knee, ankle = (pose[joint][0] for joint in (hip_joint, knee_joint, ankle_joint))
            knee_error = max(knee_error, abs(knee[0] - ankle[0]))
            length_error = max(abs(dist(hip, knee) - .395), abs(dist(knee, ankle) - .365))
            segment_error = max(segment_error, length_error)
            assert length_error < .0001, (side, frame, length_error)
            if side == "R":
                lead_angles.append(angle_between(hip, knee, ankle))

        if support_start <= frame <= support_stop:
            drift = max(drift, *(dist(points[index], support_points[index]) for index in planted))
        else:
            assert min(points[index][1] for index in shoes["L"]) < .001, f"Keep the left foot down at frame {frame}"
        if balance_start <= frame <= balance_stop:
            ankle = pose[legs["R"][-1]][0]
            assert hypot(pelvis[0] - ankle[0], pelvis[2] - ankle[2]) < .095, "Balance above the lead foot"
            hovering_gap = min(hovering_gap, min(points[index][1] for index in shoes["L"]) - top)
            balance_angles.append(lead_angles[-1])

    assert drift < .001 and knee_error < .004, (drift, knee_error)
    assert hovering_gap > .045 and 149 < min(balance_angles) <= max(balance_angles) < 178
    assert min(balance_angles) - lead_angles[support_start] > 28, "Extend the lead knee on the ascent"
    held_height = hip_height[balance_start:balance_stop + 1]
    assert min(held_height) - hip_height[support_start] > .16 and max(held_height) - min(held_height) < .001
    assert all(next_height >= height - .0001
               for height, next_height in pairwise(hip_height[support_start:balance_start + 1]))
    assert all(next_height <= height + .0001
               for height, next_height in pairwise(hip_height[balance_stop:support_stop + 1]))
    end_of_support = dict(enumerate(skinned_points(clip.skin, asset.sample(clip.tracks, support_stop / SAMPLE_RATE))))
    shoe_contacts(clip, faces, end_of_support, "L", 0)

    front, side, diagonal = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert abs(front[0]) < .04 and front[2] > .92
    assert side[0] < -.92 and abs(side[2]) < .18
    assert diagonal[0] < -.38 and diagonal[2] > .38
    frames = clip.vertices + [(platform.index, point) for point in platform.positions]
    weighted = [bind for bind in clip.skin if len(bind) > 1]
    bounds = camera_bounds(asset, clip.tracks, frames, ids, CAMERAS, duration=DURATION, weighted=weighted)
    assert max(abs(value) for extent in bounds.values() for value in extent.values()) < 1.42
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    compressed = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed < 150 * 1024
    return {
        "bytes": asset.bytes, "gzipBytes": compressed, "sha256": asset.digest, "cameraBounds": bounds,
        "contactSamples": len(hip_height), "weightedVertices": len(weighted),
        "platformHeightMm": round(1000 * top, 2), "groundSolePatchesMm2": ground_patches,
        "leadPlatformSolePatchesMm2": elevated_patches, "leadFootMaximumDriftMm": round(1000 * drift, 3),
        "minimumFloorClearanceMm": round(1000 * floor_clearance, 3),
        "minimumPlatformClearanceMm": round(1000 * step_clearance, 3),
        "trailFootMinimumBalanceClearanceMm": round(1000 * hovering_gap, 3),
        "maximumKneeTrackingErrorMm": round(1000 * knee_error, 3),
        "maximumSegmentLengthErrorMm": round(1000 * segment_error, 3),
        "leadKneeLoadedAndStandingDegrees": [round(lead_angles[support_start], 2), round(min(balance_angles), 2)],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
