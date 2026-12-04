#!/usr/bin/env python3
"""Verify the conventional deadlift from its exported body and barbell geometry.

Technique references:
https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/184.yaml
https://www.nasm.org/resource-center/exercise-library/barbell-deadlift
"""

import argparse
import gzip
from itertools import pairwise
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_barbell_rdl import bar_surfaces
from verify_bodyweight_squat import sole_patch_areas
from verify_dumbbell_bench_press import world
from verify_hinge import verify_hinge_skin
from verify_machine_chest_press import local_point, oriented_angle
from verify_pull_up import mesh_faces, triangle_axis_distance
from verify_pushup import angle_between, camera_bounds, combine, load_repetition, rotate, skin_point, vertices_by_joint
from verify_reverse_crunch import lowest_point, mm


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/conventional-deadlift.glb"
MOTION_ID = "oedb-184"
DURATION, FPS, SAMPLE_RATE = 4.8, 30, 60
PHASES = {"setup": 0, "lift": .45, "lockout": 1.90, "lower": 2.25, "reset": 4.35}
CAMERAS = {"front": "Front · standing", "side": "Side · slightly forward", "extra": "Three-quarter · right"}
SIDES = ("R", "L")
BAR = "Barbell"
ARM = ("Upper arm", "Forearm", "Palm")
LEG = ("Thigh", "Shin", "Shoe", "Toe contact")


def scaled_range(values, scale=1):
    return [round(scale * end(values), 3) for end in (min, max)]


def load_bar_geometry(clip, faces, start, bar, rigid):
    points = rigid[bar]
    ends = []
    for sign in (-1, 1):
        edge = max(sign * x for x, _, _ in points)
        ring = [(y, z) for x, y, z in points if abs(sign * x - edge) < .00004]
        assert .85 < edge < 1.12 and len(ring) >= 20, "Require both ends of a full-length training shaft"
        assert max(hypot(*vertex) for vertex in ring) - min(hypot(*vertex) for vertex in ring) < .00005
        ends.append(max(hypot(*vertex) for vertex in ring))
    radius = sum(ends) / 2
    assert .0138 < radius < .0142 and abs(ends[0] - ends[1]) < .00005
    plates, hands = {}, {}
    for side, sign in zip(SIDES, (1, -1), strict=True):
        plate = plates[side] = [p for p in points if .54 < sign * p[0] and hypot(*p[1:]) > .12]
        perimeter = [p for p in plate if .224 < hypot(*p[1:]) < .226]
        assert len(perimeter) >= 24 and .224 < max(hypot(*p[1:]) for p in plate) < .226, "Require both full-size plates"
        assert max(p[0] for p in perimeter) - min(p[0] for p in perimeter) > .010, "Measure both faces of each plate"
        palm = clip.indexes[f"Palm.{side}"]
        center = local_point(start, bar, world(start, palm, (0, .056, 0)))
        assert .185 < sign * center[0] < .255 and hypot(*center[1:]) < .0015
        grip_faces, grip_indices, fingers = bar_surfaces(clip, faces, bar, palm, center[0], radius)
        hands[side] = grip_faces, grip_indices, fingers, center[0]
    assert abs(hands["R"][-1] + hands["L"][-1]) < .003, "Hands grip the shaft symmetrically"
    # The rigid finger and palm shapes provide a direct check for symmetric
    # pronation. A mixed grip rotates the second wrap around the shaft.
    right, left = (hands[side][2] for side in SIDES)
    right_profile = {tuple(round(v, 5) for v in point) for point in right}
    left_profile = {(-round(x, 5), round(y, 5), round(z, 5)) for x, y, z in left}
    assert len(right_profile & left_profile) >= .9 * min(len(right_profile), len(left_profile)), "Both hands wrap overhand"
    return radius, plates, hands


