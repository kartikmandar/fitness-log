#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log banded glute bridge."""

import argparse
from math import cos, pi, sin
from pathlib import Path

import bpy
from mathutils import Quaternion

from build_glute_bridge import ROLLS, build_bridge_avatar, pose_with_hold
from build_pushup import (
    ROOT, THIGH_PROFILE, VERTICES_PER_RING, animate, camera, export_glb, make_rig, rgb,
)


MOTION_ID = "glute-bridge-band"
DURATION = 6.0
BAND_AXIAL = (.280, .322)
PHASES = {
    "setup": {"start": 0.0, "cue": "Place a light loop around both thighs, just above the knees."},
    "raise": {"start": .4, "cue": "Keep your feet flat and lift your hips a short way."},
    "top": {"start": 1.9, "cue": "Keep both knees in line with your toes."},
    "lower": {"start": 3.9, "cue": "Lower your hips smoothly. Keep the loop in place."},
    "reset": {"start": 5.2, "cue": "Settle back onto the mat."},
}


def pose_at(seconds):
    return pose_with_hold(seconds, lower=PHASES["lower"]["start"])


def thigh_radii(axial):
    for (a, width_a, depth_a), (b, width_b, depth_b) in zip(THIGH_PROFILE, THIGH_PROFILE[1:]):
        if a <= axial <= b:
            p = (axial - a) / (b - a)
            return width_a + (width_b - width_a) * p, depth_a + (depth_b - depth_a) * p
    raise ValueError(f"No thigh radius at {axial}")


BAND_COLORS = tuple(rgb(color) for color in ("a74c2a", "bd5a31", "e58a43", "e79a56"))


def band_points():
    half_segments = VERTICES_PER_RING // 2
    band_edges = ((BAND_AXIAL[0], .0014), (BAND_AXIAL[1], .0014),
                  (BAND_AXIAL[1], .0044), (BAND_AXIAL[0], .0044))
    for side, sign in (("R", 1), ("L", -1)):
        thigh = f"Thigh.{side}"
        # Match the garment's radial segments and tessellate the two straight
        # spans between the half-wraps. Both spans bend with the thigh joints.
        for segment in range(half_segments + 1):
            angle = pi * segment / half_segments
            for edge, (axial, clearance) in enumerate(band_edges):
                width, depth = thigh_radii(axial)
                local = (sign * (width + clearance) * sin(angle), axial,
                         sign * (depth + clearance) * cos(angle))
                yield thigh, local, BAND_COLORS[edge]


def band_faces(first):
    cross_sections = VERTICES_PER_RING + 2
    for section in range(cross_sections):
        following = (section + 1) % cross_sections
        for edge, color in enumerate(BAND_COLORS):
            after = (edge + 1) % len(BAND_COLORS)
            face = (section * 4 + edge, following * 4 + edge, following * 4 + after, section * 4 + after)
            yield tuple(first + index for index in face), color


def add_loop(model):
    first = len(model.vertices)
    for thigh, local, _ in band_points():
        model.add_vertex(thigh, model.rig.data.bones[thigh].matrix_local, local)
    for face, color in band_faces(first):
        model.add_face(face, color)


def add_weighted_loop(surface):
    first = len(surface.points)
    for thigh, local, color in band_points():
        surface.point(surface.basis(thigh), local, ((thigh, 1),), color)
    surface.faces.extend(face for face, _ in band_faces(first))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{MOTION_ID}.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    build_bridge_avatar(rig, band=add_weighted_loop)
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Banded glute bridge · knees steady", markers=markers, rolls=ROLLS, duration=DURATION)
    front = camera("Front · overhead", (0, -.04, 3.10), (0, -.04, 0), 2.0)
    front.rotation_euler = (front.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right", (3, -.04, .20), (0, -.04, .20), 2.0)
    camera("Three-quarter · right", (2.15, -.80, 1.80), (0, -.04, .17), 2.0)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
