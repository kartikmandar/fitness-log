#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log barbell hip thrust.

Technique references:
https://bretcontreras.com/wp-content/uploads/Barbell-Hip-Thrust.pdf#page=2
https://bretcontreras.com/how-to-hip-thrust/
https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/294.yaml
"""

import argparse
from functools import partial
from math import cos, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_barbell_rdl import BAR, PALM_REACH, add_barbell, wrapped_hand
from build_dumbbell_bench_press import horizontal_loft
from build_pull_up import eased_phase
from build_pushup import RIGHT, ROOT, add_box_prop, animate, camera, export_glb, make_rig
from pushup_avatar import ARM, build_shirt, flat_standing_footwear, model_avatar, smoothstep


MOTION_ID = "oedb-294"
CLIP = "Barbell hip thrust · bench-supported hip extension"
DURATION, FPS = 5.2, 60
BENCH = "Fixed padded hip-thrust bench"
BENCH_FRONT, BENCH_TOP = -.28, .416
BACK_PIVOT = Vector((0, BENCH_FRONT, BENCH_TOP + .0012))
BACK_DEPTH, BACK_AXIAL = .102, .455
LOW_ANGLE, TOP_ANGLE = 43, 2.8
SHIN, THIGH = .365, .395
HIP_X, ANKLE_X, GRIP_X = .105, .151, .249
ANKLE_HEIGHT, PAD_RADIUS = .107, .059
UPPER_ARM, FOREARM = .309, .270
TOE_OUT = radians(6)
UP = Vector((0, 0, 1))
PHASES = {
    "setup": {"start": 0.0, "cue": "Brace your upper back across the padded bench. Set both feet flat and steady the padded bar at your hip crease."},
    "lift": {"start": .55, "cue": "Press through both feet and lift your hips. Keep your knees tracking with your toes and your upper back against the bench."},
    "hold": {"start": 2.05, "cue": "Pause with your shins near vertical and your shoulders, hips, and knees in line."},
    "lower": {"start": 2.50, "cue": "Lower your hips slowly, pivoting on the bench while the pad travels with your hips."},
    "reset": {"start": 4.65, "cue": "Return to the same low position with both feet planted before the next lift."},
}
TORSO_PROFILE = (
    (.012,.135,.097), (.090,.128,.095), (.200,.131,.094), (.305,.152,.108),
    (.394,.170,.111), (BACK_AXIAL,.174,.104), (.512,.176,.093),
    (.556,.166,.081), (.590,.096,.061), (.616,.047,.044),
)
# Offsets in metres measured against the avatar's proximal-thigh clothing
# at each torso pitch. The sleeve follows the thigh surface through the rep.
PAD_FIT = (
    (2.8, .011924), (6.82, .010225), (10.84, .009697), (14.86, .010547),
    (18.88, .010137), (22.90, .010723), (26.92, .012217), (30.94, .015059),
    (34.96, .019336), (38.98, .024932), (40.99, .031318), (43, .037002),
)


def torso_axes(angle):
    tilt = radians(angle)
    return Vector((0, -cos(tilt), sin(tilt))), Vector((0, sin(tilt), cos(tilt)))


def hips_at(angle):
    spine, front = torso_axes(angle)
    return BACK_PIVOT - spine * BACK_AXIAL + front * BACK_DEPTH


TOP_HIP = hips_at(TOP_ANGLE)
ANKLE_Y = TOP_HIP.y + sqrt(THIGH ** 2 - (ANKLE_X - HIP_X) ** 2 - (ANKLE_HEIGHT + SHIN - TOP_HIP.z) ** 2)


def knee_between(hip, ankle):
    distance = (hip - ankle).length
    axis = (hip - ankle).normalized()
    bend = (UP - axis * axis.z).normalized()
    along = (SHIN ** 2 - THIGH ** 2 + distance ** 2) / (2 * distance)
    return ankle + axis * along + bend * sqrt(SHIN ** 2 - along ** 2)


def arm_at(shoulder, grip, sign):
    displacement = grip - shoulder
    distance = displacement.length
    axis = displacement.normalized()
    # Keep the elbows out and away from the bench while the arms guide the load.
    direction = RIGHT * sign + UP * .46
    bend = (direction - axis * direction.dot(axis)).normalized()
    forearm_to_grip = FOREARM + PALM_REACH
    along = (UPPER_ARM ** 2 - forearm_to_grip ** 2 + distance ** 2) / (2 * distance)
    elbow = shoulder + axis * along + bend * sqrt(UPPER_ARM ** 2 - along ** 2)
    hand_axis = (grip - elbow).normalized()
    return elbow, grip - hand_axis * PALM_REACH, hand_axis


def pad_offset(angle):
    slopes = [(later[1] - earlier[1]) / (later[0] - earlier[0]) for earlier, later in zip(PAD_FIT, PAD_FIT[1:])]
    # Limit tangents at each key so contact changes smoothly without overshoot.
    tangents = [slopes[0], *(2 * a * b / (a + b) if a * b > 0 else 0
                            for a, b in zip(slopes, slopes[1:])), slopes[-1]]
    for index, ((start, low), (end, high)) in enumerate(zip(PAD_FIT, PAD_FIT[1:])):
        if angle <= end:
            width = end - start
            t = (angle - start) / width
            return (low + (high - low) * smoothstep(t)
                    + width * t * (1 - t) * (tangents[index] * (1 - t) - tangents[index + 1] * t))
    return PAD_FIT[-1][1]


def pose_at(seconds):
    lift, top, lower, reset = (PHASES[key]["start"] for key in ("lift", "hold", "lower", "reset"))
    rise = eased_phase(seconds, lift, top, lower, reset)
    angle = LOW_ANGLE + (TOP_ANGLE - LOW_ANGLE) * rise
    spine, front = torso_axes(angle)
    pelvis = hips_at(angle)
    chest = pelvis + spine * .54
    neck = chest + spine * .041
    head_axis, _ = torso_axes(angle + 9)
    head = neck + head_axis * .122
    right_knee = knee_between(pelvis + RIGHT * HIP_X, Vector((ANKLE_X, ANKLE_Y, ANKLE_HEIGHT)))
    thigh_axis = Vector((0, right_knee.y - pelvis.y, right_knee.z - pelvis.z)).normalized()
    thigh_front = Vector((0, -thigh_axis.z, thigh_axis.y))
    pad_direction = (front + thigh_front).normalized()
    # The pad rides in the crease between the torso and thighs.
    bar = pelvis + thigh_axis * .036 + pad_direction * (PAD_RADIUS + .075) + thigh_front * pad_offset(angle)
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + head_axis * .185, "Neck"),
    }

    for side, sign in (("R", 1), ("L", -1)):
        hip = pelvis + RIGHT * (sign * HIP_X)
        knee = Vector((sign * right_knee.x, right_knee.y, right_knee.z))
        ankle = Vector((sign * ANKLE_X, ANKLE_Y, ANKLE_HEIGHT))
        foot_forward = Vector((sign * sin(TOE_OUT), cos(TOE_OUT), 0))
        shoe = Vector((ankle.x, ankle.y, .026)) + foot_forward * .048
        toe = shoe + foot_forward * .121 + Vector((0, 0, .008))
        shoulder = chest + RIGHT * (sign * .181)
        grip = bar + RIGHT * (sign * GRIP_X)
        elbow, wrist, hand_axis = arm_at(shoulder, grip, sign)
        if side == "R":
            # Keep the shaft level as the hands rotate around it.
            shaft_pitch = Vector((0, -hand_axis.z, hand_axis.y)).normalized()
            bones[BAR] = bar, bar + shaft_pitch * .1, None
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, grip, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + foot_forward * .066, None),
        })
    return bones


def build_supported_shirt(surface, profile, **options):
    first = len(surface.points)
    openings = build_shirt(surface, profile, **options)
    frame = surface.basis("Spine")
    inverse = frame.inverted()
    # A shallow, broad contour at the lower shoulder blades gives the
    # upper back a stable contact strip across the padded bench edge.
    for index in range(first, len(surface.points)):
        local = inverse @ surface.points[index]
        if abs(local.y - BACK_AXIAL) > .0001 or local.z < .040:
            continue
        dorsal = smoothstep((local.z - .040) / .037)
        across = 1 - smoothstep((abs(local.x) - .105) / .055)
        local.z += (BACK_DEPTH - local.z) * dorsal * across
        surface.points[index] = frame @ local
    return openings


def add_padded_barbell(surface):
    add_barbell(surface, plate_radius=.193)
    sleeve = ((-.171,.028), (-.164,.052), (-.148,PAD_RADIUS), (-.108,PAD_RADIUS),
              (0,PAD_RADIUS), (.108,PAD_RADIUS), (.148,PAD_RADIUS), (.164,.052), (.171,.028))
    horizontal_loft(surface, BAR, sleeve, ("453622", "685032", "92734a", "bd9861"), sides=32)


def add_bench(material):
    pad = ("2b4555", "3e5969", "527182")
    frame = ("3b4953", "586975", "7c909c")
    feet = ("273643", "49535d", "77858e")
    add_box_prop(BENCH, material, (
        ((-.535, -.63, .354), (.535, BENCH_FRONT, BENCH_TOP), pad),
        ((-.497, -.613, .319), (.497, -.303, .354), frame),
        ((-.443, -.545, .035), (-.388, -.392, .319), frame),
        ((.388, -.545, .035), (.443, -.392, .319), frame),
        ((-.485, -.716, 0), (-.346, -.260, .035), feet),
        ((.346, -.716, 0), (.485, -.260, .035), feet),
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/barbell-hip-thrust.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(lambda _: pose_at(1.30), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=partial(wrapped_hand, grip_x=GRIP_X, wrist_bar_blend=.46),
                          shoes=flat_standing_footwear, extras=add_padded_barbell,
                          connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                          shoulder_smoothing=False, shirt_builder=build_supported_shirt, shirt_profile=TORSO_PROFILE,
                          shirt_options={"shoulder_starts": {"R": 17, "L": 8}},
                          sleeve_trim={"R": "fabric", "L": "fabric"},
                          arm_profile=((.036,.052,.049), (.074,.055,.052), *ARM[1:]))
    add_bench(avatar.data.materials[0])
    animate(rig, pose_at, clip=CLIP, fps=FPS, duration=DURATION,
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()])
    bpy.context.scene.render.resolution_y = bpy.context.scene.render.resolution_x
    camera("Front · foot end", (0, 3.55, 1.32), (0, -.01, .49), 2.14)
    # Keep Side close to profile while separating the near plate from the hip and bench edge.
    bpy.context.scene.camera = camera("Side · slightly forward", (3.45, 1.36, 1.11), (0, -.02, .44), 2.14)
    camera("Three-quarter · right", (2.73, 2.54, 1.51), (0, -.02, .45), 2.14)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
