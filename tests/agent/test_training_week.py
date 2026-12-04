"""Check the scoped training-week calendar and its deliberately small projection."""

from datetime import UTC, datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from test_agent_api import AgentContractCase, ORIGIN


PATH = "/api/v1/training-week"
SCOPES = ("routines:read", "workouts:read")
TODAY = "2024-06-05"
ROTATION = {"id": "fixture-rotation", "startDate": TODAY, "routineIds": ["first", "second"]}
FIRST = {"id": "first", "name": "Pull strength"}
SECOND = {"id": "second", "name": "Push strength"}
MARKER = {"rotationId": ROTATION["id"], "ordinal": 0, "routineId": FIRST["id"]}
PRIVATE_ID = "fixture-private-exercise"
PRIVATE_SETS = {"saturday": {PRIVATE_ID: [{"reps": 6, "resistance": "bodyweight", "setup": "Private rack"}]}}


class TrainingWeekTests(AgentContractCase):
    def setUp(self):
        super().setUp()
        self.app.agents.timezone = ZoneInfo("Pacific/Kiritimati")
        instant = datetime(2024, 6, 4, 12, 0, tzinfo=UTC)
        self.enterContext(patch("agent_api.datetime")).now.side_effect = lambda zone: instant.astimezone(zone)
        self.token_id, self.reader = self.issue("training-week", SCOPES)

    def test_calendar_keeps_recorded_days_separate_from_the_effective_schedule(self):
        plan = self.app.routines.write({
            "revision": 0,
            "routines": [{**routine, "exercises": [{"exerciseId": PRIVATE_ID, "sets": 2, "reps": 5}]}
                         for routine in (FIRST, SECOND)],
            "customExercises": [{"id": PRIVATE_ID, "name": "Private movement", "equipmentGroup": "full_gym",
                                 "difficulty": "advanced", "cue": "Private cue"}],
            "schedule": {"monday": SECOND["id"], "tuesday": FIRST["id"]},
            "dateOverrides": {"2024-05-27": FIRST["id"], "2024-06-07": SECOND["id"], "2024-06-08": None},
            "rotation": ROTATION,
            "programs": [{"id": "fixture-program", "name": "Private program", "weeks": [{"monday": FIRST["id"]}]}],
            "activeProgram": {"programId": "fixture-program", "startDate": "2024-06-10"},
        })
        journal = self.app.store.write({
            "2024-05-27": {"bike": 22, "health": {"steps": 2345}, "notes": "Private journal"},
            "2024-05-28": {"strength": False, "workouts": {"tuesday": {PRIVATE_ID: []}}},
            "2024-05-29": {"rotationCompletion": {**MARKER, "rotationId": "retired-rotation"}},
            "2024-06-03": {"workouts": PRIVATE_SETS, "notes": "Private journal", "weight": 86.3},
            "2024-06-04": {"strength": True},
            "2024-06-06": {"strength": True, "workouts": PRIVATE_SETS},
        }, 0)
        context = {"today": TODAY, "journalRevision": journal["revision"], "planRevision": plan["revision"]}

        def item(day, logged, status=None, routine=None):
            schedule = None if status is None else {"status": status, "routine": routine}
            return {"date": f"2024-06-{day:02d}", "logged": logged, "schedule": schedule}

        expected = {**context, "week": "2024-06-03", "items": [
            item(3, True), item(4, True), item(5, False, "scheduled", FIRST), item(6, False, "conditional"),
            item(7, False, "scheduled", SECOND), item(8, False, "skipped"), item(9, False, "conditional"),
        ]}
        with patch.object(self.app.agents, "training_snapshot", wraps=self.app.agents.training_snapshot) as snapshot:
            report, headers = self.request(PATH, token=self.reader)
            snapshot.assert_called_once_with()
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(report, expected)
        self.assertEqual(self.request(f"{PATH}?date=2024-06-09", token=self.reader)[0], expected)
        upcoming, _ = self.request("/api/v1/workout-schedule?days=5", token=self.reader)
        self.assertEqual([entry["schedule"] for entry in report["items"][2:]],
                         [{"status": entry["status"], "routine": entry["routine"]} for entry in upcoming["items"]])

        earlier, _ = self.request(f"{PATH}?date=2024-05-29", token=self.reader)
        self.assertEqual(earlier, {**context, "week": "2024-05-27", "items": [
            *({"date": f"2024-05-{day}", "logged": day == 29, "schedule": None} for day in range(27, 32)),
            item(1, False), item(2, False),
        ]})
        future, _ = self.request(f"{PATH}?date=2024-06-14", token=self.reader)
        self.assertEqual(future, {**context, "week": "2024-06-10", "items": [
            item(10, False, "scheduled", FIRST), *(item(day, False, "rest") for day in range(11, 17)),
        ]})

        completed = self.app.store.write({**journal["records"], TODAY: {"rotationCompletion": MARKER}}, journal["revision"])
        expected["items"][2] = item(5, True, "completed", FIRST)
        self.assertEqual(self.request(PATH, token=self.reader)[0], {**expected, "journalRevision": completed["revision"]})
        self.assertEqual(self.app.store.read(), completed)
        self.assertEqual(self.app.routines.read(), plan)

    def test_validated_bounds_and_scope(self):
        _, routines_only = self.issue("routine-reader", ("routines:read",))
        _, workout_only = self.issue("workout-reader", ("workouts:read",))
        owner = self.owner()
        for token in (routines_only, workout_only):
            self.request(PATH, status=403, token=token)
        self.request(PATH, status=401, headers={"HTTP_COOKIE": owner["HTTP_COOKIE"]})
        self.request(PATH, status=403, token=self.reader, headers={"HTTP_ORIGIN": ORIGIN})
        self.assertIsNone(self.request(PATH, "HEAD", token=self.reader)[0])
        self.assertEqual(self.request(PATH, "POST", 405, token=self.reader)[1]["Allow"], "GET, HEAD")

        for query in ("date=1900-12-31", "date=2024-02-31", "date=20240605", "date=", "date=%FF",
                      "date=2024-06-05&date=2024-06-05", "days=7", "includeCustom=true", "x" * 1025):
            with self.subTest(query=query):
                self.request(f"{PATH}?{query}", status=400, token=self.reader)
        first, _ = self.request(f"{PATH}?date=1901-01-01", token=self.reader)
        self.assertEqual(first["week"], "1900-12-31")
        self.assertEqual(first["items"], [{"date": f"1901-01-{day:02d}", "logged": False, "schedule": None}
                                           for day in range(1, 7)])
        last, _ = self.request(f"{PATH}?date=9999-12-31", token=self.reader)
        self.assertEqual(last["week"], "9999-12-27")
        self.assertEqual(last["items"], [{"date": f"9999-12-{day}", "logged": False,
                                          "schedule": {"status": "rest", "routine": None}} for day in range(27, 32)])
        self.assertTrue(self.app.agents.tokens.revoke(self.token_id))
        self.request(PATH, status=401, token=self.reader)
