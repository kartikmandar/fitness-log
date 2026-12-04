#!/usr/bin/env python3
"""Verify the exported seated Cycling animation and its bicycle contact surfaces.

Technique references:
https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/177.yaml
https://cyclingbc.net/wp-content/uploads/2018/03/Cycling-BC_NCCP_Lets-Ride_v.2018.pdf#page=40
"""

import argparse
from collections import defaultdict
import gzip
from itertools import pairwise
import json
from math import atan2, copysign, degrees, dist, hypot, pi
from pathlib import Path

from verify_ab_wheel_rollout import signed_x_turn
from verify_cable_lat_pulldown import equipment_geometry, grip_surfaces
from verify_dumbbell_bench_press import world
from verify_dumbbell_goblet_squat import clip_polygon, support_area
from verify_hinge import verify_hinge_skin
from verify_machine_chest_press import grip_contact, local_point, oriented_angle
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point, vertices_by_joint
from verify_reverse_crunch import lowest_point


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/cycling.glb"
MOTION_ID = "cycling"
DURATION, FPS, SAMPLE_RATE = 5.0, 30, 60
PHASES = {"setup": 0, "press": 1.2, "return": 3.8}
CAMERAS = {"front": "Front · down the handlebars", "side": "Side · right and elevated",
           "extra": "Three-quarter · right front"}
BODY = ("Pelvis", "Spine", "Neck", "Head")
ARM = ("Upper arm", "Forearm", "Palm")
LEG = ("Thigh", "Shin", "Shoe", "Toe contact")
WHEELS = ("Rear wheel", "Front wheel")
SIDES = ("R", "L")
FRAME, SADDLE = "Bicycle frame", "Bicycle saddle"
FRAME_MESH, WHEEL_MESH, PEDAL_MESH = "Bicycle frame and handlebar", "Bicycle wheels", "Bicycle crank and pedals"


def mm(value):
    return round(1000 * value, 3)


def value_range(values, scale=1, digits=2):
    return [round(scale * end(values), digits) for end in (min, max)]


def verify_fixed_joints(poses, joints):
    start = poses[0]
    drift = max(dist(start[joint][0], pose[joint][0]) for pose in poses for joint in joints)
    twist = max(oriented_angle(start[joint][1], pose[joint][1]) for pose in poses for joint in joints)
    assert drift < .001 and twist < .20, ("Seated position and bar grip should stay steady", mm(drift), twist)
    return {"fixedJointDriftMm": mm(drift), "fixedJointRotationDegrees": round(twist, 3)}


def verify_repeated_gait(poses, joints):
    # Skin contact sampled through any one crank turn applies to every replayed
    # turn only when the exported transforms repeat, including blended frames.
    motion = [(dist(first[joint][0], last[joint][0]), oriented_angle(first[joint][1], last[joint][1]))
              for first, last in zip(poses[:-SAMPLE_RATE], poses[SAMPLE_RATE:], strict=True) for joint in joints]
    drift = max(sample[0] for sample in motion)
    twist = max(sample[1] for sample in motion)
    assert drift < .001 and twist < .15, ("The seated gait repeats each turn", mm(drift), twist)
    return {"gaitRepetitionDriftMm": mm(drift), "gaitRepetitionRotationDegrees": round(twist, 3)}


def verify_rate(turns, forward, multiplier):
    expected = forward * multiplier * 2 * pi / SAMPLE_RATE
    error = max(abs(step - expected) for step in turns)
    assert error < .003, ("Each axle should rotate in the forward direction at a steady cadence", degrees(error))
    laps = sum(turns) / (forward * 2 * pi)
    assert abs(laps - DURATION * multiplier) < .003, ("Rotation must close the complete loop", laps)
    return round(laps, 4), round(degrees(error), 4)


