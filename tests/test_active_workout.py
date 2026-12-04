"""Exercise the shared active workout clock with disposable owner sessions."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from datetime import UTC, datetime
from io import BytesIO, StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch
from urllib.parse import urlencode, urlsplit
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from manage import backup, restore
from portable import PortableApp


CLOCK = "/api/active-workout"
DURATION = "/api/workout-duration"
DURATION_ENTRIES = "/api/workout-duration-entries"
AGENT_DURATION = "/api/v1/progress/workout-duration"
AGENT_ACTIVE = "/api/v1/active-workout"
LOG = "/api/log"
HOST = "127.0.0.1:8780"
ORIGIN = f"http://{HOST}"
PASSWORD = "synthetic active workout owner password"
NOW = int(datetime(2026, 1, 6, 23, 0, 15, tzinfo=UTC).timestamp())
TODAY = "2026-01-07"
TOMORROW = "2026-01-08"
SLOT = "thursday"
ID = "a" * 32
OTHER_ID = "b" * 32
MANUAL_ID = "c" * 32


def start_payload(identifier=ID, date=TODAY, slot=SLOT):
    return {"action": "start", "id": identifier, "date": date, "slot": slot}


def action_payload(action, identifier, revision):
    return {"action": action, "id": identifier, "revision": revision}


def add_duration(identifier=MANUAL_ID, seconds=30, date=TODAY, slot=SLOT):
    return {"action": "add", "id": identifier, "date": date, "slot": slot, "seconds": seconds}


def update_duration(identifier, revision, seconds=None, excluded=False):
    return {"action": "update", "id": identifier, "revision": revision, "seconds": seconds, "excluded": excluded}


class ActiveWorkoutTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        password_file = directory / "owner-password"
        password_file.touch(mode=0o600)
        password_file.write_text(PASSWORD, encoding="ascii")
        self.configuration = {
            "FITNESSLOG_DB": str(directory / "journal.sqlite3"),
            "FITNESSLOG_PASSWORD_FILE": str(password_file),
            "FITNESSLOG_TIMEZONE": "Europe/Rome",
        }
        self.now = NOW
        self.enterContext(patch("active_workout.time", new=lambda: self.now))
        self.app = PortableApp(self.configuration)
        self.browser = self.sign_in()
        self.phone = self.sign_in()

    def send(self, method="GET", target=CLOCK, *, payload=None, form=None, cookie=None, origin=None, token=None, scope=None):
        parts = urlsplit(target)
        environ = {}
        setup_testing_defaults(environ)
        body = json.dumps(payload).encode() if payload is not None else b""
        content_type = "application/json"
        if form is not None:
            body = urlencode(form).encode()
            content_type = "application/x-www-form-urlencoded"
        environ.update(REQUEST_METHOD=method, PATH_INFO=parts.path, QUERY_STRING=parts.query, HTTP_HOST=HOST,
                       CONTENT_TYPE=content_type, CONTENT_LENGTH=str(len(body)), **{"wsgi.input": BytesIO(body)})
        if cookie is not None:
            environ["HTTP_COOKIE"] = cookie
        if origin is not None:
            environ["HTTP_ORIGIN"] = origin
        if token is not None:
            environ["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        if scope is not None:
            environ["HTTP_X_FITNESS_LOG_DRAFT_SCOPE"] = scope
        response = {}

        def start_response(status, headers):
            response.update(status=int(status.split()[0]), headers=dict(headers))

        content = b"".join(self.app(environ, start_response))
        return response["status"], response["headers"], json.loads(content) if content else None

    def sign_in(self):
        status, headers, _ = self.send("POST", "/login", form={"password": PASSWORD}, origin=ORIGIN)
        self.assertEqual(status, 303)
        return headers["Set-Cookie"].split(";", 1)[0]

    def owner(self, method="GET", target=CLOCK, *, payload=None, phone=False, expected=200):
        cookie = self.phone if phone else self.browser
        status, _, body = self.send(method, target, payload=payload, cookie=cookie, origin=ORIGIN)
        self.assertEqual(status, expected, body)
        if expected != 200:
            self.assertEqual(set(body), {"error"})
        return body

    def post(self, payload, *, phone=False, expected=200):
        return self.owner("POST", payload=payload, phone=phone, expected=expected)

    def test_owner_access_and_input_validation(self):
        for method in ("GET", "HEAD", "POST"):
            with self.subTest(method=method):
                self.assertEqual(self.send(method, payload=start_payload())[0], 401)
        self.assertNotEqual(self.browser, self.phone)
        self.assertEqual(self.send("POST", cookie=self.browser, payload=start_payload())[0], 403)
        for method in ("GET", "HEAD", "POST"):
            with self.subTest(cross_origin=method):
                status, _, _ = self.send(method, cookie=self.browser, origin="http://elsewhere.test",
                                         payload=start_payload())
                self.assertEqual(status, 403)
        self.owner("PUT", expected=405)
        status, headers, body = self.send(cookie=self.browser)
        self.assertEqual((status, body), (200, {"active": None, "completed": None, "serverNow": NOW}))
        self.assertEqual(headers["Cache-Control"], "no-store")
        status, head_headers, body = self.send("HEAD", cookie=self.browser)
        self.assertEqual((status, body), (200, None))
        self.assertEqual(head_headers["Content-Length"], headers["Content-Length"])

        for query in ("?date=2026-01-07", "?slot=thursday", "?date=2026-02-31&slot=thursday",
                      "?date=2026-01-07&slot=Thursday", "?date=2026-01-07&slot=thursday&slot=friday", "?foo=1"):
            with self.subTest(query=query):
                self.owner(target=CLOCK + query, expected=400)
        for payload in ({**start_payload(), "id": "A" * 32}, {**start_payload(), "slot": "weekend"},
                        {**start_payload(), "revision": 0}, {**start_payload(), "date": "2026-1-07"},
                        action_payload("pause", ID, True), action_payload("resume", ID, 0),
                        action_payload("unknown", ID, 1)):
            with self.subTest(payload=payload):
                self.post(payload, expected=400)
        for day in ("2026-01-06", TOMORROW):
            self.post(start_payload(date=day), expected=409)
        self.assertIsNone(self.owner()["active"])

    def test_agent_context_returns_only_sampled_active_time_and_preserves_midnight_slot(self):
        directory = Path(self.configuration["FITNESSLOG_DB"]).parent
        credentials = {}
        for name, scopes in (("read", ("workouts:read",)), ("write", ("workouts:write",)), ("expired", ("workouts:read",))):
            token_file = directory / name
            issued = self.app.agents.tokens.issue(name, scopes, 1, token_file)
            credentials[name] = (issued["id"], token_file.read_text().strip())
        reader, token = credentials["read"]
        with closing(self.app.store.connect()) as connection, connection:
            connection.execute("UPDATE agent_tokens SET expires_at = 0 WHERE id = ?", (credentials["expired"][0],))
        self.assertEqual(self.send(target=AGENT_ACTIVE)[0], 401)
        self.assertEqual(self.send(target=AGENT_ACTIVE, cookie=self.browser)[0], 401)
        self.assertEqual(self.send(target=AGENT_ACTIVE, token=credentials["expired"][1])[0], 401)
        self.assertEqual(self.send(target=AGENT_ACTIVE, token=credentials["write"][1])[0], 403)
        self.assertEqual(self.send(target=AGENT_ACTIVE, token=token, origin=ORIGIN)[0], 403)
        self.assertEqual(self.send(target=AGENT_ACTIVE + "?slot=thursday", token=token)[0], 400)
        self.assertEqual(self.send("POST", AGENT_ACTIVE, token=token, payload=start_payload())[0], 405)
        self.assertEqual(self.send(target=CLOCK, token=token)[0], 401)

        def expect(active, today):
            status, headers, response = self.send(target=AGENT_ACTIVE, token=token)
            self.assertEqual((status, headers["Cache-Control"]), (200, "no-store"))
            self.assertEqual(response, {"serverNow": self.now, "today": today, "active": active})
            return response["active"]

        # A manual, finished entry never substitutes for the active clock.
        self.owner("POST", DURATION_ENTRIES, payload=add_duration(seconds=30))
        expect(None, TODAY)
        baseline = self.owner("PUT", LOG, payload={"revision": 0, "records": {TODAY: {
            "workouts": {SLOT: {"floor-push-up": [{"resistance": "bodyweight", "reps": 6, "setup": "Private fixture setup"}]}},
        }}})
        midnight = int(datetime(2026, 1, 7, 23, tzinfo=UTC).timestamp())
        self.now = midnight - 6
        started = self.post(start_payload())["active"]
        expect({"date": TODAY, "slot": SLOT, "status": "running", "elapsedSeconds": 0}, TODAY)
        self.now = midnight + 2
        active = expect({"date": TODAY, "slot": SLOT, "status": "running", "elapsedSeconds": 8}, TOMORROW)
        location = {"date": active["date"], "weekday": active["slot"], "exerciseId": "floor-push-up"}
        status, _, sets = self.send(target="/api/v1/workout-sets/by-exercise?" + urlencode(location), token=token)
        self.assertEqual(status, 200)
        self.assertEqual(sets["sets"], [{**location, "setNumber": 1, "resistance": "bodyweight", "reps": 6}])
        status, _, body = self.send("HEAD", AGENT_ACTIVE, token=token)
        self.assertEqual((status, body), (200, None))
        self.assertEqual(self.owner()["active"], started, "The agent read must not update the owner clock.")
        self.now += 2
        self.post(action_payload("pause", ID, 1))
        self.now += 8
        expect({"date": TODAY, "slot": SLOT, "status": "paused", "elapsedSeconds": 10}, TOMORROW)
        self.post(action_payload("resume", ID, 2))
        self.now -= 1
        expect({"date": TODAY, "slot": SLOT, "status": "running", "elapsedSeconds": 10}, TOMORROW)
        self.now += 5
        expect({"date": TODAY, "slot": SLOT, "status": "running", "elapsedSeconds": 14}, TOMORROW)
        self.post(action_payload("finish", ID, 3))
        expect(None, TOMORROW)
        self.assertEqual(self.owner(target=LOG), baseline)

        current_read = self.app.active_workout.read_active_context

        def revoke_before_snapshot(require_reader):
            self.assertTrue(self.app.agents.tokens.revoke(reader))
            return current_read(require_reader)

        with patch.object(self.app.active_workout, "read_active_context", side_effect=revoke_before_snapshot):
            status, headers, _ = self.send(target=AGENT_ACTIVE, token=token)
        self.assertEqual((status, headers["WWW-Authenticate"]), (401, "Bearer"))
        self.assertEqual(self.send(target=AGENT_ACTIVE, token=token)[0], 401)

    def test_clock_survives_restart_and_serializes_owner_changes_without_writing_log(self):
        seeded = self.owner("PUT", LOG, payload={"revision": 0, "records": {TODAY: {
            "notes": "Keep the existing owner entry.",
            "workouts": {SLOT: {"floor-push-up": [{"resistance": "bodyweight", "reps": 4}]}},
        }}})
        started = {"id": ID, "date": TODAY, "slot": SLOT, "revision": 1, "status": "running",
                   "startedAt": NOW, "resumedAt": NOW, "elapsedSeconds": 0, "finishedAt": None}
        self.assertEqual(self.post(start_payload()), {"active": started, "completed": None, "serverNow": NOW})
        self.now += 34
        self.assertEqual(self.owner(phone=True), {"active": started, "completed": None, "serverNow": self.now})
        self.post(start_payload(OTHER_ID), phone=True, expected=409)
        self.post(start_payload(slot="friday"), phone=True, expected=409)
        pause = action_payload("pause", ID, 1)
        paused = {**started, "revision": 2, "status": "paused", "elapsedSeconds": 34, "resumedAt": None}
        self.assertEqual(self.post(pause, phone=True)["active"], paused)
        self.now += 90
        self.app = PortableApp(self.configuration)
        self.assertEqual(self.post(start_payload())["active"], paused)
        self.assertEqual(self.post(pause), {"active": paused, "completed": None, "serverNow": self.now})
        self.assertEqual(self.owner(phone=True)["active"], paused)
        resume = action_payload("resume", ID, 2)
        running = {**paused, "revision": 3, "status": "running", "resumedAt": self.now}
        self.assertEqual(self.post(resume)["active"], running)
        self.post(pause, phone=True, expected=409)
        self.now += 11
        finish = action_payload("finish", ID, 3)
        finished = {**running, "revision": 4, "status": "finished", "resumedAt": None,
                    "elapsedSeconds": 45, "finishedAt": self.now}
        self.assertEqual(self.post(finish, phone=True), {"active": None, "completed": finished, "serverNow": self.now})
        self.now += 30
        self.app = PortableApp(self.configuration)
        self.assertEqual(self.post(finish), {"active": None, "completed": finished, "serverNow": self.now})
        self.assertEqual(self.owner(target=LOG, phone=True), seeded)

    def test_exact_slot_history_and_reporting_midnight(self):
        midnight = int(datetime(2026, 1, 7, 23, tzinfo=UTC).timestamp())
        self.now = midnight - 3
        first = self.post(start_payload())["active"]
        self.now = midnight + 2
        self.assertEqual(self.post(start_payload(), phone=True)["active"], first)
        self.post(start_payload(OTHER_ID), phone=True, expected=409)
        first_finished = self.post(action_payload("finish", ID, 1), phone=True)["completed"]
        self.assertEqual((first_finished["date"], first_finished["elapsedSeconds"]), (TODAY, 5))
        self.assertEqual(self.post(start_payload(OTHER_ID, TOMORROW, "saturday"))["completed"], None)
        self.now += 2
        second_finished = self.post(action_payload("finish", OTHER_ID, 1))["completed"]
        self.assertEqual(self.owner()["completed"], second_finished)
        self.assertEqual(self.owner(target=f"{CLOCK}?date={TODAY}&slot={SLOT}")["completed"], first_finished)
        self.assertIsNone(self.owner(target=f"{CLOCK}?date={TODAY}&slot=saturday")["completed"])
        again = self.post(start_payload("c" * 32, TOMORROW, "saturday"))
        self.assertEqual(again["completed"], second_finished)
        self.assertEqual(again["active"]["slot"], "saturday")

    def test_managed_restore_preserves_clock_state_and_retires_sessions(self):
        _, headers, _ = self.send(target=LOG, cookie=self.browser)
        old_scope = headers["X-Fitness-Log-Draft-Scope"]
        self.post(start_payload())
        self.now += 3
        completed = self.post(action_payload("finish", ID, 1))["completed"]
        self.post(start_payload(OTHER_ID))
        self.now += 7
        paused = self.post(action_payload("pause", OTHER_ID, 1))["active"]
        original_database = Path(self.configuration["FITNESSLOG_DB"])
        snapshot = original_database.with_name("backup.sqlite3")
        restored = original_database.with_name("restored.sqlite3")
        with redirect_stdout(StringIO()):
            backup(original_database, snapshot)
            with snapshot.open("rb") as source:
                restore(restored, source)

        self.app = PortableApp({**self.configuration, "FITNESSLOG_DB": str(restored)})
        for old_cookie in (self.browser, self.phone):
            self.assertEqual(self.send(cookie=old_cookie)[0], 401)
        self.browser = self.sign_in()
        self.assertEqual(self.owner(), {"active": paused, "completed": completed, "serverNow": self.now})
        resume = action_payload("resume", OTHER_ID, paused["revision"])
        self.assertEqual(self.send("POST", payload=resume, cookie=self.browser, origin=ORIGIN, scope=old_scope)[0], 409)
        self.assertEqual(self.owner()["active"], paused)

    def test_scoped_timer_change_requires_the_original_login_and_replays_its_receipt(self):
        _, headers, _ = self.send(target=LOG, cookie=self.browser)
        scope = headers["X-Fitness-Log-Draft-Scope"]
        response = self.send("POST", payload=start_payload(), cookie=self.phone, origin=ORIGIN, scope=scope)
        self.assertEqual(response[0], 409)
        self.assertIsNone(self.owner()["active"])
        self.assertEqual(self.send("POST", payload=start_payload(), cookie=self.browser, origin=ORIGIN, scope="")[0], 400)
        response = self.send("POST", payload=start_payload(), cookie=self.browser, origin=ORIGIN, scope=scope)
        self.assertEqual(response[0], 200)
        self.assertEqual(self.send("POST", payload=start_payload(), cookie=self.browser, origin=ORIGIN, scope=scope), response)

    def finish_clock(self, number, started_at, seconds):
        start = datetime.fromisoformat(started_at)
        self.now = int(start.timestamp())
        identifier = f"{number:032x}"
        self.post(start_payload(identifier, start.date().isoformat()))
        self.now += seconds
        self.post(action_payload("finish", identifier, 1))

    def test_duration_buckets_use_finished_clocks_and_recorded_workout_dates(self):
        sessions = (
            ("2025-12-28T12:00:00+01:00", 60),
            ("2025-12-29T12:00:00+01:00", 30),
            ("2025-12-31T12:00:00+01:00", 0),
            ("2026-01-01T12:00:00+01:00", 70),
            ("2026-01-05T12:00:00+01:00", 19),
            ("2026-01-05T23:59:50+01:00", 20),
            ("2026-01-06T12:00:00+01:00", 0),
            # Record a later reporting day, then set the server clock back to prove the query caps dates.
            ("2026-01-08T12:00:00+01:00", 40),
        )
        for number, (started_at, seconds) in enumerate(sessions, 1):
            self.finish_clock(number, started_at, seconds)
        self.now = NOW + 20
        self.post(start_payload())
        self.now += 10
        report = {
            "week": "2026-01-05", "today": TODAY,
            "weeks": [
                {"week": "2025-12-15", "seconds": None, "sessions": 0, "days": 0},
                {"week": "2025-12-22", "seconds": 60, "sessions": 1, "days": 1},
                {"week": "2025-12-29", "seconds": 100, "sessions": 3, "days": 3},
                {"week": "2026-01-05", "seconds": 39, "sessions": 3, "days": 2},
            ],
            "comparison": {"week": "2025-12-29", "through": "2025-12-31", "seconds": 30, "sessions": 2, "days": 2},
            "daily": [{"date": "2026-01-05", "seconds": 39, "sessions": 2},
                      {"date": "2026-01-06", "seconds": 0, "sessions": 1}],
        }
        self.assertEqual(self.owner(target=DURATION), report)
        self.post(action_payload("pause", ID, 1))
        self.assertEqual(self.owner(target=DURATION), report)
        self.assertEqual(self.owner(target=f"{DURATION}?week=2026-02-02"), report)

        historical = self.owner(target=f"{DURATION}?week=2025-12-29&weeks=8")
        self.assertEqual((historical["week"], historical["today"]), ("2025-12-29", TODAY))
        self.assertEqual(len(historical["weeks"]), 8)
        self.assertEqual(historical["weeks"][-1], report["weeks"][-2])
        self.assertEqual(historical["comparison"], {"week": "2025-12-22", "through": "2025-12-28",
                                                   "seconds": 60, "sessions": 1, "days": 1})
        self.assertEqual(historical["daily"], [{"date": "2025-12-29", "seconds": 30, "sessions": 1},
                                              {"date": "2025-12-31", "seconds": 0, "sessions": 1},
                                              {"date": "2026-01-01", "seconds": 70, "sessions": 1}])

    def test_duration_requires_owner_session_or_a_workout_read_agent_grant(self):
        self.assertTrue(self.owner(target="/api/config")["features"]["workoutDuration"])
        self.post(start_payload())
        self.post(action_payload("finish", ID, 1))
        status, headers, report = self.send(target=DURATION, cookie=self.browser)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(report["weeks"][-1], {"week": "2026-01-05", "seconds": 0, "sessions": 1, "days": 1})
        self.assertEqual(report["comparison"], {"week": "2025-12-29", "through": "2025-12-31",
                                               "seconds": None, "sessions": 0, "days": 0})
        status, head_headers, body = self.send("HEAD", DURATION, cookie=self.browser)
        self.assertEqual((status, body), (200, None))
        self.assertEqual(head_headers["Content-Length"], headers["Content-Length"])
        self.assertEqual(self.send(target=DURATION)[0], 401)
        self.assertEqual(self.send(target=DURATION, cookie=self.browser, origin="http://elsewhere.test")[0], 403)
        self.owner("POST", DURATION, expected=405)
        for query in ("?week=1900-12-24", "?week=2026-01-06", "?week=2026-02-30", "?weeks=1", "?weeks=06",
                      "?weeks=4&weeks=8", "?extra=1"):
            with self.subTest(query=query):
                self.owner(target=DURATION + query, expected=400)
        for weeks in (12, 26):
            self.assertEqual(len(self.owner(target=f"{DURATION}?weeks={weeks}")["weeks"]), weeks)

        tokens = {}
        for grant in ("read", "write"):
            token_path = Path(self.configuration["FITNESSLOG_DB"]).with_name(f"{grant}.token")
            self.app.agents.tokens.issue(f"Fixture workout {grant}", (f"workouts:{grant}",), 1, token_path)
            tokens[grant] = token_path.read_text(encoding="ascii").strip()
        self.assertEqual(self.send(target=DURATION, token=tokens["read"])[0], 401)
        self.assertEqual(self.send(target=AGENT_DURATION, cookie=self.browser)[0], 401)
        self.assertEqual(self.send(target=AGENT_DURATION, token=tokens["write"])[0], 403)
        self.assertEqual(self.send(target=AGENT_DURATION, token=tokens["read"], origin=ORIGIN)[0], 403)
        self.assertEqual(self.send("POST", AGENT_DURATION, token=tokens["read"])[0], 405)
        status, _, agent_report = self.send(target=AGENT_DURATION, token=tokens["read"])
        self.assertEqual((status, agent_report), (200, report))
        earliest = "?week=1900-12-31&weeks=4"
        earliest_report = self.owner(target=DURATION + earliest)
        self.assertEqual(earliest_report["week"], "1900-12-31")
        self.assertEqual(earliest_report["weeks"][-1], {"week": "1900-12-31", "seconds": None, "sessions": 0, "days": 0})
        self.assertEqual(self.send(target=AGENT_DURATION + earliest, token=tokens["read"])[2], earliest_report)
        self.assertEqual(self.send(target=AGENT_DURATION + "?week=1900-12-24", token=tokens["read"])[0], 400)

    def duration_entries(self, date=TODAY, **query):
        return self.owner(target=f"{DURATION_ENTRIES}?{urlencode({'date': date, **query})}")

    def edit_duration(self, payload, *, phone=False, expected=200):
        reply = self.owner("POST", DURATION_ENTRIES, payload=payload, phone=phone, expected=expected)
        return reply["entry"] if expected == 200 else reply

    def test_scoped_duration_retry_rejects_another_session_and_preserves_the_original_entry(self):
        _, headers, _ = self.send(target="/api/log", cookie=self.browser)
        scope = headers["X-Fitness-Log-Draft-Scope"]
        payload = add_duration(seconds=435)
        self.assertEqual(self.send("POST", DURATION_ENTRIES, payload=payload, cookie=self.phone,
                                   origin=ORIGIN, scope=scope)[0], 409)
        self.assertEqual(self.duration_entries(), {"entries": [], "nextBefore": None})
        first = self.send("POST", DURATION_ENTRIES, payload=payload, cookie=self.browser, origin=ORIGIN, scope=scope)
        again = self.send("POST", DURATION_ENTRIES, payload=payload, cookie=self.browser, origin=ORIGIN, scope=scope)
        self.assertEqual(first[0], 200)
        self.assertEqual(first, again)
        self.assertEqual(self.duration_entries(), {"entries": [first[2]["entry"]], "nextBefore": None})
        self.assert_duration_total(435, 1)

    def assert_duration_total(self, seconds, sessions):
        report = self.owner(target=DURATION)
        self.assertEqual(report["weeks"][-1], {"week": "2026-01-05", "seconds": seconds,
                                                "sessions": sessions, "days": int(sessions > 0)})
        self.assertEqual(report["daily"], [] if not sessions else [{"date": TODAY, "seconds": seconds, "sessions": sessions}])
        return report

    def test_duration_entry_edits_survive_restart_and_update_owner_agent_totals(self):
        self.post(start_payload())
        self.now += 93
        self.post(action_payload("finish", ID, 1))
        timer = {"id": ID, "date": TODAY, "slot": SLOT, "revision": 0, "seconds": 93,
                 "originalSeconds": 93, "excluded": False, "source": "timer"}
        self.assertEqual(self.duration_entries(), {"entries": [timer], "nextBefore": None})
        self.edit_duration(add_duration(ID, seconds=93), expected=409)
        self.now += 1
        manual = {**timer, "id": MANUAL_ID, "seconds": 30, "originalSeconds": 30, "source": "manual"}
        self.assertEqual(self.edit_duration(add_duration(), phone=True), manual)
        self.assertEqual(self.owner()["completed"]["id"], MANUAL_ID)
        self.post(start_payload(OTHER_ID, slot="friday"), phone=True)
        self.now += 5
        self.post(action_payload("pause", OTHER_ID, 1))
        self.assertEqual(self.duration_entries(), {"entries": [manual, timer], "nextBefore": None})
        self.edit_duration(update_duration(OTHER_ID, 0, 500), expected=409)
        self.assert_duration_total(123, 2)

        original_edit = update_duration(ID, 0, 65)
        corrected = {**timer, "revision": 1, "seconds": 65}
        self.assertEqual(self.edit_duration(original_edit, phone=True), corrected)
        self.edit_duration(update_duration(ID, 0, 66), expected=409)
        self.assert_duration_total(95, 2)
        self.app = PortableApp(self.configuration)
        self.assertEqual(self.edit_duration(original_edit), corrected)
        self.assertEqual(self.duration_entries(), {"entries": [manual, corrected], "nextBefore": None})

        measured_zero = {**manual, "revision": 1, "seconds": 0}
        self.assertEqual(self.edit_duration(update_duration(MANUAL_ID, 0, 0)), measured_zero)
        self.assertEqual(self.edit_duration(add_duration(), phone=True), measured_zero)
        self.edit_duration(add_duration(seconds=31), phone=True, expected=409)
        self.assert_duration_total(65, 2)
        self.assertEqual(self.owner()["completed"]["elapsedSeconds"], 0)
        excluded_manual = {**measured_zero, "revision": 2, "excluded": True}
        self.assertEqual(self.edit_duration(update_duration(MANUAL_ID, 1, 0, True)), excluded_manual)
        report = self.assert_duration_total(65, 1)
        selected = self.owner(target=f"{CLOCK}?date={TODAY}&slot={SLOT}")
        self.assertEqual((selected["completed"]["id"], selected["completed"]["elapsedSeconds"]), (ID, 65))
        token_path = Path(self.configuration["FITNESSLOG_DB"]).with_name("duration-entries-read.token")
        self.app.agents.tokens.issue("Fixture duration reader", ("workouts:read",), 1, token_path)
        token = token_path.read_text(encoding="ascii").strip()
        status, _, agent_report = self.send(target=AGENT_DURATION, token=token)
        self.assertEqual((status, agent_report), (200, report))
        self.assertEqual(self.send(target=f"{DURATION_ENTRIES}?date={TODAY}", token=token)[0], 401)

        excluded_timer = self.edit_duration(update_duration(ID, 1, 65, True), phone=True)
        self.assertEqual(excluded_timer, {**corrected, "revision": 2, "excluded": True})
        self.assertIsNone(self.owner()["completed"])
        self.assert_duration_total(None, 0)
        self.assertEqual(self.duration_entries()["entries"], [excluded_manual, excluded_timer])
        self.assertEqual(self.edit_duration(update_duration(ID, 2)), {**timer, "revision": 3})
        self.assert_duration_total(93, 1)
        self.assertEqual(self.owner()["completed"]["elapsedSeconds"], 93)
        self.assertEqual(self.owner(target=LOG), {"revision": 0, "records": {}})

    def test_duration_entry_migration_preserves_legacy_timer_and_restore_keeps_correction(self):
        self.post(start_payload())
        self.now += 42
        original_clock = self.post(action_payload("finish", ID, 1))["completed"]
        with closing(self.app.store.connect()) as connection, connection:
            connection.execute("DROP TABLE workout_duration_edits")
            connection.execute("DROP INDEX active_workout_finished_date")

        self.app = PortableApp(self.configuration)
        self.assertEqual(self.owner()["completed"], original_clock)
        original_entry = {"id": ID, "date": TODAY, "slot": SLOT, "revision": 0, "seconds": 42,
                          "originalSeconds": 42, "excluded": False, "source": "timer"}
        self.assertEqual(self.duration_entries(), {"entries": [original_entry], "nextBefore": None})
        corrected_entry = {**original_entry, "revision": 1, "seconds": 90}
        self.assertEqual(self.edit_duration(update_duration(ID, 0, 90)), corrected_entry)
        database = Path(self.configuration["FITNESSLOG_DB"])
        snapshot = database.with_name("backup.sqlite3")
        restored = database.with_name("restored.sqlite3")
        with redirect_stdout(StringIO()):
            backup(database, snapshot)
            with snapshot.open("rb") as source:
                restore(restored, source)

        self.app = PortableApp({**self.configuration, "FITNESSLOG_DB": str(restored)})
        self.assertEqual(self.send(target=f"{DURATION_ENTRIES}?date={TODAY}", cookie=self.browser)[0], 401)
        self.browser = self.sign_in()
        self.assertEqual(self.duration_entries(), {"entries": [corrected_entry], "nextBefore": None})
        self.assertEqual(self.owner()["completed"], {**original_clock, "elapsedSeconds": 90})

    def test_concurrent_duration_add_retries_and_conflicting_updates(self):
        barrier = Barrier(2, timeout=5)

        def submit(cookie, payload):
            barrier.wait()
            return self.send("POST", DURATION_ENTRIES, cookie=cookie, origin=ORIGIN, payload=payload)

        with ThreadPoolExecutor(max_workers=2) as pool:
            actions = [pool.submit(submit, cookie, add_duration(seconds=30)) for cookie in (self.browser, self.phone)]
            replies = [future.result(timeout=10) for future in actions]
            self.assertEqual(replies[0], replies[1])
            self.assertEqual(replies[0][0], 200)
            actions = [pool.submit(submit, cookie, update_duration(MANUAL_ID, 0, seconds))
                       for cookie, seconds in ((self.browser, 45), (self.phone, 60))]
            replies = [future.result(timeout=10) for future in actions]
        self.assertCountEqual([status for status, _, _ in replies], [200, 409])
        accepted = next(body["entry"] for status, _, body in replies if status == 200)
        self.assertEqual(accepted["revision"], 1)
        self.assertEqual(accepted["originalSeconds"], 30)
        self.assertEqual(self.duration_entries(), {"entries": [accepted], "nextBefore": None})
        self.assertEqual(self.edit_duration(update_duration(MANUAL_ID, 0, accepted["seconds"]), phone=True), accepted)

    def test_duration_entries_pages_newest_first_and_stays_within_date(self):
        identifiers = [f"{index:032x}" for index in range(1, 23)]
        for identifier in identifiers:
            self.edit_duration(add_duration(identifier, seconds=86400))
        self.edit_duration(add_duration(date="2026-01-06"))
        self.edit_duration(update_duration(identifiers[-1], 0, excluded=True))
        first = self.duration_entries()
        self.assertEqual([row["id"] for row in first["entries"]], list(reversed(identifiers[2:])))
        self.assertTrue(first["entries"][0]["excluded"])
        self.assertEqual(first["entries"][0]["seconds"], 86400)
        self.assertIs(type(first["nextBefore"]), int)
        self.assertGreater(first["nextBefore"], 0)
        second = self.duration_entries(before=first["nextBefore"])
        self.assertEqual([row["id"] for row in second["entries"]], list(reversed(identifiers[:2])))
        self.assertIsNone(second["nextBefore"])
        self.assertEqual([row["id"] for row in self.duration_entries("2026-01-06")["entries"]], [MANUAL_ID])
        self.assertEqual(self.duration_entries(TOMORROW), {"entries": [], "nextBefore": None})

    def test_duration_entry_access_request_shape_and_limits(self):
        self.assertTrue(self.owner(target="/api/config")["features"]["workoutDurationEditing"])
        target = f"{DURATION_ENTRIES}?date={TODAY}"
        self.assertEqual(self.send(target=target)[0], 401)
        self.assertEqual(self.send("POST", DURATION_ENTRIES, payload=add_duration(), cookie=self.browser)[0], 403)
        self.assertEqual(self.send("POST", DURATION_ENTRIES, payload=add_duration(), cookie=self.browser,
                                   origin="http://elsewhere.test")[0], 403)
        status, headers, body = self.send(target=target, cookie=self.browser)
        self.assertEqual((status, body), (200, {"entries": [], "nextBefore": None}))
        self.assertEqual(headers["Cache-Control"], "no-store")
        status, head_headers, body = self.send("HEAD", target, cookie=self.browser)
        self.assertEqual((status, body), (200, None))
        self.assertEqual(head_headers["Content-Length"], headers["Content-Length"])
        self.owner("PUT", target, expected=405)
        for option in ("", "?date=2026-02-31", f"?date={TODAY}&before=0", f"?date={TODAY}&before=nan",
                       f"?date={TODAY}&before=1&before=2", f"?date={TODAY}&other=1"):
            with self.subTest(option=option):
                self.owner(target=DURATION_ENTRIES + option, expected=400)
        for payload in (add_duration(date=TOMORROW), add_duration(seconds=-1), add_duration(seconds=86401),
                        add_duration(seconds=True), add_duration(seconds=12.5), add_duration(seconds=None),
                        add_duration(slot="Thursday"), add_duration(identifier="A" * 32),
                        {**add_duration(), "revision": 0}, update_duration(ID, 0, excluded=0),
                        update_duration(ID, -1), {**update_duration(ID, 0), "date": TODAY}):
            with self.subTest(payload=payload):
                self.edit_duration(payload, expected=400)
        self.owner("POST", target, payload=add_duration(), expected=400)
        self.assertEqual(self.duration_entries(), {"entries": [], "nextBefore": None})

    def test_simultaneous_starts_and_identical_pause_retries(self):
        barrier = Barrier(2, timeout=5)

        def submit(cookie, payload):
            barrier.wait()
            return self.send("POST", cookie=cookie, origin=ORIGIN, payload=payload)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(submit, self.browser, start_payload()),
                       pool.submit(submit, self.phone, start_payload(OTHER_ID, slot="sunday"))]
            replies = [future.result(timeout=10) for future in results]
        self.assertCountEqual([status for status, _, _ in replies], [200, 409])
        winner = next(body["active"] for status, _, body in replies if status == 200)
        self.assertEqual(self.owner(phone=True)["active"], winner)
        self.now += 7
        pause = action_payload("pause", winner["id"], 1)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(submit, cookie, pause) for cookie in (self.browser, self.phone)]
            replies = [future.result(timeout=10) for future in results]
        self.assertEqual(replies[0], replies[1])
        self.assertEqual(replies[0][0], 200)
        self.assertEqual(replies[0][2]["active"], {**winner, "status": "paused", "revision": 2,
                                                   "elapsedSeconds": 7, "resumedAt": None})
