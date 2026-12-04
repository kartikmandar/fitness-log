#!/usr/bin/env python3
"""Verify the Roman-chair demo directly from the exported Blender GLB."""

import argparse
from collections import defaultdict
import gzip
from itertools import pairwise
import json
from math import atan2, cos, degrees, dist, hypot, radians, sin, sqrt
from pathlib import Path

from verify_cable_lat_pulldown import equipment_geometry
from verify_dumbbell_bench_press import world
from verify_dumbbell_goblet_squat import clip_polygon, support_area
from verify_hinge import verify_hinge_skin
from verify_machine_chest_press import local_point, oriented_angle, quat_align
from verify_machine_seated_knee import (
    cylinder_gap, frame_triangles, mesh_surface, pad_axes, position_cameras, triangle_bounds, verify_frame_clearance,
)
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, load_repetition, multiply, skin_point
from verify_shoulder_press import overlap_polygon, project_faces


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/machine-back-extension.glb"
MOTION_ID = "oedb-1143"
DURATION = 5.2
FPS = 60
SAMPLE_RATE = 2 * FPS
PHASES = {"setup": 0, "lower": .48, "bottom": 2.10, "rise": 2.75, "reset": 4.70}
SIDES = ("R", "L")
DIAGONAL = sqrt(.5)
HIP_SUPPORT = "Roman chair thigh pads"
FOOTPLATE = "Roman chair platform"
ROLLERS = "Roman chair ankle rollers"
FRAME = "Roman chair frame"
SUPPORTS = "Roman chair supports"


def mm(value):
    return round(1000 * value, 4)


def support_coordinates(point, normal):
    x, y, z = point
    up, depth = normal
    return up * y + depth * z, x, depth * y - up * z


def planar_surface(faces, normal, contact_point):
    mapped = [tuple(support_coordinates(point, normal) for point in triangle) for _, triangle in faces]
    top = support_coordinates(contact_point, normal)[0]
    front = project_faces([face for face in mapped if all(abs(point[0] - top) < .001 for point in face)])
    assert front, "Require a visible load-bearing face aligned to the support"
    return front


def static_machine(clip, rest):
    static_joints = {clip.indexes[name] for name in ("Platform contact", "Thigh support", "Ankle support")}
    components, attached = {}, []
    for part in (FOOTPLATE, HIP_SUPPORT, ROLLERS, FRAME, SUPPORTS):
        joint = clip.indexes[part]
        assert not any(node == joint for node, _ in clip.tracks)
        if "skin" not in clip.asset.model["nodes"][joint]:
            components[part] = list(frame_triangles(clip, part, rest))
            continue
        vertices, faces = equipment_geometry(clip, mesh_name=part)
        assert all(joint in static_joints for joint, _ in vertices), "The machine should remain stationary"
        positions = [world(rest, joint, point) for joint, point in vertices]
        triangles = [tuple(positions[index] for index in face) for face in faces]
        components[part] = [(triangle_bounds(triangle), triangle) for triangle in triangles]
        attached.extend(vertices)
    assert all(components.values())
    return components, attached


def triangle_contact(pose, avatar, pad, normal):
    """Clip the avatar surface against actual pad triangles and evaluate the depth gap."""
    vertices, faces = avatar
    transformed = {index: support_coordinates(skin_point(bind, pose), normal) for index, bind in vertices.items()}
    skin = project_faces([tuple(transformed[index] for index in face) for face in faces])
    patches = []
    for own in skin:
        for support in pad:
            if any(own.bounds[axis][0] > support.bounds[axis][1] or own.bounds[axis][1] < support.bounds[axis][0]
                   for axis in (1, 2)):
                continue
            projection = overlap_polygon(own.outline, support.outline)
            if projection:
                # The depth difference is affine, so the closest approach
                # occurs at a vertex of the common projected polygon.
                patches.append(tuple((x, own.depth((x, z)) - support.depth((x, z)), z) for x, z in projection))
    assert patches, "The avatar does not overlap the rendered support surface"
    return min(point[1] for polygon in patches for point in polygon), patches


