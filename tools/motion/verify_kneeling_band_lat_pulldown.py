#!/usr/bin/env python3
"""Verify the kneeling band pulldown's rendered contacts and full loop at 60 Hz."""

import argparse
from collections import defaultdict
from itertools import pairwise
import json
from math import dist, hypot
from pathlib import Path

from verify_band_row import midpoint, segment_hits
from verify_dumbbell_bench_press import world
from verify_hinge import verify_hinge_skin
from verify_knee_push_up import support_areas
from verify_pull_up import mesh_faces, triangle_axis_distance
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point
from verify_quad_set import mesh_data


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/kneeling-band-lat-pulldown.glb"
MOTION_ID = "fitnesslog-kneeling-band-lat-pulldown"
DURATION, FPS = 6.0, 60
CAMERAS = {"front": "Front · centered", "side": "Side · right", "extra": "Three-quarter · right"}
PHASES = {"setup": 0, "pull": .60, "pause": 2.25, "return": 3.05, "reset": 5.40}
GRIP_Y, GRIP_RADIUS = .059, .013


def band_ends(clip, faces, palm, anchor):
    endpoints = {anchor: set(), palm: set()}
    for face in faces:
        bindings = [clip.skin[index] for index in face]
        if all(len(bind) == 1 for bind in bindings) and {bind[0][0] for bind in bindings} == {anchor, palm}:
            for (joint, point, _), in bindings:
                endpoints[joint].add(point)
    centers = {}
    for joint, ring in endpoints.items():
        assert len(ring) == 8, "One continuous elastic mesh must join each anchor to its handle"
        centers[joint] = midpoint(ring)
        assert all(abs(dist(point, centers[joint]) - .0074) < .00004 for point in ring)
    return centers[anchor], centers[palm]


def closed_grip(clip, faces, palm):
    points = {index: bind[0][1] for index, bind in enumerate(clip.skin)
              if len(bind) == 1 and bind[0][0] == palm}
    radial = {index: (x, y - GRIP_Y) for index, (x, y, _) in points.items()}
    shaft_endpoints = [[point for point in points.values() if abs(point[2] - z) < .0001
                        and abs(hypot(point[0], point[1] - GRIP_Y) - GRIP_RADIUS) < .0001]
                       for z in (-.057, .057)]
    assert all(len(ring) >= 12 for ring in shaft_endpoints), "Both ends of the physical handle grip must exist"
    # The five independent curled digits form closed islands on the palm's
    # bone. Distinguish their surfaces from the handle and blended wrist.
    candidates = {index for index, (x, y, z) in points.items()
                  if abs(z) < .052 and hypot(x, y - GRIP_Y) < .033}
    neighbors = defaultdict(set)
    finger_faces = [face for face in faces if candidates.issuperset(face)]
    for face in finger_faces:
        for vertex in face:
            neighbors[vertex].update(face)
    components = []
    remaining = set(neighbors)
    while remaining:
        component, pending = set(), [remaining.pop()]
        while pending:
            vertex = pending.pop()
            if vertex in component:
                continue
            component.add(vertex)
            pending.extend(neighbors[vertex] - component)
        remaining.difference_update(component)
        # Every authored fingertip stays within the 1.2 mm contact range.
        if sum(hypot(*radial[index]) < GRIP_RADIUS + .0012 for index in component) >= 16:
            components.append(component)
    assert len(components) == 5, "Require four curled fingers and one opposing thumb per handle"
    fingers = set().union(*components)
    clearance = min(triangle_axis_distance(tuple(radial[index] for index in face))
                    for face in finger_faces if fingers.issuperset(face)) - GRIP_RADIUS
    assert 0 < clearance < .001, "Finger surfaces must wrap and clear the shaft"
    return clearance


