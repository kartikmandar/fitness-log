#!/usr/bin/env python3
"""Run a disposable HTTPS Fitness Log origin for iOS HealthKit or Android Health Connect QA.

Supply a certificate chain and key trusted by the test client for the exact
origin. The runner does not install certificates or connect to a device.
"""

import argparse
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from http import HTTPStatus
from io import BytesIO, StringIO
from ipaddress import IPv4Address, ip_address, ip_network
import json
import os
from pathlib import Path
import re
import secrets
from select import select
import signal
from socketserver import ThreadingMixIn
import sqlite3
import ssl
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from health_store import IDEMPOTENCY_PATTERN, prepare_batch
from portable import HEALTH_BATCH_PATH, PortableApp, RequestError, canonical_origin, json_response, request_json
from shared_server import DATE_PATTERN, EARLIEST_HEALTH_DATE, HEALTH_SYNC_PATH, MAX_HEALTH_BODY, OPTIONAL_INTEGER_LIMITS


FIXTURE_PREFIX = "fitness-log-ios-healthkit-"
MANUAL_WEIGHT = 72.3
OTHER_WEIGHT = 73.4
PROVIDER_LABELS = {"healthkit": "Apple Health", "health-connect": "Health Connect"}
PRIVATE_NETWORKS = tuple(ip_network(value) for value in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10",
))


class FixtureVerificationError(ValueError):
    """A safe, credential-free reason an observed fixture diverged."""


class QuietHandler(WSGIRequestHandler):
    def log_message(self, _format, *_args):
        pass

    def get_stderr(self):
        return StringIO()


class FixtureHTTPS(ThreadingMixIn, WSGIServer):
    def __init__(self, address, tls):
        self.tls = tls
        self.verify = None
        self.control = None
        self.command_buffer = b""
        super().__init__(address, QuietHandler)
        self.base_environ["HTTPS"] = "on"

    def finish_request(self, request, client_address):
        request.settimeout(8)
        try:
            with self.tls.wrap_socket(request, server_side=True) as secure:
                super().finish_request(secure, client_address)
        except OSError:
            pass

    def handle_error(self, _request, _client_address):
        print("Fixture request failed.", file=sys.stderr)

    def service_actions(self):
        if self.verify is None and self.control is None:
            return
        descriptor = sys.stdin.fileno()
        if not select([descriptor], [], [], 0)[0]:
            return
        commands = os.read(descriptor, 4096)
        if not commands:
            self.verify = None
            self.control = None
        elif self.control is not None:
            lines = (self.command_buffer + commands).split(b"\n")
            self.command_buffer = lines.pop()
            if len(self.command_buffer) > 4096:
                self.command_buffer = b""
                print("FAIL: Fixture command was too long.", flush=True)
            for line in lines:
                self.report(lambda: self.control(line.strip()))
        elif b"\n" in commands:
            self.report(self.verify)

    @staticmethod
    def report(operation):
        try:
            result = operation()
        except FixtureVerificationError as error:
            result = f"FAIL: {error}"
        except (sqlite3.Error, ValueError):
            result = "FAIL: Could not read the fixture database."
        print(result, flush=True)


def endpoint(bind, allow_private_bind, origin):
    try:
        address = IPv4Address(bind)
    except ValueError:
        raise ValueError("Choose a concrete IPv4 bind address.") from None
    if not address.is_loopback:
        if not allow_private_bind or not any(address in network for network in PRIVATE_NETWORKS):
            raise ValueError("A private IPv4 listener requires --allow-private-bind. Public and wildcard listeners are disabled.")
        if not origin:
            raise ValueError("Use --origin with the exact HTTPS address the test phone will reach.")
    if not origin:
        return str(address), 0, None

    origin = canonical_origin(origin)
    parsed = urlsplit(origin)
    if parsed.scheme != "https":
        raise ValueError("The fixture origin must use HTTPS.")
    try:
        origin_ip = ip_address(parsed.hostname)
    except ValueError:
        if parsed.hostname == "localhost" and not address.is_loopback:
            raise ValueError("A private listener needs a reachable HTTPS origin.") from None
    else:
        if origin_ip != address:
            raise ValueError("A numeric origin host must match the bind address.")
    return str(address), parsed.port or 443, origin


