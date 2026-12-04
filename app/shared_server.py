#!/usr/bin/env python3
"""Serve the shared fitness log behind an owner-checked Tailscale Serve proxy."""

import argparse
from contextlib import closing
from datetime import UTC, date, datetime
import hmac
from http import HTTPStatus
from http.server import ThreadingHTTPServer
import json
from math import floor
import os
from pathlib import Path
import re
import sqlite3
import stat
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from serve import AppHandler


MAX_BODY = 16 * 1024 * 1024
MAX_HEALTH_BODY = 256 * 1024
HEALTH_SYNC_BATCH_DAYS = 90
EARLIEST_HEALTH_DATE = date(1901, 1, 1)
LOG_PATH = "/api/log"
HEALTH_SYNC_PATH = "/api/health-sync"
BOOLEAN_FIELDS = ("strength", "swelling", "givingWay", "slipping")
INTEGER_LIMITS = {
    "rideMinutes": 1440,
    "chairReps": 30,
    "proteinMeals": 3,
    "produceMeals": 3,
    "kneeDuring": 10,
    "kneeNext": 10,
    "shoulderDuring": 10,
    "shoulderNext": 10,
}
OPTIONAL_INTEGER_LIMITS = {"steps": 200000, "sleepMinutes": 1440}
HEALTH_METRIC_LIMITS = {
    "activeEnergyKcal": 100_000,
    "restingEnergyKcal": 100_000,
    "totalEnergyKcal": 100_000,
    "exerciseMinutes": 3_000,
    "standMinutes": 3_000,
    "flightsClimbed": 100_000,
    "distanceKm": 20_000,
    "walkRunKm": 20_000,
    "cyclingKm": 20_000,
    "swimmingKm": 20_000,
    "workoutMinutes": 3_000,
    "workoutCount": 10_000,
    "heartRateBpm": 1_000,
    "restingHeartRateBpm": 1_000,
    "walkingHeartRateBpm": 1_000,
    "heartRateVariabilityMs": 100_000,
    "hrvRmssdMs": 200,
    "respiratoryRate": 1_000,
    "bloodOxygenPct": 100,
    "cardioFitness": 1_000,
    "systolicMmHg": 1_000,
    "diastolicMmHg": 1_000,
    "bloodGlucoseMgDl": 10_000,
    "bodyTempC": 100,
    "wristTempC": 100,
    "weightKg": 2_000,
    "bmi": 1_000,
    "bodyFatPct": 100,
    "leanMassKg": 2_000,
    "waistCm": 2_000,
    "waterMl": 1_000_000,
    "dietaryEnergyKcal": 100_000,
    "carbohydrateG": 100_000,
    "proteinG": 100_000,
    "fatG": 100_000,
    "fiberG": 100_000,
    "sugarG": 100_000,
    "sodiumMg": 1_000_000,
    "caffeineMg": 100_000,
    "vitaminDUg": 100_000_000,
    "vitaminB12Ug": 100_000_000,
    "ironMg": 100_000,
    "calciumMg": 100_000,
    "potassiumMg": 100_000,
    "magnesiumMg": 100_000,
    "zincMg": 100_000,
    "vitaminCMg": 100_000,
    "mindfulMinutes": 3_000,
    "environmentalAudioDb": 300,
    "headphoneAudioDb": 300,
}
HEALTH_METRIC_MINIMUMS = {"wristTempC": -100, "hrvRmssdMs": 1}
PAIRED_NUTRIENT_FIELDS = frozenset({"potassiumMg", "magnesiumMg", "zincMg", "vitaminCMg"})
OPTIONS = {
    "rehab": ("", "check", "drills", "both"),
    "stairs": ("", "usual", "worse", "better"),
}
KNOWN_FIELDS = (set(BOOLEAN_FIELDS) | INTEGER_LIMITS.keys() | OPTIONAL_INTEGER_LIMITS.keys()
                | OPTIONS.keys() | {"weight", "waist", "notes", "workouts", "health", "rotationCompletion", "quickWorkout",
                                    "exerciseSwaps"})
DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
EARLIEST_TRAINING_DATE = date(1901, 1, 1)
STABLE_ID_PATTERN = re.compile(r"[a-z][a-z0-9-]{0,47}")
EXERCISE_PATTERN = STABLE_ID_PATTERN
SET_NOTE_MAX_CODE_UNITS = 240
SET_NOTE_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# Match ECMAScript String.trim() while validating control characters first.
SET_NOTE_TRIM = " \t\n\v\f\r\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
MAX_ROTATION_ORDINAL = 3_000_000
WORKOUT_DAYS = ("monday", "wednesday", "saturday")
ALL_WORKOUT_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
RESISTANCES = ("bodyweight", "band-1", "band-2", "band-3", "band-4", "band-5")
SET_TYPES = ("work", "warm-up", "drop", "failure")


def optional_integer(entry, field, limit):
    value = entry.get(field)
    if value is not None and (type(value) is not int or not 0 <= value <= limit):
        raise ValueError(f"Invalid {field} value.")
    return value


def clean_health_metrics(metrics, *, provider=None):
    if not isinstance(metrics, dict) or metrics.keys() - HEALTH_METRIC_LIMITS.keys():
        raise ValueError("Invalid daily Health metric fields.")
    if provider is None and metrics.keys() & PAIRED_NUTRIENT_FIELDS:
        raise ValueError("Potassium, magnesium, zinc and vitamin C require a paired Health device.")
    if provider != "health-connect":
        if "hrvRmssdMs" in metrics:
            raise ValueError("HRV (RMSSD) requires a paired Health Connect device.")
        if "totalEnergyKcal" in metrics:
            raise ValueError("Recorded total energy requires a paired Health Connect device.")
    cleaned = {}
    for field, value in metrics.items():
        minimum = HEALTH_METRIC_MINIMUMS.get(field, 0)
        if type(value) not in (int, float) or not minimum <= value <= HEALTH_METRIC_LIMITS[field]:
            raise ValueError(f"Invalid {field} value.")
        if field == "totalEnergyKcal":
            # Keep a positive prorated interval distinguishable from a recorded zero.
            cleaned[field] = int(value) if value == int(value) else value
            continue
        rounded = floor(value * 10_000 + 0.5)
        cleaned[field] = rounded // 10_000 if rounded % 10_000 == 0 else rounded / 10_000
    return cleaned


class WorkoutSetDetailsRequired(ValueError):
    """The owner client must reload before editing workout details it cannot read."""

    def __init__(self):
        super().__init__("Reload Fitness Log while connected before editing these workout sets.")


class SetNotesRequired(WorkoutSetDetailsRequired):
    """The owner client cannot edit a workout group with set notes."""


class PlannedSetNumbersRequired(WorkoutSetDetailsRequired):
    """The owner client cannot edit a workout group with saved planned set positions."""


def clean_set_note(value):
    if not isinstance(value, str):
        raise ValueError("A set note must be plain text.")
    normalized = value.replace("\r\n", "\n").replace("\r", "\n")
    if SET_NOTE_CONTROLS.search(normalized):
        raise ValueError("A set note cannot contain control characters other than tabs and line breaks.")
    try:
        normalized = normalized.encode("utf-16-le", "surrogatepass").decode("utf-16-le")
    except UnicodeDecodeError:
        raise ValueError("A set note must contain valid Unicode text.") from None
    normalized = normalized.strip(SET_NOTE_TRIM)
    if len(normalized.encode("utf-16-le")) // 2 > SET_NOTE_MAX_CODE_UNITS:
        raise ValueError(f"A set note must use at most {SET_NOTE_MAX_CODE_UNITS} UTF-16 code units.")
    return normalized


