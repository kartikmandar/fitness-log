#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original alternating bent-knee glute bridge march.

Technique references:
https://sportsrehab.ucsf.edu/sites/g/files/tkssra10961/files/doc/Core_Strengthening_Basics_Protocol_Nov2025.pdf#page=2
https://www.navyfitness.org/modules/media/?__cb=636310530516200000&do=download&id=6a1ab6c0-292d-4ba9-a6d8-449535d39836#page=5
"""

import argparse
from math import pi, radians
from pathlib import Path

import bpy
from mathutils import Quaternion

from build_glute_bridge import ROLLS, build_bridge_avatar, pose_at as bridge_pose_at
from build_pull_up import eased_phase
from build_pushup import RIGHT, ROOT, animate, camera, export_glb, make_rig


MOTION_ID = "fitnesslog-bent-knee-glute-bridge-march"
CLIP = "Bent-knee glute bridge march · alternating planted support"
DURATION, FPS = 8.8, 30
RAISE_END, LEFT_REPLANT = 1.65, 6.75
FORM_REFERENCE = "https://sportsrehab.ucsf.edu/sites/g/files/tkssra10961/files/doc/Core_Strengthening_Basics_Protocol_Nov2025.pdf#page=2"
PHASES = {
    "setup": {"start": 0.0, "cue": "Lie on your back with knees bent, both feet flat, and arms resting by your sides."},
    "raise": {"start": .4, "cue": "Press through both feet to lift your hips. Keep your upper back on the mat."},
    "lift_right": {"start": 1.90, "cue": "Keep your hips level and your left foot flat. Lift your bent right knee toward you."},
    "hold_right": {"start": 2.90, "cue": "Pause with your right knee bent. Keep your hips at the same height."},
    "return_right": {"start": 3.25, "cue": "Lower your right foot under control and set it back down in the same spot."},
    "switch_left": {"start": 4.15, "cue": "Let both feet settle on the mat before lifting your left knee."},
    "lift_left": {"start": 4.50, "cue": "Keep your hips level and your right foot flat. Lift your bent left knee toward you."},
    "hold_left": {"start": 5.50, "cue": "Pause without letting either side of your pelvis drop."},
    "return_left": {"start": 5.85, "cue": "Lower your left foot and set it back down in the same spot."},
    "lower": {"start": 7.10, "cue": "With both feet flat again, lower your hips gently to the mat."},
    "reset": {"start": 8.32, "cue": "Settle with both feet on the mat before lifting again."},
}


def bridge_time(seconds):
    raise_start, lower_start, reset = (PHASES[key]["start"] for key in ("raise", "lower", "reset"))
    if seconds <= raise_start or seconds >= reset:
        return 0
    if seconds < RAISE_END:
        return .4 + 1.5 * (seconds - raise_start) / (RAISE_END - raise_start)
    if seconds <= lower_start:
        return 1.9
    return 2.3 + 1.3 * (seconds - lower_start) / (reset - lower_start)


def march_leg(bones, side, lift):
    hip, knee, _ = bones[f"Thigh.{side}"]
    _, ankle, _ = bones[f"Shin.{side}"]
    _, toe, _ = bones[f"Shoe.{side}"]
    sole, sole_end, _ = bones[f"Toe contact.{side}"]

    # Raise at the hip with the knee still bent. The shin closes a few
    # degrees relative to the thigh, and the shoe follows it at the ankle.
    hip_turn = Quaternion(RIGHT, radians(-61 * lift))
    shin_turn = Quaternion(RIGHT, radians(-56 * lift))
    raised_knee = hip + hip_turn @ (knee - hip)
    raised_ankle = raised_knee + shin_turn @ (ankle - knee)
    raised_toe = raised_ankle + shin_turn @ (toe - ankle)
    raised_sole = raised_ankle + shin_turn @ (sole - ankle)
    raised_sole_end = raised_ankle + shin_turn @ (sole_end - ankle)
    bones.update({
        f"Thigh.{side}": (hip, raised_knee, "Pelvis"),
        f"Shin.{side}": (raised_knee, raised_ankle, f"Thigh.{side}"),
        f"Shoe.{side}": (raised_ankle, raised_toe, f"Shin.{side}"),
        f"Toe contact.{side}": (raised_sole, raised_sole_end, "Pelvis"),
    })


def pose_at(seconds):
    # The shoulders roll onto the existing bridge support once. Hold that
    # pelvis and back pose fixed for both marches and the two-foot transfers.
    bones = bridge_pose_at(bridge_time(seconds))
    right = eased_phase(seconds, PHASES["lift_right"]["start"], PHASES["hold_right"]["start"],
                        PHASES["return_right"]["start"], PHASES["switch_left"]["start"])
    left = eased_phase(seconds, PHASES["lift_left"]["start"], PHASES["hold_left"]["start"],
                       PHASES["return_left"]["start"], LEFT_REPLANT)
    if right:
        march_leg(bones, "R", right)
    if left:
        march_leg(bones, "L", left)
    return bones


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/glute-bridge-march.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original bent-knee bridge march illustration"
    rig["form_reference"] = FORM_REFERENCE
    rig["coach"] = PHASES
    build_bridge_avatar(rig, right_knee_trim="accent")
    markers = [(phase["start"], name.replace("_", " ").title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip=CLIP, markers=markers, rolls=ROLLS, duration=DURATION, fps=FPS)
    bpy.context.scene.render.resolution_y = bpy.context.scene.render.resolution_x
    front = camera("Front · overhead", (0, -.05, 3.10), (0, -.05, 0), 2.12)
    front.rotation_euler = (front.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right", (3.25, -.04, .51), (0, -.04, .30), 2.13)
    camera("Three-quarter · right", (3.30, -1.48, 1.32), (0, -.07, .25), 2.22)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
