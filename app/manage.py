"""Operator commands for initializing credentials and backing up Fitness Log."""

import argparse
from contextlib import closing
from datetime import UTC, date, datetime
import getpass
import json
from math import isfinite
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import sys
import tempfile
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from health_store import DEVICE_ID_PATTERN, PROVIDERS, HealthStore, clear_pending_health_enrollments, timestamp
from offline_workouts import rotate_offline_write_epoch
from shared_server import LogStore, reject_constant


MAX_SAFE_REVISION = 2 ** 53 - 1


def private_file(path):
    return tempfile.NamedTemporaryFile(dir=path.parent, prefix=".fitnesslog-", delete=False)


def set_password(path):
    password = getpass.getpass("Owner password (minimum 12 characters): ")
    confirmation = getpass.getpass("Repeat the password: ")
    if password != confirmation:
        raise ValueError("The passwords did not match.")
    if not 12 <= len(password) <= 256 or password.strip() != password or not password.isprintable():
        raise ValueError("Use 12 to 256 printable characters without outer spaces.")
    with private_file(path) as output:
        temporary = Path(output.name)
        try:
            output.write(password.encode("utf-8") + b"\n")
            output.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    print("Owner password saved. Restart the server to apply it.")


def generate_health_token(path, replace):
    token = secrets.token_urlsafe(32)
    with private_file(path) as output:
        temporary = Path(output.name)
        try:
            output.write(token.encode("ascii") + b"\n")
            output.close()
            if replace:
                os.replace(temporary, path)
            else:
                os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    print("Copy this token into the Health connector only. It can upload Health totals.")
    print(token)
    print("Recreate the service with FITNESSLOG_HEALTH_TOKEN_FILE pointing to this file.")


def issue_health_device_token(destination, issue, identifier):
    """Publish the new bearer before committing its database change."""
    try:
        if destination.exists() or destination.is_symlink():
            raise FileExistsError
        with private_file(destination) as output:
            staging = Path(output.name)
            linked = False
            committed = False

            def publish(credential):
                nonlocal linked
                os.fchmod(output.fileno(), 0o600)
                output.write(credential.token.encode("ascii") + b"\n")
                output.flush()
                os.fsync(output.fileno())
                os.link(staging, destination)
                linked = True

            try:
                credential = issue(identifier, publish=publish)
                committed = True
                return credential
            finally:
                try:
                    if linked and not committed:
                        try:
                            same_file = os.path.samestat(
                                os.fstat(output.fileno()), destination.stat(follow_symlinks=False),
                            )
                            if same_file:
                                destination.unlink()
                        except FileNotFoundError:
                            pass
                finally:
                    staging.unlink(missing_ok=True)
    except FileExistsError:
        raise ValueError("The token file already exists. Choose a new path.") from None
    except OSError:
        raise ValueError("Could not write the private token file.") from None


def manage_health_device(args):
    try:
        timezone = ZoneInfo(os.environ.get("FITNESSLOG_TIMEZONE", "UTC"))
    except ZoneInfoNotFoundError:
        raise ValueError("FITNESSLOG_TIMEZONE must name a valid IANA timezone.") from None
    database = Path(os.environ.get("FITNESSLOG_DB", "/data/fitness.sqlite3"))
    store = HealthStore(LogStore(database).connect, timezone)
    if args.command == "revoke-health-device":
        if not store.revoke_device(args.device_id):
            raise ValueError("No active health device matches that identifier.")
        print("Device revoked. Its previous health summaries remain available.")
        return
    if args.command == "pair-health-device":
        credential = issue_health_device_token(args.token_file, store.register_device, args.provider)
    else:
        credential = issue_health_device_token(args.token_file, store.rotate_device, args.device_id)
    print(f"Device ID: {credential.device_id}")
    print("The reusable device key was written once to the private token file.")
    print("Transfer it securely to this device, then remove the token file.")


