#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log dumbbell goblet squat."""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_bodyweight_squat import (
    ANKLE_HALF_WIDTH, HIP_HALF_WIDTH, SHIN_LENGTH, THIGH_LENGTH, TOE_OUT, axis,
)
from build_pushup import RIGHT, ROOT, animate, blend_amount, camera, export_glb, make_rig
from pushup_avatar import ARM, CUFFED_LEG, flat_standing_footwear, lit_color, model_avatar


MOTION_ID = "oedb-203"
FILENAME = "dumbbell-goblet-squat.glb"
DURATION = 5.5
DUMBBELL = "Goblet dumbbell"
UP = Vector((0, 0, 1))
UPPER_ARM_LENGTH = .309
FOREARM_LENGTH = .270
HEAD_PROFILE = ((.052, .061), (.060, .075), (.105, .075), (.113, .061))
# Lengthen and narrow the section around the back of the knee so the
# fabric can fold around the deeper squat without a hard seam.
KNEE_RINGS = {.386: (.368, .047, .035), .420: (.444, .047, .036)}
GOBLET_LEGS = tuple(KNEE_RINGS.get(ring[0], ring) for ring in CUFFED_LEG)
PHASES = {
    "setup": {"start": 0.0, "cue": "Cup the top of one upright dumbbell and hold it close to your chest."},
    "lower": {"start": .45, "cue": "Bend at the hips and knees. Keep both feet planted and let your knees follow your toes."},
    "bottom": {"start": 2.40, "cue": "Pause at a depth you can control. Keep your elbows close and the weight steady."},
    "stand": {"start": 2.75, "cue": "Press through both feet so your hips and chest rise together."},
    "reset": {"start": 4.85, "cue": "Stand tall with the dumbbell still close before the next rep."},
}


def depth_at(seconds):
    lower, bottom, stand, reset = (PHASES[name]["start"] for name in ("lower", "bottom", "stand", "reset"))
    if seconds <= lower or seconds >= reset:
        return 0
    if seconds < bottom:
        return blend_amount((seconds - lower) / (bottom - lower))
    if seconds < stand:
        return 1
    return 1 - blend_amount((seconds - stand) / (reset - stand))


def leg_geometry(depth, sign):
    # Keep the entire shoe fixed. The shin tracks in the toe's plane rather
    # than in the global forward direction, including at the bottom.
    foot_forward = Vector((sign * sin(TOE_OUT), cos(TOE_OUT), 0))
    ankle = Vector((sign * ANKLE_HALF_WIDTH, 0, .107))
    shin_pitch = radians(3.2 + 28.8 * depth * (.82 + .18 * depth))
    knee = ankle + foot_forward * (SHIN_LENGTH * sin(shin_pitch))
    knee.z += SHIN_LENGTH * cos(shin_pitch)
    thigh_pitch = radians(3.1 + 87.9 * depth * (1.10 - .10 * depth))
    lateral = knee.x - sign * HIP_HALF_WIDTH
    sagittal = sqrt(THIGH_LENGTH ** 2 - lateral ** 2)
    hip = Vector((sign * HIP_HALF_WIDTH, knee.y - sagittal * sin(thigh_pitch), knee.z + sagittal * cos(thigh_pitch)))
    return hip, knee, ankle, foot_forward


def goblet_elbow(shoulder, wrist, sign):
    # Solve both segment lengths while keeping the point of the elbow down and
    # beside the rib cage. The wrists are defined by the shared load first.
    line = wrist - shoulder
    distance = line.length
    forward = line.normalized()
    hint = Vector((sign * .18, -.34, -1))
    direction = (hint - forward * hint.dot(forward)).normalized()
    along = (UPPER_ARM_LENGTH ** 2 - FOREARM_LENGTH ** 2 + distance ** 2) / (2 * distance)
    return shoulder + forward * along + direction * sqrt(UPPER_ARM_LENGTH ** 2 - along ** 2)


