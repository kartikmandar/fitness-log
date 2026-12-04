#!/usr/bin/env python3
"""Verify the exported one-revolution, two-foot standard skipping demo.

Technique references:
https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/595.yaml
https://www.thejumpropecoachchris.com/beginner/day-2
Segment estimates: de Leva, J Biomech 29 (1996) 1223–1230, Table 4,
https://doi.org/10.1016/0021-9290(95)00178-6
"""

import argparse
from collections import defaultdict
from dataclasses import dataclass
import gzip
from itertools import combinations, pairwise
import json
from math import atan2, degrees, dist, hypot, pi
from pathlib import Path

from verify_barbell_hip_thrust import cylinder_gap, skin_faces
from verify_barbell_rdl import bar_surfaces
from verify_dumbbell_bench_press import world
from verify_dumbbell_goblet_squat import clip_polygon, support_area
from verify_hinge import verify_hinge_skin
from verify_kettlebell_swing import boxes_overlap, handle_branch, handle_intersection, triangle, verify_closed
from verify_machine_chest_press import local_point
from verify_mountain_climbers import floor_patch
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point
from verify_reverse_crunch import mm
from verify_side_lunge import average, difference, dot, scaled_range
from verify_single_leg_romanian_deadlift import lerp, support_margin, support_outline


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/standard-skipping.glb"
MOTION_ID = "oedb-595"
FPS, SCAN_FPS, DURATION = 60, 120, .75
PHASES = {"swing": 0, "jump": .27, "land": .48, "reset": .63}
CAMERAS = {"front": "Front · centered", "side": "Side · slightly forward", "extra": "Three-quarter · right"}
ARMS = ("Upper arm", "Forearm", "Palm")
LEGS = ("Thigh", "Shin", "Shoe", "Toe contact")
SIDES = ("R", "L")
ROPE = "Jump rope"
GRIP_REACH = .056


@dataclass(frozen=True)
class Handle:
    joint: int
    bounds: tuple
    radius: float
    socket: tuple
    socket_radius: float


def skinned_part(clip, joint):
    return {index: bind[0][1] for index, bind in enumerate(clip.skin) if len(bind) == 1 and bind[0][0] == joint}


def load_handles(clip, poses):
    handles = {}
    for side, sign in zip(SIDES, (1, -1), strict=True):
        joint = clip.indexes[f"Rope handle.{side}"]
        groups = defaultdict(list)
        for x, y, z in skinned_part(clip, joint).values():
            groups[round(x, 5)].append(hypot(y, z))
        rings = {axial: sum(values) / len(values) for axial, values in groups.items()
                 if len(values) >= 12 and max(values) - min(values) < .00024 and min(values) > .005}
        assert len(rings) >= 4, (side, "Recover a modeled cylindrical handle and socket")
        low, high = min(rings), max(rings)
        assert .088 < high - low < .225, (side, "Use a real grip-length handle", mm(high - low))
        shafts = [(abs(a - b), (first + last) / 2) for (a, first), (b, last) in combinations(rings.items(), 2)
                  if abs(a - b) >= .066 and abs(first - last) < .00024]
        assert shafts, (side, "Recover two separated rings of the same handle shaft")
        _, radius = max(shafts)
        assert .009 < radius < .021, (side, "Recover the working diameter", mm(radius))
        candidates = ((low, 0, 0), (high, 0, 0))
        socket = max(candidates, key=lambda cap: sign * world(poses[0], joint, cap)[0])
        handles[side] = Handle(joint, (low, high), radius, socket, rings[socket[0]])
    return handles


def weld_shell(clip, faces, joint):
    positions = skinned_part(clip, joint)
    points, identities, mapped = [], {}, {}
    for index, point in positions.items():
        key = tuple(round(axis, 6) for axis in point)
        if key not in identities:
            identities[key] = len(points)
            points.append(point)
        mapped[index] = identities[key]
    topology = [tuple(mapped[index] for index in face) for face in faces if positions.keys() >= set(face)]
    verify_closed(points, topology, "Rope")
    return points, topology


@dataclass(frozen=True)
class Cable:
    joint: int
    points: list
    faces: list
    rings: list
    centers: list
    radii: list


