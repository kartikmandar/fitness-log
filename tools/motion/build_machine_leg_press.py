#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log seated selectorized leg press."""

import argparse
from math import cos, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_machine_chest_press import SIDES, arm_joints, grip_hands
from build_pushup import PELVIS_PROFILE, RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig, rgb
from build_seated_cable_row import braced_footwear, tube
from pushup_avatar import ARM, Surface, model_avatar


MOTION_ID = "oedb-371"
FILENAME = "machine-leg-press.glb"
DURATION = 5.2
FPS = 60
FORWARD = Vector((0, 1, 0))
UP = Vector((0, 0, 1))
SPINE = Vector((0, -sin(radians(7)), cos(radians(7))))
FOOT_AXIS = Vector((0, sin(radians(8)), cos(radians(8))))
PLATE_NORMAL = RIGHT.cross(FOOT_AXIS)
SEAT_TOP = .450
BACK_FACE = -.122
CARRIAGE = "Footplate carriage"
EYE = "Carriage cable eye"
EXIT = "Fixed cable exit"
TOWER = "Stack cable exit"
STACK = "Weight stack"
PLATE_START = Vector((0, .610, .394))
TRAVEL = .212
TOWER_EXIT = Vector((-.603, -.204, 1.158))
STACK_START = Vector((TOWER_EXIT.x, TOWER_EXIT.y, .468))
EXIT_POSITION = Vector((-.278, .337, .136))
COACH = {
    "setup": {"start": 0.0, "cue": "Sit against the backrest. Place both feet flat on the platform and hold the side handles."},
    "extend": {"start": .48, "cue": "Press the platform away evenly. Keep your feet flat and let your knees follow your toes."},
    "top": {"start": 2.10, "cue": "Pause with both knees slightly bent and your hips and back supported."},
    "return": {"start": 2.75, "cue": "Guide the platform back slowly while keeping your heels on the plate."},
    "reset": {"start": 4.70, "cue": "Settle at the starting bend with your hips still against the pads."},
}


def progress(seconds):
    pressing, top, release, reset = (COACH[phase]["start"] for phase in ("extend", "top", "return", "reset"))
    if seconds <= pressing or seconds >= reset:
        return 0
    if seconds < top:
        return blend_amount((seconds - pressing) / (top - pressing))
    if seconds <= release:
        return 1
    return 1 - blend_amount((seconds - release) / (reset - release))


def knee_at(hip, ankle, sign):
    toward = (ankle - hip).normalized()
    reach = (ankle - hip).length
    thigh, shin = .395, .365
    cue = Vector((sign * .095, 0, 1))
    bend = (cue - toward * cue.dot(toward)).normalized()
    along = (thigh**2 - shin**2 + reach**2) / (2 * reach)
    return hip + toward * along + bend * sqrt(thigh**2 - along**2)


def grip_at(sign):
    return Vector((sign * .259, .163, .576))


def pose_at(seconds):
    travel = TRAVEL * progress(seconds)
    plate = PLATE_START + FORWARD * travel
    eye = Vector((EXIT_POSITION.x, plate.y - .031, EXIT_POSITION.z))
    stack = STACK_START + UP * travel
    pelvis = Vector((0, .003, SEAT_TOP + .120))
    chest = pelvis + SPINE * .538
    neck = chest + SPINE * .035
    head = neck + SPINE * .125
    bones = {
        "Pelvis": (pelvis, pelvis + UP * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + SPINE * .185, "Neck"),
        CARRIAGE: (plate, plate + FORWARD * .070, None),
        EYE: (eye, eye + FORWARD * .045, None),
        EXIT: (EXIT_POSITION, EXIT_POSITION + FORWARD * .06, None),
        TOWER: (TOWER_EXIT, TOWER_EXIT + FORWARD * .06, None),
        STACK: (stack, stack + FORWARD * .070, None),
    }
    for side, sign in SIDES:
        shoulder = chest + Vector((sign * .178, .012, -.012))
        grip = grip_at(sign)
        elbow, wrist, forearm = arm_joints(shoulder, grip, sign)
        foot = plate + RIGHT * (sign * .164) + PLATE_NORMAL * .026
        ankle = foot - FOOT_AXIS * .044 + PLATE_NORMAL * .086
        toe = foot + FOOT_AXIS * .120
        hip = pelvis + RIGHT * (sign * .114)
        knee = knee_at(hip, ankle, sign)
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + forearm * .106, f"Forearm.{side}"),
            f"Grip carrier.{side}": (grip, grip + FORWARD * .07, None),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (foot, toe, None),
        })
    return bones


