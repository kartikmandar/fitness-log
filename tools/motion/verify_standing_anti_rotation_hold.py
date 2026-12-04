#!/usr/bin/env python3
"""Check the released anti-rotation hold from its exported meshes at 60 Hz."""

import argparse
from itertools import pairwise
import json
from math import dist, hypot
from pathlib import Path

from verify_band_row import segment_hits
from verify_bodyweight_squat import sole_patch_areas
from verify_dumbbell_bench_press import world
from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces, triangle_axis_distance
from verify_pushup import angle_between, camera_bounds, combine, load_repetition, rotate, skin_point, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/standing-anti-rotation-hold.glb"
MOTION_ID = "workoutdb-resistance-band-standing-an-fe6fc7dc0d"
DURATION = 6.5
CAMERAS = {"front": "Front · centered", "side": "Side · right and angled"}
PHASES = {"setup": 0.0, "reach": .6, "hold": 2.0, "return": 4.7, "reset": 6.0}


def center(points):
    return tuple(sum(axis) / len(points) for axis in zip(*points, strict=True))


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=21, smooth_skin=True)
    weighted, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    asset, ids, setup = clip.asset, clip.indexes, clip.poses[0]
    vertices = vertices_by_joint(clip.vertices)
    faces = mesh_faces(clip)
    metadata = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())

    anchor, anchor_tie, handle, grip_tie = (ids[name] for name in ("Lateral band anchor", "Anchor tie", "Band handle", "Grip tie"))
    primitive, = asset.model["meshes"][asset.model["nodes"][anchor]["mesh"]]["primitives"]
    anchor_points = asset.accessor(primitive["attributes"]["POSITION"])
    bracket = [world(setup, anchor, point) for point in anchor_points if 1.26 < point[1] < 1.31]
    assert min(point[1] for point in anchor_points) == 0
    assert len(set(vertices[anchor_tie])) == len(set(vertices[grip_tie])) == 4
    ring_centers = {joint: center(tuple(set(vertices[joint]))) for joint in (anchor_tie, grip_tie)}
    mount = world(setup, anchor_tie, ring_centers[anchor_tie])
    assert abs(max(point[0] for point in bracket) - mount[0]) < .00002
    assert all(min(point[axis] for point in bracket) < mount[axis] < max(point[axis] for point in bracket) for axis in (1, 2))

    # The moving strap cap is centered on actual metal. Find the eyelet cross-section
    # and verify that opaque metal extends on both sides of the endpoint.
    metal = [point for point in vertices[handle] if abs(point[1]) < .005 and point[0] < -.04]
    assert len(metal) >= 4
    assert min(point[0] for point in metal) < -.044 and max(point[0] for point in metal) > -.0435
    shaft_ring = {tuple(round(value, 6) for value in point) for point in vertices[handle]
                  if abs(point[1] - .081) < .00001 and abs(hypot(point[0], point[2]) - .013) < .00001}
    assert len(shaft_ring) == 16, "The shared grip needs an actual complete shaft ring"

    arms = {side: [ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm")] for side in "RL"}
    palm_joints = {group[-1] for group in arms.values()}
    palm_ids = {index for index, bind in enumerate(clip.skin)
                if any(joint in palm_joints for joint, _, _ in bind)}
    palm_faces = [face for face in faces if not palm_ids.isdisjoint(face)]
    palm_mesh = {index for face in palm_faces for index in face}
    stable = set(clip.joints) - {handle, grip_tie, *(joint for group in arms.values() for joint in group)}
    soles = {side: ids[f"Toe contact.{side}"] for side in "RL"}
    foot_areas = {side: sole_patch_areas(clip, setup, joint) for side, joint in soles.items()}
    assert all(min(parts) > .0005 for parts in foot_areas.values())
    sole_points = {joint: [point for point in vertices[joint] if abs(world(setup, joint, point)[1]) < .001]
                   for joint in soles.values()}
    body_joints = set(clip.joints) - {handle, anchor_tie, grip_tie}
    body_indices = {index for index, bind in enumerate(clip.skin) if all(joint in body_joints for joint, _, _ in bind)}
    skin_faces = [face for face in faces if body_indices.issuperset(face)]

    grip_path, band_lengths = [], []
    wrists = {side: [] for side in "RL"}
    elbows = {side: [] for side in "RL"}
    foot_drift = 0
    min_shaft_gap = float("inf")
    check_times = tuple(index / 60 for index in range(round(60 * DURATION) + 1))
    for frame, seconds in enumerate(check_times):
        pose = asset.sample(clip.tracks, seconds)
        assert pose[anchor] == setup[anchor]
        for joint in stable:
            assert dist(pose[joint][0], setup[joint][0]) < .00001
            assert abs(sum(a * b for a, b in zip(pose[joint][1], setup[joint][1], strict=True))) > .99999
        for joint, contacts in sole_points.items():
            for point in contacts:
                foot_drift = max(foot_drift, dist(world(pose, joint, point), world(setup, joint, point)))
        grip = world(pose, handle)
        strap = world(pose, grip_tie, ring_centers[grip_tie])
        assert dist(strap, combine(grip, (-.043, 0, 0))) < .00002
        assert abs(grip[0]) < .00002 and abs(grip[1] - mount[1]) < .00002
        assert rotate(pose[handle][1], (0, 1, 0))[1] > .99999
        for side, (upper, lower, palm) in arms.items():
            shoulder, elbow, wrist = [world(pose, joint) for joint in (upper, lower, palm)]
            assert dist(shoulder, world(setup, upper)) < .00002
            assert abs(dist(shoulder, elbow) - .309) < .0001 and abs(dist(elbow, wrist) - .270) < .0001
            palms_forward = world(pose, palm, (0, .1, 0))
            wrists[side].append(angle_between(elbow, wrist, palms_forward))
            elbows[side].append(angle_between(shoulder, elbow, wrist))
        grip_path.append(grip[2])
        band_lengths.append(dist(mount, strap))

        # All palm triangles are outside a conservatively circular shaft.
        points = {index: skin_point(clip.skin[index], pose) for index in palm_mesh}
        local = {index: (point[0] - grip[0], point[2] - grip[2]) for index, point in points.items()}
        min_shaft_gap = min(min_shaft_gap, min(triangle_axis_distance(tuple(local[index] for index in face))
                                              for face in palm_faces) - .013)
        if frame % 12 == 0:
            # Skip surfaces outside the thin strap's neighborhood before testing the line of pull.
            points.update({index: skin_point(clip.skin[index], pose) for index in body_indices - points.keys()})
            possible = [tuple(points[index] for index in face) for face in skin_faces
                        if any(abs(points[index][1] - strap[1]) < .07 and points[index][0] <= .003 for index in face)]
            assert not segment_hits(mount, strap, possible), "The band crosses the body or palm"

    reach, hold, back, reset = (round(60 * PHASES[name]) for name in ("reach", "hold", "return", "reset"))
    assert .295 < abs(grip_path[hold] - grip_path[0]) < .306
    assert all(b <= a + 1e-6 for a, b in pairwise(grip_path[reach:hold + 1]))
    assert all(b >= a - 1e-6 for a, b in pairwise(grip_path[back:reset + 1]))
    assert max(grip_path[hold:back + 1]) - min(grip_path[hold:back + 1]) < .00001
    assert abs(grip_path[-1] - grip_path[0]) < .00001 and foot_drift < .00001
    assert .92 < min(band_lengths) < .94 and .97 < max(band_lengths) < .99
    assert min_shaft_gap > 0, f"The palm mesh enters the handle: {min_shaft_gap * 1000:.3f} mm"
    assert min(min(values) for values in wrists.values()) > 160
    assert all(161 < values[hold] < 171 for values in elbows.values())
    front, side = [rotate(setup[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[2] > .99 and side[0] < -.91
    bounds = camera_bounds(asset, clip.tracks, clip.vertices + [(anchor, point) for point in anchor_points],
                           ids, CAMERAS, duration=DURATION, weighted=weighted)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": asset.bytes,
        "sha256": asset.digest,
        "cameraBounds": bounds,
        "contactSamples": len(check_times),
        "gripTravelMm": round(1000 * abs(grip_path[hold] - grip_path[0]), 3),
        "bandLengthMm": [round(1000 * length, 3) for length in (min(band_lengths), max(band_lengths))],
        "footDriftMm": round(1000 * foot_drift, 4),
        "holdElbowsDegrees": {side: round(values[hold], 2) for side, values in elbows.items()},
        "largestWristBendDegrees": {side: round(180 - min(values), 2) for side, values in wrists.items()},
        "minimumPalmShaftClearanceMm": round(1000 * min_shaft_gap, 4),
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
