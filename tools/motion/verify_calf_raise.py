#!/usr/bin/env python3
"""Verify the double-leg calf raise's forefoot pivot, balance, and loop."""

import argparse
from hashlib import sha256
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_hinge import verify_hinge_skin
from verify_pushup import Asset, angle_between, camera_bounds, combine, contact_clearance, load_repetition, rotate, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/double-leg-calf-raise.glb"
MOTION_ID = "double-leg-calf-raise"
DOUBLE_ACTION = "Two-leg calf raise · controlled lift"
SINGLE_ACTION = "Single-leg calf raise · left stance"
SHARED_ACTIONS = (DOUBLE_ACTION, SINGLE_ACTION)
CAMERAS = {"front": "Front · standing", "side": "Side · right"}
FOREFOOT_JOINTS = ("Toe contact.R", "Toe contact.L")
HEEL = (0, -.049, -.107)
REAR_PIVOT = (0, .113, -.107)
FOREFOOT_POINTS = ((0, .065, -.026), (0, .103, -.026))
ORIGINAL_BIN_LENGTH = 204_016
ORIGINAL_BIN_SHA = "a543b7f468419944ec9fe9943558a25aaf9e4fdd1e82802ddb4ed26a8e200dc2"
ORIGINAL_MODEL_SHA = "6d0b7410110069c23e5b379cf63e41e5082073221de416b4e1d61606a106bae5"


