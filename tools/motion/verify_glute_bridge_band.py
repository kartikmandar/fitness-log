#!/usr/bin/env python3
"""Verify bridge contacts and a continuously fitted resistance loop above both knees."""

import argparse
from collections import Counter, defaultdict
import json
from math import dist, hypot
from pathlib import Path

from verify_glute_bridge import verify as verify_bridge
from verify_pushup import combine, load_repetition, rotate, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/glute-bridge-band.glb"
MOTION_ID = "glute-bridge-band"
DURATION = 6.0
AXIAL_EDGES = (.280, .322)
ADJACENT_GARMENT_RINGS = (.245, .324)


def band_topology(clip, thighs):
    primitive = clip.asset.model["meshes"][0]["primitives"][0]
    indices = [index for index, in clip.asset.accessor(primitive["indices"])]
    # Weld the duplicate vertices introduced by the cel palette, using each
    # joint-local position so the two thighs retain their distinct bindings.
    # A rigid clip retains every mesh index in vertices. For a weighted clip,
    # use the full indexed bindings and omit the blended garment points.
    indexed_vertices = enumerate(clip.vertices)
    if clip.skin:
        indexed_vertices = ((index, bind[0][:2]) for index, bind in enumerate(clip.skin) if len(bind) == 1)
    points = {}
    for index, (joint, point) in indexed_vertices:
        if joint in thighs and any(abs(point[1] - axial) < 1e-5 for axial in AXIAL_EDGES):
            points[index] = (joint, *(round(coordinate, 6) for coordinate in point))
    nodes = set(points.values())
    assert len(nodes) == 72, "Expected both half-wraps with two material surfaces"

    edges = Counter()
    adjacent = defaultdict(set)
    faces, spans = 0, 0
    for offset in range(0, len(indices), 3):
        face = indices[offset:offset + 3]
        if not all(index in points for index in face):
            continue
        triangle = [points[index] for index in face]
        assert len(set(triangle)) == 3
        for a, b in zip(triangle, triangle[1:] + triangle[:1], strict=True):
            edges[tuple(sorted((a, b)))] += 1
            adjacent[a].add(b)
            adjacent[b].add(a)
        faces += 1
        spans += len({point[0] for point in triangle}) == 2

    visited = set()
    queue = [next(iter(nodes))]
    while queue:
        point = queue.pop()
        if point in visited:
            continue
        visited.add(point)
        queue.extend(adjacent[point] - visited)
    assert visited == nodes and all(count == 2 for count in edges.values()), "Expected one continuous closed loop"
    assert len(nodes) - len(edges) + faces == 0 and spans == 16, "Expected an annular band with two continuous spans"
    return nodes, faces


def verify(path, bounds_output=None):
    result = verify_bridge(path, bounds_output, motion_id=MOTION_ID, duration=DURATION)
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True)
    indexes = clip.indexes
    thighs = {indexes["Thigh.R"], indexes["Thigh.L"]}
    garment_vertices = vertices_by_joint(clip.vertices)
    band, faces = band_topology(clip, thighs)
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    phases = metadata["coach"]
    hold_seconds = phases["lower"]["start"] - phases["top"]["start"]
    assert abs(hold_seconds - 2) < 1e-6

    clearances = []
    for joint in thighs:
        rings = [tuple(vertex for vertex in garment_vertices[joint] if abs(vertex[1] - axial) < 1e-5)
                 for axial in ADJACENT_GARMENT_RINGS]
        radii = [tuple(max(abs(vertex[axis]) for vertex in ring) for axis in (0, 2)) for ring in rings]
        for binding, x, y, z in band:
            if binding != joint:
                continue
            progress = (y - ADJACENT_GARMENT_RINGS[0]) / (ADJACENT_GARMENT_RINGS[1] - ADJACENT_GARMENT_RINGS[0])
            width, depth = (a + (b - a) * progress for a, b in zip(*radii, strict=True))
            scale = hypot(x / width, z / depth)
            clearances.append((scale - 1) * min(width, depth))
    assert .001 < min(clearances) < .0016 and .004 < max(clearances) < .0046, "Band sits on the outside of the thighs"

    mat = indexes["Exercise mat"]
    mat_mesh = clip.asset.model["nodes"][mat]["mesh"]
    mat_primitive = clip.asset.model["meshes"][mat_mesh]["primitives"][0]
    mat_vertices = clip.asset.accessor(mat_primitive["attributes"]["POSITION"])
    assert max(y for _, y, _ in mat_vertices) == 0, "Mat top is the contact plane"
    knee_spans, loop_spans, above_knees = [], [], []
    lowest_point = float("inf")
    samples = round(60 * DURATION) + 1
    for frame in range(samples):
        pose = clip.asset.sample(clip.tracks, frame / 60)
        assert pose[mat] == clip.poses[0][mat]

        def world(joint, local):
            origin, rotation = pose[joint]
            return combine(origin, rotate(rotation, local))

        knees = [pose[indexes[f"Shin.{side}"]][0] for side in "RL"]
        centers = [world(indexes[f"Thigh.{side}"], (0, sum(AXIAL_EDGES) / 2, 0)) for side in "RL"]
        knee_spans.append(knees[0][0] - knees[1][0])
        loop_spans.append(centers[0][0] - centers[1][0])
        above_knees.extend(dist(knee, center) for knee, center in zip(knees, centers, strict=True))
        for joint, *point in band:
            lowest_point = min(lowest_point, world(joint, point)[1])

    knee_drift = max(knee_spans) - min(knee_spans)
    loop_drift = max(loop_spans) - min(loop_spans)
    assert .19 < min(knee_spans) <= max(knee_spans) < .21 and knee_drift < .001
    assert .19 < min(loop_spans) <= max(loop_spans) < .21 and loop_drift < .001
    assert .090 < min(above_knees) <= max(above_knees) < .102 and lowest_point > .18

    return {
        **result,
        "bandTriangles": faces,
        "holdSeconds": round(hold_seconds, 2),
        "materialWidthMm": round(1000 * (AXIAL_EDGES[1] - AXIAL_EDGES[0]), 3),
        "kneeSpacingDriftMm": round(1000 * knee_drift, 3),
        "bandSpacingDriftMm": round(1000 * loop_drift, 3),
        "bandCenterAboveKneeMm": round(1000 * min(above_knees), 3),
        "innerBandGarmentClearanceMm": round(1000 * min(clearances), 3),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
