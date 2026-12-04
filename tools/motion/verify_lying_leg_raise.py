#!/usr/bin/env python3
"""Verify the exported floor Lying Leg Raise and its mat contacts."""

import argparse
from itertools import pairwise
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_dumbbell_goblet_squat import clip_polygon, support_area
from verify_hollow_body_hold import lumbar_patch, projected_region
from verify_machine_chest_press import oriented_angle
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point, vertices_by_joint
from verify_reverse_crunch import fixture_geometry, lowest_point, mm


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/lying-leg-raise.glb"
MOTION_ID = "lying-leg-raise"
DURATION, FPS, SAMPLE_RATE = 4.85, 60, 120
PHASES = {"setup": 0, "raise": .42, "hold": 1.80, "lower": 2.35, "reset": 4.42}
CAMERAS = {"front": "Front · foot end", "side": "Side · right and elevated", "extra": "Overhead · centered"}
BODY = ("Pelvis", "Spine", "Neck", "Head")
ARM = ("Upper arm", "Forearm", "Palm")
LEG = ("Thigh", "Shin", "Shoe", "Toe contact")
SIDES = ("R", "L")


def area_near_surface(points, faces, footprint, floor, *, gap=.008):
    """Measure actual skinned triangles projecting onto a support patch on the mat."""
    xmin, xmax, zmin, zmax = footprint
    outline = (((-1, 0, 0), -xmin), ((1, 0, 0), xmax), ((0, 0, -1), -zmin), ((0, 0, 1), zmax))
    surface = (((0, 1, 0), floor + gap),)
    overlap = []
    for face in faces:
        triangle = tuple(points[index] for index in face)
        if min(point[1] for point in triangle) > floor + gap:
            continue
        clipped = clip_polygon(triangle, outline)
        if clipped and support_area(clipped) > 1e-10:
            overlap.append(clipped)
    assert overlap, "Actual support triangles are required over the mat"
    minimum = min(point[1] - floor for polygon in overlap for point in polygon)
    return minimum, sum(support_area(clip_polygon(polygon, surface)) for polygon in overlap)


def supported_patches(clip, start, floor, footprint, headward):
    """Measure lumbar, upper back, pelvis, head and both hands from rendered vertices."""
    ids = clip.indexes
    faces = mesh_faces(clip)
    pelvis = start[ids["Pelvis"]][0]
    shoulder = sum(start[ids[f"Upper arm.{side}"]][0][2] for side in SIDES) / 2
    xmin, xmax, zmin, zmax = footprint

    def patch(names, bounds):
        skin, triangles = projected_region(clip, faces, {ids[name] for name in names})
        points = {index: skin_point(bind, start) for index, bind in skin.items()}
        return area_near_surface(points, triangles, bounds, floor)

    lumbar_skin, lumbar_faces = projected_region(clip, faces, {ids[name] for name in ("Pelvis", "Spine")})
    assert len(lumbar_faces) >= 70
    lumbar_points = {index: skin_point(bind, start) for index, bind in lumbar_skin.items()}
    gap, area, width, length = lumbar_patch(lumbar_points, lumbar_faces, pelvis, headward, floor)
    assert -.003 < gap < .004 and area > .00025 and width > .04 and length > .025, (gap, area, width, length)

    regions = {
        "lumbar": (gap, area),
        "upperBack": patch(("Spine", "Upper arm.R", "Upper arm.L"),
                           (max(-.14, xmin), min(.14, xmax), max(zmin, shoulder - .16), min(zmax, shoulder + .12))),
        "pelvis": patch(("Pelvis", "Spine"),
                        (max(-.16, xmin), min(.16, xmax), max(zmin, pelvis[2] - .095), min(zmax, pelvis[2] + .095))),
        "head": patch(("Head", "Neck"), footprint),
    }
    for side in SIDES:
        palm = start[ids[f"Palm.{side}"]][0]
        hip = start[ids[f"Thigh.{side}"]][0]
        assert abs(palm[0]) > abs(hip[0]) + .055 and zmin < palm[2] < zmax, "Hands stay beside the hips"
        regions[f"palm{side}"] = patch((f"Palm.{side}",), footprint)
    for part, (clearance, area) in regions.items():
        assert -.003 < clearance < .006 and area > .00007, (part, mm(clearance), round(area * 1e6, 2))
    return regions