def clean_set(value, *, portable=False, supports_notes=True, supports_planned_set_numbers=True):
    fields = {"reps", "resistance", "setup"}
    if portable:
        fields.update(("load", "unit", "durationSeconds", "distanceMeters", "setType", "rpe", "rir", "side", "note",
                       "plannedSetNumber"))
    if not isinstance(value, dict):
        raise ValueError("Invalid work set fields.")
    if not supports_notes and "note" in value:
        raise SetNotesRequired
    if not supports_planned_set_numbers and "plannedSetNumber" in value:
        raise PlannedSetNumbersRequired
    if value.keys() - fields:
        raise ValueError("Invalid work set fields.")
    resistance = value.get("resistance")
    valid_resistances = (*RESISTANCES, "external-load") if portable else RESISTANCES
    if resistance not in valid_resistances:
        raise ValueError("Each work set needs a valid resistance.")
    quantities = {}
    if "reps" in value or not portable:
        reps = value.get("reps")
        if type(reps) is not int or not 1 <= reps <= 99:
            raise ValueError("Reps must be a whole number from 1 to 99.")
        quantities["reps"] = reps
    if "durationSeconds" in value:
        seconds = value["durationSeconds"]
        if type(seconds) is not int or not 1 <= seconds <= 86400:
            raise ValueError("Duration must be a whole number from 1 to 86,400 seconds.")
        quantities["durationSeconds"] = seconds
    if "distanceMeters" in value:
        meters = value["distanceMeters"]
        if type(meters) not in (int, float) or not 0.1 <= meters <= 1000000:
            raise ValueError("Distance must be from 0.1 to 1,000,000 meters.")
        quantities["distanceMeters"] = floor(meters * 10 + 0.5) / 10
    if not quantities:
        raise ValueError("Each work set needs reps, duration, or distance.")
    setup = value.get("setup")
    if setup is not None and (not isinstance(setup, str) or len(setup.encode("utf-16-le", "surrogatepass")) > 240):
        raise ValueError("A setup note must be at most 120 characters.")
    result = {**quantities, "resistance": resistance}
    if "load" in value or "unit" in value or resistance == "external-load":
        load, unit = value.get("load"), value.get("unit")
        if type(load) not in (int, float) or not 0 <= load <= 2500 or unit not in ("kg", "lb"):
            raise ValueError("External loads require a weight from 0 to 2500 with a kg or lb unit.")
        result.update(load=load, unit=unit)
    if setup and (cleaned_setup := setup.strip()):
        result["setup"] = cleaned_setup
    if "note" in value and (note := clean_set_note(value["note"])):
        result["note"] = note
    if "setType" in value:
        set_type = value["setType"]
        if set_type not in SET_TYPES:
            raise ValueError("Choose a supported set type.")
        if set_type != "work":
            result["setType"] = set_type
    if "rpe" in value:
        rpe = value["rpe"]
        if type(rpe) not in (int, float) or not 1 <= rpe <= 10 or rpe * 2 % 1:
            raise ValueError("RPE must be from 1 to 10 in half-point steps.")
        half_steps = int(rpe * 2)
        result["rpe"] = half_steps / 2 if half_steps % 2 else half_steps // 2
    if "rir" in value:
        rir = value["rir"]
        if "reps" not in quantities or type(rir) is not int or not 0 <= rir <= 10:
            raise ValueError("Reps in reserve requires logged reps and a whole number from 0 to 10.")
        result["rir"] = rir
    if "side" in value:
        side = value["side"]
        if side not in ("left", "right"):
            raise ValueError("Set side must be left or right.")
        result["side"] = side
    if "plannedSetNumber" in value:
        number = value["plannedSetNumber"]
        if type(number) is not int or not 1 <= number <= 8:
            raise ValueError("A planned set number must be a whole number from 1 to 8.")
        result["plannedSetNumber"] = number
    return result


def clean_workouts(workouts, *, portable=False, supports_notes=True, supports_planned_set_numbers=True):
    if workouts is None:
        return {}
    days = ALL_WORKOUT_DAYS if portable else WORKOUT_DAYS
    if not isinstance(workouts, dict) or workouts.keys() - set(days):
        raise ValueError("Workout entries must use a supported weekday.")
    result = {}
    for day, session in workouts.items():
        if not isinstance(session, dict) or len(session) > 16:
            raise ValueError("Each workout can contain up to 16 exercises.")
        exercises = {}
        for exercise, sets in session.items():
            if not EXERCISE_PATTERN.fullmatch(exercise) or not isinstance(sets, list) or len(sets) > 8:
                raise ValueError("Each exercise needs a valid ID and can contain up to eight sets.")
            if sets:
                cleaned_sets = [clean_set(value, portable=portable, supports_notes=supports_notes,
                                          supports_planned_set_numbers=supports_planned_set_numbers) for value in sets]
                positions = [work_set["plannedSetNumber"] for work_set in cleaned_sets if "plannedSetNumber" in work_set]
                if len(set(positions)) != len(positions):
                    raise ValueError("Planned set numbers must be distinct within each exercise.")
                exercises[exercise] = cleaned_sets
        if exercises:
            result[day] = exercises
    return result


