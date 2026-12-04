#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author the original continuous Prone Y-W-T Raises illustration."""

import argparse
from math import atan2, cos, pi, radians, sin
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_pushup import RIGHT, ROOT, add_box_prop, animate, blend_amount, bone_frame, camera, export_glb, make_rig
from pushup_avatar import ARM, model_avatar, smoothstep


MOTION_ID = "oedb-1083"
FILENAME = "prone-ywt-raises.glb"
MAT = "Exercise mat"
DURATION = 10.6
UP = Vector((0, 0, 1))
PHASES = {
    "setup": {"start": 0.0, "cue": "Lie face down with your legs long. Look towards the mat and reach both arms diagonally overhead."},
    "lift": {"start": .45, "cue": "Lift your arms and upper chest slightly. Keep your hips supported and look down."},
    "y": {"start": 1.85, "cue": "Y: reach diagonally overhead with long arms and thumbs pointing up."},
    "bend": {"start": 2.9, "cue": "Keep your arms lifted as you bend your elbows towards your ribs."},
    "w": {"start": 4.65, "cue": "W: pause with elbows bent and your forearms pointing towards your head."},
    "open": {"start": 5.70, "cue": "Straighten your elbows and open both arms out to the sides."},
    "t": {"start": 7.30, "cue": "T: reach straight out from your shoulders with your thumbs pointing up."},
    "lower": {"start": 8.35, "cue": "Lower slowly and return your arms to the diagonal reach."},
    "reset": {"start": 10.0, "cue": "Settle your upper chest and keep your gaze down."},
}
# Upper-arm and forearm bearings in the plane of the mat, then elevation for
# each segment and the small upper-chest pitch, in degrees. The W bends by
# drawing the elbows down while the wrists remain at the upper corners.
REST = (44, 44, -7, -6.5, 0)
Y = (44, 44, 6, 4, 2.2)
W = (119, 18, 8, 6, 2.2)
T = (90, 90, 5, 5, 2.2)
KEYS = tuple((PHASES[phase]["start"], pose) for phase, pose in (
    ("setup", REST), ("lift", REST), ("y", Y), ("bend", Y), ("w", W), ("open", W),
    ("t", T), ("lower", T), ("reset", REST),
)) + ((DURATION, REST),)


def angles_at(seconds):
    for (start, before), (end, after) in zip(KEYS, KEYS[1:]):
        if seconds <= end:
            blend = blend_amount((seconds - start) / (end - start))
            return (radians(a + (b - a) * blend) for a, b in zip(before, after, strict=True))
    return map(radians, REST)


def arm_axis(bearing, elevation, sign):
    return Vector((sign * sin(bearing) * cos(elevation), cos(bearing) * cos(elevation), sin(elevation)))


def pose_at(seconds):
    upper_bearing, forearm_bearing, upper_elevation, forearm_elevation, pitch = angles_at(seconds)
    prone = Vector((0, cos(pitch), sin(pitch)))
    pelvis = Vector((0, -.263, .102))
    spine = pelvis + Vector((0, 0, .009))
    chest = spine + prone * .535
    neck = chest + prone * .066
    head = neck + Vector((0, .128, -.001))
    bones = {
        "Pelvis": (pelvis, pelvis + Vector((0, .170, 0)), None),
        "Spine": (spine, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + Vector((0, .185, 0)), "Neck"),
    }
    for side, sign in (("R", 1), ("L", -1)):
        shoulder = chest + RIGHT * (sign * .176)
        elbow = shoulder + arm_axis(upper_bearing, upper_elevation, sign) * .309
        forearm = arm_axis(forearm_bearing, forearm_elevation, sign)
        wrist = elbow + forearm * .270
        palm = wrist + arm_axis(forearm_bearing, forearm_elevation * .50, sign) * .115
        hip = pelvis + RIGHT * (sign * .102)
        knee = hip + Vector((sign * .013, -.391, -.025))
        ankle = knee + Vector((sign * .003, -.389, -.024))
        toe = ankle + Vector((sign * .010, -.149, -.025))
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (toe, toe + Vector((0, -.065, 0)), "Pelvis"),
        })
    return bones


def roll_with_up(head, tail):
    # Project the mat normal into each bone's transverse plane. This keeps the
    # sleeve/hand basis continuous as the arm passes right through the T axis.
    frame = bone_frame(head, tail)
    return atan2(-UP.dot(frame.col[0].xyz), UP.dot(frame.col[2].xyz))


