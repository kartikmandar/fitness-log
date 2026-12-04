#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log single-leg glute bridge."""

import argparse
from math import pi, radians
from pathlib import Path

import bpy
from mathutils import Quaternion

from build_glute_bridge import ROLLS, build_bridge_avatar, pose_at as bridge_pose_at
from build_pushup import RIGHT, ROOT, animate, camera, export_glb, make_rig


MOTION_ID = "oedb-1740"
FILENAME = "single-leg-glute-bridge.glb"
DURATION = 6.0
LOWER_END = 5.3
FORM_REFERENCE = "https://www.wwl.nhs.uk/media/.leaflets/6214e8b7595955.98956280.pdf#page=4"
PHASES = {
    "setup": {
        "start": 0.0, "cue": "Lie back with your right foot flat. Extend your left leg alongside the right thigh.",
    },
    "raise": {
        "start": .65, "cue": "Press through your right foot and lift your hips as the left leg stays long.",
    },
    "hold": {
        "start": 2.2, "cue": "Pause with your hips level and your shoulder blades resting on the mat.",
    },
    "lower": {
        "start": 3.65, "cue": "Lower your hips smoothly. Keep the left leg raised and switch sides between sets.",
    },
}


def source_time(seconds):
    raise_start, hold_start, lower_start = (PHASES[phase]["start"] for phase in ("raise", "hold", "lower"))
    if seconds < raise_start or seconds >= LOWER_END:
        return 0
    if seconds < hold_start:
        return .4 + 1.5 * (seconds - raise_start) / (hold_start - raise_start)
    if seconds < lower_start:
        return 1.9
    return 2.3 + 1.3 * (seconds - lower_start) / (LOWER_END - lower_start)


def pose_at(seconds):
    # Reuse the bilateral clip's rolling upper-back support and fixed right shoe.
    bones = bridge_pose_at(source_time(seconds))
    right_hip, right_knee, _ = bones["Thigh.R"]
    hip, _, _ = bones["Thigh.L"]
    thigh_axis = (right_knee - right_hip).normalized()
    # A softly extended free knee avoids a rigid leg while the thighs stay parallel.
    shin_axis = Quaternion(RIGHT, radians(5)) @ thigh_axis
    knee = hip + thigh_axis * .395
    ankle = knee + shin_axis * .365

    foot_axis = Quaternion(RIGHT, radians(-24)) @ shin_axis
    shoe_up = foot_axis.cross(RIGHT)
    sole = ankle + foot_axis * .048 - shoe_up * .081
    toe = sole + foot_axis * .121 - shoe_up * .018
    bones.update({
        "Thigh.L": (hip, knee, "Pelvis"),
        "Shin.L": (knee, ankle, "Thigh.L"),
        "Shoe.L": (ankle, toe, "Shin.L"),
        "Toe contact.L": (sole, sole + foot_axis * .066, "Pelvis"),
    })
    return bones


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations" / FILENAME)
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_reference"] = FORM_REFERENCE
    rig["coach"] = PHASES
    build_bridge_avatar(rig, mat_start=-1.05, right_knee_trim="accent")
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Single-leg glute bridge · right foot planted", markers=markers, rolls=ROLLS,
            duration=DURATION, fps=60)
    front = camera("Front · overhead", (0, -.12, 3.10), (0, -.12, 0), 2.15)
    front.rotation_euler = (front.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right", (3, -.12, .21), (0, -.12, .21), 2.15)
    camera("Three-quarter · right", (2.15, -.88, 1.80), (0, -.12, .18), 2.15)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
