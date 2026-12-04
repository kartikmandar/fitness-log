#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log standing shoulder blade set."""

import argparse
from math import cos, exp, pi, sin
from pathlib import Path

import bpy
from mathutils import Vector

from build_pushup import (
    FPS, ROOT, TORSO_PROFILE, animate, blend_amount, camera, export_glb, make_rig, relaxed_hand, rgb,
)
from build_shoulder_press import pose_at as standing_setup
from pushup_avatar import ARM, flat_standing_footwear, lit_color, model_avatar, smoothstep, weights


MOTION_ID = "shoulder-blade-set"
DURATION = 8.0
ROLLS = {"Palm.R": -pi / 2, "Palm.L": pi / 2}
PHASES = {
    "setup": {"start": 0.0, "cue": "Stand tall with your arms hanging loosely by your sides."},
    "draw": {"start": .45, "cue": "Gently draw both shoulder blades toward each other and slightly down."},
    "hold": {"start": 1.35, "cue": "Hold gently for five seconds. Keep your neck and elbows relaxed."},
    "release": {"start": 6.35, "cue": "Slowly let your shoulder blades return to their resting position."},
    "reset": {"start": 7.35, "cue": "Let both arms hang loosely before repeating."},
}


def retraction_at(seconds):
    draw, hold, release, reset = (PHASES[name]["start"] for name in ("draw", "hold", "release", "reset"))
    if seconds < draw or seconds >= reset:
        return 0
    if seconds < hold:
        return blend_amount((seconds - draw) / (hold - draw))
    if seconds <= release:
        return 1
    return 1 - blend_amount((seconds - release) / (reset - release))


def pose_at(seconds):
    bones = standing_setup(0)
    chest = bones["Spine"][1]
    draw = retraction_at(seconds)
    for side, sign in (("R", 1), ("L", -1)):
        # The shoulder girdle carries the pendant arm. There is no elbow flexion
        # or deliberate upper-arm swing relative to its shoulder.
        shoulder = chest + Vector((sign * (.184 - .014 * draw), -.022 * draw, -.005 * draw))
        elbow = shoulder + .309 * Vector((sign * .117, .018, -1)).normalized()
        wrist = elbow + .270 * Vector((sign * .026, .112, -1)).normalized()
        fingers = wrist + .106 * Vector((-sign * .022, .145, -1)).normalized()
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, fingers, f"Forearm.{side}"),
        })
    return bones


def blade_profile(x, axial):
    # A shallow contour under the shirt centers on the scapular region and
    # tapers smoothly toward the waist, neck and lateral upper arm.
    center = .092 + .14 * (axial - .42)
    return exp(-((abs(x) - center) / .044) ** 2 - ((axial - .442) / .096) ** 2)


