#!/usr/bin/env python3
"""Verify the exported stationary shoulder-width parallel-bar dip.

Technique references:
https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/194.yaml
https://www.nsca.com/globalassets/education/tsac-report/tsac-report-46.pdf#page=61
https://www.crossfit.com/essentials/the-bar-dip
Segment estimates: de Leva, J Biomech 29 (1996) 1223–1230, Table 4,
https://doi.org/10.1016/0021-9290(95)00178-6
"""

import argparse
from dataclasses import dataclass
import gzip
from itertools import pairwise
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_barbell_hip_thrust import box_planes, connected_shapes, cylinder_gap, overlaps_box, skin_faces
from verify_barbell_rdl import bar_surfaces
from verify_dumbbell_bench_press import world
from verify_dumbbell_goblet_squat import clip_polygon
from verify_flat_barbell_bench_press import prop_geometry
from verify_hanging_knee_raise import ray_crosses_box
from verify_high_bar_back_squat import plate_ray_gap
from verify_hinge import verify_hinge_skin
from verify_machine_chest_press import local_point, oriented_angle
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point, vertices_by_joint
from verify_reverse_crunch import lowest_point, mm
from verify_side_lunge import average, difference, dot, scaled_range
from verify_single_leg_romanian_deadlift import lerp, support_margin, support_outline


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/parallel-bar-dips.glb"
MOTION_ID = "oedb-194"
FPS, DURATION = 60, 5.2
PHASES = {"setup": 0, "lower": .55, "hold": 2.06, "press": 2.45, "reset": 4.63}
CAMERAS = {"front": "Front · centered", "side": "Side · slightly forward", "extra": "Three-quarter · right"}
STATION = "Fixed parallel dip station"
GRIP_REACH = .056
SIDES = ("R", "L")
ARMS = ("Upper arm", "Forearm", "Palm")
LEGS = ("Thigh", "Shin", "Shoe", "Toe contact")


@dataclass(frozen=True)
class Rail:
    joint: int
    bounds: tuple
    radius: float
    ends: tuple


def load_rails(clip, poses, rigid):
    rails = {}
    start = poses[0]
    vectors = []
    for side in SIDES:
        joint = clip.indexes[f"Dip rail.{side}"]
        assert all(pose[joint] == start[joint] for pose in poses), (side, "Each parallel rail stays fixed to the station")
        center = world(start, joint)
        axis = rotate(start[joint][1], (1, 0, 0))
        assert abs(axis[2]) > .997 and abs(axis[1]) < .005, (side, "Use a level rail running fore and aft", axis)
        assert .98 < center[1] < 1.40
        vectors.append(axis)
        points = rigid[joint]
        left, right = min(point[0] for point in points), max(point[0] for point in points)
        assert .62 < right - left < 1.30 and left < -.15 < .15 < right, "The grip sits inside an extended physical rail"
        rings, lip_radii = [], []
        for edge in (left, right):
            ring = [point for point in points if abs(point[0] - edge) < .00004 and hypot(*point[1:]) > .010]
            assert len(ring) >= 16, (side, "Recover a full modeled rail end from the mesh", edge, len(ring))
            lengths = [hypot(*point[1:]) for point in ring]
            assert max(lengths) - min(lengths) < .0006
            rings.append(ring)
            lip_radii.append(sum(lengths) / len(lengths))
        groups = {}
        for x, y, z in points:
            if abs(x) > .12:
                groups.setdefault(round(x, 5), []).append(hypot(y, z))
        cylindrical = [sum(lengths) / len(lengths) for lengths in groups.values()
                       if len(lengths) >= 16 and max(lengths) - min(lengths) < .0006]
        assert len(cylindrical) >= 4, (side, "Recover the two full working-radius rings and their tapered ends")
        radius = max(cylindrical)
        assert .014 < radius < .023 and max(lip_radii) - min(lip_radii) < .0012 and min(lip_radii) > radius - .005, (
            side, "The exercise uses realistically sized separate circular rails", scaled_range(cylindrical, 1000))
        rails[side] = Rail(joint, (left, right), radius, tuple(rings))
    right, left = (world(start, rails[side].joint) for side in SIDES)
    span = right[0] - left[0]
    assert .40 < span < .64 and abs(right[0] + left[0]) < .003 and dist(right[1:], left[1:]) < .003
    assert abs(dot(*vectors)) > .9997, "Both rails run parallel rather than forming an angled station"
    return rails, {"railSpacingMm": mm(span), "railDiameterMm": {side: mm(2 * rail.radius) for side, rail in rails.items()}}


