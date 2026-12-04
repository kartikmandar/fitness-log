#!/usr/bin/env python3
"""Verify the floor pike push-up's planted limb, stacked arm, and view geometry.

Technique references:
https://nick-e.com/pikepushup/#movement
https://www.mpcalisthenics.com/tutorial/pike-push-ups
Segment estimates: de Leva, J Biomech 29 (1996) 1223–1230, Table 4,
https://doi.org/10.1016/0021-9290(95)00178-6
"""

import argparse
import gzip
import json
from itertools import pairwise
from math import atan2, degrees, dist, hypot
from pathlib import Path

from verify_band_row import midpoint
from verify_dumbbell_bench_press import world
from verify_dumbbell_floor_press import support_faces
from verify_dumbbell_goblet_squat import clip_polygon, support_area
from verify_high_bar_back_squat import visible_depth
from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, load_repetition, rotate, skin_point
from verify_quad_set import mesh_data
from verify_reverse_crunch import mm
from verify_side_lunge import difference, dot, scaled_range
from verify_single_leg_romanian_deadlift import lerp, support_margin, support_outline


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/pike-push-up.glb"
MOTION_ID = "oedb-454"
DURATION = 5.2
SAMPLE_RATE = 60
SIDES = ("R", "L")
CAMERAS = {"front": "Front · head end and raised", "side": "Side · right and raised", "extra": "Three-quarter · right"}
PHASES = {"setup": 0, "lower": .45, "bottom": 2.10, "press": 2.65, "reset": 4.70}


def support_areas(clip, faces, fixed, supports, region):
    areas, planted_points, centroids = {}, {}, {}
    for label, joint in supports.items():
        vertices = {index for index in fixed if clip.skin[index][0][0] == joint}
        patch = support_faces(faces, vertices)
        triangles = []
        for face in patch:
            if not fixed.keys() >= set(face):
                continue
            polygon = clip_polygon([fixed[index] for index in face], region)
            if polygon:
                triangles.extend((polygon[0], a, b) for a, b in pairwise(polygon[1:]))
        weighted = [(support_area(triangle), midpoint(triangle)) for triangle in triangles]
        areas[label] = sum(area for area, _ in weighted)
        assert areas[label] > 0, (label, "Require a rendered contact patch on the mat")
        centroids[label] = tuple(sum(area * point[i] for area, point in weighted) / areas[label] for i in range(3))
        planted_points[label] = [point for triangle in triangles for point in triangle]
    assert min(areas[name] for name in ("palm.R", "palm.L")) > .003
    assert min(areas[name] for name in ("forefoot.R", "forefoot.L")) > .0015
    return areas, planted_points, centroids


def verify_forearm_stack(poses, arms, phases):
    results = {}
    first, end = phases["bottom"], phases["press"]
    for side, limb in arms.items():
        origins = [tuple(world(pose, joint) for joint in limb) for pose in poses]
        inclination, opening = [], []
        elbow_drift, horizontal, frontal = [], [], []
        for sample, (shoulder, elbow, wrist) in enumerate(origins):
            forearm = difference(elbow, wrist)
            tilt = degrees(atan2(hypot(forearm[0], forearm[2]), forearm[1]))
            assert forearm[1] > .25 and tilt < 13, (
                side, "The elbow remains vertically stacked over its planted wrist", sample / SAMPLE_RATE, round(tilt, 3))
            assert abs(dist(shoulder, elbow) - .309) < .003 and abs(dist(elbow, wrist) - .270) < .003
            inclination.append(tilt)
            opening.append(angle_between(shoulder, elbow, wrist))
            horizontal.append(hypot(forearm[0], forearm[2]))
            frontal.append(abs(forearm[0]))
            elbow_drift.append(dist(elbow, origins[0][1]))
        assert max(horizontal) < .058 and max(frontal) < .025 and max(elbow_drift) < .038, (
            side, "The upper arm rotates around a nearly stationary elbow above the hand")
        assert 169 < opening[0] <= 180 and 169 < opening[-1] <= 180
        assert all(86 < angle < 106 for angle in opening[first:end + 1]), (side, "Use a near-right-angle controlled bottom")
        assert all(b <= a + .38 for a, b in pairwise(opening[:first + 1])) and all(
            b >= a - .38 for a, b in pairwise(opening[end:])), (side, "Lower and extend smoothly without reversing")
        results[side] = {"forearmInclinationDegrees": scaled_range(inclination),
                         "bottomElbowOpeningDegrees": round(opening[first], 3),
                         "topElbowOpeningDegrees": round(opening[0], 3),
                         "maximumElbowWristFrontalOffsetMm": mm(max(frontal)),
                         "maximumElbowTravelMm": mm(max(elbow_drift))}
    for pose in poses:
        right, left = ([world(pose, joint) for joint in arms[side]] for side in SIDES)
        assert all(dist(a, (-b[0], b[1], b[2])) < .0022 for a, b in zip(right, left, strict=True)), "Both arms mirror"
    return results


