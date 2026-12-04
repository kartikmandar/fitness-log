#!/usr/bin/env python3
"""Verify the fixed-bar inverted row from its exported glTF geometry."""

import argparse
import gzip
from itertools import pairwise
import json
from math import degrees, atan2, dist, hypot
from pathlib import Path

from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces, triangle_axis_distance
from verify_pushup import (
    angle_between, camera_bounds, combine, load_repetition, rotate, skin_point, vertices_by_joint,
)
from verify_side_plank import projected_contact_area


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/inverted-row.glb"
MOTION_ID = "oedb-1198"
DURATION = 5
BAR = "Fixed row bar"
FRAME = "Grounded row rack"
CAMERAS = {"front": "Overhead · full body", "side": "Side · right and raised"}
PHASES = {"setup": 0.0, "pull": .45, "hold": 2.0, "lower": 2.55, "reset": 4.5}


def world(pose, joint, point=(0, 0, 0)):
    origin, rotation = pose[joint]
    return combine(origin, rotate(rotation, point))


def grip_faces(clip, faces, bar, hand, center, radius):
    wrist = {index for index, bind in enumerate(clip.skin) if any(joint == hand for joint, _, _ in bind)}
    pads = {index: bind[0][1] for index, bind in enumerate(clip.skin)
            if len(bind) == 1 and bind[0][0] == bar and abs(bind[0][1][0] - center) < .060}
    selected = [face for face in faces if wrist.intersection(face) or pads.keys() >= set(face)]
    contact = [(x, y, z) for x, y, z in pads.values() if 0 < hypot(y, z) - radius < .001]
    assert len(contact) >= 100 and max(x for x, _, _ in contact) - min(x for x, _, _ in contact) > .052
    assert min(y for _, y, _ in contact) < -.013 and max(y for _, y, _ in contact) > .013
    assert min(z for _, _, z in contact) < -.013 and max(z for _, _, z in contact) > .013
    return selected, {index for face in selected for index in face}


