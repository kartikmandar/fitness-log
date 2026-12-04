import json
import unittest

from tools.import_catalog import ATTRIBUTION_URL, ROOT
from tools.openexercisedb_lineage import (
    ATTRIBUTION_PATH, COMPATIBILITY_CREDITS_PATH, HISTORICAL_AUTHORS_PATH, archived_title_credits, audit_projection,
    compare_legacy_compatibility, historical_author_notice, renamed_credit_manifest, retained_prior_authors,
    verify_release_notices,
)


class OpenExerciseDBLineageTests(unittest.TestCase):
    def test_legacy_recovery_distinguishes_publisher_edits_from_uncredited_source_names(self):
        rows = [{"id": f"oedb-{source}", "status": status}
                for source, status in ((1, "deprecated"), (2, "deprecated"), (3, "merged"))]
        original_names = {"1": "Legacy name", "2": "Retained name", "3": "Merged name"}
        retired = {"oedb-1": "Publisher edit", "oedb-2": "Retained name"}
        official = {1: (14, {"name": "Legacy name", "license_author": "Historical author", "license": 2})}

        def recovered_title(source):
            return {"exercise_id": source, "language": "en", "name": original_names[source]}

        evidence = compare_legacy_compatibility(retired, rows, original_names, recovered_title, official)
        self.assertEqual(evidence, [
            {"id": "oedb-1", "status": "deprecated", "legacy_matches_wger_english_title": True,
             "retained_title_edited_after_recovery": True},
            {"id": "oedb-2", "status": "deprecated", "retained_title_edited_after_recovery": False},
            {"id": "oedb-3", "status": "merged"},
        ])
        self.assertEqual(renamed_credit_manifest(evidence, official, {2: "CC-BY-SA-4.0"})["credits"], [
            {"id": "oedb-1", "translation_id": 14, "author": "Historical author", "license": "CC-BY-SA-4.0"},
        ])
        with self.assertRaisesRegex(ValueError, "First recovery title does not match.*oedb-2"):
            compare_legacy_compatibility(retired, rows, {**original_names, "2": "Different name"}, recovered_title, official)

    def test_retained_title_reconciles_supplied_previous_license_author_labels(self):
        source = {
            "name": "Previous title",
            "author_history": ["active author", "credited already", "prior@example.test", "m (imported from Feeel)"],
        }
        attribution = {"active author"}
        exercise_credits = {"credited already"}
        names = {"Current display name", "Previous title"}
        self.assertEqual(retained_prior_authors(source, "Previous title", names, attribution, exercise_credits),
                         ["m", "prior"])
        self.assertEqual(retained_prior_authors(source, "Changed upstream title", names, attribution, exercise_credits), [])
        self.assertEqual(retained_prior_authors(source, "Previous title", {"Current display name"},
                                               attribution, exercise_credits), [])

    def test_historical_only_label_cannot_be_an_active_source(self):
        source = {"id": "110", "name": "Old label", "status": "deprecated"}
        catalog = {
            "exercises": [{"source": {"id": "110", "attribution": ATTRIBUTION_URL}}],
            "retired": {"oedb-110": "Old label"},
        }
        with self.assertRaisesRegex(ValueError, "outside the reviewed OpenExerciseDB selection"):
            audit_projection(catalog, [source], None, None, set())

    def test_exact_archived_english_title_includes_an_uncredited_prior_author(self):
        legacy = {"id": 896, "language": 2, "license": 2, "name": "Dumbbell Push-Up",
                  "license_author": "", "author_history": ["M123", "Already credited"]}
        records = {"801": {"translations": [legacy, {**legacy, "id": 901, "language": 4},
                                            {**legacy, "id": 902, "name": "An earlier title"}]}}
        expected = [{"id": "oedb-801", "translation_id": 896, "author": "M123", "license": "CC-BY-SA-4.0"}]
        credits = archived_title_credits({"oedb-801": "Dumbbell Push-Up"}, records, 2,
                                         {2: "CC-BY-SA-4.0"}, {"Already credited"})
        self.assertEqual(credits, expected)
        self.assertEqual(json.loads((ROOT / HISTORICAL_AUTHORS_PATH).read_bytes())["archived_title_credits"], expected)

    def test_release_checks_pinned_attribution_and_rendered_history_notice(self):
        upstream = (ROOT / ATTRIBUTION_PATH).read_bytes()
        manifest = (ROOT / HISTORICAL_AUTHORS_PATH).read_bytes()
        compatibility = (ROOT / COMPATIBILITY_CREDITS_PATH).read_bytes()
        notice = (ROOT / "app/data/CATALOG-LICENSES.txt").read_bytes()
        verify_release_notices(upstream, manifest, compatibility, notice)
        with self.assertRaisesRegex(ValueError, "differs from the pinned source"):
            verify_release_notices(upstream + b"x", manifest, compatibility, notice)
        changed = notice.replace(historical_author_notice(json.loads(manifest)).encode("utf-8"), b"")
        with self.assertRaisesRegex(ValueError, "differs from the reviewed wger historical title authors"):
            verify_release_notices(upstream, manifest, compatibility, changed)

    def test_named_history_notice_refuses_contact_and_non_name_values(self):
        manifest = json.loads((ROOT / HISTORICAL_AUTHORS_PATH).read_bytes())
        for value in ("prior@example.test", "https://example.test", "name/x" + "1" * 24, "prior\nnew line"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "Invalid reviewed wger historical"):
                historical_author_notice({**manifest, "authors": [value]})
