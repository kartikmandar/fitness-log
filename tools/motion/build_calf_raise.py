#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original supported two- and single-leg floor calf raises on one rig."""

import argparse
from math import cos, hypot, radians, sin, sqrt
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy
from mathutils import Vector

from assemble_calf_raises import append_single_leg_action
from build_pushup import (
    ROOT, RIGHT, add_box_prop, animate, blend_amount, camera, elbow_at, export_glb, make_rig,
    relaxed_hand, repetition_progress,
)
from pushup_avatar import flat_articulated_footwear, model_avatar


MOTION_ID = "double-leg-calf-raise"
COUNTER_NAME = "Balance counter"
COUNTER_TOP = 1.000
PHASES = {
    "setup": {"start": 0.0, "cue": "Start tall with even weight on both feet. Use the counter lightly for balance."},
    "raise": {"start": 0.4, "cue": "Rise onto the balls of both feet. Keep your knees long and steady."},
    "top": {"start": 1.9, "cue": "Keep both heels level."},
    "lower": {"start": 2.3, "cue": "Lower both heels together with control."},
    "reset": {"start": 3.6, "cue": "Settle both heels."},
}
SINGLE_MOTION_ID = "oedb-1203"
SINGLE_CLIP = "Single-leg calf raise · left stance"
SINGLE_DURATION = 6.4
KNEE_LATERAL_FRACTION = .34
SINGLE_PHASES = {
    "setup": {"start": 0.0, "cue": "Stand on a level floor and touch the counter lightly for balance."},
    "balance_left": {"start": .45, "cue": "Shift your weight onto your left foot. Keep that knee long and steady."},
    "lift_right": {"start": 1.20, "cue": "Lift your right foot clear of the floor and keep it relaxed."},
    "raise_left": {"start": 1.85, "cue": "Press through the ball of your left foot to rise without bouncing."},
    "hold": {"start": 3.05, "cue": "Pause tall with your left forefoot down and your right foot in the air."},
    "lower_left": {"start": 3.65, "cue": "Lower your left heel to the floor slowly. Keep your right foot raised."},
    "replant_right": {"start": 4.85, "cue": "After your left heel settles, set your right foot down."},
    "reset": {"start": 5.50, "cue": "Stand evenly on both feet before setting up again."},
}


def standing_axis(pitch):
    angle = radians(pitch)
    return Vector((0, sin(angle), cos(angle)))


def pose_at(seconds):
    return two_leg_pose(repetition_progress(seconds))


def two_leg_pose(height):
    pitch = radians(33 * height)
    shoe_forward = Vector((0, cos(pitch), -sin(pitch)))
    shoe_up = Vector((0, sin(pitch), cos(pitch)))
    forefoot_center = Vector((0, .048, .026))
    ball_contact = forefoot_center + Vector((0, .065, -.026))
    ankle_center = ball_contact - shoe_forward * .113 + shoe_up * .107
    shin_axis = standing_axis(4.5)
    thigh_axis = standing_axis(-1)
    knee_center = ankle_center + shin_axis * .365
    pelvis = knee_center + thigh_axis * .395
    spine = standing_axis(.75)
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
        offset = RIGHT * (sign * .100)
        ankle = ankle_center + offset
        knee = knee_center + offset
        hip = pelvis + offset
        shoe = forefoot_center + offset
        shoulder = chest + RIGHT * (sign * .176)
        if side == "L":
            wrist = Vector((-.314, .197, 1.024))
            elbow = elbow_at(shoulder, wrist, sign)
            palm = wrist + Vector((-.65, .75, -.10)).normalized() * .106
        else:
            elbow = shoulder + Vector((.076, -.064, -1)).normalized() * .309
            wrist = elbow + Vector((-.037, .106, -1)).normalized() * .27
            palm = wrist + Vector((-.05, .06, -1)).normalized() * .106
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, ankle + shoe_forward * .113, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + Vector((0, .066, 0)), "Pelvis"),
        })
    return bones


def transition(seconds, first, last):
    return blend_amount(max(0, min(1, (seconds - first) / (last - first))))


def tracking_knee(hip, ankle):
    thigh, shin = .395, .365
    knee_plane = ankle.x + (hip.x - ankle.x) * KNEE_LATERAL_FRACTION
    thigh_squared = thigh * thigh - (hip.x - knee_plane) ** 2
    shin_squared = shin * shin - (ankle.x - knee_plane) ** 2
    hip_in_plane = Vector((knee_plane, hip.y, hip.z))
    span = Vector((0, ankle.y - hip.y, ankle.z - hip.z))
    along = span.normalized()
    forward = Vector((0, -along.z, along.y))
    knee_along = (thigh_squared - shin_squared + span.length_squared) / (2 * span.length)
    knee_forward = sqrt(thigh_squared - knee_along * knee_along)
    return hip_in_plane + along * knee_along + forward * knee_forward


