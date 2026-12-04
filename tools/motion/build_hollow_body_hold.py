#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original straight-leg floor Hollow Body Hold.

Pinned exercise definition:
https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/2510.yaml
Hold geometry reference:
https://assets.crossfit.com/pdfs/seminars/SMERefs/Gymnastics/GymnasticsCourse_SeminarGuide.pdf#page=15
"""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_curl_up import CURL_SHIRT, ROLLS as SUPINE_ROLLS, SPINE_PIVOT, rising_axis
from build_pushup import RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig, relaxed_hand
from pushup_avatar import model_avatar


MOTION_ID = "hollow-body-hold"
DURATION = 9.4
FPS = 20
MAT = "Exercise mat"
ROLLS = {**SUPINE_ROLLS, "Shoe.R": pi, "Shoe.L": pi}
PHASES = {
    "setup": {"start": 0.0, "cue": "Lie back with straight legs together and arms reaching past your ears."},
    "brace": {"start": .45, "cue": "Gently tuck your pelvis and press your lower back into the mat."},
    "lift": {"start": .95, "cue": "Lift your shoulder blades and straight legs together. Keep your low back down."},
    "hold": {"start": 2.2, "cue": "Breathe steadily. Keep reaching long through your fingertips and toes."},
    "lower": {"start": 7.2, "cue": "Lower your legs and shoulder blades with control. Keep your low back down."},
    "reset": {"start": 8.8, "cue": "Settle back onto the mat before repeating."},
}


def stage(seconds, begins, ends):
    return blend_amount(max(0, min(1, (seconds - begins) / (ends - begins))))


def limb_step(length, lateral, vertical, direction):
    return Vector((lateral, direction * sqrt(length ** 2 - lateral ** 2 - vertical ** 2), vertical))


def pose_at(seconds):
    setup, lift, hold, lower, reset = (PHASES[phase]["start"] for phase in ("brace", "lift", "hold", "lower", "reset"))
    brace = stage(seconds, setup, lift) - stage(seconds, reset, 9.2)
    reach = stage(seconds, lift, hold) - stage(seconds, lower, reset)
    pelvis = Vector((0, -.16, .1072 - .0004 * brace))
    pelvis_axis = rising_axis(radians(3 * (1 - brace)))
    lumbar = Vector((0, pelvis.y + SPINE_PIVOT, .1082))
    thorax = rising_axis(radians(17 * reach))
    chest = lumbar + thorax * (.54 - SPINE_PIVOT)
    neck = chest + thorax * .035
    head = neck + rising_axis(radians(15 * reach)) * .125
    bones = {
        "Pelvis": (pelvis, pelvis + pelvis_axis * .17, None),
        "Spine": (lumbar, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + rising_axis(radians(13 * reach)) * .185, "Neck"),
    }

    # Long limbs lift together and keep their shape throughout the hold.
    leg_angle = radians(-1.76 + 10.76 * reach)
    foot_pitch = radians(12 - 5 * reach)
    forward = Vector((0, -cos(foot_pitch), sin(foot_pitch)))
    for side, sign in (("R", 1), ("L", -1)):
        hip = pelvis + RIGHT * (sign * .104)
        knee = hip + limb_step(.395, -sign * .036, sin(leg_angle) * .393, -1)
        ankle = knee + limb_step(.365, -sign * .018, sin(leg_angle) * .364, -1)
        forefoot = ankle + forward * .140

        shoulder = chest + RIGHT * (sign * .176)
        elbow = shoulder + limb_step(.309, -sign * .048, -.055 + .063 * reach, 1)
        wrist = elbow + limb_step(.270, -sign * .009, -.031 + .035 * reach, 1)
        palm = wrist + Vector((-sign * .003, .106, 0))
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


def long_footwear(surface, side):
    ankle, toe = f"Shoe.{side}", f"Toe contact.{side}"
    surface.loft(ankle, ((-.066,.028,.030),(-.035,.040,.055),(.014,.047,.052),(.070,.046,.039),
                         (.115,.045,.029),(.154,.041,.023)), "fabric", center_z=-.022)
    surface.loft(toe, ((-.061,.043,.018),(-.025,.046,.018),(.015,.043,.016),(.049,.030,.011)),
                 "sole", center_z=-.034)
    surface.loft(ankle, ((-.032,.039,.008),(.004,.043,.009),(.029,.044,.009)), "seam", center_z=.032)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/hollow-body-hold.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    character = model_avatar(
        rig, hands=relaxed_hand, shoes=long_footwear, sleeve_trim={"R": "seam", "L": "seam"},
        rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, shirt_profile=CURL_SHIRT,
        pelvis_depth=.1063, hair_depth=.041, shoulder_smoothing=True,
        shirt_options={"root": "Pelvis", "shoulder_level": 6, "blend": (.194, .335), "collar_offset": SPINE_PIVOT},
    )
    add_box_prop(MAT, character.data.materials[0], (
        ((-.36, -1.16, -.014), (.36, 1.17, 0), ("86a69b", "9fb7ae", "d3e2d9")),
    ))
    animate(rig, pose_at, clip="Hollow body hold · straight legs and arms", rolls=ROLLS, fps=FPS, duration=DURATION,
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()])

    front = camera("Front · overhead", (0, 0, 3.40), (0, 0, 0), 2.55)
    front.rotation_euler = (front.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right and elevated", (3.40, 0, .45), (0, 0, .13), 2.55)
    camera("Three-quarter · right", (2.40, -.78, 1.84), (0, 0, .14), 2.55)

    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
