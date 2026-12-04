#!/usr/bin/env python3
"""Verify the single-arm band's stance, handover, and working-side visibility."""

import argparse
from hashlib import sha256
import json
from math import dist
from pathlib import Path

from verify_band_row import SHOES, SOLE_POINTS, band_rings, local_point, midpoint, rigid_triangles, segment_hits
from verify_bodyweight_squat import sole_patch_areas
from verify_high_bar_back_squat import visible_depth
from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces
from verify_pushup import (
    angle_between, camera_bounds, combine, contact_clearance, load_repetition, rotate, skin_point, vertices_by_joint,
)
from verify_quad_set import mesh_data
from verify_side_lunge import difference, dot


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/single-arm-band-row.glb"
MOTION_ID = "single-arm-band-row"
DURATION = 12.0
CAMERAS = {"front": "Front · standing", "side": "Side · right and elevated", "extra": "Side · left and elevated"}
HANDLE = "Band handle"


def camera_independent_digests(asset):
    """Hash the unchanged scene and all raw geometry and animation data."""
    scene = dict(asset.model)
    # Keep camera bindings, hierarchy, and depth clipping. Only the name,
    # pose and square framing are allowed to change in this correction.
    scene["nodes"] = [{key: value for key, value in node.items() if key not in {"name", "translation", "rotation"}}
                      if "camera" in node else node for node in asset.model["nodes"]]
    scene["cameras"] = [{**{key: value for key, value in camera.items() if key != "name"},
                         "orthographic": {key: value for key, value in camera["orthographic"].items()
                                          if key not in {"xmag", "ymag"}}}
                        for camera in asset.model["cameras"]]
    packed = json.dumps(scene, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return {"nonCameraSceneSha256": sha256(packed).hexdigest(), "geometryAndAnimationSha256": sha256(asset.binary).hexdigest()}


def elbow_visibility(clip, phases, views, anchor, faces):
    """Count posed skin witnesses around the working elbow through its pull."""
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    anchor_points = [combine(start[anchor.index][0], rotate(start[anchor.index][1], point)) for point in anchor.positions]
    result = {}
    for limb, key in (("R", "side"), ("L", "extra")):
        body_joints = {ids[f"{part}.{limb}"] for part in ("Upper arm", "Forearm")}
        skin = [index for index, bind in enumerate(clip.skin) if any(joint in body_joints for joint, _, _ in bind)]
        center, axes = views[key]

        def project(point):
            return tuple(dot(axis, difference(point, center)) for axis in axes)

        projected_anchor = [project(point) for point in anchor_points]
        anchor_triangles = [tuple(projected_anchor[index] for index in face) for face in anchor.faces]
        side = "right" if limb == "R" else "left"
        pull, stop, release = (phases[f"{name}_{side}"]["start"] for name in ("pull", "stop", "return"))
        timeline = {"midPull": (pull + stop) / 2, "earlyHold": stop + .05, "lateHold": release - .07}
        result[limb] = {}
        for label, seconds in timeline.items():
            pose = asset.sample(clip.tracks, seconds)
            elbow = pose[ids[f"Forearm.{limb}"]][0]
            points = [skin_point(bind, pose) for bind in clip.skin]
            projected = [project(point) for point in points]
            triangles = [tuple(projected[index] for index in face) for face in faces]
            candidates = [index for index in skin if dist(points[index], elbow) < .068]
            witnesses = sorted(candidates, key=lambda index: projected[index][2], reverse=True)[:22]
            assert len(witnesses) == 22, (limb, label, "Show actual skin near the working elbow")
            anchor_visible = [visible_depth(projected[index], anchor_triangles) for index in witnesses]
            visible = sum(clear and visible_depth(projected[index], triangles) for index, clear in zip(witnesses, anchor_visible, strict=True))
            blocked_by_anchor = len(witnesses) - sum(anchor_visible)
            assert not blocked_by_anchor, (limb, label, "The modeled anchor cannot obscure the working elbow", blocked_by_anchor)
            result[limb][label] = {"visible": visible, "anchorObstructed": blocked_by_anchor}
    return result


def verify_cameras(clip, phases, blended, anchor):
    asset, ids, start = clip.asset, clip.indexes, clip.poses[0]
    assert {node["name"] for node in asset.model["nodes"] if "camera" in node} == set(CAMERAS.values())
    framed = clip.vertices + [(anchor.index, point) for point in anchor.positions]
    bounds = camera_bounds(asset, clip.tracks, framed, ids, CAMERAS, duration=DURATION, weighted=blended)
    margins, views, directions = {}, {}, {}
    body = [ids[name] for name in ("Head", "Pelvis", HANDLE, *(f"{name}.{side}" for side in "RL"
                                                             for name in ("Palm", "Forearm", "Toe contact")))]
    anchor_points = [combine(start[anchor.index][0], rotate(start[anchor.index][1], point)) for point in anchor.positions]
    for key, name in CAMERAS.items():
        index = ids[name]
        node = asset.model["nodes"][index]
        view = asset.model["cameras"][node["camera"]]["orthographic"]
        assert abs(view["xmag"] - view["ymag"]) < .00004 and not any(target == index for target, _ in clip.tracks)
        center, rotation = start[index]
        axes = tuple(rotate(rotation, basis) for basis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
        back = directions[key] = axes[-1]
        views[key] = center, axes
        for pose in clip.poses[::3]:
            anchors = [pose[joint][0] for joint in body] + anchor_points
            assert all(view["znear"] < dot(back, difference(center, point)) < view["zfar"] for point in anchors)
        left, bottom, right, top = (bounds[key][edge] for edge in ("left", "bottom", "right", "top"))
        margin = min(view["xmag"] + min(left, -right), view["ymag"] + min(bottom, -top))
        assert margin > .018, (key, "Keep the whole avatar, band, and anchor inside the actual square projection", margin)
        margins[key] = round(1000 * margin, 3)
    front, right, left = (directions[key] for key in ("front", "side", "extra"))
    assert abs(front[0]) < .001 and front[2] < -.97 and .21 < front[1] < .24, "Keep the raised frontal view centered"
    assert right[0] > .995 and .06 < right[1] < .10, "Keep the existing elevated right profile"
    assert dist(left, (-right[0], right[1], right[2])) < .001, "Add the mirrored left profile"
    visibility = elbow_visibility(clip, phases, views, anchor, mesh_faces(clip))
    for side, stages in visibility.items():
        assert min(count["visible"] for count in stages.values()) >= 12, (
            side, "The corresponding Side view clearly shows the working elbow through the pull and hold", stages)
    return bounds, margins, visibility


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, joint_count=19, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip)
    metadata = next(node["extras"] for node in clip.asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["form_review"] == "Source-referenced original form illustration"
    phases = metadata["coach"]
    expected_order = ("setup_right", "pull_right", "stop_right", "return_right", "switch_left",
                      "setup_left", "pull_left", "stop_left", "return_left", "switch_right")
    assert tuple(sorted(phases, key=lambda phase: phases[phase]["start"])) == expected_order
    assert all(phase["cue"].strip() for phase in phases.values())

    indexes = clip.indexes
    vertices = vertices_by_joint(clip.vertices)
    start = clip.poses[0]
    anchor = indexes["Fixed band anchor"]
    mesh_index = clip.asset.model["nodes"][anchor]["mesh"]
    primitive = clip.asset.model["meshes"][mesh_index]["primitives"][0]
    anchor_vertices = clip.asset.accessor(primitive["attributes"]["POSITION"])
    bracket = [point for point in anchor_vertices if 1.024 < point[1] < 1.068]
    assert min(y for _, y, _ in anchor_vertices) == 0
    bracket_front = max(point[2] for point in bracket)
    bracket_bounds = [(min(axis), max(axis)) for axis in zip(*bracket)]
    mount_ring, band_ring = band_rings(clip, HANDLE)
    mount, band_end = midpoint(tuple(mount_ring)), midpoint(tuple(band_ring))
    assert dist(band_end, (0, .020, 0)) < 1e-5, "Band surface must join the physical handle"
    handle_mesh = rigid_triangles(clip, indexes[HANDLE], band_ring)
    hand_meshes = {side: rigid_triangles(clip, indexes[f"Palm.{side}"]) for side in "RL"}
    crossbar_hits = segment_hits((-.090, 0, 0), (.090, 0, 0), handle_mesh)
    handle_half_width = (max(crossbar_hits) - min(crossbar_hits)) * .090
    assert handle_half_width > .041, "The grip must span the handover"

    body = {indexes[name] for name in ("Pelvis", "Spine", "Neck", "Head")}
    arms = {side: {indexes[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm")} for side in "RL"}
    stable = set(clip.joints) - arms["R"] - arms["L"] - {indexes[HANDLE]}
    soles = {indexes[name]: [min(vertices[indexes[name]], key=lambda p: dist(p, point)) for point in SOLE_POINTS]
             for name in SHOES}
    for foot in soles.values():
        assert all(dist(mesh, expected) < 1e-5 for mesh, expected in zip(foot, SOLE_POINTS)), "Require actual heel and forefoot vertices"
    assert all(min(sole_patch_areas(clip, start, indexes[name])) > .0005 for name in SHOES)

    half = round(DURATION * 30)
    handed_pose = {"R": start, "L": clip.poses[half // 2]}
    series = {"R": {}, "L": {}}
    anchor_drift, grip_gap, inactive_drift = 0, 0, 0
    foot_clearance, torso_drift, transfer_gap = 0, 0, 0
    switch_crossings = {"R": 0, "L": 0}
    previous_handle = None
    strap_exit, working_contact, transfer_contact, shared_contact = [], [], [], []
    front_pose = start[indexes[CAMERAS["front"]]]
    bracket_top_in_view = max(local_point(*front_pose, point)[1] for point in bracket)
    handover_view_gaps = []

    for frame in range(2 * half + 1):
        pose = clip.asset.sample(clip.tracks, frame / 60)
        local = frame % half
        lead = "R" if frame < half or frame == 2 * half else "L"
        inactive = "L" if lead == "R" else "R"

        def world(name, point=(0, 0, 0)):
            position, rotation = pose[indexes[name]]
            return combine(position, rotate(rotation, point))

        assert pose[anchor] == start[anchor], "Anchor must remain fixed"
        for joint in stable:
            p, q = pose[joint]
            position, rotation = start[joint]
            drift = dist(p, position)
            assert drift < .001 and abs(sum(a * b for a, b in zip(q, rotation))) > .99999
            if joint in body:
                torso_drift = max(torso_drift, drift)
        for name in ("Pelvis", "Spine"):
            across = rotate(pose[indexes[name]][1], (1, 0, 0))
            assert across[0] > .99999, "Chest and hips should stay square"
        for joint, points in soles.items():
            origin, rotation = pose[joint]
            foot_clearance = max(foot_clearance, *(abs(combine(origin, rotate(rotation, local))[1]) for local in points))

        band_mount, band_grip, handle = world("Pelvis", mount), world(HANDLE, band_end), world(HANDLE)
        anchor_in_handle = local_point(*pose[indexes[HANDLE]], band_mount)
        exit_hit = min(segment_hits(band_end, anchor_in_handle, handle_mesh), default=float("inf"))
        strap_exit.append(dist(band_mount, band_grip) * exit_hit)
        assert bracket_bounds[0][0] <= band_mount[0] <= bracket_bounds[0][1]
        assert bracket_bounds[1][0] <= band_mount[1] <= bracket_bounds[1][1]
        anchor_drift = max(anchor_drift, abs(band_mount[2] - bracket_front))
        arm_grips = {side: world(f"Palm.{side}", (0, .063, 0)) for side in "RL"}
        crossbar = (world(HANDLE, (-.090, 0, 0)), world(HANDLE, (.090, 0, 0)))
        contact = {}
        for side, mesh in hand_meshes.items():
            start_ray, end_ray = (local_point(*pose[indexes[f"Palm.{side}"]], point) for point in crossbar)
            intersections = segment_hits(start_ray, end_ray, mesh)
            if not intersections:
                contact[side] = 0
                continue
            entered = max(.090 - handle_half_width, min(intersections) * .180)
            exited = min(.090 + handle_half_width, max(intersections) * .180)
            contact[side] = max(0, exited - entered)
        metrics = {}
        for side in "RL":
            shoulder, elbow, wrist = [world(f"{name}.{side}") for name in ("Upper arm", "Forearm", "Palm")]
            assert abs(dist(shoulder, elbow) - .309) < .001 and abs(dist(elbow, wrist) - .27) < .001
            assert abs(shoulder[1] - world(f"Upper arm.{inactive}")[1]) < .001, "Keep shoulders level"
            body_forward = rotate(pose[indexes["Spine"]][1], (0, 0, -1))
            offsets = sum((a - b) * direction for a, b, direction in zip(elbow, shoulder, body_forward, strict=True))
            metrics[side] = (shoulder, elbow, wrist, offsets, angle_between(shoulder, elbow, wrist))

        if previous_handle is not None:
            assert dist(handle, previous_handle) < .037, "Handle must move continuously through the loop"
            if local >= 220 and handle[0] * previous_handle[0] < 0:
                switch_crossings[lead] += 1
        previous_handle = handle
        if local <= 219:
            grip_gap = max(grip_gap, dist(handle, arm_grips[lead]))
            working_contact.append(contact[lead])
            assert contact[inactive] == 0, "The inactive hand must stay away from the handle"
            for joint in arms[inactive]:
                p, q = pose[joint]
                position, rotation = handed_pose[lead][joint]
                inactive_drift = max(inactive_drift, dist(p, position))
                assert abs(sum(a * b for a, b in zip(q, rotation))) > .99999, "The resting arm stays still"
            shoulder, elbow, wrist, offset, bend = metrics[lead]
            assert abs(elbow[0] - shoulder[0]) < .02 and offset > -.001
            assert abs(wrist[1] - band_mount[1]) < .028
            series[lead][local] = (dist(band_mount, band_grip), offset, bend)
        else:
            closest = min(dist(handle, grip) for grip in arm_grips.values())
            transfer_gap = max(transfer_gap, closest)
            transfer_contact.append(max(contact.values()))
            if abs(handle[0]) < .020:
                assert max(abs(arm_grips[side][1] - handle[1]) for side in "RL") < .002
                assert max(abs(arm_grips[side][2] - handle[2]) for side in "RL") < .002
                shared_contact.append(min(contact.values()))
                handover_view_gaps.append(local_point(*front_pose, handle)[1] - bracket_top_in_view)

    assert max(foot_clearance, torso_drift, anchor_drift, grip_gap, inactive_drift) < .001
    assert transfer_gap < .037 and all(count == 1 for count in switch_crossings.values())
    assert .001 < min(strap_exit) <= max(strap_exit) < .010, "The strap must emerge from the actual handle mesh"
    assert min(working_contact) > .027 and min(transfer_contact) > .022 and min(shared_contact) > .010, (
        "Require an unbroken hold and both hands on the handle during the pass"
    )
    assert min(handover_view_gaps) > .055, "The front projection must keep the anchor below the handover"
    spans, elbows, bends = {}, {}, {}
    for side, frames in series.items():
        setup, stop = frames[0], frames[120]
        spans[side] = round(1000 * (stop[0] - setup[0]), 3)
        elbows[side] = round(1000 * stop[1], 3)
        bends[side] = [round(setup[2], 2), round(stop[2], 2)]
        assert 145 < spans[side] < 235 and setup[0] > .33
        assert abs(elbows[side]) < 7 and 90 < stop[2] < 103 and setup[2] - stop[2] > 28
        assert all(frames[i][0] <= frames[i + 1][0] + 1e-5 for i in range(114))
        assert max(frames[i][0] for i in range(114, 139)) - min(frames[i][0] for i in range(114, 139)) < 1e-5
        assert all(frames[i][0] >= frames[i + 1][0] - 1e-5 for i in range(138, 216))
    assert abs(spans["R"] - spans["L"]) < .1 and bends["R"] == bends["L"]
    contact_clearance(clip, SHOES)

    bounds, margins, visibility = verify_cameras(clip, phases, blended, mesh_data(clip, "Fixed band anchor"))
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {
        "bytes": clip.asset.bytes,
        "sha256": clip.asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "contactSamples": 2 * half + 1,
        "bandSpanIncreaseMm": spans,
        "elbowForwardOffsetAtStopMm": elbows,
        "setupAndStopElbowAngleDegrees": bends,
        "bandAnchorGapMm": round(1000 * anchor_drift, 3),
        "workingGripGapMm": round(1000 * grip_gap, 3),
        "inactiveArmDriftMm": round(1000 * inactive_drift, 3),
        "footFloorClearanceMm": round(1000 * foot_clearance, 3),
        "torsoMaximumDriftMm": round(1000 * torso_drift, 3),
        "handTransfers": sum(switch_crossings.values()),
        "bandExitFromHandleMm": [round(x * 1000, 3) for x in (min(strap_exit), max(strap_exit))],
        "minimumWorkingHandleContactMm": round(1000 * min(working_contact), 3),
        "minimumTransferHandleContactMm": round(1000 * min(transfer_contact), 3),
        "minimumSharedHandleContactMm": round(1000 * min(shared_contact), 3),
        "minimumHandoverViewClearanceMm": round(1000 * min(handover_view_gaps), 3),
        "cameraMarginMm": margins,
        "workingElbowVisibility": visibility,
        **camera_independent_digests(clip.asset),
        **skin_metrics,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
