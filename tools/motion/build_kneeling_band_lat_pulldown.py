#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author a tall-kneeling neutral-grip pulldown from a fixed high band anchor."""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Vector

from build_bird_dog import tucked_footwear
from build_pushup import RIGHT, ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig
from build_seated_cable_row import tube
from pushup_avatar import ARM, lit_color, model_avatar


MOTION_ID = "fitnesslog-kneeling-band-lat-pulldown"
FILENAME = "kneeling-band-lat-pulldown.glb"
DURATION = 6.0
UP = Vector((0, 0, 1))
ANCHOR_HEIGHT = 1.892
ANCHOR_DEPTH = .671
ANCHOR_SEPARATION = .024
KNEE_HEIGHT = .052
MAT_CLEARANCE = .00035
GRIP_Y = .059
GRIP_RADIUS = .013
HANDLE_TIE = Vector((0, .146, 0))
FORM_REFERENCE = "https://www.acefitness.org/resources/everyone/exercise-library/35/kneeling-lat-pulldown/"
BAND_REFERENCE = "https://www.nchpad.org/resources/strengthening-exercises-with-weights-and-elastic-resistance-bands/"
ROLLS = {f"{name}.{side}": pi for name in ("Shoe", "Toe contact") for side in "RL"}
PHASES = {
    "setup": {"start": 0.0, "cue": "Face a secure high anchor. Kneel tall and take one handle in each hand."},
    "pull": {"start": .60, "cue": "Pull both handles down in front of you. Let your elbows bend toward your sides."},
    "pause": {"start": 2.25, "cue": "Pause with the handles in front of your upper chest and your ribs over your hips."},
    "return": {"start": 3.05, "cue": "Let your elbows open slowly as the band draws your hands up."},
    "reset": {"start": 5.40, "cue": "Keep your knees planted and the band under light tension."},
}


def pull_at(seconds):
    pull, pause, release, reset = (PHASES[name]["start"] for name in ("pull", "pause", "return", "reset"))
    if seconds <= pull or seconds >= reset:
        return 0
    if seconds < pause:
        return blend_amount((seconds - pull) / (pause - pull))
    if seconds <= release:
        return 1
    return 1 - blend_amount((seconds - release) / (reset - release))


def anchor_point(sign):
    return Vector((sign * ANCHOR_SEPARATION, ANCHOR_DEPTH, ANCHOR_HEIGHT))


def pull_arm(chest, sign, pull):
    # Let the shoulder blades follow the overhead reach. Solve both arms
    # through their grip targets so the handles descend without first
    # swinging toward the anchor and slackening the band.
    shoulder = chest + Vector((sign * (.177 - .006 * pull), .019 - .018 * pull, .018 - .032 * pull))
    grip = Vector((sign * (.220 + .016 * pull), .30 + .049 * pull + .020 * sin(pi * pull), 1.565 - .651 * pull))
    upper, forearm = .309, .270
    reach = (grip - shoulder).length
    direction = (grip - shoulder) / reach
    projection = (upper**2 - (forearm + GRIP_Y)**2 + reach**2) / (2 * reach)
    pole = Vector((sign * .123, .13, -1))
    bend = (pole - direction * direction.dot(pole)).normalized()
    elbow = shoulder + direction * projection + bend * sqrt(upper**2 - projection**2)
    lower = (grip - elbow).normalized()
    wrist = elbow + lower * forearm
    return shoulder, elbow, wrist, wrist + lower * .105


def pose_at(seconds):
    pull = pull_at(seconds)
    knee_center = Vector((0, 0, KNEE_HEIGHT))
    pelvis = knee_center + UP * .395
    spine = Vector((0, -.021, 1)).normalized()
    chest = pelvis + spine * .54
    neck = chest + spine * .041
    head = neck + spine * .125
    bones = {
        "Pelvis": (pelvis, pelvis + spine * .17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + spine * .185, "Neck"),
    }
    for side, sign in (("R", 1), ("L", -1)):
        offset = RIGHT * (sign * .111)
        knee = knee_center + offset
        hip = pelvis + offset
        ankle = knee + Vector((0, -.998, .067)).normalized() * .365
        shoe_axis = Vector((0, -.901, -.434)).normalized()
        toe = ankle + shoe_axis * .124
        shoulder, elbow, wrist, fingertip = pull_arm(chest, sign, pull)
        anchor = anchor_point(sign)
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, fingertip, f"Forearm.{side}"),
            f"Anchor attachment.{side}": (anchor, anchor + UP * .056, None),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (toe, toe + Vector((0, -.060, 0)), f"Shoe.{side}"),
        })
    return bones


