#!/usr/bin/env python3
"""Check the exported seated cable pulldown, machine load and contact surfaces."""

import argparse
import json
from itertools import pairwise
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_bodyweight_squat import sole_patch_areas
from verify_dumbbell_bench_press import world
from verify_dumbbell_goblet_squat import clip_polygon, support_area
from verify_hinge import verify_hinge_skin
from verify_machine_chest_press import axial_clip, grip_contact, local_point, prop_positions, quat_align, support_surface
from verify_pull_up import mesh_faces, triangle_axis_distance
from verify_pushup import angle_between, camera_bounds, inverse_bind_point, load_repetition, rotate, skin_point


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/cable-lat-pulldown.glb"
MOTION_ID = "openbody-lat-pulldown-cable-e54b244975"
DURATION, FPS = 4.8, 60
SAMPLES_PER_SECOND = 2 * FPS
PHASES = {"setup": 0, "pull": .40, "hold": 1.94, "return": 2.45, "reset": 4.30}
CAMERAS = {"front": "Front · centered", "side": "Side · right", "extra": "Three-quarter · right front"}
SIDES = ("R", "L")
Y_UP = 1  # glTF export rotates Blender's +Z up and +Y forward to +Y up and −Z forward.
FORWARD = -1
BAR = "Pulldown bar"
STACK = "Weight stack"
SEAT = "Pulldown seat pad"
PADS = "Pulldown thigh pads"
CABLES = (("Cable exit", "Bar eye"), ("Stack cable exit", STACK))


def average(points):
    return tuple(sum(axis) / len(points) for axis in zip(*points, strict=True))


def mm(value):
    return round(1000 * value, 4)


def equipment_geometry(clip, *, mesh_name=None):
    """Use inverse bind matrices to locate each exported prop vertex on its rigid joint."""
    model = clip.asset.model
    bindings = []
    faces = []
    avatar_mesh = model["meshes"][0]
    for node in model["nodes"]:
        if "skin" not in node or "mesh" not in node:
            continue
        if mesh_name is not None and node["name"] != mesh_name:
            continue
        mesh = model["meshes"][node["mesh"]]
        if mesh is avatar_mesh:
            continue
        skin = model["skins"][node["skin"]]
        inverses = clip.asset.accessor(skin["inverseBindMatrices"])
        for primitive in mesh["primitives"]:
            position, joint, weight = [clip.asset.accessor(primitive["attributes"][key])
                                       for key in ("POSITION", "JOINTS_0", "WEIGHTS_0")]
            for weights in weight:
                assert weights == (1, 0, 0, 0), "Machine geometry must use rigid attachment points"
            start = len(bindings)
            bindings.extend((skin["joints"][joints[0]], inverse_bind_point(inverses[joints[0]], point))
                            for point, joints in zip(position, joint, strict=True))
            indices = [start + index for index, in clip.asset.accessor(primitive["indices"])]
            faces.extend(tuple(indices[index:index + 3]) for index in range(0, len(indices), 3))
    assert bindings and faces, "Check the actual equipment meshes rather than empty rig markers"
    return bindings, faces


def cable_rings(bindings, faces, first, last):
    """Recover the rim on each end of a continuous cable from faces crossing its two bones."""
    ring = {first: set(), last: set()}
    for face in faces:
        attached = {bindings[index][0] for index in face}
        if attached == ring.keys():
            for index in face:
                joint, point = bindings[index]
                ring[joint].add(tuple(round(axis, 6) for axis in point))
    centers = []
    for points in ring.values():
        assert 6 <= len(points) <= 24, "Require the two rings of a continuous rendered cable"
        center = average(points)
        radii = [dist(point, center) for point in points]
        assert .001 < min(radii) <= max(radii) < .02 and max(radii) - min(radii) < .00015
        centers.append(center)
    return tuple(centers)


