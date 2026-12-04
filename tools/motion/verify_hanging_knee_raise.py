#!/usr/bin/env python3
"""Verify the strict hanging knee raise from the exported avatar and fixed bar.

Technique references:
https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/978.yaml
https://functionalfitness.sport/wp-content/uploads/2026/02/iF3-Movement-Standards-2026.pdf#page=63
https://catalystathletics.com/exercise/45/Hanging-Leg-Raise/ (pelvic-curl cue)
"""

import argparse
import gzip
from itertools import pairwise, product
import json
from math import atan2, degrees, dist
from pathlib import Path

from verify_chin_up import bar_geometry
from verify_dumbbell_bench_press import world
from verify_flat_barbell_bench_press import shaft_gap_on_faces
from verify_hinge import verify_hinge_skin
from verify_kettlebell_swing import handle_branch, handle_intersection, triangle
from verify_machine_chest_press import local_point, oriented_angle
from verify_pull_up import BAR, FRAME, GRIP_REACH, GRIP_X, grip_faces, mesh_faces, shaft_clearance, verify_wrap
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point, vertices_by_joint
from verify_quad_set import mesh_data
from verify_reverse_crunch import lowest_point, mm


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/hanging-knee-raise.glb"
MOTION_ID = "oedb-978"
DURATION, FPS, SAMPLE_RATE = 5.2, 60, 60
PHASES = {"hang": 0, "raise": .55, "curl": 1.65, "hold": 2.15, "lower": 2.55, "reset": 4.65}
CAMERAS = {"front": "Front · centered", "side": "Side · slightly forward", "extra": "Three-quarter · right"}
SIDES = ("R", "L")
ARM = ("Upper arm", "Forearm", "Palm")
LEG = ("Thigh", "Shin", "Shoe", "Toe contact")


def scaled_range(values, scale=1):
    return [round(scale * end(values), 3) for end in (min, max)]


def average(points):
    return tuple(sum(axis) / len(points) for axis in zip(*points, strict=True))


def surface_faces(clip, faces, joints):
    vertices = {index for index, bind in enumerate(clip.skin) if all(joint in joints for joint, _, _ in bind)}
    selected = [face for face in faces if vertices.issuperset(face)]
    assert selected, "Require the actual surfaces from the skinned mesh"
    return selected, {index for face in selected for index in face}


def station_boxes(clip):
    """Recover the box members from the exported fixture's connected corners."""
    station = mesh_data(clip, FRAME)
    # glTF splits corners with different colors even though they are one
    # physical corner. Recover connections via position before taking bounds.
    points = [tuple(round(coordinate, 6) for coordinate in point) for point in station.positions]
    edges = {point: set() for point in points}
    for face in station.faces:
        corners = [points[index] for index in face]
        assert any(len({point[axis] for point in corners}) == 1 for axis in range(3)), "Rack faces are axis-aligned in local space"
        for first, last in pairwise((*corners, corners[0])):
            edges[first].add(last)
            edges[last].add(first)
    remaining = set(edges)
    members = []
    while remaining:
        pending = [remaining.pop()]
        found = set(pending)
        while pending:
            neighbors = edges[pending.pop()] & remaining
            remaining.difference_update(neighbors)
            found.update(neighbors)
            pending.extend(neighbors)
        limits = tuple((min(axis), max(axis)) for axis in zip(*found, strict=True))
        assert len(found) == 8 and found == set(product(*limits)), "Each rack member has all eight exported corners"
        members.append(limits)
    assert len(members) == 11, "Require the original station uprights, bars, and floor supports"
    return members