def load_station(clip, poses, rails):
    joint = clip.indexes[STATION]
    points, faces = prop_geometry(clip, STATION)
    start = poses[0]
    transformed = [world(start, joint, point) for point in points]
    members = connected_shapes(transformed, faces)
    assert all(pose[joint] == start[joint] for pose in poses), "The station remains fixed to the floor"
    assert len(members) >= 4
    floor = min(point[1] for point in transformed)
    assert abs(floor) < .002, "Station feet sit within 2 mm of the nominal floor"
    feet = [member for member in members if abs(member[1][0] - floor) < .00008]
    assert len(feet) >= 2 and any(member[0][0] < -.25 for member in feet) and any(member[0][1] > .25 for member in feet)
    assert all((limits[0][1] - limits[0][0]) * (limits[2][1] - limits[2][0]) > .009 for limits in feet)
    for side, rail in rails.items():
        # A section of each modeled rail must overlap more than one upright
        # when the station uses two posts, or one substantial cantilever mount.
        center = world(start, rail.joint)
        world_depths = [world(start, rail.joint, (x, 0, 0))[2] for x in rail.bounds]
        span_low, span_high = min(world_depths), max(world_depths)
        mounts = [member for member in members if (member[0][0] <= center[0] <= member[0][1]
                  and member[1][1] > center[1] - rail.radius - .008 and member[1][0] < center[1] + .02
                  and min(span_high, member[2][1]) - max(span_low, member[2][0]) > .013)]
        assert mounts, (side, "The actual rail attaches to a load-bearing station upright")
    return [(joint, point) for point in points], members, floor


def actual_grip(clip, poses, faces, arms, rails):
    report, points = {}, {}
    for side, sign in zip(SIDES, (1, -1), strict=True):
        rail = rails[side]
        upper, lower, palm = arms[side]
        center = local_point(poses[0], rail.joint, world(poses[0], palm, (0, GRIP_REACH, 0)))
        assert abs(center[0]) < .045 and hypot(*center[1:]) < .0022, (
            side, "The hand wraps around the center of the correct rail", center)
        wrap, indexes, fingers = bar_surfaces(clip, faces, rail.joint, palm, center[0], rail.radius)
        # Each digit spans more than a semicircle around its rail section,
        # and the opposing thumb has its own near-shaft strip.
        for offset in (-.024, -.008, .008, .024):
            angles = sorted(degrees(atan2(z, y)) % 360 for x, y, z in fingers if abs((x - center[0]) * sign - offset) < .0018)
            assert len(angles) >= 15, (side, "Each modeled finger touches its own axial strip", offset, len(angles))
            biggest_gap = max(b - a for a, b in pairwise([*angles, angles[0] + 360]))
            assert biggest_gap < 176, (side, "The finger wraps around the rail", offset, biggest_gap)
        thumb = [degrees(atan2(z, y)) % 360 for x, y, z in fingers if abs((x - center[0]) * sign + .035) < .0022]
        assert len(thumb) >= 9, (side, "Opposing thumb closes the grip")
        rigid = {index: clip.skin[index][0][1] for index in indexes
                 if len(clip.skin[index]) == 1 and clip.skin[index][0][0] == rail.joint}
        fixed_faces = [face for face in wrap if all(index in rigid for index in face)]
        supple = [face for face in wrap if not all(index in rigid for index in face)]
        assert len(fixed_faces) >= 80 and len(supple) >= 15, "Wrapped fingers blend into the moving wrist"
        area = (center[0] - .12, center[0] + .12)
        fixed_gap = cylinder_gap(rigid, fixed_faces, area, rail.radius)
        assert .00015 < fixed_gap < .004, (side, "Actual fingers curl closely around the rail", mm(fixed_gap))
        supple_indexes = {index for face in supple for index in face}
        anchor_drift, wrist_gap, wrist_center, wrist_rotation = [], [], [], []
        for sample, pose in enumerate(poses):
            hand = world(pose, palm, (0, GRIP_REACH, 0))
            current = local_point(pose, rail.joint, hand)
            anchor_drift.append(dist(current, center))
            wrist_center.append(dist(world(poses[0], palm), world(pose, palm)))
            wrist_rotation.append(oriented_angle(poses[0][palm][1], pose[palm][1]))
            moving = {index: rigid[index] if index in rigid else local_point(pose, rail.joint, skin_point(clip.skin[index], pose))
                      for index in supple_indexes}
            actual = min(fixed_gap, cylinder_gap(moving, supple, area, rail.radius))
            assert actual > -.00035, (side, "The wrist and closed fingers clear their real rail", sample / FPS, mm(actual))
            wrist_gap.append(actual)
            shoulder, elbow, hand_root = (world(pose, joint) for joint in (upper, lower, palm))
            assert abs(dist(shoulder, elbow) - .309) < .004 and abs(dist(elbow, hand_root) - .270) < .004
        assert max(anchor_drift) < .0025 and max(wrist_center) < .004 and max(wrist_rotation) < 2.0, (
            side, "Hands stay fixed, with some apparent wrist deformation only where it joins the forearm")
        points[side] = [world(poses[0], rail.joint, point) for point in fingers]
        report[side] = {"maximumHandDriftMm": mm(max(anchor_drift)), "maximumWristDriftMm": mm(max(wrist_center)),
                        "wristOrientationSpanDegrees": round(max(wrist_rotation), 3),
                        "innerFingerCount": len(fingers), "shaftClearanceMm": scaled_range(wrist_gap, 1000)}
    return points, report