@contextmanager
def private_connection_file(path, data):
    # Publish a complete file atomically and fail if its destination already exists.
    descriptor = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, prefix=".fitness-log-ios-") as temporary:
            os.fchmod(temporary.fileno(), 0o600)
            json.dump(data, temporary, indent=2)
            temporary.write("\n")
            temporary.flush()
            descriptor = os.dup(temporary.fileno())
            os.link(temporary.name, path, follow_symlinks=False)
        yield
    finally:
        if descriptor is not None:
            try:
                identity = os.fstat(descriptor)
                current = path.lstat()
                if (current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino):
                    path.unlink()
            except FileNotFoundError:
                pass
            finally:
                os.close(descriptor)


def verify_manual_journal(connection, seeded):
    journal = connection.execute("SELECT revision, records FROM fitness_log WHERE id = 1").fetchone()
    if (journal is None or journal[0] != seeded["revision"]
            or json.loads(journal[1]) != seeded["records"]):
        raise FixtureVerificationError("The seeded manual journal changed.")


def fixture_device(connection, seeded, provider):
    label = PROVIDER_LABELS[provider]
    verify_manual_journal(connection, seeded)
    devices = connection.execute("""
        SELECT device_id, provider, last_sequence, revoked_at FROM health_devices LIMIT 2
    """).fetchall()
    if len(devices) != 1 or devices[0][1] != provider or devices[0][3] is not None:
        raise FixtureVerificationError(f"Expected one active {label} device.")
    device_id, _, last_sequence, _ = devices[0]
    return device_id, last_sequence


def verify_steps(app, seeded, expected_day, expected_steps, provider):
    # Read a consistent snapshot from the fixture's own database. The owner view
    # aggregates sources and limits the window, so it cannot detect every extra row.
    label = PROVIDER_LABELS[provider]
    with closing(app.store.connect()) as connection:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        device_id, last_sequence = fixture_device(connection, seeded, provider)
        receipts = connection.execute("""
            SELECT device_id, sequence, revision, accepted_at, days_updated FROM health_ingest_receipts LIMIT 2
        """).fetchall()
        if len(receipts) != 1:
            return "FAIL: Expected exactly one accepted health receipt."
        receipt_device, sequence, revision, accepted_at, days_updated = receipts[0]
        if (receipt_device, sequence, revision, days_updated, last_sequence) != (device_id, 1, 1, 1, 1):
            return f"FAIL: The receipt does not describe the first {label} upload of one reporting day."
        samples = connection.execute("""
            SELECT device_id, timezone, reporting_day, metric, value, sequence, revision, updated_at
            FROM health_daily_snapshots LIMIT 2
        """).fetchall()
        if len(samples) != 1 or samples[0][3] != "steps":
            return "FAIL: Expected exactly one Steps record and no other health records."
        sample_device, zone, day, _, steps, sample_sequence, sample_revision, updated_at = samples[0]
        if (zone, day) != (app.zone.key, expected_day):
            return "FAIL: Stored Steps are outside the expected reporting date or timezone."
        if steps != expected_steps:
            return "FAIL: Stored Steps differ from the expected count."
        if (sample_device, sample_sequence, sample_revision, updated_at) != (device_id, 1, revision, accepted_at):
            return "FAIL: Stored Steps do not match the accepted receipt."
    return f"PASS: Exact Steps from one {label} sequence-1 receipt, no other health records, manual weight intact."


def sleep_stage_plan(recent, zone):
    older = recent - timedelta(days=120)
    if older <= EARLIEST_HEALTH_DATE:
        raise ValueError("Sleep verification needs two valid fixture dates 120 days apart.")
    samples = []
    for day, before_sequence, intervals in (
        (older, 1, (
            ("A", "inBed", -130, 255), ("A", "asleepCore", -120, 0), ("A", "asleepDeep", 0, 60),
            ("A", "awake", 60, 80), ("A", "asleepREM", 80, 140), ("A", "asleepCore", 140, 240),
            ("B", "asleepREM", -60, 60), ("B", "asleepUnspecified", 60, 270),
        )),
        (recent, 3, (
            ("A", "asleepCore", -30, 30), ("A", "asleepDeep", 30, 60),
            ("A", "awake", 60, 75), ("A", "asleepREM", 75, 120),
        )),
    ):
        midnight = datetime.combine(day, time(), tzinfo=zone).astimezone(UTC)
        for writer, category, start, end in intervals:
            samples.append({
                "writer": writer, "category": category, "seedBeforeSequence": before_sequence,
                "start": (midnight + timedelta(minutes=start)).isoformat(),
                "end": (midnight + timedelta(minutes=end)).isoformat(),
            })
    stages = {"sleepLightMinutes": 220, "sleepDeepMinutes": 60, "sleepRemMinutes": 60, "sleepAwakeMinutes": 20}
    return {
        "kind": "sleep-stages", "samples": samples,
        "batches": [
            {older.isoformat(): {"sleepMinutes": 390}},
            {older.isoformat(): {"sleepMinutes": 390, "health": stages}},
            {recent.isoformat(): {"sleepMinutes": 135}},
        ],
    }


