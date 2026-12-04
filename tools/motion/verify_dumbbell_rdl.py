#!/usr/bin/env python3
"""Verify the exported bilateral dumbbell hinge, clothing clearance, and camera framing."""

import argparse
from itertools import pairwise
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_bodyweight_squat import sole_patch_areas
from verify_dumbbell_bench_press import clipped_pad_height, grip_clearance, world
from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/dumbbell-romanian-deadlift.glb"
MOTION_ID = "oedb-1652"
DURATION = 4
FPS = 60
SAMPLE_RATE = 2 * FPS
PHASES = {"setup": 0.0, "hinge": .4, "bottom": 1.9, "return": 2.3, "reset": 3.6}
CAMERAS = {"front": "Front · standing", "side": "Side · right and forward", "extra": "Three-quarter · right"}


def load_geometry(clip, faces, vertices, palm, weight):
    rings = {tuple(round(value, 6) for value in point) for point in vertices[weight]
             if abs(abs(point[0]) - .049) < 1e-5}
    assert len(rings) == 24, "Check the actual handle cylinder on both sides of each palm"
    center = tuple(sum(axis) / len(rings) for axis in zip(*rings))
    radius = sum(hypot(y - center[1], z - center[2]) for _, y, z in rings) / len(rings)
    assert .0138 < radius < .0142
    assert all(abs(hypot(y - center[1], z - center[2]) - radius) < 1e-5 for _, y, z in rings)
    shaft = [p for p in vertices[weight] if hypot(p[1] - center[1], p[2] - center[2]) < .02]
    medial = [p for p in vertices[weight] if p[0] < -.04901 and p not in shaft]
    lateral = [p for p in vertices[weight] if p[0] > .04901 and p not in shaft]
    assert len(shaft) + len(medial) + len(lateral) == len(vertices[weight]), "Include the complete load surface"
    for plate in (medial, lateral):
        assert len(plate) >= 24 and max(hypot(y, z) for _, y, z in plate) > .036
    assert max(x for x, _, _ in lateral) - min(x for x, _, _ in medial) > .14
    palm_points = {index for index, bind in enumerate(clip.skin) if any(joint == palm for joint, _, _ in bind)}
    assert any(len(clip.skin[index]) > 1 for index in palm_points), "Keep a connected, blended wrist seam"
    contact_faces = [face for face in faces if not palm_points.isdisjoint(face)]
    contact_points = {index for face in contact_faces for index in face}
    return (contact_faces, contact_points), center, radius, (medial, shaft, lateral)


def leg_surface_gap(triangles, load_components):
    # Separate each handle and head from the real trouser triangles with a
    # plane at its rearmost vertex. The cut over the shared X/Y footprint
    # includes intersections even if all the triangle vertices lie outside it.
    nearest = float("inf")
    for component in load_components:
        xs, ys, zs = zip(*component)
        left, right, low, high, rear = min(xs), max(xs), min(ys), max(ys), max(zs)
        edges = ((0, left, 1), (0, right, -1), (2, low, 1), (2, high, -1))
        for triangle, min_x, max_x, min_y, max_y in triangles:
            if max_x < left or min_x > right or max_y < low or min_y > high:
                continue
            nearest = min(nearest, clipped_pad_height(triangle, edges) - rear)
    return nearest


