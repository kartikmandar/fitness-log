"""Exercise scoped corrections against the shared browser and offline journal."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from urllib.parse import urlencode
from uuid import uuid4

from test_agent_api import AgentContractCase, DAY
from agent_api import canonical_json
from portable import PortableApp


LOOKUP = "/api/v1/workout-sets/by-exercise"
CORRECTIONS = "/api/v1/workout-sets/corrections"
LOCATION = {"date": DAY, "weekday": "saturday", "exerciseId": "retired-practice-lift"}
FIRST = {"resistance": "band-2", "reps": 6}
SECOND = {"resistance": "bodyweight", "reps": 9}
CORRECTED = {"resistance": "external-load", "reps": 7, "load": 12.5, "unit": "kg", "rpe": 8.5}


class WorkoutCorrectionTests(AgentContractCase):
    def lookup(self, token, location=LOCATION, *, status=200):
        return self.request(f"{LOOKUP}?{urlencode(location)}", status=status, token=token)[0]

    def correct(self, token, payload, *, key=None, status=200):
        return self.request(CORRECTIONS, "POST", status, token, key or str(uuid4()), payload)

    def seed(self, owner, sets, location=LOCATION):
        log, _ = self.request("/api/log", headers=owner)
        exercise = location["exerciseId"]
        return self.request("/api/log", "PUT", payload={
            **log, "restoreRotationHistory": True,
            "records": {location["date"]: {
                "workouts": {"monday": {exercise: [SECOND]}, location["weekday"]: {exercise: sets}},
                "steps": 5310, "sleepMinutes": 420, "kneeNext": 3, "notes": "Private owner journal note.",
                "rotationCompletion": {"rotationId": "old-rotation", "ordinal": 0, "routineId": "old-routine"},
            }},
        }, headers=owner)[0]

    def test_scoped_exact_legacy_slot_and_atomic_private_field_preservation(self):
        writer_id, writer = self.issue("writer", ("workouts:write",))
        _, reader = self.issue("reader", ("workouts:read",))
        owner = self.owner()
        private_setup = "Private owner band geometry."
        legacy = self.seed(owner, [{**FIRST, "setup": private_setup}, SECOND])
        workout = self.lookup(reader)
        self.assertRegex(workout["snapshot"], r"^[0-9a-f]{64}$")
        self.assertEqual(workout, {**LOCATION, "snapshot": workout["snapshot"], "sets": [
            {**LOCATION, "setNumber": 1, **FIRST}, {**LOCATION, "setNumber": 2, **SECOND},
        ]})
        self.lookup(writer, status=403)
        self.request(f"{LOOKUP}?{urlencode(LOCATION)}&limit=1", status=400, token=reader)
        correction = {**LOCATION, "snapshot": workout["snapshot"], "setNumber": 1, "replacement": CORRECTED}
        self.correct(reader, correction, status=403)
        self.correct(writer, {**correction, "weekday": "monday"}, status=409)
        self.correct(writer, {**correction, "setNumber": 3}, status=404)
        self.correct(writer, {**correction, "setNumber": True}, status=400)
        self.correct(writer, {**correction, "replacement": {**CORRECTED, "setup": "Forged private note."}}, status=400)
        self.assertEqual(self.request("/api/log", headers=owner)[0], legacy)

        # A fresh application process must honor a previously issued snapshot and credential.
        self.app = PortableApp({"FITNESSLOG_DB": str(self.database),
                               "FITNESSLOG_PASSWORD_FILE": str(self.directory / "owner-password")})
        self.assertEqual(self.lookup(reader), workout)
        key = str(uuid4())
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(lambda _: self.correct(writer, correction, key=key), range(4)))
        expected_receipt = {**LOCATION, "setNumber": 1, **CORRECTED}
        self.assertTrue(all(result == expected_receipt for result, _ in replies))
        self.assertEqual(sum("Idempotency-Replayed" not in headers for _, headers in replies), 1)
        self.correct(writer, {**correction, "replacement": {**CORRECTED, "reps": 8}}, key=key, status=409)
        self.correct(writer, correction, status=409)
        with closing(self.app.store.connect()) as connection:
            audit = connection.execute("SELECT operation, request_key, token_id FROM agent_write_receipts").fetchall()
        self.assertEqual(audit, [("replace_workout_set", key, writer_id)])

        expected = legacy["records"]
        expected[DAY]["workouts"][LOCATION["weekday"]][LOCATION["exerciseId"]][0] = {
            **CORRECTED, "setup": private_setup,
        }
        self.assertEqual(self.request("/api/log", headers=owner)[0], {"revision": legacy["revision"] + 1, "records": expected})
        current = self.lookup(reader)
        self.assertNotEqual(current["snapshot"], workout["snapshot"])
        self.assertEqual(current["sets"], [expected_receipt, workout["sets"][1]])
        self.assertTrue(self.app.agents.tokens.revoke(writer_id))
        self.correct(writer, correction, key=key, status=401)

    def test_side_corrections_replace_the_label_and_bind_the_snapshot(self):
        _, token = self.issue("side-reader-writer", ("workouts:read", "workouts:write"))
        owner = self.owner()
        left = {**FIRST, "side": "left"}
        setup = {"setup": "Private owner band geometry."}
        initial = self.seed(owner, [{**left, **setup}, SECOND])
        previous = self.lookup(token)
        self.assertEqual(previous["sets"][0], {**LOCATION, "setNumber": 1, **left})
        self.assertNotIn("side", previous["sets"][1])
        right = {**FIRST, "side": "right"}
        request = {**LOCATION, "setNumber": 1, "snapshot": previous["snapshot"], "replacement": right}
        key = str(uuid4())
        self.correct(token, {**request, "replacement": {**FIRST, "side": "both"}}, key=key, status=400)
        self.assertEqual(self.request("/api/log", headers=owner)[0], initial)
        receipt, _ = self.correct(token, request, key=key)
        replay, headers = self.correct(token, request, key=key)
        self.assertEqual(receipt, {**LOCATION, "setNumber": 1, **right})
        self.assertEqual(replay, receipt)
        self.assertEqual(headers["Idempotency-Replayed"], "true")
        self.correct(token, {**request, "replacement": left}, key=key, status=409)
        self.correct(token, {**request, "replacement": FIRST}, status=409)
        current = self.lookup(token)
        self.assertNotEqual(current["snapshot"], previous["snapshot"])
        self.assertEqual(current["sets"][0], receipt)
        clear_key = str(uuid4())
        clear_request = {**request, "snapshot": current["snapshot"], "replacement": {**FIRST, "side": None}}
        cleared, _ = self.correct(token, clear_request, key=clear_key)
        self.assertNotIn("side", cleared)
        replay, headers = self.correct(token, clear_request, key=clear_key)
        self.assertEqual(replay, cleared)
        self.assertEqual(headers["Idempotency-Replayed"], "true")
        self.correct(token, {**clear_request, "replacement": FIRST}, key=clear_key, status=409)
        self.assertEqual(self.lookup(token)["sets"][0], cleared)
        entry = self.request("/api/log", headers=owner)[0]["records"][DAY]
        self.assertEqual(entry["workouts"][LOCATION["weekday"]][LOCATION["exerciseId"]], [{**FIRST, **setup}, SECOND])

    def test_correction_omitting_side_preserves_label_and_existing_fingerprint(self):
        _, token = self.issue("legacy-side-correction", ("workouts:read", "workouts:write"))
        owner = self.owner()
        self.seed(owner, [{**FIRST, "side": "left"}, SECOND])
        snapshot = self.lookup(token)["snapshot"]
        replacement = {**FIRST, "reps": 8}
        request = {**LOCATION, "setNumber": 1, "snapshot": snapshot, "replacement": replacement}
        key = str(uuid4())
        receipt, _ = self.correct(token, request, key=key)
        self.assertEqual(receipt, {**LOCATION, "setNumber": 1, **replacement, "side": "left"})
        replay, headers = self.correct(token, request, key=key)
        self.assertEqual(replay, receipt)
        self.assertEqual(headers["Idempotency-Replayed"], "true")
        self.correct(token, {**request, "replacement": {**replacement, "side": None}}, key=key, status=409)
        with closing(self.app.store.connect()) as connection:
            stored, = connection.execute("SELECT fingerprint FROM agent_write_receipts WHERE request_key = ?", (key,)).fetchone()
        historical = sha256(canonical_json((LOCATION, 1, snapshot, replacement)).encode()).digest()
        self.assertEqual(stored, historical)
        self.assertEqual(self.lookup(token)["sets"][0], receipt)
        entry = self.request("/api/log", headers=owner)[0]["records"][DAY]
        self.assertEqual(entry["workouts"][LOCATION["weekday"]][LOCATION["exerciseId"]], [
            {**replacement, "side": "left"}, SECOND,
        ])

    def test_scoped_correction_preserves_the_planned_row_and_compact_record_number(self):
        _, token = self.issue("positioned-correction", ("workouts:read", "workouts:write"))
        owner = {**self.owner(), "HTTP_X_FITNESS_LOG_PLANNED_SET_NUMBERS": "1"}
        self.seed(owner, [{**FIRST, "plannedSetNumber": 2}, {**SECOND, "plannedSetNumber": 4}])
        previous = self.lookup(token)
        self.assertEqual(previous["sets"], [
            {**LOCATION, "setNumber": 1, **FIRST, "plannedSetNumber": 2},
            {**LOCATION, "setNumber": 2, **SECOND, "plannedSetNumber": 4},
        ])
        correction = {**LOCATION, "setNumber": 1, "snapshot": previous["snapshot"], "replacement": CORRECTED}
        self.correct(token, {**correction, "replacement": {**CORRECTED, "plannedSetNumber": 3}}, status=400)
        key = str(uuid4())
        result, _ = self.correct(token, correction, key=key)
        replay, headers = self.correct(token, correction, key=key)
        self.assertEqual(result, {**LOCATION, "setNumber": 1, **CORRECTED, "plannedSetNumber": 2})
        self.assertEqual((replay, headers["Idempotency-Replayed"]), (result, "true"))
        self.assertEqual(self.lookup(token)["sets"], [result, previous["sets"][1]])
        entry = self.request("/api/log", headers=owner)[0]["records"][DAY]
        self.assertEqual(entry["workouts"][LOCATION["weekday"]][LOCATION["exerciseId"]], [
            {**CORRECTED, "plannedSetNumber": 2}, {**SECOND, "plannedSetNumber": 4},
        ])

    def test_correcting_reps_preserves_omitted_band_and_bodyweight_loads(self):
        _, token = self.issue("measured-load-correction", ("workouts:read", "workouts:write"))
        owner = self.owner()
        band = {**FIRST, "load": 0, "unit": "lb", "setup": "Private owner band geometry."}
        bodyweight = {**SECOND, "load": 4.375, "unit": "kg"}
        journal = self.seed(owner, [band, bodyweight])
        band_replacement = {**FIRST, "reps": 10}
        band_request = {**LOCATION, "setNumber": 1, "snapshot": self.lookup(token)["snapshot"],
                        "replacement": band_replacement}
        band_key = str(uuid4())
        band_receipt, _ = self.correct(token, band_request, key=band_key)
        self.assertEqual(band_receipt, {**LOCATION, "setNumber": 1, **band_replacement, "load": 0, "unit": "lb"})

        bodyweight_replacement = {**SECOND, "reps": 12}
        bodyweight_request = {**LOCATION, "setNumber": 2, "snapshot": self.lookup(token)["snapshot"],
                              "replacement": bodyweight_replacement}
        bodyweight_receipt, _ = self.correct(token, bodyweight_request)
        self.assertEqual(bodyweight_receipt, {**LOCATION, "setNumber": 2, **bodyweight_replacement,
                                              "load": 4.375, "unit": "kg"})
        replay, headers = self.correct(token, band_request, key=band_key)
        self.assertEqual((replay, headers["Idempotency-Replayed"]), (band_receipt, "true"))
        self.assertEqual(self.lookup(token)["sets"], [band_receipt, bodyweight_receipt])
        stored = self.request("/api/log", headers=owner)[0]
        journal["records"][DAY]["workouts"][LOCATION["weekday"]][LOCATION["exerciseId"]] = [
            {**band, "reps": 10}, {**bodyweight, "reps": 12},
        ]
        self.assertEqual(stored, {**journal, "revision": journal["revision"] + 2})

    def test_correcting_auxiliary_load_accepts_a_pair_and_can_drop_or_clear_it(self):
        _, token = self.issue("explicit-auxiliary-correction", ("workouts:read", "workouts:write"))
        owner = self.owner()
        original_band = {**FIRST, "load": 9.25, "unit": "lb"}
        original_bodyweight = {**SECOND, "load": 8.5, "unit": "kg"}
        self.seed(owner, [original_band, original_bodyweight])

        band_request = {**LOCATION, "setNumber": 1, "snapshot": self.lookup(token)["snapshot"],
                        "replacement": {**original_band, "reps": 8}}
        copied, _ = self.correct(token, band_request)
        self.assertEqual(copied, {**LOCATION, "setNumber": 1, **band_request["replacement"]})

        changed = {**FIRST, "resistance": "band-3"}
        changed_request = {**band_request, "snapshot": self.lookup(token)["snapshot"], "replacement": changed}
        dropped, _ = self.correct(token, changed_request)
        self.assertEqual(dropped, {**LOCATION, "setNumber": 1, **changed})

        clear_request = {**LOCATION, "setNumber": 2, "snapshot": self.lookup(token)["snapshot"],
                         "replacement": {**SECOND, "load": None, "unit": None}}
        clear_key = str(uuid4())
        cleared, _ = self.correct(token, clear_request, key=clear_key)
        self.assertEqual(cleared, {**LOCATION, "setNumber": 2, **SECOND})
        self.correct(token, {**clear_request, "replacement": SECOND}, key=clear_key, status=409)
        clear_replay, headers = self.correct(token, clear_request, key=clear_key)
        self.assertEqual((clear_replay, headers["Idempotency-Replayed"]), (cleared, "true"))
        self.assertEqual(self.lookup(token)["sets"], [dropped, cleared])

    def test_single_and_batch_logging_preserve_bodyweight_and_band_loads_through_replay_and_correction(self):
        _, token = self.issue("measured-load-logging", ("workouts:read", "workouts:write"))
        single_location = {"date": DAY, "weekday": "wednesday", "exerciseId": "floor-push-up"}
        single_input = {"date": DAY, "exerciseId": single_location["exerciseId"],
                        **SECOND, "load": 4.375, "unit": "kg"}
        single_key = str(uuid4())
        single, _ = self.log_set(token, single_key, payload=single_input)
        self.assertEqual(single, {**single_input, "weekday": "wednesday", "setNumber": 1})

        batch_location = {**single_location, "exerciseId": "single-arm-band-row"}
        snapshot = self.lookup(token, batch_location)["snapshot"]
        band = {**FIRST, "load": 0, "unit": "lb"}
        batch = {**batch_location, "snapshot": snapshot, "sets": [band, FIRST]}
        batch_path = "/api/v1/workout-sets/batches"
        batch_key = str(uuid4())
        saved, _ = self.request(batch_path, "POST", 201, token, batch_key, batch)
        self.assertEqual(saved, {**batch_location, "sets": [
            {**batch_location, "setNumber": 1, **band}, {**batch_location, "setNumber": 2, **FIRST},
        ]})

        for location, replacement, prior in ((single_location, SECOND, single), (batch_location, FIRST, saved["sets"][0])):
            corrected, _ = self.correct(token, {**location, "setNumber": 1,
                "snapshot": self.lookup(token, location)["snapshot"], "replacement": {**replacement, "reps": 11}})
            self.assertEqual(corrected, {**prior, "reps": 11})

        single_replay, headers = self.log_set(token, single_key, payload=single_input)
        self.assertEqual((single_replay, headers["Idempotency-Replayed"]), (single, "true"))
        batch_replay, headers = self.request(batch_path, "POST", 201, token, batch_key, batch)
        self.assertEqual((batch_replay, headers["Idempotency-Replayed"]), (saved, "true"))
        self.log_set(token, single_key, status=409, payload={**single_input, "load": 5})
        self.request(batch_path, "POST", 409, token, batch_key, {**batch, "sets": [{**band, "unit": "kg"}, FIRST]})

        owner = self.owner()
        workouts = self.request("/api/log", headers=owner)[0]["records"][DAY]["workouts"]["wednesday"]
        self.assertEqual(workouts, {"floor-push-up": [{**SECOND, "reps": 11, "load": 4.375, "unit": "kg"}],
                                    "single-arm-band-row": [{**band, "reps": 11}, FIRST]})
        week = self.request(f"/api/v1/progress/weekly?from={DAY}&weeks=1", token=token)[0]["items"][0]
        self.assertEqual((week["sets"], week["reps"], week["resistanceVolumeKg"]), (3, 28, 0))
        progress = self.request(f"/api/v1/progress/exercise?exerciseId=single-arm-band-row&through={DAY}&weeks=1",
                                token=token)[0]["items"]
        self.assertCountEqual([(group["resistance"], group.get("load"), group.get("unit")) for group in progress],
                              [("band-2", 0, "lb"), ("band-2", None, None)])

    def test_invalid_load_pairs_are_rejected_without_writing(self):
        _, token = self.issue("auxiliary-correction-validation", ("workouts:read", "workouts:write"))
        owner = self.owner()
        baseline = self.seed(owner, [{**FIRST, "load": 2.5, "unit": "lb"}])
        request = {**LOCATION, "setNumber": 1, "snapshot": self.lookup(token)["snapshot"]}
        malformed = ({"load": 3}, {"unit": "kg"}, {"load": None}, {"unit": None}, {"load": None, "unit": "kg"},
                     {"load": 3, "unit": None}, {"load": True, "unit": "kg"}, {"load": 2, "unit": "oz"},
                     {"load": -1, "unit": "kg"}, {"load": 2501, "unit": "kg"}, {"load": "2", "unit": "kg"},
                     {"load": float("inf"), "unit": "kg"}, {"load": float("nan"), "unit": "kg"})
        key = str(uuid4())
        for fields in malformed:
            with self.subTest(fields=fields):
                self.correct(token, {**request, "replacement": {**FIRST, **fields}}, key=key, status=400)
        for fields in ({}, {"load": None, "unit": None}, {"load": 3}, {"unit": "kg"}):
            with self.subTest(external_fields=fields):
                self.correct(token, {**request, "replacement": {**FIRST, "resistance": "external-load", **fields}},
                             key=key, status=400)

        location = {"date": DAY, "weekday": "wednesday", "exerciseId": "floor-push-up"}
        snapshot = self.lookup(token, location)["snapshot"]
        for detail in (FIRST, SECOND):
            for fields in (*malformed, {"load": None, "unit": None}):
                with self.subTest(append_resistance=detail["resistance"], fields=fields):
                    auxiliary = {**detail, **fields}
                    self.log_set(token, str(uuid4()), status=400, payload={"date": DAY, "exerciseId": location["exerciseId"],
                                                                         **auxiliary})
                    self.request("/api/v1/workout-sets/batches", "POST", 400, token, str(uuid4()),
                                 {**location, "snapshot": snapshot, "sets": [auxiliary]})
        self.assertEqual(self.request("/api/log", headers=owner)[0], baseline)
        with closing(self.app.store.connect()) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM agent_write_receipts").fetchone()[0], 0)
        receipt, _ = self.correct(token, {**request, "replacement": CORRECTED}, key=key)
        self.assertEqual(receipt, {**LOCATION, "setNumber": 1, **CORRECTED})

    def test_offline_swap_of_publicly_identical_sets_invalidates_ordinal_and_first_write_wins(self):
        _, agent = self.issue("reader-writer", ("workouts:read", "workouts:write"))
        owner = self.owner()
        location = {**LOCATION, "date": self.app.offline_workouts.today().isoformat()}
        day, slot, exercise = (location[key] for key in ("date", "weekday", "exerciseId"))
        public = [{**FIRST, "setup": "First owner's setup."}, {**FIRST, "setup": "Second owner's setup."}]
        seeded = self.seed(owner, public, location)
        stale = self.lookup(agent, location)
        offline, _ = self.request("/api/offline-workouts", headers=owner)
        baseline = seeded["records"][day]["workouts"]
        self.request("/api/offline-workouts", "PUT", headers=owner, payload={
            "installation": offline["installation"], "timezone": offline["timezone"], "date": day,
            "baseline": baseline, "workouts": {**baseline, slot: {exercise: list(reversed(public))}},
        })
        lookup = self.lookup(agent, location)
        self.assertEqual(stale["sets"], lookup["sets"])
        self.assertNotEqual(stale["snapshot"], lookup["snapshot"])
        correction = {**location, "snapshot": stale["snapshot"], "setNumber": 1, "replacement": CORRECTED}
        self.correct(agent, correction, status=409)

        fresh = {**correction, "snapshot": lookup["snapshot"]}
        self.correct(agent, fresh)
        self.correct(agent, {**fresh, "replacement": {**CORRECTED, "reps": 8}}, status=409)
        final = self.request("/api/log", headers=owner)[0]["records"][day]["workouts"][slot][exercise]
        self.assertEqual(final, [{**CORRECTED, "setup": public[1]["setup"]}, public[0]])
