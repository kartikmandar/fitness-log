#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log barbell Romanian deadlift."""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_pushup import (
    RIGHT, ROOT, animate, camera, export_glb, make_rig, repetition_progress, rgb,
)
from pushup_avatar import ARM, CUFFED_LEG, flat_standing_footwear, lit_color, model_avatar, smoothstep, weights


MOTION_ID = "oedb-1700"
CLIP = "Barbell Romanian deadlift · controlled hip hinge"
BAR = "Barbell"
SHAFT_RADIUS = .014
GRIP_X = .208
PALM_REACH = .056
SHOULDER_X = .194
ARM_REACH = .57855
# Fit the trouser profile along the bar path while preserving the original
# ankle cuff and the authored motion of both legs.
RDL_LEG = tuple((axial, width, depth + .006 * smoothstep((.69 - axial) / .16))
                for axial, width, depth in CUFFED_LEG)
PHASES = {
    "setup": {"start": 0.0, "cue": "Stand with the bar at your thighs. Plant both feet and soften your knees."},
    "hinge": {"start": .4, "cue": "Send your hips back. Let the bar travel close to your legs."},
    "bottom": {"start": 1.9, "cue": "Pause at the depth where you can keep your back steady."},
    "return": {"start": 2.3, "cue": "Bring your hips forward and stand tall. Keep your arms long."},
    "reset": {"start": 3.6, "cue": "Finish upright with the bar close to your thighs."},
}


def axis(angle):
    return Vector((0, sin(radians(angle)), cos(radians(angle))))


def anterior_leg_at(height, ankle, knee, hip):
    if height >= knee.z:
        fraction = min(1, (height - knee.z) / (hip.z - knee.z))
        return knee.y + (hip.y - knee.y) * fraction + .049 + .039 * fraction
    fraction = min(1, (knee.z - height) / (knee.z - ankle.z))
    return knee.y + (ankle.y - knee.y) * fraction + .049 - .020 * fraction


def bar_center(shoulder, ankle, knee, hip):
    # Find the point where long arms and the anterior leg clearance agree.
    # The arm radius fixes bar height while the front of the leg fixes depth.
    reach = ARM_REACH + PALM_REACH
    depth = .095
    for _ in range(12):
        rise = sqrt(reach ** 2 - (GRIP_X - SHOULDER_X) ** 2 - (shoulder.y - depth) ** 2)
        height = shoulder.z - rise
        depth = anterior_leg_at(height, ankle, knee, hip) + SHAFT_RADIUS + .011
    return Vector((0, depth, height))


def pose_at(seconds):
    hinge = repetition_progress(seconds)
    ankle_center = Vector((0, 0, .107))
    shin_angle = 5.5 - 14 * hinge
    knee_center = ankle_center + axis(shin_angle) * .365
    pelvis = knee_center + axis(shin_angle - 10 - 4.5 * hinge) * .395
    spine = axis(2 + 67 * hinge)
    chest = pelvis + spine * .54
    neck = chest + spine * .035
    head = neck + spine * .125
    bar = bar_center(chest, ankle_center, knee_center, pelvis)
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
        BAR: (bar, bar + Vector((0, .1, 0)), None),
    }

    for side, sign in (("R", 1), ("L", -1)):
        foot_offset = RIGHT * (sign * .100)
        ankle = ankle_center + foot_offset
        knee = knee_center + foot_offset
        hip = pelvis + foot_offset
        shoe = foot_offset + Vector((0, .048, .026))
        toe = shoe + Vector((0, .121, .008))
        shoulder = chest + RIGHT * (sign * SHOULDER_X)
        grip = bar + RIGHT * (sign * GRIP_X)
        arm_axis = (grip - shoulder).normalized()
        wrist = grip - arm_axis * PALM_REACH
        distance = (wrist - shoulder).length
        along = (.309 ** 2 - .270 ** 2 + distance ** 2) / (2 * distance)
        # A small symmetric elbow offset keeps the arms long without hyperextension.
        outward = (RIGHT * sign - arm_axis * (sign * arm_axis.x)).normalized()
        elbow = shoulder + arm_axis * along + outward * sqrt(.309 ** 2 - along ** 2)
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, grip, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + Vector((0, .066, 0)), None),
        })
    return bones


