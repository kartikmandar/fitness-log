#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log short curl-up."""

import argparse
from math import atan, cos, pi, radians, sin
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_pushup import (
    RIGHT, ROOT, TORSO_PROFILE, add_box_prop, animate, camera, elbow_at, export_glb, make_rig,
    relaxed_hand, repetition_progress, sagittal_knee,
)
from pushup_avatar import ARMS_ON_MAT, flat_standing_footwear, model_avatar


MOTION_ID = "short-curl-up"
MAT = "Exercise mat"
SPINE_PIVOT = .216
ROLLS = {name: pi for name in ("Pelvis", "Spine", "Neck", "Head", "Palm.R", "Palm.L", "Toe contact.R", "Toe contact.L")}
# Pelvis-bound back rings sit on the mat. Successive rib-cage rings blend
# into the upper spine while the sleeve openings use the usual shoulder fit.
CURL_SHIRT = (*TORSO_PROFILE[:2], (.100,.123,.1059), (.210,.132,.1069),
              (.242,.139,.098), (.284,.149,.101), *TORSO_PROFILE[4:])
PHASES = {
    "setup": {"start": 0.0, "cue": "Lie back with both feet flat and your arms relaxed."},
    "curl": {"start": 0.4, "cue": "Exhale and curl your ribs toward your pelvis."},
    "top": {"start": 1.9, "cue": "Lift just a little. Keep your neck relaxed."},
    "lower": {"start": 2.3, "cue": "Lower your shoulders and head with control."},
    "reset": {"start": 3.6, "cue": "Let your head and shoulders settle."},
}


def rising_axis(angle):
    return Vector((0, cos(angle), sin(angle)))


def pose_at(seconds):
    curl = repetition_progress(seconds)
    pelvis = Vector((0, -.16, .1052))
    rest_axis = rising_axis(atan(.009))
    lumbar = pelvis + rest_axis * SPINE_PIVOT
    thorax = rising_axis(atan(.009) + radians(16) * curl)
    chest = lumbar + thorax * (.54 - SPINE_PIVOT)
    neck = chest + thorax * .035
    neck_axis = rising_axis(radians(-1.1 + 15.1 * curl))
    head = neck + neck_axis * .125
    head_axis = rising_axis(radians(13.5 * curl))
    bones = {
        "Pelvis": (pelvis, pelvis + rest_axis * .17, None),
        "Spine": (lumbar, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + head_axis * .185, "Neck"),
    }

    for side, sign in (("R", 1), ("L", -1)):
        offset = RIGHT * (sign * .104)
        hip = pelvis + offset
        ankle = offset + Vector((0, -.674, .107))
        knee = sagittal_knee(hip, ankle)
        shoe = offset + Vector((0, -.722, .026))
        toe = shoe + Vector((0, -.121, .008))
        shoulder = chest + RIGHT * (sign * .176)
        wrist = Vector((sign * .261, -.165 - .014 * curl, .020 + .018 * curl))
        elbow = elbow_at(shoulder, wrist, sign)
        palm = wrist + Vector((0, -.106, .002 * curl))
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + Vector((0, -.066, 0)), None),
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
    character = model_avatar(rig, hands=relaxed_hand, shoes=flat_standing_footwear, sleeve_trim={"R": "seam", "L": "seam"},
                             rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, shirt_profile=CURL_SHIRT,
                             pelvis_depth=.1051, hair_depth=.041, shoulder_smoothing=False,
                             shirt_options={"root": "Pelvis", "shoulder_level": 6, "blend": (.213,.33),
                                            "collar_offset": SPINE_PIVOT}, arm_profile=ARMS_ON_MAT)
    add_box_prop(MAT, character.data.materials[0], (
        ((-.385, -.906, -.014), (.385, .825, 0), ("86a69b", "9fb7ae", "d3e2d9")),
    ))
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Short curl-up · controlled shoulder lift", markers=markers, rolls=ROLLS)
    front = camera("Front · overhead", (0, -.04, 3.10), (0, -.04, 0), 2.00)
    front.rotation_euler = (front.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right", (3, -.04, .20), (0, -.04, .20), 2.05)
    camera("Three-quarter · right", (2.15, -.80, 1.74), (0, -.04, .18), 2.05)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
