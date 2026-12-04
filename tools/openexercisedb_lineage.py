#!/usr/bin/env python3
"""Verify OpenExerciseDB title credits and compatibility keys from pinned sources."""

import argparse
from collections import Counter
from contextlib import closing
import gzip
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import sqlite3
import tarfile
from textwrap import fill

if __package__:
    from .import_catalog import ATTRIBUTION_URL, CATALOG, MERGED_INTO, ROOT, SNAPSHOT, SOURCE_REVISION, decode_source
else:
    from import_catalog import ATTRIBUTION_URL, CATALOG, MERGED_INTO, ROOT, SNAPSHOT, SOURCE_REVISION, decode_source


ARCHIVE_SHA256 = "4311ecbc059341f89c86ffec5a21e655c221880b78db0dc6085a4b8270871c4d"
ATTRIBUTION_SHA256 = "46de6b273232fb87221cfba35013b359c8516eac9679ef02bf83982553178a2f"
WGER_ARCHIVE_SHA256 = "01829dce280837646b953a00349ddf6580521a3444c7d616807474bd8c54bc90"
ATTRIBUTION_PATH = "docs/catalog/openexercisedb-attribution.md"
HISTORICAL_AUTHORS_PATH = "tools/catalog-sources/wger-historical-title-authors.json"
WGER_SNAPSHOT_PATH = "snapshot/wger-2026-09-02.json.gz"
WGER_SNAPSHOT_URL = f"https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/{SOURCE_REVISION}/{WGER_SNAPSHOT_PATH}"
WGER_FIXTURE_REVISION = "dd225d82d2da618f22787ce1861270523fe82317"
WGER_FIXTURE_SHA256 = "8dbdc6d6a60cdca48e29a6c5c71eaf297d02814da78e0cda395def923400f24e"
WGER_FIXTURE_URL = f"https://github.com/wger-project/wger/blob/{WGER_FIXTURE_REVISION}/"
WGER_TRANSLATIONS = "wger/exercises/fixtures/translations.json"
WGER_LICENSES = {"CC-BY-SA 3": "CC-BY-SA-3.0", "CC-BY-SA 4": "CC-BY-SA-4.0", "CC0": "CC0-1.0"}
COMPATIBILITY_CREDITS_PATH = "tools/catalog-sources/wger-compatibility-title-credits.json"
COMPATIBILITY_CREDITS_SHA256 = "a5f3ad104add64364eaaccc54f73b6cf1773bdcf4f6242182081fcf78dd69121"
RECOVERY_REVISION = "cf0a8fc360f52645aee032c51b547a7bbb591231"
RECOVERY_ARCHIVE_SHA256 = "06c0855bde21933ae26fb60f3857a603f821b2b6a4ee4c13b4c986ab841ef2e9"
LEGACY_DATABASE_SHA256 = "71029bf95d811830219493d0401b1e8594aaf1dd775799d137642fc97ffc32f9"
RENAMED_CREDITS_PATH = "tools/catalog-sources/wger-renamed-title-credits.json"
RENAMED_CREDITS_SHA256 = "fb54f95ec8e7407deb7564657bc762f104a0b19036112e288f87b7eafffcd16f"
EMAIL = re.compile(r"^(?P<local>[^@\s]+)@[^@\s]+\.[^@\s]+$")
SOURCE_REFERENCE = re.compile(r"https?://", re.IGNORECASE)
OPAQUE_COMPOUND = re.compile(r"[A-Za-z0-9]{24,}")


def verify_checksum(data, expected, label):
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"{label} differs from the pinned source.")


def public_author(author):
    value = (author or "").removesuffix(" (imported from Feeel)").strip()
    email = EMAIL.fullmatch(value)
    return email["local"] if email else value


def declared_credits(attribution):
    return {
        match.group(1).removeprefix("<").removesuffix(">")
        for line in attribution.decode("utf-8").splitlines()
        if (match := re.fullmatch(r"- (.+) \([0-9]+\)", line))
    }


def label_kind(label):
    if SOURCE_REFERENCE.match(label):
        return "website"
    if "/" in label and OPAQUE_COMPOUND.search(label):
        return "opaque_compound"
    return "named"


def historical_author_manifest(report):
    labels = {
        author for row in report["retained_title_prior_author_records"]
        for author in row["prior_license_authors"]
    }
    return {
        "wger_snapshot_sha256": WGER_ARCHIVE_SHA256,
        "authors": sorted(labels, key=lambda author: (author.casefold(), author)),
        "archived_title_credits": report["archived_title_credits"],
    }


