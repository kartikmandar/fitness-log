#!/usr/bin/env python3
"""Rebuild the original Fitness Log GIFs.

Run with uv run --no-project --with 'pillow==12.0.0' --python 3.12
python tools/render_exercise_demos.py from the project directory.
The authored single-arm band row is captured separately by
node tools/motion/capture-single-arm-row-gif.mjs.
"""

import argparse
from pathlib import Path
from shutil import copyfile

from PIL import Image

from demo_art import HEIGHT, WIDTH, frame
from standing_poses import chair_sit_to_stand
from upper_body_poses import low_band_row


CHECKED_IN = Path(__file__).resolve().parents[1] / "app" / "exercise-demos"
DEMOS = {
    "chair-sit-to-stand": (
        "High-chair sit-to-stand", chair_sit_to_stand, False,
        "Sit on a stable high chair. Plant both feet.",
        "Lean from the hips, then push through both feet.",
        "Send your hips back and take three seconds to sit.",
        450, 190,
    ),
    # Keep both the authored GIF and its setup still.
    "glute-bridge": None,
    "glute-bridge-band": None,
    "double-leg-calf-raise": None,
    # Keep both the authored GIF and its setup still.
    "supine-march": None,
    # The standing capture tool supplies this GIF, and its still comes from the authored model.
    "hip-hinge": None,
    "kickstand-hip-hinge": None,
    # Keep both the authored GIF and its setup still.
    "supported-hip-abduction": None,
    "supported-hip-abduction-band": None,
    "supine-heel-slide": None,
    "arms-down-dead-bug": None,
    "short-curl-up": None,
    "shallow-wall-push-up": None,
    "floor-push-up": None,
    "low-band-row": (
        "Low band row", low_band_row, False,
        "Face a secure low anchor. Start with hands forward.",
        "Draw elbows close to ribs until upper arms meet torso.",
        "Let hands travel forward slowly. Keep your chest still.",
    ),
    # This pair of rasters comes from the authored Detailed model.
    "single-arm-band-row": None,
    "knee-warmup-slide": None,
    "quad-set": None,
    "shoulder-blade-set": None,
    "shoulder-internal-rotation-hold": None,
}


def ease(t):
    return t * t * (3 - 2 * t)


def render(destination, title, pose, alternating, ready, moving, returning,
           hold_ms=450, return_frame_ms=100):
    images = []
    durations = []

    def add(t, side, caption, stage, milliseconds):
        image, draw = frame(title, caption, stage)
        pose(draw, t, side)
        image = image.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)
        images.append(image)
        durations.append(milliseconds)

    for side in range(2 if alternating else 1):
        add(0, side, ready, "Setup", 1000)
        for step in range(1, 17):
            add(ease(step / 16), side, moving, "Move", 100)
        remaining = hold_ms
        while remaining >= 1000:
            add(1, side, moving, f"Hold {remaining // 1000}s", 1000)
            remaining -= 1000
        if remaining:
            add(1, side, moving, "Move", remaining)
        for step in range(1, 17):
            add(ease(1 - step / 16), side, returning, "Return", return_frame_ms)
        if alternating and side == 0:
            add(0, side, "Finish the return before you switch sides.", "Switch sides", 700)
    add(0, 0, ready, "Setup", 450)
    samples = Image.new("RGB", (WIDTH, 3 * HEIGHT))
    for row, index in enumerate((0, len(images) // 4, len(images) // 2)):
        samples.paste(images[index], (0, row * HEIGHT))
    palette = samples.quantize(colors=96)
    frames = [image.quantize(palette=palette, dither=Image.Dither.NONE) for image in images]
    images[0].save(destination.with_name(f"{destination.stem}-still.webp"), quality=86, method=6)
    frames[0].save(destination, save_all=True, append_images=frames[1:], duration=durations,
                   palette=palette.getpalette(), optimize=True, loop=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clips", nargs="*", metavar="CLIP")
    parser.add_argument("--output", type=Path, default=CHECKED_IN)
    args = parser.parse_args()
    unknown = set(args.clips) - DEMOS.keys()
    if unknown:
        parser.error(", ".join(sorted(unknown)))
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    for name in args.clips or DEMOS:
        destination = output / f"{name}.gif"
        definition = DEMOS[name]
        if definition is None:
            if output.resolve() != CHECKED_IN:
                for filename in (f"{name}.gif", f"{name}-still.webp"):
                    copyfile(CHECKED_IN / filename, output / filename)
        else:
            render(destination, *definition)
        print(f"{destination.name}  {destination.stat().st_size // 1024} KiB", flush=True)


if __name__ == "__main__":
    main()
