#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log seated cable lat pulldown."""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_machine_chest_press import SIDES, bent_knee
from build_pushup import PELVIS_PROFILE, RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig, rgb
from build_seated_cable_row import tube
from pushup_avatar import ARM, Surface, flat_standing_footwear, lit_color, model_avatar, weights


MOTION_ID = "openbody-lat-pulldown-cable-e54b244975"
FILENAME = "cable-lat-pulldown.glb"
DURATION = 4.8
FPS = 60
FORWARD = Vector((0, 1, 0))
UP = Vector((0, 0, 1))
SPINE = Vector((0, -sin(radians(8)), cos(radians(8))))
SEAT_TOP = .449
PAD_UNDERSIDE = .563
GRIP_WIDTH = .264
GRIP_REACH = .062
GRIP_RADIUS = .013
BAR = "Pulldown bar"
BAR_EYE = "Bar eye"
UPPER_EXIT = "Cable exit"
STACK_EXIT = "Stack cable exit"
STACK = "Weight stack"
EXIT_POSITION = Vector((0, .147, 2.035))
STACK_EXIT_POSITION = Vector((-.615, -.425, 2.035))
BAR_START = Vector((0, .147, 1.719))
BAR_TRAVEL = Vector((0, -.024, -.638))
EYE_OFFSET = UP * .066
STACK_START = Vector((STACK_EXIT_POSITION.x, STACK_EXIT_POSITION.y, .627))
PHASES = {
    "setup": {"start": 0.0, "cue": "Secure your thighs under the pads. Plant both feet and grip the bar just wider than your shoulders."},
    "pull": {"start": .40, "cue": "Lower your shoulder blades and drive both elbows down. Bring the bar in front toward your upper chest."},
    "hold": {"start": 1.94, "cue": "Pause with the bar near your upper chest and your torso steady."},
    "return": {"start": 2.45, "cue": "Let your elbows open slowly as you guide the bar back overhead."},
    "reset": {"start": 4.30, "cue": "Keep both feet and your thighs supported while resetting your grip."},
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


def arm_joints(shoulder, grip, sign):
    upper, forearm = .309, .270
    delta = grip - shoulder
    distance = delta.length
    reach = delta / distance
    pole = Vector((sign * .42, -.085, -1))
    bend = (pole - reach * pole.dot(reach)).normalized()
    along = (upper**2 - (forearm + GRIP_REACH)**2 + distance**2) / (2 * distance)
    elbow = shoulder + reach * along + bend * sqrt(upper**2 - along**2)
    lower = (grip - elbow).normalized()
    return elbow, elbow + lower * forearm, lower


def pose_at(seconds):
    pull = progress_at(seconds)
    scapula = pull + .18 * sin(pi * pull)
    pelvis = Vector((0, 0, SEAT_TOP + .120))
    chest = pelvis + SPINE * .538
    neck = chest + SPINE * .035
    head = neck + SPINE * .125
    bar = BAR_START + BAR_TRAVEL * pull
    eye = bar + EYE_OFFSET
    # The cable simply redistributes between the bar and weight stack.
    paid_out = (EXIT_POSITION - eye).length - (EXIT_POSITION - BAR_START - EYE_OFFSET).length
    stack = STACK_START + UP * paid_out
    bones = {
        "Pelvis": (pelvis, pelvis + SPINE * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + SPINE * .185, "Neck"),
        BAR: (bar, bar + FORWARD * .070, None),
        BAR_EYE: (eye, eye + FORWARD * .060, None),
        UPPER_EXIT: (EXIT_POSITION, EXIT_POSITION + FORWARD * .060, None),
        STACK_EXIT: (STACK_EXIT_POSITION, STACK_EXIT_POSITION + FORWARD * .060, None),
        STACK: (stack, stack + FORWARD * .070, None),
    }
    for side, sign in SIDES:
        grip = bar + RIGHT * (sign * GRIP_WIDTH)
        shoulder = chest + Vector((sign * (.182 - .006 * scapula), .020 - .025 * scapula, .024 - .033 * scapula))
        elbow, wrist, lower = arm_joints(shoulder, grip, sign)
        hand_roll = Vector((0, lower.y, lower.z)).normalized()
        hip = pelvis + RIGHT * (sign * .114)
        ankle = Vector((sign * .154, .362, .107))
        knee = bent_knee(hip, ankle)
        foot = Vector((sign * .154, .404, .026))
        toe = foot + FORWARD * .118
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + lower * .105, f"Forearm.{side}"),
            f"Grip carrier.{side}": (grip, grip + hand_roll * .065, None),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (foot, toe, None),
        })
    return bones


