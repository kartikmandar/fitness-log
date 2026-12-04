#!/usr/bin/env python3
"""Verify the chin-up's underhand grip, bar clearance and controlled travel."""

import argparse
import gzip
import json
from itertools import pairwise
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_dumbbell_bench_press import world
from verify_hinge import verify_hinge_skin
from verify_machine_chest_press import oriented_angle, prop_positions
from verify_pull_up import BAR, FRAME, check_body_clearance, grip_faces, mesh_faces, shaft_clearance
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/chin-up.glb"
MOTION_ID = "chin-up"
DURATION = 5.6
FPS = 20
SAMPLE_RATE = 120
PHASES = {"hang": 0, "set": .40, "pull": .85, "top": 2.25, "lower": 2.75, "reset": 5.10}
CAMERAS = {"front": "Front · hanging grip", "side": "Side · right", "extra": "Three-quarter · right front"}
GRIP_X = .181
GRIP_REACH = .066
SIDES = (("R", 1), ("L", -1))


def mm(value):
    return round(1000 * value, 4)


def bar_geometry(clip, vertices):
    shaft = vertices[clip.indexes[BAR]]
    radius = max(hypot(y, z) for _, y, z in shaft)
    assert abs(radius - .016) < .00015
    for sign in (-1, 1):
        ends = [point for point in shaft if abs(point[0] - sign * .658) < .0001]
        assert len(ends) >= 24 and all(abs(hypot(y, z) - radius) < .00015 for _, y, z in ends)
    station = prop_positions(clip, FRAME)
    assert min(y for _, y, _ in station) == 0 and max(y for _, y, _ in station) > 2.49
    return radius, station


def underhand_wrap(rest, points, palm, anchor, sign, radius):
    """Prove the exported world-space curl and thumb placement around the bar."""
    lateral = rotate(rest[palm][1], (1, 0, 0))
    inner = rotate(rest[palm][1], (0, 0, 1))
    assert lateral[0] < -.990 and inner[2] < -.90, "The hanging palms must have an underhand orientation"
    contact = []
    for point in points:
        x, y, z = (value - center for value, center in zip(world(rest, palm, point), anchor, strict=True))
        if radius < hypot(y, z) < radius + .0013:
            contact.append((sign * x, degrees(atan2(z, y)) % 360))
    for center in (-.024, -.009, .007, .023):
        arcs = [angle for x, angle in contact if abs(x - center) < .0012]
        assert len(arcs) >= 16, f"No closed underhand digit at {mm(center)} mm from the grip"
        assert (any(20 < angle < 100 for angle in arcs) and any(218 < angle < 290 for angle in arcs)
                and any(angle < 20 or angle > 340 for angle in arcs)), "The curved digits must wrap around the shaft"
    thumb = [(x, angle) for x, angle in contact if .0335 < x < .0365]
    assert len(thumb) >= 10 and max(angle for _, angle in thumb) - min(angle for _, angle in thumb) >= 65
    assert not any(-.0365 < x < -.0335 for x, _ in contact), "The thumb must wrap on the lateral side"
    return len(contact), sum(x for x, _ in thumb) / len(thumb)