def _projected_set_groups(workouts, supports_notes, supports_planned_set_numbers):
    hidden = set()
    if not supports_notes:
        hidden.add("note")
    if not supports_planned_set_numbers:
        hidden.add("plannedSetNumber")
    for slot, session in workouts.items():
        for exercise, sets in session.items():
            if any(hidden & work_set.keys() for work_set in sets):
                projected = [{key: value for key, value in work_set.items() if key not in hidden} for work_set in sets]
                yield slot, exercise, sets, projected


def project_workout_set_details(workouts, *, supports_notes=True, supports_planned_set_numbers=True):
    if supports_notes and supports_planned_set_numbers:
        return workouts
    updated = workouts.copy()
    for slot, exercise, _, projected in _projected_set_groups(workouts, supports_notes, supports_planned_set_numbers):
        if updated[slot] is workouts[slot]:
            updated[slot] = workouts[slot].copy()
        updated[slot][exercise] = projected
    return updated


def preserve_workout_set_details(stored, proposed, *, supports_notes=True, supports_planned_set_numbers=True):
    if supports_notes and supports_planned_set_numbers:
        return proposed
    # Compare whole compact groups with all unsupported details projected away at once.
    # A legacy edit cannot safely map hidden notes or positions to a changed set order.
    updated = proposed.copy()
    for slot, exercise, sets, projected in _projected_set_groups(stored, supports_notes, supports_planned_set_numbers):
        if proposed.get(slot, {}).get(exercise) != projected:
            raise WorkoutSetDetailsRequired
        if updated[slot] is proposed[slot]:
            updated[slot] = proposed[slot].copy()
        updated[slot][exercise] = sets
    return updated


def clean_rotation_completion(completion):
    if not isinstance(completion, dict) or completion.keys() != {"rotationId", "ordinal", "routineId"}:
        raise ValueError("A rotation completion needs a rotation ID, ordinal and routine ID.")
    for field in ("rotationId", "routineId"):
        value = completion[field]
        if not isinstance(value, str) or not STABLE_ID_PATTERN.fullmatch(value):
            raise ValueError(f"Invalid rotation completion {field}.")
    ordinal = completion["ordinal"]
    if type(ordinal) is not int or not 0 <= ordinal <= MAX_ROTATION_ORDINAL:
        raise ValueError("A rotation completion ordinal must be a whole number from 0 to 3,000,000.")
    return dict(completion)


def clean_quick_workout(snapshot, entry_date, workouts):
    if not isinstance(snapshot, dict) or snapshot.keys() != {"slot", "exercises"}:
        raise ValueError("A Quick Workout needs its weekday slot and an ordered exercise list.")
    slot = snapshot["slot"]
    if slot != ALL_WORKOUT_DAYS[entry_date.weekday()]:
        raise ValueError("A Quick Workout must use the journal date's weekday.")
    exercises = snapshot["exercises"]
    if not isinstance(exercises, list) or not 1 <= len(exercises) <= 16:
        raise ValueError("A Quick Workout must contain 1–16 exercises.")

    session = workouts.get(slot, {})
    exercise_ids = set()
    cleaned = []
    for exercise in exercises:
        if not isinstance(exercise, dict) or exercise.keys() != {"exerciseId", "name"}:
            raise ValueError("A Quick Workout exercise needs its ID and name.")
        exercise_id = exercise["exerciseId"]
        if not isinstance(exercise_id, str) or not STABLE_ID_PATTERN.fullmatch(exercise_id):
            raise ValueError("Invalid Quick Workout exercise ID.")
        if exercise_id in exercise_ids:
            raise ValueError("Quick Workout exercise IDs must be unique.")
        if exercise_id not in session:
            raise ValueError("Each Quick Workout exercise needs a saved set in its weekday slot.")
        name = exercise["name"]
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
            raise ValueError("Quick Workout exercise names must contain 1–80 characters.")
        exercise_ids.add(exercise_id)
        cleaned.append({"exerciseId": exercise_id, "name": name.strip()})
    return {"slot": slot, "exercises": cleaned}


