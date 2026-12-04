#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log wall sit."""

import argparse
from math import hypot, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_bodyweight_squat import flat_footwear
from build_pushup import RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig, model_avatar


MOTION_ID = "oedb-718"
DURATION = 7.5
WALL = "Wall support panel"
SOURCE = "https://www.ohio.edu/wellworks/movement-library#:~:text=Wall%20Sit%3A"
PHASES = {
    "setup": {"start": 0.0, "cue": "Set your upper back and hips against a clear wall. Plant your feet hip-width apart in front of you."},
    "lower": {"start": .5, "cue": "Slide down the wall. Let your knees follow your toes and keep both heels down."},
    "hold": {"start": 2.2, "cue": "Keep your knees over your ankles at a depth you can control. Breathe steadily."},
    "rise": {"start": 5.2, "cue": "Press through both feet and slide back up the wall with control."},
    "reset": {"start": 7.0, "cue": "Finish tall with both feet still flat."},
}
PELVIS_DEPTH = .109
TALL_HEIGHT = .751
ANKLE_HEIGHT = .107
THIGH_LENGTH = .395
SHIN_LENGTH = .365
HIP_WIDTH = .105
STANCE_WIDTH = .133
THIGH_SAGITTAL = sqrt(THIGH_LENGTH ** 2 - (STANCE_WIDTH - HIP_WIDTH) ** 2)
ANKLE_DEPTH = PELVIS_DEPTH + THIGH_SAGITTAL
HOLD_HEIGHT = ANKLE_HEIGHT + SHIN_LENGTH
FORWARD = Vector((0, 1, 0))
UP = Vector((0, 0, 1))


def depth_at(seconds):
    lower, hold, rise, reset = (PHASES[name]["start"] for name in ("lower", "hold", "rise", "reset"))
    if seconds <= lower or seconds >= reset:
        return 0
    if seconds < hold:
        return blend_amount((seconds - lower) / (hold - lower))
    if seconds <= rise:
        return 1
    return 1 - blend_amount((seconds - rise) / (reset - rise))


def knee_at(hip, ankle):
    # Find the intersection of the shin and the sagittal projection of the thigh.
    # Knee and ankle stay in the same frontal track while the hips slide vertically.
    forward, vertical = ankle.y - hip.y, ankle.z - hip.z
    distance = hypot(forward, vertical)
    axis = Vector((0, forward / distance, vertical / distance))
    bend = Vector((0, -axis.z, axis.y))
    along = (THIGH_SAGITTAL ** 2 + distance ** 2 - SHIN_LENGTH ** 2) / (2 * distance)
    return Vector((ankle.x, hip.y, hip.z)) + axis * along + bend * sqrt(THIGH_SAGITTAL ** 2 - along ** 2)


def pose_at(seconds):
    depth = depth_at(seconds)
    pelvis = Vector((0, PELVIS_DEPTH, TALL_HEIGHT - (TALL_HEIGHT - HOLD_HEIGHT) * depth))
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
        hip = pelvis + RIGHT * (sign * HIP_WIDTH)
        ankle = Vector((sign * STANCE_WIDTH, ANKLE_DEPTH, ANKLE_HEIGHT))
        knee = knee_at(hip, ankle)
        foot = Vector((ankle.x, ankle.y + .048, .026))
        shoulder = chest + RIGHT * (sign * .176)
        upper = Vector((sign * .21, .08, -1)).normalized()
        lower = Vector((sign * .06, .105, -1)).normalized()
        elbow = shoulder + upper * .309
        wrist = elbow + lower * .27
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + lower * .106, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, ankle + FORWARD * .15, f"Shin.{side}"),
            f"Toe contact.{side}": (foot, foot + FORWARD * .066, None),
        })
    return bones


def shape_wall_contacts(model):
    # Small flat patches on the clothing stay flush to the wall during the slide.
    for joint in ("Pelvis", "Spine"):
        for index in model.groups[joint]:
            vertex = model.vertices[index]
            if vertex.y < .013:
                vertex.y = 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/wall-sit.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID)
    rig["exercise_id"] = MOTION_ID
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_source"] = SOURCE
    rig["coach"] = PHASES
    character = model_avatar(rig, footwear=flat_footwear, extras=shape_wall_contacts)
    add_box_prop(WALL, character.data.materials[0], (
        ((-.43, -.072, 0), (.43, 0, 1.77), ("aabfb5", "90a99e", "d8e4de")),
        ((-.43, 0, 0), (.43, .007, .057), ("7b968b", "678377", "a9bdb3")),
    ))
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Wall sit · lower, hold and return", markers=markers, duration=DURATION)
    camera("Front · standing", (0, 3.10, .875), (0, .24, .875), 2.06)
    bpy.context.scene.camera = camera("Side · right", (3.10, .28, .875), (0, .28, .875), 2.06)
    camera("Three-quarter · right", (2.37, 2.18, 1.21), (0, .24, .875), 2.06)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
