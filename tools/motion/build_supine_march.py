#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log lying alternating march."""

import argparse
from math import pi, radians
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_glute_bridge import ROLLS, pose_at as planted_pose
from build_pushup import ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig, model_avatar


MOTION_ID = "supine-march"
DURATION = 8.0
MAT = "Exercise mat"
PHASES = {
    "setup": {"start": 0.0, "cue": "Rest both feet on the mat, knees bent and arms relaxed."},
    "lift_right": {"start": 0.4, "cue": "Lift your right foot a few centimetres. Keep your left foot planted."},
    "hold_right": {"start": 1.4, "cue": "Hold briefly with your hips and back still."},
    "lower_right": {"start": 2.4, "cue": "Set your right heel and forefoot back down gently."},
    "switch": {"start": 3.6, "cue": "Settle both feet on the mat before switching sides."},
    "lift_left": {"start": 4.4, "cue": "Lift your left foot a few centimetres. Keep your right foot planted."},
    "hold_left": {"start": 5.4, "cue": "Hold briefly with your hips and back still."},
    "lower_left": {"start": 6.4, "cue": "Set your left heel and forefoot back down gently."},
    "reset": {"start": 7.6, "cue": "Let both feet settle before the next march."},
}


def march_progress(time):
    if time < .4 or time >= 3.6:
        return 0.0
    if time < 1.4:
        return blend_amount(time - .4)
    if time < 2.4:
        return 1.0
    return 1.0 - blend_amount((time - 2.4) / 1.2)


def pose_at(seconds):
    bones = planted_pose(0)
    for side, begins_at in (("R", 0), ("L", 4)):
        progress = march_progress(seconds - begins_at)
        thigh, shin, shoe, sole = [f"{name}.{side}" for name in ("Thigh", "Shin", "Shoe", "Toe contact")]
        hip, knee, _ = bones[thigh]
        _, ankle, _ = bones[shin]
        # A small hip rotation carries both leg segments and keeps the knee
        # bent. The whole shoe lifts, staying parallel to the mat.
        pitch = Quaternion((1, 0, 0), -radians(6.0 * progress))
        next_knee = hip + pitch @ (knee - hip)
        next_ankle = hip + pitch @ (ankle - hip)
        translation = next_ankle - ankle
        bones[thigh] = (hip, next_knee, "Pelvis")
        bones[shin] = (next_knee, next_ankle, thigh)
        for joint in (shoe, sole):
            start, end, parent = bones[joint]
            bones[joint] = (start + translation, end + translation, parent)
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
    character = model_avatar(rig, grounded_shoes=True)
    add_box_prop(MAT, character.data.materials[0], (
        ((-.385, -.902, -.014), (.385, .825, 0), ("86a69b", "9fb7ae", "d3e2d9")),
    ))
    markers = [(phase["start"], name.replace("_", " ").title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Lying alternating march · low foot lift", markers=markers, rolls=ROLLS, duration=DURATION)
    front = camera("Front · overhead", (0, -.048, 3.10), (0, -.048, 0), 2.08)
    front.rotation_euler = (front.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right with foot-end offset", (3, -.66, .40), (0, -.048, .17), 2.10)
    camera("Three-quarter · right", (2.15, -.80, 1.70), (0, -.048, .17), 2.10)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
