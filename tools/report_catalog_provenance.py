#!/usr/bin/env python3
"""Inventory the published exercise catalog without reading journal data."""

import argparse
from collections import Counter
import gzip
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import tarfile
from urllib.parse import urlsplit

if __package__:
    from . import openbody_lineage, openyoga_lineage, workoutdb_lineage
    from .catalog_growth import (
        FREE_EXERCISE_DB, FREE_EXERCISE_DB_ADDITIONS, OPENBODY_FREE_CROSSWALK, SOURCE_PROFILES, load_source, stable_id,
    )
    from .feeel_credits import MANIFEST as FEEEL_CREDITS, verify_original_records
else:
    import openbody_lineage
    import openyoga_lineage
    import workoutdb_lineage
    from catalog_growth import (
        FREE_EXERCISE_DB, FREE_EXERCISE_DB_ADDITIONS, OPENBODY_FREE_CROSSWALK, SOURCE_PROFILES, load_source, stable_id,
    )
    from feeel_credits import MANIFEST as FEEEL_CREDITS, verify_original_records


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "app" / "data" / "catalog.json"
WGER_SNAPSHOT_SHA256 = "01829dce280837646b953a00349ddf6580521a3444c7d616807474bd8c54bc90"
RATED_LEVELS = {"beginner", "intermediate", "advanced"}


def id_source(exercise_id):
    prefix = exercise_id.split("-", 1)[0]
    return "openexercisedb" if prefix == "oedb" else prefix


def source_reference(reference, profiles, source_for_attribution):
    profile = source_for_attribution[reference["attribution"]]
    if reference["license"] != profiles[profile]["license"]:
        raise ValueError(f"Source license mismatch for {profile} {reference['id']}")
    return {"profile": profile, **reference}


def inventory(catalog):
    profiles = {key: {"key": key, **data} for key, data in catalog["sources"].items()}
    source_for_attribution = {data["attribution"]: key for key, data in profiles.items()}
    if len(source_for_attribution) != len(profiles):
        raise ValueError("Every catalog profile must have a distinct attribution reference")
    for key in profiles:
        profiles[key].update(primary_ids=[], source_aliases=[], historical_redirects=[], retired_ids=[])

    records = {}
    alias_records = {}
    for item in sorted(catalog["exercises"], key=lambda record: record["id"]):
        exercise_id = item["id"]
        if exercise_id in records:
            raise ValueError(f"Duplicate canonical ID {exercise_id}")
        primary = source_reference(item["source"], profiles, source_for_attribution)
        if primary["profile"] != id_source(exercise_id):
            raise ValueError(f"Canonical ID origin mismatch for {exercise_id}")
        aliases = [source_reference(alias, profiles, source_for_attribution) for alias in item.get("source_aliases", [])]
        records[exercise_id] = {
            "name": item["name"],
            "aliases": item["aliases"],
            "equipment": item["equipment"],
            "equipment_group": item["equipment_group"],
            "difficulty": item["difficulty"],
            "difficulty_evidence": item.get("difficulty_evidence"),
            "primary_source": primary,
            "merged_source_records": aliases,
        }
        if form := item.get("form_evidence"):
            records[exercise_id]["form_evidence"] = form
        if credit := item.get("additional_attribution"):
            records[exercise_id]["additional_attribution"] = credit
        profiles[primary["profile"]]["primary_ids"].append(exercise_id)
        for alias in aliases:
            key = alias["profile"]
            previous_id = f"oedb-{alias['id']}" if key == "openexercisedb" else stable_id(key, alias["id"])
            if previous_id in alias_records:
                raise ValueError(f"Duplicated merged source record {previous_id}")
            alias_records[previous_id] = (exercise_id, alias)
            profiles[key]["source_aliases"].append({"source_id": alias["id"], "target": exercise_id, "redirect_id": previous_id})

    redirects = {}
    for old_id, target in sorted(catalog["redirects"].items()):
        if old_id in records or target not in records:
            raise ValueError(f"Unexpected redirect relationship {old_id} -> {target}")
        key = id_source(old_id)
        redirects[old_id] = {"origin_profile": key, "target": target}
        if old_id in alias_records:
            credited_target, reference = alias_records[old_id]
            if credited_target != target:
                raise ValueError(f"Redirect target disagrees with source alias for {old_id}")
            redirects[old_id]["source_record"] = reference
        if key in profiles:
            profiles[key]["historical_redirects"].append(old_id)
    if not alias_records.keys() <= redirects.keys():
        raise ValueError("Every merged source record must have a historical redirect")
    retired = {}
    for old_id, title in sorted(catalog["retired"].items()):
        if old_id in records or old_id in redirects:
            raise ValueError(f"Retired record still present on disk as active or redirected: {old_id}")
        key = id_source(old_id)
        retired[old_id] = {"origin_profile": key, "historical_name": title}
        if key in profiles:
            profiles[key]["retired_ids"].append(old_id)
    for profile in profiles.values():
        levels = Counter(records[exercise_id]["difficulty"] for exercise_id in profile["primary_ids"])
        profile["difficulty_counts"] = dict(levels)
        profile["rated_count"] = sum(levels[level] for level in RATED_LEVELS)
        profile["primary_count"] = len(profile["primary_ids"])
        profile["alias_count"] = len(profile["source_aliases"])
        if profile["primary_count"] != profile["outcomes"]["added"] or profile["alias_count"] != profile["outcomes"]["merged"]:
            raise ValueError(f"Catalog source outcomes disagree with inventory for {profile['key']}")
    expected = catalog["counts"]
    if (len(records), len(redirects), len(retired)) != (expected["active"], expected["redirects"], expected["retired"]):
        raise ValueError("Catalog counts disagree with the active and historical inventory")
    return profiles, records, redirects, retired


