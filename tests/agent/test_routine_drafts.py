"""Verify that agent proposals change routines only after owner review."""

from contextlib import closing
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from urllib.parse import urlencode
from uuid import uuid4

from test_agent_api import AgentContractCase, ORIGIN, PASSWORD
from portable import PortableApp
from shared_server import ALL_WORKOUT_DAYS


BEFORE = {"id": "test-plan", "name": "First plan",
          "exercises": [{"exerciseId": "floor-push-up", "sets": 3, "reps": 6}]}
AFTER = {**BEFORE, "name": "Revised plan",
         "exercises": [{"exerciseId": "floor-push-up", "sets": 3, "reps": 8},
                       {"exerciseId": "glute-bridge", "sets": 2, "reps": 12}]}
TAIL = {**BEFORE, "id": "spare-plan", "name": "Separate plan"}
PAIRED = {**AFTER, "exercises": [{**AFTER["exercises"][0], "pairedWithNext": True}, AFTER["exercises"][1]]}
EXACT_REVIEW_LINK = "review-link=exact"


class RoutineDraftTests(AgentContractCase):
    def submit(self, token, *, key=None, revision=0, routine=AFTER, status=201, prefer=None):
        headers = None if prefer is None else {"HTTP_PREFER": prefer}
        return self.request("/api/v1/routine-drafts", "POST", status, token, key or str(uuid4()),
                            {"baseRevision": revision, "routine": routine}, headers=headers)

    def review(self, operation, draft, owner, payload, status=200):
        return self.request(f"/api/routine-drafts/{draft}/{operation}", "POST", status, payload=payload, headers=owner)

    def test_owner_sign_out_before_review_transaction_leaves_proposal_pending(self):
        _, agent = self.issue("routine-review-signout", ("routines:draft", "routines:read"))
        for action, routine in (("apply", AFTER), ("dismiss", TAIL)):
            with self.subTest(action=action):
                owner = self.owner()
                before = self.app.routines.read()
                receipt, _ = self.submit(agent, revision=before["revision"], routine=routine)
                proposal_id = receipt["draftId"]
                path = f"/api/routine-drafts/{proposal_id}"
                proposal, _ = self.request(path, headers=owner)
                operation = getattr(self.app.agents.drafts, action)

                def sign_out_before_transaction(*args, **kwargs):
                    self.request("/logout", "POST", 303, headers=owner)
                    self.request(path, status=401, headers=owner)
                    return operation(*args, **kwargs)

                payload = {"revision": before["revision"]} if action == "apply" else {}
                with patch.object(self.app.agents.drafts, action, side_effect=sign_out_before_transaction):
                    self.review(action, proposal_id, owner, payload, 401)
                new_owner = self.owner()
                self.assertEqual(self.request(path, headers=new_owner)[0], proposal)
                self.assertEqual(self.app.routines.read(), before)
                result, _ = self.review(action, proposal_id, new_owner, payload)
                self.assertEqual(result["draft"]["status"], "applied" if action == "apply" else "dismissed")

    def test_trusted_gateway_review_rechecks_its_owner_without_a_browser_session(self):
        _, agent = self.issue("routine-review-gateway", ("routines:draft", "routines:read"))
        owner = {"HTTP_ORIGIN": ORIGIN}
        before = self.app.routines.read()
        receipt, _ = self.submit(agent)
        proposal_id = receipt["draftId"]
        self.review("apply", proposal_id, owner, {"revision": 0}, 401)
        with patch.object(self.app, "has_session", side_effect=[True, False]):
            self.review("apply", proposal_id, owner, {"revision": 0}, 401)
        self.assertEqual(self.app.routines.read(), before)

        with patch.object(self.app, "has_session", return_value=True):
            result, _ = self.review("apply", proposal_id, owner, {"revision": 0})
            self.assertEqual(result["draft"]["status"], "applied")
            alternate, _ = self.submit(agent, revision=result["plan"]["revision"], routine=TAIL)
            dismissed, _ = self.review("dismiss", alternate["draftId"], owner, {})
            self.assertEqual(dismissed["draft"]["status"], "dismissed")
            self.assertEqual(self.app.routines.read(), result["plan"])

    def test_existing_routine_can_keep_known_historical_ids_through_owner_review(self):
        _, agent = self.issue("historic-routine-drafter", ("routines:draft", "routines:read"))
        owner = self.owner()
        hold = {"exerciseId": "openactivity-lib-1788127166329-bd2myb", "sets": 3, "reps": 1, "durationSeconds": 40}
        pull = {"exerciseId": "openactivity-lib-1788127154785-e8w69v", "sets": 2, "reps": 8}
        before = {**BEFORE, "exercises": [hold, pull]}
        plan = self.app.routines.write({"revision": 0, "routines": [before], "schedule": {"monday": before["id"]},
                                        "customExercises": []})
        proposal = {**before, "name": "Balance and pull-ups"}

        self.submit(agent, revision=plan["revision"] - 1, routine=proposal, status=409)
        receipt, _ = self.submit(agent, revision=plan["revision"], routine=proposal)
        self.assertEqual(self.request("/api/routines", headers=owner)[0], plan)
        pending = self.request("/api/routine-drafts", headers=owner)[0]["items"][0]
        self.assertEqual((pending["before"], pending["routine"]), (before, proposal))

        result, _ = self.review("apply", receipt["draftId"], owner, {"revision": plan["revision"]})
        self.assertEqual(result["plan"]["routines"], [proposal])

    def test_historical_ids_cannot_be_added_to_a_new_or_different_routine(self):
        _, agent = self.issue("historic-routine-boundary", ("routines:draft", "routines:read"))
        owner = self.owner()
        known = {"exerciseId": "openactivity-lib-1788127166329-bd2myb", "sets": 3, "reps": 1, "durationSeconds": 40}
        unknown = {"exerciseId": "unregistered-history-fixture", "sets": 1, "reps": 5}
        before = {**BEFORE, "exercises": [known, unknown]}
        plan = self.app.routines.write({"revision": 0, "routines": [before, TAIL], "schedule": {}, "customExercises": []})

        for proposal in (
            {**TAIL, "exercises": [*TAIL["exercises"], known]},
            {**TAIL, "id": "new-draft", "exercises": [known]},
            {**before, "name": "Unknown ID still blocked"},
        ):
            self.submit(agent, revision=plan["revision"], routine=proposal, status=404)

        self.assertEqual(self.request("/api/routines", headers=owner)[0], plan)
        self.assertEqual(self.request("/api/routine-drafts", headers=owner)[0]["items"], [])

    def test_draft_only_credentials_cannot_discover_legacy_membership_or_replay(self):
        _, draft_only = self.issue("draft-only", ("routines:draft",))
        _, plan_reader = self.issue("draft-and-read", ("routines:draft", "routines:read"))
        owner = self.owner()
        retired = {"exerciseId": "openactivity-lib-1788127166329-bd2myb", "sets": 2, "reps": 1}
        redirected = {"exerciseId": "openactivity-lib-1788127154785-e8w69v", "sets": 2, "reps": 8}
        before = {**BEFORE, "exercises": [retired, redirected]}
        plan = self.app.routines.write({"revision": 0, "routines": [before, TAIL], "schedule": {}, "customExercises": []})
        proposal = {**before, "name": "Balance and pulling"}
        absent = {**proposal, "id": TAIL["id"]}
        expected_error = {"error": "The agent credential lacks the required scope."}

        for candidate in (proposal, absent):
            for revision in (plan["revision"], plan["revision"] - 1):
                error, headers = self.submit(draft_only, revision=revision, routine=candidate, status=403)
                self.assertEqual(error, expected_error)
                self.assertNotIn("Idempotency-Replayed", headers)
        malformed = {**proposal, "exercises": [{**retired, "sets": False}]}
        self.submit(draft_only, revision=plan["revision"], routine=malformed, status=403)
        self.assertEqual(self.request("/api/routine-drafts", headers=owner)[0]["items"], [])

        key = str(uuid4())
        receipt, _ = self.submit(plan_reader, key=key, revision=plan["revision"], routine=proposal)
        error, headers = self.submit(draft_only, key=key, revision=plan["revision"], routine=proposal, status=403)
        self.assertEqual(error, expected_error)
        self.assertNotIn("Idempotency-Replayed", headers)
        replay, headers = self.submit(plan_reader, key=key, revision=plan["revision"], routine=proposal)
        self.assertEqual(replay, receipt)
        self.assertEqual(headers["Idempotency-Replayed"], "true")
        self.submit(draft_only, revision=plan["revision"], routine={**AFTER, "id": "new-active-plan"}, status=403)
        self.assertEqual(self.request("/api/routines", headers=owner)[0], plan)

    def test_draft_only_credentials_cannot_resolve_custom_exercises_or_replay(self):
        _, draft_only = self.issue("draft-only", ("catalog:read", "routines:draft"))
        _, plan_reader = self.issue("draft-and-read", ("routines:draft", "routines:read"))
        owner = self.owner()
        custom = {"name": "Private movement", "equipmentGroup": "bodyweight", "difficulty": "beginner"}
        custom_ids = ("fixture-custom-only", "floor-push-up")
        plan = self.app.routines.write({
            "revision": 0, "routines": [], "schedule": {},
            "customExercises": [{**custom, "id": exercise_id} for exercise_id in custom_ids],
        })

        def proposed(exercise_id):
            return {**AFTER, "exercises": [{"exerciseId": exercise_id, "sets": 2, "reps": 6}]}

        public, _ = self.request("/api/v1/exercises?q=floor-push-up", token=draft_only)
        self.assertTrue(any(item["id"] == custom_ids[1] and item["name"] != custom["name"] for item in public["items"]))
        self.request("/api/v1/exercises?includeCustom=true", status=403, token=draft_only)
        expected = {"error": "The agent credential lacks the required scope."}

        malformed, _ = self.request("/api/v1/routine-drafts", "POST", 403, token=draft_only, raw=b"not a JSON body")
        self.assertEqual(malformed, expected)
        for exercise_id in (*custom_ids, "not-a-registered-exercise", "glute-bridge"):
            for revision in (plan["revision"], plan["revision"] - 1):
                result, headers = self.submit(draft_only, revision=revision, routine=proposed(exercise_id), status=403)
                self.assertEqual(result, expected)
                self.assertNotIn("Idempotency-Replayed", headers)
        self.assertEqual(self.request("/api/routine-drafts", headers=owner)[0]["items"], [])
        for exercise_id in custom_ids:
            key = str(uuid4())
            params = {"key": key, "revision": plan["revision"], "routine": proposed(exercise_id)}
            receipt, _ = self.submit(plan_reader, **params)
            error, headers = self.submit(draft_only, **params, status=403)
            self.assertEqual(error, expected)
            self.assertNotIn("Idempotency-Replayed", headers)
            replay, headers = self.submit(plan_reader, **params)
            self.assertEqual(replay, receipt)
            self.assertEqual(headers["Idempotency-Replayed"], "true")
        self.submit(plan_reader, revision=plan["revision"], routine=proposed("glute-bridge"))
        self.assertEqual(self.request("/api/routines", headers=owner)[0], plan)

    def test_owner_can_apply_existing_proposal_from_draft_only_credential(self):
        credential_id, token = self.issue("original-draft-only", ("routines:draft",))
        key = str(uuid4())
        payload = {"baseRevision": 0, "routine": AFTER}
        old, _ = self.app.agents.drafts.submit(credential_id, key, payload)

        self.submit(token, key=key, status=403)
        owner = self.owner()
        pending, _ = self.request("/api/routine-drafts", headers=owner)
        self.assertEqual(pending["items"][0]["id"], old["id"])
        outcome, _ = self.review("apply", old["id"], owner, {"revision": 0})
        self.assertEqual(outcome["plan"]["routines"], [AFTER])

    def test_receipt_negotiates_review_link_without_creating_a_second_proposal(self):
        _, agent = self.issue("draft-and-read", ("routines:draft", "routines:read"))
        key = str(uuid4())
        old, headers = self.submit(agent, key=key)
        self.assertEqual(old["reviewPath"], "/#routine-drafts")
        self.assertNotIn("Preference-Applied", headers)
        self.assertNotIn("Idempotency-Replayed", headers)
        expected = {**old, "reviewPath": f"/#routine-drafts/{old['draftId']}"}
        for preference in (EXACT_REVIEW_LINK, f"unknown-preference, {EXACT_REVIEW_LINK}"):
            result, headers = self.submit(agent, key=key, prefer=preference)
            self.assertEqual(result, expected)
            self.assertEqual(headers["Preference-Applied"], EXACT_REVIEW_LINK)
            self.assertEqual(headers["Idempotency-Replayed"], "true")
        for preference in (None, "review-link=other"):
            result, headers = self.submit(agent, key=key, prefer=preference)
            self.assertEqual(result, old)
            self.assertNotIn("Preference-Applied", headers)
            self.assertEqual(headers["Idempotency-Replayed"], "true")
        items = self.request("/api/routine-drafts", headers=self.owner())[0]["items"]
        self.assertEqual([item["id"] for item in items], [old["draftId"]])

    def test_owner_can_open_exact_proposal_independently_of_list_order_and_status(self):
        _, agent = self.issue("draft-and-read", ("routines:draft", "routines:read"))
        with patch("routine_drafts.now_timestamp", return_value="2026-01-03T00:00:00.000+00:00"):
            key = str(uuid4())
            oldest, headers = self.submit(agent, key=key, prefer=EXACT_REVIEW_LINK)
            self.assertEqual(headers["Preference-Applied"], EXACT_REVIEW_LINK)
        with patch("routine_drafts.now_timestamp", return_value="2026-01-04T00:00:00.000+00:00"):
            newer, _ = self.submit(agent, routine=TAIL)
        owner = self.owner()
        draft_id = oldest["draftId"]
        self.assertEqual(oldest["reviewPath"], f"/#routine-drafts/{draft_id}")
        details_path = f"/api/routine-drafts/{draft_id}"
        self.request(details_path, status=401)
        self.request(details_path, status=401, token=agent)
        self.request(details_path, headers={**owner, "HTTP_ORIGIN": "https://invalid.example"}, status=403)
        self.request(details_path + "?offset=0", headers=owner, status=400)
        self.request("/api/routine-drafts/" + "f" * 32, headers=owner, status=404)
        page, _ = self.request("/api/routine-drafts?limit=1", headers=owner)
        self.assertEqual(page["items"][0]["id"], newer["draftId"])
        review, headers = self.request(details_path, headers=owner)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual((review["revision"], review["item"]["id"], review["item"]["status"]), (0, draft_id, "pending"))
        self.assertEqual(review["item"]["routine"], AFTER)
        self.review("apply", draft_id, owner, {"revision": 0})
        review, _ = self.request(details_path, headers=owner)
        self.assertEqual((review["revision"], review["item"]["status"]), (1, "applied"))
        self.assertEqual(self.submit(agent, key=key, prefer=EXACT_REVIEW_LINK)[0], oldest)
        self.review("dismiss", newer["draftId"], owner, {})
        dismissed, _ = self.request(f"/api/routine-drafts/{newer['draftId']}", headers=owner)
        self.assertEqual(dismissed["item"]["status"], "dismissed")

    def test_sign_in_keeps_only_valid_internal_proposal_targets(self):
        form = {"CONTENT_TYPE": "application/x-www-form-urlencoded", "HTTP_ORIGIN": ORIGIN}
        for review in ("#routine-drafts", "#routine-drafts/" + "5" * 32):
            body = urlencode({"password": PASSWORD, "review": review}).encode()
            _, headers = self.request("/login", "POST", 303, raw=body, headers=form)
            self.assertEqual(headers["Location"], "/" + review)
        for review in ("", "//external.invalid/", "#routine-drafts/123", "#routine-drafts/" + "5" * 32 + "?x=1"):
            body = urlencode({"password": PASSWORD, "review": review}).encode()
            self.request("/login", "POST", 400, raw=body, headers=form)

    def test_exercise_duration_is_optional_and_survives_owner_approval(self):
        _, agent = self.issue("duration-drafter", ("routines:draft", "routines:read"))
        owner = self.owner()
        hold = {"exerciseId": "quad-set", "sets": 2, "reps": 1}
        press = {"exerciseId": "floor-push-up", "sets": 3, "reps": 8}
        legacy = {"id": "hold-plan", "name": "Hold plan", "exercises": [hold, press],
                  "intervals": {"workSeconds": 42, "restSeconds": 15}}
        plan, _ = self.request("/api/routines", "PUT", headers=owner, payload={
            "revision": 0, "routines": [legacy], "schedule": {"monday": legacy["id"]}, "customExercises": [],
        })

        def with_duration(value):
            return {**legacy, "exercises": [{**hold, "durationSeconds": value}, press]}

        for invalid in (None, False, True, 0, 601, 37.0, 37.5, "37"):
            with self.subTest(duration=invalid):
                malformed = with_duration(invalid)
                self.request("/api/routines", "PUT", 400, headers=owner, payload={**plan, "routines": [malformed]})
                self.submit(agent, revision=plan["revision"], routine=malformed, status=400)
        for required in ("sets", "reps"):
            malformed_hold = {key: value for key, value in with_duration(1)["exercises"][0].items() if key != required}
            malformed = {**legacy, "exercises": [malformed_hold, press]}
            self.request("/api/routines", "PUT", 400, headers=owner, payload={**plan, "routines": [malformed]})
            self.submit(agent, revision=plan["revision"], routine=malformed, status=400)
        self.assertEqual(self.request("/api/routines", headers=owner)[0], plan)
        self.assertEqual(self.request("/api/v1/routines", token=agent)[0]["items"], [legacy])

        manual = with_duration(1)
        saved, _ = self.request("/api/routines", "PUT", headers=owner, payload={**plan, "routines": [manual]})
        proposal = with_duration(600)
        key = str(uuid4())
        receipt, _ = self.submit(agent, key=key, revision=saved["revision"], routine=proposal)
        self.assertEqual(self.request("/api/v1/routines", token=agent)[0]["items"], [manual])
        pending = self.request("/api/routine-drafts", headers=owner)[0]["items"][0]
        self.assertEqual((pending["before"], pending["routine"]), (manual, proposal))
        self.submit(agent, key=key, revision=saved["revision"], routine=with_duration(599), status=409)

        updated, _ = self.review("apply", receipt["draftId"], owner, {"revision": saved["revision"]})
        approved = {**saved, "revision": saved["revision"] + 1, "routines": [proposal]}
        self.assertEqual(updated["plan"], approved)
        self.assertEqual(self.request("/api/v1/routines", token=agent)[0]["items"], [proposal])
        replay, headers = self.submit(agent, key=key, revision=saved["revision"], routine=proposal)
        self.assertEqual(replay, receipt)
        self.assertEqual(headers["Idempotency-Replayed"], "true")

        reset, _ = self.request("/api/routines", "PUT", headers=owner, payload={**approved, "routines": [legacy]})
        self.assertEqual(reset, {**approved, "revision": approved["revision"] + 1, "routines": [legacy]})

    def test_planned_resistance_is_exact_validated_and_separate_from_logged_sets(self):
        _, agent = self.issue("resistance-drafter", ("routines:draft", "routines:read", "workouts:read"))
        owner = self.owner()
        original, _ = self.request("/api/routines", "PUT", payload={
            "revision": 0, "routines": [AFTER], "schedule": {"monday": AFTER["id"]}, "customExercises": [],
        }, headers=owner)
        journal, _ = self.request("/api/log", headers=owner)

        def proposed(*targets):
            return {**AFTER, "exercises": [{**exercise, "targetResistance": target}
                                           for exercise, target in zip(AFTER["exercises"], targets)] +
                    AFTER["exercises"][len(targets):]}

        external = {"resistance": "external-load", "load": 0, "unit": "kg"}
        for invalid in (
            None, True, [], "band-1", {}, {"resistance": "band-6"}, {"resistance": ["band-1"]},
            {"resistance": "bodyweight", "load": 0}, {"resistance": "band-1", "unit": "kg"},
            {"resistance": "external-load", "load": 0}, {"resistance": "external-load", "unit": "kg"},
            {**external, "unit": "g"}, {**external, "load": False}, {**external, "load": "0"},
            {**external, "load": -0.01}, {**external, "load": 2500.01}, {**external, "load": 0.001},
            {**external, "extra": "fixture"},
        ):
            with self.subTest(target=invalid):
                self.request("/api/routines", "PUT", 400, payload={**original, "routines": [proposed(invalid)]},
                             headers=owner)
                self.submit(agent, revision=original["revision"], routine=proposed(invalid), status=400)
        self.assertEqual(self.request("/api/routines", headers=owner)[0], original)

        plan = original
        for tag in ("bodyweight", "band-1", "band-2", "band-3", "band-4", "band-5"):
            change = proposed({"resistance": tag})
            plan, _ = self.request("/api/routines", "PUT", payload={**plan, "routines": [change]}, headers=owner)
            self.assertEqual(plan["routines"], [change])

        decimal_load = {**external, "load": 26.29, "unit": "lb"}
        normalized = proposed(decimal_load, external)
        key = str(uuid4())
        receipt, _ = self.submit(agent, key=key, revision=plan["revision"],
                                 routine=proposed(decimal_load, {**external, "load": -0.0}))
        pending = self.request("/api/routine-drafts", headers=owner)[0]["items"][0]
        self.assertEqual((pending["before"], pending["routine"]), (plan["routines"][0], normalized))
        self.assertIs(type(pending["routine"]["exercises"][1]["targetResistance"]["load"]), int)
        self.assertEqual(self.request("/api/v1/routines", token=agent)[0]["items"], plan["routines"])
        applied, _ = self.review("apply", receipt["draftId"], owner, {"revision": plan["revision"]})
        self.assertEqual(applied["plan"]["routines"], [normalized])
        self.assertEqual(self.request("/api/v1/routines", token=agent)[0]["items"], [normalized])
        self.assertEqual(self.request("/api/v1/planned-workout?date=2026-01-05", token=agent)[0]["routine"], normalized)
        replay, headers = self.submit(agent, key=key, revision=plan["revision"], routine=normalized)
        self.assertEqual((replay, headers["Idempotency-Replayed"]), (receipt, "true"))
        self.assertEqual(self.request("/api/log", headers=owner)[0], journal)

        reset, _ = self.request("/api/routines", "PUT", payload={**applied["plan"], "routines": [AFTER]}, headers=owner)
        self.assertEqual(reset["routines"], [AFTER])

    def test_exercise_rest_preserves_zero_and_survives_owner_approval(self):
        _, agent = self.issue("rest-drafter", ("routines:draft", "routines:read", "workouts:read"))
        owner = self.owner()
        hold = {"exerciseId": "quad-set", "sets": 2, "reps": 1, "durationSeconds": 37}
        press = {"exerciseId": "floor-push-up", "sets": 3, "reps": 8}
        routine = {"id": "rest-plan", "name": "Rest plan", "exercises": [hold, press],
                   "intervals": {"workSeconds": 42, "restSeconds": 15}}
        plan, _ = self.request("/api/routines", "PUT", payload={
            "revision": 0, "routines": [routine], "schedule": {"monday": routine["id"]}, "customExercises": [],
        }, headers=owner)

        def with_rest(value):
            return {**routine, "exercises": [hold, {**press, "restSeconds": value}]}

        for invalid in (None, True, False, -1, 601, 0.0, 0.5, "0"):
            with self.subTest(rest=invalid):
                invalid_routine = with_rest(invalid)
                self.request("/api/routines", "PUT", 400, payload={**plan, "routines": [invalid_routine]}, headers=owner)
                self.submit(agent, revision=plan["revision"], routine=invalid_routine, status=400)
        self.assertEqual(self.request("/api/routines", headers=owner)[0], plan)
        proposal = with_rest(600)
        saved, _ = self.request("/api/routines", "PUT", payload={**plan, "routines": [proposal]}, headers=owner)
        self.assertEqual(saved["routines"], [proposal])

        updated = with_rest(0)
        key = str(uuid4())
        receipt, _ = self.submit(agent, key=key, revision=saved["revision"], routine=updated)
        pending = self.request("/api/routine-drafts", headers=owner)[0]["items"][0]
        self.assertEqual((pending["before"], pending["routine"]), (proposal, updated))
        self.submit(agent, key=key, revision=saved["revision"], routine=routine, status=409)
        applied, _ = self.review("apply", receipt["draftId"], owner, {"revision": saved["revision"]})
        self.assertEqual(applied["plan"]["routines"], [updated])
        self.assertEqual(self.request("/api/v1/routines", token=agent)[0]["items"], [updated])
        self.assertEqual(self.request("/api/v1/planned-workout?date=2026-01-05", token=agent)[0]["routine"], updated)
        self.assertEqual(self.request("/api/routines", headers=owner)[0], applied["plan"])
        offline, _ = self.request("/api/offline-workouts?quick=1", headers={
            **owner, "HTTP_X_FITNESS_LOG_SET_SIDES": "1", "HTTP_X_FITNESS_LOG_SWAP_WRITES": "1",
        })
        self.assertEqual(offline["planRevision"], applied["plan"]["revision"])
        self.assertNotIn("routines", offline)
        replay, headers = self.submit(agent, key=key, revision=saved["revision"], routine=updated)
        self.assertEqual(replay, receipt)
        self.assertEqual(headers["Idempotency-Replayed"], "true")
        reset, _ = self.request("/api/routines", "PUT", payload={**applied["plan"], "routines": [routine]}, headers=owner)
        self.assertEqual(reset["routines"], [routine])

    def test_routine_intervals_survive_owner_approval_and_removal(self):
        _, agent = self.issue("interval-drafter", ("routines:draft", "routines:read"))
        owner = self.owner()
        routine = {"id": "test-intervals", "name": "Timed conditioning",
                   "exercises": [{"exerciseId": "oedb-1828", "sets": 3, "reps": 1}]}
        plan, _ = self.request("/api/routines", "PUT", headers=owner, payload={
            "revision": 0, "routines": [routine], "schedule": {"monday": routine["id"]},
            "dateOverrides": {"2027-01-03": routine["id"]}, "customExercises": [],
        })
        timing = {"workSeconds": 600, "restSeconds": 0}
        for invalid in (
            None, {}, {"workSeconds": 30}, {**timing, "extra": 1}, {**timing, "workSeconds": 0},
            {**timing, "workSeconds": 601}, {**timing, "workSeconds": True}, {**timing, "workSeconds": 30.0},
            {**timing, "restSeconds": -1}, {**timing, "restSeconds": 601}, {**timing, "restSeconds": "0"},
        ):
            with self.subTest(intervals=invalid):
                proposed = {**routine, "intervals": invalid}
                self.request("/api/routines", "PUT", 400, payload={**plan, "routines": [proposed]}, headers=owner)
                self.submit(agent, revision=plan["revision"], routine=proposed, status=400)
        self.assertEqual(self.request("/api/routines", headers=owner)[0], plan)

        proposed = {**routine, "intervals": timing}
        receipt, _ = self.submit(agent, revision=plan["revision"], routine=proposed)
        pending, _ = self.request("/api/routine-drafts", headers=owner)
        self.assertEqual(pending["items"][0]["routine"], proposed)
        self.assertEqual(self.request("/api/v1/routines", token=agent)[0]["items"], [routine])

        result, _ = self.review("apply", receipt["draftId"], owner, {"revision": plan["revision"]})
        approved = {**plan, "revision": plan["revision"] + 1, "routines": [proposed]}
        self.assertEqual(result["plan"], approved)
        self.assertEqual(self.request("/api/routines", headers=owner)[0], approved)
        self.assertEqual(self.request("/api/v1/routines", token=agent)[0]["items"], [proposed])
        self.assertNotIn("routines", self.request("/api/offline-workouts?quick=1", headers=owner)[0])

        removed, _ = self.request("/api/routines", "PUT", headers=owner, payload={**approved, "routines": [routine]})
        self.assertEqual(removed, {**approved, "revision": approved["revision"] + 1, "routines": [routine]})

    def test_owner_approval_is_the_only_operation_that_applies_a_draft(self):
        _, drafter = self.issue("drafter", ("routines:draft", "routines:read"))
        owner = self.owner()
        plan = self.app.routines.write({"revision": 0, "routines": [BEFORE, TAIL], "schedule": {"monday": BEFORE["id"]},
                                        "customExercises": []})
        key = str(uuid4())
        receipt, _ = self.submit(drafter, key=key, revision=1)
        draft = receipt["draftId"]
        self.assertEqual(receipt["reviewPath"], "/#routine-drafts")
        self.assertEqual(receipt["status"], "pending")
        self.assertEqual(self.app.routines.read(), plan)
        self.request("/api/routine-drafts", status=401, token=drafter)
        self.request(f"/api/routine-drafts/{draft}/apply", "POST", 401, token=drafter, payload={"revision": 1})
        self.review("apply", draft, {**owner, "HTTP_ORIGIN": "https://external.invalid"}, {"revision": 1}, 403)
        proposals, _ = self.request("/api/routine-drafts", headers=owner)
        item = proposals["items"][0]
        self.assertEqual(item["before"], BEFORE)
        self.assertEqual(item["routine"], AFTER)
        self.assertEqual(item["baseRevision"], proposals["revision"])
        self.assertEqual(item["status"], "pending")
        approved, _ = self.review("apply", draft, owner, {"revision": 1})
        self.assertEqual(approved["draft"]["status"], "applied")
        self.assertEqual(approved["plan"]["revision"], 2)
        self.assertEqual(approved["plan"]["routines"], [AFTER, TAIL])
        self.assertEqual(approved["plan"]["schedule"], {"monday": BEFORE["id"]})
        self.assertEqual(self.review("apply", draft, owner, {"revision": 1})[0], approved)
        same, headers = self.submit(drafter, key=key, revision=1)
        self.assertEqual(same, receipt)
        self.assertEqual(headers["Idempotency-Replayed"], "true")
        self.assertEqual(self.request("/api/routine-drafts", headers=owner)[0]["items"], [])
        self.review("dismiss", draft, owner, {}, 409)

    def test_stale_draft_cannot_override_manual_edit(self):
        _, drafter = self.issue("drafter", ("routines:draft", "routines:read"))
        owner = self.owner()
        self.app.routines.write({"revision": 0, "routines": [BEFORE], "schedule": {}, "customExercises": []})
        draft = self.submit(drafter, revision=1)[0]["draftId"]
        changed = {**BEFORE, "name": "Owner's manual edit"}
        self.app.routines.write({"revision": 1, "routines": [changed], "schedule": {"friday": BEFORE["id"]},
                                 "customExercises": []})
        self.review("apply", draft, owner, {"revision": 1}, 409)
        self.submit(drafter, revision=1, status=409)
        self.assertEqual(self.app.routines.read()["routines"], [changed])
        dismissed, _ = self.review("dismiss", draft, owner, {})
        self.assertEqual(dismissed["draft"]["status"], "dismissed")
        self.assertEqual(self.review("dismiss", draft, owner, {})[0], dismissed)
        self.review("apply", draft, owner, {"revision": 1}, 409)
        self.assertEqual(self.request("/api/routine-drafts", headers=owner)[0]["items"], [])

    def test_date_only_schedule_edit_invalidates_draft_and_fresh_approval_preserves_overrides(self):
        _, drafter = self.issue("drafter", ("routines:draft", "routines:read"))
        owner = self.owner()
        overrides = {"2027-01-03": BEFORE["id"], "2027-01-06": None}
        plan, _ = self.request("/api/routines", "PUT", payload={
            "revision": 0, "routines": [BEFORE, TAIL], "schedule": {"monday": BEFORE["id"]},
            "customExercises": [], "dateOverrides": overrides,
        }, headers=owner)
        stale = self.submit(drafter, revision=plan["revision"])[0]["draftId"]

        changed = {**overrides, "2027-01-09": TAIL["id"]}
        updated, _ = self.request("/api/routines", "PUT", payload={**plan, "dateOverrides": changed}, headers=owner)
        self.assertEqual(updated["revision"], plan["revision"] + 1)
        self.review("apply", stale, owner, {"revision": plan["revision"]}, 409)
        self.submit(drafter, revision=plan["revision"], status=409)
        self.assertEqual(self.request("/api/routines", headers=owner)[0], updated)

        agent_plan, _ = self.request("/api/v1/routines", token=drafter)
        self.assertEqual(agent_plan["revision"], updated["revision"])
        self.assertNotIn("dateOverrides", agent_plan)
        self.request("/api/v1/routine-drafts", "POST", 400, drafter, str(uuid4()), {
            "baseRevision": agent_plan["revision"], "routine": AFTER, "dateOverrides": {},
        })
        fresh = self.submit(drafter, revision=agent_plan["revision"])[0]["draftId"]
        approved, _ = self.review("apply", fresh, owner, {"revision": updated["revision"]})
        self.assertEqual(approved["plan"], {
            **updated, "revision": updated["revision"] + 1, "routines": [AFTER, TAIL],
        })
        self.assertEqual(self.request("/api/routines", headers=owner)[0]["dateOverrides"], changed)

    def test_program_only_edit_invalidates_draft_and_fresh_superset_preserves_program(self):
        _, drafter = self.issue("drafter", ("routines:draft", "routines:read"))
        owner = self.owner()
        program = {"id": "strength-block", "name": "Strength block",
                   "weeks": [{"monday": BEFORE["id"]}, {"wednesday": TAIL["id"]}]}
        plan, _ = self.request("/api/routines", "PUT", payload={
            "revision": 0, "routines": [BEFORE, TAIL], "schedule": {"monday": BEFORE["id"]},
            "customExercises": [], "dateOverrides": {"2027-01-03": None},
            "programs": [program], "activeProgram": {"programId": program["id"], "startDate": "2027-01-04"},
        }, headers=owner)
        stale = self.submit(drafter, revision=plan["revision"], routine=PAIRED)[0]["draftId"]

        changed = {**program, "weeks": [program["weeks"][0], {"friday": TAIL["id"]}]}
        updated, _ = self.request("/api/routines", "PUT", payload={**plan, "programs": [changed]}, headers=owner)
        self.assertEqual(updated, {**plan, "revision": plan["revision"] + 1, "programs": [changed]})
        self.review("apply", stale, owner, {"revision": plan["revision"]}, 409)
        self.submit(drafter, revision=plan["revision"], routine=PAIRED, status=409)

        agent_plan, _ = self.request("/api/v1/routines", token=drafter)
        self.assertEqual(agent_plan["revision"], updated["revision"])
        for field in ("programs", "activeProgram"):
            self.assertNotIn(field, agent_plan)
            self.request("/api/v1/routine-drafts", "POST", 400, drafter, str(uuid4()), {
                "baseRevision": updated["revision"], "routine": PAIRED, field: updated[field],
            })

        fresh = self.submit(drafter, revision=updated["revision"], routine=PAIRED)[0]["draftId"]
        self.assertEqual(self.request("/api/routines", headers=owner)[0], updated)
        approved, _ = self.review("apply", fresh, owner, {"revision": updated["revision"]})
        self.assertEqual(approved["draft"]["routine"], PAIRED)
        self.assertEqual(approved["plan"], {
            **updated, "revision": updated["revision"] + 1, "routines": [PAIRED, TAIL],
        })
        self.assertEqual(self.request("/api/v1/routines", token=drafter)[0]["items"], [PAIRED, TAIL])

    def test_rotation_edit_stales_draft_and_fresh_approval_preserves_completion_and_privacy(self):
        _, agent = self.issue("training-agent", ("routines:draft", "routines:read", "workouts:write", "workouts:read"))
        owner = self.owner()
        now = datetime.now(UTC)
        self.app.offline_workouts.clock = lambda: now
        today = self.app.offline_workouts.today()
        day = today.isoformat()
        rotation = {"id": "first-rotation", "startDate": day, "routineIds": [TAIL["id"], BEFORE["id"]]}
        plan, _ = self.request("/api/routines", "PUT", payload={
            "revision": 0, "routines": [BEFORE, TAIL], "schedule": {"monday": BEFORE["id"]},
            "customExercises": [], "rotation": rotation,
        }, headers=owner)
        stale = self.submit(agent, revision=plan["revision"])[0]["draftId"]

        changed = {**rotation, "id": "new-rotation", "routineIds": [BEFORE["id"], TAIL["id"]]}
        updated, _ = self.request("/api/routines", "PUT", payload={**plan, "rotation": changed}, headers=owner)
        self.assertEqual(updated, {**plan, "revision": plan["revision"] + 1, "rotation": changed})
        self.review("apply", stale, owner, {"revision": plan["revision"]}, 409)
        self.submit(agent, revision=plan["revision"], status=409)

        marker = {"rotationId": changed["id"], "ordinal": 0, "routineId": BEFORE["id"]}
        workout_set = {"reps": 6, "resistance": "bodyweight"}
        weekday = ALL_WORKOUT_DAYS[today.weekday()]
        record = {
            "rotationCompletion": marker, "workouts": {weekday: {"floor-push-up": [workout_set]}},
            "steps": 1234, "kneeNext": 4, "notes": "Owner-only recovery note.",
        }
        log, _ = self.request("/api/log", headers=owner)
        journal, _ = self.request("/api/log", "PUT", headers=owner, payload={**log, "records": {day: record}})
        self.assertEqual({field: journal["records"][day][field] for field in record}, record)
        self.request("/api/log", status=401, token=agent)
        self.request("/api/offline-workouts", status=401, token=agent)
        self.request("/api/routines", status=401, token=agent)
        self.request("/api/routines", "PUT", 401, token=agent, payload={**updated, "rotation": rotation})
        exercise = {**AFTER["exercises"][0], "kneeNext": 5}
        proposed = {"baseRevision": updated["revision"], "routine": AFTER}
        for field, rejected in (
            ("top-level rotation", {**proposed, "rotation": rotation}),
            ("nested rotation", {**proposed, "routine": {**AFTER, "rotation": rotation}}),
            ("nested symptom", {**proposed, "routine": {**AFTER, "exercises": [exercise, AFTER["exercises"][1]]}}),
        ):
            with self.subTest(field=field):
                self.request("/api/v1/routine-drafts", "POST", 400, agent, str(uuid4()), rejected)
        self.log_set(agent, str(uuid4()), status=400, payload={
            "date": day, "exerciseId": "floor-push-up", **workout_set,
            "rotationCompletion": {**marker, "routineId": TAIL["id"]},
        })
        self.assertEqual(self.request("/api/routines", headers=owner)[0], updated)

        fresh = self.submit(agent, revision=updated["revision"])[0]["draftId"]
        self.request(f"/api/routine-drafts/{fresh}/apply", "POST", 401, token=agent,
                     payload={"revision": updated["revision"]})
        approved, _ = self.review("apply", fresh, owner, {"revision": updated["revision"]})
        self.assertEqual(approved["plan"], {**updated, "revision": updated["revision"] + 1, "routines": [AFTER, TAIL]})
        self.assertEqual(self.request("/api/log", headers=owner)[0], journal)
        self.assertEqual(self.request("/api/offline-workouts", headers=owner)[0]["rotationProgress"], {
            "rotationId": changed["id"], "priorCount": 0, "completions": {day: marker},
        })

        agent_plan, _ = self.request("/api/v1/routines", token=agent)
        self.assertEqual(agent_plan, {"revision": approved["plan"]["revision"], "items": [AFTER, TAIL],
                                      "schedule": updated["schedule"], "nextOffset": None})
        progress, _ = self.request(f"/api/v1/progress/weekly?from={day}&weeks=1", token=agent)
        monday = (today - timedelta(days=today.weekday())).isoformat()
        self.assertEqual(progress, {"items": [{"weekStart": monday, "sessions": 1, "sets": 1,
                                               "reps": 6, "resistanceVolumeKg": 0.0}]})

    def test_final_exercise_cannot_start_a_superset(self):
        _, drafter = self.issue("drafter", ("routines:draft", "routines:read"))
        exercises = [AFTER["exercises"][0], {**AFTER["exercises"][1], "pairedWithNext": True}]
        self.submit(drafter, routine={**AFTER, "exercises": exercises}, status=400)
        self.assertEqual(self.request("/api/routine-drafts", headers=self.owner())[0]["items"], [])
        self.assertEqual(self.app.routines.read()["revision"], 0)

    def test_retries_replace_neither_existing_receipt_nor_owner_plan(self):
        _, reader = self.issue("reader", ("routines:read",))
        _, drafter = self.issue("drafter", ("routines:draft", "routines:read"))
        key = str(uuid4())
        self.submit(reader, key=key, status=403)
        self.submit(drafter, key=key, routine={**AFTER, "exercises": []}, status=400)
        bad = {**AFTER, "exercises": [{"exerciseId": "never-registered", "sets": 2, "reps": 8}]}
        self.submit(drafter, key=key, routine=bad, status=404)
        first, _ = self.submit(drafter, key=key)
        self.submit(drafter, key=key, routine={**AFTER, "name": "Changed"}, status=409)
        self.assertEqual(self.submit(drafter, key=key)[0], first)
        owner = self.owner()
        pending, _ = self.request("/api/routine-drafts?offset=0&limit=1", headers=owner)
        self.assertEqual(pending["revision"], 0)
        self.assertEqual(len(pending["items"]), 1)
        self.assertIsNone(pending["items"][0]["before"])
        self.assertEqual(self.app.routines.read()["routines"], [])
        self.review("apply", first["draftId"], {**owner, "HTTP_ORIGIN": ORIGIN}, {"revision": 0})
        self.assertEqual(self.app.routines.read()["routines"], [AFTER])

