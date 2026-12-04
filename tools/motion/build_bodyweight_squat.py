#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log bodyweight squat."""

import argparse
from math import cos, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_pushup import (
    RIGHT, ROOT, animate, blend_amount, camera, export_glb, make_rig, relaxed_hand, rgb, standing_footwear,
)
from pushup_avatar import flat_standing_footwear, lit_color, model_avatar, smoothstep


MOTION_ID = "oedb-1312"
CLIP = "Bodyweight squat · controlled descent and return"
DURATION = 5.0
SHIN_LENGTH = .365
THIGH_LENGTH = .395
HIP_HALF_WIDTH = .105
ANKLE_HALF_WIDTH = .143
TOE_OUT = radians(12)
PHASES = {
    "setup": {"start": 0.0, "cue": "Set your feet a little wider than your hips and keep the whole foot down."},
    "lower": {"start": .45, "cue": "Sit down and back, letting your knees follow your toes."},
    "bottom": {"start": 2.25, "cue": "Pause at a depth you can control while keeping both feet flat."},
    "stand": {"start": 2.65, "cue": "Press through both feet and let your hips and chest rise together."},
    "reset": {"start": 4.4, "cue": "Finish upright and settle before the next rep."},
}

SQUAT_PALETTE = {
    "fabric": ("1a4050", "3d8290", "8cb8ad"),
    "trousers": ("222839", "444f65", "69768a"),
    "seam": ("223643", "4e6d79", "8aabb0"),
    "skin": ("985f54", "ce8970", "f5b48e"),
    "hair": ("182233", "36445a", "60738a"),
    "sole": ("718392", "b8bdb5", "e9e9d8"),
}
BAKED_LIGHTS = tuple((Vector(direction).normalized(), energy) for direction, energy in (
    ((.66, .52, .56), .58), ((-.66, .74, .25), .31), ((.12, -.77, .60), .28),
))


def blend_color(a, b, amount):
    return tuple(first + (second - first) * amount for first, second in zip(a, b, strict=True))


def squat_ring_color(palette, basis, angle, width, depth, bind):
    if palette not in SQUAT_PALETTE:
        return lit_color(palette, angle)
    # Bake directional shading into the existing color attribute. The ellipse's
    # outward normal uses reciprocal radii, scaled here to avoid division.
    radial = Vector((depth * cos(angle), 0, width * sin(angle)))
    normal = (basis.to_3x3() @ radial).normalized()
    shade = .22 + sum(max(0, normal.dot(light)) * energy for light, energy in BAKED_LIGHTS)
    shadow, midtone, highlight = map(rgb, SQUAT_PALETTE[palette])
    color = blend_color(shadow, midtone, smoothstep(shade / .58))
    color = blend_color(color, highlight, .81 * smoothstep((shade - .50) / .40))
    if palette == "trousers":
        # A subdued seam on the outside of each leg helps follow the knee bend.
        leg = next((name for name, _ in bind if name.startswith(("Thigh.", "Shin."))), None)
        if leg:
            outward = normal.x if leg.endswith(".R") else -normal.x
            stitch = .52 * smoothstep((outward - .88) / .12)
            color = blend_color(color, rgb("91a6b0"), stitch)
    return color


def depth_at(seconds):
    lower, bottom, stand, reset = (PHASES[phase]["start"] for phase in ("lower", "bottom", "stand", "reset"))
    if seconds <= lower or seconds >= reset:
        return 0
    if seconds < bottom:
        return blend_amount((seconds - lower) / (bottom - lower))
    if seconds < stand:
        return 1
    return 1 - blend_amount((seconds - stand) / (reset - stand))


def axis(angle, lateral=0):
    tilt = radians(angle)
    return Vector((lateral, sin(tilt), cos(tilt))).normalized()


def leg_geometry(depth, sign):
    # Each shin bends in the plane of the entire planted foot. Compute the hip
    # with the actual remaining sagittal length after the thigh's lateral offset.
    foot_forward = Vector((sign * sin(TOE_OUT), cos(TOE_OUT), 0))
    ankle = Vector((sign * ANKLE_HALF_WIDTH, 0, .107))
    shin_pitch = radians(3.2 + 23.8 * depth * (.82 + .18 * depth))
    knee = ankle + foot_forward * (SHIN_LENGTH * sin(shin_pitch))
    knee.z += SHIN_LENGTH * cos(shin_pitch)
    thigh_pitch = radians(3.1 + 72.9 * depth * (1.12 - .12 * depth))
    lateral = knee.x - sign * HIP_HALF_WIDTH
    sagittal = sqrt(THIGH_LENGTH ** 2 - lateral ** 2)
    hip = Vector((
        sign * HIP_HALF_WIDTH,
        knee.y - sagittal * sin(thigh_pitch),
        knee.z + sagittal * cos(thigh_pitch),
    ))
    return hip, knee, ankle, foot_forward


def pose_at(seconds):
    depth = depth_at(seconds)
    legs = {side: leg_geometry(depth, sign) for side, sign in (("R", 1), ("L", -1))}
    pelvis = (legs["R"][0] + legs["L"][0]) * .5
    spine = axis(2.5 + 29.5 * depth)
    chest = pelvis + spine * .54
    neck = chest + spine * .035
    head = neck + spine * .125
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
    }

    reach = depth * (1.10 - .10 * depth)
    for side, sign in (("R", 1), ("L", -1)):
        hip, knee, ankle, foot_forward = legs[side]
        sole_center = Vector((ankle.x, ankle.y, .026)) + foot_forward * .048
        toe = sole_center + foot_forward * .121 + Vector((0, 0, .008))
        shoulder = chest + RIGHT * (sign * .181)
        upper = axis(177 - 60 * reach, sign * (.17 - .10 * reach))
        lower = axis(171 - 89 * reach, -sign * (.10 - .05 * reach))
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
            f"Toe contact.{side}": (sole_center, sole_center + foot_forward * .066, None),
        })
    return bones


def flatten_sole(vertices):
    # Flatten the lower sole across both heel and forefoot.
    for vertex in vertices:
        if vertex.z < .008:
            vertex.z = 0


def flat_footwear(model, side):
    standing_footwear(model, side)
    flatten_sole(model.vertices[index] for index in model.groups[f"Toe contact.{side}"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/bodyweight-squat.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    model_avatar(rig, hands=relaxed_hand, shoes=flat_standing_footwear, sleeve_trim={"R": "seam", "L": "seam"},
                 rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, ring_color=squat_ring_color)
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip=CLIP, markers=markers, duration=DURATION)
    camera("Front · standing", (0, 3.10, .875), (0, .12, .875), 2.02)
    bpy.context.scene.camera = camera("Side · right", (3, .19, .875), (0, .19, .875), 2.02)
    camera("Three-quarter · right", (2.37, 2.18, 1.21), (0, .12, .875), 2.02)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
