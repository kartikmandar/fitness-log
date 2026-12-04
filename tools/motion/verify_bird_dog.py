#!/usr/bin/env python3
"""Verify the alternating bird dog's support, reach, alignment and views.

Technique references:
https://www.nasm.org/resource-center/exercise-library/bird-dog
https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/1572.yaml
"""

import argparse
import gzip
import json
from math import dist
from pathlib import Path

from verify_forearm_plank import knee_contact_geometry, supporting_vertices
from verify_high_bar_back_squat import visible_depth
from verify_hinge import verify_hinge_skin
from verify_pull_up import mesh_faces
from verify_pushup import angle_between, camera_bounds, combine, load_repetition, rotate, rotation_rows, skin_point, vertices_by_joint
from verify_quad_set import mesh_data
from verify_side_lunge import difference, dot
from verify_single_arm_row import camera_independent_digests


DEFAULT = Path(__file__).resolve().parents[2] / "app/animations/bird-dog.glb"
MOTION_ID = "oedb-1572"
DURATION = 8.0
CAMERAS = {"front": "Front · overhead", "side": "Side · right and elevated", "extra": "Three-quarter · right"}
TIMELINE = [
    "setup", "reach_right", "hold_right", "return_right", "switch",
    "reach_left", "hold_left", "return_left", "reset",
]


def contact_and_reach_regions(clip, pose, points, reaching_side):
    """Choose real surface patches near independently verified limb positions."""
    if reaching_side:
        opposite = "L" if reaching_side == "R" else "R"
        targets = {"plantedPalm": (f"Palm.{opposite}", .12, .038), "plantedKnee": (f"Shin.{reaching_side}", .10, .055),
                   "reachingHand": (f"Palm.{reaching_side}", .16, None), "reachingFoot": (f"Toe contact.{opposite}", .20, None)}
    else:
        targets = {f"palm.{side}": (f"Palm.{side}", .12, .038) for side in "RL"} | {
            f"knee.{side}": (f"Shin.{side}", .10, .055) for side in "RL"}
    regions = {}
    for label, (name, radius, ceiling) in targets.items():
        joint = clip.indexes[name]
        center = pose[joint][0]
        # Collapse duplicated vertices at color seams, so multiple copies
        # of one skin point cannot satisfy the camera visibility witness.
        unique = {tuple(round(value, 6) for value in points[index]): index
                  for index, bind in enumerate(clip.skin)
                  if any(bone == joint for bone, _, _ in bind) and dist(points[index], center) < radius
                  and (ceiling is None or points[index][1] <= ceiling)}
        assert len(unique) >= 22, (label, "Require a substantial rendered landmark region", len(unique))
        regions[label] = tuple(unique.values())
    return regions


def visibility_witnesses(clip, phases, views, mat):
    asset, ids, rest = clip.asset, clip.indexes, clip.poses[0]
    tests = [("setup", None, phases["setup"]["start"])]
    for side, label in (("R", "right"), ("L", "left")):
        hold, finish = (phases[f"{name}_{label}"]["start"] for name in ("hold", "return"))
        tests.extend((f"{label}.{stage}", side, time)
                     for stage, time in (("early", hold + .05), ("middle", (hold + finish) / 2), ("late", finish - .05)))
    faces = mesh_faces(clip)
    mpos, mrot = rest[mat.index]
    mat_points = [combine(mpos, rotate(mrot, point)) for point in mat.positions]
    counts = {key: {} for key in views}
    for stage, reaching, time in tests:
        pose = asset.sample(clip.tracks, time)
        points = [skin_point(bind, pose) for bind in clip.skin]
        regions = contact_and_reach_regions(clip, pose, points, reaching)
        for key, (center, basis) in views.items():
            def project(point):
                return tuple(dot(axis, difference(point, center)) for axis in basis)

            projected = [project(point) for point in points]
            mat_projected = [project(point) for point in mat_points]
            blockers = ([tuple(projected[index] for index in face) for face in faces]
                        + [tuple(mat_projected[index] for index in face) for face in mat.faces])
            counts[key][stage] = {}
            for label, selected in regions.items():
                nearest = sorted(selected, key=lambda index: projected[index][2], reverse=True)[:22]
                counts[key][stage][label] = sum(visible_depth(projected[index], blockers) for index in nearest)
            if key == "extra" and reaching is None:
                # The setup should show two palms and two knees as four
                # distinct supports, unlike a true side alignment view.
                for part in ("Palm", "Shin"):
                    a, b = [project(pose[ids[f"{part}.{side}"]][0]) for side in "RL"]
                    assert dist(a[:2], b[:2]) > .062, (part, "Separate the mirrored contacts in the oblique projection")
    return counts


