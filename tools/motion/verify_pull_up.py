#!/usr/bin/env python3
"""Verify the pull-up's exported grip geometry, joint travel and camera framing."""

import argparse
import gzip
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_pushup import angle_between, camera_bounds, combine, load_repetition, rotate, skin_point, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/pull-up.glb"
MOTION_ID = "oedb-475"
DURATION = 5.5
CAMERAS = {"front": "Front · hanging grip", "side": "Side · right and forward"}
BAR = "Fixed pull-up bar"
FRAME = "Grounded pull-up station"
GRIP_X = .244
GRIP_REACH = .066


def edge_axis_distance(a, b):
    dy, dz = b[0] - a[0], b[1] - a[1]
    length_squared = dy * dy + dz * dz
    if length_squared < 1e-20:
        return hypot(*a)
    t = max(0, min(1, -(a[0] * dy + a[1] * dz) / length_squared))
    return hypot(a[0] + t * dy, a[1] + t * dz)


def triangle_axis_distance(points):
    a, b, c = points
    turns = tuple(first[0] * last[1] - first[1] * last[0] for first, last in ((a, b), (b, c), (c, a)))
    if abs(sum(turns)) > 1e-14 and (min(turns) >= 0 or max(turns) <= 0):
        return 0
    return min(edge_axis_distance(a, b), edge_axis_distance(b, c), edge_axis_distance(c, a))


def mesh_faces(clip):
    primitive = clip.asset.model["meshes"][0]["primitives"][0]
    indices = [index for index, in clip.asset.accessor(primitive["indices"])]
    return [tuple(indices[offset:offset + 3]) for offset in range(0, len(indices), 3)]


def grip_faces(clip, faces, joint):
    palm_or_wrist = {index for index, bind in enumerate(clip.skin) if any(bone == joint for bone, _, _ in bind)}
    grip = [face for face in faces if any(index in palm_or_wrist for index in face)]
    points = {index: clip.skin[index] for face in grip for index in face}
    return points, grip


def check_body_clearance(mesh, pose, bar, radius):
    points, faces = mesh
    projected = {}
    for index, bind in points.items():
        x, y, z = skin_point(bind, pose)
        assert abs(x) < .658
        projected[index] = (y - bar[1], z - bar[2])
    for first, last, tip in faces:
        a, b, c = projected[first], projected[last], projected[tip]
        if all(value > radius for value in (a[0], b[0], c[0])) or all(value < -radius for value in (a[0], b[0], c[0])):
            continue
        if all(value > radius for value in (a[1], b[1], c[1])) or all(value < -radius for value in (a[1], b[1], c[1])):
            continue
        assert triangle_axis_distance((a, b, c)) > radius, "The avatar mesh crosses the bar"


def shaft_clearance(grip, pose, bar, anchor, radius):
    points, faces = grip
    world = {index: skin_point(bind, pose) for index, bind in points.items()}
    projected = {index: (y - bar[1], z - bar[2]) for index, (x, y, z) in world.items()}
    assert all(abs(x) < .658 for x, _, _ in world.values())
    clearance = min(triangle_axis_distance(tuple(projected[index] for index in face)) for face in faces) - radius
    near = min(hypot(y - bar[1], z - bar[2]) for x, y, z in world.values() if abs(x - anchor[0]) < .058) - radius
    return clearance, near


def verify_wrap(points, side, radius):
    sign = 1 if side == "R" else -1
    # Inspect the exported inner surfaces. The thumb must extend toward the
    # center of the bar and close underneath the four overhand fingers.
    contact = [(x * sign, degrees(atan2(z, y - GRIP_REACH)) % 360) for x, y, z in points
               if radius < hypot(y - GRIP_REACH, z) < radius + .001]
    for center in (-.023, -.007, .009, .024):
        angles = [angle for x, angle in contact if abs(x - center) < .001]
        assert len(angles) >= 18 and any(angle < 15 for angle in angles) and any(85 < angle < 100 for angle in angles)
        assert any(260 < angle < 290 for angle in angles), "Each digit must curve over the shaft"
    thumb = [angle for x, angle in contact if abs(x + .035) < .001]
    assert len(thumb) >= 10 and min(thumb) < 150 and max(thumb) > 239, "The medial thumb must close underneath"
    return len(contact)


