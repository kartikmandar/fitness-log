#!/usr/bin/env python3
"""Check the exported knee push-up at 60 Hz, including the actual support mesh."""

import argparse
import json
from itertools import pairwise
from math import atan2, degrees, dist
from pathlib import Path

from verify_band_row import midpoint
from verify_dumbbell_bench_press import world
from verify_dumbbell_floor_press import area_near_floor, support_faces
from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point
from verify_quad_set import mesh_data


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/knee-push-up.glb"
MOTION_ID = "oedb-1218"
DURATION = 5.2
CAMERAS = {"front": "Front · head end and raised", "side": "Side · right and raised"}
PHASES = {"setup": 0, "lower": .45, "bottom": 2.10, "press": 2.65, "reset": 4.70}
FPS = 60


def support_areas(clip, fixed, supports, region):
    faces = mesh_faces(clip)
    areas = {}
    for label, joint in supports.items():
        patch = support_faces(faces, {index for index in fixed if clip.skin[index][0][0] == joint})
        areas[label] = area_near_floor(fixed, [face for face in patch if fixed.keys() >= set(face)], region)
    return areas


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    mat = mesh_data(clip, "Exercise mat")
    mat_points = [world(start, mat.index, point) for point in mat.positions]
    assert max(point[1] for point in mat_points) == 0
    region = (((0, 1, 0), .001), ((1, 0, 0), max(p[0] for p in mat_points)),
              ((-1, 0, 0), -min(p[0] for p in mat_points)), ((0, 0, 1), max(p[2] for p in mat_points)),
              ((0, 0, -1), -min(p[2] for p in mat_points)))
    supports = {f"{name}.{side}": ids[f"{joint}.{side}"] for side in "RL"
                for name, joint in (("palm", "Palm"), ("knee", "Shin"))}
    stable = set(supports.values()) | {ids[f"{name}.{side}"] for name in ("Shoe", "Toe contact") for side in "RL"}
    fixed = {index: skin_point(bind, start) for index, bind in enumerate(clip.skin)
             if all(joint in stable for joint, _, _ in bind)}
    moving = {index: bind for index, bind in enumerate(clip.skin) if index not in fixed}
    areas = support_areas(clip, fixed, supports, region)
    assert min(areas[name] for name in ("palm.R", "palm.L")) > .003, areas
    assert min(areas[name] for name in ("knee.R", "knee.L")) > .0013, areas
    assert all(abs(world(start, supports[f"palm.{side}"])[2] - world(start, ids[f"Upper arm.{side}"])[2]) < .02
               for side in "RL"), "Start with the palms under the shoulders"
    arms = {side: [ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm")] for side in "RL"}
    knees = [supports[f"knee.{side}"] for side in "RL"]

    floor_drift = 0
    lowest = min(point[1] for point in fixed.values())
    shoulder_centers, hip_heights, bottom_angles = [], [], []
    bottom = range(round(PHASES["bottom"] * FPS), round(PHASES["press"] * FPS) + 1)
    for frame in range(round(FPS * DURATION) + 1):
        pose = asset.sample(clip.tracks, frame / FPS)
        for joint in stable:
            movement = dist(pose[joint][0], start[joint][0])
            assert movement < 1e-5, "Both palms and both knees stay planted"
            assert abs(sum(a * b for a, b in zip(pose[joint][1], start[joint][1], strict=True))) > .99999
            floor_drift = max(floor_drift, movement)
        lowest = min(lowest, *(skin_point(bind, pose)[1] for bind in moving.values()))
        hip_center = world(pose, ids["Pelvis"])
        shoulders = midpoint([world(pose, side[0]) for side in arms.values()])
        knee_center = midpoint([world(pose, knee) for knee in knees])
        shoulder_centers.append(shoulders)
        hip_heights.append(hip_center[1])
        assert angle_between(shoulders, hip_center, knee_center) > 179.5, "The hips must follow the torso"
        assert abs(hip_center[0]) < .001
        head_axis, spine_axis = [rotate(pose[ids[name]][1], (0, 1, 0)) for name in ("Head", "Spine")]
        assert angle_between(head_axis, (0, 0, 0), spine_axis) < .5, "Avoid leading with the chin"
        elbows = []
        for side in "RL":
            shoulder, elbow, wrist = [world(pose, joint) for joint in arms[side]]
            elbows.append(elbow)
            opening = angle_between(shoulder, elbow, wrist)
            if frame == 0:
                assert 155 < opening < 169, f"Begin with long arms: {opening:.1f} degrees"
            if frame in bottom:
                rearward = elbow[2] - shoulder[2]
                flare = degrees(atan2(abs(elbow[0] - shoulder[0]), rearward))
                assert rearward > .20 and 25 < flare < 37 and 57 < opening < 66, (rearward, flare, opening)
                bottom_angles.append((flare, opening))
        assert abs(elbows[0][0] + elbows[1][0]) < .001 and dist(elbows[0][1:], elbows[1][1:]) < .001

    first, last = bottom.start, bottom.stop - 1
    assert lowest >= -.00002, f"The skinned surface penetrates the floor: {lowest * 1000:.3f} mm"
    for heights in (hip_heights, [point[1] for point in shoulder_centers]):
        assert all(b <= a + .00002 for a, b in pairwise(heights[:first+1]))
        assert max(heights[first:last+1]) - min(heights[first:last+1]) < .00002
        assert all(b >= a - .00002 for a, b in pairwise(heights[last:]))
        assert abs(heights[0] - heights[-1]) < .00001
    shoulder_drop = shoulder_centers[0][1] - shoulder_centers[first][1]
    assert .310 < shoulder_drop < .335
    front, side = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[2] > .83 and side[0] < -.97
    bounds = camera_bounds(asset, clip.tracks, clip.vertices + [(mat.index, point) for point in mat.positions], ids,
                           CAMERAS, duration=DURATION, weighted=blended)
    assert max(abs(value) for extent in bounds.values() for value in extent.values()) < 1.20
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "sha256": asset.digest, "contactSamples": len(shoulder_centers),
            "cameraBounds": bounds, "shoulderDropMm": round(1000 * shoulder_drop, 3),
            "minimumFloorClearanceMm": round(1000 * lowest, 4), "supportDriftMm": round(1000 * floor_drift, 4),
            "bottomElbowFlareAndOpeningDegrees": [round(x, 2) for x in midpoint(bottom_angles)],
            "supportPatchAreasMm2": {name: round(1e6 * area, 1) for name, area in areas.items()}, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
