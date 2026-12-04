#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original 45-degree Roman chair back extension for Fitness Log."""

import argparse
from math import atan2, cos, radians, sin
from pathlib import Path

import bpy
from mathutils import Vector

from build_machine_chest_press import SIDES
from build_machine_leg_press import bound_box
from build_prone_ywt_raises import reaching_hand
from build_pushup import PELVIS_PROFILE, RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig
from build_seated_cable_row import braced_footwear, tube
from pushup_avatar import ARM, Surface, model_avatar


MOTION_ID = "oedb-1143"
DURATION, FPS = 5.2, 60
FORWARD = Vector((0, 1, 0))
UP = Vector((0, 0, 1))
PLATFORM_MARKER = "Platform contact"
THIGH_MARKER = "Thigh support"
ANKLE_MARKER = "Ankle support"
PLATFORM = Vector((0, -.462, .160))
PLATE_HALF_WIDTH, PLATE_BACK, PLATE_FRONT = .208, .104, .168
HIP_WIDTH, FOOT_WIDTH = .114, .114
PAD_LATERAL, PAD_HALF_WIDTH = .127, .065
PAD_NEAR, PAD_FAR = .116, .264
PAD_FRONT = .0635
ANKLE_PAD_RADIUS = .045
FRAME = ("394f48", "536b60", "728d7e")
METAL = ("687f78", "8da397", "bdc9be")
PAD = ("354952", "4c626f", "708493")
TREAD = ("506353", "677e6b", "829781")
GRIP = ("2c3f3c", "435856", "687f78")
ACCENT = ("906a43", "b98b58", "e7ba77")
REFERENCE = "https://www.chla.org/sites/default/files/atoms/files/CHLA-COC-Core-Strength-and-Flexibility-Exercises.pdf#page=5"
PHASES = {
    "setup": {"start": 0, "cue": "Set the pad just below your hip crease under your upper thighs. Plant both feet, brace your ankles and fold your arms."},
    "lower": {"start": .48, "cue": "Hinge forward slowly at the hips. Keep your spine long and both feet pressed into the platform."},
    "bottom": {"start": 2.10, "cue": "Pause at a depth you can control while keeping the same shape through your back."},
    "rise": {"start": 2.75, "cue": "Press your thighs into the pads and bring your torso back in line with your legs."},
    "reset": {"start": 4.70, "cue": "Stop at the straight line through your shoulders, hips and legs. Keep both feet planted before the next rep."},
}


def axis(tilt):
    angle = radians(tilt)
    return sin(angle) * FORWARD + cos(angle) * UP


PLATE_NORMAL = axis(45)
TOE_AXIS = -RIGHT.cross(PLATE_NORMAL)
PLANT = PLATFORM + PLATE_NORMAL * .026
ANKLE = PLANT + PLATE_NORMAL * .086 - TOE_AXIS * .044
CALF_AXIS = axis(49)
THIGH_AXIS = axis(41)
DOWN_THIGH = -THIGH_AXIS
FRONT_THIGH = RIGHT.cross(DOWN_THIGH)
KNEE = ANKLE + CALF_AXIS * .365
HIP = KNEE + THIGH_AXIS * .395
THIGH_PAD = HIP + FRONT_THIGH * PAD_FRONT
ANKLE_PAD = ANKLE + CALF_AXIS * .051 + RIGHT.cross(CALF_AXIS) * .0746


def progress(seconds):
    if seconds <= .48 or seconds >= 4.70:
        return 0
    if seconds < 2.10:
        return blend_amount((seconds - .48) / (2.10 - .48))
    if seconds <= 2.75:
        return 1
    return 1 - blend_amount((seconds - 2.75) / (4.70 - 2.75))


def body_angles(seconds):
    return 45 + 60 * progress(seconds)


def folded_arm(shoulder, torso, anterior, side):
    if side == "R":
        elbow_reach = Vector((.182, .271, .175))
        wrist_reach = Vector((-.068, .359, .125))
        fingertips = Vector((-.164, .385, .122))
    else:
        elbow_reach = Vector((-.187, .300, .211))
        wrist_reach = Vector((.030, .443, .140))
        fingertips = Vector((.131, .485, .157))

    def to_world(point):
        return HIP + RIGHT * point.x + torso * point.y + anterior * point.z

    elbow = shoulder + (to_world(elbow_reach) - shoulder).normalized() * .309
    wrist = elbow + (to_world(wrist_reach) - elbow).normalized() * .270
    palm = wrist + (to_world(fingertips) - wrist).normalized() * .106
    return elbow, wrist, palm


