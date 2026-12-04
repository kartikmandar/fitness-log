#!/usr/bin/env python3
"""Verify exported hollow hold floor contact, limb positions and camera views."""

import argparse
import gzip
import json
from itertools import pairwise
from math import dist
from pathlib import Path

from verify_dumbbell_goblet_squat import clip_polygon, support_area
from verify_hinge import verify_hinge_skin
from verify_machine_chest_press import oriented_angle
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, combine, load_repetition, rotate, skin_point
from verify_reverse_crunch import CAMERAS, fixture_geometry, mm, verify_cameras


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/hollow-body-hold.glb"
MOTION_ID = "hollow-body-hold"
DURATION = 9.40
FPS = 20
SAMPLE_RATE = 120
PHASES = {"setup": 0, "brace": .45, "lift": .95, "hold": 2.2, "lower": 7.2, "reset": 8.8}
SIDES = ("R", "L")
LUMBAR_WIDTH = .125
LUMBAR_DEPTH = (.090, .230)
SUPPORT_GAP = .005


def projected_region(clip, faces, joints):
    points = {index: bind for index, bind in enumerate(clip.skin)
              if all(joint in joints for joint, _, _ in bind)}
    return points, [face for face in faces if points.keys() >= set(face)]


def lumbar_patch(points, faces, center, headward, floor):
    """Clip the actual skinned triangles to the central lumbar band and mat."""
    low, high = LUMBAR_DEPTH
    footprint = (((-1, 0, 0), LUMBAR_WIDTH), ((1, 0, 0), LUMBAR_WIDTH),
                 ((0, 0, -1), -low), ((0, 0, 1), high))
    coordinates = {index: (x - center[0], y - floor, headward * (z - center[2]))
                   for index, (x, y, z) in points.items()}
    overlap = [clip_polygon([coordinates[index] for index in face], footprint) for face in faces]
    overlap = [polygon for polygon in overlap if polygon and support_area(polygon) > 1e-8]
    assert overlap, "There must be a rendered lumbar surface within the mat contact window"
    minimum = min(point[1] for polygon in overlap for point in polygon)
    patches = [clip_polygon(polygon, (((0, 1, 0), SUPPORT_GAP),)) for polygon in overlap]
    patches = [polygon for polygon in patches if polygon and support_area(polygon) > 1e-8]
    if not patches:
        return minimum, 0, 0, 0
    horizontal, _, longitudinal = zip(*(point for polygon in patches for point in polygon), strict=True)
    return (minimum, sum(support_area(polygon) for polygon in patches),
            max(horizontal) - min(horizontal), max(longitudinal) - min(longitudinal))


def segment_gap(point, start, end):
    along = [b - a for a, b in zip(start, end, strict=True)]
    relative = [b - a for a, b in zip(start, point, strict=True)]
    fraction = sum(a * b for a, b in zip(along, relative, strict=True)) / sum(value * value for value in along)
    nearest = [base + max(0, min(1, fraction)) * value for base, value in zip(start, along, strict=True)]
    return dist(point, nearest)


def magnitude_cosine(first, middle, last):
    before = [b - a for a, b in zip(first, middle, strict=True)]
    after = [b - a for a, b in zip(middle, last, strict=True)]
    return (sum(a * b for a, b in zip(before, after, strict=True))
            / (dist(first, middle) * dist(middle, last)))


def verify_envelope(label, heights, phase):
    lift, hold, lower, reset = (phase[name] for name in ("lift", "hold", "lower", "reset"))
    assert max(abs(value - heights[0]) for value in (*heights[:lift + 1], *heights[reset:])) < .018, label
    assert max(abs(value - heights[hold]) for value in heights[hold:lower + 1]) < .003, label
    rising = [second - first for first, second in pairwise(heights[lift:hold + 1])]
    falling = [first - second for first, second in pairwise(heights[lower:reset + 1])]
    assert min(rising) > -.00065 and min(falling) > -.00065, (label, min(rising), min(falling))
    assert max(rising) < .006 and max(falling) < .006, (label, max(rising), max(falling))