def repository_url(url):
    parts = urlsplit(url)
    host = parts.hostname or ""
    path = parts.path.strip("/").split("/")
    if host in {"github.com", "raw.githubusercontent.com", "codeload.github.com"} and len(path) >= 2:
        owner, repository = (name.casefold() for name in path[:2])
        return "github.com", (owner, repository.removesuffix(".git"))
    return host, ()


def projection(profiles, records, redirects, retired, removed_profiles=(), removed_primary_ids=(), *,
               removed_difficulty_sources=()):
    excluded = set(removed_profiles)
    removed_ids = set(removed_primary_ids)
    if not removed_ids <= records.keys():
        raise ValueError("Unknown canonical ID in source removal scenario")
    removed_ids.update(exercise_id for key in excluded for exercise_id in profiles[key]["primary_ids"])
    retained_ids = sorted(records.keys() - removed_ids)
    source_repos = {repository_url(profiles[profile]["attribution"]) for profile in excluded}
    source_repos.update(map(repository_url, removed_difficulty_sources))
    source_repos.discard(("", ()))
    orphaned_grades = {}
    source_aliases_to_remove = {}
    for exercise_id in retained_ids:
        item = records[exercise_id]
        aliases = [alias for alias in item["merged_source_records"] if alias["profile"] in excluded]
        if aliases:
            source_aliases_to_remove[exercise_id] = aliases
        evidence = item["difficulty_evidence"]
        if evidence and item["difficulty"] in RATED_LEVELS and repository_url(evidence["url"]) in source_repos:
            orphaned_grades[exercise_id] = evidence
    alternative_sources = {}
    for exercise_id in sorted(removed_ids):
        surviving_aliases = [alias for alias in records[exercise_id]["merged_source_records"] if alias["profile"] not in excluded]
        if surviving_aliases:
            alternative_sources[exercise_id] = surviving_aliases
    target_redirects = sorted(key for key, redirect in redirects.items() if redirect["target"] in removed_ids)
    origin_redirects = sorted(
        key for key, redirect in redirects.items()
        if redirect["origin_profile"] in excluded and redirect["target"] not in removed_ids
    )
    current_grades = sum(records[exercise_id]["difficulty"] in RATED_LEVELS for exercise_id in retained_ids)
    return {
        "excluded_profiles": sorted(excluded),
        "excluded_difficulty_sources": sorted(removed_difficulty_sources),
        "removed_primary_count": len(removed_ids),
        "removed_primary_ids": sorted(removed_ids),
        "retained_active_count": len(retained_ids),
        "retained_rated_before_evidence_review": current_grades,
        "retained_rated_excluding_removed_source_evidence": current_grades - len(orphaned_grades),
        "surviving_ids_with_removed_difficulty_evidence": orphaned_grades,
        "surviving_ids_with_removed_source_aliases": source_aliases_to_remove,
        "removed_alias_references_on_survivors": sum(map(len, source_aliases_to_remove.values())),
        "removed_ids_with_alternative_alias_evidence_to_review": alternative_sources,
        "redirects_to_removed_targets": target_redirects,
        "redirects_with_excluded_origin_and_surviving_target": origin_redirects,
        "retired_keys_with_excluded_origin": [key for key, old in retired.items() if old["origin_profile"] in excluded],
        "retained_original_fitnesslog_ids": sorted(set(profiles["fitnesslog"]["primary_ids"]) - removed_ids),
    }


