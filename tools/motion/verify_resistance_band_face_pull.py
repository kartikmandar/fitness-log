#!/usr/bin/env python3
"""Verify the face pull's exported grips, elastic branches, posture and cameras."""

import argparse
import gzip
import json
from math import dist
from pathlib import Path

from verify_band_row import segment_hits
from verify_dumbbell_bench_press import world
from verify_forearm_plank import supporting_vertices
from verify_hinge import verify_hinge_skin
from verify_kneeling_band_lat_pulldown import band_ends, closed_grip, distance_to_segment
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, combine, load_repetition, rotate, skin_point, vertices_by_joint

DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/resistance-band-face-pull.glb"
MOTION_ID = "oedb-1732"
ANCHOR = "Face-height anchor fixture"
DURATION = 5.2
CAMERAS = {"front": "Front · hand paths", "side": "Side · anchor and wrists",
           "extra": "Three-quarter · both grips"}
PHASES = {"setup": 0.0, "pull": .45, "hold": 2.10, "return": 2.60, "reset": 4.65}
GRIP_Y = .059
BRANCH_RADIUS = .0074


def fixture_geometry(clip):
    asset = clip.asset
    index = clip.indexes[ANCHOR]
    primitive, = asset.model["meshes"][asset.model["nodes"][index]["mesh"]]["primitives"]
    points = asset.accessor(primitive["attributes"]["POSITION"])
    origin, rotation = clip.poses[0][index]
    world_points = [combine(origin, rotate(rotation, point)) for point in points]
    elements = [vertex for vertex, in asset.accessor(primitive["indices"])]
    faces = [tuple(world_points[index] for index in elements[start:start + 3])
             for start in range(0, len(elements), 3)]
    return points, faces