def verify_station_clearance(clip, poses, faces, rails, arms, members):
    rail_joints = {rail.joint for rail in rails.values()}
    body = set(clip.joints) - rail_joints
    rendered, indexes = skin_faces(clip, faces, body)
    obstacles = [(limits, box_planes(limits, .0005)) for limits in members]
    tests = {}
    for side, rail in rails.items():
        # Finger wraps on their own rail have a dedicated precise check.
        opposite = rails["L" if side == "R" else "R"].joint
        collision_faces, collision_ids = skin_faces(clip, faces, (body - {arms[side][-1]}) | {opposite})
        tests[side] = collision_faces, collision_ids
    report = {side: [] for side in SIDES}
    for sample, pose in enumerate(poses):
        body_points = {index: skin_point(clip.skin[index], pose) for index in indexes}
        relevant = [(limits, planes) for limits, planes in obstacles if overlaps_box(body_points.values(), limits, .0005)]
        for limits, planes in relevant:
            for face in rendered:
                polygon = [body_points[index] for index in face]
                if overlaps_box(polygon, limits, .0005):
                    assert not clip_polygon(polygon, planes), (
                        "The actual garment clears the fixed rail uprights and floor members", sample / FPS, face)
        for side, rail in rails.items():
            groups, ids = tests[side]
            local = {index: local_point(pose, rail.joint,
                                       body_points[index] if index in body_points else skin_point(clip.skin[index], pose))
                     for index in ids}
            gap = cylinder_gap(local, groups, rail.bounds, rail.radius)
            assert gap > .001, (side, "Only the matching hand contacts this rail", sample / FPS, mm(gap))
            report[side].append(gap)
    return {side: mm(min(values)) for side, values in report.items()}