def load_cable(clip, poses, faces, handles):
    joint = clip.indexes[ROPE]
    points, topology = weld_shell(clip, faces, joint)
    assert 180 < len(points) < 1200, "Require a genuinely curved multi-section tube"
    right, left = (handles[side] for side in SIDES)
    sockets = [local_point(poses[0], joint, world(poses[0], handle.joint, handle.socket)) for handle in (right, left)]
    ends = [{index for index, point in enumerate(points) if dist(point, socket) < .012} for socket in sockets]
    assert all(6 <= len(end) <= 12 for end in ends), ("Recover exactly the end rings near the two modeled sockets", list(map(len, ends)))
    neighbors = defaultdict(set)
    for face in topology:
        for a, b in pairwise([*face, face[0]]):
            neighbors[a].add(b)
            neighbors[b].add(a)
    seen, pending, rings = set(), ends[0], []
    while pending:
        rings.append(sorted(pending))
        seen.update(pending)
        pending = set().union(*(neighbors[index] for index in pending)) - seen
    assert 26 < len(rings) < 80 and all(len(ring) == len(ends[0]) for ring in rings) and set(rings[-1]) == ends[-1], (
        "The exported tube is one ordered strip of continuous rings", [len(ring) for ring in rings])
    assert len(points) - len({tuple(sorted((a, b))) for face in topology for a, b in pairwise([*face, face[0]])}) + len(topology) == 2
    centers = [average([points[index] for index in ring]) for ring in rings]
    radii = [dist(points[index], center) for ring, center in zip(rings, centers, strict=True) for index in ring]
    assert .003 < min(radii) <= max(radii) < .0071 and max(radii) - min(radii) < .0006, "Measure the actual circular tube thickness"
    distances = [dist(a, b) for a, b in pairwise(centers)]
    assert min(distances) > .009 and max(distances) < .16, "Adjacent rope sections form a continuous smooth curve"
    return Cable(joint, points, topology, rings, centers, radii)


def verify_sockets(poses, cable, handles):
    report = {}
    for side, ring, end in zip(SIDES, (cable.rings[0], cable.rings[-1]), (cable.centers[0], cable.centers[-1]), strict=True):
        handle = handles[side]
        offset, centers = [], []
        for sample, pose in enumerate(poses):
            cap = world(pose, handle.joint, handle.socket)
            terminal = world(pose, cable.joint, end)
            center = local_point(pose, handle.joint, terminal)
            radial = hypot(*center[1:])
            gap = dist(cap, terminal)
            assert gap < .007 and radial < .0045, (side, "The cable stays inside each moving handle socket", sample, mm(gap), mm(radial))
            physical_ring = [local_point(pose, handle.joint, world(pose, cable.joint, cable.points[index])) for index in ring]
            assert min(point[0] for point in physical_ring) < handle.socket[0] < max(point[0] for point in physical_ring) and all(
                hypot(*point[1:]) < handle.socket_radius + .0007 for point in physical_ring), (
                side, "The actual cable end cross section seats in the round socket", sample)
            offset.append(gap)
            centers.append(radial)
        report[side] = {"maximumSocketCenterOffsetMm": mm(max(offset)), "maximumSocketSideOffsetMm": mm(max(centers))}
    return report


