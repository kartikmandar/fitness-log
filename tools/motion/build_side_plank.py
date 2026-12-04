#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log left forearm side plank."""

import argparse
from math import asin, atan2, cos, hypot, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_pushup import (
    RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig,
    relaxed_hand, standing_footwear,
)
from pushup_avatar import model_avatar


MOTION_ID = "oedb-580"
DURATION = 6.5
PHASES = {
    "setup": {"start": 0, "cue": "Lie on your left side with your feet stacked and your elbow under your shoulder."},
    "lift": {"start": .4, "cue": "Press into your left forearm and lift your hips."},
    "hold": {"start": 1.9, "cue": "Keep your shoulders and hips stacked. Stay long from head to heels and breathe."},
    "lower": {"start": 4.4, "cue": "Lower your hips back to the mat with control."},
    "reset": {"start": 6.0, "cue": "Settle on your left hip before the loop repeats."},
}
LEG_SPAN = .7584
TORSO = .54
SHOULDERS = .176
HIPS = .093
UPPER_ARM = .309
FOREARM = .270
FOREARM_HEIGHT = .037
FOOT_HEIGHT = .052
FOOT_HALF_SEPARATION = .0525
SHOE_FORWARD = Vector((.997, -.06, 0)).normalized()
FOREARM_FORWARD = Vector((.85, -.526, 0)).normalized()
HELD_PITCH = atan2(SHOULDERS - FOOT_HALF_SEPARATION, LEG_SPAN + TORSO) + asin(
    (FOREARM_HEIGHT + UPPER_ARM - FOOT_HEIGHT)
    / hypot(LEG_SPAN + TORSO, SHOULDERS - FOOT_HALF_SEPARATION)
)
ROLLS = {joint: pi / 2 for joint in ("Pelvis", "Spine", "Neck", "Head")}
ROLLS.update({f"{joint}.{side}": -pi / 2 for side in "RL"
              for joint in ("Thigh", "Shin", "Shoe", "Toe contact")})


def axes(pitch):
    return Vector((0, cos(pitch), sin(pitch))), Vector((0, -sin(pitch), cos(pitch)))


def lift_at(seconds):
    lift, hold, lower, reset = (PHASES[phase]["start"] for phase in ("lift", "hold", "lower", "reset"))
    if seconds <= lift or seconds >= reset:
        return 0
    if seconds < hold:
        return blend_amount((seconds - lift) / (hold - lift))
    if seconds < lower:
        return 1
    return 1 - blend_amount((seconds - lower) / (reset - lower))


HELD_AXIS, HELD_ACROSS = axes(HELD_PITCH)
LEFT_ANKLE = Vector((0, 0, FOOT_HEIGHT))
ANKLE_CENTER = LEFT_ANKLE + HELD_ACROSS * FOOT_HALF_SEPARATION
HELD_LEFT_SHOULDER = ANKLE_CENTER + HELD_AXIS * (LEG_SPAN + TORSO) - HELD_ACROSS * SHOULDERS
LEFT_ELBOW = Vector((HELD_LEFT_SHOULDER.x, HELD_LEFT_SHOULDER.y, FOREARM_HEIGHT))


def joint_between(start, end, first, second, hint):
    """Solve two fixed-length segments in the plane selected by the bend hint."""
    span = end - start
    length = span.length
    direction = span / length
    along = (first ** 2 - second ** 2 + length ** 2) / (2 * length)
    plane = (hint - direction * direction.dot(hint)).normalized()
    return start + direction * along + plane * sqrt(first ** 2 - along ** 2)


