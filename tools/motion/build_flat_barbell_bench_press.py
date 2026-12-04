#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log flat barbell bench press."""

import argparse
from math import pi, sqrt
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_barbell_rdl import BAR, add_barbell
from build_dumbbell_bench_press import (
    BENCH, GRIP_REACH, PAD_HEIGHT, PRESS_SHIRT, ROLLS, pose_at as supported_pose, press_hand,
)
from build_pushup import ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig
from pushup_avatar import ARM, flat_standing_footwear, model_avatar


MOTION_ID = "oedb-73"
FILENAME = "flat-barbell-bench-press.glb"
RACK = "Fixed bench rack and safeties"
DURATION = 5
FPS = 60
GRIP_X = .320
UPPER_ARM = .309
FOREARM = .260
TOP = Vector((0, .340, 1.185))
BOTTOM = Vector((0, .158, .733))
PHASES = {
    "setup": {"start": 0.0, "cue": "Plant both feet on the floor. Keep your head, upper back and hips on the bench."},
    "lower": {"start": .4, "cue": "With your thumbs around the bar, lower it slowly toward the middle of your chest."},
    "bottom": {"start": 2.2, "cue": "Pause at a depth you can control. Keep both wrists steady."},
    "press": {"start": 2.6, "cue": "Press the bar up and slightly back over your shoulders."},
    "reset": {"start": 4.4, "cue": "Finish with the bar level and both feet planted."},
}


def lower_amount(time):
    down, bottom, press, finish = (PHASES[name]["start"] for name in ("lower", "bottom", "press", "reset"))
    if time <= down or time >= finish:
        return 0
    if time < bottom:
        return blend_amount((time - down) / (bottom - down))
    if time < press:
        return 1
    return 1 - blend_amount((time - press) / (finish - press))


def arm_at(shoulder, bar, sign, lower):
    grip = bar + Vector((sign * GRIP_X, 0, 0))
    elbow_x = sign * (.245 + lower * .106)
    # Solve the two bone lengths in the sagittal plane after accounting for
    # their lateral components. The fixed hand width leaves both wrists free
    # to follow the pitch of the forearms around the straight shaft.
    upper_planar = sqrt(UPPER_ARM**2 - (elbow_x - shoulder.x)**2)
    forearm_planar = sqrt(FOREARM**2 - (grip.x - elbow_x)**2)
    reach = forearm_planar + GRIP_REACH
    dy, dz = grip.y - shoulder.y, grip.z - shoulder.z
    distance = sqrt(dy**2 + dz**2)
    along = (upper_planar**2 - reach**2 + distance**2) / (2 * distance)
    radius = sqrt(upper_planar**2 - along**2)
    elbow = Vector((
        elbow_x,
        shoulder.y + (dy * along - dz * radius) / distance,
        shoulder.z + (dz * along + dy * radius) / distance,
    ))
    hand_axis = Vector((0, grip.y - elbow.y, grip.z - elbow.z)).normalized()
    wrist = grip - hand_axis * GRIP_REACH
    return elbow, wrist, grip


def pose_at(seconds):
    lower = lower_amount(seconds)
    bar = TOP.lerp(BOTTOM, lower)
    bones = supported_pose(0)
    for side, sign in (("R", 1), ("L", -1)):
        upper = f"Upper arm.{side}"
        lower_arm = f"Forearm.{side}"
        palm = f"Palm.{side}"
        shoulder = bones[upper][0]
        elbow, wrist, grip = arm_at(shoulder, bar, sign, lower)
        bones[upper] = shoulder, elbow, "Spine"
        bones[lower_arm] = elbow, wrist, upper
        bones[palm] = wrist, grip, lower_arm
        del bones[f"Grip weight.{side}"]
    bones[BAR] = bar, bar + Vector((0, .1, 0)), None
    return bones


def fit_supports_and_add_barbell(surface):
    fixed_torso = {"Pelvis", "Spine", "Neck", "Head"}
    for index, (point, bind) in enumerate(zip(surface.points, surface.skin, strict=True)):
        if point.z < PAD_HEIGHT + .002 and all(name in fixed_torso for name, _ in bind):
            surface.points[index].z = PAD_HEIGHT + .0002
        elif bind == (("Spine", 1),) and point.z > .579:
            # Give the supported torso some rib-cage depth without moving
            # the shoulders, the lumbar gap or the rear bench contacts.
            rib = blend_amount(max(0, 1 - abs(point.y - .16) / .205))
            front = blend_amount(min(1, (point.z - .579) / .100))
            surface.points[index].z += .029 * rib * front
    add_barbell(surface)


def add_station(material):
    upholstery = ("355448", "4f7368", "789488")
    frame = ("43515f", "596d78", "8ca0a8")
    bolts = ("7e3c2c", "a65437", "d77b51")
    add_box_prop(BENCH, material, (
        ((-.160, -.294, .401), (.160, .767, PAD_HEIGHT), upholstery),
        ((-.108, -.263, .371), (.108, .737, .400), frame),
        ((-.051, -.199, .034), (.051, -.105, .373), frame),
        ((-.051, .565, .034), (.051, .659, .373), frame),
        ((-.225, -.221, .000), (.225, -.085, .034), frame),
        ((-.225, .545, .000), (.225, .682, .034), frame),
    ))
    racks = []
    for sign in (-1, 1):
        x = sign * .570
        racks.extend((
            ((x - .028, .578, .030), (x + .028, .640, 1.29), frame),
            ((x - .048, -.125, 0), (x + .048, .745, .034), frame),
            ((x - .023, -.054, .657), (x + .023, .579, .688), frame),
            ((x - .023, -.068, .657), (x + .023, -.050, .705), bolts),
            ((x - .029, .510, 1.124), (x + .029, .592, 1.149), frame),
            ((x - .029, .510, 1.148), (x + .029, .527, 1.180), bolts),
        ))
    add_box_prop(RACK, material, racks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{FILENAME}")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    middle = (PHASES["lower"]["start"] + PHASES["bottom"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(middle), motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    avatar = model_avatar(
        rig, hands=press_hand, shoes=flat_standing_footwear, extras=fit_supports_and_add_barbell,
        connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
        shirt_profile=PRESS_SHIRT, shirt_options={"shoulder_starts": {"R": 8, "L": 17}},
        trouser_sides="LR", pelvis_depth=.108, hair_depth=.043, shoulder_smoothing=False,
        sleeve_trim={"R": "fabric", "L": "fabric"},
        arm_profile=((.036,.052,.049), (.074,.055,.052), *ARM[1:]),
    )
    add_station(avatar.data.materials[0])
    animate(rig, pose_at, clip="Flat barbell bench press · controlled descent", rolls=ROLLS,
            duration=DURATION, fps=FPS, markers=[(phase["start"], name.title()) for name, phase in PHASES.items()])
    front = camera("Overhead · bench press", (0, -.035, 3.75), (0, -.035, .68), 2.25)
    front.rotation_euler = (front.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right", (3.3, -.035, .65), (0, -.035, .65), 2.13)
    camera("Three-quarter · right foot end", (2.35, -1.60, 2.1), (0, -.035, .59), 2.37)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())


if __name__ == "__main__":
    main()
