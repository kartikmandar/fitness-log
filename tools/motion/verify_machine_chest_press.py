#!/usr/bin/env python3
"""Verify seated press contacts, guided resistance, and camera framing from a GLB."""

import argparse
from itertools import pairwise
import json
from math import acos, atan2, degrees, dist, hypot, isfinite, pi
from pathlib import Path

from verify_bodyweight_squat import sole_patch_areas
from verify_dumbbell_bench_press import clipped_pad_height, world
from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces, triangle_axis_distance
from verify_pushup import (angle_between, camera_bounds, inverse_bind_point, load_repetition, rotate,
                           skin_point, vertices_by_joint)


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/machine-chest-press.glb"
MOTION_ID = "oedb-129"
DURATION = 4.8
FPS = 60
SAMPLE_RATE = 2 * FPS
FORWARD = -1
SIDES = {"R": 1, "L": -1}
PHASES = {"setup": 0, "press": .42, "hold": 1.94, "return": 2.45, "reset": 4.32}
CAMERAS = {"front": "Front · centered", "side": "Side · right", "extra": "Three-quarter · right front"}
EQUIPMENT = "Chest press moving linkage"
SEAT = "Chest press seat pad"
BACK_PAD = "Chest press back pad"


def prop_positions(clip, name):
    node = clip.asset.model["nodes"][clip.indexes[name]]
    mesh = clip.asset.model["meshes"][node["mesh"]]
    return [point for primitive in mesh["primitives"]
            for point in clip.asset.accessor(primitive["attributes"]["POSITION"])]


def moving_equipment_geometry(clip):
    model = clip.asset.model
    node = model["nodes"][clip.indexes[EQUIPMENT]]
    skin = model["skins"][node["skin"]]
    bindings = clip.asset.accessor(skin["inverseBindMatrices"])
    vertices = []
    for primitive in model["meshes"][node["mesh"]]["primitives"]:
        attributes = primitive["attributes"]
        positions, joints, weights = [clip.asset.accessor(attributes[attribute])
                                      for attribute in ("POSITION", "JOINTS_0", "WEIGHTS_0")]
        for point, joint, weight in zip(positions, joints, weights, strict=True):
            assert weight == (1, 0, 0, 0), "Machine links should be rigid metal components"
            main_bone = joint[0]
            vertices.append((skin["joints"][main_bone], inverse_bind_point(bindings[main_bone], point)))
    return vertices


def local_point(pose, joint, point):
    origin, (x, y, z, w) = pose[joint]
    return rotate((-x, -y, -z, w), tuple(value - base for value, base in zip(point, origin, strict=True)))


def support_surface(clip, faces, start, pad_name, normal_axis, normal_sign, supported_joints):
    """Find the closest actual body triangle across a pad's front-face footprint."""
    pad = clip.indexes[pad_name]
    points = prop_positions(clip, pad_name)
    tangent = tuple(axis for axis in range(3) if axis != normal_axis)

    def to_pad_axis(point):
        return point[tangent[0]], normal_sign * point[normal_axis], point[tangent[1]]

    left, height, rear = zip(*(to_pad_axis(point) for point in points), strict=True)
    touching_plane = max(height)
    footprint = ((0, min(left), 1), (0, max(left), -1), (2, min(rear), 1), (2, max(rear), -1))
    supported = {clip.indexes[name] for name in supported_joints}
    body_vertices = {
        index: to_pad_axis(local_point(start, pad, skin_point(bind, start)))
        for index, bind in enumerate(clip.skin)
        if all(joint in supported for joint, _, _ in bind)
    }
    body_clearances = [clipped_pad_height([body_vertices[index] for index in face], footprint) - touching_plane
                       for face in faces if body_vertices.keys() >= set(face)]
    surface_gap = min(body_clearances)
    assert isfinite(surface_gap), f"The avatar does not cover the {pad_name} surface"
    support_points = [point for point in body_vertices.values()
                      if min(left) <= point[0] <= max(left) and min(rear) <= point[2] <= max(rear)
                      and abs(point[1] - touching_plane) < .007]
    return surface_gap, support_points


