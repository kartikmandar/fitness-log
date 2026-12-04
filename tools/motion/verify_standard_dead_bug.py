#!/usr/bin/env python3
"""Verify the alternating Dead Bug model from its exported glTF geometry.

Technique references:
https://www.nasm.org/resource-center/exercise-library/dead-bug
https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/2505.yaml
"""

import argparse
import gzip
from itertools import pairwise
import json
from math import dist
from pathlib import Path

from verify_hinge import verify_hinge_skin
from verify_hollow_body_hold import lumbar_patch, projected_region
from verify_machine_chest_press import oriented_angle
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point, vertices_by_joint
from verify_reverse_crunch import fixture_geometry, lowest_point, mm, verify_cameras


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/dead-bug.glb"
MOTION_ID = "dead-bug"
DURATION, FPS, SAMPLE_RATE = 8.0, 20, 60
PHASES = {
    "setup": 0, "reach_left": .4, "hover_left": 1.9, "return_left": 2.3, "switch": 3.85,
    "reach_right": 4.4, "hover_right": 5.9, "return_right": 6.3, "reset": 7.85,
}
CAMERAS = {"front": "Front · overhead", "side": "Side · right and elevated", "extra": "Three-quarter · right"}
BODY = ("Pelvis", "Spine", "Neck", "Head")
ARM = ("Upper arm", "Forearm", "Palm")
LEG = ("Thigh", "Shin", "Shoe", "Toe contact")


def motion_delta(pose, reference, joints):
    return (
        max(dist(pose[joint][0], reference[joint][0]) for joint in joints),
        max(oriented_angle(pose[joint][1], reference[joint][1]) for joint in joints),
    )


def verify_support(clip, start, rigid_vertices, floor, headward):
    """The support surface depends only on the stationary torso and head joints."""
    ids = clip.indexes
    pelvis, spine = (ids[name] for name in ("Pelvis", "Spine"))
    lumbar, faces = projected_region(clip, mesh_faces(clip), {pelvis, spine})
    assert len(faces) >= 70, "Expected a continuous lower torso surface"
    points = {index: skin_point(bind, start) for index, bind in lumbar.items()}
    gap, area, width, length = lumbar_patch(points, faces, start[pelvis][0], headward, floor)
    assert -.003 < gap < .004, ("Lumbar surface gap in mm", mm(gap))
    assert area > .00025 and width > .040 and length > .025, ("Lumbar support area/span", area, width, length)

    head = ids["Head"]
    head_gap = lowest_point(start, head, rigid_vertices[head]) - floor
    shoulder_line = sum(start[ids[f"Upper arm.{side}"]][0][2] for side in "RL") / 2
    shoulder_blades = [skin_point(bind, start) for bind in clip.skin if all(joint == spine for joint, _, _ in bind)]
    back_gap = min(point[1] - floor for point in shoulder_blades if abs(point[2] - shoulder_line) < .15)
    assert -.004 < head_gap < .015, ("Head surface clearance in mm", mm(head_gap))
    assert -.004 < back_gap < .038, ("Upper-back surface clearance in mm", mm(back_gap))
    return {"headSupportGapMm": mm(head_gap), "upperBackSupportGapMm": mm(back_gap), "lumbarGapMm": mm(gap),
            "lumbarSupportAreaMm2": round(area * 1e6, 1), "lumbarSupportSpanMm": [mm(width), mm(length)]}


def verify_setup(pose, arm, leg):
    shoulder, elbow, wrist = (pose[joint][0] for joint in arm)
    hip, knee, ankle, _ = (pose[joint][0] for joint in leg)
    assert abs(angle_between(hip, knee, ankle) - 90) < 4, "The knee starts bent at 90 degrees"
    assert knee[1] - hip[1] > .382 and abs(knee[2] - hip[2]) < .033, "The raised thigh starts over the hip"
    assert abs(knee[1] - ankle[1]) < .026, "The shin starts parallel to the mat"
    assert angle_between(shoulder, elbow, wrist) > 168
    assert wrist[1] - shoulder[1] > .550 and abs(wrist[2] - shoulder[2]) < .060, "Hands start above the shoulders"


