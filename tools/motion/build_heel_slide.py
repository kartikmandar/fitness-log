#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log supine right heel slide."""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_pushup import (
    ROOT, RIGHT, add_box_prop, animate, camera, export_glb, make_rig, relaxed_hand, repetition_progress,
    sagittal_knee, standing_footwear,
)
from pushup_avatar import model_avatar


MOTION_ID = "knee-warmup-slide"
MAT = "Heel slide mat"
ROLLS = {name: pi for name in ("Pelvis", "Spine", "Neck", "Head", "Toe contact.R", "Toe contact.L")}
PHASES = {
    "setup": {"start": 0.0, "cue": "Lie on your back. Keep the left leg long and the hips level."},
    "slide": {"start": 0.4, "cue": "Bend the right knee as the heel slides straight toward your hips."},
    "turn": {"start": 1.9, "cue": "Keep the heel supported and use a comfortable range."},
    "return": {"start": 2.3, "cue": "Slide the right heel back out along the same path."},
    "reset": {"start": 3.6, "cue": "Let the right leg settle before the next slide."},
}


def shoe_axes(progress):
    pitch = radians(16 + 28 * progress)
    return Vector((0, -sin(pitch), cos(pitch))), Vector((0, cos(pitch), sin(pitch)))


def heel_position(hip, progress):
    along, up = shoe_axes(0)
    ankle_offset = along * .081 + up * .097
    extended = .7593
    span = sqrt(extended ** 2 - (hip.z - ankle_offset.z) ** 2)
    return Vector((hip.x, hip.y - span - ankle_offset.y + .22 * progress, 0))


def pose_at(seconds):
    pelvis = Vector((0, -.16, .110))
    spine = Vector((0, 1, .012)).normalized()
    chest = pelvis + spine * .54
    neck = chest + spine * .035
    head = neck + spine * .125
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
    }

    for side, sign in (("R", 1), ("L", -1)):
        progress = repetition_progress(seconds) if side == "R" else 0
        hip = pelvis + RIGHT * (sign * .100)
        heel = heel_position(hip, progress)
        along, up = shoe_axes(progress)
        # This is the lowest vertex of the shoe's rear sole ring. Fix that
        # vertex to the mat even as the toes turn about the grounded heel.
        sole_center = heel + along * .129 + up * .016
        ankle = sole_center - along * .048 + up * .081
        knee = sagittal_knee(hip, ankle)
        shoulder = chest + RIGHT * (sign * .176)
        elbow = shoulder + Vector((sign * .235, -.950, -.217)).normalized() * .309
        wrist = elbow + Vector((sign * .025, -1, -.080)).normalized() * .27
        palm = wrist + Vector((-sign * .035, -1, -.015)).normalized() * .106
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, sole_center + along * .113, f"Shin.{side}"),
            # The rig uses the same shoe joint name as the other demonstrations.
            f"Toe contact.{side}": (sole_center, sole_center + along * .066, "Pelvis"),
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
    character = model_avatar(rig, hands=relaxed_hand, shoes=standing_footwear,
                             sleeve_trim={"R": "seam", "L": "seam"}, rounded_elbows=True,
                             rounded_knees=True, right_knee_trim="accent", mat_support=True)
    add_box_prop(MAT, character.data.materials[0], (
        ((-.36, -1.08, -.014), (.36, .86, 0), ("75988e", "9fb7ae", "d3e2d9")),
    ))
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Right heel slide · supported range", markers=markers, rolls=ROLLS)
    front = camera("Front · overhead", (0, -.10, 3.10), (0, -.10, 0), 2.20)
    front.rotation_euler = (front.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right", (3, -.18, .46), (0, -.10, .14), 2.20)
    camera("Three-quarter · right", (2.15, -.80, 1.70), (0, -.10, .14), 2.20)
    camera("Front · foot end", (0, -2.65, 2.05), (0, -.17, .085), 2.20)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
