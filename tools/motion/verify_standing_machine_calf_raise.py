#!/usr/bin/env python3
"""Verify the exported standing machine calf raise and its hooked load."""

import argparse
import json
from itertools import pairwise
from math import dist, hypot
from pathlib import Path

from verify_cable_lat_pulldown import average, cable_rings, equipment_geometry, grip_surfaces, mm
from verify_dumbbell_bench_press import world
from verify_dumbbell_goblet_squat import clip_polygon, support_area
from verify_hinge import verify_hinge_skin
from verify_machine_chest_press import grip_contact, local_point, oriented_angle, prop_positions, quat_align
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, inverse_bind_point, load_repetition, rotate, skin_point


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/standing-machine-calf-raise.glb"
MOTION_ID = "oedb-622"
DURATION, FPS = 4.8, 60
SAMPLE_RATE = FPS * 2
PHASES = {"setup": 0, "rise": .45, "hold": 1.80, "lower": 2.45, "reset": 4.35}
CAMERAS = {"front": "Front · centered", "side": "Side · right", "extra": "Three-quarter · right front"}
SIDES = ("R", "L")
PLATFORM = "Calf platform"
CARRIAGE = "Shoulder cradle"
STACK = "Calf moving stack"
RESTING = "Calf stationary plates"
CABLES = (("Carriage lower pulley", "Carriage eye"), ("Calf stack upper pulley", STACK))


def mesh_region(clip, faces, joints):
    """Keep skin triangles whose entire support lies on the selected body links."""
    supported = {clip.indexes[name] for name in joints}
    bindings = {index: bind for index, bind in enumerate(clip.skin)
                if all(joint in supported for joint, _, _ in bind)}
    triangles = [face for face in faces if bindings.keys() >= set(face)]
    assert len(triangles) > 40, "Contact analysis needs the exported skin surface"
    return bindings, triangles


def footprint(points):
    lateral, _, depth = zip(*points, strict=True)
    return (((-1, 0, 0), -min(lateral)), ((1, 0, 0), max(lateral)),
            ((0, 0, -1), -min(depth)), ((0, 0, 1), max(depth)))


def sole_platform(clip, pose):
    """Measure the rendered top face and its footprint from the static tread geometry."""
    node = clip.indexes[PLATFORM]
    points = [world(pose, node, point) for point in prop_positions(clip, PLATFORM)]
    top = max(point[1] for point in points)
    support = [point for point in points if abs(point[1] - top) < .00003]
    x, _, z = zip(*support, strict=True)
    assert len(set(support)) >= 4 and max(x) - min(x) > .27 and max(z) - min(z) > .063, (
        "The machine must have a real footplate, wide enough for both feet"
    )
    assert .05 < top < .30, "The exercise stands on a modest raised edge"
    return top, footprint(support), max(z)


def projected_triangles(faces, points, outline):
    """Clip skin triangles that overlap the horizontal support rectangle."""
    left, right, back, front = -outline[0][1], outline[1][1], -outline[2][1], outline[3][1]
    for first, second, third in faces:
        a, b, c = points[first], points[second], points[third]
        if (min(a[0], b[0], c[0]) > right or max(a[0], b[0], c[0]) < left
                or min(a[2], b[2], c[2]) > front or max(a[2], b[2], c[2]) < back):
            continue
        polygon = clip_polygon((a, b, c), outline)
        if polygon:
            yield polygon


def foot_contact(mesh, pose, tread):
    top, border, rear_edge = tread
    bindings, faces = mesh
    points = {index: skin_point(bind, pose) for index, bind in bindings.items()}
    projections = list(projected_triangles(faces, points, border))
    gap = min(point[1] for polygon in projections for point in polygon) - top
    support = sum(support_area(clip_polygon(polygon, (((0, 1, 0), top + .0016),)))
                  for polygon in projections)
    # The rear part of the actual sole must be unsupported beside the tread.
    # A bad asset can float its toes while placing the rear sole over the platform.
    heel = min(point[1] for point in points.values() if point[2] > rear_edge + .045)
    lowest = min(point[1] for point in points.values())
    return gap, support, heel, lowest


