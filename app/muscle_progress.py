"""Primary-muscle aggregation for the agent workout progress report."""

from collections import Counter
from datetime import timedelta
import json
from pathlib import Path


with (Path(__file__).resolve().parent / "data/muscle-analytics.json").open(encoding="utf-8") as source:
    _TAXONOMY = json.load(source)

PRIMARY_MUSCLE_GROUPS = frozenset(_TAXONOMY["groups"])
_ALIASES = {alias: group for group, aliases in _TAXONOMY["aliasesByGroup"].items() for alias in aliases}


def primary_groups(tags):
    groups = {tag if tag in PRIMARY_MUSCLE_GROUPS else _ALIASES.get(tag) for tag in tags}
    groups.discard(None)
    return frozenset(groups)


def public_profiles(catalog, redirects):
    profiles = {item["id"]: primary_groups(item.get("muscles", {}).get("primary", ())) for item in catalog}
    profiles.update({exercise: primary_groups(tags) for exercise, tags in _TAXONOMY["seedPrimary"].items()})
    profiles.update({legacy: profiles[canonical] for legacy, canonical in redirects.items()})
    return profiles


def summarize_week(records, week_start, days, profiles, *, visible_ids):
    all_sets = None
    classified = unclassified = 0
    totals = Counter()
    for offset in range(days):
        reporting_day = (week_start + timedelta(days=offset)).isoformat()
        for workout in records.get(reporting_day, {}).get("workouts", {}).values():
            for exercise, sets in workout.items():
                if not sets or (visible_ids is not None and exercise not in visible_ids):
                    continue
                count = sum(item.get("setType") != "warm-up" for item in sets)
                all_sets = (all_sets or 0) + count
                if not count:
                    continue
                groups = profiles.get(exercise)
                if groups:
                    classified += count
                    for group in groups:
                        totals[group] += count
                else:
                    unclassified += count
    return {
        "weekStart": week_start.isoformat(),
        "weekEnd": (week_start + timedelta(days=days - 1)).isoformat(),
        "totalWorkSets": all_sets,
        "classifiedSets": classified,
        "unclassifiedSets": unclassified,
        "byMuscle": [{"muscle": group, "sets": count}
                     for group, count in sorted(totals.items(), key=lambda item: (-item[1], item[0]))],
    }
