import unittest

from tools.catalog_growth import FREE_EXERCISE_DB
from tools import openbody_lineage


class OpenBodyLineageTests(unittest.TestCase):
    def setUp(self):
        self.registry = {"move.one": {"names": ["Movement One"]}}
        self.upstream = {
            "Movement_One": {"id": "Movement_One", "name": "Movement One", "category": "strength",
                             "equipment": "dumbbell", "level": "expert"},
            "Other": {"id": "Other", "name": "Other", "level": "beginner"},
        }
        self.reviewed = [{**self.upstream["Movement_One"], "origin": "move.one"}]
        self.worklist = {"upstream": FREE_EXERCISE_DB["url"], "commit": FREE_EXERCISE_DB["revision"], "mappings": [
            {"id": "Movement_One", "name": "Movement One", "canonical": "move.one"},
            {"id": "Other", "name": "Other", "canonical": None},
        ]}

    def test_worklist_verifies_all_ids_and_preserves_a_publisher_unassigned_row(self):
        mappings, parents = openbody_lineage.join_worklist(self.registry, self.worklist, self.upstream)
        self.assertEqual(parents, {"move.one": ["Movement_One"]})
        self.assertEqual(mappings["Other"]["canonical"], None)
        for update in ({"canonical": "missing"}, {"name": "Wrong exercise"}, {"instructions": ["Prose"]}):
            with self.subTest(update=update):
                worklist = {**self.worklist, "mappings": [self.worklist["mappings"][0],
                                                        {**self.worklist["mappings"][1], **update}]}
                with self.assertRaises(ValueError):
                    openbody_lineage.join_worklist(self.registry, worklist, self.upstream)

    def test_ratings_require_the_exact_grade_and_openbody_link(self):
        mappings, parents = openbody_lineage.join_worklist(self.registry, self.worklist, self.upstream)
        endpoint = FREE_EXERCISE_DB["url"] + f"/blob/{FREE_EXERCISE_DB['revision']}/exercises/"
        references = {"move.one": {"role": "primary", "target": "openbody-move"}}
        evidence = {"basis": "reviewed-crosswalk", "url": endpoint + "Movement_One.json"}
        exercise = {"primary_source": {"id": "move.one"}, "difficulty": "advanced", "difficulty_evidence": evidence}

        def verify(record, reviewed=self.reviewed):
            return openbody_lineage.check_ratings(reviewed, mappings, parents, self.upstream, references,
                                                 {"openbody-move": record})

        self.assertEqual(verify(exercise)["openbody-move"]["published_grade"], "expert")
        with self.assertRaisesRegex(ValueError, "grade disagrees"):
            verify({**exercise, "difficulty": "beginner"})
        with self.assertRaisesRegex(ValueError, "lacks its exact OpenBody lineage"):
            verify({**exercise, "difficulty_evidence": {**evidence, "url": endpoint + "Other.json"}})
        with self.assertRaisesRegex(ValueError, "fields or one-to-one link disagree"):
            verify(exercise, reviewed=[{**self.reviewed[0], "equipment": "barbell"}])
        with self.assertRaisesRegex(ValueError, "exact pinned exercise URL"):
            verify({**exercise, "difficulty_evidence": {**evidence, "url": evidence["url"].replace(
                FREE_EXERCISE_DB["revision"], "main")}})

    def test_predecessor_matching_checks_complete_payload_and_unique_renames(self):
        earlier = {"same": {"level": "beginner", "instructions": ["A"]},
                   "old": {"level": "expert", "instructions": ["B"]}}
        upstream = {"same": {**earlier["same"], "id": "same"},
                    "new": {**earlier["old"], "id": "new", "images": ["new/0.jpg"]}}
        self.assertEqual(openbody_lineage.match_predecessors(upstream, earlier), {"new": "old"})
        with self.assertRaisesRegex(ValueError, "No unique exact"):
            openbody_lineage.match_predecessors(upstream, {**earlier, "ambiguous": earlier["old"]})
        with self.assertRaisesRegex(ValueError, "source fields disagree"):
            openbody_lineage.match_predecessors({**upstream, "same": {**upstream["same"], "level": "expert"}}, earlier)

    def test_earliest_wrkout_can_change_instruction_prose_without_changing_the_facts(self):
        initial = {"one": {"level": "expert", "mechanicsType": "compound", "instructions": ["Original"]}}
        later = {"one": {"level": "expert", "mechanic": "compound", "instructions": ["Revised"]}}
        self.assertEqual(openbody_lineage.compare_initial_wrkout(initial, later), ["one"])
        later["one"]["level"] = "beginner"
        with self.assertRaisesRegex(ValueError, "structured field disagrees"):
            openbody_lineage.compare_initial_wrkout(initial, later)
