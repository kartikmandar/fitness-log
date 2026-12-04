#!/usr/bin/env python3
"""Verify the closed loop against the weighted trousers throughout both side lifts."""

import argparse
import json
from math import cos, dist, pi, sin
from pathlib import Path

from verify_band_row import local_point, segment_hits
from verify_glute_bridge_band import ADJACENT_GARMENT_RINGS, AXIAL_EDGES, band_topology
from verify_hip_abduction import DURATION, verify_lift
from verify_pushup import combine, load_repetition, rotate, skin_point, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/supported-hip-abduction-band.glb"
MOTION_ID = "supported-hip-abduction-band"
SAMPLE_RATE = 60
FACETS = tuple((cos(pi * (index + .5) / 8), sin(pi * (index + .5) / 8)) for index in range(16))
FACET_RADIUS = cos(pi / 16)


def interpolate(a, b, fraction):
    return tuple(first + fraction * (second - first) for first, second in zip(a, b, strict=True))


def clearance(point, radii):
    x, axial, z = point
    (start, first), (end, last) = radii
    if not start - 1e-5 <= axial <= end + 1e-5:
        return float("inf")
    width, depth = interpolate(first, last, (axial - start) / (end - start))
    # The band is fitted around a 16-sided ellipse.
    outside = max(x / width * nx + z / depth * nz for nx, nz in FACETS) - FACET_RADIUS
    return outside * min(width, depth)


def span_and_clothing_faces(clip, band, thighs):
    primitive = clip.asset.model["meshes"][0]["primitives"][0]
    indices = [index for index, in clip.asset.accessor(primitive["indices"])]
    initial = clip.poses[0]
    points = [skin_point(bind, initial) for bind in clip.skin]
    influences = [{joint for joint, _, _ in bind} for bind in clip.skin]
    band_indices = {index for index, bind in enumerate(clip.skin)
                    if len(bind) == 1 and (bind[0][0], *(round(coordinate, 6) for coordinate in bind[0][1])) in band}
    axial = {side: [local_point(*initial[thigh], point)[1] for point in points]
             for side, thigh in thighs.items()}
    legs = {side: {thigh, clip.indexes[f"Shin.{side}"]} for side, thigh in thighs.items()}
    spans, clothing = [], []
    for offset in range(0, len(indices), 3):
        triangle = indices[offset:offset + 3]
        joints = set().union(*(influences[index] for index in triangle))
        if all(index in band_indices for index in triangle):
            if len(joints) == 2:
                spans.append(triangle)
            continue
        for side, allowed in legs.items():
            if joints <= allowed:
                along = [axial[side][index] for index in triangle]
                if min(along) < .43 and max(along) > .195:
                    clothing.append(triangle)
    assert len(spans) == 16 and len(clothing) > 250
    return spans, clothing


def bounds(triangle):
    return tuple((min(axis), max(axis)) for axis in zip(*triangle, strict=True))


def crosses(first, second):
    for edges, surface in ((first, second), (second, first)):
        if any(segment_hits(a, b, (surface,)) for a, b in zip(edges, (*edges[1:], edges[0]), strict=True)):
            return True
    return False


