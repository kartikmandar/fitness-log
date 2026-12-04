import json
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from migrate_legacy import compare, migrate
from routine_store import RoutineStore
from shared_server import ALL_WORKOUT_DAYS, LogStore, clean_records
from supplemental_store import SupplementalStore


class LegacyMigrationTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.directory = Path(scratch.name)
        self.source = self.directory / "legacy.sqlite"
        self.destination = self.directory / "current.sqlite"
        self.zone = ZoneInfo("Europe/Rome")
        legacy = LogStore(self.source)
        self.records = clean_records({
            "2026-03-29": {"steps": 0, "sleepMinutes": 432, "weight": 67.2,
                           "health": {"walkingHeartRateBpm": 93.25, "wristTempC": -0.75},
                           "proteinMeals": 2, "kneeNext": 0, "shoulderDuring": 3, "swelling": False,
                           "rehab": "both", "notes": "Synthetic after-workout note", "rideMinutes": 10,
                           "workouts": {"wednesday": {"single-arm-band-row": [
                               {"reps": 10, "resistance": "band-3", "setup": "one step back"},
                               {"reps": 9, "resistance": "band-2"},
                           ]}, "saturday": {"floor-push-up": [{"reps": 6, "resistance": "bodyweight"}]}}},
            "2026-03-31": {"produceMeals": 2},
        })
        with closing(legacy.connect()) as connection, connection:
            self.original_status = ("2026-04-01T04:50:00.000Z", 1)
            connection.execute("UPDATE health_sync SET last_sync = ?, days_updated = ?", self.original_status)
            # Noncanonical spacing and field order must survive the database copy.
            self.raw_rows = (12, json.dumps(self.records, indent=2))
            connection.execute("UPDATE fitness_log SET revision = ?, records = ?", self.raw_rows)

    def test_exact_clone_and_rome_plan(self):
        plan = {"revision": 0, "routines": [
            {"id": "training", "name": "Synthetic strength", "exercises": [
                {"exerciseId": "floor-push-up", "sets": 2, "reps": 6},
            ]},
            {"id": "morning-check", "name": "Synthetic morning check", "exercises": [
                {"exerciseId": "knee-warmup-slide", "sets": 1, "reps": 8},
            ]},
        ], "schedule": {"monday": "training"}, "customExercises": []}
        before = self.source.read_bytes()
        facts = migrate(self.source, self.destination, timezone=self.zone, plan=plan,
                        supplemental_routine_id="morning-check")
        self.assertEqual(self.source.read_bytes(), before)
        self.assertEqual(self.destination.stat().st_mode & 0o777, 0o600)
        self.assertEqual(facts, {"revision": 12, "journalDays": 2, "daysWithHealth": 1, "daysWithSteps": 1,
                                 "daysWithSleep": 1, "daysWithWorkouts": 1, "workoutSets": 3})
        self.assertEqual(compare(self.source, self.destination), facts)
        log = LogStore(self.destination)
        self.assertEqual(log.read(), {"revision": 12, "records": self.records})
        self.assertEqual(log.health_status(), dict(zip(("lastSync", "daysUpdated"), self.original_status)))
        routines = RoutineStore(self.destination)
        self.assertEqual(routines.read(), {**plan, "revision": 1})
        workouts = SupplementalStore(log.connect, routines.read_in_transaction, self.zone, {})
        schedule = workouts.read_schedule()
        self.assertEqual(schedule["routineId"], "morning-check")
        self.assertEqual(schedule["weekdays"], list(ALL_WORKOUT_DAYS))
        self.assertEqual(schedule["startDate"], workouts.today().isoformat())
        self.assertEqual(workouts.read_workout(schedule["startDate"])["routine"]["name"], "Synthetic morning check")

    def test_never_replaces_existing_file_or_link(self):
        self.destination.write_bytes(b"not a journal")
        with self.assertRaisesRegex(ValueError, "already exists"):
            migrate(self.source, self.destination, timezone=self.zone)
        self.assertEqual(self.destination.read_bytes(), b"not a journal")
        self.destination.unlink()
        self.destination.symlink_to(self.directory / "missing")
        with self.assertRaisesRegex(ValueError, "already exists"):
            migrate(self.source, self.destination, timezone=self.zone)
        self.assertTrue(self.destination.is_symlink())

    def test_refuses_silent_normalization_or_duplicate_keys(self):
        changed = json.loads(self.raw_rows[1])
        changed["2026-03-29"]["weight"] += 0.00001
        for raw, error in ((json.dumps(changed), "would change legacy journal"),
                           ('{"2026-03-29":{},"2026-03-29":{}}', "duplicate keys")):
            with self.subTest(error=error):
                with closing(sqlite3.connect(self.source)) as connection, connection:
                    connection.execute("UPDATE fitness_log SET records = ?", (raw,))
                with self.assertRaisesRegex(ValueError, error):
                    migrate(self.source, self.destination, timezone=self.zone)
                self.assertFalse(self.destination.exists())
                self.assertEqual(list(self.directory.iterdir()), [self.source])

    def test_refuses_unexpected_schema_or_failed_seed(self):
        with self.assertRaisesRegex(ValueError, "revision zero"):
            migrate(self.source, self.destination, timezone=self.zone, plan={"revision": 1})
        self.assertFalse(self.destination.exists())
        with closing(sqlite3.connect(self.source)) as connection, connection:
            connection.execute("CREATE TABLE additional_data (contents TEXT)")
        with self.assertRaisesRegex(ValueError, "original two tables"):
            migrate(self.source, self.destination, timezone=self.zone)
        self.assertFalse(self.destination.exists())

    def test_comparison_detects_revision_journal_bytes_and_health_status_changes(self):
        migrate(self.source, self.destination, timezone=self.zone)
        for statement in ("UPDATE fitness_log SET revision = 13", "UPDATE fitness_log SET records = '{}'",
                          "UPDATE health_sync SET days_updated = 2"):
            with self.subTest(statement=statement):
                with closing(sqlite3.connect(self.destination)) as connection, connection:
                    connection.execute("UPDATE fitness_log SET revision = ?, records = ?", self.raw_rows)
                    connection.execute("UPDATE health_sync SET last_sync = ?, days_updated = ?", self.original_status)
                    connection.execute(statement)
                with self.assertRaisesRegex(ValueError, "Health sync status changed"):
                    compare(self.source, self.destination)


if __name__ == "__main__":
    unittest.main()