def pedal_orbits(clip, poses, forward):
    crank = [clip.indexes[f"Crank.{side}"] for side in SIDES]
    pedal = [clip.indexes[f"Pedal.{side}"] for side in SIDES]
    axes = [world(poses[0], joint) for joint in crank]
    assert dist(axes[0][1:], axes[1][1:]) < .001, "Both cranks share a bottom bracket axis"
    paths = [[], []]
    widest_error, max_opposition = 0., 0.
    for pose in poses:
        assert all(dist(world(pose, joint), center) < .001 for joint, center in zip(crank, axes, strict=True))
        points = [world(pose, joint) for joint in pedal]
        assert .205 < abs(points[0][0] - points[1][0]) < .48, "Show distinct right and left pedaling lanes"
        vectors = [tuple(end - center for end, center in zip(point[1:], axis[1:], strict=True))
                   for point, axis in zip(points, axes, strict=True)]
        for path, vector in zip(paths, vectors, strict=True):
            path.append(vector)
            widest_error = max(widest_error, abs(hypot(*vector) - .170))
        max_opposition = max(max_opposition, hypot(*(sum(pair) for pair in zip(*vectors, strict=True))))
    assert widest_error < .0015 and max_opposition < .0015, ("Opposed 170 mm pedal crank orbits", mm(widest_error),
                                                               mm(max_opposition))
    for index, path in enumerate(paths):
        phase = [atan2(y * next_z - z * next_y, y * next_y + z * next_z)
                 for (y, z), (next_y, next_z) in pairwise(path)]
        verify_rate(phase, forward, 1)
        crank_turns = [signed_x_turn(first[crank[index]][1], last[crank[index]][1])
                       for first, last in pairwise(poses)]
        verify_rate(crank_turns, forward, 1)
        x = world(poses[0], pedal[index])[0]
        assert max(abs(world(pose, pedal[index])[0] - x) for pose in poses) < .001, "Pedals must not drift sideways"
    return {"crankTurns": 5, "crankRadiusMm": 170, "crankRadiusMaximumErrorMm": mm(widest_error),
            "maximumPedalOppositionErrorMm": mm(max_opposition)}


def verify_leg_path(clip, poses, side, forward):
    leg = [clip.indexes[f"{name}.{side}"] for name in LEG]
    pedal = clip.indexes[f"Pedal.{side}"]
    elbow = clip.indexes[f"Forearm.{side}"]
    shoulder = clip.indexes[f"Upper arm.{side}"]
    wrist = clip.indexes[f"Palm.{side}"]
    arm_points = [world(poses[0], joint) for joint in (shoulder, elbow, wrist)]
    assert abs(dist(*arm_points[:2]) - .309) < .004 and abs(dist(*arm_points[1:]) - .270) < .004
    elbow_angle = angle_between(*arm_points)
    assert 95 < elbow_angle < 175, ("The elbows should retain a relaxed bend", side, elbow_angle)

    flexion, pitch, pedal_height, pedal_forward, lane_offset, knee_forward = [], [], [], [], [], []
    for pose in poses:
        hip, knee, ankle, forefoot = (world(pose, joint) for joint in leg)
        assert abs(dist(hip, knee) - .395) < .003 and abs(dist(knee, ankle) - .365) < .003, (
            "Thigh and shank lengths stay physical between authored frames", side, dist(hip, knee), dist(knee, ankle))
        assert abs(knee[0] - hip[0]) < .115 and abs(knee[0] - ankle[0]) < .090, "Keep each knee in its pedaling lane"
        lane_offset.append(abs(knee[0] - ankle[0]))
        flexion.append(180 - angle_between(hip, knee, ankle))
        longitudinal = forward * (forefoot[2] - ankle[2])
        assert longitudinal > .090, "The rider's feet point in the direction of travel"
        pitch.append(degrees(atan2(forefoot[1] - ankle[1], longitudinal)))
        axle = world(pose, pedal)
        pedal_height.append(axle[1])
        pedal_forward.append(forward * axle[2])
        knee_forward.append(forward * (knee[2] - axle[2]))

    # Check every bottom and top dead center, including when a turn straddles the seam.
    bottom = min(pedal_height)
    top = max(pedal_height)
    bottom_flexion = [angle for angle, height in zip(flexion, pedal_height, strict=True) if height - bottom < .00025]
    top_flexion = [angle for angle, height in zip(flexion, pedal_height, strict=True) if top - height < .00025]
    assert min(bottom_flexion) >= 25 and max(bottom_flexion) <= 35, ("Bottom-stroke knee flexion", side, bottom_flexion)
    assert min(flexion) > 18 and 72 < min(top_flexion) <= max(top_flexion) < 133, ("Knee sweep", side, value_range(flexion))
    assert max(pitch) - min(pitch) > 3 and max(pitch) - min(pitch) < 28, ("Ankle pitch", side, value_range(pitch))
    assert max(map(abs, pitch)) < 30 and max(abs(last - first) for first, last in pairwise(pitch)) < 2.2
    crank_forward = max(pedal_forward)
    knee_over_axle = [offset for offset, position in zip(knee_forward, pedal_forward, strict=True)
                      if crank_forward - position < .00025]
    assert max(map(abs, knee_over_axle)) < .060, ("The knee is roughly over the forward horizontal axle", side)
    return {"bottomKneeFlexionDegrees": value_range(bottom_flexion), "topKneeFlexionDegrees": value_range(top_flexion),
            "kneeFlexionDegrees": value_range(flexion), "shoePitchDegrees": value_range(pitch),
            "maximumKneeToAnkleLateralOffsetMm": mm(max(lane_offset)),
            "kneeOffsetAtForwardAxleMm": value_range(knee_over_axle, 1000), "elbowAngleDegrees": round(elbow_angle, 2)}


