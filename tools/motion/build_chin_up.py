#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original straight-bar Chin-Up with a closed underhand grip.

Pinned exercise definition:
https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/152.yaml
Form reference:
https://www.acefitness.org/resources/everyone/exercise-library/190/chin-ups/
"""

import argparse
from math import pi, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_pull_up import (
    BAR, BAR_CENTER, FORWARD, PALM_REACH, UP, add_shaft, add_station, eased_phase,
    overhand_wrap as wrap_in_local_axes, sagittal_axis,
)
from build_pushup import RIGHT, ROOT, animate, camera, export_glb, make_rig, standing_footwear
from pushup_avatar import model_avatar


MOTION_ID = "chin-up"
DURATION = 5.6
FPS = 20
GRIP_X = .181
# Rotate the palm and forearm together. The thumb now closes on the outer
# side of the shaft and the pads face the lifter through the fork of the grip.
ROLLS = {f"{name}.{side}": pi for name in ("Forearm", "Palm") for side in "RL"}
PHASES = {
    "hang": {"start": 0.0, "cue": "Hang with palms toward you and thumbs wrapped around the bar."},
    "set": {"start": .40, "cue": "Brace your middle and draw your shoulders slightly down."},
    "pull": {"start": .85, "cue": "Drive both elbows down in front of your ribs and keep your legs quiet."},
    "top": {"start": 2.25, "cue": "Pause with your chin just above the bar and your neck relaxed."},
    "lower": {"start": 2.75, "cue": "Lower slowly until your arms extend overhead again."},
    "reset": {"start": 5.10, "cue": "Settle in the hang before pulling again."},
}


def gripping_arm(shoulder, grip):
    # Treat forearm and palm as one straight link to the fixed bar. The
    # forward elbow bend stays in the same sagittal plane as the wrist.
    upper, lower = .309, .270 + PALM_REACH
    span = grip - shoulder
    length = span.length
    direction = span / length
    along = (upper**2 - lower**2 + length**2) / (2 * length)
    front = direction.cross(RIGHT).normalized()
    elbow = shoulder + direction * along + front * sqrt(upper**2 - along**2)
    wrist = elbow + (grip - elbow).normalized() * .270
    return elbow, wrist


def pose_at(seconds):
    set_start, pull, top, lower, reset = (PHASES[key]["start"] for key in ("set", "pull", "top", "lower", "reset"))
    rise = eased_phase(seconds, pull, top, lower, reset)
    girdle = eased_phase(seconds, set_start, pull, 4.60, reset)
    pelvis = Vector((0, -.030 - .020 * rise, 1.245 + .045 * girdle + .560 * rise))
    spine = sagittal_axis(-3 - 10 * rise)
    chest = pelvis + spine * .54
    neck = chest + spine * .035
    head = neck + spine * .125
    shoe_axis = sagittal_axis(110)
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
        BAR: (BAR_CENTER, BAR_CENTER + FORWARD * .10, None),
    }
    for side, sign in (("R", 1), ("L", -1)):
        shoulder = chest + Vector((sign * GRIP_X, -.010 - .016 * girdle - .010 * rise, .037 - .037 * girdle - .022 * rise))
        grip = BAR_CENTER + RIGHT * (sign * GRIP_X)
        elbow, wrist = gripping_arm(shoulder, grip)

        hip = pelvis + RIGHT * (sign * .104)
        knee = hip + sagittal_axis(176) * .395
        ankle = knee + sagittal_axis(185) * .365
        shoe = ankle + FORWARD * .051 - UP * .053
        toe = shoe + shoe_axis * .117
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, grip, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + shoe_axis * .066, f"Shoe.{side}"),
        })
    return bones


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/chin-up.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bind_time = (PHASES["pull"]["start"] + PHASES["top"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(bind_time), motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    avatar = model_avatar(
        rig, hands=wrap_in_local_axes, shoes=standing_footwear, rounded_elbows=True, rounded_knees=True,
        ankle_cuffs=True, sleeve_trim={"R": "seam", "L": "seam"}, extras=add_shaft, connected_hands=True,
        shoulder_smoothing=False,
    )
    add_station(avatar.data.materials[0])
    animate(rig, pose_at, clip="Chin-up · closed underhand grip and controlled return", rolls=ROLLS, fps=FPS,
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()], duration=DURATION)
    camera("Front · hanging grip", (0, 4.21, 1.27), (0, .04, 1.27), 2.82)
    bpy.context.scene.camera = camera("Side · right", (4.30, .12, 1.30), (0, .12, 1.27), 2.82)
    camera("Three-quarter · right front", (2.50, 3.78, 1.52), (0, .05, 1.29), 2.82)

    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
