"""Exercise the portable health HTTP routes using a synthetic local instance."""

from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from http.client import HTTPConnection
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
import unittest
from urllib.parse import urlencode
from uuid import uuid4
from wsgiref.simple_server import WSGIRequestHandler, make_server
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from portable import PortableApp
from health_store import _reporting_day_seconds
from manage import backup, restore


DAY = "2024-01-03"
HOST = "fitness.example.test"
ORIGIN = f"https://{HOST}"
PASSWORD = "synthetic-health-test-owner-password"
LEGACY_TOKEN = "synthetic-global-health-test-key-92063"
UPLOAD = "/api/v1/health/batches"
CAPABILITIES = "/api/v1/health/capabilities"
TODAY_DATA = f"/api/health-data?start={DAY}&end={DAY}"
COVERAGE = "/api/health-coverage"
READINGS = COVERAGE + "/readings"
WEEKLY = f"/api/v1/progress/weekly?from={DAY}&weeks=1"
ANDROID_DAILY_METRICS = {
    "heartRateBpm": 73,
    "restingHeartRateBpm": 57,
    "flightsClimbed": 4.5,
    "distanceKm": 6.125,
}
ANDROID_VITAL_READINGS = {
    "bloodOxygenPct": 98.625,
    "respiratoryRate": 15.375,
    "systolicMmHg": 117.5,
    "diastolicMmHg": 77.25,
}
ANDROID_FOOD_AND_GLUCOSE = {
    "waterMl": 750.5,
    "dietaryEnergyKcal": 532.25,
    "carbohydrateG": 42.75,
    "proteinG": 23.5,
    "fatG": 15.375,
    "fiberG": 8.5,
    "sugarG": 0,
    "sodiumMg": 375.25,
    "caffeineMg": 92.5,
    "bloodGlucoseMgDl": 98.625,
}


class SilentHandler(WSGIRequestHandler):
    def log_message(self, _format, *_args):
        pass


class HealthHTTPTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.password = self.directory / "synthetic-password"
        self.password.write_text(PASSWORD, encoding="ascii")
        legacy_token = self.directory / "synthetic-health-token"
        legacy_token.write_text(LEGACY_TOKEN, encoding="ascii")
        self.settings = {
            "FITNESSLOG_DB": str(self.directory / "synthetic.sqlite3"),
            "FITNESSLOG_PASSWORD_FILE": str(self.password),
            "FITNESSLOG_HEALTH_TOKEN_FILE": str(legacy_token),
            "FITNESSLOG_ORIGIN": ORIGIN,
            "FITNESSLOG_TIMEZONE": "UTC",
        }
        self.app = PortableApp(self.settings)
        self.apple = self.app.health.register_device("healthkit")
        self.server = self.run_wsgi(self.app)

    def run_wsgi(self, app):
        server = self.enterContext(make_server("127.0.0.1", 0, app, handler_class=SilentHandler))
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, timeout=2)
        self.addCleanup(server.shutdown)
        return server

    def request(self, method, path, status, *, data=None, headers=None, token=None, key=None, server=None, raw=False):
        server = self.server if server is None else server
        fields = {"Host": HOST, **(headers or {})}
        if token is not None:
            fields["Authorization"] = f"Bearer {token}"
        if key is not None:
            fields["Idempotency-Key"] = key
        if isinstance(data, dict):
            fields["Content-Type"] = "application/json"
            data = json.dumps(data).encode()
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=4)
        try:
            connection.request(method, path, body=data, headers=fields)
            response = connection.getresponse()
            body = response.read()
            self.assertEqual(response.status, status, body)
            return (body if raw else json.loads(body) if body else None), response.headers
        finally:
            connection.close()

    def owner(self, server=None):
        _, response = self.request(
            "POST", "/login", 303, data=urlencode({"password": PASSWORD}).encode(),
            headers={"Content-Type": "application/x-www-form-urlencoded", "Origin": ORIGIN}, server=server,
        )
        return {"Cookie": response["Set-Cookie"].split(";", 1)[0]}

    def agent(self):
        file = self.directory / "synthetic-agent-token"
        self.app.agents.tokens.issue("Synthetic health HTTP contract", ("catalog:read", "workouts:read"), 1, file)
        return file.read_text(encoding="ascii").strip()

    def batch(self, sequence, values):
        return {"sequence": sequence, "timezone": "UTC", "days": {DAY: values}}

    def upload(self, device, sequence, values, *, status=200, key=None):
        return self.request(
            "POST", UPLOAD, status, token=device.token, key=key or str(uuid4()), data=self.batch(sequence, values),
        )

    def test_readiness_accepts_a_fresh_volume_before_first_sign_in(self):
        database = self.directory / "fresh journal # ü.sqlite3"
        self.assertFalse(database.exists())
        fresh = PortableApp({**self.settings, "FITNESSLOG_DB": str(database)})
        server = self.run_wsgi(fresh)
        body, headers = self.request("GET", "/healthz", 200, server=server)
        self.assertEqual(body, {"status": "ok"})
        self.assertIn("no-store", headers["Cache-Control"])
        self.assertIsNone(self.request("HEAD", "/healthz", 200, server=server)[0])
        self.request("POST", "/healthz", 405, server=server)
        self.assertEqual(fresh.store.read(), {"revision": 0, "records": {}})
        self.assertEqual(fresh.routines.read()["routines"], [])

    def test_readiness_detects_missing_storage_and_recovers_after_managed_restore(self):
        owner = self.owner()
        saved, _ = self.request("PUT", "/api/log", 200, headers={**owner, "Origin": ORIGIN},
                                data={"revision": 0, "records": {DAY: {"notes": "Synthetic recovery entry"}}})
        database = self.app.store.path
        archive = self.directory / "existing-volume-backup.sqlite3"
        backup(database, archive)
        database.rename(self.directory / "displaced-original.sqlite3")

        unavailable = {"error": "Fitness Log storage is temporarily unavailable."}
        body, headers = self.request("GET", "/healthz", 503)
        self.assertEqual(body, unavailable)
        self.assertIn("no-store", headers["Cache-Control"])
        self.assertIsNone(self.request("HEAD", "/healthz", 503)[0])
        self.assertEqual(self.request("GET", "/api/log", 503, headers=owner)[0], unavailable)
        with self.assertRaises(sqlite3.OperationalError):
            self.app.store.read()
        with self.assertRaises(sqlite3.OperationalError):
            self.app.routines.read()
        self.assertFalse(database.exists())

        with archive.open("rb") as source:
            restore(database, source)
        self.assertEqual(self.request("GET", "/healthz", 200)[0], {"status": "ok"})
        self.request("GET", "/api/log", 401, headers=owner)
        self.assertEqual(self.request("GET", "/api/log", 200, headers=self.owner())[0], saved)

    def test_readiness_rejects_an_empty_or_unrelated_database_without_changes(self):
        database = self.app.store.path
        database.rename(self.directory / "displaced-original.sqlite3")
        for label in ("empty file", "unrelated SQLite", "missing routine row", "missing journal column"):
            with self.subTest(label=label):
                database.touch()
                if label != "empty file":
                    with closing(sqlite3.connect(database)) as connection, connection:
                        if label == "unrelated SQLite":
                            connection.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
                        else:
                            connection.execute("CREATE TABLE fitness_log (id INTEGER PRIMARY KEY, revision INTEGER)")
                            if label == "missing routine row":
                                connection.execute("ALTER TABLE fitness_log ADD COLUMN records TEXT")
                                connection.execute("INSERT INTO fitness_log VALUES (1, 0, '{}')")
                            connection.execute("""
                                CREATE TABLE fitness_routines (id INTEGER PRIMARY KEY, revision INTEGER, content TEXT)
                            """)
                            if label == "missing journal column":
                                connection.execute("INSERT INTO fitness_log VALUES (1, 0)")
                                connection.execute("INSERT INTO fitness_routines VALUES (1, 0, '{}')")
                contents = database.read_bytes()
                self.assertEqual(self.request("GET", "/healthz", 503)[0],
                                 {"error": "Fitness Log storage is temporarily unavailable."})
                self.assertEqual(database.read_bytes(), contents)
                self.assertFalse(database.with_name(database.name + "-journal").exists())
                database.unlink()

    def test_readiness_reads_committed_active_wal_state_without_checkpointing(self):
        database = self.app.store.path
        with closing(self.app.store.connect()) as connection:
            self.assertEqual(connection.execute("PRAGMA journal_mode = WAL").fetchone(), ("wal",))
            connection.execute("PRAGMA wal_autocheckpoint = 0")
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            routine = connection.execute("SELECT id, revision, content FROM fitness_routines").fetchone()
            with connection:
                connection.execute("DELETE FROM fitness_routines WHERE id = 1")
            wal = database.with_name(database.name + "-wal")
            committed = wal.read_bytes()
            self.assertGreater(len(committed), 0)
            self.request("GET", "/healthz", 503)
            self.assertEqual(wal.read_bytes(), committed)
            with connection:
                connection.execute("INSERT INTO fitness_routines VALUES (?, ?, ?)", routine)
            committed = wal.read_bytes()
            self.assertEqual(self.request("GET", "/healthz", 200)[0], {"status": "ok"})
            self.assertEqual(wal.read_bytes(), committed)

    def test_readiness_returns_a_503_before_compose_timeout_when_storage_is_locked(self):
        with closing(self.app.store.connect()) as connection:
            connection.execute("BEGIN EXCLUSIVE")
            started = monotonic()
            self.request("GET", "/healthz", 503)
            self.assertLess(monotonic() - started, 2)
        self.assertEqual(self.request("GET", "/healthz", 200)[0], {"status": "ok"})

    def test_owner_removes_only_a_revoked_devices_synced_readings(self):
        owner = self.owner()
        write = {**owner, "Origin": ORIGIN}
        android = self.app.health.register_device("health-connect")
        self.upload(android, 1, {"health": {"weightKg": 74.4}})
        apple_values = {"steps": 7500, "health": {"weightKg": 76.8}}
        original_key = str(uuid4())
        accepted, _ = self.upload(self.apple, 1, apple_values, key=original_key)
        self.request("PUT", "/api/log", 200, headers=write,
                     data={"revision": 0, "records": {DAY: {"weight": 78.9, "notes": "Synthetic journal entry"}}})
        journal, _ = self.request("GET", "/api/log", 200, headers=owner)
        device_id = self.apple.device_id
        path = f"/api/health-devices/{device_id}/remove-readings"
        confirmation = {"deviceSuffix": device_id[-6:]}

        self.request("GET", path, 401)
        self.request("GET", path, 401, token=self.apple.token)
        self.request("POST", path, 401, token=self.agent(), data=confirmation, headers={"Origin": ORIGIN})
        self.request("DELETE", path, 405, headers=write)
        self.request("GET", path, 409, headers=owner)
        self.request("POST", path, 409, headers=write, data=confirmation)
        self.request("POST", f"/api/health-devices/{device_id}/revoke", 200, headers=write)

        self.request("HEAD", path, 200, headers=owner)
        body, headers = self.request("GET", path, 200, headers=owner)
        self.assertIn("no-store", headers["Cache-Control"])
        self.assertEqual(body, {"deviceId": device_id, "provider": "healthkit", "dates": 1, "metrics": 2,
                                "firstDate": DAY, "lastDate": DAY, "hasReadings": True})
        before, _ = self.request("GET", TODAY_DATA, 200, headers=owner)
        self.assertEqual(before["days"][DAY]["weightKg"]["value"], 76.8)
        self.request("POST", path, 403, headers=owner, data=confirmation)
        self.request("POST", path, 403, headers={**owner, "Origin": "https://different.example"}, data=confirmation)
        self.request("POST", path, 403, headers={**write, "Sec-Fetch-Site": "same-site"}, data=confirmation)
        self.request("POST", path, 400, headers=write, data={"deviceSuffix": device_id[-6:] + "_"})
        self.request("POST", path, 400, headers=write, data={**confirmation, "dates": [DAY]})
        self.assertEqual(self.request("GET", TODAY_DATA, 200, headers=owner)[0], before)

        result = {"removed": True, "revision": before["revision"] + 1}
        for _ in range(2):
            self.assertEqual(self.request("POST", path, 200, headers=write, data=confirmation)[0], result)
        self.upload(self.apple, 1, apple_values, status=401, key=original_key)
        self.upload(self.apple, 2, apple_values, status=401)
        after, _ = self.request("GET", TODAY_DATA, 200, headers=owner)
        self.assertEqual(after["revision"], result["revision"])
        self.assertEqual(set(after["days"][DAY]), {"weightKg"})
        self.assertEqual(after["days"][DAY]["weightKg"]["value"], 74.4)
        self.assertEqual(self.request("GET", TODAY_DATA + f"&device={device_id}", 200, headers=owner)[0]["days"], {})
        self.assertEqual(self.request("GET", COVERAGE + f"?deviceId={device_id}", 200, headers=owner)[0]["periods"], [])
        device = next(row for row in self.request("GET", "/api/health-devices", 200, headers=owner)[0]["devices"]
                      if row["deviceId"] == device_id)
        self.assertFalse(device["hasReadings"])
        self.assertEqual(device["lastSync"], accepted["lastSync"])
        self.assertEqual(self.request("GET", "/api/log", 200, headers=owner)[0], journal)

    def test_owner_coverage_includes_old_journal_imports_and_zero_without_readings_or_source_claims(self):
        owner = self.owner()
        empty, _ = self.request("GET", COVERAGE, 200, headers=owner)
        self.assertEqual(empty, {"source": "journal", "deviceId": None, "reportingTimezone": "UTC", "periods": []})
        old = "2021-08-08"
        dated = {
            DAY: {"weight": 76.3, "steps": 0, "health": {"weightKg": 75.4, "sugarG": 0, "heartRateBpm": 73}},
            "2024-01-02": {"notes": "Synthetic journal only", "proteinMeals": 2},
        }
        self.request("PUT", "/api/log", 200, headers={**owner, "Origin": ORIGIN},
                     data={"revision": 0, "records": dated})
        self.request("POST", "/api/health-sync", 200, token=LEGACY_TOKEN,
                     data={"days": {old: {"sleepMinutes": 386, "steps": 9200}}})
        self.upload(self.apple, 1, {"health": {"restingHeartRateBpm": 57}})
        before, _ = self.request("GET", "/api/log", 200, headers=owner)
        result, headers = self.request("GET", COVERAGE, 200, headers=owner)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(result, {"source": "journal", "deviceId": None, "reportingTimezone": "UTC", "periods": [{
            "timezone": None, "days": 2, "firstDate": old, "lastDate": DAY,
            "metrics": [
                {"metric": "heartRateBpm", "days": 1, "firstDate": DAY, "lastDate": DAY},
                {"metric": "sleepMinutes", "days": 1, "firstDate": old, "lastDate": old},
                {"metric": "steps", "days": 2, "firstDate": old, "lastDate": DAY},
                {"metric": "sugarG", "days": 1, "firstDate": DAY, "lastDate": DAY},
                {"metric": "weightKg", "days": 1, "firstDate": DAY, "lastDate": DAY},
            ],
        }]})
        self.assertEqual(self.request("GET", "/api/log", 200, headers=owner)[0], before)
        self.request("GET", COVERAGE, 401)
        self.request("GET", COVERAGE, 401, token=self.apple.token)
        self.request("GET", COVERAGE, 401, token=self.agent())
        self.request("GET", COVERAGE, 403, headers={**owner, "Origin": "https://different.example.test"})
        self.request("POST", COVERAGE, 405, headers={**owner, "Origin": ORIGIN}, data={})
        self.request("GET", COVERAGE + "?start=2024-01-01", 400, headers=owner)

    def test_owner_device_coverage_keeps_zones_distinct_and_excludes_cleared_values_after_revocation(self):
        owner = self.owner()
        old = "2021-08-08"
        self.upload(self.apple, 1, {"steps": 4_888, "health": {"weightKg": 75.2}})
        previous = self.run_wsgi(PortableApp({**self.settings, "FITNESSLOG_TIMEZONE": "Asia/Kolkata"}))
        self.request("POST", UPLOAD, 200, token=self.apple.token, key=str(uuid4()), server=previous,
                     data={"sequence": 2, "timezone": "Asia/Kolkata", "days": {DAY: {"steps": 11},
                           old: {"steps": 3_728, "sleepMinutes": 390}}})
        self.upload(self.apple, 3, {"steps": 0, "health": {"weightKg": None}})
        android = self.app.health.register_device("health-connect")
        self.upload(android, 1, {"steps": 8_333, "health": {"weightKg": 89.2}})
        self.assertTrue(self.app.health.revoke_device(self.apple.device_id))
        path = f"{COVERAGE}?deviceId={self.apple.device_id}"
        coverage, _ = self.request("GET", path, 200, headers=owner)
        self.assertEqual(coverage, {"source": "healthkit", "deviceId": self.apple.device_id,
                                    "reportingTimezone": "UTC", "periods": [
            {"timezone": "UTC", "days": 1, "firstDate": DAY, "lastDate": DAY,
             "metrics": [{"metric": "steps", "days": 1, "firstDate": DAY, "lastDate": DAY}]},
            {"timezone": "Asia/Kolkata", "days": 2, "firstDate": old, "lastDate": DAY, "metrics": [
                {"metric": "sleepMinutes", "days": 1, "firstDate": old, "lastDate": old},
                {"metric": "steps", "days": 2, "firstDate": old, "lastDate": DAY},
            ]},
        ]})
        self.assertEqual(self.request("HEAD", path, 200, headers=owner)[0], None)
        self.request("GET", path + f"&deviceId={android.device_id}", 400, headers=owner)
        self.request("GET", COVERAGE + "?deviceId=bad", 400, headers=owner)
        self.request("GET", COVERAGE + "?deviceId=" + "x" * 22, 404, headers=owner)
        never_synced = self.app.health.register_device("health-connect")
        empty, _ = self.request("GET", f"{COVERAGE}?deviceId={never_synced.device_id}", 200, headers=owner)
        self.assertEqual(empty, {"source": "health-connect", "deviceId": never_synced.device_id,
                                 "reportingTimezone": "UTC", "periods": []})

    def test_journal_reading_pages_keep_old_gaps_zeros_and_manual_values(self):
        owner = self.owner()
        start = datetime.fromisoformat("2021-08-08")
        dated = {(start + timedelta(days=index * 3)).date().isoformat(): {"steps": index * 100}
                 for index in range(35)}
        oldest = min(dated)
        dated[oldest].update({"weight": 76.3, "health": {"weightKg": 75.4}, "notes": "Synthetic journal only"})
        self.request("PUT", "/api/log", 200, headers={**owner, "Origin": ORIGIN},
                     data={"revision": 0, "records": dated})
        before, _ = self.request("GET", "/api/log", 200, headers=owner)
        expected = [{"date": day, "value": dated[day]["steps"]} for day in sorted(dated, reverse=True)]
        path = f"{READINGS}?metric=steps"
        head, headers = self.request("GET", path, 200, headers=owner)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(head, {"source": "journal", "deviceId": None, "timezone": None, "metric": "steps",
                                "readings": expected[:30], "nextBefore": expected[29]["date"]})
        cursor = head["nextBefore"]
        second, _ = self.request("GET", f"{path}&before={cursor}", 200, headers=owner)
        self.assertEqual(second, {**head, "readings": expected[30:], "nextBefore": None})
        self.assertEqual(second["readings"][-1], {"date": oldest, "value": 0})
        inclusive, _ = self.request("GET", f"{path}&through={cursor}", 200, headers=owner)
        self.assertEqual(inclusive["readings"], expected[29:])
        gap = (start + timedelta(days=1)).date().isoformat()
        self.assertEqual(self.request("GET", f"{path}&through={gap}", 200, headers=owner)[0]["readings"],
                         [{"date": oldest, "value": 0}])
        weight, _ = self.request("GET", f"{READINGS}?metric=weightKg", 200, headers=owner)
        self.assertEqual(weight["readings"], [{"date": oldest, "value": 76.3}])
        self.assertEqual(self.request("GET", "/api/log", 200, headers=owner)[0], before)

        self.request("GET", path, 401)
        self.request("GET", path, 401, token=self.apple.token)
        self.request("GET", path, 401, token=self.agent())
        self.request("GET", path, 403, headers={**owner, "Origin": "https://different.example.test"})
        self.request("PUT", path, 405, headers={**owner, "Origin": ORIGIN}, data={})
        for invalid in ("?metric=notes", "?metric=steps&metric=weightKg", "?metric=steps&timezone=UTC",
                        "?metric=steps&through=2024-02-31", f"?metric=steps&before={oldest}&through={oldest}",
                        "?metric=steps&limit=10000"):
            self.request("GET", READINGS + invalid, 400, headers=owner)

    def test_device_readings_page_one_zone_and_keep_retained_zeroes_after_revocation(self):
        owner = self.owner()
        old = "2021-08-08"
        sleep_stages = {"sleepLightMinutes": 225, "sleepDeepMinutes": 54, "sleepRemMinutes": 84, "sleepAwakeMinutes": 0}
        self.upload(self.apple, 1, {"steps": 4_888, "health": {"weightKg": 75.2, **sleep_stages}})
        previous = self.run_wsgi(PortableApp({**self.settings, "FITNESSLOG_TIMEZONE": "Asia/Kolkata"}))
        start = datetime.fromisoformat(old)
        dated = {(start + timedelta(days=index * 4)).date().isoformat(): {"steps": index * 50}
                 for index in range(34)}
        self.request("POST", UPLOAD, 200, token=self.apple.token, key=str(uuid4()), server=previous,
                     data={"sequence": 2, "timezone": "Asia/Kolkata", "days": dated})
        self.upload(self.apple, 3, {"steps": 0, "health": {"weightKg": None}})
        android = self.app.health.register_device("health-connect")
        self.upload(android, 1, {"steps": 8_333, "health": {"weightKg": 89.2}})
        self.assertTrue(self.app.health.revoke_device(self.apple.device_id))
        scope = f"deviceId={self.apple.device_id}"
        old_path = f"{READINGS}?{scope}&metric=steps&timezone=Asia%2FKolkata"
        expected = [{"date": day, "value": dated[day]["steps"]} for day in sorted(dated, reverse=True)]
        newest, _ = self.request("GET", old_path, 200, headers=owner)
        self.assertEqual(newest, {"source": "healthkit", "deviceId": self.apple.device_id, "timezone": "Asia/Kolkata",
                                  "metric": "steps", "readings": expected[:30], "nextBefore": expected[29]["date"]})
        cursor = newest["nextBefore"]
        older, _ = self.request("GET", f"{old_path}&before={cursor}", 200, headers=owner)
        self.assertEqual(older["readings"], expected[30:])
        self.assertIsNone(older["nextBefore"])
        jump, _ = self.request("GET", f"{old_path}&through={old}", 200, headers=owner)
        self.assertEqual(jump["readings"], [{"date": old, "value": 0}])
        current, _ = self.request("GET", f"{READINGS}?{scope}&timezone=UTC&metric=steps", 200, headers=owner)
        self.assertEqual(current["readings"], [{"date": DAY, "value": 0}])
        for metric, minutes in sleep_stages.items():
            with self.subTest(metric=metric):
                stages, _ = self.request("GET", f"{READINGS}?{scope}&timezone=UTC&metric={metric}", 200, headers=owner)
                self.assertEqual(stages["readings"], [{"date": DAY, "value": minutes}])
        cleared, _ = self.request("GET", f"{READINGS}?{scope}&timezone=UTC&metric=weightKg", 200, headers=owner)
        self.assertEqual(cleared["readings"], [])
        self.assertEqual(self.request("HEAD", old_path, 200, headers=owner)[0], None)
        self.request("GET", f"{READINGS}?{scope}&metric=steps", 400, headers=owner)
        self.request("GET", f"{READINGS}?{scope}&timezone=not/a/zone&metric=steps", 400, headers=owner)
        self.request("GET", f"{READINGS}?deviceId={'x' * 22}&timezone=UTC&metric=steps", 404, headers=owner)

    def test_receipt_replay_conflict_and_normalized_owner_read(self):
        key = str(uuid4())
        receipt, _ = self.upload(self.apple, 1, {"steps": 900, "health": {"weightKg": 75.125}}, key=key)
        self.assertEqual(receipt["sequence"], 1)
        self.assertEqual(set(receipt), {"sequence", "lastSync", "daysUpdated"})
        duplicate, _ = self.upload(self.apple, 1, {"health": {"weightKg": 75.125}, "steps": 900}, key=key)
        self.assertEqual(duplicate, receipt)
        for sequence, second_key in ((1, key), (1, str(uuid4())), (3, str(uuid4()))):
            conflict, _ = self.upload(self.apple, sequence, {"steps": 100}, status=409, key=second_key)
            self.assertEqual(conflict["expectedSequence"], 2)

        page, headers = self.request("GET", TODAY_DATA, 200, headers=self.owner())
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual((page["timezone"], page["revision"]), ("UTC", 1))
        results = page["days"][DAY]
        self.assertEqual(results["steps"], {
            "value": 900, "deviceId": self.apple.device_id, "provider": "healthkit",
            "sequence": 1, "revision": page["revision"], "updatedAt": receipt["lastSync"],
        })
        self.assertEqual(results["weightKg"]["value"], 75.125)
        self.assertNotIn("health", results)

    def test_long_android_history_remains_sparse_across_batches_and_replays(self):
        android = self.app.health.register_device("health-connect")
        first_date = datetime.fromisoformat(DAY).date()

        def date_at(offset):
            return (first_date + timedelta(days=offset)).isoformat()

        def upload(sequence, days, key, status=200):
            return self.request("POST", UPLOAD, status, token=android.token, key=key,
                                data={"sequence": sequence, "timezone": "UTC", "days": days})[0]

        first = {date_at(day): {"steps": 1000 + day} for day in range(90)}
        upload(1, {**first, date_at(90): {"steps": 9999}}, str(uuid4()), status=400)
        first_key, second_key = str(uuid4()), str(uuid4())
        receipt = upload(1, first, first_key)
        second = {date_at(180): {"steps": 0}, date_at(269): {"steps": 7000}}
        tail = upload(2, second, second_key)
        self.assertEqual((receipt["daysUpdated"], tail["daysUpdated"]), (90, 2))
        self.assertEqual(upload(1, first, first_key), receipt)
        self.assertEqual(upload(2, second, second_key), tail)

        path = f"/api/health-data?start={date_at(0)}&end={date_at(269)}&preferProvider=health-connect"
        history = self.request("GET", path, 200, headers=self.owner())[0]
        self.assertEqual(history["revision"], 2)
        self.assertEqual({day: row["steps"]["value"] for day, row in history["days"].items()}, {
            day: row["steps"] for day, row in {**first, **second}.items()
        })

    def test_credential_boundaries_and_https_only_native_write(self):
        request = {"key": str(uuid4()), "data": self.batch(1, {"steps": 9999})}
        owner = self.owner()
        agent = self.agent()
        self.request("GET", UPLOAD, 405, token=self.apple.token)
        self.request("POST", UPLOAD, 401, **request)
        self.request("POST", UPLOAD, 401, token="invalid-token", **request)
        invalid_key = self.apple.token[:-1] + ("A" if self.apple.token[-1] != "A" else "B")
        malformed = {"headers": {"Content-Type": "application/json"}, "data": b"not JSON", "key": str(uuid4())}
        self.request("POST", UPLOAD, 401, token=invalid_key, **malformed)
        self.request("POST", UPLOAD, 400, token=self.apple.token, **malformed)
        self.request("POST", UPLOAD, 401, headers=owner, **request)
        self.request("POST", UPLOAD, 401, token=agent, **request)
        self.request("POST", UPLOAD, 401, token=LEGACY_TOKEN, **request)
        self.request("POST", UPLOAD, 403, token=self.apple.token, headers={"Origin": ORIGIN}, **request)
        self.request("POST", UPLOAD, 403, token=self.apple.token, headers={"Sec-Fetch-Site": "same-origin"}, **request)
        self.request("POST", UPLOAD, 403, token=self.apple.token, headers={"Host": "other.example.test"}, **request)
        self.request("GET", TODAY_DATA, 401)
        self.request("GET", TODAY_DATA, 401, token=self.apple.token)
        self.request("GET", TODAY_DATA, 401, token=agent)
        self.request("GET", WEEKLY, 401, token=self.apple.token)
        self.request("POST", "/api/health-sync", 401, token=self.apple.token, data={"days": {DAY: {"steps": 200}}})

        plain = self.run_wsgi(PortableApp({**self.settings, "FITNESSLOG_ORIGIN": ""}))
        self.request("POST", UPLOAD, 403, token=self.apple.token, headers={"Host": "127.0.0.1"}, server=plain, **request)
        self.assertTrue(self.app.health.revoke_device(self.apple.device_id))
        self.request("POST", UPLOAD, 401, token=self.apple.token, **request)
        empty, _ = self.request("GET", TODAY_DATA, 200, headers=owner)
        self.assertEqual(empty["days"], {})

    def test_discover_health_capabilities_with_active_native_key(self):
        body, headers = self.request("GET", CAPABILITIES, 200, token=self.apple.token)
        self.assertEqual(body, {"sleepStages": True, "micronutrients": True, "expandedMicronutrients": True, "hrvRmssd": True,
                                "recordedTotalEnergy": True, "reportingTimezone": "UTC"})
        android = self.app.health.register_device("health-connect")
        self.assertEqual(self.request("GET", CAPABILITIES, 200, token=android.token)[0], body)
        self.assertEqual(headers["Cache-Control"], "no-store")
        for token in (None, "invalid", LEGACY_TOKEN, self.agent()):
            with self.subTest(token_class=type(token)):
                rejected, _ = self.request("GET", CAPABILITIES, 401, headers=self.owner(), token=token)
                self.assertNotIn("reportingTimezone", rejected)
        for header in ({"Origin": ORIGIN}, {"Sec-Fetch-Site": "same-origin"}):
            self.request("GET", CAPABILITIES, 403, token=self.apple.token, headers=header)
        self.request("GET", f"{CAPABILITIES}?unknown=true", 400, token=self.apple.token)
        self.request("POST", CAPABILITIES, 405, token=self.apple.token)
        self.request("GET", TODAY_DATA, 401, token=self.apple.token)
        local = self.run_wsgi(PortableApp({**self.settings, "FITNESSLOG_ORIGIN": ""}))
        self.request("GET", CAPABILITIES, 403, token=self.apple.token, headers={"Host": "localhost"}, server=local)
        self.app.health.revoke_device(self.apple.device_id)
        self.request("GET", CAPABILITIES, 401, token=self.apple.token)

    def test_timezone_change_preserves_receipts_and_recovers_the_same_device_and_sequence(self):
        baseline = self.batch(1, {"steps": 12000})
        pending = self.batch(2, {"steps": 13000})
        source_day = date.fromisoformat(DAY)
        originals = []
        for provider in ("healthkit", "health-connect"):
            device = self.app.health.register_device(provider)
            accepted_key = str(uuid4())
            receipt, _ = self.request("POST", UPLOAD, 200, data=baseline, token=device.token, key=accepted_key, raw=True)
            originals.append((provider, device, accepted_key, receipt))

        zone = "Europe/Rome"
        changed_app = PortableApp({**self.settings, "FITNESSLOG_TIMEZONE": zone})
        changed = self.run_wsgi(changed_app)
        for provider, device, accepted_key, receipt in originals:
            with self.subTest(provider=provider):
                old_days = self.app.health.read_daily(source_day, source_day, device_id=device.device_id)["days"]
                capabilities, _ = self.request("GET", CAPABILITIES, 200, token=device.token, server=changed)
                self.assertEqual(capabilities["reportingTimezone"], zone)
                calls = {"token": device.token, "server": changed}
                self.assertEqual(self.request("POST", UPLOAD, 200, data=baseline, key=accepted_key, raw=True, **calls)[0],
                                 receipt)
                pending_key = str(uuid4())
                rejection = {
                    "error": "The reporting timezone must match this Fitness Log installation.",
                    "code": "health_reporting_timezone_changed", "reportingTimezone": zone, "expectedSequence": 2,
                }
                for _ in range(2):
                    self.assertEqual(self.request("POST", UPLOAD, 400, data=pending, key=pending_key, **calls)[0],
                                     rejection)
                for data, key in ((pending, accepted_key), (baseline, str(uuid4())),
                                  ({**pending, "sequence": 3}, str(uuid4()))):
                    conflict, _ = self.request("POST", UPLOAD, 409, data=data, key=key, **calls)
                    self.assertEqual(conflict["expectedSequence"], 2)
                    self.assertEqual(set(conflict), {"error", "expectedSequence"})
                with closing(self.app.store.connect()) as connection:
                    self.assertEqual(connection.execute(
                        "SELECT sequence FROM health_ingest_receipts WHERE device_id = ?", (device.device_id,)
                    ).fetchall(), [(1,)])
                current = changed_app.health.read_daily(source_day, source_day, device_id=device.device_id)
                self.assertEqual(current["days"], {})

                reread = {**self.batch(2, {"steps": 13200}), "timezone": zone}
                accepted, _ = self.request("POST", UPLOAD, 200, data=reread, key=str(uuid4()), **calls)
                self.assertEqual(accepted["sequence"], 2)
                self.assertEqual(self.request("POST", UPLOAD, 200, data=baseline, key=accepted_key, raw=True, **calls)[0],
                                 receipt)
                self.assertEqual(self.app.health.read_daily(source_day, source_day, device_id=device.device_id)["days"],
                                 old_days)
                local = changed_app.health.read_daily(source_day, source_day, device_id=device.device_id)["days"]
                self.assertEqual(local[DAY]["steps"]["value"], 13200)
                self.assertEqual(local[DAY]["steps"]["sequence"], 2)

    def test_timezone_change_rejects_malformed_batches_before_recovery(self):
        android = self.app.health.register_device("health-connect")
        zone = "America/Los_Angeles"
        changed_app = PortableApp({**self.settings, "FITNESSLOG_TIMEZONE": zone})
        changed_app.health.clock = lambda: datetime(2024, 3, 11, 0, 30, tzinfo=UTC)
        changed = self.run_wsgi(changed_app)
        pending = {"sequence": 1, "timezone": "UTC", "days": {"2024-03-11": {"steps": 12000}}}
        key = str(uuid4())
        unauthorized, _ = self.request("POST", UPLOAD, 401, server=changed, data=pending, key=key)
        self.assertNotIn("reportingTimezone", unauthorized)
        generic = {"error": "Fitness Log could not validate the request."}
        for payload, request_key in (
            (pending, "invalid key"),
            ({**pending, "timezone": "Invalid/Missing_Reporting_Zone"}, key),
            ({**pending, "timezone": "/Invalid/Absolute_Reporting_Zone"}, key),
            ({**pending, "days": {"2024-03-12": {"steps": 12000}}}, key),
            ({**pending, "days": {"2024-03-11": {"steps": -1}}}, key),
            ({"sequence": 1, "timezone": "America/New_York", "days": {
                "2024-03-10": {"health": {"totalEnergyKcal": 1500, "totalEnergyCoverageSeconds": 86400}},
            }}, key),
        ):
            rejected, _ = self.request("POST", UPLOAD, 400, data=payload, key=request_key, token=android.token,
                                       server=changed)
            self.assertEqual(rejected, generic)
        # This date is today in the submitted UTC zone and still tomorrow in Los Angeles.
        eligible, _ = self.request("POST", UPLOAD, 400, data=pending, key=key, token=android.token, server=changed)
        self.assertEqual(eligible, {
            "error": "The reporting timezone must match this Fitness Log installation.",
            "code": "health_reporting_timezone_changed", "reportingTimezone": zone, "expectedSequence": 1,
        })

    def test_hrv_statistics_are_sourced_independently_and_sparse_batches_keep_history(self):
        android = self.app.health.register_device("health-connect")
        owner = self.owner()
        apple, _ = self.upload(self.apple, 1, {"health": {"heartRateVariabilityMs": 59.375}})
        daily = {"health": {"hrvRmssdMs": 41.125}}
        key = str(uuid4())
        android_report, _ = self.upload(android, 1, daily, key=key)
        self.upload(android, 2, {"steps": 4100})
        self.assertEqual(self.upload(android, 1, daily, key=key)[0], android_report)

        for preferred in ("healthkit", "health-connect"):
            data, _ = self.request("GET", TODAY_DATA + "&preferProvider=" + preferred, 200, headers=owner)
            metrics = data["days"][DAY]
            for field, value, provider, device, receipt, revision in (
                ("hrvRmssdMs", 41.125, "health-connect", android, android_report, 2),
                ("heartRateVariabilityMs", 59.375, "healthkit", self.apple, apple, 1),
            ):
                self.assertEqual(metrics[field], {
                    "value": value, "provider": provider, "deviceId": device.device_id,
                    "sequence": 1, "revision": revision, "updatedAt": receipt["lastSync"],
                })
        for device, missing in ((android, "heartRateVariabilityMs"), (self.apple, "hrvRmssdMs")):
            data, _ = self.request("GET", TODAY_DATA + "&device=" + device.device_id, 200, headers=owner)
            self.assertNotIn(missing, data["days"][DAY])
        self.assertEqual(self.request("GET", "/api/log", 200, headers=owner)[0]["records"], {})

    def test_rmssd_requires_paired_health_connect_and_accepts_sdk_bounds(self):
        android = self.app.health.register_device("health-connect")
        owner = self.owner()
        for invalid in (None, True, "40", 0, 0.99999, 200.01):
            with self.subTest(value=invalid):
                self.upload(android, 1, {"health": {"hrvRmssdMs": invalid}}, status=400)
        self.upload(self.apple, 1, {"health": {"hrvRmssdMs": 40}}, status=400)
        self.request("POST", "/api/health-sync", 400, token=LEGACY_TOKEN,
                     data={"days": {DAY: {"health": {"hrvRmssdMs": 40}}}})
        self.request("PUT", "/api/log", 400, headers={**owner, "Origin": ORIGIN},
                     data={"revision": 0, "records": {DAY: {"health": {"hrvRmssdMs": 40}}}})
        self.assertEqual(self.request("GET", TODAY_DATA, 200, headers=owner)[0]["revision"], 0)
        for sequence, value in ((1, 1), (2, 200)):
            self.upload(android, sequence, {"health": {"hrvRmssdMs": value}})
            data, _ = self.request("GET", TODAY_DATA, 200, headers=owner)
            self.assertEqual(data["days"][DAY]["hrvRmssdMs"]["value"], value)

    def test_recorded_total_energy_preserves_partial_coverage_zero_and_receipt(self):
        complete = self.app.health.register_device("health-connect")
        partial = self.app.health.register_device("health-connect")
        owner = self.owner()
        key = str(uuid4())
        zero = {"health": {"totalEnergyKcal": 0, "totalEnergyCoverageSeconds": 86_400}}
        tiny = {"health": {"totalEnergyKcal": 0.0000237, "totalEnergyCoverageSeconds": 3_600}}
        self.upload(self.apple, 1, {"health": {"activeEnergyKcal": 170.5, "restingEnergyKcal": 920}})
        receipt, _ = self.upload(complete, 1, zero, key=key)
        self.upload(partial, 1, tiny)
        self.upload(complete, 2, {"steps": 4_105})
        self.assertEqual(self.upload(complete, 1, zero, key=key)[0], receipt)
        self.upload(complete, 1, {"health": {**zero["health"], "totalEnergyCoverageSeconds": 86_399}},
                    key=key, status=409)

        def energy(path):
            data, _ = self.request("GET", path, 200, headers=owner)
            day = data["days"][DAY]
            self.assertNotIn("totalEnergyCoverageSeconds", day)
            return day["totalEnergyKcal"]

        best = energy(TODAY_DATA + "&preferProvider=healthkit")
        self.assertEqual(best, {"value": 0, "provider": "health-connect", "deviceId": complete.device_id,
                                "sequence": 1, "revision": 2, "updatedAt": receipt["lastSync"],
                                "coverageSeconds": 86_400, "reportingDaySeconds": 86_400})
        for option in ("device", "preferDevice"):
            reading = energy(f"{TODAY_DATA}&{option}={partial.device_id}")
            self.assertEqual((reading["value"], reading["coverageSeconds"], reading["reportingDaySeconds"]),
                             (0.0000237, 3_600, 86_400))
        history = f"{READINGS}?deviceId={partial.device_id}&timezone=UTC&metric=totalEnergyKcal"
        self.assertTrue(self.app.health.revoke_device(partial.device_id))
        page, _ = self.request("GET", history, 200, headers=owner)
        self.assertEqual(page["readings"], [{"date": DAY, "value": 0.0000237,
                                             "coverageSeconds": 3_600, "reportingDaySeconds": 86_400}])
        self.request("GET", history, 401, token=complete.token)
        self.request("GET", history.replace("metric=totalEnergyKcal", "metric=totalEnergyCoverageSeconds"),
                     400, headers=owner)
        coverage, _ = self.request("GET", f"{COVERAGE}?deviceId={partial.device_id}", 200, headers=owner)
        self.assertEqual(coverage["periods"][0]["metrics"], [
            {"metric": "totalEnergyKcal", "days": 1, "firstDate": DAY, "lastDate": DAY},
        ])
        self.assertEqual(self.request("GET", "/api/log", 200, headers=owner)[0]["records"], {})

    def test_preferred_partial_energy_keeps_best_full_day_fallback_for_progress(self):
        selected = self.app.health.register_device("health-connect")
        earlier_full = self.app.health.register_device("health-connect")
        newer_full = self.app.health.register_device("health-connect")
        owner = self.owner()
        full = {"health": {"totalEnergyKcal": 1750, "totalEnergyCoverageSeconds": 86400}}
        full_zero = {"health": {"totalEnergyKcal": 0, "totalEnergyCoverageSeconds": 86400}}
        partial = {"health": {"totalEnergyKcal": 500, "totalEnergyCoverageSeconds": 3600}}
        self.upload(earlier_full, 1, full)
        self.upload(newer_full, 1, full_zero)
        self.upload(selected, 1, partial)

        default, _ = self.request("GET", TODAY_DATA, 200, headers=owner)
        default_energy = default["days"][DAY]["totalEnergyKcal"]
        self.assertEqual(default_energy["value"], 0)
        self.assertEqual(default_energy["deviceId"], newer_full.device_id)
        self.assertNotIn("fullDayFallback", default_energy)

        strict, _ = self.request("GET", TODAY_DATA + "&device=" + selected.device_id, 200, headers=owner)
        strict_energy = strict["days"][DAY]["totalEnergyKcal"]
        self.assertEqual(strict_energy["value"], 500)
        self.assertEqual(strict_energy["coverageSeconds"], 3600)
        self.assertNotIn("fullDayFallback", strict_energy)

        preferred, _ = self.request("GET", TODAY_DATA + "&preferDevice=" + selected.device_id, 200, headers=owner)
        self.assertEqual(preferred["days"][DAY]["totalEnergyKcal"], {
            **strict_energy, "fullDayFallback": default_energy,
        })
        preferred_full, _ = self.request("GET", TODAY_DATA + "&preferDevice=" + earlier_full.device_id,
                                         200, headers=owner)
        self.assertEqual(preferred_full["days"][DAY]["totalEnergyKcal"]["value"], 1750)
        self.assertNotIn("fullDayFallback", preferred_full["days"][DAY]["totalEnergyKcal"])

        per_device, _ = self.request("GET", f"{READINGS}?deviceId={selected.device_id}&timezone=UTC&metric=totalEnergyKcal",
                                     200, headers=owner)
        self.assertEqual(per_device["readings"], [{"date": DAY, "value": 500,
                                                  "coverageSeconds": 3600, "reportingDaySeconds": 86400}])

    def test_recorded_total_energy_requires_a_pair_and_an_authorized_device(self):
        android = self.app.health.register_device("health-connect")
        owner = self.owner()
        for measures in (
            {"totalEnergyKcal": 0}, {"totalEnergyCoverageSeconds": 3_600},
            {"totalEnergyKcal": 1, "totalEnergyCoverageSeconds": 86_401},
            *({"totalEnergyKcal": 0, "totalEnergyCoverageSeconds": value} for value in (
                None, 0, 0.5, True, 172_801)),
            *({"totalEnergyKcal": value, "totalEnergyCoverageSeconds": 60} for value in (
                None, True, -0.5, 100_001)),
        ):
            with self.subTest(measures=measures):
                self.upload(android, 1, {"steps": 100, "health": measures}, status=400)
        pair = {"totalEnergyKcal": 0, "totalEnergyCoverageSeconds": 700}
        self.upload(self.apple, 1, {"health": pair}, status=400)
        for fields in (pair, {"totalEnergyKcal": 0}):
            self.request("POST", "/api/health-sync", 400, token=LEGACY_TOKEN,
                         data={"days": {DAY: {"health": fields}}})
            self.request("PUT", "/api/log", 400, headers={**owner, "Origin": ORIGIN},
                         data={"revision": 0, "records": {DAY: {"health": fields}}})
        self.assertEqual(self.request("GET", TODAY_DATA, 200, headers=owner)[0]["revision"], 0)
        self.upload(android, 1, {"health": {"activeEnergyKcal": 77}})
        self.assertNotIn("totalEnergyKcal", self.request("GET", TODAY_DATA, 200, headers=owner)[0]["days"][DAY])

    def test_recorded_total_energy_respects_clock_changes_in_the_collected_zone(self):
        android = self.app.health.register_device("health-connect")
        zone = "Europe/Rome"
        spring, autumn = "2024-03-31", "2024-10-27"
        server = self.run_wsgi(PortableApp({**self.settings, "FITNESSLOG_TIMEZONE": zone}))
        request = {"sequence": 1, "timezone": zone, "days": {
            spring: {"health": {"totalEnergyKcal": 1600, "totalEnergyCoverageSeconds": 23 * 3_600}},
            autumn: {"health": {"totalEnergyKcal": 1900, "totalEnergyCoverageSeconds": 24 * 3_600}},
        }}
        owner = self.owner(server)
        self.request("POST", UPLOAD, 200, token=android.token, key=str(uuid4()), data=request, server=server)
        path = f"{READINGS}?deviceId={android.device_id}&timezone=Europe%2FRome&metric=totalEnergyKcal"
        page, _ = self.request("GET", path, 200, headers=owner, server=server)
        self.assertEqual(page["readings"], [
            {"date": autumn, "value": 1900, "coverageSeconds": 24 * 3_600, "reportingDaySeconds": 25 * 3_600},
            {"date": spring, "value": 1600, "coverageSeconds": 23 * 3_600, "reportingDaySeconds": 23 * 3_600},
        ])
        request["sequence"] += 1
        request["days"][spring]["health"]["totalEnergyCoverageSeconds"] += 1
        self.request("POST", UPLOAD, 400, token=android.token, key=str(uuid4()), data=request, server=server)
        self.assertEqual(self.request("GET", path, 200, headers=owner, server=server)[0], page)

    def test_reporting_day_length_handles_skipped_and_repeated_midnights(self):
        calendars = (("America/Santiago", date(2024, 9, 8), 23), ("Pacific/Apia", date(2011, 12, 30), 0),
                     ("Pacific/Kwajalein", date(1969, 9, 30), 47))
        for zone, day, hours in calendars:
            with self.subTest(zone=zone, day=day):
                self.assertEqual(_reporting_day_seconds(day, ZoneInfo(zone)), hours * 3_600)

    def test_measured_source_selection_and_private_projection(self):
        android = self.app.health.register_device("health-connect")
        owner = self.owner()
        manual, _ = self.request("PUT", "/api/log", 200, headers={**owner, "Origin": ORIGIN},
                                 data={"revision": 0, "records": {DAY: {"weight": 76}}})
        stages = {"sleepLightMinutes": 225, "sleepDeepMinutes": 54, "sleepRemMinutes": 84, "sleepAwakeMinutes": 0}
        self.upload(self.apple, 1, {"steps": 19871, "sleepMinutes": 503, "health": {**stages, "waterMl": 350}})
        self.upload(android, 1, {"steps": 20482, "health": {
            "activeEnergyKcal": 0, "weightKg": 75.5, "waterMl": 0, "bloodGlucoseMgDl": 98.625,
        }})

        apple_values, _ = self.request("GET", TODAY_DATA + "&preferProvider=healthkit", 200, headers=owner)
        self.assertEqual(apple_values["days"][DAY]["steps"]["value"], 19871)
        self.assertEqual(apple_values["days"][DAY]["waterMl"]["value"], 350)
        self.assertEqual(apple_values["days"][DAY]["bloodGlucoseMgDl"]["provider"], "health-connect")
        android_values, _ = self.request(
            "GET", TODAY_DATA + "&preferDevice=" + android.device_id, 200, headers=owner,
        )
        self.assertEqual(android_values["days"][DAY]["steps"]["value"], 20482)
        self.assertEqual(android_values["days"][DAY]["sleepMinutes"]["provider"], "healthkit")
        for metric, minutes in stages.items():
            observation = android_values["days"][DAY][metric]
            self.assertEqual((observation["provider"], observation["value"]), ("healthkit", minutes))
        self.assertEqual(android_values["days"][DAY]["activeEnergyKcal"]["value"], 0)
        self.assertEqual(android_values["days"][DAY]["waterMl"]["value"], 0)
        self.assertEqual(android_values["days"][DAY]["weightKg"]["value"], 75.5)
        self.assertEqual(android_values["days"][DAY]["weightKg"]["provider"], "health-connect")

        self.upload(self.apple, 2, {"steps": None})
        fallback, _ = self.request("GET", TODAY_DATA + "&preferProvider=healthkit", 200, headers=owner)
        self.assertEqual(fallback["days"][DAY]["steps"]["provider"], "health-connect")
        correction, _ = self.request("GET", TODAY_DATA + "&device=" + self.apple.device_id, 200, headers=owner)
        self.assertIsNone(correction["days"][DAY]["steps"]["value"])
        self.assertEqual(correction["days"][DAY]["steps"]["sequence"], 2)
        unchanged, _ = self.request("GET", "/api/log", 200, headers=owner)
        self.assertEqual(unchanged, manual)

        weekly, _ = self.request("GET", WEEKLY, 200, token=self.agent())
        self.assertEqual(weekly, {"items": [{
            "weekStart": "2024-01-01", "sessions": 0, "sets": 0, "reps": 0, "resistanceVolumeKg": 0,
        }]})
        public, _ = self.request("GET", "/healthz", 200)
        self.assertEqual(public, {"status": "ok"})

    def test_android_weight_replacement_and_removal_replay_and_keep_other_sources(self):
        android = self.app.health.register_device("health-connect")
        owner = self.owner()
        manual, _ = self.request("PUT", "/api/log", 200, headers={**owner, "Origin": ORIGIN},
                                 data={"revision": 0, "records": {DAY: {"weight": 76}}})
        self.upload(self.apple, 1, {"health": {"weightKg": 74.2}})
        apple_path = TODAY_DATA + "&device=" + self.apple.device_id
        apple_before = self.request("GET", apple_path, 200, headers=owner)[0]["days"][DAY]

        values = {"steps": 4100, "sleepMinutes": 438, "health": {"weightKg": 75.5, "activeEnergyKcal": 207}}
        upsert_key = str(uuid4())
        upsert, _ = self.upload(android, 1, values, key=upsert_key)
        android_path = TODAY_DATA + "&device=" + android.device_id
        android_before = self.request("GET", android_path, 200, headers=owner)[0]["days"][DAY]
        self.assertEqual(android_before["weightKg"]["value"], 75.5)

        replacement_key = str(uuid4())
        replacement = {"health": {"weightKg": 74.9}}
        replaced, _ = self.upload(android, 2, replacement, key=replacement_key)
        updated = self.request("GET", android_path, 200, headers=owner)[0]
        self.assertEqual(updated["days"][DAY], {**android_before, "weightKg": {
            "value": 74.9, "deviceId": android.device_id, "provider": "health-connect",
            "sequence": 2, "revision": updated["revision"], "updatedAt": replaced["lastSync"],
        }})
        self.assertEqual(self.upload(android, 2, replacement, key=replacement_key)[0], replaced)

        clear_key = str(uuid4())
        correction = {"health": {"weightKg": None}}
        cleared, _ = self.upload(android, 3, correction, key=clear_key)
        self.assertEqual((cleared["sequence"], cleared["daysUpdated"]), (3, 1))
        saved = self.request("GET", android_path, 200, headers=owner)[0]
        self.assertEqual(saved["days"][DAY], {**android_before, "weightKg": {
            "value": None, "deviceId": android.device_id, "provider": "health-connect",
            "sequence": 3, "revision": saved["revision"], "updatedAt": cleared["lastSync"],
        }})
        self.assertEqual(self.upload(android, 3, correction, key=clear_key)[0], cleared)
        self.assertEqual(self.upload(android, 2, replacement, key=replacement_key)[0], replaced)
        self.assertEqual(self.upload(android, 1, values, key=upsert_key)[0], upsert)
        self.assertEqual(self.request("GET", android_path, 200, headers=owner)[0], saved)

        fallback, _ = self.request("GET", TODAY_DATA + "&preferDevice=" + android.device_id, 200, headers=owner)
        self.assertEqual(fallback["days"][DAY]["weightKg"], apple_before["weightKg"])
        self.assertEqual(self.request("GET", apple_path, 200, headers=owner)[0]["days"][DAY], apple_before)
        self.assertEqual(self.request("GET", "/api/log", 200, headers=owner)[0], manual)

    def test_android_correction_replay_requires_the_current_unrevoked_device_key(self):
        android = self.app.health.register_device("health-connect")
        sibling = self.app.health.register_device("health-connect")
        owner = self.owner()
        owner_write = {**owner, "Origin": ORIGIN}
        manual, _ = self.request("PUT", "/api/log", 200, headers=owner_write,
                                 data={"revision": 0, "records": {DAY: {"weight": 76}}})
        self.upload(sibling, 1, {"health": {"weightKg": 74.2}})
        self.upload(android, 1, {"steps": 4100, "health": {"weightKg": 75.5}})
        android_path = TODAY_DATA + "&device=" + android.device_id
        preferred_path = TODAY_DATA + "&preferDevice=" + android.device_id
        active, _ = self.request("GET", preferred_path, 200, headers=owner)
        self.assertEqual(active["days"][DAY]["weightKg"]["deviceId"], android.device_id)

        body = json.dumps(self.batch(2, {"health": {"weightKg": None}})).encode()
        correction_key = str(uuid4())

        def submit_correction(device, status):
            return self.request("POST", UPLOAD, status, token=device.token, key=correction_key,
                                headers={"Content-Type": "application/json"}, data=body)[0]

        receipt = submit_correction(android, 200)
        self.assertEqual((receipt["sequence"], receipt["daysUpdated"]), (2, 1))
        accepted, _ = self.request("GET", android_path, 200, headers=owner)
        self.assertIsNone(accepted["days"][DAY]["weightKg"]["value"])

        rotated = self.app.health.rotate_device(android.device_id)
        self.assertEqual(rotated.device_id, android.device_id)
        submit_correction(android, 401)
        self.assertEqual(submit_correction(rotated, 200), receipt)
        self.assertEqual(self.request("GET", android_path, 200, headers=owner)[0], accepted)

        self.request("POST", f"/api/health-devices/{android.device_id}/revoke", 200, headers=owner_write)
        submit_correction(rotated, 401)
        self.assertEqual(self.request("GET", android_path, 200, headers=owner)[0], accepted)
        self.assertEqual(self.upload(sibling, 2, {"health": {"weightKg": 74.3}})[0]["sequence"], 2)
        fallback, _ = self.request("GET", preferred_path, 200, headers=owner)
        weight = fallback["days"][DAY]["weightKg"]
        self.assertEqual((weight["deviceId"], weight["provider"], weight["value"]),
                         (sibling.device_id, "health-connect", 74.3))
        self.assertEqual(self.request("GET", "/api/log", 200, headers=owner)[0], manual)

    def test_healthkit_weight_replacement_and_removal_keep_other_sources_and_replay_safely(self):
        android = self.app.health.register_device("health-connect")
        owner = self.owner()
        manual, _ = self.request("PUT", "/api/log", 200, headers={**owner, "Origin": ORIGIN},
                                 data={"revision": 0, "records": {DAY: {"weight": 76}}})
        self.upload(android, 1, {"health": {"weightKg": 75.5}})
        android_path = TODAY_DATA + "&device=" + android.device_id
        alternate = self.request("GET", android_path, 200, headers=owner)[0]["days"][DAY]["weightKg"]
        apple_path = TODAY_DATA + "&device=" + self.apple.device_id
        preferred_path = TODAY_DATA + "&preferProvider=healthkit"
        self.upload(self.apple, 1, {"steps": 4100, "health": {"weightKg": 74.2, "heartRateBpm": 69}})

        replacement = {"health": {"weightKg": 74.8}}
        replacement_key = str(uuid4())
        replaced, _ = self.upload(self.apple, 2, replacement, key=replacement_key)
        changed, _ = self.request("GET", apple_path, 200, headers=owner)
        revised_weight = changed["days"][DAY]["weightKg"]
        self.assertEqual(revised_weight, {
            "value": 74.8, "deviceId": self.apple.device_id, "provider": "healthkit",
            "sequence": 2, "revision": changed["revision"], "updatedAt": replaced["lastSync"],
        })
        preferred, _ = self.request("GET", preferred_path, 200, headers=owner)
        self.assertEqual(preferred["days"][DAY]["weightKg"], revised_weight)

        # HealthKit cannot report why a read returned no weight. An omitted weight preserves it.
        self.upload(self.apple, 3, {"health": {"heartRateBpm": 71}})
        before_removal = self.request("GET", apple_path, 200, headers=owner)[0]["days"][DAY]
        self.assertEqual(before_removal["weightKg"], revised_weight)
        self.assertEqual(before_removal["heartRateBpm"]["value"], 71)

        removal_key = str(uuid4())
        removal = {"health": {"weightKg": None}}
        removed, _ = self.upload(self.apple, 4, removal, key=removal_key)
        cleared, _ = self.request("GET", apple_path, 200, headers=owner)
        self.assertEqual(cleared["days"][DAY], {**before_removal, "weightKg": {
            **revised_weight, "value": None, "sequence": 4, "revision": cleared["revision"],
            "updatedAt": removed["lastSync"],
        }})
        self.assertEqual(self.upload(self.apple, 2, replacement, key=replacement_key)[0], replaced)
        conflict, _ = self.upload(self.apple, 2, replacement, status=409)
        self.assertEqual(conflict["expectedSequence"], 5)
        self.assertEqual(self.request("GET", apple_path, 200, headers=owner)[0], cleared)
        fallback, _ = self.request("GET", preferred_path, 200, headers=owner)
        self.assertEqual(fallback["days"][DAY]["weightKg"], alternate)

        self.upload(self.apple, 5, {"health": {"weightKg": 75.1}})
        restored, _ = self.request("GET", apple_path, 200, headers=owner)
        self.assertEqual(restored["days"][DAY]["weightKg"]["value"], 75.1)
        self.assertEqual(self.upload(self.apple, 4, removal, key=removal_key)[0], removed)
        self.assertEqual(self.request("GET", apple_path, 200, headers=owner)[0], restored)
        self.assertEqual(self.request("GET", android_path, 200, headers=owner)[0]["days"][DAY]["weightKg"], alternate)
        self.assertEqual(self.request("GET", "/api/log", 200, headers=owner)[0], manual)

    def test_healthkit_correction_accepts_weight_without_native_sample_metadata(self):
        owner = self.owner()
        self.upload(self.apple, 1, {"health": {"weightKg": 74.2}})
        path = TODAY_DATA + "&device=" + self.apple.device_id
        before, _ = self.request("GET", path, 200, headers=owner)
        correction = {"health": {"weightKg": None}}
        batch = self.batch(2, correction)
        for request in (
            {**batch, "anchor": "fixture-healthkit-anchor"},
            self.batch(2, {**correction, "correctionReason": "sample-deleted"}),
            self.batch(2, {"health": {"weightKg": None, "sampleId": str(uuid4())}}),
        ):
            self.request("POST", UPLOAD, 400, token=self.apple.token, key=str(uuid4()), data=request)
        self.assertEqual(self.request("GET", path, 200, headers=owner)[0], before)
        self.assertEqual(self.upload(self.apple, 2, correction)[0]["sequence"], 2)

    def test_only_the_authenticated_native_device_can_correct_its_weight(self):
        android = self.app.health.register_device("health-connect")
        owner = self.owner()
        self.upload(self.apple, 1, {"health": {"weightKg": 74.2}})
        self.upload(android, 1, {"health": {"weightKg": 75.5}})
        paths = [TODAY_DATA + "&device=" + device.device_id for device in (self.apple, android)]
        versions = [self.request("GET", path, 200, headers=owner)[0] for path in paths]

        clear = {"health": {"weightKg": None}}
        payload = self.batch(2, clear)
        for token in (self.agent(), LEGACY_TOKEN):
            self.request("POST", UPLOAD, 401, token=token, key=str(uuid4()), data=payload)
        self.request("POST", UPLOAD, 400, token=android.token, key=str(uuid4()),
                     data={**payload, "deviceId": self.apple.device_id})
        self.request("POST", UPLOAD + "?device=" + self.apple.device_id, 400,
                     token=android.token, key=str(uuid4()), data=payload)

        legacy = "/api/health-sync"
        self.request("POST", legacy, 401, token=android.token, data={"days": {DAY: clear}})
        self.request("POST", legacy, 400, token=LEGACY_TOKEN, data={"days": {DAY: clear}})
        self.request("POST", legacy, 200, token=LEGACY_TOKEN,
                     data={"days": {DAY: {"health": {"weightKg": 73.1}}}})
        self.assertEqual([self.request("GET", path, 200, headers=owner)[0] for path in paths], versions)

    def test_android_additional_daily_metrics_preserve_omitted_values_and_replay(self):
        android = self.app.health.register_device("health-connect")
        owner = self.owner()
        android_path = TODAY_DATA + "&device=" + android.device_id
        initial = {"steps": 4100, "health": {**ANDROID_DAILY_METRICS, **ANDROID_FOOD_AND_GLUCOSE}}
        original_key = str(uuid4())
        receipt, _ = self.upload(android, 1, initial, key=original_key)
        before, _ = self.request("GET", android_path, 200, headers=owner)
        original = before["days"][DAY]
        self.assertEqual(original, {
            metric: {"value": value, "deviceId": android.device_id, "provider": "health-connect",
                     "sequence": 1, "revision": before["revision"], "updatedAt": receipt["lastSync"]}
            for metric, value in {"steps": 4100, **initial["health"]}.items()
        })

        update, _ = self.upload(android, 2, {"health": {"heartRateBpm": 76}})
        saved, _ = self.request("GET", android_path, 200, headers=owner)
        self.assertEqual(saved["days"][DAY], {**original, "heartRateBpm": {
            **original["heartRateBpm"], "value": 76, "sequence": 2,
            "revision": saved["revision"], "updatedAt": update["lastSync"],
        }})
        self.assertEqual(self.upload(android, 1, initial, key=original_key)[0], receipt)
        stale, _ = self.upload(android, 1, initial, status=409)
        self.assertEqual(stale["expectedSequence"], 3)
        self.assertEqual(self.request("GET", android_path, 200, headers=owner)[0], saved)

    def test_micronutrients_preserve_sparse_values_and_keep_the_owner_journal_separate(self):
        owner = self.owner()
        manual, _ = self.request("PUT", "/api/log", 200, headers={**owner, "Origin": ORIGIN},
                                 data={"revision": 0, "records": {DAY: {"health": {"ironMg": 0}}}})
        self.assertEqual(manual["records"][DAY]["health"], {"ironMg": 0})
        readings = {"vitaminDUg": 12.5, "vitaminB12Ug": 0, "ironMg": 8.12345, "calciumMg": 100_000}
        for field, value in (("vitaminDUg", 100_000_001), ("vitaminB12Ug", -1),
                             ("ironMg", 100_001), ("calciumMg", True), ("vitaminDIu", 10)):
            with self.subTest(field=field):
                self.upload(self.apple, 1, {"health": {**readings, field: value}}, status=400)
        self.assertEqual(self.request("GET", TODAY_DATA, 200, headers=owner)[0]["days"], {})

        first_key = str(uuid4())
        receipt, _ = self.upload(self.apple, 1, {"health": readings}, key=first_key)
        self.upload(self.apple, 2, {"health": {"calciumMg": None, "proteinG": 18.5}})
        self.assertEqual(self.upload(self.apple, 1, {"health": readings}, key=first_key)[0], receipt)
        result, _ = self.request("GET", TODAY_DATA, 200, headers=owner)
        values = result["days"][DAY]
        self.assertEqual({field: row["value"] for field, row in values.items()}, {
            "vitaminDUg": 12.5, "vitaminB12Ug": 0, "ironMg": 8.1235, "calciumMg": None, "proteinG": 18.5,
        })
        self.assertEqual(values["vitaminB12Ug"]["provider"], "healthkit")
        self.assertEqual(values["vitaminB12Ug"]["sequence"], 1)
        self.assertEqual(values["calciumMg"]["sequence"], 2)
        self.assertEqual(self.request("GET", "/api/log", 200, headers=owner)[0], manual)

    def test_expanded_nutrient_readings_are_paired_sparse_and_source_preferred(self):
        owner = self.owner()
        android = self.app.health.register_device("health-connect")
        apple_values = {"potassiumMg": 451.625, "magnesiumMg": 100.12345, "zincMg": 0}
        android_values = {"potassiumMg": 360.25, "vitaminCMg": 31.5}
        journal_before = self.request("GET", "/api/log", 200, headers=owner)[0]
        self.request("PUT", "/api/log", 400, headers={**owner, "Origin": ORIGIN},
                     data={"revision": journal_before["revision"], "records": {DAY: {"health": apple_values}}})
        for field, invalid in (("potassiumMg", 100_001), ("magnesiumMg", -1), ("zincMg", True), ("vitaminCMg", "1")):
            with self.subTest(field=field):
                self.upload(self.apple, 1, {"health": {field: invalid}}, status=400)

        key = str(uuid4())
        receipt, _ = self.upload(self.apple, 1, {"health": apple_values}, key=key)
        self.upload(android, 1, {"health": android_values})
        self.upload(self.apple, 2, {"health": {"proteinG": 25}})
        self.assertEqual(self.upload(self.apple, 1, {"health": apple_values}, key=key)[0], receipt)

        path = f"{TODAY_DATA}&preferProvider=healthkit"
        sources = self.request("GET", path, 200, headers=owner)[0]["days"][DAY]
        expected = {"potassiumMg": (451.625, "healthkit"), "magnesiumMg": (100.1235, "healthkit"),
                    "zincMg": (0, "healthkit"), "vitaminCMg": (31.5, "health-connect"), "proteinG": (25, "healthkit")}
        self.assertEqual({field: (entry["value"], entry["provider"]) for field, entry in sources.items()}, expected)
        self.upload(self.apple, 3, {"health": {"potassiumMg": None}})
        corrected = self.request("GET", path, 200, headers=owner)[0]["days"][DAY]
        self.assertEqual(corrected["potassiumMg"]["value"], 360.25)
        self.assertEqual(corrected["zincMg"]["sequence"], 1)
        self.assertEqual(self.request("GET", "/api/log", 200, headers=owner)[0], journal_before)

    def test_android_body_measurements_keep_units_sources_and_newer_values(self):
        android = self.app.health.register_device("health-connect")
        owner = self.owner()
        manual, _ = self.request("PUT", "/api/log", 200, headers={**owner, "Origin": ORIGIN},
                                 data={"revision": 0, "records": {DAY: {"weight": 76, "waist": 83.5}}})
        readings = {"bodyFatPct": 18.625, "leanMassKg": 56.75, "bodyTempC": 36.625, "cardioFitness": 42.375}
        batch = {"health": readings}
        original_key = str(uuid4())
        receipt, _ = self.upload(android, 1, batch, key=original_key)
        self.upload(self.apple, 1, {"health": {
            "bodyFatPct": 20.25, "leanMassKg": 55.8, "bodyTempC": 36.75, "cardioFitness": 41.5,
        }})

        android_path = TODAY_DATA + "&device=" + android.device_id
        apple_path = TODAY_DATA + "&device=" + self.apple.device_id
        direct, _ = self.request("GET", android_path, 200, headers=owner)
        original = direct["days"][DAY]
        self.assertEqual(original, {
            key: {"value": value, "deviceId": android.device_id, "provider": "health-connect", "sequence": 1,
                  "revision": 1, "updatedAt": receipt["lastSync"]}
            for key, value in readings.items()
        })
        apple, _ = self.request("GET", apple_path, 200, headers=owner)
        preferred_apple, _ = self.request("GET", TODAY_DATA + "&preferProvider=healthkit", 200, headers=owner)
        self.assertEqual(preferred_apple["days"][DAY], apple["days"][DAY])

        next_day = "2024-01-04"
        days = {DAY: {"health": {"bodyFatPct": 0}}, next_day: {"steps": 4100}}
        update, _ = self.request("POST", UPLOAD, 200, token=android.token, key=str(uuid4()),
                                 data={"sequence": 2, "timezone": "UTC", "days": days})
        range_path = f"/api/health-data?start={DAY}&end={next_day}&device={android.device_id}"
        updated, _ = self.request("GET", range_path, 200, headers=owner)
        self.assertEqual(updated["days"][DAY], {**original, "bodyFatPct": {
            **original["bodyFatPct"], "value": 0, "sequence": 2,
            "revision": updated["revision"], "updatedAt": update["lastSync"],
        }})
        self.assertEqual(set(updated["days"][next_day]), {"steps"})
        preferred_android, _ = self.request("GET", TODAY_DATA + "&preferDevice=" + android.device_id,
                                            200, headers=owner)
        self.assertEqual(preferred_android["days"][DAY], updated["days"][DAY])
        self.assertEqual(self.upload(android, 1, batch, key=original_key)[0], receipt)
        conflict, _ = self.upload(android, 1, batch, status=409)
        self.assertEqual(conflict["expectedSequence"], 3)
        self.assertEqual(self.request("GET", range_path, 200, headers=owner)[0], updated)
        self.assertEqual(self.request("GET", apple_path, 200, headers=owner)[0]["days"][DAY], apple["days"][DAY])
        self.assertEqual(self.request("GET", "/api/log", 200, headers=owner)[0], manual)

    def test_android_vital_metrics_keep_wire_units_and_reporting_date(self):
        zone = "America/Los_Angeles"
        app = PortableApp({**self.settings, "FITNESSLOG_TIMEZONE": zone})
        # It is already January 4 in UTC, but still January 3 in the reporting timezone.
        app.health.clock = lambda: datetime(2024, 1, 4, 0, 30, tzinfo=UTC)
        server = self.run_wsgi(app)
        android = app.health.register_device("health-connect")
        owner = self.owner(server)
        path = TODAY_DATA + "&device=" + android.device_id
        payload = {"sequence": 1, "timezone": zone, "days": {DAY: {"health": ANDROID_VITAL_READINGS}}}
        for invalid in (
            {**payload, "timezone": "UTC"},
            {**payload, "days": {"2024-01-04": payload["days"][DAY]}},
        ):
            self.request("POST", UPLOAD, 400, token=android.token, key=str(uuid4()), data=invalid, server=server)

        first, _ = self.request("POST", UPLOAD, 200, token=android.token, key=str(uuid4()), data=payload, server=server)
        read, _ = self.request("GET", path, 200, headers=owner, server=server)
        self.assertEqual(read["timezone"], zone)
        self.assertEqual(set(read["days"]), {DAY})
        initial = read["days"][DAY]
        self.assertEqual(initial, {
            field: {"value": value, "deviceId": android.device_id, "provider": "health-connect", "sequence": 1,
                    "revision": read["revision"], "updatedAt": first["lastSync"]}
            for field, value in ANDROID_VITAL_READINGS.items()
        })

        second, _ = self.request("POST", UPLOAD, 200, token=android.token, key=str(uuid4()), server=server, data={
            "sequence": 2, "timezone": zone, "days": {DAY: {"health": {"respiratoryRate": 16.25}}},
        })
        saved, _ = self.request("GET", path, 200, headers=owner, server=server)
        self.assertEqual(saved["days"][DAY], {**initial, "respiratoryRate": {
            **initial["respiratoryRate"], "value": 16.25, "sequence": 2,
            "revision": saved["revision"], "updatedAt": second["lastSync"],
        }})

    def test_apple_complete_pressure_can_refresh_legacy_readings_and_survive_sparse_retry(self):
        owner = self.owner()
        original_log, _ = self.request("GET", "/api/log", 200, headers=owner)
        path = TODAY_DATA + "&device=" + self.apple.device_id
        self.upload(self.apple, 1, {"health": {"systolicMmHg": 125}})
        self.upload(self.apple, 2, {"health": {"diastolicMmHg": 71.25}})
        earlier, _ = self.request("GET", path, 200, headers=owner)
        self.assertEqual(earlier["days"][DAY]["systolicMmHg"]["sequence"], 1)
        self.assertEqual(earlier["days"][DAY]["diastolicMmHg"]["sequence"], 2)

        measured = {"systolicMmHg": 119.5, "diastolicMmHg": 75.375}
        key = str(uuid4())
        confirmed, _ = self.upload(self.apple, 3, {"health": measured}, key=key)
        self.upload(self.apple, 4, {"steps": 3012})
        replay, _ = self.upload(self.apple, 3, {"health": measured}, key=key)
        self.assertEqual(replay, confirmed)
        saved, _ = self.request("GET", path, 200, headers=owner)
        readings = saved["days"][DAY]
        for field, value in measured.items():
            self.assertEqual(
                (readings[field]["value"], readings[field]["sequence"], readings[field]["updatedAt"]),
                (value, 3, confirmed["lastSync"]),
            )
        self.assertEqual(readings["systolicMmHg"]["revision"], readings["diastolicMmHg"]["revision"])
        self.assertEqual(readings["steps"]["sequence"], 4)
        self.assertEqual(self.request("GET", "/api/log", 200, headers=owner)[0], original_log)

    def test_android_vital_metrics_refuse_out_of_range_values_without_partial_write(self):
        android = self.app.health.register_device("health-connect")
        owner = self.owner()
        ceilings = {"bloodOxygenPct": 100, "respiratoryRate": 1_000, "systolicMmHg": 1_000, "diastolicMmHg": 1_000}
        for field, ceiling in ceilings.items():
            for value in (-0.01, ceiling + 0.01):
                with self.subTest(field=field, value=value):
                    readings = {**ANDROID_VITAL_READINGS, field: value}
                    self.upload(android, 1, {"health": readings}, status=400)
        empty, _ = self.request("GET", TODAY_DATA, 200, headers=owner)
        self.assertEqual((empty["revision"], empty["days"]), (0, {}))
        readings = {**ANDROID_VITAL_READINGS, "systolicMmHg": 225.5, "diastolicMmHg": 186.25}
        self.assertEqual(self.upload(android, 1, {"health": readings})[0]["sequence"], 1)
        saved, _ = self.request("GET", TODAY_DATA, 200, headers=owner)
        self.assertEqual({field: metric["value"] for field, metric in saved["days"][DAY].items()}, readings)

    def test_android_daily_metrics_corrections_leave_alternate_device_available(self):
        android = self.app.health.register_device("health-connect")
        alternate = self.app.health.register_device("health-connect")
        owner = self.owner()
        self.upload(android, 1, {"steps": 2351, "health": ANDROID_DAILY_METRICS})
        alternate_metrics = {
            "heartRateBpm": 69, "restingHeartRateBpm": 51, "flightsClimbed": 0, "distanceKm": 4.021,
        }
        self.upload(alternate, 1, {"health": alternate_metrics})
        preferred_path = TODAY_DATA + "&preferDevice=" + android.device_id
        preferred, _ = self.request("GET", preferred_path, 200, headers=owner)
        for field in ANDROID_DAILY_METRICS:
            self.assertEqual(preferred["days"][DAY][field]["deviceId"], android.device_id)

        # The versioned API allows explicit corrections. The current Android reader omits unavailable metrics.
        correction, _ = self.upload(android, 2, {"health": dict.fromkeys(ANDROID_DAILY_METRICS)})
        scoped, _ = self.request("GET", TODAY_DATA + "&device=" + android.device_id, 200, headers=owner)
        secondary, _ = self.request("GET", TODAY_DATA + "&device=" + alternate.device_id, 200, headers=owner)
        fallback, _ = self.request("GET", preferred_path, 200, headers=owner)
        self.assertEqual({field: metric["value"] for field, metric in secondary["days"][DAY].items()},
                         alternate_metrics)
        self.assertEqual(fallback["days"][DAY], {"steps": preferred["days"][DAY]["steps"], **secondary["days"][DAY]})
        tombstones = {
            field: {"value": None, "deviceId": android.device_id, "provider": "health-connect",
                    "sequence": 2, "revision": scoped["revision"], "updatedAt": correction["lastSync"]}
            for field in ANDROID_DAILY_METRICS
        }
        self.assertEqual(scoped["days"][DAY], {"steps": preferred["days"][DAY]["steps"], **tombstones})

    def test_android_generic_distance_rejects_invalid_values_without_advancing_sequence(self):
        android = self.app.health.register_device("health-connect")
        owner = self.owner()
        for value in (True, "4.2", -0.01, 20_000.01):
            with self.subTest(value=value):
                self.upload(android, 1, {"health": {"distanceKm": value}}, status=400)
        empty, _ = self.request("GET", TODAY_DATA, 200, headers=owner)
        self.assertEqual((empty["revision"], empty["days"]), (0, {}))

        self.upload(android, 1, {"health": {"distanceKm": 20_000}})
        self.upload(android, 2, {"health": {"distanceKm": 0}})
        saved, _ = self.request("GET", TODAY_DATA, 200, headers=owner)
        self.assertEqual(saved["revision"], 2)
        self.assertEqual(saved["days"][DAY]["distanceKm"]["value"], 0)
        self.assertNotIn("walkRunKm", saved["days"][DAY])

    def test_query_validation_and_existing_legacy_upload(self):
        owner = self.owner()
        for path in (
            "/api/health-data", f"/api/health-data?start={DAY}",
            "/api/health-data?start=2024-01-03&end=2025-01-03",
            "/api/health-data?start=2024-01-02&end=2024-01-01",
            "/api/health-data?start=20240101&end=2024-01-03",
            TODAY_DATA + "&device=not-a-device", TODAY_DATA + "&unknown=1",
        ):
            with self.subTest(path=path):
                self.request("GET", path, 400, headers=owner)
        self.request("GET", TODAY_DATA, 403, headers={**owner, "Origin": "https://elsewhere.example.test"})

        payload = self.batch(1, {"steps": 4095})
        self.request("POST", UPLOAD, 400, token=self.apple.token, data=payload)
        self.request("POST", UPLOAD, 400, token=self.apple.token, key=str(uuid4()), data={**payload, "timezone": "Asia/Tokyo"})
        self.request("POST", "/api/health-sync", 200, token=LEGACY_TOKEN, data={"days": {DAY: {"steps": 200}}})
        legacy, _ = self.request("GET", "/api/log", 200, headers=owner)
        self.assertEqual(legacy["records"][DAY]["steps"], 200)
        separate, _ = self.request("GET", TODAY_DATA, 200, headers=owner)
        self.assertEqual(separate["days"], {})
        self.upload(self.apple, 1, payload["days"][DAY])


if __name__ == "__main__":
    unittest.main()