def historical_author_notice(manifest):
    authors = manifest["authors"]
    archived = manifest["archived_title_credits"]
    if (set(manifest) != {"wger_snapshot_sha256", "authors", "archived_title_credits"} or
            manifest["wger_snapshot_sha256"] != WGER_ARCHIVE_SHA256 or
            not isinstance(authors, list) or not authors or any(
                not isinstance(author, str) or not author or not author.isprintable()
                or public_author(author) != author or label_kind(author) != "named" for author in authors
            ) or authors != sorted(set(authors), key=lambda author: (author.casefold(), author))):
        raise ValueError("Invalid reviewed wger historical title author manifest.")
    if (not isinstance(archived, list) or any(
        not isinstance(row, dict) or set(row) != {"id", "translation_id", "author", "license"}
        or not isinstance(row["id"], str) or not re.fullmatch(r"oedb-[0-9]{1,12}", row["id"])
        or type(row["translation_id"]) is not int or row["translation_id"] < 1
        or not isinstance(row["author"], str) or not row["author"].isprintable()
        or public_author(row["author"]) != row["author"] or label_kind(row["author"]) != "named"
        or row["license"] not in WGER_LICENSES.values() for row in archived
    )):
        raise ValueError("Invalid reviewed wger archived title credits.")
    notice = (
        "wger historical license authors for retained localized titles\n"
        "Earlier versions of these titles identify the following license-author\n"
        "labels in the frozen wger export. Author history is separate from the\n"
        "credits for current wording and media. The snapshot also retains prior\n"
        "source references in their original context.\n"
        + fill(", ".join(authors) + ".", width=74) + "\n" + WGER_SNAPSHOT_URL
    )
    return "\n".join([
        notice, "", "wger credits for archived titles in the frozen export",
        "Fitness Log retains these short English names for workout history.",
        *(f"{row['id']} · {row['author']} · {row['license']}" for row in archived),
        WGER_SNAPSHOT_URL,
    ])


def compatibility_author_notice(manifest):
    credits = [
        f"{row['id']} · {row['author']} · {row['license']}"
        for row in manifest["credits"]
    ]
    return "\n".join([
        "wger credits for exact historical exercise names",
        "The June 2026 wger fixtures credit these matching English title",
        "records. Fitness Log retains the short labels for workout history.",
        *credits,
        WGER_FIXTURE_URL + WGER_TRANSLATIONS,
        "https://creativecommons.org/licenses/by-sa/3.0/",
        "https://creativecommons.org/licenses/by-sa/4.0/",
    ])


def renamed_author_notice(manifest):
    credits = [f"{row['id']} · {row['author']} · {row['license']}" for row in manifest["credits"]]
    return "\n".join([
        "wger source-title credits for later OpenExerciseDB names",
        "OpenExerciseDB edited these names after recovery. The June wger",
        "fixtures identify the authors of the earlier English title records.",
        *credits,
        WGER_FIXTURE_URL + WGER_TRANSLATIONS,
        "https://creativecommons.org/licenses/by-sa/4.0/",
    ])


def verify_release_notices(attribution, manifest_data, compatibility_data, notice):
    verify_checksum(attribution, ATTRIBUTION_SHA256, "Shipped OpenExerciseDB attribution")
    if historical_author_notice(json.loads(manifest_data)).encode("utf-8") not in notice:
        raise ValueError("Catalog notice differs from the reviewed wger historical title authors.")
    verify_checksum(compatibility_data, COMPATIBILITY_CREDITS_SHA256, "Shipped wger compatibility title credits")
    if compatibility_author_notice(json.loads(compatibility_data)).encode("utf-8") not in notice:
        raise ValueError("Catalog notice differs from the reviewed wger compatibility title credits.")


def verify_renamed_release_notice(renamed_data, notice):
    verify_checksum(renamed_data, RENAMED_CREDITS_SHA256, "Shipped wger credits for renamed titles")
    if renamed_author_notice(json.loads(renamed_data)).encode("utf-8") not in notice:
        raise ValueError("Catalog notice differs from the reviewed wger source-title credits.")


