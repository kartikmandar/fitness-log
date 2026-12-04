"""Join pinned Workout Database references to earlier published records."""

from collections import Counter
from datetime import date
from hashlib import sha256
from io import BytesIO
import json
from pathlib import PurePosixPath
import re
import tarfile
from urllib.parse import parse_qs, unquote, urlsplit


if __package__:
    from .catalog_growth import DIFFICULTY_LEVELS, SOURCE_PROFILES, workoutdb_rows
else:
    from catalog_growth import DIFFICULTY_LEVELS, SOURCE_PROFILES, workoutdb_rows


LEGACY_REVISION = "91e4b93ee5521571c0a64cbef57c3db0bb57ec2f"
LEGACY_ARCHIVE_SHA256 = "ef81019c83a27c5dc2955b3095eb0d9b9e4b3479c4806b66cd4654d10ade62cc"
FRUITAUTOMAAT_REVISION = "f87ff41fc82f7ac3612586d4738a760f8c3025ef"
FRUITAUTOMAAT_ARCHIVE_SHA256 = "cb23d9fed02e89f2821a12247ce140aec141cea3e41055c7b5b57590f52a1028"
FREE_REVISION = "b0eed061e1c832b3ed815fbaa4b45b3cdc14df49"
FREE_EXPORT_SHA256 = "d68a817484964095e6af0be2cdcbcc2c2504168d1d190c7d5c725ce52f3ae1f4"
LEGACY_DIRECTORY = "workoutdatabase oud"
FILE_SLUGS = {"pionnen": "cones", "spinningfiets": "spinning_bike", "tractor_tyre": "tractor_tire",
              "trx___suspension": "trx_suspension"}
ORIGINAL_PREFIXES = {"cones": ("pionnen_",), "spinning_bike": ("spinning_",),
                     "tractor_tire": ("tractor_", "tyre_"), "trx_suspension": ("trx_",)}


# Published fields selected for the reviewed snapshot. Equipment wraps the publisher's single material ID.
PUBLISHER_FIELDS = {
    "id": "id", "name": "exercise_name.en", "aliases": "aliases", "equipment": "material.id",
    "category": "category.en", "difficulty": "attributes.difficulty", "muscles": "target_muscles",
    "tracking": "attributes.tracking_type",
}
CATALOG_FIELD_INPUTS = {
    "id": ("id",), "name": ("name",), "aliases": ("name", "aliases"),
    "equipment": ("equipment",), "equipment_group": ("equipment",), "load_mode": ("equipment",),
    "difficulty": ("difficulty",), "modality": ("category", "tracking"), "muscles": ("muscles",),
    "tracking_type": ("tracking",), "movement_pattern": (), "laterality": (), "source": ("id",),
}
REVIEW_FIELDS = {key for key, inputs in CATALOG_FIELD_INPUTS.items() if inputs and inputs != ("id",)}


def index_records(rows, source):
    indexed = {row["id"]: row for row in rows}
    if len(indexed) != len(rows):
        raise ValueError(f"Duplicate ID in {source}")
    return indexed


