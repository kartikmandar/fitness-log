#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the two original seated selectorized knee exercise demonstrations."""

import argparse
from dataclasses import dataclass
from math import cos, pi, radians, sin
from pathlib import Path

import bpy
from mathutils import Vector

from build_machine_chest_press import SIDES, arm_joints, grip_hands
from build_machine_leg_press import bound_box
from build_pushup import PELVIS_PROFILE, RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig
from build_seated_cable_row import braced_footwear, tube
from compact_seated_knee_motion import compact_seated_knee_asset
from pushup_avatar import ARM, Surface, model_avatar


DURATION, FPS = 5.2, 60
FORWARD = Vector((0, 1, 0))
UP = Vector((0, 0, 1))
SPINE = Vector((0, -sin(radians(7)), cos(radians(7))))
SEAT_TOP, BACK_FACE = .675, -.121
PELVIS = Vector((0, .014, SEAT_TOP + .120))
THIGH = Vector((0, .3942, -.025))
KNEE_AXIS = PELVIS + THIGH
PIVOT = "Knee machine pivot"
LEVER = "Knee lever"
ROLLER = "Ankle roller"
RESTRAINT = "Thigh restraint"
STACK = "Weight stack"
EXIT = "Stack cable exit"
TANGENT = "Cam cable tangent"
CAM_POINTS = tuple(f"Cam cable point {index:02}" for index in range(1, 13))
CAM = Vector((-.314, KNEE_AXIS.y, KNEE_AXIS.z))
CAM_RADIUS = .127
CAM_WRAP = .62
PULLEY_RADIUS = .046
ROLLER_RADIUS = .047
SHIN_LENGTH = .365
ROLLER_DISTAL = .303
TOP_PULLEY = Vector((CAM.x, -.279, CAM.z + CAM_RADIUS - PULLEY_RADIUS))
LOW_PULLEY = TOP_PULLEY + FORWARD * (2 * PULLEY_RADIUS) + UP * (2 * (PULLEY_RADIUS - CAM_RADIUS))
EXIT_POSITION = TOP_PULLEY - FORWARD * PULLEY_RADIUS
STACK_START = Vector((EXIT_POSITION.x, EXIT_POSITION.y, .459))
FIXED_RESTRAINT = Vector((0, .333, .8648))
REFERENCE = "https://kb.cybexintl.com/Product_Info/Life_Fitness_Circuit_Series_Machine_Use_Instructions.pdf"

FRAME = ("394f48", "536b60", "728d7e")
METAL = ("687f78", "8da397", "bdc9be")
PAD = ("354952", "4c626f", "708493")
GRIP = ("2c3f3c", "435856", "687f78")
ACCENT = ("906a43", "b98b58", "e7ba77")


@dataclass(frozen=True)
class Exercise:
    id: str
    action: str
    relaxed_angle: float
    active_angle: float
    roller_side: int
    roller_offset: float
    title: str
    cues: tuple[str, str, str, str, str]

    @property
    def coach(self):
        phases = (("setup", 0), (self.action, .48), ("top", 2.10), ("return", 2.75), ("reset", 4.70))
        return {key: {"start": seconds, "cue": cue} for (key, seconds), cue in zip(phases, self.cues, strict=True)}

    @property
    def curl(self):
        return self.roller_side < 0


EXERCISES = {
    "curl": Exercise("oedb-2495", "curl", 13, 104, -1, .0771, "Seated leg curl · controlled bilateral curl", (
        "Line your knees up with the machine pivot. Set the roller behind your lower calves and secure the thigh pad.",
        "Bend both knees and draw the roller down and back. Keep your back and thighs against their pads.",
        "Pause with both knees bent and your hips and back supported.",
        "Let your knees straighten slowly while keeping your lower legs in contact with the roller.",
        "Settle with both legs nearly straight. Keep holding the side handles.",
    )),
    "extension": Exercise("oedb-369", "extend", 88, 15, 1, .0776, "Leg extension · controlled bilateral lift", (
        "Line your knees up with the machine pivot. Set the roller low across the front of your shins and hold the handles.",
        "Raise the roller by straightening both knees. Keep your hips and back against the pads.",
        "Pause short of locking your knees. Keep both thighs supported.",
        "Bend both knees slowly as you lower the roller back to the start.",
        "Settle at the starting bend with your hips and back supported.",
    )),
}


def progress(seconds):
    if seconds <= .48 or seconds >= 4.70:
        return 0
    if seconds < 2.10:
        return blend_amount((seconds - .48) / (2.10 - .48))
    if seconds <= 2.75:
        return 1
    return 1 - blend_amount((seconds - 2.75) / (4.70 - 2.75))


