"""Shared workout clocks and scoped active context, stored apart from sets and routines."""

from contextlib import closing
from datetime import date, datetime, timedelta
import re
import sqlite3
from time import time

from shared_server import ALL_WORKOUT_DAYS, DATE_PATTERN, EARLIEST_TRAINING_DATE


CLOCK_ID = re.compile(r"[a-f0-9]{32}")
MAX_REVISION = 2 ** 53 - 1
MAX_DURATION_ENTRY_SECONDS = 86400
DURATION_ENTRY_PAGE_SIZE = 20
DURATION_TABLES = """
    FROM active_workout_clocks AS clock
    LEFT JOIN workout_duration_edits AS edit ON edit.clock_id = clock.clock_id
"""
EFFECTIVE_SECONDS = "COALESCE(edit.corrected_seconds, clock.elapsed_seconds)"
INCLUDED_DURATION = "clock.status = 'finished' AND COALESCE(edit.is_excluded, 0) = 0"
DURATION_ENTRY_SELECT = f"""
    SELECT clock.*, {EFFECTIVE_SECONDS} AS effective_seconds, edit.corrected_seconds,
           COALESCE(edit.source, 'timer') AS source, COALESCE(edit.revision, 0) AS correction_revision,
           COALESCE(edit.is_excluded, 0) AS is_excluded
    {DURATION_TABLES}
"""
DURATION_WINDOWS = {str(weeks): weeks for weeks in (4, 8, 12, 26)}
EARLIEST_TRAINING_WEEK = EARLIEST_TRAINING_DATE - timedelta(days=EARLIEST_TRAINING_DATE.weekday())
TRANSITIONS = {
    "pause": ({"running"}, "paused"),
    "resume": ({"paused"}, "running"),
    "finish": ({"running", "paused"}, "finished"),
}


class ClockConflict(Exception):
    """The request no longer matches the state of a clock or duration entry."""


def workout_date(day):
    if not isinstance(day, str) or not DATE_PATTERN.fullmatch(day):
        raise ValueError("Use a workout date in YYYY-MM-DD format.")
    try:
        return date.fromisoformat(day)
    except ValueError:
        raise ValueError("Use a valid workout calendar date.") from None


def workout_context(day, slot):
    workout_date(day)
    if slot not in ALL_WORKOUT_DAYS:
        raise ValueError("Choose a workout slot from Monday through Sunday.")
    return day, slot


def clock_identifier(value):
    if not isinstance(value, str) or not CLOCK_ID.fullmatch(value):
        raise ValueError("Use a workout clock ID with 32 lowercase hexadecimal characters.")
    return value


def entry_date(day):
    result = workout_date(day)
    if result < EARLIEST_TRAINING_DATE:
        raise ValueError("Use a workout date in 1901 or later.")
    return result


def clock_request(payload, *, start_id=None):
    if not isinstance(payload, dict) or not isinstance(payload.get("action"), str):
        raise ValueError("Send a workout clock action.")
    action = payload["action"]
    if action == "start" and start_id is not None:
        if payload.keys() != {"action", "date", "slot"}:
            raise ValueError("Send the start action, workout date and slot.")
        payload = {**payload, "id": start_id}
    identifier = clock_identifier(payload.get("id"))
    if action == "start" and payload.keys() == {"action", "id", "date", "slot"}:
        return action, identifier, workout_context(payload["date"], payload["slot"])
    if action not in TRANSITIONS or payload.keys() != {"action", "id", "revision"}:
        raise ValueError("Use a supported workout clock action with its required fields.")
    revision = payload["revision"]
    if type(revision) is not int or not 1 <= revision <= MAX_REVISION:
        raise ValueError("Use a positive workout clock revision.")
    return action, identifier, revision


def check_duration_entry(payload):
    if not isinstance(payload, dict):
        raise ValueError("Send a workout duration entry action.")
    action = payload.get("action")
    clock_identifier(payload.get("id"))
    if action == "add" and payload.keys() == {"action", "id", "date", "slot", "seconds"}:
        workout_context(payload["date"], payload["slot"])
        entry_date(payload["date"])
    elif action == "update" and payload.keys() == {"action", "id", "revision", "seconds", "excluded"}:
        if type(payload["revision"]) is not int or not 0 <= payload["revision"] <= MAX_REVISION:
            raise ValueError("Use a nonnegative workout duration revision.")
        if type(payload["excluded"]) is not bool:
            raise ValueError("Set excluded to true or false.")
        if payload["seconds"] is None:
            return
    else:
        raise ValueError("Use a supported workout duration action with its required fields.")
    if type(payload["seconds"]) is not int or not 0 <= payload["seconds"] <= MAX_DURATION_ENTRY_SECONDS:
        raise ValueError("Use a whole duration from 0 to 86400 seconds.")


