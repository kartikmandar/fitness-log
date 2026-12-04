#!/usr/bin/env python3
"""Verify squat form, planted sole patches, and calibrated camera views from the GLB."""

import argparse
import gzip
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path
from types import SimpleNamespace

from assemble_band_terminal_knee_extension import unpack_default_squat
from verify_pushup import (
    Asset, angle_between, camera_bounds, combine, contact_clearance, load_repetition, rotate, skin_point, vertices_by_joint,
)


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/bodyweight-squat.glb"
MOTION_ID = "oedb-1312"
DURATION = 5.0
CAMERAS = {"front": "Front · standing", "side": "Side · right"}
SHOES = ("Toe contact.R", "Toe contact.L")
SAMPLE_RATE = 60


def zone_area(triangle, edge, sign):
    polygon = []
    for first, last in zip(triangle, (*triangle[1:], triangle[0]), strict=True):
        a, b = sign * (first[1] - edge), sign * (last[1] - edge)
        if a >= 0:
            polygon.append(first)
        if (a >= 0) != (b >= 0):
            x = first[0] + (last[0] - first[0]) * a / (a - b)
            polygon.append((x, edge))
    if len(polygon) < 3:
        return 0
    return abs(sum(a[0] * b[1] - a[1] * b[0]
                   for a, b in zip(polygon, (*polygon[1:], polygon[0]), strict=True))) / 2


def sole_patch_areas(clip, pose, joint):
    primitive = clip.asset.model["meshes"][0]["primitives"][0]
    indices = [index for index, in clip.asset.accessor(primitive["indices"])]
    floor = {}
    for index, bind in enumerate(clip.skin):
        if len(bind) == 1 and bind[0][0] == joint and abs(skin_point(bind, pose)[1]) < 1e-5:
            floor[index] = bind[0][1]
    heel, forefoot = 0, 0
    for offset in range(0, len(indices), 3):
        face = indices[offset:offset + 3]
        if not all(index in floor for index in face):
            continue
        triangle = tuple(floor[index][:2] for index in face)
        heel += zone_area(triangle, -.065, -1)
        forefoot += zone_area(triangle, .045, 1)
    assert heel > .0005 and forefoot > .0005, "Require visible heel and forefoot contact in the actual mesh"
    return heel, forefoot