def shaft_section(vertices, span_axis, span=(-.077, .077)):
    """Derive the handle's cylinder from its own exported endpoint rings."""
    low, high = span
    radial_axes = tuple(axis for axis in range(3) if axis != span_axis)
    rings = [{tuple(round(point[axis], 6) for axis in radial_axes) for point in vertices
              if abs(point[span_axis] - cap) < .00004 and
              abs(hypot(*(point[axis] for axis in radial_axes)) - .012) < .00015} for cap in (low, high)]
    assert all(len(ring) >= 12 for ring in rings), "Need both circular rings of the visible machine grip"
    centers = [tuple(sum(values) / len(ring) for values in zip(*ring, strict=True)) for ring in rings]
    assert dist(*centers) < .0002 and all(hypot(*center) < .0002 for center in centers)
    radii = [dist(point, center) for ring, center in zip(rings, centers, strict=True) for point in ring]
    radius = sum(radii) / len(radii)
    assert .01185 < radius < .01215 and max(abs(rim - radius) for rim in radii) < .0001
    center = list(centers[0])
    center.insert(span_axis, (low + high) / 2)
    return tuple(center), radius, (low, high), radial_axes


def visible_bearings(vertices, half_span, radius):
    centers = []
    for lower in (False, True):
        ends = []
        for cap in (-half_span, half_span):
            ring = {(round(y, 6), round(z, 6)) for x, y, z in vertices
                    if abs(x - cap) < .00004 and (y > .3) == lower}
            assert len(ring) >= 12, "Each lever must have a visible bearing at both ends"
            center = tuple(sum(axis) / len(ring) for axis in zip(*ring, strict=True))
            assert all(abs(dist(point, center) - radius) < .0002 for point in ring)
            ends.append(center)
        assert dist(*ends) < .0002
        centers.append((0, *ends[0]))
    assert dist(centers[0], (0, 0, 0)) < .0002 and .72 < dist(*centers) < .84
    return centers


def axial_clip(polygon, axis, low, high):
    """Keep the part of a triangle crossing the finite grip along its axis."""
    for boundary, direction in ((low, 1), (high, -1)):
        inside = []
        for first, last in pairwise([*polygon, polygon[0]]):
            a = direction * (first[axis] - boundary)
            b = direction * (last[axis] - boundary)
            if a >= 0:
                inside.append(first)
            if (a >= 0) != (b >= 0):
                inside.append(tuple(x + (y - x) * a / (a - b) for x, y in zip(first, last, strict=True)))
        polygon = inside
        if not polygon:
            break
    return polygon


def grip_contact(clip, pose, handle, hands, shaft, span_axis):
    faces, indices = hands
    center, radius, (low, high), radial_axes = shaft
    points = {index: local_point(pose, handle, skin_point(clip.skin[index], pose)) for index in indices}

    def radial(point):
        return tuple(point[axis] - center[axis] for axis in radial_axes)

    quadrants = [float("inf")] * 4
    for point in points.values():
        if low <= point[span_axis] <= high:
            x, y = radial(point)
            where = int((atan2(y, x) + pi) * 2 / pi) % 4
            quadrants[where] = min(quadrants[where], abs(hypot(x, y) - radius))
    minimum = float("inf")
    for face in faces:
        triangle = [points[index] for index in face]
        if max(point[span_axis] for point in triangle) < low or min(point[span_axis] for point in triangle) > high:
            continue
        projected = [radial(point) for point in axial_clip(triangle, span_axis, low, high)]
        for first, last in pairwise(projected[1:]):
            minimum = min(minimum, triangle_axis_distance((projected[0], first, last)))
    return quadrants, minimum - radius


def quat_align(first, second):
    return abs(sum(a * b for a, b in zip(first, second, strict=True)))


def in_mm(value):
    return round(1000 * value, 4)


