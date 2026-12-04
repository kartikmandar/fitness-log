"""Transactional storage for native health summaries, separate from the journal.

POST /api/v1/health/batches uses an ingest-only bearer and
Idempotency-Key header. A body has sequence, timezone, and days (legacy daily
fields). Sequence starts at one per enrolled device and advances by one. Save the
next batch and reuse its key and sequence until its receipt is acknowledged. A
sequence conflict reports the expected sequence so the app can recover its queue.
An omitted field leaves the previous value. An explicit null clears the value
from this device and keeps its provenance. Periods in different reporting zones
are stored separately because a daily aggregate cannot be moved across zones.

Only native ingest and capability discovery accept the device bearer. A
short-lived native enrollment code can be exchanged once for this bearer.
Reading summaries and managing credentials are owner-side operations outside
the agent API. This store does not delete journal entries or rewrite imported
history.
"""

import hmac
import json
import re
import secrets
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from shared_server import (
    DATE_PATTERN,
    EARLIEST_HEALTH_DATE,
    HEALTH_METRIC_LIMITS,
    HEALTH_SYNC_BATCH_DAYS,
    OPTIONAL_INTEGER_LIMITS,
    clean_health_metrics,
    optional_integer,
)


PROVIDERS = frozenset({"healthkit", "health-connect"})
DEVICE_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{22}")
TOKEN_PATTERN = re.compile(r"h1_([A-Za-z0-9_-]{22})\.[A-Za-z0-9_-]{43}")
ENROLLMENT_CODE_PATTERN = re.compile(r"p1_[A-Za-z0-9_-]{32}")
ENROLLMENT_LIFETIME = timedelta(minutes=10)
ENROLLMENT_ERROR = "The pairing code is invalid, expired or already used."
IDEMPOTENCY_PATTERN = re.compile(r"[A-Za-z0-9._~-]{16,128}")
MAX_SEQUENCE = (1 << 53) - 1
MAX_READ_DAYS = 366
SLEEP_STAGE_FIELDS = frozenset({"sleepLightMinutes", "sleepDeepMinutes", "sleepRemMinutes", "sleepAwakeMinutes"})
MAX_SLEEP_STAGE_MINUTES = 1500
TOTAL_ENERGY_VALUE = "totalEnergyKcal"
TOTAL_ENERGY_COVERAGE = "totalEnergyCoverageSeconds"
MAX_REPORTING_DAY_SECONDS = 172_800
JOURNAL_HEALTH_FIELDS = {"steps": "steps", "sleepMinutes": "sleepMinutes", "weight": "weightKg", "waist": "waistCm"}
HEALTH_HISTORY_METRICS = HEALTH_METRIC_LIMITS.keys() | JOURNAL_HEALTH_FIELDS.values() | SLEEP_STAGE_FIELDS
HEALTH_HISTORY_PAGE_SIZE = 30


def _coverage_dates(days, first, last):
    return {"days": days, "firstDate": first, "lastDate": last}


def _journal_health_values(entry):
    saved = entry.get("health") or {}
    values = {metric: value for metric, value in saved.items()
              if metric in HEALTH_METRIC_LIMITS and metric != TOTAL_ENERGY_VALUE and value is not None}
    values.update({metric: entry[field] for field, metric in JOURNAL_HEALTH_FIELDS.items() if entry.get(field) is not None})
    return values


def _reading_page(source, device_id, zone, metric, readings):
    page = readings[:HEALTH_HISTORY_PAGE_SIZE]
    if page and metric == TOTAL_ENERGY_VALUE:
        zone_info = ZoneInfo(zone)
        values = [{"date": day, "value": value, **_coverage_details(day, zone_info, coverage)}
                  for day, value, coverage in page]
    else:
        values = [{"date": day, "value": value} for day, value in page]
    return {"source": source, "deviceId": device_id, "timezone": zone, "metric": metric,
            "readings": values,
            "nextBefore": page[-1][0] if len(readings) > HEALTH_HISTORY_PAGE_SIZE else None}