def clean_exercise_swaps(swaps):
    """Validate recorded substitutions without requiring catalog entries or workout sets."""
    if not isinstance(swaps, dict) or not swaps or swaps.keys() - set(ALL_WORKOUT_DAYS):
        raise ValueError("Exercise swaps need a nonempty object keyed by workout weekday.")
    cleaned = {}
    for slot, pairs in sorted(swaps.items()):
        if not isinstance(pairs, dict) or not 1 <= len(pairs) <= 16:
            raise ValueError("Each workout can record 1–16 exercise swaps.")
        targets = set()
        for source, target in pairs.items():
            if any(not isinstance(value, str) or not EXERCISE_PATTERN.fullmatch(value) for value in (source, target)):
                raise ValueError("Exercise swaps need valid exercise IDs.")
            targets.add(target)
        if len(targets) != len(pairs):
            raise ValueError("Each exercise swap in a workout needs a distinct replacement.")
        if targets & pairs.keys():
            raise ValueError("A replacement exercise cannot also be swapped in the same workout.")
        cleaned[slot] = dict(sorted(pairs.items()))
    return cleaned


def clean_records(records, *, portable=False, supports_notes=True, supports_planned_set_numbers=True):
    if not isinstance(records, dict):
        raise ValueError("Records must be an object keyed by date.")
    cleaned = {}
    for key, entry in records.items():
        if not DATE_PATTERN.fullmatch(key):
            raise ValueError("Invalid entry date.")
        entry_date = date.fromisoformat(key)
        if not isinstance(entry, dict) or entry.keys() - KNOWN_FIELDS:
            raise ValueError("Invalid record fields.")

        record = {}
        for field in BOOLEAN_FIELDS:
            value = entry.get(field)
            if value is not None and type(value) is not bool:
                raise ValueError(f"Invalid {field} flag.")
            record[field] = value
        for field, limit in INTEGER_LIMITS.items():
            record[field] = optional_integer(entry, field, limit)
        for field, choices in OPTIONS.items():
            value = entry.get(field)
            if value is None:
                value = ""
            if value not in choices:
                raise ValueError(f"Invalid {field} choice.")
            record[field] = value

        weight = entry.get("weight")
        if weight is not None:
            if type(weight) not in (int, float) or not 0.1 <= weight <= 1000:
                raise ValueError("Invalid weight.")
            weight = floor(weight * 10 + 0.5) / 10
        record["weight"] = weight
        waist = entry.get("waist")
        if waist is not None:
            if type(waist) not in (int, float) or not 0.1 <= waist <= 2000:
                raise ValueError("Invalid waist circumference.")
            record["waist"] = floor(waist * 10 + 0.5) / 10
        notes = entry.get("notes")
        if notes is None:
            notes = ""
        if not isinstance(notes, str) or len(notes) > 2000:
            raise ValueError("Notes must be at most 2,000 characters.")
        record["notes"] = notes.strip()
        if workouts := clean_workouts(entry.get("workouts"), portable=portable, supports_notes=supports_notes,
                                     supports_planned_set_numbers=supports_planned_set_numbers):
            record["workouts"] = workouts
        if "rotationCompletion" in entry:
            record["rotationCompletion"] = clean_rotation_completion(entry["rotationCompletion"])
        if "quickWorkout" in entry:
            record["quickWorkout"] = clean_quick_workout(entry["quickWorkout"], entry_date, workouts)
        if "exerciseSwaps" in entry:
            record["exerciseSwaps"] = clean_exercise_swaps(entry["exerciseSwaps"])
        for field, limit in OPTIONAL_INTEGER_LIMITS.items():
            value = optional_integer(entry, field, limit)
            if value is not None:
                record[field] = value
        if entry.get("health") is not None:
            if health := clean_health_metrics(entry["health"]):
                record["health"] = health
        if any(value is not None and value != "" for value in record.values()):
            cleaned[key] = record
    return cleaned