def scapular_torso(surface, profile, *, opening_rows=(.452, .537)):
    # Concentrate geometry on the rear panel without changing the 16-point
    # openings for the two sleeves. The torso panel and sleeves share edges.
    sectors = 120
    front_and_sides = range(0, sectors, 6)
    rear_panel = range(12, 49)
    columns = sorted(set(front_and_sides).union(rear_panel))
    rows = sorted({level for level, _, _ in profile} | {
        .285, .31, .35, .37, .393, .412, .452, .471, .490, .510, .524, .537, .551, .58,
    })
    openings = {"R": (columns.index(114), columns.index(12) + len(columns)),
                "L": (columns.index(48), columns.index(66))}
    first_row, last_row = (rows.index(level) for level in opening_rows)
    omitted = {column % len(columns) for start, end in openings.values() for column in range(start, end)}
    basis = surface.basis("Spine")
    rings = []
    seam = tuple(rgb(tone) for tone in ("427f89", "54949a", "66a9a7", "75b4b1"))
    for level in rows:
        low, high = next(pair for pair in zip(profile, profile[1:]) if pair[0][0] <= level <= pair[1][0])
        fraction = (level - low[0]) / (high[0] - low[0])
        width, depth = (start + (finish - start) * fraction for start, finish in zip(low[1:], high[1:]))
        bind = weights("Pelvis", "Spine", smoothstep((level + .04) / .20))
        underarm = smoothstep((level - .245) / .11) * smoothstep((.565 - level) / .08)
        ring = []
        for column in columns:
            angle = 2 * pi * column / sectors
            across, rear = cos(angle), sin(angle)
            flank = smoothstep((abs(across) - .59) / .38)
            x = width * across * (1 - .25 * underarm * flank)
            contour = .007 * blade_profile(x, level) * max(0, rear) ** 2
            color = lit_color("fabric" if level >= .072 else "seam", angle)
            seam_position = .48 + .69 * (level - .43)
            if .350 < level < .545 and rear > 0:
                panel = smoothstep((.095 - abs(abs(across) - seam_position)) / .071)
                panel *= smoothstep((level - .350) / .036) * smoothstep((.545 - level) / .031)
                brightness = rear * .81 + across * .35
                mark = seam[sum(brightness > threshold for threshold in (-.37, .16, .62))]
                color = tuple(base + panel * (stripe - base) for base, stripe in zip(color, mark, strict=True))
            ring.append(surface.point(basis, (x, level, depth * rear + contour), bind, color))
        rings.append(ring)

    for row, (lower, upper) in enumerate(zip(rings, rings[1:])):
        surface.bridge(lower, upper, skip=omitted if first_row <= row < last_row else ())
    surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))
    surface.loft("Spine", ((.585, .080, .067), (.606, .061, .053), (.621, .048, .045)), "seam", sides=20)

    def opening(start, end):
        count = len(columns)
        return (
            [rings[first_row][column % count] for column in range(start, end)]
            + [rings[row][end % count] for row in range(first_row, last_row)]
            + [rings[last_row][column % count] for column in range(end, start, -1)]
            + [rings[row][start % count] for row in range(last_row, first_row, -1)]
        )

    return {side: opening(*limits) for side, limits in openings.items()}


def animate_upper_back(model, rig):
    model.shape_key_add(name="Basis")
    shape = model.shape_key_add(name="Bilateral scapular retraction")
    spine = rig.data.bones["Spine"].matrix_local
    inverse = spine.inverted()
    group = model.vertex_groups["Spine"].index
    for vertex in model.data.vertices:
        if len(vertex.groups) != 1 or vertex.groups[0].group != group:
            continue
        x, axial, posterior = inverse @ vertex.co
        if not .295 < axial < .570 or posterior < .040 or abs(x) < .024:
            continue
        # Fade out before the midline, front panel, collar, and waist.
        flank = blend_amount(min(1, (abs(x) - .024) / .028))
        back = blend_amount(min(1, (posterior - .040) / .038))
        edge = blend_amount(min(1, (axial - .295) / .061, (.570 - axial) / .040))
        weight = blade_profile(x, axial) * flank * back * edge
        medial = -.017 if x > 0 else .017
        delta = spine.to_3x3() @ Vector((medial * weight, -.007 * weight, .009 * weight))
        shape.data[vertex.index].co = vertex.co + delta
    scene = bpy.context.scene
    for frame in range(scene.frame_start, scene.frame_end + 1):
        shape.value = retraction_at((frame - 1) / FPS)
        shape.keyframe_insert(data_path="value", frame=frame)
    for curve in model.data.shape_keys.animation_data.action.fcurves:
        for point in curve.keyframe_points:
            point.interpolation = "LINEAR"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{MOTION_ID}.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    model = model_avatar(rig, hands=relaxed_hand, shoes=flat_standing_footwear, shirt_profile=TORSO_PROFILE,
                         shirt_builder=scapular_torso, sleeve_trim={"R": "fabric", "L": "fabric"},
                         arm_profile=((.036, .050, .050), (.065, .053, .051), (.090, .054, .052), *ARM[3:]),
                         rounded_elbows=True, rounded_knees=True, ankle_cuffs=True)
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Shoulder blade set · controlled retraction", markers=markers,
            rolls=ROLLS, duration=DURATION)
    animate_upper_back(model, rig)
    bpy.context.scene.frame_set(1)
    camera("Rear · upper back", (0, -3.2, 1.37), (0, 0, 1.37), 1.00)
    bpy.context.scene.camera = camera("Side · right", (3, 0, 1.37), (0, 0, 1.37), 1.00)
    camera("Three-quarter · rear", (2.12, -2.35, 1.48), (0, 0, 1.37), 1.00)
    camera("Front · upper chest", (0, 3.2, 1.37), (0, 0, 1.37), 1.00)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve(), morph=True, animation_mode="SCENE")
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