def distance_to_segment(point, start, end):
    stroke = tuple(b - a for a, b in zip(start, end, strict=True))
    projection = sum((p - a) * direction for p, a, direction in zip(point, start, stroke, strict=True))
    fraction = min(1, max(0, projection / sum(value ** 2 for value in stroke)))
    return dist(point, tuple(a + direction * fraction for a, direction in zip(start, stroke, strict=True)))


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=20, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert metadata["form_reference"].endswith("/35/kneeling-lat-pulldown/")
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    assert [camera["name"] for camera in asset.model["cameras"]] == list(CAMERAS.values())
    front, side, extra = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[2] > .999 and side[0] < -.999 and -.44 < extra[0] < -.34 and .87 < extra[2] < .94

    mat = mesh_data(clip, "Exercise mat")
    fixture = mesh_data(clip, "Overhead anchor fixture")
    faces = mesh_faces(clip)
    mat_points = [world(start, mat.index, point) for point in mat.positions]
    fixture_points = [world(start, fixture.index, point) for point in fixture.positions]
    fixture_faces = [tuple(fixture_points[index] for index in face) for face in fixture.faces]
    assert max(point[1] for point in mat_points) == 0
    assert min(point[1] for point in fixture_points) == 0
    region = [((0, 1, 0), .001)]
    for axis in (0, 2):
        for sign in (-1, 1):
            normal = tuple(sign if component == axis else 0 for component in range(3))
            region.append((normal, max(sign * p[axis] for p in mat_points)))
    knees = {f"knee.{side}": ids[f"Shin.{side}"] for side in "RL"}
    fixed = {index: skin_point(bind, start) for index, bind in enumerate(clip.skin)
             if all(clip.asset.model["nodes"][joint]["name"].split(".")[0] in
                    {"Pelvis", "Spine", "Thigh", "Shin", "Shoe", "Toe contact"} for joint, _, _ in bind)}
    areas = support_areas(clip, fixed, knees, region)
    assert min(point[1] for point in fixed.values()) > 0, "The knee and shoe mesh must clear the pad surface"
    assert min(areas.values()) > .001, areas
    steady_joints = {ids[name] for name in ("Pelvis", "Spine", "Neck", "Head")}
    steady_joints.update(ids[f"{name}.{side}"] for side in "RL"
                         for name in ("Thigh", "Shin", "Shoe", "Toe contact", "Anchor attachment"))
    bands = {}
    for side in "RL":
        palm, anchor = (ids[f"{name}.{side}"] for name in ("Palm", "Anchor attachment"))
        mount, tie = band_ends(clip, faces, palm, anchor)
        assert dist(mount, (0, 0, 0)) < .00002 and dist(tie, (0, .146, 0)) < .00002
        bands[side] = (mount, tie, closed_grip(clip, faces, palm))

    samples, min_head_clearance, bend_at_phases = [], float("inf"), []
    stable_drift, max_anchor_exit, max_elbow_flare = 0, 0, 0
    shoulder_travel = []
    for frame in range(round(FPS * DURATION) + 1):
        pose = asset.sample(clip.tracks, frame / FPS)
        for joint in steady_joints:
            position, rotation = pose[joint]
            stable_drift = max(stable_drift, dist(position, start[joint][0]))
            assert abs(sum(a * b for a, b in zip(rotation, start[joint][1], strict=True))) > .99999
        hips = world(pose, ids["Pelvis"])
        neck = world(pose, ids["Neck"])
        knee_center = midpoint([world(pose, joint) for joint in knees.values()])
        assert angle_between(neck, hips, knee_center) > 177, "Keep the rib cage stacked over the hips and knees"
        head_center = world(pose, ids["Head"], (0, .098, 0))

        spans, bends, grips, elbows, shoulders = [], [], [], [], []
        for side, (mount_local, tie_local, _) in bands.items():
            shoulder, elbow, wrist = [world(pose, ids[f"{name}.{side}"]) for name in ("Upper arm", "Forearm", "Palm")]
            palm = ids[f"Palm.{side}"]
            mount = world(pose, ids[f"Anchor attachment.{side}"], mount_local)
            tie = world(pose, palm, tie_local)
            grip = world(pose, palm, (0, GRIP_Y, 0))
            span = dist(mount, tie)
            hits = segment_hits(mount, tie, fixture_faces)
            assert hits, "The band must emerge from an exposed clamp face"
            max_anchor_exit = max(max_anchor_exit, span * min(hits))
            min_head_clearance = min(min_head_clearance, distance_to_segment(head_center, mount, tie) - .095)
            assert .995 < dist(shoulder, elbow) / .309 < 1.005
            assert .995 < dist(elbow, wrist) / .270 < 1.005
            assert angle_between(elbow, wrist, grip) > 179.5, "Keep the wrist aligned with the forearm"
            assert elbow[2] < shoulder[2] + .003, "Avoid yanking the elbows behind the torso"
            assert abs(mount[0]) > .02 and mount[0] * tie[0] > 0, "The left and right bands must stay separated"
            assert tie[2] < -.15 and grip[2] < -.16, "The bands and handles remain in front of the head and chest"
            max_elbow_flare = max(max_elbow_flare, abs(elbow[0] - shoulder[0]))
            spans.append(span)
            bends.append(angle_between(shoulder, elbow, wrist))
            grips.append(grip[1])
            elbows.append(elbow[1])
            shoulders.append(shoulder[1])
        assert abs(spans[0] - spans[1]) < .001 and abs(bends[0] - bends[1]) < .1
        samples.append((sum(spans) / 2, sum(grips) / 2, sum(elbows) / 2))
        bend_at_phases.append(sum(bends) / 2)
        shoulder_travel.append(sum(shoulders) / 2)

    pause, release, reset = (round(PHASES[name] * FPS) for name in ("pause", "return", "reset"))
    spans, grips, elbows = zip(*samples, strict=True)
    assert .40 < spans[0] < .58 and .35 < spans[pause] - spans[0] < .60
    assert .62 < grips[0] - grips[pause] < .75 and .53 < elbows[0] - elbows[pause] < .62
    assert 160 < bend_at_phases[0] < 169 and 65 < bend_at_phases[pause] < 78
    for series, increasing in ((spans, True), (grips, False), (elbows, False), (shoulder_travel, False)):
        direction = 1 if increasing else -1
        assert all(direction * (b - a) >= -.00002 for a, b in pairwise(series[:pause + 1]))
        assert max(series[pause:release + 1]) - min(series[pause:release + 1]) < .00002
        assert all(direction * (b - a) <= .00002 for a, b in pairwise(series[release:reset + 1]))
        assert abs(series[0] - series[-1]) < .00002
    assert .025 < shoulder_travel[0] - shoulder_travel[pause] < .040
    assert max_elbow_flare < .075 and stable_drift < .00002
    assert min_head_clearance > .24 and max_anchor_exit < .025, (min_head_clearance, max_anchor_exit)

    bounds = None
    if bounds_output:
        props = [(mesh.index, point) for mesh in (mat, fixture) for point in mesh.positions]
        bounds = camera_bounds(asset, clip.tracks, clip.vertices + props, ids, CAMERAS, duration=DURATION, weighted=blended)
        assert max(abs(value) for extent in bounds.values() for value in extent.values()) < 1.20
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "sha256": asset.digest, "contactSamples": len(samples), "cameraBounds": bounds,
            "bandLengthIncreaseMm": round(1000 * (spans[pause] - spans[0]), 3),
            "handleDescentMm": round(1000 * (grips[0] - grips[pause]), 3),
            "maximumKneelTorsoAndAnchorDriftMm": round(1000 * stable_drift, 3),
            "maximumAnchorExitMm": round(1000 * max_anchor_exit, 3),
            "minimumHeadClearanceMm": round(1000 * min_head_clearance, 3),
            "minimumGripSurfaceClearanceMm": round(1000 * min(clearance for _, _, clearance in bands.values()), 3),
            "startAndPauseElbowDegrees": [round(bend_at_phases[index], 2) for index in (0, pause)],
            "kneeSupportAreasMm2": {name: round(1e6 * area, 1) for name, area in areas.items()}, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