def audit_replacements(baseline, catalog, snapshot):
    """Verify historical workout compatibility and removal of the imported source rows."""
    before = index_records(baseline["exercises"], "baseline catalog")
    after = index_records(catalog["exercises"], "candidate catalog")
    removed = sorted(identity for identity in before.keys() - after.keys() if identity.startswith("workoutdb-"))
    retained_source_ids = index_records(snapshot["rows"], "reviewed Workout Database snapshot").keys()
    publisher = SOURCE_PROFILES["workoutdb"]["url"]
    retained_refs = {
        source["id"] for exercise in after.values()
        for source in (exercise["source"], *exercise.get("source_aliases", []))
        if source["url"].startswith(publisher + "/")
    }
    result = {"replacement_count": 0, "archived_count": 0, "compatible_existing_count": 0, "rows": {}}
    original_targets = set()
    for identity in removed:
        original = before[identity]
        source_id = original["source"]["id"]
        if source_id in retained_source_ids or source_id in retained_refs:
            raise ValueError(f"Replaced Workout Database source fields are still present for {identity}")
        target_id = catalog["redirects"].get(identity)
        if target_id is None and identity in catalog["retired"]:
            tracking = catalog.get("retired_tracking", {}).get(identity, {})
            if any(tracking.get(field) != original[field] for field in ("tracking_type", "load_mode")):
                raise ValueError(f"Retired exercise changes saved logging defaults for {identity}")
            result["archived_count"] += 1
            result["rows"][identity] = {"status": "archived"}
            continue
        target = after.get(target_id)
        if target is None or target["source"]["url"].startswith(publisher + "/"):
            raise ValueError(f"Missing independently sourced active target for {identity}")
        compatible = ("equipment_group", "tracking_type", "load_mode")
        laterality = original.get("laterality")
        if (any(original[field] != target[field] for field in compatible)
                or set(original["equipment"]) != set(target["equipment"])
                or laterality not in (None, "unknown", target.get("laterality"))):
            raise ValueError(f"Replacement changes saved logging or equipment for {identity}")
        if target_id not in before:
            evidence = target.get("difficulty_evidence") or target.get("form_evidence") or {}
            if not target_id.startswith("fitnesslog-") or urlsplit(evidence.get("url", "")).scheme != "https":
                raise ValueError(f"New replacement lacks an original Fitness Log record and source reference for {identity}")
            original_targets.add(target_id)
        else:
            result["compatible_existing_count"] += 1
        result["replacement_count"] += 1
        result["rows"][identity] = {"status": "redirected", "target_id": target_id,
                                    "tracking_type": target["tracking_type"], "load_mode": target["load_mode"]}
    result["new_original_count"] = len(original_targets)
    return result


def normalized_legacy_id(equipment, source_id):
    identifier = re.sub(r"[^a-z0-9_]+", "_", source_id.lower().strip()).strip("_")
    prefix = equipment + "_"
    if not identifier.startswith(prefix):
        for original in ORIGINAL_PREFIXES.get(equipment, ()):
            if identifier.startswith(original):
                # The publisher's original migrator replaced every occurrence.
                identifier = identifier.replace(original, prefix)
                break
        else:
            identifier = prefix + identifier
    return re.sub(r"_+", "_", identifier).strip("_")


def legacy_json_files(archive, root, directory):
    seen = set()
    for member in archive:
        path = PurePosixPath(member.name)
        if path.parts[:2] != (root, directory) or len(path.parts) != 3 or path.suffix != ".json":
            continue
        if not member.isfile() or path.name in seen:
            raise ValueError(f"Expected one regular legacy file at {directory}/{path.name}")
        seen.add(path.name)
        yield path, archive.extractfile(member).read()


def legacy_media_link(row):
    video = urlsplit(row.get("video_search_url", ""))
    if (video.scheme, video.netloc) != ("https", "www.youtube.com"):
        return {}
    if video.path.startswith("/embed/"):
        kind, identifier = "embed", video.path.removeprefix("/embed/")
    elif video.path == "/watch":
        kind, identifier = "watch", parse_qs(video.query).get("v", [""])[0]
    else:
        return {}
    well_formed = re.fullmatch(r"[a-zA-Z0-9_-]{11}", identifier) is not None
    thumbnail = urlsplit(row.get("thumbnail", ""))
    return {
        "youtube_reference": kind,
        "well_formed_video_id": well_formed,
        "same_video_thumbnail": well_formed and (thumbnail.scheme, thumbnail.netloc) == ("https", "i.ytimg.com")
        and thumbnail.path.startswith(f"/vi/{identifier}/"),
    }


def read_legacy_archive(data):
    root = "workout-database-" + LEGACY_REVISION
    mapped = {}
    hashes = {}
    with tarfile.open(fileobj=BytesIO(data), mode="r:gz") as archive:
        initial = index_records(json.load(archive.extractfile(f"{root}/dist/all_exercises.json")), "first publisher export")
        for path, content in legacy_json_files(archive, root, LEGACY_DIRECTORY):
            hashes[path.name] = sha256(content).hexdigest()
            equipment = FILE_SLUGS.get(path.stem, path.stem)
            for row in json.loads(content):
                source_id = row["id"]
                identifier = normalized_legacy_id(equipment, source_id)
                if identifier in mapped:
                    raise ValueError(f"Legacy records map to the same ID {identifier}")
                mapped[identifier] = {
                    "source_path": f"{LEGACY_DIRECTORY}/{path.name}", "source_id": source_id,
                    **legacy_media_link(row),
                }
    if mapped.keys() != initial.keys():
        raise ValueError("The legacy inputs do not map one-to-one to the first publisher export")
    return mapped, initial, hashes


