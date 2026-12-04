#!/usr/bin/env python3
"""Verify the exported high-plank mountain climber with airborne drive feet.

Technique references:
https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/996.yaml
https://www.acefitness.org/resources/everyone/blog/5602/10-minute-core-workout/
https://www.acefitness.org/resources/pros/expert-articles/4919/summer-boot-camp-core-workout/
Segment estimates: de Leva, J Biomech 29 (1996) 1223–1230, Table 4,
https://doi.org/10.1016/0021-9290(95)00178-6
"""

import argparse
from dataclasses import dataclass
import gzip
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_barbell_hip_thrust import skin_faces
from verify_dumbbell_bench_press import world
from verify_dumbbell_goblet_squat import clip_polygon, support_area
from verify_flat_barbell_bench_press import prop_geometry
from verify_forearm_plank import knee_contact_geometry
from verify_hinge import verify_hinge_skin
from verify_kettlebell_swing import handle_branch, handle_intersection, triangle
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point, vertices_by_joint
from verify_reverse_crunch import mm
from verify_side_lunge import average, difference, dot, scaled_range, verify_surface_clearance
from verify_single_leg_romanian_deadlift import ground_point, lerp, support_margin, support_outline


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/mountain-climbers.glb"
MOTION_ID = "openbody-mountain-climber"
MAT = "Mountain climber training mat"
FPS, DURATION = 60, 4.6
PHASES = {"setup": 0, "drive_right": .42, "switch_left": .98, "switch_right": 1.76, "switch_left_again": 2.54,
          "reset": 3.44}
PEAKS = (("R", .91), ("L", 1.69), ("R", 2.47), ("L", 3.25))
CAMERAS = {"front": "Front · elevated", "side": "Side · slightly forward", "extra": "Three-quarter · right"}
ARMS = ("Upper arm", "Forearm", "Palm")
LEGS = ("Thigh", "Shin", "Shoe", "Toe contact")
SIDES = ("R", "L")
GROUND_SLOP = .0012
CONTACT_BAND = .0018
MIN_TOE_AREA = .00032


def floor_patch(points, faces):
    """Clip actual surface triangles to a shallow band above the floor."""
    area = 0.
    contact = []
    for face in faces:
        triangle = tuple(points[index] for index in face)
        if min(point[1] for point in triangle) >= CONTACT_BAND:
            continue
        patch = clip_polygon(triangle, (((0, 1, 0), CONTACT_BAND),))
        weight = support_area(patch)
        if weight > 1e-8:
            area += weight
            contact.extend(ground_point(point) for point in patch)
    return area, contact


def fixed_hands(clip, poses, faces, arms):
    planted, report = {}, {}
    start = poses[0]
    for side, arm in arms.items():
        palm = arm[-1]
        patch, indexes = skin_faces(clip, faces, {palm})
        points = {index: skin_point(clip.skin[index], start) for index in indexes}
        area, contact = floor_patch(points, patch)
        assert area > .003 and min(point[1] for point in points.values()) > -GROUND_SLOP, (
            side, "Each actual palm carries broad contact", round(1e6 * area))
        across, front = zip(*contact, strict=True)
        assert max(across) - min(across) >= .063 and max(front) - min(front) >= .080, (
            side, "Spread palm and finger contact beyond a single fingertip")
        # Compare actual mesh positions after each joint transformation,
        # avoiding any inference from only the wrist's world origin.
        close = [index for index, point in points.items() if point[1] < CONTACT_BAND]
        drift = max(dist(skin_point(clip.skin[index], pose), points[index]) for pose in poses for index in close)
        assert drift < .0014, (side, "Keep the whole hand planted during each exchange", mm(drift))
        planted[side] = contact
        report[side] = {"palmAreaMm2": round(1e6 * area, 1), "maximumPalmDriftMm": mm(drift),
                        "palmWidthMm": mm(max(across) - min(across)), "palmLengthMm": mm(max(front) - min(front))}
    return planted, report


@dataclass(frozen=True)
class FootShell:
    shoe: int
    toe: int
    indexes: set
    toe_faces: list
    heel: tuple
    rear_window: tuple


@dataclass(frozen=True)
class FootState:
    bottom: float
    heel: float
    toe_depth: float
    area: float
    points: list

    @property
    def supported(self):
        return self.bottom < CONTACT_BAND and self.area >= MIN_TOE_AREA


