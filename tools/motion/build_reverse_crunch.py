#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original floor reverse crunch.

Technique references:
https://www.acefitness.org/resources/everyone/exercise-library/76/reverse-crunch/
https://www.nasm.org/resource-center/blog/training/best-abs-exercises
"""

import argparse
from math import cos, pi, radians, sin
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_curl_up import CURL_SHIRT, SPINE_PIVOT
from build_dead_bug import MAT, ROLLS
from build_pushup import (
    RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, elbow_at, export_glb,
    make_rig, standing_footwear,
)
from pushup_avatar import ARMS_ON_MAT, model_avatar


MOTION_ID = "reverse-crunch"
DURATION = 4.8
FPS = 20  # Every coaching boundary falls on an authored frame.
PHASES = {
    "setup": {"start": 0.0, "cue": "Lie back, palms on the mat, with knees bent over your hips."},
    "curl": {"start": 0.45, "cue": "Exhale and curl your pelvis toward your ribs. Keep your knees bent."},
    "top": {"start": 1.65, "cue": "Pause with your tailbone raised and your upper back supported."},
    "lower": {"start": 2.0, "cue": "Inhale and uncurl slowly until your hips settle on the mat."},
    "reset": {"start": 4.35, "cue": "Finish with knees above your hips and shins level again."},
}


def curl_progress(seconds):
    curl, top, lower, reset = (PHASES[phase]["start"] for phase in ("curl", "top", "lower", "reset"))
    if seconds <= curl or seconds >= reset:
        return 0
    if seconds < top:
        return blend_amount((seconds - curl) / (top - curl))
    if seconds <= lower:
        return 1
    return 1 - blend_amount((seconds - lower) / (reset - lower))


def pose_at(seconds):
    progress = curl_progress(seconds)
    rest_pelvis = Vector((0, -.16, .1052))
    rest_axis = Vector((0, 1, .009)).normalized()
    lumbar = rest_pelvis + rest_axis * SPINE_PIVOT
    chest = rest_pelvis + rest_axis * .54
    head = Vector((0, .54, .108))
    neck = head - (head - chest).normalized() * .125

    # Roll around the lower-back contact near the mat. Smooth skin weights
    # carry the change through the waist while the rib cage stays supported.
    roll = Quaternion(RIGHT, radians(-24 * progress))
    pivot = Vector((0, rest_pelvis.y + .231, .014))
    pelvis = pivot + roll @ (rest_pelvis - pivot)
    bones = {
        "Pelvis": (pelvis, pelvis + (roll @ rest_axis) * .17, None),
        "Spine": (lumbar, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + Vector((0, .185, 0)), "Neck"),
    }

    # The legs travel as a tabletop unit with the pelvic curl. The thigh and
    # shin rotate together so the knees do not swing closed then open again.
    tilt = radians(17 * progress)
    thigh = Vector((0, sin(tilt), cos(tilt))) * .395
    shin = Vector((0, -cos(tilt), sin(tilt))) * .365
    pitch = radians(13) - tilt
    shoe_forward = Vector((0, -sin(pitch), cos(pitch)))
    shoe_up = Vector((0, cos(pitch), sin(pitch)))
    for side, sign in (("R", 1), ("L", -1)):
        hip = pelvis + RIGHT * (sign * .104)
        knee, ankle = hip + thigh, hip + thigh + shin
        shoe = ankle + shoe_forward * .048 - shoe_up * .081
        toe = shoe + shoe_forward * .116

        shoulder = chest + RIGHT * (sign * .176)
        wrist = Vector((sign * .382, -.124, .020))
        elbow = elbow_at(shoulder, wrist, sign)
        palm = wrist + Vector((sign * .039, -.099, 0))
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
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/reverse-crunch.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    character = model_avatar(
        rig, shoes=standing_footwear, sleeve_trim={"R": "seam", "L": "seam"},
        rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, shirt_profile=CURL_SHIRT,
        pelvis_depth=.1051, hair_depth=.041, shoulder_smoothing=False, arm_profile=ARMS_ON_MAT,
        shirt_options={"root": "Pelvis", "shoulder_level": 6, "blend": (.14, .33),
                       "collar_offset": SPINE_PIVOT},
    )
    add_box_prop(MAT, character.data.materials[0], (
        ((-.53, -.865, -.014), (.53, .825, 0), ("86a69b", "9fb7ae", "d3e2d9")),
    ))
    animate(rig, pose_at, clip="Reverse crunch · controlled pelvic curl", rolls=ROLLS,
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()], duration=DURATION, fps=FPS)

    front = camera("Front · overhead", (0, -.02, 3.10), (0, -.02, 0), 1.98)
    front.rotation_euler = (front.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right and elevated", (3.40, -.02, .54), (0, -.02, .23), 1.98)
    camera("Three-quarter · right", (2.15, -.88, 1.74), (0, -.02, .23), 2.04)

    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
