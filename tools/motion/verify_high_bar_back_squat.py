#!/usr/bin/env python3
"""Verify the exported high-bar back squat, contacts, and authored views.

Technique reference: NSCA Basics of Strength and Conditioning, printed pp. 48–50.
https://www.nsca.com/contentassets/116c55d64e1343d2b264e05aaf158a91/basics_of_strength_and_conditioning_manual.pdf#page=49
"""

import argparse
from dataclasses import dataclass
import gzip
from itertools import pairwise
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_barbell_hip_thrust import actual_foot_contact, cylinder_gap, skin_faces
from verify_barbell_rdl import bar_surfaces
from verify_dumbbell_bench_press import world
from verify_hinge import verify_hinge_skin
from verify_machine_chest_press import local_point
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point, vertices_by_joint
from verify_reverse_crunch import lowest_point, mm
from verify_side_lunge import average, difference, dot, scaled_range, verify_surface_clearance


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/high-bar-back-squat.glb"
MOTION_ID = "openbody-squat-barbell-high-bar-45849dfcd0"
FPS, DURATION = 60, 5.2
PHASES = {"setup": 0, "lower": .58, "hold": 2.15, "stand": 2.55, "reset": 4.65}
CAMERAS = {"front": "Front · centered", "side": "Side · slightly forward", "extra": "Three-quarter · right"}
BAR = "Barbell"
GRIP_REACH = .056
SIDES = ("R", "L")
ARM = ("Upper arm", "Forearm", "Palm")
LEG = ("Thigh", "Shin", "Shoe", "Toe contact")


@dataclass(frozen=True)
class Plate:
    points: tuple
    bounds: tuple
    radius: float


@dataclass(frozen=True)
class Bar:
    joint: int
    radius: float
    length: float
    plates: dict


def load_bar(clip, rigid):
    joint = clip.indexes[BAR]
    points = rigid[joint]
    end_radii, ends, plates = [], [], {}
    for side, sign in zip(SIDES, (1, -1), strict=True):
        end = max(sign * x for x, _, _ in points)
        edge = [hypot(y, z) for x, y, z in points if abs(sign * x - end) < .00004]
        assert .85 < end < 1.12 and len(edge) >= 20 and max(edge) - min(edge) < .00006, (
            side, "Require a modeled circular shaft end")
        ends.append(end)
        end_radii.append(sum(edge) / len(edge))
        plate = tuple(point for point in points if sign * point[0] > .54 and hypot(*point[1:]) > .085)
        radius = max(hypot(y, z) for _, y, z in plate)
        rim = [point for point in plate if abs(hypot(*point[1:]) - radius) < .001]
        assert .112 < radius < .235 and len(rim) >= 24 and max(point[0] for point in rim) - min(point[0] for point in rim) > .010, (
            side, "Require a modeled solid plate with two rim rings")
        xs = [point[0] for point in plate]
        plates[side] = Plate(plate, (min(xs), max(xs)), radius)
    radius = sum(end_radii) / 2
    assert .0138 < radius < .0142 and abs(end_radii[0] - end_radii[1]) < .00006, "Measure the physical shaft diameter"
    assert abs(plates["R"].radius - plates["L"].radius) < .00007, "The same plate radius is used on both sides"
    return Bar(joint, radius, sum(ends), plates)


def projected_midfoot(clip, pose, rigid, legs):
    """Derive a midfoot target from the actual floor contact polygons."""
    centers = []
    for side in SIDES:
        joint = legs[side][-1]
        vertices = [world(pose, joint, point) for point in rigid[joint]]
        depths = [point[2] for point in vertices if abs(point[1]) < .00004]
        assert len(depths) >= 16 and max(depths) - min(depths) > .155
        centers.append((max(depths) + min(depths)) / 2)
    assert abs(centers[0] - centers[1]) < .006, "The heels and forefeet are staged symmetrically"
    return sum(centers) / 2


