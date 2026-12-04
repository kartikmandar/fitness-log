"""Verify the agent HTTP contract and its interaction with the owner log."""

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
import hashlib
import io
import json
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import urlencode, urlsplit
from uuid import uuid4
from wsgiref.util import setup_testing_defaults
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app"))

from agent_api import catalog_projection
from manage import backup, restore
from portable import LOGIN_LIMIT, PortableApp, agent_connection, packaged_detailed_demo_ids


ORIGIN = "http://127.0.0.1:8780"
DAY = "2024-01-03"
PASSWORD = "synthetic-password-for-agent-tests"
SET = {"date": DAY, "exerciseId": "floor-push-up", "reps": 8, "resistance": "bodyweight"}
READ = ("catalog:read", "routines:read", "workouts:read")
PLANNED_WRITE = ("routines:read", "workouts:read", "workouts:write")
BODY_MEASUREMENTS = "/api/v1/body-measurements"
BODY_MEASUREMENT_UPDATES = f"{BODY_MEASUREMENTS}/updates"
AGENT_CREDENTIALS = "/api/agent-credentials"
AGENT_ACTIVITY = f"{AGENT_CREDENTIALS}/activity"
MUSCLE_PROGRESS = "/api/v1/progress/muscles"
LEGACY_ALIAS = "openactivity-lib-1788127154785-e8w69v"
LEGACY_CANONICAL = "openbody-pull-up-band-assisted-3e8addc4e3"
LEGACY_RETIRED = "openactivity-lib-1775591936138-we2udo"
LEGACY_ROUTINE = {"id": "fixture-legacy", "name": "Private older workout", "exercises": [
    {"exerciseId": LEGACY_ALIAS, "sets": 2, "reps": 6},
    {"exerciseId": LEGACY_RETIRED, "sets": 2, "reps": 4},
]}


class AgentContractCase(unittest.TestCase):
    def setUp(self):
        created = self.enterContext(TemporaryDirectory())
        self.directory = Path(created)
        password_file = self.directory / "owner-password"
        password_file.write_text(PASSWORD)
        self.database = self.directory / "fitness.sqlite3"
        self.app = PortableApp({"FITNESSLOG_DB": str(self.database), "FITNESSLOG_PASSWORD_FILE": str(password_file)})

    def issue(self, label, scopes):
        destination = self.directory / label
        token = self.app.agents.tokens.issue(label, scopes, 1, destination)
        return token["id"], destination.read_text().strip()

    def request(self, target, method="GET", status=200, token=None, key=None, payload=None, headers=None, raw=None):
        path, query = urlsplit(target).path, urlsplit(target).query
        environ = {}
        setup_testing_defaults(environ)
        environ.update(PATH_INFO=path, REQUEST_METHOD=method, QUERY_STRING=query, HTTP_HOST="127.0.0.1:8780")
        if token:
            environ["HTTP_AUTHORIZATION"] = "Bearer " + token
        if key:
            environ["HTTP_IDEMPOTENCY_KEY"] = key
        data = json.dumps(payload).encode() if payload is not None else raw or b""
        if payload is not None:
            environ["CONTENT_TYPE"] = "application/json"
        environ["CONTENT_LENGTH"] = str(len(data))
        environ["wsgi.input"] = io.BytesIO(data)
        environ.update(headers or {})
        result = {}

        def start_response(line, response_headers):
            result.update(status=int(line.split()[0]), headers=dict(response_headers))

        encoded = b"".join(self.app(environ, start_response))
        self.assertEqual(result["status"], status, encoded)
        response_headers = result["headers"]
        if not encoded:
            return None, response_headers
        if response_headers.get("Content-Type", "").startswith("application/json"):
            return json.loads(encoded), response_headers
        return encoded, response_headers

    def log_set(self, token, key=None, status=201, payload=SET):
        return self.request("/api/v1/workout-sets", "POST", status, token, key, payload)

    def owner(self):
        _, login = self.request("/login", "POST", 303, raw=urlencode({"password": PASSWORD}).encode(),
                                headers={"CONTENT_TYPE": "application/x-www-form-urlencoded", "HTTP_ORIGIN": ORIGIN})
        return {"HTTP_COOKIE": login["Set-Cookie"].split(";", 1)[0], "HTTP_ORIGIN": ORIGIN}


