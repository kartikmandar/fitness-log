"""Verify routine progression rules through an isolated plan and review store."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from agent_tokens import AgentTokenStore
from routine_drafts import DraftError, RoutineDraftStore
from routine_store import RoutineStore, validate_routine


FIRST = {"exerciseId": "floor-push-up", "sets": 3, "reps": 10}
SECOND = {"exerciseId": "glute-bridge", "sets": 3, "reps": 12}
ROUTINE = {"id": "strength", "name": "Strength", "exercises": [FIRST, SECOND]}
REP_RANGE = {"minReps": 6, "maxReps": 8}
LOAD_STEP = {**REP_RANGE, "loadStep": 0.29, "loadUnit": "kg"}


def configured_routine(progression):
    return {**ROUTINE, "exercises": [{**FIRST, "pairedWithNext": True, "progression": progression}, SECOND]}


class RoutineProgressionTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.database = self.directory / "fixture.sqlite3"
        self.store = RoutineStore(self.database)
        self.plan = self.store.write({
            "revision": 0, "routines": [ROUTINE], "schedule": {"monday": "strength"}, "customExercises": [],
            "dateOverrides": {"2026-12-09": None},
            "programs": [{"id": "cycle", "name": "Cycle", "weeks": [{"saturday": "strength"}]}],
            "activeProgram": {"programId": "cycle", "startDate": "2026-12-07"},
            "rotation": {"id": "alternating", "startDate": "2026-12-14", "routineIds": ["strength"]},
        })

    def test_independent_optional_progression_round_trips_alongside_pairing(self):
        self.assertEqual(self.plan["routines"], [ROUTINE])
        for progression in (REP_RANGE, LOAD_STEP, {"minReps": 99, "maxReps": 99, "loadStep": 0.01, "loadUnit": "lb"}):
            with self.subTest(progression=progression):
                routine = configured_routine(progression)
                before = self.store.read()
                saved = self.store.write({**before, "routines": [routine]})
                self.assertEqual(saved, {**before, "revision": before["revision"] + 1, "routines": [routine]})
                self.assertEqual(RoutineStore(self.database).read(), saved)

        manual = self.store.write({**saved, "routines": [ROUTINE]})
        self.assertEqual(manual, {**saved, "routines": [ROUTINE], "revision": saved["revision"] + 1})

    def test_whole_step_normalizes_without_a_revision_change_for_equivalent_input(self):
        maximum = {"minReps": 1, "maxReps": 99, "loadStep": 2500, "loadUnit": "lb"}
        saved = self.store.write({**self.plan, "routines": [configured_routine(maximum)]})
        equivalent = configured_routine({**maximum, "loadStep": 2500.0})
        self.assertEqual(self.store.write({**saved, "routines": [equivalent]}), saved)
        self.assertIs(type(validate_routine(equivalent)["exercises"][0]["progression"]["loadStep"]), int)

    def test_malformed_rule_preserves_the_saved_plan(self):
        invalid = (
            None, [], {}, "manual", {"minReps": 6}, {**REP_RANGE, "extra": True},
            {**REP_RANGE, "minReps": False}, {**REP_RANGE, "maxReps": 8.0},
            {**REP_RANGE, "minReps": 0}, {**REP_RANGE, "maxReps": 100}, {**REP_RANGE, "minReps": 9},
            {**REP_RANGE, "loadStep": 1}, {**REP_RANGE, "loadUnit": "kg"},
            {**LOAD_STEP, "loadUnit": "g"}, {**LOAD_STEP, "loadUnit": None},
            *({**LOAD_STEP, "loadStep": step} for step in (
                None, False, "1.25", 0, -0.01, 0.001, 1.005, 2499.999, 2500.01,
                float("nan"), float("inf"), -float("inf"),
            )),
        )
        for progression in invalid:
            with self.subTest(progression=progression), self.assertRaises(ValueError):
                self.store.write({**self.plan, "routines": [configured_routine(progression)]})
        self.assertEqual(self.store.read(), self.plan)

    def test_fresh_agent_draft_changes_progression_only_after_owner_review(self):
        tokens = AgentTokenStore(self.store)
        token = tokens.issue("fixture-drafter", ("routines:draft", "routines:read"), 1, self.directory / "token")
        drafts = RoutineDraftStore(self.store, (FIRST["exerciseId"], SECOND["exerciseId"]))
        revision = self.plan["revision"]
        invalid = {"baseRevision": revision, "routine": configured_routine(None)}
        with self.assertRaises(DraftError) as error:
            drafts.submit(token["id"], str(uuid4()), invalid)
        self.assertEqual(error.exception.status, 400)

        routine = {**ROUTINE, "exercises": [{**FIRST, "progression": LOAD_STEP}, SECOND]}
        proposed, _ = drafts.submit(token["id"], str(uuid4()), {"baseRevision": revision, "routine": routine})
        self.assertEqual(proposed["routine"], routine)
        self.assertEqual(proposed["before"], ROUTINE)
        self.assertEqual(self.store.read(), self.plan)
        result = drafts.apply(proposed["id"], revision)
        self.assertEqual(result["draft"]["status"], "applied")
        self.assertEqual(result["plan"], {**self.plan, "revision": revision + 1, "routines": [routine]})
        self.assertEqual(self.store.read(), result["plan"])
