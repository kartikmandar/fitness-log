#!/usr/bin/env python3
"""Verify the exported goblet squat's planted shoes, joint paths and loaded grip."""

import argparse
import gzip
from itertools import pairwise
import json
from math import atan2, cos, degrees, dist, hypot, pi, sin
from pathlib import Path

from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces
from verify_pushup import (
    angle_between, camera_bounds, combine, contact_clearance, load_repetition, rotate, skin_point, vertices_by_joint,
)
from verify_side_plank import projected_contact_area


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/dumbbell-goblet-squat.glb"
MOTION_ID = "oedb-203"
DURATION = 5.5
SAMPLE_RATE = 60
CAMERAS = {"front": "Front · standing", "side": "Side · right"}
SHOES = ("Toe contact.R", "Toe contact.L")
PHASES = {"setup": 0, "lower": .45, "bottom": 2.40, "stand": 2.75, "reset": 4.85}
HEAD_PROFILE = ((.052, .061), (.060, .075), (.105, .075), (.113, .061))
SHAFT_PROFILE = ((-.061, .016), (-.044, .014), (.044, .014), (.061, .016))
REFERENCE_POINTS = ((0, 0, 0), (.3, 0, 0), (0, .3, 0), (0, 0, .3))


def world(pose, joint, point):
    origin, rotation = pose[joint]
    return combine(origin, rotate(rotation, point))


def local(pose, joint, point):
    origin, (x, y, z, w) = pose[joint]
    return rotate((-x, -y, -z, w), tuple(value - offset for value, offset in zip(point, origin, strict=True)))


def axial_planes(low, high):
    return (((0, -1, 0), -low), ((0, 1, 0), high))


def solid_slice(low, start, high, finish, sides):
    slope = (finish - start) / (high - low)
    apothem = cos(pi / sides)
    faces = [((cos(angle), -slope * apothem, sin(angle)), (start - slope * low) * apothem)
             for angle in ((index + .5) * 2 * pi / sides for index in range(sides))]
    return (*axial_planes(low, high), *faces)


def clip_polygon(polygon, planes):
    for normal, offset in planes:
        inside = []
        for first, last in pairwise([*polygon, polygon[0]]):
            a, b = (offset - sum(axis * value for axis, value in zip(normal, point, strict=True))
                    for point in (first, last))
            if a >= 0:
                inside.append(first)
            if (a >= 0) != (b >= 0):
                inside.append(tuple(x + (y - x) * a / (a - b) for x, y in zip(first, last, strict=True)))
        if len(inside) < 3:
            return []
        polygon = inside
    return polygon


def support_area(polygon):
    if not polygon:
        return 0
    return abs(sum(a[0] * b[2] - b[0] * a[2] for a, b in pairwise([*polygon, polygon[0]]))) / 2


def verify_load_mesh(points):
    for sign in (-1, 1):
        for height, radius in HEAD_PROFILE:
            ring = {tuple(round(value, 6) for value in point) for point in points
                    if abs(point[1] - height * sign) < 1e-5 and hypot(point[0], point[2]) > .05}
            assert len(ring) == 6, "A single vertical dumbbell should have two full hex heads"
            assert all(abs(hypot(x, z) - radius) < 1e-5 for x, _, z in ring)
    shaft = [hypot(x, z) for x, y, z in points if abs(y) < .05]
    assert shaft and max(abs(radius - .014) for radius in shaft) < 1e-5, "Check the distinct shaft geometry"


def grip_metrics(clip, faces, weight_joint, hand_joint, elbow_joint):
    pose = clip.poses[0]
    hand = {index for index, bind in enumerate(clip.skin)
            if all(joint in (hand_joint, elbow_joint) for joint, _, _ in bind)}
    points = {index: local(pose, weight_joint, skin_point(clip.skin[index], pose)) for index in hand}
    triangles = [tuple(points[index] for index in face) for face in faces if hand.issuperset(face)]
    profiles = ((HEAD_PROFILE, 6), (tuple((-height, radius) for height, radius in reversed(HEAD_PROFILE)), 6),
                (SHAFT_PROFILE, 12))
    slabs = [(low, high, solid_slice(low, radius, high, other, sides))
             for profile, sides in profiles for (low, radius), (high, other) in pairwise(profile)]
    support = solid_slice(.051, .061, .052, .061, 6)
    patch_area = 0
    smallest_gap = float("inf")
    contact_depths = []
    for triangle in triangles:
        heights = [point[1] for point in triangle]
        for low, high, solid in slabs:
            if max(heights) >= low and min(heights) <= high:
                assert not clip_polygon(triangle, solid), "A skin triangle enters the solid dumbbell"
        if max(heights) < .051 or min(heights) >= .052:
            continue
        patch = clip_polygon(triangle, support)
        area = support_area(patch)
        if area:
            patch_area += area
            smallest_gap = min(smallest_gap, .052 - max(point[1] for point in patch))
            contact_depths.extend(point[2] for point in patch)
    assert patch_area > .0004 and max(contact_depths) - min(contact_depths) > .035, (
        "Require a broad actual support patch below each half of the head"
    )
    assert 0 < smallest_gap < .001
    return smallest_gap, patch_area


