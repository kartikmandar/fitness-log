#!/usr/bin/env python3
"""Verify the bodyweight split squat's fixed feet, knee paths and lead changes."""

import argparse
import gzip
import json
from math import dist
from pathlib import Path

from verify_dumbbell_split_squat import near_floor_patches
from verify_hinge import verify_hinge_skin
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point

DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/bodyweight-split-squat.glb"
MOTION_ID = "oedb-1907"
DURATION = 12.0
CAMERAS = {"front": "Front · knee tracking", "side": "Side · split stance", "extra": "Three-quarter · both feet"}
PHASES = {"setup_right": 0.0, "lower_right": .40, "bottom_right": 1.75, "rise_right": 2.20,
          "reset_right": 3.55, "switch_left": 3.85, "setup_left": 6.0, "lower_left": 6.40,
          "bottom_left": 7.75, "rise_left": 8.20, "reset_left": 9.55, "switch_right": 9.85}
SWITCH_STEPS = ((3.85, 4.78, "L"), (4.98, 5.88, "R"), (9.85, 10.78, "R"), (10.98, 11.88, "L"))


def contact_indices(clip):
    indices = {}
    for side in "RL":
        ids = {clip.indexes[f"{part}.{side}"] for part in ("Shoe", "Toe contact")}
        indices[side] = [index for index, bind in enumerate(clip.skin) if all(joint in ids for joint, _, _ in bind)]
    return indices


def verify_split_supports(clip, sampled, foot_vertices):
    asset, ids = clip.asset, clip.indexes
    front_areas, back_areas, bottom_clearances, hip_drops = [], [], [], []
    greatest_foot_drift = 0
    for offset, lead, rear in ((0, "R", "L"), (6, "L", "R")):
        initial = sampled[round(60 * offset)]
        heel_ids = {side: ids[f"Shoe.{side}"] for side in "RL"}
        toe_ids = {side: ids[f"Toe contact.{side}"] for side in "RL"}
        feet = {"front heel": heel_ids[lead], "front forefoot": toe_ids[lead],
                "rear heel": heel_ids[rear], "rear forefoot": toe_ids[rear]}
        fixed_points = {index: skin_point(clip.skin[index], initial) for side in "RL" for index in foot_vertices[side]}
        patches = near_floor_patches(clip, fixed_points, feet)
        front_areas.append(min(patches["front heel"], patches["front forefoot"]))
        back_areas.append(patches["rear forefoot"])
        assert min(front_areas[-1], back_areas[-1]) > .002 and patches["rear heel"] == 0
        rear_heel = [point[1] for index, point in fixed_points.items()
                     if any(joint == feet["rear heel"] and offset[1] < -.025
                            for joint, offset, _ in clip.skin[index])]
        assert rear_heel and min(rear_heel) > .10, "The rear heel stays raised throughout its rep"
        assert abs(initial[toe_ids[lead]][0][0] - initial[toe_ids[rear]][0][0]) > .23
        assert initial[toe_ids[rear]][0][2] - initial[toe_ids[lead]][0][2] > .80

        until = round(60 * (offset + 3.85))
        for frame in range(round(60 * offset), until + 1):
            pose = sampled[frame]
            hip = ids["Pelvis"]
            assert dist(pose[hip][0][::2], initial[hip][0][::2]) < .001
            for index in feet.values():
                assert abs(sum(a * b for a, b in zip(pose[index][1], initial[index][1], strict=True))) > .99999
            greatest_foot_drift = max(greatest_foot_drift, *(dist(pose[index][0], initial[index][0])
                                                           for index in feet.values()))
        rear_knee = ids[f"Shin.{rear}"]
        near_knee = [bind for bind in clip.skin if any(joint == rear_knee and abs(point[1]) < .09
                                                      for joint, point, _ in bind)]
        held = asset.sample(clip.tracks, offset + 1.95)
        clearance = min(skin_point(bind, held)[1] for bind in near_knee)
        assert .006 < clearance < .035, "The rear knee must hover above the floor at the bottom"
        bottom_clearances.append(clearance)
        hip_drops.append(initial[ids["Pelvis"]][0][1] - held[ids["Pelvis"]][0][1])
        assert .31 < hip_drops[-1] < .34
    assert greatest_foot_drift < .00004, "The stance feet must stay fixed during both repetitions"
    return front_areas, back_areas, bottom_clearances, hip_drops, greatest_foot_drift