def verify_hands(clip, poses, faces, arms, handles):
    results = {}
    for side in SIDES:
        handle = handles[side]
        shoulder, elbow, palm = arms[side]
        start = poses[0]
        origin = local_point(start, handle.joint, world(start, palm, (0, GRIP_REACH, 0)))
        assert abs(origin[0]) < .012 and hypot(*origin[1:]) < .0022
        # Isolate real wrapped skin from the physical handle. Some of the
        # terminal rings of the handle lie inside the palm's axial window.
        indexed = skinned_part(clip, handle.joint)
        handle_rim = {index for index, (x, y, z) in indexed.items()
                      if min(abs(x - stop) for stop in handle.bounds) < .00004 or
                      (.034 < abs(x) < .059 and hypot(y, z) <= handle.radius + .00008)}
        wrap, indexes, fingers = bar_surfaces(clip, [face for face in faces if not handle_rim.issuperset(face)],
                                               handle.joint, palm, origin[0], handle.radius)
        fixed = {index: indexed[index] for index in indexes if index in indexed}
        rigid_faces = [face for face in wrap if fixed.keys() >= set(face)]
        flexible_faces = [face for face in wrap if not fixed.keys() >= set(face)]
        assert len(rigid_faces) > 85 and len(flexible_faces) > 14
        moving_ids = {index for face in flexible_faces for index in face}
        fixed_gap = cylinder_gap(fixed, rigid_faces, handle.bounds, handle.radius)
        assert .00015 < fixed_gap < .004, (side, "Actual fingers curl closely around the handle", mm(fixed_gap))
        min_gap, hand_paths, elbows, drift, openings = [], [], [], [], []
        for sample, pose in enumerate(poses):
            anchor = world(pose, palm, (0, GRIP_REACH, 0))
            actual_wrist = world(pose, palm)
            a, b = world(pose, shoulder), world(pose, elbow)
            drift.append(dist(local_point(pose, handle.joint, anchor), origin))
            hand_paths.append(actual_wrist)
            elbows.append(b)
            openings.append(angle_between(a, b, actual_wrist))
            assert abs(dist(a, b) - .309) < .004 and abs(dist(b, actual_wrist) - .270) < .004
            moving = {index: fixed[index] if index in fixed else local_point(pose, handle.joint, skin_point(clip.skin[index], pose))
                      for index in moving_ids}
            actual = min(fixed_gap, cylinder_gap(moving, flexible_faces, handle.bounds, handle.radius))
            assert actual > -.00035, (side, "The turning wrist clears its gripped handle", sample / SCAN_FPS, mm(actual))
            min_gap.append(actual)
        wrist_travel = [max(ax) - min(ax) for ax in zip(*hand_paths, strict=True)]
        elbow_travel = [max(ax) - min(ax) for ax in zip(*elbows, strict=True)]
        assert max(drift) < .0022 and max(wrist_travel) < .105 and max(elbow_travel) < .085, (
            side, "The wrists turn the rope without large arm swings", list(map(mm, wrist_travel)), list(map(mm, elbow_travel)))
        results[side] = {"maximumHandleGripDriftMm": mm(max(drift)), "minimumGripClearanceMm": mm(min(min_gap)),
                         "wristMotionSpanMm": list(map(mm, wrist_travel)), "elbowMotionSpanMm": list(map(mm, elbow_travel)),
                         "elbowOpeningDegrees": scaled_range(openings), "innerGripVertices": len(fingers)}
    return results


def ground_planes(polygon):
    center = average(polygon)
    planes = []
    for a, b in pairwise([*polygon, polygon[0]]):
        x, z = a[2] - b[2], b[0] - a[0]
        offset = x * a[0] + z * a[2]
        if x * center[0] + z * center[2] > offset:
            x, z, offset = -x, -z, -offset
        planes.append(((x, 0, z), offset))
    return planes


def height_at(triangle, x, z):
    a, b, c = triangle
    bax, baz = b[0] - a[0], b[2] - a[2]
    cax, caz = c[0] - a[0], c[2] - a[2]
    qax, qaz = x - a[0], z - a[2]
    denominator = bax * caz - baz * cax
    return a[1] + ((qax * caz - qaz * cax) * (b[1] - a[1]) + (bax * qaz - baz * qax) * (c[1] - a[1])) / denominator


def projected_gap(rope_faces, other_faces, rope_below=True):
    """Measure vertical clearance where two actual mesh surfaces overlap in X/Z."""
    rope_ground = [(face, ground_planes(face), tuple((min(ax), max(ax)) for ax in zip(*face, strict=True)))
                   for face in rope_faces if support_area(face) > 1e-10]
    overlap_area = 0.
    clearance = float("inf")
    for face in other_faces:
        if support_area(face) <= 1e-10:
            continue
        bounds = tuple((min(ax), max(ax)) for ax in zip(*face, strict=True))
        for cable, planes, rope_bounds in rope_ground:
            if any(bounds[i][1] <= rope_bounds[i][0] or rope_bounds[i][1] <= bounds[i][0] for i in (0, 2)):
                continue
            intersection = clip_polygon(face, planes)
            area = support_area(intersection)
            if area <= 1e-10:
                continue
            overlap_area += area
            sign = 1 if rope_below else -1
            clearance = min(clearance, *(sign * (point[1] - height_at(cable, point[0], point[2])) for point in intersection))
    return clearance, overlap_area