def verify_views(clip, phases, blended, mat):
    asset, ids, rest = clip.asset, clip.indexes, clip.poses[0]
    cameras = {node["name"] for node in asset.model["nodes"] if "camera" in node}
    assert cameras == set(CAMERAS.values()), "Expose the real overhead, side and oblique views"
    vertices = clip.vertices + [(mat.index, point) for point in mat.positions]
    bounds = camera_bounds(asset, clip.tracks, vertices, ids, CAMERAS, duration=DURATION, weighted=blended)
    views, margins = {}, {}
    for key, name in CAMERAS.items():
        index = ids[name]
        center, rotation = rest[index]
        basis = tuple(rotate(rotation, axis) for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
        views[key] = center, basis
        node = asset.model["nodes"][index]
        view = asset.model["cameras"][node["camera"]]["orthographic"]
        assert abs(view["xmag"] - view["ymag"]) < .00004 and not any(target == index for target, _ in clip.tracks)
        for pose in clip.poses[::3]:
            points = [pose[ids[name]][0] for name in ("Head", "Pelvis", *(f"{part}.{side}" for side in "RL"
                                                                       for part in ("Palm", "Shin", "Toe contact")))]
            assert all(view["znear"] < dot(basis[2], difference(center, point)) < view["zfar"] for point in points)
        left, bottom, right, top = (bounds[key][edge] for edge in ("left", "bottom", "right", "top"))
        margin = min(view["xmag"] + min(left, -right), view["ymag"] + min(bottom, -top))
        assert margin > .018, (key, "Keep every avatar and mat point inside the actual orthographic projection", margin)
        margins[key] = round(1000 * margin, 3)
    front, side, extra = (views[key][1][2] for key in ("front", "side", "extra"))
    assert front[1] > .995 and side[0] > .93 and .12 < side[1] < .39 and abs(side[2]) < .045
    assert extra[0] > .52 and -.74 < extra[2] < -.25 and .17 < extra[1] < .68
    visible = visibility_witnesses(clip, phases, views, mat)
    for stage, groups in visible["extra"].items():
        assert min(groups.values()) >= 8, (stage, "The oblique view shows every contact and reaching limb", groups)
    for stage, groups in visible["front"].items():
        if stage != "setup":
            assert min(groups["reachingHand"], groups["reachingFoot"]) >= 12, (stage, "Overhead shows the two limbs reaching in opposition", groups)
    for stage, groups in visible["side"].items():
        if stage != "setup":
            assert min(groups.values()) >= 8, (stage, "Side shows the contacts and straight reach at each hold", groups)
    return bounds, margins, visible


def verify(path, bounds_output=None):
    clip = load_repetition(path, MOTION_ID, duration=DURATION, smooth_skin=True)
    blended, skin_metrics = verify_hinge_skin(clip, fabric_reference=None)
    asset, indexes = clip.asset, clip.indexes
    metadata = next(node["extras"] for node in asset.model["nodes"]
                    if node.get("extras", {}).get("motion_id") == MOTION_ID)
    assert metadata["exercise_id"] == MOTION_ID
    assert metadata["form_review"] == "Source-referenced original form illustration"
    assert metadata["form_reference"] == "https://www.nasm.org/resource-center/exercise-library/bird-dog"
    phases = metadata["coach"]
    assert all(phase["cue"].strip() for phase in phases.values())
    starts = {name: round(60 * phase["start"]) for name, phase in phases.items()}
    assert starts["setup"] == 0 and list(sorted(starts, key=starts.get)) == TIMELINE
    assert all(36 <= starts[f"return_{side}"] - starts[f"hold_{side}"] <= 60 for side in ("left", "right"))

    mat = indexes["Exercise mat"]
    primitive, = asset.model["meshes"][asset.model["nodes"][mat]["mesh"]]["primitives"]
    mat_vertices = asset.accessor(primitive["attributes"]["POSITION"])
    mat_x, mat_y, mat_z = zip(*mat_vertices)
    assert max(mat_y) == 0 and -.02 < min(mat_y) < -.01, "Expected the mat's contact surface at zero."

    vertices = vertices_by_joint(clip.vertices)
    rest = clip.poses[0]
    knee_meshes = {side: knee_contact_geometry(clip, side) for side in "RL"}
    knee_patches = {side: [bind for bind in mesh if abs(skin_point(bind, rest)[1]) < .001]
                    for side, mesh in knee_meshes.items()}
    palm_patches = {}
    for side in "RL":
        palm = indexes[f"Palm.{side}"]
        palm_patches[side] = supporting_vertices(clip, palm, vertices[palm])
        assert len(knee_patches[side]) >= 5 and len(palm_patches[side]) >= 12
        across = [point[0] for point in palm_patches[side]]
        assert max(across) - min(across) > .027, "Require the palm to rest across a visible width."
    wrists = []
    knees = []
    floor_clearance = 1.0
    highest_support = support_drift = trunk_drift = 0.0
    for frame in range(round(60 * DURATION) + 1):
        pose = asset.sample(clip.tracks, frame / 60)
        assert pose[mat] == rest[mat]
        active = {
            "R": starts["reach_right"] < frame < starts["switch"],
            "L": starts["reach_left"] < frame < starts["reset"],
        }
        assert not all(active.values())

        heights = {}
        for joint, points in vertices.items():
            origin, rotation = pose[joint]
            row = rotation_rows(rotation)[1]
            heights[joint] = origin[1] + min(sum(a * b for a, b in zip(row, point)) for point in points)
        floor_clearance = min(floor_clearance, *heights.values(), *(skin_point(bind, pose)[1] for bind in blended))
        assert floor_clearance > -.001, f"The avatar crosses the mat at frame {frame}."

        pelvis, spine, neck, head = (indexes[name] for name in ("Pelvis", "Spine", "Neck", "Head"))
        trunk_drift = max(trunk_drift, *(dist(pose[joint][0], rest[joint][0]) for joint in (pelvis, spine, neck, head)))
        assert angle_between(pose[pelvis][0], pose[neck][0], pose[head][0]) > 179.0
        for label in ("Upper arm", "Thigh"):
            right, left = (pose[indexes[f"{label}.{side}"]][0] for side in "RL")
            assert abs(right[1] - left[1]) < .001 and abs(right[2] - left[2]) < .001, (
                "The shoulder and hip pairs should remain level and square to the mat."
            )

        wrist_frame, knee_frame = {}, {}
        for side, opposite, side_name in (("R", "L", "right"), ("L", "R", "left")):
            arm = [indexes[f"{name}.{side}"] for name in ("Upper arm", "Forearm", "Palm")]
            leg = [indexes[f"{name}.{side}"] for name in ("Thigh", "Shin", "Shoe", "Toe contact")]
            shoulder, elbow, wrist = (pose[joint][0] for joint in arm)
            hip, knee, ankle, _ = (pose[joint][0] for joint in leg)
            lengths = (dist(shoulder, elbow), dist(elbow, wrist), dist(hip, knee), dist(knee, ankle))
            assert all(abs(actual - expected) < .001
                       for actual, expected in zip(lengths, (.309, .27, .395, .365)))

            support = ([] if active[side] else [arm[-1]]) + ([] if active[opposite] else leg[1:])
            for joint in support:
                # The supporting shin, foot and palm maintain both position and orientation.
                origin, rotation = pose[joint]
                start_origin, start_rotation = rest[joint]
                support_drift = max(support_drift, dist(origin, start_origin))
                assert abs(sum(a * b for a, b in zip(rotation, start_rotation))) > .99999
                assert min(mat_x) < origin[0] < max(mat_x) and min(mat_z) < origin[2] < max(mat_z)
            if not active[side]:
                highest_support = max(highest_support, heights[arm[-1]])
                assert dist(shoulder[::2], wrist[::2]) < .002, "Supporting hand should be below the shoulder."
                for point in palm_patches[side]:
                    bind = ((arm[-1], point, 1),)
                    assert dist(skin_point(bind, pose), skin_point(bind, rest)) < .001
            if not active[opposite]:
                for bind in knee_patches[side]:
                    contact = skin_point(bind, pose)
                    assert dist(contact, skin_point(bind, rest)) < .001
                    highest_support = max(highest_support, contact[1])
                highest_support = max(highest_support, heights[leg[-1]])
                assert dist(hip[::2], knee[::2]) < .002, "Supporting knee should be below the hip."

            wrist_frame[side] = rest[arm[-1]][0][2] - wrist[2]
            knee_frame[side] = knee[2] - rest[leg[1]][0][2]
            if starts[f"hold_{side_name}"] <= frame <= starts[f"return_{side_name}"]:
                assert wrist_frame[side] > .55 and abs(wrist[1] - shoulder[1]) < .018
                assert angle_between(shoulder, elbow, wrist) > 176
            other_name = "left" if side_name == "right" else "right"
            if starts[f"hold_{other_name}"] <= frame <= starts[f"return_{other_name}"]:
                assert knee_frame[side] > .38 and abs(hip[1] - ankle[1]) < .018
                assert angle_between(hip, knee, ankle) > 175
                assert min(skin_point(bind, pose)[1] for bind in knee_meshes[side]) > .34

        for side, opposite in (("R", "L"), ("L", "R")):
            assert abs(wrist_frame[side] / .579 - knee_frame[opposite] / .395) < .07, (
                "The reaching hand should travel with the opposite leg."
            )
        wrists.append(wrist_frame)
        knees.append(knee_frame)

    assert support_drift < .001 and highest_support < .003
    assert trunk_drift < .002, "The whole torso should remain steady."
    for arm, leg, side in (("R", "L", "right"), ("L", "R", "left")):
        reach, hold, lower = (starts[f"{name}_{side}"] for name in ("reach", "hold", "return"))
        reset = starts["switch" if side == "right" else "reset"]
        for values in ([frame[arm] for frame in wrists], [frame[leg] for frame in knees]):
            assert abs(values[reach]) < .001 and abs(values[reset]) < .001
            assert all(a <= b + .0002 for a, b in zip(values[reach:hold], values[reach + 1:hold + 1]))
            assert max(values[hold:lower + 1]) - min(values[hold:lower + 1]) < .001
            assert all(a >= b - .0002 for a, b in zip(values[lower:reset], values[lower + 1:reset + 1]))

    bounds, margins, witnesses = verify_views(clip, phases, blended, mesh_data(clip, "Exercise mat"))
    if bounds_output:
        bounds_output.write_text(json.dumps(bounds, indent=2) + "\n")

    compressed_bytes = len(gzip.compress(path.read_bytes(), compresslevel=9, mtime=0))
    assert compressed_bytes < 150 * 1024, "The compressed clip must fit the serving budget."
    return {
        "bytes": asset.bytes,
        "compressedBytes": compressed_bytes,
        "sha256": asset.digest,
        "animatedJoints": len(clip.joints),
        "triangleCount": clip.triangle_count,
        "animationSamples": len(clip.poses),
        "animationSeconds": DURATION,
        "maxWristReachMm": {side: round(1000 * max(frame[side] for frame in wrists), 2) for side in "RL"},
        "maxKneeReachMm": {side: round(1000 * max(frame[side] for frame in knees), 2) for side in "RL"},
        "worstSupportDriftMm": round(1000 * support_drift, 4),
        "highestPlantedContactMm": round(1000 * highest_support, 4),
        "lowestSkinnedVertexMm": round(1000 * floor_clearance, 4),
        "worstTrunkDriftMm": round(1000 * trunk_drift, 4),
        "plantedKneeMeshPoints": min(map(len, knee_patches.values())),
        "plantedPalmMeshPoints": min(map(len, palm_patches.values())),
        "cameraMarginMm": margins,
        "visibleSkinWitnesses": witnesses,
        **camera_independent_digests(asset),
        **skin_metrics,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--camera-bounds", type=Path, help="Write full-motion projected bounds for the web viewer")
    args = parser.parse_args()
    print(json.dumps(verify(args.asset, args.camera_bounds), indent=2))


if __name__ == "__main__":
    main()
