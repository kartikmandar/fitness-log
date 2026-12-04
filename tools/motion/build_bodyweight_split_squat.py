#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log Bodyweight Split Squat."""

import argparse
from math import pi, radians, sin, cos
from pathlib import Path

import bpy
from mathutils import Vector

from build_pushup import RIGHT, ROOT, animate, camera, export_glb, make_rig, relaxed_hand
from build_reverse_lunge import flat_articulated_footwear, foot_at, knee_at, progress
from pushup_avatar import model_avatar, smoothstep

MOTION_ID = "oedb-1907"
DURATION = 12.0
HALF = DURATION / 2
FRONT_CAMERA = "Front · knee tracking"
SIDE_CAMERA = "Side · split stance"
EXTRA_CAMERA = "Three-quarter · both feet"
SOURCES = (
    "https://info.bumptup.org/2023/06/13/split-squat/",
    "https://www.acefitness.org/resources/everyone/blog/5257/4-lower-body-movements-for-beginners/?topicScope=fitness",
)
PHASE_OFFSETS = {"setup": 0.0, "lower": .40, "bottom": 1.75, "rise": 2.20, "reset": 3.55, "switch": 3.85}
PHASES = {}
for offset, lead, rear in ((0, "right", "left"), (HALF, "left", "right")):
    cues = {
        "setup": f"Set your {lead} foot forward and flat, with the {rear} heel lifted.",
        "lower": f"Bend both knees and lower your hips. Let your {lead} knee follow its toes.",
        "bottom": f"Pause with the {rear} knee above the floor and both feet in place.",
        "rise": "Press through your front foot to stand in the same stance.",
        "reset": "Finish upright with your front foot flat and your back heel raised.",
        "switch": f"Bring your feet together, then step the {lead} foot back to start on the {rear}.",
    }
    for action, start in PHASE_OFFSETS.items():
        phase = f"{action}_{rear if action == 'switch' else lead}"
        PHASES[phase] = {"start": round(offset + start, 2), "cue": cues[action]}

STANCE_DEPTH = .820
REAR_HEEL_ANGLE = 53
NEUTRAL = Vector((0, -.015, .833))


def split_position(lead, depth=0):
    return Vector((lead * .015, -.330, .774 - .323 * depth))


def rep_depth(seconds):
    return (progress(seconds, PHASE_OFFSETS["lower"], PHASE_OFFSETS["bottom"]) -
            progress(seconds, PHASE_OFFSETS["rise"], PHASE_OFFSETS["reset"]))


def stance(seconds, lead):
    """Keep the stance fixed for each rep, then take two distinct steps."""
    if seconds < PHASE_OFFSETS["switch"]:
        depth = rep_depth(seconds)
        rear = (STANCE_DEPTH, 0, REAR_HEEL_ANGLE)
        return split_position(lead, depth), depth, {lead: (0, 0, 0), -lead: rear}

    together = progress(seconds, PHASE_OFFSETS["switch"], 4.78)
    split = progress(seconds, 4.98, 5.88)
    first_swing = 4 * together * (1 - together)
    second_swing = 4 * split * (1 - split)
    if seconds < 4.98:
        pelvis = split_position(lead).lerp(NEUTRAL, together)
        pelvis.x += lead * .064 * first_swing
    else:
        pelvis = NEUTRAL.lerp(split_position(-lead), split)
        pelvis.x -= lead * .064 * second_swing
    pelvis.z -= .028 * (first_swing + second_swing)
    return pelvis, 0, {
        lead: (STANCE_DEPTH * split, .105 * second_swing, REAR_HEEL_ANGLE * split),
        -lead: (STANCE_DEPTH * (1 - together), .105 * first_swing, REAR_HEEL_ANGLE * (1 - together)),
    }


def pose_at(seconds):
    lead = 1 if seconds < HALF or seconds >= DURATION else -1
    pelvis, depth, feet = stance(seconds % HALF, lead)
    pitch = radians(3 + 5.5 * depth)
    spine = Vector((0, sin(pitch), cos(pitch)))
    chest = pelvis + spine * .54
    neck = chest + spine * .035
    head = neck + spine * .125
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
    }
    for side, sign in (("R", 1), ("L", -1)):
        ankle, foot, sole = foot_at(sign, *feet[sign])
        hip = pelvis + RIGHT * (sign * .105)
        knee = knee_at(hip, ankle)
        shoulder = chest + RIGHT * (sign * .181)
        upper = Vector((sign * .132, -.045 + .07 * depth, -1)).normalized()
        lower = Vector((-sign * .052, .18 + .22 * depth, -1)).normalized()
        elbow = shoulder + upper * .309
        wrist = elbow + lower * .27
        palm = wrist + lower * .106
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, foot, None),
            f"Toe contact.{side}": (sole, sole + Vector((0, .066, 0)), None),
        })
    return bones


def fit_knee_crease(surface):
    # Leave room for the trouser fold while preserving the joint paths and weights.
    for side in "RL":
        shin, thigh = (f"{part}.{side}" for part in ("Shin", "Thigh"))
        basis = surface.basis(shin)
        inverse = basis.inverted()
        for index, (point, bind) in enumerate(zip(surface.points, surface.skin, strict=True)):
            if not any(joint in (shin, thigh) for joint, _ in bind):
                continue
            local = inverse @ point
            along = smoothstep((local.y + .035) / .062) * smoothstep((.108 - local.y) / .065)
            crease = smoothstep((-local.z - .010) / .033)
            local.z += .024 * along * crease
            surface.points[index] = basis @ local


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/bodyweight-split-squat.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    # Bind in the symmetric two-foot transition so the avatar can lead
    # with either leg with the same neutral garment fit.
    fit_time = 4.88
    rig = make_rig(lambda _: pose_at(fit_time), motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_sources"] = list(SOURCES)
    rig["coach"] = PHASES
    model_avatar(rig, hands=relaxed_hand, shoes=flat_articulated_footwear, extras=fit_knee_crease,
                 rounded_elbows=True, rounded_knees=True, ankle_cuffs=True, right_knee_trim="accent",
                 shoulder_smoothing=False, arm_blend=(.035, .235), hip_blend=(.005, .235),
                 knee_blend=(.095, .162), sleeve_trim={"R": "seam", "L": "seam"})
    markers = sorted((item["start"], key.replace("_", " ").title()) for key, item in PHASES.items())
    animate(rig, pose_at, clip="Bodyweight Split Squat · alternate lead legs", markers=markers, duration=DURATION)
    camera(FRONT_CAMERA, (0, 3.40, 1.43), (0, -.32, .85), 1.98)
    bpy.context.scene.camera = camera(SIDE_CAMERA, (3.40, -.42, 1.11), (0, -.33, .85), 1.98)
    camera(EXTRA_CAMERA, (2.50, 2.05, 1.48), (0, -.33, .85), 1.98)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
