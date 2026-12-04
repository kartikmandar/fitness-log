#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author a push-up with a continuous flat band pinned beneath both palms."""

import argparse
from math import asin, atan2, cos, pi, sin, tau
from pathlib import Path

import bpy
from mathutils import Vector

from build_pushup import (
    ROOT, animate, bone_frame, camera, elbow_at, export_glb, make_rig,
    pose_at as unbanded_pose_at, repetition_progress, rgb,
)
from pushup_avatar import SHIRT, model_avatar


MOTION_ID = "fitnesslog-band-resisted-push-up"
FILENAME = "band-resisted-push-up.glb"
DURATION = 4
BERKELEY_GUIDE = "https://uhs.berkeley.edu/sites/default/files/wellness-resistancebandexercises.pdf#page=2"
NIU_GUIDE = "https://www.niuvisionprogram.com/fitness-resources/banded-workout-program"
PHASES = {
    "setup": {"start": 0.0, "cue": "Lay a long band across your shoulder blades and pin one end beneath each palm."},
    "lower": {"start": .4, "cue": "Lower your chest under control, keeping your head, shoulders and hips in one line."},
    "bottom": {"start": 1.9, "cue": "Pause briefly with both palms still holding the band."},
    "press": {"start": 2.3, "cue": "Press through both palms so your shoulders and hips rise together."},
    "reset": {"start": 3.6, "cue": "Return to a straight plank and keep the band secured for your next rep."},
}
CAMERAS = {
    "front": "Front · foot end",
    "side": "Side · right",
    "extra": "Three-quarter · raised",
}
# This part of the continuous shirt lies below the sleeve seam.
BACK_AXIAL = .370
BACK_HALF_WIDTH = .022
PALM_HALF_WIDTH = .018
PIN_HALF_THICKNESS = .00030
FREE_HALF_THICKNESS = .00105
SHIRT_CLEARANCE = .00135
ARC_STATIONS = 11
SIDE_STATIONS = 7
STATION_COUNT = 2 * SIDE_STATIONS + ARC_STATIONS
BAND_COLOR = tuple(map(rgb, ("a34d1d", "f9a153", "ee7f38", "a34d1d")))
RIGHT = Vector((1, 0, 0))
FORWARD = Vector((0, 1, 0))


def body_pose(seconds):
    bones = unbanded_pose_at(seconds)
    # Keep the original sole and palm anchors, reaching the banded guide's
    # almost-straight top and roughly right-angle bottom with the same limbs.
    effort = repetition_progress(seconds)
    chest_height = .624 - .225 * effort
    ankle = bones["Shoe.R"][0].lerp(bones["Shoe.L"][0], .5)
    pitch = asin((chest_height - ankle.z) / 1.31)
    axis = Vector((0, cos(pitch), sin(pitch)))
    pelvis = ankle + axis * .76
    chest = ankle + axis * 1.31
    neck = chest + axis * .085
    head = neck + axis * .125
    bones.update({
        "Pelvis": (pelvis, pelvis + axis * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + axis * .185, "Neck"),
    })
    for name, sign in (("R", 1), ("L", -1)):
        upper = chest + RIGHT * (sign * .176)
        wrist = bones[f"Palm.{name}"][0]
        elbow = elbow_at(upper, wrist, sign)
        hip = pelvis + RIGHT * (sign * .093)
        knee = ankle + axis * .365 + RIGHT * (sign * .088)
        bones.update({
            f"Upper arm.{name}": (upper, elbow, "Spine"),
            f"Forearm.{name}": (elbow, wrist, f"Upper arm.{name}"),
            f"Thigh.{name}": (hip, knee, "Pelvis"),
            f"Shin.{name}": (knee, bones[f"Shoe.{name}"][0], f"Thigh.{name}"),
        })
    return bones


def band_joint(index):
    return f"Band station {index + 1:02d}"


def back_point(angle, axial):
    low, high = SHIRT[3:5]
    progress = (axial - low[0]) / (high[0] - low[0])
    width = low[1] + (high[1] - low[1]) * progress
    depth = low[2] + (high[2] - low[2]) * progress
    # Match the garment mesh's 20-sided section instead of floating above its chords.
    first = int(angle / (tau / 20))
    start, end = [tau * sample / 20 for sample in (first, first + 1)]
    fraction = (angle - start) / (end - start)
    lateral = cos(start) * (1 - fraction) + cos(end) * fraction
    back = sin(start) * (1 - fraction) + sin(end) * fraction
    clearance = FREE_HALF_THICKNESS + SHIRT_CLEARANCE
    return Vector(((width + clearance) * lateral, axial, (depth + clearance) * back))