def visible_rotating_parts(clip, poses, wheels):
    rear, front = (world(poses[0], clip.indexes[name]) for name in WHEELS)
    forward = copysign(1, front[2] - rear[2])
    assert 1.10 < abs(front[2] - rear[2]) < 1.12 and abs(front[0] - rear[0]) < .001
    assert abs(front[1] - .337) < .001 and abs(rear[1] - .337) < .001
    metrics = {}
    points = vertices_by_joint(wheels)
    for name in WHEELS:
        index = clip.indexes[name]
        start = poses[0][index]
        vertices = points[index]
        radial = [hypot(y - start[0][1], z - start[0][2]) for _, y, z in
                  (world(poses[0], index, point) for point in vertices)]
        radius = max(radial)
        assert len([point for point in radial if abs(point - radius) < .002]) >= 24 and .335 < radius < .339
        assert max(dist(pose[index][0], start[0]) for pose in poses) < .001, "Wheel hubs stay fixed in the tracking view"
        ground = [lowest_point(pose, index, vertices) for pose in poses]
        assert -.0012 < min(ground) <= max(ground) < .0045, ("Rolling tire clearance", name, value_range(ground, 1000))
        turns = [signed_x_turn(first[index][1], last[index][1]) for first, last in pairwise(poses)]
        revolutions, rate_error = verify_rate(turns, forward, 2)
        metrics[name] = {"radiusMm": mm(radius), "turns": revolutions, "maxCadenceStepErrorDegrees": rate_error,
                         "floorGapMm": value_range(ground, 1000)}
    return forward, metrics


def planar_triangles(points, faces, height, tolerance=.00025):
    """Recover actual planar support polygons in coordinates with axis 1 up."""
    triangles = []
    for face in faces:
        if not all(index in points for index in face):
            continue
        triangle = tuple(points[index] for index in face)
        if max(abs(point[1] - height) for point in triangle) >= tolerance or support_area(triangle) < 1e-8:
            continue
        center = tuple(sum(axis) / 3 for axis in zip(*triangle, strict=True))
        planes = []
        for first, last in pairwise((*triangle, triangle[0])):
            a, b = first[2] - last[2], last[0] - first[0]
            distance = a * first[0] + b * first[2]
            if a * center[0] + b * center[2] > distance:
                a, b, distance = -a, -b, -distance
            planes.append(((a, 0, b), distance))
        triangles.append(planes)
    assert triangles, "Require the rendered contact plane rather than a marker or a guessed box"
    return triangles


