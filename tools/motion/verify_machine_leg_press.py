#!/usr/bin/env python3
"""Verify supports, joint paths and selectorized motion from the exported leg press."""

import argparse
from itertools import pairwise
import json
from math import cos, dist, radians, sin
from pathlib import Path

from verify_cable_lat_pulldown import cable_rings, equipment_geometry, grip_surfaces
from verify_dumbbell_bench_press import world
from verify_dumbbell_goblet_squat import clip_polygon, support_area
from verify_hinge import verify_hinge_skin
from verify_machine_chest_press import grip_contact, local_point, prop_positions, quat_align, shaft_section, support_surface
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/machine-leg-press.glb"
MOTION_ID = "oedb-371"
DURATION, FPS = 5.2, 60
SAMPLE_RATE = FPS * 2
PHASES = {"setup": 0, "extend": .48, "top": 2.10, "return": 2.75, "reset": 4.70}
CAMERAS = {"front": "Front · centered", "side": "Side · right", "extra": "Three-quarter · right front"}
SIDES = ("R", "L")
CARRIAGE = "Footplate carriage"
STACK = "Weight stack"
STATIONARY_PLATES = "Leg press stationary plates"
SEAT = "Leg press seat pad"
BACK_PAD = "Leg press back pad"
CABLES = (("Fixed cable exit", "Carriage cable eye"), ("Stack cable exit", STACK))
UP, FORWARD = 1, -1
# The export maps Blender +Z up and +Y forward to +Y up and −Z forward.
# The plate tips eight degrees off vertical, and its normal points toward the seat.
SLOPE_SIN, SLOPE_COS = sin(radians(8)), cos(radians(8))


def mm(value):
    return round(1000 * value, 4)


def plate_coordinates(point, center):
    lateral, height, depth = (axis - offset for axis, offset in zip(point, center, strict=True))
    return lateral, SLOPE_SIN * height + SLOPE_COS * depth, SLOPE_COS * height - SLOPE_SIN * depth


def plate_surface(points, center):
    coordinates = [plate_coordinates(point, center) for point in points]
    # The fitted plate face lies close to the carriage origin. Any ornamental
    # ribs must be recessed or lie outside the actual sole footprints.
    front = [point for point in coordinates if abs(point[1]) < .001]
    assert len(set(front)) >= 4, "Require the actual planar face of the exported plate"
    xs, depths, zs = zip(*front, strict=True)
    assert max(xs) - min(xs) > .40 and max(zs) - min(zs) > .28
    assert max(depths) - min(depths) < .0002, "Require a flat sole support surface"
    return max(depths), (min(xs), max(xs), min(zs), max(zs))


def foot_contact(clip, faces, pose, carriage, rigid, surface):
    plate_depth, (left, right, bottom, top), plate_triangles = surface
    footprint = (((-1, 0, 0), -left), ((1, 0, 0), right), ((0, 0, -1), -bottom), ((0, 0, 1), top))
    center = world(pose, carriage)
    vertices = {index: plate_coordinates(skin_point(clip.skin[index], pose), center)
                for index in rigid}
    triangles = [tuple(vertices[index] for index in face) for face in faces if rigid.issuperset(face)]
    assert len(triangles) > 160, "Measure the rendered shoe surfaces"
    overlap = [clip_polygon(triangle, footprint) for triangle in triangles]
    clearance = min(point[1] - plate_depth for polygon in overlap for point in polygon)
    toe_width, _, toe_depth = zip(*vertices.values(), strict=True)
    toe_footprint = (((-1, 0, 0), -min(toe_width)), ((1, 0, 0), max(toe_width)),
                     ((0, 0, -1), -min(toe_depth)), ((0, 0, 1), max(toe_depth)))
    under_foot = [clip_polygon(triangle, toe_footprint) for triangle in plate_triangles]
    assert max(point[1] for polygon in under_foot for point in polygon) <= plate_depth + .000025, (
        "No plate detail may rise through the rendered shoe footprint"
    )
    assert 0 < clearance < .001, "Both soles must be in contact without entering the plate"
    contact = [clip_polygon(triangle, (*footprint, ((0, 1, 0), plate_depth + .0015))) for triangle in triangles]
    contact = [polygon for polygon in contact if polygon]
    footprint_depths = [vertex[2] for polygon in contact for vertex in polygon]
    first, last = min(footprint_depths), max(footprint_depths)
    assert last - first > .18, "Contact should span almost the whole visible shoe"
    heel_edge = first + .33 * (last - first)
    forefoot_edge = last - .33 * (last - first)
    heel = sum(support_area(clip_polygon(polygon, (((0, 0, 1), heel_edge),))) for polygon in contact)
    forefoot = sum(support_area(clip_polygon(polygon, (((0, 0, -1), -forefoot_edge),))) for polygon in contact)
    assert min(heel, forefoot) > .0005, "Require both a heel and a forefoot contact area"
    return clearance, (heel, forefoot)