def clean_health_days(payload, today):
    if not isinstance(payload, dict) or payload.keys() != {"days"}:
        raise ValueError("Send one days object containing daily totals.")
    days = payload["days"]
    if not isinstance(days, dict) or not 1 <= len(days) <= HEALTH_SYNC_BATCH_DAYS:
        raise ValueError(f"Send daily values for between 1 and {HEALTH_SYNC_BATCH_DAYS} days.")
    cleaned = {}
    for key, totals in days.items():
        if not DATE_PATTERN.fullmatch(key) or not EARLIEST_HEALTH_DATE <= date.fromisoformat(key) <= today:
            raise ValueError("Send dates from 1901 through today in the configured reporting timezone.")
        if not isinstance(totals, dict) or not totals or totals.keys() - (OPTIONAL_INTEGER_LIMITS.keys() | {"health"}):
            raise ValueError("Send only supported daily Health values for each date.")
        cleaned[key] = dict(totals)
        for field, value in totals.items():
            if field == "health":
                health = clean_health_metrics(value)
                if not health:
                    raise ValueError("Send at least one Health metric or omit the Health object.")
                cleaned[key]["health"] = health
            elif type(value) is not int or not 0 <= value <= OPTIONAL_INTEGER_LIMITS[field]:
                raise ValueError(f"Invalid {field} value.")
    return cleaned


def read_owner(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, encoding="utf-8") as file:
        details = os.fstat(file.fileno())
        if (not stat.S_ISREG(details.st_mode) or details.st_uid != os.getuid()
                or stat.S_IMODE(details.st_mode) != 0o600):
            raise ValueError("Owner file must be a regular file owned by the current user with mode 0600.")
        owner = file.read(512).strip()
    if not owner or len(owner) > 254 or not owner.isascii() or any(character.isspace() for character in owner):
        raise ValueError("Owner file must contain one Tailscale login.")
    return owner.encode("ascii")


def connect_database(path, *, read_only=False, timeout=4):
    """Open an existing database. Only the store constructors initialize a new file."""
    mode = "ro" if read_only else "rw"
    return sqlite3.connect(f"{path.absolute().as_uri()}?mode={mode}", uri=True, timeout=timeout)


