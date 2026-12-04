#!/usr/bin/env python3
"""Check the exported knee range, band contact, and grounded stance."""

import argparse
import json
from itertools import pairwise
from math import dist
from pathlib import Path
from types import SimpleNamespace

from assemble_band_terminal_knee_extension import scene_nodes
from verify_band_row import midpoint, segment_hits
from verify_bodyweight_squat import sole_patch_areas
from verify_pushup import (
    Asset,
    angle_between,
    camera_bounds,
    inverse_bind_point,
    rotate,
    skin_point,
)

MOTION_ID = "oedb-2494"
DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/bodyweight-squat.glb"
DURATION = 5.0
SAMPLE_RATE = 60
CAMERAS = {"front": "TKE Front · standing", "side": "TKE Side · right", "extra": "TKE Three-quarter · right"}
SHOES = ("Toe contact.R", "Toe contact.L")
BAND = "Elastic knee band"
ANCHOR = "Fixed knee-height band anchor"


def get_mesh(asset, node):
    return asset.model["meshes"][asset.model["nodes"][node]["mesh"]]["primitives"][0]


def mesh_bindings(asset, node, primitive):
    skin = asset.model["skins"][asset.model["nodes"][node]["skin"]]
    matrices = asset.accessor(skin["inverseBindMatrices"])
    attributes = primitive["attributes"]
    positions, joints, weights = (asset.accessor(attributes[key]) for key in ("POSITION", "JOINTS_0", "WEIGHTS_0"))
    return [tuple((skin["joints"][joint], inverse_bind_point(matrices[joint], point), weight)
                  for joint, weight in zip(ids, amplitudes, strict=True) if weight > 0)
            for point, ids, amplitudes in zip(positions, joints, weights, strict=True)]


def grouped_band_ends(asset, mesh, bindings, foot, thigh, initial):
    faces = [index for index, in asset.accessor(mesh["indices"])]
    ends = []
    for sign in (-1, 1):
        contact, mount = set(), set()
        for offset in range(0, len(faces), 3):
            face = [bindings[index] for index in faces[offset:offset + 3]]
            assert all(len(binding) == 1 for binding in face), "The cuff and anchor are separately attached"
            if {binding[0][0] for binding in face} != {foot, thigh}:
                continue
            mounts = [binding for binding in face if binding[0][0] == foot]
            if all((skin_point(binding, initial)[0] - .209) * sign > 0 for binding in mounts):
                mount.update(mounts)
                contact.update(binding for binding in face if binding[0][0] == thigh)
        assert len(contact) == len(mount) == 4, "Each band span must meet both the cuff and anchor"
        ends.append((contact, mount))
    return ends


def signed_knee_offset(hip, knee, ankle):
    descent = (hip[1] - knee[1]) / (hip[1] - ankle[1])
    straight = hip[2] + (ankle[2] - hip[2]) * descent
    return straight - knee[2]


