"""Scoped Fitness Log API for local agents and other credentialed integrations."""

import base64
import binascii
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta
import hashlib
import hmac
import json
import re
import secrets
import time
import unicodedata
from urllib.parse import parse_qs
import uuid

from active_workout import ActiveWorkoutStore, ClockConflict, clock_request
from agent_tokens import AgentTokenStore, WORKOUT_TIMER_SCOPE
from equipment_profiles import EQUIPMENT_PROFILE_TAGS, EquipmentProfilesStore
from exercise_guides import load_exercise_guides
from muscle_progress import primary_groups, public_profiles, summarize_week
from preference_store import PreferencesStore
from rotation import completed_rotation, reporting_date, scheduled_workout
from routine_drafts import DraftError, RoutineDraftStore
from shared_server import (
    ALL_WORKOUT_DAYS, DATE_PATTERN, EARLIEST_TRAINING_DATE, EXERCISE_PATTERN, INTEGER_LIMITS,
    clean_exercise_swaps, clean_records, clean_set,
)
from supplemental_store import SupplementalError, SupplementalStore, checked_completed


EARLIEST_DATE = EARLIEST_TRAINING_DATE
EQUIPMENT_GROUPS = ("bodyweight", "minimal_equipment", "full_gym")
DIFFICULTIES = ("beginner", "intermediate", "advanced", "unknown")
CATALOG_EQUIPMENT_TAGS = EQUIPMENT_PROFILE_TAGS | {"bodyweight", "other"}
CATALOG_TRACKING_TYPES = ("bodyweight_reps", "weight_reps", "time", "time_weight", "distance_time")
CATALOG_LOAD_MODES = ("assisted", "bodyweight", "external", "variable")
EXERCISE_SPELLING = re.compile(r"\b(push|pull|chin) *ups?\b")
WRITE_FIELDS = {
    "date", "exerciseId", "reps", "durationSeconds", "distanceMeters",
    "resistance", "load", "unit", "setType", "rpe", "rir", "side",
}
SET_FIELDS = WRITE_FIELDS - {"date", "exerciseId"}
ADD_SET = "log_workout_set"
ADD_SET_BATCH = "log_workout_sets"
REPLACE_SET = "replace_workout_set"
REMOVE_SET = "remove_workout_set"
LOG_FOOD_HABITS = "log_food_habits"
FOOD_HABITS = "/api/v1/food-habits"
FOOD_HABIT_UPDATES = "/api/v1/food-habits/updates"
FOOD_HABIT_FIELDS = ("proteinMeals", "produceMeals")
LOG_BODY_MEASUREMENTS = "log_body_measurements"
BODY_MEASUREMENTS = "/api/v1/body-measurements"
BODY_MEASUREMENT_UPDATES = "/api/v1/body-measurements/updates"
BODY_MEASUREMENT_FIELDS = {"weightKg": "weight", "waistCm": "waist"}
EXERCISE_VARIATIONS = "/api/v1/exercises/variations"
EXERCISE_DETAILS = "/api/v1/exercises/details"
ROUTINE_DRAFTS = "/api/v1/routine-drafts"
WORKOUT_SWAP_DRAFTS = "/api/v1/workout-swap-drafts"
WORKOUT_SWAP_REVIEW_PATH = "/#workout-swap-drafts"
MAX_ROUTINE_DRAFT_BYTES = 32 * 1024
# Keep a routine page within the existing MCP bridge response limit, including its envelope.
ROUTINE_PAGE_ITEM_BYTES = 240 * 1024
ROUTINE_REVIEW_PATH = "/#routine-drafts"
EXACT_REVIEW_LINK_PREFERENCE = "review-link=exact"
LOG_SUPPLEMENTAL_COMPLETION = "log_supplemental_completion"
SUPPLEMENTAL_WORKOUT = "/api/v1/supplemental-workout"
SUPPLEMENTAL_UPDATES = "/api/v1/supplemental-workout/updates"
WORKOUT_DAY = "/api/v1/workout-day"
WORKOUT_SESSIONS = "/api/v1/workout-sessions"
PLANNED_WORKOUT = "/api/v1/planned-workout"
WORKOUT_SCHEDULE = "/api/v1/workout-schedule"
TRAINING_WEEK = "/api/v1/training-week"
DEFAULT_WORKOUT_SCHEDULE_DAYS = 7
MAX_WORKOUT_SCHEDULE_DAYS = 28
WORKOUT_HISTORY = "/api/v1/workout-history"
DEFAULT_WORKOUT_SESSION_DAYS = 14
MAX_WORKOUT_SESSION_DAYS = 56
EXERCISE_PROGRESS = "/api/v1/progress/exercise"
MUSCLE_PROGRESS = "/api/v1/progress/muscles"
WORKOUT_DURATION = "/api/v1/progress/workout-duration"
ACTIVE_WORKOUT = "/api/v1/active-workout"
WORKOUT_TIMER = "/api/v1/workout-timer"
WORKOUT_TIMER_ACTIONS = "/api/v1/workout-timer/actions"
CHANGE_WORKOUT_TIMER = "change_workout_timer"
PROGRESS_MEASUREMENTS = ("reps", "durationSeconds", "distanceMeters")
MAX_EXERCISE_PROGRESS_GROUPS = 16 * 7 * len(ALL_WORKOUT_DAYS) * 8
SET_LOOKUP = "/api/v1/workout-sets/by-exercise"
SET_BATCHES = "/api/v1/workout-sets/batches"
SET_CORRECTIONS = "/api/v1/workout-sets/corrections"
SET_REMOVALS = "/api/v1/workout-sets/removals"
SET_LOCATION_FIELDS = {"date", "weekday", "exerciseId"}
SNAPSHOT_PATTERN = re.compile(r"[0-9a-f]{64}")
ACTIVITY_ROW_BOUND = r"(?:0|[1-9][0-9]{0,18})"
ACTIVITY_CURSOR_PATTERN = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}\+00:00)\|([012])"
    rf"\|({ACTIVITY_ROW_BOUND})\|({ACTIVITY_ROW_BOUND})\|({ACTIVITY_ROW_BOUND})(?:\|({ACTIVITY_ROW_BOUND}))?"
)
NO_CREDENTIAL = (("WWW-Authenticate", "Bearer"),)
ROUTES = {
    "/api/v1/credential": ("GET", None),
    "/api/v1/exercises": ("GET", "catalog:read"),
    EXERCISE_VARIATIONS: ("GET", "catalog:read"),
    EXERCISE_DETAILS: ("GET", "catalog:read"),
    "/api/v1/equipment": ("GET", "equipment:read"),
    "/api/v1/routines": ("GET", "routines:read"),
    ROUTINE_DRAFTS: ("POST", "routines:draft"),
    WORKOUT_SWAP_DRAFTS: ("POST", "routines:draft"),
    "/api/v1/progress/weekly": ("GET", "workouts:read"),
    "/api/v1/workout-adjustments": ("GET", "workouts:read"),
    WORKOUT_DAY: ("GET", "workouts:read"),
    WORKOUT_SESSIONS: ("GET", "workouts:read"),
    PLANNED_WORKOUT: ("GET", "routines:read"),
    WORKOUT_SCHEDULE: ("GET", "routines:read"),
    TRAINING_WEEK: ("GET", "routines:read"),
    WORKOUT_HISTORY: ("GET", "workouts:read"),
    EXERCISE_PROGRESS: ("GET", "workouts:read"),
    MUSCLE_PROGRESS: ("GET", "workouts:read"),
    WORKOUT_DURATION: ("GET", "workouts:read"),
    ACTIVE_WORKOUT: ("GET", "workouts:read"),
    WORKOUT_TIMER: ("GET", WORKOUT_TIMER_SCOPE),
    WORKOUT_TIMER_ACTIONS: ("POST", WORKOUT_TIMER_SCOPE),
    "/api/v1/workout-sets": ("POST", "workouts:write"),
    SET_LOOKUP: ("GET", "workouts:read"),
    SET_BATCHES: ("POST", "workouts:write"),
    SET_CORRECTIONS: ("POST", "workouts:write"),
    SET_REMOVALS: ("POST", "workouts:delete"),
    FOOD_HABITS: ("GET", "food:read"),
    FOOD_HABIT_UPDATES: ("POST", "food:write"),
    BODY_MEASUREMENTS: ("GET", "measurements:read"),
    BODY_MEASUREMENT_UPDATES: ("POST", "measurements:write"),
    SUPPLEMENTAL_WORKOUT: ("GET", "supplemental:read"),
    SUPPLEMENTAL_UPDATES: ("POST", "supplemental:write"),
}
# The app also includes these local demonstration exercises, outside the imported catalog.
DEMO_EXERCISES = (
    ("chair-sit-to-stand", "High-chair sit-to-stand"),
    ("glute-bridge", "Glute bridge"),
    ("double-leg-calf-raise", "Two-leg calf raise"),
    ("hip-hinge", "Bodyweight hip hinge"),
    ("supported-hip-abduction", "Supported sideways leg lift"),
    ("supine-heel-slide", "Lying alternating heel slide"),
    ("supine-march", "Lying alternating march"),
    ("arms-down-dead-bug", "Arms-down dead bug"),
    ("short-curl-up", "Short curl-up"),
    ("floor-push-up", "Regular floor push-up"),
    ("single-arm-band-row", "Single-arm band row"),
    ("shallow-wall-push-up", "Shallow wall push-up"),
    ("low-band-row", "Short-range low band row"),
    ("knee-warmup-slide", "Right heel slide"),
    ("quad-set", "Right quad hold"),
    ("shoulder-blade-set", "Shoulder blade set"),
    ("shoulder-internal-rotation-hold", "Right shoulder inward press"),
    ("glute-bridge-band", "Glute bridge (with band)"),
    ("supported-hip-abduction-band", "Supported sideways leg lift (with band)"),
    ("kickstand-hip-hinge", "Kickstand hip hinge"),
)
# Built-in demonstrations are absent from catalog.json. Keep these aligned with workouts.js.
DEMO_EQUIPMENT = {
    "chair-sit-to-stand": ("chair",),
    "glute-bridge-band": ("resistance_band",),
    "supported-hip-abduction": ("stable_support",),
    "supported-hip-abduction-band": ("stable_support", "resistance_band"),
    "single-arm-band-row": ("resistance_band", "band_anchor"),
    "low-band-row": ("resistance_band", "band_anchor"),
    "shallow-wall-push-up": ("wall",),
    "quad-set": ("towel",),
}


