#!/usr/bin/env python3
"""Verify the exported wide-stance Side Lunge with both feet stationary.

Technique references:
https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/986.yaml
https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/987.yaml
https://www.acefitness.org/continuing-education/certified/march-2018/6918/plyo-progressions-for-personal-training/
"""

import argparse
from dataclasses import dataclass
import gzip
from itertools import pairwise
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_bodyweight_squat import sole_patch_areas
from verify_dumbbell_bench_press import world
from verify_hinge import verify_hinge_skin
from verify_kettlebell_swing import handle_branch, handle_intersection, triangle
from verify_machine_chest_press import oriented_angle
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point, vertices_by_joint
from verify_reverse_crunch import lowest_point, mm


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/side-lunge.glb"
MOTION_ID = "oedb-986"
DURATION, FPS, SAMPLE_RATE = 8.4, 60, 60
PHASES = {"setup": 0, "lower_left": .50, "bottom_left": 1.90, "return_left": 2.25,
          "lower_right": 4.25, "bottom_right": 5.65, "return_right": 6.00, "reset": 7.65}
CENTER_LEFT = 3.90
WINDOWS = {"L": ("lower_left", "bottom_left", "return_left", "center_left"),
           "R": ("lower_right", "bottom_right", "return_right", "reset")}
CAMERAS = {"front": "Front · centered", "side": "Side · slightly forward", "extra": "Three-quarter · right"}
SIDES = ("L", "R")
LEG = ("Thigh", "Shin", "Shoe", "Toe contact")
ARM = ("Upper arm", "Forearm", "Palm")


def scaled_range(values, scale=1):
    return [round(scale * end(values), 3) for end in (min, max)]


def average(points):
    return tuple(sum(axis) / len(points) for axis in zip(*points, strict=True))


def difference(a, b):
    return tuple(first - last for first, last in zip(a, b, strict=True))


def dot(a, b):
    return sum(first * last for first, last in zip(a, b, strict=True))


@dataclass(frozen=True)
class Foot:
    ankle: tuple
    sole: tuple
    forward: tuple
    heel: tuple
    forefoot: tuple
    heel_area: float
    forefoot_area: float


def foot_geometry(clip, start, rigid, legs):
    feet = {}
    for side, sign in (("L", -1), ("R", 1)):
        _, _, ankle, sole = legs[side]
        points = [point for point in rigid[sole] if abs(world(start, sole, point)[1]) < .00004]
        heel = tuple(point for point in points if point[1] < -.061)
        forefoot = tuple(point for point in points if point[1] > .044)
        assert len(heel) >= 3 and len(forefoot) >= 3, (side, "Require the modeled heel and forefoot at floor level")
        assert all(max(point[0] for point in patch) - min(point[0] for point in patch) > .027
                   for patch in (heel, forefoot)), "Both contact patches span the width of the sole"
        heel_area, forefoot_area = sole_patch_areas(clip, start, sole)
        assert heel_area + forefoot_area > .005, "Each foot rests on its full visible sole"
        direction = rotate(start[sole][1], (0, 1, 0))
        yaw = degrees(atan2(sign * direction[0], -direction[2]))
        assert -3.0 < yaw < 22 and abs(direction[1]) < .003, (side, "Toes are forward or slightly outward", yaw)
        feet[side] = Foot(world(start, ankle), start[sole], direction, heel, forefoot, heel_area, forefoot_area)
    stance = feet["R"].ankle[0] - feet["L"].ankle[0]
    shoulders = world(start, clip.indexes["Upper arm.R"])[0] - world(start, clip.indexes["Upper arm.L"])[0]
    assert .53 < stance < 1.16 and stance - shoulders > .14, "Begin wider than shoulder-width"
    assert abs(feet["R"].ankle[2] - feet["L"].ankle[2]) < .025, "The wide stance is even from side to side"
    return feet, stance