def ground_balance(clip, poses, phases, arms, legs, support):
    """Approximate projected mass over actual contacts at settled frames."""
    ids = clip.indexes
    hull = support_outline([(x, z) for group in support.values() for x, _, z in group])
    margins = {}
    for label in ("setup", "bottom", "press", "reset"):
        pose = poses[phases[label]]
        pelvis, neck = (world(pose, ids[name]) for name in ("Pelvis", "Neck"))
        parts = [(.4346, lerp(neck, pelvis, .5138)), (.0694, world(pose, ids["Head"], (0, .076, 0)))]
        for side in SIDES:
            shoulder, elbow, wrist = (world(pose, index) for index in arms[side])
            hip, knee, ankle, toe = (world(pose, index) for index in legs[side])
            parts.extend(((.0271, lerp(shoulder, elbow, .5772)), (.0162, lerp(elbow, wrist, .4574)),
                          (.0061, world(pose, arms[side][-1], (0, .077, 0))), (.1416, lerp(hip, knee, .4095)),
                          (.0433, lerp(knee, ankle, .4459)), (.0137, lerp(ankle, toe, .52))))
        total = sum(weight for weight, _ in parts)
        center = tuple(sum(weight * point[axis] for weight, point in parts) / total for axis in (0, 2))
        margin = support_margin(hull, center)
        assert margin > -.025, (label, "The static avatar estimate stays over the support envelope", mm(margin))
        margins[label] = mm(margin)
    return margins


def ground_triangle(crown, support_centers):
    a, b = (support_centers[f"palm.{side}"] for side in SIDES)
    front, back = (midpoint([support_centers[f"{part}.{side}"] for side in SIDES]) for part in ("palm", "forefoot"))
    palm_width = hypot(a[0] - b[0], a[2] - b[2])
    palm_axis = ((a[0] - b[0]) / palm_width, 0, (a[2] - b[2]) / palm_width)
    ahead = difference(front, back)
    forward = (ahead[0], 0, ahead[2])
    lateral_component = dot(forward, palm_axis)
    forward = tuple(value - lateral_component * axis for value, axis in zip(forward, palm_axis, strict=True))
    length = hypot(*forward)
    direction = tuple(value / length for value in forward)
    delta = difference(crown, front)
    advance, lateral = dot(delta, direction), dot(delta, palm_axis)
    assert .23 < advance < .52 and abs(lateral) < .023 and .59 < advance / palm_width < 1.24, (
        "The crown moves well beyond and between the two planted hands without touching", mm(advance), mm(lateral))
    return {"crownAdvancePastHandsMm": mm(advance), "crownLateralOffsetMm": mm(lateral),
            "palmPatchSpacingMm": mm(palm_width), "headHandTriangleAreaMm2": round(.5 * palm_width * advance * 1e6, 1)}


