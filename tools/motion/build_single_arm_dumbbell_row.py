#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author an original standing three-point single-arm dumbbell row."""

import argparse
from math import cos, pi, radians, sin
from pathlib import Path

import bpy
from mathutils import Vector

from build_band_row import body_axis
from build_dumbbell_bench_press import GRIP_REACH, dumbbells, press_hand
from build_kickstand_hinge import knee_toward_toes
from build_pull_up import eased_phase
from build_pushup import RIGHT, ROOT, add_box_prop, animate, camera, export_glb, make_rig, rgb
from build_single_arm_row import elbow_in_plane
from pushup_avatar import ARM, flat_standing_footwear, model_avatar, smoothstep


MOTION_ID = "oedb-2502"
FILENAME = "single-arm-dumbbell-row.glb"
DURATION = 5.2
BENCH = "Flat hand support"
BENCH_TOP = .455
LIFT = "Grip weight.R"
ROLLS = {joint: pi / 2 for joint in ("Palm.R", LIFT)}
PHASES = {
    "setup": {"start": 0.0, "cue": "Plant both feet with your left foot forward. Place your left palm on a sturdy bench and let the dumbbell hang from your right hand."},
    "pull": {"start": .45, "cue": "Draw your right elbow back toward your hip. Keep your chest and hips facing the floor."},
    "hold": {"start": 1.95, "cue": "Pause with the weight beside your lower ribs and your wrist in line with your forearm."},
    "lower": {"start": 2.95, "cue": "Lower smoothly until your arm is long. Keep the same stance and hand support."},
    "reset": {"start": 4.65, "cue": "Settle into the same position. Switch your hand and stance to work the other side."},
}


def pose_at(seconds):
    pulled = eased_phase(seconds, *(PHASES[key]["start"] for key in ("pull", "hold", "lower", "reset")))
    pelvis = Vector((0, -.158, .795))
    spine = body_axis(72)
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
        hip = pelvis + RIGHT * (sign * .100)
        ankle = Vector((sign * .177, -.435 if side == "R" else .082, .107))
        knee = knee_toward_toes(hip, ankle)
        shoe = ankle + Vector((0, .048, -.081))
        toe = shoe + Vector((0, .121, .008))
        shoulder = chest + RIGHT * (sign * .176)
        if side == "L":
            wrist = Vector((-.278, .632, BENCH_TOP + .022))
            elbow = elbow_in_plane(shoulder, wrist, Vector((-.38, -.5, -.8)))
            hand_axis = Vector((0, 1, -.105)).normalized()
        else:
            shoulder += Vector((.004, -.015, .002)) * pulled
            upper = radians(2 + 70 * pulled)
            upper_axis = Vector((.14 + .024 * pulled, -sin(upper), -cos(upper))).normalized()
            elbow = shoulder + upper_axis * .309
            forearm = radians(4.5 + 6.5 * pulled)
            hand_axis = Vector((0, sin(forearm), -cos(forearm)))
            wrist = elbow + hand_axis * .270
            grip = wrist + hand_axis * GRIP_REACH
            weight = (grip, grip + hand_axis * .08, "Palm.R")
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + hand_axis * .106, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + Vector((0, .066, 0)), None),
        })
    bones[LIFT] = weight
    return bones


def hands(surface, side, wrist):
    if side == "R":
        press_hand(surface, side, wrist)
        return
    name = "Palm.L"
    basis = surface.basis(name)
    binding = ((name, 1),)

    def pads(profile, *, lateral=0):
        rings = []
        for axial, width, depth in profile:
            ring = surface.ring(basis, axial, width, depth, "skin", binding, center_x=lateral)
            for index in ring:
                point = surface.points[index]
                if axial > .028 and point.z < BENCH_TOP + .004:
                    point.z = BENCH_TOP + .0005
            rings.append(ring)
        for first, last in zip(rings, rings[1:]):
            surface.bridge(first, last)
        surface.faces.append(tuple(rings[-1]))
        return rings[0]

    palm = pads(((.014,.025,.018), (.029,.034,.021), (.052,.039,.020), (.073,.036,.014), (.086,.030,.012)))
    surface.patch(wrist, palm)
    for lateral, length in ((-.025,.041), (-.008,.050), (.009,.046), (.026,.038)):
        fingers = pads(((.071,.009,.009), (.092,.008,.010), (.081 + length,.007,.010), (.089 + length,.005,.009)),
                       lateral=lateral)
        surface.faces.append(tuple(reversed(fingers)))
    thumb = pads(((.035,.010,.011), (.054,.012,.014), (.076,.009,.010), (.087,.006,.010)), lateral=.033)
    surface.faces.append(tuple(reversed(thumb)))


def fit_sleeve_and_add_dumbbell(surface):
    arm = "Upper arm.R"
    inverse = surface.basis(arm).inverted()
    sleeve_tone = rgb("386c7c")
    for index, (point, bind) in enumerate(zip(surface.points, surface.skin, strict=True)):
        if any(joint == arm for joint, _ in bind):
            lateral, axial, _ = inverse @ point
            # Taper the inside of the working sleeve where it meets the ribs.
            along = smoothstep((axial - .012) / .042) * smoothstep((.180 - axial) / .072)
            inside = smoothstep((.015 - lateral) / .065)
            point.x += .015 * along * inside
            # Ease the baked lighting at the outside shoulder seam.
            outside = smoothstep((lateral + .018) / .064)
            fabric = smoothstep((.132 - axial) / .038)
            mix = .70 * along * outside * fabric
            surface.colors[index] = tuple(color + mix * (tone - color)
                                          for color, tone in zip(surface.colors[index], sleeve_tone, strict=True))
    dumbbells(surface, sides="R")


def add_support(material):
    padding = ("3b594d", "55786a", "91a997")
    frame = ("425358", "5b6d72", "8b9b9e")
    add_box_prop(BENCH, material, (
        ((-.475, .315, .405), (-.124, .925, BENCH_TOP), padding),
        ((-.432, .350, .375), (-.167, .890, .405), frame),
        ((-.341, .387, .039), (-.259, .445, .375), frame),
        ((-.341, .798, .039), (-.259, .856, .375), frame),
        ((-.456, .365, 0), (-.139, .474, .039), frame),
        ((-.456, .775, 0), (-.139, .884, .039), frame),
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{FILENAME}")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bind_time = (PHASES["pull"]["start"] + PHASES["hold"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(bind_time), motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=hands, shoes=flat_standing_footwear, connected_hands=True,
                          extras=fit_sleeve_and_add_dumbbell,
                          rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                          sleeve_trim={"R": "fabric", "L": "fabric"},
                          arm_profile=((.036,.051,.049), (.071,.054,.051), *ARM[1:]))
    add_support(avatar.data.materials[0])
    animate(rig, pose_at, clip="Single-arm dumbbell row · three-point support", duration=DURATION, rolls=ROLLS,
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()])
    camera("Three-quarter · right", (2.60, 2.95, 1.66), (-.07, .19, .62), 1.90)
    bpy.context.scene.camera = camera("Side · working arm", (3.4, .18, 1.19), (-.05, .18, .63), 1.85)
    camera("Front · centered", (-.05, 3.40, 1.31), (-.05, .18, .62), 1.85)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
