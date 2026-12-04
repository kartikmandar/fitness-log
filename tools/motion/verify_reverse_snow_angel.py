#!/usr/bin/env python3
"""Verify the exported Reverse Snow Angel sweep, support, and framing."""

import argparse
from itertools import pairwise
import json
from math import atan2, degrees, dist
from pathlib import Path

from verify_dumbbell_floor_press import area_near_floor, support_faces
from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point
from verify_quad_set import mesh_data


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/reverse-snow-angel.glb"
MOTION_ID = "oedb-1215"
DURATION = 6.4
FRAME_RATE = 60
CONTACT_RATE = 120
SETTLE_START = 5.78
PHASES = {"setup": 0, "sweep": .75, "pause": 3.04, "return": 3.52}
CAMERAS = {"front": "Front · overhead", "side": "Side · right", "extra": "Three-quarter · right"}


def verify_stroke(bearings, wrists):
    sweep, pause, returning = (round(CONTACT_RATE * PHASES[key]) for key in ("sweep", "pause", "return"))
    assert max(bearings[0], bearings[sweep], bearings[-1]) < 30, "Reach overhead before and after the sweep"
    assert min(bearings[pause:returning + 1]) > 150, "Bring both wrists nearly alongside the hips"
    assert max(bearings[pause:returning + 1]) - min(bearings[pause:returning + 1]) < 2, "Pause near the hips"
    assert all(before <= after + .08 for before, after in pairwise(bearings[sweep:pause + 1]))
    assert all(before >= after - .08 for before, after in pairwise(bearings[returning:]))
    assert max(dist(a, b) for a, b in pairwise(wrists)) < .012, "The hand path must be continuous"
    return [round(bearings[sweep], 2), round(bearings[pause], 2), round(bearings[-1], 2)]


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True, frame_rate=FRAME_RATE)
    weighted, surface_metrics = verify_hinge_skin(clip, fabric_reference=None)
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())

    mat = mesh_data(clip, "Exercise mat")
    mat_origin, mat_rotation = start[mat.index]
    mat_points = [tuple(a + b for a, b in zip(mat_origin, rotate(mat_rotation, point), strict=True))
                  for point in mat.positions]
    mat_top = max(point[1] for point in mat_points)
    assert abs(mat_top) < .00001
    region = (
        ((0, 1, 0), mat_top + .001),
        ((1, 0, 0), max(p[0] for p in mat_points)), ((-1, 0, 0), -min(p[0] for p in mat_points)),
        ((0, 0, 1), max(p[2] for p in mat_points)), ((0, 0, -1), -min(p[2] for p in mat_points)),
    )
    feet = {side: {ids[f"Shoe.{side}"], ids[f"Toe contact.{side}"]} for side in "RL"}
    supports = {"hips": {ids["Pelvis"]}, "right shoe": feet["R"], "left shoe": feet["L"]}
    legs = {ids[f"{joint}.{side}"] for joint in ("Thigh", "Shin") for side in "RL"}
    anchored = set().union(legs, *supports.values())
    static_points = {index: skin_point(bind, start) for index, bind in enumerate(clip.skin)
                     if all(joint in anchored for joint, _, _ in bind)}
    moving = {index: bind for index, bind in enumerate(clip.skin) if index not in static_points}
    faces = mesh_faces(clip)
    patches = {}
    for label, joints in supports.items():
        group = {index for index in static_points if any(joint in joints and value > .5 for joint, _, value in clip.skin[index])}
        patch = [face for face in support_faces(faces, group) if static_points.keys() >= set(face)]
        patches[label] = area_near_floor(static_points, patch, region)
    assert patches["hips"] > .0015 and min(patches["right shoe"], patches["left shoe"]) > .002, patches

    arms = {side: tuple(ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm")) for side in "RL"}
    hands = {index for index, bind in moving.items() if any(
        weight > .7 and (joint == palm or (joint == lower and offset[1] > .13))
        for joint, offset, weight in bind for _, lower, palm in arms.values()
    )}
    assert hands, "Need real forearm and palm mesh samples"
    neck, head, pelvis, spine = (ids[name] for name in ("Neck", "Head", "Pelvis", "Spine"))
    supported_x = start[pelvis][0][0]
    raised = asset.sample(clip.tracks, PHASES["sweep"])
    uplift_neck, upright_spine = raised[neck][0], raised[spine][1]
    floor_clearance = min(point[1] for point in static_points.values())
    hand_clearance = elbow_minimum = float("inf")
    drift = symmetry = torso_drift = 0.0
    peak_neck_height = start[neck][0][1]
    bearings, wrists = {side: [] for side in "RL"}, {side: [] for side in "RL"}
    samples = round(CONTACT_RATE * DURATION) + 1
    for frame in range(samples):
        seconds = frame / CONTACT_RATE
        pose = asset.sample(clip.tracks, seconds)
        drift = max(drift, *(dist(start[joint][0], pose[joint][0]) for joint in anchored))
        assert all(abs(sum(a * b for a, b in zip(start[joint][1], pose[joint][1], strict=True))) > .99999
                   for joint in anchored), "Hips and legs must stay planted"
        points = {index: skin_point(bind, pose) for index, bind in moving.items()}
        floor_clearance = min(floor_clearance, *(point[1] for point in points.values()))
        peak_neck_height = max(peak_neck_height, pose[neck][0][1])
        assert rotate(pose[head][1], (0, 0, 1))[1] > .97, "Keep the gaze toward the mat"
        for side, arm in arms.items():
            shoulder, elbow, wrist = (pose[joint][0] for joint in arm)
            elbow_minimum = min(elbow_minimum, angle_between(shoulder, elbow, wrist))
            bearings[side].append(degrees(atan2(abs(wrist[0] - shoulder[0]), shoulder[2] - wrist[2])))
            wrists[side].append(wrist)
        left, right = wrists["L"][-1], wrists["R"][-1]
        assert right[0] > supported_x + .12 and left[0] < supported_x - .12, "Each wrist should stay on its own side"
        symmetry = max(symmetry, dist((2 * supported_x - left[0], left[1], left[2]), right))
        if PHASES["sweep"] <= seconds <= SETTLE_START:
            hand_clearance = min(hand_clearance, *(points[index][1] for index in hands))
            torso_drift = max(torso_drift, dist(uplift_neck, pose[neck][0]))
            assert abs(sum(a * b for a, b in zip(upright_spine, pose[spine][1], strict=True))) > .9999, (
                "Keep the torso angle steady through both directions of the sweep"
            )

    assert floor_clearance >= mat_top - .00005, f"Floor penetration: {(mat_top - floor_clearance) * 1000:.3f} mm"
    assert hand_clearance > mat_top + .008, "Hands must visibly clear the mat through the arc"
    assert drift < .001 and symmetry < .002 and torso_drift < .010
    assert elbow_minimum > 170, "Sweep the arms without a large elbow bend"
    rise = peak_neck_height - start[neck][0][1]
    assert .010 < rise < .055, "Lift the upper chest slightly without moving the hips"
    arc = {side: verify_stroke(bearings[side], wrists[side]) for side in "RL"}
    hold = round(PHASES["pause"] * CONTACT_RATE)
    assert all(wrists[side][hold][2] > start[pelvis][0][2] - .12 for side in "RL")

    overhead, side, extra = [rotate(start[ids[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert overhead[1] < -.999 and side[0] < -.985 and abs(side[1]) < .14
    assert extra[0] < -.3 and extra[1] < -.25 and abs(extra[2]) > .1
    bounds = camera_bounds(asset, clip.tracks, clip.vertices + [(mat.index, point) for point in mat.positions],
                           ids, CAMERAS, duration=DURATION, weighted=weighted)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": asset.bytes, "sha256": asset.digest, "animationSamples": len(clip.poses), "contactSamples": samples,
        "cameraBounds": bounds, "overheadHipAndReturnDegrees": arc,
        "minimumHandMatClearanceMm": round(1000 * (hand_clearance - mat_top), 3),
        "minimumFloorClearanceMm": round(1000 * (floor_clearance - mat_top), 3),
        "minimumElbowAngleDegrees": round(elbow_minimum, 3), "maximumHandSymmetryErrorMm": round(1000 * symmetry, 3),
        "maximumLowerBodyDriftMm": round(1000 * drift, 3), "maximumActiveTorsoDriftMm": round(1000 * torso_drift, 3),
        "upperChestRiseMm": round(1000 * rise, 3),
        "supportPatchAreasMm2": {label: round(1e6 * area) for label, area in patches.items()}, **surface_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
