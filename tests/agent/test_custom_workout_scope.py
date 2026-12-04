"""Verify role-scoped custom exercise access on a disposable journal."""

from contextlib import closing
from urllib.parse import urlencode
from uuid import uuid4

from test_agent_api import AgentContractCase, DAY, LEGACY_ALIAS, LEGACY_CANONICAL, LEGACY_RETIRED


ADJUSTMENTS = "/api/v1/workout-adjustments"
LOOKUP = "/api/v1/workout-sets/by-exercise"
CORRECTIONS = "/api/v1/workout-sets/corrections"
BATCHES = "/api/v1/workout-sets/batches"
READ_WRITE = ("workouts:read", "workouts:write")
PLANNER = (*READ_WRITE, "routines:read")
CUSTOM = "custom-fixture-hold"
SHADOW = "glute-bridge"
OPAQUE = "archived-fixture-exercise"
PUBLIC = "floor-push-up"
DEMO = "hip-hinge"
PUBLIC_SWAPS = {"monday": {PUBLIC: LEGACY_RETIRED, LEGACY_ALIAS: DEMO}}
CUSTOM_SWAPS = {"tuesday": {CUSTOM: PUBLIC}, "wednesday": {DEMO: CUSTOM},
                "thursday": {SHADOW: PUBLIC}, "friday": {DEMO: SHADOW}}
OPAQUE_SWAPS = {"saturday": {OPAQUE: PUBLIC}, "sunday": {DEMO: OPAQUE}}
WORK_SET = {"reps": 7, "resistance": "bodyweight"}


