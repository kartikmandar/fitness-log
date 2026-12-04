#!/usr/bin/env python3
"""Verify the curl's exported grips, planted stance, and isolated elbow motion."""

import argparse
import gzip
from itertools import pairwise
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_dumbbell_bench_press import grip_clearance, grip_surface, world
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, contact_clearance, load_repetition, rotate, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/dumbbell-biceps-curl.glb"
MOTION_ID = "oedb-92"
DURATION = 5
RATE = 60
CAMERAS = {"front": "Front · standing", "side": "Side · right"}
PHASES = {"setup": 0.0, "curl": .4, "top": 2.0, "lower": 2.35, "reset": 4.55}
SHOES = ("Toe contact.R", "Toe contact.L")


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=20, smooth_skin=True)
    assert len(clip.vertices) == len(clip.skin), "The exported curl uses rigid segment skinning"
    asset, ids = clip.asset, clip.indexes
    start = clip.poses[0]
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())

    vertices = vertices_by_joint(clip.vertices)
    soles = {}
    for name in SHOES:
        joint = ids[name]
        points = {point for point in vertices[joint] if abs(world(start, joint, point)[1]) < 1e-5}
        for patch in ([point[0] for point in points if point[1] < -.065],
                      [point[0] for point in points if point[1] > .045]):
            assert len(patch) >= 3 and min(patch) < -.015 < .015 < max(patch), "Both shoes need broad floor contact"
        soles[joint] = points

    arms = {side: [ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm", "Grip weight")] for side in "RL"}
    stationary = set(clip.joints) - {joint for group in arms.values() for joint in group[1:]}
    grip = {side: grip_surface(vertices[group[2]], vertices[group[3]]) for side, group in arms.items()}
    faces = mesh_faces(clip)
    hands = {}
    for side, (_, _, palm, _) in arms.items():
        fingers = {index for index, (joint, _) in enumerate(clip.vertices) if joint == palm}
        hand_faces = [face for face in faces if fingers.intersection(face)]
        hands[side] = hand_faces, {index for face in hand_faces for index in face}
    protected = [ids[name] for name in ("Pelvis", "Spine", "Neck", "Head", "Upper arm.R",
                                       "Upper arm.L", "Thigh.R", "Thigh.L")]
    body_vertices = [world(start, joint, point) for joint in protected for point in vertices[joint]]

    measures = {side: [] for side in "RL"}
    shoulder_drift = elbow_drift = sole_drift = sole_clearance = fist_gap = handle_grade = mirror_error = 0
    minimum_wrist_angle = 180.0
    body_gap = float("inf")
    for frame in range(RATE * DURATION + 1):
        pose = asset.sample(clip.tracks, frame / RATE)
        for joint in stationary:
            position, rotation = pose[joint]
            original, orientation = start[joint]
            assert dist(position, original) < .001, "Legs, hips, ribs and upper arms stay still"
            assert abs(sum(a * b for a, b in zip(rotation, orientation))) > .99999
        for joint, points in soles.items():
            for point in points:
                contact = world(pose, joint, point)
                sole_clearance = max(sole_clearance, abs(contact[1]))
                sole_drift = max(sole_drift, dist(contact, world(start, joint, point)))
        for side, (upper, lower, palm, weight) in arms.items():
            shoulder, elbow, wrist = [world(pose, joint) for joint in (upper, lower, palm)]
            center, radius = grip[side]
            handle = world(pose, weight, center)
            shoulder_drift = max(shoulder_drift, dist(shoulder, world(start, upper)))
            elbow_drift = max(elbow_drift, dist(elbow, world(start, lower)))
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .270) < .001
            minimum_wrist_angle = min(minimum_wrist_angle, angle_between(elbow, wrist, handle))
            quadrant_gap, _ = grip_clearance(clip, pose, weight, hands[side], center, radius)
            fist_gap = max(fist_gap, quadrant_gap)
            handle_grade = max(handle_grade, abs(rotate(pose[weight][1], (1, 0, 0))[1]))
            palm_normal = rotate(pose[palm][1], (0, 0, 1))
            measure = (handle, 180 - angle_between(shoulder, elbow, wrist), palm_normal)
            measures[side].append(measure)

            # The plates occupy a conservative cylinder along each end of the handle.
            # Their radial envelope is checked against the nearby body mesh.
            _, (qx, qy, qz, qw) = pose[weight]
            inverse = (-qx, -qy, -qz, qw)
            for x, y, z in body_vertices:
                delta = (x - handle[0], y - handle[1], z - handle[2])
                if max(map(abs, delta)) > .16:
                    continue
                across, a, b = rotate(inverse, delta)
                axial_gap = max(.051 - abs(across), abs(across) - .111)
                radial_gap = hypot(a, b) - .078
                body_gap = min(body_gap, max(axial_gap, radial_gap))

        right, left = (measures[side][-1][0] for side in "RL")
        mirror_error = max(mirror_error, dist(right, (-left[0], left[1], left[2])))
        assert right[0] - left[0] > .52, "Keep the separate weights comfortably apart"

    assert max(shoulder_drift, elbow_drift, sole_drift, sole_clearance, fist_gap, mirror_error) < .002
    assert minimum_wrist_angle > 179.85 and handle_grade < .18
    assert body_gap > 0, f"Weight plate intersects the modeled body by {-1000 * body_gap:.2f} mm"
    pelvis, chest = [world(start, ids[name]) for name in ("Pelvis", "Neck")]
    assert abs(degrees(atan2(pelvis[2] - chest[2], chest[1] - pelvis[1])) - 2.5) < .1
    for side in "RL":
        hip, knee, ankle = [world(start, ids[f"{name}.{side}"]) for name in ("Thigh", "Shin", "Shoe")]
        assert 5 < 180 - angle_between(hip, knee, ankle) < 11, "Maintain slightly bent knees"

    curl, top, lower, reset = (round(RATE * PHASES[name]) for name in ("curl", "top", "lower", "reset"))
    form = {}
    for side, points in measures.items():
        positions = [position for position, _, _ in points]
        flexion = [angle for _, angle, _ in points]
        height = [position[1] for position in positions]
        rise = height[top] - height[0]
        shoulder_height = world(start, arms[side][0])[1]
        assert .515 < rise < .570 and .05 < shoulder_height - height[top] < .15
        assert 10 < flexion[0] < 18 and 121 < flexion[top] < 134
        assert points[0][2][2] < -.95 and points[top][2][1] > .74 and points[top][2][2] > .61
        assert all(b >= a - .0001 for a, b in pairwise(height[curl:top + 1]))
        assert all(b <= a + .0001 for a, b in pairwise(height[lower:reset + 1]))
        assert max(height[top:lower + 1]) - min(height[top:lower + 1]) < .001
        assert max(dist(positions[0], point) for point in positions[reset:]) < .001
        assert max(dist(a, b) for a, b in pairwise(positions)) < .014
        form[side] = {"elbowFlexionDegrees": [round(flexion[i], 2) for i in (0, top)],
                      "weightRiseMm": round(1000 * rise, 3)}

    front, side = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[2] > .999 and side[0] < -.999, "Use a straight front view and a true right profile"
    contact_clearance(clip, SHOES)
    if bounds_output:
        bounds = camera_bounds(asset, clip.tracks, clip.vertices, ids, CAMERAS, duration=DURATION)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")

    compressed_size = len(gzip.compress(path.read_bytes(), mtime=0))
    assert compressed_size < 150 * 1024
    return {
        "bytes": asset.bytes,
        "gzipBytes": compressed_size,
        "sha256": asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": RATE * DURATION + 1,
        "worstSoleClearanceMm": round(1000 * sole_clearance, 3),
        "worstSoleDriftMm": round(1000 * sole_drift, 3),
        "shoulderDriftMm": round(1000 * shoulder_drift, 3),
        "elbowDriftMm": round(1000 * elbow_drift, 3),
        "largestFourQuadrantGripClearanceMm": round(1000 * fist_gap, 3),
        "minimumPlateBodySeparationMm": round(1000 * body_gap, 3),
        "minimumWristAngleDegrees": round(minimum_wrist_angle, 3),
        "form": form,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
