#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Animate an original selectorized standing calf raise with supported forefeet."""

import argparse
from math import cos, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_cable_lat_pulldown import GRIP_RADIUS, arm_joints, hands_on_bar
from build_pushup import ROOT, RIGHT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig, rgb
from build_seated_cable_row import tube
from pushup_avatar import Surface, flat_articulated_footwear, model_avatar


MOTION_ID = "oedb-622"
FILENAME = "standing-machine-calf-raise.glb"
DURATION = 4.8
FPS = 60
SIDES = (("R", 1), ("L", -1))
UP = Vector((0, 0, 1))
FORWARD = Vector((0, 1, 0))
DECK_EDGE = .113
DECK_LEVEL = .215
HEEL_DROP = -12
HEEL_RISE = 31
HIP_AXIS = .030
SHOULDER_WIDTH = .176
PAD_HALF_WIDTH = .048
PAD_CENTER = .193
PAD_REAR = -.108
PAD_FRONT = .162
CRADLE = "Shoulder cradle"
EYE = "Carriage eye"
LOWER_PULLEY = "Carriage lower pulley"
STACK = "Calf moving stack"
UPPER_PULLEY = "Calf stack upper pulley"
LOWER_END = Vector((-.481, .336, .131))
UPPER_END = Vector((-.638, .507, 1.905))
STACK_START = Vector((UPPER_END.x, UPPER_END.y, .741))
STRUCTURE = ("41595d", "5a767a", "89a4a4")
ACCENT = ("8d6546", "ad835e", "d2ae81")
RUBBER = ("354454", "485e70", "637d8d")
STEEL = ("627a7f", "8ca0a0", "b6c8c0")
CABLE = ("435558", "63787c", "9fb2af")
IRON = ("40585e", "587279", "768c90")

PHASES = {
    "setup": {"start": 0.0, "cue": "Place the balls of both feet on the platform and feel both pads on your shoulders."},
    "rise": {"start": .45, "cue": "Lift both heels evenly. Keep your knees slightly bent and steady."},
    "hold": {"start": 1.80, "cue": "Pause at the top. Keep your pressure even on both forefeet."},
    "lower": {"start": 2.45, "cue": "Lower your heels slowly while staying on the balls of your feet."},
    "reset": {"start": 4.35, "cue": "Settle at a comfortable depth with both shoulders supporting the pads."},
}


def progress_at(seconds):
    rise, hold, lower, reset = (PHASES[phase]["start"] for phase in ("rise", "hold", "lower", "reset"))
    if seconds <= rise or seconds >= reset:
        return 0
    if seconds < hold:
        return blend_amount((seconds - rise) / (hold - rise))
    if seconds <= lower:
        return 1
    return 1 - blend_amount((seconds - lower) / (reset - lower))


def leg_at(progress):
    pitch = radians(HEEL_DROP + (HEEL_RISE - HEEL_DROP) * progress)
    shoe_forward = Vector((0, cos(pitch), -sin(pitch)))
    shoe_up = Vector((0, sin(pitch), cos(pitch)))
    pivot = Vector((0, DECK_EDGE, DECK_LEVEL))
    ankle = pivot - shoe_forward * .113 + shoe_up * .107

    # Keep a softly bent knee throughout. Raising the heel translates the hips
    # upward under the carriage even as the ankle moves slightly forward.
    thigh, shin = .395, .365
    leg_length = sqrt(thigh ** 2 + shin ** 2 + 2 * thigh * shin * cos(radians(11)))
    pelvis = Vector((0, HIP_AXIS, ankle.z + sqrt(leg_length ** 2 - (ankle.y - HIP_AXIS) ** 2)))
    axis = (ankle - pelvis) / leg_length
    along = (thigh ** 2 - shin ** 2 + leg_length ** 2) / (2 * leg_length)
    knees_forward = Vector((0, -axis.z, axis.y))
    knee = pelvis + axis * along + knees_forward * sqrt(thigh ** 2 - along ** 2)
    return pelvis, knee, ankle, shoe_forward


def static_joint(position):
    return position, position + FORWARD * .070, None


def pose_at(seconds):
    pelvis, knee, ankle, shoe_forward = leg_at(progress_at(seconds))
    chest = pelvis + UP * .54
    neck = chest + UP * .035
    head = neck + UP * .125
    displacement = UP * (pelvis.z - leg_at(0)[0].z)
    cradle = Vector((0, 0, chest.z + .018))
    eye = Vector((LOWER_END.x, LOWER_END.y, cradle.z - .033))
    forefoot = Vector((0, DECK_EDGE - .065, DECK_LEVEL + .026))
    bones = {
        "Pelvis": (pelvis, pelvis + UP * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + UP * .185, "Neck"),
        CRADLE: static_joint(cradle),
        EYE: static_joint(eye),
        LOWER_PULLEY: static_joint(LOWER_END),
        STACK: static_joint(STACK_START + displacement),
        UPPER_PULLEY: static_joint(UPPER_END),
    }
    for side, sign in SIDES:
        offset = RIGHT * (sign * .104)
        hip, knee_side, ankle_side, toes = (point + offset for point in (pelvis, knee, ankle, forefoot))
        shoulder = chest + RIGHT * (sign * SHOULDER_WIDTH)
        grip = cradle + Vector((sign * .242, .279, -.107))
        elbow, wrist, forearm = arm_joints(shoulder, grip, sign)
        wrap = Vector((0, forearm.y, forearm.z)).normalized()
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + forearm * .105, f"Forearm.{side}"),
            f"Grip carrier.{side}": (grip, grip + wrap * .065, None),
            f"Thigh.{side}": (hip, knee_side, "Pelvis"),
            f"Shin.{side}": (knee_side, ankle_side, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle_side, ankle_side + shoe_forward * .113, f"Shin.{side}"),
            f"Toe contact.{side}": (toes, toes + FORWARD * .066, None),
        })
    return bones


