#!/usr/bin/env python3
"""Verify the cable Pallof press from its exported equipment and avatar surfaces."""

import argparse
from collections import defaultdict
from itertools import chain, pairwise, product
import json
from math import dist, floor, hypot
from pathlib import Path

from verify_band_row import segment_hits
from verify_bodyweight_squat import sole_patch_areas
from verify_cable_lat_pulldown import average, cable_rings, equipment_geometry, mm
from verify_dumbbell_bench_press import world
from verify_hinge import verify_hinge_skin
from verify_machine_chest_press import grip_contact, local_point, prop_positions, quat_align
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/cable-pallof-press.glb"
MOTION_ID = "oedb-1194"
DURATION, FPS = 5.0, 60
SAMPLES_PER_SECOND = 2 * FPS
PHASES = {"setup": 0, "press": .45, "hold": 1.80, "return": 3.05, "reset": 4.45}
CAMERAS = {"front": "Front · centered", "side": "Side · right and angled", "extra": "Three-quarter · right front"}
SIDES = ("R", "L")
HANDLE = "Cable grip"
STACK = "Cable weight stack"
CABLES = (("Side cable exit", "Grip cable eye"), ("Upper cable exit", STACK))
FORWARD = -1  # glTF uses +Y up, with the avatar facing −Z.


def shaft_section(equipment, rest, handle):
    """Derive the shared shaft from its exported round end rims, with a vertical axis."""
    origin = world(rest, handle)
    vertical = local_point(rest, handle, (origin[0], origin[1] + 1, origin[2]))
    axis = max(range(3), key=lambda index: abs(vertical[index]))
    assert abs(vertical[axis]) > .997, "The grip frame must have a vertical shaft axis"
    radial_axes = tuple(index for index in range(3) if index != axis)
    rings = {}
    for joint, point in equipment:
        if joint != handle:
            continue
        radial = tuple(round(point[index], 5) for index in radial_axes)
        radius = hypot(*radial)
        if .007 < radius < .030:
            rings.setdefault((round(point[axis], 4), round(radius, 4)), set()).add(radial)
    round_rims = {}
    for (position, radius), rim in rings.items():
        if len(rim) < 8:
            continue
        center = average(rim)
        if hypot(*center) < .001:
            round_rims.setdefault(radius, []).append((position, center))
    radius, shaft = max(round_rims.items(), key=lambda item: max(item[1])[0] - min(item[1])[0])
    first, last = min(shaft), max(shaft)
    assert .12 < last[0] - first[0] < .25, "Measure both ends of a shared grip"
    center = list(average((first[1], last[1])))
    center.insert(axis, (first[0] + last[0]) / 2)
    return (tuple(center), radius, (first[0], last[0]), radial_axes), axis


def grip_surfaces(clip, faces, rest, handle, palms, axis, center):
    """Distinguish both hands' fixed wraps from their moving palm and wrist surfaces."""
    wrapped = {index: bind[0][1] for index, bind in enumerate(clip.skin)
               if len(bind) == 1 and bind[0][0] == handle}
    palm_vertices = {side: {index for index, bind in enumerate(clip.skin)
                            if any(joint == palm for joint, _, _ in bind)} for side, palm in palms.items()}
    wraps, dynamic = {}, {}
    palm_positions = {side: local_point(rest, handle, world(rest, palm))[axis] for side, palm in palms.items()}
    assert abs(palm_positions["R"] - palm_positions["L"]) > .030, "Both gripping hands must have separate stations"
    low, high = sorted(palm_positions, key=palm_positions.get)
    for side in SIDES:
        wrapped_faces, dynamic_faces = [], []
        for face in faces:
            if wrapped.keys() >= set(face):
                height = average([wrapped[index] for index in face])[axis]
                closer = low if height < center[axis] else high
                if closer == side:
                    wrapped_faces.append(face)
            elif not palm_vertices[side].isdisjoint(face):
                dynamic_faces.append(face)
        assert len(wrapped_faces) > 400 and len(dynamic_faces) > 30, "Require both formed grips and moving wrist surfaces"
        wraps[side] = wrapped_faces, {index for face in wrapped_faces for index in face}
        dynamic[side] = dynamic_faces, {index for face in dynamic_faces for index in face}
    return wraps, dynamic


