#!/usr/bin/env python3
"""Verify the exported forward lunge's stepping pattern, foot contacts and knee paths."""

import argparse
from dataclasses import dataclass
import gzip
from itertools import pairwise
import json
from math import atan2, degrees, dist
from pathlib import Path

from verify_pushup import angle_between, camera_bounds, combine, load_repetition, rotate, rotation_rows, skin_point, vertices_by_joint


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/forward-lunge.glb"
MOTION_ID = "fitnesslog-alternating-forward-lunge"
DURATION, FPS, SAMPLE_RATE = 8.0, 60, 120
HALF = DURATION / 2
PHASES = {"setup": 0, "step_right": .35, "lower_right": 1.10, "bottom_right": 1.95, "return_right": 2.25,
          "switch_left": 3.78, "step_left": 4.35, "lower_left": 5.10, "bottom_left": 5.95, "return_left": 6.25,
          "reset": 7.78}
SOLE_FLAT, LEAD_RELEASE = 1.27, 2.80
CAMERAS = {"front": "Front · standing and raised", "side": "Side · right", "extra": "Three-quarter · right"}
SIDES = ("R", "L")
SIDE_NAMES = {"R": "right", "L": "left"}
FORWARD = -1  # glTF coordinates put the model's forward direction along −Z.
FLOOR_TOLERANCE = .001
GZIP_LIMIT = 150 * 1024


@dataclass(frozen=True)
class Foot:
    heel: tuple
    forefoot: tuple

    @property
    def heel_center(self):
        return centroid(self.heel)

    @property
    def forefoot_center(self):
        return centroid(self.forefoot)

    @property
    def clearance(self):
        return min(point[1] for point in (*self.heel, *self.forefoot))


@dataclass(frozen=True)
class LungePose:
    pelvis: tuple
    knees: dict
    angles: dict
    feet: dict
    rear_knee_mesh_clearance: float


def centroid(points):
    return tuple(sum(values) / len(points) for values in zip(*points, strict=True))


def world(pose, joint, point):
    origin, rotation = pose[joint]
    return combine(origin, rotate(rotation, point))


def mm(value):
    return round(1000 * value, 3)


def projected_patch(clip, rigid, start, side, region):
    """Select coplanar sole vertices on each side of the articulated shoe hinge."""
    joint = clip.indexes[f"{region}.{side}"]
    points = tuple(sorted({point for point in rigid[joint] if abs(world(start, joint, point)[1]) < .00004}))
    assert len(points) >= 3, (side, region, "Require actual flat sole geometry")
    assert max(point[0] for point in points) - min(point[0] for point in points) > .027, (side, region)
    assert max(point[1] for point in points) - min(point[1] for point in points) > .034, (side, region)
    return joint, points


def contact_drift(points, reference):
    return max(dist(a, b) for a, b in zip(points, reference, strict=True))


def contact_gap(points):
    return max(abs(point[1]) for point in points)


def phase_frames(side):
    label = SIDE_NAMES[side]
    offset = 0 if side == "R" else HALF
    seconds = (PHASES[f"step_{label}"] - offset, PHASES[f"lower_{label}"] - offset, SOLE_FLAT,
               PHASES[f"bottom_{label}"] - offset, PHASES[f"return_{label}"] - offset,
               LEAD_RELEASE, PHASES["switch_left" if side == "R" else "reset"] - offset)
    return tuple(round(second * SAMPLE_RATE) for second in seconds)


def contact_geometry(clip, start):
    ids = clip.indexes
    rigid = vertices_by_joint(clip.vertices)
    feet = {side: tuple(projected_patch(clip, rigid, start, side, region) for region in ("Shoe", "Toe contact"))
            for side in SIDES}
    weighted = [bind for bind in clip.skin if len(bind) > 1]
    assert len(weighted) > 450, "Require a deforming avatar"
    legs = {lead: tuple(ids[f"{name}.{lead}"] for name in ("Thigh", "Shin", "Shoe")) for lead in SIDES}
    knees = {}
    for side, (thigh, shin, shoe) in legs.items():
        for pair in ({ids["Pelvis"], thigh}, {thigh, shin}, {shin, shoe}):
            assert sum({j for j, _, _ in bind} == pair for bind in weighted) >= 30, (side, pair)
        center = start[shin][0]
        knees[side] = [bind for bind in clip.skin
                       if any(joint in (shin, thigh) for joint, _, _ in bind) and dist(skin_point(bind, start), center) < .080]
        assert len(knees[side]) > 50 and sum(len(bind) > 1 for bind in knees[side]) > 35
    return rigid, feet, weighted, legs, knees


