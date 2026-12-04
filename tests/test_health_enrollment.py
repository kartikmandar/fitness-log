"""Verify short-lived native pairing with synthetic credentials and records."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from http.client import HTTPConnection
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, Thread
import unittest
from urllib.parse import urlencode
from uuid import uuid4
from wsgiref.simple_server import WSGIRequestHandler, make_server
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from health_store import ENROLLMENT_CODE_PATTERN, ENROLLMENT_ERROR, TOKEN_PATTERN, HealthAuthError, HealthStore
from manage import backup, restore
from portable import PortableApp
from shared_server import LogStore


HOST = "fitness-pairing.example.test"
ORIGIN = f"https://{HOST}"
PASSWORD = "synthetic-pairing-test-owner-password"
DEVICES = "/api/health-devices"
ENROLL = "/api/v1/health/enroll"
UPLOAD = "/api/v1/health/batches"
ZONE = "Europe/Rome"
MOMENT = datetime(2026, 2, 26, 12, 0, tzinfo=UTC)
DAY = "2026-02-26"
RANGE = f"/api/health-data?start={DAY}&end={DAY}"


class EnrollmentStoreTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.journal = LogStore(directory / "synthetic.sqlite3")
        self.now = MOMENT
        self.health = HealthStore(self.journal.connect, ZoneInfo(ZONE), clock=lambda: self.now)

    def test_expiry_and_provider_replacement_keep_only_digests(self):
        original = self.health.issue_enrollment("healthkit")
        android = self.health.issue_enrollment("health-connect")
        replacement = self.health.issue_enrollment("healthkit")
        self.assertRegex(replacement.code, ENROLLMENT_CODE_PATTERN)
        self.assertNotEqual(original.code, replacement.code)
        self.assertNotIn(replacement.code, repr(replacement))
        expires = datetime.fromisoformat(replacement.expires_at)
        self.assertEqual(expires, self.now + timedelta(minutes=10))
        with closing(self.journal.connect()) as connection:
            rows = dict(connection.execute("SELECT provider, code_digest FROM health_device_enrollments"))
        self.assertEqual(rows, {
            entry.provider: sha256(entry.code.encode("ascii")).digest() for entry in (replacement, android)
        })
        restart = HealthStore(self.journal.connect, ZoneInfo(ZONE), clock=lambda: self.now)
        with self.assertRaisesRegex(HealthAuthError, "invalid, expired or already used"):
            restart.redeem_enrollment("healthkit", original.code)
        with self.assertRaises(HealthAuthError):
            restart.redeem_enrollment("health-connect", replacement.code)
        self.now = expires - timedelta(milliseconds=1)
        credential = restart.redeem_enrollment("healthkit", replacement.code)
        self.assertEqual(TOKEN_PATTERN.fullmatch(credential.token)[1], credential.device_id)
        self.assertNotIn(credential.token, repr(credential))
        with self.assertRaises(HealthAuthError):
            restart.redeem_enrollment("healthkit", replacement.code)
        self.now = expires
        with self.assertRaises(HealthAuthError):
            restart.redeem_enrollment("health-connect", android.code)
        fresh = restart.issue_enrollment("healthkit")
        with closing(self.journal.connect()) as connection:
            pending = connection.execute("SELECT provider FROM health_device_enrollments").fetchall()
        self.assertEqual(pending, [(fresh.provider,)])

    def test_concurrent_redemption_creates_exactly_one_device(self):
        enrollment = self.health.issue_enrollment("healthkit")
        ready = Barrier(2, timeout=5)

        def claim():
            ready.wait()
            try:
                return self.health.redeem_enrollment("healthkit", enrollment.code)
            except HealthAuthError:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            attempts = [pool.submit(claim) for _ in range(2)]
            completed = [value for result in attempts if (value := result.result(timeout=10)) is not None]
        self.assertEqual(len(completed), 1)
        self.assertEqual([device["deviceId"] for device in self.health.list_devices()], [completed[0].device_id])
        self.health.require_ingest_bearer(completed[0].token)
        with closing(self.journal.connect()) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM health_device_enrollments").fetchone()[0], 0)

    def test_storage_failure_leaves_the_invitation_available_for_retry(self):
        enrollment = self.health.issue_enrollment("healthkit")
        with closing(self.journal.connect()) as connection, connection:
            connection.execute("""
                CREATE TRIGGER reject_test_device BEFORE INSERT ON health_devices
                BEGIN SELECT RAISE(ABORT, 'fixture write failure'); END
            """)
        with self.assertRaises(sqlite3.IntegrityError):
            self.health.redeem_enrollment("healthkit", enrollment.code)
        self.assertEqual(self.health.list_devices(), [])
        with closing(self.journal.connect()) as connection, connection:
            connection.execute("DROP TRIGGER reject_test_device")
        device = self.health.redeem_enrollment("healthkit", enrollment.code)
        self.health.require_ingest_bearer(device.token)

    def test_backup_omits_pending_codes_and_restore_keeps_history_and_receipts(self):
        device = self.health.register_device("healthkit")
        daily = {"sequence": 1, "timezone": ZONE, "days": {DAY: {"steps": 7500}}}
        key = str(uuid4())
        receipt = self.health.ingest(device.token, key, daily)
        android = self.health.register_device("health-connect")
        self.health.ingest(android.token, str(uuid4()), {**daily, "days": {DAY: {"health": {"hrvRmssdMs": 44.25}}}})
        self.assertTrue(self.health.revoke_device(android.device_id))
        devices = {row["deviceId"]: row for row in self.health.list_devices()}
        measurements = self.health.read_daily(self.now.date(), self.now.date())
        with closing(self.journal.connect()) as connection:
            receipts = connection.execute("SELECT * FROM health_ingest_receipts ORDER BY device_id, sequence").fetchall()
        pending = self.health.issue_enrollment("health-connect")
        archive = self.journal.path.with_name("snapshot.sqlite3")
        backup(self.journal.path, archive)
        with closing(sqlite3.connect(archive)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM health_device_enrollments").fetchone(), (0,))
        self.health.redeem_enrollment("health-connect", pending.code)

        destination = archive.with_name("restored.sqlite3")
        with archive.open("rb") as source:
            restore(destination, source)
        restarted = HealthStore(LogStore(destination).connect, ZoneInfo(ZONE), clock=lambda: self.now)
        with self.assertRaises(HealthAuthError):
            restarted.redeem_enrollment("health-connect", pending.code)
        registered = {row["deviceId"]: row for row in restarted.list_devices()}
        self.assertEqual(registered.keys(), devices.keys())
        self.assertIsNotNone(registered[device.device_id]["revokedAt"])
        self.assertEqual(registered[device.device_id]["lastSync"], receipt["lastSync"])
        self.assertEqual(registered[android.device_id], devices[android.device_id])
        self.assertEqual(restarted.read_daily(self.now.date(), self.now.date()), measurements)
        with closing(LogStore(destination).connect()) as connection:
            self.assertEqual(connection.execute("SELECT * FROM health_ingest_receipts ORDER BY device_id, sequence").fetchall(),
                             receipts)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM health_devices WHERE token_digest IS NOT NULL").fetchone(),
                             (0,))

    def test_managed_restore_clears_session_rows_and_retires_agent_metadata(self):
        directory = self.journal.path.parent
        password = directory / "owner-password"
        password.touch(mode=0o600)
        password.write_text(PASSWORD, encoding="ascii")
        app = PortableApp({"FITNESSLOG_DB": str(self.journal.path), "FITNESSLOG_PASSWORD_FILE": str(password)})
        now = int(datetime.now(UTC).timestamp())
        earlier = now - 60
        with closing(app.store.connect()) as connection, connection:
            connection.execute("INSERT INTO web_sessions VALUES (?, ?)", (b"s" * 32, now + 3600))
            connection.executemany("INSERT INTO agent_tokens VALUES (?, ?, ?, ?, ?, ?, ?)", (
                ("active", b"a" * 32, "Training helper", '["workouts:write"]', earlier, now + 3600, None),
                ("inactive", b"b" * 32, "Earlier helper", '["catalog:read"]', earlier, now + 3600, earlier),
            ))
        archive = directory / "snapshot.sqlite3"
        backup(self.journal.path, archive)
        restored = directory / "recovered.sqlite3"
        with archive.open("rb") as source:
            restore(restored, source)

        query = "SELECT id, label, scopes, issued_at, expires_at, revoked_at FROM agent_tokens ORDER BY id"
        with closing(app.store.connect()) as source, closing(sqlite3.connect(restored)) as recovery:
            expected = source.execute(query).fetchall()
            actual = recovery.execute(query).fetchall()
            self.assertEqual(source.execute("SELECT COUNT(*) FROM web_sessions").fetchone(), (1,))
            self.assertEqual(recovery.execute("SELECT COUNT(*) FROM web_sessions").fetchone(), (0,))
        self.assertIsNone(expected[0][-1])
        self.assertEqual(actual[0][:-1], expected[0][:-1])
        self.assertGreaterEqual(actual[0][-1], now)
        self.assertEqual(actual[1], expected[1])

    def test_restore_discards_pending_codes_in_raw_copies_and_reads_older_snapshots(self):
        pending = self.health.issue_enrollment("health-connect")
        raw_path = self.journal.path.with_name("raw.sqlite3")
        with closing(self.journal.connect()) as original, closing(sqlite3.connect(raw_path)) as raw:
            original.backup(raw)
        device = self.health.redeem_enrollment("health-connect", pending.code)
        destination = raw_path.with_name("restored.sqlite3")
        with raw_path.open("rb") as source:
            restore(destination, source)
        resumed = HealthStore(LogStore(destination).connect, ZoneInfo(ZONE), clock=lambda: self.now)
        with self.assertRaises(HealthAuthError):
            resumed.redeem_enrollment("health-connect", pending.code)
        self.assertEqual(resumed.list_devices(), [])

        with closing(self.journal.connect()) as connection, connection:
            connection.execute("DROP TABLE health_device_enrollments")
        old_path = raw_path.with_name("old-snapshot.sqlite3")
        backup(self.journal.path, old_path)
        old_destination = old_path.with_name("old-restored.sqlite3")
        with old_path.open("rb") as source:
            restore(old_destination, source)
        migrated = HealthStore(LogStore(old_destination).connect, ZoneInfo(ZONE), clock=lambda: self.now)
        recovered, = migrated.list_devices()
        self.assertEqual(recovered["deviceId"], device.device_id)
        self.assertIsNotNone(recovered["revokedAt"])
        code = migrated.issue_enrollment("healthkit")
        migrated.redeem_enrollment("healthkit", code.code)
        self.assertEqual(len(migrated.list_devices()), 2)

    def test_failed_restore_does_not_install_a_database_or_change_live_codes(self):
        pending = self.health.issue_enrollment("health-connect")
        destination = self.journal.path.with_name("invalid.sqlite3")
        with self.assertRaises(sqlite3.DatabaseError):
            restore(destination, BytesIO(b"malformed database snapshot"))
        self.assertFalse(destination.exists())
        self.health.redeem_enrollment("health-connect", pending.code)


class SilentHandler(WSGIRequestHandler):
    def log_message(self, _format, *_args):
        pass


class EnrollmentHTTPTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        password = directory / "synthetic-owner-login"
        password.write_text(PASSWORD, encoding="ascii")
        self.settings = {
            "FITNESSLOG_DB": str(directory / "synthetic.sqlite3"),
            "FITNESSLOG_PASSWORD_FILE": str(password),
            "FITNESSLOG_ORIGIN": ORIGIN,
            "FITNESSLOG_TIMEZONE": ZONE,
        }
        self.app = PortableApp(self.settings)
        self.app.health.clock = lambda: MOMENT
        self.server = self.run_wsgi(self.app)

    def run_wsgi(self, app):
        server = self.enterContext(make_server("127.0.0.1", 0, app, handler_class=SilentHandler))
        runner = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        runner.start()
        self.addCleanup(runner.join, timeout=2)
        self.addCleanup(server.shutdown)
        return server

    def request(self, method, path, status, *, data=None, headers=None, token=None, server=None):
        server = self.server if server is None else server
        fields = {"Host": HOST, **(headers or {})}
        if token is not None:
            fields["Authorization"] = f"Bearer {token}"
        if isinstance(data, dict):
            fields["Content-Type"] = "application/json"
            data = json.dumps(data).encode()
        with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=4)) as connection:
            connection.request(method, path, body=data, headers=fields)
            response = connection.getresponse()
            body = response.read()
            self.assertEqual(response.status, status, body)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            return (json.loads(body) if body else None), response.headers

    def owner(self, *, host=HOST, origin=ORIGIN, server=None):
        _, headers = self.request(
            "POST", "/login", 303, data=urlencode({"password": PASSWORD}).encode(), server=server,
            headers={"Host": host, "Origin": origin, "Content-Type": "application/x-www-form-urlencoded"},
        )
        return {"Cookie": headers["Set-Cookie"].split(";", 1)[0], "Host": host, "Origin": origin}

    def issue(self, owner, provider="healthkit"):
        result, _ = self.request("POST", DEVICES, 201, data={"provider": provider}, headers=owner)
        self.assertEqual(set(result), {"provider", "code", "expiresAt"})
        self.assertEqual(result["provider"], provider)
        self.assertRegex(result["code"], ENROLLMENT_CODE_PATTERN)
        return result["code"]

    def test_owner_to_native_exchange_upload_and_idempotent_revocation(self):
        # A device initially registered through the CLI keeps its upload identity.
        original = self.app.health.register_device("health-connect")
        owner = self.owner()
        code = self.issue(owner)
        self.assertEqual(self.request("GET", DEVICES, 200, headers=owner)[0], {
            "enabled": True,
            "devices": [{
                "provider": "health-connect", "deviceId": original.device_id, "registeredAt": "2026-02-26T12:00:00.000Z",
                "lastSync": None, "revokedAt": None, "hasReadings": False,
            }],
        })
        device, _ = self.request("POST", ENROLL, 201, token=code, data={"provider": "healthkit"})
        token, device_id = device["token"], device["deviceId"]
        self.assertEqual(TOKEN_PATTERN.fullmatch(token)[1], device_id)
        self.assertEqual(set(device), {"provider", "deviceId", "token", "timezone"})
        self.assertEqual((device["provider"], device["timezone"]), ("healthkit", ZONE))
        replay, headers = self.request("POST", ENROLL, 401, token=code, data={"provider": "healthkit"})
        self.assertEqual((replay, headers["WWW-Authenticate"]), ({"error": ENROLLMENT_ERROR}, "Bearer"))
        self.request("GET", DEVICES, 401, token=token)
        self.request("GET", RANGE, 401, token=token)
        self.request("GET", "/api/v1/routines", 401, token=token)
        self.request("POST", ENROLL, 401, token=token, data={"provider": "healthkit"})

        key = {"Idempotency-Key": str(uuid4())}
        batch = {"sequence": 1, "timezone": ZONE, "days": {DAY: {"steps": 7500}}}
        receipt, _ = self.request("POST", UPLOAD, 200, token=token, data=batch, headers=key)
        details = self.request("GET", DEVICES, 200, headers=owner)[0]["devices"]
        synced = next(row for row in details if row["deviceId"] == device_id)
        self.assertEqual(synced["lastSync"], receipt["lastSync"])
        self.assertTrue(synced["hasReadings"])
        self.assertEqual(set(synced), {"deviceId", "provider", "lastSync", "registeredAt", "revokedAt", "hasReadings"})

        revoke = f"{DEVICES}/{device_id}/revoke"
        for _ in range(2):
            self.assertEqual(self.request("POST", revoke, 200, headers=owner)[0], {"revoked": True})
        details = self.request("GET", DEVICES, 200, headers=owner)[0]["devices"]
        self.assertEqual(next(row for row in details if row["deviceId"] == device_id),
                         {**synced, "revokedAt": "2026-02-26T12:00:00.000Z"})
        self.request("POST", UPLOAD, 401, token=token, data=batch, headers=key)
        historical = self.request("GET", RANGE, 200, headers=owner)[0]["days"][DAY]["steps"]
        self.assertEqual((historical["deviceId"], historical["value"]), (device_id, 7500))

    def test_browser_origin_host_content_and_credential_boundaries(self):
        owner = self.owner()
        code = self.issue(owner)
        provider = {"provider": "healthkit"}
        self.request("GET", DEVICES, 401, token=code)
        self.request("POST", DEVICES, 401, token=code, data=provider)
        self.request("POST", DEVICES, 403, headers={"Cookie": owner["Cookie"]}, data=provider)
        self.request("POST", DEVICES, 403, headers={**owner, "Origin": "https://foreign.example.test"}, data=provider)
        self.request("POST", DEVICES, 403, headers={**owner, "Sec-Fetch-Site": "cross-site"}, data=provider)
        self.request("POST", DEVICES, 400, headers=owner, data={"provider": "healthkit", "timezone": ZONE})
        self.request("POST", DEVICES, 400, headers=owner, data={"provider": "legacy"})
        self.request("GET", DEVICES + "?token=0", 400, headers=owner)
        self.request("POST", DEVICES + "/" + "A" * 22 + "/revoke", 404, headers=owner)
        self.request("POST", ENROLL, 401, headers={"Cookie": owner["Cookie"]}, data=provider)
        self.request("POST", ENROLL, 403, token=code, headers=owner, data=provider)
        self.request("POST", ENROLL, 403, token=code, headers={"Sec-Fetch-Site": "same-origin"}, data=provider)
        self.request("POST", ENROLL, 403, token=code, headers={"Host": "foreign.example.test"}, data=provider)
        self.request("POST", ENROLL + "?provider=healthkit", 400, token=code, data=provider)
        self.request("POST", ENROLL, 400, token=code, headers={"Content-Type": "application/json"},
                     data=b'{"provider":"healthkit","provider":"healthkit"}')
        self.request("POST", ENROLL, 413, token=code, data={"provider": "healthkit", "oversize": "x" * 300})
        for candidate, requested in (("p1_" + "Z" * 32, "healthkit"), (code, "health-connect")):
            denied, _ = self.request("POST", ENROLL, 401, token=candidate, data={"provider": requested})
            self.assertEqual(denied, {"error": ENROLLMENT_ERROR})
        self.request("POST", UPLOAD, 401, token=code, data={})
        device, _ = self.request("POST", ENROLL, 201, token=code, data=provider)
        revoke = f"{DEVICES}/{device['deviceId']}/revoke"
        self.request("POST", revoke, 400, headers=owner, data={})
        self.request("POST", revoke, 403, headers={"Cookie": owner["Cookie"]})
        self.request("POST", revoke, 401, token=device["token"])
        self.assertIsNone(self.request("GET", DEVICES, 200, headers=owner)[0]["devices"][0]["revokedAt"])

    def test_loopback_owner_can_list_devices_but_cannot_issue_or_redeem_enrollment(self):
        code = self.issue(self.owner())
        loopback_app = PortableApp({**self.settings, "FITNESSLOG_ORIGIN": ""})
        loopback_app.health.clock = lambda: MOMENT
        loopback = self.run_wsgi(loopback_app)
        owner = self.owner(host="localhost", origin="http://localhost", server=loopback)
        self.assertEqual(self.request("GET", DEVICES, 200, headers=owner, server=loopback)[0],
                         {"enabled": False, "devices": []})
        self.request("POST", DEVICES, 403, headers=owner, server=loopback, data={"provider": "healthkit"})
        self.request("POST", ENROLL, 403, token=code, headers={"Host": "localhost"}, server=loopback,
                     data={"provider": "healthkit"})
        self.request("POST", ENROLL, 201, token=code, data={"provider": "healthkit"})


if __name__ == "__main__":
    unittest.main()
