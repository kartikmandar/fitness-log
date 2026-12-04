"""Verify one-off routine scheduling using a disposable journal."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from routine_store import RoutineStore
from shared_server import LogStore


SOURCE = "2026-12-06"
DESTINATION = "2026-12-07"
OTHER_DAY = "2026-12-09"
ROUTINES = [
    {"id": "strength", "name": "Strength", "exercises": []},
    {"id": "mobility", "name": "Mobility", "exercises": []},
]


class RoutineDateOverrideTests(unittest.TestCase):
    def setUp(self):
        database = Path(self.enterContext(TemporaryDirectory())) / "fixture.sqlite3"
        self.journal = LogStore(database)
        self.store = RoutineStore(database)
        self.assertNotIn("dateOverrides", self.store.read())
        self.plan = self.store.write({
            "revision": 0, "routines": ROUTINES,
            "schedule": {"sunday": "strength", "wednesday": "mobility"}, "customExercises": [],
        })

    def test_move_writes_two_dates_without_touching_weekdays_or_history(self):
        completed = self.journal.write({SOURCE: {"workouts": {"sunday": {
            "floor-push-up": [{"reps": 11, "resistance": "bodyweight"}],
        }}}}, 0)
        overrides = {SOURCE: None, DESTINATION: "strength"}
        saved = self.store.write({**self.plan, "dateOverrides": overrides})
        self.assertEqual(saved, self.store.read())
        self.assertEqual(saved["dateOverrides"], overrides)
        self.assertEqual(saved["schedule"], self.plan["schedule"])
        self.assertEqual(self.journal.read(), completed)
        self.assertEqual(saved["revision"], self.plan["revision"] + 1)

    def test_legacy_write_retains_overrides_and_empty_object_clears(self):
        overrides = {SOURCE: None, DESTINATION: "strength"}
        saved = self.store.write({**self.plan, "dateOverrides": overrides})
        legacy = {key: value for key, value in saved.items() if key != "dateOverrides"}
        self.assertEqual(self.store.write(legacy), saved)
        legacy["schedule"] = {"thursday": "strength"}
        updated = self.store.write(legacy)
        self.assertEqual(updated["dateOverrides"], overrides)
        self.assertEqual(updated["schedule"], legacy["schedule"])
        cleared = self.store.write({**updated, "dateOverrides": {}})
        self.assertNotIn("dateOverrides", cleared)
        self.assertNotIn("dateOverrides", self.store.read())
        self.assertEqual(cleared["revision"], updated["revision"] + 1)

    def test_removing_routine_prunes_its_assignments_and_keeps_skips(self):
        overrides = {SOURCE: None, DESTINATION: "strength", OTHER_DAY: "mobility"}
        remaining = {SOURCE: None, OTHER_DAY: "mobility"}
        for use_explicit_map in (False, True):
            with self.subTest(use_explicit_map=use_explicit_map):
                initial = self.store.write({**self.store.read(), "routines": ROUTINES, "dateOverrides": overrides})
                changes = {
                    **initial, "routines": [ROUTINES[1]], "schedule": {"wednesday": "mobility"},
                }
                if not use_explicit_map:
                    del changes["dateOverrides"]
                saved = self.store.write(changes)
                self.assertEqual(saved["dateOverrides"], remaining)

    def test_invalid_dates_values_and_new_unknown_references_leave_plan_intact(self):
        invalid = (
            None, [], {1: None}, {"2026-12-3": None}, {"20261203": None},
            {" 2026-12-03": None}, {"2026-02-29": None}, {"1900-12-31": None},
            {"10000-01-01": None}, {SOURCE: False}, {SOURCE: "unknown-routine"},
        )
        for overrides in invalid:
            with self.subTest(overrides=overrides):
                with self.assertRaises(ValueError):
                    self.store.write({**self.plan, "dateOverrides": overrides})
                self.assertEqual(self.store.read(), self.plan)

        saved = self.store.write({**self.plan, "dateOverrides": {SOURCE: "strength"}})
        with self.assertRaises(ValueError):
            self.store.write({
                **saved, "routines": [ROUTINES[1]], "schedule": {"wednesday": "mobility"},
                "dateOverrides": {DESTINATION: "strength"},
            })
        self.assertEqual(self.store.read(), saved)

    def test_date_boundaries_and_map_limit(self):
        boundaries = {"1901-01-01": None, "2000-02-29": "strength", "9999-12-31": "mobility"}
        saved = self.store.write({**self.plan, "dateOverrides": boundaries})
        self.assertEqual(saved["dateOverrides"], boundaries)
        start = date(2026, 12, 1)
        overrides = {(start + timedelta(days=index)).isoformat(): None for index in range(730)}
        bounded = self.store.write({**saved, "dateOverrides": overrides})
        self.assertEqual(len(bounded["dateOverrides"]), 730)
        with self.assertRaises(ValueError):
            self.store.write({**bounded, "dateOverrides": {**overrides, "9999-12-31": None}})
        self.assertEqual(self.store.read(), bounded)

    def test_competing_moves_commit_at_most_one_pair(self):
        payloads = [
            {**self.plan, "dateOverrides": {SOURCE: None, target: "strength"}}
            for target in (DESTINATION, OTHER_DAY)
        ]
        with ThreadPoolExecutor(max_workers=2) as pool:
            saved = [plan for plan in pool.map(self.store.write, payloads) if plan is not None]
        self.assertEqual(len(saved), 1)
        self.assertEqual(self.store.read(), saved[0])
        self.assertEqual(len(saved[0]["dateOverrides"]), 2)
