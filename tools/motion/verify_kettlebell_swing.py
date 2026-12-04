#!/usr/bin/env python3
"""Verify the exported hip-hinge, two-hand, chest-height Kettlebell Swing.

Technique references:
https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/960.yaml
https://www.acefitness.org/continuing-education/certified/january-2025/8788/the-ace-do-it-better-series-the-two-handed-kettlebell-swing/
https://www.acefitness.org/resources/pros/expert-articles/5269/how-to-get-started-with-kettlebells/
"""

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import gzip
from itertools import pairwise
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_bodyweight_squat import sole_patch_areas
from verify_cable_lat_pulldown import equipment_geometry
from verify_dumbbell_bench_press import world
from verify_dumbbell_goblet_squat import clip_polygon
from verify_hinge import verify_hinge_skin
from verify_machine_chest_press import grip_contact, local_point, oriented_angle
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, combine, load_repetition, multiply, rotate, skin_point, vertices_by_joint
from verify_reverse_crunch import lowest_point, mm


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/kettlebell-swing.glb"
MOTION_ID = "oedb-960"
DURATION, FPS, SAMPLE_RATE = 4.8, 60, 60
PHASES = {"setup": 0, "hike": .45, "drive": .90, "float": 1.55, "lower": 1.72,
          "drive_again": 2.25, "float_again": 2.90, "lower_again": 3.07, "park": 3.60, "reset": 4.32}
CAMERAS = {"front": "Front · centered", "side": "Side · slightly forward", "extra": "Three-quarter · right"}
SIDES = ("R", "L")
ARM = ("Upper arm", "Forearm", "Palm")
LEG = ("Thigh", "Shin", "Shoe", "Toe contact")
GRIP, HANDLE, BODY = "Kettlebell grip", "Kettlebell handle", "Kettlebell body"


def scaled_range(values, scale=1):
    return [round(scale * end(values), 3) for end in (min, max)]


def average(points):
    return tuple(sum(axis) / len(points) for axis in zip(*points, strict=True))


def difference(a, b):
    return tuple(first - last for first, last in zip(a, b, strict=True))


def dot(a, b):
    return sum(first * last for first, last in zip(a, b, strict=True))


def cross(a, b):
    return a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]


def verify_closed(points, faces, label):
    edges = Counter(tuple(sorted((a, b))) for face in faces for a, b in pairwise((*face, face[0])))
    assert len({index for face in faces for index in face}) == len(points), (label, "unreferenced shape vertices")
    assert edges and set(edges.values()) == {2}, (label, "open or nonmanifold shell")
    neighbors = defaultdict(list)
    for first, last in edges:
        neighbors[first].append(last)
        neighbors[last].append(first)
    visited, remaining = set(), [0]
    while remaining:
        index = remaining.pop()
        if index not in visited:
            visited.add(index)
            remaining.extend(neighbors[index])
    assert len(visited) == len(points), (label, "the shape must be continuous")


@dataclass(frozen=True)
class BellBody:
    center: tuple
    planes: list
    limits: tuple


def fit_body(points, faces):
    """Use supporting faces of the actual bell mesh as a convex collision boundary."""
    verify_closed(points, faces, "Kettlebell body")
    center = average(points)
    limits = tuple((min(axis), max(axis)) for axis in zip(*points, strict=True))
    dimensions = [high - low for low, high in limits]
    assert all(.095 < measure < .32 for measure in dimensions), ("Require a three-dimensional bell body", dimensions)
    assert max(dimensions) / min(dimensions) < 1.9, "The weight has a compact round body"
    limits_by_axis = {}
    for face in faces:
        first, second, third = (points[index] for index in face)
        normal = cross(difference(second, first), difference(third, first))
        scale = hypot(*normal)
        assert scale > 1e-8, "The equipment mesh has no degenerate faces"
        normal = tuple(axis / scale for axis in normal)
        bound = dot(normal, first)
        if dot(normal, center) > bound:
            normal, bound = tuple(-axis for axis in normal), -bound
        outer = max(dot(normal, point) for point in points)
        if outer <= bound + .0002:
            limits_by_axis[tuple(round(axis, 5) for axis in normal)] = (normal, outer)
    assert len(limits_by_axis) >= 16, "Recover the flat base and curved shell of the kettlebell"
    return BellBody(center, list(limits_by_axis.values()), limits)