def shoulder_pad(clip, rest, side):
    """Measure the flat area on the underside of each independently rendered pad."""
    pose_origin = world(rest, clip.indexes[CARRIAGE])
    model = clip.asset.model
    node = model["nodes"][clip.indexes[f"Shoulder pad.{side}"]]
    skin = model["skins"][node["skin"]]
    inverse_binds = clip.asset.accessor(skin["inverseBindMatrices"])
    points = []
    for primitive in model["meshes"][node["mesh"]]["primitives"]:
        positions, joints, weights = [clip.asset.accessor(primitive["attributes"][name])
                                      for name in ("POSITION", "JOINTS_0", "WEIGHTS_0")]
        for point, joint, weight in zip(positions, joints, weights, strict=True):
            assert weight == (1, 0, 0, 0) and skin["joints"][joint[0]] == clip.indexes[CARRIAGE]
            local = inverse_bind_point(inverse_binds[joint[0]], point)
            x, y, z = world(rest, skin["joints"][joint[0]], local)
            points.append((x - pose_origin[0], pose_origin[1] - y, z - pose_origin[2]))
    level = max(point[1] for point in points)
    underside = [point for point in points if abs(point[1] - level) < .00007]
    assert len(set(underside)) >= 4, "Each shoulder needs an actual support pad"
    outline = footprint(underside)
    width = outline[0][1] + outline[1][1]
    center_inset = .15 * width
    middle = tuple((axis, offset - center_inset) for axis, offset in outline[:2]) + outline[2:]
    return level, outline, middle


def shoulder_clearance(clip, pose, mesh, pad):
    pad_x, pad_y, pad_z = world(pose, clip.indexes[CARRIAGE])
    level, outline, middle = pad
    bindings, faces = mesh
    points = {}
    for index, bind in bindings.items():
        x, y, z = skin_point(bind, pose)
        points[index] = (x - pad_x, pad_y - y, z - pad_z)
    gap = min(point[1] for polygon in projected_triangles(faces, points, outline) for point in polygon) - level
    contact = (((0, 1, 0), level + .004),)
    central = list(projected_triangles(faces, points, middle))
    central_gap = min(point[1] for polygon in central for point in polygon) - level
    area = sum(support_area(clip_polygon(polygon, contact)) for polygon in central)
    return gap, central_gap, area


def selected_clearance(clip, equipment, rest):
    stack = clip.indexes[STACK]
    fixed = clip.indexes[RESTING]
    stationary = [world(rest, fixed, point) for point in prop_positions(clip, RESTING)]
    selected = [world(rest, stack, point) for joint, point in equipment if joint == stack and abs(point[0]) > .085]
    return min(point[1] for point in selected) - max(point[1] for point in stationary)


