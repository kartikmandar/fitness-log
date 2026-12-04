#!/usr/bin/env python3
"""Verify the arms-down dead bug's mat contacts, tabletop knees, and alternation."""

import argparse
import json
from math import dist
from pathlib import Path

from verify_hinge import verify_hinge_skin
from verify_pushup import (
    angle_between, camera_bounds, combine, contact_clearance, load_repetition, rotate, rotation_rows,
    vertices_by_joint,
)


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/arms-down-dead-bug.glb"
MOTION_ID = "arms-down-dead-bug"
DURATION = 8.0
CAMERAS = {"front": "Front · overhead", "side": "Side · right and elevated"}
SUPPORT = ("Head", "Spine", "Pelvis", "Palm.R", "Palm.L")
HEEL_POINT = (0, -.129, -.016)


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip)
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    phases = metadata["coach"]
    expected_order = ("setup", "lower_right", "hover_right", "return_right", "switch",
                      "lower_left", "hover_left", "return_left", "reset")
    assert tuple(sorted(phases, key=lambda phase: phases[phase]["start"])) == expected_order
    assert all(phase["cue"].strip() for phase in phases.values())

    indexes = clip.indexes
    start = clip.poses[0]
    all_vertices = vertices_by_joint(clip.vertices)
    mat = indexes["Exercise mat"]
    mesh_index = clip.asset.model["nodes"][mat]["mesh"]
    primitive = clip.asset.model["meshes"][mesh_index]["primitives"][0]
    mat_vertices = clip.asset.accessor(primitive["attributes"]["POSITION"])
    mat_x, mat_y, mat_z = zip(*mat_vertices)
    assert max(mat_y) == 0 and -.02 < min(mat_y) < -.01, "Expected a thin mat with its upper surface at zero"
    leg_indexes = {side: {indexes[f"{name}.{side}"] for name in ("Thigh", "Shin", "Shoe", "Toe contact")}
                   for side in "RL"}
    upper_body = set(clip.joints) - leg_indexes["R"] - leg_indexes["L"]
    heel_vertices = {side: min(all_vertices[indexes[f"Toe contact.{side}"]], key=lambda p: dist(p, HEEL_POINT))
                     for side in "RL"}
    assert all(dist(vertex, HEEL_POINT) < 1e-5 for vertex in heel_vertices.values()), "Require actual rear sole mesh vertices"

    heels = {side: [] for side in "RL"}
    knee_angles = []
    upper_drift, inactive_drift, knee_splay = 0, 0, 0
    skin_contacts = {name: 0 for name in SUPPORT}
    for frame in range(481):
        pose = clip.asset.sample(clip.tracks, frame / 60)

        def world(name, local=(0, 0, 0)):
            origin, rotation = pose[indexes[name]]
            return combine(origin, rotate(rotation, local))

        assert pose[mat] == start[mat]
        inactive = "L" if frame < 240 else "R"
        for joint in upper_body | leg_indexes[inactive]:
            p, q = pose[joint]
            position, rotation = start[joint]
            drift = dist(p, position)
            assert abs(sum(a * b for a, b in zip(q, rotation))) > .99999, "Torso, arms, and nonworking leg stay still"
            if joint in upper_body:
                upper_drift = max(upper_drift, drift)
            else:
                inactive_drift = max(inactive_drift, drift)

        for name in SUPPORT:
            joint = indexes[name]
            origin, rotation = pose[joint]
            ay = rotation_rows(rotation)[1]
            sole = min(origin[1] + sum(a * b for a, b in zip(ay, vertex)) for vertex in all_vertices[joint])
            skin_contacts[name] = max(skin_contacts[name], abs(sole))

        for side, heel_local in heel_vertices.items():
            hip, knee, ankle = [world(f"{name}.{side}") for name in ("Thigh", "Shin", "Shoe")]
            heel = world(f"Toe contact.{side}", heel_local)
            heels[side].append(heel[1])
            assert min(mat_x) < heel[0] < max(mat_x) and min(mat_z) < heel[2] < max(mat_z), "The heel hovers over the mat"
            joint = indexes[f"Toe contact.{side}"]
            q = pose[joint][1]
            closest = pose[joint][0][1] + min(rotate(q, point)[1] for point in all_vertices[joint])
            assert abs(closest - heel[1]) < .001, "Heel is the lowest part of the shoe"
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            knee_splay = max(knee_splay, abs(hip[0] - knee[0]), abs(knee[0] - ankle[0]))
            knee_angles.append(angle_between(hip, knee, ankle))
            if frame in (0, 240, 480):
                assert abs(hip[2] - knee[2]) < .001 and abs(knee[1] - ankle[1]) < .001

    assert max(upper_drift, inactive_drift, knee_splay, *skin_contacts.values()) < .001
    assert min(knee_angles) > 89.8 and max(knee_angles) < 90.2
    for side, first in (("R", 0), ("L", 240)):
        series = heels[side][first:first + 241]
        assert .015 < min(series) < .045 and .30 < series[0] - min(series) < .41, "Expected a controlled heel hover"
        assert abs(series[0] - series[-1]) < .001
        assert all(a >= b - 1e-5 for a, b in zip(series[:114], series[1:115]))
        assert max(series[114:139]) - min(series[114:139]) < 1e-5
        assert all(a <= b + 1e-5 for a, b in zip(series[138:216], series[139:217]))
    assert abs(min(heels["R"]) - min(heels["L"])) < .001

    front, side = [rotate(start[indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[1] < -.999 and side[0] < -.985 and -.17 < side[1] < -.11, "Show overhead alignment and elevated heel clearance"
    contact_clearance(clip, SUPPORT)
    if bounds_output:
        framed_vertices = clip.vertices + [(mat, point) for point in mat_vertices]
        bounds = camera_bounds(clip.asset, clip.tracks, framed_vertices, indexes, CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")

    return {
        "bytes": clip.asset.bytes,
        "sha256": clip.asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": len(heels["R"]),
        "heelHoverMm": {side: round(1000 * min(values), 3) for side, values in heels.items()},
        "heelTravelMm": {side: round(1000 * (values[0] - min(values)), 3) for side, values in heels.items()},
        "maximumTorsoAndArmsDriftMm": round(1000 * upper_drift, 3),
        "maximumInactiveLegDriftMm": round(1000 * inactive_drift, 3),
        "maximumKneeLateralDriftMm": round(1000 * knee_splay, 3),
        "maximumMatContactClearanceMm": round(1000 * max(skin_contacts.values()), 3),
        "kneeAngleRangeDegrees": [round(n, 2) for n in (min(knee_angles), max(knee_angles))],
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