def fit_handle(points, faces):
    """Recover the straight transverse grip from repeated circular mesh sections."""
    verify_closed(points, faces, "Kettlebell handle")
    middle = [point[1:] for point in points if abs(point[0]) < .001]
    assert len(middle) >= 10, "The handle has a visible central cross section"
    central = average(middle)
    central_radius = sum(dist(point, central) for point in middle) / len(middle)
    assert .009 < central_radius < .026
    rings = []
    last_x = float("-inf")
    # The rings joining the curved ends can tilt by a few degrees. Recover
    # each whole section without pretending those vertices share one exact X.
    for point in sorted(point for point in points if dist(point[1:], central) < central_radius + .010):
        if point[0] - last_x > .0017:
            rings.append([])
        rings[-1].append(point)
        last_x = point[0]
    candidates = []
    for ring in rings:
        if len(ring) < 10:
            continue
        x, y, z = average(ring)
        radii = [dist(point[1:], (y, z)) for point in ring]
        radius = sum(radii) / len(radii)
        if abs(radius - central_radius) < .00035 and max(radii) - min(radii) < .00024:
            candidates.append((x, y, z, radius))
    pairs = [(first, last) for first in candidates for last in candidates
             if first[0] < -.025 and last[0] > .025 and dist(first[1:3], last[1:3]) < .001
             and abs(first[3] - last[3]) < .00025 and abs(first[0] + last[0]) < .008]
    assert pairs, "Require the two actual cross sections of the transverse grip"
    first, last = max(pairs, key=lambda pair: pair[1][0] - pair[0][0])
    assert .135 < last[0] - first[0] < .31, ("Two hands have usable space on the straight grip", first, last)
    center = average((first[:3], last[:3]))
    return center, (first[3] + last[3]) / 2, (first[0], last[0]), (1, 2)


def verify_handle_mounts(body, handle, shaft):
    """Both horns should reach the body and leave an open gripping aperture."""
    center, radius, ends, _ = shaft
    # The greatest signed separation from a supporting face is a lower bound
    # on the opening between the shaft and the convex body shell.
    separation = max(dot(normal, center) - bound for normal, bound in body.planes)
    assert separation - radius > .032, ("Keep a clear aperture between shaft and bell", mm(separation - radius))
    assert abs(center[0] - body.center[0]) < .004
    for sign in (-1, 1):
        horn = [point for point in handle if sign * point[0] > .027]
        bond = min(max(dot(normal, point) - bound for normal, bound in body.planes) for point in horn)
        assert bond < .0025, ("Each end of the handle reaches the bell body", sign, mm(bond))
    assert ends[1] > .06 and ends[0] < -.06
    return mm(separation - radius)


def ranges(points):
    return tuple((min(axis), max(axis)) for axis in zip(*points, strict=True))


def boxes_overlap(first, last, slack):
    return all(low_a <= high_b + slack and low_b <= high_a + slack
               for (low_a, high_a), (low_b, high_b) in zip(first, last, strict=True))


@dataclass(frozen=True)
class Triangle:
    points: tuple
    limits: tuple
    edges: tuple
    axes: tuple


def triangle(points):
    edges = tuple(difference(last, first) for first, last in pairwise((*points, points[0])))
    normal = cross(edges[0], edges[1])
    return Triangle(points, ranges(points), edges, (normal, *(cross(normal, edge) for edge in edges)))


def separated(first, last, clearance):
    """A separating axis with the given gap bounds true triangle distance."""
    axes = (*first.axes, *last.axes, *(cross(a, b) for a in first.edges for b in last.edges))
    for axis in axes:
        norm = hypot(*axis)
        if norm < 1e-10:
            continue
        a = [dot(axis, point) for point in first.points]
        b = [dot(axis, point) for point in last.points]
        if min(a) - max(b) > clearance * norm or min(b) - max(a) > clearance * norm:
            return True
    return False


@dataclass(frozen=True)
class HandleBranch:
    limits: tuple
    surfaces: tuple = ()
    children: tuple = ()


