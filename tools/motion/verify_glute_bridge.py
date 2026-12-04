#!/usr/bin/env python3
"""Verify the glute bridge's foot and back contacts, alignment, and loop."""

import argparse
import json
from math import dist
from pathlib import Path

from verify_pushup import (
    angle_between, camera_bounds, combine, contact_clearance, load_repetition, rotate, rotation_rows, skin_point,
    vertices_by_joint,
)


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/glute-bridge.glb"
MOTION_ID = "glute-bridge"
DURATION = 5.6
CAMERAS = {"front": "Front · overhead", "side": "Side · right"}
SHOES = ("Toe contact.R", "Toe contact.L")
SOLE_POINTS = ((0, -.097, -.026), (0, .103, -.026))


def verify(path, bounds_output=None, *, motion_id=MOTION_ID, duration=DURATION):
    clip = load_repetition(path, motion_id, duration=duration, smooth_skin=True)
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == motion_id)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    phases = metadata["coach"]
    assert sorted(phases, key=lambda phase: phases[phase]["start"]) == ["setup", "raise", "top", "lower", "reset"]
    assert phases["setup"]["start"] == 0 and phases["reset"]["start"] < duration
    assert all(phase["cue"].strip() for phase in phases.values())
    hold_seconds = phases["lower"]["start"] - phases["top"]["start"]
    assert abs(hold_seconds - 2) < 1e-6

    indexes = clip.indexes
    start = clip.poses[0]
    vertices = vertices_by_joint(clip.vertices)
    torso_index, head_index = indexes["Spine"], indexes["Head"]
    mat = indexes["Exercise mat"]
    primitive, = clip.asset.model["meshes"][clip.asset.model["nodes"][mat]["mesh"]]["primitives"]
    mat_points = clip.asset.accessor(primitive["attributes"]["POSITION"])
    assert max(y for _, y, _ in mat_points) == 0
    blended = [bind for bind in clip.skin if len(bind) > 1]
    for side in "RL":
        for first, last in (("Spine", f"Upper arm.{side}"), ("Pelvis", f"Thigh.{side}"),
                            (f"Thigh.{side}", f"Shin.{side}"), (f"Shin.{side}", f"Shoe.{side}")):
            pair = {indexes[first], indexes[last]}
            assert sum({j for j, _, _ in bind} == pair for bind in blended) >= 30, (first, last)
    feet = {indexes[name]: [min(vertices[indexes[name]], key=lambda p: dist(p, point)) for point in SOLE_POINTS]
            for name in SHOES}
    for points in feet.values():
        assert all(dist(mesh, expected) < 1e-5 for mesh, expected in zip(points, SOLE_POINTS)), "Require both real heel and forefoot vertices"

    hip_heights = []
    hip_angles = []
    foot_clearance, foot_drift = 0, 0
    back_clearance, head_clearance, head_drift = 0, 0, 0
    neck_pitch, knee_drift = 0, 0
    blended_floor = float("inf")

    top, lower, reset = (round(60 * phases[name]["start"]) for name in ("top", "lower", "reset"))
    peak = (top + lower) // 2
    hold_pose = clip.asset.sample(clip.tracks, peak / 60)
    hold_fabric = [skin_point(bind, hold_pose) for bind in blended]
    fabric_drift = 0
    for frame in range(round(60 * duration) + 1):
        pose = clip.asset.sample(clip.tracks, frame / 60)
        assert pose[mat] == start[mat]
        fabric = [skin_point(bind, pose) for bind in blended]
        blended_floor = min(blended_floor, *(point[1] for point in fabric))
        if top <= frame <= lower:
            fabric_drift = max(fabric_drift, *(dist(a, b) for a, b in zip(fabric, hold_fabric, strict=True)))

        def world(name):
            return pose[indexes[name]][0]

        pelvis = world("Pelvis")
        hip_heights.append(pelvis[1])
        assert abs(pelvis[0]) < .001, "Pelvis must stay centered between the legs"
        assert dist(pelvis, start[indexes["Pelvis"]][0]) < .20
        torso_axis = rotate(pose[torso_index][1], (0, 1, 0))
        pelvis_axis = rotate(pose[indexes["Pelvis"]][1], (0, 1, 0))
        assert sum(a * b for a, b in zip(torso_axis, pelvis_axis)) > .99999, "Lower back should not hinge into extension"

        for joint, points in feet.items():
            origin, rotation = pose[joint]
            initial_origin, initial_rotation = start[joint]
            for point in points:
                contact = combine(origin, rotate(rotation, point))
                initial = combine(initial_origin, rotate(initial_rotation, point))
                foot_clearance = max(foot_clearance, abs(contact[1]))
                foot_drift = max(foot_drift, dist(contact, initial))

        for joint in (torso_index, head_index):
            origin, rotation = pose[joint]
            ay = rotation_rows(rotation)[1]
            clearance, axial = min((origin[1] + sum(a * b for a, b in zip(ay, vertex)), vertex[1])
                                   for vertex in vertices[joint])
            if joint == torso_index:
                assert .40 < axial < .59, "Load-bearing torso region must be the upper back"
                back_clearance = max(back_clearance, abs(clearance))
            else:
                head_clearance = max(head_clearance, abs(clearance))
                head_drift = max(head_drift, dist(origin, start[joint][0]))
                assert abs(sum(a * b for a, b in zip(rotation, start[joint][1]))) > .99999

        neck, head = world("Neck"), world("Head")
        neck_pitch = max(neck_pitch, 180 - angle_between(neck, head, combine(head, (0, 0, -.185))))
        assert abs(dist(neck, head) - .125) < .001

        angles = []
        right_knee, left_knee = world("Shin.R"), world("Shin.L")
        assert dist(right_knee[1:], left_knee[1:]) < .001, "Knees rise symmetrically"
        for side in "RL":
            shoulder, hip, knee, ankle = [world(f"{name}.{side}") for name in ("Upper arm", "Thigh", "Shin", "Shoe")]
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            assert abs(dist(hip[1:], shoulder[1:]) - .54) < .001, "Trunk length must stay stable"
            knee_drift = max(knee_drift, abs(knee[0] - ankle[0]), abs(knee[0] - hip[0]))
            angles.append(angle_between(shoulder, hip, knee))
        hip_angles.append(sum(angles) / 2)

    lift = hip_heights[peak] - hip_heights[0]
    assert .14 < lift < .18 and 156 < hip_angles[peak] < 178, "Expected controlled short-range hip extension"
    assert hip_angles[peak] - hip_angles[0] > 15, "The hips should extend during the lift"
    assert all(hip_heights[i] <= hip_heights[i + 1] + 1e-5 for i in range(top))
    assert max(hip_heights[top:lower + 1]) - min(hip_heights[top:lower + 1]) < 1e-5
    assert all(hip_heights[i] >= hip_heights[i + 1] - 1e-5 for i in range(lower, reset))
    assert max(foot_clearance, foot_drift, back_clearance, head_clearance, head_drift, knee_drift) < .001, (
        "Expected grounded shoes, upper back and head, with straight knee tracking"
    )
    assert neck_pitch < 12, "Head must remain settled without excess neck bend"
    front, side = [rotate(start[indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[1] < -.999 and side[0] < -.999, "Expected overhead anatomical front and true right profile"
    contact_clearance(clip, SHOES)
    assert blended_floor > -.001 and fabric_drift < .001

    if bounds_output:
        frame_points = clip.vertices + [(mat, point) for point in mat_points]
        bounds = camera_bounds(clip.asset, clip.tracks, frame_points, indexes, CAMERAS, duration=duration, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": clip.asset.bytes,
        "sha256": clip.asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "durationSeconds": duration,
        "contactSamples": len(hip_heights),
        "holdSeconds": round(hold_seconds, 2),
        "resetHoldSeconds": round(duration - phases["reset"]["start"], 2),
        "weightedVertices": len(blended),
        "weightedFloorClearanceMm": round(1000 * blended_floor, 3),
        "weightedHoldDriftMm": round(1000 * fabric_drift, 3),
        "peakHipRiseMm": round(1000 * lift, 3),
        "heelAndForefootClearanceMm": round(1000 * foot_clearance, 3),
        "heelAndForefootDriftMm": round(1000 * foot_drift, 3),
        "upperBackClearanceMm": round(1000 * back_clearance, 3),
        "headClearanceMm": round(1000 * head_clearance, 3),
        "headDriftMm": round(1000 * head_drift, 3),
        "lateralKneeDriftMm": round(1000 * knee_drift, 3),
        "largestNeckPitchDegrees": round(neck_pitch, 2),
        "startAndPeakHipAnglesDegrees": [round(hip_angles[frame], 2) for frame in (0, peak)],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