def _reporting_day_start(day, zone):
    midnight = datetime.combine(day, time.min, tzinfo=zone)
    first = midnight.astimezone(UTC)
    if first.astimezone(zone).replace(tzinfo=None) == midnight.replace(tzinfo=None):
        return first
    # A clock change can skip midnight. Find the first real instant on or after the date.
    earlier, later = sorted((first, midnight.replace(fold=1).astimezone(UTC)))
    while (later - earlier).total_seconds() > 1:
        step = int((later - earlier).total_seconds()) // 2
        candidate = earlier + timedelta(seconds=step)
        if candidate.astimezone(zone).date() < day:
            earlier = candidate
        else:
            later = candidate
    return later


def _reporting_day_seconds(day, zone):
    start = _reporting_day_start(day, zone)
    end = _reporting_day_start(day + timedelta(days=1), zone)
    return int((end - start).total_seconds())


def _coverage_details(day, zone, seconds):
    return {"coverageSeconds": seconds, "reportingDaySeconds": _reporting_day_seconds(date.fromisoformat(day), zone)}


def journal_coverage(records):
    """Summarize saved journal dates without inferring which provider supplied a reading."""
    days = 0
    first = last = None
    metrics = {}
    for day, entry in sorted(records.items()):
        observed = _journal_health_values(entry)
        if not observed:
            continue
        days += 1
        first = first or day
        last = day
        for metric in observed:
            item = metrics.get(metric)
            metrics[metric] = (_coverage_dates(1, day, day) if item is None
                               else _coverage_dates(item["days"] + 1, item["firstDate"], day))
    if not days:
        return []
    return [{
        "timezone": None, **_coverage_dates(days, first, last),
        "metrics": [{"metric": metric, **metrics[metric]} for metric in sorted(metrics)],
    }]


def journal_readings(records, metric, *, before=None, through=None):
    readings = []
    for day in sorted(records, reverse=True):
        if (before is not None and day >= before) or (through is not None and day > through):
            continue
        value = _journal_health_values(records[day]).get(metric)
        if value is not None:
            readings.append((day, value))
            if len(readings) > HEALTH_HISTORY_PAGE_SIZE:
                break
    return _reading_page("journal", None, None, metric, readings)

class HealthAuthError(PermissionError):
    """The bearer is missing, unrecognized or revoked."""


class HealthConflict(ValueError):
    """The sender must finish or reconcile a pending sequence before continuing."""

    def __init__(self, message, expected_sequence):
        super().__init__(message)
        self.expected_sequence = expected_sequence


class HealthReportingTimezoneChanged(ValueError):
    """The device's next valid batch uses a different reporting timezone."""

    def __init__(self, reporting_timezone, expected_sequence):
        super().__init__("The reporting timezone must match this Fitness Log installation.")
        self.reporting_timezone = reporting_timezone
        self.expected_sequence = expected_sequence


@dataclass(frozen=True)
class HealthDeviceCredential:
    device_id: str
    token: str = field(repr=False)


@dataclass(frozen=True)
class HealthEnrollment:
    provider: str
    expires_at: str
    code: str = field(repr=False)


def now_utc():
    return datetime.now(UTC)


def timestamp(moment):
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def new_credential(device_id):
    return HealthDeviceCredential(device_id, f"h1_{device_id}.{secrets.token_urlsafe(32)}")


def digest_text(value):
    return sha256(value.encode("ascii")).digest()


def clear_pending_health_enrollments(connection):
    """Keep short-lived invitations out of snapshots, including older databases."""
    if connection.execute("""
        SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'health_device_enrollments'
    """).fetchone():
        connection.execute("DELETE FROM health_device_enrollments")