def fit_supports(surface):
    for index, (point, bindings) in enumerate(zip(surface.points, surface.skin, strict=True)):
        joints = {name for name, _ in bindings}
        if abs(point.x) < .166 and -.129 < point.y < .092 and point.z < SEAT_TOP + .008 and "Pelvis" in joints:
            surface.points[index].z = SEAT_TOP + .00025
        if abs(point.x) < .151 and .542 < point.z < 1.151 and point.y < BACK_FACE and joints & {"Spine", "Pelvis"}:
            surface.points[index].y = BACK_FACE + .00025


def bound_box(surface, joint, corner, across, height, depth, tones):
    basis = surface.basis(joint)
    inverse = basis.inverted()
    points = [corner + across * x + height * y + depth * z
              for z in (0, 1) for x, y in ((0, 0), (1, 0), (1, 1), (0, 1))]
    faces = ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))
    palette = tuple(map(rgb, tones))
    for face, color in zip(faces, (2, 0, 1, 2, 1, 0), strict=True):
        surface.faces.append(tuple(surface.point(basis, inverse @ points[index], ((joint, 1),), palette[color])
                                   for index in face))


def add_moving_equipment(rig, pose):
    frame = ("415954", "5c756a", "80998c")
    tread = ("556655", "687c68", "849876")
    trim = ("87684d", "ad885c", "d8b274")
    moving = Surface(rig)
    plate, _, _ = pose[CARRIAGE]
    bottom = plate - RIGHT * .245 - FOOT_AXIS * .162
    bound_box(moving, CARRIAGE, bottom, RIGHT * .490, FOOT_AXIS * .327, -PLATE_NORMAL * .039, frame)
    # The shoes meet the plane without intersecting the raised tread at the edges.
    for x, width in ((-.238, .018), (-.069, .138), (.220, .018)):
        for band in range(13):
            corner = plate + RIGHT * x + FOOT_AXIS * (-.151 + band * .023)
            bound_box(moving, CARRIAGE, corner, RIGHT * width, FOOT_AXIS * .008, PLATE_NORMAL * .0018, tread)
    bound_box(moving, CARRIAGE, bottom, RIGHT * .490, FOOT_AXIS * .012, -PLATE_NORMAL * .040, trim)
    for sign in (-1, 1):
        carrier = Vector((sign * .222, plate.y + .058, .166))
        support = plate + Vector((sign * .199, .046, -.102))
        tube(moving, (CARRIAGE, CARRIAGE), carrier, support, .033, frame)
        tube(moving, (CARRIAGE, CARRIAGE), carrier - FORWARD * .044, carrier + FORWARD * .044, .029, tread)
    eye, _, _ = pose[EYE]
    tube(moving, (EYE, EYE), eye, eye + RIGHT * .059 + UP * .028, .009, trim)
    stack, _, _ = pose[STACK]
    for index in range(5):
        corner = stack + Vector((-.106, -.067, -.024 - index * .026))
        bound_box(moving, STACK, corner, RIGHT * .212, FORWARD * .134, UP * .020, frame)
    tube(moving, (STACK, STACK), stack, stack - UP * .116, .008, tread)
    pin = stack + Vector((.035, .063, -.050))
    tube(moving, (STACK, STACK), pin, pin + FORWARD * .034, .008, trim)
    moving.model().name = "Leg press moving foot platform and stack"