def duration_entry_document(row):
    return {
        "id": row["clock_id"], "date": row["workout_date"], "slot": row["slot"],
        "revision": row["correction_revision"], "seconds": row["effective_seconds"],
        "originalSeconds": row["elapsed_seconds"], "excluded": bool(row["is_excluded"]), "source": row["source"],
    }


def clock_document(row, seconds=None):
    if row is None:
        return None
    return {
        "id": row["clock_id"], "date": row["workout_date"], "slot": row["slot"], "revision": row["revision"],
        "status": row["status"], "startedAt": row["started_at"], "resumedAt": row["resumed_at"],
        "elapsedSeconds": row["elapsed_seconds"] if seconds is None else seconds, "finishedAt": row["finished_at"],
    }


def clock_context_document(row, now, *, include_identity=False):
    if row is None:
        return None
    elapsed = row["elapsed_seconds"]
    if row["status"] == "running":
        elapsed += max(0, now - row["resumed_at"])
    context = {"date": row["workout_date"], "slot": row["slot"], "status": row["status"], "elapsedSeconds": elapsed}
    if include_identity:
        context.update(id=row["clock_id"], revision=row["revision"])
    return context


def duration_window(today, week_text, weeks_text):
    current = today - timedelta(days=today.weekday())
    if weeks_text not in DURATION_WINDOWS:
        raise ValueError("Choose a duration trend of 4, 8, 12 or 26 weeks.")
    if week_text is None:
        return current, current, DURATION_WINDOWS[weeks_text]
    if not isinstance(week_text, str) or not DATE_PATTERN.fullmatch(week_text):
        raise ValueError("Use a Monday reporting week in YYYY-MM-DD format.")
    try:
        selected = date.fromisoformat(week_text)
    except ValueError:
        raise ValueError("Use a valid reporting week.") from None
    if selected < EARLIEST_TRAINING_WEEK or selected.weekday() != 0:
        raise ValueError("Use a reporting Monday on or after 1900-12-31.")
    return current, min(selected, current), DURATION_WINDOWS[weeks_text]


def duration_totals(rows):
    return {"seconds": sum(row["seconds"] for row in rows) if rows else None,
            "sessions": sum(row["sessions"] for row in rows), "days": len(rows)}


def active_clock_row(connection):
    return connection.execute("SELECT * FROM active_workout_clocks WHERE status <> 'finished'").fetchone()