def hands_on_bar(surface, side, sleeve):
    hand = f"Palm.{side}"
    carrier = f"Grip carrier.{side}"
    sign = 1 if side == "R" else -1
    wrist_basis = surface.basis(hand)
    bar_basis = surface.basis(carrier)
    fixed = ((carrier, 1),)
    # The hand can rotate with the wrist about the lateral shaft without sliding along it.
    palm = [
        surface.ring(wrist_basis, .009, .022, .021, "skin", weights(hand, carrier, .23)),
        surface.ring(bar_basis, -.032, .033, .023, "skin", weights(hand, carrier, .59), center_x=sign * .006),
        surface.ring(bar_basis, -.019, .032, .018, "skin", fixed, center_x=sign * .007),
    ]
    surface.patch(sleeve, palm[0])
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
                direction = corner * pi / 4
                radius = GRIP_RADIUS + .0007 + depth * taper * (1 + sin(direction))
                point = (center + width * taper * cos(direction), -radius * cos(angle), radius * sin(angle))
                ring.append(surface.point(bar_basis, point, fixed, lit_color("skin", angle + direction * .24)))
            rings.append(ring)
        for first, last in zip(rings, rings[1:]):
            surface.bridge(first, last)
        surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))

    for lateral, width, end in ((-.026, .006, 204), (-.009, .008, 221), (.008, .008, 221), (.025, .007, 209)):
        wrap(sign * lateral, width, -18, end, .0057)
    wrap(sign * .036, .0080, 31, -182, .0074)


def fit_supports(surface):
    hips = {"Pelvis", "Thigh.R", "Thigh.L"}
    for point, bindings in zip(surface.points, surface.skin, strict=True):
        joints = {name for name, _ in bindings}
        if abs(point.x) < .180 and -.138 < point.y < .217 and point.z < SEAT_TOP + .005 and joints & hips:
            point.z = SEAT_TOP + .00025
        for side, sign in SIDES:
            pad_overlap = .035 < sign * point.x < .210 and .220 < point.y < .365
            if pad_overlap and point.z > PAD_UNDERSIDE - .005 and f"Thigh.{side}" in joints:
                point.z = PAD_UNDERSIDE - .00025


def add_moving_equipment(rig, pose):
    moving = Surface(rig)
    chrome = ("677a75", "9baea5", "c4d7cb")
    cable = ("3b4947", "546764", "829690")
    rubber = ("394a46", "51675e", "718879")
    accent = ("865d43", "b98759", "e3b684")
    plate = ("465759", "5e7779", "789295")
    bar, eye, stack = (pose[name][0] for name in (BAR, BAR_EYE, STACK))

    tube(moving, (BAR, BAR), bar - RIGHT * .295, bar + RIGHT * .295, .0123, chrome)
    for _, sign in SIDES:
        grip_start = bar + RIGHT * (sign * (GRIP_WIDTH - .060))
        grip_end = bar + RIGHT * (sign * (GRIP_WIDTH + .092))
        tube(moving, (BAR, BAR), grip_start, grip_end, GRIP_RADIUS, rubber)
        tube(moving, (BAR, BAR), grip_end, grip_end + RIGHT * (sign * .021) - UP * .016, .015, accent)
    tube(moving, (BAR, BAR), bar - UP * .014, bar + UP * .019, .024, chrome)
    tube(moving, (BAR, BAR), bar, eye, .012, accent)
    tube(moving, (BAR_EYE, UPPER_EXIT), eye, EXIT_POSITION, .0050, cable, sides=8)
    tube(moving, (STACK, STACK_EXIT), stack, STACK_EXIT_POSITION, .0050, cable, sides=8)
    tube(moving, (STACK, STACK), stack, stack - UP * .063, .011, chrome)
    basis = moving.basis(STACK)
    palette = [rgb(tone) for tone in plate]
    for index in range(6):
        height = -.065 - .027 * index
        corners = [(x, y, z) for z in (height - .009, height + .010)
                   for x, y in ((-.127, -.068), (.127, -.068), (.127, .068), (-.127, .068))]
        faces = ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))
        for face, color in zip(faces, (0, 2, 1, 0, 1, 0), strict=True):
            moved = [moving.point(basis, corners[vertex], ((STACK, 1),), palette[color]) for vertex in face]
            moving.faces.append(tuple(moved))
    pin = stack + Vector((.041, .064, -.117))
    tube(moving, (STACK, STACK), pin, pin + FORWARD * .025, .008, accent)
    moving.model().name = "Pulldown bar, moving stack and cable"