def foot_support(clip, poses, rigid, legs):
    start = poses[0]
    lowest, drift, depths, areas = [], [], [], {}
    across, hips = {}, {}
    for side, (hip, _, _, foot) in legs.items():
        points = [p for p in rigid[foot] if abs(world(start, foot, p)[1]) < .00001]
        assert len(points) >= 6, "Measure actual planted sole vertices"
        heel, forefoot = sole_patch_areas(clip, start, foot)
        assert heel + forefoot > .005, "Require both broad heel and forefoot support"
        areas[side] = {"heelMm2": round(heel * 1e6, 1), "forefootMm2": round(forefoot * 1e6, 1)}
        planted = [world(start, foot, point) for point in points]
        axes = [point[0] for point in planted]
        across[side] = (max(axes) + min(axes)) / 2
        hips[side] = world(start, hip)[0]
        depths.extend(point[2] for point in planted)
        for pose in poses:
            lowest.append(lowest_point(pose, foot, rigid[foot]))
            drift.append(max(dist(world(pose, foot, p), world(start, foot, p)) for p in points))
    assert -.0008 < min(lowest) <= max(lowest) < .001 and max(drift) < .0015, "Both soles stay planted"
    stance = across["R"] - across["L"]
    hips_width = hips["R"] - hips["L"]
    assert .165 < stance < .35 and abs(stance - hips_width) < .055, "Use a conventional hip-width stance"
    return (min(depths) + max(depths)) / 2, {"solePatches": areas, "maximumSoleDriftMm": mm(max(drift)),
                                            "soleFloorGapMm": scaled_range(lowest, 1000), "stanceWidthMm": mm(stance)}


def shaft_proximity(clip, poses, faces, bar, hands, radius, legs):
    garment = {clip.indexes["Pelvis"], *(joint for leg in legs.values() for joint in leg[:2])}
    trouser_ids = {index for index, bind in enumerate(clip.skin) if all(joint in garment for joint, _, _ in bind)}
    trouser_faces = [face for face in faces if trouser_ids.issuperset(face)]
    assert len(trouser_faces) > 400, "Use actual triangles on the shins, knees, and thighs"
    hand_gaps, leg_gaps = [], []
    for sample, pose in enumerate(poses):
        for grip_faces, grip_indices, _, center in hands.values():
            points = {index: local_point(pose, bar, skin_point(clip.skin[index], pose)) for index in grip_indices}
            assert max(abs(point[0] - center) for point in points.values()) < .12
            hand_gaps.append(min(triangle_axis_distance(tuple(points[index][1:] for index in face))
                                 for face in grip_faces) - radius)
        points = {index: local_point(pose, bar, skin_point(clip.skin[index], pose))[1:] for index in trouser_ids}
        gaps = []
        for face in trouser_faces:
            triangle = tuple(points[index] for index in face)
            ys = [point[1] for point in triangle]
            if max(ys) > -.080 and min(ys) < .080:
                gaps.append(triangle_axis_distance(triangle) - radius)
        nearest = min(gaps, default=float("inf"))
        assert -.00035 < nearest < .052, ("Bar shaft must clear the clothing while staying close", sample / SAMPLE_RATE, mm(nearest))
        leg_gaps.append(nearest)
    assert 0 < min(hand_gaps) < .003 and max(hand_gaps) < .003, ("Closed grips clear the shaft", scaled_range(hand_gaps, 1000))
    return {"gripShaftGapMm": scaled_range(hand_gaps, 1000), "shaftToGarmentGapMm": scaled_range(leg_gaps, 1000)}


def vertical_pitch(first, last):
    return degrees(atan2(first[2] - last[2], last[1] - first[1]))


def verify_pose(clip, pose, bar, arms, legs, hands):
    ids = clip.indexes
    pelvis, neck, head = (world(pose, ids[name]) for name in ("Pelvis", "Neck", "Head"))
    trunk_bend = vertical_pitch(pelvis, neck)
    assert abs(pelvis[0]) < .003 and angle_between(pelvis, neck, head) > 166, "Keep a neutral head and spine"
    spine = rotate(pose[ids["Spine"]][1], (0, 1, 0))
    pelvis_axis = rotate(pose[ids["Pelvis"]][1], (0, 1, 0))
    lumbar_angle = angle_between(spine, (0, 0, 0), pelvis_axis)
    assert lumbar_angle < 20, ("The lumbar segment and pelvis form a neutral braced hinge", lumbar_angle)
    hips, knees, knee_heights, shoulders = [], [], [], []
    for side in SIDES:
        hip, knee, ankle, _ = (world(pose, joint) for joint in legs[side])
        shoulder, elbow, wrist = (world(pose, joint) for joint in arms[side])
        shoulders.append(shoulder)
        palm = world(pose, arms[side][-1], (0, .056, 0))
        anchor = local_point(pose, bar, palm)
        assert dist(anchor, (hands[side][-1], 0, 0)) < .002
        assert abs(hip[0]) + .055 < abs(palm[0]), "Both grips are outside the legs"
        assert abs(dist(shoulder, elbow) - .309) < .003 and abs(dist(elbow, wrist) - .270) < .003
        assert abs(dist(hip, knee) - .395) < .003 and abs(dist(knee, ankle) - .365) < .003
        assert angle_between(shoulder, elbow, wrist) > 167 and angle_between(elbow, wrist, palm) > 170
        shoe_axis = rotate(pose[legs[side][-1]][1], (0, 1, 0))
        lateral = abs((knee[0] - ankle[0]) * shoe_axis[2] - (knee[2] - ankle[2]) * shoe_axis[0])
        assert lateral < .038, ("Knee follows its foot's line", side, mm(lateral))
        knees.append(180 - angle_between(hip, knee, ankle))
        trunk = tuple(top - bottom for top, bottom in zip(neck, pelvis, strict=True))
        hips.append(180 - angle_between(knee, hip, combine(hip, trunk)))
        knee_heights.append(knee[1])
    right, left = shoulders
    assert dist(right, (-left[0], left[1], left[2])) < .006
    assert abs(knees[0] - knees[1]) < 2 and abs(hips[0] - hips[1]) < 2
    return trunk_bend, knees[0], hips[0], knee_heights[0], shoulders[0][2], lumbar_angle, pelvis