def near_area(patches, distance):
    near = [clip_polygon(polygon, (((0, 1, 0), distance),)) for polygon in patches if len(polygon) >= 3]
    return [polygon for polygon in near if polygon]


def sole_coverage(patches):
    patches = near_area(patches, .002)
    length = [point[2] for patch in patches for point in patch]
    start, end = min(length), max(length)
    assert end - start > .170, "The surface must support the heel and forefoot"
    heel = sum(support_area(clip_polygon(patch, (((0, 0, 1), start + .33 * (end - start)),)))
               for patch in patches)
    forefoot = sum(support_area(clip_polygon(patch, (((0, 0, -1), -end + .33 * (end - start)),)))
                   for patch in patches)
    assert min(heel, forefoot) > .00055, "Both ends of every shoe should remain planted"
    return [round(1e6 * area, 1) for area in (heel, forefoot)]


def measure_supports(clip, faces, rest, equipment):
    support_normal = (sin(radians(41)), cos(radians(41)))
    foot_normal = (DIAGONAL, -DIAGONAL)
    foot_point = world(rest, clip.indexes["Platform contact"])
    thigh_point = world(rest, clip.indexes["Thigh support"])
    footplate = planar_surface(equipment[FOOTPLATE], foot_normal, foot_point)
    thigh_pads = planar_surface(equipment[HIP_SUPPORT], support_normal, thigh_point)
    foot_level = support_coordinates(foot_point, foot_normal)[0]
    tread_triangles = [tuple(support_coordinates(point, foot_normal) for point in triangle)
                       for _, triangle in equipment[FOOTPLATE]]
    footplate += project_faces([face for face in tread_triangles if min(point[0] for point in face) > foot_level + .001])
    thigh_top = max(point[1] for face in thigh_pads for point in face.outline)
    hip_coordinate = support_coordinates(world(rest, clip.indexes["Pelvis"]), support_normal)[2]
    assert .08 < hip_coordinate - thigh_top < .14, "The thigh cushions stop short of the hinge"
    contacts = {}
    roller_points = {point for _, triangle in equipment[ROLLERS] for point in triangle}
    for side in SIDES:
        sign = 1 if side == "R" else -1
        foot_mesh = mesh_surface(clip, faces, (f"Toe contact.{side}",))
        sole_gap, sole_patches = triangle_contact(rest, foot_mesh, footplate, foot_normal)
        assert 0 < sole_gap < .0015, (side, "sole", mm(sole_gap))
        thigh_mesh = mesh_surface(clip, faces, (f"Thigh.{side}",))
        thigh_gap, thigh_patches = triangle_contact(rest, thigh_mesh, thigh_pads, support_normal)
        assert 0 < thigh_gap < .0025, (side, "thigh", mm(thigh_gap))
        thigh_contact = near_area(thigh_patches, .006)
        thigh_area = sum(support_area(patch) for patch in thigh_contact)
        assert thigh_area > .00025, "Require a visible thigh support patch before the hip pivot"
        leg = (f"Shin.{side}", f"Shoe.{side}", f"Toe contact.{side}")
        ankle_skin, ankle_faces = mesh_surface(clip, faces, leg)
        profiles = pad_axes([point for point in roller_points if sign * point[0] > .01])
        assert profiles, f"Could not fit both visible ankle cushion rims for {side}"
        span, center, radius = profiles[0]
        ankle = world(rest, clip.indexes[f"Shoe.{side}"])
        knee = world(rest, clip.indexes[f"Shin.{side}"])
        assert .028 < radius < .075 and span[0] < ankle[0] < span[-1]
        assert abs(ankle[1] - center[0]) < .16 and abs(ankle[2] - center[1]) < .16
        assert center[1] > ankle[2] and center[1] > knee[2]
        ankle_positions = {index: skin_point(bind, rest) for index, bind in ankle_skin.items()}
        ankle_gap = cylinder_gap(ankle_positions, ankle_faces, span, center, radius)
        assert 0 < ankle_gap < .0025, (side, "ankle", mm(ankle_gap))
        leg_skin, leg_faces = mesh_surface(clip, faces, (f"Thigh.{side}", *leg))
        leg_positions = {index: skin_point(bind, rest) for index, bind in leg_skin.items()}
        verify_frame_clearance(leg_positions, leg_faces, equipment[FRAME] + equipment[SUPPORTS])
        contacts[side] = {"soleGapMm": mm(sole_gap), "soleAreasMm2": sole_coverage(sole_patches),
                          "thighGapMm": mm(thigh_gap), "thighAreaMm2": round(1e6 * thigh_area, 1),
                          "ankleGapMm": mm(ankle_gap)}
    return contacts


