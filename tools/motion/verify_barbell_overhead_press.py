#!/usr/bin/env python3
"""Verify the exported strict standing barbell press and shoulder rack.

Technique references:
https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/687.yaml
https://www.crossfit.com/essentials/the-shoulder-press
https://assets.crossfit.com/pdfs/seminars/CertRefs/CF_Manual_v4.pdf#page=43
"""

import argparse
import gzip
from itertools import pairwise
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_barbell_rdl import bar_surfaces
from verify_conventional_deadlift import foot_support
from verify_dumbbell_bench_press import world
from verify_dumbbell_goblet_squat import clip_polygon
from verify_flat_barbell_bench_press import shaft_gap_on_faces
from verify_hinge import verify_hinge_skin
from verify_kettlebell_swing import handle_branch, handle_intersection, triangle
from verify_machine_chest_press import local_point, oriented_angle
from verify_pull_up import mesh_faces, triangle_axis_distance
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point, vertices_by_joint
from verify_reverse_crunch import mm


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/barbell-overhead-press.glb"
MOTION_ID = "oedb-687"
DURATION, FPS, SAMPLE_RATE = 5.2, 60, 60
PHASES = {"setup": 0, "press": .55, "lockout": 2.05, "lower": 2.40, "reset": 4.60}
CAMERAS = {"front": "Front · centered", "side": "Side · slightly forward", "extra": "Three-quarter · right"}
BAR = "Barbell"
GRIP_REACH = .063
SIDES = ("R", "L")
ARM = ("Upper arm", "Forearm", "Palm")
LEG = ("Thigh", "Shin", "Shoe", "Toe contact")


def scaled_range(values, scale=1):
    return [round(scale * end(values), 3) for end in (min, max)]


def subset_faces(clip, faces, joints):
    indices = {index for index, bind in enumerate(clip.skin) if all(joint in joints for joint, _, _ in bind)}
    surface = [face for face in faces if indices.issuperset(face)]
    assert surface, "Empty rendered surface"
    return surface, {index for face in surface for index in face}


def handle_geometry(clip, faces, start, bar, rigid, arms):
    vertices = rigid[bar]
    radii, weights = [], []
    for sign in (-1, 1):
        edge = max(sign * x for x, _, _ in vertices)
        end = [hypot(y, z) for x, y, z in vertices if abs(sign * x - edge) < .00004]
        assert .85 < edge < 1.12 and len(end) >= 20, "Require the actual transverse bar shaft and both ends"
        assert max(end) - min(end) < .00005
        radii.append(max(end))
        weight = [hypot(y, z) for x, y, z in vertices if sign * x > .54]
        weight_radius = max(weight)
        assert .120 < weight_radius < .155 and sum(abs(r - weight_radius) < .001 for r in weight) >= 24, (
            "Both modeled training plates have a complete perimeter")
        weights.append(weight_radius)
    radius = sum(radii) / 2
    assert .0138 < radius < .0142 and abs(radii[0] - radii[1]) < .00005

    grips = {}
    for side, sign in zip(SIDES, (1, -1), strict=True):
        shoulder, _, palm = arms[side]
        origin = local_point(start, bar, world(start, palm, (0, GRIP_REACH, 0)))
        shaft_overhang = sign * (origin[0] - world(start, shoulder)[0])
        assert .020 < shaft_overhang < .115 and hypot(*origin[1:]) < .0025, (
            side, "Grip just outside the shoulder on the fitted shaft", mm(shaft_overhang), origin)
        grip_faces, grip_indices, fingers = bar_surfaces(clip, faces, bar, palm, origin[0], radius)
        grips[side] = grip_faces, grip_indices, fingers, origin[0]
    assert abs(grips["R"][-1] + grips["L"][-1]) < .004, "The grip is symmetric around the bar's center"
    right, left = (grips[side][2] for side in SIDES)
    a = {tuple(round(value, 5) for value in p) for p in right}
    b = {(-round(x, 5), round(y, 5), round(z, 5)) for x, y, z in left}
    assert len(a & b) > .86 * min(len(a), len(b)), "The actual fingers and thumbs use matching overhand wraps"
    plate_metrics = {"shaftDiameterMm": mm(2 * radius), "plateDiametersMm": [mm(2 * value) for value in weights]}
    return radius, grips, plate_metrics


