"""Verify privacy, conditional writes and replay for the meal check-in tools."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from test_agent_api import AgentContractCase, DAY


HABITS = "/api/v1/food-habits"
UPDATES = HABITS + "/updates"


class FoodHabitTests(AgentContractCase):
    def update(self, token, changes, expected, *, key=None, status=200):
        return self.request(UPDATES, "POST", status, token, key or str(uuid4()),
                            {"date": DAY, "expected": expected, **changes})

    def save_owner_day(self, owner, revision, entry):
        return self.request("/api/log", "PUT", payload={"revision": revision, "records": {DAY: entry}}, headers=owner)[0]

    def test_scoped_projection_distinguishes_zero_from_unrecorded(self):
        _, reader = self.issue("meal-reader", ("food:read",))
        _, writer = self.issue("meal-writer", ("food:write",))
        _, workout = self.issue("workout-reader", ("workouts:read",))
        target = f"{HABITS}?date={DAY}"
        self.request(target, status=401)
        for token in (writer, workout):
            self.request(target, status=403, token=token)
        self.request(target, status=403, token=reader, headers={"HTTP_SEC_FETCH_SITE": "same-origin"})
        self.update(reader, {"produceMeals": 1}, {"produceMeals": None}, status=403)
        self.assertEqual(self.request(target, token=reader)[0], {"date": DAY})

        owner = self.owner()
        self.save_owner_day(owner, 0, {"proteinMeals": 0, "kneeNext": 4, "steps": 5310, "notes": "Private text",
                                       "health": {"proteinG": 85, "ironMg": 10.1}})
        self.assertEqual(self.request(target, token=reader)[0], {"date": DAY, "proteinMeals": 0})
        self.assertIsNone(self.request(target, "HEAD", token=reader)[0])

    def test_write_only_create_and_token_bound_replay_do_not_disclose_other_counts(self):
        writer_id, writer = self.issue("new-meals", ("food:write",))
        _, another_writer = self.issue("second-writer", ("food:write",))
        owner = self.owner()
        original = self.save_owner_day(owner, 0, {"proteinMeals": 2, "steps": 4095, "notes": "Private text",
                                                 "health": {"vitaminB12Ug": 0}, "weight": 76.1})
        key = str(uuid4())
        counts, expected = {"produceMeals": 0}, {"produceMeals": None}
        first, headers = self.update(writer, counts, expected, key=key)
        self.assertEqual(first, {"date": DAY, **counts})
        self.assertNotIn("Idempotency-Replayed", headers)
        changed = self.request("/api/log", headers=owner)[0]
        self.assertEqual(changed, {"revision": 2, "records": {DAY: {**original["records"][DAY], **counts}}})

        for guess in (0, 1, 2, 3):
            self.update(writer, {"produceMeals": 3}, {"produceMeals": guess}, status=403)
        self.update(another_writer, counts, expected, key=key, status=409)
        self.update(writer, {"produceMeals": 1}, expected, key=key, status=409)
        current = self.save_owner_day(owner, 2, {**changed["records"][DAY], "produceMeals": 1})
        replay, headers = self.update(writer, counts, expected, key=key)
        self.assertEqual(replay, first)
        self.assertEqual(headers["Idempotency-Replayed"], "true")
        self.assertEqual(self.request("/api/log", headers=owner)[0], current)
        self.app.agents.tokens.revoke(writer_id)
        self.update(writer, counts, expected, key=key, status=401)

    def test_updates_guard_only_selected_fields_and_are_atomic(self):
        _, editor = self.issue("meal-editor", ("food:read", "food:write"))
        owner = self.owner()
        original = self.save_owner_day(owner, 0, {"proteinMeals": 0, "produceMeals": 2, "notes": "Later owner edit"})
        self.update(editor, {"proteinMeals": 2, "produceMeals": 1},
                    {"proteinMeals": None, "produceMeals": 2}, status=409)
        self.assertEqual(self.request("/api/log", headers=owner)[0], original)
        receipt, _ = self.update(editor, {"proteinMeals": 2}, {"proteinMeals": 0})
        self.assertEqual(receipt, {"date": DAY, "proteinMeals": 2})
        changed = self.request("/api/log", headers=owner)[0]
        self.assertEqual(changed, {"revision": 2, "records": {DAY: {**original["records"][DAY], "proteinMeals": 2}}})

        # A fresh operation that writes the same value creates a receipt without advancing the journal.
        self.update(editor, {"proteinMeals": 2}, {"proteinMeals": 2})
        self.assertEqual(self.request("/api/log", headers=owner)[0], changed)

    def test_concurrent_disjoint_counts_merge(self):
        _, writer = self.issue("parallel-meals", ("food:write",))

        def enter(field):
            return self.update(writer, {field: 2}, {field: None})[0]

        with ThreadPoolExecutor(max_workers=2) as workers:
            self.assertEqual(list(workers.map(enter, ("proteinMeals", "produceMeals"))),
                             [{"date": DAY, "proteinMeals": 2}, {"date": DAY, "produceMeals": 2}])
        journal = self.request("/api/log", headers=self.owner())[0]
        self.assertEqual(journal["revision"], 2)
        self.assertEqual((journal["records"][DAY]["proteinMeals"], journal["records"][DAY]["produceMeals"]), (2, 2))

    def test_invalid_counts_expectations_dates_and_queries_leave_no_entry(self):
        _, editor = self.issue("meal-validation", ("food:read", "food:write"))
        valid = {"date": DAY, "proteinMeals": 3, "expected": {"proteinMeals": None}}
        for invalid in (
            {"proteinMeals": True}, {"proteinMeals": 2.0}, {"proteinMeals": "2"}, {"proteinMeals": 4},
            {"proteinMeals": None}, {"proteinMeals": -1}, {"expected": {}}, {"expected": None},
            {"expected": {"produceMeals": None}}, {"expected": {"proteinMeals": False}},
            {"expected": {"proteinMeals": 4}}, {"expected": {"proteinMeals": None, "produceMeals": None}},
            {"date": "2024-02-30"}, {"date": "9999-12-31"}, {"weight": 70},
        ):
            with self.subTest(invalid=invalid):
                self.request(UPDATES, "POST", 400, editor, str(uuid4()), {**valid, **invalid})
        self.request(UPDATES, "POST", 400, editor, str(uuid4()), {"date": DAY, "expected": {}})
        self.request(UPDATES, "POST", 400, editor, payload=valid)
        for query in ("", "?date=", "?date=2024-99-99", f"?date={DAY}&date={DAY}", f"?date={DAY}&notes=true"):
            self.request(HABITS + query, status=400, token=editor)
        self.assertEqual(self.request("/api/log", headers=self.owner())[0], {"revision": 0, "records": {}})
