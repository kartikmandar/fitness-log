"""Original low-poly training avatar with continuous, weighted garment surfaces."""

from math import cos, hypot, pi, sin

import bpy
from mathutils import Vector

from build_pushup import COLOR_LAYER, COLOR_SCHEMES, articulated_footwear, cel_material, rgb, standing_footwear


SIDES = 16
SHIRT = (
    (.012,.135,.097), (.090,.128,.095), (.200,.131,.094), (.305,.152,.108),
    (.394,.170,.111), (.451,.172,.107), (.503,.174,.103), (.566,.133,.082),
    (.594,.078,.061), (.616,.047,.044),
)
STANDING_SHIRT = SHIRT[:5] + (
    (.451,.174,.104), (.512,.176,.103), (.556,.166,.088), (.590,.096,.061), (.616,.047,.044),
)
ARM = (
    (.059,.062,.060), (.090,.061,.057), (.115,.054,.051), (.139,.054,.049),
    (.189,.048,.043), (.242,.042,.038), (.277,.037,.034), (.309,.039,.036),
    (.339,.039,.038), (.372,.038,.036), (.416,.034,.033), (.505,.026,.025),
    (.547,.022,.021), (.569,.021,.020), (.585,.024,.021),
)
ARMS_ON_MAT = ((.024,.066,.062), *ARM[:-2], (.569,.021,.018), (.585,.024,.018))
LEG = (
    (.013,.074,.080), (.077,.075,.075), (.135,.071,.071),
    (.217,.062,.062), (.294,.052,.052), (.350,.047,.046), (.386,.047,.045),
    (.420,.047,.045), (.460,.046,.047), (.514,.043,.045), (.598,.035,.035),
    (.679,.030,.031), (.720,.029,.028),
)
CUFFED_LEG = LEG + ((.744,.029,.027),(.762,.029,.026),(.785,.027,.023))


def smoothstep(value):
    value = max(0, min(1, value))
    return value * value * (3 - 2 * value)


def weights(first, second, factor):
    return tuple((name, weight) for name, weight in ((first, 1 - factor), (second, factor)) if weight > 1e-6)


def lit_color(palette, angle):
    hue = 1.15 + 1.24 * (sin(angle) * .81 + cos(angle) * .35)
    hue = max(0, min(2.999, hue))
    lower = int(hue)
    blend = smoothstep(hue - lower)
    colors = COLOR_SCHEMES[palette]
    return tuple(a + (b - a) * blend for a, b in zip(rgb(colors[lower]), rgb(colors[lower + 1])))


class Surface:
    def __init__(self, rig, ring_color=None):
        self.rig = rig
        self.ring_color = ring_color
        self.points = []
        self.faces = []
        self.colors = []
        self.skin = []

    def basis(self, name):
        return self.rig.data.bones[name].matrix_local

    def point(self, basis, coordinates, bind, color):
        vertex = len(self.points)
        self.points.append(basis @ Vector(coordinates))
        self.skin.append(bind)
        self.colors.append(color)
        return vertex

    def ring(self, basis, axial, width, depth, palette, bind, *, sides=SIDES, center_x=0, center_z=0):
        ring = list(range(len(self.points), len(self.points) + sides))
        for sample in range(sides):
            angle = 2 * pi * sample / sides
            point = (center_x + width * cos(angle), axial, center_z + depth * sin(angle))
            color = (self.ring_color(palette, basis, angle, width, depth, bind)
                     if self.ring_color is not None else lit_color(palette, angle))
            self.point(basis, point, bind, color)
        return ring

    def bridge(self, start, end, *, skip=()):
        for side in range(len(start)):
            if side in skip:
                continue
            after = (side + 1) % len(start)
            self.faces.append((start[side], end[side], end[after], start[after]))

    def patch(self, edge, ring):
        def fit(corner, order):
            return [ring[(corner + index * order) % len(ring)] for index in range(len(ring))]

        candidates = [fit(corner, order) for corner in range(len(ring)) for order in (-1, 1)]
        match = min(candidates, key=lambda fitted: sum((self.points[a] - self.points[b]).length_squared
                                                       for a, b in zip(edge, fitted, strict=True)))
        self.bridge(edge, match)

    def soften_seam(self, vertices):
        neighbors = {vertex: set() for vertex in vertices}
        for face in self.faces:
            for first, last in zip(face, (*face[1:], face[0]), strict=True):
                if first in neighbors:
                    neighbors[first].add(last)
                if last in neighbors:
                    neighbors[last].add(first)
        for _ in range(3):
            adjusted = {}
            for vertex, adjacent in neighbors.items():
                center = sum((self.points[other] for other in sorted(adjacent)), Vector((0, 0, 0))) / len(adjacent)
                adjusted[vertex] = self.points[vertex].lerp(center, .42)
            for vertex, point in adjusted.items():
                self.points[vertex] = point

    def loft(self, bone, profile, palette, *, sides=SIDES, center_x=0, center_z=0):
        basis = self.basis(bone)
        rings = [self.ring(basis, *shape, palette, ((bone, 1),), sides=sides, center_x=center_x,
                           center_z=center_z) for shape in profile]
        for first, last in zip(rings, rings[1:]):
            self.bridge(first, last)
        self.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))
        return rings

    def oval(self, bone, center, radii, palette, sides=10):
        x, y, z = center
        width, height, depth = radii
        samples = ((-.97,.22), (-.72,.69), (-.32,.94), (0,1), (.46,.89), (.82,.60), (.97,.22))
        self.loft(bone, [(y + height * axial, width * radius, depth * radius) for axial, radius in samples],
                  palette, center_x=x, center_z=z, sides=sides)

    def model(self):
        import bmesh

        mesh = bpy.data.meshes.new("Continuous training kit")
        mesh.from_pydata(self.points, [], self.faces)
        color = mesh.color_attributes.new(name=COLOR_LAYER, type="BYTE_COLOR", domain="POINT")
        for item, tone in zip(color.data, self.colors, strict=True):
            item.color_srgb = tone
        mesh.color_attributes.active_color = color
        editable = bmesh.new()
        editable.from_mesh(mesh)
        bmesh.ops.recalc_face_normals(editable, faces=list(editable.faces))
        editable.to_mesh(mesh)
        editable.free()
        mesh.update()
        mesh.materials.append(cel_material())
        character = bpy.data.objects.new("Knit training kit avatar", mesh)
        bpy.context.collection.objects.link(character)
        modifier = character.modifiers.new("Fitness rig", "ARMATURE")
        modifier.object = self.rig
        groups = {bone.name: character.vertex_groups.new(name=bone.name) for bone in self.rig.data.bones}
        for vertex, entries in enumerate(self.skin):
            for name, weight in entries:
                groups[name].add([vertex], weight, "REPLACE")
        return character


