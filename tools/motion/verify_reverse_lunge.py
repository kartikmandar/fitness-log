#!/usr/bin/env python3
"""Verify the exported reverse lunge's foot contacts, knee paths, and camera framing.

Technique references:
https://www.acefitness.org/resources/pros/expert-articles/5818/5-lunge-variations-you-need-to-try/
https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/1102.yaml
"""

import argparse
import gzip
import json
from math import atan2, degrees, dist
from pathlib import Path

from verify_high_bar_back_squat import visible_depth
from verify_negative_pull_up import skinned_points
from verify_pull_up import mesh_faces
from verify_pushup import (
    angle_between,
    camera_bounds,
    combine,
    load_repetition,
    rotate,
    rotation_rows,
    skin_point,
    vertices_by_joint,
)
from verify_side_lunge import difference, dot

DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/reverse-lunge.glb"
MOTION_ID = "oedb-1102"
CAMERAS = {"front": "Front · standing and raised", "side": "Side · right", "extra": "Three-quarter · right"}
SAMPLE_RATE = 60
HALF = 5.0
DURATION = 2 * HALF
PHASE_OFFSETS = {
    "setup": 0.0, "step": .30, "lower": 1.30, "bottom": 2.20,
    "rise": 2.50, "return": 3.35, "reset": 4.55,
}


def landmark_vertices(clip, points, pose, lead):
    """Select nonduplicate cloth and shoe surfaces around the coaching landmarks."""
    rear = "L" if lead == "R" else "R"
    targets = (
        ("leadKnee", lead, "Shin", ("Thigh", "Shin"), .105),
        ("rearKnee", rear, "Shin", ("Thigh", "Shin"), .105),
        ("leadHeel", lead, "Shoe", ("Shoe", "Toe contact"), .145),
        ("rearForefoot", rear, "Toe contact", ("Shoe", "Toe contact"), .118),
    )
    regions = {}
    for label, limb, node, joints, radius in targets:
        center = pose[clip.indexes[f"{node}.{limb}"]][0]
        bones = {clip.indexes[f"{name}.{limb}"] for name in joints}
        distinct = {}
        for index, (point, bind) in enumerate(zip(points, clip.skin, strict=True)):
            if not any(joint in bones and weight > .5 for joint, _, weight in bind) or dist(point, center) >= radius:
                continue
            if label == "leadHeel" and not (.003 < point[1] < .058 and point[2] > center[2] + .030):
                continue
            if label == "rearForefoot" and not (.003 < point[1] < .058 and point[2] < center[2] + .030):
                continue
            distinct[tuple(round(value, 6) for value in point)] = index
        assert len(distinct) >= 22, (label, "Require a substantial rendered region", len(distinct))
        regions[label] = tuple(distinct.values())
    return regions


def verify_sightlines(clip, cameras):
    """Ray-test the real skin at both left and right held bottom positions."""
    faces = mesh_faces(clip)
    result = {key: {} for key in cameras}
    for lead, start in (("R", 0), ("L", HALF)):
        bottom, rise = (start + PHASE_OFFSETS[key] for key in ("bottom", "rise"))
        for seconds in (bottom + .05, (bottom + rise) / 2, rise - .05):
            pose = clip.asset.sample(clip.tracks, seconds)
            points = skinned_points(clip.skin, pose)
            landmarks = landmark_vertices(clip, points, pose, lead)
            for key, (position, axes) in cameras.items():
                projected = [tuple(dot(axis, difference(point, position)) for axis in axes) for point in points]
                triangles = [tuple(projected[index] for index in face) for face in faces]
                witnesses = result[key].setdefault(lead, {})
                for name, candidates in landmarks.items():
                    nearest = sorted(candidates, key=lambda index: projected[index][2], reverse=True)[:22]
                    visible = sum(visible_depth(projected[index], triangles) for index in nearest)
                    witnesses[name] = min(witnesses.get(name, 22), visible)

    for lead in ("R", "L"):
        assert result["front"][lead]["leadKnee"] >= 16, (lead, "Front shows the lead knee", result["front"][lead])
        for key, minima in (("side", (16, 16, 12, 12)), ("extra", (14, 14, 9, 8))):
            for name, minimum in zip(("leadKnee", "rearKnee", "leadHeel", "rearForefoot"), minima, strict=True):
                count = result[key][lead][name]
                assert count >= minimum, (key, lead, name, count, "Keep the real supports and knee positions visible")
    return result


