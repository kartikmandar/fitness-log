#!/usr/bin/env python3
"""Verify exported ab-wheel rolling contact, kneeling supports, and body motion."""

import argparse
from collections import defaultdict
import gzip
from itertools import pairwise
import json
from math import atan2, degrees, dist, hypot, pi
from pathlib import Path

from verify_cable_lat_pulldown import grip_surfaces
from verify_dumbbell_bench_press import world
from verify_dumbbell_goblet_squat import clip_polygon, support_area
from verify_hinge import verify_hinge_skin
from verify_machine_chest_press import grip_contact, local_point, oriented_angle
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, multiply, rotate, skin_point
from verify_quad_set import mesh_data


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/ab-wheel-rollout.glb"
MOTION_ID = "ab-wheel-rollout"
DURATION = 5.6
FPS = 20
SAMPLE_RATE = 120
PHASES = {"setup": 0, "brace": .40, "rollout": .80, "pause": 2.45, "return": 2.80, "reset": 5.15}
CAMERAS = {"front": "Front · centered", "side": "Side · right", "extra": "Three-quarter · right front"}
AXLE = "Roller axle"
TYRE = "Roller tyre"
MAT = "Exercise mat"
SIDES = ("R", "L")
FORWARD = -1  # Blender +Y becomes glTF -Z.
PALM_CENTER = (0, .066, 0)


def mm(value):
    return round(1000 * value, 4)


def signed_x_turn(first, last):
    """Shortest world rotation around the lateral axle."""
    x, y, z, w = first
    dx, dy, dz, dw = multiply(last, (-x, -y, -z, w))
    if dw < 0:
        dx, dy, dz, dw = -dx, -dy, -dz, -dw
    assert hypot(dy, dz) < .001, "Expected rotation around the lateral axle"
    return 2 * atan2(dx, dw)


def roller_geometry(clip):
    rest, ids = clip.poses[0], clip.indexes
    equipment = {ids[AXLE]: [], ids[TYRE]: []}
    for joint, point in clip.vertices:
        if joint in equipment:
            equipment[joint].append(point)
    axle, tyre = ids[AXLE], ids[TYRE]
    assert min(len(points) for points in equipment.values()) > 44
    center = world(rest, axle)
    outer = [world(rest, tyre, point) for point in equipment[tyre]]
    radius = max(hypot(y - center[1], z - center[2]) for _, y, z in outer)
    width = max(x for x, _, _ in outer) - min(x for x, _, _ in outer)
    assert .103 < radius < .107 and .023 < width < .12, "Recover the visible roller radius and tread"
    return equipment[axle], equipment[tyre], radius


def sleeve_section(points, span_axis, side):
    """Recover a handle cylinder from the two actual concentric sleeve rims."""
    radial_axes = tuple(axis for axis in range(3) if axis != span_axis)
    rims = defaultdict(set)
    for point in points:
        axial = point[span_axis]
        radial = tuple(round(point[axis], 6) for axis in radial_axes)
        radius = hypot(*radial)
        if .09 < axial * side < .255 and .008 < radius < .030:
            rims[round(radius, 4), round(axial, 5)].add(radial)
    candidates = defaultdict(list)
    for (radius, axial), rim in rims.items():
        if len(rim) < 10:
            continue
        center = tuple(sum(coordinates) / len(rim) for coordinates in zip(*rim, strict=True))
        if hypot(*center) < .0008:
            candidates[radius].append((axial, center))
    fitted = []
    for radius, group in candidates.items():
        first, last = min(group), max(group)
        if .065 < last[0] - first[0] < .16 and abs(side * (first[0] + last[0]) / 2 - .172) < .045:
            fitted.append((radius, first, last))
    assert fitted, "Find both outer circular ends of each rendered handle"
    radius, first, last = max(fitted)
    assert dist(first[1], last[1]) < .001
    center = list((a + b) / 2 for a, b in zip(first[1], last[1], strict=True))
    center.insert(span_axis, (first[0] + last[0]) / 2)
    return tuple(center), radius, (first[0], last[0]), radial_axes