def mesh_contacts(clip, faces, poses, vertices, radius):
    ids, rest = clip.indexes, poses[0]
    bar_index = ids[BAR]
    bar = world(rest, bar_index)
    anchors = {side: (sign * GRIP_X, bar[1], bar[2]) for side, sign in SIDES}
    grips = {side: grip_faces(clip, faces, ids[f"Palm.{side}"]) for side, _ in SIDES}
    grip_faces_set = {face for _, surface in grips.values() for face in surface}
    shaft = {index for index, bind in enumerate(clip.skin) if bind[0][0] == bar_index}
    body_faces = [face for face in faces if face not in grip_faces_set and not shaft.issuperset(face)]
    body = {index: clip.skin[index] for face in body_faces for index in face}, body_faces
    wraps, offsets = {}, {}
    for side, sign in SIDES:
        palm = ids[f"Palm.{side}"]
        points, triangles = grips[side]
        rigid = {index for index, bind in points.items() if len(bind) == 1 and bind[0][0] == palm}
        blended = {index for index, bind in points.items() if len(bind) > 1}
        assert any(rigid.intersection(face) and blended.intersection(face) for face in triangles)
        wraps[side], offsets[side] = underhand_wrap(rest, vertices[palm], palm, anchors[side], sign, radius)
    maximum_gap, least_clearance, min_face_gap, min_sole_height = 0., float("inf"), float("inf"), float("inf")
    chin_margins = []
    sampled_poses = poses[::2]
    for pose in sampled_poses:
        check_body_clearance(body, pose, bar, radius)
        face = [world(pose, ids["Head"], point) for point in vertices[ids["Head"]]]
        chin_margins.append(min(point[1] for point in face) - bar[1] - radius)
        min_face_gap = min(min_face_gap, min(hypot(y - bar[1], z - bar[2]) - radius for _, y, z in face))
        for side, grip in grips.items():
            clearance, gap = shaft_clearance(grip, pose, bar, anchors[side], radius)
            maximum_gap = max(maximum_gap, gap)
            least_clearance = min(least_clearance, clearance)
            shoe = ids[f"Toe contact.{side}"]
            min_sole_height = min(min_sole_height, *(world(pose, shoe, point)[1] for point in vertices[shoe]))
    top = round(PHASES["top"] * SAMPLE_RATE / 2)
    lower = round(PHASES["lower"] * SAMPLE_RATE / 2)
    chin = min(chin_margins[top:lower + 1])
    assert .008 < chin < .070 and min_face_gap > .025, (mm(chin), mm(min_face_gap))
    assert min_sole_height > .24
    assert 0 < least_clearance and maximum_gap < .0022, (mm(least_clearance), mm(maximum_gap))
    return {"contactSamples": len(sampled_poses),
            "minimumUnderhandGripClearanceMm": mm(least_clearance), "maximumGripGapMm": mm(maximum_gap),
            "lateralThumbOffsetMm": {side: mm(value) for side, value in offsets.items()},
            "wrappedContactVertices": wraps, "minimumChinAboveBarAtHoldMm": mm(chin),
            "minimumFaceToBarClearanceMm": mm(min_face_gap), "minimumShoeHeightMm": mm(min_sole_height)}


def joint_motion(clip, poses):
    ids, rest = clip.indexes, poses[0]
    bar_index, pelvis_index = ids[BAR], ids["Pelvis"]
    bar = world(rest, bar_index)
    pelvis_home = world(rest, pelvis_index)
    phases = {name: round(time * SAMPLE_RATE) for name, time in PHASES.items()}
    start, top, lower, reset = (phases[name] for name in ("pull", "top", "lower", "reset"))
    arms = {side: [ids[f"{joint}.{side}"] for joint in ("Upper arm", "Forearm", "Palm")] for side, _ in SIDES}
    legs = {side: [ids[f"{joint}.{side}"] for joint in ("Thigh", "Shin", "Shoe", "Toe contact")] for side, _ in SIDES}
    quiet = {joint: tuple(a - b for a, b in zip(world(rest, joint), pelvis_home, strict=True))
             for joints in legs.values() for joint in joints}
    heights, bends = [], {side: [] for side, _ in SIDES}
    front_of_shoulder = {side: [] for side, _ in SIDES}
    max_leg_drift = max_grip_drift = max_wrist = max_mirror = max_lateral = max_sway = max_elbow_drift = 0.
    for pose in poses:
        assert dist(world(pose, bar_index), bar) < .00015
        assert oriented_angle(pose[bar_index][1], rest[bar_index][1]) < .3
        pelvis = world(pose, pelvis_index)
        heights.append(pelvis[1])
        max_lateral = max(max_lateral, abs(pelvis[0] - pelvis_home[0]))
        max_sway = max(max_sway, abs(pelvis[2] - pelvis_home[2]))
        max_leg_drift = max(max_leg_drift, *(dist(tuple(a - b for a, b in zip(world(pose, joint), pelvis, strict=True)),
                                                relative) for joint, relative in quiet.items()))
        assert angle_between(world(pose, ids["Neck"]), world(pose, ids["Head"]),
                             world(pose, ids["Head"], (0, .185, 0))) > 174, "Avoid reaching for the bar with the chin"
        mirrored = {}
        for side, sign in SIDES:
            shoulder, elbow, wrist, hip, knee, ankle, foot = mirrored[side] = [
                world(pose, joint) for joint in (*arms[side], *legs[side])
            ]
            assert abs(dist(shoulder, elbow) - .309) < .002 and abs(dist(elbow, wrist) - .270) < .002
            assert abs(dist(hip, knee) - .395) < .002 and abs(dist(knee, ankle) - .365) < .002
            assert angle_between(hip, knee, ankle) > 157, "Both legs remain quiet and long"
            anchor = (sign * GRIP_X, bar[1], bar[2])
            palm = arms[side][-1]
            assert rotate(pose[palm][1], (1, 0, 0))[0] < -.985
            max_grip_drift = max(max_grip_drift, dist(world(pose, palm, (0, GRIP_REACH, 0)), anchor))
            max_wrist = max(max_wrist, 180 - angle_between(elbow, wrist, anchor))
            max_elbow_drift = max(max_elbow_drift, abs(elbow[0] - anchor[0]))
            bends[side].append(angle_between(shoulder, elbow, wrist))
            front_of_shoulder[side].append(shoulder[2] - elbow[2])
        for right, left in zip(mirrored["R"], mirrored["L"], strict=True):
            max_mirror = max(max_mirror, dist(right, (-left[0], left[1], left[2])))
    assert max_leg_drift < .012 and max_lateral < .004 and max_sway < .043 and max_mirror < .006
    assert max_grip_drift < .0015 and max_elbow_drift < .026 and max_wrist < 14
    travel = heights[top] - heights[0]
    assert .52 < travel < .68
    assert heights[start] - heights[phases["set"]] > .017, "Show the shoulder set before pulling"
    assert max(abs(value - heights[top]) for value in heights[top:lower + 1]) < .0015
    assert max(abs(value - heights[0]) for value in (*heights[:phases["set"] + 1], *heights[reset:])) < .0015
    rising = [last - first for first, last in pairwise(heights[start:top + 1])]
    falling = [first - last for first, last in pairwise(heights[lower:reset + 1])]
    assert min(rising) > -.00035 and min(falling) > -.00035
    assert max(rising) < .012 and max(falling) < .94 * max(rising), "Return to the hang with a slower descent"
    for side, _ in SIDES:
        assert 156 < bends[side][0] < 180 and 29 < bends[side][top] < 64
        assert bends[side][phases["set"]] - bends[side][start] < 13
        assert min(front_of_shoulder[side][start:top + 1]) > -.022
        assert front_of_shoulder[side][top] > .025, "The elbows come down in front of the torso"
    return {"pelvisLiftMm": mm(travel), "maximumGripAnchorDriftMm": mm(max_grip_drift),
            "maximumWristBendDegrees": round(max_wrist, 3), "maximumElbowOffsetFromGripMm": mm(max_elbow_drift),
            "maximumPelvisLateralDriftMm": mm(max_lateral), "maximumPelvisForeAftDriftMm": mm(max_sway),
            "maximumLegMotionRelativeToPelvisMm": mm(max_leg_drift), "maximumBilateralErrorMm": mm(max_mirror),
            "elbowAnglesAtHangAndTopDegrees": {side: [round(values[index], 3) for index in (0, top)]
                                                for side, values in bends.items()},
            "elbowForwardOfShoulderAtTopMm": {side: mm(values[top]) for side, values in front_of_shoulder.items()}}