def arm_rolls(pose):
    rolls = {f"{name}.{side}": pi for name in ("Thigh", "Shin", "Shoe", "Toe contact") for side in "RL"}
    for side, sign in (("R", 1), ("L", -1)):
        upper, lower, palm = (f"{name}.{side}" for name in ("Upper arm", "Forearm", "Palm"))
        upper_axis = (pose[upper][1] - pose[upper][0]).normalized()
        forearm_axis = (pose[lower][1] - pose[lower][0]).normalized()
        thumb_up = 1 - smoothstep((1 - upper_axis.dot(forearm_axis)) / 1.12)
        for joint, rotation in ((upper, 0), (lower, .58), (palm, 1)):
            rolls[joint] = roll_with_up(*pose[joint][:2]) - sign * (pi / 2) * rotation * thumb_up
    return rolls


def reaching_hand(surface, side, wrist):
    name = f"Palm.{side}"
    basis = surface.basis(name)
    sign = 1 if side == "R" else -1
    bind = ((name, 1),)
    palm = [surface.ring(basis, *shape, "skin", bind) for shape in
            ((.016, .026, .019), (.040, .036, .017), (.069, .037, .014), (.080, .031, .012))]
    surface.patch(wrist, palm[0])
    for before, after in zip(palm, palm[1:]):
        surface.bridge(before, after)
    surface.faces.append(tuple(palm[-1]))
    for x, length in ((-.024, .113), (-.008, .124), (.008, .121), (.023, .109)):
        surface.loft(name, ((.064, .008, .009), (.081, .008, .008), (length - .010, .007, .007),
                            (length, .004, .005)), "skin", sides=8, center_x=sign * x)
    thumb = [surface.ring(basis, axial, width, depth, "skin", bind, sides=10, center_x=-sign * x)
             for axial, x, width, depth in ((.034, .026, .013, .011), (.043, .039, .015, .011),
                                             (.058, .048, .012, .010), (.071, .052, .006, .006))]
    for before, after in zip(thumb, thumb[1:]):
        surface.bridge(before, after)
    surface.faces.extend((tuple(reversed(thumb[0])), tuple(thumb[-1])))


def resting_footwear(surface, side):
    ankle, toe = f"Shoe.{side}", f"Toe contact.{side}"
    surface.loft(ankle, ((-.043, .030, .029), (-.008, .038, .046), (.035, .043, .041),
                         (.078, .044, .034), (.124, .041, .027), (.153, .033, .022)), "fabric")
    surface.loft(toe, ((-.062, .037, .016), (-.026, .041, .019), (.010, .037, .015), (.043, .026, .011)),
                 "sole", center_z=-.009)


def fit_resting_support(surface):
    # Contour the resting pelvis and the soft underside of each shoe to the
    # mat. Upper chest and arms are left free to lift as one continuous sequence.
    anchored = {"Pelvis", *(f"{name}.{side}" for name in ("Thigh", "Shin", "Shoe", "Toe contact") for side in "RL")}
    for point, bind in zip(surface.points, surface.skin, strict=True):
        if all(joint in anchored for joint, _ in bind):
            contact = .012 if abs(point.x) > .035 and point.y < -.15 else .008
            if point.z < contact:
                point.z = .00035


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{FILENAME}")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(lambda _: pose_at(PHASES["y"]["start"]), motion_id=MOTION_ID, rolls=arm_rolls)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=reaching_hand, shoes=resting_footwear, extras=fit_resting_support,
                         connected_hands=True, rounded_elbows=True, ankle_cuffs=True, pelvis_depth=.108,
                         arm_profile=((.030, .055, .052), *ARM), sleeve_trim={"R": "fabric", "L": "fabric"})
    add_box_prop(MAT, avatar.data.materials[0], (
        ((-.515, -1.315, -.012), (.515, 1.025, 0), ("749588", "91b0a4", "c2d6ca")),
    ))
    animate(rig, pose_at, clip="Prone Y-W-T raises · three continuous reaches", rolls=arm_rolls, duration=DURATION,
            markers=[(phase["start"], name.upper() if len(name) == 1 else name.title()) for name, phase in PHASES.items()])
    overhead = camera("Overhead · full body", (0, -.095, 3.75), (0, -.095, .14), 2.52)
    overhead.rotation_euler = (overhead.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right and raised", (4, -.30, .67), (0, -.11, .13), 2.52)
    camera("Three-quarter · right", (2.55, -1.90, 2.50), (0, -.11, .13), 2.52)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
