#!/usr/bin/env python3
"""Check the exported Y-W-T sequence, skinned floor support, and framing at 60 Hz."""

import argparse
import json
from math import atan2, degrees, dist
from pathlib import Path

from verify_dumbbell_floor_press import area_near_floor, support_faces
from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point
from verify_quad_set import mesh_data


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/prone-ywt-raises.glb"
MOTION_ID = "oedb-1083"
DURATION = 10.6
CAMERAS = {"front": "Overhead · full body", "side": "Side · right and raised"}
PHASES = {"setup": 0, "lift": .45, "y": 1.85, "bend": 2.9, "w": 4.65, "open": 5.70,
          "t": 7.30, "lower": 8.35, "reset": 10}


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    info = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert info["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in info["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in info["coach"].values())
    mat_mesh = mesh_data(clip, "Exercise mat")
    mat, mat_vertices = mat_mesh.index, mat_mesh.positions
    mat_center = start[mat][0]
    mat_points = [tuple(a + b for a, b in zip(mat_center, rotate(start[mat][1], point), strict=True))
                  for point in mat_vertices]
    assert abs(max(point[1] for point in mat_points)) < 1e-6
    zone = tuple((axis, offset) for axis, offset in (
        ((0, 1, 0), .001), ((1, 0, 0), max(p[0] for p in mat_points)),
        ((-1, 0, 0), -min(p[0] for p in mat_points)), ((0, 0, 1), max(p[2] for p in mat_points)),
        ((0, 0, -1), -min(p[2] for p in mat_points)),
    ))
    shoes = {side: {ids[f"Shoe.{side}"], ids[f"Toe contact.{side}"]} for side in "RL"}
    grounded = {"hips": {ids["Pelvis"]}, "right shoe": shoes["R"], "left shoe": shoes["L"]}
    leg_joints = {ids[f"{name}.{side}"] for name in ("Thigh", "Shin") for side in "RL"}
    anchored = grounded["hips"] | shoes["R"] | shoes["L"] | leg_joints
    still = {index: skin_point(bind, start) for index, bind in enumerate(clip.skin)
             if all(joint in anchored for joint, _, _ in bind)}
    moving = {index: bind for index, bind in enumerate(clip.skin) if index not in still}
    faces = mesh_faces(clip)
    patches = {}
    for label, joints in grounded.items():
        group = {index for index in still if any(joint in joints and weight > .5 for joint, _, weight in clip.skin[index])}
        patch = [face for face in support_faces(faces, group) if still.keys() >= set(face)]
        patches[label] = area_near_floor(still, patch, zone)
    assert patches["hips"] > .002 and min(patches[shoe] for shoe in ("right shoe", "left shoe")) > .005, patches
    arms = {side: [ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm")] for side in "RL"}
    arm_points = {side: [index for index, bind in moving.items()
                  if any(joint in group and amount > .70 and offset[1] > .085 for joint, offset, amount in bind)]
                  for side, group in arms.items()}
    palm_points = {side: {index: offset for index, bind in moving.items() for joint, offset, weight in bind
                          if joint == group[-1] and weight == 1} for side, group in arms.items()}
    for side, orientation in (("R", -1), ("L", 1)):
        assert any(p[0] * orientation > .052 and .04 < p[1] < .075 for p in palm_points[side].values()), "Visible thumb"
    neck, head = ids["Neck"], ids["Head"]
    minimum_y = min(point[1] for point in still.values())
    high_neck = start[neck][0][1]
    raised_section = range(round(PHASES["y"] * 60), round(PHASES["lower"] * 60) + 1)
    letters = {round(PHASES[key] * 60): key for key in "ywt"}
    letter_geometry = {}
    for frame in range(round(60 * DURATION) + 1):
        pose = asset.sample(clip.tracks, frame / 60)
        for joint in anchored:
            assert dist(pose[joint][0], start[joint][0]) < 1e-5, "Keep hips and legs steady"
            assert abs(sum(a * b for a, b in zip(pose[joint][1], start[joint][1], strict=True))) > .99999
        points = {index: skin_point(bind, pose) for index, bind in moving.items()}
        minimum_y = min(minimum_y, min(point[1] for point in points.values()))
        high_neck = max(high_neck, pose[neck][0][1])
        head_orientation = pose[head][1]
        assert abs(rotate(head_orientation, (0, 1, 0))[1]) < .02 and rotate(head_orientation, (0, 0, 1))[1] > .995, (
            "Keep gaze towards the mat"
        )
        if frame in raised_section:
            assert min(points[index][1] for skin in arm_points.values() for index in skin) > .070
        if frame not in letters:
            continue
        letter = letters[frame]
        for side, sign in (("R", -1), ("L", 1)):
            shoulder, elbow, wrist = [pose[joint][0] for joint in arms[side]]
            elbow_angle = angle_between(shoulder, elbow, wrist)
            upper_bearing = degrees(atan2(abs(elbow[0] - shoulder[0]), shoulder[2] - elbow[2]))
            thumb_up = rotate(pose[arms[side][-1]][1], (sign, 0, 0))[1]
            if letter == "w":
                assert 75 < elbow_angle < 85 and 115 < upper_bearing < 124
                assert elbow[2] - shoulder[2] > .135 and elbow[2] - wrist[2] > .245
            else:
                expected = 44 if letter == "y" else 90
                assert elbow_angle > 176 and abs(upper_bearing - expected) < .3 and thumb_up > .98
            assert abs(wrist[0]) - abs(shoulder[0]) > .28
            letter_geometry.setdefault(letter, {})[side] = [round(upper_bearing, 2), round(elbow_angle, 2)]
    assert minimum_y >= -.00002, f"The skinned avatar penetrates the floor: {minimum_y * 1000:.3f} mm"
    rise = high_neck - start[neck][0][1]
    assert .018 < rise < .028, "Only a small upper-trunk lift is expected"
    overhead, side = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert overhead[1] < -.999 and side[0] < -.95
    bounds = camera_bounds(asset, clip.tracks, clip.vertices + [(mat, point) for point in mat_vertices],
                           ids, CAMERAS, duration=DURATION, weighted=blended)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "sha256": asset.digest, "contactSamples": round(DURATION * 60) + 1,
            "cameraBounds": bounds, "upperBearingAndElbowDegrees": letter_geometry,
            "upperTrunkLiftMm": round(1000 * rise, 3), "minimumFloorClearanceMm": round(1000 * minimum_y, 3),
            "supportPatchAreasMm2": {name: round(1e6 * area) for name, area in patches.items()}, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
