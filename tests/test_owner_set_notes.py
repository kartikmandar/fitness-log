"""Owner set notes survive connected writes and offline compatibility paths."""

from contextlib import closing
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import hmac
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlencode, urlsplit
from uuid import uuid4
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from portable import MAX_BODY, PortableApp


NOW = datetime(2026, 8, 24, 12, tzinfo=UTC)
DAY = NOW.date().isoformat()
HOST = "127.0.0.1:8780"
ORIGIN = f"http://{HOST}"
LOG = "/api/log"
LOG_DAY = f"{LOG}/day"
OFFLINE = "/api/offline-workouts"
PUSH = "floor-push-up"
BRIDGE = "glute-bridge"
SET = {"reps": 8, "resistance": "bodyweight", "setup": "Private bench setup"}
NOTE = "Pause at the top.\nKeep an even tempo."
ANNOTATED = {**SET, "note": NOTE}


class OwnerSetNotesTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        password = "synthetic-owner-set-notes-password"
        password_file = root / "password"
        password_file.write_text(password, encoding="ascii")
        self.app = PortableApp({
            "FITNESSLOG_DB": str(root / "journal.sqlite3"),
            "FITNESSLOG_PASSWORD_FILE": str(password_file),
            "FITNESSLOG_TIMEZONE": "UTC",
        })
        self.app.offline_workouts.clock = lambda: NOW
        self.cookie = None
        _, headers = self.request("/login", "POST", form={"password": password}, expected=303)
        self.cookie = headers["Set-Cookie"].split(";", 1)[0]

    def request(self, target=LOG, method="GET", data=None, *, capability=None, expected=200, form=None):
        parts = urlsplit(target)
        body = json.dumps(data).encode() if data is not None else b""
        content_type = "application/json"
        if form is not None:
            body, content_type = urlencode(form).encode(), "application/x-www-form-urlencoded"
        env = {}
        setup_testing_defaults(env)
        env.update(PATH_INFO=parts.path, QUERY_STRING=parts.query, REQUEST_METHOD=method, HTTP_HOST=HOST,
                   HTTP_ORIGIN=ORIGIN, CONTENT_TYPE=content_type, CONTENT_LENGTH=str(len(body)))
        env["wsgi.input"] = BytesIO(body)
        if self.cookie is not None:
            env["HTTP_COOKIE"] = self.cookie
        if capability is not None:
            env["HTTP_X_FITNESS_LOG_SET_NOTES"] = capability
        if parts.path == OFFLINE:
            env["HTTP_X_FITNESS_LOG_SET_SIDES"] = "1"
        response = {}

        def capture(status, headers):
            response.update(status=int(status.split()[0]), headers=dict(headers))

        output = b"".join(self.app(env, capture))
        self.assertEqual(response["status"], expected, output)
        return json.loads(output) if output else None, response["headers"]

    def write(self, records, revision=0, **options):
        return self.request(LOG, "PUT", {"revision": revision, "records": records}, **options)[0]

    @staticmethod
    def records(*sets, **entry):
        return {DAY: {**entry, "workouts": {"monday": {PUSH: list(sets)}}}}

    @staticmethod
    def sets(journal):
        return journal["records"][DAY]["workouts"]["monday"][PUSH]

    def offline_update(self, baseline, workouts, *, keyed=True):
        view = self.request(OFFLINE)[0]
        update = {"installation": view["installation"], "timezone": "UTC", "date": DAY,
                  "baseline": baseline, "workouts": workouts}
        if keyed:
            update.update(writeEpoch=view["writeEpoch"], operationId=f"{int(NOW.timestamp() * 1000)}.{uuid4()}")
        return update

    def receipts(self):
        with closing(self.app.store.connect()) as connection:
            return connection.execute("SELECT key, intent, outcome FROM offline_operation_receipts").fetchall()

    def test_connected_note_normalizes_and_remains_distinct_from_setup(self):
        literal = "<b>Keep steady.</b>\n\tTrack the last rep.\nDone."
        raw = "\ufeff\u00a0  <b>Keep steady.</b>\r\n\tTrack the last rep.\rDone. \u3000"
        limit = "🏋" * 120
        saved = self.write(self.records({**SET, "note": raw}, {**SET, "note": f" {limit} "},
                                        {**SET, "note": "\u00a0 \r\n\t\ufeff"}), capability="1")
        self.assertEqual(self.sets(saved), [{**SET, "note": literal}, {**SET, "note": limit}, SET])
        self.assertEqual(self.request(capability="1")[0], saved)
        visible, visible_headers = self.request()
        self.assertEqual(self.sets(visible), [SET, SET, SET])
        self.assertEqual(visible["revision"], saved["revision"])
        self.assertEqual(self.request(capability="0")[0], visible)
        self.assertEqual(self.request(method="HEAD"), (None, visible_headers))
        capable_headers = self.request(capability="1")[1]
        self.assertEqual(self.request(method="HEAD", capability="1"), (None, capable_headers))
        self.assertGreater(int(capable_headers["Content-Length"]), int(visible_headers["Content-Length"]))

    def test_note_validation_rejects_nontext_controls_and_utf16_overflow_atomically(self):
        self.write(self.records(ANNOTATED), capability="1")
        before = self.app.store.read()
        bad_values = (None, True, 4, [], {}, "a" * 241, "🏋" * 120 + "a", "a\x00b", "\x0btext",
                      "x\x1fy", "x\x7fy", "unpaired\ud800", "unpaired\udfff")
        for value in bad_values:
            with self.subTest(value=ascii(value)):
                self.write(self.records({**SET, "note": value}), revision=before["revision"],
                           capability="1", expected=400)
        self.assertEqual(self.app.store.read(), before)

    def test_owner_store_accepts_notes_internally_and_new_client_can_clear_them(self):
        entered = self.app.write_owner_log({"revision": 0, "records": self.records({**SET, "note": f" {NOTE} "})})
        self.assertEqual(self.sets(entered), [ANNOTATED])
        cleared = self.write(self.records({**SET, "note": " \r\n\t "}), entered["revision"], capability="1")
        self.assertEqual(self.sets(cleared), [SET])
        self.assertEqual(self.sets(self.request(capability="1")[0]), [SET])

    def test_legacy_connected_write_keeps_notes_and_allows_others_in_the_same_session(self):
        records = self.records(ANNOTATED, SET, notes="The day note", proteinMeals=1)
        records[DAY]["workouts"]["monday"][BRIDGE] = [SET]
        saved = self.write(records, capability="1")
        old = self.request()[0]
        entry = old["records"][DAY]
        entry.update(notes="Updated day note", proteinMeals=2)
        entry["workouts"]["monday"][BRIDGE] = [{**SET, "reps": 12}]
        legacy = self.write(old["records"], old["revision"])
        self.assertGreater(legacy["revision"], saved["revision"])
        self.assertEqual(self.sets(legacy), [SET, SET])
        self.assertEqual(legacy["records"][DAY], entry)
        current = self.request(capability="1")[0]
        self.assertEqual(self.sets(current), [ANNOTATED, SET])
        self.assertEqual(current["records"][DAY]["workouts"]["monday"][BRIDGE], [{**SET, "reps": 12}])
        self.assertEqual((current["records"][DAY]["notes"], current["records"][DAY]["proteinMeals"]), ("Updated day note", 2))

    def test_legacy_connected_protects_whole_annotated_group_and_rejects_injection(self):
        saved = self.write(self.records(ANNOTATED, SET), capability="1")
        rejected = (self.records(SET, {**SET, "reps": 9}), self.records(), {},
                    self.records(SET, {**SET, "note": "Injected"}), self.records(SET, {**SET, "note": " "}))
        for records in rejected:
            with self.subTest(records=records):
                problem = self.write(records, revision=saved["revision"], expected=409)
                self.assertRegex(problem["error"], r"(?i)reload|reopen|refresh")
                self.assertNotIn(NOTE, problem["error"])
                self.assertEqual(self.app.store.read(), saved)

    def test_scoped_day_write_preserves_notes_unrelated_days_and_revision_checks(self):
        earlier = "2026-08-20"
        initial = self.records(ANNOTATED, notes="Original")
        initial[earlier] = {"notes": "Keep this earlier day", "steps": 0}
        saved = self.write(initial, capability="1")
        owner_view, headers = self.request()
        scope = headers["X-Fitness-Log-Draft-Scope"]
        draft = {**owner_view["records"][DAY], "notes": "New manual observation"}
        request = {"date": DAY, "entry": draft, "revision": saved["revision"], "draftScope": scope}
        self.request(LOG_DAY, "PUT", {**request, "draftScope": "1" * 64}, expected=409)
        self.request(LOG_DAY, "PUT", {**request, "revision": saved["revision"] - 1}, expected=409)
        self.request(LOG_DAY, "PUT", {**request, "entry": {}}, expected=400)
        self.request(LOG_DAY, "PUT", {**request, "date": "2026-02-31"}, expected=400)
        self.request(LOG_DAY, "PUT", {**request, "restoreRotationHistory": True}, expected=400)
        self.assertEqual(self.app.store.read(), saved)

        updated, response_headers = self.request(LOG_DAY, "PUT", request)
        self.assertEqual(response_headers["X-Fitness-Log-Draft-Scope"], scope)
        self.assertEqual(updated, {"date": DAY, "entry": draft, "revision": saved["revision"] + 1})
        current = self.app.store.read()
        self.assertEqual(current["records"][earlier], saved["records"][earlier])
        self.assertEqual(self.sets(current), [ANNOTATED])

        self.request(LOG_DAY, "PUT", {**request, "entry": None, "revision": updated["revision"]}, expected=409)
        removed, _ = self.request(LOG_DAY, "PUT", {**request, "entry": None, "revision": updated["revision"]},
                                  capability="1")
        self.assertEqual(removed, {"date": DAY, "entry": None, "revision": updated["revision"] + 1})
        self.assertEqual(self.app.store.read()["records"], {earlier: saved["records"][earlier]})

    def test_day_write_succeeds_when_a_full_journal_save_exceeds_the_http_limit(self):
        first = datetime(1990, 1, 1, tzinfo=UTC).date()
        note = "x" * 2000
        count = MAX_BODY // len(note) + 1
        history = {(first + timedelta(days=index)).isoformat(): {"notes": note} for index in range(count)}
        initial = self.app.write_owner_log({"records": history, "revision": 0})
        self.write(history, initial["revision"], capability="1", expected=413)

        update = {"date": DAY, "entry": self.records(ANNOTATED)[DAY], "revision": initial["revision"]}
        response, headers = self.request(LOG_DAY, "PUT", update, capability="1")
        self.assertEqual(response["entry"]["workouts"]["monday"][PUSH], [ANNOTATED])
        self.assertLess(int(headers["Content-Length"]), 1500)
        latest = self.app.store.read()
        self.assertEqual(latest["revision"], initial["revision"] + 1)
        self.assertEqual(len(latest["records"]), count + 1)
        self.assertEqual(latest["records"][first.isoformat()]["notes"], note)

    def test_offline_legacy_retry_projects_current_notes_without_changing_original_receipt(self):
        plain = self.records(SET)[DAY]["workouts"]
        legacy = self.offline_update({}, plain)
        applied, _ = self.request(OFFLINE, "PUT", legacy)
        self.assertEqual(applied["operation"], {"id": legacy["operationId"], "appliedRevision": 1, "replayed": False})
        key = legacy["operationId"].encode("ascii")
        original_intent = [legacy["writeEpoch"], "UTC", [legacy["installation"], DAY, {}, plain, None, None]]
        digest = hmac.digest(key, json.dumps(original_intent, sort_keys=True, separators=(",", ":")).encode("ascii"), "sha256")
        self.assertEqual(self.receipts(), [(sha256(key).digest(), digest, "applied")])
        saved = self.write(self.records(ANNOTATED), applied["current"]["revision"], capability="1")

        legacy_view = self.request(OFFLINE + "?quick=1")[0]
        self.assertEqual(legacy_view["workouts"], {DAY: plain})
        decoded = self.request(OFFLINE + "?quick=1", capability="1")[0]
        self.assertEqual(decoded["workouts"], {DAY: self.records(ANNOTATED)[DAY]["workouts"]})
        replay, _ = self.request(OFFLINE, "PUT", legacy)
        self.assertEqual(replay["operation"], {**applied["operation"], "replayed": True})
        self.assertEqual(replay["current"]["workouts"], plain)
        self.assertEqual(replay["current"]["revision"], saved["revision"])
        self.assertEqual(self.receipts(), [(sha256(key).digest(), digest, "applied")])
        self.assertEqual(self.app.store.read(), saved)

    def test_legacy_offline_write_safely_keeps_unseen_notes_and_blocks_annotated_edits(self):
        saved = self.write(self.records(ANNOTATED), capability="1")
        plain = self.records(SET)[DAY]["workouts"]
        target = deepcopy(plain)
        target["monday"][BRIDGE] = [{**SET, "reps": 11}]
        legacy = self.offline_update(plain, target, keyed=False)
        applied, _ = self.request(OFFLINE, "PUT", legacy)
        self.assertEqual(applied["workouts"], target)
        self.assertGreater(applied["revision"], saved["revision"])
        current = self.app.store.read()
        self.assertEqual(self.sets(current), [ANNOTATED])
        self.assertEqual(current["records"][DAY]["workouts"]["monday"][BRIDGE], target["monday"][BRIDGE])

        edited = deepcopy(target)
        edited["monday"][PUSH][0]["reps"] = 9
        injected = deepcopy(target)
        injected["monday"][BRIDGE][0]["note"] = "Injected"
        for baseline, updated in ((target, edited), (target, {}), (target, injected), (injected, target)):
            with self.subTest(baseline=baseline, updated=updated):
                attempt = self.offline_update(baseline, updated)
                problem, _ = self.request(OFFLINE, "PUT", attempt, expected=409)
                self.assertRegex(problem["error"], r"(?i)reload|reopen|refresh")
                self.assertEqual(self.receipts(), [])
                self.assertEqual(self.app.store.read(), current)

    def test_capable_offline_note_write_and_retry_preserve_note_intent(self):
        raw = self.records({**SET, "note": " \ufeffA\r\nB\rC\t "})[DAY]["workouts"]
        normalized = self.records({**SET, "note": "A\nB\nC"})[DAY]["workouts"]
        update = self.offline_update({}, raw)
        applied, _ = self.request(OFFLINE, "PUT", update, capability="1")
        self.assertEqual(applied["current"]["workouts"], normalized)
        self.assertFalse(applied["operation"]["replayed"])
        replay, _ = self.request(OFFLINE, "PUT", {**update, "workouts": normalized}, capability="1")
        self.assertEqual(replay, {**applied, "operation": {**applied["operation"], "replayed": True}})
        changed = self.records({**SET, "note": "Updated"})[DAY]["workouts"]
        problem, _ = self.request(OFFLINE, "PUT", {**update, "workouts": changed}, capability="1", expected=409)
        self.assertEqual(problem["code"], "offline_operation_reused")
        self.assertEqual(self.sets(self.app.store.read()), [{**SET, "note": "A\nB\nC"}])