def exposed_faces(clip, pose, region):
    faces, indices = region
    points = {index: skin_point(clip.skin[index], pose) for index in indices}
    return [tuple(points[index] for index in face) for face in faces], points


def cable_at(cable, pose):
    points = [world(pose, cable.joint, point) for point in cable.points]
    return [tuple(points[index] for index in face) for face in cable.faces], points


def verify_cardinal_sweep(clip, poses, body_faces, cable, handles, feet):
    peak = min(range(len(cable.centers)), key=lambda index: abs(cable.centers[index][0]))
    coordinates, head_distances, minima = [], [], []
    for pose in poses:
        center = world(pose, cable.joint, cable.centers[peak])
        axis = average([world(pose, handle.joint, handle.socket) for handle in handles.values()])
        radial = difference(center, axis)
        coordinates.append(atan2(-radial[2], radial[1]))
        minima.append(min(world(pose, cable.joint, point)[1] for point in cable.points))
    increments = [(last - first + pi) % (2 * pi) - pi for first, last in pairwise(coordinates)]
    assert min(increments) >= -.00002 and abs(sum(increments) - 2 * pi) < .005, "The actual cable makes one smooth forward revolution"
    assert abs(coordinates[0]) < .035 and abs(coordinates[-1]) < .035
    assert min(minima) > -.0013, ("The actual rope shell clears the modeled floor", mm(min(minima)))

    def at(time):
        return clip.asset.sample(clip.tracks, time)

    for time, component, sign in ((0, 1, 1), (.1875, 2, -1), (.375, 1, -1), (.5625, 2, 1), (.75, 1, 1)):
        pose = at(time)
        mid, origin = world(pose, cable.joint, cable.centers[peak]), world(pose, cable.joint)
        rad = difference(mid, origin)
        assert sign * rad[component] > .88 and abs(rad[3 - component]) < .033, (time, "Verify actual cable path at every quarter-turn", rad)

    head = skin_faces(clip, body_faces, {clip.indexes["Head"]})
    for time in (0., .75):
        pose = at(time)
        head_polygons, _ = exposed_faces(clip, pose, head)
        rope_polygons, _ = cable_at(cable, pose)
        gap, area = projected_gap(rope_polygons, head_polygons, rope_below=False)
        assert area > .0001 and gap > .015, ("The real cable passes above the actual head", time, mm(gap), area)
        head_distances.append(gap)

    passing = {side: [] for side in SIDES}
    for tick in range(round(.325 * 240), round(.425 * 240) + 1):
        time = tick / 240
        pose = at(time)
        cable_polygons, _ = cable_at(cable, pose)
        for side, region in feet.items():
            shoe, points = exposed_faces(clip, pose, region)
            gap, overlap = projected_gap(cable_polygons, shoe)
            if overlap <= .00005:
                continue
            height = min(point[1] for point in points.values())
            assert height > .022 and gap > .004, (
                side, "Rope passes under this actual airborne shoe sole", time, mm(gap), mm(height))
            passing[side].append((time, gap, overlap))
    for side, observations in passing.items():
        assert len(observations) >= 3 and any(abs(time - .375) < .025 for time, _, _ in observations), (
            side, "Prove the passing tube overlaps this shoe in ground projection over several high-rate samples", len(observations))
    return {"actualForwardRotationDegrees": round(degrees(sum(increments)), 4), "minimumCableToFloorMm": mm(min(minima)),
            "minimumCableAboveHeadMm": mm(min(head_distances)),
            "minimumCableToSoleMm": {side: mm(min(item[1] for item in values)) for side, values in passing.items()},
            "underfootOverlapSamples": {side: len(values) for side, values in passing.items()}}