def rigid_boxes(surface, joint, boxes):
    basis = surface.basis(joint)
    inverse = basis.inverted()
    bind = ((joint, 1),)
    faces = ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))
    for (left, rear, bottom), (right, front, top), tones in boxes:
        corners = [(x, y, z) for z in (bottom, top)
                   for x, y in ((left, rear), (right, rear), (right, front), (left, front))]
        for face, color in zip(faces, (0, 2, 1, 0, 1, 0), strict=True):
            surface.faces.append(tuple(surface.point(basis, inverse @ Vector(corners[index]), bind, rgb(tones[color]))
                                       for index in face))


def shoulder_pad(rig, side, sign):
    surface = Surface(rig)
    basis = surface.basis(CRADLE)
    x = sign * PAD_CENTER
    radii = ((PAD_REAR, .80, .007), (PAD_REAR + .022, 1, 0), (PAD_FRONT - .019, 1, 0), (PAD_FRONT, .77, .010))
    sections = []
    for y, bevel, lift in radii:
        w = PAD_HALF_WIDTH * bevel
        h = .073 * bevel
        corners = ((-w + .015, lift), (w - .015, lift), (w, lift + .014), (w, h - .016),
                   (w - .017, h), (-w + .017, h), (-w, h - .016), (-w, lift + .014))
        sections.append([surface.point(basis, (x + dx, y, z), ((CRADLE, 1),), rgb(RUBBER[min(index // 3, 2)]))
                         for index, (dx, z) in enumerate(corners)])
    for first, last in zip(sections, sections[1:]):
        surface.bridge(first, last)
    surface.faces.extend((tuple(reversed(sections[0])), tuple(sections[-1])))
    surface.model().name = f"Shoulder pad.{side}"


def fit_shoulders(surface):
    underside = surface.basis(CRADLE).translation.z
    # The shoulders contact the broad center of each pad. The collars and upper
    # arms keep their normal shape outside the pad's footprint.
    for point, binds in zip(surface.points, surface.skin, strict=True):
        x, y = abs(point.x), point.y
        if not (PAD_CENTER - PAD_HALF_WIDTH + .013 <= x <= PAD_CENTER + PAD_HALF_WIDTH - .013
                and -.074 < y < .137 and point.z >= underside - .020):
            continue
        if any(name == "Spine" or name.startswith("Upper arm.") for name, _ in binds):
            point.z = min(point.z, underside - .0006)


def add_moving_machine(rig, rest):
    cradle, eye, stack = (rest[name][0] for name in (CRADLE, EYE, STACK))
    surface = Surface(rig)
    mount_height = cradle.z + .061
    rigid_boxes(surface, CRADLE, (
        ((-.515, -.165, mount_height - .020), (.214, -.121, mount_height + .022), STRUCTURE),
        ((-.515, -.165, mount_height - .020), (-.469, .354, mount_height + .025), STRUCTURE),
        ((-.532, .311, cradle.z - .046), (-.442, .369, mount_height + .091), STEEL),
        ((-.496, .321, eye.z - .007), (-.466, .351, cradle.z + .004), ACCENT),
    ))
    for side, sign in SIDES:
        shoulder_pad(rig, side, sign)
        bridge = Vector((sign * PAD_CENTER, -.149, mount_height))
        nose = Vector((bridge.x, .145, mount_height + .003))
        grip = rest[f"Grip carrier.{side}"][0]
        outer = grip + RIGHT * (sign * .040)
        tube(surface, (CRADLE, CRADLE), bridge, nose, .020, STRUCTURE, sides=10)
        tube(surface, (CRADLE, CRADLE), nose, outer, .015, STEEL, sides=10)
        tube(surface, (CRADLE, CRADLE), outer, grip - RIGHT * (sign * .039), GRIP_RADIUS, RUBBER, sides=12)
        tube(surface, (CRADLE, CRADLE), outer, outer + RIGHT * (sign * .009), .015, ACCENT, sides=12)
    surface.model().name = "Sliding yoke and hand supports"

    cable = Surface(rig)
    tube(cable, (LOWER_PULLEY, EYE), LOWER_END, eye, .0045, CABLE, sides=8)
    tube(cable, (STACK, UPPER_PULLEY), stack, UPPER_END, .0045, CABLE, sides=8)
    cable.model().name = "Working selector cable"

    plates = Surface(rig)
    for index in range(6):
        center = stack - UP * (.043 + index * .026)
        rigid_boxes(plates, STACK, ((center - Vector((.119, .061, .010)),
                                    center + Vector((.119, .061, .010)), IRON),))
    tube(plates, (STACK, STACK), stack, stack - UP * .036, .010, STEEL, sides=10)
    pin = stack + Vector((.052, -.063, -.118))
    tube(plates, (STACK, STACK), pin, pin - FORWARD * .028, .009, ACCENT, sides=10)
    plates.model().name = "Selected calf stack plates"


def add_station(rig, material):
    add_box_prop("Calf platform", material, (((-.29, DECK_EDGE, DECK_LEVEL - .055), (.29, .365, DECK_LEVEL), STEEL),))
    add_box_prop("Fixed machine frame", material, (
        ((-.842, .405, 0), (.361, .552, .045), STRUCTURE),
        ((-.873, .411, .019), (-.799, .632, .083), STRUCTURE),
        ((-.336, .137, .019), (-.259, .216, .159), STRUCTURE),
        ((.259, .137, .019), (.336, .216, .160), STRUCTURE),
        ((-.854, .515, .041), (-.798, .572, 1.985), STRUCTURE),
        ((-.464, .515, .035), (-.409, .572, 1.985), STRUCTURE),
        ((-.851, .464, 1.950), (-.406, .572, 2.022), STRUCTURE),
        ((-.553, .363, .012), (-.517, .535, .165), STRUCTURE),
        ((-.554, .294, 1.876), (-.513, .548, 1.927), STRUCTURE),
        ((-.527, .124, .041), (-.311, .417, .092), STRUCTURE),
        ((-.837, .450, .207), (-.424, .565, .261), STRUCTURE),
    ))
    add_box_prop("Tread texture", material, tuple(
        ((-.267, y, DECK_LEVEL - .001), (.267, y + .002, DECK_LEVEL + .0002), tone)
        for y, tone in zip((.129, .180, .231, .282, .333), (RUBBER, STEEL, RUBBER, STEEL, RUBBER), strict=True)
    ))
    add_box_prop("Calf stationary plates", material, tuple(
        ((STACK_START.x - .119, STACK_START.y - .061, z - .010),
         (STACK_START.x + .119, STACK_START.y + .061, z + .010), STRUCTURE)
        for z in (STACK_START.z - .061 - index * .026 for index in range(6, 17))
    ))
    fixed = Surface(rig)
    for x, y, low, high in ((-.487, .349, .120, 1.919), (-.546, .349, .137, 1.918),
                            (-.721, .507, .250, 1.964), (-.554, .507, .250, 1.963)):
        tube(fixed, (LOWER_PULLEY, LOWER_PULLEY), Vector((x, y, low)), Vector((x, y, high)), .010, STEEL)
    # The fixed return is redirected by two pulleys inside the tower. The
    # variable carriage span lengthens as the variable stack span shortens.
    transfer_bottom = Vector((-.638, .570, .109))
    transfer_top = Vector((-.638, .570, 1.961))
    first_bend = Vector((LOWER_END.x, .393, .101))
    top_axis = UPPER_END.lerp(transfer_top, .5)
    lower_axis = LOWER_END.lerp(first_bend, .5)
    for center, joint in ((lower_axis, LOWER_PULLEY), (top_axis, UPPER_PULLEY)):
        tube(fixed, (joint, joint), center - RIGHT * .013, center + RIGHT * .013, .034, STRUCTURE, sides=16)
    for start, end in ((LOWER_END, first_bend), (first_bend, transfer_bottom),
                       (transfer_bottom, transfer_top), (transfer_top, UPPER_END)):
        tube(fixed, (LOWER_PULLEY, LOWER_PULLEY), start, end, .0045, CABLE, sides=8)
    fixed.model().name = "Calf machine guides and pulleys"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app" / "animations" / FILENAME)
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_reference"] = ("https://lehighsports.com/documents/download/2017/3/1/"
                             "Machine_Circuit_Info_SAMEDIT.pdf#page=5")
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=hands_on_bar, shoes=flat_articulated_footwear, extras=fit_shoulders,
                          connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                          sleeve_trim={"R": "fabric", "L": "fabric"}, shoulder_smoothing=False,
                          shirt_options={"shoulder_starts": {"R": 17, "L": 8}}, arm_blend=(.035, .235))
    add_moving_machine(rig, pose_at(0))
    add_station(rig, avatar.data.materials[0])
    markers = [(phase["start"], "Set up" if name == "setup" else name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Standing calf raise · platform and shoulder pads", markers=markers,
            duration=DURATION, fps=FPS)
    camera("Front · centered", (0, 3.40, 1.025), (0, .13, 1.025), 2.17)
    bpy.context.scene.camera = camera("Side · right", (3.4, .135, 1.025), (0, .135, 1.025), 2.17)
    camera("Three-quarter · right front", (2.82, 2.53, 1.40), (0, .167, 1.03), 2.19)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
