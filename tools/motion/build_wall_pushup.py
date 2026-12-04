#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log shallow wall push-up."""

import argparse
from math import cos, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_pushup import (
    RIGHT, ROOT, add_box_prop, animate, camera, export_glb, make_rig, repetition_progress,
    standing_footwear,
)
from pushup_avatar import model_avatar


MOTION_ID = "shallow-wall-push-up"
WALL_NAME = "Wall contact surface"
WALL_FACE = .595
PALM_DEPTH = .019
SOLE_CENTER_HEIGHT = .023
PHASES = {
    "setup": {
        "start": 0.0, "cue": "Stand close to a solid wall. Place both palms flat just below shoulder height."
    },
    "lower": {
        "start": 0.4, "cue": "Bend your elbows slightly, pointing them down and out. Keep both heels down."
    },
    "bottom": {
        "start": 1.9, "cue": "Pause after a small lean. Keep your shoulders, hips and legs in line."
    },
    "press": {
        "start": 2.3, "cue": "Press evenly through both hands. Move away from the wall as one unit."
    },
    "reset": {
        "start": 3.6, "cue": "Keep your palms on the wall as you return to the start."
    },
}


def standing_axis(pitch):
    angle = radians(pitch)
    return Vector((0, sin(angle), cos(angle)))


def elbow_at(shoulder, wrist, side):
    # Keep both palms planted. Solve each elbow in its own down-and-out bend plane.
    direction = (wrist - shoulder).normalized()
    span = (wrist - shoulder).length
    upper, forearm = .309, .270
    assert abs(upper - forearm) < span < upper + forearm
    reach = (upper ** 2 - forearm ** 2 + span ** 2) / (2 * span)
    hint = Vector((side * .52, 0, -.85))
    bend = (hint - direction * hint.dot(direction)).normalized()
    return shoulder + direction * reach + bend * sqrt(upper ** 2 - reach ** 2)


def pose_at(seconds):
    pitch = .30 + 3.05 * repetition_progress(seconds)
    axis = standing_axis(pitch)
    ankle_center = Vector((0, 0, .107))
    knee_center = ankle_center + standing_axis(pitch + 1) * .365
    pelvis = knee_center + standing_axis(pitch - 1) * .395
    chest = pelvis + axis * .54
    neck = chest + axis * .035
    head = neck + axis * .125
    bones = {
        "Pelvis": (pelvis, pelvis + axis * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + axis * .185, "Neck"),
    }

    for side, sign in (("R", 1), ("L", -1)):
        offset = RIGHT * (sign * .123)
        ankle, knee, hip = ankle_center + offset, knee_center + offset, pelvis + offset
        shoe = offset + Vector((0, .048, SOLE_CENTER_HEIGHT))
        shoulder = chest + RIGHT * (sign * .176)
        wrist = Vector((sign * .230, WALL_FACE - PALM_DEPTH, 1.328))
        palm = wrist + Vector((sign * sin(radians(6)), 0, cos(radians(6)))) * .106
        elbow = elbow_at(shoulder, wrist, sign)
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, ankle + Vector((0, .142, 0)), f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + Vector((0, .066, 0)), None),
        })
    return bones


def planted_hand(surface, side, wrist):
    hand = f"Palm.{side}"
    sign = 1 if side == "R" else -1
    first = len(surface.points)
    basis = surface.basis(hand)
    profile = ((-.020,.023,.015),(.002,.026,.021),(.025,.034,.024),(.052,.039,.024),
               (.070,.037,.021),(.085,.028,.015))
    palm = [surface.ring(basis, *shape, "skin", ((hand, 1),)) for shape in profile]
    surface.patch(wrist, palm[0])
    for lower, upper in zip(palm, palm[1:]):
        surface.bridge(lower, upper)
    surface.faces.append(tuple(palm[-1]))
    for across, length, radius in ((-.026,.145,.010), (-.009,.155,.010), (.009,.147,.009), (.026,.132,.008)):
        surface.loft(hand, [(.063,radius,.011),(.097,radius,.013),(.113,radius*.92,.012),(length-.010,radius*.80,.009),
                            (length,radius*.46,.007)], "skin", center_x=sign * across, center_z=-.009, sides=10)
    surface.oval(hand, (-sign*.038,.041,-.005), (.015,.038,.015), "skin", sides=12)

    # Shape the loaded palm and the finger pads against the same plane. The
    # wrist, back of the hand and spaces between digits keep their contour.
    # Keep a 40 µm margin for the baked rotations between exported frames.
    flatten_contact(surface, first, hand, -PALM_DEPTH + .00004)


def planted_footwear(surface, side):
    first = len(surface.points)
    standing_footwear(surface, side)
    flatten_contact(surface, first, f"Toe contact.{side}", -SOLE_CENTER_HEIGHT)


def flatten_contact(surface, first, joint, contact_height):
    matrix = surface.basis(joint)
    inverse = matrix.inverted()
    for vertex in range(first, len(surface.points)):
        point = inverse @ surface.points[vertex]
        if point.z < contact_height:
            point.z = contact_height
            surface.points[vertex] = matrix @ point


def add_wall(material):
    boxes = (
        ((-.41, WALL_FACE, 0), (.41, WALL_FACE + .065, 1.518), ("a8c0b9", "8ca79f", "cedcd6")),
        ((-.41, WALL_FACE - .006, 0), (.41, WALL_FACE, .061), ("829b91", "728b82", "a6bbb4")),
    )
    add_box_prop(WALL_NAME, material, boxes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{MOTION_ID}.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    character = model_avatar(rig, shoes=planted_footwear, hands=planted_hand, connected_hands=True,
                             sleeve_trim={"R": "fabric", "L": "fabric"},
                             rounded_elbows=True, rounded_knees=True, ankle_cuffs=True)
    add_wall(character.data.materials[0])
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Shallow wall push-up · controlled press", markers=markers)
    camera("Rear · elevated", (0, -3, 1.86), (0, .23, .92), 2.05)
    bpy.context.scene.camera = camera("Side · right", (3, .26, .92), (0, .26, .92), 2.05)
    camera("Three-quarter · right rear", (2.37, -2.29, 1.25), (0, .22, .94), 2.05)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