def openexercise_entries(catalog):
    mapped = {}
    for row in catalog["exercises"]:
        links = (("primary", row["source"]), *(("merged", item) for item in row.get("source_aliases", [])))
        for role, link in links:
            if link.get("attribution") == ATTRIBUTION_URL:
                identifier = link["id"]
                if identifier in mapped:
                    raise ValueError(f"OpenExerciseDB record used more than once: {identifier}")
                mapped[identifier] = (role, row)
    return mapped


def retained_prior_authors(wger_translation, title, labels, attribution, current_credits):
    if title != wger_translation["name"] or title not in labels:
        return []
    return sorted(
        {public_author(value) for value in wger_translation.get("author_history") or []}
        - attribution - current_credits - {""}
    )


def archived_title_credits(retired, wger_records, english_language, licenses, credit_labels):
    credits = []
    for identity, title in sorted(retired.items()):
        if not re.fullmatch(r"oedb-[0-9]{1,12}", identity):
            continue
        record = wger_records.get(identity.removeprefix("oedb-"), {})
        for translation in sorted(record.get("translations", []), key=lambda row: row["id"]):
            if translation["language"] != english_language or translation["name"] != title:
                continue
            names = {public_author(translation.get("license_author"))}
            names.update(public_author(value) for value in translation.get("author_history") or [])
            for name in sorted(names - credit_labels - {"", "wger.de"}):
                if label_kind(name) == "named":
                    credits.append({"id": identity, "translation_id": translation["id"], "author": name,
                                    "license": licenses[translation["license"]]})
    return credits


def audit_projection(catalog, projected, read_yaml, wger, credit_labels):
    runtime = openexercise_entries(catalog)
    if not runtime.keys() <= {row["id"] for row in projected if row["status"] == "active"}:
        raise ValueError("An active catalog reference is outside the reviewed OpenExerciseDB selection.")
    wger_records = {str(row["id"]): row for row in wger["exerciseinfo"]}
    wger_languages = {row["short_name"]: row["id"] for row in wger["language"]}
    registry = read_yaml("data/published_ids.yaml")["ids"]
    status_counts = Counter()
    titles_by_locale = Counter()
    declared_title_credit_counts = Counter()
    other_historical_references = Counter()
    recovered_by_release = Counter()
    compatibility = []
    historical_credits = []

    for row in projected:
        identifier, status = row["id"], row["status"]
        structure = read_yaml(f"data/exercises/{identifier}.yaml")
        if structure["id"] != identifier or structure["status"] != status:
            raise ValueError(f"OpenExerciseDB status or ID mismatch at {identifier}.")
        status_counts[status] += 1
        if status != "active":
            key = f"oedb-{identifier}"
            if status == "merged":
                target = structure["merged_into"]
                if MERGED_INTO[identifier] != target or catalog["redirects"].get(key) != f"oedb-{target}":
                    raise ValueError(f"OpenExerciseDB compatibility redirect mismatch at {identifier}.")
            elif (catalog["retired"].get(key) != row["name"] or
                  read_yaml(f"data/i18n/en/{identifier}.yaml")["name"] != row["name"]):
                raise ValueError(f"OpenExerciseDB historical name mismatch at {identifier}.")
            first_release = registry[identifier]
            has_frozen_record = identifier in wger_records
            if not has_frozen_record:
                note = structure["provenance"]["upstream"]["note"]
                if (structure["upstream"]["source"] != "wger" or structure["upstream"]["source_id"] != identifier
                        or structure["upstream"]["license_author"] is not None
                        or structure["upstream"]["license"] != "CC-BY-SA-4.0"
                        or not note.startswith(("License unrecoverable:", "License not recoverable:"))):
                    raise ValueError(f"Unverified recovery status for OpenExerciseDB ID {identifier}.")
                recovered_by_release[first_release] += 1
            compatibility.append({"id": key, "status": status, "first_known_release": first_release,
                                  "frozen_wger_record": has_frozen_record})
            continue

        base_credit = public_author(structure["upstream"].get("license_author"))
        if base_credit and base_credit not in credit_labels:
            raise ValueError(f"Missing declared base credit at OpenExerciseDB ID {identifier}.")
        role, current = runtime.get(identifier, ("authoring-only", None))
        original = wger_records[identifier]
        translations = {(str(item["id"]), item["language"]): item for item in original["translations"]}
        labels = {current["name"], *current["aliases"]} if current else set()
        record_credits = set(current.get("additional_attribution", {}).get("contributors", [])) if current else set()
        for locale, title in row["names"].items():
            translation = read_yaml(f"data/i18n/{locale}/{identifier}.yaml")
            if (translation["exercise_id"], translation["language"], translation["name"]) != (identifier, locale, title):
                raise ValueError(f"OpenExerciseDB localized title mismatch at {identifier}/{locale}.")
            titles_by_locale[locale] += 1
            upstream = translation.get("upstream", {})
            author = public_author(upstream.get("license_author"))
            if author and author not in credit_labels:
                raise ValueError(f"Missing declared translation credit at {identifier}/{locale}.")
            declared_title_credit_counts["supplied" if author else "blank"] += 1
            native = translations.get((upstream.get("source_id"), wger_languages.get(locale)))
            if native and (credits := retained_prior_authors(native, title, labels, credit_labels, record_credits)):
                authors = []
                for label in credits:
                    kind = label_kind(label)
                    if kind == "named":
                        authors.append(label)
                    else:
                        other_historical_references[kind] += 1
                if authors:
                    historical_credits.append({"source_id": identifier, "locale": locale,
                                               "wger_translation_id": str(native["id"]), "role": role,
                                               "prior_license_authors": authors})
    return {
        "projected_status_counts": dict(status_counts),
        "localized_title_counts": dict(titles_by_locale),
        "declared_localized_title_credits": dict(declared_title_credit_counts),
        "active_reference_counts": dict(Counter(role for role, _ in runtime.values())),
        "compatibility_records": compatibility,
        "compatibility_recoveries_by_first_known_release": dict(recovered_by_release),
        "retained_title_prior_author_records": historical_credits,
        "other_retained_title_prior_references": dict(other_historical_references),
        "archived_title_credits": archived_title_credits(
            catalog["retired"], wger_records, wger_languages["en"],
            {row["id"]: WGER_LICENSES[row["short_name"]] for row in wger["license"] if row["short_name"] in WGER_LICENSES},
            credit_labels,
        ),
    }


