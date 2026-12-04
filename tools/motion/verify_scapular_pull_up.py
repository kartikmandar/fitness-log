#!/usr/bin/env python3
"""Verify the exported straight-arm pull, fixed grips and scapular movement at 60 Hz."""

import argparse
from itertools import pairwise
import json
from math import dist, hypot
from pathlib import Path

from verify_dumbbell_bench_press import world
from verify_hinge import verify_hinge_skin
from verify_pull_up import BAR, FRAME, GRIP_REACH, GRIP_X, check_body_clearance, grip_faces, mesh_faces, shaft_clearance, verify_wrap
from verify_pushup import angle_between, camera_bounds, combine, load_repetition, rotate, skin_point, vertices_by_joint
from verify_quad_set import mesh_data, morph_data
from verify_shoulder_blade_set import surface_normal


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/scapular-pull-up.glb"
MOTION_ID = "oedb-1435"
DURATION = 5.5
CAMERAS = {"front": "Rear · shoulder blades", "side": "Side · right and rear", "extra": "Front · centered"}
PHASES = {"hang": 0.0, "set": .5, "hold": 1.8, "lower": 3.0, "reset": 4.7}


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=19, smooth_skin=True)
    weighted, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    asset, ids, setup = clip.asset, clip.indexes, clip.poses[0]
    vertices = vertices_by_joint(clip.vertices)
    faces = mesh_faces(clip)
    metadata = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    bar, rack = ids[BAR], ids[FRAME]
    bar_origin = world(setup, bar)
    radius = max(hypot(y, z) for _, y, z in vertices[bar])
    assert .0159 < radius < .0161
    assert world(setup, bar) == (0, world(setup, bar)[1], 0) and abs(bar_origin[1] - 2.46) < .001
    for sign in (-1, 1):
        ends = {point for point in vertices[bar] if abs(sign * point[0] - .658) < .00001}
        assert len(ends) >= 24 and all(abs(hypot(y, z) - radius) < .00001 for _, y, z in ends)
    station = mesh_data(clip, FRAME)
    assert min(y for _, y, _ in station.positions) == 0

    grips = {side: grip_faces(clip, faces, ids[f"Palm.{side}"]) for side in "RL"}
    grip_triangles = {face for _, triangles in grips.values() for face in triangles}
    shaft_indices = {index for index, bind in enumerate(clip.skin) if bind[0][0] == bar}
    other_faces = [face for face in faces if face not in grip_triangles and not shaft_indices.issuperset(face)]
    body = {index: clip.skin[index] for face in other_faces for index in face}, other_faces
    for side, (points, _) in grips.items():
        assert any(len(bind) > 1 for bind in points.values())
        assert verify_wrap(vertices[ids[f"Palm.{side}"]], side, radius) > 80

    avatar = mesh_data(clip, "Knit training kit avatar")
    deltas, morph = morph_data(clip, avatar, "Bilateral scapular depression")
    changed = {index for index, delta in enumerate(deltas) if hypot(*delta) > 1e-6}
    assert len(changed) > 250
    for index in changed:
        (joint, local, _), = clip.skin[index]
        x, _, posterior = local
        dx, dy, dz = deltas[index]
        assert joint == ids["Spine"] and .026 < abs(x) < .144 and posterior > .041
        assert dx * x < 0 and dy < 0 and dz >= 0
    lowest_blade = min(deltas[index][1] for index in changed)
    assert -.026 < lowest_blade < -.020
    ridges = [face for face in avatar.faces if not changed.isdisjoint(face)]
    ridge_vertices = {index for face in ridges for index in face}
    ridge_start = {index: skin_point(clip.skin[index], setup) for index in ridge_vertices}
    ridge_normals = [surface_normal(ridge_start, face) for face in ridges]
    minimum_normal_alignment = 1.0

    pelvis = ids["Pelvis"]
    stable = {ids[name] for name in ("Pelvis", "Spine", "Neck", "Head")}
    stable.update(ids[f"{name}.{side}"] for side in "RL" for name in ("Thigh", "Shin", "Shoe", "Toe contact"))
    arms = {side: tuple(ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm")) for side in "RL"}
    heights, weights = [], []
    angles, shoulder_drop = {side: [] for side in "RL"}, {side: [] for side in "RL"}
    grip_drift = 0
    minimum_grip_gap = minimum_foot_height = minimum_head_height_gap = float("inf")
    set_at, hold, lower, reset = (round(60 * PHASES[name]) for name in ("set", "hold", "lower", "reset"))
    for frame in range(round(60 * DURATION) + 1):
        seconds = frame / 60
        pose = asset.sample(clip.tracks, seconds)
        assert pose[bar] == setup[bar] and pose[rack] == setup[rack]
        rise = world(pose, pelvis)[1] - world(setup, pelvis)[1]
        heights.append(rise)
        for joint in stable:
            assert dist(world(pose, joint), combine(world(setup, joint), (0, rise, 0))) < .00001, "The body rises together"
            assert abs(sum(a * b for a, b in zip(setup[joint][1], pose[joint][1], strict=True))) > .99999
        weight, = asset.track_value(morph, seconds, False)
        weights.append(weight)
        assert abs(weight - rise / .055) < .001
        for side, sign in (("R", 1), ("L", -1)):
            upper, lower_arm, palm = arms[side]
            shoulder, elbow, wrist = [world(pose, joint) for joint in arms[side]]
            target = combine(bar_origin, (sign * GRIP_X, 0, 0))
            grip_drift = max(grip_drift, dist(world(pose, palm, (0, GRIP_REACH, 0)), target))
            assert abs(dist(shoulder, elbow) - .309) < .0001 and abs(dist(elbow, wrist) - .270) < .0001
            angles[side].append(angle_between(shoulder, elbow, wrist))
            shoulder_drop[side].append(world(setup, upper)[1] + rise - shoulder[1])
            triangle_gap, vertex_gap = shaft_clearance(grips[side], pose, bar_origin, target, radius)
            assert vertex_gap < .001
            minimum_grip_gap = min(minimum_grip_gap, triangle_gap)
            shoe = ids[f"Toe contact.{side}"]
            minimum_foot_height = min(minimum_foot_height, *(world(pose, shoe, point)[1] for point in vertices[shoe]))
        minimum_head_height_gap = min(minimum_head_height_gap, bar_origin[1] - radius - max(
            world(pose, ids["Head"], point)[1] for point in vertices[ids["Head"]]))
        if frame % 3 == 0:
            check_body_clearance(body, pose, bar_origin, radius)
            ridge = {index: combine(skin_point(clip.skin[index], pose), tuple(weight * value for value in deltas[index]))
                     for index in ridge_vertices}
            minimum_normal_alignment = min(minimum_normal_alignment, *(
                sum(a * b for a, b in zip(normal, surface_normal(ridge, face), strict=True))
                for normal, face in zip(ridge_normals, ridges, strict=True)))

    assert max(heights) - min(heights) < .056 and .054 < heights[hold] < .056
    assert all(b >= a - .000001 for a, b in pairwise(heights[set_at:hold + 1]))
    assert all(b <= a + .000001 for a, b in pairwise(heights[lower:reset + 1]))
    assert max(heights[hold:lower + 1]) - min(heights[hold:lower + 1]) < .00001
    assert all(abs(amount - 1) < .001 for amount in weights[hold:lower + 1])
    assert all(175.8 < min(values) <= max(values) < 176.2 for values in angles.values())
    assert all(.049 < values[hold] < .057 for values in shoulder_drop.values())
    assert grip_drift < .00002 and 0 < minimum_grip_gap < .001
    assert minimum_foot_height > .35 and minimum_head_height_gap > .22
    assert minimum_normal_alignment > .8, "A triangle folds over in the animated back panel"
    rear, side, front = [rotate(setup[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert rear[2] < -.999 and side[0] < -.96 and front[2] > .999
    scenery = [(rack, point) for point in station.positions]
    # Rear emphasizes the shoulder blades, from hips to bar. Side and Front
    # keep the entire stance and rack in view.
    rear_framing = [(joint, point) for joint, point in clip.vertices if world(setup, joint, point)[1] > 1.095]
    rear_framing.extend((rack, point) for point in station.positions if point[1] > 2.40)
    rear_weighted = [bind for bind in weighted if skin_point(bind, setup)[1] > 1.095]
    bounds = camera_bounds(asset, clip.tracks, rear_framing, ids, {"front": CAMERAS["front"]},
                           duration=DURATION, weighted=rear_weighted)
    bounds.update(camera_bounds(asset, clip.tracks, clip.vertices + scenery, ids,
                                {key: CAMERAS[key] for key in ("side", "extra")},
                                duration=DURATION, weighted=weighted))
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": asset.bytes,
        "sha256": asset.digest,
        "cameraBounds": bounds,
        "contactSamples": len(heights),
        "verticalRiseMm": round(1000 * heights[hold], 3),
        "shoulderDepressionRelativeToTorsoMm": {side: round(1000 * values[hold], 3) for side, values in shoulder_drop.items()},
        "scapularFabricDepressionMm": round(-1000 * lowest_blade, 3),
        "scapularVertices": len(changed),
        "minimumNormalAlignment": round(minimum_normal_alignment, 5),
        "elbowAngleDegrees": {side: [round(min(values), 2), round(max(values), 2)] for side, values in angles.items()},
        "gripDriftMm": round(1000 * grip_drift, 4),
        "minimumHandShaftClearanceMm": round(1000 * minimum_grip_gap, 4),
        "minimumSoleClearanceMm": round(1000 * minimum_foot_height, 3),
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