def increasing(values):
    return all(last >= first - .004 for first, last in pairwise(values))


def decreasing(values):
    return all(last <= first + .004 for first, last in pairwise(values))


def elevation(vector):
    return degrees(atan2(vector[1], -vector[2]))


def vector_from(a, b):
    return tuple(end - start for start, end in zip(a, b, strict=True))


def rotation_in(pose, frame, joint):
    x, y, z, w = pose[frame][1]
    return multiply((-x, -y, -z, w), pose[joint][1])


def verify_hinge(clip, faces, frame):
    ids, rest = clip.indexes, clip.poses[0]
    feet = [ids[f"Shoe.{side}"] for side in SIDES]
    knees = [ids[f"Shin.{side}"] for side in SIDES]
    hips = [ids[f"Thigh.{side}"] for side in SIDES]
    planted = (*feet, *knees, *hips, *(ids[f"Toe contact.{side}"] for side in SIDES),
               *(ids[name] for name in ("Platform contact", "Thigh support", "Ankle support")))
    pelvis, spine, neck, head = (ids[name] for name in ("Pelvis", "Spine", "Neck", "Head"))
    folded = [ids[f"{joint}.{side}"] for side in SIDES for joint in ("Upper arm", "Forearm", "Palm")]
    torso_names = ("Pelvis", "Spine", "Neck", "Head",
                   *(f"{joint}.{side}" for side in SIDES for joint in ("Upper arm", "Forearm", "Palm")))
    torso_skin, torso_faces = mesh_surface(clip, faces, torso_names)
    nearby_faces = defaultdict(list)
    for triangle in torso_faces:
        primary_joint, _, _ = max(torso_skin[triangle[0]], key=lambda bind: bind[2])
        nearby_faces[primary_joint].append(triangle)
    # Give the collision check local bounding boxes instead of the full
    # wingspan. Every rendered torso triangle still belongs to one group.
    regions = [({index for face in group for index in face}, group) for group in nearby_faces.values()]
    rest_upper = {joint: rotation_in(rest, spine, joint) for joint in (neck, head, *folded)}
    lower_limb_angles = [angle_between(*(world(rest, joint) for joint in leg))
                         for leg in zip(hips, knees, feet, strict=True)]
    assert all(155 < angle < 180 for angle in lower_limb_angles), lower_limb_angles
    right, left = (world(rest, ids[f"Palm.{side}"])[0] for side in SIDES)
    shoulder = abs(world(rest, ids["Upper arm.R"])[0] - world(rest, ids["Upper arm.L"])[0])
    assert right < -.025 and left > .025 and shoulder > .230, "Both hands need to cross in front of the chest"
    ankle_middle = tuple((a + b) / 2 for a, b in zip(*(world(rest, joint) for joint in feet), strict=True))
    pelvis_center = world(rest, pelvis)
    _, axis_up, axis_depth = vector_from(pelvis_center, world(rest, neck))
    for side in SIDES:
        _, palm_up, palm_depth = vector_from(pelvis_center, world(rest, ids[f"Palm.{side}"]))
        front = (axis_depth * palm_up - axis_up * palm_depth) / hypot(axis_up, axis_depth)
        assert .05 < front < .30, "The folded hands should rest in front of the chest"
    leg_pitch = elevation(vector_from(ankle_middle, pelvis_center))
    assert 40 < leg_pitch < 49
    shoulder_pitch = []
    lower_drift = elbow_drift = hip_drift = twist = 0
    samples = round(DURATION * SAMPLE_RATE) + 1
    for sample in range(samples):
        pose = clip.asset.sample(clip.tracks, sample / SAMPLE_RATE)
        hip_center = world(pose, pelvis)
        neck_center = world(pose, neck)
        torso = vector_from(hip_center, neck_center)
        shoulder_pitch.append(elevation(torso))
        hip_drift = max(hip_drift, dist(hip_center, pelvis_center))
        twist = max(twist, abs(torso[0]))
        lower_drift = max(lower_drift, *(dist(world(rest, joint), world(pose, joint)) for joint in planted))
        assert all(quat_align(rest[joint][1], pose[joint][1]) > .9999999 for joint in planted)
        for joint in (neck, head, *folded):
            elbow_drift = max(elbow_drift, dist(local_point(rest, spine, world(rest, joint)),
                                              local_point(pose, spine, world(pose, joint))))
            assert quat_align(rest_upper[joint], rotation_in(pose, spine, joint)) > .999999, (
                "The neck and folded arm rotations should track the torso"
            )
        assert oriented_angle(pose[pelvis][1], pose[spine][1]) < .2
        assert angle_between(world(pose, spine), neck_center, world(pose, head)) > 173
        if sample % 2 == 0:
            torso_points = {index: skin_point(bind, pose) for index, bind in torso_skin.items()}
            for vertices, region_faces in regions:
                verify_frame_clearance({index: torso_points[index] for index in vertices}, region_faces, frame)
    start, bottom, rise, reset = (round(PHASES[name] * SAMPLE_RATE) for name in ("lower", "bottom", "rise", "reset"))
    assert 53 < shoulder_pitch[0] - shoulder_pitch[bottom] < 68
    assert -.5 < shoulder_pitch[0] - leg_pitch < 1.5
    assert max(shoulder_pitch) - leg_pitch < 1.5, "Finish in line with the legs"
    assert max(abs(shoulder_pitch[bottom] - pitch) for pitch in shoulder_pitch[bottom:rise + 1]) < .04
    assert max(abs(shoulder_pitch[0] - pitch) for pitch in (*shoulder_pitch[:start], *shoulder_pitch[reset:])) < .04
    assert decreasing(shoulder_pitch[start:bottom + 1]) and increasing(shoulder_pitch[rise:reset + 1])
    assert max(abs(a - b) for a, b in pairwise(shoulder_pitch)) < .80
    assert lower_drift < .0002 and hip_drift < .002 and twist < .002 and elbow_drift < .002
    return {"contactSamples": samples, "maximumLegDriftMm": mm(lower_drift), "maximumHipDriftMm": mm(hip_drift),
            "maximumChestSideShiftMm": mm(twist), "maximumUpperBodyLocalDriftMm": mm(elbow_drift),
            "benchLineAndTopPitchDegrees": [round(leg_pitch, 3), round(shoulder_pitch[0], 3)],
            "hipHingeSweepDegrees": round(shoulder_pitch[0] - shoulder_pitch[bottom], 3),
            "kneeAngleDegrees": [round(angle, 3) for angle in lower_limb_angles]}


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=21, smooth_skin=True, frame_rate=FPS)
    asset, rest = clip.asset, clip.poses[0]
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert metadata["form_reference"].startswith(("https://www.chla.org/", "https://www.lifefitness.com/",
                                                   "https://shop.lifefitness.com/"))
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    faces = mesh_faces(clip)
    equipment, bindings = static_machine(clip, rest)
    contacts = measure_supports(clip, faces, rest, equipment)
    mechanics = verify_hinge(clip, faces, equipment[FRAME] + equipment[SUPPORTS] + equipment[HIP_SUPPORT])
    position_cameras(clip, bindings, blended, DURATION, bounds_output)
    compressed_size = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed_size < 150 * 1024, "The clip must fit the serving budget"
    return {"bytes": asset.bytes, "gzipBytes": compressed_size, "sha256": asset.digest,
            "animationSamples": len(clip.poses), "contacts": contacts, **mechanics, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
