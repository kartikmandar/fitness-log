"""Persist dated exercise replacements for explicit owner approval."""

from contextlib import closing
from dataclasses import dataclass
from datetime import date
import hashlib
import json
import sqlite3
import uuid

from agent_tokens import AgentTokenStore
from offline_workouts import SwapUpdate, WorkoutUpdate
from rotation import reporting_date, scheduled_workout
from routine_drafts import DraftError, MAX_PENDING, now_timestamp, serialize, validated_revision
from shared_server import ALL_WORKOUT_DAYS, EXERCISE_PATTERN, clean_exercise_swaps


FIELDS = {"basePlanRevision", "date", "sourceExerciseId", "replacementExerciseId"}
STALE = "The dated workout or replacement changed, or the date passed. Request an updated proposal."


@dataclass(frozen=True)
class SwapIntent:
    revision: int
    day: date
    source: str
    replacement: str

    @property
    def day_key(self):
        return self.day.isoformat()

    @property
    def slot(self):
        return ALL_WORKOUT_DAYS[self.day.weekday()]

    @classmethod
    def parse(cls, payload):
        if not isinstance(payload, dict) or payload.keys() != FIELDS:
            raise DraftError(400, "Send the plan revision, date, and exact source and replacement exercise IDs.")
        day = reporting_date(payload["date"])
        if day is None:
            raise DraftError(400, "Use a valid reporting date in YYYY-MM-DD format from 1901 through 9999.")
        revision = validated_revision(payload["basePlanRevision"])
        source, replacement = payload["sourceExerciseId"], payload["replacementExerciseId"]
        if any(not isinstance(value, str) or not EXERCISE_PATTERN.fullmatch(value) for value in (source, replacement)):
            raise DraftError(400, "Use exact source and replacement exercise IDs.")
        if source == replacement:
            raise DraftError(400, "Choose a different replacement exercise.")
        return cls(revision, day, source, replacement)


def receipt(row, *, owner=False):
    item = {
        "id": row["id"],
        "status": row["status"],
        "date": row["day"],
        "slot": row["slot"],
        "sourceExerciseId": row["source_exercise_id"],
        "replacementExerciseId": row["replacement_exercise_id"],
        "basePlanRevision": row["base_plan_revision"],
    }
    if row["before_replacement_id"] is not None and (owner or row["before_replacement_public"]):
        item["beforeReplacementId"] = row["before_replacement_id"]
    return item