def verify_spans(pose, skin, span_faces, clothing_faces, used):
    points = {index: skin_point(skin[index], pose) for index in used}
    garment = []
    for face in clothing_faces:
        triangle = tuple(points[index] for index in face)
        garment.append((triangle, bounds(triangle)))
    for face in span_faces:
        band = tuple(points[index] for index in face)
        envelope = bounds(band)
        for fabric, limits in garment:
            if all(a <= d and c <= b for (a, b), (c, d) in zip(envelope, limits, strict=True)):
                assert not crosses(band, fabric), "The band span crossed the weighted trousers"


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True)
    result = verify_lift(clip, MOTION_ID, bounds_output)
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert "sunnybrook.ca/" in metadata["form_reference"]

    indexes = clip.indexes
    joints = vertices_by_joint(clip.vertices)
    thighs = {side: indexes[f"Thigh.{side}"] for side in "RL"}
    band, faces = band_topology(clip, thighs.values())
    spans, clothing = span_and_clothing_faces(clip, band, thighs)
    used = {vertex for face in (*spans, *clothing) for vertex in face}
    seams, profiles = {}, {}
    static_clearance = float("inf")
    for side, joint in thighs.items():
        band_points = sorted(point[1:] for point in band if point[0] == joint)
        profiles[side] = [
            (axial, tuple(max(abs(point[axis]) for point in joints[joint] if abs(point[1] - axial) < 1e-5)
                          for axis in (0, 2)))
            for axial in ADJACENT_GARMENT_RINGS
        ]
        static_clearance = min(static_clearance, *(clearance(point, profiles[side]) for point in band_points))
        for surface in (1, -1):
            seams[side, surface] = [
                min((point for point in band_points if abs(point[0]) < 1e-5
                     and abs(point[1] - axial) < 1e-5 and surface * point[2] > 0),
                    key=lambda point: abs(point[2]))
                for axial in AXIAL_EDGES
            ]
    assert .001 < static_clearance < .005, "The half-wraps fit over the trouser mesh"

    half = round(DURATION * SAMPLE_RATE / 2)
    coach = metadata["coach"]
    start, top, lower, settle = (round(SAMPLE_RATE * coach[f"{phase}_right"]["start"])
                                 for phase in ("lift", "top", "return", "settle"))
    clearance_min = float("inf")
    bands = {"R": [], "L": []}
    knee_offsets = []
    midpoint = sum(AXIAL_EDGES) / 2
    for frame in range(2 * half + 1):
        pose = clip.asset.sample(clip.tracks, frame / SAMPLE_RATE)
        verify_spans(pose, clip.skin, spans, clothing, used)

        def world(joint, point):
            origin, rotation = pose[joint]
            return combine(origin, rotate(rotation, point))

        for side, joint in thighs.items():
            knee = pose[indexes[f"Shin.{side}"]][0]
            knee_offsets.append(dist(world(joint, (0, midpoint, 0)), knee))

        lengths = []
        for surface in (1, -1):
            for fraction in (0, .5, 1):
                first, last = (world(thighs[side], interpolate(*seams[side, surface], fraction)) for side in "RL")
                lengths.append(dist(first, last))
                for point in (interpolate(first, last, step / 16) for step in range(17)):
                    for side, joint in thighs.items():
                        local = local_point(*pose[joint], point)
                        clearance_min = min(clearance_min, clearance(local, profiles[side]))
        if frame < 2 * half:
            bands["R" if frame < half else "L"].append(sum(lengths) / len(lengths))

    extensions = {}
    for side, lengths in bands.items():
        extensions[side] = lengths[top] - lengths[start]
        assert .05 < extensions[side] < .11, "The band lengthens during the lift"
        assert all(lengths[frame] <= lengths[frame + 1] + .00001 for frame in range(start, top))
        assert max(abs(value - lengths[top]) for value in lengths[top:lower + 1]) < .0001
        assert all(lengths[frame] >= lengths[frame + 1] - .00001 for frame in range(lower, settle))
        assert abs(lengths[settle] - lengths[start]) < .0001, "The band returns to its starting length"
    assert abs(extensions["R"] - extensions["L"]) < .001
    assert .090 < min(knee_offsets) <= max(knee_offsets) < .099 and clearance_min > -.001
    return {
        **result,
        "bandTriangles": faces,
        "bandSpanIncreaseMm": {side: round(1000 * value, 2) for side, value in extensions.items()},
        "bandCenterAboveKneeMm": round(1000 * min(knee_offsets), 2),
        "innerBandGarmentClearanceMm": round(1000 * min(clearance_min, static_clearance), 3),
        "bandSpanTrianglesChecked": len(spans),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