def sample_reps(clip, start):
    ids = clip.indexes
    rigid, feet, weighted, legs, knees = contact_geometry(clip, start)
    home = start[ids["Pelvis"]][0]
    leg_segments = {side: tuple(dist(start[a][0], start[b][0]) for a, b in pairwise(joints)) for side, joints in legs.items()}
    reps = {side: [] for side in SIDES}
    floors = []
    half_frames = round(HALF * SAMPLE_RATE)
    metrics = {"maximumKneeLateralErrorMm": 0, "maximumTorsoPitchDegrees": 0, "maximumTorsoSideBendDegrees": 0}
    for frame in range(2 * half_frames + 1):
        pose = clip.asset.sample(clip.tracks, frame / SAMPLE_RATE)
        pelvis, neck, head = (pose[ids[name]][0] for name in ("Pelvis", "Neck", "Head"))
        pelvis_turn = rotate(pose[ids["Pelvis"]][1], (1, 0, 0))
        assert pelvis_turn[0] > .985 and abs(pelvis[0] - home[0]) < .145, (frame, pelvis_turn, pelvis)
        torso_pitch = degrees(atan2(FORWARD * (neck[2] - pelvis[2]), neck[1] - pelvis[1]))
        torso_side = degrees(atan2(abs(neck[0] - pelvis[0]), neck[1] - pelvis[1]))
        assert -4 < torso_pitch < 29 and torso_side < 8 and angle_between(pelvis, neck, head) > 170, (frame, torso_pitch, torso_side)
        metrics["maximumTorsoPitchDegrees"] = max(metrics["maximumTorsoPitchDegrees"], torso_pitch)
        metrics["maximumTorsoSideBendDegrees"] = max(metrics["maximumTorsoSideBendDegrees"], torso_side)

        floor = float("inf")
        for joint, points in rigid.items():
            origin, rotation = pose[joint]
            rx, ry, rz = rotation_rows(rotation)[1]
            floor = min(floor, origin[1] + min(rx*x + ry*y + rz*z for x, y, z in points))
        floor = min(floor, *(skin_point(bind, pose)[1] for bind in weighted))
        floors.append(floor)
        assert floor >= -FLOOR_TOLERANCE, (frame, mm(floor), "Rendered body entered the floor")

        sides = {side: Foot(*(tuple(world(pose, joint, point) for point in points) for joint, points in foot))
                 for side, foot in feet.items()}
        rails = sides["R"].forefoot_center[0] - sides["L"].forefoot_center[0]
        assert .135 < rails < .40, (frame, rails, "Keep the shoes on separate rails")
        angles, knee_positions = {}, {}
        for side, joints in legs.items():
            hip, knee, ankle = (pose[joint][0] for joint in joints)
            lengths = dist(hip, knee), dist(knee, ankle)
            assert all(abs(nominal - actual) < .001 for nominal, actual in zip(leg_segments[side], lengths, strict=True))
            lateral_error = abs(knee[0] - sides[side].forefoot_center[0])
            assert lateral_error < .055, (frame, side, mm(lateral_error), "Knee tracks along its own foot")
            metrics["maximumKneeLateralErrorMm"] = max(metrics["maximumKneeLateralErrorMm"], mm(lateral_error))
            knee_positions[side], angles[side] = knee, 180 - angle_between(hip, knee, ankle)
        # The shared midpoint closes the right rep and serves as the start of the left rep.
        for lead in (SIDES if frame == half_frames else ("R",) if frame < half_frames else ("L",)):
            rear = "L" if lead == "R" else "R"
            knee_gap = min(skin_point(bind, pose)[1] for bind in knees[rear])
            reps[lead].append(LungePose(pelvis, knee_positions, angles, sides, knee_gap))
    metrics["minimumAvatarFloorClearanceMm"] = mm(min(floors))
    return reps, weighted, metrics