def verify_stroke(pelvis_positions, trunk_angles, knee_positions, knee_bends, handle_positions):
    hinge, bottom, rise, reset = (round(PHASES[name] * SAMPLE_RATE) for name in ("hinge", "bottom", "return", "reset"))
    heights = [position[1] for position in handle_positions]
    travel = heights[0] - heights[bottom]
    retreat = pelvis_positions[bottom][2] - pelvis_positions[0][2]
    knee_travel = max(dist(knee_positions[0], position) for position in knee_positions)
    assert .26 < travel < .41, "Dumbbells should lower smoothly from the thighs toward the top of the shins"
    assert .16 < retreat < .25 and 2 * knee_travel < retreat, "Let the hips move farther than the knees"
    assert 0 < trunk_angles[0] < 6 and 60 < trunk_angles[bottom] < 75
    assert .02 < pelvis_positions[0][1] - heights[0] < .20, "Start with the handles below the hips"
    assert .19 < heights[0] - knee_positions[0][1] < .32
    assert .015 < knee_positions[bottom][1] - heights[bottom] < .12, "End just below the knees"
    assert all(a >= b - .00005 for a, b in pairwise(heights[hinge:bottom + 1]))
    assert all(a <= b + .00005 for a, b in pairwise(heights[rise:reset + 1]))
    assert all(a <= b + .003 for a, b in pairwise(trunk_angles[hinge:bottom + 1]))
    assert all(a >= b - .003 for a, b in pairwise(trunk_angles[rise:reset + 1]))
    assert max(dist(handle_positions[bottom], point) for point in handle_positions[bottom:rise + 1]) < .0001
    assert max(dist(pelvis_positions[bottom], point) for point in pelvis_positions[bottom:rise + 1]) < .0001
    assert max(abs(value - trunk_angles[bottom]) for value in trunk_angles[bottom:rise + 1]) < .005
    assert max(dist(handle_positions[0], point) for point in (*handle_positions[:hinge + 1], *handle_positions[reset:])) < .0001
    assert max(dist(a, b) for a, b in pairwise(handle_positions)) < .006, "Avoid a jump between samples"
    return {
        "handleDropMm": round(1000 * travel, 3),
        "hipRetreatMm": round(1000 * retreat, 3),
        "maximumKneeTravelMm": round(1000 * knee_travel, 3),
        "kneeFlexionDegrees": [round(min(knee_bends), 3), round(max(knee_bends), 3)],
    }


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=20, smooth_skin=True, frame_rate=FPS)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())

    vertices = vertices_by_joint(clip.vertices)
    faces = mesh_faces(clip)
    arms = {side: tuple(ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm", "Grip weight"))
            for side in "RL"}
    legs = {side: tuple(ids[f"{name}.{side}"] for name in ("Thigh", "Shin", "Shoe", "Toe contact"))
            for side in "RL"}
    grip = {side: load_geometry(clip, faces, vertices, arm[2], arm[3]) for side, arm in arms.items()}
    soles = {leg[3]: [point for point in vertices[leg[3]] if abs(world(start, leg[3], point)[1]) < 1e-5]
             for leg in legs.values()}
    sole_area = {side: sole_patch_areas(clip, start, leg[3]) for side, leg in legs.items()}
    assert all(soles.values())
    stance = world(start, legs["R"][3])[0] - world(start, legs["L"][3])[0]
    assert .17 < stance < .35

    lower_body = {ids["Pelvis"], *(joint for leg in legs.values() for joint in leg[:2])}
    leg_vertices = {index for index, bind in enumerate(clip.skin)
                    if all(joint in lower_body for joint, _, _ in bind)}
    leg_faces = [face for face in faces if leg_vertices.issuperset(face)]
    assert len(leg_faces) > 400, "Check actual trouser surfaces on both legs"

    frame_count = round(SAMPLE_RATE * DURATION) + 1
    pelvis_positions, trunk_angles = [], []
    knee_positions, knee_bends, handle_positions, trouser_gaps = (
        {side: [] for side in "RL"} for _ in range(4)
    )
    min_grip_gap = min_load_height = min_load_spacing = float("inf")
    max_foot_drift = max_symmetry_error = 0.0
    for frame in range(frame_count):
        pose = asset.sample(clip.tracks, frame / SAMPLE_RATE)
        pelvis, neck, head = (world(pose, ids[name]) for name in ("Pelvis", "Neck", "Head"))
        pelvis_positions.append(pelvis)
        trunk_angles.append(degrees(atan2(pelvis[2] - neck[2], neck[1] - pelvis[1])))
        assert abs(pelvis[0]) < .002 and angle_between(pelvis, neck, head) > 179
        for joint, points in soles.items():
            max_foot_drift = max(max_foot_drift, *(dist(world(start, joint, p), world(pose, joint, p)) for p in points))

        leg_points = {index: skin_point(clip.skin[index], pose) for index in leg_vertices}
        triangles = []
        for face in leg_faces:
            xs, ys, zs = zip(*(leg_points[index] for index in face))
            triangles.append((tuple(zip(xs, zs, ys)), min(xs), max(xs), min(ys), max(ys)))

        closest_loads = {}
        for side, (upper, forearm, palm, weight) in arms.items():
            hip, knee, ankle = (world(pose, joint) for joint in legs[side][:3])
            knee_bend = 180 - angle_between(hip, knee, ankle)
            assert abs(knee[0] - ankle[0]) < .018 and 7 < knee_bend < 22, "Track the forefoot with a soft knee"
            shoulder, elbow, wrist = (world(pose, joint) for joint in (upper, forearm, palm))
            hand, center, radius, components = grip[side]
            handle = world(pose, weight, center)
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .270) < .001
            assert angle_between(shoulder, elbow, wrist) > 168 and angle_between(elbow, wrist, handle) > 174
            shaft = rotate(pose[weight][1], (1, 0, 0))
            assert abs(shaft[0]) > .97 and abs(shaft[1]) < .12, "Both handles remain close to level and lateral"
            gap, clearance = grip_clearance(clip, pose, weight, hand, center, radius)
            assert gap < .002 and clearance > 0, "The hand wraps around the shaft without intersection"
            min_grip_gap = min(min_grip_gap, clearance)
            meshes = [[world(pose, weight, point) for point in component] for component in components]
            min_load_height = min(min_load_height, *(point[1] for mesh in meshes for point in mesh))
            edge = min if side == "R" else max
            closest_loads[side] = edge(point[0] for mesh in meshes for point in mesh)
            trouser_gap = leg_surface_gap(triangles, meshes)
            assert 0 < trouser_gap < .040, f"{side} load clearance {trouser_gap * 1000:.2f} mm at {frame / SAMPLE_RATE:.3f}s"
            trouser_gaps[side].append(trouser_gap)
            knee_positions[side].append(knee)
            knee_bends[side].append(knee_bend)
            handle_positions[side].append(handle)

        min_load_spacing = min(min_load_spacing, closest_loads["R"] - closest_loads["L"])
        x, y, z = handle_positions["L"][-1]
        max_symmetry_error = max(max_symmetry_error, dist(handle_positions["R"][-1], (-x, y, z)))

    assert max_foot_drift < .0001 and max_symmetry_error < .002
    assert 0 < min_grip_gap < .002 and min_load_height > .25 and min_load_spacing > .12
    stroke = {side: verify_stroke(pelvis_positions, trunk_angles, knee_positions[side], knee_bends[side],
                                  handle_positions[side]) for side in "RL"}
    front, side, extra = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert abs(front[0]) < .08 and front[2] > .95
    assert side[0] < -.86 and abs(side[2]) < .50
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
        "trunkPitchDegrees": [round(min(trunk_angles), 3), round(max(trunk_angles), 3)],
        "solePatchAreasMm2": {side: [round(1e6 * area, 1) for area in areas] for side, areas in sole_area.items()},
        "maximumFootDriftMm": round(1000 * max_foot_drift, 4),
        "maximumLoadSymmetryErrorMm": round(1000 * max_symmetry_error, 4),
        "minimumHandShaftClearanceMm": round(1000 * min_grip_gap, 4),
        "minimumLoadFloorClearanceMm": round(1000 * min_load_height, 3),
        "minimumLoadSpacingMm": round(1000 * min_load_spacing, 3),
        "loadToTrouserClearancesMm": {side: [round(1000 * fn(gaps), 3) for fn in (min, max)]
                                      for side, gaps in trouser_gaps.items()},
        "stroke": stroke,
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
