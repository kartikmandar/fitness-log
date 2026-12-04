#!/usr/bin/env python3
"""Verify the exported left-stance action in the shared calf-raise model."""

import argparse
import json
from math import atan2, degrees, dist
from pathlib import Path

from verify_calf_raise import DEFAULT, FOREFOOT_POINTS, HEEL, REAR_PIVOT, SHARED_ACTIONS, SINGLE_ACTION, verify_shared_asset
from verify_dumbbell_goblet_squat import clip_polygon, support_area
from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, combine, load_repetition, rotate, skin_point, vertices_by_joint


MOTION_ID = "oedb-1203"
DURATION = 6.4
SAMPLE_RATE = 120
CAMERAS = {"front": "Front · left stance", "side": "Side · left stance", "extra": "Three-quarter · left stance"}
PHASES = {"setup": 0, "balance_left": .45, "lift_right": 1.2, "raise_left": 1.85,
          "hold": 3.05, "lower_left": 3.65, "replant_right": 4.85, "reset": 5.5}
SETTLED = 6.1


def world(pose, joint, point=(0, 0, 0)):
    position, rotation = pose[joint]
    return combine(position, rotate(rotation, point))


def subtract(a, b):
    return tuple(first - second for first, second in zip(a, b, strict=True))


def contact_area(points, faces):
    area = 0
    for triangle in faces:
        contact = clip_polygon([points[index] for index in triangle], (((0, 1, 0), .001),))
        if contact:
            area += support_area(contact)
    return area


def camera_triangle_depth(point, triangle):
    x, y, _ = point
    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = triangle
    denom = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
    if abs(denom) < 1e-10:
        return None
    u = ((by - cy) * (x - cx) + (cx - bx) * (y - cy)) / denom
    v = ((cy - ay) * (x - cx) + (ax - cx) * (y - cy)) / denom
    w = 1 - u - v
    if min(u, v, w) >= 0:
        return u * az + v * bz + w * cz
    return None


def check_cameras(clip, poses, counter_vertices, counter_faces, teaching):
    start = poses[0]
    indexes = clip.indexes
    axes = {key: rotate(start[indexes[name]][1], (0, 0, -1)) for key, name in CAMERAS.items()}
    assert axes["front"][2] > .96 and abs(axes["front"][0]) < .20, "Expected a near-front view"
    assert axes["side"][0] > .95 and abs(axes["side"][2]) < .25, "Expected a true left-side view"
    assert axes["extra"][0] > .4 and abs(axes["extra"][2]) > .35, "Expected a distinct oblique left view"
    sightlines = {}
    for key, name in CAMERAS.items():
        number = indexes[name]
        node = clip.asset.model["nodes"][number]
        camera = clip.asset.model["cameras"][node["camera"]]["orthographic"]
        center, (x, y, z, w) = start[number]
        inverse = (-x, -y, -z, w)
        counter = indexes["Balance counter"]
        deck = [rotate(inverse, subtract(world(start, counter, point), center)) for point in counter_vertices]
        projected_faces = [tuple(deck[index] for index in face) for face in counter_faces]
        sightlines[key] = []
        for pose in poses:
            assert pose[number] == start[number], "Teaching cameras must stay fixed"
        for frame, landmarks in teaching:
            visible = []
            for label, point in landmarks.items():
                projected = rotate(inverse, subtract(point, center))
                assert camera["znear"] < -projected[2] < camera["zfar"], f"{name} depth clips {label}"
                assert abs(projected[0]) < camera["xmag"] and abs(projected[1]) < camera["ymag"], f"{name} clips {label}"
                if all(depth is None or depth <= projected[2] + .001 for depth in
                       (camera_triangle_depth(projected, face) for face in projected_faces)):
                    visible.append(label)
            obscured = landmarks.keys() - set(visible)
            assert not obscured, f"The counter obscures {sorted(obscured)} in {name} at sample {frame}"
            sightlines[key].append((frame, visible))
    return sightlines


