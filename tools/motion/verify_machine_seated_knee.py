#!/usr/bin/env python3
"""Verify leg curl and leg extension directly from their exported glTF geometry."""

import argparse
from itertools import pairwise
import json
from math import dist, hypot, radians
from pathlib import Path
from typing import NamedTuple

from verify_cable_lat_pulldown import cable_rings, equipment_geometry, grip_surfaces
from verify_dumbbell_bench_press import world
from verify_hinge import verify_hinge_skin
from verify_machine_chest_press import (
    axial_clip, grip_contact, local_point, oriented_angle, prop_positions, quat_align, shaft_section, support_surface,
)
from verify_pull_up import mesh_faces, triangle_axis_distance
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point, vertices_by_joint


ROOT = Path(__file__).resolve().parents[2]
SIDES = ("R", "L")
CAMERAS = {"front": "Front · centered", "side": "Side · right", "extra": "Three-quarter · right front"}
FPS = 60
SAMPLE_RATE = 2 * FPS
FORWARD = -1
DURATION = 5.2
PHASES = {"setup": 0, "top": 2.10, "return": 2.75, "reset": 4.70}
PIVOT = "Knee machine pivot"
LEVER = "Knee lever"
ROLLER = "Ankle roller"
RESTRAINT = "Thigh restraint"
STACK = "Weight stack"
STACK_EXIT = "Stack cable exit"
CAM_TANGENT = "Cam cable tangent"
CAM_POINTS = (CAM_TANGENT, *(f"Cam cable point {number:02d}" for number in range(1, 13)))
SEAT = "Knee machine seat pad"
BACK = "Knee machine back pad"
FRAME = "Knee machine frame"
STATIONARY_PLATES = "Knee machine stationary plates"


class Exercise(NamedTuple):
    motion_id: str
    phase: str
    direction: int
    joints: int
    start_range: tuple
    top_range: tuple


EXERCISES = {
    "machine-leg-curl": Exercise("oedb-2495", "curl", -1, 39, (146, 178), (59, 92)),
    "machine-leg-extension": Exercise("oedb-369", "extend", 1, 38, (74, 108), (147, 178)),
}


def mm(value):
    return round(1000 * value, 4)


class PadAxis(NamedTuple):
    span: tuple
    center: tuple
    radius: float


def pad_axes(points):
    """Fit the longest visible constant-radius roller surfaces from their exported rings."""
    rings = {}
    for x, y, z in points:
        rings.setdefault(round(x, 5), set()).add((round(y, 5), round(z, 5)))
    cylinders = {}
    for x, section in rings.items():
        if len(section) < 12:
            continue
        vertical, depth = zip(*section, strict=True)
        center = tuple(round((min(values) + max(values)) / 2, 4) for values in (vertical, depth))
        radii = [dist(point, center) for point in section]
        radius = round(max(radii), 4)
        if not .024 < radius < .085 or sum(abs(distance - radius) < .00025 for distance in radii) < 12:
            continue
        cylinders.setdefault((center, radius), []).append(x)
    segments = [PadAxis((min(section), max(section)), center, radius)
                for (center, radius), section in cylinders.items() if max(section) - min(section) > .070]
    return sorted(segments, key=lambda shaft: shaft.radius, reverse=True)


def mesh_surface(clip, faces, joints):
    """Extract actual continuous skin triangles attached to the named bones."""
    allowed = {clip.indexes[name] for name in joints}
    vertices = {index: bind for index, bind in enumerate(clip.skin)
                if all(joint in allowed for joint, _, _ in bind)}
    included = [face for face in faces if vertices.keys() >= set(face)]
    assert len(included) > 30, "Require a visible surface over the relevant body segment"
    return vertices, included


