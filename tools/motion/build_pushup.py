#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log push-up animation prototype."""

from __future__ import annotations

import argparse
from collections import defaultdict
from math import asin, cos, hypot, pi, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

FPS = 30
CLIP = "Push-up · controlled tempo"
PHASES = {
    "setup": {"start": 0.0, "cue": "Plant both palms near shoulder width and set your toes on the floor."},
    "lower": {"start": 0.4, "cue": "Lower slowly with your elbows angled back."},
    "bottom": {"start": 1.9, "cue": "Pause briefly at your controlled depth."},
    "press": {"start": 2.3, "cue": "Press through both palms to lift your shoulders and hips together."},
    "reset": {"start": 3.6, "cue": "Return to the top with your body in one line."},
}
RIG = "Fitness Log prototype rig"
COLOR_LAYER = "Cel colors"
ROOT = Path(__file__).resolve().parents[2]
RIGHT = Vector((1, 0, 0))
COLOR_SCHEMES = {
    "fabric": ("173347", "245166", "397588", "60a5a6"),
    "trousers": ("141f31", "242f46", "374662", "516681"),
    "seam": ("233149", "3e536b", "5a798e", "81a0a9"),
    "skin": ("985d53", "be7c69", "db9980", "efa98a"),
    "hair": ("172334", "233449", "34475e", "516582"),
    "ink": ("182230", "213448", "2b4052", "3a5164"),
    "accent": ("9a434a", "bd5458", "e46d63", "ff9a79"),
    "sole": ("718292", "97a8af", "c0cdca", "e2e8de"),
    "white": ("8b6f71", "b99790", "e1bdae", "f7e1d3"),
}
VERTICES_PER_RING = 16
PELVIS_PROFILE = ((-.12,.12,.07),(-.08,.146,.094),(-.015,.15,.105),(.07,.14,.101),(.10,.126,.091))
TORSO_PROFILE = ((-.04,.126,.091),(.015,.135,.093),(.10,.123,.090),(.21,.132,.096),
                 (.33,.158,.104),(.43,.177,.109),(.51,.177,.100),(.562,.145,.082),
                 (.598,.075,.061),(.615,.049,.043))
THIGH_PROFILE = ((-.042,.065,.080),(.015,.082,.083),(.08,.083,.086),(.17,.074,.073),
                 (.245,.059,.059),(.324,.048,.049),(.409,.045,.044))


def blend_amount(t):
    return t * t * t * (10 + t * (-15 + 6 * t))


def repetition_progress(seconds):
    if seconds < 0.4 or seconds >= 3.6:
        return 0
    if seconds < 1.9:
        return blend_amount((seconds - 0.4) / 1.5)
    if seconds < 2.3:
        return 1
    return 1 - blend_amount((seconds - 2.3) / 1.3)


def elbow_at(shoulder, wrist, side):
    difference = wrist - shoulder
    direction = difference.normalized()
    distance = difference.length
    upper, forearm = 0.309, 0.27
    assert abs(upper - forearm) < distance < upper + forearm
    reach = (upper * upper - forearm * forearm + distance * distance) / (2 * distance)
    elbow_hint = Vector((side * 0.58, -0.81, 0))
    bend = (elbow_hint - direction * direction.dot(elbow_hint)).normalized()
    return shoulder + direction * reach + bend * sqrt(upper * upper - reach * reach)


def sagittal_knee(hip, ankle, *, bend=1):
    # Intersect two circles to retain the thigh and shin lengths as foot and hip move.
    direction = ankle - hip
    distance = hypot(direction.y, direction.z)
    path = direction / distance
    thigh, shin = .395, .365
    along = (thigh ** 2 - shin ** 2 + distance ** 2) / (2 * distance)
    above = Vector((0, path.z * bend, -path.y * bend))
    return hip + path * along + above * sqrt(thigh ** 2 - along ** 2)


