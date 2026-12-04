#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log bodyweight hip hinge."""

import argparse
from math import cos, radians, sin
from pathlib import Path

import bpy
from mathutils import Vector

from build_pushup import ROOT, RIGHT, animate, camera, export_glb, make_rig, relaxed_hand, repetition_progress
from pushup_avatar import flat_standing_footwear, model_avatar


PHASES = (
    ("setup", 0, "Setup", "Stand with both feet planted, knees soft, and arms relaxed."),
    ("hinge", .4, "Hinge", "Send your hips back and let your torso tip forward as one unit."),
    ("hold", 1.9, "Own the position", "Pause with both feet down and your head following your torso."),
    ("stand", 2.3, "Stand tall", "Bring your hips forward as you return to standing."),
    ("reset", 3.6, "Reset", "Settle into the same stance before your next rep."),
)


def body_axis(angle):
    angle = radians(angle)
    return Vector((0, sin(angle), cos(angle)))


def pose_at(seconds):
    hinge = repetition_progress(seconds)
    ankle_center = Vector((0, 0, .107))
    knee_center = ankle_center + body_axis(3 + 0.5 * hinge) * .365
    pelvis = knee_center + body_axis(-3.5 - 23 * hinge) * .395
    spine = body_axis(2 + 44 * hinge)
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
        foot_offset = RIGHT * (sign * .100)
        ankle = ankle_center + foot_offset
        knee = knee_center + foot_offset
        hip = pelvis + foot_offset
        shoe = foot_offset + Vector((0, .048, .026))
        toe = shoe + Vector((0, .121, .008))
        shoulder = chest + RIGHT * (sign * .176)
        elbow = shoulder + Vector((sign * .092, -.19 + .18 * hinge, -1)).normalized() * .309
        wrist = elbow + Vector((-sign * .07, .19 - .06 * hinge, -1)).normalized() * .27
        palm = wrist + Vector((-sign * .045, .12, -1)).normalized() * .106
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            # The sole is built around this horizontal segment and stays planted.
            f"Toe contact.{side}": (shoe, shoe + Vector((0, .066, 0)), "Pelvis"),
        })
    return bones


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/hip-hinge.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id="hip-hinge")
    rig["coach"] = {key: {"start": start, "cue": cue} for key, start, _, cue in PHASES}
    model_avatar(rig, hands=relaxed_hand, shoes=flat_standing_footwear, sleeve_trim={"L": "seam"},
                 rounded_elbows=True, rounded_knees=True, right_knee_trim="accent", ankle_cuffs=True,
                 shoulder_smoothing=False)
    markers = [(start, label) for _, start, label, _ in PHASES]
    animate(rig, pose_at, clip="Hip hinge · controlled tempo", markers=markers)
    camera("Front · standing", (0, 3.1, .90), (0, 0, .90), 2.00)
    bpy.context.scene.camera = camera("Side · right", (3, .04, .90), (0, .04, .90), 2.00)
    camera("Three-quarter · right", (2.37, 2.18, 1.21), (0, .04, .90), 2.00)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
