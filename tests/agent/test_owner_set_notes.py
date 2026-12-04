"""Check that agent access cannot disclose or overwrite private set notes."""

from contextlib import closing
import json
from urllib.parse import urlencode
from uuid import uuid4

from test_agent_api import AgentContractCase, DAY


LOCATION = {"date": DAY, "weekday": "wednesday", "exerciseId": "floor-push-up"}
LOOKUP = f"/api/v1/workout-sets/by-exercise?{urlencode(LOCATION)}"
CORRECTIONS = "/api/v1/workout-sets/corrections"
REMOVALS = "/api/v1/workout-sets/removals"
BATCHES = "/api/v1/workout-sets/batches"
FIRST = {"resistance": "bodyweight", "reps": 6, "side": "left"}
SECOND = {**FIRST, "reps": 9}
SETUP = "Synthetic private setup"
FIRST_NOTE = "Synthetic private note 🧪\nsecond line"
SECOND_NOTE = "Synthetic private note on the next set"
UPDATED_NOTE = "Synthetic revised note 🧪\nsecond line"


class OwnerSetNotesTests(AgentContractCase):
    def save_sets(self, first_note):
        journal = self.app.store.read()
        self.app.write_owner_log({"revision": journal["revision"], "records": {DAY: {"workouts": {"wednesday": {"floor-push-up": [
            {**FIRST, "setup": SETUP, "note": first_note},
            {**SECOND, "setup": SETUP, "note": SECOND_NOTE},
        ]}}}}})

    @staticmethod
    def stored_sets(journal):
        return journal["records"][DAY]["workouts"]["wednesday"]["floor-push-up"]

    def lookup(self, token):
        return self.request(LOOKUP, token=token)[0]

    def assert_private_text_absent(self, data):
        serialized = json.dumps(data, ensure_ascii=False)
        for secret in (FIRST_NOTE, SECOND_NOTE, UPDATED_NOTE, SETUP):
            self.assertNotIn(json.dumps(secret, ensure_ascii=False)[1:-1], serialized)
        self.assertNotIn('"note"', serialized)
        self.assertNotIn('"setup"', serialized)

    def test_scoped_reads_and_proposed_agent_writes_keep_owner_notes_private(self):
        self.save_sets(FIRST_NOTE)
        _, token = self.issue("set-note-access", ("workouts:read", "workouts:write"))
        workout = self.lookup(token)
        self.assertEqual(workout["sets"], [
            {**LOCATION, "setNumber": 1, **FIRST}, {**LOCATION, "setNumber": 2, **SECOND},
        ])
        self.assert_private_text_absent(workout)
        exercise = urlencode({"exerciseId": LOCATION["exerciseId"], "through": DAY})
        history, _ = self.request(f"/api/v1/workout-history?{exercise}", token=token)
        self.assertEqual(history["sessions"][0]["sets"], workout["sets"])
        self.assert_private_text_absent(history)
        progress, _ = self.request(f"/api/v1/progress/exercise?{exercise}&weeks=1", token=token)
        group, = progress["items"]
        self.assertEqual(group["weeks"][0]["reps"], {"total": 15, "sets": 2})
        self.assert_private_text_absent(progress)
        day, _ = self.request(f"/api/v1/workout-day?date={DAY}", token=token)
        self.assertEqual(day["slots"]["wednesday"], [{"exerciseId": LOCATION["exerciseId"], "setCount": 2}])
        self.assert_private_text_absent(day)

        injected = {**FIRST, "note": FIRST_NOTE}
        for path, payload in (
            ("/api/v1/workout-sets", {**injected, "date": DAY, "exerciseId": LOCATION["exerciseId"]}),
            (BATCHES, {**LOCATION, "snapshot": workout["snapshot"], "sets": [injected]}),
            (CORRECTIONS, {**LOCATION, "snapshot": workout["snapshot"], "setNumber": 1, "replacement": injected}),
        ):
            with self.subTest(path=path):
                error, _ = self.request(path, "POST", 400, token, str(uuid4()), payload)
                self.assert_private_text_absent(error)
        self.assertEqual(self.lookup(token), workout)
        third = {"resistance": "bodyweight", "reps": 10}
        batch, _ = self.request(BATCHES, "POST", 201, token, str(uuid4()),
                                {**LOCATION, "snapshot": workout["snapshot"], "sets": [third]})
        self.assert_private_text_absent(batch)
        self.assertEqual(self.stored_sets(self.app.store.read()), [
            {**FIRST, "setup": SETUP, "note": FIRST_NOTE},
            {**SECOND, "setup": SETUP, "note": SECOND_NOTE},
            third,
        ])

    def test_correction_preserves_latest_private_note_and_replay_stays_redacted(self):
        self.save_sets(FIRST_NOTE)
        _, token = self.issue("set-note-correction", ("workouts:read", "workouts:write", "workouts:delete"))
        before = self.lookup(token)
        self.save_sets(UPDATED_NOTE)
        after_owner_edit = self.app.store.read()
        updated = self.lookup(token)
        self.assertEqual(before["sets"], updated["sets"])
        self.assertNotEqual(before["snapshot"], updated["snapshot"])
        replacement = {"resistance": "bodyweight", "reps": 8}
        correction = {**LOCATION, "snapshot": before["snapshot"], "setNumber": 1, "replacement": replacement}
        conflict, _ = self.request(CORRECTIONS, "POST", 409, token, str(uuid4()), correction)
        self.assert_private_text_absent(conflict)
        correction["snapshot"] = updated["snapshot"]
        key = str(uuid4())
        receipt, _ = self.request(CORRECTIONS, "POST", 200, token, key, correction)
        self.assertEqual(receipt, {**LOCATION, "setNumber": 1, **replacement, "side": FIRST["side"]})
        self.assert_private_text_absent(receipt)
        replay, headers = self.request(CORRECTIONS, "POST", 200, token, key, correction)
        self.assertEqual((replay, headers["Idempotency-Replayed"]), (receipt, "true"))
        saved = self.app.store.read()
        self.assertEqual(saved["revision"], after_owner_edit["revision"] + 1)
        self.assertEqual(self.stored_sets(saved), [
            {**FIRST, **replacement, "setup": SETUP, "note": UPDATED_NOTE},
            {**SECOND, "setup": SETUP, "note": SECOND_NOTE},
        ])

        delete = {**LOCATION, "snapshot": self.lookup(token)["snapshot"], "setNumber": 1}
        removed, _ = self.request(REMOVALS, "POST", 200, token, str(uuid4()), delete)
        self.assertEqual(removed, {**LOCATION, "setNumber": 1, "remainingSets": 1})
        self.assertEqual(self.stored_sets(self.app.store.read()), [{**SECOND, "setup": SETUP, "note": SECOND_NOTE}])
        with closing(self.app.store.connect()) as connection:
            stored_receipts = connection.execute("SELECT receipt FROM agent_write_receipts ORDER BY rowid").fetchall()
        self.assertEqual([json.loads(serialized) for serialized, in stored_receipts], [receipt, removed])