def verify_switches(clip, sampled, foot_vertices):
    ids = clip.indexes
    maximum_lifts = []
    for start, end, side in SWITCH_STEPS:
        opposite = "L" if side == "R" else "R"
        toe = ids[f"Toe contact.{side}"]
        supporting_toe = ids[f"Toe contact.{opposite}"]
        first_frame = round(60 * start)
        last_frame = round(60 * end)
        start_position = sampled[first_frame][toe][0]
        end_position = sampled[last_frame][toe][0]
        assert abs(end_position[2] - start_position[2]) > .80
        stationary = sampled[first_frame][supporting_toe][0]
        lifts = []
        for pose in sampled[first_frame:last_frame + 1]:
            assert dist(pose[supporting_toe][0], stationary) < .00004
            current = pose[toe][0]
            assert abs(current[0] - start_position[0]) < .00004, "Keep separate lanes under the hips"
            lowest = min(skin_point(clip.skin[index], pose)[1] for index in foot_vertices[side])
            lifts.append(lowest)
            if min(abs(current[2] - start_position[2]), abs(current[2] - end_position[2])) > .005:
                assert lowest > .0018, "The moving shoe must lift before traveling along the floor"
        assert max(lifts) > .08 and max(abs(lifts[0]), abs(lifts[-1])) < .001
        maximum_lifts.append(max(lifts))
    for seconds in (4.88, 10.88):
        gathered = sampled[round(60 * seconds)]
        assert abs(gathered[ids["Toe contact.R"]][0][2] - gathered[ids["Toe contact.L"]][0][2]) < .001
    return maximum_lifts


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    asset, ids = clip.asset, clip.indexes
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    assert len(metadata["form_sources"]) == 2 and len(asset.model["meshes"]) == 1
    assert not any(name.startswith("Grip weight") for name in ids), "The displayed exercise uses bodyweight"

    sampled = [asset.sample(clip.tracks, frame / 60) for frame in range(round(60 * DURATION) + 1)]
    feet = contact_indices(clip)
    fronts, rears, clearance, drop, drift = verify_split_supports(clip, sampled, feet)
    switches = verify_switches(clip, sampled, feet)
    min_y = float("inf")
    max_knee_error = 0
    for pose in sampled:
        min_y = min(min_y, *(skin_point(bind, pose)[1] for bind in clip.skin))
        for side in "RL":
            hip, knee, ankle = (pose[ids[f"{part}.{side}"]][0] for part in ("Thigh", "Shin", "Shoe"))
            assert abs(dist(hip, knee) - .395) < .001 and abs(dist(knee, ankle) - .365) < .001
            max_knee_error = max(max_knee_error, abs(knee[0] - ankle[0]))
    assert min_y > -.001, "The avatar stays above the floor"
    assert max_knee_error < .001, "Knees stay aligned with the feet in the front view"
    for offset, side in ((0, "R"), (6, "L")):
        pose = asset.sample(clip.tracks, offset + 1.95)
        hip, knee, ankle = (pose[ids[f"{part}.{side}"]][0] for part in ("Thigh", "Shin", "Shoe"))
        assert 73 < angle_between(hip, knee, ankle) < 87

    first = sampled[0]
    front, side, extra = [rotate(first[ids[name]][1], (0, 0, 1)) for name in CAMERAS.values()]
    assert front[2] < -.96 and side[0] > .99 and .6 < extra[0] < .9
    if bounds_output:
        bounds = camera_bounds(asset, clip.tracks, clip.vertices, ids, CAMERAS, duration=DURATION, weighted=blended)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    compressed = len(gzip.compress(path.read_bytes(), compresslevel=9, mtime=0))
    assert compressed < 150 * 1024
    return {
        "bytes": asset.bytes, "compressedBytes": compressed, "sha256": asset.digest,
        "duration": DURATION, "samples": len(sampled), "animatedJoints": len(clip.joints),
        "hipDropMm": [round(value * 1000, 2) for value in drop],
        "rearKneeBottomClearanceMm": [round(value * 1000, 3) for value in clearance],
        "maxStanceFootDriftMm": round(drift * 1000, 4),
        "maxFrontKneeTrackingErrorMm": round(max_knee_error * 1000, 4),
        "minFloorClearanceMm": round(min_y * 1000, 4),
        "minFrontFootContactAreaMm2": round(min(fronts) * 1e6, 2),
        "minRearForefootContactAreaMm2": round(min(rears) * 1e6, 2),
        "switchFootLiftMm": [round(value * 1000, 2) for value in switches],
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
