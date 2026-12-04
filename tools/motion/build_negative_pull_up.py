#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Export one step-assisted setup and eccentric overhand pull-up."""

import argparse
from math import sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_pull_up import BAR, FORWARD, UP, add_shaft, add_station, gripping_arm, overhand_wrap, pose_at as pull_up_pose, sagittal_axis
from build_pushup import RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig, standing_footwear
from pushup_avatar import model_avatar


MOTION_ID = "fitnesslog-negative-pull-up"
FILENAME = "negative-pull-up.glb"
FORM_REFERENCE = "https://www.acefitness.org/resources/pros/expert-articles/6467/fast-and-efficient-upper-body-training/"
DURATION = 6.0
STEP = "Stable start platform"
STEP_TOP = 1.113
STEP_NEAR = .17
FRONT_CAMERA = "Front · step and overhand grip"
SIDE_CAMERA = "Side · step and descent"
PHASES = {
    "setup": {"start": 0, "cue": "Start on a stable platform with your chin above the bar. Close an overhand grip just outside your shoulders."},
    "release": {"start": .70, "cue": "Shift your weight to your hands and bring your feet clear of the platform. Keep your body steady."},
    "lower": {"start": 1.82, "cue": "Lower slowly as your elbows open. Keep your neck neutral and your legs quiet."},
    "hang": {"start": 5.0, "cue": "Finish with straight arms and no swing. Use the platform to set up the next rep."},
}


def ease(seconds, first, last):
    return blend_amount(max(0, min(1, (seconds - first) / (last - first))))


def knee_at(hip, ankle):
    reach = ankle - hip
    distance = reach.length
    axis = reach / distance
    thigh, shin = .395, .365
    along = (thigh ** 2 - shin ** 2 + distance ** 2) / (2 * distance)
    offset = sqrt(thigh ** 2 - along ** 2)
    return hip + axis * along + RIGHT.cross(axis).normalized() * offset


def lower_pose(seconds, lower, hang):
    # Keep the original overhand descent and finish nearer full elbow
    # extension with a small additional body drop. Re-solve both arms at
    # the fixed grips so that the painted hands stay on the bar.
    progress = min(1, (seconds - lower) / (hang - lower))
    pose = pull_up_pose(2.62 + (4.72 - 2.62) * progress)
    finish = 4.45
    if seconds <= finish:
        return pose
    extension = UP * (.005 * ease(seconds, finish, hang))
    for name, (start, end, parent) in pose.items():
        if name != BAR:
            pose[name] = (start - extension, end - extension, parent)
    for side in "RL":
        upper, forearm, hand = (f"{name}.{side}" for name in ("Upper arm", "Forearm", "Palm"))
        shoulder, prior_elbow, _ = pose[upper]
        grip = pose[hand][1] + extension
        elbow, wrist = gripping_arm(shoulder, grip, prior_elbow.x)
        pose.update({upper: (shoulder, elbow, "Spine"), forearm: (elbow, wrist, upper), hand: (wrist, grip, forearm)})
    return pose


def pose_at(seconds):
    lower, hang = (PHASES[name]["start"] for name in ("lower", "hang"))
    if seconds >= lower:
        return lower_pose(seconds, lower, hang)

    pose = pull_up_pose(2.62)
    lift = ease(seconds, PHASES["release"]["start"], 1.04)
    clear = ease(seconds, 1.04, 1.54)
    settle = ease(seconds, 1.54, lower)
    shoe_axis = sagittal_axis(90 + 20 * settle)
    for side in "RL":
        thigh, shin, foot, contact = (f"{name}.{side}" for name in ("Thigh", "Shin", "Shoe", "Toe contact"))
        hip = pose[thigh][0]
        hanging = pose[contact][0]
        shoe = Vector((hip.x, .307, STEP_TOP + .026 + .055 * lift))
        shoe.y += (hanging.y - shoe.y) * clear
        shoe.z += (hanging.z - shoe.z) * settle
        ankle = shoe - FORWARD * .051 + UP * .053
        knee = knee_at(hip, ankle)
        pose.update({
            thigh: (hip, knee, "Pelvis"),
            shin: (knee, ankle, thigh),
            foot: (ankle, shoe + shoe_axis * .117, shin),
            contact: (shoe, shoe + shoe_axis * .066, foot),
        })
    return pose


def add_platform(material):
    tread = ("856244", "ad8055", "c99e71")
    frame = ("34464e", "536670", "788f96")
    pad = ("28373d", "45565e", "63777e")
    boxes = []
    # A wide four-tread platform has broad textured treads and feet. Its
    # open lower frame also clears the pull-up station's low cross-member.
    for near, far, top in ((STEP_NEAR, .64, STEP_TOP), (.61, .88, .835), (.85, 1.12, .558), (1.09, 1.38, .28)):
        boxes.append(((-.34, near, top - .049), (.34, far, top), tread))
        for left, right in ((-.315, -.267), (.267, .315)):
            boxes.append(((left, near + .027, .028), (right, near + .079, top - .049), frame))
            boxes.append(((left, far - .079, .028), (right, far - .027, top - .049), frame))
            boxes.append(((left - .034, near, 0), (right + .034, far, .028), pad))
    add_box_prop(STEP, material, boxes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations" / FILENAME)
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_reference"] = FORM_REFERENCE
    rig["coach"] = PHASES
    rig["loop_cut"] = "The finish cuts to the supported setup. One clip represents one controlled descent."
    avatar = model_avatar(rig, hands=overhand_wrap, shoes=standing_footwear, rounded_elbows=True,
                          sleeve_trim={"R": "seam", "L": "seam"}, extras=add_shaft, connected_hands=True)
    material = avatar.data.materials[0]
    add_station(material)
    add_platform(material)
    animate(rig, pose_at, clip="Negative pull-up · step setup and controlled descent",
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()], duration=DURATION)
    camera(FRONT_CAMERA, (0, 4.60, 2.32), (0, .21, 1.25), 2.84)
    bpy.context.scene.camera = camera(SIDE_CAMERA, (4.45, .94, 1.47), (0, .25, 1.28), 2.92)
    camera("Three-quarter · right", (3.2, 3.8, 2.47), (0, .25, 1.25), 2.93)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
