#!/usr/bin/env python3
"""Verify the low band row's motion, grounded stance, and connected band mesh."""

import argparse
import json
from math import dist
from pathlib import Path

from verify_bodyweight_squat import sole_patch_areas
from verify_hinge import verify_hinge_skin
from verify_pushup import (
    angle_between, camera_bounds, combine, contact_clearance, load_repetition, rotate, skin_point,
    vertices_by_joint,
)
from verify_shoulder_press import sample_lateral_surfaces


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/low-band-row.glb"
MOTION_ID = "low-band-row"
CAMERAS = {"front": "Front · standing", "side": "Side · right", "extra": "Three-quarter · right"}
SHOES = ("Toe contact.R", "Toe contact.L")
SOLE_POINTS = ((0, -.097, -.026), (0, .103, -.026))
VISIBILITY_GRID_SPACING = .004


def band_rings(clip, endpoint):
    pelvis, hand = clip.indexes["Pelvis"], clip.indexes[endpoint]
    primitive = clip.asset.model["meshes"][0]["primitives"][0]
    indices = [index for index, in clip.asset.accessor(primitive["indices"])]
    rings = {pelvis: set(), hand: set()}
    # The band is the only mesh strip joining a pelvis-bound static endpoint
    # and vertices bound to a hand in the same triangles.
    for offset in range(0, len(indices), 3):
        bindings = [clip.skin[index] for index in indices[offset:offset + 3]]
        if any(len(bind) != 1 for bind in bindings):
            continue
        triangle = [bind[0] for bind in bindings]
        if {joint for joint, _, _ in triangle} == {pelvis, hand}:
            for joint, point, _ in triangle:
                rings[joint].add(point)
    assert all(len(ring) == 4 for ring in rings.values()), "Each band end must have four joined surface vertices"
    return rings[pelvis], rings[hand]


def midpoint(points):
    return tuple(sum(axis) / len(points) for axis in zip(*points))


def rigid_triangles(clip, joint, exclude=()):
    primitive = clip.asset.model["meshes"][0]["primitives"][0]
    indices = [index for index, in clip.asset.accessor(primitive["indices"])]
    binding = {index: bind[0][1] for index, bind in enumerate(clip.skin)
               if len(bind) == 1 and bind[0][0] == joint and bind[0][1] not in exclude}
    faces = []
    for offset in range(0, len(indices), 3):
        face = indices[offset:offset + 3]
        if all(index in binding for index in face):
            faces.append(tuple(binding[index] for index in face))
    return faces


def local_point(position, rotation, point):
    x, y, z, w = rotation
    return rotate((-x, -y, -z, w), tuple(value - origin for value, origin in zip(point, position, strict=True)))


def segment_hits(start, finish, mesh):
    def subtract(a, b):
        return tuple(x - y for x, y in zip(a, b, strict=True))

    def dot(a, b):
        return sum(x * y for x, y in zip(a, b, strict=True))

    def cross(a, b):
        x, y, z = a
        i, j, k = b
        return (y * k - z * j, z * i - x * k, x * j - y * i)

    ray = subtract(finish, start)
    hits = []
    for a, b, c in mesh:
        first, second = subtract(b, a), subtract(c, a)
        perpendicular = cross(ray, second)
        determinant = dot(first, perpendicular)
        if abs(determinant) < 1e-10:
            continue
        origin = subtract(start, a)
        u = dot(origin, perpendicular) / determinant
        if u < -1e-7 or u > 1 + 1e-7:
            continue
        side = cross(origin, first)
        v = dot(ray, side) / determinant
        if v < -1e-7 or u + v > 1 + 1e-7:
            continue
        progress = dot(second, side) / determinant
        if 0 < progress < 1:
            hits.append(progress)
    return hits


def mesh_faces(clip, mesh):
    primitive, = clip.asset.model["meshes"][mesh]["primitives"]
    indices = [index for index, in clip.asset.accessor(primitive["indices"])]
    return list(zip(indices[::3], indices[1::3], indices[2::3], strict=True))