def clean_ingest_measurements(measurements, provider):
    if (not isinstance(measurements, dict) or not measurements
            or measurements.keys() - (HEALTH_METRIC_LIMITS.keys() | SLEEP_STAGE_FIELDS | {TOTAL_ENERGY_COVERAGE})):
        raise ValueError("Send at least one supported health metric or omit the health object.")
    has_energy = TOTAL_ENERGY_VALUE in measurements or TOTAL_ENERGY_COVERAGE in measurements
    coverage = measurements.get(TOTAL_ENERGY_COVERAGE)
    if has_energy and (TOTAL_ENERGY_VALUE not in measurements or type(coverage) is not int
                       or not 1 <= coverage <= MAX_REPORTING_DAY_SECONDS):
        raise ValueError("Send recorded total energy with positive whole seconds of coverage.")
    ordinary = {metric: value for metric, value in measurements.items()
                if metric in HEALTH_METRIC_LIMITS}
    cleared = {metric: None for metric, value in ordinary.items()
               if value is None and metric not in ("hrvRmssdMs", TOTAL_ENERGY_VALUE)}
    measured = {metric: value for metric, value in ordinary.items() if metric not in cleared}
    cleaned = {**cleared, **clean_health_metrics(measured, provider=provider)}
    if has_energy:
        cleaned[TOTAL_ENERGY_COVERAGE] = coverage

    stages = {metric: value for metric, value in measurements.items() if metric in SLEEP_STAGE_FIELDS}
    if stages:
        if stages.keys() != SLEEP_STAGE_FIELDS:
            raise ValueError("Send all four sleep stage minutes together.")
        values = tuple(stages.values())
        if not all(value is None for value in values):
            if (any(type(value) is not int or not 0 <= value <= MAX_SLEEP_STAGE_MINUTES for value in values)
                    or sum(values) > MAX_SLEEP_STAGE_MINUTES):
                raise ValueError("Send four nonnegative integer sleep stage minutes totaling at most 1500, or four nulls.")
        cleaned.update(stages)
    return cleaned


