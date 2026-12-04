"""Use real agent CLIs with disposable Fitness Log data and no model inference."""

import asyncio
from contextlib import asynccontextmanager, closing, contextmanager
from datetime import UTC, date, datetime, timedelta
from http.cookiejar import CookieJar
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
from socket import socket
import sys
import tempfile
from threading import Thread
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, HTTPErrorProcessor, Request, build_opener, urlopen
from uuid import uuid4
from wsgiref.simple_server import WSGIRequestHandler, make_server

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app"))
from portable import PortableApp
from shared_server import ALL_WORKOUT_DAYS, clean_records

SERVER_NAME = "fitness_smoke"
EXPECTED_TOOLS = {"search_exercises", "get_exercise_details", "get_exercise_variations", "get_active_equipment", "list_routines", "draft_routine",
                  "propose_workout_swap",
                  "get_weekly_progress", "get_workout_duration", "get_muscle_progress", "get_active_workout",
                  "get_workout_timer", "change_workout_timer",
                  "log_workout_set", "log_workout_sets", "get_workout_day", "get_workout_sets", "get_exercise_history",
                  "get_workout_adjustments", "replace_workout_set", "remove_workout_set", "get_food_habits", "log_food_habits",
                  "get_body_measurements", "log_body_measurements",
                  "get_exercise_progress", "list_workout_sessions", "get_planned_workout", "get_workout_schedule",
                  "get_training_week", "get_supplemental_workout",
                  "log_supplemental_completion"}
CLAUDE_EQUIPMENT_TOOL = f"mcp__{SERVER_NAME}__get_active_equipment"
CLAUDE_CATALOG_TOOL = f"mcp__{SERVER_NAME}__search_exercises"
CLAUDE_VARIATIONS_TOOL = f"mcp__{SERVER_NAME}__get_exercise_variations"
CLAUDE_ADJUSTMENTS_TOOL = f"mcp__{SERVER_NAME}__get_workout_adjustments"
CLAUDE_DAY_TOOL = f"mcp__{SERVER_NAME}__get_workout_day"
CLAUDE_SESSIONS_TOOL = f"mcp__{SERVER_NAME}__list_workout_sessions"
CLAUDE_HISTORY_TOOL = f"mcp__{SERVER_NAME}__get_exercise_history"
CLAUDE_ROUTINES_TOOL = f"mcp__{SERVER_NAME}__list_routines"
CLAUDE_DRAFT_TOOL = f"mcp__{SERVER_NAME}__draft_routine"
CLAUDE_PLANNED_TOOL = f"mcp__{SERVER_NAME}__get_planned_workout"
CLAUDE_SCHEDULE_TOOL = f"mcp__{SERVER_NAME}__get_workout_schedule"
CLAUDE_TRAINING_WEEK_TOOL = f"mcp__{SERVER_NAME}__get_training_week"
CLAUDE_WRITE_TOOL = f"mcp__{SERVER_NAME}__replace_workout_set"
CLAUDE_LOG_SET_TOOL = f"mcp__{SERVER_NAME}__log_workout_set"
CLAUDE_FOOD_READ_TOOL = f"mcp__{SERVER_NAME}__get_food_habits"
CLAUDE_FOOD_WRITE_TOOL = f"mcp__{SERVER_NAME}__log_food_habits"
CLAUDE_MEASUREMENTS_READ_TOOL = f"mcp__{SERVER_NAME}__get_body_measurements"
CLAUDE_MEASUREMENTS_WRITE_TOOL = f"mcp__{SERVER_NAME}__log_body_measurements"
CLAUDE_PROGRESS_TOOL = f"mcp__{SERVER_NAME}__get_exercise_progress"
CLAUDE_DURATION_TOOL = f"mcp__{SERVER_NAME}__get_workout_duration"
CLAUDE_ACTIVE_WORKOUT_TOOL = f"mcp__{SERVER_NAME}__get_active_workout"
CLAUDE_SET_LOOKUP_TOOL = f"mcp__{SERVER_NAME}__get_workout_sets"
CLAUDE_BATCH_TOOL = f"mcp__{SERVER_NAME}__log_workout_sets"
CLAUDE_REMOVE_SET_TOOL = f"mcp__{SERVER_NAME}__remove_workout_set"
CLAUDE_SUPPLEMENTAL_READ = f"mcp__{SERVER_NAME}__get_supplemental_workout"
CLAUDE_SUPPLEMENTAL_WRITE = f"mcp__{SERVER_NAME}__log_supplemental_completion"
EQUIPMENT_CALL_ID = "toolu_fitness_equipment"
CATALOG_CALL_ID = "toolu_fitness_catalog_details"
ACTIVE_CATALOG_CALL_ID = "toolu_fitness_catalog_active_equipment"
VARIATIONS_CALL_ID = "toolu_fitness_variations"
ADJUSTMENTS_CALL_ID = "toolu_fitness_adjustments"
DAY_CALL_ID = "toolu_fitness_day"
SESSIONS_CALL_ID = "toolu_fitness_sessions"
HISTORY_CALL_ID = "toolu_fitness_history"
ROUTINES_CALL_ID = "toolu_fitness_routines"
PLANNED_CALL_ID = "toolu_fitness_planned"
SCHEDULE_CALL_ID = "toolu_fitness_workout_schedule"
TRAINING_WEEK_CALL_ID = "toolu_fitness_training_week"
CORRECTION_CALL_ID = "toolu_fitness_fixture"
FOOD_READ_CALL_ID = "toolu_fitness_food_read"
FOOD_WRITE_CALL_ID = "toolu_fitness_food_write"
FOOD_REPLAY_CALL_ID = "toolu_fitness_food_replay"
FOOD_AFTER_CALL_ID = "toolu_fitness_food_after"
PROGRESS_FIRST_CALL_ID = "toolu_fitness_progress_first"
PROGRESS_SECOND_CALL_ID = "toolu_fitness_progress_second"
PROGRESS_TIME_CALL_ID = "toolu_fitness_progress_time"
DURATION_CALL_ID = "toolu_fitness_duration"
ACTIVE_WORKOUT_CALL_ID = "toolu_fitness_active_workout"
BATCH_LOOKUP_CALL_ID = "toolu_fitness_batch_lookup"
BATCH_WRITE_CALL_ID = "toolu_fitness_batch_write"
BATCH_REPLAY_CALL_ID = "toolu_fitness_batch_replay"
BATCH_AFTER_CALL_ID = "toolu_fitness_batch_after"
REMOVE_SET_CALL_ID = "toolu_fitness_remove_set"
REMOVE_SET_REPLAY_CALL_ID = "toolu_fitness_remove_set_replay"
REMOVE_SET_AFTER_CALL_ID = "toolu_fitness_remove_set_after"
DATED_DRAFT_CALL_ID = "toolu_fitness_dated_draft"
SUPPLEMENTAL_READ_CALL_ID = "toolu_fitness_supplemental_read"
SUPPLEMENTAL_WRITE_CALL_ID = "toolu_fitness_supplemental_write"
SUPPLEMENTAL_REPLAY_CALL_ID = "toolu_fitness_supplemental_replay"
SUPPLEMENTAL_AFTER_CALL_ID = "toolu_fitness_supplemental_after"
MEASUREMENTS_READ_CALL_ID = "toolu_fitness_measurements_read"
MEASUREMENTS_WRITE_CALL_ID = "toolu_fitness_measurements_write"
MEASUREMENTS_REPLAY_CALL_ID = "toolu_fitness_measurements_replay"
MEASUREMENTS_AFTER_CALL_ID = "toolu_fitness_measurements_after"
FIXTURE_PASSWORD = "test-only synthetic owner password"
FIXTURE_EQUIPMENT = {"equipment": ["pullup_bar", "resistance_band"]}
FIXTURE_CATALOG_ID = "fitnesslog-kneeling-band-lat-pulldown"
FIXTURE_CATALOG_SEARCH = {"q": FIXTURE_CATALOG_ID, "include_details": True}
FIXTURE_ACTIVE_CATALOG_SEARCH = {**FIXTURE_CATALOG_SEARCH, "available_only": True}
FIXTURE_FILTERED_CATALOG = {"items": [], "nextCursor": None}
FIXTURE_VARIATIONS = {"exercise_id": "floor-push-up"}
FIXTURE_SWAPS = {"monday": {"hip-hinge": "glute-bridge"}}
FIXTURE_PLANNED_DATE = "2024-01-19"
FIXTURE_TIMED_ROUTINE = {
    "id": "fixture-timed-routine", "name": "Fixture holds",
    "intervals": {"workSeconds": 30, "restSeconds": 15},
    "exercises": [{
        "exerciseId": "oedb-2507", "sets": 2, "reps": 10, "durationSeconds": 45,
        "setTargets": [{"setNumber": 2, "durationSeconds": 52,
                        "targetResistance": {"resistance": "external-load", "load": 0.29, "unit": "lb"}}],
    }],
}
CODEX_SUPPLEMENTAL_DATE = "2024-01-22"
CLAUDE_SUPPLEMENTAL_DATE = "2024-01-23"
SUPPLEMENTAL_EXERCISE = "oedb-2507"
FIXTURE_MANUAL_WEIGHT_KG = 81.7
CODEX_WAIST_CM = 88.5
CLAUDE_MEASUREMENTS = {"weightKg": 81.2, "waistCm": 88.2}
FIXTURE_PROMPT = ("Read active equipment and catalog details. Check whether the active profile supports the exercise. "
                  "Find saved workouts and read their variations, "
                  "substitutions, history and timing. "
                  "Read the timed routine planned for the fixture date, the next three schedule days, "
                  "and the historical training week. "
                  "Correct the local fixture set, then read the food habits and record zero protein meals. "
                  "Read both pages of strength progress and check the timed progress separately. "
                  "Read the active workout context and whole-workout duration for the historical fixture week. "
                  "Look up the alternate slot, log the two completed sets together, and verify the batch replay. "
                  "Remove the accidental second set in that exact slot, retry the removal, and read the surviving sets. "
                  "Propose the saved timed routine for the fixture's future date for owner review. "
                  "Read the separate supplemental checklist, save one check, retry it, and verify the saved result. "
                  "Read the manual body measurements, correct the weight and waist together, retry, and read them back.")
