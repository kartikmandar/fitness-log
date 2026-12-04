#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log seated machine chest press."""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_dumbbell_bench_press import GRIP_REACH
from build_pushup import PELVIS_PROFILE, RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig
from build_seated_cable_row import tube
from pushup_avatar import ARM, Surface, flat_standing_footwear, lit_color, model_avatar, weights


MOTION_ID = "oedb-129"
FILENAME = "machine-chest-press.glb"
DURATION = 4.8
FPS = 60
SIDES = (("R", 1), ("L", -1))
FORWARD = Vector((0, 1, 0))
UP = Vector((0, 0, 1))
SEAT_TOP = .450
BACK_FACE = -.088
LEVER_X = .548
GRIP_X = .332
PIVOT_Y = .469
PIVOT_Z = 1.750
GUIDE_OFFSET = Vector((0, -.116, -.060))
START_OFFSET = Vector((0, .310 - PIVOT_Y, .984 - PIVOT_Z))
FRONT = "Front · centered"
SIDE = "Side · right"
THREE_QUARTER = "Three-quarter · right front"
PHASES = {
    "setup": {"start": 0.0, "cue": "Set the handles at mid-chest height. Sit against the pad and plant both feet."},
    "press": {"start": .42, "cue": "Press both handles forward together. Keep your wrists straight and your upper back supported."},
    "hold": {"start": 1.94, "cue": "Pause with both elbows still a little bent."},
    "return": {"start": 2.45, "cue": "Bring the handles back smoothly. Stop with your upper arms beside your body."},
    "reset": {"start": 4.32, "cue": "Keep your feet planted and your natural lower-back curve as you reset."},
}


def progress_at(seconds):
    press, hold, release, reset = (PHASES[key]["start"] for key in ("press", "hold", "return", "reset"))
    if seconds <= press or seconds >= reset:
        return 0
    if seconds < hold:
        return blend_amount((seconds - press) / (hold - press))
    if seconds <= release:
        return 1
    return 1 - blend_amount((seconds - release) / (reset - release))


def bent_knee(hip, ankle):
    # The thighs point forward and the shins return toward the seat.
    delta = ankle - hip
    distance = delta.length
    reach = delta / distance
    forward = (FORWARD - reach * FORWARD.dot(reach)).normalized()
    thigh, shin = .395, .365
    along = (thigh**2 - shin**2 + distance**2) / (2 * distance)
    return hip + reach * along + forward * sqrt(thigh**2 - along**2)


def arm_joints(shoulder, grip, sign):
    upper, forearm = .309, .270
    delta = grip - shoulder
    distance = delta.length
    reach = delta / distance
    pole = Vector((sign * .72, .04, -.86))
    bent = (pole - reach * pole.dot(reach)).normalized()
    along = (upper**2 - (forearm + GRIP_REACH)**2 + distance**2) / (2 * distance)
    elbow = shoulder + reach * along + bent * sqrt(upper**2 - along**2)
    lower = (grip - elbow).normalized()
    return elbow, elbow + lower * forearm, lower


def pose_at(seconds):
    angle = radians(23) * progress_at(seconds)
    pivot_to_grip = Quaternion(RIGHT, angle) @ START_OFFSET
    pelvis = Vector((0, 0, SEAT_TOP + .120))
    chest = pelvis + UP * .538
    neck = chest + UP * .035
    head = neck + UP * .125
    bones = {
        "Pelvis": (pelvis, pelvis + UP * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + UP * .185, "Neck"),
    }
    for side, sign in SIDES:
        pivot = Vector((sign * LEVER_X, PIVOT_Y, PIVOT_Z))
        axle = pivot + pivot_to_grip
        grip = Vector((sign * GRIP_X, axle.y, axle.z))
        shoulder = chest + Vector((sign * .181, .016, -.005))
        elbow, wrist, lower = arm_joints(shoulder, grip, sign)
        hip = pelvis + RIGHT * (sign * .115)
        ankle = Vector((sign * .153, .366, .107))
        knee = bent_knee(hip, ankle)
        foot = Vector((sign * .153, .408, .026))
        toe = foot + FORWARD * .118
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + lower * .106, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (foot, toe, None),
            f"Press lever.{side}": (pivot, axle, None),
            f"Guide lever.{side}": (pivot + GUIDE_OFFSET, axle + GUIDE_OFFSET, None),
            f"Grip carrier.{side}": (grip, grip + FORWARD * .080, None),
        })
    return bones


def grip_hands(surface, side, wrist):
    hand = f"Palm.{side}"
    carrier = f"Grip carrier.{side}"
    sign = 1 if side == "R" else -1
    hand_basis = surface.basis(hand)
    carrier_basis = surface.basis(carrier)
    bind = ((carrier, 1),)
    palm = [
        surface.ring(hand_basis, .014, .022, .021, "skin", weights(hand, carrier, .30)),
        surface.ring(carrier_basis, -.028, .023, .030, "skin", bind, center_x=sign * .007),
        surface.ring(carrier_basis, -.017, .017, .029, "skin", bind, center_x=sign * .008),
    ]
    surface.patch(wrist, palm[0])
    surface.patch(palm[0], palm[1])
    surface.bridge(palm[1], palm[2])
    surface.faces.append(tuple(palm[-1]))

    def wrap(center, width, start, end, depth):
        rings = []
        for step in range(23):
            fraction = step / 22
            angle = radians(start + (end - start) * fraction)
            taper = 1 - .53 * max(0, (fraction - .76) / .24) ** 2
            ring = []
            for corner in range(8):
                around = corner * pi / 4
                radius = .0134 + depth * taper * (1 + sin(around))
                point = (sign * radius * sin(angle), -radius * cos(angle), center + width * taper * cos(around))
                ring.append(surface.point(carrier_basis, point, bind, lit_color("skin", angle + around * .24)))
            rings.append(ring)
        for first, last in zip(rings, rings[1:]):
            surface.bridge(first, last)
        surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))

    for height, width, finish in ((.024,.0067,206),(.008,.007,218),(-.008,.007,211),(-.023,.0061,194)):
        wrap(height, width, -16, finish, .0057)
    wrap(.035, .0076, 32, -185, .0067)


