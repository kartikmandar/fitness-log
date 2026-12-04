#!/usr/bin/env python3
"""Verify the shallow wall push-up from its exported meshes and joint tracks."""

import argparse
from itertools import pairwise
import json
from math import atan2, degrees, dist
from pathlib import Path

from verify_hinge import verify_hinge_skin
from verify_pushup import angle_between, camera_bounds, combine, load_repetition, rotate, skin_point, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/shallow-wall-push-up.glb"
MOTION_ID = "shallow-wall-push-up"
WALL_NAME = "Wall contact surface"
CAMERAS = {"front": "Rear · elevated", "side": "Side · right"}


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip)
    asset, indexes = clip.asset, clip.indexes
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    phases = metadata["coach"]
    expected_phases = {"setup": 0.0, "lower": 0.4, "bottom": 1.9, "press": 2.3, "reset": 3.6}
    assert {name: phase["start"] for name, phase in phases.items()} == expected_phases
    assert all(phase["cue"].strip() for phase in phases.values())

    vertices = vertices_by_joint(clip.vertices)
    wall = indexes[WALL_NAME]
    wall_mesh = asset.model["nodes"][wall]["mesh"]
    wall_attribute = asset.model["meshes"][wall_mesh]["primitives"][0]["attributes"]["POSITION"]
    wall_local_vertices = asset.accessor(wall_attribute)
    initial = clip.poses[0]

    def world(pose, joint, point=(0, 0, 0)):
        position, rotation = pose[joint]
        return combine(position, rotate(rotation, point))

    wall_vertices = [world(initial, wall, point) for point in wall_local_vertices]
    wall_face = max(z for _, y, z in wall_vertices if y > .1)
    assert abs(wall_face + .595) < .001
    left = min(x for x, _, _ in wall_vertices)
    right = max(x for x, _, _ in wall_vertices)
    wall_top = max(y for _, y, _ in wall_vertices)
    heel_depths, toe_depths = [], []
    palm_contacts, sole_contacts = {}, {}
    for side in "RL":
        palm = indexes[f"Palm.{side}"]
        palm_contacts[side] = [point for point in vertices[palm]
                               if abs(world(initial, palm, point)[2] - wall_face) < .00005]
        # Demand a broad heel-of-palm patch and distinct finger-pad contact.
        height = [world(initial, palm, point)[1] for point in palm_contacts[side]]
        width = [world(initial, palm, point)[0] for point in palm_contacts[side]]
        assert len(height) >= 12 and max(height) - min(height) > .10 and max(width) - min(width) > .06
        sole = indexes[f"Toe contact.{side}"]
        sole_contacts[side] = [point for point in vertices[sole] if abs(world(initial, sole, point)[1]) < .00005]
        sole_world = [world(initial, sole, point) for point in sole_contacts[side]]
        across, _, depths = zip(*sole_world)
        assert len(depths) >= 9 and max(depths) - min(depths) > .19 and max(across) - min(across) > .025
        heel_depths.append(max(depths))
        toe_vertices = [world(initial, sole, point)[2] for point in vertices[sole]]
        toe_depths.append(min(toe_vertices))

    assert max(heel_depths) - min(heel_depths) < .001 and max(toe_depths) - min(toe_depths) < .001
    toe_standoff = min(toe_depths) - wall_face
    assert .39 < toe_standoff < .43

    elbow_angles = {side: [] for side in "RL"}
    elbow_positions = {side: [] for side in "RL"}
    wall_gap, palm_drift, floor_gap, foot_drift = 0, 0, 0, 0
    body_line_error, min_face_gap = 0, float("inf")
    min_wall_surface_gap = float("inf")
    chest_depths = []
    for frame in range(241):
        sample = asset.sample(clip.tracks, frame / 60)
        assert sample[wall] == initial[wall]
        pelvis, neck, head = [world(sample, indexes[name]) for name in ("Pelvis", "Neck", "Head")]
        shoulders, hips, ankles = [], [], []
        for side, sign in (("R", 1), ("L", -1)):
            shoulder, elbow, wrist, hip, knee, ankle = [
                world(sample, indexes[f"{name}.{side}"]) for name in
                ("Upper arm", "Forearm", "Palm", "Thigh", "Shin", "Shoe")
            ]
            shoulders.append(shoulder)
            hips.append(hip)
            ankles.append(ankle)
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .270) < .001
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            assert 177.8 < angle_between(hip, knee, ankle) < 178.2
            assert max(abs(hip[0] - knee[0]), abs(knee[0] - ankle[0])) < .001
            assert elbow[1] + .05 < shoulder[1] and sign * (elbow[0] - shoulder[0]) > .025
            elbow_angles[side].append(angle_between(shoulder, elbow, wrist))
            elbow_positions[side].append(elbow)
            palm_joint, sole_joint = [indexes[f"{name}.{side}"] for name in ("Palm", "Toe contact")]
            for point in palm_contacts[side]:
                x, y, z = world(sample, palm_joint, point)
                assert left < x < right and 1.3 < y < wall_top
                wall_gap = max(wall_gap, abs(z - wall_face))
                palm_drift = max(palm_drift, dist((x, y, z), world(initial, palm_joint, point)))
            for point in sole_contacts[side]:
                sole_point = world(sample, sole_joint, point)
                floor_gap = max(floor_gap, abs(sole_point[1]))
                foot_drift = max(foot_drift, dist(sole_point, world(initial, sole_joint, point)))

        assert abs(shoulders[0][1] - shoulders[1][1]) < .001
        assert abs(elbow_positions["R"][-1][1] - elbow_positions["L"][-1][1]) < .001
        assert abs(elbow_positions["R"][-1][0] + elbow_positions["L"][-1][0]) < .001
        assert angle_between(pelvis, neck, head) > 179.9
        body_line_error = max(body_line_error, 180 - angle_between(
            (0, ankles[0][1], ankles[0][2]), (0, hips[0][1], hips[0][2]), neck
        ))
        chest_depths.append(sum(point[2] for point in shoulders) / 2)

        for joint, points in vertices.items():
            mesh = [world(sample, joint, point) for point in points]
            if joint == indexes["Head"]:
                min_face_gap = min(min_face_gap, min(point[2] - wall_face for point in mesh))
            min_wall_surface_gap = min(min_wall_surface_gap, *(point[2] - wall_face for point in mesh))
            assert min(point[1] for point in mesh) > -.0001, "Avatar crosses the floor"
        mesh = [skin_point(bind, sample) for bind in blended]
        assert min(point[1] for point in mesh) > -.0001, "Weighted surface crosses the floor"
        min_wall_surface_gap = min(min_wall_surface_gap, *(point[2] - wall_face for point in mesh))
        assert min_wall_surface_gap >= 0, "Avatar crosses the wall"

    assert max(wall_gap, palm_drift, floor_gap, foot_drift) < .001
    assert body_line_error < .1 and min_face_gap > .38
    lower_at = round(60 * expected_phases["lower"])
    bottom_at = round(60 * expected_phases["bottom"])
    press_at = round(60 * expected_phases["press"])
    reset_at = round(60 * expected_phases["reset"])
    chest_advance = chest_depths[0] - chest_depths[bottom_at]
    assert .055 < chest_advance < .085
    assert all(a >= b - 1e-5 for a, b in pairwise(chest_depths[lower_at:bottom_at + 1]))
    assert max(chest_depths[bottom_at:press_at]) - min(chest_depths[bottom_at:press_at]) < 1e-5
    assert all(a <= b + 1e-5 for a, b in pairwise(chest_depths[press_at:reset_at + 1]))
    assert abs(chest_depths[0] - chest_depths[-1]) < .001
    for side, angles in elbow_angles.items():
        assert 163 < angles[0] < 175 and 119 < angles[bottom_at] < 129
        assert angles[bottom_at] <= min(angles) + .05 and angles[0] >= max(angles) - .05
        start, bottom = elbow_positions[side][0], elbow_positions[side][bottom_at]
        assert .081 < start[1] - bottom[1] < .11
        assert .045 < abs(bottom[0]) - abs(start[0]) < .080

    first, second = [rotate(initial[indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert first[2] < -.95 and 12 < degrees(atan2(-first[1], -first[2])) < 19
    assert second[0] < -.999 and abs(second[1]) < .001 and abs(second[2]) < .001
    if bounds_output:
        framed_vertices = clip.vertices + [(wall, point) for point in wall_local_vertices]
        bounds = camera_bounds(asset, clip.tracks, framed_vertices, indexes, CAMERAS, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": asset.bytes,
        "sha256": asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": len(chest_depths),
        "standingToeToWallMm": round(1000 * toe_standoff, 3),
        "minimumFaceClearanceMm": round(1000 * min_face_gap, 3),
        "minimumWallSurfaceClearanceMm": round(1000 * min_wall_surface_gap, 3),
        "greatestPalmWallGapMm": round(1000 * wall_gap, 3),
        "greatestPalmDriftMm": round(1000 * palm_drift, 3),
        "greatestSoleFloorGapMm": round(1000 * floor_gap, 3),
        "greatestSoleDriftMm": round(1000 * foot_drift, 3),
        "wholeBodyAdvanceMm": round(1000 * chest_advance, 3),
        "bodyLineErrorDegrees": round(body_line_error, 3),
        "startAndBottomElbowDegrees": {side: [round(angles[0], 2), round(angles[bottom_at], 2)]
                                       for side, angles in elbow_angles.items()},
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
