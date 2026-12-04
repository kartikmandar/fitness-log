#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log Dumbbell Romanian Deadlift."""

import argparse
from math import sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_barbell_rdl import RDL_LEG, anterior_leg_at, axis
from build_dumbbell_bench_press import GRIP_REACH, SHAFT_RADIUS, horizontal_loft, press_hand
from build_pushup import RIGHT, ROOT, animate, camera, export_glb, make_rig, repetition_progress
from pushup_avatar import ARM, flat_standing_footwear, model_avatar


MOTION_ID = "oedb-1652"
FILENAME = "dumbbell-romanian-deadlift.glb"
CLIP = "Dumbbell Romanian Deadlift · bilateral hip hinge"
DURATION = 4
FPS = 60
SIDES = (("R", 1), ("L", -1))
FOOT_X = .110
SHOULDER_X = .194
HANDLE_X = .186
UPPER_ARM = .309
FOREARM = .270
REACH = .57855
PLATE_RADIUS = .046
PHASES = {
    "setup": {"start": 0.0, "cue": "Stand with both soles planted and your knees soft. Hold a dumbbell in front of each thigh."},
    "hinge": {"start": .4, "cue": "Send your hips back and keep your arms long. Guide both weights down close to your legs."},
    "bottom": {"start": 1.9, "cue": "Pause where you can keep your back steady. Your knees are still slightly bent."},
    "return": {"start": 2.3, "cue": "Press through both feet and bring your hips forward. Let both dumbbells rise together."},
    "reset": {"start": 3.6, "cue": "Stand tall with the dumbbells back in front of your thighs."},
}


def handle_center(chest, ankle, knee, hip):
    # Meet the arm length and trouser clearance at the same time. The
    # weight heads overlap the legs laterally, so keep them just in front.
    reach = REACH + GRIP_REACH
    depth = .155
    for _ in range(12):
        rise = sqrt(reach ** 2 - (HANDLE_X - SHOULDER_X) ** 2 - (chest.y - depth) ** 2)
        height = chest.z - rise
        depth = anterior_leg_at(height, ankle, knee, hip) + PLATE_RADIUS + .017
    return Vector((0, depth, height))


def pose_at(seconds):
    hinge = repetition_progress(seconds)
    ankle_center = Vector((0, 0, .107))
    shin_angle = 5.5 - 14 * hinge
    knee_center = ankle_center + axis(shin_angle) * .365
    pelvis = knee_center + axis(shin_angle - 10 - 4.5 * hinge) * .395
    spine = axis(2 + 67 * hinge)
    chest = pelvis + spine * .54
    neck = chest + spine * .035
    head = neck + spine * .125
    handle = handle_center(chest, ankle_center, knee_center, pelvis)
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
    }

    for side, sign in SIDES:
        foot_offset = RIGHT * (sign * FOOT_X)
        ankle = ankle_center + foot_offset
        knee = knee_center + foot_offset
        hip = pelvis + foot_offset
        shoe = foot_offset + Vector((0, .048, .026))
        toe = shoe + Vector((0, .121, .008))
        shoulder = chest + RIGHT * (sign * SHOULDER_X)
        grip = handle + RIGHT * (sign * HANDLE_X)
        hand_axis = (grip - shoulder).normalized()
        wrist = grip - hand_axis * GRIP_REACH
        along = (UPPER_ARM ** 2 - FOREARM ** 2 + REACH ** 2) / (2 * REACH)
        # A small outward elbow offset preserves the bend in both long arms.
        outward = (RIGHT * sign - hand_axis * (sign * hand_axis.x)).normalized()
        elbow = shoulder + hand_axis * along + outward * sqrt(UPPER_ARM ** 2 - along ** 2)
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + hand_axis * .106, f"Forearm.{side}"),
            f"Grip weight.{side}": (grip, grip + hand_axis * .08, f"Palm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + Vector((0, .066, 0)), None),
        })
    return bones


def add_compact_dumbbells(surface):
    steel = ("354350", "506373", "80909c", "bac9d0")
    enamel = ("673627", "9f4d2d", "cb6e38", "e99f56")
    for side, _ in SIDES:
        joint = f"Grip weight.{side}"
        horizontal_loft(surface, joint, [(x, SHAFT_RADIUS) for x in (-.080, -.049, .049, .080)], steel)
        for direction in (-1, 1):
            profile = ((.051, .037), (.056, PLATE_RADIUS), (.078, PLATE_RADIUS), (.084, .037))
            horizontal_loft(surface, joint, sorted((direction * x, radius) for x, radius in profile), enamel, sides=12)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{FILENAME}")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bind_time = (PHASES["hinge"]["start"] + PHASES["bottom"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(bind_time), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    model_avatar(rig, hands=press_hand, shoes=flat_standing_footwear, extras=add_compact_dumbbells,
                 connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                 shoulder_smoothing=False, shirt_options={"shoulder_starts": {"R": 17, "L": 8}},
                 sleeve_trim={"R": "fabric", "L": "fabric"}, leg_profile=RDL_LEG,
                 arm_profile=((.036, .052, .049), (.074, .055, .052), *ARM[1:]))
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip=CLIP, markers=markers, duration=DURATION, fps=FPS)
    camera("Front · standing", (0, 3.2, 1.0), (0, 0, .91), 2.10)
    bpy.context.scene.camera = camera("Side · right and forward", (3.15, .73, .98), (0, 0, .91), 2.10)
    camera("Three-quarter · right", (2.37, 2.20, 1.27), (0, .025, .91), 2.10)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