def add_station(rig, pose, material):
    frame = ("394f48", "536b60", "728d7e")
    rails = ("64786e", "8da397", "bdc9be")
    pad = ("354952", "4c626f", "708493")
    grip = ("2c3f3c", "435856", "687f78")
    accent = ("85634a", "ad865f", "d1ae81")
    add_box_prop("Leg press seat pad", material, (((-.175, -.134, .385), (.175, .104, SEAT_TOP), pad),))
    add_box_prop("Leg press back pad", material, (((-.150, -.188, .542), (.150, BACK_FACE, 1.157), pad),))
    add_box_prop("Leg press frame", material, (
        ((-.479, -.360, .012), (.360, -.260, .065), frame),
        ((-.341, 1.030, .006), (.341, 1.110, .058), frame),
        ((-.299, -.356, .033), (-.193, 1.107, .092), frame),
        ((.193, -.356, .033), (.299, 1.107, .092), frame),
        ((-.233, -.087, .069), (.233, -.016, .123), frame),
        ((-.059, -.081, .085), (.059, .037, .391), frame),
        ((-.057, -.232, .091), (.057, -.183, 1.199), frame),
        ((-.702, -.338, .007), (-.431, -.076, .058), frame),
        ((-.741, -.327, .063), (-.693, -.279, 1.187), frame),
        ((-.524, -.327, .063), (-.476, -.279, 1.187), frame),
        ((-.743, -.330, 1.163), (-.476, -.076, 1.214), frame),
    ))
    stationary = Surface(rig)
    for sign in (-1, 1):
        track = Vector((sign * .222, .310, .166))
        tube(stationary, (EXIT, EXIT), track, track + FORWARD * .733, .013, rails)
        joint = f"Grip carrier.{'R' if sign == 1 else 'L'}"
        hand = grip_at(sign)
        tube(stationary, (joint, joint), hand - UP * .080, hand + UP * .077, .012, grip)
        tube(stationary, (joint, joint), hand - UP * .080, hand - UP * .111 - FORWARD * .067, .015, frame)
        tube(stationary, (joint, joint), hand - UP * .111 - FORWARD * .067,
             Vector((sign * .198, .018, .080)), .016, frame)
    for sign in (-1, 1):
        bottom = Vector((TOWER_EXIT.x + sign * .074, TOWER_EXIT.y, .079))
        tube(stationary, (TOWER, TOWER), bottom, bottom + UP * 1.082, .008, rails)
    base_plates = []
    for index in range(12):
        low = STACK_START.z - .155 - .021 * index
        base_plates.append(((TOWER_EXIT.x - .106, TOWER_EXIT.y - .067, low),
                            (TOWER_EXIT.x + .106, TOWER_EXIT.y + .067, low + .016), frame))
    add_box_prop("Leg press stationary plates", material, base_plates)
    stacked, _, _ = pose[STACK]
    eye, _, _ = pose[EYE]
    lower_turn = Vector((TOWER_EXIT.x - .017, EXIT_POSITION.y, EXIT_POSITION.z))
    tower_base = Vector((lower_turn.x, TOWER_EXIT.y - .082, lower_turn.z))
    tower_top = Vector((tower_base.x, tower_base.y, TOWER_EXIT.z))
    tube(stationary, (EXIT, EYE), EXIT_POSITION, eye, .0038, rails, sides=8)
    tube(stationary, (EXIT, TOWER), EXIT_POSITION, lower_turn, .0038, rails, sides=8)
    tube(stationary, (TOWER, TOWER), lower_turn, tower_base, .0038, rails, sides=8)
    tube(stationary, (TOWER, TOWER), tower_base, tower_top, .0038, rails, sides=8)
    tube(stationary, (TOWER, TOWER), tower_top, TOWER_EXIT, .0038, rails, sides=8)
    tube(stationary, (TOWER, STACK), TOWER_EXIT, stacked, .0038, rails, sides=8)
    for center, joint in ((EXIT_POSITION, EXIT), (TOWER_EXIT, TOWER)):
        tube(stationary, (joint, joint), center - RIGHT * .013, center + RIGHT * .013, .023, accent)
    stationary.model().name = "Leg press cable and support handles"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations" / FILENAME)
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    reference = (COACH["extend"]["start"] + COACH["top"]["start"]) / 2
    pose = pose_at(reference)
    rig = make_rig(lambda _: pose, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_reference"] = "https://www.acefitness.org/resources/everyone/exercise-library/154/seated-leg-press/"
    rig["coach"] = COACH
    avatar = model_avatar(rig, hands=grip_hands, shoes=braced_footwear, extras=fit_supports,
                         connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                         sleeve_trim={"R": "fabric", "L": "fabric"}, shoulder_smoothing=False,
                         shirt_options={"shoulder_starts": {"R": 17, "L": 8}},
                         trouser_profile=PELVIS_PROFILE, arm_profile=((.030,.055,.052), *ARM), arm_blend=(.035, .235))
    add_moving_equipment(rig, pose)
    add_station(rig, pose, avatar.data.materials[0])
    markers = [(phase["start"], "Set up" if name == "setup" else name.title()) for name, phase in COACH.items()]
    animate(rig, pose_at, clip="Seated machine leg press · controlled bilateral press", markers=markers,
            duration=DURATION, fps=FPS)
    camera("Front · centered", (-.138, 3.750, 3.125), (-.138, .213, .654), 2.06)
    bpy.context.scene.camera = camera("Side · right", (3.850, .278, .845), (0, .278, .715), 2.10)
    camera("Three-quarter · right front", (3.410, 2.720, 1.730), (-.130, .272, .700), 2.17)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
