#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original single-foot Band-Assisted Pull-Up demo in Blender."""

import argparse
from math import cos, radians, sin
from pathlib import Path

import bpy
from mathutils import Vector

from build_pull_up import (
    BAR, BAR_CENTER, DURATION, FORWARD, RIGHT, ROOT, UP,
    add_shaft, add_station, eased_phase, gripping_arm, overhand_wrap, pose_at as overhand_pose, sagittal_axis,
)
from build_pushup import animate, camera, export_glb, make_rig, rgb, standing_footwear
from pushup_avatar import Surface, model_avatar

MOTION_ID = "openbody-pull-up-band-assisted-3e8addc4e3"
BAND = "Loop band · right foot"
SUPPORTED_FOOT = "Toe contact.R"
FRONT_CAMERA = "Front · assisted hang"
SIDE_CAMERA = "Side · right and forward"
EXTRA_CAMERA = "Three-quarter · loop and anchor"
OUTPUT = ROOT / "app/animations/band-assisted-pull-up.glb"
PHASES = {
    "hang": {"start": 0.0, "cue": "Secure the loop around the bar, support one foot in it, and hang with a closed overhand grip."},
    "set": {"start": .42, "cue": "Draw your shoulder blades down and bring your body to a steady hang."},
    "pull": {"start": .84, "cue": "Drive your elbows toward your ribs while the loop supports your foot."},
    "top": {"start": 2.10, "cue": "Bring your chin above the bar with your neck neutral."},
    "lower": {"start": 2.62, "cue": "Lower smoothly to straight arms as the loop lengthens."},
    "reset": {"start": 4.72, "cue": "Settle in the hang with the same foot still supported."},
}


def pose_at(seconds):
    bones = overhand_pose(seconds)
    set_amount = eased_phase(seconds, PHASES["set"]["start"], 1.15, 3.92, PHASES["reset"]["start"])
    hang_drop = UP * (.00545 * (1 - set_amount))
    for name in ("Pelvis", "Spine", "Neck", "Head"):
        start, end, parent = bones[name]
        bones[name] = (start - hang_drop, end - hang_drop, parent)
    pelvis = bones["Pelvis"][0]
    for side, sign, thigh_angle, shin_angle, foot_angle in (
        ("R", 1, 170, 183, 90),
        ("L", -1, 177, 213, 106),
    ):
        upper = f"Upper arm.{side}"
        forearm = f"Forearm.{side}"
        palm = f"Palm.{side}"
        shoulder, prior_elbow, _ = bones[upper]
        grip = bones[palm][1]
        shoulder -= hang_drop
        elbow, wrist = gripping_arm(shoulder, grip, prior_elbow.x)
        hip = pelvis + RIGHT * (sign * .104)
        knee = hip + sagittal_axis(thigh_angle) * .395
        ankle = knee + sagittal_axis(shin_angle) * .365
        shoe_axis = sagittal_axis(foot_angle)
        shoe = ankle + FORWARD * .053 - UP * .050
        toe = shoe + shoe_axis * .117
        bones.update({
            upper: (shoulder, elbow, "Spine"),
            forearm: (elbow, wrist, upper),
            palm: (wrist, grip, forearm),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + shoe_axis * .066, f"Shoe.{side}"),
        })
    return bones


def hitch_path():
    # One continuous band passes around the bar twice. The narrow throat
    # emerges through the crossing before the two loaded spans descend.
    anchor_x = .123

    def offset(x, y, z):
        return BAR_CENTER + Vector((anchor_x + x, y, z))

    def wrap(x, angles):
        radius = .0183
        return [offset(x, radius * cos(radians(angle)), radius * sin(radians(angle))) for angle in angles]

    angles = list(range(-30, 252, 12))
    return [
        offset(-.019, .074, -.077),
        offset(-.018, .050, -.054),
        offset(-.019, .026, -.021),
        *wrap(-.019, angles),
        offset(-.018, -.012, -.030),
        offset(-.010, .022, -.047),
        offset(0, .051, -.048),
        offset(.010, .022, -.043),
        offset(.018, -.012, -.030),
        *wrap(.019, reversed(angles)),
        offset(.019, .026, -.021),
        offset(.019, .049, -.058),
        offset(.018, .074, -.077),
    ]


def sole_path(basis):
    # The ribbon passes across the underside of the actual shoe rather than
    # ending on an ankle marker. The support rises with the shoe.
    half = [
        (.065, .054), (.058, .009), (.051, -.012),
        (.038, -.021), (.020, -.0268),
    ]
    curve = half + [(0, -.0280)] + [(-x, z) for x, z in reversed(half)]
    return [basis @ Vector((x, .030, z)) for x, z in curve]


def add_loop_band(rig):
    surface = Surface(rig)
    sections = [(point, BAR) for point in hitch_path()]
    sections += [(point, SUPPORTED_FOOT) for point in sole_path(surface.basis(SUPPORTED_FOOT))]
    rings = []
    colors = tuple(map(rgb, ("7b2aa6", "ad49d8", "d76ffa", "b854e4")))
    for index, (point, bone) in enumerate(sections):
        before = sections[index - 1][0]
        after = sections[(index + 1) % len(sections)][0]
        tangent = (after - before).normalized()
        width_at = RIGHT if bone == BAR else FORWARD
        width_axis = (width_at - tangent * tangent.dot(width_at)).normalized()
        thickness_axis = tangent.cross(width_axis)
        basis = surface.basis(bone)
        inverse = basis.inverted()
        half_width = .012 if bone == BAR else .013
        half_thickness = .00135
        ring = [
            surface.point(basis, inverse @ (point + width_axis * (width * half_width)
                                            + thickness_axis * (depth * half_thickness)), ((bone, 1),), color)
            for (width, depth), color in zip(((-1, -1), (1, -1), (1, 1), (-1, 1)), colors, strict=True)
        ]
        rings.append(ring)
    for first, last in zip(rings, (*rings[1:], rings[0]), strict=True):
        surface.bridge(first, last)
    band = surface.model()
    band.name = BAND
    band.data.name = BAND
    band["support_side"] = "right"
    band["anchor"] = BAR
    band["contact"] = SUPPORTED_FOOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_sources"] = [
        "https://www.nasm.org/resource-center/exercise-library/band-assisted-pull-up",
        "https://www.puregym.com/exercises/back/pull-up/assisted-pull-ups/",
    ]
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=overhand_wrap, shoes=standing_footwear, rounded_elbows=True,
                          sleeve_trim={"R": "seam", "L": "seam"}, extras=add_shaft, connected_hands=True)
    add_station(avatar.data.materials[0])
    add_loop_band(rig)
    animate(rig, pose_at, clip="Band-Assisted Pull-Up · right foot",
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()], duration=DURATION)
    camera(FRONT_CAMERA, (.24, 4.22, 1.31), (0, -.04, 1.31), 2.78)
    bpy.context.scene.camera = camera(SIDE_CAMERA, (4.20, .79, 1.37), (0, .13, 1.26), 2.81)
    # Keep the near rack upright outside the grips and supported foot.
    camera(EXTRA_CAMERA, (2.16, 4.14, 1.48), (0, .01, 1.26), 2.84)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
