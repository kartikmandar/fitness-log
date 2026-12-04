#!/usr/bin/env python3
"""Verify exported bench press contacts, shaft travel and camera framing."""

import argparse
import gzip
from itertools import pairwise
import json
from math import dist, hypot, isfinite
from pathlib import Path

from verify_dumbbell_bench_press import clipped_pad_height, world
from verify_hinge import verify_hinge_skin
from verify_pull_up import grip_faces, mesh_faces, shaft_clearance, triangle_axis_distance
from verify_pushup import (
    angle_between, camera_bounds, contact_clearance, load_repetition, rotate, skin_point, vertices_by_joint,
)


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/flat-barbell-bench-press.glb"
MOTION_ID = "oedb-73"
DURATION = 5
FPS = 60
SAMPLE_RATE = 2 * FPS
BENCH = "Flat bench"
RACK = "Fixed bench rack and safeties"
BAR = "Barbell"
TORSO = ("Pelvis", "Spine", "Neck", "Head")
SHOES = ("Toe contact.R", "Toe contact.L")
CAMERAS = {
    "front": "Overhead · bench press",
    "side": "Side · right",
    "extra": "Three-quarter · right foot end",
}
PHASES = {"setup": 0.0, "lower": .4, "bottom": 2.2, "press": 2.6, "reset": 4.4}


def prop_geometry(clip, name):
    node = clip.asset.model["nodes"][clip.indexes[name]]
    mesh = clip.asset.model["meshes"][node["mesh"]]
    points, faces = [], []
    for primitive in mesh["primitives"]:
        indices = [index for index, in clip.asset.accessor(primitive["indices"])]
        faces.extend(tuple(len(points) + index for index in indices[start:start + 3])
                     for start in range(0, len(indices), 3))
        points.extend(clip.asset.accessor(primitive["attributes"]["POSITION"]))
    return points, faces