def pose_at(seconds):
    drop = repetition_progress(seconds)
    # The shoe rocks about a stationary toe contact as weight shifts forward.
    toe_center = Vector((0, 0.072, 0.031))
    foot_angle = 0.80 - 1.15 * drop
    ankle_center = toe_center + Vector((0, -0.149 * sin(foot_angle), 0.149 * cos(foot_angle)))
    length = 1.31
    pitch = asin((0.618 + (0.354 - 0.618) * drop - ankle_center.z) / length)
    axis = Vector((0, cos(pitch), sin(pitch)))
    pelvis = ankle_center + axis * 0.76
    chest = ankle_center + axis * length
    neck = chest + axis * 0.085
    head = neck + axis * 0.125
    bones = {
        "Pelvis": (pelvis, pelvis + axis * 0.17, None),
        "Spine": (pelvis, chest, "Pelvis"),
        "Neck": (neck, head, "Spine"),
        "Head": (head, head + axis * 0.185, "Neck")
    }
    for side, sign in (("R", 1), ("L", -1)):
        shoulder = chest + RIGHT * (sign * 0.176)
        wrist = Vector((sign * 0.229, 1.204, 0.049))
        elbow = elbow_at(shoulder, wrist, sign)
        palm = Vector((sign * 0.240, 1.294, 0.021))
        hip = pelvis + RIGHT * (sign * 0.093)
        knee = ankle_center + axis * 0.365 + RIGHT * (sign * 0.088)
        ankle = ankle_center + RIGHT * (sign * 0.079)
        toe = toe_center + RIGHT * (sign * 0.079)
        bones.update({
            f"Upper arm.{side}": (shoulder, elbow, "Spine"),
            f"Forearm.{side}": (elbow, wrist, f"Upper arm.{side}"),
            f"Palm.{side}": (wrist, palm, f"Forearm.{side}"),
            f"Thigh.{side}": (hip, knee, "Pelvis"),
            f"Shin.{side}": (knee, ankle, f"Thigh.{side}"),
            f"Shoe.{side}": (ankle, toe, f"Shin.{side}"),
            f"Toe contact.{side}": (toe, toe + Vector((0, 0.066, 0)), "Pelvis")
        })
    return bones


def bone_frame(head, tail, roll=0):
    forward = (tail - head).normalized()
    across = (RIGHT - forward * forward.dot(RIGHT)).normalized()
    up = across.cross(forward).normalized()
    if roll:
        across, up = across * cos(roll) + up * sin(roll), up * cos(roll) - across * sin(roll)
    transform = Matrix((across, forward, up)).transposed().to_4x4()
    transform.translation = head
    return transform


def make_rig(pose=pose_at, *, motion_id="floor-push-up", rolls=None):
    rolls = rolls or {}
    armature = bpy.data.armatures.new(RIG)
    rig = bpy.data.objects.new(RIG, armature)
    bpy.context.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bind = pose(0)
    bind_rolls = rolls(bind) if callable(rolls) else rolls
    for name, (head, tail, parent) in bind.items():
        bone = armature.edit_bones.new(name)
        bone.head, bone.tail = head, tail
        bone.align_roll(bone_frame(head, tail, bind_rolls.get(name, 0)).col[2].xyz)
        if parent:
            bone.parent = armature.edit_bones[parent]
    bpy.ops.object.mode_set(mode="OBJECT")
    rig.show_in_front = True
    rig["motion_id"] = motion_id
    rig["asset_status"] = "prototype"
    rig["coordinate_note"] = "1 Blender unit = 1 meter"
    return rig


def rgb(hex_color):
    return tuple(int(hex_color[index:index + 2], 16) / 255 for index in (0, 2, 4)) + (1.0,)


def cel_material():
    material = bpy.data.materials.new("Training kit · baked cel palette")
    material.use_nodes = True
    nodes = material.node_tree.nodes
    nodes.clear()
    vertex = nodes.new("ShaderNodeVertexColor")
    vertex.layer_name = COLOR_LAYER
    emission = nodes.new("ShaderNodeEmission")
    ray = nodes.new("ShaderNodeLightPath")
    mix = nodes.new("ShaderNodeMixShader")
    output = nodes.new("ShaderNodeOutputMaterial")
    links = material.node_tree.links
    links.new(vertex.outputs["Color"], emission.inputs["Color"])
    links.new(ray.outputs["Is Camera Ray"], mix.inputs[0])
    links.new(emission.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], output.inputs["Surface"])
    return material


