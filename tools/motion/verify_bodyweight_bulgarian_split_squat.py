#!/usr/bin/env python3
"""Verify the exported rear-foot-elevated split squat and both lead changes."""

import argparse
import gzip
from itertools import pairwise
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_barbell_hip_thrust import box_planes, load_bench, overlaps_box
from verify_bodyweight_split_squat import contact_indices
from verify_dumbbell_bench_press import world
from verify_dumbbell_goblet_squat import clip_polygon, support_area
from verify_hanging_knee_raise import ray_crosses_box
from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point
from verify_reverse_crunch import mm


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/bodyweight-bulgarian-split-squat.glb"
MOTION_ID = "oedb-988"
SUPPORT = "Rear foot support"
DURATION, FRAME_RATE, SAMPLE_RATE = 14.0, 30, 60
CAMERAS = {"front": "Front · knee tracking", "side": "Side · rear foot support", "extra": "Three-quarter · both contacts"}
PHASES = {"setup_right": 0, "lower_right": .45, "bottom_right": 1.85, "rise_right": 2.35,
          "reset_right": 3.75, "switch_left": 4, "setup_left": 7, "lower_left": 7.45,
          "bottom_left": 8.85, "rise_left": 9.35, "reset_left": 10.75, "switch_right": 11}
TOUCH = .002
PENETRATION = .0015
LEADS = ((0, "R", "L"), (7, "L", "R"))


def at(seconds):
    return round(seconds * SAMPLE_RATE)


def dot(left, right):
    return sum(a * b for a, b in zip(left, right, strict=True))


def difference(first, last):
    return tuple(b - a for a, b in zip(first, last, strict=True))


def reflect(point):
    x, y, z = point
    return -x, y, z


def projected_area(points, faces, height, bounds):
    (left, right), _, (near, far) = bounds
    planes = (((-1, 0, 0), -left), ((1, 0, 0), right), ((0, 0, -1), -near),
              ((0, 0, 1), far), ((0, 1, 0), height + TOUCH), ((0, -1, 0), TOUCH - height))
    triangles = [tuple(points[index] for index in face) for face in faces]
    return sum(support_area(clip_polygon(triangle, planes)) for triangle in triangles
               if min(point[1] for point in triangle) < height + TOUCH)


def support_surfaces(clip, faces, soles, pose, lead, rear, bench):
    ids = clip.indexes
    foot_points = {side: {index: skin_point(clip.skin[index], pose) for index in soles[side]} for side in "RL"}
    front_sole = foot_points[lead]
    front_faces = [face for face in faces if all(index in front_sole for index in face)]
    ankle_x, _, ankle_z = world(pose, ids[f"Shoe.{lead}"])
    heel = ((ankle_x - .12, ankle_x + .12), (0, TOUCH), (ankle_z + .005, ankle_z + .13))
    forefoot = ((ankle_x - .12, ankle_x + .12), (0, TOUCH), (ankle_z - .25, ankle_z - .030))
    heel_area, forefoot_area = (projected_area(front_sole, front_faces, 0, zone) for zone in (heel, forefoot))
    assert min(heel_area, forefoot_area) > .0015, (lead, "Require measurable heel and forefoot contact", heel_area, forefoot_area)
    assert abs(min(point[1] for point in front_sole.values())) < TOUCH

    height = bench.pad[1][1]
    raised = foot_points[rear]
    rear_joints = {ids[f"Shoe.{rear}"], ids[f"Toe contact.{rear}"]}
    top_vertices = {index for index in raised if any(
        joint in rear_joints and local[1] > .008 and local[2] > .007 and weight > .55
        for joint, local, weight in clip.skin[index])}
    rear_patch = [face for face in faces if all(index in raised for index in face)
                  and sum(index in top_vertices for index in face) >= 2]
    assert rear_patch, "Require exported triangles on the top of the rear shoe"
    area = projected_area(raised, rear_patch, height, bench.pad)
    assert area > .00015, (lead, "The rear instep physically lies against the support", round(area * 1e6, 2))
    assert rotate(pose[ids[f"Shoe.{rear}"]][1], (0, 0, 1))[1] < -.70, "Show the rear sole facing upward"
    front_points = {index: point for index, point in front_sole.items() if abs(point[1]) < TOUCH}
    (left, right), _, (near, far) = bench.pad
    rear_points = {index: raised[index] for index in top_vertices
                   if abs(raised[index][1] - height) < TOUCH and left < raised[index][0] < right
                   and near < raised[index][2] < far}
    assert len(front_points) >= 8 and len(rear_points) >= 4, (lead, len(front_points), len(rear_points))
    return {"frontHeelPatchMm2": round(heel_area * 1e6, 2),
            "frontForefootPatchMm2": round(forefoot_area * 1e6, 2),
            "rearInstepPatchMm2": round(area * 1e6, 2)}, (front_points, rear_points)


