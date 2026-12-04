#!/usr/bin/env python3
"""Verify the exported bilateral padded barbell hip thrust against its fixtures.

Technique references:
https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/294.yaml
https://bretcontreras.com/wp-content/uploads/Barbell-Hip-Thrust.pdf#page=2
"""

import argparse
from collections import defaultdict
from dataclasses import dataclass
import gzip
from itertools import pairwise
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_barbell_rdl import bar_surfaces
from verify_bodyweight_squat import sole_patch_areas
from verify_dumbbell_bench_press import world
from verify_dumbbell_goblet_squat import clip_polygon
from verify_flat_barbell_bench_press import prop_geometry
from verify_hinge import verify_hinge_skin
from verify_machine_chest_press import axial_clip, local_point, oriented_angle
from verify_pull_up import edge_axis_distance, mesh_faces, triangle_axis_distance
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point, vertices_by_joint
from verify_reverse_crunch import lowest_point, mm


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/barbell-hip-thrust.glb"
MOTION_ID = "oedb-294"
DURATION, FPS, SAMPLE_RATE = 5.2, 60, 60
PHASES = {"setup": 0, "lift": .55, "hold": 2.05, "lower": 2.50, "reset": 4.65}
CAMERAS = {"front": "Front · foot end", "side": "Side · slightly forward", "extra": "Three-quarter · right"}
BAR = "Barbell"
BENCH = "Fixed padded hip-thrust bench"
GRIP_REACH = .056
SIDES = ("R", "L")
ARM = ("Upper arm", "Forearm", "Palm")
LEG = ("Thigh", "Shin", "Shoe", "Toe contact")


def scaled_range(values, scale=1):
    return [round(scale * end(values), 3) for end in (min, max)]


def difference(a, b):
    return tuple(first - last for first, last in zip(a, b, strict=True))


def average(points):
    return tuple(sum(axis) / len(points) for axis in zip(*points, strict=True))


def dot(a, b):
    return sum(first * last for first, last in zip(a, b, strict=True))


def skin_faces(clip, faces, joints):
    indices = {index for index, bind in enumerate(clip.skin) if all(joint in joints for joint, _, _ in bind)}
    selected = [face for face in faces if indices.issuperset(face)]
    assert selected, "Use the actual rendered avatar surface"
    return selected, {index for face in selected for index in face}


def actual_foot_contact(clip, poses, rigid, legs):
    start = poses[0]
    measurements = {}
    for side in SIDES:
        ankle, foot = legs[side][-2:]
        heel_area, forefoot_area = sole_patch_areas(clip, start, foot)
        assert heel_area + forefoot_area > .005, "Both feet need full sole support"
        points = [point for point in rigid[foot] if abs(world(start, foot, point)[1]) < .00004]
        heel = [point for point in points if point[1] < -.061]
        forefoot = [point for point in points if point[1] > .044]
        assert len(heel) >= 3 and len(forefoot) >= 3, "Measure actual heel and forefoot vertices"
        heel_gap, forefoot_gap, drift = [], [], 0.
        for pose in poses:
            heel_gap.extend(world(pose, foot, point)[1] for point in heel)
            forefoot_gap.extend(world(pose, foot, point)[1] for point in forefoot)
            drift = max(drift, *(dist(world(start, foot, point), world(pose, foot, point)) for point in points))
            assert dist(world(start, ankle), world(pose, ankle)) < .0022
            assert oriented_angle(pose[foot][1], start[foot][1]) < .25
        assert max(map(abs, (*heel_gap, *forefoot_gap))) < .0013 and drift < .0015, (side, "Both ends of each sole stay down")
        measurements[side] = {"heelPatchMm2": round(heel_area * 1e6, 1), "forefootPatchMm2": round(forefoot_area * 1e6, 1),
                              "heelFloorGapMm": scaled_range(heel_gap, 1000), "forefootFloorGapMm": scaled_range(forefoot_gap, 1000),
                              "maximumSolePointDriftMm": mm(drift)}
    spread = world(start, legs["R"][2])[0] - world(start, legs["L"][2])[0]
    assert .18 < spread < .58, "Use a planted bilateral stance"
    return {"footContacts": measurements, "stanceWidthMm": mm(spread)}


