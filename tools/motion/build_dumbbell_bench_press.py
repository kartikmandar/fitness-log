#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log flat dumbbell bench press."""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_pushup import (
    RIGHT, ROOT, add_box_prop, animate, blend_amount, camera,
    export_glb, make_rig, rgb,
)
from pushup_avatar import ARM, flat_standing_footwear, lit_color, model_avatar, weights


MOTION_ID = "oedb-75"
FILENAME = "dumbbell-bench-press.glb"
DURATION = 5
BENCH = "Flat bench"
PAD_HEIGHT = .470
SHAFT_RADIUS = .014
GRIP_REACH = .063
PRESS_SHIRT = (
    (.012,.130,.090), (.090,.126,.087), (.200,.131,.089), (.305,.152,.093),
    (.394,.170,.106), (.451,.172,.110), (.503,.174,.110), (.552,.144,.101),
    (.594,.080,.063), (.616,.047,.044),
)
AXIS = Vector((0, 1, 0))
ROLLS = {name: pi for name in ("Pelvis", "Spine", "Neck", "Head", "Toe contact.R", "Toe contact.L")}
PHASES = {
    "setup": {"start": 0.0, "cue": "Plant both feet. Keep your head, upper back and hips on the bench."},
    "lower": {"start": .4, "cue": "Lower the dumbbells beside your chest. Let the elbows travel down and outward."},
    "bottom": {"start": 2.2, "cue": "Pause briefly with each wrist above its elbow."},
    "press": {"start": 2.6, "cue": "Press both dumbbells up and slightly in. Keep your wrists straight."},
    "reset": {"start": 4.4, "cue": "Finish with the dumbbells apart and your shoulders still supported."},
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


def knee_between(hip, ankle):
    direction = ankle - hip
    distance = direction.length
    forward = direction.normalized()
    bend = Vector((0, -.7, .7))
    normal = (bend - forward * forward.dot(bend)).normalized()
    thigh, shin = .395, .365
    along = (thigh**2 - shin**2 + distance**2) / (2 * distance)
    return hip + forward * along + normal * sqrt(thigh**2 - along**2)


def pose_at(time):
    lower = lower_amount(time)
    pelvis = Vector((0, -.200, .575))
    upper_back = Vector((0, -.200, .579))
    chest = upper_back + AXIS * .545
    neck = Vector((0, .391, .578))
    head = neck + AXIS * .125
    bones = {
        "Pelvis": (pelvis, pelvis + AXIS * .170, None),
        "Spine": (upper_back, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + AXIS * .185, "Neck"),
    }

    upper_tilt = radians(8 + 91 * lower)
    forearm_tilt = radians(-4.5 + 5.5 * lower)
    for side, sign in (("R", 1), ("L", -1)):
        shoulder = chest + RIGHT * (sign * .176)
        toward_elbow = Vector((sign * sin(radians(52)), -cos(radians(52)), 0))
        elbow = shoulder + toward_elbow * (.309 * sin(upper_tilt)) + Vector((0, 0, .309 * cos(upper_tilt)))
        forearm_axis = toward_elbow * sin(forearm_tilt) + Vector((0, 0, cos(forearm_tilt)))
        wrist = elbow + forearm_axis * .270
        grip_center = wrist + forearm_axis * GRIP_REACH
        hip = pelvis + RIGHT * (sign * .102)
        ankle = Vector((sign * .191, -.662, .107))
        knee = knee_between(hip, ankle)
        foot = Vector((sign * .191, -.704, .026))
        toes = foot - AXIS * .118
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + forearm_axis * .112, f"Forearm.{side}"),
            f"Grip weight.{side}": (grip_center, grip_center + forearm_axis * .08, f"Palm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toes, f"Shin.{side}"),
            f"Toe contact.{side}": (foot, toes, None),
        })
    return bones


