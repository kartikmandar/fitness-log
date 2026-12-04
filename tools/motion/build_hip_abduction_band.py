#!/usr/bin/env python3
# /// script
# requires-python = "==3.11.*"
# dependencies = ["bpy==4.5.16"]
# ///
"""Author and export the original Fitness Log banded supported side lift."""

import argparse
from pathlib import Path

import bpy

from build_glute_bridge_band import add_weighted_loop
from build_hip_abduction import DURATION, PHASES as UNBANDED_PHASES, build_lift_avatar, lift_cameras, pose_at
from build_pushup import ROOT, animate, export_glb, make_rig


MOTION_ID = "supported-hip-abduction-band"
SOURCE = "https://sunnybrook.ca/wp-content/uploads/2025/11/restricted-weight-bearing-hip-precautions-pr-99505_acc.pdf#page=23"
BAND_CUES = {
    "setup_right": "Place a light loop around both thighs, just above the knees. Rest your left hand on the counter.",
    "lift_right": "Lift your right leg sideways against the band. Keep your toes facing forward.",
    "top_right": "Keep your hips level and your left foot flat.",
    "return_right": "Lower your right foot slowly as the loop relaxes.",
    "setup_left": "Keep the loop above both knees and your left hand on the counter.",
    "lift_left": "Lift your left leg sideways against the band. Keep your toes facing forward.",
    "top_left": "Keep your hips level and your right foot flat.",
    "return_left": "Lower your left foot slowly as the loop relaxes.",
}
PHASES = {name: {**phase, "cue": BAND_CUES.get(name, phase["cue"])} for name, phase in UNBANDED_PHASES.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"app/animations/{MOTION_ID}.glb")
    parser.add_argument("--blend", type=Path, help="Optional authoring project output")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = make_rig(pose_at, motion_id=MOTION_ID)
    rig["form_review"] = "Source-referenced original form illustration"
    rig["form_reference"] = SOURCE
    rig["coach"] = PHASES
    build_lift_avatar(rig, band=add_weighted_loop)
    markers = [(phase["start"], name.replace("_", " ").title()) for name, phase in PHASES.items()]
    animate(rig, pose_at, clip="Supported sideways leg lift with band · both sides", markers=markers, duration=DURATION)
    lift_cameras()
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    export_glb(args.output.resolve())
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()
