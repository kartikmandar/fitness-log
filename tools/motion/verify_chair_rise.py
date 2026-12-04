#!/usr/bin/env python3
"""Verify planted feet, real seat contact, and neutral alignment in the chair rise."""

import argparse
import json
from math import atan2, degrees, dist
from pathlib import Path

from verify_bodyweight_squat import sole_patch_areas
from verify_hinge import verify_hinge_skin
from verify_pushup import (
    angle_between, camera_bounds, combine, contact_clearance, load_repetition, rotate, skin_point, vertices_by_joint,
)


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/chair-sit-to-stand.glb"
MOTION_ID = "chair-sit-to-stand"
DURATION = 6.0
CAMERAS = {"front": "Front · standing", "side": "Side · right"}
SHOES = ("Toe contact.R", "Toe contact.L")
SOLE_POINTS = ((0, -.097, -.026), (0, .103, -.026))


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True)
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    phases = metadata["coach"]
    assert sorted(phases, key=lambda phase: phases[phase]["start"]) == ["setup", "transfer", "rise", "stand", "lower", "reseat"]
    assert phases["setup"]["start"] == 0 and phases["reseat"]["start"] < DURATION
    assert all(phase["cue"].strip() for phase in phases.values())
    fabric_reference = (phases["rise"]["start"] + phases["stand"]["start"]) / 2
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=fabric_reference)

    indexes = clip.indexes
    start = clip.poses[0]
    vertices = vertices_by_joint(clip.vertices)
    chair = indexes["Stable armless chair"]
    chair_mesh = clip.asset.model["nodes"][chair]["mesh"]
    chair_primitive = clip.asset.model["meshes"][chair_mesh]["primitives"][0]
    chair_vertices = clip.asset.accessor(chair_primitive["attributes"]["POSITION"])
    assert min(y for _, y, _ in chair_vertices) == 0, "Chair legs must reach the floor"
    top = .455
    seat = [(x, z) for x, y, z in chair_vertices if abs(y - top) < .00001]
    min_x, max_x = min(x for x, _ in seat), max(x for x, _ in seat)
    min_z, max_z = min(z for _, z in seat), max(z for _, z in seat)
    assert .50 < max_x - min_x < .60 and .42 < max_z - min_z < .50, "Expected stable seat geometry"

    feet = {indexes[name]: [min(vertices[indexes[name]], key=lambda p: dist(p, point)) for point in SOLE_POINTS]
            for name in SHOES}
    for points in feet.values():
        assert all(dist(mesh, expected) < 1e-5 for mesh, expected in zip(points, SOLE_POINTS)), "Require real heel and forefoot vertices"
    sole_areas = {name: [round(area * 1_000_000, 1) for area in sole_patch_areas(clip, start, indexes[name])]
                  for name in SHOES}
    near_seat = {indexes[name] for name in ("Pelvis", "Thigh.R", "Thigh.L", "Shin.R", "Shin.L", "Palm.R", "Palm.L")}
    weighted_seat = [bind for bind in blended if any(joint in near_seat for joint, _, _ in bind)]

    sample_rate = 60
    pose_count = round(sample_rate * DURATION) + 1
    transfers = round(sample_rate * phases["rise"]["start"]) - 1
    lower_from = round(sample_rate * phases["lower"]["start"])
    reseat = round(sample_rate * phases["reseat"]["start"])
    foot_clearance, foot_drift, knee_drift = 0, 0, 0
    seated_clearance, seat_penetration = 0, 0
    least_push_off_clearance = float("inf")
    hips, pitches, bends = [], [], []

    for frame in range(pose_count):
        pose = clip.asset.sample(clip.tracks, frame / sample_rate)

        def world(name):
            return pose[indexes[name]][0]

        assert pose[chair] == start[chair], "The chair must stay fixed"
        pelvis, neck, head = [world(name) for name in ("Pelvis", "Neck", "Head")]
        hips.append(pelvis)
        pitches.append(degrees(atan2(pelvis[2] - neck[2], neck[1] - pelvis[1])))
        assert abs(pelvis[0]) < .001 and angle_between(pelvis, neck, head) > 179.5, "Maintain a neutral head and centered torso"
        pelvis_axis = rotate(pose[indexes["Pelvis"]][1], (0, 1, 0))
        torso_axis = rotate(pose[indexes["Spine"]][1], (0, 1, 0))
        assert sum(a * b for a, b in zip(pelvis_axis, torso_axis, strict=True)) > .99999, "Lean from the hips without rounding the torso"

        for joint, points in feet.items():
            origin, rotation = pose[joint]
            initial_origin, initial_rotation = start[joint]
            for point in points:
                contact = combine(origin, rotate(rotation, point))
                initial = combine(initial_origin, rotate(initial_rotation, point))
                foot_clearance = max(foot_clearance, abs(contact[1]))
                foot_drift = max(foot_drift, dist(contact, initial))

        # Test the rendered avatar against the entire footprint of the seat,
        # including the flexed thigh surfaces at the front edge.
        seated_surfaces = {}
        for name in ("Pelvis", "Thigh.R", "Thigh.L", "Shin.R", "Shin.L", "Palm.R", "Palm.L"):
            joint = indexes[name]
            origin, rotation = pose[joint]
            locations = (combine(origin, rotate(rotation, mesh)) for mesh in vertices[joint])
            seated_surfaces[name] = min((y for x, y, z in locations if min_x <= x <= max_x and min_z <= z <= max_z),
                                        default=float("inf"))
        weighted_points = (skin_point(bind, pose) for bind in weighted_seat)
        seated_surfaces["Weighted garment"] = min((y for x, y, z in weighted_points if min_x <= x <= max_x and min_z <= z <= max_z),
                                                 default=float("inf"))
        seat_penetration = max(seat_penetration, top - min(seated_surfaces.values()))
        if frame <= transfers or frame >= reseat:
            seated_clearance = max(seated_clearance, abs(seated_surfaces["Pelvis"] - top))
        if transfers <= frame <= transfers + 15 or reseat - 15 <= frame <= reseat:
            least_push_off_clearance = min(least_push_off_clearance, *(seated_surfaces[f"Palm.{side}"] - top for side in "RL"))

        assert dist(world("Shin.R")[1:], world("Shin.L")[1:]) < .001, "Knees move symmetrically"
        left, right = world("Upper arm.L"), world("Upper arm.R")
        assert abs(left[1] - right[1]) < .001, "Shoulders stay level"
        if frame == transfers:
            assert abs(right[2] - world("Shoe.R")[2]) < .055, "Shoulders should reach the feet before leaving the seat"
        angles = []
        for side in "RL":
            hip, knee, ankle = [world(f"{name}.{side}") for name in ("Thigh", "Shin", "Shoe")]
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            knee_drift = max(knee_drift, abs(knee[0] - hip[0]), abs(knee[0] - ankle[0]))
            angles.append(180 - angle_between(hip, knee, ankle))
        bends.append(sum(angles) / 2)

    lift = hips[lower_from][1] - hips[0][1]
    assert .25 < lift < .33 and .30 < hips[0][2] - hips[lower_from][2] < .40
    assert 73 < bends[0] < 88 and 4 < bends[lower_from] < 10, "Expected a seated bend and a tall, unlocked finish"
    assert pitches[transfers] - pitches[0] > 28 and pitches[lower_from] < 2
    assert all(a[1] <= b[1] + .0002 for a, b in zip(hips[transfers:lower_from], hips[transfers + 1:lower_from + 1]))
    assert all(a[1] >= b[1] - .0002 for a, b in zip(hips[lower_from:reseat], hips[lower_from + 1:reseat + 1]))
    assert max(foot_clearance, foot_drift, knee_drift, seated_clearance, seat_penetration) < .001
    assert least_push_off_clearance > .075, "Keep hands clear of the seat during transfer"

    front, side = [rotate(start[indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[2] > .999 and side[0] < -.999, "Expected true front and right-facing profile"
    contact_clearance(clip, SHOES)

    if bounds_output:
        framed_vertices = clip.vertices + [(chair, point) for point in chair_vertices]
        bounds = camera_bounds(clip.asset, clip.tracks, framed_vertices, indexes, CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": clip.asset.bytes,
        "sha256": clip.asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": pose_count,
        "peakHipRiseMm": round(1000 * lift, 3),
        "footFloorClearanceMm": round(1000 * foot_clearance, 3),
        "footDriftMm": round(1000 * foot_drift, 3),
        "heelAndForefootContactAreasMm2": sole_areas,
        "seatContactClearanceMm": round(1000 * seated_clearance, 3),
        "maximumSeatPenetrationMm": round(1000 * seat_penetration, 3),
        "kneeLateralDriftMm": round(1000 * knee_drift, 3),
        "setupAndStandingKneeFlexionDegrees": [round(bends[frame], 2) for frame in (0, lower_from)],
        "peakTransferTorsoPitchDegrees": round(pitches[transfers], 2),
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
