#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original Fitness Log Bodyweight Bulgarian Split Squat."""

import argparse
from math import cos, pi, radians, sin
from pathlib import Path

import bpy
from mathutils import Vector

from build_bodyweight_split_squat import fit_knee_crease
from build_pushup import RIGHT, ROOT, add_box_prop, animate, camera, export_glb, make_rig, relaxed_hand, standing_footwear
from build_reverse_lunge import knee_at, progress
from pushup_avatar import model_avatar


MOTION_ID = "oedb-988"
FILENAME = "bodyweight-bulgarian-split-squat.glb"
DURATION, HALF = 14.0, 7.0
PHASE_OFFSETS = {"setup": 0.0, "lower": .45, "bottom": 1.85, "rise": 2.35, "reset": 3.75, "switch": 4.0}
FORM_SOURCES = (
    "https://mil-sport.ch/en/topics/exercise/7707",
    "https://eim-oc.rutgers.edu/images/PDFs/Simple_Effective_Program_for_All.pdf#page=3",
)
FRONT_CAMERA = "Front · knee tracking"
SIDE_CAMERA = "Side · rear foot support"
EXTRA_CAMERA = "Three-quarter · both contacts"
SUPPORT = "Rear foot support"
BENCH_HEIGHT = .365
REAR_ANKLE_DEPTH = -.615
REAR_SHOE_PITCH = 220
INSTEP_DROP = .094
SOLE_LEVEL = .00055
REAR_ANKLE_HEIGHT = BENCH_HEIGHT + INSTEP_DROP + SOLE_LEVEL
FRONT_ANKLE_HEIGHT = .107
FLOOR_FOOT = (0, FRONT_ANKLE_HEIGHT, 0)
REAR_FOOT = (REAR_ANKLE_DEPTH, REAR_ANKLE_HEIGHT, REAR_SHOE_PITCH)
NEUTRAL = Vector((0, -.025, .842))


def coach_phases():
    phases = {}
    for offset, lead, rear in ((0, "right", "left"), (HALF, "left", "right")):
        cues = {
            "setup": f"Plant your whole {lead} foot. Rest the top of your {rear} foot on a sturdy support behind you.",
            "lower": f"Bend your front hip and knee to lower your hips. Guide your {lead} knee in the direction of your toes.",
            "bottom": f"Pause with your front thigh near level and your {rear} knee above the floor. Keep both feet in place.",
            "rise": "Drive through your whole front foot to stand. Keep your pelvis facing forward.",
            "reset": "Finish tall with your front foot flat and your rear instep still on the support.",
            "switch": f"Step your {rear} foot down before placing your {lead} instep on the support to switch sides.",
        }
        for action, start in PHASE_OFFSETS.items():
            phase = f"{action}_{rear if action == 'switch' else lead}"
            phases[phase] = {"start": round(offset + start, 2), "cue": cues[action]}
    return phases


def shoe_axes(pitch):
    angle = radians(pitch)
    return Vector((0, cos(angle), sin(angle))), Vector((0, -sin(angle), cos(angle)))


def foot_at(sign, depth, height, pitch):
    ankle = Vector((sign * .120, depth, height))
    along, up = shoe_axes(pitch)
    sole = ankle + along * .048 - up * .081
    return ankle, along, sole


def split_position(lead, depth):
    return Vector((lead * .022, -.212 - .054 * depth, .831 - .368 * depth))


def dismount(part):
    # Lift the instep off the bench before turning the shoe and advancing it.
    advance = progress(part, .16, .86)
    lift = progress(part, 0, .28)
    landing = progress(part, .54, 1)
    straighten = progress(part, .13, .76)
    high = .585
    return (
        REAR_ANKLE_DEPTH * (1 - advance),
        REAR_ANKLE_HEIGHT + (high - REAR_ANKLE_HEIGHT) * lift - (high - FRONT_ANKLE_HEIGHT) * landing,
        (REAR_SHOE_PITCH - 360) * (1 - straighten),
    )


