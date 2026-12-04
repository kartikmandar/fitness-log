#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original alternating bodyweight forward lunge.

Technique references:
https://www.acefitness.org/resources/everyone/exercise-library/94/forward-lunge/
https://doi.org/10.2519/jospt.2017.6336
"""

import argparse
from math import cos, radians, sin
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_pushup import RIGHT, ROOT, animate, camera, export_glb, make_rig, relaxed_hand
from build_reverse_lunge import flat_articulated_footwear, foot_at, knee_at, progress
from pushup_avatar import model_avatar


MOTION_ID = "fitnesslog-alternating-forward-lunge"
CLIP = "Forward lunge · alternate lead legs"
DURATION = 8.0
HALF = DURATION / 2
FPS = 60
STEP = .35
HEEL_TOUCH = 1.10
SOLE_DOWN = 1.27
BOTTOM = 1.95
PUSH = 2.25
LIFT_OFF = 2.80
FEET_TOGETHER = 3.78
PHASES = {
    "setup": {"start": 0.0, "cue": "Stand tall with your feet under your hips and your shoulders relaxed."},
    "step_right": {"start": STEP, "cue": "Step your right foot forward on its own track. Touch down with the heel first."},
    "lower_right": {"start": HEEL_TOUCH, "cue": "Let your right foot settle flat. Bend both knees and let the right knee follow your toes."},
    "bottom_right": {"start": BOTTOM, "cue": "Pause with the left knee above the floor and the left heel raised."},
    "return_right": {"start": PUSH, "cue": "Push through the right foot and step it back beside the left."},
    "switch_left": {"start": FEET_TOGETHER, "cue": "Stand tall with both feet down before you switch sides."},
    "step_left": {"start": HALF + STEP, "cue": "Step your left foot forward on its own track. Touch down with the heel first."},
    "lower_left": {"start": HALF + HEEL_TOUCH, "cue": "Let your left foot settle flat. Bend both knees and let the left knee follow your toes."},
    "bottom_left": {"start": HALF + BOTTOM, "cue": "Pause with the right knee above the floor and the right heel raised."},
    "return_left": {"start": HALF + PUSH, "cue": "Push through the left foot and step it back beside the right."},
    "reset": {"start": round(HALF + FEET_TOGETHER, 2), "cue": "Settle both feet on the floor before starting again."},
}


def lead_foot(sign, distance, height, toe_pitch):
    ankle, shoe, toe = foot_at(sign, -distance, height, 0)
    heel = ankle + Vector((0, -.049, -.107))
    toward_top = Quaternion(RIGHT, radians(toe_pitch))
    return (heel + toward_top @ (ankle - heel), heel + toward_top @ (shoe - heel),
            heel + toward_top @ (toe - heel), heel + toward_top @ (toe + Vector((0, .066, 0)) - heel))


def pose_at(seconds):
    lead = 1 if seconds < HALF else -1
    local = seconds if lead == 1 else seconds - HALF
    step = progress(local, STEP, HEEL_TOUCH)
    step_back = progress(local, LIFT_OFF, FEET_TOGETHER)
    stride = step - step_back
    swing = 4 * (step * (1 - step) + step_back * (1 - step_back))
    depth = progress(local, HEEL_TOUCH, BOTTOM) - progress(local, PUSH, 3.10)
    toe_pitch = 10 * progress(local, .65, HEEL_TOUCH) * (1 - progress(local, HEEL_TOUCH, SOLE_DOWN))
    pelvis = Vector((lead * (.036 * depth - .077 * swing), .255 * stride + .125 * depth,
                     .863 - .182 * stride - .152 * depth - .023 * swing))
    pitch = radians(2 + 3 * stride + 7 * depth)
    spine = Vector((0, sin(pitch), cos(pitch)))
    chest = pelvis + spine * .54
    neck = chest + spine * .035
    head = neck + spine * .125
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
    }

    for side, sign in (("R", 1), ("L", -1)):
        rear = sign != lead
        if rear:
            ankle, shoe, toe = foot_at(sign, 0, 0, 22 * stride + 25 * depth)
            toe_end = toe + Vector((0, .066, 0))
        else:
            ankle, shoe, toe, toe_end = lead_foot(sign, .72 * stride, .088 * swing, toe_pitch)
        hip = pelvis + RIGHT * (sign * .105)
        knee = knee_at(hip, ankle)
        shoulder = chest + RIGHT * (sign * .181)
        counter_swing = (.13 if rear else -.13) * swing
        upper = Vector((sign * .10, -.10 + counter_swing + .06 * depth, -1)).normalized()
        lower = Vector((-sign * .055, .15 + counter_swing + .20 * depth, -1)).normalized()
        elbow = shoulder + upper * .309
        wrist = elbow + lower * .27
        palm = wrist + lower * .106
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, shoe, f"Shin.{side}"),
            f"Toe contact.{side}": (toe, toe_end, None),
        })
    return bones


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/forward-lunge.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    model_avatar(rig, hands=relaxed_hand, shoes=flat_articulated_footwear, sleeve_trim={"R": "seam", "L": "seam"},
                 rounded_elbows=True, rounded_knees=True, right_knee_trim="accent", ankle_cuffs=True)
    markers = [(phase["start"], name.replace("_", " ").title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip=CLIP, markers=markers, duration=DURATION, fps=FPS)

    camera("Front · standing and raised", (0, 3.7, 1.47), (0, .32, .89), 2.07)
    bpy.context.scene.camera = camera("Side · right", (3.4, .32, .89), (0, .32, .89), 2.07)
    camera("Three-quarter · right", (2.60, 2.83, 1.24), (0, .32, .89), 2.07)

    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
