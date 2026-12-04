"""Attach independently verified English exercise credits from the Feeel archive."""

from collections import defaultdict
from hashlib import sha256
from html.parser import HTMLParser
import gzip
import json
from pathlib import Path
import re
import tarfile


MANIFEST = Path(__file__).parent / "catalog-sources" / "feeel-origin-credits.json"
FEEEL = "https://github.com/EnjoyingFOSS/feeel/blob/"
CC_BY_SA = "CC-BY-SA-4.0"
NOTICE_HEADER = "Feeel English exercise credits"
BUNDLE_PATH = "assets/json/exercisebaseinfo.json"


def load_credits(data):
    manifest = json.loads(data)
    if (not isinstance(manifest, dict) or set(manifest) != {"schema_version", "feeel_revision", "verified_sha256", "rows"}
            or manifest["schema_version"] != 1 or not isinstance(manifest["feeel_revision"], str)
            or not re.fullmatch(r"[a-f0-9]{40}", manifest["feeel_revision"])):
        raise ValueError("Invalid Feeel origin-credit manifest")
    hashes = manifest["verified_sha256"]
    if (not isinstance(hashes, dict) or set(hashes) != {"feeel_license", "feeel_bundle", "feeel_mapping", "wger_snapshot"}
            or any(not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value) for value in hashes.values())):
        raise ValueError("Invalid Feeel origin-credit checksum")
    rows = manifest["rows"]
    if not isinstance(rows, list) or not rows:
        raise ValueError("Feeel provenance needs at least one verified exercise")
    credits = {}
    seen_translations = set()
    pin = FEEEL + manifest["feeel_revision"]
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"exercise_id", "feeel_key", "translation_id", "bundle_line", "contributors"}:
            raise ValueError("Invalid Feeel provenance row")
        id_, key, translation, line, contributors = (row[field] for field in
            ("exercise_id", "feeel_key", "translation_id", "bundle_line", "contributors"))
        if (not isinstance(id_, str) or not re.fullmatch(r"oedb-[1-9][0-9]{0,11}", id_) or id_ in credits
                or not isinstance(key, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,59}", key)
                or type(translation) is not int or translation < 1 or translation in seen_translations
                or type(line) is not int or not 1 <= line <= 200_000
                or not isinstance(contributors, list) or not 1 <= len(contributors) <= 8
                or any(not isinstance(author, str) or not re.fullmatch(r"[\w][\w .-]{0,79}", author) for author in contributors)
                or len(set(contributors)) != len(contributors)):
            raise ValueError("Invalid Feeel credit, record identity, or contributor")
        seen_translations.add(translation)
        credits[id_] = {
            "publisher": "Feeel",
            "scope": "english_exercise_record",
            "license": CC_BY_SA,
            "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
            "url": f"{pin}/{BUNDLE_PATH}#L{line}",
            "translation_id": translation,
            "contributors": contributors,
        }
    return credits


def attach_credits(catalog, data):
    credits = load_credits(data)
    eligible = {f"oedb-{item['source']['id']}": item for item in catalog["exercises"]
                if item["id"] == f"oedb-{item['source']['id']}"}
    if not credits.keys() <= eligible.keys():
        raise ValueError("Every Feeel credit must match an active OpenExerciseDB primary record")
    for id_, credit in credits.items():
        eligible[id_]["additional_attribution"] = credit
    return catalog


def credit_notice(credits):
    names = defaultdict(list)
    for id_, credit in credits.items():
        names[", ".join(sorted(credit["contributors"], key=str.casefold))].append(int(id_.removeprefix("oedb-")))
    lines = [NOTICE_HEADER, "CC BY-SA 4.0; English source credits for selected OpenExerciseDB entries.",
             "Fitness Log retains the identifiers and normalizes movement metadata.",
             "Feeel descriptions, illustrations, and app code are not copied."]
    for contributors, ids in sorted(names.items(), key=lambda item: min(item[1])):
        lines.append(f"{contributors} · {', '.join(map(str, sorted(ids)))}.")
    bundle = next(iter(credits.values()))["url"].split("#", 1)[0]
    return "\n".join([*lines, bundle.removesuffix("/" + BUNDLE_PATH) + "/LICENSE", bundle]) + "\n"