def shoe_shells(clip, poses, faces, legs):
    shells = {}
    start = poses[0]
    for side, leg in legs.items():
        shoe, toe = leg[-2:]
        _, indexes = skin_faces(clip, faces, {shoe, toe})
        toe_faces, _ = skin_faces(clip, faces, {toe})
        assert len(toe_faces) >= 30, "The forefoot has substantial independent modeled area"
        # Select the actual rear shell in the ankle bone's longitudinal
        # coordinates, away from the flexing forefoot and ankle seam.
        heel = tuple(index for index in indexes if len(clip.skin[index]) == 1 and
                     clip.skin[index][0][0] == shoe and clip.skin[index][0][1][1] < -.024)
        assert len(heel) >= 12, (side, "Recover genuine mesh heel vertices", len(heel))
        points = {index: skin_point(clip.skin[index], start) for index in indexes}
        area, support = floor_patch(points, toe_faces)
        assert area > .0008, (side, "The initial rear forefoot starts on the floor", round(area * 1e6, 1))
        depth = [z for _, z in support]
        shells[side] = FootShell(shoe, toe, indexes, toe_faces, heel, (min(depth) - .035, max(depth) + .035))
    return shells


def observe_foot(clip, shell, pose):
    points = {index: skin_point(clip.skin[index], pose) for index in shell.indexes}
    area, support = floor_patch(points, shell.toe_faces)
    return FootState(min(point[1] for point in points.values()),
                     min(points[index][1] for index in shell.heel),
                     world(pose, shell.toe)[2], area, support)


def verify_floor_timing(clip, poses, shells):
    states = {side: [observe_foot(clip, shell, pose) for pose in poses] for side, shell in shells.items()}
    margins = {side: {"lowestShoeMm": mm(min(foot.bottom for foot in values)),
                      "lowestHeelMm": mm(min(foot.heel for foot in values))}
               for side, values in states.items()}
    for side, values in states.items():
        shell = shells[side]
        for sample, foot in enumerate(values):
            assert foot.bottom > -GROUND_SLOP and foot.heel > .011, (
                side, "The articulated shoe and heel clear the floor during travel", sample / FPS, mm(foot.bottom), mm(foot.heel))
            if foot.supported:
                depth = average(foot.points)[1]
                assert shell.rear_window[0] <= depth <= shell.rear_window[1] and foot.heel > .035, (
                    side, "Only the heel-raised rear forefoot plants; never step onto the leading shoe", sample / FPS, mm(depth))
            if foot.toe_depth < values[0].toe_depth - .14:
                assert foot.bottom > .012 and not foot.supported, (
                    side, "The entire shoe stays off the floor whenever it drives forward", sample / FPS, mm(foot.bottom))
        assert all(foot.supported for foot in (*values[:round(PHASES["drive_right"] * FPS)], *values[-12:])), (
            side, "Both real forefeet bookend the high plank")
        margins[side]["supportToeAreaMm2"] = scaled_range([foot.area for foot in values if foot.supported], 1e6)

    gap_runs, open_start = [], None
    for sample, (right, left) in enumerate(zip(states["R"], states["L"], strict=True)):
        if not right.supported and not left.supported:
            open_start = sample if open_start is None else open_start
        elif open_start is not None:
            gap_runs.append((open_start, sample))
            open_start = None
    assert open_start is None, "Finish with both shoes supported"
    assert len(gap_runs) == 3, ("Show three brief airborne exchanges between the four drives", gap_runs)
    for (first, last), (_, previous), (_, following) in zip(gap_runs, PEAKS, PEAKS[1:]):
        assert previous < first / FPS < last / FPS < following and (last - first) / FPS < .24, (
            "The double-airborne interval is brief and between consecutive drives", first / FPS, last / FPS)
    return states, margins, [[round(first / FPS, 4), round(last / FPS, 4)] for first, last in gap_runs]


