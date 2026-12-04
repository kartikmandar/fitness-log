"""Verify the OpenBody projection, upstream worklist, and catalog rating references."""

from collections import Counter, defaultdict
from hashlib import file_digest, sha256
import json
import re
import tarfile
from urllib.parse import unquote, urlsplit

if __package__:
    from .catalog_growth import FREE_EXERCISE_DB, FREE_EXERCISE_LEVEL, OPENBODY_FREE_CROSSWALK
    from .project_openbody_snapshot import project_snapshot
else:
    from catalog_growth import FREE_EXERCISE_DB, FREE_EXERCISE_LEVEL, OPENBODY_FREE_CROSSWALK
    from project_openbody_snapshot import project_snapshot


WORKLIST_FIELDS = {"canonical", "id", "name"}
RATING_FIELDS = {"id", "name", "category", "equipment", "level"}
WRKOUT_REVISION = "5994bea047eee4d39a2c0872be3dd8fdd258ba31"
WRKOUT_ARCHIVE_SHA256 = "2082c689130c6f4142a37f82d4565a98cb4c990467ec6fdc7d51250313c90e5f"
WRKOUT_INITIAL_REVISION = "cb0394de31dbf896311b02d792864d8b34ffaaf3"
WRKOUT_INITIAL_SHA256 = "df6b6a3e4fa4659ca905af33b3829dd06af91ea7bfea8b4ca77e00e2ab74d33c"


def index_rows(rows, label):
    indexed = {}
    for row in rows:
        key = row["id"]
        if not isinstance(key, str) or not key or key in indexed:
            raise ValueError(f"{label} needs unique nonempty IDs")
        indexed[key] = row
    return indexed


def join_worklist(registry, worklist, upstream):
    revision = FREE_EXERCISE_DB["revision"]
    if worklist["commit"] != revision or worklist["upstream"] != FREE_EXERCISE_DB["url"]:
        raise ValueError("The OpenBody worklist points to a different Free Exercise DB revision")
    mappings = index_rows(worklist["mappings"], "OpenBody worklist")
    if mappings.keys() != upstream.keys():
        raise ValueError("The OpenBody worklist and the pinned Free Exercise DB export have different IDs")
    parents = defaultdict(list)
    for identity, pair in mappings.items():
        if set(pair) != WORKLIST_FIELDS or pair["name"] != upstream[identity]["name"]:
            raise ValueError(f"OpenBody worklist fields disagree with the upstream seed for {identity}")
        canonical = pair["canonical"]
        if canonical is not None:
            if not isinstance(canonical, str) or canonical not in registry:
                raise ValueError(f"OpenBody worklist refers to an unknown canonical ID for {identity}")
            parents[canonical].append(identity)
    return mappings, parents


def free_exercise_db_id(url):
    parsed = urlsplit(url)
    parts = unquote(parsed.path).strip("/").split("/")
    if parsed.hostname not in {"github.com", "raw.githubusercontent.com", "codeload.github.com"}:
        return None
    if [part.casefold() for part in parts[:2]] != ["yuhonas", "free-exercise-db"]:
        return None
    revision = FREE_EXERCISE_DB["revision"]
    prefix = ["blob", revision, "exercises"] if parsed.hostname == "github.com" else [revision, "exercises"]
    if (parsed.scheme != "https" or parsed.hostname == "codeload.github.com" or parsed.query
            or parsed.fragment or parts[2:-1] != prefix
            or not parts[-1].endswith(".json")):
        raise ValueError("Free Exercise DB difficulty evidence needs an exact pinned exercise URL")
    return parts[-1].removesuffix(".json")


def check_ratings(selections, mappings, parents, upstream, references, records):
    reviewed = index_rows(selections, "Reviewed Free Exercise DB selections")
    for identity, selected in reviewed.items():
        parent = upstream.get(identity)
        canonical = selected["origin"]
        if (parent is None or any(parent[field] != selected[field] for field in RATING_FIELDS)
                or mappings[identity]["canonical"] != canonical or len(parents[canonical]) != 1):
            raise ValueError(f"Reviewed Free Exercise DB fields or one-to-one link disagree for {identity}")
    grade_rows = {}
    verified_selections = set()
    for exercise_id, exercise in records.items():
        evidence = exercise["difficulty_evidence"]
        if not evidence or (identity := free_exercise_db_id(evidence["url"])) is None:
            continue
        canonical = exercise["primary_source"]["id"]
        if (identity not in mappings or mappings[identity]["canonical"] != canonical
                or references.get(canonical) != {"role": "primary", "target": exercise_id}):
            raise ValueError(f"Free Exercise DB rating lacks its exact OpenBody lineage for {exercise_id}")
        upstream_level = upstream[identity]["level"]
        if exercise["difficulty"] != FREE_EXERCISE_LEVEL.get(upstream_level):
            raise ValueError(f"Free Exercise DB published grade disagrees for {exercise_id}")
        if evidence["basis"] == "reviewed-crosswalk":
            verified_selections.add(identity)
        grade_rows[exercise_id] = {"openbody_id": canonical, "free_exercise_db_id": identity,
                                   "published_grade": upstream_level, "basis": evidence["basis"]}
    if verified_selections != reviewed.keys():
        raise ValueError("Reviewed Free Exercise DB selections and runtime rating records disagree")
    return grade_rows