def sole_support(sole, faces, surfaces, plane, contact_band):
    """Measure the rendered shoe or clothing where it overlaps the real support face."""
    gap, area = float("inf"), 0.
    for face in faces:
        triangle = tuple(sole[index] for index in face)
        if min(point[1] for point in triangle) > plane + contact_band:
            continue
        for footprint in surfaces:
            overlap = clip_polygon(triangle, footprint)
            if not overlap or support_area(overlap) <= 1e-9:
                continue
            gap = min(gap, *(point[1] - plane for point in overlap))
            patch = clip_polygon(overlap, (((0, 1, 0), plane + contact_band),))
            area += support_area(patch)
    return gap, area


def avatar_region(clip, faces, joints):
    bindings = {index: bind for index, bind in enumerate(clip.skin)
                if all(joint in joints for joint, _, _ in bind)}
    return bindings, [face for face in faces if bindings.keys() >= set(face)]


def verify_pedal_contact(clip, poses, avatar_faces, pedal_mesh, pedal_faces, side):
    pedal = clip.indexes[f"Pedal.{side}"]
    shoe, toe = (clip.indexes[f"{name}.{side}"] for name in LEG[-2:])
    # Pedal local Y points along the foot. Its local Z is the platform normal.
    platform = {index: (x, z, y) for index, (joint, (x, y, z)) in enumerate(pedal_mesh) if joint == pedal}
    assert len(platform) >= 8
    plane = max(point[1] for point in platform.values())
    assert abs(plane - .014) < .001, ("Expected the measured pedal top plane", side, mm(plane))
    footprint = [point for point in platform.values() if abs(plane - point[1]) < .00025]
    assert max(point[0] for point in footprint) - min(point[0] for point in footprint) > .070
    assert max(point[2] for point in footprint) - min(point[2] for point in footprint) > .085
    surfaces = planar_triangles(platform, pedal_faces, plane)
    sole_bindings, sole_faces = avatar_region(clip, avatar_faces, {shoe, toe})
    assert len(sole_faces) > 85, "Check a continuous skin surface across the forefoot and toe"

    start = poses[0]
    relative = [local_point(pose, pedal, world(pose, shoe)) for pose in poses]
    drift = max(dist(point, relative[0]) for point in relative)
    assert drift < .0015, ("Each ankle stays registered to its own pedal", side, mm(drift))
    assert all(abs(x) < .003 and .084 < z < .095 and -.122 < y < -.107 for x, y, z in relative), (
        "The pedal sits under the rendered ball of the foot", side, relative[0])
    first_foot = local_point(start, pedal, world(start, toe))
    toe_drift = max(dist(local_point(pose, pedal, world(pose, toe)), first_foot) for pose in poses)
    assert toe_drift < .002, ("The foot must not rotate away from the pedal", side, mm(toe_drift))

    # Every turn has the same foot-to-platform transform. Check every authored and
    # interpolated pose in a full turn against the actual exported triangles.
    gaps, areas = [], []
    for pose in poses[:SAMPLE_RATE + 1]:
        points = {}
        for index, bind in sole_bindings.items():
            x, y, z = local_point(pose, pedal, skin_point(bind, pose))
            points[index] = (x, z, y)
        gap, area = sole_support(points, sole_faces, surfaces, plane, .0025)
        gaps.append(gap)
        areas.append(area)
    assert -.0008 < min(gaps) <= max(gaps) < .0025 and min(areas) > .00028, (
        "The visible sole must stay supported without entering the pedal", side, value_range(gaps, 1000), min(areas))
    return {"gapMm": value_range(gaps, 1000), "minimumContactAreaMm2": round(min(areas) * 1e6, 1),
            "ankleToPedalDriftMm": mm(drift), "toeToPedalDriftMm": mm(toe_drift)}


