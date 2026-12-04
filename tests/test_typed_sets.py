"""Portable set measurement validation shared by the browser and agent APIs."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from shared_server import clean_records, clean_set


class TypedSetTests(unittest.TestCase):
    def test_numeric_measurements_round_trip(self):
        day = "2026-11-30"
        timed = {"durationSeconds": 90, "resistance": "bodyweight"}
        distance = {"distanceMeters": 25.24, "resistance": "bodyweight"}
        combined = {"durationSeconds": 45, "distanceMeters": 85,
                    "resistance": "external-load", "load": 16, "unit": "kg"}
        legacy = {"reps": 5, "resistance": "bodyweight"}
        records = {day: {"workouts": {"monday": {"test-exercise": [timed, distance, combined, legacy]}}}}
        clean = clean_records(records, portable=True)[day]["workouts"]["monday"]["test-exercise"]
        self.assertEqual(clean, [timed, {**distance, "distanceMeters": 25.2}, combined, legacy])
        self.assertTrue(all("reps" not in set_record for set_record in clean[:3]))

    def test_invalid_missing_or_out_of_range_compatibility(self):
        for invalid, detail in (
            ({}, "needs reps, duration, or distance"),
            ({"durationSeconds": 0}, "Duration"),
            ({"durationSeconds": 1.1}, "Duration"),
            ({"durationSeconds": True}, "Duration"),
            ({"durationSeconds": 86401}, "Duration"),
            ({"distanceMeters": "100"}, "Distance"),
            ({"distanceMeters": 0.09}, "Distance"),
            ({"distanceMeters": 1000001}, "Distance"),
            ({"durationSeconds": 90, "reps": None}, "Reps"),
        ):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, detail):
                clean_set({"resistance": "bodyweight", **invalid}, portable=True)

    def test_legacy_endpoint_keeps_its_previous_shape(self):
        legacy = {"reps": 7, "resistance": "band-1"}
        self.assertEqual(clean_set(legacy), legacy)
        with self.assertRaisesRegex(ValueError, "Invalid work set fields"):
            clean_set({"durationSeconds": 20, "resistance": "bodyweight"})


if __name__ == "__main__":
    unittest.main()
