"""Exercise the shipped adapter over actual MCP stdio and an isolated HTTP fixture."""

import asyncio
from contextlib import contextmanager
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from math import floor
import os
from pathlib import Path
import sys
import tempfile
from threading import Thread
import unittest
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

from mcp import Client, StdioServerParameters

from fitness_log_mcp.transport import ApiClient, ApiError, ConfigurationError, Origin, Route, read_token

TOKEN = "fl_" + "A" * 43
PRIVATE_FIELD = "fixture-only private data"
EXERCISE = {"id": "test-pull-up", "name": "Pull-up", "equipmentGroup": "minimal_equipment", "difficulty": "intermediate"}
EXERCISE_DETAILS = {"equipment": ["bodyweight", "pullup_bar"], "trackingType": "bodyweight_reps", "loadMode": "bodyweight"}
FORM_GUIDANCE = {"writtenGuide": True, "detailed3D": True}
FORM_GUIDE = {
    "setup": "Grip the bar with both hands.", "movement": "Pull up and lower with control.",
    "check": "Keep your body steady.", "publisher": "Fixture Exercise Library",
    "url": "https://example.com/guide#pull-up",
}
GUIDED_EXERCISE = {**EXERCISE, "details": EXERCISE_DETAILS, "guidance": FORM_GUIDANCE, "formGuide": FORM_GUIDE}
CUSTOM_EXERCISE = {**EXERCISE, "name": "Owner's pull-up"}
WEEK = {"weekStart": "2026-11-30", "sessions": 1, "sets": 1, "reps": 5, "resistanceVolumeKg": 0.0}
ACTIVE_SAMPLE = {"serverNow": 1_796_171_245, "today": "2026-12-02", "active": {
    "date": "2026-12-01", "slot": "sunday", "status": "paused", "elapsedSeconds": 27,
}}
TIMER_SAMPLE = {"serverNow": ACTIVE_SAMPLE["serverNow"], "today": ACTIVE_SAMPLE["today"], "active": {
    **ACTIVE_SAMPLE["active"], "id": "a" * 32, "revision": 3,
}}
TIMER_ACTION_PATH = "/api/v1/workout-timer/actions"
DURATION_TODAY = "2026-12-02"
DURATION_CURRENT_WEEK = "2026-11-30"
DURATION_DAILY = [
    {"date": "2026-11-30", "seconds": 0, "sessions": 1},
    {"date": "2026-12-02", "seconds": 5400, "sessions": 2},
]
DRAFT = {"draftId": "a" * 32, "status": "pending", "baseRevision": 1, "reviewPath": "/#routine-drafts"}
SWAP_DRAFT_ID = "d" * 32
SWAP_DRAFT_PAYLOAD = {"date": "2026-11-30", "sourceExerciseId": "test-pull-up",
                      "replacementExerciseId": "test-row", "basePlanRevision": 2}
SWAP_DRAFT = {**SWAP_DRAFT_PAYLOAD, "id": SWAP_DRAFT_ID, "slot": "monday", "status": "pending",
              "reviewPath": f"/#workout-swap-drafts/{SWAP_DRAFT_ID}", "replayed": False}
REP_RANGE = {"minReps": 6, "maxReps": 10}
LOAD_PROGRESSION = {**REP_RANGE, "loadStep": 0.29, "loadUnit": "lb"}
INTERVALS = {"workSeconds": 42, "restSeconds": 0}
SET_TARGETS = [
    {"setNumber": 1, "reps": 4, "targetResistance": {"resistance": "external-load", "load": 0, "unit": "kg"}},
    {"setNumber": 2, "durationSeconds": 45, "targetResistance": {"resistance": "band-2"}},
]
PLANNED = {"date": "2026-11-30", "weekday": "monday", "source": "override", "planRevision": 2, "journalRevision": 4,
           "routine": {"id": "fixture-timed-routine", "name": "Fixture holds", "intervals": INTERVALS, "exercises": [
               {"exerciseId": "test-pull-up", "sets": 2, "reps": 6, "durationSeconds": 42,
                "setTargets": SET_TARGETS},
           ]}, "program": {"week": 2, "totalWeeks": 3}}
PLANNED_REST = {"date": "2026-12-01", "weekday": "tuesday", "source": "program", "planRevision": 2, "journalRevision": 4,
                "routine": None, "program": {"week": 2, "totalWeeks": 3}}
SCHEDULE = {"from": "2026-11-30", "through": "2026-12-01", "today": "2026-11-30", "planRevision": 2,
            "journalRevision": 4, "items": [
                {"date": "2026-11-30", "weekday": "monday", "source": "override", "status": "scheduled",
                 "routine": {"id": "fixture-timed-routine", "name": "Fixture holds"}, "program": {"week": 2, "totalWeeks": 3}},
                {"date": "2026-12-01", "weekday": "tuesday", "source": "rotation", "status": "conditional", "routine": None},
            ]}
TRAINING_ROUTINE = {"id": "fixture-timed-routine", "name": "Fixture holds"}
TRAINING_WEEK = {"week": "2026-11-30", "today": "2026-12-02", "planRevision": 2, "journalRevision": 4, "items": [
    {"date": "2026-11-30", "logged": False, "schedule": None},
    {"date": "2026-12-01", "logged": True, "schedule": None},
    {"date": "2026-12-02", "logged": True, "schedule": {"status": "completed", "routine": TRAINING_ROUTINE}},
    {"date": "2026-12-03", "logged": False, "schedule": {"status": "conditional", "routine": None}},
    {"date": "2026-12-04", "logged": False, "schedule": {"status": "skipped", "routine": None}},
    {"date": "2026-12-05", "logged": False, "schedule": {"status": "scheduled", "routine": TRAINING_ROUTINE}},
    {"date": "2026-12-06", "logged": False, "schedule": {"status": "rest", "routine": None}},
]}
TRAINING_WEEK_EDGES = {
    "1901-01-01": ("1900-12-31", date(1901, 1, 1), 6, None),
    "9999-12-31": ("9999-12-27", date(9999, 12, 27), 5, {"status": "rest", "routine": None}),
}
SET_LOCATION = {"date": "2026-11-30", "weekday": "monday", "exerciseId": "test-pull-up"}
SET_SNAPSHOT = "a" * 64
ADJUSTMENTS = {"date": "2026-11-30", "revision": 4, "exerciseSwaps": {"monday": {"test-pull-up": "test-row"}}}
WORKOUT_DAY = {"date": "2026-11-30", "revision": 4, "slots": {
    "monday": [{"exerciseId": "test-pull-up", "setCount": 1}],
}}
WORKOUT_SESSIONS = {"from": "2026-11-17", "through": "2026-11-30", "revision": 4, "sessions": [
    {"date": "2026-11-30", "weekday": "monday", "kind": "quick", "exerciseCount": 2, "setCount": 3},
    {"date": "2026-11-23", "weekday": "sunday", "kind": "standard", "exerciseCount": 1, "setCount": 2},
]}
HISTORY_SESSION = {"date": SET_LOCATION["date"], "weekday": SET_LOCATION["weekday"], "sets": [
    {**SET_LOCATION, "setNumber": 3, "plannedSetNumber": 5, "resistance": "bodyweight", "reps": 5, "side": "left"},
]}
EXERCISE_HISTORY = {"exerciseId": SET_LOCATION["exerciseId"], "through": "2026-12-01", "sessions": [HISTORY_SESSION]}
PROGRESS_WINDOW = {"exerciseId": SET_LOCATION["exerciseId"], "through": "2026-12-01", "revision": 4,
                   "weekStarts": ["2026-11-23", "2026-11-30"]}
PROGRESS_GROUPS = [
    {"group": 1, "resistance": "band-2", "side": "unlabelled", "load": 0, "unit": "lb", "weeks": [
        {"weekStart": "2026-11-23", "sets": 3, "reps": {"total": 200, "sets": 3},
         "durationSeconds": {"total": 30, "sets": 1}},
    ]},
    {"group": 2, "resistance": "bodyweight", "side": "left", "weeks": [
        {"weekStart": "2026-11-30", "sets": 2, "distanceMeters": {"total": 2345.5, "sets": 2}},
    ]},
    {"group": 3, "resistance": "band-2", "side": "unlabelled", "load": 0, "unit": "lb", "weeks": [
        {"weekStart": "2026-11-30", "sets": 1, "reps": {"total": 5, "sets": 1}},
    ]},
]
MUSCLE_PROGRESS = {
    "date": "2026-12-02", "timezone": "Europe/Rome",
    "current": {"weekStart": "2026-11-30", "weekEnd": "2026-12-02", "totalWorkSets": 4,
                "classifiedSets": 3, "unclassifiedSets": 1,
                "byMuscle": [{"muscle": "abdominals", "sets": 3}, {"muscle": "core", "sets": 2}]},
    "previous": {"weekStart": "2026-11-23", "weekEnd": "2026-11-25", "totalWorkSets": 0,
                 "classifiedSets": 0, "unclassifiedSets": 0, "byMuscle": []},
}
HISTORICAL_MUSCLE_PROGRESS = {
    "date": "1901-01-01", "timezone": "Etc/GMT+2",
    "current": {**MUSCLE_PROGRESS["previous"], "weekStart": "1900-12-31", "weekEnd": "1901-01-06",
                "totalWorkSets": None},
    "previous": {**MUSCLE_PROGRESS["previous"], "weekStart": "1900-12-24", "weekEnd": "1900-12-30",
                 "totalWorkSets": None},
}
FOOD_DAY = {"date": "2026-12-01", "proteinMeals": 0}
MEASUREMENT_DAY = {"date": "2026-12-01", "weightKg": 71.8}
MEASUREMENT_TODAY = "2026-12-03"
SUPPLEMENTAL_EXERCISE = "fixture-band-press"
SUPPLEMENTAL_HOLD = "fixture-hold"
SUPPLEMENTAL_SNAPSHOT = "b" * 64
SUPPLEMENTAL_READ = {
    "date": "2026-12-01",
    "routine": {"id": "fixture-special-routine", "name": "Owner's chosen supplemental checklist", "exercises": [
        {"exerciseId": SUPPLEMENTAL_EXERCISE, "name": "Owner's custom movement", "sets": 2, "reps": 5,
         "progression": {"minReps": 5, "maxReps": 8}},
        {"exerciseId": SUPPLEMENTAL_HOLD, "sets": 1, "reps": 1, "durationSeconds": 30, "restSeconds": 45,
         "targetResistance": {"resistance": "external-load", "load": 0, "unit": "kg"},
         "setTargets": [SET_TARGETS[0]]},
    ]},
    "completed": [SUPPLEMENTAL_EXERCISE], "saved": True, "snapshot": SUPPLEMENTAL_SNAPSHOT,
}
SUPPLEMENTAL_UNAVAILABLE = {"date": "2026-11-30", "routine": None, "completed": [], "saved": False, "snapshot": None}
SUPPLEMENTAL_PREVIEW = {**SUPPLEMENTAL_READ, "date": "2026-12-03", "completed": [], "saved": False, "snapshot": None}
SUPPLEMENTAL_UPDATED_SNAPSHOT = "c" * 64


