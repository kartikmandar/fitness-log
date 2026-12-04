"""SQLite persistence and validation for saved fitness routines."""

import json
import os
import re
import stat
from contextlib import closing
from datetime import date
from pathlib import Path

from muscle_progress import PRIMARY_MUSCLE_GROUPS
from shared_server import RESISTANCES, connect_database


_ID = re.compile(r"[a-z][a-z0-9-]{0,47}")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_MIN_PLAN_DATE = date(1901, 1, 1)
MAX_DATE_OVERRIDES = 730
_MAX_PROGRAMS = 20
_MAX_PROGRAM_WEEKS = 16
_MAX_ROTATION_ROUTINES = 32
_WEEKDAYS = frozenset((
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
))
_EQUIPMENT_GROUPS = ("bodyweight", "minimal_equipment", "full_gym")
_DIFFICULTIES = ("beginner", "intermediate", "advanced", "unknown")
_PAYLOAD_FIELDS = {"revision", "routines", "schedule", "customExercises"}
_OPTIONAL_PLAN_FIELDS = {"dateOverrides", "programs", "activeProgram", "rotation"}
_ROUTINE_FIELDS = {"id", "name", "exercises"}
_ROUTINE_EXERCISE_FIELDS = {"exerciseId", "sets", "reps"}
_OPTIONAL_ROUTINE_EXERCISE_FIELDS = {
    "durationSeconds", "restSeconds", "targetResistance", "setTargets", "pairedWithNext", "progression",
}
_SET_TARGET_FIELDS = {"reps", "durationSeconds", "targetResistance"}
_CUSTOM_EXERCISE_FIELDS = {"id", "name", "equipmentGroup", "difficulty"}
_OPTIONAL_CUSTOM_EXERCISE_FIELDS = {"cue", "primaryMuscles"}


