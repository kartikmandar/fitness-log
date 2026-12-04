"""Check ordinal-specific routine targets across the owner and agent HTTP APIs."""

from datetime import datetime, timedelta
import json
from uuid import uuid4

from test_agent_api import AgentContractCase
from shared_server import ALL_WORKOUT_DAYS


OWNER_ROUTINES = "/api/routines"
AGENT_ROUTINES = "/api/v1/routines"
AGENT_DRAFTS = "/api/v1/routine-drafts"
OWNER_DRAFTS = "/api/routine-drafts"
DRAFT_SCOPES = ("routines:draft", "routines:read", "workouts:read")
SET_TARGETS_HEADER = {"HTTP_X_FITNESS_LOG_SET_TARGETS": "1"}
EXTERNAL_ZERO = {"resistance": "external-load", "load": 0, "unit": "kg"}
PRESS = {"exerciseId": "floor-push-up", "sets": 4, "reps": 10, "durationSeconds": 45,
         "targetResistance": {"resistance": "band-2"}}
BRIDGE = {"exerciseId": "glute-bridge", "sets": 2, "reps": 8}
OLD_ROUTINE = {"id": "fixture-weekly", "name": "Weekly fixture", "exercises": [BRIDGE]}


def routine_with_targets(targets):
    return {"id": "fixture-targets", "name": "Per-set fixture", "exercises": [
        {**PRESS, "setTargets": targets}, BRIDGE,
    ]}