def verify_grips(clip, faces, axle_vertices, poses):
    rest, ids = poses[0], clip.indexes
    axle = ids[AXLE]
    x, y, z = world(rest, axle)
    along = local_point(rest, axle, (x + 1, y, z))
    span_axis = max(range(3), key=lambda axis: abs(along[axis]))
    assert abs(along[span_axis]) > .997, "The handles run along world X"
    spans = {}
    for side, sign in (("R", 1), ("L", -1)):
        palm = ids[f"Palm.{side}"]
        wraps = grip_surfaces(clip, faces, palm, palm)
        sleeve = sleeve_section(axle_vertices, span_axis, sign if along[span_axis] > 0 else -sign)
        center = world(rest, axle, sleeve[0])
        assert abs(abs(center[0]) - .172) < .024
        local_origin = local_point(rest, axle, world(rest, palm, PALM_CENTER))
        drift = max(dist(local_origin, local_point(pose, axle, world(pose, palm, PALM_CENTER))) for pose in poses)
        assert drift < .0025, "Each hand should travel with its handle"
        for pose in poses:
            # The wrist naturally follows the arm angle. Its rotation remains
            # centered on the cylindrical handle while the grip stays closed.
            signed_x_turn(rest[palm][1], pose[palm][1])
        samples = (poses[index] for index in range(0, len(poses), 12))
        min_clearance, maximum_gap = float("inf"), 0.
        for pose in samples:
            digits, cuff = [grip_contact(clip, pose, axle, part, sleeve, span_axis) for part in wraps]
            min_clearance = min(min_clearance, digits[1], cuff[1])
            maximum_gap = max(maximum_gap, *(min(a, b) for a, b in zip(digits[0], cuff[0], strict=True)))
        assert 0 < min_clearance < .004 and maximum_gap < .005, (side, mm(min_clearance), mm(maximum_gap))
        spans[side] = {"shaftClearanceMm": mm(min_clearance), "maximumGripGapMm": mm(maximum_gap),
                       "maximumPalmDriftMm": mm(drift)}
    return spans


def tyre_on_floor(clip, poses, points, radius, mat_front, pad_height):
    ids, rest = clip.indexes, poses[0]
    axle, tyre = ids[AXLE], ids[TYRE]
    centers = [world(pose, axle) for pose in poses]
    path = [FORWARD * (point[2] - centers[0][2]) for point in centers]
    rotations = [pose[tyre][1] for pose in poses]
    rolls = [0.]
    for first, last in pairwise(rotations):
        increment = signed_x_turn(first, last)
        assert abs(increment) < .12, "Rotation must be resolved at each sample"
        rolls.append(rolls[-1] + increment)
    drift = max(hypot(x - centers[0][0], y - centers[0][1]) for x, y, _ in centers)
    errors = [travel - FORWARD * turn * radius for travel, turn in zip(path, rolls, strict=True)]
    slip = max(map(abs, errors))
    step_error = max(abs(last - first) for first, last in pairwise(errors))
    assert drift < .0015 and slip < .004 and step_error < .001, (
        "wheel lateral/vertical drift and slip in mm", mm(drift), mm(slip), mm(step_error)
    )
    gaps = []
    for pose in poses:
        assert dist(world(pose, axle), world(pose, tyre)) < .001, "The tyre must remain centered on its axle"
        assert oriented_angle(rest[axle][1], pose[axle][1]) < .5, "The moving axle cannot rotate or tip"
        tread = [world(pose, tyre, vertex) for vertex in points]
        gaps.append(min(point[1] for point in tread))
        assert all(point[1] > pad_height or point[2] < mat_front for point in tread), (
            "The tread crosses the front edge of the kneeling mat"
        )
    assert -.0008 < min(gaps) <= max(gaps) < .0015, [mm(min(gaps)), mm(max(gaps))]
    assert abs(rolls[-1]) < .002, "The wheel must return to its original orientation"
    return path, rolls, {"maximumWheelDriftMm": mm(drift), "maximumTravelRotationErrorMm": mm(slip),
                         "maximumStepRotationErrorMm": mm(step_error),
                         "tyreFloorGapRangeMm": [mm(min(gaps)), mm(max(gaps))], "tyreRadiusMm": mm(radius)}


def verify_travel(path, rolls):
    start, peak, release, reset = (round(PHASES[name] * SAMPLE_RATE)
                                   for name in ("rollout", "pause", "return", "reset"))
    assert .86 < path[peak] < 1.02 and abs(rolls[peak]) > 2 * pi, "Show a complete rolling excursion"
    assert max(abs(value) for value in (*path[:start + 1], *path[reset:])) < .002
    assert max(abs(value - path[peak]) for value in path[peak:release + 1]) < .002
    outward = [b - a for a, b in pairwise(path[start:peak + 1])]
    inward = [a - b for a, b in pairwise(path[release:reset + 1])]
    assert min(outward) > -.0003 and min(inward) > -.0003
    assert max(outward) < .02 and max(inward) < .91 * max(outward), "Return more slowly without jerking the wheel"
    return peak


