#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original unanchored, overhand Band Pull-Apart."""

import argparse
from math import cos, pi, radians, sin
from pathlib import Path

import bpy
from mathutils import Vector

from build_band_row import body_axis
from build_dumbbell_bench_press import GRIP_REACH, press_hand
from build_pushup import RIGHT, ROOT, animate, blend_amount, bone_frame, camera, export_glb, make_rig, rgb
from pushup_avatar import ARM, flat_standing_footwear, model_avatar


MOTION_ID = "openbody-band-pull-apart"
FILENAME = "band-pull-apart.glb"
DURATION = 5.2
UP = Vector((0, 0, 1))
FRONT = Vector((0, 1, 0))
BAND_HALF_WIDTH = .0138
BAND_HALF_THICKNESS = .00165
STATIONS = tuple(index / 8 for index in range(9))
BAND_COLORS = ("ed9949", "db7729", "bb5a27", "f0a24f")
PHASES = {
    "setup": {"start": 0.0, "cue": "Stand tall. Hold the band in front of your upper chest with both palms facing down."},
    "pull": {"start": .45, "cue": "Draw both hands out to the sides at the same height. Keep your elbows long and your shoulders away from your ears."},
    "hold": {"start": 2.10, "cue": "Pause with the band near your chest, your hands wide, and your ribs and hips steady."},
    "return": {"start": 2.65, "cue": "Bring both hands back in front of you slowly as the band shortens."},
    "reset": {"start": 4.70, "cue": "Keep your arms forward at chest height for the next rep."},
}


def stretch_at(seconds):
    pull, hold, returning, reset = (PHASES[name]["start"] for name in ("pull", "hold", "return", "reset"))
    if seconds <= pull or seconds >= reset:
        return 0
    if seconds < hold:
        return blend_amount((seconds - pull) / (hold - pull))
    if seconds < returning:
        return 1
    return 1 - blend_amount((seconds - returning) / (reset - returning))


def strip_joint(index, high):
    return f"Band strip {index + 1} {'top' if high else 'bottom'}"


def arm_axis(bearing, elevation, sign):
    return Vector((sign * sin(bearing) * cos(elevation), cos(bearing) * cos(elevation), sin(elevation)))


def band_nodes(bones, stretch):
    # Each grip fixes its own end. The intervening strip bends out of the
    # palms and loses most of its sag and width as it is pulled taut.
    def inside(side, sign):
        return bone_frame(*bones[f"Palm.{side}"][:2]) @ Vector((-sign * .064, GRIP_REACH, 0))

    left, right = inside("L", -1), inside("R", 1)
    for index, station in enumerate(STATIONS):
        middle = sin(pi * station)
        center = left.lerp(right, station) - UP * (.026 - .025 * stretch) * middle
        half_width = BAND_HALF_WIDTH * (1 - .25 * stretch * middle)
        for high, sign in ((True, 1), (False, -1)):
            edge = center + UP * (sign * half_width)
            bones[strip_joint(index, high)] = (edge, edge + UP * .035, None)


def pose_at(seconds):
    stretch = stretch_at(seconds)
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
    bearing = radians(10 + 76 * stretch)
    forearm_bearing = bearing + radians(1 - 1.6 * stretch)
    for side, sign in (("R", 1), ("L", -1)):
        foot_offset = RIGHT * (sign * .112)
        ankle, knee, hip = (point + foot_offset for point in (ankle_center, knee_center, pelvis))
        sole = foot_offset + Vector((0, .048, .026))
        toe = sole + Vector((0, .121, .008))
        shoulder = chest + RIGHT * (sign * (.176 - .004 * stretch)) + FRONT * (.013 * (1 - stretch))
        elbow = shoulder + arm_axis(bearing, radians(-1.6), sign) * .309
        lower = arm_axis(forearm_bearing, radians(-1.0), sign)
        wrist = elbow + lower * .270
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + lower * .112, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (sole, sole + FRONT * .066, None),
        })
    band_nodes(bones, stretch)
    return bones


def add_strip(surface):
    colors = tuple(rgb(color) for color in BAND_COLORS)

    def at_grip(side, axial):
        hand = f"Palm.{side}"
        basis = surface.basis(hand)
        return [surface.point(basis, (axial, GRIP_REACH + across * BAND_HALF_THICKNESS, high * BAND_HALF_WIDTH),
                              ((hand, 1),), color)
                for (across, high), color in zip(((-1, -1), (1, -1), (1, 1), (-1, 1)), colors, strict=True)]

    def across_span(station):
        ring = []
        for across, high, color in zip((-1, 1, 1, -1), (False, False, True, True), colors, strict=True):
            joint = strip_joint(station, high)
            basis = surface.basis(joint)
            offset = basis.inverted().to_3x3() @ (FRONT * (across * BAND_HALF_THICKNESS))
            ring.append(surface.point(basis, offset, ((joint, 1),), color))
        return ring

    rings = [at_grip("L", axial) for axial in (-.078, -.048, .048)]
    rings.extend(across_span(index) for index in range(len(STATIONS)))
    rings.extend(at_grip("R", axial) for axial in (-.048, .048, .078))
    for a, b in zip(rings, rings[1:]):
        surface.bridge(a, b)
    surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{FILENAME}")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    fit_time = (PHASES["pull"]["start"] + PHASES["hold"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(fit_time), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    model_avatar(rig, shoes=flat_standing_footwear, hands=press_hand, extras=add_strip, connected_hands=True,
                 rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                 arm_profile=((.036, .052, .049), (.074, .055, .052), *ARM[1:]),
                 sleeve_trim={"R": "fabric", "L": "fabric"})
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Band pull-apart · horizontal bilateral pull", markers=markers, duration=DURATION)
    camera("Front · standing and raised", (0, 3.70, 1.75), (0, .18, .90), 2.1)
    bpy.context.scene.camera = camera("Side · right and raised", (3.60, .82, 1.40), (0, .23, .90), 2.10)
    camera("Three-quarter · right", (2.34, 2.52, 1.57), (0, .23, .90), 2.1)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