class APIError(Exception):
    def __init__(self, status, message, headers=()):
        super().__init__(message)
        self.status = status
        self.headers = headers


def canonical_json(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True, ensure_ascii=True)


def search_text(value):
    normalized = unicodedata.normalize("NFKD", value).casefold()
    stripped = "".join(char for char in normalized if not unicodedata.combining(char))
    return re.sub(r"[\W_]+", " ", stripped).strip()


def exercise_search_phrase(value):
    return EXERCISE_SPELLING.sub(r"\1 up", value)


def exercise_search_rank(item, phrase):
    name = exercise_search_phrase(search_text(item["name"]))
    if name == phrase:
        return 0
    if name.startswith(phrase):
        return 1
    return 2 if phrase in name else 3


def query_values(raw, allowed):
    if len(raw) > 1024:
        raise APIError(400, "The query is too long.")
    try:
        fields = parse_qs(raw, keep_blank_values=True, strict_parsing=True, errors="strict", max_num_fields=len(allowed))
    except ValueError:
        raise APIError(400, "Invalid query parameters.") from None
    if fields.keys() - allowed or any(len(values) != 1 for values in fields.values()):
        raise APIError(400, "Unknown or repeated query parameter.")
    return {key: values[0] for key, values in fields.items()}


def query_int(text, name, maximum, minimum=1):
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,15})", text) or not minimum <= int(text) <= maximum:
        raise APIError(400, f"{name} must be a whole number from {minimum} through {maximum}.")
    return int(text)


def request_date(value, today):
    if not isinstance(value, str) or not DATE_PATTERN.fullmatch(value):
        raise APIError(400, "Use a date in YYYY-MM-DD format.")
    try:
        day = date.fromisoformat(value)
    except ValueError:
        raise APIError(400, "The calendar date is invalid.") from None
    if not EARLIEST_DATE <= day <= today:
        raise APIError(400, "Use a date from 1901 through today in your configured timezone.")
    return day


def exercise_identifier(value):
    if not isinstance(value, str) or not EXERCISE_PATTERN.fullmatch(value):
        raise APIError(400, "An exercise ID is required.")
    return value


def workout_set_values(detail):
    if not isinstance(detail, dict) or detail.keys() - SET_FIELDS:
        raise APIError(400, "Use only the documented set quantities and resistance fields.")
    try:
        cleaned = clean_set(detail, portable=True)
    except ValueError as error:
        raise APIError(400, str(error)) from None
    load = cleaned.get("load")
    if isinstance(load, float) and load.is_integer():
        cleaned["load"] = int(load)
    return cleaned


def set_receipt(location, number, work_set):
    return {**location, "setNumber": number,
            **{key: work_set[key] for key in work_set.keys() & (SET_FIELDS | {"plannedSetNumber"})}}


def recorded_sets(records, location):
    return records.get(location["date"], {}).get("workouts", {}).get(location["weekday"], {}).get(
        location["exerciseId"], [],
    )


def require_set_snapshot(value):
    if not isinstance(value, str) or not SNAPSHOT_PATTERN.fullmatch(value):
        raise APIError(400, "A workout set snapshot is required.")
    return value


def include_custom_workouts(args, scopes):
    selection = args.get("includeCustom", "false")
    if selection not in ("true", "false"):
        raise APIError(400, "Use true or false for includeCustom.")
    if selection == "true" and "routines:read" not in scopes:
        raise APIError(403, "Include custom exercises by adding the routines:read scope.")
    return selection == "true"


def registered_exercise_ids(plan):
    return {item["id"] for item in plan["customExercises"]}


def visible_workout_slots(entry, visible_ids):
    workouts = entry.get("workouts", {})
    for weekday in ALL_WORKOUT_DAYS:
        exercises = sorted(
            (exercise_id, len(sets)) for exercise_id, sets in workouts.get(weekday, {}).items()
            if sets and exercise_id in visible_ids
        )
        if exercises:
            yield weekday, exercises


def workout_recorded(entry):
    return (entry.get("strength") is True or bool(entry.get("rotationCompletion"))
            or any(sets for workouts in entry.get("workouts", {}).values() for sets in workouts.values()))


def workout_schedule_items(plan, records, today, first, days):
    if days <= 0:
        return
    completions = completed_rotation(plan.get("rotation"), records)
    summaries = {item["id"]: {"id": item["id"], "name": item["name"]} for item in plan["routines"]}
    for offset in range(days):
        day = first + timedelta(days=offset)
        weekday = ALL_WORKOUT_DAYS[day.weekday()]
        routine_id, context = scheduled_workout(plan, day, weekday, records, rotation_completions=completions)
        source = context["source"]
        routine = summaries.get(routine_id)
        if source == "rotation" and day > today:
            status, routine = "conditional", None
        elif context.get("rotation", {}).get("completed") and routine is not None:
            status = "completed"
        elif routine is not None:
            status = "scheduled"
        else:
            status = "skipped" if source == "override" else "rest"
        item = {"date": day.isoformat(), "weekday": weekday, "source": source, "status": status, "routine": routine}
        if "program" in context:
            item["program"] = context["program"]
        yield item


def requested_history_side(args):
    side = args.get("side")
    if "side" in args and side not in ("left", "right", "unlabelled"):
        raise APIError(400, "Use left, right or unlabelled for side.")
    return side


def planned_exercise(plan, day, weekday, exercise, records, today):
    entry = records.get(day.isoformat(), {})
    quick = entry.get("quickWorkout")
    if quick and quick["slot"] == weekday:
        return any(item["exerciseId"] == exercise for item in quick["exercises"])
    routine_id, assignment = scheduled_workout(plan, day, weekday, records)
    rotation = assignment.get("rotation")
    # A past date without a completed rotation only previews the next routine.
    if rotation is not None and not rotation["completed"] and day != today:
        return False
    routine = next((item for item in plan["routines"] if item["id"] == routine_id), None)
    if routine is None:
        return False
    scheduled = [item["exerciseId"] for item in routine["exercises"]]
    used = set(scheduled)
    replacements = entry.get("exerciseSwaps", {}).get(weekday, {})
    # Match the workout cards: a replacement can never reuse an ID from the
    # routine or one already assigned to an earlier card.
    for source in scheduled:
        replacement = replacements.get(source)
        if replacement and replacement not in used:
            used.add(replacement)
            if replacement == exercise:
                return True
        elif source == exercise:
            return True
    return False


def monday(day):
    return day - timedelta(days=day.weekday())