def verify_station(clip, poses, station, bar, rigid, members):
    ids, start = clip.indexes, poses[0]
    center = world(start, bar)
    assert abs(center[1] - 2.46) < .001 and abs(center[0]) < .001 and abs(center[2]) < .001
    assert abs(rotate(start[bar][1], (1, 0, 0))[0] - 1) < .001, "The actual bar is level and transverse"
    assert all(pose[bar] == start[bar] and pose[ids[FRAME]] == start[ids[FRAME]] for pose in poses), (
        "The station and overhead bar must remain fixed")
    for sign in (-1, 1):
        ring = [local_point(start, ids[FRAME], world(start, bar, point))
                for point in rigid[bar] if abs(sign * point[0] - .658) < .00004]
        assert len(ring) >= 24 and any(all(all(low - .00005 <= value <= high + .00005
                                               for value, (low, high) in zip(point, member, strict=True))
                                           for point in ring) for member in members), (
            "The actual end ring remains inside its support after transforming the station", sign)
    return min(world(start, ids[FRAME], point)[1] for point in station)


def ray_crosses_box(origin, back, far, limits):
    """Intersect the segment from a visible target back toward the camera."""
    enter, leave = .0002, far
    for value, direction, (low, high) in zip(origin, back, limits, strict=True):
        if abs(direction) < 1e-8:
            if not low <= value <= high:
                return False
            continue
        first, last = sorted(((low - value) / direction, (high - value) / direction))
        enter, leave = max(enter, first), min(leave, last)
        if enter > leave:
            return False
    return True


def side_knee_occlusion(clip, poses, members, *, require_clear=True):
    """Count actual station members covering knee centers and adjacent probes in Side view."""
    ids, start = clip.indexes, poses[0]
    rack = ids[FRAME]
    camera = ids[CAMERAS["side"]]
    node = clip.asset.model["nodes"][camera]
    projection = clip.asset.model["cameras"][node["camera"]]["orthographic"]
    center, rotation = start[camera]
    view = rotate(rotation, (0, 0, -1))
    right, up = (rotate(rotation, axis) for axis in ((1, 0, 0), (0, 1, 0)))
    backwards = local_point(start, rack, tuple(base - direction for base, direction in zip(start[rack][0], view, strict=True)))
    probes = ((0, 0), (.014, 0), (-.014, 0), (0, .014), (0, -.014))
    blocked, first_hit = 0, None
    for sample, pose in enumerate(poses):
        for side in SIDES:
            knee = world(pose, ids[f"Shin.{side}"])
            depth = sum((point - base) * direction for point, base, direction in zip(knee, center, view, strict=True))
            far = depth - projection["znear"]
            assert far > 0
            for dx, dy in probes:
                target = tuple(point + dx * across + dy * height for point, across, height in zip(knee, right, up, strict=True))
                anchor = local_point(start, rack, target)
                if any(ray_crosses_box(anchor, backwards, far, member) for member in members):
                    blocked += 1
                    if first_hit is None:
                        first_hit = (sample / SAMPLE_RATE, side, dx, dy)
    assert not require_clear or blocked == 0, ("The Side view must keep both knees clear of the rack", blocked, first_hit)
    return {"sideKneeVisibilityProbes": len(poses) * len(SIDES) * len(probes), "sideKneeOccludedProbes": blocked}