def verify_saddle(clip, poses, avatar_faces, saddle, saddle_faces):
    frame = clip.indexes[FRAME]
    assert {joint for joint, _ in saddle} == {frame}, "The saddle stays fixed to the bicycle frame"
    surface_points = {index: world(poses[0], joint, point) for index, (joint, point) in enumerate(saddle)}
    plane = max(point[1] for point in surface_points.values())
    assert abs(plane - .916) < .001, "Recover the visible saddle crown height"
    surfaces = planar_triangles(surface_points, saddle_faces, plane)
    stationary, stationary_faces = avatar_region(clip, avatar_faces, {clip.indexes["Pelvis"]})
    start = {index: skin_point(bind, poses[0]) for index, bind in stationary.items()}
    gap, area = sole_support(start, stationary_faces, surfaces, plane, .004)
    assert -.0008 < gap < .004 and area > .000035, ("The stationary pelvis garment must meet the saddle", mm(gap), area)

    # The upper legs and pelvis form one continuous garment. The blended seams
    # carry some of the visible support contour behind the stationary contact.
    joints = {clip.indexes[name] for name in ("Pelvis", "Thigh.R", "Thigh.L")}
    seat_skin, skin_faces = avatar_region(clip, avatar_faces, joints)
    pelvis_back = world(poses[0], clip.indexes["Pelvis"])[2] - .004
    rear = [(*surface, ((0, 0, -1), -pelvis_back)) for surface in surfaces]
    riding_gaps, riding_areas, rear_gaps, rear_areas = [], [], [], []
    for pose in poses[:SAMPLE_RATE + 1]:
        points = {index: skin_point(bind, pose) for index, bind in seat_skin.items()}
        clearance, patch = sole_support(points, skin_faces, surfaces, plane, .008)
        rear_clearance, rear_patch = sole_support(points, skin_faces, rear, plane, .008)
        riding_gaps.append(clearance)
        riding_areas.append(patch)
        rear_gaps.append(rear_clearance)
        rear_areas.append(rear_patch)
    assert -.0008 < min(riding_gaps) <= max(riding_gaps) < .004 and min(riding_areas) > .00042, (
        "The continuous garment stays supported without entering the saddle", value_range(riding_gaps, 1000), min(riding_areas))
    assert -.0008 < min(rear_gaps) <= max(rear_gaps) < .004 and min(rear_areas) > .00020, (
        "The saddle supports the posterior garment throughout the cycle", value_range(rear_gaps, 1000), min(rear_areas))
    return {
        "saddleHeightMm": mm(plane),
        "stationaryPelvis": {"gapMm": mm(gap), "areaMm2": round(area * 1e6, 1), "areaBandMm": 4},
        "garment": {"gapMm": value_range(riding_gaps, 1000), "areaMm2": value_range(riding_areas, 1e6), "areaBandMm": 8},
        "posteriorGarment": {"gapMm": value_range(rear_gaps, 1000), "areaMm2": value_range(rear_areas, 1e6), "areaBandMm": 8},
    }


def handle_grip_section(pose, frame, points, sign, forward):
    """Fit each cylindrical rubber grip from both of its exported end rims."""
    rings = defaultdict(set)
    for x, y, z in points:
        if .11 < sign * x < .29 and abs(hypot(y - 1.017, z - forward * .585) - .016) < .0008:
            rings[round(x, 5)].add((round(y, 6), round(z, 6)))
    ends = []
    for x, rim in rings.items():
        if len(rim) < 12:
            continue
        y, z = (sum(axis) / len(rim) for axis in zip(*rim, strict=True))
        radii = [hypot(a - y, b - z) for a, b in rim]
        if max(radii) - min(radii) < .0002:
            ends.append((x, y, z, sum(radii) / len(radii)))
    assert len(ends) >= 2, "Require the two actual handle-grip rims"
    first, last = min(ends), max(ends)
    assert .110 < last[0] - first[0] < .145 and dist(first[1:3], last[1:3]) < .0004
    radius = (first[3] + last[3]) / 2
    world_center = tuple((a + b) / 2 for a, b in zip(first[:3], last[:3], strict=True))
    assert abs(sign * world_center[0] - .193) < .016
    center = local_point(pose, frame, world_center)
    low, high = (local_point(pose, frame, end[:3]) for end in (first, last))
    axis = max(range(3), key=lambda coordinate: abs(high[coordinate] - low[coordinate]))
    radial_axes = tuple(coordinate for coordinate in range(3) if coordinate != axis)
    assert dist(tuple(low[i] for i in radial_axes), tuple(high[i] for i in radial_axes)) < .0005
    return world_center, (center, radius, tuple(sorted((low[axis], high[axis]))), radial_axes), axis


