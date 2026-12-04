#!/usr/bin/env python3
"""Verify bilateral rowing, planted feet, neutral grips, and all three views from the exported GLB."""

import argparse
from itertools import pairwise
import json
from math import atan2, degrees, dist
from pathlib import Path

from verify_bodyweight_squat import sole_patch_areas
from verify_dumbbell_bench_press import grip_clearance, grip_surface, world
from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/bent-over-two-dumbbell-row.glb"
MOTION_ID = "openbody-row-dumbbell-bent-over-e48eb744f6"
DURATION = 5.2
FRAME_RATE = 60
CONTACT_RATE = 2 * FRAME_RATE
PHASES = {"setup": 0.0, "pull": .45, "hold": 2.0, "lower": 2.65}
SETTLED = 4.75
CAMERAS = {"front": "Front · centered", "side": "Side · right", "extra": "Three-quarter · right"}


def grip_geometry(clip, faces, vertices, palm, weight):
    palm_points = {index for index, bind in enumerate(clip.skin) if any(joint == palm for joint, _, _ in bind)}
    assert any(len(clip.skin[index]) > 1 for index in palm_points), "Blend the wrist seam into the palm"
    contact_faces = [face for face in faces if not palm_points.isdisjoint(face)]
    contact_points = {index for face in contact_faces for index in face}
    center, radius = grip_surface(vertices[palm], vertices[weight])
    return (contact_faces, contact_points), center, radius