def handle_contact(clip, equipment, rest, faces, side):
    """Recover the two handle rings and verify the actual hand wraps them."""
    carrier, palm, cradle = (clip.indexes[name] for name in (f"Grip carrier.{side}", f"Palm.{side}", CARRIAGE))
    origin = world(rest, carrier)
    lateral = local_point(rest, carrier, (origin[0] + 1, origin[1], origin[2]))
    lane = max(range(3), key=lambda index: abs(lateral[index]))
    assert abs(lateral[lane]) > .999, "The support handles have a horizontal axis"
    radial = tuple(index for index in range(3) if index != lane)
    rims = {}
    for joint, point in equipment:
        if joint != cradle:
            continue
        coordinate = local_point(rest, carrier, world(rest, joint, point))
        section = tuple(round(coordinate[index], 6) for index in radial)
        if abs(coordinate[lane]) < .050 and .011 < hypot(*section) < .014:
            rims.setdefault(round(coordinate[lane], 4), set()).add(section)
    extent = sorted((position, average(ring)) for position, ring in rims.items()
                    if len(ring) >= 12 and hypot(*average(ring)) < .0002)
    (low, near), (high, far) = extent
    assert .07 < high - low < .09 and dist(near, far) < .0001
    center = list(average((near, far)))
    center.insert(lane, (low + high) / 2)
    radii = [dist(point, mean) for end, mean in extent for point in rims[end]]
    radius = sum(radii) / len(radii)
    assert max(radii) - min(radii) < .00015, "The support shaft has two circular rims"
    shaft = tuple(center), radius, (low, high), radial
    rigid, blended = grip_surfaces(clip, faces, palm, carrier)
    distances, overlap = grip_contact(clip, rest, carrier, rigid, shaft, lane)
    _, blended_clearance = grip_contact(clip, rest, carrier, blended, shaft, lane)
    assert max(distances) < .003 and -.003 < overlap < .0014, (side, distances, overlap)
    assert blended_clearance > -.003, (side, blended_clearance)
    return max(distances)


def visible_cable_motion(clip, poses, equipment, machine_faces):
    """Measure the moving pulley path from both rigid endpoint meshes."""
    cable_lengths, gap_errors = [], []
    spans = []
    for first, last in CABLES:
        start, end = clip.indexes[first], clip.indexes[last]
        spans.append((start, end, *cable_rings(equipment, machine_faces, start, end)))
    for pose in poses:
        length = 0
        for start, end, rim_a, rim_b in spans:
            first, last = world(pose, start, rim_a), world(pose, end, rim_b)
            gap_errors.append(max(dist(first, world(pose, start)), dist(last, world(pose, end))))
            length += dist(first, last)
        cable_lengths.append(length)
    variation = max(cable_lengths) - min(cable_lengths)
    assert variation < .003 and max(gap_errors) < .001, "Visible cable endpoints must stay coupled"
    return {"cableLengthVariationMm": mm(variation), "maximumCableEndGapMm": mm(max(gap_errors))}