def verify_stance(clip, poses, faces, soles, legs, bench):
    ids = clip.indexes
    reports, teaching_patches = {}, {}
    max_lateral_knee_error, greatest_foot_drift = 0, 0
    for offset, lead, rear in LEADS:
        setup, lower, bottom, rise, reset, change = [at(offset + phase) for phase in (0, .45, 1.85, 2.35, 3.75, 4)]
        start = poses[setup]
        patch_sizes, (front_patch, rear_patch) = support_surfaces(clip, faces, soles, start, lead, rear, bench)
        teaching_patches[lead] = (tuple(front_patch.values()), tuple(rear_patch.values()))
        fixed_points = front_patch | rear_patch
        fix = [ids[f"{part}.{side}"] for part in ("Shoe", "Toe contact") for side in "RL"]
        assert abs(world(start, legs[lead][2])[0] - world(start, legs[rear][2])[0]) > .18
        assert world(start, legs[rear][2])[2] - world(start, legs[lead][2])[2] > .53

        near_knee = [bind for bind in clip.skin if any(
            (joint == legs[rear][0] and local[1] > .32) or (joint == legs[rear][1] and abs(local[1]) < .065)
            for joint, local, _ in bind)]
        assert len(near_knee) > 25
        hips, pitches, front_bends, rear_clearances = [], [], [], []
        for pose in poses[setup:change + 1]:
            for joint in fix:
                greatest_foot_drift = max(greatest_foot_drift, dist(world(pose, joint), world(start, joint)))
                assert abs(dot(pose[joint][1], start[joint][1])) > .99999, (lead, "The contact patch must not pivot")
            greatest_foot_drift = max(greatest_foot_drift, *(dist(point, skin_point(clip.skin[index], pose))
                                                           for index, point in fixed_points.items()))
            pelvis, neck = (world(pose, ids[name]) for name in ("Pelvis", "Neck"))
            pitch = degrees(atan2(pelvis[2] - neck[2], neck[1] - pelvis[1]))
            assert -1 < pitch < 24 and rotate(pose[ids["Pelvis"]][1], (1, 0, 0))[0] > .998, (
                lead, "Show a straight and square trunk with a slight forward lean", pitch)
            assert abs(pelvis[0] - world(start, ids["Pelvis"])[0]) < .030, "No sideways weight dump during the descent"
            hip, knee, ankle = [world(pose, joint) for joint in legs[lead][:3]]
            max_lateral_knee_error = max(max_lateral_knee_error, abs(knee[0] - ankle[0]))
            hips.append(pelvis[1])
            pitches.append(abs(degrees(atan2(hip[1] - knee[1], hip[2] - knee[2]))))
            front_bends.append(angle_between(hip, knee, ankle))
            rear_clearances.append(min(skin_point(bind, pose)[1] for bind in near_knee))

        to_bottom, to_rise, to_lower, to_reset = (frame - setup for frame in (bottom, rise, lower, reset))
        drop = hips[0] - hips[to_bottom]
        gap = min(rear_clearances)
        assert .215 < drop < .400 and abs(hips[0] - hips[-1]) < .002
        assert max(hips[:to_lower + 1]) - min(hips[:to_lower + 1]) < .002
        assert max(hips[to_bottom:to_rise + 1]) - min(hips[to_bottom:to_rise + 1]) < .002
        assert max(hips[to_reset:]) - min(hips[to_reset:]) < .002
        assert all(b <= a + .0002 for a, b in pairwise(hips[to_lower:to_bottom + 1]))
        assert all(b >= a - .0002 for a, b in pairwise(hips[to_rise:to_reset + 1]))
        assert pitches[to_bottom] < 13 and 65 < front_bends[to_bottom] < 111, (
            lead, "At the hold the leading thigh approaches horizontal", pitches[to_bottom], front_bends[to_bottom])
        assert .005 < gap < .175, (lead, "The rear knee comes toward the floor without contacting it", mm(gap))
        reports[lead] = {**patch_sizes, "hipDropMm": mm(drop), "bottomFrontThighFromLevelDegrees": round(pitches[to_bottom], 3),
                         "bottomFrontKneeDegrees": round(front_bends[to_bottom], 3), "minimumRearKneeFloorGapMm": mm(gap)}

    assert greatest_foot_drift < .0015, ("Both feet remain planted through each rep", mm(greatest_foot_drift))
    assert max_lateral_knee_error < .004, ("The knee follows the front foot", mm(max_lateral_knee_error))
    return reports, teaching_patches, greatest_foot_drift, max_lateral_knee_error