def stance(seconds, lead):
    if seconds < PHASE_OFFSETS["switch"]:
        depth = progress(seconds, PHASE_OFFSETS["lower"], PHASE_OFFSETS["bottom"])
        depth -= progress(seconds, PHASE_OFFSETS["rise"], PHASE_OFFSETS["reset"])
        return split_position(lead, depth), depth, {lead: FLOOR_FOOT, -lead: REAR_FOOT}

    if seconds <= 5.32:
        part = (seconds - PHASE_OFFSETS["switch"]) / (5.32 - PHASE_OFFSETS["switch"])
        transfer = progress(part, 0, 1)
        pelvis = split_position(lead, 0).lerp(NEUTRAL, transfer)
        pelvis.x += lead * .047 * sin(transfer * pi)
        return pelvis, 0, {lead: FLOOR_FOOT, -lead: dismount(part)}

    part = min(1, max(0, (seconds - 5.47) / (6.86 - 5.47)))
    transfer = progress(part, 0, 1)
    pelvis = NEUTRAL.lerp(split_position(-lead, 0), transfer)
    pelvis.x -= lead * .047 * sin(transfer * pi)
    return pelvis, 0, {lead: dismount(1 - part), -lead: FLOOR_FOOT}


def pose_at(seconds):
    lead = 1 if seconds < HALF or seconds >= DURATION else -1
    pelvis, depth, feet = stance(seconds % HALF, lead)
    pitch = radians(4.5 + 6.5 * depth)
    spine = Vector((0, sin(pitch), cos(pitch)))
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
        ankle, along, sole = foot_at(sign, *feet[sign])
        hip = pelvis + RIGHT * (sign * .105)
        knee = knee_at(hip, ankle)
        shoulder = chest + RIGHT * (sign * .181)
        upper = Vector((sign * .132, -.045 + .06 * depth, -1)).normalized()
        lower = Vector((-sign * .052, .18 + .19 * depth, -1)).normalized()
        elbow = shoulder + upper * .309
        wrist = elbow + lower * .27
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + lower * .106, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, ankle + along * .10, None),
            f"Toe contact.{side}": (sole, sole + along * .066, None),
        })
    return bones


def contact_footwear(surface, side):
    """Use the same shoe for each lead, including flat sole and dorsal contact patches."""
    start = len(surface.points)
    standing_footwear(surface, side)
    along, up = shoe_axes(REAR_SHOE_PITCH)
    base = .048 * along.z - .081 * up.z
    basis = surface.basis(f"Toe contact.{side}")
    inverse = basis.inverted()
    for index in range(start, len(surface.points)):
        local = inverse @ surface.points[index]
        local.z = max(local.z, -.026 + SOLE_LEVEL)
        # Flatten the small part of the upper that rests on the padded edge.
        rear_height = base + local.y * along.z + local.z * up.z
        on_instep = .082 < local.y < .137 and local.z > .043
        if rear_height < -INSTEP_DROP or (on_instep and rear_height < -.082):
            local.z += (-INSTEP_DROP - rear_height) / up.z
        surface.points[index] = basis @ local


def add_support(material):
    cushion = ("926c52", "b48d6a", "d5b08b")
    frame = ("45515e", "647684", "899ca5")
    caps = ("364149", "546775", "6d8188")
    boxes = [
        ((-.29, -1.12, .311), (.29, -.715, BENCH_HEIGHT), cushion),
        ((-.245, -1.081, .275), (.245, -.761, .311), frame),
    ]
    for left, right in ((-.267, -.21), (.21, .267)):
        for back, front in ((-1.071, -1.013), (-.826, -.768)):
            boxes.append(((left, back, .028), (right, front, .311), frame))
            boxes.append(((left - .017, back - .018, 0), (right + .017, front + .018, .028), caps))
    add_box_prop(SUPPORT, material, boxes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations" / FILENAME)
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    phases = coach_phases()
    rig = make_rig(lambda _: pose_at(5.41), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_sources"] = list(FORM_SOURCES)
    rig["coach"] = phases
    avatar = model_avatar(rig, hands=relaxed_hand, shoes=contact_footwear, extras=fit_knee_crease,
                          rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                          shoulder_smoothing=False, arm_blend=(.035, .235), hip_blend=(.005, .235),
                          knee_blend=(.095, .162), sleeve_trim={"R": "seam", "L": "seam"})
    add_support(avatar.data.materials[0])
    markers = [(phase["start"], name.replace("_", " ").title()) for name, phase in phases.items()]
    animate(rig, pose_at, clip="Bodyweight Bulgarian split squat · alternate leads", markers=markers, duration=DURATION)
    bpy.context.scene.render.resolution_y = bpy.context.scene.render.resolution_x
    camera(FRONT_CAMERA, (0, 3.40, 1.78), (0, -.43, .84), 2.12)
    bpy.context.scene.camera = camera(SIDE_CAMERA, (3.40, -.42, 1.16), (0, -.41, .83), 2.17)
    camera(EXTRA_CAMERA, (2.50, 2.05, 1.54), (0, -.42, .83), 2.17)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