def planted_points(clip, vertices):
    frames = clip.poses[0]
    result = {}
    for name in SHOES:
        joint = clip.indexes[name]
        points = {point for point in vertices[joint] if abs(world(frames, joint, point)[1]) < 1e-5}
        for patch in ([x for x, y, _ in points if y < -.065], [x for x, y, _ in points if y > .045]):
            assert len(patch) >= 3 and min(patch) < -.015 < .015 < max(patch), "Both sole patches must span the shoe"
        result[joint] = points
    return result


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=19, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    faces = mesh_faces(clip)
    asset, ids = clip.asset, clip.indexes
    metadata = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    vertices = vertices_by_joint(clip.vertices)
    start = clip.poses[0]
    weight_id = ids["Goblet dumbbell"]
    verify_load_mesh(vertices[weight_id])
    shoes = planted_points(clip, vertices)
    sole_areas = {side: projected_contact_area(clip, joint, {point: world(start, joint, point) for point in points})
                  for side, (joint, points) in zip("RL", shoes.items(), strict=True)}
    assert min(sole_areas.values()) > .010, "Require a broad support patch on both soles"
    grips = {side: grip_metrics(clip, faces, weight_id, ids[f"Palm.{side}"], ids[f"Forearm.{side}"]) for side in "RL"}
    rigid_grip = {ids[f"{part}.{side}"]: tuple(local(start, weight_id, world(start, ids[f"{part}.{side}"], point))
                                              for point in REFERENCE_POINTS)
                  for side in "RL" for part in ("Forearm", "Palm")}
    torso_ids = [ids[name] for name in ("Spine", "Neck", "Head")]
    floor_drift = floor_clearance = knee_deviation = grip_drift = 0.0
    weight_floor_clearance = float("inf")
    grip_angles, chest_clearance, hip_path, weight_path, torso_pitch, knee_flexion = [], [], [], [], [], []
    frame_count = round(DURATION * SAMPLE_RATE) + 1

    for frame in range(frame_count):
        pose = asset.sample(clip.tracks, frame / SAMPLE_RATE)
        pelvis, neck, head = [pose[ids[name]][0] for name in ("Pelvis", "Neck", "Head")]
        weight, weight_rotation = pose[weight_id]
        hip_path.append(pelvis)
        weight_path.append(weight)
        assert abs(weight[0]) < .001 and rotate(weight_rotation, (0, 1, 0))[1] > .99999, "Keep the load centered and vertical"
        assert abs(pelvis[0]) < .001 and angle_between(pelvis, neck, head) > 179.5, "Keep a neutral head and midline"
        chest = combine(pose[ids["Spine"]][0], rotate(pose[ids["Spine"]][1], (0, .54, 0)))
        assert abs(weight[1] - chest[1] + .074) < .001 and abs(weight[2] - chest[2] + .183) < .001, "Keep the load close to the moving chest"
        torso_pitch.append(degrees(atan2(pelvis[2] - neck[2], neck[1] - pelvis[1])))

        for joint, points in shoes.items():
            for point in points:
                contact = world(pose, joint, point)
                floor_clearance = max(floor_clearance, abs(contact[1]))
                floor_drift = max(floor_drift, dist(contact, world(start, joint, point)))

        for joint, reference in rigid_grip.items():
            track = [local(pose, weight_id, world(pose, joint, point)) for point in REFERENCE_POINTS]
            grip_drift = max(grip_drift, *(dist(a, b) for a, b in zip(track, reference, strict=True)))

        for side, sign in (("R", 1), ("L", -1)):
            hip, knee, ankle, shoulder, elbow, wrist = [pose[ids[f"{name}.{side}"]][0] for name in
                ("Thigh", "Shin", "Shoe", "Upper arm", "Forearm", "Palm")]
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .270) < .001
            assert elbow[1] < wrist[1] - .15 and abs(elbow[0]) < .218, "Elbows remain close beneath the load"
            palm_joint = ids[f"Palm.{side}"]
            fingertips = combine(wrist, rotate(pose[palm_joint][1], (0, .10, 0)))
            grip_angles.append(angle_between(elbow, wrist, fingertips))

            foot_rotation = pose[ids[f"Toe contact.{side}"]][1]
            direction = rotate(foot_rotation, (0, 1, 0))
            assert 11.9 < degrees(atan2(direction[0] * sign, -direction[2])) < 12.1
            offset_x, offset_z = knee[0] - ankle[0], knee[2] - ankle[2]
            knee_deviation = max(knee_deviation, abs(direction[0] * offset_z - direction[2] * offset_x))
            flexion = 180 - angle_between(hip, knee, ankle)
            if side == "R":
                knee_flexion.append((flexion, knee[1] - hip[1]))
            else:
                assert abs(flexion - knee_flexion[-1][0]) < .01

        weight_mesh = [world(pose, weight_id, point) for point in vertices[weight_id]]
        top = max(point[1] for point in weight_mesh)
        bottom = min(point[1] for point in weight_mesh)
        weight_floor_clearance = min(weight_floor_clearance, bottom)
        if frame % 3 == 0:
            trailing_edge = max(point[2] for point in weight_mesh)
            surface = [z for joint in torso_ids for x, y, z in (world(pose, joint, point) for point in vertices[joint])
                       if abs(x) <= .077 and bottom <= y <= top]
            assert surface, "Track actual torso geometry behind the load"
            chest_clearance.append(min(surface) - trailing_edge)

    lower, bottom, stand, reset = (round(SAMPLE_RATE * PHASES[key]) for key in ("lower", "bottom", "stand", "reset"))
    hip_drop = hip_path[0][1] - hip_path[bottom][1]
    hip_travel = hip_path[bottom][2] - hip_path[0][2]
    assert .40 < hip_drop < .46 and .17 < hip_travel < .24, "Hips move back and down"
    assert 115 < knee_flexion[bottom][0] < 128 and 0 < knee_flexion[bottom][1] < .02, "Bottom position is just below knee height"
    assert 26.9 < torso_pitch[bottom] < 27.1, "The chest stays lifted during a loaded squat"
    assert min(grip_angles) > 153 and .01 < min(chest_clearance) <= max(chest_clearance) < .095
    assert max(floor_drift, floor_clearance, knee_deviation) < .002
    # Forearms, palms, and the weight move together. A rigid relative pose
    # preserves the triangle clearances measured against the actual head.
    assert grip_drift < .00001 and weight_floor_clearance > .65

    for positions in (hip_path, weight_path):
        assert all(following[1] <= previous[1] + .0002 for previous, following in pairwise(positions[lower:bottom + 1]))
        assert all(following[1] >= previous[1] - .0002 for previous, following in pairwise(positions[stand:reset + 1]))
        assert all(dist(value, positions[bottom]) < .001 for value in positions[bottom:stand]), "Hold the bottom briefly"
        assert all(dist(value, positions[0]) < .001 for value in positions[reset:]), "Settle into the exact starting pose"
    front, side = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[2] > .999 and side[0] < -.999, "Frame a true front and right profile"
    contact_clearance(clip, SHOES)
    bounds = camera_bounds(asset, clip.tracks, clip.vertices, ids, CAMERAS, duration=DURATION, weighted=blended)
    for view, name in CAMERAS.items():
        camera = asset.model["cameras"][asset.model["nodes"][ids[name]]["camera"]]["orthographic"]
        region = bounds[view]
        assert max(-region["left"], region["right"]) + .04 < camera["xmag"]
        assert max(-region["bottom"], region["top"]) + .04 < camera["ymag"], "Leave margin above the head and below the shoes"
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")

    compressed_size = len(gzip.compress(path.read_bytes(), mtime=0))
    assert compressed_size < 150 * 1024
    return {
        "bytes": asset.bytes,
        "gzipBytes": compressed_size,
        "sha256": asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": frame_count,
        "footDriftMm": round(1000 * floor_drift, 3),
        "footFloorClearanceMm": round(1000 * floor_clearance, 3),
        "kneeTrackingDeviationMm": round(1000 * knee_deviation, 3),
        "handSupportClearanceMm": round(1000 * max(gap for gap, _ in grips.values()), 3),
        "handSupportPatchAreasMm2": {side: round(1e6 * area, 1) for side, (_, area) in grips.items()},
        "handHeadPenetrationMm": 0.0,
        "gripFrameDriftMm": round(1000 * grip_drift, 4),
        "smallestLoadToFloorClearanceMm": round(1000 * weight_floor_clearance, 3),
        "solePatchAreasMm2": {side: round(1e6 * area, 1) for side, area in sole_areas.items()},
        "smallestLoadToTorsoClearanceMm": round(1000 * min(chest_clearance), 3),
        "minimumWristAlignmentDegrees": round(min(grip_angles), 2),
        "peakHipDropMm": round(1000 * hip_drop, 3),
        "peakHipTravelMm": round(1000 * hip_travel, 3),
        "peakKneeFlexionDegrees": round(knee_flexion[bottom][0], 2),
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