def verify(path, bounds_output=None):
    asset = Asset(path)
    model = asset.model
    # A packed exercise uses a named scene so the squat never shows these props.
    scene, = (index for index, item in enumerate(model["scenes"])
              if any(model["nodes"][root]["name"] == BAND for root in item["nodes"]))
    model["scene"] = scene
    active_nodes = list(scene_nodes(model, model["scenes"][scene]["nodes"]))
    indexes = {model["nodes"][node]["name"]: node for node in active_nodes}
    assert len(indexes) == len(active_nodes), "Expected distinct names within the active exercise scene"
    for index, legacy in enumerate(model["scenes"]):
        if index != scene:
            assert not set(scene_nodes(model, legacy["nodes"])) & set(active_nodes), "Exercise scenes must have their own nodes"
    animation, = (clip for clip in model["animations"] if clip.get("extras", {}).get("motion_id") == MOTION_ID)
    tracks = {(channel["target"]["node"], channel["target"]["path"]): asset.track(animation["samplers"][channel["sampler"]])
              for channel in animation["channels"]}
    assert max(times[-1] for times, _, _ in tracks.values()) == DURATION
    phases = animation["extras"]["coach"]
    assert [name for name, _ in sorted(phases.items(), key=lambda item: item[1]["start"])] == [
        "setup", "straighten", "hold", "return", "reset",
    ]
    assert all(phase["cue"].strip() for phase in phases.values())
    assert len({model["nodes"][indexes[name]]["camera"] for name in CAMERAS.values()}) == 3
    assert not model.get("images") and "KHR_materials_unlit" in model["extensionsUsed"]
    avatar_index = indexes["Knit training kit avatar"]
    joint_nodes = model["skins"][model["nodes"][avatar_index]["skin"]]["joints"]
    assert set(joint_nodes) <= set(active_nodes)
    assert all(node in joint_nodes for node, _ in tracks)
    avatar_mesh = get_mesh(asset, avatar_index)
    clothing = mesh_bindings(asset, avatar_index, avatar_mesh)
    clothing_faces = [index for index, in asset.accessor(avatar_mesh["indices"])]
    band_mesh = get_mesh(asset, indexes[BAND])
    band_bindings = mesh_bindings(asset, indexes[BAND], band_mesh)
    anchor_mesh = get_mesh(asset, indexes[ANCHOR])
    anchor_positions = asset.accessor(anchor_mesh["attributes"]["POSITION"])
    assert min(point[1] for point in anchor_positions) == 0
    anchor_bracket = [point for point in anchor_positions if .49 < point[1] < .54]
    anchor_front = max(point[2] for point in anchor_bracket)
    assert -.775 < anchor_front < -.773
    initial = asset.sample(tracks, 0)
    terminal = asset.sample(tracks, DURATION)
    for node in joint_nodes:
        assert dist(initial[node][0], terminal[node][0]) < .0001
        assert abs(sum(a * b for a, b in zip(initial[node][1], terminal[node][1], strict=True))) > .99999
    for name in SHOES:
        assert min(sole_patch_areas(SimpleNamespace(asset=asset, skin=clothing), initial, indexes[name])) > .0005
    soles = {indexes[name]: [binding for binding in clothing if len(binding) == 1 and
                             binding[0][0] == indexes[name] and abs(skin_point(binding, initial)[1]) < 1e-5]
             for name in SHOES}
    feet = [(binding, skin_point(binding, initial)) for bindings in soles.values() for binding in bindings]
    assert len(feet) > 24
    thigh = indexes["Thigh.R"]
    bands = grouped_band_ends(asset, band_mesh, band_bindings, indexes["Toe contact.R"], thigh, initial)
    posterior_band = {binding for binding in band_bindings if binding[0][0] == thigh and
                      abs(binding[0][1][0]) < 1e-5}
    assert len(posterior_band) == 4
    left_and_right_spans, knee_ranges, support_ranges, support_travel = [], [], [], []
    anchor_error, foot_drift, cuff_distance, thigh_travel = 0.0, 0.0, [], 0.0
    initial_pelvis = initial[indexes["Pelvis"]][0]
    for sample in range(round(SAMPLE_RATE * DURATION) + 1):
        pose = asset.sample(tracks, sample / SAMPLE_RATE)

        def place(name, frame=pose):
            return frame[indexes[name]][0]

        assert pose[indexes[ANCHOR]] == initial[indexes[ANCHOR]], "The anchor stand must stay fixed"
        foot_drift = max(foot_drift, *(dist(skin_point(binding, pose), start) for binding, start in feet))
        pelvis, neck = place("Pelvis"), place("Neck")
        thigh_travel = max(thigh_travel, dist(pelvis, initial_pelvis))
        assert abs(pelvis[0] - neck[0]) < .0005 and abs(pelvis[2] - neck[2]) < .0005
        hip, knee, ankle = [place(f"{name}.R") for name in ("Thigh", "Shin", "Shoe")]
        support_hip, support_knee, support_ankle = [place(f"{name}.L") for name in ("Thigh", "Shin", "Shoe")]
        for start, center, end in ((hip, knee, ankle), (support_hip, support_knee, support_ankle)):
            assert abs(dist(start, center) - .395) < .001 and abs(dist(center, end) - .365) < .001
            assert abs(center[0] - end[0]) < .0005
            assert signed_knee_offset(start, center, end) > 0, "The knee should never travel past straight"
        knee_ranges.append(180 - angle_between(hip, knee, ankle))
        support_ranges.append(180 - angle_between(support_hip, support_knee, support_ankle))
        support_travel.append(support_knee[2])
        spans = []
        for contact, mount in bands:
            attached = [skin_point(binding, pose) for binding in mount]
            for x, y, z in attached:
                assert .186 < x < .232 and .496 < y < .536, "Both band ends must fit the mount"
                anchor_error = max(anchor_error, abs(z - anchor_front))
            cuff = midpoint([skin_point(binding, pose) for binding in contact])
            spans.append(dist(cuff, midpoint(attached)))
        left_and_right_spans.append(spans)

        if sample % 15 == 0:
            # Use the actual skinned trouser shell, not the pose's nominal circumference.
            samples = [skin_point(binding, pose) for binding in clothing]
            sleeve = [[samples[index] for index in clothing_faces[offset:offset + 3]]
                      for offset in range(0, len(clothing_faces), 3)
                      if all(any(joint == thigh for joint, _, _ in clothing[index])
                             for index in clothing_faces[offset:offset + 3])]
            for contact, mount in bands:
                for cuff_corner in contact:
                    for anchor_corner in mount:
                        assert not segment_hits(skin_point(cuff_corner, pose), skin_point(anchor_corner, pose), sleeve), (
                            "The band spans must pass outside the actual trouser mesh"
                        )
            for binding in posterior_band:
                point = skin_point(binding, pose)
                joint_origin, heading = pose[thigh]
                axial_shift = rotate(heading, (0, binding[0][1][1], 0))
                axis_point = tuple(a + b for a, b in zip(joint_origin, axial_shift, strict=True))
                edge = tuple(a + (b - a) * 1.4 for a, b in zip(axis_point, point, strict=True))
                intersections = segment_hits(axis_point, edge, sleeve)
                assert intersections, "The posterior loop should wrap the actual thigh surface"
                shell = min(intersections) * dist(axis_point, edge)
                cuff_distance.append(dist(axis_point, point) - shell)

    stop, release, reset = (round(phases[name]["start"] * SAMPLE_RATE) for name in ("hold", "return", "reset"))
    stretch = [end - start for start, end in zip(left_and_right_spans[0], left_and_right_spans[stop], strict=True)]
    assert .04 < min(stretch) <= max(stretch) < .11 and min(left_and_right_spans[0]) > .55
    for spans in zip(*left_and_right_spans, strict=True):
        assert all(current <= next_span + .00001 for current, next_span in pairwise(spans[:stop + 1]))
        assert max(spans[stop:release + 1]) - min(spans[stop:release + 1]) < .00001
        assert all(current >= next_span - .00001 for current, next_span in pairwise(spans[release:reset + 1]))
    assert 17 < knee_ranges[0] < 20 and 1 < knee_ranges[stop] < 3
    assert 1 < min(knee_ranges) and max(knee_ranges) < 20
    assert 6 < min(support_ranges) <= max(support_ranges) < 22
    assert max(support_travel) - min(support_travel) < .04
    assert foot_drift < .0005 and anchor_error < .0005 and thigh_travel < .032
    assert -.002 < min(cuff_distance) <= max(cuff_distance) < .016

    front_forward, side_forward, quarter_forward = [rotate(initial[indexes[name]][1], (0, 0, -1)) for name in CAMERAS.values()]
    assert front_forward[2] > .99 and side_forward[0] < -.999
    assert quarter_forward[0] < -.5 and quarter_forward[2] > .4
    for camera in CAMERAS.values():
        assert model["cameras"][model["nodes"][indexes[camera]]["camera"]]["type"] == "orthographic"

    if bounds_output:
        bindings = clothing + band_bindings
        rigid = [(joint, point) for binding in bindings if len(binding) == 1 for joint, point, _ in binding]
        rigid.extend((indexes[ANCHOR], point) for point in anchor_positions)
        bounds = camera_bounds(asset, tracks, rigid, indexes, CAMERAS, duration=DURATION,
                               weighted=[binding for binding in bindings if len(binding) > 1])
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "assetBytes": asset.bytes,
        "sha256": asset.digest,
        "samples": len(knee_ranges),
        "kneeFlexionDegrees": [round(knee_ranges[0], 3), round(knee_ranges[stop], 3)],
        "maxSoleDriftMm": round(foot_drift * 1000, 4),
        "maxPelvisTravelMm": round(thigh_travel * 1000, 3),
        "maxBandAnchorGapMm": round(anchor_error * 1000, 4),
        "bandSpanIncreasesMm": [round(value * 1000, 3) for value in stretch],
        "posteriorBandShellDistanceMm": [round(value * 1000, 3) for value in (min(cuff_distance), max(cuff_distance))],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
