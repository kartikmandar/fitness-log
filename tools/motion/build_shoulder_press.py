#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log right shoulder inward press."""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_pushup import ROOT, RIGHT, animate, blend_amount, camera, export_glb, make_rig, standing_footwear
from pushup_avatar import model_avatar


MOTION_ID = "shoulder-internal-rotation-hold"
DURATION = 7.30
ROLLS = {"Palm.R": -pi / 2, "Palm.L": pi / 2}
PHASES = {
    "setup": {"start": 0.0, "cue": "Set your right elbow by your ribs. Look for the coral sleeve stripe."},
    "approach": {"start": 0.35, "cue": "Bring your left palm to the inside of your right palm."},
    "hold": {"start": 1.15, "cue": "Press inward into your left palm. Keep your right forearm and torso still."},
    "release": {"start": 6.15, "cue": "Ease off the pressure and move your left hand away."},
    "reset": {"start": 6.95, "cue": "Reset with the right elbow still at your side."},
}


def approach_amount(seconds):
    approach, hold, release, reset = (PHASES[name]["start"] for name in ("approach", "hold", "release", "reset"))
    if approach < seconds < hold:
        return blend_amount((seconds - approach) / (hold - approach))
    if hold <= seconds <= release:
        return 1
    if release < seconds < reset:
        return 1 - blend_amount((seconds - release) / (reset - release))
    return 0


def left_elbow(shoulder, wrist):
    # Solve both lengths while keeping the supporting upper arm down and outside the ribs.
    offset = wrist - shoulder
    distance = offset.length
    line = offset.normalized()
    upper, forearm = .309, .27
    assert abs(upper - forearm) < distance < upper + forearm
    along = (upper * upper - forearm * forearm + distance * distance) / (2 * distance)
    hint = Vector((0, .4, -1))
    plane = (hint - hint.dot(line) * line).normalized()
    return shoulder + along * line + sqrt(upper * upper - along * along) * plane


def pose_at(seconds):
    up = Vector((0, 0, 1))
    ankle_center = Vector((0, 0, .107))
    knee_center = ankle_center + Vector((0, sin(radians(3)), cos(radians(3)))) * .365
    pelvis = knee_center + Vector((0, sin(radians(-3)), cos(radians(-3)))) * .395
    chest = pelvis + up * .54
    neck = chest + up * .035
    head = neck + up * .125
    bones = {
        "Pelvis": (pelvis, pelvis + up * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + up * .185, "Neck"),
    }

    right_shoulder = chest + RIGHT * .176
    right_elbow = right_shoulder + Vector((-.014, .080, -1)).normalized() * .309
    # The working arm stays fixed, with its thumb upright and palm facing the centerline.
    right_fingers = Vector((-.5, 1, .06)).normalized()
    right_wrist = right_elbow + right_fingers * .27

    left_shoulder = chest - RIGHT * .176
    left_fingers = Vector((.20, 1, -.60)).normalized()
    # The supporting palm meets the right palm obliquely as the forearms converge.
    right_palm_center = right_wrist + right_fingers * .080 - up * .015
    right_across = (RIGHT - right_fingers * right_fingers.dot(RIGHT)).normalized()
    at_contact = right_palm_center - right_across * .046 - left_fingers * .065
    clear_of_contact = at_contact + Vector((-.090, -.034, -.045))
    left_wrist = clear_of_contact.lerp(at_contact, approach_amount(seconds))

    arms = {
        "R": (right_shoulder, right_elbow, right_wrist, right_fingers),
        "L": (left_shoulder, left_elbow(left_shoulder, left_wrist), left_wrist, left_fingers),
    }
    for side, sign in (("R", 1), ("L", -1)):
        shoulder, elbow, wrist, fingers = arms[side]
        foot_offset = RIGHT * (sign * .100)
        ankle = ankle_center + foot_offset
        knee = knee_center + foot_offset
        hip = pelvis + foot_offset
        shoe = foot_offset + Vector((0, .048, .026))
        toe = shoe + Vector((0, .121, .008))
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + fingers * .106, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + Vector((0, .066, 0)), "Pelvis"),
        })
    return bones


def standing_hand(surface, side):
    """Keep the opposed palm pads broad and add individually formed fingers."""
    bone = f"Palm.{side}"
    sign = 1 if side == "R" else -1
    surface.loft(bone, ((-.024,.023,.020),(.020,.034,.018),(.055,.041,.017),
                        (.076,.042,.017),(.092,.040,.016),(.107,.031,.013)), "skin", center_z=-.0008)
    for across, length, curl in ((-.025,.019,-.002),(-.009,.036,.001),(.008,.038,.002),(.024,.028,.001)):
        surface.loft(bone, ((.088,.009,.010),(.098,.009,.010),(.091 + length,.007,.008),
                            (.098 + length,.005,.006)), "skin", center_x=across * sign, center_z=curl, sides=8)
    surface.oval(bone, (-sign * .032,.052,-.002), (.016,.038,.013), "skin")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{MOTION_ID}.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    model_avatar(rig, hands=standing_hand, shoes=standing_footwear, sleeve_trim={"L": "seam"}, rounded_elbows=True)
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Right shoulder inward press · isometric", markers=markers, rolls=ROLLS,
            duration=DURATION)
    camera("Front · shoulder setup", (0, 3.1, 1.31), (0, 0, 1.31), 1.18)
    bpy.context.scene.camera = camera("Side · right", (3, 1.30, 1.78), (0, .11, 1.38), 1.18)
    camera("Three-quarter · right", (2.37, 2.18, 1.48), (0, .11, 1.31), 1.18)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
