#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log strict hanging knee raise.

Technique references:
https://functionalfitness.sport/wp-content/uploads/2026/02/iF3-Movement-Standards-2026.pdf#page=63
https://www.catalystathletics.com/exercise/490/Knees-To-Elbows/
https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/978.yaml
"""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_pull_up import FRAME, add_shaft, add_station, eased_phase, overhand_wrap, sagittal_axis
from build_pushup import RIGHT, ROOT, animate, camera, export_glb, make_rig
from build_scapular_pull_up import pose_at as scapular_pose
from pushup_avatar import ARM, model_avatar, standing_footwear


MOTION_ID = "oedb-978"
CLIP = "Hanging knee raise · controlled lift and pelvic curl"
DURATION, FPS = 5.2, 60
HIP_X, KNEE_X, ANKLE_X = .104, .076, .064
THIGH_LENGTH, SHIN_LENGTH = .395, .365
PHASES = {
    "hang": {"start": 0.0, "cue": "Start in a still overhand hang with long arms, steady shoulders and both legs together."},
    "raise": {"start": .55, "cue": "Bend both knees and lift them together. Keep your shoulders still and your feet off the floor."},
    "curl": {"start": 1.65, "cue": "As your thighs reach horizontal, curl your pelvis up toward your ribs and bring your knees a little higher."},
    "hold": {"start": 2.15, "cue": "Pause briefly with both knees above your hips and your arms still long."},
    "lower": {"start": 2.55, "cue": "Release the tuck and lower both legs slowly. Keep the return as quiet as the lift."},
    "reset": {"start": 4.65, "cue": "Settle back into a still hang before starting the next repetition."},
}

# Keep the hand, wrist, shoulder and head reference from the established
# packed hang. Only the pelvis, lower waist and legs move in this clip.
ACTIVE_HANG = scapular_pose(2.2)
HANG_PELVIS, HANG_PELVIS_TOP, _ = ACTIVE_HANG["Pelvis"]
LUMBAR_PIVOT = HANG_PELVIS + Vector((0, -.006, .166))


def downward_axis(angle):
    angle = radians(angle)
    return Vector((0, sin(angle), -cos(angle)))


def pose_at(seconds):
    lift = eased_phase(seconds, PHASES["raise"]["start"], PHASES["curl"]["start"], 2.90, PHASES["reset"]["start"])
    tuck = eased_phase(seconds, PHASES["curl"]["start"], PHASES["hold"]["start"], PHASES["lower"]["start"], 3.55)
    rotation = Quaternion(RIGHT, radians(24 * tuck))
    pelvis = LUMBAR_PIVOT + rotation @ (HANG_PELVIS - LUMBAR_PIVOT)
    pelvis_axis = rotation @ (HANG_PELVIS_TOP - HANG_PELVIS)
    bones = ACTIVE_HANG.copy()
    bones["Pelvis"] = pelvis, pelvis + pelvis_axis, None

    thigh_angle = 4 + 86 * lift + 23 * tuck
    knee_bend = 7 + 78 * lift + 12 * tuck
    thigh = downward_axis(thigh_angle) * sqrt(THIGH_LENGTH ** 2 - (HIP_X - KNEE_X) ** 2)
    shin = downward_axis(thigh_angle - knee_bend) * sqrt(SHIN_LENGTH ** 2 - (KNEE_X - ANKLE_X) ** 2)
    shoe_forward = sagittal_axis(111 + 2 * lift - 4 * tuck)
    shoe_up = Vector((0, -shoe_forward.z, shoe_forward.y))

    for side, sign in (("R", 1), ("L", -1)):
        hip = pelvis + RIGHT * (sign * HIP_X)
        knee = pelvis + thigh + RIGHT * (sign * KNEE_X)
        ankle = pelvis + thigh + shin + RIGHT * (sign * ANKLE_X)
        shoe = ankle + shoe_forward * .048 - shoe_up * .055
        toe = shoe + shoe_forward * .117
        bones.update({
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + shoe_forward * .066, f"Shoe.{side}"),
        })
    return bones


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/hanging-knee-raise.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(lambda _: pose_at(1.10), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=overhand_wrap, shoes=standing_footwear, extras=add_shaft,
                          connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                          sleeve_trim={"R": "seam", "L": "seam"}, shirt_options={"blend": (.01, .225)},
                          arm_profile=((.036,.050,.050), (.065,.053,.051), (.090,.054,.052), *ARM[3:]))
    add_station(avatar.data.materials[0])
    # Keep the uprights behind the athlete so they cannot mask the
    # forward knee and foot path from the primary Side view.
    bpy.data.objects[FRAME].rotation_euler.z = pi
    animate(rig, pose_at, clip=CLIP, fps=FPS, duration=DURATION,
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()])
    bpy.context.scene.render.resolution_y = bpy.context.scene.render.resolution_x
    camera("Front · centered", (0, 4.27, 1.42), (0, .05, 1.24), 2.83)
    bpy.context.scene.camera = camera("Side · slightly forward", (4.22, 1.03, 1.42), (0, .13, 1.24), 2.84)
    camera("Three-quarter · right", (2.99, 3.58, 1.56), (0, .10, 1.24), 2.91)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
