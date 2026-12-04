"""Exercise swap proposals share the dated plan and journal transactions."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from agent_tokens import AgentTokenStore
from offline_workouts import OfflineWorkoutStore
from routine_drafts import DraftError
from routine_store import RoutineStore
from shared_server import LogStore
from workout_swap_drafts import WorkoutSwapDraftStore


NOW = datetime(2026, 12, 3, 5, tzinfo=UTC)
TODAY = "2026-12-02"
FUTURE = "2026-12-03"
SLOT = "wednesday"
PRESS = "floor-push-up"
TIMED = "quad-set"
REPLACEMENT = "wall-push-up"
OTHER = "incline-push-up"
BEFORE = "kneeling-push-up"
HOLD = "shoulder-blade-set"
HISTORICAL = "retired-push-up"
CUSTOM = "private-exercise"
ACTIVE = {PRESS: "bodyweight_reps", REPLACEMENT: "bodyweight_reps", OTHER: "bodyweight_reps",
          BEFORE: "bodyweight_reps", TIMED: "time", HOLD: "time_weight"}
NAMES = {exercise: exercise.replace("-", " ").capitalize() for exercise in (*ACTIVE, HISTORICAL)}


def routine(identifier, *exercise_ids):
    return {"id": identifier, "name": f"Routine {identifier}",
            "exercises": [{"exerciseId": exercise, "sets": 2, "reps": 6} for exercise in exercise_ids]}


def custom(exercise_id):
    return {"id": exercise_id, "name": "Private label", "equipmentGroup": "bodyweight",
            "difficulty": "unknown", "cue": "Private cue"}


class WorkoutSwapDraftTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        database = directory / "fitness.sqlite3"
        self.store = LogStore(database)
        self.routines = RoutineStore(database)
        self.zone = ZoneInfo("America/Los_Angeles")
        self.now = NOW
        self.tokens = AgentTokenStore(self.store)
        self.token = self.tokens.issue("fixture agent", ("catalog:read",), 2, directory / "token-a")["id"]
        self.other_token = self.tokens.issue("other fixture agent", ("catalog:read",), 2, directory / "token-b")["id"]
        self.offline = OfflineWorkoutStore(
            self.store.connect, self.zone, "metric", read_plan=self.routines.read_in_transaction,
            swap_exercises=(ACTIVE, {}), clock=lambda: self.now,
        )
        self.drafts = WorkoutSwapDraftStore(self.store, self.routines, self.offline, self.zone, exercise_names=NAMES)
        self.plan = self.routines.write({"revision": 0, "routines": [routine("main", PRESS, TIMED), routine("other", TIMED)],
                                         "schedule": {SLOT: "main", "thursday": "main"}, "customExercises": []})

    def payload(self, source=PRESS, replacement=REPLACEMENT, day=TODAY):
        return {"date": day, "basePlanRevision": self.plan["revision"], "sourceExerciseId": source,
                "replacementExerciseId": replacement}

    def propose(self, payload=None, *, key=None, token=None):
        return self.drafts.submit(token or self.token, key or str(uuid4()), self.payload() if payload is None else payload)

    def assert_rejected(self, status, action, *args, **kwargs):
        with self.assertRaises(DraftError) as raised:
            action(*args, **kwargs)
        self.assertEqual(raised.exception.status, status, str(raised.exception))

    def set_plan(self, **changes):
        self.plan = self.routines.write({**self.plan, **changes})

    def set_records(self, records):
        return self.store.write(records, self.store.read()["revision"])

    def test_submit_apply_and_retries_preserve_every_other_journal_field(self):
        work_set = {"reps": 7, "resistance": "bodyweight", "note": "Owner-only note", "plannedSetNumber": 2}
        entry = {
            "notes": "Owner-only journal", "proteinMeals": 2,
            "workouts": {SLOT: {PRESS: [work_set], BEFORE: [work_set], REPLACEMENT: [work_set]},
                         "monday": {PRESS: [work_set]}},
            "exerciseSwaps": {SLOT: {PRESS: BEFORE}, "monday": {PRESS: OTHER}},
        }
        original = self.set_records({TODAY: entry, "2026-11-30": {"notes": "Other date"}})
        key = str(uuid4())
        receipt, replayed = self.propose(key=key)
        draft_id = receipt["id"]
        self.assertFalse(replayed)
        self.assertEqual(receipt, {
            "id": draft_id, "status": "pending", "date": TODAY, "slot": SLOT, "basePlanRevision": self.plan["revision"],
            "sourceExerciseId": PRESS, "replacementExerciseId": REPLACEMENT, "beforeReplacementId": BEFORE,
        })
        self.assertEqual(self.propose(key=key), (receipt, True))
        self.assert_rejected(409, self.propose, key=key, token=self.other_token)
        self.assert_rejected(409, self.propose, self.payload(replacement=OTHER), key=key)
        self.assertEqual(self.store.read(), original)
        item = {**receipt, "sourceName": NAMES[PRESS], "replacementName": NAMES[REPLACEMENT],
                "beforeReplacementName": NAMES[BEFORE], "stale": False}
        self.assertEqual(self.drafts.pending(), {"items": [item], "nextOffset": None})
        self.assertEqual(self.drafts.review(draft_id), {"item": item})

        applied = self.drafts.apply(draft_id)
        self.assertEqual(applied, {"item": {**item, "status": "applied"}})
        expected = {**original["records"], TODAY: {**entry, "exerciseSwaps": {SLOT: {PRESS: REPLACEMENT},
                                                                            "monday": {PRESS: OTHER}}}}
        after = {"revision": original["revision"] + 1, "records": expected}
        self.assertEqual(self.store.read(), after)
        self.assertEqual(self.routines.read(), self.plan)
        self.assertEqual(self.drafts.apply(draft_id), applied)
        self.assertEqual(self.propose(key=key), ({**receipt, "status": "applied"}, True))
        self.assertEqual(self.store.read(), after)
        self.assert_rejected(409, self.drafts.dismiss, draft_id)

    def test_targeted_baseline_preserves_unrelated_changes_and_rejects_competing_targets(self):
        first, _ = self.propose()
        competing, _ = self.propose(self.payload(replacement=OTHER))
        timed, _ = self.propose(self.payload(source=TIMED, replacement=HOLD))
        self.set_records({TODAY: {"produceMeals": 1}, "2026-12-01": {"notes": "Unrelated"}})
        self.drafts.apply(timed["id"])
        self.assertFalse(self.drafts.review(first["id"])["item"]["stale"])
        self.drafts.apply(first["id"])
        self.assertTrue(self.drafts.review(competing["id"])["item"]["stale"])
        self.assert_rejected(409, self.drafts.apply, competing["id"])
        self.assertEqual(self.store.read()["records"][TODAY], {"produceMeals": 1, "exerciseSwaps": {
            SLOT: {PRESS: REPLACEMENT, TIMED: HOLD},
        }})

        self.set_plan(routines=[routine("main", PRESS, BEFORE)])
        self.set_records({})
        first, _ = self.propose()
        self.set_records({TODAY: {"exerciseSwaps": {SLOT: {BEFORE: REPLACEMENT}}}})
        self.assertTrue(self.drafts.review(first["id"])["item"]["stale"])
        self.assert_rejected(409, self.drafts.apply, first["id"])

    def test_two_owner_approvals_for_the_same_source_commit_only_once(self):
        first, _ = self.propose()
        second, _ = self.propose(self.payload(replacement=OTHER))
        barrier = Barrier(2, timeout=5)

        def apply(receipt):
            barrier.wait()
            try:
                return self.drafts.apply(receipt["id"])["item"]["replacementExerciseId"]
            except DraftError as error:
                return error.status

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(apply, (first, second)))
        self.assertIn(409, results)
        winner = next(value for value in results if isinstance(value, str))
        self.assertEqual(self.store.read(), {"revision": 1, "records": {TODAY: {"exerciseSwaps": {SLOT: {PRESS: winner}}}}})

    def test_missing_and_private_exercises_and_hidden_before_mapping(self):
        self.set_plan(customExercises=[custom(CUSTOM), custom(OTHER)])
        for source, target in (("missing-movement", REPLACEMENT), (PRESS, HISTORICAL), (PRESS, OTHER),
                               (CUSTOM, REPLACEMENT), (PRESS, CUSTOM)):
            with self.subTest(source=source, target=target):
                self.assert_rejected(404, self.propose, self.payload(source=source, replacement=target))
        self.set_records({TODAY: {"exerciseSwaps": {SLOT: {PRESS: CUSTOM}}}})
        receipt, _ = self.propose()
        self.assertNotIn("beforeReplacementId", receipt)
        self.assertNotIn(CUSTOM, repr(receipt))
        owner = self.drafts.review(receipt["id"])["item"]
        self.assertEqual(owner["beforeReplacementId"], CUSTOM)
        self.assertEqual(owner["beforeReplacementName"], "Private label")
        self.assertNotIn("Private cue", repr(owner))

        self.set_plan(routines=[routine("main", HISTORICAL, TIMED)], customExercises=[])
        self.set_records({})
        receipt, _ = self.propose(self.payload(source=HISTORICAL))
        applied = self.drafts.apply(receipt["id"])["item"]
        self.assertEqual(applied["sourceExerciseId"], HISTORICAL)
        self.assertEqual(applied["sourceName"], NAMES[HISTORICAL])

    def test_dates_validate_the_reporting_day_dated_assignments_and_completion(self):
        for changes in ({"date": "2026-12-2"}, {"date": "2027-02-29"}, {"date": "2026-12-01"},
                        {"date": "1900-12-31"}, {"sourceExerciseId": "Floor-Push-Up"},
                        {"replacementExerciseId": PRESS}, {"basePlanRevision": True}, {"slot": "thursday"}):
            with self.subTest(changes=changes):
                self.assert_rejected(400, self.propose, {**self.payload(), **changes})
        self.assert_rejected(409, self.propose, self.payload(replacement=HOLD))
        self.assert_rejected(409, self.propose, self.payload(replacement=TIMED))
        self.assert_rejected(409, self.propose, self.payload(day="9999-12-31"))
        future, _ = self.propose(self.payload(day=FUTURE))
        self.assertEqual(future["slot"], "thursday")
        self.drafts.apply(future["id"])
        self.assertEqual(self.store.read()["records"], {FUTURE: {"exerciseSwaps": {"thursday": {PRESS: REPLACEMENT}}}})

        self.set_plan(dateOverrides={TODAY: "other"})
        self.assert_rejected(409, self.propose)
        override, _ = self.propose(self.payload(source=TIMED, replacement=HOLD))
        self.now += timedelta(days=1)
        self.assertTrue(self.drafts.review(override["id"])["item"]["stale"])
        self.assert_rejected(409, self.drafts.apply, override["id"])
        self.now = NOW

        self.set_plan(dateOverrides={}, rotation={"id": "rotation", "startDate": "2026-12-01", "routineIds": ["main", "other"]})
        self.assert_rejected(409, self.propose, self.payload(day=FUTURE))
        draft, _ = self.propose()
        self.set_records({TODAY: {"rotationCompletion": {"rotationId": "rotation", "routineId": "main", "ordinal": 0}}})
        self.assertTrue(self.drafts.review(draft["id"])["item"]["stale"])
        self.assert_rejected(409, self.drafts.apply, draft["id"])
        self.assert_rejected(409, self.propose)

    def test_completed_previous_rotation_changes_today_assignment_without_a_plan_edit(self):
        self.set_plan(routines=[routine("main", PRESS), routine("other", PRESS)], rotation={
            "id": "rotation", "startDate": "2026-12-01", "routineIds": ["main", "other"],
        })
        draft, _ = self.propose()
        marker = {"rotationId": "rotation", "routineId": "main", "ordinal": 0}
        journal = self.set_records({"2026-12-01": {"rotationCompletion": marker}})
        self.assertEqual(self.routines.read()["revision"], draft["basePlanRevision"])
        self.assertTrue(self.drafts.review(draft["id"])["item"]["stale"])
        self.assert_rejected(409, self.drafts.apply, draft["id"])
        self.assertEqual(self.store.read(), journal)
        replacement, _ = self.propose()
        self.assertEqual(self.drafts.apply(replacement["id"])["item"]["status"], "applied")

    def test_quick_workout_plan_revision_owner_authorization_and_rollback(self):
        draft, _ = self.propose()
        draft_id = draft["id"]
        quick = {"slot": SLOT, "exercises": [{"exerciseId": PRESS, "name": "Fixture press"}]}
        self.set_records({TODAY: {"quickWorkout": quick, "workouts": {SLOT: {PRESS: [{"reps": 3, "resistance": "bodyweight"}]}}}})
        self.assert_rejected(409, self.propose)
        self.assertTrue(self.drafts.review(draft_id)["item"]["stale"])
        self.set_records({})
        self.set_plan(schedule=self.plan["schedule"] | {"monday": "main"})
        self.assert_rejected(409, self.drafts.apply, draft_id)

        draft, _ = self.propose()
        draft_id = draft["id"]
        previous = self.store.read()

        def denied(connection):
            self.assertTrue(connection.in_transaction)
            raise DraftError(401, "Owner session required.")

        self.assert_rejected(401, self.drafts.apply, "unknown-draft", authorize=denied)
        self.assert_rejected(401, self.drafts.dismiss, draft_id, authorize=denied)
        with closing(self.store.connect()) as connection, connection:
            connection.execute("""
                CREATE TRIGGER reject_resolution BEFORE UPDATE ON workout_swap_drafts
                BEGIN SELECT RAISE(ABORT, 'fixture rejected resolution'); END
            """)
        with self.assertRaises(sqlite3.IntegrityError):
            self.drafts.apply(draft_id)
        self.assertEqual(self.store.read(), previous)
        self.assertEqual(self.drafts.review(draft_id)["item"]["status"], "pending")

    def test_pending_limits_dismiss_retry_and_revocation(self):
        key = str(uuid4())
        first, _ = self.propose(key=key)
        second, _ = self.propose(self.payload(replacement=OTHER))
        page = self.drafts.pending(0, 1)
        self.assertEqual(page["nextOffset"], 1)
        tail = self.drafts.pending(1, 1)
        self.assertIsNone(tail["nextOffset"])
        self.assertEqual({page["items"][0]["id"], tail["items"][0]["id"]}, {first["id"], second["id"]})
        self.assert_rejected(400, self.drafts.pending, 0, 0)
        with patch("workout_swap_drafts.MAX_PENDING", 2):
            self.assert_rejected(409, self.propose)
        dismissed = self.drafts.dismiss(second["id"])
        self.assertEqual(dismissed["item"]["status"], "dismissed")
        self.assertFalse(dismissed["item"]["stale"])
        self.assertEqual(self.drafts.dismiss(second["id"]), dismissed)
        self.assert_rejected(409, self.drafts.apply, second["id"])
        self.tokens.revoke(self.token)
        self.assert_rejected(401, self.propose, key=key)
        self.assertEqual(self.drafts.apply(first["id"])["item"]["status"], "applied")