class Character:
    def __init__(self, rig):
        self.rig = rig
        self.vertices = []
        self.faces = []
        self.tones = []
        self.groups = defaultdict(list)

    def loft(self, bone_name, profiles, palette, *, center_x=0, center_z=0, sides=VERTICES_PER_RING, bind_ring=None):
        """Create a closed tapered surface with hard baked lighting bands."""
        matrix = self.rig.data.bones[bone_name].matrix_local
        section_starts = []
        colors = [rgb(tone) for tone in COLOR_SCHEMES[palette]]
        for axial, width, thickness in profiles:
            joint = bind_ring(axial) if bind_ring else bone_name
            section_starts.append(len(self.vertices))
            for side in range(sides):
                angle = 2 * pi * side / sides
                self.add_vertex(
                    joint, matrix, (center_x + width * cos(angle), axial, center_z + thickness * sin(angle))
                )

        for lower, upper in zip(section_starts, section_starts[1:]):
            for side in range(sides):
                ahead = (side + 1) % sides
                angle = 2 * pi * (side + 0.5) / sides
                brightness = sin(angle) * 0.81 + cos(angle) * 0.35
                level = sum(brightness > threshold for threshold in (-0.37, 0.16, 0.62))
                self.add_face((lower + side, upper + side, upper + ahead, lower + ahead), colors[level])

        for index, direction, color in ((0, 1, colors[1]), (-1, -1, colors[2])):
            ring = section_starts[index]
            axial = profiles[index][0]
            joint = bind_ring(axial) if bind_ring else bone_name
            cap = self.add_vertex(joint, matrix, (center_x, axial, center_z))
            for side in range(sides):
                next_side = (side + direction) % sides
                self.add_face((cap, ring + side, ring + next_side), color)

    def add_vertex(self, bone, matrix, local):
        index = len(self.vertices)
        self.vertices.append(matrix @ Vector(local))
        self.groups[bone].append(index)
        return index

    def add_face(self, vertices, color):
        self.faces.append(vertices)
        self.tones.append(color)

    def oval(self, bone, center, radii, palette, *, sides=12):
        x, y, z = center
        lateral, length, depth = radii
        shape = [(-0.96, 0.28), (-0.70, 0.69), (-0.33, 0.94), (0, 1),
                 (0.42, 0.91), (0.78, 0.63), (0.97, 0.23)]
        self.loft(bone, [(y + length * offset, lateral * factor, depth * factor) for offset, factor in shape],
                  palette, center_x=x, center_z=z, sides=sides)

    def create_object(self):
        mesh = bpy.data.meshes.new("Tapered original character")
        mesh.from_pydata(self.vertices, [], self.faces)
        mesh.update()
        mesh.materials.append(cel_material())
        tone_layer = mesh.color_attributes.new(name=COLOR_LAYER, type="BYTE_COLOR", domain="CORNER")
        for polygon, color in zip(mesh.polygons, self.tones, strict=True):
            for index in polygon.loop_indices:
                tone_layer.data[index].color_srgb = color
        mesh.color_attributes.active_color = tone_layer
        model = bpy.data.objects.new("Training avatar", mesh)
        bpy.context.collection.objects.link(model)
        binding = model.modifiers.new("Fitness rig", "ARMATURE")
        binding.object = self.rig
        for bone_name, indices in self.groups.items():
            group = model.vertex_groups.new(name=bone_name)
            group.add(indices, 1.0, "REPLACE")
        return model


def standing_footwear(model, side):
    contact = f"Toe contact.{side}"
    model.loft(contact, [(-.129,.034,.016),(-.097,.045,.026),(.03,.052,.026),
                         (.103,.049,.026),(.141,.026,.015)], "sole")
    model.loft(contact, [(-.119,.032,.019),(-.092,.043,.045),(-.048,.047,.061),
                         (.008,.049,.051),(.057,.048,.035),(.112,.044,.024),
                         (.139,.024,.018)], "hair", center_z=.036)
    model.loft(contact, [(-.041,.048,.025),(-.021,.050,.023),(-.003,.049,.020)], "seam",
               center_z=.073)


def articulated_footwear(model, side):
    ankle, forefoot = f"Shoe.{side}", f"Toe contact.{side}"
    # Rings behind the ball move with the rear shoe. The forefoot rings stay
    # flat and overlap the rear section, like a shoe bending at the ball.
    model.loft(ankle, [(-.081,.034,.016),(-.049,.045,.026),(.078,.052,.026),(.113,.050,.026)],
               "sole", center_z=-.081)
    model.loft(ankle, [(-.071,.032,.019),(-.044,.043,.045),(0,.047,.061),(.056,.049,.051),
                       (.105,.048,.035),(.113,.046,.026)], "hair", center_z=-.045)
    model.loft(ankle, [(.007,.048,.025),(.027,.050,.023),(.045,.049,.020)], "seam", center_z=-.008)
    model.loft(forefoot, [(.055,.050,.026),(.065,.050,.026),(.103,.049,.026),(.141,.026,.015)], "sole")
    model.loft(forefoot, [(.057,.048,.035),(.089,.046,.028),(.112,.044,.024),(.139,.024,.018)],
               "hair", center_z=.036)