def shaft_gap_on_faces(points, faces, center, radius, *, limit=.1):
    # All selected surfaces lie inside the full-width shaft's axial extent.
    # The radial projection catches a crossing between two clear vertices.
    projected = {key: (point[1] - center[1], point[2] - center[2]) for key, point in points.items()}
    clearance = limit
    for face in faces:
        triangle = tuple(projected[index] for index in face)
        if any(all(sign * point[axis] > radius + clearance for point in triangle)
               for axis in (0, 1) for sign in (-1, 1)):
            continue
        clearance = min(clearance, triangle_axis_distance(triangle) - radius)
    return clearance


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=19, smooth_skin=True, frame_rate=FPS)
    asset, ids = clip.asset, clip.indexes
    start = clip.poses[0]
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())

    vertices = vertices_by_joint(clip.vertices)
    all_faces = mesh_faces(clip)
    body = {ids[name] for name in TORSO}
    fixed_anchors = body | {ids[name] for name in SHOES + (BENCH, RACK)}
    for side in "RL":
        fixed_anchors.update(ids[f"{name}.{side}"] for name in ("Thigh", "Shin", "Shoe"))
    torso = {i: skin_point(bind, start) for i, bind in enumerate(clip.skin)
             if all(joint in body for joint, _, _ in bind)}
    torso_faces = [face for face in all_faces if all(i in torso for i in face)]
    bench, _ = prop_geometry(clip, BENCH)
    bench_points = [world(start, ids[BENCH], point) for point in bench]
    bench_height = max(point[1] for point in bench_points)
    pad = [point for point in bench_points if abs(point[1] - bench_height) < .001]
    left, rear = min(point[0] for point in pad), min(point[2] for point in pad)
    right, front = max(point[0] for point in pad), max(point[2] for point in pad)
    stay_on_pad = ((0, left, 1), (0, right, -1), (2, rear, 1), (2, front, -1))
    for name in ("Head", "Spine", "Pelvis"):
        assert any(abs(y - bench_height) < .001 and left < x < right and rear < z < front
                   for x, y, z in (world(start, ids[name], point) for point in vertices[ids[name]]))
    pad_gap = min(clipped_pad_height([torso[index] for index in face], stay_on_pad) - bench_height
                  for face in torso_faces)
    assert 0 < pad_gap < .001, "Head, upper back and hips must remain supported without mesh crossing"

    rack_points, rack_faces = prop_geometry(clip, RACK)
    rack = {i: world(start, ids[RACK], point) for i, point in enumerate(rack_points)}
    shaft = ids[BAR]
    radius = max(hypot(y, z) for x, y, z in vertices[shaft] if abs(abs(x) - .915) < .001)
    assert .0138 < radius < .0142
    assert max(hypot(y, z) for x, y, z in vertices[shaft] if abs(x) > .71) > .18
    grips = {side: grip_faces(clip, all_faces, ids[f"Palm.{side}"]) for side in "RL"}
    forefeet, soles = contact_clearance(clip, SHOES)

    bar_path, elbow_angles = [], []
    hand_gap = torso_gap = rack_gap = float("inf")
    grip_drift = 0
    for frame in range(SAMPLE_RATE * DURATION + 1):
        pose = asset.sample(clip.tracks, frame / SAMPLE_RATE)
        assert all(dist(pose[joint][0], start[joint][0]) < .001
                   and abs(sum(a * b for a, b in zip(pose[joint][1], start[joint][1]))) > .99999
                   for joint in fixed_anchors), "The bench, rack, head, upper back, hips and feet stay fixed"
        center = pose[shaft][0]
        assert abs(center[0]) < .0003 and dist(rotate(pose[shaft][1], (1, 0, 0)), (1, 0, 0)) < .0003
        bar_path.append(center)
        torso_gap = min(torso_gap, shaft_gap_on_faces(torso, torso_faces, center, radius))
        rack_gap = min(rack_gap, shaft_gap_on_faces(rack, rack_faces, center, radius))
        angles = []
        for side, sign in (("R", 1), ("L", -1)):
            upper, lower, palm = (ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm"))
            shoulder, elbow, wrist = (pose[joint][0] for joint in (upper, lower, palm))
            assert dist(shoulder, start[upper][0]) < .001
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .260) < .001
            grip = world(pose, palm, (0, .063, 0))
            displacement = dist(grip, (sign * .320, center[1], center[2]))
            grip_drift = max(grip_drift, displacement)
            gap, near = shaft_clearance(grips[side], pose, center, grip, radius)
            assert near < .0015
            hand_gap = min(hand_gap, gap)
            angles.append(angle_between(shoulder, elbow, wrist))
            if frame == round(SAMPLE_RATE * PHASES["bottom"]):
                assert hypot(elbow[0] - wrist[0], elbow[2] - wrist[2]) < .065, "Wrists stack above elbows at the pause"
        assert abs(angles[0] - angles[1]) < .01
        elbow_angles.append(angles)

    assert grip_drift < .001 and 0 < hand_gap < .0015
    assert .004 < torso_gap < .055, "The shaft approaches the chest at controlled depth without touching it"
    assert .015 < rack_gap < .070, "Safety rails are clear of the moving shaft"
    assert all(isfinite(gap) for gap in (torso_gap, rack_gap, hand_gap))
    move, bottom, press, finish = (round(SAMPLE_RATE * PHASES[name]) for name in ("lower", "bottom", "press", "reset"))
    travel = bar_path[0][1] - bar_path[bottom][1]
    assert .40 < travel < .50 and .17 < bar_path[bottom][2] - bar_path[0][2] < .20
    assert all(b[1] <= a[1] + 1e-5 for a, b in pairwise(bar_path[move:bottom + 1]))
    assert all(b[1] >= a[1] - 1e-5 for a, b in pairwise(bar_path[press:finish + 1]))
    assert max(dist(center, bar_path[bottom]) for center in bar_path[bottom:press + 1]) < .0001
    assert 155 < elbow_angles[0][0] < 172 and 45 < elbow_angles[bottom][0] < 75
    assert max(dist(a, b) for a, b in pairwise(bar_path)) < .008

    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    overhead, side, diagonal = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert overhead[1] < -.999 and side[0] < -.999 and abs(diagonal[0]) > .3 and abs(diagonal[1]) > .25
    if bounds_output:
        framed = clip.vertices + [(ids[BENCH], point) for point in bench] + [(ids[RACK], point) for point in rack_points]
        bounds = camera_bounds(asset, clip.tracks, framed, ids, CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": asset.bytes,
        "sha256": asset.digest,
        "gzipBytes": len(gzip.compress(path.read_bytes(), compresslevel=9, mtime=0)),
        "triangles": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": len(bar_path),
        "shaftTravelMm": round(1000 * travel, 2),
        "minimumHandShaftClearanceMm": round(1000 * hand_gap, 3),
        "greatestGripDriftMm": round(1000 * grip_drift, 3),
        "minimumChestShaftClearanceMm": round(1000 * torso_gap, 3),
        "minimumRackShaftClearanceMm": round(1000 * rack_gap, 3),
        "minimumTorsoPadClearanceMm": round(1000 * pad_gap, 3),
        "soleFloorClearanceMm": round(1000 * soles, 3),
        "soleDriftMm": round(1000 * forefeet, 3),
        "topAndBottomElbowDegrees": [round(elbow_angles[index][0], 2) for index in (0, bottom)],
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
