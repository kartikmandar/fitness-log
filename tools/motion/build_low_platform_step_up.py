#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log low platform step-up."""

import argparse
from math import cos, radians, sin
from pathlib import Path

import bpy
from mathutils import Vector

from build_pushup import (
    RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig, relaxed_hand,
)
from build_reverse_lunge import flat_articulated_footwear, foot_at, knee_at
from pushup_avatar import model_avatar


MOTION_ID = "fitnesslog-low-platform-step-up"
FILENAME = "low-platform-step-up.glb"
DURATION = 7.2
HEIGHT = .15
FORM_REFERENCE = "https://www.orthoinfo.org/staying-healthy/fitness--exercise/knee-exercises/"
ALIGNMENT_REFERENCE = "https://www.nhsfife.org/media/qrlay62e/knee-osteoarthritis-english.pdf#page=9"
PHASES = {
    "setup": {
        "start": 0.0, "cue": "Face a stable low step. Place your whole right foot flat on the platform.",
    },
    "step_up": {
        "start": 1.22, "cue": "Shift onto your right foot and stand up. Keep your knee pointing with your toes.",
    },
    "balance": {
        "start": 2.76, "cue": "Pause with your hips level, right knee soft and left foot hovering.",
    },
    "step_down": {
        "start": 3.72, "cue": "Lower your left foot to the floor first. Then step off with the right. Switch sides between sets.",
    },
}

# Each foot lifts before it passes the edge. The lead shoe remains flat on
# the deck from the end of the setup through the trail foot's floor landing.
LEAD = (
    (0.0, 0, 0), (.36, 0, 0), (.76, .027, .213), (1.03, .399, .229),
    (1.22, .47, HEIGHT), (5.55, .47, HEIGHT), (5.77, .436, .229),
    (6.12, .029, .204), (6.54, 0, 0), (DURATION, 0, 0),
)
TRAIL = (
    (0.0, 0, 0), (1.60, 0, 0), (1.96, .023, .204),
    (2.43, .315, .211), (2.76, .335, .205), (3.72, .335, .205),
    (4.11, .248, .214), (4.52, .023, .199), (4.94, 0, 0), (DURATION, 0, 0),
)
# Hips travel over each planted foot before the opposite foot lifts.
PELVIS = (
    (0.0, 0, -.015, .853, 2),
    (.36, -.076, -.023, .850, 3),
    (.88, -.078, .006, .809, 7),
    (1.22, -.040, .080, .786, 10),
    (1.59, .060, .199, .806, 12),
    (1.87, .094, .318, .861, 11),
    (2.23, .102, .411, .943, 7),
    (2.76, .104, .453, 1.006, 2.5),
    (3.72, .104, .453, 1.006, 2.5),
    (4.13, .099, .380, .946, 6),
    (4.53, .096, .252, .847, 9.5),
    (4.94, .037, .147, .800, 11),
    (5.55, -.077, .048, .800, 7),
    (6.14, -.077, -.013, .825, 5),
    (6.54, -.068, -.019, .849, 2.5),
    (6.96, 0, -.015, .853, 2),
    (DURATION, 0, -.015, .853, 2),
)


def interpolate_path(seconds, path):
    for (start, *origin), (end, *destination) in zip(path, path[1:]):
        if seconds <= end:
            amount = blend_amount(max(0, (seconds - start) / (end - start)))
            return tuple(first + (last - first) * amount for first, last in zip(origin, destination, strict=True))
    return path[-1][1:]


def pose_at(seconds):
    x, y, z, tilt = interpolate_path(seconds, PELVIS)
    pelvis = Vector((x, y, z))
    pitch = radians(tilt)
    spine = Vector((0, sin(pitch), cos(pitch)))
    chest = pelvis + spine * .54
    neck = chest + spine * .035
    head = neck + spine * .125
    bones = {
        "Pelvis": (pelvis, pelvis + Vector((0, 0, .17)), None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
    }

    lead = interpolate_path(seconds, LEAD)
    trail = interpolate_path(seconds, TRAIL)
    arm_counterbalance = (lead[0] - trail[0]) * .55
    for side, sign, (forward, lift) in (("R", 1, lead), ("L", -1, trail)):
        ankle, foot, sole = foot_at(sign, -forward, lift, 0)
        hip = pelvis + RIGHT * (sign * .105)
        knee = knee_at(hip, ankle)
        shoulder = chest + RIGHT * (sign * .181)
        upper = Vector((sign * .17, -.06 - sign * arm_counterbalance, -1)).normalized()
        lower = Vector((-sign * .035, .19 - sign * arm_counterbalance + pitch * .6, -1)).normalized()
        elbow = shoulder + upper * .309
        wrist = elbow + lower * .27
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + lower * .106, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, foot, None),
            f"Toe contact.{side}": (sole, sole + Vector((0, .066, 0)), None),
        })
    return bones


def add_platform(material):
    base = ("405a54", "536d63", "6d8b7f")
    deck = ("697f72", "7f9688", "a7b9ac")
    band = ("958370", "b49c78", "cab794")
    add_box_prop("Low platform", material, (
        ((-.320, .245, 0), (.320, .780, .120), base),
        ((-.320, .245, .120), (.320, .780, .138), band),
        ((-.320, .245, .138), (.320, .780, HEIGHT), deck),
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations" / FILENAME)
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_reference"] = FORM_REFERENCE
    rig["alignment_reference"] = ALIGNMENT_REFERENCE
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=relaxed_hand, shoes=flat_articulated_footwear,
                          rounded_elbows=True, rounded_knees=True, right_knee_trim="accent",
                          ankle_cuffs=True, sleeve_trim={"R": "seam", "L": "seam"})
    add_platform(avatar.data.materials[0])
    markers = [(phase["start"], name.replace("_", " ").capitalize()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Low platform step-up · right foot leads", markers=markers, duration=DURATION, fps=60)
    camera("Front · platform", (0, 3.4, 2.12), (0, .29, .92), 2.00)
    bpy.context.scene.camera = camera("Side · right", (3.7, .29, 1.22), (0, .29, .93), 2.10)
    camera("Three-quarter · right", (2.65, 2.67, 1.75), (0, .27, .93), 2.05)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