def verify_feet(poses, feet, legs, stance):
    results = {}
    for side, foot in feet.items():
        ankle, sole = legs[side][-2:]
        heel_world = [world(poses[0], sole, point) for point in foot.heel]
        forefoot_world = [world(poses[0], sole, point) for point in foot.forefoot]
        heel_gap, forefoot_gap, drift, ankle_drift, rotation = [], [], 0., 0., 0.
        for pose in poses:
            heel = [world(pose, sole, point) for point in foot.heel]
            forefoot = [world(pose, sole, point) for point in foot.forefoot]
            heel_gap.extend(point[1] for point in heel)
            forefoot_gap.extend(point[1] for point in forefoot)
            drift = max(drift, *(dist(a, b) for a, b in zip(heel_world, heel, strict=True)),
                        *(dist(a, b) for a, b in zip(forefoot_world, forefoot, strict=True)))
            ankle_drift = max(ankle_drift, dist(world(pose, ankle), foot.ankle))
            rotation = max(rotation, oriented_angle(pose[sole][1], foot.sole[1]))
        assert max(map(abs, (*heel_gap, *forefoot_gap))) < .0012 and drift < .0015 and rotation < .25, (
            side, "Both heel and forefoot stay planted and do not roll or pivot", mm(drift), rotation)
        assert ankle_drift < .0025, (side, "The feet do not step during the exercise", mm(ankle_drift))
        results[side] = {"heelPatchMm2": round(foot.heel_area * 1e6, 1), "forefootPatchMm2": round(foot.forefoot_area * 1e6, 1),
                         "heelFloorGapMm": scaled_range(heel_gap, 1000), "forefootFloorGapMm": scaled_range(forefoot_gap, 1000),
                         "maximumContactDriftMm": mm(drift), "maximumSoleRotationDegrees": round(rotation, 3)}
    return {"feet": results, "stanceWidthMm": mm(stance)}


@dataclass(frozen=True)
class LegPose:
    hip: tuple
    knee: tuple
    ankle: tuple
    flexion: float
    thigh_pitch: float
    sagittal_knee: float
    frontal_knee: float


@dataclass(frozen=True)
class Frame:
    pelvis: tuple
    torso_pitch: float
    torso_lateral_lean: float
    legs: dict
    landmarks: dict


def observe(clip, poses, feet, legs, arms):
    ids = clip.indexes
    result = []
    for sample, pose in enumerate(poses):
        pelvis, spine, neck, head = (world(pose, ids[name]) for name in ("Pelvis", "Spine", "Neck", "Head"))
        trunk = difference(neck, pelvis)
        torso_pitch = degrees(atan2(-trunk[2], trunk[1]))
        torso_side = degrees(atan2(trunk[0], trunk[1]))
        assert -10 < torso_pitch < 49 and abs(torso_side) < 14 and angle_between(spine, neck, head) > 160, (
            "Maintain an open chest and controlled torso", sample / SAMPLE_RATE, torso_pitch, torso_side)
        pelvis_axis = rotate(pose[ids["Pelvis"]][1], (1, 0, 0))
        assert pelvis_axis[0] > .965, "The pelvis faces forward without twisting"
        limbs, mirror_points = {}, {}
        for side in SIDES:
            foot = feet[side]
            hip, knee, ankle, toe = (world(pose, joint) for joint in legs[side])
            assert abs(dist(hip, knee) - .395) < .003 and abs(dist(knee, ankle) - .365) < .003, (
                side, "Each leg segment keeps its physical length", sample / SAMPLE_RATE)
            knee_offset = difference(knee, ankle)
            sagittal = dot((knee_offset[0], 0, knee_offset[2]), foot.forward)
            frontal = knee_offset[0] * -foot.forward[2] + knee_offset[2] * foot.forward[0]
            thigh = difference(hip, knee)
            thigh_pitch = degrees(atan2(thigh[1], hypot(thigh[0], thigh[2])))
            limbs[side] = LegPose(hip, knee, ankle, 180 - angle_between(hip, knee, ankle), thigh_pitch, sagittal, frontal)
            mirror_points[side] = (hip, knee, ankle, toe, *(world(pose, joint) for joint in arms[side]))
        result.append(Frame(pelvis, torso_pitch, torso_side, limbs, mirror_points))
    return result


def narrowed_descent(values, onset, trough, shift_back, center, tolerance):
    falls = [first - last for first, last in pairwise(values[onset:trough + 1])]
    rises = [last - first for first, last in pairwise(values[shift_back:center + 1])]
    assert min(*falls, *rises) > -tolerance and max(*falls, *rises) < .023, (
        "Settle down smoothly and return to center without a bounce", min(*falls, *rises), max(*falls, *rises))


