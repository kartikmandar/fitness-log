"""Exercise the disposable native health QA server over trusted loopback HTTPS."""

from contextlib import closing, contextmanager
from datetime import UTC, date, datetime, timedelta
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import plistlib
from select import select
import shutil
import sqlite3
import ssl
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from urllib.parse import urlencode, urlsplit
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo


RUNNER = Path(__file__).resolve().parents[1] / "tools" / "ios-healthkit-fixture.py"
ENROLL = "/api/v1/health/enroll"
UPLOAD = "/api/v1/health/batches"


@unittest.skipUnless(shutil.which("openssl"), "OpenSSL is needed to generate a loopback test certificate.")
class IOSHealthKitFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = Path(cls.enterClassContext(TemporaryDirectory()))
        config = directory / "certificate.cnf"
        config.write_text(
            "[req]\nprompt=no\ndistinguished_name=name\nx509_extensions=ext\n"
            "[name]\nCN=Fitness Log loopback test\n"
            "[ext]\nsubjectAltName=IP:127.0.0.1\n", encoding="ascii",
        )
        cls.cert, cls.key = directory / "cert.pem", directory / "key.pem"
        subprocess.run([
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-config", str(config),
            "-out", str(cls.cert), "-keyout", str(cls.key),
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=15)
        cls.client_context = ssl.create_default_context(cafile=str(cls.cert))

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.connection_file = self.directory / "connection.json"

    def command(self, *args):
        return [sys.executable, str(RUNNER), "--cert", str(self.cert), "--key", str(self.key),
                "--connection-file", str(self.connection_file), *args]

    def request(self, origin, method, path, status, *, data=None, headers=None, token=None):
        endpoint = urlsplit(origin)
        fields = dict(headers or {})
        if token:
            fields["Authorization"] = f"Bearer {token}"
        if isinstance(data, dict):
            fields["Content-Type"] = "application/json"
            data = json.dumps(data).encode("utf-8")
        with closing(HTTPSConnection(endpoint.hostname, endpoint.port, context=self.client_context, timeout=5)) as client:
            client.request(method, path, body=data, headers=fields)
            response = client.getresponse()
            body = response.read()
            self.assertEqual(response.status, status)
            content_type = response.headers.get("Content-Type") or ""
            result = json.loads(body) if body and content_type.startswith("application/json") else None
            return result, response.headers

    def wait_for_connection(self, process):
        deadline = monotonic() + 10
        while monotonic() < deadline and process.poll() is None:
            if self.connection_file.exists():
                return json.loads(self.connection_file.read_text(encoding="utf-8"))
            sleep(0.02)
        self.fail("The fixture did not publish its private connection information.")

    def terminal_line(self, process):
        self.assertTrue(select([process.stdout], [], [], 5)[0], "The fixture did not respond at its terminal.")
        return process.stdout.readline().decode("utf-8").strip()

    @contextmanager
    def live_verification(self, *args, verification=("--expect-steps", "4321")):
        process = subprocess.Popen(
            self.command(*verification, *args), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, bufsize=0, env={**os.environ, "TMPDIR": str(self.directory)},
        )
        try:
            connection = self.wait_for_connection(process)
            self.assertTrue(self.terminal_line(process).startswith("Press Return"))
            self.assertEqual(stat.S_IMODE(self.connection_file.stat().st_mode), 0o600)
            yield process, connection
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                stdout, stderr = process.communicate(timeout=12)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                raise
            self.assertEqual(process.returncode, 0)
            self.assertEqual((stdout, stderr), (b"", b""))
            self.assertFalse(self.connection_file.exists())
            self.assertFalse(list(self.directory.glob("fitness-log-ios-healthkit-*")))

    def check_verification(self, process, expected):
        process.stdin.write(b"\n")
        self.assertEqual(self.terminal_line(process), expected)

    def pair(self, connection):
        pairing = connection["pairing"]
        return self.request(connection["origin"], "POST", ENROLL, 201,
                            token=pairing["code"], data={"provider": pairing["provider"]})[0]

    def upload(self, connection, device, days, *, sequence=1, key=None):
        return self.request(connection["origin"], "POST", UPLOAD, 200, token=device["token"],
                            data={"sequence": sequence, "timezone": device["timezone"], "days": days},
                            headers={"Idempotency-Key": key or str(uuid4())})[0]

    def owner_headers(self, connection):
        origin = connection["origin"]
        _, login = self.request(origin, "POST", "/login", 303,
                                data=urlencode({"password": connection["ownerPassword"]}).encode(),
                                headers={"Origin": origin, "Content-Type": "application/x-www-form-urlencoded"})
        return {"Cookie": login["Set-Cookie"].split(";", 1)[0], "Origin": origin}

    def test_tls_pairing_and_steps_keep_a_separate_manual_weight(self):
        unrelated_db = self.directory / "unrelated.sqlite3"
        unrelated_db.write_bytes(b"outside the fixture")
        unrelated_password = self.directory / "unrelated-password"
        unrelated_password.write_bytes(b"outside the fixture")
        env = {**os.environ, "TMPDIR": str(self.directory), "FITNESSLOG_DB": str(unrelated_db),
               "FITNESSLOG_PASSWORD_FILE": str(unrelated_password), "FITNESSLOG_ORIGIN": "http://wrong.example.invalid"}
        process = subprocess.Popen(self.command(), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            connection = self.wait_for_connection(process)
            origin = connection["origin"]
            day = connection["reportingDate"]
            password = connection["ownerPassword"]
            code = connection["pairing"]["code"]
            self.assertEqual(urlsplit(origin).hostname, "127.0.0.1")
            self.assertEqual(connection["loginUrl"], f"{origin}/login")
            self.assertEqual(connection["pairing"]["provider"], "healthkit")
            self.assertEqual(connection["reportingTimezone"], "UTC")
            self.assertEqual(stat.S_IMODE(self.connection_file.stat().st_mode), 0o600)
            [fixture] = list(self.directory.glob("fitness-log-ios-healthkit-*"))
            database = fixture / "fitness.sqlite3"
            self.assertEqual(stat.S_IMODE(fixture.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(database.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE((fixture / "owner-password").stat().st_mode), 0o600)
            self.assertEqual(self.request(origin, "GET", "/healthz", 200)[0], {"status": "ok"})
            with closing(HTTPSConnection("127.0.0.1", urlsplit(origin).port, timeout=5)) as untrusted:
                with self.assertRaises(ssl.SSLCertVerificationError):
                    untrusted.connect()
            self.request(origin, "GET", "/api/log", 401)
            _, login = self.request(origin, "POST", "/login", 303, data=urlencode({"password": password}).encode(),
                                    headers={"Origin": origin, "Content-Type": "application/x-www-form-urlencoded"})
            self.assertIn("; Secure", login["Set-Cookie"])
            owner = {"Cookie": login["Set-Cookie"].split(";", 1)[0]}
            before, _ = self.request(origin, "GET", "/api/log", 200, headers=owner)
            self.assertEqual(set(before["records"]), {day})
            self.assertEqual(before["records"][day]["weight"], connection["manualWeightKg"])

            self.request(origin, "POST", ENROLL, 401, token=code, data={"provider": "health-connect"})
            device, _ = self.request(origin, "POST", ENROLL, 201, token=code, data={"provider": "healthkit"})
            self.assertEqual((device["provider"], device["timezone"]), ("healthkit", connection["reportingTimezone"]))
            self.request(origin, "POST", ENROLL, 401, token=code, data={"provider": "healthkit"})
            path = f"/api/health-data?start={day}&end={day}"
            self.request(origin, "GET", path, 401, token=device["token"])
            self.assertEqual(self.request(origin, "GET", path, 200, headers=owner)[0]["days"], {})

            totals = {"sequence": 1, "timezone": device["timezone"], "days": {day: {"steps": 4_321}}}
            key = {"Idempotency-Key": str(uuid4())}
            receipt, _ = self.request(origin, "POST", UPLOAD, 200, token=device["token"], data=totals, headers=key)
            self.assertEqual(self.request(origin, "POST", UPLOAD, 200, token=device["token"], data=totals, headers=key)[0], receipt)
            observed, _ = self.request(origin, "GET", path, 200, headers=owner)
            self.assertEqual(observed["days"][day], {"steps": {
                "value": 4_321, "provider": "healthkit", "deviceId": device["deviceId"],
                "sequence": 1, "revision": observed["revision"], "updatedAt": receipt["lastSync"],
            }})
            self.assertEqual(self.request(origin, "GET", "/api/log", 200, headers=owner)[0], before)
            with closing(sqlite3.connect(database)) as store:
                self.assertEqual(store.execute("SELECT metric, value FROM health_daily_snapshots").fetchall(), [("steps", 4321)])
                self.assertEqual(store.execute("SELECT count(*) FROM health_ingest_receipts").fetchone(), (1,))
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                stdout, stderr = process.communicate(timeout=12)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                raise

        self.assertEqual(process.returncode, 0)
        self.assertEqual((stdout, stderr), (b"", b""))
        self.assertFalse(self.connection_file.exists())
        self.assertFalse(fixture.exists())
        self.assertEqual(unrelated_db.read_bytes(), b"outside the fixture")
        self.assertEqual(unrelated_password.read_bytes(), b"outside the fixture")

    def test_pending_correction_runner_supplies_the_fresh_test_host_fixture_and_checks_the_witness(self):
        helper = RUNNER.parents[1] / "clients/ios/Tests/Simulator/pending_correction.py"
        xctestrun = self.directory / "FitnessLogHealth.xctestrun"
        xctestrun.write_bytes(plistlib.dumps({"TestConfigurations": [{"TestTargets": [
            {"BlueprintName": "FitnessLogHealthUITests", "EnvironmentVariables": {"EXISTING": "preserved"}},
            {"BlueprintName": "UnrelatedTests", "EnvironmentVariables": {"UNRELATED": "preserved"}},
        ]}]}))
        xctestrun.chmod(0o600)
        checkpoint = self.directory / "checkpoint.json"
        seed = self.directory / "seed.json"
        staged, retained = (self.directory / name for name in ("staged", "retained"))
        staged.mkdir()
        retained.mkdir()
        pending = {"sequence": 2, "idempotencyKey": str(uuid4()), "body": "fixture body"}
        (staged / "outbox.json").write_text(json.dumps({"pending": pending}))
        (retained / "outbox.json").write_text(json.dumps({"pending": {**pending, "body": "changed"}}))

        def run(action, *paths):
            return subprocess.run([sys.executable, str(helper), action, "--connection", str(self.connection_file),
                                   "--ca", str(self.cert), "--checkpoint", str(checkpoint), *map(str, paths)],
                                  capture_output=True, text=True, timeout=12)

        with self.live_verification() as (_, connection):
            prepared = run("prepare", "--xctestrun", xctestrun, "--outbox-seed", seed)
            self.assertEqual(prepared.returncode, 0, prepared.stderr)
            self.assertEqual([stat.S_IMODE(path.stat().st_mode) for path in (xctestrun, checkpoint, seed)], [0o600] * 3)
            targets = plistlib.loads(xctestrun.read_bytes())["TestConfigurations"][0]["TestTargets"]
            environment = targets[0]["EnvironmentVariables"]
            fixture = json.loads(environment["FITNESSLOG_CORRECTION_TEST_FIXTURE"])
            self.assertEqual(environment["EXISTING"], "preserved")
            self.assertEqual(targets[1]["EnvironmentVariables"], {"UNRELATED": "preserved"})
            self.assertEqual(fixture["origin"], connection["origin"])
            self.assertNotEqual(fixture["blockedCode"], connection["pairing"]["code"])
            self.assertIn(fixture["existingKey"].split(".", 1)[0][3:], seed.read_text())

            failed = run("verify", "--staged-outbox", staged, "--simulator-outbox", retained)
            self.assertEqual(failed.returncode, 1)
            self.assertIn("changed the approved correction", failed.stderr)
            (retained / "outbox.json").write_text(json.dumps({"pending": pending, "unrelatedCursor": 1}))
            verified = run("verify", "--staged-outbox", staged, "--simulator-outbox", retained)
            self.assertEqual(verified.returncode, 0, verified.stderr)
            owner = self.owner_headers(connection)
            devices, _ = self.request(connection["origin"], "GET", "/api/health-devices", 200, headers=owner)
            self.assertEqual(len(devices["devices"]), 2)
            self.assertEqual(sum(device["lastSync"] is None for device in devices["devices"]), 1)

    def test_terminal_check_distinguishes_idempotent_replay_and_second_receipt(self):
        with self.live_verification() as (process, connection):
            day = connection["reportingDate"]
            self.assertEqual(connection["verification"]["steps"], 4321)
            self.assertEqual(connection["verification"]["reportingDate"], day)
            self.check_verification(process, "FAIL: Expected one active Apple Health device.")
            device = self.pair(connection)
            self.check_verification(process, "FAIL: Expected exactly one accepted health receipt.")
            days = {day: {"steps": 4_321}}
            key = str(uuid4())
            receipt = self.upload(connection, device, days, key=key)
            passed = "PASS: Exact Steps from one Apple Health sequence-1 receipt, no other health records, manual weight intact."
            self.check_verification(process, passed)
            self.assertEqual(self.upload(connection, device, days, key=key), receipt)
            self.check_verification(process, passed)
            self.assertEqual(self.upload(connection, device, days, sequence=2)["sequence"], 2)
            self.check_verification(process, "FAIL: Expected exactly one accepted health receipt.")

    def test_health_connect_enrollment_and_verification(self):
        day = "2024-01-02"
        with self.live_verification("--provider", "health-connect", "--expect-date", day) as (process, connection):
            origin = connection["origin"]
            pairing = connection["pairing"]
            self.assertEqual(pairing["provider"], "health-connect")
            self.request(origin, "POST", ENROLL, 401, token=pairing["code"], data={"provider": "healthkit"})
            device = self.pair(connection)
            self.assertEqual(device["provider"], "health-connect")
            days = {day: {"steps": 4_321}}
            key = str(uuid4())
            receipt = self.upload(connection, device, days, key=key)
            self.assertEqual(self.upload(connection, device, days, key=key), receipt)
            self.check_verification(
                process, "PASS: Exact Steps from one Health Connect sequence-1 receipt, no other health records, manual weight intact.",
            )
            observed, _ = self.request(origin, "GET", f"/api/health-data?start={day}&end={day}", 200,
                                       headers=self.owner_headers(connection))
            self.assertEqual(observed["days"], {day: {"steps": {
                "value": 4_321, "provider": "health-connect", "deviceId": device["deviceId"],
                "sequence": 1, "revision": observed["revision"], "updatedAt": receipt["lastSync"],
            }}})

    def test_health_connect_verification_rejects_correct_steps_from_healthkit(self):
        with self.live_verification("--provider", "health-connect") as (process, connection):
            origin = connection["origin"]
            enrollment, _ = self.request(origin, "POST", "/api/health-devices", 201,
                                         data={"provider": "healthkit"}, headers=self.owner_headers(connection))
            device, _ = self.request(origin, "POST", ENROLL, 201, token=enrollment["code"], data={"provider": "healthkit"})
            self.upload(connection, device, {connection["reportingDate"]: {"steps": 4_321}})
            self.check_verification(process, "FAIL: Expected one active Health Connect device.")

    def test_terminal_check_rejects_wrong_count_date_and_other_health_metrics(self):
        expected_day = "2024-01-02"
        for days, result in (
            ({expected_day: {"steps": 4320}}, "FAIL: Stored Steps differ from the expected count."),
            ({"2024-01-01": {"steps": 4321}}, "FAIL: Stored Steps are outside the expected reporting date or timezone."),
            ({expected_day: {"steps": 4321, "sleepMinutes": 10}},
             "FAIL: Expected exactly one Steps record and no other health records."),
            ({expected_day: {"steps": 4321}, "2024-01-01": {"steps": 1}},
             "FAIL: The receipt does not describe the first Apple Health upload of one reporting day."),
        ):
            with self.subTest(days=days), self.live_verification("--expect-date", expected_day) as (process, connection):
                self.assertEqual(connection["verification"]["reportingDate"], expected_day)
                self.upload(connection, self.pair(connection), days)
                self.check_verification(process, result)

    def test_sleep_fixture_proves_initial_opt_in_and_opt_out_receipts(self):
        with self.live_verification("--timezone", "Europe/Rome",
                                    verification=("--expect-sleep-stages",)) as (process, connection):
            verification = connection["verification"]
            self.assertEqual(verification["kind"], "sleep-stages")
            first, second, third = verification["batches"]
            (older,) = first
            recent = connection["reportingDate"]
            self.assertEqual((date.fromisoformat(recent) - date.fromisoformat(older)).days, 120)
            self.assertEqual(first, {older: {"sleepMinutes": 390}})
            stages = {"sleepLightMinutes": 220, "sleepDeepMinutes": 60, "sleepRemMinutes": 60, "sleepAwakeMinutes": 20}
            self.assertEqual(second, {older: {"sleepMinutes": 390, "health": stages}})
            self.assertEqual(third, {recent: {"sleepMinutes": 135}})
            samples = verification["samples"]
            self.assertEqual(len(samples), 12)
            self.assertEqual({sample["writer"] for sample in samples if sample["seedBeforeSequence"] == 1}, {"A", "B"})
            self.assertEqual({sample["writer"] for sample in samples if sample["seedBeforeSequence"] == 3}, {"A"})
            self.assertTrue(all(datetime.fromisoformat(sample["start"]) < datetime.fromisoformat(sample["end"])
                                for sample in samples))
            files = verification["writerFiles"]
            self.assertEqual({(item["writer"], item["seedBeforeSequence"]) for item in files},
                             {("A", 1), ("B", 1), ("A", 3)})
            self.assertEqual(len(files), 3)
            run_ids = set()
            for item in files:
                path = Path(item["path"])
                self.assertEqual(path.parent.parent, self.directory)
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                manifest = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(set(manifest), {"version", "fixtureRunId", "writer", "seedBeforeSequence", "samples"})
                self.assertEqual(manifest["version"], 1)
                run_ids.add(UUID(manifest["fixtureRunId"]))
                writer, sequence = item["writer"], item["seedBeforeSequence"]
                self.assertEqual((manifest["writer"], manifest["seedBeforeSequence"]), (writer, sequence))
                self.assertEqual(manifest["samples"], [{key: sample[key] for key in ("category", "start", "end")}
                                 for sample in samples if (sample["writer"], sample["seedBeforeSequence"]) == (writer, sequence)])
            self.assertEqual(len(run_ids), 1)
            self.check_verification(process, "FAIL: Expected one active Apple Health device.")
            device = self.pair(connection)
            self.check_verification(process, "FAIL: Expected one to three consecutive Apple Health sleep receipts.")
            origin = connection["origin"]
            owner = self.owner_headers(connection)
            journal, _ = self.request(origin, "GET", "/api/log", 200, headers=owner)
            for sequence, batch, proof in (
                (1, first, "duration-only historical sleep"),
                (2, second, "opt-in historical sleep stages"),
                (3, third, "new duration-only sleep with the historical stages retained"),
            ):
                key = str(uuid4())
                original = self.upload(connection, device, batch, sequence=sequence, key=key)
                self.assertEqual((original["sequence"], original["daysUpdated"]), (sequence, 1))
                self.assertEqual(self.upload(connection, device, batch, sequence=sequence, key=key), original)
                self.check_verification(
                    process, f"PASS: Verified Apple Health sequence {sequence}, {proof}, and the original manual journal.",
                )
            for day, expected, sequences in (
                (older, {"sleepMinutes": 390, **stages}, {2}),
                (recent, {"sleepMinutes": 135}, {3}),
            ):
                observed = self.request(origin, "GET", f"/api/health-data?start={day}&end={day}", 200, headers=owner)[0]
                self.assertEqual({metric: record["value"] for metric, record in observed["days"][day].items()}, expected)
                self.assertEqual({record["sequence"] for record in observed["days"][day].values()}, sequences)
            self.assertEqual(self.request(origin, "GET", "/api/log", 200, headers=owner)[0], journal)

    def test_sleep_fixture_detects_superseded_unexpected_stage_and_late_extra_date(self):
        for altered_sequence in (1, 3):
            with self.subTest(altered_sequence=altered_sequence), self.live_verification(
                verification=("--expect-sleep-stages",),
            ) as (process, connection):
                first, second, third = connection["verification"]["batches"]
                device = self.pair(connection)
                # Stage values submitted before opt-in could be overwritten by the
                # second batch, and re-sending a prior duration may change no value.
                planned = (second, second, third) if altered_sequence == 1 else (first, second, {**third, **first})
                for sequence, batch in enumerate(planned, 1):
                    self.upload(connection, device, batch, sequence=sequence)
                self.check_verification(
                    process, f"FAIL: Apple Health sleep receipt {altered_sequence} differs from the planned upload.",
                )

    def test_weight_fixture_replays_exact_replacement_and_device_only_removal(self):
        zone = "Europe/Rome"
        today = datetime.now(ZoneInfo(zone)).date()
        transitions = []
        for year in (today.year - 1, today.year):
            # Rome changes its offset on the final Sunday of March and October.
            for month in (3, 10):
                final_day = date(year, month, 31)
                transitions.append(final_day - timedelta(days=(final_day.weekday() + 1) % 7))
        transition = max(candidate for candidate in transitions if candidate < today)
        day = transition.isoformat()
        utc_baseline, utc_replacement = ("06", "16") if transition.month == 3 else ("07", "17")
        with self.live_verification("--timezone", zone, "--expect-date", day,
                                    verification=("--expect-weight-corrections",)) as (process, connection):
            self.assertEqual((connection["reportingDate"], connection["reportingTimezone"], connection["manualWeightKg"]),
                             (day, zone, 72.3))
            verification = connection["verification"]
            self.assertEqual((verification["kind"], verification["reportingDate"]), ("weight-corrections", day))
            self.assertEqual(verification["batches"], [{day: {"health": {"weightKg": value}}} for value in (72.6, 71.9, None)])
            baseline = {"identifier": "baseline", "date": f"{day}T{utc_baseline}:00:00Z", "kilograms": 72.6}
            replacement = {"identifier": "replacement", "date": f"{day}T{utc_replacement}:00:00Z", "kilograms": 71.9}
            run_ids = set()
            files = verification["writerFiles"]
            self.assertEqual(len(files), 3)
            for sequence, item in enumerate(files, 1):
                path = Path(item["path"])
                self.assertEqual(path.parent.parent, self.directory)
                self.assertEqual(path.name, f"weight-writer-before-{sequence}.json")
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                value = json.loads(path.read_text(encoding="utf-8"))
                run_id = value["fixtureRunId"]
                self.assertEqual(run_id, str(UUID(run_id)))
                run_ids.add(run_id)
                action = "remove" if sequence == 3 else "write"
                self.assertEqual(item, {"seedBeforeSequence": sequence, "action": action, "path": str(path)})
                self.assertEqual(value, {"version": 1, "fixtureRunId": run_id, "seedBeforeSequence": sequence,
                                         "reportingTimeZone": zone, "action": action,
                                         "samples": ([baseline], [replacement], [baseline, replacement])[sequence - 1]})
            self.assertEqual(len(run_ids), 1)

            self.check_verification(process, "FAIL: Expected the original control source and one active Apple Health device.")
            device = self.pair(connection)
            self.check_verification(process, "FAIL: Expected one to three consecutive Apple Health weight receipts after the control receipt.")
            origin = connection["origin"]
            owner = self.owner_headers(connection)
            path = f"/api/health-data?start={day}&end={day}"
            control = verification["otherSource"]
            self.assertEqual((control["provider"], control["weightKg"]), ("health-connect", 73.4))
            control_path = path + "&device=" + control["deviceId"]
            target_path = path + "&device=" + device["deviceId"]
            control_before = self.request(origin, "GET", control_path, 200, headers=owner)[0]["days"]
            control_weight = control_before[day]["weightKg"]
            self.assertEqual((control_weight["value"], control_weight["sequence"], control_weight["revision"]), (73.4, 1, 1))
            self.assertEqual(self.request(origin, "GET", target_path, 200, headers=owner)[0]["days"], {})
            journal = self.request(origin, "GET", "/api/log", 200, headers=owner)[0]
            self.assertEqual({key: record["weight"] for key, record in journal["records"].items()}, {day: 72.3})

            submitted = []
            for sequence, (batch, value, proof) in enumerate(zip(verification["batches"], (72.6, 71.9, None), (
                "baseline weight", "later weight replacement", "device-only weight removal",
            ), strict=True), 1):
                key = str(uuid4())
                receipt = self.upload(connection, device, batch, sequence=sequence, key=key)
                self.assertEqual(set(receipt), {"sequence", "daysUpdated", "lastSync"})
                self.assertEqual((receipt["sequence"], receipt["daysUpdated"]), (sequence, 1))
                submitted.append((key, batch, receipt))
                expected = f"PASS: Verified Apple Health sequence {sequence}, {proof}, and the original manual and control weights."
                self.check_verification(process, expected)
                self.assertEqual(self.upload(connection, device, batch, sequence=sequence, key=key), receipt)
                self.check_verification(process, expected)
                target = self.request(origin, "GET", target_path, 200, headers=owner)[0]["days"]
                self.assertEqual(target[day], {"weightKg": {"value": value, "deviceId": device["deviceId"],
                    "provider": "healthkit", "sequence": sequence, "revision": sequence + 1, "updatedAt": receipt["lastSync"]}})
                self.assertEqual(self.request(origin, "GET", control_path, 200, headers=owner)[0]["days"], control_before)
                self.assertEqual(self.request(origin, "GET", "/api/log", 200, headers=owner)[0], journal)
            for sequence, (key, batch, receipt) in enumerate(submitted[:2], 1):
                self.assertEqual(self.upload(connection, device, batch, sequence=sequence, key=key), receipt)
            preferred = self.request(origin, "GET", path + "&preferDevice=" + device["deviceId"], 200, headers=owner)[0]
            self.assertEqual(preferred["days"], control_before)
            self.check_verification(
                process, "PASS: Verified Apple Health sequence 3, device-only weight removal, and the original manual and control weights.",
            )

    def test_weight_fixture_detects_premature_replacement_extra_metric_and_missing_removal(self):
        for altered_sequence in (1, 2, 3):
            with self.subTest(altered_sequence=altered_sequence), self.live_verification(
                verification=("--expect-weight-corrections",),
            ) as (process, connection):
                day = connection["reportingDate"]
                verification = connection["verification"]
                device = self.pair(connection)
                baseline, replacement, removal = verification["batches"]
                malformed = {
                    1: (replacement, replacement, removal),
                    2: (baseline, {day: {**replacement[day], "steps": 100}}, removal),
                    3: (baseline, replacement, {day: {"health": {"weightKg": 71.9}}}),
                }
                for sequence, batch in enumerate(malformed[altered_sequence], 1):
                    self.upload(connection, device, batch, sequence=sequence)
                self.check_verification(
                    process, f"FAIL: Apple Health weight receipt {altered_sequence} differs from the planned upload.",
                )

    def test_weight_fixture_detects_snapshot_changes_and_excess_uploads(self):
        with self.live_verification(verification=("--expect-weight-corrections",)) as (process, connection):
            plan = connection["verification"]
            device = self.pair(connection)
            for sequence, batch in enumerate(plan["batches"], 1):
                self.upload(connection, device, batch, sequence=sequence)
            [fixture] = list(self.directory.glob("fitness-log-ios-healthkit-*"))
            with closing(sqlite3.connect(fixture / "fitness.sqlite3")) as store, store:
                store.execute("UPDATE health_daily_snapshots SET value = 75 WHERE device_id = ?",
                              (plan["otherSource"]["deviceId"],))
            self.check_verification(process, "FAIL: Stored weight values or their receipt provenance differ from the expected snapshot.")
            self.upload(connection, device, plan["batches"][2], sequence=4)
            self.check_verification(process, "FAIL: Expected one to three consecutive Apple Health weight receipts after the control receipt.")

    def test_weight_fixture_accepts_a_common_iana_alias_at_its_date_limit(self):
        zone = "US/Pacific"
        oldest = (datetime.now(ZoneInfo(zone)).date() - timedelta(days=366)).isoformat()
        with self.live_verification("--timezone", zone, "--expect-date", oldest,
                                    verification=("--expect-weight-corrections",)) as (_process, connection):
            self.assertEqual((connection["reportingTimezone"], connection["reportingDate"]), (zone, oldest))
            for entry in connection["verification"]["writerFiles"]:
                manifest = json.loads(Path(entry["path"]).read_text(encoding="utf-8"))
                self.assertEqual(manifest["reportingTimeZone"], zone)
                for sample in manifest["samples"]:
                    self.assertEqual(datetime.fromisoformat(sample["date"]).astimezone(ZoneInfo(zone)).date().isoformat(), oldest)

    def background_control(self, process, command, expected):
        process.stdin.write(command.encode("ascii") + b"\n")
        line = self.terminal_line(process)
        self.assertIn(expected, line)
        return line

    def background_upload(self, connection, device, quantity, sequence, *, key=None, status=200, compact=False):
        body = {"sequence": sequence, "timezone": device["timezone"],
                "days": {connection["reportingDate"]: {"health": {"weightKg": quantity}}}}
        wire = json.dumps(body, separators=(",", ":")).encode("utf-8") if compact else body
        return self.request(connection["origin"], "POST", UPLOAD, status, token=device["token"], data=wire,
                            headers={"Content-Type": "application/json", "Idempotency-Key": key or str(uuid4())})[0]

    def begin_background_quiet(self, process, connection, *, background_key=None):
        device = self.pair(connection)
        self.background_upload(connection, device, 70, 1)
        self.background_control(process, "background", "WAIT: background")
        self.background_upload(connection, device, 70.5, 2, key=background_key)
        self.background_control(process, "opt-out", "opt-out: material reports 2/4, receipts 2")
        return device

    def test_background_fixture_separates_automatic_opt_out_manual_and_exact_protected_recovery(self):
        with self.live_verification("--timezone", "Europe/Rome", verification=(
            "--expect-background-lifecycle", "--minimum-quiet-seconds", "2",
        )) as (process, connection):
            plan = connection["verification"]
            manifests = [Path(row["path"]) for row in plan["writerFiles"]]
            self.assertTrue(all(stat.S_IMODE(path.stat().st_mode) == 0o600 for path in manifests))
            files = [json.loads(path.read_text(encoding="utf-8")) for path in manifests]
            self.assertEqual({row["scenario"] for row in files}, {"automatic-lifecycle"})
            self.assertEqual(len({UUID(row["fixtureRunId"]) for row in files}), 1)
            self.assertEqual(files[-1]["action"], "remove")
            self.assertEqual(files[-1]["samples"], [sample for row in files[:4] for sample in row["samples"]])
            self.assertEqual([sample["identifier"] for sample in files[-1]["samples"]],
                             ["baseline", "background", "manual", "recovery"])
            device = self.pair(connection)
            self.background_control(process, "manual", "WAIT: Verify the preceding checkpoint")
            key = str(uuid4())
            baseline = self.background_upload(connection, device, 70, 1, key=key)
            replay = self.background_upload(connection, device, 70, 1, key=key)
            self.assertEqual(replay, baseline)
            duplicate = self.background_upload(connection, device, 70, 2)
            self.assertEqual(duplicate["daysUpdated"], 0)
            self.background_control(process, "background", "background: material reports 1/4, receipts 2")
            self.background_upload(connection, device, 70.5, 3)
            self.background_control(process, "opt-out", "0 batch attempts")
            self.background_control(process, "manual", "WAIT: opt-out")
            sleep(2.02)
            quiet = self.background_control(process, "manual", "opt-out quiet verified")
            self.assertIn("with 0 batch attempts", quiet)
            self.background_upload(connection, device, 71, 4)
            self.background_control(process, "queue-recovery", "queue-recovery: material reports 3/4, receipts 4")
            self.background_control(process, "protected", "has not yet been refused before commit")
            recovery_key = str(uuid4())
            self.background_upload(connection, device, 71.5, 5, key=recovery_key, status=503)
            self.background_control(process, "", "receipts 4, exact recovery request refused before commit")
            self.background_control(process, "protected", "protected: material reports 3/4, receipts 4, quiet")
            self.background_control(process, "recover", "WAIT: protected")
            sleep(2.02)
            quiet = self.background_control(process, "recover", "protected quiet verified")
            self.assertIn("with 0 batch attempts", quiet)
            recovered = self.background_upload(connection, device, 71.5, 5, key=recovery_key)
            self.assertEqual(self.background_upload(connection, device, 71.5, 5, key=recovery_key), recovered)
            self.assertEqual(self.background_upload(connection, device, 71.5, 6)["daysUpdated"], 0)
            self.background_control(process, "", "PASS: recover: material reports 4/4, receipts 6, manual journal intact.")
            owner = self.owner_headers(connection)
            journal, _ = self.request(connection["origin"], "GET", "/api/log", 200, headers=owner)
            self.assertEqual(journal["records"][connection["reportingDate"]]["weight"], 72.3)

    def test_background_quiet_window_logs_even_a_refused_replay(self):
        with self.live_verification(verification=("--expect-background-lifecycle",)) as (process, connection):
            key = str(uuid4())
            device = self.begin_background_quiet(process, connection, background_key=key)
            self.background_upload(connection, device, 70.5, 2, key=key, status=503)
            endpoint = urlsplit(connection["origin"])
            context = ssl.create_default_context(cafile=str(self.cert))
            # Avoid TLS 1.3 post-handshake tickets waking select before an HTTP response.
            context.maximum_version = ssl.TLSVersion.TLSv1_2
            body = b'{"invalid": true}'
            with closing(HTTPSConnection(endpoint.hostname, endpoint.port, context=context, timeout=5)) as client:
                client.putrequest("POST", UPLOAD)
                client.putheader("Content-Type", "application/json")
                client.putheader("Content-Length", str(len(body)))
                client.endheaders()
                deadline = monotonic() + 3
                while monotonic() < deadline:
                    line = self.background_control(process, "", "Unexpected batch attempt during the opt-out quiet window.")
                    if line.endswith("Total batch attempts 4."):
                        break
                else:
                    self.fail("The fixture did not count the request while its body was withheld.")
                self.assertFalse(select([client.sock], [], [], 0.1)[0], "The fixture replied before consuming the body.")
                client.send(body)
                response = client.getresponse()
                self.assertEqual(response.status, 503)
                self.assertEqual(json.loads(response.read()), {
                    "error": "The disposable background fixture withheld this batch.",
                })
            self.background_control(process, "manual", "Unexpected batch attempt during the opt-out quiet window.")
            [fixture] = list(self.directory.glob("fitness-log-ios-healthkit-*"))
            with closing(sqlite3.connect(fixture / "fitness.sqlite3")) as store:
                self.assertEqual(store.execute("SELECT count(*) FROM health_ingest_receipts").fetchone(), (2,))

    def test_background_quiet_does_not_read_oversized_or_ambiguous_request_bodies(self):
        with self.live_verification(verification=("--expect-background-lifecycle",)) as (process, connection):
            self.begin_background_quiet(process, connection)
            endpoint = urlsplit(connection["origin"])
            for fields in (
                {"Content-Length": "9999999999"},
                {"Content-Length": "20", "Transfer-Encoding": "chunked"},
            ):
                with closing(HTTPSConnection(endpoint.hostname, endpoint.port, context=self.client_context, timeout=3)) as client:
                    client.putrequest("POST", UPLOAD)
                    for header, value in fields.items():
                        client.putheader(header, value)
                    client.endheaders()
                    response = client.getresponse()
                    self.assertEqual(response.status, 503)
                    response.read()
            self.background_control(process, "", "Total batch attempts 4.")

    def test_background_recovery_detects_locked_attempt_or_changed_original_request(self):
        for quiet_attempt in (True, False):
            with self.subTest(quiet_attempt=quiet_attempt), self.live_verification(verification=(
                "--expect-background-lifecycle", "--minimum-quiet-seconds", "1",
            )) as (process, connection):
                device = self.begin_background_quiet(process, connection)
                sleep(1.02)
                self.background_control(process, "manual", "opt-out quiet verified")
                self.background_upload(connection, device, 71, 3)
                self.background_control(process, "queue-recovery", "WAIT: queue-recovery")
                key = str(uuid4())
                self.background_upload(connection, device, 71.5, 4, key=key, status=503)
                self.background_control(process, "protected", "WAIT: protected")
                if quiet_attempt:
                    self.background_upload(connection, device, 71.5, 4, key=key, status=503)
                    self.background_control(process, "recover", "Unexpected batch attempt during the protected quiet window.")
                else:
                    sleep(1.02)
                    self.background_control(process, "recover", "protected quiet verified")
                    self.background_upload(connection, device, 71.5, 4, key=key, status=409, compact=True)
                    self.background_control(process, "", "did not match the checkpoint, sequence, or original recovery")
                [fixture] = list(self.directory.glob("fitness-log-ios-healthkit-*"))
                with closing(sqlite3.connect(fixture / "fitness.sqlite3")) as store:
                    self.assertEqual(store.execute("SELECT count(*) FROM health_ingest_receipts").fetchone(), (3,))

    def test_terminal_check_detects_changes_to_the_manual_sentinel(self):
        day = "2024-01-02"
        with self.live_verification("--expect-date", day, "--timezone", "Europe/Rome") as (process, connection):
            origin = connection["origin"]
            device = self.pair(connection)
            self.assertEqual(device["timezone"], "Europe/Rome")
            self.upload(connection, device, {day: {"steps": 4_321}})
            self.check_verification(
                process, "PASS: Exact Steps from one Apple Health sequence-1 receipt, no other health records, manual weight intact.",
            )
            owner = self.owner_headers(connection)
            journal, _ = self.request(origin, "GET", "/api/log", 200, headers=owner)
            journal["records"][connection["reportingDate"]]["weight"] += 1
            self.request(origin, "PUT", "/api/log", 200, headers=owner, data=journal)
            self.check_verification(process, "FAIL: The seeded manual journal changed.")

    def test_verification_bounds_are_checked_before_serving(self):
        for args in (
            ("--expect-steps", "0"), ("--expect-steps", "200001"), ("--expect-date", "2024-01-02"),
            ("--provider", "android"),
            ("--expect-steps", "4321", "--expect-date", "20240102"),
            ("--expect-steps", "4321", "--expect-date", "2024-02-30"),
            ("--expect-steps", "4321", "--expect-date", "1900-12-31"),
            ("--expect-steps", "4321", "--expect-date", "2999-01-01"),
            ("--expect-sleep-stages", "--provider", "health-connect"),
            ("--expect-sleep-stages", "--expect-date", "2024-01-02"),
            ("--expect-sleep-stages", "--expect-steps", "4321"),
            ("--expect-weight-corrections", "--provider", "health-connect"),
            ("--expect-weight-corrections", "--expect-date", datetime.now(UTC).date().isoformat()),
            ("--expect-weight-corrections", "--expect-date", (datetime.now(UTC).date() - timedelta(days=367)).isoformat()),
            ("--expect-weight-corrections", "--expect-sleep-stages"),
            ("--expect-background-lifecycle", "--provider", "health-connect"),
            ("--expect-background-lifecycle", "--minimum-quiet-seconds", "0"),
            ("--expect-steps", "4321", "--minimum-quiet-seconds", "1"),
        ):
            with self.subTest(args=args):
                result = subprocess.run(self.command(*args), capture_output=True, timeout=10)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.connection_file.exists())

    def test_existing_connection_file_is_never_replaced(self):
        self.connection_file.write_bytes(b"keep existing content")
        result = subprocess.run(self.command(), capture_output=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"connection file already exists", result.stderr)
        self.assertEqual(self.connection_file.read_bytes(), b"keep existing content")

    def test_unapproved_or_public_listeners_are_rejected_before_binding(self):
        for args, expected in (
            (("--bind", "192.168.10.1"), b"requires --allow-private-bind"),
            (("--bind", "192.168.10.1", "--allow-private-bind"), b"Use --origin"),
            (("--bind", "0.0.0.0", "--allow-private-bind"), b"wildcard listeners are disabled"),
            (("--origin", "https://192.168.10.1:8443"), b"must match the bind address"),
        ):
            with self.subTest(args=args):
                result = subprocess.run(self.command(*args), capture_output=True, timeout=10)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected, result.stderr)
                self.assertFalse(self.connection_file.exists())


if __name__ == "__main__":
    unittest.main()