def connected_shapes(points, faces):
    """Find each solid of a static fixture, welding color-split duplicates."""
    positions = [tuple(round(value, 6) for value in point) for point in points]
    linked = {point: set() for point in positions}
    for face in faces:
        triangle = tuple(positions[index] for index in face)
        for first, last in pairwise((*triangle, triangle[0])):
            linked[first].add(last)
            linked[last].add(first)
    unseen = set(linked)
    shapes = []
    while unseen:
        pending = [unseen.pop()]
        component = set(pending)
        while pending:
            found = linked[pending.pop()] & unseen
            unseen.difference_update(found)
            component.update(found)
            pending.extend(found)
        shapes.append(tuple((min(axis), max(axis)) for axis in zip(*component, strict=True)))
    return shapes


@dataclass(frozen=True)
class Bench:
    joint: int
    fixture: list
    shapes: list
    pad: tuple
    edge: float


def load_bench(clip, poses, name):
    ids, start = clip.indexes, poses[0]
    joint = ids[name]
    assert all(pose[joint] == start[joint] for pose in poses), "Use a secured stationary bench"
    points, faces = prop_geometry(clip, name)
    surface = [world(start, joint, point) for point in points]
    shapes = connected_shapes(surface, faces)
    top = max(point[1] for point in surface)
    candidates = [solid for solid in shapes if abs(solid[1][1] - top) < .001 and solid[0][1] - solid[0][0] > .24]
    assert .30 < top < .64 and len(candidates) == 1, ("Recover the actual padded bench top", top, candidates)
    pad = candidates[0]
    assert .018 < pad[1][1] - pad[1][0] < .11 and pad[2][1] - pad[2][0] > .27
    pelvis = world(start, ids["Pelvis"])
    edge = min(pad[2], key=lambda z: abs(z - pelvis[2]))
    return Bench(joint, points, shapes, pad, edge)


def box_planes(bounds, margin=0):
    return tuple((tuple(sign if dim == axis else 0 for dim in range(3)), offset - margin)
                 for axis, (low, high) in enumerate(bounds) for sign, offset in ((-1, -low), (1, high)))


def overlaps_box(points, bounds, margin=0):
    return all(max(axis) > low + margin and min(axis) < high - margin
               for axis, (low, high) in zip(zip(*points, strict=True), bounds, strict=True))


def projected_gap(polygon):
    if not polygon:
        return float("inf")
    if len(polygon) == 1:
        return hypot(*polygon[0])
    if len(polygon) == 2:
        return edge_axis_distance(*polygon)
    return min(triangle_axis_distance((polygon[0], left, right)) for left, right in pairwise(polygon[1:]))