def wrapped_hand(surface, side, wrist, *, grip_x=GRIP_X, wrist_bar_blend=.37,
                 shaft_joint=BAR, shaft_radius=SHAFT_RADIUS):
    joint = f"Palm.{side}"
    sign = 1 if side == "R" else -1
    bar_basis = surface.basis(shaft_joint)
    grip_x *= sign
    grip = ((shaft_joint, 1),)
    hand_basis = surface.basis(joint)

    def bar_ring(height, width, depth, forward):
        return [surface.point(bar_basis,
                              (grip_x + width * cos(angle), forward + depth * sin(angle), height),
                              grip, lit_color("skin", angle))
                for angle in (index * pi / 8 for index in range(16))]

    # The closed hand follows the rigid shaft. Blend into the rotating
    # forearm through the wrist and the upper palm.
    wrist_ring = surface.ring(hand_basis, .018, .025, .023, "skin", weights(joint, shaft_joint, wrist_bar_blend))
    heel = bar_ring(.026, .035, .022, .004)
    palm = bar_ring(shaft_radius + .0022, .034, .020, .001)
    surface.patch(wrist, wrist_ring)
    surface.patch(wrist_ring, heel)
    surface.bridge(heel, palm)
    surface.faces.append(tuple(palm))

    def wrap(center, width, start, end, depth, sections):
        rings = []
        for step in range(sections + 1):
            fraction = step / sections
            angle = radians(start + (end - start) * fraction)
            taper = 1 - .50 * max(0, (fraction - .75) / .25) ** 2
            ring = []
            for corner in range(8):
                around = corner * pi / 4
                radius = shaft_radius + .00060 + depth * taper * (1 + sin(around))
                point = (grip_x + center + width * taper * cos(around),
                         radius * sin(angle), radius * cos(angle))
                ring.append(surface.point(bar_basis, point, grip, lit_color("skin", angle + around * .24)))
            rings.append(ring)
        for first, last in zip(rings, rings[1:]):
            surface.bridge(first, last)
        surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))

    for offset, width, finish in ((-.024,.007,207),(-.008,.0078,215),(.008,.0075,211),(.024,.0067,195)):
        wrap(sign * offset, width, -37, finish, .0057, 24)
    wrap(-sign * .035, .009, 27, -135, .0078, 17)


def add_barbell(surface, *, plate_radius=.189):
    matrix = surface.basis(BAR)
    bind = ((BAR, 1),)
    shades = {
        "shaft": ("565e6d", "778592", "a6b0bd", "d0d7dc"),
        "collar": ("333c49", "556775", "748b98", "91a6b3"),
        "plate": ("233540", "314b56", "476874", "628292"),
        "rim": ("193039", "284752", "426270", "587887"),
        "hub": ("7e3c2c", "a65437", "d77b51", "eda778"),
    }

    def cylinder(x1, x2, radius, palette):
        colors = tuple(map(rgb, shades[palette]))
        rings = []
        for axial in (x1, x2):
            ring = []
            for index in range(24):
                angle = index * pi / 12
                shade = sum(cos(angle) > threshold for threshold in (-.4, .05, .6))
                ring.append(surface.point(matrix, (axial, radius * sin(angle), radius * cos(angle)),
                                          bind, colors[shade]))
            rings.append(ring)
        surface.bridge(*rings)
        surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))


    cylinder(-.915, .915, SHAFT_RADIUS, "shaft")
    for side in (-1, 1):
        for near, far, radius, palette in (
            (.650,.690,.033,"collar"), (.690,.855,.025,"shaft"),
            (.714,.760,plate_radius - .005,"plate"), (.716,.755,plate_radius,"rim"),
            (.709,.765,.050,"hub"), (.770,.795,.033,"collar"),
        ):
            start, end = sorted((side * near, side * far))
            cylinder(start, end, radius, palette)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/barbell-romanian-deadlift.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    midpoint = (PHASES["hinge"]["start"] + PHASES["bottom"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(midpoint), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    model_avatar(rig, hands=wrapped_hand, shoes=flat_standing_footwear, extras=add_barbell,
                 connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                 shoulder_smoothing=False, shirt_options={"shoulder_starts": {"R": 17, "L": 8}},
                 sleeve_trim={"R": "fabric", "L": "fabric"}, leg_profile=RDL_LEG,
                 arm_profile=((.036,.052,.049), (.074,.055,.052), *ARM[1:]))
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip=CLIP, markers=markers)
    camera("Front · standing", (0, 3.2, .92), (0, 0, .92), 2.15)
    bpy.context.scene.camera = camera("Side · right and forward", (3, 1.10, .93), (0, 0, .93), 2.15)
    camera("Three-quarter · right", (2.37, 2.20, 1.28), (0, .03, .92), 2.15)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
