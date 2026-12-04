#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log alternating reverse lunge."""

import argparse
from math import cos, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_pushup import (
    RIGHT, ROOT, animate, articulated_footwear, blend_amount, camera, export_glb, make_rig, relaxed_hand,
)
from pushup_avatar import model_avatar


MOTION_ID = "oedb-1102"
CLIP = "Reverse lunge · alternate lead legs"
DURATION = 10.0
HALF = DURATION / 2
PHASE_OFFSETS = {
    "setup": 0.0, "step": .30, "lower": 1.30, "bottom": 2.20,
    "rise": 2.50, "return": 3.35, "reset": 4.55,
}
PHASES = {}
for offset, lead, rear in ((0, "right", "left"), (HALF, "left", "right")):
    cues = {
        "setup": "Stand with feet hip-width apart and shoulders relaxed.",
        "step": f"Keep the {lead} foot flat and step the {rear} foot straight back.",
        "lower": f"Bend both knees. Let the {lead} knee follow the toes.",
        "bottom": f"Stop with the {rear} knee above the floor.",
        "rise": f"Press through the whole {lead} foot to rise.",
        "return": f"Bring the {rear} foot back beside the {lead}.",
        "reset": "Stand tall and switch sides.",
    }
    for phase, start in PHASE_OFFSETS.items():
        PHASES[f"{phase}_{lead}"] = {"start": round(offset + start, 2), "cue": cues[phase]}


def progress(seconds, start, end):
    return blend_amount(max(0, min(1, (seconds - start) / (end - start))))


def knee_at(hip, ankle):
    # The knee stays in the vertical plane of its foot. Account for the hip's
    # lateral movement before solving the two fixed-length leg segments.
    thigh, shin = .395, .365
    sagittal_thigh_sq = thigh ** 2 - (hip.x - ankle.x) ** 2
    sagittal_hip = Vector((ankle.x, hip.y, hip.z))
    span = ankle - sagittal_hip
    distance = span.length
    along = span.normalized()
    forward = Vector((0, -along.z, along.y))
    projection = (sagittal_thigh_sq - shin ** 2 + distance ** 2) / (2 * distance)
    rise = sqrt(sagittal_thigh_sq - projection ** 2)
    return sagittal_hip + along * projection + forward * rise


def foot_at(sign, setback, rise, heel_pitch):
    # Rotate the back of the shoe around the ball. The forefoot can then
    # stay planted flat independently while the rear heel lifts.
    angle = radians(heel_pitch)
    along = Vector((0, cos(angle), -sin(angle)))
    up = Vector((0, sin(angle), cos(angle)))
    sole = Vector((sign * .120, .048 - setback, .026 + rise))
    ball = sole + Vector((0, .065, -.026))
    ankle = ball - along * .113 + up * .107
    return ankle, ankle + along * .113, sole


def pose_at(seconds):
    lead = 1 if seconds < HALF else -1
    local = seconds if lead == 1 else seconds - HALF
    step_out = progress(local, PHASE_OFFSETS["step"], PHASE_OFFSETS["lower"])
    step_in = progress(local, PHASE_OFFSETS["return"], PHASE_OFFSETS["reset"])
    stride = step_out - step_in
    swing = 4 * (step_out * (1 - step_out) + step_in * (1 - step_in))
    depth = progress(local, .82, PHASE_OFFSETS["bottom"]) - progress(local, PHASE_OFFSETS["rise"], 3.88)
    weight_shift = progress(local, .10, .54) - progress(local, 4.25, 4.55)
    pelvis = Vector((
        lead * (.047 * weight_shift + .039 * swing),
        -.142 * stride - .188 * depth,
        .856 - .164 * stride - .179 * depth - .025 * swing,
    ))
    pitch = radians(2.5 + 8.5 * depth + 2.5 * stride)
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
        rear = sign != lead
        ankle, rear_shoe_end, sole = foot_at(
            sign, .81 * stride if rear else 0, .084 * swing if rear else 0,
            39 * stride + 20 * depth if rear else 0,
        )
        hip = pelvis + RIGHT * (sign * .105)
        knee = knee_at(hip, ankle)
        shoulder = chest + RIGHT * (sign * .181)
        arm_swing = -.13 * swing if rear else .12 * swing
        upper = Vector((sign * .12, -.115 + arm_swing + .105 * depth, -1)).normalized()
        lower = Vector((-sign * .063, .13 + arm_swing + .47 * depth, -1)).normalized()
        elbow = shoulder + upper * .309
        wrist = elbow + lower * .27
        palm = wrist + lower * .106
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, rear_shoe_end, f"Shin.{side}"),
            f"Toe contact.{side}": (sole, sole + Vector((0, .066, 0)), None),
        })
    return bones


def flat_articulated_footwear(surface, side):
    start = len(surface.points)
    articulated_footwear(surface, side)
    for vertex in surface.points[start:]:
        if vertex.z < .003:
            vertex.z = 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/reverse-lunge.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    model_avatar(rig, hands=relaxed_hand, shoes=flat_articulated_footwear, sleeve_trim={"R": "seam", "L": "seam"},
                 rounded_elbows=True, rounded_knees=True, right_knee_trim="accent", ankle_cuffs=True)
    markers = sorted((phase["start"], name.replace("_", " ").title()) for name, phase in PHASES.items())
    animate(rig, pose_at, clip=CLIP, markers=markers, duration=DURATION)
    bpy.context.scene.render.resolution_y = bpy.context.scene.render.resolution_x
    camera("Front · standing and raised", (0, 3.0, 1.49), (0, -.33, .88), 2.07)
    bpy.context.scene.camera = camera("Side · right", (3, -.33, .88), (0, -.33, .88), 2.07)
    camera("Three-quarter · right", (2.37, 2.03, 1.27), (0, -.33, .88), 2.07)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
