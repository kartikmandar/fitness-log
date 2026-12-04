#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log High Plank."""

import argparse
from math import asin, cos, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_forearm_plank import fit_knees_to_mat, planted_footwear
from build_pushup import (
    RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, elbow_at, export_glb, make_rig, sagittal_knee,
)
from pushup_avatar import model_avatar

MOTION_ID = "openyoga-plank"
DURATION = 8.0
PHASES = {
    "setup": {"start": 0.0, "cue": "Plant both palms, tuck both toes, and rest your knees on the mat."},
    "extend": {"start": .45, "cue": "Press through your palms and toes and lift both knees."},
    "hold": {"start": 1.65, "cue": "Stack your shoulders above your hands and keep your hips in line with your heels. Breathe steadily."},
    "lower": {"start": 5.65, "cue": "Lower both knees to the mat with control."},
    "reset": {"start": 7.20, "cue": "Settle on your knees with both palms still planted."},
}
SOURCE = "https://www.nasm.org/resource-center/exercise-library/straight-arm-plank"
FRONT_CAMERA = "Front · hand alignment"
SIDE_CAMERA = "Side · shoulder stack"
EXTRA_CAMERA = "Three-quarter · palms and toes"
HIP_WIDTH = .093
SHOULDER_WIDTH = .176
SPINE_LENGTH = .540
ARM_REACH = .57885
WRIST = Vector((0, .55, .049))
ANKLE_FROM_TOES = Vector((0, -.149 * sin(radians(47)), .149 * cos(radians(47))))
ANKLE_HEIGHT = .030 + ANKLE_FROM_TOES.z
BODY_LENGTH = SPINE_LENGTH + .75985
HOLD_PITCH = asin((WRIST.z + ARM_REACH - ANKLE_HEIGHT) / BODY_LENGTH)
ANKLE = Vector((0, WRIST.y - BODY_LENGTH * cos(HOLD_PITCH), ANKLE_HEIGHT))
TOE = ANKLE - ANKLE_FROM_TOES


def rise_at(seconds):
    start, hold, lower, reset = (PHASES[key]["start"] for key in ("extend", "hold", "lower", "reset"))
    if seconds < start or seconds >= reset:
        return 0
    if seconds < hold:
        return blend_amount((seconds - start) / (hold - start))
    if seconds < lower:
        return 1
    return 1 - blend_amount((seconds - lower) / (reset - lower))


def pose_at(seconds):
    support = 1 - rise_at(seconds)
    shoulder_setback = .14 * support
    pitch = HOLD_PITCH + .05 * support
    axis = Vector((0, cos(pitch), sin(pitch)))
    chest = WRIST + Vector((0, -shoulder_setback, sqrt(ARM_REACH ** 2 - shoulder_setback ** 2)))
    pelvis = chest - axis * SPINE_LENGTH
    neck = chest + axis * .085
    head = neck + axis * .125
    bones = {
        "Pelvis": (pelvis, pelvis + axis * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + axis * .185, "Neck"),
    }
    for side, sign in (("R", 1), ("L", -1)):
        shoulder_offset = RIGHT * (sign * SHOULDER_WIDTH)
        lower_offset = RIGHT * (sign * HIP_WIDTH)
        shoulder = chest + shoulder_offset
        wrist = WRIST + shoulder_offset
        elbow = elbow_at(shoulder, wrist, sign)
        palm = wrist + Vector((.011 * sign, .090, -.028))
        hip = pelvis + lower_offset
        ankle = ANKLE + lower_offset
        knee = sagittal_knee(hip, ankle, bend=-1)
        toe = TOE + lower_offset
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (toe, toe + Vector((0, .066, 0)), "Pelvis"),
        })
    return bones


def fit_mat_contact(surface):
    fit_knees_to_mat(surface)
    for point, bind in zip(surface.points, surface.skin, strict=True):
        if point.z < .003 and len(bind) == 1 and bind[0][0].startswith(("Palm.", "Toe contact.")):
            point.z = .0005


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/high-plank.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_source"] = SOURCE
    rig["coach"] = PHASES
    avatar = model_avatar(rig, shoes=planted_footwear, rounded_elbows=True, rounded_knees=True,
                          ankle_cuffs=True, extras=fit_mat_contact)
    add_box_prop("Exercise mat", avatar.data.materials[0], (
        ((-.355, -.760, -.014), (.355, .915, 0), ("86a69b", "9fb7ae", "d3e2d9")),
    ))
    animate(rig, pose_at, clip="High Plank · support and hold",
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()], duration=DURATION)
    camera(FRONT_CAMERA, (0, 2.67, 1.82), (0, .06, .30), 2.16)
    bpy.context.scene.camera = camera(SIDE_CAMERA, (3, .06, .47), (0, .06, .33), 2.16)
    camera(EXTRA_CAMERA, (2.70, 1.56, 1.75), (0, .06, .29), 2.16)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