def verify_handle_grips(clip, pose, avatar_faces, frame_mesh, forward):
    frame = clip.indexes[FRAME]
    assert {joint for joint, _ in frame_mesh} == {frame}, "The grips and frame are one stable piece"
    points = [world(pose, joint, point) for joint, point in frame_mesh]
    metrics = {}
    for side, sign in zip(SIDES, (1, -1), strict=True):
        center, shaft, axis = handle_grip_section(pose, frame, points, sign, forward)
        palm = clip.indexes[f"Palm.{side}"]
        anchor = world(pose, palm, (0, .066, 0))
        assert hypot(anchor[1] - center[1], anchor[2] - center[2]) < .002 and abs(anchor[0] - center[0]) < .018
        digits, cuff = [grip_contact(clip, pose, frame, part, shaft, axis)
                        for part in grip_surfaces(clip, avatar_faces, palm, palm)]
        clearance = min(digits[1], cuff[1])
        wrap = max(min(a, b) for a, b in zip(digits[0], cuff[0], strict=True))
        assert -.003 < clearance < .006 and wrap < .007, ("The hand must wrap the grip", side, mm(clearance), mm(wrap))
        metrics[side] = {"gripRadiusMm": mm(shaft[1]), "handClearanceMm": mm(clearance), "wrapGapMm": mm(wrap)}
    return metrics


def verify_frame_and_cranks(clip, pose, frame_mesh, drive_mesh):
    ids = clip.indexes
    fixed = [world(pose, joint, point) for joint, point in frame_mesh]
    assert min(point[1] for point in fixed) > .09, "The static frame clears the floor"
    for wheel in WHEELS:
        center = world(pose, ids[wheel])
        for sign in (-1, 1):
            dropout = [point for point in fixed if .034 < sign * (point[0] - center[0]) < .075]
            assert min(dist(point[1:], center[1:]) for point in dropout) < .013, "The mesh fork and stays reach their hub"

    for side in SIDES:
        crank, pedal = (ids[f"{name}.{side}"] for name in ("Crank", "Pedal"))
        arm = [world(pose, joint, point) for joint, point in drive_mesh if joint == crank]
        base, spindle = (world(pose, joint) for joint in (crank, pedal))
        assert abs(base[1] - .305) < .001 and abs(base[2]) < .001
        assert min(dist(point, base) for point in arm) < .017, "The visible arm starts at the bracket"
        assert min(dist(point[1:], spindle[1:]) for point in arm) < .017, "The visible arm reaches its pedal axle"