def fruitautomaat_evidence(data, legacy_hashes, legacy_count, by_role):
    root = "fruitautomaat-" + FRUITAUTOMAAT_REVISION
    directory = "workoutdatabase"
    with tarfile.open(fileobj=BytesIO(data), mode="r:gz") as archive:
        hashes = {path.name: sha256(content).hexdigest()
                  for path, content in legacy_json_files(archive, root, directory)}
    if not legacy_hashes or hashes != legacy_hashes:
        raise ValueError("The first Fruitautomaat and Workout Database legacy inputs do not match byte for byte")
    return {
        "revision": FRUITAUTOMAAT_REVISION,
        "archive_sha256": FRUITAUTOMAAT_ARCHIVE_SHA256,
        "matched_file_count": len(hashes),
        "matched_legacy_id_count": legacy_count,
        "catalog_references_by_role": {role: counts["publisher_legacy_count"] for role, counts in by_role.items()},
        "files": [
            {"fruitautomaat_path": f"{directory}/{name}", "workoutdb_path": f"{LEGACY_DIRECTORY}/{name}", "sha256": digest}
            for name, digest in sorted(hashes.items())
        ],
    }


def legacy_match(link, initial, published):
    earlier_settings, current_settings = initial["attributes"], published["attributes"]
    return {
        **link,
        "same_bilingual_name": initial["exercise_name"] == published["exercise_name"],
        "same_aliases": initial["aliases"] == published["aliases"],
        "same_equipment_id": initial["material"]["id"] == published["material"]["id"],
        "same_target_muscles": initial["target_muscles"] == published["target_muscles"],
        "same_tracking_type": earlier_settings["tracking_type"] == current_settings["tracking_type"],
        "same_difficulty": earlier_settings["difficulty"] == current_settings["difficulty"],
        "same_dutch_steps": initial["instructions"]["nl"] == published["instructions"]["nl"],
    }


def english_steps(lines):
    return tuple(line.strip() for line in lines)


def free_exercise_match(published, free, step_counts):
    references = []
    for image in published.get("media", {}).get("images", []):
        url = urlsplit(image["url"])
        path = unquote(url.path).split("/")
        if (url.scheme == "https" and url.netloc == "raw.githubusercontent.com"
                and path[1:3] == ["yuhonas", "free-exercise-db"]):
            if len(path) != 7 or path[4] != "exercises":
                return None
            references.append((path[5], f"{path[5]}/{path[6]}"))
    origins = {identifier for identifier, _ in references}
    if len(origins) != 1:
        return None
    origin = origins.pop()
    if origin not in free:
        return None
    seed = free[origin]
    paths = {path for _, path in references}
    if not paths <= set(seed["images"]):
        return None
    steps = english_steps(seed["instructions"])
    same_steps = len(set(steps)) >= 2 and step_counts[steps] == 1 and steps == english_steps(published["instructions"]["en"])
    source_grade = "advanced" if seed["level"] == "expert" else seed["level"]
    return {
        "source_id": origin,
        "exact_image_reference_count": len(paths),
        "exact_source_id_alias": set(published["aliases"]) & free.keys() == {origin},
        "same_unique_english_step_list": same_steps,
        "same_difficulty_under_publisher_mapping": source_grade == published["attributes"]["difficulty"],
    }


def role_summary(rows, role):
    scoped = [row for row in rows.values() if row["catalog_role"] == role]
    histories = [row["publisher_legacy"] for row in scoped if "publisher_legacy" in row]
    external = [row["free_exercise_db"] for row in scoped if "free_exercise_db" in row]
    return {
        "reference_count": len(scoped),
        "publisher_legacy_count": len(histories),
        "publisher_legacy_retaining_name_and_equipment_count": sum(
            row["same_bilingual_name"] and row["same_equipment_id"] for row in histories
        ),
        "publisher_legacy_retaining_dutch_steps_count": sum(row["same_dutch_steps"] for row in histories),
        "publisher_legacy_retaining_difficulty_count": sum(row["same_difficulty"] for row in histories),
        "publisher_legacy_youtube_references": sum("youtube_reference" in row for row in histories),
        "publisher_legacy_well_formed_video_ids": sum(row.get("well_formed_video_id", False) for row in histories),
        "publisher_legacy_same_video_thumbnails": sum(row.get("same_video_thumbnail", False) for row in histories),
        "free_exercise_db_image_reference_matches": len(external),
        "free_exercise_db_exact_alias_matches": sum(row["exact_source_id_alias"] for row in external),
        "free_exercise_db_exact_step_list_matches": sum(row["same_unique_english_step_list"] for row in external),
        "free_exercise_db_difficulty_matches": sum(row["same_difficulty_under_publisher_mapping"] for row in external),
        "without_predecessor_evidence": sum("publisher_legacy" not in row and "free_exercise_db" not in row for row in scoped),
    }