def verify_shared_asset(asset):
    # Reconstruct the original glTF document by removing the appended action
    # and its resources. The first demonstration must play against exactly
    # the geometry, camera matrices and animation data it shipped with.
    model = asset.model
    original_model = dict(model)
    for key, count in (("accessors", 54), ("bufferViews", 54), ("nodes", 24),
                       ("cameras", 3), ("animations", 1)):
        original_model[key] = model[key][:count]
    original_model["scenes"] = [dict(scene, nodes=[index for index in scene["nodes"] if index < 24])
                                for scene in model["scenes"]]
    original_model["buffers"] = [dict(buffer, byteLength=ORIGINAL_BIN_LENGTH) for buffer in model["buffers"]]
    canonical = json.dumps(original_model, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    assert sha256(canonical).hexdigest() == ORIGINAL_MODEL_SHA, "The original two-leg rig, action or camera metadata changed"
    assert sha256(asset.binary[:ORIGINAL_BIN_LENGTH]).hexdigest() == ORIGINAL_BIN_SHA, "Original two-leg vertex or animation data changed"


def verify(path, bounds_output=None):
    asset = Asset(path)
    if len(asset.model["animations"]) == 1:
        clip = load_repetition(path, MOTION_ID, smooth_skin=True)
    else:
        verify_shared_asset(asset)
        clip = load_repetition(path, MOTION_ID, smooth_skin=True, camera_count=6,
                               animation_name=DOUBLE_ACTION, expected_animations=SHARED_ACTIONS)
    blended, skin_metrics = verify_hinge_skin(clip)
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    phases = metadata["coach"]
    assert sorted(phases, key=lambda phase: phases[phase]["start"]) == ["setup", "raise", "top", "lower", "reset"]
    assert phases["setup"]["start"] == 0 and phases["reset"]["start"] < 4
    assert all(phase["cue"].strip() for phase in phases.values())

    indexes = clip.indexes
    start = clip.poses[0]
    vertices = vertices_by_joint(clip.vertices)
    counter = indexes["Balance counter"]
    counter_mesh = clip.asset.model["nodes"][counter]["mesh"]
    counter_primitive = clip.asset.model["meshes"][counter_mesh]["primitives"][0]
    counter_vertices = clip.asset.accessor(counter_primitive["attributes"]["POSITION"])
    counter_y = [point[1] for point in counter_vertices]
    counter_top = max(counter_y)
    assert min(counter_y) == 0 and .9 < counter_top < 1.1
    deck = [(x, z) for x, y, z in counter_vertices if abs(y - counter_top) < 1e-5]
    x_limits, z_limits = [(min(axis), max(axis)) for axis in zip(*deck, strict=True)]

    def nearest(joint, point):
        found = min(vertices[indexes[joint]], key=lambda vertex: dist(point, vertex))
        assert dist(found, point) < 1e-5, f"Require real shoe surface vertex at {point} on {joint}"
        return found

    reference = {
        side: (
            nearest(f"Shoe.{side}", HEEL),
            nearest(f"Shoe.{side}", REAR_PIVOT),
            *(nearest(f"Toe contact.{side}", point) for point in FOREFOOT_POINTS)
        )
        for side in "RL"
    }
    forefeet = {}
    for name in FOREFOOT_JOINTS:
        patch = [point for point in vertices[indexes[name]]
                 if abs(point[2] - FOREFOOT_POINTS[0][2]) < 1e-5 and .064 < point[1] < .104]
        assert min(point[0] for point in patch) < -.015 < .015 < max(point[0] for point in patch)
        forefeet[name] = patch

    heel_heights = []
    knee_angles = []
    shoe_pitches = []
    foot_clearance, foot_drift, pivot_gap = 0, 0, 0
    shoulder_tilt, torso_pitch, knee_drift = 0, 0, 0
    hand_clearance, hand_drift = 0, 0
    fingertip_span = float("inf")
    forefoot_patch_drift, forefoot_patch_gap = 0, 0
    support_distances = []

    for frame in range(241):
        pose = clip.asset.sample(clip.tracks, frame / 60)

        def world(name, local=(0, 0, 0), active_pose=pose):
            position, rotation = active_pose[indexes[name]]
            return combine(position, rotate(rotation, local))

        pelvis, neck, head = [world(name) for name in ("Pelvis", "Neck", "Head")]
        torso_pitch = max(torso_pitch, abs(degrees(atan2(pelvis[2] - neck[2], neck[1] - pelvis[1]))))
        assert abs(pelvis[0]) < .001 and angle_between(pelvis, neck, head) > 179.5, "Torso and head must stay centered"
        assert abs(dist(pelvis, neck) - .575) < .001
        shoulder_tilt = max(shoulder_tilt, abs(world("Upper arm.R")[1] - world("Upper arm.L")[1]))

        hands = [world("Palm.L", point) for point in vertices[indexes["Palm.L"]]]
        over_counter = [(x, y, z) for x, y, z in hands if x_limits[0] <= x <= x_limits[1]
                        and z_limits[0] <= z <= z_limits[1]]
        assert over_counter, "Left hand should reach the balance counter"
        lowest = min(y for _, y, _ in over_counter)
        assert lowest >= counter_top - .0001, "Fingertips must not penetrate the counter"
        hand_clearance = max(hand_clearance, abs(lowest - counter_top))
        pads = [(x, z) for x, y, z in over_counter if y - counter_top < .002]
        assert len(pads) >= 12, "Use several fingertip pads for light support"
        span = max(hypot(a - x, b - z) for a, b in pads for x, z in pads)
        fingertip_span = min(fingertip_span, span)
        hand_drift = max(hand_drift, dist(world("Palm.L"), world("Palm.L", active_pose=start)))
        assert pose[counter] == start[counter], "The balance counter must stay fixed"

        heights = []
        angles = []
        pitches = []
        forefoot_depths = []
        for side, (heel_local, rear_pivot, ball_local, toe_local) in reference.items():
            shoe_name, forefoot_name = f"Shoe.{side}", f"Toe contact.{side}"
            heel = world(shoe_name, heel_local)
            ball, toe = world(forefoot_name, ball_local), world(forefoot_name, toe_local)
            heights.append(heel[1])
            forefoot_depths.append(ball[2])
            foot_clearance = max(foot_clearance, abs(ball[1]), abs(toe[1]))
            foot_drift = max(foot_drift, dist(ball, world(forefoot_name, ball_local, start)),
                             dist(toe, world(forefoot_name, toe_local, start)))
            pivot_gap = max(pivot_gap, dist(ball, world(shoe_name, rear_pivot)))
            hip, knee, ankle = [world(f"{name}.{side}") for name in ("Thigh", "Shin", "Shoe")]
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            knee_drift = max(knee_drift, abs(knee[0] - ankle[0]), abs(knee[0] - hip[0]))
            angles.append(180 - angle_between(hip, knee, ankle))
            axis = rotate(pose[indexes[shoe_name]][1], (0, 1, 0))
            pitches.append(abs(degrees(atan2(axis[1], axis[2] * -1))))
        assert abs(heights[0] - heights[1]) < .0005, "Both heels should rise to the same height"
        for name, patch in forefeet.items():
            for point in patch:
                contact = world(name, point)
                forefoot_patch_gap = max(forefoot_patch_gap, abs(contact[1]))
                forefoot_patch_drift = max(forefoot_patch_drift, dist(contact, world(name, point, start)))
        heel_heights.append(sum(heights) / 2)
        knee_angles.extend(angles)
        shoe_pitches.extend(pitches)
        support_distances.append(abs(pelvis[2] - sum(forefoot_depths) / 2))

    lift = heel_heights[120] - heel_heights[0]
    assert abs(heel_heights[0]) < .001 and abs(heel_heights[240]) < .001
    assert .07 < lift < .11 and 30 < max(shoe_pitches) < 36
    assert all(a <= b + 1e-5 for a, b in zip(heel_heights[:114], heel_heights[1:115]))
    assert max(heel_heights[114:139]) - min(heel_heights[114:139]) < 1e-5
    assert all(a >= b - 1e-5 for a, b in zip(heel_heights[138:216], heel_heights[139:217]))
    assert max(foot_clearance, foot_drift, pivot_gap, knee_drift, shoulder_tilt) < .001
    assert max(hand_clearance, hand_drift) < .003, "Left fingertips should stay lightly supported"
    assert fingertip_span > .04 and max(forefoot_patch_gap, forefoot_patch_drift) < .001
    assert torso_pitch < 2 and support_distances[120] < .025, "Peak weight stays near the forefeet with an upright torso"
    assert 4 < min(knee_angles) <= max(knee_angles) < 8 and max(knee_angles) - min(knee_angles) < .5

    front, side = [rotate(start[indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[2] > .999 and side[0] < -.999, "Expected true front and right-facing profile"
    contact_clearance(clip, FOREFOOT_JOINTS)
    if bounds_output:
        framed_vertices = clip.vertices + [(counter, point) for point in counter_vertices]
        bounds = camera_bounds(clip.asset, clip.tracks, framed_vertices, indexes, CAMERAS, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": clip.asset.bytes,
        "sha256": clip.asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": len(heel_heights),
        "heelRiseMm": round(1000 * lift, 3),
        "forefootFloorClearanceMm": round(1000 * foot_clearance, 3),
        "forefootDriftMm": round(1000 * foot_drift, 3),
        "shoePivotGapMm": round(1000 * pivot_gap, 3),
        "counterHandClearanceMm": round(1000 * hand_clearance, 3),
        "counterHandDriftMm": round(1000 * hand_drift, 3),
        "counterFingertipSpanMm": round(1000 * fingertip_span, 3),
        "forefootMeshPatchGapMm": round(1000 * forefoot_patch_gap, 3),
        "forefootMeshPatchDriftMm": round(1000 * forefoot_patch_drift, 3),
        "kneeLateralDriftMm": round(1000 * knee_drift, 3),
        "kneeFlexionDegrees": [round(n, 2) for n in (min(knee_angles), max(knee_angles))],
        "maximumTorsoPitchDegrees": round(torso_pitch, 2),
        "peakPelvisToForefootMm": round(1000 * support_distances[120], 3),
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