def compare_compatibility_fixture(retired, compatibility, bases, translations, licenses):
    checked = []
    for row in compatibility:
        if row["frozen_wger_record"]:
            continue
        id_ = row["id"]
        base_id = int(id_.removeprefix("oedb-"))
        matched = {"id": id_, "status": row["status"], "has_wger_fixture": base_id in bases}
        checked.append(matched)
        if base_id not in bases:
            continue
        base = bases[base_id]
        matched["base_license"] = licenses[base["license"]]
        author = public_author(base.get("license_author"))
        matched["base_has_named_author"] = bool(author and label_kind(author) == "named" and author != "wger.de")
        if row["status"] == "deprecated" and base_id in translations:
            translation_id, translation = translations[base_id]
            matched["english_translation_id"] = translation_id
            matched["exact_english_title"] = translation["name"] == retired[id_]
            if matched["exact_english_title"]:
                author = public_author(translation.get("license_author"))
                if not author or label_kind(author) != "named" or author == "wger.de":
                    raise ValueError(f"Exact historical title without a named wger translation credit at {id_}.")
                matched["title_credit"] = {
                    "id": id_, "translation_id": translation_id, "author": author,
                    "license": licenses[translation["license"]],
                }
    return checked


def read_archive_member(archive, name):
    member = archive.getmember(name)
    if not member.isfile():
        raise ValueError(f"Expected a regular archive member at {name}.")
    with archive.extractfile(member) as content:
        return content.read()


def read_wger_compatibility_fixture(archive_data):
    verify_checksum(archive_data, WGER_FIXTURE_SHA256, "Official wger fixture archive")
    with tarfile.open(fileobj=BytesIO(gzip.decompress(archive_data)), mode="r:") as archive:
        def fixture(path):
            return json.loads(read_archive_member(archive, f"wger-{WGER_FIXTURE_REVISION}/{path}"))

        english = next(row["pk"] for row in fixture("wger/core/fixtures/languages.json")
                       if row["model"] == "core.language" and row["fields"]["short_name"] == "en")
        licenses = {row["pk"]: WGER_LICENSES[name] for row in fixture("wger/core/fixtures/licenses.json")
                    if row["model"] == "core.license" and (name := row["fields"]["short_name"]) in WGER_LICENSES}
        bases = {row["pk"]: row["fields"] for row in fixture("wger/exercises/fixtures/exercise-base-data.json")
                 if row["model"] == "exercises.exercise"}
        translated = {}
        for row in fixture(WGER_TRANSLATIONS):
            fields = row["fields"]
            if row["model"] == "exercises.translation" and fields["language"] == english:
                base_id = fields["exercise"]
                if base_id in translated:
                    raise ValueError(f"Multiple English fixture translations for wger ID {base_id}.")
                translated[base_id] = (row["pk"], fields)
    return bases, translated, licenses