def selected_stack_clearance(clip, equipment, rest):
    stack = clip.indexes[STACK]
    fixed_name = "Pallof resting weight plates"
    fixed = clip.indexes[fixed_name]
    stationary = [world(rest, fixed, point) for point in prop_positions(clip, fixed_name)]
    # The wide edges belong to the plates, clear of the centered selector rod and cable.
    plates = [world(rest, joint, point) for joint, point in equipment if joint == stack and abs(point[0]) > .080]
    return min(point[1] for point in plates) - max(point[1] for point in stationary)


def triangle_bounds(triangle):
    return tuple((min(values), max(values)) for values in zip(*triangle, strict=True))


def overlapping(first, second):
    return all(low <= other_high and other_low <= high
               for (low, high), (other_low, other_high) in zip(first, second, strict=True))


def bins(bounds):
    cell = .018
    return product(*(range(floor(low / cell), floor(high / cell) + 1) for low, high in bounds))


def handle_frame(equipment, faces, handle, shaft, axis):
    """Index visible D-handle metal and collars, leaving the measured shaft to the radial test."""
    center, radius, (low, high), radial = shaft
    triangles = []
    indexed = defaultdict(set)
    for face in faces:
        if any(equipment[index][0] != handle for index in face):
            continue
        points = tuple(equipment[index][1] for index in face)
        if all(low - .0001 <= point[axis] <= high + .0001 and
               abs(hypot(*(point[index] - center[index] for index in radial)) - radius) < .00015 for point in points):
            continue
        bounds = triangle_bounds(points)
        entry = len(triangles)
        triangles.append((points, bounds))
        for cell in bins(bounds):
            indexed[cell].add(entry)
    assert len(triangles) > 40, "Require the D-handle's visible frame around the shaft"
    return triangles, indexed


def verify_hand_frame_clearance(clip, pose, handle, hand, frame):
    """Check both triangle-edge directions so the actual fingers cannot pierce the frame."""
    faces, indices = hand
    frame_faces, indexed = frame
    points = {index: local_point(pose, handle, skin_point(clip.skin[index], pose)) for index in indices}
    for face in faces:
        triangle = tuple(points[index] for index in face)
        bounds = triangle_bounds(triangle)
        candidates = set().union(*(indexed.get(cell, ()) for cell in bins(bounds)))
        for entry in candidates:
            other, other_bounds = frame_faces[entry]
            if not overlapping(bounds, other_bounds):
                continue
            cuts_frame = any(segment_hits(first, last, (other,)) for first, last in pairwise((*triangle, triangle[0])))
            cuts_hand = any(segment_hits(first, last, (triangle,)) for first, last in pairwise((*other, other[0])))
            assert not (cuts_frame or cuts_hand), "A hand enters the D-handle frame"


def cable_clearance(clip, faces, stable, rest):
    """Prepare rigid torso triangles and deforming arm triangles for a cable intersection check."""
    static = {index: skin_point(bind, rest) for index, bind in enumerate(clip.skin)
              if all(joint in stable for joint, _, _ in bind)}
    rigid = [tuple(static[index] for index in face) for face in faces if static.keys() >= set(face)]
    rigid = [(triangle, triangle_bounds(triangle)) for triangle in rigid]
    moving_face_indices = [face for face in faces if not static.keys() >= set(face)]
    moving_vertices = {index for face in moving_face_indices for index in face if index not in static}
    return rigid, moving_face_indices, static, moving_vertices


def check_cable_intersection(clip, surfaces, pose, first, last):
    rigid, face_indices, static, moving = surfaces
    points = {**static, **{index: skin_point(clip.skin[index], pose) for index in moving}}
    cable_bounds = tuple((min(a, b), max(a, b)) for a, b in zip(first, last, strict=True))
    dynamic = (tuple(points[index] for index in face) for face in face_indices)
    candidates = [face for face, bounds in chain(rigid, ((face, triangle_bounds(face)) for face in dynamic))
                  if overlapping(cable_bounds, bounds)]
    assert not segment_hits(first, last, candidates), "The moving cable crosses the avatar's rendered surface"