def verify_cameras(clip, poses, forward, rigid, weighted):
    asset, ids = clip.asset, clip.indexes
    assert {node["name"] for node in asset.model["nodes"] if "camera" in node} == set(CAMERAS.values())
    bounds = camera_bounds(asset, clip.tracks, rigid, ids, CAMERAS, duration=DURATION, weighted=weighted)
    names = (*WHEELS, "Pelvis", "Head", "Palm.R", "Palm.L", "Shin.R", "Shin.L", "Shoe.R", "Shoe.L")
    focus = [ids[name] for name in names]
    start, directions, margins = poses[0], {}, {}
    for key, name in CAMERAS.items():
        index = ids[name]
        node = asset.model["nodes"][index]
        projection = asset.model["cameras"][node["camera"]]["orthographic"]
        center, rotation = start[index]
        direction = directions[key] = rotate(rotation, (0, 0, -1))
        assert not any(target == index for target, _ in clip.tracks), "The cameras are fixed"
        for pose in poses:
            for joint in focus:
                depth = sum(ray * (point - origin) for ray, point, origin in zip(direction, world(pose, joint), center))
                assert projection["znear"] < depth < projection["zfar"]
        left, bottom, right, top = (bounds[key][edge] for edge in ("left", "bottom", "right", "top"))
        margin = min(projection["xmag"] + min(left, -right), projection["ymag"] + min(bottom, -top))
        assert margin > .018, ("The whole model needs room in the exported perspective", name, mm(margin))
        margins[key] = mm(margin)
    front, side, extra = (directions[key] for key in ("front", "side", "extra"))
    assert abs(front[0]) < .12 and -forward * front[2] > .82, "Front views the rider head-on down the handlebars"
    assert side[0] < -.90 and -.37 < side[1] < -.045 and abs(side[2]) < .21, "Side shows the knee and foot angle"
    assert extra[0] < -.25 and -forward * extra[2] > .32, "Three-quarter shows depth and both hands"
    return bounds, margins


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=25, smooth_skin=True, frame_rate=FPS)
    asset, ids = clip.asset, clip.indexes
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    poses = [asset.sample(clip.tracks, sample / SAMPLE_RATE) for sample in range(round(SAMPLE_RATE * DURATION) + 1)]
    frame, _ = equipment_geometry(clip, mesh_name=FRAME_MESH)
    wheels, _ = equipment_geometry(clip, mesh_name=WHEEL_MESH)
    drive, drive_faces = equipment_geometry(clip, mesh_name=PEDAL_MESH)
    saddle, saddle_faces = equipment_geometry(clip, mesh_name=SADDLE)
    forward, wheel_metrics = visible_rotating_parts(clip, poses, wheels)
    verify_frame_and_cranks(clip, poses[0], frame, drive)
    crank_metrics = pedal_orbits(clip, poses, forward)
    fixed = [ids[name] for name in (*BODY, FRAME, *(f"{name}.{side}" for name in ARM for side in SIDES))]
    body_metrics = verify_fixed_joints(poses, fixed)
    gait_metrics = verify_repeated_gait(poses, [ids[f"{name}.{side}"] for side in SIDES for name in LEG])
    avatar_faces = mesh_faces(clip)
    foot_metrics = {side: verify_pedal_contact(clip, poses, avatar_faces, drive, drive_faces, side) for side in SIDES}
    leg_metrics = {side: verify_leg_path(clip, poses, side, forward) for side in SIDES}
    saddle_metrics = verify_saddle(clip, poses, avatar_faces, saddle, saddle_faces)
    grip_metrics = verify_handle_grips(clip, poses[0], avatar_faces, frame, forward)

    rider_surfaces = vertices_by_joint(clip.vertices)
    clearance = min(lowest_point(pose, joint, points) for pose in poses[:SAMPLE_RATE + 1]
                    for joint, points in rider_surfaces.items())
    assert clearance > .105, ("The rider's shoes remain above the floor", mm(clearance))
    bounds, margins = verify_cameras(clip, poses, forward, clip.vertices + frame + wheels + drive + saddle, blended)
    compressed_size = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed_size < 150 * 1024, ("The clip must fit the serving budget", compressed_size)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "gzipBytes": compressed_size, "sha256": asset.digest,
            "animationSamples": len(clip.poses), "contactSamples": len(poses), "wheelMetrics": wheel_metrics,
            "legMetrics": leg_metrics, "footContact": foot_metrics, "saddleContact": saddle_metrics,
            "handleGrips": grip_metrics, "riderFloorClearanceMm": mm(clearance), "cameraMarginMm": margins,
            **crank_metrics, **body_metrics, **gait_metrics, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