def write_sleep_writer_files(directory, samples):
    run_id = str(uuid4())
    manifests = {}
    for sample in samples:
        scope = (sample["writer"], sample["seedBeforeSequence"])
        manifests.setdefault(scope, []).append({key: sample[key] for key in ("category", "start", "end")})
    files = []
    for (writer, sequence), rows in manifests.items():
        path = directory / f"sleep-writer-{writer.lower()}-before-{sequence}.json"
        write_fixture_manifest(path, {"version": 1, "fixtureRunId": run_id, "writer": writer,
                                      "seedBeforeSequence": sequence, "samples": rows})
        files.append({"writer": writer, "seedBeforeSequence": sequence, "path": str(path)})
    return files


def write_fixture_manifest(path, contents):
    # This file lives inside the fixture's private TemporaryDirectory.
    with path.open("x", encoding="utf-8") as output:
        os.fchmod(output.fileno(), 0o600)
        json.dump(contents, output, indent=2)
        output.write("\n")


def verify_sleep_stages(app, seeded, batches):
    with closing(app.store.connect()) as connection:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        provider = "healthkit"
        device, last_sequence = fixture_device(connection, seeded, provider)
        found = connection.execute("""
            SELECT device_id, sequence, revision, accepted_at, days_updated, batch_digest
            FROM health_ingest_receipts ORDER BY sequence LIMIT ?
        """, (len(batches) + 1,)).fetchall()
        if not 1 <= last_sequence <= len(batches) or len(found) != last_sequence:
            return "FAIL: Expected one to three consecutive Apple Health sleep receipts."
        snapshots = {}
        zone = app.zone.key
        for index, observed in enumerate(found, 1):
            batch = {"sequence": index, "timezone": zone, "days": batches[index - 1]}
            # The digest also covers metrics that later receipts might have overwritten.
            _, _, days, digest = prepare_batch(batch, provider)
            accepted_at = observed[3]
            if observed != (device, index, index, accepted_at, len(days), digest):
                return f"FAIL: Apple Health sleep receipt {index} differs from the planned upload."
            for day, metrics in days.items():
                for metric, value in metrics.items():
                    snapshots[day, metric] = (device, zone, day, metric, value, index, index, accepted_at)
        stored = connection.execute("""
            SELECT device_id, timezone, reporting_day, metric, value, sequence, revision, updated_at
            FROM health_daily_snapshots LIMIT ?
        """, (len(snapshots) + 1,)).fetchall()
        if set(stored) != set(snapshots.values()):
            return "FAIL: Stored Apple Health sleep values or their receipt provenance differ from the expected snapshot."

    checks = (
        "duration-only historical sleep",
        "opt-in historical sleep stages",
        "new duration-only sleep with the historical stages retained",
    )
    return f"PASS: Verified Apple Health sequence {last_sequence}, {checks[last_sequence - 1]}, and the original manual journal."


def write_weight_correction_plan(directory, day, zone):
    def sample(identifier, hour, kilograms):
        instant = datetime.combine(day, time(hour), tzinfo=zone).astimezone(UTC)
        if instant.astimezone(zone).date() != day:
            raise ValueError("The weight fixture needs a completed reporting day in the configured timezone.")
        return {"identifier": identifier, "date": instant.isoformat(timespec="seconds").replace("+00:00", "Z"),
                "kilograms": kilograms}

    baseline = sample("baseline", 8, 72.6)
    replacement = sample("replacement", 18, 71.9)
    run_id = str(uuid4())
    files = []
    for sequence, action, samples in ((1, "write", [baseline]), (2, "write", [replacement]),
                                      (3, "remove", [baseline, replacement])):
        path = directory / f"weight-writer-before-{sequence}.json"
        write_fixture_manifest(path, {"version": 1, "fixtureRunId": run_id, "seedBeforeSequence": sequence,
                                      "reportingTimeZone": zone.key, "action": action, "samples": samples})
        files.append({"seedBeforeSequence": sequence, "action": action, "path": str(path)})
    return {"kind": "weight-corrections", "reportingDate": day.isoformat(), "writerFiles": files,
            "batches": [{day.isoformat(): {"health": {"weightKg": value}}}
                        for value in (baseline["kilograms"], replacement["kilograms"], None)]}