class DatedRoutineDraftTests(AgentContractCase):
    scopes = ("routines:draft", "routines:read", "workouts:read")

    def submit(self, agent, plan, day, *, routine=AFTER, key=None, status=201):
        return self.request("/api/v1/routine-drafts", "POST", status, agent, key or str(uuid4()), {
            "baseRevision": plan["revision"], "routine": routine, "scheduleDate": day,
        })

    def apply(self, draft, owner, plan, *, status=200):
        return self.request(f"/api/routine-drafts/{draft['draftId']}/apply", "POST", status, headers=owner,
                            payload={"revision": plan["revision"]})[0]

    def test_owner_reviews_occupied_date_and_applies_one_routine_and_override(self):
        _, agent = self.issue("calendar-drafter", self.scopes)
        _, other = self.issue("other-calendar-drafter", self.scopes)
        _, plan_only = self.issue("calendar-plan-only", ("routines:draft", "routines:read"))
        _, workout_only = self.issue("calendar-log-only", ("routines:draft", "workouts:read"))
        owner = self.owner()
        today = datetime.now(self.app.zone).date()
        target = today + timedelta(days=3)
        date_key = target.isoformat()
        weekday = ALL_WORKOUT_DAYS[target.weekday()]
        unrelated = (target + timedelta(days=7)).isoformat()
        plan = self.app.routines.write({"revision": 0, "routines": [BEFORE], "customExercises": [],
                                        "schedule": {weekday: BEFORE["id"]}, "dateOverrides": {unrelated: None}})
        journal = self.app.store.write({today.isoformat(): {"notes": "Private fixture note"}}, 0)
        proposed = {**AFTER, "id": "scheduled-new", "name": "New one-off routine"}
        key = str(uuid4())
        for token in (plan_only, workout_only):
            self.submit(token, plan, date_key, status=403)
        for value in (None, True, 20270101, {}, [date_key], "2024-02-30", "20240101", "1900-12-31",
                      (today - timedelta(days=1)).isoformat()):
            self.submit(agent, plan, value, status=400)
        receipt, _ = self.submit(agent, plan, date_key, routine=proposed, key=key)
        self.assertEqual(set(receipt), {"draftId", "status", "baseRevision", "reviewPath"})
        self.assertEqual(receipt["status"], "pending")
        self.submit(other, plan, date_key, routine=proposed, key=key, status=409)
        self.submit(agent, plan, unrelated, routine=proposed, key=key, status=409)
        pending = self.request("/api/routine-drafts", headers=owner)[0]["items"]
        self.assertEqual(pending[0]["scheduleChange"], {"date": date_key, "before": {
            "routineId": BEFORE["id"], "name": BEFORE["name"], "source": "weekly",
        }})
        self.assertEqual(self.app.routines.read(), plan)
        self.assertEqual(self.app.store.read(), journal)
        self.request(f"/api/routine-drafts/{receipt['draftId']}/apply", "POST", 401, token=agent,
                     payload={"revision": plan["revision"]})

        competing, _ = self.submit(agent, plan, date_key, routine=TAIL)
        saved = self.apply(receipt, owner, plan)["plan"]
        self.assertEqual(saved, {**plan, "revision": plan["revision"] + 1, "routines": [BEFORE, proposed],
                                 "dateOverrides": {unrelated: None, date_key: proposed["id"]}})
        self.assertEqual(self.app.store.read(), journal)
        self.apply(competing, owner, plan, status=409)
        self.assertEqual(self.app.routines.read(), saved)
        same, headers = self.submit(agent, plan, date_key, routine=proposed, key=key)
        self.assertEqual(same, receipt)
        self.assertEqual(headers["Idempotency-Replayed"], "true")
        self.submit(agent, saved, date_key, routine=proposed, status=409)

    def test_rotation_advancement_stales_a_dated_proposal_without_partial_writes(self):
        _, agent = self.issue("rotation-calendar-drafter", self.scopes)
        owner = self.owner()
        today = datetime.now(self.app.zone).date()
        target = (today + timedelta(days=2)).isoformat()
        rotation = {"id": "fixture-rotation", "startDate": today.isoformat(), "routineIds": [BEFORE["id"], TAIL["id"]]}
        plan = self.app.routines.write({"revision": 0, "routines": [BEFORE, TAIL], "customExercises": [],
                                        "schedule": {}, "rotation": rotation})
        receipt, _ = self.submit(agent, plan, target)
        unrelated = self.app.store.write({"2024-01-03": {"notes": "Private diary note"}}, 0)
        before = self.request("/api/routine-drafts", headers=owner)[0]["items"][0]
        self.assertNotIn("scheduleStale", before)
        self.assertEqual(before["scheduleChange"]["before"], {
            "routineId": BEFORE["id"], "name": BEFORE["name"], "source": "rotation", "rotation": {"ordinal": 0, "completed": False},
        })
        advanced = self.request("/api/log", "PUT", payload={**unrelated, "records": {
            **unrelated["records"], today.isoformat(): {"rotationCompletion": {
                "rotationId": rotation["id"], "ordinal": 0, "routineId": BEFORE["id"],
            }},
        }}, headers=owner)[0]
        stale = self.request("/api/routine-drafts", headers=owner)[0]["items"][0]
        self.assertEqual(stale, {**before, "scheduleStale": True})
        self.apply(receipt, owner, plan, status=409)
        self.assertEqual(self.app.routines.read(), plan)
        self.assertEqual(self.app.store.read(), advanced)

    def test_dated_proposal_expiry_uses_reporting_date_and_keeps_original_receipt(self):
        _, agent = self.issue("calendar-drafter", self.scopes)
        owner = self.owner()
        plan = self.app.routines.read()
        key = str(uuid4())
        date_key = datetime.now(self.app.zone).date().isoformat()
        receipt, _ = self.submit(agent, plan, date_key, key=key)
        with patch("routine_drafts.datetime") as clock:
            clock.now.side_effect = lambda zone: datetime.now(zone) + timedelta(days=1)
            self.assertTrue(self.request("/api/routine-drafts", headers=owner)[0]["items"][0]["scheduleStale"])
            self.assertTrue(self.request(f"/api/routine-drafts/{receipt['draftId']}", headers=owner)[0]["item"]["scheduleStale"])
            self.apply(receipt, owner, plan, status=409)
            replay, headers = self.submit(agent, plan, date_key, key=key)
            self.assertEqual(replay, receipt)
            self.assertEqual(headers["Idempotency-Replayed"], "true")
        self.assertEqual(self.app.routines.read(), plan)

    def test_legacy_pending_record_and_fingerprint_survive_schema_upgrade(self):
        _, agent = self.issue("legacy-routine-proposal", ("routines:draft", "routines:read"))
        owner = self.owner()
        key = str(uuid4())
        path = "/api/v1/routine-drafts"
        before = self.request(path, "POST", 201, agent, key, {"baseRevision": 0, "routine": AFTER})[0]
        preview = self.request("/api/routine-drafts", headers=owner)[0]
        with closing(self.app.routines.connect()) as connection, connection:
            connection.execute("ALTER TABLE routine_drafts DROP COLUMN schedule_change")
        self.app = PortableApp({"FITNESSLOG_DB": str(self.database),
                               "FITNESSLOG_PASSWORD_FILE": str(self.directory / "owner-password")})
        self.assertEqual(self.request("/api/routine-drafts", headers=owner)[0], preview)
        replay, headers = self.request(path, "POST", 201, agent, key, {"baseRevision": 0, "routine": AFTER})
        self.assertEqual(replay, before)
        self.assertEqual(headers["Idempotency-Replayed"], "true")
        exact, headers = self.request(path, "POST", 201, agent, key, {"baseRevision": 0, "routine": AFTER},
                                      headers={"HTTP_PREFER": EXACT_REVIEW_LINK})
        self.assertEqual(exact, {**before, "reviewPath": f"/#routine-drafts/{before['draftId']}"})
        self.assertEqual(headers["Idempotency-Replayed"], "true")
        self.assertEqual(headers["Preference-Applied"], EXACT_REVIEW_LINK)
        self.assertEqual(self.apply(before, owner, {"revision": 0})["plan"]["routines"], [AFTER])