def shaft_section(bindings, rest, bar, grip):
    """Locate the straight grip cylinder from the two rim surfaces near the grip axis."""
    points = [local_point(rest, grip, world(rest, joint, point)) for joint, point in bindings if joint == bar]
    origin = world(rest, grip)
    span = local_point(rest, grip, (origin[0] + 1, origin[1], origin[2]))
    axis = max(range(3), key=lambda index: abs(span[index]))
    assert abs(span[axis]) > .997, "The grip frame must have a horizontal bar axis"
    radial_axes = tuple(index for index in range(3) if index != axis)
    rims = {}
    for point in points:
        if abs(point[axis]) > .125:
            continue
        radial = tuple(round(point[index], 5) for index in radial_axes)
        radius = hypot(*radial)
        if .007 < radius < .023:
            key = round(point[axis], 4), round(radius, 4)
            rims.setdefault(key, set()).add(radial)
    round_rims = {}
    for (position, radius), rim in rims.items():
        if len(rim) < 8:
            continue
        center = average(rim)
        if hypot(*center) < .001:
            round_rims.setdefault(radius, []).append((position, center))
    radius, sleeve = max(round_rims.items(), key=lambda item: max(item[1])[0] - min(item[1])[0])
    first, last = min(sleeve), max(sleeve)
    assert .13 < last[0] - first[0] < .17 and .0128 < radius < .0132, "Measure the two rubber sleeve rims"
    center = list(average((first[1], last[1])))
    center.insert(axis, (first[0] + last[0]) / 2)
    # Grip contact measures radial distance against the local center of the shaft.
    # The sleeve's longitudinal center need not coincide with the hand joint.
    return (tuple(center), radius, (first[0], last[0]), radial_axes), axis


def selected_plate_clearance(clip, equipment, rest):
    """Measure the visible break between the moving selector plates and the plates left below."""
    stack = clip.indexes[STACK]
    fixed = clip.indexes["Pulldown stationary plates"]
    stationary = [world(rest, fixed, point) for point in prop_positions(clip, "Pulldown stationary plates")]
    # Side edges distinguish the wide selector plates from the narrow central rod and cable.
    selected = [world(rest, node, point) for node, point in equipment if node == stack and abs(point[0]) > .12]
    return min(point[Y_UP] for point in selected) - max(point[Y_UP] for point in stationary)


def thigh_pad_contact(clip, faces, rest, side):
    """Clip the actual thigh surface to the underside of one of the two pads."""
    pad = clip.indexes[PADS]
    sign = 1 if side == "R" else -1
    points = prop_positions(clip, PADS)
    side_pad = [(x, -y, z) for x, y, z in points if sign * x > 0]
    lateral, height, fore_aft = zip(*side_pad, strict=True)
    underside = max(height)
    footprint = (((-1, 0, 0), -min(lateral)), ((1, 0, 0), max(lateral)),
                 ((0, 0, -1), -min(fore_aft)), ((0, 0, 1), max(fore_aft)))
    supported = {clip.indexes[name] for name in ("Pelvis", f"Thigh.{side}", f"Shin.{side}")}
    vertices = {}
    for index, bind in enumerate(clip.skin):
        if all(joint in supported for joint, _, _ in bind):
            x, y, z = local_point(rest, pad, skin_point(bind, rest))
            vertices[index] = (x, -y, z)
    patches = [clip_polygon([vertices[index] for index in face], footprint)
               for face in faces if vertices.keys() >= set(face)]
    gap = min(point[1] for polygon in patches for point in polygon) - underside
    near_underside = (((0, 1, 0), underside + .007),)
    area = sum(support_area(clip_polygon(polygon, near_underside)) for polygon in patches if polygon)
    return gap, area


def grip_surfaces(clip, faces, palm, carrier):
    """Distinguish the rigid digits from the blended wrist and cuff."""
    hand = {index for index, bind in enumerate(clip.skin)
            if any(joint in (palm, carrier) for joint, _, _ in bind)}
    rigid = {index for index, bind in enumerate(clip.skin) if len(bind) == 1 and bind[0][0] == carrier}
    fixed_faces, dynamic_faces = [], []
    for face in faces:
        if not hand.isdisjoint(face):
            group = fixed_faces if rigid.issuperset(face) else dynamic_faces
            group.append(face)
    assert len(fixed_faces) > 400 and len(dynamic_faces) > 30, "Require visible rounded wraps and blended wrists"
    return ((fixed_faces, {index for face in fixed_faces for index in face}),
            (dynamic_faces, {index for face in dynamic_faces for index in face}))


