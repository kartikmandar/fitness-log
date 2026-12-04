"""Preserve sparse planned positions without changing compact workout-set order."""

from contextlib import closing, redirect_stdout
from copy import deepcopy
from datetime import UTC, datetime
from io import BytesIO, StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlencode, urlsplit
from uuid import uuid4
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from manage import backup, restore
from portable import PortableApp


NOW = datetime(2026, 8, 24, 12, tzinfo=UTC)
DAY = NOW.date().isoformat()
LOG = "/api/log"
OFFLINE = "/api/offline-workouts"
UNPOSITIONED = {"reps": 6, "resistance": "bodyweight"}
PLAIN = {"reps": 7, "resistance": "external-load", "load": 7.5, "unit": "lb"}
NOTE = "Keep a steady tempo."
POSITIONED = {**PLAIN, "plannedSetNumber": 2, "note": NOTE}


def workouts(*sets):
    return {"monday": {"floor-push-up": list(sets)}} if sets else {}


class PlannedSetNumbersTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.password = "synthetic-planned-set-numbers-owner"
        (self.root / "password").write_text(self.password, encoding="ascii")
        self.app = self.open_app("journal.sqlite3")
        self.cookie = self.sign_in()

    def open_app(self, name):
        app = PortableApp({
            "FITNESSLOG_DB": str(self.root / name), "FITNESSLOG_PASSWORD_FILE": str(self.root / "password"),
            "FITNESSLOG_TIMEZONE": "UTC",
        })
        app.offline_workouts.clock = lambda: NOW
        return app

    def sign_in(self):
        self.cookie = ""
        _, headers = self.request("/login", "POST", form={"password": self.password}, expected=303)
        return headers["Set-Cookie"].split(";", 1)[0]

    def request(self, target=LOG, method="GET", data=None, *, positions=True, notes=True, expected=200, form=None):
        parts = urlsplit(target)
        body = json.dumps(data).encode() if data is not None else b""
        content_type = "application/json"
        if form is not None:
            body, content_type = urlencode(form).encode(), "application/x-www-form-urlencoded"
        env = {}
        setup_testing_defaults(env)
        env.update(PATH_INFO=parts.path, QUERY_STRING=parts.query, REQUEST_METHOD=method, HTTP_HOST="127.0.0.1:8780",
                   HTTP_ORIGIN="http://127.0.0.1:8780", CONTENT_TYPE=content_type, CONTENT_LENGTH=str(len(body)))
        env["wsgi.input"] = BytesIO(body)
        env["HTTP_COOKIE"] = self.cookie
        if positions:
            env["HTTP_X_FITNESS_LOG_PLANNED_SET_NUMBERS"] = "1"
        if notes:
            env["HTTP_X_FITNESS_LOG_SET_NOTES"] = "1"
        if parts.path == OFFLINE:
            env["HTTP_X_FITNESS_LOG_SET_SIDES"] = "1"
        response = {}

        def capture(status, headers):
            response.update(status=int(status.split()[0]), headers=dict(headers))

        output = b"".join(self.app(env, capture))
        self.assertEqual(response["status"], expected, output)
        return json.loads(output) if output else None, response["headers"]

    def save(self, sessions, revision=0, **options):
        return self.request(LOG, "PUT", {"revision": revision, "records": {DAY: {"workouts": sessions}}}, **options)[0]

    def operation(self, baseline, sessions, *, keyed=True):
        view = self.request(OFFLINE)[0]
        payload = {"installation": view["installation"], "timezone": "UTC", "date": DAY,
                   "baseline": baseline, "workouts": sessions}
        if keyed:
            payload.update(writeEpoch=view["writeEpoch"], operationId=f"{int(NOW.timestamp() * 1000)}.{uuid4()}")
        return payload

    def receipts(self):
        with closing(self.app.store.connect()) as connection:
            return connection.execute("SELECT key, intent, outcome FROM offline_operation_receipts").fetchall()

    def test_owner_projections_preserve_both_fields_through_independent_legacy_edit(self):
        saved = self.save(workouts(POSITIONED, UNPOSITIONED))
        for positions, notes, expected in (
            (True, True, POSITIONED), (True, False, {**PLAIN, "plannedSetNumber": 2}),
            (False, True, {**PLAIN, "note": NOTE}), (False, False, PLAIN),
        ):
            with self.subTest(positions=positions, notes=notes):
                journal, headers = self.request(positions=positions, notes=notes)
                self.assertEqual(journal["records"][DAY]["workouts"], workouts(expected, UNPOSITIONED))
                self.assertEqual(self.request(method="HEAD", positions=positions, notes=notes), (None, headers))
                self.assertEqual(self.request(OFFLINE, positions=positions, notes=notes)[0]["workouts"],
                                 {DAY: workouts(expected, UNPOSITIONED)})
        legacy = workouts(PLAIN, UNPOSITIONED)
        legacy["monday"]["glute-bridge"] = [UNPOSITIONED]
        result = self.save(legacy, saved["revision"], positions=False, notes=False)
        self.assertEqual(result["records"][DAY]["workouts"], legacy)
        current = self.request()[0]["records"][DAY]["workouts"]
        self.assertEqual(current["monday"]["floor-push-up"], [POSITIONED, UNPOSITIONED])
        self.assertEqual(current["monday"]["glute-bridge"], [UNPOSITIONED])

    def test_invalid_or_duplicate_positions_and_legacy_group_edits_make_no_changes(self):
        saved = self.save(workouts(POSITIONED, UNPOSITIONED))
        for invalid in (None, True, 2.0, "2", 0, 9, -1, []):
            with self.subTest(invalid=invalid):
                self.save(workouts({**PLAIN, "plannedSetNumber": invalid}), saved["revision"], expected=400)
        duplicate = workouts(POSITIONED, {**UNPOSITIONED, "plannedSetNumber": 2})
        self.save(duplicate, saved["revision"], expected=400)
        self.request(OFFLINE, "PUT", self.operation(workouts(POSITIONED, UNPOSITIONED), duplicate), expected=400)
        for legacy in (workouts(UNPOSITIONED, PLAIN), workouts(PLAIN), {}, workouts(POSITIONED, UNPOSITIONED)):
            with self.subTest(legacy=legacy):
                self.save(legacy, saved["revision"], positions=False, notes=False, expected=409)
        for keyed in (False, True):
            self.request(OFFLINE, "PUT", self.operation(workouts(PLAIN, UNPOSITIONED), workouts(PLAIN), keyed=keyed),
                         positions=False, notes=False, expected=409)
        self.assertEqual(self.receipts(), [])
        self.assertEqual(self.app.store.read(), saved)

    def test_keyed_legacy_replay_keeps_receipt_and_projects_new_position(self):
        legacy = self.operation({}, workouts(PLAIN))
        applied, _ = self.request(OFFLINE, "PUT", legacy, positions=False)
        receipts = self.receipts()
        saved = self.save(workouts(POSITIONED), applied["current"]["revision"])
        replay, _ = self.request(OFFLINE, "PUT", legacy, positions=False)
        self.assertEqual(replay["operation"], {**applied["operation"], "replayed": True})
        self.assertEqual(replay["current"]["workouts"], workouts({**PLAIN, "note": NOTE}))
        self.assertEqual(replay["current"]["revision"], saved["revision"])
        self.assertEqual(self.receipts(), receipts)
        self.assertEqual(self.app.store.read(), saved)

    def test_capable_offline_and_legacy_independent_edits_survive_restore(self):
        actuals = workouts({**UNPOSITIONED, "plannedSetNumber": 4}, POSITIONED, UNPOSITIONED)
        update = self.operation({}, actuals)
        applied, _ = self.request(OFFLINE, "PUT", update)
        self.assertEqual(applied["current"]["workouts"], actuals)
        replay, _ = self.request(OFFLINE, "PUT", update)
        self.assertEqual(replay, {**applied, "operation": {**applied["operation"], "replayed": True}})
        alternate = deepcopy(update)
        alternate["workouts"]["monday"]["floor-push-up"][0]["plannedSetNumber"] = 3
        problem, _ = self.request(OFFLINE, "PUT", alternate, expected=409)
        self.assertEqual(problem["code"], "offline_operation_reused")

        baseline = workouts(UNPOSITIONED, PLAIN, UNPOSITIONED)
        legacy = deepcopy(baseline)
        legacy["monday"]["glute-bridge"] = [UNPOSITIONED]
        applied, _ = self.request(OFFLINE, "PUT", self.operation(baseline, legacy), positions=False, notes=False)
        self.assertEqual(applied["current"]["workouts"], legacy)
        actuals["monday"]["glute-bridge"] = [UNPOSITIONED]
        journal = self.request()[0]
        self.assertEqual(journal["records"][DAY]["workouts"], actuals)

        snapshot = self.root / "snapshot.sqlite3"
        with redirect_stdout(StringIO()):
            backup(self.app.store.path, snapshot)
            with snapshot.open("rb") as source:
                restore(self.root / "restored.sqlite3", source)
        self.app = self.open_app("restored.sqlite3")
        self.cookie = self.sign_in()
        self.assertEqual(self.request()[0], journal)
        self.assertEqual(self.request(OFFLINE)[0]["workouts"], {DAY: actuals})
