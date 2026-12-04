from contextlib import closing, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))

from manage import backup, restore
from routine_store import RoutineStore
from shared_server import LogStore


DAY = "2026-02-14"
PRIVATE_MARKER = "private fixture text"


class SnapshotVerificationTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.journal = self.directory / "live.sqlite3"
        self.log = LogStore(self.journal)
        self.snapshot = self.directory / "off volume ü # snapshot.sqlite3"

    def verify(self, path):
        # A standalone check must ignore the installed journal and not try to create its parent.
        configured = self.directory / "absent-data-directory" / "live.sqlite3"
        process = subprocess.run(
            [sys.executable, "-B", str(APP / "manage.py"), "verify-backup", str(path)],
            capture_output=True, text=True, timeout=15, check=False,
            env={**os.environ, "FITNESSLOG_DB": str(configured)},
        )
        self.assertFalse(configured.parent.exists())
        self.assertNotIn(PRIVATE_MARKER, process.stdout + process.stderr)
        return process

    def create_archive(self):
        with redirect_stdout(io.StringIO()):
            backup(self.journal, self.snapshot)
        return self.snapshot

    def set_journal_json(self, serialized, revision=2):
        with closing(self.log.connect()) as connection, connection:
            connection.execute("UPDATE fitness_log SET revision = ?, records = ? WHERE id = 1",
                               (revision, serialized))

    def test_verifies_read_only_copy_and_preserves_legacy_bytes(self):
        # Archived metadata and exercise IDs are opaque and can outlive their catalog entry.
        records = {
            DAY: {"workouts": {"monday": {"archived-media-variant": [{"reps": 8, "resistance": "bodyweight"}]}},
                  "historicalExtra": {"note": PRIVATE_MARKER, "estimate": 1.5}},
            "2026-02-13": {"notes": "earlier record", "health": None, "workouts": None},
        }
        serialized = json.dumps(records, indent=2)
        self.set_journal_json(serialized, 9_007_199_254_740_991)
        with closing(self.log.connect()) as connection, connection:
            connection.execute("UPDATE health_sync SET last_sync = ?, days_updated = 2 WHERE id = 1",
                               ("2026-02-14T06:00:00Z",))
        snapshot = self.create_archive()
        snapshot.chmod(0o400)
        self.addCleanup(snapshot.chmod, 0o600)
        self.directory.chmod(0o500)
        self.addCleanup(self.directory.chmod, 0o700)
        contents = snapshot.read_bytes()
        names = set(self.directory.iterdir())
        properties = snapshot.stat()
        result = self.verify(snapshot)
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (0, "Fitness Log snapshot passed verification.\n", ""))
        self.assertEqual(set(self.directory.iterdir()), names)
        self.assertEqual(snapshot.stat().st_mtime_ns, properties.st_mtime_ns)
        self.assertEqual(snapshot.stat().st_mode, properties.st_mode)
        self.assertEqual(snapshot.read_bytes(), contents)

        self.directory.chmod(0o700)
        restored = self.directory / "recovered.sqlite3"
        with snapshot.open("rb") as source, redirect_stdout(io.StringIO()):
            restore(restored, source)
        with closing(sqlite3.connect(restored)) as connection:
            self.assertEqual(connection.execute("SELECT revision, records FROM fitness_log").fetchone(),
                             (9_007_199_254_740_991, serialized))
            self.assertEqual(connection.execute("SELECT last_sync, days_updated FROM health_sync").fetchone(),
                             ("2026-02-14T06:00:00Z", 2))
            self.assertIsNone(connection.execute(
                "SELECT name FROM sqlite_schema WHERE name = 'fitness_routines'",
            ).fetchone())
        self.assertEqual(LogStore(restored).read()["records"], records)

    def test_accepts_current_plan_and_scoped_legacy_installations(self):
        plan = RoutineStore(self.journal)
        exercise = {"id": "early-exercise", "name": "Early exercise", "equipmentGroup": "bodyweight",
                    "difficulty": "unknown"}
        saved = plan.write({
            "revision": 0, "customExercises": [exercise],
            "routines": [{"id": "warm-up", "name": "Warm-up",
                          "exercises": [{"exerciseId": "early-exercise", "sets": 1, "reps": 4}]}],
            "schedule": {"monday": "warm-up"},
            "programs": [{"id": "strength", "name": "Strength", "weeks": [{"monday": "warm-up"}]}],
            "activeProgram": {"programId": "strength", "startDate": "2026-02-16"},
            "rotation": {"id": "rotation", "startDate": DAY, "routineIds": ["warm-up"]},
            "dateOverrides": {DAY: None},
        })
        self.assertEqual(plan.read(), saved)
        # Unrecognized metadata and a missing optional Health table may be carried forward.
        with closing(self.log.connect()) as connection, connection:
            revision, serialized = connection.execute("SELECT revision, content FROM fitness_routines").fetchone()
            future_metadata = {**json.loads(serialized), "historicalExtra": ["kept", 1.25]}
            content = json.dumps(future_metadata, indent=2)
            connection.execute("UPDATE fitness_routines SET content = ? WHERE id = 1", (content,))
            connection.execute("DROP TABLE health_sync")
        snapshot = self.create_archive()
        self.assertEqual(self.verify(snapshot).returncode, 0)
        restored = self.directory / "restored.sqlite3"
        with snapshot.open("rb") as source, redirect_stdout(io.StringIO()):
            restore(restored, source)
        self.assertEqual(RoutineStore(restored).read(), {"revision": revision, **future_metadata})
        self.assertEqual(LogStore(restored).health_status(), {"lastSync": None, "daysUpdated": 0})

    def assert_rejected(self, contents, *, message=None):
        self.snapshot.write_bytes(contents)
        self.addCleanup(self.snapshot.unlink, missing_ok=True)
        result = self.verify(self.snapshot)
        self.assertEqual(result.returncode, 1, (result.stdout, result.stderr))
        self.assertEqual(result.stdout, "")
        self.assertNotIn("Traceback", result.stderr)
        if message:
            self.assertIn(message, result.stderr)
        new_database = self.directory / "should-not-exist.sqlite3"
        before = set(self.directory.iterdir())
        with self.assertRaises((ValueError, sqlite3.DatabaseError)):
            restore(new_database, io.BytesIO(contents))
        self.assertEqual(set(self.directory.iterdir()), before)
        # Even a failed validation must preserve a valid existing destination.
        digest = hashlib.sha256(self.journal.read_bytes()).digest()
        with self.assertRaisesRegex(ValueError, "existing database"):
            restore(self.journal, io.BytesIO(contents))
        self.assertEqual(hashlib.sha256(self.journal.read_bytes()).digest(), digest)

    def test_rejects_non_sqlite_truncated_unrelated_and_incomplete_schema(self):
        unrelated = self.directory / "unrelated.sqlite3"
        with closing(sqlite3.connect(unrelated)) as connection, connection:
            connection.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
        incomplete = self.directory / "incomplete.sqlite3"
        with closing(sqlite3.connect(incomplete)) as connection, connection:
            connection.execute("CREATE TABLE fitness_log (id INTEGER PRIMARY KEY)")
            connection.execute("INSERT INTO fitness_log VALUES (1)")
        disguised = self.directory / "disguised.sqlite3"
        with closing(sqlite3.connect(disguised)) as connection, connection:
            connection.execute("CREATE VIEW fitness_log AS SELECT 1 AS id, 0 AS revision, '{}' AS records")
        for label, contents in (
            ("non-SQLite", PRIVATE_MARKER.encode()), ("truncated", self.journal.read_bytes()[:512]),
            ("unrelated", unrelated.read_bytes()), ("missing columns", incomplete.read_bytes()),
            ("view", disguised.read_bytes()),
        ):
            with self.subTest(label=label):
                self.assert_rejected(contents)

    def test_requires_id_primary_keys_for_the_checked_tables(self):
        RoutineStore(self.journal)
        for table in ("fitness_log", "fitness_routines", "health_sync"):
            with self.subTest(table=table), closing(self.log.connect()) as connection:
                # CREATE TABLE AS preserves the readable columns and row but loses the key.
                check = self.directory / f"no-key-{table}.sqlite3"
                with closing(sqlite3.connect(check)) as copied, copied:
                    connection.backup(copied)
                    copied.execute(f"ALTER TABLE {table} RENAME TO original")
                    copied.execute(f"CREATE TABLE {table} AS SELECT * FROM original")
                    copied.execute("DROP TABLE original")
                self.assert_rejected(check.read_bytes(), message="id as its primary key")

    def test_rejects_structural_journal_errors_and_nonfinite_numbers(self):
        valid = f'{{"{DAY}": {{"notes": "{PRIVATE_MARKER}"}}}}'
        for label, serialized, revision in (
            ("incomplete JSON", "{", 4), ("list instead of map", "[]", 4),
            ("non-object day", f'{{"{DAY}": []}}', 4), ("invalid date", '{"2026-02-30": {}}', 4),
            ("wrong Health shape", f'{{"{DAY}": {{"health": []}}}}', 4),
            ("wrong set shape", f'{{"{DAY}": {{"workouts": {{"monday": {{"exercise": [1]}}}}}}}}', 4),
            ("unsafe revision", valid, 9_007_199_254_740_992),
            ("negative revision", valid, -1), ("non-integer revision", valid, 2.5),
            ("not a number", f'{{"{DAY}": {{"historicalExtra": [NaN]}}}}', 4),
            ("positive infinity", f'{{"{DAY}": {{"historicalExtra": Infinity}}}}', 4),
            ("negative infinity", f'{{"{DAY}": {{"historicalExtra": -Infinity}}}}', 4),
            ("exponent overflow", f'{{"{DAY}": {{"historicalExtra": 1e1000}}}}', 4),
            ("integer overflow", f'{{"{DAY}": {{"historicalExtra": {"9" * 400}}}}}', 4),
        ):
            with self.subTest(label=label):
                self.set_journal_json(serialized, revision)
                self.assert_rejected(self.journal.read_bytes())

    def test_rejects_malformed_plan_or_health_schema(self):
        RoutineStore(self.journal)
        with closing(self.log.connect()) as connection, connection:
            serialized, = connection.execute("SELECT content FROM fitness_routines").fetchone()
        for label, plan, revision in (
            ("bad JSON", "{", 1), ("list instead of plan", "[]", 1),
            ("partial plan", '{"routines": []}', 1),
            ("invalid exercise list", '{"routines": [{"id":"early", "name":"Early", "exercises":{}}],'
             '"schedule":{}, "customExercises":[]}', 1),
            ("unsafe revision", serialized, 9_007_199_254_740_992),
            ("shadowed revision", serialized.replace("{", '{"revision":0,', 1), 1),
            ("nonfinite program metadata", serialized.replace("{", '{"historicalExtra":[1e1000],', 1), 1),
        ):
            with self.subTest(label=label):
                with closing(self.log.connect()) as connection, connection:
                    connection.execute("UPDATE fitness_routines SET revision = ?, content = ? WHERE id = 1",
                                       (revision, plan))
                self.assert_rejected(self.journal.read_bytes())
        with closing(self.log.connect()) as connection, connection:
            connection.execute("UPDATE fitness_routines SET revision = 0, content = ?", (serialized,))
            connection.execute("DELETE FROM health_sync")
        self.assert_rejected(self.journal.read_bytes())

    def test_backup_cannot_publish_or_overwrite_when_validation_fails(self):
        archive = self.create_archive()
        old_bytes = archive.read_bytes()
        self.set_journal_json(f'{{"{DAY}": {{"historicalExtra": [NaN]}}}}')
        corrupt_copy = self.directory / "rejected-backup.sqlite3"
        old_names = set(self.directory.iterdir())
        with self.assertRaisesRegex(ValueError, "invalid JSON or a non-finite number"):
            backup(self.journal, corrupt_copy)
        self.assertEqual(set(self.directory.iterdir()), old_names)
        with self.assertRaisesRegex(ValueError, "destination already exists"):
            backup(self.journal, archive)
        self.assertEqual(archive.read_bytes(), old_bytes)

    def test_rejects_live_wal_but_can_verify_its_consistent_backup(self):
        with closing(self.log.connect()) as connection:
            self.assertEqual(connection.execute("PRAGMA journal_mode = WAL").fetchone(), ("wal",))
            with connection:
                connection.execute("UPDATE fitness_log SET revision = 3 WHERE id = 1")
            wal = self.journal.with_name(self.journal.name + "-wal")
            before = wal.read_bytes()
            result = self.verify(self.journal)
            self.assertEqual(result.returncode, 1)
            self.assertIn("standalone snapshot", result.stderr)
            self.assertEqual(wal.read_bytes(), before)
            self.assertEqual(self.verify(self.create_archive()).returncode, 0)

    def test_backup_publishes_only_after_completed_validation(self):
        published = self.directory / "concurrent.sqlite3"

        def place_concurrent_destination(_staging, destination):
            destination.write_bytes(b"other operator's file")
            raise FileExistsError

        with patch("manage.os.link", side_effect=place_concurrent_destination):
            with self.assertRaises(FileExistsError):
                backup(self.journal, published)
        self.assertEqual(published.read_bytes(), b"other operator's file")
        self.assertFalse(list(self.directory.glob(".fitnesslog-*")))


if __name__ == "__main__":
    unittest.main()