def verified_bytes(path, expected):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Snapshot checksum mismatch for {path.name}")
    return data


def wger_lineage(path, records, retired):
    data = verified_bytes(path, WGER_SNAPSHOT_SHA256)
    snapshot = json.loads(gzip.decompress(data))["data"]
    by_id = {str(row["id"]): row for row in snapshot["exerciseinfo"]}
    english = next(language["id"] for language in snapshot["language"] if language["short_name"] == "en")

    def credit(source, include_record=False):
        author = (source.get("license_author") or "").strip()
        domain = urlsplit(author).hostname if author.startswith(("http://", "https://")) else None
        status = "external_website" if domain else "author_field_present" if author else "author_field_missing"
        result = {"upstream_license": source["license"]["short_name"], "author_field": status}
        if domain:
            result["author_field_host"] = domain
        if domain or include_record:
            result.update(
                source_record_url=f"https://wger.de/api/v2/exerciseinfo/{source['id']}/",
                english_translations=[
                    {
                        "id": translation["id"],
                        "credit_matches_base_exercise": translation.get("license_author") == source["license_author"],
                        "has_separate_derivative_source": bool(translation.get("license_derivative_source_url")),
                    }
                    for translation in source["translations"] if translation["language"] == english
                ],
                upstream_image_count=len(source["images"]),
                upstream_video_count=len(source["videos"]),
            )
        return result

    rows = {}
    for exercise_id, item in records.items():
        reference = item["primary_source"]
        if reference["profile"] != "openexercisedb":
            continue
        rows[exercise_id] = credit(by_id[reference["id"]])
    historical_rows = {
        exercise_id: credit(by_id[source_id], include_record=True)
        for exercise_id, item in retired.items()
        if item["origin_profile"] == "openexercisedb" and (source_id := exercise_id.removeprefix("oedb-")) in by_id
    }
    return {
        "snapshot_sha256": WGER_SNAPSHOT_SHA256,
        "primary_ids_matched": len(rows),
        "licenses": dict(Counter(item["upstream_license"] for item in rows.values())),
        "author_field_counts": dict(Counter(item["author_field"] for item in rows.values())),
        "rows": rows,
        "historical_rows": historical_rows,
    }


