#!/usr/bin/env python3
"""Verify the looping right shoulder inward press model and calculate its camera bounds."""

import argparse
import json
from dataclasses import dataclass
from math import ceil, dist, hypot, isclose
from pathlib import Path

from verify_kettlebell_swing import cross, difference, dot
from verify_pushup import (
    angle_between,
    camera_bounds,
    combine,
    contact_clearance,
    load_repetition,
    rotate,
    skin_point,
)

DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/shoulder-internal-rotation-hold.glb"
MOTION_ID = "shoulder-internal-rotation-hold"
EFFORT_GEOMETRY = Path(__file__).with_name("shoulder-effort-geometry.json")
DURATION, FPS = 7.30, 30
CONTACTS = ("Toe contact.R", "Toe contact.L")
CAMERAS = {"front": "Front · shoulder setup", "side": "Side · right", "extra": "Three-quarter · right"}
CAMERA_AIMS = (
    ((0, 1.31, -3.1), (0, 1.31, 0)),
    ((3, 1.78, -1.30), (0, 1.38, -.11)),
    ((2.37, 1.48, -2.18), (0, 1.31, -.11)),
)


def verify_camera_views(clip):
    model = clip.asset.model
    origin = (0, 0, 0)
    for index, (name, (position, target)) in enumerate(zip(CAMERAS.values(), CAMERA_AIMS, strict=True)):
        node = clip.indexes[name]
        camera = model["cameras"][index]
        assert camera["name"] == name and model["nodes"][node]["camera"] == index
        assert all(animated_node != node for animated_node, _ in clip.tracks)
        translation, orientation = clip.poses[0][node]
        assert dist(translation, position) < .00001
        direction = tuple(end - start for end, start in zip(target, position, strict=True))
        distance = dist(direction, origin)
        expected = tuple(value / distance for value in direction)
        assert dist(rotate(orientation, (0, 0, -1)), expected) < .00001
        assert rotate(orientation, (0, 1, 0))[1] > .98
        near, far = (camera["orthographic"][key] for key in ("znear", "zfar"))
        assert near + 1 < distance < far - 1


def palm_triangles(clip, pose, name):
    joint = clip.indexes[name]
    primitive = clip.asset.model["meshes"][0]["primitives"][0]
    indices = [index for index, in clip.asset.accessor(primitive["indices"])]
    positions = {index: skin_point(bind, pose) for index, bind in enumerate(clip.skin)
                 if len(bind) == 1 and bind[0][0] == joint}
    triangles = []
    for offset in range(0, len(indices), 3):
        indexes = indices[offset:offset + 3]
        if all(index in positions for index in indexes):
            triangles.append(tuple(positions[index] for index in indexes))
    return triangles


def sample_lateral_surfaces(triangles, spacing=.002):
    # Sweep rays parallel to global X, recording the two outermost skinned surfaces.
    # This examines triangular faces rather than merely comparing wrist positions.
    samples = {}
    for a, b, c in triangles:
        uy, uz = b[1] - a[1], b[2] - a[2]
        vy, vz = c[1] - a[1], c[2] - a[2]
        area = uy * vz - uz * vy
        if abs(area) < 1e-10:
            continue
        for i in range(ceil(min(a[1], b[1], c[1]) / spacing), 1 + int(max(a[1], b[1], c[1]) / spacing)):
            for j in range(ceil(min(a[2], b[2], c[2]) / spacing), 1 + int(max(a[2], b[2], c[2]) / spacing)):
                y, z = i * spacing - a[1], j * spacing - a[2]
                u, v = (y * vz - z * vy) / area, (z * uy - y * uz) / area
                if min(u, v, 1 - u - v) < -1e-6:
                    continue
                x = a[0] + u * (b[0] - a[0]) + v * (c[0] - a[0])
                lo, hi = samples.get((i, j), (x, x))
                samples[i, j] = min(lo, x), max(hi, x)
    return samples


@dataclass(frozen=True)
class ProjectedFace:
    outline: tuple
    bounds: tuple
    depth_coefficients: tuple

    def depth(self, point):
        x, dy, dz = self.depth_coefficients
        y, z = point
        oy, oz = self.outline[0]
        return x + (y - oy) * dy + (z - oz) * dz


