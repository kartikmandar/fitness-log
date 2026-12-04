"""Exercise the installed remote MCP command against a disposable Fitness Log server."""

import asyncio
from contextlib import asynccontextmanager, closing
from datetime import UTC, date, datetime
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import socket
from socketserver import ThreadingMixIn
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile
from threading import Lock, Thread
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import uuid4
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from fitness_log_mcp.remote import compose_ready

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app"))
from portable import PortableApp
from shared_server import clean_records


MODERN = "2026-07-28"
DATE = "2024-08-07"
EXERCISE = "floor-push-up"
OWNER_NOTE = "Private synthetic owner note"
SETUP = "Private synthetic set setup"
CREDENTIAL_PATH = "/api/v1/credential"
ACCEPT = "application/json, text/event-stream"
# Streamable HTTP metadata binding follows the protocol revision used by the locked MCP SDK.
# https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http#request-metadata


class ThreadedWSGI(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class QuietHandler(WSGIRequestHandler):
    def log_message(self, _format, *_args):
        pass


def open_port():
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def modern_request(method="tools/list", *, version=MODERN, **params):
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": {
        **params,
        "_meta": {
            "io.modelcontextprotocol/protocolVersion": version,
            "io.modelcontextprotocol/clientInfo": {"name": "Fixture", "version": "1"},
            "io.modelcontextprotocol/clientCapabilities": {},
        },
    }}


class ComposeReadinessTests(unittest.TestCase):
    def test_requires_the_app_bearer_challenge_at_its_configured_authority(self):
        for status, challenge, ready in ((401, "Bearer", True), (401, "", False), (200, "Bearer", False),
                                         (403, "Bearer", False), (421, "Bearer", False)):
            with self.subTest(status=status, challenge=challenge), \
                    patch("fitness_log_mcp.remote.socket.create_connection") as listener, \
                    patch("fitness_log_mcp.remote.HTTPConnection") as backend:
                response = backend.return_value.getresponse.return_value
                response.status = status
                response.getheader.return_value = challenge
                self.assertEqual(compose_ready("https://fitness.fixture.invalid:8443", 9123), ready)
                listener.assert_called_once_with(("127.0.0.1", 9123), timeout=1)
                backend.assert_called_once_with("127.0.0.1", 8080, timeout=1)
                backend.return_value.request.assert_called_once_with(
                    "HEAD", CREDENTIAL_PATH, headers={"Host": "fitness.fixture.invalid:8443"},
                )
                backend.return_value.close.assert_called_once_with()

    def test_unavailable_listener_does_not_contact_the_app(self):
        with patch("fitness_log_mcp.remote.socket.create_connection", side_effect=ConnectionRefusedError), \
                patch("fitness_log_mcp.remote.HTTPConnection") as backend:
            self.assertFalse(compose_ready("http://127.0.0.1:8080", 9123))
        backend.assert_not_called()


class RemoteMCPTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.directory = directory
        password = directory / "owner-password"
        password.touch(mode=0o600)
        password.write_text("Synthetic password for remote MCP test", encoding="utf-8")
        self.app = PortableApp({
            "FITNESSLOG_DB": str(directory / "fixture.sqlite3"),
            "FITNESSLOG_PASSWORD_FILE": str(password),
            "FITNESSLOG_TIMEZONE": "UTC",
        })
        seed = {"resistance": "bodyweight", "reps": 6, "setup": SETUP}
        self.app.store.write(clean_records({
            DATE: {"notes": OWNER_NOTE, "steps": 400, "workouts": {"wednesday": {EXERCISE: [seed]}}},
        }, portable=True), 0)
        self.baseline = self.app.store.read()
        self.tokens = {}
        self.token_ids = {}
        self.token_labels = {}
        grants = (
            ("read", ("workouts:read",)), ("write", ("workouts:read", "workouts:write")),
            ("custom", ("workouts:read", "workouts:write", "routines:read")),
            ("supplemental-read", ("supplemental:read",)),
            ("supplemental-write", ("supplemental:read", "supplemental:write")),
        )
        for label, scopes in grants:
            self.grant_token(label, scopes)
        self.calls = []
        self.call_lock = Lock()

        def backend(environ, start_response):
            # Keep only fixture labels in the trace, never raw credentials or journal data.
            with self.call_lock:
                self.calls.append((environ["REQUEST_METHOD"], environ["PATH_INFO"],
                                   self.token_labels.get(environ.get("HTTP_AUTHORIZATION"), "unknown")))
            return self.app(environ, start_response)

        api = self.enterContext(make_server("127.0.0.1", 0, backend,
                                           server_class=ThreadedWSGI, handler_class=QuietHandler))
        thread = Thread(target=api.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, timeout=2)
        self.addCleanup(api.shutdown)
        self.backend_origin = f"http://127.0.0.1:{api.server_port}"

    def grant_token(self, label, scopes):
        token_file = self.directory / f"token-{label}"
        details = self.app.agents.tokens.issue(f"Remote MCP test {label}", scopes, 1, token_file)
        token = token_file.read_text(encoding="ascii").strip()
        self.tokens[label] = token
        self.token_ids[label] = details["id"]
        self.token_labels[f"Bearer {token}"] = label

    def start_adapter(self, advertised_origin=None):
        self.port = open_port()
        self.origin = f"http://127.0.0.1:{self.port}"
        advertised = self.origin if advertised_origin is None else advertised_origin
        host = urlsplit(advertised).netloc
        log = self.enterContext(TemporaryFile())
        command = Path(sys.executable).with_name("fitness-log-mcp-http.exe" if os.name == "nt" else "fitness-log-mcp-http")
        env = {name: value for name, value in os.environ.items() if not name.startswith("FITNESSLOG_")}
        env.update({"FITNESSLOG_BASE_URL": self.backend_origin,
                    "FITNESSLOG_MCP_HTTP_PORT": str(self.port), "FITNESSLOG_MCP_HTTP_ORIGIN": advertised})
        process = subprocess.Popen([str(command)], cwd=self.directory, env=env, stdin=subprocess.DEVNULL,
                                   stdout=log, stderr=subprocess.STDOUT)
        self.addCleanup(self.stop_adapter, process)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and process.poll() is None:
            try:
                with closing(HTTPConnection("127.0.0.1", self.port, timeout=0.25)) as connection:
                    status, _, _ = self.raw(connection, method="GET", token=None, headers={"Host": host})
                if status == 401:
                    break
            except OSError:
                pass
            time.sleep(0.03)
        else:
            log.seek(0)
            self.fail(f"Remote MCP did not start: {log.read(1000).decode(errors='replace')}")

    @staticmethod
    def stop_adapter(process):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

    def trace(self):
        with self.call_lock:
            return list(self.calls)

    def raw(self, connection, *, method="POST", path="/mcp", token="read", headers=None, value=None, omit=()):
        fields = {"Accept": ACCEPT, "Content-Type": "application/json",
                  "MCP-Protocol-Version": MODERN, "Mcp-Method": "tools/list"}
        if token is not None:
            fields["Authorization"] = f"Bearer {self.tokens.get(token, token)}"
        fields.update(headers or {})
        for name in omit:
            fields.pop(name)
        body = json.dumps(modern_request() if value is None else value).encode() if method == "POST" else None
        connection.request(method, path, body=body, headers=fields)
        response = connection.getresponse()
        return response.status, {key.lower(): value for key, value in response.getheaders()}, response.read()

    @asynccontextmanager
    async def client(self, mode, token):
        async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {self.tokens[token]}"},
                                      trust_env=False, timeout=8) as http:
            transport = streamable_http_client(f"{self.origin}/mcp", http_client=http)
            async with Client(transport, mode=mode, read_timeout_seconds=8) as client:
                yield client

    def test_sdk_round_trips_and_simultaneous_credentials(self):
        self.start_adapter()
        for mode, reps in ((MODERN, 8), ("legacy", 9)):
            with self.subTest(mode=mode):
                before = self.app.store.read()
                arguments = {"date": DATE, "exercise_id": EXERCISE, "reps": reps, "resistance": "bodyweight",
                             "idempotency_key": str(uuid4()), "side": "left", "rir": 2}
                asyncio.run(self.perform_round_trip(mode, arguments, before))
                expected = before["records"][DATE]["workouts"]["wednesday"][EXERCISE]
                expected.append({"reps": reps, "resistance": "bodyweight", "side": "left", "rir": 2})
                self.assertEqual(self.app.store.read(), {**before, "revision": before["revision"] + 1})
        calls = self.trace()
        for label in ("read", "write"):
            self.assertIn(("GET", CREDENTIAL_PATH, label), calls)
            self.assertIn(("GET", "/api/v1/workout-sets/by-exercise", label), calls)
            self.assertIn(("POST", "/api/v1/workout-sets", label), calls)
        self.assertEqual({label for _, _, label in calls}, {"read", "write"})

    async def perform_round_trip(self, mode, arguments, before):
        async with self.client(mode, "write") as writer, self.client(mode, "read") as reader:
            tools = await writer.list_tools()
            self.assertIn("get_workout_sets", {item.name for item in tools.tools})
            lookup = {"date": DATE, "weekday": "wednesday", "exercise_id": EXERCISE}
            reads = await asyncio.gather(reader.call_tool("get_workout_sets", lookup),
                                         writer.call_tool("get_workout_sets", lookup))
            for result in reads:
                self.assertFalse(result.is_error, result.content)
                self.assertEqual(result.structured_content["exerciseId"], EXERCISE)
                self.assertNotIn(SETUP, str(result.structured_content))
                self.assertNotIn(OWNER_NOTE, str(result.structured_content))
            self.assertEqual(reads[0].structured_content, reads[1].structured_content)
            denied, accepted = await asyncio.gather(
                reader.call_tool("log_workout_set", {**arguments, "reps": 99, "idempotency_key": str(uuid4())}),
                writer.call_tool("log_workout_set", arguments),
            )
            self.assertTrue(denied.is_error, denied.content)
            self.assertFalse(accepted.is_error, accepted.content)
            count = len(before["records"][DATE]["workouts"]["wednesday"][EXERCISE])
            self.assertEqual(accepted.structured_content, {
                "date": DATE, "weekday": "wednesday", "exerciseId": EXERCISE, "setNumber": count + 1,
                "reps": arguments["reps"], "resistance": "bodyweight", "side": "left", "rir": 2,
            })
            replay = await writer.call_tool("log_workout_set", arguments)
            self.assertFalse(replay.is_error, replay.content)
            self.assertEqual(replay.structured_content, accepted.structured_content)

    def test_exact_set_removal_over_both_protocols(self):
        initial = self.app.store.read()
        initial["records"][DATE]["workouts"]["wednesday"][EXERCISE].append({"reps": 10, "resistance": "bodyweight"})
        self.app.store.write(initial["records"], initial["revision"])
        self.grant_token("remove", ("workouts:read", "workouts:delete"))
        self.start_adapter()
        for mode, ordinal in ((MODERN, 2), ("legacy", 1)):
            with self.subTest(mode=mode):
                asyncio.run(self.perform_removal_round_trip(mode, ordinal))
        self.assertIn(("POST", "/api/v1/workout-sets/removals", "remove"), self.trace())
        self.assertNotIn("workouts", self.app.store.read()["records"][DATE])

    async def perform_removal_round_trip(self, mode, ordinal):
        location = {"date": DATE, "weekday": "wednesday", "exercise_id": EXERCISE}
        async with self.client(mode, "write") as writer, self.client(mode, "remove") as remover:
            result = await remover.call_tool("get_workout_sets", location)
            self.assertFalse(result.is_error, result.content)
            request = {**location, "set_number": ordinal, "snapshot": result.structured_content["snapshot"],
                       "idempotency_key": str(uuid4())}
            denied = await writer.call_tool("remove_workout_set", request)
            self.assertTrue(denied.is_error, denied.content)
            accepted = await remover.call_tool("remove_workout_set", request)
            self.assertFalse(accepted.is_error, accepted.content)
            self.assertEqual(accepted.structured_content, {"date": DATE, "weekday": "wednesday",
                             "exerciseId": EXERCISE, "setNumber": ordinal, "remainingSets": ordinal - 1})
            saved = self.app.store.read()
            self.assertEqual(saved["records"][DATE]["notes"], OWNER_NOTE)
            replay = await remover.call_tool("remove_workout_set", request)
            self.assertFalse(replay.is_error, replay.content)
            self.assertEqual(replay.structured_content, accepted.structured_content)
            self.assertEqual(self.app.store.read(), saved)

    def test_registered_custom_opt_in_over_both_protocols(self):
        private_name = "Synthetic private variation"
        self.app.routines.write({
            "revision": 0, "routines": [], "schedule": {}, "customExercises": [
                {"id": EXERCISE, "name": private_name, "equipmentGroup": "bodyweight", "difficulty": "unknown"},
            ],
        })
        self.start_adapter()
        for mode, reps in ((MODERN, 8), ("legacy", 9)):
            with self.subTest(mode=mode):
                asyncio.run(self.perform_custom_round_trip(mode, reps))
                recorded = self.app.store.read()["records"][DATE]["workouts"]["wednesday"][EXERCISE]
                self.assertEqual(recorded, [{"reps": reps, "resistance": "bodyweight", "setup": SETUP}])

    async def perform_custom_round_trip(self, mode, reps):
        async with self.client(mode, "write") as writer, self.client(mode, "custom") as scoped:
            location = {"date": DATE, "weekday": "wednesday", "exercise_id": EXERCISE}
            masked = await writer.call_tool("get_workout_sets", location)
            self.assertFalse(masked.is_error, masked.content)
            self.assertEqual(masked.structured_content["sets"], [])
            selection = {**location, "include_custom": True}
            missing_grant = await writer.call_tool("get_workout_sets", selection)
            self.assertTrue(missing_grant.is_error, missing_grant.content)
            before = self.app.store.read()
            masked_edit = {**location, "set_number": 1, "snapshot": masked.structured_content["snapshot"],
                           "replacement": {"reps": 11, "resistance": "bodyweight"}, "idempotency_key": str(uuid4())}
            hidden = await writer.call_tool("replace_workout_set", masked_edit)
            self.assertTrue(hidden.is_error, hidden.content)
            self.assertEqual(self.app.store.read(), before)

            visible = await scoped.call_tool("get_workout_sets", selection)
            self.assertFalse(visible.is_error, visible.content)
            self.assertEqual(len(visible.structured_content["sets"]), 1)
            self.assertNotIn(SETUP, str(visible.structured_content))
            corrected = await scoped.call_tool("replace_workout_set", {
                **masked_edit, "include_custom": True, "snapshot": visible.structured_content["snapshot"],
                "replacement": {"reps": reps, "resistance": "bodyweight"}, "idempotency_key": str(uuid4()),
            })
            self.assertFalse(corrected.is_error, corrected.content)
            self.assertEqual(corrected.structured_content["reps"], reps)

    def test_muscle_progress_opt_in_scopes_over_both_protocols(self):
        private_id = "fixture-private-core"
        private_name = "Synthetic private core exercise"
        plan = self.app.routines.write({
            "revision": 0, "routines": [], "schedule": {}, "customExercises": [
                {"id": private_id, "name": private_name, "equipmentGroup": "bodyweight", "difficulty": "unknown",
                 "primaryMuscles": ["abdominals"]},
            ],
        })
        entry = self.baseline["records"][DATE]
        entry["workouts"]["wednesday"][private_id] = [
            {"reps": 6, "resistance": "bodyweight"}, {"reps": 10, "resistance": "bodyweight", "setType": "warm-up"},
        ]
        self.app.store.write(self.baseline["records"], self.baseline["revision"])
        baseline = self.app.store.read()
        targets = {"abdominals": 5, "chest": 6}
        saved = self.app.preferences.write({"revision": 0, "muscleSetTargetChanges": targets})
        self.grant_token("muscle-progress", ("workouts:read", "routines:read", "targets:read"))
        self.start_adapter()

        with patch("agent_api.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime.fromisoformat(DATE).replace(hour=12, tzinfo=UTC)
            for mode in (MODERN, "legacy"):
                with self.subTest(mode=mode):
                    asyncio.run(self.perform_muscle_progress_round_trip(mode, targets, private_name))
        self.assertEqual(self.app.store.read(), baseline)
        self.assertEqual(self.app.routines.read(), plan)
        self.assertEqual(self.app.preferences.read(), saved)
        self.assertTrue(all(method == "GET" for method, _, _ in self.trace()))
        self.assertIn(("GET", "/api/v1/progress/muscles", "muscle-progress"), self.trace())

    async def perform_muscle_progress_round_trip(self, mode, targets, private_name):
        async with self.client(mode, "read") as reader, self.client(mode, "muscle-progress") as scoped:
            previous = {"weekStart": "2024-07-29", "weekEnd": "2024-07-31", "totalWorkSets": None,
                        "classifiedSets": 0, "unclassifiedSets": 0, "byMuscle": []}
            current = {"weekStart": "2024-08-05", "weekEnd": DATE, "totalWorkSets": 1,
                       "classifiedSets": 1, "unclassifiedSets": 0, "byMuscle": [
                           {"muscle": "chest", "sets": 1}, {"muscle": "triceps", "sets": 1},
                       ]}
            baseline = {"date": DATE, "timezone": "UTC", "current": current, "previous": previous}
            public = await reader.call_tool("get_muscle_progress", {"date": DATE})
            self.assertFalse(public.is_error, public.content)
            self.assertEqual(public.structured_content, baseline)
            for argument in ("include_custom", "include_targets"):
                denied = await reader.call_tool("get_muscle_progress", {"date": DATE, argument: True})
                self.assertTrue(denied.is_error, denied.content)
                self.assertIn("credential’s permissions", denied.content[0].text)

            explicit = await scoped.call_tool("get_muscle_progress", {
                "date": DATE, "include_custom": True, "include_targets": True,
            })
            self.assertFalse(explicit.is_error, explicit.content)
            self.assertEqual(explicit.structured_content, {**baseline, "targets": targets, "current": {
                **current, "totalWorkSets": 2, "classifiedSets": 2,
                "byMuscle": [{"muscle": "abdominals", "sets": 1}, *current["byMuscle"]],
            }})
            self.assertNotIn(private_name, str(explicit.structured_content))
            self.assertNotIn(SETUP, str(explicit.structured_content))
            self.assertNotIn(OWNER_NOTE, str(explicit.structured_content))

    def test_supplemental_scopes_and_writes_over_both_protocols(self):
        self.app.supplementals.today = lambda: date.fromisoformat(DATE)
        routine = {"id": "supplemental", "name": "Fixture accessory work", "exercises": [
            {"exerciseId": EXERCISE, "sets": 1, "reps": 5},
            {"exerciseId": "glute-bridge", "sets": 1, "reps": 7},
        ]}
        plan = self.app.routines.write({"revision": 0, "routines": [routine], "schedule": {}, "customExercises": []})
        schedule = self.app.supplementals.write_schedule(
            {"revision": 0, "routineId": routine["id"], "weekdays": ["wednesday"]},
        )
        self.start_adapter()
        for mode, completed in ((MODERN, [EXERCISE]), ("legacy", ["glute-bridge"])):
            with self.subTest(mode=mode):
                asyncio.run(self.perform_supplemental_round_trip(mode, completed))
                self.assertEqual(self.app.supplementals.read_workout(DATE)["completed"], completed)
        self.assertEqual(self.app.store.read(), self.baseline)
        self.assertEqual(self.app.routines.read(), plan)
        self.assertEqual(self.app.supplementals.read_schedule(), schedule)

    async def perform_supplemental_round_trip(self, mode, completed):
        async with (
            self.client(mode, "supplemental-write") as writer,
            self.client(mode, "supplemental-read") as reader,
            self.client(mode, "write") as primary,
        ):
            request = {"date": DATE}
            read_results = await asyncio.gather(reader.call_tool("get_supplemental_workout", request),
                                                primary.call_tool("get_supplemental_workout", request))
            self.assertFalse(read_results[0].is_error, read_results[0].content)
            self.assertTrue(read_results[1].is_error, read_results[1].content)
            snapshot = read_results[0].structured_content
            self.assertEqual(snapshot["routine"]["name"], "Fixture accessory work")
            self.assertNotIn(OWNER_NOTE, str(snapshot))
            update = {**request, "completed": completed, "snapshot": snapshot["snapshot"],
                      "idempotency_key": str(uuid4())}
            denied, accepted = await asyncio.gather(
                reader.call_tool("log_supplemental_completion", {**update, "idempotency_key": str(uuid4())}),
                writer.call_tool("log_supplemental_completion", update),
            )
            self.assertTrue(denied.is_error, denied.content)
            self.assertFalse(accepted.is_error, accepted.content)
            self.assertEqual(accepted.structured_content["completed"], completed)
            self.assertEqual(set(accepted.structured_content), {"date", "completed", "saved", "snapshot"})
            replay = await writer.call_tool("log_supplemental_completion", update)
            self.assertFalse(replay.is_error, replay.content)
            self.assertEqual(replay.structured_content, accepted.structured_content)

    def test_http_request_boundaries_and_revocation(self):
        self.start_adapter()
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=8)) as connection:
            for headers, status in (
                ({"Host": "mismatched.example.invalid"}, 421),
                ({"Origin": "https://different.example.invalid"}, 403),
                ({"Origin": self.origin}, 403),
                ({"Sec-Fetch-Site": "same-origin"}, 403),
                ({"Cookie": "fixture=irrelevant"}, 403),
            ):
                with self.subTest(headers=headers):
                    self.assertEqual(self.raw(connection, headers=headers)[0], status)
            self.assertEqual(self.raw(connection, method="GET", path="/unavailable")[0], 404)
            self.assertEqual(self.raw(connection, method="GET")[0], 405)
            self.assertEqual(self.raw(connection, method="DELETE")[0], 405)
            self.assertEqual(self.raw(connection, path="/mcp?test=fixture")[0], 400)
            for token in (None, "invalid", "fl_" + "Z" * 43):
                with self.subTest(malformed=token == "invalid"):
                    status, response_headers, _ = self.raw(connection, token=token)
                    self.assertEqual(status, 401)
                    self.assertEqual(response_headers["www-authenticate"], "Bearer")
                    self.assertEqual(response_headers["cache-control"], "no-store")
            self.assertEqual(self.raw(connection, omit=("Accept",))[0], 406)
            self.assertEqual(self.raw(connection, headers={"Accept": "text/event-stream"})[0], 406)
            status, response_headers, body = self.raw(connection)
            self.assertEqual(status, 200, body)
            self.assertEqual(response_headers["cache-control"], "no-store")
            self.assertEqual(response_headers["x-content-type-options"], "nosniff")
            self.assertIn("get_workout_sets", {item["name"] for item in json.loads(body)["result"]["tools"]})
            tool = modern_request("tools/call", name="get_active_workout", arguments={})
            active_request = {"Mcp-Method": "tools/call", "Mcp-Name": "get_active_workout"}
            status, _, body = self.raw(connection, headers=active_request, value=tool)
            self.assertEqual(status, 200, body)
            self.assertIsNone(json.loads(body)["result"]["structuredContent"]["active"])
            self.assertTrue(self.app.agents.tokens.revoke(self.token_ids["read"]))
            status, _, body = self.raw(connection, headers=active_request, value=tool)
            self.assertEqual(status, 401)
            self.assertNotIn(self.tokens["read"].encode(), body)
            self.assertEqual(self.raw(connection, token="write")[0], 200)
        self.assertEqual(self.app.store.read(), self.baseline)

    def test_https_advertised_authority_on_private_loopback(self):
        self.start_adapter("https://fitness-mcp.example.invalid")
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=8)) as connection:
            self.assertEqual(self.raw(connection, headers={"X-Forwarded-Host": "fitness-mcp.example.invalid"})[0], 421)
            for host in ("fitness-mcp.example.invalid", "fitness-mcp.example.invalid:443"):
                with self.subTest(host=host):
                    status, response_headers, body = self.raw(connection, headers={"Host": host})
                    self.assertEqual(status, 200, body)
                    self.assertEqual(response_headers["cache-control"], "no-store")
        self.assertEqual(self.app.store.read(), self.baseline)

    def test_modern_protocol_validation_prevents_dispatch(self):
        self.start_adapter()
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=8)) as connection:
            for version in ("not-a-version", "2099-12-31"):
                with self.subTest(version=version):
                    status, _, body = self.raw(connection, headers={"MCP-Protocol-Version": version},
                                               value=modern_request(version=version))
                    self.assertEqual(status, 400, body)
            disagreements = [
                ({"Mcp-Method": "tools/call"}, modern_request()),
                ({}, modern_request(version="2099-12-31")),
                ({"Mcp-Method": "tools/call", "Mcp-Name": "get_workout_day"}, modern_request(
                    "tools/call", name="log_workout_set", arguments={"date": DATE, "exercise_id": EXERCISE,
                        "resistance": "bodyweight", "reps": 90, "idempotency_key": str(uuid4())},
                )),
            ]
            for headers, value in disagreements:
                with self.subTest(headers=headers):
                    status, _, body = self.raw(connection, token="write", headers=headers, value=value)
                    self.assertEqual(status, 400, body)
                    self.assertEqual(json.loads(body)["error"]["code"], -32020)
            self.assertEqual(self.raw(connection, omit=("Mcp-Method",))[0], 400)
        self.assertNotIn(("POST", "/api/v1/workout-sets", "write"), self.trace())
        self.assertEqual(self.app.store.read(), self.baseline)


if __name__ == "__main__":
    unittest.main()
