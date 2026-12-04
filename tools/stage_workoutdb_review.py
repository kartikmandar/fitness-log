#!/usr/bin/env python3
"""Stage a reviewed Workout Database replacement batch without editing the checkout."""

import argparse
from collections import defaultdict
import gzip
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

if __package__:
    from . import catalog_growth as growth, import_catalog, workoutdb_lineage
else:
    import catalog_growth as growth
    import import_catalog
    import workoutdb_lineage


RELATION_MANIFEST = Path("app/data/exercise-relations.json")
MEDIA_REGISTRY = Path("app/workouts.js")
EXERCISE_ID = r"[a-z][a-z0-9-]{0,47}"


def relationship_references(data):
    if (not isinstance(data, dict) or not {"version", "progressions", "alternatives", "equivalents"} <= data.keys()
            or type(data["version"]) is not int or data["version"] != 1):
        raise ValueError(f"Unsupported exercise relationship schema in {RELATION_MANIFEST}.")
    links = defaultdict(list)

    def connect(pairs, first, second):
        for pair in pairs:
            if (not isinstance(pair, (list, tuple)) or len(pair) != 2
                    or any(not isinstance(identity, str) or not re.fullmatch(EXERCISE_ID, identity) for identity in pair)):
                raise ValueError(f"Invalid exercise relationship in {RELATION_MANIFEST}.")
            left, right = pair
            links[left].append({"relation": first, "exercise_id": right})
            links[right].append({"relation": second, "exercise_id": left})

    if not all(isinstance(data[key], list) for key in ("progressions", "alternatives")) or not isinstance(data["equivalents"], dict):
        raise ValueError(f"Invalid exercise relationship collections in {RELATION_MANIFEST}.")
    connect(data["progressions"], "harder", "easier")
    connect(data["alternatives"], "alternative", "alternative")
    connect(data["equivalents"].items(), "equivalent_of", "has_equivalent")
    return links


def literal_registry(source, name, entry):
    # Keep the stage command Python-only and require every entry to be accounted for.
    declaration = rf"^  const {name} = new Map\(\[\n(.*?)^  \]\);$"
    match = re.search(declaration, source, re.MULTILINE | re.DOTALL)
    if match is None:
        raise ValueError(f"Could not locate the literal {name} map in {MEDIA_REGISTRY}.")
    body = match[1]
    entries = list(re.finditer(entry, body))
    registry = dict(pair.groups() for pair in entries)
    if len(registry) != len(entries) or "".join(pair[0] for pair in entries) != body:
        raise ValueError(f"Could not read every entry in the literal {name} map in {MEDIA_REGISTRY}.")
    return registry


def media_registries(source):
    key = f'"({EXERCISE_ID})"'
    demo_entry = rf"    \[{key}, \{{\n      poster: {key}[^\n]*\n(?:      [^\n]*\n)*    \}}\],?\n"
    demos = literal_registry(source, "catalogDemos", demo_entry)
    aliases = literal_registry(source, "catalogDemoAliases", rf"    \[{key}, {key}\],?\n")
    if not demos or any(target not in demos for target in aliases.values()):
        raise ValueError(f"A catalog demo alias is missing its direct demo in {MEDIA_REGISTRY}.")
    return demos, aliases


def runtime_references(rows, relationships, demos, aliases):
    def for_exercise(identity):
        references = {}
        if identity in relationships:
            references["relationships"] = relationships[identity]
        demo_id = aliases.get(identity, identity)
        if demo_id in demos:
            references["demo"] = {"exercise_id": demo_id, "poster": demos[demo_id]}
        incoming = sorted(old for old, target in aliases.items() if target == identity)
        if incoming:
            references["demo_aliases"] = incoming
        return references

    result = {}
    for identity, row in rows.items():
        old = for_exercise(identity)
        target = for_exercise(row.get("target_id"))
        if old or target:
            result[identity] = {"old": old, "target": target}
    return result