def verify_body_path(clip, poses, phases, arms, legs, fixed, support_centers):
    ids = clip.indexes
    head = ids["Head"]
    head_vertices = {index: bind[0][1] for index, bind in enumerate(clip.skin) if bind[0][0] == head}
    crown_end = max(point[1] for point in head_vertices.values())
    crown = [index for index, point in head_vertices.items() if point[1] > crown_end - .016]
    assert len(crown) >= 8, "Use the actual crown geometry"
    moving = {index: bind for index, bind in enumerate(clip.skin) if index not in fixed}
    lowest = min(point[1] for point in fixed.values())
    head_heights, shoulders, hips, hip_angles = [], [], [], []
    for frame, pose in enumerate(poses):
        points = {index: skin_point(bind, pose) for index, bind in moving.items()}
        lowest = min(lowest, min(point[1] for point in points.values()))
        head_heights.append(min(points[index][1] for index in head_vertices))
        hip_center = world(pose, ids["Pelvis"])
        shoulder_center = midpoint([world(pose, limb[0]) for limb in arms.values()])
        knee_center = midpoint([world(pose, limb[1]) for limb in legs.values()])
        hips.append(hip_center)
        shoulders.append(shoulder_center)
        hip_angles.append(angle_between(shoulder_center, hip_center, knee_center))
        assert hip_center[1] - shoulder_center[1] > .26 and hip_center[1] > .742, (
            "Keep the hips raised during the whole pike", frame / SAMPLE_RATE, mm(hip_center[1] - shoulder_center[1]))
        assert abs(hip_center[0]) < .003
        head_axis, spine_axis = (rotate(pose[joint][1], (0, 1, 0)) for joint in (head, ids["Spine"]))
        assert angle_between(head_axis, (0, 0, 0), spine_axis) < 10, "Head follows the spine without craning"
        for side in SIDES:
            hip, knee, ankle = [world(pose, joint) for joint in legs[side][:3]]
            assert angle_between(hip, knee, ankle) > 168, "Legs remain long"
            assert abs(dist(hip, knee) - .395) < .003 and abs(dist(knee, ankle) - .365) < .003
    first, last = phases["bottom"], phases["press"]
    assert lowest >= -.00002, f"The skinned surface penetrates the floor: {lowest * 1000:.3f} mm"
    assert .032 < min(head_heights) < .061 and head_heights[0] - head_heights[first] > .28
    assert max(head_heights[first:last + 1]) - min(head_heights[first:last + 1]) < .00025, "Hold the clearance at the bottom"
    assert all(b <= a + .00015 for a, b in pairwise(head_heights[:first + 1])), "Head travels down during the descent"
    assert all(b >= a - .00015 for a, b in pairwise(head_heights[last:])), "Head travels up during the press"
    assert .309 < shoulders[0][2] - shoulders[first][2] < .445 and dist(shoulders[0], shoulders[-1]) < .00005
    assert .35 < hips[0][2] - hips[first][2] < .55 and hips[first][1] - shoulders[first][1] > .36
    assert 41 < hip_angles[0] < 60 and max(hip_angles) < 77, "Preserve the visible inverted V at the top and during the dip"
    bottom = poses[first]
    low_crown = min((skin_point(clip.skin[index], bottom) for index in crown), key=lambda point: point[1])
    return crown, {"minimumHeadClearanceMm": mm(min(head_heights)), "shoulderAdvanceMm": mm(shoulders[0][2] - shoulders[first][2]),
                   "minimumFloorClearanceMm": round(1000 * lowest, 4), "minimumHipHeightMm": mm(min(point[1] for point in hips)),
                   "bottomHipAboveShoulderMm": mm(hips[first][1] - shoulders[first][1]), "hipAdvanceMm": mm(hips[0][2] - hips[first][2]),
                   **ground_triangle(low_crown, support_centers)}