def bench_contact(clip, poses, faces, bench, arms):
    ids = clip.indexes
    thorax = ids["Spine"]
    upper_strip = {index for index, bind in enumerate(clip.skin)
                   if len(bind) == 1 and bind[0][0] == thorax and .31 < bind[0][1][1] < .575}
    support_faces = [face for face in faces if upper_strip.issuperset(face)]
    assert len(support_faces) > 16, "Examine the exported scapular pad-contact fabric"
    usable = {index for face in support_faces for index in face}
    upper_body = {ids[name] for name in ("Spine", "Pelvis", "Neck", "Head")}
    upper_body.update(joint for side in SIDES for joint in arms[side])
    torso_faces, torso_indices = skin_faces(clip, faces, upper_body)
    (left, right), (_, top), (rear, front) = bench.pad
    zlow, zhigh = max(rear, bench.edge - .072), min(front, bench.edge + .072)
    top_cut = (((-1, 0, 0), -left), ((1, 0, 0), right), ((0, 0, -1), -zlow), ((0, 0, 1), zhigh))
    interior = box_planes(bench.pad, .0012)
    assert usable.issubset(torso_indices)
    edge_gaps, support_gaps, centers, widths = [], [], [], []
    for sample, pose in enumerate(poses):
        points = {index: skin_point(clip.skin[index], pose) for index in torso_indices}
        for face in torso_faces:
            polygon = [points[index] for index in face]
            if overlaps_box(polygon, bench.pad, .0012):
                assert not clip_polygon(polygon, interior), (
                    "Avatar intersects the padded bench", sample / SAMPLE_RATE, face)

        edge, top_gap = float("inf"), float("inf")
        for face in support_faces:
            polygon = [points[index] for index in face]
            if max(point[0] for point in polygon) < left or min(point[0] for point in polygon) > right:
                continue
            on_edge = axial_clip(polygon, 0, left, right)
            edge = min(edge, projected_gap([(y - top, z - bench.edge) for _, y, z in on_edge]))
            on_top = clip_polygon(polygon, top_cut)
            if on_top:
                top_gap = min(top_gap, *(point[1] - top for point in on_top))
        gap = min(edge, top_gap)
        assert -.0012 < gap < .009, ("Upper-back garment stays against the real bench edge or top", sample / SAMPLE_RATE, mm(gap))
        # Account for the contact rolling through a narrow strip at the front
        # corner rather than slipping off the pad or toward the neck.
        near = [points[index] for index in usable if left <= points[index][0] <= right and
                hypot(points[index][1] - top, points[index][2] - bench.edge) < .037]
        assert near, ("Require rendered scapular vertices near the pivot", sample / SAMPLE_RATE)
        side_a, side_b = min(point[0] for point in near), max(point[0] for point in near)
        assert side_a < -.068 < .068 < side_b, ("Upper back engages the bench on both sides", sample / SAMPLE_RATE)
        widths.append(side_b - side_a)
        centers.append(average(near))
        edge_gaps.append(edge)
        support_gaps.append(gap)
    contact_travel = max(point[2] for point in centers) - min(point[2] for point in centers)
    assert contact_travel < .055, ("The scapular support rolls locally without moving off the bench", mm(contact_travel))
    return {"benchTopHeightMm": mm(top), "scapularSupportGapMm": scaled_range(support_gaps, 1000),
            "scapularEdgeDistanceMm": scaled_range(edge_gaps, 1000),
            "scapularContactForeAftSpanMm": mm(contact_travel), "scapularContactStripWidthMm": scaled_range(widths, 1000)}


@dataclass(frozen=True)
class Bar:
    joint: int
    points: set
    radius: float
    pad_radius: float
    pad_span: tuple
    plates: dict


def load_bar(clip, rigid):
    joint = clip.indexes[BAR]
    points = rigid[joint]
    ends, plates = [], {}
    for side, sign in (("L", -1), ("R", 1)):
        edge = max(sign * x for x, _, _ in points)
        ring = [hypot(y, z) for x, y, z in points if abs(sign * x - edge) < .00004]
        assert .85 < edge < 1.12 and len(ring) >= 20 and max(ring) - min(ring) < .00005
        ends.append(max(ring))
        disk = [point for point in points if sign * point[0] > .54 and hypot(*point[1:]) > .12]
        radius = max(hypot(*point[1:]) for point in disk)
        rim = [point for point in disk if abs(hypot(*point[1:]) - radius) < .001]
        assert .192 < radius < .225 and len(rim) >= 24, "Both actual plate rims appear on the bar"
        assert max(point[0] for point in rim) - min(point[0] for point in rim) > .010
        plates[side] = disk
    radius = sum(ends) / 2
    assert .0138 < radius < .0142 and abs(ends[0] - ends[1]) < .00005, "Recover both shaft rings"

    rings = defaultdict(set)
    for x, y, z in points:
        if abs(x) < .195 and hypot(y, z) > .043:
            rings[round(x, 5)].add((round(y, 6), round(z, 6)))
    pad = []
    for axial, ring in rings.items():
        if len(ring) >= 16:
            radii = [hypot(y, z) for y, z in ring]
            if .048 < min(radii) <= max(radii) < .072 and max(radii) - min(radii) < .00035:
                pad.append((axial, sum(radii) / len(radii)))
    assert len(pad) >= 2, "Recover both actual pad rims, distinct from the grip shaft"
    first, last = min(pad), max(pad)
    assert .23 < last[0] - first[0] < .395 and abs(first[0] + last[0]) < .005
    assert abs(first[1] - last[1]) < .0005
    return Bar(joint, points, radius, max(radius for _, radius in pad), (first[0], last[0]), plates)