def press_hand(surface, side, wrist, *, shaft_joint=None, grip_x=0):
    hand = f"Palm.{side}"
    sign = 1 if side == "R" else -1
    basis = surface.basis(hand)
    bind = ((hand, 1),)
    if shaft_joint:
        grip_basis = surface.basis(shaft_joint)
        grip_bind = ((shaft_joint, 1),)
        grip_center_y = 0
        # A shared moving shaft fixes the palm pad just below the grip.
        # Blend toward it from the wrist while each forearm can turn.
        entry = surface.ring(basis, .013, .025, .022, "skin", weights(hand, shaft_joint, .40), center_z=-.004)
        palm = [entry, *(surface.ring(grip_basis, axial, width, depth, "skin", grip_bind,
                                     center_x=sign * grip_x, center_z=center)
                          for axial, width, depth, center in ((-.035,.031,.023,-.010), (-.024,.034,.021,-.015)))]
    else:
        grip_basis, grip_bind = basis, bind
        grip_center_y = GRIP_REACH
        profile = ((.016,.025,.022,-.005),(.029,.031,.023,-.010),(.040,.034,.021,-.015))
        palm = [surface.ring(basis, axial, width, depth, "skin", bind, center_z=center)
                for axial, width, depth, center in profile]
    surface.patch(wrist, palm[0])
    for first, last in zip(palm, palm[1:]):
        surface.bridge(first, last)
    surface.faces.append(tuple(palm[-1]))

    def wrap(center, width, start, end, depth, sections):
        rings = []
        for step in range(sections + 1):
            fraction = step / sections
            angle = radians(start + (end - start) * fraction)
            taper = 1 - .50 * max(0, (fraction - .75) / .25) ** 2
            ring = []
            for corner in range(8):
                around = corner * pi / 4
                radius = SHAFT_RADIUS + .00060 + depth * taper * (1 + sin(around))
                point = (sign * grip_x + center + width * taper * cos(around),
                         grip_center_y + radius * cos(angle), radius * sin(angle))
                ring.append(surface.point(grip_basis, point, grip_bind, lit_color("skin", angle + around * .24)))
            rings.append(ring)
        for first, last in zip(rings, rings[1:]):
            surface.bridge(first, last)
        surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))

    # The heel of the palm supports the back of the handle. Four fingers
    # curve over its top, and the thumb hooks around on the medial side.
    wrap(0, .033, 177, 283, .013, 12)
    for x, width, finish in ((-.023,.008,151),(-.007,.0085,155),(.009,.0078,145),(.024,.007,132)):
        wrap(sign * x, width, -102, finish, .006, 22)
    wrap(-sign * .035, .009, 134, 258, .008, 14)


def horizontal_loft(surface, bone, profile, palette, *, sides=12):
    basis = surface.basis(bone)
    bind = ((bone, 1),)
    shades = tuple(map(rgb, palette))
    rings = []
    for axial, radius in profile:
        ring = []
        for segment in range(sides):
            angle = 2 * pi * segment / sides
            shade = sum(cos(angle) > level for level in (-.35, .25, .65))
            ring.append(surface.point(basis, (axial, radius * cos(angle), radius * sin(angle)), bind, shades[shade]))
        rings.append(ring)
    for first, last in zip(rings, rings[1:]):
        surface.bridge(first, last)
    surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))


def dumbbells(model, *, sides="RL"):
    orange = ("673627", "9f4d2d", "cb6e38", "e99f56")
    steel = ("354350", "506373", "80909c", "bac9d0")
    for side in sides:
        name = f"Grip weight.{side}"
        horizontal_loft(model, name, [(axial, SHAFT_RADIUS) for axial in (-.088, -.049, .049, .088)], steel)
        for direction in (-1, 1):
            plate = sorted((direction * offset, radius) for offset, radius in
                           ((.051, .067), (.058, .078), (.103, .078), (.111, .067)))
            horizontal_loft(model, name, plate, orange, sides=12)


def fit_supports_and_add_weights(surface):
    # The pelvis, upper spine and head are fixed. Fit only the contact side
    # of their surface against the actual padding, retaining the lumbar gap.
    fixed_torso = {"Pelvis", "Spine", "Neck", "Head"}
    for index, (point, bind) in enumerate(zip(surface.points, surface.skin, strict=True)):
        if point.z < PAD_HEIGHT + .002 and all(name in fixed_torso for name, _ in bind):
            surface.points[index].z = PAD_HEIGHT + .0002
    dumbbells(surface)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{FILENAME}")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    middle = (PHASES["lower"]["start"] + PHASES["bottom"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(middle), motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    # The supine roll reverses the garment's local lateral axis.
    avatar = model_avatar(rig, hands=press_hand, shoes=flat_standing_footwear, extras=fit_supports_and_add_weights,
                         connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                         shirt_profile=PRESS_SHIRT, shirt_options={"shoulder_starts": {"R": 8, "L": 17}},
                         trouser_sides="LR", pelvis_depth=.108, hair_depth=.043, shoulder_smoothing=False,
                         sleeve_trim={"R": "fabric", "L": "fabric"},
                         arm_profile=((.036,.052,.049), (.074,.055,.052), *ARM[1:]))
    add_box_prop(BENCH, avatar.data.materials[0], (
        ((-.160, -.294, .401), (.160, .767, .470), ("355448", "4f7368", "789488")),
        ((-.108, -.263, .371), (.108, .737, .400), ("43515f", "596d78", "8ca0a8")),
        ((-.051, -.199, .034), (.051, -.105, .373), ("43515f", "596d78", "8ca0a8")),
        ((-.051, .565, .034), (.051, .659, .373), ("43515f", "596d78", "8ca0a8")),
        ((-.225, -.221, .000), (.225, -.085, .034), ("43515f", "596d78", "8ca0a8")),
        ((-.225, .545, .000), (.225, .682, .034), ("43515f", "596d78", "8ca0a8")),
    ))
    animate(rig, pose_at, clip="Dumbbell bench press · flat bench", rolls=ROLLS, duration=DURATION,
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()])
    front = camera("Overhead · chest press", (0, -.035, 3.75), (0, -.035, .68), 2.04)
    front.rotation_euler = (front.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right", (3.3, -.035, .59), (0, -.035, .59), 2.07)
    camera("Three-quarter · right", (2.35, -1.60, 2.1), (0, -.035, .56), 2.1)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