def seed_other_weight(app, day):
    device = app.health.register_device("health-connect")
    batch = {"sequence": 1, "timezone": app.zone.key, "days": {day: {"health": {"weightKg": OTHER_WEIGHT}}}}
    received = app.health.ingest(device.token, str(uuid4()), batch)
    return device.device_id, received


def verify_weight_corrections(app, seeded, plan, control_receipt):
    provider = "healthkit"
    other_provider = "health-connect"
    day, zone = plan["reportingDate"], app.zone.key
    batches = plan["batches"]
    other_device = plan["otherSource"]["deviceId"]
    with closing(app.store.connect()) as connection:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        verify_manual_journal(connection, seeded)
        devices = connection.execute("""
            SELECT device_id, provider, last_sequence, revoked_at FROM health_devices LIMIT 3
        """).fetchall()
        control = (other_device, other_provider, 1, None)
        target = [row for row in devices if row[0] != other_device]
        if control not in devices or len(target) != 1 or target[0][1] != provider or target[0][3] is not None:
            return "FAIL: Expected the original control source and one active Apple Health device."
        device, _, last_sequence, _ = target[0]
        revision = connection.execute("SELECT revision FROM health_ingest_state WHERE id = 1").fetchone()
        receipts = connection.execute("""
            SELECT device_id, sequence, revision, accepted_at, days_updated, batch_digest
            FROM health_ingest_receipts ORDER BY revision LIMIT ?
        """, (len(batches) + 2,)).fetchall()
        if (not 1 <= last_sequence <= len(batches) or len(receipts) != last_sequence + 1
                or revision != (last_sequence + 1,)):
            return "FAIL: Expected one to three consecutive Apple Health weight receipts after the control receipt."

        control_batch = {"sequence": 1, "timezone": zone, "days": {day: {"health": {"weightKg": OTHER_WEIGHT}}}}
        _, _, _, control_digest = prepare_batch(control_batch, other_provider)
        control_time = control_receipt["lastSync"]
        if receipts[0] != (other_device, 1, 1, control_time, 1, control_digest):
            return "FAIL: The original control weight receipt changed."

        for sequence, observed in enumerate(receipts[1:], 1):
            batch = {"sequence": sequence, "timezone": zone, "days": batches[sequence - 1]}
            _, _, _, digest = prepare_batch(batch, provider)
            if observed != (device, sequence, sequence + 1, observed[3], 1, digest):
                return f"FAIL: Apple Health weight receipt {sequence} differs from the planned upload."

        observed_rows = connection.execute("""
            SELECT device_id, timezone, reporting_day, metric, value, sequence, revision, updated_at
            FROM health_daily_snapshots LIMIT 3
        """).fetchall()
        weight = batches[last_sequence - 1][day]["health"]["weightKg"]
        expected_rows = {
            (other_device, zone, day, "weightKg", OTHER_WEIGHT, 1, 1, control_time),
            (device, zone, day, "weightKg", weight, last_sequence, last_sequence + 1, receipts[-1][3]),
        }
        if set(observed_rows) != expected_rows:
            return "FAIL: Stored weight values or their receipt provenance differ from the expected snapshot."

    checks = ("baseline weight", "later weight replacement", "device-only weight removal")
    return (f"PASS: Verified Apple Health sequence {last_sequence}, {checks[last_sequence - 1]}, "
            "and the original manual and control weights.")


