#!/usr/bin/env python3
"""Verify the exported shoulder blade set's motion, still hold, and camera angles."""

import argparse
import json
from math import dist, hypot
from pathlib import Path

from verify_hinge import verify_hinge_skin
from verify_pushup import angle_between, camera_bounds, combine, contact_clearance, load_repetition, rotate, skin_point
from verify_quad_set import mesh_data, morph_data


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/shoulder-blade-set.glb"
MOTION_ID = "shoulder-blade-set"
DURATION = 8.0
CAMERAS = {"front": "Front · upper chest", "side": "Side · right", "extra": "Rear · upper back"}
AUTHORED_CAMERAS = (
    ("Rear · upper back", (0, 1.37, 3.2)),
    ("Side · right", (3, 1.37, 0)),
    ("Three-quarter · rear", (2.12, 1.48, 2.35)),
    ("Front · upper chest", (0, 1.37, -3.2)),
)


def surface_normal(points, face):
    a, b, c = (points[index] for index in face)
    x, y, z = (after - before for before, after in zip(a, b, strict=True))
    u, v, w = (after - before for before, after in zip(a, c, strict=True))
    normal = (y * w - z * v, z * u - x * w, x * v - y * u)
    length = hypot(*normal)
    assert length > 1e-8, "An affected triangle collapses."
    return tuple(value / length for value in normal)


def verify_camera_views(clip):
    model = clip.asset.model
    target = (0, 1.37, 0)
    for camera_index, (name, expected_position) in enumerate(AUTHORED_CAMERAS):
        camera = model["cameras"][camera_index]
        assert camera["name"] == name, "Camera order and names are part of the asset contract"
        node = clip.indexes[name]
        assert model["nodes"][node]["camera"] == camera_index
        assert all(animated_node != node for animated_node, _ in clip.tracks)
        position, orientation = clip.poses[0][node]
        assert dist(position, expected_position) < .00001
        direction = tuple(end - start for end, start in zip(target, position, strict=True))
        target_distance = hypot(*direction)
        expected_forward = tuple(component / target_distance for component in direction)
        assert dist(rotate(orientation, (0, 0, -1)), expected_forward) < .00001
        assert rotate(orientation, (0, 1, 0))[1] > .99, "Keep the camera upright"
        projection = camera["orthographic"]
        assert .49999 < projection["xmag"] < .50001
        assert .28124 < projection["ymag"] < .28126
        assert projection["znear"] < target_distance < projection["zfar"]