def verify_grip_and_arms(clip, poses, bar, grips, radius, arms, rack_index, top_index):
    metrics = {}
    for side, sign in zip(SIDES, (1, -1), strict=True):
        upper, forearm, palm = arms[side]
        faces, indices, _, center = grips[side]
        gaps, drifts, elbows = [], [], []
        fixed_faces = [face for face in faces if all(len(clip.skin[index]) == 1 and clip.skin[index][0][0] == bar
                                                      for index in face)]
        fixed = {index: clip.skin[index][0][1] for face in fixed_faces for index in face}
        fixed_gap = shaft_gap_on_faces(fixed, fixed_faces, (center, 0, 0), radius)
        dynamic = [face for face in faces if not fixed.keys() >= set(face)]
        dynamic_indices = {index for face in dynamic for index in face}
        assert len(fixed_faces) > 80 and len(dynamic) > 15, "Measure the rigid wraps and blending into both wrists"
        for sample, pose in enumerate(poses):
            shoulder, elbow, wrist = (world(pose, joint) for joint in (upper, forearm, palm))
            palm_end = world(pose, palm, (0, GRIP_REACH, 0))
            shaft_center = world(pose, bar)
            marker = local_point(pose, bar, palm_end)
            drifts.append(dist(marker, (center, 0, 0)))
            elbows.append(angle_between(shoulder, elbow, wrist))
            assert abs(dist(shoulder, elbow) - .309) < .004 and abs(dist(elbow, wrist) - .270) < .004
            assert abs(elbow[0] - wrist[0]) < .122 and sign * elbow[0] > .098, (
                side, "The forearm stays generally under the hand from the front", sample / SAMPLE_RATE, mm(elbow[0] - wrist[0]))
            assert angle_between(elbow, wrist, palm_end) > 150, "Hands stay aligned with the forearms"
            points = {index: local_point(pose, bar, skin_point(clip.skin[index], pose)) for index in dynamic_indices}
            gaps.append(min(fixed_gap, shaft_gap_on_faces(points, dynamic, (center, 0, 0), radius)))
            if sample == rack_index:
                assert elbow[1] < shaft_center[1] - .12 and .004 < shaft_center[2] - elbow[2] < .145, (
                    side, "Elbows are below and slightly in front of the rack", elbow, shaft_center)
                assert 19 < elbows[-1] < 102 and abs(elbow[0] - wrist[0]) < .065, "Elbows bend below the wrists in the front rack"
            if sample == top_index:
                assert elbows[-1] > 165 and wrist[1] > shoulder[1] + .48, "Arms extend overhead"
                assert abs(shaft_center[2] - wrist[2]) < .055 and abs(shaft_center[2] - shoulder[2]) < .085, (
                    "Wrist and shoulder stack under the shaft at lockout", side, shaft_center[2], wrist[2], shoulder[2])
        assert max(drifts) < .0035, (side, "Each hand stays secured to the shaft", mm(max(drifts)))
        assert .00015 < min(gaps) <= max(gaps) < .003, (side, "Actual grip triangles clear the shaft", scaled_range(gaps, 1000))
        metrics[side] = {"gripFromCenterMm": mm(center), "maximumHandDriftMm": mm(max(drifts)),
                         "shaftClearanceMm": scaled_range(gaps, 1000), "elbowIncludedAngleDegrees": scaled_range(elbows)}
    for pose in poses:
        for right, left in zip(arms["R"], arms["L"], strict=True):
            x, y, z = world(pose, left)
            assert dist(world(pose, right), (-x, y, z)) < .007, "Both arms share the press symmetrically"
    return metrics


def verify_elbow_surface(clip, poses, faces, arms):
    """Detect overlapping sleeve and forearm facets away from their joined elbow."""
    for side, (upper, forearm, _) in arms.items():
        sleeves, sleeve_indices = subset_faces(clip, faces, {upper})
        skin, skin_indices = subset_faces(clip, faces, {forearm})
        for sample, pose in enumerate(poses):
            elbow = world(pose, forearm)
            points = {index: skin_point(clip.skin[index], pose) for index in sleeve_indices | skin_indices}
            outside_joint = {index for index, point in points.items() if dist(point, elbow) > .080}
            tube = [triangle(tuple(points[index] for index in face)) for face in sleeves if outside_joint.issuperset(face)]
            assert tube, "Measure the actual upper-arm mesh away from the seam"
            branch = handle_branch(tube)
            for face in skin:
                if outside_joint.issuperset(face):
                    outside = triangle(tuple(points[index] for index in face))
                    assert not handle_intersection(outside, branch, 0), (
                        side, "Forearm and upper-arm surfaces cross away from their joined elbow", sample / SAMPLE_RATE, face)


