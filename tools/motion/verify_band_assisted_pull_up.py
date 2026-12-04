#!/usr/bin/env python3
"""Verify the exported Band-Assisted Pull-Up, including the rendered loop."""

import argparse
from collections import Counter
import gzip
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_band_row import midpoint, rigid_triangles, segment_hits
from verify_band_terminal_knee_extension import get_mesh, mesh_bindings
from verify_pull_up import (
    BAR, FRAME, GRIP_REACH, GRIP_X, check_body_clearance, grip_faces, mesh_faces,
    shaft_clearance, triangle_axis_distance, verify_wrap,
)
from verify_pushup import angle_between, camera_bounds, combine, load_repetition, rotate, skin_point, vertices_by_joint

DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/band-assisted-pull-up.glb"
MOTION_ID = "openbody-pull-up-band-assisted-3e8addc4e3"
BAND = "Loop band · right foot"
RIGHT_FOOT = "Toe contact.R"
LEFT_FOOT = "Toe contact.L"
DURATION = 5.5
CAMERAS = {
    "front": "Front · assisted hang", "side": "Side · right and forward", "extra": "Three-quarter · loop and anchor"
}
PHASES = {"hang": 0, "set": .42, "pull": .84, "top": 2.10, "lower": 2.62, "reset": 4.72}


def triangles(asset, primitive):
    indices = [index for index, in asset.accessor(primitive["indices"])]
    return [indices[offset:offset + 3] for offset in range(0, len(indices), 3)]


def band_surface(clip):
    indexes = clip.indexes
    index = indexes[BAND]
    model = clip.asset.model["nodes"][index]
    assert model["extras"] == {"support_side": "right", "anchor": BAR, "contact": RIGHT_FOOT}
    primitive = get_mesh(clip.asset, index)
    colors = clip.asset.accessor(primitive["attributes"]["COLOR_0"])
    assert len(set(colors)) >= 4 and all(b > g and r > g for r, g, b, *_ in colors), "The band must be visible in purple"
    binds = mesh_bindings(clip.asset, index, primitive)
    static, support = indexes[BAR], indexes[RIGHT_FOOT]
    for (joint, _, weight), in binds:
        assert joint in (static, support) and weight == 1
    faces = triangles(clip.asset, primitive)
    edges = Counter(tuple(sorted((a, b))) for face in faces for a, b in zip(face, (*face[1:], face[0]), strict=True))
    assert len(faces) > 200 and all(uses == 2 for uses in edges.values()), "The band must be a closed ribbon"
    visited = {0}
    while True:
        adjacent = {b for a, b in edges if a in visited} | {a for a, b in edges if b in visited}
        if adjacent <= visited:
            break
        visited |= adjacent
    assert len(visited) == len(binds), "The hitch and bottom loop must be one connected mesh"
    rest = [skin_point(bind, clip.poses[0]) for bind in binds]
    band_axis = clip.poses[0][support][0][0]
    straps = {}
    for sign in (-1, 1):
        fixed, moving = set(), set()
        for face in faces:
            if {binds[index][0][0] for index in face} != {static, support}:
                continue
            lower = {index for index in face if binds[index][0][0] == support}
            if all(sign * (rest[index][0] - band_axis) > 0 for index in lower):
                moving.update(lower)
                fixed.update(index for index in face if binds[index][0][0] == static)
        assert len(fixed) == len(moving) == 4, "Both visible strap spans must connect the hitch to the sole loop"
        straps[sign] = (sorted(fixed), sorted(moving))
    return binds, faces, rest, straps


