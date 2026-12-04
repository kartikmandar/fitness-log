#!/usr/bin/env python3
"""Verify dumbbell bench press geometry by sampling the released GLB."""

import argparse
from itertools import pairwise
import json
from math import atan2, dist, hypot, pi
from pathlib import Path

from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces, triangle_axis_distance
from verify_pushup import (
    angle_between, camera_bounds, combine, contact_clearance, load_repetition, rotate, skin_point, vertices_by_joint,
)
from verify_side_plank import projected_contact_area


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/dumbbell-bench-press.glb"
MOTION_ID = "oedb-75"
DURATION = 5
CAMERAS = {"front": "Overhead · chest press", "side": "Side · right"}
SHOES = ("Toe contact.R", "Toe contact.L")
SOLE_POINTS = ((0, -.097, -.026), (0, .103, -.026))
PHASES = {"setup": 0.0, "lower": .4, "bottom": 2.2, "press": 2.6, "reset": 4.4}


def world(pose, joint, point=(0, 0, 0)):
    origin, rotation = pose[joint]
    return combine(origin, rotate(rotation, point))


def grip_surface(points, grip_points):
    rings = {tuple(round(value, 6) for value in point) for point in grip_points if abs(abs(point[0]) - .049) < 1e-5}
    assert len(rings) == 24, "The exported handle needs a complete ring on each side of the hand"
    center = tuple(sum(axis) / len(rings) for axis in zip(*rings))
    radius = sum(hypot(y - center[1], z - center[2]) for _, y, z in rings) / len(rings)
    assert .0138 < radius < .0142
    assert all(abs(hypot(y - center[1], z - center[2]) - radius) < 1e-5 for _, y, z in rings)
    assert all(abs(point[0]) < .045 for point in points), "Finger mesh must stay between the weight plates"
    assert max(hypot(y, z) for _, y, z in grip_points) > .075, "The skin must include two actual weight plates"
    return center, radius


def grip_clearance(clip, pose, weight, hand, center, radius):
    origin, (a, b, c, d) = pose[weight]
    inverse = (-a, -b, -c, d)
    quadrants = [float("inf")] * 4
    faces, indices = hand
    relative = {
        index: tuple(a - b for a, b in zip(
            rotate(inverse, tuple(a - b for a, b in zip(skin_point(clip.skin[index], pose), origin, strict=True))),
            center, strict=True))
        for index in indices
    }
    for x, y, z in relative.values():
        assert abs(x) < .049, "The hand surface must stay between the two inner plates"
        if abs(x) < .046:
            where = int((atan2(z, y) + pi) * 2 / pi) % 4
            quadrants[where] = min(quadrants[where], abs(hypot(y, z) - radius))
    clearance = min(triangle_axis_distance(tuple(relative[index][1:] for index in face)) for face in faces) - radius
    return max(quadrants), clearance