def rack_distance(points, faces, shaft, radius, x_cut, *, below=True):
    """Measure the anterior-delt garment under the true shaft, not a joint marker."""
    low, high = x_cut
    rules = (((-1, 0, 0), -low), ((1, 0, 0), high))
    if below:
        rules = (*rules, ((0, 1, 0), -.16 * radius))
    distance = float("inf")
    for face in faces:
        triangle = tuple(tuple(a - b for a, b in zip(points[index], shaft, strict=True)) for index in face)
        if max(p[0] for p in triangle) < low or min(p[0] for p in triangle) > high:
            continue
        if min(p[1] for p in triangle) > .043 or max(p[1] for p in triangle) < -.047:
            continue
        strip = clip_polygon(triangle, rules)
        if len(strip) >= 3:
            yz = [point[1:] for point in strip]
            distance = min(distance, *(triangle_axis_distance((yz[0], first, last)) for first, last in pairwise(yz[1:])))
    return distance - radius


def verify_rack(clip, poses, faces, bar, radius, arms, phases):
    ids, start = clip.indexes, poses[0]
    shoulder_joints = {ids["Spine"], arms["R"][0], arms["L"][0]}
    shoulder_faces, points = subset_faces(clip, faces, shoulder_joints)
    assert len(shoulder_faces) > 160
    indices = (*range(phases["press"] + 1), *range(phases["reset"], len(poses)))
    patches = {side: [] for side in SIDES}
    for index in indices:
        pose = poses[index]
        location = world(pose, bar)
        surface = {point: skin_point(clip.skin[point], pose) for point in points}
        for side, sign in zip(SIDES, (1, -1), strict=True):
            center = world(pose, arms[side][0])[0]
            cut = tuple(sorted((center - location[0] - sign * .061, center - location[0] + sign * .080)))
            gap = rack_distance(surface, shoulder_faces, location, radius, cut)
            assert -.0012 < gap < .004, (side, "The shoulder rack meets the lower shaft", index / SAMPLE_RATE, mm(gap))
            patches[side].append(gap)

    # Check that support reaches a span of fabric on each delt rather than
    # an isolated point near the central neck or upper chest.
    surface = {point: skin_point(clip.skin[point], start) for point in points}
    shaft = world(start, bar)
    report = {}
    for side, sign in zip(SIDES, (1, -1), strict=True):
        center = world(start, arms[side][0])[0] - shaft[0]
        width = .008
        bins = [rack_distance(surface, shoulder_faces, shaft, radius,
                              tuple(sorted((center + sign * width * i, center + sign * width * (i + 1)))))
                for i in range(-7, 10)]
        support = width * sum(gap < .009 for gap in bins)
        assert support >= .016, (side, "Require a visible shoulder contact patch", mm(support))
        report[side] = {"shaftGapMm": scaled_range(patches[side], 1000), "visibleSupportSpanMm": mm(support)}
    return report


def verify_strict_base(clip, poses, legs, top):
    ids, start = clip.indexes, poses[0]
    fixed_joints = {ids["Pelvis"], *(joint for leg in legs.values() for joint in leg)}
    drift = max(dist(start[joint][0], pose[joint][0]) for pose in poses for joint in fixed_joints)
    rotation = max(oriented_angle(start[joint][1], pose[joint][1]) for pose in poses for joint in fixed_joints)
    assert drift < .002 and rotation < .45, ("Strict press has no knee or hip dip", mm(drift), rotation)
    sides = {side: [180 - angle_between(*(world(pose, j) for j in leg[:3])) for pose in poses]
             for side, leg in legs.items()}
    assert min(min(bends) for bends in sides.values()) >= 0 and max(max(bends) for bends in sides.values()) < 16
    base = ids["Spine"]
    sternum_pitch = []
    for pose in poses:
        front = rotate(pose[base][1], (0, 1, 0))
        sternum_pitch.append(degrees(atan2(-front[2], front[1])))
        assert abs(front[0]) < .043, "No uneven rib-cage lean"
    assert -13 < min(sternum_pitch) <= max(sternum_pitch) < 12 and abs(sternum_pitch[top]) < 7, (
        "The torso stays upright without exaggerated back arch", sternum_pitch[top])
    assert max(sternum_pitch) - min(sternum_pitch) < 11.5
    return {"maximumLowerBodyDriftMm": mm(drift), "maximumLowerBodyRotationDegrees": round(rotation, 3),
            "kneeFlexionDegrees": {side: scaled_range(bends) for side, bends in sides.items()},
            "torsoPitchDegrees": scaled_range(sternum_pitch)}