def pose_at(seconds):
    torso = axis(body_angles(seconds))
    anterior = -RIGHT.cross(torso)
    chest = HIP + torso * .538
    neck = chest + torso * .035
    head = neck + torso * .125
    bones = {
        "Pelvis": (HIP, HIP + torso * .17, None),
        "Spine": (HIP, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + torso * .185, "Neck"),
        PLATFORM_MARKER: (PLATFORM, PLATFORM + FORWARD * .070, None),
        THIGH_MARKER: (THIGH_PAD, THIGH_PAD + FORWARD * .070, None),
        ANKLE_MARKER: (ANKLE_PAD, ANKLE_PAD + FORWARD * .070, None),
    }
    for side, sign in SIDES:
        foot = RIGHT * (sign * FOOT_WIDTH)
        thigh = RIGHT * (sign * HIP_WIDTH)
        shoulder = HIP + RIGHT * (sign * .176) + torso * .526
        elbow, wrist, palm = folded_arm(shoulder, torso, anterior, side)
        toe = PLANT + foot + TOE_AXIS * .120
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (HIP + thigh, KNEE + thigh, "Pelvis"),
            f"Shin.{side}": (KNEE + thigh, ANKLE + foot, f"Thigh.{side}"),
            f"Shoe.{side}": (ANKLE + foot, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (PLANT + foot, toe, f"Shoe.{side}"),
        })
    return bones


def palm_rolls(pose):
    front = -RIGHT.cross((pose["Spine"][1] - pose["Spine"][0]).normalized())
    rolls = {}
    for side, _ in SIDES:
        name = f"Palm.{side}"
        head, tail, _ = pose[name]
        forward = (tail - head).normalized()
        across = (RIGHT - forward * forward.dot(RIGHT)).normalized()
        up = across.cross(forward)
        rolls[name] = atan2(-front.dot(across), front.dot(up))
    return rolls


def fit_thigh_pad(surface):
    # Fit the loaded face of the trousers to the pad plane, preserving the
    # outside contour and leaving the hip crease outside the contact patch.
    for index, (point, bindings) in enumerate(zip(surface.points, surface.skin, strict=True)):
        if len(bindings) != 1 or not bindings[0][0].startswith("Thigh."):
            continue
        lateral = abs(abs(point.x) - PAD_LATERAL)
        distal = (point - HIP).dot(DOWN_THIGH)
        if lateral < PAD_HALF_WIDTH and PAD_NEAR <= distal <= PAD_FAR:
            limit = PAD_FRONT - .0003
            depth = (point - HIP).dot(FRONT_THIGH)
            if depth > limit:
                surface.points[index] = point - FRONT_THIGH * (depth - limit)