def verify_rep(frames, lead):
    rear = "L" if lead == "R" else "R"
    begin, touch, flat, bottom, rise, leave, reset = phase_frames(lead)
    first, loaded, deepest = frames[0], frames[flat], frames[bottom]
    base_foot, loaded_foot = first.feet[lead], loaded.feet[lead]
    first_touch = frames[touch].feet[lead]
    heelstrike = min(point[1] for point in first_touch.heel)
    toe_hover = min(point[1] for point in first_touch.forefoot)
    assert abs(heelstrike) < .0015 and toe_hover - heelstrike > .008, (lead, mm(heelstrike), mm(toe_hover))
    heel_indices = [index for index, point in enumerate(first_touch.heel) if point[1] < heelstrike + .0002]
    assert len(heel_indices) >= 2, "Require the actual back edge of the sole at landing"
    heel_pivot_error = max(dist(frame.feet[lead].heel[index], first_touch.heel[index])
                           for frame in frames[touch:flat + 1] for index in heel_indices)
    assert heel_pivot_error < .004, (lead, mm(heel_pivot_error), "Lead heel settles while the forefoot lowers")
    forefoot = first.feet[rear].forefoot
    maximum_rear_drift = max(contact_drift(frame.feet[rear].forefoot, forefoot) for frame in frames)
    maximum_rear_gap = max(contact_gap(frame.feet[rear].forefoot) for frame in frames)
    assert maximum_rear_drift < .001 and maximum_rear_gap < .001, (lead, mm(maximum_rear_drift), mm(maximum_rear_gap))
    front_drift = max(max(contact_drift(frame.feet[lead].heel, loaded_foot.heel),
                          contact_drift(frame.feet[lead].forefoot, loaded_foot.forefoot)) for frame in frames[flat:leave + 1])
    front_gap = max(max(contact_gap(frame.feet[lead].heel), contact_gap(frame.feet[lead].forefoot))
                    for frame in frames[flat:leave + 1])
    assert front_drift < .002 and front_gap < .001, (lead, mm(front_drift), mm(front_gap), "Keep the full lead shoe planted under load")
    stride = FORWARD * (loaded_foot.heel_center[2] - base_foot.heel_center[2])
    assert .40 < stride < 1.03, (lead, mm(stride), "The lead foot steps forward")
    rear_heel_lift = deepest.feet[rear].heel_center[1] - first.feet[rear].heel_center[1]
    assert .045 < rear_heel_lift < .245, (lead, mm(rear_heel_lift), "The rear heel rises on a planted forefoot")
    travel = [FORWARD * (frame.feet[lead].heel_center[2] - base_foot.heel_center[2]) for frame in frames]
    for swing, direction in ((range(begin, touch + 1), 1), (range(leave, reset + 1), -1)):
        middle = max(frames[index].feet[lead].clearance for index in swing)
        assert middle > .025, (lead, swing, mm(middle), "The leading sole must clear the floor during travel")
        for first_step, next_step in pairwise(swing):
            delta = direction * (travel[next_step] - travel[first_step])
            assert -.003 < delta < .029, (lead, first_step, mm(delta), "Show a continuous step without reversing")
            if delta > .004:
                assert max(frames[first_step].feet[lead].clearance, frames[next_step].feet[lead].clearance) > .001
    for frame in (*frames[:begin + 1], *frames[reset:]):
        assert max(contact_drift(frame.feet[lead].heel, base_foot.heel),
                   contact_drift(frame.feet[lead].forefoot, base_foot.forefoot),
                   contact_drift(frame.feet[rear].heel, first.feet[rear].heel)) < .002
        assert dist(frame.pelvis, first.pelvis) < .003

    for side in SIDES:
        peak = deepest.angles[side]
        assert 68 < peak < 113 and peak - frames[0].angles[side] > 45, (lead, side, peak)
        assert all(frames[b].angles[side] >= frames[a].angles[side] - 1.5 for a, b in pairwise(range(touch, bottom + 1)))
        assert all(frames[b].angles[side] <= frames[a].angles[side] + 1.5 for a, b in pairwise(range(rise, leave + 1)))
    knee_gap = min(frame.rear_knee_mesh_clearance for frame in frames)
    assert .026 < knee_gap < .22, (lead, mm(knee_gap), "The bent rear knee hovers above the floor")
    front_knee = deepest.knees[lead]
    front_ankle = deepest.feet[lead].heel_center
    shin_over_foot = FORWARD * (front_knee[2] - front_ankle[2])
    assert -.035 < shin_over_foot < .23, (lead, mm(shin_over_foot), "The lower front shin tracks within the footprint")
    drop = first.pelvis[1] - deepest.pelvis[1]
    forward_hip_travel = FORWARD * (deepest.pelvis[2] - first.pelvis[2])
    assert .19 < drop < .43 and .13 < forward_hip_travel < stride, (lead, mm(drop), mm(forward_hip_travel))
    assert max(dist(deepest.pelvis, frame.pelvis) for frame in frames[bottom:rise + 1]) < .003, (
        lead, "Show a stable bottom position before returning"
    )
    for slice_, direction in ((frames[touch:bottom + 1], -1), (frames[rise:leave + 1], 1)):
        changes = [direction * (b.pelvis[1] - a.pelvis[1]) for a, b in pairwise(slice_)]
        assert min(changes) > -.0013 and max(changes) < .02, (lead, mm(min(changes)), mm(max(changes)))
    assert max(dist(a.pelvis, b.pelvis) for a, b in pairwise(frames)) < .028, "The torso follows a continuous path"
    return {"forwardStepMm": mm(stride), "pelvisDropMm": mm(drop), "pelvisForwardTravelMm": mm(forward_hip_travel),
            "rearHeelRiseMm": mm(rear_heel_lift), "frontSoleDriftMm": mm(front_drift),
            "rearForefootDriftMm": mm(maximum_rear_drift), "frontSoleClearanceMm": mm(front_gap),
            "leadToeClearanceAtHeelStrikeMm": mm(toe_hover), "heelStrikeDriftMm": mm(heel_pivot_error),
            "rearForefootClearanceMm": mm(maximum_rear_gap), "minimumRearKneeMeshClearanceMm": mm(knee_gap),
            "leadKneeFlexionDegrees": round(deepest.angles[lead], 2), "rearKneeFlexionDegrees": round(deepest.angles[rear], 2)}


