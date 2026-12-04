#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log forward step-down heel tap."""

import argparse
from math import cos, radians, sin
from pathlib import Path

import bpy
from mathutils import Vector

from build_low_platform_step_up import interpolate_path
from build_pushup import (
    RIGHT, ROOT, add_box_prop, animate, articulated_footwear, camera, export_glb, make_rig,
    relaxed_hand,
)
from build_reverse_lunge import knee_at
from pushup_avatar import model_avatar


MOTION_ID = "fitnesslog-forward-step-down-heel-tap"
FILENAME = "forward-step-down-heel-tap.glb"
DURATION = 6.2
HEIGHT = .105
FORM_REFERENCE = "https://www.rnoh.nhs.uk/patients-and-visitors/patient-information-guides/functional-fitness-exercise-pack"
ALIGNMENT_REFERENCE = "https://westerntrust.hscni.net/download/391/to-post-fracture/4037/physiotherapy-following-knee-fractures.pdf#page=4"
PHASES = {
    "setup": {
        "start": 0.0, "cue": "Stand on a stable low step. Keep your whole right foot flat.",
    },
    "reach": {
        "start": .60, "cue": "Shift onto your right foot and reach your left heel ahead of the step.",
    },
    "lower": {
        "start": 1.75, "cue": "Bend your right knee slowly in the direction of your toes and keep your hips level.",
    },
    "tap": {
        "start": 2.85, "cue": "Lightly tap the floor with your left heel. Keep your weight on your right foot.",
    },
    "return": {
        "start": 3.15, "cue": "Stand up through your right foot and lift your left heel clear of the step.",
    },
    "reset": {
        "start": 5.38, "cue": "Set both feet flat to reset. Switch sides between sets.",
    },
}

# Keep the support foot in the same position throughout. The reach foot must
# clear the front edge before descending or returning onto the platform.
SUPPORT_HEEL = -.030
REACH_HEEL = (
    (0.0, SUPPORT_HEEL, HEIGHT, 0), (.60, SUPPORT_HEEL, HEIGHT, 0),
    (1.03, .020, .210, 8), (1.44, .272, .218, 14), (1.75, .307, .194, 15),
    (2.85, .308, 0, 15), (3.15, .308, 0, 15),
    (3.92, .308, .202, 15), (4.28, .260, .225, 12), (4.78, .025, .180, 6),
    (5.38, SUPPORT_HEEL, HEIGHT, 0), (DURATION, SUPPORT_HEEL, HEIGHT, 0),
)
PELVIS = (
    (0.0, 0, .005, .954, 2), (.60, .107, .026, .945, 4), (1.03, .107, .051, .934, 5),
    (1.44, .112, .073, .921, 6), (1.75, .116, .114, .905, 8),
    (2.85, .111, .145, .827, 11), (3.15, .111, .145, .827, 11),
    (3.92, .113, .102, .913, 7), (4.28, .111, .088, .929, 6),
    (4.78, .101, .040, .942, 4), (5.38, .011, .005, .952, 2),
    (5.79, 0, .005, .954, 2), (DURATION, 0, .005, .954, 2),
)


def shoe_axes(sign, forward, heel_height, pitch):
    # Rotate both shoe bones around the heel's sole contact while the toes lift.
    angle = radians(pitch)
    along = Vector((0, cos(angle), sin(angle)))
    up = Vector((0, -sin(angle), cos(angle)))
    heel = Vector((sign * .120, forward, heel_height))
    ankle = heel + along * .049 + up * .107
    forefoot = ankle + along * .048 - up * .081
    return ankle, ankle + along * .113, forefoot, forefoot + along * .066


def pose_at(seconds):
    x, y, z, degrees = interpolate_path(seconds, PELVIS)
    pelvis = Vector((x, y, z))
    pitch = radians(degrees)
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

    forward, height, tilt = interpolate_path(seconds, REACH_HEEL)
    reach = min(1, (forward - SUPPORT_HEEL) / .338)
    for side, sign, placement in (("R", 1, (SUPPORT_HEEL, HEIGHT, 0)), ("L", -1, (forward, height, tilt))):
        ankle, foot, sole, toe = shoe_axes(sign, *placement)
        hip = pelvis + RIGHT * (sign * .105)
        knee = knee_at(hip, ankle)
        shoulder = chest + RIGHT * (sign * .181)
        upper = Vector((sign * (.14 + .07 * reach), .018 + .14 * reach, -1)).normalized()
        lower = Vector((-sign * .035, .13 + .23 * reach, -1)).normalized()
        elbow = shoulder + upper * .309
        wrist = elbow + lower * .27
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + lower * .106, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, foot, None),
            f"Toe contact.{side}": (sole, toe, None),
        })
    return bones


def platform_footwear(surface, side):
    start = len(surface.points)
    articulated_footwear(surface, side)
    for vertex in surface.points[start:]:
        if vertex.z < HEIGHT + .003:
            vertex.z = HEIGHT


def add_platform(material):
    base = ("405a54", "536d63", "6d8b7f")
    deck = ("697f72", "7f9688", "a7b9ac")
    band = ("958370", "b49c78", "cab794")
    add_box_prop("Heel tap platform", material, (
        ((-.310, -.295, 0), (.310, .242, .075), base),
        ((-.310, -.295, .075), (.310, .242, .093), band),
        ((-.310, -.295, .093), (.310, .242, HEIGHT), deck),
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
    avatar = model_avatar(rig, hands=relaxed_hand, shoes=platform_footwear,
                          rounded_elbows=True, rounded_knees=True, right_knee_trim="accent",
                          ankle_cuffs=True, sleeve_trim={"R": "seam", "L": "seam"})
    add_platform(avatar.data.materials[0])
    markers = [(phase["start"], name.replace("_", " ").capitalize()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Forward step-down heel tap · right leg supports",
            markers=markers, duration=DURATION, fps=60)
    camera("Front · platform", (0, 3.4, 1.82), (0, .065, .91), 2.06)
    bpy.context.scene.camera = camera("Side · right", (3.7, .07, 1.11), (0, .07, .90), 2.11)
    camera("Three-quarter · right", (2.60, 2.74, 1.56), (0, .07, .91), 2.11)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
