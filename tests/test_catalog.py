from collections import Counter
from copy import deepcopy
import gzip
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import urlparse

from tools import catalog_growth, feeel_credits, import_catalog, report_catalog_provenance


class ExerciseCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blob = gzip.decompress(import_catalog.SNAPSHOT.read_bytes())
        cls.catalog = json.loads(import_catalog.CATALOG.read_bytes())
        cls.unreviewed = import_catalog.build_catalog(cls.blob, apply_review=False)
        cls.first_review = import_catalog.build_catalog(cls.blob, review_rounds=1)
        cls.second_review = import_catalog.build_catalog(cls.blob, review_rounds=2)
        cls.third_review = import_catalog.build_catalog(cls.blob, review_rounds=3)
        cls.fourth_review = import_catalog.build_catalog(cls.blob, review_rounds=4)
        cls.fifth_review = import_catalog.build_catalog(cls.blob, review_rounds=5)
        cls.sixth_review = import_catalog.build_catalog(cls.blob, review_rounds=6)

    def test_seed_matches_pinned_export(self):
        self.assertEqual(self.catalog, import_catalog.build_catalog(self.blob))
        self.assertEqual(self.catalog["schema_version"], 2)
        active = len(self.catalog["exercises"])
        self.assertEqual(active, self.catalog["counts"]["active"])
        self.assertGreaterEqual(active, 2000)
        rated = sum(self.catalog["counts"]["by_difficulty"].get(level, 0) for level in import_catalog.DIFFICULTY)
        self.assertGreaterEqual(rated, 2000)
        self.assertEqual(sum(self.catalog["counts"]["by_equipment"].values()), active)
        self.assertEqual(sum(self.catalog["counts"]["by_difficulty"].values()), active)

    def test_workoutdb_source_archive_rejects_additional_publisher_fields(self):
        source = catalog_growth.load_source(catalog_growth.SOURCE_PROFILES["workoutdb"])
        self.assertEqual(len(list(catalog_growth.workoutdb_rows(source))), source["approved"])
        for field, value in (("instructions", ["Example"]), ("media", {"image": "example"}),
                             ("muscles", {"primary": [], "secondary": {"media": "example"}})):
            with self.subTest(field=field):
                row = {**source["rows"][0], field: value}
                fixture = {**source, "rows": [row], "approved": 1}
                with self.assertRaisesRegex(ValueError, "Review Workout Database snapshot fields"):
                    list(catalog_growth.workoutdb_rows(fixture))

    def test_sled_push_keeps_its_historical_id_and_logging_without_its_old_source(self):
        legacy_id = "workoutdb-sprint-track-sled-push-7dfe7947b1"
        self.assertEqual(self.catalog["redirects"][legacy_id], "oedb-1523")
        push = next(row for row in self.catalog["exercises"] if row["id"] == "oedb-1523")
        self.assertEqual((push["tracking_type"], push["load_mode"]), ("distance_time", "external"))
        source = catalog_growth.load_source(catalog_growth.SOURCE_PROFILES["workoutdb"])
        source_ids = {row["id"] for row in source["rows"]}
        self.assertTrue({"sprint_track_sled_push", "foam_roller_foot_smr"}.isdisjoint(source_ids))
        self.assertTrue(all(alias["id"] != "sprint_track_sled_push" for alias in push.get("source_aliases", [])))

    def test_provenance_report_matches_catalog_and_legacy_ids(self):
        report_tool = import_catalog.ROOT / "tools" / "report_catalog_provenance.py"
        report = json.loads(subprocess.check_output([sys.executable, str(report_tool)]))
        self.assertEqual(report["catalog_counts"], self.catalog["counts"])
        self.assertEqual(set(report["rows"]), {item["id"] for item in self.catalog["exercises"]})
        credit = {item["id"]: item["additional_attribution"] for item in self.catalog["exercises"]
                  if "additional_attribution" in item}
        self.assertEqual({key: value["additional_attribution"] for key, value in report["rows"].items()
                          if "additional_attribution" in value}, credit)
        self.assertEqual({key: value["target"] for key, value in report["redirects"].items()}, self.catalog["redirects"])
        self.assertEqual(
            {key: value["historical_name"] for key, value in report["retired"].items()}, self.catalog["retired"],
        )
        self.assertEqual(
            sum("source_record" in value for value in report["redirects"].values()),
            sum(len(item.get("source_aliases", [])) for item in self.catalog["exercises"]),
        )
        source = self.catalog["sources"]["workoutdb"]
        cut = report["source_removal_projections"]["workoutdb"]
        surviving = [item for item in self.catalog["exercises"] if item["source"]["attribution"] != source["attribution"]]
        source_repo = source["url"] + "/"
        independently_rated = sum(
            item["difficulty"] in import_catalog.DIFFICULTY
            and not item.get("difficulty_evidence", {}).get("url", "").startswith(source_repo)
            for item in surviving
        )
        self.assertEqual(cut["retained_active_count"], len(surviving))
        self.assertEqual(cut["retained_rated_excluding_removed_source_evidence"], independently_rated)
        self.assertEqual(cut["removed_alias_references_on_survivors"], sum(
            alias["attribution"] == source["attribution"]
            for item in surviving for alias in item.get("source_aliases", [])
        ))

        for projection, repository, urls in (
            ("free-exercise-db", "https://github.com/yuhonas/free-exercise-db",
             ("https://github.com/yuhonas/free-exercise-db/", "https://raw.githubusercontent.com/yuhonas/free-exercise-db/")),
            ("pocket-yoga", "https://www.pocketyoga.com/", ("https://www.pocketyoga.com/",)),
        ):
            with self.subTest(projection=projection):
                cut = report["source_removal_projections"][f"{projection}-difficulty-evidence"]
                grades_lost = {item["id"] for item in self.catalog["exercises"]
                               if item.get("difficulty_evidence", {}).get("url", "").startswith(urls)}
                if projection == "free-exercise-db":
                    self.assertTrue(grades_lost)
                else:
                    self.assertFalse(grades_lost)
                self.assertEqual(set(cut["surviving_ids_with_removed_difficulty_evidence"]), grades_lost)
                self.assertEqual(cut["excluded_profiles"], [])
                self.assertEqual(cut["excluded_difficulty_sources"], [repository])
                self.assertEqual(cut["removed_primary_count"], 0)
                self.assertEqual(cut["retained_active_count"], self.catalog["counts"]["active"])
                self.assertEqual(cut["retained_rated_excluding_removed_source_evidence"],
                                 cut["retained_rated_before_evidence_review"] - len(grades_lost))
        pocket_yoga = report["source_removal_projections"]["pocket-yoga-difficulty-evidence"]
        self.assertGreaterEqual(pocket_yoga["retained_rated_excluding_removed_source_evidence"],
                                import_catalog.MINIMUM_RATED_EXERCISES)

    def test_grade_inputs_keep_the_independent_yoga_reviews(self):
        for manifest in catalog_growth.DIFFICULTY_REVIEW_ROUNDS:
            for rating in json.loads(manifest.read_text(encoding="utf-8"))["ratings"]:
                with self.subTest(id=rating["id"]):
                    self.assertNotEqual(rating.get("publisher"), "Pocket Yoga")
                    self.assertNotIn(urlparse(rating.get("url", "")).hostname,
                                     {"pocketyoga.com", "www.pocketyoga.com"})

        exercises = {row["id"]: row for row in self.catalog["exercises"]}
        for id_, level in {
            "openbody-downward-dog": "beginner", "openyoga-bound-side-angle": "advanced",
            "openyoga-floating-stick": "advanced", "openyoga-ardha-chandrachapasana-prep": "advanced",
            "openyoga-humble-flamingo": "intermediate", "openyoga-eka-pada-utkatasana-1": "intermediate",
            "openyoga-eka-pada-utkatasana-2": "intermediate", "openyoga-eka-pada-uttanasana-2": "intermediate",
            "openyoga-seated-forward-bend-iii": "intermediate", "openyoga-indudalasana": "beginner",
            "openyoga-standing-hand-to-big-toe": "advanced", "openyoga-supine-straddle": "intermediate",
        }.items():
            with self.subTest(id=id_):
                self.assertEqual(exercises[id_]["difficulty"], level)
                self.assertIn("difficulty_evidence", exercises[id_])

        for id_ in (
            "bound-revolved-chair", "extended-standing-hand-to-big-toe", "head-to-knee-iii", "locust-ii", "locust-iii",
            "revolved-bird-of-paradise", "revolved-half-moon", "revolved-standing-hand-to-big-toe",
            "revolved-wide-legged-forward-bend", "toe-stand", "patan-vrikshasana",
        ):
            with self.subTest(id=id_):
                row = exercises[f"openyoga-{id_}"]
                self.assertEqual(row["difficulty"], "unknown")
                self.assertNotIn("difficulty_evidence", row)

    def test_provenance_repository_identity_normalizes_raw_links_without_collapsing_repositories(self):
        identify = report_catalog_provenance.repository_url
        repository = identify("https://github.com/yuhonas/free-exercise-db/blob/main/LICENSE.md")
        self.assertEqual(identify("https://raw.githubusercontent.com/Yuhonas/Free-Exercise-DB/main/record.json"), repository)
        self.assertEqual(identify("https://codeload.github.com/yuhonas/free-exercise-db/tar.gz/ref"), repository)
        self.assertEqual(identify("https://github.com/yuhonas/free-exercise-db.git"), repository)
        self.assertNotEqual(identify("https://raw.githubusercontent.com/yuhonas/another-repo/main/record.json"), repository)

    def test_revolved_easy_poses_keep_separate_form_grade_and_source(self):
        active = {item["id"]: item for item in self.catalog["exercises"]}
        bound = active["openyoga-parivritta-baddha-sukhasana"]
        unbound = active["openyoga-parivritta-sukhasana"]
        self.assertEqual((bound["name"], bound["difficulty"], bound["aliases"]),
                         ("Revolved Bound Easy Pose", "unknown", ["Parivritta Baddha Sukhasana"]))
        self.assertEqual((unbound["name"], unbound["difficulty"], unbound["aliases"]),
                         ("Revolved Easy Pose", "beginner", ["Parivritta Sukhasana", "Parivrtta Sukhasana"]))
        self.assertNotIn("difficulty_evidence", bound)
        self.assertEqual(unbound["difficulty_evidence"]["publisher"], "Tummee")
        self.assertEqual(unbound["difficulty_evidence"]["basis"], "published-rating")
        for item in (bound, unbound):
            self.assertNotIn(item["id"], self.catalog["redirects"])
            self.assertNotIn("source_aliases", item)
            self.assertEqual((item["equipment"], item["tracking_type"], item["load_mode"], item["laterality"]),
                             (["bodyweight"], "time", "bodyweight", "unknown"))
            self.assertEqual(item["source"]["id"], item["id"].removeprefix("openyoga-"))
            self.assertEqual(item["source"]["license"], "CC-BY-SA-4.0")
        seated_twist = active["openyoga-seated-twist"]
        self.assertIn("Ardha Matsyendrasana", seated_twist["aliases"])
        self.assertEqual(self.catalog["redirects"]["openactivity-lib-1788132443491-mlmj2t"], seated_twist["id"])

    def test_excluded_source_keys_resolve_only_through_manifest(self):
        self.assertNotIn("openactivity", self.catalog["sources"])
        active = {item["id"]: item for item in self.catalog["exercises"]}
        self.assertFalse(any(key.startswith("openactivity-") for key in active))
        self.assertNotIn("openworkoutsystem/open-activity-library", json.dumps(list(active.values())).lower())
        compatibility = json.loads(catalog_growth.LEGACY_ACTIVITY_IDS.read_bytes())
        redirects = {key: value for key, value in self.catalog["redirects"].items() if key.startswith("openactivity-")}
        retired = {key: value for key, value in self.catalog["retired"].items() if key.startswith("openactivity-")}
        self.assertEqual(redirects, compatibility["redirects"])
        self.assertEqual(retired, compatibility["retired"])
        tracking = {key: value for key, value in self.catalog["retired_tracking"].items() if key.startswith("openactivity-")}
        self.assertEqual(tracking, compatibility["tracking"])
        self.assertEqual(tracking.keys(), retired.keys())
        self.assertEqual(len(retired) + len(redirects), 135)
        self.assertTrue(active.keys() >= set(redirects.values()))
        self.assertEqual(active["openbody-air-bike"]["difficulty"], "unknown")
        self.assertNotIn("difficulty_evidence", active["openbody-air-bike"])
        self.assertEqual(active["openbody-carioca"]["difficulty_evidence"]["publisher"], "Foundations First Athletics")
        assisted_pullup = active["openbody-pull-up-band-assisted-3e8addc4e3"]
        self.assertEqual(assisted_pullup["difficulty"], "intermediate")
        self.assertEqual(assisted_pullup["difficulty_evidence"]["publisher"], "National Academy of Sports Medicine")

    def test_feeel_credits_are_independent_of_active_aliases_and_difficulty(self):
        data = feeel_credits.MANIFEST.read_bytes()
        notice = import_catalog.CATALOG_NOTICES.read_text(encoding="utf-8")
        feeel_credits.verify_credits(self.catalog, data, notice)
        expected = feeel_credits.load_credits(data)
        self.assertEqual(len(expected), 23)
        active = {item["id"]: item for item in self.catalog["exercises"]}
        for id_, credit in expected.items():
            self.assertEqual(active[id_]["source"]["attribution"], import_catalog.ATTRIBUTION_URL)
            self.assertEqual(credit["scope"], "english_exercise_record")
            self.assertIn("Miroslav Mazel", credit["contributors"])
        self.assertEqual(expected["oedb-1019"]["translation_id"], 1923)
        self.assertEqual(expected["oedb-1020"]["contributors"], ["paolo.dev", "Miroslav Mazel"])
        self.assertEqual((active["oedb-1019"]["tracking_type"], active["oedb-1020"]["tracking_type"]), ("time", "bodyweight_reps"))
        for id_, incorrect in catalog_growth.BASE_INCORRECT_ALIASES.items():
            self.assertTrue(incorrect.isdisjoint(active[id_]["aliases"]))
        self.assertIn("Step-Up", active["oedb-981"]["aliases"])

    def test_legacy_manifest_refuses_unknown_targets(self):
        legacy = "openactivity-lib-1788127154785-e8w69v"
        invalid = {"schema_version": 1, "redirects": {legacy: "oedb-missing"}, "retired": {}, "tracking": {}}
        catalog = {"redirects": {}, "retired": {}}
        with TemporaryDirectory() as output:
            manifest = Path(output) / "legacy.json"
            manifest.write_text(json.dumps(invalid), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "redirect target"):
                catalog_growth.add_legacy_ids(catalog, {"oedb-103": {}}, manifest, r"openactivity-lib-[0-9]{13}-[a-z0-9]{6}")
        self.assertEqual(catalog, {"redirects": {}, "retired": {}})

    def test_legacy_manifest_refuses_tracking_for_nonretired_ids(self):
        legacy = "openactivity-lib-1788127154785-e8w69v"
        invalid = {"schema_version": 1, "redirects": {legacy: "oedb-103"}, "retired": {},
                   "tracking": {legacy: {"tracking_type": "time", "load_mode": "bodyweight"}}}
        catalog = {"redirects": {}, "retired": {}}
        with TemporaryDirectory() as output:
            manifest = Path(output) / "legacy.json"
            manifest.write_text(json.dumps(invalid), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "tracking defaults"):
                catalog_growth.add_legacy_ids(catalog, {"oedb-103": {}}, manifest, r"openactivity-lib-[0-9]{13}-[a-z0-9]{6}")
        self.assertEqual(catalog, {"redirects": {}, "retired": {}})

    def test_wger_reduction_removes_full_rows_before_generation_and_requires_the_original_pin(self):
        reduced = json.loads(self.blob)
        source = self.catalog["sources"]["openexercisedb"]
        self.assertEqual(source["sha256"], import_catalog.SOURCE_SHA256)
        self.assertEqual(source["snapshot_sha256"], hashlib.sha256(self.blob).hexdigest())
        self.assertTrue(import_catalog.EXCLUDED_IDS.isdisjoint(row["id"] for row in reduced["records"]))
        rows = [dict(row, source_only_field="Unneeded upstream field") for row in reduced["records"]]
        for row in rows:
            if row["status"] == "active":
                row["equipment"] = [dict(item, kind="setup") for item in row["equipment"]]
                row["muscles"] = [*row["muscles"], {"id": "fixture", "role": "stabilizer"}]
            else:
                row["names"] = {"en": "Unneeded upstream alias"}
        simulated_full = json.dumps({**reduced, "records": rows + [
            {"id": id_, "names": {"en": "Sensitive source row"}} for id_ in sorted(import_catalog.EXCLUDED_IDS)
        ]}, ensure_ascii=False).encode("utf-8")
        with self.assertRaisesRegex(ValueError, "Original OpenExerciseDB checksum changed"):
            import_catalog.reduce_source(simulated_full)
        with patch.object(import_catalog, "SOURCE_SHA256", hashlib.sha256(simulated_full).hexdigest()):
            self.assertEqual(import_catalog.reduce_source(simulated_full), self.blob)

        unprojected = json.dumps({**reduced, "records": rows}, ensure_ascii=False).encode("utf-8")
        with patch.object(import_catalog, "SNAPSHOT_SHA256", hashlib.sha256(unprojected).hexdigest()):
            with self.assertRaisesRegex(ValueError, "outside the reviewed OpenExerciseDB projection"):
                import_catalog.decode_source(unprojected)

    def test_pinned_wger_credit_from_history_stays_out_of_active_lineage_counts(self):
        historic = "oedb-1324"
        source = {"id": 1324, "license": {"short_name": "CC-BY-SA 4"}, "license_author": "fixture-contributor",
                  "translations": [{"id": 2297, "language": 2, "license_author": "fixture-contributor"}],
                  "images": [], "videos": []}
        snapshot = {"data": {"exerciseinfo": [source], "language": [{"id": 2, "short_name": "en"}]}}
        blob = gzip.compress(json.dumps(snapshot).encode())
        with patch.object(report_catalog_provenance, "verified_bytes", return_value=blob):
            lineage = report_catalog_provenance.wger_lineage(None, {}, {historic: {"origin_profile": "openexercisedb"}})
        self.assertEqual(lineage["primary_ids_matched"], 0)
        self.assertEqual(lineage["author_field_counts"], {})
        historical = lineage["historical_rows"][historic]
        self.assertEqual(historical["author_field"], "author_field_present")
        self.assertEqual(historical["english_translations"], [
            {"id": 2297, "credit_matches_base_exercise": True, "has_separate_derivative_source": False},
        ])
        self.assertEqual(historical["upstream_image_count"] + historical["upstream_video_count"], 0)

    def test_wger_legacy_names_tracking_and_exact_redirects_are_compatible(self):
        active = {item["id"]: item for item in self.catalog["exercises"]}
        compatibility = json.loads(catalog_growth.LEGACY_WGER_IDS.read_bytes())
        keys = {f"oedb-{id_}" for id_ in import_catalog.EXCLUDED_IDS}
        self.assertEqual(keys, compatibility["redirects"].keys() | compatibility["retired"].keys())
        self.assertTrue(keys.isdisjoint(active))
        for field in ("redirects", "retired", "tracking"):
            values = self.catalog[field if field != "tracking" else "retired_tracking"]
            self.assertEqual({key: value for key, value in values.items() if key in keys}, compatibility[field])
        for row in active.values():
            for record in [row["source"], *row.get("source_aliases", [])]:
                if record["attribution"] == import_catalog.ATTRIBUTION_URL:
                    self.assertNotIn(record["id"], import_catalog.EXCLUDED_IDS)
        curl = active[self.catalog["redirects"]["oedb-202"]]
        self.assertEqual((curl["tracking_type"], curl["laterality"], curl["difficulty"]), ("weight_reps", "unilateral", "beginner"))
        self.assertEqual(curl["equipment"], ["dumbbell", "flat_bench"])
        plank = active[self.catalog["redirects"]["oedb-580"]]
        self.assertEqual(self.catalog["redirects"]["oedb-2509"], plank["id"])
        self.assertEqual((plank["tracking_type"], plank["laterality"], plank["difficulty"]), ("time", "unilateral", "unknown"))
        self.assertIn("form_evidence", plank)
        self.assertNotIn("difficulty_evidence", plank)
        self.assertNotIn("openbody-side-plank", self.catalog["redirects"])
        self.assertNotIn("openyoga-side-plank", self.catalog["redirects"])

    def test_reviewed_lunges_keep_legacy_ids_and_only_attach_independent_form_evidence(self):
        active = {item["id"]: item for item in self.catalog["exercises"]}
        forward = "fitnesslog-alternating-forward-lunge"
        reverse = "fitnesslog-barbell-reverse-lunge"
        walking = "openbody-lunge-barbell-walking-b3828ccacc"
        for old, target in {
            "oedb-802": walking,
            "oedb-984": forward,
            "openactivity-lib-1788127150848-3p7f4b": forward,
            "oedb-1830": reverse,
        }.items():
            with self.subTest(old=old):
                self.assertEqual(self.catalog["redirects"][old], target)
                self.assertNotIn(old, active)
        self.assertNotIn(walking, self.catalog["redirects"])
        for target, gear, tracking, load, level in (
            (forward, "bodyweight", "bodyweight_reps", "bodyweight", "unknown"),
            (reverse, "barbell", "weight_reps", "external", "intermediate"),
            (walking, "barbell", "weight_reps", "external", "unknown"),
        ):
            with self.subTest(target=target):
                row = active[target]
                self.assertEqual((row["equipment"], row["tracking_type"], row["load_mode"], row["laterality"], row["difficulty"]),
                                 ([gear], tracking, load, "alternating", level))
        historic = "oedb-1324"
        self.assertNotIn(historic, active)
        self.assertNotIn(historic, self.catalog["redirects"])
        self.assertEqual(self.catalog["retired"][historic], "Bodyweight Lunge")
        self.assertEqual(self.catalog["retired_tracking"][historic], {
            "tracking_type": "bodyweight_reps", "load_mode": "bodyweight",
        })
        self.assertIn("1324", {row["id"] for row in json.loads(self.blob)["records"]})
        self.assertFalse(any(alias["id"] == "1324" for row in active.values() for alias in row.get("source_aliases", [])))
        self.assertNotIn("source_aliases", active[forward])
        self.assertEqual(active[forward]["form_evidence"]["publisher"], "American Council on Exercise")
        self.assertNotIn("difficulty_evidence", active[forward])
        self.assertEqual(active[reverse]["difficulty_evidence"]["publisher"], "Muscle & Strength")
        self.assertEqual(active[walking]["form_evidence"]["basis"], "verified-form")
        self.assertNotIn("difficulty_evidence", active[walking])
        self.assertEqual(self.catalog["redirects"]["openactivity-lib-1788127151571-sjrdpi"], "oedb-981")
        self.assertEqual(active["oedb-981"]["equipment"], ["bodyweight", "chair"])

    def test_reviewed_swim_drills_keep_saved_fields_and_require_exact_gear(self):
        active = {row["id"]: row for row in self.catalog["exercises"]}
        for old, target, gear, tracking, laterality, level in (
            ("oedb-2481", "openbody-swim-kick-kickboard-dbd1aeb947", ["kickboard", "pool"], "distance_time", "alternating", "beginner"),
            ("oedb-2482", "fitnesslog-standing-swim-exhale-bobs", ["pool"], "time", "bilateral", "beginner"),
            ("oedb-2483", "fitnesslog-pool-wall-side-breathing", ["pool", "wall"], "time", "alternating", "beginner"),
            ("oedb-2485", "fitnesslog-freestyle-stroke-and-roll", ["pool"], "distance_time", "alternating", "intermediate"),
        ):
            with self.subTest(old=old):
                self.assertEqual(self.catalog["redirects"][old], target)
                row = active[target]
                self.assertEqual((row["equipment"], row["tracking_type"], row["laterality"], row["difficulty"],
                                  row["load_mode"], row["equipment_group"]),
                                 (gear, tracking, laterality, level, "bodyweight", "full_gym"))
        self.assertEqual(active["openbody-swim-kick-kickboard-dbd1aeb947"]["source"]["license"], "CC0-1.0")
        board_drill = active["fitnesslog-kickboard-side-kick-breathing"]
        self.assertEqual((board_drill["name"], board_drill["equipment"], board_drill["tracking_type"], board_drill["laterality"]),
                         ("One-Hand Kickboard Side-Kick Breathing", ["kickboard", "pool"], "distance_time", "unilateral"))
        for old, name, tracking in (
            ("oedb-2480", "Easy Continuous Swim (Freestyle)", "distance_time"),
            ("oedb-2484", "Side-Kick Breathing with Kickboard", "distance_time"),
            ("oedb-2486", "Deep-Water Recovery Bobbing", "time"),
            ("oedb-2487", "Cool-Down Swim", "distance_time"),
        ):
            with self.subTest(old=old):
                self.assertNotIn(old, self.catalog["redirects"])
                self.assertEqual(self.catalog["retired"][old], name)
                self.assertEqual(self.catalog["retired_tracking"][old], {"tracking_type": tracking, "load_mode": "bodyweight"})

    def test_reviewed_equipment_sources_keep_redirects_and_measurements(self):
        active = {item["id"]: item for item in self.catalog["exercises"]}
        for old, target, equipment, tracking, load_mode, laterality in (
            ("oedb-1204", "oedb-624", "cardio_machine", "distance_time", "bodyweight", "alternating"),
            ("oedb-1752", "oedb-1707", "cable", "weight_reps", "external", "unilateral"),
            ("oedb-1753", "oedb-1807", "cable", "weight_reps", "external", "unilateral"),
            ("oedb-1935", "fitnesslog-machine-belt-squat", "machine", "weight_reps", "external", "bilateral"),
        ):
            with self.subTest(old=old):
                self.assertEqual(self.catalog["redirects"][old], target)
                item = active[target]
                self.assertEqual((item["equipment"], item["tracking_type"], item["load_mode"], item["laterality"]),
                                 ([equipment], tracking, load_mode, laterality))
        self.assertNotIn("oedb-1807", self.catalog["redirects"])
        self.assertEqual(self.catalog["redirects"]["openactivity-lib-1788127168254-8qspnb"], "oedb-624")
        self.assertEqual(self.catalog["redirects"]["openbody-lateral-raise-cable-b918e55473"], "oedb-1707")
        lateral_raise = active["oedb-1807"]
        self.assertEqual(lateral_raise["difficulty"], "unknown")
        self.assertEqual(lateral_raise["form_evidence"]["basis"], "verified-form")
        self.assertNotIn("difficulty_evidence", lateral_raise)

    def test_reviewed_spinal_mobility_keeps_historical_measurement_and_aliases(self):
        active = {item["id"]: item for item in self.catalog["exercises"]}
        old_cat_cow = "oedb-1938"
        self.assertNotIn(old_cat_cow, self.catalog["redirects"])
        self.assertEqual(self.catalog["retired"][old_cat_cow], "Cat-Cow Stretch")
        self.assertEqual(self.catalog["retired_tracking"][old_cat_cow], {
            "tracking_type": "bodyweight_reps", "load_mode": "bodyweight",
        })
        self.assertEqual(active["openbody-cat-cow"]["tracking_type"], "time")
        rotations = "fitnesslog-neck-controlled-articular-rotations"
        for id_ in ("oedb-1939", "oedb-1943"):
            with self.subTest(id=id_):
                self.assertEqual(self.catalog["redirects"][id_], rotations)
        self.assertEqual(active[rotations]["tracking_type"], "bodyweight_reps")
        self.assertEqual(active[rotations]["difficulty_evidence"]["publisher"], "NeckCare")

    def test_final_wger_review_keeps_each_history_key_and_effective_tracking_mode(self):
        active = {item["id"]: item for item in self.catalog["exercises"]}
        self.assertIn("oedb-1650", active)
        self.assertEqual(active["openbody-triceps-extension-cable-one-2c0d152f82"]["name"],
                         "Underhand Single-Arm Cable Pressdown")
        incline = active["openbody-bench-press-barbell-incline-0e820dd91a"]
        self.assertEqual(incline["equipment"], ["barbell", "incline_bench"])
        self.assertEqual(incline["form_evidence"]["basis"], "verified-form")
        for id_, name, tracking, load in (
            ("oedb-1737", "Assisted chin-ups", "bodyweight_reps", "assisted"),
            ("oedb-1919", "Extreme Chest Stretch", "time", "bodyweight"),
            ("oedb-1778", "Barbell Incline Bench Press", "weight_reps", "external"),
            ("oedb-1793", "Incline Bench Press (Steep)", "weight_reps", "external"),
            ("oedb-1800", "Incline Bench Press (Steep, Slow)", "weight_reps", "external"),
            ("oedb-538", "Incline Bench Press - Barbell", "weight_reps", "external"),
            ("openbody-side-bend-dumbbell-4ad49557b0", "Dumbbell Side Bend", "weight_reps", "external"),
        ):
            with self.subTest(id_=id_):
                self.assertNotIn(id_, active)
                self.assertNotIn(id_, self.catalog["redirects"])
                self.assertEqual(self.catalog["retired"][id_], name)
                self.assertEqual(self.catalog["retired_tracking"][id_], {
                    "tracking_type": tracking, "load_mode": load,
                })
        recruitment = active[self.catalog["redirects"]["oedb-1216"]]
        self.assertEqual((recruitment["equipment"], recruitment["tracking_type"], recruitment["laterality"]),
                         (["hangboard"], "time", "unilateral"))

    def test_second_wger_tranche_preserves_exact_tracking_and_removes_search_aliases(self):
        active = {item["id"]: item for item in self.catalog["exercises"]}
        replacements = {
            "oedb-985": ("openbody-push-up-side-plank-9abc13d450", "bodyweight_reps", "CC0-1.0"),
            "oedb-1833": ("fitnesslog-hips-up-bilateral-slider-curl", "bodyweight_reps", "CC-BY-SA-4.0"),
            "oedb-993": ("oedb-595", "time", "CC-BY-SA-4.0"),
            "oedb-999": ("oedb-1102", "bodyweight_reps", "CC-BY-SA-4.0"),
            "oedb-987": ("oedb-986", "bodyweight_reps", "CC-BY-SA-4.0"),
            "oedb-989": ("oedb-988", "bodyweight_reps", "CC-BY-SA-4.0"),
            "oedb-991": ("oedb-1907", "bodyweight_reps", "CC-BY-SA-4.0"),
            "oedb-992": ("oedb-1907", "bodyweight_reps", "CC-BY-SA-4.0"),
            "oedb-1009": ("oedb-1008", "time", "CC-BY-SA-4.0"),
            "oedb-1014": ("oedb-1013", "time", "CC-BY-SA-4.0"),
            "oedb-1021": ("oedb-1203", "bodyweight_reps", "CC-BY-SA-4.0"),
            "oedb-1914": ("oedb-1808", "time", "CC-BY-SA-4.0"),
        }
        for old, (canonical, tracking, license_) in replacements.items():
            with self.subTest(old=old):
                self.assertEqual(self.catalog["redirects"][old], canonical)
                item = active[canonical]
                self.assertEqual((item["tracking_type"], item["load_mode"], item["source"]["license"]),
                                 (tracking, "bodyweight", license_))
        titles = {title for row in active.values() for title in [row["name"], *row["aliases"]]}
        self.assertTrue({
            "Side Lunge (Right)", "Bulgarian Split Squat (Right)", "Right Levator Scapulae Stretch",
            "Right-Leg Calf Raise", "Floor Glider Hamstring Curls", "Diaphragmatic Breathing (Belly Breathing)",
        }.isdisjoint(titles))
        self.assertEqual(self.catalog["retired"]["oedb-1940"], "Diaphragmatic Breathing (Belly Breathing)")
        self.assertEqual(self.catalog["retired_tracking"]["oedb-1940"], {"tracking_type": "time", "load_mode": "bodyweight"})

    def test_third_wger_tranche_keeps_equipment_tracking_and_credited_sources(self):
        active = {item["id"]: item for item in self.catalog["exercises"]}
        replacements = {
            "oedb-996": ("openbody-mountain-climber", "time", "bodyweight", "alternating",
                         ["bodyweight", "mat"], "beginner", "openbody", "mountain-climber"),
            "oedb-1001": ("openyoga-plank", "time", "bodyweight", "bilateral",
                          ["bodyweight", "mat"], "unknown", "openyoga", "plank"),
            "oedb-1002": ("fitnesslog-childs-pose-arms-forward", "time", "bodyweight", "bilateral",
                          ["bodyweight", "mat"], "beginner", "fitnesslog", "childs-pose-arms-forward"),
            "oedb-1003": ("fitnesslog-kettlebell-deadlift-hip-width", "weight_reps", "external", "bilateral",
                          ["kettlebell"], "beginner", "fitnesslog", "kettlebell-deadlift-hip-width"),
            "oedb-1006": ("fitnesslog-finger-assisted-chin-tuck", "bodyweight_reps", "bodyweight", "bilateral",
                          ["bodyweight"], "beginner", "fitnesslog", "finger-assisted-chin-tuck"),
            "oedb-1012": ("oedb-1192", "weight_reps", "external", "alternating",
                          ["dumbbell"], "beginner", "openexercisedb", "1192"),
            "oedb-1104": ("openbody-walk", "distance_time", "bodyweight", "alternating",
                          ["bodyweight"], "beginner", "openbody", "walk"),
            "oedb-1754": ("oedb-1602", "weight_reps", "external", "bilateral",
                          ["dumbbell"], "beginner", "openexercisedb", "1602"),
            "oedb-1832": ("openbody-support-hold-rings-4492a98368", "time", "bodyweight", "bilateral",
                          ["gymnastic_rings"], "intermediate", "openbody", "support-hold.rings"),
        }
        for old, (canonical, tracking, load, sides, equipment, level, profile, origin) in replacements.items():
            with self.subTest(old=old):
                self.assertEqual(self.catalog["redirects"][old], canonical)
                item = active[canonical]
                self.assertEqual((item["tracking_type"], item["load_mode"], item["laterality"],
                                  item["equipment"], item["difficulty"]), (tracking, load, sides, equipment, level))
                source_profile = self.catalog["sources"][profile]
                self.assertEqual(item["source"]["id"], origin)
                self.assertEqual(item["source"]["attribution"], source_profile["attribution"])
                self.assertEqual(item["source"]["license"], source_profile["license"])

        high_plank = active["openyoga-plank"]
        self.assertIn("form_evidence", high_plank)
        self.assertNotIn("difficulty_evidence", high_plank)
        self.assertEqual(high_plank["form_evidence"]["basis"], "verified-form")
        for id_ in ("openbody-mountain-climber", "openbody-walk", "openbody-support-hold-rings-4492a98368"):
            self.assertIn("difficulty_evidence", active[id_])
        for old, canonical in {
            "openactivity-lib-1773070890279-znlgak": "fitnesslog-childs-pose-arms-forward",
            "openactivity-lib-1774765233035-hfoj5n": "openbody-walk",
            "openactivity-lib-1788127167222-xq02da": "openbody-walk",
        }.items():
            self.assertEqual(self.catalog["redirects"][old], canonical)
        for id_ in ("openbody-childs-pose", "openyoga-childs"):
            self.assertNotIn(id_, active)
            self.assertNotIn(id_, self.catalog["redirects"])
            self.assertEqual(self.catalog["retired_tracking"][id_], {"tracking_type": "time", "load_mode": "bodyweight"})
            self.assertIn(id_, self.catalog["retired"])
        self.assertIn("oedb-1020", active.keys())
        self.assertNotIn("oedb-1020", self.catalog["redirects"])

    def test_distinct_historical_yoga_poses_keep_timed_bodyweight_logging(self):
        archived_ids = (
            "openyoga-both-feet-behind-the-head-ii",
            "openyoga-dancer",
            "openyoga-foot-behind-the-head-ii",
            "openyoga-head-to-knee-ii",
            "openyoga-paripurna-bhujangasana",
            "openyoga-pigeon",
            "openyoga-standing-half-bound-lotus-forward-bend",
            "openyoga-supine-hand-to-big-toe",
            "openyoga-supported-shoulder-stand",
            "openyoga-vishama-setu-bandha-sarvangasana",
            "openyoga-vrikshasana-namaskar",
            "openyoga-wide-legged-forward-bend-ii",
            "openyoga-wide-legged-forward-bend-iv",
            "openyoga-wind-removing",
        )
        profile = catalog_growth.SOURCE_PROFILES["openyoga"]
        source_titles = {f"openyoga-{row['id']}": row["name"] for row in catalog_growth.load_source(profile)}
        active_ids = {row["id"] for row in self.catalog["exercises"]}
        merged_origins = {
            source["id"] for row in self.catalog["exercises"] for source in row.get("source_aliases", [])
            if source["url"].startswith(profile["url"] + "/")
        }
        for identity in archived_ids:
            with self.subTest(identity=identity):
                self.assertNotIn(identity, active_ids)
                self.assertNotIn(identity, self.catalog["redirects"])
                self.assertNotIn(identity.removeprefix("openyoga-"), merged_origins)
                self.assertEqual(self.catalog["retired"][identity], source_titles[identity])
                self.assertEqual(self.catalog["retired_tracking"][identity], {
                    "tracking_type": "time", "load_mode": "bodyweight",
                })

    def test_yoga_holds_do_not_resolve_to_repetition_exercises(self):
        archived = {"openyoga-bird-dog": "Bird Dog", "openyoga-side-lunge": "Side Lunge",
                    "openyoga-standing-hinge": "Standing Hinge"}
        active = {row["id"]: row for row in self.catalog["exercises"]}
        for identity, title in archived.items():
            self.assertNotIn(identity, self.catalog["redirects"])
            self.assertEqual(self.catalog["retired"][identity], title)
            self.assertEqual(self.catalog["retired_tracking"][identity], {
                "tracking_type": "bodyweight_reps", "load_mode": "bodyweight",
            })
        for identity, target in self.catalog["redirects"].items():
            if identity.startswith("openyoga-"):
                self.assertEqual((active[target]["tracking_type"], active[target]["load_mode"]),
                                 ("time", "bodyweight"), identity)

    def test_spider_curl_source_conflict_preserves_the_historical_record(self):
        spider_curls = [row for row in self.catalog["exercises"] if row["name"] == "Dumbbell Spider Curl"]
        self.assertEqual([row["id"] for row in spider_curls], ["oedb-1465"])
        row = spider_curls[0]
        self.assertEqual(row["equipment"], ["dumbbell", "incline_bench"])
        self.assertEqual((row["tracking_type"], row["load_mode"], row["difficulty"]), ("weight_reps", "external", "intermediate"))
        self.assertEqual((row["source"]["id"], row["source"]["license"]), ("1465", "CC-BY-SA-4.0"))
        self.assertNotIn("oedb-1931", self.catalog["redirects"])
        self.assertEqual(self.catalog["retired"]["oedb-1931"], "Dumbbell Spider Curl")
        self.assertEqual(self.catalog["retired_tracking"]["oedb-1931"], {"tracking_type": "weight_reps", "load_mode": "external"})

    def test_cossack_squat_source_conflict_preserves_the_historical_record(self):
        rows = {row["id"]: row for row in self.catalog["exercises"]}
        self.assertEqual([row["id"] for row in rows.values() if row["name"].casefold() == "cossack squat"], ["oedb-1407"])
        self.assertEqual(rows["oedb-1407"]["equipment"], ["bodyweight"])
        self.assertNotIn("oedb-1948", rows)
        self.assertNotIn("oedb-1948", self.catalog["redirects"])
        self.assertEqual(self.catalog["retired"]["oedb-1948"], "Cossack Squat")
        self.assertEqual(self.catalog["retired_tracking"]["oedb-1948"], {"tracking_type": "bodyweight_reps", "load_mode": "bodyweight"})

    def test_exact_gear_reviews_preserve_existing_logging_types(self):
        rows = {row["id"]: row for row in self.catalog["exercises"]}
        manifest = json.loads(catalog_growth.EQUIPMENT_REVIEWS.read_bytes())
        reviewed = {row["id"]: row for row in manifest["rows"] if row.get("preserve_logging")}
        expected = {"oedb-279", "oedb-623", "oedb-1092", "oedb-1575", "oedb-2494",
                    "openbody-lateral-raise-dumbbell-incli-771b3cc033", "openbody-row-barbell-cambered-7bd8c9b730",
                    "openbody-air-bike", "openbody-run-deep-water-a9e8b0daab", "openbody-swim-kick",
                    "openbody-reverse-fly-dumbbell-seated-d3faedead5"}
        self.assertTrue(expected <= reviewed.keys())
        for id_ in expected:
            with self.subTest(id=id_):
                row = rows[id_]
                self.assertEqual(row["equipment"], reviewed[id_]["equipment"])
                for field in ("tracking_type", "load_mode"):
                    self.assertEqual(row[field], reviewed[id_]["before"][field])
                self.assertNotIn(id_, self.catalog["redirects"])
        shoulder = rows["openbody-lateral-raise-dumbbell-incli-771b3cc033"]
        self.assertEqual(shoulder["movement_pattern"], "scapular_protraction")
        self.assertEqual(shoulder["muscles"]["primary"], ["serratus_anterior"])
        knee_extension = rows["oedb-2494"]
        self.assertEqual(knee_extension["equipment"], ["band_anchor", "resistance_band"])
        self.assertEqual((knee_extension["equipment_group"], knee_extension["difficulty"], knee_extension["laterality"]),
                         ("minimal_equipment", "beginner", "unilateral"))

    def test_reviewed_cardio_and_seated_raise_use_the_verified_setup(self):
        rows = {row["id"]: row for row in self.catalog["exercises"]}
        setups = {
            "openbody-air-bike": ("air-bike", ["air_bike"]),
            "openbody-run-deep-water-a9e8b0daab": ("run.deep-water", ["pool"]),
            "openbody-swim-kick": ("swim-kick", ["pool"]),
        }
        for id_, (source_id, equipment) in setups.items():
            with self.subTest(id=id_):
                exercise = rows[id_]
                self.assertEqual(exercise["source"]["id"], source_id)
                self.assertEqual((exercise["equipment"], exercise["equipment_group"], exercise["difficulty"]),
                                 (equipment, "full_gym", "unknown"))
                self.assertEqual(exercise["tracking_type"], "distance_time")
        seated = rows["openbody-reverse-fly-dumbbell-seated-d3faedead5"]
        self.assertEqual(seated["source"]["id"], "reverse-fly.dumbbell.seated")
        self.assertEqual((seated["equipment"], seated["equipment_group"], seated["difficulty"]),
                         (["dumbbell", "flat_bench"], "minimal_equipment", "intermediate"))
        self.assertEqual((seated["tracking_type"], seated["load_mode"]), ("weight_reps", "external"))
        evidence = seated["difficulty_evidence"]
        self.assertEqual((evidence["basis"], evidence["publisher"]), ("published-rating", "Free Exercise DB"))
        self.assertTrue(evidence["url"].endswith("/exercises/Seated_Bent-Over_Rear_Delt_Raise.json"))

    def test_rated_coverage_uses_active_rows_instead_of_catalog_summary(self):
        almost_rated = [{"difficulty": "beginner"}] * (import_catalog.MINIMUM_RATED_EXERCISES - 1)
        catalog = {"exercises": [*almost_rated, {"difficulty": "unknown"}], "counts": {"active": 2109}}
        with self.assertRaisesRegex(ValueError, "at least 2000"):
            import_catalog.validate_rated_coverage(catalog)
        catalog["exercises"][-1]["difficulty"] = "advanced"
        self.assertEqual(import_catalog.validate_rated_coverage(catalog), import_catalog.MINIMUM_RATED_EXERCISES)

    def test_checksum_rejects_modified_source(self):
        with self.assertRaisesRegex(ValueError, "checksum changed"):
            import_catalog.build_catalog(self.blob + b"\n")

    def test_required_gear_determines_the_exercise_group(self):
        self.assertEqual(import_catalog.equipment_group(["bodyweight", "wall"]), "bodyweight")
        self.assertEqual(
            import_catalog.equipment_group(["bodyweight", "pullup_bar"]), "minimal_equipment"
        )
        self.assertEqual(
            import_catalog.equipment_group(["bodyweight", "roman_chair"]), "full_gym"
        )
        with self.assertRaisesRegex(ValueError, "Unmapped equipment"):
            import_catalog.equipment_group(["undocumented-equipment"])

    def test_redirects_target_active_exercises_and_retired_ids_are_hidden(self):
        active = {item["id"] for item in self.catalog["exercises"]}
        self.assertEqual(len(active), len(self.catalog["exercises"]))
        self.assertEqual(self.catalog["redirects"]["oedb-1313"], "oedb-377")
        self.assertEqual(self.catalog["redirects"]["oedb-1307"], "oedb-458")
        self.assertEqual(self.catalog["redirects"]["oedb-2498"], "oedb-454")
        self.assertTrue(set(self.catalog["redirects"].values()) <= active)
        self.assertTrue(active.isdisjoint(self.catalog["redirects"]))
        self.assertTrue(active.isdisjoint(self.catalog["retired"]))

    def test_common_movement_aliases_and_side_pairs_resolve_to_one_record(self):
        redirects = self.catalog["redirects"]
        active = {item["id"]: item for item in self.catalog["exercises"]}
        self.assertEqual(redirects["oedb-76"], "oedb-1583")
        self.assertEqual(redirects["openbody-bench-press-barbell-close-gr-0281da096a"], "oedb-1583")
        self.assertEqual(active["oedb-1583"]["name"], "Close-Grip Barbell Bench Press")
        self.assertIn("Close-Grip Barbell Bench Press (Supine Press)", active["oedb-1583"]["aliases"])
        self.assertEqual(redirects["oedb-507"], "oedb-1700")
        self.assertEqual(redirects["oedb-991"], redirects["oedb-992"])
        self.assertEqual(active[redirects["oedb-991"]]["laterality"], "unilateral")
        pike_press = redirects["workoutdb-parallettes-pike-push-up-3cb51d0190"]
        self.assertEqual(active[pike_press]["name"], "Feet-on-Floor Parallette Pike Press")
        self.assertEqual(self.catalog["retired"]["openbody-squat-weighted-70cf59926e"], "Weighted Squat")

    def test_expanded_catalog_preserves_licenses_and_has_no_third_party_media(self):
        id_pattern = re.compile(r"[a-z][a-z0-9-]{0,47}")
        source_licenses = {row["license"] for row in self.catalog["sources"].values()}
        self.assertEqual(source_licenses, {"CC-BY-SA-4.0", "CC0-1.0", "MIT"})
        for row in self.catalog["exercises"]:
            self.assertTrue(id_pattern.fullmatch(row["id"]), row["id"])
            for provenance in [row["source"], *row.get("source_aliases", [])]:
                self.assertIn(provenance["license"], source_licenses)
                if provenance is row["source"] and row["id"].startswith("fitnesslog-"):
                    self.assertEqual(provenance["url"], catalog_growth.CATALOG_NOTICES_URL)
                    self.assertEqual(provenance["license"], catalog_growth.ACTIVE_DATA_LICENSE)
                else:
                    self.assertTrue(provenance["url"].startswith("https://"))
            self.assertTrue({"images", "media", "instructions", "description"}.isdisjoint(row))

    def test_each_source_accounts_for_every_record(self):
        for source in self.catalog["sources"].values():
            if outcomes := source.get("outcomes"):
                self.assertEqual(outcomes["added"] + outcomes["merged"] + outcomes["deferred"], outcomes["total"])

    def test_difficulty_review_preserves_every_original_record_and_attributes_each_new_grade(self):
        for field in ("sources", "redirects", "retired", "retired_tracking", "dataset_license"):
            self.assertEqual(self.catalog[field], self.unreviewed[field])
        for field in ("active", "redirects", "retired", "by_equipment"):
            self.assertEqual(self.catalog["counts"][field], self.unreviewed["counts"][field])
        changes = Counter()
        for original, reviewed in zip(self.unreviewed["exercises"], self.catalog["exercises"], strict=True):
            if (evidence := reviewed.get("difficulty_evidence")) != original.get("difficulty_evidence"):
                self.assertEqual(original["difficulty"], "unknown")
                self.assertIn(reviewed["difficulty"], catalog_growth.DIFFICULTY_LEVELS)
                self.assertTrue(evidence["url"].startswith("https://"))
                self.assertTrue(evidence["publisher"])
                self.assertTrue(evidence["note"])
                self.assertEqual({key: value for key, value in reviewed.items() if key != "difficulty_evidence"},
                                 dict(original, difficulty=reviewed["difficulty"]))
                changes[evidence["basis"]] += 1
            else:
                self.assertEqual(original, reviewed)
        review = self.catalog["difficulty_review"]
        extended = json.loads(catalog_growth.DIFFICULTY_EXTENDED_REVIEW.read_text(encoding="utf-8"))
        latest = json.loads(catalog_growth.DIFFICULTY_DEMANDS_REVIEW.read_text(encoding="utf-8"))
        equipment = json.loads(catalog_growth.DIFFICULTY_EQUIPMENT_REVIEW.read_text(encoding="utf-8"))
        gym = json.loads(catalog_growth.DIFFICULTY_GYM_REVIEW.read_text(encoding="utf-8"))
        forms = json.loads(catalog_growth.DIFFICULTY_VERIFIED_FORMS.read_text(encoding="utf-8"))
        strength_power = json.loads(catalog_growth.DIFFICULTY_STRENGTH_POWER.read_text(encoding="utf-8"))
        self.assertEqual(review["new_ratings"],
                         self.third_review["difficulty_review"]["new_ratings"]
                         + sum(len(stage["ratings"]) for stage in (extended, latest, equipment, gym, forms, strength_power)))
        for field, stage in (("previously_unclassified", self.unreviewed), ("remaining_unclassified", self.catalog)):
            self.assertEqual(review[field], sum(item["difficulty"] == "unknown" for item in stage["exercises"]
                                                if not item["id"].startswith("fitnesslog-")))
        self.assertEqual(changes, review["by_basis"])
        self.assertEqual(changes["reviewed-crosswalk"], 176)

    def test_ratings_with_known_conflicts_or_mixed_variants_remain_unclassified(self):
        candidates = {(row["id"].split("-", 1)[0], row["source"]["id"]): row for row in self.catalog["exercises"]}
        for source, origin in (
            ("openbody", "clean.barbell.hang"), ("openbody", "clean.barbell.hang.below-knee"),
            ("openbody", "chest-pass.medicine-ball"),
            ("openbody", "bridge"), ("openbody", "pull-up.mixed-grip"),
            ("openbody", "push-press.kettlebell.double"), ("openbody", "pistol-squat.assisted"),
            ("openbody", "dip.bench"), ("openbody", "tuck-jump"), ("openbody", "scissor-jump"),
            ("openbody", "curl.cable.lying"), ("openbody", "jammer-press.single-arm"),
            ("openbody", "hip-thrust.smith-machine"), ("openbody", "triceps-kickback.cable.one-arm"),
            ("openyoga", "ardha-navasana"), ("openyoga", "kapotasana"),
            ("openyoga", "niralamba-sarvangasana"), ("openyoga", "seated-half-bound-lotus-forward-bend"),
            ("openyoga", "lotus"), ("openyoga", "half-splits"), ("openyoga", "supta-virasana"),
            ("openbody", "figure-four-stretch"), ("openyoga", "big-toe"), ("openyoga", "fire-log"), ("openyoga", "heron"),
        ):
            self.assertEqual(candidates[source, origin]["difficulty"], "unknown", origin)

    def test_verified_forms_match_required_equipment_without_changing_set_format(self):
        active = {row["id"]: row for row in self.catalog["exercises"]}
        for id_, gear, difficulty, tracking, load, sides in (
            ("openbody-chest-stretch-behind-head-1258651810", "partner", "advanced", "time", "bodyweight", "unknown"),
            ("openbody-hamstring-stretch-leg-up-5ad6f83fda", "bodyweight", "beginner", "time", "bodyweight", "unknown"),
            ("openbody-quad-stretch-supine-1961452cae", "flat_bench", "beginner", "time", "bodyweight", "unknown"),
            ("openbody-lock-off-one-arm-72d54b3d87", "pullup_bar", "advanced", "time", "bodyweight", "unilateral"),
            ("openbody-otis-up", "medicine_ball", "beginner", "weight_reps", "external", "unknown"),
            ("openbody-front-lever-straddle-6c7c2dcc04", "pullup_bar", "advanced", "time", "bodyweight", "bilateral"),
        ):
            with self.subTest(id=id_):
                row = active[id_]
                self.assertEqual((row["equipment"], row["equipment_group"], row["difficulty"]),
                                 ([gear], catalog_growth.gear_group([gear]), difficulty))
                self.assertEqual((row["tracking_type"], row["load_mode"], row["laterality"]), (tracking, load, sides))
                self.assertIn("difficulty_evidence", row)

    def test_accommodating_resistance_press_ratings_match_the_barbell_variants(self):
        examples = {
            "openbody-bench-press-barbell-bands-e738217248": "resistance_band",
            "openbody-bench-press-barbell-chains-f9b026cf81": "chains",
        }
        rows = {row["id"]: row for row in self.catalog["exercises"]}
        for id_, attachment in examples.items():
            with self.subTest(id=id_):
                row = rows[id_]
                self.assertEqual(set(row["equipment"]), {"barbell", "flat_bench", attachment})
                self.assertEqual(row["difficulty"], "advanced")
                self.assertEqual(row["difficulty_evidence"]["basis"], "published-rating")
                self.assertEqual(row["difficulty_evidence"]["publisher"], "NASM")

    def test_pool_drills_are_available_under_facility_equipment(self):
        examples = {
            "flip-turn", "swim-kick.dolphin", "swim-kick.vertical", "treading-water", "treading-water.eggbeater",
        }
        rows = {row["source"]["id"]: row for row in self.catalog["exercises"] if row["id"].startswith("openbody-")}
        for id_ in examples:
            with self.subTest(id=id_):
                row = rows[id_]
                self.assertEqual(row["equipment"], ["pool"])
                self.assertEqual(row["equipment_group"], "full_gym")
                self.assertIn(row["difficulty"], catalog_growth.DIFFICULTY_LEVELS)

    def test_second_review_preserves_the_earlier_ratings_and_their_evidence(self):
        self.assertEqual(self.first_review["difficulty_review"]["new_ratings"], 208)
        self.assertEqual(self.unreviewed["counts"]["by_difficulty"]["unknown"]
                         - self.first_review["counts"]["by_difficulty"]["unknown"], 208)
        additions = Counter()
        compared = zip(self.first_review["exercises"], self.second_review["exercises"], strict=True)
        for original, updated in compared:
            self.assertEqual(original["id"], updated["id"])
            if original["difficulty"] != "unknown":
                self.assertEqual(original, updated)
            elif evidence := updated.get("difficulty_evidence"):
                additions[evidence["basis"]] += 1
        self.assertEqual(additions, {"reviewed-crosswalk": 34, "published-rating": 17,
                                     "specialist-skill": 18, "documented-demands": 9})
        self.assertEqual(self.first_review["counts"]["by_difficulty"]["unknown"]
                         - self.second_review["counts"]["by_difficulty"]["unknown"], sum(additions.values()))

    def test_variant_review_adds_only_missing_ratings_and_documents_the_variant(self):
        self.assertEqual(self.second_review["difficulty_review"]["new_ratings"], 286)
        additions = Counter()
        rows = {}
        compared = zip(self.second_review["exercises"], self.third_review["exercises"], strict=True)
        for original, updated in compared:
            self.assertEqual(original["id"], updated["id"])
            if original["difficulty"] != "unknown":
                self.assertEqual(original, updated)
            elif evidence := updated.get("difficulty_evidence"):
                additions[evidence["basis"]] += 1
                rows[updated["id"]] = updated
        self.assertEqual(additions, {"published-rating": 47, "specialist-skill": 6, "documented-demands": 5})
        self.assertEqual(self.second_review["counts"]["by_difficulty"]["unknown"]
                         - self.third_review["counts"]["by_difficulty"]["unknown"], sum(additions.values()))
        examples = {
            "openbody-bench-press-smith-machine-4192de6040": ("beginner", "Smith machine"),
            "openbody-fallout-suspension-d4fe676a0b": ("intermediate", "standing suspension fallout"),
            "openbody-campus-board-ladder-af69d1932f": ("advanced", "footless"),
            "openyoga-wide-legged-forward-bend-iii": ("intermediate", "Prasarita Padottanasana D"),
        }
        for id_, (level, variant) in examples.items():
            with self.subTest(id=id_):
                self.assertEqual(rows[id_]["difficulty"], level)
                self.assertIn(variant, rows[id_]["difficulty_evidence"]["note"])

    def test_extended_review_is_variant_matched_and_keeps_prior_difficulty_evidence(self):
        manifest = json.loads(catalog_growth.DIFFICULTY_EXTENDED_REVIEW.read_text(encoding="utf-8"))
        reviewed = {row["id"]: row for row in manifest["ratings"]}
        self.assertEqual(len(reviewed), len(manifest["ratings"]))
        for original, updated in zip(self.third_review["exercises"], self.fourth_review["exercises"], strict=True):
            selection = reviewed.get(original["id"])
            if selection is None:
                self.assertEqual(original, updated)
                continue
            with self.subTest(id=original["id"]):
                self.assertEqual(original["difficulty"], "unknown")
                self.assertEqual([original["name"], original["equipment"]], [selection["name"], selection["equipment"]])
                self.assertEqual(updated["difficulty"], selection["difficulty"])
                self.assertEqual(updated["difficulty_evidence"]["url"], selection["url"])
        self.assertEqual(self.fourth_review["counts"]["by_difficulty"]["unknown"],
                         self.third_review["counts"]["by_difficulty"]["unknown"] - len(reviewed))

    def test_documented_demand_review_changes_only_the_difficulty_of_exact_unrated_variants(self):
        manifest = json.loads(catalog_growth.DIFFICULTY_DEMANDS_REVIEW.read_text(encoding="utf-8"))
        selected = {row["id"]: row for row in manifest["ratings"]}
        self.assertEqual(len(selected), len(manifest["ratings"]))
        baseline = {row["id"]: row for row in self.fourth_review["exercises"]}
        self.assertTrue(selected.keys() <= baseline.keys())
        for item in self.fifth_review["exercises"]:
            original = baseline[item["id"]]
            row = selected.get(item["id"])
            if row:
                self.assertEqual(original["difficulty"], "unknown")
                self.assertEqual(row["name"], original["name"])
                self.assertEqual(row["equipment"], original["equipment"])
                self.assertEqual(item, {
                    **original, "difficulty": row["difficulty"],
                    "difficulty_evidence": {key: row[key] for key in ("basis", "publisher", "url", "note")},
                })
            else:
                self.assertEqual(original, item)
        self.assertEqual(self.fifth_review["counts"]["by_difficulty"]["unknown"],
                         self.fourth_review["counts"]["by_difficulty"]["unknown"] - len(selected))

    def test_equipment_reviews_preserve_ids_and_set_up_the_right_tracking(self):
        manifest = json.loads(catalog_growth.EQUIPMENT_REVIEWS.read_bytes())
        rated = {r["id"]: r for r in json.loads(catalog_growth.DIFFICULTY_EQUIPMENT_REVIEW.read_bytes())["ratings"]}
        earlier = {item["id"]: item["difficulty"] for item in self.fifth_review["exercises"]}
        current = {item["id"]: item for item in self.sixth_review["exercises"]}
        corrected = {r["id"] for r in manifest["rows"]}
        self.assertTrue(rated.keys() <= corrected)
        for row in manifest["rows"]:
            with self.subTest(id=row["id"]):
                item = current[row["id"]]
                self.assertEqual(item["name"], row["name"])
                self.assertEqual(item["equipment"], row["equipment"])
                self.assertEqual(item["equipment_group"], catalog_growth.gear_group(row["equipment"]))
                self.assertEqual(item["difficulty"], rated.get(row["id"], {}).get("difficulty", earlier[row["id"]]))
        for id_ in ("openbody-squat-frankenstein-90d38404bd", "openbody-crunch-weighted-340893e4fa"):
            self.assertEqual((current[id_]["load_mode"], current[id_]["tracking_type"]), ("external", "weight_reps"))
        self.assertEqual(
            self.sixth_review["counts"]["by_difficulty"]["unknown"], self.fifth_review["counts"]["by_difficulty"]["unknown"] - len(rated),
        )

    def test_reviewed_portable_supports_keep_existing_workout_measurements(self):
        rows = {item["id"]: item for item in self.catalog["exercises"]}
        for id_ in ("openbody-it-band-glute-stretch", "openbody-peroneals-stretch", "openbody-posterior-tibialis-stretch"):
            with self.subTest(id=id_):
                row = rows[id_]
                self.assertEqual((row["equipment"], row["equipment_group"], row["tracking_type"], row["load_mode"],
                                  row["difficulty"], row["difficulty_evidence"]["basis"]),
                                 (["stretch_strap"], "minimal_equipment", "time", "bodyweight", "intermediate", "published-rating"))
        band_pull = rows["openbody-pull-through-band-07fe3d9a43"]
        self.assertEqual((band_pull["equipment"], band_pull["tracking_type"], band_pull["load_mode"], band_pull["difficulty"]),
                         (["band_anchor", "resistance_band"], "weight_reps", "external", "unknown"))

    def test_reviewed_cardio_defaults_do_not_require_added_weight(self):
        rows = {item["id"]: item for item in self.catalog["exercises"]}
        equipment = {"oedb-177": "bicycle", **dict.fromkeys(
            ("oedb-624", "oedb-1618", "oedb-962", "oedb-1093", "oedb-1526"), "cardio_machine"
        )}
        for id_, gear in equipment.items():
            with self.subTest(id=id_):
                item = rows[id_]
                self.assertEqual((item["equipment"], item["tracking_type"], item["load_mode"]),
                                 ([gear], "distance_time", "bodyweight"))
        self.assertEqual(self.catalog["redirects"]["openbody-cycling"], "oedb-177")
        self.assertEqual(rows["oedb-1116"]["load_mode"], "external")

    def test_reviewed_forms_keep_stable_ids_and_their_exact_difficulty_evidence(self):
        files = (catalog_growth.DIFFICULTY_GYM_REVIEW, catalog_growth.DIFFICULTY_VERIFIED_FORMS,
                 catalog_growth.DIFFICULTY_STRENGTH_POWER)
        selections = [row for file in files for row in json.loads(file.read_bytes())["ratings"]]
        rated = {row["id"]: row for row in selections}
        self.assertEqual(len(rated), len(selections))
        current = {item["id"]: item for item in self.catalog["exercises"]}
        for original in self.sixth_review["exercises"]:
            id_ = original["id"]
            selected = rated.get(id_)
            with self.subTest(id=id_):
                if selected is None:
                    self.assertEqual(current[id_], original)
                    continue
                self.assertEqual(original["difficulty"], "unknown")
                self.assertEqual(current[id_], {
                    **original, "difficulty": selected["difficulty"],
                    "difficulty_evidence": {key: selected[key] for key in ("basis", "publisher", "url", "note")},
                })
        cable_twist = current["openbody-russian-twist-cable-2f97796d54"]
        self.assertEqual((cable_twist["equipment"], cable_twist["equipment_group"], cable_twist["tracking_type"],
                          cable_twist["load_mode"], cable_twist["difficulty"]),
                         (["cable", "swiss_ball"], "full_gym", "weight_reps", "external", "beginner"))
        self.assertEqual(current["openbody-squat-barbell-narrow-stance-fa1a9cd152"]["difficulty"], "intermediate")
        for id_ in ("fitnesslog-gym80-3008-seated-crunch", "fitnesslog-leveredge-incline-machine-press",
                    "fitnesslog-machine-belt-squat"):
            self.assertEqual(current[id_]["difficulty"], "beginner")
            self.assertEqual(current[id_]["difficulty_evidence"]["basis"], "documented-demands")

    def test_partner_ratings_preserve_the_exact_equipment_and_legacy_logging_modes(self):
        active = {row["id"]: row for row in self.catalog["exercises"]}
        for id_, legacy, level, basis, equipment, tracking, load in (
            ("fitnesslog-partner-medicine-ball-overhead-throw", "workoutdb-partner-medball-overhead-213e8fad26",
             "beginner", "published-rating", ["medicine_ball", "partner"], "bodyweight_reps", "external"),
            ("fitnesslog-partner-manually-resisted-sprint", "workoutdb-partner-resistance-sprint-1c31fdab32",
             "advanced", "documented-demands", ["partner"], "distance_time", "bodyweight"),
        ):
            with self.subTest(id=id_):
                entry = active[id_]
                self.assertEqual(self.catalog["redirects"][legacy], id_)
                self.assertEqual((entry["difficulty"], entry["difficulty_evidence"]["basis"]), (level, basis))
                self.assertNotIn("form_evidence", entry)
                self.assertEqual((entry["equipment"], entry["tracking_type"], entry["load_mode"]),
                                 (equipment, tracking, load))

    def test_authored_variants_keep_their_evidence_and_metadata_license_separate(self):
        manifest = json.loads(catalog_growth.FITNESS_LOG_EXERCISES.read_bytes())
        items = {row["source"]["id"]: row for row in self.catalog["exercises"] if row["id"].startswith("fitnesslog-")}
        self.assertEqual(items.keys(), {row["id"] for row in manifest["rows"]})
        for row in manifest["rows"]:
            with self.subTest(id=row["id"]):
                item = items[row["id"]]
                self.assertEqual(item["difficulty"], row["difficulty"])
                field = "form_evidence" if row["difficulty"] == "unknown" else "difficulty_evidence"
                self.assertEqual(item[field], row["evidence"])
                self.assertEqual(item["source"]["url"], catalog_growth.CATALOG_NOTICES_URL)
                self.assertEqual(item["source"]["license"], catalog_growth.ACTIVE_DATA_LICENSE)
        for id_ in ("band-reverse-lunge-to-row", "band-side-plank-row", "kneeling-band-lat-pulldown"):
            self.assertIn("band_anchor", items[id_]["equipment"])
            self.assertEqual(items[id_]["equipment_group"], "minimal_equipment")
        pulldown = items["kneeling-band-lat-pulldown"]
        self.assertEqual(pulldown["equipment"], ["band_anchor", "resistance_band"])
        self.assertEqual((pulldown["load_mode"], pulldown["tracking_type"], pulldown["laterality"], pulldown["movement_pattern"]),
                         ("external", "weight_reps", "bilateral", "vertical_pull"))
        step_up = items["low-platform-step-up"]
        self.assertEqual(step_up["equipment"], ["bodyweight", "platform"])
        self.assertEqual((step_up["equipment_group"], step_up["load_mode"], step_up["tracking_type"],
                          step_up["laterality"], step_up["movement_pattern"]),
                         ("minimal_equipment", "bodyweight", "bodyweight_reps", "unilateral", "step_up"))
        self.assertEqual(step_up["difficulty_evidence"]["basis"], "documented-demands")

    def test_authored_variants_reject_existing_movements_and_invalid_references(self):
        row = {
            "id": "duplicated-variant", "name": "Chair Sit-to-Stand", "aliases": [],
            "equipment": ["chair"], "difficulty": "beginner", "modality": "strength",
            "movement_pattern": "squat", "tracking_type": "bodyweight_reps", "laterality": "bilateral",
            "muscles": {"primary": ["quadriceps"], "secondary": ["glutes"]},
            "evidence": {"basis": "documented-demands", "publisher": "Fixture",
                         "url": "https://example.test/variant", "note": "The fixture describes a supported movement."},
        }
        existing = {**row, "id": "catalog-fixture"}
        keys = {key: {"catalog-fixture"} for key in catalog_growth.match_keys(existing)}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "variants.json"
            for entry, message in (
                (row, "variant already exists"),
                ({**row, "evidence": {**row["evidence"], "url": "./private"}}, "Invalid Fitness Log exercise reference"),
            ):
                path.write_text(json.dumps({"schema_version": 1, "rows": [entry]}), encoding="utf-8")
                with patch.object(catalog_growth, "FITNESS_LOG_EXERCISES", path), self.assertRaisesRegex(ValueError, message):
                    catalog_growth.add_fitness_log_variants({"sources": {}, "redirects": {}}, {}, keys)

    def test_manual_review_rejects_stale_matches_and_invalid_evidence(self):
        base = {row["id"]: row for row in self.unreviewed["exercises"]}
        curated = json.loads(catalog_growth.DIFFICULTY_REVIEW.read_bytes())
        row = next(item for item in curated["ratings"] if item["basis"] == "published-rating")
        for mutation, message in (
            ({"equipment": []}, "new variant check"),
            ({"url": "http://example.test/"}, "Invalid difficulty evidence source"),
            ({"basis": "documented-demands", "url": "http://example.test/"}, "Invalid difficulty evidence source"),
            ({"basis": "reviewed-crosswalk", "source_id": "unvalidated"}, "Unsupported difficulty evidence"),
        ):
            with self.subTest(mutation=mutation), self.assertRaisesRegex(ValueError, message):
                catalog_growth.reviewed_difficulties(base, {}, dict(curated, ratings=[dict(row, **mutation)]))
        with self.assertRaisesRegex(ValueError, "duplicate difficulty review target"):
            catalog_growth.reviewed_difficulties(base, {}, dict(curated, ratings=[row, row]))
        self.assertEqual(base[row["id"]]["difficulty"], "unknown")
        already_rated = dict(base, **{row["id"]: dict(base[row["id"]], difficulty="intermediate")})
        with self.assertRaisesRegex(ValueError, "overwrite the existing rating"):
            catalog_growth.reviewed_difficulties(already_rated, {}, dict(curated, ratings=[row]))

    def test_pinned_crosswalk_rejects_duplicate_targets_and_stale_equipment(self):
        base = {row["id"]: row for row in self.unreviewed["exercises"]}
        crosswalk = catalog_growth.load_source(catalog_growth.OPENBODY_FREE_CROSSWALK)
        row = catalog_growth.load_source(catalog_growth.FREE_EXERCISE_DB)[0]
        lineage = {row["origin"]: "free-exercise-db"}
        matched = catalog_growth.reviewed_crosswalk_ratings(base, lineage, crosswalk, [row])[0]
        self.assertEqual(matched["source_id"], row["id"])
        self.assertIn(catalog_growth.FREE_EXERCISE_DB["revision"], matched["url"])

        altered = deepcopy(crosswalk)
        altered["mappings"].append({"id": "another-variant", "canonical": row["origin"], "name": "Another variant"})
        with self.assertRaisesRegex(ValueError, "one-to-one pinned OpenBody crosswalk"):
            catalog_growth.reviewed_crosswalk_ratings(base, lineage, altered, [row])
        wrong_setup = dict(row, equipment="dumbbell" if row["equipment"] != "dumbbell" else "barbell")
        with self.assertRaisesRegex(ValueError, "new Free Exercise DB variant check"):
            catalog_growth.reviewed_crosswalk_ratings(base, lineage, crosswalk, [wrong_setup])

    def test_pinned_crosswalk_checks_reviewed_supports_against_the_current_exercise(self):
        base = {row["id"]: row for row in self.unreviewed["exercises"]}
        crosswalk = catalog_growth.load_source(catalog_growth.OPENBODY_FREE_CROSSWALK)
        additions = catalog_growth.load_source(catalog_growth.FREE_EXERCISE_DB_ADDITIONS)
        row = next(item for item in additions if item["origin"] == "bench-press.dumbbell.flat.neutral-grip")
        lineage = {row["origin"]: "free-exercise-db"}
        match = catalog_growth.reviewed_crosswalk_ratings(base, lineage, crosswalk, [row])[0]
        self.assertEqual(match["equipment"], ["dumbbell", "flat_bench"])
        self.assertIn("source setup instructions", match["note"])
        for equipment in ([], ["incline_bench"], ["flat_bench", "flat_bench"]):
            with self.subTest(equipment=equipment), self.assertRaisesRegex(ValueError, "variant check|Invalid reviewed"):
                catalog_growth.reviewed_crosswalk_ratings(base, lineage, crosswalk, [dict(row, setup_equipment=equipment)])
        bodyweight = next(item for item in additions if item["origin"] == "pelvic-tilt.standing")
        lineage[bodyweight["origin"]] = "free-exercise-db"
        verified = catalog_growth.reviewed_crosswalk_ratings(base, lineage, crosswalk, [bodyweight])[0]
        self.assertIn("confirm bodyweight setup", verified["note"])
        with self.assertRaisesRegex(ValueError, "variant check"):
            catalog_growth.reviewed_crosswalk_ratings(base, lineage, crosswalk, [dict(bodyweight, setup_equipment=[])])


if __name__ == "__main__":
    unittest.main()