def verify_grip_and_bar_clearance(clip, poses, faces, rigid, bar, arms, radius):
    ids = clip.indexes
    center = world(poses[0], bar)
    grips = {side: grip_faces(clip, faces, arms[side][-1]) for side in SIDES}
    grip_triangles = {face for _, triangles in grips.values() for face in triangles}
    shaft_mesh = {index for index, bind in enumerate(clip.skin) if len(bind) == 1 and bind[0][0] == bar}
    skin_faces = [face for face in faces if face not in grip_triangles and not shaft_mesh.issuperset(face)]
    skin_indices = {index for face in skin_faces for index in face}
    head_faces, head_indices = surface_faces(clip, faces, {ids["Neck"], ids["Head"]})
    reports = {}
    for side, sign in zip(SIDES, (1, -1), strict=True):
        palm = arms[side][-1]
        anchor = (sign * GRIP_X, center[1], center[2])
        points, surface = grips[side]
        assert any(len(bind) > 1 for bind in points.values()) and len(surface) > 160
        wrap = verify_wrap(rigid[palm], side, radius)
        maximum_drift, least_clearance, largest_gap = 0., float("inf"), 0.
        for pose in poses:
            marker = world(pose, palm, (0, GRIP_REACH, 0))
            maximum_drift = max(maximum_drift, dist(marker, anchor))
            clearance, gap = shaft_clearance(grips[side], pose, center, anchor, radius)
            least_clearance = min(least_clearance, clearance)
            largest_gap = max(largest_gap, gap)
        assert maximum_drift < .0018 and .00012 < least_clearance < .003 and largest_gap < .0022, (
            side, "The actual overhand wraps stay fixed without entering the shaft", mm(maximum_drift),
            mm(least_clearance), mm(largest_gap))
        reports[side] = {"maximumAnchorDriftMm": mm(maximum_drift), "minimumShaftClearanceMm": mm(least_clearance),
                         "largestWrapGapMm": mm(largest_gap), "verifiedWrapVertices": wrap}

    skin_gap, head_gap = float("inf"), float("inf")
    for sample, pose in enumerate(poses):
        points = {index: skin_point(clip.skin[index], pose) for index in skin_indices}
        assert max(abs(point[0]) for point in points.values()) < .64, "The body remains between the lateral uprights"
        gap = shaft_gap_on_faces(points, skin_faces, center, radius, limit=.550)
        assert gap > .002, ("The actual bar stays clear of non-gripping skin", sample / SAMPLE_RATE, mm(gap))
        skin_gap = min(skin_gap, gap)
        head = {index: skin_point(clip.skin[index], pose) for index in head_indices}
        head_gap = min(head_gap, shaft_gap_on_faces(head, head_faces, center, radius, limit=.550))
    assert head_gap > .060, "The head stays well below the shaft throughout"
    return {"grips": reports, "minimumNonGrippingSkinBarGapMm": mm(skin_gap),
            "minimumHeadBarGapMm": mm(head_gap)}


def stable_hang(clip, poses, arms):
    ids, start = clip.indexes, poses[0]
    still = (ids["Spine"], ids["Neck"], ids["Head"], *(joint for limb in arms.values() for joint in limb))
    drifts = {joint: max(dist(pose[joint][0], start[joint][0]) for pose in poses) for joint in still}
    twists = {joint: max(oriented_angle(start[joint][1], pose[joint][1]) for pose in poses) for joint in still}
    assert max(drifts.values()) < .0035 and max(twists.values()) < .60, (
        "The body curls below a stable packed shoulder and upper trunk", mm(max(drifts.values())), max(twists.values()))
    for side in SIDES:
        shoulder, elbow, palm = (world(start, joint) for joint in arms[side])
        grip = world(start, arms[side][-1], (0, GRIP_REACH, 0))
        assert abs(dist(shoulder, elbow) - .309) < .003 and abs(dist(elbow, palm) - .270) < .003
        assert 165 < angle_between(shoulder, elbow, palm) <= 180 and angle_between(elbow, palm, grip) > 166
        local_x = rotate(start[arms[side][-1]][1], (1, 0, 0))
        assert local_x[0] > .985, "The palms use the original overhand orientation"
    return {"maximumUpperBodyDriftMm": mm(max(drifts.values())),
            "maximumUpperBodyRotationDegrees": round(max(twists.values()), 3)}


def relative_pelvis_angle(pose, pelvis, spine):
    """Positive sagittal rotation means the top of the pelvis tips posteriorly."""
    heading_a, heading_b = (rotate(pose[joint][1], (0, 1, 0)) for joint in (pelvis, spine))
    assert abs(heading_a[0]) < .025 and abs(heading_b[0]) < .025, "Keep the curl symmetric, with no side tilt"
    return degrees(atan2(heading_a[2], heading_a[1]) - atan2(heading_b[2], heading_b[1]))


def pelvic_cloth(clip, pelvis):
    landmarks = {"front": [], "rear": []}
    for bind in clip.skin:
        if len(bind) != 1 or bind[0][0] != pelvis:
            continue
        x, y, z = bind[0][1]
        if abs(x) < .103 and -.046 < y < .115:
            if z < -.057:
                landmarks["front"].append(bind)
            elif z > .057:
                landmarks["rear"].append(bind)
    assert min(len(values) for values in landmarks.values()) > 10, "Identify real front and rear pelvis garment patches"
    return landmarks


