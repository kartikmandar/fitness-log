"""Conditional single-set saves for the online owner journal."""

from contextlib import closing
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import hmac
import json
import re

from active_workout import MAX_REVISION, clock_identifier, entry_date
from offline_workouts import (
    MAX_OPERATION_RECEIPTS, OPERATION_FUTURE_MS, OPERATION_PATTERN, OfflineOperation, advance_operation_receipt_floor,
)
from rotation import scheduled_workout
from shared_server import ALL_WORKOUT_DAYS, EXERCISE_PATTERN, LogStore, clean_set


FIELDS = {"operationId", "draftScope", "date", "slot", "exerciseId", "target", "baseline", "set"}
ANNOTATIONS = {"setup", "note"}
MAX_SETS = 8
MAX_EXERCISES = 16
RECEIPT_DOMAIN = "owner-workout-set-v1"


class OwnerSetError(ValueError):
    def __init__(self, status, code, message, scope=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.scope = scope


def set_conflict():
    return OwnerSetError(409, "workout_set_conflict",
                         "This set or its workout changed. Review the saved workout before trying again.")


@dataclass(frozen=True)
class SetChange:
    identifier: str
    issued_ms: int
    scope: str
    day: date
    slot: str
    exercise: str
    number: int
    planned: bool
    baseline: dict | None
    measured: dict
    compact_baseline: list | None
    compact_revision: int | None
    clock_id: str | None

    def intent(self, operation):
        return operation.intent((RECEIPT_DOMAIN, self.scope, self.day.isoformat(), self.slot, self.exercise, self.number,
                                 self.planned, self.baseline, self.measured, self.compact_baseline, self.compact_revision,
                                 self.clock_id))


def measured_fields(values, *, include_position=False):
    excluded = ANNOTATIONS if include_position else ANNOTATIONS | {"plannedSetNumber"}
    return {name: value for name, value in values.items() if name not in excluded}


def parse_measurement(value, *, include_position=False):
    if not isinstance(value, dict) or value != measured_fields(value, include_position=include_position):
        raise ValueError("Send only set measurements. Use Save day for setup and set notes.")
    return clean_set(value, portable=True)


def parse_set_change(payload):
    compact_fields = {"compactBaseline", "compactRevision"}
    if not isinstance(payload, dict) or not FIELDS <= payload.keys() <= FIELDS | {"clockId"} | compact_fields:
        raise ValueError("Send one workout set, its target and baseline, a draft scope, and an operation ID.")
    identifier = payload["operationId"]
    match = OPERATION_PATTERN.fullmatch(identifier) if isinstance(identifier, str) else None
    if match is None:
        raise ValueError("Send a valid workout set operation ID.")
    scope = payload["draftScope"]
    if not isinstance(scope, str) or not re.fullmatch(r"[a-f0-9]{64}", scope):
        raise ValueError("Invalid workout draft scope.")
    day = entry_date(payload["date"])
    slot = payload["slot"]
    if slot not in ALL_WORKOUT_DAYS:
        raise ValueError("Choose a workout slot from Monday through Sunday.")
    exercise = payload["exerciseId"]
    if not isinstance(exercise, str) or not EXERCISE_PATTERN.fullmatch(exercise):
        raise ValueError("Send a valid workout exercise ID.")
    target = payload["target"]
    if not isinstance(target, dict) or target.keys() not in ({"setNumber"}, {"plannedSetNumber"}):
        raise ValueError("Choose one compact or planned set number.")
    planned = "plannedSetNumber" in target
    number = target["plannedSetNumber" if planned else "setNumber"]
    if type(number) is not int or not 1 <= number <= MAX_SETS:
        raise ValueError("Use a set number from 1 to 8.")
    baseline = None if payload["baseline"] is None else parse_measurement(payload["baseline"])
    measured = parse_measurement(payload["set"])
    compact = None
    compact_revision = None
    if planned:
        if compact_fields & payload.keys():
            raise ValueError("A planned set does not use a compact baseline.")
    else:
        anchor = payload.get("compactBaseline")
        compact_revision = payload.get("compactRevision")
        if not isinstance(anchor, list) or not number <= len(anchor) <= MAX_SETS or baseline is None:
            raise ValueError("An existing compact set needs its measured workout baseline.")
        if type(compact_revision) is not int or not 0 <= compact_revision <= MAX_REVISION:
            raise ValueError("An existing compact set needs its original journal revision.")
        compact = [parse_measurement(item, include_position=True) for item in anchor]
        row = compact[number - 1]
        if "plannedSetNumber" in row or row != baseline:
            raise ValueError("The compact baseline must include the same unpositioned set.")
    clock_id = clock_identifier(payload["clockId"]) if "clockId" in payload else None
    return SetChange(identifier, int(match[1]), scope, day, slot, exercise, number, planned,
                     baseline, measured, compact, compact_revision, clock_id)


def explicit_index(sets, number):
    return next((index for index, item in enumerate(sets) if item.get("plannedSetNumber") == number), None)


def planned_row_occupied(sets, number):
    positions = {item["plannedSetNumber"] for item in sets if "plannedSetNumber" in item}
    if number in positions:
        return True
    # Older sets fill the earliest unreserved rows, in compact storage order.
    occupied_legacy = len(sets) - len(positions)
    vacancies_through_target = sum(position not in positions for position in range(1, number + 1))
    return occupied_legacy >= vacancies_through_target


def changed_sets(change, sets):
    after = sets.copy()
    if change.planned:
        index = explicit_index(sets, change.number)
        if change.baseline is None:
            if len(sets) >= MAX_SETS or planned_row_occupied(sets, change.number):
                raise set_conflict()
            after.append({**change.measured, "plannedSetNumber": change.number})
            return after
        if index is None or measured_fields(sets[index]) != change.baseline:
            raise set_conflict()
    else:
        if [measured_fields(item, include_position=True) for item in sets] != change.compact_baseline:
            raise set_conflict()
        index = change.number - 1
    # Setup, notes, and the planned slot belong to the saved row. This endpoint edits measurements only.
    existing = {key: value for key, value in sets[index].items() if key in ANNOTATIONS | {"plannedSetNumber"}}
    after[index] = {**change.measured, **existing}
    return after


def confirmed_set_number(change, sets):
    if change.planned:
        index = explicit_index(sets, change.number)
        return None if index is None else index + 1
    expected = change.compact_baseline.copy()
    expected[change.number - 1] = change.measured
    # An ordinal can point at a different legacy set after a later deletion or reorder.
    if [measured_fields(item, include_position=True) for item in sets] == expected:
        return change.number
    return None


class OwnerSetStore:
    def __init__(self, connect, read_plan, clock, timezone):
        self.connect = connect
        self.read_plan = read_plan
        self.clock = clock
        self.timezone = timezone

    def save(self, payload, authorize):
        change = parse_set_change(payload)
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            scope = authorize(connection)
            if not hmac.compare_digest(change.scope, scope):
                raise OwnerSetError(409, "workout_set_scope_changed",
                                    "The Fitness Log sign-in or restored server changed. The set was not saved.", scope)
            result = self.apply(connection, change)
        if isinstance(result, OwnerSetError):
            result.scope = scope
            raise result
        return result, scope

    def apply(self, connection, change):
        epoch, stored_floor = connection.execute("SELECT epoch, receipt_floor_ms FROM offline_write_state WHERE id = 1").fetchone()
        operation = OfflineOperation(change.identifier, epoch, change.issued_ms)
        key = sha256(f"{RECEIPT_DOMAIN}\0{operation.identifier}".encode("ascii")).digest()
        intent = change.intent(operation)
        receipt = connection.execute("""
            SELECT epoch, intent, outcome, revision FROM offline_operation_receipts WHERE key = ?
        """, (key,)).fetchone()
        if receipt is not None and (receipt[0] != epoch or not hmac.compare_digest(receipt[1], intent)):
            return OwnerSetError(409, "workout_set_operation_reused", "This operation ID belongs to a different set update.")

        now = self.clock()
        now_ms = int(now.timestamp() * 1000)
        floor = advance_operation_receipt_floor(connection, operation, now_ms, epoch, stored_floor, receipt is not None)
        if operation.issued_ms < floor:
            return OwnerSetError(410, "workout_set_operation_expired", "This set save is too old to retry. Review the saved workout.")

        if receipt is not None and receipt[2] != "applied":
            return set_conflict()
        revision, serialized = connection.execute("SELECT revision, records FROM fitness_log WHERE id = 1").fetchone()
        records = json.loads(serialized)
        day = change.day.isoformat()
        entry = records.get(day) or {}
        if receipt is not None:
            return self.result(change, entry, revision, receipt[3], replayed=True)

        if operation.issued_ms > now_ms + OPERATION_FUTURE_MS:
            return OwnerSetError(400, "workout_set_clock", "Check this device's clock before saving this set.")
        if change.day > now.astimezone(self.timezone).date():
            return OwnerSetError(400, "workout_set_date", "Choose a workout date through today.")
        if connection.execute("SELECT count(*) FROM offline_operation_receipts").fetchone()[0] >= MAX_OPERATION_RECEIPTS:
            return OwnerSetError(503, "workout_set_receipt_capacity", "Workout save receipts are full. Try again later.")

        try:
            if change.compact_revision is not None and change.compact_revision != revision:
                # Identical legacy rows can change identity without changing their measured baseline.
                raise set_conflict()
            updated = self.update_entry(connection, change, records, entry)
        except OwnerSetError as error:
            self.write_receipt(connection, key, epoch, intent, operation.issued_ms, "baseline_conflict", None)
            return error
        records[day] = updated
        saved = LogStore.write_in_transaction(connection, records, revision, revision, serialized)
        applied_revision = saved["revision"]
        self.write_receipt(connection, key, epoch, intent, operation.issued_ms, "applied", applied_revision)
        return self.result(change, updated, applied_revision, applied_revision, replayed=False)

    def update_entry(self, connection, change, records, entry):
        if change.clock_id is not None:
            clock = connection.execute("""
                SELECT workout_date, slot FROM active_workout_clocks WHERE clock_id = ? AND status <> 'finished'
            """, (change.clock_id,)).fetchone()
            if tuple(clock or ()) != (change.day.isoformat(), change.slot):
                raise set_conflict()

        workouts = entry.get("workouts") or {}
        session = workouts.get(change.slot, {})
        sets = session.get(change.exercise, [])
        if not sets and (len(session) >= MAX_EXERCISES or not self.scheduled_exercise(connection, change, records, entry)):
            raise set_conflict()
        after = changed_sets(change, sets)
        return {**entry, "workouts": {**workouts, change.slot: {**session, change.exercise: after}}}

    def scheduled_exercise(self, connection, change, records, entry):
        quick = entry.get("quickWorkout")
        if quick and quick["slot"] == change.slot:
            return any(item["exerciseId"] == change.exercise for item in quick["exercises"])
        plan = self.read_plan(connection)
        if change.slot == ALL_WORKOUT_DAYS[change.day.weekday()]:
            routine_id, _ = scheduled_workout(plan, change.day, change.slot, records)
        else:
            routine_id = plan["schedule"].get(change.slot)
        routine = next((item for item in plan["routines"] if item["id"] == routine_id), None)
        if routine is None:
            return False
        replacements = (entry.get("exerciseSwaps") or {}).get(change.slot, {})
        return any(replacements.get(item["exerciseId"], item["exerciseId"]) == change.exercise
                   for item in routine["exercises"])

    @staticmethod
    def write_receipt(connection, key, epoch, intent, issued_ms, outcome, revision):
        connection.execute("INSERT INTO offline_operation_receipts VALUES (?, ?, ?, ?, ?, ?)",
                           (key, epoch, intent, issued_ms, outcome, revision))

    @staticmethod
    def result(change, entry, revision, applied_revision, *, replayed):
        sets = (entry.get("workouts") or {}).get(change.slot, {}).get(change.exercise, [])
        return {"operation": {"id": change.identifier, "appliedRevision": applied_revision, "replayed": replayed},
                "current": {"date": change.day.isoformat(), "revision": revision, "entry": entry or None,
                            "setNumber": confirmed_set_number(change, sets)}}