def verify_repetition(clip, poses, mat_index, floor, footprint):
    ids, start = clip.indexes, poses[0]
    phase = {name: round(time * SAMPLE_RATE) for name, time in PHASES.items()}
    pelvis, spine, neck, head = (ids[name] for name in ("Pelvis", "Spine", "Neck", "Head"))
    lumbar_skin, lumbar_faces = projected_region(clip, mesh_faces(clip), {pelvis, spine})
    assert len(lumbar_faces) >= 70, "Require a continuous lower torso surface"
    rigid_body = {}
    for index, bind in enumerate(clip.skin):
        if len(bind) == 1:
            rigid_body.setdefault(bind[0][0], []).append(index)
    held = poses[phase["hold"]]
    motion_joints = [joint for joint in clip.joints if joint != pelvis]
    pelvis_home, pelvis_rotation = start[pelvis]
    headward = 1 if start[neck][0][2] > pelvis_home[2] else -1
    legs = {side: [ids[f"{name}.{side}"] for name in ("Thigh", "Shin", "Shoe", "Toe contact")]
            for side in SIDES}
    shoe_skin = {}
    for side, (_, _, ankle, toe) in legs.items():
        shoe_skin[side] = [bind for bind in clip.skin if all(joint in (ankle, toe) for joint, _, _ in bind)]
    arms = {side: [ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm")] for side in SIDES}
    shoulder_z = sum(start[arms[side][0]][0][2] for side in SIDES) / 2
    shoulder_skin = [clip.skin[index] for index in rigid_body[spine]
                     if abs(skin_point(clip.skin[index], start)[2] - shoulder_z) < .15]
    assert shoulder_skin, "Measure the upper-back garment near the shoulder line"
    xmin, xmax, zmin, zmax = footprint
    heights = {name: [] for name in ("head", "upperBack", "heelR", "heelL", "handR", "handL")}
    pelvis_drift, hold_drift, hold_rotation, mirror_error = 0., 0., 0., 0.
    straight_knees, straight_elbows, arm_gaps, ankle_spans, shoe_gaps, toe_cosines = [], [], [], [], [], []
    lumbar, braced_gaps = [], []
    for sample, pose in enumerate(poses):
        assert pose[mat_index] == start[mat_index], "The mat stays fixed"
        center = pose[pelvis][0]
        pelvis_drift = max(pelvis_drift, dist(center, pelvis_home))
        holding = phase["hold"] <= sample <= phase["lower"]
        if holding:
            hold_drift = max(hold_drift, *(dist(pose[joint][0], held[joint][0]) for joint in clip.joints))
            hold_rotation = max(hold_rotation, *(oriented_angle(pose[joint][1], held[joint][1])
                                                 for joint in motion_joints))

        head_surface = [skin_point(clip.skin[index], pose) for index in rigid_body[head]]
        heights["head"].append(min(point[1] for point in head_surface) - floor)
        heights["upperBack"].append(min(skin_point(bind, pose)[1] for bind in shoulder_skin) - floor)
        poses_by_side, shoe_sections = {}, {}
        for side in SIDES:
            hip_joint, knee_joint, ankle_joint, foot_joint = legs[side]
            shoulder_joint, elbow_joint, palm_joint = arms[side]
            hip, knee, ankle, foot, shoulder, elbow, palm = poses_by_side[side] = [
                pose[joint][0] for joint in (*legs[side], *arms[side])
            ]
            assert abs(dist(hip, knee) - .395) < .003 and abs(dist(knee, ankle) - .365) < .003
            assert abs(dist(shoulder, elbow) - .309) < .003 and abs(dist(elbow, palm) - .270) < .003
            for endpoint in (foot, palm):
                assert xmin - .01 < endpoint[0] < xmax + .01 and zmin - .02 < endpoint[2] < zmax + .02
            shoes = shoe_sections[side] = [skin_point(bind, pose) for bind in shoe_skin[side]]
            hand = [skin_point(clip.skin[index], pose) for index in rigid_body[palm_joint]]
            heights[f"heel{side}"].append(min(point[1] for point in shoes) - floor)
            heights[f"hand{side}"].append(min(point[1] for point in hand) - floor)
            straight_knees.append(angle_between(hip, knee, ankle))
            straight_elbows.append(angle_between(shoulder, elbow, palm))
            if holding:
                # The head bone begins near the base of the modeled head.
                # An ear proxy 45 mm along it is close to the medial biceps.
                ear_x, ear_y, ear_z = combine(pose[head][0], rotate(pose[head][1], (0, .045, 0)))
                ear = (ear_x + (.066 if side == "R" else -.066), ear_y, ear_z)
                arm_gaps.append(segment_gap(ear, shoulder, elbow))
                assert headward * (palm[2] - pose[head][0][2]) > .20
                toe = combine(foot, rotate(pose[foot_joint][1], (0, .12, 0)))
                toe_cosines.append(magnitude_cosine(knee, ankle, toe))

        for right, left in zip(poses_by_side["R"], poses_by_side["L"], strict=True):
            mirror_error = max(mirror_error, dist(right, (-left[0], left[1], left[2])))
        if holding:
            ankle_spans.append(dist(poses_by_side["R"][2], poses_by_side["L"][2]))
            shoe_gaps.append(min(point[0] for point in shoe_sections["R"])
                             - max(point[0] for point in shoe_sections["L"]))
        if phase["lift"] <= sample <= phase["reset"] and sample % 3 == 0:
            points = {index: skin_point(bind, pose) for index, bind in lumbar_skin.items()}
            patch = lumbar_patch(points, lumbar_faces, center, headward, floor)
            braced_gaps.append(patch[0])
            if holding:
                lumbar.append(patch)

    for label, series in heights.items():
        verify_envelope(label, series, phase)
        assert min(series) > -.001, (label, "rendered surface intersects the mat", mm(min(series)))
        # The shoulders curve away from the floor on this avatar even when
        # the head, hands, and heels settle into contact at setup and return.
        resting_limit = .035 if label == "upperBack" else .016
        assert abs(series[0]) < resting_limit and abs(series[-1]) < resting_limit, (label, "surface should settle down")
    hold_heights = {name: heights[name][phase["hold"]] for name in heights}
    assert all(.090 < hold_heights[name] < .170 for name in ("heelR", "heelL"))
    assert .060 < hold_heights["head"] < .190 and .045 < hold_heights["upperBack"] < .165
    assert all(.060 < hold_heights[name] < .250 for name in ("handR", "handL"))
    assert min(straight_knees) > 168 and min(straight_elbows) > 167
    assert max(arm_gaps) < .155, "Upper arms should stay by the ears"
    assert max(ankle_spans) < .155 and -.006 < min(shoe_gaps) <= max(shoe_gaps) < .055
    assert min(toe_cosines) > .50, "Shoes should follow the pointed-toe direction"
    assert mirror_error < .008 and pelvis_drift < .023 and hold_drift < .003 and hold_rotation < .6
    tilt = oriented_angle(pelvis_rotation, held[pelvis][1])
    assert 2 < tilt < 22, "The model should visibly brace by tilting its pelvis"
    gap, area, width, length = zip(*lumbar, strict=True)
    assert -.003 < min(gap) <= max(gap) < .004, ("lumbar surface gap in mm", mm(min(gap)), mm(max(gap)))
    assert -.003 < min(braced_gaps) and max(braced_gaps) < .006, "The low back stays supported during lift and return"
    assert min(area) > .00028 and min(width) > .045 and min(length) > .028, (
        "Expected broad lumbar support throughout the hold",
        round(1e6 * min(area), 1), mm(min(width)), mm(min(length)),
    )
    return {"holdSeconds": PHASES["lower"] - PHASES["hold"],
            "holdSurfaceHeightsMm": {name: mm(value) for name, value in hold_heights.items()},
            "maximumPelvisDriftMm": mm(pelvis_drift), "maximumHoldDriftMm": mm(hold_drift),
            "maximumHoldRotationDegrees": round(hold_rotation, 3), "maximumSymmetryErrorMm": mm(mirror_error),
            "pelvicBraceDegrees": round(tilt, 3),
            "minimumKneeAngleDegrees": round(min(straight_knees), 3),
            "minimumElbowAngleDegrees": round(min(straight_elbows), 3),
            "maximumUpperArmToEarDistanceMm": mm(max(arm_gaps)), "maximumAnkleDistanceMm": mm(max(ankle_spans)),
            "shoeGapRangeMm": [mm(min(shoe_gaps)), mm(max(shoe_gaps))],
            "lumbarGapRangeMm": [mm(min(gap)), mm(max(gap))],
            "bracedLumbarGapRangeMm": [mm(min(braced_gaps)), mm(max(braced_gaps))],
            "minimumLumbarSupportAreaMm2": round(1e6 * min(area), 1),
            "minimumLumbarSupportSpanMm": [mm(min(width)), mm(min(length))]}


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True, frame_rate=FPS)
    asset = clip.asset
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    blended, skin_metrics = verify_hinge_skin(clip)
    mat, mat_vertices, floor, footprint = fixture_geometry(clip)
    poses = [asset.sample(clip.tracks, sample / SAMPLE_RATE)
             for sample in range(round(SAMPLE_RATE * DURATION) + 1)]
    measurements = verify_repetition(clip, poses, mat, floor, footprint)
    verify_cameras(clip, poses)
    if bounds_output:
        framed = clip.vertices + [(mat, point) for point in mat_vertices]
        bounds = camera_bounds(asset, clip.tracks, framed, clip.indexes, CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    compressed_size = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed_size < 150 * 1024, "The clip must fit the serving budget"
    return {"bytes": asset.bytes, "gzipBytes": compressed_size, "sha256": asset.digest,
            "animationSamples": len(clip.poses), "contactSamples": len(poses), **measurements, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