def compare_legacy_compatibility(retired, compatibility, legacy_titles, read_recovered_title, wger_translations):
    records = []
    for row in compatibility:
        identifier = row["id"]
        source_id = identifier.removeprefix("oedb-")
        title = legacy_titles.get(source_id)
        recovery = read_recovered_title(source_id)
        if not title or (recovery.get("exercise_id"), recovery.get("language"), recovery.get("name")) != (
            source_id, "en", title,
        ):
            raise ValueError(f"First recovery title does not match the June catalog at {identifier}.")
        record = {"id": identifier, "status": row["status"]}
        if int(source_id) in wger_translations:
            _, translation = wger_translations[int(source_id)]
            record["legacy_matches_wger_english_title"] = title == translation["name"]
        if row["status"] == "deprecated":
            record["retained_title_edited_after_recovery"] = retired[identifier] != title
        records.append(record)
    return records


def renamed_credit_manifest(records, wger_translations, licenses):
    credits = []
    for row in records:
        if not (row.get("legacy_matches_wger_english_title") and row.get("retained_title_edited_after_recovery")):
            continue
        translation_id, translation = wger_translations[int(row["id"].removeprefix("oedb-"))]
        author = public_author(translation.get("license_author"))
        if author and label_kind(author) == "named" and author != "wger.de":
            credits.append({"id": row["id"], "translation_id": translation_id,
                            "author": author, "license": licenses[translation["license"]]})
    return {"wger_fixture_revision": WGER_FIXTURE_REVISION, "recovery_revision": RECOVERY_REVISION,
            "legacy_db_sha256": LEGACY_DATABASE_SHA256,
            "credits": sorted(credits, key=lambda row: int(row["id"].removeprefix("oedb-")))}


def audit_legacy_recovery(retired, compatibility, legacy_data, recovery_data, translations):
    import yaml

    verify_checksum(legacy_data, LEGACY_DATABASE_SHA256, "Train Libre June catalog database")
    verify_checksum(recovery_data, RECOVERY_ARCHIVE_SHA256, "OpenExerciseDB first recovery archive")
    with closing(sqlite3.connect(":memory:")) as legacy:
        legacy.deserialize(legacy_data)
        legacy.execute("PRAGMA query_only=ON")
        legacy_titles = dict(legacy.execute("""
            SELECT e.id, t.name FROM exercises AS e
            JOIN exercise_translations AS t ON t.exercise_id = e.id
            WHERE t.id = e.id || '_en' AND t.language_code = 'en'
        """))
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    with tarfile.open(fileobj=BytesIO(recovery_data), mode="r:gz") as archive:
        def read_title(identifier):
            data = read_archive_member(archive, f"OpenExerciseDB-{RECOVERY_REVISION}/data/i18n/en/{identifier}.yaml")
            return yaml.load(data, Loader=loader)

        return compare_legacy_compatibility(retired, compatibility, legacy_titles, read_title, translations)


def compatibility_credit_manifest(rows):
    credits = sorted((row["title_credit"] for row in rows if "title_credit" in row),
                     key=lambda row: int(row["id"].removeprefix("oedb-")))
    return {"wger_fixture_revision": WGER_FIXTURE_REVISION, "credits": credits}


