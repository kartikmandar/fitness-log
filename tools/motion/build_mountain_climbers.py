#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log hovering mountain climber.

Technique references:
https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/996.yaml
https://www.acefitness.org/resources/pros/expert-articles/4919/summer-boot-camp-core-workout/
https://www.acefitness.org/resources/everyone/blog/5602/10-minute-core-workout/
"""

import argparse
from math import asin, cos, radians, sin
from pathlib import Path

import bpy
from mathutils import Vector

from build_dumbbell_goblet_squat import GOBLET_LEGS
from build_pike_push_up import floor_hand
from build_pull_up import eased_phase
from build_pushup import RIGHT, ROOT, add_box_prop, animate, camera, elbow_at, export_glb, make_rig
from build_reverse_lunge import knee_at
from pushup_avatar import ARMS_ON_MAT, flat_articulated_footwear, model_avatar, smoothstep


MOTION_ID = "openbody-mountain-climber"
CLIP = "Mountain climbers · alternating knee drives with hovering toes"
MAT = "Mountain climber training mat"
DURATION, FPS = 4.6, 60
DRIVES = {
    "R": ((.42, .91, .98, 1.52), (1.90, 2.47, 2.54, 3.08)),
    "L": ((1.12, 1.69, 1.76, 2.30), (2.68, 3.25, 3.44, 4.14)),
}
PHASES = {
    "setup": {"start": 0.0, "cue": "Start in a high plank with both palms under your shoulders and your legs long."},
    "drive_right": {"start": .42, "cue": "Bring your right knee forward toward your ribs. Keep the right shoe above the mat."},
    "switch_left": {"start": .98, "cue": "Send your right leg back as you bring your left knee toward your ribs. Keep both palms planted."},
    "switch_right": {"start": 1.76, "cue": "Bring your right knee forward again as the left leg goes back. Keep your hips steady."},
    "switch_left_again": {"start": 2.54, "cue": "Switch to the left knee again. Keep the forward foot hovering and your shoulders above your hands."},
    "reset": {"start": 3.44, "cue": "Return to a long high plank with both rear forefeet and both palms supported."},
}


def drive_at(seconds, side):
    return sum(eased_phase(seconds, *interval) for interval in DRIVES[side])


def foot_at(sign, drive):
    # Keep a rear forefoot planted until the drive begins, then lift the
    # whole shoe. The forefoot can rock independently of the raised heel.
    swing = smoothstep((drive - .14) / .86)
    heel_angle = radians(51 - 14 * swing)
    toe_angle = radians(10 * swing)
    shoe_forward = Vector((0, cos(heel_angle), -sin(heel_angle)))
    shoe_up = Vector((0, sin(heel_angle), cos(heel_angle)))
    toe_forward = Vector((0, cos(toe_angle), -sin(toe_angle)))
    toe_up = Vector((0, sin(toe_angle), cos(toe_angle)))
    sole = Vector((sign * .103, -.769 + .600 * swing, .026 + .072 * swing + .120 * swing * (1 - swing)))
    ball = sole + toe_forward * .065 - toe_up * .026
    ankle = ball - shoe_forward * .113 + shoe_up * .107
    return ankle, ankle + shoe_forward * .113, sole, sole + toe_forward * .066


def pose_at(seconds):
    drives = {side: drive_at(seconds, side) for side in DRIVES}
    exchange = 4 * drives["R"] * drives["L"]
    # A small forward weight shift accompanies each exchange. Avoid raising
    # the hips or changing either palm position.
    pelvis = Vector((0, .007 * exchange, .465 + .002 * exchange))
    angle = asin((.620 - pelvis.z) / .54)
    spine = Vector((0, cos(angle), sin(angle)))
    chest = pelvis + spine * .54
    neck = chest + spine * .048
    head = neck + spine * .125
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
    }

    for side, sign in (("R", 1), ("L", -1)):
        hip = pelvis + RIGHT * (sign * .101)
        ankle, foot, toe, toe_edge = foot_at(sign, drives[side])
        knee = knee_at(hip, ankle)
        shoulder = chest + RIGHT * (sign * .176)
        wrist = Vector((sign * .193, .529, .045))
        elbow = elbow_at(shoulder, wrist, sign)
        palm = wrist + Vector((sign * .006, .112, -.035))
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, None),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, foot, f"Shin.{side}"),
            f"Toe contact.{side}": (toe, toe_edge, None),
        })
    return bones


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/mountain-climbers.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(lambda _: pose_at(1.31), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=floor_hand, shoes=flat_articulated_footwear, connected_hands=True,
                          rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, arm_profile=ARMS_ON_MAT,
                          leg_profile=GOBLET_LEGS, hip_blend=(.005, .235), knee_blend=(.095, .162),
                          sleeve_trim={"R": "fabric", "L": "fabric"}, right_knee_trim="accent")
    add_box_prop(MAT, avatar.data.materials[0], (
        ((-.343, -.824, -.012), (.343, .858, 0), ("729684", "8cae9c", "b6c8b7")),
    ))
    markers = [(phase["start"], name.replace("_", " ").title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip=CLIP, fps=FPS, duration=DURATION, markers=markers)
    bpy.context.scene.render.resolution_y = bpy.context.scene.render.resolution_x
    camera("Front · elevated", (0, 3.20, 1.60), (0, .025, .32), 2.05)
    bpy.context.scene.camera = camera("Side · slightly forward", (3.50, .79, .84), (0, .025, .32), 2.05)
    camera("Three-quarter · right", (2.61, 2.34, 1.34), (0, .025, .32), 2.05)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
