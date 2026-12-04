#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log standing single-arm band row."""

import argparse
from math import sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_band_row import ANCHOR_DEPTH, ANCHOR_HEIGHT, GRIP_CENTER, ROLLS, add_anchor, add_band_strip, closed_grip
from build_band_row import pose_at as row_pose
from build_pushup import ROOT, animate, blend_amount, bone_frame, camera, export_glb, make_rig, repetition_progress
from pushup_avatar import flat_standing_footwear, model_avatar


MOTION_ID = "single-arm-band-row"
HANDLE = "Band handle"
DURATION = 12.0
HALF = DURATION / 2
HANDLE_END = Vector((0, .020, 0))
MEET_START, PASS_START, PASS_END, MEET_END = 3.65, 4.31, 4.58, 5.57
PHASES = {
    "setup_right": {"start": 0.0, "cue": "Face the waist-height anchor. Start with the band in your right hand."},
    "pull_right": {"start": .4, "cue": "Pull your right elbow close to your ribs. Keep your chest and hips square."},
    "stop_right": {"start": 1.9, "cue": "Stop at the torso line."},
    "return_right": {"start": 2.3, "cue": "Ease your right hand forward."},
    "switch_left": {"start": MEET_START, "cue": "Bring the band forward and pass the grip to your left hand."},
    "setup_left": {"start": 6.0, "cue": "Keep your feet planted. Let your right arm rest by your side."},
    "pull_left": {"start": 6.4, "cue": "Pull your left elbow close to your ribs. Keep your chest and hips square."},
    "stop_left": {"start": 7.9, "cue": "Stop at the torso line."},
    "return_left": {"start": 8.3, "cue": "Ease your left hand forward."},
    "switch_right": {"start": 9.65, "cue": "Bring the band forward and pass the grip to your right hand."},
}


def elbow_in_plane(shoulder, wrist, hint):
    span = wrist - shoulder
    length = span.length
    direct = span / length
    upper, forearm = .309, .27
    projection = (upper * upper - forearm * forearm + length * length) / (2 * length)
    bend = (hint - hint.dot(direct) * direct).normalized()
    return shoulder + direct * projection + bend * sqrt(upper * upper - projection * projection)


def arm_pose(bones, side):
    shoulder = bones[f"Upper arm.{side}"][0]
    elbow = bones[f"Forearm.{side}"][0]
    wrist, palm, _ = bones[f"Palm.{side}"]
    return shoulder, elbow, wrist, palm


def resting_arm(shoulder, sign):
    elbow = shoulder + Vector((sign * .075, -.045, -1)).normalized() * .309
    wrist = elbow + Vector((-sign * .032, .095, -1)).normalized() * .27
    palm = wrist + Vector((-sign * .032, .07, -1)).normalized() * .106
    return shoulder, elbow, wrist, palm


def transfer_arm(shoulder, sign):
    fingers = Vector((-.04 * sign, 1, -.15)).normalized()
    grip = Vector((sign * .036, .470, 1.053))
    wrist = grip - fingers * GRIP_CENTER.y
    elbow = elbow_in_plane(shoulder, wrist, Vector((sign * .42, -.14, -1)))
    return shoulder, elbow, wrist, wrist + fingers * .106


def transition(start, end, amount):
    if amount <= 0:
        return start
    if amount >= 1:
        return end
    shoulder_a, elbow_a, wrist_a, palm_a = start
    shoulder_b, elbow_b, wrist_b, palm_b = end
    shoulder = shoulder_a.lerp(shoulder_b, amount)
    wrist = wrist_a.lerp(wrist_b, amount)
    plane = (elbow_a - shoulder_a).lerp(elbow_b - shoulder_b, amount)
    elbow = elbow_in_plane(shoulder, wrist, plane)
    fingers = (palm_a - wrist_a).lerp(palm_b - wrist_b, amount).normalized()
    return shoulder, elbow, wrist, wrist + fingers * .106


