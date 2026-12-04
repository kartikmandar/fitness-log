#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log short-range low band row."""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_pushup import (
    RIGHT, ROOT, add_box_prop, animate, camera, export_glb, make_rig, repetition_progress, rgb,
)
from pushup_avatar import flat_standing_footwear, model_avatar


MOTION_ID = "low-band-row"
ANCHOR = "Fixed band anchor"
ANCHOR_DEPTH, ANCHOR_HEIGHT = .930, 1.046
GRIP_CENTER = Vector((0, .063, 0))
ROLLS = {"Palm.R": -pi / 2, "Palm.L": pi / 2}
PHASES = {
    "setup": {"start": 0.0, "cue": "Face a secure waist-height anchor. Stand tall with both feet planted."},
    "pull": {"start": 0.4, "cue": "Pull both ends evenly and keep your elbows close to your sides."},
    "stop": {"start": 1.9, "cue": "Stop at the torso line."},
    "return": {"start": 2.3, "cue": "Let the band shorten slowly as your hands travel forward."},
    "reset": {"start": 3.6, "cue": "Keep light tension in the band."},
}


def body_axis(degrees):
    angle = radians(degrees)
    return Vector((0, sin(angle), cos(angle)))


def pose_at(seconds):
    pulled = repetition_progress(seconds)
    ankle_center = Vector((0, 0, .107))
    knee_center = ankle_center + body_axis(3.2) * .365
    pelvis = knee_center + body_axis(-3.1) * .395
    spine = body_axis(.65)
    chest = pelvis + spine * .54
    neck = chest + spine * .035
    head = neck + spine * .125
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
    }

    upper_angle = radians(39 * (1 - pulled))
    for side, sign in (("R", 1), ("L", -1)):
        offset = RIGHT * (sign * .112)
        ankle = ankle_center + offset
        knee = knee_center + offset
        hip = pelvis + offset
        shoe = offset + Vector((0, .048, .026))
        toe = shoe + Vector((0, .121, .008))
        # A small symmetric shoulder glide adds natural reach without raising the shoulders.
        shoulder = chest + RIGHT * (sign * .176) + Vector((0, .016 * (1 - pulled), 0))
        upper = Vector((sign * .044, sin(upper_angle), -cos(upper_angle))).normalized()
        elbow = shoulder + upper * .309
        lateral, vertical = -sign * .007, 1.064 - elbow.z
        wrist = elbow + Vector((lateral, sqrt(.27 ** 2 - vertical ** 2 - lateral ** 2), vertical))
        palm = wrist + (wrist - elbow).normalized() * .106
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


def closed_grip(surface, side, wrist):
    hand = f"Palm.{side}"
    sign = 1 if side == "R" else -1
    basis = surface.basis(hand)
    profile = ((.016,.025,.022),(.038,.033,.026),(.066,.035,.027),(.084,.029,.024),(.095,.012,.014))
    rings = [surface.ring(basis, *shape, "skin", ((hand, 1),)) for shape in profile]
    surface.patch(wrist, rings[0])
    for first, last in zip(rings, rings[1:]):
        surface.bridge(first, last)
    surface.faces.append(tuple(rings[-1]))
    for offset, reach, height in ((-.019,.077,.010),(-.006,.082,.011),(.008,.079,.010),(.020,.072,.009)):
        surface.oval(hand, (sign*.024, reach, offset), (.011,.017,height), "skin", sides=10)
    surface.oval(hand, (-sign*.026,.057,-.007), (.016,.029,.016), "skin", sides=10)


def add_band_strip(surface, anchor, grip_joint, grip_local, *, half_thickness=.0025):
    palette = tuple(rgb(color) for color in ("cf6e35", "b1592e", "ed8c46", "ef9950"))
    grip = surface.basis(grip_joint) @ grip_local
    along = (grip - anchor).normalized()
    across = (RIGHT - along * RIGHT.dot(along)).normalized() * .009
    up = across.normalized().cross(along).normalized() * half_thickness
    rings = []
    for joint, point in (("Pelvis", anchor), (grip_joint, grip)):
        matrix = surface.basis(joint)
        inverse = matrix.inverted()
        corners = ((-1,-1), (1,-1), (1,1), (-1,1))
        rings.append([surface.point(matrix, inverse @ (point + dx * across + dz * up), ((joint, 1),), color)
                      for (dx, dz), color in zip(corners, palette, strict=True)])
    # Skinning stretches the actual mesh between the anchor and grip.
    surface.bridge(*rings)
    surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))


def add_bands(model):
    for side, sign in (("R", 1), ("L", -1)):
        anchor = Vector((sign * .023, ANCHOR_DEPTH, ANCHOR_HEIGHT))
        add_band_strip(model, anchor, f"Palm.{side}", GRIP_CENTER)


def add_anchor(material):
    tones = ("47635b", "668779", "9fb8a5")
    boxes = (
        ((-.148, .880, 0), (.148, 1.151, .029), tones),
        ((-.028, .951, .029), (.028, 1.024, 1.079), tones),
        ((-.047, .930, 1.025), (.047, .964, 1.067), ("354943", "52786c", "a3b6a9")),
        ((-.105, .920, .029), (-.079, .950, .043), ("405c52", "557065", "a3b6a9")),
        ((.079, .920, .029), (.105, .950, .043), ("405c52", "557065", "a3b6a9")),
    )
    add_box_prop(ANCHOR, material, boxes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{MOTION_ID}.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    character = model_avatar(rig, shoes=flat_standing_footwear, hands=closed_grip, extras=add_bands,
                             connected_hands=True, rounded_elbows=True, rounded_knees=True,
                             ankle_cuffs=True, shoulder_smoothing=False)
    add_anchor(character.data.materials[0])
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Short-range low band row · controlled return", markers=markers, rolls=ROLLS)
    camera("Front · standing", (0, 3.10, .91), (0, 0, .91), 2.05)
    bpy.context.scene.camera = camera("Side · right", (3, .46, .91), (0, .46, .91), 2.05)
    camera("Three-quarter · right", (2.37, 2.28, 1.28), (0, .40, .93), 2.10)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
