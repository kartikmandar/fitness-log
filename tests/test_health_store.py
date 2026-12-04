"""Exercise the native health ingest store with synthetic records only."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from health_store import HealthAuthError, HealthConflict, HealthStore, SLEEP_STAGE_FIELDS
from shared_server import LogStore


SAMPLE_DATE = date(2026, 2, 25)
SAMPLE_DAY = SAMPLE_DATE.isoformat()


def batch(sequence, metrics, *, day=SAMPLE_DAY, timezone="UTC"):
    return {"sequence": sequence, "timezone": timezone, "days": {day: metrics}}


def key(index):
    return f"test-batch-key-{index:04d}"


def sleep_stages(*, light=150, deep=72, rem=104, awake=0):
    return {"sleepLightMinutes": light, "sleepDeepMinutes": deep, "sleepRemMinutes": rem, "sleepAwakeMinutes": awake}


class HealthStoreTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.journal = LogStore(Path(directory.name) / "fitness.sqlite3")
        self.now = datetime(2026, 2, 26, 12, 0, tzinfo=UTC)
        self.zone = ZoneInfo("UTC")
        self.store = HealthStore(self.journal.connect, self.zone, clock=lambda: self.now)
        self.apple = self.store.register_device("healthkit")

    def metrics(self, **filters):
        return self.store.read_daily(SAMPLE_DATE, SAMPLE_DATE, **filters)["days"][SAMPLE_DAY]

    def test_removal_covers_previous_zones_and_preserves_receipts_and_other_devices(self):
        android = self.store.register_device("health-connect")
        self.store.ingest(android.token, key(1), batch(1, {"health": {
            "weightKg": 74, "totalEnergyKcal": 1500, "totalEnergyCoverageSeconds": 86400,
        }}))
        first = self.store.ingest(self.apple.token, key(1), batch(1, {"steps": 101, "health": {"weightKg": 80}}))
        older_day = SAMPLE_DATE - timedelta(days=1)
        older = HealthStore(self.journal.connect, ZoneInfo("Europe/Rome"), clock=lambda: self.now)
        last = older.ingest(self.apple.token, key(2), batch(2, {"sleepMinutes": 420, "health": {"waistCm": None}},
                                                           day=older_day.isoformat(), timezone="Europe/Rome"))
        device_id = self.apple.device_id

        def owner(connection):
            self.assertTrue(connection.in_transaction)

        with self.assertRaisesRegex(ValueError, "Revoke"):
            self.store.remove_readings(device_id, require_owner=owner)
        self.assertTrue(self.store.revoke_device(device_id))
        before = self.store.read_daily(older_day, SAMPLE_DATE)
        sibling = self.store.read_daily(older_day, SAMPLE_DATE, device_id=android.device_id)["days"]
        preview = self.store.preview_readings_removal(device_id, require_owner=owner)
        self.assertEqual(preview, {"deviceId": device_id, "provider": "healthkit", "dates": 2, "metrics": 3,
                                   "firstDate": older_day.isoformat(), "lastDate": SAMPLE_DAY, "hasReadings": True})
        self.assertEqual(self.store.read_daily(older_day, SAMPLE_DATE), before)
        self.assertEqual(self.metrics()["weightKg"]["value"], 80)

        def expired(connection):
            owner(connection)
            raise PermissionError("Session ended")

        with self.assertRaisesRegex(PermissionError, "Session ended"):
            self.store.remove_readings(device_id, require_owner=expired)
        self.assertEqual(self.store.read_daily(older_day, SAMPLE_DATE), before)

        barrier = Barrier(2)

        def remove(_index):
            barrier.wait(timeout=4)
            return self.store.remove_readings(device_id, require_owner=owner)

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(remove, range(2)))
        self.assertEqual(results, [{"removed": True, "revision": before["revision"] + 1}] * 2)
        self.assertEqual(self.store.read_daily(older_day, SAMPLE_DATE)["days"], sibling)
        self.assertEqual(older.device_coverage(device_id)["periods"], [])
        self.assertEqual(self.store.preview_readings_removal(device_id, require_owner=owner), {
            **preview, "hasReadings": False, "dates": 0, "metrics": 0, "firstDate": None, "lastDate": None,
        })
        device = next(row for row in self.store.list_devices() if row["deviceId"] == device_id)
        self.assertEqual(device["lastSync"], last["lastSync"])
        self.assertFalse(device["hasReadings"])
        self.assertIsNotNone(device["revokedAt"])
        with closing(self.journal.connect()) as connection:
            self.assertEqual(connection.execute("""
                SELECT sequence, revision FROM health_ingest_receipts WHERE device_id = ? ORDER BY sequence
            """, (device_id,)).fetchall(), [(1, first["revision"]), (2, last["revision"])])
        with self.assertRaises(HealthAuthError):
            self.store.ingest(self.apple.token, key(1), batch(1, {"steps": 101, "health": {"weightKg": 80}}))

    def test_removal_can_clear_tombstones_without_counting_them_as_readings(self):
        device_id = self.apple.device_id
        self.store.ingest(self.apple.token, key(1), batch(1, {"health": {"weightKg": None}}))
        self.assertTrue(self.store.revoke_device(device_id))

        def owner(connection):
            self.assertTrue(connection.in_transaction)

        preview = self.store.preview_readings_removal(device_id, require_owner=owner)
        self.assertEqual((preview["dates"], preview["metrics"], preview["hasReadings"]), (0, 0, True))
        self.assertEqual(self.store.remove_readings(device_id, require_owner=owner), {"removed": True, "revision": 2})
        self.assertEqual(self.store.read_daily(SAMPLE_DATE, SAMPLE_DATE)["days"], {})

    def test_numeric_health_values_round_at_four_places_and_keep_explicit_zero(self):
        android = self.store.register_device("health-connect")
        self.store.ingest(android.token, key(1), batch(1, {"health": {
            "proteinG": 0.000049, "sugarG": 0.00005, "fiberG": 0,
        }}))
        measurements = self.metrics()
        self.assertEqual({field: row["value"] for field, row in measurements.items()}, {
            "proteinG": 0, "sugarG": 0.0001, "fiberG": 0,
        })

    def test_exact_retry_replays_the_receipt_even_after_a_newer_batch(self):
        first = batch(1, {"steps": 100, "sleepMinutes": 410})
        receipt = self.store.ingest(self.apple.token, key(1), first)
        self.assertEqual(receipt["sequence"], 1)
        self.assertEqual(receipt["daysUpdated"], 1)
        self.now = datetime(2026, 2, 27, 8, 0, tzinfo=UTC)
        second_receipt = self.store.ingest(self.apple.token, key(2), batch(2, {"steps": 200}))
        reordered = batch(1, {"sleepMinutes": 410, "steps": 100})
        self.assertEqual(self.store.ingest(self.apple.token, key(1), reordered), receipt)
        page = self.store.read_daily(SAMPLE_DATE, SAMPLE_DATE)
        self.assertGreater(second_receipt["revision"], receipt["revision"])
        self.assertEqual(page["revision"], second_receipt["revision"])
        self.assertEqual(page["days"][SAMPLE_DAY]["steps"]["value"], 200)
        self.assertEqual(page["days"][SAMPLE_DAY]["sleepMinutes"]["value"], 410)

    def test_recomputed_apple_workouts_keep_the_original_receipt_and_sparse_values(self):
        earlier = SAMPLE_DATE - timedelta(days=1)
        dates = (earlier, SAMPLE_DATE)
        initial = batch(1, {"steps": 3500, "sleepMinutes": 420, "health": {
            "workoutMinutes": 60, "workoutCount": 2, "weightKg": 76,
        }})
        initial["days"][earlier.isoformat()] = {"health": {"workoutMinutes": 20, "workoutCount": 1}}
        saved_body = json.dumps(initial).encode("utf-8")
        original = self.store.ingest(self.apple.token, key(1), json.loads(saved_body))
        self.assertEqual((original["sequence"], original["daysUpdated"]), (1, 2))

        other_apple = self.store.register_device("healthkit")
        self.store.ingest(other_apple.token, key(1), batch(1, {"health": {
            "workoutMinutes": 45, "workoutCount": 1,
        }}))
        other_before = self.metrics(device_id=other_apple.device_id)
        before = self.store.read_daily(*dates, device_id=self.apple.device_id)
        self.now += timedelta(hours=1)
        self.assertEqual(self.store.ingest(self.apple.token, key(1), json.loads(saved_body)), original)
        self.assertEqual(self.store.read_daily(*dates, device_id=self.apple.device_id), before)

        corrected = {"workoutMinutes": 30, "workoutCount": 1}
        corrected_receipt = self.store.ingest(self.apple.token, key(2), batch(2, {"health": corrected}))
        self.assertEqual((corrected_receipt["sequence"], corrected_receipt["daysUpdated"]), (2, 1))
        self.assertGreater(corrected_receipt["revision"], before["revision"])

        changed_retry = json.loads(saved_body)
        changed_retry["days"][SAMPLE_DAY]["health"].update(corrected)
        with self.assertRaises(HealthConflict):
            self.store.ingest(self.apple.token, key(1), changed_retry)
        with self.assertRaises(HealthConflict):
            self.store.ingest(self.apple.token, key(3), json.loads(saved_body))
        self.assertEqual(self.store.ingest(self.apple.token, key(1), json.loads(saved_body)), original)

        expected_day = dict(before["days"][SAMPLE_DAY])
        for metric, value in corrected.items():
            expected_day[metric] = {
                **expected_day[metric],
                "value": value,
                "sequence": 2,
                "revision": corrected_receipt["revision"],
                "updatedAt": corrected_receipt["lastSync"],
            }
        final = self.store.read_daily(*dates, device_id=self.apple.device_id)
        self.assertEqual(final["revision"], corrected_receipt["revision"])
        self.assertEqual(final["days"], {**before["days"], SAMPLE_DAY: expected_day})
        self.assertEqual(self.metrics(device_id=other_apple.device_id), other_before)

    def test_stale_gapped_or_reused_batch_identity_cannot_write(self):
        self.store.ingest(self.apple.token, key(1), batch(1, {"steps": 100}))
        for idempotency_key, request in (
            (key(1), batch(1, {"steps": 200})),
            (key(2), batch(1, {"steps": 200})),
            (key(1), batch(2, {"steps": 300})),
            (key(3), batch(3, {"steps": 400})),
        ):
            with self.subTest(idempotency_key=idempotency_key, request=request), self.assertRaises(HealthConflict):
                self.store.ingest(self.apple.token, idempotency_key, request)
        self.assertEqual(self.metrics()["steps"]["value"], 100)
        self.store.ingest(self.apple.token, key(2), batch(2, {"steps": 500}))
        self.assertEqual(self.metrics()["steps"]["value"], 500)

    def test_null_corrects_one_source_while_omitted_values_persist(self):
        initial = batch(1, {"steps": 321, "sleepMinutes": 402, "health": {"weightKg": 70.0}})
        self.store.ingest(self.apple.token, key(1), initial)
        receipt = self.store.ingest(
            self.apple.token, key(2), batch(2, {"steps": 0, "health": {"weightKg": None}}),
        )
        measurements = self.metrics(device_id=self.apple.device_id)
        self.assertEqual(measurements["steps"]["value"], 0)
        self.assertEqual(measurements["sleepMinutes"]["value"], 402)
        self.assertEqual(measurements["sleepMinutes"]["sequence"], 1)
        self.assertEqual(measurements["weightKg"], {
            "value": None,
            "deviceId": self.apple.device_id,
            "provider": "healthkit",
            "sequence": 2,
            "revision": receipt["revision"],
            "updatedAt": receipt["lastSync"],
        })
        self.store.ingest(self.apple.token, key(1), initial)
        self.assertIsNone(self.metrics(device_id=self.apple.device_id)["weightKg"]["value"])

    def test_apple_history_omission_preserves_steps_on_the_access_boundary_date(self):
        boundary_date = SAMPLE_DATE - timedelta(days=1)
        boundary_day = boundary_date.isoformat()
        original = self.store.ingest(
            self.apple.token, key(1), batch(1, {"steps": 3000, "sleepMinutes": 400}, day=boundary_day),
        )

        updates = batch(2, {"steps": 0})
        # A partial Steps window omits that metric. Sleep has its own read permission.
        updates["days"][boundary_day] = {"sleepMinutes": 430}
        receipt = self.store.ingest(self.apple.token, key(2), updates)

        days = self.store.read_daily(boundary_date, SAMPLE_DATE, device_id=self.apple.device_id)["days"]
        self.assertEqual((receipt["sequence"], receipt["daysUpdated"]), (2, 2))
        self.assertEqual(days[boundary_day]["steps"], {
            "value": 3000,
            "deviceId": self.apple.device_id,
            "provider": "healthkit",
            "sequence": 1,
            "revision": original["revision"],
            "updatedAt": original["lastSync"],
        })
        self.assertEqual(days[boundary_day]["sleepMinutes"]["value"], 430)
        self.assertEqual(days[boundary_day]["sleepMinutes"]["sequence"], 2)
        self.assertEqual(days[SAMPLE_DAY]["steps"]["value"], 0)
        self.assertEqual(days[SAMPLE_DAY]["steps"]["sequence"], 2)

    def test_provider_and_device_preference_select_a_single_value(self):
        android = self.store.register_device("health-connect")
        alternate_apple = self.store.register_device("healthkit")
        self.store.ingest(self.apple.token, key(1), batch(1, {"steps": 100, "sleepMinutes": 420}))
        self.store.ingest(android.token, key(1), batch(1, {"steps": 125}))
        self.store.ingest(alternate_apple.token, key(1), batch(1, {"steps": 150}))
        selected = self.metrics(preferred_providers=("health-connect", "healthkit"))
        self.assertEqual(selected["steps"]["value"], 125)
        self.assertEqual(selected["steps"]["provider"], "health-connect")
        self.assertEqual(selected["sleepMinutes"]["value"], 420)
        selected = self.metrics(preferred_devices=(self.apple.device_id, alternate_apple.device_id))
        self.assertEqual(selected["steps"]["value"], 100)
        self.assertEqual(selected["steps"]["deviceId"], self.apple.device_id)

        self.store.ingest(self.apple.token, key(2), batch(2, {"steps": None}))
        selected = self.metrics(preferred_devices=(self.apple.device_id, alternate_apple.device_id))
        self.assertEqual(selected["steps"]["value"], 150)
        self.assertIsNone(self.metrics(device_id=self.apple.device_id)["steps"]["value"])

    def test_import_never_updates_journal_values_or_its_revision(self):
        manual = {SAMPLE_DAY: {"steps": 901, "notes": "Synthetic journal entry"}}
        journal_state = self.journal.write(manual, 0)
        self.store.ingest(self.apple.token, key(1), batch(1, {"steps": 1000}))
        self.assertEqual(self.journal.read(), journal_state)

        manual[SAMPLE_DAY]["steps"] = 902
        updated = self.journal.write(manual, journal_state["revision"])
        self.assertIsNotNone(updated)
        self.assertEqual(self.journal.read()["records"][SAMPLE_DAY]["steps"], 902)
        self.assertEqual(self.metrics()["steps"]["value"], 1000)

    def test_sleep_stages_are_complete_with_recorded_zero_and_independent_duration(self):
        readings = sleep_stages(light=950, deep=100, rem=400, awake=50)
        for invalid in (
            {"sleepLightMinutes": 42},
            {**readings, "sleepAwakeMinutes": None},
            {**readings, "sleepAwakeMinutes": False},
            {**readings, "sleepAwakeMinutes": 0.0},
            {**readings, "sleepAwakeMinutes": -1},
            {**readings, "sleepAwakeMinutes": 1501},
            {**readings, "sleepAwakeMinutes": 51},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.store.ingest(self.apple.token, key(1), batch(1, {"health": invalid}))

        group = sleep_stages(light=225)
        first = self.store.ingest(self.apple.token, key(1), batch(1, {"health": group, "sleepMinutes": 440}))
        self.store.ingest(self.apple.token, key(2), batch(2, {"sleepMinutes": 430}))
        measurements = self.metrics()
        self.assertEqual(measurements["sleepMinutes"]["value"], 430)
        for metric, minutes in group.items():
            self.assertEqual(measurements[metric]["value"], minutes)
            self.assertEqual(measurements[metric]["revision"], first["revision"])

    def test_sleep_stage_preferences_and_corrections_never_mix_sources(self):
        android = self.store.register_device("health-connect")
        apple_stages = sleep_stages(light=124, awake=15)
        android_stages = sleep_stages(light=450, awake=0)
        cleared = dict.fromkeys(SLEEP_STAGE_FIELDS)
        self.store.ingest(self.apple.token, key(1), batch(1, {"health": apple_stages, "sleepMinutes": 380}))
        self.store.ingest(android.token, key(1), batch(1, {"health": android_stages}))
        options = {"preferred_providers": ("healthkit",)}

        def verify(measurements, stages, source, sequence):
            self.assertEqual(set(measurements) & SLEEP_STAGE_FIELDS, stages.keys())
            self.assertEqual(
                {metric: (entry["value"], entry["deviceId"], entry["sequence"])
                 for metric, entry in measurements.items() if metric in SLEEP_STAGE_FIELDS},
                {metric: (value, source.device_id, sequence) for metric, value in stages.items()},
            )

        verify(self.metrics(), android_stages, android, 1)
        verify(self.metrics(**options), apple_stages, self.apple, 1)
        verify(self.metrics(preferred_devices=(android.device_id,), **options), android_stages, android, 1)
        self.store.ingest(self.apple.token, key(2), batch(2, {"health": cleared}))
        verify(self.metrics(**options), android_stages, android, 1)
        verify(self.metrics(device_id=self.apple.device_id), cleared, self.apple, 2)
        self.assertEqual(self.metrics()["sleepMinutes"]["value"], 380)

    def test_token_rotation_and_revocation_keep_the_same_device_and_sequence(self):
        first = batch(1, {"steps": 21})
        original_receipt = self.store.ingest(self.apple.token, key(1), first)
        rotated = self.store.rotate_device(self.apple.device_id)
        self.assertEqual(rotated.device_id, self.apple.device_id)
        self.assertNotEqual(rotated.token, self.apple.token)
        self.assertNotIn(rotated.token, repr(rotated))
        with self.assertRaises(HealthAuthError):
            self.store.ingest(self.apple.token, key(1), first)
        self.assertEqual(self.store.ingest(rotated.token, key(1), first), original_receipt)
        self.store.ingest(rotated.token, key(2), batch(2, {"steps": 22}))
        self.assertTrue(self.store.revoke_device(self.apple.device_id))
        with self.assertRaises(HealthAuthError):
            self.store.ingest(rotated.token, key(3), batch(3, {"steps": 23}))
        self.assertEqual(self.metrics()["steps"]["value"], 22)
        self.assertEqual(self.metrics()["steps"]["provider"], "healthkit")

    def test_validation_uses_reporting_date_and_does_not_consume_a_sequence(self):
        self.now = datetime(2026, 3, 9, 5, 30, tzinfo=UTC)
        los_angeles = "America/Los_Angeles"
        store = HealthStore(self.journal.connect, ZoneInfo(los_angeles), clock=lambda: self.now)
        for invalid in (
            batch(1, {"steps": 20}, day="2026-03-08"),
            batch(1, {"steps": 20}, day="2026-03-09", timezone=los_angeles),
            {"sequence": 1, "timezone": los_angeles, "days": {
                "2026-03-08": {"steps": 20}, "2026-03-07": {"health": {"weightKg": True}},
            }},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                store.ingest(self.apple.token, key(1), invalid)
        day = date(2026, 3, 8)
        self.assertEqual(store.read_daily(day, day)["days"], {})
        receipt = store.ingest(
            self.apple.token, key(1), batch(1, {"steps": 20}, day=day.isoformat(), timezone=los_angeles),
        )
        self.assertEqual(receipt["sequence"], 1)
        totals = store.read_daily(day, day)
        self.assertEqual(totals["timezone"], los_angeles)
        self.assertEqual(totals["days"][day.isoformat()]["steps"]["value"], 20)

    def test_concurrent_retries_commit_one_batch(self):
        ready = Barrier(2, timeout=5)
        payload = batch(1, {"steps": 2048})

        def ingest():
            ready.wait()
            return self.store.ingest(self.apple.token, key(1), payload)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(ingest)
            second = pool.submit(ingest)
            first_receipt = first.result(timeout=10)
            self.assertEqual(first_receipt, second.result(timeout=10))
        restart = HealthStore(self.journal.connect, self.zone, clock=lambda: self.now)
        self.assertEqual(restart.ingest(self.apple.token, key(1), payload), first_receipt)
        result = restart.read_daily(SAMPLE_DATE, SAMPLE_DATE)
        self.assertEqual(result["revision"], first_receipt["revision"])
        self.assertEqual(result["days"][SAMPLE_DAY]["steps"]["value"], 2048)


if __name__ == "__main__":
    unittest.main()