def source_payload(row):
    return {field: value for field, value in row.items() if field not in {"id", "images"}}


def match_predecessors(upstream, earlier):
    same = upstream.keys() & earlier.keys()
    for identity in same:
        if source_payload(upstream[identity]) != source_payload(earlier[identity]):
            raise ValueError(f"Free Exercise DB and wrkout source fields disagree for {identity}")
    earlier_by_payload = defaultdict(list)
    for identity in earlier.keys() - same:
        encoded = json.dumps(source_payload(earlier[identity]), sort_keys=True)
        earlier_by_payload[encoded].append(identity)
    renamed = {}
    used = set(same)
    for identity in upstream.keys() - same:
        encoded = json.dumps(source_payload(upstream[identity]), sort_keys=True)
        candidates = earlier_by_payload.get(encoded, [])
        if len(candidates) != 1 or candidates[0] in used:
            raise ValueError(f"No unique exact wrkout predecessor for the Free Exercise DB row {identity}")
        renamed[identity] = candidates[0]
        used.add(candidates[0])
    if used != earlier.keys():
        raise ValueError("The wrkout archive includes unmatched predecessor rows")
    return renamed


def wrkout_metadata(path, revision, archive_sha256):
    root = f"exercises.json-{revision}/"
    exercise = re.compile(re.escape(root) + r"exercises/([^/]+)/exercise\.json")
    earlier = {}
    notice_hashes = {}
    notice_names = {"LICENSE.md", "CONTRIBUTING.md", "README.md"}
    with path.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != archive_sha256:
            raise ValueError("wrkout archive differs from the pinned SHA-256")
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode="r|gz") as archive:
            for member in archive:
                match = exercise.fullmatch(member.name)
                name = member.name.removeprefix(root)
                if match is None and name not in notice_names:
                    continue
                if not member.isfile():
                    raise ValueError(f"Expected a regular wrkout file at {member.name}")
                contents = archive.extractfile(member).read()
                if match:
                    identity = match[1]
                    if identity in earlier:
                        raise ValueError(f"Duplicated wrkout exercise {identity}")
                    earlier[identity] = json.loads(contents)
                else:
                    notice_hashes[name] = sha256(contents).hexdigest()
    if notice_names != notice_hashes.keys():
        raise ValueError("Publisher notice files are missing from the wrkout archive")
    return earlier, notice_hashes


def compare_initial_wrkout(initial, later):
    if initial.keys() != later.keys():
        raise ValueError("Initial and later wrkout archives have different exercise IDs")
    revised_instructions = []
    for identity, entry in initial.items():
        adjusted = {**entry, "mechanic": entry["mechanicsType"]}
        del adjusted["mechanicsType"]
        subsequent = later[identity]
        if {k: v for k, v in adjusted.items() if k != "instructions"} != {
                k: v for k, v in subsequent.items() if k != "instructions"}:
            raise ValueError(f"An initial wrkout structured field disagrees for {identity}")
        if adjusted["instructions"] != subsequent["instructions"]:
            revised_instructions.append(identity)
    return sorted(revised_instructions)