def verify_knees(clip, poses, faces, arms, legs, feet):
    ids = clip.indexes
    start = poses[0]
    knee_bind = {side: knee_contact_geometry(clip, side) for side in SIDES}
    assert all(len(points) >= 55 for points in knee_bind.values())
    true_knee_floor = {side: [] for side in SIDES}
    leg_bends = {side: [] for side in SIDES}
    positions = {side: [] for side in SIDES}
    reach = {side: [] for side in SIDES}
    torso_pitches, pelvis_positions = [], []
    elbow_angles = {side: [] for side in SIDES}
    palm_depths = {side: [] for side in SIDES}
    trunk_faces, trunk_ids = skin_faces(clip, faces, {ids["Spine"]})
    for sample, pose in enumerate(poses):
        hip_center = world(pose, ids["Pelvis"])
        neckline = world(pose, ids["Neck"])
        head = world(pose, ids["Head"])
        torso = difference(neckline, hip_center)
        axis = tuple(value / hypot(*torso) for value in torso)
        assert angle_between(hip_center, neckline, head) > 160, "Head stays in line with the trunk"
        assert dot(rotate(pose[ids["Pelvis"]][1], (0, 1, 0)), axis) > .973, "Keep the torso braced without collapsing the waist"
        pitch = degrees(atan2(torso[1], -torso[2]))
        torso_pitches.append(pitch)
        pelvis_positions.append(hip_center)

        for side in SIDES:
            shoulder, elbow, palm = (world(pose, joint) for joint in arms[side])
            angle = angle_between(shoulder, elbow, palm)
            assert 158 < angle < 180.1 and abs(dist(shoulder, elbow) - .309) < .003 and abs(dist(elbow, palm) - .270) < .003, (
                side, "Long arms remain grounded with their original segment lengths", sample / FPS, angle)
            elbow_angles[side].append(angle)
            shoulder_palm = hypot(shoulder[0] - palm[0], shoulder[2] - palm[2])
            assert shoulder_palm < .112, (side, "Keep shoulders stacked over the wrist", sample / FPS, mm(shoulder_palm))
            palm_depths[side].append(shoulder_palm)

            hip, knee, ankle = position = tuple(world(pose, joint) for joint in legs[side][:3])
            assert abs(dist(hip, knee) - .395) < .003 and abs(dist(knee, ankle) - .365) < .003, (
                side, "The knee drive preserves the physical thigh and shin lengths", sample / FPS)
            positions[side].append(position)
            actual_floor = min(skin_point(bind, pose)[1] for bind in knee_bind[side])
            assert actual_floor > .035, (side, "The actual knee skin stays well clear of the floor", sample / FPS, mm(actual_floor))
            true_knee_floor[side].append(actual_floor)
            leg_bends[side].append(180 - angle_between(*position))
            reach[side].append(dot(difference(knee, hip), axis))

        assert abs(positions["R"][-1][0][1] - positions["L"][-1][0][1]) < .043, "No large hip rotation during the switch"

    hip_rise = max(point[1] for point in pelvis_positions) - pelvis_positions[0][1]
    assert -5 < min(torso_pitches) <= max(torso_pitches) < 33 and max(torso_pitches) - min(torso_pitches) < 12
    assert hip_rise < .113 and max(abs(point[0]) for point in pelvis_positions) < .048, (
        "Keep pelvis height stable instead of piking or rocking side to side", mm(hip_rise))
    for pose in (start, poses[-1]):
        shoulder = average([world(pose, arm[0]) for arm in arms.values()])
        for side in SIDES:
            hip, knee, ankle = (world(pose, joint) for joint in legs[side][:3])
            assert angle_between(shoulder, hip, ankle) > 158 and angle_between(hip, knee, ankle) > 157, (
                side, "Start and finish in the same straight high plank")

    peaks = []
    starts = [0, *(round(time * FPS) for _, time in PEAKS), len(poses) - 1]
    for index, (driving, time) in enumerate(PEAKS, start=1):
        behind = "L" if driving == "R" else "R"
        target = round(time * FPS)
        window = range(target - 6, target + 7)
        crest = max(window, key=lambda sample: reach[driving][sample])
        assert abs(crest - target) <= 5, (driving, "Drive reaches its fullest point at its phase", crest / FPS, time)
        assert reach[driving][crest] - reach[driving][0] > .45 and reach[driving][crest] > .09, (
            driving, "The knee drives well forward from the hips toward the chest", time,
            mm(reach[driving][crest]), mm(reach[driving][crest] - reach[driving][0]))
        assert 70 < leg_bends[driving][crest] < 153 and leg_bends[behind][crest] < 34, (
            driving, "Bend the advancing leg while the back leg stays long", time, leg_bends[driving][crest], leg_bends[behind][crest])
        free = feet[driving][crest]
        assert free.bottom > .025 and free.area < .00004 and feet[behind][crest].supported, (
            driving, "The forward shoe floats while the opposite toe is planted", time, mm(free.bottom))
        assert max(reach[driving][starts[index - 1]], reach[driving][starts[index + 1]]) < reach[driving][crest] - .35, (
            driving, "Each arm-supported drive genuinely alternates", time)
        peaks.append({"side": driving, "timeSeconds": round(crest / FPS, 4),
                      "kneeForwardOfHipAlongTorsoMm": mm(reach[driving][crest]),
                      "forwardShoeHeightMm": mm(free.bottom), "rearForefootAreaMm2": round(feet[behind][crest].area * 1e6, 1),
                      "driveKneeFlexDegrees": round(leg_bends[driving][crest], 3)})
    verify_knee_trunk_clearance(clip, poses, faces, trunk_faces, trunk_ids, legs, positions)
    return peaks, {"torsoPitchDegrees": scaled_range(torso_pitches), "maximumHipRiseMm": mm(hip_rise),
                   "minimumKneeSurfaceToFloorMm": {side: mm(min(values)) for side, values in true_knee_floor.items()},
                   "maximumShoulderOffsetFromWristMm": {side: mm(max(values)) for side, values in palm_depths.items()},
                   "elbowOpeningDegrees": {side: scaled_range(values) for side, values in elbow_angles.items()}}