def camera_clearance(clip, fixture, palms):
    indexes = clip.indexes
    counted = 0
    seconds = (0, 1.15, PHASES["hold"], 3.55)
    for view, name in CAMERAS.items():
        _, rotation = clip.poses[0][indexes[name]]
        ray = tuple(value * 3 for value in rotate(rotation, (0, 0, 1)))
        screen_right = rotate(rotation, (1, 0, 0))
        for timestamp in seconds:
            pose = clip.asset.sample(clip.tracks, timestamp)
            right, left = (world(pose, palms[side], (0, GRIP_Y, 0)) for side in "RL")
            separation = abs(sum(axis * (r - l) for axis, r, l in zip(screen_right, right, left, strict=True)))
            if view != "side":
                assert separation > .13, f"The {view} camera should show both grips separately"
            for side, index in palms.items():
                points = [skin_point(bind, pose) for bind in clip.skin if len(bind) == 1 and bind[0][0] == index]
                assert points
                assert all(not segment_hits(point, combine(point, ray), fixture) for point in points), (
                    f"The upright must not cover the {side} grip in {view} at {timestamp}s"
                )
                counted += len(points)
    return counted


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=20, smooth_skin=True)
    asset, ids, first = clip.asset, clip.indexes, clip.poses[0]
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    info = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert {name: part["start"] for name, part in info["coach"].items()} == PHASES
    assert all(part["cue"].strip() for part in info["coach"].values()) and len(info["form_sources"]) == 2
    frame_points, fixture = fixture_geometry(clip)
    faces = mesh_faces(clip)
    palms = {side: ids[f"Palm.{side}"] for side in "RL"}
    anchors = {side: ids[f"Anchor attachment.{side}"] for side in "RL"}
    endpoints = {side: band_ends(clip, faces, palms[side], anchors[side]) for side in "RL"}
    wrap_clearance = min(closed_grip(clip, faces, palm) for palm in palms.values())
    rigid = vertices_by_joint(clip.vertices)
    feet = {ids[f"Toe contact.{side}"]: supporting_vertices(clip, ids[f"Toe contact.{side}"],
                                                             rigid[ids[f"Toe contact.{side}"]]) for side in "RL"}
    assert min(map(len, feet.values())) >= 10, "Both shoes must have a planted sole patch"
    head = ids["Head"]
    steady = [ids[name] for name in ("Pelvis", "Spine", "Neck", "Head")]
    hold_start, release, reset = (round(60 * PHASES[name]) for name in ("hold", "return", "reset"))
    branch_lengths = {side: [] for side in "RL"}
    elbow_angles = {side: [] for side in "RL"}
    shoulder_depth, hand_paths = {side: [] for side in "RL"}, {side: [] for side in "RL"}
    max_support_drift = max_posture_drift = max_anchor_drift = 0
    min_face_gap, min_floor = float("inf"), float("inf")

    for number in range(round(60 * DURATION) + 1):
        pose = asset.sample(clip.tracks, number / 60)
        assert pose[ids[ANCHOR]] == first[ids[ANCHOR]]
        max_posture_drift = max(max_posture_drift, *(dist(world(pose, index), world(first, index)) for index in steady))
        for joint, patch in feet.items():
            max_support_drift = max(max_support_drift, *(dist(world(pose, joint, point), world(first, joint, point))
                                                         for point in patch))
        if number % 5 == 0:
            min_floor = min(min_floor, *(skin_point(bind, pose)[1] for bind in clip.skin))
        face_points = [world(pose, head, point) for point in rigid[head]]
        for side, sign in (("R", 1), ("L", -1)):
            palm = palms[side]
            shoulder, elbow, wrist = (world(pose, ids[f"{joint}.{side}"]) for joint in ("Upper arm", "Forearm", "Palm"))
            hand = world(pose, palm, (0, GRIP_Y, 0))
            fixed, tied = endpoints[side]
            anchor = world(pose, anchors[side], fixed)
            end = world(pose, palm, tied)
            max_anchor_drift = max(max_anchor_drift, dist(anchor, world(first, anchors[side], fixed)))
            branch_lengths[side].append(dist(anchor, end))
            hand_paths[side].append(hand)
            elbow_angles[side].append(angle_between(shoulder, elbow, wrist))
            shoulder_depth[side].append(shoulder[2])
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .270) < .001
            assert angle_between(elbow, wrist, hand) > 179.5, "Maintain a neutral wrist"
            assert sign * end[0] > .13 and sign * anchor[0] > .02
            min_face_gap = min(min_face_gap, *(distance_to_segment(point, anchor, end) - BRANCH_RADIUS
                                              for point in face_points))
            # The receiver sits at the end of each branch. The rest of the
            # branch leaves it on the exerciser-facing side of the mount.
            inset = tuple(a + .025 * (b - a) for a, b in zip(anchor, end, strict=True))
            assert not segment_hits(inset, end, fixture), "The band must clear the fixture after the attachment"
            if hold_start <= number <= release:
                assert abs(elbow[1] - shoulder[1]) < .06 and abs(shoulder[1] - world(first, ids[f"Upper arm.{side}"])[1]) < .01
                assert abs(elbow[0]) - abs(shoulder[0]) > .28
                assert abs(hand[1] - anchor[1]) < .035 and abs(hand[0]) > .30
        assert dist(hand_paths["R"][-1], hand_paths["L"][-1]) > .35

    assert min_floor > -.001
    assert max(max_support_drift, max_posture_drift, max_anchor_drift) < .0002
    assert min_face_gap > .09, "The modeled band must stay clear of the face"
    for side in "RL":
        lengths, elbows, hands, shoulders = (group[side] for group in
                                              (branch_lengths, elbow_angles, hand_paths, shoulder_depth))
        assert 154 < elbows[0] < 170 and 62 < elbows[hold_start] < 80
        assert shoulders[hold_start] - shoulders[0] > .035, "Show the shoulders drawing back"
        assert hands[hold_start][2] - hands[0][2] > .39, "The grips travel toward the lifter"
        assert .37 < lengths[hold_start] - lengths[0] < .53
        assert all(a <= b + .00008 for a, b in zip(lengths[:hold_start], lengths[1:hold_start + 1]))
        assert max(lengths[hold_start:release + 1]) - min(lengths[hold_start:release + 1]) < .0001
        assert all(a >= b - .00008 for a, b in zip(lengths[release:reset], lengths[release + 1:reset + 1]))
        assert dist(hands[0], hands[-1]) < .00005 and abs(lengths[0] - lengths[-1]) < .00005
    visible = camera_clearance(clip, fixture, palms)
    if bounds_output:
        geometry = clip.vertices + [(ids[ANCHOR], point) for point in frame_points]
        bounds = camera_bounds(asset, clip.tracks, geometry, ids, CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    compressed = len(gzip.compress(path.read_bytes(), compresslevel=9, mtime=0))
    assert compressed < 150 * 1024
    return {
        "bytes": asset.bytes, "compressedBytes": compressed, "sha256": asset.digest,
        "duration": DURATION, "samples": round(60 * DURATION) + 1,
        "elbowAngles": [round(elbow_angles["R"][sample], 2) for sample in (0, hold_start, -1)],
        "branchLengthsMm": [round(1000 * branch_lengths["R"][sample], 3) for sample in (0, hold_start, -1)],
        "minFaceClearanceMm": round(1000 * min_face_gap, 3),
        "minFingerShaftClearanceMm": round(1000 * wrap_clearance, 3),
        "maxAnchorDriftMm": round(1000 * max_anchor_drift, 4),
        "maxSupportDriftMm": round(1000 * max_support_drift, 4),
        "maxPostureDriftMm": round(1000 * max_posture_drift, 4),
        "clearGripRays": visible,
        **skin_metrics,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))


if __name__ == "__main__":
    main()