def torso_triangles(clip, faces, rest):
    joints = {clip.indexes[name] for name in ("Pelvis", "Spine", "Neck", "Head")}
    vertices = {index: skin_point(bind, rest) for index, bind in enumerate(clip.skin)
                if all(joint in joints for joint, _, _ in bind)}
    triangles = [tuple(vertices[index] for index in face) for face in faces if vertices.keys() >= set(face)]
    assert len(triangles) > 100, "Measure actual head and chest triangles"
    return triangles


def bar_clearance(triangles, bar_center, half_span, radius):
    """Measure the minimum gap to the bar core from the torso and head triangles."""
    nearest = float("inf")
    for triangle in triangles:
        if min(point[0] for point in triangle) > half_span or max(point[0] for point in triangle) < -half_span:
            continue
        # When a torso patch is distant from the moving bar, its AABB proves
        # it cannot set the nearest distance and no projection is necessary.
        bracket = [(min(values), max(values)) for values in zip(*triangle, strict=True)]
        closest = [max(low - axis, axis - high, 0) for axis, (low, high) in zip(bar_center[1:], bracket[1:], strict=True)]
        if hypot(*closest) >= nearest:
            continue
        projected = [(point[1] - bar_center[1], point[2] - bar_center[2])
                     for point in axial_clip(triangle, 0, -half_span, half_span)]
        for first, last in pairwise(projected[1:]):
            nearest = min(nearest, triangle_axis_distance((projected[0], first, last)))
    return nearest - radius


