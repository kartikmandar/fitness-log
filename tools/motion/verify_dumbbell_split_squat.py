#!/usr/bin/env python3
"""Verify the weighted split squat's fixed supports, knee path and neutral grips at 60 Hz."""

import argparse
import json
from math import atan2, degrees, dist
from pathlib import Path

from verify_dumbbell_bench_press import grip_clearance, grip_surface, world
from verify_dumbbell_floor_press import area_near_floor, support_faces
from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/dumbbell-split-squat.glb"
MOTION_ID = "oedb-1366"
DURATION = 5.2
CAMERAS = {"front": "Front · standing and raised", "side": "Side · right and raised"}
PHASES = {"setup": 0, "lower": .45, "bottom": 2.10, "rise": 2.60, "reset": 4.65}


def near_floor_patches(clip, points, feet):
    faces = mesh_faces(clip)
    patches = {}
    for label, joint in feet.items():
        # The shoe section includes the hinge near the ball, even with its
        # heel raised. Only measure the rear half when testing heel contact.
        heel = label.endswith("heel")
        indices = {index for index in points if any(node == joint and weight > .99 and (not heel or local[1] < .060)
                                                   for node, local, weight in clip.skin[index])}
        shoes = [face for face in support_faces(faces, indices) if points.keys() >= set(face)]
        patches[label] = area_near_floor(points, shoes, (((0, 1, 0), .001),))
    return patches


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=20, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    info = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert info["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in info["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in info["coach"].values())
    assert "Right foot forward" in info["coach"]["setup"]["cue"]
    feet = {"front heel": ids["Shoe.R"], "front forefoot": ids["Toe contact.R"],
            "rear heel": ids["Shoe.L"], "rear forefoot": ids["Toe contact.L"]}
    fixed_joints = set(feet.values())
    fixed_points = {index: skin_point(bind, start) for index, bind in enumerate(clip.skin)
                    if all(joint in fixed_joints for joint, _, _ in bind)}
    moving = {index: bind for index, bind in enumerate(clip.skin) if index not in fixed_points}
    patches = near_floor_patches(clip, fixed_points, feet)
    assert min(patches[part] for part in ("front heel", "front forefoot", "rear forefoot")) > .002, patches
    rear_heel = [point[1] for index, point in fixed_points.items()
                 if any(joint == feet["rear heel"] and offset[1] < -.025 for joint, offset, _ in clip.skin[index])]
    assert patches["rear heel"] == 0 and min(rear_heel) > .10, patches
    assert .239 < start[feet["front forefoot"]][0][0] - start[feet["rear forefoot"]][0][0] < .241

    legs = {side: [ids[f"{name}.{side}"] for name in ("Thigh", "Shin", "Shoe")] for side in "RL"}
    rear_leg = set(legs["L"][:2])
    near_rear_knee = [index for index, bind in moving.items() if any(joint in rear_leg for joint, _, _ in bind)
                      and dist(skin_point(bind, start), start[legs["L"][1]][0]) < .085]
    assert len(near_rear_knee) > 50
    arms = {side: [ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm", "Grip weight")] for side in "RL"}
    rigid, faces = vertices_by_joint(clip.vertices), mesh_faces(clip)
    grip_pieces = {}
    for side, (_, _, palm, weight) in arms.items():
        indices = {index for index, bind in moving.items() if any(joint == palm for joint, _, _ in bind)}
        assert any(len(clip.skin[index]) > 1 for index in indices), "Palm and cuff must share the weighted surface"
        triangles = [face for face in faces if indices.intersection(face)]
        grip_pieces[side] = triangles, {index for face in triangles for index in face}
    grips = {side: grip_surface(rigid[parts[-2]], rigid[parts[-1]]) for side, parts in arms.items()}

    minimum_y, min_grip, max_knee_error = min(p[1] for p in fixed_points.values()), float("inf"), 0
    travel = []
    bottom = range(round(PHASES["bottom"] * 60), round(PHASES["rise"] * 60) + 1)
    for frame in range(round(60 * DURATION) + 1):
        pose = asset.sample(clip.tracks, frame / 60)
        for joint in fixed_joints:
            assert dist(pose[joint][0], start[joint][0]) < 1e-5, "Both feet must stay in the same stance"
            assert abs(sum(a * b for a, b in zip(pose[joint][1], start[joint][1], strict=True))) > .99999
        points = {index: skin_point(bind, pose) for index, bind in moving.items()}
        minimum_y = min(minimum_y, min(point[1] for point in points.values()))
        hips, neck = (pose[ids[name]][0] for name in ("Pelvis", "Neck"))
        assert dist((hips[0], hips[2]), (start[ids["Pelvis"]][0][0], start[ids["Pelvis"]][0][2])) < .001
        pitch = degrees(atan2(hips[2] - neck[2], neck[1] - hips[1]))
        assert 2.9 < pitch < 8.6 and rotate(pose[ids["Pelvis"]][1], (1, 0, 0))[0] > .99999
        for side, (hip, knee, ankle) in legs.items():
            foot_error = abs(pose[knee][0][0] - pose[ankle][0][0])
            max_knee_error = max(max_knee_error, foot_error)
            assert foot_error < .001, "Knees track in the same plane as their corresponding feet"
            if frame in bottom and side == "R":
                assert 5 > abs(degrees(atan2(pose[hip][0][1] - pose[knee][0][1], pose[hip][0][2] - pose[knee][0][2])))
                knee_opening = angle_between(pose[hip][0], pose[knee][0], pose[ankle][0])
                assert 73 < knee_opening < 87, knee_opening
        for side, (upper, lower, palm, weight) in arms.items():
            shoulder, elbow, wrist, handle = (world(pose, joint) for joint in (upper, lower, palm, weight))
            assert angle_between(elbow, wrist, handle) > 179.85
            assert .55 < shoulder[1] - wrist[1] < .60 and abs(shoulder[2] - wrist[2]) < .015
            shaft = rotate(pose[weight][1], (1, 0, 0))
            assert abs(shaft[1]) < .025 and abs(shaft[2]) > .99, "Both grips stay neutral and the weights level"
            center, radius = grips[side]
            quadrant, clearance = grip_clearance(clip, pose, weight, grip_pieces[side], center, radius)
            assert quadrant < .002
            min_grip = min(min_grip, clearance)
        assert world(pose, arms["R"][-1])[0] - world(pose, arms["L"][-1])[0] > .50
        travel.append((hips[1], min(points[index][1] for index in near_rear_knee)))

    assert minimum_y >= -.00002, f"The skinned surface penetrates the floor: {minimum_y * 1000:.3f} mm"
    knee_at_bottom = min(travel[frame][1] for frame in bottom)
    assert .005 < knee_at_bottom < .036, knee_at_bottom
    drop = max(hips for hips, _ in travel) - min(hips for hips, _ in travel)
    assert .315 < drop < .330 and abs(travel[0][0] - travel[-1][0]) < 1e-5
    assert .0004 < min_grip < .001, "Hands should wrap both handles without penetrating their shafts"
    front, side = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[2] > .96 and side[0] < -.97
    bounds = camera_bounds(asset, clip.tracks, clip.vertices, ids, CAMERAS, duration=DURATION, weighted=blended)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "sha256": asset.digest, "contactSamples": len(travel), "cameraBounds": bounds,
            "hipDropMm": round(1000 * drop, 3), "minimumFloorClearanceMm": round(1000 * minimum_y, 4),
            "rearKneeBottomClearanceMm": round(1000 * knee_at_bottom, 3), "maxKneeTrackingErrorMm": round(1000 * max_knee_error, 4),
            "minimumHandShaftClearanceMm": round(1000 * min_grip, 4),
            "footPatchAreasMm2": {name: round(1e6 * area, 1) for name, area in patches.items()}, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
