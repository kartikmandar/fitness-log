#!/usr/bin/env python3
"""Verify the alternating slide's actual shoe contacts and bent-knee return."""

import argparse
import json
from math import dist
from pathlib import Path

from verify_pushup import angle_between, camera_bounds, combine, load_repetition, rotate, rotation_rows, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/supine-heel-slide.glb"
MOTION_ID = "supine-heel-slide"
DURATION = 8.0
CAMERAS = {"front": "Overhead", "side": "Side · right"}
SOLE_POINTS = ((0, -.097, -.026), (0, .103, -.026))


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION)
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    phases = metadata["coach"]
    expected_order = ("setup", "slide_right", "turn_right", "return_right", "switch",
                      "slide_left", "turn_left", "return_left", "reset")
    assert tuple(sorted(phases, key=lambda phase: phases[phase]["start"])) == expected_order
    assert all(phase["cue"].strip() for phase in phases.values())

    indexes = clip.indexes
    start = clip.poses[0]
    vertices = vertices_by_joint(clip.vertices)
    mat = indexes["Exercise mat"]
    mesh_index = clip.asset.model["nodes"][mat]["mesh"]
    primitive = clip.asset.model["meshes"][mesh_index]["primitives"][0]
    mat_vertices = clip.asset.accessor(primitive["attributes"]["POSITION"])
    mat_x, mat_y, mat_z = zip(*mat_vertices)
    assert max(mat_y) == 0 and -.02 < min(mat_y) < -.01, "Mat surface must be the test plane"
    legs = {side: {indexes[f"{name}.{side}"] for name in ("Thigh", "Shin", "Shoe", "Toe contact")}
            for side in "RL"}
    upper_body = set(clip.joints) - legs["R"] - legs["L"]
    sole_vertices = {side: tuple(min(vertices[indexes[f"Toe contact.{side}"]], key=lambda v: dist(v, point))
                                 for point in SOLE_POINTS) for side in "RL"}
    assert all(dist(vertex, point) < 1e-5 for sole in sole_vertices.values()
               for vertex, point in zip(sole, SOLE_POINTS, strict=True)), "Require actual heel and forefoot vertices"

    heels = {side: [] for side in "RL"}
    flexion = {side: [] for side in "RL"}
    heel_clearance = planted_clearance = lateral_drift = 0
    upper_drift = inactive_drift = moving_forefoot_lift = upper_back_clearance = 0
    maximum_footprint_z = max(mat_z)
    minimum_footprint_z = min(mat_z)
    for frame in range(round(60 * DURATION) + 1):
        pose = clip.asset.sample(clip.tracks, frame / 60)
        assert pose[mat] == start[mat]
        inactive = "L" if frame < 240 else "R"
        for joint in upper_body | legs[inactive]:
            position, rotation = pose[joint]
            initial, initial_rotation = start[joint]
            assert abs(sum(a * b for a, b in zip(rotation, initial_rotation, strict=True))) > .99999
            if joint in upper_body:
                upper_drift = max(upper_drift, dist(position, initial))
            else:
                inactive_drift = max(inactive_drift, dist(position, initial))
        for joint, mesh in vertices.items():
            origin, rotation = pose[joint]
            vertical = rotation_rows(rotation)[1]
            clearance = origin[1] + min(sum(a * b for a, b in zip(vertical, point, strict=True)) for point in mesh)
            assert clearance > -.003, "Animated avatar crosses the mat plane"
            if joint in (indexes["Spine"], indexes["Head"]):
                upper_back_clearance = max(upper_back_clearance, abs(clearance))
        for side, (heel_vertex, forefoot_vertex) in sole_vertices.items():
            hip, knee, ankle = [pose[indexes[f"{name}.{side}"]][0] for name in ("Thigh", "Shin", "Shoe")]
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            origin, rotation = pose[indexes[f"Toe contact.{side}"]]
            heel = combine(origin, rotate(rotation, heel_vertex))
            forefoot = combine(origin, rotate(rotation, forefoot_vertex))
            assert all(min(mat_x) < point[0] < max(mat_x) and minimum_footprint_z < point[2] < maximum_footprint_z
                       for point in (heel, forefoot)), "Shoe contacts must stay over the mat"
            heel_clearance = max(heel_clearance, abs(heel[1]))
            lateral_drift = max(lateral_drift, *(abs(hip[0] - x) for x in (knee[0], ankle[0], heel[0])))
            heels[side].append(heel[2])
            flexion[side].append(180 - angle_between(hip, knee, ankle))
            if side == inactive or frame in (0, 240, 480):
                planted_clearance = max(planted_clearance, abs(forefoot[1]))
            else:
                moving_forefoot_lift = max(moving_forefoot_lift, forefoot[1])

    assert max(heel_clearance, planted_clearance, lateral_drift, upper_back_clearance) < .001
    assert max(upper_drift, inactive_drift) < .001, "Pelvis, torso, arms, and nonworking leg must stay still"
    assert .04 < moving_forefoot_lift < .06, "Toes rise while the moving heel stays on the mat"
    travel = {}
    knee_angles = {}
    for side, began_at in (("R", 0), ("L", 240)):
        series = heels[side][began_at:began_at + 241]
        knee_start, knee_peak, knee_end = (flexion[side][began_at + offset] for offset in (0, 120, 240))
        assert .17 < series[120] - series[0] < .20, "Heel must move away from the hips"
        assert abs(series[-1] - series[0]) < .001, "Heel must return before the other leg slides"
        assert all(a <= b + 1e-5 for a, b in zip(series[:114], series[1:115]))
        assert max(series[114:139]) - min(series[114:139]) < 1e-5
        assert all(a >= b - 1e-5 for a, b in zip(series[138:216], series[139:217]))
        assert 85 < knee_start < 105 and 50 < knee_peak < 70 and abs(knee_start - knee_end) < .02
        travel[side] = round(1000 * (series[120] - series[0]), 3)
        knee_angles[side] = [round(knee_start, 2), round(knee_peak, 2), round(knee_end, 2)]
    assert abs(travel["R"] - travel["L"]) < 1

    overhead, profile = [rotate(start[indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert overhead[1] < -.999 and profile[0] < -.999, "Use a true overhead and true right profile"
    if bounds_output:
        framed_vertices = clip.vertices + [(mat, point) for point in mat_vertices]
        bounds = camera_bounds(clip.asset, clip.tracks, framed_vertices, indexes, CAMERAS, duration=DURATION)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")

    return {
        "bytes": clip.asset.bytes,
        "sha256": clip.asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": len(heels["R"]),
        "heelTravelMm": travel,
        "heelClearanceMm": round(1000 * heel_clearance, 3),
        "movingForefootLiftMm": round(1000 * moving_forefoot_lift, 3),
        "plantedForefootClearanceMm": round(1000 * planted_clearance, 3),
        "pelvisAndUpperBodyDriftMm": round(1000 * upper_drift, 3),
        "inactiveLegDriftMm": round(1000 * inactive_drift, 3),
        "kneeAlignmentDriftMm": round(1000 * lateral_drift, 3),
        "startPeakAndReturnKneeFlexionDegrees": knee_angles,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
