"""Persist agent routine proposals for a separate, owner-approved change."""

from contextlib import closing
from datetime import UTC, date, datetime
import hashlib
import json
import sqlite3
import uuid

from agent_tokens import AgentTokenStore
from rotation import reporting_date, scheduled_workout
from routine_store import MAX_DATE_OVERRIDES, routine_has_set_targets, validate_routine
from shared_server import ALL_WORKOUT_DAYS


MAX_PENDING = 100
MAX_SAFE_REVISION = 9_007_199_254_740_991


class DraftError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def validated_revision(value):
    if type(value) is not int or not 0 <= value <= MAX_SAFE_REVISION:
        raise DraftError(400, "A valid plan revision is required.")
    return value


def serialize(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True, ensure_ascii=True)


def now_timestamp():
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def document(row):
    item = {
        "id": row["id"],
        "baseRevision": row["base_revision"],
        "status": row["status"],
        "before": json.loads(row["before_routine"]),
        "routine": json.loads(row["proposed_routine"]),
        "createdAt": row["created_at"],
        "resolvedAt": row["resolved_at"],
    }
    if row["schedule_change"] is not None:
        item["scheduleChange"] = json.loads(row["schedule_change"])
    return item


def journal_records(connection):
    row = connection.execute("SELECT records FROM fitness_log WHERE id = 1").fetchone()
    return json.loads(row["records"])


def scheduled_before(plan, day, records):
    weekday = ALL_WORKOUT_DAYS[day.weekday()]
    routine_id, context = scheduled_workout(plan, day, weekday, records)
    name = next((routine["name"] for routine in plan["routines"] if routine["id"] == routine_id), None)
    return {"routineId": routine_id, "name": name, **context}


def schedule_changed(change, plan, records, today):
    day = date.fromisoformat(change["date"])
    return day < today or scheduled_before(plan, day, records) != change["before"]