def closed_neutral_grip(surface, side, sleeve):
    hand = f"Palm.{side}"
    sign = 1 if side == "R" else -1
    basis = surface.basis(hand)
    binding = ((hand, 1),)
    # The palm approaches the outside of the shaft. Its rounded fingers
    # and opposing thumb curl around the same rigid shaft they grip.
    palm = [surface.ring(basis, *shape, "skin", binding, center_x=sign * offset)
            for shape, offset in (((.015, .023, .019), .000), ((.035, .023, .027), .011),
                                  ((.052, .017, .033), .027), ((.062, .013, .031), .032))]
    surface.patch(sleeve, palm[0])
    for first, last in zip(palm, palm[1:]):
        surface.bridge(first, last)
    surface.faces.append(tuple(palm[-1]))

    def wrap(center, width, start, end, depth):
        rings = []
        for step in range(19):
            fraction = step / 18
            angle = radians(start + (end - start) * fraction)
            taper = 1 - .55 * max(0, fraction * 4 - 3) ** 2
            ring = []
            for corner in range(8):
                direction = corner * pi / 4
                radius = GRIP_RADIUS + .0007 + depth * taper * (1 + sin(direction))
                point = (sign * radius * cos(angle), GRIP_Y + radius * sin(angle),
                         center + width * taper * cos(direction))
                ring.append(surface.point(basis, point, binding, lit_color("skin", angle + direction * .24)))
            rings.append(ring)
        for first, last in zip(rings, rings[1:]):
            surface.bridge(first, last)
        surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))

    for height, width, finish in ((-.026, .006, 204), (-.009, .008, 221), (.008, .008, 221), (.025, .007, 209)):
        wrap(height, width, -33, finish, .0074)
    wrap(.035, .009, -28, -186, .0085)


def add_handles_and_bands(surface):
    grip_tones = ("364840", "52695a", "728d77")
    frame_tones = ("536557", "708171", "93a893")
    band_tones = ("c86537", "de8146", "f0a36a", "f1ad75")
    for side, sign in (("R", 1), ("L", -1)):
        hand, anchor = f"Palm.{side}", f"Anchor attachment.{side}"
        basis = surface.basis(hand)
        upper, lower = (Vector((0, GRIP_Y, end * .057)) for end in (-1, 1))
        eye = Vector((0, .137, 0))
        tube(surface, (hand, hand), basis @ lower, basis @ upper, GRIP_RADIUS, grip_tones)
        for endpoint in (upper, lower):
            corner = Vector((0, .098, endpoint.z))
            tube(surface, (hand, hand), basis @ endpoint, basis @ corner, .0080, frame_tones)
            tube(surface, (hand, hand), basis @ corner, basis @ eye, .0075, frame_tones)
        tube(surface, (hand, hand), basis @ eye, basis @ HANDLE_TIE, .011, frame_tones)
        # The two actual elastic meshes stretch between the fixed anchor
        # clips and the moving eyes. There is no floating moving prop.
        tube(surface, (anchor, hand), anchor_point(sign), basis @ HANDLE_TIE, .0074, band_tones, sides=8)


def fit_kneeling_contacts(surface):
    for index, (point, bindings) in enumerate(zip(surface.points, surface.skin, strict=True)):
        shin = next((name for name, _ in bindings if name.startswith("Shin.")), None)
        if shin and -.109 < point.y < .073 and point.z < .031:
            point.z = MAT_CLEARANCE
            surface.skin[index] = ((shin, 1),)
        elif all(name.startswith("Toe contact.") for name, _ in bindings) and point.z < .002:
            point.z = MAT_CLEARANCE


def fit_surfaces(surface):
    fit_kneeling_contacts(surface)
    add_handles_and_bands(surface)


def add_fixed_equipment(material):
    frame = ("4b6560", "698581", "96ada5")
    rail = ("5a726c", "829994", "a5bdb1")
    clip = ("38534c", "658179", "aebfb4")
    pad = ("425953", "667c71", "8caa96")
    add_box_prop("Exercise mat", material, (((-.305, -.578, -.025), (.305, .263, 0), pad),))
    # Paired mount points on a fixed training frame. The band leaves the
    # exposed center receiver on the exerciser-facing side of the beam.
    add_box_prop("Overhead anchor fixture", material, (
        ((-.617, .700, 0), (-.558, .755, 1.949), frame),
        ((.558, .700, 0), (.617, .755, 1.949), frame),
        ((-.617, .700, 1.879), (.617, .755, 1.949), rail),
        ((-.055, ANCHOR_DEPTH, 1.874), (.055, .709, 1.918), clip),
        ((-.033, ANCHOR_DEPTH-.013, 1.875), (-.015, ANCHOR_DEPTH, 1.910), clip),
        ((.015, ANCHOR_DEPTH-.013, 1.875), (.033, ANCHOR_DEPTH, 1.910), clip),
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations" / FILENAME)
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bind_time = (PHASES["pull"]["start"] + PHASES["pause"]["start"]) / 2
    rig = make_rig(lambda _: pose_at(bind_time), motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_reference"] = FORM_REFERENCE
    rig["band_reference"] = BAND_REFERENCE
    rig["coach"] = PHASES
    avatar = model_avatar(rig, hands=closed_neutral_grip, shoes=tucked_footwear, extras=fit_surfaces,
                          connected_hands=True, rounded_elbows=True, rounded_knees=True, ankle_cuffs=True,
                          sleeve_trim={"R": "fabric", "L": "fabric"}, shoulder_smoothing=False,
                          shirt_options={"shoulder_starts": {"R": 17, "L": 8}},
                          arm_profile=((.036, .054, .052), (.074, .056, .055), *ARM[1:]))
    add_fixed_equipment(avatar.data.materials[0])
    animate(rig, pose_at, clip="Kneeling band lat pulldown · controlled return", duration=DURATION, rolls=ROLLS,
            markers=[(phase["start"], name.title()) for name, phase in PHASES.items()])
    camera("Front · centered", (0, 4.1, 1.0), (0, 0, 1.0), 2.15)
    bpy.context.scene.camera = camera("Side · right", (3.4, .124, 1.0), (0, .124, 1.0), 2.15)
    camera("Three-quarter · right", (1.59, 3.92, 1.46), (0, .20, .98), 2.22)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