def grip_visibility(clip, poses, phases, bands, anchor, anchor_vertices):
    # Sample actual projected hand and scene triangles. Greater camera-local
    # depth is closer to the camera. Include the bands, avatar and fixed anchor
    # as occluders, and compare each hand to its own unobscured silhouette.
    anchor_mesh = clip.asset.model["nodes"][anchor]["mesh"]
    avatar_faces = mesh_faces(clip, 0)
    anchor_faces = mesh_faces(clip, anchor_mesh)
    hands = {side: (clip.indexes[f"Palm.{side}"], bands[side][2]) for side in "RL"}
    starts = sorted(phase["start"] for phase in phases.values()) + [4]
    samples = sorted({round(60 * t) for t in starts} |
                     {round(30 * (a + b)) for a, b in zip(starts[:-1], starts[1:], strict=True)})
    least_visible = dict.fromkeys(hands, 1.0)
    least_cells = dict.fromkeys(hands, float("inf"))
    for frame in samples:
        pose = poses[frame]
        view = pose[clip.indexes[CAMERAS["extra"]]]

        def camera_point(point):
            x, y, z = local_point(*view, point)
            return z, x, y

        def joint_point(joint, point):
            position, rotation = pose[joint]
            return camera_point(combine(position, rotate(rotation, point)))

        palms = {side: sample_lateral_surfaces(
            [tuple(joint_point(joint, p) for p in face) for face in triangles], VISIBILITY_GRID_SPACING,
        ) for side, (joint, triangles) in hands.items()}
        screen_points = {point for palm in palms.values() for point in palm}
        (left, right), (bottom, top) = [
            (min(axis) * VISIBILITY_GRID_SPACING, max(axis) * VISIBILITY_GRID_SPACING) for axis in zip(*screen_points)
        ]
        surfaces = (
            ([camera_point(skin_point(bind, pose)) for bind in clip.skin], avatar_faces),
            ([joint_point(anchor, point) for point in anchor_vertices], anchor_faces),
        )
        nearby_faces = []
        for points, faces in surfaces:
            for face in faces:
                triangle = tuple(points[index] for index in face)
                _, x, y = zip(*triangle, strict=True)
                if max(x) >= left and min(x) <= right and max(y) >= bottom and min(y) <= top:
                    nearby_faces.append(triangle)
        scene = sample_lateral_surfaces(nearby_faces, VISIBILITY_GRID_SPACING)
        for side, palm in palms.items():
            assert palm and palm.keys() <= scene.keys(), "Require sampled pixels on the exported hand surface"
            visible = sum(scene[key][1] - depth[1] < .00001 for key, depth in palm.items())
            least_visible[side] = min(least_visible[side], visible / len(palm))
            least_cells[side] = min(least_cells[side], visible)
    assert min(least_visible.values()) > .85 and min(least_cells.values()) >= 200, (
        "Both grips must remain readable through the complete repetition", least_visible, least_cells)
    return {
        "threeQuarterGripVisibilitySamplesSeconds": [round(frame / 60, 3) for frame in samples],
        "threeQuarterGripMinimumVisibleFraction": {side: round(value, 3) for side, value in least_visible.items()},
        "threeQuarterGripMinimumVisibleGridCells": least_cells,
    }


