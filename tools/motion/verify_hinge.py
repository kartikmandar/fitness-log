#!/usr/bin/env python3
"""Verify exported hip-hinge geometry, timing, contacts, and views."""

import argparse
from collections import Counter, defaultdict
import json
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_bodyweight_squat import sole_patch_areas
from verify_pushup import angle_between, camera_bounds, contact_clearance, load_repetition, rotate, skin_point


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/hip-hinge.glb"
MOTION_ID = "hip-hinge"
CONTACTS = ("Toe contact.R", "Toe contact.L")
CAMERAS = {"front": "Front · standing", "side": "Side · right"}


def verify_hinge_skin(clip, *, fabric_reference=0, edge_expansion_limit=None):
    primitive = clip.asset.model["meshes"][0]["primitives"][0]
    indices = [index for index, in clip.asset.accessor(primitive["indices"])]
    edges = Counter()
    for offset in range(0, len(indices), 3):
        a, b, c = indices[offset:offset + 3]
        for first, last in ((a, b), (b, c), (c, a)):
            edges[tuple(sorted((first, last)))] += 1
    assert all(count == 2 for count in edges.values()), "The avatar surface must have closed seams"
    neighbors = defaultdict(list)
    for first, last in edges:
        neighbors[first].append(last)
        neighbors[last].append(first)

    influences = [{joint for joint, _, _ in bind} for bind in clip.skin]
    for torso, limb in (("Spine", "Upper arm"), ("Pelvis", "Thigh")):
        root = clip.indexes[f"{limb}.R"]
        pending = [influences.index({root})]
        visited = set()
        while pending:
            vertex = pending.pop()
            if vertex not in visited:
                visited.add(vertex)
                pending.extend(neighbors[vertex])
        reached = {joint for vertex in visited if len(influences[vertex]) == 1 for joint in influences[vertex]}
        assert {clip.indexes[torso], clip.indexes[f"{limb}.L"]} <= reached, f"The limbs must join the {torso}"

    for side in "RL":
        for first, last in (("Spine", f"Upper arm.{side}"), (f"Upper arm.{side}", f"Forearm.{side}"),
                            ("Pelvis", f"Thigh.{side}"), (f"Thigh.{side}", f"Shin.{side}"),
                            (f"Shin.{side}", f"Shoe.{side}")):
            pair = {clip.indexes[first], clip.indexes[last]}
            assert influences.count(pair) >= 30, f"Expected blended deformation between {first} and {last}"

    weighted_indices = {index for index, joints in enumerate(influences) if len(joints) > 1}
    moving_edges = [(a, b) for a, b in edges if a in weighted_indices or b in weighted_indices]
    moving = {vertex for edge in moving_edges for vertex in edge}
    if fabric_reference is None:
        rest = clip.asset.accessor(primitive["attributes"]["POSITION"])
    else:
        reference = clip.asset.sample(clip.tracks, fabric_reference)
        rest = {index: skin_point(clip.skin[index], reference) for index in moving}
    deforming = [(a, b, dist(rest[a], rest[b])) for a, b in moving_edges]
    assert min(length for _, _, length in deforming) > .00025
    min_scale, max_scale, lowest = 1, 1, float("inf")
    limits = ([edge_expansion_limit(influences[a] | influences[b]) for a, b, _ in deforming]
              if edge_expansion_limit else [2] * len(deforming))
    for pose in clip.poses:
        points = {index: skin_point(clip.skin[index], pose) for index in moving}
        ratios = [dist(points[a], points[b]) / length for a, b, length in deforming]
        assert all(ratio < limit for ratio, limit in zip(ratios, limits, strict=True)), "A weighted region stretched beyond its limit"
        min_scale, max_scale = min(min_scale, *ratios), max(max_scale, *ratios)
        lowest = min(lowest, *(point[1] for point in points.values()))
    assert .28 < min_scale, (min_scale, max_scale)
    assert lowest > 0, "Weighted joints must remain above the floor"
    blended = [bind for bind in clip.skin if len(bind) > 1]
    return blended, {
        "weightedVertices": len(blended),
        "sampledSkinEdgeScale": [round(min_scale, 3), round(max_scale, 3)],
        "weightedMeshFloorClearanceMm": round(1000 * lowest, 3),
    }


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip)
    pose_indexes = clip.indexes
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    phases = metadata["coach"]
    assert {name: phase["start"] for name, phase in phases.items()} == {"setup": 0, "hinge": .4, "hold": 1.9, "stand": 2.3, "reset": 3.6}

    def joint(pose, name):
        return pose[pose_indexes[name]][0]

    top, depth = clip.poses[0], clip.poses[60]
    top_pelvis, down_pelvis = joint(top, "Pelvis"), joint(depth, "Pelvis")
    retreat = down_pelvis[2] - top_pelvis[2]
    fall = top_pelvis[1] - down_pelvis[1]
    assert .14 <= retreat <= .22 and .03 <= fall <= .12, "Hips should move rearward as the torso pitches"

    pitch_range = []
    for pose in clip.poses:
        pelvis, neck, head = [joint(pose, name) for name in ("Pelvis", "Neck", "Head")]
        pitch = degrees(atan2(pelvis[2] - neck[2], neck[1] - pelvis[1]))
        pitch_range.append(pitch)
        assert angle_between(pelvis, neck, head) > 179.5, "Head and neck must follow the torso"
        shoes = [joint(pose, name) for name in CONTACTS]
        assert abs(pelvis[0] - (shoes[0][0] + shoes[1][0]) / 2) < .001, "Unexpected lateral shift across the stance"
    assert 0 < pitch_range[0] < 6 and 40 < pitch_range[60] < 52
    assert all(a <= b + .001 for a, b in zip(pitch_range[:57], pitch_range[1:58]))
    assert max(pitch_range[57:70]) - min(pitch_range[57:70]) < .002, "The hinge should hold briefly at peak"
    assert all(a >= b - .001 for a, b in zip(pitch_range[69:108], pitch_range[70:109]))

    knee_ranges = {}
    knee_travel = 0
    for side in ("R", "L"):
        names = [f"{name}.{side}" for name in ("Thigh", "Shin", "Shoe")]
        points = [[joint(pose, name) for name in names] for pose in clip.poses]
        for hip, knee, ankle in points:
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            assert abs(knee[0] - ankle[0]) < .001, "Each knee should track in its foot’s sagittal plane"
            knee_travel = max(knee_travel, hypot(knee[0] - points[0][1][0], knee[2] - points[0][1][2]))
        start = 180 - angle_between(*points[0])
        peak = 180 - angle_between(*points[60])
        assert 4 < start < 11 and 21 < peak < 35, "Unexpected knee excursion for this model"
        knee_ranges[side] = [round(start, 2), round(peak, 2)]
    assert knee_travel < .025 and knee_travel * 2 < retreat, "The knees should travel much less than the hips"

    front, side = [rotate(top[pose_indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[2] > .999 and side[0] < -.999, "Expected true front and profile cameras"
    drift, floor = contact_clearance(clip, CONTACTS)
    sole_areas = {name: [round(area * 1_000_000, 1) for area in sole_patch_areas(clip, top, pose_indexes[name])]
                  for name in CONTACTS}
    if bounds_output:
        bounds = camera_bounds(clip.asset, clip.tracks, clip.vertices, pose_indexes, CAMERAS, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": clip.asset.bytes,
        "sha256": clip.asset.digest,
        "jointCount": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "animationSeconds": 4.0,
        "footAnchorDriftMm": round(1000 * drift, 5),
        "greatestSoleClearanceMm": round(1000 * floor, 3),
        "heelAndForefootContactAreasMm2": sole_areas,
        "peakHipRetreatCm": round(100 * retreat, 2),
        "peakTorsoPitchDegrees": round(pitch_range[60], 2),
        "topAndPeakKneeFlexionDegrees": knee_ranges,
        "maximumKneeTravelCm": round(100 * knee_travel, 2),
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