def verify_credits(catalog, data, notice):
    expected = load_credits(data)
    actual = {}
    for item in catalog["exercises"]:
        if "additional_attribution" not in item:
            continue
        id_ = item["id"]
        if id_ in actual or id_ != f"oedb-{item['source']['id']}" or item['source']['license'] != CC_BY_SA:
            raise ValueError("Feeel credits must belong to distinct active OpenExerciseDB primary records")
        actual[id_] = item["additional_attribution"]
    if actual != expected:
        raise ValueError("Catalog Feeel credits differ from the verified manifest")
    if notice.count(NOTICE_HEADER) != 1 or credit_notice(expected) not in notice:
        raise ValueError("Catalog notice differs from the verified Feeel credits")


def visible_words(html):
    class Text(HTMLParser):
        def handle_data(self, value):
            words.extend(re.findall(r"[^\W_]+", value.casefold()))

    words = []
    Text().feed(html)
    return words


def verify_original_records(data, archive_path, wger_path):
    """Recheck the optional upstream files without storing any content in the catalog."""
    credits = load_credits(data)
    manifest = json.loads(data)
    hashes = manifest["verified_sha256"]
    prefix = f"feeel-{manifest['feeel_revision']}"
    bundled = {}
    with tarfile.open(archive_path, "r:*") as archive:
        for field, path in (("feeel_license", "LICENSE"), ("feeel_bundle", BUNDLE_PATH),
                            ("feeel_mapping", "lib/db/bundled_exercises.dart")):
            member = archive.extractfile(f"{prefix}/{path}")
            if member is None:
                raise ValueError(f"Missing pinned Feeel source file: {path}")
            content = member.read(4_000_001)
            if sha256(content).hexdigest() != hashes[field]:
                raise ValueError(f"Feeel source checksum differs: {path}")
            bundled[field] = content.decode('utf-8')
    frozen = wger_path.read_bytes()
    if sha256(frozen).hexdigest() != hashes["wger_snapshot"]:
        raise ValueError("Wger source checksum differs during Feeel verification")
    wger = {item["id"]: item for item in json.loads(gzip.decompress(frozen))["data"]["exerciseinfo"]}
    feeel = {item["id"]: item for item in json.loads(bundled["feeel_bundle"])["results"]}
    lines = bundled["feeel_bundle"].splitlines()
    mapping = bundled["feeel_mapping"]
    for row in manifest["rows"]:
        id_ = int(row["exercise_id"].removeprefix("oedb-"))
        newer = wger[id_]
        older = feeel[id_]
        old_text = next(item for item in older["exercises"] if item["language"] == 2)
        new_text = next(item for item in newer["translations"] if item["language"] == 2)
        license_author = old_text["license_author"]
        named = [name.removesuffix(" (imported from Feeel)") for name in old_text["author_history"]]
        if (older["uuid"] != newer["uuid"] or old_text["uuid"] != new_text["uuid"]
                or old_text["id"] != row["translation_id"] or new_text["id"] != row["translation_id"]
                or old_text["license"] != 2 or new_text["license"] != 2 or not license_author
                or named != row["contributors"] or old_text["author_history"] != new_text["author_history"]
                or visible_words(old_text["description"]) != visible_words(new_text["description"])
                or row["bundle_line"] > len(lines) or old_text["uuid"] not in lines[row["bundle_line"] - 1]
                or not re.search(rf"\b{row['feeel_key']}\s*=\s*{id_}\b", mapping)):
            raise ValueError(f"Feeel attribution no longer matches pinned exercise {id_}")
    return {"feeel_revision": manifest["feeel_revision"], "english_records_verified": len(credits),
            "exercise_ids": list(credits)}
