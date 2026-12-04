"""Exercise scoped agent supplemental checklists through the portable HTTP routes."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from test_agent_api import AgentContractCase, ORIGIN


READ = "/api/v1/supplemental-workout"
UPDATE = f"{READ}/updates"
OWNER_WORKOUT = "/api/supplemental-workout"
OWNER_SCHEDULE = "/api/supplemental-schedule"
READ_WRITE = ("supplemental:read", "supplemental:write")
TODAY = "2026-03-19"
FUTURE = "2026-03-23"
BRIDGE = "glute-bridge"
CUSTOM = "private-core-hold"
SET_TARGETS = [{"setNumber": 2, "reps": 10, "targetResistance": {"resistance": "band-2"}}]
SUPPLEMENT = {"id": "core", "name": "Evening core", "exercises": [
    {"exerciseId": BRIDGE, "sets": 2, "reps": 8, "setTargets": SET_TARGETS,
     "progression": {"minReps": 8, "maxReps": 12, "loadStep": 2.5, "loadUnit": "kg"}},
    {"exerciseId": CUSTOM, "sets": 1, "reps": 1, "durationSeconds": 45, "restSeconds": 0,
     "targetResistance": {"resistance": "external-load", "load": 0, "unit": "lb"}},
]}
PRIMARY = {"id": "main", "name": "Main session", "exercises": [
    {"exerciseId": "floor-push-up", "sets": 2, "reps": 8},
]}
ROTATION = {"id": "fixture-rotation", "startDate": "2026-03-16", "routineIds": ["main", "main"]}


class SupplementalAgentTests(AgentContractCase):
    def setUp(self):
        super().setUp()
        self.app.supplementals.today = lambda: date.fromisoformat(TODAY)
        self.owner_headers = self.owner()
        self.plan = self.app.routines.write({
            "revision": 0, "routines": [SUPPLEMENT, PRIMARY], "schedule": {"thursday": "main"},
            "customExercises": [{"id": CUSTOM, "name": "Private core fixture", "equipmentGroup": "bodyweight",
                                 "difficulty": "beginner"}],
            "rotation": ROTATION,
        })

    def schedule(self, revision=0, routine="core", weekdays=("thursday", "monday")):
        return self.request(OWNER_SCHEDULE, "PUT", payload={"revision": revision, "routineId": routine,
                                                          "weekdays": list(weekdays)}, headers=self.owner_headers)[0]

    def read(self, token, day=TODAY):
        return self.request(READ if day is None else f"{READ}?date={day}", token=token)[0]

    def post(self, token, payload, *, key=None, status=200):
        return self.request(UPDATE, "POST", status, token, key or str(uuid4()), payload)

    @staticmethod
    def completion(view, *exercises):
        return {"date": view["date"], "snapshot": view["snapshot"], "completed": list(exercises)}

    def owner_workout(self):
        return self.request(f"{OWNER_WORKOUT}?date={TODAY}", headers=self.owner_headers)[0]

    def owner_completion(self, view, *exercises):
        payload = {field: view[field] for field in ("date", "revision", "planRevision", "scheduleRevision")}
        return self.request(OWNER_WORKOUT, "PUT", payload={**payload, "completed": list(exercises)},
                            headers=self.owner_headers)

    def test_scoped_projection_default_and_future_date(self):
        _, reader = self.issue("supplemental-reader", ("supplemental:read",))
        _, write_only = self.issue("supplemental-write-only", ("supplemental:write",))
        _, unrelated = self.issue("existing-routine-and-workout", ("routines:read", "workouts:read", "workouts:write"))
        self.assertEqual(self.read(reader, None), {"date": TODAY, "routine": None, "completed": [],
                                                  "saved": False, "snapshot": None})
        self.schedule()
        for token in (unrelated, write_only):
            self.request(READ, status=403, token=token)
        self.request(READ, status=401, headers={"HTTP_COOKIE": self.owner_headers["HTTP_COOKIE"]})
        self.request(READ, status=403, token=reader, headers={"HTTP_ORIGIN": ORIGIN})
        self.request(READ, status=403, token=reader, headers={"HTTP_SEC_FETCH_SITE": "same-origin"})
        self.request(OWNER_SCHEDULE, status=401, token=reader)
        self.request("/api/log", status=401, token=reader)
        self.request("/api/v1/workout-day", status=403, token=reader)

        view = self.read(reader)
        self.assertEqual(view, self.read(reader, None))
        self.assertEqual(set(view), {"date", "routine", "completed", "saved", "snapshot"})
        self.assertRegex(view["snapshot"], r"^[0-9a-f]{64}$")
        self.assertEqual(view["routine"], {"id": "core", "name": "Evening core", "exercises": [
            {"exerciseId": BRIDGE, "name": "Glute bridge", "sets": 2, "reps": 8, "setTargets": SET_TARGETS,
             "progression": {"minReps": 8, "maxReps": 12}},
            {"exerciseId": CUSTOM, "name": "Private core fixture", "sets": 1, "reps": 1,
             "durationSeconds": 45, "restSeconds": 0,
             "targetResistance": {"resistance": "external-load", "load": 0, "unit": "lb"}},
        ]})
        self.post(reader, self.completion(view, BRIDGE), status=403)
        self.post(write_only, self.completion(view, BRIDGE), status=403)
        future = self.read(reader, FUTURE)
        self.assertEqual(future, {**view, "date": FUTURE, "snapshot": None})
        self.assertEqual(self.read(reader, "2026-03-16")["routine"], None)
        for query in ("date=2026-02-29", f"date={TODAY}&date={TODAY}", f"date={TODAY}&includePrivate=true"):
            self.request(f"{READ}?{query}", status=400, token=reader)
        head, headers = self.request(READ, "HEAD", token=reader)
        self.assertIsNone(head)
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_stale_prescription_and_invalid_fields_do_not_write(self):
        _, writer = self.issue("stale-writer", READ_WRITE)
        schedule = self.schedule()
        initial = self.read(writer)
        self.plan = self.app.routines.write({**self.plan, "routines": [{**SUPPLEMENT, "name": "New title"}, PRIMARY]})
        self.post(writer, self.completion(initial, BRIDGE), status=409)
        after_plan = self.read(writer)
        self.assertEqual(after_plan["routine"]["name"], "New title")
        self.schedule(schedule["revision"], weekdays=("thursday", "monday", "saturday"))
        self.post(writer, self.completion(after_plan, BRIDGE), status=409)

        valid = self.completion(self.read(writer), BRIDGE)
        for change in ({"snapshot": "A" * 64}, {"date": FUTURE}, {"completed": [BRIDGE, BRIDGE]},
                       {"completed": ["floor-push-up"]}, {"completed": [None]}, {"notes": "bad fixture"},
                       {"scheduleRevision": 2}):
            with self.subTest(change=change):
                self.post(writer, {**valid, **change}, status=400)
        self.request(UPDATE, "POST", 400, writer, payload=valid)
        self.request(UPDATE, "POST", 400, writer, "invalid", valid)
        self.post(writer, {**valid, "date": "2026-03-16"}, status=409)
        self.assertFalse(self.owner_workout()["saved"])
        with closing(self.app.store.connect()) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM agent_write_receipts").fetchone()[0], 0)

    def test_retry_after_owner_edit_replays_receipt_and_keeps_frozen_routine(self):
        writer_id, writer = self.issue("first-writer", READ_WRITE)
        _, second = self.issue("second-writer", READ_WRITE)
        _, planner = self.issue("main-reader", ("routines:read", "workouts:read"))
        schedule = self.schedule()
        records = {TODAY: {"workouts": {"thursday": {"floor-push-up": [{"reps": 9, "resistance": "bodyweight"}]}},
                           "rotationCompletion": {"rotationId": ROTATION["id"], "ordinal": 0, "routineId": "main"},
                           "notes": "Private journal fixture", "steps": 4100}}
        journal = self.request("/api/log", "PUT", payload={"revision": 0, "records": records,
                                                         "restoreRotationHistory": True}, headers=self.owner_headers)[0]
        planned_path = f"/api/v1/planned-workout?date={TODAY}"
        planned = self.request(planned_path, token=planner)[0]
        self.assertEqual(planned["source"], "rotation")
        view = self.read(writer)
        key = str(uuid4())
        update = self.completion(view, CUSTOM, BRIDGE)
        receipt, headers = self.post(writer, update, key=key)
        self.assertNotIn("Idempotency-Replayed", headers)
        self.assertEqual(set(receipt), {"date", "completed", "saved", "snapshot"})
        self.assertEqual((receipt["date"], receipt["completed"], receipt["saved"]), (TODAY, [BRIDGE, CUSTOM], True))
        self.assertEqual(self.owner_workout()["completed"], receipt["completed"])
        self.assertNotEqual(view["snapshot"], receipt["snapshot"])

        edited = self.app.routines.write({**self.plan, "routines": [PRIMARY], "customExercises": []})
        self.schedule(schedule["revision"], None, ())
        observed = self.read(writer)
        self.assertEqual((observed["routine"], observed["snapshot"]), (view["routine"], receipt["snapshot"]))
        self.owner_completion(self.owner_workout(), CUSTOM)
        self.post(second, update, key=key, status=409)
        self.post(writer, self.completion(view, BRIDGE), key=key, status=409)
        replay, headers = self.post(writer, self.completion(view, BRIDGE, CUSTOM), key=key)
        self.assertEqual((replay, headers["Idempotency-Replayed"]), (receipt, "true"))
        self.assertEqual(self.owner_workout()["completed"], [CUSTOM])
        cleared, _ = self.post(second, self.completion(self.read(second)))
        self.assertEqual((cleared["completed"], cleared["saved"]), ([], True))
        self.assertEqual(self.read(second)["routine"], view["routine"])
        self.assertEqual(self.request("/api/log", headers=self.owner_headers)[0], journal)
        self.assertEqual(self.app.routines.read(), edited)
        self.assertEqual(self.request(planned_path, token=planner)[0], {**planned, "planRevision": edited["revision"]})
        self.assertTrue(self.app.agents.tokens.revoke(writer_id))
        self.request(READ, status=401, token=writer)
        self.post(writer, update, key=key, status=401)

    def test_revocation_after_authentication_disallows_mutation_and_replay(self):
        writer_id, writer = self.issue("revoked-in-flight", READ_WRITE)
        self.schedule()
        empty = self.completion(self.read(writer))
        key = str(uuid4())
        receipt, _ = self.post(writer, empty, key=key)
        self.assertFalse(receipt["saved"])
        self.assertEqual(receipt["snapshot"], empty["snapshot"])
        tokens = self.app.agents.tokens
        authenticate = tokens.authenticate

        def authenticate_then_revoke(authorization):
            principal = authenticate(authorization)
            self.assertIsNotNone(principal)
            self.assertTrue(tokens.revoke(writer_id))
            return principal

        with patch.object(tokens, "authenticate", side_effect=authenticate_then_revoke):
            _, headers = self.post(writer, empty, key=key, status=401)
        self.assertEqual(headers["WWW-Authenticate"], "Bearer")
        self.assertFalse(self.owner_workout()["saved"])
        self.post(writer, {**empty, "completed": [BRIDGE]}, status=401)
        with closing(self.app.store.connect()) as connection:
            self.assertEqual(connection.execute("SELECT request_key FROM agent_write_receipts").fetchall(), [(key,)])

    def test_owner_and_agent_contend_for_the_same_revision(self):
        _, first = self.issue("race-first", READ_WRITE)
        _, second = self.issue("race-second", READ_WRITE)
        self.schedule()

        def race(operations):
            ready = Barrier(len(operations), timeout=5)

            def submit(operation):
                ready.wait()
                return operation()

            with ThreadPoolExecutor(max_workers=len(operations)) as pool:
                pending = [pool.submit(submit, operation) for operation in operations]
                successful = [item.result()[0] for item in pending if item.exception() is None]
                conflicts = [item.exception() for item in pending if item.exception() is not None]
            self.assertEqual((len(successful), len(conflicts)), (1, 1))
            self.assertIsInstance(conflicts[0], AssertionError)
            self.assertRegex(str(conflicts[0]), r"^409 != 200")
            return successful[0]["completed"]

        owner_before, agent_before = self.owner_workout(), self.read(first)
        winner = race((lambda: self.owner_completion(owner_before, CUSTOM),
                       lambda: self.post(first, self.completion(agent_before, BRIDGE))))
        self.assertEqual(self.owner_workout()["completed"], winner)
        latest = self.read(second)
        alternate = CUSTOM if latest["completed"] == [BRIDGE] else BRIDGE
        winner = race((lambda: self.post(first, self.completion(latest)),
                       lambda: self.post(second, self.completion(latest, alternate))))
        self.assertEqual(self.owner_workout()["completed"], winner)
