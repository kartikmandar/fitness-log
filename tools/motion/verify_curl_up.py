#!/usr/bin/env python3
"""Verify the short curl-up's continuous torso mesh, contacts, and controlled lift."""

import argparse
import json
from math import acos, degrees, dist
from pathlib import Path

from verify_bodyweight_squat import sole_patch_areas
from verify_hinge import verify_hinge_skin
from verify_pushup import (
    angle_between, camera_bounds, combine, contact_clearance, load_repetition, rotate, rotation_rows,
    vertices_by_joint,
)


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/short-curl-up.glb"
MOTION_ID = "short-curl-up"
CAMERAS = {"front": "Front · overhead", "side": "Side · right"}
SHOES = ("Toe contact.R", "Toe contact.L")
SOLE_POINTS = ((0, -.097, -.026), (0, .103, -.026))


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip)
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    phases = metadata["coach"]
    assert sorted(phases, key=lambda phase: phases[phase]["start"]) == ["setup", "curl", "top", "lower", "reset"]
    assert phases["setup"]["start"] == 0 and phases["reset"]["start"] < 4
    assert all(phase["cue"].strip() for phase in phases.values())

    indexes = clip.indexes
    start = clip.poses[0]
    vertices = vertices_by_joint(clip.vertices)
    pelvis, spine = indexes["Pelvis"], indexes["Spine"]
    body_primitive = clip.asset.model["meshes"][0]["primitives"][0]
    triangles = [index for index, in clip.asset.accessor(body_primitive["indices"])]
    joined = sum({joint for v in triangles[i:i + 3] for joint, _, _ in clip.skin[v]} == {pelvis, spine}
                 for i in range(0, len(triangles), 3))
    assert joined >= 32, "Torso surface should connect the stationary lower and moving upper sections"

    mat = indexes["Exercise mat"]
    mesh = clip.asset.model["nodes"][mat]["mesh"]
    primitive = clip.asset.model["meshes"][mesh]["primitives"][0]
    mat_vertices = clip.asset.accessor(primitive["attributes"]["POSITION"])
    assert max(y for _, y, _ in mat_vertices) == 0

    feet = {indexes[name]: [min(vertices[indexes[name]], key=lambda p: dist(p, point)) for point in SOLE_POINTS]
            for name in SHOES}
    for points in feet.values():
        assert all(dist(mesh, expected) < 1e-5 for mesh, expected in zip(points, SOLE_POINTS)), "Require real heel and forefoot vertices"
    assert all(min(sole_patch_areas(clip, start, indexes[name])) > .0005 for name in SHOES)
    lower_back = [p for p in vertices[pelvis] if abs(p[0]) < .001 and .09 < p[1] < .212 and p[2] > .098]
    assert len(lower_back) == 2, "Retrieve a lower-back garment point at each support ring"
    fixed = {pelvis} | {indexes[f"{name}.{side}"] for name in ("Thigh", "Shin", "Shoe", "Toe contact") for side in "RL"}

    pelvis_drift, foot_clearance, lumbar_drift, neck_deviation = 0, 0, 0, 0
    hand_rise, hand_advance = 0, 0
    lower_back_gap = 0
    shoulder_heights, back_edges, head_edges, torso_angles = [], [], [], []
    for frame in range(241):
        pose = clip.asset.sample(clip.tracks, frame / 60)

        def world(name):
            return pose[indexes[name]][0]

        assert pose[mat] == start[mat]
        for joint in fixed:
            p, q = pose[joint]
            position, rotation = start[joint]
            assert dist(p, position) < .001
            assert abs(sum(a * b for a, b in zip(q, rotation))) > .99999
        pelvis_drift = max(pelvis_drift, dist(pose[pelvis][0], start[pelvis][0]))
        lumbar_drift = max(lumbar_drift, dist(pose[spine][0], start[spine][0]))
        origin, rotation = pose[pelvis]
        lower_heights = [combine(origin, rotate(rotation, point))[1] for point in lower_back]
        assert min(lower_heights) >= -.0005, "Do not cross the mat with the lumbar fabric"
        lower_back_gap = max(lower_back_gap, *(abs(height) for height in lower_heights))
        for joint, points in feet.items():
            origin, rotation = pose[joint]
            foot_clearance = max(foot_clearance, *(abs(combine(origin, rotate(rotation, point))[1]) for point in points))

        left, right, head, neck = [world(name) for name in ("Upper arm.L", "Upper arm.R", "Head", "Neck")]
        center = tuple((a + b) / 2 for a, b in zip(left, right, strict=True))
        shoulder_heights.append(center[1])
        assert abs(right[1] - left[1]) < .001 and abs(right[2] - left[2]) < .001, "Both shoulders lift evenly"
        assert abs(dist(center, pose[spine][0]) - .324) < .001 and abs(dist(neck, head) - .125) < .001
        head_axis = rotate(pose[indexes["Head"]][1], (0, 1, 0))
        neck_deviation = max(neck_deviation, 180 - angle_between(neck, head, combine(head, head_axis)))
        spine_axis = rotate(pose[spine][1], (0, 1, 0))
        pelvis_axis = rotate(pose[pelvis][1], (0, 1, 0))
        alignment = sum(a * b for a, b in zip(spine_axis, pelvis_axis, strict=True))
        torso_angles.append(degrees(acos(max(-1, min(1, alignment)))))

        for side in "RL":
            hand = world(f"Palm.{side}")
            hand_start = start[indexes[f"Palm.{side}"]][0]
            hand_rise = max(hand_rise, hand[1] - hand_start[1])
            hand_advance = max(hand_advance, hand[2] - hand_start[2])
            for proximal, distal, expected in (("Upper arm", "Forearm", .309), ("Forearm", "Palm", .270)):
                assert abs(dist(world(f"{proximal}.{side}"), world(f"{distal}.{side}")) - expected) < .001
        assert abs(world("Palm.R")[1] - world("Palm.L")[1]) < .001, "Hands travel evenly"

        for joint, surfaces in ((spine, back_edges), (indexes["Head"], head_edges)):
            origin, rotation = pose[joint]
            ay = rotation_rows(rotation)[1]
            region = (vertex for vertex in vertices[joint] if joint != spine or .15 < vertex[1] < .35)
            surfaces.append(min(origin[1] + sum(a * b for a, b in zip(ay, vertex)) for vertex in region))

    lift = shoulder_heights[120] - shoulder_heights[0]
    assert max(pelvis_drift, foot_clearance, lumbar_drift) < .001
    assert lower_back_gap < .001, "The lower-back fabric must remain supported while the shoulders lift"
    assert .074 < lift < .11 and .05 < back_edges[120] < .08 and .105 < head_edges[120] < .16
    assert max(abs(back_edges[0]), abs(head_edges[0])) < .001
    assert 15 < max(torso_angles) < 18 and neck_deviation < 4
    assert .009 < hand_advance < .025 and .010 < hand_rise < lift / 3, "Relaxed arms follow the curl low beside the hips"
    assert all(a <= b + 1e-5 for a, b in zip(shoulder_heights[:114], shoulder_heights[1:115]))
    assert max(shoulder_heights[114:139]) - min(shoulder_heights[114:139]) < 1e-5
    assert all(a >= b - 1e-5 for a, b in zip(shoulder_heights[138:216], shoulder_heights[139:217]))

    front, side = [rotate(start[indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front[1] < -.999 and side[0] < -.999, "Expected overhead anatomical front and true right profile"
    _, anchored = contact_clearance(clip, (*SHOES, "Pelvis"))
    if bounds_output:
        framed_vertices = clip.vertices + [(mat, point) for point in mat_vertices]
        bounds = camera_bounds(clip.asset, clip.tracks, framed_vertices, indexes, CAMERAS, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")

    return {
        "bytes": clip.asset.bytes,
        "sha256": clip.asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "connectedTorsoTriangles": joined,
        "animationSamples": len(clip.poses),
        "contactSamples": len(shoulder_heights),
        "shoulderLiftMm": round(1000 * lift, 3),
        "peakUpperBackClearanceMm": round(1000 * back_edges[120], 3),
        "anchorsMaxClearanceMm": round(1000 * anchored, 3),
        "maximumSoleClearanceMm": round(1000 * foot_clearance, 3),
        "lowerBackContactGapMm": round(1000 * lower_back_gap, 3),
        "pelvisDriftMm": round(1000 * pelvis_drift, 3),
        "lumbarDriftMm": round(1000 * lumbar_drift, 3),
        "neckDeviationDegrees": round(neck_deviation, 2),
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