class WorkoutSwapDraftStore:
    def __init__(self, store, routines, offline_workouts, timezone, *, exercise_names):
        self.store = store
        self.routines = routines
        self.offline_workouts = offline_workouts
        self.timezone = timezone
        self.exercise_names = dict(exercise_names)
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS workout_swap_drafts (
                    id TEXT PRIMARY KEY NOT NULL,
                    request_key TEXT UNIQUE NOT NULL,
                    token_id TEXT NOT NULL,
                    fingerprint BLOB NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('pending', 'applied', 'dismissed')),
                    base_plan_revision INTEGER NOT NULL,
                    day TEXT NOT NULL,
                    slot TEXT NOT NULL,
                    source_exercise_id TEXT NOT NULL,
                    replacement_exercise_id TEXT NOT NULL,
                    before_replacement_id TEXT,
                    before_replacement_public INTEGER NOT NULL CHECK (before_replacement_public IN (0, 1)),
                    scheduled_context TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT
                )
            """)
            connection.execute("""
                CREATE INDEX IF NOT EXISTS workout_swap_drafts_review_order
                ON workout_swap_drafts (status, created_at DESC, id DESC)
            """)

    def connect(self):
        connection = self.store.connect()
        connection.row_factory = sqlite3.Row
        return connection

    def today(self):
        return self.offline_workouts.clock().astimezone(self.timezone).date()

    def prepare(self, connection, intent, plan, records, today):
        if intent.day < today:
            raise DraftError(400, "Choose today or a future date in the reporting timezone.")
        if intent.revision != plan["revision"]:
            raise DraftError(409, "The routine plan changed. Read the current revision before drafting again.")

        active, historical = self.offline_workouts.swap_exercises or ({}, {})
        public = active.keys() | historical.keys() | self.exercise_names.keys()
        custom = {item["id"] for item in plan["customExercises"]}
        source, replacement = intent.source, intent.replacement
        if source in custom or replacement in custom or source not in public or replacement not in active:
            raise DraftError(404, "A proposed exercise is unavailable for this workout.")

        entry = records.get(intent.day_key, {})
        routine_id, assignment = scheduled_workout(plan, intent.day, intent.slot, records)
        if entry.get("rotationCompletion") or assignment.get("rotation", {}).get("completed"):
            raise DraftError(409, "This workout already has a saved rotation completion.")
        if assignment["source"] == "rotation" and intent.day > today:
            raise DraftError(409, "Wait until the rotation assigns a workout on its reporting date.")
        if routine_id is None:
            raise DraftError(409, "There is no scheduled workout on this date.")

        swaps = entry.get("exerciseSwaps", {})
        pairs = swaps.get(intent.slot, {})
        before = pairs.get(source)
        if before == replacement:
            raise DraftError(409, "This exercise is already the saved replacement.")
        try:
            merged = clean_exercise_swaps({**swaps, intent.slot: {**pairs, source: replacement}})
            update = WorkoutUpdate("", intent.day_key, {}, {}, None, None, SwapUpdate(swaps, merged, intent.revision))
            self.offline_workouts.validate_swap_additions(connection, update, records, today, (entry.get("quickWorkout"),))
        except ValueError:
            raise DraftError(409, "The replacement does not fit the dated workout. Choose a compatible exercise outside the workout.") from None

        before_public = before in public and before not in custom
        return before, before_public, {"routineId": routine_id, **assignment}, merged

    def submit(self, token_id, request_key, payload):
        intent = SwapIntent.parse(payload)
        fingerprint = hashlib.sha256(serialize(payload).encode("ascii")).digest()
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if not AgentTokenStore.active(connection, token_id):
                raise DraftError(401, "A valid Fitness Log agent token is required.")
            previous = connection.execute(
                "SELECT * FROM workout_swap_drafts WHERE request_key = ?", (request_key,),
            ).fetchone()
            if previous is not None:
                if previous["token_id"] != token_id or previous["fingerprint"] != fingerprint:
                    raise DraftError(409, "That idempotency key already belongs to a different replacement proposal.")
                return receipt(previous), True

            if connection.execute("SELECT COUNT(*) FROM workout_swap_drafts WHERE status = 'pending'").fetchone()[0] >= MAX_PENDING:
                raise DraftError(409, "Review pending replacement proposals before adding another.")
            plan = self.routines.read_in_transaction(connection)
            records = self.store.read_in_transaction(connection)["records"]
            before, before_public, context, _ = self.prepare(connection, intent, plan, records, self.today())
            draft_id = uuid.uuid4().hex
            connection.execute("""
                INSERT INTO workout_swap_drafts (
                    id, request_key, token_id, fingerprint, status, base_plan_revision, day, slot,
                    source_exercise_id, replacement_exercise_id, before_replacement_id, before_replacement_public,
                    scheduled_context, created_at
                ) VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (draft_id, request_key, token_id, fingerprint, intent.revision, intent.day_key, intent.slot,
                  intent.source, intent.replacement, before, before_public, serialize(context), now_timestamp()))
            return receipt(self.get(connection, draft_id)), False

    @staticmethod
    def get(connection, draft_id):
        row = connection.execute("SELECT * FROM workout_swap_drafts WHERE id = ?", (draft_id,)).fetchone()
        if row is None:
            raise DraftError(404, "Replacement proposal not found.")
        return row

    def prospective_swaps(self, connection, row, plan, records, today):
        intent = SwapIntent(row["base_plan_revision"], date.fromisoformat(row["day"]),
                            row["source_exercise_id"], row["replacement_exercise_id"])
        try:
            before, _, context, merged = self.prepare(connection, intent, plan, records, today)
        except DraftError:
            return None
        if before != row["before_replacement_id"] or serialize(context) != row["scheduled_context"]:
            return None
        return merged

    def owner_item(self, row, plan, *, stale=False):
        names = {**self.exercise_names, **{item["id"]: item["name"] for item in plan["customExercises"]}}
        item = receipt(row, owner=True)
        for key, name_key in (("sourceExerciseId", "sourceName"), ("replacementExerciseId", "replacementName"),
                              ("beforeReplacementId", "beforeReplacementName")):
            if exercise_id := item.get(key):
                item[name_key] = names.get(exercise_id, exercise_id)
        return {**item, "stale": stale}

    def review(self, draft_id):
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN")
            row = self.get(connection, draft_id)
            plan = self.routines.read_in_transaction(connection)
            records = self.store.read_in_transaction(connection)["records"]
            stale = row["status"] == "pending" and self.prospective_swaps(connection, row, plan, records, self.today()) is None
            return {"item": self.owner_item(row, plan, stale=stale)}

    def pending(self, offset=0, limit=20):
        if type(offset) is not int or type(limit) is not int or not 0 <= offset < MAX_PENDING or not 1 <= limit <= 50:
            raise DraftError(400, "Replacement proposal offset or limit is outside the review range.")
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN")
            rows = connection.execute("""
                SELECT * FROM workout_swap_drafts WHERE status = 'pending'
                ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?
            """, (limit + 1, offset)).fetchall()
            plan = self.routines.read_in_transaction(connection)
            records = self.store.read_in_transaction(connection)["records"]
            today = self.today()
            items = [self.owner_item(row, plan, stale=self.prospective_swaps(connection, row, plan, records, today) is None)
                     for row in rows[:limit]]
            return {"items": items, "nextOffset": offset + limit if len(rows) > limit else None}

    @staticmethod
    def resolve(connection, draft_id, status):
        connection.execute("UPDATE workout_swap_drafts SET status = ?, resolved_at = ? WHERE id = ?",
                           (status, now_timestamp(), draft_id))

    def apply(self, draft_id, *, authorize=None):
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if authorize is not None:
                authorize(connection)
            row = self.get(connection, draft_id)
            if row["status"] == "dismissed":
                raise DraftError(409, "This replacement proposal was dismissed.")
            plan = self.routines.read_in_transaction(connection)
            if row["status"] == "applied":
                return {"item": self.owner_item(row, plan)}

            revision, serialized = connection.execute("SELECT revision, records FROM fitness_log WHERE id = 1").fetchone()
            records = json.loads(serialized)
            swaps = self.prospective_swaps(connection, row, plan, records, self.today())
            if swaps is None:
                raise DraftError(409, STALE)
            day = row["day"]
            records[day] = {**records.get(day, {}), "exerciseSwaps": swaps}
            self.store.write_in_transaction(connection, records, revision, revision, serialized)
            self.resolve(connection, draft_id, "applied")
            return {"item": self.owner_item(self.get(connection, draft_id), plan)}

    def dismiss(self, draft_id, *, authorize=None):
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if authorize is not None:
                authorize(connection)
            row = self.get(connection, draft_id)
            if row["status"] == "applied":
                raise DraftError(409, "This replacement proposal was already applied.")
            if row["status"] == "pending":
                self.resolve(connection, draft_id, "dismissed")
                row = self.get(connection, draft_id)
            return {"item": self.owner_item(row, self.routines.read_in_transaction(connection))}
