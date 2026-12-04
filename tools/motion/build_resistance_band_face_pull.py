#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log Resistance Band Face Pull."""

import argparse
from math import atan2, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_band_row import body_axis
from build_kneeling_band_lat_pulldown import GRIP_RADIUS, GRIP_Y, HANDLE_TIE, closed_neutral_grip
from build_pushup import RIGHT, ROOT, add_box_prop, animate, blend_amount, bone_frame, camera, export_glb, make_rig
from build_seated_cable_row import tube
from pushup_avatar import ARM, flat_standing_footwear, model_avatar

MOTION_ID = "oedb-1732"
STEM = "resistance-band-face-pull"
DURATION = 5.2
FRONT_CAMERA = "Front · hand paths"
SIDE_CAMERA = "Side · anchor and wrists"
EXTRA_CAMERA = "Three-quarter · both grips"
ANCHOR = "Face-height anchor fixture"
ANCHOR_DEPTH, ANCHOR_HEIGHT = 1.155, 1.595
UP = Vector((0, 0, 1))
PHASES = {
    "setup": {"start": 0.0, "cue": "Face a secure anchor at face height. Stand tall and reach both hands toward it."},
    "pull": {"start": .45, "cue": "Bend your elbows outward and draw your hands to either side of your face."},
    "hold": {"start": 2.10, "cue": "Pause with your shoulders relaxed and your shoulder blades drawn together."},
    "return": {"start": 2.60, "cue": "Let both elbows straighten slowly as your hands travel toward the anchor."},
    "reset": {"start": 4.65, "cue": "Finish tall with both feet planted and light tension on the band."},
}
FORM_SOURCES = (
    "https://www.nsca.com/contentassets/b65087f4bf1a4ae4b3178735dfc0ad56/coach-6.4.1-strength-training-practices-for-rowing-part-1-reducing-injuries.pdf#page=7",
    "https://www.hevyapp.com/shoulder-workout/",
)


def pull_at(seconds):
    start, hold, release, reset = (PHASES[key]["start"] for key in ("pull", "hold", "return", "reset"))
    if seconds <= start or seconds >= reset:
        return 0
    if seconds < hold:
        return blend_amount((seconds - start) / (hold - start))
    if seconds < release:
        return 1
    return 1 - blend_amount((seconds - release) / (reset - release))


def anchor_point(sign):
    return Vector((sign * .027, ANCHOR_DEPTH, ANCHOR_HEIGHT))


def pull_arm(chest, sign, pull):
    shoulder = chest + Vector((sign * (.181 - .004 * pull), .026 - .041 * pull, .022 - .004 * pull))
    grip = Vector((sign * (.195 + .153 * pull), .648 - .409 * pull, 1.544 + .058 * pull))
    displacement = grip - shoulder
    reach = displacement.length
    direction = displacement.normalized()
    upper, forearm = .309, .270
    extension = forearm + GRIP_Y
    projection = (upper ** 2 - extension ** 2 + reach ** 2) / (2 * reach)
    pole = Vector((sign * .92, .025, -.18 + .235 * pull))
    bend = (pole - direction * direction.dot(pole)).normalized()
    elbow = shoulder + direction * projection + bend * sqrt(upper ** 2 - projection ** 2)
    lower = (grip - elbow).normalized()
    wrist = elbow + lower * forearm
    return shoulder, elbow, wrist, wrist + lower * .105


def pose_at(seconds):
    pull = pull_at(seconds)
    ankle_center = Vector((0, 0, .107))
    knee_center = ankle_center + body_axis(3.2) * .365
    pelvis = knee_center + body_axis(-3.1) * .395
    spine = body_axis(.65)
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
        offset = RIGHT * (sign * .112)
        ankle, knee, hip = (point + offset for point in (ankle_center, knee_center, pelvis))
        sole = offset + Vector((0, .048, .026))
        toe = sole + Vector((0, .121, .008))
        shoulder, elbow, wrist, palm = pull_arm(chest, sign, pull)
        anchor = anchor_point(sign)
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Anchor attachment.{side}": (anchor, anchor + UP * .056, None),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (sole, sole + Vector((0, .066, 0)), None),
        })
    return bones