def verify_swing_and_curl(clip, poses, legs, phases):
    ids, start = clip.indexes, poses[0]
    pelvis, spine = (ids[name] for name in ("Pelvis", "Spine"))
    reference = world(start, pelvis)
    neutral = relative_pelvis_angle(start, pelvis, spine)
    patch = pelvic_cloth(clip, pelvis)
    raise_at, curl, top, lower, reset = (phases[name] for name in ("raise", "curl", "hold", "lower", "reset"))
    tilt, hips, cloth_difference = [], [], []
    heights = {side: [] for side in SIDES}
    above_hip = {side: [] for side in SIDES}
    knee_angles = {side: [] for side in SIDES}
    ankle_depth = {side: [] for side in SIDES}
    symmetry, widths = 0., []
    for pose in poses:
        center = world(pose, pelvis)
        hips.append(center)
        assert abs(center[0] - reference[0]) < .004
        tilt.append(relative_pelvis_angle(pose, pelvis, spine) - neutral)
        front, rear = (average([skin_point(bind, pose) for bind in patch[part]]) for part in ("front", "rear"))
        cloth_difference.append(front[1] - rear[1])
        groups = {}
        for side in SIDES:
            hip, knee, ankle, toe = groups[side] = [world(pose, joint) for joint in legs[side]]
            assert abs(dist(hip, knee) - .395) < .003 and abs(dist(knee, ankle) - .365) < .003
            heights[side].append(knee[1])
            above_hip[side].append(knee[1] - hip[1])
            knee_angles[side].append(angle_between(hip, knee, ankle))
            ankle_depth[side].append(ankle[2])
        right, left = (groups[side] for side in SIDES)
        for first, last in zip(right, left, strict=True):
            symmetry = max(symmetry, dist(first, (-last[0], last[1], last[2])))
        widths.append(right[1][0] - left[1][0])

    assert symmetry < .006 and .075 < min(widths) <= max(widths) < .205, (
        "Raise the knees together and symmetrically", mm(symmetry), scaled_range(widths, 1000))
    assert max(abs(value) for value in tilt[:curl + 1]) < 5, "The initial raise occurs before the pelvic curl"
    assert 15 < tilt[top] < 38 and tilt[top] - tilt[curl] > 12, "Finish with a real posterior pelvic curl"
    assert min(tilt) > -2 and max(tilt) < tilt[top] + 1.5
    assert max(abs(value - tilt[top]) for value in tilt[top:lower + 1]) < .7
    assert max(abs(value) for value in (*tilt[:raise_at + 1], *tilt[reset:])) < .7
    assert min(b - a for a, b in pairwise(tilt[curl:top + 1])) > -.13
    assert min(a - b for a, b in pairwise(tilt[lower:reset + 1])) > -.16
    hip_rise = hips[top][1] - hips[curl][1]
    pelvic_forward = hips[curl][2] - hips[top][2]
    hem_gain = cloth_difference[top] - cloth_difference[curl]
    assert .006 < hip_rise < .070 and .026 < pelvic_forward < .112, (
        "The pelvic center visibly curls upward and forward after the initial raise", mm(hip_rise), mm(pelvic_forward))
    assert hem_gain > .025, ("The actual anterior garment rotates upward relative to the rear", mm(hem_gain))
    assert max(dist(center, reference) for center in (*hips[:raise_at + 1], *hips[reset:])) < .0025
    assert max(dist(hips[index], hips[top]) for index in range(top, lower + 1)) < .003

    reports = {}
    for side in SIDES:
        series, margin, bend, depths = (data[side] for data in (heights, above_hip, knee_angles, ankle_depth))
        assert bend[0] > 156 and bend[-1] > 156 and 55 < bend[top] < 133, "Start long and finish without straight legs"
        assert -.048 < margin[curl] < .070 and .035 < margin[top] < .29, (
            side, "Knees pass the hip line only after the first raise into the curl", mm(margin[curl]), mm(margin[top]))
        assert series[curl] - series[0] > .217 and series[top] - series[curl] > .026
        assert max(abs(value - series[top]) for value in series[top:lower + 1]) < .0025
        assert max(abs(value - series[0]) for value in (*series[:raise_at + 1], *series[reset:])) < .0025
        led = [last - first for first, last in pairwise(series[raise_at:top + 1])]
        down = [first - last for first, last in pairwise(series[lower:reset + 1])]
        assert min(*led, *down) > -.00065 and max(*led, *down) < .017, "No kick or sudden knee drop"
        assert max(down) <= 1.08 * max(led), "Lower under control after the upper hold"
        assert max(depths) - depths[0] < .026, "No heel swing behind the settled hang to generate momentum"
        reports[side] = {"kneeAboveHipAtHoldMm": mm(margin[top]), "kneeLiftMm": mm(series[top] - series[0]),
                         "additionalKneeRiseInCurlMm": mm(series[top] - series[curl]),
                         "hangAndHoldKneeAnglesDegrees": [round(bend[0], 2), round(bend[top], 2)],
                         "maximumRearwardAnkleOvershootMm": mm(max(depths) - depths[0])}
    return {"legs": reports, "maximumBilateralJointErrorMm": mm(symmetry), "kneeSpacingMm": scaled_range(widths, 1000),
            "posteriorPelvicCurlDegrees": round(tilt[top], 3), "anteriorHemRiseRelativeToRearMm": mm(hem_gain),
            "additionalHipRiseInCurlMm": mm(hip_rise), "additionalHipAdvanceInCurlMm": mm(pelvic_forward)}