def grip_surfaces(clip, poses, faces, arms, bar, reach):
    start = poses[0]
    grips = {}
    for side, sign in zip(SIDES, (1, -1), strict=True):
        shoulder, forearm, palm = arms[side]
        origin = local_point(start, bar.joint, world(start, palm, (0, reach, 0)))
        upper = world(start, shoulder)
        overhang = sign * (origin[0] - upper[0])
        assert .013 < overhang < .225 and hypot(*origin[1:]) < .0022, (
            side, "Both hands grip just outside the shoulders on the shaft", origin, mm(overhang))
        grip_faces, grip_indices, fingers = bar_surfaces(clip, faces, bar.joint, palm, origin[0], bar.radius)
        rigid = {index: clip.skin[index][0][1] for index in grip_indices
                 if len(clip.skin[index]) == 1 and clip.skin[index][0][0] == bar.joint}
        fixed_faces = [face for face in grip_faces if all(index in rigid for index in face)]
        moving_faces = [face for face in grip_faces if not all(index in rigid for index in face)]
        assert len(fixed_faces) > 65 and len(moving_faces) > 14
        indices = {index for face in moving_faces for index in face}
        axial = (origin[0] - .12, origin[0] + .12)
        static_gap = cylinder_gap(rigid, fixed_faces, axial, bar.radius)
        assert .00015 < static_gap < .004, (side, "Actual fingers wrap around and clear the shaft", mm(static_gap))

        marker_drift, wrist_gap, elbow_angles = [], [], []
        for sample, pose in enumerate(poses):
            anchor = local_point(pose, bar.joint, world(pose, palm, (0, reach, 0)))
            marker_drift.append(dist(anchor, origin))
            moving = {index: rigid[index] if index in rigid else local_point(pose, bar.joint, skin_point(clip.skin[index], pose))
                      for index in indices}
            actual_gap = min(static_gap, cylinder_gap(moving, moving_faces, axial, bar.radius))
            assert actual_gap > -.00035, (side, "The dynamic wrist cannot enter the bar shaft", sample, mm(actual_gap))
            wrist_gap.append(actual_gap)
            a, b, c = (world(pose, index) for index in (shoulder, forearm, palm))
            assert abs(dist(a, b) - .309) < .004 and abs(dist(b, c) - .270) < .004
            elbow_angles.append(angle_between(a, b, c))
            assert b[1] < world(pose, bar.joint)[1] - .075, "Each elbow stays below the shaft as the grip retains the bar"
        assert max(marker_drift) < .0025, (side, "The grip remains fixed before, during and after the squat", mm(max(marker_drift)))
        grips[side] = (origin[0], fingers, {"gripFromCenterMm": mm(origin[0]), "shaftClearanceMm": scaled_range(wrist_gap, 1000),
                                          "maximumGripDriftMm": mm(max(marker_drift)), "elbowAngleDegrees": scaled_range(elbow_angles)})

    left, right = grips["L"], grips["R"]
    assert abs(left[0] + right[0]) < .004, "Grip positions remain symmetric"
    # The reflected shell may not share the same triangulation, so match the
    # physical inner vertices rather than requiring identical triangle order.
    inner_r = {tuple(round(value, 5) for value in point) for point in right[1]}
    inner_l = {(-round(point[0], 5), round(point[1], 5), round(point[2], 5)) for point in left[1]}
    assert len(inner_l & inner_r) > .80 * min(len(inner_l), len(inner_r)), "Use two matched closed grips"
    return {side: grip[2] for side, grip in grips.items()}


