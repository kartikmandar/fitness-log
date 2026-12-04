#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original kneeling Ab Wheel Rollout.

Pinned exercise definition:
https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/1573.yaml
Form reference:
https://www.nsca.com/globalassets/education/tsac-report/tsac-report-55.pdf#page=17
"""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_bird_dog import tucked_footwear
from build_pull_up import BAR_RADIUS, PALM_REACH, overhand_wrap
from build_pushup import RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig, rgb
from build_seated_cable_row import tube
from pushup_avatar import ARM, model_avatar


MOTION_ID = "ab-wheel-rollout"
DURATION = 5.6
FPS = 20
MAT = "Exercise mat"
MAT_TOP = .022
AXLE = "Roller axle"
TYRE = "Roller tyre"
RADIUS = .105
GRIP_X = .172
KNEES = Vector((0, -.565, .052 + MAT_TOP))
FORWARD = Vector((0, 1, 0))
ROLLS = {f"{name}.{side}": pi for name in ("Shoe", "Toe contact") for side in "RL"}
PHASES = {
    "setup": {"start": 0.0, "cue": "Kneel on the pad and wrap both hands around the wheel handles."},
    "brace": {"start": .40, "cue": "Brace your middle and tuck your pelvis slightly. Keep your arms long."},
    "rollout": {"start": .80, "cue": "Let your hips and shoulders travel forward as the wheel rolls straight ahead."},
    "pause": {"start": 2.45, "cue": "Pause at a reach you can control while keeping your lower back steady."},
    "return": {"start": 2.80, "cue": "Pull the wheel straight back and return your hips over your knees."},
    "reset": {"start": 5.15, "cue": "Settle over the wheel before the next rollout."},
}


def stage(seconds, begins, ends):
    return blend_amount(max(0, min(1, (seconds - begins) / (ends - begins))))


def body_axis(degrees):
    angle = radians(degrees)
    return Vector((0, sin(angle), cos(angle)))


def thorax_at(reach):
    pelvis = KNEES + body_axis(7 + 60 * reach) * .395
    thorax = body_axis(58.9 + 25.1 * reach)
    return pelvis, thorax, pelvis + thorax * .54


def axle_at(chest):
    vertical = chest.z - RADIUS
    # Shoulder-to-axle geometry includes the part of the grip beyond the wrist.
    upper, lower = .309, .270 + PALM_REACH
    reach = sqrt(upper**2 + lower**2 + 2 * upper * lower * cos(radians(8)))
    return Vector((0, chest.y + sqrt(reach**2 - vertical**2), RADIUS))


def gripping_arm(shoulder, grip):
    upper, lower = .309, .270 + PALM_REACH
    span = grip - shoulder
    length = span.length
    axis = span / length
    along = (upper**2 - lower**2 + length**2) / (2 * length)
    bend = axis.cross(RIGHT).normalized()
    elbow = shoulder + axis * along + bend * sqrt(upper**2 - along**2)
    wrist = elbow + (grip - elbow).normalized() * .270
    return elbow, wrist


def pose_at(seconds):
    brace, rollout, pause, release, reset = (PHASES[key]["start"] for key in ("brace", "rollout", "pause", "return", "reset"))
    tuck = stage(seconds, brace, rollout) - stage(seconds, reset, 5.40)
    reach = stage(seconds, rollout, pause) - stage(seconds, release, reset)
    pelvis, thorax, chest = thorax_at(reach)
    pelvic_axis = body_axis(56.9 + 25.1 * reach - 4 * tuck)
    neck = chest + thorax * .035
    gaze = body_axis(65 + 24 * reach)
    head = neck + gaze * .125
    axle = axle_at(chest)
    revolved = (axle.y - axle_at(thorax_at(0)[2]).y) / RADIUS
    rim_axis = Vector((0, cos(revolved), -sin(revolved)))
    bones = {
        "Pelvis": (pelvis, pelvis + pelvic_axis * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + gaze * .185, "Neck"),
        AXLE: (axle, axle + FORWARD * .10, None),
        TYRE: (axle, axle + rim_axis * .10, AXLE),
    }
    shoe_axis = Vector((0, -.901, -.434)).normalized()
    for side, sign in (("R", 1), ("L", -1)):
        shoulder = chest + RIGHT * (sign * GRIP_X)
        grip = axle + RIGHT * (sign * GRIP_X)
        elbow, wrist = gripping_arm(shoulder, grip)
        hip = pelvis + RIGHT * (sign * .111)
        knee = KNEES + RIGHT * (sign * .111)
        ankle = knee + Vector((0, -.998, .067)).normalized() * .365
        toe = ankle + shoe_axis * .124
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, grip, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (toe, toe - FORWARD * .060, f"Shoe.{side}"),
        })
    return bones


def fit_knee_pad(surface):
    for index, (point, bindings) in enumerate(zip(surface.points, surface.skin, strict=True)):
        shin = next((name for name, _ in bindings if name.startswith("Shin.")), None)
        if shin and -.109 < point.y - KNEES.y < .073 and point.z < MAT_TOP + .031:
            point.z = MAT_TOP + .0004
            surface.skin[index] = ((shin, 1),)
        elif all(name.startswith("Toe contact.") for name, _ in bindings) and point.z < MAT_TOP + .002:
            point.z = MAT_TOP + .0004


def add_roller(surface):
    basis = surface.basis(TYRE)
    axle = surface.basis(AXLE).translation
    profile = ((-.034, .047), (-.034, .088), (-.026, .102), (-.017, RADIUS),
               (.017, RADIUS), (.026, .102), (.034, .088), (.034, .047))
    rubber = ("2d4341", "3c5550", "69847b")
    trim = ("63533a", "a7783c", "d8ab65")
    rings = []
    for row, (x, radius) in enumerate(profile):
        ring = []
        for index in range(64):
            angle = index * pi / 32
            stripe = row in (1, 2, 5, 6) or index in (0, 1, 2, 3)
            tone = rgb((trim if stripe else rubber)[(index // 4) % 3])
            point = (x, radius * sin(angle), -radius * cos(angle))
            ring.append(surface.point(basis, point, ((TYRE, 1),), tone))
        rings.append(ring)
    for row, following in zip(rings, (*rings[1:], rings[0]), strict=True):
        surface.bridge(row, following)

    hub_material = ("496059", "708880", "a0b0a7")
    handles = ("334948", "46635f", "77908a")
    wheel_hub = basis.translation
    tube(surface, (TYRE, TYRE), wheel_hub - RIGHT * .037, wheel_hub + RIGHT * .037, .050, hub_material, sides=32)
    tube(surface, (AXLE, AXLE), axle - RIGHT * .218, axle + RIGHT * .218, .011, hub_material, sides=24)
    for sign in (-1, 1):
        tube(surface, (AXLE, AXLE), axle + RIGHT * (sign * .112), axle + RIGHT * (sign * .223),
             BAR_RADIUS, handles, sides=32)
        tube(surface, (AXLE, AXLE), axle + RIGHT * (sign * .216), axle + RIGHT * (sign * .228),
             .020, trim, sides=24)


def fittings(surface):
    fit_knee_pad(surface)
    add_roller(surface)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/ab-wheel-rollout.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bind_time = (PHASES["rollout"]["start"] + PHASES["pause"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(bind_time), motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    avatar = model_avatar(
        rig, hands=overhand_wrap, shoes=tucked_footwear, extras=fittings, connected_hands=True,
        rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, sleeve_trim={"R": "fabric", "L": "fabric"},
        shoulder_smoothing=False, shirt_options={"shoulder_starts": {"R": 17, "L": 8}},
        arm_profile=((.036, .054, .052), (.074, .056, .055), *ARM[1:]),
    )
    add_box_prop(MAT, avatar.data.materials[0], (
        ((-.32, -1.11, 0), (.32, -.29, MAT_TOP), ("425953", "667c71", "8caa96")),
    ))
    animate(rig, pose_at, clip="Kneeling ab wheel rollout · controlled straight path", duration=DURATION, fps=FPS, rolls=ROLLS,
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()])
    camera("Front · centered", (0, 4.20, .58), (0, .04, .40), 2.48)
    bpy.context.scene.camera = camera("Side · right", (3.45, .02, .44), (0, .02, .44), 2.48)
    camera("Three-quarter · right front", (2.40, 1.80, 1.55), (0, .04, .35), 2.48)

    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
