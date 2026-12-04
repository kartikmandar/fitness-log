#!/usr/bin/env python3
"""Verify the low supine march, stable hip and foot contacts, and two camera views."""

import argparse
import json
from math import dist
from pathlib import Path

from verify_glute_bridge import SOLE_POINTS
from verify_pushup import (
    angle_between, camera_bounds, combine, contact_clearance, load_repetition, rotate, vertices_by_joint,
)


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/supine-march.glb"
MOTION_ID = "supine-march"
DURATION = 8.0
CAMERAS = {"front": "Front · overhead", "side": "Side · right with foot-end offset"}
LEG = ("Thigh", "Shin", "Shoe", "Toe contact")
PHASE_STARTS = {
    "setup": 0.0, "lift_right": .4, "hold_right": 1.4, "lower_right": 2.4, "switch": 3.6,
    "lift_left": 4.4, "hold_left": 5.4, "lower_left": 6.4, "reset": 7.6,
}


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION)
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    phases = metadata["coach"]
    assert {name: phase["start"] for name, phase in phases.items()} == PHASE_STARTS
    assert all(phase["cue"].strip() for phase in phases.values())

    indexes = clip.indexes
    start = clip.poses[0]
    points = vertices_by_joint(clip.vertices)
    mat = indexes["Exercise mat"]
    mesh_index = clip.asset.model["nodes"][mat]["mesh"]
    primitive = clip.asset.model["meshes"][mesh_index]["primitives"][0]
    mat_vertices = clip.asset.accessor(primitive["attributes"]["POSITION"])
    mat_x, mat_y, mat_z = zip(*mat_vertices)
    assert max(mat_y) == 0 and -.02 < min(mat_y) < -.01, "Expected a thin mat with its upper surface at zero"
    legs = {side: [indexes[f"{name}.{side}"] for name in LEG] for side in "RL"}
    upper_body = set(clip.joints) - set(legs["R"] + legs["L"])
    sole_points = {side: [min(points[joints[-1]], key=lambda p: dist(p, point)) for point in SOLE_POINTS]
                   for side, joints in legs.items()}
    assert all(dist(mesh, expected) < 1e-5 for sole in sole_points.values()
               for mesh, expected in zip(sole, SOLE_POINTS)), "Require actual heel and forefoot vertices"

    def world(pose, joint, local):
        origin, rotation = pose[joint]
        return combine(origin, rotate(rotation, local))

    samples_per_second = 60
    sample_count = round(samples_per_second * DURATION) + 1
    heights = {side: [] for side in "RL"}
    knee_angles = {side: [] for side in "RL"}
    upper_drift = supporting_leg_drift = sole_floor_drift = sole_clearance = knee_lateral_drift = 0
    for frame in range(sample_count):
        time = frame / samples_per_second
        pose = clip.asset.sample(clip.tracks, time)
        assert pose[mat] == start[mat]
        moving = "R" if .4 < time < 3.6 else "L" if 4.4 < time < 7.6 else None
        for joint in upper_body:
            p, q = pose[joint]
            position, rotation = start[joint]
            upper_drift = max(upper_drift, dist(p, position))
            assert abs(sum(a * b for a, b in zip(q, rotation))) > .99999, "Head, pelvis, and arms stay still"

        for side, joints in legs.items():
            hip, knee, ankle = [pose[joint][0] for joint in joints[:3]]
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            knee_lateral_drift = max(knee_lateral_drift, abs(hip[0] - knee[0]), abs(knee[0] - ankle[0]))
            knee_angles[side].append(angle_between(hip, knee, ankle))
            contact = [world(pose, joints[-1], point) for point in sole_points[side]]
            assert all(min(mat_x) < x < max(mat_x) and min(mat_z) < z < max(mat_z) for x, _, z in contact)
            assert abs(contact[0][1] - contact[1][1]) < .001, "Heel and forefoot lift together"
            heights[side].append(min(point[1] for point in contact))
            if moving == side:
                continue
            for joint in joints:
                p, q = pose[joint]
                position, rotation = start[joint]
                supporting_leg_drift = max(supporting_leg_drift, dist(p, position))
                assert abs(sum(a * b for a, b in zip(q, rotation))) > .99999, "The other knee stays still"
            for point, old_sole in zip(contact, sole_points[side], strict=True):
                sole_floor_drift = max(sole_floor_drift, dist(point, world(start, joints[-1], old_sole)))
                sole_clearance = max(sole_clearance, abs(point[1]))

    assert max(upper_drift, supporting_leg_drift, sole_floor_drift, sole_clearance, knee_lateral_drift) < .001
    for side, offsets in (("R", (0.4, 1.4, 2.4, 3.6)), ("L", (4.4, 5.4, 6.4, 7.6))):
        foot_start, hold_start, lower_start, foot_down = (round(time * samples_per_second) for time in offsets)
        series = heights[side]
        assert abs(series[foot_start]) < .001 and abs(series[foot_down]) < .001
        assert .05 < max(series) < .065, "The whole foot lifts a short way"
        assert all(series[i] <= series[i + 1] + 1e-5 for i in range(foot_start, hold_start))
        assert max(series[hold_start:lower_start + 1]) - min(series[hold_start:lower_start + 1]) < 1e-5
        assert all(series[i] >= series[i + 1] - 1e-5 for i in range(lower_start, foot_down))
        assert max(knee_angles[side]) - min(knee_angles[side]) < .1, "The knee stays bent through the hip-driven lift"
    assert abs(max(heights["R"]) - max(heights["L"])) < .001

    overhead, profile = [rotate(start[indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert overhead[1] < -.999 and profile[0] < -.97 and -.09 < profile[1] < -.06 and -.21 < profile[2] < -.18
    _, back_clearance = contact_clearance(clip, ("Spine", "Head"))
    if bounds_output:
        framed_vertices = clip.vertices + [(mat, vertex) for vertex in mat_vertices]
        bounds = camera_bounds(clip.asset, clip.tracks, framed_vertices, indexes, CAMERAS, duration=DURATION)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")

    return {
        "bytes": clip.asset.bytes,
        "sha256": clip.asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": sample_count,
        "holdSecondsPerSide": PHASE_STARTS["lower_right"] - PHASE_STARTS["hold_right"],
        "footLiftHeightMm": {side: round(1000 * max(values), 3) for side, values in heights.items()},
        "supportingFootContactDriftMm": round(1000 * sole_floor_drift, 3),
        "supportingFootFloorClearanceMm": round(1000 * sole_clearance, 3),
        "supportingLegDriftMm": round(1000 * supporting_leg_drift, 3),
        "headAndBackClearanceMm": round(1000 * back_clearance, 3),
        "upperBodyDriftMm": round(1000 * upper_drift, 3),
        "kneeLateralDriftMm": round(1000 * knee_lateral_drift, 3),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
