"""Exercise the owner-only supplemental schedule and checklist on disposable journals."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import urlencode, urlsplit
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from portable import PortableApp


SCHEDULE = "/api/supplemental-schedule"
WORKOUT = "/api/supplemental-workout"
TODAY = "2026-03-19"
NEXT_MONDAY = "2026-03-23"
HOST = "127.0.0.1:8780"
ORIGIN = "http://" + HOST
PASSWORD = "test-only supplemental owner password"
PLANK = "oedb-2507"
BRIDGE = "glute-bridge"
CUSTOM = "custom-shoulder-drill"


class SupplementalWorkoutTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.database = self.directory / "workouts.sqlite3"
        self.password = self.directory / "password"
        self.password.touch(mode=0o600)
        self.password.write_text(PASSWORD, encoding="ascii")
        self.today = date.fromisoformat(TODAY)
        self.app = self.new_app(self.database)
        self.owner = self.sign_in(self.app)
        self.plan = self.app.routines.write({
            "revision": 0,
            "routines": [
                {"id": "core", "name": "Evening core", "exercises": [
                    {"exerciseId": PLANK, "sets": 2, "reps": 10, "durationSeconds": 45},
                    {"exerciseId": BRIDGE, "sets": 3, "reps": 8, "progression": {"minReps": 8, "maxReps": 12}},
                    {"exerciseId": CUSTOM, "sets": 1, "reps": 6},
                ]},
                {"id": "primary", "name": "Primary routine", "exercises": [
                    {"exerciseId": "floor-push-up", "sets": 2, "reps": 8},
                ]},
                {"id": "empty", "name": "Empty routine", "exercises": []},
            ],
            "schedule": {"thursday": "primary"},
            "dateOverrides": {TODAY: None},
            "customExercises": [{"id": CUSTOM, "name": "Owner fixture exercise", "equipmentGroup": "bodyweight",
                                 "difficulty": "beginner"}],
        })

    def new_app(self, database):
        app = PortableApp({"FITNESSLOG_DB": str(database), "FITNESSLOG_PASSWORD_FILE": str(self.password),
                           "FITNESSLOG_TIMEZONE": "Europe/Rome"})
        app.supplementals.today = lambda: self.today
        app.offline_workouts.today = lambda: self.today
        return app

    def request(self, target, *, method="GET", payload=None, headers=None, raw=None, app=None):
        parts = urlsplit(target)
        environ = {}
        setup_testing_defaults(environ)
        environ.update(PATH_INFO=parts.path, QUERY_STRING=parts.query, REQUEST_METHOD=method, HTTP_HOST=HOST)
        body = json.dumps(payload).encode() if payload is not None else raw or b""
        if payload is not None:
            environ["CONTENT_TYPE"] = "application/json"
        environ.update(CONTENT_LENGTH=str(len(body)), **{"wsgi.input": io.BytesIO(body)})
        environ.update(headers or {})
        result = {}

        def response(status, fields):
            result.update(status=int(status.split()[0]), headers=dict(fields))

        content = b"".join((app or self.app)(environ, response))
        return result["status"], json.loads(content) if content else None, result["headers"]

    def sign_in(self, app):
        status, _, headers = self.request("/login", method="POST", raw=urlencode({"password": PASSWORD}).encode(),
                                          headers={"HTTP_ORIGIN": ORIGIN,
                                                   "CONTENT_TYPE": "application/x-www-form-urlencoded"}, app=app)
        self.assertEqual(status, 303)
        return {"HTTP_COOKIE": headers["Set-Cookie"].split(";", 1)[0], "HTTP_ORIGIN": ORIGIN}

    def get(self, target, *, status=200, app=None, headers=None):
        received, body, _ = self.request(target, headers=self.owner if headers is None else headers, app=app)
        self.assertEqual(received, status, body)
        return body

    def put(self, target, payload, *, status=200):
        received, body, _ = self.request(target, method="PUT", payload=payload, headers=self.owner)
        self.assertEqual(received, status, body)
        return body

    def workout(self, day=TODAY):
        return self.get(f"{WORKOUT}?date={day}")

    def schedule(self, revision=0, routine="core", weekdays=("thursday", "monday")):
        return self.put(SCHEDULE, {"revision": revision, "routineId": routine, "weekdays": list(weekdays)})

    @staticmethod
    def completion(view, *completed):
        fields = ("date", "revision", "scheduleRevision", "planRevision")
        return {**{field: view[field] for field in fields}, "completed": list(completed)}

    def test_owner_auth_validation_and_no_agent_or_offline_projection(self):
        self.assertTrue(self.get("/api/config")["features"]["supplementalWorkouts"])
        self.assertEqual(self.get(SCHEDULE), {"revision": 0, "routineId": None, "weekdays": [], "startDate": None,
                                             "options": [{"id": "core", "name": "Evening core"},
                                                         {"id": "primary", "name": "Primary routine"}]})
        self.assertEqual(self.workout(), {"date": TODAY, "revision": 0, "scheduleRevision": 0,
                                          "planRevision": self.plan["revision"], "routine": None,
                                          "completed": [], "saved": False})
        for path in (SCHEDULE, f"{WORKOUT}?date={TODAY}"):
            self.get(path, status=401, headers={})
            self.get(path, status=403, headers={**self.owner, "HTTP_ORIGIN": "https://elsewhere.example.test"})
            status, body, headers = self.request(path, method="HEAD", headers=self.owner)
            self.assertEqual((status, body, headers["Cache-Control"]), (200, None, "no-store"))
        for path in (SCHEDULE, WORKOUT):
            self.assertEqual(self.request(path, method="PUT", payload={},
                                         headers={"HTTP_COOKIE": self.owner["HTTP_COOKIE"]})[0], 403)
        for path in (WORKOUT, f"{WORKOUT}?date=2026-02-29", f"{WORKOUT}?date=1900-12-31",
                     f"{WORKOUT}?date={TODAY}&date={TODAY}", f"{WORKOUT}?date={TODAY}&extra=1", SCHEDULE + "?q=1"):
            self.get(path, status=400)
        for patch in ({"revision": True}, {"weekdays": ["monday", "monday"]}, {"weekdays": [{}]},
                      {"weekdays": []}, {"routineId": None}, {"routineId": "missing"}, {"routineId": "empty"},
                      {"after": "2026-01-01"}):
            self.put(SCHEDULE, {"revision": 0, "routineId": "core", "weekdays": ["thursday"], **patch}, status=400)

        agent_path = self.directory / "agent-token"
        self.app.agents.tokens.issue("Read primary fixture", ("routines:read", "workouts:read"), 1, agent_path)
        agent = {"HTTP_AUTHORIZATION": "Bearer " + agent_path.read_text().strip()}
        planned_path = f"/api/v1/planned-workout?date={TODAY}"
        before_plan = self.get(planned_path, headers=agent)
        self.assertEqual(before_plan["source"], "override")
        self.assertIsNone(before_plan["routine"])
        baseline = {path: self.get(path) for path in ("/api/log", "/api/routines", "/api/offline-workouts?quick=1")}
        self.schedule()
        self.put(WORKOUT, self.completion(self.workout(), PLANK))
        self.assertEqual({path: self.get(path) for path in baseline}, baseline)
        self.assertEqual(self.get(planned_path, headers=agent), before_plan)
        self.get(f"{WORKOUT}?date={TODAY}", status=401, headers=agent)
        self.get(f"/api/v1/supplemental-workout?date={TODAY}", status=403, headers=agent)

    def test_exact_schedule_start_and_per_date_snapshot_survive_plan_edits(self):
        schedule = self.schedule()
        self.assertEqual((schedule["weekdays"], schedule["startDate"]), (["monday", "thursday"], TODAY))
        self.assertEqual(self.schedule(schedule["revision"]), schedule)
        self.assertIsNone(self.workout("2026-03-16")["routine"])
        self.assertIsNone(self.workout("2026-03-20")["routine"])
        future = self.workout(NEXT_MONDAY)
        self.assertEqual(future["routine"]["name"], "Evening core")
        self.put(WORKOUT, self.completion(future, PLANK), status=400)

        view = self.workout()
        exercises = view["routine"]["exercises"]
        self.assertEqual([item["exerciseId"] for item in exercises], [PLANK, BRIDGE, CUSTOM])
        self.assertEqual(exercises[0]["durationSeconds"], 45)
        self.assertEqual(exercises[1]["progression"], {"minReps": 8, "maxReps": 12})
        self.assertEqual(exercises[2]["name"], "Owner fixture exercise")
        self.assertEqual(self.put(WORKOUT, self.completion(view)), view)
        for invalid in ([PLANK, PLANK], ["floor-push-up"], [{}], "all"):
            self.put(WORKOUT, {**self.completion(view), "completed": invalid}, status=400)
        self.put(WORKOUT, {**self.completion(view), "completion": True}, status=400)
        saved = self.put(WORKOUT, self.completion(view, BRIDGE, PLANK))
        self.assertEqual((saved["revision"], saved["completed"], saved["saved"]), (1, [PLANK, BRIDGE], True))
        self.assertEqual(self.put(WORKOUT, self.completion(saved, BRIDGE, PLANK)), saved)

        self.today = date.fromisoformat(NEXT_MONDAY)
        self.assertEqual(self.schedule(schedule["revision"]), schedule)
        empty_core = {**self.plan["routines"][0], "exercises": []}
        emptied = self.app.routines.write({**self.plan, "routines": [empty_core, *self.plan["routines"][1:]]})
        self.assertEqual(self.get(SCHEDULE)["options"], [{"id": "primary", "name": "Primary routine"}])
        self.assertIsNone(self.workout(NEXT_MONDAY)["routine"])
        self.assertEqual(self.workout()["routine"], saved["routine"])
        new_plan = self.app.routines.write({**emptied, "routines": emptied["routines"][1:], "customExercises": []})
        self.assertEqual(self.get(SCHEDULE)["routineId"], "core")
        self.assertIsNone(self.workout(NEXT_MONDAY)["routine"])
        updated_schedule = self.schedule(schedule["revision"], "primary", ("monday",))
        self.assertEqual(updated_schedule["startDate"], NEXT_MONDAY)
        self.assertEqual(self.workout(NEXT_MONDAY)["routine"]["name"], "Primary routine")
        self.assertEqual(self.workout(), {**saved, "scheduleRevision": updated_schedule["revision"],
                                          "planRevision": new_plan["revision"]})

        # A saved occurrence uses its own revision and frozen routine, independent of the current plan/config.
        cleared = self.put(WORKOUT, self.completion(saved))
        self.assertEqual((cleared["revision"], cleared["completed"], cleared["saved"], cleared["routine"]),
                         (2, [], True, view["routine"]))
        self.put(WORKOUT, self.completion(saved, BRIDGE), status=409)
        self.assertEqual(self.put(WORKOUT, self.completion(cleared)), cleared)

    def test_stale_first_log_and_concurrent_same_day_writes(self):
        schedule = self.schedule()
        before = self.workout()
        renamed = {**self.plan["routines"][0], "name": "Updated routine label"}
        self.app.routines.write({**self.plan, "routines": [renamed, self.plan["routines"][1]]})
        self.put(WORKOUT, self.completion(before, PLANK), status=409)
        before = self.workout()
        changed = self.schedule(schedule["revision"], "core", ("thursday",))
        self.put(SCHEDULE, {"revision": schedule["revision"], "routineId": None, "weekdays": []}, status=409)
        self.put(WORKOUT, self.completion(before, PLANK), status=409)
        current = self.workout()
        self.assertEqual((current["routine"]["name"], current["scheduleRevision"]), ("Updated routine label", changed["revision"]))

        def put_one(exercise):
            return self.request(WORKOUT, method="PUT", payload=self.completion(current, exercise), headers=self.owner)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(put_one, (PLANK, BRIDGE))
        self.assertEqual(sorted([first[0], second[0]]), [200, 409])
        self.assertEqual(self.workout(), next(reply[1] for reply in (first, second) if reply[0] == 200))

    def test_different_dates_keep_independent_revisions(self):
        self.schedule()
        self.today = date.fromisoformat(NEXT_MONDAY)
        first = self.completion(self.workout(), PLANK)
        second = self.completion(self.workout(NEXT_MONDAY), BRIDGE)

        def put_one(payload):
            return self.request(WORKOUT, method="PUT", payload=payload, headers=self.owner)

        with ThreadPoolExecutor(max_workers=2) as pool:
            thursday, monday = pool.map(put_one, (first, second))
        self.assertEqual((thursday[0], monday[0]), (200, 200))
        self.assertEqual((thursday[1]["revision"], monday[1]["revision"]), (1, 1))
        self.assertEqual((self.workout()["completed"], self.workout(NEXT_MONDAY)["completed"]), ([PLANK], [BRIDGE]))
        self.assertEqual(self.put(WORKOUT, self.completion(thursday[1]))["revision"], 2)
        self.assertEqual(self.workout(NEXT_MONDAY), monday[1])

    def test_start_date_and_saving_use_the_server_reporting_timezone(self):
        instant = datetime(2026, 3, 19, 23, 15, tzinfo=UTC)
        del self.app.supplementals.today
        with patch("supplemental_store.datetime", wraps=datetime) as fixture:
            fixture.now.side_effect = instant.astimezone
            schedule = self.schedule(weekdays=("friday",))
            self.assertEqual(schedule["startDate"], "2026-03-20")
            self.assertIsNone(self.workout()["routine"])
            current = self.workout("2026-03-20")
            self.assertEqual(self.put(WORKOUT, self.completion(current, PLANK))["completed"], [PLANK])


if __name__ == "__main__":
    unittest.main()
