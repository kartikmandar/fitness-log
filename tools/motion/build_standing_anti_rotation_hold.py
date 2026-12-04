#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author an original timed, standing resistance-band anti-rotation hold."""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_band_row import body_axis
from build_pushup import RIGHT, ROOT, add_box_prop, animate, blend_amount, bone_frame, camera, export_glb, make_rig, rgb
from build_single_arm_row import elbow_in_plane
from pushup_avatar import ARM, CUFFED_LEG, flat_standing_footwear, lit_color, model_avatar


MOTION_ID = "workoutdb-resistance-band-standing-an-fe6fc7dc0d"
FILENAME = "standing-anti-rotation-hold.glb"
DURATION = 6.5
ANCHOR = "Lateral band anchor"
HANDLE = "Band handle"
ANCHOR_TIE, GRIP_TIE = "Anchor tie", "Grip tie"
UP = Vector((0, 0, 1))
HEIGHT = 1.284
ANCHOR_POINT = Vector((-.970, .315, HEIGHT))
GRIP_RADIUS = .013
PHASES = {
    "setup": {"start": 0.0, "cue": "Stand side-on to a secure chest-height anchor. Plant both feet and soften your knees."},
    "reach": {"start": .6, "cue": "Use both hands to reach straight forward at chest height."},
    "hold": {"start": 2.0, "cue": "Keep your arms long. Hold still and breathe with your shoulders and hips facing forward."},
    "return": {"start": 4.7, "cue": "Bring your hands back toward your chest without turning or leaning."},
    "reset": {"start": 6.0, "cue": "Keep the band under control. Set up facing the other way to train the other side."},
}


def reach_at(seconds):
    reach, hold, back, reset = (PHASES[name]["start"] for name in ("reach", "hold", "return", "reset"))
    if seconds <= reach or seconds >= reset:
        return 0
    if seconds < hold:
        return blend_amount((seconds - reach) / (hold - reach))
    if seconds <= back:
        return 1
    return 1 - blend_amount((seconds - back) / (reset - back))


def standing_pose(reached):
    ankle_center = Vector((0, 0, .107))
    knee_center = ankle_center + body_axis(7) * .365
    pelvis = knee_center + body_axis(-8) * .395
    spine = body_axis(1)
    chest = pelvis + spine * .54
    neck = chest + spine * .035
    head = neck + spine * .125
    grip = Vector((0, .315 + .301 * reached, HEIGHT))
    grip_tie = grip - RIGHT * .043
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
        HANDLE: (grip, grip + UP * .10, None),
        ANCHOR_TIE: (ANCHOR_POINT, ANCHOR_POINT + UP * .06, None),
        GRIP_TIE: (grip_tie, grip_tie + UP * .06, None),
    }
    for side, sign in (("R", 1), ("L", -1)):
        offset = RIGHT * (sign * .131)
        ankle, knee, hip = (point + offset for point in (ankle_center, knee_center, pelvis))
        shoe = offset + Vector((0, .048, .026))
        toe = shoe + Vector((0, .121, .008))
        shoulder = chest + RIGHT * (sign * .176)
        grip_center = grip - sign * UP * .042
        # Keep the palm seated on the same part of the grip as the wrist
        # rotates toward neutral during extension.
        lateral, vertical = .051 - .016 * reached, -.044 + .036 * reached
        reach = .0944 if side == "R" else .075
        behind = sqrt(reach**2 - lateral**2 - vertical**2)
        wrist = grip_center + Vector((sign * lateral, -behind, vertical))
        hand_axis = (grip_center - wrist).normalized()
        elbow = elbow_in_plane(shoulder, wrist, -hand_axis - UP * .12)
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, wrist + hand_axis * .103, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (shoe, shoe + Vector((0, .066, 0)), None),
        })
    return bones


def pose_at(seconds):
    return standing_pose(reach_at(seconds))


REACH_WINDOW = (PHASES["reach"]["start"], PHASES["hold"]["start"])


def fit_palm_to_shaft(surface, hand, rings, station, *, handle_name, fit_pose, reach_window):
    # The hand tilts about its grip. Shape the skin on the wrist side of a
    # plane tangent to the handle through the entire turn, not just at bind.
    start, stop = reach_window
    constraints = []
    for index in range(25):
        pose = fit_pose(start + (stop - start) * index / 24)
        center = pose[handle_name][0] + UP * station
        frame = bone_frame(*pose[hand][:2])
        radial = frame.translation - center
        radial.z = 0
        radial.normalize()
        constraints.append((center, frame, radial))
    basis = surface.basis(hand)
    inverse = basis.inverted()
    for vertex in (index for ring in rings for index in ring):
        local = inverse @ surface.points[vertex]
        radial_trim = max((GRIP_RADIUS + .0008 - radial.dot(frame @ local - center)) / -radial.dot(frame.col[1].xyz)
                          for center, frame, radial in constraints)
        local.y -= max(0, radial_trim)
        if station > 0:
            # Raising this underside clears the center strap and moves the
            # higher palm away from the shaft throughout its tilt.
            strap_clearance = max((HEIGHT + .011 - (frame @ local).z) / frame.col[2].z
                                  for _, frame, _ in constraints)
            local.z += max(0, strap_clearance)
        surface.points[vertex] = basis @ local


