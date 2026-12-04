#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original bilateral dumbbell floor press."""

import argparse
from math import cos, pi, radians, sin
from pathlib import Path

import bpy
from mathutils import Matrix, Quaternion, Vector

from build_dumbbell_bench_press import PRESS_SHIRT, dumbbells, knee_between, press_hand
from build_pushup import RIGHT, ROOT, add_box_prop, animate, blend_amount, bone_frame, camera, export_glb, make_rig
from pushup_avatar import ARM, flat_standing_footwear, model_avatar, smoothstep


MOTION_ID = "oedb-1084"
FILENAME = "dumbbell-floor-press.glb"
MAT = "Exercise mat"
DURATION = 5
AXIS = Vector((0, 1, 0))
UP = Vector((0, 0, 1))
ROLLS = {name: pi for name in ("Pelvis", "Spine", "Neck", "Head", "Toe contact.R", "Toe contact.L")}
for side, sign in (("R", 1), ("L", -1)):
    for joint in ("Palm", "Grip weight"):
        ROLLS[f"{joint}.{side}"] = sign * radians(30)

PHASES = {
    "setup": {"start": 0.0, "cue": "Lie back with knees bent and both feet planted. Hold the dumbbells above your chest."},
    "lower": {"start": .4, "cue": "Lower slowly with your elbows pointing diagonally out, about halfway between your ribs and shoulders."},
    "bottom": {"start": 2.0, "cue": "Let the backs of your upper arms touch down lightly. Pause with wrists over elbows."},
    "press": {"start": 2.4, "cue": "Press both weights up together and keep your hips and feet still."},
    "reset": {"start": 4.5, "cue": "Finish with long arms and the dumbbells still apart."},
}


def lowering_at(seconds):
    lower, bottom, press, reset = (PHASES[name]["start"] for name in ("lower", "bottom", "press", "reset"))
    if seconds <= lower or seconds >= reset:
        return 0
    if seconds < bottom:
        return blend_amount((seconds - lower) / (bottom - lower))
    if seconds < press:
        return 1
    return 1 - blend_amount((seconds - press) / (reset - press))


def pose_at(seconds):
    lowering = lowering_at(seconds)
    pelvis = Vector((0, -.200, .108))
    upper_back = Vector((0, -.200, .110))
    chest = upper_back + AXIS * .545
    neck = Vector((0, .391, .108))
    head = neck + AXIS * .125
    bones = {
        "Pelvis": (pelvis, pelvis + AXIS * .170, None),
        "Spine": (upper_back, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + AXIS * .185, "Neck"),
    }
    upper_tilt = radians(8 + 97.4 * lowering)
    forearm_tilt = radians(-2 + 2 * lowering)
    for side, sign in (("R", 1), ("L", -1)):
        shoulder = chest + RIGHT * (sign * .176)
        toward_elbow = Vector((sign * sin(radians(44)), -cos(radians(44)), 0))
        elbow = shoulder + toward_elbow * (.309 * sin(upper_tilt)) + UP * (.309 * cos(upper_tilt))
        forearm_axis = toward_elbow * sin(forearm_tilt) + UP * cos(forearm_tilt)
        wrist = elbow + forearm_axis * .270
        weight = wrist + forearm_axis * .063
        hip = pelvis + RIGHT * (sign * .102)
        ankle = Vector((sign * .173, -.666, .107))
        knee = knee_between(hip, ankle)
        foot = Vector((sign * .173, -.710, .026))
        toes = foot - AXIS * .118
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + forearm_axis * .112, f"Forearm.{side}"),
            f"Grip weight.{side}": (weight, weight + forearm_axis * .08, f"Palm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toes, f"Shin.{side}"),
            f"Toe contact.{side}": (foot, toes, None),
        })
    return bones


def floor_supports_and_weights(surface):
    # Flatten the underside of the resting pads only. Keep the lumbar arch.
    support = {"Pelvis", "Spine", "Neck", "Head", "Thigh.L", "Thigh.R"}
    for point, bind in zip(surface.points, surface.skin, strict=True):
        if point.z < .007 and all(name in support for name, _ in bind):
            point.z = .0002
    fit_triceps_contact(surface)
    dumbbells(surface)


def fit_triceps_contact(surface):
    # Fit the underside of each distal upper arm in the actual lowered pose.
    # Map that small contact adjustment back through the weighted skin to bind space.
    bottom = pose_at(PHASES["bottom"]["start"])
    for side in "RL":
        upper, lower = (f"{name}.{side}" for name in ("Upper arm", "Forearm"))
        upper_inverse = surface.basis(upper).inverted()
        maps = {name: bone_frame(*bottom[name][:2]) @ surface.basis(name).inverted() for name in (upper, lower)}
        for point, bind in zip(surface.points, surface.skin, strict=True):
            if not all(name in maps for name, _ in bind) or dict(bind).get(upper, 0) < .55:
                continue
            if (upper_inverse @ point).y < .195:
                continue
            height = sum((maps[name] @ point).z * weight for name, weight in bind)
            if height >= .013:
                continue
            target = .00045 + (height - .00045) * smoothstep((height - .006) / .007)
            blend = Matrix(((0, 0, 0), (0, 0, 0), (0, 0, 0)))
            for name, weight in bind:
                blend += maps[name].to_3x3() * weight
            point += blend.inverted() @ (UP * (target - height))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{FILENAME}")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bind_time = (PHASES["lower"]["start"] + PHASES["bottom"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(bind_time), motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=press_hand, shoes=flat_standing_footwear, extras=floor_supports_and_weights,
                         connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                         shirt_profile=PRESS_SHIRT, shirt_options={"shoulder_starts": {"R": 8, "L": 17}},
                         trouser_sides="LR", pelvis_depth=.113, hair_depth=.043, shoulder_smoothing=False,
                         sleeve_trim={"R": "fabric", "L": "fabric"},
                         arm_profile=((.036,.052,.049), (.074,.055,.052), *ARM[1:]))
    add_box_prop(MAT, avatar.data.materials[0], (
        ((-.495, -.922, -.014), (.495, .820, 0), ("749588", "91b0a4", "c2d6ca")),
    ))
    animate(rig, pose_at, clip="Dumbbell floor press · planted feet and resting upper arms", rolls=ROLLS, duration=DURATION,
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()])
    overhead = camera("Overhead · full body", (0, -.055, 3.75), (0, -.055, .23), 2.05)
    overhead.rotation_euler = (overhead.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right and raised", (3.4, -.50, .78), (0, -.055, .30), 2.06)
    camera("Three-quarter · right", (2.35, -1.60, 2.1), (0, -.055, .28), 2.14)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
