import json
from pathlib import Path
import unittest
from unittest.mock import patch

from app.exercise_guides import load_exercise_guides


EXERCISE = "oedb-1407"
GUIDE = {
    "setup": "Stand in a wide stance.",
    "movement": "Sit over one foot and stand up again.",
    "check": "Keep both heels down.",
    "publisher": "Exercise Library",
    "url": "https://example.test/guide#step-2",
}


def load(text):
    with patch.object(Path, "read_text", return_value=text):
        return load_exercise_guides(Path("exercise-guides.json"), active_ids={EXERCISE})


class ExerciseGuideValidationTests(unittest.TestCase):
    def test_exact_active_id_and_fields(self):
        self.assertEqual(load(json.dumps({EXERCISE: GUIDE})), {EXERCISE: GUIDE})
        with self.assertRaisesRegex(ValueError, "not active"):
            load(json.dumps({"retired-exercise": GUIDE}))
        with self.assertRaisesRegex(ValueError, "unexpected or missing fields"):
            load(json.dumps({EXERCISE: {**GUIDE, "other": "Unexpected"}}))

    def test_duplicate_keys_are_rejected_at_both_levels(self):
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            load(f'{{"{EXERCISE}": {{}}, "{EXERCISE}": {{}}}}')
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            load(f'{{"{EXERCISE}": {{"setup": "One", "setup": "Two"}}}}')

    def test_prose_is_nonempty_bounded_and_printable_on_one_line(self):
        for value in ("", " ", " leading", "two\nlines", "two\u2028lines", "tab\there", "x" * 321, 42):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "invalid setup text"):
                load(json.dumps({EXERCISE: {**GUIDE, "setup": value}}))
        self.assertEqual(load(json.dumps({EXERCISE: {**GUIDE, "setup": "x" * 320}}))[EXERCISE]["setup"], "x" * 320)

    def test_references_require_credential_free_absolute_https(self):
        values = (
            "http://example.test/guide", "https:example.test/guide", "https:///guide",
            "https://person@example.test/guide", "https://person:secret@example.test/guide",
            "https://@example.test/guide", "https://site.test\\@other.test/guide",
            "https://exa mple.test/guide", "https://site.test:65536/guide",
        )
        for value in values:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "credential-free HTTPS"):
                load(json.dumps({EXERCISE: {**GUIDE, "url": value}}))
