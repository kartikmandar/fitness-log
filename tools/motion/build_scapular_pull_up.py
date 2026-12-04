#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author an original straight-arm, fixed-bar scapular pull-up."""

import argparse
from math import cos, radians, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_pull_up import BAR, BAR_CENTER, FORWARD, GRIP_X, PALM_REACH, UP, add_shaft, add_station, eased_phase, overhand_wrap, sagittal_axis
from build_pushup import FPS, RIGHT, ROOT, TORSO_PROFILE, animate, blend_amount, camera, export_glb, make_rig, standing_footwear
from build_shoulder_blade_set import blade_profile, scapular_torso
from build_single_arm_row import elbow_in_plane
from pushup_avatar import ARM, model_avatar


MOTION_ID = "oedb-1435"
FILENAME = "scapular-pull-up.glb"
DURATION = 5.5
PHASES = {
    "hang": {"start": 0.0, "cue": "Hold the bar with a closed overhand grip. Start in a steady hang with your arms long."},
    "set": {"start": .5, "cue": "Draw your shoulder blades down and slightly together. Let your body rise a little with straight elbows."},
    "hold": {"start": 1.8, "cue": "Pause with your neck long, elbows straight, and legs quiet."},
    "lower": {"start": 3.0, "cue": "Lower slowly until your shoulders rise back toward your ears."},
    "reset": {"start": 4.7, "cue": "Settle into the same steady hang."},
}


def active_amount(seconds):
    return eased_phase(seconds, *(PHASES[name]["start"] for name in ("set", "hold", "lower", "reset")))


def pose_at(seconds):
    active = active_amount(seconds)
    pelvis = Vector((0, -.038, 1.245 + .055 * active))
    spine = sagittal_axis(-2)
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
    upper, forearm = .309, .270
    arm_span = sqrt(upper**2 + forearm**2 - 2 * upper * forearm * cos(radians(176)))
    for side, sign in (("R", 1), ("L", -1)):
        grip = BAR_CENTER + RIGHT * (sign * GRIP_X)
        wrist = grip - sagittal_axis(5.3 + 1.8 * active) * PALM_REACH
        shoulder = Vector((sign * (.177 - .008 * active), chest.y - .004 - .019 * active, 0))
        horizontal = (wrist - shoulder).xy.length
        shoulder.z = wrist.z - sqrt(arm_span**2 - horizontal**2)
        # The shoulder girdle moves around the near-fixed upper limbs as the
        # ribs and pelvis rise. The elbow keeps the same slight soft bend.
        elbow = elbow_in_plane(shoulder, wrist, Vector((sign * .12, -.95, 0)))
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


def animate_shoulder_blades(avatar, rig):
    avatar.shape_key_add(name="Basis")
    shape = avatar.shape_key_add(name="Bilateral scapular depression")
    spine = rig.data.bones["Spine"].matrix_local
    inverse = spine.inverted()
    group = avatar.vertex_groups["Spine"].index
    for vertex in avatar.data.vertices:
        if len(vertex.groups) != 1 or vertex.groups[0].group != group:
            continue
        x, axial, posterior = inverse @ vertex.co
        if not .310 < axial < .557 or posterior < .045 or not .027 < abs(x) < .143:
            continue
        inner = blend_amount(min(1, (abs(x) - .027) / .025))
        outer = blend_amount(min(1, (.143 - abs(x)) / .032))
        rear = blend_amount(min(1, (posterior - .045) / .037))
        edges = blend_amount(min(1, (axial - .310) / .060, (.557 - axial) / .035))
        displacement = blade_profile(x, axial) * inner * outer * rear * edges
        delta = Vector((-.009 if x > 0 else .009, -.024, .006)) * displacement
        shape.data[vertex.index].co = vertex.co + spine.to_3x3() @ delta

    scene = bpy.context.scene
    for frame in range(scene.frame_start, scene.frame_end + 1):
        shape.value = active_amount((frame - 1) / FPS)
        shape.keyframe_insert(data_path="value", frame=frame)
    for curve in avatar.data.shape_keys.animation_data.action.fcurves:
        for point in curve.keyframe_points:
            point.interpolation = "LINEAR"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{FILENAME}")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bind_time = (PHASES["set"]["start"] + PHASES["hold"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(bind_time), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=overhand_wrap, shoes=standing_footwear, rounded_elbows=True,
                          sleeve_trim={"R": "fabric", "L": "fabric"}, extras=add_shaft, connected_hands=True,
                          ankle_cuffs=True, shirt_profile=TORSO_PROFILE, shirt_builder=scapular_torso,
                          shirt_options={"opening_rows": (.510, .580)},
                          arm_profile=((.036,.050,.050), (.065,.053,.051), (.090,.054,.052), *ARM[3:]))
    add_station(avatar.data.materials[0])
    animate(rig, pose_at, clip="Scapular pull-up · straight-arm hang", duration=DURATION,
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()])
    animate_shoulder_blades(avatar, rig)
    bpy.context.scene.frame_set(1)
    camera("Rear · shoulder blades", (0, -4.25, 1.85), (0, 0, 1.85), 1.55)
    bpy.context.scene.camera = camera("Side · right and rear", (4.20, -.81, 1.49), (0, .13, 1.30), 2.81)
    camera("Front · centered", (0, 4.21, 1.36), (0, -.04, 1.28), 2.81)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve(), morph=True, animation_mode="SCENE")
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
