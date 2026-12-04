#!/usr/bin/env python3
"""Verify the exported High Plank contact, alignment, phases and framing."""

import argparse
import gzip
import json
from math import dist
from pathlib import Path

from verify_forearm_plank import knee_contact_geometry, supporting_vertices
from verify_hinge import verify_hinge_skin
from verify_pushup import (
    angle_between, camera_bounds, combine, load_repetition, rotate, rotation_rows, skin_point, vertices_by_joint,
)

DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/high-plank.glb"
MOTION_ID = "openyoga-plank"
DURATION = 8.0
CAMERAS = {"front": "Front · hand alignment", "side": "Side · shoulder stack",
           "extra": "Three-quarter · palms and toes"}
PHASES = {"setup": 0.0, "extend": .45, "hold": 1.65, "lower": 5.65, "reset": 7.20}
SUPPORTS = tuple(f"{part}.{side}" for side in "RL" for part in ("Palm", "Toe contact"))


def extent(points, axis):
    values = [point[axis] for point in points]
    return max(values) - min(values)


def held_camera_checks(clip, held):
    indexes = clip.indexes
    for view, name in CAMERAS.items():
        _, rotation = held[indexes[name]]
        look = rotate(rotation, (0, 0, 1))
        if view == "side":
            assert look[0] > .99 and abs(look[1]) < .06, "Side frames the shoulder and wrist stack"
            continue
        screen_right = rotate(rotation, (1, 0, 0))
        for joint, minimum in (("Palm", .15), ("Toe contact", .07)):
            right, left = (held[indexes[f"{joint}.{side}"]][0] for side in "RL")
            separation = abs(sum(axis * (r - l) for axis, r, l in zip(screen_right, right, left, strict=True)))
            assert separation > minimum, f"The {view} camera must separate both {joint} contacts"


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True)
    asset, indexes = clip.asset, clip.indexes
    # Measure trouser deformation against partially bent knees, before the
    # cloth has folded onto the mat or straightened in the hold.
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=1.15)
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert {key: item["start"] for key, item in metadata["coach"].items()} == PHASES
    assert all(item["cue"].strip() for item in metadata["coach"].values())
    assert metadata["form_source"] == "https://www.nasm.org/resource-center/exercise-library/straight-arm-plank"

    start = clip.poses[0]
    mat = indexes["Exercise mat"]
    mat_primitive, = asset.model["meshes"][asset.model["nodes"][mat]["mesh"]]["primitives"]
    mat_vertices = asset.accessor(mat_primitive["attributes"]["POSITION"])
    assert max(y for _, y, _ in mat_vertices) == 0
    vertices = vertices_by_joint(clip.vertices)
    patches = {name: supporting_vertices(clip, indexes[name], vertices[indexes[name]]) for name in SUPPORTS}
    for name, patch in patches.items():
        if name.startswith("Palm"):
            assert len(patch) >= 20 and extent(patch, 0) > .066 and extent(patch, 1) > .088
        else:
            # The heel is raised. Require a patch across several forefoot
            # rings rather than a single lowest point on the curved shoe.
            assert len(patch) >= 8 and extent(patch, 0) > .030 and extent(patch, 1) > .060
    knee_surfaces = {side: knee_contact_geometry(clip, side) for side in "RL"}

    start_lift, start_hold, start_lower, start_reset = (round(60 * PHASES[key])
                                                       for key in ("extend", "hold", "lower", "reset"))
    held = asset.sample(clip.tracks, start_hold / 60)
    contact_drift = contact_clearance = hold_drift = shoulder_offset = 0
    floor_clearance = float("inf")
    knee_heights = {side: [] for side in "RL"}
    elbow_angles, body_angles = [], []
    for frame in range(round(60 * DURATION) + 1):
        pose = asset.sample(clip.tracks, frame / 60)
        assert pose[mat] == start[mat]
        heights = []
        for joint, points in vertices.items():
            origin, rotation = pose[joint]
            row = rotation_rows(rotation)[1]
            heights.append(origin[1] + min(sum(a * b for a, b in zip(row, point)) for point in points))
        floor_clearance = min(floor_clearance, *heights, *(skin_point(bind, pose)[1] for bind in blended))
        assert floor_clearance > -.001, f"The avatar crosses the mat at frame {frame}"

        for name, patch in patches.items():
            joint = indexes[name]
            origin, rotation = pose[joint]
            for point in patch:
                contact = combine(origin, rotate(rotation, point))
                initial = combine(start[joint][0], rotate(start[joint][1], point))
                contact_clearance = max(contact_clearance, abs(contact[1]))
                contact_drift = max(contact_drift, dist(contact, initial))

        holding = start_hold <= frame <= start_lower
        if holding:
            hold_drift = max(hold_drift, *(dist(pose[joint][0], held[joint][0]) for joint in clip.joints))
            head = pose[indexes["Head"]][0]
            pelvis = pose[indexes["Pelvis"]][0]
            assert angle_between(head, pose[indexes["Neck"]][0], pelvis) > 179.5

        for side in "RL":
            shoulder, elbow, wrist, hip, knee, ankle = (
                pose[indexes[f"{name}.{side}"]][0] for name in ("Upper arm", "Forearm", "Palm", "Thigh", "Shin", "Shoe")
            )
            lengths = (dist(shoulder, elbow), dist(elbow, wrist), dist(hip, knee), dist(knee, ankle))
            assert all(abs(a - b) < .001 for a, b in zip(lengths, (.309, .27, .395, .365), strict=True))
            knee_height = min(skin_point(bind, pose)[1] for bind in knee_surfaces[side])
            knee_heights[side].append(knee_height)
            if frame <= start_lift or frame >= start_reset:
                assert 0 < knee_height < .003, "Both knees rest on the mat"
            if holding:
                shoulder_offset = max(shoulder_offset, dist(shoulder[::2], wrist[::2]))
                elbow_angles.append(angle_between(shoulder, elbow, wrist))
                body_angles.append(angle_between(head[1:], pelvis[1:], ankle[1:]))
                assert angle_between(hip, knee, ankle) > 175

    assert contact_drift < .001 and contact_clearance < .001
    assert hold_drift < .002 and shoulder_offset < .02
    assert min(elbow_angles) > 175 and min(body_angles) > 179
    for heights in knee_heights.values():
        assert min(heights[start_hold:start_lower + 1]) > .16
        assert all(a <= b + .00015 for a, b in zip(heights[start_lift:start_hold], heights[start_lift + 1:start_hold + 1]))
        assert all(a >= b - .00015 for a, b in zip(heights[start_lower:start_reset], heights[start_lower + 1:start_reset + 1]))
    held_camera_checks(clip, held)

    if bounds_output:
        geometry = clip.vertices + [(mat, point) for point in mat_vertices]
        bounds = camera_bounds(asset, clip.tracks, geometry, indexes, CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    compressed = len(gzip.compress(path.read_bytes(), compresslevel=9, mtime=0))
    assert compressed < 150 * 1024
    return {
        "bytes": asset.bytes, "compressedBytes": compressed, "sha256": asset.digest,
        "animationSeconds": DURATION, "holdSeconds": PHASES["lower"] - PHASES["hold"],
        "samples": round(60 * DURATION) + 1,
        "plantedPalmVertices": min(len(points) for name, points in patches.items() if name.startswith("Palm")),
        "plantedForefootVertices": min(len(points) for name, points in patches.items() if name.startswith("Toe")),
        "maxContactDriftMm": round(contact_drift * 1000, 4),
        "maxContactClearanceMm": round(contact_clearance * 1000, 3),
        "minFloorClearanceMm": round(floor_clearance * 1000, 3),
        "maxShoulderWristOffsetMm": round(shoulder_offset * 1000, 4),
        "holdJointDriftMm": round(hold_drift * 1000, 4),
        "minHoldElbowDegrees": round(min(elbow_angles), 2),
        "minHoldBodyLineDegrees": round(min(body_angles), 2),
        "minHoldKneeClearanceMm": round(1000 * min(min(heights[start_hold:start_lower + 1])
                                                   for heights in knee_heights.values()), 2),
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
