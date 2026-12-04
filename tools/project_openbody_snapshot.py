"""Verify the pinned OpenBody registry and remove its unused MET annotations."""

import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path

if __package__:
    from .catalog_growth import SNAPSHOTS, SOURCE_PROFILES
else:
    from catalog_growth import SNAPSHOTS, SOURCE_PROFILES


OPENBODY = SOURCE_PROFILES["openbody"]


def project_snapshot(raw):
    if sha256(raw).hexdigest() != OPENBODY["upstream_sha256"]:
        raise ValueError("OpenBody upstream SHA-256 does not match the pinned registry")
    rows = json.loads(raw)
    for row in rows:
        if "attributes" in row:
            if set(row["attributes"]) != {"met"}:
                raise ValueError(f"Review OpenBody attributes on {row['id']} before removing them")
            del row["attributes"]
    projected = (json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    if sha256(projected).hexdigest() != OPENBODY["snapshot_sha256"]:
        raise ValueError("OpenBody projection SHA-256 does not match the reviewed snapshot")
    return projected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Uncompressed data/exercises.json from the pinned upstream revision")
    parser.add_argument("--output", type=Path, default=SNAPSHOTS / OPENBODY["snapshot"], help="Reviewed gzip path")
    parser.add_argument("--check", action="store_true", help="Compare the projected bytes with the decompressed gzip")
    args = parser.parse_args()
    try:
        projected = project_snapshot(args.source.read_bytes())
        if args.check:
            if gzip.decompress(args.output.read_bytes()) != projected:
                raise ValueError(f"Out-of-date OpenBody projection: {args.output}")
        else:
            with args.output.open("wb") as handle:
                with gzip.GzipFile(filename="", mode="wb", fileobj=handle, mtime=0) as compressed:
                    compressed.write(projected)
    except (OSError, EOFError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(f"{'Verified' if args.check else 'Wrote'} {args.output}")


if __name__ == "__main__":
    main()