def handle_branch(surfaces):
    limits = tuple((min(face.limits[i][0] for face in surfaces), max(face.limits[i][1] for face in surfaces))
                   for i in range(3))
    if len(surfaces) <= 10:
        return HandleBranch(limits, tuple(surfaces))
    axis = max(range(3), key=lambda coordinate: limits[coordinate][1] - limits[coordinate][0])
    ordered = sorted(surfaces, key=lambda face: sum(face.limits[axis]))
    center = len(ordered) // 2
    return HandleBranch(limits, children=(handle_branch(ordered[:center]), handle_branch(ordered[center:])))


def handle_intersection(probe, branch, clearance):
    if not boxes_overlap(probe.limits, branch.limits, clearance):
        return False
    if branch.children:
        return any(handle_intersection(probe, child, clearance) for child in branch.children)
    return any(boxes_overlap(probe.limits, face.limits, clearance) and not separated(probe, face, clearance)
               for face in branch.surfaces)


def bell_clearance(clip, poses, avatar_faces, joint, body, handle, handle_faces):
    """Check the bowl against the avatar and the actual horns against non-gripping skin."""
    minimum = .002
    planes = [(normal, offset + minimum) for normal, offset in body.planes]
    points = clip.skin
    avatar_indices = {index for face in avatar_faces for index in face}
    hand_joints = {clip.indexes[name] for name in (GRIP, "Forearm.R", "Forearm.L", "Palm.R", "Palm.L")}
    handle_obstacles = [face for face in avatar_faces
                        if all(bone not in hand_joints for index in face for bone, _, _ in points[index])]
    fittings = handle_branch([triangle(tuple(handle[index] for index in face)) for face in handle_faces])
    for sample, pose in enumerate(poses):
        local = {index: local_point(pose, joint, skin_point(points[index], pose)) for index in avatar_indices}
        for face in avatar_faces:
            proposal = tuple(local[index] for index in face)
            if boxes_overlap(ranges(proposal), body.limits, minimum):
                intersection = clip_polygon(proposal, planes)
                assert not intersection, ("The bell body approaches or crosses the avatar", sample / SAMPLE_RATE, face)
        for face in handle_obstacles:
            proposal = tuple(local[index] for index in face)
            if boxes_overlap(ranges(proposal), fittings.limits, .001):
                assert not handle_intersection(triangle(proposal), fittings, .001), (
                    "The actual handle horns approach or cross non-gripping skin", sample / SAMPLE_RATE, face)
    return {"bellClearanceLowerBoundMm": mm(minimum), "handleClearanceLowerBoundMm": 1.0}


def bell_meshes(clip, faces):
    """Use skin weights to isolate the bowl and handle without including the welded fingers."""
    bindings = [bind[0][:2] if len(bind) == 1 else (None, None) for bind in clip.skin]
    model = clip.asset.model
    separate = any("skin" in node and "mesh" in node and node["mesh"] != 0 for node in model["nodes"])
    if separate:
        equipment, equipment_faces = equipment_geometry(clip)
        faces = faces + [tuple(len(bindings) + index for index in face) for face in equipment_faces]
        bindings.extend(equipment)
    meshes = {}
    for name in (BODY, HANDLE):
        joint = clip.indexes[name]
        selected = {index: point for index, (bound, point) in enumerate(bindings) if bound == joint}
        mapping = {original: local for local, original in enumerate(selected)}
        triangles = [tuple(mapping[index] for index in face) for face in faces if selected.keys() >= set(face)]
        meshes[name] = list(selected.values()), triangles
    return meshes


def grip_triangles(clip, faces, bar, palm, center, shaft):
    wrist = {index for index, bind in enumerate(clip.skin) if any(joint == palm for joint, _, _ in bind)}
    handle_center, radius, _, _ = shaft
    hand = {index for index, bind in enumerate(clip.skin)
            if len(bind) == 1 and bind[0][0] == bar and bind[0][1][0] * center > 0
            and abs(bind[0][1][0] - center) < .058 and dist(bind[0][1][1:], handle_center[1:]) < radius + .032}
    actual = [face for face in faces if wrist.intersection(face) or hand.issuperset(face)]
    assert len(actual) >= 80, "Use the fingers, thumb and the blended wrist seam of each hand"
    return actual, {index for face in actual for index in face}