def snapshot_number(token):
    number = float(token)
    if not isfinite(number):
        raise ValueError("JSON numbers must be finite.")
    return number


def snapshot_integer(token):
    snapshot_number(token)
    return int(token)


def snapshot_date(value):
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def snapshot_row(connection, table, query, label):
    keys = connection.execute("SELECT name FROM pragma_table_info(?) WHERE pk", (table,)).fetchall()
    if keys != [("id",)]:
        raise ValueError(f"The snapshot {label} table must use id as its primary key.")
    rows = connection.execute(query).fetchmany(2)
    if len(rows) != 1 or type(rows[0][0]) is not int or rows[0][0] != 1:
        raise ValueError(f"The snapshot must contain exactly one primary {label} row.")
    return rows[0][1:]


def snapshot_json(revision, serialized, label):
    if type(revision) is not int or not 0 <= revision <= MAX_SAFE_REVISION:
        raise ValueError(f"The snapshot {label} revision is outside the browser's safe range.")
    try:
        return json.loads(serialized, parse_constant=reject_constant,
                          parse_float=snapshot_number, parse_int=snapshot_integer)
    except (TypeError, ValueError, RecursionError):
        raise ValueError(f"The snapshot {label} contains invalid JSON or a non-finite number.") from None


def validate_snapshot_journal(records):
    if not isinstance(records, dict):
        raise ValueError("The snapshot journal must be an object keyed by date.")
    for day, entry in records.items():
        if not snapshot_date(day) or not isinstance(entry, dict):
            raise ValueError("The snapshot journal must contain daily record objects keyed by date.")
        health = entry.get("health")
        if health is not None and not isinstance(health, dict):
            raise ValueError("The snapshot journal has invalid daily Health data.")
        workouts = entry.get("workouts")
        if workouts is None:
            continue
        if not isinstance(workouts, dict) or any(
            not isinstance(workout, dict) or any(
                not isinstance(sets, list) or not all(isinstance(item, dict) for item in sets)
                for sets in workout.values()
            )
            for workout in workouts.values()
        ):
            raise ValueError("The snapshot journal has invalid workout records.")


def named_plan_entry(entry):
    return (isinstance(entry, dict) and isinstance(entry.get("id"), str)
            and isinstance(entry.get("name"), str))


def plan_assignments(assignments, *, allow_empty=False):
    return isinstance(assignments, dict) and all(
        isinstance(routine_id, str) or (allow_empty and routine_id is None)
        for routine_id in assignments.values()
    )


def validate_snapshot_plan(plan):
    if not isinstance(plan, dict) or "revision" in plan:
        raise ValueError("The snapshot routine plan has an invalid structure.")
    routines = plan.get("routines")
    custom = plan.get("customExercises")
    if (not isinstance(routines, list) or not isinstance(custom, list)
            or not plan_assignments(plan.get("schedule")) or not all(named_plan_entry(entry) for entry in custom)):
        raise ValueError("The snapshot routine plan has an invalid structure.")
    for routine in routines:
        if (not named_plan_entry(routine) or not isinstance(routine.get("exercises"), list)
                or not all(isinstance(item, dict) and isinstance(item.get("exerciseId"), str)
                           for item in routine["exercises"])):
            raise ValueError("The snapshot routine plan has an invalid routine.")
    if not plan_assignments(plan.get("dateOverrides", {}), allow_empty=True):
        raise ValueError("The snapshot routine plan has invalid dated assignments.")
    programs = plan.get("programs", [])
    if not isinstance(programs, list) or not all(
        named_plan_entry(program) and isinstance(program.get("weeks"), list) and program["weeks"]
        and all(plan_assignments(week) for week in program["weeks"]) for program in programs
    ):
        raise ValueError("The snapshot routine plan has invalid training programs.")
    active = plan.get("activeProgram")
    if active is not None and (not isinstance(active, dict) or not isinstance(active.get("programId"), str)
                               or not snapshot_date(active.get("startDate"))):
        raise ValueError("The snapshot routine plan has an invalid active program.")
    rotation = plan.get("rotation")
    if rotation is not None and (
        not isinstance(rotation, dict) or not isinstance(rotation.get("id"), str)
        or not snapshot_date(rotation.get("startDate")) or not isinstance(rotation.get("routineIds"), list)
        or not rotation["routineIds"] or not all(isinstance(item, str) for item in rotation["routineIds"])
    ):
        raise ValueError("The snapshot routine plan has an invalid rotation.")


