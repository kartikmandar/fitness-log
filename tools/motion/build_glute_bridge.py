#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log bodyweight glute bridge."""

import argparse
from math import cos, pi, radians, sin
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_pushup import (
    ROOT, RIGHT, THIGH_PROFILE, TORSO_PROFILE, add_box_prop, animate, camera, elbow_at, export_glb, make_rig,
    relaxed_hand, repetition_progress, sagittal_knee, standing_footwear,
)
from pushup_avatar import CUFFED_LEG, model_avatar


MOTION_ID = "glute-bridge"
DURATION = 5.6
ROLLS = {name: pi for name in ("Pelvis", "Spine", "Neck", "Head", "Palm.R", "Palm.L", "Toe contact.R", "Toe contact.L")}
PHASES = {
    "setup": {"start": 0.0, "cue": "Lie on your back with knees bent, feet flat, and arms relaxed."},
    "raise": {"start": 0.4, "cue": "Press through both feet and lift your hips a short way."},
    "top": {"start": 1.9, "cue": "Keep your ribs relaxed, upper back supported, and knees in line with your feet."},
    "lower": {"start": 3.9, "cue": "Lower your hips smoothly while keeping both feet flat."},
    "reset": {"start": 5.2, "cue": "Settle back onto the mat before lifting again."},
}
TORSO_LENGTH = .54
MAT = "Exercise mat"
BRIDGE_LEGS = tuple(sorted((*(ring for ring in CUFFED_LEG if not .245 <= ring[0] <= .324),
                            *(ring for ring in THIGH_PROFILE if .245 <= ring[0] <= .324))))


def pose_at(seconds):
    progress = repetition_progress(seconds)
    pitch = radians(20 * progress)
    spine = Vector((0, cos(pitch), -sin(pitch)))
    # A convex part of the back rolls on the mat as the hips rise. Solve the
    # lowest point of the actual torso profile so the shoulders stay supported.
    support_height = max(depth * cos(pitch) + (y - TORSO_LENGTH) * sin(pitch)
                         for y, _, depth in TORSO_PROFILE)
    chest = Vector((0, .38, support_height))
    pelvis = chest - spine * TORSO_LENGTH
    head = Vector((0, .540, .108))
    neck_line = (head - chest).normalized()
    neck = head - neck_line * .125
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + Vector((0, .185, 0)), "Neck"),
    }

    for side, sign in (("R", 1), ("L", -1)):
        offset = RIGHT * (sign * .100)
        hip = pelvis + offset
        ankle = offset + Vector((0, -.68, .107))
        knee = sagittal_knee(hip, ankle)
        shoe = offset + Vector((0, -.728, .026))
        toe = shoe + Vector((0, -.121, .008))
        shoulder = chest + RIGHT * (sign * .176)
        wrist = Vector((sign * .261, -.180, .024))
        elbow = elbow_at(shoulder, wrist, sign)
        palm = wrist + Vector((-sign * .025, -1, 0)).normalized() * .106
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + Vector((0, -.066, 0)), "Pelvis"),
        })
    return bones


def pose_with_hold(seconds, *, lower):
    # The reusable four-second motion keeps its original path and speed.
    # Insert time in its existing top pose before starting the same descent.
    source_top, source_lower = 1.9, 2.3
    if seconds < source_top:
        return pose_at(seconds)
    if seconds < lower:
        return pose_at(source_top)
    return pose_at(seconds - (lower - source_lower))


def demo_pose_at(seconds):
    return pose_with_hold(seconds, lower=PHASES["lower"]["start"])


def build_bridge_avatar(rig, *, band=None, mat_start=-.906, right_knee_trim=None):
    # The upper-back axes and this profile are a pair. Keep the existing
    # rolling support surface and both thigh rings under the band.
    avatar = model_avatar(rig, hands=relaxed_hand, shoes=standing_footwear, sleeve_trim={"R": "seam", "L": "seam"},
                          rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, shirt_profile=TORSO_PROFILE,
                          leg_profile=BRIDGE_LEGS, pelvis_depth=.108, hair_depth=.041, extras=band,
                          right_knee_trim=right_knee_trim)
    add_box_prop(MAT, avatar.data.materials[0], (
        ((-.385, mat_start, -.014), (.385, .825, 0), ("86a69b", "9fb7ae", "d3e2d9")),
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{MOTION_ID}.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(demo_pose_at, motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    build_bridge_avatar(rig)
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, demo_pose_at, clip="Bodyweight glute bridge · short range", markers=markers, rolls=ROLLS,
            duration=DURATION)
    front = camera("Front · overhead", (0, -.04, 3.10), (0, -.04, 0), 2.0)
    front.rotation_euler = (front.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right", (3, -.04, .20), (0, -.04, .20), 2.0)
    camera("Three-quarter · right", (2.15, -.80, 1.80), (0, -.04, .17), 2.0)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