def write_background_plan(directory, day, zone):
    values = (70.0, 70.5, 71.0, 71.5)
    identifiers = ("baseline", "background", "manual", "recovery")
    samples = []
    for identifier, hour, kilograms in zip(identifiers, (6, 9, 12, 15), values):
        instant = datetime.combine(day, time(hour), tzinfo=zone).astimezone(UTC)
        if instant.astimezone(zone).date() != day:
            raise ValueError("The background fixture needs a completed reporting day in the configured timezone.")
        samples.append({"identifier": identifier, "date": instant.isoformat(timespec="seconds").replace("+00:00", "Z"),
                        "kilograms": kilograms})
    if [sample["date"] for sample in samples] != sorted({sample["date"] for sample in samples}):
        raise ValueError("The background fixture needs four distinct, ordered sample times.")
    run_id = str(uuid4())
    writer_files = []
    for sequence, rows in enumerate([[sample] for sample in samples] + [samples], 1):
        action = "remove" if sequence == 5 else "write"
        writer_path = directory / f"background-writer-before-{sequence}.json"
        write_fixture_manifest(writer_path, {"version": 1, "scenario": "automatic-lifecycle", "fixtureRunId": run_id,
                                             "seedBeforeSequence": sequence, "reportingTimeZone": zone.key,
                                             "action": action, "samples": rows})
        writer_files.append({"seedBeforeSequence": sequence, "action": action, "path": str(writer_path)})
    return {"kind": "background-lifecycle", "reportingDate": day.isoformat(),
            "writerFiles": writer_files, "weightKg": values}