def audit_predecessors(path, upstream, grade_rows, initial_archive=None):
    earlier, notice_hashes = wrkout_metadata(path, WRKOUT_REVISION, WRKOUT_ARCHIVE_SHA256)
    renamed = match_predecessors(upstream, earlier)
    report = {
        "revision": WRKOUT_REVISION,
        "archive_sha256": WRKOUT_ARCHIVE_SHA256,
        "publisher_files_sha256": notice_hashes,
        "matched_same_id": len(upstream) - len(renamed),
        "matched_renamed": len(renamed),
        "renamed_worklist_ids": dict(sorted(renamed.items())),
        "grade_references_with_renamed_id": sum(row["free_exercise_db_id"] in renamed for row in grade_rows.values()),
    }
    if initial_archive is not None:
        initial, initial_notices = wrkout_metadata(initial_archive, WRKOUT_INITIAL_REVISION, WRKOUT_INITIAL_SHA256)
        revised = compare_initial_wrkout(initial, earlier)
        report["initial_archive"] = {
            "revision": WRKOUT_INITIAL_REVISION,
            "archive_sha256": WRKOUT_INITIAL_SHA256,
            "publisher_files_sha256": initial_notices,
            "matching_structured_fields": len(initial),
            "instructions_revised_count": len(revised),
            "instructions_revised_ids": revised,
        }
    return report


def audit(profile, records, snapshot, crosswalk, selections, registry_data, crosswalk_data, upstream_data,
          wrkout_archive=None, wrkout_initial_archive=None):
    if json.loads(project_snapshot(registry_data)) != snapshot:
        raise ValueError("OpenBody registry differs from its reviewed authoring snapshot")
    if (sha256(crosswalk_data).hexdigest() != OPENBODY_FREE_CROSSWALK["snapshot_sha256"]
            or json.loads(crosswalk_data) != crosswalk):
        raise ValueError("OpenBody worklist differs from the exact published bytes")
    if sha256(upstream_data).hexdigest() != FREE_EXERCISE_DB["upstream_sha256"]:
        raise ValueError("Free Exercise DB export differs from the pinned SHA-256")
    registry = index_rows(snapshot, "OpenBody registry")
    upstream = index_rows(json.loads(upstream_data), "Free Exercise DB export")
    mappings, parents = join_worklist(registry, crosswalk, upstream)
    references = {
        records[exercise_id]["primary_source"]["id"]: {"role": "primary", "target": exercise_id}
        for exercise_id in profile["primary_ids"]
    }
    if len(references) != len(profile["primary_ids"]):
        raise ValueError("Duplicated primary OpenBody source ID")
    for alias in profile["source_aliases"]:
        if alias["source_id"] in references:
            raise ValueError(f"Overlapping OpenBody source ID: {alias['source_id']}")
        references[alias["source_id"]] = {"role": "merged", "target": alias["target"]}
    if not references.keys() <= registry.keys():
        raise ValueError("The runtime catalog references an unknown OpenBody record")

    grade_rows = check_ratings(selections, mappings, parents, upstream, references, records)
    by_role = defaultdict(Counter)
    rows = {}
    for canonical, entry in registry.items():
        reference = references.get(canonical, {"role": "deferred"})
        parent_ids = parents.get(canonical, [])
        role = reference["role"]
        by_role[role]["total"] += 1
        by_role[role][entry["source"]] += 1
        relationship = "no_parent" if not parent_ids else "one_parent" if len(parent_ids) == 1 else "multiple_parents"
        by_role[role][relationship] += 1
        if entry["source"] == "free-exercise-db":
            by_role[role]["free_exercise_db_" + relationship] += 1
        rows[canonical] = {**reference, "source_marker": entry["source"], "publisher_worklist_parent_ids": parent_ids,
                           "shares_exact_name_with_parent": any(upstream[item]["name"] in entry["names"] for item in parent_ids)}
    report = {
        "openbody_registry_sha256": sha256(registry_data).hexdigest(),
        "openbody_worklist_sha256": sha256(crosswalk_data).hexdigest(),
        "free_exercise_db_sha256": sha256(upstream_data).hexdigest(),
        "worklist_pairs": len(mappings),
        "worklist_unassigned_pairs": sum(pair["canonical"] is None for pair in mappings.values()),
        "openbody_records_with_worklist_links": len(parents),
        "reviewed_selection_field_counts": dict(Counter(field for item in selections for field in item)),
        "upstream_export_field_counts": dict(Counter(field for entry in upstream.values() for field in entry)),
        "snapshot_field_counts": dict(Counter(field for entry in snapshot for field in entry)),
        "snapshot_facet_field_counts": dict(Counter(field for entry in snapshot for field in entry["facets"])),
        "references_by_role": {role: dict(counts) for role, counts in by_role.items()},
        "free_exercise_db_grade_counts": dict(Counter(entry["basis"] for entry in grade_rows.values())),
        "free_exercise_db_grades": grade_rows,
        "rows": rows,
    }
    if wrkout_archive is not None:
        report["wrkout_predecessors"] = audit_predecessors(wrkout_archive, upstream, grade_rows, wrkout_initial_archive)
    return report