def validate_snapshot(connection):
    """Check the persisted structure without applying current write rules to historical data."""
    try:
        if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("The snapshot failed SQLite's integrity check.")
        schema = dict(connection.execute("""
            SELECT name, type FROM sqlite_schema WHERE name IN ('fitness_log', 'fitness_routines', 'health_sync')
        """))
        if schema.get("fitness_log") != "table":
            raise ValueError("The file is missing the Fitness Log journal table.")
        revision, serialized = snapshot_row(
            connection, "fitness_log", "SELECT id, revision, records FROM fitness_log", "journal",
        )
        validate_snapshot_journal(snapshot_json(revision, serialized, "journal"))
        if "fitness_routines" in schema:
            if schema["fitness_routines"] != "table":
                raise ValueError("The snapshot routine plan must be stored in a table.")
            revision, serialized = snapshot_row(
                connection, "fitness_routines", "SELECT id, revision, content FROM fitness_routines", "routine plan",
            )
            validate_snapshot_plan(snapshot_json(revision, serialized, "routine plan"))
        if "health_sync" in schema:
            if schema["health_sync"] != "table":
                raise ValueError("The snapshot Health status must be stored in a table.")
            last_sync, days = snapshot_row(
                connection, "health_sync", "SELECT id, last_sync, days_updated FROM health_sync", "Health",
            )
            if (last_sync is not None and not isinstance(last_sync, str)) or type(days) is not int or days < 0:
                raise ValueError("The snapshot has invalid legacy Health sync status.")
    except sqlite3.DatabaseError:
        raise sqlite3.DatabaseError("The snapshot is unreadable or has an invalid SQLite schema.") from None


def verify_backup(path):
    snapshot = path.resolve(strict=True)
    if not snapshot.is_file():
        raise ValueError("Choose a regular SQLite snapshot file.")
    if any(snapshot.with_name(snapshot.name + suffix).exists() for suffix in ("-wal", "-journal")):
        raise ValueError("Choose a standalone snapshot without a neighboring WAL or rollback journal.")
    # A standalone snapshot must not change during verification. Immutable mode avoids creating sidecars.
    with closing(sqlite3.connect(f"{snapshot.as_uri()}?mode=ro&immutable=1", uri=True)) as connection:
        connection.execute("PRAGMA trusted_schema = OFF")
        validate_snapshot(connection)
    print("Fitness Log snapshot passed verification.")