def measure_upper_body_framing(clip, avatar, deltas):
    # Include both limits of the cloth morph at every sampled shoulder pose.
    # The upper-body crop deliberately excludes the lower arms and legs.
    spine = clip.indexes["Spine"]
    x, y, z, w = clip.poses[0][spine][1]
    inverse_spine = (-x, -y, -z, w)
    bounds = {}
    clearances = []
    for view, name in CAMERAS.items():
        side_view = view == "side"
        minimum_height = .985 if side_view else .975
        vertices, weighted = [], []
        for position, bind, delta in zip(avatar.positions, clip.skin, deltas, strict=True):
            if position[1] < minimum_height:
                continue
            if len(bind) > 1:
                weighted.append(bind)
                continue
            (joint, local, _), = bind
            vertices.append((joint, local))
            if joint == spine and hypot(*delta) > 1e-6:
                vertices.append((joint, combine(local, rotate(inverse_spine, delta))))
        bounds.update(camera_bounds(clip.asset, clip.tracks, vertices, clip.indexes, {view: name},
                                    duration=DURATION, weighted=weighted))
        frame = bounds[view]
        # An independently sized envelope leaves inspection room around the
        # swept upper-body crop, even at the extremes of the scapular draw.
        half_width = .16 if side_view else .30
        clearances.extend((frame["left"] + half_width, half_width - frame["right"],
                           frame["bottom"] + .43, .43 - frame["top"]))
    minimum_clearance = min(clearances)
    assert minimum_clearance > .035, "Part of the upper-body crop escapes its camera envelope"
    return bounds, minimum_clearance


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, camera_count=4, smooth_skin=True)
    verify_camera_views(clip)
    _, skin_metrics = verify_hinge_skin(clip)
    indexes = clip.indexes
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    phases = metadata["coach"]
    expected_order = ["setup", "draw", "hold", "release", "reset"]
    assert sorted(phases, key=lambda phase: phases[phase]["start"]) == expected_order
    assert phases["setup"]["start"] == 0 and phases["reset"]["start"] < DURATION
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert all(phase["cue"].strip() for phase in phases.values())
    hold_start, release = (phases[name]["start"] for name in ("hold", "release"))
    assert release - hold_start == 5

    start = clip.poses[0]
    arms = [[indexes[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm")] for side in "RL"]
    stationary = set(clip.joints) - {joint for arm in arms for joint in arm}
    avatar = mesh_data(clip, "Knit training kit avatar")
    deltas, morph = morph_data(clip, avatar, "Bilateral scapular retraction")
    affected = [(position, delta) for position, delta in zip(avatar.positions, deltas, strict=True)
                if dist(delta, (0, 0, 0)) > 1e-6]
    assert len(affected) > 250
    assert all(len(bind) == 1 and bind[0][0] == indexes["Spine"] for bind, delta in zip(clip.skin, deltas, strict=True)
               if dist(delta, (0, 0, 0)) > 1e-6)
    assert all(.023 < abs(x) < .180 and 1.16 < y < 1.44 and z > .039 and x * dx < 0
               and dy <= 0 and dz >= 0 for (x, y, z), (dx, dy, dz) in affected)
    markings = {
        side: max(((point, delta) for point, delta in affected if sign * point[0] > 0),
                  key=lambda vertex: abs(vertex[1][0]))
        for side, sign in (("R", 1), ("L", -1))
    }
    right, left = (markings[side][1] for side in "RL")
    medial_closure = left[0] - right[0]
    assert .024 < medial_closure < .038 and abs(left[0] + right[0]) < .001

    # Check the combined skin-and-cloth deformation at the sleeve interface,
    # including neighboring vertices controlled only by the moving arm.
    affected_vertices = {index for index, delta in enumerate(deltas) if hypot(*delta) > 1e-6}
    affected_faces = [face for face in avatar.faces if affected_vertices.intersection(face)]
    transition_vertices = {index for face in affected_faces for index in face}
    rest_surface = {index: skin_point(clip.skin[index], start) for index in transition_vertices}
    rest_normals = [surface_normal(rest_surface, face) for face in affected_faces]
    minimum_normal_alignment = 1
    stable_drift = 0
    sleeve_rise = 0
    upper_arms = {arm[0] for arm in arms}
    sleeve = [bind for bind in clip.skin if len(bind) > 1 and any(joint in upper_arms for joint, _, _ in bind)]
    sleeve_start = [skin_point(bind, start)[1] for bind in sleeve]
    draw_weights = []
    elbow_angles = []
    shoulder_motion = []
    zero = (0, 0, 0)
    for frame in range(round(60 * DURATION) + 1):
        seconds = frame / 60
        pose = clip.asset.sample(clip.tracks, seconds)
        weight, = clip.asset.track_value(morph, seconds, False)
        draw_weights.append(weight)
        assert -1e-6 <= weight <= 1 + 1e-6
        if phases["draw"]["start"] >= seconds or seconds >= phases["reset"]["start"]:
            assert abs(weight) < .001
        if hold_start <= seconds <= release:
            assert abs(weight - 1) < .001
        if weight > .001:
            surface = {index: combine(skin_point(clip.skin[index], pose), tuple(weight * value for value in deltas[index]))
                       for index in transition_vertices}
            for face, reference in zip(affected_faces, rest_normals, strict=True):
                normal = surface_normal(surface, face)
                minimum_normal_alignment = min(minimum_normal_alignment,
                                               sum(a * b for a, b in zip(normal, reference, strict=True)))
        for index in stationary:
            stable_drift = max(stable_drift, dist(start[index][0], pose[index][0]))
            assert abs(sum(a * b for a, b in zip(start[index][1], pose[index][1]))) > .99999
        sleeve_rise = max(sleeve_rise, *(skin_point(bind, pose)[1] - height
                                       for bind, height in zip(sleeve, sleeve_start, strict=True)))
        bilateral = []
        for sign, (upper, lower, palm) in zip((1, -1), arms, strict=True):
            shoulder, elbow, wrist = (pose[index][0] for index in (upper, lower, palm))
            moves = [tuple(after - before for after, before in zip(pose[index][0], start[index][0]))
                     for index in (upper, lower, palm)]
            across, vertical, posterior = moves[0]
            assert across * sign < .001 and vertical < .001 and posterior > -.001
            assert all(dist(movement, moves[0]) < .001 for movement in moves), "An arm swings relative to its shoulder"
            for joint in (upper, lower, palm):
                assert abs(sum(a * b for a, b in zip(start[joint][1], pose[joint][1]))) > .99999
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .270) < .001
            assert angle_between(combine(shoulder, (0, -1, 0)), shoulder, elbow) < 8
            elbow_angles.append(angle_between(shoulder, elbow, wrist))
            if weight < .001:
                assert dist(moves[0], zero) < .001
            if weight > .999:
                assert -.017 < across * sign < -.011 and -.008 < vertical < -.002 and .018 < posterior < .025
            bilateral.append((across * sign, vertical, posterior))
        assert dist(*bilateral) < .001, "Left and right shoulder girdles should track symmetrically"
        shoulder_motion.append(bilateral[0])

    draw, hold, release, reset = (round(60 * phases[name]["start"]) for name in expected_order[1:])
    assert all(b >= a - .00001 for a, b in zip(draw_weights[draw:hold], draw_weights[draw + 1:hold + 1]))
    assert all(b <= a + .00001 for a, b in zip(draw_weights[release:reset], draw_weights[release + 1:reset + 1]))
    assert max(elbow_angles) - min(elbow_angles) < .1 and min(elbow_angles) > 165
    assert stable_drift < .001
    assert sleeve_rise < .001, "The continuous sleeves follow the draw without shrugging"
    assert minimum_normal_alignment > .8, "A triangle folds over at the scapular panel or sleeve interface"
    bounds, minimum_clearance = measure_upper_body_framing(clip, avatar, deltas)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")

    across, vertical, posterior = shoulder_motion[hold]
    foot_drift, foot_clearance = contact_clearance(clip, ("Toe contact.R", "Toe contact.L"))
    return {
        "bytes": clip.asset.bytes,
        "sha256": clip.asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "poseSamples": len(shoulder_motion),
        "cameraCount": len(clip.asset.model["cameras"]),
        "minimumCameraClearanceMm": round(1000 * minimum_clearance, 3),
        "holdSeconds": (release - hold) / 60,
        "deformingScapularVertices": len(affected),
        "bilateralShirtSurfaceClosureMm": round(1000 * medial_closure, 3),
        "shoulderInwardDownBackMm": [round(1000 * abs(value), 3) for value in (across, vertical, posterior)],
        "stationaryBodyDriftMm": round(1000 * stable_drift, 3),
        "maximumSleeveRiseMm": round(1000 * sleeve_rise, 3),
        "minimumScapularNormalAlignment": round(minimum_normal_alignment, 3),
        "footDriftMm": round(1000 * foot_drift, 3),
        "footClearanceMm": round(1000 * foot_clearance, 3),
        "elbowAngleDegrees": round(min(elbow_angles), 2),
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