def project_faces(triangles):
    faces = []
    for a, b, c in triangles:
        cross = (b[1] - a[1]) * (c[2] - a[2]) - (c[1] - a[1]) * (b[2] - a[2])
        if abs(cross) < 1e-11:
            continue
        if cross < 0:
            b, c, cross = c, b, -cross
        ax, ay, az = a
        bx, by, bz = b
        cx, cy, cz = c
        dx_dy = ((bx - ax) * (cz - az) - (cx - ax) * (bz - az)) / cross
        dx_dz = ((by - ay) * (cx - ax) - (cy - ay) * (bx - ax)) / cross
        outline = ((ay, az), (by, bz), (cy, cz))
        bounds = tuple((min(axes), max(axes)) for axes in zip(a, b, c, strict=True))
        faces.append(ProjectedFace(outline, bounds, (ax, dx_dy, dx_dz)))
    return faces


def overlap_polygon(outline, clip):
    # The triangles' common projection is convex. Clip to each of the three
    # half-planes, including points exactly on a projected edge.
    polygon = list(outline)
    for first, last in zip(clip, (*clip[1:], clip[0]), strict=True):
        if not polygon:
            break
        y, z = first
        dy, dz = last[0] - y, last[1] - z
        points, polygon = polygon, []
        previous = points[-1]
        last_side = dy * (previous[1] - z) - dz * (previous[0] - y)
        for point in points:
            side = dy * (point[1] - z) - dz * (point[0] - y)
            if (side >= 0) != (last_side >= 0):
                fraction = last_side / (last_side - side)
                polygon.append(tuple(a + (b - a) * fraction for a, b in zip(previous, point, strict=True)))
            if side >= 0:
                polygon.append(point)
            previous, last_side = point, side
    return polygon


def measured_palm_gap(left_faces, right_faces):
    gap = float("inf")
    for left in left_faces:
        (_, left_x), (left_low_y, left_high_y), (left_low_z, left_high_z) = left.bounds
        for right in right_faces:
            (right_x, _), (right_low_y, right_high_y), (right_low_z, right_high_z) = right.bounds
            if (right_x - left_x >= gap or left_high_y < right_low_y or right_high_y < left_low_y
                    or left_high_z < right_low_z or right_high_z < left_low_z):
                continue
            # Depth is affine inside each face. Its nearest separation is at a
            # vertex of the common polygon, even when it lies between scan rays.
            for point in overlap_polygon(left.outline, right.outline):
                gap = min(gap, right.depth(point) - left.depth(point))
    return gap


