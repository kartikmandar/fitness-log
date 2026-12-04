#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original right-lead dumbbell split squat."""

import argparse
from math import cos, pi, radians, sin
from pathlib import Path

import bpy
from mathutils import Vector

from build_dumbbell_bench_press import dumbbells, press_hand
from build_pushup import RIGHT, ROOT, animate, blend_amount, camera, export_glb, make_rig
from build_reverse_lunge import flat_articulated_footwear, foot_at, knee_at
from pushup_avatar import model_avatar, smoothstep


MOTION_ID = "oedb-1366"
FILENAME = "dumbbell-split-squat.glb"
DURATION = 5.2
PHASES = {
    "setup": {"start": 0.0, "cue": "Right foot forward, left heel lifted. Let both dumbbells hang at your sides with palms facing in."},
    "lower": {"start": .45, "cue": "Bend both knees and lower your hips. Keep your front heel down and let your right knee follow your toes."},
    "bottom": {"start": 2.10, "cue": "Pause with your left knee just above the floor and both feet still in place."},
    "rise": {"start": 2.60, "cue": "Press through the whole front foot and rise, keeping your chest up and the weights still by your sides."},
    "reset": {"start": 4.65, "cue": "Stand tall in the same split stance. For the other side, switch which foot is forward before starting."},
}
ROLLS = {f"{name}.{side}": sign * -pi / 2 for side, sign in (("R", 1), ("L", -1))
         for name in ("Palm", "Grip weight")}


def depth_at(seconds):
    lower, bottom, rise, reset = (PHASES[name]["start"] for name in ("lower", "bottom", "rise", "reset"))
    if seconds <= lower or seconds >= reset:
        return 0
    if seconds < bottom:
        return blend_amount((seconds - lower) / (bottom - lower))
    if seconds < rise:
        return 1
    return 1 - blend_amount((seconds - rise) / (reset - rise))


def pose_at(seconds):
    depth = depth_at(seconds)
    pelvis = Vector((.015, -.330, .774 - .323 * depth))
    pitch = radians(3 + 5.5 * depth)
    spine = Vector((0, sin(pitch), cos(pitch)))
    chest = pelvis + spine * .54
    neck = chest + spine * .035
    head = neck + spine * .125
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
    }
    for side, sign in (("R", 1), ("L", -1)):
        rear = side == "L"
        ankle, foot, sole = foot_at(sign, .820 if rear else 0, 0, 53 if rear else 0)
        hip = pelvis + RIGHT * (sign * .105)
        knee = knee_at(hip, ankle)
        shoulder = chest + RIGHT * (sign * .181)
        upper = Vector((sign * .190, .014, -1)).normalized()
        forearm = Vector((sign * .118, .018, -1)).normalized()
        elbow = shoulder + upper * .309
        wrist = elbow + forearm * .270
        grip = wrist + forearm * .063
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + forearm * .112, f"Forearm.{side}"),
            f"Grip weight.{side}": (grip, grip + forearm * .080, f"Palm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, foot, None),
            f"Toe contact.{side}": (sole, sole + Vector((0, .066, 0)), None),
        })
    return bones


def fit_knee_creases_and_add_dumbbells(surface):
    # Ease the inner knee crease where the fabric would otherwise bunch as
    # the hip drops. The fit is local to these trousers and both joints retain
    # their original skin weights and paths.
    for side in "RL":
        shin, thigh = (f"{name}.{side}" for name in ("Shin", "Thigh"))
        basis = surface.basis(shin)
        inverse = basis.inverted()
        for index, (point, bind) in enumerate(zip(surface.points, surface.skin, strict=True)):
            if not any(joint in (shin, thigh) for joint, _ in bind):
                continue
            local = inverse @ point
            along = smoothstep((local.y + .035) / .062) * smoothstep((.108 - local.y) / .065)
            crease = smoothstep((-local.z - .010) / .033)
            local.z += .024 * along * crease
            surface.points[index] = basis @ local
    dumbbells(surface)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{FILENAME}")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    fit_time = (PHASES["lower"]["start"] + PHASES["bottom"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(fit_time), motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    model_avatar(rig, hands=press_hand, shoes=flat_articulated_footwear,
                 extras=fit_knee_creases_and_add_dumbbells, connected_hands=True,
                 rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, sleeve_trim={"R": "fabric", "L": "fabric"})
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Dumbbell split squat · right foot forward", markers=markers, rolls=ROLLS, duration=DURATION)
    camera("Front · standing and raised", (0, 3.40, 1.43), (0, -.32, .83), 1.9)
    bpy.context.scene.camera = camera("Side · right and raised", (3.40, -.60, 1.19), (0, -.33, .85), 1.90)
    camera("Three-quarter · right", (2.50, 2.05, 1.45), (0, -.33, .84), 1.90)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