def verify_camera_views(clip, poses, grips):
    model, indexes = clip.asset.model, clip.indexes
    assert [camera["name"] for camera in model["cameras"]] == list(CAMERAS.values())
    assert [model["nodes"][indexes[name]].get("camera") for name in CAMERAS.values()] == [0, 1, 2]
    start = poses[0]
    front, side, extra = [rotate(start[indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[2] > .999 and side[0] < -.999, "Expected true front and right-facing profile"
    assert -.82 < extra[0] < -.76 and .59 < extra[2] < .65 and -.13 < extra[1] < -.10, (
        "Expected an elevated right-front view that shows the pull across the frame")
    distances = {}
    separations = {}
    for key, name in CAMERAS.items():
        view = start[indexes[name]]
        assert all(pose[indexes[name]] == view for pose in poses), "The cameras must remain fixed through the rep"
        tracks = {side: [local_point(*view, point) for point in positions] for side, positions in grips.items()}
        separations[key] = min(abs(right[0] - left[0]) for right, left in zip(tracks["R"], tracks["L"], strict=True))
        distances[key] = {side: abs(points[120][0] - points[0][0]) for side, points in tracks.items()}
        if key == "extra":
            assert all(right[2] > left[2] for right, left in zip(tracks["R"], tracks["L"], strict=True))
            for side, points in tracks.items():
                # Normalize so that increasing values progress toward the torso along screen X.
                sign = 1 if points[120][0] > points[0][0] else -1
                travel = [sign * point[0] for point in points]
                assert all(a <= b + 1e-5 for a, b in zip(travel[:114], travel[1:115]))
                assert max(travel[114:139]) - min(travel[114:139]) < 1e-5
                assert all(a >= b - 1e-5 for a, b in zip(travel[138:216], travel[139:217]))
                assert abs(travel[-1] - travel[0]) < 1e-5
    assert max(distances["front"].values()) < .02 and min(distances["extra"].values()) > .135
    assert separations["side"] < .002 and separations["extra"] > .20
    return {
        "projectedGripTravelMmByCamera": {
            key: {side: round(value * 1000, 3) for side, value in travel.items()} for key, travel in distances.items()
        },
        "minimumHorizontalGripSeparationMmByCamera": {
            key: round(value * 1000, 3) for key, value in separations.items()
        },
    }


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip)
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    phases = metadata["coach"]
    assert sorted(phases, key=lambda phase: phases[phase]["start"]) == ["setup", "pull", "stop", "return", "reset"]
    assert phases["setup"]["start"] == 0 and phases["reset"]["start"] < 4
    assert all(phase["cue"].strip() for phase in phases.values())

    indexes = clip.indexes
    start = clip.poses[0]
    vertices = vertices_by_joint(clip.vertices)
    anchor = indexes["Fixed band anchor"]
    anchor_mesh = clip.asset.model["nodes"][anchor]["mesh"]
    anchor_primitive = clip.asset.model["meshes"][anchor_mesh]["primitives"][0]
    anchor_vertices = clip.asset.accessor(anchor_primitive["attributes"]["POSITION"])
    assert min(y for _, y, _ in anchor_vertices) == 0
    bracket = [point for point in anchor_vertices if 1.024 < point[1] < 1.068]
    bracket_front = max(point[2] for point in bracket)
    bracket_bounds = [(min(axis), max(axis)) for axis in zip(*bracket)]

    body = {indexes[name] for name in ("Pelvis", "Spine", "Neck", "Head")}
    arms = {indexes[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm") for side in "RL"}
    stable = set(clip.joints) - arms
    soles = {indexes[name]: [min(vertices[indexes[name]], key=lambda p: dist(p, point)) for point in SOLE_POINTS]
             for name in SHOES}
    for foot in soles.values():
        assert all(dist(mesh, expected) < 1e-5 for mesh, expected in zip(foot, SOLE_POINTS)), "Require real heel and forefoot vertices"
    assert all(min(sole_patch_areas(clip, start, indexes[name])) > .0005 for name in SHOES)

    bands = {}
    for side in "RL":
        joint = f"Palm.{side}"
        mount_ring, grip_ring = band_rings(clip, joint)
        bands[side] = (midpoint(tuple(mount_ring)), midpoint(tuple(grip_ring)),
                       rigid_triangles(clip, indexes[joint], grip_ring))
    wrist_gap, anchor_drift, foot_clearance, torso_drift, knee_splay = 0, 0, 0, 0, 0
    mesh_exits = []
    closest_behind = 0
    initial_lengths = {}
    spans, offsets, arm_bends = [], [], []
    grips = {side: [] for side in "RL"}

    poses = [clip.asset.sample(clip.tracks, frame / 60) for frame in range(241)]
    for frame, pose in enumerate(poses):

        def world(name, point=(0, 0, 0)):
            position, rotation = pose[indexes[name]]
            return combine(position, rotate(rotation, point))

        assert pose[anchor] == start[anchor], "Anchor must remain fixed"
        for joint in stable:
            p, q = pose[joint]
            position, rotation = start[joint]
            drift = dist(p, position)
            assert drift < .001
            assert abs(sum(a * b for a, b in zip(q, rotation))) > .99999
            if joint in body:
                torso_drift = max(torso_drift, drift)
        for joint, points in soles.items():
            origin, rotation = pose[joint]
            foot_clearance = max(foot_clearance, *(abs(combine(origin, rotate(rotation, local))[1]) for local in points))

        body_forward = rotate(pose[indexes["Spine"]][1], (0, 0, -1))
        lengths, elbows, bends = {}, {}, {}
        for side, (mount_local, grip_local, hand_mesh) in bands.items():
            band_mount = world("Pelvis", mount_local)
            band_grip = world(f"Palm.{side}", grip_local)
            grips[side].append(band_grip)
            assert bracket_bounds[0][0] <= band_mount[0] <= bracket_bounds[0][1]
            assert bracket_bounds[1][0] <= band_mount[1] <= bracket_bounds[1][1]
            anchor_drift = max(anchor_drift, abs(band_mount[2] - bracket_front))
            wrist_gap = max(wrist_gap, dist(band_grip, world(f"Palm.{side}", (0, .063, 0))))
            lengths[side] = dist(band_mount, band_grip)
            anchor_in_hand = local_point(*pose[indexes[f"Palm.{side}"]], band_mount)
            exit_hit = min(segment_hits(grip_local, anchor_in_hand, hand_mesh), default=float("inf"))
            mesh_exits.append(lengths[side] * exit_hit)
            if frame == 0:
                initial_lengths[side] = lengths[side]

            shoulder, elbow, wrist = [world(f"{name}.{side}") for name in ("Upper arm", "Forearm", "Palm")]
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .27) < .001
            assert abs(elbow[0] - shoulder[0]) < .02, "Elbows stay close to the sides"
            assert abs(wrist[1] - band_mount[1]) < .028, "Band and hands should stay at a low, even height"
            elbows[side] = sum((a - b) * direction for a, b, direction in zip(elbow, shoulder, body_forward, strict=True))
            closest_behind = min(closest_behind, elbows[side])
            bends[side] = angle_between(shoulder, elbow, wrist)
            hip, knee, ankle = [world(f"{name}.{side}") for name in ("Thigh", "Shin", "Shoe")]
            assert 4 < 180 - angle_between(hip, knee, ankle) < 8, "Stand with softly unlocked knees"
            knee_splay = max(knee_splay, abs(hip[0] - knee[0]), abs(knee[0] - ankle[0]))

        assert abs(lengths["R"] - lengths["L"]) < .001 and abs(elbows["R"] - elbows["L"]) < .001
        assert all(span >= initial_lengths[side] - .001 for side, span in lengths.items()), "Band spans shorten below their starting length"
        spans.append(sum(lengths.values()) / 2)
        offsets.append(sum(elbows.values()) / 2)
        arm_bends.append(sum(bends.values()) / 2)

    assert max(wrist_gap, anchor_drift, foot_clearance, torso_drift, knee_splay) < .001
    assert .010 < min(mesh_exits) <= max(mesh_exits) < .050, "Each strap must emerge from the closed fist"
    assert closest_behind > -.001 and abs(offsets[120]) < .007, "The upper arms stop at the torso line"
    assert offsets[0] > .18 and 90 < arm_bends[120] < 103 and arm_bends[0] - arm_bends[120] > 28
    stretch = spans[120] - spans[0]
    assert .15 < stretch < .23 and spans[0] > .35, "Expected two visible band spans to lengthen through the pull"
    assert all(a <= b + 1e-5 for a, b in zip(spans[:114], spans[1:115]))
    assert max(spans[114:139]) - min(spans[114:139]) < 1e-5
    assert all(a >= b - 1e-5 for a, b in zip(spans[138:216], spans[139:217]))

    camera_metrics = verify_camera_views(clip, poses, grips)
    visibility = grip_visibility(clip, poses, phases, bands, anchor, anchor_vertices)
    contact_clearance(clip, SHOES)

    if bounds_output:
        framed_vertices = clip.vertices + [(anchor, point) for point in anchor_vertices]
        bounds = camera_bounds(clip.asset, clip.tracks, framed_vertices, indexes, CAMERAS, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": clip.asset.bytes,
        "sha256": clip.asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": len(spans),
        "bandSpanIncreaseMm": round(1000 * stretch, 3),
        "bandAnchorGapMm": round(1000 * anchor_drift, 3),
        "bandGripGapMm": round(1000 * wrist_gap, 3),
        "bandExitFromFistMm": [round(x * 1000, 3) for x in (min(mesh_exits), max(mesh_exits))],
        "footFloorClearanceMm": round(1000 * foot_clearance, 3),
        "torsoMaximumDriftMm": round(1000 * torso_drift, 3),
        "kneeLateralDriftMm": round(1000 * knee_splay, 3),
        "elbowForwardOffsetAtStopMm": round(1000 * offsets[120], 3),
        "setupAndStopElbowAngleDegrees": [round(arm_bends[frame], 2) for frame in (0, 120)],
        **camera_metrics,
        **visibility,
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