def verify(path, bounds_output=None, grip_bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=19, smooth_skin=True)
    vertices = vertices_by_joint(clip.vertices)
    indexes = clip.indexes
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    phase_order = ("hang", "set", "pull", "top", "lower", "reset")
    phases = metadata["coach"]
    assert tuple(sorted(phases, key=lambda phase: phases[phase]["start"])) == phase_order
    assert all(phase["cue"].strip() for phase in phases.values())
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert phases["hang"]["start"] == 0 and phases["reset"]["start"] < DURATION
    _, prep, pull, hold, release, reset = (round(60 * phases[key]["start"]) for key in phase_order)

    shaft_points = vertices[indexes[BAR]]
    radius = max(hypot(y, z) for _, y, z in shaft_points)
    assert abs(radius - .016) < .0001
    for sign in (-1, 1):
        ends = [point for point in shaft_points if abs(point[0] - sign * .658) < .0001]
        assert len(ends) >= 24 and all(abs(hypot(y, z) - radius) < .0001 for _, y, z in ends)
    rack = clip.asset.model["nodes"][indexes[FRAME]]
    assert rack["extras"]["hide_in_grip_zoom"]
    props = clip.asset.model["meshes"][rack["mesh"]]["primitives"][0]["attributes"]
    station_vertices = clip.asset.accessor(props["POSITION"])
    assert min(y for _, y, _ in station_vertices) == 0
    assert max(y for _, y, _ in station_vertices) > 2.49

    initial = clip.poses[0]
    pelvis_start = initial[indexes["Pelvis"]][0]
    limb_axes_start = {name: tuple(a - b for a, b in zip(initial[indexes[name]][0], pelvis_start, strict=True))
                      for side in "RL" for name in (f"Shin.{side}", f"Shoe.{side}", f"Toe contact.{side}")}
    pelvis_heights, elbow_angles, chin_margins, shoulder_offsets = [], [], [], []
    max_grip_drift = max_grip_gap = 0
    least_shaft_clearance = float("inf")
    faces = mesh_faces(clip)
    grips = {side: grip_faces(clip, faces, indexes[f"Palm.{side}"]) for side in "RL"}
    grip_surface = {face for _, triangles in grips.values() for face in triangles}
    shaft = {index for index, bind in enumerate(clip.skin) if bind[0][0] == indexes[BAR]}
    body_faces = [face for face in faces if face not in grip_surface and not shaft.issuperset(face)]
    body = {index: clip.skin[index] for face in body_faces for index in face}, body_faces
    wrap_vertices = 0
    for side, (points, triangles) in grips.items():
        palm = indexes[f"Palm.{side}"]
        unblended = {index for index, bind in points.items() if len(bind) == 1 and bind[0][0] == palm}
        blended = {index for index, bind in points.items() if len(bind) > 1}
        assert any(unblended.intersection(face) and blended.intersection(face) for face in triangles), (
            f"The weighted wrist and palm surfaces must share a mesh edge on {side}"
        )
        wrap_vertices += verify_wrap(vertices[palm], side, radius)
    max_wrist_bend = max_sway = max_leg_drift = 0
    min_face_gap, min_sole_height = float("inf"), float("inf")

    for frame in range(round(60 * DURATION) + 1):
        pose = clip.asset.sample(clip.tracks, frame / 60)

        def world(name, point=(0, 0, 0)):
            position, rotation = pose[indexes[name]]
            return combine(position, rotate(rotation, point))

        bar = world(BAR)
        assert dist(bar, initial[indexes[BAR]][0]) < .0001, "The rack bar stays still"
        check_body_clearance(body, pose, bar, radius)
        pelvis = world("Pelvis")
        pelvis_heights.append(pelvis[1])
        max_sway = max(max_sway, hypot(pelvis[0] - pelvis_start[0], pelvis[2] - pelvis_start[2]))
        for name, point in limb_axes_start.items():
            relative = tuple(a - b for a, b in zip(world(name), pelvis, strict=True))
            max_leg_drift = max(max_leg_drift, dist(relative, point))

        assert angle_between(pelvis, world("Neck"), world("Head")) > 179.5
        assert angle_between(world("Neck"), world("Head"), world("Head", (0, .185, 0))) > 179.5, "Head stays neutral"
        face = tuple(world("Head", point) for point in vertices[indexes["Head"]])
        chin_margins.append(min(point[1] for point in face) - bar[1] - radius)
        min_face_gap = min(min_face_gap, min(hypot(y - bar[1], z - bar[2]) - radius for _, y, z in face))
        chest = world("Spine", (0, .54, 0))
        pair_angles = []
        for side, sign in (("R", 1), ("L", -1)):
            upper, lower, palm = (f"{joint}.{side}" for joint in ("Upper arm", "Forearm", "Palm"))
            shoulder, elbow, wrist = (world(joint) for joint in (upper, lower, palm))
            assert abs(dist(shoulder, elbow) - .309) < .001
            assert abs(dist(elbow, wrist) - .270) < .001
            assert .17 < abs(elbow[0]) < .30, "Keep the elbows fairly close to their own side"
            anchor = combine(bar, (sign * GRIP_X, 0, 0))
            max_grip_drift = max(max_grip_drift, dist(world(palm, (0, GRIP_REACH, 0)), anchor))
            clearance, gap = shaft_clearance(grips[side], pose, bar, anchor, radius)
            least_shaft_clearance = min(least_shaft_clearance, clearance)
            max_grip_gap = max(max_grip_gap, gap)
            max_wrist_bend = max(max_wrist_bend, 180 - angle_between(elbow, wrist, anchor))
            pair_angles.append(angle_between(shoulder, elbow, wrist))
            hip, knee, ankle = (world(f"{joint}.{side}") for joint in ("Thigh", "Shin", "Shoe"))
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            assert 169 < angle_between(hip, knee, ankle) < 173, "The knees remain long and quiet"
            shoe = f"Toe contact.{side}"
            min_sole_height = min(min_sole_height, min(world(shoe, point)[1] for point in vertices[indexes[shoe]]))
            if side == "R":
                shoulder_offsets.append((shoulder[1] - chest[1], shoulder[2] - chest[2]))
        assert abs(pair_angles[0] - pair_angles[1]) < .05, "Both arms pull together"
        elbow_angles.append(sum(pair_angles) / 2)

    assert .560 < pelvis_heights[hold] - pelvis_heights[0] < .640
    assert pelvis_heights[pull] - pelvis_heights[prep] > .025, "Show the small shoulder set before the main pull"
    assert elbow_angles[prep] - elbow_angles[pull] < 12, "Avoid a sharp elbow bend at the shoulder set"
    assert shoulder_offsets[0][0] - shoulder_offsets[hold][0] > .041
    assert shoulder_offsets[hold][1] - shoulder_offsets[0][1] > .016
    assert all(a <= b + .00001 for a, b in zip(pelvis_heights[prep:hold], pelvis_heights[prep + 1:hold + 1]))
    assert max(pelvis_heights[hold:release + 1]) - min(pelvis_heights[hold:release + 1]) < .0001
    assert all(a >= b - .00001 for a, b in zip(pelvis_heights[release:reset], pelvis_heights[release + 1:reset + 1]))
    assert 160 < elbow_angles[0] < 177 and 32 < elbow_angles[hold] < 55
    assert max_wrist_bend < 14
    assert max_sway < .024 and max_leg_drift < .001 and min_sole_height > .30
    assert .012 < chin_margins[hold] < .055 and min_face_gap > .045
    assert max_grip_drift < .001 and max_grip_gap < .0015
    assert least_shaft_clearance > 0, f"Skinned grip faces cross the bar by {-1000 * least_shaft_clearance:.3f} mm"

    front, side = [rotate(initial[indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[2] > .999 and abs(front[0]) < .005
    assert side[0] < -.97 and .13 < side[2] < .20
    if bounds_output:
        framing = clip.vertices + [(indexes[FRAME], point) for point in station_vertices]
        weighted = [bind for bind in clip.skin if len(bind) > 1]
        bounds = camera_bounds(clip.asset, clip.tracks, framing, indexes, CAMERAS, duration=DURATION, weighted=weighted)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    if grip_bounds_output:
        bar_index = indexes[BAR]
        # Keep the bar and hands in view and leave room for the chin at the
        # rise. The prism uses the stationary shaft as the coordinate origin.
        framing = [(bar_index, (x, y, z)) for x in (-.32, .32) for y in (-.26, .19) for z in (-.29, .245)]
        grip_bindings = [bind for points, _ in grips.values() for bind in points.values()]
        bounds = camera_bounds(clip.asset, clip.tracks, framing, indexes, CAMERAS,
                               duration=DURATION, weighted=grip_bindings)
        grip_bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    compressed_bytes = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed_bytes < 150 * 1024
    return {
        "bytes": clip.asset.bytes,
        "gzipBytes": compressed_bytes,
        "sha256": clip.asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": len(pelvis_heights),
        "maxGripDriftMm": round(1000 * max_grip_drift, 3),
        "maxGripGapMm": round(1000 * max_grip_gap, 3),
        "minimumGripFaceClearanceMm": round(1000 * least_shaft_clearance, 3),
        "wrappedContactVertices": wrap_vertices,
        "barClearanceAtHoldMm": round(1000 * chin_margins[hold], 3),
        "minFaceGapMm": round(1000 * min_face_gap, 3),
        "torsoLiftCm": round(100 * (pelvis_heights[hold] - pelvis_heights[0]), 3),
        "elbowDegreesHang": round(elbow_angles[0], 2),
        "elbowDegreesHold": round(elbow_angles[hold], 2),
        "maxWristBendDegrees": round(max_wrist_bend, 2),
        "maxBodySwayCm": round(100 * max_sway, 3),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    parser.add_argument("--grip-bounds", type=Path, help="Write the optional grip close-up framing")
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds, args.grip_bounds), indent=2))
