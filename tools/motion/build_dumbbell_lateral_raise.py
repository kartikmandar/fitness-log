#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log Dumbbell Lateral Raise."""

import argparse
from math import atan2, cos, radians, sin
from pathlib import Path

import bpy
from mathutils import Vector

from build_bodyweight_squat import axis, leg_geometry
from build_dumbbell_bench_press import GRIP_REACH, press_hand
from build_dumbbell_rdl import add_compact_dumbbells
from build_pushup import ROOT, animate, blend_amount, bone_frame, camera, export_glb, make_rig
from pushup_avatar import ARM, flat_standing_footwear, model_avatar


MOTION_ID = "oedb-348"
FILENAME = "dumbbell-lateral-raise.glb"
DURATION = 4.4
FPS = 60
SIDES = (("R", 1), ("L", -1))
PLANE = radians(14)
ELBOW_FLEXION = radians(12)
PHASES = {
    "setup": {"start": 0.0, "cue": "Hold the weights by your thighs. Plant both feet and soften your elbows."},
    "raise": {"start": .35, "cue": "Lead with both elbows. Lift the weights out and a little forward, keeping your torso still."},
    "top": {"start": 1.80, "cue": "Pause around shoulder height. Keep your wrists straight and your neck relaxed."},
    "lower": {"start": 2.25, "cue": "Lower both weights along the same path. Keep the bend in your elbows."},
    "reset": {"start": 4.0, "cue": "Let the weights settle by your thighs before the next rep."},
}


def raise_amount(seconds):
    start = PHASES["raise"]["start"]
    top = PHASES["top"]["start"]
    lower = PHASES["lower"]["start"]
    reset = PHASES["reset"]["start"]
    if seconds <= start or seconds >= reset:
        return 0
    if seconds < top:
        return blend_amount((seconds - start) / (top - start))
    if seconds <= lower:
        return 1
    return 1 - blend_amount((seconds - lower) / (reset - lower))


def pose_at(seconds):
    height = raise_amount(seconds)
    elevation = radians(8 + 79 * height)
    legs = {side: leg_geometry(.045, sign) for side, sign in SIDES}
    pelvis = (legs["R"][0] + legs["L"][0]) * .5
    spine = axis(2.5)
    chest = pelvis + spine * .54
    neck = chest + spine * .035
    head = neck + spine * .125
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
    }
    for side, sign in SIDES:
        hip, knee, ankle, foot_forward = legs[side]
        sole = Vector((ankle.x, ankle.y, .026)) + foot_forward * .048
        toe = sole + foot_forward * .121 + Vector((0, 0, .008))
        shoulder = chest + Vector((sign * (.184 + .004 * height), .006 * height, .005 * height))
        lateral_plane = Vector((sign * cos(PLANE), sin(PLANE), 0))
        across_plane = Vector((-sign * sin(PLANE), cos(PLANE), 0))
        upper = lateral_plane * sin(elevation) + Vector((0, 0, -cos(elevation)))
        forearm = upper * cos(ELBOW_FLEXION) + across_plane * sin(ELBOW_FLEXION)
        elbow = shoulder + upper * .309
        wrist = elbow + forearm * .270
        grip = wrist + forearm * GRIP_REACH
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + forearm * .106, f"Forearm.{side}"),
            f"Grip weight.{side}": (grip, grip + forearm * .08, f"Palm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (sole, sole + foot_forward * .066, None),
        })
    return bones


def arm_rolls(pose):
    rolls = {}
    for side, sign in SIDES:
        shoulder, elbow, _ = pose[f"Upper arm.{side}"]
        elevation_from_down = -(elbow - shoulder).normalized().z
        # A small tilt near the top raises the front end of each weight. The
        # forearm, palm and shaft share a frame, so the wrist stays neutral.
        near_top = (cos(radians(65)) - elevation_from_down) / .37
        tilt = .10 * blend_amount(max(0, min(1, near_top)))
        shaft = Vector((0, sign, tilt * sign))
        for joint in ("Upper arm", "Forearm", "Palm", "Grip weight"):
            key = f"{joint}.{side}"
            head, tail, _ = pose[key]
            frame = bone_frame(head, tail)
            rolls[key] = atan2(shaft.dot(frame.col[2].xyz), shaft.dot(frame.col[0].xyz))
    return rolls


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{FILENAME}")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bind_time = (PHASES["raise"]["start"] + PHASES["top"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(bind_time), motion_id=MOTION_ID, rolls=arm_rolls)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    model_avatar(rig, hands=press_hand, shoes=flat_standing_footwear, extras=add_compact_dumbbells,
                 connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                 arm_profile=((.030, .055, .052), *ARM), arm_blend=(.035, .235),
                 sleeve_trim={"R": "fabric", "L": "fabric"})
    markers = [(phase["start"], "Set up" if name == "setup" else name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Dumbbell Lateral Raise · controlled bilateral raise", markers=markers,
            rolls=arm_rolls, duration=DURATION, fps=FPS)
    camera("Front · standing", (0, 3.8, 1.05), (0, .11, .95), 2.12)
    bpy.context.scene.camera = camera("Side · true right", (3.8, .11, 1.05), (0, .11, .95), 2.12)
    camera("Three-quarter · right", (2.8, 2.6, 1.24), (0, .11, .95), 2.12)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