def cylinder_gap(vertices, faces, span, center, radius, *, margin=.015):
    """Measure the closest triangle to a finite visible cylinder, including face interiors."""
    height, depth = center
    low, high = span
    closest = radius + margin
    for a, b, c in faces:
        first, second, third = vertices[a], vertices[b], vertices[c]
        xs = first[0], second[0], third[0]
        if max(xs) < low or min(xs) > high:
            continue
        if (min(first[1], second[1], third[1]) > height + closest
                or max(first[1], second[1], third[1]) < height - closest
                or min(first[2], second[2], third[2]) > depth + closest
                or max(first[2], second[2], third[2]) < depth - closest):
            continue
        polygon = (first, second, third)
        if min(xs) < low or max(xs) > high:
            polygon = axial_clip(polygon, 0, low, high)
        radial = [(y - height, z - depth) for _, y, z in polygon]
        for near, far in pairwise(radial[1:]):
            closest = min(closest, triangle_axis_distance((radial[0], near, far)))
    return closest - radius


def triangle_bounds(points):
    return tuple((min(axes), max(axes)) for axes in zip(*points, strict=True))


def boxes_overlap(first, last):
    return all(low_a < high_b and low_b < high_a
               for (low_a, high_a), (low_b, high_b) in zip(first, last, strict=True))


def offset(a, b):
    return tuple(x - y for x, y in zip(a, b, strict=True))


def cross(a, b):
    return a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]


def dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def edge_crosses_triangle(start, end, triangle):
    origin, first, last = triangle
    along = offset(end, start)
    edge_a, edge_b = offset(first, origin), offset(last, origin)
    normal_cross = cross(along, edge_b)
    determinant = dot(edge_a, normal_cross)
    if abs(determinant) < 1e-10:
        return False
    gap = offset(start, origin)
    u = dot(gap, normal_cross) / determinant
    other_cross = cross(gap, edge_a)
    v = dot(along, other_cross) / determinant
    t = dot(edge_b, other_cross) / determinant
    return -1e-5 <= u and -1e-5 <= v and u + v <= 1.00001 and .00001 < t < .99999


def frame_triangles(clip, name, pose):
    joint = clip.indexes[name]
    node = clip.asset.model["nodes"][joint]
    mesh = clip.asset.model["meshes"][node["mesh"]]
    for primitive in mesh["primitives"]:
        positions = [world(pose, joint, point) for point in clip.asset.accessor(primitive["attributes"]["POSITION"])]
        indexes = [index for index, in clip.asset.accessor(primitive["indices"])]
        for start in range(0, len(indexes), 3):
            triangle = tuple(positions[index] for index in indexes[start:start + 3])
            yield triangle_bounds(triangle), triangle


def verify_frame_clearance(vertices, mesh_faces, frame):
    bounds = triangle_bounds(vertices.values())
    near_frame = [(box, triangle) for box, triangle in frame if boxes_overlap(bounds, box)]
    if not near_frame:
        return
    for face in mesh_faces:
        skin = tuple(vertices[index] for index in face)
        bounds = triangle_bounds(skin)
        for box, machine in near_frame:
            if boxes_overlap(bounds, box):
                assert not any(edge_crosses_triangle(start, end, target)
                               for source, target in ((skin, machine), (machine, skin))
                               for start, end in zip(source, (*source[1:], source[0]), strict=True)), (
                    "The rendered leg crosses the static machine frame"
                )


def fitted_cylinder(clip, fittings, rest, carrier, preferred_span):
    """Find the exterior rings covering the requested body span in the bind pose."""
    rigs = pad_axes([world(rest, carrier, point) for point in fittings])
    assert rigs, f"Could not identify the cylinder rings of {clip.asset.model['nodes'][carrier]['name']}"
    for span, center, radius in rigs:
        if span[0] <= preferred_span[0] and span[1] >= preferred_span[1]:
            axis = local_point(rest, carrier, (0, *center))
            return span, axis, radius
    raise AssertionError(f"No rendered roller supports the intended lateral positions {preferred_span}: {rigs}")


def poses_for(clip, duration):
    return [clip.asset.sample(clip.tracks, frame / SAMPLE_RATE)
            for frame in range(round(SAMPLE_RATE * duration) + 1)]