FIXTURE_REPLY = "Fitness Log fixture completed."
HTTP_FIXTURE_PROMPT = "Read the fixture workout day, log the actual measured set, then read the day back."
HTTP_READ_CALL_ID = "toolu_http_read"
HTTP_WRITE_CALL_ID = "toolu_http_write"
HTTP_AFTER_CALL_ID = "toolu_http_after"
HTTP_TOKEN_ENV = "FITNESS_LOG_FIXTURE_MCP_TOKEN"
PROGRESS_STRENGTH_ID = "oedb-1084"
PROGRESS_TIME_ID = "fitnesslog-forearm-side-plank"
PROGRESS_WEEKS = ["2024-01-08", "2024-01-15"]
PROGRESS_WINDOW = {"through": "2024-01-21", "weeks": 2, "include_custom": False}
PROGRESS_FIRST = {**PROGRESS_WINDOW, "exercise_id": PROGRESS_STRENGTH_ID, "side": "unlabelled", "offset": 0, "limit": 1}
PROGRESS_TIME = {**PROGRESS_WINDOW, "exercise_id": PROGRESS_TIME_ID, "side": "right", "offset": 0, "limit": 1}
PROGRESS_SETUP_A = "Private fixture setup A"
PROGRESS_SETUP_B = "Private fixture setup B"
DURATION_QUERY = {"week": "2024-01-15", "weeks": 4}
DURATION_CLOCKS = (
    ("d1" * 16, "2024-01-08", "monday", 600),
    ("d2" * 16, "2024-01-15", "monday", 1500),
    ("d3" * 16, "2024-01-17", "wednesday", 0),
)
SESSIONS_FROM = "2024-01-08"
SESSIONS_THROUGH = "2024-01-21"
TRAINING_WEEK_QUERY = {"date": "2024-01-18"}
BATCH_DATE = "2024-01-05"
BATCH_EXERCISE = "single-arm-band-row"
CODEX_BATCH_SLOT = "tuesday"
CLAUDE_BATCH_SLOT = "thursday"
ACCIDENTAL_SET_NUMBER = 2
BATCH_EXISTING_SET = {"reps": 4, "resistance": "band-1"}
BATCH_SETS = [
    {"reps": 8, "resistance": "band-2", "setType": "drop", "side": "left", "rir": 1},
    {"reps": 7, "resistance": "band-3", "side": "right", "rpe": 8.5},
]


def progress_fixture():
    def press(reps, setup, **fields):
        return {"reps": reps, "resistance": "external-load", "load": 25, "unit": "kg", "setup": setup, **fields}

    def hold(seconds, side, **fields):
        return {"durationSeconds": seconds, "resistance": "bodyweight", "side": side, **fields}

    return {
        "2024-01-08": {"notes": "Owner-only fixture note", "workouts": {"monday": {
            PROGRESS_STRENGTH_ID: [press(99, PROGRESS_SETUP_A, load=99, setType="warm-up"),
                                   press(6, PROGRESS_SETUP_A), press(9, PROGRESS_SETUP_B), press(8, PROGRESS_SETUP_A),
                                   press(99, PROGRESS_SETUP_A, setType="warm-up"), press(16, PROGRESS_SETUP_B, side="left")],
            PROGRESS_TIME_ID: [hold(33, "right"), hold(19, "left"), hold(99, "right", setType="warm-up")],
        }}},
        "2024-01-18": {
            "workouts": {
                "tuesday": {"glute-bridge": [{"reps": 10, "resistance": "bodyweight"}]},
                "thursday": {
                    PROGRESS_STRENGTH_ID: [press(11, PROGRESS_SETUP_B), press(10, PROGRESS_SETUP_A)],
                    PROGRESS_TIME_ID: [hold(42, "right"), hold(45, "right"), hold(13, "left")],
                },
            },
            "quickWorkout": {"slot": "thursday", "exercises": [
                {"exerciseId": PROGRESS_STRENGTH_ID, "name": "Private fixture saved exercise title"},
                {"exerciseId": PROGRESS_TIME_ID, "name": "Private fixture saved hold title"},
            ]},
        },
    }


def assert_catalog_details(result):
    assert result == {"items": [{
        "id": FIXTURE_CATALOG_ID, "name": "Kneeling Band Lat Pulldown",
        "equipmentGroup": "minimal_equipment", "difficulty": "intermediate",
        "details": {"equipment": ["band_anchor", "resistance_band"], "trackingType": "weight_reps", "loadMode": "external"},
    }], "nextCursor": None}, result


def assert_session_discovery(result, revision):
    assert result == {"from": SESSIONS_FROM, "through": SESSIONS_THROUGH, "revision": revision, "sessions": [
        {"date": "2024-01-18", "weekday": "tuesday", "kind": "standard", "exerciseCount": 1, "setCount": 1},
        {"date": "2024-01-18", "weekday": "thursday", "kind": "quick", "exerciseCount": 2, "setCount": 5},
        {"date": "2024-01-08", "weekday": "monday", "kind": "standard", "exerciseCount": 2, "setCount": 9},
    ]}, result


def assert_planned_workout(result, plan_revision, journal_revision):
    assert result == {"date": FIXTURE_PLANNED_DATE, "weekday": "friday", "source": "override",
                      "planRevision": plan_revision, "journalRevision": journal_revision,
                      "routine": FIXTURE_TIMED_ROUTINE}, result


def assert_workout_schedule(result, start, plan_revision, journal_revision, *, approved=False):
    first = date.fromisoformat(start)
    items = []
    for offset in range(3):
        day = first + timedelta(days=offset)
        status, routine = "rest", None
        if offset == 2:
            status = "scheduled" if approved else "skipped"
            if approved:
                routine = {key: FIXTURE_TIMED_ROUTINE[key] for key in ("id", "name")}
        items.append({"date": day.isoformat(), "weekday": ALL_WORKOUT_DAYS[day.weekday()],
                      "source": "override" if offset == 2 else "weekly", "status": status, "routine": routine})
    assert result == {"from": start, "through": items[-1]["date"], "today": start,
                      "planRevision": plan_revision, "journalRevision": journal_revision, "items": items}, result


def assert_training_week(result, today, plan_revision, journal_revision):
    assert result == {"week": "2024-01-15", "today": today, "planRevision": plan_revision,
                      "journalRevision": journal_revision, "items": [
                          {"date": f"2024-01-{day}", "logged": day == 18, "schedule": None}
                          for day in range(15, 22)
                      ]}, result


def assert_pending_receipt(receipt, base_revision):
    assert receipt == {"draftId": receipt["draftId"], "status": "pending", "baseRevision": base_revision,
                       "reviewPath": f"/#routine-drafts/{receipt['draftId']}"}, receipt


class KeepLoginRedirect(HTTPErrorProcessor):
    def http_response(self, request, response):
        # The named-client image ships API code without the landing page assets.
        if response.status == 303:
            return response
        return super().http_response(request, response)


def login_owner(origin):
    browser = build_opener(HTTPCookieProcessor(CookieJar()), KeepLoginRedirect())
    login = Request(origin + "/login", data=urlencode({"password": FIXTURE_PASSWORD}).encode(),
                    headers={"Origin": origin})
    with browser.open(login, timeout=6) as response:
        assert response.status == 303 and response.headers["Location"] == "/"
    return browser


def issue_owner_credential(browser, origin, label, scopes):
    endpoint = origin + "/api/agent-credentials"
    request_id = uuid4().hex
    body = json.dumps({"label": label, "scopes": scopes, "days": 1,
                       "password": FIXTURE_PASSWORD, "requestId": request_id}).encode()
    request = Request(endpoint, data=body, headers={"Origin": origin, "Content-Type": "application/json"})
    with browser.open(request, timeout=6) as response:
        assert response.status == 201 and response.headers["Cache-Control"] == "no-store"
        issued = json.load(response)
    credential = issued["credential"]
    assert credential["id"] == request_id and credential["label"] == label
    assert set(credential["scopes"]) == set(scopes)
    with browser.open(endpoint, timeout=6) as response:
        listed = json.load(response)
    assert credential in listed["credentials"]
    assert issued["token"] not in json.dumps(listed)
    return issued["token"]


def update_timer_as_owner(browser, origin, **payload):
    body = json.dumps(payload).encode()
    request = Request(origin + "/api/active-workout", data=body,
                      headers={"Origin": origin, "Content-Type": "application/json"})
    with browser.open(request, timeout=6) as response:
        return json.load(response)["active"]


def assert_active_workout(sample, clock):
    assert type(sample["serverNow"]) is int and sample["serverNow"] >= clock["startedAt"], sample
    running = max(0, sample["serverNow"] - clock["resumedAt"]) if clock["status"] == "running" else 0
    assert sample == {"serverNow": sample["serverNow"], "today": clock["date"], "active": {
        "date": clock["date"], "slot": clock["slot"], "status": clock["status"],
        "elapsedSeconds": clock["elapsedSeconds"] + running,
    }}, sample


def apply_schedule_as_owner(browser, origin, receipt, plan, schedule_date, source, app):
    before_journal = app.store.read()
    assert app.routines.read() == plan
    with browser.open(origin + "/api/routine-drafts", timeout=6) as response:
        review = json.load(response)
    assert review["revision"] == plan["revision"]
    drafts = [item for item in review["items"] if item["id"] == receipt["draftId"]]
    assert len(drafts) == 1, drafts
    [draft] = drafts
    assert draft["status"] == "pending" and draft["baseRevision"] == receipt["baseRevision"]
    assert draft["routine"] == FIXTURE_TIMED_ROUTINE
    assert draft["scheduleChange"] == {"date": schedule_date, "before": {"routineId": None, "name": None, "source": source}}
    assert "scheduleStale" not in draft
    body = json.dumps({"revision": receipt["baseRevision"]}).encode()
    approval = Request(origin + f'/api/routine-drafts/{receipt["draftId"]}/apply', data=body,
                       headers={"Origin": origin, "Content-Type": "application/json", "X-Fitness-Log-Set-Targets": "1"})
    with browser.open(approval, timeout=6) as response:
        outcome = json.load(response)
    expected_plan = {**plan, "revision": plan["revision"] + 1,
                     "dateOverrides": {**plan["dateOverrides"], schedule_date: FIXTURE_TIMED_ROUTINE["id"]}}
    assert outcome["draft"]["id"] == receipt["draftId"] and outcome["draft"]["status"] == "applied"
    assert outcome["draft"]["scheduleChange"] == draft["scheduleChange"]
    assert outcome["plan"] == app.routines.read() == expected_plan
    assert app.store.read() == before_journal
    return expected_plan


