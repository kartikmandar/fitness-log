#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log bodyweight single-leg RDL.

Technique references:
https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/1388.yaml
https://www.acefitness.org/resources/everyone/exercise-library/329/single-leg-romanian-deadlift/
https://hortonbarbell.com/bodyweight-single-leg-rdl/
"""

import argparse
from math import cos, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_pull_up import eased_phase
from build_pushup import RIGHT, ROOT, animate, camera, export_glb, make_rig, relaxed_hand
from pushup_avatar import ARM, flat_standing_footwear, model_avatar


MOTION_ID = "oedb-1388"
CLIP = "Bodyweight single-leg Romanian deadlift · alternate stance legs"
HALF, FPS = 5.2, 60
DURATION = 2 * HALF
THIGH, SHIN = .395, .365
HIP_X, ANKLE_X = .100, .119
ANKLE_HEIGHT, TOE_OUT = .107, radians(5)
FLOOR_UP = Vector((0, 0, 1))
FORWARD = Vector((0, 1, 0))
PHASES = {
    "setup": {"start": 0.0, "cue": "Start tall with both feet flat and your arms relaxed."},
    "balance_right": {"start": .42, "cue": "Shift onto your right foot. Soften your right knee, then float your left foot off the floor."},
    "hinge_right": {"start": 1.15, "cue": "Send your hips back as your chest tips forward and your left leg reaches behind you."},
    "hold_right": {"start": 2.45, "cue": "Keep your hips level and facing the floor, your back long, and your right heel and forefoot down."},
    "return_right": {"start": 2.80, "cue": "Stand tall through your right foot while your left foot stays off the floor."},
    "replant_right": {"start": 4.12, "cue": "Set your left foot back beside your right foot before changing sides."},
    "balance_left": {"start": 5.62, "cue": "Shift onto your left foot. Soften your left knee, then float your right foot off the floor."},
    "hinge_left": {"start": 6.35, "cue": "Send your hips back as your chest tips forward and your right leg reaches behind you."},
    "hold_left": {"start": 7.65, "cue": "Keep your hips level and facing the floor, your back long, and your left heel and forefoot down."},
    "return_left": {"start": 8.00, "cue": "Stand tall through your left foot while your right foot stays off the floor."},
    "replant_left": {"start": 9.32, "cue": "Set your right foot back beside your left foot before the next repetition."},
}


def leg_reach(flexion):
    return sqrt(THIGH ** 2 + SHIN ** 2 + 2 * THIGH * SHIN * cos(radians(flexion)))


def knee_between(hip, ankle, knee_direction):
    displacement = hip - ankle
    distance = displacement.length
    axis = displacement.normalized()
    bend = (knee_direction - axis * knee_direction.dot(axis)).normalized()
    projection = (SHIN ** 2 - THIGH ** 2 + distance ** 2) / (2 * distance)
    return ankle + axis * projection + bend * sqrt(SHIN ** 2 - projection ** 2)


def floor_ankle(sign):
    return Vector((sign * ANKLE_X, 0, ANKLE_HEIGHT))


def shoe_axes(sign, down_pitch):
    floor_forward = Vector((sign * sin(TOE_OUT), cos(TOE_OUT), 0))
    pitch = radians(down_pitch)
    return (floor_forward * cos(pitch) - FLOOR_UP * sin(pitch),
            floor_forward * sin(pitch) + FLOOR_UP * cos(pitch))


def pose_at(seconds):
    lead = 1 if seconds < HALF else -1
    local = seconds if lead == 1 else seconds - HALF
    shift = eased_phase(local, .42, .80, 4.61, 5.10)
    lift = eased_phase(local, .80, 1.12, 4.12, 4.60)
    hinge = eased_phase(local, 1.15, 2.45, 2.80, 4.12)
    standing_ankle = floor_ankle(lead)
    pelvis_x = lead * .103 * shift
    pelvis_y = .012 - .155 * hinge
    front_hip_x = pelvis_x + lead * HIP_X
    leg_span = leg_reach(14 + 5.5 * hinge)
    pelvis_height = ANKLE_HEIGHT + sqrt(leg_span ** 2 - (standing_ankle.x - front_hip_x) ** 2 - pelvis_y ** 2)
    pelvis = Vector((pelvis_x, pelvis_y, pelvis_height))
    torso_angle = radians(2 + 73 * hinge)
    spine = Vector((0, sin(torso_angle), cos(torso_angle)))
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
        hip = pelvis + RIGHT * (sign * HIP_X)
        ankle = floor_ankle(sign)
        if sign == lead:
            shoe_pitch = 0
            # Keep the working knee tracking toward its toes as the torso balances over the foot.
            knee_direction = FORWARD - RIGHT * (lead * .38 * shift)
        else:
            # First float the rear shoe, then extend the whole leg behind the body.
            trail_angle = radians(20 + 51 * hinge)
            trail_length = leg_reach(19 - 13 * hinge)
            hovering_ankle = hip - Vector((0, sin(trail_angle), cos(trail_angle))) * trail_length
            ankle += (hovering_ankle - ankle) * lift
            shoe_pitch = (5 + 65 * hinge) * lift
            knee_direction = FORWARD
        knee = knee_between(hip, ankle, knee_direction)
        shoe_forward, shoe_up = shoe_axes(sign, shoe_pitch)
        shoe = ankle + shoe_forward * .048 - shoe_up * .081
        toes = shoe + shoe_forward * .121 + shoe_up * .008

        shoulder = chest + RIGHT * (sign * .181)
        elbow = shoulder + Vector((sign * .19, -.19 + .23 * hinge, -1)).normalized() * .309
        wrist = elbow + Vector((-sign * .13, .15 - .08 * hinge, -1)).normalized() * .270
        palm = wrist + Vector((-sign * .09, .11 - .035 * hinge, -1)).normalized() * .106
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toes, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + shoe_forward * .066, None),
        })
    return bones


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/single-leg-romanian-deadlift.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    model_avatar(rig, hands=relaxed_hand, shoes=flat_standing_footwear, rounded_elbows=True,
                 rounded_knees=True, ankle_cuffs=True, shoulder_smoothing=False,
                 hip_blend=(.005, .235), knee_blend=(.095, .162),
                 sleeve_trim={"R": "seam", "L": "seam"},
                 arm_profile=((.036,.052,.049), (.074,.055,.052), *ARM[1:]))
    markers = [(phase["start"], name.replace("_", " ").title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip=CLIP, fps=FPS, duration=DURATION, markers=markers)
    bpy.context.scene.render.resolution_y = bpy.context.scene.render.resolution_x
    camera("Front · standing and raised", (0, 3.80, 1.40), (0, -.10, .875), 2.18)
    bpy.context.scene.camera = camera("Side · slightly forward", (3.70, .85, 1.21), (0, -.10, .875), 2.18)
    camera("Three-quarter · right", (2.76, 2.72, 1.46), (0, -.10, .875), 2.18)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