def verify_rack(clip, poses, faces, bar, arms):
    ids = clip.indexes
    spine, neck, head = (ids[name] for name in ("Spine", "Neck", "Head"))
    upper = {spine, *(arm[0] for arm in arms.values())}
    shirt_faces, shirt_indexes = skin_faces(clip, faces, upper)
    arm_faces, arm_indexes = skin_faces(clip, faces, {joint for arm in arms.values() for joint in arm[:2]})
    face_skin, face_indexes = skin_faces(clip, faces, {neck, head})
    assert len(shirt_faces) > 160 and len(face_skin) > 120, "Use the actually rendered shirt and head/neck mesh"
    upper_patches = {"R": (.071, .164), "L": (-.164, -.071)}
    by_side = {side: [] for side in SIDES}
    clearance, spine_gap, whole_shirt, arm_gaps, axial, posterior = [], [], [], [], [], []
    for sample, pose in enumerate(poses):
        shirt = {index: local_point(pose, bar.joint, skin_point(clip.skin[index], pose)) for index in shirt_indexes}
        face = {index: local_point(pose, bar.joint, skin_point(clip.skin[index], pose)) for index in face_indexes}
        arm_points = {index: local_point(pose, bar.joint, skin_point(clip.skin[index], pose)) for index in arm_indexes}
        radius = bar.radius
        center_gap = cylinder_gap(shirt, shirt_faces, (-.030, .030), radius)
        head_clearance = cylinder_gap(face, face_skin, (-.17, .17), radius)
        collision = cylinder_gap(shirt, shirt_faces, (-.32, .32), radius)
        arm_gap = cylinder_gap(arm_points, arm_faces, (-.55, .55), radius)
        assert center_gap > .003 and head_clearance > .004, (
            "The shaft clears the midline, cervical skin and head", sample / FPS, mm(center_gap), mm(head_clearance))
        assert collision > -.0013, ("The shaft stays outside the rendered upper body", sample / FPS, mm(collision))
        assert arm_gap > .001, ("The shaft clears both arm shells outside the intended grips", sample / FPS, mm(arm_gap))
        spine_gap.append(center_gap)
        clearance.append(head_clearance)
        whole_shirt.append(collision)
        arm_gaps.append(arm_gap)

        # Restrict support to fabric beneath the transverse axis. Separate
        # bands prevent a central contact from standing in for both traps.
        center = world(pose, bar.joint)
        vertical = local_point(pose, bar.joint, (center[0], center[1] + 1, center[2]))
        as_drawn = [triangle for triangle in shirt_faces if all(dot(vertical, shirt[index]) < .005 for index in triangle)]
        for side, span in upper_patches.items():
            contact = cylinder_gap(shirt, as_drawn, span, radius)
            assert -.0013 < contact < .007, (side, "The upper trap garment supports the high bar", sample / FPS, mm(contact))
            by_side[side].append(contact)

        # Check that the modeled support sits near the base of the neck.
        # This rejects a low-bar placement even if it contacts the shirt.
        neck_base = local_point(pose, spine, world(pose, neck))
        shoulder_bar = local_point(pose, spine, center)
        station = shoulder_bar[1] - neck_base[1]
        assert -.067 < station < .034 and .047 < abs(shoulder_bar[2]) < .124, (
            "Place the shaft high and behind the upper traps at the base of the neck", station, shoulder_bar[2])
        axial.append(station)
        posterior.append(abs(shoulder_bar[2]))

    assert max(axial) - min(axial) < .003 and max(posterior) - min(posterior) < .003, "The bar stays on the same support patch"
    start = poses[0]
    surface = {index: local_point(start, bar.joint, skin_point(clip.skin[index], start)) for index in shirt_indexes}
    footprints = {}
    for side, (low, high) in upper_patches.items():
        slice_width = .008
        starts = [low + slice_width * step for step in range(int((high - low) / slice_width))]
        bins = [cylinder_gap(surface, shirt_faces, (left, left + slice_width), bar.radius) for left in starts]
        width = slice_width * sum(gap < .008 for gap in bins)
        assert width >= .024, (side, "Upper trap support extends across a real contact band", mm(width))
        footprints[side] = {"shaftToTrapGapMm": scaled_range(by_side[side], 1000), "setupSupportBandMm": mm(width)}
    return {"upperTrapSupport": footprints, "minimumSpineToShaftMm": mm(min(spine_gap)),
            "minimumHeadAndNeckToShaftMm": mm(min(clearance)), "minimumUpperShirtToShaftMm": mm(min(whole_shirt)),
            "minimumArmToShaftMm": mm(min(arm_gaps)),
            "shaftAxialFromNeckBaseMm": scaled_range(axial, 1000), "shaftPosteriorFromSpineMm": scaled_range(posterior, 1000)}