def verify_grip(clip, poses, in_between, faces, arms, shaft):
    ids, start = clip.indexes, poses[0]
    bar, holder = (ids[name] for name in (GRIP, HANDLE))
    span = shaft[2]
    measurements = {}
    for side, sign in zip(SIDES, (1, -1), strict=True):
        palm = arms[side][-1]
        center = local_point(start, holder, world(start, palm, (0, .056, 0)))
        assert .039 < sign * center[0] < .075 and span[0] + .013 < center[0] < span[1] - .013
        assert dist(center[1:], shaft[0][1:]) < .003, "Palms sit on the fitted straight shaft"
        hand = grip_triangles(clip, faces, bar, palm, center[0], shaft)
        drift = max(dist(center, local_point(pose, holder, world(pose, palm, (0, .056, 0))))
                    for pose in (*poses, *in_between))
        assert drift < .003, "Closed hands follow the handle throughout the swing"
        wrap_gaps, clearances = [], []
        for pose in poses:
            quadrants, clearance = grip_contact(clip, pose, holder, hand, shaft, 0)
            wrap_gaps.append(max(quadrants))
            clearances.append(clearance)
        assert .00015 < min(clearances) <= max(clearances) < .004, (side, "Hand–shaft clearance", scaled_range(clearances, 1000))
        assert max(wrap_gaps) < .005, (side, "The grip wraps the shaft in all four sectors", mm(max(wrap_gaps)))
        measurements[side] = {"anchorXMm": mm(center[0]), "anchorDriftMm": mm(drift),
                              "shaftGapMm": scaled_range(clearances, 1000), "wrapGapMm": mm(max(wrap_gaps))}
    assert abs(measurements["R"]["anchorXMm"] + measurements["L"]["anchorXMm"]) < 3, "Both grips are symmetric"
    return measurements


def verify_feet(clip, poses, rigid, legs, arms):
    start = poses[0]
    centers, areas, positions, drift = {}, {}, [], 0.
    for side, (*_, foot) in legs.items():
        points = [point for point in rigid[foot] if abs(world(start, foot, point)[1]) < .00002]
        assert len(points) >= 6, "Measure actual planted sole vertices"
        heel, forefoot = sole_patch_areas(clip, start, foot)
        assert heel + forefoot > .005, "Require visible heel and forefoot support"
        areas[side] = {"heelMm2": round(heel * 1e6, 1), "forefootMm2": round(forefoot * 1e6, 1)}
        footprint = [world(start, foot, point) for point in points]
        x = [point[0] for point in footprint]
        centers[side] = (max(x) + min(x)) / 2
        positions.extend(footprint)
        for pose in poses:
            displacement = max(dist(old, world(pose, foot, point)) for old, point in zip(footprint, points, strict=True))
            drift = max(drift, displacement)
    stance = centers["R"] - centers["L"]
    shoulders = world(start, arms["R"][0])[0] - world(start, arms["L"][0])[0]
    assert .35 < stance < .57 and .008 < stance - shoulders < .16, "Feet start slightly wider than the shoulders"
    assert drift < .002, ("Both full soles stay planted", mm(drift))
    return min(point[2] for point in positions), {"solePatches": areas, "stanceWidthMm": mm(stance),
                                                 "maximumSoleDriftMm": mm(drift)}


def vertical_pitch(first, last):
    return degrees(atan2(first[2] - last[2], last[1] - first[1]))


@dataclass(frozen=True)
class Posture:
    pelvis: tuple
    knee: tuple
    shoulder: tuple
    knee_flexion: float
    hip_flexion: float
    trunk_pitch: float
    shin_pitch: float
    elbow: float