def verify_hitch_and_sole(clip, binds, faces, rest, radius, bar):
    static = clip.indexes[BAR]
    support = clip.indexes[RIGHT_FOOT]
    fixed_faces = [face for face in faces if all(binds[index][0][0] == static for index in face)]
    clearance = min(triangle_axis_distance(tuple((rest[index][1] - bar[1], rest[index][2] - bar[2])
                                                 for index in face)) for face in fixed_faces) - radius
    assert -.0003 < clearance < .0012, f"The exported hitch should wrap the actual bar ({clearance * 1000:.2f} mm)"
    for side in (-1, 1):
        close = [(y - bar[1], z - bar[2]) for index, (x, y, z) in enumerate(rest)
                 if binds[index][0][0] == static and (x - .123) * side > .006 and
                 radius < hypot(y - bar[1], z - bar[2]) < radius + .005]
        octants = {int((degrees(atan2(y, z)) % 360) / 45) for y, z in close}
        assert len(octants) >= 6, "Each half of the hitch must go around the bar"

    sole = rigid_triangles(clip, support)
    gaps = []
    for (joint, (x, y, z), _), in binds:
        if joint != support or z > -.004:
            continue
        hits = segment_hits((x, y, -.15), (x, y, .15), sole)
        if hits:
            bottom = -.15 + .30 * min(hits)
            gaps.append(bottom - z)
    assert len(gaps) >= 18, f"The loop must span the actual shoe underside ({len(gaps)} contact-region vertices)"
    assert -.0012 < min(gaps) < .0016, "The loop should touch the shoe without cutting into it"
    assert sum(gap < .003 for gap in gaps) >= 6, "The support needs a contact patch wider than a single vertex"
    return clearance, min(gaps)


def check_span_clearance(points, spans, avatar_points, faces):
    for fixed, moving in spans.values():
        start = midpoint([points[index] for index in fixed])
        end = midpoint([points[index] for index in moving])
        # Exclude the last few centimetres, where the band bends around the sole.
        stop = tuple(a + .965 * (b - a) for a, b in zip(start, end, strict=True))
        low = tuple(min(a, b) - .015 for a, b in zip(start, stop, strict=True))
        high = tuple(max(a, b) + .015 for a, b in zip(start, stop, strict=True))
        nearby = []
        for face in faces:
            coordinates = tuple(avatar_points[index] for index in face)
            if all(min(axes) <= upper and max(axes) >= lower
                   for axes, lower, upper in zip(zip(*coordinates, strict=True), low, high, strict=True)):
                nearby.append(coordinates)
        assert not segment_hits(start, stop, nearby), "A loaded band span crosses the avatar"


