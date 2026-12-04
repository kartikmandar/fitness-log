#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log fixed-bar inverted row."""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_pushup import RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig, rgb, standing_footwear
from pushup_avatar import ARM, lit_color, model_avatar, weights


MOTION_ID = "oedb-1198"
DURATION = 5.0
BAR = "Fixed row bar"
FRAME = "Grounded row rack"
BAR_CENTER = Vector((0, -.154, .895))
BAR_RADIUS = .015
GRIP_HALF_WIDTH = .235
FOOT_UP = Vector((0, -.58, .815)).normalized()
ROLLS = {joint: pi for joint in ("Pelvis", "Spine", "Neck", "Head")}
PHASES = {
    "setup": {"start": 0.0, "cue": "Take a closed overhand grip on a fixed low bar. Plant both heels and start with long arms."},
    "pull": {"start": .45, "cue": "Keep your ribs and hips together as you draw both elbows back."},
    "hold": {"start": 2.0, "cue": "Bring your chest close to the bar. Keep your neck long and both heels down."},
    "lower": {"start": 2.55, "cue": "Lower your chest and hips together as you straighten your arms."},
    "reset": {"start": 4.50, "cue": "Settle with both heels planted and your grip in the same place."},
}


def progress_at(seconds):
    pull, hold, lower, reset = (PHASES[name]["start"] for name in ("pull", "hold", "lower", "reset"))
    if seconds <= pull or seconds >= reset:
        return 0
    if seconds < hold:
        return blend_amount((seconds - pull) / (hold - pull))
    if seconds <= lower:
        return 1
    return 1 - blend_amount((seconds - lower) / (reset - lower))


def elbow_between(shoulder, wrist, sign):
    ray = wrist - shoulder
    length = ray.length
    axis = ray.normalized()
    hint = Vector((sign * .34, .075, -1))
    direction = (hint - axis * hint.dot(axis)).normalized()
    along = (.309 ** 2 - .270 ** 2 + length ** 2) / (2 * length)
    return shoulder + axis * along + direction * sqrt(.309 ** 2 - along ** 2)


def pose_at(seconds):
    lift = progress_at(seconds)
    pitch = radians(16.8 + 22.8 * lift)
    axis = Vector((0, cos(pitch), sin(pitch)))
    ankle_center = Vector((0, -.94, .081))
    pelvis = ankle_center + axis * .760
    shoulders = pelvis + axis * .540
    neck = shoulders + axis * .035
    head = neck + axis * .125
    bones = {
        "Pelvis": (pelvis, pelvis + axis * .17, None),
        "Spine": (pelvis, shoulders, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + axis * .185, "Neck"),
        BAR: (BAR_CENTER, BAR_CENTER + Vector((0, .1, 0)), None),
    }
    for side, sign in (("R", 1), ("L", -1)):
        offset = RIGHT * (sign * .095)
        ankle = ankle_center + offset
        knee = ankle + axis * .365
        hip = pelvis + offset
        shoe = ankle + Vector((0, -.039, .035))
        toe = shoe + FOOT_UP * .130
        shoulder = shoulders + RIGHT * (sign * .178)
        grip = BAR_CENTER + RIGHT * (sign * GRIP_HALF_WIDTH)
        # Keep the grip closed while the forearm angle changes below the bar.
        reach = (grip - shoulder).normalized()
        approach = reach.lerp(Vector((0, -.25, .968)).normalized(), lift).normalized()
        wrist = grip - approach * .060
        elbow = elbow_between(shoulder, wrist, sign)
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, grip, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + FOOT_UP * .066, None),
        })
    return bones


