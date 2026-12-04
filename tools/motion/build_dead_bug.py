#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log arms-down dead bug."""

import argparse
from math import cos, pi, radians, sin
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_pushup import (
    RIGHT, ROOT, TORSO_PROFILE, add_box_prop, animate, camera, elbow_at, export_glb, make_rig, relaxed_hand,
    repetition_progress, standing_footwear,
)
from pushup_avatar import ARMS_ON_MAT, model_avatar


MOTION_ID = "arms-down-dead-bug"
MAT = "Exercise mat"
DURATION = 8.0
ROLLS = {name: pi for name in ("Pelvis", "Spine", "Neck", "Head", "Palm.R", "Palm.L", "Toe contact.R", "Toe contact.L")}
PHASES = {
    "setup": {"start": 0.0, "cue": "Rest your arms on the mat. Keep both knees above your hips."},
    "lower_right": {"start": 0.4, "cue": "Lower your right heel while the left leg stays still."},
    "hover_right": {"start": 1.9, "cue": "Hover the heel. Keep your pelvis still."},
    "return_right": {"start": 2.3, "cue": "Bring your right knee back above your hip."},
    "switch": {"start": 3.6, "cue": "Find the same setup on both sides."},
    "lower_left": {"start": 4.4, "cue": "Lower your left heel while the right leg stays still."},
    "hover_left": {"start": 5.9, "cue": "Hover the heel. Keep your pelvis still."},
    "return_left": {"start": 6.3, "cue": "Bring your left knee back above your hip."},
    "reset": {"start": 7.6, "cue": "Reset with both knees above your hips."},
}


def pose_at(seconds):
    pelvis = Vector((0, -.16, .1052))
    spine = Vector((0, 1, .009)).normalized()
    chest = pelvis + spine * .54
    head = Vector((0, .54, .108))
    neck = head - (head - chest).normalized() * .125
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + Vector((0, .185, 0)), "Neck"),
    }

    for side, sign, begins_at in (("R", 1, 0), ("L", -1, 4)):
        progress = repetition_progress(seconds - begins_at)
        tilt = radians(42.4 * progress)
        hip = pelvis + RIGHT * (sign * .104)
        knee = hip + Vector((0, -sin(tilt), cos(tilt))) * .395
        ankle = knee + Vector((0, -cos(tilt), -sin(tilt))) * .365

        # Both segments rotate together at the hip. The shoe follows smoothly
        # while the moving heel finishes just above the mat.
        pitch = radians(13 + 34 * progress)
        shoe_forward = Vector((0, -sin(pitch), cos(pitch)))
        shoe_up = Vector((0, cos(pitch), sin(pitch)))
        shoe = ankle + shoe_forward * .048 - shoe_up * .081
        toe = shoe + shoe_forward * .116

        shoulder = chest + RIGHT * (sign * .176)
        wrist = Vector((sign * .266, -.165, .020))
        elbow = elbow_at(shoulder, wrist, sign)
        palm = wrist + Vector((0, -.106, 0))
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + shoe_forward * .066, f"Shoe.{side}"),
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
    character = model_avatar(rig, hands=relaxed_hand, shoes=standing_footwear, sleeve_trim={"R": "seam", "L": "seam"},
                             rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, shirt_profile=TORSO_PROFILE,
                             pelvis_depth=.1051, hair_depth=.041, shoulder_smoothing=False, arm_profile=ARMS_ON_MAT)
    add_box_prop(MAT, character.data.materials[0], (
        ((-.385, -.865, -.014), (.385, .825, 0), ("86a69b", "9fb7ae", "d3e2d9")),
    ))
    markers = [(phase["start"], name.replace("_", " ").title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Arms-down dead bug · alternating heel hover", markers=markers, rolls=ROLLS, duration=DURATION)
    front = camera("Front · overhead", (0, -.04, 3.10), (0, -.04, 0), 2.00)
    front.rotation_euler = (front.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right and elevated", (3, -.04, .63), (0, -.04, .20), 2.05)
    camera("Three-quarter · right", (2.15, -.80, 1.74), (0, -.04, .18), 2.05)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
