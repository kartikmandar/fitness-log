#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Verify the actual animated mesh, palm anchors and cameras of the banded push-up."""

import argparse
from collections import Counter
import json
from itertools import pairwise
from math import dist
from pathlib import Path

import bpy  # Initialises Blender's mathutils geometry module.
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point


DEFAULT = Path(__file__).resolve().parents[2] / "app" / "animations" / "band-resisted-push-up.glb"
MOTION_ID = "fitnesslog-band-resisted-push-up"
DURATION = 4
PHASE_STARTS = {"setup": 0.0, "lower": .4, "bottom": 1.9, "press": 2.3, "reset": 3.6}
CAMERAS = {"front": "Front · foot end", "side": "Side · right", "extra": "Three-quarter · raised"}
STATIONS = range(1, 26)
PINNED = (*range(1, 4), *range(23, 26))
BACK = range(8, 19)
ANCHOR_REGIONS = {"left": range(1, 4), "right": range(23, 26)}
VIEW_REGIONS = {"acrossBack": BACK, "leftToPalm": range(3, 8), "rightToPalm": range(19, 24)}


def strip_faces(clip):
    stations = {n: clip.indexes[f"Band station {n:02d}"] for n in STATIONS}
    by_joint = {joint: n for n, joint in stations.items()}
    at_station = {n: [] for n in STATIONS}
    for index, bind in enumerate(clip.skin):
        if len(bind) == 1 and bind[0][0] in by_joint:
            at_station[by_joint[bind[0][0]]].append(index)
    assert all(len(vertices) == 4 for vertices in at_station.values()), "Require four corners at every band station"
    point_stations = {i: n for n, vertices in at_station.items() for i in vertices}
    band, body = [], []
    for face in mesh_faces(clip):
        if all(i in point_stations for i in face):
            band.append(face)
        else:
            assert not any(i in point_stations for i in face), "The band must be separate from the avatar"
            body.append(face)
    assert len(band) == 196
    edge_counts = Counter(tuple(sorted((a, b))) for face in band for a, b in zip(face, (*face[1:], face[0]), strict=True))
    assert set(edge_counts.values()) == {2}, "Require a capped strip with two faces on every edge"
    spanned_stations = Counter()
    for face in band:
        limits = {point_stations[i] for i in face}
        first, last = min(limits), max(limits)
        if first != last:
            assert last == first + 1
            spanned_stations[first] += 1
    assert all(spanned_stations[first] == 8 for first in range(1, 25)), "Require one continuous ribbon"
    return stations, at_station, band, body


def visible_strip_stations(tree, points, station_vertices, camera_pose):
    _, orientation = camera_pose
    toward_eye = Vector(rotate(orientation, (0, 0, 1))).normalized()
    return {
        label: sum(any(tree.ray_cast(Vector(points[index]) + toward_eye * .00005, toward_eye, 4)[0] is None
                       for index in station_vertices[n]) for n in stations)
        for label, stations in VIEW_REGIONS.items()
    }


