"""Independent owner schedule and frozen checklists for supplemental workouts."""

from contextlib import closing
from datetime import datetime
import json

from rotation import reporting_date
from shared_server import ALL_WORKOUT_DAYS, EXERCISE_PATTERN


class SupplementalError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def checked_revision(value):
    if type(value) is not int or not 0 <= value <= 9_007_199_254_740_991:
        raise SupplementalError(400, "Use a valid saved revision.")


def checked_date(value):
    day = reporting_date(value)
    if day is None:
        raise SupplementalError(400, "Choose a valid reporting date from 1901 through 9999.")
    return day


def checked_completed(completed):
    if (not isinstance(completed, list) or len(completed) > 16
            or any(not isinstance(item, str) or not EXERCISE_PATTERN.fullmatch(item) for item in completed)
            or len(set(completed)) != len(completed)):
        raise SupplementalError(400, "Send distinct IDs for the exercises you completed.")
    return set(completed)


class SupplementalStore:
    def __init__(self, connect, read_plan, timezone, exercise_names):
        self.connect = connect
        self.read_plan = read_plan
        self.timezone = timezone
        self.exercise_names = exercise_names
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS supplemental_schedule (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    revision INTEGER NOT NULL,
                    routine_id TEXT,
                    weekdays TEXT NOT NULL,
                    start_date TEXT
                )
            """)
            connection.execute("INSERT OR IGNORE INTO supplemental_schedule VALUES (1, 0, NULL, '[]', NULL)")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS supplemental_workouts (
                    date TEXT PRIMARY KEY NOT NULL,
                    revision INTEGER NOT NULL,
                    routine TEXT NOT NULL,
                    completed TEXT NOT NULL
                )
            """)

    def today(self):
        return datetime.now(self.timezone).date()

    @staticmethod
    def _schedule(connection):
        revision, routine_id, weekdays, start_date = connection.execute("""
            SELECT revision, routine_id, weekdays, start_date FROM supplemental_schedule WHERE id = 1
        """).fetchone()
        return {"revision": revision, "routineId": routine_id, "weekdays": json.loads(weekdays), "startDate": start_date}

    @staticmethod
    def _options(plan):
        return [{"id": routine["id"], "name": routine["name"]} for routine in plan["routines"] if routine["exercises"]]

    def read_schedule(self):
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN")
            return {**self._schedule(connection), "options": self._options(self.read_plan(connection))}

    def write_schedule(self, payload):
        if not isinstance(payload, dict) or payload.keys() != {"revision", "routineId", "weekdays"}:
            raise SupplementalError(400, "Send the saved revision, routine and weekdays.")
        revision, routine_id, weekdays = (payload[field] for field in ("revision", "routineId", "weekdays"))
        checked_revision(revision)
        if (not isinstance(weekdays, list) or len(weekdays) > len(ALL_WORKOUT_DAYS)
                or any(day not in ALL_WORKOUT_DAYS for day in weekdays) or len(set(weekdays)) != len(weekdays)):
            raise SupplementalError(400, "Choose distinct weekdays for the supplemental routine.")
        if routine_id is not None and (not isinstance(routine_id, str) or not EXERCISE_PATTERN.fullmatch(routine_id)):
            raise SupplementalError(400, "Choose a saved routine.")
        if (routine_id is None) != (not weekdays):
            raise SupplementalError(400, "Choose a routine and at least one weekday, or clear both.")
        ordered = [day for day in ALL_WORKOUT_DAYS if day in weekdays]
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            current = self._schedule(connection)
            if revision != current["revision"]:
                raise SupplementalError(409, "The supplemental schedule changed. Reload it before saving.")
            options = self._options(self.read_plan(connection))
            if routine_id is not None and all(option["id"] != routine_id for option in options):
                raise SupplementalError(400, "Choose a saved routine with exercises.")
            if routine_id != current["routineId"] or ordered != current["weekdays"]:
                start = self.today().isoformat() if routine_id is not None else None
                connection.execute("""
                    UPDATE supplemental_schedule SET revision = ?, routine_id = ?, weekdays = ?, start_date = ? WHERE id = 1
                """, (revision + 1, routine_id, json.dumps(ordered), start))
                current = {"revision": revision + 1, "routineId": routine_id, "weekdays": ordered, "startDate": start}
            return {**current, "options": options}

    def _prescription(self, day, schedule, plan):
        if (schedule["startDate"] is None or day.isoformat() < schedule["startDate"]
                or ALL_WORKOUT_DAYS[day.weekday()] not in schedule["weekdays"]):
            return None
        routine = next((routine for routine in plan["routines"] if routine["id"] == schedule["routineId"]), None)
        if routine is None or not routine["exercises"]:
            return None
        custom = {item["id"]: item["name"] for item in plan["customExercises"]}
        exercises = []
        for exercise in routine["exercises"]:
            exercise_id = exercise["exerciseId"]
            entry = {key: value for key, value in exercise.items() if key != "pairedWithNext"}
            name = custom.get(exercise_id, self.exercise_names.get(exercise_id))
            if name is not None:
                entry["name"] = name
            exercises.append(entry)
        return {"id": routine["id"], "name": routine["name"], "exercises": exercises}

    def read_workout_in_transaction(self, connection, day):
        schedule = self._schedule(connection)
        plan = self.read_plan(connection)
        date_key = day.isoformat()
        row = connection.execute(
            "SELECT revision, routine, completed FROM supplemental_workouts WHERE date = ?", (date_key,),
        ).fetchone()
        saved = row is not None
        if saved:
            revision, routine, completed = row
            routine, completed = json.loads(routine), json.loads(completed)
        else:
            revision, routine, completed = 0, self._prescription(day, schedule, plan), []
        return {"date": date_key, "revision": revision, "scheduleRevision": schedule["revision"],
                "planRevision": plan["revision"], "routine": routine, "completed": completed, "saved": saved}

    def read_workout(self, date_value):
        day = checked_date(date_value)
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN")
            return self.read_workout_in_transaction(connection, day)

    def write_workout(self, payload):
        revisions = ("revision", "scheduleRevision", "planRevision")
        if not isinstance(payload, dict) or payload.keys() != {"date", "completed", *revisions}:
            raise SupplementalError(400, "Send the date, saved revisions and completed exercises.")
        for field in revisions:
            checked_revision(payload[field])
        day = checked_date(payload["date"])
        if day > self.today():
            raise SupplementalError(400, "Supplemental workouts can be saved through today.")
        selected = checked_completed(payload["completed"])
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            current = self.read_workout_in_transaction(connection, day)
            if (payload["revision"] != current["revision"] or (not current["saved"] and any(
                    payload[key] != current[key] for key in revisions[1:]))):
                raise SupplementalError(409, "This supplemental workout changed. Reload it before saving.")
            return self.save_workout_in_transaction(connection, current, selected)

    @staticmethod
    def save_workout_in_transaction(connection, current, selected):
        routine = current["routine"]
        if routine is None:
            raise SupplementalError(400, "There is no supplemental workout scheduled for this date.")
        ordered = [item["exerciseId"] for item in routine["exercises"] if item["exerciseId"] in selected]
        if len(ordered) != len(selected):
            raise SupplementalError(400, "Choose completed exercises from this supplemental workout.")
        if ordered == current["completed"]:
            return current
        next_revision = current["revision"] + 1
        connection.execute("""
            INSERT INTO supplemental_workouts (date, revision, routine, completed) VALUES (?, ?, ?, ?)
            ON CONFLICT(date) DO UPDATE SET revision = excluded.revision, completed = excluded.completed
        """, (current["date"], next_revision, json.dumps(routine), json.dumps(ordered)))
        return {**current, "revision": next_revision, "completed": ordered, "saved": True}