def batch_location(weekday):
    return {"date": BATCH_DATE, "weekday": weekday, "exercise_id": BATCH_EXERCISE}


def assert_set_batch(before, receipt, replay, after, *, weekday):
    location = {"date": BATCH_DATE, "weekday": weekday, "exerciseId": BATCH_EXERCISE}
    old_set = {**location, **BATCH_EXISTING_SET, "setNumber": 1}
    new_sets = [{**location, **work_set, "setNumber": number} for number, work_set in enumerate(BATCH_SETS, 2)]
    assert before == {**location, "sets": [old_set], "snapshot": before["snapshot"]}, before
    assert receipt == replay == {**location, "sets": new_sets}, (receipt, replay)
    assert after["snapshot"] != before["snapshot"], after
    assert after == {**location, "sets": [old_set, *new_sets], "snapshot": after["snapshot"]}, after


def assert_set_removal(before, receipt, replay, after, *, weekday):
    location = {"date": BATCH_DATE, "weekday": weekday, "exerciseId": BATCH_EXERCISE}
    survivors = [{**location, **item, "setNumber": number} for number, item in
                 enumerate((BATCH_EXISTING_SET, BATCH_SETS[1]), 1)]
    assert receipt == replay == {**location, "setNumber": ACCIDENTAL_SET_NUMBER, "remainingSets": 2}, (receipt, replay)
    assert after["snapshot"] != before["snapshot"], after
    assert after == {**location, "sets": survivors, "snapshot": after["snapshot"]}, after


def supplemental_update(day):
    return {"date": day, "completed": [SUPPLEMENTAL_EXERCISE], "idempotency_key": str(uuid4())}


def assert_supplemental_round_trip(before, receipt, replay, after, *, day, app):
    exercise, = FIXTURE_TIMED_ROUTINE["exercises"]
    routine = {"id": FIXTURE_TIMED_ROUTINE["id"], "name": FIXTURE_TIMED_ROUTINE["name"],
               "exercises": [{**exercise, "name": "Forearm Plank"}]}
    assert re.fullmatch(r"[0-9a-f]{64}", before["snapshot"]), before
    assert before == {"date": day, "routine": routine, "completed": [], "saved": False,
                      "snapshot": before["snapshot"]}, before
    assert re.fullmatch(r"[0-9a-f]{64}", receipt["snapshot"]), receipt
    assert receipt["snapshot"] != before["snapshot"]
    assert receipt == replay == {"date": day, "completed": [SUPPLEMENTAL_EXERCISE], "saved": True,
                                 "snapshot": receipt["snapshot"]}, (receipt, replay)
    assert after == {**receipt, "routine": routine}, after
    stored = app.supplementals.read_workout(day)
    assert (stored["revision"], stored["completed"], stored["routine"], stored["saved"]) == (
        1, receipt["completed"], routine, True,
    ), stored


def assert_measurement_round_trip(before, receipt, replay, after, *, day, initial, changes):
    assert before == {"date": day, **initial}, before
    assert receipt == replay == {"date": day, **changes}, (receipt, replay)
    assert after == {"date": day, **initial, **changes}, after


def assert_exercise_progress(first, second, timed, revision):
    def week(start, sets, field, total):
        return {"weekStart": start, "sets": sets, field: {"total": total, "sets": sets}}

    base = {"exerciseId": PROGRESS_STRENGTH_ID, "through": PROGRESS_WINDOW["through"],
            "revision": revision, "weekStarts": PROGRESS_WEEKS}
    press = {"resistance": "external-load", "side": "unlabelled", "load": 25, "unit": "kg"}
    assert first == {**base, "nextOffset": 1, "items": [{**press, "group": 1, "weeks": [
        week(PROGRESS_WEEKS[0], 2, "reps", 14), week(PROGRESS_WEEKS[1], 1, "reps", 10),
    ]}]}, first
    assert second == {**base, "nextOffset": None, "items": [{**press, "group": 2, "weeks": [
        week(PROGRESS_WEEKS[0], 1, "reps", 9), week(PROGRESS_WEEKS[1], 1, "reps", 11),
    ]}]}, second
    assert timed == {**base, "exerciseId": PROGRESS_TIME_ID, "nextOffset": None, "items": [{
        "group": 1, "resistance": "bodyweight", "side": "right", "weeks": [
            week(PROGRESS_WEEKS[0], 1, "durationSeconds", 33), week(PROGRESS_WEEKS[1], 2, "durationSeconds", 87),
        ],
    }]}, timed


def seed_workout_duration(app):
    for identifier, day, slot, seconds in DURATION_CLOCKS:
        started = int(datetime.fromisoformat(f"{day}T12:00:00").replace(tzinfo=app.active_workout.zone).timestamp())
        with patch("active_workout.time", side_effect=[started, started + seconds]):
            app.active_workout.change({"action": "start", "id": identifier, "date": day, "slot": slot}, lambda _: None)
            app.active_workout.change({"action": "finish", "id": identifier, "revision": 1}, lambda _: None)


def assert_workout_duration(report, transmitted):
    assert date.fromisoformat(report["today"]) >= date(2024, 1, 21), report
    assert report == {
        "week": DURATION_QUERY["week"], "today": report["today"],
        "weeks": [
            {"week": "2023-12-25", "seconds": None, "sessions": 0, "days": 0},
            {"week": "2024-01-01", "seconds": None, "sessions": 0, "days": 0},
            {"week": "2024-01-08", "seconds": 600, "sessions": 1, "days": 1},
            {"week": "2024-01-15", "seconds": 1500, "sessions": 2, "days": 2},
        ],
        "comparison": {"week": "2024-01-08", "through": "2024-01-14", "seconds": 600, "sessions": 1, "days": 1},
        "daily": [{"date": "2024-01-15", "seconds": 1500, "sessions": 1},
                  {"date": "2024-01-17", "seconds": 0, "sessions": 1}],
    }, report
    exposed = json.dumps(transmitted)
    assert all(identifier not in exposed for identifier, *_ in DURATION_CLOCKS), "A private stopwatch ID was exposed."


class SilentHandler(WSGIRequestHandler):
    def log_message(self, _format, *_args):
        pass


def messages_events(model, block, delta, stop_reason):
    """Provide one deterministic Anthropic Messages stream on loopback."""
    message_id = f"msg_{block.get('id', 'fitness_done')}"
    events = [
        ("message_start", {"message": {
            "id": message_id, "type": "message", "role": "assistant", "model": model,
            "content": [], "stop_reason": None, "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 0},
        }}),
        ("content_block_start", {"index": 0, "content_block": block}),
        ("content_block_delta", {"index": 0, "delta": delta}),
        ("content_block_stop", {"index": 0}),
        ("message_delta", {"delta": {"stop_reason": stop_reason, "stop_sequence": None},
                           "usage": {"output_tokens": 1}}),
        ("message_stop", {}),
    ]
    return "".join(f"event: {event}\ndata: {json.dumps(dict(data, type=event))}\n\n"
                   for event, data in events).encode()


