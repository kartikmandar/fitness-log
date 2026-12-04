#!/usr/bin/env python3
"""Rebuild the offline exercise catalog from pinned, licensed data snapshots."""

import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import re
import tempfile
from urllib.request import urlopen

if __package__:
    from .catalog_growth import TRACKING_TYPES, grow
    from .feeel_credits import MANIFEST as FEEEL_CREDITS, attach_credits, verify_credits
else:
    from catalog_growth import TRACKING_TYPES, grow
    from feeel_credits import MANIFEST as FEEEL_CREDITS, attach_credits, verify_credits


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "app" / "data" / "catalog.json"
CATALOG_NOTICES = CATALOG.with_name("CATALOG-LICENSES.txt")
SNAPSHOT = ROOT / "tools" / "catalog-sources" / "openexercisedb-202610292118-reviewed.json.gz"
UPSTREAM = "https://github.com/rfivesix/OpenExerciseDB"
PAGES = "https://rfivesix.github.io/OpenExerciseDB/"
SOURCE_URL = PAGES + "exercises.json"
SOURCE_REVISION = "5bf2da6f4e050732fed21a1f452bae51e173a261"
SOURCE_VERSION = "202610292118"
SOURCE_SHA256 = "2046d5329436770c5553ef73edee1e54d02e60875c43e35d40d8ca852ef162b9"
SNAPSHOT_SHA256 = "cbd58be19b93e0bed49f9256cb6bd02efde8b8dedd6ad680fcd57b3849c92cd6"
EXCLUDED_IDS = frozenset({
    "202", "260", "580", "655", "688", "2509",
    "985", "987", "989", "991", "992", "993", "999",
    "1009", "1014", "1021", "1833", "1914", "1940",
    "996", "1001", "1002", "1003", "1006", "1012", "1104", "1754", "1832",
    "802", "984", "1830",
    "1204", "1752", "1753", "1935",
    "1938", "1939", "1943",
    "2480", "2481", "2482", "2483", "2484", "2485", "2486", "2487",
    "801", "803", "927", "974", "1022", "1188", "1216", "1217", "1737", "1755", "1766", "1773",
    "1778", "1793", "1795", "1800", "1831", "1904", "1918", "1919", "1920", "1921", "1924", "1925",
})
LICENSE = "CC-BY-SA-4.0"
LICENSE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"
ATTRIBUTION_URL = f"{UPSTREAM}/blob/{SOURCE_REVISION}/ATTRIBUTION.md"
SNAPSHOT_COUNTS = {"active": 801, "deprecated": 26, "merged": 12}
SOURCE_RECORD_FIELDS = {
    "active": frozenset({
        "id", "status", "name", "names", "recommended_for_routines", "difficulty", "tracking_type",
        "load_mode", "equipment", "muscles", "modality", "movement_pattern", "laterality",
    }),
    "deprecated": frozenset({"id", "status", "name"}),
    "merged": frozenset({"id", "status"}),
}

# From `data/exercises/<id>.yaml` at SOURCE_REVISION. The JSON export includes
# statuses but omits merged_into. These mappings keep old routines navigable.
MERGED_INTO = {
    "1313": "377",
    "154": "152",
    "1636": "1621",
    "1645": "572",
    "1744": "1654",
    "268": "1392",
    "313": "1111",
    "512": "395",
    "829": "487",
    "851": "369",
    "907": "282",
    "921": "1117",
}

# Equipment requirements outrank the implement that provides resistance.
# For example a bodyweight exercise on a pull-up bar needs portable equipment,
# while one on a Roman chair needs gym equipment.
BODYWEIGHT = frozenset({"bodyweight", "mat", "wall"})
MINIMAL_EQUIPMENT = frozenset({
    "ab_wheel", "ankle_straps", "band_anchor", "chair", "decline_bench", "dip_bars", "dumbbell",
    "flat_bench", "foam_roller", "incline_bench", "jump_rope", "kettlebell",
    "lacrosse_ball", "medicine_ball", "other", "parallettes", "plyo_box",
    "pullup_bar", "punching_bag", "resistance_band", "sliders",
    "suspension_trainer", "swiss_ball", "weight_plate",
})
FULL_GYM = frozenset({
    "barbell", "battle_ropes", "cable", "cable_tower", "cardio_machine",
    "ez_bar", "landmine", "machine", "power_rack", "preacher_bench",
    "roman_chair", "sled", "smith_machine", "squat_rack", "trap_bar",
})
DIFFICULTY = frozenset({"beginner", "intermediate", "advanced"})
MINIMUM_RATED_EXERCISES = 2_000