def kneeling_support(clip, faces, poses, pad, pad_points, height):
    rest, ids = poses[0], clip.indexes
    supports = {side: ids[f"Shin.{side}"] for side in SIDES}
    fixed = {ids[f"{joint}.{side}"] for side in SIDES for joint in ("Shin", "Shoe", "Toe contact")}
    joints = fixed | {ids[f"Thigh.{side}"] for side in SIDES}
    knee_mesh = {index: bind for index, bind in enumerate(clip.skin)
                 if all(joint in joints for joint, _, _ in bind)}
    xmin, xmax = min(point[0] for point in pad_points), max(point[0] for point in pad_points)
    zmin, zmax = min(point[2] for point in pad_points), max(point[2] for point in pad_points)
    region = (((0, 1, 0), height + .003), ((1, 0, 0), xmax), ((-1, 0, 0), -xmin),
              ((0, 0, 1), zmax), ((0, 0, -1), -zmin))
    for joint in supports.values():
        knee_x, _, knee_z = world(rest, joint)
        assert xmin < knee_x < xmax and zmin < knee_z < zmax
    assert max(dist(world(rest, joint), world(pose, joint)) for joint in fixed for pose in poses) < .002
    assert max(oriented_angle(rest[joint][1], pose[joint][1]) for joint in fixed for pose in poses) < .5
    regions, minimum_areas = {}, {side: float("inf") for side in SIDES}
    for side, knee in supports.items():
        bones = {ids[f"{joint}.{side}"] for joint in ("Thigh", "Shin", "Shoe", "Toe contact")}
        vertices = {index for index, bind in knee_mesh.items() if all(joint in bones for joint, _, _ in bind)}
        near_knee = [face for face in faces if vertices.issuperset(face)]
        center = world(rest, knee)[2]
        regions[side] = near_knee, (*region, ((0, 0, 1), center + .11), ((0, 0, -1), -center + .11))
    min_clearance = float("inf")
    for pose in poses[::18]:
        assert pose[pad] == rest[pad]
        points = {index: skin_point(bind, pose) for index, bind in knee_mesh.items()}
        near_pad = [y - height for x, y, z in points.values() if xmin <= x <= xmax and zmin <= z <= zmax]
        assert near_pad
        min_clearance = min(min_clearance, *near_pad)
        for side, (triangles, footprint) in regions.items():
            area = sum(support_area(clip_polygon([points[index] for index in face], footprint))
                       for face in triangles)
            minimum_areas[side] = min(minimum_areas[side], area)
    assert min(minimum_areas.values()) > .00045, minimum_areas
    assert min_clearance > -.002, f"Knees enter the mat by {-mm(min_clearance)} mm"
    return {"minimumKneePadAreaMm2": {side: round(1e6 * area, 1) for side, area in minimum_areas.items()},
            "minimumKneePadClearanceMm": mm(min_clearance)}


def spine_pitch(axis):
    return degrees(atan2(-axis[2], axis[1]))