def verify_rendered_clearance(clip, poses, faces, cable, handles):
    groups, indexes = skin_faces(clip, faces, set(clip.joints) - {cable.joint})
    held = {handle.joint for handle in handles.values()}
    # The last fractions of the round tube seat in the actual coupling. The
    # neighboring strip and all avatar garments remain collision-tested.
    terminal_rings = set(cable.rings[0]) | set(cable.rings[-1])
    cable_triangles = [triangle(tuple(cable.points[index] for index in face)) for face in cable.faces]
    whole = handle_branch(cable_triangles)
    away_from_sockets = handle_branch([surface for surface, face in zip(cable_triangles, cable.faces, strict=True)
                                       if terminal_rings.isdisjoint(face)])
    parts = [(face, any(joint in held for index in face for joint, _, _ in clip.skin[index])) for face in groups]
    lowest = float("inf")
    count = 0
    for time, pose in poses:
        world_points = {index: skin_point(clip.skin[index], pose) for index in indexes}
        lowest = min(lowest, min(point[1] for point in world_points.values()))
        assert lowest > -.0013, ("The actual shoes and clothes do not cross the modeled floor", time, mm(lowest))
        local = {index: local_point(pose, cable.joint, point) for index, point in world_points.items()}
        for face, socket_part in parts:
            branch = away_from_sockets if socket_part else whole
            vertices = tuple(local[index] for index in face)
            bounds = tuple((min(axis), max(axis)) for axis in zip(*vertices, strict=True))
            if not boxes_overlap(bounds, branch.limits, .0002):
                continue
            count += 1
            assert not handle_intersection(triangle(vertices), branch, .0002), (
                "The moving cable surface clears the rendered body, held handles beyond the sockets, and shoes", time, face)
    assert count > 50, "Exercise the actual near-cable meshes"
    return {"minimumBodyToFloorMm": mm(lowest), "testedTubeBodyCandidates": count}


def verify_jump(clip, poses, legs, feet):
    ids = clip.indexes
    lower, patches, heel = ({side: [] for side in SIDES} for _ in range(3))
    knees, midpoints = ({side: [] for side in SIDES} for _ in range(2))
    pitch = []
    start = poses[0]
    for sample, pose in enumerate(poses):
        hip_center, neck, head = (world(pose, ids[name]) for name in ("Pelvis", "Neck", "Head"))
        axis = difference(neck, hip_center)
        inclination = degrees(atan2(-axis[2], axis[1]))
        pitch.append(inclination)
        assert angle_between(hip_center, neck, head) > 160 and abs(hip_center[0]) < .017
        assert -3 < inclination < 14, ("Stay tall without a large torso rock", sample / SCAN_FPS, inclination)
        for side in SIDES:
            thigh, shin, ankle, toe = legs[side]
            _, points = exposed_faces(clip, pose, feet[side])
            bottom = min(point[1] for point in points.values())
            area, patch = floor_patch(points, feet[side][0])
            lower[side].append(bottom)
            patches[side].append(area)
            heel_patch = [point for index, point in points.items()
                          if any(bone == toe and local[1] < -.046 for bone, local, _ in clip.skin[index])]
            assert len(heel_patch) > 12
            heel_height = min(point[1] for point in heel_patch)
            heel[side].append(heel_height)
            assert heel_height > .014, (side, "Land lightly with the rear of the shoe lifted", sample / SCAN_FPS)
            if area > .00006:
                depth = average(patch)[1]
                gltf_x = average(patch)[0]
                contact = local_point(pose, toe, (gltf_x, 0, depth))
                assert contact[1] > .047, (side, "The floor patch is at the ball or toes, never the heel", contact)
            shoe_center = world(pose, toe)
            midpoints[side].append(shoe_center)
            shift = difference(shoe_center, world(start, toe))
            assert hypot(shift[0], shift[2]) < .012, (side, "Jump in place", sample / SCAN_FPS)
            hip, knee, ankle_point = (world(pose, joint) for joint in (thigh, shin, ankle))
            assert abs(dist(hip, knee) - .395) < .003 and abs(dist(knee, ankle_point) - .365) < .003
            knees[side].append(180 - angle_between(hip, knee, ankle_point))

    both_clear = [index for index in range(len(poses)) if min(lower[side][index] for side in SIDES) > .005]
    assert both_clear, "Show both feet above the mat during the rope pass"
    assert both_clear == list(range(min(both_clear), max(both_clear) + 1)), "One bounce means one continuous two-foot airborne interval"
    first, last = both_clear[0], both_clear[-1]
    assert abs(first / SCAN_FPS - PHASES["jump"]) < .025 and abs(last / SCAN_FPS - PHASES["land"]) < .033
    height = [max(values) for values in lower.values()]
    assert all(.031 < peak < .081 for peak in height), ("A low single bounce leaves enough room for the cable", list(map(mm, height)))
    assert max(abs(a - b) for a, b in zip(lower["R"], lower["L"], strict=True)) < .003, "Both shoes take off and land together"
    land = {}
    for side in SIDES:
        contact = next(index for index in range(last + 1, len(poses)) if patches[side][index] > .00012)
        assert abs(contact / SCAN_FPS - PHASES["land"]) < .03 and patches[side][0] > .00012 and patches[side][-1] > .00012
        assert max(knees[side][first:last + 1]) < 27 and 6 < min(knees[side]) <= max(knees[side]) < 53
        after = knees[side][contact:round(.645 * SCAN_FPS) + 1]
        assert max(after) > min(after) + 9, (side, "The knees soften visibly after the forefoot landing")
        land[side] = {"firstLandingContactSeconds": round(contact / SCAN_FPS, 4), "minimumHeelHeightMm": mm(min(heel[side])),
                      "plantedForefootAreaMm2": round(patches[side][0] * 1e6, 1),
                      "apexSoleHeightMm": mm(max(lower[side])), "kneeFlexionDegrees": scaled_range(knees[side])}
    spread = midpoints["R"][0][0] - midpoints["L"][0][0]
    assert .08 < spread < .24, "Use a narrow parallel stance for the two-foot bounce"
    return {"feet": land, "stanceWidthMm": mm(spread), "torsoPitchDegrees": scaled_range(pitch),
            "bothFeetFlightSeconds": [round(first / SCAN_FPS, 4), round(last / SCAN_FPS, 4)]}