def measure_plate_separation(clip, selected, rest):
    fixed_joint = clip.indexes[STATIONARY_PLATES]
    stationary = [world(rest, fixed_joint, point) for point in prop_positions(clip, STATIONARY_PLATES)]
    moving = [world(rest, clip.indexes[STACK], point) for point in selected]
    assert all(abs(access(moving)[0] - access(stationary)[0]) < .001 for access in (max, min)), (
        "The selected plates should stay aligned with the visible stack underneath"
    )
    return min(point[UP] for point in moving) - max(point[UP] for point in stationary)


def verify_stroke(carriage, stacks, knees):
    press, top, release, reset = (round(PHASES[name] * SAMPLE_RATE) for name in ("extend", "top", "return", "reset"))
    travel = FORWARD * (carriage[top][2] - carriage[0][2])
    rise = stacks[top][1] - stacks[0][1]
    assert .205 < travel < .220 and abs(travel - rise) < .00015, "Plate movement must drive the same travel at the stack"
    for positions, axis, sign in ((carriage, 2, FORWARD), (stacks, 1, 1)):
        assert max(dist(positions[top], point) for point in positions[top:release + 1]) < .0001
        assert max(dist(positions[0], point) for point in (*positions[:press + 1], *positions[reset:])) < .0001
        assert all(sign * (b[axis] - a[axis]) >= -.00002 for a, b in pairwise(positions[press:top + 1]))
        assert all(sign * (b[axis] - a[axis]) <= .00002 for a, b in pairwise(positions[release:reset + 1]))
        assert max(dist(a, b) for a, b in pairwise(positions)) < .004, "No sudden departure or return"
        stationary_axes = tuple(index for index in range(3) if index != axis)
        assert all(max(abs(point[index] - positions[0][index]) for index in stationary_axes) < .0001
                   for point in positions), "The carriage and stack need straight guide travel"
    start_range = [angles[0] for angles in knees.values()]
    top_range = [angles[top] for angles in knees.values()]
    assert all(84 < angle < 100 for angle in start_range), "Start around a right angle"
    assert all(146 < angle < 170 for angle in top_range), "Keep visibly soft knees at full travel"
    for angles in knees.values():
        assert max(angles) < 170 and min(angles) > 84
        assert max(abs(first - last) for first, last in pairwise(angles)) < .80, "Knees must articulate smoothly"
        assert all(last >= first - .005 for first, last in pairwise(angles[press:top + 1]))
        assert all(last <= first + .005 for first, last in pairwise(angles[release:reset + 1]))
    return {"footplateTravelMm": mm(travel), "stackRiseMm": mm(rise),
            "startAndTopKneeDegrees": {side: [round(angles[index], 3) for index in (0, top)]
                                       for side, angles in knees.items()}}


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=25, smooth_skin=True, frame_rate=FPS)
    asset, ids, rest = clip.asset, clip.indexes, clip.poses[0]
    knees = [{ids[f"Thigh.{side}"], ids[f"Shin.{side}"]} for side in SIDES]
    blended, skin_metrics = verify_hinge_skin(
        clip, fabric_reference=None, edge_expansion_limit=lambda joints: 2.02 if joints in knees else 2,
    )
    metadata = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert metadata["form_reference"].endswith("/154/seated-leg-press/")
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    faces = mesh_faces(clip)
    equipment, machine_faces = equipment_geometry(clip)
    fittings = vertices_by_joint(equipment)
    carriage, stack = ids[CARRIAGE], ids[STACK]
    center = world(rest, carriage)
    plate = plate_surface([world(rest, carriage, point) for point in fittings[carriage]], center)
    plate_vertices = {index: plate_coordinates(world(rest, joint, point), center)
                      for index, (joint, point) in enumerate(equipment) if joint == carriage}
    plate_triangles = [tuple(plate_vertices[index] for index in face) for face in machine_faces
                       if plate_vertices.keys() >= set(face)]
    initial_stack_gap = measure_plate_separation(clip, fittings[stack], rest)
    assert .010 < initial_stack_gap < .015, "The selected plates start close to the fixed stack without merging"
    foot_results = {}
    grip_results = {}
    fixed_parts = [ids[name] for name in ("Pelvis", "Spine", "Neck", "Head")]
    legs = {}
    toes = {}
    for side in SIDES:
        upper, forearm, palm, carrier = (ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm", "Grip carrier"))
        fixed_parts.extend((upper, forearm, palm, carrier))
        legs[side] = tuple(ids[f"{name}.{side}"] for name in ("Thigh", "Shin", "Shoe"))
        toe = ids[f"Toe contact.{side}"]
        toes[side] = toe
        rigid = {index for index, bind in enumerate(clip.skin) if len(bind) == 1 and bind[0][0] == toe}
        foot_results[side] = foot_contact(clip, faces, rest, carriage, rigid, (*plate, plate_triangles))
        rigid_wrap, wrist = grip_surfaces(clip, faces, palm, carrier)
        around = world(rest, carrier)
        local_up = local_point(rest, carrier, (around[0], around[1] + 1, around[2]))
        shaft_axis = max(range(3), key=lambda index: abs(local_up[index]))
        assert abs(local_up[shaft_axis]) > .997, "The support grips are upright"
        shaft = shaft_section(fittings[carrier], shaft_axis, span=(-.080, .077))
        fixed_fingers = grip_contact(clip, rest, carrier, rigid_wrap, shaft, shaft_axis)
        cuff = grip_contact(clip, rest, carrier, wrist, shaft, shaft_axis)
        clearance = min(fixed_fingers[1], cuff[1])
        gap = max(min(a, b) for a, b in zip(fixed_fingers[0], cuff[0], strict=True))
        assert 0 < clearance < .003 and gap < .004, "Fixed hands wrap both visible handles without intersecting"
        grip_results[side] = clearance

    # These contact patches depend on fixed bones, so their geometry is
    # unchanged throughout the loop even while the thighs articulate.
    seat_gap, seat_points = support_surface(clip, faces, rest, SEAT, UP, 1, ("Pelvis",))
    back_gap, back_points = support_surface(clip, faces, rest, BACK_PAD, 2, FORWARD, ("Spine", "Pelvis"))
    assert -.004 < seat_gap < .005 and -.004 < back_gap < .005, (mm(seat_gap), mm(back_gap))
    for points in (seat_points, back_points):
        assert len(points) >= 5 and max(p[0] for p in points) - min(p[0] for p in points) > .07
    cable_joints = [(ids[first], ids[last]) for first, last in CABLES]
    cables = [(first, last, cable_rings(equipment, machine_faces, first, last)) for first, last in cable_joints]
    samples = round(DURATION * SAMPLE_RATE) + 1
    carriage_path, stack_path, cable_lengths = [], [], []
    knee_angles = {side: [] for side in SIDES}
    model_drift = foot_drift = mirror_error = track_deviation = cable_gap = anchor_drift = 0
    for frame in range(samples):
        pose = asset.sample(clip.tracks, frame / SAMPLE_RATE)
        carriage_path.append(world(pose, carriage))
        stack_path.append(world(pose, stack))
        for joint in (*fixed_parts, carriage, stack):
            assert quat_align(rest[joint][1], pose[joint][1]) > .9999999, "No rolling of the body or guided carriage"
        model_drift = max(model_drift, *(dist(world(rest, joint), world(pose, joint)) for joint in fixed_parts))
        lengths = []
        for fixed, moving, (first, last) in cables:
            fixed_center, moving_center = world(pose, fixed, first), world(pose, moving, last)
            lengths.append(dist(fixed_center, moving_center))
            anchor_drift = max(anchor_drift, dist(fixed_center, world(rest, fixed, first)))
            cable_gap = max(cable_gap, dist(fixed_center, world(pose, fixed)), dist(moving_center, world(pose, moving)))
        cable_lengths.append(sum(lengths))
        side_positions = {}
        for side, (hip_joint, knee_joint, ankle_joint) in legs.items():
            toe = toes[side]
            # Both of these rigid shoe frames keep a constant orientation;
            # their relative translations therefore bound every sole vertex.
            assert quat_align(rest[toe][1], pose[toe][1]) > .9999999
            foot_drift = max(foot_drift, dist(local_point(rest, carriage, world(rest, toe)),
                                              local_point(pose, carriage, world(pose, toe))))
            hip, knee, ankle = (world(pose, joint) for joint in (hip_joint, knee_joint, ankle_joint))
            assert .385 < dist(hip, knee) < .415 and .350 < dist(knee, ankle) < .385
            assert abs(dist(hip, knee) - dist(world(rest, hip_joint), world(rest, knee_joint))) < .001
            assert abs(dist(knee, ankle) - dist(world(rest, knee_joint), world(rest, ankle_joint))) < .001
            track_deviation = max(track_deviation, abs(knee[0] - ankle[0]))
            side_positions[side] = hip, knee, ankle
            knee_angles[side].append(angle_between(hip, knee, ankle))
        for right, left in zip(side_positions["R"], side_positions["L"], strict=True):
            mirror_error = max(mirror_error, dist(right, (-left[0], left[1], left[2])))
    assert model_drift < .0002 and foot_drift < .0005 and mirror_error < .001 and track_deviation < .025
    assert anchor_drift < .0001 and cable_gap < .003 and max(cable_lengths) - min(cable_lengths) < .0002
    stroke = verify_stroke(carriage_path, stack_path, knee_angles)
    front, side, extra = [rotate(rest[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert abs(front[0]) < .10 and front[2] > .68 and side[0] < -.95 and abs(side[2]) < .27
    assert extra[0] < -.35 and extra[2] > .35
    if bounds_output:
        fixed = [(index, point) for index, node in enumerate(asset.model["nodes"])
                 if "mesh" in node and "skin" not in node for point in prop_positions(clip, node["name"])]
        bounds = camera_bounds(asset, clip.tracks, clip.vertices + equipment + fixed, ids, CAMERAS,
                               duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "sha256": asset.digest,
            "animationSamples": len(clip.poses), "contactSamples": samples,
            "seatAndBackPadGapsMm": {"seat": mm(seat_gap), "back": mm(back_gap)},
            "solePatchAreasMm2": {side: [round(area * 1_000_000, 1) for area in areas]
                                 for side, (_, areas) in foot_results.items()},
            "soleClearanceMm": {side: mm(gap) for side, (gap, _) in foot_results.items()},
            "maximumBodyDriftMm": mm(model_drift), "maximumSoleSlipMm": mm(foot_drift),
            "maximumMirroringErrorMm": mm(mirror_error), "maximumKneeTrackingOffsetMm": mm(track_deviation),
            "maximumPulleyGapMm": mm(cable_gap), "cableLengthVariationMm": mm(max(cable_lengths) - min(cable_lengths)),
            "minimumHandShaftClearanceMm": {side: mm(gap) for side, gap in grip_results.items()},
            "stackGapAtSetupAndTopMm": [mm(initial_stack_gap), mm(initial_stack_gap) + stroke["stackRiseMm"]],
            "stroke": stroke, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
