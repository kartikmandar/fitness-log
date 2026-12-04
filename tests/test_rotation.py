"""Exercise rotation completion rules through the authenticated journal APIs."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from urllib.parse import urlencode
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from portable import PortableApp


LOG = "/api/log"
PLAN = "/api/routines"
OFFLINE = "/api/offline-workouts"
FIRST_ROUTINE = "push"
SECOND_ROUTINE = "bridge"
ROTATION = "fixture-rotation"
EXERCISES = {FIRST_ROUTINE: "floor-push-up", SECOND_ROUTINE: "glute-bridge"}
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
REPORTING_NOW = datetime(2026, 4, 2, 12, tzinfo=UTC)


def weekday(day):
    return WEEKDAYS[date.fromisoformat(day).weekday()]


def marker(ordinal, routine_id=None, rotation_id=ROTATION):
    if routine_id is None:
        routine_id = (FIRST_ROUTINE, SECOND_ROUTINE)[ordinal % 2]
    return {"rotationId": rotation_id, "ordinal": ordinal, "routineId": routine_id}


def sets(day, routine_id=FIRST_ROUTINE, reps=8):
    return {weekday(day): {EXERCISES[routine_id]: [{"reps": reps, "resistance": "bodyweight"}]}}


def completion(day, ordinal):
    recorded = marker(ordinal)
    return {"workouts": sets(day, recorded["routineId"]), "rotationCompletion": recorded}


class RotationHTTPTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        password_file = directory / "fixture-password"
        password = "synthetic-rotation-test-password"
        password_file.write_text(password, encoding="ascii")
        self.app = PortableApp({
            "FITNESSLOG_DB": str(directory / "fixture.sqlite3"),
            "FITNESSLOG_PASSWORD_FILE": str(password_file),
            "FITNESSLOG_TIMEZONE": "UTC",
        })
        self.app.offline_workouts.clock = lambda: REPORTING_NOW
        _, headers = self.request("/login", status=303, method="POST",
                                  form={"password": password}, cookie="")
        self.cookie = headers["Set-Cookie"].split(";", 1)[0]
        self.today = REPORTING_NOW.date()
        self.outside_snapshot = self.day(65)
        self.first = self.day(24)
        self.middle = self.day(20)
        self.last = self.day(16)
        self.plan = {
            "revision": 0,
            "routines": [
                {"id": routine_id, "name": name, "exercises": [{"exerciseId": EXERCISES[routine_id],
                                                                   "sets": 2, "reps": 8}]}
                for routine_id, name in ((FIRST_ROUTINE, "Push"), (SECOND_ROUTINE, "Bridge"))
            ],
            "schedule": {},
            "customExercises": [],
            "rotation": {"id": ROTATION, "startDate": self.day(70),
                         "routineIds": [FIRST_ROUTINE, SECOND_ROUTINE]},
        }

    def day(self, age):
        return (self.today - timedelta(days=age)).isoformat()

    def request(self, path, *, status=200, method="GET", data=None, form=None, cookie=None):
        env = {}
        setup_testing_defaults(env)
        if form is None:
            body = json.dumps(data).encode() if data is not None else b""
            content_type = "application/json"
        else:
            body = urlencode(form).encode()
            content_type = "application/x-www-form-urlencoded"
        env.update(PATH_INFO=path, REQUEST_METHOD=method, HTTP_HOST="127.0.0.1:8780",
                   HTTP_ORIGIN="http://127.0.0.1:8780", HTTP_COOKIE=self.cookie if cookie is None else cookie,
                   CONTENT_TYPE=content_type, CONTENT_LENGTH=str(len(body)), **{"wsgi.input": BytesIO(body)})
        response = {}

        def start_response(line, headers):
            response.update(status=int(line.split()[0]), headers=dict(headers))

        body = b"".join(self.app(env, start_response))
        if isinstance(status, tuple):
            self.assertIn(response["status"], status, body)
        else:
            self.assertEqual(response["status"], status, body)
        return (json.loads(body) if body else None), response["headers"]

    def get(self, path):
        return self.request(path)[0]

    def put(self, path, data, status=200):
        return self.request(path, method="PUT", data=data, status=status)[0]

    def start_rotation(self, **fields):
        saved = self.put(PLAN, {**self.plan, **fields})
        self.assertEqual(saved["rotation"], self.plan["rotation"])
        return saved

    def restore(self, records, revision=0, status=200):
        return self.put(LOG, {"revision": revision, "records": records, "restoreRotationHistory": True}, status)

    def assert_rotation_conflict(self, result):
        self.assertEqual(result["code"], "rotation_conflict")

    def offline_payload(self, snapshot, day, recorded, *, reps=8):
        return {
            "installation": snapshot["installation"],
            "timezone": snapshot["timezone"],
            "date": day,
            "baseline": snapshot["workouts"].get(day, {}),
            "workouts": sets(day, recorded["routineId"], reps),
            "rotationCompletion": recorded,
        }

    def test_online_completed_workout_advances_rotation_and_ordinary_edit_preserves_marker(self):
        self.start_rotation()
        self.assertEqual(self.get(PLAN)["rotation"], self.plan["rotation"])

        seeded = self.restore({
            self.middle: completion(self.middle, 1),
            self.first: completion(self.first, 0),
        })
        today = self.day(0)
        saved = self.put(LOG, {**seeded, "records": {**seeded["records"], today: completion(today, 2)}})
        self.assertEqual([(day, saved["records"][day]["rotationCompletion"])
                          for day in (self.first, self.middle, today)],
                         [(self.first, marker(0)), (self.middle, marker(1)), (today, marker(2))])

        legacy_save = deepcopy(saved)
        del legacy_save["records"][self.middle]["rotationCompletion"]
        legacy_save["records"][self.middle]["notes"] = "Ordinary edit from another client"
        updated = self.put(LOG, legacy_save)
        self.assertEqual(updated["records"][self.middle]["rotationCompletion"], marker(1))
        self.assertEqual(updated["records"][self.middle]["notes"], "Ordinary edit from another client")
        self.assertEqual(self.get(LOG), updated)

    def test_stale_revision_and_earlier_duplicate_cannot_change_existing_completion(self):
        self.start_rotation()
        first = self.restore({self.first: completion(self.first, 0)})
        saved = self.restore({**first["records"], self.last: completion(self.last, 1)}, first["revision"])
        stale = {"revision": first["revision"], "records": {
            **first["records"], self.day(0): completion(self.day(0), 2),
        }}
        self.put(LOG, stale, status=409)
        self.assert_rotation_conflict(self.restore({
            **saved["records"], self.middle: completion(self.middle, 1),
        }, saved["revision"], status=409))
        snapshot = self.get(OFFLINE)
        self.assert_rotation_conflict(self.put(OFFLINE, self.offline_payload(snapshot, self.middle, marker(1)),
                                               status=409))
        self.assertEqual(self.get(LOG), saved)

    def test_ordinary_save_cannot_claim_a_past_completion_but_backup_can_restore_history(self):
        self.start_rotation()
        historical = {self.first: completion(self.first, 0)}
        self.assert_rotation_conflict(self.put(LOG, {"revision": 0, "records": historical}, status=409))
        old_history = {**completion(self.outside_snapshot, 1),
                       "rotationCompletion": marker(1, rotation_id="old-rotation")}
        restored = self.restore({**historical, self.outside_snapshot: old_history})
        self.assertEqual(restored["records"][self.outside_snapshot]["rotationCompletion"],
                         old_history["rotationCompletion"])
        self.assertEqual(restored["records"][self.first]["rotationCompletion"], marker(0))

    def test_one_off_workout_rest_override_and_active_program_block_completion(self):
        today = self.day(0)
        program_monday = (self.today - timedelta(days=self.today.weekday())).isoformat()
        self.start_rotation(
            dateOverrides={self.first: FIRST_ROUTINE, self.middle: None},
            programs=[{"id": "fixture-program", "name": "Fixture program",
                       "weeks": [{weekday(today): FIRST_ROUTINE}]}],
            activeProgram={"programId": "fixture-program", "startDate": program_monday},
        )
        journal = self.get(LOG)
        snapshot = self.get(OFFLINE)
        for day in (self.first, self.middle, self.day(1), today):
            with self.subTest(day=day):
                self.assert_rotation_conflict(self.put(OFFLINE, self.offline_payload(snapshot, day, marker(0)),
                                                       status=409))
        self.assert_rotation_conflict(self.put(LOG, {**journal, "records": {today: completion(today, 0)}},
                                               status=409))
        self.assertEqual(self.get(LOG), journal)
        allowed = self.day(65)
        self.put(OFFLINE, self.offline_payload(snapshot, allowed, marker(0)))

    def test_offline_snapshot_keeps_earlier_count_and_replay_is_idempotent(self):
        self.start_rotation()
        self.restore({
            self.outside_snapshot: completion(self.outside_snapshot, 0),
            self.first: {"steps": 1200, "notes": "Keep during offline write"},
        })
        initial = self.get(OFFLINE)
        self.assertEqual(initial["firstDate"], self.day(55))
        self.assertNotIn(self.outside_snapshot, initial["workouts"])
        self.assertEqual(initial["rotationProgress"], {
            "rotationId": ROTATION, "priorCount": 1, "completions": {},
        })
        pending = self.offline_payload(initial, self.first, marker(1))
        replay = self.put(OFFLINE, pending)
        saved = self.get(LOG)
        self.assertEqual(self.put(OFFLINE, pending), replay)
        self.assertEqual(self.get(LOG), saved)
        self.assertEqual(saved["records"][self.first]["steps"], 1200)
        self.assertEqual(saved["records"][self.first]["notes"], "Keep during offline write")
        self.assertEqual(saved["records"][self.first]["rotationCompletion"], marker(1))
        self.assertEqual(self.get(OFFLINE)["rotationProgress"], {
            "rotationId": ROTATION, "priorCount": 1, "completions": {self.first: marker(1)},
        })

    def test_marker_only_write_can_be_replayed_after_plan_replacement(self):
        plan = self.start_rotation()
        snapshot = self.get(OFFLINE)
        pending = {**self.offline_payload(snapshot, self.first, marker(0)), "workouts": {}}
        saved = self.put(OFFLINE, pending)
        journal = self.get(LOG)
        self.assertEqual(journal["records"][self.first], {"rotationCompletion": marker(0)})

        plan["rotation"] = {**plan["rotation"], "id": "replacement-rotation"}
        self.put(PLAN, plan)
        self.assertEqual(self.put(OFFLINE, pending), saved)
        self.assertEqual(self.get(LOG), journal)

    def test_stale_offline_completion_and_replaced_rotation_leave_records_unchanged(self):
        plan = self.start_rotation()
        snapshot = self.get(OFFLINE)
        pending = self.offline_payload(snapshot, self.middle, marker(0))
        self.put(OFFLINE, self.offline_payload(snapshot, self.first, marker(0)))
        after_first_completion = self.get(LOG)
        self.assert_rotation_conflict(self.put(OFFLINE, pending, status=409))
        self.assertEqual(self.get(LOG), after_first_completion)

        current = self.get(OFFLINE)
        plan["rotation"] = {**plan["rotation"], "id": "new-rotation"}
        self.put(PLAN, plan)
        self.assert_rotation_conflict(self.put(OFFLINE, self.offline_payload(current, self.middle, marker(1)),
                                               status=409))
        today = self.day(0)
        self.assert_rotation_conflict(self.put(LOG, {**after_first_completion, "records": {
            **after_first_completion["records"], today: completion(today, 1),
        }}, status=409))
        self.assertEqual(self.get(LOG), after_first_completion)
        self.assertEqual(self.get(OFFLINE)["rotationProgress"], {
            "rotationId": "new-rotation", "priorCount": 0, "completions": {},
        })

    def test_competing_offline_completions_commit_one_marker_and_its_sets(self):
        self.start_rotation()
        snapshot = self.get(OFFLINE)
        ready = Barrier(2, timeout=5)

        def replay(day):
            pending = self.offline_payload(snapshot, day, marker(0))
            ready.wait()
            return self.put(OFFLINE, pending, status=(200, 409))

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(replay, (self.first, self.middle)))
        accepted = [item for item in responses if "date" in item]
        rejected = [item for item in responses if "code" in item]
        self.assertEqual(len(accepted), 1)
        self.assertEqual(len(rejected), 1)
        self.assert_rotation_conflict(rejected[0])
        winner = accepted[0]["date"]
        self.assertEqual(self.get(LOG), {"revision": 1, "records": {winner: completion(winner, 0)}})

    def test_workout_edits_keep_saved_marker_and_cannot_replace_it(self):
        self.start_rotation()
        self.restore({self.first: completion(self.first, 0)})
        journal = self.get(LOG)
        snapshot = self.get(OFFLINE)
        replacement = marker(0, SECOND_ROUTINE)
        self.assert_rotation_conflict(self.restore({self.first: {
            "workouts": sets(self.first, SECOND_ROUTINE), "rotationCompletion": replacement,
        }}, journal["revision"], status=409))
        self.assert_rotation_conflict(self.put(OFFLINE, self.offline_payload(snapshot, self.first, replacement),
                                               status=409))
        self.assertEqual(self.get(LOG), journal)

        ordinary = self.offline_payload(snapshot, self.first, marker(0), reps=9)
        del ordinary["rotationCompletion"]
        self.put(OFFLINE, ordinary)
        entry = self.get(LOG)["records"][self.first]
        self.assertEqual(entry["workouts"], ordinary["workouts"])
        self.assertEqual(entry["rotationCompletion"], marker(0))

    def test_malformed_marker_is_rejected_before_updating_sets(self):
        self.start_rotation()
        journal = self.get(LOG)
        snapshot = self.get(OFFLINE)
        today = self.day(0)
        for ordinal in (True, -1, "0"):
            with self.subTest(ordinal=ordinal):
                bad = {**marker(0), "ordinal": ordinal}
                self.put(LOG, {**journal, "records": {
                    today: {**completion(today, 0), "rotationCompletion": bad},
                }}, status=400)
                self.put(OFFLINE, self.offline_payload(snapshot, self.first, bad), status=400)
        self.assertEqual(self.get(LOG), journal)


if __name__ == "__main__":
    unittest.main()