def verify_stroke(clip, poses, phases, arms, legs, bar, midfoot):
    ids = clip.indexes
    start, bottom, stand, reset = (phases[name] for name in ("lower", "hold", "stand", "reset"))
    centers = [world(pose, bar.joint) for pose in poses]
    hips = [world(pose, ids["Pelvis"]) for pose in poses]
    depth, hip_range = centers[0][1] - centers[bottom][1], hips[0][1] - hips[bottom][1]
    offset = [center[2] - midfoot for center in centers]
    assert .27 < depth < .60 and .29 < hip_range < .56, ("The walk-out rep shows a full controlled descent", mm(depth), mm(hip_range))
    assert max(map(abs, offset)) < .046 and max(offset) - min(offset) < .055, (
        "The shaft tracks above the measured middle of the planted soles", scaled_range(offset, 1000))
    for points in (centers, hips):
        assert max(abs(point[0]) for point in points) < .006, "The bilateral squat stays centered"
        falls = [a[1] - b[1] for a, b in pairwise(points[start:bottom + 1])]
        rises = [b[1] - a[1] for a, b in pairwise(points[stand:reset + 1])]
        assert min(*falls, *rises) > -.00035 and max(*falls, *rises) < .018, (
            "The down and up phases are smooth without a bounce", mm(min(*falls, *rises)), mm(max(*falls, *rises)))
        assert max(dist(points[index], points[bottom]) for index in range(bottom, stand + 1)) < .0022
        assert max(dist(points[index], points[0]) for index in (*range(start + 1), *range(reset, len(poses)))) < .0022
    coupling = [abs((centers[0][1] - a[1]) / depth - (hips[0][1] - b[1]) / hip_range) for a, b in zip(centers, hips, strict=True)]
    assert max(coupling) < .13, ("The hips and shoulders rise and fall together", max(coupling))

    pitch, knee_tracking, neck_posture, plate_gaps = [], [], [], []
    knee_bend = {side: [] for side in SIDES}
    parallel = {side: [] for side in SIDES}
    shoe_forward = {side: rotate(poses[0][leg[-1]][1], (0, 1, 0)) for side, leg in legs.items()}
    for sample, pose in enumerate(poses):
        transverse = rotate(pose[bar.joint][1], (1, 0, 0))
        assert transverse[0] > .9995 and abs(transverse[1]) < .007, "The shaft remains level"
        plate_gaps.append(min(lowest_point(pose, bar.joint, plate.points) for plate in bar.plates.values()))
        shoulder = average([world(pose, arm[0]) for arm in arms.values()])
        torso = difference(shoulder, hips[sample])
        pitch.append(degrees(atan2(-torso[2], torso[1])))
        head_points = tuple(world(pose, ids[name]) for name in ("Neck", "Head"))
        neck_posture.append(angle_between(hips[sample], *head_points))
        torso_axis = rotate(pose[ids["Spine"]][1], (0, 1, 0))
        pelvis_axis = rotate(pose[ids["Pelvis"]][1], (0, 1, 0))
        assert dot(torso_axis, pelvis_axis) > .986 and abs(torso[0]) < .019, (
            "The trunk and pelvis move together without rounding or twisting", sample / FPS)
        positions = {}
        for side in SIDES:
            hip, knee, ankle = positions[side] = tuple(world(pose, joint) for joint in legs[side][:3])
            assert abs(dist(hip, knee) - .395) < .003 and abs(dist(knee, ankle) - .365) < .003
            knee_bend[side].append(180 - angle_between(hip, knee, ankle))
            thigh = difference(hip, knee)
            parallel[side].append(degrees(atan2(thigh[1], hypot(thigh[0], thigh[2]))))
            shin = difference(knee, ankle)
            forward = shoe_forward[side]
            lateral = shin[0] * -forward[2] + shin[2] * forward[0]
            knee_tracking.append(abs(lateral))
        for a, b in zip(positions["R"], positions["L"], strict=True):
            assert dist(a, (-b[0], b[1], b[2])) < .004, "Both knees and hips follow a symmetrical path"

    assert min(plate_gaps) > .33, "The training plates remain safely clear of the floor"
    assert -3 < pitch[0] < 20 and 15 < pitch[bottom] < 50 and min(neck_posture) > 162, (
        "The head stays neutral as the stable torso inclines naturally", pitch[0], pitch[bottom], min(neck_posture))
    assert max(knee_tracking) < .053, ("Knees follow the direction of their toes", mm(max(knee_tracking)))
    for side in SIDES:
        assert 0 < knee_bend[side][0] < 20 and 93 < knee_bend[side][bottom] < 143
        assert -16 < parallel[side][bottom] < 4, (
            side, "The thighs approach parallel or a little below", parallel[side][bottom])
    return {"shaftTravelMm": mm(depth), "hipTravelMm": mm(hip_range), "maximumBarHipTimingDifference": round(max(coupling), 4),
            "shaftOffsetFromMidfootMm": scaled_range(offset, 1000), "minimumPlateFloorMm": mm(min(plate_gaps)),
            "torsoPitchDegrees": scaled_range(pitch), "minimumNeckAlignmentDegrees": round(min(neck_posture), 3),
            "maximumKneeFromShoePlaneMm": mm(max(knee_tracking)),
            "kneeFlexionDegrees": {side: scaled_range(values) for side, values in knee_bend.items()},
            "holdThighFromParallelDegrees": {side: round(values[bottom], 3) for side, values in parallel.items()}}


