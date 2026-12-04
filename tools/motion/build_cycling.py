#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original steady seated Cycling demonstration.

Pinned exercise definition:
https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/177.yaml
Cycling Canada, Let's Ride coach workbook, The Basic Cycling Position:
https://cyclingbc.net/wp-content/uploads/2018/03/Cycling-BC_NCCP_Lets-Ride_v.2018.pdf#page=40
HSE, Discover Cycling, General bike fitting guidelines:
https://assets.hse.ie/media/documents/discover-cycling.pdf#page=10
"""

import argparse
from math import cos, radians, sin, sqrt, tau
from pathlib import Path

import bpy
from mathutils import Vector

from build_machine_leg_press import bound_box
from build_pull_up import BAR_RADIUS, PALM_REACH, overhand_wrap
from build_pushup import RIGHT, ROOT, animate, camera, export_glb, make_rig, rgb
from build_seated_cable_row import tube
from pushup_avatar import CUFFED_LEG, Surface, model_avatar


MOTION_ID = "cycling"
DURATION, FPS = 5.0, 30
BIND_TIME = .325  # Both cranks are horizontal at bind, away from either deep bend.
CRANK_RADIUS = .170
WHEEL_RADIUS = .337
PEDAL_RISE = .014
ANKLE_RISE, ANKLE_SETBACK = .089, .115
SADDLE_TOP = .916
FORWARD = Vector((0, 1, 0))
UP = Vector((0, 0, 1))
BRACKET = Vector((0, 0, .305))
PELVIS = Vector((0, -.164, .961))
REAR = Vector((0, -.47, WHEEL_RADIUS))
FRONT = Vector((0, .64, WHEEL_RADIUS))
FRAME = "Bicycle frame"
SIDES = (("R", 1), ("L", -1))
WHEELS = (("Rear wheel", REAR), ("Front wheel", FRONT))
PHASES = {
    "setup": {"start": 0.0, "cue": "Stay seated with a light grip, soft elbows, and your eyes looking ahead."},
    "press": {"start": 1.2, "cue": "Let each leg press in turn. Keep a little bend in the knee at the bottom."},
    "return": {"start": 3.8, "cue": "Let the other pedal rise as you press. Keep your hips level and your ankles relaxed."},
}
TECHNIQUE = "https://cyclingbc.net/wp-content/uploads/2018/03/Cycling-BC_NCCP_Lets-Ride_v.2018.pdf#page=40"
# Give the fabric a continuous fold behind the knee through a full pedal turn.
LEGS = (*CUFFED_LEG[:5], (.345, .048, .045), (.395, .046, .039), (.453, .047, .045), *CUFFED_LEG[9:])

PAINT = ("1c4f4b", "297b72", "62a394")
METAL = ("516064", "889c9b", "c2cfca")
RUBBER = ("242d33", "384448", "515e63")
RIM = ("344751", "4e686b", "93a6a6")
TREAD = ("785338", "b57943", "dba368")
SOLE = ("354548", "567270", "9bb1a5")
HELMET = ("9e592e", "dc8c46", "f5b566")


def rising_axis(tilt):
    return Vector((0, sin(tilt), cos(tilt)))


def crank_angle(seconds):
    return tau * (seconds - .075)


def pedal_axis(angle):
    pitch = radians(-2 + 8 * cos(angle + tau / 8))
    return Vector((0, cos(pitch), sin(pitch)))


def grip_at(sign):
    return Vector((sign * .193, .585, 1.017))


def bend_joint(origin, target, proximal, distal, pole):
    # Intersect the actual upper and lower segment lengths in the bend plane.
    reach = target - origin
    distance = reach.length
    reach /= distance
    bend = (pole - reach * pole.dot(reach)).normalized()
    along = (proximal ** 2 - distal ** 2 + distance ** 2) / (2 * distance)
    return origin + reach * along + bend * sqrt(proximal ** 2 - along ** 2)


def pose_at(seconds):
    wheel_turn = rising_axis(2 * crank_angle(seconds))
    torso = rising_axis(radians(30))
    pelvis_axis = rising_axis(radians(9))
    chest = PELVIS + torso * .54
    neck = chest + torso * .035
    head = neck + rising_axis(radians(14)) * .125
    bones = {
        "Pelvis": (PELVIS, PELVIS + pelvis_axis * .17, None),
        "Spine": (PELVIS, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + rising_axis(radians(6)) * .185, "Neck"),
        FRAME: (BRACKET, BRACKET + UP * .10, None),
        **{name: (center, center + wheel_turn * .15, None) for name, center in WHEELS},
    }
    for side, sign in SIDES:
        angle = crank_angle(seconds) + (0 if sign > 0 else tau / 2)
        orbit = rising_axis(angle) * CRANK_RADIUS
        crank = BRACKET + RIGHT * (sign * .078)
        pedal = BRACKET + RIGHT * (sign * .134) + orbit
        foot_forward = pedal_axis(angle)
        foot_up = RIGHT.cross(foot_forward)
        ankle = pedal - foot_forward * ANKLE_SETBACK + foot_up * ANKLE_RISE
        hip = PELVIS + RIGHT * (sign * .104)
        knee = bend_joint(hip, ankle, .395, .365, FORWARD)
        forefoot = ankle + foot_forward * .147

        shoulder = chest + Vector((sign * .193, .012, -.006))
        grip = grip_at(sign)
        elbow = bend_joint(shoulder, grip, .309, .270 + PALM_REACH, Vector((0, -.6, -1)))
        wrist = elbow + (grip - elbow).normalized() * .270
        bones.update({
            f"Crank.{side}": (crank, crank + orbit, None),
            f"Pedal.{side}": (pedal, pedal + foot_forward * .10, None),
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, grip, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, forefoot, f"Shin.{side}"),
            f"Toe contact.{side}": (forefoot, forefoot + foot_forward * .065, f"Shoe.{side}"),
        })
    return bones


def cycling_shoe(surface, side):
    shoe = f"Shoe.{side}"
    basis = surface.basis(shoe)
    surface.loft(shoe, ((-.065, .030, .027), (-.034, .038, .049), (.012, .043, .048),
                        (.068, .045, .039), (.121, .048, .027), (.176, .043, .025),
                        (.199, .025, .017)), "fabric", center_z=-.024)
    sole_height = PEDAL_RISE - ANKLE_RISE + .0002
    sole_section = ((-.041, 0), (.041, 0), (.041, .012), (-.041, .012))
    sole_colors = tuple(map(rgb, SOLE))
    rings = [[surface.point(basis, (width, length, sole_height + height), ((shoe, 1),), sole_colors[int(height > 0)])
              for width, height in sole_section] for length in (.036, .194)]
    close_rings(surface, rings)
    surface.loft(shoe, ((.024, .044, .017), (.039, .046, .016), (.052, .046, .015)), "seam", center_z=.011)


def fit_saddle_and_add_helmet(surface):
    # Fit the stationary trouser surface to the crown of the saddle.
    for point, bind in zip(surface.points, surface.skin, strict=True):
        if bind == (("Pelvis", 1),) and abs(point.x) < .123 and -.323 < point.y < -.038 and point.z < SADDLE_TOP + .020:
            point.z = SADDLE_TOP + .0002
    basis = surface.basis("Head")
    color = tuple(map(rgb, HELMET))
    profiles = ((.113, .078, .074), (.144, .086, .091), (.179, .082, .088),
                (.211, .071, .070), (.236, .039, .049))
    rings = []
    for axial, width, length in profiles:
        ring = []
        for index in range(24):
            angle = tau * index / 24
            point = (width * cos(angle), axial, length * sin(angle) + .008)
            ring.append(surface.point(basis, point, (("Head", 1),), color[1 + (sin(angle) > .3)]))
        rings.append(ring)
    close_rings(surface, rings)


def close_rings(surface, rings):
    for first, last in zip(rings[:-1], rings[1:], strict=True):
        surface.bridge(first, last)
    surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))


def torus(surface, joint, center, radius, width, depth, tones, *, segments=48):
    basis = surface.basis(joint)
    inverse = basis.inverted()
    colors = tuple(map(rgb, tones))
    rings = []
    for index in range(segments):
        heading = rising_axis(tau * index / segments)
        ring = []
        for segment in range(8):
            angle = tau * segment / 8
            point = center + heading * (radius + sin(angle) * depth) + RIGHT * (cos(angle) * width)
            ring.append(surface.point(basis, inverse @ point, ((joint, 1),), colors[min(segment // 3, 2)]))
        rings.append(ring)
    for first, last in zip(rings, (*rings[1:], rings[0]), strict=True):
        surface.bridge(first, last)


def add_wheels(rig):
    surface = Surface(rig)
    for joint, center in WHEELS:
        torus(surface, joint, center, WHEEL_RADIUS - .016, .018, .016, RUBBER)
        torus(surface, joint, center, .304, .013, .008, RIM)
        tube(surface, (joint, joint), center - RIGHT * .047, center + RIGHT * .047, .021, METAL)
        for index in range(16):
            angle = tau * index / 16
            hub = center + RIGHT * (.034 if index % 2 else -.034) + rising_axis(angle - .22) * .017
            rim = center + rising_axis(angle) * .304
            tube(surface, (joint, joint), hub, rim, .00135, METAL, sides=6)
        if joint == "Rear wheel":
            torus(surface, joint, center + RIGHT * .075, .047, .005, .006, METAL, segments=32)
    surface.model().name = "Bicycle wheels"


def add_frame(rig):
    surface = Surface(rig)
    post = Vector((0, -.135, .737))
    head_top = Vector((0, .485, .825))
    head_bottom = Vector((0, .537, .737))
    bar = Vector((0, .571, 1.010))
    for first, last, thickness in ((BRACKET, post, .023), (post, head_top, .019),
                                    (head_bottom, BRACKET, .025), (head_top, head_bottom, .024)):
        tube(surface, (FRAME, FRAME), first, last, thickness, PAINT)
    tube(surface, (FRAME, FRAME), BRACKET - RIGHT * .078, BRACKET + RIGHT * .078, .031, METAL)
    tube(surface, (FRAME, FRAME), post, Vector((0, -.178, .895)), .014, METAL)
    tube(surface, (FRAME, FRAME), head_top, Vector((0, .495, .951)), .018, PAINT)
    tube(surface, (FRAME, FRAME), Vector((0, .495, .951)), bar, .016, PAINT)
    for _, sign in SIDES:
        rear_dropout = REAR + RIGHT * (sign * .054)
        front_dropout = FRONT + RIGHT * (sign * .052)
        tube(surface, (FRAME, FRAME), post + RIGHT * (sign * .023), rear_dropout, .010, PAINT)
        tube(surface, (FRAME, FRAME), BRACKET + RIGHT * (sign * .039), rear_dropout, .012, PAINT)
        tube(surface, (FRAME, FRAME), head_bottom + RIGHT * (sign * .031), front_dropout, .017, PAINT)
        inner_bar = bar + Vector((sign * .135, .014, .007))
        tube(surface, (FRAME, FRAME), bar, inner_bar, .011, METAL)
        tube(surface, (FRAME, FRAME), inner_bar, grip_at(sign) + RIGHT * (sign * .067), BAR_RADIUS, RUBBER, sides=20)
    for sign in (-1, 1):
        tube(surface, (FRAME, FRAME), BRACKET + RIGHT * .075 + UP * (.094 * sign),
             REAR + RIGHT * .075 + UP * (.049 * sign), .003, RUBBER, sides=8)
    surface.model().name = "Bicycle frame and handlebar"


def add_saddle(rig):
    surface = Surface(rig)
    basis = surface.basis(FRAME)
    inverse = basis.inverted()
    # A short, narrow nose sits between the thighs as they pass the saddle.
    positive = ((.058, -.318), (.084, -.288), (.079, -.260), (.063, -.234),
                (.044, -.215), (.027, -.196), (.020, -.171), (.018, -.133),
                (.016, -.079), (.010, -.068))
    outline = (*positive, *((-x, y) for x, y in reversed(positive)))
    rings = []
    for height, scale, tone in ((SADDLE_TOP - .032, .79, RUBBER[0]),
                                 (SADDLE_TOP - .009, 1, RUBBER[1]), (SADDLE_TOP, .93, RUBBER[2])):
        rings.append([surface.point(basis, inverse @ Vector((x * scale, -.175 + (y + .175) * scale, height)),
                                    ((FRAME, 1),), rgb(tone)) for x, y in outline])
    close_rings(surface, rings)
    surface.model().name = "Bicycle saddle"


def add_drive(rig, pose):
    surface = Surface(rig)
    torus(surface, "Crank.R", BRACKET + RIGHT * .075, .092, .005, .006, METAL, segments=32)
    for side, sign in SIDES:
        crank, pedal = f"Crank.{side}", f"Pedal.{side}"
        pivot, axle_at_arm, _ = pose[crank]
        axle, tip, _ = pose[pedal]
        forward = (tip - axle).normalized()
        normal = RIGHT.cross(forward)
        tube(surface, (crank, crank), pivot, axle_at_arm, .014, METAL)
        tube(surface, (pedal, pedal), axle_at_arm - RIGHT * (sign * .006), axle + RIGHT * (sign * .042),
             .009, METAL)
        corner = axle - RIGHT * .045 - forward * .054 + normal * (PEDAL_RISE - .024)
        bound_box(surface, pedal, corner, RIGHT * .090, forward * .108, normal * .024, TREAD)
    surface.model().name = "Bicycle crank and pedals"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{MOTION_ID}.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bind = pose_at(BIND_TIME)
    rig = make_rig(lambda _: bind, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_reference"] = TECHNIQUE
    rig["coach"] = PHASES
    model_avatar(rig, hands=overhand_wrap, shoes=cycling_shoe, extras=fit_saddle_and_add_helmet,
                 rounded_elbows=True, rounded_knees=True, connected_hands=True, ankle_cuffs=True,
                 leg_profile=LEGS, sleeve_trim={"R": "seam", "L": "seam"})
    add_frame(rig)
    add_saddle(rig)
    add_wheels(rig)
    add_drive(rig, bind)
    animate(rig, pose_at, clip="Cycling · steady seated pedal turns", duration=DURATION, fps=FPS,
            markers=[(detail["start"], name.title()) for name, detail in PHASES.items()])
    # Square export framing fits the entire upright rider in the raw glTF cameras.
    bpy.context.scene.render.resolution_x = bpy.context.scene.render.resolution_y = 1200
    target = (0, .055, .885)
    camera("Front · down the handlebars", (0, 3.85, 1.85), target, 2.38)
    bpy.context.scene.camera = camera("Side · right and elevated", (3.65, .055, 1.23), target, 2.38)
    camera("Three-quarter · right front", (2.90, 2.21, 1.91), target, 2.38)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