def verify_lower_surfaces(clip, poses, faces, rigid, legs, arms, floor):
    ids = clip.indexes
    # The articulated toe node can be a marker in this footwear, with the
    # full visible shoe attached to its ankle joint.
    shoes = {side: {joint: rigid[joint] for joint in legs[side][-2:] if rigid.get(joint)} for side in SIDES}
    assert all(sum(len(points) for points in limb.values()) > 22 for limb in shoes.values()), "Measure rendered footwear"
    clearance, spacing = [], []
    torso_joints = {ids["Spine"], ids["Neck"], ids["Head"], *(joint for limb in arms.values() for joint in limb)}
    torso_faces, torso_points = surface_faces(clip, faces, torso_joints)
    leg_joints = {joint for limb in legs.values() for joint in limb}
    leg_faces, leg_points = surface_faces(clip, faces, leg_joints)

    for sample, pose in enumerate(poses):
        clearance.append(min(lowest_point(pose, joint, points) - floor for limb in shoes.values() for joint, points in limb.items()))
        inside_shoe = {}
        for side, sign in zip(SIDES, (1, -1), strict=True):
            inside_shoe[side] = min(sign * world(pose, joint, point)[0]
                                    for joint, points in shoes[side].items() for point in points)
        between = sum(inside_shoe.values())
        assert -.0008 < between < .085, ("The two rendered shoes stay close without crossing", sample / SAMPLE_RATE, mm(between))
        spacing.append(between)

        # A joined hip seam is excluded. The two independent distal-leg and
        # torso shells must miss one another, even at the high knee curl.
        torso = {index: skin_point(clip.skin[index], pose) for index in torso_points}
        leg = {index: skin_point(clip.skin[index], pose) for index in leg_points}
        low_chest = min(point[1] for point in torso.values())
        high_legs = max(point[1] for point in leg.values())
        if low_chest > high_legs:
            continue
        fixtures = [triangle(tuple(torso[index] for index in face)) for face in torso_faces
                    if min(torso[index][1] for index in face) <= high_legs]
        branch = handle_branch(fixtures)
        for face in leg_faces:
            if max(leg[index][1] for index in face) >= low_chest:
                assert not handle_intersection(triangle(tuple(leg[index] for index in face)), branch, .0002), (
                    "Distal legs cannot pass through the chest or arms", sample / SAMPLE_RATE, face)
    assert min(clearance) > .070, ("Actual shoe geometry clears the floor throughout", mm(min(clearance)))
    return {"minimumShoeFloorClearanceMm": mm(min(clearance)), "insideShoeSpacingMm": scaled_range(spacing, 1000)}


