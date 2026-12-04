"""Load reviewed written exercise guides keyed by active catalog IDs."""

from collections.abc import Collection
import json
from pathlib import Path
from urllib.parse import urlsplit


FIELD_LIMITS = {"setup": 320, "movement": 320, "check": 320, "publisher": 120, "url": 2048}


def _reject_duplicate_keys(pairs):
    row = {}
    for key, value in pairs:
        if key in row:
            raise ValueError(f"Duplicate written exercise guide key {key!r}.")
        row[key] = value
    return row


def _printable_line(value, limit):
    return (
        isinstance(value, str)
        and 0 < len(value) <= limit
        and value == value.strip()
        and value.isprintable()
    )


def _credential_free_https(url):
    if not url.startswith("https://") or "\\" in url or any(character.isspace() for character in url):
        return False
    try:
        reference = urlsplit(url)
        _ = reference.port  # Accessing the port validates its numeric range.
        return bool(reference.hostname) and "@" not in reference.netloc and "%" not in reference.netloc
    except ValueError:
        return False


def load_exercise_guides(source_path: Path, *, active_ids: Collection[str]) -> dict[str, dict[str, str]]:
    """Return validated public guides and fail on malformed or outdated entries."""
    data = json.loads(source_path.read_text(encoding="utf-8"), object_pairs_hook=_reject_duplicate_keys)
    if not isinstance(data, dict):
        raise ValueError("Written exercise guides must be keyed by catalog ID.")
    for exercise_id, guide in data.items():
        if exercise_id not in active_ids:
            raise ValueError(f"Written exercise guide ID {exercise_id!r} is not active in the catalog.")
        if not isinstance(guide, dict) or guide.keys() != FIELD_LIMITS.keys():
            raise ValueError(f"Written exercise guide {exercise_id!r} has unexpected or missing fields.")
        for field, limit in FIELD_LIMITS.items():
            if not _printable_line(guide[field], limit):
                raise ValueError(f"Written exercise guide {exercise_id!r} has invalid {field} text.")
        if not _credential_free_https(guide["url"]):
            raise ValueError(f"Written exercise guide {exercise_id!r} needs a credential-free HTTPS URL.")
    return data