def verify_cameras(clip, poses):
    model, ids = clip.asset.model, clip.indexes
    assert {node["name"] for node in model["nodes"] if "camera" in node} == set(CAMERAS.values())
    rays = {}
    focal = (BAR, "Head", "Pelvis", "Palm.R", "Palm.L", "Toe contact.R", "Toe contact.L")
    for key, name in CAMERAS.items():
        index = ids[name]
        center, rotation = poses[0][index]
        line = rays[key] = rotate(rotation, (0, 0, -1))
        projection = model["cameras"][model["nodes"][index]["camera"]]["orthographic"]
        assert projection["xmag"] > 0 and projection["ymag"] > 0
        for pose in poses[::6]:
            assert pose[index] == poses[0][index], "The selected camera must stay fixed"
            for joint in focal:
                depth = sum(value * (point - origin)
                            for value, point, origin in zip(line, world(pose, ids[joint]), center, strict=True))
                assert projection["znear"] < depth < projection["zfar"]
    front, side, extra = [rays[key] for key in ("front", "side", "extra")]
    assert abs(front[0]) < .10 and front[2] > .86
    assert side[0] < -.92 and abs(side[2]) < .34
    assert extra[0] < -.25 and extra[2] > .32


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=19, smooth_skin=True, frame_rate=FPS)
    asset = clip.asset
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    vertices = vertices_by_joint(clip.vertices)
    radius, station = bar_geometry(clip, vertices)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    poses = [asset.sample(clip.tracks, sample / SAMPLE_RATE)
             for sample in range(round(SAMPLE_RATE * DURATION) + 1)]
    motion = joint_motion(clip, poses)
    contacts = mesh_contacts(clip, mesh_faces(clip), poses, vertices, radius)
    verify_cameras(clip, poses)
    if bounds_output:
        framed = clip.vertices + [(clip.indexes[FRAME], point) for point in station]
        bounds = camera_bounds(asset, clip.tracks, framed, clip.indexes, CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    gzip_bytes = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert gzip_bytes < 150 * 1024
    return {"bytes": asset.bytes, "sha256": asset.digest, "gzipBytes": gzip_bytes,
            "animationSamples": len(clip.poses),
            "kinematicSamples": len(poses), **motion, **contacts, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