def build_shirt(surface, profile, *, root="Spine", shoulder_level=4, blend=(-.04, .16), collar_offset=0,
                shoulder_starts=None):
    sides = 20
    rows, patch_width = 3, 5
    starts = shoulder_starts or {"R": 18, "L": 8}
    skip = {(start + step) % sides for start in starts.values() for step in range(patch_width)}
    basis = surface.basis(root)
    early, late = blend
    rings = []
    for axial, width, depth in profile:
        hem = axial < .09
        bind = weights("Pelvis", "Spine", smoothstep((axial - early) / (late - early)))
        rings.append(surface.ring(basis, axial, width, depth, "seam" if hem else "fabric", bind, sides=sides))
    for row, (lower, upper) in enumerate(zip(rings, rings[1:])):
        surface.bridge(lower, upper, skip=skip if shoulder_level <= row < shoulder_level + rows else ())
    surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))
    collar = ((.589,.080,.063),(.603,.064,.053),(.621,.048,.044))
    surface.loft("Spine", tuple((axial - collar_offset, width, depth) for axial, width, depth in collar), "seam", sides=sides)

    def opening(start):
        end = start + patch_width
        top = shoulder_level + rows
        return (
            [rings[shoulder_level][column % sides] for column in range(start, end)]
            + [rings[row][end % sides] for row in range(shoulder_level, top)]
            + [rings[top][column % sides] for column in range(end, start, -1)]
            + [rings[row][start % sides] for row in range(top, shoulder_level, -1)]
        )

    return {side: opening(start) for side, start in starts.items()}


def build_limb(surface, profiles, proximal, distal, connection, first_parent, last_child=None,
               *, cuff="accent", rounded_joint=False, knee_trim=None, ankle=None, connect_end=False,
               shoulder_smoothing=True, proximal_blend=(.055, .19), joint_blend=(.070, .140)):
    upper = surface.basis(proximal)
    lower = surface.basis(distal)
    length = surface.rig.data.bones[proximal].length
    rings = []
    for axial, width, depth in profiles:
        basis, along = (upper, axial) if axial <= length else (lower, axial - length)
        if rounded_joint and abs(axial - length) < .060:
            # Keep neighboring ring centers on the two bones. Rotate the cross
            # sections around the bend instead of pivoting abruptly at one ring.
            mix = smoothstep((axial - length + .060) / .120)
            frame = upper.to_quaternion().slerp(lower.to_quaternion(), mix).to_matrix().to_4x4()
            frame.translation = basis @ Vector((0, along, 0))
            basis, along = frame, 0
        if axial < .14:
            offset, blend_length = proximal_blend
            bind = weights(first_parent, proximal, smoothstep((axial + offset) / blend_length))
        elif last_child and axial > .53:
            bind = weights(distal, last_child, smoothstep((axial - .531) / .067))
        elif ankle and axial > .710:
            bind = weights(distal, ankle, smoothstep((axial - .710) / .090))
        else:
            offset, blend_length = joint_blend
            bind = weights(proximal, distal, smoothstep((axial - length + offset) / blend_length))
        palette = ("fabric" if axial < .09 else cuff if axial < .139 else "skin") if last_child else "trousers"
        if knee_trim and .420 <= axial <= .460:
            palette = knee_trim
        rings.append(surface.ring(basis, along, width, depth, palette, bind))
    for first, last in zip(rings, rings[1:]):
        surface.bridge(first, last)
    surface.patch(connection, rings[0])
    if rounded_joint and last_child and shoulder_smoothing:
        surface.soften_seam([*connection, *rings[0], *rings[1]])
    if not connect_end:
        surface.faces.append(tuple(rings[-1]))
    return rings[-1]