def verify_effort_geometry(clip, pose):
    """Tie both arrows to the center of the actual opposed palm contact patch.

    The stored coordinates are joint-local so the viewer follows each palm.
    Each reference surface is selected by the nearest ray to the centroid
    of the shared patch where the two palm meshes come within 3 mm.
    """
    spacing = .0005
    left, right = (sample_lateral_surfaces(palm_triangles(clip, pose, f"Palm.{side}"), spacing) for side in "LR")
    touching = {ray for ray in left.keys() & right.keys() if 0 <= right[ray][0] - left[ray][1] <= .003}
    area = len(touching) * spacing ** 2
    assert area > .00010, ("The effort arrows should originate at a broad contact region", area)
    centroid = tuple(sum(axis) / len(touching) for axis in zip(*touching, strict=True))
    ray = min(touching, key=lambda point: (dist(point, centroid), point))
    y, z = (axis * spacing for axis in ray)
    true_anchors = {"leftPalm": (left[ray][1], y, z), "rightPalm": (right[ray][0], y, z)}
    gap = dist(*true_anchors.values())
    assert 0 < gap < .003

    anchors = json.loads(EFFORT_GEOMETRY.read_text())
    assert anchors.keys() == true_anchors.keys()
    for key, side in (("rightPalm", "R"), ("leftPalm", "L")):
        position, rotation = pose[clip.indexes[f"Palm.{side}"]]
        anchor = combine(position, rotate(rotation, anchors[key]))
        assert dist(anchor, true_anchors[key]) < .00005, (key, "Keep the anchor on the pad of the measured contact", anchor)

    shoulder, elbow, wrist = (pose[clip.indexes[f"{name}.R"]][0] for name in ("Upper arm", "Forearm", "Palm"))
    tangent = cross(difference(elbow, shoulder), difference(wrist, elbow))
    if tangent[0] > 0:
        tangent = tuple(-value for value in tangent)
    inward = rotate(pose[clip.indexes["Palm.R"]][1], (0, 0, -1))
    alignment = dot(tangent, inward) / hypot(*tangent)
    assert inward[0] < -.8 and alignment > .998, "The right palm normal should point in the direction of inward rotation"

    projections = {}
    for key, name in CAMERAS.items():
        rotation = pose[clip.indexes[name]][1]
        screen_axes = (rotate(rotation, axis) for axis in ((1, 0, 0), (0, 1, 0)))
        projections[key] = hypot(*(dot(inward, axis) for axis in screen_axes))
    assert projections["front"] > .8, "Front clearly shows the direction of effort"
    assert projections["side"] < .20 and projections["extra"] < .32, "Profile and oblique views are nearly end-on"
    return {"contactAnchorGapMm": round(1000 * gap, 3), "nearContactPatchMm2": round(1_000_000 * area, 2),
            "inwardDirectionAlignment": round(alignment, 7),
            "viewProjectionRatio": {key: round(value, 4) for key, value in projections.items()}}


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True, frame_rate=FPS)
    verify_camera_views(clip)
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    phases = metadata["coach"]
    assert {key: value["start"] for key, value in phases.items()} == {
        "setup": 0, "approach": .35, "hold": 1.15, "release": 6.15, "reset": 6.95,
    }
    hold_duration = phases["release"]["start"] - phases["hold"]["start"]
    assert isclose(hold_duration, 5, abs_tol=1e-8), "Demonstrate the full five-second inward hold"
    assert all(phase["cue"].strip() for phase in phases.values())

    start = clip.poses[0]
    frames_in_hold = [pose for frame, pose in enumerate(clip.poses)
                      if phases["hold"]["start"] <= frame / FPS <= phases["release"]["start"]]
    hold = frames_in_hold[0]
    middle_of_hold = (phases["hold"]["start"] + phases["release"]["start"]) / 2
    effort_geometry = verify_effort_geometry(clip, clip.asset.sample(clip.tracks, middle_of_hold))
    stable = [clip.indexes[name] for name in ("Pelvis", "Spine", "Neck", "Head", "Upper arm.R", "Forearm.R", "Palm.R")]
    hold_drift = 0
    for pose in clip.poses:
        for joint in stable:
            hold_drift = max(hold_drift, dist(start[joint][0], pose[joint][0]))
            assert abs(sum(a * b for a, b in zip(start[joint][1], pose[joint][1]))) > .99999
    assert hold_drift < .001, "The working shoulder, elbow, forearm, wrist, and torso must stay still"

    def arm(pose, side):
        return tuple(pose[clip.indexes[f"{name}.{side}"]][0] for name in ("Upper arm", "Forearm", "Palm"))

    for pose in clip.poses:
        for side in "LR":
            shoulder, elbow, wrist = arm(pose, side)
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .27) < .001
    shoulder, elbow, wrist = arm(hold, "R")
    angle = angle_between(shoulder, elbow, wrist)
    assert 85 < angle < 95
    assert angle_between(combine(shoulder, (0, -1, 0)), shoulder, elbow) < 8, "Right upper arm lifts from the ribs"
    face = rotate(hold[clip.indexes["Palm.R"]][1], (0, 0, -1))
    assert face[0] < -.8, "The right palm should face inward"

    support_indices = [clip.indexes[f"{name}.L"] for name in ("Upper arm", "Forearm", "Palm")]
    support_travel = dist(arm(start, "L")[2], arm(hold, "L")[2])
    assert support_travel > .08
    for pose in frames_in_hold:
        for joint in support_indices:
            assert dist(hold[joint][0], pose[joint][0]) < .001
            assert abs(sum(a * b for a, b in zip(hold[joint][1], pose[joint][1]))) > .99999
    lower_body = {clip.indexes[f"{name}.{side}"]
                  for name in ("Thigh", "Shin", "Shoe", "Toe contact") for side in "RL"}
    right_triangles = palm_triangles(clip, hold, "Palm.R")
    right_faces = project_faces(right_triangles)
    left_triangles = palm_triangles(clip, hold, "Palm.L")
    gap = measured_palm_gap(project_faces(left_triangles), right_faces)
    assert 0 <= gap < .004, f"Palms should make contact without crossing. Measured gap: {gap * 1000:.2f} mm"
    start_faces = project_faces(palm_triangles(clip, start, "Palm.L"))
    start_gap = measured_palm_gap(start_faces, right_faces)
    assert start_gap > .08, "The supporting palm should visibly release between holds"
    closest_during_loop = min(start_gap, gap)
    for frame in range(1, round(DURATION * 60)):
        seconds = frame / 60
        closing = phases["approach"]["start"] < seconds < phases["hold"]["start"]
        opening = phases["release"]["start"] < seconds < phases["reset"]["start"]
        if not (closing or opening):
            continue
        pose = clip.asset.sample(clip.tracks, seconds)
        left_faces = project_faces(palm_triangles(clip, pose, "Palm.L"))
        closest_during_loop = min(closest_during_loop, measured_palm_gap(left_faces, right_faces))
    assert closest_during_loop >= 0, f"Palm meshes intersect in the loop by {-1000 * closest_during_loop:.2f} mm"

    left_scan = sample_lateral_surfaces(left_triangles, .001)
    right_scan = sample_lateral_surfaces(right_triangles, .001)
    near_contact = sum(right_scan[key][0] - left_scan[key][1] <= .003 for key in left_scan.keys() & right_scan.keys())
    assert near_contact >= 5, "Contact should cover a small pad rather than just touching an edge"
    blended_arm_vertices = sum(len(bind) > 1 and all(joint not in lower_body for joint, _, _ in bind)
                               for bind in clip.skin)
    assert blended_arm_vertices >= 300


    front, side, three_quarter = [rotate(hold[clip.indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[2] > .999 and side[0] < -.90, "Expected true front and a slightly raised right profile"
    assert three_quarter[0] < -.60 and three_quarter[2] > .55, "Frame the contact from the right and front"
    drift, floor = contact_clearance(clip, CONTACTS)
    # Include the hands and elbows in every view of the swept upper-body crop.
    cutoff = min(arm(pose, side)[1][1] for pose in clip.poses for side in "RL") - .075
    upper_arms = {clip.indexes[f"{name}.{side}"]
                  for name in ("Upper arm", "Forearm", "Palm") for side in "RL"}
    upper_body = [bind for bind in clip.skin if all(joint not in lower_body for joint, _, _ in bind)
                  and (any(joint in upper_arms for joint, _, _ in bind) or skin_point(bind, start)[1] > cutoff)]
    cropped = [bind[0][:2] for bind in upper_body if len(bind) == 1]
    weighted = [bind for bind in upper_body if len(bind) > 1]
    bounds = camera_bounds(clip.asset, clip.tracks, cropped, clip.indexes, CAMERAS,
                           duration=DURATION, weighted=weighted)
    minimum_clearance = min(value for frame in bounds.values() for value in (
        frame["left"] + .34, .34 - frame["right"], frame["bottom"] + .50, .50 - frame["top"],
    ))
    assert minimum_clearance > .035, "Keep the hands and upper body inside all three camera envelopes"
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": clip.asset.bytes,
        "sha256": clip.asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "holdSeconds": hold_duration,
        "effortGeometry": effort_geometry,
        "minimumCameraClearanceMm": round(1000 * minimum_clearance, 3),
        "rightElbowDegrees": round(angle, 2),
        "palmGapMm": round(1000 * gap, 3),
        "releasedPalmGapMm": round(1000 * start_gap, 3),
        "minimumLoopPalmGapMm": round(1000 * closest_during_loop, 3),
        "nearContactAreaMm2": near_contact,
        "upperBodyWeightedVertices": blended_arm_vertices,
        "rightArmAndTorsoDriftMm": round(1000 * hold_drift, 3),
        "leftWristApproachMm": round(1000 * support_travel, 3),
        "footAnchorDriftMm": round(1000 * drift, 3),
        "greatestSoleClearanceMm": round(1000 * floor, 3),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