def verify_stroke(bars, stacks, shoulders, elbows, elbow_angles):
    start_pull, hold, release, reset = (round(PHASES[name] * SAMPLES_PER_SECOND)
                                       for name in ("pull", "hold", "return", "reset"))
    descent = bars[0][Y_UP] - bars[hold][Y_UP]
    rise = stacks[hold][Y_UP] - stacks[0][Y_UP]
    assert .45 < descent < .76 and abs(descent - rise) < .012, "Bar descent must raise the selected weight stack"
    for series, increasing in ((bars, False), (stacks, True), (shoulders, False)):
        direction = 1 if increasing else -1
        assert all(direction * (last[Y_UP] - first[Y_UP]) >= -.00002 for first, last in pairwise(series[start_pull:hold + 1]))
        assert all(direction * (last[Y_UP] - first[Y_UP]) <= .00002 for first, last in pairwise(series[release:reset + 1]))
        assert max(dist(series[hold], point) for point in series[hold:release + 1]) < .0001
        assert max(dist(series[0], point) for point in (*series[:start_pull + 1], *series[reset:])) < .0001
        assert max(dist(first, last) for first, last in pairwise(series)) < .012, "The repetition must not jump"
    shoulder_drop = shoulders[0][Y_UP] - shoulders[hold][Y_UP]
    assert .015 < shoulder_drop < .06, "Both shoulders should move down from the overhead reach"
    assert 136 < elbow_angles[0] < 179 and 38 < elbow_angles[hold] < 103 and elbow_angles[0] - elbow_angles[hold] > 44
    assert bars[0][Y_UP] - shoulders[0][Y_UP] > .50
    assert -.09 < bars[hold][Y_UP] - shoulders[hold][Y_UP] < .10, "Finish toward the upper chest"
    assert shoulders[hold][Y_UP] - elbows[hold][Y_UP] > .19, "Both elbows need to come down beside the ribs"
    return {"barDescentMm": mm(descent), "stackRiseMm": mm(rise), "shoulderDepressionMm": mm(shoulder_drop),
            "startAndHoldElbowDegrees": [round(elbow_angles[index], 3) for index in (0, hold)]}


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=25, smooth_skin=True, frame_rate=FPS)
    asset, ids, rest = clip.asset, clip.indexes, clip.poses[0]
    wrists = [(ids[f"Palm.{side}"], ids[f"Grip carrier.{side}"], ids[f"Forearm.{side}"]) for side in SIDES]

    def wrist_expansion_limit(joints):
        # A compact wrist transition follows the hand around the bar. Keep
        # the ordinary deformation bound for every edge outside that seam.
        if any({palm, carrier} <= joints <= {palm, carrier, forearm} for palm, carrier, forearm in wrists):
            return 2.3
        return 2

    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None, edge_expansion_limit=wrist_expansion_limit)
    faces = mesh_faces(clip)
    metadata = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert metadata["form_reference"].endswith("/158/seated-lat-pulldown/")
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())

    equipment, machine_faces = equipment_geometry(clip)
    support_joints = ("Pelvis", "Thigh.R", "Thigh.L")
    seat_gap, seat_points = support_surface(clip, faces, rest, SEAT, Y_UP, 1, support_joints)
    assert -.004 < seat_gap < .005, ("seat", mm(seat_gap))
    assert len(seat_points) >= 5 and max(p[0] for p in seat_points) - min(p[0] for p in seat_points) > .070
    pad_gaps = {side: thigh_pad_contact(clip, faces, rest, side) for side in SIDES}
    for side, (gap, area) in pad_gaps.items():
        assert -.004 < gap < .007 and area > .00016, (side, mm(gap), area * 1e6)

    fixed_body = [ids[name] for name in ("Pelvis", "Spine", "Neck", "Head")]
    fixed_body.extend(ids[f"{name}.{side}"] for side in SIDES for name in ("Thigh", "Shin", "Shoe", "Toe contact"))
    floor = {side: sole_patch_areas(clip, rest, ids[f"Toe contact.{side}"]) for side in SIDES}
    torso = torso_triangles(clip, faces, rest)
    pelvis, neck, head = (world(rest, ids[name]) for name in ("Pelvis", "Neck", "Head"))
    lean = degrees(atan2(FORWARD * (pelvis[2] - neck[2]), neck[1] - pelvis[1]))
    assert 2 < lean < 19 and angle_between(pelvis, neck, head) > 167, "Sit tall with a modest, steady rearward torso tilt"

    cables = []
    for first, last in CABLES:
        pair = ids[first], ids[last]
        cables.append((*pair, cable_rings(equipment, machine_faces, *pair)))
    plate_gap = selected_plate_clearance(clip, equipment, rest)
    assert 0 < plate_gap < .013, "The selected plates must begin just above the stationary stack"
    cable_lengths = []
    hand_joints, hand_contacts = {}, {}
    for side in SIDES:
        upper, forearm, palm, carrier = (ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm", "Grip carrier"))
        hand_joints[side] = upper, forearm, palm, carrier
        shaft, axis = shaft_section(equipment, rest, ids[BAR], carrier)
        rigid, blended_hand = grip_surfaces(clip, faces, palm, carrier)
        fixed_grip = grip_contact(clip, rest, carrier, rigid, shaft, axis)
        hand_contacts[side] = fixed_grip, blended_hand, shaft, axis

    bars, stacks, shoulders, elbows, elbow_angles = [], [], [], [], []
    body_drift = mirror_error = max_cable_gap = max_wrist_bend = max_exit_drift = 0
    min_hand_clearance = min_body_clearance = float("inf")
    max_quadrant_gap = 0
    samples = round(DURATION * SAMPLES_PER_SECOND) + 1
    for frame in range(samples):
        pose = asset.sample(clip.tracks, frame / SAMPLES_PER_SECOND)
        for node in fixed_body:
            body_drift = max(body_drift, dist(world(pose, node), world(rest, node)))
            assert quat_align(rest[node][1], pose[node][1]) > .99999, "Keep the torso, thighs and feet steady"
        bar, stack = (world(pose, ids[name]) for name in (BAR, STACK))
        bars.append(bar)
        stacks.append(stack)
        assert abs(bar[0]) < .002 and FORWARD * (bar[2] - head[2]) > .14, "Pull the bar in front of the head"
        min_body_clearance = min(min_body_clearance, bar_clearance(torso, bar, .32, .016))

        spans = []
        for anchor, carrier, (mount, tie) in cables:
            fixed_exit, moving_exit = world(pose, anchor, mount), world(pose, carrier, tie)
            assert fixed_exit[Y_UP] > moving_exit[Y_UP], "Each cable must hang down from its pulley"
            max_exit_drift = max(max_exit_drift, dist(fixed_exit, world(rest, anchor, mount)))
            max_cable_gap = max(max_cable_gap, dist(fixed_exit, world(pose, anchor)),
                                dist(moving_exit, world(pose, carrier)))
            spans.append(dist(fixed_exit, moving_exit))
        cable_lengths.append(sum(spans))

        side_results = []
        for side, (upper, forearm, palm, carrier) in hand_joints.items():
            fixed_grip, hand, shaft, axis = hand_contacts[side]
            shoulder, elbow, wrist, grip = (world(pose, node) for node in (upper, forearm, palm, carrier))
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .270) < .001
            assert FORWARD * (elbow[2] - shoulder[2]) > -.055, "Avoid pulling the elbows far behind the shoulders"
            assert dist(local_point(pose, ids[BAR], grip), local_point(rest, ids[BAR], world(rest, carrier))) < .001
            max_wrist_bend = max(max_wrist_bend, 180 - angle_between(elbow, wrist, grip))
            quadrants, clearance = grip_contact(clip, pose, carrier, hand, shaft, axis)
            max_quadrant_gap = max(max_quadrant_gap, max(min(a, b) for a, b in zip(quadrants, fixed_grip[0], strict=True)))
            min_hand_clearance = min(min_hand_clearance, clearance, fixed_grip[1])
            side_results.append((shoulder, elbow, grip, angle_between(shoulder, elbow, wrist)))
        (sr, er, gr, ar), (sl, el, gl, al) = side_results
        assert abs(ar - al) < .6
        for right, left in ((sr, sl), (er, el), (gr, gl)):
            mirror_error = max(mirror_error, dist(right, (-left[0], left[1], left[2])))
        shoulders.append(average((sr, sl)))
        elbows.append(average((er, el)))
        elbow_angles.append((ar + al) / 2)

    assert body_drift < .001 and mirror_error < .002 and max_wrist_bend < 4
    assert .0 < min_hand_clearance < .003 and max_quadrant_gap < .004
    assert min_body_clearance > .012
    assert max_cable_gap < .002 and max_exit_drift < .0001 and max(cable_lengths) - min(cable_lengths) < .004
    stroke = verify_stroke(bars, stacks, shoulders, elbows, elbow_angles)
    front, side, extra = [rotate(rest[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert abs(front[0]) < .08 and front[2] > .94 and side[0] < -.95 and abs(side[2]) < .27
    assert extra[0] < -.35 and extra[2] > .45
    if bounds_output:
        fixed_props = [(index, point) for index, node in enumerate(asset.model["nodes"])
                       if "mesh" in node and "skin" not in node
                       for point in prop_positions(clip, node["name"])]
        bounds = camera_bounds(asset, clip.tracks, clip.vertices + equipment + fixed_props, ids, CAMERAS,
                               duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "sha256": asset.digest,
            "animationSamples": len(clip.poses), "contactSamples": samples,
            "solePatchAreasMm2": {side: [round(1e6 * area, 1) for area in areas] for side, areas in floor.items()},
            "seatAndThighPadGapsMm": {"seat": mm(seat_gap), **{side: mm(gap) for side, (gap, _) in pad_gaps.items()}},
            "thighPadNearContactAreasMm2": {side: round(1e6 * area, 1) for side, (_, area) in pad_gaps.items()},
            "maximumBodyDriftMm": mm(body_drift), "maximumMirroringErrorMm": mm(mirror_error),
            "minimumHandShaftClearanceMm": mm(min_hand_clearance), "minimumBarToTorsoClearanceMm": mm(min_body_clearance),
            "maximumWristBendDegrees": round(max_wrist_bend, 4),
            "maximumPulleyGapMm": mm(max_cable_gap), "cableLengthVariationMm": mm(max(cable_lengths) - min(cable_lengths)),
            "initialStackSeparationMm": mm(plate_gap),
            "stroke": stroke, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