def body_motion(clip, poses, top):
    ids, rest = clip.indexes, poses[0]
    pelvis, spine = (ids[name] for name in ("Pelvis", "Spine"))
    legs = {side: [ids[f"{name}.{side}"] for name in ("Thigh", "Shin", "Shoe")] for side in SIDES}
    arms = {side: [ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm")] for side in SIDES}
    bends = {side: [] for side in SIDES}
    spine_angles, spine_elevations, hip_pitch, hip_angles = [], [], [], []
    mirror_error = 0.
    for pose in poses:
        pelvis_axis = rotate(pose[pelvis][1], (0, 1, 0))
        spine_axis = rotate(pose[spine][1], (0, 1, 0))
        spine_angles.append(spine_pitch(spine_axis) - spine_pitch(pelvis_axis))
        spine_elevations.append(90 - spine_pitch(spine_axis))
        midpoint = [sum(world(pose, joints[0])[axis] for joints in arms.values()) / 2 for axis in range(3)]
        side_positions = {}
        hip_start, knee_start, _ = [world(pose, joint) for joint in legs["R"]]
        hip_pitch.append(spine_pitch(tuple(a - b for a, b in zip(hip_start, knee_start, strict=True))))
        for side in SIDES:
            hip, knee, ankle, shoulder, elbow, palm = side_positions[side] = [
                world(pose, joint) for joint in (*legs[side], *arms[side])
            ]
            assert abs(dist(hip, knee) - .395) < .003 and abs(dist(knee, ankle) - .365) < .003
            assert abs(dist(shoulder, elbow) - .309) < .003 and abs(dist(elbow, palm) - .270) < .003
            bends[side].append(angle_between(shoulder, elbow, palm))
        hip_angles.append(angle_between(midpoint, world(pose, pelvis), knee_start))
        for right, left in zip(side_positions["R"], side_positions["L"], strict=True):
            mirror_error = max(mirror_error, dist(right, (-left[0], left[1], left[2])))
    assert mirror_error < .004, "Both sides should move together without bending laterally"
    for angles in bends.values():
        assert 165 < min(angles) <= max(angles) < 179.5 and max(angles) - min(angles) < 4
    assert 20 < spine_elevations[0] < 42 and 1 < spine_elevations[top] < 16
    assert 0 < hip_pitch[0] < 15 and 52 < hip_pitch[top] < 76
    assert hip_angles[top] - hip_angles[0] > 28, "Reach by extending the hips"
    assert 1 < spine_angles[0] < 4.5, spine_angles[0]
    rollout = round(PHASES["rollout"] * SAMPLE_RATE)
    reset = round(PHASES["reset"] * SAMPLE_RATE)
    brace_angles = spine_angles[rollout:reset + 1]
    assert 4 < min(brace_angles) <= max(brace_angles) < 9, (
        "Keep nearly the same lumbar brace during the rollout and return",
        [round(min(brace_angles), 3), round(max(brace_angles), 3)],
    )
    start_shoulder = world(rest, ids["Upper arm.R"])
    axle = world(rest, ids[AXLE])
    assert abs(start_shoulder[2] - axle[2]) < .10, "The roller begins near the shoulders"
    return {"maximumBilateralErrorMm": mm(mirror_error),
            "elbowAngleRangeDegrees": {side: [round(min(series), 3), round(max(series), 3)]
                                       for side, series in bends.items()},
            "setupAndPeakHipAnglesDegrees": [round(hip_angles[index], 3) for index in (0, top)],
            "setupAndPeakThighPitchDegrees": [round(hip_pitch[index], 3) for index in (0, top)],
            "setupAndPeakTorsoElevationDegrees": [round(spine_elevations[index], 3) for index in (0, top)],
            "lumbarBraceAngleRangeDegrees": [round(min(brace_angles), 3), round(max(brace_angles), 3)]}


def verify_cameras(clip, poses):
    model, ids = clip.asset.model, clip.indexes
    cameras = {node["name"] for node in model["nodes"] if "camera" in node}
    assert cameras == set(CAMERAS.values())
    rays = {}
    focal = (AXLE, "Head", "Pelvis", "Shin.R", "Shin.L", "Palm.R", "Palm.L")
    for key, name in CAMERAS.items():
        index = ids[name]
        center, rotation = poses[0][index]
        line = rays[key] = rotate(rotation, (0, 0, -1))
        projection = model["cameras"][model["nodes"][index]["camera"]]["orthographic"]
        assert projection["xmag"] > 0 and projection["ymag"] > 0
        for pose in poses[::6]:
            assert pose[index] == poses[0][index], "The camera must stay fixed"
            for joint in focal:
                depth = sum(value * (point - origin)
                            for value, point, origin in zip(line, world(pose, ids[joint]), center, strict=True))
                assert projection["znear"] < depth < projection["zfar"]
    front, side, extra = [rays[key] for key in ("front", "side", "extra")]
    assert abs(front[0]) < .10 and front[2] > .75
    assert side[0] < -.93 and abs(side[2]) < .22
    assert extra[0] < -.25 and extra[2] > .32


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=20, smooth_skin=True, frame_rate=FPS)
    asset = clip.asset
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    mat = mesh_data(clip, MAT)
    rest = clip.poses[0]
    mat_points = [world(rest, mat.index, point) for point in mat.positions]
    mat_front = min(point[2] for point in mat_points)
    mat_height = max(point[1] for point in mat_points)
    assert .019 < mat_height < .026 and min(abs(point[1]) for point in mat_points) < .002
    axle_points, tyre_points, radius = roller_geometry(clip)
    poses = [asset.sample(clip.tracks, sample / SAMPLE_RATE)
             for sample in range(round(SAMPLE_RATE * DURATION) + 1)]
    path_values, turns, rolling = tyre_on_floor(clip, poses, tyre_points, radius, mat_front, mat_height)
    top = verify_travel(path_values, turns)
    faces = mesh_faces(clip)
    knees = kneeling_support(clip, faces, poses, mat.index, mat_points, mat_height)
    body = body_motion(clip, poses, top)
    hand = verify_grips(clip, faces, axle_points, poses)
    verify_cameras(clip, poses)
    if bounds_output:
        framed = clip.vertices + [(mat.index, point) for point in mat.positions]
        bounds = camera_bounds(asset, clip.tracks, framed, clip.indexes, CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    compressed_size = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed_size < 150 * 1024, "The clip must fit the serving budget"
    return {"bytes": asset.bytes, "gzipBytes": compressed_size, "sha256": asset.digest,
            "animationSamples": len(clip.poses), "contactSamples": len(poses),
            "wheelTravelMm": mm(path_values[top]), "wheelTurns": round(abs(turns[top]) / (2 * pi), 4),
            "grips": hand, **rolling, **knees, **body, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