def measure_pose(clip, pose, arms, legs):
    ids = clip.indexes
    pelvis, neck, head = (world(pose, ids[name]) for name in ("Pelvis", "Neck", "Head"))
    assert abs(pelvis[0]) < .005 and angle_between(pelvis, neck, head) > 166, "Brace the spine and keep a neutral head"
    spine = rotate(pose[ids["Spine"]][1], (0, 1, 0))
    pelvis_axis = rotate(pose[ids["Pelvis"]][1], (0, 1, 0))
    assert angle_between(spine, (0, 0, 0), pelvis_axis) < 20, "The swing hinges at the hips"
    limbs = {}
    for side in SIDES:
        hip, knee, ankle, _ = (world(pose, joint) for joint in legs[side])
        shoulder, elbow, wrist = (world(pose, joint) for joint in arms[side])
        assert abs(dist(shoulder, elbow) - .309) < .004 and abs(dist(elbow, wrist) - .270) < .004
        assert abs(dist(hip, knee) - .395) < .004 and abs(dist(knee, ankle) - .365) < .004
        foot_axis = rotate(pose[legs[side][-1]][1], (0, 1, 0))
        lateral = abs((knee[0] - ankle[0]) * foot_axis[2] - (knee[2] - ankle[2]) * foot_axis[0])
        assert lateral < .042, (side, "Knees track along their feet", mm(lateral))
        bend = 180 - angle_between(hip, knee, ankle)
        hinge = 180 - angle_between(knee, hip, combine(hip, difference(neck, pelvis)))
        limbs[side] = Posture(pelvis, knee, shoulder, bend, hinge, vertical_pitch(pelvis, neck),
                             vertical_pitch(ankle, knee), angle_between(shoulder, elbow, wrist))
    right, left = (limbs[side] for side in SIDES)
    assert abs(right.knee_flexion - left.knee_flexion) < 2 and abs(right.hip_flexion - left.hip_flexion) < 2
    assert abs(right.elbow - left.elbow) < 3, "Both limbs share the swing symmetrically"
    return right


def phase_samples():
    return {name: round(seconds * SAMPLE_RATE) for name, seconds in PHASES.items()}


def bell_frames(clip, poses, handle_points, body_points):
    grip, handle, bowl = (clip.indexes[name] for name in (GRIP, HANDLE, BODY))
    start = poses[0]
    for joint in (handle, bowl):
        gap = local_point(start, grip, world(start, joint))
        for pose in poses:
            assert dist(gap, local_point(pose, grip, world(pose, joint))) < .0006
            x, y, z, w = pose[grip][1]
            inverse = (-x, -y, -z, w)
            x, y, z, w = start[grip][1]
            baseline = multiply((-x, -y, -z, w), start[joint][1])
            assert oriented_angle(baseline, multiply(inverse, pose[joint][1])) < .25, "One rigid kettlebell swings together"
    assert max(abs(rotate(pose[handle][1], (1, 0, 0))[1]) for pose in poses) < .045, "The transverse handle does not roll sideways"
    assert max(abs(rotate(pose[handle][1], (1, 0, 0))[2]) for pose in poses) < .045, "The transverse handle tracks the sagittal plane"
    assert max(abs(world(pose, grip)[0]) for pose in poses) < .006, "The bell remains centered between the hands"
    body = [local_point(start, handle, world(start, bowl, point)) for point in body_points]
    return handle_points, body


def verify_floor(poses, handle, body, toes):
    first = poses[0]
    phase = phase_samples()
    floor_dwell = (*poses[:phase["hike"] + 1], *poses[phase["reset"]:])
    reference = first[handle]
    stability = max(dist(reference[0], pose[handle][0]) for pose in floor_dwell)
    assert stability < .004 and max(oriented_angle(reference[1], pose[handle][1]) for pose in floor_dwell) < .70
    underside = [lowest_point(pose, handle, body) for pose in poses]
    lows = [lowest_point(pose, handle, body) for pose in floor_dwell]
    assert -.0012 < min(underside) and max(map(abs, lows)) < .0025, (
        "Park the actual bell flat without floor penetration", scaled_range(lows, 1000), mm(min(underside)))
    floor_patch = [world(first, handle, point) for point in body if abs(world(first, handle, point)[1]) < .001]
    assert len(floor_patch) > 10, "The bell rests on its visible flat base"
    assert .07 < max(point[0] for point in floor_patch) - min(point[0] for point in floor_patch) < .17
    assert max(world(first, handle, point)[2] for point in body) < toes - .035, "The entire bell starts in front of the toes"
    assert min(underside[phase["drive"]:phase["park"] + 1]) > .12, "The swinging bell stays well off the floor"
    return {"restGapMm": scaled_range(lows, 1000), "restDriftMm": mm(stability),
            "minimumActiveClearanceMm": mm(min(underside[phase["drive"]:phase["park"] + 1]))}


