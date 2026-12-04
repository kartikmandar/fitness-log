#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log strict overhand pull-up."""

import argparse
from math import atan2, cos, degrees, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_pushup import (
    RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig, rgb, standing_footwear,
)
from pushup_avatar import lit_color, model_avatar


MOTION_ID = "oedb-475"
DURATION = 5.5
BAR = "Fixed pull-up bar"
FRAME = "Grounded pull-up station"
BAR_CENTER = Vector((0, 0, 2.46))
BAR_RADIUS = .016
GRIP_X = .244
PALM_REACH = .066
FRONT_CAMERA = "Front · hanging grip"
SIDE_CAMERA = "Side · right and forward"
UP = Vector((0, 0, 1))
FORWARD = Vector((0, 1, 0))
PHASES = {
    "hang": {"start": 0.0, "cue": "Use a closed overhand grip just wider than your shoulders. Let your arms extend and keep your legs quiet."},
    "set": {"start": .42, "cue": "Draw your shoulder blades slightly down before your elbows bend much."},
    "pull": {"start": .84, "cue": "Drive your elbows down as your body rises. Keep your ribs and hips steady."},
    "top": {"start": 2.10, "cue": "Let your chin clear the bar with your neck neutral."},
    "lower": {"start": 2.62, "cue": "Lower with control until your arms extend again."},
    "reset": {"start": 4.72, "cue": "Return to a steady hanging position before the next repetition."},
}


def eased_phase(seconds, start, peak, release, reset):
    if seconds <= start or seconds >= reset:
        return 0
    if seconds < peak:
        return blend_amount((seconds - start) / (peak - start))
    if seconds <= release:
        return 1
    return 1 - blend_amount((seconds - release) / (reset - release))


def sagittal_axis(angle):
    return Vector((0, sin(radians(angle)), cos(radians(angle))))


def elbow_at(shoulder, wrist, track_x):
    displacement = wrist - shoulder
    distance = displacement.length
    axis = displacement / distance
    upper, forearm = .309, .270
    along = (upper ** 2 - forearm ** 2 + distance ** 2) / (2 * distance)
    center = shoulder + axis * along
    radius = sqrt(upper ** 2 - along ** 2)
    lateral = (RIGHT - axis * axis.x).normalized()
    bend = axis.cross(RIGHT).normalized()
    offset = max(-.97, min(.97, (track_x - center.x) / (radius * lateral.x)))
    return center + radius * (lateral * offset + bend * sqrt(1 - offset ** 2))


def gripping_arm(shoulder, grip, track_x):
    # Keep the shaft level across the palm while it rolls a little about the
    # fixed grip. Align the wrist with the forearm in the sagittal plane.
    pitch = 0
    for _ in range(18):
        wrist = grip - sagittal_axis(pitch) * PALM_REACH
        elbow = elbow_at(shoulder, wrist, track_x)
        forearm = wrist - elbow
        desired = degrees(atan2(forearm.y, forearm.z))
        pitch = (pitch + desired) / 2
    wrist = grip - sagittal_axis(pitch) * PALM_REACH
    return elbow_at(shoulder, wrist, track_x), wrist


def pose_at(seconds):
    pull, top, lower, reset = (PHASES[key]["start"] for key in ("pull", "top", "lower", "reset"))
    rise = eased_phase(seconds, pull, top, lower, reset)
    girdle = eased_phase(seconds, PHASES["set"]["start"], 1.15, 3.92, reset)
    pelvis = Vector((0, -.038 - .018 * rise, 1.245 + .055 * girdle + .548 * rise))
    spine = sagittal_axis(-2 - 9.5 * rise)
    chest = pelvis + spine * .54
    neck = chest + spine * .035
    head = neck + spine * .125
    shoe_axis = sagittal_axis(110)
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
        BAR: (BAR_CENTER, BAR_CENTER + FORWARD * .10, None),
    }

    for side, sign in (("R", 1), ("L", -1)):
        # A small symmetric girdle adjustment precedes the large lift. The
        # arm lengths remain fixed and the bar passes through both hand axes.
        shoulder = chest + Vector((sign * (.177 - .003 * girdle), -.004 - .020 * girdle, .043 - .048 * girdle))
        grip = BAR_CENTER + RIGHT * (sign * GRIP_X)
        elbow_track = sign * (.247 + .030 * sin(pi * rise) + .018 * rise)
        elbow, wrist = gripping_arm(shoulder, grip, elbow_track)

        hip = pelvis + RIGHT * (sign * .104)
        knee = hip + sagittal_axis(176) * .395
        ankle = knee + sagittal_axis(185) * .365
        shoe = ankle + FORWARD * .051 - UP * .053
        toe = shoe + shoe_axis * .117
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, grip, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + shoe_axis * .066, f"Shoe.{side}"),
        })
    return bones


