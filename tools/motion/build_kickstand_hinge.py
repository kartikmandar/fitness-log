#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log bodyweight kickstand hip hinge."""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_pushup import (
    RIGHT, ROOT, animate, blend_amount, camera, export_glb, make_rig,
    relaxed_hand, repetition_progress,
)
from pushup_avatar import flat_articulated_footwear, model_avatar


MOTION_ID = "kickstand-hip-hinge"
DURATION = 12.0
HALF = DURATION / 2
FRONT_DEPTH, REAR_DEPTH = .043, -.224
REAR_TILT = 28
TRANSFER_START, TRANSFER_END = 4.42, 4.95
PHASES = {
    "setup_right": {"start": 0.0, "cue": "Right foot flat. Rest the left toes lightly behind you."},
    "hinge_right": {"start": .4, "cue": "Send your hips back. Keep most of your weight over your right foot."},
    "bottom_right": {"start": 1.9, "cue": "Keep your hips facing forward."},
    "stand_right": {"start": 2.3, "cue": "Stand tall through your front foot."},
    "step_left": {"start": 3.65, "cue": "Step the left foot up, then move the right foot back."},
    "setup_left": {"start": 6.0, "cue": "Left foot flat. Rest the right toes lightly behind you."},
    "hinge_left": {"start": 6.4, "cue": "Send your hips back. Keep most of your weight over your left foot."},
    "bottom_left": {"start": 7.9, "cue": "Keep your hips facing forward."},
    "stand_left": {"start": 8.3, "cue": "Stand tall through your front foot."},
    "step_right": {"start": 9.65, "cue": "Step the right foot up, then move the left foot back."},
}


def stance(seconds, lead):
    front, rear = (FRONT_DEPTH, 0, 0), (REAR_DEPTH, REAR_TILT, 0)
    bias = .048
    if seconds <= 3.65:
        return {lead: front, -lead: rear}, lead * bias, 0
    drop = .015 * sin(pi * min(1, (seconds - 3.65) / 2.07)) ** 2
    if seconds < TRANSFER_START:
        p = blend_amount((seconds - 3.65) / .77)
        step = sin(pi * p)
        stride = REAR_DEPTH + (FRONT_DEPTH - REAR_DEPTH) * p, REAR_TILT * (1 - p), .060 * step
        return {lead: front, -lead: stride}, lead * (bias + .039 * step), drop
    if seconds < TRANSFER_END:
        shift = blend_amount((seconds - TRANSFER_START) / .53)
        return {lead: front, -lead: front}, lead * bias * (1 - 2 * shift), drop
    if seconds < 5.72:
        p = blend_amount((seconds - TRANSFER_END) / .77)
        step = sin(pi * p)
        stride = FRONT_DEPTH + (REAR_DEPTH - FRONT_DEPTH) * p, REAR_TILT * p, .060 * step
        return {lead: stride, -lead: front}, -lead * (bias + .039 * step), drop
    return {lead: rear, -lead: front}, -lead * bias, 0


def knee_toward_toes(hip, ankle):
    span = ankle - hip
    distance = span.length
    axis = span.normalized()
    thigh, shin = .395, .365
    assert abs(thigh - shin) < distance < thigh + shin
    projection = (thigh * thigh - shin * shin + distance * distance) / (2 * distance)
    front = Vector((0, 1, 0))
    knee_plane = (front - axis * axis.dot(front)).normalized()
    return hip + projection * axis + sqrt(thigh * thigh - projection * projection) * knee_plane


def pose_at(seconds):
    lead = 1 if seconds < HALF else -1
    local = seconds if lead == 1 else seconds - HALF
    feet, lateral, step_drop = stance(local, lead)
    hinge = repetition_progress(local)
    pelvis = Vector((lateral, FRONT_DEPTH - .170 * hinge, .8625 - .031 * hinge - step_drop))
    pitch = radians(2 + 46 * hinge)
    spine = Vector((0, sin(pitch), cos(pitch)))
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
        base, heel_angle, lift = feet[sign]
        angle = radians(heel_angle)
        along = Vector((0, cos(angle), -sin(angle)))
        up = Vector((0, sin(angle), cos(angle)))
        shoe = Vector((sign * .123, base + .048, .026 + lift))
        ball = shoe + Vector((0, .065, -.026))
        ankle = ball - along * .113 + up * .107
        hip = pelvis + RIGHT * (sign * .100)
        knee = knee_toward_toes(hip, ankle)
        shoulder = chest + RIGHT * (sign * .176)
        elbow = shoulder + Vector((sign * .082, -.14 + .14 * hinge, -1)).normalized() * .309
        wrist = elbow + Vector((-sign * .050, .15 - .055 * hinge, -1)).normalized() * .27
        palm = wrist + Vector((-sign * .035, .10, -1)).normalized() * .106
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, ankle + along * .113, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + Vector((0, .066, 0)), None),
        })
    return bones


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{MOTION_ID}.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    # Bind the clothing while both feet are flat during the lead change.
    # The animated poses still start with the staggered right-leg setup.
    rig = make_rig(lambda _: pose_at((TRANSFER_START + TRANSFER_END) / 2), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    model_avatar(rig, hands=relaxed_hand, shoes=flat_articulated_footwear, sleeve_trim={"L": "seam"},
                 rounded_elbows=True, rounded_knees=True, right_knee_trim="accent", ankle_cuffs=True,
                 shoulder_smoothing=False, hip_blend=(.034, .188))
    markers = [(phase["start"], name.replace("_", " ").title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Kickstand hip hinge · alternate lead legs", markers=markers, duration=DURATION)
    camera("Front · standing and raised", (0, 3.10, 1.43), (0, -.041, .91), 2.05)
    bpy.context.scene.camera = camera("Side · right", (3, -.041, .91), (0, -.041, .91), 2.05)
    camera("Three-quarter · right", (2.37, 2.20, 1.27), (0, -.041, .92), 2.05)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