def verify_cameras(clip, poses, station, blended):
    asset, ids = clip.asset, clip.indexes
    assert {node["name"] for node in asset.model["nodes"] if "camera" in node} == set(CAMERAS.values())
    rigid = clip.vertices + [(ids[FRAME], point) for point in station]
    bounds = camera_bounds(asset, clip.tracks, rigid, ids, CAMERAS, duration=DURATION, weighted=blended)
    rays, margins = {}, {}
    for key, name in CAMERAS.items():
        index = ids[name]
        node = asset.model["nodes"][index]
        projection = asset.model["cameras"][node["camera"]]["orthographic"]
        center, rotation = poses[0][index]
        direction = rays[key] = rotate(rotation, (0, 0, -1))
        assert not any(target == index for target, _ in clip.tracks)
        for pose in poses[::3]:
            for name in (BAR, "Head", "Pelvis", "Palm.R", "Shoe.L"):
                depth = sum(ray * (point - origin) for ray, point, origin in zip(direction, world(pose, ids[name]), center))
                assert projection["znear"] < depth < projection["zfar"]
        left, bottom, right, top = (bounds[key][edge] for edge in ("left", "bottom", "right", "top"))
        margin = min(projection["xmag"] + min(left, -right), projection["ymag"] + min(bottom, -top))
        assert margin > .018, ("The entire rack and avatar fit in the rendered view", key, mm(margin))
        margins[key] = mm(margin)
    front, side, extra = (rays[key] for key in ("front", "side", "extra"))
    assert front[2] > .96 and abs(front[0]) < .12, "Front resolves both grips and leg symmetry"
    assert side[0] < -.89 and .04 < side[2] < .43, "Side shows the knee motion and pelvic curl"
    assert extra[0] < -.37 and extra[2] > .38, "Three-quarter shows depth and the leg path"
    return bounds, margins


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=19, smooth_skin=True, frame_rate=FPS)
    asset, ids = clip.asset, clip.indexes
    extras = next(node["extras"] for node in asset.model["nodes"]
                  if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert extras["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in extras["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in extras["coach"].values())
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    faces = mesh_faces(clip)
    rigid = vertices_by_joint(clip.vertices)
    arms = {side: [ids[f"{name}.{side}"] for name in ARM] for side in SIDES}
    legs = {side: [ids[f"{name}.{side}"] for name in LEG] for side in SIDES}
    poses = [asset.sample(clip.tracks, sample / SAMPLE_RATE) for sample in range(round(SAMPLE_RATE * DURATION) + 1)]
    phases = {name: round(seconds * SAMPLE_RATE) for name, seconds in PHASES.items()}
    radius, station = bar_geometry(clip, rigid)
    members = station_boxes(clip)
    floor = verify_station(clip, poses, station, ids[BAR], rigid, members)
    visibility = side_knee_occlusion(clip, poses, members)
    upper = stable_hang(clip, poses, arms)
    motion = verify_swing_and_curl(clip, poses, legs, phases)
    contacts = verify_grip_and_bar_clearance(clip, poses, faces, rigid, ids[BAR], arms, radius)
    lower = verify_lower_surfaces(clip, poses, faces, rigid, legs, arms, floor)
    bounds, margins = verify_cameras(clip, poses, station, blended)
    compressed_size = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed_size < 150 * 1024, ("The clip must fit the serving budget", compressed_size)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "gzipBytes": compressed_size, "sha256": asset.digest,
            "animationSamples": len(clip.poses), "contactSamples": len(poses), "cameraMarginMm": margins,
            "attachedShaftEnds": 2, **visibility, **upper, **motion, **contacts, **lower, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
