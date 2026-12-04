#!/usr/bin/env python3
"""Verify the exported Hanging Leg Raise, bar contacts, and instructional views."""

import argparse
import gzip
from itertools import pairwise
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_chin_up import bar_geometry
from verify_dumbbell_bench_press import world
from verify_hanging_knee_raise import (
    ARM, CAMERAS, LEG, SIDES, ray_crosses_box, relative_pelvis_angle, stable_hang, station_boxes,
    verify_cameras, verify_grip_and_bar_clearance, verify_lower_surfaces, verify_station,
)
from verify_hinge import verify_hinge_skin
from verify_machine_chest_press import local_point
from verify_pull_up import BAR, FRAME, grip_faces, mesh_faces
from verify_pushup import angle_between, load_repetition, rotate, skin_point, vertices_by_joint
from verify_reverse_crunch import mm


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/hanging-leg-raise.glb"
MOTION_ID = "oedb-283"
DURATION, FPS = 5.2, 60
PHASES = {"hang": 0, "raise": .50, "hold": 2.10, "lower": 2.65, "reset": 4.70}


def dot(left, right):
    return sum(a * b for a, b in zip(left, right, strict=True))


def verify_straight_repetition(clip, poses, legs):
    raise_at, hold, lower, reset = (round(PHASES[name] * FPS) for name in ("raise", "hold", "lower", "reset"))
    ids = clip.indexes
    start = poses[0]
    pelvis, spine = (ids[name] for name in ("Pelvis", "Spine"))
    lumbar_pitch = [relative_pelvis_angle(pose, pelvis, spine) for pose in poses]
    maximum_pitch = max(abs(pitch - lumbar_pitch[0]) for pitch in lumbar_pitch)
    torso_up = rotate(start[spine][1], (0, 1, 0))
    assert torso_up[1] > .985 and maximum_pitch < 12, "Keep the torso upright with a quiet pelvis"
    paths = {side: [tuple(world(pose, joint) for joint in joints) for pose in poses] for side, joints in legs.items()}
    mirror_error = max(dist(right, (-left[0], left[1], left[2]))
                       for right_pose, left_pose in zip(paths["R"], paths["L"], strict=True)
                       for right, left in zip(right_pose, left_pose, strict=True))
    assert mirror_error < .004, "Both legs rise together"

    sides = {}
    for side, samples in paths.items():
        knees, ankles, leg_pitch, relative_heights, foot_path = [], [], [], [], []
        for pose, (hip, knee, ankle, _) in zip(poses, samples, strict=True):
            assert abs(dist(hip, knee) - .395) < .003 and abs(dist(knee, ankle) - .365) < .003
            knees.append(angle_between(hip, knee, ankle))
            toe_direction = rotate(pose[legs[side][-1]][1], (0, 1, 0))
            toe = tuple(base + vector for base, vector in zip(ankle, toe_direction, strict=True))
            ankles.append(angle_between(knee, ankle, toe))
            # glTF uses negative Z in front of this avatar.
            leg_pitch.append(degrees(atan2(ankle[1] - hip[1], hip[2] - ankle[2])))
            relative_heights.append(ankle[1] - hip[1])
            foot_path.append(ankle)
        assert 170 < min(knees) <= max(knees) <= 180 and max(knees) - min(knees) < 6, (
            side, "Both knees remain long through the whole lift", min(knees), max(knees))
        assert 90 < min(ankles) <= max(ankles) < 125 and max(ankles) - min(ankles) < 14, (
            side, "The shoe turns with the shin at a natural ankle angle", min(ankles), max(ankles))
        assert -96 < leg_pitch[0] < -75 and abs(leg_pitch[hold]) < 7, (
            side, "Rise from a vertical hang to near-horizontal", leg_pitch[0], leg_pitch[hold])
        assert abs(relative_heights[hold]) < .085 and samples[hold][0][2] - foot_path[hold][2] > .71
        assert relative_heights[hold] - relative_heights[0] > .65, "Show the full, distinct hip flexion"
        assert min(last - first for first, last in pairwise(leg_pitch[raise_at:hold + 1])) > -.15
        assert max(last - first for first, last in pairwise(leg_pitch[lower:reset + 1])) < .15

        hold_drift = max(dist(point, foot_path[hold]) for point in foot_path[hold:lower + 1])
        hang_drift = max(dist(point, foot_path[0]) for point in (*foot_path[:raise_at + 1], *foot_path[reset:]))
        rear_overshoot = max(point[2] - foot_path[0][2] for point in foot_path)
        assert max(hold_drift, hang_drift) < .003 and rear_overshoot < .009, (
            side, "Hold briefly and return to a still hang without a backward swing")
        rise_speed = max(dist(a, b) * FPS for a, b in pairwise(foot_path[raise_at:hold + 1]))
        lower_speed = max(dist(a, b) * FPS for a, b in pairwise(foot_path[lower:reset + 1]))
        assert lower_speed < min(1.40, 1.02 * rise_speed) and rise_speed < 1.65, (
            side, "Return under control", rise_speed, lower_speed)
        sides[side] = {
            "kneeAnglesDegrees": [round(angle, 3) for angle in (min(knees), max(knees))],
            "ankleAnglesDegrees": [round(angle, 3) for angle in (min(ankles), max(ankles))],
            "hangAndHoldPitchDegrees": [round(leg_pitch[index], 3) for index in (0, hold)],
            "ankleHeightRelativeToHipAtHoldMm": mm(relative_heights[hold]),
            "ankleLiftMm": mm(foot_path[hold][1] - foot_path[0][1]),
            "holdDriftMm": mm(hold_drift), "settledHangDriftMm": mm(hang_drift),
            "maximumRearwardAnkleOvershootMm": mm(rear_overshoot),
            "peakRiseAndLowerSpeedsMps": [round(speed, 3) for speed in (rise_speed, lower_speed)],
        }
    return {"legs": sides, "maximumMirrorErrorMm": mm(mirror_error), "maximumPelvisPitchDegrees": round(maximum_pitch, 3)}