def verify_foot_balance(clip, poses, arms, legs, feet):
    """Approximate projected mass near supported snapshots; no force claims."""
    sizes = {}
    for label, index in (("ready", 0), ("recovery", round(.63 * SCAN_FPS)), ("repeat", len(poses) - 1)):
        pose = poses[index]
        hip_center = world(pose, clip.indexes["Pelvis"])
        neck = world(pose, clip.indexes["Neck"])
        head = world(pose, clip.indexes["Head"], (0, .076, 0))
        portions = [(.4346, lerp(neck, hip_center, .5138)), (.0694, head)]
        contacts = []
        for side in SIDES:
            shoulder, elbow, palm = (world(pose, joint) for joint in arms[side])
            hip, knee, ankle, toe = (world(pose, joint) for joint in legs[side])
            portions.extend(((.0271, lerp(shoulder, elbow, .5772)), (.0162, lerp(elbow, palm, .4574)),
                             (.0061, world(pose, arms[side][-1], (0, .077, 0))), (.1416, lerp(hip, knee, .4095)),
                             (.0433, lerp(knee, ankle, .4459)), (.0137, lerp(ankle, toe, .52))))
            _, points = exposed_faces(clip, pose, feet[side])
            area, patch = floor_patch(points, feet[side][0])
            assert area > .00012, (label, side, "Use a genuinely supported snapshot")
            contacts.extend(patch)
        total = sum(weight for weight, _ in portions)
        mass = tuple(sum(weight * point[axis] for weight, point in portions) / total for axis in (0, 2))
        margin = support_margin(support_outline(contacts), mass)
        assert margin > -.026, (label, "The approximate mass is centered near the actual forefoot contact", mm(margin))
        sizes[label] = mm(margin)
    return sizes