def verify_switches(clip, poses, soles, bench):
    ids = clip.indexes
    result = []
    top = bench.pad[1][1]
    for offset, lead, rear in LEADS:
        for begin, end, moving, stable in ((4.00, 5.32, rear, lead), (5.47, 6.86, lead, rear)):
            samples = poses[at(offset + begin):at(offset + end) + 1]
            marker = ids[f"Shoe.{moving}"]
            old, new = (world(pose, marker) for pose in (samples[0], samples[-1]))
            assert abs(old[2] - new[2]) > .54, "Show the whole step between floor and support"
            assert abs(old[1] - new[1]) > .20
            anchor = world(samples[0], ids[f"Shoe.{stable}"])
            floor_clearance = []
            for index, pose in enumerate(samples):
                assert dist(world(pose, ids[f"Shoe.{stable}"]), anchor) < .0015, (
                    moving, "The opposite foot stays planted during the lead change", round(offset + begin + index / SAMPLE_RATE, 2))
                points = [skin_point(clip.skin[vertex], pose) for vertex in soles[moving]]
                current = world(pose, marker)
                lowest = min(point[1] for point in points)
                assert abs(current[0] - old[0]) < .025, "Keep separate lanes under the hips while switching"
                if min(abs(current[2] - old[2]), abs(current[2] - new[2])) > .025:
                    assert lowest > .012, (moving, "The shoe is airborne during the switch", mm(lowest))
                floor_clearance.append(lowest)
            low, high = sorted((floor_clearance[0], floor_clearance[-1]))
            assert abs(low) < .003 and abs(high - top) < .005, (moving, "The step begins or ends on each valid support", mm(low), mm(high))
            assert max(floor_clearance) > top + .008, (moving, "The rear instep lifts clear of its support", mm(max(floor_clearance) - top))
            result.append({"movingSide": moving, "peakShoeFloorGapMm": mm(max(floor_clearance)),
                           "peakShoeAboveSupportMm": mm(max(floor_clearance) - top)})
    return result


def verify_clearance(clip, poses, faces, bench, legs):
    ids = clip.indexes
    boxes = [(bounds, box_planes(bounds, PENETRATION)) for bounds in bench.shapes]
    body_parts = (set(legs["R"]), set(legs["L"]), {ids["Pelvis"], ids["Spine"], ids["Neck"], ids["Head"]},
                  {ids[f"{joint}.{side}"] for side in "RL" for joint in ("Upper arm", "Forearm", "Palm")})
    regions = []
    for joints in body_parts:
        group = {index for index, bind in enumerate(clip.skin) if any(joint in joints for joint, _, _ in bind)}
        region_faces = [face for face in faces if not group.isdisjoint(face)]
        regions.append((region_faces, {index for face in region_faces for index in face}))
    floor = float("inf")
    for frame, pose in enumerate(poses):
        surface = [skin_point(bind, pose) for bind in clip.skin]
        floor = min(floor, *(point[1] for point in surface))
        assert floor >= -.0012, ("The skinned surface clips the floor", frame / SAMPLE_RATE, mm(floor))
        # Cull whole body regions before testing exact triangle clips against the support volumes.
        for region_faces, group in regions:
            world_points = [surface[vertex] for vertex in group]
            nearby = [(bounds, planes) for bounds, planes in boxes if overlaps_box(world_points, bounds, PENETRATION)]
            if not nearby:
                continue
            for face in region_faces:
                triangle = tuple(surface[index] for index in face)
                for bounds, planes in nearby:
                    assert not (overlaps_box(triangle, bounds, PENETRATION) and clip_polygon(triangle, planes)), (
                        "Avatar mesh entered the support", frame / SAMPLE_RATE, face, bounds)
    return floor