def stdio_messages_api(parameters, food, schedule_date):
    destination = batch_location(CLAUDE_BATCH_SLOT)
    batch = {**destination, "sets": BATCH_SETS, "idempotency_key": str(uuid4())}
    removal = {**destination, "set_number": ACCIDENTAL_SET_NUMBER, "idempotency_key": str(uuid4())}
    dated_draft = {"routine": FIXTURE_TIMED_ROUTINE, "schedule_date": schedule_date, "idempotency_key": str(uuid4())}
    supplemental_day = {"date": CLAUDE_SUPPLEMENTAL_DATE}
    supplemental = supplemental_update(CLAUDE_SUPPLEMENTAL_DATE)
    measurement_day = {"date": parameters["date"]}
    measurements = {
        **measurement_day, "weight_kg": CLAUDE_MEASUREMENTS["weightKg"], "waist_cm": CLAUDE_MEASUREMENTS["waistCm"],
        "idempotency_key": str(uuid4()),
    }
    calls = {
        None: (EQUIPMENT_CALL_ID, CLAUDE_EQUIPMENT_TOOL, {}),
        EQUIPMENT_CALL_ID: (CATALOG_CALL_ID, CLAUDE_CATALOG_TOOL, FIXTURE_CATALOG_SEARCH),
        CATALOG_CALL_ID: (ACTIVE_CATALOG_CALL_ID, CLAUDE_CATALOG_TOOL, FIXTURE_ACTIVE_CATALOG_SEARCH),
        ACTIVE_CATALOG_CALL_ID: (VARIATIONS_CALL_ID, CLAUDE_VARIATIONS_TOOL, FIXTURE_VARIATIONS),
        VARIATIONS_CALL_ID: (ADJUSTMENTS_CALL_ID, CLAUDE_ADJUSTMENTS_TOOL, {"date": parameters["date"]}),
        ADJUSTMENTS_CALL_ID: (SESSIONS_CALL_ID, CLAUDE_SESSIONS_TOOL, {"through": SESSIONS_THROUGH}),
        SESSIONS_CALL_ID: (DAY_CALL_ID, CLAUDE_DAY_TOOL, {"date": parameters["date"]}),
        DAY_CALL_ID: (HISTORY_CALL_ID, CLAUDE_HISTORY_TOOL, {
            "exercise_id": parameters["exercise_id"], "through": parameters["date"], "limit": 1, "side": "unlabelled",
        }),
        HISTORY_CALL_ID: (ROUTINES_CALL_ID, CLAUDE_ROUTINES_TOOL, {}),
        ROUTINES_CALL_ID: (PLANNED_CALL_ID, CLAUDE_PLANNED_TOOL, {"date": FIXTURE_PLANNED_DATE}),
        PLANNED_CALL_ID: (SCHEDULE_CALL_ID, CLAUDE_SCHEDULE_TOOL, {"date": parameters["date"], "days": 3}),
        SCHEDULE_CALL_ID: (TRAINING_WEEK_CALL_ID, CLAUDE_TRAINING_WEEK_TOOL, TRAINING_WEEK_QUERY),
        TRAINING_WEEK_CALL_ID: (CORRECTION_CALL_ID, CLAUDE_WRITE_TOOL, parameters),
        CORRECTION_CALL_ID: (FOOD_READ_CALL_ID, CLAUDE_FOOD_READ_TOOL, {"date": food["date"]}),
        FOOD_READ_CALL_ID: (FOOD_WRITE_CALL_ID, CLAUDE_FOOD_WRITE_TOOL, food),
        FOOD_WRITE_CALL_ID: (FOOD_REPLAY_CALL_ID, CLAUDE_FOOD_WRITE_TOOL, food),
        FOOD_REPLAY_CALL_ID: (FOOD_AFTER_CALL_ID, CLAUDE_FOOD_READ_TOOL, {"date": food["date"]}),
        FOOD_AFTER_CALL_ID: (PROGRESS_FIRST_CALL_ID, CLAUDE_PROGRESS_TOOL, PROGRESS_FIRST),
        PROGRESS_FIRST_CALL_ID: (PROGRESS_SECOND_CALL_ID, CLAUDE_PROGRESS_TOOL, PROGRESS_FIRST),
        PROGRESS_SECOND_CALL_ID: (PROGRESS_TIME_CALL_ID, CLAUDE_PROGRESS_TOOL, PROGRESS_TIME),
        PROGRESS_TIME_CALL_ID: (DURATION_CALL_ID, CLAUDE_DURATION_TOOL, DURATION_QUERY),
        DURATION_CALL_ID: (ACTIVE_WORKOUT_CALL_ID, CLAUDE_ACTIVE_WORKOUT_TOOL, {}),
        ACTIVE_WORKOUT_CALL_ID: (BATCH_LOOKUP_CALL_ID, CLAUDE_SET_LOOKUP_TOOL, destination),
        BATCH_LOOKUP_CALL_ID: (BATCH_WRITE_CALL_ID, CLAUDE_BATCH_TOOL, batch),
        BATCH_WRITE_CALL_ID: (BATCH_REPLAY_CALL_ID, CLAUDE_BATCH_TOOL, batch),
        BATCH_REPLAY_CALL_ID: (BATCH_AFTER_CALL_ID, CLAUDE_SET_LOOKUP_TOOL, destination),
        BATCH_AFTER_CALL_ID: (REMOVE_SET_CALL_ID, CLAUDE_REMOVE_SET_TOOL, removal),
        REMOVE_SET_CALL_ID: (REMOVE_SET_REPLAY_CALL_ID, CLAUDE_REMOVE_SET_TOOL, removal),
        REMOVE_SET_REPLAY_CALL_ID: (REMOVE_SET_AFTER_CALL_ID, CLAUDE_SET_LOOKUP_TOOL, destination),
        REMOVE_SET_AFTER_CALL_ID: (DATED_DRAFT_CALL_ID, CLAUDE_DRAFT_TOOL, dated_draft),
        DATED_DRAFT_CALL_ID: (SUPPLEMENTAL_READ_CALL_ID, CLAUDE_SUPPLEMENTAL_READ, supplemental_day),
        SUPPLEMENTAL_READ_CALL_ID: (SUPPLEMENTAL_WRITE_CALL_ID, CLAUDE_SUPPLEMENTAL_WRITE, supplemental),
        SUPPLEMENTAL_WRITE_CALL_ID: (SUPPLEMENTAL_REPLAY_CALL_ID, CLAUDE_SUPPLEMENTAL_WRITE, supplemental),
        SUPPLEMENTAL_REPLAY_CALL_ID: (SUPPLEMENTAL_AFTER_CALL_ID, CLAUDE_SUPPLEMENTAL_READ, supplemental_day),
        SUPPLEMENTAL_AFTER_CALL_ID: (MEASUREMENTS_READ_CALL_ID, CLAUDE_MEASUREMENTS_READ_TOOL, measurement_day),
        MEASUREMENTS_READ_CALL_ID: (MEASUREMENTS_WRITE_CALL_ID, CLAUDE_MEASUREMENTS_WRITE_TOOL, measurements),
        MEASUREMENTS_WRITE_CALL_ID: (MEASUREMENTS_REPLAY_CALL_ID, CLAUDE_MEASUREMENTS_WRITE_TOOL, measurements),
        MEASUREMENTS_REPLAY_CALL_ID: (MEASUREMENTS_AFTER_CALL_ID, CLAUDE_MEASUREMENTS_READ_TOOL, measurement_day),
    }

    def resolve_arguments(previous, tool, arguments, observed):
        if previous == PROGRESS_FIRST_CALL_ID:
            first_page = json.loads(observed[previous]["content"])
            return {**arguments, "offset": first_page["nextOffset"], "revision": first_page["revision"]}
        if tool == CLAUDE_BATCH_TOOL:
            lookup = json.loads(observed[BATCH_LOOKUP_CALL_ID]["content"])
            return {**arguments, "snapshot": lookup["snapshot"]}
        if tool == CLAUDE_REMOVE_SET_TOOL:
            lookup = json.loads(observed[BATCH_AFTER_CALL_ID]["content"])
            return {**arguments, "snapshot": lookup["snapshot"]}
        if tool == CLAUDE_DRAFT_TOOL:
            plan = json.loads(observed[ROUTINES_CALL_ID]["content"])
            return {**arguments, "base_revision": plan["revision"]}
        if tool == CLAUDE_SUPPLEMENTAL_WRITE:
            lookup = json.loads(observed[SUPPLEMENTAL_READ_CALL_ID]["content"])
            return {**arguments, "snapshot": lookup["snapshot"]}
        if tool == CLAUDE_MEASUREMENTS_WRITE_TOOL:
            lookup = json.loads(observed[MEASUREMENTS_READ_CALL_ID]["content"])
            return {**arguments, "expected": {field: lookup[field] for field in CLAUDE_MEASUREMENTS}}
        return arguments

    return local_messages_api(FIXTURE_PROMPT, calls, resolve_arguments)


@contextmanager
def local_messages_api(prompt, calls, resolve_arguments=None):
    """Exercise the real Claude client tool loop without invoking a model."""
    expected_calls = {call_id for call_id, _, _ in calls.values()}
    observed = {}

    class MessagesHandler(BaseHTTPRequestHandler):
        def log_message(self, _format, *_args):
            pass

        def do_POST(self):
            path = urlsplit(self.path).path
            if path not in ("/v1/messages", "/v1/messages/count_tokens"):
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 1_000_000:
                self.send_error(400)
                return
            request = json.loads(self.rfile.read(length))
            if path.endswith("/count_tokens"):
                body = b'{"input_tokens":100}'
                self.reply(body, "application/json")
                return
            user_messages = [message for message in request["messages"] if message["role"] == "user"]
            if prompt not in json.dumps(user_messages):
                self.send_error(400, "The release fixture prompt was absent.")
                return
            last_content = user_messages[-1]["content"]
            blocks = last_content if isinstance(last_content, list) else []
            tool_result = next((block for block in reversed(blocks) if block.get("type") == "tool_result"), None)
            previous = tool_result.get("tool_use_id") if tool_result else None
            if tool_result:
                if previous not in expected_calls or tool_result.get("is_error"):
                    self.send_error(400, "The release fixture tool result was invalid.")
                    return
                observed[previous] = tool_result
            if previous not in calls:
                reply = messages_events(request["model"], {"type": "text", "text": ""},
                                        {"type": "text_delta", "text": FIXTURE_REPLY}, "end_turn")
            else:
                call_id, tool, arguments = calls[previous]
                if resolve_arguments is not None:
                    arguments = resolve_arguments(previous, tool, arguments, observed)
                if not any(item.get("name") == tool for item in request.get("tools", [])):
                    self.send_error(400, "The Fitness Log tool was absent from the request.")
                    return
                reply = messages_events(request["model"], {"type": "tool_use", "id": call_id, "name": tool, "input": {}},
                                        {"type": "input_json_delta", "partial_json": json.dumps(arguments)}, "tool_use")
            self.reply(reply, "text/event-stream")

        def reply(self, body, content_type):
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), MessagesHandler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", observed
        finally:
            server.shutdown()
            thread.join(timeout=2)


@asynccontextmanager
async def client_process(command, directory, environment=None):
    process = await asyncio.create_subprocess_exec(
        *command,
        cwd=directory,
        env={"PATH": "/opt/named-clients/node_modules/.bin:/usr/local/bin:/usr/bin:/bin", **(environment or {})},
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        limit=2**20,
    )
    try:
        yield process
    finally:
        process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), 2)
        except TimeoutError:
            process.kill()
            await process.wait()


async def send(process, request):
    process.stdin.write(json.dumps(request).encode() + b"\n")
    await process.stdin.drain()


async def receive(process, matches):
    async with asyncio.timeout(25):
        while raw := await process.stdout.readline():
            message = json.loads(raw)
            if matches(message):
                return message
    raise RuntimeError("The client closed before returning the requested response.")


async def codex_request(process, request_id, method, params):
    await send(process, {"id": request_id, "method": method, "params": params})
    message = await receive(process, lambda item: item.get("id") == request_id)
    if "error" in message:
        raise RuntimeError(f"Codex rejected {method}: {message['error']}")
    return message["result"]


async def claude_request(process, request_id, subtype, **payload):
    await send(process, {"type": "control_request", "request_id": request_id,
                         "request": {"subtype": subtype, **payload}})
    message = await receive(process, lambda item: item.get("type") == "control_response"
                            and item.get("response", {}).get("request_id") == request_id)
    result = message["response"]
    if result["subtype"] != "success":
        raise RuntimeError(f"Claude Code rejected {subtype}: {result.get('error', result['subtype'])}")
    return result.get("response", {})


@asynccontextmanager
async def codex_app(directory, transport, environment, *, required_tools=None):
    command = ["codex", "app-server", "--listen", "stdio://"]
    root = f"mcp_servers.{SERVER_NAME}"
    settings = {
        **{f"{root}.{key}": value for key, value in transport.items()},
        f"{root}.required": True,
        "analytics.enabled": False,
    }
    for key, value in settings.items():
        command.extend(["-c", f"{key}={json.dumps(value)}"])
    async with client_process(command, directory, environment) as process:
        await codex_request(process, 1, "initialize", {
            "clientInfo": {"name": "fitness_log_release_check", "version": "1.0.0"},
            "capabilities": {"experimentalApi": True},
        })
        await send(process, {"method": "initialized"})
        thread = await codex_request(process, 2, "thread/start", {
            "cwd": str(directory), "ephemeral": True, "approvalPolicy": "never", "sandbox": "read-only",
        })
        thread_id = thread["thread"]["id"]
        status = await codex_request(process, 3, "mcpServerStatus/list", {
            "threadId": thread_id, "serverName": SERVER_NAME, "detail": "toolsAndAuthOnly",
        })
        server = next(item for item in status["data"] if item["name"] == SERVER_NAME)
        assert server["serverCapabilities"] is not None, "Codex did not initialize the adapter."
        discovered = set(server["tools"])
        if required_tools is None:
            assert discovered == EXPECTED_TOOLS, "Codex did not discover the exact stdio tool set."
        else:
            assert required_tools <= discovered, "Codex did not discover the required HTTP tools."

        async def call_tool(request_id, tool, arguments):
            call = {"threadId": thread_id, "server": SERVER_NAME, "tool": tool, "arguments": arguments}
            return await codex_request(process, request_id, "mcpServer/tool/call", call)

        yield call_tool


