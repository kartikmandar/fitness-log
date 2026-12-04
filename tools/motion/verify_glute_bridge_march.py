"""Verify planted contact, opposed bent-knee marches and the three exported views.

Technique references:
https://sportsrehab.ucsf.edu/sites/g/files/tkssra10961/files/doc/Core_Strengthening_Basics_Protocol_Nov2025.pdf#page=2
https://www.navyfitness.org/modules/media/?__cb=636310530516200000&do=download&id=6a1ab6c0-292d-4ba9-a6d8-449535d39836#page=5
"""

import argparse
import gzip
import json
from itertools import pairwise
from math import ceil, dist, hypot
from pathlib import Path

from verify_dumbbell_bench_press import world
from verify_dumbbell_floor_press import area_near_floor, support_faces
from verify_high_bar_back_squat import visible_depth
from verify_incline_push_up import footprint
from verify_kettlebell_swing import (
    boxes_overlap,
    handle_branch,
    handle_intersection,
    ranges,
    triangle,
)
from verify_machine_chest_press import oriented_angle
from verify_negative_pull_up import skinned_points
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate
from verify_quad_set import mesh_data
from verify_side_lunge import difference, dot, leg_surface

DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/glute-bridge-march.glb"
MOTION_ID = "fitnesslog-bent-knee-glute-bridge-march"
DURATION, FRAME_RATE, CONTACT_RATE = 8.8, 30, 120
RAISE_END, LEFT_REPLANT = 1.65, 6.75
PHASES = {"setup": 0.0, "raise": .4, "lift_right": 1.90, "hold_right": 2.90, "return_right": 3.25,
          "switch_left": 4.15, "lift_left": 4.5, "hold_left": 5.5, "return_left": 5.85, "lower": 7.10,
          "reset": 8.32}
MARCHES = {"R": (1.90, 2.90, 3.25, 4.15), "L": (4.50, 5.50, 5.85, LEFT_REPLANT)}
CAMERAS = {"front": "Front · overhead", "side": "Side · right", "extra": "Three-quarter · right"}
SIDES = ("R", "L")


def sample_number(time):
    return round(time * CONTACT_RATE)


def find_vertices(clip, names, minimum_axial=None):
    joints = {clip.indexes[name] for name in names}
    return {i for i, bind in enumerate(clip.skin)
            if any(joint in joints and weight >= .50 and (minimum_axial is None or local[1] >= minimum_axial)
                   for joint, local, weight in bind)}