class RoutineDraftStore:
    def __init__(self, routines, catalog_ids, *, legacy_exercise_ids=(), timezone=UTC):
        self.routines = routines
        self.catalog_ids = frozenset(catalog_ids)
        self.legacy_exercise_ids = frozenset(legacy_exercise_ids)
        self.timezone = timezone
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS routine_drafts (
                    id TEXT PRIMARY KEY NOT NULL,
                    request_key TEXT UNIQUE NOT NULL,
                    token_id TEXT NOT NULL,
                    fingerprint BLOB NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('pending', 'applied', 'dismissed')),
                    base_revision INTEGER NOT NULL,
                    before_routine TEXT NOT NULL,
                    proposed_routine TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT,
                    schedule_change TEXT
                )
            """)
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(routine_drafts)")}
            if "schedule_change" not in columns:
                connection.execute("ALTER TABLE routine_drafts ADD COLUMN schedule_change TEXT")
            connection.execute("""
                CREATE INDEX IF NOT EXISTS routine_drafts_review_order
                ON routine_drafts(status, created_at DESC, id DESC)
            """)

    def connect(self):
        connection = self.routines.connect()
        connection.row_factory = sqlite3.Row
        return connection

    def submit(self, token_id, request_key, payload, *, allow_schedule=False):
        required = {"baseRevision", "routine"}
        if not isinstance(payload, dict) or not required <= payload.keys() or payload.keys() - (required | {"scheduleDate"}):
            raise DraftError(400, "Send a plan base revision, one proposed routine and an optional calendar date.")
        day = None
        if "scheduleDate" in payload:
            if not allow_schedule:
                raise DraftError(403, "A calendar proposal also requires routines:read and workouts:read.")
            day = reporting_date(payload["scheduleDate"])
            if day is None:
                raise DraftError(400, "Use a valid reporting date in YYYY-MM-DD format from 1901 through 9999.")
        revision = validated_revision(payload["baseRevision"])
        try:
            proposed = validate_routine(payload["routine"])
        except ValueError as error:
            raise DraftError(400, str(error)) from None
        if not proposed["exercises"]:
            raise DraftError(400, "A proposed routine needs at least one exercise.")
        exercise_ids = {exercise["exerciseId"] for exercise in proposed["exercises"]}
        proposed_json = serialize(proposed)
        intent = (revision, proposed) if day is None else (revision, proposed, day.isoformat())
        fingerprint = hashlib.sha256(serialize(intent).encode()).digest()
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if not AgentTokenStore.active(connection, token_id):
                raise DraftError(401, "A valid Fitness Log agent token is required.")
            existing = connection.execute(
                "SELECT * FROM routine_drafts WHERE request_key = ?", (request_key,),
            ).fetchone()
            if existing is not None:
                if existing["fingerprint"] != fingerprint or (day is not None and existing["token_id"] != token_id):
                    raise DraftError(409, "That idempotency key already belongs to a different routine draft.")
                return document(existing), True
            plan = self.routines.read_in_transaction(connection)
            if revision != plan["revision"]:
                raise DraftError(409, "The routine plan changed. Read the current revision before drafting again.")
            if connection.execute("SELECT COUNT(*) FROM routine_drafts WHERE status = 'pending'").fetchone()[0] >= MAX_PENDING:
                raise DraftError(409, "Review pending routine drafts before adding another.")
            before = next((routine for routine in plan["routines"] if routine["id"] == proposed["id"]), None)
            allowed_ids = self.catalog_ids | {exercise["id"] for exercise in plan["customExercises"]}
            if before is not None:
                # Recognized historical IDs may stay in this routine but cannot be introduced elsewhere.
                allowed_ids |= self.legacy_exercise_ids.intersection(exercise["exerciseId"] for exercise in before["exercises"])
            if not exercise_ids <= allowed_ids:
                raise DraftError(404, "A proposed exercise ID was not found in the library.")
            if before is None and len(plan["routines"]) >= 200:
                raise DraftError(409, "The routine plan already contains 200 routines.")
            change = None
            if day is not None:
                if day < datetime.now(self.timezone).date():
                    raise DraftError(400, "Choose today or a future date in the reporting timezone.")
                day_key = day.isoformat()
                overrides = plan.get("dateOverrides", {})
                if day_key not in overrides and len(overrides) >= MAX_DATE_OVERRIDES:
                    raise DraftError(409, "The routine plan already contains 730 date overrides.")
                change = {"date": day_key, "before": scheduled_before(plan, day, journal_records(connection))}
            if before == proposed and (change is None or plan.get("dateOverrides", {}).get(change["date"]) == proposed["id"]):
                raise DraftError(409, "The draft matches the current routine.")
            draft_id = uuid.uuid4().hex
            connection.execute("""
                INSERT INTO routine_drafts
                    (id, request_key, token_id, fingerprint, status, base_revision, before_routine,
                     proposed_routine, created_at, schedule_change)
                VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?)
            """, (draft_id, request_key, token_id, fingerprint, revision, serialize(before), proposed_json,
                  now_timestamp(), serialize(change) if change is not None else None))
            return self.get(connection, draft_id), False

    @staticmethod
    def get(connection, draft_id):
        row = connection.execute("SELECT * FROM routine_drafts WHERE id = ?", (draft_id,)).fetchone()
        if row is None:
            raise DraftError(404, "Routine draft not found.")
        return document(row)

    def mark_stale_schedules(self, items, plan, connection):
        dated = [item for item in items if item["status"] == "pending" and "scheduleChange" in item
                 and item["baseRevision"] == plan["revision"]]
        if dated:
            today = datetime.now(self.timezone).date()
            records = journal_records(connection)
            for item in dated:
                if schedule_changed(item["scheduleChange"], plan, records, today):
                    item["scheduleStale"] = True

    def review(self, draft_id):
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN")
            plan = self.routines.read_in_transaction(connection)
            item = self.get(connection, draft_id)
            self.mark_stale_schedules([item], plan, connection)
        return {"revision": plan["revision"], "item": item}

    def pending(self, offset=0, limit=20):
        if not 0 <= offset < MAX_PENDING or not 1 <= limit <= 50:
            raise DraftError(400, "Routine draft offset or limit is outside the review range.")
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN")
            plan = self.routines.read_in_transaction(connection)
            revision = plan["revision"]
            rows = connection.execute("""
                SELECT * FROM routine_drafts WHERE status = 'pending'
                ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?
            """, (limit + 1, offset)).fetchall()
            items = [document(row) for row in rows[:limit]]
            self.mark_stale_schedules(items, plan, connection)
        return {"revision": revision, "items": items,
                "nextOffset": offset + limit if len(rows) > limit else None}

    @staticmethod
    def resolve(connection, draft_id, status):
        connection.execute("""
            UPDATE routine_drafts SET status = ?, resolved_at = ? WHERE id = ?
        """, (status, now_timestamp(), draft_id))

    def apply(self, draft_id, revision, *, supports_set_targets=True, authorize=None):
        validated_revision(revision)
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if authorize is not None:
                authorize(connection)
            draft = self.get(connection, draft_id)
            plan = self.routines.read_in_transaction(connection)
            if revision != draft["baseRevision"]:
                raise DraftError(409, "Use the revision from this proposal when applying it.")
            if draft["status"] == "dismissed":
                raise DraftError(409, "This routine draft was dismissed.")
            proposal = draft["routine"]
            if not supports_set_targets and (routine_has_set_targets(draft["before"]) or routine_has_set_targets(proposal)):
                raise DraftError(409, "Reload Fitness Log before applying this proposal with per-set targets.")
            if draft["status"] == "applied":
                return {"draft": draft, "plan": plan}
            if revision != plan["revision"]:
                raise DraftError(409, "The current routine plan has changed. Request a new draft before applying it.")
            if change := draft.get("scheduleChange"):
                if schedule_changed(change, plan, journal_records(connection), datetime.now(self.timezone).date()):
                    raise DraftError(409, "The workout on this date changed, or the date passed. Request an updated proposal.")
                plan.setdefault("dateOverrides", {})[change["date"]] = proposal["id"]
            for index, item in enumerate(plan["routines"]):
                if item["id"] == proposal["id"]:
                    plan["routines"][index] = proposal
                    break
            else:
                plan["routines"].append(proposal)
            saved = self.routines.write_in_transaction(connection, plan)
            if saved is None:
                raise DraftError(409, "The routine plan changed before this proposal could be applied.")
            self.resolve(connection, draft_id, "applied")
            return {"draft": self.get(connection, draft_id), "plan": saved}

    def dismiss(self, draft_id, *, authorize=None):
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if authorize is not None:
                authorize(connection)
            draft = self.get(connection, draft_id)
            if draft["status"] == "applied":
                raise DraftError(409, "This routine draft was already applied.")
            if draft["status"] == "pending":
                self.resolve(connection, draft_id, "dismissed")
                draft = self.get(connection, draft_id)
            return draft