class AgentContractTests(AgentContractCase):

    def test_owner_agent_activity_lists_accepted_changes_without_payloads(self):
        owner = self.owner()
        writer_id, writer = self.issue("Workout assistant", ("workouts:write",))
        _, drafter = self.issue("Routine assistant", ("routines:draft", "routines:read"))
        request_key = str(uuid4())
        draft_key = str(uuid4())
        self.request(AGENT_ACTIVITY, status=401)
        self.request(AGENT_ACTIVITY, status=401, token=writer)
        self.request(AGENT_ACTIVITY, status=403, headers={**owner, "HTTP_ORIGIN": "https://external.invalid"})
        self.request(AGENT_ACTIVITY, "POST", 405, headers=owner)
        empty, headers = self.request(AGENT_ACTIVITY, headers=owner)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(empty, {"entries": [], "nextBefore": None})
        now = int(datetime.now(UTC).timestamp())
        stamp = datetime.fromtimestamp(now, UTC).isoformat(timespec="milliseconds")
        routine = {"id": "activity-draft", "name": "Private proposed routine",
                   "exercises": [{"exerciseId": SET["exerciseId"], "sets": 2, "reps": 6}]}

        with patch("agent_api.time.time", return_value=now), patch("routine_drafts.now_timestamp", return_value=stamp):
            self.log_set(writer, request_key)
            _, replay = self.log_set(writer, request_key)
            self.assertEqual(replay["Idempotency-Replayed"], "true")
            self.log_set(writer, request_key, status=409, payload={**SET, "reps": 9})
            draft_request = {"baseRevision": 0, "routine": routine}
            self.request("/api/v1/routine-drafts", "POST", 201, drafter, draft_key, draft_request)
            _, replay = self.request("/api/v1/routine-drafts", "POST", 201, drafter, draft_key, draft_request)
            self.assertEqual(replay["Idempotency-Replayed"], "true")

        first, _ = self.request(f"{AGENT_ACTIVITY}?limit=1", headers=owner)
        self.assertEqual(first["entries"], [{"operation": "propose_routine_draft", "occurredAt": stamp,
                                             "credentialLabel": "Routine assistant"}])
        self.assertTrue(first["nextBefore"])

        # A newer write can arrive between pages without shifting the original window.
        with patch("agent_api.time.time", return_value=now + 1):
            self.log_set(writer, str(uuid4()))
        second, _ = self.request(f"{AGENT_ACTIVITY}?{urlencode({'before': first['nextBefore'], 'limit': 1})}", headers=owner)
        self.assertEqual(second, {"entries": [{"operation": "log_workout_set", "occurredAt": stamp,
                                               "credentialLabel": "Workout assistant"}], "nextBefore": None})
        self.app.agents.tokens.revoke(writer_id)
        visible, _ = self.request(AGENT_ACTIVITY, headers=owner)
        self.assertEqual(len(visible["entries"]), 3)
        self.assertEqual(visible["entries"][0]["credentialLabel"], "Workout assistant")
        for secret in (writer, drafter, request_key, draft_key, routine["name"], SET["exerciseId"], DAY):
            self.assertNotIn(secret, json.dumps(visible))

        # History remains usable when its credential label is absent.
        with closing(self.app.store.connect()) as connection, connection:
            connection.execute("DELETE FROM agent_tokens")
        orphaned, _ = self.request(AGENT_ACTIVITY, headers=owner)
        self.assertEqual(orphaned["entries"], [{**entry, "credentialLabel": None} for entry in visible["entries"]])

    def test_owner_agent_activity_validates_pagination_and_head(self):
        owner = self.owner()
        for query in ("limit=0", "limit=51", "limit=1&limit=2", "token=random", "before=", "before=999"):
            with self.subTest(query=query):
                self.request(f"{AGENT_ACTIVITY}?{query}", status=400, headers=owner)
        bad_date = urlencode({"before": "2026-02-31T01:00:00.000+00:00|0|1|1|1"})
        self.request(f"{AGENT_ACTIVITY}?{bad_date}", status=400, headers=owner)
        bad_bound = urlencode({"before": "2026-01-03T01:00:00.000+00:00|0|2|1|1"})
        self.request(f"{AGENT_ACTIVITY}?{bad_bound}", status=400, headers=owner)
        body, headers = self.request(AGENT_ACTIVITY, "HEAD", headers=owner)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIsNone(body)

    def test_owner_agent_activity_pagination_freezes_both_sources_and_orders_same_second(self):
        owner = self.owner()
        _, writer = self.issue("Workout assistant", ("workouts:write",))
        _, drafter = self.issue("Routine assistant", ("routines:draft", "routines:read"))
        now = int(datetime.now(UTC).timestamp())
        routine = {"id": "activity-draft", "name": "Private proposed routine",
                   "exercises": [{"exerciseId": SET["exerciseId"], "sets": 2, "reps": 6}]}

        def stamp(seconds):
            return datetime.fromtimestamp(seconds, UTC).isoformat(timespec="milliseconds")

        def propose(identifier, seconds):
            with patch("routine_drafts.now_timestamp", return_value=stamp(seconds)):
                self.request("/api/v1/routine-drafts", "POST", 201, drafter, str(uuid4()),
                             {"baseRevision": 0, "routine": {**routine, "id": identifier}})

        with patch("agent_api.time.time", return_value=now + 0.125):
            self.log_set(writer, str(uuid4()))
        propose("activity-draft", now + 0.5)
        first, _ = self.request(f"{AGENT_ACTIVITY}?limit=1", headers=owner)
        self.assertEqual(first["entries"][0]["operation"], "propose_routine_draft")

        # A concurrent write and a proposal can have earlier recorded times after a clock adjustment.
        with patch("agent_api.time.time", return_value=now + 0.25):
            self.log_set(writer, str(uuid4()))
        propose("another-activity-draft", now + 0.375)
        with patch("agent_api.time.time", return_value=now + 0.875):
            self.log_set(writer, str(uuid4()))

        after, _ = self.request(f"{AGENT_ACTIVITY}?{urlencode({'before': first['nextBefore']})}", headers=owner)
        self.assertEqual(after, {"entries": [{"operation": "log_workout_set", "occurredAt": stamp(now + 0.125),
                                              "credentialLabel": "Workout assistant"}], "nextBefore": None})
        refreshed, _ = self.request(AGENT_ACTIVITY, headers=owner)
        self.assertEqual([row["occurredAt"] for row in refreshed["entries"]],
                         [stamp(now + fraction) for fraction in (0.875, 0.5, 0.375, 0.25, 0.125)])

    def test_owner_agent_activity_survives_managed_restore(self):
        owner = self.owner()
        _, writer = self.issue("Workout helper", ("workouts:write",))
        _, drafter = self.issue("Routine helper", ("routines:draft", "routines:read"))
        write_key, draft_key = str(uuid4()), str(uuid4())
        write, _ = self.log_set(writer, write_key)
        routine = {"id": "activity-recovery", "name": "Synthetic accepted routine", "exercises": [
            {"exerciseId": SET["exerciseId"], "sets": 2, "reps": 6},
        ]}
        proposal = {"baseRevision": 0, "routine": routine}
        draft, _ = self.request("/api/v1/routine-drafts", "POST", 201, drafter, draft_key, proposal)
        apply_path = f"/api/routine-drafts/{draft['draftId']}/apply"
        applied, _ = self.request(apply_path, "POST", payload={"revision": 0}, headers=owner)
        self.assertEqual(applied["draft"]["status"], "applied")
        self.assertEqual(applied["plan"]["routines"], [routine])
        journal, _ = self.request("/api/log", headers=owner)
        activity, _ = self.request(AGENT_ACTIVITY, headers=owner)
        self.assertCountEqual([(entry["operation"], entry["credentialLabel"]) for entry in activity["entries"]], [
            ("log_workout_set", "Workout helper"), ("propose_routine_draft", "Routine helper"),
        ])

        original = self.app
        archive = self.directory / "activity-backup.sqlite3"
        backup(self.database, archive)
        recovery = self.directory / "recovery"
        recovery.mkdir()
        recovered_database = recovery / "fitness.sqlite3"
        recovered_password = recovery / "owner-password"
        recovered_password.write_text(PASSWORD)
        with archive.open("rb") as snapshot:
            restore(recovered_database, snapshot)
        self.app = PortableApp({"FITNESSLOG_DB": str(recovered_database),
                                "FITNESSLOG_PASSWORD_FILE": str(recovered_password)})

        self.request(AGENT_ACTIVITY, status=401, headers=owner)
        self.log_set(writer, write_key, status=401)
        self.request("/api/v1/routine-drafts", "POST", 401, drafter, draft_key, proposal)
        fresh_owner = self.owner()
        _, replacement = self.issue("Restored workout helper", ("workouts:write",))
        replay, headers = self.log_set(replacement, write_key)
        self.assertEqual(replay, write)
        self.assertEqual(headers["Idempotency-Replayed"], "true")
        self.assertEqual(self.request(AGENT_ACTIVITY, headers=fresh_owner)[0], activity)
        self.assertEqual(self.request("/api/log", headers=fresh_owner)[0], journal)
        self.assertEqual(self.request("/api/routines", headers=fresh_owner)[0], applied["plan"])
        self.assertEqual(self.request(apply_path, "POST", payload={"revision": 0}, headers=fresh_owner)[0], applied)

        self.app = original
        replay, headers = self.log_set(writer, write_key)
        self.assertEqual(replay, write)
        self.assertEqual(headers["Idempotency-Replayed"], "true")
        self.assertEqual(self.request("/api/log", headers=owner)[0], journal)
        self.assertEqual(self.request(AGENT_ACTIVITY, headers=owner)[0], activity)

    def test_muscle_progress_matches_reporting_week_and_keeps_private_data_scoped(self):
        class FixedClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2024, 1, 2, 23, 30, tzinfo=UTC).astimezone(tz)

        owner = self.owner()
        _, public = self.issue("muscles-public", ("workouts:read",))
        _, custom = self.issue("muscles-custom", ("routines:read", "workouts:read"))
        _, goals = self.issue("muscles-goals", ("workouts:read", "targets:read"))
        _, no_workouts = self.issue("muscles-denied", ("targets:read",))
        self.app.agents.timezone = ZoneInfo("Europe/Rome")
        plan = self.request("/api/routines", headers=owner)[0]
        self.request("/api/routines", "PUT", payload={**plan, "customExercises": [{
            "id": "private-hinge", "name": "Private custom exercise", "equipmentGroup": "bodyweight", "difficulty": "intermediate",
            "primaryMuscles": ["hamstrings"], "cue": "Private setup note",
        }]}, headers=owner)
        prefs = self.request("/api/preferences", "PUT", payload={
            "revision": 0, "muscleSetTargetChanges": {"abdominals": 12, "lats": 8}, "targetChanges": {"dailySteps": 7000},
        }, headers=owner)[0]

        work = {"resistance": "bodyweight", "reps": 8}
        warm = {**work, "setType": "warm-up"}
        records = {
            "2024-01-01": {"workouts": {"monday": {
                "floor-push-up": [warm, work, {**work, "setType": "drop"}],
                "short-curl-up": [work, {**work, "setType": "failure"}],
                LEGACY_ALIAS: [work], LEGACY_RETIRED: [work], "private-hinge": [work, work], "unknown-historical": [work],
            }}},
            "2024-01-04": {"workouts": {"thursday": {"floor-push-up": [work] * 4}}},
            "2023-12-25": {"workouts": {"monday": {"floor-push-up": [work]}}},
            "2023-12-30": {"workouts": {"saturday": {"floor-push-up": [work] * 4}}},
            "2023-12-11": {"workouts": {"monday": {"floor-push-up": [warm]}}},
        }
        journal = self.request("/api/log", "PUT", payload={"revision": 0, "records": records}, headers=owner)[0]
        with patch("agent_api.datetime", FixedClock):
            self.request(MUSCLE_PROGRESS, status=401)
            self.request(MUSCLE_PROGRESS, status=403, headers=owner)
            self.request(MUSCLE_PROGRESS, status=403, token=no_workouts)
            self.request(f"{MUSCLE_PROGRESS}?includeTargets=true", status=403, token=public)
            self.request(f"{MUSCLE_PROGRESS}?includeCustom=true", status=403, token=goals)
            for arguments in ("date=2024-01-04", "date=1900-12-31", "date=2024-2-2", "date=2024-02-31",
                              "includeCustom=True", "includeTargets=1", "includeTargets=true&includeTargets=false", "limit=10"):
                self.request(f"{MUSCLE_PROGRESS}?{arguments}", status=400, token=goals)

            result, headers = self.request(MUSCLE_PROGRESS, token=public)
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertEqual(result, {
                "date": "2024-01-03", "timezone": "Europe/Rome",
                "current": {"weekStart": "2024-01-01", "weekEnd": "2024-01-03", "totalWorkSets": 6,
                            "classifiedSets": 5, "unclassifiedSets": 1, "byMuscle": [
                                {"muscle": "abdominals", "sets": 2}, {"muscle": "chest", "sets": 2},
                                {"muscle": "triceps", "sets": 2}, {"muscle": "lats", "sets": 1},
                            ]},
                "previous": {"weekStart": "2023-12-25", "weekEnd": "2023-12-27", "totalWorkSets": 1,
                             "classifiedSets": 1, "unclassifiedSets": 0, "byMuscle": [
                                 {"muscle": "chest", "sets": 1}, {"muscle": "triceps", "sets": 1},
                             ]},
            })
            requested, _ = self.request(f"{MUSCLE_PROGRESS}?date=2024-01-01&includeTargets=true", token=goals)
            self.assertEqual(requested, {**result, "date": "2024-01-01", "targets": prefs["muscleSetTargets"]})
            self.assertNotIn("targets", self.request(MUSCLE_PROGRESS, token=goals)[0])
            previous, _ = self.request(f"{MUSCLE_PROGRESS}?date=2023-12-25&includeTargets=true", token=goals)
            self.assertEqual(previous["current"]["totalWorkSets"], 5)
            self.assertNotIn("targets", previous)
            self.assertIsNone(previous["previous"]["totalWorkSets"])
            warm_only, _ = self.request(f"{MUSCLE_PROGRESS}?date=2023-12-11", token=public)
            self.assertEqual(warm_only["current"]["totalWorkSets"], 0)
            opted_in, _ = self.request(f"{MUSCLE_PROGRESS}?includeCustom=true", token=custom)
            self.assertEqual(opted_in["current"]["totalWorkSets"], 9)
            self.assertEqual(opted_in["current"]["unclassifiedSets"], 2)
            self.assertIn({"muscle": "hamstrings", "sets": 2}, opted_in["current"]["byMuscle"])
            for private in ("private-hinge", "Private custom exercise", "Private setup note", "dailySteps"):
                self.assertNotIn(private, json.dumps([result, opted_in, requested]))
        self.assertEqual(self.request("/api/log", headers=owner)[0], journal)
        self.assertEqual(self.request("/api/preferences", headers=owner)[0], prefs)

    def test_owner_credential_uses_one_time_secret_and_can_be_revoked(self):
        _, general_reader = self.issue("general-reader", ("catalog:read",))
        owner = self.owner()
        request = {"label": "Synthetic Codex", "scopes": ["catalog:read"], "days": 7,
                   "requestId": uuid4().hex, "password": PASSWORD}
        self.request(AGENT_CREDENTIALS, status=401)
        self.request(AGENT_CREDENTIALS, status=401, token=general_reader)
        self.request(AGENT_CREDENTIALS, "POST", 401, token=general_reader, payload=request)
        self.request(AGENT_CREDENTIALS, "POST", 403, payload=request,
                     headers={"HTTP_COOKIE": owner["HTTP_COOKIE"]})
        self.request(AGENT_CREDENTIALS, "POST", 403, payload=request,
                     headers={**owner, "HTTP_SEC_FETCH_SITE": "cross-site"})
        self.request(AGENT_CREDENTIALS, "POST", 401, headers=owner,
                     payload={**request, "password": "Wrong password"})
        self.assertEqual(len(self.request(AGENT_CREDENTIALS, headers=owner)[0]["credentials"]), 1)

        issued, headers = self.request(AGENT_CREDENTIALS, "POST", 201, payload=request, headers=owner)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(set(issued), {"credential", "token"})
        credential, token = issued["credential"], issued["token"]
        self.assertEqual(credential["id"], request["requestId"])
        self.assertEqual(credential["label"], request["label"])
        self.assertEqual(credential["scopes"], ["catalog:read"])
        self.assertIsNone(credential["revokedAt"])
        self.assertEqual(datetime.fromisoformat(credential["expiresAt"]) - datetime.fromisoformat(credential["issuedAt"]),
                         timedelta(days=7))
        listed, listed_headers = self.request(AGENT_CREDENTIALS, headers=owner)
        self.assertEqual(listed_headers["Cache-Control"], "no-store")
        self.assertIs(listed["canIssue"], True)
        self.assertIn("measurements:write", listed["scopes"])
        self.assertIn(credential, listed["credentials"])
        self.assertNotIn(token, json.dumps(listed))

        duplicate, _ = self.request(AGENT_CREDENTIALS, "POST", 409, payload=request, headers=owner)
        self.assertNotIn(token, json.dumps(duplicate))
        self.assertEqual(self.request(AGENT_CREDENTIALS, headers=owner)[0], listed)
        self.request("/api/v1/exercises?limit=1", token=token)
        self.request(BODY_MEASUREMENTS, status=403, token=token)
        revoke = f"{AGENT_CREDENTIALS}/{credential['id']}/revoke"
        self.request(revoke, "GET", 405, headers=owner)
        self.request(revoke, "POST", 403, headers={**owner, "HTTP_ORIGIN": "https://example.test"})
        self.request(revoke, "POST", 400, payload={}, headers=owner)
        self.assertEqual(self.request(revoke, "POST", headers=owner)[0], {"revoked": True})
        self.assertEqual(self.request(revoke, "POST", headers=owner)[0], {"revoked": True})
        self.request("/api/v1/exercises?limit=1", status=401, token=token)
        current = self.request(AGENT_CREDENTIALS, headers=owner)[0]
        revoked = next(entry for entry in current["credentials"] if entry["id"] == credential["id"])
        self.assertIsNotNone(revoked["revokedAt"])
        self.assertNotIn(token, json.dumps(current))

        with closing(self.app.store.connect()) as connection:
            data = connection.execute(
                "SELECT id, digest, label, scopes FROM agent_tokens WHERE id = ?", (credential["id"],)
            ).fetchone()
        self.assertEqual(data[0], credential["id"])
        self.assertIsInstance(data[1], bytes)
        self.assertEqual(len(data[1]), 32)
        self.assertNotIn(token, repr(data))

    def test_server_console_only_installation_keeps_owner_list_and_revocation(self):
        self.app.browser_agent_issuance = False
        credential_id, token = self.issue("Provisioned from the console", ("catalog:read",))
        owner = self.owner()
        listing, _ = self.request(AGENT_CREDENTIALS, headers=owner)
        self.assertIs(listing["canIssue"], False)
        self.assertEqual([row["id"] for row in listing["credentials"]], [credential_id])
        self.assertNotIn(token, json.dumps(listing))
        payload = {"label": "Browser attempt", "scopes": ["catalog:read"], "days": 7,
                   "requestId": uuid4().hex, "password": PASSWORD}
        self.request(AGENT_CREDENTIALS, "POST", 403, headers=owner, payload=payload)
        self.assertEqual(self.request(AGENT_CREDENTIALS, headers=owner)[0], listing)
        revoke = f"{AGENT_CREDENTIALS}/{credential_id}/revoke"
        self.request(revoke, "POST", 401, token=token)
        self.request(revoke, "POST", 403, headers={**owner, "HTTP_ORIGIN": "https://unrelated.example"})
        self.assertEqual(self.request(revoke, "POST", headers=owner)[0], {"revoked": True})
        self.request("/api/v1/exercises?limit=1", status=401, token=token)

    def test_owner_sees_only_the_explicitly_configured_agent_endpoint(self):
        owner = self.owner()
        self.assertNotIn("connection", self.request(AGENT_CREDENTIALS, headers=owner)[0])
        _, token = self.issue("reader", ("catalog:read",))
        settings = {"FITNESSLOG_DB": str(self.database),
                    "FITNESSLOG_PASSWORD_FILE": str(self.directory / "owner-password")}
        for origin, expected in (
            ("https://Bridge.Example.test:8444/", {"endpoint": "https://bridge.example.test:8444/mcp", "hostOnly": False}),
            ("http://127.0.0.7:8781", {"endpoint": "http://127.0.0.7:8781/mcp", "hostOnly": True}),
            ("https://[::1]:8444", {"endpoint": "https://[::1]:8444/mcp", "hostOnly": True}),
        ):
            with self.subTest(origin=origin):
                self.app = PortableApp({**settings, "FITNESSLOG_MCP_HTTP_ORIGIN": origin})
                self.request(AGENT_CREDENTIALS, status=401)
                self.request(AGENT_CREDENTIALS, status=401, token=token)
                data, headers = self.request(AGENT_CREDENTIALS, headers=owner)
                self.assertEqual(headers["Cache-Control"], "no-store")
                self.assertEqual(data["connection"], expected)
                self.assertNotIn(token, json.dumps(data))
                self.assertNotIn("connection", self.request("/api/config", headers=owner)[0])

        for origin in ("http://bridge.example.test", "https://a..b", "https://a.-b", "https://bridge.test?",
                       "https://user:pass@bridge.test", "https://bridge.test/mcp", "https://bridge.test:0", "https://bridge.test\n"):
            with self.subTest(invalid=origin), self.assertRaisesRegex(ValueError, "FITNESSLOG_MCP_HTTP_ORIGIN"):
                agent_connection({"FITNESSLOG_MCP_HTTP_ORIGIN": origin})

    def test_owner_credential_applies_sign_in_throttle_and_validates_request(self):
        owner = self.owner()
        request = {"label": "Scoped credential", "scopes": ["catalog:read"], "days": 1,
                   "requestId": uuid4().hex, "password": PASSWORD}
        invalid = [{"label": []}, {"scopes": []}, {"scopes": [["catalog:read"]]}, {"scopes": "catalog:read"},
                   {"scopes": ["owner:admin"]}, {"days": True}, {"days": 366}, {"requestId": "bad"}, {"password": None}]
        for change in invalid:
            with self.subTest(change=change):
                self.request(AGENT_CREDENTIALS, "POST", 400, headers=owner, payload={**request, **change})

        for _ in range(LOGIN_LIMIT):
            self.request(AGENT_CREDENTIALS, "POST", 401, headers=owner, payload={**request, "password": "Wrong"})
        _, headers = self.request(AGENT_CREDENTIALS, "POST", 429, headers=owner, payload=request)
        self.assertGreater(int(headers["Retry-After"]), 0)
        self.assertEqual(self.request(AGENT_CREDENTIALS, headers=owner)[0]["credentials"], [])
        page, headers = self.request("/login", "POST", 429, raw=urlencode({"password": PASSWORD}).encode(),
                                     headers={"CONTENT_TYPE": "application/x-www-form-urlencoded", "HTTP_ORIGIN": ORIGIN})
        self.assertIn(b"Too many sign-in attempts", page)
        self.assertGreater(int(headers["Retry-After"]), 0)

    def test_signed_out_owner_session_cannot_issue_or_revoke_in_flight(self):
        token_id, token = self.issue("synthetic", ("catalog:read",))
        owner = self.owner()
        self.request("/logout", "POST", 303, headers=owner)
        request = {"label": "Scoped credential", "scopes": ["catalog:read"], "days": 1,
                   "requestId": uuid4().hex, "password": PASSWORD}
        # A check at dispatch can have succeeded just before a concurrent sign-out.
        with patch.object(self.app, "has_session", return_value=True):
            self.request(AGENT_CREDENTIALS, "POST", 401, headers=owner, payload=request)
            self.request(f"{AGENT_CREDENTIALS}/{token_id}/revoke", "POST", 401, headers=owner)
        self.assertEqual(len(self.app.agents.tokens.list()), 1)
        self.request("/api/v1/exercises?limit=1", token=token)

    def test_body_measurement_access_is_sparse_and_independent_from_synced_health(self):
        _, fitness_reader = self.issue("general-reader", READ + ("food:read",))
        _, reader = self.issue("measurement-reader", ("measurements:read",))
        _, writer = self.issue("measurement-writer", ("measurements:write",))
        owner = self.owner()
        old_fields = {"weight": 76.2, "proteinMeals": 2, "notes": "Private entry",
                      "health": {"weightKg": 77.5, "waistCm": 84.9, "bodyFatPct": 24.7}}
        self.request("/api/log", "PUT", headers=owner, payload={"revision": 0, "records": {DAY: old_fields}})
        target = f"{BODY_MEASUREMENTS}?date={DAY}"
        self.request(target, status=401)
        self.request(target, status=403, token=fitness_reader)
        self.request(target, status=403, token=writer)
        self.request(target, status=403, token=reader, headers={"HTTP_ORIGIN": ORIGIN})
        self.assertEqual(self.request(target, token=reader)[0], {"date": DAY, "weightKg": 76.2})
        self.assertEqual(self.request(f"{BODY_MEASUREMENTS}?date=2024-01-04", token=reader)[0], {"date": "2024-01-04"})
        self.request(f"{target}&includeHealth=1", status=400, token=reader)
        self.request(f"{target}&date={DAY}", status=400, token=reader)
        self.request(f"{BODY_MEASUREMENTS}?date=2024-02-30", status=400, token=reader)

        payload = {"date": DAY, "waistCm": 85.65, "expected": {"waistCm": None}}
        self.request(BODY_MEASUREMENT_UPDATES, "POST", 403, reader, str(uuid4()), payload)
        result, headers = self.request(BODY_MEASUREMENT_UPDATES, "POST", 200, writer, str(uuid4()), payload)
        self.assertEqual(result, {"date": DAY, "waistCm": 85.7})
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(self.request(target, token=reader)[0], {"date": DAY, "weightKg": 76.2, "waistCm": 85.7})
        log = self.request("/api/log", headers=owner)[0]["records"][DAY]
        self.assertEqual(log["waist"], 85.7)
        for field in old_fields:
            self.assertEqual(log[field], old_fields[field])

    def test_body_measurement_conflicts_are_atomic_and_receipts_are_bound_to_the_same_token(self):
        _, writer = self.issue("fill-only", ("measurements:write",))
        _, editor = self.issue("editor", ("measurements:read", "measurements:write"))
        _, other = self.issue("other-editor", ("measurements:read", "measurements:write"))
        owner = self.owner()
        initial = self.request("/api/log", "PUT", headers=owner, payload={
            "revision": 0, "records": {DAY: {"weight": 76, "waist": 84}, "2024-01-04": {"notes": "Other day"}}
        })[0]
        change = {"date": DAY, "weightKg": 75.4, "waistCm": 83.8, "expected": {"weightKg": 76, "waistCm": 84}}
        key = str(uuid4())
        self.request(BODY_MEASUREMENT_UPDATES, "POST", 403, writer, key, change)
        stale = {**change, "expected": {"weightKg": 76, "waistCm": 84.1}}
        self.request(BODY_MEASUREMENT_UPDATES, "POST", 409, editor, key, stale)
        self.assertEqual(self.request("/api/log", headers=owner)[0], initial)
        saved, _ = self.request(BODY_MEASUREMENT_UPDATES, "POST", 200, editor, key, change)
        self.assertEqual(saved, {"date": DAY, "weightKg": 75.4, "waistCm": 83.8})
        # A new solo correction to weight must not overwrite the already-saved waist.
        next_payload = {"date": DAY, "weightKg": 75, "expected": {"weightKg": 75.4}}
        self.request(BODY_MEASUREMENT_UPDATES, "POST", 200, editor, str(uuid4()), next_payload)
        replay, headers = self.request(BODY_MEASUREMENT_UPDATES, "POST", 200, editor, key, change)
        self.assertEqual(replay, saved)
        self.assertEqual(headers["Idempotency-Replayed"], "true")
        self.request(BODY_MEASUREMENT_UPDATES, "POST", 409, editor, key, {**change, "weightKg": 75.41})
        self.request(BODY_MEASUREMENT_UPDATES, "POST", 409, other, key, change)
        current = self.request("/api/log", headers=owner)[0]
        self.assertEqual(current["revision"], initial["revision"] + 2)
        self.assertEqual(current["records"][DAY], {**initial["records"][DAY], "weight": 75, "waist": 83.8})
        self.assertEqual(current["records"]["2024-01-04"], initial["records"]["2024-01-04"])

    def test_body_measurements_reject_uncanonical_expectations_and_invalid_values(self):
        _, editor = self.issue("editor", ("measurements:read", "measurements:write"))
        valid = {"date": DAY, "weightKg": 76.2, "expected": {"weightKg": None}}
        invalid = [
            {**valid, "date": None}, {**valid, "date": "9999-12-31"}, {**valid, "weightKg": True},
            {**valid, "weightKg": "76.2"}, {**valid, "weightKg": None}, {**valid, "weightKg": float("inf")},
            {**valid, "weightKg": 0}, {**valid, "weightKg": 1001}, {**valid, "expected": {"weightKg": 76.23}},
            {**valid, "expected": {"waistCm": None}}, {**valid, "expected": {"weightKg": None, "waistCm": None}},
            {**valid, "waistCm": 2001, "expected": {"weightKg": None, "waistCm": None}}, {**valid, "health": {}},
        ]
        for payload in invalid:
            with self.subTest(payload=payload):
                self.request(BODY_MEASUREMENT_UPDATES, "POST", 400, editor, str(uuid4()), payload)
        self.assertEqual(self.request("/api/log", headers=self.owner())[0]["records"], {})

    def test_body_measurement_without_a_date_retries_the_original_reporting_day_after_midnight(self):
        _, editor = self.issue("editor", ("measurements:read", "measurements:write"))
        key = str(uuid4())
        payload = {"weightKg": 76.2, "expected": {"weightKg": None}}
        with patch("agent_api.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime.fromisoformat("2026-03-15T23:59:59+01:00")
            first, _ = self.request(BODY_MEASUREMENT_UPDATES, "POST", 200, editor, key, payload)
            self.assertEqual(first, {"date": "2026-03-15", "weightKg": 76.2})
            self.assertEqual(self.request(BODY_MEASUREMENTS, token=editor)[0], first)
            clock.now.return_value = datetime.fromisoformat("2026-03-16T00:00:01+01:00")
            self.assertEqual(self.request(BODY_MEASUREMENTS, token=editor)[0], {"date": "2026-03-16"})
            replay, headers = self.request(BODY_MEASUREMENT_UPDATES, "POST", 200, editor, key, payload)
            self.assertEqual(replay, first)
            self.assertEqual(headers["Idempotency-Replayed"], "true")
            current, _ = self.request(BODY_MEASUREMENT_UPDATES, "POST", 200, editor, str(uuid4()), payload)
            self.assertEqual(current, {"date": "2026-03-16", "weightKg": 76.2})

    def test_exercise_progress_groups_work_by_side_and_private_setup_and_pages_one_revision(self):
        token_id, reader = self.issue("progress-reader", ("workouts:read",))
        _, writer = self.issue("progress-writer", ("workouts:write",))
        owner = self.owner()
        exercise = "single-arm-band-row"
        first = {"resistance": "band-2", "side": "left", "setup": "Private rack A"}
        second = {**first, "setup": "Private rack B"}
        extra = {"resistance": "bodyweight", "load": 3.5, "unit": "lb", "reps": 6}
        path = "/api/v1/progress/exercise"
        target = f"{path}?exerciseId={exercise}&through={DAY}&weeks=4"
        records = {
            "2023-12-19": {"workouts": {"sunday": {exercise: [{**first, "reps": 7}, {**second, "reps": 3}]}},
                           "notes": "Private journal", "steps": 4100},
            "2023-12-26": {"workouts": {"monday": {exercise: [
                {**first, "durationSeconds": 20, "distanceMeters": 0.1}, {**first, "durationSeconds": 40},
                {**first, "distanceMeters": 0.2}, {**first, "reps": 90, "setType": "warm-up"},
                {**first, "side": "right", "reps": 12}, extra,
            ]}}},
            DAY: {"workouts": {"monday": {exercise: [{**first, "reps": 5, "setType": "drop"}]},
                              "thursday": {exercise: [{**first, "reps": 9, "setType": "failure"}]}}},
            "2024-01-04": {"workouts": {"thursday": {exercise: [{**first, "reps": 73}]}}},
        }
        journal = self.request("/api/log", "PUT", payload={"revision": 0, "records": records}, headers=owner)[0]
        reply = self.request(target, token=reader)[0]
        self.assertEqual(reply, {
            "exerciseId": exercise, "through": DAY, "revision": journal["revision"],
            "weekStarts": ["2023-12-11", "2023-12-18", "2023-12-25", "2024-01-01"], "nextOffset": None,
            "items": [
                {"group": 1, "side": "left", "resistance": "band-2", "weeks": [
                    {"weekStart": "2023-12-18", "sets": 1, "reps": {"total": 7, "sets": 1}},
                    {"weekStart": "2023-12-25", "sets": 3, "durationSeconds": {"total": 60, "sets": 2},
                     "distanceMeters": {"total": 0.3, "sets": 2}},
                    {"weekStart": "2024-01-01", "sets": 2, "reps": {"total": 14, "sets": 2}},
                ]},
                {"group": 2, "side": "left", "resistance": "band-2", "weeks": [
                    {"weekStart": "2023-12-18", "sets": 1, "reps": {"total": 3, "sets": 1}},
                ]},
                {"group": 3, "side": "right", "resistance": "band-2", "weeks": [
                    {"weekStart": "2023-12-25", "sets": 1, "reps": {"total": 12, "sets": 1}},
                ]},
                {"group": 4, "side": "unlabelled", "resistance": "bodyweight", "load": 3.5, "unit": "lb", "weeks": [
                    {"weekStart": "2023-12-25", "sets": 1, "reps": {"total": 6, "sets": 1}},
                ]},
            ],
        })
        self.assertEqual(self.request(target + "&side=left", token=reader)[0]["items"], reply["items"][:2])
        unlabelled = self.request(target + "&side=unlabelled", token=reader)[0]["items"]
        self.assertEqual(unlabelled, [{**reply["items"][3], "group": 1}])
        start = self.request(target + "&limit=1", token=reader)[0]
        self.assertEqual((start["nextOffset"], start["items"]), (1, reply["items"][:1]))
        second_request = f"{target}&offset=1&revision={start['revision']}&limit=2"
        middle = self.request(second_request, token=reader)[0]
        self.assertEqual((middle["nextOffset"], middle["items"]), (3, reply["items"][1:3]))
        last = self.request(f"{target}&offset=3&revision={start['revision']}", token=reader)[0]
        self.assertEqual((last["nextOffset"], last["items"]), (None, reply["items"][3:]))
        self.assertEqual(self.request(f"{target}&offset=6272&revision={start['revision']}", token=reader)[0]["items"], [])
        self.assertEqual(self.request("/api/log", headers=owner)[0], journal)
        self.request("/api/log", "PUT", headers=owner, payload={"revision": journal["revision"],
                                                              "records": {**records, DAY: {"strength": True}}})
        self.request(second_request, status=409, token=reader)
        self.request(target, status=401, headers={"HTTP_COOKIE": owner["HTTP_COOKIE"]})
        self.request(target, status=403, token=writer)
        self.request(target, status=403, token=reader, headers={"HTTP_ORIGIN": ORIGIN})
        self.assertIsNone(self.request(target, "HEAD", token=reader)[0])
        self.assertTrue(self.app.agents.tokens.revoke(token_id))
        self.request(target, status=401, token=reader)

    def test_exercise_progress_validates_bounds_and_keeps_custom_ids_scoped(self):
        _, public_reader = self.issue("public-progress", ("workouts:read",))
        _, custom_reader = self.issue("private-progress", ("workouts:read", "routines:read"))
        public = "floor-push-up"
        hidden = "fixture-private-lift"
        self.app.routines.write({**self.app.routines.read(), "customExercises": [
            {"id": exercise, "name": "Private movement", "cue": "Private cue", "equipmentGroup": "bodyweight",
             "difficulty": "unknown"} for exercise in (public, hidden)
        ]})
        path = "/api/v1/progress/exercise"
        for exercise in (public, hidden, "missing-lift"):
            self.request(f"{path}?exerciseId={exercise}", status=404, token=public_reader)
        self.request(f"{path}?exerciseId={hidden}&includeCustom=true", status=403, token=public_reader)
        response = self.request(f"{path}?exerciseId={hidden}&includeCustom=true", token=custom_reader)[0]
        self.assertEqual((response["exerciseId"], len(response["weekStarts"]), response["items"]), (hidden, 8, []))
        boundary = self.request(f"{path}?exerciseId=glute-bridge&through=1901-01-01&weeks=16", token=public_reader)[0]
        self.assertEqual((boundary["weekStarts"], boundary["items"]), (["1900-12-31"], []))
        root = f"{path}?exerciseId=glute-bridge"
        for tail in ("&offset=1", f"&offset=1&through={DAY}", "&offset=1&revision=0", "&offset=6273", "&limit=25",
                     "&weeks=17", "&weeks=0", "&through=2026-02-31", "&through=9999-12-31", "&side=both", "&side=",
                     "&week=2", "&includeCustom=True", "&revision=9007199254740992", "&weeks=1&weeks=2"):
            with self.subTest(tail=tail):
                self.request(root + tail, status=400, token=public_reader)

    def test_exercise_history_preserves_side_filters_order_and_original_set_numbers(self):
        _, reader = self.issue("history-reader", ("workouts:read",))
        owner = self.owner()
        exercise = "single-arm-band-row"
        path = "/api/v1/workout-history"
        query = urlencode({"exerciseId": exercise, "through": DAY})
        base = {"resistance": "band-2", "reps": 6}

        def dated(sets):
            return {"workouts": {"monday": {exercise: sets}}}

        earlier = {(date.fromisoformat(DAY) - timedelta(days=offset)).isoformat(): dated([base])
                   for offset in range(1, 11)}
        journal = self.request("/api/log", "PUT", payload={"revision": 0, "records": {**earlier,
            "2024-01-04": dated([{**base, "reps": 50}]),
            DAY: {"workouts": {
                "monday": {exercise: [{**base, "reps": 8, "side": "left", "rir": 0, "setup": "Private setup"},
                                      {**base, "side": "right", "setType": "warm-up"},
                                      {**base, "reps": 10, "side": "left", "rpe": 8.5}]},
                "wednesday": {exercise: [{**base, "side": "right", "reps": 11}], "floor-push-up": [base]},
            }, "steps": 4100, "notes": "Private journal notes"},
        }}, headers=owner)[0]
        root = f"{path}?{query}"
        latest = self.request(root, token=reader)[0]
        self.assertEqual((latest["exerciseId"], latest["through"], len(latest["sessions"])), (exercise, DAY, 8))
        self.assertEqual([(item["date"], item["weekday"]) for item in latest["sessions"][:3]],
                         [(DAY, "monday"), (DAY, "wednesday"), ("2024-01-02", "monday")])
        self.assertEqual(len(self.request(root + "&limit=12", token=reader)[0]["sessions"]), 12)
        self.assertEqual([item["setNumber"] for item in latest["sessions"][0]["sets"]], [1, 2, 3])
        self.assertEqual(latest["sessions"][0]["sets"][1]["setType"], "warm-up")
        self.assertNotIn("Private", json.dumps(latest))
        self.assertNotIn("steps", json.dumps(latest))

        left = self.request(root + "&side=left", token=reader)[0]["sessions"]
        self.assertEqual(left, [{"date": DAY, "weekday": "monday", "sets": [
            {"date": DAY, "weekday": "monday", "exerciseId": exercise, "setNumber": 1,
             "side": "left", "resistance": "band-2", "reps": 8, "rir": 0},
            {"date": DAY, "weekday": "monday", "exerciseId": exercise, "setNumber": 3,
             "side": "left", "resistance": "band-2", "reps": 10, "rpe": 8.5},
        ]}])
        right = self.request(root + "&side=right&limit=1", token=reader)[0]["sessions"]
        self.assertEqual([(item["weekday"], item["sets"][0]["setNumber"]) for item in right], [("monday", 2)])
        unlabelled = self.request(root + "&side=unlabelled", token=reader)[0]["sessions"]
        self.assertEqual(unlabelled[0]["date"], "2024-01-02")
        self.assertNotIn("side", unlabelled[0]["sets"][0])
        default = self.request(f"{path}?exerciseId={exercise}", token=reader)[0]
        self.assertEqual(default["through"], datetime.now(self.app.agents.timezone).date().isoformat())
        self.assertEqual(default["sessions"][0]["date"], "2024-01-04")
        self.assertEqual(self.request("/api/log", headers=owner)[0], journal)

    def test_exercise_history_does_not_discover_hidden_or_custom_ids_without_opt_in(self):
        _, reader = self.issue("history-private-reader", ("workouts:read",))
        _, planner = self.issue("history-planner", ("workouts:read", "routines:read"))
        _, writer = self.issue("history-writer", ("workouts:write",))
        owner = self.owner()
        path = "/api/v1/workout-history"
        private_id, shadowed, unknown = "private-training-id", "glute-bridge", "unregistered-history-id"
        self.app.routines.write({**self.app.routines.read(), "customExercises": [
            {"id": exercise_id, "name": "Private exercise title", "cue": "Private cue",
             "equipmentGroup": "bodyweight", "difficulty": "unknown"}
            for exercise_id in (private_id, shadowed)
        ]})
        saved = self.request("/api/log", "PUT", payload={"revision": 0, "records": {DAY: {"workouts": {
            "wednesday": {exercise_id: [{"resistance": "bodyweight", "reps": count, "setup": "Private notes"}]
                          for count, exercise_id in enumerate((private_id, shadowed, unknown, LEGACY_ALIAS,
                                                               LEGACY_RETIRED, LEGACY_CANONICAL), 1)}
        }}}}, headers=owner)[0]

        unavailable = {"error": "This exercise is unavailable."}
        for exercise_id in (private_id, shadowed, unknown):
            target = f"{path}?exerciseId={exercise_id}"
            self.assertEqual(self.request(target, status=404, token=reader)[0], unavailable)
            self.assertEqual(self.request(target, status=404, token=planner)[0], unavailable)
            self.request(target + "&includeCustom=true", status=403, token=reader)
            if exercise_id == unknown:
                self.assertEqual(self.request(target + "&includeCustom=true", status=404, token=planner)[0], unavailable)
            else:
                found = self.request(target + "&includeCustom=true", token=planner)[0]
                self.assertEqual(found["sessions"][0]["sets"][0]["exerciseId"], exercise_id)
                self.assertNotIn("Private", json.dumps(found))

        for count, exercise_id in enumerate((LEGACY_ALIAS, LEGACY_RETIRED, LEGACY_CANONICAL), 4):
            found = self.request(f"{path}?exerciseId={exercise_id}", token=reader)[0]
            self.assertEqual(len(found["sessions"][0]["sets"]), 1)
            self.assertEqual(found["sessions"][0]["sets"][0]["reps"], count)
            self.assertEqual(found["sessions"][0]["sets"][0]["exerciseId"], exercise_id)
        empty = f"{path}?exerciseId=floor-push-up&through={DAY}"
        self.assertEqual(self.request(empty, token=reader)[0], {"exerciseId": "floor-push-up", "through": DAY, "sessions": []})
        self.request(empty, status=401, headers={"HTTP_COOKIE": owner["HTTP_COOKIE"]})
        self.request(empty, status=403, token=writer)
        self.request(empty, status=403, token=reader, headers={"HTTP_ORIGIN": ORIGIN})
        self.assertIsNone(self.request(empty, "HEAD", token=reader)[0])
        self.assertEqual(self.request(empty, "POST", 405, token=reader)[1]["Allow"], "GET, HEAD")
        for suffix in ("", "?exerciseId=", "?exerciseId=Invalid", "?exerciseId=floor-push-up&through=2024-02-30",
                       "?exerciseId=floor-push-up&through=9999-12-31", "?exerciseId=floor-push-up&through=1900-12-31",
                       "?exerciseId=floor-push-up&limit=0", "?exerciseId=floor-push-up&limit=13",
                       "?exerciseId=floor-push-up&limit=1&limit=2", "?exerciseId=floor-push-up&side=both",
                       "?exerciseId=floor-push-up&side=", "?exerciseId=floor-push-up&includeCustom=True"):
            self.request(path + suffix, status=400, token=reader)
        self.assertEqual(self.request("/api/log", headers=owner)[0], saved)

    def test_workout_day_lists_only_permitted_saved_slots_and_counts(self):
        reader_id, reader = self.issue("day-reader", ("workouts:read",))
        _, planner = self.issue("day-planner", ("workouts:read", "routines:read"))
        _, writer = self.issue("day-writer", ("workouts:write",))
        owner = self.owner()
        path = "/api/v1/workout-day"
        lookup = f"{path}?date={DAY}"
        archived_id = "archived-private-exercise"
        custom_id = "current-private-exercise"
        shadowed_id = "oedb-154"
        redirected_id = "oedb-1313"
        retired_id = "oedb-1114"
        custom = [{"id": exercise_id, "name": "Private exercise title", "cue": "Private cue",
                   "equipmentGroup": "bodyweight", "difficulty": "unknown"}
                  for exercise_id in (archived_id, custom_id, shadowed_id)]
        plan = self.app.routines.write({**self.app.routines.read(), "customExercises": custom})
        work_set = {"resistance": "bodyweight", "reps": 4, "setup": "Private set setup"}
        log, _ = self.request("/api/log", "PUT", payload={"revision": 0, "restoreRotationHistory": True, "records": {
            DAY: {
                "workouts": {
                    "wednesday": {retired_id: [work_set], "floor-push-up": [work_set, work_set]},
                    "monday": {redirected_id: [work_set, work_set], "floor-push-up": [work_set], "glute-bridge": []},
                    "tuesday": {shadowed_id: [work_set]},
                    "thursday": {custom_id: [work_set]},
                    "friday": {archived_id: [work_set], "unregistered-id": [work_set]},
                },
                "quickWorkout": {"slot": "wednesday", "exercises": [
                    {"exerciseId": "floor-push-up", "name": "Private workout name"},
                ]},
                "notes": "Private journal note", "steps": 4100, "sleepMinutes": 420, "kneeNext": 2,
                "rotationCompletion": {"rotationId": "old-rotation", "ordinal": 0, "routineId": "old-routine"},
            },
            "2024-01-04": {"steps": 1200, "notes": "A day with health data only"},
        }}, headers=owner)
        saved_plan = self.app.routines.write({**plan, "customExercises": custom[1:]})

        public = {"date": DAY, "revision": log["revision"], "slots": {
            "monday": [{"exerciseId": "floor-push-up", "setCount": 1}, {"exerciseId": redirected_id, "setCount": 2}],
            "wednesday": [{"exerciseId": "floor-push-up", "setCount": 2}, {"exerciseId": retired_id, "setCount": 1}],
        }}
        actual = self.request(lookup, token=reader)[0]
        self.assertEqual(actual, public)
        self.assertEqual(list(actual["slots"]), ["monday", "wednesday"])
        self.assertEqual(self.request(lookup, token=planner)[0], public)
        self.assertEqual(self.request(lookup + "&includeCustom=false", token=reader)[0], public)
        private_opt_in = self.request(lookup + "&includeCustom=true", token=planner)[0]
        self.assertEqual(private_opt_in, {**public, "slots": {**public["slots"],
            "tuesday": [{"exerciseId": shadowed_id, "setCount": 1}],
            "thursday": [{"exerciseId": custom_id, "setCount": 1}],
        }})
        self.assertEqual(list(private_opt_in["slots"]), ["monday", "tuesday", "wednesday", "thursday"])
        for day in ("2024-01-04", "2024-01-01"):
            self.assertEqual(self.request(f"{path}?date={day}", token=reader)[0], {
                "date": day, "revision": log["revision"], "slots": {},
            })

        self.request(lookup, status=401, headers={"HTTP_COOKIE": owner["HTTP_COOKIE"]})
        self.request(lookup, status=403, token=writer)
        self.request(lookup + "&includeCustom=true", status=403, token=reader)
        self.request(lookup, status=403, token=reader, headers={"HTTP_ORIGIN": ORIGIN})
        self.assertIsNone(self.request(lookup, "HEAD", token=reader)[0])
        self.assertEqual(self.request(lookup, "POST", 405, token=reader)[1]["Allow"], "GET, HEAD")
        for target in (path, f"{path}?date=1900-12-31", f"{path}?date=2026-02-30", f"{path}?date=9999-12-31",
                       f"{lookup}&date={DAY}", f"{lookup}&limit=1", f"{lookup}&includeCustom=True",
                       f"{lookup}&includeCustom=false&includeCustom=true"):
            with self.subTest(target=target):
                self.request(target, status=400, token=reader)
        self.assertEqual(self.request("/api/log", headers=owner)[0], log)
        self.assertEqual(self.app.routines.read(), saved_plan)
        self.assertTrue(self.app.agents.tokens.revoke(reader_id))
        self.request(lookup, status=401, token=reader)

    def test_workout_sessions_list_visible_saved_slots_across_an_inclusive_window(self):
        token_id, reader = self.issue("sessions-reader", ("workouts:read",))
        _, planner = self.issue("sessions-planner", ("workouts:read", "routines:read"))
        _, writer = self.issue("sessions-writer", ("workouts:write",))
        owner = self.owner()
        path = "/api/v1/workout-sessions"
        custom = {"id": "fixture-custom", "name": "Private exercise title", "cue": "Private cue",
                  "equipmentGroup": "bodyweight", "difficulty": "unknown"}
        plan = self.app.routines.write({**self.app.routines.read(), "customExercises": [custom]})
        work = {"reps": 5, "resistance": "bodyweight", "setup": "Private setup"}
        warm_up = {**work, "setType": "warm-up"}
        rotation = {"rotationId": "fixture-rotation", "ordinal": 0, "routineId": "fixture-routine"}
        journal, _ = self.request("/api/log", "PUT", payload={"revision": 0, "restoreRotationHistory": True, "records": {
            "2024-01-01": {"rotationCompletion": rotation, "notes": "Private journal"},
            "2024-01-02": {"exerciseSwaps": {"monday": {"floor-push-up": "glute-bridge"}}, "strength": True},
            DAY: {
                "workouts": {
                    "wednesday": {"floor-push-up": [work], custom["id"]: [work, work]},
                    "monday": {LEGACY_RETIRED: [warm_up], "floor-push-up": [work, work]},
                    "sunday": {"archived-custom": [work]},
                },
                "quickWorkout": {"slot": "wednesday", "exercises": [
                    {"exerciseId": "floor-push-up", "name": "Private Quick Workout name"},
                    {"exerciseId": custom["id"], "name": "Private custom name"},
                ]},
                "steps": 4100,
            },
            "2024-01-04": {"workouts": {"saturday": {custom["id"]: [work]}}},
            "2024-01-05": {"workouts": {"sunday": {"glute-bridge": [work]}}},
            "2023-12-20": {"workouts": {"monday": {"floor-push-up": [work]}}},
        }}, headers=owner)

        public = [
            {"date": DAY, "weekday": "monday", "kind": "standard", "exerciseCount": 2, "setCount": 3},
            {"date": DAY, "weekday": "wednesday", "kind": "quick", "exerciseCount": 1, "setCount": 1},
        ]
        query = f"{path}?through=2024-01-04"
        expected = {"from": "2023-12-22", "through": "2024-01-04", "revision": journal["revision"], "sessions": public}
        actual, headers = self.request(query, token=reader)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(actual, expected)
        self.assertEqual(self.request(query, token=planner)[0], expected)
        private = [{"date": "2024-01-04", "weekday": "saturday", "kind": "standard", "exerciseCount": 1, "setCount": 1},
                   public[0], {**public[1], "exerciseCount": 2, "setCount": 3}]
        self.assertEqual(self.request(query + "&includeCustom=true", token=planner)[0], {**expected, "sessions": private})
        self.assertEqual(self.request(query + "&from=2023-11-10", token=reader)[0], {
            **expected, "from": "2023-11-10", "sessions": [*public, {**public[0], "date": "2023-12-20",
                                                                 "exerciseCount": 1, "setCount": 1}],
        })
        self.assertEqual(self.request(path + "?through=1901-01-01", token=reader)[0], {
            "from": "1901-01-01", "through": "1901-01-01", "revision": journal["revision"], "sessions": [],
        })
        # A UTC instant near midnight falls on the following reporting date in the configured timezone.
        self.app.agents.timezone = ZoneInfo("Pacific/Kiritimati")
        instant = datetime(2024, 1, 4, 12, 0, tzinfo=UTC)
        with patch("agent_api.datetime") as clock:
            clock.now.side_effect = lambda zone: instant.astimezone(zone)
            self.assertEqual(self.request(path, token=reader)[0], {
                **expected, "from": "2023-12-23", "through": "2024-01-05",
                "sessions": [{**public[0], "date": "2024-01-05", "weekday": "sunday", "exerciseCount": 1, "setCount": 1}, *public],
            })

        self.request(query, status=401, headers={"HTTP_COOKIE": owner["HTTP_COOKIE"]})
        self.request(query, status=403, token=writer)
        self.request(query + "&includeCustom=true", status=403, token=reader)
        self.request(query, status=403, token=reader, headers={"HTTP_ORIGIN": ORIGIN})
        self.assertIsNone(self.request(query, "HEAD", token=reader)[0])
        self.assertEqual(self.request(query, "POST", 405, token=reader)[1]["Allow"], "GET, HEAD")
        for suffix in ("&through=2024-01-03", "&from=2023-11-09", "&from=2024-01-05", "&from=1900-12-31",
                       "&from=2024-02-30", "&includeCustom=True", "&includeCustom=", "&limit=1", "&from=9999-12-31"):
            with self.subTest(suffix=suffix):
                self.request(query + suffix, status=400, token=reader)
        self.assertEqual(self.request("/api/log", headers=owner)[0], journal)
        self.assertEqual(self.app.routines.read(), plan)
        self.assertTrue(self.app.agents.tokens.revoke(token_id))
        self.request(query, status=401, token=reader)

    def test_workout_schedule_reads_scoped_future_assignments_and_keeps_rotation_conditional(self):
        token_id, reader = self.issue("schedule-reader", ("routines:read", "workouts:read"))
        _, plan_only = self.issue("schedule-routines", ("routines:read",))
        _, journal_only = self.issue("schedule-journal", ("workouts:read",))
        owner = self.owner()
        base = "/api/v1/workout-schedule"
        weekly = {"id": "fixture-weekly", "name": "Base strength"}
        rotation_a = {"id": "fixture-a", "name": "Rotation A"}
        rotation_b = {"id": "fixture-b", "name": "Rotation B"}
        block = {"id": "fixture-block", "name": "Private program name", "weeks": [{"monday": rotation_b["id"]}]}
        plan = self.app.routines.write({
            "revision": 0, "customExercises": [],
            "routines": [{**routine, "exercises": [{"exerciseId": "floor-push-up", "sets": 3, "reps": 10}]}
                         for routine in (weekly, rotation_a, rotation_b)],
            "schedule": {"wednesday": weekly["id"], "tuesday": weekly["id"]},
            "dateOverrides": {"2024-01-05": weekly["id"], "2024-01-10": None, "2024-01-11": weekly["id"]},
            "programs": [block], "activeProgram": {"programId": block["id"], "startDate": "2024-01-08"},
            "rotation": {"id": "fixture-rotation", "startDate": "2024-01-04", "routineIds": [rotation_a["id"], rotation_b["id"]]},
        })
        journal = self.app.store.write({"2024-01-03": {
            "workouts": {"wednesday": {"floor-push-up": [{"reps": 7, "resistance": "bodyweight", "setup": "Private rack"}]}},
            "notes": "Private note",
        }}, 0)
        context = {"planRevision": plan["revision"], "journalRevision": journal["revision"]}

        def item(day, weekday, source, status, routine, **optional):
            return {"date": f"2024-01-{day:02d}", "weekday": weekday, "source": source,
                    "status": status, "routine": routine, **optional}

        self.app.agents.timezone = ZoneInfo("Pacific/Kiritimati")
        with patch("agent_api.datetime") as clock:
            instant = datetime(2024, 1, 2, 12, 0, tzinfo=UTC)
            clock.now.side_effect = lambda zone: instant.astimezone(zone)
            program = {"week": 1, "totalWeeks": 1}
            first = {"from": "2024-01-03", "through": "2024-01-09", "today": "2024-01-03", **context, "items": [
                item(3, "wednesday", "weekly", "scheduled", weekly),
                item(4, "thursday", "rotation", "conditional", None),
                item(5, "friday", "override", "scheduled", weekly),
                item(6, "saturday", "rotation", "conditional", None),
                item(7, "sunday", "rotation", "conditional", None),
                item(8, "monday", "program", "scheduled", rotation_b, program=program),
                item(9, "tuesday", "program", "rest", None, program=program),
            ]}
            actual, headers = self.request(base, token=reader)
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertEqual(actual, first)
            selected = self.request(base + "?date=2024-01-10&days=2", token=reader)[0]
            self.assertEqual(selected, {**first, "from": "2024-01-10", "through": "2024-01-11", "items": [
                item(10, "wednesday", "override", "skipped", None, program=program),
                item(11, "thursday", "override", "scheduled", weekly, program=program),
            ]})
            self.assertEqual(len(self.request(base + "?days=28", token=reader)[0]["items"]), 28)
            extreme = self.request(base + "?date=9999-12-31&days=1", token=reader)[0]
            self.assertEqual(extreme["from"], extreme["through"])
            self.assertEqual(extreme["items"], [{**item(4, "friday", "rotation", "conditional", None), "date": "9999-12-31"}])
            for query in ("?date=2024-01-02", "?date=2024-02-31", "?date=20240103", "?date=", "?date=%FF",
                          "?date=9999-12-31", "?date=2024-01-03&date=2024-01-04", "?days=0", "?days=29", "?days=1.0",
                          "?days=01", "?days=1&days=1", "?unknown=true", "?" + "x" * 1025):
                with self.subTest(query=query):
                    self.request(base + query, token=reader, status=400)
            self.assertEqual(self.app.routines.read(), plan)
            self.assertEqual(self.app.store.read(), journal)

            instant = datetime(2024, 1, 3, 12, 0, tzinfo=UTC)
            clock.now.side_effect = lambda zone: instant.astimezone(zone)
            current = self.request(base + "?days=1", token=reader)[0]
            self.assertEqual(current["items"], [item(4, "thursday", "rotation", "scheduled", rotation_a)])
            completed = self.app.store.write({**journal["records"], "2024-01-04": {"rotationCompletion": {
                "rotationId": "fixture-rotation", "ordinal": 0, "routineId": rotation_a["id"],
            }}}, journal["revision"])
            updated = self.request(base + "?days=3", token=reader)[0]
            self.assertEqual(updated["journalRevision"], completed["revision"])
            self.assertEqual(updated["items"], [item(4, "thursday", "rotation", "completed", rotation_a), first["items"][2],
                                                first["items"][3]])
            individual = self.request("/api/v1/planned-workout?date=2024-01-06", token=reader)[0]
            self.assertEqual(individual["routine"]["id"], rotation_b["id"], "Keep the existing single-day preview contract.")

        self.request(base, status=401, headers={"HTTP_COOKIE": owner["HTTP_COOKIE"]})
        for token in (plan_only, journal_only):
            self.request(base, token=token, status=403)
        self.request(base, token=reader, status=403, headers={"HTTP_ORIGIN": ORIGIN})
        self.assertIsNone(self.request(base, "HEAD", token=reader)[0])
        self.assertEqual(self.request(base, "POST", 405, token=reader)[1]["Allow"], "GET, HEAD")
        self.assertTrue(self.app.agents.tokens.revoke(token_id))
        self.request(base, token=reader, status=401)

    def test_planned_workout_matches_schedule_precedence_and_reads_both_revisions(self):
        token_id, reader = self.issue("planned-reader", ("routines:read", "workouts:read"))
        _, plan_only = self.issue("planned-routines", ("routines:read",))
        _, journal_only = self.issue("planned-journal", ("workouts:read",))
        owner = self.owner()
        path = "/api/v1/planned-workout"
        empty = self.request(path + "?date=2024-01-01", token=reader)[0]
        self.assertEqual(empty, {"date": "2024-01-01", "weekday": "monday", "source": "weekly",
                                 "planRevision": 0, "journalRevision": 0, "routine": None})

        weekly = {"id": "fixture-weekly", "name": "Base strength", "exercises": [
            {"exerciseId": "floor-push-up", "sets": 3, "reps": 10,
             "progression": {"minReps": 6, "maxReps": 10}, "pairedWithNext": True},
            {"exerciseId": "fixture-private", "sets": 3, "reps": 8, "durationSeconds": 45},
        ], "intervals": {"workSeconds": 40, "restSeconds": 15}}
        rotation_a = {"id": "fixture-a", "name": "Rotation A", "exercises": []}
        rotation_b = {"id": "fixture-b", "name": "Rotation B", "exercises": []}
        routine_ids = [rotation_a["id"], rotation_b["id"]]
        block = {"id": "fixture-block", "name": "Private program name", "weeks": [{"monday": rotation_b["id"]}, {}]}
        custom = {"id": "fixture-private", "name": "Private exercise name", "cue": "Private cue",
                  "equipmentGroup": "bodyweight", "difficulty": "unknown"}
        plan = self.app.routines.write({
            "revision": 0, "routines": [weekly, rotation_a, rotation_b], "customExercises": [custom],
            "schedule": {"monday": weekly["id"], "tuesday": weekly["id"]},
            "dateOverrides": {"2024-01-10": None, "2024-01-11": weekly["id"]},
            "programs": [block], "activeProgram": {"programId": block["id"], "startDate": "2024-01-08"},
            "rotation": {"id": "fixture-rotation", "startDate": "2024-01-03", "routineIds": routine_ids},
        })
        work = {"reps": 5, "resistance": "bodyweight", "setup": "Private rack"}
        journal = self.app.store.write({
            "2024-01-03": {"rotationCompletion": {"rotationId": "fixture-rotation", "ordinal": 0, "routineId": routine_ids[0]}},
            "2024-01-04": {"rotationCompletion": {"rotationId": "previous-rotation", "ordinal": 1, "routineId": routine_ids[1]}},
            "2024-01-08": {"workouts": {"monday": {"floor-push-up": [work]}}, "quickWorkout": {"slot": "monday",
                           "exercises": [{"exerciseId": "floor-push-up", "name": "Private quick name"}]}},
            "2024-01-11": {"exerciseSwaps": {"thursday": {"floor-push-up": "glute-bridge"}}, "notes": "Private notes"},
            "2024-01-24": {"rotationCompletion": {"rotationId": "fixture-rotation", "ordinal": 1, "routineId": routine_ids[1]}},
        }, 0)
        revisions = {"planRevision": plan["revision"], "journalRevision": journal["revision"]}

        def verify(day, weekday, source, routine, **context):
            response, headers = self.request(f"{path}?date={day}", token=reader)
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertEqual(response, {"date": day, "weekday": weekday, "source": source,
                                        "routine": routine, **revisions, **context})

        week_one = {"week": 1, "totalWeeks": 2}
        week_two = {"week": 2, "totalWeeks": 2}
        verify("2024-01-01", "monday", "weekly", weekly)
        verify("2024-01-03", "wednesday", "rotation", rotation_a, rotation={"ordinal": 0, "completed": True})
        verify("2024-01-04", "thursday", "rotation", rotation_b, rotation={"ordinal": 1, "completed": False})
        verify("2024-01-08", "monday", "program", rotation_b, program=week_one)
        verify("2024-01-09", "tuesday", "program", None, program=week_one)
        verify("2024-01-10", "wednesday", "override", None, program=week_one)
        verify("2024-01-11", "thursday", "override", weekly, program=week_one)
        verify("2024-01-15", "monday", "program", None, program=week_two)
        verify("2024-01-21", "sunday", "program", None, program=week_two)
        verify("2024-01-22", "monday", "rotation", rotation_b, rotation={"ordinal": 1, "completed": False})
        verify("2024-01-24", "wednesday", "rotation", rotation_b, rotation={"ordinal": 1, "completed": True})
        verify("9999-12-31", "friday", "rotation", rotation_a, rotation={"ordinal": 2, "completed": False})

        self.app.agents.timezone = ZoneInfo("Pacific/Kiritimati")
        instant = datetime(2024, 1, 23, 12, 0, tzinfo=UTC)
        with patch("agent_api.datetime") as clock:
            clock.now.side_effect = lambda zone: instant.astimezone(zone)
            self.assertEqual(self.request(path, token=reader)[0], self.request(f"{path}?date=2024-01-24", token=reader)[0])
        self.request(path, status=401, headers={"HTTP_COOKIE": owner["HTTP_COOKIE"]})
        for token in (plan_only, journal_only):
            self.request(path, status=403, token=token)
        self.request(path, status=403, token=reader, headers={"HTTP_ORIGIN": ORIGIN})
        self.assertIsNone(self.request(path, "HEAD", token=reader)[0])
        self.assertEqual(self.request(path, "POST", 405, token=reader)[1]["Allow"], "GET, HEAD")
        for query in ("?date=1900-12-31", "?date=2024-02-30", "?date=20240101", "?date=", "?date=2024-01-01&date=2024-01-02",
                      "?includeCustom=true"):
            with self.subTest(query=query):
                self.request(path + query, status=400, token=reader)
        self.assertEqual(self.app.routines.read(), plan)
        self.assertEqual(self.app.store.read(), journal)
        changed = self.app.routines.write({**plan, "routines": [], "schedule": {}, "programs": [],
                                           "rotation": None, "activeProgram": None})
        self.assertEqual(self.request(path + "?date=2024-01-11", token=reader)[0], {
            **empty, "date": "2024-01-11", "weekday": "thursday", **revisions, "planRevision": changed["revision"],
        })
        self.assertTrue(self.app.agents.tokens.revoke(token_id))
        self.request(path, status=401, token=reader)

    def test_workout_adjustments_are_id_only_date_scoped_and_read_only(self):
        reader_id, reader = self.issue("adjustments-reader", ("workouts:read",))
        _, writer = self.issue("adjustments-writer", ("workouts:write",))
        owner = self.owner()
        path = "/api/v1/workout-adjustments"
        lookup = f"{path}?date={DAY}"
        other_day = "2024-01-02"
        no_swaps = "2024-01-04"
        swaps = {"wednesday": {"floor-push-up": "shallow-wall-push-up"},
                 "monday": {"single-arm-band-row": "low-band-row"}}
        log, _ = self.request("/api/log", "PUT", payload={"revision": 0, "records": {
            DAY: {"exerciseSwaps": swaps, "notes": "Owner-only note", "steps": 4100, "kneeNext": 2},
            other_day: {"exerciseSwaps": {"tuesday": {"hip-hinge": "glute-bridge"}}},
            no_swaps: {"notes": "Owner-only note on a day without a substitution"},
        }}, headers=owner)
        expected = {"date": DAY, "revision": log["revision"], "exerciseSwaps": swaps}
        self.assertEqual(self.request(lookup, token=reader)[0], expected)
        for day in (no_swaps, "2024-01-01"):
            with self.subTest(day=day):
                self.assertEqual(self.request(f"{path}?date={day}", token=reader)[0], {
                    "date": day, "revision": log["revision"], "exerciseSwaps": {},
                })
        self.assertEqual(self.request(f"{path}?date={other_day}", token=reader)[0]["exerciseSwaps"],
                         log["records"][other_day]["exerciseSwaps"])
        self.request(lookup, status=401, headers={"HTTP_COOKIE": owner["HTTP_COOKIE"]})
        self.request(lookup, status=403, token=writer)
        self.request(lookup, status=403, token=reader, headers={"HTTP_ORIGIN": ORIGIN})
        self.assertIsNone(self.request(lookup, "HEAD", token=reader)[0])
        self.assertEqual(self.request(lookup, "POST", 405, token=reader, payload={})[1]["Allow"], "GET, HEAD")
        for target in (path, f"{path}?date=2026-02-30", f"{path}?date=9999-12-31", f"{lookup}&date={DAY}", f"{lookup}&week=1"):
            with self.subTest(target=target):
                self.request(target, status=400, token=reader)
        self.assertEqual(self.request("/api/log", headers=owner)[0], log)
        self.assertTrue(self.app.agents.tokens.revoke(reader_id))
        self.request(lookup, status=401, token=reader)

    def test_equipment_scope_returns_only_the_active_inventory(self):
        token_id, reader = self.issue("equipment-reader", ("equipment:read",))
        _, legacy = self.issue("existing-reader", READ)
        owner = self.owner()
        endpoint = "/api/v1/equipment"
        owner_endpoint = "/api/equipment-profiles"
        self.assertEqual(self.request(endpoint, token=reader)[0], {"equipment": []})
        self.request(endpoint, status=403, token=legacy)
        self.request(endpoint, status=401, headers={"HTTP_COOKIE": owner["HTTP_COOKIE"]})
        self.request(endpoint, status=403, token=reader, headers={"HTTP_ORIGIN": ORIGIN})
        self.request("/api/v1/exercises", status=403, token=reader)
        self.request(owner_endpoint, status=401, token=reader)
        self.assertEqual(self.request(endpoint, "POST", 405, token=reader, payload={})[1]["Allow"], "GET, HEAD")
        self.assertIsNone(self.request(endpoint, "HEAD", token=reader)[0])

        home = {"id": "fixture-home", "name": "Private location A", "equipment": ["resistance_band", "mat"]}
        gym = {"id": "fixture-gym", "name": "Private location B", "equipment": ["barbell", "power_rack"]}
        empty = {"id": "fixture-empty", "name": "Private location C", "equipment": []}
        saved, _ = self.request(owner_endpoint, "PUT", payload={
            "revision": 0, "profiles": [home, gym, empty], "activeId": home["id"],
        }, headers=owner)
        self.assertEqual(self.request(endpoint, token=reader)[0], {"equipment": ["mat", "resistance_band"]})
        self.request(f"{endpoint}?profileId={gym['id']}", status=400, token=reader)
        for selected, tags in ((gym["id"], ["barbell", "power_rack"]), (empty["id"], []), (None, [])):
            with self.subTest(active=selected):
                saved, _ = self.request(owner_endpoint, "PUT", payload={**saved, "activeId": selected}, headers=owner)
                self.assertEqual(self.request(endpoint, token=reader)[0], {"equipment": tags})
        self.assertEqual(self.request(owner_endpoint, headers=owner)[0], saved)

        self.assertTrue(self.app.agents.tokens.revoke(token_id))
        self.request(endpoint, status=401, token=reader)

    def test_scopes_expiry_revocation_and_token_storage(self):
        token_id, reader = self.issue("reader", READ)
        _, writer = self.issue("writer", ("workouts:write",))
        self.assertEqual(stat.S_IMODE((self.directory / "reader").stat().st_mode), 0o600)
        self.assertNotIn(reader, self.database.read_bytes().decode("latin-1"))
        with self.assertRaises(FileExistsError):
            self.app.agents.tokens.issue("duplicate", READ, 2, self.directory / "reader")
        self.assertEqual(len(self.app.agents.tokens.list()), 2)
        _, auth_headers = self.request("/api/v1/exercises", status=401)
        self.assertEqual(auth_headers["WWW-Authenticate"], "Bearer")
        self.request("/api/v1/exercises", token=writer, status=403)
        self.log_set(reader, str(uuid4()), status=403)
        self.request("/api/v1/exercises", token=reader, headers={"HTTP_ORIGIN": ORIGIN}, status=403)
        self.request("/api/v1/exercises", "POST", status=405, token=reader)
        self.assertTrue(self.app.agents.tokens.revoke(token_id))
        self.request("/api/v1/exercises", token=reader, status=401)
        expired_id, expired = self.issue("old", READ)
        with closing(self.app.store.connect()) as connection, connection:
            connection.execute("UPDATE agent_tokens SET expires_at = 0 WHERE id = ?", (expired_id,))
        self.request("/api/v1/exercises", token=expired, status=401)

    def test_catalog_projection_can_read_both_supported_schema_versions(self):
        path = self.directory / "catalog.json"
        base = {"exercises": [{"id": "fixture-lift", "name": "Fixture lift", "equipment_group": "bodyweight",
                               "difficulty": "beginner"}], "redirects": {"previous-lift": "fixture-lift"},
                "retired": {"historical-lift": "Historical lift"}}
        path.write_text(json.dumps({**base, "schema_version": 1}), encoding="utf-8")
        previous = catalog_projection(path)
        path.write_text(json.dumps({**base, "schema_version": 2, "retired_tracking": {
            "historical-lift": {"tracking_type": "time", "load_mode": "bodyweight"},
        }}), encoding="utf-8")
        items, redirects, retired = catalog_projection(path)
        self.assertEqual((items, redirects, retired), previous)
        self.assertIn("fixture-lift", items)
        self.assertEqual(redirects, {"previous-lift": "fixture-lift"})
        self.assertEqual(retired, {"historical-lift"})
        for invalid in (3, "2", True):
            with self.subTest(schema=invalid):
                path.write_text(json.dumps({**base, "schema_version": invalid}), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "unsupported schema"):
                    catalog_projection(path)

    def test_catalog_filters_and_routine_pagination_exclude_private_data(self):
        _, token = self.issue("reader", READ)
        route = "/api/v1/exercises?equipment=bodyweight&limit=2"
        first, _ = self.request(route, token=token)
        next_page, _ = self.request(route + "&cursor=" + first["nextCursor"], token=token)
        self.assertEqual(len(first["items"]), 2)
        self.assertEqual(len(next_page["items"]), 2)
        self.assertTrue({item["id"] for item in first["items"]}.isdisjoint(item["id"] for item in next_page["items"]))
        self.assertTrue(all(item["equipmentGroup"] == "bodyweight" for item in first["items"]))
        self.assertEqual(set(first["items"][0]), {"id", "name", "equipmentGroup", "difficulty"})
        self.request("/api/v1/exercises?cursor=" + first["nextCursor"], token=token, status=400)
        self.request("/api/v1/exercises?limit=999", token=token, status=400)
        self.request("/api/v1/exercises?q=row&q=squat", token=token, status=400)
        routines = [
            {"id": f"plan-{i}", "name": f"Training {i}", "exercises": [
                {"exerciseId": "floor-push-up", "sets": 3, "reps": 10},
            ]} for i in range(3)
        ]
        schedule = {"monday": "plan-0"}
        self.app.routines.write({"revision": 0, "routines": routines, "schedule": schedule,
                                 "customExercises": [{"id": "my-lift", "name": "Custom lift", "cue": "Private cue",
                                                      "equipmentGroup": "bodyweight", "difficulty": "unknown"}]})
        page, _ = self.request("/api/v1/routines?limit=2", token=token)
        self.assertEqual(page, {"revision": 1, "items": routines[:2], "schedule": schedule, "nextOffset": 2})
        tail, _ = self.request("/api/v1/routines?offset=2&limit=2", token=token)
        self.assertEqual(tail, {"revision": 1, "items": routines[-1:], "schedule": schedule, "nextOffset": None})
        _, catalog_only = self.issue("catalog-only", ("catalog:read",))
        custom_query = "/api/v1/exercises?q=my-lift&includeCustom=true"
        self.request(custom_query, token=catalog_only, status=403)
        self.request(route + "&cursor=" + first["nextCursor"] + "&includeCustom=true", token=token, status=400)
        custom_result, _ = self.request(custom_query, token=token)
        self.assertEqual(custom_result["items"], [
            {"id": "my-lift", "name": "Custom lift", "equipmentGroup": "bodyweight", "difficulty": "unknown"},
        ])

    def test_catalog_search_finds_common_exercise_spellings_and_preserves_filters(self):
        _, public = self.issue("catalog spelling fixture", ("catalog:read",))
        _, filtered = self.issue("catalog gear fixture", ("catalog:read", "equipment:read"))
        path = "/api/v1/exercises?"

        def find(query, **options):
            return self.request(path + urlencode({"q": query, **options}), token=public)[0]

        for spellings, first_id in ((["pullups", "pull ups", "pull-up"], "oedb-475"),
                                    (["pushups", "push ups", "push-up"], "oedb-1551"),
                                    (["regular pushups", "regular push-up"], "floor-push-up"),
                                    (["chinups", "chin ups", "chin-up"], "oedb-152")):
            first = find(spellings[0])
            self.assertEqual([item["id"] for item in first["items"][:1]], [first_id])
            for spelling in spellings[1:]:
                with self.subTest(spelling=spelling):
                    self.assertEqual(find(spelling), first)

        group = {"equipment": "minimal_equipment", "difficulty": "intermediate", "includeDetails": "true"}
        matches = find("pullups", **group)["items"]
        self.assertEqual(matches[0]["id"], "oedb-475")
        self.assertTrue(all(item["equipmentGroup"] == "minimal_equipment"
                            and item["difficulty"] == "intermediate" for item in matches))
        self.assertIn("pullup_bar", matches[0]["details"]["equipment"])
        self.assertIn(LEGACY_CANONICAL, [item["id"] for item in matches])
        self.assertEqual([item["id"] for item in find(LEGACY_CANONICAL)["items"]], [LEGACY_CANONICAL])
        self.assertEqual(find("lat pulldown", equipment="full_gym")["items"][0]["id"], "oedb-1280")

        self.app.equipment_profiles.write({"revision": 0, "activeId": "fixture", "profiles": [{
            "id": "fixture", "name": "Private location", "equipment": ["pullup_bar"],
        }]})
        with_inventory = path + urlencode({"q": "pullups", "availableOnly": "true", **group})
        self.request(with_inventory, token=public, status=403)
        inventory_matches = self.request(with_inventory, token=filtered)[0]["items"]
        self.assertEqual(inventory_matches[0]["id"], "oedb-475")
        self.assertNotIn(LEGACY_CANONICAL, [item["id"] for item in inventory_matches])

    def test_spelling_search_pagination_restarts_old_affected_cursors_only(self):
        _, public = self.issue("catalog cursor fixture", ("catalog:read",))
        path = "/api/v1/exercises?"

        def old_cursor(query, equipment):
            options = json.dumps((query, equipment, "", "false"), separators=(",", ":")).encode()
            fingerprint = hashlib.sha256(options).hexdigest()[:10]
            return base64.urlsafe_b64encode(f"1:{fingerprint}".encode()).decode().rstrip("=")

        def search(query, equipment, limit, cursor=None, status=200):
            args = {"q": query, "equipment": equipment, "limit": limit}
            if cursor is not None:
                args["cursor"] = cursor
            return self.request(path + urlencode(args), token=public, status=status)[0]

        gear = "minimal_equipment"
        search("pull up", gear, 1, old_cursor("pull up", gear), status=400)
        first = search("pullups", gear, 1)
        second = search("pull-ups", gear, 1, first["nextCursor"])
        self.assertEqual(first["items"] + second["items"], search("pull up", gear, 2)["items"])
        self.assertNotEqual(first["items"], second["items"])
        search("pull-ups", "bodyweight", 1, first["nextCursor"], status=400)
        for query in ("", "row"):
            with self.subTest(query=query):
                first = search(query, gear, 1)
                self.assertEqual(first["nextCursor"], old_cursor(query, gear))
                second = search(query, gear, 1, old_cursor(query, gear))
                self.assertEqual(first["items"] + second["items"], search(query, gear, 2)["items"])

    def test_catalog_details_are_opt_in_and_apply_only_to_the_public_exercise(self):
        exercise = "fitnesslog-kneeling-band-lat-pulldown"
        route = f"/api/v1/exercises?q={exercise}"
        _, public = self.issue("catalog detail reader", ("catalog:read",))
        _, own = self.issue("routine detail reader", READ)
        self.request(route + "&includeDetails=true", status=401)
        _, workouts = self.issue("journal reader", ("workouts:read",))
        self.request(route + "&includeDetails=true", status=403, token=workouts)
        summary, _ = self.request(route, token=public)
        detail, _ = self.request(route + "&includeDetails=true", token=public)
        self.assertEqual([item["id"] for item in summary["items"]], [exercise])
        self.assertEqual(detail["items"], [{**summary["items"][0], "details": {
            "equipment": ["band_anchor", "resistance_band"], "trackingType": "weight_reps", "loadMode": "external",
        }}])
        self.request(route + "&includeDetails=yes", token=public, status=400)

        page = "/api/v1/exercises?equipment=bodyweight&limit=1"
        original_page, _ = self.request(page, token=public)
        detailed_page, _ = self.request(page + "&includeDetails=true", token=public)
        self.request(page + "&includeDetails=false&cursor=" + original_page["nextCursor"], token=public)
        self.request(page + "&includeDetails=true&cursor=" + detailed_page["nextCursor"], token=public)
        self.request(page + "&includeDetails=true&cursor=" + original_page["nextCursor"], token=public, status=400)
        self.request(page + "&cursor=" + detailed_page["nextCursor"], token=public, status=400)

        self.app.routines.write({"revision": 0, "routines": [], "schedule": {}, "customExercises": [{
            "id": exercise, "name": "My home pulldown", "equipmentGroup": "minimal_equipment",
            "difficulty": "unknown", "cue": "Private cue",
        }]})
        self.request(route + "&includeDetails=true&includeCustom=true", token=public, status=403)
        shadow, _ = self.request(route + "&includeDetails=true&includeCustom=true", token=own)
        self.assertEqual(shadow["items"], [{"id": exercise, "name": "My home pulldown",
                                            "equipmentGroup": "minimal_equipment", "difficulty": "unknown"}])
        still_public, _ = self.request(route + "&includeDetails=true", token=own)
        self.assertEqual(still_public, detail)

    def test_catalog_active_gear_filter_is_scoped_and_paginates_matching_results(self):
        _, catalog = self.issue("catalog-gear-base", ("catalog:read",))
        _, inventory = self.issue("inventory-no-catalog", ("equipment:read",))
        _, filtered = self.issue("catalog-and-inventory", ("catalog:read", "equipment:read"))
        path = "/api/v1/exercises"
        active = f"{path}?availableOnly=true"
        exercise = "fitnesslog-kneeling-band-lat-pulldown"
        unfiltered = f"{path}?q={exercise}&includeDetails=true"
        expected, _ = self.request(unfiltered, token=catalog)
        self.assertEqual(expected["items"][0]["details"]["equipment"], ["band_anchor", "resistance_band"])
        self.assertEqual(self.request(unfiltered + "&availableOnly=false", token=catalog)[0], expected)
        self.request(active, token=catalog, status=403)
        self.request(active, token=inventory, status=403)
        self.request(active, status=401)
        self.request(active, token=filtered, status=409)
        self.request(path + "?availableOnly=yes", token=filtered, status=400)
        self.request(active + "&availableOnly=false", token=filtered, status=400)
        owner = self.owner()
        settings = "/api/equipment-profiles"
        profiles = [
            {"id": "fixture-home", "name": "Private location A", "equipment": ["resistance_band"]},
            {"id": "fixture-gym", "name": "Private location B", "equipment": ["resistance_band", "band_anchor", "chair"]},
            {"id": "fixture-empty", "name": "Private location C", "equipment": []},
        ]
        saved, _ = self.request(settings, "PUT", payload={
            "revision": 0, "profiles": profiles, "activeId": "fixture-home",
        }, headers=owner)

        def query(exact_id):
            result, _ = self.request(active + "&q=" + exact_id, token=filtered)
            self.assertNotIn("fixture-home", json.dumps(result))
            return [item["id"] for item in result["items"]]

        self.assertEqual(query(exercise), [])
        self.assertEqual(query("low-band-row"), [])
        self.assertEqual(query("glute-bridge-band"), ["glute-bridge-band"])
        self.assertEqual(query("chair-sit-to-stand"), [])
        self.assertIn("floor-push-up", query("floor-push-up"))
        page, _ = self.request(active + "&limit=1", token=filtered)
        cursor = page["nextCursor"]
        self.assertIsNotNone(cursor)
        second, _ = self.request(active + "&limit=1&cursor=" + cursor, token=filtered)
        self.assertNotEqual(second["items"], page["items"])
        self.request(path + "?limit=1&cursor=" + cursor, token=filtered, status=400)
        profiles[1]["name"] = "Renamed inactive location"
        saved, _ = self.request(settings, "PUT", payload={**saved, "profiles": profiles}, headers=owner)
        self.assertEqual(self.request(active + "&limit=1&cursor=" + cursor, token=filtered)[0], second)
        saved, _ = self.request(settings, "PUT", payload={**saved, "activeId": "fixture-gym"}, headers=owner)
        self.request(active + "&limit=1&cursor=" + cursor, token=filtered, status=400)
        self.assertEqual(self.request(unfiltered + "&availableOnly=true", token=filtered)[0], expected)
        self.assertEqual(query("low-band-row"), ["low-band-row"])
        self.assertIn("chair-sit-to-stand", query("chair-sit-to-stand"))
        self.request(settings, "PUT", payload={**saved, "activeId": "fixture-empty"}, headers=owner)
        self.assertIn("floor-push-up", query("floor-push-up"))
        self.assertEqual(query("glute-bridge-band"), [])

    def test_catalog_active_gear_never_borrows_public_metadata_for_custom_exercises(self):
        _, public = self.issue("public-inventory", ("catalog:read", "equipment:read"))
        _, private = self.issue("private-inventory", ("catalog:read", "equipment:read", "routines:read"))
        shared_id = "fitnesslog-kneeling-band-lat-pulldown"
        self.app.equipment_profiles.write({"revision": 0, "activeId": "fixture", "profiles": [{
            "id": "fixture", "name": "Fixture", "equipment": ["resistance_band", "band_anchor"],
        }]})
        self.app.routines.write({"revision": 0, "routines": [], "schedule": {}, "customExercises": [
            {"id": shared_id, "name": "My fixture pulldown", "difficulty": "unknown", "equipmentGroup": "minimal_equipment"},
            {"id": "custom-step", "name": "My fixture step", "difficulty": "unknown", "equipmentGroup": "bodyweight"},
        ]})
        active = "/api/v1/exercises?availableOnly=true&includeDetails=true"
        self.request(active + "&includeCustom=true", token=public, status=403)
        for token in (public, private):
            result, _ = self.request(active + "&q=" + shared_id, token=token)
            self.assertEqual([item["id"] for item in result["items"]], [shared_id])
            self.assertIn("details", result["items"][0])
        result, _ = self.request(active + "&includeCustom=true&q=my+fixture", token=private)
        self.assertEqual(result, {"items": [{
            "id": "custom-step", "name": "My fixture step", "difficulty": "unknown", "equipmentGroup": "bodyweight",
        }], "nextCursor": None})

    def test_public_variations_keep_exact_ids_and_never_read_custom_exercises(self):
        _, catalog_token = self.issue("variations-reader", ("catalog:read",))
        _, reader = self.issue("variations-full-reader", READ)
        _, no_catalog = self.issue("variations-workout-reader", ("workouts:read",))
        route = "/api/v1/exercises/variations"
        push_up_query = f"{route}?exerciseId=floor-push-up"
        self.request(push_up_query, status=401)
        self.request(push_up_query, token=no_catalog, status=403)
        self.request(push_up_query, method="POST", token=catalog_token, status=405)
        before, _ = self.request(push_up_query, token=catalog_token)
        self.assertEqual(set(before), {"exerciseId", "easier", "harder", "alternatives"})
        self.assertEqual(before["exerciseId"], "floor-push-up")
        self.assertEqual([item["id"] for item in before["easier"]], ["oedb-1218", "oedb-1111"])
        self.assertIn("oedb-386", [item["id"] for item in before["harder"]])
        self.assertIn("oedb-454", [item["id"] for item in before["alternatives"]])
        self.assertTrue(all(set(item) == {"id", "name", "equipmentGroup", "difficulty"}
                            for item in before["easier"] + before["harder"] + before["alternatives"]))
        active_equivalent, _ = self.request(f"{route}?exerciseId=oedb-1551", token=catalog_token)
        self.assertEqual(active_equivalent, {**before, "exerciseId": "oedb-1551"})
        no_links, _ = self.request(f"{route}?exerciseId=quad-set", token=catalog_token)
        self.assertEqual(no_links, {"exerciseId": "quad-set", "easier": [], "harder": [], "alternatives": []})

        self.app.routines.write({"revision": 0, "routines": [], "schedule": {}, "customExercises": [
            {"id": exercise_id, "name": "Private fixture movement", "cue": "Private setup", "difficulty": "unknown",
             "equipmentGroup": "full_gym"} for exercise_id in ("floor-push-up", "oedb-1218", "test-private-variation")
        ]})
        stored_routines = self.app.routines.read()
        journal = self.app.store.read()
        for token in (catalog_token, reader):
            self.assertEqual(self.request(push_up_query, token=token)[0], before)
            missing = self.request(f"{route}?exerciseId=test-private-variation", token=token, status=404)[0]
            for unavailable in (LEGACY_ALIAS, LEGACY_RETIRED, "missing-fixture-exercise"):
                self.assertEqual(self.request(f"{route}?exerciseId={unavailable}", token=token, status=404)[0], missing)
        for target in (route, f"{route}?exerciseId=", f"{route}?exerciseId=Floor-Push-Up",
                       f"{push_up_query}&exerciseId=oedb-1218", f"{push_up_query}&includeCustom=true"):
            self.request(target, token=catalog_token, status=400)
        self.assertEqual(self.app.routines.read(), stored_routines)
        self.assertEqual(self.app.store.read(), journal)

    def test_exact_exercise_detail_returns_only_public_guidance_and_packaged_media(self):
        path = "/api/v1/exercises/details"
        diamond = "oedb-386"
        route = f"{path}?exerciseId={diamond}"
        _, public = self.issue("detail reader", ("catalog:read",))
        _, planner = self.issue("detail planner", READ)
        _, workouts = self.issue("detail workout reader", ("workouts:read",))
        owner_cookie = self.owner()["HTTP_COOKIE"]
        self.request(route, status=401, headers={"HTTP_COOKIE": owner_cookie})
        self.request(route, status=403, token=workouts)
        self.request(route, status=403, token=public, headers={"HTTP_ORIGIN": ORIGIN})
        self.request(route, status=403, token=public, headers={"HTTP_SEC_FETCH_SITE": "same-origin"})
        self.request(route, method="POST", status=405, token=public)

        expected_guide = self.app.agents.form_guides[diamond]
        result, headers = self.request(route, token=public)
        self.assertIn("no-store", headers["Cache-Control"])
        self.assertEqual(result, {
            "id": diamond, "name": "Diamond Push-Up", "equipmentGroup": "bodyweight", "difficulty": "intermediate",
            "details": {"equipment": ["bodyweight"], "trackingType": "bodyweight_reps", "loadMode": "bodyweight"},
            "guidance": {"writtenGuide": True, "detailed3D": False}, "formGuide": expected_guide,
        })
        self.assertEqual(self.request(route, method="HEAD", token=public)[0], None)

        for exercise_id in (LEGACY_CANONICAL, "fitnesslog-forward-step-down-heel-tap"):
            with self.subTest(exercise=exercise_id):
                both = self.request(f"{path}?exerciseId={exercise_id}", token=public)[0]
                self.assertEqual(both["guidance"], {"writtenGuide": True, "detailed3D": True})
        for exercise_id in ("floor-push-up", "oedb-1551", "fitnesslog-standing-band-pallof-hold"):
            with self.subTest(exercise=exercise_id):
                entry = self.request(f"{path}?exerciseId={exercise_id}", token=public)[0]
                self.assertEqual(entry["id"], exercise_id)
                self.assertEqual(entry["guidance"], {"writtenGuide": False, "detailed3D": True})
                self.assertNotIn("formGuide", entry)
        unguided_id = next(exercise_id for exercise_id in self.app.agents.catalog_details
                           if exercise_id not in self.app.agents.form_guides
                           and exercise_id not in self.app.agents.detailed_demo_ids)
        unguided = self.request(f"{path}?exerciseId={unguided_id}", token=public)[0]
        self.assertEqual(unguided["guidance"], {"writtenGuide": False, "detailed3D": False})

        self.app.routines.write({"revision": 0, "routines": [], "schedule": {}, "customExercises": [
            {"id": exercise_id, "name": "Private fixture", "equipmentGroup": "bodyweight", "difficulty": "unknown",
             "cue": "Private fixture description"} for exercise_id in (diamond, "private-detail-fixture")
        ]})
        plan_before = self.app.routines.read()
        journal_before = self.app.store.read()
        unavailable = self.request(f"{path}?exerciseId=private-detail-fixture", status=404, token=planner)[0]
        for token in (public, planner):
            self.assertEqual(self.request(route, token=token)[0], result)
            for entry in (LEGACY_ALIAS, LEGACY_RETIRED, "missing-fixture-exercise", "private-detail-fixture"):
                self.assertEqual(self.request(f"{path}?exerciseId={entry}", status=404, token=token)[0], unavailable)
        for invalid in (path, f"{path}?exerciseId=", f"{path}?exerciseId=Diamond-Push-Up",
                        route + "&exerciseId=oedb-1551", route + "&includeCustom=true"):
            self.request(invalid, status=400, token=public)
        self.assertEqual(self.app.routines.read(), plan_before)
        self.assertEqual(self.app.store.read(), journal_before)

    def test_detailed_demo_availability_checks_the_served_viewer_model_and_alias(self):
        app = self.directory / "app"
        data = app / "data"
        animations = app / "animations"
        data.mkdir(parents=True)
        animations.mkdir()
        (data / "detailed-demo-models.json").write_text(json.dumps({
            "floor-push-up": "animations/push-up.glb",
            "diamond-push-up": "animations/unserved.glb",
        }))
        (data / "detailed-demo-aliases.json").write_text(json.dumps({
            "oedb-1551": "floor-push-up", "oedb-386": "diamond-push-up",
        }))
        (animations / "unserved.glb").touch()
        (animations / "push-up.glb").touch()
        self.assertEqual(packaged_detailed_demo_ids(app), set())
        (animations / "viewer.js").touch()
        self.assertEqual(packaged_detailed_demo_ids(app), {"floor-push-up", "oedb-1551"})
        (animations / "push-up.glb").unlink()
        (animations / "push-up.glb").symlink_to(animations / "unserved.glb")
        self.assertEqual(packaged_detailed_demo_ids(app), set())

    def test_scoped_future_swap_proposal_waits_for_owner_review_and_preserves_history(self):
        proposal_path = "/api/v1/workout-swap-drafts"
        owner_path = "/api/workout-swap-drafts"
        owner = self.owner()
        scopes = ("routines:draft", "routines:read", "workouts:read")
        _, planner = self.issue("Exercise planner", scopes)
        _, limited = self.issue("Routine planner", scopes[:2])
        _, writer = self.issue("History writer", ("workouts:write",))
        self.log_set(writer, str(uuid4()))
        day = datetime.now(UTC).date() + timedelta(days=2)
        slot = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")[day.weekday()]
        self.app.routines.write({"revision": 0, "routines": [
            {"id": "fixture-swap", "name": "Private training routine", "exercises": [
                {"exerciseId": "floor-push-up", "sets": 2, "reps": 10},
            ]},
        ], "schedule": {slot: "fixture-swap"}, "customExercises": []})
        plan = self.app.routines.read()
        journal = self.app.store.read()
        payload = {"basePlanRevision": plan["revision"], "date": day.isoformat(),
                   "sourceExerciseId": "floor-push-up", "replacementExerciseId": "oedb-386"}
        key = str(uuid4())
        self.request(proposal_path, "POST", 401, key=key, payload=payload)
        self.request(proposal_path, "POST", 403, token=limited, key=key, payload=payload)
        initial, _ = self.request(proposal_path, "POST", 201, token=planner, key=key, payload=payload)
        self.assertEqual(initial, {**payload, "slot": slot, "id": initial["id"], "status": "pending",
                                   "reviewPath": f"/#workout-swap-drafts/{initial['id']}", "replayed": False})
        self.assertEqual(self.app.store.read(), journal)
        self.assertEqual(self.app.routines.read(), plan)
        exact = f"{owner_path}/{initial['id']}"
        self.request(exact, status=401, token=planner)
        self.request(exact + "/apply", "POST", 401, token=planner, payload={})
        self.request(exact + "/apply", "POST", 403, payload={},
                     headers={**owner, "HTTP_ORIGIN": "https://external.invalid"})
        self.request(exact + "/apply", "POST", 400, payload={"apply": True}, headers=owner)
        views, _ = self.request(owner_path, headers=owner)
        review, _ = self.request(exact, headers=owner)
        self.assertEqual([review["item"]], views["items"])
        self.assertEqual(review["item"]["replacementName"], "Diamond Push-Up")
        self.assertFalse(review["item"]["stale"])
        activity, _ = self.request(f"{AGENT_ACTIVITY}?limit=1", headers=owner)
        self.assertEqual(activity["entries"][0]["operation"], "propose_workout_swap")
        self.assertEqual(activity["entries"][0]["credentialLabel"], "Exercise planner")
        self.assertNotIn(initial["id"], json.dumps(activity))
        older, _ = self.request(f"{AGENT_ACTIVITY}?{urlencode({'before': activity['nextBefore']})}", headers=owner)
        self.assertEqual([entry["operation"] for entry in older["entries"]], ["log_workout_set"])

        applied, _ = self.request(exact + "/apply", "POST", 200, payload={}, headers=owner)
        self.assertEqual(applied["item"]["status"], "applied")
        expected_records = {**journal["records"], day.isoformat(): {"exerciseSwaps": {slot: {"floor-push-up": "oedb-386"}}}}
        self.assertEqual(self.app.store.read(), {"revision": journal["revision"] + 1, "records": expected_records})
        self.assertEqual(self.app.routines.read(), plan)
        self.assertEqual(self.request(exact + "/apply", "POST", 200, payload={}, headers=owner)[0], applied)
        self.assertEqual(self.app.store.read()["revision"], journal["revision"] + 1)
        replay, headers = self.request(proposal_path, "POST", 200, token=planner, key=key, payload=payload)
        self.assertEqual(replay, {**initial, "status": "applied", "replayed": True})
        self.assertEqual(headers["Idempotency-Replayed"], "true")

    def test_sign_in_keeps_the_exact_workout_swap_review_target(self):
        target = "#workout-swap-drafts/" + "a" * 32
        headers = {"CONTENT_TYPE": "application/x-www-form-urlencoded", "HTTP_ORIGIN": ORIGIN}
        raw = urlencode({"password": "wrong-owner-password", "review": target}).encode()
        page, _ = self.request("/login", "POST", 401, raw=raw, headers=headers)
        self.assertIn(f'value="{target}"'.encode(), page)
        raw = urlencode({"password": PASSWORD, "review": target}).encode()
        _, successful = self.request("/login", "POST", 303, raw=raw, headers=headers)
        self.assertEqual(successful["Location"], f"/{target}")
        raw = urlencode({"password": PASSWORD, "review": target + "?source=other"}).encode()
        self.request("/login", "POST", 400, raw=raw, headers=headers)

    def test_atomic_retry_and_browser_read_use_same_log(self):
        _, token = self.issue("mixed", (*READ, "workouts:write"))
        self.app.store.sync_health({DAY: {"steps": 6742}})
        old = self.app.store.read()
        key = str(uuid4())
        payload = {**SET, "resistance": "external-load", "load": 10, "unit": "lb"}
        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(lambda _: self.log_set(token, key, payload=payload), range(8)))
        self.assertEqual(sum("Idempotency-Replayed" not in headers for _, headers in responses), 1)
        self.assertTrue(all(value["setNumber"] == 1 for value, _ in responses))
        self.log_set(token, key, status=409, payload={**payload, "reps": 9})
        response, _ = self.log_set(token, str(uuid4()), payload={**SET, "reps": 9})
        self.assertEqual(response["setNumber"], 2)
        owner_headers = self.owner()
        log, _ = self.request("/api/log", headers=owner_headers)
        self.assertEqual(log["records"][DAY]["steps"], 6742)
        self.assertEqual(log["records"][DAY]["workouts"]["wednesday"]["floor-push-up"], [
            {"reps": 8, "resistance": "external-load", "load": 10, "unit": "lb"},
            {"reps": 9, "resistance": "bodyweight"},
        ])
        self.request("/api/log", "PUT", 409, payload=old, headers=owner_headers)
        week, _ = self.request("/api/v1/progress/weekly?from=2024-01-03&weeks=1", token=token)
        self.assertEqual(week, {"items": [{"weekStart": "2024-01-01", "sessions": 1, "sets": 2, "reps": 17,
                                          "resistanceVolumeKg": 36.287}]})
        with closing(self.app.store.connect()) as connection:
            audit = connection.execute("SELECT COUNT(*) FROM agent_write_receipts").fetchone()[0]
            self.assertEqual(audit, 2)

    def test_invalid_or_failed_writes_create_no_receipts(self):
        _, token = self.issue("writer", ("workouts:write",))
        key = str(uuid4())
        self.log_set(token, status=400)
        self.log_set(token, "bad-key", status=400)
        self.log_set(token, key, status=404, payload={**SET, "exerciseId": "nonexistent-exercise"})
        self.log_set(token, key, status=400, payload={**SET, "date": "3000-01-01"})
        self.log_set(token, key, status=400, payload={**SET, "resistance": "external-load", "load": 20})
        self.log_set(token, key, status=400, payload={**SET, "notes": "private text"})
        self.log_set(token, key)
        for _ in range(7):
            self.log_set(token, str(uuid4()))
        self.log_set(token, str(uuid4()), status=409)
        with closing(self.app.store.connect()) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM agent_write_receipts").fetchone()[0], 8)

    def test_retired_exercise_id_is_redirected_without_rewriting_history(self):
        _, token = self.issue("writer", ("workouts:write",))
        retired, canonical = next(iter(self.app.agents.redirects.items()))
        original_set = {"reps": 2, "resistance": "bodyweight"}
        self.app.store.write({DAY: {"workouts": {"wednesday": {retired: [original_set]}}}}, 0)
        key = str(uuid4())
        payload = {**SET, "exerciseId": retired}
        receipt, _ = self.log_set(token, key, payload=payload)
        self.assertEqual(receipt["exerciseId"], canonical)
        replay, headers = self.log_set(token, key, payload=payload)
        self.assertEqual(replay, receipt)
        self.assertEqual(headers["Idempotency-Replayed"], "true")
        recorded = self.app.store.read()["records"][DAY]["workouts"]["wednesday"]
        self.assertEqual(recorded[retired], [original_set])
        self.assertEqual(recorded[canonical], [{"reps": 8, "resistance": "bodyweight"}])

    def test_removed_source_ids_are_history_only_or_verified_redirects(self):
        _, token = self.issue("legacy-id-check", ("catalog:read", "workouts:read", "workouts:write"))
        owner = self.owner()
        retired = "openactivity-lib-1775591936138-we2udo"
        alias = "openactivity-lib-1788127154785-e8w69v"
        canonical = "openbody-pull-up-band-assisted-3e8addc4e3"
        unregistered = "openactivity-unregistered-fixture"
        day = self.app.offline_workouts.today().isoformat()
        slot = "wednesday"
        timed = {"durationSeconds": 32, "resistance": "external-load", "load": 12, "unit": "kg"}
        pull = {"reps": 6, "resistance": "band-2", "rir": 1}
        workouts = {slot: {retired: [timed], alias: [pull], unregistered: [pull]}}
        initial = self.request("/api/log", "PUT", payload={"revision": 0, "records": {day: {"workouts": workouts}}},
                               headers=owner)[0]

        for exercise_id in (retired, alias, unregistered):
            results = self.request(f"/api/v1/exercises?{urlencode({'q': exercise_id})}", token=token)[0]
            self.assertEqual(results, {"items": [], "nextCursor": None})
        day_query = f"/api/v1/workout-day?{urlencode({'date': day})}"
        self.assertEqual(self.request(day_query, token=token)[0], {
            "date": day, "revision": initial["revision"], "slots": {slot: [
                {"exerciseId": retired, "setCount": 1}, {"exerciseId": alias, "setCount": 1},
            ]},
        })
        location = {"date": day, "weekday": slot, "exerciseId": retired}
        details = self.request(f"/api/v1/workout-sets/by-exercise?{urlencode(location)}", token=token)[0]
        self.assertEqual(details["sets"], [{**location, **timed, "setNumber": 1}])

        self.log_set(token, str(uuid4()), status=404, payload={**SET, "date": day, "exerciseId": retired})
        self.log_set(token, str(uuid4()), status=404, payload={**SET, "date": day, "exerciseId": unregistered})
        self.assertEqual(self.request("/api/log", headers=owner)[0], initial)

        edited = {**timed, "durationSeconds": 45}
        snapshot = self.request("/api/offline-workouts", headers=owner)[0]
        self.assertEqual(snapshot["workouts"][day], workouts)
        changed = {slot: {**workouts[slot], retired: [edited]}}
        self.request("/api/offline-workouts", "PUT", headers=owner, payload={
            "installation": snapshot["installation"], "timezone": snapshot["timezone"], "date": day,
            "baseline": workouts, "workouts": changed,
        })
        new_pull = {**pull, "reps": 8}
        receipt, _ = self.log_set(token, str(uuid4()), payload={"date": day, "exerciseId": alias, **new_pull})
        self.assertEqual(receipt["exerciseId"], canonical)
        saved = self.request("/api/log", headers=owner)[0]["records"][day]["workouts"]
        self.assertEqual(saved[slot][retired], [edited])
        self.assertEqual(saved[slot][alias], [pull])
        self.assertEqual(saved[receipt["weekday"]][canonical], [new_pull])

    def test_wger_history_uses_saved_ids_and_scoped_writes_resolve_exactly(self):
        _, planner = self.issue("wger-planner", PLANNED_WRITE)
        _, writer = self.issue("wger-quick-log", ("workouts:write",))
        _, reader = self.issue("wger-catalog", ("catalog:read",))
        owner = self.owner()
        old_lunge, lunge, breathing = "oedb-999", "oedb-1102", "oedb-1940"
        routine = {"id": "wger-routine", "name": "Previous routine", "exercises": [
            {"exerciseId": old_lunge, "sets": 2, "reps": 6},
            {"exerciseId": breathing, "sets": 2, "reps": 8, "durationSeconds": 30},
        ]}
        self.request("/api/routines", "PUT", payload={
            "revision": 0, "routines": [routine], "schedule": {"wednesday": routine["id"]}, "customExercises": [],
        }, headers=owner)
        first = {"reps": 5, "resistance": "bodyweight"}
        self.app.store.write({DAY: {"workouts": {"wednesday": {old_lunge: [first]}}}}, 0)
        for id_ in (old_lunge, breathing):
            results = self.request(f"/api/v1/exercises?{urlencode({'q': id_})}", token=reader)[0]
            self.assertEqual(results, {"items": [], "nextCursor": None})

        payload = {**SET, "exerciseId": old_lunge}
        self.assertEqual(self.log_set(writer, str(uuid4()), payload=payload)[0]["exerciseId"], lunge)
        self.assertEqual(self.log_set(planner, str(uuid4()), payload=payload)[0]["exerciseId"], old_lunge)
        timed = {"date": DAY, "exerciseId": breathing, "durationSeconds": 27, "resistance": "bodyweight"}
        self.log_set(writer, str(uuid4()), status=404, payload=timed)
        self.assertEqual(self.log_set(planner, str(uuid4()), payload=timed)[0]["exerciseId"], breathing)
        self.assertEqual(self.request("/api/routines", headers=owner)[0]["routines"][0], routine)
        saved = self.request("/api/log", headers=owner)[0]["records"][DAY]["workouts"]["wednesday"]
        self.assertEqual(saved, {old_lunge: [first, {"reps": 8, "resistance": "bodyweight"}],
                                 lunge: [{"reps": 8, "resistance": "bodyweight"}],
                                 breathing: [{"durationSeconds": 27, "resistance": "bodyweight"}]})

    def test_scheduled_legacy_ids_keep_the_recorded_key_and_replay_after_plan_revision(self):
        _, planner = self.issue("scheduled-log", PLANNED_WRITE)
        _, writer = self.issue("write-only-log", ("workouts:write",))
        _, plan_reader = self.issue("no-journal-scope", ("routines:read", "workouts:write"))
        _, journal_reader = self.issue("no-plan-scope", ("workouts:read", "workouts:write"))
        _, read_only = self.issue("without-write-scope", ("routines:read", "workouts:read"))
        owner = self.owner()
        plan = self.request("/api/routines", "PUT", payload={
            "revision": 0, "routines": [LEGACY_ROUTINE], "schedule": {"wednesday": LEGACY_ROUTINE["id"]},
            "customExercises": [],
        }, headers=owner)[0]
        old_set = {"reps": 6, "resistance": "band-2"}
        self.app.store.write({DAY: {"workouts": {"wednesday": {LEGACY_ALIAS: [old_set]}}}}, 0)
        alias_payload = {**SET, "exerciseId": LEGACY_ALIAS}
        retired_payload = {**SET, "exerciseId": LEGACY_RETIRED}
        self.log_set(read_only, str(uuid4()), status=403, payload=retired_payload)
        for token in (writer, plan_reader, journal_reader):
            self.log_set(token, str(uuid4()), status=404, payload=retired_payload)
            self.assertEqual(self.log_set(token, str(uuid4()), payload=alias_payload)[0]["exerciseId"], LEGACY_CANONICAL)

        alias_key = str(uuid4())
        alias_receipt = self.log_set(planner, alias_key, payload=alias_payload)[0]
        self.assertEqual(alias_receipt, {**alias_payload, "weekday": "wednesday", "setNumber": 2})
        retired_key = str(uuid4())
        retired_receipt = self.log_set(planner, retired_key, payload=retired_payload)[0]
        self.assertEqual(retired_receipt, {**retired_payload, "weekday": "wednesday", "setNumber": 1})
        self.log_set(writer, alias_key, status=409, payload=alias_payload)
        self.log_set(writer, retired_key, status=409, payload=retired_payload)
        lookup = self.request(f"/api/v1/workout-day?date={DAY}", token=planner)[0]
        self.assertEqual(lookup["slots"]["wednesday"], [
            {"exerciseId": LEGACY_RETIRED, "setCount": 1},
            {"exerciseId": LEGACY_ALIAS, "setCount": 2},
            {"exerciseId": LEGACY_CANONICAL, "setCount": 3},
        ])

        changed = self.request("/api/routines", "PUT", payload={**plan, "schedule": {}}, headers=owner)[0]
        self.assertGreater(changed["revision"], plan["revision"])
        self.request("/api/routines", "PUT", status=409, payload=plan, headers=owner)
        ad_hoc_key = str(uuid4())
        ad_hoc = self.log_set(planner, ad_hoc_key, payload=alias_payload)[0]
        self.assertEqual(ad_hoc["exerciseId"], LEGACY_CANONICAL)
        cross_credential, headers = self.log_set(writer, ad_hoc_key, payload=alias_payload)
        self.assertEqual(cross_credential, ad_hoc)
        self.assertEqual(headers["Idempotency-Replayed"], "true")
        self.log_set(planner, str(uuid4()), status=404, payload=retired_payload)
        before_replay = self.app.store.read()
        for key, payload, expected in ((alias_key, alias_payload, alias_receipt),
                                       (retired_key, retired_payload, retired_receipt)):
            replay, headers = self.log_set(planner, key, payload=payload)
            self.assertEqual(replay, expected)
            self.assertEqual(headers["Idempotency-Replayed"], "true")
            self.log_set(planner, key, status=409, payload={**payload, "reps": 9})
        self.assertEqual(self.app.store.read(), before_replay)
        self.assertEqual(before_replay["records"][DAY]["workouts"]["wednesday"][LEGACY_ALIAS][0], old_set)

    def test_scheduled_legacy_resolution_uses_dated_changes_and_active_program_first(self):
        _, token = self.issue("calendar-log", PLANNED_WRITE)
        legacy = LEGACY_ROUTINE["id"]
        active = {"id": "current", "name": "Private current routine", "exercises": []}
        self.app.routines.write({"revision": 0, "routines": [LEGACY_ROUTINE, active], "customExercises": [],
                                 "schedule": {"tuesday": active["id"], "wednesday": legacy, "friday": legacy},
                                 "dateOverrides": {"2024-01-04": legacy, "2024-01-05": None,
                                                   "2024-01-17": active["id"]},
                                 "programs": [{"id": "calendar", "name": "Private program",
                                               "weeks": [{"tuesday": legacy, "friday": legacy}, {}]}],
                                 "activeProgram": {"programId": "calendar", "startDate": "2024-01-01"}})
        # An arbitrary other saved weekday cannot authorize the append target slot.
        self.app.store.write({"2024-01-10": {"workouts": {"friday": {
            LEGACY_RETIRED: [{"reps": 3, "resistance": "bodyweight"}],
        }}}}, 0)
        for day in ("2023-12-27", "2024-01-02", "2024-01-04", "2024-01-24"):
            with self.subTest(day=day):
                receipt, _ = self.log_set(token, str(uuid4()), payload={**SET, "date": day, "exerciseId": LEGACY_RETIRED})
                self.assertEqual(receipt["exerciseId"], LEGACY_RETIRED)
        for day in ("2024-01-03", "2024-01-05", "2024-01-10", "2024-01-17"):
            with self.subTest(day=day):
                self.log_set(token, str(uuid4()), status=404, payload={**SET, "date": day, "exerciseId": LEGACY_RETIRED})

    def test_scheduled_legacy_rotation_requires_historical_completion_or_today(self):
        _, token = self.issue("rotation-log", PLANNED_WRITE)
        today = self.app.offline_workouts.today()
        start = (today - timedelta(days=4)).isoformat()
        completed = (today - timedelta(days=2)).isoformat()
        planned_next = {"id": "rotation-next", "name": "Private next workout",
                        "exercises": [{"exerciseId": LEGACY_ALIAS, "sets": 2, "reps": 8}]}
        rotation = {"id": "test-rotation", "startDate": start,
                    "routineIds": [LEGACY_ROUTINE["id"], planned_next["id"]]}
        self.app.routines.write({"revision": 0, "routines": [LEGACY_ROUTINE, planned_next], "schedule": {},
                                 "customExercises": [], "rotation": rotation})
        self.request("/api/log", "PUT", payload={"revision": 0, "restoreRotationHistory": True, "records": {
            completed: {"rotationCompletion": {"rotationId": rotation["id"], "ordinal": 0,
                                               "routineId": LEGACY_ROUTINE["id"]}},
        }}, headers=self.owner())
        archived_set = {**SET, "exerciseId": LEGACY_RETIRED}
        self.log_set(token, str(uuid4()), status=404, payload={**archived_set, "date": start})
        self.assertEqual(self.log_set(token, str(uuid4()), payload={**archived_set, "date": completed})[0]["exerciseId"],
                         LEGACY_RETIRED)
        self.log_set(token, str(uuid4()), status=404, payload={**archived_set, "date": today.isoformat()})
        receipt, _ = self.log_set(token, str(uuid4()), payload={**SET, "date": today.isoformat(), "exerciseId": LEGACY_ALIAS})
        self.assertEqual(receipt["exerciseId"], LEGACY_ALIAS)

    def test_scheduled_legacy_guard_respects_saved_quick_workouts_and_swaps(self):
        _, token = self.issue("adjusted-log", PLANNED_WRITE)
        current_custom = {"id": "private-substitute", "name": "Private substitute", "equipmentGroup": "bodyweight",
                          "difficulty": "unknown"}
        self.app.routines.write({"revision": 0, "routines": [LEGACY_ROUTINE], "customExercises": [current_custom],
                                 "schedule": {"wednesday": LEGACY_ROUTINE["id"]}})
        self.request("/api/log", "PUT", payload={"revision": 0, "records": {
            DAY: {
                "workouts": {"wednesday": {"floor-push-up": [{"reps": 3, "resistance": "bodyweight"}]}},
                "quickWorkout": {"slot": "wednesday", "exercises": [{"exerciseId": "floor-push-up", "name": "Private quick set"}]},
            },
            "2024-01-10": {"exerciseSwaps": {"wednesday": {LEGACY_RETIRED: "floor-push-up"}}},
            "2024-01-17": {"exerciseSwaps": {"wednesday": {LEGACY_RETIRED: "private-substitute"}}},
            "2024-01-24": {"exerciseSwaps": {"wednesday": {LEGACY_RETIRED: "unavailable-substitute"}}},
            "2024-01-31": {"exerciseSwaps": {"wednesday": {LEGACY_RETIRED: LEGACY_ALIAS}}},
        }}, headers=self.owner())
        for day in (DAY, "2024-01-10", "2024-01-17", "2024-01-24"):
            with self.subTest(day=day):
                self.log_set(token, str(uuid4()), status=404, payload={**SET, "date": day, "exerciseId": LEGACY_RETIRED})
        for day, exercise in (("2024-01-10", LEGACY_ALIAS), ("2024-01-31", LEGACY_RETIRED)):
            with self.subTest(day=day):
                receipt, _ = self.log_set(token, str(uuid4()), payload={**SET, "date": day, "exerciseId": exercise})
                self.assertEqual(receipt["exerciseId"], exercise)

    def test_scheduled_legacy_appends_under_saved_quick_and_replacement_ids(self):
        _, scoped = self.issue("saved-slot-writer", PLANNED_WRITE)
        _, write_only = self.issue("ad-hoc-writer", ("workouts:write",))
        owner = self.owner()
        quick_day, swap_day, offslot_day = "2024-01-04", "2024-01-10", "2024-01-17"
        unknown = "unregistered-historical-exercise"
        replacements = {"floor-push-up": LEGACY_ALIAS, "glute-bridge": LEGACY_RETIRED, "supine-march": unknown}
        routine = {"id": "current", "name": "Private current routine", "exercises": [
            {"exerciseId": source, "sets": 2, "reps": 6} for source in replacements
        ]}
        self.app.routines.write({"revision": 0, "routines": [routine], "customExercises": [],
                                 "schedule": {"wednesday": routine["id"]}})
        old_set = {"reps": 4, "resistance": "bodyweight"}
        self.request("/api/log", "PUT", payload={"revision": 0, "records": {
            quick_day: {
                "workouts": {"thursday": {exercise: [old_set] for exercise in replacements.values()}},
                "quickWorkout": {"slot": "thursday", "exercises": [
                    {"exerciseId": exercise, "name": "Private saved exercise"} for exercise in replacements.values()
                ]},
            },
            swap_day: {"exerciseSwaps": {"wednesday": replacements}},
            offslot_day: {"exerciseSwaps": {"tuesday": replacements}},
        }}, headers=owner)

        for day, slot, set_number in ((quick_day, "thursday", 2), (swap_day, "wednesday", 1)):
            with self.subTest(day=day):
                for exercise in (LEGACY_ALIAS, LEGACY_RETIRED):
                    payload = {**SET, "date": day, "exerciseId": exercise}
                    receipt, _ = self.log_set(scoped, str(uuid4()), payload=payload)
                    self.assertEqual(receipt, {**payload, "weekday": slot, "setNumber": set_number})
                self.log_set(scoped, str(uuid4()), status=404, payload={**SET, "date": day, "exerciseId": unknown})
                self.log_set(write_only, str(uuid4()), status=404,
                             payload={**SET, "date": day, "exerciseId": LEGACY_RETIRED})
                fallback, _ = self.log_set(write_only, str(uuid4()), payload={**SET, "date": day, "exerciseId": LEGACY_ALIAS})
                self.assertEqual(fallback["exerciseId"], LEGACY_CANONICAL)
        self.log_set(scoped, str(uuid4()), status=404,
                     payload={**SET, "date": offslot_day, "exerciseId": LEGACY_RETIRED})
        saved = self.request("/api/log", headers=owner)[0]["records"]
        self.assertEqual(saved[quick_day]["workouts"]["thursday"][LEGACY_RETIRED], [
            old_set, {"reps": 8, "resistance": "bodyweight"},
        ])
        self.assertEqual(saved[swap_day]["workouts"]["wednesday"][LEGACY_RETIRED], [
            {"reps": 8, "resistance": "bodyweight"},
        ])

    def test_weekly_summary_counts_timed_and_distance_sets_without_reps(self):
        _, token = self.issue("reader", ("workouts:read",))
        timed = {"durationSeconds": 90, "resistance": "external-load", "load": 14, "unit": "kg"}
        distance = {"distanceMeters": 400, "resistance": "bodyweight"}
        self.app.store.write({DAY: {"workouts": {"wednesday": {"glute-bridge": [timed, distance]}}}}, 0)
        week, _ = self.request("/api/v1/progress/weekly?from=2024-01-03&weeks=1", token=token)
        self.assertEqual(week, {"items": [{"weekStart": "2024-01-01", "sessions": 1, "sets": 2, "reps": 0,
                                          "resistanceVolumeKg": 0.0}]})

    def test_sided_agent_sets_keep_separate_rows_and_bind_idempotency(self):
        _, token = self.issue("side-writer", ("workouts:write", "workouts:read"))
        exercise = "single-arm-band-row"
        payload = {**SET, "exerciseId": exercise, "resistance": "band-2"}
        key = str(uuid4())
        for side in (None, "both", "Left", "left ", True, 1, [], {}):
            with self.subTest(side=side):
                self.log_set(token, key, status=400, payload={**payload, "side": side})
        left, _ = self.log_set(token, key, payload={**payload, "side": "left"})
        self.assertEqual(left, {**payload, "side": "left", "weekday": "wednesday", "setNumber": 1})
        replay, headers = self.log_set(token, key, payload={**payload, "side": "left"})
        self.assertEqual(replay, left)
        self.assertEqual(headers["Idempotency-Replayed"], "true")
        self.log_set(token, key, payload={**payload, "side": "right"}, status=409)
        right, _ = self.log_set(token, str(uuid4()), payload={**payload, "side": "right"})
        unlabelled, _ = self.log_set(token, str(uuid4()), payload=payload)
        self.assertEqual((right["side"], right["setNumber"], unlabelled["setNumber"]), ("right", 2, 3))
        self.assertNotIn("side", unlabelled)
        query = urlencode({"date": DAY, "weekday": "wednesday", "exerciseId": exercise})
        saved, _ = self.request(f"/api/v1/workout-sets/by-exercise?{query}", token=token)
        self.assertEqual(saved["sets"], [left, right, unlabelled])

    def test_typed_agent_sets_use_the_browser_schema_and_preserve_units(self):
        _, token = self.issue("writer", ("workouts:write",))
        payload = {"date": DAY, "exerciseId": "oedb-530", "resistance": "bodyweight",
                   "durationSeconds": 90, "distanceMeters": 321.47}
        key = str(uuid4())
        self.log_set(token, key, status=400, payload={**payload, "durationSeconds": 0})
        self.log_set(token, key, status=400, payload={**payload, "durationSeconds": 90.5})
        self.log_set(token, key, status=400, payload={**payload, "distanceMeters": 1_000_000.1})
        self.log_set(token, key, status=400, payload={"date": DAY, "exerciseId": "oedb-530",
                                                    "resistance": "bodyweight"})
        receipt, _ = self.log_set(token, key, payload=payload)
        self.assertNotIn("reps", receipt)
        self.assertNotIn("load", receipt)
        self.assertEqual(receipt["distanceMeters"], 321.5)
        self.assertEqual(receipt["durationSeconds"], 90)
        replay, headers = self.log_set(token, key, payload={**payload, "distanceMeters": 321.5})
        self.assertEqual(replay, receipt)
        self.assertEqual(headers["Idempotency-Replayed"], "true")
        log, _ = self.request("/api/log", headers=self.owner())
        self.assertEqual(log["records"][DAY]["workouts"]["wednesday"]["oedb-530"], [
            {"durationSeconds": 90, "distanceMeters": 321.5, "resistance": "bodyweight"},
        ])


if __name__ == "__main__":
    unittest.main()