def motion_phases(poses, bar, plates, posture, midfoot):
    lift, top, lower, reset = (round(PHASES[name] * SAMPLE_RATE) for name in ("lift", "lockout", "lower", "reset"))
    start = poses[0]
    points = [world(pose, bar) for pose in poses]
    heights = [point[1] for point in points]
    depths = [point[2] for point in points]
    rises = [second - first for first, second in pairwise(heights[lift:top + 1])]
    drops = [first - second for first, second in pairwise(heights[lower:reset + 1])]
    assert min(*rises, *drops) > -.0003 and max(*rises, *drops) < .017, "Controlled, monotonic lifting and lowering"
    assert .39 < heights[top] - heights[0] < .58 and abs(heights[0] - .225) < .0015
    assert max(depths) - min(depths) < .065 and abs(depths[0] - midfoot) < .056
    assert max(abs(point[0]) for point in points) < .0015
    assert max(oriented_angle(start[bar][1], pose[bar][1]) for pose in poses) < .25, "Bar stays level with no tilting"
    shaft = rotate(start[bar][1], (1, 0, 0))
    assert shaft[0] > .999 and abs(shaft[1]) < .005, "Actual shaft is transverse and level"

    floor_dwell = (*poses[:lift + 1], *poses[reset:])
    top_dwell = poses[top:lower + 1]
    for dwell, measured in ((floor_dwell, start), (top_dwell, poses[top])):
        assert max(dist(pose[bar][0], measured[bar][0]) for pose in dwell) < .001, "Both phase holds are genuine"
    plate_ground = {}
    for side, points_on_plate in plates.items():
        gaps = [lowest_point(pose, bar, points_on_plate) for pose in poses]
        resting = [lowest_point(pose, bar, points_on_plate) for pose in floor_dwell]
        assert -.0007 < min(gaps) and max(map(abs, resting)) < .0012
        plate_ground[side] = {"restGapMm": scaled_range(resting, 1000), "liftHeightMm": mm(max(gaps))}

    pitch, knee, hip, knee_height, shoulder_depth, lumbar, pelvis = zip(*posture, strict=True)
    assert max(dist(pelvis[index], pelvis[top]) for index in range(top, lower + 1)) < .002
    for index in (*range(lift + 1), *range(reset, len(poses))):
        assert 32 < pitch[index] < 72 and 47 < knee[index] < 114
        assert .007 < depths[index] - shoulder_depth[index] < .185, "Shoulders start just ahead of the bar"
    for index in range(top, lower + 1):
        assert -2 < pitch[index] < 7 and 0 <= knee[index] < 14 and 0 <= hip[index] < 16
        assert .060 < pelvis[index][1] - heights[index] < .26, "Tall lockout without leaning back"

    early = next(index for index in range(lift + 1, top) if heights[index] - heights[lift] >= .09)
    assert knee[lift] - knee[early] > 4 and hip[lift] - hip[early] > 2, "Hips and knees extend from the floor"
    assert knee[lift] - knee[top] > 40 and hip[lift] - hip[top] > 50
    assert all(last <= first + .14 for first, last in pairwise(knee[lift:top + 1]))
    assert all(last <= first + .18 for first, last in pairwise(hip[lift:top + 1]))
    initial_descent = next(index for index in range(lower + 1, reset) if heights[lower] - heights[index] >= .060)
    assert hip[initial_descent] - hip[lower] > 9 and knee[initial_descent] - knee[lower] < 12, (
        "Hinge visibly before bending the knees further", hip[initial_descent] - hip[lower], knee[initial_descent] - knee[lower])
    clear = next(index for index in range(lower + 1, reset) if heights[index] < knee_height[index] - .020)
    hinge_before_knees = hip[clear] - hip[lower]
    knee_before_clearance = knee[clear] - knee[lower]
    knee_after_clearance = knee[reset] - knee[clear]
    assert hinge_before_knees > 24 and hinge_before_knees > 1.55 * max(1, knee_before_clearance), (
        "Hips initiate the descent before pronounced knee flexion", hinge_before_knees, knee_before_clearance)
    assert knee_after_clearance > max(18, 1.15 * knee_before_clearance), (
        "Most knee flexion follows the shaft clearing the knees", knee_before_clearance, knee_after_clearance)

    return {"barTravelMm": mm(heights[top] - heights[0]), "barForeAftSpanMm": mm(max(depths) - min(depths)),
            "barOverMidfootOffsetMm": mm(depths[0] - midfoot), "plateFloor": plate_ground,
            "torsoPitchDegrees": scaled_range(pitch), "kneeFlexionDegrees": scaled_range(knee),
            "hipFlexionDegrees": scaled_range(hip), "lumbarAlignmentDegrees": scaled_range(lumbar),
            "descentKneeClearanceSeconds": round(clear / SAMPLE_RATE, 3),
            "hipFlexionBeforeShaftClearsKneeDegrees": round(hinge_before_knees, 2),
            "kneeFlexionBeforeAndAfterClearanceDegrees": [round(n, 2) for n in (knee_before_clearance, knee_after_clearance)]}


