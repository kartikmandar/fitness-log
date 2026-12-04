#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original standing band terminal knee extension."""

import argparse
from itertools import pairwise
from math import cos, radians, sin, sqrt
from pathlib import Path

import bpy
from build_bodyweight_squat import pose_at as squat_bind_pose
from build_bodyweight_squat import squat_ring_color
from build_pushup import (
    RIGHT,
    add_box_prop,
    animate,
    blend_amount,
    bone_frame,
    camera,
    export_glb,
    make_rig,
    relaxed_hand,
    rgb,
)
from mathutils import Vector
from pushup_avatar import Surface, flat_standing_footwear, model_avatar

MOTION_ID = "oedb-2494"
CLIP = "Band terminal knee extension · right-side example"
DURATION = 5.0
AUTHOR_FPS = 20
REFERENCE = "https://sportsrehab.ucsf.edu/sites/g/files/tkssra10961/files/doc/Knee_Strengthening_Protocol_Nov2025.pdf#page=1"
PHASES = {
    "setup": {"start": 0.0, "cue": "Face a fixed knee-height anchor. Place the band behind your thigh just above the knee, and keep the working foot forward and flat."},
    "straighten": {"start": .55, "cue": "Press your heel down and smoothly straighten the working knee against the band."},
    "hold": {"start": 1.95, "cue": "Stop when the leg is straight. Keep your hips level and your torso upright."},
    "return": {"start": 2.45, "cue": "Let the knee bend slightly forward under control. Keep the whole foot on the floor."},
    "reset": {"start": 4.2, "cue": "Keep the band under light tension as you return to the start."},
}
ANCHOR = Vector((.209, .774, .516))
ANCHOR_NODE = "Fixed knee-height band anchor"
BAND_NODE = "Elastic knee band"
THIGH = .395
SHIN = .365
UP = Vector((0, 0, 1))
FORWARD = Vector((0, 1, 0))


def knee_in_forward_plane(hip, ankle):
    axis = ankle - hip
    distance = axis.length
    direction = axis / distance
    along = (THIGH ** 2 + distance ** 2 - SHIN ** 2) / (2 * distance)
    forward = (FORWARD - direction * direction.dot(FORWARD)).normalized()
    return hip + direction * along + forward * sqrt(max(THIGH ** 2 - along ** 2, 0))


def extension_at(seconds):
    straighten, hold, release, reset = (PHASES[phase]["start"] for phase in ("straighten", "hold", "return", "reset"))
    if seconds < hold:
        return blend_amount(max(0, (seconds - straighten) / (hold - straighten)))
    if seconds < release:
        return 1
    return 1 - blend_amount(min(1, (seconds - release) / (reset - release)))


def pose_at(seconds):
    extension = extension_at(seconds)
    working_angle = radians(18.5 - 16.5 * extension)
    reach = sqrt(THIGH ** 2 + SHIN ** 2 + 2 * THIGH * SHIN * cos(working_angle))
    pelvis_depth = .012 - .020 * extension
    ankle_height = .107
    ankles = {"R": Vector((.105, .100, ankle_height)), "L": Vector((-.105, -.095, ankle_height))}
    pelvis_height = ankle_height + sqrt(reach ** 2 - (ankles["R"].y - pelvis_depth) ** 2)
    pelvis = Vector((0, pelvis_depth, pelvis_height))
    chest = pelvis + UP * .54
    neck = chest + UP * .035
    head = neck + UP * .125
    bones = {
        "Pelvis": (pelvis, pelvis + UP * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + UP * .185, "Neck"),
    }
    for side, sign in (("R", 1), ("L", -1)):
        ankle = ankles[side]
        hip = pelvis + RIGHT * (sign * .105)
        knee = knee_in_forward_plane(hip, ankle)
        sole_center = Vector((ankle.x, ankle.y, .026)) + FORWARD * .048
        toe = sole_center + FORWARD * .121 + UP * .008
        shoulder = chest + RIGHT * (sign * .181)
        upper = Vector((sign * .105, -.050, -1)).normalized()
        lower = Vector((-sign * .064, .092, -1)).normalized()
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
            f"Toe contact.{side}": (sole_center, sole_center + FORWARD * .066, None),
        })
    return bones


def add_band(rig):
    band = Surface(rig)
    thigh = "Thigh.R"
    planted_foot = "Toe contact.R"
    cuff_basis = band.basis(thigh)
    anchor_basis = band.basis(planted_foot)
    props_bind = bone_frame(*pose_at(0)[planted_foot][:2]).inverted()
    colors = tuple(rgb(color) for color in ("b4572c", "b4572c", "f9a35a", "e38142"))
    edges = ((-.014, 0), (.014, 0), (.014, .0028), (-.014, .0028))
    cuff = []
    for index in range(13):
        angle = radians(-173 + index * 166 / 12)
        cuff.append([band.point(cuff_basis, ((.052 + radial) * cos(angle), .334 + axial,
                                             (.050 + radial) * sin(angle)), ((thigh, 1),), color)
                     for (axial, radial), color in zip(edges, colors, strict=True)])
    for first, last in pairwise(cuff):
        band.bridge(first, last)
    for endpoint, sign in ((cuff[0], -1), (cuff[-1], 1)):
        anchor_end = [band.point(anchor_basis, props_bind @ (ANCHOR + Vector((sign * (.012 + radial), 0, -axial))),
                                 ((planted_foot, 1),), color)
                      for (axial, radial), color in zip(edges, colors, strict=True)]
        band.bridge(endpoint, anchor_end)
        band.faces.append(tuple(anchor_end))
    elastic = band.model()
    elastic.name = BAND_NODE
    elastic["variant_geometry"] = MOTION_ID


def add_anchor(material):
    metal = ("415954", "66857a", "9ebaaa")
    eye = ("354942", "748b80", "b9c9b9")
    add_box_prop(ANCHOR_NODE, material, (
        ((.127, .767, 0), (.289, .933, .026), metal),
        ((.184, .799, .026), (.231, .847, .715), metal),
        ((.186, .774, .496), (.232, .809, .536), eye),
        ((.145, .783, .026), (.163, .801, .035), eye),
        ((.254, .783, .026), (.272, .801, .035), eye),
        ((.145, .900, .026), (.163, .918, .035), eye),
        ((.254, .900, .026), (.272, .918, .035), eye),
    ))
    bpy.data.objects[ANCHOR_NODE]["variant_geometry"] = MOTION_ID


def stabilize_constant_curves(action):
    for curve in action.fcurves:
        levels = [point.co.y for point in curve.keyframe_points]
        if max(levels) - min(levels) > .000003:
            continue
        value = 0 if all(abs(level) < .000003 for level in levels) else levels[0]
        for point in curve.keyframe_points:
            point.co.y = value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Standalone GLB to pass to the shared-asset assembler")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(squat_bind_pose, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_reference"] = REFERENCE
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=relaxed_hand, shoes=flat_standing_footwear, sleeve_trim={"R": "seam", "L": "seam"},
                          rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, ring_color=squat_ring_color)
    add_band(rig)
    add_anchor(avatar.data.materials[0])
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip=CLIP, markers=markers, duration=DURATION, fps=AUTHOR_FPS)
    action = rig.animation_data.action
    action["motion_id"] = MOTION_ID
    action["coach"] = PHASES
    stabilize_constant_curves(action)
    target = (0, .34, .87)
    camera("TKE Front · standing", (-.14, 3.10, .87), target, 2.02)
    bpy.context.scene.camera = camera("TKE Side · right", (3, .34, .87), target, 2.02)
    camera("TKE Three-quarter · right", (2.37, 2.28, 1.18), target, 2.05)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
