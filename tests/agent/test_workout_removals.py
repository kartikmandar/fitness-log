"""Verify exact scoped set removal against the shared owner journal."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from urllib.parse import urlencode
from uuid import uuid4

from test_agent_api import AgentContractCase, DAY
from portable import PortableApp


LOOKUP = "/api/v1/workout-sets/by-exercise"
REMOVALS = "/api/v1/workout-sets/removals"
READ_DELETE = ("workouts:read", "workouts:delete")
LOCATION = {"date": DAY, "weekday": "saturday", "exerciseId": "retired-practice-lift"}
FLOOR = "floor-push-up"
BRIDGE = "glute-bridge"
ROTATION = {"rotationId": "old-rotation", "ordinal": 0, "routineId": "old-routine"}
FIRST = {"resistance": "band-2", "reps": 6, "rpe": 7.5, "rir": 1, "side": "right", "setup": "Owner's private stance."}
REMOVED = {"resistance": "external-load", "reps": 9, "load": 17.5, "unit": "kg",
           "setType": "drop", "setup": "Owner's private load setup."}
THIRD = {"resistance": "bodyweight", "durationSeconds": 31, "distanceMeters": 12.5, "side": "left"}


class WorkoutRemovalTests(AgentContractCase):
    def lookup(self, token, location=LOCATION, *, include_custom=False):
        query = {**location, **({"includeCustom": "true"} if include_custom else {})}
        return self.request(f"{LOOKUP}?{urlencode(query)}", token=token)[0]

    def remove(self, token, payload, *, key=None, status=200):
        return self.request(REMOVALS, "POST", status, token, key or str(uuid4()), payload)

    def seed(self, owner, records):
        return self.request("/api/log", "PUT", payload={"revision": 0, "records": records,
                                                        "restoreRotationHistory": True}, headers=owner)[0]

    def test_exact_alternate_slot_removal_replays_once_and_preserves_every_other_field(self):
        owner = self.owner()
        actor_id, actor = self.issue("remove-approved", READ_DELETE)
        _, alternate = self.issue("other-remove-agent", READ_DELETE)
        _, writer = self.issue("ordinary-writer", ("workouts:read", "workouts:write"))
        _, delete_only = self.issue("delete-only", ("workouts:delete",))
        exercise = LOCATION["exerciseId"]
        before = self.seed(owner, {
            DAY: {"workouts": {"monday": {exercise: [REMOVED]}, "saturday": {exercise: [FIRST, REMOVED, THIRD],
                        BRIDGE: [FIRST]}}, "notes": "Owner's private journal note.", "steps": 5000,
                  "health": {"workoutMinutes": 20}, "kneeNext": 3, "strength": True,
                  "rotationCompletion": ROTATION, "exerciseSwaps": {"saturday": {FLOOR: exercise}}},
            "2024-01-04": {"notes": "Unrelated date."},
        })
        lookup = self.lookup(actor)
        self.assertNotIn("setup", lookup["sets"][1])
        payload = {**LOCATION, "setNumber": 2, "snapshot": lookup["snapshot"]}

        self.remove(writer, payload, status=403)
        self.remove(delete_only, payload, status=403)
        self.request(REMOVALS, "POST", status=401, payload=payload, key=str(uuid4()))
        self.remove(actor, {**payload, "setNumber": False}, status=400)
        self.remove(actor, {**payload, "setNumber": 4}, status=404)
        self.remove(actor, {**payload, "weekday": "monday"}, status=409)
        self.remove(actor, {**payload, "date": "2024-01-04"}, status=409)
        self.remove(actor, {**payload, "exerciseId": BRIDGE}, status=409)
        self.assertEqual(self.request("/api/log", headers=owner)[0], before)

        key = str(uuid4())
        with ThreadPoolExecutor(max_workers=5) as pool:
            responses = list(pool.map(lambda _: self.remove(actor, payload, key=key), range(5)))
        receipt = {**LOCATION, "setNumber": 2, "remainingSets": 2}
        self.assertEqual(sum("Idempotency-Replayed" not in headers for _, headers in responses), 1)
        self.assertTrue(all(result == receipt for result, _ in responses))
        self.remove(actor, {**payload, "setNumber": 1}, key=key, status=409)
        self.remove(alternate, payload, key=key, status=409)
        self.remove(actor, payload, status=409)
        self.app = PortableApp({"FITNESSLOG_DB": str(self.database),
                               "FITNESSLOG_PASSWORD_FILE": str(self.directory / "owner-password")})
        replay, headers = self.remove(actor, payload, key=key)
        self.assertEqual(replay, receipt)
        self.assertEqual(headers["Idempotency-Replayed"], "true")
        self.app.agents.tokens.revoke(actor_id)
        self.remove(actor, payload, key=key, status=401)

        expected = deepcopy(before)
        expected["revision"] += 1
        expected["records"][DAY]["workouts"]["saturday"][exercise] = [FIRST, THIRD]
        self.assertEqual(self.request("/api/log", headers=owner)[0], expected)
        self.assertEqual([item["setNumber"] for item in self.lookup(alternate)["sets"]], [1, 2])
        with closing(self.app.store.connect()) as connection:
            receipts = connection.execute("SELECT operation, request_key, token_id FROM agent_write_receipts").fetchall()
        self.assertEqual(receipts, [("remove_workout_set", key, actor_id)])

    def test_last_set_only_prunes_its_orphaned_quick_marker_and_empty_slot(self):
        owner = self.owner()
        _, actor = self.issue("quick-remove", READ_DELETE)
        bridge = {"exerciseId": BRIDGE, "name": "Owner's bridge"}
        push_up = {"exerciseId": FLOOR, "name": "Owner's push-up"}
        before = self.seed(owner, {DAY: {
            "workouts": {"wednesday": {FLOOR: [REMOVED], BRIDGE: [FIRST]}, "monday": {FLOOR: [THIRD]}},
            "quickWorkout": {"slot": "wednesday", "exercises": [bridge, push_up]},
        }})
        floor = {"date": DAY, "weekday": "wednesday", "exerciseId": FLOOR}
        removal = {**floor, "setNumber": 1, "snapshot": self.lookup(actor, floor)["snapshot"]}
        self.assertEqual(self.remove(actor, removal)[0], {**floor, "setNumber": 1, "remainingSets": 0})
        saved, _ = self.request("/api/log", headers=owner)
        entry = saved["records"][DAY]
        self.assertEqual(entry["quickWorkout"], {"slot": "wednesday", "exercises": [bridge]})
        equivalent = {**floor, "exerciseId": BRIDGE}
        self.remove(actor, {**equivalent, "setNumber": 1, "snapshot": self.lookup(actor, equivalent)["snapshot"]})
        saved, _ = self.request("/api/log", headers=owner)
        self.assertEqual(saved["records"][DAY]["workouts"], {"monday": {FLOOR: [THIRD]}})
        self.assertNotIn("quickWorkout", saved["records"][DAY])
        alternate = {**floor, "weekday": "monday"}
        self.remove(actor, {**alternate, "setNumber": 1, "snapshot": self.lookup(actor, alternate)["snapshot"]})
        saved, _ = self.request("/api/log", headers=owner)
        self.assertEqual(saved, {"revision": before["revision"] + 3, "records": {}})

    def test_removal_of_current_custom_shadow_requires_opt_in_and_explicit_routine_scope(self):
        owner = self.owner()
        _, agent = self.issue("public-only", READ_DELETE)
        _, scoped = self.issue("custom-remover", (*READ_DELETE, "routines:read"))
        _, other_scoped = self.issue("other-custom-remover", (*READ_DELETE, "routines:read"))
        self.app.routines.write({"revision": 0, "routines": [], "schedule": {}, "customExercises": [
            {"id": FLOOR, "name": "Owner's custom movement", "difficulty": "beginner", "equipmentGroup": "bodyweight"},
        ]})
        before = self.seed(owner, {DAY: {"workouts": {"wednesday": {FLOOR: [FIRST]}}, "notes": "Keep this."}})
        location = {"date": DAY, "weekday": "wednesday", "exerciseId": FLOOR}
        masked = self.lookup(agent, location)
        self.assertEqual(masked["sets"], [])
        target = {**location, "setNumber": 1, "snapshot": self.lookup(scoped, location, include_custom=True)["snapshot"]}
        expected = {"error": "The selected workout set is unavailable."}
        self.assertEqual(self.remove(agent, {**target, "snapshot": masked["snapshot"]}, status=404)[0], expected)
        self.assertEqual(self.remove(scoped, target, status=404)[0], expected)
        custom = {**target, "includeCustom": True}
        self.remove(agent, custom, status=403)
        self.remove(scoped, {**target, "includeCustom": 1}, status=400)
        self.assertEqual(self.request("/api/log", headers=owner)[0], before)
        key = str(uuid4())
        receipt, _ = self.remove(scoped, custom, key=key)
        self.assertEqual(receipt, {**location, "setNumber": 1, "remainingSets": 0})
        self.remove(scoped, target, key=key, status=404)
        self.remove(other_scoped, custom, key=key, status=409)
        self.assertEqual(self.remove(scoped, custom, key=key)[0], receipt)
        saved = self.request("/api/log", headers=owner)[0]["records"][DAY]
        self.assertEqual(saved["notes"], "Keep this.")
        self.assertNotIn("workouts", saved)