def fit_pads(surface):
    hips = {"Pelvis", "Thigh.R", "Thigh.L"}
    for index, (point, bindings) in enumerate(zip(surface.points, surface.skin, strict=True)):
        joints = {name for name, _ in bindings}
        # The pressure points flatten slightly against the upholstery.
        if abs(point.x) < .180 and -.134 < point.y < .215 and point.z < SEAT_TOP + .005 and joints & hips:
            surface.points[index].z = SEAT_TOP + .00025
        if abs(point.x) < .151 and .615 < point.z < 1.127 and joints & {"Spine", "Pelvis"} and point.y < BACK_FACE:
            gap = .013 if point.z < .840 else .00025
            surface.points[index].y = BACK_FACE + gap


def add_linkage(rig, pose):
    surface = Surface(rig)
    iron = ("415d57", "607b72", "8da79b")
    chrome = ("6e8079", "9cada8", "cad8cd")
    grip_rubber = ("293d3b", "405a53", "5c7669")
    accent = ("85664a", "b08d61", "e0bb81")

    def segment(joint, start, end, radius, tones):
        tube(surface, (joint, joint), start, end, radius, tones)

    for side, _ in SIDES:
        primary, guide, carrier = (f"{name}.{side}" for name in ("Press lever", "Guide lever", "Grip carrier"))
        upper, lower, _ = pose[primary]
        guide_upper, guide_lower, _ = pose[guide]
        grip, _, _ = pose[carrier]
        # Two parallel links and a rigid carrier conserve the vertical grip orientation.
        segment(primary, upper, lower, .026, iron)
        segment(guide, guide_upper, guide_lower, .013, chrome)
        for center in (upper, lower):
            segment(primary, center - RIGHT * .034, center + RIGHT * .034, .038, accent)
        for center in (guide_upper, guide_lower):
            segment(guide, center - RIGHT * .021, center + RIGHT * .021, .021, iron)
        segment(carrier, lower, guide_lower, .020, iron)
        below_axle = lower - UP * .070
        bend = Vector((grip.x, grip.y, grip.z - .070))
        segment(carrier, lower, below_axle, .017, iron)
        segment(carrier, below_axle, bend, .016, chrome)
        segment(carrier, grip - UP * .077, grip + UP * .077, .012, grip_rubber)
        for first, last in ((-.077, -.061), (.061, .077)):
            segment(carrier, grip + UP * first, grip + UP * last, .017, accent)

    moving = surface.model()
    moving.name = "Chest press moving linkage"


def add_station(material):
    structure = ("3b514d", "516c61", "809689")
    pad = ("374a51", "536974", "718993")
    trim = ("4a645c", "678174", "98a99c")
    add_box_prop("Chest press seat pad", material, (((-.180, -.136, .386), (.180, .218, SEAT_TOP), pad),))
    add_box_prop("Chest press back pad", material, (((-.151, -.163, .616), (.151, BACK_FACE, 1.127), pad),))
    add_box_prop("Chest press frame", material, (
        ((-.611, -.418, 0), (.611, -.310, .058), structure),
        ((-.604, .665, 0), (.604, .756, .048), structure),
        ((-.610, -.376, .023), (-.520, .751, .070), trim),
        ((.520, -.376, .023), (.610, .751, .070), trim),
        ((-.532, -.163, .031), (.532, -.064, .091), structure),
        ((-.055, -.151, .080), (.055, -.054, .386), structure),
        ((-.083, -.226, .092), (.083, -.162, 1.153), trim),
        ((-.518, -.289, 1.495), (.518, -.220, 1.572), structure),
        ((-.207, -.397, .082), (.207, -.293, 1.487), trim),
        ((-.218, -.402, 1.469), (.218, -.278, 1.506), structure),
        ((-.108, -.293, .103), (.108, -.267, .732), structure),
    ))
    for side, sign in SIDES:
        x = sign * LEVER_X
        add_box_prop(f"Chest press upper frame.{side}", material, (
            ((x - .046, -.286, .070), (x + .046, -.194, 1.778), structure),
            ((x - .038, -.278, 1.727), (x + .038, .502, 1.777), trim),
            ((x - .030, .315, 1.658), (x + .030, .416, 1.738), structure),
        ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{FILENAME}")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    middle = (PHASES["press"]["start"] + PHASES["hold"]["start"]) / 2
    pose = pose_at(middle)
    rig = make_rig(lambda _: pose, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=grip_hands, shoes=flat_standing_footwear, extras=fit_pads,
                         connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                         sleeve_trim={"R": "fabric", "L": "fabric"}, trouser_profile=PELVIS_PROFILE,
                         arm_profile=((.030,.055,.052), *ARM), arm_blend=(.035, .235))
    add_linkage(rig, pose)
    add_station(avatar.data.materials[0])
    markers = [(phase["start"], "Set up" if name == "setup" else name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Seated machine chest press · controlled bilateral press", markers=markers,
            duration=DURATION, fps=FPS)
    camera(FRONT, (0, 3.780, 1.135), (0, .22, .885), 2.08)
    bpy.context.scene.camera = camera(SIDE, (3.850, .22, 1.170), (0, .22, .875), 2.10)
    camera(THREE_QUARTER, (1.850, 3.480, 1.370), (0, .16, .880), 2.16)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
