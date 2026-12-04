#!/usr/bin/env python3
"""Verify the seated row's animated joints and rendered equipment contacts."""

import argparse
from collections import defaultdict
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces, triangle_axis_distance
from verify_pushup import angle_between, camera_bounds, combine, load_repetition, rotate, skin_point, vertices_by_joint
from verify_side_plank import projected_contact_area


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/seated-cable-row.glb"
MOTION_ID = "oedb-1117"
DURATION = 6.0
CAMERAS = {"front": "Three-quarter · right front", "side": "Side · right", "extra": "Front · centered"}
HANDLE = "Close neutral handle"
OUTLET = "Fixed pulley outlet"
STATION = "Row station frame"
BENCH = "Row bench pad"


def mean_point(points):
    return tuple(sum(axis) / len(points) for axis in zip(*points))


def mesh_vertices(clip, name):
    node = clip.asset.model["nodes"][clip.indexes[name]]
    mesh = clip.asset.model["meshes"][node["mesh"]]["primitives"][0]
    return clip.asset.accessor(mesh["attributes"]["POSITION"])


def mesh_bounds(points):
    return tuple((min(axis), max(axis)) for axis in zip(*points))


def close_to(points, target, tolerance):
    return min(dist(point, target) for point in points) < tolerance


def cable_rings(clip, faces):
    handle, outlet = (clip.indexes[name] for name in (HANDLE, OUTLET))
    rings = {handle: set(), outlet: set()}
    for face in faces:
        vertices = [clip.skin[index] for index in face]
        if all(len(bind) == 1 for bind in vertices) and {bind[0][0] for bind in vertices} == {handle, outlet}:
            for (joint, point, _), in vertices:
                rings[joint].add(point)
    assert all(len(ring) == 12 for ring in rings.values()), "Expected both connected, round cable ends"
    return rings[handle], rings[outlet]


def wrapped_fingers(clip, faces, x_center, radius):
    # Finger pads are closed Handle-bound mesh components. Identify their
    # actual surfaces by topology and their position on the middle of a grip.
    handle = clip.indexes[HANDLE]
    handle_points = {index: bind[0][1] for index, bind in enumerate(clip.skin)
                     if len(bind) == 1 and bind[0][0] == handle}
    joined = defaultdict(list)
    for face in faces:
        if handle_points.keys() >= set(face):
            for first, last in zip(face, (*face[1:], face[0]), strict=True):
                joined[first].append(last)
                joined[last].append(first)
    remaining = set(joined)
    parts = []
    while remaining:
        component, pending = set(), [remaining.pop()]
        while pending:
            vertex = pending.pop()
            if vertex in component:
                continue
            component.add(vertex)
            pending.extend(joined[vertex])
        remaining.difference_update(component)
        points = [handle_points[index] for index in component]
        if all(abs(z) < .053 and hypot(x - x_center, y) < .033 for x, y, z in points):
            parts.append(component)
    assert len(parts) == 5, "Expected four fingers and one thumb on each grip"
    all_points = set().union(*parts)
    finger_faces = [face for face in faces if all_points.issuperset(face)]
    radial = {index: (handle_points[index][0] - x_center, handle_points[index][1]) for index in all_points}
    clearance = min(triangle_axis_distance(tuple(radial[index] for index in face)) for face in finger_faces) - radius
    assert 0 < clearance < .001

    contact_count = 0
    for component in parts:
        close = [radial[index] for index in component if hypot(*radial[index]) < radius + .001]
        contact_count += len(close)
        assert len(close) >= 13
        angles = {round(degrees(atan2(x, -y)) / 25) for x, y in close}
        assert len(angles) >= 6, "Each digit must curve around a grip face"
    return clearance, contact_count


