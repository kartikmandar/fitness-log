#!/usr/bin/env python3
"""Verify the forearm plank's mat contacts, knee travel, alignment, and loop."""

import argparse
import gzip
import json
from math import dist
from pathlib import Path

from verify_hinge import verify_hinge_skin
from verify_pushup import (
    angle_between, camera_bounds, combine, load_repetition, rotate, rotation_rows, skin_point, vertices_by_joint,
)


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/forearm-plank.glb"
MOTION_ID = "oedb-2507"
DURATION = 6.0
CAMERAS = {"front": "Front · overhead", "side": "Side · right"}
CONTACTS = tuple(f"{part}.{side}" for side in "RL" for part in ("Forearm", "Palm", "Toe contact"))


def knee_contact_geometry(clip, side):
    shin = clip.indexes[f"Shin.{side}"]
    rest = clip.poses[0]
    return [bind for bind in clip.skin if any(joint == shin and abs(point[1]) < .087 for joint, point, _ in bind)
            and dist(skin_point(bind, rest), rest[shin][0]) < .104]


def supporting_vertices(clip, joint, points):
    origin, rotation = clip.poses[0][joint]
    return [point for point in points if abs(combine(origin, rotate(rotation, point))[1]) < .001]


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip)
    asset, indexes = clip.asset, clip.indexes
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["exercise_id"] == MOTION_ID
    assert metadata["form_review"] == "Source-referenced original form illustration"
    phases = metadata["coach"]
    assert sorted(phases, key=lambda phase: phases[phase]["start"]) == ["setup", "lift", "hold", "lower", "reset"]
    assert phases["setup"]["start"] == 0
    assert 2.5 < phases["lower"]["start"] - phases["hold"]["start"] < 3
    assert all(phase["cue"].strip() for phase in phases.values())

    mat = indexes["Exercise mat"]
    primitive, = asset.model["meshes"][asset.model["nodes"][mat]["mesh"]]["primitives"]
    mat_vertices = asset.accessor(primitive["attributes"]["POSITION"])
    mat_x, mat_y, mat_z = zip(*mat_vertices)
    assert max(mat_y) == 0 and -.02 < min(mat_y) < -.01, "Expected a narrow mat with its upper surface at zero."

    vertices = vertices_by_joint(clip.vertices)
    start = clip.poses[0]
    anchors = [indexes[name] for name in CONTACTS]
    anchor_points = {}
    for joint in anchors:
        _, rotation = start[joint]
        anchor_points[joint] = min(vertices[joint], key=lambda vertex: rotate(rotation, vertex)[1])
    forearm_patch = {}
    for side in "RL":
        forearm = indexes[f"Forearm.{side}"]
        patch = supporting_vertices(clip, forearm, vertices[forearm])
        across, along, _ = zip(*patch, strict=True)
        assert len(patch) >= 8 and max(across) - min(across) > .022 and max(along) - min(along) > .085
        forearm_patch[forearm] = patch
    knee_surfaces = {side: knee_contact_geometry(clip, side) for side in "RL"}
    for knee in knee_surfaces.values():
        assert sum(abs(skin_point(bind, start)[1]) < .001 for bind in knee) >= 5

    first_hold = round(60 * phases["hold"]["start"])
    last_hold = round(60 * phases["lower"]["start"])
    last_setup = round(60 * phases["lift"]["start"])
    first_reset = round(60 * phases["reset"]["start"])
    held = clip.asset.sample(clip.tracks, first_hold / 60)
    knee_heights = {side: [] for side in "RL"}
    elbow_angles, knee_angles = [], []
    contact_drift = contact_clearance = hold_drift = shoulder_offset = 0
    floor_clearance = 1

    for frame in range(round(60 * DURATION) + 1):
        pose = asset.sample(clip.tracks, frame / 60)
        assert pose[mat] == start[mat]
        heights = {}
        for joint, points in vertices.items():
            origin, rotation = pose[joint]
            row = rotation_rows(rotation)[1]
            heights[joint] = origin[1] + min(sum(a * b for a, b in zip(row, point)) for point in points)
        floor_clearance = min(floor_clearance, *heights.values(), *(skin_point(bind, pose)[1] for bind in blended))
        assert floor_clearance > -.001, f"The avatar crosses the mat at frame {frame}."

        for joint, anchor in anchor_points.items():
            origin, rotation = pose[joint]
            support = combine(origin, rotate(rotation, anchor))
            initial = combine(start[joint][0], rotate(start[joint][1], anchor))
            contact_drift = max(contact_drift, dist(support, initial))
            contact_clearance = max(contact_clearance, abs(support[1]))
            assert min(mat_x) < support[0] < max(mat_x) and min(mat_z) < support[2] < max(mat_z)
        for joint, patch in forearm_patch.items():
            origin, rotation = pose[joint]
            for point in patch:
                contact = combine(origin, rotate(rotation, point))
                initial = combine(start[joint][0], rotate(start[joint][1], point))
                assert abs(contact[1]) < .001 and dist(contact, initial) < .001

        holding = first_hold <= frame <= last_hold
        if holding:
            hold_drift = max(hold_drift, *(dist(pose[joint][0], held[joint][0]) for joint in clip.joints))
            head, neck, pelvis = (pose[indexes[name]][0] for name in ("Head", "Neck", "Pelvis"))
            assert abs(angle_between(head, neck, pelvis) - 180) < .3, "The neck should follow the torso."

        for side in "RL":
            shoulder, elbow, palm, hip, knee, ankle = (
                pose[indexes[f"{name}.{side}"]][0]
                for name in ("Upper arm", "Forearm", "Palm", "Thigh", "Shin", "Shoe")
            )
            lengths = (dist(shoulder, elbow), dist(elbow, palm), dist(hip, knee), dist(knee, ankle))
            assert all(abs(a - b) < .001 for a, b in zip(lengths, (.309, .27, .395, .365)))
            assert abs(hip[0] - knee[0]) < .001 and abs(knee[0] - ankle[0]) < .001
            knee_height = min(skin_point(bind, pose)[1] for bind in knee_surfaces[side])
            knee_heights[side].append(knee_height)
            if frame <= last_setup or frame >= first_reset:
                assert abs(knee_height) < .003, "Both knees should rest on the mat during setup and release."
            if holding:
                shoulder_offset = max(shoulder_offset, dist(elbow[::2], shoulder[::2]))
                elbow_angles.append(angle_between(shoulder, elbow, palm))
                knee_angles.append(angle_between(hip, knee, ankle))
                assert angle_between(shoulder[1:], hip[1:], ankle[1:]) > 179

    assert contact_drift < .001 and contact_clearance < .003
    assert hold_drift < .002 and shoulder_offset < .002
    assert all(88 < value < 94 for value in elbow_angles)
    assert all(176 < value < 180 for value in knee_angles)
    for heights in knee_heights.values():
        assert min(heights[first_hold:last_hold + 1]) > .105, "Both knees should clear the mat in the hold."
        assert all(a <= b + .0001 for a, b in zip(heights[last_setup:first_hold], heights[last_setup + 1:first_hold + 1]))
        assert all(a >= b - .0001 for a, b in zip(heights[last_hold:first_reset], heights[last_hold + 1:first_reset + 1]))

    if bounds_output:
        framing = clip.vertices + [(mat, point) for point in mat_vertices]
        bounds = camera_bounds(asset, clip.tracks, framing, indexes, CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")

    compressed_bytes = len(gzip.compress(path.read_bytes(), compresslevel=9, mtime=0))
    assert compressed_bytes < 150 * 1024, "The compressed clip must fit the serving budget."
    return {
        "bytes": asset.bytes,
        "compressedBytes": compressed_bytes,
        "sha256": asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "animationSeconds": DURATION,
        "holdSeconds": round(phases["lower"]["start"] - phases["hold"]["start"], 2),
        "worstContactDriftMm": round(contact_drift * 1000, 4),
        "highestPlantedContactMm": round(contact_clearance * 1000, 3),
        "lowestSkinnedVertexMm": round(floor_clearance * 1000, 3),
        "holdJointDriftMm": round(hold_drift * 1000, 4),
        "holdShoulderElbowOffsetMm": round(shoulder_offset * 1000, 4),
        "holdElbowDegrees": [round(min(elbow_angles), 2), round(max(elbow_angles), 2)],
        "holdKneeDegrees": [round(min(knee_angles), 2), round(max(knee_angles), 2)],
        "minimumHeldKneeClearanceMm": round(min(min(heights[first_hold:last_hold + 1])
                                               for heights in knee_heights.values()) * 1000, 2),
        "plantedForearmMeshPoints": min(map(len, forearm_patch.values())),
        **skin_metrics,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path, help="Write full-motion projected bounds for the web viewer")
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))


if __name__ == "__main__":
    main()