def pose_at(seconds):
    depth = depth_at(seconds)
    legs = {side: leg_geometry(depth, sign) for side, sign in (("R", 1), ("L", -1))}
    pelvis = (legs["R"][0] + legs["L"][0]) * .5
    spine = axis(2.5 + 24.5 * depth)
    chest = pelvis + spine * .54
    neck = chest + spine * .035
    head = neck + spine * .125
    load = chest + Vector((0, .183, -.074))
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
        DUMBBELL: (load, load + UP * .16, "Spine"),
    }
    for side, sign in (("R", 1), ("L", -1)):
        hip, knee, ankle, foot_forward = legs[side]
        sole_center = Vector((ankle.x, ankle.y, .026)) + foot_forward * .048
        toe = sole_center + foot_forward * .121 + Vector((0, 0, .008))
        shoulder = chest + RIGHT * (sign * .181)
        wrist = load + Vector((sign * .102, -.048, -.038))
        fingers = load + Vector((sign * .063, .021, .051))
        elbow = goblet_elbow(shoulder, wrist, sign)
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, fingers, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (sole_center, sole_center + foot_forward * .066, None),
        })
    return bones


def goblet_hand(surface, side, wrist):
    palm = f"Palm.{side}"
    sign = 1 if side == "R" else -1
    bind = ((palm, 1),)
    grip_basis = surface.basis(DUMBBELL)

    def grip_ring(height, center_x, foreaft, width, depth, sides=16):
        return [surface.point(grip_basis,
                              (sign * (center_x + width * cos(angle)), height, foreaft + depth * sin(angle)),
                              bind, lit_color("skin", angle))
                for angle in (2 * pi * step / sides for step in range(sides))]

    base = surface.ring(surface.basis(palm), .015, .024, .022, "skin", bind)
    cupped_palm = [base, grip_ring(.018, .078, .025, .029, .028),
                  grip_ring(.038, .064, .022, .029, .032),
                  grip_ring(.0515, .059, .019, .025, .032)]
    surface.patch(wrist, cupped_palm[0])
    surface.patch(cupped_palm[0], cupped_palm[1])
    for first, last in zip(cupped_palm[1:], cupped_palm[2:]):
        surface.bridge(first, last)
    surface.faces.append(tuple(cupped_palm[-1]))

    def digit(profile):
        rings = [grip_ring(height, x, foreaft, width, depth, sides=10)
                 for height, x, foreaft, width, depth in profile]
        for first, last in zip(rings, rings[1:]):
            surface.bridge(first, last)
        surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))

    # Spread the pads from the joined base of the palm toward the flat head.
    # The opposed thumb curves up and around the outside bevel.
    for foreaft, inset in ((-.027,.004),(-.009,0),(.009,-.002),(.027,.003)):
        digit(((.026,.073 + inset,.018 + .20 * foreaft,.009,.008),
               (.039,.062 + inset,.006 + .65 * foreaft,.011,.0085),
               (.048,.051 + inset,.002 + .92 * foreaft,.010,.008),
               (.0515,.046 + inset,foreaft,.0075,.0067)))
    digit(((.037,.078,.038,.011,.011),(.050,.076,.038,.012,.011),(.065,.067,.038,.009,.009),
           (.079,.065,.038,.008,.008),(.091,.065,.038,.006,.007)))


def goblet_details(model):
    model.loft(DUMBBELL, [(-.061, .016, .016), (-.044, .014, .014),
                          (.044, .014, .014), (.061, .016, .016)], "sole", sides=12)
    for sign in (-1, 1):
        head = sorted((height * sign, radius, radius) for height, radius in HEAD_PROFILE)
        model.loft(DUMBBELL, head, "accent", sides=6)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{FILENAME}")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    midpoint = (PHASES["lower"]["start"] + PHASES["bottom"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(midpoint), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    model_avatar(rig, shoes=flat_standing_footwear, hands=goblet_hand, extras=goblet_details,
                 connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                 shoulder_smoothing=False, shirt_options={"shoulder_starts": {"R": 17, "L": 8}},
                 sleeve_trim={"R": "fabric", "L": "fabric"}, leg_profile=GOBLET_LEGS,
                 arm_profile=((.036,.052,.049), (.074,.055,.052), *ARM[1:]))
    animate(rig, pose_at, clip="Dumbbell goblet squat · controlled descent and return", duration=DURATION,
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()])
    scene = bpy.context.scene
    scene.render.resolution_x = 960
    scene.render.resolution_y = 600
    camera("Front · standing", (0, 3.1, .875), (0, .14, .875), 3.12)
    scene.camera = camera("Side · right", (3.0, .14, .875), (0, .14, .875), 3.12)
    camera("Three-quarter · right", (2.37, 2.18, 1.21), (0, .14, .875), 3.12)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