def prepare_batch(payload, provider):
    if not isinstance(payload, dict) or payload.keys() != {"sequence", "timezone", "days"}:
        raise ValueError("Send a sequence, reporting timezone and days object.")
    sequence = payload["sequence"]
    if type(sequence) is not int or not 1 <= sequence <= MAX_SEQUENCE:
        raise ValueError("Send a valid positive batch sequence.")
    zone = payload["timezone"]
    if not isinstance(zone, str) or not 1 <= len(zone) <= 128:
        raise ValueError("Send a valid reporting timezone.")
    source_days = payload["days"]
    if not isinstance(source_days, dict) or not 1 <= len(source_days) <= HEALTH_SYNC_BATCH_DAYS:
        raise ValueError(f"Send between 1 and {HEALTH_SYNC_BATCH_DAYS} reporting days.")
    days = {}
    for day, totals in source_days.items():
        if not isinstance(day, str) or not DATE_PATTERN.fullmatch(day) or date.fromisoformat(day) < EARLIEST_HEALTH_DATE:
            raise ValueError("Send valid reporting dates from 1901 onwards.")
        if not isinstance(totals, dict) or not totals or totals.keys() - (OPTIONAL_INTEGER_LIMITS.keys() | {"health"}):
            raise ValueError("Send only supported daily health values.")
        metrics = {
            metric: optional_integer(totals, metric, limit)
            for metric, limit in OPTIONAL_INTEGER_LIMITS.items()
            if metric in totals
        }
        if "health" in totals:
            metrics.update(clean_ingest_measurements(totals["health"], provider))
        days[day] = metrics
    serialized = json.dumps([sequence, zone, days], sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sequence, zone, days, digest_text(serialized)


def receipt(sequence, revision, accepted_at, days_updated):
    return {"sequence": sequence, "revision": revision, "lastSync": accepted_at, "daysUpdated": days_updated}


class HealthStore:
    def __init__(self, connect, reporting_zone, *, clock=now_utc):
        """Use a fresh SQLite connection from the owning app and its ZoneInfo."""
        self._open_connection = connect
        self.reporting_zone = reporting_zone
        self.clock = clock
        with closing(self._connect()) as connection:
            connection.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS health_ingest_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    revision INTEGER NOT NULL CHECK (revision >= 0)
                );
                INSERT OR IGNORE INTO health_ingest_state VALUES (1, 0);
                CREATE TABLE IF NOT EXISTS health_devices (
                    device_id TEXT PRIMARY KEY NOT NULL,
                    provider TEXT NOT NULL CHECK (provider IN ('healthkit', 'health-connect')),
                    token_digest BLOB,
                    last_sequence INTEGER NOT NULL DEFAULT 0 CHECK (last_sequence >= 0),
                    registered_at TEXT NOT NULL,
                    revoked_at TEXT,
                    CHECK ((token_digest IS NULL) = (revoked_at IS NOT NULL))
                );
                CREATE TABLE IF NOT EXISTS health_device_enrollments (
                    provider TEXT PRIMARY KEY NOT NULL CHECK (provider IN ('healthkit', 'health-connect')),
                    code_digest BLOB NOT NULL CHECK (length(code_digest) = 32),
                    expires_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS health_ingest_receipts (
                    device_id TEXT NOT NULL REFERENCES health_devices(device_id),
                    key_digest BLOB NOT NULL,
                    batch_digest BLOB NOT NULL,
                    sequence INTEGER NOT NULL,
                    revision INTEGER NOT NULL,
                    accepted_at TEXT NOT NULL,
                    days_updated INTEGER NOT NULL,
                    PRIMARY KEY (device_id, key_digest),
                    UNIQUE (device_id, sequence)
                );
                CREATE TABLE IF NOT EXISTS health_daily_snapshots (
                    device_id TEXT NOT NULL REFERENCES health_devices(device_id),
                    timezone TEXT NOT NULL,
                    reporting_day TEXT NOT NULL,
                    metric TEXT NOT NULL,
                    value NUMERIC,
                    sequence INTEGER NOT NULL,
                    revision INTEGER NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (device_id, timezone, reporting_day, metric)
                );
                CREATE INDEX IF NOT EXISTS health_daily_reporting_window
                    ON health_daily_snapshots(timezone, reporting_day);
                COMMIT;
            """)

    def _connect(self):
        connection = self._open_connection()
        try:
            connection.execute("PRAGMA foreign_keys = ON")
        except Exception:
            connection.close()
            raise
        return connection

    @staticmethod
    def _insert_device(connection, provider, registered_at):
        credential = new_credential(secrets.token_urlsafe(16))
        connection.execute("""
            INSERT INTO health_devices (device_id, provider, token_digest, registered_at)
            VALUES (?, ?, ?, ?)
        """, (credential.device_id, provider, digest_text(credential.token), registered_at))
        return credential

    def register_device(self, provider, *, publish=None):
        """Create a provider identity. A failed local credential handoff rolls back registration."""
        if not isinstance(provider, str) or provider not in PROVIDERS:
            raise ValueError("Choose a supported health provider.")
        with closing(self._connect()) as connection, connection:
            credential = self._insert_device(connection, provider, timestamp(self.clock()))
            if publish is not None:
                publish(credential)
        return credential

    def issue_enrollment(self, provider):
        """Replace the provider's outstanding invitation without storing the code."""
        if not isinstance(provider, str) or provider not in PROVIDERS:
            raise ValueError("Choose a supported health provider.")
        code = f"p1_{secrets.token_urlsafe(24)}"
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            moment = self.clock()
            expires_at = timestamp(moment + ENROLLMENT_LIFETIME)
            connection.execute("DELETE FROM health_device_enrollments WHERE expires_at <= ?", (timestamp(moment),))
            connection.execute("""
                INSERT INTO health_device_enrollments (provider, code_digest, expires_at) VALUES (?, ?, ?)
                ON CONFLICT (provider) DO UPDATE SET
                    code_digest = excluded.code_digest, expires_at = excluded.expires_at
            """, (provider, digest_text(code), expires_at))
        return HealthEnrollment(provider, expires_at, code)

    @staticmethod
    def _matches_enrollment(connection, provider, code_digest, now):
        row = connection.execute("""
            SELECT code_digest FROM health_device_enrollments WHERE provider = ? AND expires_at > ?
        """, (provider, now)).fetchone()
        return row is not None and hmac.compare_digest(row[0], code_digest)

    def redeem_enrollment(self, provider, code):
        """Consume a matching invitation and persist the upload-only credential atomically."""
        if (not isinstance(provider, str) or provider not in PROVIDERS
                or not isinstance(code, str) or not ENROLLMENT_CODE_PATTERN.fullmatch(code)):
            raise HealthAuthError(ENROLLMENT_ERROR)
        code_digest = digest_text(code)
        with closing(self._connect()) as connection, connection:
            # Reject unknown codes without competing for the database write lock.
            if not self._matches_enrollment(connection, provider, code_digest, timestamp(self.clock())):
                raise HealthAuthError(ENROLLMENT_ERROR)
            connection.execute("BEGIN IMMEDIATE")
            now = timestamp(self.clock())
            if not self._matches_enrollment(connection, provider, code_digest, now):
                raise HealthAuthError(ENROLLMENT_ERROR)
            connection.execute("DELETE FROM health_device_enrollments WHERE provider = ?", (provider,))
            return self._insert_device(connection, provider, now)

    def list_devices(self):
        """Return connection metadata without health values or credential digests."""
        with closing(self._connect()) as connection:
            rows = connection.execute("""
                SELECT devices.device_id, devices.provider, devices.registered_at, receipts.accepted_at, devices.revoked_at,
                    EXISTS (SELECT 1 FROM health_daily_snapshots AS samples WHERE samples.device_id = devices.device_id)
                FROM health_devices AS devices LEFT JOIN health_ingest_receipts AS receipts
                    ON receipts.device_id = devices.device_id AND receipts.sequence = devices.last_sequence
                ORDER BY devices.registered_at DESC, devices.device_id
            """)
            return [
                {"deviceId": device, "provider": provider, "registeredAt": registered, "lastSync": synced,
                 "revokedAt": revoked, "hasReadings": bool(has_readings)}
                for device, provider, registered, synced, revoked, has_readings in rows
            ]

    def device_coverage(self, device_id):
        """Return date counts and ranges from one retained device history."""
        with closing(self._connect()) as connection:
            connection.execute("BEGIN")
            device = connection.execute("SELECT provider FROM health_devices WHERE device_id = ?", (device_id,)).fetchone()
            if device is None:
                return None
            totals = connection.execute("""
                SELECT timezone, COUNT(DISTINCT reporting_day), MIN(reporting_day), MAX(reporting_day)
                FROM health_daily_snapshots WHERE device_id = ? AND metric <> ? AND value IS NOT NULL GROUP BY timezone
            """, (device_id, TOTAL_ENERGY_COVERAGE))
            periods = {zone: {"timezone": zone, **_coverage_dates(days, first, last), "metrics": []}
                       for zone, days, first, last in totals}
            metrics = connection.execute("""
                SELECT timezone, metric, COUNT(*), MIN(reporting_day), MAX(reporting_day)
                FROM health_daily_snapshots WHERE device_id = ? AND metric <> ? AND value IS NOT NULL
                GROUP BY timezone, metric ORDER BY timezone, metric
            """, (device_id, TOTAL_ENERGY_COVERAGE))
            for zone, metric, days, first, last in metrics:
                periods[zone]["metrics"].append({"metric": metric, **_coverage_dates(days, first, last)})
        reporting_zone = self.reporting_zone.key
        zones = sorted(periods, key=lambda zone: (zone != reporting_zone, zone))
        return {"source": device[0], "deviceId": device_id, "reportingTimezone": reporting_zone,
                "periods": [periods[zone] for zone in zones]}

    def device_readings(self, device_id, zone, metric, *, before=None, through=None):
        """Return a bounded page for one exact collection zone and device."""
        limit = HEALTH_HISTORY_PAGE_SIZE + 1
        parameters = [device_id, zone, metric]
        date_filter = ""
        if before is not None:
            date_filter = "AND samples.reporting_day < ?"
            parameters.append(before)
        elif through is not None:
            date_filter = "AND samples.reporting_day <= ?"
            parameters.append(through)
        with closing(self._connect()) as connection:
            connection.execute("BEGIN")
            device = connection.execute("SELECT provider FROM health_devices WHERE device_id = ?", (device_id,)).fetchone()
            if device is None:
                return None
            if metric == TOTAL_ENERGY_VALUE:
                readings = connection.execute(f"""
                    SELECT samples.reporting_day, samples.value, coverage.value FROM health_daily_snapshots AS samples
                    JOIN health_daily_snapshots AS coverage ON coverage.device_id = samples.device_id
                        AND coverage.timezone = samples.timezone AND coverage.reporting_day = samples.reporting_day
                        AND coverage.metric = ? AND coverage.revision = samples.revision
                        AND coverage.sequence = samples.sequence
                    WHERE samples.device_id = ? AND samples.timezone = ? AND samples.metric = ?
                        AND samples.value IS NOT NULL AND coverage.value IS NOT NULL {date_filter}
                    ORDER BY samples.reporting_day DESC LIMIT ?
                """, (TOTAL_ENERGY_COVERAGE, *parameters, limit)).fetchall()
            else:
                readings = connection.execute(f"""
                    SELECT samples.reporting_day, samples.value FROM health_daily_snapshots AS samples
                    WHERE samples.device_id = ? AND samples.timezone = ? AND samples.metric = ?
                        AND samples.value IS NOT NULL {date_filter}
                    ORDER BY samples.reporting_day DESC LIMIT ?
                """, (*parameters, limit)).fetchall()
        return _reading_page(device[0], device_id, zone, metric, readings)

    def rotate_device(self, device_id, *, publish=None):
        """Replace a device bearer without resetting its sequence or provenance."""
        if not isinstance(device_id, str) or not DEVICE_ID_PATTERN.fullmatch(device_id):
            raise ValueError("Choose a registered health device.")
        credential = new_credential(device_id)
        with closing(self._connect()) as connection, connection:
            changed = connection.execute("""
                UPDATE health_devices SET token_digest = ? WHERE device_id = ? AND revoked_at IS NULL
            """, (digest_text(credential.token), device_id)).rowcount
            if not changed:
                raise ValueError("Choose an active health device.")
            if publish is not None:
                publish(credential)
        return credential

    def revoke_device(self, device_id, *, allow_already_revoked=False):
        """Stop future uploads and leave already accepted measurements in place."""
        if not isinstance(device_id, str) or not DEVICE_ID_PATTERN.fullmatch(device_id):
            return False
        with closing(self._connect()) as connection, connection:
            changed = connection.execute("""
                UPDATE health_devices SET token_digest = NULL, revoked_at = COALESCE(revoked_at, ?)
                WHERE device_id = ? AND (revoked_at IS NULL OR ?)
            """, (timestamp(self.clock()), device_id, allow_already_revoked)).rowcount
        return changed == 1

    @staticmethod
    def _provider_for_removal(connection, device_id):
        device = connection.execute(
            "SELECT provider, revoked_at FROM health_devices WHERE device_id = ?", (device_id,),
        ).fetchone()
        if device is None:
            return None
        provider, revoked_at = device
        if revoked_at is None:
            raise ValueError("Revoke this device’s access before removing its synced readings.")
        return provider

    def preview_readings_removal(self, device_id, *, require_owner):
        """Count visible measurements across collection timezones without returning their values."""
        with closing(self._connect()) as connection:
            connection.execute("BEGIN")
            require_owner(connection)
            provider = self._provider_for_removal(connection, device_id)
            if provider is None:
                return None
            measured = "value IS NOT NULL AND metric <> :coverage"
            dates, first, last, metrics, stored = connection.execute(f"""
                SELECT COUNT(DISTINCT reporting_day) FILTER (WHERE {measured}),
                       MIN(reporting_day) FILTER (WHERE {measured}),
                       MAX(reporting_day) FILTER (WHERE {measured}),
                       COUNT(DISTINCT metric) FILTER (WHERE {measured}), COUNT(*)
                FROM health_daily_snapshots WHERE device_id = :device
            """, {"coverage": TOTAL_ENERGY_COVERAGE, "device": device_id}).fetchone()
            return {"deviceId": device_id, "provider": provider, "dates": dates, "firstDate": first,
                    "lastDate": last, "metrics": metrics, "hasReadings": bool(stored)}

    def remove_readings(self, device_id, *, require_owner):
        """Delete one revoked device’s snapshots. Keep its credentials retired and receipts intact."""
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            require_owner(connection)
            if self._provider_for_removal(connection, device_id) is None:
                return None
            connection.execute("PRAGMA secure_delete = ON")
            changed = connection.execute("DELETE FROM health_daily_snapshots WHERE device_id = ?", (device_id,)).rowcount
            if changed:
                connection.execute("UPDATE health_ingest_state SET revision = revision + 1 WHERE id = 1")
            return {"removed": True, "revision": self._revision(connection)}

    @staticmethod
    def _authenticated_device(connection, token):
        parsed_token = TOKEN_PATTERN.fullmatch(token) if isinstance(token, str) else None
        if parsed_token is None:
            raise HealthAuthError("Health sync needs a valid device bearer.")
        device_id = parsed_token.group(1)
        device = connection.execute("""
            SELECT token_digest, last_sequence, provider FROM health_devices WHERE device_id = ?
        """, (device_id,)).fetchone()
        if not device or device[0] is None or not hmac.compare_digest(device[0], digest_text(token)):
            raise HealthAuthError("Health sync needs a valid device bearer.")
        return device_id, device[1], device[2]

    def require_ingest_bearer(self, token):
        """Check that the bearer belongs to an active native health device."""
        with closing(self._connect()) as connection:
            self._authenticated_device(connection, token)

    def ingest(self, token, idempotency_key, payload):
        """Accept one new batch transactionally or return its original receipt."""
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            device_id, last_sequence, provider = self._authenticated_device(connection, token)
            if not isinstance(idempotency_key, str) or not IDEMPOTENCY_PATTERN.fullmatch(idempotency_key):
                raise ValueError("Send a valid idempotency key.")
            sequence, zone, days, batch_digest = prepare_batch(payload, provider)
            key_digest = digest_text(idempotency_key)
            expected = last_sequence + 1
            prior = connection.execute("""
                SELECT batch_digest, sequence, revision, accepted_at, days_updated FROM health_ingest_receipts
                WHERE device_id = ? AND key_digest = ?
            """, (device_id, key_digest)).fetchone()
            if prior is not None:
                if not hmac.compare_digest(prior[0], batch_digest):
                    raise HealthConflict("The idempotency key already belongs to a different batch.", expected)
                return receipt(*prior[1:])
            if sequence != expected:
                raise HealthConflict("Submit the next sequence for this health device.", expected)
            moment = self.clock()
            if zone != self.reporting_zone.key:
                try:
                    submitted_zone = ZoneInfo(zone)
                except (ValueError, ZoneInfoNotFoundError):
                    raise ValueError("Send a valid reporting timezone.") from None
                # The saved batch was measured against its original reporting day's boundaries.
                self._validate_window(submitted_zone, days, moment)
                raise HealthReportingTimezoneChanged(self.reporting_zone.key, expected)
            self._validate_window(self.reporting_zone, days, moment)
            accepted_at = timestamp(moment)
            revision = self._revision(connection) + 1
            days_updated = sum(
                self._apply_day(connection, device_id, zone, day, metrics, sequence, revision, accepted_at)
                for day, metrics in days.items()
            )
            connection.execute("UPDATE health_ingest_state SET revision = ? WHERE id = 1", (revision,))
            connection.execute("UPDATE health_devices SET last_sequence = ? WHERE device_id = ?", (sequence, device_id))
            connection.execute("""
                INSERT INTO health_ingest_receipts VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (device_id, key_digest, batch_digest, sequence, revision, accepted_at, days_updated))
            return receipt(sequence, revision, accepted_at, days_updated)

    @staticmethod
    def _revision(connection):
        return connection.execute("SELECT revision FROM health_ingest_state WHERE id = 1").fetchone()[0]

    @staticmethod
    def _validate_window(zone, days, moment):
        today = moment.astimezone(zone).date().isoformat()
        if max(days) > today:
            raise ValueError("Send reporting dates through today in the configured timezone.")
        for day, metrics in days.items():
            coverage = metrics.get(TOTAL_ENERGY_COVERAGE)
            if coverage is not None and coverage > _reporting_day_seconds(date.fromisoformat(day), zone):
                raise ValueError("Recorded total energy coverage exceeds the reporting day.")

    @staticmethod
    def _apply_day(connection, device_id, zone, day, metrics, sequence, revision, accepted_at):
        existing = dict(connection.execute("""
            SELECT metric, value FROM health_daily_snapshots WHERE device_id = ? AND timezone = ? AND reporting_day = ?
        """, (device_id, zone, day)))
        connection.executemany("""
            INSERT INTO health_daily_snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (device_id, timezone, reporting_day, metric) DO UPDATE SET
                value = excluded.value, sequence = excluded.sequence,
                revision = excluded.revision, updated_at = excluded.updated_at
        """, (
            (device_id, zone, day, metric, value, sequence, revision, accepted_at)
            for metric, value in metrics.items()
        ))
        return any(metric not in existing or existing[metric] != value for metric, value in metrics.items())

    def read_daily(self, start_date, end_date, *, preferred_providers=(), preferred_devices=(), device_id=None):
        """Owner view. Prefer measured totals, then explicit device and provider priorities.

        Each date and metric selects a primary source. Sleep stages select one
        whole bundle from the same device and revision. Recorded total energy
        prefers longer coverage among equally preferred devices and can carry a
        separate full-day observation for weekly reporting. Other sources of
        equal preference rank by last committed revision. A source's null
        correction cannot erase another source's value. With no value, show a
        tombstone with provenance. Filter to a device to inspect its corrections.
        """
        if (type(start_date) is not date or type(end_date) is not date
                or not 0 <= (end_date - start_date).days < MAX_READ_DAYS):
            raise ValueError(f"Choose an inclusive window of at most {MAX_READ_DAYS} reporting days.")
        if device_id is not None and (not isinstance(device_id, str) or not DEVICE_ID_PATTERN.fullmatch(device_id)):
            raise ValueError("Choose a registered health device.")
        device_rank = {key: i for i, key in enumerate(preferred_devices)}
        provider_rank = {key: i for i, key in enumerate(preferred_providers)}
        zone = self.reporting_zone.key
        preferred = {}
        full_day_energy = {}
        stage_candidates = {}
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN")
            current_revision = self._revision(connection)
            rows = connection.execute("""
                SELECT samples.reporting_day, samples.metric, samples.value, samples.device_id,
                    devices.provider, samples.sequence, samples.revision, samples.updated_at, coverage.value
                FROM health_daily_snapshots AS samples JOIN health_devices AS devices USING (device_id)
                LEFT JOIN health_daily_snapshots AS coverage ON samples.metric = ?
                    AND coverage.device_id = samples.device_id AND coverage.timezone = samples.timezone
                    AND coverage.reporting_day = samples.reporting_day AND coverage.metric = ?
                    AND coverage.revision = samples.revision AND coverage.sequence = samples.sequence
                WHERE samples.timezone = ? AND samples.reporting_day BETWEEN ? AND ?
                    AND (? IS NULL OR samples.device_id = ?)
                    AND samples.metric <> ? AND (samples.metric <> ? OR coverage.value IS NOT NULL)
                ORDER BY samples.reporting_day, samples.metric
            """, (TOTAL_ENERGY_VALUE, TOTAL_ENERGY_COVERAGE, zone, start_date.isoformat(), end_date.isoformat(),
                  device_id, device_id, TOTAL_ENERGY_COVERAGE, TOTAL_ENERGY_VALUE))
            for day, metric, value, source_id, provider, sequence, revision, updated_at, coverage in rows:
                rank = (value is None, device_rank.get(source_id, len(device_rank)),
                        provider_rank.get(provider, len(provider_rank)), -(coverage or 0), -revision, source_id)
                observation = {
                    "value": value, "deviceId": source_id, "provider": provider, "sequence": sequence,
                    "revision": revision, "updatedAt": updated_at,
                }
                if metric in SLEEP_STAGE_FIELDS:
                    stage_candidates.setdefault((day, rank), {})[metric] = observation
                    continue
                if coverage is not None:
                    observation.update(_coverage_details(day, self.reporting_zone, coverage))
                    if (provider == "health-connect" and value is not None and coverage == observation["reportingDaySeconds"]
                            and (day not in full_day_energy or rank < full_day_energy[day][0])):
                        full_day_energy[day] = rank, observation
                key = (day, metric)
                if key not in preferred or rank < preferred[key][0]:
                    preferred[key] = rank, observation
        stage_winners = {}
        for (day, rank), observations in stage_candidates.items():
            if observations.keys() == SLEEP_STAGE_FIELDS and (day not in stage_winners or rank < stage_winners[day][0]):
                stage_winners[day] = rank, observations
        days = {}
        for (day, metric), (_, observation) in preferred.items():
            if (metric == TOTAL_ENERGY_VALUE and observation["coverageSeconds"] < observation["reportingDaySeconds"]
                    and day in full_day_energy):
                # Daily details keep the preferred reading. A weekly average can use a measured full day.
                observation = {**observation, "fullDayFallback": full_day_energy[day][1]}
            days.setdefault(day, {})[metric] = observation
        for day, (_, observations) in stage_winners.items():
            days.setdefault(day, {}).update(observations)
        return {"revision": current_revision, "timezone": zone, "days": days}