def verify_cameras(clip, poses, cable, blended):
    asset, ids = clip.asset, clip.indexes
    assert {node["name"] for node in asset.model["nodes"] if "camera" in node} == set(CAMERAS.values())
    bounds = camera_bounds(asset, clip.tracks, clip.vertices, ids, CAMERAS, duration=DURATION, weighted=blended)
    margins, rays = {}, {}
    for key, name in CAMERAS.items():
        index = ids[name]
        node = asset.model["nodes"][index]
        view = asset.model["cameras"][node["camera"]]["orthographic"]
        assert abs(view["xmag"] - view["ymag"]) < .00004 and not any(target == index for target, _ in clip.tracks)
        center, rotation = poses[0][index]
        rays[key] = ray = rotate(rotation, (0, 0, -1))
        screen = tuple(rotate(rotation, axis) for axis in ((1, 0, 0), (0, 1, 0)))
        # Also bound the real tube at the interframe poses used by the
        # physics checks, not only the 60-Hz authored model frames.
        tube_margin = float("inf")
        for pose in poses:
            for point in cable.points:
                delta = difference(world(pose, cable.joint, point), center)
                assert view["znear"] < dot(ray, delta) < view["zfar"]
                tube_margin = min(tube_margin, *(view[f"{axis}mag"] - abs(dot(direction, delta))
                                                 for axis, direction in zip("xy", screen, strict=True)))
        left, bottom, right, top = (bounds[key][edge] for edge in ("left", "bottom", "right", "top"))
        margin = min(tube_margin, view["xmag"] + min(left, -right), view["ymag"] + min(bottom, -top))
        assert margin > .018, (key, "Keep the whole avatar and the exact extremes of the rope uncropped", mm(margin))
        margins[key] = mm(margin)
    front, side, extra = (rays[key] for key in ("front", "side", "extra"))
    assert front[2] > .89 and abs(front[0]) < .09, "Front clearly shows the synchronized feet"
    assert side[0] < -.90 and .05 < side[2] < .35, "Side shows the forward swing and underfoot passage"
    assert extra[0] < -.42 and extra[2] > .45, "Three-quarter shows the relation of the rope to the limbs"
    return bounds, margins


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=21, smooth_skin=True, frame_rate=FPS)
    ids, asset = clip.indexes, clip.asset
    extras = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert extras["form_review"] == "Source-referenced original forward single-bounce skipping technique illustration"
    assert {name: phase["start"] for name, phase in extras["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in extras["coach"].values())
    poses = [asset.sample(clip.tracks, sample / SCAN_FPS) for sample in range(round(SCAN_FPS * DURATION) + 1)]
    arms = {side: [ids[f"{name}.{side}"] for name in ARMS] for side in SIDES}
    legs = {side: [ids[f"{name}.{side}"] for name in LEGS] for side in SIDES}
    faces = mesh_faces(clip)
    feet = {side: skin_faces(clip, faces, set(legs[side][-2:])) for side in SIDES}
    handles = load_handles(clip, poses)
    cable = load_cable(clip, poses, faces, handles)
    sockets = verify_sockets(poses, cable, handles)
    hands = verify_hands(clip, poses, faces, arms, handles)
    sweep = verify_cardinal_sweep(clip, poses, faces, cable, handles, feet)
    jump = verify_jump(clip, poses, legs, feet)
    projection = verify_foot_balance(clip, poses, arms, legs, feet)
    times = {index / SCAN_FPS: pose for index, pose in enumerate(poses)}
    for tick in range(round(.325 * 240), round(.425 * 240) + 1):
        time = tick / 240
        if time not in times:
            times[time] = asset.sample(clip.tracks, time)
    skin = verify_rendered_clearance(clip, sorted(times.items()), faces, cable, handles)
    blended, fabric = verify_hinge_skin(clip, fabric_reference=None)
    bounds, margins = verify_cameras(clip, poses, cable, blended)
    compressed_size = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed_size < 150 * 1024, ("The clip must fit the serving budget", compressed_size)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "gzipBytes": compressed_size, "sha256": asset.digest, "animationSamples": len(clip.poses),
            "collisionSamples": len(times), "cameraMarginMm": margins, "cableRings": len(cable.rings),
            "cableTubeRadiusMm": scaled_range(cable.radii, 1000), "sockets": sockets, "hands": hands,
            "staticForefootProjectionMarginMm": projection, **sweep, **jump, **skin, **fabric}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