def published_field(row, field, path):
    for key in path.split("."):
        row = row[key]
    return [row] if field == "equipment" else row


def checked_clearances(path, rows):
    if path is None:
        return {}
    manifest = json.loads(path.read_bytes())
    if (not isinstance(manifest, dict) or set(manifest) != {"schema_version", "clearances"}
            or type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1
            or not isinstance(manifest["clearances"], list)):
        raise ValueError("Invalid Workout Database clearance manifest")
    expected = {"catalog_id", "record_sha256", "fields", "reviewer", "reviewed_on", "evidence_file", "evidence_sha256"}
    accepted = {}
    for entry in manifest["clearances"]:
        if not isinstance(entry, dict) or set(entry) != expected or any(
            not isinstance(value, str) or not value.strip() for key, value in entry.items() if key != "fields"
        ):
            raise ValueError("Invalid Workout Database clearance entry")
        identity = entry["catalog_id"]
        if identity not in rows or identity in accepted:
            raise ValueError(f"Unknown or duplicate Workout Database clearance ID: {identity}")
        if entry["record_sha256"] != rows[identity]["record_sha256"]:
            raise ValueError(f"Stale Workout Database clearance for {identity}")
        fields = entry["fields"]
        if (not isinstance(fields, list) or not fields or any(not isinstance(field, str) for field in fields)
                or len(fields) != len(set(fields)) or not set(fields) <= REVIEW_FIELDS):
            raise ValueError(f"Invalid Workout Database clearance fields for {identity}")
        if date.fromisoformat(entry["reviewed_on"]).isoformat() != entry["reviewed_on"]:
            raise ValueError(f"Expected a YYYY-MM-DD review date for {identity}")
        filename = entry["evidence_file"]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", filename):
            raise ValueError(f"Use a neighboring evidence file for {identity}")
        proof = path.parent / filename
        if (not proof.is_file() or proof.is_symlink() or proof == path
                or sha256(proof.read_bytes()).hexdigest() != entry["evidence_sha256"]):
            raise ValueError(f"Workout Database clearance evidence checksum mismatch for {identity}")
        accepted[identity] = {**entry, "fields": sorted(fields)}
    return accepted


def field_origin_review(report, catalog_entries, snapshot, published, first_export, clearance_path):
    canonical = index_records(catalog_entries, "active catalog")
    reviewed = index_records(snapshot["rows"], "reviewed Workout Database snapshot")
    projected = {row["id"]: row for row, _ in workoutdb_rows(snapshot) if row is not None}
    precursor = report["fruitautomaat_predecessor"]
    origin_files = {file["workoutdb_path"]: file for file in precursor["files"]}
    rows = {}
    for upstream_id, reference in sorted(report["rows"].items(), key=lambda item: item[1]["catalog_id"]):
        if reference["catalog_role"] != "primary" or "publisher_legacy" not in reference:
            continue
        identity = reference["catalog_id"]
        row = canonical[identity]
        if row != projected.get(identity) or set(row) != set(CATALOG_FIELD_INPUTS):
            raise ValueError(f"Active Workout Database fields differ from the reviewed projection for {identity}")
        selection = {key: value for key, value in reviewed[upstream_id].items() if key != "review_note"}
        payload = {"publisher_revision": report["publisher_revision"], "retained_snapshot": selection, "catalog_row": row}
        encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        legacy = reference["publisher_legacy"]
        rows[identity] = {
            "source_id": upstream_id,
            "record_sha256": sha256(encoded).hexdigest(),
            "legacy_origin": {"revision": precursor["revision"], "legacy_id": legacy["source_id"],
                              **origin_files[legacy["source_path"]]},
            "retained_snapshot_fields": {
                field: {
                    "publisher_field": path,
                    "matches_pinned_publisher": selection[field] == published_field(published[upstream_id], field, path),
                    "matches_first_publisher_export": selection[field] == published_field(first_export[upstream_id], field, path),
                }
                for field, path in PUBLISHER_FIELDS.items()
            },
        }
    clearances = checked_clearances(clearance_path, rows)
    unresolved = set()
    for identity, row in rows.items():
        clearance = clearances.get(identity)
        pending = REVIEW_FIELDS - set(clearance["fields"] if clearance else ())
        row.update(clearance=clearance, unresolved_fields=sorted(pending))
        if pending:
            unresolved.add(identity)
    rated = {identity for identity, row in canonical.items() if row["difficulty"] in DIFFICULTY_LEVELS}
    retained = len(canonical) - len(unresolved)
    rated_retained = len(rated - unresolved)
    return {
        "scope": "active canonical Workout Database records from the publisher legacy input",
        "catalog_field_inputs": {field: list(inputs) for field, inputs in CATALOG_FIELD_INPUTS.items()},
        "review_required_fields": sorted(REVIEW_FIELDS),
        "rows": rows,
        "active_count": len(canonical),
        "rated_count": len(rated),
        "legacy_primary_count": len(rows),
        "cleared_legacy_primary_count": len(rows) - len(unresolved),
        "unresolved_legacy_primary_count": len(unresolved),
        "active_if_unresolved_legacy_primaries_withheld": retained,
        "rated_if_unresolved_legacy_primaries_withheld": rated_retained,
        "shortfall_to_2000": max(0, 2000 - retained),
        "rated_shortfall_to_2000": max(0, 2000 - rated_retained),
    }


