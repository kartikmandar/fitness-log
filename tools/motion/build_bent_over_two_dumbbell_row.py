#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log standing two-dumbbell row."""

import argparse
from math import cos, pi, radians, sin
from pathlib import Path

import bpy
from mathutils import Vector

from build_dumbbell_bench_press import GRIP_REACH, dumbbells, press_hand
from build_kickstand_hinge import knee_toward_toes
from build_pull_up import eased_phase
from build_pushup import RIGHT, ROOT, animate, camera, export_glb, make_rig
from pushup_avatar import ARM, flat_standing_footwear, model_avatar


MOTION_ID = "openbody-row-dumbbell-bent-over-e48eb744f6"
FILENAME = "bent-over-two-dumbbell-row.glb"
DURATION = 5.2
FPS = 60
SIDES = (("R", 1), ("L", -1))
ROLLS = {f"{joint}.{side}": sign * pi / 2 for side, sign in SIDES for joint in ("Palm", "Grip weight")}
PHASES = {
    "setup": {"start": 0.0, "cue": "Send your hips back and soften both knees. Let the weights hang below your shoulders with your palms facing each other."},
    "pull": {"start": .45, "cue": "Draw both elbows back together toward your lower ribs. Keep your chest and hips still."},
    "hold": {"start": 2.0, "cue": "Pause with the weights beside your waist and your wrists in line with your forearms."},
    "lower": {"start": 2.65, "cue": "Lower both weights smoothly until your arms are long again. Keep the same hinge."},
}
RESET = 4.75


def pose_at(seconds):
    pulled = eased_phase(seconds, *(PHASES[key]["start"] for key in ("pull", "hold", "lower")), RESET)
    pelvis = Vector((0, -.150, .820))
    pitch = radians(49)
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

    upper_tilt = radians(3 + 72 * pulled)
    forearm_tilt = radians(1 + 9 * pulled)
    for side, sign in SIDES:
        hip = pelvis + RIGHT * (sign * .100)
        ankle = Vector((sign * .181, 0, .107))
        knee = knee_toward_toes(hip, ankle)
        shoe = ankle + Vector((0, .048, -.081))
        toe = shoe + Vector((0, .121, .008))

        # The shoulders move slightly toward each other on the pull. The
        # chest stays fixed and both forearms stay beneath their elbows.
        shoulder = chest + Vector((sign * (.176 - .003 * pulled), -.011 * pulled, .003 * pulled))
        upper_axis = Vector((sign * (.19 + .025 * pulled), -sin(upper_tilt), -cos(upper_tilt))).normalized()
        elbow = shoulder + upper_axis * .309
        hand_axis = Vector((sign * .045, sin(forearm_tilt), -cos(forearm_tilt))).normalized()
        wrist = elbow + hand_axis * .270
        grip = wrist + hand_axis * GRIP_REACH
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + hand_axis * .106, f"Forearm.{side}"),
            f"Grip weight.{side}": (grip, grip + hand_axis * .08, f"Palm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + Vector((0, .066, 0)), None),
        })
    return bones


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{FILENAME}")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bind_time = (PHASES["pull"]["start"] + PHASES["hold"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(bind_time), motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    # Keep the shoulder seam wide enough for the sleeve sweep in the fixed hinge.
    model_avatar(rig, hands=press_hand, shoes=flat_standing_footwear, connected_hands=True,
                 extras=dumbbells, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, shoulder_smoothing=False,
                 sleeve_trim={"R": "fabric", "L": "fabric"},
                 arm_profile=((.036, .051, .049), (.071, .054, .051), *ARM[1:]))
    animate(rig, pose_at, clip="Bent over two-dumbbell row · bilateral unsupported hinge", duration=DURATION, fps=FPS,
            rolls=ROLLS, markers=[(phase["start"], name.title()) for name, phase in PHASES.items()])
    bpy.context.scene.camera = camera("Front · centered", (0, 3.30, 1.26), (0, .11, .71), 1.75)
    camera("Side · right", (3.45, .11, 1.27), (0, .11, .71), 1.75)
    camera("Three-quarter · right", (2.50, 2.89, 1.66), (0, .11, .71), 1.89)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