def verify_support(clip, poses, faces, mat, mat_points):
    initial = poses[0]
    neutral = skinned_points(clip.skin, initial)
    (left, right), (near, far) = footprint(mat_points)
    assert abs(max(point[1] for point in mat_points)) < 1e-5
    assert (right - left) > .72 and (far - near) > 1.65
    region = (((0, 1, 0), .001), ((1, 0, 0), right), ((-1, 0, 0), -left),
              ((0, 0, 1), far), ((0, 0, -1), -near))

    head = find_vertices(clip, ("Head",))
    back = find_vertices(clip, ("Spine",), .39)
    head_faces, back_faces = support_faces(faces, head), support_faces(faces, back)
    # Split the upper-back contact about the midline, so one shoulder cannot stand in for two.
    contact_planes = {"head": region, "back.R": (*region, ((-1, 0, 0), 0)),
                      "back.L": (*region, ((1, 0, 0), 0))}
    feet, sole_areas = {}, {}
    for side in SIDES:
        shoe = find_vertices(clip, (f"Shoe.{side}", f"Toe contact.{side}"))
        sole_faces = support_faces(faces, shoe)
        div = world(initial, clip.indexes[f"Shoe.{side}"])[2] + .035
        contact = {"heel": (*region, ((0, 0, -1), -div)), "forefoot": (*region, ((0, 0, 1), div))}
        patches = {name: area_near_floor(neutral, sole_faces, planes) for name, planes in contact.items()}
        assert min(patches.values()) > .0012, (side, patches, "Separate broad heel and ball patches")
        planted = {i for i in shoe if abs(neutral[i][1]) < .001}
        assert any(neutral[i][2] > div for i in planted) and any(neutral[i][2] < div for i in planted)
        feet[side] = shoe, planted
        sole_areas.update({f"{name}.{side}": round(area * 1_000_000, 1) for name, area in patches.items()})

    contacts = dict.fromkeys(contact_planes, float("inf"))
    held_shoe = dict.fromkeys(SIDES, float("inf"))
    floor_min = float("inf")
    head_drift = foot_drift = stop_drift = 0.0
    hold_shapes = {side: skinned_points(clip.skin, poses[sample_number(times[1])])
                   for side, times in MARCHES.items()}
    legs = {side: leg_surface(clip, faces, {clip.indexes[f"{part}.{side}"]
                                          for part in ("Thigh", "Shin", "Shoe", "Toe contact")})
            for side in SIDES}
    distal = {side: leg_surface(clip, faces, {clip.indexes[f"{part}.{side}"]
                                            for part in ("Shin", "Shoe", "Toe contact")})
              for side in SIDES}
    arm_and_torso = find_vertices(clip, ("Pelvis", "Spine", "Neck", "Head", *(f"{part}.{side}"
                                                                        for side in SIDES for part in
                                                                        ("Upper arm", "Forearm", "Palm"))))
    core_faces = [face for face in faces if arm_and_torso.issuperset(face)]
    core_vertices = {index for face in core_faces for index in face}
    for frame, pose in enumerate(poses):
        assert pose[mat.index] == initial[mat.index]
        time = frame / CONTACT_RATE
        points = skinned_points(clip.skin, pose)
        floor_min = min(floor_min, *(point[1] for point in points))
        head_drift = max(head_drift, *(dist(points[index], neutral[index]) for index in head))
        for key, planes in contact_planes.items():
            support = area_near_floor(points, head_faces if key == "head" else back_faces, planes)
            contacts[key] = min(contacts[key], support)

        airborne = None
        for side, (start, hold, release, replant) in MARCHES.items():
            shoe, planted = feet[side]
            if not start < time < replant:
                foot_drift = max(foot_drift, *(dist(points[index], neutral[index]) for index in planted))
            else:
                assert airborne is None, (time, "The march must never move both support feet at once")
                airborne = side
            if hold <= time <= release:
                held_shoe[side] = min(held_shoe[side], *(points[index][1] for index in shoe))
                stop_drift = max(stop_drift, *(dist(a, b) for a, b in zip(points, hold_shapes[side], strict=True)))
        if airborne is None:
            continue
        opposite = "L" if airborne == "R" else "R"
        check_shells(points, *legs[airborne], *legs[opposite], time, "opposite leg")
        check_shells(points, *distal[airborne], core_faces, core_vertices, time, "torso or arm")
    assert floor_min > -.001, (floor_min, "No part of the actual avatar can penetrate the mat")
    assert head_drift < .001 and foot_drift < .001 and stop_drift < .001, (head_drift, foot_drift, stop_drift)
    assert contacts["head"] > .00015
    # In the shared bridge form the rolling back remains supported over
    # at least 150 mm². Verify that neither half can vanish behind that sum.
    back_areas = contacts["back.R"], contacts["back.L"]
    assert sum(back_areas) > .00015 and min(back_areas) > .000075, contacts
    assert min(held_shoe.values()) > .21, held_shoe
    return {
        "plantedSolePatchesMm2": sole_areas, "plantedFootMaximumDriftMm": round(1000 * foot_drift, 3),
        "minimumContactAreasMm2": {key: round(1_000_000 * area, 1) for key, area in contacts.items()},
        "headMaximumDriftMm": round(1000 * head_drift, 3), "holdMaximumDriftMm": round(1000 * stop_drift, 3),
        "minimumHeldShoeHeightMm": {side: round(1000 * height, 3) for side, height in held_shoe.items()},
        "minimumSkinClearanceMm": round(1000 * floor_min, 3),
    }


