#!/usr/bin/env python3
"""Verify grounded support, frontal-plane motion, and the mirrored side lift."""

import argparse
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_bodyweight_squat import sole_patch_areas
from verify_hinge import verify_hinge_skin
from verify_pushup import angle_between, camera_bounds, combine, load_repetition, rotate, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/supported-hip-abduction.glb"
MOTION_ID = "supported-hip-abduction"
DURATION = 10.0
CAMERAS = {"front": "Front · standing", "side": "Side · right and forward"}
SOLE_POINTS = ((0, -.097, -.026), (0, .03, -.026), (0, .103, -.026))


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True)
    return verify_lift(clip, MOTION_ID, bounds_output)


def verify_lift(clip, motion_id, bounds_output=None):
    blended, skin_metrics = verify_hinge_skin(clip)
    indexes = clip.indexes
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == motion_id)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    coach = metadata["coach"]
    phases = ("setup", "shift", "lift", "top", "return", "settle")
    expected_order = [f"{phase}_{side}" for side in ("right", "left") for phase in phases]
    assert sorted(coach, key=lambda phase: coach[phase]["start"]) == expected_order
    assert all(phase["cue"].strip() for phase in coach.values())
    half = round(DURATION * 30)
    lift, top, lower, settle = (round(60 * coach[f"{phase}_right"]["start"]) for phase in phases[2:])
    assert all(round(60 * coach[f"{phase}_left"]["start"]) == round(60 * coach[f"{phase}_right"]["start"]) + half
               for phase in phases)

    counter = indexes["Balance counter"]
    counter_mesh = clip.asset.model["nodes"][counter]["mesh"]
    counter_primitive = clip.asset.model["meshes"][counter_mesh]["primitives"][0]
    counter_vertices = clip.asset.accessor(counter_primitive["attributes"]["POSITION"])
    counter_x, counter_y, counter_z = zip(*counter_vertices)
    counter_face = [point for point in counter_vertices if point[1] > .999]
    assert min(counter_y) == 0 and len(set(counter_face)) == 4
    top_x, _, top_z = zip(*counter_face)
    top_left, top_right = min(top_x), max(top_x)
    top_near, top_far = min(top_z), max(top_z)
    outer_left, outer_right = min(counter_x), max(counter_x)
    outer_near, outer_far = min(counter_z), max(counter_z)
    counter_top = max(counter_y)

    vertices = vertices_by_joint(clip.vertices)
    soles = {side: tuple(min(vertices[indexes[f"Toe contact.{side}"]], key=lambda vertex: dist(point, vertex))
                         for point in SOLE_POINTS) for side in "RL"}
    assert all(dist(wanted, actual) < 1e-5 for side in "RL" for wanted, actual in zip(SOLE_POINTS, soles[side], strict=True))

    def world(pose, name, local=(0, 0, 0)):
        origin, rotation = pose[indexes[name]]
        return combine(origin, rotate(rotation, local))

    start = clip.poses[0]
    for side in "RL":
        assert min(sole_patch_areas(clip, start, indexes[f"Toe contact.{side}"])) > .0005
    home = {side: tuple(world(start, f"Toe contact.{side}", point) for point in soles[side]) for side in "RL"}
    hand_home = world(start, "Palm.L")
    records = {"R": [], "L": []}
    foot_clearance, stance_drift, counter_clearance, hand_drift = 0, 0, 0, 0
    support_span = float("inf")
    hip_level, pitch, shoulder_level, knee_flexion = 0, 0, 0, 0
    for frame in range(2 * half + 1):
        pose = clip.asset.sample(clip.tracks, frame / 60)
        local_frame = frame % half
        moving = "L" if half <= frame < 2 * half else "R"
        stance = "R" if moving == "L" else "L"
        sign = 1 if moving == "R" else -1

        pelvis, neck, head = [world(pose, name) for name in ("Pelvis", "Neck", "Head")]
        hip_right, hip_left = [world(pose, f"Thigh.{side}") for side in "RL"]
        hip_level = max(hip_level, abs(hip_right[1] - hip_left[1]))
        assert abs(hip_right[2] - hip_left[2]) < .001, "Pelvis must stay square"
        assert angle_between(pelvis, neck, head) > 179.5 and dist(pelvis, neck) > .574
        pitch = max(pitch, degrees(atan2(hypot(pelvis[0] - neck[0], pelvis[2] - neck[2]), neck[1] - pelvis[1])))
        shoulder_level = max(shoulder_level, abs(world(pose, "Upper arm.R")[1] - world(pose, "Upper arm.L")[1]))

        assert pose[counter] == start[counter], "The counter must stay fixed"
        hand = [world(pose, "Palm.L", point) for point in vertices[indexes["Palm.L"]]]
        near_top = [(x, y, z) for x, y, z in hand if top_left <= x <= top_right and top_near <= z <= top_far]
        assert near_top, "The supporting hand stays on the counter"
        lowest = min(y for _, y, _ in near_top)
        assert lowest >= counter_top - .0001, "Fingertips stay above the counter deck"
        counter_clearance = max(counter_clearance, abs(lowest - counter_top))
        pads = [(x, z) for x, y, z in near_top if y - counter_top < .002]
        assert len(pads) >= 12
        support_span = min(support_span, max(hypot(a - x, b - z) for a, b in pads for x, z in pads))
        hand_drift = max(hand_drift, dist(hand_home, world(pose, "Palm.L")))
        assert abs(dist(world(pose, "Upper arm.L"), world(pose, "Forearm.L")) - .309) < .001
        assert abs(dist(world(pose, "Forearm.L"), world(pose, "Palm.L")) - .270) < .001

        feet = {}
        for side in "RL":
            name = f"Toe contact.{side}"
            feet[side] = [world(pose, name, point) for point in soles[side]]
            toe_direction = rotate(pose[indexes[name]][1], (0, 1, 0))
            assert toe_direction[2] < -.99999, "Toes must point forward"
            hip, knee, ankle = [world(pose, f"{name}.{side}") for name in ("Thigh", "Shin", "Shoe")]
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            assert knee[2] < hip[2] and knee[2] < ankle[2], "Both knees bend toward the toes"
            lower_limb = [world(pose, name, point) for name in (f"Shin.{side}", f"Toe contact.{side}")
                          for point in vertices[indexes[name]]]
            assert min(y for _, y, _ in lower_limb) > -.001, "The shoe cannot cross the floor"
            assert not any(outer_left < x < outer_right and outer_near < z < outer_far
                           and 0 < y < counter_top for x, y, z in lower_limb), "The leg cannot clip the counter"
            if side == moving:
                knee_flexion = max(knee_flexion, 180 - angle_between(hip, knee, ankle))
                lateral_angle = degrees(atan2(sign * (ankle[0] - hip[0]), hip[1] - ankle[1]))
        assert min(points[1][1] for points in feet.values()) < .001
        foot_clearance = max(foot_clearance, *(abs(point[1]) for point in feet[stance]))
        stance_drift = max(stance_drift, *(dist(a, b) for a, b in zip(home[stance], feet[stance], strict=True)))
        if local_frame <= lift or local_frame >= settle:
            assert all(dist(a, b) < .001 for a, b in zip(home[moving], feet[moving], strict=True)), "Both feet settle before each weight transfer"
        else:
            assert abs(pelvis[0] - home[stance][1][0]) < .040, "Shift over the stance foot before lifting"
            assert abs(feet[moving][1][2] - home[moving][1][2]) < .001, "Lift sideways without swinging forward or back"
        if frame < 2 * half:
            location = feet[moving][1]
            records[moving].append((sign * (location[0] - home[moving][1][0]), location[1], lateral_angle))

    displacement, height, angles = {}, {}, {}
    for side, samples in records.items():
        displacement[side], height[side], angles[side] = samples[(top + lower) // 2]
        assert .16 < displacement[side] < .22 and .04 < height[side] < .07 and 21 < angles[side] < 25
        assert all(samples[i][0] <= samples[i + 1][0] + .00001 for i in range(lift, top))
        assert all(dist(samples[i][:2], samples[top][:2]) < .0001 and abs(samples[i][2] - samples[top][2]) < .005
                   for i in range(top, lower + 1))
        assert all(samples[i][0] >= samples[i + 1][0] - .00001 for i in range(lower, settle))
    assert abs(displacement["R"] - displacement["L"]) < .001
    assert max(foot_clearance, stance_drift, hand_drift, hip_level, shoulder_level) < .001
    assert counter_clearance < .003 and support_span > .04 and pitch < 1 and knee_flexion < 11

    front, side = [rotate(start[indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[2] > .9999 and -.88 < side[0] < -.86 and -.09 < side[1] < -.08 and .47 < side[2] < .50
    if bounds_output:
        framed_vertices = clip.vertices + [(counter, point) for point in counter_vertices]
        bounds = camera_bounds(clip.asset, clip.tracks, framed_vertices, indexes, CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": clip.asset.bytes,
        "sha256": clip.asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": 2 * half + 1,
        "stanceSoleClearanceMm": round(1000 * foot_clearance, 3),
        "stanceSoleDriftMm": round(1000 * stance_drift, 3),
        "counterHandClearanceMm": round(1000 * counter_clearance, 3),
        "counterHandDriftMm": round(1000 * hand_drift, 3),
        "counterFingertipSpanMm": round(1000 * support_span, 3),
        "maximumHipHeightDifferenceMm": round(1000 * hip_level, 3),
        "maximumTorsoLeanDegrees": round(pitch, 2),
        "maximumMovingKneeFlexionDegrees": round(knee_flexion, 2),
        "peakSidewaysTravelMm": {side: round(1000 * value, 2) for side, value in displacement.items()},
        "peakSoleLiftMm": {side: round(1000 * value, 2) for side, value in height.items()},
        "peakHipAbductionDegrees": {side: round(value, 2) for side, value in angles.items()},
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
