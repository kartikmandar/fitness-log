#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log alternating bird dog."""

import argparse
from math import asin, cos, pi, radians, sin
from pathlib import Path

import bpy
from mathutils import Matrix, Quaternion, Vector

from build_pushup import (
    RIGHT, ROOT, add_box_prop, animate, blend_amount, bone_frame, camera, export_glb, make_rig,
)
from pushup_avatar import model_avatar


MOTION_ID = "oedb-1572"
DURATION = 8.0
REFERENCE = "https://www.nasm.org/resource-center/exercise-library/bird-dog"
PHASES = {
    "setup": {"start": 0.0, "cue": "Start with hands under shoulders and knees under hips. Look down at the mat."},
    "reach_right": {"start": .40, "cue": "Reach your right arm forward and your left leg back together."},
    "hold_right": {"start": 1.75, "cue": "Keep your ribs facing the mat and both hips level. Breathe steadily."},
    "return_right": {"start": 2.45, "cue": "Bring your right hand and left knee back to the mat."},
    "switch": {"start": 3.70, "cue": "Settle on both hands and knees before changing sides."},
    "reach_left": {"start": 4.40, "cue": "Reach your left arm forward and your right leg back together."},
    "hold_left": {"start": 5.75, "cue": "Reach long through your hand and heel while keeping your back steady."},
    "return_left": {"start": 6.45, "cue": "Bring your left hand and right knee back with control."},
    "reset": {"start": 7.70, "cue": "Reset with all four contacts on the mat."},
}
UPPER_ARM, FOREARM = .309, .270
THIGH, SHIN = .395, .365
WRIST_HEIGHT = .023
TOE_HEIGHT = .024
BASE_UPPER_ANGLE = radians(-3)
BASE_FOREARM_ANGLE = asin(-UPPER_ARM * sin(BASE_UPPER_ANGLE) / FOREARM)
BASE_SHIN_ANGLE = radians(12)
# The recessed rear ring of the shared shin mesh touches the mat just behind the knee.
KNEE_HEIGHT = .045 * cos(BASE_SHIN_ANGLE) + .037 * sin(BASE_SHIN_ANGLE) + .0002
BASE_SHOE_ANGLE = asin((KNEE_HEIGHT + SHIN * sin(BASE_SHIN_ANGLE) - TOE_HEIGHT) / .124)
ROLLS = {f"{part}.{side}": pi for part in ("Shoe", "Toe contact") for side in "RL"}


def reach_amount(seconds, side):
    reaches, holds, returns = (PHASES[f"{name}_{side}"]["start"] for name in ("reach", "hold", "return"))
    resets = PHASES["switch" if side == "right" else "reset"]["start"]
    if seconds < reaches or seconds >= resets:
        return 0
    if seconds < holds:
        return blend_amount((seconds - reaches) / (holds - reaches))
    if seconds < returns:
        return 1
    return 1 - blend_amount((seconds - returns) / (resets - returns))


def pose_at(seconds):
    pelvis = Vector((0, -.255, KNEE_HEIGHT + THIGH))
    chest = Vector((0, .285, WRIST_HEIGHT + UPPER_ARM * cos(BASE_UPPER_ANGLE)
                    + FOREARM * cos(BASE_FOREARM_ANGLE)))
    axis = (chest - pelvis).normalized()
    neck = chest + axis * .064
    head = neck + axis * .125
    bones = {
        "Pelvis": (pelvis, pelvis + axis * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + axis * .185, "Neck"),
    }

    right, left = (reach_amount(seconds, active) for active in ("right", "left"))
    for side, sign, arm_reach, leg_reach in (("R", 1, right, left), ("L", -1, left, right)):
        shoulder = chest + RIGHT * (sign * .176)
        upper = BASE_UPPER_ANGLE * (1 - arm_reach) + radians(88.6) * arm_reach
        fore = (BASE_FOREARM_ANGLE * (1 - arm_reach) + radians(89.3) * arm_reach
                + radians(4.5) * sin(pi * arm_reach))
        elbow = shoulder + Vector((0, sin(upper), -cos(upper))) * UPPER_ARM
        wrist = elbow + Vector((0, sin(fore), -cos(fore))) * FOREARM
        hand_pitch = radians(2.5 * arm_reach)
        fingertip = wrist + Vector((0, cos(hand_pitch), -sin(hand_pitch))) * .134

        hip = pelvis + RIGHT * (sign * .099)
        thigh_pitch = radians(88.4 * leg_reach)
        shin_pitch = BASE_SHIN_ANGLE * (1 - leg_reach) + radians(.75) * leg_reach
        knee = hip + Vector((0, -sin(thigh_pitch), -cos(thigh_pitch))) * THIGH
        ankle = knee + Vector((0, -cos(shin_pitch), sin(shin_pitch))) * SHIN
        foot_pitch = BASE_SHOE_ANGLE * (1 - leg_reach) + radians(11) * leg_reach
        toe = ankle + Vector((0, -cos(foot_pitch), -sin(foot_pitch))) * .124
        forefoot_pitch = radians(11 * leg_reach)
        toe_axis = Vector((0, -cos(forefoot_pitch), -sin(forefoot_pitch)))
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, fingertip, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (toe, toe + toe_axis * .066, f"Shoe.{side}"),
        })
    return bones