def verify_motion(path, stacks, shoulder_angles, elbow_angles):
    press, hold, release, reset = (round(PHASES[name] * SAMPLES_PER_SECOND)
                                   for name in ("press", "hold", "return", "reset"))
    reach = FORWARD * (path[hold][2] - path[0][2])
    lift = stacks[hold][1] - stacks[0][1]
    assert .24 < reach < .37, "Demonstrate the press straight forward from the chest"
    assert .020 < lift < .13, "Taking up cable at the handle must lift the selected weight plates"
    for series, axis, direction in ((path, 2, FORWARD), (stacks, 1, 1)):
        assert all(direction * (last[axis] - first[axis]) >= -.00002 for first, last in pairwise(series[press:hold + 1]))
        assert all(direction * (last[axis] - first[axis]) <= .00002 for first, last in pairwise(series[release:reset + 1]))
        assert max(dist(series[hold], point) for point in series[hold:release + 1]) < .00015, "Hold the end position without moving"
        assert max(dist(series[0], point) for point in (*series[:press + 1], *series[reset:])) < .00015
        assert max(dist(first, last) for first, last in pairwise(series)) < .007, "Prevent a visible jump in the press"
    for side, angles in elbow_angles.items():
        assert 45 < angles[0] < 118 and 147 < angles[hold] < 179 and angles[hold] - angles[0] > 45
        assert abs(shoulder_angles[side][hold]) < .18, "Finish with upper arms reaching forward at chest level"
    return {"forwardTravelMm": mm(reach), "stackRiseMm": mm(lift),
            "startAndHoldElbowDegrees": {side: [round(angles[index], 3) for index in (0, hold)]
                                         for side, angles in elbow_angles.items()}}


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=23, smooth_skin=True, frame_rate=FPS)
    asset, ids, rest = clip.asset, clip.indexes, clip.poses[0]
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    faces = mesh_faces(clip)
    metadata = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert metadata["form_reference"].endswith("/332/standing-anti-rotation-press/")
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    equipment, machine_faces = equipment_geometry(clip)
    supports = {side: ids[f"Toe contact.{side}"] for side in SIDES}
    sole_areas = {side: sole_patch_areas(clip, rest, joint) for side, joint in supports.items()}
    assert all(min(areas) > .0005 for areas in sole_areas.values())
    planted = {joint: [point for index, point in clip.vertices if index == joint and abs(world(rest, joint, point)[1]) < .001]
               for joint in supports.values()}
    assert all(planted.values())
    hip, neck, head = (world(rest, ids[name]) for name in ("Pelvis", "Neck", "Head"))
    assert abs(hip[0] - average([world(rest, joint) for joint in supports.values()])[0]) < .015
    assert angle_between(hip, neck, head) > 171, "Head and trunk should share a neutral axis"
    arms = {side: tuple(ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm")) for side in SIDES}
    fixed = {ids[name] for name in ("Pelvis", "Spine", "Neck", "Head")}
    fixed.update(ids[f"{name}.{side}"] for side in SIDES for name in ("Thigh", "Shin", "Shoe", "Toe contact"))
    for side in SIDES:
        hip, knee, ankle = [world(rest, ids[f"{name}.{side}"]) for name in ("Thigh", "Shin", "Shoe")]
        assert 145 < angle_between(hip, knee, ankle) < 178, "Show a stable stance with softly bent knees"
    handle, stack = ids[HANDLE], ids[STACK]
    shaft, axis = shaft_section(equipment, rest, handle)
    wraps, hands = grip_surfaces(clip, faces, rest, handle, {side: group[-1] for side, group in arms.items()}, axis, shaft[0])
    frame_geometry = handle_frame(equipment, machine_faces, handle, shaft, axis)
    for wrap in wraps.values():
        verify_hand_frame_clearance(clip, rest, handle, wrap, frame_geometry)
    fixed_grips = {side: grip_contact(clip, rest, handle, wrap, shaft, axis) for side, wrap in wraps.items()}
    limbs = cable_clearance(clip, faces, fixed, rest)
    cables = []
    for first, last in CABLES:
        pair = ids[first], ids[last]
        cables.append((*pair, cable_rings(equipment, machine_faces, *pair)))
    gap = selected_stack_clearance(clip, equipment, rest)
    assert .0 < gap < .014

    grips, stacks, cable_spans = [], [], []
    elbow_angles, shoulder_angles = ({side: [] for side in SIDES} for _ in range(2))
    max_body_drift = max_foot_drift = max_outlet_drift = max_cable_gap = max_wrist_bend = 0
    max_quadrant_gap = 0
    min_grip_clearance = float("inf")
    samples = round(DURATION * SAMPLES_PER_SECOND) + 1
    for frame in range(samples):
        pose = asset.sample(clip.tracks, frame / SAMPLES_PER_SECOND)
        grip = world(pose, handle)
        grips.append(grip)
        stacks.append(world(pose, stack))
        assert abs(grip[0]) < .002 and abs(grip[1] - grips[0][1]) < .002, "Press along the torso midline at chest height"
        assert quat_align(rest[handle][1], pose[handle][1]) > .99999, "Keep the vertical grip upright throughout the rep"
        assert .05 < world(pose, ids["Neck"])[1] - grip[1] < .25
        for joint in fixed:
            max_body_drift = max(max_body_drift, dist(world(pose, joint), world(rest, joint)))
            assert quat_align(rest[joint][1], pose[joint][1]) > .99999, "The torso and pelvis must resist cable rotation"
        for joint, points in planted.items():
            max_foot_drift = max(max_foot_drift, *(dist(world(pose, joint, point), world(rest, joint, point)) for point in points))
        spans = []
        for index, (outlet, moving, (first, last)) in enumerate(cables):
            fixed_exit, moving_exit = world(pose, outlet, first), world(pose, moving, last)
            max_outlet_drift = max(max_outlet_drift, dist(fixed_exit, world(rest, outlet, first)))
            max_cable_gap = max(max_cable_gap, dist(fixed_exit, world(pose, outlet)), dist(moving_exit, world(pose, moving)))
            span = dist(fixed_exit, moving_exit)
            if index == 0:
                assert abs(fixed_exit[1] - moving_exit[1]) < .005
                assert abs(fixed_exit[0] - moving_exit[0]) > .82 * span, "The cable should pull from the side"
                if frame % 4 == 0:
                    check_cable_intersection(clip, limbs, pose, fixed_exit, moving_exit)
            else:
                assert fixed_exit[1] > moving_exit[1] and hypot(fixed_exit[0] - moving_exit[0], fixed_exit[2] - moving_exit[2]) < .002
            spans.append(span)
        cable_spans.append(sum(spans))
        for side, (upper, lower, palm) in arms.items():
            shoulder, elbow, wrist = [world(pose, joint) for joint in (upper, lower, palm)]
            assert dist(shoulder, world(rest, upper)) < .001
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .270) < .001
            elbow_angles[side].append(angle_between(shoulder, elbow, wrist))
            shoulder_angles[side].append(elbow[1] - shoulder[1])
            palm_forward = world(pose, palm, (0, .1, 0))
            max_wrist_bend = max(max_wrist_bend, 180 - angle_between(elbow, wrist, palm_forward))
            verify_hand_frame_clearance(clip, pose, handle, hands[side], frame_geometry)
            quadrant, clearance = grip_contact(clip, pose, handle, hands[side], shaft, axis)
            fixed_quadrant, fixed_clearance = fixed_grips[side]
            max_quadrant_gap = max(max_quadrant_gap, max(min(a, b) for a, b in zip(quadrant, fixed_quadrant, strict=True)))
            min_grip_clearance = min(min_grip_clearance, clearance, fixed_clearance)

    cable_variation = max(cable_spans) - min(cable_spans)
    assert max_body_drift < .001 and max_foot_drift < .001
    assert max_outlet_drift < .0001 and max_cable_gap < .002 and cable_variation < .003
    assert 0 < min_grip_clearance < .003 and max_quadrant_gap < .005 and max_wrist_bend < 20
    stroke = verify_motion(grips, stacks, shoulder_angles, elbow_angles)
    front, side, diagonal = [rotate(rest[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert abs(front[0]) < .10 and front[2] > .94
    assert side[0] < -.78 and abs(diagonal[0]) > .30 and diagonal[2] > .36
    if bounds_output:
        props = [(index, point) for index, node in enumerate(asset.model["nodes"])
                 if "mesh" in node and "skin" not in node for point in prop_positions(clip, node["name"])]
        bounds = camera_bounds(asset, clip.tracks, clip.vertices + equipment + props, ids, CAMERAS,
                               duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "sha256": asset.digest,
            "animationSamples": len(clip.poses), "contactSamples": samples,
            "solePatchAreasMm2": {side: [round(1e6 * area, 1) for area in areas] for side, areas in sole_areas.items()},
            "maximumBodyDriftMm": mm(max_body_drift), "maximumFootDriftMm": mm(max_foot_drift),
            "minimumHandShaftClearanceMm": mm(min_grip_clearance), "maximumWristBendDegrees": round(max_wrist_bend, 4),
            "maximumCableEndGapMm": mm(max_cable_gap), "cableLengthVariationMm": mm(cable_variation),
            "initialStackSeparationMm": mm(gap), "stroke": stroke, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
