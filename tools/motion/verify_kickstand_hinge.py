#!/usr/bin/env python3
"""Verify the kickstand hinge's footwear, hip motion, mirrored reps, and stance changes."""

import argparse
import json
from math import atan2, degrees, dist
from pathlib import Path

from verify_hinge import verify_hinge_skin
from verify_pushup import (
    angle_between, camera_bounds, combine, load_repetition, rotate, rotation_rows, vertices_by_joint,
)


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/kickstand-hip-hinge.glb"
MOTION_ID = "kickstand-hip-hinge"
DURATION = 12.0
CAMERAS = {"front": "Front · standing and raised", "side": "Side · right"}
HEEL_VERTEX = (0, -.049, -.107)
REAR_SHOE_PIVOT = (0, .113, -.107)
FOREFOOT_VERTICES = ((0, .065, -.026), (0, .103, -.026))


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip)
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    phases = metadata["coach"]
    expected_order = ("setup_right", "hinge_right", "bottom_right", "stand_right", "step_left",
                      "setup_left", "hinge_left", "bottom_left", "stand_left", "step_right")
    assert tuple(sorted(phases, key=lambda phase: phases[phase]["start"])) == expected_order
    assert all(phase["cue"].strip() for phase in phases.values())

    indexes = clip.indexes
    vertices = vertices_by_joint(clip.vertices)
    half = round(DURATION * 30)
    start = clip.poses[0]

    def nearest(joint, point):
        found = min(vertices[indexes[joint]], key=lambda vertex: dist(point, vertex))
        assert dist(found, point) < 1e-5, f"Expected an actual matching shoe vertex on {joint}"
        return found

    shoe_points = {
        side: (
            nearest(f"Shoe.{side}", HEEL_VERTEX),
            nearest(f"Shoe.{side}", REAR_SHOE_PIVOT),
            *(nearest(f"Toe contact.{side}", point) for point in FOREFOOT_VERTICES),
        )
        for side in "RL"
    }
    patches = {}
    for side in "RL":
        for joint_name, base_z, minimum_y, maximum_y in (
            (f"Shoe.{side}", HEEL_VERTEX[2], -.060, -.040),
            (f"Toe contact.{side}", FOREFOOT_VERTICES[0][2], .064, .104),
        ):
            patch = [point for point in vertices[indexes[joint_name]]
                     if abs(point[2] - base_z) < 1e-5 and minimum_y < point[1] < maximum_y]
            assert min(point[0] for point in patch) < -.015 < .015 < max(point[0] for point in patch), joint_name
            patches[joint_name] = patch

    series = {"R": {}, "L": {}}
    prior_ball = None
    pivot_gap, stance_drift, floor_crossing, knee_lateral = 0, 0, 0, 0
    stance_floor_clearance = 0
    sole_surface_drift, sole_surface_clearance = 0, 0
    sole_surfaces = {}
    raised_rear_heel_floor = float("inf")
    steps = {"R": 0, "L": 0}
    for frame in range(2 * half + 1):
        pose = clip.asset.sample(clip.tracks, frame / 60)
        local = frame % half
        lead = "R" if frame < half or frame == 2 * half else "L"
        rear = "L" if lead == "R" else "R"

        def world(name, point=(0, 0, 0)):
            origin, rotation = pose[indexes[name]]
            return combine(origin, rotate(rotation, point))

        pelvis, neck, head = [world(name) for name in ("Pelvis", "Neck", "Head")]
        across = rotate(pose[indexes["Pelvis"]][1], (1, 0, 0))
        assert across[0] > .99999, "Pelvis should stay level and face forward"
        assert angle_between(pelvis, neck, head) > 179.5, "Head and neck follow the trunk"
        torso_pitch = degrees(atan2(pelvis[2] - neck[2], neck[1] - pelvis[1]))
        for joint, local_vertices in vertices.items():
            origin, q = pose[joint]
            row = rotation_rows(q)[1]
            floor_crossing = max(floor_crossing, -origin[1] - min(row[0]*x + row[1]*y + row[2]*z for x, y, z in local_vertices))

        soles, knees, angles = {}, {}, {}
        for side, (heel_local, rear_pivot, ball_local, toe_local) in shoe_points.items():
            name, forefoot = f"Shoe.{side}", f"Toe contact.{side}"
            heel, ball, toe = world(name, heel_local), world(forefoot, ball_local), world(forefoot, toe_local)
            soles[side] = (heel, ball, toe)
            pivot_gap = max(pivot_gap, dist(ball, world(name, rear_pivot)))
            hip, knee, ankle = [world(f"{joint}.{side}") for joint in ("Thigh", "Shin", "Shoe")]
            knees[side] = knee
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            angles[side] = 180 - angle_between(hip, knee, ankle)
            if prior_ball and abs(ball[2] - prior_ball[side][2]) > .004:
                assert ball[1] > .005, "Pick up the foot as it changes positions"
            if local >= 220:
                steps[side] = max(steps[side], ball[1])

        prior_ball = {side: points[1] for side, points in soles.items()}
        assert min(points[1][1] for points in soles.values()) < .001, "Keep a foot grounded during each step"
        if local <= 219:
            heel, ball, toe = soles[lead]
            assert abs(ball[0] - soles[rear][1][0]) > .22, "The feet belong on separate tracks"
            assert .25 < soles[rear][1][2] - ball[2] < .28, "Expected a short staggered stance"
            stance_floor_clearance = max(stance_floor_clearance, abs(heel[1]), abs(ball[1]), abs(toe[1]),
                                         *(abs(point[1]) for point in soles[rear][1:]))
            raised_rear_heel_floor = min(raised_rear_heel_floor, soles[rear][0][1])
            knee_lateral = max(knee_lateral, abs(knees[lead][0] - ball[0]))
            assert .045 < pelvis[0] * (1 if lead == "R" else -1) < .053
            if 0 not in series[lead]:
                series[lead][0] = (pelvis, torso_pitch, knees[lead], angles[lead], angles[rear], soles)
            original = series[lead][0][5]
            stance_drift = max(stance_drift, *(dist(a, b) for side in "RL"
                                               for a, b in zip(original[side], soles[side], strict=True)))
            for name in (f"Shoe.{lead}", f"Toe contact.{lead}", f"Toe contact.{rear}"):
                contact = [world(name, point) for point in patches[name]]
                first = sole_surfaces.setdefault((lead, name), contact)
                sole_surface_clearance = max(sole_surface_clearance, *(abs(point[1]) for point in contact))
                sole_surface_drift = max(sole_surface_drift, *(dist(a, b) for a, b in zip(contact, first, strict=True)))
            series[lead][local] = (pelvis, torso_pitch, knees[lead], angles[lead], angles[rear], soles)
        else:
            assert torso_pitch < 3, "Switch feet after standing tall"

    retreats, knee_travels, bend_ranges = {}, {}, {}
    for side, frames in series.items():
        beginning, bottom = frames[0], frames[120]
        retreats[side] = bottom[0][2] - beginning[0][2]
        knee_travels[side] = max(abs(pose[2][2] - beginning[2][2]) for pose in frames.values())
        bend_ranges[side] = [round(beginning[3], 2), round(bottom[3], 2)]
        assert .15 < retreats[side] < .19 and 45 < bottom[1] < 51
        assert .020 < beginning[0][1] - bottom[0][1] < .045
        assert 6 < beginning[3] < 16 and 18 < bottom[3] < 30 and bottom[4] < 53
        assert knee_travels[side] < .065 and knee_travels[side] * 2 < retreats[side]
        assert all(frames[i][1] <= frames[i + 1][1] + .001 for i in range(114))
        assert max(frames[i][1] for i in range(114, 139)) - min(frames[i][1] for i in range(114, 139)) < .002
        assert all(frames[i][1] >= frames[i + 1][1] - .001 for i in range(138, 216))

    assert abs(retreats["R"] - retreats["L"]) < .001 and bend_ranges["R"] == bend_ranges["L"]
    assert .07 < raised_rear_heel_floor < .085 and min(steps.values()) > .053
    assert max(pivot_gap, stance_drift, floor_crossing, stance_floor_clearance) < .001
    assert max(sole_surface_clearance, sole_surface_drift) < .001, "Both forefeet and the lead heel must stay planted across their widths"
    assert knee_lateral < .028
    front, side = [rotate(start[indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[2] > .98 and -.18 < front[1] < -.14 and side[0] < -.999, "Expected raised front and true right profile"

    if bounds_output:
        bounds = camera_bounds(clip.asset, clip.tracks, clip.vertices, indexes, CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": clip.asset.bytes,
        "sha256": clip.asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": 2 * half + 1,
        "rearHeelClearanceMm": round(1000 * raised_rear_heel_floor, 3),
        "stanceSurfaceClearanceMm": round(1000 * stance_floor_clearance, 3),
        "stanceDriftMm": round(1000 * stance_drift, 3),
        "shoePivotGapMm": round(1000 * pivot_gap, 3),
        "stanceMeshPatchClearanceMm": round(1000 * sole_surface_clearance, 3),
        "stanceMeshPatchDriftMm": round(1000 * sole_surface_drift, 3),
        "peakStepLiftMm": {side: round(1000 * value, 3) for side, value in steps.items()},
        "peakHipRetreatMm": {side: round(1000 * value, 3) for side, value in retreats.items()},
        "leadKneeTravelMm": {side: round(1000 * value, 3) for side, value in knee_travels.items()},
        "setupAndPeakLeadKneeDegrees": bend_ranges,
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