async def check_codex(directory, adapter, environment, parameters, schedule_date, app, clock):
    transport = {"command": adapter, "env_vars": list(environment)}
    async with codex_app(directory, transport, environment) as call_tool:
        recorded = await call_tool(4, "log_workout_set", parameters)
        replayed = await call_tool(5, "log_workout_set", parameters)
        assert not recorded.get("isError"), recorded
        assert recorded == replayed, "Codex returned a different receipt on replay."
        day = await call_tool(6, "get_workout_day", {"date": parameters["date"]})
        assert not day.get("isError"), day
        assert day["structuredContent"] == {
            "date": parameters["date"], "revision": app.store.read()["revision"],
            "slots": {recorded["structuredContent"]["weekday"]: [{"exerciseId": parameters["exercise_id"], "setCount": 1}]},
        }
        (weekday, [exercise]), = day["structuredContent"]["slots"].items()
        location = {"date": parameters["date"], "exercise_id": exercise["exerciseId"], "weekday": weekday}
        lookup = await call_tool(7, "get_workout_sets", location)
        assert not lookup.get("isError"), lookup
        assert lookup["structuredContent"]["sets"] == [recorded["structuredContent"]]
        correction = {**location, "set_number": 1, "snapshot": lookup["structuredContent"]["snapshot"],
                      "replacement": {"reps": 6, "resistance": "bodyweight"}, "idempotency_key": str(uuid4())}
        corrected = await call_tool(8, "replace_workout_set", correction)
        assert not corrected.get("isError"), corrected
        assert corrected == await call_tool(9, "replace_workout_set", correction)
        after = await call_tool(10, "get_workout_sets", location)
        assert not after.get("isError"), after
        assert after["structuredContent"]["sets"] == [corrected["structuredContent"]]
        equipment = await call_tool(11, "get_active_equipment", {})
        assert not equipment.get("isError"), equipment
        assert equipment["structuredContent"] == FIXTURE_EQUIPMENT
        catalog = await call_tool(41, "search_exercises", FIXTURE_CATALOG_SEARCH)
        assert not catalog.get("isError"), catalog
        assert_catalog_details(catalog["structuredContent"])
        available = await call_tool(46, "search_exercises", FIXTURE_ACTIVE_CATALOG_SEARCH)
        assert not available.get("isError"), available
        assert available["structuredContent"] == FIXTURE_FILTERED_CATALOG, available
        variations = await call_tool(36, "get_exercise_variations", FIXTURE_VARIATIONS)
        assert not variations.get("isError"), variations
        assert variations["structuredContent"]["exerciseId"] == FIXTURE_VARIATIONS["exercise_id"]
        assert [item["id"] for item in variations["structuredContent"]["easier"]] == ["oedb-1218", "oedb-1111"]
        journal = app.store.read()
        adjustments = await call_tool(12, "get_workout_adjustments", {"date": parameters["date"]})
        assert not adjustments.get("isError"), adjustments
        assert adjustments["structuredContent"] == {
            "date": parameters["date"], "revision": journal["revision"], "exerciseSwaps": FIXTURE_SWAPS,
        }
        records = journal["records"]
        workout = records[parameters["date"]]["workouts"]
        assert list(workout.values()) == [{parameters["exercise_id"]: [{"reps": 6, "resistance": "bodyweight"}]}]
        plan = await call_tool(13, "list_routines", {})
        assert not plan.get("isError"), plan
        assert plan["structuredContent"]["items"] == [FIXTURE_TIMED_ROUTINE]
        exercise, = FIXTURE_TIMED_ROUTINE["exercises"]
        target, = exercise["setTargets"]
        proposal = {**FIXTURE_TIMED_ROUTINE, "exercises": [
            {**exercise, "durationSeconds": 59, "setTargets": [{**target, "durationSeconds": 65}]},
        ]}
        receipt = await call_tool(14, "draft_routine", {
            "base_revision": plan["structuredContent"]["revision"], "routine": proposal, "idempotency_key": str(uuid4()),
        })
        assert not receipt.get("isError") and receipt["structuredContent"]["status"] == "pending", receipt
        assert app.agents.drafts.pending()["items"][0]["routine"] == proposal
        assert app.routines.read()["routines"] == [FIXTURE_TIMED_ROUTINE]
        history = await call_tool(15, "get_exercise_history", {
            "exercise_id": parameters["exercise_id"], "through": parameters["date"], "limit": 1,
        })
        assert not history.get("isError"), history
        assert history["structuredContent"] == {
            "exerciseId": parameters["exercise_id"], "through": parameters["date"],
            "sessions": [{"date": parameters["date"], "weekday": weekday, "sets": [corrected["structuredContent"]]}],
        }
        date = parameters["date"]
        food = await call_tool(16, "get_food_habits", {"date": date})
        assert not food.get("isError"), food
        assert food["structuredContent"] == {"date": date, "proteinMeals": 1}
        food_update = {"date": date, "idempotency_key": str(uuid4()),
                       "expected": {"produceMeals": None}, "produce_meals": 0}
        food_written = await call_tool(17, "log_food_habits", food_update)
        assert not food_written.get("isError"), food_written
        assert food_written["structuredContent"] == {"date": date, "produceMeals": 0}
        assert food_written == await call_tool(18, "log_food_habits", food_update)
        food_after = await call_tool(19, "get_food_habits", {"date": date})
        assert not food_after.get("isError"), food_after
        assert food_after["structuredContent"] == {"date": date, "proteinMeals": 1, "produceMeals": 0}
        records[date]["produceMeals"] = 0
        assert app.store.read() == {"revision": journal["revision"] + 1, "records": records}
        measurement_day = {"date": date}
        measurement_update = {
            **measurement_day, "waist_cm": 88.46, "expected": {"waistCm": None}, "idempotency_key": str(uuid4()),
        }
        measurement_before = await call_tool(37, "get_body_measurements", measurement_day)
        measurement_written = await call_tool(38, "log_body_measurements", measurement_update)
        measurement_replayed = await call_tool(39, "log_body_measurements", measurement_update)
        measurement_after = await call_tool(40, "get_body_measurements", measurement_day)
        measurement_replies = (measurement_before, measurement_written, measurement_replayed, measurement_after)
        assert all(not reply.get("isError") for reply in measurement_replies), measurement_replies
        assert_measurement_round_trip(*(reply["structuredContent"] for reply in measurement_replies), day=date,
                                      initial={"weightKg": FIXTURE_MANUAL_WEIGHT_KG}, changes={"waistCm": CODEX_WAIST_CM})
        records[date]["waist"] = CODEX_WAIST_CM
        assert app.store.read() == {"revision": journal["revision"] + 2, "records": records}
        progress_journal = app.store.read()
        first = await call_tool(20, "get_exercise_progress", PROGRESS_FIRST)
        assert not first.get("isError"), first
        first_page = first["structuredContent"]
        second = await call_tool(21, "get_exercise_progress", {
            **PROGRESS_FIRST, "offset": first_page["nextOffset"], "revision": first_page["revision"],
        })
        timed = await call_tool(22, "get_exercise_progress", PROGRESS_TIME)
        for response in (second, timed):
            assert not response.get("isError"), response
        assert_exercise_progress(first_page, second["structuredContent"], timed["structuredContent"], progress_journal["revision"])
        assert all("Private fixture setup" not in json.dumps(response) for response in (first, second, timed))
        duration = await call_tool(45, "get_workout_duration", DURATION_QUERY)
        assert not duration.get("isError"), duration
        assert_workout_duration(duration["structuredContent"], duration)
        active = await call_tool(48, "get_active_workout", {})
        assert not active.get("isError"), active
        assert_active_workout(active["structuredContent"], clock)
        sessions = await call_tool(23, "list_workout_sessions", {"from_date": SESSIONS_FROM, "through": SESSIONS_THROUGH})
        assert not sessions.get("isError"), sessions
        assert_session_discovery(sessions["structuredContent"], progress_journal["revision"])
        planned = await call_tool(24, "get_planned_workout", {"date": FIXTURE_PLANNED_DATE})
        assert not planned.get("isError"), planned
        assert_planned_workout(planned["structuredContent"], plan["structuredContent"]["revision"],
                               progress_journal["revision"])
        work_schedule = await call_tool(47, "get_workout_schedule", {"date": parameters["date"], "days": 3})
        assert not work_schedule.get("isError"), work_schedule
        assert_workout_schedule(work_schedule["structuredContent"], parameters["date"],
                                plan["structuredContent"]["revision"], progress_journal["revision"])
        training_week = await call_tool(49, "get_training_week", TRAINING_WEEK_QUERY)
        assert not training_week.get("isError"), training_week
        assert_training_week(training_week["structuredContent"], parameters["date"],
                             plan["structuredContent"]["revision"], progress_journal["revision"])
        assert app.store.read() == progress_journal
        destination = batch_location(CODEX_BATCH_SLOT)
        batch_before = await call_tool(25, "get_workout_sets", destination)
        assert not batch_before.get("isError"), batch_before
        batch = {**destination, "snapshot": batch_before["structuredContent"]["snapshot"],
                 "sets": BATCH_SETS, "idempotency_key": str(uuid4())}
        batch_receipt = await call_tool(26, "log_workout_sets", batch)
        assert not batch_receipt.get("isError"), batch_receipt
        batch_records = progress_journal["records"]
        batch_records[BATCH_DATE]["workouts"][CODEX_BATCH_SLOT][BATCH_EXERCISE].extend(BATCH_SETS)
        after_batch = {"revision": progress_journal["revision"] + 1, "records": batch_records}
        assert app.store.read() == after_batch
        batch_replay = await call_tool(27, "log_workout_sets", batch)
        batch_after = await call_tool(28, "get_workout_sets", destination)
        batch_responses = (batch_before, batch_receipt, batch_replay, batch_after)
        for response in batch_responses:
            assert not response.get("isError"), response
        assert_set_batch(*(response["structuredContent"] for response in batch_responses), weekday=CODEX_BATCH_SLOT)
        assert app.store.read() == after_batch
        removal = {**destination, "set_number": ACCIDENTAL_SET_NUMBER,
                   "snapshot": batch_after["structuredContent"]["snapshot"], "idempotency_key": str(uuid4())}
        removed = await call_tool(42, "remove_workout_set", removal)
        removal_replay = await call_tool(43, "remove_workout_set", removal)
        removal_after = await call_tool(44, "get_workout_sets", destination)
        removal_responses = (batch_after, removed, removal_replay, removal_after)
        assert all(not response.get("isError") for response in removal_responses), removal_responses
        assert_set_removal(*(response["structuredContent"] for response in removal_responses), weekday=CODEX_BATCH_SLOT)
        del batch_records[BATCH_DATE]["workouts"][CODEX_BATCH_SLOT][BATCH_EXERCISE][ACCIDENTAL_SET_NUMBER - 1]
        after_removal = {"revision": after_batch["revision"] + 1, "records": batch_records}
        assert app.store.read() == after_removal
        # Refresh the correction snapshot for Claude after changing the shared journal.
        latest_sets = await call_tool(29, "get_workout_sets", location)
        assert not latest_sets.get("isError"), latest_sets
        assert latest_sets["structuredContent"]["sets"] == [corrected["structuredContent"]]
        dated_arguments = {"base_revision": plan["structuredContent"]["revision"], "routine": FIXTURE_TIMED_ROUTINE,
                           "schedule_date": schedule_date, "idempotency_key": str(uuid4())}
        dated_draft = await call_tool(30, "draft_routine", dated_arguments)
        assert not dated_draft.get("isError"), dated_draft
        dated_receipt = dated_draft["structuredContent"]
        assert_pending_receipt(dated_receipt, dated_arguments["base_revision"])
        assert dated_draft == await call_tool(31, "draft_routine", dated_arguments)
        live_plan = app.routines.read()
        supplemental_day = {"date": CODEX_SUPPLEMENTAL_DATE}
        before = await call_tool(32, "get_supplemental_workout", supplemental_day)
        assert not before.get("isError"), before
        supplemental = {**supplemental_update(CODEX_SUPPLEMENTAL_DATE),
                        "snapshot": before["structuredContent"]["snapshot"]}
        receipt = await call_tool(33, "log_supplemental_completion", supplemental)
        replay = await call_tool(34, "log_supplemental_completion", supplemental)
        after = await call_tool(35, "get_supplemental_workout", supplemental_day)
        replies = (before, receipt, replay, after)
        assert all(not reply.get("isError") for reply in replies), replies
        assert_supplemental_round_trip(*(reply["structuredContent"] for reply in replies), day=CODEX_SUPPLEMENTAL_DATE, app=app)
        assert app.store.read() == after_removal
        assert app.routines.read() == live_plan
    print(f"Codex discovered {len(EXPECTED_TOOLS)} tools, read recorded and planned sessions and the historical training week, "
          "verified private paged strength and timed progress and whole-workout duration, corrected a set, "
          "proposed per-set hold targets and a future date, logged zero produce meals, "
          "and saved and replayed a manual waist measurement, a set batch, an exact set removal, and a supplemental checklist.")
    return {**correction, "snapshot": latest_sets["structuredContent"]["snapshot"]}, dated_receipt