class BackgroundLifecycle:
    """Use explicit operator checkpoints and server-observed attempts, never OS timing inference."""

    advance = {
        b"background": ("baseline", 1), b"opt-out": ("background", 2), b"manual": ("opt-out", 2),
        b"queue-recovery": ("manual", 3), b"protected": ("queue-recovery", 3), b"recover": ("protected", 3),
    }
    targets = {"baseline": 1, "background": 2, "manual": 3, "queue-recovery": 4, "recover": 4}

    def __init__(self, app, seeded, plan, minimum_quiet):
        self.app, self.seeded = app, seeded
        self.day, self.values = plan["reportingDate"], plan["weightKg"]
        self.minimum_quiet = minimum_quiet
        self.lock = Lock()
        self.phase = "baseline"
        self.completed = 0
        self.attempts = 0
        self.quiet_started = None
        self.quiet_attempts = 0
        self.accepted = []
        self.recovery_wire = None
        self.violation = None

    def command(self, value):
        with self.lock:
            self.verify_snapshot()
            if self.violation:
                return f"FAIL: {self.violation} Total batch attempts {self.attempts}."
            if not value:
                return self.status()
            if value not in self.advance:
                return "FAIL: Use Return, background, opt-out, manual, queue-recovery, protected, or recover."
            if (self.phase, self.completed) != self.advance[value]:
                return "WAIT: Verify the preceding checkpoint before opening the next one."
            if value == b"protected" and self.recovery_wire is None:
                return "WAIT: The planned recovery batch has not yet been refused before commit."
            quiet_result = ""
            if value in (b"manual", b"recover"):
                elapsed = int(monotonic() - self.quiet_started)
                if elapsed < self.minimum_quiet:
                    return self.status()
                quiet_result = f"PASS: {self.phase} quiet verified for {elapsed} seconds with 0 batch attempts. "
            self.phase = value.decode("ascii")
            if self.phase in ("opt-out", "protected"):
                self.quiet_started, self.quiet_attempts = monotonic(), 0
            return quiet_result + self.status()

    def status(self):
        prefix = f"{self.phase}: material reports {self.completed}/4, receipts {len(self.accepted)}"
        if self.phase in ("opt-out", "protected"):
            elapsed = int(monotonic() - self.quiet_started)
            quiet = f"quiet {elapsed}/{self.minimum_quiet} seconds, {self.quiet_attempts} batch attempts"
            return f"{'PASS' if elapsed >= self.minimum_quiet else 'WAIT'}: {prefix}, {quiet}."
        if self.phase == "queue-recovery" and self.recovery_wire is not None:
            return f"PASS: {prefix}, exact recovery request refused before commit."
        if self.completed == self.targets[self.phase]:
            return f"PASS: {prefix}, manual journal intact."
        return f"WAIT: {prefix}."

    def verify_snapshot(self):
        with closing(self.app.store.connect()) as connection:
            connection.execute("PRAGMA query_only = ON")
            connection.execute("BEGIN")
            verify_manual_journal(connection, self.seeded)
            revision = connection.execute("SELECT revision FROM health_ingest_state WHERE id = 1").fetchone()
            if revision != (len(self.accepted),):
                raise FixtureVerificationError("Unexpected health revision.")
            if not self.accepted:
                for table in ("health_ingest_receipts", "health_daily_snapshots"):
                    if connection.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                        raise FixtureVerificationError("Health data appeared before the baseline upload.")
                return
            device, last_sequence = fixture_device(connection, self.seeded, "healthkit")
            receipts = connection.execute("""
                SELECT device_id, sequence, revision, accepted_at, days_updated, batch_digest, key_digest
                FROM health_ingest_receipts ORDER BY revision
            """).fetchall()
            if last_sequence != len(self.accepted) or len(receipts) != last_sequence:
                raise FixtureVerificationError("The receipt sequence changed unexpectedly.")
            previous = None
            for sequence, (row, (weight, digest, wire)) in enumerate(zip(receipts, self.accepted), 1):
                if row != (device, sequence, sequence, row[3], int(previous != weight), digest, wire[1]):
                    raise FixtureVerificationError("A receipt did not match the observed Body Mass request.")
                previous = weight
            snapshot = connection.execute("""
                SELECT device_id, timezone, reporting_day, metric, value, sequence, revision, updated_at
                FROM health_daily_snapshots LIMIT 2
            """).fetchall()
            if snapshot != [(device, self.app.zone.key, self.day, "weightKg", previous,
                             last_sequence, last_sequence, receipts[-1][3])]:
                raise FixtureVerificationError("Stored Body Mass did not match the last accepted receipt.")

    @staticmethod
    def reply(start_response, status):
        _, headers, body = json_response(status, {"error": "The disposable background fixture withheld this batch."})
        start_response(f"{status} {HTTPStatus(status).phrase}", list(headers))
        return [body]

    @staticmethod
    def read_body(environ):
        # The TLS handler closes after one response. Leaving a fixed-size body unread
        # can reset the connection before the client receives that response.
        length = environ.get("CONTENT_LENGTH", "")
        if environ.get("HTTP_TRANSFER_ENCODING") or not re.fullmatch(r"[0-9]{1,10}", length):
            raise ValueError("The fixture requires a fixed-length body.")
        size = int(length)
        if size > MAX_HEALTH_BODY:
            raise ValueError("The fixture request exceeds the body limit.")
        body = environ["wsgi.input"].read(size)
        if len(body) != size:
            raise ValueError("The fixture request body was incomplete.")
        return body

    def validate_request(self, environ, body):
        self.app.require_native_health_request(environ, "POST", "POST")
        self.app.health_device_bearer(environ)
        environ["wsgi.input"] = BytesIO(body)
        payload = request_json(environ, MAX_HEALTH_BODY)
        environ["wsgi.input"] = BytesIO(body)
        sequence, zone, days, digest = prepare_batch(payload, "healthkit")
        weight = days.get(self.day, {}).get("weightKg")
        key = environ.get("HTTP_IDEMPOTENCY_KEY", "")
        if (zone != self.app.zone.key or weight not in self.values
                or days != {self.day: {"weightKg": weight}} or not IDEMPOTENCY_PATTERN.fullmatch(key)):
            raise ValueError("Unexpected fixture payload.")
        return sequence, weight, digest, (sha256(body).digest(), sha256(key.encode("ascii")).digest())

    def proceed(self, weight):
        target = self.targets[self.phase]
        repeating = self.phase in ("baseline", "background") or (self.phase == "recover" and self.completed == 4)
        if self.completed and repeating:
            if weight == self.values[self.completed - 1]:
                return False
        if target == self.completed + 1 and weight == self.values[target - 1]:
            return True
        raise ValueError("The batch does not belong to the current checkpoint.")

    def __call__(self, environ, start_response):
        if environ.get("REQUEST_METHOD") != "POST" or environ.get("PATH_INFO") not in (HEALTH_BATCH_PATH, HEALTH_SYNC_PATH):
            return self.app(environ, start_response)
        with self.lock:
            self.attempts += 1
            if self.phase in ("opt-out", "protected"):
                self.quiet_attempts += 1
                self.violation = f"Unexpected batch attempt during the {self.phase} quiet window."
                rejection = 503
            elif self.violation:
                rejection = 409
            else:
                return self.handle_upload(environ, start_response)
        # Record the violation as soon as the headers arrive. A slow rejected
        # request must not block terminal commands from observing it.
        try:
            self.read_body(environ)
        except (OSError, ValueError):
            pass
        return self.reply(start_response, rejection)

    def handle_upload(self, environ, start_response):
        try:
            body = self.read_body(environ)
            if environ["PATH_INFO"] != HEALTH_BATCH_PATH:
                raise ValueError("The lifecycle fixture only accepts versioned Health uploads.")
            sequence, weight, digest, wire = self.validate_request(environ, body)
            previous_wire = self.accepted[-1][2] if self.accepted else None
            if sequence == len(self.accepted) and wire == previous_wire:
                return self.app(environ, start_response)
            if sequence != len(self.accepted) + 1:
                raise ValueError("Unexpected fixture sequence.")
            advanced = self.proceed(weight)
            if self.phase == "queue-recovery":
                if self.recovery_wire is not None and wire != self.recovery_wire:
                    raise ValueError("The refused batch and retry differ.")
                self.recovery_wire = wire
                return self.reply(start_response, 503)
            if self.phase == "recover" and advanced and wire != self.recovery_wire:
                raise ValueError("The refused batch and the recovery differ.")
        except (OSError, RequestError, ValueError, RecursionError):
            self.violation = "A batch did not match the checkpoint, sequence, or original recovery request."
            return self.reply(start_response, 409)

        accepted = False

        def observe_response(status, headers):
            nonlocal accepted
            accepted = status.startswith("200 ")
            return start_response(status, headers)

        result = self.app(environ, observe_response)
        if accepted:
            self.accepted.append((weight, digest, wire))
            self.completed += int(advanced)
        else:
            self.violation = "Fitness Log rejected the planned batch."
        return result


