"""Verify persisted rotation plans and completion records using disposable data."""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4
from zoneinfo import ZoneInfo

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
from agent_api import AgentAPI
from manage import backup, restore
from routine_store import RoutineStore
from shared_server import LogStore, clean_records


DAY = "2024-12-02"
STRENGTH = {"id": "strength", "name": "Strength", "exercises": []}
MOBILITY = {"id": "mobility", "name": "Mobility", "exercises": []}
ROTATION = {"id": "first-rotation", "startDate": DAY, "routineIds": ["strength", "mobility", "strength"]}
COMPLETION = {"rotationId": ROTATION["id"], "ordinal": 0, "routineId": "strength"}


class RotationPlanTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.directory / "fixture.sqlite3"
        self.journal = LogStore(self.path)
        self.store = RoutineStore(self.path)
        self.assertNotIn("rotation", self.store.read())
        self.plan = self.store.write({
            "revision": 0, "routines": [STRENGTH, MOBILITY], "schedule": {"tuesday": "mobility"},
            "customExercises": [], "dateOverrides": {"2024-12-03": None},
        })

    def test_round_trip_accepts_repeated_routines_and_legacy_updates_preserve_rotation(self):
        saved = self.store.write({**self.plan, "rotation": ROTATION})
        self.assertEqual(saved, {**self.plan, "rotation": ROTATION, "revision": self.plan["revision"] + 1})
        self.assertEqual(RoutineStore(self.path).read(), saved)

        legacy = {key: value for key, value in saved.items() if key != "rotation"}
        self.assertEqual(self.store.write(legacy), saved)
        updated = self.store.write({**legacy, "schedule": {"thursday": "mobility"}})
        self.assertEqual(updated["rotation"], ROTATION)
        self.assertEqual(updated["dateOverrides"], self.plan["dateOverrides"])
        self.assertIsNone(self.store.write({**legacy, "rotation": None}))

        cleared = self.store.write({**updated, "rotation": None})
        self.assertEqual(cleared["revision"], updated["revision"] + 1)
        self.assertNotIn("rotation", cleared)

    def test_changing_order_or_start_requires_a_new_rotation_id(self):
        saved = self.store.write({**self.plan, "rotation": ROTATION})
        for change in ({"startDate": "2024-12-03"}, {"routineIds": ["mobility", "strength", "strength"]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.store.write({**saved, "rotation": {**ROTATION, **change}})
        self.assertEqual(self.store.read(), saved)
        replacement = {"id": "new-rotation", "startDate": "2024-12-03", "routineIds": ["mobility", "strength"]}
        self.assertEqual(self.store.write({**saved, "rotation": replacement})["rotation"], replacement)

    def test_deleting_a_referenced_routine_ends_rotation_in_both_payload_shapes(self):
        for include_rotation in (False, True):
            with self.subTest(include_rotation=include_rotation):
                rotation = {**ROTATION, "id": f"temporary-rotation-{int(include_rotation)}"}
                saved = self.store.write({**self.store.read(), "routines": [STRENGTH, MOBILITY], "rotation": rotation})
                update = {**saved, "routines": [MOBILITY]}
                if not include_rotation:
                    del update["rotation"]
                ended = self.store.write(update)
                self.assertNotIn("rotation", ended)
                self.assertEqual(ended["revision"], saved["revision"] + 1)

    def test_deletion_can_start_a_new_rotation_with_surviving_routines(self):
        saved = self.store.write({**self.plan, "rotation": ROTATION})
        replacement = {**ROTATION, "id": "new-mobility-rotation", "routineIds": ["mobility"]}
        update = {**saved, "routines": [MOBILITY]}
        with self.assertRaises(ValueError):
            self.store.write({**update, "rotation": {**replacement, "routineIds": ROTATION["routineIds"]}})
        self.assertEqual(self.store.read(), saved)
        self.assertEqual(self.store.write({**update, "rotation": replacement})["rotation"], replacement)

    def test_plan_structure_and_date_validation(self):
        invalid = (
            {}, [], "rotation", {**ROTATION, "extra": True}, {**ROTATION, "id": "INVALID"},
            {**ROTATION, "id": "r" * 49}, {**ROTATION, "startDate": "1900-12-31"},
            {**ROTATION, "startDate": "2023-02-29"}, {**ROTATION, "startDate": "2024-12-2"},
            {**ROTATION, "startDate": "10000-01-01"}, {**ROTATION, "routineIds": "strength"},
            {**ROTATION, "routineIds": []}, {**ROTATION, "routineIds": ["strength"] * 33},
            {**ROTATION, "routineIds": ["unknown-routine"]}, {**ROTATION, "routineIds": [None]},
        )
        for rotation in invalid:
            with self.subTest(rotation=rotation), self.assertRaises(ValueError):
                self.store.write({**self.plan, "rotation": rotation})
        self.assertEqual(self.store.read(), self.plan)

        early = {**ROTATION, "id": "historical-rotation", "startDate": "1901-01-01", "routineIds": ["mobility"] * 32}
        late = {**ROTATION, "id": "future-rotation", "startDate": "9999-12-31", "routineIds": ["strength"]}
        saved = self.store.write({**self.plan, "rotation": early})
        self.assertEqual(saved["rotation"], early)
        self.assertEqual(self.store.write({**saved, "rotation": late})["rotation"], late)

    def test_agent_sets_health_updates_and_database_restore_preserve_history(self):
        saved = self.store.write({**self.plan, "rotation": ROTATION})
        initial = self.journal.write(clean_records({DAY: {"rotationCompletion": COMPLETION}}, portable=True), 0)
        ended = self.store.write({**saved, "routines": [MOBILITY]})
        self.assertNotIn("rotation", ended)
        self.assertEqual(self.journal.read(), initial)

        agent = AgentAPI(self.journal, self.store, ZoneInfo("UTC"), APP / "data/catalog.json")
        token = agent.tokens.issue("fixture-writer", ("workouts:write",), 1, self.directory / "agent-token")
        agent.append(token["id"], str(uuid4()), {
            "date": DAY, "exerciseId": "single-arm-band-row", "reps": 10, "resistance": "band-2", "side": "left",
        })
        self.journal.sync_health({DAY: {"steps": 4100}})
        updated = self.journal.read()
        entry = updated["records"][DAY]
        self.assertEqual(entry["rotationCompletion"], COMPLETION)
        self.assertEqual(entry["workouts"]["monday"]["single-arm-band-row"], [
            {"reps": 10, "resistance": "band-2", "side": "left"},
        ])
        self.assertEqual(entry["steps"], 4100)

        snapshot, restored = self.directory / "backup.sqlite3", self.directory / "restored.sqlite3"
        with redirect_stdout(StringIO()):
            backup(self.path, snapshot)
            with snapshot.open("rb") as source:
                restore(restored, source)
        self.assertEqual(LogStore(restored).read(), updated)
        self.assertEqual(RoutineStore(restored).read(), ended)


class RotationCompletionTests(unittest.TestCase):
    def test_legacy_and_portable_journals_accept_whole_numbers_at_inclusive_bounds(self):
        for portable in (False, True):
            for ordinal in (0, 3_000_000):
                with self.subTest(portable=portable, ordinal=ordinal):
                    marker = {**COMPLETION, "ordinal": ordinal}
                    records = clean_records({DAY: {"rotationCompletion": marker}}, portable=portable)
                    self.assertEqual(records[DAY]["rotationCompletion"], marker)
                    self.assertEqual(clean_records(records, portable=portable), records)

    def test_malformed_completion_markers_are_rejected(self):
        invalid = (
            None, [], {}, {**COMPLETION, "extra": "field"}, {"rotationId": COMPLETION["rotationId"], "ordinal": 0},
            {**COMPLETION, "ordinal": False}, {**COMPLETION, "ordinal": 0.0}, {**COMPLETION, "ordinal": "0"},
            {**COMPLETION, "ordinal": -1}, {**COMPLETION, "ordinal": 3_000_001},
            {**COMPLETION, "rotationId": "<rotation>"}, {**COMPLETION, "routineId": "STRONG"},
            {**COMPLETION, "routineId": ["strength"]},
        )
        for marker in invalid:
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                clean_records({DAY: {"rotationCompletion": marker}}, portable=True)
