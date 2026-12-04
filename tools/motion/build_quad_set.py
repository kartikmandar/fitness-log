#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log supine right quad set."""

import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from build_glute_bridge import ROLLS, pose_at as resting_bridge
from build_pushup import (
    COLOR_LAYER, FPS, ROOT, add_box_prop, animate, blend_amount, camera, export_glb, make_rig, model_avatar,
    rgb, sagittal_knee,
)


MOTION_ID = "quad-set"
DURATION = 8.0
PHASES = {
    "setup": {"start": 0.0, "cue": "Put a small rolled towel under your right knee. Rest both feet on the mat."},
    "press": {"start": .45, "cue": "Tighten the front of your right thigh and press the back of your knee into the towel."},
    "hold": {"start": 1.40, "cue": "Keep the pressure steady, with your heel down and your hips still."},
    "release": {"start": 6.40, "cue": "Ease off gently and let the towel regain its shape."},
    "reset": {"start": 7.35, "cue": "Rest the right leg before the next hold."},
}


def pressure_at(seconds):
    press, hold, release, reset = (PHASES[name]["start"] for name in ("press", "hold", "release", "reset"))
    if seconds < press or seconds >= reset:
        return 0
    if seconds < hold:
        return blend_amount((seconds - press) / (hold - press))
    if seconds < release:
        return 1
    return 1 - blend_amount((seconds - release) / (reset - release))


def shoe_axes(angle_degrees):
    angle = radians(angle_degrees)
    return Vector((0, -sin(angle), cos(angle))), Vector((0, cos(angle), sin(angle)))


def pose_at(seconds):
    # Keep the trunk and the bent left leg in the shared supported floor pose.
    bones = resting_bridge(0)
    hip = bones["Thigh.R"][0]
    original_along, original_up = shoe_axes(18)
    ankle_offset = original_along * .081 + original_up * .097
    span = sqrt(.75825 ** 2 - (hip.z - ankle_offset.z) ** 2)
    heel = Vector((hip.x, hip.y - span - ankle_offset.y, 0))
    along, up = shoe_axes(18 + .47 * pressure_at(seconds))
    # A small ankle rock permits the near-straight knee to settle by a few mm
    # while the lowest rear sole vertex stays anchored and bone lengths hold.
    shoe = heel + along * .129 + up * .016
    ankle = shoe - along * .048 + up * .081
    knee = sagittal_knee(hip, ankle)
    bones.update({
        "Thigh.R": (hip, knee, "Pelvis"),
        "Shin.R": (knee, ankle, "Thigh.R"),
        "Shoe.R": (ankle, shoe + along * .113, "Shin.R"),
        "Toe contact.R": (shoe, shoe + along * .066, "Pelvis"),
    })
    return bones


def animate_shape(model, label, displacement):
    model.shape_key_add(name="Basis")
    shape = model.shape_key_add(name=label)
    for vertex in model.data.vertices:
        shape.data[vertex.index].co = vertex.co + displacement(vertex)
    scene = bpy.context.scene
    for frame in range(scene.frame_start, scene.frame_end + 1):
        shape.value = pressure_at((frame - 1) / FPS)
        shape.keyframe_insert(data_path="value", frame=frame)
    for curve in model.data.shape_keys.animation_data.action.fcurves:
        for point in curve.keyframe_points:
            point.interpolation = "LINEAR"


def animate_thigh(character, rig):
    right_thigh = "Thigh.R"
    group = character.vertex_groups[right_thigh].index
    inverse = rig.data.bones[right_thigh].matrix_local.inverted()
    front = -rig.data.bones[right_thigh].matrix_local.col[2].xyz

    def displacement(vertex):
        if not any(weight.group == group for weight in vertex.groups):
            return Vector((0, 0, 0))
        point = inverse @ vertex.co
        lengthwise = (point.y - .04) / .245
        if not 0 < lengthwise < 1:
            return Vector((0, 0, 0))
        # A small increase in the front-thigh contour makes the isometric
        # effort readable through clothing without changing limb length.
        forward_weight = min(1, max(0, -point.z / .083))
        return front * (.005 * sin(pi * lengthwise) * forward_weight ** 2)

    animate_shape(character, "Right thigh engages", displacement)


