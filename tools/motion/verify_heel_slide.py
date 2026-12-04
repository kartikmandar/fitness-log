#!/usr/bin/env python3
"""Verify the right heel slide's skinned contact, joint motion, and camera framing."""

import argparse
import gzip
import json
from math import dist
from pathlib import Path

from verify_pushup import angle_between, camera_bounds, combine, contact_clearance, load_repetition, rotate, skin_point, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/knee-warmup-slide.glb"
MOTION_ID = "knee-warmup-slide"
CAMERAS = {"front": "Front · foot end", "side": "Side · right", "extra": "Front · overhead"}
DORMANT_CAMERA = "Three-quarter · right"
CAMERA_NODE_ORDER = (CAMERAS["extra"], CAMERAS["side"], DORMANT_CAMERA, CAMERAS["front"])
MAT = "Heel slide mat"


def verify_supine_knee_cameras(clip):
    """Check all four baked orthographic cameras against the actual rig."""
    model = clip.asset.model
    cameras = [node for node in model["nodes"] if "camera" in node]
    names = [node["name"] for node in cameras]
    assert tuple(names) == CAMERA_NODE_ORDER
    assert [node["camera"] for node in cameras] == list(range(4))
    start = clip.poses[0]
    directions = {}
    focal_joints = [clip.indexes[name] for name in ("Pelvis", "Head", "Shin.R", "Shoe.R", "Shoe.L")]
    for node in cameras:
        name = node["name"]
        projection = model["cameras"][node["camera"]]["orthographic"]
        center, rotation = start[clip.indexes[name]]
        axis = directions[name] = rotate(rotation, (0, 0, -1))
        assert projection["xmag"] > 0 and projection["ymag"] > 0
        for pose in clip.poses:
            for joint in focal_joints:
                depth = sum(value * (point - origin)
                            for value, point, origin in zip(axis, pose[joint][0], center, strict=True))
                assert projection["znear"] < depth < projection["zfar"]
        if name == CAMERAS["front"]:
            assert abs(center[0]) < 1e-5 and center[1] > 1.5
            assert center[2] > max(start[joint][0][2] for joint in focal_joints)
            assert abs(axis[0]) < 1e-5 and -.75 < axis[1] < -.50 and -.88 < axis[2] < -.65
    assert directions[CAMERAS["extra"]][1] < -.999
    assert directions[CAMERAS["side"]][0] < -.99
    assert directions[DORMANT_CAMERA][0] < -.70 and directions[DORMANT_CAMERA][1] < -.40
    return names


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, camera_count=4, smooth_skin=True)
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    phases = metadata["coach"]
    assert sorted(phases, key=lambda phase: phases[phase]["start"]) == ["setup", "slide", "turn", "return", "reset"]
    assert phases["setup"]["start"] == 0 and phases["reset"]["start"] < 4
    assert all(phase["cue"].strip() for phase in phases.values())

    indexes = clip.indexes
    start = clip.poses[0]
    active_leg = {indexes[f"{name}.R"] for name in ("Thigh", "Shin", "Shoe", "Toe contact")}
    still_joints = set(clip.joints) - active_leg
    vertices = vertices_by_joint(clip.vertices)
    slide = []
    knee_flexion = []
    still_drift = 0
    lateral_drift = 0
    greatest_heel_clearance = 0
    rear_sole = (0, -.129, -.016)
    heel_joint = indexes["Toe contact.R"]
    mat = clip.asset.model["nodes"][indexes[MAT]]["mesh"]
    mat_primitive = clip.asset.model["meshes"][mat]["primitives"][0]
    mat_vertices = clip.asset.accessor(mat_primitive["attributes"]["POSITION"])
    floor = max(point[1] for point in mat_vertices)
    assert floor == 0
    left_edge, right_edge = min(p[0] for p in mat_vertices), max(p[0] for p in mat_vertices)
    top_edge, bottom_edge = min(p[2] for p in mat_vertices), max(p[2] for p in mat_vertices)
    pelvis = indexes["Pelvis"]
    fixed_clothing = [bind for bind in clip.skin if len(bind) == 1 and bind[0][0] == pelvis]
    blended_clothing = [bind for bind in clip.skin if len(bind) > 1]
    for first, last in (("Pelvis", "Thigh.R"), ("Thigh.R", "Shin.R"), ("Shin.R", "Shoe.R")):
        pair = {indexes[first], indexes[last]}
        assert sum({j for j, _, _ in bind} == pair for bind in blended_clothing) >= 30
    actual_hip_drift, max_hip_clearance, min_skin_clearance = 0, 0, float("inf")
    original_hip_points = [skin_point(bind, start) for bind in fixed_clothing]
    heel_vertex = min(vertices[heel_joint], key=lambda vertex: dist(vertex, rear_sole))
    assert dist(heel_vertex, rear_sole) < 1e-5, "The contact must refer to an actual rear-sole vertex"
    forefoot = (0, .141, -.015)
    toe_vertex = min(vertices[heel_joint], key=lambda vertex: dist(vertex, forefoot))
    assert dist(toe_vertex, forefoot) < 1e-5, "The foot alignment must refer to an actual forefoot vertex"

    for frame in range(241):
        pose = clip.asset.sample(clip.tracks, frame / 60)
        for joint in still_joints:
            p, q = pose[joint]
            position, rotation = start[joint]
            still_drift = max(still_drift, dist(position, p))
            assert abs(sum(a * b for a, b in zip(q, rotation))) > .99999, "Pelvis or nonworking side rotates"
        hip, knee, ankle = [pose[indexes[f"{name}.R"]][0] for name in ("Thigh", "Shin", "Shoe")]
        assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
        assert dist(hip, start[indexes["Thigh.R"]][0]) < .001, "Hip rises out of the mat"
        heel_origin, orientation = pose[heel_joint]
        heel = combine(heel_origin, rotate(orientation, heel_vertex))
        toe = combine(heel_origin, rotate(orientation, toe_vertex))
        lateral_drift = max(lateral_drift, *(abs(hip[0] - x) for x in (knee[0], ankle[0], heel[0], toe[0])))
        closest_shoe_vertex = heel_origin[1] + min(rotate(orientation, vertex)[1] for vertex in vertices[heel_joint])
        assert abs(closest_shoe_vertex - heel[1]) < .001, "The heel must remain the contact point"
        assert left_edge < heel[0] < right_edge and top_edge < heel[2] < bottom_edge, "Sliding heel leaves the mat"
        greatest_heel_clearance = max(greatest_heel_clearance, abs(heel[1] - floor))
        hip_points = [skin_point(bind, pose) for bind in fixed_clothing]
        max_hip_clearance = max(max_hip_clearance, min(point[1] - floor for point in hip_points))
        actual_hip_drift = max(actual_hip_drift, *(dist(before, after)
                                                   for before, after in zip(original_hip_points, hip_points, strict=True)))
        min_skin_clearance = min(min_skin_clearance, *(skin_point(bind, pose)[1] - floor for bind in blended_clothing))
        slide.append(heel[2])
        knee_flexion.append(180 - angle_between(hip, knee, ankle))

    assert still_drift < .001 and lateral_drift < .001, "Pelvis, nonworking side, or sagittal alignment drifts"
    assert greatest_heel_clearance < .001, "The sliding heel loses contact or passes through the mat"
    assert actual_hip_drift < .001 and max_hip_clearance < .0025, "Pelvic clothing clears or slides on the mat"
    assert min_skin_clearance > -.001, "Blended garment geometry intersects the mat"
    assert abs(slide[0] - slide[240]) < .001, "Heel must return to the exact start position"
    assert .20 < slide[0] - slide[120] < .24 and 55 < knee_flexion[120] < 105 and knee_flexion[0] < 8
    assert all(a >= b - 1e-5 for a, b in zip(slide[:114], slide[1:115])), "Heel reverses before turn"
    assert max(slide[114:139]) - min(slide[114:139]) < 1e-5, "Heel drifts during the turn"
    assert all(a <= b + 1e-5 for a, b in zip(slide[138:216], slide[139:217])), "Heel reverses on return"

    views = verify_supine_knee_cameras(clip)
    _, left_clearance = contact_clearance(clip, ("Toe contact.L",))
    if bounds_output:
        prop = [(indexes[MAT], point) for point in mat_vertices]
        bounds = camera_bounds(clip.asset, clip.tracks, clip.vertices + prop, indexes, CAMERAS, weighted=blended_clothing)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    gzip_bytes = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert gzip_bytes < 150 * 1024
    return {
        "bytes": clip.asset.bytes,
        "sha256": clip.asset.digest,
        "gzipBytes": gzip_bytes,
        "cameraNodes": views,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": len(slide),
        "heelTravelMm": round(1000 * (slide[0] - slide[120]), 3),
        "heelClearanceMm": round(1000 * greatest_heel_clearance, 3),
        "lateralDriftMm": round(1000 * lateral_drift, 3),
        "pelvisAndNonworkingSideDriftMm": round(1000 * still_drift, 3),
        "nonworkingSoleClearanceMm": round(1000 * left_clearance, 3),
        "pelvicMeshDriftMm": round(1000 * actual_hip_drift, 3),
        "pelvicMeshClearanceMm": round(1000 * max_hip_clearance, 3),
        "leastBlendedSkinClearanceMm": round(1000 * min_skin_clearance, 3),
        "weightedVertices": len(blended_clothing),
        "startAndPeakKneeFlexionDegrees": [round(knee_flexion[frame], 2) for frame in (0, 120)],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
