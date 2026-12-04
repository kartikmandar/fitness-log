"""Copy and verify a legacy Fitness Log SQLite journal before switching servers."""

import argparse
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from routine_store import RoutineStore
from shared_server import ALL_WORKOUT_DAYS, LogStore, clean_records, reject_constant
from supplemental_store import SupplementalStore


LEGACY_TABLES = {("table", "fitness_log"), ("table", "health_sync")}


def readonly(path):
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("The source must be a regular SQLite file.")
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=4)
    connection.execute("PRAGMA trusted_schema = OFF")
    return connection


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("JSON has duplicate keys.")
    return fields


def decode(value):
    return json.loads(value, object_pairs_hook=unique_fields, parse_constant=reject_constant)


def journal_rows(connection):
    log = connection.execute("SELECT id, revision, records FROM fitness_log").fetchall()
    sync = connection.execute("SELECT id, last_sync, days_updated FROM health_sync").fetchall()
    if len(log) != 1 or log[0][0] != 1 or len(sync) != 1 or sync[0][0] != 1:
        raise ValueError("The legacy journal and Health status must each have one primary row.")
    return log[0][1:], sync[0][1:]


def inspect_snapshot(connection):
    if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise ValueError("SQLite integrity check failed.")
    (revision, serialized), (last_sync, days_updated) = journal_rows(connection)
    if type(revision) is not int or not 0 <= revision <= 9_007_199_254_740_991:
        raise ValueError("The journal revision is outside the browser's safe range.")
    if type(days_updated) is not int or days_updated < 0:
        raise ValueError("The legacy Health status has an invalid day count.")
    if last_sync is not None and (not isinstance(last_sync, str) or datetime.fromisoformat(last_sync).tzinfo is None):
        raise ValueError("The legacy Health sync timestamp has no timezone.")

    records = decode(serialized)
    normalized = clean_records(records, portable=True)
    if normalized != records:
        raise ValueError("The portable validator would change legacy journal values. No migration was published.")
    return {
        "revision": revision,
        "journalDays": len(records),
        "daysWithHealth": sum(bool(entry.get("health")) for entry in records.values()),
        "daysWithSteps": sum("steps" in entry for entry in records.values()),
        "daysWithSleep": sum("sleepMinutes" in entry for entry in records.values()),
        "daysWithWorkouts": sum(bool(entry.get("workouts")) for entry in records.values()),
        "workoutSets": sum(len(sets) for entry in records.values() for workout in entry.get("workouts", {}).values()
                           for sets in workout.values()),
    }


def compare(source, destination):
    """Verify one exact journal and legacy Health status snapshot without writing either database."""
    with closing(readonly(source)) as original, closing(readonly(destination)) as migrated:
        original.execute("BEGIN")
        migrated.execute("BEGIN")
        facts = inspect_snapshot(original)
        if journal_rows(original) != journal_rows(migrated):
            raise ValueError("Journal revision, exact record bytes, or legacy Health sync status changed.")
        return facts


def seed_plan(database, plan, supplemental_routine_id, timezone):
    if not isinstance(plan, dict) or type(plan.get("revision")) is not int or plan["revision"] != 0:
        raise ValueError("An initial routine plan must have revision zero.")
    store = RoutineStore(database)
    saved = store.write(plan)
    if saved is None:
        raise ValueError("The staged routine plan changed before it could be saved.")
    if supplemental_routine_id is not None:
        checklists = SupplementalStore(LogStore(database).connect, store.read_in_transaction, timezone, {})
        checklists.write_schedule({"revision": 0, "routineId": supplemental_routine_id,
                                   "weekdays": list(ALL_WORKOUT_DAYS)})


def migrate(source, destination, *, timezone, plan=None, supplemental_routine_id=None):
    if destination.exists() or destination.is_symlink():
        raise ValueError("The destination already exists. Use a new private path.")
    if supplemental_routine_id is not None and plan is None:
        raise ValueError("Scheduling a supplemental routine requires an initial routine plan.")

    with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".fitness-log-migration-", delete=False) as staging:
        temporary = Path(staging.name)
    try:
        with closing(readonly(source)) as original, closing(sqlite3.connect(temporary)) as copied:
            original.backup(copied)
            tables = set(copied.execute("SELECT type, name FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'"))
            if tables != LEGACY_TABLES:
                raise ValueError("This is not a legacy Fitness Log database with the original two tables.")
            facts = inspect_snapshot(copied)
            original_rows = journal_rows(copied)
        if plan is not None:
            seed_plan(temporary, plan, supplemental_routine_id, timezone)
        with closing(readonly(temporary)) as copied:
            if journal_rows(copied) != original_rows:
                raise ValueError("Staging changed the original journal or Health status.")
        os.link(temporary, destination)
        return facts
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Original SQLite database or a private, consistent snapshot.")
    parser.add_argument("destination", type=Path, help="New private SQLite path, or an existing path with --compare.")
    parser.add_argument("--compare", action="store_true", help="Compare exact journal rows without changing either file.")
    parser.add_argument("--routine-plan", type=Path, help="Optional private routine plan JSON with revision zero.")
    parser.add_argument("--supplemental-routine-id", help="Optional saved routine in that plan to show every morning.")
    parser.add_argument("--timezone", default="Europe/Rome", help="Reporting timezone of the original journal.")
    args = parser.parse_args()
    try:
        timezone = ZoneInfo(args.timezone)
        if args.compare:
            if args.routine_plan is not None or args.supplemental_routine_id is not None:
                raise ValueError("Plan options cannot be used with --compare.")
            facts = compare(args.source, args.destination)
        else:
            plan = decode(args.routine_plan.read_text(encoding="utf-8")) if args.routine_plan is not None else None
            facts = migrate(args.source, args.destination, timezone=timezone, plan=plan,
                            supplemental_routine_id=args.supplemental_routine_id)
    except (OSError, sqlite3.Error, ValueError, ZoneInfoNotFoundError) as error:
        parser.exit(1, f"Fitness Log legacy migration failed: {error}\n")
    print(json.dumps({"reportingTimezone": timezone.key, **facts}, sort_keys=True))


if __name__ == "__main__":
    main()
