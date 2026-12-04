#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log standing dumbbell biceps curl."""

import argparse
from math import cos, radians, sin
from pathlib import Path

import bpy
from mathutils import Vector

from build_bodyweight_squat import flat_footwear, leg_geometry
from build_dumbbell_bench_press import dumbbells
from build_pushup import RIGHT, ROOT, animate, blend_amount, camera, export_glb, make_rig, model_avatar


MOTION_ID = "oedb-92"
DURATION = 5
PHASES = {
    "setup": {"start": 0.0, "cue": "Stand tall with both feet flat. Hold the dumbbells by your sides, palms forward."},
    "curl": {"start": .4, "cue": "Bend both elbows together. Keep your upper arms close to your sides."},
    "top": {"start": 2.0, "cue": "Pause near shoulder height with your wrists in line with your forearms."},
    "lower": {"start": 2.35, "cue": "Lower the weights smoothly. Keep your chest and shoulders steady."},
    "reset": {"start": 4.55, "cue": "Let your arms straighten and the dumbbells settle before the next curl."},
}


def curl_amount(seconds):
    curl, top, lower, reset = (PHASES[phase]["start"] for phase in ("curl", "top", "lower", "reset"))
    if seconds <= curl or seconds >= reset:
        return 0
    if seconds < top:
        return blend_amount((seconds - curl) / (top - curl))
    if seconds < lower:
        return 1
    return 1 - blend_amount((seconds - lower) / (reset - lower))


def pose_at(seconds):
    legs = {side: leg_geometry(0, sign) for side, sign in (("R", 1), ("L", -1))}
    pelvis = (legs["R"][0] + legs["L"][0]) * .5
    spine = Vector((0, sin(radians(2.5)), cos(radians(2.5))))
    chest = pelvis + spine * .54
    neck = chest + spine * .035
    head = neck + spine * .125
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
    }

    angle = radians(16 + 114 * curl_amount(seconds))
    for side, sign in (("R", 1), ("L", -1)):
        hip, knee, ankle, foot_forward = legs[side]
        sole = Vector((ankle.x, ankle.y, .026)) + foot_forward * .048
        toe = sole + foot_forward * .121 + Vector((0, 0, .008))
        shoulder = chest + RIGHT * (sign * .185)
        upper_arm = Vector((sign * .178, .06, -1)).normalized()
        elbow = shoulder + upper_arm * .309
        # The small outward angle in the forearm leaves room for the weights.
        # Forearm, palm and handle rotate together without bending the wrist.
        forearm = Vector((sign * .175, sin(angle), -cos(angle))).normalized()
        wrist = elbow + forearm * .270
        grip = wrist + forearm * .063
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + forearm * .112, f"Forearm.{side}"),
            f"Grip weight.{side}": (grip, grip + forearm * .08, f"Palm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (sole, sole + foot_forward * .066, None),
        })
    return bones


def curl_hand(model, side):
    # Palms face forward at setup. The thumb wraps on the outside of each
    # hand and the finger pads close around the far side of the handle.
    palm = f"Palm.{side}"
    sign = 1 if side == "R" else -1
    model.loft(palm, [(-.022, .025, .020), (.015, .029, .024), (.037, .033, .027),
                      (.053, .033, .025), (.059, .032, .023)], "skin", center_z=-.014)
    for finger in range(4):
        x = sign * (-.028 + .018 * finger)
        model.oval(palm, (x, .069, .001), (.011, .021, .023), "skin", sides=10)
    model.oval(palm, (sign * .031, .060, .012), (.012, .023, .013), "skin", sides=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/dumbbell-biceps-curl.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    model_avatar(rig, footwear=flat_footwear, hands=curl_hand, extras=dumbbells)
    animate(rig, pose_at, clip="Dumbbell biceps curl · controlled bilateral curl",
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()], duration=DURATION)
    camera("Front · standing", (0, 3.10, .875), (0, .13, .875), 2.04)
    bpy.context.scene.camera = camera("Side · right", (3, .15, .875), (0, .15, .875), 2.04)
    camera("Three-quarter · right", (2.37, 2.18, 1.21), (0, .13, .875), 2.04)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