def add_station(rig, material):
    structure = ("425954", "5b746b", "839b8d")
    rail = ("596e67", "7b948b", "a5b7aa")
    pad = ("374750", "526b75", "6d8a95")
    plates = ("47585a", "60777a", "829899")
    stationary = Surface(rig)
    high = UP * .067
    eye, tower = EXIT_POSITION, STACK_EXIT_POSITION
    elbow = Vector((0, tower.y, tower.z))
    for center, joint in ((eye, UPPER_EXIT), (tower, STACK_EXIT)):
        tube(stationary, (joint, joint), center - RIGHT * .024 + UP * .035,
             center + RIGHT * .024 + UP * .035, .037, structure, sides=16)
        tube(stationary, (joint, joint), center, center + high, .0045, rail, sides=8)
    tube(stationary, (UPPER_EXIT, UPPER_EXIT), eye + high, elbow + high, .0045, rail, sides=8)
    tube(stationary, (UPPER_EXIT, STACK_EXIT), elbow + high, tower + high, .0045, rail, sides=8)
    stationary.model().name = "Fixed pulleys and overhead cable"

    add_box_prop("Pulldown seat pad", material, (((-.180, -.139, .394), (.180, .218, SEAT_TOP), pad),))
    add_box_prop("Pulldown thigh pads", material, (
        ((-.195, .243, PAD_UNDERSIDE), (-.047, .342, PAD_UNDERSIDE + .057), pad),
        ((.047, .243, PAD_UNDERSIDE), (.195, .342, PAD_UNDERSIDE + .057), pad),
    ))
    add_box_prop("Pulldown station frame", material, (
        ((-.790, -.505, 0), (.330, -.401, .055), structure),
        ((-.305, .590, 0), (.310, .676, .042), structure),
        ((-.040, -.416, .015), (.047, .632, .062), rail),
        ((-.051, -.040, .059), (.051, .059, .397), structure),
        ((-.283, .313, .057), (-.229, .357, .628), structure),
        ((-.283, .300, .604), (.201, .352, .628), rail),
        ((-.807, -.518, .054), (-.757, -.452, 2.111), structure),
        ((-.472, -.518, .054), (-.422, -.452, 2.111), structure),
        ((-.809, -.506, 2.041), (.027, -.441, 2.104), structure),
        ((-.031, -.476, 2.072), (.031, .197, 2.120), structure),
        ((-.802, -.508, .105), (-.432, -.395, .141), rail),
    ))
    guide_center = Vector((tower.x, tower.y, 0))
    for direction in (-1, 1):
        offset = RIGHT * (direction * .081)
        tube_guide = Surface(rig)
        tube(tube_guide, (STACK_EXIT, STACK_EXIT), guide_center + offset + UP * .127,
             guide_center + offset + UP * 1.980, .008, rail)
        tube_guide.model().name = f"Fixed weight guide {direction:+d}"
    empty_plates = []
    for index in range(12):
        z = STACK_START.z - .065 - .027 * (index + 6)
        center = guide_center + UP * z
        empty_plates.append((center + Vector((-.127, -.068, -.009)), center + Vector((.127, .068, .010)), plates))
    add_box_prop("Pulldown stationary plates", material, empty_plates)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations" / FILENAME)
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    middle = (PHASES["pull"]["start"] + PHASES["hold"]["start"]) / 2
    pose = pose_at(middle)
    rig = make_rig(lambda _: pose, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_reference"] = "https://www.acefitness.org/resources/everyone/exercise-library/158/seated-lat-pulldown/"
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=hands_on_bar, shoes=flat_standing_footwear, extras=fit_supports,
                         connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                         sleeve_trim={"R": "fabric", "L": "fabric"}, shoulder_smoothing=False,
                         shirt_options={"shoulder_starts": {"R": 17, "L": 8}},
                         trouser_profile=PELVIS_PROFILE, arm_profile=((.030, .055, .052), *ARM),
                         arm_blend=(.035, .235))
    add_moving_equipment(rig, pose)
    add_station(rig, avatar.data.materials[0])
    markers = [(phase["start"], "Set up" if name == "setup" else name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Seated cable lat pulldown · controlled return", markers=markers, duration=DURATION, fps=FPS)
    camera("Front · centered", (-.120, 4.25, 1.065), (-.120, .090, 1.065), 2.33)
    bpy.context.scene.camera = camera("Side · right", (4.25, .085, 1.300), (0, .085, 1.047), 2.34)
    camera("Three-quarter · right front", (2.38, 3.91, 1.443), (-.100, .055, 1.047), 2.37)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