def palm_rolls(bones):
    # Keep the handles in the neutral, thumbs-up direction as the forearms turn.
    rolls = {}
    for side in "RL":
        name = f"Palm.{side}"
        wrist, palm, _ = bones[name]
        frame = bone_frame(wrist, palm)
        across, along, up = (frame.col[index].xyz for index in range(3))
        vertical = (UP - along * UP.dot(along)).normalized()
        rolls[name] = atan2(-vertical.dot(across), vertical.dot(up))
    return rolls


def add_face_pull_bands(surface):
    grip_tones = ("364840", "52695a", "728d77")
    frame_tones = ("536557", "708171", "93a893")
    band_tones = ("7b2aa6", "ad49d8", "d76ffa", "b854e4")
    for side, sign in (("R", 1), ("L", -1)):
        hand, anchor = f"Palm.{side}", f"Anchor attachment.{side}"
        basis = surface.basis(hand)
        lower, upper = [Vector((0, GRIP_Y, edge * .057)) for edge in (-1, 1)]
        eye = Vector((0, .137, 0))
        tube(surface, (hand, hand), basis @ lower, basis @ upper, GRIP_RADIUS, grip_tones)
        for endpoint in (lower, upper):
            corner = Vector((0, .098, endpoint.z))
            tube(surface, (hand, hand), basis @ endpoint, basis @ corner, .008, frame_tones)
            tube(surface, (hand, hand), basis @ corner, basis @ eye, .0075, frame_tones)
        tube(surface, (hand, hand), basis @ eye, basis @ HANDLE_TIE, .011, frame_tones)
        tube(surface, (anchor, hand), anchor_point(sign), basis @ HANDLE_TIE, .0074, band_tones, sides=8)


def add_fixture(material):
    steel = ("4b6560", "698581", "96ada5")
    bracket = ("5a726c", "829994", "a5bdb1")
    mount = ("38534c", "658179", "aebfb4")
    add_box_prop(ANCHOR, material, (
        ((.315, 1.220, 0), (.646, 1.535, .032), steel),
        ((.465, 1.290, .032), (.535, 1.355, 1.907), steel),
        ((-.035, 1.292, 1.833), (.535, 1.353, 1.907), bracket),
        ((-.032, 1.285, 1.566), (.032, 1.353, 1.907), bracket),
        ((-.044, 1.182, 1.565), (.044, 1.295, 1.622), mount),
        ((-.039, ANCHOR_DEPTH, 1.582), (-.015, 1.187, 1.607), mount),
        ((.015, ANCHOR_DEPTH, 1.582), (.039, 1.187, 1.607), mount),
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations" / f"{STEM}.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bind_time = (PHASES["pull"]["start"] + PHASES["hold"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(bind_time), motion_id=MOTION_ID, rolls=palm_rolls)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_sources"] = list(FORM_SOURCES)
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=closed_neutral_grip, shoes=flat_standing_footwear, extras=add_face_pull_bands,
                          connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                          sleeve_trim={"R": "fabric", "L": "fabric"}, shoulder_smoothing=False,
                          arm_profile=((.030, .055, .052), *ARM), arm_blend=(.035, .235))
    add_fixture(avatar.data.materials[0])
    animate(rig, pose_at, clip="Resistance Band Face Pull · both arms",
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()],
            rolls=palm_rolls, duration=DURATION)
    # Offset the front camera so the anchor receiver clears both hand paths.
    camera(FRONT_CAMERA, (-1.99, 3.78, 1.43), (0, .58, .96), 2.12)
    bpy.context.scene.camera = camera(SIDE_CAMERA, (3.90, .98, 1.20), (0, .61, .90), 2.12)
    camera(EXTRA_CAMERA, (-3.18, 2.77, 1.52), (0, .57, .93), 2.12)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