def angle_at(exercise, seconds):
    return radians(exercise.relaxed_angle + (exercise.active_angle - exercise.relaxed_angle) * progress(seconds))


def grip_at(sign):
    return Vector((sign * .253, .154, SEAT_TOP + .124))


def cam_point(angle):
    return circle_point(CAM, CAM_RADIUS, angle)


def circle_point(center, radius, angle):
    return center + radius * (cos(angle) * FORWARD + sin(angle) * UP)


def pose_at(exercise, seconds):
    bend = angle_at(exercise, seconds)
    shin = cos(bend) * FORWARD - sin(bend) * UP
    anterior = sin(bend) * FORWARD + cos(bend) * UP
    roller = KNEE_AXIS + ROLLER_DISTAL * shin + exercise.roller_side * exercise.roller_offset * anterior
    toe_axis = (anterior + .10 * shin).normalized()
    sole_normal = RIGHT.cross(toe_axis)
    neck_base = PELVIS + SPINE * .538
    neck = neck_base + SPINE * .035
    head = neck + SPINE * .125
    cable_travel_angle = abs(bend - radians(exercise.relaxed_angle))
    stack = STACK_START + UP * CAM_RADIUS * cable_travel_angle
    tangent_angle = pi / 2 if exercise.curl else -pi / 2
    tangent = cam_point(tangent_angle)
    bones = {
        "Pelvis": (PELVIS, PELVIS + UP * .17, None),
        "Spine": (PELVIS, neck_base, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + SPINE * .185, "Neck"),
        PIVOT: (CAM, CAM + FORWARD * .065, None),
        LEVER: (CAM, CAM + (roller - KNEE_AXIS), None),
        ROLLER: (roller, roller + shin * .065, LEVER),
        STACK: (stack, stack + FORWARD * .070, None),
        EXIT: (EXIT_POSITION, EXIT_POSITION + FORWARD * .060, None),
        TANGENT: (tangent, tangent + FORWARD * .050, None),
    }
    if exercise.curl:
        bones[RESTRAINT] = (FIXED_RESTRAINT, FIXED_RESTRAINT + FORWARD * .060, None)
    # The lever and cable pin rotate around the same fixed axis. The other end
    # of the arc stays at the upper tangent as the rising stack takes up cable.
    wrap = CAM_WRAP + cable_travel_angle
    for index, name in enumerate(CAM_POINTS, start=1):
        angle = tangent_angle + exercise.roller_side * wrap * index / len(CAM_POINTS)
        center = cam_point(angle)
        tangent_axis = -sin(angle) * FORWARD + cos(angle) * UP
        # The last ring is the fixed pin on the moving cam. Keeping it on
        # that lever preserves its path without a duplicate world-space track.
        bones[name] = (center, center + tangent_axis * .045, LEVER if name == CAM_POINTS[-1] else None)
    for side, sign in SIDES:
        shoulder = neck_base + Vector((sign * .178, .012, -.012))
        grip = grip_at(sign)
        elbow, wrist, forearm = arm_joints(shoulder, grip, sign)
        hip = PELVIS + RIGHT * (sign * .116)
        knee = hip + THIGH
        ankle = knee + SHIN_LENGTH * shin
        shoe = ankle + toe_axis * .044 - sole_normal * .086
        toe = shoe + toe_axis * .120
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + forearm * .106, f"Forearm.{side}"),
            f"Grip carrier.{side}": (grip, grip + FORWARD * .070, None),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, toe, f"Shoe.{side}"),
        })
    return bones


def fit_supports(surface):
    for index, (point, bindings) in enumerate(zip(surface.points, surface.skin, strict=True)):
        joints = {name for name, _ in bindings}
        if abs(point.x) < .166 and -.129 < point.y < .112 and point.z < SEAT_TOP + .008 and "Pelvis" in joints:
            surface.points[index].z = SEAT_TOP + .00025
        if abs(point.x) < .151 and .766 < point.z < 1.381 and point.y < BACK_FACE and joints & {"Spine", "Pelvis"}:
            surface.points[index].y = BACK_FACE + .00025


