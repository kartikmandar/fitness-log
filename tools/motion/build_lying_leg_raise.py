#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Build the bilateral floor lying leg raise as an original animated glTF.

Technique references:
https://www.uwindsor.ca/kinesiology/sites/uwindsor.ca.kinesiology/files/apex_manual_oct_2020_-_vision_1.1.pdf#page=62
https://form.adamyale.com/exercises/lying-leg-raise/
https://pmc.ncbi.nlm.nih.gov/articles/PMC4792997/
"""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_curl_up import CURL_SHIRT
from build_hollow_body_hold import long_footwear
from build_pushup import (
    RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, elbow_at, export_glb, make_rig,
)
from pushup_avatar import ARMS_ON_MAT, model_avatar


MOTION_ID = "lying-leg-raise"
DURATION = 4.85
FPS = 60
MAT = "Exercise mat"
ROLLS = {name: pi for name in ("Pelvis", "Spine", "Neck", "Head", "Palm.R", "Palm.L", "Shoe.R", "Shoe.L",
                                "Toe contact.R", "Toe contact.L")}
PHASES = {
    "setup": {"start": 0.0, "cue": "Lie on your back. Keep your palms down and your knees softly bent."},
    "raise": {"start": .42, "cue": "Raise both legs together from your hips. Keep the bend in your knees steady."},
    "hold": {"start": 1.80, "cue": "Pause with your feet high and your shoulders and hips still."},
    "lower": {"start": 2.35, "cue": "Lower slowly. Keep your lower back steady and shorten the range if it arches."},
    "reset": {"start": 4.42, "cue": "Pause with your heels hovering before the next repetition."},
}


def stage(seconds, begins, ends):
    return blend_amount(max(0, min(1, (seconds - begins) / (ends - begins))))


def leg_segment(length, medial_shift, elevation):
    sagittal = sqrt(length ** 2 - medial_shift ** 2)
    return Vector((medial_shift, -sagittal * cos(elevation), sagittal * sin(elevation)))


def pose_at(seconds):
    raise_at, hold_at, lower_at, reset_at = (PHASES[phase]["start"] for phase in ("raise", "hold", "lower", "reset"))
    lift = radians(78) * (stage(seconds, raise_at, hold_at) - stage(seconds, lower_at, reset_at))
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

    # Rotate the thigh and shin through the same amount, retaining the soft knee bend.
    # A small fixed medial taper keeps the shoes close together without crossing.
    shoe_pitch = radians(56) + lift
    shoe_forward = Vector((0, -cos(shoe_pitch), sin(shoe_pitch)))
    for side, sign in (("R", 1), ("L", -1)):
        hip = pelvis + RIGHT * (sign * .104)
        knee = hip + leg_segment(.395, -sign * .032, radians(8) + lift)
        ankle = knee + leg_segment(.365, -sign * .020, radians(1) + lift)
        forefoot = ankle + shoe_forward * .140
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
            f"Shoe.{side}": (ankle, forefoot, f"Shin.{side}"),
            f"Toe contact.{side}": (forefoot, forefoot + shoe_forward * .065, f"Shoe.{side}"),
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
    character = model_avatar(
        rig, shoes=long_footwear, sleeve_trim={"R": "seam", "L": "seam"},
        rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, shirt_profile=CURL_SHIRT,
        pelvis_depth=.1051, hair_depth=.041, shoulder_smoothing=False, arm_profile=ARMS_ON_MAT,
        shirt_options={"shoulder_level": 6},
    )
    add_box_prop(MAT, character.data.materials[0], (
        ((-.40, -1.15, -.014), (.40, .91, 0), ("86a69b", "9fb7ae", "d3e2d9")),
    ))
    animate(rig, pose_at, clip="Lying leg raise · floor and bilateral", rolls=ROLLS, fps=FPS, duration=DURATION,
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()])
    camera("Front · foot end", (0, -3.15, 1.58), (0, -.12, .35), 2.50)
    bpy.context.scene.camera = camera("Side · right and elevated", (3.45, -.08, .73), (0, -.08, .36), 2.50)
    overhead = camera("Overhead · centered", (0, -.08, 3.55), (0, -.08, 0), 2.50)
    overhead.rotation_euler = (overhead.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