def verify_stroke(samples):
    pull, hold, lower = (round(CONTACT_RATE * PHASES[key]) for key in ("pull", "hold", "lower"))
    settled = round(CONTACT_RATE * SETTLED)
    handles, elbows, angles = zip(*samples)
    rise = handles[hold][1] - handles[0][1]
    retreat = elbows[hold][2] - elbows[0][2]
    assert handles[hold][2] - handles[0][2] > .19, "Draw both weights back toward the torso"
    assert .20 < rise < .31 and .24 < retreat < .34, "Raise the dumbbells with elbows moving toward the hips"
    assert angles[0] > 164 and 88 < angles[hold] < 108, "Start with long arms and flex the elbows to row"
    assert all(start[1] <= end[1] + .00008 for start, end in pairwise(handles[pull:hold + 1]))
    assert all(start[2] <= end[2] + .00008 for start, end in pairwise(elbows[pull:hold + 1]))
    assert all(start[1] >= end[1] - .00008 for start, end in pairwise(handles[lower:settled + 1]))
    assert all(start[2] >= end[2] - .00008 for start, end in pairwise(elbows[lower:settled + 1]))
    assert max(dist(handles[hold], point) for point in handles[hold:lower + 1]) < .0001
    assert max(dist(handles[0], point) for point in (*handles[:pull + 1], *handles[settled:])) < .0001
    assert max(dist(a, b) for a, b in pairwise(handles)) < .005, "Avoid jumps between adjacent samples"
    return {
        "loadRiseMm": round(1000 * rise, 3),
        "elbowRetreatMm": round(1000 * retreat, 3),
        "elbowAtHangAndHoldDegrees": [round(angles[index], 2) for index in (0, hold)],
    }


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=20, smooth_skin=True,
                           frame_rate=FRAME_RATE)
    weighted, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    faces = mesh_faces(clip)
    vertices = vertices_by_joint(clip.vertices)
    metadata = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())

    arms = {side: tuple(ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm", "Grip weight"))
            for side in "RL"}
    legs = {side: tuple(ids[f"{name}.{side}"] for name in ("Thigh", "Shin", "Shoe", "Toe contact"))
            for side in "RL"}
    stationary = set(clip.joints) - {joint for arm in arms.values() for joint in arm}
    grip = {side: grip_geometry(clip, faces, vertices, arm[2], arm[3]) for side, arm in arms.items()}
    sole_area = {side: sole_patch_areas(clip, start, leg[3]) for side, leg in legs.items()}
    contact_points = {
        leg[3]: [point for point in vertices[leg[3]] if abs(world(start, leg[3], point)[1]) < .001]
        for leg in legs.values()
    }
    assert all(contact_points.values())
    right, left = (world(start, legs[side][3]) for side in "RL")
    assert .21 < right[0] - left[0] < .45 and abs(right[2] - left[2]) < .003
    for side, (upper, _, _, weight) in arms.items():
        _, center, _ = grip[side]
        shoulder, handle = world(start, upper), world(start, weight, center)
        assert abs(shoulder[2] - handle[2]) < .040, "Hang each weight nearly under its shoulder in the side view"

    frame_count = round(CONTACT_RATE * DURATION) + 1
    pitch_range = []
    strokes = {side: [] for side in "RL"}
    min_hand_clearance = min_load_height = min_load_spacing = float("inf")
    max_foot_drift = max_symmetry_error = max_shoulder_drift = 0.0
    for frame in range(frame_count):
        # Sample between Blender's animation keys as well as on them.
        pose = asset.sample(clip.tracks, frame / CONTACT_RATE)
        for joint in stationary:
            assert dist(pose[joint][0], start[joint][0]) < .00003, f"Stationary joint moved at sample {frame}"
            assert abs(sum(a * b for a, b in zip(pose[joint][1], start[joint][1], strict=True))) > .99999
        for joint, points in contact_points.items():
            max_foot_drift = max(max_foot_drift, *(dist(world(start, joint, p), world(pose, joint, p)) for p in points))
        pelvis, neck, head = (world(pose, ids[name]) for name in ("Pelvis", "Neck", "Head"))
        pitch_range.append(degrees(atan2(neck[1] - pelvis[1], pelvis[2] - neck[2])))
        assert angle_between(pelvis, neck, head) > 176, "Keep the head in line with the hinged torso"

        plate_inner = {}
        for side, (upper, forearm, palm, weight) in arms.items():
            hip, knee, ankle = (world(pose, joint) for joint in legs[side][:3])
            assert 135 < angle_between(hip, knee, ankle) < 174, "Bend both knees slightly"
            lateral = abs(knee[0])
            assert min(abs(hip[0]), abs(ankle[0])) - .015 < lateral < max(abs(hip[0]), abs(ankle[0])) + .015
            shoulder, elbow, wrist = (world(pose, joint) for joint in (upper, forearm, palm))
            max_shoulder_drift = max(max_shoulder_drift, dist(shoulder, world(start, upper)))
            hand, center, radius = grip[side]
            handle = world(pose, weight, center)
            assert abs(dist(shoulder, elbow) - .309) < .0002 and abs(dist(elbow, wrist) - .270) < .0002
            assert angle_between(elbow, wrist, handle) > 179.5, "Maintain a straight wrist while gripping the load"
            assert abs(elbow[0] - shoulder[0]) < .090, "Row beside the torso"
            shaft = rotate(pose[weight][1], (1, 0, 0))
            assert abs(shaft[0]) < .25 and abs(shaft[1]) < .24 and abs(shaft[2]) > .935, "Maintain a neutral grip"
            gap, clearance = grip_clearance(clip, pose, weight, hand, center, radius)
            assert gap < .002, "The hand should wrap each shaft without floating away"
            min_hand_clearance = min(min_hand_clearance, clearance)
            plates = [world(pose, weight, point) for point in vertices[weight]]
            min_load_height = min(min_load_height, *(point[1] for point in plates))
            plate_inner[side] = min(point[0] for point in plates) if side == "R" else max(point[0] for point in plates)
            strokes[side].append((handle, elbow, angle_between(shoulder, elbow, wrist)))
        min_load_spacing = min(min_load_spacing, plate_inner["R"] - plate_inner["L"])
        for point in range(2):
            x, y, z = strokes["L"][-1][point]
            max_symmetry_error = max(max_symmetry_error, dist(strokes["R"][-1][point], (-x, y, z)))
    assert 38 < min(pitch_range) <= max(pitch_range) < 46, "Show the intended stable hip hinge"
    assert max(pitch_range) - min(pitch_range) < .10 and max_shoulder_drift < .026
    assert max_foot_drift < .00005 and max_symmetry_error < .003
    assert 0 < min_hand_clearance < .001 and min_load_height > .20 and min_load_spacing > .15
    form = {side: verify_stroke(strokes[side]) for side in "RL"}
    front, side, three_quarter = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert abs(front[0]) < .08 and front[2] > .96
    assert side[0] < -.96 and abs(side[2]) < .14
    assert three_quarter[0] < -.50 and three_quarter[2] > .50
    bounds = camera_bounds(asset, clip.tracks, clip.vertices, ids, CAMERAS, duration=DURATION, weighted=weighted)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": asset.bytes,
        "sha256": asset.digest,
        "cameraBounds": bounds,
        "animationSamples": len(clip.poses),
        "contactSamples": frame_count,
        "trunkPitchDegrees": [round(min(pitch_range), 3), round(max(pitch_range), 3)],
        "solePatchAreasMm2": {side: [round(1e6 * area, 1) for area in areas] for side, areas in sole_area.items()},
        "footDriftMm": round(1000 * max_foot_drift, 4),
        "maximumArmSymmetryErrorMm": round(1000 * max_symmetry_error, 4),
        "maximumShoulderDriftMm": round(1000 * max_shoulder_drift, 4),
        "minimumHandShaftClearanceMm": round(1000 * min_hand_clearance, 4),
        "minimumLoadFloorClearanceMm": round(1000 * min_load_height, 3),
        "minimumLoadSpacingMm": round(1000 * min_load_spacing, 3),
        "arms": form,
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