def verify_motion(clip, poses, phases, arms, legs, rails, rigid, floor):
    ids = clip.indexes
    lower, bottom, press, reset = (phases[name] for name in ("lower", "hold", "press", "reset"))
    positions = [world(pose, ids["Pelvis"]) for pose in poses]
    shoulders = [average([world(pose, arm[0]) for arm in arms.values()]) for pose in poses]
    descent = shoulders[0][1] - shoulders[bottom][1]
    hip_descent = positions[0][1] - positions[bottom][1]
    assert .20 < descent < .48 and .18 < hip_descent < .48, ("Show a full controlled dip", mm(descent), mm(hip_descent))
    for path in (positions, shoulders):
        assert max(abs(value[0]) for value in path) < .013, "The trunk stays between the two rails"
        falls = [a[1] - b[1] for a, b in pairwise(path[lower:bottom + 1])]
        rises = [b[1] - a[1] for a, b in pairwise(path[press:reset + 1])]
        assert min(*falls, *rises) > -.00035 and max(*falls, *rises) < .018, "Lower and press without bouncing"
        assert max(dist(path[index], path[bottom]) for index in range(bottom, press + 1)) < .0025
        assert max(dist(path[index], path[0]) for index in (*range(lower + 1), *range(reset, len(poses)))) < .0025

    torso_pitch, hip_to_feet, foot_gaps = [], [], []
    elbow_angles, wrist_stack, forearm_tilt, knee_angles, hip_angles = ({side: [] for side in SIDES} for _ in range(5))
    shoulder_to_elbow = {side: [] for side in SIDES}
    for sample, pose in enumerate(poses):
        pelvis = positions[sample]
        chest = shoulders[sample]
        trunk = difference(chest, pelvis)
        torso_pitch.append(degrees(atan2(-trunk[2], trunk[1])))
        head = [world(pose, ids[name]) for name in ("Neck", "Head")]
        assert angle_between(pelvis, *head) > 160, "Keep the head and neck in line with the torso"
        pelvis_axis, spine_axis = (rotate(pose[ids[name]][1], (0, 1, 0)) for name in ("Pelvis", "Spine"))
        assert dot(pelvis_axis, spine_axis) > .970
        stance = {}
        for side in SIDES:
            shoulder, elbow, wrist = (world(pose, joint) for joint in arms[side])
            elbow_angles[side].append(angle_between(shoulder, elbow, wrist))
            shoulder_to_elbow[side].append(shoulder[1] - elbow[1])
            forearm = difference(elbow, wrist)
            forearm_tilt[side].append(degrees(atan2(hypot(forearm[0], forearm[2]), abs(forearm[1]))))
            wrist_stack[side].append(abs(forearm[0]))
            assert abs(forearm[0]) < .103, (side, "The elbows track with the wrists between the bars", sample / FPS)
            hip, knee, ankle = stance[side] = tuple(world(pose, joint) for joint in legs[side][:3])
            assert abs(dist(hip, knee) - .395) < .004 and abs(dist(knee, ankle) - .365) < .004
            knee_angles[side].append(angle_between(hip, knee, ankle))
            hip_angles[side].append(angle_between(tuple(a + b for a, b in zip(hip, trunk, strict=True)), hip, knee))
            footwear = [lowest_point(pose, joint, rigid[joint]) - floor for joint in legs[side][-2:] if rigid[joint]]
            assert footwear, (side, "Use the actual rendered shoe rather than an ankle marker")
            feet = min(footwear)
            assert feet > .080, (side, "Shoes stay visibly off the floor throughout the dip", sample / FPS, mm(feet))
            foot_gaps.append(feet)
        for right, left in zip(stance["R"], stance["L"], strict=True):
            assert dist(right, (-left[0], left[1], left[2])) < .004, "Both legs remain quiet and symmetric"
        feet_center = average([stance[side][-1] for side in SIDES])
        hip_to_feet.append(feet_center[2] - pelvis[2])

    assert 0 < torso_pitch[0] < 15 and 15 < torso_pitch[bottom] < 41, (
        "Show an initially upright torso and controlled inclination at the bottom", torso_pitch[0], torso_pitch[bottom])
    for side in SIDES:
        assert 162 < elbow_angles[side][0] <= 180.1 and 78 < elbow_angles[side][bottom] < 105, (
            side, "The dip starts supported on long arms and reaches a controlled near-right angle", elbow_angles[side][0], elbow_angles[side][bottom])
        assert abs(shoulder_to_elbow[side][bottom]) < .080, (
            side, "The bottom stops with the shoulder near the height of the elbow", mm(shoulder_to_elbow[side][bottom]))
        assert max(knee_angles[side]) - min(knee_angles[side]) < 13, (side, "No knee pump or kick supplies momentum")
        assert min(hip_angles[side]) > 155 and max(hip_angles[side]) - min(hip_angles[side]) < 13, (
            side, "The thighs follow the torso without a separate hip swing or kick")
        # Upper arm and forearm should visibly open again during the press.
        extension = [b - a for a, b in pairwise(elbow_angles[side][press:reset + 1])]
        assert min(extension) > -.35 and max(extension) < 4.4
        assert shoulders[0][1] > world(poses[0], rails[side].joint)[1] + .42, "Clearly support the torso above the rails"
    return {"shoulderDescentMm": mm(descent), "hipDescentMm": mm(hip_descent),
            "elbowAnglesDegrees": {side: scaled_range(values) for side, values in elbow_angles.items()},
            "bottomShoulderMinusElbowMm": {side: mm(values[bottom]) for side, values in shoulder_to_elbow.items()},
            "maximumFrontalElbowWristOffsetMm": {side: mm(max(values)) for side, values in wrist_stack.items()},
            "forearmInclinationDegrees": {side: scaled_range(values) for side, values in forearm_tilt.items()},
            "torsoPitchDegrees": scaled_range(torso_pitch), "minimumFootHeightMm": mm(min(foot_gaps)),
            "ankleTravelRelativeToHipMm": mm(max(hip_to_feet) - min(hip_to_feet)),
            "hipAngleDegrees": {side: scaled_range(values) for side, values in hip_angles.items()},
            "kneeAngleDegrees": {side: scaled_range(values) for side, values in knee_angles.items()}}