def build_trousers(surface, *, back_depth=.098, profile=None):
    pelvis = surface.basis("Pelvis")
    profiles = profile or ((-.034,.156,.085),(.012,.153,back_depth),(.050,.148,.096),(.098,.135,.086))
    rings = [surface.ring(pelvis, *shape, "trousers", (("Pelvis", 1),), sides=24) for shape in profiles]
    for first, last in zip(rings, rings[1:]):
        surface.bridge(first, last)
    surface.faces.append(tuple(rings[-1]))
    hem = rings[0]
    # The two leg openings share a curved crotch seam. Both joins use the same
    # vertices, so flex at either hip cannot separate the waistband from a leg.
    middle = []
    for depth in (.047, 0, -.047):
        middle.append(len(surface.points))
        surface.points.append(pelvis @ Vector((0, -.017, depth)))
        surface.skin.append((("Pelvis", 1),))
        surface.colors.append(lit_color("trousers", pi / 2 if depth > 0 else -pi / 2))
    return {"R": hem[18:] + hem[:7] + middle, "L": hem[6:19] + middle[::-1]}


def build_hands(surface, side):
    bone = f"Palm.{side}"
    basis = surface.basis(bone)
    sign = 1 if side == "R" else -1

    def planted(profile, lateral=0, sides=SIDES):
        rings = []
        for axial, width, depth in profile:
            y = basis.translation.z + basis.col[1].z * axial + basis.col[0].z * lateral
            radius = hypot(basis.col[0].z * width, basis.col[2].z * depth)
            center_z = (.0009 - y + radius) / basis.col[2].z
            center_z *= smoothstep((axial - .012) / .020)
            rings.append(surface.ring(basis, axial, width, depth, "skin", ((bone, 1),),
                                      sides=sides, center_x=lateral, center_z=center_z))
        for first, last in zip(rings, rings[1:]):
            surface.bridge(first, last)
        surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))

    planted(((-.019,.023,.019),(.018,.035,.019),(.044,.041,.016),(.070,.037,.012),(.087,.033,.010)))
    for lateral, length in ((-.025,.037), (-.009,.047), (.008,.046), (.024,.036)):
        planted(((.069,.008,.009),(.079,.0085,.009),(.078 + length,.007,.008),(.083 + length,.005,.006)),
                lateral=lateral * sign, sides=8)
    planted(((.020,.008,.006),(.031,.012,.010),(.053,.010,.009),(.068,.005,.006)), lateral=-sign * .035, sides=10)


def build_shoes(surface, side):
    ankle, base = f"Shoe.{side}", f"Toe contact.{side}"
    heel, sole = surface.basis(ankle), surface.basis(base)
    shell = [
        (heel, (-.060,.027,.028), ((ankle, 1),)),
        (heel, (-.025,.038,.044), ((ankle, 1),)),
        (heel, (.018,.045,.049), ((ankle, 1),)),
        (heel, (.059,.046,.048), ((ankle, 1),)),
        (heel, (.092,.044,.040), weights(ankle, base, .25)),
        (heel, (.120,.042,.034), weights(ankle, base, .6)),
        (sole, (.009,.044,.031), ((base, 1),)),
        (sole, (.038,.040,.026), ((base, 1),)),
        (sole, (.061,.025,.016), ((base, 1),)),
    ]
    rings = [surface.ring(basis, *shape, "fabric", bind) for basis, shape, bind in shell]
    for first, last in zip(rings, rings[1:]):
        surface.bridge(first, last)
    surface.faces.extend((tuple(reversed(rings[0])), tuple(rings[-1])))
    surface.loft(base, ((.001,.040,.023),(.013,.045,.023),(.039,.042,.020),(.062,.025,.013)),
                 "sole", center_z=-.006)
    surface.loft(ankle, ((.037,.044,.009),(.048,.045,.009),(.062,.044,.009)), "seam", center_z=.042)


