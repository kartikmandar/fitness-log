#!/usr/bin/env python3
"""Check the exported right-arm row and its three fixed support points at 60 Hz."""

import argparse
from itertools import pairwise
import json
from math import atan2, degrees, dist
from pathlib import Path

from verify_bodyweight_squat import sole_patch_areas
from verify_dumbbell_bench_press import clipped_pad_height, grip_clearance, grip_surface, world
from verify_dumbbell_goblet_squat import clip_polygon, support_area
from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point, vertices_by_joint
from verify_quad_set import mesh_data


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/single-arm-dumbbell-row.glb"
MOTION_ID = "oedb-2502"
DURATION = 5.2
CAMERAS = {"front": "Three-quarter · right", "side": "Side · working arm", "extra": "Front · centered"}
PHASES = {"setup": 0.0, "pull": .45, "hold": 1.95, "lower": 2.95, "reset": 4.65}


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=19, smooth_skin=True)
    weighted, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    asset, ids, setup = clip.asset, clip.indexes, clip.poses[0]
    vertices = vertices_by_joint(clip.vertices)
    faces = mesh_faces(clip)
    metadata = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    bench = mesh_data(clip, "Flat hand support")
    bench_world = [world(setup, bench.index, point) for point in bench.positions]
    top = max(point[1] for point in bench_world)
    top_points = [point for point in bench_world if abs(point[1] - top) < .00001]
    assert abs(top - .455) < .00001 and min(y for _, y, _ in bench_world) == 0
    xmin, xmax = min(x for x, _, _ in top_points), max(x for x, _, _ in top_points)
    zmin, zmax = min(z for _, _, z in top_points), max(z for _, _, z in top_points)
    pad_edges = ((0, xmin, 1), (0, xmax, -1), (2, zmin, 1), (2, zmax, -1))
    pad_region = (((0, 1, 0), top + .001), ((1, 0, 0), xmax), ((-1, 0, 0), -xmin),
                  ((0, 0, 1), zmax), ((0, 0, -1), -zmin))
    right = tuple(ids[f"{name}.R"] for name in ("Upper arm", "Forearm", "Palm", "Grip weight"))
    upper, forearm, palm, weight = right
    assert "Grip weight.L" not in ids
    fixed_joints = set(clip.joints) - set(right)
    static = {index: skin_point(bind, setup) for index, bind in enumerate(clip.skin)
              if all(joint in fixed_joints for joint, _, _ in bind)}
    support_joints = {ids["Palm.L"], ids["Forearm.L"]}
    support_hand = {index for index in static if any(joint in support_joints for joint, _, _ in clip.skin[index])}
    support_triangles = [tuple(static[index] for index in face) for face in faces if support_hand.issuperset(face)]
    pad_area = sum(support_area(clip_polygon(triangle, pad_region)) for triangle in support_triangles
                   if min(point[1] for point in triangle) < top + .001)
    assert pad_area > .00045, "The palm and fingers need visible support across the pad"
    both_feet = {side: ids[f"Toe contact.{side}"] for side in "RL"}
    feet_area = {side: sole_patch_areas(clip, setup, joint) for side, joint in both_feet.items()}
    assert all(min(areas) > .0005 for areas in feet_area.values())
    assert .50 < world(setup, both_feet["R"])[2] - world(setup, both_feet["L"])[2] < .54
    assert world(setup, both_feet["R"])[0] > .16 and world(setup, both_feet["L"])[0] < -.16
    feet_contact = {joint: tuple(point for point in vertices[joint] if abs(world(setup, joint, point)[1]) < .001)
                    for joint in both_feet.values()}
    trunk_start, trunk_end = world(setup, ids["Pelvis"]), world(setup, ids["Spine"], (0, .54, 0))
    trunk_pitch = degrees(atan2(trunk_end[1] - trunk_start[1], abs(trunk_end[2] - trunk_start[2])))
    assert 15 < trunk_pitch < 22, "Use a steady hip hinge with a long back"

    palm_indices = {index for index, bind in enumerate(clip.skin) if any(joint == palm for joint, _, _ in bind)}
    grip_faces = [face for face in faces if not palm_indices.isdisjoint(face)]
    grip_indices = {index for face in grip_faces for index in face}
    center, radius = grip_surface(vertices[palm], vertices[weight])
    assert any(len(clip.skin[index]) > 1 for index in palm_indices)
    static_faces = [face for face in faces if static.keys() >= set(face)]
    moving_faces = [face for face in faces if not static.keys() >= set(face)]
    static_pad_gap = min(clipped_pad_height(tuple(static[index] for index in face), pad_edges) - top
                         for face in static_faces)
    assert 0 < static_pad_gap < .001, "The hand support touches the actual padded bench"

    handle, elbows, elbow_angles = [], [], []
    minimum_shaft_gap = minimum_weight_floor_gap = minimum_moving_pad_gap = float("inf")
    foot_drift = 0
    for frame in range(round(60 * DURATION) + 1):
        pose = asset.sample(clip.tracks, frame / 60)
        assert pose[bench.index] == setup[bench.index]
        for joint in fixed_joints:
            assert dist(pose[joint][0], setup[joint][0]) < .00001
            assert abs(sum(a * b for a, b in zip(pose[joint][1], setup[joint][1], strict=True))) > .99999
        for joint, points in feet_contact.items():
            for point in points:
                foot_drift = max(foot_drift, dist(world(pose, joint, point), world(setup, joint, point)))
        shoulder, elbow, wrist = [world(pose, joint) for joint in (upper, forearm, palm)]
        dumbbell = world(pose, weight, center)
        assert abs(dist(shoulder, elbow) - .309) < .0001 and abs(dist(elbow, wrist) - .270) < .0001
        assert angle_between(elbow, wrist, dumbbell) > 179.85
        assert abs(elbow[0] - shoulder[0]) < .060
        assert abs(rotate(pose[weight][1], (1, 0, 0))[1]) < .21, "The grip stays nearly level"
        quadrant_gap, shaft_gap = grip_clearance(clip, pose, weight, (grip_faces, grip_indices), center, radius)
        assert quadrant_gap < .002
        minimum_shaft_gap = min(minimum_shaft_gap, shaft_gap)
        minimum_weight_floor_gap = min(minimum_weight_floor_gap, *(world(pose, weight, p)[1] for p in vertices[weight]))
        if frame % 3 == 0:
            points = static | {index: skin_point(bind, pose) for index, bind in enumerate(clip.skin) if index not in static}
            possible = [tuple(points[index] for index in face) for face in moving_faces
                        if any(xmin <= points[index][0] <= xmax for index in face)]
            nearest = min((clipped_pad_height(triangle, pad_edges) - top for triangle in possible), default=float("inf"))
            minimum_moving_pad_gap = min(minimum_moving_pad_gap, nearest)
        handle.append(dumbbell)
        elbows.append(elbow)
        elbow_angles.append(angle_between(shoulder, elbow, wrist))

    pull, hold, lower, reset = (round(60 * PHASES[name]) for name in ("pull", "hold", "lower", "reset"))
    rise = handle[hold][1] - handle[0][1]
    retreat = elbows[hold][2] - elbows[0][2]
    assert .20 < rise < .30 and .25 < retreat < .32
    assert elbow_angles[0] > 168 and 91 < elbow_angles[hold] < 110
    assert all(b[1] >= a[1] - .00001 for a, b in pairwise(handle[pull:hold + 1]))
    assert all(b[1] <= a[1] + .00001 for a, b in pairwise(handle[lower:reset + 1]))
    assert max(dist(handle[hold], point) for point in handle[hold:lower + 1]) < .00001
    assert dist(handle[0], handle[-1]) < .00001 and foot_drift < .00001
    assert minimum_weight_floor_gap > .20 and minimum_moving_pad_gap > 0
    assert 0 < minimum_shaft_gap < .001
    three_quarter, side, front = [rotate(setup[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert three_quarter[0] < -.60 and three_quarter[2] > .60 and side[0] < -.97 and front[2] > .96
    bounds = camera_bounds(asset, clip.tracks, clip.vertices + [(bench.index, point) for point in bench.positions],
                           ids, CAMERAS, duration=DURATION, weighted=weighted)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": asset.bytes,
        "sha256": asset.digest,
        "cameraBounds": bounds,
        "contactSamples": len(handle),
        "loadRiseMm": round(1000 * rise, 3),
        "elbowRetreatMm": round(1000 * retreat, 3),
        "elbowsAtHangAndHold": [round(elbow_angles[index], 2) for index in (0, hold)],
        "footDriftMm": round(1000 * foot_drift, 4),
        "supportPalmPatchAreaMm2": round(1e6 * pad_area, 1),
        "palmHeightAboveBenchMm": round(1000 * static_pad_gap, 4),
        "minimumHandShaftClearanceMm": round(1000 * minimum_shaft_gap, 4),
        "lowestDumbbellClearanceMm": round(1000 * minimum_weight_floor_gap, 3),
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