def add_pads(rig, pose, material):
    add_box_prop("Knee machine seat pad", material, (((-.177, -.143, .608), (.177, .358, SEAT_TOP), PAD),))
    add_box_prop("Knee machine back pad", material, (((-.153, -.190, .760), (.153, BACK_FACE, 1.385), PAD),))
    roller = pose[ROLLER][0]
    pad = Surface(rig)
    tube(pad, (ROLLER, ROLLER), roller - RIGHT * .276, roller + RIGHT * .226, ROLLER_RADIUS, PAD, sides=32)
    for x, direction in ((-.276, -1), (.226, 1)):
        side = roller + RIGHT * x
        tube(pad, (ROLLER, ROLLER), side, side + RIGHT * (.010 * direction), ROLLER_RADIUS * .92, ACCENT, sides=32)
    pad.model().name = "Knee machine ankle roller"
    if RESTRAINT in pose:
        restraint = Surface(rig)
        tube(restraint, (RESTRAINT, RESTRAINT), FIXED_RESTRAINT - RIGHT * .217, FIXED_RESTRAINT + RIGHT * .217,
             .041, PAD, sides=32)
        left = FIXED_RESTRAINT - RIGHT * .217
        tube(restraint, (RESTRAINT, RESTRAINT), left, left - RIGHT * .062 - FORWARD * .063,
             .016, FRAME)
        tube(restraint, (RESTRAINT, RESTRAINT), left - RIGHT * .062 - FORWARD * .063,
             CAM - FORWARD * .094 + UP * .010, .016, FRAME)
        restraint.model().name = "Knee machine thigh restraint"


def add_station(rig, pose, material):
    # No floor frame or upright passes under the rolling feet. The column and
    # stack sit outside the left leg, leaving the lever open on the right.
    add_box_prop("Knee machine frame", material, (
        ((-.483, -.457, .007), (.369, -.352, .068), FRAME),
        ((-.458, .039, .007), (.323, .130, .067), FRAME),
        ((-.379, -.446, .037), (-.274, .491, .091), FRAME),
        ((.196, -.445, .024), (.279, .118, .078), FRAME),
        ((-.067, -.126, .073), (.067, .024, .612), FRAME),
        ((-.125, -.145, .585), (.125, .318, .617), FRAME),
        ((-.066, -.237, .099), (.066, -.185, 1.399), FRAME),
        ((-.468, -.406, .066), (-.425, -.352, 1.033), FRAME),
        ((-.222, -.406, .066), (-.181, -.352, 1.033), FRAME),
        ((-.469, -.407, .995), (-.181, -.261, 1.045), FRAME),
    ))
    base_plates = []
    for index in range(11):
        low = STACK_START.z - .147 - index * .022
        base_plates.append(((STACK_START.x - .099, STACK_START.y - .051, low),
                            (STACK_START.x + .099, STACK_START.y + .051, low + .017), FRAME))
    add_box_prop("Knee machine stationary plates", material, base_plates)
    hardware = Surface(rig)
    for side, sign in SIDES:
        joint = f"Grip carrier.{side}"
        hand = grip_at(sign)
        tube(hardware, (joint, joint), hand - UP * .079, hand + UP * .077, .012, GRIP)
        tube(hardware, (joint, joint), hand - UP * .079, hand - UP * .112 - FORWARD * .065, .014, FRAME)
        tube(hardware, (joint, joint), hand - UP * .112 - FORWARD * .065,
             Vector((sign * .100, .089, SEAT_TOP - .073)), .014, FRAME)
    for sign in (-1, 1):
        rod = Vector((STACK_START.x + sign * .072, STACK_START.y, .087))
        tube(hardware, (EXIT, EXIT), rod, rod + UP * .860, .008, METAL)
    tube(hardware, (PIVOT, PIVOT), CAM - RIGHT * .030, CAM + RIGHT * .021, .034, ACCENT, sides=24)
    post_top = CAM - RIGHT * .052
    post_low = Vector((post_top.x, .337, .099))
    tube(hardware, (PIVOT, PIVOT), post_low, post_top, .029, FRAME)
    tube(hardware, (PIVOT, PIVOT), post_top, CAM - RIGHT * .026, .019, FRAME)
    hardware.model().name = "Knee machine handles and cam axle"


def fixed_pulley(cable, center):
    tube(cable, (EXIT, EXIT), center - RIGHT * .019, center + RIGHT * .019, PULLEY_RADIUS - .003, GRIP, sides=32)
    tube(cable, (EXIT, EXIT), center - RIGHT * .132, center - RIGHT * .012, .012, FRAME)
    tube(cable, (EXIT, EXIT), center - RIGHT * .131,
         Vector((center.x - .131, -.378, center.z)), .012, FRAME)


def fixed_wrap(cable, center, start, end):
    points = [circle_point(center, PULLEY_RADIUS, start + (end - start) * index / 12) for index in range(13)]
    for first, last in zip(points[:-1], points[1:], strict=True):
        tube(cable, (EXIT, EXIT), first, last, .0034, METAL, sides=8)


