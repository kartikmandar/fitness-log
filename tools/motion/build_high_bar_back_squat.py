#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log high-bar back squat.

Technique references:
https://www.nsca.com/contentassets/116c55d64e1343d2b264e05aaf158a91/basics_of_strength_and_conditioning_manual.pdf#page=49
https://pmc.ncbi.nlm.nih.gov/articles/PMC7706642/
https://raw.githubusercontent.com/openbody/openbody-registry/66660efd17364be3e9700997a398a208738403ee/data/exercises.json
"""

import argparse
from functools import partial
from math import asin, atan2, cos, hypot, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_barbell_rdl import BAR, PALM_REACH, add_barbell, wrapped_hand
from build_bodyweight_squat import squat_ring_color
from build_dumbbell_goblet_squat import GOBLET_LEGS
from build_pull_up import eased_phase
from build_pushup import RIGHT, ROOT, animate, camera, export_glb, make_rig
from pushup_avatar import ARM, build_shirt, flat_standing_footwear, model_avatar, smoothstep


MOTION_ID = "openbody-squat-barbell-high-bar-45849dfcd0"
CLIP = "High-bar back squat · bilateral unracked repetition"
DURATION, FPS = 5.2, 60
THIGH, SHIN = .395, .365
HIP_X, ANKLE_X = .105, .176
ANKLE_HEIGHT, TOE_OUT = .107, radians(15)
BAR_DEPTH, BAR_AXIAL = .084, .576
MIDFOOT_Y, GRIP_X = .050, .345
UPPER_ARM, FOREARM = .309, .270
PHASES = {
    "setup": {"start": 0.0, "cue": "Start clear of the rack with the bar across your upper traps. Hold it with both hands and plant your whole foot on both sides."},
    "lower": {"start": .58, "cue": "Bend at your hips and knees together. Let your knees follow your toes while keeping the bar over the middle of your feet."},
    "hold": {"start": 2.15, "cue": "Pause near thigh-parallel at a depth you can control. Keep your heels down and your neck in line with your back."},
    "stand": {"start": 2.55, "cue": "Press through both feet and let your hips and shoulders rise together."},
    "reset": {"start": 4.65, "cue": "Finish tall and settle before the next repetition."},
}
TRAP_SHIRT = (
    (.012,.135,.091), (.090,.128,.088), (.200,.131,.090), (.305,.152,.096),
    (.394,.170,.106), (.454,.174,.110), (.509,.176,.103), (.551,.163,.090),
    (.568,.139,.054), (.600,.080,.058), (.616,.047,.044),
)


def legs_at(depth, sign):
    foot_forward = Vector((sign * sin(TOE_OUT), cos(TOE_OUT), 0))
    ankle = Vector((sign * ANKLE_X, 0, ANKLE_HEIGHT))
    shin_pitch = radians(5.5 + 28.5 * depth * (.88 + .12 * depth))
    # Start with the knees between hip and ankle, then track the planted toes.
    knee_offset = foot_forward * (SHIN * sin(shin_pitch)) - RIGHT * (sign * .018 * (1 - depth) ** 2)
    knee = ankle + knee_offset + Vector((0, 0, sqrt(SHIN ** 2 - knee_offset.length ** 2)))
    thigh_pitch = radians(-1.0 + 93.5 * depth * (1.11 - .11 * depth))
    lateral = knee.x - sign * HIP_X
    sagittal_thigh = sqrt(THIGH ** 2 - lateral ** 2)
    hip = Vector((sign * HIP_X, knee.y - sagittal_thigh * sin(thigh_pitch),
                  knee.z + sagittal_thigh * cos(thigh_pitch)))
    return hip, knee, ankle, foot_forward


def arm_at(shoulder, grip, spine, behind, sign):
    # Keep the elbows under and slightly behind the bar, with a closed grip.
    displacement = grip - shoulder
    distance = displacement.length
    line = displacement.normalized()
    bend_direction = behind * .72 - spine * .82 + RIGHT * (sign * .16)
    bend = (bend_direction - line * bend_direction.dot(line)).normalized()
    forearm_to_grip = FOREARM + PALM_REACH
    along = (UPPER_ARM ** 2 - forearm_to_grip ** 2 + distance ** 2) / (2 * distance)
    elbow = shoulder + line * along + bend * sqrt(UPPER_ARM ** 2 - along ** 2)
    palm_direction = (grip - elbow).normalized()
    return elbow, grip - palm_direction * PALM_REACH, palm_direction


def pose_at(seconds):
    lower, hold, stand, reset = (PHASES[key]["start"] for key in ("lower", "hold", "stand", "reset"))
    depth = eased_phase(seconds, lower, hold, stand, reset)
    right, left = (legs_at(depth, sign) for sign in (1, -1))
    pelvis = (right[0] + left[0]) * .5
    # The upper traps support the bar as the hips move back beneath it.
    # Solve the torso pitch so the bar's projection stays over both midfeet.
    tilt = asin((MIDFOOT_Y - pelvis.y) / hypot(BAR_AXIAL, BAR_DEPTH)) + atan2(BAR_DEPTH, BAR_AXIAL)
    spine = Vector((0, sin(tilt), cos(tilt)))
    behind = Vector((0, -cos(tilt), sin(tilt)))
    chest = pelvis + spine * .54
    neck = chest + spine * .044
    head = neck + spine * .125
    bar = pelvis + spine * BAR_AXIAL + behind * BAR_DEPTH
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
    }

    for (side, sign), leg in zip((("R", 1), ("L", -1)), (right, left), strict=True):
        hip, knee, ankle, foot_forward = leg
        shoulder = chest + RIGHT * (sign * .181) + behind * .010
        grip = bar + RIGHT * (sign * GRIP_X)
        elbow, wrist, palm_direction = arm_at(shoulder, grip, spine, behind, sign)
        if side == "R":
            shaft_pitch = Vector((0, -palm_direction.z, palm_direction.y)).normalized()
            bones[BAR] = bar, bar + shaft_pitch * .1, "Spine"
        shoe = Vector((ankle.x, ankle.y, .026)) + foot_forward * .048
        toe = shoe + foot_forward * .121 + Vector((0, 0, .008))
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, grip, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + foot_forward * .066, None),
        })
    return bones


def build_trap_shirt(surface, profile, **options):
    first = len(surface.points)
    openings = build_shirt(surface, profile, **options)
    frame = surface.basis("Spine")
    inverse = frame.inverted()
    # Shape the two posterior shoulders under the shaft while leaving room
    # at the midline and collar. These vertices move with the torso.
    for index in range(first, len(surface.points)):
        local = inverse @ surface.points[index]
        if abs(local.y - .551) > .0001 or local.z < .030:
            continue
        x = abs(local.x)
        inset = smoothstep((x - .062) / .028)
        outside = 1 - smoothstep((x - .148) / .015)
        contact = inset * outside
        local.y += (.5595 - local.y) * contact
        local.z += (BAR_DEPTH - local.z) * contact
        surface.points[index] = frame @ local
    return openings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/high-bar-back-squat.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(lambda _: pose_at(1.38), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    hands = partial(wrapped_hand, grip_x=GRIP_X, wrist_bar_blend=.46)
    model_avatar(rig, hands=hands, shoes=flat_standing_footwear, connected_hands=True,
                 extras=partial(add_barbell, plate_radius=.174), rounded_elbows=True, rounded_knees=True,
                 ankle_cuffs=True, shoulder_smoothing=False, shirt_builder=build_trap_shirt,
                 shirt_profile=TRAP_SHIRT, shirt_options={"shoulder_starts": {"R": 17, "L": 8}},
                 hip_blend=(.005, .235), knee_blend=(.095, .162), leg_profile=GOBLET_LEGS, ring_color=squat_ring_color,
                 sleeve_trim={"R": "seam", "L": "seam"},
                 arm_profile=((.036,.052,.049), (.074,.055,.052), *ARM[1:]))
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip=CLIP, fps=FPS, duration=DURATION, markers=markers)
    bpy.context.scene.render.resolution_y = bpy.context.scene.render.resolution_x
    camera("Front · centered", (0, 3.80, 1.36), (0, .045, .92), 2.16)
    bpy.context.scene.camera = camera("Side · slightly forward", (3.60, 1.42, 1.16), (0, .045, .92), 2.16)
    camera("Three-quarter · right", (2.68, -2.72, 1.55), (0, .045, .92), 2.16)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