def pose_at(seconds):
    lift = lift_at(seconds)
    leg_axis, hip_side = axes(radians(6.10) * (1 - lift) + HELD_PITCH * lift)
    pelvis = ANKLE_CENTER + leg_axis * (LEG_SPAN - .019 * (1 - lift))

    # Keep the supporting forearm fixed. The shoulder travels over the elbow
    # as the torso and thighs straighten into the same line.
    left_shoulder = joint_between(pelvis, LEFT_ELBOW, hypot(TORSO, SHOULDERS), UPPER_ARM, Vector((0, 0, 1)))
    shoulder_direction = left_shoulder - pelvis
    spine, shoulder_side = axes(atan2(shoulder_direction.z, shoulder_direction.y) + atan2(SHOULDERS, TORSO))
    chest = pelvis + spine * TORSO
    neck = chest + spine * .085
    head = neck + spine * .125
    left_wrist = LEFT_ELBOW + FOREARM_FORWARD * FOREARM
    right_shoulder = chest + shoulder_side * SHOULDERS
    right_wrist = pelvis + hip_side * .176 + leg_axis * .04 + RIGHT * .03
    right_elbow = joint_between(right_shoulder, right_wrist, UPPER_ARM, FOREARM, shoulder_side - RIGHT * .43)
    bones = {
        "Pelvis": (pelvis, pelvis + leg_axis * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
        "Upper arm.R": (right_shoulder, right_elbow, "Spine"),
        "Forearm.R": (right_elbow, right_wrist, "Upper arm.R"),
        "Palm.R": (right_wrist, right_wrist - leg_axis * .104, "Forearm.R"),
        "Upper arm.L": (left_shoulder, LEFT_ELBOW, "Spine"),
        "Forearm.L": (LEFT_ELBOW, left_wrist, "Upper arm.L"),
        "Palm.L": (left_wrist, left_wrist + FOREARM_FORWARD * .104, "Forearm.L"),
    }
    for side, sign in (("R", 1), ("L", -1)):
        ankle = ANKLE_CENTER + HELD_ACROSS * (sign * FOOT_HALF_SEPARATION)
        hip = pelvis + hip_side * (sign * HIPS)
        knee = joint_between(hip, ankle, .395, .365, RIGHT)
        shoe = ankle + SHOE_FORWARD * .055
        bones.update({
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, ankle + SHOE_FORWARD * .17, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + SHOE_FORWARD * .066, None),
        })
    return bones


def hands(model, side):
    if side == "R":
        relaxed_hand(model, side)
        return
    palm = "Palm.L"
    model.loft(palm, [(-.022, .023, .017), (.018, .033, .018), (.048, .038, .020),
                      (.082, .036, .019), (.114, .026, .014), (.134, .009, .008)], "skin", center_z=.017)
    model.oval(palm, (.032, .047, .015), (.016, .038, .015), "skin", sides=10)


def footwear(surface, side):
    start = len(surface.points)
    standing_footwear(surface, side)
    if side == "L":
        for vertex in surface.points[start:]:
            if vertex.z < .003:
                vertex.z = 0


def shape_supports(surface):
    pelvis = surface.basis("Pelvis")
    inverse_pelvis = pelvis.inverted()
    forearm = surface.basis("Forearm.L").inverted()
    for index, (vertex, bind) in enumerate(zip(surface.points, surface.skin, strict=True)):
        influences = {joint for joint, _ in bind}
        on_forearm = "Forearm.L" in influences and vertex.z < .014 and .010 < (forearm @ vertex).y < .217
        if on_forearm or (vertex.z < .003 and influences & {"Forearm.L", "Palm.L"}):
            # Give the loaded underside a broad footprint. Keep those floor
            # vertices fixed with the supporting forearm and palm.
            vertex.z = 0
            support = "Forearm.L" if "Forearm.L" in influences else "Palm.L"
            surface.skin[index] = ((support, 1),)
        elif influences == {"Pelvis"}:
            local = inverse_pelvis @ vertex
            local.x *= 1.183
            adjusted = pelvis @ local
            adjusted.z = max(0, adjusted.z)
            surface.points[index] = adjusted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/side-plank.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["exercise_id"] = MOTION_ID
    rig["working_side"] = "left"
    rig["coach"] = PHASES
    character = model_avatar(rig, shoes=footwear, hands=hands, sleeve_trim={"L": "accent", "R": "seam"},
                             rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, extras=shape_supports)
    add_box_prop("Exercise mat", character.data.materials[0], (
        ((-.26, -.21, -.014), (.48, 1.93, 0), ("86a69b", "9fb7ae", "d3e2d9")),
    ))
    animate(rig, pose_at, clip="Side plank · left forearm and stacked feet", rolls=ROLLS,
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()], duration=DURATION)
    bpy.context.scene.camera = camera("Front · elevated three-quarter", (2.65, 1.75, 1.57), (0, .86, .23), 2.45)
    camera("Side · level", (3.4, .86, .29), (0, .86, .29), 2.45)
    overhead = camera("Overhead · landscape contact review", (0, .86, 3.40), (0, .86, 0), 2.45)
    overhead.rotation_euler = (overhead.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
