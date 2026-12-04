#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log chair sit-to-stand."""

import argparse
from math import cos, radians, sin
from pathlib import Path

import bpy
from mathutils import Vector

from build_pushup import (
    PELVIS_PROFILE, RIGHT, ROOT, add_box_prop, animate, blend_amount, camera,
    export_glb, make_rig, relaxed_hand, sagittal_knee,
)
from pushup_avatar import CUFFED_LEG, flat_standing_footwear, model_avatar


MOTION_ID = "chair-sit-to-stand"
CHAIR = "Stable armless chair"
DURATION = 6.0
SEAT_TOP = .455
PHASES = {
    "setup": {"start": 0.0, "cue": "Sit near the front of a stable chair. Plant both feet."},
    "transfer": {"start": 0.35, "cue": "Lean forward from your hips to bring your weight over your feet."},
    "rise": {"start": 0.93, "cue": "Push through both feet and stand tall."},
    "stand": {"start": 1.82, "cue": "Stand tall with your knees relaxed."},
    "lower": {"start": 2.25, "cue": "Send your hips back and bend your knees to lower with control."},
    "reseat": {"start": 5.25, "cue": "Let the seat take your weight and settle."},
}
RESTORED = 5.72
# Leave more length for the inner part of the trousers to fold at the knee.
KNEE_RINGS = {.386: (.365, .047, .031), .420: (.441, .047, .031)}
CHAIR_LEGS = tuple(KNEE_RINGS.get(ring[0], ring) for ring in CUFFED_LEG)


def progress_at(seconds):
    transfer, rise, stand, lower, reseat = (PHASES[key]["start"]
                                            for key in ("transfer", "rise", "stand", "lower", "reseat"))
    if seconds <= transfer or seconds >= RESTORED:
        return 0, 0
    if seconds < rise:
        return blend_amount((seconds - transfer) / (rise - transfer)), 0
    if seconds < stand:
        return 1, blend_amount((seconds - rise) / (stand - rise))
    if seconds < lower:
        return 1, 1
    if seconds < reseat:
        return 1, 1 - blend_amount((seconds - lower) / (reseat - lower))
    return 1 - blend_amount((seconds - reseat) / (RESTORED - reseat)), 0


def tilt(degrees):
    angle = radians(degrees)
    return Vector((0, sin(angle), cos(angle)))


def arm_axis(degrees, lateral):
    angle = radians(degrees)
    return Vector((lateral, sin(angle), -cos(angle))).normalized()


def pose_at(seconds):
    transfer, rise = progress_at(seconds)
    seated_pitch = 7 + 31 * transfer
    pitch = seated_pitch + (1.1 - seated_pitch) * rise
    spine = tilt(pitch)
    # The lowest garment ring stays on the seat as the torso leans forward.
    # The hips lift from that surface and travel forward as the legs extend.
    support_height = SEAT_TOP + max(-y * spine.z + depth * spine.y for y, _, depth in PELVIS_PROFILE)
    forward = 1 - (1 - rise) ** 2.10
    pelvis = Vector((0, -.342 + .360 * forward, support_height + (.8655 - support_height) * rise))
    chest = pelvis + spine * .54
    neck = chest + spine * .035
    head = neck + spine * .125
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
    }

    reach = transfer * (1 - rise)
    for side, sign in (("R", 1), ("L", -1)):
        offset = RIGHT * (sign * .123)
        hip = pelvis + offset
        ankle = offset + Vector((0, 0, .107))
        knee = sagittal_knee(hip, ankle, bend=-1)
        shoe = offset + Vector((0, .048, .026))
        toe = shoe + Vector((0, .121, .008))
        shoulder = chest + RIGHT * (sign * .176)
        upper = arm_axis(15 + 24 * reach - 6 * rise, sign * .07)
        lower = arm_axis(56 + 29 * reach - 40 * rise, -sign * .10)
        elbow = shoulder + upper * .309
        wrist = elbow + lower * .27
        palm = wrist + lower * .106
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + Vector((0, .066, 0)), None),
        })
    return bones


def add_chair(material):
    leg_tones = ("47635b", "668779", "83a291")
    boxes = [
        ((-.276, -.716, SEAT_TOP - .044), (.276, -.250, SEAT_TOP), ("506960", "698478", "a6c1af")),
        ((-.259, -.764, .630), (.259, -.719, .895), ("557366", "6e897b", "a6c1af")),
    ]
    for x in (-.248, .201):
        boxes.append(((x, -.707, 0), (x + .047, -.656, SEAT_TOP - .044), leg_tones))
        boxes.append(((x, -.318, 0), (x + .047, -.266, SEAT_TOP - .044), leg_tones))
        boxes.append(((x, -.757, .408), (x + .047, -.689, .854), leg_tones))
    add_box_prop(CHAIR, material, boxes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{MOTION_ID}.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    # Fit the fabric midway between sitting and standing so both bends start
    # from a neutral garment shape while the motion still begins on the chair.
    rig = make_rig(lambda _: pose_at((PHASES["rise"]["start"] + PHASES["stand"]["start"]) / 2), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    character = model_avatar(rig, hands=relaxed_hand, shoes=flat_standing_footwear, sleeve_trim={"R": "seam", "L": "seam"},
                             rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, trouser_profile=PELVIS_PROFILE,
                             shoulder_smoothing=False, leg_profile=CHAIR_LEGS)
    add_chair(character.data.materials[0])
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Chair sit-to-stand · controlled return", markers=markers, duration=DURATION)
    camera("Front · standing", (0, 3.10, .897), (0, 0, .897), 2.00)
    bpy.context.scene.camera = camera("Side · right", (3, -.225, .897), (0, -.225, .897), 2.00)
    camera("Three-quarter · right", (2.37, 2.18, 1.21), (0, -.12, .897), 2.00)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