def open_activity_lineage(path, profile, records):
    data = verified_bytes(path, profile["upstream_sha256"])
    identifiers = {item["source_id"]: "merged" for item in profile["source_aliases"]}
    for exercise_id in profile["primary_ids"]:
        identifiers[records[exercise_id]["primary_source"]["id"]] = "primary"
    rows = {}
    with tarfile.open(fileobj=BytesIO(data), mode="r:gz") as archive:
        for member in archive:
            if not member.isfile() or not member.name.endswith(".yaml") or "/exercises/" not in member.name:
                continue
            document = archive.extractfile(member).read().decode("utf-8")
            origin_match = re.search(r"^id: ([^\r\n]+)", document, flags=re.MULTILINE)
            if not origin_match:
                continue
            origin = origin_match[1].strip().strip("\"'")
            if origin not in identifiers:
                continue
            if origin in rows:
                raise ValueError(f"Duplicate Open Activity ID {origin}")
            # This scan targets the exact YAML layout of the verified upstream tarball.
            provenance = re.search(r"^provenance:\n((?: +[^\n]*\n)+)", document, flags=re.MULTILINE)
            content = provenance[1] if provenance else ""
            citation_urls = re.findall(r"https?://[^\s]+", content)
            contributor_count = re.search(r"^  contributorCount: (\d+)$", content, flags=re.MULTILINE)
            review_count = re.search(r"^  reviewCount: (\d+)$", content, flags=re.MULTILINE)
            rows[origin] = {
                "catalog_role": identifiers[origin],
                "upstream_path": member.name.split("/", 1)[1],
                "provenance_block": bool(provenance),
                "provenance_keys": re.findall(r"^  ([a-zA-Z]+):", content, flags=re.MULTILINE),
                "citation_urls": citation_urls,
                "contributor_count": int(contributor_count[1]) if contributor_count else None,
                "review_count": int(review_count[1]) if review_count else None,
            }
    if rows.keys() != identifiers.keys():
        raise ValueError(f"Open Activity upstream records missing: {sorted(identifiers.keys() - rows.keys())}")
    return {
        "snapshot_sha256": profile["upstream_sha256"],
        "ids_matched": len(rows),
        "citation_url_count": sum(len(item["citation_urls"]) for item in rows.values()),
        "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=CATALOG, help="audit a specified current or historical catalog")
    parser.add_argument("--wger-snapshot", type=Path, help="audit the optional pinned wger snapshot")
    parser.add_argument("--feeel-archive", type=Path, help="verify the pinned Feeel English credits against both original sources")
    parser.add_argument("--open-activity-archive", type=Path, help="audit the optional pinned upstream exercise YAML")
    parser.add_argument("--openbody-registry", type=Path, help="check the pinned complete OpenBody registry JSON")
    parser.add_argument("--openbody-worklist", type=Path, help="check the published OpenBody Free Exercise DB crosswalk")
    parser.add_argument("--openbody-free-exercise-db", type=Path, help="check the worklist and ratings against pinned upstream JSON")
    parser.add_argument("--openbody-wrkout-archive", type=Path, help="verify the earlier wrkout JSON metadata from its pinned archive")
    parser.add_argument("--openbody-initial-wrkout-archive", type=Path, help="compare the earliest public wrkout JSON metadata")
    parser.add_argument("--openyoga-archive", type=Path, help="audit the pinned Open Yoga Poses source archive")
    parser.add_argument("--openyoga-first-catalog", type=Path, help="check the first public Open Yoga Poses catalog JSON")
    parser.add_argument("--workoutdb-export", type=Path, help="audit the pinned Workout Database distribution JSON")
    parser.add_argument("--workoutdb-legacy-archive", type=Path, help="check the publisher's first revision and legacy records")
    parser.add_argument("--workoutdb-free-exercise-db", type=Path, help="check referenced IDs against pinned Free Exercise DB JSON")
    parser.add_argument("--workoutdb-fruitautomaat-archive", type=Path, help="verify the earlier Fruitautomaat legacy inputs")
    parser.add_argument("--workoutdb-field-origins", action="store_true", help="review the retained fields on active legacy records")
    parser.add_argument("--workoutdb-clearances", type=Path, help="check reviewer decisions and their local evidence files")
    parser.add_argument("--workoutdb-replacement-baseline", type=Path,
                        help="compare retained logging and source removal against an earlier catalog")
    args = parser.parse_args()
    if args.feeel_archive and not args.wger_snapshot:
        parser.error("--feeel-archive also requires --wger-snapshot")
    openbody_inputs = (args.openbody_registry, args.openbody_worklist, args.openbody_free_exercise_db)
    if (any(openbody_inputs) or args.openbody_wrkout_archive) and not all(openbody_inputs):
        parser.error("the OpenBody lineage check requires --openbody-registry, --openbody-worklist and --openbody-free-exercise-db")
    if args.openbody_initial_wrkout_archive and not args.openbody_wrkout_archive:
        parser.error("--openbody-initial-wrkout-archive also requires --openbody-wrkout-archive")
    if bool(args.openyoga_archive) != bool(args.openyoga_first_catalog):
        parser.error("the Open Yoga Poses lineage check requires both --openyoga inputs")
    workoutdb_inputs = (args.workoutdb_export, args.workoutdb_legacy_archive, args.workoutdb_free_exercise_db)
    if (any(workoutdb_inputs) or args.workoutdb_fruitautomaat_archive) and not all(workoutdb_inputs):
        parser.error("the Workout Database lineage check requires all three --workoutdb inputs")

    if args.workoutdb_field_origins and not (all(workoutdb_inputs) and args.workoutdb_fruitautomaat_archive):
        parser.error("--workoutdb-field-origins requires all four pinned Workout Database inputs")
    if args.workoutdb_clearances and not args.workoutdb_field_origins:
        parser.error("--workoutdb-clearances requires --workoutdb-field-origins")

    data = args.catalog.read_bytes()
    catalog = json.loads(data)
    profiles, records, redirects, retired = inventory(catalog)
    cuts = {key: {key} for key in sorted(profiles)}
    has_activity = "openactivity" in profiles
    if has_activity:
        cuts["openactivity-and-openexercisedb"] = {"openactivity", "openexercisedb"}
    report = {
        "catalog_sha256": hashlib.sha256(data).hexdigest(),
        "catalog_license": catalog["dataset_license"],
        "catalog_counts": catalog["counts"],
        "sources": profiles,
        "rows": records,
        "redirects": redirects,
        "retired": retired,
        "source_removal_projections": {
            name: projection(profiles, records, redirects, retired, removed_profiles=excluded)
            for name, excluded in cuts.items()
        },
    }
    difficulty_sources = {"pocket-yoga": "https://www.pocketyoga.com/"}
    if crosswalk := catalog.get("difficulty_review", {}).get("crosswalk_source"):
        difficulty_sources["free-exercise-db"] = crosswalk["url"]
    for name, url in difficulty_sources.items():
        report["source_removal_projections"][f"{name}-difficulty-evidence"] = projection(
            profiles, records, redirects, retired, removed_difficulty_sources=(url,),
        )
    if args.wger_snapshot:
        lineage = wger_lineage(args.wger_snapshot, records, retired)
        report["wger_lineage"] = lineage
        websites = {key for key, row in lineage["rows"].items() if row["author_field"] == "external_website"}
        missing_or_websites = {key for key, row in lineage["rows"].items() if row["author_field"] != "author_field_present"}
        profiles_to_remove = ((), ("openactivity",)) if has_activity else ((),)
        for key, flagged_ids in (("website-credit", websites), ("missing-or-website-credit", missing_or_websites)):
            for excluded in profiles_to_remove:
                name = "openactivity-and-wger-" + key if excluded else "wger-" + key
                report["source_removal_projections"][name] = projection(
                    profiles, records, redirects, retired, removed_profiles=excluded, removed_primary_ids=flagged_ids,
                )
    if args.open_activity_archive:
        if not has_activity:
            parser.error("--open-activity-archive requires a historical catalog with an Open Activity source")
        report["open_activity_lineage"] = open_activity_lineage(args.open_activity_archive, profiles["openactivity"], records)
    if all(openbody_inputs):
        profile = profiles.get("openbody", {})
        reviewed = SOURCE_PROFILES["openbody"]
        if any(profile.get(key) != reviewed[key] for key in ("revision", "upstream_sha256", "snapshot_sha256")):
            parser.error("the OpenBody lineage check requires the currently reviewed source snapshot")
        try:
            report["openbody_lineage"] = openbody_lineage.audit(
                profile, records, load_source(reviewed), load_source(OPENBODY_FREE_CROSSWALK),
                [*load_source(FREE_EXERCISE_DB), *load_source(FREE_EXERCISE_DB_ADDITIONS)],
                *(path.read_bytes() for path in openbody_inputs),
                wrkout_archive=args.openbody_wrkout_archive,
                wrkout_initial_archive=args.openbody_initial_wrkout_archive,
            )
        except (OSError, ValueError, KeyError, tarfile.TarError) as error:
            parser.error(str(error))
    if args.openyoga_archive:
        profile = profiles.get("openyoga", {})
        reviewed = SOURCE_PROFILES["openyoga"]
        if any(profile.get(key) != reviewed[key] for key in ("revision", "upstream_sha256", "snapshot_sha256")):
            parser.error("the Open Yoga Poses lineage check requires the currently reviewed source snapshot")
        try:
            report["openyoga_lineage"] = openyoga_lineage.audit(
                profile, records, load_source(reviewed),
                verified_bytes(args.openyoga_archive, openyoga_lineage.ARCHIVE_SHA256),
                verified_bytes(args.openyoga_first_catalog, openyoga_lineage.FIRST_CATALOG_SHA256),
            )
        except (OSError, ValueError, KeyError, tarfile.TarError) as error:
            parser.error(str(error))
    if args.workoutdb_replacement_baseline:
        reviewed = SOURCE_PROFILES["workoutdb"]
        if profiles.get("workoutdb", {}).get("snapshot_sha256") != reviewed["snapshot_sha256"]:
            parser.error("the replacement check requires the currently reviewed Workout Database snapshot")
        try:
            baseline = args.workoutdb_replacement_baseline.read_bytes()
            report["workoutdb_replacements"] = {
                "baseline_sha256": hashlib.sha256(baseline).hexdigest(),
                **workoutdb_lineage.audit_replacements(json.loads(baseline), catalog, load_source(reviewed)),
            }
        except (OSError, ValueError, KeyError) as error:
            parser.error(str(error))
    if all(workoutdb_inputs):
        if "workoutdb" not in profiles:
            parser.error("the Workout Database lineage check requires a catalog that includes that source")
        profile = profiles["workoutdb"]
        reviewed = SOURCE_PROFILES["workoutdb"]
        if args.workoutdb_field_origins and any(
            profile.get(key) != reviewed[key] for key in ("revision", "upstream_sha256", "snapshot_sha256")
        ):
            parser.error("the Workout Database field-origin check requires the currently reviewed source snapshot")
        try:
            report["workoutdb_lineage"] = workoutdb_lineage.audit(
                profile, records, verified_bytes(args.workoutdb_export, profile["upstream_sha256"]),
                verified_bytes(args.workoutdb_legacy_archive, workoutdb_lineage.LEGACY_ARCHIVE_SHA256),
                verified_bytes(args.workoutdb_free_exercise_db, workoutdb_lineage.FREE_EXPORT_SHA256),
                fruitautomaat_data=verified_bytes(args.workoutdb_fruitautomaat_archive,
                                                workoutdb_lineage.FRUITAUTOMAAT_ARCHIVE_SHA256)
                if args.workoutdb_fruitautomaat_archive else None,
                catalog_entries=catalog["exercises"] if args.workoutdb_field_origins else None,
                reviewed_snapshot=load_source(reviewed) if args.workoutdb_field_origins else None,
                clearance_path=args.workoutdb_clearances,
            )
        except (OSError, ValueError, KeyError, tarfile.TarError) as error:
            parser.error(str(error))
    if args.feeel_archive:
        try:
            report["feeel_origin_verification"] = verify_original_records(FEEEL_CREDITS.read_bytes(), args.feeel_archive,
                                                                         args.wger_snapshot)
        except (OSError, ValueError, KeyError, tarfile.TarError) as error:
            parser.error(str(error))
        credited = set(report["feeel_origin_verification"]["exercise_ids"])
        report["wger_lineage"]["unresolved_primary_author_ids"] = sorted(missing_or_websites - credited)
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
