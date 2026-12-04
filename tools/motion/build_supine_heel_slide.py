#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log lying alternating heel slide."""

import argparse
from math import cos, pi, radians, sin
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_glute_bridge import ROLLS, pose_at as resting_bridge
from build_pushup import (
    ROOT, add_box_prop, animate, camera, export_glb, make_rig, model_avatar, repetition_progress, sagittal_knee,
)


MOTION_ID = "supine-heel-slide"
DURATION = 8.0
MAT = "Exercise mat"
PHASES = {
    "setup": {"start": 0.0, "cue": "Lie on your back with both knees bent and both feet resting on the mat."},
    "slide_right": {"start": .4, "cue": "Exhale and slide your right heel away along the mat."},
    "turn_right": {"start": 1.9, "cue": "Keep your hips still and the left foot planted."},
    "return_right": {"start": 2.3, "cue": "Bring your right heel back along the same path."},
    "switch": {"start": 3.6, "cue": "Settle both feet on the mat before changing sides."},
    "slide_left": {"start": 4.4, "cue": "Exhale and slide your left heel away along the mat."},
    "turn_left": {"start": 5.9, "cue": "Keep your hips still and the right foot planted."},
    "return_left": {"start": 6.3, "cue": "Bring your left heel back along the same path."},
    "reset": {"start": 7.6, "cue": "Return to the same bent-knee setup with both feet supported."},
}


def pose_at(seconds):
    bones = resting_bridge(0)
    for side, begins_at in (("R", 0), ("L", 4)):
        progress = repetition_progress(seconds - begins_at)
        hip = bones[f"Thigh.{side}"][0]
        heel = Vector((hip.x, -.631 - .185 * progress, 0))
        pitch = radians(14 * progress)
        forward = Vector((0, -cos(pitch), sin(pitch)))
        up = Vector((0, sin(pitch), cos(pitch)))
        # Rock at the ground-level vertex on the rear sole ring. In the flat
        # setup the forefoot shares that height. Only the heel remains down
        # as the working leg extends.
        center = heel + forward * .097 + up * .026
        ankle = center - forward * .048 + up * .081
        knee = sagittal_knee(hip, ankle)
        bones.update({
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, center + forward * .113, f"Shin.{side}"),
            f"Toe contact.{side}": (center, center + forward * .066, "Pelvis"),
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
    character = model_avatar(rig, grounded_shoes=True)
    add_box_prop(MAT, character.data.materials[0], (
        ((-.365, -1.105, -.014), (.365, .825, 0), ("86a69b", "9fb7ae", "d3e2d9")),
    ))
    markers = [(phase["start"], name.replace("_", " ").title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Lying alternating heel slide · supported range", markers=markers, rolls=ROLLS,
            duration=DURATION)
    overhead = camera("Overhead", (0, -.14, 3.10), (0, -.14, 0), 2.18)
    overhead.rotation_euler = (overhead.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right", (3, -.14, .20), (0, -.14, .20), 2.18)
    camera("Three-quarter · right", (2.15, -.80, 1.74), (0, -.14, .18), 2.18)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
