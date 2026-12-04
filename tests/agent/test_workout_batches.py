"""Verify atomic set batches, snapshot conflicts, and exercise visibility."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from urllib.parse import urlencode
from uuid import uuid4

from test_agent_api import AgentContractCase, DAY, LEGACY_ALIAS, LEGACY_RETIRED, LEGACY_ROUTINE, ORIGIN


BATCHES = "/api/v1/workout-sets/batches"
LOOKUP = "/api/v1/workout-sets/by-exercise"
EXERCISE = "single-arm-band-row"
LOCATION = {"date": DAY, "weekday": "tuesday", "exerciseId": EXERCISE}
ORIGINAL = {"reps": 6, "resistance": "band-2", "setup": "Private fixture setup"}
LEFT = {"reps": 8, "resistance": "band-1", "setType": "warm-up", "side": "left"}
RIGHT = {"reps": 10, "resistance": "external-load", "load": 12.5, "unit": "kg", "side": "right", "rpe": 8.5, "rir": 1}
READ_WRITE = ("workouts:read", "workouts:write")


class WorkoutBatchTests(AgentContractCase):
    def lookup(self, token, location=LOCATION):
        return self.request(f"{LOOKUP}?{urlencode(location)}", token=token)[0]

    def submit(self, token, payload, *, key=None, status=201):
        return self.request(BATCHES, "POST", status, token, key or str(uuid4()), payload)

    def batch(self, token, location=LOCATION, sets=None):
        return {**location, "snapshot": self.lookup(token, location)["snapshot"],
                "sets": [LEFT, RIGHT] if sets is None else sets}

    def test_selected_slot_batch_updates_once_and_replays_identical_receipt(self):
        writer_id, writer = self.issue("batch-reader-writer", READ_WRITE)
        _, second = self.issue("second-client", READ_WRITE)
        _, reader_only = self.issue("read-only", ("workouts:read",))
        _, write_only = self.issue("write-only", ("workouts:write",))
        owner = self.owner()
        plan = self.app.routines.read()
        marker = {"rotationId": "old-rotation", "ordinal": 0, "routineId": "old-routine"}
        quick = {"slot": "wednesday", "exercises": [{"exerciseId": EXERCISE, "name": "Private workout name"}]}
        before, _ = self.request("/api/log", "PUT", payload={"revision": 0, "restoreRotationHistory": True, "records": {
            DAY: {"workouts": {"tuesday": {EXERCISE: [ORIGINAL]}, "wednesday": {EXERCISE: [RIGHT]}},
                  "quickWorkout": quick, "rotationCompletion": marker, "notes": "Private daily note", "steps": 4100},
        }}, headers=owner)

        batch = self.batch(writer)
        stale = self.batch(second, sets=[{**RIGHT, "reps": 12}])
        self.assertEqual(stale["snapshot"], batch["snapshot"])
        self.submit(reader_only, batch, status=403)
        self.submit(write_only, batch, status=403)
        self.request(BATCHES, "POST", 401, headers={"HTTP_COOKIE": owner["HTTP_COOKIE"]})
        self.request(BATCHES, "POST", 403, token=writer, headers={"HTTP_ORIGIN": ORIGIN})
        self.assertEqual(self.request(BATCHES, "GET", 405, token=writer)[1]["Allow"], "POST")

        key = str(uuid4())
        with ThreadPoolExecutor(max_workers=3) as pool:
            receipts = list(pool.map(lambda _: self.submit(writer, batch, key=key), range(3)))
        expected = {**LOCATION, "sets": [{**LOCATION, "setNumber": 2, **LEFT}, {**LOCATION, "setNumber": 3, **RIGHT}]}
        self.assertTrue(all(result == expected for result, _ in receipts))
        self.assertEqual(sum("Idempotency-Replayed" not in headers for _, headers in receipts), 1)
        self.submit(second, batch, key=key, status=409)
        self.submit(second, stale, status=409)
        self.submit(writer, {**batch, "sets": list(reversed(batch["sets"]))}, key=key, status=409)
        replay, headers = self.submit(writer, batch, key=key)
        self.assertEqual(replay, expected)
        self.assertEqual(headers["Idempotency-Replayed"], "true")
        normalized = {**batch, "sets": [LEFT, {**RIGHT, "setType": "work"}]}
        self.assertEqual(self.submit(writer, normalized, key=key)[0], expected)

        after = self.request("/api/log", headers=owner)[0]
        recorded = before["records"][DAY]
        self.assertEqual(after, {"revision": before["revision"] + 1, "records": {DAY: {
            **recorded, "workouts": {**recorded["workouts"], "tuesday": {EXERCISE: [ORIGINAL, LEFT, RIGHT]}},
        }}})
        self.assertEqual(self.app.routines.read(), plan)
        self.assertEqual(self.lookup(writer)["sets"][1:], expected["sets"])
        with closing(self.app.store.connect()) as connection:
            receipts = connection.execute("SELECT operation, request_key, token_id FROM agent_write_receipts").fetchall()
        self.assertEqual(receipts, [("log_workout_sets", key, writer_id)])
        self.assertTrue(self.app.agents.tokens.revoke(writer_id))
        self.submit(writer, batch, key=key, status=401)

    def test_invalid_or_over_capacity_batch_leaves_no_sets_or_receipt(self):
        _, writer = self.issue("batch-limits", READ_WRITE)
        existing = self.app.store.write({DAY: {"workouts": {"tuesday": {EXERCISE: [ORIGINAL] * 7}}}}, 0)
        batch = self.batch(writer)
        key = str(uuid4())
        for invalid in ([], [LEFT] * 9, [LEFT, {**RIGHT, "side": None}], [LEFT, {"resistance": "band-2"}],
                        [LEFT, {**RIGHT, "setup": "Experimental"}], [LEFT, {**RIGHT, "load": True}],
                        [LEFT, {**RIGHT, "resistance": "bodyweight", "unit": None}], [LEFT, {**RIGHT, "reps": 100}]):
            with self.subTest(invalid=invalid):
                self.submit(writer, {**batch, "sets": invalid}, key=key, status=400)
        self.submit(writer, {**batch, "snapshot": "A" * 64}, status=400)
        self.submit(writer, {**batch, "date": "9999-12-31"}, status=400)
        self.submit(writer, {**batch, "weekday": "wednesday"}, status=409)
        self.submit(writer, batch, key=key, status=409)
        self.assertEqual(self.app.store.read(), existing)
        with closing(self.app.store.connect()) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM agent_write_receipts").fetchone()[0], 0)

        self.assertEqual(self.submit(writer, {**batch, "sets": [RIGHT]}, key=key)[0]["sets"][0]["setNumber"], 8)
        before_full_slot = self.app.store.write({DAY: {"workouts": {"tuesday": {
            f"fixture-{number}": [ORIGINAL] for number in range(16)
        }}}}, existing["revision"] + 1)
        self.submit(writer, self.batch(writer), status=409)
        self.assertEqual(self.app.store.read(), before_full_slot)

    def test_calendar_slot_and_exact_exercise_visibility_guards(self):
        _, writer = self.issue("batch-public", READ_WRITE)
        _, planner = self.issue("batch-routine-scope", (*READ_WRITE, "routines:read"))
        self.app.routines.write({"revision": 0, "routines": [LEGACY_ROUTINE],
                                 "schedule": {"wednesday": LEGACY_ROUTINE["id"]}, "customExercises": [
            {"id": exercise, "name": "Private custom exercise", "equipmentGroup": "bodyweight", "difficulty": "unknown"}
            for exercise in ("current-private", "glute-bridge")
        ]})
        self.app.store.write({DAY: {"workouts": {"tuesday": {LEGACY_ALIAS: [ORIGINAL], "unknown-archive": [ORIGINAL]}}}}, 0)
        natural = {**LOCATION, "weekday": "wednesday"}
        nonexistent = {**LOCATION, "weekday": "saturday"}
        self.submit(writer, self.batch(writer, nonexistent), status=404)
        self.submit(writer, self.batch(writer, {**LOCATION, "exerciseId": "unknown-archive"}), status=404)
        self.assertEqual(self.submit(writer, self.batch(writer, {**LOCATION, "exerciseId": LEGACY_ALIAS}))[0]["exerciseId"],
                         LEGACY_ALIAS)
        planned = {**natural, "exerciseId": LEGACY_RETIRED}
        self.submit(writer, self.batch(writer, planned), status=404)
        self.assertEqual(self.submit(planner, self.batch(planner, planned))[0]["exerciseId"], LEGACY_RETIRED)
        self.assertEqual(self.submit(writer, self.batch(writer, natural))[0]["sets"][0]["setNumber"], 1)
        for id in ("current-private", "glute-bridge"):
            with self.subTest(id=id):
                location = {**natural, "exerciseId": id}
                self.submit(writer, self.batch(writer, location), status=404)
                self.assertEqual(self.submit(planner, self.batch(planner, location))[0]["exerciseId"], id)
