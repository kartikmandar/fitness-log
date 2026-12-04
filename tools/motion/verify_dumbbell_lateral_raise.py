#!/usr/bin/env python3
"""Verify the exported lateral raise path, wrapped grips, and floor contact."""

import argparse
from itertools import pairwise
import json
from math import asin, atan2, degrees, dist, hypot, isfinite
from pathlib import Path

from verify_bodyweight_squat import sole_patch_areas
from verify_dumbbell_bench_press import clipped_pad_height, grip_clearance, world
from verify_dumbbell_rdl import load_geometry
from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/dumbbell-lateral-raise.glb"
MOTION_ID = "oedb-348"
DURATION = 4.4
FPS = 60
SAMPLE_RATE = 2 * FPS
PHASES = {"setup": 0.0, "raise": .35, "top": 1.8, "lower": 2.25, "reset": 4.0}
CAMERAS = {"front": "Front · standing", "side": "Side · true right", "extra": "Three-quarter · right"}
SIDES = {"R": 1, "L": -1}


def body_surface(clip, faces, start, fixed):
    vertices = {index: skin_point(bind, start) for index, bind in enumerate(clip.skin)
                if all(joint in fixed for joint, _, _ in bind)}
    triangles = [[vertices[index] for index in face] for face in faces if vertices.keys() >= set(face)]
    assert len(triangles) > 400, "Check against real torso and trouser surfaces"
    expanded = {}
    for side, sign in SIDES.items():
        expanded[side] = []
        for triangle in triangles:
            lateral, height, depth = zip(*triangle)
            # Place signed lateral distance on the clipping function's height axis.
            projected = tuple((z, -sign * x, y) for x, y, z in triangle)
            expanded[side].append((projected, min(depth), max(depth), min(height), max(height),
                                   max(sign * x for x in lateral)))
    return expanded


def body_clearance(triangles, components, sign):
    nearest = float("inf")
    for component in components:
        lateral, height, depth = zip(*component)
        inside = min(sign * x for x in lateral)
        rear, front = min(depth), max(depth)
        low, high = min(height), max(height)
        edges = ((0, rear, 1), (0, front, -1), (2, low, 1), (2, high, -1))
        for triangle, min_depth, max_depth, min_height, max_height, outer in triangles:
            if max_depth < rear or min_depth > front or max_height < low or min_height > high:
                continue
            if inside - outer < nearest:
                nearest = min(nearest, inside + clipped_pad_height(triangle, edges))
    return nearest