def project_source_record(row):
    status = row["status"]
    projected = {key: row[key] for key in SOURCE_RECORD_FIELDS[status]}
    if status == "active":
        projected["equipment"] = [{"id": item["id"]} for item in row["equipment"]]
        projected["muscles"] = [
            {"id": item["id"], "role": item["role"]} for item in row["muscles"]
            if item["role"] in ("primary", "secondary")
        ]
    return projected


def reduce_source(blob):
    if hashlib.sha256(blob).hexdigest() != SOURCE_SHA256:
        raise ValueError("Original OpenExerciseDB checksum changed. Supply the verified upstream export.")
    source = json.loads(blob)
    source["records"] = [project_source_record(row) for row in source["records"] if row["id"] not in EXCLUDED_IDS]
    return (json.dumps(source, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def decode_source(blob):
    if hashlib.sha256(blob).hexdigest() != SNAPSHOT_SHA256:
        raise ValueError("Reviewed snapshot checksum changed. Regenerate it from the pinned upstream export.")
    source = json.loads(blob)
    if (
        source["schema_version"] != 2
        or source["version"] != SOURCE_VERSION
        or source["source"] != UPSTREAM
        or source["license"] != LICENSE
    ):
        raise ValueError("Unexpected upstream schema, version, publisher or license.")
    records = source["records"]
    if Counter(row["status"] for row in records) != SNAPSHOT_COUNTS:
        raise ValueError("Unexpected reviewed snapshot record counts.")
    if any(row != project_source_record(row) for row in records):
        raise ValueError("Unexpected fields outside the reviewed OpenExerciseDB projection.")
    ids = {row["id"] for row in records}
    if ids & EXCLUDED_IDS or len(ids) != len(records) or any(not re.fullmatch(r"[0-9]{1,12}", id_) for id_ in ids):
        raise ValueError("Excluded, duplicate or unexpected upstream exercise IDs.")
    active = {row["id"] for row in records if row["status"] == "active"}
    merged = {row["id"] for row in records if row["status"] == "merged"}
    if MERGED_INTO.keys() != merged or not set(MERGED_INTO.values()) <= active:
        raise ValueError("The reviewed replacement map disagrees with the source IDs.")
    return records


def text_value(value):
    if not isinstance(value, str) or not value.strip() or re.search(r"[<>\x00-\x1f\x7f]", value):
        raise ValueError("The catalog expects a nonempty plain-text field.")
    return value.strip()


def catalog_id(source_id):
    return f"oedb-{source_id}"


def equipment_group(items):
    available = set(items)
    if not available or available - BODYWEIGHT - MINIMAL_EQUIPMENT - FULL_GYM:
        raise ValueError(f"Unmapped equipment requirements: {sorted(available)}")
    if available & FULL_GYM:
        return "full_gym"
    if available & MINIMAL_EQUIPMENT:
        return "minimal_equipment"
    return "bodyweight"


def normalize_exercise(row):
    id_ = row["id"]
    name = text_value(row["name"])
    if not row["recommended_for_routines"] or row["difficulty"] not in DIFFICULTY:
        raise ValueError(f"Unexpected active record attributes: {id_}")
    if row["tracking_type"] not in TRACKING_TYPES:
        raise ValueError(f"Unknown tracking mode: {id_}")
    names = {language: text_value(title) for language, title in sorted(row["names"].items())}
    aliases = sorted(set(names.values()) - {name}, key=lambda value: (value.casefold(), value))
    equipment = [text_value(item["id"]) for item in row["equipment"]]
    return {
        "id": catalog_id(id_),
        "name": name,
        "aliases": aliases,
        "equipment": equipment,
        "equipment_group": equipment_group(equipment),
        "difficulty": row["difficulty"],
        "modality": text_value(row["modality"]),
        "movement_pattern": text_value(row["movement_pattern"]),
        "tracking_type": row["tracking_type"],
        "load_mode": text_value(row["load_mode"]),
        "laterality": text_value(row["laterality"]),
        "muscles": {
            role: [text_value(item["id"]) for item in row["muscles"] if item["role"] == role]
            for role in ("primary", "secondary")
        },
        "source": {
            "id": id_,
            "url": f"{PAGES}exercise-search.html#exercise-{id_}",
            "license": LICENSE,
            "attribution": ATTRIBUTION_URL,
        },
    }


def build_catalog(blob, *, apply_review=True, review_rounds=None, read_source=Path.read_bytes):
    records = decode_source(blob)
    exercises = sorted(
        (normalize_exercise(row) for row in records if row["status"] == "active"),
        key=lambda row: (row["name"].casefold(), row["id"]),
    )
    catalog = {
        # Older app shells reject this catalog instead of saving it without the retired tracking defaults.
        "schema_version": 2,
        "sources": {
            "openexercisedb": {
                "name": "OpenExerciseDB, derived in part from the wger project",
                "url": SOURCE_URL,
                "revision": SOURCE_REVISION,
                "version": SOURCE_VERSION,
                "sha256": SOURCE_SHA256,
                "snapshot_sha256": SNAPSHOT_SHA256,
                "active_count": len(exercises),
                "license": LICENSE,
                "license_url": LICENSE_URL,
                "attribution": ATTRIBUTION_URL,
                "changes": "Selected and normalized movement metadata after the catalog credit reviews.",
            },
        },
        "redirects": {catalog_id(old): catalog_id(new) for old, new in sorted(MERGED_INTO.items())},
        "retired": {
            catalog_id(row["id"]): text_value(row["name"])
            for row in sorted(records, key=lambda row: row["id"])
            if row["status"] == "deprecated"
        },
        "exercises": exercises,
    }
    grown = grow(catalog, apply_review=apply_review, review_rounds=review_rounds, read_source=read_source)
    return attach_credits(grown, read_source(FEEEL_CREDITS))


def validate_rated_coverage(catalog):
    rated = sum(item["difficulty"] in DIFFICULTY for item in catalog["exercises"])
    if rated < MINIMUM_RATED_EXERCISES:
        raise ValueError(f"Catalog has {rated} rated exercises and requires at least {MINIMUM_RATED_EXERCISES}.")
    return rated


def render(catalog):
    # One exercise per line keeps the generated file diffable without bloating
    # the download. The header stays pretty-printed so source changes stand out.
    metadata = {key: value for key, value in catalog.items() if key != "exercises"}
    header = json.dumps(metadata, ensure_ascii=False, indent=2).rsplit("\n", 1)[0]
    rows = ",\n".join(
        "    " + json.dumps(row, ensure_ascii=False, separators=(",", ":"))
        for row in catalog["exercises"]
    )
    return f'{header},\n  "exercises": [\n{rows}\n  ]\n}}\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--source-file", type=Path, help="Verified full or reviewed export, optionally gzip-compressed")
    source.add_argument("--download", action="store_true", help="Fetch, verify and reduce the exact pinned upstream export")
    parser.add_argument("--snapshot-output", type=Path, help="Also write the verified reduced snapshot as gzip")
    parser.add_argument("--output", type=Path, default=CATALOG, help="Destination JSON file")
    parser.add_argument("--check", action="store_true", help="Verify that the destination matches the generated data")
    args = parser.parse_args()
    try:
        if args.download:
            with urlopen(SOURCE_URL, timeout=30) as response:
                blob = reduce_source(response.read(2_000_000))
        else:
            path = args.source_file or SNAPSHOT
            if path.suffix == ".gz":
                with gzip.open(path, "rb") as archive:
                    blob = archive.read(2_000_000)
            else:
                blob = path.read_bytes()
            if args.source_file and hashlib.sha256(blob).hexdigest() == SOURCE_SHA256:
                blob = reduce_source(blob)
        catalog = build_catalog(blob)
        verify_credits(catalog, FEEEL_CREDITS.read_bytes(), CATALOG_NOTICES.read_text(encoding="utf-8"))
        rated = validate_rated_coverage(catalog)
        generated = render(catalog).encode()
        if args.check:
            if args.output.read_bytes() != generated:
                raise ValueError(f"Out-of-date seed: {args.output}")
        else:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=args.output.parent, delete=False) as handle:
                temp = Path(handle.name)
                try:
                    handle.write(generated)
                    handle.close()
                    temp.chmod(0o644)
                    temp.replace(args.output)
                finally:
                    temp.unlink(missing_ok=True)
        if args.snapshot_output:
            with args.snapshot_output.open("wb") as raw:
                with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as compressed:
                    compressed.write(blob)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"{error}\n")
    print(f"{'Verified' if args.check else 'Wrote'} {args.output} ({len(catalog['exercises'])} active, {rated} rated)")


if __name__ == "__main__":
    main()
