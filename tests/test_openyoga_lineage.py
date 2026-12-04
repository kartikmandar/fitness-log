from hashlib import sha256
from io import BytesIO
import json
import tarfile
import unittest

from tools import catalog_growth, openyoga_lineage


class OpenYogaLineageTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = [
            {"id": "test-floor", "name": "Floor pose", "category": "floor", "difficulty": 2},
            {"id": "test-standing", "name": "Standing pose", "category": "standing", "altNames": ["Standing alias"]},
            {"id": "test-breath", "name": "Breathing", "category": "breath"},
        ]
        self.profile = {
            "revision": "fixture",
            "source_file": "catalog.json",
            "attribution_file": "ATTRIBUTION.md",
            "primary_ids": ["openyoga-test-floor"],
            "source_aliases": [{"source_id": "test-standing", "target": "other-standing"}],
        }
        self.records = {
            "openyoga-test-floor": {"primary_source": {"id": "test-floor"},
                                    "difficulty": "beginner", "difficulty_evidence": None},
        }
        self.first_catalog = json.dumps(self.snapshot).encode()

    def archive(self, *, missing_pose=None):
        catalog = json.dumps([{**row, "description": "Unshipped text"} for row in self.snapshot]).encode()
        self.profile["upstream_sha256"] = sha256(catalog).hexdigest()
        entries = {"catalog.json": catalog, "ATTRIBUTION.md": b"Fixture",
                   "LICENSE-DATA": b"Fixture", "README.md": b"Fixture"}
        entries.update({
            f"poses/{row['id']}.json": json.dumps({"pose": row["id"], "bones": {}}).encode()
            for row in self.snapshot if row["id"] != missing_pose
        })
        data = BytesIO()
        with tarfile.open(fileobj=data, mode="w:gz") as archive:
            for path, contents in entries.items():
                member = tarfile.TarInfo(f"open-yoga-poses-fixture/{path}")
                member.size = len(contents)
                archive.addfile(member, BytesIO(contents))
        return data.getvalue()

    def test_import_rejects_unreviewed_publisher_fields(self):
        self.assertEqual(len(list(catalog_growth.yoga_rows(self.snapshot))), 3)
        for field, value in (("description", "Teaching prose"), ("bones", {}),
                             ("altNames", [{"description": "Not an alias"}]), ("difficulty", True)):
            with self.subTest(field=field):
                with self.assertRaisesRegex(ValueError, "Review Open Yoga Poses snapshot fields"):
                    list(catalog_growth.yoga_rows([{**self.snapshot[0], field: value}]))
        with self.assertRaisesRegex(ValueError, "Duplicate Open Yoga Poses snapshot ID"):
            list(catalog_growth.yoga_rows([self.snapshot[0], self.snapshot[0]]))

    def test_report_joins_both_releases_and_separates_catalog_fields_from_pose_files(self):
        result = openyoga_lineage.audit(self.profile, self.records, self.snapshot, self.archive(),
                                       self.first_catalog)
        self.assertEqual(result["source_role_counts"], {"primary": 1, "merged": 1, "deferred": 1})
        self.assertEqual(result["primary_grade_sources"], {"published_grade": 1})
        self.assertEqual(result["omitted_catalog_field_counts"], {"description": 3})
        self.assertEqual(result["pose_file_field_counts"], {"pose": 3, "bones": 3})
        self.assertEqual(result["references"]["test-standing"], {"role": "merged", "target": "other-standing"})

    def test_report_rejects_projection_differences_and_missing_pose_files(self):
        first_rows = [{**self.snapshot[0], "name": "Different"}, *self.snapshot[1:]]
        different_first = json.dumps(first_rows).encode()
        with self.assertRaisesRegex(ValueError, "differs from its reviewed public projections"):
            openyoga_lineage.audit(self.profile, self.records, self.snapshot, self.archive(), different_first)
        with self.assertRaisesRegex(ValueError, "catalog IDs and accompanying pose files disagree"):
            openyoga_lineage.audit(self.profile, self.records, self.snapshot, self.archive(missing_pose="test-floor"),
                                   self.first_catalog)