def cylinder_gap(points, faces, axial, radius):
    """Use actual triangles inside the finite width of the pad or shaft."""
    low, high = axial
    clearance = float("inf")
    for face in faces:
        triangle = tuple(points[index] for index in face)
        if max(point[0] for point in triangle) < low or min(point[0] for point in triangle) > high:
            continue
        if any(all(sign * point[axis] > radius + clearance for point in triangle)
               for axis in (1, 2) for sign in (-1, 1)):
            continue
        sliced = axial_clip(triangle, 0, low, high)
        clearance = min(clearance, projected_gap([point[1:] for point in sliced]) - radius)
    return clearance


def verify_lap_and_bench_clearance(clip, poses, faces, bar, bench, legs):
    pelvis = clip.indexes["Pelvis"]
    lap = {pelvis, *(leg[0] for leg in legs.values())}
    lap_faces, lap_indices = skin_faces(clip, faces, lap)
    shirt_joints = {clip.indexes[name] for name in ("Spine", "Neck", "Head")}
    shirt_faces, shirt_indices = skin_faces(clip, faces, shirt_joints)
    assert len(lap_faces) > 175, "Check real lap clothing and the upper thigh mesh"
    low, high = bar.pad_span
    clear_plate_lanes = sorted((max(point[0] for point in bar.plates["L"]),
                                min(point[0] for point in bar.plates["R"])))
    hips_under = {"L": (low, -.025), "R": (.025, high)}
    gaps = {side: [] for side in SIDES}
    gear_gap, pad_locations, shirt_gaps = [], [], []
    for sample, pose in enumerate(poses):
        body_points = {index: local_point(pose, bar.joint, skin_point(clip.skin[index], pose))
                       for index in lap_indices | shirt_indices}
        for side, axial in hips_under.items():
            gap = cylinder_gap(body_points, lap_faces, axial, bar.pad_radius)
            assert -.0014 < gap < .008, (side, "Pad follows the real proximal-thigh/lap surface", sample / SAMPLE_RATE, mm(gap))
            gaps[side].append(gap)
        shirt_gap = cylinder_gap(body_points, shirt_faces, bar.pad_span, bar.pad_radius)
        assert shirt_gap > .003, ("The pad stays clear of the trunk above the hip crease", sample / SAMPLE_RATE, mm(shirt_gap))
        shirt_gaps.append(shirt_gap)

        bar_center = world(pose, bar.joint)
        hip_center = average([world(pose, leg[0]) for leg in legs.values()])
        knee_center = average([world(pose, leg[1]) for leg in legs.values()])
        thigh = difference(knee_center, hip_center)
        along_thigh = dot(difference(bar_center, hip_center), thigh) / hypot(*thigh)
        assert -.059 < along_thigh < .165, ("The pad stays at the hip crease instead of rolling down the legs", mm(along_thigh))
        pad_locations.append(along_thigh)

        # All near bench members lie inside the full lateral shaft span. The
        # padded section is also checked with its narrower, measured width.
        closest = float("inf")
        for (x0, x1), (y0, y1), (z0, z1) in bench.shapes:
            points = [local_point(pose, bar.joint, (x, y, z)) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
            assert clear_plate_lanes[0] < min(point[0] for point in points) <= max(point[0] for point in points) < clear_plate_lanes[1], (
                "Bench frame remains between the actual left and right plate lanes", sample / SAMPLE_RATE)
            # Brush clearance uses a convex cross section of each actual box.
            # These four corners are already cyclic around a local shaft slice.
            section = [points[index][1:] for index in (0, 1, 3, 2)]
            shell = bar.pad_radius if min(point[0] for point in points) < high and max(point[0] for point in points) > low else bar.radius
            closest = min(closest, projected_gap(section) - shell)
        assert closest > .003, ("The equipment clears the bench through the full lift", sample / SAMPLE_RATE, mm(closest))
        gear_gap.append(closest)
    return {"lapGapsMm": {side: scaled_range(values, 1000) for side, values in gaps.items()},
            "minimumPadToUpperTorsoMm": mm(min(shirt_gaps)),
            "barPadDistanceTowardKneeMm": scaled_range(pad_locations, 1000), "minimumBarBenchClearanceMm": mm(min(gear_gap))}


def verify_grips(clip, poses, faces, arms, bar):
    results = {}
    for side, sign in zip(SIDES, (1, -1), strict=True):
        upper, lower, palm = arms[side]
        start = poses[0]
        center = local_point(start, bar.joint, world(start, palm, (0, GRIP_REACH, 0)))
        assert .215 < sign * center[0] < .294 and hypot(*center[1:]) < .0016, (
            side, "Hands grasp the shaft beyond the padded area", center)
        grip_faces, grip_indices, fingers = bar_surfaces(clip, faces, bar.joint, palm, center[0], bar.radius)
        local_points = [point for point in fingers if abs(point[0] - center[0]) < .045]
        assert len(local_points) >= 70 and max(point[0] for point in local_points) - min(point[0] for point in local_points) > .035
        axial = (center[0] - .095, center[0] + .095)
        rigid = {index: clip.skin[index][0][1] for index in grip_indices
                 if len(clip.skin[index]) == 1 and clip.skin[index][0][0] == bar.joint}
        stable_faces = [face for face in grip_faces if all(index in rigid for index in face)]
        moving_faces = [face for face in grip_faces if not all(index in rigid for index in face)]
        assert stable_faces and moving_faces, "Measure both rigid grip fingers and the articulated wrist"
        static_gap = cylinder_gap(rigid, stable_faces, axial, bar.radius)
        assert .00015 < static_gap < .004, (side, "Finger triangles encircle the shaft without piercing it", mm(static_gap))
        pad_gap = cylinder_gap(rigid, stable_faces, bar.pad_span, bar.pad_radius)
        moving_indices = {index for face in moving_faces for index in face}
        gap, center_drift, bend = [], [], []
        for sample, pose in enumerate(poses):
            moving = {index: rigid[index] if index in rigid else local_point(pose, bar.joint, skin_point(clip.skin[index], pose))
                      for index in moving_indices}
            actual = min(static_gap, cylinder_gap(moving, moving_faces, axial, bar.radius))
            assert actual > -.00035, (side, "Actual wrist and closed fingers clear the shaft", sample / SAMPLE_RATE, mm(actual))
            nearby_pad = min(pad_gap, cylinder_gap(moving, moving_faces, bar.pad_span, bar.pad_radius))
            assert nearby_pad > .001, (side, "Grip remains outside the hip pad", sample / SAMPLE_RATE, mm(nearby_pad))
            current = local_point(pose, bar.joint, world(pose, palm, (0, GRIP_REACH, 0)))
            drift = dist(current, center)
            assert drift < .0022, (side, "Guide the bar with a stable grip throughout", sample / SAMPLE_RATE, mm(drift))
            shoulder, elbow, wrist = (world(pose, index) for index in (upper, lower, palm))
            assert abs(dist(shoulder, elbow) - .309) < .003 and abs(dist(elbow, wrist) - .270) < .003
            gap.append(actual)
            center_drift.append(drift)
            bend.append(angle_between(shoulder, elbow, wrist))
        results[side] = {"shaftGripGapMm": scaled_range(gap, 1000), "maximumGripDriftMm": mm(max(center_drift)),
                         "elbowAngleDegrees": scaled_range(bend), "gripOffsetMm": mm(center[0])}
    return results


def verify_motion(clip, poses, phases, arms, legs, bar):
    ids = clip.indexes
    start, top, lower, reset = (phases[name] for name in ("lift", "hold", "lower", "reset"))
    hips = [world(pose, ids["Pelvis"]) for pose in poses]
    shaft = [world(pose, bar.joint) for pose in poses]
    lift, bar_lift = hips[top][1] - hips[0][1], shaft[top][1] - shaft[0][1]
    assert .21 < lift < .43 and .21 < bar_lift < .42, ("Hip drive carries the padded bar upward", mm(lift), mm(bar_lift))
    for positions in (hips, shaft):
        assert max(abs(point[0]) for point in positions) < .004, "A bilateral rep remains symmetrical"
        rise = [last[1] - first[1] for first, last in pairwise(positions[start:top + 1])]
        fall = [first[1] - last[1] for first, last in pairwise(positions[lower:reset + 1])]
        assert min(*rise, *fall) > -.0005 and max(*rise, *fall) < .018, "Smooth hip drive and controlled return"
        assert max(fall) <= max(rise) * 1.10, "Lower the load under control"
        hold = [*range(top, lower + 1)]
        rest = [*range(start + 1), *range(reset, len(poses))]
        assert max(dist(positions[index], positions[top]) for index in hold) < .002
        assert max(dist(positions[index], positions[0]) for index in rest) < .002, "Return to the same working position"

    shin_angle = {side: [] for side in SIDES}
    knee_angle = {side: [] for side in SIDES}
    hips_stack, torso_pitch, pelvis_to_torso, knee_tracking, neck_angles = [], [], [], [], []
    plate_clearance = {side: [] for side in SIDES}
    for sample, pose in enumerate(poses):
        transverse = rotate(pose[bar.joint][1], (1, 0, 0))
        assert transverse[0] > .9997 and abs(transverse[1]) < .006, "The shaft stays level and transverse"
        for side in SIDES:
            clearance = lowest_point(pose, bar.joint, bar.plates[side])
            assert clearance > .003, (side, "The loaded working rep keeps both actual plates above the floor", sample / SAMPLE_RATE, mm(clearance))
            plate_clearance[side].append(clearance)

        hip_center = hips[sample]
        shoulder = average([world(pose, arm[0]) for arm in arms.values()])
        forward = difference(shoulder, hip_center)
        torso_pitch.append(degrees(atan2(forward[1], hypot(forward[0], forward[2]))))
        pelvis_axis = rotate(pose[ids["Pelvis"]][1], (0, 1, 0))
        cross = [pelvis_axis[a] * forward[b] - pelvis_axis[b] * forward[a] for a, b in ((0, 1), (0, 2), (1, 2))]
        pelvis_to_torso.append(degrees(atan2(hypot(*cross), dot(pelvis_axis, forward))))
        neck_angles.append(angle_between(shoulder, world(pose, ids["Neck"]), world(pose, ids["Head"])))
        points = {side: [world(pose, joint) for joint in leg[:3]] for side, leg in legs.items()}
        for right, left in zip(points["R"], points["L"], strict=True):
            assert dist(right, (-left[0], left[1], left[2])) < .0035, "Right and left lower limbs move together"
        for side, (hip, knee, ankle) in points.items():
            assert abs(dist(hip, knee) - .395) < .003 and abs(dist(knee, ankle) - .365) < .003
            shin = difference(knee, ankle)
            shin_angle[side].append(degrees(atan2(hypot(shin[0], shin[2]), shin[1])))
            knee_angle[side].append(angle_between(hip, knee, ankle))
            toes = rotate(pose[legs[side][3]][1], (0, 1, 0))
            knee_tracking.append(abs(shin[0] * toes[2] - shin[2] * toes[0]))
        knee_center = average([leg[1] for leg in points.values()])
        hips_stack.append(angle_between(shoulder, hip_center, knee_center))
    assert all(76 < knee_angle[side][top] < 105 and shin_angle[side][top] < 12 for side in SIDES), (
        "Lockout places the knees over planted ankles", {side: (knee_angle[side][top], shin_angle[side][top]) for side in SIDES})
    assert max(knee_tracking) < .055, ("Knees follow the foot direction", mm(max(knee_tracking)))
    assert 33 < torso_pitch[0] < 55 and abs(torso_pitch[top]) < 9 and hips_stack[top] > 164, (
        "Finish with shoulders, hips and knees nearly in line", torso_pitch[0], torso_pitch[top], hips_stack[top])
    assert hips_stack[0] < hips_stack[top] - 34 and max(pelvis_to_torso) < 9 and min(neck_angles) > 160, (
        "Extend the hips rather than hyperextending the lumbar spine or hinging the neck", hips_stack[0], max(pelvis_to_torso), min(neck_angles))
    return {"hipTravelMm": mm(lift), "barTravelMm": mm(bar_lift),
            "hipAngleAtSetupAndHoldDegrees": [round(hips_stack[index], 3) for index in (0, top)],
            "torsoPitchDegrees": scaled_range(torso_pitch), "maximumPelvisToTorsoAngleDegrees": round(max(pelvis_to_torso), 3),
            "kneeAngleAtHoldDegrees": {side: round(values[top], 3) for side, values in knee_angle.items()},
            "shinFromVerticalAtHoldDegrees": {side: round(values[top], 3) for side, values in shin_angle.items()},
            "maximumKneeFromShoePlaneMm": mm(max(knee_tracking)),
            "plateToFloorMm": {side: scaled_range(values, 1000) for side, values in plate_clearance.items()}}


def side_plate_sightlines(clip, poses, bar, bench, legs):
    """Keep the near plate away from the important Side-view landmarks."""
    side_camera = clip.indexes[CAMERAS["side"]]
    bench_contact = (0, bench.pad[1][1], bench.edge)
    scene_back = rotate(poses[0][side_camera][1], (0, 0, 1))
    landmarks = {"hip": [], "knee": [], "bench": [], "lapPad": []}
    for pose in poses:
        bar_center = pose[bar.joint][0]
        direction = local_point(pose, bar.joint, tuple(a + b for a, b in zip(bar_center, scene_back, strict=True)))
        dx, dy, dz = direction
        assert dx > .80, "Side camera views the avatar's right side"
        plate = bar.plates["R"]
        rim = max(hypot(y, z) for _, y, z in plate)
        near, far = min(x for x, _, _ in plate), max(x for x, _, _ in plate)
        hip, knee = legs["R"][:2]
        points = {
            "hip": local_point(pose, bar.joint, world(pose, hip)),
            "knee": local_point(pose, bar.joint, world(pose, knee)),
            "bench": local_point(pose, bar.joint, bench_contact),
            "lapPad": (bar.pad_span[1] * .81, 0, 0),
        }
        for name, (x, y, z) in points.items():
            # Use the measured rim's enclosing cylinder, so even its corners clear the ray.
            enter, exit = (near - x) / dx, (far - x) / dx
            assert 0 < enter < exit
            closest = max(enter, min(exit, -(y * dy + z * dz) / (dy * dy + dz * dz)))
            gap = hypot(y + closest * dy, z + closest * dz) - rim
            landmarks[name].append(gap)
    clearances = {name: mm(min(values)) for name, values in landmarks.items()}
    assert min(clearances.values()) > 3, ("Keep the working hip, knee, padded load and bench visible", clearances)
    return clearances


def verify_cameras(clip, poses, blended, bench):
    asset, ids = clip.asset, clip.indexes
    found = {node["name"] for node in asset.model["nodes"] if "camera" in node}
    assert found == set(CAMERAS.values()), "Each viewing angle has a real named camera"
    fixture = [(bench.joint, point) for point in bench.fixture]
    bounds = camera_bounds(asset, clip.tracks, [*clip.vertices, *fixture], ids, CAMERAS, duration=DURATION, weighted=blended)
    margins, directions = {}, {}
    for key, name in CAMERAS.items():
        index = ids[name]
        node = asset.model["nodes"][index]
        projection = asset.model["cameras"][node["camera"]]["orthographic"]
        assert abs(projection["xmag"] - projection["ymag"]) < .00004, "Orthographic output frames a square card"
        position, rotation = poses[0][index]
        directions[key] = ray = rotate(rotation, (0, 0, -1))
        assert not any(target == index for target, _ in clip.tracks), "Cameras do not move with the demo"
        for pose in poses[::3]:
            points = [world(pose, ids[name]) for name in (BAR, "Head", "Palm.R", "Shin.R", "Shoe.L")]
            points.extend(world(pose, offset, point) for offset, point in fixture)
            assert all(projection["znear"] < dot(ray, difference(point, position)) < projection["zfar"] for point in points)
        left, bottom, right, top = (bounds[key][edge] for edge in ("left", "bottom", "right", "top"))
        margin = min(projection["xmag"] + min(left, -right), projection["ymag"] + min(bottom, -top))
        assert margin > .018, (key, "Full avatar, barbell and bench remain inside the raw image", mm(margin))
        margins[key] = mm(margin)
    front, side, extra = (directions[key] for key in ("front", "side", "extra"))
    assert front[2] > .92 and abs(front[0]) < .08, "The foot-end view shows bilateral stance and grip"
    assert side[0] < -.89 and .08 < side[2] < .42, "The side view reveals the hip and knee position"
    assert extra[0] < -.46 and extra[2] > .47, "The three-quarter view reveals bench and pad placement"
    return bounds, margins


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=19, smooth_skin=True, frame_rate=FPS)
    ids, asset = clip.indexes, clip.asset
    extras = next(node["extras"] for node in asset.model["nodes"]
                  if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert extras["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in extras["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in extras["coach"].values())
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    poses = [asset.sample(clip.tracks, sample / SAMPLE_RATE) for sample in range(round(SAMPLE_RATE * DURATION) + 1)]
    phases = {name: round(seconds * SAMPLE_RATE) for name, seconds in PHASES.items()}
    faces = mesh_faces(clip)
    rigid = vertices_by_joint(clip.vertices)
    arms = {side: [ids[f"{name}.{side}"] for name in ARM] for side in SIDES}
    legs = {side: [ids[f"{name}.{side}"] for name in LEG] for side in SIDES}
    bench = load_bench(clip, poses, BENCH)
    bar = load_bar(clip, rigid)
    feet = actual_foot_contact(clip, poses, rigid, legs)
    stroke = verify_motion(clip, poses, phases, arms, legs, bar)
    grip = verify_grips(clip, poses, faces, arms, bar)
    scapula = bench_contact(clip, poses, faces, bench, arms)
    equipment = verify_lap_and_bench_clearance(clip, poses, faces, bar, bench, legs)
    bounds, margins = verify_cameras(clip, poses, blended, bench)
    sightlines = side_plate_sightlines(clip, poses, bar, bench, legs)
    compressed_size = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed_size < 150 * 1024, ("The clip must fit the serving budget", compressed_size)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "gzipBytes": compressed_size, "sha256": asset.digest,
            "animationSamples": len(clip.poses), "contactSamples": len(poses), "cameraMarginMm": margins,
            "sideLandmarkClearanceMm": sightlines,
            "grips": grip, **feet, **scapula, **stroke, **equipment, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
