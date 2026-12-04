#!/usr/bin/env python3
"""Verify the exported incline push-up's planted supports and bench clearance."""

import argparse
from itertools import pairwise
import json
from math import atan2, degrees, dist
from pathlib import Path

from verify_band_row import midpoint
from verify_dumbbell_bench_press import clipped_pad_height, world
from verify_dumbbell_floor_press import area_near_floor, support_faces
from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point
from verify_quad_set import mesh_data


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/incline-push-up.glb"
MOTION_ID = "oedb-1111"
DURATION = 5.2
FPS = 60
CAMERAS = {"front": "Front · head end and raised", "side": "Side · right and raised"}
PHASES = {"setup": 0, "lower": .45, "bottom": 2.10, "press": 2.65, "reset": 4.70}
CONTACT_TOLERANCE = .001


def footprint(points):
    return tuple((min(point[axis] for point in points), max(point[axis] for point in points)) for axis in (0, 2))


def support_patch(clip, faces, fixed, joint, height, bounds=None):
    indices = {index for index in fixed if clip.skin[index][0][0] == joint}
    patch = [face for face in support_faces(faces, indices) if fixed.keys() >= set(face)]
    region = [((0, 1, 0), CONTACT_TOLERANCE)]
    if bounds is not None:
        (left, right), (near, far) = bounds
        region.extend((((1, 0, 0), right), ((-1, 0, 0), -left), ((0, 0, 1), far), ((0, 0, -1), -near)))
    points = {index: (x, y - height, z) for index in indices | {index for face in patch for index in face}
              for x, y, z in (fixed[index],)}
    planted = {index for index in indices if abs(points[index][1]) < CONTACT_TOLERANCE}
    if bounds is not None:
        planted = {index for index in planted if left <= points[index][0] <= right and near <= points[index][2] <= far}
    return area_near_floor(points, patch, region), planted