class LogStore:
    def __init__(self, path):
        self.path = path
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            details = os.fstat(descriptor)
            if (not stat.S_ISREG(details.st_mode) or details.st_uid != os.getuid()
                    or stat.S_IMODE(details.st_mode) != 0o600):
                raise ValueError("Database must be a regular file owned by the current user with mode 0600.")
        finally:
            os.close(descriptor)
        with closing(self.connect()) as connection, connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS fitness_log (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    revision INTEGER NOT NULL,
                    records TEXT NOT NULL
                )
            """)
            connection.execute("INSERT OR IGNORE INTO fitness_log VALUES (1, 0, '{}')")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS health_sync (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    last_sync TEXT,
                    days_updated INTEGER NOT NULL
                )
            """)
            connection.execute("INSERT OR IGNORE INTO health_sync VALUES (1, NULL, 0)")

    def connect(self):
        return connect_database(self.path)

    def read(self):
        with closing(self.connect()) as connection:
            return self.read_in_transaction(connection)

    @staticmethod
    def read_in_transaction(connection):
        revision, serialized = connection.execute(
            "SELECT revision, records FROM fitness_log WHERE id = 1"
        ).fetchone()
        return {"revision": revision, "records": json.loads(serialized)}

    def write(self, records, revision):
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            stored_revision, stored_records = connection.execute(
                "SELECT revision, records FROM fitness_log WHERE id = 1"
            ).fetchone()
            return self.write_in_transaction(connection, records, revision, stored_revision, stored_records)

    @staticmethod
    def write_in_transaction(connection, records, revision, stored_revision, stored_records):
        """Compare and save against a snapshot read in the caller's write transaction."""
        if stored_revision != revision:
            return None
        serialized = json.dumps(records, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        if stored_records != serialized:
            revision += 1
            connection.execute("UPDATE fitness_log SET revision = ?, records = ? WHERE id = 1",
                               (revision, serialized))
        return {"revision": revision, "records": records}

    def health_status(self):
        with closing(self.connect()) as connection:
            last_sync, days_updated = connection.execute(
                "SELECT last_sync, days_updated FROM health_sync WHERE id = 1"
            ).fetchone()
        return {"lastSync": last_sync, "daysUpdated": days_updated}

    def sync_health(self, totals_by_date):
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            revision, serialized = connection.execute(
                "SELECT revision, records FROM fitness_log WHERE id = 1"
            ).fetchone()
            records = json.loads(serialized)
            changed = 0
            for key, totals in totals_by_date.items():
                entry = records.get(key)
                if entry is None:
                    records[key] = clean_records({key: totals})[key]
                else:
                    updates = dict(totals)
                    if "health" in totals:
                        updates["health"] = {**entry.get("health", {}), **totals["health"]}
                    if all(entry.get(field) == value for field, value in updates.items()):
                        continue
                    entry.update(updates)
                changed += 1
            if changed:
                updated = json.dumps(records, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
                connection.execute(
                    "UPDATE fitness_log SET revision = ?, records = ? WHERE id = 1", (revision + 1, updated)
                )
            last_sync = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            connection.execute("UPDATE health_sync SET last_sync = ?, days_updated = ? WHERE id = 1",
                               (last_sync, changed))
        return {"lastSync": last_sync, "daysUpdated": changed}


def reject_constant(value):
    raise ValueError("JSON numbers must be finite.")


class InvalidRequest(Exception):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


class SharedHandler(AppHandler):
    server_version = "Fitness Log"
    sys_version = ""

    def setup(self):
        self.request.settimeout(10)
        super().setup()

    def authorized(self):
        host = self.headers.get_all("Host")
        login = self.headers.get_all("Tailscale-User-Login")
        if self.client_address[0] != "127.0.0.1" or not host or len(host) != 1 or host[0].lower() != self.server.host:
            return False
        return bool(login and len(login) == 1 and hmac.compare_digest(login[0].encode("utf-8"), self.server.owner))

    def end_headers(self):
        self.send_header("Content-Security-Policy", "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'self'")
        super().end_headers()

    def send_json(self, status, data):
        encoded = json.dumps(data, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(encoded)

    def fail(self, status, message):
        self.send_json(status, {"error": message})

    def api_request_allowed(self, require_origin=False):
        origin = self.headers.get_all("Origin")
        fetch_site = self.headers.get_all("Sec-Fetch-Site")
        return ((not require_origin and origin is None or origin == [self.server.origin])
                and (fetch_site is None or fetch_site in (["same-origin"], ["none"])))

    def do_GET(self):
        if not self.authorized():
            self.fail(HTTPStatus.FORBIDDEN, "This log is available only to its Tailscale owner.")
            return
        if self.path not in (LOG_PATH, HEALTH_SYNC_PATH):
            self.send_asset(include_body=True)
            return
        if not self.api_request_allowed():
            self.fail(HTTPStatus.FORBIDDEN, "Use the Fitness Log page to view entries.")
            return
        try:
            result = self.server.store.read() if self.path == LOG_PATH else self.server.store.health_status()
        except (sqlite3.Error, ValueError):
            self.fail(HTTPStatus.SERVICE_UNAVAILABLE, "The shared log could not be read.")
            return
        self.send_json(HTTPStatus.OK, result)

    def do_HEAD(self):
        if not self.authorized():
            self.fail(HTTPStatus.FORBIDDEN, "This log is available only to its Tailscale owner.")
            return
        self.send_asset(include_body=False)

    def read_json(self, maximum):
        content_type = self.headers.get_all("Content-Type")
        if not content_type or len(content_type) != 1 or self.headers.get_content_type() != "application/json":
            raise InvalidRequest(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Send entries as JSON.")
        lengths = self.headers.get_all("Content-Length")
        if (self.headers.get("Transfer-Encoding") or not lengths or len(lengths) != 1
                or not re.fullmatch(r"[0-9]{1,10}", lengths[0])):
            raise InvalidRequest(HTTPStatus.BAD_REQUEST, "A single Content-Length is required.")
        length = int(lengths[0])
        if length > maximum:
            raise InvalidRequest(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "The request exceeds the size limit.")
        payload = self.rfile.read(length)
        if len(payload) != length:
            raise ValueError("The request body was incomplete.")
        return json.loads(payload.decode("utf-8"), parse_constant=reject_constant)

    def do_POST(self):
        if not self.authorized():
            self.fail(HTTPStatus.FORBIDDEN, "This log is available only to its Tailscale owner.")
            return
        if self.path != HEALTH_SYNC_PATH:
            self.fail(HTTPStatus.NOT_FOUND, "Unknown log endpoint.")
            return
        if self.headers.get_all("Origin") is not None or self.headers.get_all("Sec-Fetch-Site") is not None:
            self.fail(HTTPStatus.FORBIDDEN, "Use the iPhone companion to send automatic totals.")
            return
        try:
            payload = self.read_json(MAX_HEALTH_BODY)
            totals = clean_health_days(payload, datetime.now(self.server.timezone).date())
        except InvalidRequest as error:
            self.fail(error.status, str(error))
            return
        except ValueError as error:
            self.fail(HTTPStatus.BAD_REQUEST, str(error))
            return
        except (RecursionError, TimeoutError):
            self.fail(HTTPStatus.BAD_REQUEST, "The request body could not be read.")
            return
        try:
            result = self.server.store.sync_health(totals)
        except (sqlite3.Error, ValueError):
            self.fail(HTTPStatus.SERVICE_UNAVAILABLE, "The automatic totals could not be saved.")
            return
        self.send_json(HTTPStatus.OK, result)

    def do_PUT(self):
        if not self.authorized():
            self.fail(HTTPStatus.FORBIDDEN, "This log is available only to its Tailscale owner.")
            return
        if self.path != LOG_PATH:
            self.fail(HTTPStatus.NOT_FOUND, "Unknown log endpoint.")
            return
        if not self.api_request_allowed(require_origin=True):
            self.fail(HTTPStatus.FORBIDDEN, "Use the Fitness Log page to save entries.")
            return
        try:
            payload = self.read_json(MAX_BODY)
            if not isinstance(payload, dict) or payload.keys() != {"records", "revision"}:
                raise ValueError("Send records and a revision.")
            revision = payload["revision"]
            if type(revision) is not int or revision < 0:
                raise ValueError("Invalid revision.")
            records = clean_records(payload["records"])
        except InvalidRequest as error:
            self.fail(error.status, str(error))
            return
        except (ValueError, RecursionError, TimeoutError) as error:
            self.fail(HTTPStatus.BAD_REQUEST, f"Unable to read entries. {error}")
            return
        try:
            result = self.server.store.write(records, revision)
        except sqlite3.Error:
            self.fail(HTTPStatus.SERVICE_UNAVAILABLE, "The shared log could not be saved.")
            return
        if result is None:
            self.fail(HTTPStatus.CONFLICT, "The shared log changed. Refresh and try again.")
            return
        self.send_json(HTTPStatus.OK, result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True, help="Exact public-facing Tailscale Serve host, with port if nondefault.")
    parser.add_argument("--owner-file", type=Path, required=True, help="Private file containing the allowed Tailscale login.")
    parser.add_argument("--db", type=Path, required=True, help="Shared log database outside the served files.")
    parser.add_argument("--port", type=int, default=8788, help="Local loopback port to proxy to.")
    parser.add_argument("--timezone", default=os.environ.get("FITNESSLOG_TIMEZONE", "UTC"),
                        help="IANA timezone for Health reporting dates.")
    args = parser.parse_args()
    host = args.host.lower()
    if not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+(?::[0-9]{1,5})?", host):
        parser.error("Host must be the Tailscale DNS name and optional port, without a scheme or path.")
    os.umask(0o077)
    try:
        timezone = ZoneInfo(args.timezone)
        owner = read_owner(args.owner_file)
        store = LogStore(args.db)
        server = ThreadingHTTPServer(("127.0.0.1", args.port), SharedHandler)
    except (OSError, ValueError, sqlite3.Error, ZoneInfoNotFoundError) as error:
        parser.exit(1, f"Shared Fitness Log could not start: {error}\n")
    with server:
        server.host = host
        server.origin = f"https://{host}"
        server.owner = owner
        server.store = store
        server.timezone = timezone
        print(f"Shared Fitness Log listening on 127.0.0.1:{server.server_port} for {host}.", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