def verify_lunge(frames, feet, phases, duration, sides):
    initial = frames[0]
    end = round(duration * SAMPLE_RATE)
    measurements = {}
    for side, window in sides.items():
        start, bottom, return_at, center = [phases[tag] for tag in window]
        sign = -1 if side == "L" else 1
        opposite = "R" if side == "L" else "L"
        hold = frames[bottom]
        loaded = hold.legs[side]
        secondary = hold.legs[opposite]
        dx = sign * (hold.pelvis[0] - initial.pelvis[0])
        rear = hold.pelvis[2] - initial.pelvis[2]
        drop = initial.pelvis[1] - hold.pelvis[1]
        assert dx > .135 and rear > .060 and .185 < drop < .430, (
            side, "Shift to the working leg and sit the hips back and down", mm(dx), mm(rear), mm(drop))
        assert abs(loaded.hip[0] - feet[side].ankle[0]) < .265, "Move toward the working foot"
        assert abs(loaded.thigh_pitch) < 17 and 74 < loaded.flexion < 123, (
            side, "At the bottom the bent thigh approaches horizontal", loaded.thigh_pitch, loaded.flexion)
        assert max(frame.legs[opposite].flexion for frame in frames[start:center + 1]) < 22, (
            side, "The opposite leg stays long through the lunge", secondary.flexion)
        assert secondary.flexion < 18
        assert abs(loaded.frontal_knee) < .037, (side, "The loaded knee tracks over its own foot", mm(loaded.frontal_knee))
        active_alignment = [frame.legs[side] for frame in frames[start:center + 1]
                            if frame.legs[side].flexion > .63 * loaded.flexion and
                            sign * (frame.pelvis[0] - initial.pelvis[0]) > .64 * dx]
        assert len(active_alignment) > 10
        worst_alignment = max(abs(leg.frontal_knee) for leg in active_alignment)
        assert worst_alignment < .056, (side, "No inward knee collapse as weight comes onto the bent leg", mm(worst_alignment))
        shins = [leg.sagittal_knee for leg in active_alignment]
        assert min(shins) > -.042 and max(shins) < .215, (side, "The shin follows its forward foot axis", scaled_range(shins, 1000))
        sagittal_change = loaded.sagittal_knee - initial.legs[side].sagittal_knee
        assert sagittal_change > .009, (side, "The loaded knee can travel along the foot as the hip sits back", mm(sagittal_change))
        assert max(dist(frame.pelvis, hold.pelvis) for frame in frames[bottom:return_at + 1]) < .004
        for index in (start, center, end):
            assert dist(frames[index].pelvis, initial.pelvis) < .0032 and abs(frames[index].legs[side].flexion - initial.legs[side].flexion) < 1
        narrowed_descent([frame.pelvis[1] for frame in frames], start, bottom, return_at, center, .0006)
        narrowed_descent([-sign * frame.pelvis[0] for frame in frames], start, bottom, return_at, center, .00085)
        measurements[side] = {"pelvisLateralTravelMm": mm(dx), "pelvisPosteriorTravelMm": mm(rear), "pelvisDropMm": mm(drop),
                              "loadedKneeFlexionDegrees": round(loaded.flexion, 2),
                              "oppositeKneeFlexionDegrees": round(secondary.flexion, 2),
                              "loadedThighPitchDegrees": round(loaded.thigh_pitch, 2),
                              "loadedKneeFrontalOffsetMm": mm(loaded.frontal_knee),
                              "maxLoadedKneeFrontalOffsetMm": mm(worst_alignment),
                              "loadedKneeAdvanceMm": mm(sagittal_change), "torsoPitchDegrees": round(hold.torso_pitch, 2)}

    begin_l, _, _, end_l = (phases[tag] for tag in sides["L"])
    begin_r, _, _, end_r = (phases[tag] for tag in sides["R"])
    assert end_l - begin_l == end_r - begin_r, "Both sides have the same exercise cadence"
    symmetry = 0.
    for left, right in zip(frames[begin_l:end_l + 1], frames[begin_r:end_r + 1], strict=True):
        px, py, pz = right.pelvis
        symmetry = max(symmetry, dist(left.pelvis, (-px, py, pz)))
        for side, mirror in (("L", "R"), ("R", "L")):
            for first, (x, y, z) in zip(left.landmarks[side], right.landmarks[mirror], strict=True):
                symmetry = max(symmetry, dist(first, (-x, y, z)))
    assert symmetry < .014, ("The left and right moves mirror each other", mm(symmetry))
    assert max(initial.legs[side].flexion for side in SIDES) < 23, "Center with both legs long"
    return {"sides": measurements, "maximumMirrorPositionErrorMm": mm(symmetry)}