class CustomWorkoutScopeTests(AgentContractCase):
    def setUp(self):
        super().setUp()
        self.owner_headers = self.owner()

    def register(self, *exercise_ids):
        return self.app.routines.write({**self.app.routines.read(), "customExercises": [
            {"id": exercise_id, "name": "Private fixture exercise", "equipmentGroup": "bodyweight",
             "difficulty": "beginner"} for exercise_id in exercise_ids
        ]})

    def seed(self):
        self.register(CUSTOM, SHADOW)
        return self.request("/api/log", "PUT", payload={"revision": 0, "records": {DAY: {
            "exerciseSwaps": {**PUBLIC_SWAPS, **CUSTOM_SWAPS, **OPAQUE_SWAPS},
            "workouts": {"wednesday": {exercise_id: [WORK_SET] for exercise_id in (CUSTOM, SHADOW, OPAQUE, PUBLIC)}},
        }}}, headers=self.owner_headers)[0]

    @staticmethod
    def location(exercise_id):
        return {"date": DAY, "weekday": "wednesday", "exerciseId": exercise_id}

    def lookup(self, exercise_id, token, *, opt_in=None, status=200):
        params = self.location(exercise_id)
        if opt_in is not None:
            params["includeCustom"] = opt_in
        return self.request(f"{LOOKUP}?{urlencode(params)}", status=status, token=token)[0]

    def post(self, path, token, payload, key, *, status=200):
        return self.request(path, "POST", status, token, key, payload)

    def assert_saved_journal(self, expected):
        self.assertEqual(self.request("/api/log", headers=self.owner_headers)[0], expected)

    def test_adjustment_pairs_require_both_visible_endpoints(self):
        _, reader = self.issue("adjustments-workouts", ("workouts:read",))
        _, planner = self.issue("adjustments-planner", ("workouts:read", "routines:read"))
        baseline = self.seed()
        target = f"{ADJUSTMENTS}?date={DAY}"
        visible = {"date": DAY, "revision": baseline["revision"], "exerciseSwaps": PUBLIC_SWAPS}
        self.assertEqual(self.request(target, token=reader)[0], visible)
        self.assertEqual(self.request(target, token=planner)[0], visible)
        self.assertEqual(self.request(f"{target}&includeCustom=false", token=planner)[0], visible)
        self.request(f"{target}&includeCustom=true", token=reader, status=403)
        for value in ("TRUE", "1", "", "none"):
            self.request(f"{target}&includeCustom={value}", token=planner, status=400)
        self.assertEqual(self.request(f"{target}&includeCustom=true", token=planner)[0],
                         {**visible, "exerciseSwaps": {**PUBLIC_SWAPS, **CUSTOM_SWAPS}})
        self.assert_saved_journal(baseline)

    def test_known_current_custom_and_shadowed_sets_are_masked_without_opt_in(self):
        _, reader = self.issue("lookup-workouts", ("workouts:read",))
        _, planner = self.issue("lookup-planner", ("workouts:read", "routines:read"))
        baseline = self.seed()
        for exercise_id in (CUSTOM, SHADOW):
            with self.subTest(exercise_id=exercise_id):
                location = self.location(exercise_id)
                masked = self.lookup(exercise_id, reader)
                self.assertEqual(masked, {**location, "sets": [], "snapshot": masked["snapshot"]})
                self.assertRegex(masked["snapshot"], r"^[0-9a-f]{64}$")
                self.assertEqual(self.lookup(exercise_id, planner, opt_in="false"), masked)
                self.lookup(exercise_id, reader, opt_in="true", status=403)
                self.lookup(exercise_id, planner, opt_in="yes", status=400)
                permitted = self.lookup(exercise_id, planner, opt_in="true")
                self.assertEqual(permitted["sets"], [{**location, **WORK_SET, "setNumber": 1}])
                self.assertNotEqual(masked["snapshot"], permitted["snapshot"])
        for exercise_id in (PUBLIC, OPAQUE):
            self.assertEqual(self.lookup(exercise_id, reader)["sets"],
                             [{**self.location(exercise_id), **WORK_SET, "setNumber": 1}])
        self.assert_saved_journal(baseline)

    def test_exact_custom_correction_requires_opt_in_and_scopes_even_on_replay(self):
        token_id, planner = self.issue("correction-planner", PLANNER)
        _, other_planner = self.issue("correction-other-planner", PLANNER)
        _, writer = self.issue("correction-workouts", READ_WRITE)
        baseline = self.seed()
        replacement = {**WORK_SET, "reps": 8}
        permitted = self.lookup(CUSTOM, planner, opt_in="true")
        payload = {**self.location(CUSTOM), "setNumber": 1, "replacement": replacement,
                   "snapshot": permitted["snapshot"]}
        key = str(uuid4())
        self.post(CORRECTIONS, writer, payload, key, status=404)
        self.post(CORRECTIONS, planner, payload, key, status=404)
        self.post(CORRECTIONS, planner, {**payload, "includeCustom": False}, key, status=404)
        self.post(CORRECTIONS, writer, {**payload, "includeCustom": True}, key, status=403)
        for invalid in (None, 1, "true"):
            self.post(CORRECTIONS, planner, {**payload, "includeCustom": invalid}, key, status=400)
        self.assert_saved_journal(baseline)

        confirmed = {**payload, "includeCustom": True}
        receipt, headers = self.post(CORRECTIONS, planner, confirmed, key)
        self.assertNotIn("Idempotency-Replayed", headers)
        self.assertEqual(receipt, {**self.location(CUSTOM), "setNumber": 1, **replacement})
        replay, headers = self.post(CORRECTIONS, planner, confirmed, key)
        self.assertEqual((replay, headers["Idempotency-Replayed"]), (receipt, "true"))
        self.post(CORRECTIONS, planner, payload, key, status=404)
        self.post(CORRECTIONS, writer, confirmed, key, status=403)
        self.post(CORRECTIONS, other_planner, confirmed, key, status=409)
        with closing(self.app.store.connect()) as connection:
            self.assertEqual(connection.execute("SELECT request_key, token_id FROM agent_write_receipts").fetchall(),
                             [(key, token_id)])
        self.assertEqual(self.lookup(CUSTOM, writer)["sets"], [])
        self.assertEqual(self.lookup(CUSTOM, planner, opt_in="true")["sets"], [receipt])
        baseline["records"][DAY]["workouts"]["wednesday"][CUSTOM] = [replacement]
        self.assert_saved_journal({**baseline, "revision": baseline["revision"] + 1})

        # A supplied opaque ID remains usable for a saved historical set.
        archived = self.lookup(OPAQUE, writer)
        receipt, _ = self.post(CORRECTIONS, writer, {**payload, **self.location(OPAQUE),
                                                     "snapshot": archived["snapshot"]}, str(uuid4()))
        self.assertEqual(receipt, {**self.location(OPAQUE), "setNumber": 1, **replacement})

        # Removing the registration cannot turn a protected historical receipt into an ordinary replay.
        self.register(SHADOW)
        self.post(CORRECTIONS, planner, payload, key, status=409)
        self.post(CORRECTIONS, other_planner, confirmed, key, status=409)
        self.assertEqual(self.post(CORRECTIONS, planner, confirmed, key)[0],
                         {**self.location(CUSTOM), "setNumber": 1, **replacement})

    def test_single_append_respects_current_custom_and_shadowed_ids(self):
        _, writer = self.issue("append-workouts", ("workouts:write",))
        _, planner = self.issue("append-planner", ("workouts:write", "routines:read"))
        _, second_planner = self.issue("append-second-planner", ("workouts:write", "routines:read"))
        baseline = self.seed()
        for exercise_id in (CUSTOM, SHADOW):
            with self.subTest(exercise_id=exercise_id):
                args = {"date": DAY, "exerciseId": exercise_id, **WORK_SET}
                self.log_set(writer, str(uuid4()), status=404, payload=args)
        self.assert_saved_journal(baseline)
        for exercise_id in (CUSTOM, SHADOW):
            with self.subTest(exercise_id=exercise_id):
                args = {"date": DAY, "exerciseId": exercise_id, **WORK_SET}
                key = str(uuid4())
                receipt, _ = self.log_set(planner, key, payload=args)
                self.assertEqual(receipt, {**self.location(exercise_id), **WORK_SET, "setNumber": 2})
                self.log_set(writer, key, payload=args, status=404)
                self.log_set(second_planner, key, payload=args, status=409)
                replay, headers = self.log_set(planner, key, payload=args)
                self.assertEqual((replay, headers["Idempotency-Replayed"]), (receipt, "true"))

    def test_old_public_receipts_cannot_be_replayed_when_the_id_becomes_private(self):
        _, reader_writer = self.issue("public-replay", READ_WRITE)
        location = self.location(SHADOW)
        appended = {"date": DAY, "exerciseId": SHADOW, **WORK_SET}
        append_key = str(uuid4())
        self.log_set(reader_writer, append_key, payload=appended)
        first = self.lookup(SHADOW, reader_writer)
        batched = {**location, "snapshot": first["snapshot"], "sets": [WORK_SET]}
        batch_key = str(uuid4())
        self.post(BATCHES, reader_writer, batched, batch_key, status=201)
        second = self.lookup(SHADOW, reader_writer)
        corrected = {**location, "snapshot": second["snapshot"], "setNumber": 2,
                     "replacement": {**WORK_SET, "reps": 9}}
        correction_key = str(uuid4())
        self.post(CORRECTIONS, reader_writer, corrected, correction_key)
        baseline = self.app.store.read()

        self.register(SHADOW)
        self.log_set(reader_writer, append_key, status=404, payload=appended)
        self.post(BATCHES, reader_writer, batched, batch_key, status=404)
        self.post(CORRECTIONS, reader_writer, corrected, correction_key, status=404)
        self.assert_saved_journal(baseline)

    def test_legacy_alias_checks_the_effective_custom_destination_before_replay(self):
        _, writer = self.issue("alias-workouts", ("workouts:write",))
        _, another_writer = self.issue("alias-secondary", ("workouts:write",))
        _, planner = self.issue("alias-planner", ("workouts:write", "routines:read"))
        payload = {"date": DAY, "exerciseId": LEGACY_ALIAS, **WORK_SET}
        key = str(uuid4())
        first, _ = self.log_set(writer, key, payload=payload)
        self.assertEqual(first, {**self.location(LEGACY_CANONICAL), **WORK_SET, "setNumber": 1})
        same, headers = self.log_set(another_writer, key, payload=payload)
        self.assertEqual((same, headers["Idempotency-Replayed"]), (first, "true"))
        self.register(LEGACY_CANONICAL)
        before = self.app.store.read()
        self.log_set(writer, key, status=404, payload=payload)
        self.log_set(writer, str(uuid4()), status=404, payload=payload)
        self.assert_saved_journal(before)
        result, _ = self.log_set(planner, str(uuid4()), payload=payload)
        self.assertEqual(result, {**self.location(LEGACY_CANONICAL), **WORK_SET, "setNumber": 2})