def normalized_key(value):
    if not re.fullmatch(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", value):
        raise APIError(400, "A canonical UUID Idempotency-Key is required.")
    parsed = uuid.UUID(value)
    if parsed.variant != uuid.RFC_4122:
        raise APIError(400, "The Idempotency-Key must use a standard UUID variant.")
    return value


def catalog_projection(catalog_path):
    return project_catalog(read_catalog(catalog_path))


def read_catalog(catalog_path):
    if not catalog_path.is_file():
        return {"exercises": []}
    with catalog_path.open(encoding="utf-8") as file:
        data = json.load(file)
    if (not isinstance(data, dict) or type(data.get("schema_version")) is not int
            or data["schema_version"] not in (1, 2) or not isinstance(data.get("exercises"), list)):
        raise ValueError("The exercise catalog uses an unsupported schema.")
    return data


def project_catalog(data):
    items = {}
    retired_ids = set()
    for raw in data["exercises"]:
        item = {"id": raw["id"], "name": raw["name"], "equipmentGroup": raw["equipment_group"],
                "difficulty": raw["difficulty"]}
        muscles = raw.get("muscles", {})
        text = search_text(" ".join((
            item["name"], item["id"], *raw.get("aliases", []), *raw.get("equipment", []),
            *muscles.get("primary", []), *muscles.get("secondary", []), raw.get("movement_pattern") or "",
        )))
        items[item["id"]] = (item, text)
    retired = data.get("retired")
    if isinstance(retired, dict):
        retired_ids.update(exercise_id for exercise_id in retired if EXERCISE_PATTERN.fullmatch(exercise_id))
    for exercise_id, name in DEMO_EXERCISES:
        equipment = "minimal_equipment" if exercise_id.endswith(("-band", "-band-row")) else "bodyweight"
        difficulty = "intermediate" if exercise_id in ("floor-push-up", "arms-down-dead-bug", "kickstand-hip-hinge") else "beginner"
        items[exercise_id] = (
            {"id": exercise_id, "name": name, "equipmentGroup": equipment, "difficulty": difficulty},
            search_text(f"{name} {exercise_id}"),
        )
    valid_redirects = {
        old: new for old, new in data.get("redirects", {}).items()
        if old not in items and EXERCISE_PATTERN.fullmatch(old) and new in items
    }
    return items, valid_redirects, retired_ids


def catalog_search_details(rows):
    built_in_ids = {exercise_id for exercise_id, _ in DEMO_EXERCISES}
    details = {}
    for row in rows:
        exercise_id = row["id"]
        equipment = row.get("equipment")
        tracking = row.get("tracking_type")
        load_mode = row.get("load_mode")
        if (exercise_id not in built_in_ids and isinstance(equipment, list)
                and all(isinstance(tag, str) and tag in CATALOG_EQUIPMENT_TAGS for tag in equipment)
                and tracking in CATALOG_TRACKING_TYPES and load_mode in CATALOG_LOAD_MODES):
            details[exercise_id] = {"equipment": equipment, "trackingType": tracking, "loadMode": load_mode}
    return details


def sort_exercises(items):
    return sorted(items.values(), key=lambda pair: (search_text(pair[0]["name"]), pair[0]["id"]))


def empty_variations():
    return {"easier": [], "harder": [], "alternatives": []}


def exercise_variation_index(path):
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
        raise ValueError("The exercise variations use an unsupported schema.")
    by_id = defaultdict(empty_variations)
    for easier, harder in data["progressions"]:
        by_id[easier]["harder"].append(harder)
        by_id[harder]["easier"].append(easier)
    for left, right in data["alternatives"]:
        by_id[left]["alternatives"].append(right)
        by_id[right]["alternatives"].append(left)
    for equivalent, canonical in data["equivalents"].items():
        if canonical in by_id:
            by_id[equivalent] = by_id[canonical]
    return dict(by_id)


def cursor_value(offset, fingerprint):
    return base64.urlsafe_b64encode(f"{offset}:{fingerprint}".encode("ascii")).decode("ascii").rstrip("=")


def cursor_offset(cursor, fingerprint):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", cursor):
        raise APIError(400, "The exercise search cursor is invalid.")
    try:
        decoded = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode("ascii")
        offset, _, signature = decoded.partition(":")
        if not re.fullmatch(r"[1-9][0-9]{0,8}", offset) or signature != fingerprint:
            raise ValueError()
        return int(offset)
    except (ValueError, binascii.Error):
        raise APIError(400, "The exercise search cursor does not match these filters.") from None


class AgentAPI:
    def __init__(self, store, routines, timezone, catalog_path, *, equipment_profiles=None, active_workout=None,
                 detailed_demo_ids=()):
        self.store = store
        self.routines = routines
        self.timezone = timezone
        self.active_workout = ActiveWorkoutStore(store.connect, timezone) if active_workout is None else active_workout
        self.equipment_profiles = (
            EquipmentProfilesStore(store.connect) if equipment_profiles is None else equipment_profiles
        )
        self.tokens = AgentTokenStore(store)
        catalog_data = read_catalog(catalog_path)
        self.catalog, self.redirects, retired_ids = project_catalog(catalog_data)
        self.catalog_details = catalog_search_details(catalog_data["exercises"])
        guides_path = catalog_path.with_name("exercise-guides.json")
        self.form_guides = load_exercise_guides(
            guides_path, active_ids={row["id"] for row in catalog_data["exercises"]},
        ) if guides_path.is_file() else {}
        self.detailed_demo_ids = self.catalog.keys() & detailed_demo_ids
        self.equipment_requirements = {
            row["id"]: frozenset(row.get("equipment") or []) - {"bodyweight"} for row in catalog_data["exercises"]
        }
        self.equipment_requirements.update({exercise_id: frozenset(DEMO_EQUIPMENT.get(exercise_id, ()))
                                            for exercise_id, _ in DEMO_EXERCISES})
        self.primary_profiles = public_profiles(catalog_data["exercises"], self.redirects)
        self.variation_ids = exercise_variation_index(catalog_path.with_name("exercise-relations.json"))
        self.legacy_exercise_ids = self.redirects.keys() | retired_ids
        self.public_exercise_ids = self.catalog.keys() | self.legacy_exercise_ids
        self.sorted_exercises = sort_exercises(self.catalog)
        self.exercise_names = {exercise_id: item["name"] for exercise_id, (item, _) in self.catalog.items()}
        self.exercise_names.update({alias: self.exercise_names[original] for alias, original in self.redirects.items()})
        self.supplementals = SupplementalStore(store.connect, routines.read_in_transaction, timezone, self.exercise_names)
        retired_names = catalog_data.get("retired", {})
        self.legacy_exercise_names = {exercise_id: name for exercise_id, name in retired_names.items()
                                      if exercise_id in retired_ids and isinstance(name, str)} if isinstance(retired_names, dict) else {}
        self.drafts = RoutineDraftStore(routines, self.catalog, legacy_exercise_ids=self.legacy_exercise_ids, timezone=timezone)
        self.workout_swap_drafts = None
        with closing(self.store.connect()) as connection, connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS agent_write_receipts (
                    operation TEXT NOT NULL,
                    request_key TEXT NOT NULL,
                    token_id TEXT NOT NULL,
                    occurred_at REAL NOT NULL,
                    fingerprint BLOB NOT NULL,
                    receipt TEXT NOT NULL,
                    PRIMARY KEY (operation, request_key)
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS agent_workout_snapshot_key (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    key BLOB NOT NULL CHECK (length(key) = 32)
                )
            """)
            connection.execute("INSERT OR IGNORE INTO agent_workout_snapshot_key VALUES (1, ?)",
                               (secrets.token_bytes(32),))
            self.snapshot_key = connection.execute("SELECT key FROM agent_workout_snapshot_key WHERE id = 1").fetchone()[0]

    def owner_activity(self, raw_query):
        args = query_values(raw_query, {"before", "limit"})
        page_size = query_int(args.get("limit", "20"), "limit", 50)
        recorded_at, source, local_id = None, 0, 0
        bounds = None
        if "before" in args:
            match = ACTIVITY_CURSOR_PATTERN.fullmatch(args["before"])
            if not match:
                raise APIError(400, "Use the activity cursor returned by the previous page.")
            recorded_at, source, local_id = match[1], int(match[2]), int(match[3])
            bounds = (int(match[4]), int(match[5]), int(match[6] or 0))
            if max(bounds) > 2**63 - 1 or not 0 < local_id <= bounds[source]:
                raise APIError(400, "Use the activity cursor returned by the previous page.")
            try:
                datetime.fromisoformat(recorded_at)
            except ValueError:
                raise APIError(400, "Use the activity cursor returned by the previous page.") from None

        with closing(self.store.connect()) as connection:
            connection.execute("BEGIN")
            if bounds is None:
                receipt_bound, draft_bound = connection.execute("""
                    SELECT COALESCE((SELECT MAX(rowid) FROM agent_write_receipts), 0),
                           COALESCE((SELECT MAX(rowid) FROM routine_drafts), 0)
                """).fetchone()
                swap_bound = connection.execute("""
                    SELECT COALESCE(MAX(rowid), 0) FROM workout_swap_drafts
                """).fetchone()[0] if self.workout_swap_drafts is not None else 0
                bounds = (receipt_bound, draft_bound, swap_bound)
            swap_activity = """
                    UNION ALL
                    SELECT 'propose_workout_swap', created_at, 2, rowid, token_id
                    FROM workout_swap_drafts WHERE rowid <= :swap_bound
            """ if self.workout_swap_drafts is not None else ""
            rows = connection.execute(f"""
                WITH activity(operation, recorded_at, source, local_id, token_id) AS (
                    SELECT operation, strftime('%Y-%m-%dT%H:%M:%f+00:00', occurred_at, 'unixepoch'), 0, rowid, token_id
                    FROM agent_write_receipts WHERE rowid <= :receipt_bound
                    UNION ALL
                    SELECT 'propose_routine_draft', created_at, 1, rowid, token_id
                    FROM routine_drafts WHERE rowid <= :draft_bound
                    {swap_activity}
                )
                SELECT activity.operation, activity.recorded_at, activity.source, activity.local_id, agent_tokens.label
                FROM activity LEFT JOIN agent_tokens ON agent_tokens.id = activity.token_id
                WHERE :recorded_at IS NULL OR (activity.recorded_at, activity.source, activity.local_id)
                    < (:recorded_at, :source, :local_id)
                ORDER BY activity.recorded_at DESC, activity.source DESC, activity.local_id DESC
                LIMIT :fetch_count
            """, {"recorded_at": recorded_at, "source": source, "local_id": local_id,
                  "receipt_bound": bounds[0], "draft_bound": bounds[1], "swap_bound": bounds[2],
                  "fetch_count": page_size + 1}).fetchall()
        entries = [{"operation": operation, "occurredAt": stamp, "credentialLabel": label}
                   for operation, stamp, _, _, label in rows[:page_size]]
        next_before = None
        if len(rows) > page_size:
            _, stamp, source, local_id, _ = rows[page_size - 1]
            next_before = f"{stamp}|{source}|{local_id}|{bounds[0]}|{bounds[1]}|{bounds[2]}"
        return {"entries": entries, "nextBefore": next_before}

    def search(self, raw_query, scopes):
        args = query_values(raw_query, {
            "q", "equipment", "difficulty", "cursor", "limit", "includeCustom", "includeDetails", "availableOnly",
        })
        query = args.get("q", "")
        equipment, difficulty = args.get("equipment", ""), args.get("difficulty", "")
        custom = args.get("includeCustom", "false")
        details = args.get("includeDetails", "false")
        available = args.get("availableOnly", "false")
        if (len(query) > 120 or equipment not in ("", *EQUIPMENT_GROUPS)
                or difficulty not in ("", *DIFFICULTIES)
                or any(flag not in ("true", "false") for flag in (custom, details, available))):
            raise APIError(400, "Invalid exercise search filters.")
        inventory = None
        if available == "true":
            if "equipment:read" not in scopes:
                raise APIError(403, "Filter by active equipment by adding the equipment:read scope.")
            inventory = self.active_equipment_tags()
            if inventory is None:
                raise APIError(409, "Choose an active equipment profile in Settings before filtering by available equipment.")
        limit = query_int(args.get("limit", "20"), "limit", 50)
        candidates = self.sorted_exercises
        custom_ids = set()
        if custom == "true":
            if "routines:read" not in scopes:
                raise APIError(403, "Include custom exercises by adding the routines:read scope.")
            combined = dict(self.catalog)
            for entry in self.routines.read()["customExercises"]:
                item = {key: entry[key] for key in ("id", "name", "equipmentGroup", "difficulty")}
                combined[item["id"]] = (item, search_text(f"{item['name']} {item['id']}"))
                custom_ids.add(item["id"])
            candidates = sort_exercises(combined)

        exact_id = query.strip().casefold()
        query = search_text(query)
        spelling_search = (exact_id not in self.public_exercise_ids and exact_id not in custom_ids
                           and EXERCISE_SPELLING.search(query) is not None)
        if spelling_search:
            query = exercise_search_phrase(query)
        search_options = (query, equipment, difficulty, custom)
        if details == "true":
            search_options += ("includeDetails",)
        if inventory is not None:
            search_options += ("availableOnly", sorted(inventory))
        if spelling_search:
            # Offsets from the older matching and ordering rules may point at a different exercise.
            search_options += ("exercise-spellings-v1",)
            candidates = ((item, exercise_search_phrase(text)) for item, text in candidates)
        fingerprint = hashlib.sha256(canonical_json(search_options).encode()).hexdigest()[:10]
        start = cursor_offset(args["cursor"], fingerprint) if "cursor" in args else 0
        terms = query.split()
        matches = [
            item for item, text in candidates
            if (not equipment or item["equipmentGroup"] == equipment)
            and (not difficulty or item["difficulty"] == difficulty)
            and (inventory is None or self.equipment_supports(item, inventory, custom_ids))
            and all(term in text for term in terms)
        ]
        if spelling_search:
            matches.sort(key=lambda item: exercise_search_rank(item, query))
        end = start + limit
        page = matches[start:end]
        if details == "true":
            page = [
                {**item, "details": self.catalog_details[item["id"]]}
                if item["id"] in self.catalog_details and item["id"] not in custom_ids else item
                for item in page
            ]
        return {"items": page, "nextCursor": cursor_value(end, fingerprint) if end < len(matches) else None}

    def exact_public_exercise_id(self, raw_query):
        args = query_values(raw_query, {"exerciseId"})
        exercise_id = exercise_identifier(args.get("exerciseId"))
        if exercise_id not in self.catalog:
            raise APIError(404, "This exercise is unavailable in the public catalog.")
        return exercise_id

    def exercise_details(self, raw_query):
        exercise_id = self.exact_public_exercise_id(raw_query)
        form_guide = self.form_guides.get(exercise_id)
        result = {**self.catalog[exercise_id][0], "guidance": {
            "writtenGuide": form_guide is not None, "detailed3D": exercise_id in self.detailed_demo_ids,
        }}
        if exercise_id in self.catalog_details:
            result["details"] = self.catalog_details[exercise_id]
        if form_guide is not None:
            result["formGuide"] = form_guide
        return result

    def exercise_variations(self, raw_query):
        exercise_id = self.exact_public_exercise_id(raw_query)
        related = self.variation_ids.get(exercise_id, empty_variations())
        return {"exerciseId": exercise_id, **{
            direction: [self.catalog[target][0] for target in ids if target in self.catalog]
            for direction, ids in related.items()
        }}

    def routine_list(self, raw_query):
        args = query_values(raw_query, {"offset", "limit"})
        offset = query_int(args.get("offset", "0"), "offset", 199, 0)
        limit = query_int(args.get("limit", "20"), "limit", 50)
        payload = self.routines.read()
        routines = payload["routines"]
        items = []
        remaining_bytes = ROUTINE_PAGE_ITEM_BYTES
        for routine in routines[offset:offset + limit]:
            size = len(canonical_json(routine)) + 1  # Compact ASCII JSON, plus its array separator.
            if items and size > remaining_bytes:
                break
            items.append(routine)
            remaining_bytes -= size
        end = offset + len(items)
        return {"revision": payload["revision"], "items": items, "schedule": payload["schedule"],
                "nextOffset": end if end < len(routines) else None}

    def equipment_supports(self, item, inventory, custom_ids):
        exercise_id = item["id"]
        required = None if exercise_id in custom_ids else self.equipment_requirements.get(exercise_id)
        return required <= inventory if required else item["equipmentGroup"] == "bodyweight"

    def active_equipment_tags(self):
        saved = self.equipment_profiles.read()
        for profile in saved["profiles"]:
            if profile["id"] == saved["activeId"]:
                return EQUIPMENT_PROFILE_TAGS.intersection(profile["equipment"])
        return None

    def active_equipment(self, raw_query):
        query_values(raw_query, set())
        return {"equipment": sorted(self.active_equipment_tags() or ())}

    def weekly(self, raw_query):
        args = query_values(raw_query, {"from", "weeks"})
        weeks = query_int(args.get("weeks", "4"), "weeks", 16)
        today = datetime.now(self.timezone).date()
        start = monday(request_date(args["from"], today)) if "from" in args else monday(today) - timedelta(weeks=weeks - 1)
        records = self.store.read()["records"]
        totals = []
        for week in range(weeks):
            week_start = start + timedelta(weeks=week)
            sessions = sets = reps = 0
            volume = 0.0
            for offset in range(7):
                entry = records.get((week_start + timedelta(days=offset)).isoformat(), {})
                workouts = entry.get("workouts", {})
                sessions += bool(workouts or entry.get("strength") is True)
                for workout in workouts.values():
                    for exercise in workout.values():
                        sets += len(exercise)
                        for item in exercise:
                            set_reps = item.get("reps", 0)
                            reps += set_reps
                            if item.get("resistance") == "external-load" and "load" in item:
                                kg = item["load"] * 0.45359237 if item["unit"] == "lb" else item["load"]
                                volume += kg * set_reps
            totals.append({"weekStart": week_start.isoformat(), "sessions": sessions, "sets": sets, "reps": reps,
                           "resistanceVolumeKg": round(volume, 3)})
        return {"items": totals}

    def require_workout_exercise_access(self, connection, exercise_ids, allow_custom, unavailable):
        private_ids = registered_exercise_ids(self.routines.read_in_transaction(connection))
        private = bool(private_ids & exercise_ids)
        if private and not allow_custom:
            raise APIError(404, unavailable)
        return private

    def append(self, token_id, request_key, payload, *, allow_routines=False, allow_scheduled_legacy=False):
        if not isinstance(payload, dict) or payload.keys() - WRITE_FIELDS:
            raise APIError(400, "Use the documented date, exercise, set quantities and resistance fields.")
        today = datetime.now(self.timezone).date()
        day = request_date(payload.get("date"), today)
        exercise = exercise_identifier(payload.get("exerciseId"))
        work_set = workout_set_values({key: payload[key] for key in payload.keys() & SET_FIELDS})
        entry_date = day.isoformat()
        weekday = ALL_WORKOUT_DAYS[day.weekday()]
        unavailable = "Exercise ID not found in the catalog or your custom library."

        def require_access(connection):
            ids = {exercise, self.redirects.get(exercise, exercise)}
            return self.require_workout_exercise_access(connection, ids, allow_routines, unavailable)

        def append_set(connection):
            location = {"date": entry_date, "weekday": weekday, "exerciseId": exercise}
            revision, serialized = connection.execute("SELECT revision, records FROM fitness_log WHERE id = 1").fetchone()
            records = json.loads(serialized)
            if exercise not in self.catalog:
                plan = self.routines.read_in_transaction(connection)
                custom_ids = registered_exercise_ids(plan)
                if exercise not in custom_ids and not (
                    allow_scheduled_legacy and exercise in self.legacy_exercise_ids
                    and planned_exercise(plan, day, weekday, exercise, records, today)
                ):
                    if exercise not in self.redirects:
                        raise APIError(404, unavailable)
                    location["exerciseId"] = self.redirects[exercise]
            [receipt] = self.append_workout_sets(connection, records, revision, serialized, location, [work_set])
            return receipt

        return self.record_write(
            ADD_SET, token_id, request_key, (entry_date, exercise, work_set), append_set,
            credential_bound_exercise=exercise if exercise in self.legacy_exercise_ids else None,
            require_access=require_access,
        )

    def append_workout_sets(self, connection, records, revision, serialized, location, added):
        day, weekday, exercise = (location[key] for key in ("date", "weekday", "exerciseId"))
        entry = records.get(day, {})
        workout = entry.setdefault("workouts", {}).setdefault(weekday, {})
        if exercise not in workout and len(workout) >= 16:
            raise APIError(409, "The workout already contains 16 exercises.")
        sets = workout.setdefault(exercise, [])
        first = len(sets)
        if first + len(added) > 8:
            if len(added) == 1:
                raise APIError(409, "The exercise already contains eight sets on this day.")
            raise APIError(409, "The exercise can contain up to eight sets in its workout slot.")
        sets.extend(added)
        records[day] = clean_records({day: entry}, portable=True)[day]
        self.store.write_in_transaction(connection, records, revision, revision, serialized)
        return [set_receipt(location, number, item) for number, item in enumerate(added, first + 1)]

    def append_batch(self, token_id, request_key, payload, *, allow_routines):
        if not isinstance(payload, dict) or payload.keys() != SET_LOCATION_FIELDS | {"snapshot", "sets"}:
            raise APIError(400, "Send the set location, snapshot and measured sets.")
        today = datetime.now(self.timezone).date()
        location = self.set_location(payload, today=today)
        snapshot = require_set_snapshot(payload["snapshot"])
        supplied = payload["sets"]
        if not isinstance(supplied, list) or not 1 <= len(supplied) <= 8:
            raise APIError(400, "Send one to eight completed sets for the selected exercise.")
        added = [workout_set_values(item) for item in supplied]
        exercise = location["exerciseId"]
        day = date.fromisoformat(location["date"])
        weekday = location["weekday"]
        calendar_slot = weekday == ALL_WORKOUT_DAYS[day.weekday()]
        unavailable = "This exercise is unavailable for the selected workout slot."

        def require_access(connection):
            return self.require_workout_exercise_access(connection, {exercise}, allow_routines, unavailable)

        def append(connection):
            revision, serialized = connection.execute("SELECT revision, records FROM fitness_log WHERE id = 1").fetchone()
            records = json.loads(serialized)
            sets = recorded_sets(records, location)
            plan = self.routines.read_in_transaction(connection)
            if exercise in registered_exercise_ids(plan) or exercise in self.catalog:
                available = True
            else:
                available = exercise in self.legacy_exercise_ids and (
                    bool(sets) or (allow_routines and calendar_slot and planned_exercise(plan, day, weekday, exercise, records, today))
                )
            if not available:
                raise APIError(404, unavailable)
            if not hmac.compare_digest(snapshot, self.set_snapshot(revision, location, sets)):
                raise APIError(409, "The journal changed. Read the selected exercise’s current sets before appending a batch.")
            existing_slot = records.get(location["date"], {}).get("workouts", {}).get(weekday, {})
            if not calendar_slot and not any(existing_slot.values()):
                raise APIError(404, "The selected workout slot is unavailable.")
            appended = self.append_workout_sets(connection, records, revision, serialized, location, added)
            return {**location, "sets": appended}

        return self.record_write(ADD_SET_BATCH, token_id, request_key, (location, snapshot, added), append,
                                 receipt_label="workout set batch", credential_bound=True, require_access=require_access)

    def set_location(self, values, *, today=None):
        day = request_date(values.get("date"), today or datetime.now(self.timezone).date()).isoformat()
        exercise = exercise_identifier(values.get("exerciseId"))
        weekday = values.get("weekday")
        if weekday not in ALL_WORKOUT_DAYS:
            raise APIError(400, "A supported workout weekday is required.")
        return {"date": day, "weekday": weekday, "exerciseId": exercise}

    def set_snapshot(self, revision, location, sets):
        # The revision protects the ordinal even when an intervening edit leaves equal public values.
        # Bind the actual slot contents as well so a different revision history cannot reuse a snapshot.
        message = canonical_json((revision, location, sets)).encode()
        return hmac.digest(self.snapshot_key, message, "sha256").hex()

    def list_sets(self, raw_query, scopes):
        args = query_values(raw_query, SET_LOCATION_FIELDS | {"includeCustom"})
        location = self.set_location(args)
        include_custom = include_custom_workouts(args, scopes)
        revision, records, plan = self.training_snapshot()
        hidden = not include_custom and location["exerciseId"] in registered_exercise_ids(plan)
        sets = [] if hidden else recorded_sets(records, location)
        return {**location, "snapshot": self.set_snapshot(revision, location, sets),
                "sets": [set_receipt(location, number, work_set) for number, work_set in enumerate(sets, 1)]}

    def training_snapshot(self):
        with closing(self.store.connect()) as connection, connection:
            connection.execute("BEGIN")
            return self.training_snapshot_in_transaction(connection)

    def training_snapshot_in_transaction(self, connection):
        revision, serialized = connection.execute("SELECT revision, records FROM fitness_log WHERE id = 1").fetchone()
        plan = self.routines.read_in_transaction(connection)
        return revision, json.loads(serialized), plan

    def workout_journal(self, include_custom):
        revision, records, plan = self.training_snapshot()
        custom_ids = registered_exercise_ids(plan)
        # A current custom entry can shadow a public exercise ID.
        visible_ids = self.public_exercise_ids | custom_ids if include_custom else self.public_exercise_ids - custom_ids
        return revision, records, visible_ids

    def muscle_progress(self, raw_query, scopes):
        args = query_values(raw_query, {"date", "includeCustom", "includeTargets"})
        include_custom = include_custom_workouts(args, scopes)
        target_selection = args.get("includeTargets", "false")
        if target_selection not in ("true", "false"):
            raise APIError(400, "Use true or false for includeTargets.")
        if target_selection == "true" and "targets:read" not in scopes:
            raise APIError(403, "Include weekly muscle targets by adding the targets:read scope.")
        today = datetime.now(self.timezone).date()
        day = request_date(args["date"], today) if "date" in args else today
        this_week = monday(day)
        ongoing = this_week == monday(today)
        days = (today - this_week).days + 1 if ongoing else 7
        with closing(self.store.connect()) as connection, connection:
            connection.execute("BEGIN")
            _, records, plan = self.training_snapshot_in_transaction(connection)
            targets = (PreferencesStore.muscle_targets_in_transaction(connection)
                       if target_selection == "true" and ongoing else None)

        profiles = self.primary_profiles
        visible_ids = self.public_exercise_ids - registered_exercise_ids(plan)
        if include_custom:
            profiles = {**profiles, **{
                item["id"]: primary_groups(item.get("primaryMuscles", ())) for item in plan["customExercises"]
            }}
            visible_ids = None
        summary = {"date": day.isoformat(), "timezone": self.timezone.key}
        for key, start in (("current", this_week), ("previous", this_week - timedelta(weeks=1))):
            summary[key] = summarize_week(records, start, days, profiles, visible_ids=visible_ids)
        if targets is not None:
            summary["targets"] = targets
        return summary

    def planned_workout(self, raw_query):
        args = query_values(raw_query, {"date"})
        day = reporting_date(args["date"]) if "date" in args else datetime.now(self.timezone).date()
        if day is None:
            raise APIError(400, "Use a valid reporting date in YYYY-MM-DD format from 1901 through 9999.")
        weekday = ALL_WORKOUT_DAYS[day.weekday()]
        revision, records, plan = self.training_snapshot()
        routine_id, context = scheduled_workout(plan, day, weekday, records)
        routine = next((item for item in plan["routines"] if item["id"] == routine_id), None)
        return {"date": day.isoformat(), "weekday": weekday, **context, "planRevision": plan["revision"],
                "journalRevision": revision, "routine": routine}

    def workout_schedule(self, raw_query):
        args = query_values(raw_query, {"date", "days"})
        today = datetime.now(self.timezone).date()
        first = reporting_date(args["date"]) if "date" in args else today
        if first is None or first < today:
            raise APIError(400, "Use a valid reporting date in YYYY-MM-DD format from today onward.")
        days = query_int(args.get("days", str(DEFAULT_WORKOUT_SCHEDULE_DAYS)), "days", MAX_WORKOUT_SCHEDULE_DAYS)
        if (date.max - first).days < days - 1:
            raise APIError(400, "The workout schedule must end by 9999-12-31. Choose fewer days.")
        revision, records, plan = self.training_snapshot()
        items = list(workout_schedule_items(plan, records, today, first, days))
        return {"from": first.isoformat(), "through": items[-1]["date"], "today": today.isoformat(),
                "planRevision": plan["revision"], "journalRevision": revision, "items": items}

    def training_week(self, raw_query):
        args = query_values(raw_query, {"date"})
        today = datetime.now(self.timezone).date()
        selected = reporting_date(args["date"]) if "date" in args else today
        if selected is None:
            raise APIError(400, "Use a valid reporting date in YYYY-MM-DD format from 1901 through 9999.")
        week = monday(selected)
        first = max(week, EARLIEST_DATE)
        last = week + timedelta(days=min(6, (date.max - week).days))
        upcoming = max(first, today)
        revision, records, plan = self.training_snapshot()
        schedule = {
            item["date"]: {"status": item["status"], "routine": item["routine"]}
            for item in workout_schedule_items(plan, records, today, upcoming, (last - upcoming).days + 1)
        }
        items = []
        for offset in range((last - first).days + 1):
            day = first + timedelta(days=offset)
            day_key = day.isoformat()
            items.append({"date": day_key, "logged": day <= today and workout_recorded(records.get(day_key, {})),
                          "schedule": schedule.get(day_key)})
        return {"week": week.isoformat(), "today": today.isoformat(), "planRevision": plan["revision"],
                "journalRevision": revision, "items": items}

    def workout_day(self, raw_query, scopes):
        args = query_values(raw_query, {"date", "includeCustom"})
        day = request_date(args.get("date"), datetime.now(self.timezone).date()).isoformat()
        revision, records, visible_ids = self.workout_journal(include_custom_workouts(args, scopes))
        slots = {
            weekday: [{"exerciseId": exercise_id, "setCount": count} for exercise_id, count in exercises]
            for weekday, exercises in visible_workout_slots(records.get(day, {}), visible_ids)
        }
        return {"date": day, "revision": revision, "slots": slots}

    def workout_sessions(self, raw_query, scopes):
        args = query_values(raw_query, {"from", "through", "includeCustom"})
        today = datetime.now(self.timezone).date()
        through = request_date(args["through"], today) if "through" in args else today
        first = (
            request_date(args["from"], today) if "from" in args
            else max(EARLIEST_DATE, through - timedelta(days=DEFAULT_WORKOUT_SESSION_DAYS - 1))
        )
        days = (through - first).days + 1
        if not 1 <= days <= MAX_WORKOUT_SESSION_DAYS:
            raise APIError(400, "Use an inclusive workout session range from 1 through 56 days.")
        revision, records, visible_ids = self.workout_journal(include_custom_workouts(args, scopes))
        sessions = []
        for offset in range(days):
            day = (through - timedelta(days=offset)).isoformat()
            entry = records.get(day, {})
            quick_slot = entry.get("quickWorkout", {}).get("slot")
            for weekday, exercises in visible_workout_slots(entry, visible_ids):
                sessions.append({
                    "date": day, "weekday": weekday, "kind": "quick" if weekday == quick_slot else "standard",
                    "exerciseCount": len(exercises), "setCount": sum(count for _, count in exercises),
                })
        return {"from": first.isoformat(), "through": through.isoformat(), "revision": revision, "sessions": sessions}

    def workout_history(self, raw_query, scopes):
        args = query_values(raw_query, {"exerciseId", "through", "limit", "side", "includeCustom"})
        exercise = exercise_identifier(args.get("exerciseId"))
        limit = query_int(args.get("limit", "8"), "limit", 12)
        today = datetime.now(self.timezone).date()
        through = request_date(args["through"], today) if "through" in args else today
        side = requested_history_side(args)

        _, records, visible_ids = self.workout_journal(include_custom_workouts(args, scopes))
        if exercise not in visible_ids:
            raise APIError(404, "This exercise is unavailable.")
        sessions = []
        response = {"exerciseId": exercise, "through": through.isoformat(), "sessions": sessions}
        for day in sorted((day for day in records if day <= response["through"]), reverse=True):
            for weekday in ALL_WORKOUT_DAYS:
                location = {"date": day, "weekday": weekday, "exerciseId": exercise}
                sets = [set_receipt(location, number, item)
                        for number, item in enumerate(recorded_sets(records, location), 1)
                        if side is None or item.get("side", "unlabelled") == side]
                if sets:
                    sessions.append({"date": day, "weekday": weekday, "sets": sets})
                    if len(sessions) == limit:
                        return response
        return response

    def exercise_progress(self, raw_query, scopes):
        args = query_values(raw_query, {"exerciseId", "through", "weeks", "side", "includeCustom", "offset", "limit", "revision"})
        exercise = exercise_identifier(args.get("exerciseId"))
        today = datetime.now(self.timezone).date()
        through = request_date(args["through"], today) if "through" in args else today
        weeks = query_int(args.get("weeks", "8"), "weeks", 16)
        side = requested_history_side(args)
        offset = query_int(args.get("offset", "0"), "offset", MAX_EXERCISE_PROGRESS_GROUPS, 0)
        limit = query_int(args.get("limit", "12"), "limit", 24)
        if offset and not {"through", "revision"}.issubset(args):
            raise APIError(400, "Continue with the through date and revision from the previous page.")
        expected = query_int(args["revision"], "revision", 9_007_199_254_740_991, 0) if "revision" in args else None
        revision, records, visible_ids = self.workout_journal(include_custom_workouts(args, scopes))
        if exercise not in visible_ids:
            raise APIError(404, "This exercise is unavailable.")
        if expected is not None and revision != expected:
            raise APIError(409, "The workout journal changed. Restart the exercise progress request at offset zero.")

        last_week = monday(through)
        first_week = max(monday(EARLIEST_DATE), last_week - timedelta(weeks=weeks - 1))
        week_dates = [first_week + timedelta(weeks=index) for index in range((last_week - first_week).days // 7 + 1)]
        groups = {}
        for week in week_dates:
            week_key = week.isoformat()
            for day in range(min(7, (through - week).days + 1)):
                entry = records.get((week + timedelta(days=day)).isoformat(), {})
                workouts = entry.get("workouts", {})
                for slot in ALL_WORKOUT_DAYS:
                    for item in workouts.get(slot, {}).get(exercise, []):
                        recorded_side = item.get("side", "unlabelled")
                        if item.get("setType") == "warm-up" or (side is not None and side != recorded_side):
                            continue
                        resistance = item["resistance"]
                        key = (resistance, item.get("load"), item.get("unit"), recorded_side, item.get("setup", ""))
                        group = groups.get(key)
                        if group is None:
                            group = {"group": len(groups) + 1, "resistance": resistance, "side": recorded_side, "weeks": []}
                            if "load" in item:
                                group.update(load=item["load"], unit=item["unit"])
                            groups[key] = group
                        points = group["weeks"]
                        if not points or points[-1]["weekStart"] != week_key:
                            points.append({"weekStart": week_key, "sets": 0})
                        point = points[-1]
                        point["sets"] += 1
                        for measurement in PROGRESS_MEASUREMENTS:
                            if measurement in item:
                                summary = point.setdefault(measurement, {"total": 0, "sets": 0})
                                summary["total"] += item[measurement]
                                summary["sets"] += 1

        end = offset + limit
        items = list(groups.values())[offset:end]
        for group in items:
            for point in group["weeks"]:
                if distance := point.get("distanceMeters"):
                    distance["total"] = round(distance["total"], 1)
        return {"exerciseId": exercise, "through": through.isoformat(), "revision": revision,
                "weekStarts": [week.isoformat() for week in week_dates], "items": items,
                "nextOffset": end if end < len(groups) else None}

    def workout_adjustments(self, raw_query, scopes):
        args = query_values(raw_query, {"date", "includeCustom"})
        day = request_date(args.get("date"), datetime.now(self.timezone).date()).isoformat()
        revision, records, visible_ids = self.workout_journal(include_custom_workouts(args, scopes))
        saved = records.get(day, {}).get("exerciseSwaps")
        adjustments = {}
        for weekday, pairs in (clean_exercise_swaps(saved) if saved else {}).items():
            visible = {source: replacement for source, replacement in pairs.items()
                       if source in visible_ids and replacement in visible_ids}
            if visible:
                adjustments[weekday] = visible
        return {"date": day, "revision": revision, "exerciseSwaps": adjustments}

    def food_habits(self, raw_query):
        args = query_values(raw_query, {"date"})
        day = request_date(args.get("date"), datetime.now(self.timezone).date()).isoformat()
        entry = self.store.read()["records"].get(day, {})
        return {"date": day, **{field: entry[field] for field in FOOD_HABIT_FIELDS if entry.get(field) is not None}}

    def write_manual_fields(self, connection, day, changes, expected, conflict):
        revision, serialized = connection.execute("SELECT revision, records FROM fitness_log WHERE id = 1").fetchone()
        records = json.loads(serialized)
        entry = records.get(day, {})
        if any(entry.get(field) != baseline for field, baseline in expected.items()):
            raise APIError(409, conflict)
        records[day] = {**entry, **changes} if day in records else clean_records({day: changes}, portable=True)[day]
        self.store.write_in_transaction(connection, records, revision, revision, serialized)

    def log_food_habits(self, token_id, request_key, payload, *, allow_correction):
        if not isinstance(payload, dict) or payload.keys() - {"date", "expected", *FOOD_HABIT_FIELDS}:
            raise APIError(400, "Use only the documented date and food-habit counts and expectations.")
        changes = {field: payload[field] for field in FOOD_HABIT_FIELDS if field in payload}
        expected = payload.get("expected")
        if not changes or not isinstance(expected, dict) or expected.keys() != changes.keys():
            raise APIError(400, "Supply at least one count and the expected value of each updated count.")
        for field in changes:
            limit = INTEGER_LIMITS[field]
            count, baseline = changes[field], expected[field]
            if type(count) is not int or not 0 <= count <= limit:
                raise APIError(400, f"{field} must be a whole number from 0 through {limit}.")
            if baseline is not None and (type(baseline) is not int or not 0 <= baseline <= limit):
                raise APIError(400, f"Expected {field} must be null or a whole number from 0 through {limit}.")
        if not allow_correction and any(baseline is not None for baseline in expected.values()):
            raise APIError(403, "Correcting an existing food-habit count also requires food:read.")
        day = request_date(payload.get("date"), datetime.now(self.timezone).date()).isoformat()

        def update(connection):
            self.write_manual_fields(connection, day, changes, expected,
                                     "A selected food-habit count changed. Verify its saved value before updating it.")
            return {"date": day, **changes}

        return self.record_write(LOG_FOOD_HABITS, token_id, request_key, (day, expected, changes), update,
                                 receipt_label="food-habit update", credential_bound=True)

    def body_measurements(self, raw_query):
        args = query_values(raw_query, {"date"})
        today = datetime.now(self.timezone).date()
        day = request_date(args.get("date", today.isoformat()), today).isoformat()
        entry = self.store.read()["records"].get(day, {})
        return {"date": day, **{
            name: entry[field] for name, field in BODY_MEASUREMENT_FIELDS.items() if entry.get(field) is not None
        }}

    def log_body_measurements(self, token_id, request_key, payload, *, allow_correction):
        if not isinstance(payload, dict) or payload.keys() - {"date", "expected", *BODY_MEASUREMENT_FIELDS}:
            raise APIError(400, "Use only the documented date and manual body measurements and expectations.")
        submitted = {name: payload[name] for name in BODY_MEASUREMENT_FIELDS if name in payload}
        expected = payload.get("expected")
        if not submitted or not isinstance(expected, dict) or expected.keys() != submitted.keys():
            raise APIError(400, "Supply at least one measurement and the expected value of each updated measurement.")
        if any(value is None for value in submitted.values()):
            raise APIError(400, "Supply a measured value for each selected field.")
        today = datetime.now(self.timezone).date()
        day = request_date(payload.get("date", today.isoformat()), today).isoformat()
        fields = {name: BODY_MEASUREMENT_FIELDS[name] for name in submitted}
        baseline = {field: expected[name] for name, field in fields.items()}
        try:
            current = clean_records({day: {field: submitted[name] for name, field in fields.items()}}, portable=True)[day]
            canonical_baseline = clean_records({day: baseline}, portable=True).get(day, {})
        except ValueError:
            raise APIError(400, "Use finite measurements from 0.1 to 1000 kg or 0.1 to 2000 cm.") from None
        if any(canonical_baseline.get(field) != value for field, value in baseline.items()):
            raise APIError(400, "Use the saved measurement to one decimal place, or null if unrecorded.")
        if not allow_correction and any(value is not None for value in baseline.values()):
            raise APIError(403, "Correcting a saved body measurement also requires measurements:read.")
        changes = {field: current[field] for field in fields.values()}

        def update(connection):
            self.write_manual_fields(connection, day, changes, baseline,
                                     "A selected body measurement changed. Verify its saved value before updating it.")
            return {"date": day, **{name: changes[field] for name, field in fields.items()}}

        # An omitted date resolves on the first write. A retry of that request can arrive after midnight.
        return self.record_write(LOG_BODY_MEASUREMENTS, token_id, request_key,
                                 (payload.get("date"), expected, submitted), update,
                                 receipt_label="body measurement update", credential_bound=True)

    def supplemental_snapshot(self, current):
        if current["routine"] is None:
            return None
        basis = [LOG_SUPPLEMENTAL_COMPLETION, current["date"], current["revision"],
                 current["routine"], current["completed"]]
        if not current["saved"]:
            basis.extend((current["scheduleRevision"], current["planRevision"]))
        return hmac.digest(self.snapshot_key, canonical_json(basis).encode(), "sha256").hex()

    def supplemental_result(self, current, *, writable=True):
        return {
            "date": current["date"], "completed": current["completed"], "saved": current["saved"],
            "snapshot": self.supplemental_snapshot(current) if writable else None,
        }

    def supplemental_workout(self, raw_query):
        args = query_values(raw_query, {"date"})
        today = self.supplementals.today()
        day = reporting_date(args["date"]) if "date" in args else today
        if day is None:
            raise APIError(400, "Use a reporting date from 1901 through 9999 in YYYY-MM-DD format.")
        current = self.supplementals.read_workout(day.isoformat())
        routine = current["routine"]
        if routine is not None:
            exercises = []
            for entry in routine["exercises"]:
                exercise = {key: entry[key] for key in (
                    "exerciseId", "name", "sets", "reps", "durationSeconds", "restSeconds", "targetResistance", "setTargets",
                ) if key in entry}
                if "progression" in entry:
                    exercise["progression"] = {key: entry["progression"][key] for key in ("minReps", "maxReps")}
                exercises.append(exercise)
            routine = {"id": routine["id"], "name": routine["name"], "exercises": exercises}
        return {**self.supplemental_result(current, writable=day <= today), "routine": routine}

    def log_supplemental_completion(self, token_id, request_key, payload):
        if not isinstance(payload, dict) or payload.keys() != {"date", "snapshot", "completed"}:
            raise APIError(400, "Send the date, current checklist snapshot and completed exercise IDs.")
        day = reporting_date(payload["date"])
        if day is None:
            raise APIError(400, "Use a reporting date from 1901 through 9999 in YYYY-MM-DD format.")
        snapshot = payload["snapshot"]
        if not isinstance(snapshot, str) or not SNAPSHOT_PATTERN.fullmatch(snapshot):
            raise APIError(400, "Read the supplemental checklist to obtain its current write snapshot.")
        selected = checked_completed(payload["completed"])

        def update(connection):
            if day > self.supplementals.today():
                raise APIError(400, "Supplemental workouts can be saved through today.")
            current = self.supplementals.read_workout_in_transaction(connection, day)
            expected = self.supplemental_snapshot(current)
            if expected is None or not hmac.compare_digest(snapshot, expected):
                raise APIError(409, "The supplemental checklist changed. Read it again before saving.")
            saved = self.supplementals.save_workout_in_transaction(connection, current, selected)
            return self.supplemental_result(saved)

        return self.record_write(LOG_SUPPLEMENTAL_COMPLETION, token_id, request_key,
                                 (day.isoformat(), snapshot, sorted(selected)), update,
                                 receipt_label="supplemental checklist update", credential_bound=True)

    def replace_set(self, token_id, request_key, payload, *, allow_routines=False):
        required = SET_LOCATION_FIELDS | {"setNumber", "snapshot", "replacement"}
        if not isinstance(payload, dict) or payload.keys() - {"includeCustom"} != required:
            raise APIError(400, "Send the set location, ordinal, snapshot and replacement quantities.")
        include_custom = payload.get("includeCustom", False)
        if type(include_custom) is not bool:
            raise APIError(400, "Use a Boolean for includeCustom.")
        if include_custom and not allow_routines:
            raise APIError(403, "Include custom exercises by adding the routines:read scope.")
        location = self.set_location(payload)
        number = payload["setNumber"]
        if type(number) is not int or not 1 <= number <= 8:
            raise APIError(400, "Set number must be a whole number from 1 through 8.")
        snapshot = require_set_snapshot(payload["snapshot"])
        supplied = payload["replacement"]
        cleared = set()
        if isinstance(supplied, dict):
            nulls = {key for key, value in supplied.items() if value is None}
            cleared = nulls & {"side"}
            if {"load", "unit"} <= nulls:
                cleared.update(("load", "unit"))
            supplied = {key: value for key, value in supplied.items() if key not in cleared}
        replacement = workout_set_values(supplied)
        unavailable = "The selected workout set is unavailable."

        def require_access(connection):
            return self.require_workout_exercise_access(connection, {location["exerciseId"]}, include_custom, unavailable)

        def replace(connection):
            revision, serialized = connection.execute("SELECT revision, records FROM fitness_log WHERE id = 1").fetchone()
            records = json.loads(serialized)
            sets = recorded_sets(records, location)
            if not hmac.compare_digest(snapshot, self.set_snapshot(revision, location, sets)):
                raise APIError(409, "The journal changed. Read the workout sets again before making a correction.")
            if number > len(sets):
                raise APIError(404, unavailable)
            original = sets[number - 1]
            corrected = {**replacement}
            for owner_field in ("setup", "note", "plannedSetNumber"):
                if owner_field in original:
                    corrected[owner_field] = original[owner_field]
            if "side" not in cleared and "side" not in corrected and "side" in original:
                corrected["side"] = original["side"]
            if ("load" not in cleared and "load" not in corrected and {"load", "unit"} <= original.keys()
                    and corrected["resistance"] == original["resistance"]):
                corrected.update(load=original["load"], unit=original["unit"])
            sets[number - 1] = corrected
            self.store.write_in_transaction(connection, records, revision, revision, serialized)
            return set_receipt(location, number, corrected)

        requested = {**replacement, **dict.fromkeys(cleared)}
        fingerprint_data = (location, number, snapshot, requested)
        if include_custom:
            fingerprint_data += ("includeCustom",)
        return self.record_write(REPLACE_SET, token_id, request_key, fingerprint_data, replace,
                                 credential_bound=include_custom, require_access=require_access)

    def remove_set(self, token_id, request_key, payload, *, allow_routines=False):
        required = SET_LOCATION_FIELDS | {"setNumber", "snapshot"}
        if not isinstance(payload, dict) or payload.keys() - {"includeCustom"} != required:
            raise APIError(400, "Send the set location, ordinal and snapshot.")
        include_custom = payload.get("includeCustom", False)
        if type(include_custom) is not bool:
            raise APIError(400, "Use a Boolean for includeCustom.")
        if include_custom and not allow_routines:
            raise APIError(403, "Include custom exercises by adding the routines:read scope.")
        location = self.set_location(payload)
        number = payload["setNumber"]
        if type(number) is not int or not 1 <= number <= 8:
            raise APIError(400, "Set number must be a whole number from 1 through 8.")
        snapshot = require_set_snapshot(payload["snapshot"])
        day, weekday, exercise = (location[key] for key in ("date", "weekday", "exerciseId"))
        unavailable = "The selected workout set is unavailable."

        def require_access(connection):
            return self.require_workout_exercise_access(connection, {exercise}, include_custom, unavailable)

        def remove(connection):
            revision, serialized = connection.execute("SELECT revision, records FROM fitness_log WHERE id = 1").fetchone()
            records = json.loads(serialized)
            sets = recorded_sets(records, location)
            if not hmac.compare_digest(snapshot, self.set_snapshot(revision, location, sets)):
                raise APIError(409, "The journal changed. Read the workout sets again before removing a set.")
            if number > len(sets):
                raise APIError(404, unavailable)
            del sets[number - 1]
            if not sets:
                entry = records[day]
                workouts = entry["workouts"]
                del workouts[weekday][exercise]
                if not workouts[weekday]:
                    del workouts[weekday]
                if not workouts:
                    del entry["workouts"]
                quick = entry.get("quickWorkout")
                if quick and quick["slot"] == weekday:
                    quick["exercises"] = [item for item in quick["exercises"] if item["exerciseId"] != exercise]
                    if not quick["exercises"]:
                        del entry["quickWorkout"]
                if day not in clean_records({day: entry}, portable=True):
                    del records[day]
            self.store.write_in_transaction(connection, records, revision, revision, serialized)
            return {**location, "setNumber": number, "remainingSets": len(sets)}

        return self.record_write(REMOVE_SET, token_id, request_key, (location, number, snapshot, include_custom), remove,
                                 receipt_label="workout set removal", credential_bound=True, require_access=require_access)

    def change_workout_timer(self, token_id, request_key, payload):
        try:
            command = clock_request(payload, start_id=uuid.UUID(request_key).hex)
        except ValueError as error:
            raise APIError(400, str(error)) from None

        def apply(connection):
            try:
                return self.active_workout.change_for_agent(connection, command)
            except ClockConflict as error:
                raise APIError(409, str(error)) from None

        return self.record_write(CHANGE_WORKOUT_TIMER, token_id, request_key, command, apply,
                                 receipt_label="workout timer action", credential_bound=True)

    def record_write(self, operation, token_id, request_key, fingerprint_data, apply, *,
                     receipt_label="workout set", credential_bound=False, credential_bound_exercise=None,
                     require_access=None):
        fingerprint = hashlib.sha256(canonical_json(fingerprint_data).encode()).digest()
        with closing(self.store.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if not self.tokens.active(connection, token_id):
                raise APIError(401, "A valid Fitness Log agent token is required.", NO_CREDENTIAL)
            private = require_access(connection) if require_access is not None else False
            prior = connection.execute("""
                SELECT fingerprint, receipt, token_id FROM agent_write_receipts WHERE operation = ? AND request_key = ?
            """, (operation, request_key)).fetchone()
            if prior:
                stored_fingerprint, serialized_receipt, writer = prior
                receipt = json.loads(serialized_receipt)
                protected = credential_bound or private or (
                    credential_bound_exercise is not None and receipt.get("exerciseId") == credential_bound_exercise
                )
                if stored_fingerprint != fingerprint or (protected and writer != token_id):
                    raise APIError(409, f"That idempotency key already belongs to a different {receipt_label}.")
                return receipt, True
            receipt = apply(connection)
            # Existing databases use SQLite's INTEGER affinity here, which still preserves fractional seconds.
            connection.execute("INSERT INTO agent_write_receipts VALUES (?, ?, ?, ?, ?, ?)",
                               (operation, request_key, token_id, time.time(), fingerprint, canonical_json(receipt)))
        return receipt, False

    def route(self, environ, read_payload):
        if environ.get("HTTP_ORIGIN") is not None or environ.get("HTTP_SEC_FETCH_SITE") is not None:
            raise APIError(403, "Use an agent credential from a non-browser client.")
        principal = self.tokens.authenticate(environ.get("HTTP_AUTHORIZATION", ""))
        if principal is None:
            raise APIError(401, "A valid Fitness Log agent token is required.", NO_CREDENTIAL)
        path, method = environ["PATH_INFO"], environ["REQUEST_METHOD"]
        if path not in ROUTES:
            raise APIError(404, "Unknown agent API endpoint.")
        expected, scope = ROUTES[path]
        if method != expected and (method, expected) != ("HEAD", "GET"):
            raise APIError(405, "Method not allowed.", (("Allow", "GET, HEAD" if expected == "GET" else expected),))
        token_id, scopes = principal
        needs_workout_reader = path in (PLANNED_WORKOUT, WORKOUT_SCHEDULE, TRAINING_WEEK, SET_BATCHES, SET_REMOVALS,
                                        WORKOUT_SWAP_DRAFTS)
        if ((scope is not None and scope not in scopes)
                or (needs_workout_reader and "workouts:read" not in scopes)
                or (path in (ROUTINE_DRAFTS, WORKOUT_SWAP_DRAFTS) and "routines:read" not in scopes)
                or (path == SUPPLEMENTAL_UPDATES and "supplemental:read" not in scopes)):
            raise APIError(403, "The agent credential lacks the required scope.")
        query = environ.get("QUERY_STRING", "")
        if path == "/api/v1/credential":
            query_values(query, set())
            return 200, {"active": True}, ()
        if path == "/api/v1/exercises":
            return 200, self.search(query, scopes), ()
        if path == EXERCISE_VARIATIONS:
            return 200, self.exercise_variations(query), ()
        if path == EXERCISE_DETAILS:
            return 200, self.exercise_details(query), ()
        if path == "/api/v1/equipment":
            return 200, self.active_equipment(query), ()
        if path == "/api/v1/routines":
            return 200, self.routine_list(query), ()
        if path == "/api/v1/progress/weekly":
            return 200, self.weekly(query), ()
        if path == "/api/v1/workout-adjustments":
            return 200, self.workout_adjustments(query, scopes), ()
        if path == WORKOUT_DAY:
            return 200, self.workout_day(query, scopes), ()
        if path == WORKOUT_SESSIONS:
            return 200, self.workout_sessions(query, scopes), ()
        if path == PLANNED_WORKOUT:
            return 200, self.planned_workout(query), ()
        if path == WORKOUT_SCHEDULE:
            return 200, self.workout_schedule(query), ()
        if path == TRAINING_WEEK:
            return 200, self.training_week(query), ()
        if path == WORKOUT_HISTORY:
            return 200, self.workout_history(query, scopes), ()
        if path == EXERCISE_PROGRESS:
            return 200, self.exercise_progress(query, scopes), ()
        if path == MUSCLE_PROGRESS:
            return 200, self.muscle_progress(query, scopes), ()
        if path in (ACTIVE_WORKOUT, WORKOUT_TIMER):
            query_values(query, set())

            def require_active_token(connection):
                if not self.tokens.active(connection, token_id):
                    raise APIError(401, "A valid Fitness Log agent token is required.", NO_CREDENTIAL)

            if path == WORKOUT_TIMER:
                return 200, self.active_workout.read_active_context(require_active_token, include_identity=True), ()
            return 200, self.active_workout.read_active_context(require_active_token), ()
        if path == WORKOUT_DURATION:
            selection = query_values(query, {"week", "weeks"})
            try:
                duration = self.active_workout.duration(**selection)
            except ValueError as error:
                raise APIError(400, str(error)) from None
            return 200, duration, ()
        if path == SET_LOOKUP:
            return 200, self.list_sets(query, scopes), ()
        if path == FOOD_HABITS:
            return 200, self.food_habits(query), ()
        if path == BODY_MEASUREMENTS:
            return 200, self.body_measurements(query), ()
        if path == SUPPLEMENTAL_WORKOUT:
            return 200, self.supplemental_workout(query), ()
        query_values(query, set())
        key = normalized_key(environ.get("HTTP_IDEMPOTENCY_KEY", ""))
        payload = read_payload()
        status = 201
        receipt_headers = ()
        if path == ROUTINE_DRAFTS:
            try:
                draft, replay = self.drafts.submit(
                    token_id, key, payload, allow_schedule="workouts:read" in scopes,
                )
            except DraftError as error:
                raise APIError(error.status, str(error), NO_CREDENTIAL if error.status == 401 else ()) from None
            review_path = ROUTINE_REVIEW_PATH
            # Only the response representation changes. The accepted mutation and UUID are the same.
            preferences = {part.strip().lower() for part in environ.get("HTTP_PREFER", "").split(",")}
            if EXACT_REVIEW_LINK_PREFERENCE in preferences:
                review_path += f"/{draft['id']}"
                receipt_headers = (("Preference-Applied", EXACT_REVIEW_LINK_PREFERENCE),)
            receipt = {"draftId": draft["id"], "status": "pending", "baseRevision": draft["baseRevision"],
                       "reviewPath": review_path}
        elif path == WORKOUT_SWAP_DRAFTS:
            if self.workout_swap_drafts is None:
                raise APIError(404, "Exercise swap proposals are unavailable.")
            try:
                proposal, replay = self.workout_swap_drafts.submit(token_id, key, payload)
            except DraftError as error:
                raise APIError(error.status, str(error), NO_CREDENTIAL if error.status == 401 else ()) from None
            status = 200 if replay else 201
            receipt = {**proposal, "reviewPath": f"{WORKOUT_SWAP_REVIEW_PATH}/{proposal['id']}", "replayed": replay}
        elif path == SET_CORRECTIONS:
            receipt, replay = self.replace_set(token_id, key, payload, allow_routines="routines:read" in scopes)
            status = 200
        elif path == SET_REMOVALS:
            receipt, replay = self.remove_set(token_id, key, payload, allow_routines="routines:read" in scopes)
            status = 200
        elif path == SET_BATCHES:
            receipt, replay = self.append_batch(token_id, key, payload, allow_routines="routines:read" in scopes)
        elif path == FOOD_HABIT_UPDATES:
            receipt, replay = self.log_food_habits(token_id, key, payload, allow_correction="food:read" in scopes)
            status = 200
        elif path == BODY_MEASUREMENT_UPDATES:
            receipt, replay = self.log_body_measurements(token_id, key, payload,
                                                         allow_correction="measurements:read" in scopes)
            status = 200
        elif path == WORKOUT_TIMER_ACTIONS:
            receipt, replay = self.change_workout_timer(token_id, key, payload)
            status = 200
        elif path == SUPPLEMENTAL_UPDATES:
            try:
                receipt, replay = self.log_supplemental_completion(token_id, key, payload)
            except SupplementalError as error:
                raise APIError(error.status, str(error)) from None
            status = 200
        else:
            receipt, replay = self.append(
                token_id, key, payload, allow_routines="routines:read" in scopes,
                allow_scheduled_legacy={"routines:read", "workouts:read"}.issubset(scopes),
            )
        if replay:
            receipt_headers += (("Idempotency-Replayed", "true"),)
        return status, receipt, receipt_headers
