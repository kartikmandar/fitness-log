#!/usr/bin/env python3
"""Verify the barbell RDL from exported motion, skinned hands, and real bar and leg surfaces."""

import argparse
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces, triangle_axis_distance
from verify_pushup import (
    angle_between, camera_bounds, combine, contact_clearance, load_repetition, rotate, skin_point, vertices_by_joint,
)
from verify_side_plank import projected_contact_area


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/barbell-romanian-deadlift.glb"
MOTION_ID = "oedb-1700"
CAMERAS = {"front": "Front · standing", "side": "Side · right and forward"}
SHOES = ("Toe contact.R", "Toe contact.L")
SOLE_POINTS = ((0, -.097, -.026), (0, .103, -.026))


def bar_surfaces(clip, faces, bar, hand, grip_center, radius):
    wrist = {index for index, bind in enumerate(clip.skin) if any(joint == hand for joint, _, _ in bind)}
    bar_hand = {index: bind[0][1] for index, bind in enumerate(clip.skin)
                if len(bind) == 1 and bind[0][0] == bar and abs(bind[0][1][0] - grip_center) < .060}
    grips = [face for face in faces if wrist.intersection(face) or bar_hand.keys() >= set(face)]
    contact = [(x, y, z) for x, y, z in bar_hand.values() if 0 < hypot(y, z) - radius < .001]
    assert len(contact) >= 100, "Identify real inside surfaces of the fingers and thumb"
    assert min(y for _, y, _ in contact) < -.012 and max(y for _, y, _ in contact) > .012
    assert min(z for _, _, z in contact) < -.013 and max(z for _, _, z in contact) > .013
    return grips, {index for face in grips for index in face}, contact


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, joint_count=19, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    faces = mesh_faces(clip)
    indexes = clip.indexes
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    phases = metadata["coach"]
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert [(name, phase["start"]) for name, phase in sorted(phases.items(), key=lambda item: item[1]["start"])] == [
        ("setup", 0), ("hinge", .4), ("bottom", 1.9), ("return", 2.3), ("reset", 3.6),
    ]
    assert all(phase["cue"].strip() for phase in phases.values())

    vertices = vertices_by_joint(clip.vertices)
    bar_index = indexes["Barbell"]
    bar_vertices = vertices[bar_index]
    end = max(abs(vertex[0]) for vertex in bar_vertices)
    shaft = [point for point in bar_vertices if abs(abs(point[0]) - end) < 1e-5]
    radius = max(hypot(y, z) for _, y, z in shaft)
    assert .90 < end < .93 and .013 < radius < .015, "Require a full-width training bar and a narrow shaft"
    plate = max(hypot(y, z) for x, y, z in bar_vertices if .71 < x < .77)
    assert .18 < plate < .20
    assert any(.18 < hypot(y, z) < .20 for x, y, z in bar_vertices if -.77 < x < -.71)

    lower_body = {indexes["Pelvis"], *(indexes[f"{name}.{side}"] for name in ("Thigh", "Shin") for side in "RL")}
    leg_vertices = {index for index, bind in enumerate(clip.skin) if all(joint in lower_body for joint, _, _ in bind)}
    projected_triangles = [face for face in faces if leg_vertices.issuperset(face)]
    assert len(projected_triangles) > 400, "Check actual trouser surfaces on both legs"

    start = clip.poses[0]
    _, bar_heading = start[bar_index]
    shoes = {indexes[name]: [min(vertices[indexes[name]], key=lambda p: dist(point, p)) for point in SOLE_POINTS]
             for name in SHOES}
    for sole in shoes.values():
        assert all(dist(mesh, expected) < 1e-5 for mesh, expected in zip(sole, SOLE_POINTS))

    sole_patches = {}
    for name in SHOES:
        joint = indexes[name]
        origin, rotation = start[joint]
        points = {point: combine(origin, rotate(rotation, point)) for point in vertices[joint]}
        contact = {point: transformed for point, transformed in points.items() if abs(transformed[1]) < .001}
        sole_patches[name] = projected_contact_area(clip, joint, contact)
    assert min(sole_patches.values()) > .010, "Both shoes need broad floor support"
    hand_geometry = {side: bar_surfaces(clip, faces, bar_index, indexes[f"Palm.{side}"], grip_center, radius)
                     for side, grip_center in (("R", .208), ("L", -.208))}
    palms = [hypot(y, z) - radius for _, _, points in hand_geometry.values() for _, y, z in points]
    hand_clearance = float("inf")
    pitches = []
    heights = []
    bar_depths = []
    pelvis_depths = []
    knee_depths = []
    knee_bends = []
    foot_clearance = 0
    leg_gaps, plate_gaps = [], []
    for frame in range(241):
        pose = clip.asset.sample(clip.tracks, frame / 60)

        def world(joint, local=(0, 0, 0)):
            position, rotation = pose[joint]
            return combine(position, rotate(rotation, local))

        def point(name):
            return world(indexes[name])

        bar, heading = pose[bar_index]
        assert abs(bar[0]) < .001
        assert abs(sum(a * b for a, b in zip(bar_heading, heading))) > .99999, "Rigid bar remains level"
        plate_gap = min(world(bar_index, point)[1] for point in bar_vertices)
        assert plate_gap > .20, "Plates must stay well above the floor throughout the rep"
        plate_gaps.append(plate_gap)
        heights.append(bar[1])
        bar_depths.append(bar[2])

        pelvis, neck, head = [point(name) for name in ("Pelvis", "Neck", "Head")]
        pitch = degrees(atan2(pelvis[2] - neck[2], neck[1] - pelvis[1]))
        pitches.append(pitch)
        pelvis_depths.append(pelvis[2])
        assert angle_between(pelvis, neck, head) > 179.5 and abs(pelvis[0]) < .001, "Neutral spine with no lateral sway"
        for joint, vertices_at_contact in shoes.items():
            foot_clearance = max(foot_clearance, *(abs(world(joint, local)[1]) for local in vertices_at_contact))
            assert dist(pose[joint][0], start[joint][0]) < .001

        for side in "RL":
            shoulder, elbow, wrist, hip, knee, ankle = [point(f"{name}.{side}") for name in (
                "Upper arm", "Forearm", "Palm", "Thigh", "Shin", "Shoe"
            )]
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .270) < .001
            assert 172 < angle_between(shoulder, elbow, wrist) < 180, "Long arms without hyperextension"
            assert abs(knee[0] - ankle[0]) < .001 and 8 < 180 - angle_between(hip, knee, ankle) < 17
            grip_joint = indexes[f"Palm.{side}"]
            palm_center = world(grip_joint, (0, .056, 0))
            assert .200 < abs(palm_center[0]) < .220 and dist(palm_center[1:], bar[1:]) < .001
            assert angle_between(elbow, wrist, palm_center) > 173, "Nearly straight wrist over the bar"
            grip_faces, grip_indices, _ = hand_geometry[side]
            relative = {}
            for index in grip_indices:
                x, y, z = skin_point(clip.skin[index], pose)
                assert abs(x) < .30, "The hands must stay between the barbell collars"
                relative[index] = (y - bar[1], z - bar[2])
            hand_clearance = min(hand_clearance, *(triangle_axis_distance(tuple(relative[index] for index in face))
                                                   - radius for face in grip_faces))
            assert hand_clearance > 0, "Hands must enclose the shaft without passing through it"
            if side == "R":
                knee_depths.append(knee[2])
                knee_bends.append(180 - angle_between(hip, knee, ankle))

        # A fixed world-space bar can be closer to a triangle edge than any
        # vertex. Compare exact projected triangles in the nearby strip.
        relative_legs = {}
        for index in leg_vertices:
            _, y, z = skin_point(clip.skin[index], pose)
            relative_legs[index] = (y - bar[1], z - bar[2])
        nearest = float("inf")
        for face in projected_triangles:
            relative = tuple(relative_legs[index] for index in face)
            if min(p[0] for p in relative) > .05 or max(p[0] for p in relative) < -.05:
                continue
            nearest = min(nearest, triangle_axis_distance(relative))
        assert radius + .0002 <= nearest < radius + .037, "Visible, close shaft-to-leg path without clipping"
        leg_gaps.append(nearest - radius)

    bottom = 120
    drop = heights[0] - heights[bottom]
    retreat = pelvis_depths[bottom] - pelvis_depths[0]
    travel = max(abs(depth - knee_depths[0]) for depth in knee_depths)
    assert .28 < drop < .37 and .18 < retreat < .25 and travel * 2 < retreat
    assert 0 < pitches[0] < 5 and 64 < pitches[bottom] < 74
    assert .40 < heights[bottom] < .47 and max(bar_depths) - min(bar_depths) < .12
    assert all(a >= b - 1e-5 for a, b in zip(heights[:114], heights[1:115]))
    assert max(heights[114:139]) - min(heights[114:139]) < 1e-5
    assert all(a <= b + 1e-5 for a, b in zip(heights[138:216], heights[139:217]))
    assert pitches[0] == pitches[-1] and foot_clearance < .001

    front, side = [rotate(start[indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[2] > .999 and -.98 < side[0] < -.90 and .2 < side[2] < .4
    foot_drift, floor = contact_clearance(clip, SHOES)

    if bounds_output:
        bounds = camera_bounds(clip.asset, clip.tracks, clip.vertices, indexes, CAMERAS, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": clip.asset.bytes,
        "sha256": clip.asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": len(heights),
        "hipRetreatMm": round(1000 * retreat, 3),
        "barDropMm": round(1000 * drop, 3),
        "maximumKneeTravelMm": round(1000 * travel, 3),
        "torsoTopAndBottomDegrees": [round(pitches[0], 2), round(pitches[bottom], 2)],
        "kneeTopAndBottomFlexionDegrees": [round(knee_bends[0], 2), round(knee_bends[bottom], 2)],
        "shaftSurfaceClearanceMm": [round(1000 * min(leg_gaps), 3), round(1000 * max(leg_gaps), 3)],
        "fingerSurfaceClearanceMm": [round(1000 * min(palms), 3), round(1000 * max(palms), 3)],
        "minimumHandShaftClearanceMm": round(1000 * hand_clearance, 3),
        "minimumPlateFloorClearanceMm": round(1000 * min(plate_gaps), 3),
        "solePatchAreasMm2": {side: round(1e6 * sole_patches[f"Toe contact.{side}"], 1) for side in "RL"},
        "soleFloorClearanceMm": round(1000 * max(floor, foot_clearance), 3),
        "soleDriftMm": round(1000 * foot_drift, 3),
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
