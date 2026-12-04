#!/usr/bin/env python3
"""Verify the wall-sit's shoe and wall contacts, joint paths, framing, and loop."""

import argparse
import gzip
import json
from math import dist
from pathlib import Path

from verify_pushup import angle_between, camera_bounds, combine, load_repetition, rotate, rotation_rows, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/wall-sit.glb"
MOTION_ID = "oedb-718"
DURATION = 7.5
WALL = "Wall support panel"
CAMERAS = {"front": "Front · standing", "side": "Side · right"}
PHASES = {"setup": 0.0, "lower": .5, "hold": 2.2, "rise": 5.2, "reset": 7.0}
SAMPLE_RATE = 60


def point_at(pose, joint, point):
    position, rotation = pose[joint]
    return combine(position, rotate(rotation, point))


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION)
    asset, indexes = clip.asset, clip.indexes
    start = clip.poses[0]
    vertices = vertices_by_joint(clip.vertices)
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["exercise_id"] == MOTION_ID
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert metadata["form_source"].startswith("https://www.ohio.edu/wellworks/movement-library")
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())

    wall = indexes[WALL]
    primitive, = asset.model["meshes"][asset.model["nodes"][wall]["mesh"]]["primitives"]
    wall_vertices = asset.accessor(primitive["attributes"]["POSITION"])
    wall_world = [point_at(start, wall, point) for point in wall_vertices]
    main_face = [point for point in wall_world if point[1] > .1]
    wall_x = (min(point[0] for point in wall_world), max(point[0] for point in wall_world))
    wall_top = max(point[1] for point in wall_world)
    plane = min(point[2] for point in main_face)
    assert abs(plane) < .001 and wall_top > 1.65
    assert -.44 < wall_x[0] < -.40 and .40 < wall_x[1] < .44
    assert .07 < max(point[2] for point in main_face) - plane < .08

    def support_points(joint, axis, offset):
        points = ((point, point_at(start, joint, point)) for point in set(vertices[joint]))
        return {point: position for point, position in points if abs(position[axis] - offset) < 1e-5}

    shoes = {}
    for side in "RL":
        joint = indexes[f"Toe contact.{side}"]
        points = support_points(joint, 1, 0)
        heel = [point[0] for point in points if point[1] < -.065]
        forefoot = [point[0] for point in points if point[1] > .045]
        assert len(heel) >= 3 and len(forefoot) >= 3, "Require actual heel and forefoot contact patches"
        assert all(min(patch) < -.015 < .015 < max(patch) for patch in (heel, forefoot))
        shoes[joint] = points

    back = {}
    for name in ("Pelvis", "Spine"):
        joint = indexes[name]
        points = support_points(joint, 2, plane)
        surface = list(points.values())
        assert len(surface) >= 4, f"Require a real wall patch on {name}"
        assert min(point[0] for point in surface) < -.04 < .04 < max(point[0] for point in surface)
        assert max(point[1] for point in surface) - min(point[1] for point in surface) > .07
        back[joint] = points

    lower, hold, rise, reset = (round(SAMPLE_RATE * PHASES[name]) for name in ("lower", "hold", "rise", "reset"))
    held = asset.sample(clip.tracks, hold / SAMPLE_RATE)
    maximum_foot_drift = maximum_wall_gap = maximum_wall_slide_error = maximum_hold_drift = 0
    lowest_vertex = float("inf")
    furthest_wall_vertex = float("-inf")
    maximum_knee_tracking_error = 0
    pelvis_heights, knee_angles = [], []
    for frame in range(round(SAMPLE_RATE * DURATION) + 1):
        pose = asset.sample(clip.tracks, frame / SAMPLE_RATE)
        assert pose[wall] == start[wall], "The wall stays fixed"

        def world(name):
            return pose[indexes[name]][0]

        pelvis, neck, head = [world(name) for name in ("Pelvis", "Neck", "Head")]
        pelvis_heights.append(pelvis[1])
        displacement = pelvis[1] - start[indexes["Pelvis"]][0][1]
        assert abs(pelvis[0]) < .001 and abs(pelvis[2] + .109) < .001
        assert dist(pelvis[::2], neck[::2]) < .001 and angle_between(pelvis, neck, head) > 179.5

        for joint, points in vertices.items():
            position, rotation = pose[joint]
            _, floor_coefficients, wall_coefficients = rotation_rows(rotation)
            ax, ay, az = floor_coefficients
            floor = position[1] + min(ax * x + ay * y + az * z for x, y, z in points)
            ax, ay, az = wall_coefficients
            posterior = position[2] + max(ax * x + ay * y + az * z for x, y, z in points)
            lowest_vertex = min(lowest_vertex, floor)
            furthest_wall_vertex = max(furthest_wall_vertex, posterior)

        for joint, points in shoes.items():
            maximum_foot_drift = max(maximum_foot_drift, *(dist(point_at(pose, joint, p), start_world)
                                                           for p, start_world in points.items()))
        for joint, points in back.items():
            for point, expected in points.items():
                x, y, z = point_at(pose, joint, point)
                assert wall_x[0] < x < wall_x[1] and .1 < y < wall_top
                maximum_wall_gap = max(maximum_wall_gap, abs(z - plane))
                maximum_wall_slide_error = max(maximum_wall_slide_error, dist((x, y - displacement, z), expected))

        bends = []
        for side in "RL":
            hip, knee, ankle = [world(f"{name}.{side}") for name in ("Thigh", "Shin", "Shoe")]
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            foot = rotate(pose[indexes[f"Toe contact.{side}"]][1], (0, 1, 0))
            assert abs(foot[0]) < .001 and abs(foot[1]) < .001 and foot[2] < -.999
            maximum_knee_tracking_error = max(maximum_knee_tracking_error, abs(knee[0] - ankle[0]))
            bends.append(angle_between(hip, knee, ankle))
            if hold <= frame <= rise:
                upper = (hip[0], hip[1] + 1, hip[2])
                assert 89 < bends[-1] < 91 and 89 < angle_between(upper, hip, knee) < 91
                assert abs(hip[1] - knee[1]) < .001, "Thighs are level at the hold"
                assert dist(knee[::2], ankle[::2]) < .001, "Shins are upright at the hold"
        assert abs(bends[0] - bends[1]) < .02
        knee_angles.append(bends[0])
        if hold <= frame <= rise:
            maximum_hold_drift = max(maximum_hold_drift, *(dist(pose[joint][0], held[joint][0]) for joint in clip.joints))
            assert all(abs(sum(a * b for a, b in zip(pose[joint][1], held[joint][1], strict=True))) > .99999
                       for joint in clip.joints)

    assert .27 < pelvis_heights[0] - pelvis_heights[hold] < .29
    assert 164 < knee_angles[0] < 170
    assert maximum_foot_drift < .001 and maximum_knee_tracking_error < .001
    assert maximum_wall_gap < .001 and maximum_wall_slide_error < .001 and maximum_hold_drift < .002
    assert lowest_vertex > -.001 and furthest_wall_vertex <= plane + .001
    for series in (pelvis_heights, knee_angles):
        assert all(a >= b - .001 for a, b in zip(series[lower:hold], series[lower + 1:hold + 1]))
        assert all(a <= b + .001 for a, b in zip(series[rise:reset], series[rise + 1:reset + 1]))

    assert [camera["name"] for camera in asset.model["cameras"]][:2] == list(CAMERAS.values())
    front, side = [rotate(start[indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[2] > .999 and abs(front[1]) < .001
    assert side[0] < -.999 and abs(side[1]) < .001
    if bounds_output:
        bounds = camera_bounds(asset, clip.tracks, clip.vertices + [(wall, point) for point in wall_vertices], indexes,
                               CAMERAS, duration=DURATION)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")

    compressed_size = len(gzip.compress(path.read_bytes(), mtime=0))
    assert compressed_size < 150 * 1024
    return {
        "bytes": clip.asset.bytes,
        "gzipBytes": compressed_size,
        "sha256": clip.asset.digest,
        "animationSamples": len(clip.poses),
        "contactSamples": len(pelvis_heights),
        "footContactDriftMm": round(1000 * maximum_foot_drift, 3),
        "wallGapMm": round(1000 * maximum_wall_gap, 3),
        "wallSlideErrorMm": round(1000 * maximum_wall_slide_error, 3),
        "holdDriftMm": round(1000 * maximum_hold_drift, 3),
        "pelvisDropMm": round(1000 * (pelvis_heights[0] - pelvis_heights[hold]), 3),
        "holdKneeAngleDegrees": round(knee_angles[hold], 2),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