def verify_press_path(poses, bar, phases, midfoot):
    begin, top, lower, reset = (phases[name] for name in ("press", "lockout", "lower", "reset"))
    centers = [world(pose, bar) for pose in poses]
    heights = [point[1] for point in centers]
    fore_aft = [point[2] for point in centers]
    assert .35 < heights[top] - heights[0] < .81
    assert max(abs(point[0]) for point in centers) < .0025
    assert max(fore_aft) - min(fore_aft) < .165 and abs(fore_aft[top] - midfoot) < .048, (
        "Bar rises close to vertical and finishes over the supporting foot", scaled_range(fore_aft, 1000), mm(fore_aft[top] - midfoot))
    assert all(rotate(pose[bar][1], (1, 0, 0))[0] > .9997 and abs(rotate(pose[bar][1], (1, 0, 0))[1]) < .008
               for pose in poses), "The visible shaft remains level and transverse"
    rise = [last - first for first, last in pairwise(heights[begin:top + 1])]
    fall = [first - last for first, last in pairwise(heights[lower:reset + 1])]
    assert min(*rise, *fall) > -.00035 and max(*rise, *fall) < .022, "Raise and lower the bar smoothly"
    for indices, reference in (((*range(begin + 1), *range(reset, len(poses))), centers[0]),
                               (range(top, lower + 1), centers[top])):
        assert max(dist(centers[index], reference) for index in indices) < .0017, "The rack and overhead holds are stable"
    assert max(fall) <= max(rise) * 1.16, "The descent stays controlled"
    return {"barTravelMm": mm(heights[top] - heights[0]), "barForeAftSpanMm": mm(max(fore_aft) - min(fore_aft)),
            "barOverMidfootOffsetMm": mm(fore_aft[top] - midfoot)}


def verify_head_and_torso_clearance(clip, poses, faces, bar, radius, arms, phases):
    ids = clip.indexes
    head_faces, head_indices = subset_faces(clip, faces, {ids["Head"], ids["Neck"]})
    forehead = [index for index in head_indices if all(joint == ids["Head"] for joint, _, _ in clip.skin[index])]
    assert len(head_faces) > 160 and len(forehead) > 70, "Measure the modeled head surface and hair"
    torso_faces, torso_indices = subset_faces(clip, faces, {ids["Spine"], arms["R"][0], arms["L"][0]})
    front, high, head_gap, above_midface, torso_gap = [], [], [], [], []
    for sample, pose in enumerate(poses):
        shaft = world(pose, bar)
        head = {index: skin_point(clip.skin[index], pose) for index in head_indices}
        torso = {index: skin_point(clip.skin[index], pose) for index in torso_indices}
        face_points = [head[index] for index in forehead]
        front.append(min(point[2] for point in face_points))
        ceiling = max(point[1] for point in face_points)
        high.append(ceiling)
        middle = min(point[1] for point in face_points) * .44 + ceiling * .56
        above_midface.append(shaft[1] - middle)
        gap = shaft_gap_on_faces(head, head_faces, shaft, radius, limit=.220)
        body = shaft_gap_on_faces(torso, torso_faces, shaft, radius, limit=.250)
        assert gap > .002, ("The shaft must clear the actual hair and face skin", sample / SAMPLE_RATE, mm(gap))
        assert body > -.0013, ("The bar does not enter the shoulder garment", sample / SAMPLE_RATE, mm(body))
        head_gap.append(gap)
        torso_gap.append(body)

    start, top, lower, finish = (phases[name] for name in ("press", "lockout", "lower", "reset"))
    assert world(poses[top], bar)[1] - high[top] > .120, "The locked-out shaft is visibly above the crown"
    reports = {}
    for direction, window in (("press", range(start, top + 1)), ("return", range(lower, finish + 1))):
        face_pass = [index for index in window if -.040 < above_midface[index] < .066]
        assert len(face_pass) >= 3, "Show the shaft moving past the face in both directions"
        near = max(front[index] for index in face_pass)
        clearance = min(head_gap[index] for index in face_pass)
        assert clearance < .058, ("The shaft passes close to the rendered face without routing far forward", direction, mm(clearance))
        assert .013 < near - front[0] < .092 and near - front[top] > .015, (
            "The head moves back for clearance and through at lockout", direction, mm(near - front[0]), mm(near - front[top]))
        reports[direction] = {"closestActualFaceClearanceMm": mm(clearance), "headRetractionFromRackMm": mm(near - front[0]),
                              "headReturnToLockoutMm": mm(near - front[top])}
    assert front[top] < world(poses[top], bar)[2] - .028, "The head comes through below the stacked bar"
    return {"facePasses": reports, "minimumHeadClearanceMm": mm(min(head_gap)),
            "minimumTorsoShaftGapMm": mm(min(torso_gap))}


