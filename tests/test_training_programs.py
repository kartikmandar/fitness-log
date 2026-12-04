"""Verify routine pairing and multi-week plans in a disposable journal."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlencode
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from portable import PortableApp
from routine_store import RoutineStore


PAIRED_ROUTINE = {
    "id": "strength", "name": "Strength", "exercises": [
        {"exerciseId": "floor-push-up", "sets": 3, "reps": 10, "pairedWithNext": True},
        {"exerciseId": "glute-bridge", "sets": 3, "reps": 12, "pairedWithNext": True},
        {"exerciseId": "dead-bug", "sets": 2, "reps": 8},
    ],
}
MOBILITY = {"id": "mobility", "name": "Mobility", "exercises": []}
PROGRAM = {
    "id": "two-weeks", "name": "Two weeks", "weeks": [
        {"monday": "strength", "saturday": "mobility"}, {"monday": "mobility"},
    ],
}
ACTIVATION = {"programId": PROGRAM["id"], "startDate": "2026-12-07"}
ROUTINES = {
    "revision": 0, "routines": [PAIRED_ROUTINE, MOBILITY],
    "schedule": {"thursday": "mobility"}, "customExercises": [],
}


class TrainingProgramTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "fixture.sqlite3"
        self.store = RoutineStore(self.path)
        self.assertEqual(self.store.read(), {"revision": 0, "routines": [], "schedule": {}, "customExercises": []})
        self.plan = self.store.write(ROUTINES)

    def test_round_trip_normalizes_false_pair_and_preserves_a_contiguous_chain(self):
        routines = deepcopy(ROUTINES["routines"])
        routines[0]["exercises"][-1]["pairedWithNext"] = False
        saved = self.store.write({**self.plan, "routines": routines, "programs": [PROGRAM], "activeProgram": ACTIVATION})
        self.assertEqual(saved, {**self.plan, "revision": 2, "programs": [PROGRAM], "activeProgram": ACTIVATION})
        self.assertEqual(RoutineStore(self.path).read(), saved)

    def test_pairing_rejects_non_booleans_unknown_fields_and_true_on_last_exercise(self):
        for index, value in ((0, 0), (0, "true"), (0, None), (2, True)):
            routines = deepcopy(ROUTINES["routines"])
            routines[0]["exercises"][index]["pairedWithNext"] = value
            with self.subTest(index=index, value=value), self.assertRaises(ValueError):
                self.store.write({**self.plan, "routines": routines})
        routines = deepcopy(ROUTINES["routines"])
        routines[0]["exercises"][0]["group"] = "expanded-pair"
        with self.assertRaises(ValueError):
            self.store.write({**self.plan, "routines": routines})
        self.assertEqual(self.store.read(), self.plan)

    def test_legacy_and_independent_omissions_preserve_metadata(self):
        saved = self.store.write({**self.plan, "programs": [PROGRAM], "activeProgram": ACTIVATION})
        legacy = {key: value for key, value in saved.items() if key not in ("programs", "activeProgram")}
        self.assertEqual(self.store.write(legacy), saved)

        updated = self.store.write({**legacy, "programs": [{**PROGRAM, "name": "Updated"}]})
        self.assertEqual(updated["activeProgram"], ACTIVATION)
        self.assertEqual(updated["programs"][0]["name"], "Updated")
        self.assertIsNone(self.store.write({**legacy, "schedule": {}}))

        without_activation = self.store.write({**legacy, "revision": updated["revision"], "activeProgram": None})
        self.assertNotIn("activeProgram", without_activation)
        self.assertEqual(without_activation["programs"], updated["programs"])
        self.assertEqual(without_activation, self.store.write({**without_activation, "activeProgram": None}))

    def test_deleted_routines_prune_program_assignments_without_removing_rest_weeks(self):
        overrides = {"2026-12-07": "strength", "2026-12-09": None}
        program = {**PROGRAM, "weeks": [{"monday": "strength"}, {}, *PROGRAM["weeks"]]}
        for use_explicit_programs in (False, True):
            with self.subTest(use_explicit_programs=use_explicit_programs):
                initial = self.store.write({**self.store.read(), "routines": ROUTINES["routines"],
                                            "programs": [program], "activeProgram": ACTIVATION,
                                            "dateOverrides": overrides})
                payload = {**initial, "routines": [MOBILITY]}
                if not use_explicit_programs:
                    del payload["programs"]
                result = self.store.write(payload)
                self.assertEqual(result["programs"], [{**program, "weeks": [
                    {}, {}, {"saturday": "mobility"}, PROGRAM["weeks"][1],
                ]}])
                self.assertEqual(result["activeProgram"], ACTIVATION)
                self.assertEqual(result["dateOverrides"], {"2026-12-09": None})

    def test_removed_active_program_clears_activation(self):
        other = {**PROGRAM, "id": "backup"}
        saved = self.store.write({**self.plan, "programs": [PROGRAM, other], "activeProgram": ACTIVATION})
        result = self.store.write({**saved, "programs": [other]})
        self.assertNotIn("activeProgram", result)
        self.assertEqual(result["programs"], [other])
        cleared = self.store.write({**result, "programs": []})
        self.assertNotIn("programs", cleared)
        self.assertNotIn("activeProgram", self.store.read())

    def test_program_structure_assignment_and_activation_validation(self):
        invalid_programs = (
            None, {}, [PROGRAM, PROGRAM], [{**PROGRAM, "id": "UPPERCASE"}], [{**PROGRAM, "name": " "}],
            [{**PROGRAM, "notes": "unknown field"}], [{**PROGRAM, "weeks": []}], [{**PROGRAM, "weeks": [{}] * 17}],
            [{**PROGRAM, "weeks": [[]]}], [{**PROGRAM, "weeks": [{"Monday": "strength"}]}],
            [{**PROGRAM, "weeks": [{"monday": None}]}], [{**PROGRAM, "weeks": [{"monday": "missing"}]}],
            [{**PROGRAM, "id": f"program-{index}"} for index in range(21)],
        )
        for programs in invalid_programs:
            with self.subTest(programs=programs), self.assertRaises(ValueError):
                self.store.write({**self.plan, "programs": programs})
        invalid_activations = (
            [], {}, {**ACTIVATION, "weeks": 2}, {**ACTIVATION, "programId": "missing"},
            {**ACTIVATION, "startDate": "1900-12-31"}, {**ACTIVATION, "startDate": "2026-12-7"},
            {**ACTIVATION, "startDate": "2026-02-29"}, {**ACTIVATION, "startDate": "2026-12-08"},
        )
        for activation in invalid_activations:
            with self.subTest(activation=activation), self.assertRaises(ValueError):
                self.store.write({**self.plan, "programs": [PROGRAM], "activeProgram": activation})
        self.assertEqual(self.store.read(), self.plan)

    def test_cannot_add_reference_to_deleted_routine_or_activate_deleted_program(self):
        saved = self.store.write({**self.plan, "programs": [PROGRAM], "activeProgram": ACTIVATION})
        reassigned = {**PROGRAM, "weeks": [{"tuesday": "strength"}]}
        with self.assertRaises(ValueError):
            self.store.write({**saved, "routines": [MOBILITY], "programs": [reassigned]})
        with self.assertRaises(ValueError):
            self.store.write({**saved, "programs": [], "activeProgram": {**ACTIVATION, "startDate": "2026-12-14"}})
        self.assertEqual(self.store.read(), saved)

    def test_inclusive_size_and_date_limits(self):
        programs = [{**PROGRAM, "id": f"program-{index}", "weeks": [{} for _ in range(16)]} for index in range(20)]
        early = {"programId": programs[0]["id"], "startDate": "1901-01-07"}
        saved = self.store.write({**self.plan, "programs": programs, "activeProgram": early})
        self.assertEqual(saved["programs"], programs)
        self.assertEqual(saved["activeProgram"], early)
        single_week = {**PROGRAM, "weeks": [{}]}
        late = {**ACTIVATION, "startDate": "9999-12-20"}
        saved = self.store.write({**saved, "programs": [single_week], "activeProgram": late})
        self.assertEqual(saved["activeProgram"], late)
        with self.assertRaises(ValueError):
            self.store.write({**saved, "activeProgram": {**late, "startDate": "9999-12-27"}})
        with self.assertRaises(ValueError):
            self.store.write({**saved, "programs": [PROGRAM]})
        self.assertEqual(self.store.read(), saved)

    def test_competing_program_changes_commit_atomically(self):
        saved = self.store.write({**self.plan, "programs": [PROGRAM]})
        payloads = [{**saved, "activeProgram": {**ACTIVATION, "startDate": start}}
                    for start in ("2026-12-07", "2026-12-14")]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.store.write, payloads))
        self.assertEqual(results.count(None), 1)
        winner = next(result for result in results if result is not None)
        self.assertEqual(self.store.read(), winner)
        self.assertEqual(winner["revision"], saved["revision"] + 1)


class TrainingProgramHTTPTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        password_file = directory / "synthetic-password"
        self.password = "fixture-program-owner-password"
        password_file.write_text(self.password, encoding="ascii")
        self.app = PortableApp({
            "FITNESSLOG_DB": str(directory / "fixture.sqlite3"),
            "FITNESSLOG_PASSWORD_FILE": str(password_file),
        })

    def request(self, path, status, *, method="GET", data=b"", content_type="application/json", cookie=""):
        env = {}
        setup_testing_defaults(env)
        env.update(PATH_INFO=path, REQUEST_METHOD=method, HTTP_HOST="127.0.0.1:8780",
                   HTTP_ORIGIN="http://127.0.0.1:8780", HTTP_COOKIE=cookie, CONTENT_TYPE=content_type)
        body = json.dumps(data).encode() if isinstance(data, dict) else data
        env.update(CONTENT_LENGTH=str(len(body)), **{"wsgi.input": BytesIO(body)})
        response = {}

        def start_response(line, headers):
            response.update(status=int(line.split()[0]), headers=dict(headers))

        encoded = b"".join(self.app(env, start_response))
        self.assertEqual(response["status"], status, encoded)
        return (json.loads(encoded) if encoded else None), response["headers"]

    def test_owner_routes_preserve_journal_and_apply_revision_and_validation(self):
        self.request("/api/routines", 401)
        _, login = self.request("/login", 303, method="POST", data=urlencode({"password": self.password}).encode(),
                                content_type="application/x-www-form-urlencoded")
        cookie = login["Set-Cookie"].split(";", 1)[0]
        journal = self.request("/api/log", 200, method="PUT", cookie=cookie, data={
            "revision": 0, "records": {"2026-12-07": {"workouts": {"monday": {
                "floor-push-up": [{"reps": 9, "resistance": "bodyweight"}],
            }}}},
        })[0]
        plan = {**ROUTINES, "programs": [PROGRAM], "activeProgram": ACTIVATION}
        saved = self.request("/api/routines", 200, method="PUT", cookie=cookie, data=plan)[0]
        self.assertEqual(saved, {**plan, "revision": 1})
        self.request("/api/routines", 409, method="PUT", cookie=cookie, data=plan)
        self.request("/api/routines", 400, method="PUT", cookie=cookie, data={
            **saved, "activeProgram": {**ACTIVATION, "startDate": "2026-12-08"},
        })
        self.assertEqual(self.request("/api/routines", 200, cookie=cookie)[0], saved)
        self.assertEqual(self.request("/api/log", 200, cookie=cookie)[0], journal)