def flat_standing_footwear(surface, side):
    start = len(surface.points)
    standing_footwear(surface, side)
    for point in surface.points[start:]:
        if point.z < .008:
            point.z = 0


def flat_articulated_footwear(surface, side):
    # Flatten the heel and forefoot in their own frames so either can rotate.
    first = len(surface.points)
    articulated_footwear(surface, side)
    soles = {f"Shoe.{side}": -.107, f"Toe contact.{side}": -.026}
    bases = {joint: surface.basis(joint) for joint in soles}
    inverses = {joint: basis.inverted() for joint, basis in bases.items()}
    for index in range(first, len(surface.points)):
        (joint, _), = surface.skin[index]
        local = inverses[joint] @ surface.points[index]
        if local.z < soles[joint] + .003:
            local.z = soles[joint]
            surface.points[index] = bases[joint] @ local


def build_head(surface, *, hair_depth=.029):
    surface.loft("Neck", ((-.026,.046,.045),(.026,.045,.044),(.080,.041,.041),(.143,.041,.044)), "skin")
    surface.loft("Head", ((-.035,.032,.047),(-.013,.044,.059),(.016,.060,.068),(.055,.069,.074),
                          (.092,.073,.075),(.130,.072,.072),(.157,.059,.059),(.179,.037,.040)), "skin", sides=20)
    surface.loft("Head", ((.034,.058,.040),(.069,.073,.064),(.105,.078,.067),(.137,.076,.065),
                          (.169,.062,.054),(.196,.035,.027)), "hair", sides=20, center_z=hair_depth)
    surface.oval("Head", (0,.067,-.076), (.013,.022,.013), "skin")
    for sign in (-1, 1):
        surface.oval("Head", (sign * .069,.052,-.007), (.016,.023,.015), "skin")
        surface.oval("Head", (sign * .030,.083,-.071), (.015,.004,.006), "ink", sides=8)
        surface.oval("Head", (sign * .029,.100,-.070), (.017,.003,.005), "hair", sides=8)
    surface.oval("Head", (0,.038,-.068), (.016,.003,.004), "ink", sides=8)


def model_avatar(rig, *, hands=build_hands, shoes=build_shoes, sleeve_trim=None, rounded_elbows=False,
                 rounded_knees=False, right_knee_trim=None, mat_support=False, extras=None, connected_hands=False,
                 ankle_cuffs=False, shirt_profile=None, leg_profile=None, pelvis_depth=None, hair_depth=None,
                 shoulder_smoothing=True, arm_blend=(.055, .19), hip_blend=(.055, .19), trouser_profile=None,
                 shirt_options=None, arm_profile=None, shirt_builder=build_shirt, trouser_sides="RL", ring_color=None,
                 knee_blend=(.070, .140)):
    surface = Surface(rig, ring_color=ring_color)
    openings = shirt_builder(surface, shirt_profile or (STANDING_SHIRT if rounded_elbows else SHIRT),
                             **(shirt_options or {}))
    arm_profile = arm_profile or (((.024,.066,.062), *ARM) if rounded_elbows else ARM)
    fit_ankles = mat_support or ankle_cuffs
    leg_profile = leg_profile or (CUFFED_LEG if fit_ankles else LEG)
    if pelvis_depth is None:
        pelvis_depth = .109 if mat_support else .098
    if hair_depth is None:
        hair_depth = .049 if mat_support else .029
    trouser_openings = build_trousers(surface, back_depth=pelvis_depth, profile=trouser_profile)
    build_head(surface, hair_depth=hair_depth)
    cuffs = sleeve_trim or {}
    for side, trouser_side in zip("RL", trouser_sides, strict=True):
        wrist = build_limb(surface, arm_profile, f"Upper arm.{side}", f"Forearm.{side}", openings[side], "Spine", f"Palm.{side}",
                           cuff=cuffs.get(side, "accent"), rounded_joint=rounded_elbows, connect_end=connected_hands,
                           shoulder_smoothing=shoulder_smoothing, proximal_blend=arm_blend)
        build_limb(surface, leg_profile, f"Thigh.{side}", f"Shin.{side}", trouser_openings[trouser_side], "Pelvis",
                   rounded_joint=rounded_knees, knee_trim=right_knee_trim if side == "R" else None,
                   ankle=f"Shoe.{side}" if fit_ankles else None, proximal_blend=hip_blend, joint_blend=knee_blend)
        if connected_hands:
            hands(surface, side, wrist)
        else:
            hands(surface, side)
        shoes(surface, side)
    if extras:
        extras(surface)
    return surface.model()