def add_box_prop(name, material, boxes):
    # The counter and chair are static world-space meshes made from closed boxes.
    face_rings = ((0,3,2,1), (4,5,6,7), (0,1,5,4), (1,2,6,5), (2,3,7,6), (3,0,4,7))
    vertices, faces, colors = [], [], []
    for (left, near, bottom), (right, far, top), tones in boxes:
        first = len(vertices)
        vertices.extend((x, y, z) for z in (bottom, top)
                        for x, y in ((left, near), (right, near), (right, far), (left, far)))
        faces.extend(tuple(first + index for index in ring) for ring in face_rings)
        colors.extend(rgb(tones[index]) for index in (0, 2, 1, 0, 1, 0))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.materials.append(material)
    layer = mesh.color_attributes.new(name=COLOR_LAYER, type="BYTE_COLOR", domain="CORNER")
    for color, polygon in zip(colors, mesh.polygons, strict=True):
        for loop_index in polygon.loop_indices:
            layer.data[loop_index].color_srgb = color
    mesh.color_attributes.active_color = layer
    bpy.context.collection.objects.link(bpy.data.objects.new(name, mesh))


def relaxed_hand(model, side):
    model.loft(f"Palm.{side}", [(-.024,.023,.020),(.02,.034,.018),(.055,.041,.016),
                               (.092,.038,.015),(.121,.026,.012),(.136,.008,.007)], "skin")
    sign = 1 if side == "R" else -1
    model.oval(f"Palm.{side}", (-sign*.032,.054,-.002), (.016,.039,.013), "skin", sides=10)


def standard_torso(model):
    model.loft("Spine", TORSO_PROFILE, "fabric")
    model.loft("Spine", [(.007,.134,.093),(.025,.134,.095),(.043,.131,.094)], "seam")
    model.loft("Spine", [(.585,.080,.067),(.606,.061,.053),(.621,.048,.045)], "accent")


def model_avatar(rig, *, grounded_shoes=False, footwear=None, hands=relaxed_hand, torso=standard_torso, extras=None):
    model = Character(rig)
    model.loft("Pelvis", PELVIS_PROFILE, "trousers")
    torso(model)
    model.loft("Neck", [(-.03,.047,.046),(.02,.047,.049),(.074,.042,.044),(.139,.041,.045)], "skin")
    model.loft("Head", [(-.03,.034,.048),(-.005,.047,.060),(.03,.065,.069),(.068,.074,.076),
                        (.108,.074,.074),(.152,.065,.070),(.178,.038,.043)], "skin")
    model.oval("Head", (0, .089, .041), (.079,.109,.067), "hair")
    model.oval("Head", (-.044,.138,-.008), (.037,.058,.040), "hair", sides=8)
    model.oval("Head", (.045,.156,.020), (.032,.054,.047), "hair", sides=8)
    model.oval("Head", (0,.067,-.076), (.015,.026,.015), "skin", sides=8)
    for sign in (-1, 1):
        model.oval("Head", (sign*.067,.039,-.012), (.021,.032,.025), "skin", sides=8)
        model.oval("Head", (sign*.032,.084,-.070), (.024,.007,.012), "white", sides=8)
        model.oval("Head", (sign*.032,.083,-.081), (.007,.008,.004), "ink", sides=8)
        model.oval("Head", (sign*.032,.103,-.071), (.026,.004,.007), "hair", sides=8)
    model.oval("Head", (0,.040,-.068), (.021,.005,.006), "ink", sides=8)

    for side in ("R", "L"):
        stripes = "accent" if side == "R" else "seam"
        model.loft(f"Upper arm.{side}", [(-.040,.054,.057),(.015,.068,.064),(.085,.061,.058),(.108,.058,.057)], "fabric")
        model.loft(f"Upper arm.{side}", [(.093,.061,.060),(.111,.060,.058),(.124,.056,.055)], stripes)
        model.loft(f"Upper arm.{side}", [(.112,.051,.052),(.15,.052,.049),(.215,.045,.040),
                                        (.281,.035,.034),(.321,.031,.033)], "skin")
        model.loft(f"Forearm.{side}", [(-.030,.029,.031),(.02,.037,.036),(.07,.039,.037),(.12,.033,.031),
                                      (.200,.025,.025),(.275,.023,.022)], "skin")
        hands(model, side)
        model.loft(f"Thigh.{side}", THIGH_PROFILE, "trousers")
        model.loft(f"Thigh.{side}", [(.102,.080,.081),(.127,.079,.077),(.166,.075,.075)], stripes,
                   center_z=0.005)
        model.loft(f"Shin.{side}", [(-.037,.044,.045),(.032,.050,.050),(.093,.051,.052),(.151,.047,.045),
                                   (.220,.038,.031),(.307,.031,.029),(.374,.029,.029)], "trousers")
        if footwear:
            footwear(model, side)
        elif grounded_shoes:
            standing_footwear(model, side)
        else:
            model.loft(f"Shoe.{side}", [(-.059,.028,.029),(-.026,.039,.046),(.035,.045,.050),(.078,.045,.046),
                                        (.103,.042,.039),(.111,.034,.032)], "hair")
            model.loft(f"Toe contact.{side}", [(-.051,.032,.019),(-.026,.043,.028),(.009,.044,.030),
                                                (.039,.038,.026),(.058,.024,.016)], "sole")
    if extras:
        extras(model)
    return model.create_object()