def beneath_palm(tree, points, station_vertices, stations):
    anchors = [points[index] for n in stations for index in station_vertices[n] if points[index][1] > .0004]
    xs, _, zs = zip(*anchors)
    # Ray samples inside the flat strip give an actual underside contact area,
    # even when the four corners sit closer to the curved palm edges.
    columns = [min(xs) + (max(xs) - min(xs)) * n / 8 for n in range(1, 8)]
    rows = [min(zs) + (max(zs) - min(zs)) * n / 12 for n in range(1, 12)]
    close_samples = 0
    nearest = float("inf")
    for x in columns:
        for z in rows:
            _, _, _, gap = tree.ray_cast(Vector((x, .0006, z)), Vector((0, 1, 0)), .005)
            if gap is not None:
                close_samples += gap < .001
                nearest = min(nearest, gap)
    return nearest, close_samples


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=43, smooth_skin=True)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    info = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert info["form_review"] == "Source-referenced original form illustration"
    assert len(info["form_sources"]) == 2
    assert {name: phase["start"] for name, phase in info["coach"].items()} == PHASE_STARTS
    assert all(phase["cue"].strip() for phase in info["coach"].values())
    front, side, diagonal = [rotate(start[ids[name]][1], (0, 0, 1)) for name in CAMERAS.values()]
    assert front[2] > .9 and front[1] > .35, "Show the band from the foot end"
    assert side[0] > .99999 and abs(side[1]) < 1e-5 and abs(side[2]) < 1e-5, "Use a level right profile"
    assert diagonal[0] > .6 and diagonal[1] > .4 and diagonal[2] > .45, "Show the band from an elevated foot-side angle"

    stations, station_vertices, band, body = strip_faces(clip)
    start_points = [skin_point(bind, start) for bind in clip.skin]
    pin_indices = [i for n in PINNED for i in station_vertices[n]]
    vertex_station = {index: n for n, vertices in station_vertices.items() for index in vertices}
    face_sections = [tuple(vertex_station[index] for index in face) for face in band]
    floor_gap = floor_penetration = pin_drift = back_gap = palm_gap = limb_anchor_drift = 0
    span = torso_axial_min = free_band_floor = float("inf")
    minimum_palm_samples = float("inf")
    length, elbows = [], []
    visibility = {}
    ground_time = round(PHASE_STARTS["bottom"] * 60)
    protected = [ids[f"{joint}.{side}"] for side in "LR" for joint in ("Palm", "Toe contact")]
    for frame in range(60 * DURATION + 1):
        pose = asset.sample(clip.tracks, frame / 60)
        points = [skin_point(bind, pose) for bind in clip.skin]
        body_tree = BVHTree.FromPolygons(points, body, all_triangles=True)
        band_tree = BVHTree.FromPolygons(points, band, all_triangles=True)
        assert not body_tree.overlap(band_tree), f"Band cuts through the athlete at sample {frame}"
        for first, last in band_tree.overlap(band_tree):
            a, b = face_sections[first], face_sections[last]
            assert min(abs(i - j) for i in a for j in b) <= 1, f"Band crosses itself at sample {frame}"
        limb_anchor_drift = max(limb_anchor_drift, *(dist(pose[joint][0], start[joint][0]) for joint in protected))
        for n in PINNED:
            grounded = min(points[index][1] for index in station_vertices[n])
            floor_gap = max(floor_gap, grounded)
            floor_penetration = max(floor_penetration, -grounded)
        for index in pin_indices:
            pin_drift = max(pin_drift, dist(points[index], start_points[index]))
        for region in ANCHOR_REGIONS.values():
            nearest, supported = beneath_palm(body_tree, points, station_vertices, region)
            palm_gap = max(palm_gap, nearest)
            minimum_palm_samples = min(minimum_palm_samples, supported)

        back_gap = max(back_gap, *(min(body_tree.find_nearest(points[i])[3] for i in station_vertices[n]) for n in BACK))
        free_band_floor = min(free_band_floor, *(points[i][1] for n in STATIONS if n not in PINNED
                                                for i in station_vertices[n]))
        centers = [pose[stations[n]][0] for n in STATIONS]
        span = min(span, centers[17][0] - centers[7][0])
        base = pose[ids["Spine"]][0]
        axis = rotate(pose[ids["Spine"]][1], (0, 1, 0))
        shoulder_line = sum((p - q) * d for p, q, d in zip(pose[ids["Upper arm.R"]][0], base, axis, strict=True))
        across_back = [sum((p - q) * d for p, q, d in zip(c, base, axis, strict=True)) for c in centers[7:18]]
        torso_axial_min = min(torso_axial_min, shoulder_line - max(across_back))
        length.append(sum(dist(a, b) for a, b in pairwise(centers)))
        if frame in (0, ground_time, DURATION * 60):
            elbows.append([angle_between(*(pose[ids[f"{joint}.{leg}"]][0] for joint in ("Upper arm", "Forearm", "Palm")))
                           for leg in "RL"])
            visibility[frame] = {view: visible_strip_stations(body_tree, points, station_vertices, pose[ids[name]])
                                 for view, name in CAMERAS.items()}

    assert .31 < span < .34 and .155 < torso_axial_min < .185
    assert back_gap < .0025 and palm_gap < .0005 and minimum_palm_samples >= 5
    assert floor_gap < .00008 and floor_penetration < .00007 and pin_drift < .00007 and free_band_floor > .01
    assert limb_anchor_drift < .00015, "Hand and toe anchors move"
    assert all(170 < value < 176 for value in elbows[0]) and all(88 < value < 93 for value in elbows[1])
    assert max(abs(first - last) for first, last in zip(elbows[0], elbows[2], strict=True)) < .01
    low, high = ground_time, round(PHASE_STARTS["press"] * 60)
    press_end = round(PHASE_STARTS["reset"] * 60)
    assert .31 < length[press_end] - length[low] < .41
    assert abs(length[0] - length[-1]) < .0001
    assert all(b >= a - .00015 for a, b in pairwise(length[high:press_end + 1])), "Band length grows on the press"
    for views in visibility.values():
        assert views["front"]["acrossBack"] >= 10 and views["extra"]["acrossBack"] >= 8
        assert min(views["extra"]["leftToPalm"], views["extra"]["rightToPalm"]) >= 2

    if bounds_output:
        blended = [bind for bind in clip.skin if len(bind) > 1]
        bounds = camera_bounds(asset, clip.tracks, clip.vertices, ids, CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")

    def mm(meters):
        return round(meters * 1000, 3)

    return {
        "bytes": path.stat().st_size,
        "sha256": asset.digest,
        "duration": DURATION,
        "samples": len(length),
        "bandTriangles": len(band),
        "bandBodyIntersectionPairs": 0,
        "greatestPinFloorGapMm": mm(floor_gap),
        "greatestPinFloorPenetrationMm": mm(floor_penetration),
        "greatestPinDriftMm": mm(pin_drift),
        "greatestLimbAnchorDriftMm": mm(limb_anchor_drift),
        "greatestPalmBandGapMm": mm(palm_gap),
        "minimumSupportedPalmSamples": minimum_palm_samples,
        "greatestUpperBackBandGapMm": mm(back_gap),
        "smallestBandBackSpanMm": mm(span),
        "bandBelowShoulderLineMm": mm(torso_axial_min),
        "smallestFreeBandFloorClearanceMm": mm(free_band_floor),
        "topAndBottomBandLengthMm": [mm(length[0]), mm(length[low])],
        "elbowAngles": [[round(value, 2) for value in row] for row in elbows],
        "visibleBandStationCounts": visibility,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asset", type=Path, default=DEFAULT)
    parser.add_argument("--bounds-output", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.bounds_output), indent=2))


if __name__ == "__main__":
    main()