def verify_knee_trunk_clearance(clip, poses, faces, trunk_faces, trunk_ids, legs, positions):
    knee_shells = {}
    for side in SIDES:
        seed = positions[side][0][1]
        region = {index for index, bind in enumerate(clip.skin)
                  if all(joint in legs[side][:2] for joint, _, _ in bind) and dist(skin_point(bind, poses[0]), seed) < .119}
        knee_faces = [face for face in faces if region.issuperset(face)]
        assert len(knee_faces) > 35, "Use the actual blended knee shell"
        knee_shells[side] = knee_faces, {index for face in knee_faces for index in face}
    # Test the rendered knee against the anterior torso late in each drive.
    # The proximal thigh is intentionally connected to the hip.
    for sample, pose in enumerate(poses):
        candidates = [side for side in SIDES if positions[side][sample][0][2] - positions[side][sample][1][2] > .135]
        if not candidates:
            continue
        torso = {index: skin_point(clip.skin[index], pose) for index in trunk_ids}
        branch = handle_branch([triangle(tuple(torso[index] for index in face)) for face in trunk_faces])
        for side in candidates:
            patches, indexes = knee_shells[side]
            skin = {index: skin_point(clip.skin[index], pose) for index in indexes}
            for face in patches:
                probe = triangle(tuple(skin[index] for index in face))
                assert not handle_intersection(probe, branch, 0), (
                    side, "The moving knee does not pass through the rendered torso", sample / FPS, face)


def verify_mat(clip, poses, hands, feet):
    joint = clip.indexes[MAT]
    points, _ = prop_geometry(clip, MAT)
    surface = [world(poses[0], joint, point) for point in points]
    across, vertical, depth = zip(*surface, strict=True)
    assert abs(max(vertical)) < .00004 and -.030 < min(vertical) < -.004, "Use a flat mat top at modeled floor level"
    assert all(pose[joint] == poses[0][joint] for pose in poses), "The contact plane stays fixed"
    contacts = [point for hand in hands.values() for point in hand]
    contacts.extend(point for values in feet.values() for foot in values if foot.supported for point in foot.points)
    inset = min(min(x - min(across), max(across) - x, z - min(depth), max(depth) - z) for x, z in contacts)
    assert inset > .010, ("Support patches stay within the actual tread area", mm(inset))
    return [(joint, point) for point in points], mm(inset)


def verify_supported_mass(clip, poses, arms, legs, hands, feet):
    """Approximate settled visual balance. The proxy does not estimate forces."""
    ids = clip.indexes
    drives = [(f"drive{index}", round(time * FPS)) for index, (_, time) in enumerate(PEAKS, start=1)]
    states = [("setup", 0), *drives, ("closedPlank", len(poses) - 1)]
    measurements = {}
    for label, sample in states:
        pose = poses[sample]
        pelvis = world(pose, ids["Pelvis"])
        cervicale = world(pose, ids["Neck"])
        skull = world(pose, ids["Head"], (0, .076, 0))
        segments = [(.4346, lerp(cervicale, pelvis, .5138)), (.0694, skull)]
        for side in SIDES:
            shoulder, elbow, palm = (world(pose, joint) for joint in arms[side])
            hip, knee, ankle, toe = (world(pose, joint) for joint in legs[side])
            segments.extend(((.0271, lerp(shoulder, elbow, .5772)), (.0162, lerp(elbow, palm, .4574)),
                             (.0061, world(pose, arms[side][-1], (0, .077, 0))),
                             (.1416, lerp(hip, knee, .4095)), (.0433, lerp(knee, ankle, .4459)),
                             (.0137, lerp(ankle, toe, .52))))
        total = sum(weight for weight, _ in segments)
        projected = tuple(sum(weight * point[axis] for weight, point in segments) / total for axis in (0, 2))
        contact = [point for side in SIDES for point in hands[side]]
        for values in feet.values():
            if values[sample].supported:
                contact.extend(values[sample].points)
        assert any(values[sample].supported for values in feet.values())
        margin = support_margin(support_outline(contact), projected)
        assert margin > -.024, (label, "Static mass proxy stays near the active contact envelope at settled phases", mm(margin))
        measurements[label] = mm(margin)
    return measurements