def check_three_quarter_view(clip, station, station_vertices, grips, band):
    indexes = clip.indexes
    origin, rotation = clip.poses[0][indexes[FRAME]]
    vertices = [combine(origin, rotate(rotation, point)) for point in station_vertices]
    rack = [tuple(vertices[index] for index in face) for face in triangles(clip.asset, station)]
    right_foot, left_foot = (indexes[name] for name in (RIGHT_FOOT, LEFT_FOOT))
    parts = {f"{side} grip": points.values() for side, (points, _) in grips.items()}
    parts["right shoe"] = [bind for bind in clip.skin if len(bind) == 1 and bind[0][0] == right_foot]
    parts["support loop"] = [bind for bind in band if bind[0][0] == right_foot]
    checked = 0
    smallest_separation = float("inf")
    for phase in ("hang", "top", "lower"):
        pose = clip.asset.sample(clip.tracks, PHASES[phase])
        _, rotation = pose[indexes[CAMERAS["extra"]]]
        look = tuple(component * 3 for component in rotate(rotation, (0, 0, 1)))
        screen_right = rotate(rotation, (1, 0, 0))
        separation = sum((free - supported) * axis for free, supported, axis in
                         zip(pose[left_foot][0], pose[right_foot][0], screen_right, strict=True))
        smallest_separation = min(smallest_separation, separation)
        assert separation > .06, f"The supported foot must read separately from the free foot at {phase}"
        for label, bindings in parts.items():
            points = [skin_point(bind, pose) for bind in bindings]
            assert points
            blocked = sum(bool(segment_hits(point, combine(point, look), rack)) for point in points)
            assert blocked == 0, f"The rack blocks {blocked} of the {label} vertices at {phase}"
            checked += len(points)
    return checked, smallest_separation


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=19, smooth_skin=True)
    indexes = clip.indexes
    first = clip.poses[0]
    nodes = clip.asset.model["nodes"]
    metadata = next(node["extras"] for node in nodes if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert {key: record["start"] for key, record in metadata["coach"].items()} == PHASES
    assert all(record["cue"].strip() for record in metadata["coach"].values())
    assert len(metadata["form_sources"]) == 2
    station = get_mesh(clip.asset, indexes[FRAME])
    station_vertices = clip.asset.accessor(station["attributes"]["POSITION"])
    assert min(y for _, y, _ in station_vertices) == 0
    assert max(y for _, y, _ in station_vertices) > 2.49

    vertices = vertices_by_joint(clip.vertices)
    radius = max(hypot(y, z) for _, y, z in vertices[indexes[BAR]])
    assert abs(radius - .016) < .0001
    bar = first[indexes[BAR]][0]
    band, band_faces, band_rest, spans = band_surface(clip)
    hitch_gap, sole_gap = verify_hitch_and_sole(clip, band, band_faces, band_rest, radius, bar)

    faces = mesh_faces(clip)
    grips = {side: grip_faces(clip, faces, indexes[f"Palm.{side}"]) for side in "RL"}
    grip_faces_set = {face for _, triangles in grips.values() for face in triangles}
    shaft = {index for index, bind in enumerate(clip.skin) if bind[0][0] == indexes[BAR]}
    body_faces = [face for face in faces if face not in grip_faces_set and not shaft.issuperset(face)]
    body = {index: clip.skin[index] for face in body_faces for index in face}, body_faces
    wraps = sum(verify_wrap(vertices[indexes[f"Palm.{side}"]], side, radius) for side in "RL")
    visible_vertices, foot_separation = check_three_quarter_view(clip, station, station_vertices, grips, band)

    lifts, elbows, chin = [], [], []
    lengths = {-1: [], 1: []}
    max_grip_drift = max_grip_gap = max_anchor_drift = max_motion_drift = 0
    grip_clearance = float("inf")
    start_pelvis = first[indexes["Pelvis"]][0]
    start_support = first[indexes[RIGHT_FOOT]][0]
    for frame in range(round(60 * DURATION) + 1):
        pose = clip.asset.sample(clip.tracks, frame / 60)

        def world(name, point=(0, 0, 0)):
            position, rotation = pose[indexes[name]]
            return combine(position, rotate(rotation, point))

        assert dist(bar, world(BAR)) < .0001, "The bar stays still"
        check_body_clearance(body, pose, bar, radius)
        pelvis = world("Pelvis")
        support = world(RIGHT_FOOT)
        unsupported = world(LEFT_FOOT)
        lifts.append(pelvis[1])
        assert hypot(pelvis[0] - start_pelvis[0], pelvis[2] - start_pelvis[2]) < .024
        assert .05 < unsupported[1] - support[1] < .06 and support[0] - unsupported[0] > .20
        assert support[2] < unsupported[2] - .20, "The free foot remains clear behind the support"
        assert angle_between(pelvis, world("Neck"), world("Head")) > 179.5, "Head stays neutral"
        chin.append(min(world("Head", point)[1] for point in vertices[indexes["Head"]]) - bar[1] - radius)

        arm_angles = []
        for side, sign in (("R", 1), ("L", -1)):
            shoulder, elbow, wrist = (world(f"{joint}.{side}") for joint in ("Upper arm", "Forearm", "Palm"))
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .270) < .001
            anchor = combine(bar, (sign * GRIP_X, 0, 0))
            max_grip_drift = max(max_grip_drift, dist(world(f"Palm.{side}", (0, GRIP_REACH, 0)), anchor))
            clearance, gap = shaft_clearance(grips[side], pose, bar, anchor, radius)
            grip_clearance = min(grip_clearance, clearance)
            max_grip_gap = max(max_grip_gap, gap)
            arm_angles.append(angle_between(shoulder, elbow, wrist))
        assert abs(arm_angles[0] - arm_angles[1]) < .05
        elbows.append(sum(arm_angles) / 2)

        points = [skin_point(bind, pose) for bind in band]
        shoe_shift = tuple(value - origin for value, origin in zip(support, start_support, strict=True))
        for index, ((joint, _, _),) in enumerate(band):
            if joint == indexes[BAR]:
                max_anchor_drift = max(max_anchor_drift, dist(points[index], band_rest[index]))
            else:
                max_motion_drift = max(max_motion_drift, dist(points[index], combine(band_rest[index], shoe_shift)))
        for side, (fixed, moving) in spans.items():
            lengths[side].append(dist(midpoint([points[index] for index in fixed]),
                                      midpoint([points[index] for index in moving])))
        if frame % 10 == 0:
            avatar_points = [skin_point(bind, pose) for bind in clip.skin]
            check_span_clearance(points, spans, avatar_points, body_faces)
            assert min(point[1] for point in avatar_points) > .30, "The band-assisted hang stays clear of the floor"

    top, lower, reset = (round(60 * PHASES[key]) for key in ("top", "lower", "reset"))
    assert .59 < lifts[top] - lifts[0] < .63 and .012 < chin[top] < .055
    assert 173 < elbows[0] < 179 and 32 < elbows[top] < 55
    assert abs(elbows[0] - elbows[-1]) < .01
    assert max(lifts[top:lower + 1]) - min(lifts[top:lower + 1]) < .0001
    assert max_grip_drift < .001 and max_grip_gap < .0015 and grip_clearance > 0
    assert max_anchor_drift < .0001 and max_motion_drift < .0001
    for stretch in lengths.values():
        assert .58 < stretch[0] - stretch[top] < .63 and stretch[top] > 1.25
        assert all(a >= b - .00005 for a, b in zip(stretch[:top], stretch[1:top + 1]))
        assert all(a <= b + .00005 for a, b in zip(stretch[lower:reset], stretch[lower + 1:reset + 1]))
        assert abs(stretch[-1] - stretch[0]) < .00001

    if bounds_output:
        framing = clip.vertices + [(indexes[FRAME], point) for point in station_vertices]
        weighted = [bind for bind in clip.skin if len(bind) > 1] + band
        bounds = camera_bounds(clip.asset, clip.tracks, framing, indexes, CAMERAS, duration=DURATION, weighted=weighted)
        for key in CAMERAS:
            frame = bounds[key]
            assert frame["right"] - frame["left"] < 2.2 and 2.4 < frame["top"] - frame["bottom"] < 3.0
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": clip.asset.bytes, "sha256": clip.asset.digest,
        "gzipBytes": len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0)),
        "duration": DURATION, "samples": len(lifts), "closedGripVertices": wraps,
        "elbowAngles": [round(elbows[frame], 2) for frame in (0, top, -1)],
        "chinAboveBarMm": round(1000 * chin[top], 3),
        "maxGripDriftMm": round(1000 * max_grip_drift, 4),
        "hitchClearanceMm": round(1000 * hitch_gap, 3),
        "soleClearanceMm": round(1000 * sole_gap, 3),
        "maxHitchDriftMm": round(1000 * max_anchor_drift, 4),
        "maxSoleBandDriftMm": round(1000 * max_motion_drift, 4),
        "strapShorteningMm": [round(1000 * (path[0] - path[top]), 2) for path in lengths.values()],
        "threeQuarterRackClearVertices": visible_vertices,
        "threeQuarterMinimumFootSeparationMm": round(1000 * foot_separation, 3),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))


if __name__ == "__main__":
    main()