def gripping_hand(surface, side, wrist, *, handle_name=HANDLE, fit_pose=pose_at, reach_window=REACH_WINDOW):
    name = f"Palm.{side}"
    sign = 1 if side == "R" else -1
    basis = surface.basis(name)
    hand = surface.basis(handle_name)
    station = -.042 * sign
    reach = (basis.translation - hand @ Vector((0, station, 0))).length
    palm_profile = ((.016, .025, .022), (.036, .029, .027), (reach - .028, .028, .026),
                    (reach - .019, .025, .023))
    palm = [surface.ring(basis, *shape, "skin", ((name, 1),)) for shape in palm_profile]
    fit_palm_to_shaft(surface, name, palm, station, handle_name=handle_name, fit_pose=fit_pose, reach_window=reach_window)
    surface.patch(wrist, palm[0])
    for first, last in zip(palm, palm[1:]):
        surface.bridge(first, last)
    surface.faces.append(tuple(palm[-1]))

    def wrap(center, length, start, end, depth, sections):
        rings = []
        for step in range(sections + 1):
            fraction = step / sections
            angle = radians(start + (end - start) * fraction)
            taper = 1 - .5 * max(0, fraction * 4 - 3) ** 2
            ring = []
            for corner in range(8):
                shape = corner * pi / 4
                radius = GRIP_RADIUS + .0007 + depth * taper * (1 + sin(shape))
                point = (sign * radius * cos(angle), station + center + length * taper * cos(shape),
                         radius * sin(angle))
                ring.append(surface.point(hand, point, ((handle_name, 1),), lit_color("skin", angle + shape * .23)))
            rings.append(ring)
        for first, last in zip(rings, rings[1:]):
            surface.bridge(first, last)
        surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))

    wrap(0, .028, 38, 104, .010, 10)
    for center, end in ((-.026, 197), (-.013, 215), (0, 210), (.013, 204)):
        wrap(center, .006, 58, end, .0062, 19)
    wrap(.026, .0075, 65, -49, .0068, 15)


def add_equipment(surface):
    surface.loft(HANDLE, ((-.089, .013, .013), (-.083, .013, .013), (.081, .013, .013),
                          (.087, .013, .013)), "seam", sides=16)
    for low, high in ((-.094, -.083), (.081, .094)):
        surface.loft(HANDLE, ((low, .014, .014), (high, .014, .014)), "sole", sides=16)
    # The moving ring sits in the gap between the hands and joins the same grip throughout.
    surface.loft(HANDLE, ((-.0045, .020, .010), (.0045, .020, .010)), "sole", center_x=-.026, sides=12)
    colors = tuple(rgb(value) for value in ("bc5a2a", "d77a35", "e99950", "df8b42"))
    rings = []
    for joint in (ANCHOR_TIE, GRIP_TIE):
        basis = surface.basis(joint)
        coords = ((0, -.010, -.003), (0, .010, -.003), (0, .010, .003), (0, -.010, .003))
        rings.append([surface.point(basis, point, ((joint, 1),), color)
                      for point, color in zip(coords, colors, strict=True)])
    surface.bridge(*rings)
    surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))


def add_anchor(material):
    green = ("47635b", "668779", "9fb8a5")
    dark = ("354943", "557364", "94a99c")
    add_box_prop(ANCHOR, material, (
        ((-1.225, .181, 0), (-.950, .459, .035), green),
        ((-1.143, .281, .035), (-1.069, .353, 1.344), green),
        ((-1.146, .275, HEIGHT - .030), (-1.053, .355, HEIGHT + .030), dark),
        ((-1.077, .301, HEIGHT - .015), (-.970, .329, HEIGHT + .015), dark),
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{FILENAME}")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bind_time = (PHASES["reach"]["start"] + PHASES["hold"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(bind_time), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    character = model_avatar(rig, shoes=flat_standing_footwear, hands=gripping_hand, extras=add_equipment,
                             connected_hands=True, rounded_elbows=True, rounded_knees=True,
                             ankle_cuffs=True, shoulder_smoothing=False, sleeve_trim={"R": "fabric", "L": "fabric"},
                             leg_profile=((.013,.051,.069), (.077,.067,.074), *CUFFED_LEG[2:]),
                             trouser_profile=((-.034,.167,.085), (.012,.160,.099), (.050,.149,.096), (.098,.135,.086)),
                             arm_profile=((.036,.052,.049), (.074,.055,.052), *ARM[1:]))
    add_anchor(character.data.materials[0])
    animate(rig, pose_at, clip="Standing band anti-rotation hold · fixed stance", duration=DURATION,
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()])
    camera("Front · centered", (-.48, 3.40, 1.025), (-.48, 0, .90), 2.13)
    bpy.context.scene.camera = camera("Side · right and angled", (3.16, 1.68, 1.25), (-.36, .27, .90), 2.09)
    camera("Three-quarter · left", (-2.60, 2.62, 1.60), (-.42, .24, .90), 2.15)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