def add_chair(rig, material):
    platform = Surface(rig)
    corner = PLATFORM - RIGHT * PLATE_HALF_WIDTH - TOE_AXIS * PLATE_BACK
    bound_box(platform, PLATFORM_MARKER, corner, RIGHT * (2 * PLATE_HALF_WIDTH),
              TOE_AXIS * (PLATE_FRONT + PLATE_BACK), -PLATE_NORMAL * .033, TREAD)
    for offset in (-.197, -.028, .179):
        for band in range(10):
            corner = PLATFORM + RIGHT * offset + TOE_AXIS * (-.091 + band * .022)
            bound_box(platform, PLATFORM_MARKER, corner, RIGHT * .017, TOE_AXIS * .008, PLATE_NORMAL * .0017, FRAME)
    platform.model().name = "Roman chair platform"

    pads = Surface(rig)
    rollers = Surface(rig)
    support = Surface(rig)
    for _, sign in SIDES:
        thigh = THIGH_PAD + RIGHT * (sign * HIP_WIDTH)
        corner = THIGH_PAD + RIGHT * (sign * PAD_LATERAL - PAD_HALF_WIDTH) + DOWN_THIGH * PAD_NEAR
        bound_box(pads, THIGH_MARKER, corner, RIGHT * (2 * PAD_HALF_WIDTH), DOWN_THIGH * (PAD_FAR - PAD_NEAR),
                  FRONT_THIGH * .061, PAD)
        roller = ANKLE_PAD + RIGHT * (sign * FOOT_WIDTH)
        tube(rollers, (ANKLE_MARKER, ANKLE_MARKER), roller - RIGHT * .073, roller + RIGHT * .073,
             ANKLE_PAD_RADIUS, PAD, sides=32)
        cap = roller + RIGHT * (sign * .073)
        tube(rollers, (ANKLE_MARKER, ANKLE_MARKER), cap, cap + RIGHT * (sign * .012),
             ANKLE_PAD_RADIUS * .83, ACCENT, sides=32)
        handle = thigh + RIGHT * (sign * .108) + DOWN_THIGH * .153 + FRONT_THIGH * .073
        tube(support, (THIGH_MARKER, THIGH_MARKER), handle, handle + THIGH_AXIS * .112, .013, GRIP)
        tube(support, (THIGH_MARKER, THIGH_MARKER), handle,
             Vector((sign * .018, handle.y, handle.z - .042)), .015, FRAME)
    pads.model().name = "Roman chair thigh pads"
    rollers.model().name = "Roman chair ankle rollers"

    fixed_rail_base = Vector((0, -.494, .067))
    fixed_rail_end = THIGH_PAD + DOWN_THIGH * .191 + FRONT_THIGH * .112
    tube(support, (PLATFORM_MARKER, THIGH_MARKER), fixed_rail_base, fixed_rail_end, .035, FRAME)
    tube(support, (THIGH_MARKER, THIGH_MARKER), fixed_rail_end,
         Vector((0, .246, .050)), .030, FRAME)
    tube(support, (ANKLE_MARKER, ANKLE_MARKER), ANKLE_PAD - RIGHT * .188, ANKLE_PAD + RIGHT * .188, .019, METAL)
    brace = ANKLE_PAD + RIGHT * .192
    for point in (brace, brace - RIGHT * .384):
        tube(support, (ANKLE_MARKER, PLATFORM_MARKER), point,
             Vector((point.x, -.556, .074)), .019, FRAME)
    tube(support, (THIGH_MARKER, THIGH_MARKER), fixed_rail_end - RIGHT * .153, fixed_rail_end + RIGHT * .153, .021, FRAME)
    for index in range(5):
        end = fixed_rail_end - THIGH_AXIS * (.052 + index * .026) + RIGHT * .034
        tube(support, (THIGH_MARKER, THIGH_MARKER), end, end + RIGHT * .006, .004, ACCENT, sides=8)
    support.model().name = "Roman chair supports"
    add_box_prop("Roman chair frame", material, (
        ((-.326, -.664, .009), (.326, -.572, .060), FRAME),
        ((-.306, .192, .008), (.306, .299, .057), FRAME),
        ((-.056, -.638, .028), (.056, .265, .073), FRAME),
        ((-.283, -.669, 0), (-.209, -.565, .018), GRIP),
        ((.209, -.669, 0), (.283, -.565, .018), GRIP),
        ((-.271, .187, 0), (-.196, .305, .017), GRIP),
        ((.196, .187, 0), (.271, .305, .017), GRIP),
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app" / "animations" / "machine-back-extension.glb")
    parser.add_argument("--blend", type=Path)
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(lambda _: pose_at(1.29), motion_id=MOTION_ID, rolls=palm_rolls)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_reference"] = REFERENCE
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=reaching_hand, shoes=braced_footwear, extras=fit_thigh_pad,
                         connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                         sleeve_trim={"R": "fabric", "L": "fabric"}, shoulder_smoothing=False,
                         shirt_options={"shoulder_starts": {"R": 17, "L": 8}},
                         trouser_profile=PELVIS_PROFILE, arm_profile=((.030,.055,.052), *ARM), arm_blend=(.035, .235))
    add_chair(rig, avatar.data.materials[0])
    markers = [(phase["start"], "Set up" if name == "setup" else name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Roman chair back extension · controlled hip hinge", markers=markers,
            duration=DURATION, fps=FPS, rolls=palm_rolls)
    camera("Front · centered", (0, 3.64, 2.93), (0, .02, .740), 2.01)
    bpy.context.scene.camera = camera("Side · right", (3.850, .132, .883), (0, .132, .770), 2.09)
    camera("Three-quarter · right front", (3.26, 2.54, 1.641), (0, .080, .730), 2.14)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