def grip_position(arm, side):
    _, _, wrist, palm = arm
    direction = (palm - wrist).normalized()
    return bone_frame(wrist, palm, ROLLS[f"Palm.{side}"]) @ GRIP_CENTER, direction


def pose_at(seconds):
    outgoing, incoming = ("R", "L") if seconds < HALF else ("L", "R")
    local = seconds if seconds < HALF else seconds - HALF
    bones = row_pose(local)
    signs = {"R": 1, "L": -1}
    shoulder_glide = Vector((0, .016 * (1 - repetition_progress(local)), 0))
    neutral = {side: resting_arm(bones[f"Upper arm.{side}"][0] - shoulder_glide, signs[side])
               for side in "RL"}

    if local < MEET_START:
        arms = {outgoing: arm_pose(bones, outgoing), incoming: neutral[incoming]}
        grip, direction = grip_position(arms[outgoing], outgoing)
    else:
        ready = {side: arm_pose(bones, side) for side in "RL"}
        meeting = {side: transfer_arm(ready[side][0], signs[side]) for side in "RL"}
        if local < PASS_START:
            p = blend_amount((local - MEET_START) / (PASS_START - MEET_START))
            arms = {outgoing: transition(ready[outgoing], meeting[outgoing], p),
                    incoming: transition(neutral[incoming], meeting[incoming], p)}
            grip, direction = grip_position(arms[outgoing], outgoing)
        elif local < PASS_END:
            p = blend_amount((local - PASS_START) / (PASS_END - PASS_START))
            arms = meeting
            start, first = grip_position(arms[outgoing], outgoing)
            end, last = grip_position(arms[incoming], incoming)
            grip, direction = start.lerp(end, p), first.lerp(last, p).normalized()
        else:
            p = blend_amount(min(1, (local - PASS_END) / (MEET_END - PASS_END)))
            arms = {outgoing: transition(meeting[outgoing], neutral[outgoing], p),
                    incoming: transition(meeting[incoming], ready[incoming], p)}
            grip, direction = grip_position(arms[incoming], incoming)

    for side, (shoulder, elbow, wrist, palm) in arms.items():
        bones[f"Upper arm.{side}"] = shoulder, elbow, "Spine"
        bones[f"Forearm.{side}"] = elbow, wrist, f"Upper arm.{side}"
        bones[f"Palm.{side}"] = wrist, palm, f"Forearm.{side}"
    bones[HANDLE] = grip, grip + direction * .08, None
    return bones


def add_band_and_handle(model):
    model.loft(HANDLE, [(-.016,.026,.008),(-.009,.044,.013),(.013,.044,.013),(.025,.031,.009)], "seam")
    add_band_strip(model, Vector((0, ANCHOR_DEPTH, ANCHOR_HEIGHT)), HANDLE, HANDLE_END, half_thickness=.0035)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{MOTION_ID}.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    character = model_avatar(rig, shoes=flat_standing_footwear, hands=closed_grip, extras=add_band_and_handle,
                             connected_hands=True, rounded_elbows=True, rounded_knees=True,
                             ankle_cuffs=True, shoulder_smoothing=False)
    add_anchor(character.data.materials[0])
    markers = [(phase["start"], name.replace("_", " ").title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Single-arm standing band row · controlled handover", markers=markers,
            rolls=ROLLS, duration=DURATION)
    bpy.context.scene.render.resolution_y = bpy.context.scene.render.resolution_x
    # Keep the frontal alignment while lifting the sightline above the
    # anchor bracket so it cannot hide the two hands during the pass.
    camera("Front · standing", (0, 3.10, 1.53), (0, .38, .91), 2.24)
    bpy.context.scene.camera = camera("Side · right and elevated", (3, .46, 1.16), (0, .46, .91), 2.05)
    # Each pull has a profile on its working side. The torso otherwise
    # blocks the far elbow when the model finishes the row.
    camera("Side · left and elevated", (-3, .46, 1.16), (0, .46, .91), 2.05)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
