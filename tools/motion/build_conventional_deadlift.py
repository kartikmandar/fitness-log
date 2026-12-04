#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log conventional floor deadlift.

Technique references:
https://www.nasm.org/resource-center/exercise-library/barbell-deadlift
https://www.crossfit.com/essentials/the-deadlift?topicId=article.201812301245
https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/184.yaml
"""

import argparse
from functools import partial
from math import cos, exp, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_barbell_rdl import BAR, PALM_REACH, add_barbell, wrapped_hand
from build_pushup import RIGHT, ROOT, animate, camera, export_glb, make_rig
from pushup_avatar import ARM, flat_standing_footwear, model_avatar, smoothstep


MOTION_ID = "oedb-184"
CLIP = "Conventional deadlift · bilateral floor pull"
DURATION = 4.8
PLATE_RADIUS = .225
HIP_WIDTH = .105
SHOULDER_WIDTH = .194
GRIP_WIDTH = .225
SHIN_LENGTH = .365
THIGH_LENGTH = .395
TRUNK_LENGTH = .54
UPPER_ARM_LENGTH = .309
FOREARM_LENGTH = .270
# Shorten the shoulder-to-wrist reach slightly to keep a soft elbow.
ARM_REACH = .57855
SAGITTAL_GRIP_REACH = sqrt((ARM_REACH + PALM_REACH) ** 2 - (GRIP_WIDTH - SHOULDER_WIDTH) ** 2)
PHASES = {
    "setup": {"start": 0.0, "cue": "Set the bar over midfoot. Bend at your hips and knees, and grip just outside your legs."},
    "lift": {"start": .45, "cue": "Brace, then push through both feet. Let your hips and shoulders rise together and keep the bar close."},
    "lockout": {"start": 1.9, "cue": "Stand tall with your hips and knees extended. Keep your arms long and finish without leaning back."},
    "lower": {"start": 2.25, "cue": "Send your hips back first. As the bar clears your knees, bend them further to guide the plates down."},
    "reset": {"start": 4.35, "cue": "Settle both plates on the floor and reset your brace before the next lift."},
}


def axis(angle):
    angle = radians(angle)
    return Vector((0, sin(angle), cos(angle)))


def lift_progress(seconds):
    lift, top, lower, landed = (PHASES[key]["start"] for key in ("lift", "lockout", "lower", "reset"))
    if seconds < top:
        return smoothstep((seconds - lift) / (top - lift))
    return 1 - smoothstep((seconds - lower) / (landed - lower))


def lower_body(progress):
    ankle = Vector((0, 0, .107))
    # The shins start close to the bar and move back early to give the shaft
    # a clear route past the knees. Above them, hip extension drives the finish.
    knee = ankle + axis(1.8 + 13.5 * (1 - progress) ** 3) * SHIN_LENGTH
    thigh = -4 - 64 * (1 - progress) ** 1.12 + 3 * exp(-((progress - .43) / .20) ** 2)
    pelvis = knee + axis(thigh) * THIGH_LENGTH
    return ankle, knee, pelvis


def shaft_depth(progress):
    # Small changes track the front of the shin, the knee clearance, and the
    # thigh. The shaft stays in a narrow band near the middle of the shoes.
    toe_side_clearance = .008 * exp(-((progress - .12) / .15) ** 2)
    knee_clearance = .016 * exp(-((progress - .38) / .16) ** 2)
    thigh_follow = .026 * exp(-((progress - .73) / .17) ** 2)
    return .088 + toe_side_clearance + knee_clearance - thigh_follow + .006 * progress ** 9


def lockout_height():
    _, _, pelvis = lower_body(1)
    shoulder = pelvis + axis(2) * TRUNK_LENGTH
    reach = sqrt(SAGITTAL_GRIP_REACH ** 2 - (shoulder.y - shaft_depth(1)) ** 2)
    return shoulder.z - reach


LOCKOUT_HEIGHT = lockout_height()


def torso_for_bar(pelvis, bar):
    # Intersect the hip-to-shoulder circle with the shoulder-to-grip circle.
    # The forward solution keeps the original bone lengths, neutral torso
    # and the palms at the two fixed positions on the shaft.
    direction = (bar - pelvis).normalized()
    distance = (bar - pelvis).length
    along = (TRUNK_LENGTH ** 2 - SAGITTAL_GRIP_REACH ** 2 + distance ** 2) / (2 * distance)
    forward = Vector((0, -direction.z, direction.y))
    chest = pelvis + direction * along + forward * sqrt(TRUNK_LENGTH ** 2 - along ** 2)
    return chest, (chest - pelvis).normalized()


def pose_at(seconds):
    progress = lift_progress(seconds)
    ankle_center, knee_center, pelvis = lower_body(progress)
    bar = Vector((0, shaft_depth(progress), PLATE_RADIUS + progress * (LOCKOUT_HEIGHT - PLATE_RADIUS)))
    chest, spine = torso_for_bar(pelvis, bar)
    neck = chest + spine * .035
    head = neck + spine * .125
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
        BAR: (bar, bar + Vector((0, .1, 0)), None),
    }

    for side, sign in (("R", 1), ("L", -1)):
        foot_offset = RIGHT * (sign * HIP_WIDTH)
        ankle = ankle_center + foot_offset
        knee = knee_center + foot_offset
        hip = pelvis + foot_offset
        shoe = foot_offset + Vector((0, .048, .026))
        toe = shoe + Vector((0, .121, .008))
        shoulder = chest + RIGHT * (sign * SHOULDER_WIDTH)
        grip = bar + RIGHT * (sign * GRIP_WIDTH)
        arm_axis = (grip - shoulder).normalized()
        wrist = grip - arm_axis * PALM_REACH
        distance = (wrist - shoulder).length
        along = (UPPER_ARM_LENGTH ** 2 - FOREARM_LENGTH ** 2 + distance ** 2) / (2 * distance)
        outward = (RIGHT * sign - arm_axis * (sign * arm_axis.x)).normalized()
        elbow = shoulder + arm_axis * along + outward * sqrt(UPPER_ARM_LENGTH ** 2 - along ** 2)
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/conventional-deadlift.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(lambda _: pose_at(1.15), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    model_avatar(rig, hands=partial(wrapped_hand, grip_x=GRIP_WIDTH, wrist_bar_blend=.48),
                 shoes=flat_standing_footwear,
                 extras=partial(add_barbell, plate_radius=PLATE_RADIUS), connected_hands=True,
                 rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                 shoulder_smoothing=False, shirt_options={"shoulder_starts": {"R": 17, "L": 8}},
                 sleeve_trim={"R": "fabric", "L": "fabric"},
                 arm_profile=((.036,.052,.049), (.074,.055,.052), *ARM[1:]))
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip=CLIP, markers=markers, duration=DURATION)
    bpy.context.scene.render.resolution_y = bpy.context.scene.render.resolution_x
    camera("Front · standing", (0, 3.8, 1.08), (0, .02, .92), 2.18)
    bpy.context.scene.camera = camera("Side · slightly forward", (3.25, 1.58, 1.27), (0, .02, .92), 2.18)
    camera("Three-quarter · right", (2.50, 2.92, 1.43), (0, .02, .92), 2.18)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
