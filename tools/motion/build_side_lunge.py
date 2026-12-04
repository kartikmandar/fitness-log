#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log stationary side lunge.

Technique references:
https://www.acefitness.org/continuing-education/certified/march-2018/6918/plyo-progressions-for-personal-training/
https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/986.yaml
https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/987.yaml
"""

import argparse
from math import atan2, cos, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_bodyweight_squat import axis, squat_ring_color
from build_pull_up import eased_phase
from build_pushup import RIGHT, ROOT, animate, bone_frame, camera, export_glb, make_rig, relaxed_hand
from pushup_avatar import ARM, flat_standing_footwear, model_avatar


MOTION_ID = "oedb-986"
CLIP = "Side lunge · stationary feet, both sides"
DURATION, FPS = 8.4, 60
THIGH, SHIN = .395, .365
HIP_X, ANKLE_X = .105, .374
ANKLE_HEIGHT = .107
TOE_ANGLE = radians(7)
DEEP_KNEE_Y = .128
PHASES = {
    "setup": {"start": 0.0, "cue": "Start tall in a wide stance. Let your toes face forward or turn slightly out, and keep both feet flat."},
    "lower_left": {"start": .50, "cue": "Shift your weight to the left and sit back. Let your left knee follow your left toes."},
    "bottom_left": {"start": 1.90, "cue": "Pause with your left thigh near horizontal, your right leg long, and both heels down."},
    "return_left": {"start": 2.25, "cue": "Press through your left foot and return to the same wide standing position."},
    "lower_right": {"start": 4.25, "cue": "Shift your weight to the right and sit back. Let your right knee follow your right toes."},
    "bottom_right": {"start": 5.65, "cue": "Pause with your right thigh near horizontal, your left leg long, and both heels down."},
    "return_right": {"start": 6.00, "cue": "Press through your right foot and return to the same wide standing position."},
    "reset": {"start": 7.65, "cue": "Settle tall at the center with both feet still planted."},
}


def forward_of_foot(sign):
    return Vector((sign * sin(TOE_ANGLE), cos(TOE_ANGLE), 0))


def leg_reach(flexion):
    return sqrt(THIGH ** 2 + SHIN ** 2 + 2 * THIGH * SHIN * cos(radians(flexion)))


def knee_between(hip, ankle, forward):
    # Find the point where both bone lengths intersect in the plane of the
    # planted foot. A slight natural knee bend preserves a continuous pose.
    distance = (hip - ankle).length
    line = (hip - ankle).normalized()
    bend = (forward - line * forward.dot(line)).normalized()
    along = (SHIN ** 2 - THIGH ** 2 + distance ** 2) / (2 * distance)
    return ankle + line * along + bend * sqrt(SHIN ** 2 - along ** 2)


RIGHT_ANKLE = Vector((ANKLE_X, 0, ANKLE_HEIGHT))
LEFT_ANKLE = Vector((-ANKLE_X, 0, ANKLE_HEIGHT))
CENTER_Y = -.012
CENTER_Z = ANKLE_HEIGHT + sqrt(leg_reach(7) ** 2 - (ANKLE_X - HIP_X) ** 2 - CENTER_Y ** 2)
CENTER_PELVIS = Vector((0, CENTER_Y, CENTER_Z))
REST_RIGHT_HIP = CENTER_PELVIS + RIGHT * HIP_X
REST_RIGHT_KNEE = knee_between(REST_RIGHT_HIP, RIGHT_ANKLE, forward_of_foot(1))
REST_THIGH_PITCH = atan2(REST_RIGHT_KNEE.y - CENTER_Y, CENTER_Z - REST_RIGHT_KNEE.z)


def lunge_state(seconds):
    if seconds < PHASES["lower_right"]["start"]:
        return -1, eased_phase(seconds, PHASES["lower_left"]["start"], PHASES["bottom_left"]["start"],
                               PHASES["return_left"]["start"], 3.90)
    return 1, eased_phase(seconds, PHASES["lower_right"]["start"], PHASES["bottom_right"]["start"],
                           PHASES["return_right"]["start"], PHASES["reset"]["start"])


def loaded_knee(depth):
    y = REST_RIGHT_KNEE.y + (DEEP_KNEE_Y - REST_RIGHT_KNEE.y) * depth
    foot_axis = ANKLE_X + y * sin(TOE_ANGLE) / cos(TOE_ANGLE)
    # Guide the knee toward the planted foot early as the leg accepts load.
    frontal_shift = 1 - (1 - depth) ** 3
    x = REST_RIGHT_KNEE.x + (foot_axis - REST_RIGHT_KNEE.x) * frontal_shift
    return Vector((x, y, ANKLE_HEIGHT + sqrt(SHIN ** 2 - (x - ANKLE_X) ** 2 - y ** 2)))


def hips_at(knee, depth):
    if depth == 0:
        return REST_RIGHT_HIP, CENTER_PELVIS - RIGHT * HIP_X
    pitch = REST_THIGH_PITCH + (radians(81) - REST_THIGH_PITCH) * depth
    opposite_length = leg_reach(7 + 3 * depth)

    def loaded_hip(pelvis_x):
        x = pelvis_x + HIP_X
        sagittal_thigh = sqrt(THIGH ** 2 - (x - knee.x) ** 2)
        return Vector((x, knee.y - sagittal_thigh * sin(pitch), knee.z + sagittal_thigh * cos(pitch)))

    # Solve the lateral pelvis location using the length of the nearly
    # extended opposite leg, so the torso can shift without moving either shoe.
    inside, outside = 0.0, ANKLE_X + .06
    for _ in range(28):
        x = (inside + outside) / 2
        opposite = loaded_hip(x) - RIGHT * (2 * HIP_X)
        if (opposite - LEFT_ANKLE).length > opposite_length:
            outside = x
        else:
            inside = x
    hip = loaded_hip((inside + outside) / 2)
    return hip, hip - RIGHT * (2 * HIP_X)


def mirror_across_center(point, sign):
    return Vector((sign * point.x, point.y, point.z))


def pose_at(seconds):
    direction, depth = lunge_state(seconds)
    leading_knee = loaded_knee(depth)
    leading_hip, far_hip = hips_at(leading_knee, depth)
    far_knee = knee_between(far_hip, LEFT_ANKLE, forward_of_foot(-1))
    pelvis = mirror_across_center((leading_hip + far_hip) * .5, direction)
    lead, other = ("R", "L") if direction > 0 else ("L", "R")
    legs = {
        lead: (mirror_across_center(leading_hip, direction), mirror_across_center(leading_knee, direction)),
        other: (mirror_across_center(far_hip, direction), mirror_across_center(far_knee, direction)),
    }
    spine = axis(2.5 + 34 * depth, direction * .047 * depth)
    chest = pelvis + spine * .54
    neck = chest + spine * .035
    head = neck + spine * .125
    trunk_frame = bone_frame(pelvis, chest).to_3x3()
    bones = {
        "Pelvis": (pelvis, pelvis + axis(2.5 + 9 * depth) * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
    }

    for side, sign in (("R", 1), ("L", -1)):
        hip, knee = legs[side]
        ankle = mirror_across_center(RIGHT_ANKLE, sign)
        forward = forward_of_foot(sign)
        sole_center = Vector((ankle.x, ankle.y, .026)) + forward * .048
        toes = sole_center + forward * .121 + Vector((0, 0, .008))
        shoulder = chest + trunk_frame @ (RIGHT * (sign * .181))
        # Keep the arms steady relative to the trunk as it inclines.
        upper = trunk_frame @ Vector((sign * .11, cos(radians(151)), -sin(radians(151)))).normalized()
        lower = trunk_frame @ Vector((-sign * .20, cos(radians(81)), -sin(radians(81)))).normalized()
        elbow = shoulder + upper * .309
        wrist = elbow + lower * .27
        palm = wrist + lower * .106
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toes, f"Shin.{side}"),
            f"Toe contact.{side}": (sole_center, sole_center + forward * .066, None),
        })
    return bones


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/side-lunge.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    model_avatar(rig, hands=relaxed_hand, shoes=flat_standing_footwear, rounded_elbows=True,
                 rounded_knees=True, ankle_cuffs=True, shoulder_smoothing=False,
                 hip_blend=(.005, .235), knee_blend=(.095, .162),
                 sleeve_trim={"R": "seam", "L": "seam"}, ring_color=squat_ring_color,
                 arm_profile=((.036,.052,.049), (.074,.055,.052), *ARM[1:]))
    markers = [(phase["start"], name.replace("_", " ").title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip=CLIP, fps=FPS, duration=DURATION, markers=markers)
    bpy.context.scene.render.resolution_y = bpy.context.scene.render.resolution_x
    bpy.context.scene.camera = camera("Front · centered", (0, 3.80, 1.10), (0, .015, .88), 2.22)
    camera("Side · slightly forward", (3.65, 1.12, 1.08), (0, .015, .88), 2.22)
    camera("Three-quarter · right", (2.64, 2.95, 1.46), (0, .015, .88), 2.22)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
