#!/usr/bin/env python3
"""Check the exported negative pull-up from step-supported setup to a long-arm hang."""

import argparse
import gzip
from itertools import pairwise
import json
from math import dist, hypot
from pathlib import Path

from verify_dumbbell_bench_press import world
from verify_incline_push_up import footprint, pad_clearance, support_patch
from verify_pull_up import BAR, FRAME, GRIP_REACH, GRIP_X, mesh_faces, triangle_axis_distance, verify_wrap
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, rotation_rows, vertices_by_joint
from verify_quad_set import mesh_data


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/negative-pull-up.glb"
MOTION_ID = "fitnesslog-negative-pull-up"
DURATION = 6.0
PHASES = {"setup": 0, "release": .70, "lower": 1.82, "hang": 5.0}
CAMERAS = {"front": "Front · step and overhand grip", "side": "Side · step and descent"}
STEP = "Stable start platform"
FORM_REFERENCE = "https://www.acefitness.org/resources/pros/expert-articles/6467/fast-and-efficient-upper-body-training/"


def skinned_points(bindings, pose):
    # Apply each joint's rotation once per frame, then verify the exported
    # weighted surface rather than only testing the skeleton.
    transforms = {joint: (origin, rotation_rows(rotation)) for joint, (origin, rotation) in pose.items()}
    points = []
    for binds in bindings:
        x = y = z = 0.0
        for joint, (a, b, c), weight in binds:
            (px, py, pz), ((xx, xy, xz), (yx, yy, yz), (zx, zy, zz)) = transforms[joint]
            x += weight * (px + xx * a + xy * b + xz * c)
            y += weight * (py + yx * a + yy * b + yz * c)
            z += weight * (pz + zx * a + zy * b + zz * c)
        points.append((x, y, z))
    return points