def check_shells(points, moving_faces, moving_indices, fixed_faces, fixed_indices, time, label):
    moving_bounds = ranges(points[index] for index in moving_indices)
    fixed_bounds = ranges(points[index] for index in fixed_indices)
    if not boxes_overlap(moving_bounds, fixed_bounds, 0):
        return
    candidates = [triangle(tuple(points[index] for index in face)) for face in fixed_faces]
    relevant = [item for item in candidates if boxes_overlap(item.limits, moving_bounds, 0)]
    if not relevant:
        return
    branch = handle_branch(relevant)
    for face in moving_faces:
        probe = triangle(tuple(points[index] for index in face))
        assert not handle_intersection(probe, branch, 0), (time, label, face, "Rendered leg shells intersect")


def measure_marches(clip, poses):
    ids = clip.indexes
    top = poses[sample_number(RAISE_END)]
    torso = ("Pelvis", "Spine", "Upper arm.R", "Upper arm.L", "Thigh.R", "Thigh.L")
    plateau = poses[sample_number(RAISE_END):sample_number(PHASES["lower"]) + 1]
    movement = max(dist(pose[ids[name]][0], top[ids[name]][0]) for name in torso for pose in plateau)
    rotation = max(oriented_angle(pose[ids[name]][1], top[ids[name]][1])
                   for name in ("Pelvis", "Spine") for pose in plateau)
    assert movement < .001 and rotation < .25, (movement, rotation, "Hips and braced shoulders remain fixed")
    pelvis = [world(pose, ids["Pelvis"]) for pose in poses]
    hip_rise = pelvis[sample_number(RAISE_END)][1] - pelvis[0][1]
    assert .14 < hip_rise < .18, hip_rise
    raised = sample_number(RAISE_END)
    lower = sample_number(PHASES["lower"])
    heights = [point[1] for point in pelvis]
    assert all(b >= a - .00005 for a, b in pairwise(heights[:raised + 1]))
    assert all(b <= a + .00005 for a, b in pairwise(heights[lower:]))
    next_exported_sample = ceil(PHASES["reset"] * FRAME_RATE) / FRAME_RATE
    reset = sample_number(next_exported_sample)
    resting_pelvis = pelvis[:sample_number(PHASES["raise"]) + 1] + pelvis[reset:]
    assert all(dist(point, pelvis[0]) < .001 for point in resting_pelvis)
    for pose in poses:
        pelvis_across = rotate(pose[ids["Pelvis"]][1], (1, 0, 0))
        assert abs(pelvis_across[1]) < .01 and abs(pelvis_across[2]) < .01, "Keep left/right hips level and square"
        pelvis_axis, spine_axis = (rotate(pose[ids[name]][1], (0, 1, 0)) for name in ("Pelvis", "Spine"))
        assert dot(pelvis_axis, spine_axis) > .9999, "Bridge comes from hip extension without a lumbar hinge"

    leg_names = ("Thigh", "Shin", "Shoe")
    bends, thigh_turns, held_angles, mirror_error = {}, {}, {}, 0.0
    for side in SIDES:
        rules = [sample_number(t) for t in MARCHES[side]]
        begin, hold, release, replant = rules
        limb = [ids[f"{part}.{side}"] for part in leg_names]
        leg = [tuple(world(pose, joint) for joint in limb) for pose in poses]
        for hip, knee, ankle in leg:
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            assert max(abs(hip[0] - knee[0]), abs(knee[0] - ankle[0])) < .003, "Do not swing across the midline"
        bends_moving = [angle_between(*landmarks) for landmarks in leg[begin:replant + 1]]
        bends[side] = [round(min(bends_moving), 2), round(max(bends_moving), 2)]
        hip, knee, _ = leg[hold]
        thigh = difference(knee, hip)
        thigh_turn = angle_between(leg[begin][1], hip, knee)
        thigh_turns[side] = round(thigh_turn, 2)
        assert 56 < thigh_turn < 66
        assert thigh[1] > .370 and hypot(thigh[0], thigh[2]) < .09, (side, thigh, "Lift toward an upright thigh")
        held_angles[side] = round(angle_between(*leg[hold]), 2)
        assert 89 < min(bends_moving) < max(bends_moving) < 105 and max(bends_moving) - min(bends_moving) < 8, bends
        assert 90 < held_angles[side] < 98
        knee_y = [position[1][1] for position in leg]
        assert all(b >= a - .000025 for a, b in pairwise(knee_y[begin:hold + 1]))
        assert all(b <= a + .000025 for a, b in pairwise(knee_y[release:replant + 1]))
        assert dist(leg[begin][1], leg[replant][1]) < .001 and dist(leg[begin][2], leg[replant][2]) < .001
        other = "L" if side == "R" else "R"
        working_hip = angle_between(*(world(poses[hold], ids[f"{part}.{other}"])
                                     for part in ("Upper arm", "Thigh", "Shin")))
        assert 155 < working_hip < 179, (side, working_hip, "Raised hip keeps the support thigh aligned with the trunk")

    begin, _, _, end = (sample_number(time) for time in MARCHES["R"])
    offset = sample_number(MARCHES["L"][0] - MARCHES["R"][0])
    for frame in range(begin, end + 1):
        for part in (*leg_names, "Toe contact"):
            x, y, z = world(poses[frame], ids[f"{part}.R"])
            mirror_error = max(mirror_error, dist((-x, y, z), world(poses[frame + offset], ids[f"{part}.L"])))
    assert mirror_error < .001, (mirror_error, "Both sides trace the same pose and timing")
    return {"peakHipRiseMm": round(1000 * hip_rise, 3), "maximumRaisedTrunkDriftMm": round(1000 * movement, 3),
            "maximumRaisedPelvisRotationDegrees": round(rotation, 4), "maximumMirrorErrorMm": round(1000 * mirror_error, 3),
            "thighTurnDegrees": thigh_turns, "movingKneeAngleRangeDegrees": bends, "heldKneeAngleDegrees": held_angles,
            "holdSeconds": {side: round(times[2] - times[1], 3) for side, times in MARCHES.items()}}