def plate_ray_gap(origin, ray, plate, limit):
    """Signed clearance of a forward camera ray from a plate's envelope."""
    dx, dy, dz = ray
    px, py, pz = origin
    low, high = plate.bounds
    if abs(dx) < 1e-8:
        if not low <= px <= high:
            return float("inf")
        enter, leave = 0, limit
    else:
        near, far = sorted(((low - px) / dx, (high - px) / dx))
        enter, leave = max(0, near), min(limit, far)
        if enter > leave:
            return float("inf")
    slope = dy * dy + dz * dz
    nearest = enter if slope < 1e-10 else max(enter, min(leave, -(py * dy + pz * dz) / slope))
    return hypot(py + nearest * dy, pz + nearest * dz) - plate.radius


def side_sightlines(clip, poses, axes, bar, legs, arms):
    camera = clip.indexes[CAMERAS["side"]]
    center, _ = poses[0][camera]
    screen_x, screen_y, back = axes
    node = clip.asset.model["nodes"][camera]
    near = clip.asset.model["cameras"][node["camera"]]["orthographic"]["znear"]
    joint_labels = {"hip": legs["R"][0], "knee": legs["R"][1], "ankle": legs["R"][2], "grippingWrist": arms["R"][-1]}
    distances = {name: [] for name in (*joint_labels, "upperTrapShaft")}
    for pose in poses:
        bar_center = world(pose, bar.joint)
        ray = local_point(pose, bar.joint, tuple(a + b for a, b in zip(bar_center, back, strict=True)))
        landmarks = {name: world(pose, joint) for name, joint in joint_labels.items()}
        landmarks["upperTrapShaft"] = world(pose, bar.joint, (.11, 0, 0))
        for name, landmark in landmarks.items():
            probes = [landmark]
            if name in ("hip", "knee"):
                probes.extend(tuple(value + sign * .009 * component for value, component in zip(landmark, axis, strict=True))
                              for axis in (screen_x, screen_y) for sign in (-1, 1))
            for point in probes:
                depth = dot(back, difference(center, point))
                local = local_point(pose, bar.joint, point)
                gap = min(plate_ray_gap(local, ray, plate, depth - near) for plate in bar.plates.values())
                distances[name].append(gap)
    measurements = {name: mm(min(values)) for name, values in distances.items()}
    assert min(measurements[name] for name in ("hip", "knee", "ankle", "upperTrapShaft")) > 3, (
        "Keep the working joints and upper-trap shaft clear of the plate in Side view", measurements)
    return measurements


