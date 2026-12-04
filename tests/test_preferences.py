"""Owner preferences, sparse updates, and their independent SQLite revision."""

from contextlib import closing, redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from manage import backup, restore
from portable import PortableApp
from preference_store import PreferencesStore
from shared_server import LogStore


class PreferencesTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.password = "synthetic-preferences-test-password"
        password_file = self.home / "fixture-password"
        password_file.write_text(self.password, encoding="utf-8")
        self.app = PortableApp({
            "FITNESSLOG_DB": str(self.home / "fixture.sqlite3"),
            "FITNESSLOG_PASSWORD_FILE": str(password_file),
            "FITNESSLOG_TIMEZONE": "UTC",
            "FITNESSLOG_UNITS": "metric",
        })
        self.origin = "http://127.0.0.1:8787"
        status, headers, _ = self.send("POST", "/login", origin=self.origin,
                                      body=urlencode({"password": self.password}).encode(),
                                      content_type="application/x-www-form-urlencoded")
        self.assertEqual(status, 303)
        self.cookie = headers["Set-Cookie"].split(";", 1)[0]

    def send(self, method, path, *, origin=None, cookie=None, body=b"", content_type="application/json"):
        env = {
            "REQUEST_METHOD": method, "PATH_INFO": path, "HTTP_HOST": "127.0.0.1:8787",
            "CONTENT_TYPE": content_type, "CONTENT_LENGTH": str(len(body)), "wsgi.input": BytesIO(body),
        }
        if origin is not None:
            env["HTTP_ORIGIN"] = origin
        if cookie is not None:
            env["HTTP_COOKIE"] = cookie
        result = {}

        def start_response(status, headers):
            result.update(status=int(status.split(" ", 1)[0]), headers=dict(headers))

        output = b"".join(self.app(env, start_response))
        return result["status"], result["headers"], json.loads(output) if output else None

    def request(self, method="GET", data=None):
        return self.send(method, "/api/preferences", origin=self.origin, cookie=self.cookie,
                         body=json.dumps(data).encode() if data is not None else b"")

    def test_persistence_reset_conflict_and_log_isolation(self):
        self.assertEqual(self.request()[2], {"revision": 0, "targets": {}})
        entry = {"2026-03-01": {"steps": 3200}}
        self.app.store.write(entry, 0)
        targets = {"trainingDaysPerWeek": 3, "dailySteps": 7500, "nightlySleepMinutes": 450}
        written = {"revision": 1, "targets": targets}
        self.assertEqual(self.request("PUT", {"revision": 0, "targets": targets})[2], written)
        self.assertEqual(PreferencesStore(self.app.store.connect).read(), written)
        self.assertEqual(self.request("PUT", {"revision": 0, "targets": {}})[0], 409)
        self.assertEqual(self.request("PUT", written)[2]["revision"], 1)
        self.assertEqual(self.request()[2], written)
        self.assertEqual(self.request("PUT", {"revision": 1, "targets": {}})[2], {"revision": 2, "targets": {}})
        self.assertEqual(self.app.store.read(), {"revision": 1, "records": entry})

    def test_owner_only_origin_and_input_validation(self):
        self.assertEqual(self.send("GET", "/api/preferences")[0], 401)
        self.assertEqual(self.send("PUT", "/api/preferences", origin="http://example.test", cookie=self.cookie,
                                   body=b'{"revision":0,"targets":{}}')[0], 403)
        for targets in (
            {"trainingDaysPerWeek": 8}, {"dailySteps": 0}, {"nightlySleepMinutes": 1441},
            {"dailySteps": True}, {"dailySteps": 1700.5}, {"dailySteps": None}, {"unexpected": 3}
        ):
            with self.subTest(targets=targets):
                self.assertEqual(self.request("PUT", {"revision": 0, "targets": targets})[0], 400)
        self.assertEqual(self.request()[2], {"revision": 0, "targets": {}})
        status, headers, result = self.request()
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(result["targets"], {})

    def test_sparse_updates_preserve_omitted_fields_and_support_legacy_target_replacement(self):
        targets = {"dailySteps": 6500, "nightlySleepMinutes": 450}
        changes = (
            ({"revision": 0}, {"revision": 0, "targets": {}}),
            ({"revision": 0, "targets": targets}, {"revision": 1, "targets": targets}),
            ({"revision": 1, "setupDismissed": True}, {"revision": 2, "targets": targets, "setupDismissed": True}),
            ({"revision": 2, "displayUnits": "imperial"},
             {"revision": 3, "targets": targets, "setupDismissed": True, "displayUnits": "imperial"}),
            ({"revision": 3, "targets": {"dailySteps": 7000}},
             {"revision": 4, "targets": {"dailySteps": 7000}, "setupDismissed": True, "displayUnits": "imperial"}),
            ({"revision": 4, "targets": {}},
             {"revision": 5, "targets": {}, "setupDismissed": True, "displayUnits": "imperial"}),
            ({"revision": 5}, {"revision": 5, "targets": {}, "setupDismissed": True, "displayUnits": "imperial"}),
            ({"revision": 5, "setupDismissed": False}, {"revision": 6, "targets": {}, "displayUnits": "imperial"}),
            ({"revision": 6, "displayUnits": None}, {"revision": 7, "targets": {}}),
            ({"revision": 7, "setupDismissed": False, "displayUnits": None}, {"revision": 7, "targets": {}}),
        )
        for patch, expected in changes:
            with self.subTest(patch=patch):
                status, _, written = self.request("PUT", patch)
                self.assertEqual((status, written), (200, expected))
                self.assertEqual(self.request()[2], expected)
        self.assertEqual(self.request("PUT", {"revision": 6})[0], 409)
        self.assertEqual(self.request("PUT", {"revision": 6, "setupDismissed": True})[0], 409)
        self.assertEqual(self.request()[2], {"revision": 7, "targets": {}})

    def test_target_changes_merge_and_clear_individual_targets_with_revision_checks(self):
        targets = {"dailySteps": 6500, "proteinMealsPerDay": 1, "produceMealsPerDay": 3}
        saved = {"revision": 1, "targets": targets, "displayUnits": "imperial"}
        self.assertEqual(self.request("PUT", {"revision": 0, "targetChanges": targets,
                                             "displayUnits": "imperial"})[2], saved)
        self.assertEqual(self.request()[2], saved)
        for changes in ({}, {"proteinMealsPerDay": 1}, {"nightlySleepMinutes": None}):
            with self.subTest(changes=changes):
                self.assertEqual(self.request("PUT", {"revision": 1, "targetChanges": changes})[2], saved)

        changes = {"proteinMealsPerDay": None, "produceMealsPerDay": 2}
        self.assertEqual(self.request("PUT", {"revision": 0, "targetChanges": changes})[0], 409)
        self.assertEqual(self.request()[2], saved)
        updated = {**saved, "revision": 2, "targets": {"dailySteps": 6500, "produceMealsPerDay": 2}}
        self.assertEqual(self.request("PUT", {"revision": 1, "targetChanges": changes})[2], updated)
        self.assertEqual(self.request("PUT", {"revision": 2, "targetChanges": changes})[2], updated)

        remaining = {**updated, "revision": 3, "targets": {"produceMealsPerDay": 2}}
        self.assertEqual(self.request("PUT", {"revision": 2, "targetChanges": {"dailySteps": None}})[2], remaining)
        self.assertEqual(PreferencesStore(self.app.store.connect).read(), remaining)

    def test_legacy_replacements_preserve_saved_food_and_weight_targets(self):
        newer = {"proteinMealsPerDay": 3, "produceMealsPerDay": 2, "weightGrams": 75375}
        original = {"dailySteps": 6500, "nightlySleepMinutes": 450, **newer}
        self.assertEqual(self.request("PUT", {"revision": 0, "targetChanges": original})[2],
                         {"revision": 1, "targets": original})
        for revision, replacement, expected in (
            (1, {"trainingDaysPerWeek": 4}, {"revision": 2, "targets": {"trainingDaysPerWeek": 4, **newer}}),
            (2, {}, {"revision": 3, "targets": newer}),
            (3, {}, {"revision": 3, "targets": newer}),
        ):
            with self.subTest(revision=revision, replacement=replacement):
                self.assertEqual(self.request("PUT", {"revision": revision, "targets": replacement})[2], expected)
                self.assertEqual(self.request()[2], expected)
        cleared = {key: value for key, value in newer.items() if key != "weightGrams"}
        self.assertEqual(self.request("PUT", {"revision": 3, "targetChanges": {"weightGrams": None}})[2],
                         {"revision": 4, "targets": cleared})

    def test_weekly_muscle_set_targets_patch_independently_and_clear(self):
        journal = self.app.store.write({"2026-03-16": {"steps": 1200, "proteinMeals": 2}}, 0)
        changes = {"chest": 999, "abdominals": 12}
        saved = {"revision": 1, "targets": {"dailySteps": 6500}, "displayUnits": "imperial",
                 "tracking": {"nutrition": False}, "muscleSetTargets": changes}
        patch = {"revision": 0, "targets": saved["targets"], "displayUnits": "imperial",
                 "tracking": saved["tracking"], "muscleSetTargetChanges": changes}
        self.assertEqual(self.request("PUT", patch)[2], saved)
        self.assertEqual(list(self.request()[2]["muscleSetTargets"]), sorted(changes))

        self.assertEqual(self.request("PUT", {"revision": 0, "muscleSetTargetChanges": {"chest": None}})[0], 409)
        self.assertEqual(self.request()[2], saved)
        for unchanged in ({}, {"chest": 999}, {"deltoids": None}):
            with self.subTest(unchanged=unchanged):
                self.assertEqual(self.request("PUT", {"revision": 1, "muscleSetTargetChanges": unchanged})[2], saved)

        saved = {**saved, "revision": 2, "targets": {"trainingDaysPerWeek": 3}}
        self.assertEqual(self.request("PUT", {"revision": 1, "targets": saved["targets"]})[2], saved)
        saved = {**saved, "revision": 3, "muscleSetTargets": {"abdominals": 12, "lats": 1}}
        self.assertEqual(self.request("PUT", {"revision": 2, "muscleSetTargetChanges": {"chest": None, "lats": 1}})[2], saved)
        self.assertEqual(PreferencesStore(self.app.store.connect).read(), saved)

        saved["revision"] = 4
        del saved["muscleSetTargets"]
        self.assertEqual(self.request("PUT", {"revision": 3, "muscleSetTargetChanges": {"abdominals": None, "lats": None}})[2], saved)
        self.assertEqual(self.request()[2], saved)
        self.assertEqual(self.app.store.read(), journal)

    def test_muscle_set_target_validation_is_atomic_and_owner_only(self):
        patch = {"revision": 0, "muscleSetTargetChanges": {"abdominals": 12}}
        body = json.dumps(patch).encode()
        self.assertEqual(self.send("PUT", "/api/preferences", origin=self.origin, body=body)[0], 401)
        self.assertEqual(self.send("PUT", "/api/preferences", origin="http://example.test", cookie=self.cookie, body=body)[0], 403)
        self.assertEqual(self.request("PUT", patch)[0], 200)
        saved = {"revision": 1, "targets": {}, "muscleSetTargets": {"abdominals": 12}}
        invalid = [None, [], False, {"unclassified": None}, {"rectus_abdominis": 5}, {"__proto__": 5}]
        invalid.extend({"chest": value, "abdominals": None} for value in (0, -1, 1000, 1.0, False, "12"))
        for changes in invalid:
            with self.subTest(changes=changes):
                attempted = {"revision": 1, "targetChanges": {"dailySteps": 7000}, "muscleSetTargetChanges": changes}
                self.assertEqual(self.request("PUT", attempted)[0], 400)
                self.assertEqual(self.request()[2], saved)
        self.assertEqual(self.request("PUT", {"revision": 1, "muscleSetTargets": {}})[0], 400)

    def test_muscle_set_targets_survive_managed_restore(self):
        journal = self.app.store.write({"2026-03-16": {"steps": 1200}}, 0)
        patch = {"revision": 0, "tracking": {"recovery": False}, "muscleSetTargetChanges": {"abdominals": 12, "calves": 6}}
        saved = self.request("PUT", patch)[2]
        snapshot = self.home / "backup.sqlite3"
        restored_database = self.home / "restored.sqlite3"
        with redirect_stdout(StringIO()):
            backup(self.home / "fixture.sqlite3", snapshot)
            with snapshot.open("rb") as source:
                restore(restored_database, source)

        restored_log = LogStore(restored_database)
        self.assertEqual(PreferencesStore(restored_log.connect).read(), saved)
        self.assertEqual(restored_log.read(), journal)

    def test_invalid_target_changes_and_mixed_write_modes_are_atomic(self):
        saved = {"revision": 1, "targets": {"proteinMealsPerDay": 2}, "displayUnits": "imperial"}
        self.assertEqual(self.request("PUT", {"revision": 0, "targetChanges": saved["targets"],
                                             "displayUnits": "imperial"})[2], saved)
        invalid = [
            {"targetChanges": None}, {"targetChanges": []}, {"targetChanges": False},
            {"targetChanges": {"unexpected": None}}, {"targetChanges": {"dailySteps": 200001}},
            {"targetChanges": {"weightGrams": 0}}, {"targetChanges": {"weightGrams": 1_000_001}},
            {"targetChanges": {"weightGrams": 73.5}}, {"targetChanges": {"weightGrams": True}},
            {"targets": {"proteinMealsPerDay": 1}}, {"targets": {}, "targetChanges": {}},
        ]
        invalid.extend({"targetChanges": {key: value}} for key in ("proteinMealsPerDay", "produceMealsPerDay")
                       for value in (0, 4, -1, 1.0, "2", False, True))
        for patch in invalid:
            with self.subTest(patch=patch):
                self.assertEqual(self.request("PUT", {"revision": 1, "displayUnits": None, **patch})[0], 400)
                self.assertEqual(self.request()[2], saved)

    def test_optional_fields_are_strict_and_invalid_patch_is_atomic(self):
        original = {"revision": 1, "targets": {"dailySteps": 5500}, "setupDismissed": True, "displayUnits": "metric"}
        self.assertEqual(self.request("PUT", {**original, "revision": 0})[2], original)
        for patch in (
            {"setupDismissed": None}, {"setupDismissed": 1}, {"setupDismissed": "true"},
            {"displayUnits": False}, {"displayUnits": "kg"}, {"displayUnits": []},
            {"targets": None}, {"unrecognized": False},
        ):
            with self.subTest(patch=patch):
                self.assertEqual(self.request("PUT", {"revision": 1, "targets": {}, **patch})[0], 400)
                self.assertEqual(self.request()[2], original)

    def test_tracking_overrides_patch_each_key_and_preserve_legacy_preferences(self):
        self.assertEqual(self.request()[2], {"revision": 0, "targets": {}})
        journal = self.app.store.write({"2026-03-16": {"steps": 1200, "proteinMeals": 2}}, 0)
        legacy = {"targets": {"dailySteps": 6500}, "setupDismissed": True, "displayUnits": "imperial"}
        self.assertEqual(self.request("PUT", {"revision": 0, **legacy})[2], {"revision": 1, **legacy})
        tracking = {"recovery": False, "nutrition": True, "measurements": False, "health": True}
        saved = {"revision": 2, **legacy, "tracking": tracking}
        status, _, written = self.request("PUT", {"revision": 1, "tracking": tracking})
        self.assertEqual((status, written), (200, saved))
        self.assertEqual(list(written["tracking"]), sorted(tracking))
        self.assertEqual(self.request()[2], saved)
        self.assertEqual(list(self.request()[2]["tracking"]), sorted(tracking))

        updated_tracking = {"measurements": False, "recovery": False, "health": False}
        saved = {**saved, "revision": 3, "tracking": updated_tracking}
        self.assertEqual(self.request("PUT", {"revision": 2, "tracking": {"nutrition": None, "health": False}})[2], saved)
        for patch in ({}, {"tracking": {}}, {"tracking": {"nutrition": None}}):
            with self.subTest(patch=patch):
                self.assertEqual(self.request("PUT", {"revision": 3, **patch})[2], saved)
        self.assertEqual(self.request("PUT", {"revision": 2, "tracking": {"health": True}})[0], 409)
        self.assertEqual(self.request()[2], saved)

        targets = {"trainingDaysPerWeek": 3}
        saved = {**saved, "revision": 4, "targets": targets}
        self.assertEqual(self.request("PUT", {"revision": 3, "targets": targets})[2], saved)
        reset = {key: None for key in tracking}
        cleared = {**legacy, "revision": 5, "targets": targets}
        self.assertEqual(self.request("PUT", {"revision": 4, "tracking": reset})[2], cleared)
        self.assertEqual(self.request()[2], cleared)
        self.assertEqual(self.request("PUT", {"revision": 5, "tracking": reset})[2], cleared)
        self.assertEqual(self.app.store.read(), journal)

    def test_invalid_tracking_patch_leaves_all_saved_preferences_unchanged(self):
        before = {"revision": 1, "targets": {"dailySteps": 6500}, "displayUnits": "imperial",
                  "tracking": {"recovery": False}}
        self.assertEqual(self.request("PUT", {**before, "revision": 0})[2], before)
        for invalid in (None, False, [], "nutrition", {"unexpected": None}, {"nutrition": 0},
                        {"health": 1}, {"recovery": "false"}, {"measurements": []},
                        {"health": True, "measurements": {}}):
            with self.subTest(tracking=invalid):
                patch = {"revision": 1, "targets": {}, "displayUnits": None, "tracking": invalid}
                self.assertEqual(self.request("PUT", patch)[0], 400)
                self.assertEqual(self.request()[2], before)

    def test_existing_targets_table_migrates_without_changing_revision(self):
        database = self.home / "legacy-preferences.sqlite3"

        def connect():
            return sqlite3.connect(database)

        with closing(connect()) as connection, connection:
            connection.execute("""
                CREATE TABLE owner_preferences (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    revision INTEGER NOT NULL,
                    targets TEXT NOT NULL
                )
            """)
            connection.execute("INSERT INTO owner_preferences VALUES (1, 7, ?)", ('{"dailySteps":6500}',))

        store = PreferencesStore(connect)
        original = {"revision": 7, "targets": {"dailySteps": 6500}}
        self.assertEqual(store.read(), original)
        self.assertEqual(store.write({"revision": 7}), original)
        written = {**original, "revision": 8, "setupDismissed": True, "displayUnits": "imperial"}
        self.assertEqual(store.write({"revision": 7, "setupDismissed": True, "displayUnits": "imperial"}), written)
        self.assertEqual(PreferencesStore(connect).read(), written)
        schema_sql = "SELECT name, sql FROM sqlite_master WHERE type = 'table' ORDER BY name"
        with closing(connect()) as connection:
            schema = connection.execute(schema_sql).fetchall()
        targets = {"dailySteps": 6500, "proteinMealsPerDay": 3}
        with_nutrition = {**written, "revision": 9, "targets": targets}
        self.assertEqual(store.write({"revision": 8, "targetChanges": {"proteinMealsPerDay": 3}}), with_nutrition)
        self.assertEqual(PreferencesStore(connect).read(), with_nutrition)
        with closing(connect()) as connection:
            self.assertEqual(connection.execute(schema_sql).fetchall(), schema)
            self.assertEqual(json.loads(connection.execute("SELECT targets FROM owner_preferences").fetchone()[0]), targets)

    def test_existing_options_and_targets_survive_startup_and_tracking_reopen(self):
        database = self.home / "legacy-options.sqlite3"

        def connect():
            return sqlite3.connect(database)

        with closing(connect()) as connection, connection:
            connection.execute("""
                CREATE TABLE owner_preferences (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    revision INTEGER NOT NULL,
                    targets TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE owner_preference_options (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    setup_dismissed INTEGER NOT NULL CHECK (setup_dismissed IN (0, 1)),
                    display_units TEXT CHECK (display_units IS NULL OR display_units IN ('metric', 'imperial'))
                )
            """)
            connection.execute("INSERT INTO owner_preferences VALUES (1, 7, ?)", ('{"dailySteps":6500}',))
            connection.execute("INSERT INTO owner_preference_options VALUES (1, 1, 'imperial')")

        original = {"revision": 7, "targets": {"dailySteps": 6500}, "setupDismissed": True, "displayUnits": "imperial"}
        store = PreferencesStore(connect)
        self.assertEqual(store.read(), original)
        written = {**original, "revision": 8, "tracking": {"nutrition": False, "health": True}}
        self.assertEqual(store.write({"revision": 7, "tracking": written["tracking"]}), written)
        reopened = PreferencesStore(connect)
        self.assertEqual(reopened.read(), written)
        self.assertEqual(list(reopened.read()["tracking"]), ["health", "nutrition"])

    def test_offline_snapshot_uses_display_units_without_changing_saved_set_units(self):
        date = self.app.offline_workouts.today().isoformat()
        workouts = {"monday": {"barbell-row": [{"reps": 8, "resistance": "external-load", "load": 20.5, "unit": "kg"}]}}
        payload = {"revision": 0, "records": {date: {"workouts": workouts}}}
        status, _, saved = self.send("PUT", "/api/log", cookie=self.cookie, origin=self.origin, body=json.dumps(payload).encode())
        self.assertEqual(status, 200)
        for revision, patch, units in ((0, {}, "metric"), (0, {"displayUnits": "imperial"}, "imperial"),
                                       (1, {"displayUnits": None}, "metric")):
            with self.subTest(patch=patch):
                self.assertEqual(self.request("PUT", {"revision": revision, **patch})[0], 200)
                status, _, config = self.send("GET", "/api/config", cookie=self.cookie)
                self.assertEqual((status, config["units"]), (200, "metric"))
                status, _, snapshot = self.send("GET", "/api/offline-workouts", cookie=self.cookie)
                self.assertEqual((status, snapshot["units"], snapshot["workouts"][date]), (200, units, workouts))
                self.assertEqual(self.send("GET", "/api/log", cookie=self.cookie)[2], saved)


if __name__ == "__main__":
    unittest.main()