def verify_cameras(clip, poses, blended):
    asset, ids = clip.asset, clip.indexes
    assert {node["name"] for node in asset.model["nodes"] if "camera" in node} == set(CAMERAS.values())
    bounds = camera_bounds(asset, clip.tracks, clip.vertices, ids, CAMERAS, duration=DURATION, weighted=blended)
    directions, margins = {}, {}
    for key, name in CAMERAS.items():
        index = ids[name]
        node = asset.model["nodes"][index]
        projection = asset.model["cameras"][node["camera"]]["orthographic"]
        position, rotation = poses[0][index]
        direction = directions[key] = rotate(rotation, (0, 0, -1))
        assert not any(target == index for target, _ in clip.tracks)
        for pose in poses[::3]:
            for name in (BAR, "Head", "Shin.R", "Shoe.L"):
                depth = sum(ray * (point - origin) for ray, point, origin in zip(direction, world(pose, ids[name]), position))
                assert projection["znear"] < depth < projection["zfar"]
        left, bottom, right, top = (bounds[key][edge] for edge in ("left", "bottom", "right", "top"))
        margin = min(projection["xmag"] + min(left, -right), projection["ymag"] + min(bottom, -top))
        assert margin > .018, ("Avatar and barbell fit the exported camera", key, mm(margin))
        margins[key] = mm(margin)
    front, side, extra = (directions[key] for key in ("front", "side", "extra"))
    assert front[2] > .97 and abs(front[0]) < .13, "Front resolves stance and grip symmetry"
    assert side[0] < -.88 and .045 < side[2] < .45, "Slightly forward Side resolves both bar and knee positions"
    assert extra[0] < -.46 and extra[2] > .43, "Three-quarter exposes the floor contact and hip hinge"
    return bounds, margins


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=19, smooth_skin=True, frame_rate=FPS)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    faces = mesh_faces(clip)
    rigid = vertices_by_joint(clip.vertices)
    bar = ids[BAR]
    radius, plates, hands = load_bar_geometry(clip, faces, start, bar, rigid)
    arms = {side: [ids[f"{name}.{side}"] for name in ARM] for side in SIDES}
    legs = {side: [ids[f"{name}.{side}"] for name in LEG] for side in SIDES}
    poses = [asset.sample(clip.tracks, sample / SAMPLE_RATE) for sample in range(round(SAMPLE_RATE * DURATION) + 1)]
    midfoot, support = foot_support(clip, poses, rigid, legs)
    posture = [verify_pose(clip, pose, bar, arms, legs, hands) for pose in poses]
    phase_metrics = motion_phases(poses, bar, plates, posture, midfoot)
    surface_metrics = shaft_proximity(clip, poses, faces, bar, hands, radius, legs)
    bounds, margins = verify_cameras(clip, poses, blended)
    compressed_size = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed_size < 150 * 1024, ("The clip must fit the serving budget", compressed_size)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "gzipBytes": compressed_size, "sha256": asset.digest,
            "animationSamples": len(clip.poses), "contactSamples": len(poses), "cameraMarginMm": margins,
            **support, **phase_metrics, **surface_metrics, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