def leg_surface(clip, faces, limb):
    indices = {index for index, bind in enumerate(clip.skin) if all(joint in limb for joint, _, _ in bind)}
    selected = [face for face in faces if indices.issuperset(face)]
    assert len(selected) > 130, "Use the actual rendered left and right lower-body shell"
    return selected, {index for face in selected for index in face}


def verify_surface_clearance(clip, poses, faces, rigid, legs):
    surfaces = {side: leg_surface(clip, faces, set(legs[side])) for side in SIDES}
    floors, pelvis_cloth = [], []
    pelvis = clip.indexes["Pelvis"]
    fabrics = [bind for bind in clip.skin if any(joint == pelvis for joint, _, _ in bind)]
    for sample, pose in enumerate(poses):
        floor = min(lowest_point(pose, joint, points) for joint, points in rigid.items())
        floors.append(floor)
        pelvis_cloth.append(min(skin_point(bind, pose)[1] for bind in fabrics))
        assert floor > -.0013, ("The actual mesh cannot penetrate the floor", sample / SAMPLE_RATE, mm(floor))

        left, right = ({index: skin_point(clip.skin[index], pose) for index in surfaces[side][1]} for side in SIDES)
        leftmost = min(point[0] for point in right.values())
        rightmost = max(point[0] for point in left.values())
        if rightmost < leftmost:
            continue
        candidates = [triangle(tuple(left[index] for index in face)) for face in surfaces["L"][0]
                      if max(left[index][0] for index in face) >= leftmost]
        branch = handle_branch(candidates)
        for face in surfaces["R"][0]:
            if min(right[index][0] for index in face) <= rightmost:
                probe = triangle(tuple(right[index] for index in face))
                assert not handle_intersection(probe, branch, 0), (
                    "Independent leg surfaces do not pass through each other", sample / SAMPLE_RATE, face)
    assert min(pelvis_cloth) > .27, "Clothing follows the controlled depth without touching the floor"
    return {"minimumRenderedFloorClearanceMm": mm(min(floors)), "minimumPelvisClothFloorClearanceMm": mm(min(pelvis_cloth))}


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
            for name in ("Head", "Pelvis", "Shin.L", "Shin.R", "Shoe.L", "Shoe.R"):
                depth = dot(direction, difference(world(pose, ids[name]), position))
                assert projection["znear"] < depth < projection["zfar"]
        left, bottom, right, top = (bounds[key][edge] for edge in ("left", "bottom", "right", "top"))
        margin = min(projection["xmag"] + min(left, -right), projection["ymag"] + min(bottom, -top))
        assert margin > .018, ("All avatar vertices fit the exported view", key, mm(margin))
        margins[key] = mm(margin)
    front, side, extra = (directions[key] for key in ("front", "side", "extra"))
    assert front[2] > .97 and abs(front[0]) < .12, "Front resolves both knees and the lateral weight shift"
    assert side[0] < -.89 and .045 < side[2] < .45, "Side shows hip retreat and the loaded knee above its foot"
    assert extra[0] < -.46 and extra[2] > .44, "Three-quarter shows depth and the extended opposite leg"
    return bounds, margins


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True, frame_rate=FPS)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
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
    phases = {name: round(seconds * SAMPLE_RATE) for name, seconds in {**PHASES, "center_left": CENTER_LEFT}.items()}
    feet, stance = foot_geometry(clip, start, rigid, legs)
    support = verify_feet(poses, feet, legs, stance)
    frames = observe(clip, poses, feet, legs, arms)
    trajectory = verify_lunge(frames, feet, phases, DURATION, WINDOWS)
    clearance = verify_surface_clearance(clip, poses, faces, rigid, legs)
    bounds, margins = verify_cameras(clip, poses, blended)
    compressed_size = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed_size < 150 * 1024, ("The clip must fit the serving budget", compressed_size)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "gzipBytes": compressed_size, "sha256": asset.digest,
            "animationSamples": len(clip.poses), "contactSamples": len(poses), "cameraMarginMm": margins,
            **support, **trajectory, **clearance, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