def verify_cameras(clip, poses, blended):
    asset, ids = clip.asset, clip.indexes
    found = {node["name"] for node in asset.model["nodes"] if "camera" in node}
    assert found == set(CAMERAS.values()), "Each named view has a calibrated exported camera"
    bounds = camera_bounds(asset, clip.tracks, clip.vertices, ids, CAMERAS, duration=DURATION, weighted=blended)
    directions, margins = {}, {}
    for key, name in CAMERAS.items():
        index = ids[name]
        node = asset.model["nodes"][index]
        projection = asset.model["cameras"][node["camera"]]["orthographic"]
        position, rotation = poses[0][index]
        direction = directions[key] = rotate(rotation, (0, 0, -1))
        assert not any(target == index for target, _ in clip.tracks)
        for pose in poses[::3]:
            for name in (BAR, "Head", "Palm.R", "Shoe.L"):
                depth = sum(ray * (point - origin) for ray, point, origin in zip(direction, world(pose, ids[name]), position))
                assert projection["znear"] < depth < projection["zfar"]
        left, bottom, right, top = (bounds[key][edge] for edge in ("left", "bottom", "right", "top"))
        margin = min(projection["xmag"] + min(left, -right), projection["ymag"] + min(bottom, -top))
        assert margin > .018, ("All avatar and bar vertices fit within the exported view", key, mm(margin))
        margins[key] = mm(margin)
    front, side, extra = (directions[key] for key in ("front", "side", "extra"))
    assert front[2] > .97 and abs(front[0]) < .12, "Front resolves both hands and the stance"
    assert side[0] < -.89 and .045 < side[2] < .45, "Side shows the complete forehead clearance and midfoot stack"
    assert extra[0] < -.46 and extra[2] > .44, "Three-quarter shows the front shoulder rack and wrists"
    return bounds, margins


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=19, smooth_skin=True, frame_rate=FPS)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    extras = next(node["extras"] for node in asset.model["nodes"]
                  if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert extras["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in extras["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in extras["coach"].values())
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    faces = mesh_faces(clip)
    bar = ids[BAR]
    rigid = vertices_by_joint(clip.vertices)
    arms = {side: [ids[f"{name}.{side}"] for name in ARM] for side in SIDES}
    legs = {side: [ids[f"{name}.{side}"] for name in LEG] for side in SIDES}
    poses = [asset.sample(clip.tracks, sample / SAMPLE_RATE) for sample in range(round(SAMPLE_RATE * DURATION) + 1)]
    phases = {name: round(seconds * SAMPLE_RATE) for name, seconds in PHASES.items()}
    radius, hands, plates = handle_geometry(clip, faces, start, bar, rigid, arms)
    midfoot, support = foot_support(clip, poses, rigid, legs)
    base = verify_strict_base(clip, poses, legs, phases["lockout"])
    stroke = verify_press_path(poses, bar, phases, midfoot)
    grips = verify_grip_and_arms(clip, poses, bar, hands, radius, arms, phases["press"], phases["lockout"])
    verify_elbow_surface(clip, poses, faces, arms)
    rack = verify_rack(clip, poses, faces, bar, radius, arms, phases)
    clearance = verify_head_and_torso_clearance(clip, poses, faces, bar, radius, arms, phases)
    bounds, margins = verify_cameras(clip, poses, blended)
    compressed_size = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed_size < 150 * 1024, ("The clip must fit the serving budget", compressed_size)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "gzipBytes": compressed_size, "sha256": asset.digest,
            "animationSamples": len(clip.poses), "contactSamples": len(poses), "cameraMarginMm": margins,
            "grips": grips, "frontRack": rack, **plates, **support, **base, **stroke, **clearance, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