def visible_depth(probe, triangles):
    """Check the target against closer rendered triangles in camera space."""
    x, y, depth = probe
    for triangle in triangles:
        xs, ys, zs = zip(*triangle, strict=True)
        if not min(xs) <= x <= max(xs) or not min(ys) <= y <= max(ys) or max(zs) <= depth + .0015:
            continue
        x0, x1, x2 = xs
        y0, y1, y2 = ys
        denominator = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(denominator) < 1e-11:
            continue
        a = ((y1 - y2) * (x - x2) + (x2 - x1) * (y - y2)) / denominator
        b = ((y2 - y0) * (x - x2) + (x0 - x2) * (y - y2)) / denominator
        c = 1 - a - b
        if min(a, b, c) >= -1e-7 and a * zs[0] + b * zs[1] + c * zs[2] > depth + .0015:
            return False
    return True


def rear_visibility(clip, poses, phases, faces, axes, bar, arms):
    ids = clip.indexes
    torso = {ids[name] for name in ("Spine", "Neck", "Head")}
    torso.update(arm[0] for arm in arms.values())
    covering, indexes = skin_faces(clip, faces, torso)
    screen_center = poses[0][ids[CAMERAS["extra"]]][0]
    back = axes[-1]
    results = {}
    for label, frame in (("setup", 0), ("hold", phases["hold"]), ("stand", phases["stand"]),
                         ("midAscent", (phases["stand"] + phases["reset"]) // 2)):
        pose = poses[frame]
        center = world(pose, bar.joint)
        ray = local_point(pose, bar.joint, tuple(a + b for a, b in zip(center, back, strict=True)))
        radial = hypot(*ray[1:])
        assert radial > .25, "Rear three-quarter must be able to show the shaft from behind"

        def camera(point):
            return tuple(dot(axis, difference(point, screen_center)) for axis in axes)

        projected = {index: camera(skin_point(clip.skin[index], pose)) for index in indexes}
        triangles = [tuple(projected[index] for index in face) for face in covering]

        def visible(local):
            return (min(plate_ray_gap(local, ray, plate, 8.) for plate in bar.plates.values()) > .002
                    and visible_depth(camera(world(pose, bar.joint, local)), triangles))

        shaft = sum(visible((x, bar.radius * ray[1] / radial, bar.radius * ray[2] / radial)) for x in (.075, .105, .135, .166))
        near_hand = local_point(pose, bar.joint, world(pose, arms["R"][-1], (0, GRIP_REACH, 0)))
        # Pick actual rendered hand vertices in the near-side grip shell.
        candidates = [bind[0][1] for bind in clip.skin if len(bind) == 1 and bind[0][0] == bar.joint
                      and abs(bind[0][1][0] - near_hand[0]) < .058 and .015 < hypot(*bind[0][1][1:]) < .052]
        assert len(candidates) >= 70
        nearest = sorted(candidates, key=lambda point: dot(ray, point), reverse=True)[:12]
        hand = sum(visible(point) for point in nearest)
        assert shaft >= 2 and hand >= 4, (label, "Show the near hand and shaft across the trapezius from the rear", shaft, hand)
        results[label] = {"visibleShaftProbes": shaft, "visibleNearGripProbes": hand}
    return results


def verify_cameras(clip, poses, phases, blended, faces, bar, legs, arms):
    asset, ids = clip.asset, clip.indexes
    found = {node["name"] for node in asset.model["nodes"] if "camera" in node}
    assert found == set(CAMERAS.values()), "Each named view uses an actual rendered camera"
    bounds = camera_bounds(asset, clip.tracks, clip.vertices, ids, CAMERAS, duration=DURATION, weighted=blended)
    axes, margins = {}, {}
    landmarks = [bar.joint, ids["Pelvis"], ids["Head"], *(joint for limb in (*legs.values(), *arms.values()) for joint in limb)]
    for key, name in CAMERAS.items():
        index = ids[name]
        node = asset.model["nodes"][index]
        projection = asset.model["cameras"][node["camera"]]["orthographic"]
        assert abs(projection["xmag"] - projection["ymag"]) < .00004, "Square authored framing matches the workout card"
        assert not any(target == index for target, _ in clip.tracks)
        center, rotation = poses[0][index]
        axes[key] = tuple(rotate(rotation, axis) for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
        ray = axes[key][-1]
        for pose in poses[::3]:
            assert all(projection["znear"] < dot(ray, difference(center, world(pose, joint))) < projection["zfar"]
                       for joint in landmarks)
        left, bottom, right, top = (bounds[key][edge] for edge in ("left", "bottom", "right", "top"))
        margin = min(projection["xmag"] + min(left, -right), projection["ymag"] + min(bottom, -top))
        assert margin > .018, (key, "Keep the whole avatar and bar inside the authored viewport", mm(margin))
        margins[key] = mm(margin)
    front, side, extra = (axes[key][-1] for key in ("front", "side", "extra"))
    assert front[2] < -.89 and abs(front[0]) < .09, "Front shows both legs and symmetrical grip"
    assert side[0] > .82 and -.56 < side[2] < -.039, "Side reveals squat depth and joint stacking"
    assert extra[0] > .42 and extra[2] > .43, "Three-quarter must show the shoulder rack from behind"
    return bounds, margins, side_sightlines(clip, poses, axes["side"], bar, legs, arms), rear_visibility(
        clip, poses, phases, faces, axes["extra"], bar, arms)


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=19, smooth_skin=True, frame_rate=FPS)
    ids, asset, poses = clip.indexes, clip.asset, clip.poses
    extras = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert extras["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in extras["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in extras["coach"].values())
    phases = {name: round(time * FPS) for name, time in PHASES.items()}
    arms = {side: [ids[f"{name}.{side}"] for name in ARM] for side in SIDES}
    legs = {side: [ids[f"{name}.{side}"] for name in LEG] for side in SIDES}
    faces = mesh_faces(clip)
    rigid = vertices_by_joint(clip.vertices)
    bar = load_bar(clip, rigid)
    feet = actual_foot_contact(clip, poses, rigid, legs)
    midfoot = projected_midfoot(clip, poses[0], rigid, legs)
    stroke = verify_stroke(clip, poses, phases, arms, legs, bar, midfoot)
    rack = verify_rack(clip, poses, faces, bar, arms)
    grips = grip_surfaces(clip, poses, faces, arms, bar, GRIP_REACH)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    surface = verify_surface_clearance(clip, poses, faces, rigid, legs)
    bounds, margins, sightlines, rear = verify_cameras(clip, poses, phases, blended, faces, bar, legs, arms)
    compressed_size = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed_size < 150 * 1024, ("The clip must fit the serving budget", compressed_size)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "gzipBytes": compressed_size, "sha256": asset.digest, "animationSamples": len(poses),
            "shaftDiameterMm": mm(2 * bar.radius), "shaftLengthMm": mm(bar.length),
            "plateDiameterMm": {side: mm(2 * plate.radius) for side, plate in bar.plates.items()},
            "cameraMarginMm": margins, "sidePlateSightlineMm": sightlines, "rearVisibility": rear, "grips": grips,
            **feet, **stroke, **rack, **surface, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