@asynccontextmanager
async def claude_app(directory, transport, provider, allowed_tools, environment=None, *, required_tools=None):
    config = json.dumps({"mcpServers": {SERVER_NAME: transport}})
    command = [
        "claude-native", "--bare", "--output-format", "stream-json", "--verbose", "--system-prompt", "",
        "--input-format", "stream-json", "--mcp-config", config, "--strict-mcp-config",
        "--setting-sources", "", "--no-session-persistence", "--tools", "", "--allowed-tools",
        *allowed_tools,
        "--permission-mode", "dontAsk", "--model", "claude-sonnet-4-6",
    ]
    async with client_process(command, directory, {
        "CLAUDE_CODE_ENTRYPOINT": "sdk-py", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "ANTHROPIC_BASE_URL": provider, "ANTHROPIC_API_KEY": "local-fixture-key", **(environment or {}),
    }) as process:
        await claude_request(process, "init", "initialize", hooks=None)
        async with asyncio.timeout(15):
            attempt = 0
            while True:
                status = await claude_request(process, f"status-{attempt}", "mcp_status")
                server = next((item for item in status["mcpServers"] if item["name"] == SERVER_NAME), None)
                if server and server["status"] == "connected":
                    break
                assert not server or server["status"] == "pending", server
                attempt += 1
                await asyncio.sleep(0.1)
        discovered = {tool["name"] for tool in server["tools"]}
        if required_tools is None:
            assert discovered == EXPECTED_TOOLS, "Claude Code did not discover the exact stdio tool set."
        else:
            assert required_tools <= discovered, "Claude Code did not discover the required HTTP tools."
        yield process


async def claude_prompt(process, prompt):
    await send(process, {
        "type": "user", "message": {"role": "user", "content": prompt},
        "parent_tool_use_id": None, "session_id": "default",
    })
    response = await receive(process, lambda item: item.get("type") == "result")
    assert not response.get("is_error") and response.get("result") == FIXTURE_REPLY, response


async def check_claude(directory, adapter, environment, parameters, schedule_date, app, clock):
    transport = {"type": "stdio", "command": adapter, "env": environment}
    allowed_tools = (
        CLAUDE_EQUIPMENT_TOOL, CLAUDE_CATALOG_TOOL, CLAUDE_VARIATIONS_TOOL, CLAUDE_ADJUSTMENTS_TOOL, CLAUDE_SESSIONS_TOOL,
        CLAUDE_DAY_TOOL, CLAUDE_HISTORY_TOOL,
        CLAUDE_ROUTINES_TOOL, CLAUDE_PLANNED_TOOL, CLAUDE_SCHEDULE_TOOL, CLAUDE_TRAINING_WEEK_TOOL,
        CLAUDE_WRITE_TOOL, CLAUDE_FOOD_READ_TOOL, CLAUDE_FOOD_WRITE_TOOL,
        CLAUDE_MEASUREMENTS_READ_TOOL, CLAUDE_MEASUREMENTS_WRITE_TOOL,
        CLAUDE_PROGRESS_TOOL, CLAUDE_DURATION_TOOL, CLAUDE_ACTIVE_WORKOUT_TOOL, CLAUDE_SET_LOOKUP_TOOL, CLAUDE_BATCH_TOOL, CLAUDE_REMOVE_SET_TOOL,
        CLAUDE_DRAFT_TOOL,
        CLAUDE_SUPPLEMENTAL_READ, CLAUDE_SUPPLEMENTAL_WRITE,
    )
    journal = app.store.read()
    live_plan = app.routines.read()
    revision = journal["revision"]
    date = parameters["date"]
    food = {"date": date, "idempotency_key": str(uuid4()), "expected": {"proteinMeals": 1}, "protein_meals": 0}
    with stdio_messages_api(parameters, food, schedule_date) as (origin, observed):
        async with claude_app(directory, transport, origin, allowed_tools) as process:
            await claude_prompt(process, FIXTURE_PROMPT)
            assert set(observed) == {
                EQUIPMENT_CALL_ID, CATALOG_CALL_ID, ACTIVE_CATALOG_CALL_ID, VARIATIONS_CALL_ID, ADJUSTMENTS_CALL_ID, SESSIONS_CALL_ID,
                DAY_CALL_ID, HISTORY_CALL_ID, ROUTINES_CALL_ID,
                PLANNED_CALL_ID, SCHEDULE_CALL_ID, TRAINING_WEEK_CALL_ID, CORRECTION_CALL_ID,
                FOOD_READ_CALL_ID, FOOD_WRITE_CALL_ID, FOOD_REPLAY_CALL_ID, FOOD_AFTER_CALL_ID,
                PROGRESS_FIRST_CALL_ID, PROGRESS_SECOND_CALL_ID, PROGRESS_TIME_CALL_ID, DURATION_CALL_ID, ACTIVE_WORKOUT_CALL_ID,
                BATCH_LOOKUP_CALL_ID, BATCH_WRITE_CALL_ID, BATCH_REPLAY_CALL_ID, BATCH_AFTER_CALL_ID,
                REMOVE_SET_CALL_ID, REMOVE_SET_REPLAY_CALL_ID, REMOVE_SET_AFTER_CALL_ID,
                DATED_DRAFT_CALL_ID,
                SUPPLEMENTAL_READ_CALL_ID, SUPPLEMENTAL_WRITE_CALL_ID, SUPPLEMENTAL_REPLAY_CALL_ID, SUPPLEMENTAL_AFTER_CALL_ID,
                MEASUREMENTS_READ_CALL_ID, MEASUREMENTS_WRITE_CALL_ID, MEASUREMENTS_REPLAY_CALL_ID, MEASUREMENTS_AFTER_CALL_ID,
            }, observed.keys()
            assert json.loads(observed[EQUIPMENT_CALL_ID]["content"]) == FIXTURE_EQUIPMENT
            assert_catalog_details(json.loads(observed[CATALOG_CALL_ID]["content"]))
            assert json.loads(observed[ACTIVE_CATALOG_CALL_ID]["content"]) == FIXTURE_FILTERED_CATALOG
            variations = json.loads(observed[VARIATIONS_CALL_ID]["content"])
            assert variations["exerciseId"] == FIXTURE_VARIATIONS["exercise_id"]
            assert [item["id"] for item in variations["easier"]] == ["oedb-1218", "oedb-1111"]
            assert json.loads(observed[ADJUSTMENTS_CALL_ID]["content"]) == {
                "date": parameters["date"], "revision": revision, "exerciseSwaps": FIXTURE_SWAPS,
            }
            assert_session_discovery(json.loads(observed[SESSIONS_CALL_ID]["content"]), revision)
            assert json.loads(observed[DAY_CALL_ID]["content"]) == {
                "date": parameters["date"], "revision": revision,
                "slots": {parameters["weekday"]: [{"exerciseId": parameters["exercise_id"], "setCount": 1}]},
            }
            assert json.loads(observed[HISTORY_CALL_ID]["content"]) == {
                "exerciseId": parameters["exercise_id"], "through": parameters["date"],
                "sessions": [{"date": parameters["date"], "weekday": parameters["weekday"], "sets": [{
                    "date": parameters["date"], "weekday": parameters["weekday"], "exerciseId": parameters["exercise_id"],
                    "setNumber": 1, "reps": 6, "resistance": "bodyweight",
                }]}],
            }
            plan = json.loads(observed[ROUTINES_CALL_ID]["content"])
            assert plan["items"] == [FIXTURE_TIMED_ROUTINE]
            assert_planned_workout(json.loads(observed[PLANNED_CALL_ID]["content"]), plan["revision"], revision)
            assert_workout_schedule(json.loads(observed[SCHEDULE_CALL_ID]["content"]), date,
                                    plan["revision"], revision, approved=True)
            assert_training_week(json.loads(observed[TRAINING_WEEK_CALL_ID]["content"]), date, plan["revision"], revision)
            assert json.loads(observed[FOOD_READ_CALL_ID]["content"]) == {"date": date, "proteinMeals": 1, "produceMeals": 0}
            assert json.loads(observed[FOOD_WRITE_CALL_ID]["content"]) == {"date": date, "proteinMeals": 0}
            assert observed[FOOD_REPLAY_CALL_ID]["content"] == observed[FOOD_WRITE_CALL_ID]["content"]
            assert json.loads(observed[FOOD_AFTER_CALL_ID]["content"]) == {"date": date, "proteinMeals": 0, "produceMeals": 0}
            assert_exercise_progress(
                json.loads(observed[PROGRESS_FIRST_CALL_ID]["content"]),
                json.loads(observed[PROGRESS_SECOND_CALL_ID]["content"]),
                json.loads(observed[PROGRESS_TIME_CALL_ID]["content"]), revision + 2,
            )
            duration = observed[DURATION_CALL_ID]
            assert_workout_duration(json.loads(duration["content"]), duration)
            assert_active_workout(json.loads(observed[ACTIVE_WORKOUT_CALL_ID]["content"]), clock)
            batch_results = (BATCH_LOOKUP_CALL_ID, BATCH_WRITE_CALL_ID, BATCH_REPLAY_CALL_ID, BATCH_AFTER_CALL_ID)
            assert_set_batch(*(json.loads(observed[call_id]["content"]) for call_id in batch_results), weekday=CLAUDE_BATCH_SLOT)
            removal_results = (BATCH_AFTER_CALL_ID, REMOVE_SET_CALL_ID, REMOVE_SET_REPLAY_CALL_ID, REMOVE_SET_AFTER_CALL_ID)
            assert_set_removal(*(json.loads(observed[call_id]["content"]) for call_id in removal_results), weekday=CLAUDE_BATCH_SLOT)
            dated_receipt = json.loads(observed[DATED_DRAFT_CALL_ID]["content"])
            assert_pending_receipt(dated_receipt, plan["revision"])
            supplemental_results = (SUPPLEMENTAL_READ_CALL_ID, SUPPLEMENTAL_WRITE_CALL_ID,
                                    SUPPLEMENTAL_REPLAY_CALL_ID, SUPPLEMENTAL_AFTER_CALL_ID)
            assert_supplemental_round_trip(*(json.loads(observed[call_id]["content"]) for call_id in supplemental_results),
                                          day=CLAUDE_SUPPLEMENTAL_DATE, app=app)
            measurement_results = (MEASUREMENTS_READ_CALL_ID, MEASUREMENTS_WRITE_CALL_ID,
                                   MEASUREMENTS_REPLAY_CALL_ID, MEASUREMENTS_AFTER_CALL_ID)
            assert_measurement_round_trip(*(json.loads(observed[call_id]["content"]) for call_id in measurement_results),
                                          day=date, initial={"weightKg": FIXTURE_MANUAL_WEIGHT_KG, "waistCm": CODEX_WAIST_CM},
                                          changes=CLAUDE_MEASUREMENTS)
        records = journal["records"]
        records[date]["workouts"][parameters["weekday"]][parameters["exercise_id"]][0]["reps"] = 7
        records[date]["proteinMeals"] = 0
        records[date].update(weight=CLAUDE_MEASUREMENTS["weightKg"], waist=CLAUDE_MEASUREMENTS["waistCm"])
        records[BATCH_DATE]["workouts"][CLAUDE_BATCH_SLOT][BATCH_EXERCISE].append(BATCH_SETS[1])
        assert app.store.read() == {"revision": revision + 5, "records": records}
        assert app.routines.read() == live_plan
    print(f"Claude Code discovered {len(EXPECTED_TOOLS)} tools, read recorded and planned sessions and the historical training week, "
          "verified private paged strength and timed progress and whole-workout duration, corrected a set, "
          "proposed a future date with per-set hold targets, logged zero protein meals, and saved and "
          "replayed an atomic weight and waist correction, a set batch, an exact set removal, and a supplemental checklist.")
    return dated_receipt