def verify_travel(series, low, high, *, tolerance=.00005):
    rise, hold, lower, reset = (round(PHASES[name] * SAMPLE_RATE) for name in ("rise", "hold", "lower", "reset"))
    travel = series[hold] - series[0]
    assert low < travel < high, mm(travel)
    assert all(last - first >= -tolerance for first, last in pairwise(series[rise:hold + 1]))
    assert all(last - first <= tolerance for first, last in pairwise(series[lower:reset + 1]))
    assert max(abs(series[hold] - number) for number in series[hold:lower + 1]) < .00035
    assert max(abs(series[0] - number) for number in (*series[:rise + 1], *series[reset:])) < .00035
    return travel


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=25, smooth_skin=True, frame_rate=FPS)
    asset, ids, rest = clip.asset, clip.indexes, clip.poses[0]
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    faces = mesh_faces(clip)
    metadata = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())

    equipment, machine_faces = equipment_geometry(clip)
    tread = sole_platform(clip, rest)
    feet = {side: mesh_region(clip, faces, (f"Shoe.{side}", f"Toe contact.{side}")) for side in SIDES}
    shoulders = {side: mesh_region(clip, faces, ("Spine", f"Upper arm.{side}")) for side in SIDES}
    pads = {side: shoulder_pad(clip, rest, side) for side in SIDES}
    selected_gap = selected_clearance(clip, equipment, rest)
    assert 0 < selected_gap < .028, "The moving plates should begin just above the fixed stack"
    grip_gap = max(handle_contact(clip, equipment, rest, faces, side) for side in SIDES)
    initial_forefeet = {side: ids[f"Toe contact.{side}"] for side in SIDES}
    torso_joints = tuple(ids[name] for name in ("Pelvis", "Spine", "Neck", "Head"))
    center = world(rest, ids["Pelvis"])
    carriage = ids[CARRIAGE]
    stack = ids[STACK]
    shoulder_joints = {side: ids[f"Upper arm.{side}"] for side in SIDES}
    leg_joints = {side: tuple(ids[f"{part}.{side}"] for part in ("Thigh", "Shin", "Shoe")) for side in SIDES}
    samples = round(DURATION * SAMPLE_RATE) + 1
    poses = [asset.sample(clip.tracks, index / SAMPLE_RATE) for index in range(samples)]
    heels = {side: [] for side in SIDES}
    knee_angles = {side: [] for side in SIDES}
    shoe_turns = {side: [] for side in SIDES}
    support_joints = tuple(ids[f"{link}.{side}"] for link in ("Palm", "Grip carrier") for side in SIDES)
    start_hand_offsets = {joint: local_point(rest, carriage, world(rest, joint)) for joint in support_joints}
    leg_lengths = {side: tuple(dist(world(rest, first), world(rest, second)) for first, second in pairwise(joints))
                   for side, joints in leg_joints.items()}
    carriage_heights, stack_heights, pelvis_heights = [], [], []
    max_forefoot_motion = max_body_turn = max_pelvis_sway = max_pad_tracking_error = max_mirror_error = 0
    min_foot_area = min_foot_gap = min_shoe_height = min_shoulder_area = min_pad_gap = float("inf")
    max_foot_gap = max_pad_gap = float("-inf")
    max_grip_drift = 0
    for pose in poses:
        assert quat_align(rest[carriage][1], pose[carriage][1]) > .99999, "Pads travel vertically without tipping"
        assert dist(local_point(rest, carriage, world(rest, stack)), local_point(pose, carriage, world(pose, stack))) < .004
        for joint in support_joints:
            assert quat_align(rest[joint][1], pose[joint][1]) > .99999
            grip = local_point(pose, carriage, world(pose, joint))
            max_grip_drift = max(max_grip_drift, dist(grip, start_hand_offsets[joint]))
        body = world(pose, ids["Pelvis"])
        pelvis_heights.append(body[1])
        max_pelvis_sway = max(max_pelvis_sway, dist((body[0], body[2]), (center[0], center[2])))
        assert abs(body[0] - center[0]) < .002
        for joint in torso_joints:
            max_body_turn = max(max_body_turn, oriented_angle(rest[joint][1], pose[joint][1]))
        carried = world(pose, carriage)
        carriage_heights.append(carried[1])
        stack_heights.append(world(pose, stack)[1])
        for side in SIDES:
            toe = initial_forefeet[side]
            max_forefoot_motion = max(max_forefoot_motion, dist(world(pose, toe), world(rest, toe)))
            assert quat_align(rest[toe][1], pose[toe][1]) > .99999, "The forefoot stays pinned as the rear sole bends"
            gap, area, heel, lowest = foot_contact(feet[side], pose, tread)
            min_foot_gap, max_foot_gap = min(min_foot_gap, gap), max(max_foot_gap, gap)
            min_foot_area, min_shoe_height = min(min_foot_area, area), min(min_shoe_height, lowest)
            heels[side].append(heel)
            hip, knee, ankle = [world(pose, joint) for joint in leg_joints[side]]
            assert all(abs(length - first) < .0015
                       for length, first in zip((dist(hip, knee), dist(knee, ankle)), leg_lengths[side], strict=True))
            assert abs(ankle[0] - knee[0]) < .006
            knee_angles[side].append(angle_between(hip, knee, ankle))
            shoe = leg_joints[side][-1]
            shoe_turns[side].append(oriented_angle(rest[shoe][1], pose[shoe][1]))
            shoulder = shoulder_joints[side]
            travel = world(pose, shoulder)[1] - world(rest, shoulder)[1]
            max_pad_tracking_error = max(max_pad_tracking_error, abs(carried[1] - carriage_heights[0] - travel))
            gap, central_gap, area = shoulder_clearance(clip, pose, shoulders[side], pads[side])
            min_pad_gap, max_pad_gap = min(min_pad_gap, gap), max(max_pad_gap, central_gap)
            min_shoulder_area = min(min_shoulder_area, area)
        for name in ("Thigh", "Shin", "Shoe", "Upper arm"):
            right, left = (world(pose, ids[f"{name}.{side}"]) for side in SIDES)
            max_mirror_error = max(max_mirror_error, dist(right, (-left[0], left[1], left[2])))

    assert max_forefoot_motion < .0004 and max_body_turn < 2 and max_pelvis_sway < .006
    assert max_grip_drift < .0005, "Both hands stay on the support grips as the carriage rises"
    assert max_mirror_error < .002
    assert -.0008 < min_foot_gap <= max_foot_gap < .0016 and min_foot_area > .00045 and min_shoe_height > -.0001, (
        min_foot_gap, max_foot_gap, min_foot_area, min_shoe_height
    )
    assert -.003 < min_pad_gap <= max_pad_gap < .004 and min_shoulder_area > .00010, (
        min_pad_gap, max_pad_gap, min_shoulder_area
    )
    assert max_pad_tracking_error < .003
    for angles in knee_angles.values():
        assert min(angles) > 163 and max(angles) - min(angles) < 3.5, "Keep the knee angle nearly unchanged"
    for turns in shoe_turns.values():
        assert 18 < max(turns) < 55, "Rotate the back of the shoe around the planted forefoot"
    heel_rise = {side: verify_travel(values, .055, .185) for side, values in heels.items()}
    carriage_rise = verify_travel(carriage_heights, .045, .18)
    pelvis_rise = verify_travel(pelvis_heights, .045, .18)
    stack_rise = verify_travel(stack_heights, .04, .20)
    assert abs(pelvis_rise - carriage_rise) < .004
    assert abs(stack_rise - carriage_rise) < .005, "The moving shoulder support must drive the selected plates"
    mechanics = visible_cable_motion(clip, poses, equipment, machine_faces)
    front, side, diagonal = [rotate(rest[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert abs(front[0]) < .15 and front[2] > .91 and side[0] < -.90
    assert abs(diagonal[0]) > .30 and diagonal[2] > .36
    if bounds_output:
        fixed_props = [(index, point) for index, node in enumerate(asset.model["nodes"]) if "mesh" in node and "skin" not in node
                       for point in prop_positions(clip, node["name"])]
        bounds = camera_bounds(asset, clip.tracks, clip.vertices + equipment + fixed_props, ids, CAMERAS,
                               duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "sha256": asset.digest,
            "animationSamples": len(clip.poses), "contactSamples": samples,
            "heelRiseMm": {side: mm(value) for side, value in heel_rise.items()},
            "carriageRiseMm": mm(carriage_rise), "stackRiseMm": mm(stack_rise),
            "platformHeightMm": mm(tread[0]), "minimumForefootContactAreaMm2": round(1e6 * min_foot_area, 1),
            "platformClearanceRangeMm": [mm(min_foot_gap), mm(max_foot_gap)],
            "maximumForefootDriftMm": mm(max_forefoot_motion), "maximumBodyTurnDegrees": round(max_body_turn, 4),
            "maximumPelvisSwayMm": mm(max_pelvis_sway), "maximumMirrorErrorMm": mm(max_mirror_error),
            "shoulderPadClearanceRangeMm": [mm(min_pad_gap), mm(max_pad_gap)],
            "minimumShoulderContactAreaMm2": round(1e6 * min_shoulder_area, 1),
            "maximumPadToShoulderTravelErrorMm": mm(max_pad_tracking_error),
            "maximumGripToHandleGapMm": mm(grip_gap), "maximumGripDriftMm": mm(max_grip_drift),
            "kneeAnglesDegrees": {side: [round(min(values), 3), round(max(values), 3)] for side, values in knee_angles.items()},
            "initialPlateSeparationMm": mm(selected_gap), **mechanics, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