def verify_balance(clip, poses, phases, arms, legs, grip_points):
    """Approximate the settled posture over the grips; no force claims."""
    ids = clip.indexes
    hull = support_outline([(x, z) for group in grip_points.values() for x, _, z in group])
    measurements = {}
    for name in ("setup", "hold", "press", "reset"):
        pose = poses[phases[name]]
        pelvis, cervicale = (world(pose, ids[joint]) for joint in ("Pelvis", "Neck"))
        skull = world(pose, ids["Head"], (0, .076, 0))
        segments = [(.4346, lerp(cervicale, pelvis, .5138)), (.0694, skull)]
        for side in SIDES:
            shoulder, elbow, palm = (world(pose, joint) for joint in arms[side])
            hip, knee, ankle, toe = (world(pose, joint) for joint in legs[side])
            segments.extend(((.0271, lerp(shoulder, elbow, .5772)), (.0162, lerp(elbow, palm, .4574)),
                             (.0061, world(pose, arms[side][-1], (0, .077, 0))),
                             (.1416, lerp(hip, knee, .4095)), (.0433, lerp(knee, ankle, .4459)),
                             (.0137, lerp(ankle, toe, .52))))
        total = sum(weight for weight, _ in segments)
        projected = tuple(sum(weight * point[axis] for weight, point in segments) / total for axis in (0, 2))
        margin = support_margin(hull, projected)
        assert margin > -.040, (name, "The static avatar mass estimate stays close to the separated hand support", mm(margin))
        measurements[name] = mm(margin)
    return measurements


def hardware_mask(pose, point, back, far, rails, members):
    if any(ray_crosses_box(point, back, far, member) for member in members):
        return True
    for rail in rails.values():
        center = world(pose, rail.joint)
        direction = local_point(pose, rail.joint, tuple(a + b for a, b in zip(center, back, strict=True)))
        local = local_point(pose, rail.joint, point)
        if plate_ray_gap(local, direction, rail, far) < -.00025:
            return True
    return False


def verify_sightlines(clip, poses, phases, views, rails, members, arms, legs, grip_points):
    center, frame, near = views["side"]
    across, vertical, back = frame
    side_visible = {name: 0 for name in ("shoulder", "elbow", "forearm", "knee")}
    for pose in poses:
        shoulder, elbow, wrist = (world(pose, joint) for joint in arms["R"])
        knee = world(pose, legs["R"][1])
        landmarks = {"shoulder": shoulder, "elbow": elbow, "forearm": lerp(elbow, wrist, .55), "knee": knee}
        for name, anchor in landmarks.items():
            guesses = [anchor, *(tuple(a + direction * .010 * b for a, b in zip(anchor, axis, strict=True))
                                  for axis in (across, vertical) for direction in (-1, 1))]
            visible = [not hardware_mask(pose, point, back, dot(back, difference(center, point)) - near, rails, members)
                       for point in guesses]
            assert visible[0] and sum(visible) >= 3, (
                "The Side view reveals the actual elbow bend and suspended body without a rail covering them", name, visible)
            side_visible[name] += sum(visible)

    grip_visible = {}
    for key in ("front", "extra"):
        center, (_, _, back), near = views[key]
        for side in (SIDES if key == "front" else ("R",)):
            # Use frozen vertices on the camera-facing half of the closed
            # grip. The inner edge can remain naturally behind the rail.
            chosen = sorted(set(grip_points[side]), key=lambda point: dot(back, point), reverse=True)[:22]
            hits = 0
            for phase in ("setup", "hold", "reset"):
                pose = poses[phases[phase]]
                hits += sum(not hardware_mask(pose, point, back, dot(back, difference(center, point)) - near, rails, members)
                            for point in chosen)
            assert hits >= 33, (key, side, "Show real closed grip vertices near the hands", hits)
            grip_visible[f"{key}.{side}"] = hits
    return {"sideUnblockedLandmarkProbes": side_visible, "otherUnblockedGripProbes": grip_visible}