def reviewed_changes(proposal, baseline):
    digest = sha256(baseline).hexdigest()
    if (not isinstance(proposal, dict) or set(proposal) != {"schema_version", "baseline_sha256", "changes"}
            or type(proposal["schema_version"]) is not int or proposal["schema_version"] != 1
            or proposal["baseline_sha256"] != digest or not isinstance(proposal["changes"], list)
            or not proposal["changes"]):
        raise ValueError("Expected a nonempty version-1 proposal for the exact checkout catalog checksum.")
    active = workoutdb_lineage.index_records(json.loads(baseline)["exercises"], "baseline catalog")
    changes = {}
    for row in proposal["changes"]:
        if not isinstance(row, dict) or set(row) not in ({"old_id", "replacement"}, {"old_id", "archive"}, {"old_id", "target_id"}):
            raise ValueError("Each change requires an old ID and one replacement, archive label, or existing target.")
        old_id = row["old_id"]
        if (not isinstance(old_id, str) or not old_id.startswith("workoutdb-")
                or old_id not in active or old_id in changes):
            raise ValueError("Each old ID must identify a distinct active Workout Database record.")
        if "replacement" in row:
            replacement = row["replacement"]
            if not isinstance(replacement, dict) or not isinstance(replacement.get("id"), str):
                raise ValueError(f"Expected a new Fitness Log exercise for {old_id}.")
            growth.reviewed_record("fitnesslog", replacement["id"], replacement)
        if "target_id" in row and (not isinstance(row["target_id"], str) or row["target_id"] not in active):
            raise ValueError(f"Expected an active catalog target for {old_id}.")
        if "archive" in row and (not growth.plain_names([row["archive"]]) or len(row["archive"]) > 80):
            raise ValueError(f"Expected a short historical label for {old_id}.")
        changes[old_id] = row
    return active, changes