def bridge_rejects_anonymous_requests(endpoint):
    try:
        with urlopen(endpoint, timeout=1) as response:
            raise AssertionError(f"Unauthenticated MCP HTTP request unexpectedly returned {response.status}.")
    except HTTPError as error:
        with error:
            assert error.code == 401, error.code
            return True
    except (URLError, TimeoutError):
        return False


@asynccontextmanager
async def mcp_http_bridge(directory, adapter, backend_origin):
    with socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    endpoint = origin + "/mcp"
    environment = {"FITNESSLOG_BASE_URL": backend_origin, "FITNESSLOG_MCP_HTTP_PORT": str(port),
                   "FITNESSLOG_MCP_HTTP_ORIGIN": origin}
    executable = str(Path(adapter).with_name("fitness-log-mcp-http"))
    async with client_process([executable], directory, environment) as process:
        try:
            async with asyncio.timeout(15):
                while not await asyncio.to_thread(bridge_rejects_anonymous_requests, endpoint):
                    assert process.returncode is None, "The MCP HTTP bridge exited before it bound its loopback port."
                    await asyncio.sleep(0.1)
            yield endpoint
        finally:
            if process.returncode is None:
                process.terminate()


def assert_http_round_trip(before, receipt, after, journal, parameters, weekday, app):
    date, exercise = parameters["date"], parameters["exercise_id"]
    work_set = {"reps": parameters["reps"], "resistance": parameters["resistance"]}
    revision = journal["revision"]
    assert before == {"date": date, "revision": revision, "slots": {}}, before
    assert receipt == {"date": date, "weekday": weekday, "exerciseId": exercise, "setNumber": 1, **work_set}, receipt
    assert after == {"date": date, "revision": revision + 1,
                     "slots": {weekday: [{"exerciseId": exercise, "setCount": 1}]}}, after
    added = clean_records({date: {"workouts": {weekday: {exercise: [work_set]}}}}, portable=True)
    records = {**journal["records"], **added}
    assert app.store.read() == {"revision": revision + 1, "records": records}


async def check_http_clients(directory, adapter, origin, app, owner):
    required = {"get_workout_day", "log_workout_set"}
    original_plan = app.routines.read()
    credentials = {}
    for label in ("Codex", "Claude Code"):
        token = issue_owner_credential(owner, origin, f"Named HTTP fixture for {label}", ("workouts:read", "workouts:write"))
        credentials[label] = {HTTP_TOKEN_ENV: token}

    async with mcp_http_bridge(directory, adapter, origin) as endpoint:
        location = {"date": "2024-01-06"}
        parameters = {**location, "exercise_id": "floor-push-up", "reps": 9,
                      "resistance": "bodyweight", "idempotency_key": str(uuid4())}
        journal = app.store.read()
        transport = {"url": endpoint, "bearer_token_env_var": HTTP_TOKEN_ENV}
        async with codex_app(directory, transport, credentials["Codex"], required_tools=required) as call_tool:
            before = await call_tool(4, "get_workout_day", location)
            receipt = await call_tool(5, "log_workout_set", parameters)
            after = await call_tool(6, "get_workout_day", location)
            results = (before, receipt, after)
            assert all(not result.get("isError") for result in results), results
            assert_http_round_trip(*(result["structuredContent"] for result in results), journal, parameters, "saturday", app)
        print("Codex used bearer-token MCP HTTP to read its fixture date and log and verify one set.")

        location = {"date": "2024-01-07"}
        parameters = {**location, "exercise_id": "floor-push-up", "reps": 10,
                      "resistance": "bodyweight", "idempotency_key": str(uuid4())}
        journal = app.store.read()
        transport = {"type": "http", "url": endpoint, "headers": {"Authorization": f"Bearer ${{{HTTP_TOKEN_ENV}}}"}}
        calls = {
            None: (HTTP_READ_CALL_ID, CLAUDE_DAY_TOOL, location),
            HTTP_READ_CALL_ID: (HTTP_WRITE_CALL_ID, CLAUDE_LOG_SET_TOOL, parameters),
            HTTP_WRITE_CALL_ID: (HTTP_AFTER_CALL_ID, CLAUDE_DAY_TOOL, location),
        }
        with local_messages_api(HTTP_FIXTURE_PROMPT, calls) as (provider, observed):
            async with claude_app(directory, transport, provider, (CLAUDE_DAY_TOOL, CLAUDE_LOG_SET_TOOL),
                                  credentials["Claude Code"], required_tools=required) as process:
                await claude_prompt(process, HTTP_FIXTURE_PROMPT)
                result_ids = (HTTP_READ_CALL_ID, HTTP_WRITE_CALL_ID, HTTP_AFTER_CALL_ID)
                assert set(observed) == set(result_ids), observed.keys()
                results = [json.loads(observed[call_id]["content"]) for call_id in result_ids]
                assert_http_round_trip(*results, journal, parameters, "sunday", app)
        print("Claude Code used bearer-token MCP HTTP to read its fixture date and log and verify one set.")

    assert app.routines.read() == original_plan