def visibility_regions(clip, points, pose, raised):
    planted = "L" if raised == "R" else "R"
    support = world(pose, clip.indexes[f"Shoe.{planted}"])
    knee = world(pose, clip.indexes[f"Shin.{raised}"])
    shoe = world(pose, clip.indexes[f"Shoe.{raised}"])
    hip = world(pose, clip.indexes[f"Thigh.{raised}"])
    targets = {
        "supportHeel": ((f"Shoe.{planted}", f"Toe contact.{planted}"),
                        lambda p: .006 < p[1] < .055 and p[2] > support[2] + .030),
        "supportForefoot": ((f"Shoe.{planted}", f"Toe contact.{planted}"),
                            lambda p: .006 < p[1] < .055 and p[2] < support[2] - .060),
        "raisedKnee": ((f"Thigh.{raised}", f"Shin.{raised}"), lambda p: dist(p, knee) < .11),
        "raisedShoe": ((f"Shoe.{raised}", f"Toe contact.{raised}"), lambda p: dist(p, shoe) < .17),
        "raisedHip": (("Pelvis", f"Thigh.{raised}"),
                      lambda p: p[1] > hip[1] and dist(p, hip) < .11),
    }
    regions = {}
    for key, (joints, select) in targets.items():
        vertices = find_vertices(clip, joints)
        unique = {tuple(round(value, 6) for value in points[index]): index
                  for index in vertices if select(points[index])}
        assert len(unique) >= 16, (key, len(unique), "Use distinct visible surfaces from the actual mesh")
        regions[key] = tuple(unique.values())
    return regions