def serve(args):
    today = datetime.now(ZoneInfo(args.timezone)).date()
    day = (today - timedelta(days=1)).isoformat()
    expected_day = args.expect_date or day
    if not EARLIEST_HEALTH_DATE <= date.fromisoformat(expected_day) <= today:
        raise ValueError("The expected reporting date must be between 1901-01-01 and today in the fixture timezone.")
    if args.expect_weight_corrections:
        if not today - timedelta(days=366) <= date.fromisoformat(expected_day) < today:
            raise ValueError("The weight fixture needs a completed reporting date within the previous 366 days.")
        day = expected_day
    bind, port, origin = endpoint(args.bind, args.allow_private_bind, args.origin)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(args.cert, args.key, password="")
    with TemporaryDirectory(prefix=FIXTURE_PREFIX) as directory, FixtureHTTPS((bind, port), tls) as server:
        origin = origin or f"https://{bind}:{server.server_port}"
        password = secrets.token_urlsafe(32)
        password_path = Path(directory) / "owner-password"
        with password_path.open("x", encoding="ascii") as output:
            os.fchmod(output.fileno(), 0o600)
            output.write(password)
        app = PortableApp({
            "FITNESSLOG_DB": str(Path(directory) / "fitness.sqlite3"),
            "FITNESSLOG_PASSWORD_FILE": str(password_path),
            "FITNESSLOG_ORIGIN": origin,
            "FITNESSLOG_TIMEZONE": args.timezone,
        })
        seeded = app.write_owner_log({"revision": 0, "records": {day: {"weight": MANUAL_WEIGHT}}})
        enrollment = app.health.issue_enrollment(args.provider)
        server.set_app(app)
        connection_data = {
            "origin": origin,
            "loginUrl": f"{origin}/login",
            "ownerPassword": password,
            "reportingTimezone": app.zone.key,
            "reportingDate": day,
            "manualWeightKg": MANUAL_WEIGHT,
            "pairing": {"provider": enrollment.provider, "code": enrollment.code, "expiresAt": enrollment.expires_at},
        }
        if args.expect_steps is not None:
            connection_data["verification"] = {"reportingDate": expected_day, "steps": args.expect_steps}
            server.verify = lambda: verify_steps(app, seeded, expected_day, args.expect_steps, args.provider)
        elif args.expect_sleep_stages:
            plan = sleep_stage_plan(date.fromisoformat(day), app.zone)
            plan["writerFiles"] = write_sleep_writer_files(Path(directory), plan["samples"])
            connection_data["verification"] = plan
            server.verify = lambda: verify_sleep_stages(app, seeded, plan["batches"])
        elif args.expect_weight_corrections:
            plan = write_weight_correction_plan(Path(directory), date.fromisoformat(day), app.zone)
            other_device, control_receipt = seed_other_weight(app, day)
            plan["otherSource"] = {"provider": "health-connect", "deviceId": other_device, "weightKg": OTHER_WEIGHT}
            connection_data["verification"] = plan
            server.verify = lambda: verify_weight_corrections(app, seeded, plan, control_receipt)
        elif args.expect_background_lifecycle:
            plan = write_background_plan(Path(directory), date.fromisoformat(day), app.zone)
            plan["minimumQuietSeconds"] = args.minimum_quiet_seconds or 60
            connection_data["verification"] = plan
            lifecycle = BackgroundLifecycle(app, seeded, plan, plan["minimumQuietSeconds"])
            server.set_app(lifecycle)
            server.control = lifecycle.command
        with private_connection_file(args.connection_file, connection_data):
            if server.control is not None:
                print("Press Return for background fixture status. Ctrl-C stops the fixture.", flush=True)
            elif server.verify is not None:
                label = PROVIDER_LABELS[args.provider]
                print(f"Press Return to verify the synthetic {label} upload. Ctrl-C stops the fixture.", flush=True)
            server.serve_forever()


