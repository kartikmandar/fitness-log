"""Verify opt-in agent control of the owner workout clock and its exact receipts."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from unittest.mock import patch
from uuid import uuid4

from test_agent_api import AGENT_ACTIVITY, AgentContractCase, ORIGIN


CONTROL = "/api/v1/workout-timer"
ACTIONS = f"{CONTROL}/actions"
OWNER_CLOCK = "/api/active-workout"
READ_CONTEXT = "/api/v1/active-workout"
OWNER_DURATIONS = "/api/workout-duration-entries"
SCOPE = "workout-timer:write"
TODAY = "2026-03-19"
TOMORROW = "2026-03-20"
SLOT = "monday"
ACTIVITY = "change_workout_timer"


def action(name, identifier, revision):
    return {"action": name, "id": identifier, "revision": revision}


def clock(identifier, revision, status, seconds):
    return {"id": identifier, "date": TODAY, "slot": SLOT, "revision": revision,
            "status": status, "elapsedSeconds": seconds}


class AgentWorkoutTimerTests(AgentContractCase):
    def setUp(self):
        super().setUp()
        self.now = int(datetime(2026, 3, 19, 23, 59, 54, tzinfo=self.app.zone).timestamp())
        self.enterContext(patch("active_workout.time", new=lambda: self.now))
        self.start = {"action": "start", "date": TODAY, "slot": SLOT}

    def change(self, token, payload, *, key=None, status=200):
        return self.request(ACTIONS, "POST", status, token, key or str(uuid4()), payload)

    def owner_change(self, owner, payload, target=OWNER_CLOCK):
        return self.request(target, "POST", payload=payload, headers=owner)[0]

    def announcements(self, owner):
        return self.request(AGENT_ACTIVITY, headers=owner)[0]["entries"]

    def test_controller_and_owner_share_clock_and_replay_frozen_action_receipts(self):
        owner = self.owner()
        writer_id, writer = self.issue("Timer controller", (SCOPE,))
        _, observer = self.issue("Old workout reader", ("workouts:read",))
        initial = self.app.store.write({TODAY: {"workouts": {SLOT: {"floor-push-up": [
            {"reps": 8, "resistance": "bodyweight", "note": "Owner fixture note"}
        ]}}, "proteinMeals": 2}}, 0)
        plan = self.app.routines.read()
        doc, headers = self.request(CONTROL, token=writer)
        self.assertEqual(doc, {"serverNow": self.now, "today": TODAY, "active": None})
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIsNone(self.request(CONTROL, "HEAD", token=writer)[0])

        start_key = uuid4()
        identifier = start_key.hex
        started, headers = self.change(writer, self.start, key=str(start_key))
        self.assertEqual(started, {"action": "start", "serverNow": self.now, "timer": clock(identifier, 1, "running", 0)})
        self.assertNotIn("Idempotency-Replayed", headers)
        owner_active = self.request(OWNER_CLOCK, headers=owner)[0]["active"]
        self.assertEqual(owner_active, {**started["timer"], "startedAt": self.now,
                                       "resumedAt": self.now, "finishedAt": None})

        self.now += 8
        active = clock(identifier, 1, "running", 8)
        self.assertEqual(self.request(CONTROL, token=writer)[0],
                         {"serverNow": self.now, "today": TOMORROW, "active": active})
        self.assertEqual(self.request(READ_CONTEXT, token=observer)[0], {"serverNow": self.now, "today": TOMORROW,
                         "active": {key: value for key, value in active.items() if key not in ("id", "revision")}})
        self.assertEqual(self.request(OWNER_CLOCK, headers=owner)[0]["active"], owner_active)

        paused, _ = self.change(writer, action("pause", identifier, 1))
        self.assertEqual(paused, {"action": "pause", "serverNow": self.now, "timer": clock(identifier, 2, "paused", 8)})
        self.now += 17
        unchanged = self.owner_change(owner, action("pause", identifier, 1))
        self.assertEqual(unchanged["active"]["elapsedSeconds"], 8)
        self.change(writer, action("pause", identifier, 1), status=409)
        self.assertEqual(self.request(CONTROL, token=writer)[0]["active"], paused["timer"])

        resumed, _ = self.change(writer, action("resume", identifier, 2))
        self.assertEqual(resumed, {"action": "resume", "serverNow": self.now, "timer": clock(identifier, 3, "running", 8)})
        self.now -= 1
        self.assertEqual(self.request(CONTROL, token=writer)[0]["active"], resumed["timer"])
        self.now += 10
        finish_key = str(uuid4())
        finish = action("finish", identifier, 3)
        finished, _ = self.change(writer, finish, key=finish_key)
        self.assertEqual(finished, {"action": "finish", "serverNow": self.now,
                                    "timer": clock(identifier, 4, "finished", 17)})
        self.assertIsNone(self.request(CONTROL, token=writer)[0]["active"])
        self.assertEqual(self.request(OWNER_CLOCK, headers=owner)[0]["completed"]["id"], identifier)

        manual_id = uuid4().hex
        self.owner_change(owner, {"action": "add", "id": manual_id, "date": TODAY, "slot": SLOT, "seconds": 42},
                          OWNER_DURATIONS)
        self.assertEqual(self.request(OWNER_CLOCK, headers=owner)[0]["completed"]["id"], manual_id)
        self.now += 11
        for key, payload, expected in ((str(start_key), self.start, started), (finish_key, finish, finished)):
            receipt, headers = self.change(writer, payload, key=key)
            self.assertEqual(receipt, expected)
            self.assertEqual(headers["Idempotency-Replayed"], "true")
        self.change(writer, action("finish", identifier, 3), status=409)
        self.assertEqual(self.app.store.read(), initial)
        self.assertEqual(self.app.routines.read(), plan)
        statements = self.announcements(owner)
        self.assertEqual(len(statements), 4)
        for entry in statements:
            self.assertEqual(entry["operation"], ACTIVITY)
            self.assertEqual(entry["credentialLabel"], "Timer controller")
            self.assertEqual(entry.keys(), {"operation", "credentialLabel", "occurredAt"})
        with closing(self.app.store.connect()) as connection:
            self.assertEqual(connection.execute("SELECT DISTINCT token_id FROM agent_write_receipts").fetchall(), [(writer_id,)])

    def test_only_timer_scope_can_control_or_read_full_clock_identity(self):
        _, writer = self.issue("Scoped agent", (SCOPE,))
        _, ordinary = self.issue("Ordinary workout access", ("workouts:read", "workouts:write"))
        owner = self.owner()
        owner_id = uuid4().hex
        self.owner_change(owner, {**self.start, "id": owner_id})
        expected = {"serverNow": self.now, "today": TODAY, "active": clock(owner_id, 1, "running", 0)}
        self.assertEqual(self.request(CONTROL, token=writer)[0], expected)
        self.request(READ_CONTEXT, status=403, token=writer)
        self.request("/api/v1/workout-day", status=403, token=writer)
        self.request(CONTROL, status=403, token=ordinary)
        self.request(CONTROL, status=401, headers={"HTTP_COOKIE": owner["HTTP_COOKIE"]})
        self.request(OWNER_CLOCK, status=401, token=writer)
        for headers in ({"HTTP_ORIGIN": ORIGIN}, {"HTTP_SEC_FETCH_SITE": "same-origin"}):
            self.request(CONTROL, status=403, token=writer, headers=headers)
            self.request(ACTIONS, "POST", 403, writer, str(uuid4()), self.start, headers)
        self.change(ordinary, action("pause", owner_id, 1), status=403)
        self.assertIsNone(self.request(CONTROL, "HEAD", token=writer)[0])
        self.assertEqual(self.request(CONTROL, "POST", 405, writer)[1]["Allow"], "GET, HEAD")
        self.assertEqual(self.request(ACTIONS, status=405, token=writer)[1]["Allow"], "POST")
        self.assertEqual(self.change(writer, action("pause", owner_id, 1))[0]["timer"], clock(owner_id, 2, "paused", 0))
        running = self.owner_change(owner, action("resume", owner_id, 2))["active"]
        self.assertEqual((running["id"], running["status"], running["revision"]), (owner_id, "running", 3))

    def test_invalid_actions_and_second_start_do_not_write_receipts(self):
        owner = self.owner()
        _, writer = self.issue("Timer validation", (SCOPE,))
        owner_key = uuid4()
        identifier = owner_key.hex
        self.request(CONTROL + "?slot=monday", status=400, token=writer)
        self.request(ACTIONS + "?slot=monday", "POST", 400, writer, str(uuid4()), self.start)
        self.request(ACTIONS, "POST", 400, writer, payload=self.start)
        self.request(ACTIONS, "POST", 400, writer, "not-a-uuid", self.start)
        for invalid in ([], {"action": "start"}, {**self.start, "id": identifier},
                        {**self.start, "slot": "Monday"}, {**self.start, "date": "2026-02-31"},
                        {**self.start, "date": "2026-3-19"}, action("pause", "A" * 32, 1),
                        action("finish", identifier, True), action("resume", identifier, 0),
                        action("resume", identifier, 2**53), action("skip", identifier, 1),
                        {**action("pause", identifier, 1), "date": TODAY}):
            with self.subTest(payload=invalid):
                self.change(writer, invalid, status=400)
        for day in ("2026-03-18", TOMORROW):
            self.change(writer, {**self.start, "date": day}, status=409)
        self.change(writer, action("finish", identifier, 1), status=409)
        self.assertIsNone(self.request(CONTROL, token=writer)[0]["active"])

        self.owner_change(owner, {**self.start, "id": identifier})
        self.change(writer, self.start, key=str(owner_key), status=409)
        self.change(writer, self.start, status=409)
        self.change(writer, action("resume", identifier, 1), status=409)
        self.assertEqual(self.request(CONTROL, token=writer)[0]["active"], clock(identifier, 1, "running", 0))
        self.assertEqual(self.announcements(owner), [])

    def test_concurrent_retries_and_credential_binding(self):
        owner = self.owner()
        writer_id, writer = self.issue("Concurrent timer", (SCOPE,))
        _, second = self.issue("Different timer controller", (SCOPE,))
        key = str(uuid4())
        with ThreadPoolExecutor(max_workers=3) as pool:
            replies = list(pool.map(lambda _: self.change(writer, self.start, key=key), range(3)))
        self.assertTrue(all(result == replies[0][0] for result, _ in replies))
        self.assertEqual(sum("Idempotency-Replayed" not in headers for _, headers in replies), 1)
        self.change(second, self.start, key=key, status=409)
        self.change(writer, {**self.start, "slot": "sunday"}, key=key, status=409)
        self.change(writer, action("pause", replies[0][0]["timer"]["id"], 1), key=key, status=409)
        self.assertEqual(len(self.announcements(owner)), 1)

        authenticate = self.app.agents.tokens.authenticate

        def revoke_after_authentication(authorization):
            principal = authenticate(authorization)
            self.assertEqual(principal[0], writer_id)
            self.assertTrue(self.app.agents.tokens.revoke(writer_id))
            return principal

        with patch.object(self.app.agents.tokens, "authenticate", side_effect=revoke_after_authentication):
            self.assertEqual(self.change(writer, self.start, key=key, status=401)[1]["WWW-Authenticate"], "Bearer")
        self.assertEqual(self.request(CONTROL, status=401, token=writer)[1]["WWW-Authenticate"], "Bearer")
        self.assertEqual(self.request(CONTROL, token=second)[0]["active"], replies[0][0]["timer"])
        self.assertEqual(len(self.announcements(owner)), 1)

    def test_failure_to_save_receipt_rolls_back_timer_change(self):
        owner = self.owner()
        _, writer = self.issue("Fixture with failing receipt storage", (SCOPE,))
        key = str(uuid4())
        with closing(self.app.store.connect()) as connection, connection:
            connection.execute("""
                CREATE TRIGGER reject_timer_receipt BEFORE INSERT ON agent_write_receipts
                WHEN NEW.operation = 'change_workout_timer'
                BEGIN SELECT RAISE(ABORT, 'fixture receipt write failed'); END
            """)
        self.change(writer, self.start, key=key, status=503)
        self.assertIsNone(self.request(CONTROL, token=writer)[0]["active"])
        self.assertEqual(self.announcements(owner), [])
        with closing(self.app.store.connect()) as connection, connection:
            connection.execute("DROP TRIGGER reject_timer_receipt")
        confirmed, headers = self.change(writer, self.start, key=key)
        self.assertEqual(confirmed["timer"]["revision"], 1)
        self.assertNotIn("Idempotency-Replayed", headers)
