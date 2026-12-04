"""Verify that managed snapshots carry the independent supplemental log."""

from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlencode, urlsplit
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from manage import backup, restore
from portable import PortableApp
from routine_store import RoutineStore
from shared_server import LogStore


ORIGIN = "https://fitness.example.test:8443"
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
ROUTINE = {
    "id": "evening-mobility",
    "name": "Evening movement",
    "exercises": [
        {"exerciseId": "oedb-1312", "sets": 1, "reps": 5},
        {"exerciseId": "fitnesslog-forearm-side-plank", "sets": 1, "reps": 1, "durationSeconds": 25},
    ],
}
SCHEDULE_PATH = "/api/supplemental-schedule"
WORKOUT_PATH = "/api/supplemental-workout"


class SupplementalRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.today = datetime.now(timezone.utc).date()
        self.day = self.today.isoformat()
        self.day_path = f"{WORKOUT_PATH}?date={self.day}"
        self.slot = WEEKDAYS[self.today.weekday()]
        self.password = "synthetic-owner-before-recovery"
        self.recovery_password = "synthetic-owner-after-recovery"

    def create_app(self, database, password):
        path = self.root / (database.stem + "-password")
        path.write_text(password, encoding="ascii")
        return PortableApp({
            "FITNESSLOG_DB": str(database),
            "FITNESSLOG_PASSWORD_FILE": str(path),
            "FITNESSLOG_ORIGIN": ORIGIN,
            "FITNESSLOG_TIMEZONE": "UTC",
        })

    def request(self, app, path, *, status=200, cookie=None, payload=None):
        url = urlsplit(path)
        environ = {}
        setup_testing_defaults(environ)
        if path == "/login":
            method, body, content_type = "POST", urlencode({"password": payload}).encode(), "application/x-www-form-urlencoded"
        elif payload is not None:
            method, body, content_type = "PUT", json.dumps(payload).encode(), "application/json"
        else:
            method, body, content_type = "GET", b"", ""
        environ.update(
            REQUEST_METHOD=method,
            PATH_INFO=url.path,
            QUERY_STRING=url.query,
            HTTP_HOST=urlsplit(ORIGIN).netloc,
            CONTENT_LENGTH=str(len(body)),
            CONTENT_TYPE=content_type,
            **{"wsgi.input": BytesIO(body), "wsgi.url_scheme": "https"},
        )
        if cookie:
            environ["HTTP_COOKIE"] = cookie
        if body:
            environ["HTTP_ORIGIN"] = ORIGIN
        metadata = []
        reply = b"".join(app(environ, lambda code, headers: metadata.extend((int(code[:3]), dict(headers)))))
        code, headers = metadata
        self.assertEqual(code, status, reply)
        return headers["Set-Cookie"].split(";", 1)[0] if path == "/login" else json.loads(reply)

    def take_snapshot(self, source, recovered):
        snapshot = self.root / (source.stem + "-snapshot.sqlite3")
        backup(source, snapshot)
        with snapshot.open("rb") as source_file:
            restore(recovered, source_file)

    def seed_primary(self, source):
        journal = LogStore(source).write({
            self.day: {"workouts": {self.slot: {"oedb-1312": [{"reps": 9, "resistance": "bodyweight"}]}}},
        }, 0)
        plan = RoutineStore(source).write({
            "revision": 0, "routines": [ROUTINE], "schedule": {self.slot: ROUTINE["id"]}, "customExercises": [],
        })
        return journal, plan

    def test_supplemental_schedule_and_history_survive_independent_restore(self):
        source = self.root / "source.sqlite3"
        restored_db = self.root / "restored.sqlite3"
        journal, plan = self.seed_primary(source)
        app = self.create_app(source, self.password)
        cookie = self.request(app, "/login", status=303, payload=self.password)
        config = self.request(app, SCHEDULE_PATH, cookie=cookie, payload={
            "revision": 0, "routineId": ROUTINE["id"], "weekdays": WEEKDAYS,
        })
        pending = self.request(app, self.day_path, cookie=cookie)
        recorded = self.request(app, WORKOUT_PATH, cookie=cookie, payload={
            "date": self.day,
            "revision": pending["revision"],
            "scheduleRevision": pending["scheduleRevision"],
            "planRevision": pending["planRevision"],
            "completed": ["fitnesslog-forearm-side-plank"],
        })

        self.take_snapshot(source, restored_db)
        restored = self.create_app(restored_db, self.recovery_password)
        self.request(restored, self.day_path, status=401, cookie=cookie)
        new_cookie = self.request(restored, "/login", status=303, payload=self.recovery_password)
        self.assertEqual(self.request(restored, SCHEDULE_PATH, cookie=new_cookie), config)
        self.assertEqual(self.request(restored, self.day_path, cookie=new_cookie), recorded)
        self.assertEqual(recorded["routine"]["name"], ROUTINE["name"])
        self.assertEqual(recorded["routine"]["exercises"][1]["durationSeconds"], 25)
        self.assertEqual(recorded["completed"], ["fitnesslog-forearm-side-plank"])
        self.assertEqual(self.request(restored, "/api/log", cookie=new_cookie), journal)
        self.assertEqual(self.request(restored, "/api/routines", cookie=new_cookie), plan)

        self.request(restored, SCHEDULE_PATH, cookie=new_cookie, payload={
            "revision": config["revision"], "routineId": None, "weekdays": [],
        })
        saved = self.request(restored, self.day_path, cookie=new_cookie)
        self.assertEqual((saved["routine"], saved["completed"]), (recorded["routine"], recorded["completed"]))
        future = (self.today + timedelta(days=1)).isoformat()
        self.assertIsNone(self.request(restored, f"{WORKOUT_PATH}?date={future}", cookie=new_cookie)["routine"])

    def test_older_snapshot_defaults_to_no_supplemental_schedule(self):
        source = self.root / "earlier.sqlite3"
        restored_db = self.root / "restored-earlier.sqlite3"
        journal, plan = self.seed_primary(source)
        self.take_snapshot(source, restored_db)
        restored = self.create_app(restored_db, self.recovery_password)
        cookie = self.request(restored, "/login", status=303, payload=self.recovery_password)
        schedule = self.request(restored, SCHEDULE_PATH, cookie=cookie)
        self.assertEqual((schedule["revision"], schedule["routineId"], schedule["weekdays"]), (0, None, []))
        day = self.request(restored, self.day_path, cookie=cookie)
        self.assertEqual((day["routine"], day["completed"], day["saved"]), (None, [], False))
        self.assertEqual(self.request(restored, "/api/log", cookie=cookie), journal)
        self.assertEqual(self.request(restored, "/api/routines", cookie=cookie), plan)