def verify_repetitions(poses, handle, shaft, body, body_points, posture):
    phase = phase_samples()
    positions = [world(pose, handle, body.center) for pose in poses]
    grips = [world(pose, handle, shaft[0]) for pose in poses]
    steps = [difference(last, first) for first, last in pairwise(positions)]
    maximum_step = max(hypot(*step) for step in steps)
    maximum_step_change = max(dist(first, last) for first, last in pairwise(steps))
    assert maximum_step < .085 and maximum_step_change < .035, "Avoid discontinuities in the bell arc"
    assert max(abs(point[0]) for point in positions) < .010
    repeats = []
    for drive, apex, lower, finish in (("drive", "float", "lower", "drive_again"),
                                       ("drive_again", "float_again", "lower_again", "park")):
        back, top, drop, catch = (phase[name] for name in (drive, apex, lower, finish))
        start, tall, end = (posture[index] for index in (back, top, catch))
        for index, stance in ((back, start), (catch, end)):
            assert 37 < stance.trunk_pitch < 77 and 12 < stance.knee_flexion < 55 and abs(stance.shin_pitch) < 22, (
                "A hip hinge with soft knees and near-vertical shins at each backswing", index / SAMPLE_RATE, stance)
            assert positions[index][2] > stance.knee[2] + .125 and positions[index][2] > stance.pelvis[2] - .025, (
                "The bell hikes behind the knees in the space between the legs", index / SAMPLE_RATE, positions[index])
            assert stance.knee[1] - .065 < grips[index][1] < stance.pelvis[1] + .035
        retreat = start.pelvis[2] - tall.pelvis[2]
        knee_travel = abs(start.knee[2] - tall.knee[2])
        assert retreat > .10 and retreat > 1.4 * knee_travel and tall.pelvis[1] - start.pelvis[1] < .25, (
            "Hip travel leads the hinge, with modest knee travel", mm(retreat), mm(knee_travel))
        assert -3 < tall.trunk_pitch < 9 and tall.knee_flexion < 17 and tall.hip_flexion < 17, "Float from a tall finish"
        assert min(sample.elbow for sample in posture[back:catch + 1]) > 155, "Long arms follow the hip drive"
        chest_gap = tall.shoulder[1] - positions[top][1]
        highest = max(world(poses[top], handle, point)[1] for point in body_points)
        assert .018 < chest_gap < .34 and highest < tall.shoulder[1] + .032, (
            "The bell floats at chest height below the shoulders", mm(chest_gap), mm(tall.shoulder[1] - highest))
        height_rise = positions[top][1] - positions[back][1]
        reach = positions[back][2] - positions[top][2]
        assert height_rise > .36 and reach > .49, "Each swing traces a distinct pendulum arc"
        assert max(point[1] for point in positions[back:catch + 1]) - positions[top][1] < .040
        assert max(point[2] - positions[back][2] for point in positions[back:top + 1]) < .050
        assert max(abs(point[1] - positions[top][1]) for point in positions[top - 3:top + 4]) < .055, (
            "The bell floats around chest height before the downward arc")

        waist = next(index for index in range(back, top + 1)
                     if positions[index][1] >= posture[index].pelvis[1] and positions[index][2] < posture[index].pelvis[2] - .10)
        assert posture[waist].hip_flexion < 24 and posture[waist].hip_flexion < .33 * start.hip_flexion, (
            "Hips are nearly extended by the time the bell reaches waist height", waist / SAMPLE_RATE, posture[waist].hip_flexion)
        first_drop = next(index for index in range(drop, catch + 1)
                          if positions[index][1] < positions[top][1] - .075)
        assert posture[first_drop].hip_flexion < 26, "Let the bell descend before sitting back into the hinge"
        repeats.append({"backswingKneeFlexionDegrees": round(start.knee_flexion, 2),
                        "backswingHipFlexionDegrees": round(start.hip_flexion, 2),
                        "hipsAtWaistDegrees": round(posture[waist].hip_flexion, 2),
                        "hipRetreatMm": mm(retreat), "kneeTravelMm": mm(knee_travel),
                        "floatBelowShoulderMm": mm(chest_gap), "bellRiseMm": mm(height_rise), "bellArcTravelMm": mm(reach)})
    assert abs(repeats[0]["bellRiseMm"] - repeats[1]["bellRiseMm"]) < 48
    return repeats, {"maximumBellStepMm": mm(maximum_step), "maximumBellStepChangeMm": mm(maximum_step_change)}


