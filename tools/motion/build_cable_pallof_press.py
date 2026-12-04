#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log standing cable Pallof press."""

import argparse
from functools import partial
from pathlib import Path

import bpy
from mathutils import Vector

from build_pushup import RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig, rgb
from build_seated_cable_row import tube
from build_standing_anti_rotation_hold import ANCHOR_TIE, GRIP_RADIUS, GRIP_TIE, HANDLE as STANDING_HANDLE, HEIGHT, gripping_hand, standing_pose
from pushup_avatar import ARM, CUFFED_LEG, Surface, flat_standing_footwear, model_avatar


MOTION_ID = "oedb-1194"
FILENAME = "cable-pallof-press.glb"
DURATION = 5
FPS = 60
UP = Vector((0, 0, 1))
FORWARD = Vector((0, 1, 0))
HANDLE = "Cable grip"
HANDLE_EYE = "Grip cable eye"
CABLE_EXIT = "Side cable exit"
UPPER_EXIT = "Upper cable exit"
STACK = "Cable weight stack"
EYE_OFFSET = -RIGHT * .106
EXIT = Vector((-.807, .315, HEIGHT))
LOWER_TURN = Vector((-.904, .315, HEIGHT + .054))
UPPER_TURN = Vector((-.904, .315, 1.803))
UPPER_POSITION = Vector((-1.071, .315, 1.803))
STACK_START = Vector((UPPER_POSITION.x, UPPER_POSITION.y, .620))
PHASES = {
    "setup": {"start": 0.0, "cue": "Stand sideways to a chest-height pulley. Plant both feet, soften your knees, and hold the handle close with both hands."},
    "press": {"start": .45, "cue": "Press the handle straight forward from your chest. Keep your shoulders and hips facing ahead."},
    "hold": {"start": 1.80, "cue": "Hold with your arms long. Breathe and resist the sideways pull without turning."},
    "return": {"start": 3.05, "cue": "Bring the handle slowly back to your chest. Keep your feet planted and your torso steady."},
    "reset": {"start": 4.45, "cue": "Keep the cable under tension. Set up facing the other way to work the other side."},
}


def progress_at(seconds):
    press, hold, release, reset = (PHASES[name]["start"] for name in ("press", "hold", "return", "reset"))
    if seconds <= press or seconds >= reset:
        return 0
    if seconds < hold:
        return blend_amount((seconds - press) / (hold - press))
    if seconds <= release:
        return 1
    return 1 - blend_amount((seconds - release) / (reset - release))


def pose_at(seconds):
    bones = standing_pose(progress_at(seconds))
    grip = bones.pop(STANDING_HANDLE)[0]
    bones.pop(ANCHOR_TIE)
    bones.pop(GRIP_TIE)
    eye = grip + EYE_OFFSET
    base_eye = Vector((0, EXIT.y, HEIGHT)) + EYE_OFFSET
    moved_cable = (eye - EXIT).length - (base_eye - EXIT).length
    stack = STACK_START + UP * moved_cable
    bones.update({
        HANDLE: (grip, grip + UP * .10, None),
        HANDLE_EYE: (eye, eye + FORWARD * .06, None),
        CABLE_EXIT: (EXIT, EXIT + FORWARD * .06, None),
        UPPER_EXIT: (UPPER_POSITION, UPPER_POSITION + FORWARD * .06, None),
        STACK: (stack, stack + FORWARD * .07, None),
    })
    return bones


def add_moving_equipment(rig, pose):
    moving = Surface(rig)
    chrome = ("677a75", "9baea5", "c4d7cb")
    cable = ("3b4947", "546764", "829690")
    rubber = ("394a46", "51675e", "718879")
    accent = ("865d43", "b98759", "e3b684")
    plate = ("465759", "5e7779", "789295")
    grip, eye, stack = (pose[name][0] for name in (HANDLE, HANDLE_EYE, STACK))
    tube(moving, (HANDLE, HANDLE), grip - UP * .089, grip + UP * .089, GRIP_RADIUS, rubber, sides=16)
    for sign in (-1, 1):
        grip_end = grip + sign * UP * .086
        outside = grip_end + sign * UP * .026
        shoulder = grip + sign * UP * .101 - RIGHT * .051
        tube(moving, (HANDLE, HANDLE), grip_end, outside, .013, accent)
        tube(moving, (HANDLE, HANDLE), outside, shoulder, .0070, chrome)
        tube(moving, (HANDLE, HANDLE), shoulder, eye + RIGHT * .013, .0070, chrome)
    tube(moving, (HANDLE, HANDLE), eye + RIGHT * .017, eye, .0100, accent)
    tube(moving, (HANDLE_EYE, CABLE_EXIT), eye, EXIT, .0043, cable, sides=8)
    tube(moving, (STACK, UPPER_EXIT), stack, UPPER_POSITION, .0043, cable, sides=8)
    tube(moving, (STACK, STACK), stack, stack - UP * .061, .010, chrome)

    basis = moving.basis(STACK)
    box_faces = ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))
    palette = [rgb(tone) for tone in plate]
    for index in range(5):
        height = -.065 - .029 * index
        corners = [(x, y, z) for z in (height - .010, height + .010)
                   for x, y in ((-.111, -.060), (.111, -.060), (.111, .060), (-.111, .060))]
        for face, color in zip(box_faces, (0, 2, 1, 0, 1, 0), strict=True):
            moved = [moving.point(basis, corners[vertex], ((STACK, 1),), palette[color]) for vertex in face]
            moving.faces.append(tuple(moved))
    pin = stack + Vector((.054, .055, -.124))
    tube(moving, (STACK, STACK), pin, pin + FORWARD * .030, .008, accent)
    moving.model().name = "Pallof handle, selected plates and moving cable"