def verify_cameras(clip, poses, phases, blended, fixture, rails, members, arms, legs, grip_points):
    asset, ids = clip.asset, clip.indexes
    assert {node["name"] for node in asset.model["nodes"] if "camera" in node} == set(CAMERAS.values())
    bounds = camera_bounds(asset, clip.tracks, [*clip.vertices, *fixture], ids, CAMERAS, duration=DURATION, weighted=blended)
    landmarks = [ids["Head"], ids["Pelvis"], *(joint for limb in (*legs.values(), *arms.values()) for joint in limb)]
    views, margins = {}, {}
    for key, name in CAMERAS.items():
        index = ids[name]
        node = asset.model["nodes"][index]
        view = asset.model["cameras"][node["camera"]]["orthographic"]
        assert abs(view["xmag"] - view["ymag"]) < .00004, "Square authored framing matches the workout card"
        assert not any(target == index for target, _ in clip.tracks)
        center, rotation = poses[0][index]
        frame = tuple(rotate(rotation, axis) for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
        back = frame[-1]
        views[key] = center, frame, view["znear"]
        for pose in poses[::3]:
            assert all(view["znear"] < dot(back, difference(center, world(pose, joint))) < view["zfar"]
                       for joint in landmarks)
        left, bottom, right, top = (bounds[key][edge] for edge in ("left", "bottom", "right", "top"))
        margin = min(view["xmag"] + min(left, -right), view["ymag"] + min(bottom, -top))
        assert margin > .018, (key, "Keep the whole avatar and fixed station inside the real orthographic view", mm(margin))
        margins[key] = mm(margin)
    front, side, extra = (views[key][1][-1] for key in ("front", "side", "extra"))
    assert front[2] < -.89 and abs(front[0]) < .09, "Front shows both parallel grips and arm paths"
    assert side[0] > .84 and -.50 < side[2] < -.05, "Side reveals the dip angle and shoulder travel"
    assert extra[0] > .43 and extra[2] < -.42, "Three-quarter shows the actual closed near grip"
    return bounds, margins, verify_sightlines(clip, poses, phases, views, rails, members, arms, legs, grip_points)


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=20, smooth_skin=True, frame_rate=FPS)
    ids, asset, poses = clip.indexes, clip.asset, clip.poses
    extras = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert extras["form_review"] == "Source-referenced original fixed parallel-bar technique illustration"
    assert {name: phase["start"] for name, phase in extras["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in extras["coach"].values())
    phases = {name: round(time * FPS) for name, time in PHASES.items()}
    arms = {side: [ids[f"{name}.{side}"] for name in ARMS] for side in SIDES}
    legs = {side: [ids[f"{name}.{side}"] for name in LEGS] for side in SIDES}
    faces = mesh_faces(clip)
    rigid = vertices_by_joint(clip.vertices)
    rails, width = load_rails(clip, poses, rigid)
    fixture, members, floor = load_station(clip, poses, rails)
    grip_points, grip_report = actual_grip(clip, poses, faces, arms, rails)
    stroke = verify_motion(clip, poses, phases, arms, legs, rails, rigid, floor)
    balance = verify_balance(clip, poses, phases, arms, legs, grip_points)
    equipment = verify_station_clearance(clip, poses, faces, rails, arms, members)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    bounds, margins, sightlines = verify_cameras(clip, poses, phases, blended, fixture, rails, members, arms, legs, grip_points)
    compressed_size = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed_size < 150 * 1024, ("The clip must fit the serving budget", compressed_size)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "gzipBytes": compressed_size, "sha256": asset.digest, "animationSamples": len(poses),
            "cameraMarginMm": margins, "grips": grip_report, "staticMassProjectionMarginMm": balance,
            "minimumOppositeHandOrBodyToRailMm": equipment, **width, **stroke, **sightlines, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