def clipped_pad_height(triangle, edges):
    # Keep the portion of a triangle that is above the pad's footprint.
    # A leg can cross the pad with every mesh vertex outside its rectangle.
    polygon = list(triangle)
    for axis, border, sign in edges:
        inside = []
        for first, last in pairwise([*polygon, polygon[0]]):
            a, b = sign * (first[axis] - border), sign * (last[axis] - border)
            if a >= 0:
                inside.append(first)
            if (a >= 0) != (b >= 0):
                inside.append(tuple(x + (y - x) * a / (a - b) for x, y in zip(first, last, strict=True)))
        if not inside:
            return float("inf")
        polygon = inside
    return min(point[1] for point in polygon)


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=20, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    faces = mesh_faces(clip)
    asset, ids = clip.asset, clip.indexes
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())

    vertices = vertices_by_joint(clip.vertices)
    bench = ids["Flat bench"]
    bench_mesh = asset.model["meshes"][asset.model["nodes"][bench]["mesh"]]["primitives"][0]
    bench_vertices = asset.accessor(bench_mesh["attributes"]["POSITION"])
    start = clip.poses[0]
    pad_height = max(world(start, bench, point)[1] for point in bench_vertices)
    pad = [world(start, bench, point) for point in bench_vertices if abs(world(start, bench, point)[1] - pad_height) < .001]
    assert abs(pad_height - .470) < 1e-5
    width = max(abs(x) for x, _, _ in pad)
    head_end, foot_end = min(z for _, _, z in pad), max(z for _, _, z in pad)
    assert width > .150 and foot_end - head_end > 1

    body = {name: ids[name] for name in ("Pelvis", "Spine", "Head")}
    support = {
        name: [point for point in vertices[joint] if abs(world(start, joint, point)[1] - pad_height) < .002]
        for name, joint in body.items()
    }
    assert all(points for points in support.values()), "Actual mesh must contact the bench at upper back, hips and head"
    assert min(point[1] for point in support["Spine"]) > .36, "Back contact should occur above the lower torso"
    soles = {ids[name]: [min(vertices[ids[name]], key=lambda p: dist(p, point)) for point in SOLE_POINTS]
             for name in SHOES}
    for foot in soles.values():
        assert all(dist(mesh, expected) < 1e-5 for mesh, expected in zip(foot, SOLE_POINTS))

    sole_patches = {name: projected_contact_area(
        clip, ids[name],
        {point: world(start, ids[name], point) for point in vertices[ids[name]]
         if abs(world(start, ids[name], point)[1]) < .001}) for name in SHOES}
    assert min(sole_patches.values()) > .010, "Both shoes need broad floor support"

    arms = {side: [ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm", "Grip weight")] for side in "RL"}
    grip = {side: grip_surface(vertices[group[2]], vertices[group[3]]) for side, group in arms.items()}
    hand_geometry = {}
    for side, (_, _, palm, _) in arms.items():
        palms = {index for index, bind in enumerate(clip.skin) if any(joint == palm for joint, _, _ in bind)}
        hand_faces = [face for face in faces if palms.intersection(face)]
        hand_geometry[side] = hand_faces, {index for face in hand_faces for index in face}
        assert any(len(clip.skin[index]) > 1 for index in palms), "Wrist and hands must share weighted geometry"
    shoulder_stationary = set(clip.joints) - {joint for group in arms.values() for joint in group[1:]}
    fixed_joints = shoulder_stationary - {group[0] for group in arms.values()}
    fixed_points = {
        index: skin_point(bind, start) for index, bind in enumerate(clip.skin)
        if all(joint in fixed_joints for joint, _, _ in bind)
    }
    pad_edges = ((0, -width, 1), (0, width, -1), (2, head_end, 1), (2, foot_end, -1))
    minimum_fixed_pad_gap = min(
        clipped_pad_height(tuple(fixed_points[index] for index in face), pad_edges) - pad_height
        for face in faces if fixed_points.keys() >= set(face)
    )
    assert minimum_fixed_pad_gap >= 0, "The supported mesh enters the bench pad"
    series = {side: [] for side in "RL"}
    shoulder_drift, foot_drift, foot_floor_gap, body_pad_gap, fist_gap, handle_grade, stack_error = (0,) * 7
    minimum_shaft_gap = float("inf")

    for frame in range(60 * DURATION + 1):
        sample = asset.sample(clip.tracks, frame / 60)
        assert sample[bench] == start[bench], "Bench station moves unexpectedly"
        for joint in shoulder_stationary:
            assert dist(sample[joint][0], start[joint][0]) < .001, "Body and shoulders remain steady"
        for joint in fixed_joints:
            assert abs(sum(a * b for a, b in zip(sample[joint][1], start[joint][1]))) > .99999
        for joint, points in soles.items():
            for point in points:
                contact = world(sample, joint, point)
                foot_floor_gap = max(foot_floor_gap, abs(contact[1]))
                foot_drift = max(foot_drift, dist(contact, world(start, joint, point)))
        for name, joint in body.items():
            for point in support[name]:
                x, y, z = world(sample, joint, point)
                assert abs(x) <= width and head_end < z < foot_end
                body_pad_gap = max(body_pad_gap, abs(y - pad_height))

        for side, (upper, lower, palm, weight) in arms.items():
            shoulder, elbow, wrist = [world(sample, joint) for joint in (upper, lower, palm)]
            center, radius = grip[side]
            weight_center = world(sample, weight, center)
            shoulder_drift = max(shoulder_drift, dist(shoulder, world(start, upper)))
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .270) < .001
            assert angle_between(elbow, wrist, weight_center) > 179.85, "Wrist should follow the forearm"
            quadrant_gap, shaft_gap = grip_clearance(clip, sample, weight, hand_geometry[side], center, radius)
            fist_gap = max(fist_gap, quadrant_gap)
            minimum_shaft_gap = min(minimum_shaft_gap, shaft_gap)
            handle_grade = max(handle_grade, abs(rotate(sample[weight][1], (1, 0, 0))[1]))
            stack_error = max(stack_error, hypot(elbow[0] - wrist[0], elbow[2] - wrist[2]))
            for joint in (upper, lower, palm, weight):
                assert min(world(sample, joint, point)[1] for point in vertices[joint]) > pad_height + .01, (
                    "The arm or dumbbell mesh enters the bench height"
                )
            series[side].append((weight_center, angle_between(shoulder, elbow, wrist)))
        right, left = (series[side][-1][0] for side in "RL")
        assert abs(right[0] + left[0]) < .001 and dist(right[1:], left[1:]) < .001, "The press is bilateral"
        right_inner = min(world(sample, arms["R"][3], point)[0] for point in vertices[arms["R"][3]])
        left_inner = max(world(sample, arms["L"][3], point)[0] for point in vertices[arms["L"][3]])
        assert right_inner - left_inner > .14, "The dumbbells stay separate at top and bottom"

    assert max(shoulder_drift, foot_drift, foot_floor_gap, body_pad_gap, fist_gap) < .002
    assert 0 < minimum_shaft_gap < .001, "Hands must enclose the shaft without passing through it"
    assert handle_grade < .07 and stack_error < .023, "The handles stay level and wrists stay above elbows"
    move, bottom, press, finish = (round(60 * PHASES[name]) for name in ("lower", "bottom", "press", "reset"))
    heights = {}
    for side, measurements in series.items():
        center = [point for point, _ in measurements]
        vertical = [point[1] for point in center]
        excursion = vertical[0] - vertical[bottom]
        lateral = abs(center[bottom][0]) - abs(center[0][0])
        assert .33 < excursion < .38 and .20 < lateral < .26, "Expected controlled descent and slight inward press path"
        assert 163 < measurements[0][1] < 173 and 78 < measurements[bottom][1] < 87
        assert all(b <= a + 1e-5 for a, b in pairwise(vertical[move:bottom + 1]))
        assert all(b >= a - 1e-5 for a, b in pairwise(vertical[press:finish + 1]))
        assert max(vertical[bottom:press + 1]) - min(vertical[bottom:press + 1]) < 1e-5
        assert max(dist(a, b) for a, b in pairwise(center)) < .010
        heights[side] = round(1000 * excursion, 3)

    front, side = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[1] < -.999 and side[0] < -.999, "Use literal overhead and right profile views"
    contact_clearance(clip, SHOES)

    if bounds_output:
        framed = clip.vertices + [(bench, point) for point in bench_vertices]
        bounds = camera_bounds(asset, clip.tracks, framed, ids, CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": asset.bytes,
        "sha256": asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": len(series["R"]),
        "handleTravelMm": heights,
        "heelAndForefootClearanceMm": round(1000 * foot_floor_gap, 3),
        "heelAndForefootDriftMm": round(1000 * foot_drift, 3),
        "shoulderDriftMm": round(1000 * shoulder_drift, 3),
        "greatestBodyPadContactGapMm": round(1000 * body_pad_gap, 3),
        "lowestPadSurfaceClearanceMm": round(1000 * minimum_fixed_pad_gap, 3),
        "minimumHandShaftClearanceMm": round(1000 * minimum_shaft_gap, 3),
        "solePatchAreasMm2": {side: round(1e6 * sole_patches[f"Toe contact.{side}"], 1) for side in "RL"},
        "largestFourQuadrantGripClearanceMm": round(1000 * fist_gap, 3),
        "largestWristStackOffsetMm": round(1000 * stack_error, 3),
        "topAndBottomElbowDegrees": {side: [round(series[side][index][1], 2) for index in (0, bottom)] for side in "RL"},
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