def verify_symmetry(reps):
    worst = 0
    for right, left in zip(reps["R"], reps["L"], strict=True):
        pairs = [(right.pelvis, left.pelvis)]
        for side, opposite in (("R", "L"), ("L", "R")):
            first, last = right.feet[side], left.feet[opposite]
            pairs.extend(((first.heel_center, last.heel_center), (first.forefoot_center, last.forefoot_center),
                          (right.knees[side], left.knees[opposite])))
        worst = max(worst, *(dist(a, (-b[0], b[1], b[2])) for a, b in pairs))
    assert worst < .004, (mm(worst), "Both repetitions follow the reflected path")
    return mm(worst)


def verify_views(clip, start):
    assert {node["name"] for node in clip.asset.model["nodes"] if "camera" in node} == set(CAMERAS.values())
    directions = {view: rotate(start[clip.indexes[name]][1], (0, 0, -1)) for view, name in CAMERAS.items()}
    assert directions["front"][2] > .91 and directions["side"][0] < -.90, directions
    assert directions["extra"][0] < -.30 and directions["extra"][2] > .28, directions
    assert all(not any(node == clip.indexes[name] for node, _ in clip.tracks) for name in CAMERAS.values())


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True, frame_rate=FPS)
    start = clip.poses[0]
    metadata = next(node["extras"] for node in clip.asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in metadata["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in metadata["coach"].values())
    repetitions, weighted, motion = sample_reps(clip, start)
    metrics = {side: verify_rep(frames, side) for side, frames in repetitions.items()}
    mirror = verify_symmetry(repetitions)
    verify_views(clip, start)
    if bounds_output:
        bounds = camera_bounds(clip.asset, clip.tracks, clip.vertices, clip.indexes, CAMERAS, duration=DURATION, weighted=weighted)
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    compressed = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert compressed < GZIP_LIMIT, "Keep the demo small enough for phone playback"
    return {"bytes": clip.asset.bytes, "gzipBytes": compressed, "sha256": clip.asset.digest,
            "animationSamples": len(clip.poses), "contactSamples": round(DURATION * SAMPLE_RATE) + 1,
            "weightedVertices": len(weighted), "maximumMirrorErrorMm": mirror, "sides": metrics, **motion}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