def verify_stroke(handles, elevations, elbow_bends):
    lift, top, lower, reset = (round(PHASES[name] * SAMPLE_RATE) for name in ("raise", "top", "lower", "reset"))
    heights = [position[1] for position in handles]
    travel = heights[top] - heights[0]
    assert .53 < travel < .70, "Each load rises from the thigh to shoulder level"
    assert 5 < elevations[0] < 14 and 84 < elevations[top] < 90
    assert all(a <= b + .00002 for a, b in pairwise(heights[lift:top + 1]))
    assert all(a >= b - .00002 for a, b in pairwise(heights[lower:reset + 1]))
    assert max(dist(handles[top], point) for point in handles[top:lower + 1]) < .0002
    assert max(dist(handles[0], point) for point in (*handles[:lift + 1], *handles[reset:])) < .0002
    assert max(dist(a, b) for a, b in pairwise(handles)) < .012, "Avoid a jump between samples"
    assert max(elbow_bends) - min(elbow_bends) < .6, "Keep the elbow softly bent without curling the load"
    return {
        "handleRiseMm": round(1000 * travel, 3),
        "upperArmElevationDegrees": [round(elevations[index], 3) for index in (0, top)],
        "elbowFlexionDegrees": [round(fn(elbow_bends), 3) for fn in (min, max)],
    }


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=20, smooth_skin=True, frame_rate=FPS)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    metadata = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())

    vertices, faces = vertices_by_joint(clip.vertices), mesh_faces(clip)
    arms = {side: tuple(ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm", "Grip weight"))
            for side in SIDES}
    grips = {side: load_geometry(clip, faces, vertices, arm[2], arm[3]) for side, arm in arms.items()}
    fixed = set(clip.joints) - {joint for arm in arms.values() for joint in arm}
    body = body_surface(clip, faces, start, fixed)
    pelvis, neck, head = (world(start, ids[name]) for name in ("Pelvis", "Neck", "Head"))
    rise = neck[1] - pelvis[1]
    torso_pitch = degrees(atan2(hypot(neck[0] - pelvis[0], neck[2] - pelvis[2]), rise))
    assert 0 < torso_pitch < 8 and angle_between(pelvis, neck, head) > 176, "Stand tall with the head in line"
    toe_ids = {side: ids[f"Toe contact.{side}"] for side in SIDES}
    soles = {joint: [point for point in vertices[joint] if abs(world(start, joint, point)[1]) < 1e-5]
             for joint in toe_ids.values()}
    sole_area = {side: sole_patch_areas(clip, start, joint) for side, joint in toe_ids.items()}
    assert all(soles.values())
    assert .17 < world(start, toe_ids["R"])[0] - world(start, toe_ids["L"])[0] < .35
    knee_bends = {}
    for side in SIDES:
        hip, knee, ankle = (world(start, ids[f"{name}.{side}"]) for name in ("Thigh", "Shin", "Shoe"))
        knee_bends[side] = 180 - angle_between(hip, knee, ankle)
        assert 6 < knee_bends[side] < 20 and abs(knee[0] - ankle[0]) < .02, "Start with a soft knee over each foot"

    handles, elevations, bends, directions, top_tips = ({side: [] for side in SIDES} for _ in range(5))
    min_grip_gap = min_load_spacing = min_body_gap = float("inf")
    body_drift = foot_drift = shoulder_drift = symmetry_error = 0.0
    frame_count = round(DURATION * SAMPLE_RATE) + 1
    for frame in range(frame_count):
        time = frame / SAMPLE_RATE
        pose = asset.sample(clip.tracks, time)
        for joint in fixed:
            body_drift = max(body_drift, dist(start[joint][0], pose[joint][0]))
            assert abs(sum(a * b for a, b in zip(start[joint][1], pose[joint][1]))) > .99999, "Trunk and stance stay still"
        for joint, points in soles.items():
            foot_drift = max(foot_drift, *(dist(world(start, joint, p), world(pose, joint, p)) for p in points))

        inside_edges = {}
        for side, (upper, forearm, palm, weight) in arms.items():
            sign = SIDES[side]
            shoulder, elbow, wrist = (world(pose, joint) for joint in (upper, forearm, palm))
            hand, center, radius, components = grips[side]
            handle = world(pose, weight, center)
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .270) < .001
            bend = 180 - angle_between(shoulder, elbow, wrist)
            assert 8 < bend < 18 and angle_between(elbow, wrist, handle) > 176, "Soft elbow and neutral wrist"
            shoulder_drift = max(shoulder_drift, dist(world(start, upper), shoulder))
            dx, dy, dz = (end - base for base, end in zip(shoulder, elbow))
            elevation = degrees(atan2(hypot(dx, dz), -dy))
            direction = degrees(atan2(-dz, sign * dx))
            assert 8 < direction < 22, "Raise slightly forward of the frontal plane"
            assert 4 < elevation < 90 and handle[1] <= elbow[1] + .003
            if PHASES["top"] <= time <= PHASES["lower"]:
                assert 0 < shoulder[1] - handle[1] < .060, "Weights pause just below shoulder level"

            shaft = rotate(pose[weight][1], (1, 0, 0))
            assert abs(shaft[2]) > .80 and abs(shaft[1]) < .32, "Both dumbbell handles point mostly front to back"
            if PHASES["top"] <= time <= PHASES["lower"]:
                tip = shaft[1] if shaft[2] < 0 else -shaft[1]
                assert .01 < tip < .27, "Front end tips slightly upward at the top"
                top_tips[side].append(degrees(asin(tip)))
            gap, clearance = grip_clearance(clip, pose, weight, hand, center, radius)
            assert gap < .002 and 0 < clearance < .002, "Closed hand wraps around the shaft without intersection"
            min_grip_gap = min(min_grip_gap, clearance)
            meshes = [[world(pose, weight, point) for point in component] for component in components]
            clearance = body_clearance(body[side], meshes, sign)
            assert clearance > .001, f"{side} dumbbell crossed the torso or trouser surface at {time:.3f}s"
            min_body_gap = min(min_body_gap, clearance)
            inside_edges[side] = min(sign * x for mesh in meshes for x, _, _ in mesh)
            handles[side].append(handle)
            elevations[side].append(elevation)
            directions[side].append(direction)
            bends[side].append(bend)

        min_load_spacing = min(min_load_spacing, sum(inside_edges.values()))
        x, y, z = handles["L"][-1]
        symmetry_error = max(symmetry_error, dist(handles["R"][-1], (-x, y, z)))

    assert body_drift < .0001 and foot_drift < .0001, "Trunk, hips, and floor contact stay fixed"
    assert shoulder_drift < .012 and symmetry_error < .002
    assert isfinite(min_body_gap) and min_load_spacing > .30
    stroke = {side: verify_stroke(handles[side], elevations[side], bends[side]) for side in SIDES}
    front, side, extra = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert abs(front[0]) < .08 and front[2] > .95
    assert side[0] < -.95 and abs(side[2]) < .25
    assert extra[0] < -.50 and extra[2] > .50

    bounds = camera_bounds(asset, clip.tracks, clip.vertices, ids, CAMERAS, duration=DURATION, weighted=blended)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": asset.bytes,
        "sha256": asset.digest,
        "cameraBounds": bounds,
        "animationSamples": len(clip.poses),
        "contactSamples": frame_count,
        "solePatchAreasMm2": {side: [round(1e6 * area, 1) for area in areas] for side, areas in sole_area.items()},
        "maximumBodyDriftMm": round(1000 * body_drift, 4),
        "maximumFootDriftMm": round(1000 * foot_drift, 4),
        "maximumShoulderDriftMm": round(1000 * shoulder_drift, 4),
        "maximumLoadSymmetryErrorMm": round(1000 * symmetry_error, 4),
        "minimumHandShaftClearanceMm": round(1000 * min_grip_gap, 4),
        "minimumLoadToBodyClearanceMm": round(1000 * min_body_gap, 3),
        "minimumLoadSpacingMm": round(1000 * min_load_spacing, 3),
        "forwardPathDegrees": {side: [round(fn(values), 3) for fn in (min, max)] for side, values in directions.items()},
        "topForwardTipDegrees": {side: [round(fn(values), 3) for fn in (min, max)] for side, values in top_tips.items()},
        "torsoPitchDegrees": round(torso_pitch, 3),
        "stanceKneeFlexionDegrees": {side: round(bend, 3) for side, bend in knee_bends.items()},
        "stroke": stroke,
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