def single_leg_pose(seconds):
    balance = transition(seconds, .45, 1.20) - transition(seconds, 5.50, 6.10)
    hover = transition(seconds, 1.20, 1.85) - transition(seconds, 4.85, 5.50)
    heel_rise = transition(seconds, 1.85, 3.05) - transition(seconds, 3.65, 4.85)
    if not balance:
        return two_leg_pose(0)
    bones = two_leg_pose(heel_rise)
    neutral = two_leg_pose(0)
    # Keep the trunk upright over the support and leave room for the pelvis
    # to travel sideways without forcing either standing knee to lock.
    lateral = -.113 * balance
    shin_offset = lateral * KNEE_LATERAL_FRACTION
    thigh_offset = lateral - shin_offset
    drop = .76 - sqrt(.395 ** 2 - thigh_offset ** 2) - sqrt(.365 ** 2 - shin_offset ** 2) + .001 * balance
    shift = Vector((lateral, 0, -drop))
    support_lift = bones["Shoe.L"][0] - neutral["Shoe.L"][0]
    for name in ("Pelvis", "Spine", "Neck", "Head", "Upper arm.R", "Forearm.R", "Palm.R"):
        head, tail, parent = bones[name]
        bones[name] = head + shift, tail + shift, parent

    left_shoulder = bones["Upper arm.L"][0] + shift
    left_wrist = bones["Forearm.L"][1]
    left_elbow = elbow_at(left_shoulder, left_wrist, -1)
    bones["Upper arm.L"] = left_shoulder, left_elbow, "Spine"
    bones["Forearm.L"] = left_elbow, left_wrist, "Upper arm.L"

    left_ankle = bones["Shoe.L"][0]
    right_ankle = neutral["Shoe.R"][0] + hover * (Vector((-.026, -.164, .146)) + support_lift)
    for side, ankle in (("L", left_ankle), ("R", right_ankle)):
        hip = bones[f"Thigh.{side}"][0] + shift
        knee = tracking_knee(hip, ankle)
        bones[f"Thigh.{side}"] = hip, knee, "Pelvis"
        bones[f"Shin.{side}"] = knee, ankle, f"Thigh.{side}"

    pitch = radians(16) * hover
    forward = Vector((0, cos(pitch), -sin(pitch)))
    up = Vector((0, sin(pitch), cos(pitch)))
    toe_offset = neutral["Toe contact.R"][0] - neutral["Shoe.R"][0]
    right_toe = right_ankle + Vector((toe_offset.x, 0, 0)) + forward * toe_offset.y + up * toe_offset.z
    bones["Shoe.R"] = right_ankle, right_ankle + forward * .113, "Shin.R"
    bones["Toe contact.R"] = right_toe, right_toe + forward * .066, "Pelvis"
    return bones


def add_counter(material):
    boxes = (
        ((-.70, .098, .963), (-.362, .435, COUNTER_TOP), ("506960", "698478", "9fb8a5")),
        ((-.677, .124, 0), (-.624, .408, .963), ("465c54", "536d63", "698478")),
        ((-.439, .124, 0), (-.387, .408, .963), ("506960", "5a7468", "7c9686")),
    )
    add_box_prop(COUNTER_NAME, material, boxes)


def balancing_hands(surface, side):
    if side == "R":
        relaxed_hand(surface, side)
        return

    bone = "Palm.L"
    basis = surface.basis(bone)
    surface.loft(bone, ((-.019,.023,.018),(.021,.034,.017),(.054,.039,.014),(.078,.034,.010)), "skin")
    surface.oval(bone, (.034,.052,-.001), (.013,.029,.010), "skin")
    # The left fingertips stay put as the elbow opens during the rise.
    for x, length in ((-.026,.036),(-.009,.047),(.008,.045),(.025,.037)):
        rings = []
        for y, width, depth in ((.063,.008,.010),(.085,.008,.009),(.075+length,.007,.008),(.082+length,.005,.006)):
            height = (basis @ Vector((x, y, 0))).z
            reach = hypot(basis[2][0] * width, basis[2][2] * depth)
            center_z = (COUNTER_TOP + .0005 + reach - height) / basis[2][2] if y >= .085 else 0
            rings.append(surface.ring(basis, y, width, depth, "skin", ((bone, 1),), sides=12,
                                      center_x=x, center_z=center_z))
        for start, finish in zip(rings, rings[1:]):
            surface.bridge(start, finish)
        surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))


def add_single_leg_action(rig):
    animation = rig.animation_data
    original, original_slot = animation.action, animation.action_slot
    animation.action = None
    animate(rig, single_leg_pose, clip=SINGLE_CLIP, duration=SINGLE_DURATION, markers=[])
    animation.action.use_fake_user = True
    animation.action["motion_id"] = SINGLE_MOTION_ID
    animation.action["form_review"] = "Source-referenced original form illustration"
    animation.action["coach"] = SINGLE_PHASES
    animation.action = original
    animation.action_slot = original_slot
    bpy.context.scene.frame_set(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{MOTION_ID}.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    character = model_avatar(rig, hands=balancing_hands, shoes=flat_articulated_footwear, sleeve_trim={"R": "seam"},
                             rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, shoulder_smoothing=False)
    add_counter(character.data.materials[0])
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Two-leg calf raise · controlled lift", markers=markers)
    camera("Front · standing", (0, 3.10, .91), (0, 0, .91), 2.05)
    bpy.context.scene.camera = camera("Side · right", (3, .11, .91), (0, .11, .91), 2.05)
    camera("Three-quarter · right", (2.37, 2.18, 1.28), (0, .08, .93), 2.05)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as directory:
        original, combined = (Path(directory) / name for name in ("bilateral.glb", "combined.glb"))
        export_glb(original)
        add_single_leg_action(rig)
        camera("Front · left stance", (0, 3.10, .98), (-.09, -.03, .98), 3.88)
        camera("Side · left stance", (-3.10, -.04, 1.05), (-.07, -.04, .98), 3.88)
        camera("Three-quarter · left stance", (-3.05, -1.92, 1.45), (-.10, -.03, .98), 3.88)
        export_glb(combined)
        append_single_leg_action(original, combined, args.output.resolve(), SINGLE_MOTION_ID)
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