def stage(proposal, output):
    output = output.absolute()
    root = import_catalog.ROOT
    baseline = import_catalog.CATALOG.read_bytes()
    active, changes = reviewed_changes(proposal, baseline)
    relationships = relationship_references(json.loads((root / RELATION_MANIFEST).read_bytes()))
    linked_archives = [f"{identity} ({', '.join(sorted({link['exercise_id'] for link in relationships[identity]}))})"
                       for identity in sorted(changes) if "archive" in changes[identity] and identity in relationships]
    if linked_archives:
        raise ValueError(f"Cannot archive {', '.join(linked_archives)} while they have active links in {RELATION_MANIFEST}. "
                         "Review the links and update the manifest explicitly first.")
    demos, demo_aliases = media_registries((root / MEDIA_REGISTRY).read_text(encoding="utf-8"))
    inputs = {}

    def track_input(path):
        data = path.read_bytes()
        inputs[path] = data
        return data

    original_catalog = import_catalog.build_catalog(gzip.decompress(track_input(import_catalog.SNAPSHOT)), read_source=track_input)
    if import_catalog.render(original_catalog).encode() != baseline:
        raise ValueError("Rebuild or restore the checkout catalog before staging a reviewed batch.")

    authorship = inputs[growth.FITNESS_LOG_EXERCISES].decode()
    replacements = [row["replacement"] for row in changes.values() if "replacement" in row]
    edits = {}
    if replacements:
        if not authorship.endswith("\n  ]\n}\n"):
            raise ValueError("Unexpected formatting in the reviewed Fitness Log variant file.")
        lines = ",\n    ".join(json.dumps(row, ensure_ascii=False) for row in replacements)
        edits[growth.FITNESS_LOG_EXERCISES] = (authorship[:-7] + ",\n    " + lines + authorship[-7:]).encode()

    redirects = {old: row.get("target_id") or f"fitnesslog-{row['replacement']['id']}"
                 for old, row in changes.items() if "archive" not in row}
    for path in (growth.LEGACY_ACTIVITY_IDS, growth.LEGACY_IMPORTED_IDS, growth.LEGACY_WGER_IDS):
        legacy = json.loads(inputs[path])
        updated = {old: redirects.get(target, target) for old, target in legacy["redirects"].items()}
        archived_targets = sorted(set(updated.values()) & (changes.keys() - redirects.keys()))
        if archived_targets:
            raise ValueError(f"Existing historical redirects need a form decision before archiving {archived_targets[0]}.")
        if path == growth.LEGACY_IMPORTED_IDS:
            updated.update(redirects)
            for old, row in changes.items():
                if "archive" in row:
                    legacy["retired"][old] = row["archive"]
                    legacy["tracking"][old] = {field: active[old][field] for field in ("tracking_type", "load_mode")}
            legacy["redirects"] = updated
            edits[path] = (json.dumps(legacy, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
        elif updated != legacy["redirects"]:
            text = inputs[path].decode()
            for old, previous in legacy["redirects"].items():
                if updated[old] != previous:
                    before = f'{json.dumps(old)}: {json.dumps(previous)}'
                    after = f'{json.dumps(old)}: {json.dumps(updated[old])}'
                    text = text.replace(before, after)
            legacy["redirects"] = updated
            if json.loads(text) != legacy:
                raise ValueError(f"Review the existing redirect formatting in {path.name}.")
            edits[path] = text.encode()

    profile = growth.SOURCE_PROFILES["workoutdb"]
    snapshot_path = growth.SNAPSHOTS / profile["snapshot"]
    snapshot = json.loads(gzip.decompress(inputs[snapshot_path]))
    old_origins = {active[identity]["source"]["id"] for identity in changes}
    snapshot["rows"] = [row for row in snapshot["rows"] if row["id"] not in old_origins]
    if snapshot["approved"] - len(snapshot["rows"]) != len(changes):
        raise ValueError("Every replaced catalog record must come from a distinct current Workout Database source row.")
    snapshot["approved"] = len(snapshot["rows"])
    payload = (json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n").encode()
    compressed = BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=compressed, mtime=0) as archive:
        archive.write(payload)
    edits[snapshot_path] = compressed.getvalue()

    growth_path = Path(growth.__file__)
    builder = growth_path.read_text(encoding="utf-8")
    if builder.count(profile["snapshot_sha256"]) != 1:
        raise ValueError("Expected one known Workout Database snapshot checksum in the catalog builder.")
    edits[growth_path] = builder.replace(profile["snapshot_sha256"], sha256(payload).hexdigest()).encode()

    if output.exists() or output.is_symlink():
        raise ValueError("Choose a new staging directory.")
    with TemporaryDirectory(prefix="fitness-review-", dir=output.parent) as temp:
        scratch = Path(temp) / "build"
        staged = Path(temp) / "staged"

        def place(base, path, data):
            target = base / path.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

        for path, data in (inputs | edits).items():
            place(scratch, path, data)
        for path in (Path(import_catalog.__file__), root / "tools" / "feeel_credits.py", import_catalog.CATALOG_NOTICES):
            place(scratch, path, path.read_bytes())
        subprocess.run([sys.executable, "-E", "-s", "-B", str(scratch / "tools" / "import_catalog.py")],
                       cwd=scratch, check=True, stdout=subprocess.DEVNULL, timeout=30)
        generated = (scratch / import_catalog.CATALOG.relative_to(root)).read_bytes()
        candidate = json.loads(generated)
        candidate_active = workoutdb_lineage.index_records(candidate["exercises"], "staged catalog")
        unchanged = active.keys() - changes.keys()
        added = {f"fitnesslog-{row['id']}" for row in replacements}
        if candidate_active.keys() != unchanged | added or any(candidate_active[key] != active[key] for key in unchanged):
            raise ValueError("The resulting catalog changed exercises outside the reviewed batch.")
        audit = workoutdb_lineage.audit_replacements(json.loads(baseline), candidate, snapshot)
        for path, data in (edits | {import_catalog.CATALOG: generated}).items():
            place(staged, path, data)
        report = {"baseline_sha256": sha256(baseline).hexdigest(), "candidate_sha256": sha256(generated).hexdigest(), **audit,
                  "runtime_references": runtime_references(audit["rows"], relationships, demos, demo_aliases)}
        (staged / "replacement-report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if output.exists() or output.is_symlink():
            raise ValueError("The proposed output directory now exists.")
        staged.rename(output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("proposal", type=Path, help="Version-1 JSON with the current catalog SHA-256 and reviewed changes")
    parser.add_argument("output", type=Path, help="New directory for only the changed files and replacement report")
    args = parser.parse_args()
    try:
        report = stage(json.loads(args.proposal.read_bytes()), args.output)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Staged {report['replacement_count']} replacements and {report['archived_count']} archives in {args.output}.")


if __name__ == "__main__":
    main()