def overhand_wrap(surface, side, wrist):
    hand = f"Palm.{side}"
    sign = 1 if side == "R" else -1
    basis = surface.basis(hand)
    bind = ((hand, 1),)
    profile = ((.018,.024,.021,.002),(.030,.029,.023,.005),(.045,.032,.018,.011))
    palm = [surface.ring(basis, axial, width, depth, "skin", bind, center_z=center)
            for axial, width, depth, center in profile]
    for first, last in zip(palm, palm[1:]):
        surface.bridge(first, last)
    surface.patch(wrist, palm[0])
    surface.faces.append(tuple(palm[-1]))

    def curl(center, width, start, end, depth, sections):
        rings = []
        for step in range(sections + 1):
            fraction = step / sections
            angle = radians(start + (end - start) * fraction)
            tip = 1 if fraction < .77 else 1 - .52 * ((fraction - .77) / .23) ** 2
            ring = []
            for corner in range(8):
                around = corner * pi / 4
                radial = BAR_RADIUS + .00065 + depth * tip * (1 + sin(around))
                point = (center + width * tip * cos(around), PALM_REACH + radial * cos(angle), radial * sin(angle))
                ring.append(surface.point(basis, point, bind, lit_color("skin", angle + around * .24)))
            rings.append(ring)
        for first, last in zip(rings, rings[1:]):
            surface.bridge(first, last)
        surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))

    # The pads meet the bar behind the four fingers. The fingers cross over
    # the shaft as individual arcs. The thumb hooks beneath on the medial side.
    curl(0, .032, 172, 282, .013, 12)
    for across, width, end in ((-.023,.008,151),(-.007,.0085,155),(.009,.0078,145),(.024,.007,132)):
        curl(sign * across, width, -101, end, .006, 22)
    curl(-sign * .035, .010, 138, 248, .008, 12)


def add_shaft(surface):
    basis = surface.basis(BAR)
    bind = ((BAR, 1),)
    for start, end, shades in (
        (-.658, -.319, ("53675f", "7c968b", "bbcbbd")),
        (-.319, -.171, ("344f50", "557475", "89a0a1")),
        (-.171, .171, ("53675f", "7c968b", "bbcbbd")),
        (.171, .319, ("344f50", "557475", "89a0a1")),
        (.319, .658, ("53675f", "7c968b", "bbcbbd")),
    ):
        colors = tuple(map(rgb, shades))
        rings = []
        for axial in (start, end):
            ring = []
            for slot in range(24):
                angle = slot * pi / 12
                y, z = BAR_RADIUS * cos(angle), BAR_RADIUS * sin(angle)
                color = colors[0] if z < -.004 else colors[2] if z > .008 else colors[1]
                ring.append(surface.point(basis, (axial, y, z), bind, color))
            rings.append(ring)
        surface.bridge(*rings)
        surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))


def add_station(material):
    beam = ("425751", "5a746a", "94a99c")
    brace = ("526c64", "69887c", "a6bcb0")
    foot = ("34494f", "506f77", "71919a")
    boxes = []
    for left, right in ((-.672, -.605), (.605, .672)):
        boxes += [
            ((left - .055, -.26, 0), (right + .055, .81, .046), foot),
            ((left, .385, .046), (right, .465, 2.505), beam),
            ((left, -.028, 2.426), (right, .432, 2.492), brace),
            ((left - .012, -.037, 2.417), (right + .012, .043, 2.501), beam),
            ((left - .012, .355, .046), (right + .012, .498, .147), brace),
        ]
    boxes.append(((-.639, .422, .076), (.639, .473, .148), brace))
    add_box_prop(FRAME, material, boxes)
    bpy.data.objects[FRAME]["hide_in_grip_zoom"] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/pull-up.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=overhand_wrap, shoes=standing_footwear, rounded_elbows=True,
                          sleeve_trim={"R": "seam", "L": "seam"}, extras=add_shaft, connected_hands=True)
    add_station(avatar.data.materials[0])
    animate(rig, pose_at, clip="Pull-up · shoulder set and controlled return",
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()], duration=DURATION)
    camera(FRONT_CAMERA, (0, 4.21, 1.26), (0, -.04, 1.26), 2.78)
    bpy.context.scene.camera = camera(SIDE_CAMERA, (4.20, .79, 1.37), (0, .13, 1.26), 2.81)
    camera("Rear · shoulder blades", (1.66, -4.11, 1.64), (0, 0, 1.25), 2.79)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
