from collections import Counter
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import import_catalog, report_catalog_provenance, stage_workoutdb_review, workoutdb_lineage
from tools.catalog_growth import workoutdb_rows


def publisher_row(source_id, *, equipment="bodyweight", aliases=(), images=()):
    return {
        "id": source_id,
        "exercise_name": {"en": "Example movement", "nl": "Voorbeeldbeweging"},
        "aliases": list(aliases), "material": {"id": equipment},
        "attributes": {"difficulty": "intermediate", "tracking_type": "reps_only"},
        "category": {"en": "Strength"},
        "target_muscles": {"primary": ["glutes"], "secondary": []},
        "instructions": {"en": ["Example A", "Example B"], "nl": ["Voorbeeld A", "Voorbeeld B"]},
        "media": {"images": [{"url": url} for url in images]},
    }


def archive_with(files, root="workout-database-" + workoutdb_lineage.LEGACY_REVISION):
    output = BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        for path, rows in files.items():
            data = json.dumps(rows).encode()
            member = tarfile.TarInfo(f"{root}/{path}")
            member.size = len(data)
            archive.addfile(member, BytesIO(data))
    return output.getvalue()


class WorkoutDatabaseLineageTests(unittest.TestCase):
    def setUp(self):
        self.seed = {"id": "Exact_Seed", "images": ["Exact_Seed/0.jpg", "Exact_Seed/1.jpg"],
                     "instructions": ["Example A", "Example B"], "level": "expert"}
        prefix = "https://raw.githubusercontent.com/yuhonas/free-exercise-db/main/exercises/"
        self.urls = [prefix + path for path in self.seed["images"]]
        self.legacy_id = "cones_shuttle_run"
        self.earlier = publisher_row(self.legacy_id, equipment="cones")
        self.current = deepcopy(self.earlier)
        self.current["attributes"]["difficulty"] = "advanced"
        self.external = publisher_row("new_movement", aliases=[self.seed["id"]], images=self.urls)
        self.files = {
            "dist/all_exercises.json": [self.earlier],
            "workoutdatabase oud/pionnen.json": [{
                "id": "Pionnen Shuttle Run", "video_search_url": "https://www.youtube.com/watch?v=synthetic01",
                "thumbnail": "https://i.ytimg.com/vi/synthetic01/preview.jpg",
            }],
        }
        self.profile = {
            "revision": "example", "upstream_sha256": "example-sha", "primary_ids": ["catalog-legacy"],
            "source_aliases": [{"source_id": "new_movement", "target": "canonical-elsewhere"}],
        }
        self.records = {"catalog-legacy": {"primary_source": {"id": self.legacy_id}}}

    def audit(self, *published, fruitautomaat_data=None):
        return workoutdb_lineage.audit(self.profile, self.records, json.dumps(published).encode(),
                                       archive_with(self.files), json.dumps([self.seed]).encode(),
                                       fruitautomaat_data=fruitautomaat_data)

    def test_exact_legacy_and_pinned_seed_joins_are_reported_separately(self):
        report = self.audit(self.current, self.external)
        self.assertEqual(report["legacy_ids_matched_to_first_export"], 1)
        self.assertEqual(report["legacy_source_file_count"], 1)
        self.assertEqual(report["by_role"]["primary"]["publisher_legacy_count"], 1)
        self.assertEqual(report["by_role"]["primary"]["publisher_legacy_youtube_references"], 1)
        self.assertEqual(report["by_role"]["primary"]["publisher_legacy_well_formed_video_ids"], 1)
        self.assertEqual(report["by_role"]["primary"]["publisher_legacy_same_video_thumbnails"], 1)
        self.assertEqual(report["by_role"]["merged"]["free_exercise_db_image_reference_matches"], 1)
        legacy = report["rows"][self.legacy_id]["publisher_legacy"]
        self.assertEqual(legacy["source_path"], "workoutdatabase oud/pionnen.json")
        self.assertTrue(legacy["same_bilingual_name"] and legacy["same_dutch_steps"])
        self.assertFalse(legacy["same_difficulty"])
        external = report["rows"]["new_movement"]["free_exercise_db"]
        self.assertEqual(external["exact_image_reference_count"], 2)
        self.assertTrue(external["exact_source_id_alias"] and external["same_unique_english_step_list"])
        self.assertFalse(external["same_difficulty_under_publisher_mapping"])
        # References and booleans are useful for attribution without copying prose or media.
        encoded = json.dumps(report)
        for raw in ('Example A', 'Voorbeeld A', '.jpg', 'Example movement', 'synthetic01'):
            self.assertNotIn(raw, encoded)

    def test_exact_fruitautomaat_predecessor_covers_all_legacy_references(self):
        root = "fruitautomaat-" + workoutdb_lineage.FRUITAUTOMAAT_REVISION
        earlier = {"workoutdatabase/pionnen.json": deepcopy(self.files["workoutdatabase oud/pionnen.json"])}
        report = self.audit(self.current, self.external, fruitautomaat_data=archive_with(earlier, root))
        predecessor = report["fruitautomaat_predecessor"]
        self.assertEqual(predecessor["matched_file_count"], 1)
        self.assertEqual(predecessor["matched_legacy_id_count"], 1)
        self.assertEqual(predecessor["catalog_references_by_role"], {"primary": 1, "merged": 0})
        self.assertEqual(predecessor["files"][0]["fruitautomaat_path"], "workoutdatabase/pionnen.json")
        self.assertEqual(predecessor["files"][0]["workoutdb_path"], "workoutdatabase oud/pionnen.json")

        # A matching ID alone is insufficient to identify an exact file predecessor.
        earlier["workoutdatabase/pionnen.json"][0]["thumbnail"] = "different"
        with self.assertRaisesRegex(ValueError, "do not match byte for byte"):
            self.audit(self.current, self.external, fruitautomaat_data=archive_with(earlier, root))

    def audit_fields(self, *, clearance_path=None, revised_name="Reviewed fixture"):
        snapshot = {"approved": 1, "records_total": 1, "rows": [{
            "id": self.legacy_id, "name": revised_name, "aliases": [], "equipment": ["cones"],
            "category": "Strength", "difficulty": "advanced", "tracking": "reps_only",
            "muscles": {"primary": ["glutes"], "secondary": []}, "review_note": "Synthetic review note",
        }]}
        canonical, _ = next(workoutdb_rows(snapshot))
        profile = {**self.profile, "primary_ids": [canonical["id"]]}
        records = {canonical["id"]: {"primary_source": {"id": self.legacy_id}}}
        earlier = {"workoutdatabase/pionnen.json": deepcopy(self.files["workoutdatabase oud/pionnen.json"])}
        report = workoutdb_lineage.audit(
            profile, records, json.dumps([self.current, self.external]).encode(),
            archive_with(self.files), json.dumps([self.seed]).encode(),
            fruitautomaat_data=archive_with(earlier, "fruitautomaat-" + workoutdb_lineage.FRUITAUTOMAAT_REVISION),
            catalog_entries=[canonical], reviewed_snapshot=snapshot, clearance_path=clearance_path,
        )["legacy_field_origins"]
        return report, canonical["id"]

    def test_field_origins_separate_pinned_matches_from_clearance(self):
        report, identity = self.audit_fields()
        row = report["rows"][identity]
        self.assertEqual(row["legacy_origin"]["fruitautomaat_path"], "workoutdatabase/pionnen.json")
        self.assertEqual(report["catalog_field_inputs"]["equipment_group"], ["equipment"])
        self.assertEqual(row["retained_snapshot_fields"]["name"], {
            "publisher_field": "exercise_name.en", "matches_pinned_publisher": False,
            "matches_first_publisher_export": False,
        })
        self.assertEqual(row["retained_snapshot_fields"]["difficulty"], {
            "publisher_field": "attributes.difficulty", "matches_pinned_publisher": True,
            "matches_first_publisher_export": False,
        })
        self.assertIsNone(row["clearance"])
        self.assertEqual(set(row["unresolved_fields"]), workoutdb_lineage.REVIEW_FIELDS)
        self.assertEqual(report["active_if_unresolved_legacy_primaries_withheld"], 0)
        self.assertEqual(report["rated_count"], 1)
        self.assertEqual(report["rated_if_unresolved_legacy_primaries_withheld"], 0)
        self.assertEqual(report["shortfall_to_2000"], 2000)
        self.assertEqual(report["rated_shortfall_to_2000"], 2000)
        self.assertEqual(self.audit_fields()[0], report)
        self.assertNotIn("Reviewed fixture", json.dumps(report))
        self.assertNotIn("Synthetic review note", json.dumps(report))

    def test_clearance_requires_exact_fields_record_and_local_evidence(self):
        report, identity = self.audit_fields()
        proof = b"Synthetic reviewer evidence, not a real grant."
        entry = {
            "catalog_id": identity, "record_sha256": report["rows"][identity]["record_sha256"],
            "fields": ["name"], "reviewer": "Fixture reviewer", "reviewed_on": "2026-12-03",
            "evidence_file": "evidence.txt", "evidence_sha256": sha256(proof).hexdigest(),
        }
        with TemporaryDirectory() as directory:
            evidence = Path(directory) / "evidence.txt"
            manifest = Path(directory) / "clearances.json"
            evidence.write_bytes(proof)

            def save(*entries):
                manifest.write_text(json.dumps({"schema_version": 1, "clearances": entries}))

            save(entry)
            partial, _ = self.audit_fields(clearance_path=manifest)
            self.assertNotIn("name", partial["rows"][identity]["unresolved_fields"])
            self.assertEqual(partial["unresolved_legacy_primary_count"], 1)
            full = {**entry, "fields": sorted(workoutdb_lineage.REVIEW_FIELDS)}
            save(full)
            verified, _ = self.audit_fields(clearance_path=manifest)
            self.assertEqual(verified["cleared_legacy_primary_count"], 1)
            self.assertEqual(verified["active_if_unresolved_legacy_primaries_withheld"], 1)
            self.assertEqual(verified["rated_if_unresolved_legacy_primaries_withheld"], 1)
            self.assertEqual(verified["shortfall_to_2000"], 1999)
            self.assertEqual(verified["rated_shortfall_to_2000"], 1999)
            self.assertNotIn(proof.decode(), json.dumps(verified))
            with self.assertRaisesRegex(ValueError, "Stale Workout Database clearance"):
                self.audit_fields(clearance_path=manifest, revised_name="Changed fixture")
            evidence.write_bytes(b"Changed evidence")
            with self.assertRaisesRegex(ValueError, "evidence checksum mismatch"):
                self.audit_fields(clearance_path=manifest)
            evidence.write_bytes(proof)
            for change, message in (({"fields": ["laterality"]}, "clearance fields"),
                                    ({"catalog_id": "some-other-record"}, "Unknown or duplicate"),
                                    ({"evidence_file": "../evidence.txt"}, "neighboring evidence file")):
                with self.subTest(change=change):
                    save({**entry, **change})
                    with self.assertRaisesRegex(ValueError, message):
                        self.audit_fields(clearance_path=manifest)
            save(entry, entry)
            with self.assertRaisesRegex(ValueError, "Unknown or duplicate"):
                self.audit_fields(clearance_path=manifest)

    def test_replacement_check_preserves_tracking_and_counts_distinct_targets(self):
        legacy = {
            "id": "workoutdb-old-movement", "source": {"id": "old_movement"},
            "equipment": ["suspension_trainer"], "equipment_group": "minimal_equipment",
            "tracking_type": "bodyweight_reps", "load_mode": "bodyweight", "laterality": "unknown",
        }
        duplicate = {**legacy, "id": "workoutdb-old-alias", "source": {"id": "old_alias"}}
        archived = {**legacy, "id": "workoutdb-retired-movement", "source": {"id": "retired_movement"}}
        original = {**legacy, "id": "fitnesslog-reviewed-movement", "source": {"id": "reviewed", "url": "./data/CATALOG-LICENSES.txt"},
                    "laterality": "bilateral", "difficulty_evidence": {"url": "https://example.test/fixture-form"}}
        candidate = {
            "exercises": [original], "redirects": {legacy["id"]: original["id"], duplicate["id"]: original["id"]},
            "retired": {archived["id"]: "Archived fixture"},
            "retired_tracking": {archived["id"]: {"tracking_type": "bodyweight_reps", "load_mode": "bodyweight"}},
        }
        baseline = {"exercises": [legacy, duplicate, archived]}
        snapshot = {"rows": []}

        report = workoutdb_lineage.audit_replacements(baseline, candidate, snapshot)
        self.assertEqual(report["replacement_count"], 2)
        self.assertEqual(report["archived_count"], 1)
        self.assertEqual(report["new_original_count"], 1)
        self.assertEqual(report["compatible_existing_count"], 0)
        self.assertEqual(report["rows"][legacy["id"]], {
            "status": "redirected", "target_id": original["id"],
            "tracking_type": "bodyweight_reps", "load_mode": "bodyweight",
        })
        self.assertEqual(report["rows"][archived["id"]], {"status": "archived"})
        existing = workoutdb_lineage.audit_replacements(
            {"exercises": [*baseline["exercises"], original]}, candidate, snapshot,
        )
        self.assertEqual(existing["new_original_count"], 0)
        self.assertEqual(existing["compatible_existing_count"], 2)

        for field, value in (("tracking_type", "time"), ("load_mode", "external"), ("equipment", ["machine"]),
                             ("equipment_group", "full_gym")):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "changes saved logging or equipment"):
                workoutdb_lineage.audit_replacements(baseline, {**candidate, "exercises": [{**original, field: value}]}, snapshot)
        labelled = {"exercises": [{**legacy, "laterality": "unilateral"}, duplicate, archived]}
        with self.assertRaisesRegex(ValueError, "changes saved logging or equipment"):
            workoutdb_lineage.audit_replacements(labelled, candidate, snapshot)
        sided = workoutdb_lineage.audit_replacements(
            baseline, {**candidate, "exercises": [{**original, "laterality": "unilateral"}]}, snapshot,
        )
        self.assertEqual(sided["replacement_count"], 2)
        with self.assertRaisesRegex(ValueError, "source fields are still present"):
            workoutdb_lineage.audit_replacements(baseline, candidate, {"rows": [{"id": "old_movement"}]})
        publisher = workoutdb_lineage.SOURCE_PROFILES["workoutdb"]["url"]
        with self.assertRaisesRegex(ValueError, "source fields are still present"):
            copied = {**original, "source_aliases": [{"url": publisher + "/blob/fixture", "id": "old_movement"}]}
            workoutdb_lineage.audit_replacements(baseline, {**candidate, "exercises": [copied]}, snapshot)
        with self.assertRaisesRegex(ValueError, "Missing independently sourced active target"):
            workoutdb_lineage.audit_replacements(baseline, {**candidate, "redirects": {}}, snapshot)
        with self.assertRaisesRegex(ValueError, "changes saved logging defaults"):
            workoutdb_lineage.audit_replacements(baseline, {**candidate, "retired_tracking": {}}, snapshot)

    def test_staged_catalog_review_is_reproducible_and_leaves_checkout_untouched(self):
        before = import_catalog.CATALOG.read_bytes()
        catalog = json.loads(before)
        redirect_targets = set(catalog["redirects"].values())
        old = next(row for row in catalog["exercises"]
                   if row["id"].startswith("workoutdb-") and row["id"] not in redirect_targets)
        proposal = {"schema_version": 1, "baseline_sha256": sha256(before).hexdigest(),
                    "changes": [{"old_id": old["id"], "archive": "Synthetic archive test"}]}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "first"
            second = Path(directory) / "second"
            result = stage_workoutdb_review.stage(proposal, path)
            self.assertEqual(result, stage_workoutdb_review.stage(proposal, second))
            self.assertEqual(result["archived_count"], 1)
            self.assertEqual(result["replacement_count"], 0)
            updated = json.loads((path / "app/data/catalog.json").read_bytes())
            self.assertEqual(updated["retired"][old["id"]], "Synthetic archive test")
            self.assertEqual(updated["retired_tracking"][old["id"]], {
                "tracking_type": old["tracking_type"], "load_mode": old["load_mode"],
            })
            self.assertEqual([row for row in catalog["exercises"] if row["id"] != old["id"]], updated["exercises"])
            self.assertEqual(import_catalog.CATALOG.read_bytes(), before)
            with self.assertRaisesRegex(ValueError, "exact checkout catalog checksum"):
                stage_workoutdb_review.stage({**proposal, "baseline_sha256": "0" * 64}, Path(directory) / "stale")
            self.assertFalse((Path(directory) / "stale").exists())

    def test_staging_rejects_an_archive_with_active_progressions_or_equivalence(self):
        old = "workoutdb-bodyweight-butt-ups-de710ae200"
        baseline = import_catalog.CATALOG.read_bytes()
        proposal = {"schema_version": 1, "baseline_sha256": sha256(baseline).hexdigest(),
                    "changes": [{"old_id": old, "archive": "Synthetic archive test"}]}
        links = {old: [{"relation": "harder", "exercise_id": "oedb-1573"}]}
        with TemporaryDirectory() as directory, patch.object(
            stage_workoutdb_review, "relationship_references", return_value=links,
        ):
            target = Path(directory) / "candidate"
            with self.assertRaisesRegex(ValueError, rf"Cannot archive {old}.*oedb-1573.*app/data/exercise-relations\.json"):
                stage_workoutdb_review.stage(proposal, target)
            self.assertFalse(target.exists())
        self.assertEqual(import_catalog.CATALOG.read_bytes(), baseline)

    def test_staged_redirect_reports_existing_links_and_media_without_rewriting_registries(self):
        root = import_catalog.ROOT
        old = "workoutdb-bodyweight-butt-ups-de710ae200"
        baseline = import_catalog.CATALOG.read_bytes()
        paths = (stage_workoutdb_review.RELATION_MANIFEST, stage_workoutdb_review.MEDIA_REGISTRY)
        original = {path: (root / path).read_bytes() for path in paths}
        links = stage_workoutdb_review.relationship_references({
            "version": 1, "progressions": [["oedb-2507", old], [old, "fitnesslog-standing-ab-wheel-full-rollout"]],
            "alternatives": [], "equivalents": {"oedb-1573": old},
        })
        demos, _ = stage_workoutdb_review.media_registries(original[paths[1]].decode())
        aliases = {old: "oedb-1573"}
        replacement = {
            "id": "synthetic-stage-example", "name": "Synthetic Stage Example", "aliases": [],
            "equipment": ["bodyweight"], "difficulty": "intermediate", "modality": "strength",
            "movement_pattern": "anti_extension", "tracking_type": "bodyweight_reps", "laterality": "bilateral",
            "muscles": {"primary": ["rectus_abdominis"], "secondary": []},
            "evidence": {"basis": "documented-demands", "publisher": "Fixture", "url": "https://example.test/fixture",
                         "note": "For staging regression only."},
        }
        proposal = {"schema_version": 1, "baseline_sha256": sha256(baseline).hexdigest(),
                    "changes": [{"old_id": old, "replacement": replacement}]}
        with (
            TemporaryDirectory() as directory,
            patch.object(stage_workoutdb_review, "relationship_references", return_value=links),
            patch.object(stage_workoutdb_review, "media_registries", return_value=(demos, aliases)),
        ):
            staged = Path(directory) / "candidate"
            report = stage_workoutdb_review.stage(proposal, staged)
            self.assertEqual(report, json.loads((staged / "replacement-report.json").read_bytes()))
            self.assertEqual(report["rows"][old]["target_id"], "fitnesslog-synthetic-stage-example")
            self.assertEqual(report["runtime_references"][old], {
                "old": {
                    "relationships": [
                        {"relation": "easier", "exercise_id": "oedb-2507"},
                        {"relation": "harder", "exercise_id": "fitnesslog-standing-ab-wheel-full-rollout"},
                        {"relation": "has_equivalent", "exercise_id": "oedb-1573"},
                    ],
                    "demo": {"exercise_id": "oedb-1573", "poster": "ab-wheel-rollout"},
                },
                "target": {},
            })
            for path, data in original.items():
                self.assertFalse((staged / path).exists())
                self.assertEqual((root / path).read_bytes(), data)

        references = stage_workoutdb_review.runtime_references({old: {"target_id": "oedb-1573"}}, links, demos, aliases)
        self.assertEqual(references[old]["target"], {
            "relationships": [{"relation": "equivalent_of", "exercise_id": old}],
            "demo": {"exercise_id": "oedb-1573", "poster": "ab-wheel-rollout"}, "demo_aliases": [old],
        })
        changed_registry = original[paths[1]].decode().replace("const catalogDemos = new Map([\n",
                                                               "const catalogDemos = new Map([\n    ...dynamicDemos,\n")
        with self.assertRaisesRegex(ValueError, "Could not read every entry in the literal catalogDemos"):
            stage_workoutdb_review.media_registries(changed_registry)

    def test_legacy_media_check_rejects_mismatched_thumbnails_and_unreviewed_hosts(self):
        video = "https://www.youtube.com/embed/synthetic01"
        thumbnail = "https://i.ytimg.com/vi/different01/preview.jpg"
        self.assertEqual(
            workoutdb_lineage.legacy_media_link({"video_search_url": video, "thumbnail": thumbnail}),
            {"youtube_reference": "embed", "well_formed_video_id": True, "same_video_thumbnail": False},
        )
        self.assertEqual(
            workoutdb_lineage.legacy_media_link({"video_search_url": video + "suffix"}),
            {"youtube_reference": "embed", "well_formed_video_id": False, "same_video_thumbnail": False},
        )
        self.assertEqual(
            workoutdb_lineage.legacy_media_link({"video_search_url": "https://example.test/embed/synthetic01"}), {},
        )

    def test_legacy_rows_must_match_first_export_once_by_exact_id(self):
        self.files["workoutdatabase oud/pionnen.json"].append({"id": "pionnen__shuttle_run"})
        self.assertRaisesRegex(ValueError, "same ID", self.audit, self.current, self.external)
        self.files["workoutdatabase oud/pionnen.json"] = [{"id": "Different exercise"}]
        self.assertRaisesRegex(ValueError, "one-to-one", self.audit, self.current, self.external)

    def test_a_title_or_alias_alone_does_not_establish_an_external_row(self):
        self.external["media"]["images"][0]["url"] += "/unmatched.jpg"
        report = self.audit(self.current, self.external)
        self.assertEqual(report["by_role"]["merged"]["without_predecessor_evidence"], 1)
        self.assertNotIn("free_exercise_db", report["rows"]["new_movement"])

    def test_repeated_english_instructions_do_not_count_as_unique_evidence(self):
        repeated = Counter({workoutdb_lineage.english_steps(self.seed["instructions"]): 2})
        result = workoutdb_lineage.free_exercise_match(self.external, {self.seed["id"]: self.seed}, repeated)
        self.assertTrue(result["exact_source_id_alias"])
        self.assertFalse(result["same_unique_english_step_list"])

    def test_optional_cli_requires_every_pinned_input(self):
        script = report_catalog_provenance.ROOT / "tools" / "report_catalog_provenance.py"
        for flag in ("--workoutdb-export", "--workoutdb-fruitautomaat-archive"):
            with self.subTest(flag=flag):
                result = subprocess.run([sys.executable, str(script), flag, "fixture.json"],
                                        capture_output=True, check=False)
                self.assertEqual(result.returncode, 2)
                self.assertIn(b"requires all three --workoutdb inputs", result.stderr)
        for arguments, expected in (
            (["--workoutdb-field-origins"], b"requires all four pinned Workout Database inputs"),
            (["--workoutdb-clearances", "fixture.json"], b"requires --workoutdb-field-origins"),
        ):
            with self.subTest(arguments=arguments):
                result = subprocess.run([sys.executable, str(script), *arguments], capture_output=True, check=False)
                self.assertEqual(result.returncode, 2)
                self.assertIn(expected, result.stderr)


if __name__ == "__main__":
    unittest.main()
