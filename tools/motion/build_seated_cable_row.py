#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log close-grip seated cable row."""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_pushup import (
    PELVIS_PROFILE, RIGHT, ROOT, add_box_prop, animate, blend_amount, bone_frame, camera, export_glb, make_rig,
    rgb, sagittal_knee, standing_footwear,
)
from pushup_avatar import ARM, lit_color, model_avatar, weights


MOTION_ID = "oedb-1117"
DURATION = 6.0
UP = Vector((0, 0, 1))
FORWARD = Vector((0, 1, 0))
SEAT_TOP = .415
FOOT_AXIS = Vector((0, .84, .543)).normalized()
FOOT_UP = RIGHT.cross(FOOT_AXIS)
GRIP_OFFSET = .060
GRIP_WIDTH = .082
HANDLE_HEIGHT = .768
HANDLE = "Close neutral handle"
OUTLET = "Fixed pulley outlet"
ANCHOR = Vector((0, 1.147, HANDLE_HEIGHT))
HANDLE_EYE = Vector((0, .134, 0))
THREE_QUARTER_CAMERA = "Three-quarter · right front"
SIDE_CAMERA = "Side · right"
FRONT_CAMERA = "Front · centered"
PHASES = {
    "setup": {"start": 0.0, "cue": "Sit tall, feet braced on the plates and knees softly bent."},
    "pull": {"start": .50, "cue": "Draw the narrow handle in and keep your elbows near your sides."},
    "hold": {"start": 2.10, "cue": "Pause with the handle close to your lower ribs. Keep your chest still."},
    "return": {"start": 3.10, "cue": "Straighten your arms slowly as the cable draws the handle forward."},
    "reset": {"start": 5.30, "cue": "Keep your feet braced and a little tension in the cable."},
}


def progress_at(seconds):
    pull, hold, release, reset = (PHASES[key]["start"] for key in ("pull", "hold", "return", "reset"))
    if seconds <= pull or seconds >= reset:
        return 0
    if seconds < hold:
        return blend_amount((seconds - pull) / (hold - pull))
    if seconds <= release:
        return 1
    return 1 - blend_amount((seconds - release) / (reset - release))


def shoe_location(sign):
    return Vector((sign * .123, .735, .206))


def pose_at(seconds):
    pull = progress_at(seconds)
    pelvis = Vector((0, 0, SEAT_TOP + .120))
    chest = pelvis + UP * .54
    neck = chest + UP * .035
    head = neck + UP * .125
    handle = Vector((0, .571 - .412 * pull, HANDLE_HEIGHT))
    bones = {
        "Pelvis": (pelvis, pelvis + UP * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + UP * .185, "Neck"),
        HANDLE: (handle, handle + FORWARD * .10, None),
        OUTLET: (ANCHOR, ANCHOR + FORWARD * .06, None),
    }
    for side, sign in (("R", 1), ("L", -1)):
        upper = .309
        forearm = .270
        # Solve through the true grip point, then put the wrist on the same
        # axis as the forearm. The arms carry the single rigid handle evenly.
        shoulder = chest + Vector((sign * (.178 - .009 * pull), .022 - .044 * pull, -.005 - .004 * pull))
        grip = handle + RIGHT * (sign * GRIP_WIDTH)
        direction = (grip - shoulder).normalized()
        reach = (grip - shoulder).length
        inner = (upper ** 2 - (forearm + GRIP_OFFSET) ** 2 + reach ** 2) / (2 * reach)
        flex_plane = Vector((sign * .27, -.55, -1))
        elbow_direction = (flex_plane - direction * direction.dot(flex_plane)).normalized()
        elbow = shoulder + direction * inner + elbow_direction * sqrt(upper ** 2 - inner ** 2)
        lower = (grip - elbow).normalized()
        wrist = elbow + lower * forearm
        fingers = wrist + lower * .106

        shoe = shoe_location(sign)
        hip = pelvis + RIGHT * (sign * .123)
        ankle = shoe - FOOT_AXIS * .065 + FOOT_UP * .066
        knee = sagittal_knee(hip, ankle, bend=-1)
        toe = shoe + FOOT_AXIS * .115
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, fingers, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + FOOT_AXIS * .066, None),
        })
    return bones


def tube(surface, nodes, start, end, radius, tones, *, sides=12):
    direction = (end - start).normalized()
    normal = RIGHT if abs(direction.x) < .85 else UP
    across = (normal - direction * normal.dot(direction)).normalized()
    up = across.cross(direction)
    colors = tuple(map(rgb, tones))
    rings = []
    for name, point in zip(nodes, (start, end), strict=True):
        joint = surface.basis(name)
        inverse = joint.inverted()
        ring = []
        for index in range(sides):
            angle = index * 2 * pi / sides
            offset = radius * (cos(angle) * across + sin(angle) * up)
            color = colors[min(index * len(colors) // sides, len(colors) - 1)]
            ring.append(surface.point(joint, inverse @ (point + offset), ((name, 1),), color))
        rings.append(ring)
    surface.bridge(*rings)
    surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))


