"""Exercise the local health-device commands against disposable databases."""

from datetime import date
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
from health_store import HealthAuthError, HealthStore, new_credential
from manage import issue_health_device_token
from shared_server import LogStore


class HealthOperatorTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.database = self.directory / "fitness.sqlite3"

    def manage(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(APP / "manage.py"), *map(str, args)],
            env={"FITNESSLOG_DB": str(self.database), "FITNESSLOG_TIMEZONE": "UTC"},
            text=True,
            capture_output=True,
            check=False,
        )

    def device_key(self, result, destination):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(stat.S_IMODE(destination.stat().st_mode), 0o600)
        lines = destination.read_text(encoding="ascii").splitlines()
        self.assertEqual(len(lines), 1)
        token = lines[0]
        self.assertFalse(token in result.stdout + result.stderr, "The device key leaked to command output.")
        return token

    def test_pair_rotate_and_revoke_with_exclusive_private_files(self):
        initial_file = self.directory / "first-token"
        paired = self.manage("pair-health-device", "healthkit", initial_file)
        initial_token = self.device_key(paired, initial_file)
        device_id = paired.stdout.splitlines()[0].removeprefix("Device ID: ")
        store = HealthStore(LogStore(self.database).connect, ZoneInfo("UTC"))
        sample_day = date(2024, 1, 2)

        def ingest(token, sequence, steps):
            return store.ingest(token, f"synthetic-daily-batch-{sequence}", {
                "sequence": sequence,
                "timezone": "UTC",
                "days": {sample_day.isoformat(): {"steps": steps}},
            })

        ingest(initial_token, 1, 42)
        blocked = self.manage("rotate-health-device", device_id, initial_file)
        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn("already exists", blocked.stderr)
        self.assertFalse(initial_token in blocked.stdout + blocked.stderr)
        self.assertTrue(initial_file.read_text(encoding="ascii") == initial_token + "\n")
        ingest(initial_token, 2, 43)

        replacement_file = self.directory / "replacement-token"
        rotated = self.manage("rotate-health-device", device_id, replacement_file)
        replacement_token = self.device_key(rotated, replacement_file)
        self.assertIn(f"Device ID: {device_id}", rotated.stdout)
        with self.assertRaises(HealthAuthError):
            ingest(initial_token, 3, 44)
        ingest(replacement_token, 3, 45)

        revoked = self.manage("revoke-health-device", device_id)
        self.assertEqual(revoked.returncode, 0, revoked.stderr)
        with self.assertRaises(HealthAuthError):
            ingest(replacement_token, 4, 46)
        summary = store.read_daily(sample_day, sample_day)["days"][sample_day.isoformat()]["steps"]
        self.assertEqual((summary["value"], summary["deviceId"], summary["provider"]), (45, device_id, "healthkit"))

    def test_failed_issue_cleans_up_only_the_file_it_published(self):
        destination = self.directory / "one-time-token"
        credential = new_credential("synthetic-device-id")

        def failed_commit(identifier, *, publish):
            publish(credential)
            raise sqlite3.OperationalError("synthetic commit failure")

        with self.assertRaises(sqlite3.OperationalError):
            issue_health_device_token(destination, failed_commit, credential.device_id)
        self.assertEqual(list(self.directory.iterdir()), [])

        def replaced_before_failure(identifier, *, publish):
            publish(credential)
            destination.unlink()
            destination.write_text("Replacement file", encoding="ascii")
            raise sqlite3.OperationalError("synthetic commit failure")

        with self.assertRaises(sqlite3.OperationalError):
            issue_health_device_token(destination, replaced_before_failure, credential.device_id)
        self.assertEqual(destination.read_text(encoding="ascii"), "Replacement file")
        self.assertEqual(list(self.directory.iterdir()), [destination])

    def test_device_id_with_leading_hyphen_can_be_managed(self):
        device_id = "-" + "b" * 21
        store = HealthStore(LogStore(self.database).connect, ZoneInfo("UTC"))
        with patch("health_store.secrets.token_urlsafe", side_effect=[device_id, "c" * 43]):
            enrolled = store.register_device("healthkit")
        self.assertEqual(enrolled.device_id, device_id)
        destination = self.directory / "replacement-token"
        rotated = self.manage("rotate-health-device", device_id, destination)
        self.device_key(rotated, destination)
        revoked = self.manage("revoke-health-device", device_id)
        self.assertEqual(revoked.returncode, 0, revoked.stderr)

    def test_file_appearing_during_rotation_preserves_old_key(self):
        destination = self.directory / "existing-token"
        store = HealthStore(LogStore(self.database).connect, ZoneInfo("UTC"))
        enrolled = store.register_device("health-connect")

        def rotate(identifier, *, publish):
            def file_appeared(credential):
                destination.write_text("Already claimed", encoding="ascii")
                publish(credential)

            return store.rotate_device(identifier, publish=file_appeared)

        with self.assertRaisesRegex(ValueError, "already exists"):
            issue_health_device_token(destination, rotate, enrolled.device_id)
        self.assertEqual(destination.read_text(encoding="ascii"), "Already claimed")
        self.assertEqual(
            store.ingest(enrolled.token, "synthetic-daily-batch-1", {
                "sequence": 1,
                "timezone": "UTC",
                "days": {"2024-01-02": {"steps": 42}},
            })["sequence"],
            1,
        )


if __name__ == "__main__":
    unittest.main()
