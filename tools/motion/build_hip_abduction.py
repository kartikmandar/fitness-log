#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log supported sideways leg lift."""

import argparse
from math import atan2, cos, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_calf_raise import add_counter, balancing_hands
from build_glute_bridge import BRIDGE_LEGS
from build_kickstand_hinge import knee_toward_toes
from build_pushup import (
    RIGHT, ROOT, animate, blend_amount, camera, elbow_at, export_glb, make_rig,
)
from pushup_avatar import flat_standing_footwear, model_avatar


MOTION_ID = "supported-hip-abduction"
HALF = 5.0
DURATION = 2 * HALF
FOOT_X, HIP_X = .119, .100
SOLE_CENTER, ANKLE_HEIGHT = .026, .107
PELVIS_DEPTH = -.012
STANCE_SHIFT = .092
LEG_REACH = .7593
LIFT_ANGLE = radians(23)
PHASES = {
    "setup_right": {"start": 0.0, "cue": "Stand tall and rest your left hand on the counter."},
    "shift_right": {"start": .35, "cue": "Shift your weight onto your left foot before lifting."},
    "lift_right": {"start": 1.15, "cue": "Lift your right leg sideways with toes facing forward."},
    "top_right": {"start": 2.45, "cue": "Keep both sides of your pelvis level."},
    "return_right": {"start": 2.85, "cue": "Lower your right foot slowly until both feet are flat."},
    "settle_right": {"start": 4.1, "cue": "Settle both feet before switching sides."},
    "setup_left": {"start": HALF, "cue": "Keep your left hand on the counter."},
    "shift_left": {"start": HALF + .35, "cue": "Shift your weight onto your right foot before lifting."},
    "lift_left": {"start": HALF + 1.15, "cue": "Lift your left leg sideways with toes facing forward."},
    "top_left": {"start": HALF + 2.45, "cue": "Keep both sides of your pelvis level."},
    "return_left": {"start": HALF + 2.85, "cue": "Lower your left foot slowly until both feet are flat."},
    "settle_left": {"start": HALF + 4.1, "cue": "Settle both feet before the next lift."},
}


def progress(seconds, start, end):
    return blend_amount(max(0, min(1, (seconds - start) / (end - start))))


def pose_at(seconds):
    moving = 1 if seconds < HALF else -1
    local = seconds if moving == 1 else seconds - HALF
    shift = STANCE_SHIFT * (progress(local, .35, 1.10) - progress(local, 4.25, 4.89))
    lift = progress(local, 1.15, 2.45) - progress(local, 2.85, 4.10)
    # During the weight transfer, keep both shoes stationary and make the small
    # vertical adjustment the straight, length-preserving moving leg requires.
    leg_offset = FOOT_X - HIP_X + shift
    leg_vertical = sqrt(LEG_REACH ** 2 - PELVIS_DEPTH ** 2 - leg_offset ** 2)
    pelvis = Vector((-moving * shift, PELVIS_DEPTH, ANKLE_HEIGHT + leg_vertical))
    up = Vector((0, 0, 1))
    forward = Vector((0, 1, 0))
    chest = pelvis + up * .54
    neck = chest + up * .035
    head = neck + up * .125
    bones = {
        "Pelvis": (pelvis, pelvis + up * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + up * .185, "Neck"),
    }

    for side, sign in (("R", 1), ("L", -1)):
        hip = pelvis + RIGHT * (sign * HIP_X)
        ankle = Vector((sign * FOOT_X, 0, ANKLE_HEIGHT))
        if sign == moving and lift > 0:
            start = atan2(leg_offset, leg_vertical)
            angle = start + (LIFT_ANGLE - start) * lift
            radius = sqrt(leg_offset ** 2 + leg_vertical ** 2)
            ankle = hip + Vector((sign * radius * sin(angle), -PELVIS_DEPTH, -radius * cos(angle)))
        knee = knee_toward_toes(hip, ankle)
        shoe = ankle + up * (SOLE_CENTER - ANKLE_HEIGHT) + forward * .048
        shoulder = chest + RIGHT * (sign * .176)
        if side == "L":
            wrist = Vector((-.314, .197, 1.024))
            elbow = elbow_at(shoulder, wrist, sign)
            palm = wrist + Vector((-.65, .75, -.10)).normalized() * .106
        else:
            elbow = shoulder + Vector((.076, -.064, -1)).normalized() * .309
            wrist = elbow + Vector((-.037, .106, -1)).normalized() * .27
            palm = wrist + Vector((-.05, .06, -1)).normalized() * .106
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, ankle + forward * .113, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + forward * .066, None),
        })
    return bones


def build_lift_avatar(rig, *, band=None):
    # The two original rigid thigh rings keep the loop's width and offset
    # stable while the connected clothing deforms through the hip and knee.
    character = model_avatar(rig, hands=balancing_hands, shoes=flat_standing_footwear,
                             sleeve_trim={"R": "seam"}, right_knee_trim="seam", leg_profile=BRIDGE_LEGS,
                             rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                             shoulder_smoothing=False, extras=band)
    add_counter(character.data.materials[0])


def lift_cameras():
    target = (-.075, .085, .88)
    camera("Front · standing", (-.075, 3.2, .88), target, 2.05)
    bpy.context.scene.camera = camera("Side · right and forward", (2.65, 1.61, 1.14), target, 2.05)
    camera("Three-quarter · left", (-2.37, 2.18, 1.28), target, 2.05)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{MOTION_ID}.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    build_lift_avatar(rig)
    markers = [(phase["start"], name.replace("_", " ").title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Supported sideways leg lift · both sides", markers=markers, duration=DURATION)
    lift_cameras()
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