def workout_duration_report(week, weeks):
    selected = date.fromisoformat(min(week, DURATION_CURRENT_WEEK))
    dated_totals = {
        DURATION_CURRENT_WEEK: (5400, 3, 2),
        "2026-11-23": (2840, 1, 1),
        "2026-11-16": (0, 1, 1),
    }
    trend = []
    for offset in range(weeks - 1, -1, -1):
        monday = (selected - timedelta(weeks=offset)).isoformat()
        seconds, sessions, days = dated_totals.get(monday, (None, 0, 0))
        trend.append({"week": monday, "seconds": seconds, "sessions": sessions, "days": days})
    return {
        "week": selected.isoformat(), "today": DURATION_TODAY, "weeks": trend,
        "comparison": {"week": (selected - timedelta(weeks=1)).isoformat(),
                       "through": (selected - timedelta(days=5 if week >= DURATION_CURRENT_WEEK else 1)).isoformat(),
                       "seconds": None, "sessions": 0, "days": 0},
        "daily": DURATION_DAILY if week >= DURATION_CURRENT_WEEK else [],
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, _format, *_args):
        pass

    def send_json(self, status, value, headers=None):
        data = json.dumps(value).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        if self.headers.get("Authorization") == "Bearer " + TOKEN:
            return True
        self.send_json(401, {"error": PRIVATE_FIELD})
        return False

    def do_GET(self):
        path = urlsplit(self.path)
        query = parse_qs(path.query)
        self.server.requests.append((self.command, path.path, query, self.headers.get("Host")))
        if not self.authorized():
            return
        if self.server.status:
            self.send_json(self.server.status, {"error": PRIVATE_FIELD},
                           {"Location": f"http://127.0.0.1:{self.server.server_port}/private"})
            return
        if path.path == "/api/v1/exercises":
            if query.get("availableOnly") == ["true"]:
                if query.get("q") == ["no active profile"]:
                    self.send_json(409, {"error": PRIVATE_FIELD})
                else:
                    self.send_json(200, {"items": [], "nextCursor": None})
                return
            item = {**EXERCISE, "privateNote": PRIVATE_FIELD}
            if query.get("includeCustom") == ["true"]:
                item = {**CUSTOM_EXERCISE, "privateSetup": PRIVATE_FIELD}
            elif query.get("includeDetails") == ["true"] or query.get("q") == ["legacy fixture"]:
                item["details"] = {**EXERCISE_DETAILS, "privateSource": PRIVATE_FIELD}
            self.send_json(200, {
                "items": [item],
                "nextCursor": "next/2",
                "health": PRIVATE_FIELD,
            })
        elif path.path == "/api/v1/exercises/details":
            reply = self.server.exercise_details_reply
            if reply is None:
                reply = {**GUIDED_EXERCISE,
                         "details": {**EXERCISE_DETAILS, "privateSetup": PRIVATE_FIELD},
                         "guidance": {**FORM_GUIDANCE, "privateModel": PRIVATE_FIELD},
                         "formGuide": {**FORM_GUIDE, "privateNotes": PRIVATE_FIELD}, "health": PRIVATE_FIELD}
            self.send_json(200, reply)
        elif path.path == "/api/v1/exercises/variations":
            exercise_id, = query.get("exerciseId", [])
            self.send_json(200, {"exerciseId": "wrong-exercise" if exercise_id == "fixture-wrong-echo" else exercise_id,
                                 "easier": [{**EXERCISE, "details": EXERCISE_DETAILS, "privateSetup": PRIVATE_FIELD}], "harder": [],
                                 "alternatives": [], "privatePlan": PRIVATE_FIELD})
        elif path.path == "/api/v1/equipment":
            self.send_json(200, {"equipment": ["mat", "resistance_band"], "activeId": PRIVATE_FIELD,
                                 "profileName": PRIVATE_FIELD, "otherProfiles": [PRIVATE_FIELD]})
        elif path.path == "/api/v1/routines":
            self.send_json(200, {
                "revision": 1,
                "items": [{
                    "id": "test-id", "name": "Pull day", "notes": PRIVATE_FIELD,
                    "intervals": {**INTERVALS, "privateNote": PRIVATE_FIELD},
                    "exercises": [
                        {"exerciseId": "test-pull-up", "sets": 3, "reps": 5, "setup": PRIVATE_FIELD},
                        {"exerciseId": "test-row", "sets": 2, "reps": 8,
                         "progression": {**LOAD_PROGRESSION, "privateNote": PRIVATE_FIELD}, "setTargets": SET_TARGETS[::-1]},
                        {"exerciseId": "test-wall-sit", "sets": 2, "reps": 1, "durationSeconds": 37, "restSeconds": 0},
                    ],
                }],
                "schedule": {"monday": "test-id"},
                "nextOffset": 5,
            })
        elif path.path == "/api/v1/progress/weekly":
            self.send_json(200, {"items": [{**WEEK, "health": PRIVATE_FIELD}]})
        elif path.path == "/api/v1/active-workout":
            value = self.server.active_workout_reply
            active = value["active"]
            private = {"id": PRIVATE_FIELD, "notes": PRIVATE_FIELD, "resumedAt": value["serverNow"]}
            self.send_json(200, {**value, "active": None if active is None else {**active, **private},
                                 "completed": private, "health": PRIVATE_FIELD})
        elif path.path == "/api/v1/workout-timer":
            self.send_json(200, self.server.timer_read_reply)
        elif path.path == "/api/v1/progress/workout-duration":
            week, = query.get("week", [DURATION_CURRENT_WEEK])
            weeks, = query.get("weeks", ["4"])
            report = self.server.workout_duration_reply or workout_duration_report(week, int(weeks))
            self.send_json(200, {
                **report, "ownerNote": PRIVATE_FIELD,
                "weeks": [{**row, "privateSessionIDs": [PRIVATE_FIELD]} for row in report["weeks"]],
                "comparison": {**report["comparison"], "notes": PRIVATE_FIELD},
                "daily": [{**row, "health": PRIVATE_FIELD} for row in report["daily"]],
            })
        elif path.path == "/api/v1/progress/muscles":
            if self.server.muscle_progress_reply is not None:
                self.send_json(200, self.server.muscle_progress_reply)
            elif query.get("date") == [HISTORICAL_MUSCLE_PROGRESS["date"]]:
                self.send_json(200, HISTORICAL_MUSCLE_PROGRESS)
            elif query.get("includeTargets") == ["true"]:
                self.send_json(200, {**MUSCLE_PROGRESS, "targets": {"abdominals": 6}})
            else:
                self.send_json(200, MUSCLE_PROGRESS)
        elif path.path == "/api/v1/progress/exercise":
            if self.server.exercise_progress_reply is not None:
                self.send_json(200, self.server.exercise_progress_reply)
                return
            offset = int(query.get("offset", [0])[0])
            limit = int(query.get("limit", [12])[0])
            side = query.get("side", [None])[0]
            through = query.get("through", [PROGRESS_WINDOW["through"]])[0]
            if through == "1901-01-01":
                self.send_json(200, {**PROGRESS_WINDOW, "through": through, "revision": 0,
                                     "weekStarts": ["1900-12-31"], "items": [], "nextOffset": None})
                return
            groups = [group for group in PROGRESS_GROUPS if side is None or group["side"] == side]
            items = []
            for number, group in enumerate(groups[offset:offset + limit], offset + 1):
                points = [{**point, "setup": PRIVATE_FIELD} for point in group["weeks"]]
                if "reps" in points[0]:
                    points[0]["reps"] = {**points[0]["reps"], "annotation": PRIVATE_FIELD}
                items.append({**group, "group": number, "setup": PRIVATE_FIELD, "weeks": points})
            self.send_json(200, {**PROGRESS_WINDOW, "items": items, "privateOwnerNote": PRIVATE_FIELD,
                                 "nextOffset": offset + limit if offset + limit < len(groups) else None})
        elif path.path == "/api/v1/workout-sets/by-exercise":
            self.send_json(200, {**SET_LOCATION, "snapshot": SET_SNAPSHOT, "health": PRIVATE_FIELD, "sets": [
                {**SET_LOCATION, "setNumber": 1, "resistance": "bodyweight", "reps": 5, "side": "left", "setup": PRIVATE_FIELD},
            ]})
        elif path.path == "/api/v1/workout-adjustments":
            self.send_json(200, {**ADJUSTMENTS, "notes": PRIVATE_FIELD, "health": PRIVATE_FIELD, "plan": PRIVATE_FIELD})
        elif path.path == "/api/v1/workout-history":
            if query.get("exerciseId") != [EXERCISE_HISTORY["exerciseId"]]:
                self.send_json(404, {"error": PRIVATE_FIELD})
                return
            sessions = [] if query.get("side") == ["unlabelled"] else [{
                **HISTORY_SESSION, "notes": PRIVATE_FIELD,
                "sets": [{**HISTORY_SESSION["sets"][0], "setup": PRIVATE_FIELD}],
            }]
            self.send_json(200, {**EXERCISE_HISTORY, "sessions": sessions, "health": PRIVATE_FIELD})
        elif path.path == "/api/v1/workout-day":
            self.send_json(200, {**WORKOUT_DAY, "notes": PRIVATE_FIELD, "health": PRIVATE_FIELD, "slots": {
                "monday": [{**WORKOUT_DAY["slots"]["monday"][0], "title": PRIVATE_FIELD, "setup": PRIVATE_FIELD}],
            }})
        elif path.path == "/api/v1/workout-sessions":
            self.send_json(200, {**WORKOUT_SESSIONS, "notes": PRIVATE_FIELD, "sessions": [
                {**session, "name": PRIVATE_FIELD, "setup": PRIVATE_FIELD} for session in WORKOUT_SESSIONS["sessions"]
            ]})
        elif path.path == "/api/v1/planned-workout":
            if query.get("date") == [PLANNED_REST["date"]]:
                self.send_json(200, {**PLANNED_REST, "notes": PRIVATE_FIELD})
            else:
                routine = PLANNED["routine"]
                self.send_json(200, {**PLANNED, "notes": PRIVATE_FIELD, "routine": {
                    **routine, "cue": PRIVATE_FIELD, "exercises": [
                        {**exercise, "name": PRIVATE_FIELD} for exercise in routine["exercises"]
                    ],
                }})
        elif path.path == "/api/v1/food-habits":
            day, = query.get("date", [])
            reply = FOOD_DAY if day == FOOD_DAY["date"] else {"date": day}
            self.send_json(200, {**(self.server.food_read_reply or reply), "notes": PRIVATE_FIELD})
        elif path.path == "/api/v1/body-measurements":
            day, = query.get("date", [MEASUREMENT_TODAY])
            reply = MEASUREMENT_DAY if day == MEASUREMENT_DAY["date"] else {"date": day}
            self.send_json(200, {**(self.server.measurement_read_reply or reply), "health": PRIVATE_FIELD})
        elif path.path == "/api/v1/workout-schedule":
            first = query.get("date", [SCHEDULE["from"]])[0]
            assigned, conditional = SCHEDULE["items"]
            item = {**assigned, "routine": {**assigned["routine"], "notes": PRIVATE_FIELD, "exercises": [EXERCISE]},
                    "program": {**assigned["program"], "name": PRIVATE_FIELD}, "workouts": [SET_LOCATION]}
            if first == "2026-12-01":
                self.send_json(200, {**SCHEDULE, "from": first, "items": [
                    {**conditional, "status": "scheduled", "routine": assigned["routine"]},
                ]})
            else:
                self.send_json(200, {**SCHEDULE, "items": [item, conditional], "health": PRIVATE_FIELD})
        elif path.path == "/api/v1/training-week":
            selected, = query.get("date", [TRAINING_WEEK["today"]])
            report = TRAINING_WEEK
            if selected in TRAINING_WEEK_EDGES:
                week, first, days, schedule = TRAINING_WEEK_EDGES[selected]
                report = {**TRAINING_WEEK, "week": week, "items": [
                    {"date": (first + timedelta(days=offset)).isoformat(), "logged": False, "schedule": schedule}
                    for offset in range(days)
                ]}
            if self.server.training_week_reply is not None:
                report = self.server.training_week_reply
            private = []
            for day in report["items"]:
                schedule = day["schedule"]
                if schedule is not None:
                    routine = schedule["routine"]
                    schedule = {**schedule, "notes": PRIVATE_FIELD, "routine": (
                        {**routine, "exercises": [EXERCISE], "notes": PRIVATE_FIELD} if routine else None
                    )}
                private.append({**day, "schedule": schedule, "workouts": [SET_LOCATION], "health": PRIVATE_FIELD})
            self.send_json(200, {**report, "items": private, "notes": PRIVATE_FIELD})
        elif path.path == "/api/v1/supplemental-workout":
            day, = query.get("date", [SUPPLEMENTAL_READ["date"]])
            if self.server.supplemental_read_reply is None:
                reply = {value["date"]: value for value in (SUPPLEMENTAL_READ, SUPPLEMENTAL_PREVIEW)}.get(
                    day, {**SUPPLEMENTAL_UNAVAILABLE, "date": day},
                )
                routine = reply["routine"]
                if routine is not None:
                    exercise, hold = routine["exercises"]
                    reply = {**reply, "routine": {**routine, "intervals": PRIVATE_FIELD, "exercises": [
                        {**exercise, "cue": PRIVATE_FIELD,
                         "progression": {**exercise["progression"], "loadStep": 1, "loadUnit": "kg", "notes": PRIVATE_FIELD}},
                        {**hold, "pairedWithNext": True},
                    ]}}
            else:
                reply = self.server.supplemental_read_reply
            self.send_json(200, {**reply, "notes": PRIVATE_FIELD, "weekdays": PRIVATE_FIELD})
        else:
            self.send_json(404, {"error": PRIVATE_FIELD})

    def do_POST(self):
        if not self.authorized():
            return
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        key = self.headers["Idempotency-Key"]
        self.server.requests.append((self.command, self.path, data, key))
        if self.path == TIMER_ACTION_PATH:
            if self.server.status is not None:
                self.send_json(self.server.status, {"error": PRIVATE_FIELD})
                return
            action = data["action"]
            status = {"start": "running", "pause": "paused", "resume": "running", "finish": "finished"}[action]
            timer = {**TIMER_SAMPLE["active"], "status": status}
            if action == "start":
                timer.update(id=UUID(key).hex, date=data["date"], slot=data["slot"], revision=1, elapsedSeconds=0)
            else:
                timer.update(id=data["id"], revision=data["revision"] + 1)
            result = {"action": action, "serverNow": TIMER_SAMPLE["serverNow"], "timer": timer}
            previous = self.server.timer_writes.get(key)
            if previous is not None and previous[0] != data:
                self.send_json(409, {"error": PRIVATE_FIELD})
                return
            if previous is None:
                self.server.timer_writes[key] = (data, result)
            else:
                result = previous[1]
            self.send_json(self.server.timer_write_status, self.server.timer_write_reply or result,
                           {"Idempotency-Replayed": "true"} if previous is not None else None)
            return
        if self.path == "/api/v1/routine-drafts":
            # This fixture represents an older server that ignores the preference.
            self.server.draft_preference = self.headers.get("Prefer")
            self.send_json(201, {**DRAFT, "privateOwnerNote": PRIVATE_FIELD})
            return
        if self.path == "/api/v1/workout-swap-drafts":
            if self.server.status is not None:
                self.send_json(self.server.status, {"error": PRIVATE_FIELD})
                return
            reply = self.server.swap_draft_reply or SWAP_DRAFT
            self.send_json(200 if reply.get("replayed") is True else 201, {**reply, "privateOwnerNote": PRIVATE_FIELD})
            return
        if self.path == "/api/v1/workout-sets/corrections":
            replacement = {"side": "left", **self.server.correction_saved_load, **data["replacement"]}
            replacement = {field: value for field, value in replacement.items() if value is not None}
            self.send_json(200, {**SET_LOCATION, "setNumber": data["setNumber"], **replacement, "setup": PRIVATE_FIELD})
            return
        if self.path == "/api/v1/workout-sets/removals":
            if self.server.status:
                self.send_json(self.server.status, {"error": PRIVATE_FIELD})
                return
            receipt = self.server.removal_reply or {**SET_LOCATION, "setNumber": data["setNumber"], "remainingSets": 0}
            self.send_json(200, {**receipt, "setup": PRIVATE_FIELD})
            return
        if self.path == "/api/v1/workout-sets/batches":
            recorded = [{**SET_LOCATION, **item, "setNumber": number, "setup": PRIVATE_FIELD}
                        for number, item in enumerate(data["sets"], 2)]
            self.send_json(201, {**SET_LOCATION, "sets": recorded, "notes": PRIVATE_FIELD})
            return
        if self.path == "/api/v1/food-habits/updates":
            if self.server.status:
                self.send_json(self.server.status, {"error": PRIVATE_FIELD})
                return
            previous = self.server.food_writes.get(key)
            if previous is not None and previous != data:
                self.send_json(409, {"error": PRIVATE_FIELD})
                return
            # Include unrelated data to verify the adapter's output projection.
            reply = {"date": data["date"], "proteinMeals": data.get("proteinMeals", 3), "produceMeals": data.get("produceMeals", 2)}
            self.server.food_writes[key] = data
            self.send_json(200, {**(self.server.food_write_reply or reply), "notes": PRIVATE_FIELD})
            return
        if self.path == "/api/v1/body-measurements/updates":
            if self.server.status:
                self.send_json(self.server.status, {"error": PRIVATE_FIELD})
                return
            previous = self.server.measurement_writes.get(key)
            if previous is not None and previous != data:
                self.send_json(409, {"error": PRIVATE_FIELD})
                return
            recorded = {field: floor(data[field] * 10 + 0.5) / 10 for field in ("weightKg", "waistCm") if field in data}
            reply = {"date": data.get("date", MEASUREMENT_TODAY), **recorded}
            self.server.measurement_writes[key] = data
            self.send_json(200, {**(self.server.measurement_write_reply or reply), "health": PRIVATE_FIELD})
            return
        if self.path == "/api/v1/supplemental-workout/updates":
            if self.server.status:
                self.send_json(self.server.status, {"error": PRIVATE_FIELD})
                return
            previous = self.server.supplemental_writes.get(key)
            if previous is not None and previous != data:
                self.send_json(409, {"error": PRIVATE_FIELD})
                return
            self.server.supplemental_writes[key] = data
            reply = {
                "date": data["date"], "saved": True, "snapshot": SUPPLEMENTAL_UPDATED_SNAPSHOT,
                "completed": [item for item in (SUPPLEMENTAL_EXERCISE, SUPPLEMENTAL_HOLD) if item in data["completed"]],
            }
            self.send_json(200, {**(self.server.supplemental_write_reply or reply), "notes": PRIVATE_FIELD})
            return
        if self.path != "/api/v1/workout-sets":
            self.send_json(404, {"error": PRIVATE_FIELD})
            return
        existing = self.server.writes.get(key)
        if existing is not None and existing != data:
            self.send_json(409, {"error": PRIVATE_FIELD})
            return
        result = {**data, "weekday": "monday", "setNumber": 1, "notes": PRIVATE_FIELD}
        self.server.writes[key] = data
        self.send_json(201, result, {"Idempotency-Replayed": "true"} if existing else None)


@contextmanager
def http_fixture():
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.requests = []
        server.writes = {}
        server.correction_saved_load = {}
        server.removal_reply = None
        server.food_writes = {}
        server.food_read_reply = None
        server.food_write_reply = None
        server.measurement_writes = {}
        server.measurement_read_reply = None
        server.measurement_write_reply = None
        server.supplemental_read_reply = None
        server.supplemental_write_reply = None
        server.supplemental_writes = {}
        server.exercise_details_reply = None
        server.swap_draft_reply = None
        server.exercise_progress_reply = None
        server.muscle_progress_reply = None
        server.workout_duration_reply = None
        server.active_workout_reply = ACTIVE_SAMPLE
        server.timer_read_reply = TIMER_SAMPLE
        server.timer_write_status = 200
        server.timer_write_reply = None
        server.timer_writes = {}
        server.training_week_reply = None
        server.status = None
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(timeout=2)


