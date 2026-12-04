#!/usr/bin/env python3
"""Check the exported floor press at 60 Hz, including skinned floor and grip contact."""

import argparse
from itertools import pairwise
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_dumbbell_bench_press import grip_clearance, grip_surface, world
from verify_dumbbell_goblet_squat import clip_polygon, support_area
from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/dumbbell-floor-press.glb"
MOTION_ID = "oedb-1084"
DURATION = 5
MAT = "Exercise mat"
CAMERAS = {"front": "Overhead · full body", "side": "Side · right and raised"}
PHASES = {"setup": 0.0, "lower": .4, "bottom": 2.0, "press": 2.4, "reset": 4.5}


def support_faces(faces, indices):
    return [face for face in faces if sum(index in indices for index in face) >= 2]


def area_near_floor(points, faces, region):
    triangles = (tuple(points[index] for index in face) for face in faces)
    return sum(support_area(clip_polygon(triangle, region))
               for triangle in triangles if min(point[1] for point in triangle) < .001)


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=20, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    faces = mesh_faces(clip)
    vertices = vertices_by_joint(clip.vertices)
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    mat = ids[MAT]
    primitive, = asset.model["meshes"][asset.model["nodes"][mat]["mesh"]]["primitives"]
    mat_points = asset.accessor(primitive["attributes"]["POSITION"])
    mat_world = [world(start, mat, point) for point in mat_points]
    assert max(y for _, y, _ in mat_world) == 0
    xmin, xmax = min(x for x, _, _ in mat_world), max(x for x, _, _ in mat_world)
    zmin, zmax = min(z for _, _, z in mat_world), max(z for _, _, z in mat_world)
    contact_region = (((0, 1, 0), .001), ((1, 0, 0), xmax), ((-1, 0, 0), -xmin),
                      ((0, 0, 1), zmax), ((0, 0, -1), -zmin))

    arms = {side: [ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm", "Grip weight")] for side in "RL"}
    upper_arms = {side: {index for index, bind in enumerate(clip.skin)
                         if any(joint == group[0] and local[1] > .145 and weight > .55
                                for joint, local, weight in bind)} for side, group in arms.items()}
    upper_faces = {side: support_faces(faces, indices) for side, indices in upper_arms.items()}
    grip = {side: grip_surface(vertices[group[2]], vertices[group[3]]) for side, group in arms.items()}
    grip_faces = {}
    for side, (_, _, palm, _) in arms.items():
        hand = {index for index, bind in enumerate(clip.skin) if any(joint == palm for joint, _, _ in bind)}
        assert any(len(clip.skin[index]) > 1 for index in hand), "The wrist and palm must share weighted geometry"
        hand_faces = [face for face in faces if hand.intersection(face)]
        grip_faces[side] = hand_faces, {index for face in hand_faces for index in face}

    stationary = set(clip.joints) - {joint for group in arms.values() for joint in group}
    fixed_points = {index: skin_point(bind, start) for index, bind in enumerate(clip.skin)
                    if all(joint in stationary for joint, _, _ in bind)}
    resting_support = {}
    for name in ("Toe contact.R", "Toe contact.L", "Pelvis", "Spine", "Head"):
        indices = {index for index in fixed_points
                   if any(joint == ids[name] and weight > .50 for joint, _, weight in clip.skin[index])}
        pieces = [face for face in support_faces(faces, indices) if fixed_points.keys() >= set(face)]
        resting_support[name] = area_near_floor(fixed_points, pieces, contact_region)
    assert min(resting_support[name] for name in ("Toe contact.R", "Toe contact.L")) > .010
    assert min(resting_support[name] for name in ("Pelvis", "Spine", "Head")) > .00003, resting_support

    minimum_floor = min(point[1] for point in fixed_points.values())
    minimum_grip = float("inf")
    maximum_wrist_offset = 0
    upper_arm_contact = {side: [] for side in "RL"}
    upper_arm_area = {side: float("inf") for side in "RL"}
    series = {side: [] for side in "RL"}
    bottom = round(PHASES["bottom"] * 60)
    press = round(PHASES["press"] * 60)
    for frame in range(60 * DURATION + 1):
        pose = asset.sample(clip.tracks, frame / 60)
        assert pose[mat] == start[mat]
        for joint in stationary:
            assert dist(pose[joint][0], start[joint][0]) < .00001
            assert abs(sum(a * b for a, b in zip(pose[joint][1], start[joint][1], strict=True))) > .99999
        points = {index: skin_point(bind, pose) for index, bind in enumerate(clip.skin) if index not in fixed_points}
        minimum_floor = min(minimum_floor, min(point[1] for point in points.values()))
        for side, (upper, lower, palm, weight) in arms.items():
            shoulder, elbow, wrist = [world(pose, joint) for joint in (upper, lower, palm)]
            center, radius = grip[side]
            handle = world(pose, weight, center)
            assert dist(shoulder, world(start, upper)) < .00001, "Shoulder stays planted"
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .270) < .001
            assert angle_between(elbow, wrist, handle) > 179.85, "Keep a straight wrist"
            assert abs(rotate(pose[weight][1], (1, 0, 0))[1]) < .05, "Keep shaft level"
            quadrant, clearance = grip_clearance(clip, pose, weight, grip_faces[side], center, radius)
            assert quadrant < .002
            minimum_grip = min(minimum_grip, clearance)
            stack = hypot(elbow[0] - wrist[0], elbow[2] - wrist[2])
            maximum_wrist_offset = max(maximum_wrist_offset, stack)
            arm_floor = min(points[index][1] for index in upper_arms[side])
            upper_arm_contact[side].append(arm_floor)
            if bottom <= frame <= press:
                assert stack < .0001, "Bottom forearms must be vertical"
                flare = degrees(atan2(abs(elbow[0] - shoulder[0]), elbow[2] - shoulder[2]))
                assert 40 < flare < 48, "Bottom elbows should angle diagonally out from the ribs"
                area = area_near_floor(fixed_points | points, upper_faces[side], contact_region)
                upper_arm_area[side] = min(upper_arm_area[side], area)
            series[side].append((handle, angle_between(shoulder, elbow, wrist)))
        right, left = (series[side][-1][0] for side in "RL")
        assert abs(right[0] + left[0]) < .001 and dist(right[1:], left[1:]) < .001
        assert min(world(pose, arms["R"][3], point)[0] for point in vertices[arms["R"][3]]) - max(
            world(pose, arms["L"][3], point)[0] for point in vertices[arms["L"][3]]) > .125
    assert minimum_floor > -.00001, f"The skinned surface penetrates the floor: {minimum_floor * 1000:.3f} mm"
    assert 0 < minimum_grip < .001, "Closed hands must stay clear of both shafts"
    assert maximum_wrist_offset < .011
    assert min(upper_arm_area.values()) > .00006, upper_arm_area

    move, finish = (round(60 * PHASES[name]) for name in ("lower", "reset"))
    travel, elbow_angles = {}, {}
    for side, measurements in series.items():
        vertical = [point[1] for point, _ in measurements]
        min_arm = min(upper_arm_contact[side][bottom:press + 1])
        max_arm = max(upper_arm_contact[side][bottom:press + 1])
        assert 0 <= min_arm <= max_arm < .0012, f"Expected light upper-arm contact at bottom, got {max_arm * 1000:.3f} mm"
        assert upper_arm_contact[side][0] - max_arm > .15
        assert .32 < vertical[0] - vertical[bottom] < .43
        assert 163 < measurements[0][1] < 180 and 71 < measurements[bottom][1] < 82
        assert all(b <= a + 1e-5 for a, b in pairwise(vertical[move:bottom + 1]))
        assert all(b >= a - 1e-5 for a, b in pairwise(vertical[press:finish + 1]))
        assert max(vertical[bottom:press + 1]) - min(vertical[bottom:press + 1]) < 1e-5
        assert dist(measurements[0][0], measurements[-1][0]) < 1e-5
        travel[side] = round(1000 * (vertical[0] - vertical[bottom]), 3)
        elbow_angles[side] = [round(measurements[index][1], 2) for index in (0, bottom)]

    top, side = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert top[1] < -.999 and side[0] < -.96
    bounds = camera_bounds(asset, clip.tracks, clip.vertices + [(mat, point) for point in mat_points],
                           ids, CAMERAS, duration=DURATION, weighted=blended)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": asset.bytes,
        "sha256": asset.digest,
        "contactSamples": len(series["R"]),
        "cameraBounds": bounds,
        "handleTravelMm": travel,
        "topAndBottomElbowDegrees": elbow_angles,
        "wholeAvatarFloorClearanceMm": round(1000 * minimum_floor, 4),
        "minimumHandShaftClearanceMm": round(1000 * minimum_grip, 4),
        "bottomUpperArmClearanceMm": {side: round(1000 * max(values[bottom:press + 1]), 4)
                                     for side, values in upper_arm_contact.items()},
        "bottomUpperArmPatchAreasMm2": {side: round(1e6 * area, 1) for side, area in upper_arm_area.items()},
        "restingSupportAreasMm2": {name: round(1e6 * area, 1) for name, area in resting_support.items()},
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
