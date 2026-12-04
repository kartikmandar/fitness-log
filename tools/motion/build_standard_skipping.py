#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original standard two-foot forward jump rope animation.

Technique references:
https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/595.yaml
https://www.thejumpropecoachchris.com/beginner/day-2
https://us.humankinetics.com/blogs/excerpt/improve-overall-conditioning-with-these-basic-jump-rope-techniques
"""

import argparse
from math import cos, pi, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_barbell_rdl import wrapped_hand
from build_dumbbell_bench_press import horizontal_loft
from build_parallel_bar_dips import elbow_at
from build_pull_up import eased_phase, sagittal_axis
from build_pushup import RIGHT, ROOT, animate, camera, export_glb, make_rig, rgb
from pushup_avatar import ARM, model_avatar, standing_footwear


MOTION_ID = "oedb-595"
CLIP = "Standard skipping · one jump per turn"
DURATION, FPS = .75, 60
PHASES = {
    "swing": {"start": 0.0, "cue": "Turn the rope forward with small wrist circles. Keep your hands low beside your hips."},
    "jump": {"start": .27, "cue": "Make one low jump with both feet as the rope passes underneath."},
    "land": {"start": .48, "cue": "Land softly together on the balls of your feet with your knees relaxed."},
    "reset": {"start": .63, "cue": "Stay tall and let the next wrist turn continue into the same rhythm."},
}
ROPE = "Jump rope"
HANDLE_X, ROPE_END_X = .284, .331
CORD_REACH, CORD_RADIUS, HANDLE_RADIUS = .956, .0048, .014
FOREFOOT_HALF_SPACING = .073
UPPER_SHOE_ANGLE, SHOE_TREAD_POINT, TREAD_DEPTH = 12, .103, .026
SHOE_CLEARANCE = .00055


def handle_name(side):
    return f"Rope handle.{side}"


def jump_height(seconds):
    takeoff, land = PHASES["jump"]["start"], PHASES["land"]["start"]
    if seconds <= takeoff or seconds >= land:
        return 0
    flight = (seconds - takeoff) / (land - takeoff)
    return 4 * .052 * flight * (1 - flight)


def pose_at(seconds):
    # Return the exact same start pose at the continuous loop seam.
    seconds %= DURATION
    phase = 2 * pi * seconds / DURATION
    flight = jump_height(seconds)
    since_landing = (seconds - PHASES["land"]["start"]) % DURATION
    spring = eased_phase(since_landing, 0, .13, .22, .53)
    arc_axis = Vector((0, sin(phase), cos(phase)))
    hub = Vector((0, .135 + .011 * sin(phase), .982 + .006 * cos(phase)))

    shoe_forward = sagittal_axis(90 + UPPER_SHOE_ANGLE)
    shoe_up = Vector((0, -shoe_forward.z, shoe_forward.y))
    toe_z = SHOE_CLEARANCE - SHOE_TREAD_POINT * shoe_forward.z + TREAD_DEPTH * shoe_up.z
    shoe_middle = Vector((0, .015, toe_z + flight))
    ankle_center = shoe_middle - shoe_forward * .048 + shoe_up * .092
    # Keep the trunk over the forefeet as the knees bend during landing.
    knee_center = ankle_center + sagittal_axis(17 + 14 * spring) * .365
    pelvis = knee_center + sagittal_axis(4 - 17 * spring) * .395
    spine = sagittal_axis(2 + 5 * spring)
    chest = pelvis + spine * .54
    neck = chest + spine * .035
    head = neck + spine * .125

    # The rope swivels at each handle while wrists trace a shallow circle.
    # A small tilt of the handles follows the wrists through the turn.
    handle_axis = sagittal_axis(48 + 8 * sin(phase + .36))
    wrist_direction = Vector((0, -handle_axis.z, handle_axis.y))
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
        ROPE: (hub, hub + arc_axis * .13, None),
    }
    for side, sign in (("R", 1), ("L", -1)):
        grip = hub + RIGHT * (sign * HANDLE_X)
        wrist = grip + wrist_direction * .056
        shoulder = chest + RIGHT * (sign * .179)
        elbow = elbow_at(shoulder, wrist, sign)
        offset = RIGHT * (sign * FOREFOOT_HALF_SPACING)
        hip, knee, ankle, shoe = (point + offset for point in (pelvis, knee_center, ankle_center, shoe_middle))
        bones.update({
            handle_name(side): (grip, grip + handle_axis * .11, None),
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, grip, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, shoe + shoe_forward * .117, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + shoe_forward * .066, f"Shoe.{side}"),
        })
    return bones


def wrap_grip(surface, side, wrist):
    wrapped_hand(surface, side, wrist, grip_x=0, wrist_bar_blend=.46,
                 shaft_joint=handle_name(side), shaft_radius=HANDLE_RADIUS)


def add_handles(surface):
    palette = ("21344a", "344b62", "6e8599", "8ca2b4")
    stop = ROPE_END_X - HANDLE_X
    profile = ((-.063,.010), (-.056,HANDLE_RADIUS), (.036,HANDLE_RADIUS),
               (.042,.012), (stop,.009))
    for side, sign in (("R", 1), ("L", -1)):
        horizontal_loft(surface, handle_name(side),
                        sorted((sign * x, radius) for x, radius in profile), palette, sides=16)


def cord_sections(parameter):
    # The broad arch leaves room for both shoulders. Near each handle the
    # cord leaves the swiveling socket pointing slightly outward.
    return Vector((
        ROPE_END_X * (2 * parameter - 1) - .18 * sin(2 * pi * parameter),
        CORD_REACH * sin(pi * parameter) ** 1.2,
        0,
    ))


def add_rope(surface):
    add_handles(surface)
    basis = surface.basis(ROPE)
    bind = ((ROPE, 1),)
    tones = tuple(map(rgb, ("7d3b20", "a24b26", "dc7442", "f7a16b")))
    rings = []
    sections, faces = 36, 8
    for segment in range(sections + 1):
        parameter = segment / sections
        center = cord_sections(parameter)
        tangent = (cord_sections(min(1, parameter + .0005))
                   - cord_sections(max(0, parameter - .0005))).normalized()
        normal = Vector((-tangent.y, tangent.x, 0))
        ring = []
        for face in range(faces):
            angle = 2 * pi * face / faces
            radial = center + normal * (CORD_RADIUS * cos(angle))
            radial.z = CORD_RADIUS * sin(angle)
            ring.append(surface.point(basis, radial, bind, tones[(face + 1) // 2 % len(tones)]))
        rings.append(ring)
    for start, finish in zip(rings, rings[1:]):
        surface.bridge(start, finish)
    surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/standard-skipping.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original forward single-bounce skipping technique illustration"
    rig["coach"] = PHASES
    model_avatar(
        rig, hands=wrap_grip, shoes=standing_footwear, extras=add_rope,
        connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
        shoulder_smoothing=False, sleeve_trim={"R": "seam", "L": "seam"},
        arm_profile=((.036,.050,.050), (.065,.053,.051), (.090,.054,.052), *ARM[3:]),
    )
    animate(rig, pose_at, clip=CLIP, fps=FPS, duration=DURATION,
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()])
    bpy.context.scene.render.resolution_y = bpy.context.scene.render.resolution_x
    camera("Front · centered", (0, 3.80, 1.46), (0, .04, 1.02), 2.46)
    bpy.context.scene.camera = camera("Side · slightly forward", (3.80, .56, 1.45), (0, .04, 1.02), 2.49)
    camera("Three-quarter · right", (2.64, 2.92, 1.61), (0, .04, 1.02), 2.47)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