def animate(rig, pose=pose_at, *, clip=CLIP, markers=None, rolls=None, duration=4.0, fps=FPS):
    rolls = rolls or {}
    scene = bpy.context.scene
    scene.render.fps = fps
    scene.frame_start = 1
    scene.frame_end = round(duration * fps) + 1
    rest = {bone.name: bone.matrix_local.copy() for bone in rig.data.bones}
    for number in range(1, scene.frame_end + 1):
        current = pose((number - 1) / fps)
        current_rolls = rolls(current) if callable(rolls) else rolls
        goals = {name: bone_frame(head, tail, current_rolls.get(name, 0)) for name, (head, tail, _) in current.items()}
        for name, (_, _, parent) in current.items():
            bone = rig.pose.bones[name]
            bone.rotation_mode = "QUATERNION"
            parent_matrices = (
                {"parent_matrix": goals[parent], "parent_matrix_local": rest[parent]} if parent else {}
            )
            bone.matrix_basis = bone.bone.convert_local_to_pose(
                goals[name], rest[name], invert=True, **parent_matrices
            )
            bone.keyframe_insert(data_path="location", frame=number, group=name)
            bone.keyframe_insert(data_path="rotation_quaternion", frame=number, group=name)
    action = rig.animation_data.action
    action.name = clip
    for curve in action.fcurves:
        for point in curve.keyframe_points:
            point.interpolation = "LINEAR"
    scene.frame_set(1)
    if markers is None:
        markers = [(0, "Setup"), (0.4, "Lower"), (1.9, "Bottom hold"), (2.3, "Press"), (3.6, "Reset")]
    for seconds, name in markers:
        scene.timeline_markers.new(name, frame=1 + round(seconds * fps))


def camera(name, position, target, span):
    data = bpy.data.cameras.new(name)
    data.type = "ORTHO"
    data.ortho_scale = span
    view = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(view)
    view.location = position
    view.rotation_euler = (Vector(target) - view.location).to_track_quat("-Z", "Y").to_euler()
    return view


def export_glb(path, *, morph=False, animation_mode="ACTIONS"):
    bpy.ops.export_scene.gltf(
        filepath=str(path),
        export_format="GLB",
        export_copyright="Fitness Log contributors, MIT (original prototype)",
        export_cameras=True,
        export_extras=True,
        export_animations=True,
        export_animation_mode=animation_mode,
        export_anim_scene_split_object=False,
        export_frame_range=True,
        export_anim_slide_to_zero=True,
        export_normals=False,
        export_texcoords=False,
        export_vertex_color="ACTIVE",
        export_morph=morph,
        export_morph_normal=False,
        export_try_sparse_sk=False,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "app/animations/push-up.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig()
    from pushup_avatar import model_avatar as model_pushup_avatar

    model_pushup_avatar(rig)
    rig["avatar"] = "weighted training kit 1"
    rig["coach"] = PHASES
    animate(rig, markers=[(phase["start"], name.title()) for name, phase in PHASES.items()])
    camera("Front · foot end", (0, -2.40, 1.65), (0, .71, .31), 1.65)
    bpy.context.scene.camera = camera("Side · right", (3.0, .79, .84), (0, .79, .31), 2.16)
    camera("Three-quarter · right", (2.55, 2.55, 1.27), (0, .77, .31), 2.02)
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