def visible_landmarks(clip, poses, phases, faces, arms, crown, views):
    phases = {"midLower": (phases["lower"] + phases["bottom"]) // 2, "bottom": phases["bottom"],
              "midPress": (phases["press"] + phases["reset"]) // 2}
    counts, gaps = {}, {}
    for key in CAMERAS:
        center, axes = views[key]
        targets = {f"wrist.{side}": arms[side][-1] for side in (("R",) if key == "side" else SIDES)}
        targets["elbow.R"] = arms["R"][1]
        phases_seen = {}
        for label, frame in phases.items():
            pose = poses[frame]
            points = [skin_point(bind, pose) for bind in clip.skin]

            def project(point):
                return tuple(dot(axis, difference(point, center)) for axis in axes)

            projected = [project(point) for point in points]
            triangles = [tuple(projected[index] for index in face) for face in faces]
            groups = {"crown": crown}
            for target, joint in targets.items():
                root = world(pose, joint)
                groups[target] = [index for index, bind in enumerate(clip.skin) if any(bone == joint for bone, _, _ in bind)
                                  and dist(points[index], root) < .068]

            results = {}
            for target, region in groups.items():
                # Cast rays toward actual camera-facing skin, not the
                # interior elbow and wrist bone positions.
                near_side = sorted(region, key=lambda index: projected[index][2], reverse=True)[:22]
                visible = sum(visible_depth(projected[index], triangles) for index in near_side)
                assert visible >= (3 if key == "side" else 4), (key, label, target, visible)
                results[target] = visible
            phases_seen[label] = results
            if label == "bottom":
                low = min((points[index] for index in crown), key=lambda point: point[1])
                a, b = project(low), project((low[0], 0, low[2]))
                gap = hypot(a[0] - b[0], a[1] - b[1])
                assert gap > .025, (key, "Keep a visible separation between the crown and mat", mm(gap))
                gaps[key] = mm(gap)
        counts[key] = phases_seen
    return counts, gaps


def verify_cameras(clip, poses, phases, faces, blended, mat, arms, crown):
    asset, ids = clip.asset, clip.indexes
    measured = {node["name"] for node in asset.model["nodes"] if "camera" in node}
    assert measured == set(CAMERAS.values()), "Use all three authored viewpoints"
    bounds = camera_bounds(asset, clip.tracks, clip.vertices + [(mat.index, point) for point in mat.positions],
                           ids, CAMERAS, duration=DURATION, weighted=blended)
    margin, views, axes = {}, {}, {}
    body = [ids[name] for name in ("Pelvis", "Neck", "Head", *(f"{name}.{side}" for side in SIDES
                                                            for name in ("Palm", "Forearm", "Toe contact")))]
    for key, name in CAMERAS.items():
        joint = ids[name]
        node = asset.model["nodes"][joint]
        view = asset.model["cameras"][node["camera"]]["orthographic"]
        assert abs(view["xmag"] - view["ymag"]) < .00004 and not any(target == joint for target, _ in clip.tracks)
        center, rotation = poses[0][joint]
        frame = tuple(rotate(rotation, axis) for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
        back = axes[key] = frame[-1]
        views[key] = center, frame
        for pose in poses[::3]:
            anchors = [world(pose, index) for index in body] + [world(pose, mat.index, point) for point in mat.positions]
            assert all(view["znear"] < dot(back, difference(center, point)) < view["zfar"] for point in anchors)
        left, bottom, right, top = (bounds[key][edge] for edge in ("left", "bottom", "right", "top"))
        visible_margin = min(view["xmag"] + min(left, -right), view["ymag"] + min(bottom, -top))
        assert visible_margin > .018, (key, "Keep the whole avatar and mat in the real square projection", mm(visible_margin))
        margin[key] = mm(visible_margin)
    front, side, extra = (axes[key] for key in ("front", "side", "extra"))
    assert front[2] < -.89 and abs(front[0]) < .06 and front[1] > .25
    assert side[0] > .95 and abs(side[2]) < .09
    assert extra[0] > .45 and extra[2] < -.39 and .54 < extra[1] < .81
    visible, gap = visible_landmarks(clip, poses, phases, faces, arms, crown, views)
    return bounds, margin, visible, gap


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True)
    asset, ids = clip.asset, clip.indexes
    poses = [asset.sample(clip.tracks, frame / SAMPLE_RATE) for frame in range(round(SAMPLE_RATE * DURATION) + 1)]
    start = poses[0]
    info = next(node["extras"] for node in asset.model["nodes"] if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert info["form_review"] == "Source-referenced original form illustration"
    assert {name: phase["start"] for name, phase in info["coach"].items()} == PHASES
    assert all(phase["cue"].strip() for phase in info["coach"].values())
    phases = {name: round(time * SAMPLE_RATE) for name, time in PHASES.items()}
    arms = {side: [ids[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm")] for side in SIDES}
    legs = {side: [ids[f"{name}.{side}"] for name in ("Thigh", "Shin", "Shoe", "Toe contact")] for side in SIDES}
    forearms = verify_forearm_stack(poses, arms, phases)
    mat = mesh_data(clip, "Exercise mat")
    mat_points = [world(start, mat.index, point) for point in mat.positions]
    assert max(point[1] for point in mat_points) == 0
    assert all(pose[mat.index] == start[mat.index] for pose in poses)
    region = (((0, 1, 0), .001), ((1, 0, 0), max(p[0] for p in mat_points)),
              ((-1, 0, 0), -min(p[0] for p in mat_points)), ((0, 0, 1), max(p[2] for p in mat_points)),
              ((0, 0, -1), -min(p[2] for p in mat_points)))
    supports = {f"{name}.{side}": ids[f"{joint}.{side}"] for side in SIDES
                for name, joint in (("palm", "Palm"), ("forefoot", "Toe contact"))}
    shoes = {ids[f"Shoe.{side}"] for side in SIDES}
    stable = shoes | set(supports.values())
    fixed = {index: skin_point(bind, start) for index, bind in enumerate(clip.skin)
             if all(joint in stable for joint, _, _ in bind)}
    for pose in poses:
        assert all(dist(pose[joint][0], start[joint][0]) < .00002 and
                   abs(sum(a * b for a, b in zip(pose[joint][1], start[joint][1], strict=True))) > .99999
                   for joint in stable), "Both hands and both feet stay fixed"
    faces = mesh_faces(clip)
    areas, contacts, centroids = support_areas(clip, faces, fixed, supports, region)
    heels = [point[1] for index, point in fixed.items()
             if any(joint in shoes and local[1] < -.025 for joint, local, _ in clip.skin[index])]
    assert min(heels) > .070, "Keep the actual heels elevated"
    assert all(len(clip.skin[index]) == 1 for index in fixed)
    crown, report = verify_body_path(clip, poses, phases, arms, legs, fixed, centroids)
    balance = ground_balance(clip, poses, phases, arms, legs, contacts)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    bounds, margins, clarity, projected_gap = verify_cameras(clip, poses, phases, faces, blended, mat, arms, crown)
    size = len(gzip.compress(path.read_bytes(), compresslevel=6, mtime=0))
    assert size < 150 * 1024, ("The clip must fit the serving budget", size)
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")
    return {"bytes": asset.bytes, "gzipBytes": size, "sha256": asset.digest, "contactSamples": len(poses),
            "cameraBounds": bounds, "cameraMarginMm": margins, "visibleSkinProbes": clarity, "projectedHeadMatGapMm": projected_gap,
            "forearmStack": forearms, "staticSupportMarginMm": balance, **report,
            "supportPatchAreasMm2": {name: round(1e6 * area, 1) for name, area in areas.items()}, **skin_metrics}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))