async def check_shared_timer(directory, adapter, origin, app, *, owner=None):
    owner = login_owner(origin) if owner is None else owner
    token = issue_owner_credential(owner, origin, "Named client shared timer", ("workout-timer:write",))
    token_file = directory / "timer-token"
    with os.fdopen(os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="ascii") as output:
        output.write(token + "\n")
    environment = {"FITNESSLOG_BASE_URL": origin, "FITNESSLOG_TOKEN_FILE": str(token_file)}

    day, slot = "2024-02-01", "thursday"
    started_at = int(datetime(2024, 2, 1, 12, tzinfo=app.zone).timestamp())
    now = started_at
    journal = app.store.read()
    if not journal["records"]:
        journal = app.store.write({day: {"notes": "Owner-only timer fixture note"}}, journal["revision"])
    original_plan = app.routines.read()
    start_key, resume_key, finish_key = (uuid4() for _ in range(3))
    timer = {"id": start_key.hex, "date": day, "slot": slot, "revision": 1, "status": "running", "elapsedSeconds": 0}

    with patch("active_workout.time", new=lambda: now):
        async with codex_app(directory, {"command": adapter, "env_vars": list(environment)}, environment) as call_tool:
            idle = await call_tool(4, "get_workout_timer", {})
            assert not idle.get("isError"), idle
            assert idle["structuredContent"] == {"serverNow": started_at, "today": day, "active": None}
            denied = await call_tool(5, "get_workout_day", {"date": day})
            assert denied.get("isError") and "permissions" in json.dumps(denied["content"]), denied
            started = await call_tool(6, "change_workout_timer", {
                "change": {"action": "start", "date": day, "slot": slot}, "idempotency_key": str(start_key),
            })
            assert not started.get("isError"), started
            assert started["structuredContent"] == {"action": "start", "serverNow": started_at, "timer": timer}

        now = started_at + 12
        paused = update_timer_as_owner(owner, origin, action="pause", id=timer["id"], revision=1)
        paused_timer = {**timer, "revision": 2, "status": "paused", "elapsedSeconds": 12}
        assert all(paused[key] == value for key, value in paused_timer.items()), paused

        read_tool = f"mcp__{SERVER_NAME}__get_workout_timer"
        write_tool = f"mcp__{SERVER_NAME}__change_workout_timer"
        read_id, resume_id, finish_id, replay_id = (f"toolu_timer_{step}" for step in ("read", "resume", "finish", "replay"))
        resume = {"change": {"action": "resume", "id": timer["id"], "revision": 2}, "idempotency_key": str(resume_key)}
        finish = {"change": {"action": "finish", "id": timer["id"], "revision": 3}, "idempotency_key": str(finish_key)}
        calls = {None: (read_id, read_tool, {}), read_id: (resume_id, write_tool, resume),
                 resume_id: (finish_id, write_tool, finish), finish_id: (replay_id, write_tool, finish)}

        def advance_timer(previous, _tool, arguments, _observed):
            nonlocal now
            if previous == resume_id:
                now = started_at + 19
            elif previous == finish_id:
                now = started_at + 22
            return arguments

        prompt = "Read the paused fixture timer, resume it, finish it and retry the finish with the same UUID."
        async with mcp_http_bridge(directory, adapter, origin) as endpoint:
            transport = {"type": "http", "url": endpoint,
                         "headers": {"Authorization": f"Bearer ${{{HTTP_TOKEN_ENV}}}"}}
            with local_messages_api(prompt, calls, advance_timer) as (provider, observed):
                async with claude_app(directory, transport, provider, (read_tool, write_tool), {HTTP_TOKEN_ENV: token},
                                      required_tools={"get_workout_timer", "change_workout_timer"}) as process:
                    await claude_prompt(process, prompt)
        assert set(observed) == {read_id, resume_id, finish_id, replay_id}
        read, resumed, finished, replayed = (json.loads(observed[call_id]["content"])
                                             for call_id in (read_id, resume_id, finish_id, replay_id))
        assert read == {"serverNow": started_at + 12, "today": day, "active": paused_timer}, read
        assert resumed == {"action": "resume", "serverNow": started_at + 12,
                           "timer": {**paused_timer, "revision": 3, "status": "running"}}, resumed
        completed = {**timer, "revision": 4, "status": "finished", "elapsedSeconds": 19}
        assert finished == {"action": "finish", "serverNow": started_at + 19, "timer": completed}, finished
        assert replayed == finished, "Claude Code did not receive the frozen timer receipt on replay."

        query = urlencode({"date": day, "slot": slot})
        with owner.open(f"{origin}/api/active-workout?{query}", timeout=6) as response:
            clock = json.load(response)
        assert clock["active"] is None and clock["serverNow"] == started_at + 22, clock
        assert all(clock["completed"][key] == value for key, value in completed.items()), clock

    with closing(app.store.connect()) as connection:
        receipts = connection.execute("""
            SELECT request_key FROM agent_write_receipts WHERE operation = 'change_workout_timer'
        """).fetchall()
    assert {key for key, in receipts} == {str(start_key), str(resume_key), str(finish_key)}, receipts
    assert app.store.read() == journal and app.routines.read() == original_plan
    print("Codex stdio and Claude Code HTTP controlled one owner-visible timer with a timer-only credential. "
          "The finish replay kept the original receipt, journal, and plan.")


async def run_checks(directory, adapter, origin, app):
    today = datetime.now(UTC).date()
    codex_date = (today + timedelta(days=2)).isoformat()
    claude_date = (today + timedelta(days=3)).isoformat()
    original_plan = app.routines.write({
        "revision": 0, "routines": [FIXTURE_TIMED_ROUTINE], "schedule": {}, "customExercises": [],
        "dateOverrides": {FIXTURE_PLANNED_DATE: FIXTURE_TIMED_ROUTINE["id"], codex_date: None},
    })
    # Keep both dated checklists independent of the current day and the measured workout fixtures.
    with patch.object(app.supplementals, "today", return_value=date.fromisoformat(CODEX_SUPPLEMENTAL_DATE)):
        app.supplementals.write_schedule({"revision": 0, "routineId": FIXTURE_TIMED_ROUTINE["id"],
                                         "weekdays": ["monday", "tuesday"]})
    app.equipment_profiles.write({
        "revision": 0, "activeId": "fixture-active",
        "profiles": [
            {"id": "fixture-active", "name": "Private fixture profile", **FIXTURE_EQUIPMENT},
            {"id": "fixture-inactive", "name": "Second fixture profile", "equipment": ["barbell"]},
        ],
    })
    owner = login_owner(origin)
    token = issue_owner_credential(owner, origin, "Named client smoke", (
        "catalog:read", "equipment:read", "routines:read", "routines:draft", "workouts:write", "workouts:read", "workouts:delete",
        "food:read", "food:write", "supplemental:read", "supplemental:write", "measurements:read", "measurements:write",
    ))
    token_file = directory / "fixture-token"
    with os.fdopen(os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="ascii") as output:
        output.write(token + "\n")
    environment = {"FITNESSLOG_BASE_URL": origin, "FITNESSLOG_TOKEN_FILE": str(token_file)}
    parameters = {
        "date": today.isoformat(),
        "exercise_id": "floor-push-up",
        "idempotency_key": str(uuid4()),
        "reps": 5,
        "resistance": "bodyweight",
    }
    records = progress_fixture()
    records[BATCH_DATE] = {"workouts": {
        weekday: {BATCH_EXERCISE: [{**BATCH_EXISTING_SET, "setup": "Private fixture band setup"}]}
        for weekday in (CODEX_BATCH_SLOT, CLAUDE_BATCH_SLOT)
    }}
    records[parameters["date"]] = {
        "exerciseSwaps": FIXTURE_SWAPS, "notes": "Owner-only fixture note", "steps": 4100, "proteinMeals": 1,
        "weight": FIXTURE_MANUAL_WEIGHT_KG, "health": {"weightKg": 82.4, "waistCm": 89.4},
    }
    app.store.write(clean_records(records, portable=True), 0)
    seed_workout_duration(app)
    started = update_timer_as_owner(owner, origin, action="start", id=uuid4().hex, date=today.isoformat(), slot="friday")
    current, codex_receipt = await check_codex(directory, adapter, environment, parameters, codex_date, app, started)
    after_codex = apply_schedule_as_owner(owner, origin, codex_receipt, original_plan, codex_date, "override", app)
    paused = update_timer_as_owner(owner, origin, action="pause", id=started["id"], revision=started["revision"])
    claude_receipt = await check_claude(directory, adapter, environment, {
        **current, "idempotency_key": str(uuid4()), "replacement": {"reps": 7, "resistance": "bodyweight"},
    }, claude_date, app, paused)
    assert update_timer_as_owner(owner, origin, action="finish", id=paused["id"], revision=paused["revision"]) is None
    print("Codex read the running workout and Claude Code read its paused context through scoped MCP.")
    apply_schedule_as_owner(owner, origin, claude_receipt, after_codex, claude_date, "weekly", app)
    print("The signed-in owner approved both dated proposals, preserving their per-set targets and the journal.")
    with owner.open(origin + "/api/log", timeout=6) as response:
        slots = json.load(response)["records"][BATCH_DATE]["workouts"]
    for weekday in (CODEX_BATCH_SLOT, CLAUDE_BATCH_SLOT):
        assert slots[weekday][BATCH_EXERCISE] == [
            {**BATCH_EXISTING_SET, "setup": "Private fixture band setup"}, BATCH_SETS[1],
        ], slots[weekday]
    print("The owner journal kept the two surviving sets and private setup in each client's workout slot.")
    await check_http_clients(directory, adapter, origin, app, owner)
    await check_shared_timer(directory, adapter, origin, app, owner=owner)


def main(check=run_checks, *, timezone="UTC"):
    interfaces = Path("/sys/class/net")
    if not Path("/.dockerenv").is_file() or not interfaces.is_dir():
        raise SystemExit("Use the disposable Docker verification image with --network=none.")
    active_interfaces = {flags.parent.name for flags in interfaces.glob("*/flags")
                         if int(flags.read_text(), 16) & 1}  # Linux IFF_UP
    if active_interfaces != {"lo"}:
        raise SystemExit("Use the disposable Docker verification image with --network=none.")

    adapter = str(Path(sys.executable).absolute().with_name("fitness-log-mcp"))
    with tempfile.TemporaryDirectory() as temporary:
        directory = Path(temporary)
        password_file = directory / "fixture-password"
        password_file.touch(mode=0o600)
        password_file.write_text(FIXTURE_PASSWORD, encoding="utf-8")
        app = PortableApp({"FITNESSLOG_DB": str(directory / "fixture.sqlite3"),
                           "FITNESSLOG_PASSWORD_FILE": str(password_file), "FITNESSLOG_TIMEZONE": timezone})
        with make_server("127.0.0.1", 0, app, handler_class=SilentHandler) as server:
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
            thread.start()
            try:
                asyncio.run(check(directory, adapter, f"http://127.0.0.1:{server.server_port}", app))
            finally:
                server.shutdown()
                thread.join(timeout=2)


if __name__ == "__main__":
    main()