def spread_hand(model, side):
    palm = f"Palm.{side}"
    model.loft(palm, [
        (-.023, .023, .017), (.017, .032, .017), (.051, .038, .016), (.075, .037, .014),
        (.089, .035, .011),
    ], "skin", center_z=-.006)
    inward = -1 if side == "R" else 1
    model.oval(palm, (inward * .033, .055, -.006), (.015, .034, .012), "skin", sides=10)
    for offset, length in ((-.026, .039), (-.008, .053), (.009, .050), (.025, .038)):
        model.oval(palm, (inward * offset, .089 + length * .31, -.009),
                   (.010, length * .58, .009), "skin", sides=8)


def tucked_footwear(model, side):
    rear, toes = f"Shoe.{side}", f"Toe contact.{side}"
    model.loft(rear, [
        (-.047, .027, .026), (-.018, .036, .037), (.027, .041, .041), (.062, .045, .037),
        (.100, .044, .030), (.123, .040, .024),
    ], "hair")
    model.loft(toes, [
        (-.031, .031, .008), (-.017, .041, .014), (.008, .043, .016), (.032, .036, .013),
        (.044, .024, .009),
    ], "sole", center_z=-.008)
    model.loft(toes, [
        (-.028, .031, .015), (-.012, .041, .027), (.010, .041, .023), (.032, .035, .017),
        (.043, .022, .011),
    ], "hair", center_z=.009)


def fitting_pose(_):
    # Fit the seams halfway through each limb's range. The animation still
    # starts with all four contacts on the mat and follows its original path.
    right, left = (pose_at((PHASES[f"reach_{side}"]["start"] + PHASES[f"hold_{side}"]["start"]) / 2)
                   for side in ("right", "left"))
    fitted = dict(right)
    for limb in ("Upper arm", "Forearm", "Palm"):
        fitted[f"{limb}.L"] = left[f"{limb}.L"]
    for limb in ("Thigh", "Shin", "Shoe", "Toe contact"):
        fitted[f"{limb}.R"] = left[f"{limb}.R"]
    return fitted


def fit_bird_dog_supports(surface):
    setup = {name: bone_frame(head, tail, ROLLS.get(name, 0))
             for name, (head, tail, _) in pose_at(0).items()}
    transfer = {name: frame @ surface.basis(name).inverted() for name, frame in setup.items()}
    knee_local = {name: setup[name].inverted() for name in ("Shin.R", "Shin.L")}
    zero = Matrix(((0, 0, 0, 0),) * 4)
    for index, (point, bind) in enumerate(zip(surface.points, surface.skin, strict=True)):
        # Invert the skin deformation after fitting the underside in the
        # fully grounded setup, leaving the blended joint weights intact.
        matrix = sum((transfer[name] * amount for name, amount in bind), zero)
        grounded = matrix @ point
        knee = next((name for name, _ in bind if name in knee_local), None)
        if knee and grounded.z < .031 and abs((knee_local[knee] @ grounded).y) < .080:
            grounded.z = .0005
        elif len(bind) == 1:
            name, _ = bind[0]
            if (name.startswith("Palm.") and grounded.z < .006) or (name.startswith("Toe contact.") and grounded.z < .004):
                grounded.z = .0004
            else:
                continue
        else:
            continue
        surface.points[index] = matrix.inverted() @ grounded


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/bird-dog.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(fitting_pose, motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["exercise_id"] = MOTION_ID
    rig["form_reference"] = REFERENCE
    rig["coach"] = PHASES
    character = model_avatar(rig, shoes=tucked_footwear, hands=spread_hand, sleeve_trim={"L": "seam"},
                             right_knee_trim="accent", rounded_elbows=True, rounded_knees=True,
                             ankle_cuffs=True, shoulder_smoothing=False, extras=fit_bird_dog_supports)
    add_box_prop("Exercise mat", character.data.materials[0], (
        ((-.355, -1.11, -.014), (.355, .98, 0), ("86a69b", "9fb7ae", "d3e2d9")),
    ))
    markers = [(phase["start"], name.replace("_", " ").title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Bird dog · alternating reach", markers=markers, rolls=ROLLS, duration=DURATION)
    bpy.context.scene.render.resolution_y = bpy.context.scene.render.resolution_x
    overhead = camera("Front · overhead", (0, -.085, 3.1), (0, -.085, 0), 2.40)
    overhead.rotation_euler = (overhead.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right and elevated", (3, -.085, 1.12), (0, -.085, .345), 2.40)
    # Keep both support contacts visible at a shallow angle to the mat.
    camera("Three-quarter · right", (2.98, 1.30, 1.04), (0, -.085, .34), 2.40)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