def verify_motion_path(values, phases, label, *, tolerance=.0025, reverse_tolerance=.0006):
    start, hold, lower, reset = (phases[phase] for phase in ("raise", "hold", "lower", "reset"))
    assert max(abs(value - values[0]) for value in (*values[:start + 1], *values[reset:])) < tolerance, label
    assert max(abs(value - values[hold]) for value in values[hold:lower + 1]) < tolerance, label
    ascent = [b - a for a, b in pairwise(values[start:hold + 1])]
    descent = [a - b for a, b in pairwise(values[lower:reset + 1])]
    assert min(*ascent, *descent) > -reverse_tolerance, (label, min(ascent), min(descent))
    assert max(ascent) < max(values) * .035 and max(descent) < max(ascent) * .96, (label, max(ascent), max(descent))
    midpoints = ((start + hold) // 2, (lower + reset) // 2)
    for midpoint in midpoints:
        progress = (values[midpoint] - values[0]) / (values[hold] - values[0])
        assert .1 < progress < .94, (label, progress)


def verify_poses(clip, poses, mat_index, floor, footprint, headward):
    ids = clip.indexes
    start = poses[0]
    fixed = (*BODY, *(f"{name}.{side}" for name in ARM for side in SIDES))
    legs = {side: tuple(ids[f"{name}.{side}"] for name in LEG) for side in SIDES}
    rigid = vertices_by_joint(clip.vertices)
    weighted = [bind for bind in clip.skin if len(bind) > 1]
    assert len(weighted) > 450, "Require continuous blended fabric at the hip and knee joints"
    all_shoes = {side: [bind for bind in clip.skin if all(joint in legs[side][2:] for joint, _, _ in bind)]
                 for side in SIDES}
    heels = {side: [point for point in rigid[joints[2]] if point[1] < .032] for side, joints in legs.items()}
    assert min(map(len, heels.values())) > 20, "The exercise needs actual rendered heel geometry"
    leg_lengths = {side: [dist(start[a][0], start[b][0]) for a, b in pairwise(joints[:3])] for side, joints in legs.items()}
    lateral_start = {joint: start[joint][0][0] for joints in legs.values() for joint in joints}
    height, pitch, bend, heel_clearance, shoe_clearance = ({side: [] for side in SIDES} for _ in range(5))
    phases = {name: round(seconds * SAMPLE_RATE) for name, seconds in PHASES.items()}
    max_drift = max_turn = max_pivot_error = max_mirror_error = 0
    min_clearance = min_shoe_separation = float("inf")
    xmin, xmax, zmin, zmax = footprint
    for pose in poses:
        assert pose[mat_index] == start[mat_index], "The floor mat must stay still"
        for name in fixed:
            joint = ids[name]
            max_drift = max(max_drift, dist(pose[joint][0], start[joint][0]))
            max_turn = max(max_turn, oriented_angle(pose[joint][1], start[joint][1]))
        min_clearance = min(min_clearance, *(lowest_point(pose, joint, points) - floor for joint, points in rigid.items()),
                            *(skin_point(bind, pose)[1] - floor for bind in weighted))
        inside_shoe_distance = []
        for side, joints in legs.items():
            hip, knee, ankle, forefoot = (pose[joint][0] for joint in joints)
            max_pivot_error = max(max_pivot_error, dist(hip, start[joints[0]][0]))
            assert all(abs(current - expected) < .001 for current, expected in
                       zip((dist(hip, knee), dist(knee, ankle)), leg_lengths[side], strict=True)), "Legs keep their segment lengths"
            assert all(abs(pose[joint][0][0] - lateral_start[joint]) < .001 for joint in joints), "Legs follow fixed sagittal arcs"
            assert .035 < abs(forefoot[0]) < .10, "Keep the shoes close together without crossing"
            assert all(xmin < x < xmax and zmin < z < zmax for x, _, z in (hip, knee, ankle, forefoot))
            height[side].append(ankle[1] - floor)
            pitch[side].append(degrees(atan2(knee[1] - hip[1], headward * (hip[2] - knee[2]))))
            bend[side].append(180 - angle_between(hip, knee, ankle))
            heel_clearance[side].append(lowest_point(pose, joints[2], heels[side]) - floor)
            shoe_vertices = [skin_point(bind, pose) for bind in all_shoes[side]]
            shoe_clearance[side].append(min(point[1] for point in shoe_vertices) - floor)
            inside_shoe_distance.append(min(point[0] if hip[0] > 0 else -point[0] for point in shoe_vertices))
        min_shoe_separation = min(min_shoe_separation, sum(inside_shoe_distance))
        for joint_r, joint_l in zip(legs["R"], legs["L"], strict=True):
            right, left = pose[joint_r][0], pose[joint_l][0]
            max_mirror_error = max(max_mirror_error, dist(right, (-left[0], left[1], left[2])))

    assert max_drift < .001 and max_turn < .25 and max_pivot_error < .001, (max_drift, max_turn, max_pivot_error)
    assert min_clearance > -.003 and max_mirror_error < .0015, (min_clearance, max_mirror_error)
    assert -.0008 < min_shoe_separation < .09, "The rendered shoes stay close without intersecting"
    for side in SIDES:
        peak = phases["hold"]
        hip, knee, ankle = [poses[peak][index][0] for index in legs[side][:3]]
        assert 68 < pitch[side][peak] <= 97 and pitch[side][peak] - pitch[side][0] > 58, (side, pitch[side][0], pitch[side][peak])
        assert hypot(ankle[0] - hip[0], ankle[2] - hip[2]) < .23 and ankle[1] - hip[1] > .65, (hip, knee, ankle)
        assert .75 < min(bend[side]) <= max(bend[side]) < 22 and max(bend[side]) - min(bend[side]) < 3, (side, min(bend[side]), max(bend[side]))
        assert .008 < min(shoe_clearance[side]) and .015 < heel_clearance[side][0] < .16, (
            side, mm(min(shoe_clearance[side])), mm(heel_clearance[side][0])
        )
        assert height[side][peak] - height[side][0] > .52
        verify_motion_path(height[side], phases, side)
        verify_motion_path(pitch[side], phases, side, tolerance=.12, reverse_tolerance=.02)

    return {
        "maximumUpperBodyDriftMm": mm(max_drift), "maximumUpperBodyRotationDegrees": round(max_turn, 4),
        "maximumHipPivotDriftMm": mm(max_pivot_error), "maximumBilateralAsymmetryMm": mm(max_mirror_error),
        "minimumAvatarMatClearanceMm": mm(min_clearance), "weightedVertices": len(weighted),
        "minimumShoeSeparationMm": mm(min_shoe_separation),
        "minimumShoeClearanceMm": {side: mm(min(values)) for side, values in shoe_clearance.items()},
        "loweredHeelClearanceMm": {side: mm(values[0]) for side, values in heel_clearance.items()},
        "ankleTravelMm": {side: mm(max(values) - values[0]) for side, values in height.items()},
        "peakThighAngleDegrees": {side: round(max(values), 2) for side, values in pitch.items()},
        "kneeFlexionRangeDegrees": {side: [round(min(values), 3), round(max(values), 3)] for side, values in bend.items()},
    }, weighted


def verify_views(clip, start, headward):
    ids = clip.indexes
    assert {node["name"] for node in clip.asset.model["nodes"] if "camera" in node} == set(CAMERAS.values())
    directions = {view: rotate(start[ids[name]][1], (0, 0, -1)) for view, name in CAMERAS.items()}
    assert headward * directions["front"][2] > .55, directions
    assert directions["side"][0] < -.88, directions
    assert directions["extra"][1] < -.99, directions
    assert all(not any(node == ids[name] for node, _ in clip.tracks) for name in CAMERAS.values())


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True, frame_rate=FPS)
    metadata = next(node["extras"] for node in clip.asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    mat_index, mat_vertices, floor, footprint = fixture_geometry(clip)
    total = round(DURATION * SAMPLE_RATE) + 1
    poses = [clip.asset.sample(clip.tracks, frame / SAMPLE_RATE) for frame in range(total)]
    start = poses[0]
    headward = 1 if start[clip.indexes["Head"]][0][2] > start[clip.indexes["Pelvis"]][0][2] else -1
    # Measure the actual grounded surfaces at phase boundaries and verify the whole-cycle drift below.
    contacts = [supported_patches(clip, clip.asset.sample(clip.tracks, seconds), floor, footprint, headward)
                for seconds in PHASES.values()]
    motion, weighted = verify_poses(clip, poses, mat_index, floor, footprint, headward)
    verify_views(clip, start, headward)
    if bounds_output:
        vertices = clip.vertices + [(mat_index, point) for point in mat_vertices]
        bounds = camera_bounds(clip.asset, clip.tracks, vertices, clip.indexes, CAMERAS, duration=DURATION, weighted=weighted)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": clip.asset.bytes, "sha256": clip.asset.digest, "animationSamples": len(clip.poses),
            "contactSamples": total, "holdSeconds": round(PHASES["lower"] - PHASES["hold"], 2),
            "maximumMatSupportGapMm": {region: mm(max(contact[region][0] for contact in contacts))
                                       for region in contacts[0]},
            "matSupportAreaMm2": {region: round(1e6 * min(contact[region][1] for contact in contacts), 1)
                                  for region in contacts[0]}, **motion}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
