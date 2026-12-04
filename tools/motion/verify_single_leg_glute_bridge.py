#!/usr/bin/env python3
"""Verify the placed foot, upper-back support and moving hips in the exported GLB."""

import argparse
from itertools import pairwise
import json
from math import asin, degrees, dist
from pathlib import Path

from verify_dumbbell_bench_press import world
from verify_dumbbell_floor_press import area_near_floor, support_faces
from verify_incline_push_up import footprint
from verify_negative_pull_up import skinned_points
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, combine, load_repetition, rotate
from verify_quad_set import mesh_data


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/single-leg-glute-bridge.glb"
MOTION_ID = "oedb-1740"
DURATION = 6.0
FRAME_RATE = 60
CONTACT_RATE = 2 * FRAME_RATE
PHASES = {"setup": 0.0, "raise": .65, "hold": 2.2, "lower": 3.65}
SETTLED = 5.3
CAMERAS = {"front": "Front · overhead", "side": "Side · right", "extra": "Three-quarter · right"}


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True, frame_rate=FRAME_RATE)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())

    mat = mesh_data(clip, "Exercise mat")
    mat_points = [world(start, mat.index, point) for point in mat.positions]
    floor = max(point[1] for point in mat_points)
    assert abs(floor) < .00001
    (left, right), (near, far) = footprint(mat_points)
    contact_region = (((0, 1, 0), .001), ((1, 0, 0), right), ((-1, 0, 0), -left),
                      ((0, 0, 1), far), ((0, 0, -1), -near))

    faces = mesh_faces(clip)
    regions = {
        "sole": {ids["Shoe.R"], ids["Toe contact.R"]},
        "freeShoe": {ids["Shoe.L"], ids["Toe contact.L"]},
        "upperBack": {ids["Spine"]},
        "head": {ids["Head"]},
    }
    surfaces = {
        name: {idx for idx, bind in enumerate(clip.skin)
               if any(joint in joints and weight >= .5 and (name != "upperBack" or point[1] >= .39)
                      for joint, point, weight in bind)}
        for name, joints in regions.items()
    }
    assert all(surfaces.values())
    sole_faces, back_faces, head_faces = (support_faces(faces, surfaces[name])
                                        for name in ("sole", "upperBack", "head"))
    neutral_points = skinned_points(clip.skin, start)
    sole_division = world(start, ids["Shoe.R"])[2] + .035
    sole_regions = {
        "heel": (*contact_region, ((0, 0, 1), sole_division)),
        "forefoot": (*contact_region, ((0, 0, -1), -sole_division)),
    }
    sole_areas = {name: area_near_floor(neutral_points, sole_faces, region) for name, region in sole_regions.items()}
    planted = {idx for idx in surfaces["sole"] if abs(neutral_points[idx][1] - floor) < .001}
    assert min(sole_areas.values()) > .0012, "Find separate heel and forefoot support patches on the mat"
    assert any(neutral_points[idx][2] < sole_division for idx in planted)
    assert any(neutral_points[idx][2] > sole_division for idx in planted)

    frame_count = round(CONTACT_RATE * DURATION) + 1
    setup_end, hold_start, lower_start = (round(CONTACT_RATE * PHASES[name]) for name in ("raise", "hold", "lower"))
    settled = round(CONTACT_RATE * SETTLED)
    peak_points = skinned_points(clip.skin, asset.sample(clip.tracks, PHASES["hold"]))
    hip_heights, support_hip_angles, support_knee_angles = [], [], []
    floor_clearance = floating_clearance = back_area = head_area = float("inf")
    sole_drift = head_drift = knee_drift = pelvis_tilt = thigh_divergence = longest_length_error = 0.0
    hold_drift = settled_drift = 0.0
    free_knee_angle = 180.0
    for frame in range(frame_count):
        # Include the midpoints between keys where hierarchical interpolation is visible.
        pose = asset.sample(clip.tracks, frame / CONTACT_RATE)
        assert pose[mat.index] == start[mat.index]
        points = skinned_points(clip.skin, pose)
        floor_clearance = min(floor_clearance, *(point[1] - floor for point in points))
        floating_clearance = min(floating_clearance, *(points[idx][1] - floor for idx in surfaces["freeShoe"]))
        sole_drift = max(sole_drift, *(dist(points[idx], neutral_points[idx]) for idx in planted))
        head_drift = max(head_drift, *(dist(points[idx], neutral_points[idx]) for idx in surfaces["head"]))
        back_area = min(back_area, area_near_floor(points, back_faces, contact_region))
        head_area = min(head_area, area_near_floor(points, head_faces, contact_region))
        if hold_start <= frame <= lower_start:
            hold_drift = max(hold_drift, *(dist(a, b) for a, b in zip(points, peak_points, strict=True)))
        if frame <= setup_end or frame >= settled:
            settled_drift = max(settled_drift, *(dist(a, b) for a, b in zip(points, neutral_points, strict=True)))

        pelvis, pelvic_rotation = pose[ids["Pelvis"]]
        hips_across = rotate(pelvic_rotation, (1, 0, 0))
        spine_axis = rotate(pose[ids["Spine"]][1], (0, 1, 0))
        pelvis_axis = rotate(pelvic_rotation, (0, 1, 0))
        assert abs(pelvis[0]) < .003 and abs(hips_across[2]) < .015, f"Pelvis shifted sideways or turned at frame {frame}"
        assert sum(a * b for a, b in zip(spine_axis, pelvis_axis)) > .9999, f"Back hinged at frame {frame}"
        pelvis_tilt = max(pelvis_tilt, abs(hips_across[1]))
        hip_heights.append(pelvis[1])

        right_shoulder, right_hip, right_knee, right_ankle = (world(pose, ids[f"{name}.R"])
                                                             for name in ("Upper arm", "Thigh", "Shin", "Shoe"))
        left_hip, left_knee, left_ankle = (world(pose, ids[f"{name}.L"]) for name in ("Thigh", "Shin", "Shoe"))
        support_hip_angles.append(angle_between(right_shoulder, right_hip, right_knee))
        support_knee_angles.append(angle_between(right_hip, right_knee, right_ankle))
        knee_drift = max(knee_drift, abs(right_knee[0] - right_ankle[0]), abs(right_knee[0] - right_hip[0]))
        free_knee_angle = min(free_knee_angle, angle_between(left_hip, left_knee, left_ankle))
        free_thigh = tuple(a - b for a, b in zip(left_knee, left_hip))
        thigh_divergence = max(thigh_divergence, angle_between(right_knee, right_hip, combine(right_hip, free_thigh)))
        for hip, knee, ankle in ((right_hip, right_knee, right_ankle), (left_hip, left_knee, left_ankle)):
            longest_length_error = max(longest_length_error, abs(dist(hip, knee) - .395), abs(dist(knee, ankle) - .365))

    assert floor_clearance > -.001, f"Skin passed through the mat by {-floor_clearance * 1000:.2f} mm"
    assert sole_drift < .001 and back_area > .00015 and head_area > .00015, (sole_drift, back_area, head_area)
    assert head_drift < .001, "Keep the head resting in place"
    assert floating_clearance > .30 and pelvis_tilt < .015, (floating_clearance, pelvis_tilt)
    assert hold_drift < .001 and settled_drift < .001
    assert knee_drift < .003 and longest_length_error < .001, (knee_drift, longest_length_error)
    assert free_knee_angle > 170 and thigh_divergence < 5, (free_knee_angle, thigh_divergence)
    assert 65 < min(support_knee_angles) <= max(support_knee_angles) < 130
    lift = hip_heights[hold_start] - hip_heights[0]
    assert .12 < lift < .23 and 153 < support_hip_angles[hold_start] < 179, (lift, support_hip_angles[hold_start])
    assert support_hip_angles[hold_start] - support_hip_angles[0] > 15
    assert all(second >= first - .00001 for first, second in pairwise(hip_heights[setup_end:hold_start + 1]))
    assert all(second <= first + .00001 for first, second in pairwise(hip_heights[lower_start:settled + 1]))

    front, side, diagonal = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[1] < -.999 and side[0] < -.999, "Use overhead Front and a true right Side"
    assert diagonal[0] < -.35 and diagonal[1] < -.35 and abs(diagonal[2]) > .12, "Show the shoe and back from a raised oblique angle"
    blended = [bind for bind in clip.skin if len(bind) > 1]
    assert len(blended) > 700, "Keep the continuous joint clothing"
    if bounds_output:
        bounds = camera_bounds(asset, clip.tracks, clip.vertices + [(mat.index, point) for point in mat.positions],
                               ids, CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": asset.bytes, "sha256": asset.digest, "durationSeconds": DURATION,
        "animationSamples": len(clip.poses), "contactSamples": frame_count, "weightedVertices": len(blended),
        "plantedSolePatchesMm2": {name: round(area * 1_000_000, 1) for name, area in sole_areas.items()},
        "plantedFootMaximumDriftMm": round(1000 * sole_drift, 3),
        "minimumUpperBackContactMm2": round(back_area * 1_000_000, 1),
        "minimumHeadContactMm2": round(head_area * 1_000_000, 1),
        "maximumHeadDriftMm": round(1000 * head_drift, 3),
        "minimumFloatingShoeHeightMm": round(1000 * floating_clearance, 3),
        "minimumSkinClearanceMm": round(1000 * floor_clearance, 3),
        "largestPelvisSideTiltDegrees": round(degrees(asin(pelvis_tilt)), 3),
        "largestThighDivergenceDegrees": round(thigh_divergence, 2), "minimumFreeKneeDegrees": round(free_knee_angle, 2),
        "peakHipRiseMm": round(1000 * lift, 2),
        "startAndPeakSupportHipDegrees": [round(support_hip_angles[frame], 2) for frame in (0, hold_start)],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
