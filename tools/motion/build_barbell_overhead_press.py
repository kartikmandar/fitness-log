#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log strict standing barbell press.

Technique references:
https://www.crossfit.com/essentials/the-shoulder-press
https://www.crossfit.com/essentials/bar-path-in-the-press
https://www.crossfit.com/cf-seminars/CertRefs/CF_Manual_v4.pdf#page=43
https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/687.yaml
"""

import argparse
from functools import partial
from math import cos, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_barbell_rdl import BAR, add_barbell
from build_dumbbell_bench_press import GRIP_REACH, press_hand
from build_pushup import RIGHT, ROOT, animate, camera, export_glb, make_rig
from pushup_avatar import ARM, STANDING_SHIRT, build_shirt, flat_standing_footwear, model_avatar, smoothstep


MOTION_ID = "oedb-687"
CLIP = "Barbell overhead press · strict standing"
DURATION, FPS = 5.2, 60
GRIP_X, SHOULDER_X, STANCE_X = .262, .194, .106
UPPER_ARM, FOREARM = .309, .270
REACH = UPPER_ARM + FOREARM + GRIP_REACH
RACK_DEPTH, RACK_HEIGHT = .124, 1.465
MIDFOOT_DEPTH = .058
PHASES = {
    "setup": {"start": 0.0, "cue": "Start with the bar at the fronts of your shoulders. Grip just outside your shoulders and plant both feet."},
    "press": {"start": .55, "cue": "Brace and keep your hips and knees still. Draw your chin back slightly and press the bar close past your face."},
    "lockout": {"start": 2.05, "cue": "Bring your head through as the bar clears it. Finish tall with straight arms and the bar above midfoot."},
    "lower": {"start": 2.40, "cue": "Move your chin back to let the bar pass. Lower it under control to the fronts of your shoulders."},
    "reset": {"start": 4.60, "cue": "Settle the bar back onto the shoulders and keep both feet planted before the next press."},
}
PRESS_SHIRT = STANDING_SHIRT[:6] + (
    (.512, .177, .108), (.556, .177, .097), (.590, .096, .064), (.616, .047, .044),
)


def shift(start, end, amount):
    return start + (end - start) * amount


def axis(angle):
    angle = radians(angle)
    return Vector((0, sin(angle), cos(angle)))


TRUNK = axis(1.5)
ANKLE = Vector((0, 0, .107))
KNEE = ANKLE + axis(2) * .365
PELVIS = KNEE + axis(-3) * .395
CHEST = PELVIS + TRUNK * .540
NECK = CHEST + TRUNK * .039


def press_progress(seconds):
    press, top, lower, settled = (PHASES[key]["start"] for key in ("press", "lockout", "lower", "reset"))
    if seconds < top:
        return smoothstep((seconds - press) / (top - press))
    return 1 - smoothstep((seconds - lower) / (settled - lower))


def shoulder_at(progress, sign):
    # Shoulder elevation and upward rotation accompany the overhead reach,
    # without translating the spine, pelvis or legs.
    elevation = smoothstep((progress - .26) / .64)
    return CHEST + Vector((sign * (SHOULDER_X - .009 * elevation), shift(-.038, .013, elevation),
                           shift(-.027, .025, elevation)))


def lockout_height():
    shoulder = shoulder_at(1, 1)
    depth = MIDFOOT_DEPTH - shoulder.y
    width = GRIP_X - shoulder.x
    # Keep a nearly straight elbow without modeling joint hyperextension.
    return shoulder.z + sqrt((REACH - .0006) ** 2 - depth ** 2 - width ** 2)


LOCKOUT_HEIGHT = lockout_height()


def bar_at(progress):
    near_face = smoothstep((progress - .045) / .43)
    past_head = smoothstep((progress - .58) / .25)
    depth = shift(shift(RACK_DEPTH, .087, near_face), MIDFOOT_DEPTH, past_head)
    return Vector((0, depth, shift(RACK_HEIGHT, LOCKOUT_HEIGHT, progress)))


def head_at(progress):
    retract = smoothstep((progress - .025) / .28) * (1 - smoothstep((progress - .55) / .19))
    through = smoothstep((progress - .55) / .34)
    neck_axis = axis(1.5 - 17 * retract + 6 * through)
    head_axis = axis(1.5 - 4 * retract + 2 * through)
    return NECK + neck_axis * .125, head_axis


def arm_at(shoulder, grip, sign, progress):
    # Solve both bone lengths against the real grip. The elbow starts
    # under the shaft and travels outward as the bar clears the face.
    target = grip - shoulder
    distance = target.length
    line = target.normalized()
    toward_face = Vector((0, line.z, -line.y)).normalized()
    toward_side = (RIGHT * sign - line * (sign * line.x)).normalized()
    elbow_plane = radians(8 + 32 * smoothstep((progress - .06) / .61))
    bend = toward_face * cos(elbow_plane) + toward_side * sin(elbow_plane)
    forearm_to_grip = FOREARM + GRIP_REACH
    along = (UPPER_ARM ** 2 - forearm_to_grip ** 2 + distance ** 2) / (2 * distance)
    elbow = shoulder + line * along + bend * sqrt(UPPER_ARM ** 2 - along ** 2)
    hand_axis = (grip - elbow).normalized()
    return elbow, grip - hand_axis * GRIP_REACH, hand_axis


def pose_at(seconds):
    progress = press_progress(seconds)
    bar = bar_at(progress)
    head, head_axis = head_at(progress)
    bones = {
        "Pelvis": (PELVIS, PELVIS + TRUNK * .17, None),
        "Spine": (PELVIS, CHEST, "Pelvis"),
        "Neck": (NECK, head, "Spine"),
        "Head": (head, head + head_axis * .185, "Neck"),
    }

    for side, sign in (("R", 1), ("L", -1)):
        offset = RIGHT * (sign * STANCE_X)
        shoe = offset + Vector((0, .048, .026))
        toe = shoe + Vector((0, .121, .008))
        shoulder = shoulder_at(progress, sign)
        grip = bar + RIGHT * (sign * GRIP_X)
        elbow, wrist, hand_axis = arm_at(shoulder, grip, sign, progress)
        if side == "R":
            # The shaft remains level while its cylinder and both wrapped
            # hands roll about the transverse axis as the elbows turn.
            shaft_pitch = Vector((0, hand_axis.y, hand_axis.z)).normalized()
            bones[BAR] = bar, bar + shaft_pitch * .1, None
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, grip, f"Forearm.{side}"),
            f"Thigh.{side}": (PELVIS + offset, KNEE + offset, "Pelvis"),
            f"Shin.{side}": (KNEE + offset, ANKLE + offset, f"Thigh.{side}"),
            f"Shoe.{side}": (ANKLE + offset, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + Vector((0, .066, 0)), None),
        })
    return bones


def build_press_shirt(surface, profile, **options):
    first = len(surface.points)
    openings = build_shirt(surface, profile, **options)
    frame = surface.basis("Spine")
    local_coordinates = frame.inverted()
    # Shape the anterior deltoids into a shallow shelf on either side of
    # the upper chest. Modify the shirt before attaching the sleeves.
    for index in range(first, len(surface.points)):
        local = local_coordinates @ surface.points[index]
        if abs(local.y - .556) > .0001 or local.z >= 0:
            continue
        x = abs(local.x)
        deltoid = smoothstep((x - .115) / .026) * (1 - smoothstep((x - .150) / .036))
        local.y += .0314 * deltoid
        local.z = shift(local.z, -.116, deltoid)
        surface.points[index] = frame @ local
    return openings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/barbell-overhead-press.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(lambda _: pose_at(1.30), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    hands = partial(press_hand, shaft_joint=BAR, grip_x=GRIP_X)
    model_avatar(rig, hands=hands, shoes=flat_standing_footwear, connected_hands=True,
                 extras=partial(add_barbell, plate_radius=.137), rounded_elbows=True, rounded_knees=True,
                 ankle_cuffs=True, shirt_builder=build_press_shirt, shirt_profile=PRESS_SHIRT,
                 shirt_options={"shoulder_starts": {"R": 17, "L": 8}},
                 sleeve_trim={"R": "fabric", "L": "fabric"}, shoulder_smoothing=False,
                 arm_profile=((.036,.052,.049), (.074,.055,.052), *ARM[1:]))
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip=CLIP, markers=markers, duration=DURATION, fps=FPS)
    bpy.context.scene.render.resolution_y = bpy.context.scene.render.resolution_x
    camera("Front · centered", (0, 4.00, 1.34), (0, .025, 1.075), 2.45)
    bpy.context.scene.camera = camera("Side · slightly forward", (3.40, 1.37, 1.35), (0, .025, 1.075), 2.45)
    camera("Three-quarter · right", (2.65, 3.03, 1.50), (0, .025, 1.075), 2.45)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