def add_towel(material):
    start = pose_at(0)
    hold = pose_at(PHASES["hold"]["start"])
    knee = start["Shin.R"][0]
    working_center = knee.y + .008
    roll_height = knee.z - .0465
    squash = knee.z - hold["Shin.R"][0].z
    width_radius = .049
    segments = 32
    colors = tuple(rgb(color) for color in ("935b34", "bc8540", "ddab61", "efd39b", "733f27"))
    vertices, faces, tones = [], [], []

    def face(indices, tone):
        faces.append(indices)
        tones.append(colors[tone])

    # Round off the end edges and use a broad base that reads as a cloth roll.
    rings = ((-.111, .88), (-.103, 1), (-.071, 1.018), (.071, 1.018), (.103, 1), (.111, .88))
    for x, scale in rings:
        for index in range(segments):
            angle = 2 * pi * index / segments
            thickness = (1 + sin(angle)) / 2
            vertices.append((knee.x + x, working_center + width_radius * scale * cos(angle),
                             roll_height * (thickness if scale >= 1 else .5 + (thickness - .5) * scale)))

    for ring in range(len(rings) - 1):
        for index in range(segments):
            after = (index + 1) % segments
            angle = 2 * pi * (index + .5) / segments
            tint = 1 if sin(angle) < -.25 else 3 if sin(angle) > .6 else 2
            if ring in (0, len(rings) - 2):
                tint -= 1
            face((ring * segments + index, ring * segments + after,
                  (ring + 1) * segments + after, (ring + 1) * segments + index), tint)

    for side, ring in ((-1, 0), (1, len(rings) - 1)):
        cap = len(vertices)
        vertices.append((knee.x + side * .111, working_center, roll_height / 2))
        for index in range(segments):
            edge = (ring * segments + index, ring * segments + (index + 1) % segments)
            face((cap, *edge) if side > 0 else (cap, *edge[::-1]), 2)
        strip = len(vertices)
        for index in range(65):
            t = index / 64
            angle = 3.8 * pi * t
            radius = .11 + .69 * t
            for r in (radius - .027, radius + .027):
                vertices.append((knee.x + side * .1116, working_center + width_radius * r * cos(angle),
                                 roll_height * (.5 + .5 * r * sin(angle))))
        for index in range(64):
            here = strip + index * 2
            panel = (here, here + 1, here + 3, here + 2)
            face(panel if side > 0 else panel[::-1], 4)

    mesh = bpy.data.meshes.new("Small rolled towel")
    mesh.from_pydata(vertices, [], faces)
    mesh.materials.append(material)
    layer = mesh.color_attributes.new(name=COLOR_LAYER, type="BYTE_COLOR", domain="CORNER")
    for polygon, tone in zip(mesh.polygons, tones, strict=True):
        for index in polygon.loop_indices:
            layer.data[index].color_srgb = tone
    mesh.color_attributes.active_color = layer
    towel = bpy.data.objects.new("Small rolled towel", mesh)
    bpy.context.collection.objects.link(towel)

    def compress(vertex):
        # Keep the underside planted and let the upper layers compress and spread.
        height_fraction = vertex.co.z / roll_height
        broaden = .085 * sin(pi * height_fraction) * (vertex.co.y - working_center)
        return Vector((0, broaden, -squash * height_fraction))

    animate_shape(towel, "Towel compression", compress)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{MOTION_ID}.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID, rolls=ROLLS)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["coach"] = PHASES
    model = model_avatar(rig, grounded_shoes=True)
    markers = [(phase["start"], name.title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Right quad hold · towel press", markers=markers, rolls=ROLLS, duration=DURATION)
    animate_thigh(model, rig)
    add_towel(model.data.materials[0])
    add_box_prop("Exercise mat", model.data.materials[0], (
        ((-.36, -1.04, -.014), (.36, .82, 0), ("86a69b", "9fb7ae", "d3e2d9")),
    ))
    bpy.context.scene.frame_set(1)
    front = camera("Front · overhead", (0, -.54, 3.10), (0, -.54, 0), 1.40)
    front.rotation_euler = (front.rotation_euler.to_quaternion() @ Quaternion((0, 0, 1), pi / 2)).to_euler()
    bpy.context.scene.camera = camera("Side · right", (3, -.54, .23), (0, -.54, .23), 1.40)
    camera("Three-quarter · right", (2.15, -.80, 1.70), (0, -.54, .20), 1.40)
    camera("Front · foot end", (0, -2.65, 1.96), (0, -.44, .085), 1.40)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve(), morph=True, animation_mode="SCENE")
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