def verify_cameras(clip, poses, rigid, weighted):
    asset, ids = clip.asset, clip.indexes
    assert {node["name"] for node in asset.model["nodes"] if "camera" in node} == set(CAMERAS.values())
    bounds = camera_bounds(asset, clip.tracks, rigid, ids, CAMERAS, duration=DURATION, weighted=weighted)
    directions, margins = {}, {}
    for key, name in CAMERAS.items():
        index = ids[name]
        node = asset.model["nodes"][index]
        projection = asset.model["cameras"][node["camera"]]["orthographic"]
        position, rotation = poses[0][index]
        direction = directions[key] = rotate(rotation, (0, 0, -1))
        assert not any(target == index for target, _ in clip.tracks)
        for pose in poses[::3]:
            for name in (GRIP, BODY, "Head", "Shin.R", "Shoe.L"):
                depth = dot(direction, difference(world(pose, ids[name]), position))
                assert projection["znear"] < depth < projection["zfar"]
        left, bottom, right, top = (bounds[key][edge] for edge in ("left", "bottom", "right", "top"))
        margin = min(projection["xmag"] + min(left, -right), projection["ymag"] + min(bottom, -top))
        assert margin > .018, ("The bell and avatar fit in each exported view", key, mm(margin))
        margins[key] = mm(margin)
    front, side, extra = (directions[key] for key in ("front", "side", "extra"))
    assert front[2] > .97 and abs(front[0]) < .12
    assert side[0] < -.89 and .07 < side[2] < .44
    assert extra[0] < -.46 and extra[2] > .45
    return bounds, margins


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=21, smooth_skin=True, frame_rate=FPS)
    asset, ids = clip.asset, clip.indexes
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    faces = mesh_faces(clip)
    meshes = bell_meshes(clip, faces)
    arms = {side: [ids[f"{name}.{side}"] for name in ARM] for side in SIDES}
    legs = {side: [ids[f"{name}.{side}"] for name in LEG] for side in SIDES}
    shield = {ids[BODY], ids[HANDLE]}
    avatar_faces = [face for face in faces if not any(joint in shield for index in face for joint, _, _ in clip.skin[index])]
    poses = [asset.sample(clip.tracks, sample / SAMPLE_RATE) for sample in range(round(SAMPLE_RATE * DURATION) + 1)]
    in_between = [asset.sample(clip.tracks, (sample + .5) / SAMPLE_RATE) for sample in range(len(poses) - 1)]
    handle, bowl = bell_frames(clip, poses, meshes[HANDLE][0], meshes[BODY][0])
    body = fit_body(bowl, meshes[BODY][1])
    shaft = fit_handle(handle, meshes[HANDLE][1])
    aperture = verify_handle_mounts(body, handle, shaft)
    toes, support = verify_feet(clip, poses, vertices_by_joint(clip.vertices), legs, arms)
    floor = verify_floor(poses, ids[HANDLE], bowl, toes)
    posture = [measure_pose(clip, pose, arms, legs) for pose in poses]
    repetitions, continuity = verify_repetitions(poses, ids[HANDLE], shaft, body, bowl, posture)
    grips = verify_grip(clip, poses, in_between, avatar_faces, arms, shaft)
    clearance = bell_clearance(clip, poses, avatar_faces, ids[HANDLE], body, handle, meshes[HANDLE][1])
    rigid = list(set(clip.vertices) | {(ids[name], point) for name, mesh in meshes.items() for point in mesh[0]})
    bounds, margins = verify_cameras(clip, poses, rigid, blended)
    compressed_size = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed_size < 150 * 1024, ("The clip must fit the serving budget", compressed_size)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "gzipBytes": compressed_size, "sha256": asset.digest,
            "animationSamples": len(clip.poses), "contactSamples": len(poses), "cameraMarginMm": margins,
            "repetitions": repetitions, "bellFloor": floor, "grips": grips, "handleApertureMm": aperture,
            "gripMarkerSamples": len(poses) + len(in_between), **clearance, **continuity, **support, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
