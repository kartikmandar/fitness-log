#!/usr/bin/env python3
"""Generate the browser bundle for the shared written exercise guides."""

import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
# Align with app/portable.py's imports when run directly from tools/.
sys.path.insert(0, str(ROOT / "app"))
from exercise_guides import FIELD_LIMITS, load_exercise_guides


SOURCE = ROOT / "app" / "data" / "exercise-guides.json"
CATALOG = SOURCE.with_name("catalog.json")
OUTPUT = ROOT / "app" / "exercise-guides.js"


def render(guides):
    blocks = []
    for exercise_id, guide in guides.items():
        fields = ",\n".join(f"      {field}: {json.dumps(guide[field], ensure_ascii=False)}" for field in FIELD_LIMITS)
        blocks.append(f"    {json.dumps(exercise_id)}: {{\n{fields}\n    }}")
    body = ",\n".join(blocks)
    return (
        '"use strict";\n\n'
        "(() => {\n"
        "  // Original form cues tied to the exact active catalog variants and their teaching references.\n"
        f"  const guides = {{\n{body}\n  }};\n\n"
        "  for (const guide of Object.values(guides)) Object.freeze(guide);\n"
        "  window.FitnessExerciseGuides = Object.freeze({\n"
        "    get(id) { return Object.hasOwn(guides, id) ? guides[id] : undefined; }\n"
        "  });\n"
        "})();\n"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify that the checked-in browser bundle is current")
    args = parser.parse_args()

    try:
        catalog = json.loads(CATALOG.read_bytes())
        active_ids = {exercise["id"] for exercise in catalog["exercises"]}
        guides = load_exercise_guides(SOURCE, active_ids=active_ids)
        bundle = render(guides).encode("utf-8")
        if args.check:
            if not OUTPUT.is_file() or OUTPUT.read_bytes() != bundle:
                parser.exit(1, "Written exercise guides are stale. Run python3 tools/build_exercise_guides.py.\n")
        else:
            OUTPUT.write_bytes(bundle)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Unable to build written exercise guides: {error}\n")


if __name__ == "__main__":
    main()