def stop_fixture(_signal, _frame):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cert", type=Path, required=True, help="PEM server certificate and chain trusted by the test client")
    parser.add_argument("--key", type=Path, required=True, help="PEM server private key")
    parser.add_argument("--connection-file", type=Path, required=True, help="New private JSON file removed on shutdown")
    parser.add_argument("--bind", default="127.0.0.1", help="Listen on this exact IPv4 address (default: 127.0.0.1)")
    parser.add_argument("--allow-private-bind", action="store_true", help="Allow a private or tailnet IPv4 listener for a dedicated phone")
    parser.add_argument("--origin", help="Exact HTTPS origin including the fixed port. Default: local address on an ephemeral port")
    parser.add_argument("--timezone", default="UTC", help="IANA reporting timezone (default: UTC)")
    parser.add_argument(
        "--provider", choices=PROVIDER_LABELS, default="healthkit",
        help="Pairing and verification provider (default: healthkit)",
    )
    verification = parser.add_mutually_exclusive_group()
    verification.add_argument("--expect-steps", type=int, help="Enable terminal verification of one positive synthetic Steps count")
    verification.add_argument("--expect-sleep-stages", action="store_true",
                              help="Enable three terminal checks for a two-night synthetic Apple Health fixture")
    verification.add_argument("--expect-weight-corrections", action="store_true",
                              help="Enable three terminal checks for synthetic Apple Health weight corrections")
    verification.add_argument("--expect-background-lifecycle", action="store_true",
                              help="Verify observed Apple Health background and manual uploads")
    parser.add_argument("--minimum-quiet-seconds", type=int,
                        help="Background fixture quiet window before the next checkpoint (default: 60)")
    parser.add_argument("--expect-date", help="Expected reporting date in YYYY-MM-DD format (default: preceding day)")
    args = parser.parse_args()
    if args.expect_steps is not None and not 1 <= args.expect_steps <= OPTIONAL_INTEGER_LIMITS["steps"]:
        parser.error("--expect-steps must match the positive Steps range accepted by Fitness Log.")
    if args.expect_date is not None and (not (args.expect_steps is not None or args.expect_weight_corrections)
                                         or not DATE_PATTERN.fullmatch(args.expect_date)):
        parser.error("--expect-date requires Steps or weight verification and a YYYY-MM-DD date.")
    if args.expect_sleep_stages and args.provider != "healthkit":
        parser.error("--expect-sleep-stages requires the Apple Health provider.")
    if args.expect_weight_corrections and args.provider != "healthkit":
        parser.error("--expect-weight-corrections requires the Apple Health provider.")
    if args.expect_background_lifecycle and args.provider != "healthkit":
        parser.error("--expect-background-lifecycle requires the Apple Health provider.")
    if args.minimum_quiet_seconds is not None and (not args.expect_background_lifecycle or args.minimum_quiet_seconds < 1):
        parser.error("--minimum-quiet-seconds requires --expect-background-lifecycle and a positive number of seconds.")
    signal.signal(signal.SIGTERM, stop_fixture)
    try:
        serve(args)
    except KeyboardInterrupt:
        pass
    except FileExistsError:
        parser.exit(1, "Fixture could not start because the connection file already exists.\n")
    except (OSError, ValueError, ZoneInfoNotFoundError) as error:
        parser.exit(1, f"Fixture could not start: {error}\n")


if __name__ == "__main__":
    main()