def gripping_hands(surface, side, wrist):
    hand = f"Palm.{side}"
    sign = 1 if side == "R" else -1
    hand_basis = surface.basis(hand)
    handle_basis = surface.basis(HANDLE)
    grip_center = sign * GRIP_WIDTH
    grip = ((HANDLE, 1),)
    # The wrist turns as the elbows travel. The closed hand takes the handle's
    # orientation, with a graded transition across the back of the hand.
    palm = [
        surface.ring(hand_basis, .016, .023, .021, "skin", weights(hand, HANDLE, .37)),
        surface.ring(handle_basis, -.026, .027, .033, "skin", grip, center_x=grip_center + sign * .009),
        surface.ring(handle_basis, -.015, .020, .033, "skin", grip, center_x=grip_center + sign * .010),
    ]
    surface.patch(wrist, palm[0])
    surface.patch(palm[0], palm[1])
    surface.bridge(palm[1], palm[2])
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
                radius = .01255 + depth * taper * (1 + sin(around))
                point = (grip_center + sign * radius * sin(angle), -radius * cos(angle),
                         center + width * taper * cos(around))
                ring.append(surface.point(handle_basis, point, grip, lit_color("skin", angle + around * .24)))
            rings.append(ring)
        for first, last in zip(rings, rings[1:]):
            surface.bridge(first, last)
        surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))

    for height, width, finish in ((.025,.007,204),(.009,.0075,215),(-.007,.007,211),(-.022,.0063,188)):
        wrap(height, width, -18, finish, .0056, 22)
    wrap(.035, .008, 31, -182, .0070, 23)


def braced_footwear(surface, side):
    first = len(surface.points)
    standing_footwear(surface, side)
    shoe = surface.basis(f"Toe contact.{side}")
    inverse = shoe.inverted()
    for vertex in range(first, len(surface.points)):
        point = inverse @ surface.points[vertex]
        if point.z < -.0235:
            point.z = -.0257
            surface.points[vertex] = shoe @ point


def fit_bench(surface):
    # The supported pelvis stays fixed. Flatten the underside at the seat,
    # leaving the forward thigh sections and their contour intact.
    hips = {"Pelvis", "Thigh.R", "Thigh.L"}
    for index, (point, binds) in enumerate(zip(surface.points, surface.skin, strict=True)):
        if point.y < .117 and point.z < SEAT_TOP + .006 and hips.intersection(name for name, _ in binds):
            surface.points[index].z = SEAT_TOP + .00025


def add_cable_handle(model):
    matrix = model.basis(HANDLE)
    for sign in (-1, 1):
        branches = (Vector((sign * GRIP_WIDTH, 0, -.076)), Vector((sign * GRIP_WIDTH, 0, .076)))
        tube(model, (HANDLE, HANDLE), *(matrix @ point for point in branches), .012,
             ("685643", "91856c", "dbc09a"))
        for grip_point in branches:
            tube(model, (HANDLE, HANDLE), matrix @ grip_point, matrix @ (HANDLE_EYE - FORWARD * .018),
                 .0085, ("8b593f", "b67d51", "dda36a"))
    tube(model, (HANDLE, HANDLE), matrix @ (HANDLE_EYE - FORWARD * .027), matrix @ HANDLE_EYE,
         .015, ("8b593f", "b67d51", "dda36a"))
    tube(model, (HANDLE, OUTLET), matrix @ HANDLE_EYE, ANCHOR, .0036, ("3d5253", "566b66", "75837b"))


def fit_equipment(surface):
    fit_bench(surface)
    add_cable_handle(surface)


def add_station(material):
    beam = ("425751", "5a746a", "94a99c")
    pad = ("34494f", "506f77", "71919a")
    metal = ("526c64", "69887c", "a6bcb0")
    add_box_prop("Row bench pad", material, (((-.186, -.315, SEAT_TOP - .063), (.186, .094, SEAT_TOP), pad),))
    add_box_prop("Row station frame", material, (
        ((-.275, -.322, .000), (.275, -.243, .047), beam),
        ((-.291, 1.141, .000), (.291, 1.295, .047), beam),
        ((-.062, -.301, .047), (.062, 1.244, .100), metal),
        ((-.065, -.231, .092), (.065, -.130, SEAT_TOP - .063), beam),
        ((-.284, .668, .058), (.284, .787, .108), metal),
        ((-.160, .745, .102), (-.087, .779, .164), beam),
        ((.087, .745, .102), (.160, .779, .164), beam),
        ((-.098, 1.170, .069), (.098, 1.269, .829), beam),
        ((-.084, ANCHOR.y, HANDLE_HEIGHT - .058), (.084, 1.276, HANDLE_HEIGHT + .058), metal),
        ((-.034, ANCHOR.y, HANDLE_HEIGHT - .028), (.034, ANCHOR.y + .006, HANDLE_HEIGHT + .028), beam),
    ))
    for side, sign in (("R", 1), ("L", -1)):
        name = f"Footplate.{side}"
        add_box_prop(name, material, (((-.070, -.143, -.047), (.070, .147, -.026), metal),))
        point = shoe_location(sign)
        bpy.data.objects[name].matrix_world = bone_frame(point, point + FOOT_AXIS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/seated-cable-row.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    # Bind the cloth halfway into the pull so sleeve and wrist geometry
    # can deform in either direction without compressing into a tight fold.
    middle = (PHASES["pull"]["start"] + PHASES["hold"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(middle), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=gripping_hands, shoes=braced_footwear, extras=fit_equipment,
                         connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                         sleeve_trim={"R": "fabric", "L": "fabric"}, trouser_profile=PELVIS_PROFILE,
                         shoulder_smoothing=False, shirt_options={"shoulder_starts": {"R": 17, "L": 8}},
                         arm_profile=((.036, .054, .052), (.074, .056, .055), *ARM[1:]))
    add_station(avatar.data.materials[0])
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Seated cable row · controlled return", markers=markers, duration=DURATION)
    camera(THREE_QUARTER_CAMERA, (2.65, 2.27, 1.46), (0, .48, .71), 2.13)
    bpy.context.scene.camera = camera(SIDE_CAMERA, (3.4, .45, .71), (0, .45, .71), 2.15)
    camera("Rear · handle alignment", (1.45, -2.80, 1.18), (0, .40, .71), 2.06)
    camera(FRONT_CAMERA, (0, 3.40, 1.33), (0, .42, .71), 1.98)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
