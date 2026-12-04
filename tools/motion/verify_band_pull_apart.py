#!/usr/bin/env python3
"""Verify the exported standing Band Pull-Apart and its continuous hand-held strip."""

import argparse
import json
from collections import defaultdict
from itertools import pairwise
from math import dist, hypot
from pathlib import Path

from verify_band_row import midpoint, rigid_triangles, segment_hits
from verify_bodyweight_squat import sole_patch_areas
from verify_dumbbell_bench_press import world
from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces, triangle_axis_distance
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/band-pull-apart.glb"
MOTION_ID = "openbody-band-pull-apart"
DURATION = 5.2
CAMERAS = {"front": "Front · standing and raised", "side": "Side · right and raised"}
PHASES = {"setup": 0, "pull": .45, "hold": 2.10, "return": 2.65, "reset": 4.70}
GRIP_CENTER = (0, .063, 0)


def connected_strip(clip, faces, joints):
    neighbors = defaultdict(set)
    for tri in faces:
        for index in tri:
            neighbors[index].update(vertex for vertex in tri if vertex != index)
    seed = {index for index, bind in enumerate(clip.skin) if bind[0][0] in joints}
    pending = list(seed)
    strip = set()
    while pending:
        vertex = pending.pop()
        if vertex not in strip:
            strip.add(vertex)
            pending.extend(neighbors[vertex] - strip)
    assert len(strip) == 60 and len(seed) == 36
    assert sum(set(face) <= strip for face in faces) == 116, "Require a single capped strip from tail to tail"
    return strip


def hand_aperture(clip, strip, hand):
    ends = [clip.skin[index][0][1] for index in strip if clip.skin[index][0][0] == hand]
    axial = [point[0] for point in ends]
    assert len(ends) == 12 and min(axial) < -.047 and max(axial) > .047 and max(map(abs, axial)) > .077
    cross_section = max(hypot(y - GRIP_CENTER[1], z) for _, y, z in ends)
    hand_triangles = rigid_triangles(clip, hand, ends)
    radius = min(triangle_axis_distance(tuple((y - GRIP_CENTER[1], z) for _, y, z in face)) for face in hand_triangles)
    assert .0004 < radius - cross_section < .0012, "The strap must pass through a closed hand without clipping it"
    return radius - cross_section


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=36, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    info = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert info["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in info["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in info["coach"].values())
    assert all(min(sole_patch_areas(clip, start, ids[f"Toe contact.{side}"])) > .002 for side in "RL")
    arms = {side: [ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm")] for side in "RL"}
    stations = [[ids[f"Band strip {index} {edge}"] for edge in ("top", "bottom")] for index in range(1, 10)]
    band_joints = {joint for station in stations for joint in station}
    faces = mesh_faces(clip)
    strip = connected_strip(clip, faces, band_joints)
    hand_gaps = {side: hand_aperture(clip, strip, nodes[-1]) for side, nodes in arms.items()}
    stable = set(clip.joints) - band_joints - {joint for nodes in arms.values() for joint in nodes}
    torso_joints = {ids[name] for name in ("Pelvis", "Spine", "Neck", "Head")}
    torso_points = {index: skin_point(bind, start) for index, bind in enumerate(clip.skin)
                    if all(joint in torso_joints for joint, _, _ in bind)}
    shirt = [tuple(torso_points[index] for index in face) for face in faces if torso_points.keys() >= set(face)]

    spans, sags, widths = [], [], []
    near_chest = float("inf")
    shoulder_height = {side: world(start, nodes[0])[1] for side, nodes in arms.items()}
    for frame in range(round(60 * DURATION) + 1):
        pose = asset.sample(clip.tracks, frame / 60)
        for joint in stable:
            assert dist(pose[joint][0], start[joint][0]) < 1e-5, "Foot, head and torso positions must stay put"
            assert abs(sum(a * b for a, b in zip(pose[joint][1], start[joint][1], strict=True))) > .99999
        grips = {}
        for side, (upper, lower, palm) in arms.items():
            shoulder, elbow, wrist = [world(pose, joint) for joint in (upper, lower, palm)]
            assert 177 < angle_between(shoulder, elbow, wrist) < 180
            grip = world(pose, palm, GRIP_CENTER)
            assert angle_between(elbow, wrist, grip) > 179.85
            assert rotate(pose[palm][1], (0, 0, 1))[1] > .96, "Use an overhand grip"
            assert abs(shoulder[1] - shoulder_height[side]) < .001, "Shoulders do not lift"
            assert abs(grip[1] - shoulder[1]) < .025 and grip[2] < shoulder[2] - .040
            grips[side] = grip
        left, right = grips["L"], grips["R"]
        assert abs(right[0] + left[0]) < .001 and dist(left[1:], right[1:]) < .001
        spans.append(dist(left, right))
        rings = [tuple(world(pose, edge) for edge in pair) for pair in stations]
        centers = [midpoint(ring) for ring in rings]
        assert all(a[0] < b[0] for a, b in pairwise(centers)), "Central strip cannot double back"
        sags.append(midpoint((centers[0], centers[-1]))[1] - centers[4][1])
        widths.append(dist(*rings[4]))
        if spans[-1] > 1.59:
            for point in (rings[4][0], centers[4], rings[4][1]):
                x, y, z = point
                hits = segment_hits((x, y, z - .12), (x, y, z + .16), shirt)
                assert hits, "The band should have reached chest height"
                near_chest = min(near_chest, min(hits) * .28 - .12)

    pull, hold, returning, reset = (round(PHASES[name] * 60) for name in ("pull", "hold", "return", "reset"))
    assert .56 < spans[0] < .61 and 1.60 < spans[hold] < 1.66
    assert all(b >= a - .0001 for a, b in pairwise(spans[pull:hold+1]))
    assert all(b <= a + .0001 for a, b in pairwise(spans[returning:reset+1]))
    assert max(spans[hold:returning+1]) - min(spans[hold:returning+1]) < .00001
    assert abs(spans[0] - spans[-1]) < 1e-5
    assert .023 < sags[0] < .029 and 0 <= sags[hold] < .002
    assert .026 < widths[0] < .029 and .019 < widths[hold] < .022
    assert .004 < near_chest < .020, near_chest
    front, side = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[2] > .96 and side[0] < -.97
    bounds = camera_bounds(asset, clip.tracks, clip.vertices, ids, CAMERAS, duration=DURATION, weighted=blended)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "sha256": asset.digest, "contactSamples": len(spans), "cameraBounds": bounds,
            "gripSpanMm": [round(1000 * spans[frame], 3) for frame in (0, hold)],
            "midStripSagMm": [round(1000 * sags[frame], 3) for frame in (0, hold)],
            "midStripWidthMm": [round(1000 * widths[frame], 3) for frame in (0, hold)],
            "minimumCentralShirtClearanceMm": round(1000 * near_chest, 3),
            "handApertureClearancesMm": {side: round(1000 * gap, 4) for side, gap in hand_gaps.items()}, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
