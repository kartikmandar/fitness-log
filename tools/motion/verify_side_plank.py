#!/usr/bin/env python3
"""Verify left side plank contacts, alignment, framing, and playback phases from the GLB."""

import argparse
import gzip
import json
from math import dist, isclose
from pathlib import Path

from verify_pushup import angle_between, camera_bounds, combine, load_repetition, rotate, rotation_rows, skin_point, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/side-plank.glb"
MOTION_ID = "oedb-580"
DURATION = 6.5
SAMPLE_RATE = 60
CAMERAS = {
    "front": "Front · elevated three-quarter", "side": "Side · level", "extra": "Overhead · landscape contact review"
}
CONTACTS = ("Forearm.L", "Palm.L", "Toe contact.L")


def midpoint(first, second):
    return tuple((left + right) / 2 for left, right in zip(first, second, strict=True))


def projected_contact_area(clip, joint, contact):
    primitive = clip.asset.model["meshes"][0]["primitives"][0]
    indices = [index for index, in clip.asset.accessor(primitive["indices"])]
    points = {index: contact[bind[0][1]] for index, bind in enumerate(clip.skin)
              if len(bind) == 1 and bind[0][0] == joint and bind[0][1] in contact}
    area = 0
    for offset in range(0, len(indices), 3):
        face = indices[offset:offset + 3]
        if all(index in points for index in face):
            a, b, c = (points[index] for index in face)
            area += abs((b[0] - a[0]) * (c[2] - a[2]) - (c[0] - a[0]) * (b[2] - a[2])) / 2
    return area


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True)
    asset, indexes = clip.asset, clip.indexes
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["exercise_id"] == MOTION_ID and metadata["working_side"] == "left"
    assert metadata["form_review"] == "Source-referenced original form illustration"
    phases = metadata["coach"]
    assert sorted(phases, key=lambda phase: phases[phase]["start"]) == ["setup", "lift", "hold", "lower", "reset"]
    assert phases["setup"]["start"] == 0 and all(phase["cue"].strip() for phase in phases.values())
    assert isclose(phases["lower"]["start"] - phases["hold"]["start"], 2.5, abs_tol=.0001)

    start = clip.poses[0]
    mat = indexes["Exercise mat"]
    primitive, = asset.model["meshes"][asset.model["nodes"][mat]["mesh"]]["primitives"]
    mat_points = asset.accessor(primitive["attributes"]["POSITION"])
    mat_x, mat_y, mat_z = zip(*mat_points)
    assert max(mat_y) == 0 and -.02 < min(mat_y) < -.01
    vertices = vertices_by_joint(clip.vertices)
    supports = {}
    for name in CONTACTS:
        joint = indexes[name]
        position, rotation = start[joint]
        points = {point for point in vertices[joint] if abs(combine(position, rotate(rotation, point))[1]) < .0006}
        assert len(points) >= 3, f"Require a real surface contact patch for {name}"
        supports[joint] = {point: combine(position, rotate(rotation, point)) for point in points}

    forearm_patch = supports[indexes["Forearm.L"]]
    forearm_length = max(p[1] for p in forearm_patch) - min(p[1] for p in forearm_patch)
    forearm_width = max(p[0] for p in forearm_patch) - min(p[0] for p in forearm_patch)
    forearm_area = projected_contact_area(clip, indexes["Forearm.L"], forearm_patch)
    assert forearm_length > .13 and forearm_width > .015 and forearm_area > .004, (
        "Supporting forearm needs a broad surface contact"
    )

    blended = [bind for bind in clip.skin if len(bind) > 1]
    for side in "RL":
        pairs = (("Spine", f"Upper arm.{side}"), (f"Upper arm.{side}", f"Forearm.{side}"),
                 ("Pelvis", f"Thigh.{side}"), (f"Thigh.{side}", f"Shin.{side}"),
                 (f"Shin.{side}", f"Shoe.{side}"))
        for first, last in pairs:
            pair = {indexes[first], indexes[last]}
            assert sum({j for j, _, _ in bind} == pair for bind in blended) >= 30, (first, last)

    feet = {}
    for side in "RL":
        joint = indexes[f"Toe contact.{side}"]
        position, rotation = start[joint]
        feet[side] = [combine(position, rotate(rotation, point)) for point in vertices[joint]]
    upper_edge = [point for point in feet["L"] if point[1] > .094]
    lower_edge = [point for point in feet["R"] if point[1] < .112]
    stacked_gap = min(dist(left, right) for left in upper_edge for right in lower_edge)
    assert stacked_gap < .010, "The top shoe should remain stacked on the bottom shoe."

    lift, hold, lower, reset = (round(SAMPLE_RATE * phases[name]["start"])
                                for name in ("lift", "hold", "lower", "reset"))
    pose_at_hold = asset.sample(clip.tracks, hold / SAMPLE_RATE)
    held_fabric = [skin_point(bind, pose_at_hold) for bind in blended]
    measured_hips = []
    floor_clearance = float("inf")
    support_drift = hold_drift = shoulder_offset = held_fabric_drift = 0
    fabric_clearance = float("inf")
    for frame in range(round(SAMPLE_RATE * DURATION) + 1):
        pose = asset.sample(clip.tracks, frame / SAMPLE_RATE)
        assert pose[mat] == start[mat]

        def world(name):
            return pose[indexes[name]][0]

        heights = {}
        for joint, points in vertices.items():
            origin, rotation = pose[joint]
            row = rotation_rows(rotation)[1]
            heights[joint] = origin[1] + min(sum(a * b for a, b in zip(row, point)) for point in points)
        fabric = [skin_point(bind, pose) for bind in blended]
        fabric_clearance = min(fabric_clearance, *(point[1] for point in fabric))
        floor_clearance = min(floor_clearance, fabric_clearance, *heights.values())
        assert floor_clearance > -.001, f"Mesh crosses the mat at frame {frame}."
        if frame <= lift or frame >= reset:
            assert abs(heights[indexes["Pelvis"]]) < .003, "The left hip should rest on the mat at setup and return."

        for joint, anchors in supports.items():
            origin, rotation = pose[joint]
            for point, expected in anchors.items():
                contact = combine(origin, rotate(rotation, point))
                support_drift = max(support_drift, dist(contact, expected))
                assert min(mat_x) < contact[0] < max(mat_x) and min(mat_z) < contact[2] < max(mat_z)
        for side in "RL":
            shoe = indexes[f"Toe contact.{side}"]
            assert dist(pose[shoe][0], start[shoe][0]) < .001
            assert abs(sum(first * second for first, second in zip(pose[shoe][1], start[shoe][1], strict=True))) > .99999
            hip, knee, ankle = (world(f"{name}.{side}") for name in ("Thigh", "Shin", "Shoe"))
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            if hold <= frame <= lower:
                assert 171 < angle_between(hip, knee, ankle) < 180

        pelvis = world("Pelvis")
        measured_hips.append(pelvis[1])
        if hold <= frame <= lower:
            held_fabric_drift = max(held_fabric_drift, *(dist(a, b) for a, b in zip(fabric, held_fabric, strict=True)))
            hold_drift = max(hold_drift, *(dist(pose[joint][0], pose_at_hold[joint][0]) for joint in clip.joints))
            left, right = world("Upper arm.L"), world("Upper arm.R")
            shoulder_center = midpoint(left, right)
            ankle_center = midpoint(world("Shoe.L"), world("Shoe.R"))
            elbow = world("Forearm.L")
            shoulder_offset = max(shoulder_offset, dist(elbow[::2], left[::2]))
            assert 89 < angle_between(left, elbow, world("Palm.L")) < 91
            assert angle_between(world("Head"), shoulder_center, pelvis) > 179.5
            assert angle_between(shoulder_center, pelvis, ankle_center) > 179.5
            assert right[1] - left[1] > .31 and abs(right[0] - left[0]) < .001

    assert support_drift < .001 and shoulder_offset < .002 and hold_drift < .002 and held_fabric_drift < .002
    assert .15 < measured_hips[hold] - measured_hips[0] < .18
    assert all(first <= second + .0001 for first, second in zip(measured_hips[lift:hold], measured_hips[lift + 1:hold + 1]))
    assert all(first >= second - .0001 for first, second in zip(measured_hips[lower:reset], measured_hips[lower + 1:reset + 1]))
    assert [camera["name"] for camera in asset.model["cameras"]] == list(CAMERAS.values())
    front, side, overhead = [rotate(start[indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[0] < -.70 and front[1] < -.35 and abs(front[2]) > .20
    assert side[0] < -.999 and abs(side[1]) < .001 and abs(side[2]) < .001
    assert overhead[1] < -.999 and abs(overhead[0]) < .001 and abs(overhead[2]) < .001
    assert rotate(start[indexes[CAMERAS["extra"]]][1], (1, 0, 0))[2] < -.999, "Frame head to heels horizontally"

    if bounds_output:
        bounds = camera_bounds(asset, clip.tracks, clip.vertices + [(mat, point) for point in mat_points], indexes,
                               CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    compressed_size = len(gzip.compress(path.read_bytes(), mtime=0))
    assert compressed_size < 150 * 1024
    return {
        "bytes": clip.asset.bytes,
        "gzipBytes": compressed_size,
        "sha256": clip.asset.digest,
        "animationSamples": len(clip.poses),
        "contactSamples": len(measured_hips),
        "contactDriftMm": round(1000 * support_drift, 3),
        "forearmContactLengthMm": round(1000 * forearm_length, 2),
        "forearmContactWidthMm": round(1000 * forearm_width, 2),
        "forearmContactAreaMm2": round(1_000_000 * forearm_area, 1),
        "weightedVertices": len(blended),
        "weightedHoldDriftMm": round(1000 * held_fabric_drift, 3),
        "weightedFabricClearanceMm": round(1000 * fabric_clearance, 3),
        "stackedFootSurfaceGapMm": round(1000 * stacked_gap, 3),
        "minimumMatClearanceMm": round(1000 * floor_clearance, 3),
        "shoulderOverElbowOffsetMm": round(1000 * shoulder_offset, 3),
        "holdDriftMm": round(1000 * hold_drift, 3),
        "pelvisRiseMm": round(1000 * (measured_hips[hold] - measured_hips[0]), 3),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
