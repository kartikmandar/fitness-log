#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log forearm plank."""

import argparse
from math import asin, cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_pushup import (
    RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig,
    sagittal_knee,
)
from pushup_avatar import model_avatar


MOTION_ID = "oedb-2507"
DURATION = 6.0
PHASES = {
    "setup": {"start": 0.0, "cue": "Set both forearms down. Tuck both toes and start with your knees resting."},
    "lift": {"start": .45, "cue": "Press through your forearms and toes, and lift both knees."},
    "hold": {"start": 1.60, "cue": "Keep your shoulders over your elbows and a straight line from head to heels. Breathe steadily."},
    "lower": {"start": 4.25, "cue": "Lower both knees to the mat with control."},
    "reset": {"start": 5.55, "cue": "Rest on your knees and forearms."},
}
ELBOW = Vector((0, .50, .041))
FOREARM_LENGTH = .270
UPPER_ARM_LENGTH = .309
HIP_WIDTH = .093
SHOULDER_WIDTH = .176
TORSO_LENGTH = .540
ANKLE_FROM_TOES = Vector((0, -.149 * sin(radians(47)), .149 * cos(radians(47))))
ANKLE_HEIGHT = .030 + ANKLE_FROM_TOES.z
HOLD_LIFT = ELBOW.z + UPPER_ARM_LENGTH - ANKLE_HEIGHT
HOLD_LENGTH = TORSO_LENGTH + .75985
HOLD_PITCH = asin(HOLD_LIFT / HOLD_LENGTH)
ANKLE = Vector((0, ELBOW.y - sqrt(HOLD_LENGTH ** 2 - HOLD_LIFT ** 2), ANKLE_HEIGHT))
TOE = ANKLE - ANKLE_FROM_TOES


def plank_progress(seconds):
    lift, hold, lower, reset = (PHASES[name]["start"] for name in ("lift", "hold", "lower", "reset"))
    if seconds < lift or seconds >= reset:
        return 0
    if seconds < hold:
        return blend_amount((seconds - lift) / (hold - lift))
    if seconds < lower:
        return 1
    return 1 - blend_amount((seconds - lower) / (reset - lower))


def pose_at(seconds):
    support = 1 - plank_progress(seconds)
    shoulder_angle = .158 * support
    pitch = HOLD_PITCH + .025 * support
    axis = Vector((0, cos(pitch), sin(pitch)))
    chest = ELBOW + Vector((0, -sin(shoulder_angle), cos(shoulder_angle))) * UPPER_ARM_LENGTH
    pelvis = chest - axis * TORSO_LENGTH
    neck = chest + axis * .085
    head = neck + axis * .125
    bones = {
        "Pelvis": (pelvis, pelvis + axis * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + axis * .185, "Neck"),
    }

    for side, sign in (("R", 1), ("L", -1)):
        upper_offset = RIGHT * (sign * SHOULDER_WIDTH)
        lower_offset = RIGHT * (sign * HIP_WIDTH)
        shoulder = chest + upper_offset
        elbow = ELBOW + upper_offset
        wrist_drop = .010
        wrist = elbow + Vector((0, sqrt(FOREARM_LENGTH ** 2 - wrist_drop ** 2), -wrist_drop))
        fingertips = wrist + Vector((0, .105, -.014))
        hip = pelvis + lower_offset
        ankle = ANKLE + lower_offset
        knee = sagittal_knee(hip, ankle, bend=-1)
        toe = TOE + lower_offset
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, fingertips, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (toe, toe + Vector((0, .066, 0)), "Pelvis"),
        })
    return bones


def support_hand(model, side):
    palm = f"Palm.{side}"
    model.loft(palm, [
        (-.021, .023, .017), (.018, .033, .018), (.048, .038, .016), (.080, .036, .015),
        (.113, .026, .012), (.130, .009, .008),
    ], "skin", center_z=-.004)
    inward = -1 if side == "R" else 1
    model.oval(palm, (inward * .031, .053, -.007), (.016, .038, .012), "skin", sides=10)


def planted_footwear(model, side):
    ankle, toes = f"Shoe.{side}", f"Toe contact.{side}"
    model.loft(ankle, [
        (-.059, .028, .029), (-.026, .039, .046), (.035, .045, .050), (.078, .045, .046),
        (.103, .042, .039), (.128, .034, .032),
    ], "hair")
    model.loft(toes, [
        (-.055, .029, .008), (-.027, .041, .012), (.012, .043, .013),
        (.040, .038, .013), (.059, .021, .009),
    ], "sole", center_z=-.017)
    model.loft(toes, [
        (-.055, .028, .013), (-.023, .041, .028), (.011, .044, .026),
        (.037, .039, .021), (.058, .020, .013),
    ], "hair", center_z=.007)


def fit_knees_to_mat(surface):
    # Build a small compressed patch in the resting shape. Its original
    # knee/shin weights lift it naturally as the leg moves away from the mat.
    for side in "RL":
        shin = f"Shin.{side}"
        local = surface.basis(shin).inverted()
        for point, bind in zip(surface.points, surface.skin, strict=True):
            if point.z < .025 and any(name == shin for name, _ in bind) and abs((local @ point).y) < .080:
                point.z = .0005


def fit_plank_supports(surface):
    fit_knees_to_mat(surface)
    for side in "RL":
        forearm = f"Forearm.{side}"
        local = surface.basis(forearm).inverted()
        palm = f"Palm.{side}"
        toes = f"Toe contact.{side}"
        for index, (point, bind) in enumerate(zip(surface.points, surface.skin, strict=True)):
            influences = {name for name, _ in bind}
            if point.z < .011 and forearm in influences and -.008 < (local @ point).y < .246:
                point.z = .0004
                surface.skin[index] = ((forearm, 1),)
            elif point.z < .003 and (influences == {palm} or influences == {toes}):
                point.z = .0004


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/forearm-plank.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["exercise_id"] = MOTION_ID
    rig["coach"] = PHASES
    character = model_avatar(rig, shoes=planted_footwear, hands=support_hand,
                             rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, shoulder_smoothing=False,
                             extras=fit_plank_supports)
    add_box_prop("Exercise mat", character.data.materials[0], (
        ((-.355, -.938, -.014), (.355, 1.006, 0), ("86a69b", "9fb7ae", "d3e2d9")),
    ))
    animate(rig, pose_at, clip="Forearm plank · knees down and hold",
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()], duration=DURATION)
    overhead = camera("Front · overhead", (0, .047, 3.1), (0, .047, 0), 2.19)
    overhead.rotation_euler = (overhead.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right", (3, .047, .22), (0, .047, .22), 2.19)
    camera("Three-quarter · right", (2.50, .65, 1.65), (0, .047, .17), 2.19)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