def surface_distance(clip, faces, indices, pose, shaft_origin):
    projected = {}
    for index in indices:
        _, y, z = skin_point(clip.skin[index], pose)
        projected[index] = (y - shaft_origin[1], z - shaft_origin[2])
    return min(triangle_axis_distance(tuple(projected[index] for index in face)) for face in faces)


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=19, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    faces = mesh_faces(clip)
    vertices = vertices_by_joint(clip.vertices)
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())

    rack = ids[FRAME]
    primitive, = asset.model["meshes"][asset.model["nodes"][rack]["mesh"]]["primitives"]
    rack_points = asset.accessor(primitive["attributes"]["POSITION"])
    assert min(y for _, y, _ in rack_points) == 0, "The low rack is grounded"
    bar = ids[BAR]
    bar_origin, bar_rotation = start[bar]
    metal = vertices[bar]
    end = max(abs(x) for x, _, _ in metal)
    assert .64 < end < .67
    shaft = [(y, z) for x, y, z in metal if abs(abs(x) - end) < .00001]
    assert len(set(shaft)) == 24
    radius = max(hypot(y, z) for y, z in shaft)
    assert abs(radius - .015) < .0001 and all(abs(hypot(y, z) - radius) < .0001 for y, z in shaft)
    assert all(abs(site - expected) < .002 for site, expected in zip(bar_origin, (0, .895, .154), strict=True))
    assert rotate(bar_rotation, (1, 0, 0))[0] > .99999
    for side in (-1, 1):
        assert any(side * x > .60 and abs(y - bar_origin[1]) < .02 and abs(z - bar_origin[2]) < .05
                   for x, y, z in rack_points), "The fixed shaft must meet its outer rack supports"

    foot_areas, heels = {}, {}
    for side in "RL":
        toe = ids[f"Toe contact.{side}"]
        contact = {point: world(start, toe, point) for point in vertices[toe]
                   if abs(world(start, toe, point)[1]) < .001}
        assert contact and all(point[1] < -.075 for point in contact), "Use both heels, with raised toes"
        foot_areas[side] = projected_contact_area(clip, toe, contact)
        heels[toe] = contact
    assert min(foot_areas.values()) > .002, "Use a substantial actual heel patch on each foot"

    hands = {side: grip_faces(clip, faces, bar, ids[f"Palm.{side}"], sign * .235, radius)
             for side, sign in (("R", 1), ("L", -1))}
    torso = {ids[name] for name in ("Pelvis", "Spine", "Neck", "Head")}
    torso_indices = {index for index, bind in enumerate(clip.skin)
                     if all(joint in torso for joint, _, _ in bind)}
    chest_faces = [face for face in faces if torso_indices.issuperset(face)]
    hand_gap = float("inf")
    heel_drift = heel_gap = body_error = 0
    torso_gap, hip_heights, elbow_angles, pitches = [], [], [], []
    for frame in range(60 * DURATION + 1):
        pose = asset.sample(clip.tracks, frame / 60)
        assert pose[bar] == start[bar] and pose[rack] == start[rack]
        pelvis, neck, head = [world(pose, ids[name]) for name in ("Pelvis", "Neck", "Head")]
        hip_heights.append(pelvis[1])
        pitches.append(degrees(atan2(neck[1] - pelvis[1], pelvis[2] - neck[2])))
        body_error = max(body_error, 180 - angle_between(pelvis, neck, head))
        for toe, contact in heels.items():
            for point, initial in contact.items():
                planted = world(pose, toe, point)
                heel_drift = max(heel_drift, dist(planted, initial))
                heel_gap = max(heel_gap, abs(planted[1]))

        bilateral = []
        for side, sign in (("R", 1), ("L", -1)):
            hip, knee, ankle, shoulder, elbow, wrist = [world(pose, ids[f"{name}.{side}"]) for name in
                ("Thigh", "Shin", "Shoe", "Upper arm", "Forearm", "Palm")]
            assert max(abs(hip[0] - knee[0]), abs(knee[0] - ankle[0])) < .001
            body_error = max(body_error, 180 - angle_between(hip, knee, ankle))
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .270) < .001
            assert elbow[0] * sign > .19
            grip = world(pose, ids[f"Palm.{side}"], (0, .060, 0))
            assert dist(grip, (sign * .235, bar_origin[1], bar_origin[2])) < .001
            bilateral.append(angle_between(shoulder, elbow, wrist))
            hand_gap = min(hand_gap, surface_distance(clip, *hands[side], pose, bar_origin) - radius)
        assert abs(bilateral[0] - bilateral[1]) < .01
        elbow_angles.append(bilateral[0])
        torso_gap.append(surface_distance(clip, chest_faces, torso_indices, pose, bar_origin) - radius)
    assert body_error < .1 and max(heel_drift, heel_gap) < .001
    assert 0 < hand_gap < .001
    assert min(torso_gap) > .0007

    pull, hold, lower, reset = (round(60 * PHASES[name]) for name in ("pull", "hold", "lower", "reset"))
    assert 167 < elbow_angles[0] < 174 and 40 < elbow_angles[hold] < 57
    assert 16 < pitches[0] < 18 and 38 < pitches[hold] < 41
    assert .24 < hip_heights[hold] - hip_heights[0] < .28
    assert torso_gap[0] > .30 and .0007 < torso_gap[hold] < .025
    assert all(b >= a - .00001 for a, b in pairwise(hip_heights[pull:hold + 1]))
    assert all(b <= a + .00001 for a, b in pairwise(hip_heights[lower:reset + 1]))
    assert max(hip_heights[hold:lower + 1]) - min(hip_heights[hold:lower + 1]) < .00001
    assert abs(hip_heights[0] - hip_heights[-1]) < .00001
    top, side = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert top[1] < -.999 and side[0] < -.94, "Show overhead symmetry and the right-side body line"
    bounds = camera_bounds(asset, clip.tracks, clip.vertices + [(rack, point) for point in rack_points],
                           ids, CAMERAS, duration=DURATION, weighted=blended)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")

    compressed = len(gzip.compress(path.read_bytes(), mtime=0))
    assert compressed < 150 * 1024
    return {
        "bytes": asset.bytes, "gzipBytes": compressed, "sha256": asset.digest,
        "contactSamples": len(hip_heights),
        "heelPatchAreasMm2": {side: round(1e6 * area, 1) for side, area in foot_areas.items()},
        "heelDriftMm": round(1000 * heel_drift, 4), "heelFloorGapMm": round(1000 * heel_gap, 4),
        "minimumHandShaftClearanceMm": round(1000 * hand_gap, 4),
        "setupAndHoldTorsoShaftGapMm": [round(1000 * torso_gap[f], 3) for f in (0, hold)],
        "setupAndHoldElbowDegrees": [round(elbow_angles[f], 2) for f in (0, hold)],
        "maximumBodyLineErrorDegrees": round(body_error, 3),
        "hipLiftMm": round(1000 * (hip_heights[hold] - hip_heights[0]), 3),
        "holdSeconds": (lower - hold) / 60,
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