class AdapterTests(unittest.TestCase):
    def test_operator_origins_and_token_file(self):
        for value in ("https://host.example", "http://127.0.0.1:8780", "http://localhost:8780", "http://[::1]:8780"):
            with self.subTest(value=value):
                self.assertIsInstance(Origin.parse(value), Origin)
        for value in ("", "http://host.example", "https://u@host.example", "http://localhost:",
                      "https://host.example/private", "https://host.example/?", "http://[::1%25lo0]",
                      "https://host.\nexample", "https://example.com:0", "https://bad-.example"):
            with self.subTest(value=value), self.assertRaises(ConfigurationError):
                Origin.parse(value)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "fixture-token"
            path.touch(mode=0o600)
            path.write_bytes(TOKEN.encode("ascii") + b"\r\n")
            self.assertEqual(read_token(path), TOKEN)
            path.write_bytes(TOKEN.encode("ascii") + b"\n\n")
            with self.assertRaisesRegex(ConfigurationError, "one Fitness Log"):
                read_token(path)
            if os.name == "posix":
                link = path.with_name("link")
                link.symlink_to(path)
                with self.assertRaisesRegex(ConfigurationError, "current user"):
                    read_token(link)
                path.chmod(0o644)
                with self.assertRaisesRegex(ConfigurationError, "current user"):
                    read_token(path)

    def test_http_redirect_not_followed_and_error_body_hidden(self):
        with http_fixture() as http:
            api = ApiClient(Origin.parse(f"http://localhost:{http.server_port}"), TOKEN)
            http.status = 302
            with self.assertRaisesRegex(ApiError, "redirect"):
                api.request(Route.ROUTINES)
            self.assertEqual([request[1] for request in http.requests], ["/api/v1/routines"])
            self.assertEqual(http.requests[0][3], f"localhost:{http.server_port}")
            wrong_token = ApiClient(api.origin, TOKEN.replace("A", "B"))
            with self.assertRaisesRegex(ApiError, "did not accept the agent credential") as error:
                wrong_token.request(Route.ROUTINES)
            self.assertNotIn(PRIVATE_FIELD, str(error.exception))

    def test_sdk_stdio_protocols(self):
        command = Path(sys.executable).with_name("fitness-log-mcp.exe" if os.name == "nt" else "fitness-log-mcp")
        for mode in ("legacy", "2026-07-28"):
            with self.subTest(mode=mode), http_fixture() as http, tempfile.TemporaryDirectory() as temporary:
                token_file = Path(temporary) / "fixture-token"
                token_file.touch(mode=0o600)
                token_file.write_text(TOKEN, encoding="ascii")
                parameters = StdioServerParameters(
                    command=str(command),
                    cwd=temporary,
                    env={
                        "FITNESSLOG_BASE_URL": f"http://127.0.0.1:{http.server_port}",
                        "FITNESSLOG_TOKEN_FILE": str(token_file),
                    },
                )
                asyncio.run(self.exercise_stdio_tools(parameters, mode, http))

    async def exercise_training_week(self, client, tool, http):
        self.assertTrue(tool.annotations.read_only_hint)
        self.assertFalse(tool.annotations.destructive_hint)
        self.assertEqual(set(tool.input_schema["properties"]), {"date"})
        self.assertNotIn("date", tool.input_schema.get("required", []))
        self.assertFalse(tool.input_schema["additionalProperties"])
        for arguments in ({}, {"date": "2026-12-04"}):
            week = await client.call_tool(tool.name, arguments)
            self.assertFalse(week.is_error, week.content)
            self.assertEqual(week.structured_content, TRAINING_WEEK)
            self.assertNotIn(PRIVATE_FIELD, str(week.content))
            self.assertEqual(http.requests[-1][:3], ("GET", "/api/v1/training-week", {
                name: [value] for name, value in arguments.items()
            }))
        for selected, (monday, first, days, schedule) in TRAINING_WEEK_EDGES.items():
            week = await client.call_tool(tool.name, {"date": selected})
            self.assertFalse(week.is_error, week.content)
            self.assertEqual(week.structured_content, {**TRAINING_WEEK, "week": monday, "items": [
                {"date": (first + timedelta(days=offset)).isoformat(), "logged": False, "schedule": schedule}
                for offset in range(days)
            ]})

        before = len(http.requests)
        for arguments in ({"date": None}, {"date": True}, {"date": "2026-02-30"}, {"date": "1900-12-31"},
                          {"extra": PRIVATE_FIELD}):
            rejected = await client.call_tool(tool.name, arguments)
            self.assertTrue(rejected.is_error, arguments)
        self.assertEqual(len(http.requests), before)

        mismatched = await client.call_tool(tool.name, {"date": "2026-11-29"})
        self.assertTrue(mismatched.is_error)
        items = TRAINING_WEEK["items"]
        for invalid in (
            items[:-1],
            [items[1], items[0], *items[2:]],
            [{**items[0], "schedule": items[2]["schedule"]}, *items[1:]],
            [*items[:3], {**items[3], "logged": True}, *items[4:]],
            [*items[:3], {**items[3], "schedule": None}, *items[4:]],
            [*items[:2], {**items[2], "logged": False}, *items[3:]],
            [*items[:2], {**items[2], "schedule": items[3]["schedule"]}, *items[3:]],
        ):
            http.training_week_reply = {**TRAINING_WEEK, "items": invalid}
            rejected = await client.call_tool(tool.name, {})
            self.assertTrue(rejected.is_error, rejected.content)
            self.assertNotIn(PRIVATE_FIELD, str(rejected.content))
        http.training_week_reply = None

    async def exercise_catalog_details(self, client, tool, http):
        self.assertTrue(tool.annotations.read_only_hint)
        self.assertFalse(tool.annotations.destructive_hint)
        self.assertFalse(tool.annotations.open_world_hint)
        self.assertEqual(tool.input_schema["required"], ["exercise_id"])
        self.assertFalse(tool.input_schema["additionalProperties"])
        self.assertEqual(set(tool.output_schema["properties"]), {
            "id", "name", "equipmentGroup", "difficulty", "details", "guidance", "formGuide",
        })

        arguments = {"exercise_id": EXERCISE["id"]}
        result = await client.call_tool(tool.name, arguments)
        self.assertFalse(result.is_error, result.content)
        self.assertEqual(result.structured_content, GUIDED_EXERCISE)
        self.assertNotIn(PRIVATE_FIELD, str(result.content))
        self.assertEqual(http.requests[-1][:3], ("GET", "/api/v1/exercises/details", {"exerciseId": [EXERCISE["id"]]}))

        no_guide = {**EXERCISE, "guidance": {"writtenGuide": False, "detailed3D": True}}
        for reply in (
            no_guide,
            {**GUIDED_EXERCISE, "guidance": {"writtenGuide": True, "detailed3D": False}},
            {**no_guide, "guidance": {"writtenGuide": False, "detailed3D": False}},
        ):
            http.exercise_details_reply = reply
            result = await client.call_tool(tool.name, arguments)
            self.assertFalse(result.is_error, result.content)
            self.assertEqual(result.structured_content, reply)

        previous = len(http.requests)
        for invalid in ({}, {"exercise_id": None}, {"exercise_id": 5}, {"exercise_id": "wrong/id"},
                        {"exercise_id": "x" * 49}, {"exercise_id": "test-pull-up\n"},
                        {**arguments, "include_custom": True}):
            rejected = await client.call_tool(tool.name, invalid)
            self.assertTrue(rejected.is_error, invalid)
        self.assertEqual(len(http.requests), previous)

        invalid_guides = [
            {**GUIDED_EXERCISE, "formGuide": {**FORM_GUIDE, **fields}}
            for fields in (
                {"setup": "x" * 321}, {"check": "\n"}, {"movement": " "}, {"publisher": "x" * 121},
                {"url": "https://example.com/" + "x" * 2048}, {"url": "http://example.com/"},
                {"url": "https://private:fixture@example.com/"}, {"url": "https://private\\@example.com/"},
                {"url": "https://ex\nample.com/"},
            )
        ]
        for invalid in (
            {**GUIDED_EXERCISE, "id": "different-variant"},
            {**no_guide, "guidance": FORM_GUIDANCE},
            {**no_guide, "formGuide": FORM_GUIDE},
            {**no_guide, "formGuide": None},
            {**no_guide, "guidance": {**FORM_GUIDANCE, "writtenGuide": "false"}},
            {**GUIDED_EXERCISE, "guidance": {**FORM_GUIDANCE, "detailed3D": 1}},
            *invalid_guides,
        ):
            http.exercise_details_reply = {**invalid, "privateData": PRIVATE_FIELD}
            rejected = await client.call_tool(tool.name, arguments)
            self.assertTrue(rejected.is_error, invalid)
            self.assertTrue(rejected.content[0].text.endswith("Fitness Log returned an unexpected response."))
            self.assertNotIn(PRIVATE_FIELD, str(rejected.content))
        http.exercise_details_reply = None

        http.status = 403
        denied = await client.call_tool(tool.name, arguments)
        self.assertTrue(denied.is_error)
        self.assertIn("outside the agent credential’s permissions", denied.content[0].text)
        self.assertNotIn(PRIVATE_FIELD, str(denied.content))
        http.status = None

    async def exercise_workout_swap_proposals(self, client, tool, http):
        key = str(uuid4())
        arguments = {"date": SWAP_DRAFT_PAYLOAD["date"], "source_exercise_id": SWAP_DRAFT_PAYLOAD["sourceExerciseId"],
                     "replacement_exercise_id": SWAP_DRAFT_PAYLOAD["replacementExerciseId"],
                     "base_plan_revision": SWAP_DRAFT_PAYLOAD["basePlanRevision"], "idempotency_key": key}
        schema = tool.input_schema
        self.assertEqual(set(schema["required"]), set(arguments))
        self.assertEqual(set(schema["properties"]), set(arguments))
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(schema["properties"]["idempotency_key"]["format"], "uuid")
        self.assertNotIn("beforeReplacementId", tool.output_schema["required"])
        hints = tool.annotations
        self.assertEqual((hints.read_only_hint, hints.destructive_hint, hints.idempotent_hint, hints.open_world_hint),
                         (False, False, True, False))

        proposal = await client.call_tool(tool.name, arguments)
        self.assertFalse(proposal.is_error, proposal.content)
        self.assertEqual(proposal.structured_content, SWAP_DRAFT)
        outbound = ("POST", "/api/v1/workout-swap-drafts", SWAP_DRAFT_PAYLOAD, key)
        self.assertEqual(http.requests[-1], outbound)

        for status in ("pending", "applied", "dismissed"):
            replay = {**SWAP_DRAFT, "status": status, "replayed": True, "beforeReplacementId": "test-old-row"}
            http.swap_draft_reply = replay
            result = await client.call_tool(tool.name, arguments)
            self.assertFalse(result.is_error, result.content)
            self.assertEqual(result.structured_content, replay)
            self.assertEqual(http.requests[-1], outbound)

        request_count = len(http.requests)
        for invalid in (
            {"date": "2026-02-30"}, {"date": "20261130"}, {"date": "1900-12-31"}, {"date": None},
            {"base_plan_revision": True}, {"base_plan_revision": "2"}, {"base_plan_revision": -1},
            {"idempotency_key": PRIVATE_FIELD}, {"source_exercise_id": "Uppercase"},
            {"replacement_exercise_id": arguments["source_exercise_id"]}, {"apply": True},
        ):
            result = await client.call_tool(tool.name, {**arguments, **invalid})
            self.assertTrue(result.is_error, invalid)
            self.assertIsNone(result.structured_content)
            self.assertNotIn(PRIVATE_FIELD, str(result.content))
        self.assertEqual(len(http.requests), request_count)

        for invalid in (
            {"date": "2026-12-01"}, {"sourceExerciseId": "different-source"},
            {"replacementExerciseId": "different-replacement"}, {"basePlanRevision": 3},
            {"slot": "quick"}, {"slot": "tuesday"},
            {"status": "applied"}, {"status": "accepted"}, {"id": "b" * 32}, {"id": PRIVATE_FIELD},
            {"reviewPath": "https://example.com/#workout-swap-drafts/" + SWAP_DRAFT_ID},
            {"reviewPath": "/#workout-swap-drafts"}, {"reviewPath": SWAP_DRAFT["reviewPath"] + "?from=agent"},
            {"reviewPath": SWAP_DRAFT["reviewPath"] + "\n"}, {"beforeReplacementId": None}, {"replayed": "true"},
        ):
            http.swap_draft_reply = {**SWAP_DRAFT, **invalid}
            result = await client.call_tool(tool.name, arguments)
            self.assertTrue(result.is_error, invalid)
            self.assertIsNone(result.structured_content)
            self.assertIn("Fitness Log returned an unexpected response.", result.content[0].text)
            self.assertNotIn(PRIVATE_FIELD, str(result.content))
        http.swap_draft_reply = None

        for status, message in ((403, "outside the agent credential’s permissions"),
                                (409, "Check the planned workout and saved substitutions")):
            http.status = status
            result = await client.call_tool(tool.name, arguments)
            self.assertTrue(result.is_error)
            self.assertIn(message, result.content[0].text)
            self.assertNotIn(PRIVATE_FIELD, str(result.content))
        http.status = None

    async def exercise_stdio_tools(self, parameters, mode, http):
        # A cold adapter subprocess can initialize more slowly under parallel release checks.
        async with Client(parameters, mode=mode, read_timeout_seconds=15) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            self.assertEqual(set(tools), {
                "search_exercises", "get_exercise_details", "get_exercise_variations", "get_active_equipment", "list_routines", "draft_routine",
                "propose_workout_swap",
                "log_workout_set", "get_weekly_progress", "get_workout_duration", "get_muscle_progress", "get_active_workout",
                "get_workout_timer", "change_workout_timer",
                "get_workout_day", "list_workout_sessions", "get_workout_sets", "get_exercise_history", "replace_workout_set",
                "remove_workout_set",
                "get_workout_adjustments", "get_food_habits", "log_food_habits", "get_exercise_progress", "get_planned_workout",
                "get_workout_schedule", "get_training_week",
                "get_body_measurements", "log_body_measurements",
                "log_workout_sets",
                "get_supplemental_workout", "log_supplemental_completion",
            })
            self.assertTrue(tools["search_exercises"].annotations.read_only_hint)
            search_arguments = tools["search_exercises"].input_schema["properties"]
            for name in ("include_details", "available_only"):
                self.assertEqual((search_arguments[name]["type"], search_arguments[name]["default"]), ("boolean", False))
            self.assertTrue(tools["get_exercise_variations"].annotations.read_only_hint)
            variation_schema = tools["get_exercise_variations"].input_schema
            self.assertEqual(variation_schema["required"], ["exercise_id"])
            self.assertFalse(variation_schema["additionalProperties"])
            self.assertTrue(tools["get_active_equipment"].annotations.read_only_hint)
            self.assertTrue(tools["log_workout_set"].annotations.idempotent_hint)
            self.assertFalse(tools["log_workout_set"].annotations.destructive_hint)
            batch_tool = tools["log_workout_sets"]
            self.assertTrue(batch_tool.annotations.idempotent_hint)
            self.assertFalse(batch_tool.annotations.destructive_hint)
            self.assertFalse(batch_tool.annotations.read_only_hint)
            self.assertFalse(batch_tool.annotations.open_world_hint)
            sets_schema = batch_tool.input_schema["properties"]["sets"]
            self.assertEqual((sets_schema["minItems"], sets_schema["maxItems"]), (1, 8))
            self.assertTrue(tools["get_workout_sets"].annotations.read_only_hint)
            self.assertTrue(tools["get_workout_day"].annotations.read_only_hint)
            planned_tool = tools["get_planned_workout"]
            self.assertTrue(planned_tool.annotations.read_only_hint)
            self.assertFalse(planned_tool.annotations.open_world_hint)
            self.assertNotIn("required", planned_tool.input_schema)
            self.assertEqual(planned_tool.output_schema["properties"]["source"]["enum"],
                             ["override", "program", "rotation", "weekly"])
            sessions_tool = tools["list_workout_sessions"]
            self.assertTrue(sessions_tool.annotations.read_only_hint)
            self.assertFalse(sessions_tool.annotations.open_world_hint)
            self.assertNotIn("required", sessions_tool.input_schema)
            self.assertEqual(sessions_tool.output_schema["properties"]["sessions"]["maxItems"], 392)
            history_tool = tools["get_exercise_history"]
            self.assertTrue(history_tool.annotations.read_only_hint)
            self.assertFalse(history_tool.annotations.destructive_hint)
            self.assertEqual(history_tool.input_schema["required"], ["exercise_id"])
            history_fields = history_tool.input_schema["properties"]
            self.assertEqual(history_fields["side"]["enum"], ["left", "right", "unlabelled"])
            self.assertEqual((history_fields["limit"]["minimum"], history_fields["limit"]["maximum"],
                              history_fields["limit"]["default"]), (1, 12, 8))
            self.assertTrue(tools["get_workout_adjustments"].annotations.read_only_hint)
            self.assertTrue(tools["replace_workout_set"].annotations.destructive_hint)
            self.assertTrue(tools["replace_workout_set"].annotations.idempotent_hint)
            for name in ("get_workout_sets", "get_workout_adjustments", "replace_workout_set"):
                schema = tools[name].input_schema
                include_custom = schema["properties"]["include_custom"]
                self.assertEqual(include_custom["type"], "boolean")
                self.assertIs(include_custom["default"], False)
                self.assertNotIn("include_custom", schema["required"])
            for workout_schema in (
                tools["log_workout_set"].input_schema,
                tools["log_workout_set"].output_schema,
                tools["get_workout_sets"].output_schema["$defs"]["RecordedSet"],
            ):
                side_schema = workout_schema["properties"]["side"]
                self.assertEqual((side_schema["type"], side_schema["enum"]), ("string", ["left", "right"]))
                self.assertNotIn("default", side_schema)
                self.assertNotIn("side", workout_schema.get("required", []))
            correction_schema = tools["replace_workout_set"].input_schema["$defs"]["ReplacementSet"]
            batch_values = batch_tool.input_schema["$defs"]["BatchSet"]
            side_schema = correction_schema["properties"]["side"]
            self.assertEqual(side_schema["anyOf"], [{"type": "string", "enum": ["left", "right"]}, {"type": "null"}])
            self.assertNotIn("default", side_schema)
            self.assertNotIn("side", correction_schema["required"])
            for name, partner in (("load", "unit"), ("unit", "load")):
                field = correction_schema["properties"][name]
                self.assertIn({"type": "null"}, field["anyOf"])
                self.assertNotIn("default", field)
                self.assertNotIn(name, correction_schema["required"])
                self.assertEqual(correction_schema["dependentRequired"][name], [partner])
                self.assertEqual(batch_values["dependentRequired"][name], [partner])
                self.assertNotIn("anyOf", batch_values["properties"][name])
                single_field = tools["log_workout_set"].input_schema["properties"][name]
                self.assertIn({"type": "null"}, single_field["anyOf"])
                self.assertIsNone(single_field["default"])
            draft_schema = tools["draft_routine"].input_schema
            self.assertEqual(draft_schema["properties"]["schedule_date"]["type"], "string")
            self.assertNotIn("schedule_date", draft_schema["required"])
            draft_schemas = draft_schema["$defs"]
            progression_schema = draft_schemas["ProposedProgression"]
            exercise_schema = draft_schemas["ProposedExercise"]
            duration_schema = exercise_schema["properties"]["durationSeconds"]
            self.assertEqual((duration_schema["type"], duration_schema["minimum"], duration_schema["maximum"]),
                             ("integer", 1, 600))
            rest_schema = exercise_schema["properties"]["restSeconds"]
            self.assertEqual((rest_schema["type"], rest_schema["minimum"], rest_schema["maximum"]), ("integer", 0, 600))
            self.assertEqual(set(exercise_schema["required"]), {"exerciseId", "sets", "reps"})
            resistance_schema = exercise_schema["properties"]["targetResistance"]
            self.assertEqual(resistance_schema["discriminator"]["propertyName"], "resistance")
            self.assertEqual(set(resistance_schema["discriminator"]["mapping"]), {
                "bodyweight", "band-1", "band-2", "band-3", "band-4", "band-5", "external-load",
            })
            self.assertNotIn("targetResistance", exercise_schema["required"])
            self.assertNotIn("setTargets", exercise_schema["required"])
            set_targets_schema = exercise_schema["properties"]["setTargets"]
            self.assertEqual((set_targets_schema["type"], set_targets_schema["minItems"], set_targets_schema["maxItems"]),
                             ("array", 1, 8))
            set_target_schema = draft_schemas["RoutineSetTarget"]
            self.assertFalse(set_target_schema["additionalProperties"])
            self.assertEqual(set_target_schema["required"], ["setNumber"])
            self.assertEqual(set_target_schema["anyOf"], [
                {"required": ["reps"]}, {"required": ["durationSeconds"]}, {"required": ["targetResistance"]},
            ])
            set_number_schema = set_target_schema["properties"]["setNumber"]
            self.assertEqual((set_number_schema["type"], set_number_schema["minimum"], set_number_schema["maximum"]),
                             ("integer", 1, 8))
            external_schema = draft_schemas["ExternalLoadTarget"]
            self.assertEqual(set(external_schema["required"]), {"resistance", "load", "unit"})
            self.assertFalse(external_schema["additionalProperties"])
            load_schema = external_schema["properties"]["load"]
            self.assertEqual((load_schema["type"], load_schema["minimum"], load_schema["maximum"]),
                             ("number", 0, 2500))
            self.assertIn("progression", draft_schemas["ProposedExercise"]["properties"])
            self.assertNotIn("progression", draft_schemas["ProposedExercise"]["required"])
            self.assertFalse(progression_schema["additionalProperties"])
            self.assertEqual(set(progression_schema["required"]), {"minReps", "maxReps"})
            self.assertEqual(progression_schema["dependentRequired"], {
                "loadStep": ["loadUnit"], "loadUnit": ["loadStep"],
            })
            timing_schema = draft_schemas["ProposedIntervalTiming"]
            self.assertIn("intervals", draft_schemas["ProposedRoutine"]["properties"])
            self.assertNotIn("intervals", draft_schemas["ProposedRoutine"]["required"])
            self.assertFalse(timing_schema["additionalProperties"])
            self.assertEqual(set(timing_schema["required"]), {"workSeconds", "restSeconds"})
            self.assertEqual(timing_schema["properties"]["workSeconds"]["minimum"], 1)
            self.assertEqual(timing_schema["properties"]["restSeconds"]["minimum"], 0)

            search = await client.call_tool("search_exercises", {
                "q": "pull & up", "equipment": "minimal_equipment", "difficulty": "intermediate", "cursor": "page/1",
            })
            self.assertFalse(search.is_error)
            self.assertEqual(search.structured_content, {"items": [EXERCISE], "nextCursor": "next/2"})
            self.assertEqual(http.requests[0][2], {
                "q": ["pull & up"], "equipment": ["minimal_equipment"], "difficulty": ["intermediate"],
                "cursor": ["page/1"], "limit": ["20"],
            })
            detailed = await client.call_tool("search_exercises", {"include_details": True})
            self.assertFalse(detailed.is_error, detailed.content)
            self.assertEqual(detailed.structured_content, {
                "items": [{**EXERCISE, "details": EXERCISE_DETAILS}], "nextCursor": "next/2",
            })
            self.assertEqual(http.requests[-1][2], {"limit": ["20"], "includeDetails": ["true"]})
            custom = await client.call_tool("search_exercises", {"include_custom": True, "include_details": True})
            self.assertFalse(custom.is_error, custom.content)
            self.assertEqual(custom.structured_content, {"items": [CUSTOM_EXERCISE], "nextCursor": "next/2"})
            compact = await client.call_tool("search_exercises", {"q": "legacy fixture", "include_details": False, "available_only": False})
            self.assertFalse(compact.is_error, compact.content)
            self.assertEqual(compact.structured_content, {"items": [EXERCISE], "nextCursor": "next/2"})
            self.assertEqual(http.requests[-1][2], {"q": ["legacy fixture"], "limit": ["20"]})
            available = await client.call_tool("search_exercises", {"available_only": True, "include_details": True})
            self.assertFalse(available.is_error, available.content)
            self.assertEqual(available.structured_content, {"items": [], "nextCursor": None})
            self.assertEqual(http.requests[-1][2], {"limit": ["20"], "includeDetails": ["true"], "availableOnly": ["true"]})
            no_profile = await client.call_tool("search_exercises", {"q": "no active profile", "available_only": True})
            self.assertTrue(no_profile.is_error)
            self.assertIn("Choose an active equipment profile", no_profile.content[0].text)
            self.assertNotIn(PRIVATE_FIELD, no_profile.content[0].text)
            previous_requests = len(http.requests)
            for name in ("include_details", "available_only"):
                invalid = await client.call_tool("search_exercises", {name: "true"})
                self.assertTrue(invalid.is_error)
                self.assertEqual(len(http.requests), previous_requests)
            variation = await client.call_tool("get_exercise_variations", {"exercise_id": "fixture-pull-up"})
            self.assertFalse(variation.is_error, variation.content)
            self.assertEqual(variation.structured_content, {"exerciseId": "fixture-pull-up", "easier": [EXERCISE],
                                                            "harder": [], "alternatives": []})
            self.assertEqual(http.requests[-1][:3], ("GET", "/api/v1/exercises/variations", {"exerciseId": ["fixture-pull-up"]}))
            previous_requests = len(http.requests)
            unexpected = await client.call_tool("get_exercise_variations", {
                "exercise_id": "fixture-pull-up", "include_custom": True,
            })
            self.assertTrue(unexpected.is_error)
            self.assertEqual(len(http.requests), previous_requests)
            wrong_echo = await client.call_tool("get_exercise_variations", {"exercise_id": "fixture-wrong-echo"})
            self.assertTrue(wrong_echo.is_error)
            await self.exercise_catalog_details(client, tools["get_exercise_details"], http)
            await self.exercise_workout_swap_proposals(client, tools["propose_workout_swap"], http)
            equipment = await client.call_tool("get_active_equipment", {})
            self.assertFalse(equipment.is_error, equipment.content)
            self.assertEqual(equipment.structured_content, {"equipment": ["mat", "resistance_band"]})
            self.assertEqual(http.requests[-1][:3], ("GET", "/api/v1/equipment", {}))

            routines = await client.call_tool("list_routines", {"offset": 4, "limit": 1})
            self.assertFalse(routines.is_error)
            self.assertEqual(routines.structured_content, {
                "revision": 1,
                "items": [{
                    "id": "test-id", "name": "Pull day",
                    "intervals": INTERVALS,
                    "exercises": [
                        {"exerciseId": "test-pull-up", "sets": 3, "reps": 5},
                        {"exerciseId": "test-row", "sets": 2, "reps": 8, "progression": LOAD_PROGRESSION,
                         "setTargets": SET_TARGETS},
                        {"exerciseId": "test-wall-sit", "sets": 2, "reps": 1, "durationSeconds": 37, "restSeconds": 0},
                    ],
                }],
                "schedule": {"monday": "test-id"},
                "nextOffset": 5,
            })
            self.assertEqual(http.requests[-1][2], {"offset": ["4"], "limit": ["1"]})
            short_page = await client.call_tool("list_routines", {"offset": 4, "limit": 50})
            self.assertFalse(short_page.is_error, short_page.content)
            self.assertEqual(short_page.structured_content, routines.structured_content)
            self.assertEqual(http.requests[-1][2], {"offset": ["4"], "limit": ["50"]})

            proposed = routines.structured_content["items"][0]
            shuffled = {**proposed, "exercises": [
                {**exercise, "setTargets": exercise["setTargets"][::-1]} if "setTargets" in exercise else exercise
                for exercise in proposed["exercises"]
            ]}
            draft_key = str(uuid4())
            draft = await client.call_tool("draft_routine", {
                "base_revision": 1, "routine": shuffled, "idempotency_key": draft_key,
            })
            self.assertFalse(draft.is_error, draft.content)
            self.assertEqual(draft.structured_content, DRAFT)
            self.assertEqual(http.draft_preference, "review-link=exact")
            self.assertEqual(http.requests[-1], (
                "POST", "/api/v1/routine-drafts", {"baseRevision": 1, "routine": proposed}, draft_key,
            ))
            without_timing = {name: value for name, value in proposed.items() if name != "intervals"}
            without_timing["exercises"] = [
                {name: value for name, value in exercise.items() if name not in {"durationSeconds", "restSeconds"}}
                for exercise in proposed["exercises"]
            ]
            draft_key = str(uuid4())
            draft = await client.call_tool("draft_routine", {
                "base_revision": 1, "routine": without_timing, "idempotency_key": draft_key,
            })
            self.assertFalse(draft.is_error, draft.content)
            self.assertEqual(http.requests[-1], (
                "POST", "/api/v1/routine-drafts", {"baseRevision": 1, "routine": without_timing}, draft_key,
            ))
            draft_key = str(uuid4())
            schedule_date = "2027-01-03"
            dated = {"base_revision": 1, "routine": proposed, "idempotency_key": draft_key, "schedule_date": schedule_date}
            result = await client.call_tool("draft_routine", dated)
            self.assertFalse(result.is_error, result.content)
            self.assertEqual(result.structured_content, DRAFT)
            self.assertEqual(http.requests[-1], (
                "POST", "/api/v1/routine-drafts", {"baseRevision": 1, "routine": proposed, "scheduleDate": schedule_date}, draft_key,
            ))
            request_count = len(http.requests)
            misspelled = {key: value for key, value in dated.items() if key != "schedule_date"}
            self.assertTrue((await client.call_tool("draft_routine", {**misspelled, "scheduleDate": schedule_date})).is_error)
            for invalid in (None, True, 20270103, "2027-02-29", "2027-1-3", [schedule_date]):
                result = await client.call_tool("draft_routine", {**dated, "schedule_date": invalid})
                self.assertTrue(result.is_error, result.content)
            for invalid in (None, True, False, 0, 601, 37.0, 37.5, "37"):
                with self.subTest(duration=invalid):
                    rejected = {**proposed, "exercises": [{**proposed["exercises"][-1], "durationSeconds": invalid}]}
                    result = await client.call_tool("draft_routine", {
                        "base_revision": 1, "routine": rejected, "idempotency_key": str(uuid4()),
                    })
                    self.assertTrue(result.is_error, result.content)
            for invalid in (None, True, False, -1, 601, 0.0, 0.5, "0"):
                with self.subTest(rest=invalid):
                    rejected = {**proposed, "exercises": [{**proposed["exercises"][-1], "restSeconds": invalid}]}
                    result = await client.call_tool("draft_routine", {
                        "base_revision": 1, "routine": rejected, "idempotency_key": str(uuid4()),
                    })
                    self.assertTrue(result.is_error, result.content)
            for invalid in (None, {**INTERVALS, "workSeconds": True}, {**INTERVALS, "restSeconds": 601},
                            {**INTERVALS, "privateNote": PRIVATE_FIELD}):
                with self.subTest(intervals=invalid):
                    result = await client.call_tool("draft_routine", {
                        "base_revision": 1, "routine": {**proposed, "intervals": invalid}, "idempotency_key": str(uuid4()),
                    })
                    self.assertTrue(result.is_error, result.content)
            for invalid in (
                None, {**REP_RANGE, "minReps": True}, {**REP_RANGE, "minReps": 6.0},
                {**REP_RANGE, "maxReps": 100}, {**REP_RANGE, "maxReps": 5},
                {**REP_RANGE, "loadStep": 1}, {**REP_RANGE, "loadUnit": "kg"},
                {**LOAD_PROGRESSION, "loadStep": None}, {**LOAD_PROGRESSION, "loadUnit": "g"},
                {**LOAD_PROGRESSION, "loadStep": True}, {**LOAD_PROGRESSION, "loadStep": 0},
                {**LOAD_PROGRESSION, "loadStep": 2500.01}, {**LOAD_PROGRESSION, "loadStep": 0.290000000001},
                {**LOAD_PROGRESSION, "privateNote": PRIVATE_FIELD},
            ):
                with self.subTest(progression=invalid):
                    rejected = {**proposed, "exercises": [{**proposed["exercises"][0], "progression": invalid}]}
                    result = await client.call_tool("draft_routine", {
                        "base_revision": 1, "routine": rejected, "idempotency_key": str(uuid4()),
                    })
                    self.assertTrue(result.is_error, result.content)
            external = {"resistance": "external-load", "load": 0, "unit": "kg"}
            for invalid in (
                None, [], {}, "bodyweight", {"resistance": "band-0"}, {"resistance": "band-3", "load": 1},
                {"resistance": "external-load", "load": 0}, {"resistance": "external-load", "unit": "kg"},
                {**external, "load": True}, {**external, "load": "0"}, {**external, "missing": 1},
                {**external, "load": 2500.01}, {**external, "load": 0.001}, {**external, "unit": "g"},
            ):
                with self.subTest(target_resistance=invalid):
                    rejected = {**proposed, "exercises": [{**proposed["exercises"][0], "targetResistance": invalid}]}
                    result = await client.call_tool("draft_routine", {
                        "base_revision": 1, "routine": rejected, "idempotency_key": str(uuid4()),
                    })
                    self.assertTrue(result.is_error, result.content)
            invalid_targets = (
                None, [], {}, [None], [{"setNumber": 1, "reps": 2}] * 9,
                *([{"setNumber": ordinal, "reps": 4}] for ordinal in (None, True, 1.0, "1", 0, 3, 9)),
                [{"setNumber": 1}], [{"setNumber": 1, "reps": 0}], [{"setNumber": 1, "reps": None}],
                [{"setNumber": 1, "durationSeconds": 601}], [{"setNumber": 1, "durationSeconds": None}],
                [{"setNumber": 1, "targetResistance": None}], [{"setNumber": 1, "targetResistance": {"resistance": "band-0"}}],
                [{"setNumber": 1, "reps": 4, "note": PRIVATE_FIELD}],
                [{"setNumber": 1, "reps": 4}, {"setNumber": 1, "durationSeconds": 45}],
            )
            for invalid in invalid_targets:
                with self.subTest(set_targets=invalid):
                    exercise = {**proposed["exercises"][1], "setTargets": invalid}
                    result = await client.call_tool("draft_routine", {
                        "base_revision": 1, "routine": {**proposed, "exercises": [exercise]}, "idempotency_key": str(uuid4()),
                    })
                    self.assertTrue(result.is_error, result.content)
                    self.assertNotIn(PRIVATE_FIELD, result.content[0].text)
            self.assertEqual(len(http.requests), request_count)

            progress = await client.call_tool("get_weekly_progress", {"from_date": "2026-11-30", "weeks": 1})
            self.assertFalse(progress.is_error)
            self.assertEqual(progress.structured_content, {"items": [WEEK]})
            self.assertEqual(http.requests[-1][2], {"from": ["2026-11-30"], "weeks": ["1"]})

            inputs = {
                "date": "2026-11-30", "exercise_id": "test-pull-up", "reps": 5, "resistance": "external-load",
                "idempotency_key": str(uuid4()), "load": 17.5, "unit": "kg",
            }
            recorded = await client.call_tool("log_workout_set", inputs)
            self.assertFalse(recorded.is_error)
            self.assertEqual(recorded.structured_content, {
                "date": inputs["date"], "weekday": "monday", "exerciseId": "test-pull-up", "setNumber": 1,
                "reps": 5, "resistance": "external-load", "load": 17.5, "unit": "kg",
            })
            self.assertEqual(http.requests[-1][3], inputs["idempotency_key"])
            replayed = await client.call_tool("log_workout_set", inputs)
            self.assertEqual(replayed.structured_content, recorded.structured_content)
            self.assertEqual(len(http.writes), 1)
            conflict = await client.call_tool("log_workout_set", {**inputs, "reps": 6})
            self.assertTrue(conflict.is_error)
            self.assertIn("conflicts with an earlier request", conflict.content[0].text)
            self.assertNotIn(PRIVATE_FIELD, conflict.content[0].text)

            for resistance, load in (("bodyweight", 4.375), ("band-2", 0)):
                auxiliary = {**inputs, "resistance": resistance, "load": load, "idempotency_key": str(uuid4())}
                recorded_auxiliary = await client.call_tool("log_workout_set", auxiliary)
                self.assertFalse(recorded_auxiliary.is_error, recorded_auxiliary.content)
                self.assertEqual(recorded_auxiliary.structured_content,
                                 {**recorded.structured_content, "resistance": resistance, "load": load})
                repeated = await client.call_tool("log_workout_set", auxiliary)
                self.assertEqual(repeated.structured_content, recorded_auxiliary.structured_content)
            self.assertEqual(len(http.writes), 3)

            before = len(http.requests)
            for changes in ({"unit": None}, {"resistance": "bodyweight", "load": None}, {"resistance": "band-2", "unit": None},
                            {"resistance": "band-2", "load": False}, {"resistance": "band-2", "load": 2501},
                            {"resistance": "bodyweight", "unit": "grams"}):
                invalid = await client.call_tool("log_workout_set", {**inputs, **changes})
                self.assertTrue(invalid.is_error)
            for field in ("load", "unit"):
                incomplete = {key: value for key, value in inputs.items() if key != field}
                invalid = await client.call_tool("log_workout_set", {**incomplete, "resistance": "band-2"})
                self.assertTrue(invalid.is_error)
            self.assertEqual(len(http.requests), before)

            timed = {
                "date": inputs["date"], "exercise_id": "test-pull-up", "resistance": "bodyweight",
                "duration_seconds": 55, "distance_meters": 41.5, "side": "left", "idempotency_key": str(uuid4()),
            }
            measured = await client.call_tool("log_workout_set", timed)
            self.assertFalse(measured.is_error, measured.content)
            self.assertEqual(measured.structured_content, {
                "date": inputs["date"], "weekday": "monday", "exerciseId": "test-pull-up", "setNumber": 1,
                "resistance": "bodyweight", "durationSeconds": 55, "distanceMeters": 41.5, "side": "left",
            })
            self.assertEqual(http.requests[-1][2], {
                "date": inputs["date"], "exerciseId": "test-pull-up", "resistance": "bodyweight",
                "durationSeconds": 55, "distanceMeters": 41.5, "side": "left",
            })
            before_null_replay, omitted = len(http.writes), http.requests[-1]
            legacy = await client.call_tool("log_workout_set", {**timed, "load": None, "unit": None})
            self.assertFalse(legacy.is_error, legacy.content)
            self.assertEqual(legacy.structured_content, measured.structured_content)
            self.assertEqual(http.requests[-1], omitted)
            self.assertEqual(len(http.writes), before_null_replay)
            changed_side = await client.call_tool("log_workout_set", {**timed, "side": "right"})
            self.assertTrue(changed_side.is_error)
            self.assertIn("conflicts with an earlier request", changed_side.content[0].text)
            before = len(http.requests)
            for invalid_side in (None, "", "Left", "both", 1, True):
                with self.subTest(side=invalid_side):
                    invalid = await client.call_tool("log_workout_set", {**timed, "side": invalid_side})
                    self.assertTrue(invalid.is_error)
            missing = {key: value for key, value in timed.items() if key not in {"duration_seconds", "distance_meters"}}
            invalid = await client.call_tool("log_workout_set", missing)
            self.assertTrue(invalid.is_error)
            self.assertEqual(len(http.requests), before)

            day = await client.call_tool("get_workout_day", {"date": WORKOUT_DAY["date"]})
            self.assertFalse(day.is_error, day.content)
            self.assertEqual(day.structured_content, WORKOUT_DAY)
            self.assertEqual(http.requests[-1][:3], ("GET", "/api/v1/workout-day", {"date": [WORKOUT_DAY["date"]]}))
            opted_in = await client.call_tool("get_workout_day", {"date": WORKOUT_DAY["date"], "include_custom": True})
            self.assertFalse(opted_in.is_error, opted_in.content)
            self.assertEqual(http.requests[-1][:3], ("GET", "/api/v1/workout-day", {
                "date": [WORKOUT_DAY["date"]], "includeCustom": ["true"],
            }))
            before = len(http.requests)
            for invalid_input in ({"date": "2026-02-30"}, {"date": WORKOUT_DAY["date"], "include_custom": 1}):
                rejected = await client.call_tool("get_workout_day", invalid_input)
                self.assertTrue(rejected.is_error)
            self.assertEqual(len(http.requests), before)

            latest = await client.call_tool("list_workout_sessions", {})
            self.assertFalse(latest.is_error, latest.content)
            self.assertEqual(latest.structured_content, WORKOUT_SESSIONS)
            self.assertEqual(http.requests[-1][:3], ("GET", "/api/v1/workout-sessions", {}))
            listed = await client.call_tool("list_workout_sessions", {
                "from_date": WORKOUT_SESSIONS["from"], "through": WORKOUT_SESSIONS["through"], "include_custom": True,
            })
            self.assertFalse(listed.is_error, listed.content)
            self.assertEqual(listed.structured_content, WORKOUT_SESSIONS)
            self.assertEqual(http.requests[-1][:3], ("GET", "/api/v1/workout-sessions", {
                "from": [WORKOUT_SESSIONS["from"]], "through": [WORKOUT_SESSIONS["through"]], "includeCustom": ["true"],
            }))
            before = len(http.requests)
            for arguments in ({"through": "2026-02-30"}, {"from_date": None}, {"include_custom": 1}):
                rejected = await client.call_tool("list_workout_sessions", arguments)
                self.assertTrue(rejected.is_error)
            self.assertEqual(len(http.requests), before)
            mismatched = await client.call_tool("list_workout_sessions", {"through": "2026-11-29"})
            self.assertTrue(mismatched.is_error)
            self.assertNotIn(PRIVATE_FIELD, str(mismatched.content))

            planned = await client.call_tool("get_planned_workout", {})
            self.assertFalse(planned.is_error, planned.content)
            self.assertEqual(planned.structured_content, PLANNED)
            self.assertEqual(http.requests[-1][:3], ("GET", "/api/v1/planned-workout", {}))
            rest = await client.call_tool("get_planned_workout", {"date": PLANNED_REST["date"]})
            self.assertFalse(rest.is_error, rest.content)
            self.assertEqual(rest.structured_content, PLANNED_REST)
            self.assertEqual(http.requests[-1][:3], ("GET", "/api/v1/planned-workout", {"date": [PLANNED_REST["date"]]}))
            before = len(http.requests)
            for arguments in ({"date": "2026-02-30"}, {"date": None}):
                rejected = await client.call_tool("get_planned_workout", arguments)
                self.assertTrue(rejected.is_error)
            self.assertEqual(len(http.requests), before)
            mismatched = await client.call_tool("get_planned_workout", {"date": "2026-11-29"})
            self.assertTrue(mismatched.is_error)
            self.assertNotIn(PRIVATE_FIELD, str(mismatched.content))

            schedule_tool = tools["get_workout_schedule"]
            self.assertTrue(schedule_tool.annotations.read_only_hint)
            self.assertFalse(schedule_tool.input_schema["additionalProperties"])
            days_schema = schedule_tool.input_schema["properties"]["days"]
            self.assertEqual((days_schema["type"], days_schema["minimum"], days_schema["maximum"], days_schema["default"]),
                             ("integer", 1, 28, 7))
            schedule = await client.call_tool("get_workout_schedule", {"date": SCHEDULE["from"], "days": 2})
            self.assertFalse(schedule.is_error, schedule.content)
            self.assertEqual(schedule.structured_content, SCHEDULE)
            self.assertEqual(http.requests[-1][:3], ("GET", "/api/v1/workout-schedule", {"date": [SCHEDULE["from"]], "days": ["2"]}))
            before = len(http.requests)
            for arguments in ({"date": "2026-02-30"}, {"date": None}, {"days": 0}, {"days": 29}, {"days": True},
                              {"days": 7.0}, {"days": "7"}, {"unexpected": True}):
                rejected = await client.call_tool("get_workout_schedule", arguments)
                self.assertTrue(rejected.is_error, arguments)
            self.assertEqual(len(http.requests), before)
            for arguments in ({"days": 1}, {"date": "2026-12-01", "days": 1}):
                rejected = await client.call_tool("get_workout_schedule", arguments)
                self.assertTrue(rejected.is_error)
                self.assertNotIn(PRIVATE_FIELD, str(rejected.content))

            await self.exercise_training_week(client, tools["get_training_week"], http)

            [(weekday, [exercise])] = day.structured_content["slots"].items()
            location = {"date": day.structured_content["date"], "weekday": weekday, "exercise_id": exercise["exerciseId"]}
            lookup = await client.call_tool("get_workout_sets", location)
            self.assertFalse(lookup.is_error)
            self.assertEqual(lookup.structured_content, {**SET_LOCATION, "snapshot": SET_SNAPSHOT, "sets": [
                {**SET_LOCATION, "setNumber": 1, "resistance": "bodyweight", "reps": 5, "side": "left"},
            ]})
            self.assertEqual(http.requests[-1][2], {key: [value] for key, value in SET_LOCATION.items()})
            history_args = {"exercise_id": EXERCISE_HISTORY["exerciseId"]}
            history = await client.call_tool("get_exercise_history", history_args)
            self.assertFalse(history.is_error, history.content)
            self.assertEqual(history.structured_content, EXERCISE_HISTORY)
            self.assertEqual(http.requests[-1][:3], ("GET", "/api/v1/workout-history", {
                "exerciseId": [EXERCISE_HISTORY["exerciseId"]], "limit": ["8"],
            }))
            history = await client.call_tool("get_exercise_history", {
                **history_args, "through": EXERCISE_HISTORY["through"], "limit": 12,
                "side": "left", "include_custom": True,
            })
            self.assertFalse(history.is_error, history.content)
            self.assertEqual(history.structured_content, EXERCISE_HISTORY)
            self.assertEqual(http.requests[-1][:3], ("GET", "/api/v1/workout-history", {
                "exerciseId": [EXERCISE_HISTORY["exerciseId"]], "through": [EXERCISE_HISTORY["through"]],
                "limit": ["12"], "side": ["left"], "includeCustom": ["true"],
            }))
            empty = await client.call_tool("get_exercise_history", {**history_args, "side": "unlabelled"})
            self.assertFalse(empty.is_error, empty.content)
            self.assertEqual(empty.structured_content, {**EXERCISE_HISTORY, "sessions": []})
            self.assertEqual(http.requests[-1][2]["side"], ["unlabelled"])
            unavailable = await client.call_tool("get_exercise_history", {"exercise_id": "missing-fixture"})
            self.assertTrue(unavailable.is_error)
            self.assertNotIn(PRIVATE_FIELD, unavailable.content[0].text)
            before = len(http.requests)
            for invalid_input in ({"through": "2026-02-30"}, {"through": None}, {"limit": 0}, {"limit": 13},
                                  {"limit": True}, {"limit": "8"}, {"limit": None}, {"side": "unlabeled"},
                                  {"side": None}, {"include_custom": 1}, {"exercise_id": "bad/exercise"}):
                rejected = await client.call_tool("get_exercise_history", {**history_args, **invalid_input})
                self.assertTrue(rejected.is_error, rejected.content)
            self.assertEqual(len(http.requests), before)
            adjustments = await client.call_tool("get_workout_adjustments", {"date": ADJUSTMENTS["date"]})
            self.assertFalse(adjustments.is_error, adjustments.content)
            self.assertEqual(adjustments.structured_content, ADJUSTMENTS)
            self.assertEqual(http.requests[-1][:3], ("GET", "/api/v1/workout-adjustments", {"date": [ADJUSTMENTS["date"]]}))
            before = len(http.requests)
            invalid_date = await client.call_tool("get_workout_adjustments", {"date": "2026-02-30"})
            self.assertTrue(invalid_date.is_error)
            self.assertEqual(len(http.requests), before)
            replacement = {"resistance": "band-2", "durationSeconds": 37, "setType": "drop", "rpe": 8.5, "side": "right"}
            key = str(uuid4())
            correction = {**location, "set_number": 1, "snapshot": SET_SNAPSHOT, "replacement": replacement,
                          "idempotency_key": key}
            replaced = await client.call_tool("replace_workout_set", correction)
            self.assertFalse(replaced.is_error, replaced.content)
            self.assertEqual(replaced.structured_content, {**SET_LOCATION, "setNumber": 1, **replacement})
            self.assertEqual(http.requests[-1], ("POST", "/api/v1/workout-sets/corrections", {
                **SET_LOCATION, "setNumber": 1, "snapshot": SET_SNAPSHOT, "replacement": replacement,
            }, key))
            without_side = {field: value for field, value in replacement.items() if field != "side"}
            for replacement_input, expected_side in ((without_side, {"side": "left"}), ({**without_side, "side": None}, {})):
                result = await client.call_tool("replace_workout_set", {
                    **correction, "replacement": replacement_input, "idempotency_key": str(uuid4()),
                })
                self.assertFalse(result.is_error, result.content)
                self.assertEqual(http.requests[-1][2]["replacement"], replacement_input)
                self.assertEqual(result.structured_content, {**SET_LOCATION, "setNumber": 1, **without_side, **expected_side})
            saved_load = {"load": 3.5, "unit": "lb"}
            set_load = {"load": 0, "unit": "kg"}
            clear_load = {"load": None, "unit": None}
            http.correction_saved_load = saved_load
            try:
                for resistance in ("bodyweight", "band-2"):
                    for supplied, expected_load in (({}, saved_load), (set_load, set_load), (clear_load, {})):
                        replacement_input = {**replacement, "resistance": resistance, **supplied}
                        result = await client.call_tool("replace_workout_set", {
                            **correction, "replacement": replacement_input, "idempotency_key": str(uuid4()),
                        })
                        self.assertFalse(result.is_error, result.content)
                        self.assertEqual(http.requests[-1][2]["replacement"], replacement_input)
                        self.assertEqual(result.structured_content, {
                            **SET_LOCATION, "setNumber": 1, **replacement, "resistance": resistance, **expected_load,
                        })
            finally:
                http.correction_saved_load = {}
            external_load = {**replacement, "resistance": "external-load", "load": 12.5, "unit": "kg"}
            result = await client.call_tool("replace_workout_set", {
                **correction, "replacement": external_load, "idempotency_key": str(uuid4()),
            })
            self.assertFalse(result.is_error, result.content)
            self.assertEqual(http.requests[-1][2]["replacement"], external_load)
            self.assertEqual(result.structured_content, {**SET_LOCATION, "setNumber": 1, **external_load})
            before = len(http.requests)
            for invalid_replacement in (
                {**replacement, "setup": PRIVATE_FIELD}, {**replacement, "durationSeconds": None},
                {**replacement, "side": "both"}, {**replacement, "side": False},
                {"resistance": "band-2", "side": "left"}, {**replacement, "resistance": "external-load", "load": 2.5},
                {**replacement, "load": 2.5}, {**replacement, "unit": "kg"},
                {**replacement, "load": None}, {**replacement, "unit": None},
                {**replacement, "load": None, "unit": "kg"}, {**replacement, "load": 2.5, "unit": None},
                {**replacement, "load": False, "unit": "kg"}, {**replacement, "load": 2.5, "unit": "grams"},
                {**external_load, **clear_load}, {**external_load, "load": None},
            ):
                result = await client.call_tool("replace_workout_set", {**correction, "replacement": invalid_replacement})
                self.assertTrue(result.is_error, result.content)
            self.assertEqual(len(http.requests), before)

            await self.exercise_exact_custom_opt_in(client, http, location, correction)
            await self.exercise_set_removal_tool(client, tools["remove_workout_set"], http, location)

            added = [
                {"resistance": "band-1", "reps": 10, "side": "left", "setType": "warm-up", "load": 0, "unit": "lb"},
                {"resistance": "external-load", "reps": 8, "load": 12.5, "unit": "kg", "side": "right", "rir": 1},
            ]
            key = str(uuid4())
            batch = {**location, "snapshot": SET_SNAPSHOT, "sets": added, "idempotency_key": key}
            appended = await client.call_tool("log_workout_sets", batch)
            self.assertFalse(appended.is_error, appended.content)
            self.assertEqual(appended.structured_content, {**SET_LOCATION, "sets": [
                {**SET_LOCATION, **item, "setNumber": number} for number, item in enumerate(added, 2)
            ]})
            expected_request = ("POST", "/api/v1/workout-sets/batches", {
                **SET_LOCATION, "snapshot": SET_SNAPSHOT, "sets": added,
            }, key)
            self.assertEqual(http.requests[-1], expected_request)
            replay = await client.call_tool("log_workout_sets", batch)
            self.assertEqual(replay.structured_content, appended.structured_content)
            self.assertEqual(http.requests[-1], expected_request)
            before = len(http.requests)
            for invalid in (
                [], added * 5, [added[0], {"resistance": "band-1"}],
                [added[0], {**added[1], "side": None}], [added[0], {**added[1], "setup": PRIVATE_FIELD}],
                [{**added[0], "load": -1}], [{**added[1], "resistance": "bodyweight", **clear_load}],
                [{name: value for name, value in added[0].items() if name != "unit"}], [{**added[1], **clear_load}],
            ):
                result = await client.call_tool("log_workout_sets", {**batch, "sets": invalid})
                self.assertTrue(result.is_error, result.content)
            self.assertEqual(len(http.requests), before)

            await self.exercise_progress_tool(client, tools["get_exercise_progress"], http)
            await self.exercise_muscle_progress_tool(client, tools["get_muscle_progress"], http)
            active_tool = tools["get_active_workout"]
            self.assertTrue(active_tool.annotations.read_only_hint)
            self.assertFalse(active_tool.input_schema["additionalProperties"])
            active = await client.call_tool("get_active_workout", {})
            self.assertFalse(active.is_error, active.content)
            self.assertEqual(active.structured_content, ACTIVE_SAMPLE)
            self.assertEqual(http.requests[-1][:3], ("GET", "/api/v1/active-workout", {}))
            before = len(http.requests)
            rejected = await client.call_tool("get_active_workout", {"date": "2026-12-01"})
            self.assertTrue(rejected.is_error)
            self.assertEqual(len(http.requests), before)
            http.active_workout_reply = {**ACTIVE_SAMPLE, "active": None}
            empty = await client.call_tool("get_active_workout", {})
            self.assertEqual(empty.structured_content, http.active_workout_reply)
            http.active_workout_reply = {**ACTIVE_SAMPLE, "active": {**ACTIVE_SAMPLE["active"], "status": "finished"}}
            invalid = await client.call_tool("get_active_workout", {})
            self.assertTrue(invalid.is_error)
            self.assertNotIn(PRIVATE_FIELD, str(invalid.content))
            await self.exercise_workout_timer_tools(client, tools, http)
            await self.exercise_workout_duration_tool(client, tools["get_workout_duration"], http)
            await self.exercise_food_tools(client, tools, http)
            await self.exercise_body_measurement_tools(client, tools, http)
            await self.exercise_supplemental_tools(client, tools, http)

    async def exercise_workout_timer_tools(self, client, tools, http):
        read = tools["get_workout_timer"]
        write = tools["change_workout_timer"]
        self.assertTrue(read.annotations.read_only_hint)
        self.assertFalse(read.annotations.destructive_hint)
        self.assertFalse(read.annotations.open_world_hint)
        self.assertFalse(write.annotations.read_only_hint)
        self.assertTrue(write.annotations.destructive_hint)
        self.assertTrue(write.annotations.idempotent_hint)
        self.assertFalse(write.annotations.open_world_hint)
        for tool in (read, write):
            self.assertFalse(tool.input_schema["additionalProperties"])
        self.assertEqual(set(write.input_schema["required"]), {"change", "idempotency_key"})
        input_shape = write.input_schema["properties"]["change"]
        self.assertEqual(input_shape["discriminator"]["propertyName"], "action")
        self.assertEqual(set(input_shape["discriminator"]["mapping"]), {"start", "pause", "resume", "finish"})

        get = await client.call_tool(read.name, {})
        self.assertFalse(get.is_error, get.content)
        self.assertEqual(get.structured_content, TIMER_SAMPLE)
        self.assertEqual(http.requests[-1][:3], ("GET", "/api/v1/workout-timer", {}))
        http.timer_read_reply = {**TIMER_SAMPLE, "active": None}
        self.assertEqual((await client.call_tool(read.name, {})).structured_content, http.timer_read_reply)
        for invalid in (
            {**TIMER_SAMPLE, "active": {**TIMER_SAMPLE["active"], "status": "finished"}},
            {**TIMER_SAMPLE, "active": {**TIMER_SAMPLE["active"], "revision": True}},
            {**TIMER_SAMPLE, "active": {**TIMER_SAMPLE["active"], "notes": PRIVATE_FIELD}},
            {**TIMER_SAMPLE, "health": PRIVATE_FIELD},
        ):
            http.timer_read_reply = invalid
            result = await client.call_tool(read.name, {})
            self.assertTrue(result.is_error)
            self.assertIsNone(result.structured_content)
            self.assertNotIn(PRIVATE_FIELD, str(result.content))
        http.timer_read_reply = TIMER_SAMPLE

        key = uuid4()
        start = {"action": "start", "date": TIMER_SAMPLE["today"], "slot": "monday"}
        paused = {"action": "pause", "id": key.hex, "revision": 1}
        args = {"change": start, "idempotency_key": str(key).upper()}
        before = len(http.requests)
        self.assertTrue((await client.call_tool(read.name, {"id": key.hex})).is_error)
        for invalid in (
            {},
            {**args, "secret": PRIVATE_FIELD},
            {**args, "change": PRIVATE_FIELD},
            {**args, "change": json.dumps(start)},
            {**args, "change": {**start, "action": "delete"}},
            {**args, "change": {**start, "date": "2026-02-29"}},
            {**args, "change": {**start, "slot": "tue"}},
            {**args, "change": {**start, "id": key.hex}},
            {**args, "change": {**paused, "slot": "monday"}},
            {**args, "change": {**paused, "id": "Z" * 32}},
            {**args, "change": {**paused, "revision": "1"}},
            {**args, "change": {**paused, "revision": True}},
            {**args, "change": {**paused, "revision": 0}},
            {**args, "change": {**paused, "revision": 2 ** 53}},
            {**args, "idempotency_key": PRIVATE_FIELD},
        ):
            result = await client.call_tool(write.name, invalid)
            self.assertTrue(result.is_error, result.content)
            self.assertNotIn(PRIVATE_FIELD, str(result.content))
        self.assertEqual(len(http.requests), before)

        def action_request(change):
            return {"change": change, "idempotency_key": str(uuid4())}

        receipt = await client.call_tool(write.name, args)
        self.assertFalse(receipt.is_error, receipt.content)
        self.assertEqual(receipt.structured_content, {
            "action": "start", "serverNow": TIMER_SAMPLE["serverNow"], "timer": {
                "id": key.hex, "date": start["date"], "slot": start["slot"],
                "revision": 1, "status": "running", "elapsedSeconds": 0,
            },
        })
        self.assertEqual(http.requests[-1], ("POST", TIMER_ACTION_PATH, start, str(key)))
        for action, status, revision in (("pause", "paused", 1), ("resume", "running", 2), ("finish", "finished", 3)):
            change = {"action": action, "id": key.hex, "revision": revision}
            arguments = action_request(change)
            result = await client.call_tool(write.name, arguments)
            self.assertFalse(result.is_error, result.content)
            self.assertEqual(result.structured_content["action"], action)
            self.assertEqual(result.structured_content["timer"], {
                **TIMER_SAMPLE["active"], "id": key.hex, "revision": revision + 1, "status": status,
            })
            self.assertEqual(http.requests[-1], ("POST", TIMER_ACTION_PATH, change, arguments["idempotency_key"]))
        replay = await client.call_tool(write.name, args)
        self.assertEqual(replay.structured_content, receipt.structured_content)
        self.assertEqual(http.requests[-1], ("POST", TIMER_ACTION_PATH, start, str(key)))
        self.assertEqual(len(http.timer_writes), 4)

        result = await client.call_tool(write.name, {**args, "change": {**start, "slot": "sunday"}})
        self.assertTrue(result.is_error)
        self.assertIn("Read the current timer", result.content[0].text)
        self.assertNotIn(PRIVATE_FIELD, str(result.content))
        http.status = 403
        for tool, arguments in ((read, {}), (write, args)):
            result = await client.call_tool(tool.name, arguments)
            self.assertTrue(result.is_error)
            self.assertIn("outside the agent credential’s permissions", result.content[0].text)
            self.assertNotIn(PRIVATE_FIELD, str(result.content))
        http.status = None

        actual = receipt.structured_content
        timer = actual["timer"]
        for invalid in (
            {**actual, "action": "pause"},
            {**actual, "timer": {**timer, "id": "b" * 32}},
            {**actual, "timer": {**timer, "status": "paused"}},
            {**actual, "timer": {**timer, "revision": 2}},
            {**actual, "timer": {**timer, "slot": "tuesday"}},
            {**actual, "timer": {**timer, "date": "2026-12-01"}},
            {**actual, "timer": {**timer, "elapsedSeconds": -1}},
            {**actual, "timer": {**timer, "source": PRIVATE_FIELD}},
            {**actual, "extra": PRIVATE_FIELD},
        ):
            http.timer_write_reply = invalid
            result = await client.call_tool(write.name, args)
            self.assertTrue(result.is_error)
            self.assertIsNone(result.structured_content)
            self.assertIn("unexpected response", result.content[0].text)
            self.assertNotIn(PRIVATE_FIELD, str(result.content))
        http.timer_write_reply = None
        http.timer_write_status = 201
        self.assertTrue((await client.call_tool(write.name, args)).is_error)

    async def exercise_workout_duration_tool(self, client, tool, http):
        self.assertTrue(tool.annotations.read_only_hint)
        self.assertFalse(tool.annotations.destructive_hint)
        self.assertFalse(tool.annotations.open_world_hint)
        self.assertFalse(tool.input_schema["additionalProperties"])
        self.assertNotIn("required", tool.input_schema)
        windows = tool.input_schema["properties"]["weeks"]
        self.assertEqual((windows["type"], windows["enum"], windows["default"]), ("integer", [4, 8, 12, 26], 4))

        calls = (
            ({}, DURATION_CURRENT_WEEK, 4, {"weeks": ["4"]}),
            ({"week": None}, DURATION_CURRENT_WEEK, 4, {"weeks": ["4"]}),
            ({"week": "2026-11-09", "weeks": 12}, "2026-11-09", 12, {"week": ["2026-11-09"], "weeks": ["12"]}),
            ({"week": "2026-12-07", "weeks": 8}, "2026-12-07", 8, {"week": ["2026-12-07"], "weeks": ["8"]}),
            ({"week": "1900-12-31", "weeks": 26}, "1900-12-31", 26, {"week": ["1900-12-31"], "weeks": ["26"]}),
        )
        for arguments, requested, weeks, query in calls:
            with self.subTest(duration_arguments=arguments):
                result = await client.call_tool(tool.name, arguments)
                self.assertFalse(result.is_error, result.content)
                self.assertEqual(result.structured_content, workout_duration_report(requested, weeks))
                self.assertEqual(http.requests[-1][:3], ("GET", "/api/v1/progress/workout-duration", query))
                self.assertNotIn(PRIVATE_FIELD, result.content[0].text)

        before = len(http.requests)
        for invalid in (
            {"weeks": 4.0}, {"weeks": True}, {"weeks": None}, {"weeks": "4"}, {"weeks": 16},
            {"week": "2026-12-02"}, {"week": "2026-02-30"}, {"week": "1900-12-24"}, {"include_custom": True},
        ):
            with self.subTest(invalid_duration_arguments=invalid):
                result = await client.call_tool(tool.name, invalid)
                self.assertTrue(result.is_error, result.content)
        self.assertEqual(len(http.requests), before)

        try:
            http.status = 403
            denied = await client.call_tool(tool.name, {})
            self.assertTrue(denied.is_error, denied.content)
            self.assertIn("credential’s permissions", denied.content[0].text)
            self.assertNotIn(PRIVATE_FIELD, denied.content[0].text)
        finally:
            http.status = None

        report = workout_duration_report(DURATION_CURRENT_WEEK, 4)
        try:
            for invalid in ({"week": "2026-12-07"}, {"weeks": report["weeks"][:-1]},
                            {"daily": [{"date": DURATION_TODAY, "seconds": PRIVATE_FIELD, "sessions": 1}]}):
                http.workout_duration_reply = {**report, **invalid}
                rejected = await client.call_tool(tool.name, {})
                self.assertTrue(rejected.is_error, rejected.content)
                self.assertIn("unexpected response", rejected.content[0].text)
                self.assertNotIn(PRIVATE_FIELD, rejected.content[0].text)
        finally:
            http.workout_duration_reply = None

    async def exercise_progress_tool(self, client, tool, http):
        self.assertTrue(tool.annotations.read_only_hint)
        self.assertFalse(tool.annotations.destructive_hint)
        self.assertEqual(tool.input_schema["required"], ["exercise_id"])
        inputs = tool.input_schema["properties"]
        self.assertEqual(inputs["side"]["enum"], ["left", "right", "unlabelled"])
        for field, bounds in {"weeks": (1, 16, 8), "offset": (0, 6272, 0), "limit": (1, 24, 12)}.items():
            self.assertEqual(tuple(inputs[field][key] for key in ("minimum", "maximum", "default")), bounds)
        self.assertEqual(inputs["revision"]["maximum"], 9_007_199_254_740_991)
        output = tool.output_schema
        self.assertEqual(output["properties"]["weekStarts"]["maxItems"], 16)
        self.assertEqual(output["properties"]["items"]["maxItems"], 24)
        self.assertNotIn("setup", output["$defs"]["ExerciseProgressGroup"]["properties"])
        self.assertNotIn("reps", output["$defs"]["ExerciseProgressWeek"]["required"])

        route = "/api/v1/progress/exercise"
        arguments = {"exercise_id": PROGRESS_WINDOW["exerciseId"]}
        default = await client.call_tool(tool.name, arguments)
        self.assertFalse(default.is_error, default.content)
        self.assertEqual(default.structured_content, {**PROGRESS_WINDOW, "items": PROGRESS_GROUPS, "nextOffset": None})
        self.assertNotIn(PRIVATE_FIELD, default.content[0].text)
        self.assertEqual(http.requests[-1][:3], ("GET", route, {
            "exerciseId": [arguments["exercise_id"]], "weeks": ["8"], "offset": ["0"], "limit": ["12"],
        }))

        filters = {**arguments, "through": PROGRESS_WINDOW["through"], "weeks": 2,
                   "side": "unlabelled", "include_custom": True, "limit": 1}
        first = await client.call_tool(tool.name, filters)
        self.assertFalse(first.is_error, first.content)
        self.assertEqual(first.structured_content, {**PROGRESS_WINDOW, "items": [PROGRESS_GROUPS[0]], "nextOffset": 1})
        follow = {**filters, "offset": first.structured_content["nextOffset"], "revision": first.structured_content["revision"]}
        second = await client.call_tool(tool.name, follow)
        self.assertFalse(second.is_error, second.content)
        self.assertEqual(second.structured_content,
                         {**PROGRESS_WINDOW, "items": [{**PROGRESS_GROUPS[2], "group": 2}], "nextOffset": None})
        self.assertEqual(http.requests[-1][:3], ("GET", route, {
            "exerciseId": [arguments["exercise_id"]], "through": [PROGRESS_WINDOW["through"]], "weeks": ["2"],
            "side": ["unlabelled"], "includeCustom": ["true"], "offset": ["1"], "limit": ["1"], "revision": ["4"],
        }))
        empty = await client.call_tool(tool.name, {**arguments, "side": "right"})
        self.assertFalse(empty.is_error, empty.content)
        self.assertEqual(empty.structured_content, {**PROGRESS_WINDOW, "items": [], "nextOffset": None})
        edge = await client.call_tool(tool.name, {**arguments, "weeks": 1, "through": "1901-01-01",
                                                 "offset": 6272, "limit": 24, "revision": 0})
        self.assertFalse(edge.is_error, edge.content)
        self.assertEqual(edge.structured_content, {**PROGRESS_WINDOW, "through": "1901-01-01", "revision": 0,
                                                  "weekStarts": ["1900-12-31"], "items": [], "nextOffset": None})
        self.assertEqual(http.requests[-1][2]["revision"], ["0"])

        before = len(http.requests)
        for invalid in (
            {"exercise_id": "bad/exercise"}, {"through": "2026-02-30"}, {"through": None},
            {"weeks": 0}, {"weeks": 17}, {"weeks": 8.0}, {"weeks": "8"}, {"weeks": True},
            {"side": "unlabeled"}, {"side": None}, {"include_custom": 1}, {"include_custom": None},
            {"offset": -1}, {"offset": 6273}, {"offset": 1.0}, {"offset": True},
            {"limit": 0}, {"limit": 25}, {"limit": False}, {"limit": 12.0},
            {"revision": -1}, {"revision": 9_007_199_254_740_992}, {"revision": True}, {"revision": None},
            {"offset": 1}, {"offset": 1, "through": PROGRESS_WINDOW["through"]}, {"offset": 1, "revision": 0},
        ):
            with self.subTest(progress_arguments=invalid):
                refused = await client.call_tool(tool.name, {**arguments, **invalid})
                self.assertTrue(refused.is_error, refused.content)
        self.assertEqual(len(http.requests), before)

        group = PROGRESS_GROUPS[0]
        point = group["weeks"][0]
        valid = {**PROGRESS_WINDOW, "items": [group], "nextOffset": None}
        invalid_groups = [{**group, **invalid} for invalid in (
            {"group": 0}, {"group": 6273}, {"group": True}, {"load": None},
            {"resistance": "cable"}, {"side": "unknown"}, {"unit": "lbs"}, {"weeks": []}, {"weeks": [point] * 17},
        )] + [{name: value for name, value in group.items() if name != "unit"},
              {**PROGRESS_GROUPS[1], "group": 1, "resistance": "external-load"}]
        invalid_weeks = [{**point, **invalid} for invalid in (
            {"weekStart": "2026-11-16"}, {"sets": 0}, {"sets": 393}, {"reps": None}, {"reps": {"total": 10.5, "sets": 1}},
            {"reps": {"total": 10, "sets": 4}}, {"durationSeconds": {"total": 1.0, "sets": 1}},
            {"distanceMeters": {"total": 0, "sets": 1}}, {"distanceMeters": {"total": float("nan"), "sets": 1}},
        )] + [{"weekStart": point["weekStart"], "sets": 3}]
        invalid_replies = [{"items": [item]} for item in invalid_groups]
        invalid_replies.extend({"items": [{**group, "weeks": [week]}]} for week in invalid_weeks)
        invalid_replies.extend([
            {"weekStarts": list(reversed(PROGRESS_WINDOW["weekStarts"]))}, {"weekStarts": ["2026-02-30"]},
            {"weekStarts": []}, {"weekStarts": ["2026-12-01"]}, {"weekStarts": ["2026-11-16", "2026-11-30"]},
            {"weekStarts": ["2026-12-07"]}, {"weekStarts": ["2026-11-23"] * 17}, {"items": [group] * 25}, {"items": [group, group]},
            {"nextOffset": 0}, {"nextOffset": 12},
            {"revision": -1}, {"nextOffset": 6273}, {"nextOffset": True}, {"exerciseId": "another-exercise"},
        ])
        for invalid in invalid_replies:
            with self.subTest(progress_response=invalid):
                http.exercise_progress_reply = {**valid, **invalid, "privateOwnerNote": PRIVATE_FIELD}
                result = await client.call_tool(tool.name, arguments)
                self.assertTrue(result.is_error, result.content)
                self.assertNotIn(PRIVATE_FIELD, result.content[0].text)
        http.exercise_progress_reply = valid
        for filters in ({"side": "left"}, {"through": "2026-12-03"}, {"revision": 3}, {"weeks": 1}):
            result = await client.call_tool(tool.name, {**arguments, **filters})
            self.assertTrue(result.is_error, result.content)
        http.exercise_progress_reply = None
        http.status = 409
        try:
            stale = await client.call_tool(tool.name, follow)
            self.assertTrue(stale.is_error, stale.content)
            self.assertIn("Restart the exercise progress request at offset zero.", stale.content[0].text)
            self.assertNotIn(PRIVATE_FIELD, stale.content[0].text)
        finally:
            http.status = None

    async def exercise_muscle_progress_tool(self, client, tool, http):
        self.assertTrue(tool.annotations.read_only_hint)
        self.assertFalse(tool.annotations.destructive_hint)
        self.assertFalse(tool.annotations.open_world_hint)
        self.assertFalse(tool.input_schema["additionalProperties"])
        self.assertNotIn("required", tool.input_schema)
        self.assertFalse(tool.input_schema["properties"]["include_custom"]["default"])
        self.assertFalse(tool.input_schema["properties"]["include_targets"]["default"])
        self.assertFalse(tool.output_schema["additionalProperties"])
        self.assertNotIn("targets", tool.output_schema["required"])
        self.assertFalse(tool.output_schema["$defs"]["MuscleProgressWeek"]["additionalProperties"])
        self.assertFalse(tool.output_schema["$defs"]["MuscleWorkSets"]["additionalProperties"])

        route = "/api/v1/progress/muscles"
        default = await client.call_tool(tool.name, {})
        self.assertFalse(default.is_error, default.content)
        self.assertEqual(default.structured_content, MUSCLE_PROGRESS)
        self.assertEqual(http.requests[-1][:3], ("GET", route, {}))

        current = await client.call_tool(tool.name, {
            "date": MUSCLE_PROGRESS["date"], "include_custom": True, "include_targets": True,
        })
        self.assertFalse(current.is_error, current.content)
        self.assertEqual(current.structured_content, {**MUSCLE_PROGRESS, "targets": {"abdominals": 6}})
        self.assertEqual(http.requests[-1][:3], ("GET", route, {
            "date": [MUSCLE_PROGRESS["date"]], "includeCustom": ["true"], "includeTargets": ["true"],
        }))

        historical = await client.call_tool(tool.name, {"date": HISTORICAL_MUSCLE_PROGRESS["date"], "include_targets": True})
        self.assertFalse(historical.is_error, historical.content)
        self.assertEqual(historical.structured_content, HISTORICAL_MUSCLE_PROGRESS)
        self.assertEqual(http.requests[-1][:3], ("GET", route, {
            "date": [HISTORICAL_MUSCLE_PROGRESS["date"]], "includeTargets": ["true"],
        }))

        before = len(http.requests)
        for invalid in ({"date": "2026-02-31"}, {"date": None}, {"include_custom": "true"},
                        {"include_targets": 1}, {"includeTargets": True}):
            with self.subTest(muscle_arguments=invalid):
                result = await client.call_tool(tool.name, invalid)
                self.assertTrue(result.is_error, result.content)
        self.assertEqual(len(http.requests), before)

        current_week = MUSCLE_PROGRESS["current"]
        forbidden = {"targets": {"abdominals": 6}}
        malformed_weeks = (
            {"weekEnd": "2026-12-08"}, {"totalWorkSets": True}, {"classifiedSets": 4},
            {"byMuscle": [{"muscle": "abdominals", "sets": 1}]},
            {"byMuscle": [{"muscle": "abdominals", "sets": 4}]},
            {"byMuscle": [{"muscle": "abdominals", "sets": 3}] * 2},
            {"byMuscle": [{"muscle": PRIVATE_FIELD, "sets": 3}]},
            {"byMuscle": [{"muscle": "abdominals", "sets": 3, "setNotes": PRIVATE_FIELD}]},
            {"exercises": [{"name": PRIVATE_FIELD}]},
        )
        invalid_replies = [forbidden, {"privateNote": PRIVATE_FIELD}, {"timezone": f"Europe/{PRIVATE_FIELD}"}]
        invalid_replies.extend({"current": {**current_week, **invalid}} for invalid in malformed_weeks)
        for invalid in invalid_replies:
            with self.subTest(muscle_response=invalid):
                http.muscle_progress_reply = {**MUSCLE_PROGRESS, **invalid}
                result = await client.call_tool(tool.name, {})
                self.assertTrue(result.is_error, result.content)
                self.assertIn("unexpected response", result.content[0].text)
                self.assertNotIn(PRIVATE_FIELD, result.content[0].text)

        http.muscle_progress_reply = MUSCLE_PROGRESS
        mismatched = await client.call_tool(tool.name, {"date": "2026-12-01"})
        self.assertTrue(mismatched.is_error, mismatched.content)
        for invalid_targets in ({"abdominals": 0}, {"abdominals": 1000}, {"abdominals": "6"}, {"unknown": 6}, None):
            with self.subTest(muscle_targets=invalid_targets):
                http.muscle_progress_reply = {**MUSCLE_PROGRESS, "targets": invalid_targets}
                result = await client.call_tool(tool.name, {"include_targets": True})
                self.assertTrue(result.is_error, result.content)

        http.muscle_progress_reply = {**MUSCLE_PROGRESS, "targets": {}}
        empty_targets = await client.call_tool(tool.name, {"include_targets": True})
        self.assertFalse(empty_targets.is_error, empty_targets.content)
        self.assertEqual(empty_targets.structured_content["targets"], {})
        http.muscle_progress_reply = None

        http.status = 403
        try:
            refused = await client.call_tool(tool.name, {"include_targets": True})
            self.assertTrue(refused.is_error, refused.content)
            self.assertIn("credential’s permissions", refused.content[0].text)
            self.assertNotIn(PRIVATE_FIELD, refused.content[0].text)
        finally:
            http.status = None

    async def exercise_exact_custom_opt_in(self, client, http, location, correction):
        routes = (
            ("get_workout_sets", "GET", "/api/v1/workout-sets/by-exercise", location,
             {field: [value] for field, value in SET_LOCATION.items()}),
            ("get_workout_adjustments", "GET", "/api/v1/workout-adjustments",
             {"date": ADJUSTMENTS["date"]}, {"date": [ADJUSTMENTS["date"]]}),
            ("replace_workout_set", "POST", "/api/v1/workout-sets/corrections", correction,
             {**SET_LOCATION, "setNumber": correction["set_number"], "snapshot": correction["snapshot"],
              "replacement": correction["replacement"]}),
        )
        for name, method, path, arguments, original_wire in routes:
            for include_custom in (False, True):
                with self.subTest(custom_scope_tool=name, include_custom=include_custom):
                    params = {**arguments, "include_custom": include_custom}
                    if method == "POST":
                        params["idempotency_key"] = str(uuid4())
                    result = await client.call_tool(name, params)
                    self.assertFalse(result.is_error, result.content)
                    expected = {**original_wire}
                    if include_custom:
                        expected["includeCustom"] = ["true"] if method == "GET" else True
                    self.assertEqual(http.requests[-1][:3], (method, path, expected))
                    if method == "POST":
                        self.assertEqual(http.requests[-1][3], params["idempotency_key"])
                    self.assertNotIn(PRIVATE_FIELD, result.content[0].text)

            before = len(http.requests)
            for invalid in ("true", "false", 1, 0, None, [], {}):
                with self.subTest(custom_scope_tool=name, invalid_flag=invalid):
                    result = await client.call_tool(name, {**arguments, "include_custom": invalid})
                    self.assertTrue(result.is_error, result.content)
            self.assertEqual(len(http.requests), before)

    async def exercise_set_removal_tool(self, client, tool, http, location):
        self.assertTrue(tool.annotations.destructive_hint)
        self.assertTrue(tool.annotations.idempotent_hint)
        self.assertFalse(tool.annotations.read_only_hint)
        self.assertFalse(tool.annotations.open_world_hint)
        schema = tool.input_schema
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(set(schema["required"]), {
            "date", "weekday", "exercise_id", "set_number", "snapshot", "idempotency_key",
        })
        include_custom = schema["properties"]["include_custom"]
        self.assertEqual((include_custom["type"], include_custom["default"]), ("boolean", False))
        remaining = tool.output_schema["properties"]["remainingSets"]
        self.assertEqual((remaining["type"], remaining["minimum"], remaining["maximum"]), ("integer", 0, 7))

        removal = {**location, "set_number": 1, "snapshot": SET_SNAPSHOT, "idempotency_key": str(uuid4())}
        request = {**SET_LOCATION, "setNumber": 1, "snapshot": SET_SNAPSHOT}
        receipt = {**SET_LOCATION, "setNumber": 1, "remainingSets": 0}
        path = "/api/v1/workout-sets/removals"
        for arguments in (removal, {**removal, "include_custom": False}):
            removed = await client.call_tool(tool.name, arguments)
            self.assertFalse(removed.is_error, removed.content)
            self.assertEqual(removed.structured_content, receipt)
            self.assertEqual(http.requests[-1], ("POST", path, request, removal["idempotency_key"]))
            self.assertNotIn(PRIVATE_FIELD, removed.content[0].text)

        key = str(uuid4())
        custom = await client.call_tool(tool.name, {**removal, "include_custom": True, "idempotency_key": key})
        self.assertFalse(custom.is_error, custom.content)
        self.assertEqual(http.requests[-1], ("POST", path, {**request, "includeCustom": True}, key))
        self.assertEqual(custom.structured_content, receipt)

        before = len(http.requests)
        for invalid in (
            {"set_number": 0}, {"set_number": 9}, {"set_number": True}, {"snapshot": "z" * 64},
            {"snapshot": ""}, {"idempotency_key": "missing"}, {"date": "2026-02-30"},
            {"include_custom": None}, {"include_custom": "true"}, {"replacement": {}},
        ):
            with self.subTest(invalid_removal=invalid):
                result = await client.call_tool(tool.name, {**removal, **invalid})
                self.assertTrue(result.is_error, result.content)
        self.assertEqual(len(http.requests), before)

        try:
            for status, message in ((409, "Read the saved sets again"), (403, "credential’s permissions"),
                                    (404, "requested record or agent API route is unavailable")):
                http.status = status
                result = await client.call_tool(tool.name, removal)
                self.assertTrue(result.is_error, result.content)
                self.assertIn(message, result.content[0].text)
                self.assertNotIn(PRIVATE_FIELD, result.content[0].text)
        finally:
            http.status = None

        try:
            for invalid in ({"setNumber": 2}, {"exerciseId": "unexpected"}, {"remainingSets": 8}, {"remainingSets": True}):
                http.removal_reply = {**receipt, **invalid}
                result = await client.call_tool(tool.name, removal)
                self.assertTrue(result.is_error, result.content)
                self.assertIn("returned an unexpected response", result.content[0].text)
                self.assertNotIn(PRIVATE_FIELD, result.content[0].text)
        finally:
            http.removal_reply = None

    async def exercise_food_tools(self, client, tools, http):
        read = tools["get_food_habits"]
        write = tools["log_food_habits"]
        self.assertTrue(read.annotations.read_only_hint)
        self.assertTrue(write.annotations.destructive_hint)
        self.assertTrue(write.annotations.idempotent_hint)
        for tool in (read, write):
            self.assertFalse(tool.input_schema["additionalProperties"])
            self.assertFalse(tool.output_schema["additionalProperties"])
            self.assertEqual(tool.output_schema["required"], ["date"])
            for name in ("proteinMeals", "produceMeals"):
                count = tool.output_schema["properties"][name]
                self.assertEqual((count["type"], count["minimum"], count["maximum"]), ("integer", 0, 3))
        schema = write.input_schema
        self.assertEqual(set(schema["required"]), {"date", "idempotency_key", "expected"})
        self.assertEqual(schema["anyOf"], [{"required": ["produce_meals"]}, {"required": ["protein_meals"]}])
        self.assertEqual(schema["properties"]["idempotency_key"]["format"], "uuid")
        for name in ("protein_meals", "produce_meals"):
            count = schema["properties"][name]
            self.assertEqual((count["type"], count["minimum"], count["maximum"]), ("integer", 0, 3))
        expected_schema = schema["$defs"]["FoodHabitExpectations"]
        self.assertFalse(expected_schema["additionalProperties"])
        self.assertEqual(expected_schema["minProperties"], 1)
        self.assertEqual(set(expected_schema["properties"]), {"proteinMeals", "produceMeals"})
        for name in ("proteinMeals", "produceMeals"):
            self.assertIn({"type": "null"}, expected_schema["properties"][name]["anyOf"])

        date = FOOD_DAY["date"]
        food = await client.call_tool(read.name, {"date": date})
        self.assertFalse(food.is_error, food.content)
        self.assertEqual(food.structured_content, FOOD_DAY)
        self.assertEqual(http.requests[-1][:3], ("GET", "/api/v1/food-habits", {"date": [date]}))
        empty = await client.call_tool(read.name, {"date": "2026-12-02"})
        self.assertFalse(empty.is_error, empty.content)
        self.assertEqual(empty.structured_content, {"date": "2026-12-02"})

        key = str(uuid4())
        update = {"date": date, "idempotency_key": key, "expected": {"proteinMeals": None}, "protein_meals": 0}
        for _ in range(2):
            logged = await client.call_tool(write.name, update)
            self.assertFalse(logged.is_error, logged.content)
            self.assertEqual(logged.structured_content, FOOD_DAY)
            self.assertEqual(http.requests[-1], ("POST", "/api/v1/food-habits/updates", {
                "date": date, "expected": {"proteinMeals": None}, "proteinMeals": 0,
            }, key))
            self.assertNotIn("produceMeals", logged.content[0].text)
            self.assertNotIn(PRIVATE_FIELD, logged.content[0].text)
        self.assertEqual(len(http.food_writes), 1)
        conflict = await client.call_tool(write.name, {**update, "protein_meals": 1})
        self.assertTrue(conflict.is_error, conflict.content)
        self.assertIn("Read the current counts", conflict.content[0].text)
        self.assertNotIn(PRIVATE_FIELD, conflict.content[0].text)

        both = {"date": date, "expected": {"proteinMeals": 0, "produceMeals": None}, "protein_meals": 1, "produce_meals": 3}
        result = await client.call_tool(write.name, {**both, "idempotency_key": str(uuid4())})
        self.assertFalse(result.is_error, result.content)
        self.assertEqual(result.structured_content, {"date": date, "proteinMeals": 1, "produceMeals": 3})
        self.assertEqual(http.requests[-1][2], {"date": date, "expected": both["expected"], "proteinMeals": 1, "produceMeals": 3})
        produce_only = {"date": date, "expected": {"produceMeals": 3}, "produce_meals": 0, "idempotency_key": str(uuid4())}
        result = await client.call_tool(write.name, produce_only)
        self.assertFalse(result.is_error, result.content)
        self.assertEqual(result.structured_content, {"date": date, "produceMeals": 0})

        before = len(http.requests)
        for rejected in ({"date": "2026-02-30"}, {"date": date, "notes": PRIVATE_FIELD}):
            self.assertTrue((await client.call_tool(read.name, rejected)).is_error)
        for values in (
            {"protein_meals": 4}, {"protein_meals": -1}, {"protein_meals": False}, {"protein_meals": "0"},
            {"protein_meals": 0.0}, {"protein_meals": None}, {"produce_meals": None}, {"date": "2026-02-30"},
            {"expected": {}}, {"expected": None}, {"expected": []}, {"expected": '{"proteinMeals":null}'},
            {"expected": {"protein_meals": None}}, {"expected": {"produceMeals": None}},
            {"expected": {"proteinMeals": None, "produceMeals": 0}}, {"expected": {"proteinMeals": True}},
            {"expected": {"proteinMeals": 0.0}}, {"expected": {"proteinMeals": "0"}}, {"expected": {"proteinMeals": 4}},
            {"idempotency_key": "invalid"}, {"notes": PRIVATE_FIELD},
        ):
            with self.subTest(food_arguments=values):
                refused = await client.call_tool(write.name, {**update, **values})
                self.assertTrue(refused.is_error, refused.content)
        self.assertTrue((await client.call_tool(write.name, {"date": date, "expected": {}, "idempotency_key": key})).is_error)
        self.assertEqual(len(http.requests), before)

        for reply in ({"date": date, "proteinMeals": None}, {"date": date, "produceMeals": True}, {"date": "2026-12-03"}):
            http.food_read_reply = reply
            result = await client.call_tool(read.name, {"date": date})
            self.assertTrue(result.is_error, result.content)
            self.assertNotIn(PRIVATE_FIELD, result.content[0].text)
        for reply in ({"date": date}, {"date": date, "proteinMeals": 1}, {"date": "2026-12-03", "proteinMeals": 0}):
            http.food_write_reply = reply
            result = await client.call_tool(write.name, update)
            self.assertTrue(result.is_error, result.content)
            self.assertIn("same idempotency key", result.content[0].text)
            self.assertNotIn(PRIVATE_FIELD, result.content[0].text)
        http.status = 403
        try:
            denied = await client.call_tool(write.name, {**both, "idempotency_key": str(uuid4())})
            self.assertTrue(denied.is_error, denied.content)
            self.assertIn("permissions", denied.content[0].text)
            self.assertNotIn(PRIVATE_FIELD, denied.content[0].text)
        finally:
            http.status = None


    async def exercise_body_measurement_tools(self, client, tools, http):
        read = tools["get_body_measurements"]
        write = tools["log_body_measurements"]
        self.assertTrue(read.annotations.read_only_hint)
        self.assertTrue(write.annotations.destructive_hint)
        self.assertTrue(write.annotations.idempotent_hint)
        for tool in (read, write):
            self.assertFalse(tool.input_schema["additionalProperties"])
            self.assertFalse(tool.output_schema["additionalProperties"])
            self.assertEqual(tool.output_schema["required"], ["date"])
            for name, maximum in (("weightKg", 1000), ("waistCm", 2000)):
                measurement = tool.output_schema["properties"][name]
                self.assertEqual((measurement["type"], measurement["minimum"], measurement["maximum"]),
                                 ("number", 0.1, maximum))
        self.assertEqual(read.input_schema.get("required", []), [])
        schema = write.input_schema
        self.assertEqual(set(schema["required"]), {"idempotency_key", "expected"})
        self.assertEqual(schema["anyOf"], [{"required": ["waist_cm"]}, {"required": ["weight_kg"]}])
        self.assertEqual(schema["properties"]["idempotency_key"]["format"], "uuid")
        for name, maximum in (("weight_kg", 1000), ("waist_cm", 2000)):
            measurement = schema["properties"][name]
            self.assertEqual((measurement["type"], measurement["minimum"], measurement["maximum"]),
                             ("number", 0.1, maximum))
        expected_ref = schema["properties"]["expected"]["$ref"].rsplit("/", 1)[-1]
        expected_schema = schema["$defs"][expected_ref]
        self.assertFalse(expected_schema["additionalProperties"])
        self.assertEqual(expected_schema["minProperties"], 1)
        self.assertEqual(set(expected_schema["properties"]), {"weightKg", "waistCm"})
        for name in ("weightKg", "waistCm"):
            self.assertIn({"type": "null"}, expected_schema["properties"][name]["anyOf"])

        day = MEASUREMENT_DAY["date"]
        for arguments, expected_query, expected_reply in (
            ({"date": day}, {"date": [day]}, MEASUREMENT_DAY),
            ({}, {}, {"date": MEASUREMENT_TODAY}),
        ):
            result = await client.call_tool(read.name, arguments)
            self.assertFalse(result.is_error, result.content)
            self.assertEqual(result.structured_content, expected_reply)
            self.assertEqual(http.requests[-1][:3], ("GET", "/api/v1/body-measurements", expected_query))
            self.assertNotIn(PRIVATE_FIELD, result.content[0].text)

        key = str(uuid4())
        update = {"date": day, "idempotency_key": key, "expected": {"weightKg": 71.8}, "weight_kg": 72.25}
        wire = {"date": day, "expected": {"weightKg": 71.8}, "weightKg": 72.25}
        for _ in range(2):
            result = await client.call_tool(write.name, update)
            self.assertFalse(result.is_error, result.content)
            self.assertEqual(result.structured_content, {"date": day, "weightKg": 72.3})
            self.assertEqual(http.requests[-1], ("POST", "/api/v1/body-measurements/updates", wire, key))
            self.assertNotIn("waistCm", result.content[0].text)
            self.assertNotIn(PRIVATE_FIELD, result.content[0].text)
        self.assertEqual(len(http.measurement_writes), 1)
        conflict = await client.call_tool(write.name, {**update, "weight_kg": 73})
        self.assertTrue(conflict.is_error, conflict.content)
        self.assertIn("conflict", conflict.content[0].text.lower())
        self.assertNotIn(PRIVATE_FIELD, conflict.content[0].text)

        today_key = str(uuid4())
        today_update = {"idempotency_key": today_key, "expected": {"weightKg": None, "waistCm": None},
                        "weight_kg": 75, "waist_cm": 80.25}
        today_wire = {"expected": today_update["expected"], "weightKg": 75, "waistCm": 80.25}
        today = await client.call_tool(write.name, today_update)
        self.assertFalse(today.is_error, today.content)
        self.assertEqual(today.structured_content, {"date": MEASUREMENT_TODAY, "weightKg": 75, "waistCm": 80.3})
        self.assertEqual(http.requests[-1], ("POST", "/api/v1/body-measurements/updates", today_wire, today_key))

        before = len(http.requests)
        for invalid in ({"date": "2026-02-30"}, {"date": None}, {"date": day, "health": PRIVATE_FIELD}):
            self.assertTrue((await client.call_tool(read.name, invalid)).is_error)
        for invalid in (
            {"weight_kg": 0}, {"weight_kg": 1000.1}, {"weight_kg": False}, {"weight_kg": "72.25"},
            {"weight_kg": None}, {"waist_cm": 2000.1}, {"waist_cm": None}, {"date": "2026-02-30"}, {"date": None},
            {"expected": {}}, {"expected": None}, {"expected": []}, {"expected": '{"weightKg":null}'},
            {"expected": {"weight_kg": None}}, {"expected": {"waistCm": None}},
            {"expected": {"weightKg": None, "waistCm": 80}}, {"expected": {"weightKg": True}},
            {"expected": {"weightKg": "71.8"}}, {"expected": {"weightKg": 71.81}}, {"expected": {"weightKg": 1000.1}},
            {"idempotency_key": "invalid"}, {"notes": PRIVATE_FIELD},
        ):
            with self.subTest(measurement_arguments=invalid):
                refused = await client.call_tool(write.name, {**update, **invalid})
                self.assertTrue(refused.is_error, refused.content)
        self.assertTrue((await client.call_tool(write.name, {"expected": {}, "idempotency_key": key})).is_error)
        self.assertEqual(len(http.requests), before)

        for reply in ({"date": day, "weightKg": None}, {"date": day, "waistCm": True}, {"date": MEASUREMENT_TODAY}):
            http.measurement_read_reply = reply
            result = await client.call_tool(read.name, {"date": day})
            self.assertTrue(result.is_error, result.content)
            self.assertNotIn(PRIVATE_FIELD, result.content[0].text)
        for reply in ({"date": day}, {"date": day, "weightKg": 72.2},
                      {"date": MEASUREMENT_TODAY, "weightKg": 72.3}):
            http.measurement_write_reply = reply
            result = await client.call_tool(write.name, update)
            self.assertTrue(result.is_error, result.content)
            self.assertIn("same idempotency key", result.content[0].text)
            self.assertNotIn(PRIVATE_FIELD, result.content[0].text)
        http.measurement_read_reply = None
        http.measurement_write_reply = None
        http.status = 403
        try:
            for name, arguments in ((read.name, {"date": day}), (write.name, update)):
                denied = await client.call_tool(name, arguments)
                self.assertTrue(denied.is_error, denied.content)
                self.assertIn("permissions", denied.content[0].text)
                self.assertNotIn(PRIVATE_FIELD, denied.content[0].text)
        finally:
            http.status = None

    async def exercise_supplemental_tools(self, client, tools, http):
        read = tools["get_supplemental_workout"]
        write = tools["log_supplemental_completion"]
        self.assertTrue(read.annotations.read_only_hint)
        self.assertFalse(read.annotations.open_world_hint)
        self.assertFalse(read.input_schema["additionalProperties"])
        self.assertNotIn("required", read.input_schema)
        self.assertFalse(read.output_schema["additionalProperties"])
        self.assertEqual(set(read.output_schema["required"]), {"date", "routine", "completed", "saved", "snapshot"})
        self.assertFalse(write.annotations.read_only_hint)
        self.assertTrue(write.annotations.destructive_hint)
        self.assertTrue(write.annotations.idempotent_hint)
        self.assertFalse(write.annotations.open_world_hint)
        self.assertFalse(write.input_schema["additionalProperties"])
        self.assertFalse(write.output_schema["additionalProperties"])
        self.assertEqual(set(write.input_schema["required"]), {"date", "snapshot", "completed", "idempotency_key"})
        self.assertEqual(set(write.output_schema["required"]), {"date", "snapshot", "completed", "saved"})
        completion_schema = write.input_schema["properties"]["completed"]
        self.assertEqual((completion_schema.get("minItems", 0), completion_schema["maxItems"]), (0, 16))
        self.assertTrue(completion_schema["uniqueItems"])

        for expected, params in (
            (SUPPLEMENTAL_READ, {}),
            (SUPPLEMENTAL_READ, {"date": SUPPLEMENTAL_READ["date"]}),
            (SUPPLEMENTAL_UNAVAILABLE, {"date": SUPPLEMENTAL_UNAVAILABLE["date"]}),
            (SUPPLEMENTAL_PREVIEW, {"date": SUPPLEMENTAL_PREVIEW["date"]}),
        ):
            result = await client.call_tool(read.name, params)
            self.assertFalse(result.is_error, result.content)
            self.assertEqual(result.structured_content, expected)
            self.assertNotIn(PRIVATE_FIELD, result.content[0].text)
            self.assertEqual(http.requests[-1][:3], (
                "GET", "/api/v1/supplemental-workout", {"date": [params["date"]]} if params else {},
            ))

        before = len(http.requests)
        for params in ({"date": None}, {"date": "2026-02-30"}, {"date": True}, {"extra": PRIVATE_FIELD}):
            with self.subTest(supplemental_read_args=params):
                result = await client.call_tool(read.name, params)
                self.assertTrue(result.is_error, result.content)
                self.assertNotIn(PRIVATE_FIELD, result.content[0].text)
        self.assertEqual(len(http.requests), before)

        routine = SUPPLEMENTAL_READ["routine"]
        first = routine["exercises"][0]
        for invalid in (
            {"date": "2026-12-04"}, {"date": "2026-02-30"},
            {"saved": "true"}, {"saved": False}, {"snapshot": "B" * 64},
            {"routine": None}, {"completed": ["different-id"]}, {"completed": [SUPPLEMENTAL_EXERCISE] * 2},
            {"routine": {**routine, "exercises": []}}, {"routine": {**routine, "exercises": [first, first]}},
            {"routine": {**routine, "exercises": [{**first, "progression": {"minReps": 8, "maxReps": 5}}]}},
        ):
            with self.subTest(supplemental_response=invalid):
                http.supplemental_read_reply = {**SUPPLEMENTAL_READ, **invalid}
                result = await client.call_tool(read.name, {"date": SUPPLEMENTAL_READ["date"]})
                self.assertTrue(result.is_error, result.content)
                self.assertNotIn(PRIVATE_FIELD, result.content[0].text)
        http.supplemental_read_reply = None

        date = SUPPLEMENTAL_READ["date"]
        key = str(uuid4())
        payload = {"date": date, "snapshot": SUPPLEMENTAL_SNAPSHOT, "completed": [SUPPLEMENTAL_HOLD, SUPPLEMENTAL_EXERCISE]}
        arguments = {**payload, "idempotency_key": key}
        receipt = {"date": date, "completed": [SUPPLEMENTAL_EXERCISE, SUPPLEMENTAL_HOLD],
                   "saved": True, "snapshot": SUPPLEMENTAL_UPDATED_SNAPSHOT}
        for _ in range(2):
            logged = await client.call_tool(write.name, arguments)
            self.assertFalse(logged.is_error, logged.content)
            self.assertEqual(logged.structured_content, receipt)
            self.assertNotIn(PRIVATE_FIELD, logged.content[0].text)
            self.assertEqual(http.requests[-1], ("POST", "/api/v1/supplemental-workout/updates", payload, key))
        self.assertEqual(len(http.supplemental_writes), 1)

        conflict = await client.call_tool(write.name, {**arguments, "completed": []})
        self.assertTrue(conflict.is_error, conflict.content)
        self.assertIn("Read the current supplemental checklist", conflict.content[0].text)
        self.assertNotIn(PRIVATE_FIELD, conflict.content[0].text)

        clear_arguments = {**arguments, "completed": [], "snapshot": receipt["snapshot"], "idempotency_key": str(uuid4())}
        cleared = await client.call_tool(write.name, clear_arguments)
        self.assertFalse(cleared.is_error, cleared.content)
        self.assertEqual(cleared.structured_content, {**receipt, "completed": []})

        before = len(http.requests)
        for patch in (
            {"date": "2026-02-30"}, {"snapshot": "B" * 64}, {"snapshot": None},
            {"completed": '["fixture-hold"]'}, {"completed": {SUPPLEMENTAL_EXERCISE: True}},
            {"completed": None}, {"completed": [1]}, {"completed": ["bad id"]},
            {"completed": [SUPPLEMENTAL_EXERCISE] * 2}, {"completed": [f"test-exercise-{index}" for index in range(17)]},
            {"idempotency_key": "invalid"}, {"notes": PRIVATE_FIELD},
        ):
            with self.subTest(supplemental_write_args=patch):
                result = await client.call_tool(write.name, {**arguments, **patch})
                self.assertTrue(result.is_error, result.content)
                self.assertNotIn(PRIVATE_FIELD, result.content[0].text)
        missing_list = {key: value for key, value in arguments.items() if key != "completed"}
        self.assertTrue((await client.call_tool(write.name, missing_list)).is_error)
        self.assertEqual(len(http.requests), before)

        for patch in (
            {"date": "2026-12-02"}, {"completed": [SUPPLEMENTAL_HOLD]},
            {"completed": [SUPPLEMENTAL_EXERCISE] * 2}, {"snapshot": None}, {"saved": False},
        ):
            with self.subTest(supplemental_receipt=patch):
                http.supplemental_write_reply = {**receipt, **patch}
                result = await client.call_tool(write.name, arguments)
                self.assertTrue(result.is_error, result.content)
                self.assertNotIn(PRIVATE_FIELD, result.content[0].text)
        http.supplemental_write_reply = None

        http.status = 403
        try:
            for tool, params in ((read, {}), (write, arguments)):
                denied = await client.call_tool(tool.name, params)
                self.assertTrue(denied.is_error, denied.content)
                self.assertIn("permissions", denied.content[0].text)
                self.assertNotIn(PRIVATE_FIELD, denied.content[0].text)
        finally:
            http.status = None


if __name__ == "__main__":
    unittest.main()
