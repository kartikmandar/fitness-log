"""Verify the structured Open Yoga Poses projection against both public releases."""

from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import tarfile

if __package__:
    from .catalog_growth import YOGA_LEVELS, YOGA_SNAPSHOT_FIELDS, validate_yoga_snapshot
else:
    from catalog_growth import YOGA_LEVELS, YOGA_SNAPSHOT_FIELDS, validate_yoga_snapshot


FIRST_REVISION = "1b024db6d5f31a9228f726c4608a4127e82f9d6a"
FIRST_CATALOG_SHA256 = "c7e6ed1cfc8048e2c6dc5f08e5269b5208a13e6f07ce3eb0a115236c03e093cc"
ARCHIVE_SHA256 = "64a27e390b43274c05d4be050034e62f1b56ef999b4b0bcf248043caf44371e1"


def catalog_projection(catalog):
    if not isinstance(catalog, list) or any(not isinstance(row, dict) for row in catalog):
        raise ValueError("Expected Open Yoga Poses catalog rows")
    return validate_yoga_snapshot([
        {field: value for field, value in row.items() if field in YOGA_SNAPSHOT_FIELDS}
        for row in catalog
    ])


def archive_evidence(profile, archive_data):
    root = f"open-yoga-poses-{profile['revision']}/"
    poses_prefix = root + "poses/"
    poses = {}
    with tarfile.open(fileobj=BytesIO(archive_data), mode="r:gz") as archive:
        def contents(member):
            if not member.isfile():
                raise ValueError(f"Expected a regular Open Yoga Poses file at {member.name}")
            return archive.extractfile(member).read()

        catalog = contents(archive.getmember(root + profile["source_file"]))
        if sha256(catalog).hexdigest() != profile["upstream_sha256"]:
            raise ValueError("Pinned Open Yoga Poses catalog checksum does not match the archive")
        notice_hashes = {
            name: sha256(contents(archive.getmember(root + name))).hexdigest()
            for name in (profile["attribution_file"], "LICENSE-DATA", "README.md")
        }
        for member in archive:
            if not member.name.startswith(poses_prefix) or not member.name.endswith(".json"):
                continue
            pose = json.loads(contents(member))
            if member.name != f"{poses_prefix}{pose['pose']}.json" or pose["pose"] in poses:
                raise ValueError(f"Unexpected Open Yoga Poses identity at {member.name}")
            poses[pose["pose"]] = tuple(pose)
    return json.loads(catalog), poses, notice_hashes


def audit(profile, records, snapshot, archive_data, first_catalog_data):
    published, poses, notice_hashes = archive_evidence(profile, archive_data)
    first_catalog = json.loads(first_catalog_data)
    if catalog_projection(published) != snapshot or catalog_projection(first_catalog) != snapshot:
        raise ValueError("Open Yoga Poses snapshot differs from its reviewed public projections")
    if poses.keys() != {row["id"] for row in snapshot}:
        raise ValueError("Open Yoga Poses catalog IDs and accompanying pose files disagree")

    references = {
        records[exercise_id]["primary_source"]["id"]: {"role": "primary", "target": exercise_id}
        for exercise_id in profile["primary_ids"]
    }
    if len(references) != len(profile["primary_ids"]):
        raise ValueError("Duplicated primary Open Yoga Poses source ID")
    for alias in profile["source_aliases"]:
        if alias["source_id"] in references:
            raise ValueError(f"Overlapping Open Yoga Poses source ID: {alias['source_id']}")
        references[alias["source_id"]] = {"role": "merged", "target": alias["target"]}
    if not references.keys() <= poses.keys():
        raise ValueError("The runtime catalog references an unknown Open Yoga Poses record")
    references = {
        row["id"]: references.get(row["id"], {"role": "deferred"})
        for row in snapshot
    }
    counts = Counter(reference["role"] for reference in references.values())
    primary_grade_sources = Counter()
    for row in snapshot:
        reference = references[row["id"]]
        if reference["role"] != "primary":
            continue
        exercise = records[reference["target"]]
        if exercise["difficulty"] == "unknown":
            primary_grade_sources["unclassified"] += 1
        elif exercise["difficulty_evidence"]:
            primary_grade_sources["has_record_evidence"] += 1
        elif exercise["difficulty"] == YOGA_LEVELS.get(row.get("difficulty")):
            primary_grade_sources["published_grade"] += 1
        else:
            raise ValueError(f"Open Yoga Poses rating needs source evidence for {row['id']}")
    return {
        "first_revision": FIRST_REVISION,
        "first_catalog_sha256": sha256(first_catalog_data).hexdigest(),
        "published_archive_sha256": sha256(archive_data).hexdigest(),
        "first_catalog_field_counts": dict(Counter(field for row in first_catalog for field in row)),
        "published_catalog_sha256": profile["upstream_sha256"],
        "publisher_files_sha256": notice_hashes,
        "snapshot_field_counts": dict(Counter(field for row in snapshot for field in row)),
        "omitted_catalog_field_counts": dict(Counter(
            field for row in published for field in row.keys() - YOGA_SNAPSHOT_FIELDS
        )),
        "pose_file_count": len(poses),
        "pose_file_field_counts": dict(Counter(field for fields in poses.values() for field in fields)),
        "source_role_counts": dict(counts),
        "primary_grade_sources": dict(primary_grade_sources),
        "references": references,
    }
