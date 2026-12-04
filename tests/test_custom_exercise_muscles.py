"""Verify custom exercise muscles round-trip through the owner plan store."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from routine_store import RoutineStore


CUSTOM = {"id": "custom-press", "name": "My press", "equipmentGroup": "minimal_equipment", "difficulty": "intermediate"}


class CustomExerciseMuscleTests(unittest.TestCase):
    def setUp(self):
        self.store = RoutineStore(Path(self.enterContext(TemporaryDirectory())) / "fixture.sqlite3")
        self.plan = self.store.write({
            "revision": 0,
            "routines": [{"id": "strength", "name": "Strength", "exercises": [
                {"exerciseId": CUSTOM["id"], "sets": 2, "reps": 10}
            ]}],
            "schedule": {"monday": "strength"},
            "customExercises": [CUSTOM],
        })

    def test_existing_exercise_can_add_edit_and_clear_muscles_without_changing_its_id(self):
        self.assertEqual(self.plan["customExercises"], [CUSTOM])
        first = self.store.write({**self.plan, "customExercises": [{**CUSTOM, "primaryMuscles": ["chest", "triceps"]}]})
        self.assertEqual(first["customExercises"][0]["primaryMuscles"], ["chest", "triceps"])
        second = self.store.write({**first, "customExercises": [{**CUSTOM, "primaryMuscles": ["deltoids"]}]})
        self.assertEqual(second["customExercises"][0]["primaryMuscles"], ["deltoids"])
        cleared = self.store.write({**second, "customExercises": [{**CUSTOM, "primaryMuscles": []}]})
        self.assertEqual(cleared["customExercises"], [CUSTOM])
        self.assertEqual(cleared["routines"], self.plan["routines"])
        self.assertEqual(self.store.read(), cleared)

    def test_invalid_muscle_values_leave_the_saved_plan_untouched(self):
        for invalid in (None, "chest", ["Chest"], ["pectoralis_major"], ["constructor"], ["chest", "chest"], ["chest", {}]):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(ValueError, "unique primary muscle groups"):
                    self.store.write({**self.plan, "customExercises": [{**CUSTOM, "primaryMuscles": invalid}]})
                self.assertEqual(self.store.read(), self.plan)