def to_palm(curve_end, sign):
    # The band comes down behind the arm and approaches the palm from the
    # wrist end at floor height. The last three sections form a flat pinned end.
    _, y, z = curve_end
    controls = [
        (.180, y + .002, z - .039, .021, FREE_HALF_THICKNESS, 0),
        (.181, y + .011, z * .68, .020, FREE_HALF_THICKNESS, .16),
        (.177, 1.139, z * .33, .019, FREE_HALF_THICKNESS, .50),
        (.202, 1.179, .020, .019, FREE_HALF_THICKNESS, .85),
        (.234, 1.224, PIN_HALF_THICKNESS, PALM_HALF_WIDTH, PIN_HALF_THICKNESS, 1),
        (.234, 1.266, PIN_HALF_THICKNESS, PALM_HALF_WIDTH, PIN_HALF_THICKNESS, 1),
        (.234, 1.297, PIN_HALF_THICKNESS, PALM_HALF_WIDTH, PIN_HALF_THICKNESS, 1),
    ]
    return [(Vector((sign * x, y, z)), FORWARD.lerp(sign * RIGHT, turn), width, thickness)
            for x, y, z, width, thickness, turn in controls]


def band_frames(bones):
    spine = bone_frame(*bones["Spine"][:2])
    arc_angles = [pi - index * pi / (ARC_STATIONS - 1) for index in range(ARC_STATIONS)]
    arc = []
    for angle in arc_angles:
        low = spine @ back_point(angle, BACK_AXIAL - BACK_HALF_WIDTH)
        high = spine @ back_point(angle, BACK_AXIAL + BACK_HALF_WIDTH)
        width = high - low
        arc.append((low.lerp(high, .5), width.normalized(), width.length / 2, FREE_HALF_THICKNESS))
    controls = list(reversed(to_palm(arc[0][0], -1))) + arc + to_palm(arc[-1][0], 1)
    for index, (center, breadth, half_width, thickness) in enumerate(controls):
        tangent = controls[min(index + 1, STATION_COUNT - 1)][0] - controls[max(index - 1, 0)][0]
        if thickness == PIN_HALF_THICKNESS:
            # A slight in-plane rotation keeps the band's width distinct from
            # the rig's lateral reference axis without tipping the contact.
            tangent = -FORWARD + RIGHT * .02 if index < 3 else FORWARD + RIGHT * .02
        tangent.normalize()
        breadth = (breadth - tangent * breadth.dot(tangent)).normalized()
        yield center, tangent, breadth, half_width, thickness


def pose_at(seconds):
    bones = body_pose(seconds)
    for index, (center, _, width, _, _) in enumerate(band_frames(bones)):
        bones[band_joint(index)] = (center, center + width * .02, "Pelvis")
    return bones


def band_rolls(bones):
    rolls = {}
    for index, (center, tangent, width, _, _) in enumerate(band_frames(bones)):
        basis = bone_frame(center, center + width * .02)
        rolls[band_joint(index)] = atan2(tangent.dot(basis.col[2].xyz), tangent.dot(basis.col[0].xyz))
    return rolls


def add_band(surface):
    sections = []
    for index, (_, _, _, half_width, thickness) in enumerate(band_frames(body_pose(0))):
        joint = band_joint(index)
        frame = surface.basis(joint)
        vertices = []
        for (breadth, depth), tone in zip(
            ((-half_width, -thickness), (-half_width, thickness), (half_width, thickness), (half_width, -thickness)),
            BAND_COLOR, strict=True,
        ):
            vertices.append(surface.point(frame, (0, breadth, depth), ((joint, 1),), tone))
        sections.append(vertices)
    for first, last in zip(sections, sections[1:]):
        surface.bridge(first, last)
    surface.faces.extend((tuple(reversed(sections[0])), tuple(sections[-1])))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app" / "animations" / FILENAME)
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID, rolls=band_rolls)
    rig["avatar"] = "weighted training kit 1"
    rig["coach"] = PHASES
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_sources"] = [BERKELEY_GUIDE, NIU_GUIDE]
    model_avatar(rig, extras=add_band)
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Band-resisted push-up · anchored flat band", markers=markers, rolls=band_rolls,
            duration=DURATION)
    camera(CAMERAS["front"], (0, -2.40, 1.65), (0, .71, .31), 1.8)
    bpy.context.scene.camera = camera(CAMERAS["side"], (3, .79, .37), (0, .79, .37), 2.16)
    camera(CAMERAS["extra"], (2.42, -1.02, 1.81), (0, .78, .34), 2.15)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