def audit(catalog, reduced_data, source_archive, shipped_attribution):
    try:
        import yaml
    except ImportError as error:
        raise ValueError("Use PyYAML 6.0.3 for this optional pinned-archive check.") from error
    verify_checksum(source_archive, ARCHIVE_SHA256, "OpenExerciseDB archive")
    verify_checksum(shipped_attribution, ATTRIBUTION_SHA256, "Shipped OpenExerciseDB attribution")
    projected = decode_source(gzip.decompress(reduced_data))
    prefix = f"OpenExerciseDB-{SOURCE_REVISION}/"
    # Decompress once to allow efficient indexed reads without extracting files.
    with tarfile.open(fileobj=BytesIO(gzip.decompress(source_archive)), mode="r:") as archive:
        def read(name):
            return read_archive_member(archive, prefix + name)

        if read("ATTRIBUTION.md") != shipped_attribution:
            raise ValueError("The packaged and archived upstream OpenExerciseDB attribution differ.")
        raw_wger = read(WGER_SNAPSHOT_PATH)
        verify_checksum(raw_wger, WGER_ARCHIVE_SHA256, "Frozen wger snapshot")
        wger = json.loads(gzip.decompress(raw_wger))["data"]
        loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
        report = audit_projection(catalog, projected, lambda path: yaml.load(read(path), Loader=loader),
                                  wger, declared_credits(shipped_attribution))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path, help="Local copy of the exact pinned OpenExerciseDB source tar")
    parser.add_argument("--wger-fixtures", type=Path, help="Local copy of the official pinned wger fixture archive")
    parser.add_argument("--legacy-db", type=Path, help="Pinned June 2026 Train Libre public exercise database")
    parser.add_argument("--recovery-archive", type=Path, help="Pinned first OpenExerciseDB compatibility recovery archive")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--print-manifest", action="store_true", help="Print the reviewed historical author summary instead")
    output.add_argument("--print-compatibility-manifest", action="store_true", help="Print the exact historical title credits instead")
    output.add_argument("--print-renamed-title-manifest", action="store_true", help="Print the source-title credits for changed historical names instead")
    args = parser.parse_args()
    if args.print_compatibility_manifest and not args.wger_fixtures:
        parser.error("--print-compatibility-manifest needs --wger-fixtures.")
    if (args.legacy_db or args.recovery_archive) and not (args.legacy_db and args.recovery_archive and args.wger_fixtures):
        parser.error("Legacy recovery comparison needs --legacy-db, --recovery-archive and --wger-fixtures.")
    if args.print_renamed_title_manifest and not args.legacy_db:
        parser.error("--print-renamed-title-manifest needs the legacy recovery comparison inputs.")
    try:
        catalog = json.loads(CATALOG.read_bytes())
        report = audit(catalog, SNAPSHOT.read_bytes(), args.archive.read_bytes(),
                       (ROOT / ATTRIBUTION_PATH).read_bytes())
        manifest = historical_author_manifest(report)
        if args.print_manifest:
            print(json.dumps(manifest, ensure_ascii=False, indent=2))
            return
        if json.loads((ROOT / HISTORICAL_AUTHORS_PATH).read_bytes()) != manifest:
            raise ValueError("Packaged historical title authors differ from the pinned-source audit.")
        if args.wger_fixtures:
            bases, translated, licenses = read_wger_compatibility_fixture(args.wger_fixtures.read_bytes())
            recovered = compare_compatibility_fixture(catalog["retired"], report["compatibility_records"], bases, translated, licenses)
            expected = compatibility_credit_manifest(recovered)
            if args.print_compatibility_manifest:
                print(json.dumps(expected, ensure_ascii=False, indent=2))
                return
            manifest_data = (ROOT / COMPATIBILITY_CREDITS_PATH).read_bytes()
            verify_checksum(manifest_data, COMPATIBILITY_CREDITS_SHA256, "Shipped wger compatibility title credits")
            if json.loads(manifest_data) != expected:
                raise ValueError("Packaged compatibility title credits differ from the pinned wger fixture audit.")
            report["wger_compatibility_fixture_records"] = recovered
            if args.legacy_db:
                records = audit_legacy_recovery(
                    catalog["retired"], report["compatibility_records"], args.legacy_db.read_bytes(),
                    args.recovery_archive.read_bytes(), translated,
                )
                renamed = renamed_credit_manifest(records, translated, licenses)
                if args.print_renamed_title_manifest:
                    print(json.dumps(renamed, ensure_ascii=False, indent=2))
                    return
                renamed_data = (ROOT / RENAMED_CREDITS_PATH).read_bytes()
                verify_checksum(renamed_data, RENAMED_CREDITS_SHA256, "Shipped wger credits for renamed titles")
                if json.loads(renamed_data) != renamed:
                    raise ValueError("Packaged source-title credits differ from the legacy recovery audit.")
                report["publisher_recovery_records"] = records
    except (OSError, ValueError, KeyError, sqlite3.Error, tarfile.TarError) as error:
        parser.error(str(error))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
