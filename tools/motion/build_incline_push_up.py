#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original bench-height Incline Push-Up."""

import argparse
from math import asin, cos, sin
from pathlib import Path

import bpy
from mathutils import Vector

from build_pushup import RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, elbow_at, export_glb, make_rig
from build_reverse_lunge import flat_articulated_footwear, foot_at
from build_wall_pushup import planted_hand
from pushup_avatar import ARMS_ON_MAT, model_avatar


MOTION_ID = "oedb-1111"
FILENAME = "incline-push-up.glb"
DURATION = 5.2
BENCH_TOP = .46
BENCH_NEAR = .703
BENCH_FAR = 1.41
BENCH_WIDTH = .72
PHASES = {
    "setup": {"start": 0.0, "cue": "Plant both palms on a stable bench. Step your feet back and keep your head, hips, and heels in line."},
    "lower": {"start": .45, "cue": "Bend your elbows diagonally back and lower your chest toward the edge of the bench."},
    "bottom": {"start": 2.10, "cue": "Pause just above the bench. Keep your hips in line as both palms and forefeet stay planted."},
    "press": {"start": 2.65, "cue": "Press into both palms and lift your shoulders and hips together."},
    "reset": {"start": 4.70, "cue": "Finish with long arms and soft elbows. Keep the same hand and foot positions."},
}


def depth_at(seconds):
    lower, bottom, press, reset = (PHASES[name]["start"] for name in ("lower", "bottom", "press", "reset"))
    if seconds <= lower or seconds >= reset:
        return 0
    if seconds < bottom:
        return blend_amount((seconds - lower) / (bottom - lower))
    if seconds <= press:
        return 1
    return 1 - blend_amount((seconds - press) / (reset - press))


def pose_at(seconds):
    depth = depth_at(seconds)
    central_ankle = foot_at(0, .270, 0, 45)[0]
    spine_length = .540
    thigh_length = .395
    shin_length = .365
    line_length = spine_length + thigh_length + shin_length
    chest_height = 1.077 - .350 * depth
    pitch = asin((chest_height - central_ankle.z) / line_length)
    axis = Vector((0, cos(pitch), sin(pitch)))
    pelvis = central_ankle + axis * (shin_length + thigh_length)
    chest = pelvis + axis * spine_length
    neck = chest + axis * .057
    head = neck + axis * .123
    bones = {
        "Pelvis": (pelvis, pelvis + axis * .170, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + axis * .185, "Neck"),
    }
    for side, sign in (("R", 1), ("L", -1)):
        ankle, foot, sole = foot_at(sign, .270, 0, 45)
        hip = pelvis + RIGHT * (sign * .120)
        knee = ankle + axis * shin_length
        shoulder = chest + RIGHT * (sign * .176)
        wrist = Vector((sign * .205, .727, BENCH_TOP + .044))
        elbow = elbow_at(shoulder, wrist, sign)
        palm = wrist + Vector((sign * .006, .112, -.035))
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, None),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, foot, None),
            f"Toe contact.{side}": (sole, sole + Vector((0, .066, 0)), None),
        })
    return bones


def bench_hand(surface, side, wrist):
    start = len(surface.points)
    planted_hand(surface, side, wrist)
    for point in surface.points[start:]:
        if point.z < BENCH_TOP + .008:
            point.z = BENCH_TOP + .00045


def soften_sleeve_blend(surface):
    # Spread the weighted transition around each shoulder as the sleeves fold.
    for index, bind in enumerate(surface.skin):
        if len(bind) == 2 and bind[0][0] == "Spine" and bind[1][0].startswith("Upper arm."):
            arm, amount = bind[1]
            eased = amount + 1.9 * amount * (1 - amount) * (.5 - amount)
            surface.skin[index] = (("Spine", 1 - eased), (arm, eased))


def add_bench(material):
    upholstery = ("926c52", "b48d6a", "d5b08b")
    frame = ("45515e", "647684", "899ca5")
    caps = ("364149", "546775", "6d8188")
    edge = BENCH_WIDTH / 2
    boxes = [
        ((-edge, BENCH_NEAR, BENCH_TOP - .063), (edge, BENCH_FAR, BENCH_TOP), upholstery),
        ((-.238, .765, .345), (.238, 1.350, .397), frame),
    ]
    for left, right in ((-.267, -.210), (.210, .267)):
        for near, far in ((.773, .830), (1.304, 1.361)):
            boxes.append(((left, near, .032), (right, far, .397), frame))
            boxes.append(((left - .022, near - .026, 0), (right + .022, far + .026, .032), caps))
    add_box_prop("Flat bench", material, boxes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{FILENAME}")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    lower, bottom = (PHASES[name]["start"] for name in ("lower", "bottom"))
    rig = make_rig(lambda _: pose_at((lower + bottom) / 2), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_reference"] = "https://www.nasm.org/resource-center/exercise-library/incline-push-up"
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=bench_hand, shoes=flat_articulated_footwear, connected_hands=True,
                         rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, arm_profile=ARMS_ON_MAT,
                         sleeve_trim={"R": "fabric", "L": "fabric"}, extras=soften_sleeve_blend)
    add_bench(avatar.data.materials[0])
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Incline push-up · four fixed contact points", markers=markers, duration=DURATION)
    camera("Front · head end and raised", (0, 3.08, 2.37), (0, .52, .55), 2.03)
    bpy.context.scene.camera = camera("Side · right and raised", (3.40, .53, 1.11), (0, .53, .58), 2.12)
    camera("Three-quarter · right", (2.43, 2.49, 1.68), (0, .52, .56), 2.12)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