def closest_bar_face(points, faces, bar):
    # Compute accurate triangle-to-axis distances only in a narrow region
    # around the shaft. A triangle can enter that region between its vertices.
    projection = [(y - bar[1], z - bar[2]) for _, y, z in points]
    closest = .025
    for a, b, c in faces:
        first, second, third = projection[a], projection[b], projection[c]
        if min(first[0], second[0], third[0]) > closest or max(first[0], second[0], third[0]) < -closest:
            continue
        if min(first[1], second[1], third[1]) > closest or max(first[1], second[1], third[1]) < -closest:
            continue
        closest = min(closest, triangle_axis_distance((first, second, third)))
    return closest


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=19, smooth_skin=True, closed_cycle=False)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    metadata = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert metadata["form_reference"] == FORM_REFERENCE
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    release, lower, hang = (round(60 * PHASES[phase]) for phase in ("release", "lower", "hang"))

    step = mesh_data(clip, STEP)
    station = mesh_data(clip, FRAME)
    step_points = [world(start, step.index, point) for point in step.positions]
    heights = sorted({round(point[1], 6) for point in step_points})
    top = heights[-1]
    top_area = footprint([point for point in step_points if abs(point[1] - top) < .00001])
    assert heights[0] == 0 and abs(top - 1.113) < .001
    assert min(stop - begin for begin, stop in top_area) > .40, "Show the entire broad upper tread"
    base = footprint([point for point in step_points if abs(point[1]) < .001])
    assert all(outer_left <= left < right <= outer_right
               for (outer_left, outer_right), (left, right) in zip(base, top_area, strict=True))
    treads = {footprint([point for point in step_points if abs(point[1] - height) < .00001]): height
              for height in heights}
    visible_treads = sorted(height for area, height in treads.items() if area[1][0] < top_area[1][0] and height > .1)
    assert len(visible_treads) == 3 and all(.25 < right - left < .31
                                           for left, right in pairwise([0, *visible_treads, top])), \
        "Show three lower stairs with evenly spaced rises"

    points_by_joint = vertices_by_joint(clip.vertices)
    shaft_points = points_by_joint[ids[BAR]]
    radius = max(hypot(y, z) for _, y, z in shaft_points)
    assert abs(radius - .016) < .0001
    faces = mesh_faces(clip)
    shaft_vertices = {index for index, binds in enumerate(clip.skin) if binds[0][0] == ids[BAR]}
    body_faces = [face for face in faces if not shaft_vertices.issuperset(face)]
    body_vertices = set(range(len(clip.skin))) - shaft_vertices
    fixed = dict(enumerate(skinned_points(clip.skin, start)))
    sole_indices = {index for index, binds in enumerate(clip.skin)
                    if any(joint in (ids["Toe contact.R"], ids["Toe contact.L"]) for joint, _, _ in binds)}
    sole_areas, planted = {}, set()
    for side in "RL":
        area, contact = support_patch(clip, faces, fixed, ids[f"Toe contact.{side}"], top, top_area)
        assert area > .0015 and len(contact) >= 3, f"The {side} shoe needs a real supported patch"
        sole_areas[side] = round(area * 1e6, 1)
        planted.update(contact)
    wrapped = sum(verify_wrap(points_by_joint[ids[f"Palm.{side}"]], side, radius) for side in "RL")
    arm_ids = {side: [ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm")] for side in "RL"}
    leg_ids = {side: [ids[f"{name}.{side}"] for name in ("Thigh", "Shin", "Shoe")] for side in "RL"}
    setup_hips = start[ids["Pelvis"]][0]
    pelvis, shoulders, elbows = [], [], []
    max_grip_drift = max_grip_gap = max_step_drift = 0
    bar_gap = step_gap = floor_gap = shoe_edge_gap = float("inf")

    for frame in range(round(60 * DURATION) + 1):
        pose = asset.sample(clip.tracks, frame / 60)
        assert pose[step.index] == start[step.index] and pose[station.index] == start[station.index]
        assert pose[ids[BAR]] == start[ids[BAR]], "The shaft must remain fixed"
        bar = pose[ids[BAR]][0]
        points = skinned_points(clip.skin, pose)
        bar_gap = min(bar_gap, closest_bar_face(points, body_faces, bar) - radius)
        assert bar_gap > 0, f"An avatar triangle crossed the shaft at frame {frame}"
        near, far = min(points[index][2] for index in body_vertices), max(points[index][2] for index in body_vertices)
        for area, height in treads.items():
            if near <= area[1][1] and far >= area[1][0]:
                step_gap = pad_clearance(points, body_faces, area, height, step_gap)
        assert step_gap > -.00002, f"The avatar entered a tread at frame {frame}"
        floor_gap = min(floor_gap, *(points[index][1] for index in body_vertices))
        if frame <= release:
            max_step_drift = max(max_step_drift, *(dist(points[index], fixed[index]) for index in planted))
        if frame >= lower:
            clearance = min(points[index][2] for index in sole_indices) - top_area[1][1]
            if frame == lower:
                assert clearance > .025, "Clear the upper tread before lowering the body"
            shoe_edge_gap = min(shoe_edge_gap, clearance)
            assert shoe_edge_gap > .010, f"The hanging shoes returned toward the tread at frame {frame}"

        hips = pose[ids["Pelvis"]][0]
        pelvis.append(hips[1])
        assert hypot(hips[0] - setup_hips[0], hips[2] - setup_hips[2]) < .030, "Keep the torso from swinging"
        head, neck = (pose[ids[name]][0] for name in ("Head", "Neck"))
        assert angle_between(hips, neck, head) > 178, "Keep the neck in line with the body"
        if frame == 0:
            chin_gap = min(world(pose, ids["Head"], point)[1] for point in points_by_joint[ids["Head"]]) - bar[1] - radius
            assert .010 < chin_gap < .070, "The chin starts visibly above the bar"

        angles, elevations = [], []
        for side, sign in (("R", 1), ("L", -1)):
            upper, lower_arm, palm = arm_ids[side]
            shoulder, elbow, wrist = (pose[joint][0] for joint in (upper, lower_arm, palm))
            anchor = (bar[0] + sign * GRIP_X, bar[1], bar[2])
            max_grip_drift = max(max_grip_drift, dist(world(pose, palm, (0, GRIP_REACH, 0)), anchor))
            contact = points_by_joint[palm]
            nearest = min(hypot(y - bar[1], z - bar[2]) for _, y, z in (world(pose, palm, point) for point in contact))
            max_grip_gap = max(max_grip_gap, nearest - radius)
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .270) < .001
            hip, knee, ankle = (pose[joint][0] for joint in leg_ids[side])
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            if frame >= lower:
                assert 168 < angle_between(hip, knee, ankle) < 174, "Keep the legs quiet during the descent"
            angles.append(angle_between(shoulder, elbow, wrist))
            elevations.append(shoulder[1])
        assert abs(angles[0] - angles[1]) < .10
        elbows.append(sum(angles) / 2)
        shoulders.append(sum(elevations) / 2)

    assert floor_gap > .10 and max_step_drift < .001
    assert max_grip_drift < .001 and max_grip_gap < .0015
    assert 32 < elbows[0] < 58 and elbows[-1] > 170
    assert all(a <= b + .12 for a, b in pairwise(elbows[lower:hang + 1]))
    for heights in (pelvis, shoulders):
        assert max(heights[:lower + 1]) - min(heights[:lower + 1]) < .001
        assert all(b <= a + .00002 for a, b in pairwise(heights[lower:hang + 1]))
        assert max(heights[hang:]) - min(heights[hang:]) < .001
        assert .52 < heights[0] - heights[-1] < .65, "Finish without an animated ascent before the loop cut"

    front, side = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert abs(front[0]) < .02 and front[2] > .94 and side[0] < -.94
    frames = clip.vertices + [(prop.index, point) for prop in (station, step) for point in prop.positions]
    weighted = [bind for bind in clip.skin if len(bind) > 1]
    camera = camera_bounds(asset, clip.tracks, frames, ids, CAMERAS, duration=DURATION, weighted=weighted)
    assert max(abs(value) for extent in camera.values() for value in extent.values()) < 1.60
    if bounds_output:
        bounds_output.write_text(json.dumps(camera, indent=2) + "\n")
    compressed = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed < 150 * 1024
    return {"bytes": asset.bytes, "gzipBytes": compressed, "sha256": asset.digest,
            "contactSamples": len(pelvis), "cameraBounds": camera, "wrappedContactVertices": wrapped,
            "platformHeightMm": round(1000 * top, 1), "shoeSupportAreasMm2": sole_areas,
            "maxShoeSupportDriftMm": round(1000 * max_step_drift, 3),
            "minimumStepClearanceMm": round(1000 * step_gap, 3),
            "minimumHangingShoeEdgeClearanceMm": round(1000 * shoe_edge_gap, 3),
            "minimumShaftClearanceMm": round(1000 * bar_gap, 3), "maxGripDriftMm": round(1000 * max_grip_drift, 3),
            "maxGripGapMm": round(1000 * max_grip_gap, 3), "hipDropMm": round(1000 * (pelvis[0] - pelvis[-1]), 3),
            "shoulderDropMm": round(1000 * (shoulders[0] - shoulders[-1]), 3),
            "startAndFinishElbowDegrees": [round(elbows[0], 2), round(elbows[-1], 2)],
            "minimumFloorClearanceMm": round(1000 * floor_gap, 3), "chinClearanceAtSetupMm": round(1000 * chin_gap, 3)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