def overhand_grip(surface, side, wrist):
    hand = f"Palm.{side}"
    sign = 1 if side == "R" else -1
    center = sign * GRIP_HALF_WIDTH
    bar = surface.basis(BAR)
    bind = ((BAR, 1),)
    wrist_ring = surface.ring(surface.basis(hand), .019, .025, .022, "skin", weights(hand, BAR, .35))

    def palm_ring(height, width, depth, toward_head):
        return [surface.point(bar, (center + width * cos(angle), toward_head + depth * sin(angle), height),
                              bind, lit_color("skin", angle))
                for angle in (step * pi / 8 for step in range(16))]

    base = palm_ring(-.031, .031, .021, .010)
    palm = palm_ring(-.017, .034, .024, .012)
    surface.patch(wrist, wrist_ring)
    surface.patch(wrist_ring, base)
    surface.bridge(base, palm)
    surface.faces.append(tuple(palm))

    def finger_wrap(offset, width, start, end, depth, sections):
        rings = []
        for step in range(sections + 1):
            fraction = step / sections
            angle = radians(start + (end - start) * fraction)
            taper = 1 - .50 * max(0, (fraction - .75) / .25) ** 2
            ring = []
            for corner in range(8):
                around = corner * pi / 4
                radius = BAR_RADIUS + .00060 + depth * taper * (1 + sin(around))
                point = (center + sign * offset + width * taper * cos(around),
                         radius * sin(angle), radius * cos(angle))
                ring.append(surface.point(bar, point, bind, lit_color("skin", angle + around * .24)))
            rings.append(ring)
        for first, last in zip(rings, rings[1:]):
            surface.bridge(first, last)
        surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))

    for offset, width, end in ((-.024,.0078,-100),(-.008,.0078,-108),(.008,.0073,-103),(.024,.0067,-91)):
        finger_wrap(offset, width, 159, end, .006, 25)
    finger_wrap(-.032, .009, 163, 305, .008, 15)


def planted_heel(surface, side):
    first = len(surface.points)
    standing_footwear(surface, side)
    for point in surface.points[first:]:
        if point.z < .010:
            point.z = .0002


def barbell(surface):
    basis = surface.basis(BAR)
    bind = ((BAR, 1),)
    palette = tuple(map(rgb, ("435754", "6e8480", "b3c2b9")))
    rings = []
    for axial in (-.658, -.295, .295, .658):
        ring = []
        for step in range(24):
            angle = step * pi / 12
            shade = palette[0 if sin(angle) < -.3 else 2 if sin(angle) > .6 else 1]
            ring.append(surface.point(basis, (axial, BAR_RADIUS * cos(angle), BAR_RADIUS * sin(angle)), bind, shade))
        rings.append(ring)
    for first, last in zip(rings, rings[1:]):
        surface.bridge(first, last)
    surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))


def add_rack(material):
    beam = ("425751", "5a746a", "94a99c")
    brace = ("526c64", "69887c", "a6bcb0")
    anchor = ("34494f", "506f77", "71919a")
    boxes = []
    for left, right in ((-.671, -.605), (.605, .671)):
        boxes += [
            ((left - .055, -.77, 0), (right + .055, .39, .041), anchor),
            ((left, -.68, .041), (right, -.61, .962), beam),
            ((left, -.61, .856), (right, -.129, .887), brace),
            ((left - .010, -.192, .881), (right + .010, -.117, .905), brace),
        ]
    boxes.append(((-.614, -.713, .041), (.614, -.647, .074), beam))
    add_box_prop(FRAME, material, boxes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/inverted-row.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    mid = (PHASES["pull"]["start"] + PHASES["hold"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(mid), motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=overhand_grip, shoes=planted_heel, extras=barbell,
                         connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                         shoulder_smoothing=False, shirt_options={"shoulder_starts": {"R": 8, "L": 17}},
                         trouser_sides="LR", sleeve_trim={"R": "fabric", "L": "fabric"},
                         arm_profile=((.036,.052,.049), (.074,.055,.052), *ARM[1:]))
    add_rack(avatar.data.materials[0])
    animate(rig, pose_at, clip="Inverted row · fixed bar and planted heels", rolls=ROLLS, duration=DURATION,
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()])
    overhead = camera("Overhead · full body", (0, -.18, 3.6), (0, -.18, .52), 2.15)
    overhead.rotation_euler = (overhead.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right and raised", (3.1, .52, 1.15), (0, -.18, .54), 2.3)
    camera("Three-quarter · right", (2.36, 1.81, 1.48), (0, -.18, .51), 2.26)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