def surface_to_grip_clearance(clip, faces, pose, center, half_length):
    # Also include surrounding animated palm and wrist triangles. The fixed
    # finger shells stay in the local handle frame as both forearms rotate.
    audit_points = {index for face in faces for index in face}
    world = {index: skin_point(clip.skin[index], pose) for index in audit_points}
    radial = {index: (x - center[0], z - center[2]) for index, (x, _, z) in world.items()}
    return min((triangle_axis_distance(tuple(radial[index] for index in face))
                for face in faces
                if max(world[index][1] for index in face) >= center[1] - half_length
                and min(world[index][1] for index in face) <= center[1] + half_length),
               default=float("inf"))


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=20, camera_count=4, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    faces = mesh_faces(clip)
    indexes = clip.indexes
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    phases = metadata["coach"]
    expected_order = ["setup", "pull", "hold", "return", "reset"]
    assert sorted(phases, key=lambda phase: phases[phase]["start"]) == expected_order
    assert phases["setup"]["start"] == 0 and phases["reset"]["start"] < DURATION
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert all(phase["cue"].strip() for phase in phases.values())
    pull, hold, release, reset = (round(60 * phases[name]["start"]) for name in expected_order[1:])
    assert release - hold == 60, "Show a one-second pause at the torso"

    vertices = vertices_by_joint(clip.vertices)
    pad = mesh_vertices(clip, BENCH)
    (seat_left, seat_right), (_, seat_top), (seat_front, seat_rear) = mesh_bounds(pad)
    machine = mesh_vertices(clip, STATION)
    assert min(y for _, y, _ in machine) == 0, "The machine has grounded support rails"
    palm_joints = tuple(f"Palm.{side}" for side in "RL")
    shoe_joints = tuple(f"Toe contact.{side}" for side in "RL")
    plate_bounds = {side: mesh_bounds(mesh_vertices(clip, f"Footplate.{side}")) for side in "RL"}

    grip_vertices = vertices[indexes[HANDLE]]
    grips = {}
    wrists_by_side = {}
    contact_count = 0
    grip_clearance = float("inf")
    for side, sign in (("R", 1), ("L", -1)):
        caps = [
            [point for point in grip_vertices if abs(point[2] - z) < .0001 and abs(point[1]) < .017
             and .062 < sign * point[0] < .102]
            for z in (-.076, .076)
        ]
        assert all(len(points) >= 12 for points in caps), "Expected actual metal grip vertices around both ends"
        center = tuple(mean_point(points) for points in caps)
        heel, top = center
        assert hypot(heel[0] - top[0], heel[1] - top[1]) < .001
        assert all(abs(dist(point, end) - .012) < .001 for points, end in zip(caps, center) for point in points)
        grips[side] = center
        radial_gap, count = wrapped_fingers(clip, faces, heel[0], .012)
        grip_clearance = min(grip_clearance, radial_gap)
        contact_count += count
        palms = {index for index, bind in enumerate(clip.skin)
                 if any(joint == indexes[f"Palm.{side}"] for joint, _, _ in bind)}
        wrists_by_side[side] = [face for face in faces if palms.intersection(face)]
        assert wrists_by_side[side], f"Need the wrist and handle-palm connection on {side}"
    moving_ring, fixed_ring = cable_rings(clip, faces)
    cable_ends = tuple(mean_point(ring) for ring in (moving_ring, fixed_ring))
    assert all(abs(dist(point, center) - .0036) < .0001
               for ring, center in zip((moving_ring, fixed_ring), cable_ends, strict=True) for point in ring)
    assert close_to(grip_vertices, cable_ends[0], .0151), "Cable begins at the actual handle eye"

    seat_joints = {indexes[name] for name in ("Pelvis", "Thigh.R", "Thigh.L")}
    seat_weights = [bind for bind in blended if any(joint in seat_joints for joint, _, _ in bind)]
    poses, start = [], clip.poses[0]
    foot_patches = {}
    foot_clearance, foot_drift, seat_gap, seat_overlap, torso_drift = 0, 0, 0, 0, 0
    connection_gap, max_wrist_divergence = 0, 0
    lengths, elbow_angles = [], []
    for frame in range(round(60 * DURATION) + 1):
        pose = clip.asset.sample(clip.tracks, frame / 60)

        def world(name, point=(0, 0, 0)):
            position, rotation = pose[indexes[name]]
            return combine(position, rotate(rotation, point))

        for name in ("Pelvis", "Spine", "Neck", "Head"):
            initial, initial_rotation = start[indexes[name]]
            torso_drift = max(torso_drift, dist(world(name), initial))
            assert abs(sum(a * b for a, b in zip(initial_rotation, pose[indexes[name]][1], strict=True))) > .99999
        assert angle_between(world("Pelvis"), world("Neck"), world("Head")) > 179.5

        closest_seat = {}
        for name in ("Pelvis", "Thigh.R", "Thigh.L"):
            transformed = (world(name, point) for point in vertices[indexes[name]])
            closest_seat[name] = min((y for x, y, z in transformed
                                      if seat_left <= x <= seat_right and seat_front <= z <= seat_rear),
                                     default=float("inf"))
        weighted_seat = [y for x, y, z in (skin_point(bind, pose) for bind in seat_weights)
                         if seat_left <= x <= seat_right and seat_front <= z <= seat_rear]
        seat_gap = max(seat_gap, abs(closest_seat["Pelvis"] - seat_top))
        seat_overlap = max(seat_overlap, seat_top - min(*closest_seat.values(), *weighted_seat))

        end_handle, end_machine = world(HANDLE, cable_ends[0]), world(OUTLET, cable_ends[1])
        assert abs(end_handle[0] - end_machine[0]) < .001 and abs(end_handle[1] - end_machine[1]) < .001
        assert end_machine[2] < end_handle[2] - .40, "Cable stays taut between pulley and handle"
        assert world(OUTLET) == start[indexes[OUTLET]][0]
        pulley_face = max(z for x, y, z in machine if abs(x) < .040 and abs(y - end_machine[1]) < .029)
        connection_gap = max(connection_gap, abs(end_machine[2] - pulley_face))
        lengths.append(dist(end_handle, end_machine))

        wrists = []
        elbow_pair = []
        for side, palm, shoe in zip("RL", palm_joints, shoe_joints, strict=True):
            plate_pos, (qx, qy, qz, qw) = pose[indexes[f"Footplate.{side}"]]
            inverse_plate = (-qx, -qy, -qz, qw)
            (left, right), (_, plate_top), (rear, front) = plate_bounds[side]
            sole = tuple(rotate(inverse_plate, tuple(a - b for a, b in zip(world(shoe, point), plate_pos)))
                         for point in vertices[indexes[shoe]])
            foot_drift = max(foot_drift, dist(world(shoe), start[indexes[shoe]][0]))
            foot_clearance = max(foot_clearance, abs(min(y for _, y, _ in sole) - plate_top))
            touching = [(x, y, z) for x, y, z in sole if abs(y - plate_top) < .001]
            assert all(left < x < right and rear < z < front for x, _, z in touching)
            assert min(z for _, _, z in touching) < -.095 and max(z for _, _, z in touching) > .090
            assert pose[indexes[shoe]] == start[indexes[shoe]] and pose[indexes[f"Footplate.{side}"]] == start[indexes[f"Footplate.{side}"]]
            if frame == 0:
                contact = {point: transformed for point, transformed in zip(vertices[indexes[shoe]], sole, strict=True)
                           if abs(transformed[1] - plate_top) < .001}
                foot_patches[side] = projected_contact_area(clip, indexes[shoe], contact)

            hip, knee, ankle = [world(f"{name}.{side}") for name in ("Thigh", "Shin", "Shoe")]
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            assert .40 < knee[1] < .50 and 25 < 180 - angle_between(hip, knee, ankle) < 46

            shoulder, elbow, wrist = [world(f"{name}.{side}") for name in ("Upper arm", "Forearm", "Palm")]
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .270) < .001
            assert abs(elbow[0] - shoulder[0]) < .070, "Keep the elbows close to the torso"
            lower, upper = [world(HANDLE, end) for end in grips[side]]
            center = mean_point((lower, upper))
            assert abs(lower[0] - upper[0]) < .001 and abs(lower[2] - upper[2]) < .001
            assert dist(world(palm, (0, .060, 0)), center) < .001, "Hands travel with the single handle"
            wrist_clearance = surface_to_grip_clearance(clip, wrists_by_side[side], pose, center, .076) - .012
            grip_clearance = min(grip_clearance, wrist_clearance)
            max_wrist_divergence = max(max_wrist_divergence, 180 - angle_between(elbow, wrist, center))
            elbow_pair.append(angle_between(shoulder, elbow, wrist))
            wrists.append(wrist)
        assert dist(wrists[0][1:], wrists[1][1:]) < .001, "Pull evenly on both sides"
        assert abs(elbow_pair[0] - elbow_pair[1]) < .05
        elbow_angles.append(sum(elbow_pair) / 2)
        poses.append((world("Upper arm.R"), world("Forearm.R")))

    stroke = lengths[hold] - lengths[0]
    assert .40 < stroke < .43
    assert all(a <= b + .00001 for a, b in zip(lengths[pull:hold], lengths[pull + 1:hold + 1]))
    assert max(lengths[hold:release + 1]) - min(lengths[hold:release + 1]) < .0001
    assert all(a >= b - .00001 for a, b in zip(lengths[release:reset], lengths[release + 1:reset + 1]))
    assert abs(lengths[0] - lengths[-1]) < .001
    assert 158 < elbow_angles[0] < 174 and 55 < elbow_angles[hold] < 78
    assert .025 < poses[hold][0][2] - poses[0][0][2] < .06, "Shoulder girdle retracts modestly"
    assert .06 < poses[hold][1][2] - poses[hold][0][2] < .18
    assert max(foot_clearance, foot_drift, seat_gap, seat_overlap, torso_drift, connection_gap) < .001
    assert grip_clearance > 0, f"Grip mesh penetrates a hand by {-grip_clearance * 1000:.2f} mm"
    assert min(foot_patches.values()) > .004, "Both soles need a broad brace on the plate"
    assert max_wrist_divergence < 1, f"Wrist bends beyond the forearm by {max_wrist_divergence:.2f}°"

    assert [camera["name"] for camera in clip.asset.model["cameras"]] == [
        CAMERAS["front"], CAMERAS["side"], "Rear · handle alignment", CAMERAS["extra"]
    ]
    oblique, side, front = [rotate(start[indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert -.9 < oblique[0] < -.60 and .4 < oblique[2] < .7
    assert side[0] < -.999, "Expected a true right-side view"
    assert abs(front[0]) < .001 and -.25 < front[1] < -.15 and front[2] > .97, "Expected a centered front view"
    if bounds_output:
        props = (BENCH, STATION, "Footplate.R", "Footplate.L")
        framing = clip.vertices + [(indexes[name], point) for name in props for point in mesh_vertices(clip, name)]
        bounds = camera_bounds(clip.asset, clip.tracks, framing, indexes, CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": clip.asset.bytes,
        "sha256": clip.asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": len(lengths),
        "holdSeconds": (release - hold) / 60,
        "handleTravelMm": round(1000 * stroke, 3),
        "cableAnchorGapMm": round(1000 * connection_gap, 3),
        "footplateClearanceMm": round(1000 * foot_clearance, 3),
        "bracedFootDriftMm": round(1000 * foot_drift, 3),
        "footplatePatchAreasMm2": {side: round(1e6 * area, 1) for side, area in foot_patches.items()},
        "seatClearanceMm": round(1000 * seat_gap, 3),
        "seatOverlapMm": round(1000 * seat_overlap, 3),
        "torsoMaximumDriftMm": round(1000 * torso_drift, 3),
        "minimumGripSkinClearanceMm": round(1000 * grip_clearance, 3),
        "gripContactVertices": contact_count,
        "wristDivergenceDegrees": round(max_wrist_divergence, 3),
        "setupAndFinishElbowDegrees": [round(elbow_angles[index], 2) for index in (0, hold)],
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