def position_cameras(clip, equipment, blended, duration, output):
    rest, ids = clip.poses[0], clip.indexes
    front, side, extra = [rotate(rest[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert abs(front[0]) < .16 and front[2] > .65
    assert side[0] < -.90 and abs(side[2]) < .40
    assert extra[0] < -.35 and extra[2] > .35
    if output:
        fixed = [(index, point) for index, node in enumerate(clip.asset.model["nodes"])
                 if "mesh" in node and "skin" not in node for point in prop_positions(clip, node["name"])]
        bounds = camera_bounds(clip.asset, clip.tracks, clip.vertices + equipment + fixed, ids, CAMERAS,
                               duration=duration, weighted=blended)
        output.write_text(json.dumps(bounds, indent=2) + "\n")


def verify_grips(clip, faces, fittings, rest):
    result = {}
    for side in SIDES:
        palm = clip.indexes[f"Palm.{side}"]
        carrier = clip.indexes[f"Grip carrier.{side}"]
        wrap, cuff = grip_surfaces(clip, faces, palm, carrier)
        handle_center = world(rest, carrier)
        local_up = local_point(rest, carrier, (handle_center[0], handle_center[1] + 1, handle_center[2]))
        shaft_axis = max(range(3), key=lambda coordinate: abs(local_up[coordinate]))
        assert abs(local_up[shaft_axis]) > .997, "The support grips are upright"
        shaft = shaft_section(fittings[carrier], shaft_axis, span=(-.079, .077))
        rigid, blended = (grip_contact(clip, rest, carrier, skin, shaft, shaft_axis) for skin in (wrap, cuff))
        clearance = min(rigid[1], blended[1])
        gap = max(min(a, b) for a, b in zip(rigid[0], blended[0], strict=True))
        assert 0 < clearance < .003 and gap < .004, (side, mm(clearance), mm(gap))
        result[side] = mm(clearance)
    return result


def verify_visible_mechanism(clip, fittings, rest):
    pivot, stack, fixed = (clip.indexes[name] for name in (PIVOT, STACK, STATIONARY_PLATES))
    origin = world(rest, pivot)
    rims = {}
    for point in (world(rest, pivot, vertex) for vertex in fittings[pivot]):
        x, y, z = point
        if abs(hypot(y - origin[1], z - origin[2]) - .034) < .00015:
            rims.setdefault(round(x, 5), set()).add((round(y, 5), round(z, 5)))
    centers = [(x, sum(y for y, _ in rim) / len(rim), sum(z for _, z in rim) / len(rim))
               for x, rim in rims.items() if len(rim) >= 16]
    assert len(centers) == 2 and .045 < dist(*centers) < .060, "Expected both visible knee pivot bearings"
    assert all(dist(center[1:], origin[1:]) < .0002 for center in centers), "Bearings must share the knee axis"
    selected = triangle_bounds([world(rest, stack, point) for point in fittings[stack]])
    stationary = triangle_bounds([world(rest, fixed, point) for point in prop_positions(clip, STATIONARY_PLATES)])
    assert dist(selected[0], stationary[0]) < .0005, "Visible weight plates must remain laterally aligned"
    a_gap = selected[1][0] - stationary[1][1]
    assert .010 < a_gap < .018, "Selected plates should sit above the fixed stack at setup"
    return a_gap


def verify_supports(clip, faces, rest, fittings, restrained):
    seat, seat_points = support_surface(clip, faces, rest, SEAT, 1, 1, ("Pelvis",))
    back, back_points = support_surface(clip, faces, rest, BACK, 2, FORWARD, ("Spine", "Pelvis"))
    assert -.002 < seat < .004 and -.002 < back < .004, (mm(seat), mm(back))
    for points in (seat_points, back_points):
        assert len(points) >= 5 and max(p[0] for p in points) - min(p[0] for p in points) > .070
    result = {"seat": mm(seat), "back": mm(back)}
    assert (RESTRAINT in clip.indexes) == restrained
    if restrained:
        restraint = clip.indexes[RESTRAINT]
        span, middle, radius = fitted_cylinder(clip, fittings[restraint], rest, restraint, (-.17, .17))
        center = world(rest, restraint, middle)
        assert .039 < radius < .043
        for side in SIDES:
            hip, knee = [world(rest, clip.indexes[f"{name}.{side}"]) for name in ("Thigh", "Shin")]
            assert .04 < center[2] - knee[2] < .20 and .05 < center[1] - hip[1] < .18
            vertices, subset = mesh_surface(clip, faces, ("Pelvis", f"Thigh.{side}"))
            points = {index: skin_point(bind, rest) for index, bind in vertices.items()}
            gap = cylinder_gap(points, subset, span, center[1:], radius)
            assert 0 < gap < .0025, (side, mm(gap))
            result[f"thigh{side}"] = mm(gap)
    return result


def measured_wrap(clip, equipment, faces, pivot, poses):
    joints = clip.indexes
    cam = [joints[name] for name in CAM_POINTS]
    routes = [*pairwise(cam), (joints[STACK_EXIT], joints[STACK])]
    spans = [(a, b, *cable_rings(equipment, faces, a, b)) for a, b in routes]
    length_range, radius_range, anchor_errors, cam_travel_errors = [], [], [], []
    rest, lever, stack = poses[0], joints[LEVER], joints[STACK]
    for pose in poses:
        ends = [(world(pose, a, first), world(pose, b, last)) for a, b, first, last in spans]
        arc, vertical = ends[:-1], ends[-1]
        anchor_errors.extend(dist(a, b) for (_, a), (b, _) in pairwise(arc))
        for endpoint, joint in ((arc[0][0], cam[0]), (arc[-1][1], cam[-1]),
                                (vertical[0], joints[STACK_EXIT]), (vertical[1], stack)):
            anchor_errors.append(dist(endpoint, world(pose, joint)))
        assert dist((vertical[0][0], vertical[0][2]), (vertical[1][0], vertical[1][2])) < .001
        center = world(pose, pivot)[1:]
        radius_range.extend(dist(point[1:], center) for span in arc for point in span)
        length = sum(dist(*span) for span in ends)
        length_range.append(length)
        swept = .127 * radians(oriented_angle(rest[lever][1], pose[lever][1]))
        rise = world(pose, stack)[1] - world(rest, stack)[1]
        cam_travel_errors.append(abs(swept - rise))
    assert min(radius_range) > .125 and max(radius_range) < .129, "The rendered cable must follow the cam radius"
    assert max(anchor_errors) < .001, "Adjacent rendered cable segments must meet"
    cable_error = max(length_range) - min(length_range)
    assert cable_error < .002, f"Rendered cable changed total length by {mm(cable_error)} mm"
    assert max(cam_travel_errors) < .0015, "Stack travel must match the measured cam sweep"
    return {"cableLengthVariationMm": mm(cable_error), "cableJointGapMm": mm(max(anchor_errors)),
            "stackToCamTravelErrorMm": mm(max(cam_travel_errors))}


def verify_paths(clip, exercise, poses, fixed, roller_axis, mesh, frame):
    ids, rest = clip.indexes, poses[0]
    pivot, lever, roller, stack = [ids[name] for name in (PIVOT, LEVER, ROLLER, STACK)]
    span, local_center, radius = roller_axis
    ankle_axis, knees, lower_leg_gaps = [], {side: [] for side in SIDES}, []
    stack_path, pivots, fixed_errors, mirror_errors, side_offsets = [], [], [], [], []
    minimum_skin_height = float("inf")
    legs = {side: [ids[f"{joint}.{side}"] for joint in ("Thigh", "Shin", "Shoe")] for side in SIDES}
    for sample, pose in enumerate(poses):
        # All body links that hold support are stationary, so the verified
        # seat, back, restraint, and grip patches are preserved between keys.
        fixed_errors.extend(dist(world(rest, joint), world(pose, joint)) for joint in fixed)
        assert all(quat_align(rest[joint][1], pose[joint][1]) > .9999999 for joint in fixed)
        pivot_at = world(pose, pivot)
        pivots.append(pivot_at)
        assert dist(pivot_at, world(pose, lever)) < .001
        roller_center = world(pose, roller, local_center)
        ankle_axis.append(roller_center)
        stack_path.append(world(pose, stack))
        positions = {}
        for side, joints in legs.items():
            hip, knee, ankle = positions[side] = [world(pose, joint) for joint in joints]
            assert .380 < dist(hip, knee) < .410 and .35 < dist(knee, ankle) < .385
            assert abs(ankle[0] - knee[0]) < .003
            pivot_error = dist(pivot_at[1:], knee[1:])
            assert pivot_error < .0015, (side, mm(pivot_error))
            knees[side].append(angle_between(hip, knee, ankle))
            direction = ((ankle[1] - knee[1]) / dist(knee, ankle), (ankle[2] - knee[2]) / dist(knee, ankle))
            offset = roller_center[1] - knee[1], roller_center[2] - knee[2]
            length = sum(a * b for a, b in zip(direction, offset, strict=True))
            side_offset = exercise.direction * (-direction[1] * offset[0] + direction[0] * offset[1])
            assert .27 < length < .34 and .058 < side_offset < .125, (side, mm(length), mm(side_offset))
            side_offsets.append(side_offset)
        for right, left in zip(positions["R"], positions["L"], strict=True):
            mirror_errors.append(dist(right, (-left[0], left[1], left[2])))

        for body_vertices, body_faces in mesh.values():
            points = {index: skin_point(bind, pose) for index, bind in body_vertices.items()}
            lower_leg_gaps.append(cylinder_gap(points, body_faces, span, roller_center[1:], radius))
            minimum_skin_height = min(minimum_skin_height, *(point[1] for point in points.values()))
            if sample % 2 == 0:
                verify_frame_clearance(points, body_faces, frame)
    assert max(fixed_errors) < .00025 and max(mirror_errors) < .0015
    assert max(dist(pivots[0], pivot) for pivot in pivots) < .00025
    assert 0 < min(lower_leg_gaps) and max(lower_leg_gaps) < .0025, (
        "The rendered roller must maintain contact without crossing the skin",
        mm(min(lower_leg_gaps)), mm(max(lower_leg_gaps)),
    )
    assert minimum_skin_height > .025, "Both shoes must clear the floor as the lever moves"
    phases = {exercise.phase: .48, **PHASES}
    push, top, release, reset = (round(phases[name] * SAMPLE_RATE)
                                 for name in (exercise.phase, "top", "return", "reset"))
    for angles in knees.values():
        assert exercise.start_range[0] < angles[0] < exercise.start_range[1], angles[0]
        assert exercise.top_range[0] < angles[top] < exercise.top_range[1], angles[top]
        assert exercise.direction * (angles[top] - angles[0]) > 50
        assert all(exercise.direction * (b - a) > -.005 for a, b in pairwise(angles[push:top + 1]))
        assert all(exercise.direction * (b - a) < .005 for a, b in pairwise(angles[release:reset + 1]))
        assert max(abs(b - a) for a, b in pairwise(angles)) < .95
    assert exercise.direction * (ankle_axis[top][1] - ankle_axis[0][1]) > .10
    assert exercise.direction * (ankle_axis[top][2] - ankle_axis[0][2]) < -.18, (
        "The curl travels back and the extension travels forward"
    )
    for series in (ankle_axis, stack_path):
        assert max(dist(series[top], point) for point in series[top:release + 1]) < .0005
        assert max(dist(series[0], point) for point in (*series[:push + 1], *series[reset:])) < .0005
    stack_rise = stack_path[top][1] - stack_path[0][1]
    assert .12 < stack_rise < .24
    assert max(dist((point[0], point[2]), (stack_path[0][0], stack_path[0][2])) for point in stack_path) < .0001
    assert all(b[1] >= a[1] - .00005 for a, b in pairwise(stack_path[push:top + 1]))
    assert all(b[1] <= a[1] + .00005 for a, b in pairwise(stack_path[release:reset + 1]))
    return {"maximumFixedBodyDriftMm": mm(max(fixed_errors)),
            "maximumLegSymmetryErrorMm": mm(max(mirror_errors)),
            "rollerClearanceRangeMm": [mm(min(lower_leg_gaps)), mm(max(lower_leg_gaps))],
            "rollerSideOffsetMm": [mm(min(side_offsets)), mm(max(side_offsets))],
            "minimumLegHeightMm": mm(minimum_skin_height),
            "stackRiseMm": mm(stack_rise),
            "startAndTopKneeDegrees": {side: [round(angles[0], 3), round(angles[top], 3)]
                                       for side, angles in knees.items()}}


def verify(kind, path=None, bounds_output=None):
    exercise = EXERCISES[kind]
    path = path or ROOT / "app" / "animations" / f"{kind}.glb"
    clip = load_repetition(path, exercise.motion_id, duration=DURATION, joint_count=exercise.joints,
                           smooth_skin=True, frame_rate=FPS)
    asset, ids, rest = clip.asset, clip.indexes, clip.poses[0]
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == exercise.motion_id)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert metadata["form_reference"].endswith("Life_Fitness_Circuit_Series_Machine_Use_Instructions.pdf")
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == {**PHASES, exercise.phase: .48}
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    faces = mesh_faces(clip)
    equipment, machine_faces = equipment_geometry(clip)
    fittings = vertices_by_joint(equipment)
    stack_gap = verify_visible_mechanism(clip, fittings, rest)
    roller = ids[ROLLER]
    roller_axis = fitted_cylinder(clip, fittings[roller], rest, roller, (-.17, .17))
    assert .045 < roller_axis[2] < .049
    restrained = exercise.phase == "curl"
    support = verify_supports(clip, faces, rest, fittings, restrained)
    grips = verify_grips(clip, faces, fittings, rest)
    fixed_names = ["Pelvis", "Spine", "Neck", "Head", PIVOT, STACK_EXIT, CAM_TANGENT, SEAT, BACK, FRAME,
                   STATIONARY_PLATES]
    fixed_names.extend(f"{joint}.{side}" for side in SIDES
                       for joint in ("Upper arm", "Forearm", "Palm", "Grip carrier", "Thigh"))
    if restrained:
        fixed_names.append(RESTRAINT)
    fixed = [ids[name] for name in fixed_names]
    leg_mesh = {side: mesh_surface(clip, faces, tuple(f"{joint}.{side}" for joint in
                                ("Thigh", "Shin", "Shoe", "Toe contact"))) for side in SIDES}
    poses = poses_for(clip, DURATION)
    frame = list(frame_triangles(clip, FRAME, rest))
    assert frame, "Expected visible rigid machine frame"
    metrics = verify_paths(clip, exercise, poses, fixed, roller_axis, leg_mesh, frame)
    mechanical = measured_wrap(clip, equipment, machine_faces, ids[PIVOT], poses)
    position_cameras(clip, equipment, blended, DURATION, bounds_output)
    return {"bytes": asset.bytes, "sha256": asset.digest, "animationSamples": len(clip.poses),
            "contactSamples": len(poses), "supportGapsMm": support, "handShaftClearanceMm": grips,
            "stackGapAtSetupAndTopMm": [mm(stack_gap), mm(stack_gap) + metrics["stackRiseMm"]],
            **metrics, **mechanical, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exercise", choices=EXERCISES)
    parser.add_argument("asset", nargs="?", type=Path)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.exercise, args.asset, args.camera_bounds), indent=2))