def add_station(rig, material):
    structure = ("425954", "5b746b", "839b8d")
    rail = ("596e67", "7b948b", "a5bdb1")
    hardware = ("394d4a", "617978", "8da7a1")
    plates = ("47585a", "60777a", "829899")
    housing = ("725b49", "ac805c", "d8b287")
    fixed = Surface(rig)
    for joint, start, end in ((CABLE_EXIT, EXIT, LOWER_TURN), (CABLE_EXIT, LOWER_TURN, UPPER_TURN),
                              (UPPER_EXIT, UPPER_TURN, UPPER_POSITION)):
        tube(fixed, (joint, joint), start, end, .0043, hardware, sides=8)
    for joint, center in ((CABLE_EXIT, LOWER_TURN), (UPPER_EXIT, UPPER_TURN), (UPPER_EXIT, UPPER_POSITION)):
        tube(fixed, (joint, joint), center - FORWARD * .021, center + FORWARD * .021, .034, hardware, sides=16)
    base_guide = Vector((UPPER_POSITION.x, UPPER_POSITION.y, 0))
    for sign in (-1, 1):
        guide = base_guide + sign * RIGHT * .072
        tube(fixed, (UPPER_EXIT, UPPER_EXIT), guide + UP * .123, guide + UP * 1.755, .0076, rail)
    fixed.model().name = "Cable carrier guides and fixed pulleys"

    add_box_prop("Pallof cable station frame", material, (
        ((-1.320, .061, 0), (-.722, .151, .048), structure),
        ((-1.319, .489, 0), (-.722, .579, .048), structure),
        ((-1.271, .094, .010), (-1.207, .542, .065), rail),
        ((-.825, .092, .010), (-.764, .541, .065), rail),
        ((-1.265, .394, .054), (-1.201, .462, 1.841), structure),
        ((-.921, .397, .053), (-.861, .460, 1.840), structure),
        ((-.896, .197, .056), (-.850, .253, 1.835), rail),
        ((-1.280, .387, 1.782), (-.859, .469, 1.858), structure),
        ((-1.208, .394, .077), (-.903, .445, .141), structure),
        ((-.922, .229, HEIGHT - .035), (-.855, .384, HEIGHT + .088), hardware),
        ((-.863, .265, HEIGHT - .027), (-.803, .365, HEIGHT + .031), housing),
    ))
    resting = []
    for index in range(11):
        center = base_guide + UP * (STACK_START.z - .065 - .029 * (index + 5))
        resting.append((center + Vector((-.111, -.060, -.010)), center + Vector((.111, .060, .010)), plates))
    add_box_prop("Pallof resting weight plates", material, resting)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations" / FILENAME)
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    reach_window = (PHASES["press"]["start"], PHASES["hold"]["start"])
    bind_time = sum(reach_window) / 2
    pose = pose_at(bind_time)
    rig = make_rig(lambda _: pose, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_reference"] = "https://www.acefitness.org/resources/everyone/exercise-library/332/standing-anti-rotation-press/"
    rig["coach"] = PHASES
    hands = partial(gripping_hand, handle_name=HANDLE, fit_pose=pose_at, reach_window=reach_window)
    avatar = model_avatar(rig, hands=hands, shoes=flat_standing_footwear, connected_hands=True,
                         rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, shoulder_smoothing=False,
                         sleeve_trim={"R": "fabric", "L": "fabric"}, arm_profile=((.036, .052, .049), (.074, .055, .052), *ARM[1:]),
                         leg_profile=((.013, .051, .069), (.077, .067, .074), *CUFFED_LEG[2:]),
                         trouser_profile=((-.034, .167, .085), (.012, .160, .099), (.050, .149, .096), (.098, .135, .086)))
    add_moving_equipment(rig, pose)
    add_station(rig, avatar.data.materials[0])
    markers = [(phase["start"], "Set up" if name == "setup" else name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Standing cable Pallof press · steady trunk", markers=markers, duration=DURATION, fps=FPS)
    camera("Front · centered", (-.52, 4.10, .995), (-.52, .23, .970), 2.26)
    bpy.context.scene.camera = camera("Side · right and angled", (3.77, 1.37, 1.135), (-.34, .31, .931), 2.28)
    camera("Three-quarter · right front", (2.37, 3.43, 1.279), (-.44, .25, .923), 2.32)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