def oriented_angle(first, last):
    return degrees(2 * acos(min(1, quat_align(first, last))))


def verified_press_path(handles, elbow_angles):
    press, hold, release, reset = tuple(round(SAMPLE_RATE * PHASES[phase])
                                        for phase in ("press", "hold", "return", "reset"))
    travel = FORWARD * (handles[hold][2] - handles[0][2])
    assert .285 < travel < .345, "Both grips should press forward together"
    assert 52 < elbow_angles[0] < 86 and 152 < elbow_angles[hold] < 175, "Demonstrate bent-to-soft elbow extension"
    assert max(dist(handles[hold], point) for point in handles[hold:release + 1]) < .0002
    assert max(dist(handles[0], point) for point in (*handles[:press + 1], *handles[reset:])) < .0002
    assert all(FORWARD * (last[2] - first[2]) >= -.00002 for first, last in pairwise(handles[press:hold + 1]))
    assert all(FORWARD * (last[2] - first[2]) <= .00002 for first, last in pairwise(handles[release:reset + 1]))
    assert max(dist(first, last) for first, last in pairwise(handles)) < .007, "Prevent a visible jump in the press"
    assert max(point[1] for point in handles) - min(point[1] for point in handles) < .044
    assert max(point[0] for point in handles) - min(point[0] for point in handles) < .002
    return {"forwardTravelMm": in_mm(travel),
            "setupAndPeakElbowDegrees": [round(elbow_angles[index], 3) for index in (0, hold)]}


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=24, smooth_skin=True, frame_rate=FPS)
    asset, ids, rest = clip.asset, clip.indexes, clip.poses[0]
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    faces = mesh_faces(clip)
    metadata = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())

    avatars = vertices_by_joint(clip.vertices)
    machine = moving_equipment_geometry(clip)
    machine_by_pivot = vertices_by_joint(machine)
    stance = {side: ids[f"Toe contact.{side}"] for side in SIDES}
    sole_profiles = {side: sole_patch_areas(clip, rest, joint) for side, joint in stance.items()}
    floor = {joint: [point for point in avatars[joint] if abs(world(rest, joint, point)[1]) < .00001]
             for joint in stance.values()}
    assert all(floor.values()), "Both feet should make actual ground contact"

    # Measure contact once against surfaces attached to joints that stay fixed for the full loop.
    seat_gap, seat_points = support_surface(clip, faces, rest, SEAT, 1, 1, ("Pelvis", "Thigh.R", "Thigh.L"))
    back_gap, back_points = support_surface(clip, faces, rest, BACK_PAD, 2, FORWARD, ("Spine",))
    assert -.004 < seat_gap < .005, f"The pelvis should stay supported, measured {in_mm(seat_gap)} mm from the seat"
    assert -.004 < back_gap < .005, f"The spine needs light pad contact, measured {in_mm(back_gap)} mm"
    for points in (seat_points, back_points):
        assert len(points) >= 5 and max(p[0] for p in points) - min(p[0] for p in points) > .070

    pelvis, neck, head = (world(rest, ids[name]) for name in ("Pelvis", "Neck", "Head"))
    pitch = degrees(atan2(hypot(neck[0] - pelvis[0], neck[2] - pelvis[2]), neck[1] - pelvis[1]))
    assert pitch < 12 and angle_between(pelvis, neck, head) > 168, "Stay supported with the head in line"
    fixed_body = [ids[name] for name in ("Pelvis", "Spine", "Neck", "Head")]
    fixed_body.extend(ids[f"{name}.{side}"] for side in SIDES for name in ("Thigh", "Shin", "Shoe", "Toe contact"))
    joints = {side: tuple(ids[f"{name}.{side}"] for name in (
        "Upper arm", "Forearm", "Palm", "Press lever", "Guide lever", "Grip carrier")) for side in SIDES}
    grips, bearing_axes = {}, {}
    for side, (_, _, palm, press_lever, guide_lever, carrier) in joints.items():
        bearings = {}
        anchor_frame = prop_positions(clip, f"Chest press upper frame.{side}")
        frame_axes = tuple((min(axis), max(axis)) for axis in zip(*anchor_frame, strict=True))
        for lever, half_span, radius in ((press_lever, .034, .038), (guide_lever, .021, .021)):
            anchor, end = visible_bearings(machine_by_pivot[lever], half_span, radius)
            assert all(low < value < high for value, (low, high) in zip(world(rest, lever, anchor), frame_axes, strict=True))
            joint_on_carrier = local_point(rest, carrier, world(rest, lever, end))
            assert min(dist(joint_on_carrier, point) for point in machine_by_pivot[carrier]) < .022
            bearings[lever] = end, joint_on_carrier
        bearing_axes[side] = bearings

        # Determine the shaft axis from the actual authored local frame and world up.
        position = world(rest, carrier)
        shaft_up = local_point(rest, carrier, (position[0], position[1] + 1, position[2]))
        axis = max(range(3), key=lambda index: abs(shaft_up[index]))
        assert abs(shaft_up[axis]) > .997
        shaft = shaft_section(machine_by_pivot[carrier], axis)
        palm_or_wrap = {index for index, bind in enumerate(clip.skin)
                        if any(joint in (palm, carrier) for joint, _, _ in bind)}
        rigid_to_carrier = {index for index, bind in enumerate(clip.skin) if len(bind) == 1 and bind[0][0] == carrier}
        rigid_faces, dynamic_faces = [], []
        for face in faces:
            if not palm_or_wrap.isdisjoint(face):
                group = rigid_faces if rigid_to_carrier.issuperset(face) else dynamic_faces
                group.append(face)
        assert len(rigid_faces) > 400 and len(dynamic_faces) > 30, "Verify real wrap and wrist mesh surfaces"
        rigid_hand = rigid_faces, {index for face in rigid_faces for index in face}
        dynamic_hand = dynamic_faces, {index for face in dynamic_faces for index in face}
        # Rigid finger faces remain fixed relative to the shaft. Check them once, then audit the wrist through the loop.
        fixed_grip = grip_contact(clip, rest, carrier, rigid_hand, shaft, axis)
        grips[side] = fixed_grip, dynamic_hand, shaft, axis

    handles = {side: [] for side in SIDES}
    elbows = {side: [] for side in SIDES}
    max_support_drift = max_foot_drift = max_pivot_drift = max_link_mismatch = 0
    max_symmetry = max_shoulder_drift = max_quadrant_gap = max_wrist_bend = max_link_gap = 0
    grip_clearance = float("inf")
    lever_angle = {side: 0.0 for side in SIDES}
    samples = round(DURATION * SAMPLE_RATE) + 1
    for frame in range(samples):
        pose = asset.sample(clip.tracks, frame / SAMPLE_RATE)
        for joint in fixed_body:
            max_support_drift = max(max_support_drift, dist(world(pose, joint), world(rest, joint)))
            assert quat_align(rest[joint][1], pose[joint][1]) > .99999, "The trunk and lower body stay against their supports"
        for joint, points in floor.items():
            max_foot_drift = max(max_foot_drift, *(dist(world(rest, joint, p), world(pose, joint, p)) for p in points))
        for side, (upper, forearm, palm, press_lever, guide_lever, carrier) in joints.items():
            fixed_grip, hand, shaft, axis = grips[side]
            shoulder, elbow, wrist = (world(pose, joint) for joint in (upper, forearm, palm))
            handle = world(pose, carrier, shaft[0])
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .270) < .001
            assert -.025 < shoulder[1] - elbow[1] < .24, "The elbows cannot climb above the padded shoulder line"
            assert .035 < shoulder[1] - handle[1] < .20, "The grip should remain below the shoulder"
            assert FORWARD * (handle[2] - shoulder[2]) > .20, "The handles cannot drop behind the chest"
            max_wrist_bend = max(max_wrist_bend, 180 - angle_between(elbow, wrist, handle))
            max_shoulder_drift = max(max_shoulder_drift, dist(shoulder, world(rest, upper)))
            elbows[side].append(angle_between(shoulder, elbow, wrist))
            handles[side].append(handle)

            for hinge in (press_lever, guide_lever):
                max_pivot_drift = max(max_pivot_drift, dist(world(rest, hinge), world(pose, hinge)))
                end, link = bearing_axes[side][hinge]
                max_link_gap = max(max_link_gap, dist(world(pose, hinge, end), world(pose, carrier, link)))
            main_turn, guide_turn = [oriented_angle(rest[hinge][1], pose[hinge][1]) for hinge in (press_lever, guide_lever)]
            lever_angle[side] = max(lever_angle[side], main_turn)
            max_link_mismatch = max(max_link_mismatch, abs(main_turn - guide_turn))
            shaft_axis = tuple(1 if index == axis else 0 for index in range(3))
            assert abs(rotate(pose[carrier][1], shaft_axis)[1]) > .997, "The carrier must keep the shaft upright"
            quadrants, clearance = grip_contact(clip, pose, carrier, hand, shaft, axis)
            max_quadrant_gap = max(max_quadrant_gap, max(min(a, b) for a, b in zip(quadrants, fixed_grip[0], strict=True)))
            grip_clearance = min(grip_clearance, clearance, fixed_grip[1])
        x, y, z = handles["L"][-1]
        max_symmetry = max(max_symmetry, dist(handles["R"][-1], (-x, y, z)))
        assert abs(elbows["R"][-1] - elbows["L"][-1]) < .6

    assert max_support_drift < .001 and max_foot_drift < .001 and max_pivot_drift < .001
    assert all(20 < value < 26 for value in lever_angle.values())
    assert max_link_mismatch < .08 and max_link_gap < .001 and max_symmetry < .002 and max_shoulder_drift < .017
    assert max_wrist_bend < 4 and max_quadrant_gap < .003 and .0 < grip_clearance < .002
    path_results = {side: verified_press_path(handles[side], elbows[side]) for side in SIDES}
    front, side, extra = [rotate(rest[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert abs(front[0]) < .08 and front[2] > .94
    assert side[0] < -.95 and abs(side[2]) < .27
    assert extra[0] < -.45 and extra[2] > .45
    if bounds_output:
        fixed_props = [(index, point) for index, node in enumerate(asset.model["nodes"])
                       if "mesh" in node and "skin" not in node
                       for point in prop_positions(clip, node["name"])]
        bounds = camera_bounds(asset, clip.tracks, clip.vertices + machine + fixed_props, ids, CAMERAS,
                               duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": asset.bytes, "sha256": asset.digest,
        "animationSamples": len(clip.poses), "contactSamples": samples,
        "solePatchAreasMm2": {side: [round(1e6 * area, 1) for area in areas] for side, areas in sole_profiles.items()},
        "seatAndBackPadGapsMm": {"seat": in_mm(seat_gap), "back": in_mm(back_gap)},
        "maximumBodyDriftMm": in_mm(max_support_drift), "maximumFootDriftMm": in_mm(max_foot_drift),
        "maximumPivotDriftMm": in_mm(max_pivot_drift), "maximumShoulderDriftMm": in_mm(max_shoulder_drift),
        "leverSweepDegrees": {side: round(value, 3) for side, value in lever_angle.items()},
        "maxLinkAngleMismatchDegrees": round(max_link_mismatch, 4), "maxCarrierBearingGapMm": in_mm(max_link_gap),
        "maxSymmetryErrorMm": in_mm(max_symmetry), "maxWristBendDegrees": round(max_wrist_bend, 4),
        "minimumHandShaftClearanceMm": in_mm(grip_clearance), "maximumHandQuadrantGapMm": in_mm(max_quadrant_gap),
        "stroke": path_results,
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
