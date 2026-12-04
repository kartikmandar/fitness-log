"""Owner-side snapshots and conditional replay for the offline workout editor."""

from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
import hmac
import json
import re
import secrets
from typing import NamedTuple

from rotation import RotationConflict, offline_progress, scheduled_workout, validate_completions
from shared_server import (
    ALL_WORKOUT_DAYS, DATE_PATTERN, LogStore, clean_exercise_swaps, clean_quick_workout, clean_rotation_completion,
    clean_workouts, preserve_workout_set_details, project_workout_set_details,
)


SNAPSHOT_DAYS = 56
EARLIEST_DATE = date(1901, 1, 1)
INSTALLATION_PATTERN = re.compile(r"[A-Za-z0-9_-]{32}")
UPDATE_FIELDS = {"installation", "timezone", "date", "baseline", "workouts"}
QUICK_UPDATE_FIELDS = {"quickBaseline", "quickWorkout"}
SWAP_UPDATE_FIELDS = {"exerciseSwapsBaseline", "exerciseSwaps", "planRevision"}
OPERATION_FIELDS = {"operationId", "writeEpoch"}
OPERATION_PATTERN = re.compile(r"([1-9][0-9]{0,14})\.[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
OPERATION_TTL_MS = 90 * 24 * 60 * 60 * 1000
OPERATION_FUTURE_MS = 5 * 60 * 1000
MAX_OPERATION_RECEIPTS = 10_000


class OfflineWorkoutConflict(ValueError):
    """The cached copy cannot safely update this installation or workout."""


class OfflineSetSidesRequired(ValueError):
    """This offline client cannot safely handle set side labels."""


class OfflineOperationError(ValueError):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code


class BaselineConflict(OfflineWorkoutConflict):
    """The selected day's saved workout content differs from its submitted baseline."""


class SwapPlanConflict(OfflineWorkoutConflict):
    """An offline replacement no longer fits the saved routine or exercises."""


class SwapUpdate(NamedTuple):
    baseline: dict
    target: dict
    plan_revision: int


class WorkoutUpdate(NamedTuple):
    installation: str
    day: str
    baseline: dict
    workouts: dict
    marker: dict | None
    quick_update: tuple | None
    swap_update: SwapUpdate | None


OUTCOME_ERRORS = {
    "baseline_conflict": (
        "offline_baseline_conflict", "Saved workouts changed. Review the current day before submitting another update.",
    ),
    "rotation_conflict": (
        "rotation_conflict", "The requested rotation completion no longer fits the saved plan. Refresh and review it.",
    ),
    "swap_plan_conflict": (
        "offline_swap_plan_conflict", "The exercise replacement no longer fits the saved plan. Review the current workout.",
    ),
}


@dataclass(frozen=True)
class OfflineOperation:
    identifier: str
    epoch: str
    issued_ms: int

    @property
    def key(self):
        return sha256(self.identifier.encode("ascii")).digest()

    def intent(self, update):
        # A receipt lacks the operation ID used as the HMAC key. Small workout values cannot be
        # tested from a receipt alone. Normalize numeric representations to match the day's CAS.
        encoded = json.dumps(canonical_intent(update), sort_keys=True, separators=(",", ":")).encode("ascii")
        return hmac.digest(self.identifier.encode("ascii"), encoded, "sha256")


def canonical_intent(value):
    if isinstance(value, dict):
        return {key: canonical_intent(field) for key, field in value.items()}
    if isinstance(value, (list, tuple)):
        return [canonical_intent(field) for field in value]
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def ensure_offline_write_state(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS offline_write_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            epoch TEXT NOT NULL,
            receipt_floor_ms INTEGER NOT NULL DEFAULT 0
        )
    """)
    connection.execute("INSERT OR IGNORE INTO offline_write_state (id, epoch) VALUES (1, ?)",
                       (secrets.token_urlsafe(24),))


def rotate_offline_write_epoch(connection):
    """Fence outstanding offline updates on the temporary database used by restore."""
    ensure_offline_write_state(connection)
    connection.execute("UPDATE offline_write_state SET epoch = ? WHERE id = 1", (secrets.token_urlsafe(24),))


def advance_operation_receipt_floor(connection, operation, now_ms, epoch, stored_floor, has_receipt):
    floor = max(stored_floor, now_ms - OPERATION_TTL_MS)
    if operation.epoch == epoch and floor > stored_floor and (not has_receipt or operation.issued_ms < floor):
        connection.execute("UPDATE offline_write_state SET receipt_floor_ms = ? WHERE id = 1", (floor,))
        connection.execute("DELETE FROM offline_operation_receipts WHERE issued_ms < ?", (floor,))
        connection.execute("""
            DELETE FROM offline_swap_plan_conflicts
            WHERE key NOT IN (SELECT key FROM offline_operation_receipts)
        """)
    return floor


def has_set_sides(workouts):
    return any("side" in work_set for session in workouts.values() for sets in session.values() for work_set in sets)


def now_utc():
    return datetime.now(UTC)


def read_swap_exercises(catalog_path, active_ids, redirects):
    active = dict.fromkeys(active_ids)
    listing = {}
    if catalog_path.is_file():
        with catalog_path.open(encoding="utf-8") as source:
            listing = json.load(source)
    for item in listing.get("exercises", []):
        if item["id"] in active:
            active[item["id"]] = item.get("tracking_type")
    # Keep timed built-ins in step with the workout cards. Unspecified tracking uses reps.
    for exercise_id in ("quad-set", "shoulder-blade-set", "shoulder-internal-rotation-hold"):
        if exercise_id in active:
            active[exercise_id] = "time"
    historical = {old: active[new] for old, new in redirects.items()}
    retired, tracking = listing.get("retired"), listing.get("retired_tracking")
    if isinstance(retired, dict) and isinstance(tracking, dict):
        for exercise_id, metadata in tracking.items():
            if (exercise_id in retired and exercise_id not in active and exercise_id not in historical
                    and isinstance(metadata, dict)):
                historical[exercise_id] = metadata.get("tracking_type")
    return active, historical


def measurement_type(tracking_type):
    if tracking_type in ("time", "time_weight"):
        return "time"
    return "distance_time" if tracking_type == "distance_time" else "reps"


def parse_update(payload, zone, *, supports_notes=True, supports_planned_set_numbers=True):
    if (not isinstance(payload, dict) or not UPDATE_FIELDS <= payload.keys()
            or payload.keys() - (UPDATE_FIELDS | QUICK_UPDATE_FIELDS | SWAP_UPDATE_FIELDS | OPERATION_FIELDS
                                   | {"rotationCompletion"})):
        raise ValueError("Send an installation, timezone, date, workout baseline and updated workouts.")
    operation = None
    if OPERATION_FIELDS & payload.keys():
        identifier, epoch = payload.get("operationId"), payload.get("writeEpoch")
        match = OPERATION_PATTERN.fullmatch(identifier) if isinstance(identifier, str) else None
        if match is None or not isinstance(epoch, str) or not INSTALLATION_PATTERN.fullmatch(epoch):
            raise ValueError("Send both a valid offline operation ID and write epoch.")
        operation = OfflineOperation(identifier, epoch, int(match[1]))
    quick_fields = QUICK_UPDATE_FIELDS & payload.keys()
    if quick_fields and quick_fields != QUICK_UPDATE_FIELDS:
        raise ValueError("Send both the Quick Workout baseline and update, using null when absent.")
    swap_fields = SWAP_UPDATE_FIELDS & payload.keys()
    if swap_fields and (swap_fields != SWAP_UPDATE_FIELDS or operation is None):
        raise ValueError("Send a keyed exercise replacement update with both maps and the saved plan revision.")
    installation, timezone, day = payload["installation"], payload["timezone"], payload["date"]
    if not isinstance(installation, str) or not INSTALLATION_PATTERN.fullmatch(installation):
        raise ValueError("Send a valid installation identifier.")
    if not isinstance(timezone, str) or not 1 <= len(timezone) <= 128:
        raise ValueError("Send a valid reporting timezone.")
    if timezone != zone:
        raise OfflineWorkoutConflict("The reporting timezone changed since this offline copy was prepared.")
    entry_date = date.fromisoformat(day) if isinstance(day, str) and DATE_PATTERN.fullmatch(day) else None
    if entry_date is None or entry_date < EARLIEST_DATE:
        raise ValueError("Send a reporting date from 1901 through today.")
    baseline, workouts = payload["baseline"], payload["workouts"]
    if not isinstance(baseline, dict) or not isinstance(workouts, dict):
        raise ValueError("Send a workout object for both the baseline and the update.")
    marker = clean_rotation_completion(payload["rotationCompletion"]) if "rotationCompletion" in payload else None
    capabilities = {"supports_notes": supports_notes, "supports_planned_set_numbers": supports_planned_set_numbers}
    baseline = clean_workouts(baseline, portable=True, **capabilities)
    workouts = clean_workouts(workouts, portable=True, **capabilities)
    quick_update = None
    if quick_fields:
        quick_baseline, quick_workout = payload["quickBaseline"], payload["quickWorkout"]
        if marker is not None and quick_workout is not None:
            raise ValueError("A Quick Workout cannot mark a training rotation complete.")
        quick_update = (
            clean_quick_workout(quick_baseline, entry_date, baseline) if quick_baseline is not None else None,
            clean_quick_workout(quick_workout, entry_date, workouts) if quick_workout is not None else None,
        )
    swap_update = None
    if swap_fields:
        plan_revision = payload["planRevision"]
        if type(plan_revision) is not int or not 0 <= plan_revision <= 9_007_199_254_740_991:
            raise ValueError("Send a valid plan revision for the exercise replacements.")
        before, target = ({} if (value := payload[key]) == {} else clean_exercise_swaps(value)
                          for key in ("exerciseSwapsBaseline", "exerciseSwaps"))
        swap_update = SwapUpdate(before, target, plan_revision)
    return WorkoutUpdate(installation, day, baseline, workouts, marker, quick_update, swap_update), operation


def prune_quick_workout(quick, workouts):
    if quick is None:
        return None
    session = workouts.get(quick["slot"], {})
    remaining = [item for item in quick["exercises"] if item["exerciseId"] in session]
    return {**quick, "exercises": remaining} if remaining else None


class OfflineWorkoutStore:
    """Compare only the selected day's workout fields in the journal transaction."""

    def __init__(self, connect, zone, units, *, read_plan=None, swap_exercises=None, read_favorite_ids=None, clock=now_utc):
        self.connect = connect
        self.zone = zone
        self.units = units
        self.read_plan = read_plan
        self.read_favorite_ids = read_favorite_ids
        self.swap_exercises = swap_exercises
        self.clock = clock
        with closing(self.connect()) as connection, connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS offline_installation (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    identifier TEXT NOT NULL
                )
            """)
            connection.execute(
                "INSERT OR IGNORE INTO offline_installation VALUES (1, ?)",
                (secrets.token_urlsafe(24),),
            )
            ensure_offline_write_state(connection)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS offline_operation_receipts (
                    key BLOB PRIMARY KEY NOT NULL,
                    epoch TEXT NOT NULL,
                    intent BLOB NOT NULL,
                    issued_ms INTEGER NOT NULL,
                    outcome TEXT NOT NULL CHECK (outcome IN ('applied', 'baseline_conflict', 'rotation_conflict')),
                    revision INTEGER,
                    CHECK ((outcome = 'applied') = (revision IS NOT NULL))
                )
            """)
            connection.execute("CREATE INDEX IF NOT EXISTS offline_receipts_issued ON offline_operation_receipts (issued_ms)")
            # Keep the existing receipt shape usable by deployments rolled back after an upgrade.
            connection.execute("""
                CREATE TABLE IF NOT EXISTS offline_swap_plan_conflicts (key BLOB PRIMARY KEY NOT NULL)
            """)

    @staticmethod
    def installation(connection):
        return connection.execute("SELECT identifier FROM offline_installation WHERE id = 1").fetchone()[0]

    def snapshot(self, *, include_quick=False, supports_sides=True, supports_notes=True,
                 supports_planned_set_numbers=True, include_swap_writes=False):
        today = self.today()
        first = max(EARLIEST_DATE, today - timedelta(days=SNAPSHOT_DAYS - 1)).isoformat()
        last = today.isoformat()
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN")
            installation = self.installation(connection)
            write_epoch = connection.execute("SELECT epoch FROM offline_write_state WHERE id = 1").fetchone()[0]
            serialized = connection.execute("SELECT records FROM fitness_log WHERE id = 1").fetchone()[0]
            plan = self.read_plan(connection) if self.read_plan else {}
            favorite_ids = self.read_favorite_ids(connection) if include_quick and self.read_favorite_ids else None
        records = json.loads(serialized)
        workouts = {}
        quick_workouts = {}
        exercise_swaps = {}
        for day, entry in records.items():
            if not first <= day <= last:
                continue
            if sessions := clean_workouts(entry.get("workouts"), portable=True):
                if not supports_sides and has_set_sides(sessions):
                    raise OfflineSetSidesRequired
                workouts[day] = project_workout_set_details(sessions, supports_notes=supports_notes,
                                                           supports_planned_set_numbers=supports_planned_set_numbers)
                if include_quick and "quickWorkout" in entry:
                    quick_workouts[day] = clean_quick_workout(entry["quickWorkout"], date.fromisoformat(day), sessions)
            if include_quick and "exerciseSwaps" in entry:
                exercise_swaps[day] = clean_exercise_swaps(entry["exerciseSwaps"])
        result = {
            "installation": installation, "writeEpoch": write_epoch, "timezone": self.zone.key, "units": self.units,
            "firstDate": first, "workouts": workouts,
        }
        if (progress := offline_progress(plan, records, first, last)) is not None:
            result["rotationProgress"] = progress
        if include_quick:
            result["quickWorkouts"] = quick_workouts
            if favorite_ids is not None:
                result["favoriteExerciseIds"] = favorite_ids
            if exercise_swaps:
                result["exerciseSwaps"] = exercise_swaps
            if include_swap_writes and supports_sides and self.swap_exercises is not None and "revision" in plan:
                result.update(exerciseSwapWrites=1, planRevision=plan["revision"])
        return result

    def review_day(self, day, require_owner, *, supports_sides, supports_notes, supports_planned_set_numbers):
        selected = date.fromisoformat(day) if isinstance(day, str) and DATE_PATTERN.fullmatch(day) else None
        if selected is None or not EARLIEST_DATE <= selected <= self.today():
            raise ValueError("Send a reporting date from 1901 through today.")
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN")
            require_owner(connection)
            installation = self.installation(connection)
            write_epoch = connection.execute("SELECT epoch FROM offline_write_state WHERE id = 1").fetchone()[0]
            revision, serialized = connection.execute("SELECT revision, records FROM fitness_log WHERE id = 1").fetchone()
        current = self.current_day(day, revision, json.loads(serialized).get(day, {}))
        if not supports_sides and has_set_sides(current["workouts"]):
            raise OfflineSetSidesRequired
        current["workouts"] = project_workout_set_details(current["workouts"], supports_notes=supports_notes,
                                                           supports_planned_set_numbers=supports_planned_set_numbers)
        return {"installation": installation, "writeEpoch": write_epoch, "timezone": self.zone.key, "current": current}

    def today(self):
        return self.clock().astimezone(self.zone).date()

    def apply(self, payload, *, supports_sides=True, supports_notes=True, supports_planned_set_numbers=True):
        capabilities = {"supports_notes": supports_notes, "supports_planned_set_numbers": supports_planned_set_numbers}
        update, operation = parse_update(payload, self.zone.key, **capabilities)
        if operation is not None and not supports_sides:
            raise OfflineSetSidesRequired
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if update.installation != self.installation(connection):
                raise OfflineWorkoutConflict("The offline copy belongs to a different Fitness Log installation.")
            now = self.clock()
            today = now.astimezone(self.zone).date()
            if operation is not None:
                result = self.apply_operation(connection, update, operation, now, today, **capabilities)
            else:
                result, _ = self.apply_day(connection, update, today, supports_sides=supports_sides, **capabilities)
        # A terminal conflict is returned only after its receipt commits.
        if isinstance(result, OfflineOperationError):
            raise result
        if not (supports_notes and supports_planned_set_numbers):
            day_view = result["current"] if operation is not None else result
            day_view["workouts"] = project_workout_set_details(day_view["workouts"], **capabilities)
        return result

    def apply_operation(self, connection, update, operation, now, today, *, supports_notes=True,
                        supports_planned_set_numbers=True):
        day = update.day
        key = operation.key
        # A retry started before this upgrade must still hash the old six-field tuple.
        intent_update = update if update.swap_update is not None else update[:6]
        intent = operation.intent((operation.epoch, self.zone.key, intent_update))
        epoch, stored_floor = connection.execute("SELECT epoch, receipt_floor_ms FROM offline_write_state WHERE id = 1").fetchone()
        receipt = connection.execute("""
            SELECT receipt.epoch, receipt.intent, receipt.outcome, receipt.revision, detail.key IS NOT NULL
            FROM offline_operation_receipts AS receipt
            LEFT JOIN offline_swap_plan_conflicts AS detail ON receipt.key = detail.key
            WHERE receipt.key = ?
        """, (key,)).fetchone()
        if receipt is not None and (receipt[0] != operation.epoch or not hmac.compare_digest(receipt[1], intent)):
            return OfflineOperationError(409, "offline_operation_reused", "This operation ID belongs to a different update.")
        if receipt is None and operation.epoch != epoch:
            return OfflineOperationError(409, "offline_epoch_changed", "This installation was restored or changed. Review the saved workout before syncing this update.")

        now_ms = int(now.timestamp() * 1000)
        floor = advance_operation_receipt_floor(connection, operation, now_ms, epoch, stored_floor, receipt is not None)
        if operation.issued_ms < floor:
            return OfflineOperationError(410, "offline_operation_expired", "This operation is too old to retry. Review the saved workout before syncing it again.")

        if receipt is not None:
            outcome, applied_revision, swap_plan_conflict = receipt[2:]
            if swap_plan_conflict:
                outcome = "swap_plan_conflict"
            if outcome != "applied":
                return OfflineOperationError(409, *OUTCOME_ERRORS[outcome])
            revision, serialized = connection.execute("SELECT revision, records FROM fitness_log WHERE id = 1").fetchone()
            entry = json.loads(serialized).get(day, {})
            return self.operation_result(operation.identifier, applied_revision, day, revision, entry, replayed=True)

        if operation.issued_ms > now_ms + OPERATION_FUTURE_MS:
            return OfflineOperationError(400, "offline_operation_clock", "Check this device's clock before syncing the workout.")
        count = connection.execute("SELECT count(*) FROM offline_operation_receipts").fetchone()[0]
        if count >= MAX_OPERATION_RECEIPTS:
            return OfflineOperationError(503, "offline_operation_capacity", "Workout sync receipts are full. Try again after the retention window.")
        applied_revision = None
        try:
            saved, entry = self.apply_day(connection, update, today, strict=True, supports_notes=supports_notes,
                                          supports_planned_set_numbers=supports_planned_set_numbers)
        except BaselineConflict:
            outcome = "baseline_conflict"
        except RotationConflict:
            outcome = "rotation_conflict"
        except SwapPlanConflict:
            outcome = "swap_plan_conflict"
        else:
            outcome, applied_revision = "applied", saved["revision"]
        connection.execute("INSERT INTO offline_operation_receipts VALUES (?, ?, ?, ?, ?, ?)",
                           (key, operation.epoch, intent, operation.issued_ms,
                            "baseline_conflict" if outcome == "swap_plan_conflict" else outcome, applied_revision))
        if outcome == "swap_plan_conflict":
            connection.execute("INSERT INTO offline_swap_plan_conflicts VALUES (?)", (key,))
        if outcome != "applied":
            return OfflineOperationError(409, *OUTCOME_ERRORS[outcome])
        return self.operation_result(operation.identifier, applied_revision, day, applied_revision, entry, replayed=False)

    @staticmethod
    def current_day(day, revision, entry):
        return {
            "date": day, "revision": revision, "workouts": clean_workouts(entry.get("workouts"), portable=True),
            "quickWorkout": entry.get("quickWorkout"), "rotationCompletion": entry.get("rotationCompletion"),
            "exerciseSwaps": entry.get("exerciseSwaps", {}),
        }

    @classmethod
    def operation_result(cls, identifier, applied_revision, day, revision, entry, *, replayed):
        return {
            "operation": {"id": identifier, "appliedRevision": applied_revision, "replayed": replayed},
            "current": cls.current_day(day, revision, entry),
        }

    def validate_swap_additions(self, connection, update, records, today, quick_workouts):
        swaps = update.swap_update
        additions = {
            slot: {source: target for source, target in pairs.items() if swaps.baseline.get(slot, {}).get(source) != target}
            for slot, pairs in swaps.target.items()
        }
        if not any(additions.values()):
            return
        plan = self.read_plan(connection) if self.read_plan else {}
        if self.swap_exercises is None or plan.get("revision") != swaps.plan_revision:
            raise SwapPlanConflict
        active, historical = self.swap_exercises
        custom = {item["id"] for item in plan["customExercises"]}
        routines = {item["id"]: item for item in plan["routines"]}
        day = date.fromisoformat(update.day)
        day_slot = ALL_WORKOUT_DAYS[day.weekday()]
        quick_slots = {quick["slot"] for quick in quick_workouts if quick is not None}

        def measurements(exercise):
            tracking_type = None if exercise in custom else active.get(exercise, historical.get(exercise))
            return measurement_type(tracking_type)

        for slot, pairs in additions.items():
            if not pairs:
                continue
            if slot in quick_slots:
                raise SwapPlanConflict
            if slot == day_slot:
                routine_id, assignment = scheduled_workout(plan, day, slot, records)
                if (rotation := assignment.get("rotation")) and day != today and not rotation["completed"]:
                    raise SwapPlanConflict
            else:
                routine_id = plan["schedule"].get(slot)
            routine = routines.get(routine_id)
            planned = {item["exerciseId"] for item in routine["exercises"]} if routine else set()
            for source, target in pairs.items():
                if (source not in planned or target in planned or (target not in active and target not in custom)
                        or measurements(source) != measurements(target)):
                    raise SwapPlanConflict

    def apply_day(self, connection, update, today, *, supports_sides=True, supports_notes=True,
                  supports_planned_set_numbers=True, strict=False):
        _, day, baseline, workouts, marker, quick_update, swap_update = update
        if day > today.isoformat():
            raise ValueError("Send a reporting date from 1901 through today.")
        revision, serialized = connection.execute("SELECT revision, records FROM fitness_log WHERE id = 1").fetchone()
        records = json.loads(serialized)
        entry = records.get(day, {})
        stored_workouts = clean_workouts(entry.get("workouts"), portable=True)
        capabilities = {"supports_notes": supports_notes, "supports_planned_set_numbers": supports_planned_set_numbers}
        current = project_workout_set_details(stored_workouts, **capabilities)
        target_workouts = preserve_workout_set_details(stored_workouts, workouts, **capabilities)
        current_quick = entry.get("quickWorkout")
        current_swaps = entry.get("exerciseSwaps", {})
        new_marker = marker is not None and marker != entry.get("rotationCompletion")
        quick_changed = quick_update is not None and quick_update[1] != current_quick
        if (not supports_sides and (workouts != current or quick_changed or new_marker)
                and (has_set_sides(current) or has_set_sides(workouts))):
            raise OfflineSetSidesRequired
        if quick_update is None:
            if current != baseline and (strict or current != workouts):
                raise BaselineConflict("Saved workout sets changed since this offline copy was prepared.")
            target_quick = current_quick if current == workouts else prune_quick_workout(current_quick, workouts)
        else:
            baseline_quick, target_quick = quick_update
            if (current, current_quick) != (baseline, baseline_quick) and (strict or (current, current_quick) != (workouts, target_quick)):
                raise BaselineConflict("Saved sets or Quick Workout details changed since this offline copy was prepared.")

        target_swaps = current_swaps
        if swap_update is not None:
            if current_swaps != swap_update.baseline:
                raise BaselineConflict("Saved exercise replacements changed since this offline copy was prepared.")
            self.validate_swap_additions(connection, update, records, today, (current_quick, target_quick))
            target_swaps = swap_update.target

        if new_marker:
            if "rotationCompletion" in entry:
                raise RotationConflict("This date already has a saved rotation completion.")
            plan = self.read_plan(connection) if self.read_plan else {}
            entry = {**entry, "rotationCompletion": marker}
            proposed = {**records, day: entry}
            validate_completions(plan, records, proposed, {day: marker}, today)
            records = proposed

        changed = (current, current_quick, current_swaps) != (workouts, target_quick, target_swaps)
        if changed:
            if target_quick is None:
                entry.pop("quickWorkout", None)
            else:
                entry["quickWorkout"] = target_quick
            for field, content in (("workouts", target_workouts), ("exerciseSwaps", target_swaps)):
                if content:
                    entry[field] = content
                else:
                    entry.pop(field, None)
            if any(value is not None and value != "" and value != {} for value in entry.values()):
                records[day] = entry
            else:
                records.pop(day, None)
        if new_marker or changed:
            saved = LogStore.write_in_transaction(connection, records, revision, revision, serialized)
            revision = saved["revision"]
        result = {"date": day, "workouts": target_workouts, "revision": revision}
        if marker is not None:
            result["rotationCompletion"] = marker
        if quick_update is not None:
            result["quickWorkout"] = target_quick
        return result, records.get(day, {})
