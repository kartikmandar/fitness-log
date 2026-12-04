#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original alternating opposite-arm-and-leg Dead Bug.

Pinned exercise definition:
https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/2505.yaml
Technique reference:
https://www.nasm.org/resource-center/exercise-library/dead-bug
"""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_curl_up import CURL_SHIRT, ROLLS as SUPINE_ROLLS, SPINE_PIVOT
from build_hollow_body_hold import long_footwear
from build_pushup import RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig, relaxed_hand
from pushup_avatar import CUFFED_LEG, model_avatar


MOTION_ID = "dead-bug"
DURATION = 8.0
FPS = 20
MAT = "Exercise mat"
# Space the fabric around the knee crease so it folds from straight to tabletop.
LEGS = (*CUFFED_LEG[:5], (.345, .048, .045), (.395, .046, .039), (.453, .047, .045), *CUFFED_LEG[9:])
ROLLS = {
    **SUPINE_ROLLS, "Shoe.R": pi, "Shoe.L": pi,
    "Forearm.R": pi / 2, "Forearm.L": -pi / 2,
    "Palm.R": pi / 2, "Palm.L": -pi / 2,
}
# The phase side names refer to the leg. The reaching arm is always opposite.
PHASES = {
    "setup": {"start": 0.0, "cue": "Lie back, hands above your shoulders and knees above your hips. Brace with your lower back against the mat."},
    "reach_left": {"start": .4, "cue": "Reach your right arm overhead as you slowly straighten your left leg."},
    "hover_left": {"start": 1.9, "cue": "Hover your right hand and left heel. Stop sooner if your lower back starts to lift."},
    "return_left": {"start": 2.3, "cue": "Bring your right hand and left knee back over the shoulder and hip together."},
    "switch": {"start": 3.85, "cue": "Hold tabletop, keep your lower back down, and switch to the other pair."},
    "reach_right": {"start": 4.4, "cue": "Reach your left arm overhead as you slowly straighten your right leg."},
    "hover_right": {"start": 5.9, "cue": "Hover your left hand and right heel. Keep your pelvis still."},
    "return_right": {"start": 6.3, "cue": "Bring your left hand and right knee back with control."},
    "reset": {"start": 7.85, "cue": "Finish in tabletop with the same lower-back contact."},
}


def reach_at(seconds, side):
    reach, hover, recover = (PHASES[f"{phase}_{side}"]["start"] for phase in ("reach", "hover", "return"))
    settle = PHASES["switch" if side == "left" else "reset"]["start"]
    out = max(0, min(1, (seconds - reach) / (hover - reach)))
    back = max(0, min(1, (seconds - recover) / (settle - recover)))
    return blend_amount(out) - blend_amount(back)


def arm_step(length, medial_shift, angle):
    sagittal = sqrt(length ** 2 - medial_shift ** 2)
    return Vector((medial_shift, sagittal * sin(angle), sagittal * cos(angle)))


def pose_at(seconds):
    pelvis = Vector((0, -.16, .1052))
    spine = Vector((0, 1, .009)).normalized()
    lumbar = pelvis + spine * SPINE_PIVOT
    chest = pelvis + spine * .54
    head = Vector((0, .54, .108))
    neck = head - (head - chest).normalized() * .125
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (lumbar, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + Vector((0, .185, 0)), "Neck"),
    }

    right_leg = reach_at(seconds, "right")
    left_leg = reach_at(seconds, "left")
    for side, sign, leg, arm in (("R", 1, right_leg, left_leg), ("L", -1, left_leg, right_leg)):
        hip = pelvis + RIGHT * (sign * .104)
        # Extend the knee while the thigh lowers. The shin starts
        # parallel to the mat and the knee retains a soft bend at the hover.
        thigh_tilt, shin_tilt = radians(86 * leg), radians(4 * leg)
        knee = hip + Vector((0, -sin(thigh_tilt), cos(thigh_tilt))) * .395
        ankle = knee + Vector((0, -cos(shin_tilt), -sin(shin_tilt))) * .365
        foot_pitch = radians(13 + 69 * leg)
        forward = Vector((0, -sin(foot_pitch), cos(foot_pitch)))
        forefoot = ankle + forward * .140

        shoulder = chest + RIGHT * (sign * .176)
        elbow = shoulder + arm_step(.309, -sign * .016 * arm, radians(94 * arm))
        wrist = elbow + arm_step(.270, -sign * .009 * arm, radians(93 * arm))
        palm = wrist + arm_step(.106, 0, radians(92 * arm))
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, forefoot, f"Shin.{side}"),
            f"Toe contact.{side}": (forefoot, forefoot + forward * .065, f"Shoe.{side}"),
        })
    return bones


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{MOTION_ID}.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    character = model_avatar(
        rig, hands=relaxed_hand, shoes=long_footwear, sleeve_trim={"R": "seam", "L": "seam"},
        rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, shirt_profile=CURL_SHIRT,
        pelvis_depth=.1051, hair_depth=.041, shoulder_smoothing=True, leg_profile=LEGS,
        shirt_options={"root": "Pelvis", "shoulder_level": 6, "blend": (.14, .33),
                       "collar_offset": SPINE_PIVOT},
    )
    add_box_prop(MAT, character.data.materials[0], (
        ((-.395, -1.08, -.014), (.395, 1.21, 0), ("86a69b", "9fb7ae", "d3e2d9")),
    ))
    markers = [(phase["start"], name.replace("_", " ").title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Dead bug · opposite arm and leg", rolls=ROLLS,
            markers=markers, duration=DURATION, fps=FPS)

    front = camera("Front · overhead", (0, .065, 3.40), (0, .065, 0), 2.53)
    front.rotation_euler = (front.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right and elevated", (3.40, .065, .53), (0, .065, .265), 2.53)
    camera("Three-quarter · right", (2.45, -.66, 1.81), (0, .065, .26), 2.55)

    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