def verify_views(clip, poses, mat, mat_points, faces):
    asset, ids, initial = clip.asset, clip.indexes, poses[0]
    assert {node["name"] for node in asset.model["nodes"] if "camera" in node} == set(CAMERAS.values())
    blended = [bind for bind in clip.skin if len(bind) > 1]
    assert len(blended) > 700, "Keep weighted knee, hip and shoulder seams"
    bounds = camera_bounds(asset, clip.tracks, clip.vertices + [(mat.index, local) for local in mat.positions],
                           ids, CAMERAS, duration=DURATION, weighted=blended)
    views, margins, sightings = {}, {}, {}
    for key, name in CAMERAS.items():
        index = ids[name]
        node = asset.model["nodes"][index]
        view = asset.model["cameras"][node["camera"]]["orthographic"]
        assert abs(view["xmag"] - view["ymag"]) < .00004 and not any(target == index for target, _ in clip.tracks)
        center, rotation = initial[index]
        axes = [rotate(rotation, axis) for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]
        views[key] = center, axes
        edges = bounds[key]
        margin = min(view["xmag"] + min(edges["left"], -edges["right"]),
                     view["ymag"] + min(edges["bottom"], -edges["top"]))
        assert margin > .018, (key, margin, "Show the complete actual mat and body within the physical camera")
        margins[key] = round(1000 * margin, 3)
        landmarks = [world(pose, joint) for pose in poses[::12] for joint in clip.joints] + mat_points
        assert all(view["znear"] < dot(axes[2], difference(center, point)) < view["zfar"] for point in landmarks)
        sightings[key] = {}
    front, side, diagonal = (views[key][1][2] for key in CAMERAS)
    assert front[1] > .995 and side[0] > .98 and .03 < side[1] < .14 and abs(side[2]) < .03
    assert diagonal[0] > .55 and diagonal[1] > .23 and diagonal[2] > .30

    for side, (_, hold, stop, _) in MARCHES.items():
        pose = poses[sample_number((hold + stop) / 2)]
        mesh = skinned_points(clip.skin, pose)
        regions = visibility_regions(clip, mesh, pose, side)
        for key, (center, axes) in views.items():
            def project(point, center=center, axes=axes):
                offset = difference(point, center)
                return tuple(dot(axis, offset) for axis in axes)

            projected = [project(point) for point in mesh]
            mat_projected = [project(point) for point in mat_points]
            blockers = ([tuple(projected[index] for index in face) for face in faces]
                        + [tuple(mat_projected[index] for index in face) for face in mat.faces])
            counts = sightings[key][side] = {}
            for label, vertices in regions.items():
                nearest = sorted(vertices, key=lambda index: projected[index][2], reverse=True)[:22]
                counts[label] = sum(visible_depth(projected[index], blockers) for index in nearest)
    for side in SIDES:
        assert min(sightings["front"][side][label] for label in ("raisedHip", "raisedKnee", "raisedShoe")) >= 8, sightings
        profile_landmarks = ("raisedKnee", "raisedShoe", "supportHeel", "supportForefoot")
        assert min(sightings["side"][side][label] for label in profile_landmarks) >= 8, sightings
        assert min(sightings["extra"][side][label] for label in ("supportHeel", "supportForefoot", "raisedKnee")) >= 8, sightings
    return bounds, margins, sightings


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True, frame_rate=FRAME_RATE)
    asset = clip.asset
    extras = next(node["extras"] for node in asset.model["nodes"]
                  if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert extras["form_review"] == "Source-referenced original bent-knee bridge march illustration"
    assert extras["form_reference"].endswith("Core_Strengthening_Basics_Protocol_Nov2025.pdf#page=2")
    assert {name: phase["start"] for name, phase in extras["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in extras["coach"].values())
    assert len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0)) < 150 * 1024
    poses = [asset.sample(clip.tracks, frame / CONTACT_RATE) for frame in range(sample_number(DURATION) + 1)]
    mat = mesh_data(clip, "Exercise mat")
    mat_points = [world(poses[0], mat.index, point) for point in mat.positions]
    faces = mesh_faces(clip)
    motion = measure_marches(clip, poses)
    bounds, margins, sightings = verify_views(clip, poses, mat, mat_points, faces)
    support = verify_support(clip, poses, faces, mat, mat_points)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "sha256": asset.digest, "durationSeconds": DURATION,
            "animationSamples": len(clip.poses), "contactSamples": len(poses), **motion, **support,
            "cameraMarginMm": margins, "visibleLandmarks": sightings}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