def add_drive(rig, pose, exercise):
    moving = Surface(rig)
    lever_foot = pose[ROLLER][0] - RIGHT * .309
    tube(moving, (LEVER, LEVER), CAM + RIGHT * .018, lever_foot, .021, FRAME)
    tube(moving, (LEVER, LEVER), lever_foot, pose[ROLLER][0] - RIGHT * .276, .016, METAL)
    tube(moving, (LEVER, LEVER), CAM - RIGHT * .013, CAM + RIGHT * .013, CAM_RADIUS - .005, FRAME, sides=40)
    cable_pin = pose[CAM_POINTS[-1]][0]
    tube(moving, (LEVER, LEVER), cable_pin - RIGHT * .011, cable_pin + RIGHT * .012, .008, ACCENT)
    stack = pose[STACK][0]
    for index in range(5):
        corner = stack + Vector((-.099, -.051, -.024 - index * .023))
        bound_box(moving, STACK, corner, RIGHT * .198, FORWARD * .102, UP * .018, FRAME)
    tube(moving, (STACK, STACK), stack, stack - UP * .105, .008, METAL)
    pin = stack + FORWARD * .049 - UP * .045 + RIGHT * .036
    tube(moving, (STACK, STACK), pin, pin + FORWARD * .034, .008, ACCENT)
    moving.model().name = "Knee machine lever and plates"

    cable = Surface(rig)
    fixed = pose[TANGENT][0]
    fixed_pulley(cable, TOP_PULLEY)
    if not exercise.curl:
        fixed_pulley(cable, LOW_PULLEY)
        tube(cable, (TANGENT, EXIT), fixed, LOW_PULLEY - UP * PULLEY_RADIUS, .0034, METAL, sides=8)
        fixed_wrap(cable, LOW_PULLEY, -pi / 2, -pi)
        tube(cable, (EXIT, EXIT), LOW_PULLEY - FORWARD * PULLEY_RADIUS, TOP_PULLEY + FORWARD * PULLEY_RADIUS,
             .0034, METAL, sides=8)
        fixed_wrap(cable, TOP_PULLEY, 0, pi)
    else:
        tube(cable, (TANGENT, EXIT), fixed, TOP_PULLEY + UP * PULLEY_RADIUS, .0034, METAL, sides=8)
        fixed_wrap(cable, TOP_PULLEY, pi / 2, pi)
    tube(cable, (EXIT, STACK), EXIT_POSITION, stack, .0034, METAL, sides=8)
    for first, last in zip((TANGENT, *CAM_POINTS[:-1]), CAM_POINTS, strict=True):
        tube(cable, (first, last), pose[first][0], pose[last][0], .0034, METAL, sides=8)
    cable.model().name = "Knee machine cable"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=EXERCISES)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--blend", type=Path)
    args = parser.parse_args()
    exercise = EXERCISES[args.mode]
    output = args.output or ROOT / "app" / "animations" / f"machine-leg-{args.mode}.glb"
    bpy.ops.wm.read_factory_settings(use_empty=True)
    start = pose_at(exercise, 1.29)
    rig = make_rig(lambda _: start, motion_id=exercise.id)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_reference"] = REFERENCE
    rig["coach"] = exercise.coach
    avatar = model_avatar(rig, hands=grip_hands, shoes=braced_footwear, extras=fit_supports,
                         connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                         sleeve_trim={"R": "fabric", "L": "fabric"}, shoulder_smoothing=False,
                         shirt_options={"shoulder_starts": {"R": 17, "L": 8}},
                         trouser_profile=PELVIS_PROFILE, arm_profile=((.030,.055,.052), *ARM), arm_blend=(.035, .235))
    material = avatar.data.materials[0]
    add_pads(rig, start, material)
    add_station(rig, start, material)
    add_drive(rig, start, exercise)
    markers = [(phase["start"], "Set up" if name == "setup" else name.title()) for name, phase in exercise.coach.items()]
    animate(rig, lambda seconds: pose_at(exercise, seconds), clip=exercise.title, markers=markers, duration=DURATION, fps=FPS)
    camera("Front · centered", (-.065, 3.750, 3.070), (-.065, .136, .863), 2.00)
    bpy.context.scene.camera = camera("Side · right", (3.850, .181, .978), (0, .181, .840), 2.05)
    camera("Three-quarter · right front", (3.170, 2.725, 1.866), (-.077, .166, .832), 2.08)
    output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(output.resolve())
    compact_seated_knee_asset(output)
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