def verify_cameras(clip, poses, blended, fixture, arms, legs):
    asset, ids = clip.asset, clip.indexes
    assert {node["name"] for node in asset.model["nodes"] if "camera" in node} == set(CAMERAS.values())
    bounds = camera_bounds(asset, clip.tracks, [*clip.vertices, *fixture], ids, CAMERAS, duration=DURATION, weighted=blended)
    landmarks = [ids["Head"], ids["Pelvis"], *(joint for limb in (*legs.values(), *arms.values()) for joint in limb)]
    margins, rays, knees = {}, {}, {}
    for key, name in CAMERAS.items():
        index = ids[name]
        node = asset.model["nodes"][index]
        view = asset.model["cameras"][node["camera"]]["orthographic"]
        assert abs(view["xmag"] - view["ymag"]) < .00004, "Square authored framing matches the workout card"
        assert not any(target == index for target, _ in clip.tracks)
        center, rotation = poses[0][index]
        rays[key] = ray = rotate(rotation, (0, 0, -1))
        screen = tuple(rotate(rotation, axis) for axis in ((1, 0, 0), (0, 1, 0)))
        for pose in poses[::3]:
            assert all(view["znear"] < dot(ray, difference(world(pose, joint), center)) < view["zfar"]
                       for joint in landmarks)
        left, bottom, right, top = (bounds[key][edge] for edge in ("left", "bottom", "right", "top"))
        margin = min(view["xmag"] + min(left, -right), view["ymag"] + min(bottom, -top))
        assert margin > .018, (key, "Keep the whole avatar and mat inside the real orthographic view", mm(margin))
        margins[key] = mm(margin)
        separations = []
        for _, time in PEAKS:
            pose = poses[round(time * FPS)]
            difference_in_knees = difference(world(pose, legs["R"][1]), world(pose, legs["L"][1]))
            separations.append(hypot(*(dot(axis, difference_in_knees) for axis in screen)))
        assert min(separations) > .073, (key, "The two knee centers read as separate motion at peak drive", mm(min(separations)))
        knees[key] = mm(min(separations))
    front, side, extra = (rays[key] for key in ("front", "side", "extra"))
    assert front[2] > .79 and front[1] < -.25 and abs(front[0]) < .09, "Front is centered and elevated"
    assert side[0] < -.89 and .07 < side[2] < .42, "Side reveals the long plank and forward knee travel"
    assert extra[0] < -.44 and extra[2] > .44, "Three-quarter reveals both knees and fixed hands"
    return bounds, margins, knees


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=18, smooth_skin=True, frame_rate=FPS)
    ids, asset, poses = clip.indexes, clip.asset, clip.poses
    extras = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert extras["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in extras["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in extras["coach"].values())
    arms = {side: [ids[f"{name}.{side}"] for name in ARMS] for side in SIDES}
    legs = {side: [ids[f"{name}.{side}"] for name in LEGS] for side in SIDES}
    faces = mesh_faces(clip)
    rigid = vertices_by_joint(clip.vertices)
    hands, hand_report = fixed_hands(clip, poses, faces, arms)
    feet, foot_report, gaps = verify_floor_timing(clip, poses, shoe_shells(clip, poses, faces, legs))
    fixture, mat_margin = verify_mat(clip, poses, hands, feet)
    peaks, body = verify_knees(clip, poses, faces, arms, legs, feet)
    balance = verify_supported_mass(clip, poses, arms, legs, hands, feet)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    surface = verify_surface_clearance(clip, poses, faces, rigid, legs)
    bounds, margins, separation = verify_cameras(clip, poses, blended, fixture, arms, legs)
    compressed_size = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed_size < 150 * 1024, ("The clip must fit the serving budget", compressed_size)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "gzipBytes": compressed_size, "sha256": asset.digest, "animationSamples": len(poses),
            "cameraMarginMm": margins, "minimumPeakKneeSeparationInCameraMm": separation, "hands": hand_report,
            "feet": foot_report, "handOnlyIntervalsSeconds": gaps, "minimumSupportInsetOnMatMm": mat_margin,
            "supportedMassProjectionMarginMm": balance, "kneeDrives": peaks, **body, **surface, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