def backup(database, destination):
    if destination.exists() or destination.is_symlink():
        raise ValueError("The backup destination already exists.")
    with private_file(destination) as output:
        temporary = Path(output.name)
        output.close()
        try:
            with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as source:
                with closing(sqlite3.connect(temporary)) as target, target:
                    source.backup(target)
                    target.execute("PRAGMA trusted_schema = OFF")
                    clear_pending_health_enrollments(target)
                    validate_snapshot(target)
            os.link(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
    print(f"SQLite snapshot saved to {destination}.")


def retire_restored_credentials(snapshot):
    # A new installation cannot know which credentials were retired after the snapshot.
    tables = {name for name, in snapshot.execute("""
        SELECT name FROM sqlite_master WHERE type = 'table'
        AND name IN ('web_sessions', 'agent_tokens', 'health_devices')
    """)}
    restored_at = datetime.now(UTC)
    if "web_sessions" in tables:
        snapshot.execute("DELETE FROM web_sessions")
    if "agent_tokens" in tables:
        snapshot.execute("UPDATE agent_tokens SET revoked_at = ? WHERE revoked_at IS NULL",
                         (int(restored_at.timestamp()),))
    if "health_devices" in tables:
        snapshot.execute("UPDATE health_devices SET token_digest = NULL, revoked_at = ? WHERE revoked_at IS NULL",
                         (timestamp(restored_at),))


def restore(database, source):
    if database.exists() or database.is_symlink():
        raise ValueError("Restore requires a new installation with no existing database.")
    with private_file(database) as output:
        temporary = Path(output.name)
        try:
            shutil.copyfileobj(source, output)
            output.close()
            with closing(sqlite3.connect(f"{temporary.resolve().as_uri()}?mode=rw", uri=True)) as snapshot, snapshot:
                snapshot.execute("PRAGMA trusted_schema = OFF")
                validate_snapshot(snapshot)
                clear_pending_health_enrollments(snapshot)
                retire_restored_credentials(snapshot)
                rotate_offline_write_epoch(snapshot)
            os.link(temporary, database)
        finally:
            temporary.unlink(missing_ok=True)
    print("Fitness Log snapshot restored.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("set-password", help="Create or update the owner password interactively.")
    health = commands.add_parser("generate-health-token", help="Generate the optional Health ingest token.")
    health.add_argument("--replace", action="store_true", help="Rotate an existing token.")
    pair = commands.add_parser("pair-health-device", help="Issue a private, ingest-only key for a health device.")
    pair.add_argument("provider", choices=sorted(PROVIDERS))
    pair.add_argument("token_file", type=Path, help="New private file for one-time delivery of the device key.")
    rotate = commands.add_parser("rotate-health-device", help="Replace a device key while retaining its history.")
    rotate.add_argument("device_id")
    rotate.add_argument("token_file", type=Path, help="New private file for one-time delivery of the replacement key.")
    revoke = commands.add_parser("revoke-health-device", help="Disable a device key while retaining its history.")
    revoke.add_argument("device_id")
    snapshot = commands.add_parser("backup", help="Create a consistent SQLite snapshot.")
    snapshot.add_argument("destination", type=Path)
    verification = commands.add_parser("verify-backup", help="Check a standalone SQLite snapshot read-only.")
    verification.add_argument("source", type=Path)
    commands.add_parser("restore", help="Restore a SQLite snapshot from stdin into a new installation.")
    arguments = sys.argv[1:]
    device_commands = ("rotate-health-device", "revoke-health-device")
    if (len(arguments) >= 2 and arguments[0] in device_commands
            and arguments[1].startswith("-") and DEVICE_ID_PATTERN.fullmatch(arguments[1])):
        # A leading hyphen is valid in a URL-safe device ID.
        arguments.insert(1, "--")
    args = parser.parse_args(arguments)
    try:
        if args.command == "set-password":
            if not sys.stdin.isatty():
                raise ValueError("The password command requires an interactive terminal.")
            set_password(Path(os.environ.get("FITNESSLOG_PASSWORD_FILE", "/data/owner-password")))
        elif args.command == "generate-health-token":
            if not sys.stdout.isatty():
                raise ValueError("Run this command in an interactive terminal so the token is not logged to a file.")
            token_file = os.environ.get("FITNESSLOG_HEALTH_TOKEN_FILE") or "/data/health-token"
            generate_health_token(Path(token_file), args.replace)
        elif args.command in ("pair-health-device", "rotate-health-device", "revoke-health-device"):
            manage_health_device(args)
        elif args.command == "backup":
            backup(Path(os.environ.get("FITNESSLOG_DB", "/data/fitness.sqlite3")), args.destination)
        elif args.command == "verify-backup":
            verify_backup(args.source)
        else:
            if sys.stdin.isatty():
                raise ValueError("Redirect a SQLite snapshot to this command.")
            restore(Path(os.environ.get("FITNESSLOG_DB", "/data/fitness.sqlite3")), sys.stdin.buffer)
    except (OSError, sqlite3.Error, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