class ActiveWorkoutStore:
    def __init__(self, connect, zone):
        self.connect = connect
        self.zone = zone
        with closing(connect()) as connection, connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS active_workout_clocks (
                    sequence INTEGER PRIMARY KEY,
                    clock_id TEXT NOT NULL UNIQUE,
                    workout_date TEXT NOT NULL,
                    slot TEXT NOT NULL,
                    revision INTEGER NOT NULL CHECK (revision > 0),
                    status TEXT NOT NULL CHECK (status IN ('running', 'paused', 'finished')),
                    started_at INTEGER NOT NULL,
                    resumed_at INTEGER,
                    elapsed_seconds INTEGER NOT NULL CHECK (elapsed_seconds >= 0),
                    finished_at INTEGER,
                    changed_at INTEGER NOT NULL,
                    last_action TEXT NOT NULL,
                    CHECK ((status = 'running') = (resumed_at IS NOT NULL)),
                    CHECK ((status = 'finished') = (finished_at IS NOT NULL))
                )
            """)
            connection.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS active_workout_single_clock
                ON active_workout_clocks ((1)) WHERE status <> 'finished'
            """)
            connection.execute("""
                CREATE INDEX IF NOT EXISTS active_workout_finished_slot
                ON active_workout_clocks (workout_date, slot, sequence DESC) WHERE status = 'finished'
            """)
            connection.execute("""
                CREATE INDEX IF NOT EXISTS active_workout_finished_date
                ON active_workout_clocks (workout_date, sequence DESC) WHERE status = 'finished'
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS workout_duration_edits (
                    clock_id TEXT PRIMARY KEY NOT NULL REFERENCES active_workout_clocks(clock_id) ON DELETE CASCADE,
                    source TEXT NOT NULL CHECK (source IN ('timer', 'manual')),
                    revision INTEGER NOT NULL CHECK (revision >= 0),
                    corrected_seconds INTEGER CHECK (corrected_seconds BETWEEN 0 AND 86400),
                    is_excluded INTEGER NOT NULL CHECK (is_excluded IN (0, 1))
                )
            """)

    @staticmethod
    def snapshot(connection, now, selection):
        active = active_clock_row(connection)
        slot_filter = "AND clock.workout_date = ? AND clock.slot = ?" if selection is not None else ""
        completed = connection.execute(f"""
            {DURATION_ENTRY_SELECT} WHERE {INCLUDED_DURATION} {slot_filter}
            ORDER BY clock.sequence DESC LIMIT 1
        """, selection or ()).fetchone()
        return {"active": clock_document(active), "serverNow": now,
                "completed": clock_document(completed, completed["effective_seconds"]) if completed is not None else None}

    def read(self, selection, require_owner):
        with closing(self.connect()) as connection, connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN")
            require_owner(connection)
            return self.snapshot(connection, int(time()), selection)

    def read_active_context(self, require_reader, *, include_identity=False):
        with closing(self.connect()) as connection, connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN")
            require_reader(connection)
            row = active_clock_row(connection)
            now = int(time())
        active = clock_context_document(row, now, include_identity=include_identity)
        return {"serverNow": now, "today": datetime.fromtimestamp(now, self.zone).date().isoformat(), "active": active}

    def duration(self, week=None, weeks="4", *, require_owner=None):
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN")
            if require_owner is not None:
                require_owner(connection)
            today = datetime.fromtimestamp(time(), self.zone).date()
            current, selected, period = duration_window(today, week, weeks)
            first = selected - timedelta(weeks=period - 1)
            through = min(today, selected + timedelta(days=6))
            rows = connection.execute(f"""
                SELECT clock.workout_date, SUM({EFFECTIVE_SECONDS}), COUNT(*) {DURATION_TABLES}
                WHERE {INCLUDED_DURATION} AND clock.workout_date BETWEEN ? AND ?
                GROUP BY clock.workout_date ORDER BY clock.workout_date
            """, (first.isoformat(), through.isoformat())).fetchall()
        days = [{"date": day, "seconds": seconds, "sessions": sessions} for day, seconds, sessions in rows]

        def between(start, end):
            first_day, last_day = start.isoformat(), end.isoformat()
            return [row for row in days if first_day <= row["date"] <= last_day]

        trend = []
        for offset in range(period):
            monday = first + timedelta(weeks=offset)
            totals = duration_totals(between(monday, monday + timedelta(days=6)))
            trend.append({"week": monday.isoformat(), **totals})
        previous = selected - timedelta(weeks=1)
        previous_through = through - timedelta(weeks=1) if selected == current else previous + timedelta(days=6)
        comparison = {"week": previous.isoformat(), "through": previous_through.isoformat(),
                      **duration_totals(between(previous, previous_through))}
        return {"week": selected.isoformat(), "today": today.isoformat(), "weeks": trend,
                "comparison": comparison, "daily": between(selected, through)}

    def duration_entries(self, day, before, require_owner):
        selected = entry_date(day)
        with closing(self.connect()) as connection, connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN")
            require_owner(connection)
            if selected > datetime.fromtimestamp(time(), self.zone).date():
                return {"entries": [], "nextBefore": None}
            page_filter = "AND clock.sequence < ?" if before is not None else ""
            filters = (day,) if before is None else (day, before)
            rows = connection.execute(f"""
                {DURATION_ENTRY_SELECT} WHERE clock.status = 'finished' AND clock.workout_date = ? {page_filter}
                ORDER BY clock.sequence DESC LIMIT ?
            """, (*filters, DURATION_ENTRY_PAGE_SIZE + 1)).fetchall()
        page = rows[:DURATION_ENTRY_PAGE_SIZE]
        return {"entries": [duration_entry_document(row) for row in page],
                "nextBefore": page[-1]["sequence"] if len(rows) > DURATION_ENTRY_PAGE_SIZE else None}

    @staticmethod
    def duration_entry(connection, identifier):
        cursor = connection.cursor()
        cursor.row_factory = sqlite3.Row
        return cursor.execute(f"{DURATION_ENTRY_SELECT} WHERE clock.clock_id = ?", (identifier,)).fetchone()

    def change_duration_entry(self, payload, require_owner):
        check_duration_entry(payload)
        with closing(self.connect()) as connection, connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN IMMEDIATE")
            require_owner(connection)
            row = self.duration_entry(connection, payload["id"])
            if payload["action"] == "add":
                entry = self.add_duration_entry(connection, row, payload, int(time()))
            else:
                entry = self.update_duration_entry(connection, row, payload)
            return {"entry": duration_entry_document(entry)}

    def add_duration_entry(self, connection, row, payload, now):
        details = (payload["date"], payload["slot"], payload["seconds"])
        if row is not None:
            if row["source"] == "manual" and details == (row["workout_date"], row["slot"], row["elapsed_seconds"]):
                return row
            raise ClockConflict("This workout clock ID was already used for a different entry.")
        if date.fromisoformat(payload["date"]) > datetime.fromtimestamp(now, self.zone).date():
            raise ValueError("Use today's reporting date or an earlier date.")
        # Manual entries have a record time, without an inferred time of day for the workout.
        connection.execute("""
            INSERT INTO active_workout_clocks
                (clock_id, workout_date, slot, revision, status, started_at, elapsed_seconds, finished_at, changed_at, last_action)
            VALUES (?, ?, ?, 1, 'finished', ?, ?, ?, ?, 'add')
        """, (payload["id"], payload["date"], payload["slot"], now, payload["seconds"], now, now))
        connection.execute("INSERT INTO workout_duration_edits VALUES (?, 'manual', 0, NULL, 0)", (payload["id"],))
        return self.duration_entry(connection, payload["id"])

    def update_duration_entry(self, connection, row, payload):
        if row is None or row["status"] != "finished":
            raise ClockConflict("Only a finished workout duration entry can be edited.")
        revision, seconds, excluded = payload["revision"], payload["seconds"], payload["excluded"]
        current = row["correction_revision"]
        unchanged = (row["corrected_seconds"], bool(row["is_excluded"])) == (seconds, excluded)
        if unchanged and current in (revision, revision + 1):
            return row
        if current != revision or revision == MAX_REVISION:
            raise ClockConflict("The workout duration entry changed. Refresh and try again.")
        connection.execute("""
            INSERT INTO workout_duration_edits (clock_id, source, revision, corrected_seconds, is_excluded)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(clock_id) DO UPDATE SET revision = excluded.revision,
                corrected_seconds = excluded.corrected_seconds, is_excluded = excluded.is_excluded
        """, (row["clock_id"], row["source"], revision + 1, seconds, excluded))
        return self.duration_entry(connection, payload["id"])

    def change(self, payload, require_owner):
        command = clock_request(payload)
        with closing(self.connect()) as connection, connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN IMMEDIATE")
            require_owner(connection)
            now = int(time())
            selection = self.apply_clock_change(connection, command, now, allow_implicit_retry=True)
            return self.snapshot(connection, now, selection)

    def change_for_agent(self, connection, command):
        action, identifier, _ = command
        now = int(time())
        # Agent retries use credential-bound receipts from the caller's transaction.
        self.apply_clock_change(connection, command, now, allow_implicit_retry=False)
        row = self.duration_entry(connection, identifier)
        return {"action": action, "serverNow": now, "timer": clock_context_document(row, now, include_identity=True)}

    def apply_clock_change(self, connection, command, now, *, allow_implicit_retry):
        action, identifier, value = command
        row = self.duration_entry(connection, identifier)
        if action == "start":
            self.start(connection, row, identifier, value, now, allow_implicit_retry=allow_implicit_retry)
            return value
        self.transition(connection, row, action, value, now, allow_implicit_retry=allow_implicit_retry)
        return row["workout_date"], row["slot"]

    def start(self, connection, row, identifier, selection, now, *, allow_implicit_retry):
        if row is not None:
            if row["source"] != "timer" or (row["workout_date"], row["slot"]) != selection:
                raise ClockConflict("This workout clock ID was already used for a different entry.")
            if not allow_implicit_retry:
                raise ClockConflict("This workout clock ID was already used.")
            return
        if selection[0] != datetime.fromtimestamp(now, self.zone).date().isoformat():
            raise ClockConflict("Start a workout clock on today's reporting date.")
        if connection.execute("SELECT 1 FROM active_workout_clocks WHERE status <> 'finished'").fetchone():
            raise ClockConflict("Finish the active workout clock before starting another.")
        connection.execute("""
            INSERT INTO active_workout_clocks
                (clock_id, workout_date, slot, revision, status, started_at, resumed_at, elapsed_seconds, changed_at, last_action)
            VALUES (?, ?, ?, 1, 'running', ?, ?, 0, ?, 'start')
        """, (identifier, *selection, now, now, now))

    @staticmethod
    def transition(connection, row, action, revision, now, *, allow_implicit_retry):
        if allow_implicit_retry and row is not None and row["last_action"] == action and row["revision"] == revision + 1:
            return
        allowed, status = TRANSITIONS[action]
        if (row is None or row["revision"] != revision or revision == MAX_REVISION
                or row["status"] not in allowed):
            raise ClockConflict("The workout clock changed. Refresh and try again.")
        # A backwards wall-clock adjustment must not subtract previously counted time.
        changed_at = max(now, row["changed_at"])
        elapsed = row["elapsed_seconds"]
        if row["resumed_at"] is not None:
            elapsed += changed_at - row["resumed_at"]
        connection.execute("""
            UPDATE active_workout_clocks
            SET revision = revision + 1, status = ?, resumed_at = ?, elapsed_seconds = ?,
                finished_at = ?, changed_at = ?, last_action = ?
            WHERE clock_id = ?
        """, (status, changed_at if status == "running" else None, elapsed,
              changed_at if status == "finished" else None, changed_at, action, row["clock_id"]))
