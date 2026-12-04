#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log two-handed chest-height swing.

Technique references:
https://www.acefitness.org/continuing-education/certified/january-2025/8788/the-ace-do-it-better-series-the-two-handed-kettlebell-swing/
https://library.crossfit.com/premium/pdf/51_06_Swing.pdf#page=2
https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/960.yaml
"""

import argparse
from functools import partial
from math import atan2, cos, degrees, hypot, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_barbell_rdl import PALM_REACH, wrapped_hand
from build_pushup import RIGHT, ROOT, animate, camera, export_glb, make_rig, rgb
from pushup_avatar import ARM, flat_standing_footwear, model_avatar, smoothstep


MOTION_ID = "oedb-960"
DURATION, FPS = 4.8, 60
CLIP = "Kettlebell swing · two hands to chest height"
GRIP, HANDLE, BODY = "Kettlebell grip", "Kettlebell handle", "Kettlebell body"
SHAFT_RADIUS = .017
BODY_DROP, BODY_BASE = .151, -.082
FLOOR_HANDLE_Z = BODY_DROP - BODY_BASE
FOOT_X, HIP_X, SHOULDER_X, HAND_X = .228, .105, .194, .055
SHIN_LENGTH, THIGH_LENGTH, TRUNK_LENGTH = .365, .395, .540
UPPER_ARM, FOREARM, ARM_REACH = .309, .270, .57855
SWING_REACH = sqrt((ARM_REACH + PALM_REACH) ** 2 - (SHOULDER_X - HAND_X) ** 2)
BACK_ANGLE, FLOAT_ANGLE = -47, 78
PHASES = {
    "setup": {"start": 0.0, "cue": "Set the bell on the floor in front of you. Hinge at your hips and take a two-hand overhand grip."},
    "hike": {"start": .45, "cue": "Keep your arms long and hike the bell high between your thighs. Both feet stay down."},
    "drive": {"start": .90, "cue": "Drive your hips forward and stand tall. The hip drive sends the bell forward."},
    "float": {"start": 1.55, "cue": "Let the bell float to chest height with your arms long and your ribs over your hips."},
    "lower": {"start": 1.72, "cue": "Let the bell fall. Hinge as your upper arms come back toward your ribs."},
    "drive_again": {"start": 2.25, "cue": "As the bell changes direction, drive your hips forward again."},
    "float_again": {"start": 2.90, "cue": "Finish tall and let the bell float out in front of your chest."},
    "lower_again": {"start": 3.07, "cue": "Let the arms follow the bell down and send your hips back to receive it."},
    "park": {"start": 3.60, "cue": "Stay hinged and guide the bell back to the floor in front of you."},
    "reset": {"start": 4.32, "cue": "Settle the base flat on the floor and reset your grip and stance."},
}


def interpolate(start, end, amount):
    return start + (end - start) * amount


def axis(angle):
    angle = radians(angle)
    return Vector((0, sin(angle), cos(angle)))


def lower_body(knee_x, shin, thigh):
    ankle = Vector((0, 0, .107))
    sagittal_shin = sqrt(SHIN_LENGTH ** 2 - (FOOT_X - knee_x) ** 2)
    sagittal_thigh = sqrt(THIGH_LENGTH ** 2 - (knee_x - HIP_X) ** 2)
    knee = ankle + axis(shin) * sagittal_shin
    pelvis = knee + axis(thigh) * sagittal_thigh
    return ankle, knee, pelvis


def park_posture(knee_x, shin, thigh, handle):
    # Find the braced torso position that keeps the arms long at the exact
    # front floor contact, then use that same pose on the way back to park.
    _, _, pelvis = lower_body(knee_x, shin, thigh)
    shoulder_direction = (handle - pelvis).normalized()
    distance = (handle - pelvis).length
    along = (TRUNK_LENGTH ** 2 - SWING_REACH ** 2 + distance ** 2) / (2 * distance)
    forward = Vector((0, -shoulder_direction.z, shoulder_direction.y))
    shoulder = pelvis + shoulder_direction * along + forward * sqrt(TRUNK_LENGTH ** 2 - along ** 2)
    torso = degrees(atan2(shoulder.y - pelvis.y, shoulder.z - pelvis.z))
    angle = degrees(atan2(handle.y - shoulder.y, shoulder.z - handle.z))
    return (knee_x, shin, thigh, torso), angle


PARK_HANDLE = Vector((0, .47, FLOOR_HANDLE_Z))
PARKED, PARK_ANGLE = park_posture(.219, 12, -54, PARK_HANDLE)
LOADED = (.225, 5.5, -36, 60)
TALL = (.211, 2, -3, 2)


def blend_posture(start, end, amount):
    return tuple(interpolate(first, last, amount) for first, last in zip(start, end, strict=True))


def backswing_bell_angle(arm_angle):
    # The bell trails out along the arms, with a little more extension
    # behind the thighs than at the chest-height float.
    return arm_angle - .36 * min(arm_angle, 0) ** 2 / abs(BACK_ANGLE)


def hike_pose(progress):
    progress = min(1, max(0, progress))
    posture = blend_posture(PARKED, LOADED, smoothstep(progress))
    arm_angle = interpolate(PARK_ANGLE, BACK_ANGLE, smoothstep(progress))
    return posture, arm_angle, backswing_bell_angle(arm_angle) * smoothstep(progress)


def active_swing(seconds, back, peak, next_back):
    if seconds < peak:
        arm_angle = interpolate(BACK_ANGLE, FLOAT_ANGLE, smoothstep((seconds - back) / (peak - back)))
    else:
        arm_angle = interpolate(FLOAT_ANGLE, BACK_ANGLE, smoothstep((seconds - peak) / (next_back - peak)))
    # Keep the swing threaded below the pelvis as the bell passes between
    # the thighs. The hip drive finishes while the bell is still below the waist.
    posture = blend_posture(LOADED, TALL, smoothstep((arm_angle + 35) / 50))
    return posture, arm_angle, backswing_bell_angle(arm_angle)


def swing_at(seconds):
    hike, first_back, first_peak, second_back, second_peak, park, reset = (
        PHASES[key]["start"] for key in ("hike", "drive", "float", "drive_again", "float_again", "park", "reset")
    )
    if seconds < first_back:
        return hike_pose((seconds - hike) / (first_back - hike))
    if seconds < second_back:
        return active_swing(seconds, first_back, first_peak, second_back)
    if seconds < park:
        return active_swing(seconds, second_back, second_peak, park)
    return hike_pose((reset - seconds) / (reset - park))


def pose_at(seconds):
    posture, arm_angle, bell_angle = swing_at(seconds)
    knee_x, shin, thigh, torso = posture
    ankle_center, knee_center, pelvis = lower_body(knee_x, shin, thigh)
    spine = axis(torso)
    shoulder_center = pelvis + spine * TRUNK_LENGTH
    neck = shoulder_center + spine * .035
    head = neck + spine * .125
    arm_angle = radians(arm_angle)
    shaft = shoulder_center + Vector((0, sin(arm_angle), -cos(arm_angle))) * SWING_REACH
    bell_up = axis(-bell_angle)
    bell_forward = Vector((0, bell_up.z, -bell_up.y))
    bell_center = shaft - bell_up * BODY_DROP
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, shoulder_center, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
        GRIP: (shaft, shaft + bell_forward * .11, None),
        HANDLE: (shaft, shaft + bell_forward * .11, GRIP),
        BODY: (bell_center, bell_center + bell_forward * .11, GRIP),
    }

    for side, sign in (("R", 1), ("L", -1)):
        foot_offset = RIGHT * (sign * FOOT_X)
        ankle = ankle_center + foot_offset
        knee = knee_center + RIGHT * (sign * knee_x)
        hip = pelvis + RIGHT * (sign * HIP_X)
        shoe = foot_offset + Vector((0, .048, .026))
        toe = shoe + Vector((0, .121, .008))
        shoulder = shoulder_center + RIGHT * (sign * SHOULDER_X)
        grip = shaft + RIGHT * (sign * HAND_X)
        hand_axis = (grip - shoulder).normalized()
        wrist = grip - hand_axis * PALM_REACH
        along = (UPPER_ARM ** 2 - FOREARM ** 2 + ARM_REACH ** 2) / (2 * ARM_REACH)
        # Keep a soft, symmetric elbow bend while both hands guide the same shaft.
        elbow_out = (RIGHT * sign - hand_axis * (sign * hand_axis.x)).normalized()
        elbow = shoulder + hand_axis * along + elbow_out * sqrt(UPPER_ARM ** 2 - along ** 2)
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, grip, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + Vector((0, .066, 0)), None),
        })
    return bones


def add_kettlebell_handle(surface):
    # A continuous tube with its ends enclosed in the solid bell. The
    # transverse centre stays straight so both hands have an exact shaft.
    matrix = surface.basis(HANDLE)
    bind = ((HANDLE, 1),)
    one_end = ((-.055, -.100), (-.078, -.086), (-.106, -.055), (-.115, -.026),
               (-.109, -.009), (-.098, -.002), (-.088, 0))
    path = (*one_end, (-.063, 0), (0, 0), (.063, 0), *((-x, z) for x, z in reversed(one_end)))
    colors = tuple(map(rgb, ("343e4a", "4f5f69", "7b8995", "a6b0b8")))
    rings = []
    for index, (x, z) in enumerate(path):
        ax, az = path[max(index - 1, 0)]
        bx, bz = path[min(index + 1, len(path) - 1)]
        length = hypot(bx - ax, bz - az)
        nx, nz = -(bz - az) / length, (bx - ax) / length
        ring = []
        for segment in range(20):
            theta = segment * pi / 10
            cross = SHAFT_RADIUS * cos(theta)
            shade = sum(sin(theta) > threshold for threshold in (-.48, .05, .64))
            point = (x + nx * cross, SHAFT_RADIUS * sin(theta), z + nz * cross)
            ring.append(surface.point(matrix, point, bind, colors[shade]))
        rings.append(ring)
    for first, last in zip(rings, rings[1:]):
        surface.bridge(first, last)
    surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))


def add_kettlebell(surface):
    add_kettlebell_handle(surface)
    matrix = surface.basis(BODY)
    bind = ((BODY, 1),)
    enamel = tuple(map(rgb, ("243744", "355465", "4c7684", "719ca6")))
    band = tuple(map(rgb, ("623a2a", "8f533a", "bb744b", "dba371")))
    # Flatten the base and upper crown, with a small color band just above
    # the base so viewers can see how the bell rotates through the swing.
    profile = ((BODY_BASE,.042), (BODY_BASE,.049), (-.078,.056), (-.067,.064),
               (-.059,.070), (-.035,.079), (-.007,.083), (.023,.081),
               (.048,.072), (.064,.061), (.076,.048), (.082,.030))
    rings = []
    for index, (height, radius) in enumerate(profile):
        palette = band if 2 <= index <= 3 else enamel
        ring = []
        for segment in range(24):
            theta = segment * pi / 12
            shade = sum(cos(theta - .7) > threshold for threshold in (-.53, .04, .60))
            point = (radius * cos(theta), radius * sin(theta), height)
            ring.append(surface.point(matrix, point, bind, palette[shade]))
        rings.append(ring)
    for first, last in zip(rings, rings[1:]):
        surface.bridge(first, last)
    surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/kettlebell-swing.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(lambda _: pose_at(1.02), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    hands = partial(wrapped_hand, grip_x=HAND_X, wrist_bar_blend=.46, shaft_joint=GRIP, shaft_radius=SHAFT_RADIUS)
    model_avatar(rig, hands=hands, shoes=flat_standing_footwear, extras=add_kettlebell,
                 connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                 shoulder_smoothing=False, shirt_options={"shoulder_starts": {"R": 17, "L": 8}},
                 sleeve_trim={"R": "fabric", "L": "fabric"},
                 arm_profile=((.036,.052,.049), (.074,.055,.052), *ARM[1:]))
    markers = [(phase["start"], name.replace("_", " ").title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip=CLIP, markers=markers, duration=DURATION, fps=FPS)
    bpy.context.scene.render.resolution_y = bpy.context.scene.render.resolution_x
    camera("Front · centered", (0, 3.80, 1.05), (0, .12, .92), 2.17)
    bpy.context.scene.camera = camera("Side · slightly forward", (3.25, .84, 1.14), (0, .12, .92), 2.17)
    camera("Three-quarter · right", (2.50, 2.90, 1.35), (0, .12, .92), 2.17)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
