"""Check validation of optional set annotations in portable workouts."""

import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from shared_server import clean_set


class SetAnnotationsTests(unittest.TestCase):
    def setUp(self):
        self.base = {"reps": 12, "resistance": "bodyweight"}

    def test_existing_and_explicit_work_sets_are_equivalent(self):
        self.assertEqual(clean_set(self.base, portable=True), self.base)
        self.assertEqual(clean_set({**self.base, "setType": "work"}, portable=True), self.base)
        self.assertEqual(clean_set(self.base), self.base)

    def test_known_types_and_true_half_point_rpe_are_persisted(self):
        for set_type, rpe in (("warm-up", 6.5), ("drop", 8), ("failure", 10)):
            with self.subTest(set_type=set_type, rpe=rpe):
                entry = {**self.base, "setType": set_type, "rpe": rpe}
                self.assertEqual(clean_set(entry, portable=True), entry)
        self.assertEqual(clean_set({**self.base, "rpe": 8.0}, portable=True)["rpe"], 8)
        self.assertIs(type(clean_set({**self.base, "rpe": 8.0}, portable=True)["rpe"]), int)

    def test_annotations_have_strict_types_and_bounds(self):
        for set_type in ("unknown", "__proto__", 2, None, {}):
            with self.subTest(set_type=set_type), self.assertRaisesRegex(ValueError, "supported set type"):
                clean_set({**self.base, "setType": set_type}, portable=True)
        for rpe in (0, 7.3, 10.5, "8", True, None, float("nan"), float("inf")):
            with self.subTest(rpe=rpe), self.assertRaisesRegex(ValueError, "half-point steps"):
                clean_set({**self.base, "rpe": rpe}, portable=True)

    def test_reps_in_reserve_requires_a_whole_number_and_recorded_reps(self):
        for rir in (0, 3, 10):
            entry = {**self.base, "rpe": 8.5, "rir": rir}
            self.assertEqual(clean_set(entry, portable=True), entry)
        for rir in (-1, 0.5, 11, "3", True, None, float("nan"), float("inf")):
            with self.subTest(rir=rir), self.assertRaisesRegex(ValueError, "Reps in reserve"):
                clean_set({**self.base, "rir": rir}, portable=True)
        with self.assertRaisesRegex(ValueError, "requires logged reps"):
            clean_set({"resistance": "bodyweight", "durationSeconds": 20, "rir": 0}, portable=True)

    def test_portable_side_is_optional_and_applies_to_reps_and_timed_sets(self):
        for entry in (self.base, {"resistance": "bodyweight", "durationSeconds": 30}):
            for side in ("left", "right"):
                with self.subTest(entry=entry, side=side):
                    sided = {**entry, "side": side}
                    self.assertEqual(clean_set(sided, portable=True), sided)
            self.assertNotIn("side", clean_set(entry, portable=True))
        with self.assertRaisesRegex(ValueError, "Invalid work set fields"):
            clean_set({**self.base, "side": "left"})

    def test_portable_side_rejects_noncanonical_values(self):
        for side in (None, "", "both", "Left", "left ", " left", True, 1, [], {}):
            with self.subTest(side=side), self.assertRaisesRegex(ValueError, "Set side must be left or right"):
                clean_set({**self.base, "side": side}, portable=True)
