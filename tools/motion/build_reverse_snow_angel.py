#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log Reverse Snow Angel."""

import argparse
from math import cos, pi, radians, sin
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_prone_ywt_raises import arm_axis, fit_resting_support, reaching_hand, resting_footwear, roll_with_up
from build_pull_up import eased_phase
from build_pushup import RIGHT, ROOT, add_box_prop, animate, camera, export_glb, make_rig
from pushup_avatar import ARM, model_avatar


MOTION_ID = "oedb-1215"
FILENAME = "reverse-snow-angel.glb"
DURATION = 6.4
FPS = 60
SIDES = (("R", 1), ("L", -1))
PHASES = {
    "setup": {
        "start": 0.0, "cue": "Lie face down and reach overhead. Look toward the mat."
    },
    "sweep": {
        "start": .75, "cue": "Keep your arms long as you sweep them out and back. Keep your hips and legs on the mat."
    },
    "pause": {
        "start": 3.04, "cue": "Pause with your hands near your hips and your chest slightly lifted."
    },
    "return": {
        "start": 3.52, "cue": "Sweep back overhead along the same path. Lower your chest and arms after the reach."
    },
}
OVERHEAD = 5.78


def pose_at(seconds):
    raised = eased_phase(seconds, .16, PHASES["sweep"]["start"], OVERHEAD, 6.24)
    swept = eased_phase(seconds, *(PHASES[key]["start"] for key in ("sweep", "pause", "return")), OVERHEAD)
    pitch = radians(2.4 * raised)
    torso_axis = Vector((0, cos(pitch), sin(pitch)))
    pelvis = Vector((0, -.263, .102))
    spine = pelvis + Vector((0, 0, .009))
    chest = spine + torso_axis * .535
    neck = chest + torso_axis * .066
    head = neck + Vector((0, .128, -.001))
    bones = {
        "Pelvis": (pelvis, pelvis + Vector((0, .170, 0)), None),
        "Spine": (spine, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + Vector((0, .185, 0)), "Neck"),
    }

    upper_bearing = radians(12 + 160 * swept)
    fore_bearing = radians(11 + 161 * swept)
    upper_elevation = radians(-6 + 10 * raised)
    fore_elevation = radians(-3 + 5.8 * raised)
    for side, sign in SIDES:
        # A small symmetric shoulder path accompanies the sweep. The pelvis
        # and both lower limbs keep the same pose underneath the moving arms.
        shoulder = chest + Vector((sign * (.176 - .004 * swept), -.007 * swept, .006 * swept))
        elbow = shoulder + arm_axis(upper_bearing, upper_elevation, sign) * .309
        forearm_axis = arm_axis(fore_bearing, fore_elevation, sign)
        wrist = elbow + forearm_axis * .270
        hip = pelvis + RIGHT * (sign * .102)
        knee = hip + Vector((sign * .013, -.391, -.025))
        ankle = knee + Vector((sign * .003, -.389, -.024))
        toe = ankle + Vector((sign * .010, -.149, -.025))
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + forearm_axis * .115, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (toe, toe + Vector((0, -.065, 0)), "Pelvis"),
        })
    return bones


def arm_rolls(pose):
    rolls = {f"{joint}.{side}": pi for joint in ("Thigh", "Shin", "Shoe", "Toe contact") for side in "RL"}
    for side, sign in SIDES:
        upper = f"Upper arm.{side}"
        upper_axis = (pose[upper][1] - pose[upper][0]).normalized()
        # Gradual forearm rotation keeps the hands following the shoulder
        # arc without rolling through the starting pose as the arms reverse.
        hand_turn = radians(24 + 14 * (1 + upper_axis.y) / 2)
        for joint, factor in (("Upper arm", 0), ("Forearm", .6), ("Palm", 1)):
            name = f"{joint}.{side}"
            rolls[name] = roll_with_up(*pose[name][:2]) - sign * hand_turn * factor
    return rolls


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{FILENAME}")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sweep_midpoint = (PHASES["sweep"]["start"] + PHASES["pause"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(sweep_midpoint), motion_id=MOTION_ID, rolls=arm_rolls)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    avatar = model_avatar(
        rig, hands=reaching_hand, shoes=resting_footwear, extras=fit_resting_support, connected_hands=True,
        rounded_elbows=True, ankle_cuffs=True, pelvis_depth=.108, arm_profile=((.030, .055, .052), *ARM),
        # Spread the sleeve's transition into the fixed shirt across the long arc.
        arm_blend=(.035, .235),
        sleeve_trim={"R": "fabric", "L": "fabric"},
    )
    add_box_prop("Exercise mat", avatar.data.materials[0], (
        ((-.515, -1.315, -.012), (.515, 1.095, 0), ("749588", "91b0a4", "c2d6ca")),
    ))
    animate(
        rig, pose_at, clip="Reverse Snow Angel · continuous bilateral sweep", rolls=arm_rolls, duration=DURATION,
        fps=FPS, markers=[(phase["start"], name.title()) for name, phase in PHASES.items()],
    )
    overhead = camera("Front · overhead", (0, -.11, 3.80), (0, -.11, .13), 2.58)
    overhead.rotation_euler = (overhead.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right", (4.1, -.11, .61), (0, -.11, .12), 2.58)
    camera("Three-quarter · right", (2.65, -1.98, 2.52), (0, -.11, .12), 2.58)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