class RoutineSetTargetTests(AgentContractCase):
    def save_plan(self, owner, routines, *, revision=0, schedule=None, custom_exercises=None, status=200, capable=True):
        headers = {**owner, **SET_TARGETS_HEADER} if capable else owner
        return self.request(OWNER_ROUTINES, "PUT", status, headers=headers, payload={
            "revision": revision, "routines": routines, "schedule": schedule or {},
            "customExercises": custom_exercises or [],
        })[0]

    def propose(self, agent, routine, *, revision=0, day=None, key=None, status=201):
        return self.request(AGENT_DRAFTS, "POST", status, token=agent, key=key or str(uuid4()), payload={
            "baseRevision": revision, "routine": routine, **({"scheduleDate": day} if day is not None else {}),
        })

    def test_owner_targets_normalize_ordinals_and_keep_exercise_defaults(self):
        owner = self.owner()
        original = self.save_plan(owner, [OLD_ROUTINE])
        targets = [{"setNumber": 4, "durationSeconds": 600}, {"setNumber": 2, "reps": 99},
                   {"setNumber": 1, "targetResistance": {**EXTERNAL_ZERO, "load": -0.0}}]
        expected = routine_with_targets([
            {"setNumber": 1, "targetResistance": EXTERNAL_ZERO}, targets[1], targets[0],
        ])
        saved = self.save_plan(owner, [OLD_ROUTINE, routine_with_targets(targets)], revision=original["revision"])
        self.assertEqual(saved, {**original, "revision": original["revision"] + 1, "routines": [OLD_ROUTINE, expected]})
        self.assertIs(type(saved["routines"][1]["exercises"][0]["setTargets"][0]["targetResistance"]["load"]), int)
        self.assertEqual(self.request(OWNER_ROUTINES, headers={**owner, **SET_TARGETS_HEADER})[0], saved)

        unchanged = self.save_plan(owner, [OLD_ROUTINE, expected], revision=saved["revision"])
        self.assertEqual(unchanged, saved)
        without_targets = {**expected, "exercises": [PRESS, BRIDGE]}
        removed = self.save_plan(owner, [OLD_ROUTINE, without_targets], revision=saved["revision"])
        self.assertEqual(removed, {**saved, "revision": saved["revision"] + 1, "routines": [OLD_ROUTINE, without_targets]})

    def test_legacy_owner_projection_and_reloads_protect_a_target_bearing_plan(self):
        owner = self.owner()
        capable_owner = {**owner, **SET_TARGETS_HEADER}
        targets = [{"setNumber": 2, "reps": 6, "targetResistance": EXTERNAL_ZERO}]
        detailed = routine_with_targets(targets)
        default = {**detailed, "exercises": [PRESS, BRIDGE]}
        self.save_plan(owner, [detailed], capable=False, status=400)
        self.assertEqual(self.request(OWNER_ROUTINES, headers=capable_owner)[0]["routines"], [])
        plain = self.save_plan(owner, [default], capable=False)
        self.assertEqual(plain["routines"], [default])
        saved = self.save_plan(owner, [detailed], revision=plain["revision"])

        projected, bare_headers = self.request(OWNER_ROUTINES, headers=owner)
        self.assertEqual(projected, {**saved, "routines": [default]})
        full, capable_headers = self.request(OWNER_ROUTINES, headers=capable_owner)
        self.assertEqual(full, saved)
        for headers, get_headers in ((owner, bare_headers), (capable_owner, capable_headers)):
            body, head_headers = self.request(OWNER_ROUTINES, "HEAD", headers=headers)
            self.assertIsNone(body)
            self.assertEqual(head_headers["Content-Length"], get_headers["Content-Length"])
        self.assertLess(int(bare_headers["Content-Length"]), int(capable_headers["Content-Length"]))

        for legacy_routine in (default, {**default, "name": "Ignored legacy edit"}, detailed):
            with self.subTest(legacy_routine=legacy_routine):
                problem = self.save_plan(owner, [legacy_routine], revision=saved["revision"], capable=False, status=409)
                self.assertRegex(problem["error"], r"(?i)reload|reopen|refresh")
        self.save_plan(owner, [default], revision=plain["revision"], capable=False, status=409)
        self.assertEqual(self.request(OWNER_ROUTINES, headers=capable_owner)[0], saved)
        cleared = self.save_plan(owner, [default], revision=saved["revision"])
        self.assertEqual(cleared, {**saved, "revision": saved["revision"] + 1, "routines": [default]})
        legacy_edit = {**default, "name": "Accepted legacy edit"}
        self.assertEqual(self.save_plan(owner, [legacy_edit], revision=cleared["revision"], capable=False), {
            **cleared, "revision": cleared["revision"] + 1, "routines": [legacy_edit],
        })

    def test_bad_target_arrays_and_rows_do_not_change_either_store(self):
        owner = self.owner()
        _, agent = self.issue("set-target-validator", DRAFT_SCOPES)
        original = self.save_plan(owner, [OLD_ROUTINE])
        initial_log = self.request("/api/log", headers=owner)[0]
        row = {"setNumber": 1, "reps": 8}
        invalid_arrays = (None, {}, "targets", True, [], [None], ["row"], [row] * 9,
                          [row, {**row, "durationSeconds": 1}])
        invalid_rows = (
            {}, {"reps": 8}, {"setNumber": 1}, {**row, "extra": 1}, {**row, "restSeconds": 10},
            *({**row, "setNumber": value} for value in (None, False, 0, -1, 5, 9, 1.0, "1")),
            *({**row, "reps": value} for value in (None, True, 0, 100, 8.0, "8")),
            *({**row, "durationSeconds": value} for value in (None, False, 0, 601, 1.0, "1")),
            *({**row, "targetResistance": value} for value in (
                None, {}, {"resistance": "band-6"}, {"resistance": "bodyweight", "load": 0},
                {"resistance": "external-load", "load": 0}, {**EXTERNAL_ZERO, "load": True},
                {**EXTERNAL_ZERO, "load": -0.01}, {**EXTERNAL_ZERO, "load": 2500.01},
                {**EXTERNAL_ZERO, "load": 5.555}, {**EXTERNAL_ZERO, "unit": "g"},
            )),
        )
        for targets in (*invalid_arrays, *([item] for item in invalid_rows)):
            with self.subTest(targets=targets):
                routine = routine_with_targets(targets)
                self.save_plan(owner, [OLD_ROUTINE, routine], revision=original["revision"], status=400)
                self.propose(agent, routine, revision=original["revision"], status=400)
        excessive = routine_with_targets([{"setNumber": number, "reps": 1} for number in range(1, 10)])
        excessive["exercises"][0]["sets"] = 8
        self.save_plan(owner, [excessive], revision=original["revision"], status=400)
        self.propose(agent, excessive, revision=original["revision"], status=400)
        self.assertEqual(self.request(OWNER_ROUTINES, headers=owner)[0], original)
        self.assertEqual(self.request(OWNER_DRAFTS, headers=owner)[0]["items"], [])
        self.assertEqual(self.request("/api/log", headers=owner)[0], initial_log)

    def test_dated_draft_approval_and_equivalent_retry_keep_targets_without_logging(self):
        owner = self.owner()
        _, agent = self.issue("set-target-drafter", DRAFT_SCOPES)
        _, draft_only = self.issue("set-target-draft-only", ("routines:draft",))
        _, draft_without_calendar = self.issue("set-target-no-calendar", ("routines:draft", "routines:read"))
        day = datetime.now(self.app.zone).date() + timedelta(days=2)
        fresh_date = day.isoformat()
        schedule = {ALL_WORKOUT_DAYS[day.weekday()]: OLD_ROUTINE["id"]}
        plan = self.save_plan(owner, [OLD_ROUTINE], schedule=schedule)
        initial_log = self.request("/api/log", headers=owner)[0]
        first = {"setNumber": 1, "reps": 8, "durationSeconds": 1, "targetResistance": EXTERNAL_ZERO}
        third = {"setNumber": 3, "targetResistance": {"resistance": "band-5"}}
        proposal = routine_with_targets([third, {**first, "targetResistance": {**EXTERNAL_ZERO, "load": 0.0}}])
        expected = routine_with_targets([first, third])
        key = str(uuid4())
        self.propose(draft_only, proposal, revision=plan["revision"], day=fresh_date, key=key, status=403)
        self.propose(draft_without_calendar, proposal, revision=plan["revision"], day=fresh_date, key=key, status=403)
        draft, _ = self.propose(agent, proposal, revision=plan["revision"], day=fresh_date, key=key)
        review = f"{OWNER_DRAFTS}/{draft['draftId']}"
        approved_path = f"{review}/apply"
        pending = self.request(review, headers=owner)[0]["item"]
        self.assertEqual(pending["status"], "pending")
        self.assertEqual(pending["routine"], expected)
        self.assertEqual(pending["scheduleChange"], {"date": fresh_date, "before": {
            "source": "weekly", "routineId": OLD_ROUTINE["id"], "name": OLD_ROUTINE["name"],
        }})
        self.assertEqual(self.request(AGENT_ROUTINES, token=agent)[0]["items"], [OLD_ROUTINE])
        self.request(approved_path, "POST", 401, token=agent, payload={"revision": plan["revision"]})
        blocked, _ = self.request(approved_path, "POST", 409, headers=owner, payload={"revision": plan["revision"]})
        self.assertIn("Reload Fitness Log", blocked["error"])
        self.assertEqual(self.request(review, headers=owner)[0]["item"]["status"], "pending")
        approved, _ = self.request(approved_path, "POST", headers={**owner, **SET_TARGETS_HEADER},
                                   payload={"revision": plan["revision"]})
        self.assertEqual(approved["draft"]["status"], "applied")
        self.assertEqual(approved["plan"], {**plan, "revision": plan["revision"] + 1,
                                           "routines": [OLD_ROUTINE, expected], "dateOverrides": {fresh_date: expected["id"]}})
        replay, headers = self.propose(agent, expected, revision=plan["revision"], day=fresh_date, key=key)
        self.assertEqual((replay, headers["Idempotency-Replayed"]), (draft, "true"))
        changed = routine_with_targets([{**first, "reps": 9}, third])
        self.propose(agent, changed, revision=plan["revision"], day=fresh_date, key=key, status=409)
        self.assertEqual(self.request(AGENT_ROUTINES, token=agent)[0]["items"], [OLD_ROUTINE, expected])
        planned = self.request(f"/api/v1/planned-workout?date={fresh_date}", token=agent)[0]
        self.assertEqual((planned["routine"], planned["source"], planned["planRevision"]),
                         (expected, "override", approved["plan"]["revision"]))
        self.assertEqual(self.request("/api/log", headers=owner)[0], initial_log)

        rename = {**OLD_ROUTINE, "name": "Renamed routine"}
        ordinary, _ = self.propose(agent, rename, revision=approved["plan"]["revision"])
        ordinary_apply = f"{OWNER_DRAFTS}/{ordinary['draftId']}/apply"
        ordinary_result, _ = self.request(ordinary_apply, "POST", headers=owner,
                                          payload={"revision": ordinary["baseRevision"]})
        without_targets = {**expected, "exercises": [PRESS, BRIDGE]}
        self.assertEqual(ordinary_result["plan"]["routines"], [rename, without_targets])
        self.assertEqual(self.request(AGENT_ROUTINES, token=agent)[0]["items"], [rename, expected])

        clearing, _ = self.propose(agent, without_targets, revision=ordinary_result["plan"]["revision"])
        clearing_path = f"{OWNER_DRAFTS}/{clearing['draftId']}/apply"
        clearing_revision = {"revision": clearing["baseRevision"]}
        blocked, _ = self.request(clearing_path, "POST", 409, headers=owner, payload=clearing_revision)
        self.assertIn("Reload Fitness Log", blocked["error"])
        self.assertEqual(self.request(AGENT_ROUTINES, token=agent)[0]["items"], [rename, expected])
        cleared, _ = self.request(clearing_path, "POST", headers={**owner, **SET_TARGETS_HEADER}, payload=clearing_revision)
        self.assertEqual(cleared["plan"]["routines"], [rename, without_targets])
        self.assertEqual(self.request("/api/log", headers=owner)[0], initial_log)

    def test_large_valid_drafts_and_routine_pages_fit_their_wire_limits(self):
        owner = self.owner()
        _, agent = self.issue("large-set-target-drafter", DRAFT_SCOPES)
        exercise_ids = [f"fixture-exercise-{index:02d}".ljust(48, "x") for index in range(16)]
        custom = [{"id": exercise_id, "name": "Fixture movement", "equipmentGroup": "full_gym", "difficulty": "beginner"}
                  for exercise_id in exercise_ids]
        targets = [{"setNumber": number, "reps": 99, "durationSeconds": 600,
                    "targetResistance": {"resistance": "external-load", "load": 2499.99, "unit": "kg"}}
                   for number in range(1, 9)]
        exercises = [{"exerciseId": exercise_id, "sets": 8, "reps": 99, "setTargets": targets}
                     for exercise_id in exercise_ids]
        routines = [{"id": f"fixture-targets-{index:02d}", "name": "🏋" * 80, "exercises": exercises}
                    for index in range(50)]
        plan = self.save_plan(owner, routines, custom_exercises=custom)
        proposal = {**routines[0], "id": "fixture-large-draft"}
        draft_body = {"baseRevision": plan["revision"], "routine": proposal}
        self.assertGreater(len(json.dumps(draft_body).encode()), 4096)
        self.propose(agent, proposal, revision=plan["revision"])

        default, default_headers = self.request(AGENT_ROUTINES, token=agent)
        self.assertLess(default["nextOffset"], 20)
        self.assertLessEqual(int(default_headers["Content-Length"]), 256 * 1024)
        collected = []
        offset = 0
        while offset < len(routines):
            page, headers = self.request(f"{AGENT_ROUTINES}?offset={offset}&limit=50", token=agent)
            self.assertLessEqual(int(headers["Content-Length"]), 256 * 1024)
            self.assertEqual(page["revision"], plan["revision"])
            self.assertTrue(page["items"])
            collected.extend(page["items"])
            offset += len(page["items"])
            self.assertEqual(page["nextOffset"], offset if offset < len(routines) else None)
        self.assertEqual(collected, routines)
