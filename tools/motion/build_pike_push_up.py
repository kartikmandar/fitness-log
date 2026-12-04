#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original floor Pike Push-Up with planted palms and forefeet.

Technique references:
https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/454.yaml
https://nick-e.com/pikepushup/
https://www.mpcalisthenics.com/tutorial/pike-push-ups
"""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_pushup import RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig, sagittal_knee
from build_reverse_lunge import flat_articulated_footwear, foot_at
from build_wall_pushup import planted_hand
from pushup_avatar import ARMS_ON_MAT, model_avatar


MOTION_ID = "oedb-454"
FILENAME = "pike-push-up.glb"
MAT = "Exercise mat"
DURATION = 5.2
FOOT_SETBACK = -.145
PELVIS_TO_ANKLE, SPINE_LENGTH = .7575, .54
SHOULDER_HALF_WIDTH = .176
PHASES = {
    "setup": {"start": 0.0, "cue": "Plant both palms and the balls of your feet. Raise your hips into an inverted V with your legs long."},
    "lower": {"start": .45, "cue": "Keep your elbows over your wrists as your head moves forward and down ahead of your hands."},
    "bottom": {"start": 2.10, "cue": "Keep your forearms nearly upright. Stop with your head just above the floor and your hips still high."},
    "press": {"start": 2.65, "cue": "Press evenly through both palms to raise yourself back into the pike."},
    "reset": {"start": 4.70, "cue": "Finish with long arms and high hips. Keep your hands and feet in place."},
}


def depth_at(seconds):
    lower, bottom, press, reset = (PHASES[name]["start"] for name in ("lower", "bottom", "press", "reset"))
    if seconds <= lower or seconds >= reset:
        return 0
    if seconds < bottom:
        return blend_amount((seconds - lower) / (bottom - lower))
    if seconds < press:
        return 1
    return 1 - blend_amount((seconds - press) / (reset - press))


def press_segment(lateral, length, angle):
    sagittal = sqrt(length ** 2 - lateral ** 2)
    angle = radians(angle)
    return Vector((lateral, sagittal * sin(angle), sagittal * cos(angle)))


def press_arm(depth, sign):
    wrist = Vector((sign * .200, .770, .044))
    elbow_width = .196 + .014 * depth
    # Keep the forearm close to vertical while the upper arm rotates around
    # the elbow. Both segment lengths and the palm position remain unchanged.
    elbow = wrist + press_segment(sign * (elbow_width - .200), .270, -6 + depth)
    shoulder = elbow + press_segment(sign * (SHOULDER_HALF_WIDTH - elbow_width), .309, -8 + 88 * depth)
    return shoulder, elbow, wrist


def raised_pelvis(ankle, chest):
    # Find the high intersection of the fixed leg and torso reaches. As the
    # shoulders move forward, the hips follow without pulling the feet along.
    span = chest - ankle
    axis = span.normalized()
    along = (PELVIS_TO_ANKLE ** 2 - SPINE_LENGTH ** 2 + span.length_squared) / (2 * span.length)
    high = Vector((0, -axis.z, axis.y))
    return ankle + axis * along + high * sqrt(PELVIS_TO_ANKLE ** 2 - along ** 2)


def pose_at(seconds):
    depth = depth_at(seconds)
    chest = press_arm(depth, 1)[0] - RIGHT * SHOULDER_HALF_WIDTH
    central_ankle = foot_at(0, FOOT_SETBACK, 0, 53)[0]
    pelvis = raised_pelvis(central_ankle, chest)
    front_of_back = (chest - pelvis).normalized()
    neck_dip = radians(8 * depth + 4.8 * sin(pi * depth) * (1 - depth))
    neck_axis = Vector((0, front_of_back.y * cos(neck_dip) + front_of_back.z * sin(neck_dip),
                        front_of_back.z * cos(neck_dip) - front_of_back.y * sin(neck_dip)))
    neck = chest + front_of_back * .052
    head = neck + neck_axis * .123
    bones = {
        "Pelvis": (pelvis, pelvis + front_of_back * .170, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + neck_axis * .185, "Neck"),
    }
    for side, sign in (("R", 1), ("L", -1)):
        ankle, foot, sole = foot_at(sign, FOOT_SETBACK, 0, 53)
        hip = pelvis + RIGHT * (sign * .120)
        knee = sagittal_knee(hip, ankle, bend=-1)
        shoulder, elbow, wrist = press_arm(depth, sign)
        palm = wrist + Vector((sign * .006, .112, -.035))
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, None),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, foot, None),
            f"Toe contact.{side}": (sole, sole + Vector((0, .066, 0)), None),
        })
    return bones


def floor_hand(surface, side, wrist):
    start = len(surface.points)
    planted_hand(surface, side, wrist)
    # The hand mesh is fixed to a floor-ready palm. Press the finger pads and
    # palm base flat while retaining shape around the raised wrist.
    for point in surface.points[start:]:
        if point.z < .008:
            point.z = .00045


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{FILENAME}")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bind_time = (PHASES["lower"]["start"] + PHASES["bottom"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(bind_time), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=floor_hand, shoes=flat_articulated_footwear, connected_hands=True,
                         rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, arm_profile=ARMS_ON_MAT,
                         sleeve_trim={"R": "fabric", "L": "fabric"})
    add_box_prop(MAT, avatar.data.materials[0], (
        ((-.375, -.020, -.012), (.375, 1.320, 0), ("749588", "91b0a4", "c2d6ca")),
    ))
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Pike push-up · hands and forefeet planted", markers=markers, duration=DURATION)
    bpy.context.scene.render.resolution_y = bpy.context.scene.render.resolution_x
    camera("Front · head end and raised", (0, 3.25, 1.52), (0, .64, .42), 1.57)
    bpy.context.scene.camera = camera("Side · right and raised", (3.15, .67, 1.03), (0, .65, .43), 1.68)
    camera("Three-quarter · right", (2.47, 3.38, 3.02), (0, .64, .44), 1.76)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