def fixture_visibility(clip, poses, faces, arms, legs, rack_members):
    """Trace rays from actual grips and shoes toward each orthographic camera."""
    ids = clip.indexes
    rack = ids[FRAME]
    grips = {side: tuple(grip_faces(clip, faces, arms[side][-1])[0].values()) for side in SIDES}
    shoes = {side: [bind for bind in clip.skin if all(joint in legs[side][-2:] for joint, _, _ in bind)] for side in SIDES}
    assert min(len(points) for points in grips.values()) > 120 and min(len(points) for points in shoes.values()) > 25
    active_frames = tuple(range(0, len(poses), 3))
    shoe_points = {frame: [skin_point(bind, poses[frame]) for side in SIDES for bind in shoes[side]] for frame in active_frames}
    grip_points = [skin_point(bind, poses[0]) for side in SIDES for bind in grips[side]]

    results = {}
    for view, name in CAMERAS.items():
        camera = ids[name]
        model = clip.asset.model
        projection = model["cameras"][model["nodes"][camera]["camera"]]["orthographic"]
        pose = poses[0]
        camera_center, camera_rotation = pose[camera]
        right, up, look = (rotate(camera_rotation, axis) for axis in ((1, 0, 0), (0, 1, 0), (0, 0, -1)))
        backwards = local_point(pose, rack, tuple(base - direction for base, direction in zip(pose[rack][0], look, strict=True)))

        def verify_rays(points, region, frame):
            for point in points:
                offset = tuple(point_value - center for point_value, center in zip(point, camera_center, strict=True))
                depth = dot(offset, look)
                assert projection["znear"] < depth < projection["zfar"], (view, region, frame / FPS)
                start = local_point(pose, rack, point)
                assert not any(ray_crosses_box(start, backwards, depth - projection["znear"], member) for member in rack_members), (
                    view, "A fixture member hides an exported surface", region, frame / FPS)
            return len(points)

        hand_rays = verify_rays(grip_points, "grip", 0)
        foot_rays = sum(verify_rays(points, "shoe", frame) for frame, points in shoe_points.items())
        start, hold = (world(poses[frame], legs["R"][2]) for frame in (0, round(PHASES["hold"] * FPS)))
        travel = tuple(end - begin for begin, end in zip(start, hold, strict=True))
        screen_travel = hypot(dot(travel, right), dot(travel, up))
        minimum_screen_travel = {"front": .55, "side": .90, "extra": .74}[view]
        assert screen_travel > minimum_screen_travel and dot(travel, up) > .54, (view, "The foot lift must read in every view")
        if view in ("front", "extra"):
            for side_pair, index, minimum_gap in ((arms, -1, .31), (legs, 2, .065)):
                a, b = (world(pose, side_pair[side][index]) for side in SIDES)
                assert abs(dot(tuple(x - y for x, y in zip(a, b, strict=True)), right)) > minimum_gap, (
                    view, "Front and Three-quarter separate both grips and both feet")
        results[view] = {"clearGripVertices": hand_rays, "clearShoeVertices": foot_rays,
                         "projectedAnkleTravelMm": mm(screen_travel)}
    return results


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=19, smooth_skin=True, frame_rate=FPS)
    asset, ids = clip.asset, clip.indexes
    metadata = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())

    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    faces = mesh_faces(clip)
    rigid = vertices_by_joint(clip.vertices)
    arms = {side: [ids[f"{name}.{side}"] for name in ARM] for side in SIDES}
    legs = {side: [ids[f"{name}.{side}"] for name in LEG] for side in SIDES}
    poses = [asset.sample(clip.tracks, sample / FPS) for sample in range(round(FPS * DURATION) + 1)]
    radius, station = bar_geometry(clip, rigid)
    members = station_boxes(clip)
    floor = verify_station(clip, poses, station, ids[BAR], rigid, members)
    upper = stable_hang(clip, poses, arms)
    motion = verify_straight_repetition(clip, poses, legs)
    contacts = verify_grip_and_bar_clearance(clip, poses, faces, rigid, ids[BAR], arms, radius)
    lower = verify_lower_surfaces(clip, poses, faces, rigid, legs, arms, floor)
    visibility = fixture_visibility(clip, poses, faces, arms, legs, members)
    bounds, margins = verify_cameras(clip, poses, station, blended)
    gzip_bytes = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert gzip_bytes < 150 * 1024, ("The clip must fit the serving budget", gzip_bytes)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "gzipBytes": gzip_bytes, "sha256": asset.digest,
            "animationSamples": len(clip.poses), "contactSamples": len(poses), "cameraMarginMm": margins,
            "attachedShaftEnds": 2, "viewVisibility": visibility, **upper, **motion, **contacts, **lower, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