def verify_views(clip, poses, bench, blended, legs, patches):
    ids, asset = clip.indexes, clip.asset
    assert {node["name"] for node in asset.model["nodes"] if "camera" in node} == set(CAMERAS.values())
    rigid = clip.vertices + [(bench.joint, point) for point in bench.fixture]
    bounds = camera_bounds(asset, clip.tracks, rigid, ids, CAMERAS, duration=DURATION, weighted=blended)
    reports = {}
    for view, name in CAMERAS.items():
        index = ids[name]
        node = asset.model["nodes"][index]
        lens = asset.model["cameras"][node["camera"]]["orthographic"]
        center, rotation = poses[0][index]
        assert all(pose[index] == poses[0][index] for pose in poses)
        right, up, look = (rotate(rotation, axis) for axis in ((1, 0, 0), (0, 1, 0), (0, 0, -1)))
        left, low, high, top = (bounds[view][edge] for edge in ("left", "bottom", "right", "top"))
        margin = min(lens["xmag"] + min(left, -high), lens["ymag"] + min(low, -top))
        assert margin > .012, (view, "Both feet, head and support stay inside the view", mm(margin))
        if view == "front":
            assert abs(look[0]) < .12 and look[2] > .78, "Front resolves the knee lane"
        elif view == "side":
            assert abs(look[0]) > .85 and abs(look[2]) < .46, "Side shows hip and knee angles"
        else:
            assert abs(look[0]) > .40 and look[2] > .34, "Three-quarter shows both contact surfaces"
        back = tuple(-value for value in look)
        probes, clear = 0, 0
        for offset, lead, rear in LEADS:
            for sample in (at(offset), at(offset + 1.85)):
                targets = [world(poses[sample], legs[side][1]) for side in (lead, rear)]
                ground, raised = patches[lead]
                # Lift the ray origin just off the contact plane, toward the visible shoe surface.
                targets.extend((x, y + .003, z) for x, y, z in ground + raised)
                for target in targets:
                    depth = dot(difference(center, target), look)
                    assert lens["znear"] < depth < lens["zfar"], (view, lead, sample)
                    clear += not any(ray_crosses_box(target, back, depth - lens["znear"], solid) for solid in bench.shapes)
                    probes += 1
                front, back_foot = (world(poses[sample], legs[side][2]) for side in (lead, rear))
                separation = difference(front, back_foot)
                assert hypot(dot(separation, right), dot(separation, up)) > .19, (view, lead, "Separate the two foot contacts")
        assert clear > .98 * probes, (view, "The fixture obscures a teaching contact", clear, probes)
        reports[view] = {"framingMarginMm": mm(margin), "clearSupportAndKneeRays": clear, "testedSupportAndKneeRays": probes}
    return bounds, reports


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, frame_rate=FRAME_RATE, smooth_skin=True)
    asset, ids = clip.asset, clip.indexes
    extras = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert extras["form_review"] == "Source-referenced original form illustration" and extras["form_sources"]
    assert {key: phase["start"] for key, phase in extras["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in extras["coach"].values())
    assert len(asset.model["meshes"]) == 2 and not any(name.startswith("Grip weight") for name in ids)
    blended, mesh = verify_hinge_skin(clip, fabric_reference=None)
    poses = [asset.sample(clip.tracks, frame / SAMPLE_RATE) for frame in range(at(DURATION) + 1)]
    bench = load_bench(clip, poses, SUPPORT)
    floor_height = min(world(poses[0], bench.joint, point)[1] for point in bench.fixture)
    assert abs(floor_height) < .0003 and .31 < bench.pad[1][1] < .48
    faces = mesh_faces(clip)
    soles = contact_indices(clip)
    legs = {side: [ids[f"{part}.{side}"] for part in ("Thigh", "Shin", "Shoe", "Toe contact")] for side in "RL"}
    for pose in poses:
        for joints in legs.values():
            hip, knee, ankle = [world(pose, joint) for joint in joints[:3]]
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
    half = at(7)
    mirror_error = max(dist(world(poses[frame], joint), reflect(world(poses[frame + half], other)))
                       for side, opposite in (("R", "L"), ("L", "R")) for frame in range(half)
                       for joint, other in zip(legs[side], legs[opposite], strict=True))
    assert mirror_error < .004, ("Both leads show the same movement", mm(mirror_error))
    stance, patches, drift, tracking = verify_stance(clip, poses, faces, soles, legs, bench)
    switches = verify_switches(clip, poses, soles, bench)
    floor = verify_clearance(clip, poses, faces, bench, legs)
    bounds, views = verify_views(clip, poses, bench, blended, legs, patches)
    gzip_bytes = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert gzip_bytes < 150 * 1024
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "gzipBytes": gzip_bytes, "sha256": asset.digest,
            "duration": DURATION, "animationSamples": len(clip.poses), "contactSamples": len(poses),
            "supportHeightMm": mm(bench.pad[1][1]), "minimumAvatarFloorClearanceMm": mm(floor),
            "maximumFootDriftMm": mm(drift), "maximumKneeTrackingErrorMm": mm(tracking),
            "maximumLeadMirrorErrorMm": mm(mirror_error), "stance": stance, "switches": switches,
            "cameraViews": views, **mesh}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