def verify_height_path(heights, reach, hover, return_start, finish):
    """Measure the joint path during reach, hover, and the controlled return."""
    assert max(abs(height - heights[0]) for height in (*heights[:reach + 1], *heights[finish:])) < .002
    assert max(abs(height - heights[hover]) for height in heights[hover:return_start + 1]) < .002
    down = [first - second for first, second in pairwise(heights[reach:hover + 1])]
    up = [second - first for first, second in pairwise(heights[return_start:finish + 1])]
    assert min(*down, *up) > -.001 and max(*down, *up) < .018, "Limbs lower and return without jumping"
    loss = heights[reach] - heights[hover]
    assert loss > .28
    for midpoint in ((reach + hover) // 2, (return_start + finish) // 2):
        assert .10 < (heights[reach] - heights[midpoint]) / loss < .93, "Both limbs move through each phase"


def verify_pair(poses, rigid_vertices, arm, leg, inactive, start_phases, floor, footprint, headward, head):
    reach, hover, return_start, finish = (round(value * SAMPLE_RATE) for value in start_phases)
    xmin, xmax, zmin, zmax = footprint
    start = poses[0]
    wrist_heights, ankle_heights, palm_gaps, shoe_gaps, knee_angles = [], [], [], [], []
    heel_vertices = [point for point in rigid_vertices[leg[-2]] if point[1] < .027]
    assert len(heel_vertices) > 25, "Measure a heel surface at the rear of the shoe"
    fixed_drift, fixed_rotation = 0., 0.
    for sample, pose in enumerate(poses):
        if reach <= sample <= finish:
            drift, rotation = motion_delta(pose, start, inactive)
            fixed_drift, fixed_rotation = max(fixed_drift, drift), max(fixed_rotation, rotation)
        shoulder, elbow, wrist = (pose[joint][0] for joint in arm)
        hip, knee, ankle, _ = (pose[joint][0] for joint in leg)
        assert abs(dist(shoulder, elbow) - .309) < .003 and abs(dist(elbow, wrist) - .270) < .003
        assert abs(dist(hip, knee) - .395) < .003 and abs(dist(knee, ankle) - .365) < .003
        assert dist(shoulder, start[arm[0]][0]) < .002 and dist(hip, start[leg[0]][0]) < .002
        assert angle_between(shoulder, elbow, wrist) > 165, "The reaching arm remains nearly straight"
        assert abs(hip[0] - ankle[0]) < .065 and abs(shoulder[0] - wrist[0]) < .115, "Keep the limbs in their own lanes"
        wrist_heights.append(wrist[1])
        ankle_heights.append(ankle[1])
        palm_gaps.append(lowest_point(pose, arm[-1], rigid_vertices[arm[-1]]) - floor)
        shoe_gaps.append(min(lowest_point(pose, joint, rigid_vertices[joint]) for joint in leg[-2:]) - floor)
        knee_angles.append(angle_between(hip, knee, ankle))
        if hover <= sample <= return_start:
            assert headward * (wrist[2] - pose[head][0][2]) > .235, "The reaching hand goes past the head"
            assert headward * (ankle[2] - hip[2]) < -.705, "The opposite leg extends away from the torso"
            heel_gap = lowest_point(pose, leg[-2], heel_vertices) - floor
            assert abs(heel_gap - shoe_gaps[-1]) < .003, "Show a heel hover with the toes clear of the mat"
            for x, _, z in (wrist, ankle):
                assert xmin < x < xmax and zmin < z < zmax, "The hovering limbs stay over the mat"

    assert fixed_drift < .002 and fixed_rotation < .35, "The unused arm and leg hold tabletop"
    for clearances in (palm_gaps, shoe_gaps):
        assert min(clearances) > .008, ("A reaching hand or shoe touched the mat", mm(min(clearances)))
        held = clearances[hover:return_start + 1]
        assert .012 < min(held) <= max(held) < .092, ("The reaching hand and shoe should hover", mm(min(held)), mm(max(held)))
    assert min(knee_angles[hover:return_start + 1]) > 167, "The moving knee lengthens to near straight"
    for angles in (knee_angles[:reach + 1], knee_angles[finish:]):
        assert max(abs(angle - 90) for angle in angles) < 4
    for heights in (wrist_heights, ankle_heights):
        verify_height_path(heights, reach, hover, return_start, finish)
    return {"palmHoverMm": mm(palm_gaps[hover]), "heelHoverMm": mm(shoe_gaps[hover]),
            "kneeExtensionDegrees": round(knee_angles[hover], 2), "inactiveLimbDriftMm": mm(fixed_drift),
            "inactiveLimbRotationDegrees": round(fixed_rotation, 3)}


def verify_camera_framing(clip, poses, mat_index, mat_vertices, blended):
    verify_cameras(clip, poses)
    asset = clip.asset
    framing = clip.vertices + [(mat_index, point) for point in mat_vertices]
    bounds = camera_bounds(asset, clip.tracks, framing, clip.indexes, CAMERAS, duration=DURATION, weighted=blended)
    front = poses[0][clip.indexes[CAMERAS["front"]]][1]
    side = poses[0][clip.indexes[CAMERAS["side"]]][1]
    assert abs(rotate(front, (1, 0, 0))[2]) > .995, "The overhead view lays the body horizontally"
    assert rotate(side, (0, 0, -1))[0] < -.95, "Side shows sagittal motion and lumbar contact"
    margins = {}
    for key, name in CAMERAS.items():
        node = asset.model["nodes"][clip.indexes[name]]
        projection = asset.model["cameras"][node["camera"]]["orthographic"]
        left, bottom, right, top = (bounds[key][edge] for edge in ("left", "bottom", "right", "top"))
        margin = min(projection["xmag"] + min(left, -right), projection["ymag"] + min(bottom, -top))
        assert margin > .025, ("Rendered mesh needs clearance inside the view", key, mm(margin))
        margins[key] = mm(margin)
    return bounds, margins


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True, frame_rate=FPS)
    asset = clip.asset
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    blended, skin_metrics = verify_hinge_skin(clip)
    mat, mat_vertices, floor, footprint = fixture_geometry(clip)
    poses = [asset.sample(clip.tracks, index / SAMPLE_RATE) for index in range(round(SAMPLE_RATE * DURATION) + 1)]
    ids, start = clip.indexes, poses[0]
    rigid_vertices = vertices_by_joint(clip.vertices)
    body = [ids[name] for name in BODY]
    headward = 1 if start[ids["Head"]][0][2] > start[ids["Pelvis"]][0][2] else -1
    torso_drift, torso_rotation = 0., 0.
    for pose in poses:
        assert pose[mat] == start[mat], "The mat stays fixed"
        drift, rotation = motion_delta(pose, start, body)
        torso_drift, torso_rotation = max(drift, torso_drift), max(rotation, torso_rotation)
    assert torso_drift < .001 and torso_rotation < .20, "The supported pelvis, low back, and head remain steady"
    contacts = verify_support(clip, start, rigid_vertices, floor, headward)

    arms = {side: [ids[f"{name}.{side}"] for name in ARM] for side in "RL"}
    legs = {side: [ids[f"{name}.{side}"] for name in LEG] for side in "RL"}
    for side in "RL":
        verify_setup(start, arms[side], legs[side])
    repetitions = {}
    for leg_side, hand_side, leg_name, finish in (("L", "R", "left", "switch"), ("R", "L", "right", "reset")):
        timing = tuple(PHASES[f"{stage}_{leg_name}"] for stage in ("reach", "hover", "return")) + (PHASES[finish],)
        repetitions[leg_name] = verify_pair(poses, rigid_vertices, arms[hand_side], legs[leg_side],
                                            arms[leg_side] + legs[hand_side], timing, floor, footprint,
                                            headward, ids["Head"])

    # Compare each moving joint with its counterpart throughout the mirrored rep.
    offset = round((PHASES["reach_right"] - PHASES["reach_left"]) * SAMPLE_RATE)
    symmetry_error = 0.
    for first, second in zip(poses[:-offset], poses[offset:], strict=True):
        for right, left in zip(arms["R"] + legs["L"], arms["L"] + legs["R"], strict=True):
            x, y, z = second[left][0]
            symmetry_error = max(symmetry_error, dist(first[right][0], (-x, y, z)))
    assert symmetry_error < .012, ("Left/right joint path difference in mm", mm(symmetry_error))

    bounds, camera_margins = verify_camera_framing(clip, poses, mat, mat_vertices, blended)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    compressed_size = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed_size < 150 * 1024, ("The clip must fit the serving budget", compressed_size)
    return {"bytes": asset.bytes, "gzipBytes": compressed_size, "sha256": asset.digest,
            "animationSamples": len(clip.poses), "contactSamples": len(poses), "repetitions": repetitions,
            "torsoDriftMm": mm(torso_drift), "torsoRotationDegrees": round(torso_rotation, 3),
            "symmetryErrorMm": mm(symmetry_error), "cameraMarginMm": camera_margins, **contacts, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
