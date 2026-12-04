#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log fixed parallel-bar dips.

Technique references:
https://assets.crossfit.com/pdfs/seminars/SMERefs/Gymnastics/GymnasticsCourse_SeminarGuide.pdf#page=25
https://www.nsca.com/globalassets/education/tsac-report/tsac-report-46.pdf#page=61
https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/194.yaml
"""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_barbell_rdl import wrapped_hand
from build_dumbbell_bench_press import horizontal_loft
from build_pull_up import eased_phase, sagittal_axis
from build_pushup import RIGHT, ROOT, add_box_prop, animate, camera, export_glb, make_rig
from pushup_avatar import ARM, model_avatar, standing_footwear


MOTION_ID = "oedb-194"
CLIP = "Parallel-bar dips · controlled lower and press"
DURATION, FPS = 5.2, 60
PHASES = {
    "setup": {"start": 0.0, "cue": "Grip both rails and support yourself with straight arms and your feet clear."},
    "lower": {"start": .55, "cue": "Let your chest tip forward as you bend your elbows back. Keep your legs quiet."},
    "hold": {"start": 2.06, "cue": "Pause with your shoulders near elbow height and both hands still."},
    "press": {"start": 2.45, "cue": "Press through both hands to return to straight-arm support."},
    "reset": {"start": 4.63, "cue": "Settle with both feet off the floor before starting the next repetition."},
}
RAIL_X, RAIL_HEIGHT, RAIL_RADIUS = .260, 1.160, .018
RAIL_BACK, RAIL_FRONT = -.75, .40
PALM_REACH, SHOULDER_X = .056, .179
UPPER_ARM, FOREARM = .309, .270
THIGH, SHIN = .395, .365
RAIL_TILT = .26
RAIL_UP = sqrt(1 - RAIL_TILT ** 2)
RAIL_ROLLS = {"Dip rail.R": pi / 2, "Dip rail.L": -pi / 2}


def elbow_at(shoulder, wrist, sign):
    displacement = wrist - shoulder
    distance = displacement.length
    axis = displacement / distance
    along = (UPPER_ARM ** 2 - FOREARM ** 2 + distance ** 2) / (2 * distance)
    # The upper arms travel behind the torso with a small outward bias.
    bend_direction = Vector((sign * .16, -1, 0))
    bend = (bend_direction - axis * bend_direction.dot(axis)).normalized()
    return shoulder + axis * along + bend * sqrt(UPPER_ARM ** 2 - along ** 2)


def pose_at(seconds):
    descent = eased_phase(seconds, PHASES["lower"]["start"], PHASES["hold"]["start"],
                          PHASES["press"]["start"], PHASES["reset"]["start"])
    spine_tilt = 4 + 34 * descent
    spine = sagittal_axis(spine_tilt)
    neutral_y = .015
    neutral_wrist_x = RAIL_X - RAIL_TILT * PALM_REACH
    neutral_rise = sqrt(.5785 ** 2 - (neutral_wrist_x - SHOULDER_X) ** 2 - neutral_y ** 2)
    height = RAIL_HEIGHT + RAIL_UP * PALM_REACH + neutral_rise + (.270 - neutral_rise) * descent
    chest = Vector((0, neutral_y + .275 * descent, height))
    pelvis = chest - spine * .54
    neck = chest + spine * .035
    head = neck + spine * .125

    # Both feet trail together in a fixed bend, so there is no kick at the
    # reversal. The upper arms and torso provide the visible rep motion.
    knee_center = pelvis - spine * THIGH
    ankle_center = knee_center - sagittal_axis(spine_tilt + 20) * SHIN
    shoe_forward = sagittal_axis(111 + 4 * descent)
    shoe_up = Vector((0, -shoe_forward.z, shoe_forward.y))
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
    }
    for side, sign in (("R", 1), ("L", -1)):
        grip = Vector((sign * RAIL_X, 0, RAIL_HEIGHT))
        rail_axis = Vector((sign * RAIL_UP, 0, RAIL_TILT))
        wrist = grip + Vector((-sign * RAIL_TILT, 0, RAIL_UP)) * PALM_REACH
        shoulder = chest + RIGHT * (sign * SHOULDER_X)
        elbow = elbow_at(shoulder, wrist, sign)
        leg_offset = RIGHT * (sign * .096)
        hip, knee, ankle = pelvis + leg_offset, knee_center + leg_offset, ankle_center + leg_offset
        shoe = ankle + shoe_forward * .048 - shoe_up * .055
        bones.update({
            f"Dip rail.{side}": (grip, grip + rail_axis * .12, None),
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, grip, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, shoe + shoe_forward * .117, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + shoe_forward * .066, f"Shoe.{side}"),
        })
    return bones


def wrap_grip(surface, side, wrist):
    wrapped_hand(surface, side, wrist, grip_x=0, wrist_bar_blend=.46,
                 shaft_joint=f"Dip rail.{side}", shaft_radius=RAIL_RADIUS)


def add_rails(surface):
    palette = ("33475a", "566e81", "829cb0", "b3c5d0")
    profile = ((RAIL_BACK, .015), (RAIL_BACK + .007, RAIL_RADIUS),
               (RAIL_FRONT - .007, RAIL_RADIUS), (RAIL_FRONT, .015))
    for side, sign in (("R", -1), ("L", 1)):
        axial_profile = sorted((sign * y, radius) for y, radius in profile)
        horizontal_loft(surface, f"Dip rail.{side}", axial_profile, palette, sides=24)


def add_station(material):
    frame = ("344c62", "233343", "6d8597")
    feet = ("283642", "19242e", "576875")
    collars = ("6a7f8e", "455969", "95acbb")
    boxes = []
    for sign in (-1, 1):
        inside, outside = sorted((RAIL_X * sign - .024, RAIL_X * sign + .024))
        boxes.extend((
            ((inside, -.747, .036), (outside, -.693, RAIL_HEIGHT - .009), frame),
            ((inside - .027, -.827, .008), (outside + .027, .46, .049), feet),
            ((inside - .005, -.753, RAIL_HEIGHT - .077), (outside + .005, -.687, RAIL_HEIGHT - .015), collars),
            ((inside - .035, .335, .001), (outside + .035, .465, .028), feet),
            ((inside - .035, -.832, .001), (outside + .035, -.735, .028), feet),
        ))
    boxes.append(((-.30, -.789, .041), (.30, -.741, .069), frame))
    add_box_prop("Fixed parallel dip station", material, boxes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/parallel-bar-dips.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(lambda _: pose_at(1.38), motion_id=MOTION_ID, rolls=RAIL_ROLLS)
    rig["form_review"] = "Source-referenced original fixed parallel-bar technique illustration"
    rig["coach"] = PHASES
    avatar = model_avatar(
        rig, hands=wrap_grip, shoes=standing_footwear, extras=add_rails,
        connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
        shoulder_smoothing=False, sleeve_trim={"R": "seam", "L": "seam"},
        arm_profile=((.036,.050,.050), (.065,.053,.051), (.090,.054,.052), *ARM[3:]),
    )
    add_station(avatar.data.materials[0])
    animate(rig, pose_at, clip=CLIP, fps=FPS, duration=DURATION, rolls=RAIL_ROLLS,
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()])
    bpy.context.scene.render.resolution_y = bpy.context.scene.render.resolution_x
    camera("Front · centered", (0, 3.80, 1.65), (0, -.10, 1.06), 2.42)
    bpy.context.scene.camera = camera("Side · slightly forward", (3.64, .77, 1.50), (0, -.10, 1.06), 2.42)
    camera("Three-quarter · right", (2.65, 2.89, 1.78), (0, -.10, 1.06), 2.48)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