def audit(profile, records, export_data, legacy_data, free_data, *, fruitautomaat_data=None,
          catalog_entries=None, reviewed_snapshot=None, clearance_path=None):
    """Count exact historical joins using byte-verified input files."""
    release = index_records(json.loads(export_data), "pinned publisher export")
    legacy, original, legacy_hashes = read_legacy_archive(legacy_data)
    free = index_records(json.loads(free_data), "pinned Free Exercise DB export")
    step_counts = Counter(english_steps(seed["instructions"]) for seed in free.values())
    references = {
        records[canonical]["primary_source"]["id"]: {"catalog_role": "primary", "catalog_id": canonical}
        for canonical in profile["primary_ids"]
    }
    if len(references) != len(profile["primary_ids"]):
        raise ValueError("A Workout Database source ID has multiple primary catalog references")
    for alias in profile["source_aliases"]:
        source_id = alias["source_id"]
        if source_id in references:
            raise ValueError(f"Workout Database source ID {source_id} has multiple catalog references")
        references[source_id] = {"catalog_role": "merged", "catalog_id": alias["target"]}
    if not references.keys() <= release.keys():
        raise ValueError("The pinned Workout Database export is missing selected source IDs")

    for source_id, result in references.items():
        published = release[source_id]
        if source_id in legacy:
            result["publisher_legacy"] = legacy_match(legacy[source_id], original[source_id], published)
        external = free_exercise_match(published, free, step_counts)
        if external:
            result["free_exercise_db"] = external
    by_role = {role: role_summary(references, role) for role in ("primary", "merged")}
    report = {
        "publisher_revision": profile["revision"],
        "publisher_export_sha256": profile["upstream_sha256"],
        "first_publisher_revision": LEGACY_REVISION,
        "first_publisher_archive_sha256": LEGACY_ARCHIVE_SHA256,
        "legacy_source_file_count": len(legacy_hashes),
        "legacy_ids_matched_to_first_export": len(legacy),
        "free_exercise_db_revision": FREE_REVISION,
        "free_exercise_db_export_sha256": FREE_EXPORT_SHA256,
        "by_role": by_role,
        "rows": references,
    }
    if fruitautomaat_data is not None:
        report["fruitautomaat_predecessor"] = fruitautomaat_evidence(
            fruitautomaat_data, legacy_hashes, len(legacy), by_role,
        )
    if reviewed_snapshot is not None or clearance_path is not None:
        if fruitautomaat_data is None or catalog_entries is None or reviewed_snapshot is None:
            raise ValueError("Field origins require verified Fruitautomaat evidence and active catalog rows")
        report["legacy_field_origins"] = field_origin_review(
            report, catalog_entries, reviewed_snapshot, release, original, clearance_path,
        )
    return report