def pad_clearance(points, faces, bounds, height, nearest=float("inf")):
    (left, right), (near, far) = bounds
    edges = ((0, left, 1), (0, right, -1), (2, near, 1), (2, far, -1))
    for a, b, c in faces:
        first, second, third = points[a], points[b], points[c]
        if min(first[1], second[1], third[1]) - height >= nearest:
            continue
        if max(first[2], second[2], third[2]) < near or min(first[2], second[2], third[2]) > far:
            continue
        if max(first[0], second[0], third[0]) < left or min(first[0], second[0], third[0]) > right:
            continue
        # A triangle may cross the cushion even when none of its vertices lie inside its edges.
        nearest = min(nearest, clipped_pad_height((first, second, third), edges) - height)
    return nearest


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    metadata = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert metadata["form_reference"] == "https://www.nasm.org/resource-center/exercise-library/incline-push-up"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())

    bench = mesh_data(clip, "Flat bench")
    bench_points = [world(start, bench.index, point) for point in bench.positions]
    pad_height = max(point[1] for point in bench_points)
    pad = [point for point in bench_points if abs(point[1] - pad_height) < .00002]
    bounds = footprint(pad)
    assert abs(pad_height - .46) < .00002 and abs(min(point[1] for point in bench_points)) < .00002
    assert bounds == footprint(bench_points), "The bench base must fit within the top footprint"
    assert min(stop - start for start, stop in bounds) > .6, "The bench top must be broad enough for both hands"

    faces = mesh_faces(clip)
    shoes = {ids[f"Shoe.{side}"] for side in "RL"}
    stable = shoes | {ids[f"{name}.{side}"] for name in ("Palm", "Toe contact") for side in "RL"}
    fixed = {index: skin_point(bind, start) for index, bind in enumerate(clip.skin)
             if all(joint in stable for joint, _, _ in bind)}
    moving = {index: bind for index, bind in enumerate(clip.skin) if index not in fixed}
    heels = [point[1] for index, point in fixed.items()
             if any(joint in shoes and local[1] < -.025 for joint, local, _ in clip.skin[index])]
    assert min(heels) > .070, "The forefeet support the legs while the heels stay lifted"
    areas, contacts = {}, set()
    for side in "RL":
        for label, joint, height, region, minimum in (("palm", "Palm", pad_height, bounds, .0025),
                                                        ("forefoot", "Toe contact", 0, None, .0015)):
            area, planted = support_patch(clip, faces, fixed, ids[f"{joint}.{side}"], height, region)
            assert area > minimum and len(planted) >= 3, (f"{label}.{side}", area)
            areas[f"{label}.{side}"] = area
            contacts.update(planted)

    arms = {side: [ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm")] for side in "RL"}
    legs = {side: [ids[f"{name}.{side}"] for name in ("Thigh", "Shin", "Shoe")] for side in "RL"}
    torso_ids = {ids[name] for name in ("Pelvis", "Spine", "Neck", "Head")}
    torso = {i for i, bind in moving.items() if all(joint in torso_ids for joint, _, _ in bind)}
    torso_faces = [face for face in faces if torso.issuperset(face)]
    floor_clearance = min(point[1] for point in fixed.values())
    bench_gap = float("inf")
    drift = 0
    bottom = range(round(PHASES["bottom"] * FPS), round(PHASES["press"] * FPS) + 1)
    shoulders, hip_heights, bottom_angles = [], [], []
    for frame in range(round(FPS * DURATION) + 1):
        pose = asset.sample(clip.tracks, frame / FPS)
        assert pose[bench.index] == start[bench.index], "The bench must stay fixed"
        for joint in stable:
            assert dist(pose[joint][0], start[joint][0]) < 1e-5, "Both palms and forefeet stay planted"
            assert abs(sum(a * b for a, b in zip(pose[joint][1], start[joint][1], strict=True))) > .99999
        drift = max(drift, *(dist(fixed[index], skin_point(clip.skin[index], pose)) for index in contacts))
        moving_points = {index: skin_point(bind, pose) for index, bind in moving.items()}
        floor_clearance = min(floor_clearance, *(point[1] for point in moving_points.values()))
        points = fixed | moving_points
        bench_gap = pad_clearance(points, faces, bounds, pad_height, bench_gap)
        assert bench_gap >= -.00002, f"The skinned surface enters the bench by {-bench_gap * 1000:.3f} mm (frame {frame})"
        if frame == bottom.start:
            torso_gap = pad_clearance(points, torso_faces, bounds, pad_height)

        shoulders.append(midpoint([world(pose, group[0]) for group in arms.values()]))
        hips = world(pose, ids["Pelvis"])
        knees = midpoint([world(pose, group[1]) for group in legs.values()])
        ankles = midpoint([world(pose, group[2]) for group in legs.values()])
        hip_heights.append(hips[1])
        assert angle_between(shoulders[-1], hips, knees) > 178 and angle_between(hips, knees, ankles) > 178, \
            "Trunk and legs follow one continuous line"
        head_axis, spine_axis = [rotate(pose[ids[name]][1], (0, 1, 0)) for name in ("Head", "Spine")]
        assert angle_between(head_axis, (0, 0, 0), spine_axis) < 2, "The head follows the neck and spine"
        elbows = []
        for side in "RL":
            shoulder, elbow, wrist = [world(pose, joint) for joint in arms[side]]
            hip, knee, ankle = [world(pose, joint) for joint in legs[side]]
            assert angle_between(hip, knee, ankle) > 176, "Each knee stays in line with its hip and ankle"
            elbows.append(elbow)
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .270) < .001
            opening = angle_between(shoulder, elbow, wrist)
            if frame == 0:
                assert 148 < opening < 179.99, f"Start with long arms and soft elbows: {opening:.1f} degrees"
                assert .010 < abs(wrist[0]) - abs(shoulder[0]) < .060 and abs(wrist[2] - shoulder[2]) < .080, \
                    "Start with the palms just wider than shoulder width"
            if frame in bottom:
                rearward = elbow[2] - shoulder[2]
                flare = degrees(atan2(abs(elbow[0] - shoulder[0]), rearward))
                assert rearward > .10 and 18 < flare < 65 and 65 < opening < 100, (rearward, flare, opening)
                bottom_angles.append((flare, opening))
        assert abs(elbows[0][0] + elbows[1][0]) < .001 and dist(elbows[0][1:], elbows[1][1:]) < .001

    first, last = bottom.start, bottom.stop - 1
    assert floor_clearance >= -.00002, f"The skinned surface enters the floor by {-floor_clearance * 1000:.3f} mm"
    assert drift < .00002, f"Support vertices slipped by {drift * 1000:.3f} mm"
    assert .008 < torso_gap < .100, f"Expected the chest above and near the bench: {torso_gap * 1000:.1f} mm"
    for heights in (hip_heights, [point[1] for point in shoulders]):
        assert all(b <= a + .00002 for a, b in pairwise(heights[:first+1]))
        assert max(heights[first:last+1]) - min(heights[first:last+1]) < .00002
        assert all(b >= a - .00002 for a, b in pairwise(heights[last:]))
        assert abs(heights[0] - heights[-1]) < .00001
    shoulder_drop = shoulders[0][1] - shoulders[first][1]
    assert .31 < shoulder_drop < .42
    front, side = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert abs(front[0]) < .02 and front[2] > .78 and front[1] < -.30, "Center Front above the hand contacts"
    assert side[0] < -.97 and abs(side[2]) < .02, "Align Side with the elbow and body line"
    camera = camera_bounds(asset, clip.tracks, clip.vertices + [(bench.index, point) for point in bench.positions],
                           ids, CAMERAS, duration=DURATION, weighted=blended)
    assert max(abs(value) for extent in camera.values() for value in extent.values()) < 1.35
    if bounds_output:
        bounds_output.write_text(json.dumps(camera, indent=2) + "\n")
    return {"bytes": asset.bytes, "sha256": asset.digest, "contactSamples": len(shoulders), "cameraBounds": camera,
            "supportPatchAreasMm2": {name: round(1e6 * area, 1) for name, area in areas.items()},
            "supportDriftMm": round(1000 * drift, 4), "minimumFloorClearanceMm": round(1000 * floor_clearance, 4),
            "minimumBenchClearanceMm": round(1000 * bench_gap, 4), "bottomTorsoClearanceMm": round(1000 * torso_gap, 3),
            "shoulderDropMm": round(1000 * shoulder_drop, 3),
            "bottomElbowFlareAndOpeningDegrees": [round(x, 2) for x in midpoint(bottom_angles)], **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
