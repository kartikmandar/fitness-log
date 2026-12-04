#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original Knee Push-Up with planted palms and knees."""

import argparse
from math import asin, cos, pi, radians, sin
from pathlib import Path

import bpy
from mathutils import Vector

from build_bird_dog import tucked_footwear
from build_pike_push_up import floor_hand
from build_pushup import RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, elbow_at, export_glb, make_rig
from pushup_avatar import ARMS_ON_MAT, model_avatar


MOTION_ID = "oedb-1218"
FILENAME = "knee-push-up.glb"
DURATION = 5.2
PHASES = {
    "setup": {"start": 0.0, "cue": "Plant your palms just wider than your shoulders and rest both knees on the mat."},
    "lower": {"start": .45, "cue": "Bend your elbows back and out slightly. Lower your chest and hips together."},
    "bottom": {"start": 2.10, "cue": "Pause at a controlled depth. Keep your head, shoulders, hips, and knees in line."},
    "press": {"start": 2.65, "cue": "Press evenly into both palms and raise your chest and hips together."},
    "reset": {"start": 4.70, "cue": "Finish tall through your shoulders with your knees and hands still planted."},
}
KNEE_HEIGHT = .052
KNEE_Y = -.340
SHIN_ANGLE = radians(9)
ROLLS = {f"{name}.{side}": pi for name in ("Shoe", "Toe contact") for side in "RL"}


def depth_at(seconds):
    lower, bottom, press, reset = (PHASES[name]["start"] for name in ("lower", "bottom", "press", "reset"))
    if seconds <= lower or seconds >= reset:
        return 0
    if seconds < bottom:
        return blend_amount((seconds - lower) / (bottom - lower))
    if seconds <= press:
        return 1
    return 1 - blend_amount((seconds - press) / (reset - press))


def pose_at(seconds):
    drop = depth_at(seconds)
    knee_center = Vector((0, KNEE_Y, KNEE_HEIGHT))
    length = .395 + .540
    chest_height = .615 - .325 * drop
    pitch = asin((chest_height - KNEE_HEIGHT) / length)
    axis = Vector((0, cos(pitch), sin(pitch)))
    pelvis = knee_center + axis * .395
    chest = knee_center + axis * length
    neck = chest + axis * .057
    head = neck + axis * .123
    bones = {
        "Pelvis": (pelvis, pelvis + axis * .170, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + axis * .185, "Neck"),
    }
    shin_direction = Vector((0, -cos(SHIN_ANGLE), sin(SHIN_ANGLE)))
    ankle_height = KNEE_HEIGHT + .365 * sin(SHIN_ANGLE)
    shoe_pitch = asin((ankle_height - .025) / .124)
    shoe_direction = Vector((0, -cos(shoe_pitch), -sin(shoe_pitch)))
    for side, sign in (("R", 1), ("L", -1)):
        hip = pelvis + RIGHT * (sign * .100)
        knee = knee_center + RIGHT * (sign * .100)
        ankle = knee + shin_direction * .365
        toe = ankle + shoe_direction * .124
        shoulder = chest + RIGHT * (sign * .176)
        wrist = Vector((sign * .202, .403, .044))
        elbow = elbow_at(shoulder, wrist, sign)
        palm = wrist + Vector((sign * .006, .112, -.035))
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, None),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, None),
            f"Shoe.{side}": (ankle, toe, None),
            f"Toe contact.{side}": (toe, toe + Vector((0, -.066, 0)), None),
        })
    return bones


def fit_contact_and_shoulder_skin(surface):
    for index, (point, bind) in enumerate(zip(surface.points, surface.skin, strict=True)):
        shin = next((name for name, _ in bind if name.startswith("Shin.")), None)
        if shin and abs(point.y - KNEE_Y) < .080 and point.z < .020:
            # Keep the contact patch anchored to the stationary shin while
            # the trousers above it can still blend across the moving thigh.
            point.z = .00045
            surface.skin[index] = ((shin, 1.0),)
        elif len(bind) == 1 and bind[0][0].startswith("Toe contact.") and point.z < .004:
            point.z = .00045
        if len(bind) == 2 and bind[0][0] == "Spine" and bind[1][0].startswith("Upper arm."):
            # Broaden the shoulder transition so the inside of the sleeve
            # folds smoothly without pinching when the arms straighten.
            arm, amount = bind[1]
            eased = amount + 1.2 * amount * (1 - amount) * (.5 - amount)
            surface.skin[index] = (("Spine", 1 - eased), (arm, eased))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{FILENAME}")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    lower, bottom = (PHASES[name]["start"] for name in ("lower", "bottom"))
    bind_time = lower + (bottom - lower) * .442
    rig = make_rig(lambda _: pose_at(bind_time), motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_reference"] = "https://www.acefitness.org/resources/everyone/exercise-library/13/bent-knee-push-up/"
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=floor_hand, shoes=tucked_footwear, connected_hands=True,
                         rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, arm_profile=ARMS_ON_MAT,
                         sleeve_trim={"R": "fabric", "L": "fabric"}, extras=fit_contact_and_shoulder_skin)
    add_box_prop("Exercise mat", avatar.data.materials[0], (
        ((-.375, -.944, -.012), (.375, .980, 0), ("749588", "91b0a4", "c2d6ca")),
    ))
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Knee push-up · palm and knee supports", markers=markers, rolls=ROLLS, duration=DURATION)
    camera("Front · head end and raised", (0, 3.05, 2.12), (0, .05, .29), 1.95)
    bpy.context.scene.camera = camera("Side · right and raised", (3.15, .12, .98), (0, .019, .33), 2.16)
    camera("Three-quarter · right", (2.31, 2.50, 1.52), (0, .02, .34), 2.17)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
