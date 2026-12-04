#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log strict hanging leg raise."""

import argparse
from math import pi, radians, sqrt
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_hanging_knee_raise import (
    ACTIVE_HANG, ANKLE_X, HANG_PELVIS, HANG_PELVIS_TOP, HIP_X, KNEE_X, LUMBAR_PIVOT,
    SHIN_LENGTH, THIGH_LENGTH, downward_axis,
)
from build_pull_up import FRAME, add_shaft, add_station, eased_phase, overhand_wrap, sagittal_axis
from build_pushup import RIGHT, ROOT, animate, camera, export_glb, make_rig
from pushup_avatar import ARM, model_avatar, standing_footwear


MOTION_ID = "oedb-283"
FILENAME = "hanging-leg-raise.glb"
DURATION, FPS = 5.2, 60
PHASES = {
    "hang": {"start": 0.0, "cue": "Hold a fixed bar with a closed overhand grip. Settle into a still hang with long arms and both legs together."},
    "raise": {"start": .50, "cue": "Raise both legs together from your hips. Keep your knees nearly straight and your shoulders still."},
    "hold": {"start": 2.10, "cue": "Pause with both legs about level with your hips and your trunk close to vertical."},
    "lower": {"start": 2.65, "cue": "Lower both legs slowly, keeping the same slight bend in your knees."},
    "reset": {"start": 4.70, "cue": "Let your legs come to a full stop before the next raise."},
}
FORM_SOURCES = (
    "https://www.nsca.com/globalassets/education/nsca-coach/nsca-coach-7.1.pdf#page=25",
    "https://www.tbs.marines.mil/Portals/230/Force%20Fitness%20Exercise%20Guidebook.pdf#page=20",
)


def pose_at(seconds):
    lift = eased_phase(seconds, *(PHASES[phase]["start"] for phase in ("raise", "hold", "lower", "reset")))
    # Keep the trunk steady and let the pelvis tip only slightly at the finish.
    rotation = Quaternion(RIGHT, radians(5 * lift * lift))
    pelvis = LUMBAR_PIVOT + rotation @ (HANG_PELVIS - LUMBAR_PIVOT)
    pelvis_axis = rotation @ (HANG_PELVIS_TOP - HANG_PELVIS)
    bones = ACTIVE_HANG.copy()
    bones["Pelvis"] = pelvis, pelvis + pelvis_axis, None

    thigh_angle = 4 + 88.5 * lift
    knee_bend = 5.5
    thigh = downward_axis(thigh_angle) * sqrt(THIGH_LENGTH ** 2 - (HIP_X - KNEE_X) ** 2)
    shin = downward_axis(thigh_angle - knee_bend) * sqrt(SHIN_LENGTH ** 2 - (KNEE_X - ANKLE_X) ** 2)
    # Follow the shin's forward arc so the ankle keeps a relaxed angle.
    shoe_forward = sagittal_axis(111 - 85 * lift)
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
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations" / FILENAME)
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(lambda _: pose_at(1.25), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_sources"] = list(FORM_SOURCES)
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=overhand_wrap, shoes=standing_footwear, extras=add_shaft,
                          connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                          sleeve_trim={"R": "seam", "L": "seam"}, shirt_options={"blend": (.01, .225)},
                          arm_profile=((.036, .050, .050), (.065, .053, .051), (.090, .054, .052), *ARM[3:]))
    add_station(avatar.data.materials[0])
    bpy.data.objects[FRAME].rotation_euler.z = pi
    animate(rig, pose_at, clip="Hanging leg raise · straight-leg lift and return", fps=FPS, duration=DURATION,
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()])
    bpy.context.scene.render.resolution_y = bpy.context.scene.render.resolution_x
    camera("Front · centered", (0, 4.27, 2.15), (0, .13, 1.24), 2.83)
    bpy.context.scene.camera = camera("Side · slightly forward", (4.22, 1.07, 1.50), (0, .20, 1.24), 2.84)
    camera("Three-quarter · right", (2.99, 3.58, 1.79), (0, .22, 1.24), 2.91)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