def _serialize(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _identifier(value, label):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError(f"Invalid {label}.")
    return value


def _name(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 80:
        raise ValueError("Names must contain 1–80 characters.")
    return value.strip()


def _integer(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} must be a whole number from {low} through {high}.")
    return value


def _clean_progression(progression):
    rep_fields = {"minReps", "maxReps"}
    if (not isinstance(progression, dict)
            or progression.keys() not in (rep_fields, rep_fields | {"loadStep", "loadUnit"})):
        raise ValueError("Progression needs a minimum and maximum rep target, with an optional load step and unit together.")
    minimum = _integer(progression["minReps"], 1, 99, "Minimum progression reps")
    maximum = _integer(progression["maxReps"], 1, 99, "Maximum progression reps")
    if minimum > maximum:
        raise ValueError("Minimum progression reps must not exceed the maximum.")
    cleaned = {"minReps": minimum, "maxReps": maximum}
    if "loadStep" not in progression:
        return cleaned
    step = progression["loadStep"]
    if type(step) not in (int, float) or not 0 < step <= 2500 or step != round(step, 2):
        raise ValueError("A progression load step must be positive, at most 2500, with up to two decimal places.")
    unit = progression["loadUnit"]
    if not isinstance(unit, str) or unit not in ("kg", "lb"):
        raise ValueError("A progression load step must use kg or lb.")
    whole_step = int(step)
    cleaned.update(loadStep=whole_step if whole_step == step else step, loadUnit=unit)
    return cleaned


def _clean_target_resistance(target):
    if not isinstance(target, dict):
        raise ValueError("An exercise resistance target must include a resistance.")
    resistance = target.get("resistance")
    if resistance in RESISTANCES and target.keys() == {"resistance"}:
        return {"resistance": resistance}
    if resistance != "external-load" or target.keys() != {"resistance", "load", "unit"}:
        raise ValueError("Use bodyweight or a band level alone, or select external load with a weight and unit.")
    load = target["load"]
    if type(load) not in (int, float) or not 0 <= load <= 2500 or load != round(load, 2):
        raise ValueError("A target load must be from 0 to 2500 with up to two decimal places.")
    unit = target["unit"]
    if unit not in ("kg", "lb"):
        raise ValueError("A target load must use kg or lb.")
    whole_load = int(load)
    return {"resistance": resistance, "load": whole_load if whole_load == load else load, "unit": unit}


def _clean_set_targets(targets, set_count):
    if not isinstance(targets, list) or not 1 <= len(targets) <= set_count:
        raise ValueError("Send between one set target and the exercise's number of sets.")
    cleaned = {}
    for target in targets:
        if (not isinstance(target, dict) or "setNumber" not in target or not (target.keys() & _SET_TARGET_FIELDS)
                or target.keys() - (_SET_TARGET_FIELDS | {"setNumber"})):
            raise ValueError("Each set target needs its set number and a rep, duration or resistance override.")
        number = _integer(target["setNumber"], 1, set_count, "Target set number")
        if number in cleaned:
            raise ValueError("Target set numbers must be unique within an exercise.")
        entry = {"setNumber": number}
        if "reps" in target:
            entry["reps"] = _integer(target["reps"], 1, 99, "Target reps")
        if "durationSeconds" in target:
            entry["durationSeconds"] = _integer(target["durationSeconds"], 1, 600, "Target duration seconds")
        if "targetResistance" in target:
            entry["targetResistance"] = _clean_target_resistance(target["targetResistance"])
        cleaned[number] = entry
    return [cleaned[number] for number in sorted(cleaned)]


def _clean_intervals(intervals):
    if not isinstance(intervals, dict) or intervals.keys() != {"workSeconds", "restSeconds"}:
        raise ValueError("Routine intervals need work and rest seconds.")
    return {
        "workSeconds": _integer(intervals["workSeconds"], 1, 600, "Interval work seconds"),
        "restSeconds": _integer(intervals["restSeconds"], 0, 600, "Interval rest seconds"),
    }


def _clean_routines(routines):
    if not isinstance(routines, list) or len(routines) > 200:
        raise ValueError("Send a list of up to 200 routines.")
    cleaned = []
    routine_ids = set()
    for routine in routines:
        if not isinstance(routine, dict) or routine.keys() not in (_ROUTINE_FIELDS, _ROUTINE_FIELDS | {"intervals"}):
            raise ValueError("Each routine must include its ID, name and exercises.")
        routine_id = _identifier(routine["id"], "routine ID")
        if routine_id in routine_ids:
            raise ValueError("Routine IDs must be unique.")
        routine_ids.add(routine_id)
        name = _name(routine["name"])
        exercises = routine["exercises"]
        if not isinstance(exercises, list) or len(exercises) > 16:
            raise ValueError("Send a list of up to 16 exercises in each routine.")
        exercise_ids = set()
        cleaned_exercises = []
        for index, exercise in enumerate(exercises):
            if (not isinstance(exercise, dict) or not _ROUTINE_EXERCISE_FIELDS.issubset(exercise)
                    or exercise.keys() - (_ROUTINE_EXERCISE_FIELDS | _OPTIONAL_ROUTINE_EXERCISE_FIELDS)):
                raise ValueError("Each routine exercise must include its exercise ID, sets and reps.")
            exercise_id = _identifier(exercise["exerciseId"], "exercise ID")
            if exercise_id in exercise_ids:
                raise ValueError("Exercise IDs within a routine must be unique.")
            exercise_ids.add(exercise_id)
            entry = {
                "exerciseId": exercise_id,
                "sets": _integer(exercise["sets"], 1, 8, "Sets"),
                "reps": _integer(exercise["reps"], 1, 99, "Reps"),
            }
            if "durationSeconds" in exercise:
                entry["durationSeconds"] = _integer(exercise["durationSeconds"], 1, 600, "Exercise duration seconds")
            if "restSeconds" in exercise:
                entry["restSeconds"] = _integer(exercise["restSeconds"], 0, 600, "Exercise rest seconds")
            if "targetResistance" in exercise:
                entry["targetResistance"] = _clean_target_resistance(exercise["targetResistance"])
            if "setTargets" in exercise:
                entry["setTargets"] = _clean_set_targets(exercise["setTargets"], entry["sets"])
            paired = exercise.get("pairedWithNext", False)
            if type(paired) is not bool:
                raise ValueError("pairedWithNext must be a boolean.")
            if paired:
                if index == len(exercises) - 1:
                    raise ValueError("The last exercise cannot be paired with the next exercise.")
                entry["pairedWithNext"] = True
            if "progression" in exercise:
                entry["progression"] = _clean_progression(exercise["progression"])
            cleaned_exercises.append(entry)
        cleaned_routine = {"id": routine_id, "name": name, "exercises": cleaned_exercises}
        if "intervals" in routine:
            cleaned_routine["intervals"] = _clean_intervals(routine["intervals"])
        cleaned.append(cleaned_routine)
    return cleaned, routine_ids


def validate_routine(routine):
    cleaned, _ = _clean_routines([routine])
    return cleaned[0]


def _clean_primary_muscles(muscles):
    if (not isinstance(muscles, list) or len(muscles) > len(PRIMARY_MUSCLE_GROUPS)
            or any(not isinstance(value, str) or value not in PRIMARY_MUSCLE_GROUPS for value in muscles)
            or len(set(muscles)) != len(muscles)):
        raise ValueError("Choose unique primary muscle groups from the exercise library.")
    return list(muscles)


def _clean_custom_exercises(exercises):
    if not isinstance(exercises, list) or len(exercises) > 500:
        raise ValueError("Send a list of up to 500 custom exercises.")
    cleaned = []
    exercise_ids = set()
    for exercise in exercises:
        if not isinstance(exercise, dict) or exercise.keys() - _OPTIONAL_CUSTOM_EXERCISE_FIELDS != _CUSTOM_EXERCISE_FIELDS:
            raise ValueError("Send an ID, name, equipment group and difficulty for each custom exercise.")
        exercise_id = _identifier(exercise["id"], "custom exercise ID")
        if exercise_id in exercise_ids:
            raise ValueError("Custom exercise IDs must be unique.")
        exercise_ids.add(exercise_id)
        name = _name(exercise["name"])
        group = exercise["equipmentGroup"]
        if not isinstance(group, str) or group not in _EQUIPMENT_GROUPS:
            raise ValueError("Invalid equipment group.")
        difficulty = exercise["difficulty"]
        if not isinstance(difficulty, str) or difficulty not in _DIFFICULTIES:
            raise ValueError("Invalid exercise difficulty.")
        entry = {"id": exercise_id, "name": name, "equipmentGroup": group, "difficulty": difficulty}
        if "cue" in exercise:
            cue = exercise["cue"]
            if not isinstance(cue, str) or len(cue) > 400:
                raise ValueError("An exercise cue must be at most 400 characters.")
            entry["cue"] = cue.strip()
        if "primaryMuscles" in exercise:
            primary_muscles = _clean_primary_muscles(exercise["primaryMuscles"])
            if primary_muscles:
                entry["primaryMuscles"] = primary_muscles
        cleaned.append(entry)
    return cleaned


def _clean_payload(payload):
    if (not isinstance(payload, dict) or not _PAYLOAD_FIELDS.issubset(payload)
            or payload.keys() - (_PAYLOAD_FIELDS | _OPTIONAL_PLAN_FIELDS)):
        raise ValueError("Send a revision, routines, schedule and custom exercises.")
    revision = payload["revision"]
    if type(revision) is not int or revision < 0:
        raise ValueError("Invalid revision.")
    routines, routine_ids = _clean_routines(payload["routines"])
    schedule = payload["schedule"]
    if not isinstance(schedule, dict) or schedule.keys() - _WEEKDAYS:
        raise ValueError("Schedule keys must be lowercase weekday names.")
    for routine_id in schedule.values():
        if not isinstance(routine_id, str) or routine_id not in routine_ids:
            raise ValueError("Each scheduled day must reference an existing routine.")
    cleaned = {
        "routines": routines,
        "schedule": dict(schedule),
        "customExercises": _clean_custom_exercises(payload["customExercises"]),
    }
    if "dateOverrides" in payload:
        cleaned["dateOverrides"] = _clean_date_overrides(payload["dateOverrides"])
    if "programs" in payload:
        cleaned["programs"] = _clean_programs(payload["programs"])
    if "activeProgram" in payload:
        cleaned["activeProgram"] = _clean_active_program(payload["activeProgram"])
    if "rotation" in payload:
        cleaned["rotation"] = _clean_rotation(payload["rotation"])
    return revision, cleaned


def _plan_date(value, label):
    try:
        if isinstance(value, str) and _DATE.fullmatch(value):
            parsed = date.fromisoformat(value)
            if parsed >= _MIN_PLAN_DATE:
                return parsed
    except ValueError:
        pass
    raise ValueError(f"{label} must use YYYY-MM-DD and be from 1901 through 9999.")


def _clean_date_overrides(overrides):
    if not isinstance(overrides, dict) or len(overrides) > MAX_DATE_OVERRIDES:
        raise ValueError("Send an object with up to 730 date overrides.")
    cleaned = {}
    for day, routine_id in overrides.items():
        _plan_date(day, "Override dates")
        cleaned[day] = _identifier(routine_id, "date override routine ID") if routine_id is not None else None
    return cleaned


def _clean_programs(programs):
    if not isinstance(programs, list) or len(programs) > _MAX_PROGRAMS:
        raise ValueError("Send a list of up to 20 programs.")
    cleaned = []
    program_ids = set()
    for program in programs:
        if not isinstance(program, dict) or program.keys() != {"id", "name", "weeks"}:
            raise ValueError("Each program must include its ID, name and weeks.")
        program_id = _identifier(program["id"], "program ID")
        if program_id in program_ids:
            raise ValueError("Program IDs must be unique.")
        program_ids.add(program_id)
        name = _name(program["name"])
        weeks = program["weeks"]
        if not isinstance(weeks, list) or not 1 <= len(weeks) <= _MAX_PROGRAM_WEEKS:
            raise ValueError("Each program must contain 1–16 weeks.")
        cleaned_weeks = []
        for week in weeks:
            if not isinstance(week, dict) or week.keys() - _WEEKDAYS:
                raise ValueError("Program week keys must be lowercase weekday names.")
            cleaned_weeks.append({
                day: _identifier(routine_id, "program routine ID") for day, routine_id in week.items()
            })
        cleaned.append({"id": program_id, "name": name, "weeks": cleaned_weeks})
    return cleaned


def _clean_active_program(active):
    if active is None:
        return None
    if not isinstance(active, dict) or active.keys() != {"programId", "startDate"}:
        raise ValueError("Send an active program ID and start date, or null.")
    program_id = _identifier(active["programId"], "active program ID")
    start = _plan_date(active["startDate"], "The program start date")
    if start.weekday() != 0:
        raise ValueError("An active program must start on a Monday.")
    return {"programId": program_id, "startDate": start.isoformat()}


def _clean_rotation(rotation):
    if rotation is None:
        return None
    if not isinstance(rotation, dict) or rotation.keys() != {"id", "startDate", "routineIds"}:
        raise ValueError("Send a rotation ID, start date and routine order, or null.")
    rotation_id = _identifier(rotation["id"], "rotation ID")
    start = _plan_date(rotation["startDate"], "The rotation start date")
    routine_ids = rotation["routineIds"]
    if not isinstance(routine_ids, list) or not 1 <= len(routine_ids) <= _MAX_ROTATION_ROUTINES:
        raise ValueError("A rotation must contain 1–32 routine slots.")
    return {
        "id": rotation_id,
        "startDate": start.isoformat(),
        "routineIds": [_identifier(routine_id, "rotation routine ID") for routine_id in routine_ids],
    }


def _retained_assignments(requested, previous, routine_ids, old_routine_ids, message):
    # Preserve skips and prune only a previously saved assignment to a deleted routine.
    applicable = {}
    for day, routine_id in requested.items():
        if routine_id is None or routine_id in routine_ids:
            applicable[day] = routine_id
        elif previous.get(day) != routine_id or routine_id not in old_routine_ids:
            raise ValueError(message)
    return applicable


def _resolve_plan_metadata(saved, cleaned):
    routine_ids = {routine["id"] for routine in cleaned["routines"]}
    old_routine_ids = {routine["id"] for routine in saved["routines"]}
    previous_overrides = saved.get("dateOverrides", {})
    overrides = cleaned.pop("dateOverrides", previous_overrides)
    applicable = _retained_assignments(
        overrides, previous_overrides, routine_ids, old_routine_ids,
        "Each date override must reference an existing routine or skip with null.",
    )
    if applicable:
        cleaned["dateOverrides"] = applicable
    _resolve_programs(saved, cleaned, routine_ids, old_routine_ids)
    _resolve_rotation(saved, cleaned, routine_ids)


def _resolve_programs(saved, cleaned, routine_ids, old_routine_ids):
    previous = {program["id"]: program for program in saved.get("programs", [])}
    requested = cleaned.pop("programs", previous.values())
    programs = {}
    for program in requested:
        program_id = program["id"]
        old_weeks = previous.get(program_id, {}).get("weeks", [])
        weeks = [
            _retained_assignments(
                week, old_weeks[index] if index < len(old_weeks) else {},
                routine_ids, old_routine_ids, "Each program day must reference an existing routine.",
            )
            for index, week in enumerate(program["weeks"])
        ]
        programs[program_id] = {**program, "weeks": weeks}
    if programs:
        cleaned["programs"] = list(programs.values())

    previous_active = saved.get("activeProgram")
    active = cleaned.pop("activeProgram", previous_active)
    if active is None:
        return
    program_id = active["programId"]
    program = programs.get(program_id)
    if program is None:
        if active == previous_active and program_id in previous:
            return
        raise ValueError("Activate an existing program.")
    start = date.fromisoformat(active["startDate"])
    if (date.max - start).days < len(program["weeks"]) * 7 - 1:
        raise ValueError("The entire active program must end by 9999-12-31.")
    cleaned["activeProgram"] = active


def _resolve_rotation(saved, cleaned, routine_ids):
    previous = saved.get("rotation")
    rotation = cleaned.pop("rotation", previous)
    if rotation is None:
        return
    if previous and rotation["id"] == previous["id"] and rotation != previous:
        raise ValueError("Start a new rotation to change its start date or routine order.")
    if set(rotation["routineIds"]).difference(routine_ids):
        if rotation == previous:
            # An ordinal still identifies its original routine in the workout journal.
            # End the rotation instead of shifting its remaining slots.
            return
        raise ValueError("Each rotation slot must reference an existing routine.")
    cleaned["rotation"] = rotation


class RoutineSetTargetsRequired(ValueError):
    """The owner client would discard set targets in the saved plan."""


def routine_has_set_targets(routine):
    return routine is not None and any("setTargets" in exercise for exercise in routine["exercises"])


def _has_set_targets(plan):
    return any(routine_has_set_targets(routine) for routine in plan["routines"])


def without_set_targets(plan):
    if not _has_set_targets(plan):
        return plan
    return {**plan, "routines": [
        {**routine, "exercises": [{key: value for key, value in exercise.items() if key != "setTargets"}
                                  for exercise in routine["exercises"]]}
        for routine in plan["routines"]
    ]}


class RoutineStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            details = os.fstat(descriptor)
            if (not stat.S_ISREG(details.st_mode) or details.st_uid != os.getuid()
                    or stat.S_IMODE(details.st_mode) != 0o600):
                raise ValueError("Database must be a regular file owned by the current user with mode 0600.")
        finally:
            os.close(descriptor)
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS fitness_routines (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    revision INTEGER NOT NULL,
                    content TEXT NOT NULL
                )
            """)
            empty = _serialize({"routines": [], "schedule": {}, "customExercises": []})
            connection.execute(
                "INSERT OR IGNORE INTO fitness_routines VALUES (1, 0, ?)",
                (empty,),
            )

    def connect(self):
        return connect_database(self.path)

    def read(self):
        with closing(self.connect()) as connection:
            return self.read_in_transaction(connection)

    @staticmethod
    def read_in_transaction(connection):
        revision, serialized = connection.execute(
            "SELECT revision, content FROM fitness_routines WHERE id = 1"
        ).fetchone()
        return {"revision": revision, **json.loads(serialized)}

    def write(self, payload, *, supports_set_targets=True):
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            return self.write_in_transaction(connection, payload, supports_set_targets=supports_set_targets)

    @staticmethod
    def write_in_transaction(connection, payload, *, supports_set_targets=True):
        """Compare and replace the saved plan under the caller's write transaction."""
        revision, cleaned = _clean_payload(payload)
        stored_revision, stored_content = connection.execute(
            "SELECT revision, content FROM fitness_routines WHERE id = 1"
        ).fetchone()
        stored = json.loads(stored_content)
        if not supports_set_targets:
            if _has_set_targets(stored):
                raise RoutineSetTargetsRequired("Reload Fitness Log before changing this plan with per-set targets.")
            if _has_set_targets(cleaned):
                raise ValueError("Per-set targets require a current Fitness Log client.")
        if stored_revision != revision:
            return None
        _resolve_plan_metadata(stored, cleaned)
        serialized = _serialize(cleaned)
        if stored_content != serialized:
            revision += 1
            connection.execute(
                "UPDATE fitness_routines SET revision = ?, content = ? WHERE id = 1",
                (revision, serialized),
            )
        return {"revision": revision, **cleaned}