def verify_cameras(clip, blended):
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    assert {node["name"] for node in asset.model["nodes"] if "camera" in node} == set(CAMERAS.values())
    views, lenses = {}, {}
    for key, name in CAMERAS.items():
        index = ids[name]
        assert not any(node == index for node, _ in clip.tracks), "Exercise viewing angles stay fixed during motion"
        center, rotation = start[index]
        axes = tuple(rotate(rotation, axis) for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
        views[key] = center, axes
        lens = asset.model["cameras"][asset.model["nodes"][index]["camera"]]["orthographic"]
        assert abs(lens["xmag"] - lens["ymag"]) < .00004, (key, "Use a square camera for the exported raw framing", lens)
        lenses[key] = lens
        for pose in clip.poses[::3]:
            assert all(lens["znear"] < dot(axes[2], difference(center, pose[joint][0])) < lens["zfar"]
                       for joint in clip.joints), (key, "Body must remain within the camera's depth interval")

    front, side, diagonal = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[2] > .98 and -.19 < front[1] < -.16 and side[0] < -.999
    assert diagonal[0] < -.60 and -.17 < diagonal[1] < -.07 and diagonal[2] > .63
    bounds = camera_bounds(asset, clip.tracks, clip.vertices, ids, CAMERAS, duration=DURATION, weighted=blended)
    margins = {}
    for key, edges in bounds.items():
        lens = lenses[key]
        horizontal = lens["xmag"] + min(edges["left"], -edges["right"])
        vertical = lens["ymag"] + min(edges["bottom"], -edges["top"])
        margin = min(horizontal, vertical)
        assert margin > .032, (key, margin, "The raw camera must frame every deformed body point through the loop")
        margins[key] = round(1000 * margin, 3)
    return bounds, margins, verify_sightlines(clip, views)


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True)
    indexes = clip.indexes
    joints = vertices_by_joint(clip.vertices)
    start = clip.poses[0]
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    phases = metadata["coach"]
    assert {name: phase["start"] for name, phase in phases.items()} == {
        f"{name}_{lead}": round(offset + time, 2)
        for offset, lead in ((0, "right"), (HALF, "left"))
        for name, time in PHASE_OFFSETS.items()
    }
    assert all(phase["cue"].strip() for phase in phases.values())

    def sole_patch(joint_name):
        joint = indexes[joint_name]
        origin, rotation = start[joint]
        points = {point for point in joints[joint] if abs(combine(origin, rotate(rotation, point))[1]) < 1e-5}
        assert len(points) >= 3 and min(point[0] for point in points) < -.014 < .014 < max(point[0] for point in points)
        return points

    shoes = {}
    for side in "RL":
        shoe = indexes[f"Shoe.{side}"]
        toe = indexes[f"Toe contact.{side}"]
        heel_patch = sole_patch(f"Shoe.{side}")
        front_patch = sole_patch(f"Toe contact.{side}")
        assert any(point[1] < -.045 for point in heel_patch)
        assert any(point[1] > .09 for point in front_patch)
        shoes[side] = (shoe, toe, heel_patch, front_patch)

    knees = {}
    blended = [bind for bind in clip.skin if len(bind) > 1]
    for side in "RL":
        shin, thigh = [indexes[f"{name}.{side}"] for name in ("Shin", "Thigh")]
        knee_orig = start[shin][0]
        knees[side] = [bind for bind in clip.skin if any(joint in (shin, thigh) for joint, _, _ in bind)
                       and dist(skin_point(bind, start), knee_orig) < .080]
        assert len(knees[side]) > 50 and sum(len(bind) > 1 for bind in knees[side]) > 35
        for pair in ({indexes["Pelvis"], thigh}, {thigh, shin}, {shin, indexes[f"Shoe.{side}"]}):
            assert sum({joint for joint, _, _ in bind} == pair for bind in blended) >= 30
    clearance = 0.0
    stance_drift = 0.0
    knee_tracking = 0.0
    pivot_gap = 0.0
    rear_drift = 0.0
    rear_patch_drift = 0.0
    rear_patch_clearance = 0.0
    rear_patch_anchors = {}
    mirror_error = 0.0
    begin = start[indexes["Pelvis"]][0]
    per_side = {"R": {}, "L": {}}
    previous_ball = None
    half_frames = round(HALF * SAMPLE_RATE)
    reset_frame = round(PHASE_OFFSETS["reset"] * SAMPLE_RATE)
    lower_frame = round(PHASE_OFFSETS["lower"] * SAMPLE_RATE)
    return_frame = round(PHASE_OFFSETS["return"] * SAMPLE_RATE)
    for frame in range(2 * half_frames + 1):
        pose = clip.asset.sample(clip.tracks, frame / SAMPLE_RATE)
        local = frame % half_frames
        lead = "R" if frame < half_frames else "L"
        rear = "R" if lead == "L" else "L"

        def world(joint, point=(0, 0, 0)):
            position, rotation = pose[joint]
            return combine(position, rotate(rotation, point))

        def position(name):
            return world(indexes[name])

        pelvis, neck, head = [position(name) for name in ("Pelvis", "Neck", "Head")]
        pitch = degrees(atan2(pelvis[2] - neck[2], neck[1] - pelvis[1]))
        assert 2.49 < pitch < 13.51 and angle_between(pelvis, neck, head) > 179.5
        assert rotate(pose[indexes["Pelvis"]][1], (1, 0, 0))[0] > .99999, "Keep the hips square"
        for joint, points in joints.items():
            origin, rotation = pose[joint]
            x_coefficient, y_coefficient, z_coefficient = rotation_rows(rotation)[1]
            lowest = min(x_coefficient*x + y_coefficient*y + z_coefficient*z for x, y, z in points)
            clearance = max(clearance, -(origin[1] + lowest))

        clearance = max(clearance, *(-skin_point(bind, pose)[1] for bind in blended))
        sides = {}
        for side, (shoe, toe, heel_patch, front_patch) in shoes.items():
            hip, knee, ankle = [position(f"{name}.{side}") for name in ("Thigh", "Shin", "Shoe")]
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            heel = world(shoe, (0, -.049, -.107))
            ball = world(toe, (0, .065, -.026))
            pivot_gap = max(pivot_gap, dist(ball, world(shoe, (0, .113, -.107))))
            perpendicular = abs(knee[0] - ball[0])
            knee_tracking = max(knee_tracking, perpendicular)
            assert knee[2] < ankle[2] and abs(ball[0] - ankle[0]) < .001
            sides[side] = (heel, ball, knee, 180 - angle_between(hip, knee, ankle))
            if side == lead:
                for joint, points in ((shoe, heel_patch), (toe, front_patch)):
                    origin, rotation = start[joint]
                    stance_drift = max(stance_drift, *(dist(world(joint, p), combine(origin, rotate(rotation, p)))
                                                       for p in points))
            else:
                if previous_ball and abs(ball[2] - previous_ball[2]) > .004:
                    assert ball[1] > .0005, (frame, ball[1], "Moving shoes clear the floor")
                if lower_frame < local < return_frame:
                    patch = [world(toe, point) for point in sorted(front_patch)]
                    baseline = rear_patch_anchors.setdefault(lead, patch)
                    rear_patch_drift = max(rear_patch_drift, *(dist(a, b) for a, b in zip(patch, baseline, strict=True)))
                    rear_patch_clearance = max(rear_patch_clearance, *(abs(point[1]) for point in patch))
        previous_ball = None if local == half_frames - 1 else sides[rear][1]

        if frame < 2 * half_frames:
            rear_knee_clearance = min(skin_point(bind, pose)[1] for bind in knees[rear])
            per_side[lead][local] = (pelvis, pitch, sides[lead], sides[rear], rear_knee_clearance)
        assert abs(sides[lead][1][0] - sides[rear][1][0]) >= .239, "Keep the feet on separate tracks"
        if reset_frame <= local or frame == 2 * half_frames:
            assert dist(pelvis, begin) < .001
            assert max(abs(value[0][1]) for value in sides.values()) < .001, "Finish with both heels down"

    bottom_frame = round(PHASE_OFFSETS["bottom"] * SAMPLE_RATE)
    rise_frame = round(PHASE_OFFSETS["rise"] * SAMPLE_RATE)
    metrics = {}
    for lead, frames in per_side.items():
        pelvis, _, front, rear, _ = frames[bottom_frame]
        ball_first = frames[0][3][1]
        ball_landed = frames[lower_frame + 1][3][1]
        rear_drift = max(rear_drift, *(dist(frames[i][3][1], ball_landed) for i in range(lower_frame + 1, return_frame)))
        descent = [frames[i][0][1] for i in range(lower_frame, bottom_frame + 1)]
        assert all(a >= b - .001 for a, b in zip(descent, descent[1:]))
        ascent = [frames[i][0][1] for i in range(rise_frame, return_frame + 1)]
        assert all(a <= b + .001 for a, b in zip(ascent, ascent[1:]))
        assert all(dist(pelvis, frames[i][0]) < .001 for i in range(bottom_frame + 1, rise_frame))
        assert .807 < ball_landed[2] - ball_first[2] < .812 and abs(ball_landed[1]) < .001
        assert .334 < begin[1] - pelvis[1] < .354
        assert .048 < front[1][2] + .113 - front[2][2] < .081, "The front knee moves toward the toes as it bends"
        assert 88 < front[3] < 98 and 91 < rear[3] < 103
        assert .107 < rear[2][1] < .145 and .13 < rear[0][1] < .15
        knee_clearance = min(frame[4] for frame in frames.values())
        assert .055 < knee_clearance < .14, "The modeled rear knee stays clear of the floor"
        max_lift_out = max(frames[i][3][1][1] for i in range(lower_frame))
        max_lift_back = max(frames[i][3][1][1] for i in range(return_frame, reset_frame))
        assert min(max_lift_out, max_lift_back) > .073
        metrics[lead] = {
            "leadKneeFlexionDegrees": round(front[3], 2),
            "rearKneeFlexionDegrees": round(rear[3], 2),
            "rearKneeCenterHeightMm": round(1000 * rear[2][1], 2),
            "minRearKneeMeshClearanceMm": round(1000 * knee_clearance, 2),
            "maxStepLiftMm": round(1000 * max(max_lift_out, max_lift_back), 2),
        }

    for frame in per_side["R"]:
        right, left = per_side["R"][frame], per_side["L"][frame]
        for position_right, position_left in ((right[0], left[0]), *zip(right[2][:3], left[2][:3]),
                                               *zip(right[3][:3], left[3][:3])):
            mirror_error = max(mirror_error, dist(position_right, (-position_left[0], *position_left[1:])))
    assert max(stance_drift, rear_drift, knee_tracking, pivot_gap, clearance, mirror_error) < .001
    assert max(rear_patch_drift, rear_patch_clearance) < .001, "The rear forefoot mesh must stay planted during the lunge"
    bounds, margins, findings = verify_cameras(clip, blended)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")

    compressed_size = len(gzip.compress(path.read_bytes(), mtime=0))
    assert compressed_size < 150 * 1024
    return {
        "bytes": clip.asset.bytes,
        "gzipBytes": compressed_size,
        "sha256": clip.asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": 2 * half_frames + 1,
        "worstFrontSoleDriftMm": round(1000 * stance_drift, 3),
        "worstRearForefootDriftMm": round(1000 * rear_drift, 3),
        "worstRearForefootMeshDriftMm": round(1000 * rear_patch_drift, 3),
        "worstRearForefootFloorClearanceMm": round(1000 * rear_patch_clearance, 3),
        "weightedVertices": len(blended),
        "worstKneeTrackingDeviationMm": round(1000 * knee_tracking, 3),
        "worstShoePivotGapMm": round(1000 * pivot_gap, 3),
        "worstReflectionDeltaMm": round(1000 * mirror_error, 3),
        "floorCrossingMm": round(1000 * clearance, 3),
        "peakForm": metrics,
        "rawCameraMarginMm": margins,
        "bottomVisibleMeshPoints": findings,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