def assert_single_peak(series, start, end, ascending, tolerance=.00005):
    samples = series[start:end + 1]
    sign = 1 if ascending else -1
    assert all(sign * (b - a) >= -tolerance for a, b in zip(samples, samples[1:])), "The foot reverses during the lift or lower"


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True, camera_count=6,
                           animation_name=SINGLE_ACTION, expected_animations=SHARED_ACTIONS)
    verify_shared_asset(clip.asset)
    second = clip.asset.model["animations"][1]
    metadata = second["extras"]
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    assert len(clip.tracks) == len(second["channels"]), "Duplicate channels in the single-leg action"
    assert all(mode == "LINEAR" or all(dist(values[0], value) < 1e-6 for value in values)
               for _, values, mode in clip.tracks.values()), "A moving channel must interpolate between samples"

    indexes = clip.indexes
    sample_frames = round(DURATION * SAMPLE_RATE) + 1
    poses = [clip.asset.sample(clip.tracks, frame / SAMPLE_RATE) for frame in range(sample_frames)]
    initial = poses[0]
    phase = {name: round(seconds * SAMPLE_RATE) for name, seconds in PHASES.items()}
    settled = round(SETTLED * SAMPLE_RATE)
    vertices = vertices_by_joint(clip.vertices)
    shoe = {side: indexes[f"Shoe.{side}"] for side in "LR"}
    toe = {side: indexes[f"Toe contact.{side}"] for side in "LR"}
    for side in "LR":
        expect = {shoe[side]: (HEEL, REAR_PIVOT), toe[side]: FOREFOOT_POINTS}
        for joint, points in expect.items():
            assert all(min(dist(vertex, point) for vertex in vertices[joint]) < .00001 for point in points)

    stance_patch = {index: bind[0][1] for index, bind in enumerate(clip.skin)
                    if len(bind) == 1 and bind[0][0] == toe["L"]
                    and abs(bind[0][1][2] - FOREFOOT_POINTS[0][2]) < .00001 and .064 < bind[0][1][1] < .104}
    patch_faces = [face for face in mesh_faces(clip) if all(index in stance_patch for index in face)]
    assert len(patch_faces) >= 4 and len(stance_patch) >= 6, "Missing load-bearing forefoot surface"
    stance_start = {index: world(initial, toe["L"], point) for index, point in stance_patch.items()}
    base_heel = {side: world(initial, shoe[side], HEEL) for side in "LR"}
    base_ball = {side: world(initial, toe[side], FOREFOOT_POINTS[0]) for side in "LR"}

    counter = indexes["Balance counter"]
    counter_mesh = clip.asset.model["nodes"][counter]["mesh"]
    counter_primitive = clip.asset.model["meshes"][counter_mesh]["primitives"][0]
    counter_vertices = clip.asset.accessor(counter_primitive["attributes"]["POSITION"])
    counter_indices = [point for point, in clip.asset.accessor(counter_primitive["indices"])]
    counter_faces = [counter_indices[index:index + 3] for index in range(0, len(counter_indices), 3)]
    counter_world = [world(initial, counter, point) for point in counter_vertices]
    deck_y = max(point[1] for point in counter_world)
    deck = [(x, z) for x, y, z in counter_world if deck_y - y < .00001]
    x_limits, z_limits = [(min(axis), max(axis)) for axis in zip(*deck, strict=True)]
    hand = indexes["Palm.L"]
    tips = [point for point in vertices[hand] if inside_deck(world(initial, hand, point), x_limits, z_limits, deck_y)]
    assert len(tips) >= 12, "Light support requires several visible fingertip pads"
    tips_start = [world(initial, hand, point) for point in tips]

    heights, clearances, shifts, flexion, lateral_knee = [], [], [], [], []
    forefoot_floor = forefoot_drift = heel_drift = pivot_gap = hand_drift = pitch = side_lean = knee_tracking = 0
    minimum_contact = float("inf")
    teaching = []
    key_frames = {phase["raise_left"], round(2.40 * SAMPLE_RATE), phase["hold"], phase["replant_right"]}
    for frame, pose in enumerate(poses):
        heel = {side: world(pose, shoe[side], HEEL) for side in "LR"}
        ball = {side: world(pose, toe[side], FOREFOOT_POINTS[0]) for side in "LR"}
        for side in "LR":
            pivot_gap = max(pivot_gap, dist(ball[side], world(pose, shoe[side], REAR_PIVOT)))
        left_mesh = [world(pose, joint, point)[1] for joint in (shoe["L"], toe["L"]) for point in vertices[joint]]
        right_mesh = [world(pose, joint, point)[1] for joint in (shoe["R"], toe["R"]) for point in vertices[joint]]
        assert min(min(left_mesh), min(right_mesh)) > -.0005, "A shoe passes below the floor"
        stance = {index: world(pose, toe["L"], point) for index, point in stance_patch.items()}
        forefoot_floor = max(forefoot_floor, *(abs(point[1]) for point in stance.values()))
        forefoot_drift = max(forefoot_drift, *(dist(point, stance_start[index]) for index, point in stance.items()))
        if frame in key_frames or frame in (0, settled, sample_frames - 1):
            minimum_contact = min(minimum_contact, contact_area(stance, patch_faces))
        heights.append(heel["L"][1])
        clearances.append(min(right_mesh))
        knee = world(pose, indexes["Shin.L"])
        ankle = world(pose, shoe["L"])
        hip = world(pose, indexes["Thigh.L"])
        assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
        torso = world(pose, indexes["Pelvis"])
        neck, head = (world(pose, indexes[name]) for name in ("Neck", "Head"))
        assert angle_between(torso, neck, head) > 168, "Avoid excessive rounding or throwing the head"
        stance_center = (torso[0] + neck[0]) / 2
        shifts.append((stance_center - ball["L"][0], torso[2] - ball["L"][2]))
        pitch = max(pitch, abs(degrees(atan2(neck[2] - torso[2], neck[1] - torso[1]))))
        side_lean = max(side_lean, abs(degrees(atan2(neck[0] - torso[0], neck[1] - torso[1]))))
        if phase["raise_left"] <= frame <= phase["replant_right"]:
            flexion.append(180 - angle_between(hip, knee, ankle))
            lateral_knee.append(knee[0] - ankle[0])
            # The hip moves over the planted shoe. Check the knee against the
            # moving ankle-to-hip line in the frontal plane.
            progress = (knee[1] - ankle[1]) / (hip[1] - ankle[1])
            expected_x = ankle[0] + progress * (hip[0] - ankle[0])
            assert 0 < progress < 1 and min(hip[0], ankle[0]) - .001 <= knee[0] <= max(hip[0], ankle[0]) + .001
            knee_tracking = max(knee_tracking, abs(knee[0] - expected_x))
        if frame <= phase["lift_right"] or frame >= settled:
            heel_drift = max(heel_drift, dist(heel["R"], base_heel["R"]), dist(ball["R"], base_ball["R"]))
        assert pose[counter] == initial[counter], "The balance counter must remain fixed"
        hand_drift = max(hand_drift, *(dist(world(pose, hand, point), start) for point, start in zip(tips, tips_start, strict=True)))
        if frame in key_frames:
            teaching.append((frame, {"stance knee": knee, "stance heel": heel["L"], "stance ball": ball["L"],
                                     "free heel": heel["R"], "free ball": ball["R"], "hips": torso}))

    raised, hold, lower, replant = (phase[name] for name in ("raise_left", "hold", "lower_left", "replant_right"))
    lift = max(heights) - base_heel["L"][1]
    assert .07 < lift < .13, f"Stance heel must visibly rise, measured {lift:.3f} m"
    assert max(map(abs, heights[:raised + 1] + heights[replant:])) < .001, "Stance heel lifts early or bounces during transfer"
    assert_single_peak(heights, raised, hold, True)
    assert_single_peak(heights, lower, replant, False)
    assert max(heights[hold:lower + 1]) - min(heights[hold:lower + 1]) < .001, "Hold the high point without bobbing"
    right_clearance = min(clearances[raised:replant + 1])
    assert right_clearance > .035, f"Free shoe must stay airborne through the raise and lower, measured {right_clearance:.3f} m"
    liftoff = phase["lift_right"]
    assert max(map(abs, clearances[:liftoff + 1] + clearances[settled:])) < .001, "The free shoe moves outside the lift phases"
    assert_single_peak(clearances, liftoff, raised, True)
    assert_single_peak(clearances, replant, phase["reset"], False)
    assert max(clearances[hold:lower + 1]) - min(clearances[hold:lower + 1]) < .001, "The free shoe should stop during the hold"
    assert heel_drift < .001, "The right foot must leave and return to the same floor position"
    assert max(map(abs, clearances[phase["reset"]:])) < .001, "Replant the right foot before transferring weight back"
    assert abs(clearances[-1]) < .001 and abs(heights[-1]) < .001
    assert max(forefoot_floor, forefoot_drift, pivot_gap) < .001, "Stance sole drifts or the shoe pivots away from its ball"
    assert minimum_contact > .0005, "Require a broad, visible stance contact area"
    assert hand_drift < .001, "The counter fingertips should provide stationary support"
    knee_drift = max(lateral_knee) - min(lateral_knee)
    assert knee_tracking < .020 and knee_drift < .010, (knee_tracking, knee_drift)
    assert 2 < min(flexion) <= max(flexion) < 13 and max(flexion) - min(flexion) < 5, (min(flexion), max(flexion))
    assert pitch < 10 and side_lean < 14, (pitch, side_lean)
    assert max(abs(x) for x, _ in shifts[raised:replant + 1]) < .060, "The torso should center near the stance foot"
    assert abs(shifts[hold][1]) < .095, "At peak, the pelvis stays near the stance forefoot in profile"
    assert all(dist(initial[joint][0], pose[joint][0]) < .001 and
               abs(sum(a * b for a, b in zip(initial[joint][1], pose[joint][1], strict=True))) > .99999
               for pose in poses[settled:] for joint in clip.joints), "The last segment must settle into the opening pose"

    sightlines = check_cameras(clip, poses, counter_vertices, counter_faces, teaching)
    blended, skin_metrics = verify_hinge_skin(clip)
    if bounds_output:
        framing = clip.vertices + [(counter, point) for point in counter_vertices]
        bounds = camera_bounds(clip.asset, clip.tracks, framing, indexes, CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": clip.asset.bytes, "sha256": clip.asset.digest, "selectedAction": second["name"],
            "preservedAction": SHARED_ACTIONS[0], "cameraVisibility": sightlines,
            "animationSamples": len(clip.poses), "contactSamples": sample_frames,
            "stanceHeelRiseMm": round(1000 * lift, 3), "minimumFreeShoeClearanceMm": round(1000 * right_clearance, 3),
            "minimumStanceContactAreaMm2": round(1_000_000 * minimum_contact, 3),
            "stanceForefootFloorClearanceMm": round(1000 * forefoot_floor, 3),
            "stanceForefootDriftMm": round(1000 * forefoot_drift, 3), "shoePivotGapMm": round(1000 * pivot_gap, 3),
            "freeFootReplantDriftMm": round(1000 * heel_drift, 3), "kneeLateralDriftMm": round(1000 * knee_drift, 3),
            "kneeFrontalTrackingErrorMm": round(1000 * knee_tracking, 3),
            "kneeFlexionDegrees": [round(n, 2) for n in (min(flexion), max(flexion))],
            "counterFingertipDriftMm": round(1000 * hand_drift, 3),
            "peakPelvisToForefootMm": round(1000 * abs(shifts[hold][1]), 3),
            "peakLateralSupportOffsetMm": round(1000 * max(abs(x) for x, _ in shifts[raised:replant + 1]), 3),
            **skin_metrics}


def inside_deck(point, x_limits, z_limits, deck_height):
    x, y, z = point
    return x_limits[0] <= x <= x_limits[1] and z_limits[0] <= z <= z_limits[1] and -.0001 <= y - deck_height <= .002


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
