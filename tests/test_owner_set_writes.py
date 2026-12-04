"""Exercise the explicit saved-set route against isolated owner journals."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
from uuid import uuid4
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from portable import LOG_SET_PATH, WORKOUT_DRAFT_SCOPE_HEADER, PortableApp


HOST = "127.0.0.1:8780"
ORIGIN = f"http://{HOST}"
TODAY = "2026-03-19"
PREVIOUS = "2026-03-18"
SLOT = "thursday"
EXERCISE = "floor-push-up"
OTHER = "oedb-1312"
CLOCK = "a" * 32


def reps(value, **details):
    return {"reps": value, "resistance": "bodyweight", **details}


class OwnerSetSaveTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        password_file = directory / "owner-password"
        self.password = "synthetic workout set owner password"
        password_file.write_text(self.password, encoding="ascii")
        self.configuration = {
            "FITNESSLOG_DB": str(directory / "journal.sqlite3"),
            "FITNESSLOG_PASSWORD_FILE": str(password_file),
            "FITNESSLOG_TIMEZONE": "Europe/Rome",
        }
        self.now = datetime(2026, 3, 18, 23, 30, tzinfo=UTC)
        self.enterContext(patch("active_workout.time", new=lambda: self.now.timestamp()))
        self.reopen()
        self.app.routines.write({"revision": 0, "schedule": {"thursday": "example", "wednesday": "example"},
                                 "routines": [{"id": "example", "name": "Synthetic plan", "exercises": [
                                     {"exerciseId": EXERCISE, "sets": 3, "reps": 6},
                                     {"exerciseId": OTHER, "sets": 3, "reps": 8},
                                 ]}], "customExercises": []})
        self.browser = self.sign_in()
        self.phone = self.sign_in()
        self.scope = self.request("GET", "/api/log", cookie=self.browser)[1][WORKOUT_DRAFT_SCOPE_HEADER]

    def reopen(self):
        self.app = PortableApp(self.configuration)
        self.app.offline_workouts.clock = lambda: self.now

    def request(self, method, path, *, payload=None, form=None, cookie=None, origin=ORIGIN):
        environ = {}
        setup_testing_defaults(environ)
        body = urlencode(form).encode() if form is not None else json.dumps(payload).encode() if payload is not None else b""
        content_type = "application/x-www-form-urlencoded" if form is not None else "application/json"
        environ.update(REQUEST_METHOD=method, PATH_INFO=path, HTTP_HOST=HOST,
                       CONTENT_TYPE=content_type, CONTENT_LENGTH=str(len(body)), **{"wsgi.input": BytesIO(body)})
        if origin is not None:
            environ["HTTP_ORIGIN"] = origin
        if cookie is not None:
            environ["HTTP_COOKIE"] = cookie
        environ["HTTP_X_FITNESS_LOG_SET_NOTES"] = environ["HTTP_X_FITNESS_LOG_PLANNED_SET_NUMBERS"] = "1"
        response = []
        encoded = b"".join(self.app(environ, lambda status, headers: response.extend((int(status[:3]), dict(headers)))))
        status, headers = response
        if headers["Content-Type"] == "application/json; charset=utf-8":
            return status, headers, json.loads(encoded)
        return status, headers, encoded

    def sign_in(self):
        status, headers, _ = self.request("POST", "/login", form={"password": self.password})
        self.assertEqual(status, 303)
        return headers["Set-Cookie"].split(";", 1)[0]

    def operation(self, *, when=None, **changes):
        timestamp = int((when or self.now).timestamp() * 1000)
        return {"operationId": f"{timestamp}.{uuid4()}", "draftScope": self.scope, "date": TODAY, "slot": SLOT,
                "exerciseId": EXERCISE, "target": {"plannedSetNumber": 2}, "baseline": None,
                "set": reps(12, side="right"), **changes}

    def save(self, body, *, status=200, cookie=None):
        actual, _, result = self.request("POST", LOG_SET_PATH, payload=body, cookie=cookie or self.browser)
        self.assertEqual(actual, status, result)
        return result

    def seed_sets(self, sets, **entry):
        result = self.app.store.read()
        result["records"][TODAY] = {**entry, "workouts": {SLOT: {EXERCISE: sets}}}
        return self.app.store.write(result["records"], result["revision"])

    def receipt_count(self):
        with closing(self.app.store.connect()) as connection:
            return connection.execute("SELECT count(*) FROM offline_operation_receipts").fetchone()[0]

    def test_set_confirmation_replays_after_reopen_without_overwriting_other_workout_or_day_fields(self):
        earlier = reps(7)
        later = reps(8, side="left", plannedSetNumber=3, note="Synthetic saved set note")
        self.seed_sets([earlier, later], notes="Synthetic journal note", proteinMeals=2)
        request = self.operation()
        self.assertIs(self.request("GET", "/api/config", cookie=self.browser)[2]["features"]["ownerSetWrites"], True)
        # Treat this successful response as lost and reopen the same installation.
        self.save(request)
        self.reopen()
        first = self.app.store.read()
        first["records"][TODAY]["workouts"][SLOT][OTHER] = [reps(10)]
        first["records"][TODAY]["notes"] = "Independent note update"
        first["records"][PREVIOUS] = {"steps": 1000}
        changed = self.app.store.write(first["records"], first["revision"])
        result = self.save(request)
        self.assertEqual(result["operation"], {"id": request["operationId"], "appliedRevision": first["revision"], "replayed": True})
        self.assertEqual(result["current"], {"date": TODAY, "revision": changed["revision"],
                                            "entry": changed["records"][TODAY], "setNumber": 3})
        status, _, other_browser = self.request("GET", "/api/log", cookie=self.phone)
        self.assertEqual(status, 200)
        entry = other_browser["records"][TODAY]
        self.assertEqual(entry["workouts"][SLOT][EXERCISE], [earlier, later, reps(12, side="right", plannedSetNumber=2)])
        self.assertEqual(entry["workouts"][SLOT][OTHER], [reps(10)])
        self.assertEqual(entry["notes"], "Independent note update")
        self.assertEqual(entry["proteinMeals"], 2)
        self.assertEqual(other_browser["records"][PREVIOUS], {"steps": 1000})
        self.assertEqual(self.receipt_count(), 1)

    def test_concurrent_retries_apply_once_and_changed_intent_cannot_reuse_key(self):
        request = self.operation()
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = list(pool.map(self.save, (request, request)))
        self.assertEqual(sorted([first["operation"]["replayed"], second["operation"]["replayed"]]), [False, True])
        changed = self.save({**request, "set": reps(14)}, status=409)
        self.assertEqual(changed["code"], "workout_set_operation_reused")
        logged = self.app.store.read()
        self.assertEqual(logged["revision"], 1)
        self.assertEqual(logged["records"][TODAY]["workouts"][SLOT][EXERCISE], [reps(12, side="right", plannedSetNumber=2)])
        self.assertEqual(self.receipt_count(), 1)

    def test_legacy_append_that_fills_the_target_row_conflicts_without_shifting_any_set(self):
        ordinary, later = reps(7), reps(9, plannedSetNumber=3)
        self.seed_sets([ordinary, later])
        stale = self.operation()
        changed = self.seed_sets([ordinary, later, reps(15)])
        error = self.save(stale, status=409)
        self.assertEqual(error["code"], "workout_set_conflict")
        self.assertEqual(self.app.store.read(), changed)
        after_undo = self.seed_sets([ordinary, later])
        self.assertEqual(self.save(stale, status=409), error)
        self.assertEqual(self.app.store.read(), after_undo)

    def test_positioned_edit_compares_only_this_set_and_preserves_current_annotations(self):
        original = {"durationSeconds": 24, "distanceMeters": 5.2, "resistance": "band-2", "side": "left"}
        self.seed_sets([{**original, "plannedSetNumber": 2, "setup": "Saved setup", "note": "Saved note"}])
        changed = {**original, "durationSeconds": 26, "side": "right", "setType": "drop", "rpe": 8.5}
        edit = self.operation(baseline={**original, "distanceMeters": 5.21, "setType": "work"}, set=changed)
        self.seed_sets([reps(4, plannedSetNumber=1),
                        {**original, "plannedSetNumber": 2, "setup": "Another tab setup", "note": "Another tab note"}])
        result = self.save(edit)
        self.assertEqual(result["current"]["setNumber"], 2)
        self.assertEqual(result["current"]["entry"]["workouts"][SLOT][EXERCISE], [reps(4, plannedSetNumber=1), {
            **changed, "plannedSetNumber": 2, "setup": "Another tab setup", "note": "Another tab note",
        }])
        self.assertEqual(self.save(self.operation(baseline=original), status=409)["code"], "workout_set_conflict")
        self.assertEqual(self.app.store.read()["revision"], result["current"]["revision"])

    def test_legacy_compact_edit_needs_original_revision_and_matching_order(self):
        first, later = reps(7), reps(8, plannedSetNumber=3)
        saved = self.seed_sets([{**first, "setup": "First setup"}, later, {**first, "note": "Second note"}])
        request = self.operation(target={"setNumber": 3}, baseline=first, compactBaseline=[first, later, first],
                                 compactRevision=saved["revision"], set=reps(11, side="right"))
        latest = self.seed_sets([{**first, "note": "Second note"}, later, {**first, "setup": "First setup"}])
        self.assertEqual(self.save(request, status=409)["code"], "workout_set_conflict")
        wrong_order = self.operation(target={"setNumber": 3}, baseline=first, compactBaseline=[later, first, first],
                                     compactRevision=latest["revision"], set=reps(11, side="right"))
        self.assertEqual(self.save(wrong_order, status=409)["code"], "workout_set_conflict")
        self.assertEqual(self.app.store.read(), latest)
        fresh = self.operation(target={"setNumber": 3}, baseline=first, compactBaseline=[first, later, first],
                                compactRevision=latest["revision"], set=reps(11, side="right"))
        result = self.save(fresh)
        self.assertEqual(result["current"]["setNumber"], 3)
        self.assertEqual(result["current"]["entry"]["workouts"][SLOT][EXERCISE], [
            {**first, "note": "Second note"}, later, reps(11, side="right", setup="First setup")])
        self.seed_sets([later, reps(11, side="right", setup="First setup")])
        self.assertIsNone(self.save(fresh)["current"]["setNumber"])

    def test_optional_clock_matches_active_date_and_receipt_replays_after_finish(self):
        self.assertEqual(self.request("POST", "/api/active-workout", cookie=self.browser,
                                     payload={"action": "start", "id": CLOCK, "date": TODAY, "slot": SLOT})[0], 200)
        self.assertEqual(self.save(self.operation(clockId=CLOCK, slot="wednesday"), status=409)["code"], "workout_set_conflict")
        prior = self.save(self.operation(date=PREVIOUS, slot="wednesday"))
        self.assertEqual(prior["current"]["date"], PREVIOUS)
        self.assertEqual(self.save(self.operation(date="2026-03-20"), status=400)["code"], "workout_set_date")
        request = self.operation(clockId=CLOCK)
        result = self.save(request)
        self.assertFalse(result["operation"]["replayed"])
        self.assertEqual(self.request("POST", "/api/active-workout", cookie=self.browser,
                                     payload={"action": "finish", "id": CLOCK, "revision": 1})[0], 200)
        self.assertTrue(self.save(request)["operation"]["replayed"])
        self.assertEqual(self.save(self.operation(clockId=CLOCK, target={"plannedSetNumber": 1}), status=409)["code"],
                         "workout_set_conflict")

    def test_unknown_exercise_and_full_session_do_not_write_partial_updates(self):
        invalid = self.save(self.operation(exerciseId="unplanned-exercise"), status=409)
        self.assertEqual(invalid["code"], "workout_set_conflict")
        full = {f"exercise-{index + 1}": [reps(1)] for index in range(16)}
        saved = self.app.store.write({TODAY: {"workouts": {SLOT: full}}}, 0)
        capacity = self.save(self.operation(), status=409)
        self.assertEqual(capacity["code"], "workout_set_conflict")
        self.assertEqual(self.app.store.read(), saved)

    def test_measurement_inputs_exclude_annotations_and_draft_scope_mismatch_never_retargets(self):
        rejected = [
            self.operation(set=reps(7, note="Synthetic private text")),
            self.operation(baseline=reps(7, setup="Synthetic setup text")),
            self.operation(set=reps(7, plannedSetNumber=3)),
            self.operation(target={"setNumber": 1}, baseline=reps(7), compactBaseline=[reps(7, note="Hidden")], compactRevision=0),
            self.operation(target={"setNumber": 1}, baseline=reps(7), compactBaseline=[reps(7)]),
        ]
        for request in rejected:
            with self.subTest(request=request):
                self.save(request, status=400)
        wrong_browser, headers, result = self.request("POST", LOG_SET_PATH, payload=self.operation(), cookie=self.phone)
        self.assertEqual((wrong_browser, result["code"]), (409, "workout_set_scope_changed"))
        self.assertNotEqual(headers[WORKOUT_DRAFT_SCOPE_HEADER], self.scope)
        old = self.operation(when=self.now - timedelta(days=91))
        self.assertEqual(self.save(old, status=410)["code"], "workout_set_operation_expired")
        future = self.operation(when=self.now + timedelta(minutes=6))
        self.assertEqual(self.save(future, status=400)["code"], "workout_set_clock")
        self.assertEqual(self.receipt_count(), 0)
        self.assertEqual(self.app.store.read(), {"revision": 0, "records": {}})
