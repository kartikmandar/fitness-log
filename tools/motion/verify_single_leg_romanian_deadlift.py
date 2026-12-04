#!/usr/bin/env python3
"""Verify the exported unloaded single-leg Romanian deadlift.

Technique references:
https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/1388.yaml
https://www.acefitness.org/resources/everyone/exercise-library/329/single-leg-romanian-deadlift/
https://hortonbarbell.com/bodyweight-single-leg-rdl/
Segment estimates: de Leva, J Biomech 29 (1996) 1223–1230, Table 4,
https://doi.org/10.1016/0021-9290(95)00178-6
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
from verify_machine_chest_press import oriented_angle
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, vertices_by_joint
from verify_reverse_crunch import mm
from verify_side_lunge import average, difference, dot, scaled_range, verify_surface_clearance


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/single-leg-romanian-deadlift.glb"
MOTION_ID = "oedb-1388"
FPS, HALF, DURATION = 60, 5.2, 10.4
PHASES = {"setup": 0, "balance_right": .42, "hinge_right": 1.15, "hold_right": 2.45, "return_right": 2.80,
          "replant_right": 4.12, "balance_left": 5.62, "hinge_left": 6.35, "hold_left": 7.65,
          "return_left": 8., "replant_left": 9.32}
CAMERAS = {"front": "Front · standing and raised", "side": "Side · slightly forward", "extra": "Three-quarter · right"}
LEGS = ("Thigh", "Shin", "Shoe", "Toe contact")
ARMS = ("Upper arm", "Forearm", "Palm")
BODY = ("Pelvis", "Spine", "Neck", "Head")
SIDES = ("R", "L")
GROUND_TOLERANCE = .0013
TOUCHDOWN, CENTER = 4.60, 5.10


def ground_point(point):
    return point[0], point[2]


def cross_2d(first, last, point):
    return (last[0] - first[0]) * (point[1] - first[1]) - (last[1] - first[1]) * (point[0] - first[0])


def support_outline(points):
    """Convex support envelope from vertices of the real grounded sole."""
    ordered = sorted(set(points))
    assert len(ordered) >= 3, "The support envelope must enclose a physical contact patch"

    def boundary(positions):
        half = []
        for point in positions:
            while len(half) > 1 and cross_2d(half[-2], half[-1], point) <= 0:
                half.pop()
            half.append(point)
        return half[:-1]

    return boundary(ordered) + boundary(reversed(ordered))


def support_margin(polygon, projected):
    return min(cross_2d(first, last, projected) / dist(first, last)
               for first, last in pairwise([*polygon, polygon[0]]))


@dataclass(frozen=True)
class Sole:
    joint: int
    points: tuple
    heel: tuple
    forefoot: tuple
    outline: tuple
    floor_patch: tuple
    heel_area: float
    forefoot_area: float


def load_soles(clip, legs, rigid):
    start = clip.poses[0]
    soles = {}
    for side, sign in zip(SIDES, (1, -1), strict=True):
        toe = legs[side][-1]
        points = tuple(rigid[toe])
        touching = tuple(point for point in points if abs(world(start, toe, point)[1]) < .00004)
        heel = tuple(point for point in touching if point[1] < -.061)
        forefoot = tuple(point for point in touching if point[1] > .044)
        assert len(heel) >= 3 and len(forefoot) >= 3, (side, "Use clear actual heel and forefoot floor vertices")
        heel_area, forefoot_area = sole_patch_areas(clip, start, toe)
        assert heel_area + forefoot_area > .005
        floor = tuple(world(start, toe, point) for point in touching)
        direction = rotate(start[toe][1], (0, 1, 0))
        yaw = degrees(atan2(sign * direction[0], -direction[2]))
        assert abs(direction[1]) < .002 and -4 < yaw < 16, (side, "Shoes start level and broadly facing forward", yaw)
        outline = tuple(support_outline([ground_point(point) for point in floor]))
        soles[side] = Sole(toe, points, heel, forefoot, outline, tuple(zip(touching, floor, strict=True)), heel_area, forefoot_area)
    right, left = (world(start, legs[side][2]) for side in SIDES)
    stance = right[0] - left[0]
    assert .12 < stance < .38 and abs(right[2] - left[2]) < .010, ("Start in an even hip-width stance", mm(stance))
    return soles, stance


@dataclass(frozen=True)
class Contact:
    shoe_bottom: float
    heel: float
    forefoot: float
    patch_drift: float

    @property
    def flat(self):
        return max(abs(self.heel), abs(self.forefoot)) < GROUND_TOLERANCE and self.patch_drift < .0019


def observe_contact(sole, pose):
    bottom = min(world(pose, sole.joint, point)[1] for point in sole.points)
    heel = max((world(pose, sole.joint, point)[1] for point in sole.heel), key=abs)
    forefoot = max((world(pose, sole.joint, point)[1] for point in sole.forefoot), key=abs)
    drift = max(dist(world(pose, sole.joint, point), home) for point, home in sole.floor_patch)
    return Contact(bottom, heel, forefoot, drift)


def sample_contacts(poses, soles):
    records = {side: [observe_contact(sole, pose) for pose in poses] for side, sole in soles.items()}
    for index, pair in enumerate(zip(records["R"], records["L"], strict=True)):
        assert all(record.shoe_bottom > -GROUND_TOLERANCE for record in pair), (
            "Neither shoe penetrates the floor", index / FPS, [mm(record.shoe_bottom) for record in pair])
        assert any(record.flat for record in pair), ("Keep at least one full, fixed foot planted", index / FPS)
    return records


def lerp(first, last, fraction):
    return tuple(a + (b - a) * fraction for a, b in zip(first, last, strict=True))


def projected_mass(poses, ids, legs, arms, soles):
    """Estimate avatar mass location with de Leva's male segment ratios.

    Avatar joints approximate the paper's anatomical endpoints. This is a
    static geometry check and cannot recover center of pressure or loads.
    """
    samples = []
    for pose in poses:
        pelvis, _, cervicale, _ = (world(pose, ids[name]) for name in BODY)
        segments = [(.4346, lerp(cervicale, pelvis, .5138)), (.0694, world(pose, ids["Head"], (0, .076, 0)))]
        for side in SIDES:
            shoulder, elbow, wrist = (world(pose, index) for index in arms[side])
            hip, knee, ankle, _ = (world(pose, index) for index in legs[side])
            sole = soles[side]
            heel = average([world(pose, sole.joint, point) for point in sole.heel])
            forefoot = average([world(pose, sole.joint, point) for point in sole.forefoot])
            segments.extend(((.0271, lerp(shoulder, elbow, .5772)), (.0162, lerp(elbow, wrist, .4574)),
                             (.0061, world(pose, arms[side][-1], (0, .077, 0))),
                             (.1416, lerp(hip, knee, .4095)), (.0433, lerp(knee, ankle, .4459)),
                             (.0137, lerp(heel, forefoot, .4415))))
        total = sum(weight for weight, _ in segments)
        samples.append(tuple(sum(weight * point[axis] for weight, point in segments) / total for axis in (0, 2)))
    return samples


def verify_balance(contacts, soles, projections, active):
    results = {}
    for side, order in zip(SIDES, (1, -1), strict=True):
        balance, hinge, top, _, replant = active[side]
        other = "L" if side == "R" else "R"
        ground, free = contacts[side], contacts[other]
        setup = round((0 if side == "R" else HALF) * FPS)
        touchdown = setup + round(TOUCHDOWN * FPS)
        center = setup + round(CENTER * FPS)
        assert all(record.flat for record in ground[setup:touchdown + 1]), (side, "Support leg stays flat throughout replant")
        assert free[setup].flat and free[touchdown].flat, (side, "The trailing foot returns to the same heel and forefoot contact")
        assert all(record.shoe_bottom > .022 for record in free[hinge:replant + 1]), (
            side, "The trailing shoe visibly clears the floor throughout the hinge and hold",
            mm(min(record.shoe_bottom for record in free[hinge:replant + 1])))
        assert .022 < free[hinge].shoe_bottom < .090 and free[top].shoe_bottom - free[hinge].shoe_bottom > .30, (
            side, "Show distinct upright balance, then a clearly raised trailing leg", mm(free[hinge].shoe_bottom), mm(free[top].shoe_bottom))
        assert all(record.flat for record in free[touchdown:setup + round(HALF * FPS) + 1])
        lift_start = next(index for index in range(balance, hinge + 1) if free[index].shoe_bottom > .012)
        assert order * (projections[lift_start][0] - projections[setup][0]) > .040, (
            side, "The lateral shift accompanies takeoff", mm(order * (projections[lift_start][0] - projections[setup][0])))

        supported = [index for index in range(balance, touchdown + 1) if free[index].shoe_bottom > .012]
        margins = [support_margin(soles[side].outline, projections[index]) for index in supported]
        edge, first = min((margin, index) for margin, index in zip(margins, supported, strict=True))
        # A small avatar/anthropometric allowance catches obvious mid-air
        # imbalance without treating a centroid estimate as force-plate data.
        assert edge > -.022, (side, "Estimated mass projection must remain near the actual support outline", first / FPS, mm(edge))
        for index in (hinge, top, replant):
            margin = support_margin(soles[side].outline, projections[index])
            assert margin > -.011, (side, "Settle the balanced and held positions over the supporting shoe", index / FPS, mm(margin))
        assert abs(projections[center][0] - projections[setup][0]) < .012, (side, "Bring the mass projection back to center after planting both feet")
        results[side] = {"stanceHeelPatchMm2": round(soles[side].heel_area * 1e6, 1),
                         "stanceForefootPatchMm2": round(soles[side].forefoot_area * 1e6, 1),
                         "stanceFootMaximumDriftMm": mm(max(record.patch_drift for record in ground[setup:touchdown + 1])),
                         "freeShoeAtHingeMm": mm(free[hinge].shoe_bottom), "freeShoeAtHoldMm": mm(free[top].shoe_bottom),
                         "massProjectionToSupportEdgeMm": scaled_range(margins, 1000)}
    return results


@dataclass(frozen=True)
class Leg:
    hip: tuple
    knee: tuple
    ankle: tuple
    knee_bend: float
    reach_angle: float
    lateral_knee: float


@dataclass(frozen=True)
class BodyFrame:
    pelvis: tuple
    torso: tuple
    torso_pitch: float
    hips_yaw: float
    hips_roll: float
    legs: dict


def observe_posture(clip, poses, legs, arms):
    states = []
    ids = clip.indexes
    for index, pose in enumerate(poses):
        hip_center, _, neck, head = (world(pose, ids[name]) for name in BODY)
        shoulders, elbows, wrists = zip(*([world(pose, joint) for joint in arms[side]] for side in SIDES), strict=True)
        for shoulder, elbow, wrist in zip(shoulders, elbows, wrists, strict=True):
            assert abs(dist(shoulder, elbow) - .309) < .003 and abs(dist(elbow, wrist) - .270) < .003
            assert wrist[1] > .18, "Hands never brace on the ground"
        torso = difference(neck, hip_center)
        torso_pitch = degrees(atan2(-torso[2], torso[1]))
        neutral = angle_between(hip_center, neck, head)
        lean = degrees(atan2(torso[0], hypot(torso[1], torso[2])))
        assert neutral > 162 and abs(lean) < 11, ("The head and torso hinge together", index / FPS, neutral, lean)
        torso_side = difference(*shoulders)

        leg_positions = {side: [world(pose, joint) for joint in legs[side][:3]] for side in SIDES}
        hip_axis = difference(leg_positions["R"][0], leg_positions["L"][0])
        yaw = degrees(atan2(hip_axis[2], hip_axis[0]))
        roll = degrees(atan2(hip_axis[1], hypot(hip_axis[0], hip_axis[2])))
        shoulder_yaw = degrees(atan2(torso_side[2], torso_side[0]))
        shoulder_roll = degrees(atan2(torso_side[1], hypot(torso_side[0], torso_side[2])))
        assert max(abs(yaw), abs(roll)) < 7 and max(abs(shoulder_yaw), abs(shoulder_roll)) < 10, (
            "The hips stay level and square as the shoulders face the floor", index / FPS, yaw, roll, shoulder_yaw, shoulder_roll)
        pelvis_axis = rotate(pose[ids["Pelvis"]][1], (0, 1, 0))
        assert dot(pelvis_axis, torso) / hypot(*torso) > .975, "Keep the torso aligned with the pelvis rather than bending through the back"

        limbs = {}
        for side, (hip, knee, ankle) in leg_positions.items():
            assert abs(dist(hip, knee) - .395) < .003 and abs(dist(knee, ankle) - .365) < .003, (
                side, "The modeled thigh and shin keep a constant length", index / FPS)
            reach = difference(ankle, hip)
            toe = rotate(poses[0][legs[side][-1]][1], (0, 1, 0))
            shin = difference(knee, ankle)
            lateral = shin[0] * -toe[2] + shin[2] * toe[0]
            limbs[side] = Leg(hip, knee, ankle, 180 - angle_between(hip, knee, ankle),
                              degrees(atan2(reach[2], -reach[1])), lateral)
        states.append(BodyFrame(hip_center, torso, torso_pitch, yaw, roll, limbs))
    return states


def verify_hinges(poses, states, legs, active):
    reports = {}
    torso_values = [state.torso_pitch for state in states]
    for side in SIDES:
        _, start, top, lower, replant = active[side]
        other = "L" if side == "R" else "R"
        first, deepest = states[start], states[top]
        travel = deepest.pelvis[2] - first.pelvis[2]
        assert -4 < first.torso_pitch < 19 and 57 < deepest.torso_pitch < 87 and .081 < travel < .29, (
            side, "Settle upright, then send the hips back into a distinct forward hinge",
            first.torso_pitch, deepest.torso_pitch, mm(travel))
        assert abs(deepest.pelvis[0] - first.pelvis[0]) < .043, "The pelvis holds its lateral balance through the hinge"
        indices = range(start, lower + 1)
        standing = [states[index].legs[side] for index in indices]
        stance_bend = [leg.knee_bend for leg in standing]
        support_rigid = [oriented_angle(poses[0][legs[side][-1]][1], poses[index][legs[side][-1]][1]) for index in indices]
        assert max(support_rigid) < .32, "The stance shoe stays flat without rolling or yawing"
        assert min(stance_bend) > 5 and max(stance_bend) < 25 and max(stance_bend) - min(stance_bend) < 14, (
            side, "Maintain slight bend in the stance knee as the hip does the work", scaled_range(stance_bend))
        max_tracking_error = max(abs(leg.lateral_knee) for leg in standing)
        assert max_tracking_error < .055, ("Track the stance knee with the shoe", side, mm(max_tracking_error))

        free = deepest.legs[other]
        trailing = difference(free.ankle, free.hip)
        upper = tuple(-value for value in deepest.torso)
        alignment = dot(trailing, upper) / (hypot(*trailing) * hypot(*upper))
        assert 49 < free.reach_angle < 93 and free.knee_bend < 14 and alignment > .951, (
            side, "Reach the free leg straight behind the body in the same line as the back",
            free.reach_angle, free.knee_bend, alignment)
        assert abs(free.ankle[0] - free.hip[0]) < .084, "The trailing leg reaches backward without drifting far sideways"
        for direction, window in ((1, range(start, top + 1)), (-1, range(lower, replant + 1))):
            change = [direction * (torso_values[last] - torso_values[first]) for first, last in pairwise(window)]
            assert min(change) > -.30 and max(change) < 3.8, (side, "Use a smooth hinge and return without rocking", min(change), max(change))
        held = [abs(torso_values[index] - deepest.torso_pitch) for index in range(top, lower + 1)]
        assert max(held) < .35, "Show a distinct lower hold before returning"
        assert abs(torso_values[replant] - first.torso_pitch) < 6, "Return to standing before setting down the free foot"
        reports[side] = {"hipTravelBackwardMm": mm(travel), "holdTorsoPitchDegrees": round(deepest.torso_pitch, 3),
                         "stanceKneeFlexionDegrees": scaled_range(stance_bend), "rearKneeFlexionAtHoldDegrees": round(free.knee_bend, 3),
                         "rearReachAtHoldDegrees": round(free.reach_angle, 3), "maximumStanceKneeFromShoePlaneMm": mm(max_tracking_error),
                         "hipYawDegrees": scaled_range([state.hips_yaw for state in states[start:lower + 1]]),
                         "hipRollDegrees": scaled_range([state.hips_roll for state in states[start:lower + 1]])}
    return reports


def verify_mirror(poses, ids, legs, arms):
    mid = round(HALF * FPS)
    pairs = [(ids[name], ids[name]) for name in BODY]
    for subject in (legs, arms):
        pairs.extend(zip(subject["R"], subject["L"], strict=True))
        pairs.extend(zip(subject["L"], subject["R"], strict=True))
    greatest = 0
    for index in range(mid + 1):
        for first, second in pairs:
            p = world(poses[index], first)
            q = world(poses[mid + index], second)
            error = dist(p, (-q[0], q[1], q[2]))
            assert error < .005, ("Both sides show the same movement mirrored", index / FPS, mm(error))
            greatest = max(greatest, error)
    return mm(greatest)


def verify_cameras(clip, blended):
    asset, ids = clip.asset, clip.indexes
    found = {node["name"] for node in asset.model["nodes"] if "camera" in node}
    assert found == set(CAMERAS.values()), "Each named view uses an actual orthographic camera"
    bounds = camera_bounds(asset, clip.tracks, clip.vertices, ids, CAMERAS, duration=DURATION, weighted=blended)
    directions, margins = {}, {}
    landmarks = [ids[name] for name in (*BODY, *(f"{name}.{side}" for side in SIDES for name in (*LEGS, *ARMS)))]
    for key, name in CAMERAS.items():
        index = ids[name]
        node = asset.model["nodes"][index]
        view = asset.model["cameras"][node["camera"]]["orthographic"]
        assert abs(view["xmag"] - view["ymag"]) < .00004, "Square authored card projects consistently"
        assert not any(target == index for target, _ in clip.tracks)
        center, rotation = clip.poses[0][index]
        ray = directions[key] = rotate(rotation, (0, 0, -1))
        for pose in clip.poses[::3]:
            assert all(view["znear"] < dot(ray, difference(world(pose, landmark), center)) < view["zfar"]
                       for landmark in landmarks)
        left, bottom, right, top = (bounds[key][edge] for edge in ("left", "bottom", "right", "top"))
        margin = min(view["xmag"] + min(left, -right), view["ymag"] + min(bottom, -top))
        assert margin > .018, (key, "Keep the entire moving avatar in the authored viewport", mm(margin))
        margins[key] = mm(margin)
    front, side, extra = (directions[key] for key in ("front", "side", "extra"))
    assert front[2] > .89 and abs(front[0]) < .09, "Front resolves left/right weight transfer and pelvic alignment"
    assert side[0] < -.87 and .042 < side[2] < .47, "Side reveals the hip hinge and free-leg reach"
    assert extra[0] < -.40 and extra[2] > .42, "Three-quarter view separates the support and trailing legs"
    return bounds, margins


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=18, smooth_skin=True, frame_rate=FPS)
    ids, asset, poses = clip.indexes, clip.asset, clip.poses
    extras = next(node["extras"] for node in asset.model["nodes"]
                  if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert extras["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in extras["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in extras["coach"].values())
    active = {side: tuple(round(PHASES[f"{name}_{label}"] * FPS) for name in ("balance", "hinge", "hold", "return", "replant"))
              for side, label in zip(SIDES, ("right", "left"), strict=True)}
    legs = {side: [ids[f"{name}.{side}"] for name in LEGS] for side in SIDES}
    arms = {side: [ids[f"{name}.{side}"] for name in ARMS] for side in SIDES}
    rigid = vertices_by_joint(clip.vertices)
    soles, stance = load_soles(clip, legs, rigid)
    contacts = sample_contacts(poses, soles)
    mass = projected_mass(poses, ids, legs, arms, soles)
    base = verify_balance(contacts, soles, mass, active)
    states = observe_posture(clip, poses, legs, arms)
    motion = verify_hinges(poses, states, legs, active)
    mirror_error = verify_mirror(poses, ids, legs, arms)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    surface = verify_surface_clearance(clip, poses, mesh_faces(clip), rigid, legs)
    bounds, margins = verify_cameras(clip, blended)
    compressed_size = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed_size < 150 * 1024, ("The clip must fit the serving budget", compressed_size)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "gzipBytes": compressed_size, "sha256": asset.digest, "animationSamples": len(poses),
            "stanceWidthMm": mm(stance), "maximumMirrorErrorMm": mirror_error, "cameraMarginMm": margins,
            "feetAndBalance": base, "hinges": motion, **surface, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