def verify(path, bounds_output=None):
    bundled = Asset(path)
    squat = SimpleNamespace(read_bytes=lambda: unpack_default_squat(bundled))
    clip = load_repetition(squat, MOTION_ID, duration=DURATION, smooth_skin=True)
    indexes = clip.indexes
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    phases = metadata["coach"]
    assert [(name, phase["start"]) for name, phase in sorted(phases.items(), key=lambda item: item[1]["start"])] == [
        ("setup", 0), ("lower", .45), ("bottom", 2.25), ("stand", 2.65), ("reset", 4.4),
    ]
    assert all(phase["cue"].strip() for phase in phases.values())

    start = clip.poses[0]
    bound_vertices = vertices_by_joint(clip.vertices)
    sole_points = {}
    support_areas = {}
    for shoe in SHOES:
        joint = indexes[shoe]
        initial, initial_rotation = start[joint]
        points = {point for point in bound_vertices[joint]
                  if abs(combine(initial, rotate(initial_rotation, point))[1]) < 1e-5}
        heel = [x for x, y, _ in points if y < -.065]
        forefoot = [x for x, y, _ in points if y > .045]
        assert len(heel) >= 3 and len(forefoot) >= 3, "Require real heel and forefoot contact patches"
        assert min(heel) < -.015 < .015 < max(heel), "Heel contact must span the sole"
        assert min(forefoot) < -.015 < .015 < max(forefoot), "Forefoot contact must span the sole"
        sole_points[joint] = points
        support_areas[shoe] = [round(area * 1_000_000, 1) for area in sole_patch_areas(clip, start, joint)]

    hip_path, hip_flexions, knee_flexions, ankle_angles, torso_pitches, hand_positions = [], [], [], [], [], []
    blended = [bind for bind in clip.skin if len(bind) > 1]
    for side in "RL":
        for first, last in (("Pelvis", f"Thigh.{side}"), (f"Thigh.{side}", f"Shin.{side}"),
                            (f"Shin.{side}", f"Shoe.{side}")):
            pair = {indexes[first], indexes[last]}
            assert sum({joint for joint, _, _ in bind} == pair for bind in blended) >= 30
    least_fabric_clearance = float("inf")
    floor_clearance = 0
    foot_drift = 0
    knee_deviation = 0
    frame_count = round(DURATION * SAMPLE_RATE) + 1
    for frame in range(frame_count):
        pose = clip.asset.sample(clip.tracks, frame / SAMPLE_RATE)
        least_fabric_clearance = min(least_fabric_clearance, *(skin_point(bind, pose)[1] for bind in blended))

        def world(name):
            return pose[indexes[name]][0]

        pelvis, neck, head = [world(name) for name in ("Pelvis", "Neck", "Head")]
        hip_path.append(pelvis)
        assert abs(pelvis[0]) < .001 and angle_between(pelvis, neck, head) > 179.5, "Maintain a quiet midline and neutral neck"
        pelvis_axis = rotate(pose[indexes["Pelvis"]][1], (0, 1, 0))
        torso_axis = rotate(pose[indexes["Spine"]][1], (0, 1, 0))
        assert sum(a * b for a, b in zip(pelvis_axis, torso_axis, strict=True)) > .99999, "Pelvis and torso must stay aligned"
        torso_pitches.append(degrees(atan2(pelvis[2] - neck[2], neck[1] - pelvis[1])))

        for joint, points in sole_points.items():
            origin, rotation = pose[joint]
            initial, initial_rotation = start[joint]
            for point in points:
                contact = combine(origin, rotate(rotation, point))
                initial_point = combine(initial, rotate(initial_rotation, point))
                floor_clearance = max(floor_clearance, abs(contact[1]))
                foot_drift = max(foot_drift, dist(contact, initial_point))

        for side, sign in (("R", 1), ("L", -1)):
            hip, knee, ankle, hand = [world(f"{name}.{side}") for name in ("Thigh", "Shin", "Shoe", "Palm")]
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            sole_forward = rotate(pose[indexes[f"Toe contact.{side}"]][1], (0, 1, 0))
            yaw = degrees(atan2(sole_forward[0] * sign, -sole_forward[2]))
            assert 11.9 < yaw < 12.1 and abs(sole_forward[1]) < .001
            offset_x, offset_z = knee[0] - ankle[0], knee[2] - ankle[2]
            lateral = abs(sole_forward[0] * offset_z - sole_forward[2] * offset_x)
            knee_deviation = max(knee_deviation, lateral)
            bend = 180 - angle_between(hip, knee, ankle)
            hip_flexion = 180 - angle_between(combine(hip, pelvis_axis), hip, knee)
            ankle_angle = degrees(atan2(hypot(offset_x, offset_z), knee[1] - ankle[1]))
            if side == "R":
                hip_flexions.append(hip_flexion)
                knee_flexions.append(bend)
                ankle_angles.append(ankle_angle)
                hand_positions.append(hand)
            else:
                assert abs(hip_flexion - hip_flexions[-1]) < .01
                assert abs(bend - knee_flexions[-1]) < .01 and abs(ankle_angle - ankle_angles[-1]) < .01, "Move symmetrically"
            assert abs(ankle[1] - .107) < .001 and .14 < ankle[0] * sign < .15

    lower, bottom, stand, reset = (round(SAMPLE_RATE * phases[name]["start"]) for name in ("lower", "bottom", "stand", "reset"))
    hip_drop = hip_path[0][1] - hip_path[bottom][1]
    hip_travel = hip_path[bottom][2] - hip_path[0][2]
    assert .31 < hip_drop < .36 and .19 < hip_travel < .24, "Hips move back and down into the squat"
    assert 5 < knee_flexions[0] < 12 and 99 < knee_flexions[bottom] < 106
    assert 105 < hip_flexions[bottom] < 110, "The hips must flex through the model's full squat depth"
    assert 26.9 < ankle_angles[bottom] < 27.1 and 31.9 < torso_pitches[bottom] < 32.1
    assert hand_positions[0][2] - hand_positions[bottom][2] > .40, "Arms reach forward for balance"
    assert all(first[1] >= second[1] - .0002 for first, second in zip(hip_path[lower:bottom], hip_path[lower + 1:bottom + 1]))
    assert all(first[1] <= second[1] + .0002 for first, second in zip(hip_path[stand:reset], hip_path[stand + 1:reset + 1]))
    assert all(dist(value, hip_path[bottom]) < .001 for value in hip_path[bottom:stand]), "Stable bottom phase"
    assert all(dist(value, hip_path[0]) < .001 for value in hip_path[reset:]), "Settle before the loop repeats"
    assert max(floor_clearance, foot_drift, knee_deviation) < .001
    front, side = [rotate(start[indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[2] > .999 and side[0] < -.999, "Use a true standing front and a true right profile"
    contact_clearance(clip, SHOES)
    assert least_fabric_clearance >= 0, "Blended clothing must stay above the floor"

    if bounds_output:
        bounds = camera_bounds(clip.asset, clip.tracks, clip.vertices, indexes, CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    compressed_size = len(gzip.compress(path.read_bytes(), mtime=0))
    assert compressed_size < 150 * 1024
    return {
        "bytes": bundled.bytes,
        "gzipBytes": compressed_size,
        "sha256": bundled.digest,
        "squatProjectionSha256": clip.asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": frame_count,
        "footDriftMm": round(1000 * foot_drift, 3),
        "footFloorClearanceMm": round(1000 * floor_clearance, 3),
        "kneeTrackingDeviationMm": round(1000 * knee_deviation, 3),
        "peakHipDropMm": round(1000 * hip_drop, 3),
        "peakHipTravelMm": round(1000 * hip_travel, 3),
        "peakHipFlexionDegrees": round(hip_flexions[bottom], 2),
        "peakKneeFlexionDegrees": round(knee_flexions[bottom], 2),
        "solePatchAreasMm2": support_areas,
        "leastWeightedFabricClearanceMm": round(1000 * least_fabric_clearance, 3),
        "weightedVertices": len(blended),
        "peakAnkleDorsiflexionDegrees": round(ankle_angles[bottom], 2),
        "peakTorsoPitchDegrees": round(torso_pitches[bottom], 2),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
