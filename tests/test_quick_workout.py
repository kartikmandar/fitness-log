"""Verify owner workout metadata across the journal's write paths."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from urllib.parse import urlencode, urlsplit
from uuid import uuid4
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from portable import PortableApp


NOW = datetime(2024, 3, 4, 12, tzinfo=UTC)
DAY = NOW.date().isoformat()
LOG = "/api/log"
OFFLINE = "/api/offline-workouts"
AGENT_SETS = "/api/v1/workout-sets"
PUSH_UP = "floor-push-up"
BRIDGE = "glute-bridge"
UNRELATED = "kickstand-hip-hinge"
LABEL = "Owner-only quick workout label"
EXERCISES = [{"exerciseId": BRIDGE, "name": "Private glute bridge"}, {"exerciseId": PUSH_UP, "name": LABEL}]
QUICK = {"slot": "monday", "exercises": EXERCISES}
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def sets(reps):
    return [{"reps": reps, "resistance": "bodyweight"}]


def renamed_quick(name):
    return {**QUICK, "exercises": [EXERCISES[0], {**EXERCISES[1], "name": name}]}


class QuickWorkoutTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        password_file = self.directory / "fixture-password"
        password = "synthetic-quick-workout-test-password"
        password_file.write_text(password, encoding="ascii")
        self.app = PortableApp({
            "FITNESSLOG_DB": str(self.directory / "fixture.sqlite3"),
            "FITNESSLOG_PASSWORD_FILE": str(password_file),
            "FITNESSLOG_TIMEZONE": "UTC",
        })
        self.app.offline_workouts.clock = lambda: NOW
        self.cookie = ""
        _, response = self.request("/login", method="POST", expected=303, form={"password": password})
        self.cookie = response["headers"]["Set-Cookie"].split(";", 1)[0]

    def request(self, target, *, method="GET", data=None, expected=200, token=None, form=None):
        parts = urlsplit(target)
        env = {}
        setup_testing_defaults(env)
        body = json.dumps(data).encode() if data is not None else b""
        content_type = "application/json"
        if form is not None:
            body = urlencode(form).encode()
            content_type = "application/x-www-form-urlencoded"
        env.update(PATH_INFO=parts.path, QUERY_STRING=parts.query, REQUEST_METHOD=method,
                   HTTP_HOST="127.0.0.1:8780", CONTENT_TYPE=content_type, CONTENT_LENGTH=str(len(body)))
        env["wsgi.input"] = BytesIO(body)
        if token:
            env["HTTP_AUTHORIZATION"] = f"Bearer {token}"
            env["HTTP_IDEMPOTENCY_KEY"] = str(uuid4())
        else:
            env.update(HTTP_ORIGIN="http://127.0.0.1:8780", HTTP_COOKIE=self.cookie)
        response = {}

        def capture(line, headers):
            response.update(status=int(line.split()[0]), headers=dict(headers))

        result = b"".join(self.app(env, capture))
        self.assertIn(response["status"], (expected,) if isinstance(expected, int) else expected, result)
        return (json.loads(result) if result else None), response

    def write_log(self, entry, revision=0, expected=200):
        result, response = self.request(LOG, method="PUT", data={"revision": revision, "records": {DAY: entry}},
                                        expected=expected)
        return result, response["status"]

    def offline_patch(self, baseline, workouts, **fields):
        snapshot, _ = self.request(OFFLINE)
        return {"installation": snapshot["installation"], "timezone": snapshot["timezone"], "date": DAY,
                "baseline": baseline, "workouts": workouts, **fields}

    def test_owner_roundtrips_ordered_unicode_snapshot_and_validates_references(self):
        workouts = {"monday": {PUSH_UP: sets(8), BRIDGE: sets(6)}, "tuesday": {UNRELATED: sets(4)}}
        name = "🏋" * 80
        supplied = {**QUICK, "exercises": [{**EXERCISES[0], "name": f" {name}\t"}, EXERCISES[1]]}
        canonical = {**QUICK, "exercises": [{**EXERCISES[0], "name": name}, EXERCISES[1]]}
        saved, _ = self.write_log({"workouts": workouts, "quickWorkout": supplied})
        self.assertEqual(saved["records"][DAY]["quickWorkout"], canonical)
        self.assertEqual(self.request(LOG)[0], saved)

        bad_snapshots = (
            None, [], {}, {**QUICK, "extra": True}, {**QUICK, "slot": "tuesday"}, {**QUICK, "slot": "Monday"},
            {**QUICK, "exercises": []}, {**QUICK, "exercises": [EXERCISES[0], EXERCISES[0]]},
            {**QUICK, "exercises": [{"exerciseId": UNRELATED, "name": "Only in another slot"}]},
            *({**QUICK, "exercises": [{**EXERCISES[0], "name": value}]} for value in ("", "\t ", name + "🏋", 7)),
            {**QUICK, "exercises": [{**EXERCISES[0], "exerciseId": "Invalid ID"}]},
            {**QUICK, "exercises": [{**EXERCISES[0], "extra": 1}]},
            {**QUICK, "exercises": [{"exerciseId": f"fixture-{index}", "name": "Fixture"} for index in range(17)]},
        )
        for marker in bad_snapshots:
            with self.subTest(marker=marker):
                self.write_log({"workouts": workouts, "quickWorkout": marker}, saved["revision"], expected=400)
        after_deleting_sets = {**workouts, "monday": {PUSH_UP: sets(8), BRIDGE: []}}
        self.write_log({"workouts": after_deleting_sets, "quickWorkout": canonical}, saved["revision"], expected=400)
        self.assertEqual(self.request(LOG)[0], saved)

        pruned = {**canonical, "exercises": [EXERCISES[1]]}
        updated, _ = self.write_log({"workouts": after_deleting_sets, "quickWorkout": pruned}, saved["revision"])
        self.assertEqual(updated["records"][DAY]["quickWorkout"], pruned)
        self.assertEqual(updated["records"][DAY]["workouts"]["monday"], {PUSH_UP: sets(8)})

    def test_competing_owner_writes_commit_one_snapshot_and_its_sets(self):
        ready = Barrier(2, timeout=5)

        def save(reps):
            entry = {
                "workouts": {"monday": {PUSH_UP: sets(reps)}},
                "quickWorkout": {"slot": "monday", "exercises": [{"exerciseId": PUSH_UP, "name": f"Fixture {reps}"}]},
            }
            ready.wait()
            result, status = self.write_log(entry, expected=(200, 409))
            return entry, result, status

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(save, (7, 9)))
        self.assertCountEqual([status for _, _, status in results], [200, 409])
        expected, winner, _ = next(reply for reply in results if reply[2] == 200)
        self.assertEqual(winner["revision"], 1)
        self.assertEqual(winner["records"][DAY]["quickWorkout"], expected["quickWorkout"])
        self.assertEqual(winner["records"][DAY]["workouts"], expected["workouts"])
        self.assertEqual(self.request(LOG)[0], winner)

    def test_offline_edits_prune_snapshot_atomically_and_preserve_unrelated_sets(self):
        workouts = {"monday": {PUSH_UP: sets(8), BRIDGE: sets(6), UNRELATED: sets(4)}, "tuesday": {BRIDGE: sets(7)}}
        saved, _ = self.write_log({"workouts": workouts, "quickWorkout": QUICK, "notes": "Keep this entry"})
        snapshot, _ = self.request(OFFLINE)
        self.assertNotIn("quickWorkout", json.dumps(snapshot))
        self.assertEqual(snapshot["workouts"][DAY], workouts)
        partial = {**workouts, "monday": {PUSH_UP: sets(8), UNRELATED: sets(4)}}
        replay = {"installation": snapshot["installation"], "timezone": snapshot["timezone"], "date": DAY,
                  "baseline": workouts, "workouts": partial}
        self.request(OFFLINE, method="PUT", data={**replay, "quickWorkout": QUICK}, expected=400)
        self.assertEqual(self.request(LOG)[0], saved)

        first, _ = self.request(OFFLINE, method="PUT", data=replay)
        self.assertEqual(first, {"date": DAY, "revision": saved["revision"] + 1, "workouts": partial})
        partially_pruned, _ = self.request(LOG)
        self.assertEqual(partially_pruned["records"][DAY]["quickWorkout"], {**QUICK, "exercises": [EXERCISES[1]]})
        self.assertEqual(partially_pruned["records"][DAY]["workouts"], partial)

        final = {**partial, "monday": {UNRELATED: sets(4)}}
        self.request(OFFLINE, method="PUT", data={**replay, "workouts": final}, expected=409)
        self.assertEqual(self.request(LOG)[0], partially_pruned)

        last_replay = {**replay, "baseline": partial, "workouts": final}
        second, _ = self.request(OFFLINE, method="PUT", data=last_replay)
        self.assertEqual(second, {"date": DAY, "revision": first["revision"] + 1, "workouts": final})
        self.assertEqual(self.request(OFFLINE, method="PUT", data=last_replay)[0], second)
        entry = self.request(LOG)[0]["records"][DAY]
        self.assertNotIn("quickWorkout", entry)
        self.assertEqual(entry["workouts"], final)
        self.assertEqual(entry["notes"], "Keep this entry")

    def test_offline_quick_projection_is_opt_in_and_bounded_by_snapshot_dates(self):
        today = NOW.date()
        dates = [today - timedelta(days=age) for age in (0, 55, 56, -1)]
        records = {}
        expected_quick = {}
        for day in dates:
            slot = WEEKDAYS[day.weekday()]
            quick = {"slot": slot, "exercises": [EXERCISES[1]]}
            records[day.isoformat()] = {"workouts": {slot: {PUSH_UP: sets(8)}}, "quickWorkout": quick}
            if day in dates[:2]:
                expected_quick[day.isoformat()] = quick
        older_client_date = (today - timedelta(days=2)).isoformat()
        records[older_client_date] = {"workouts": {"saturday": {PUSH_UP: sets(6)}}}
        self.request(LOG, method="PUT", data={"revision": 0, "records": {older_client_date: records[older_client_date]}})
        old_snapshot, _ = self.request(OFFLINE)
        self.assertEqual(self.request(f"{OFFLINE}?quick=1")[0], {
            **old_snapshot, "quickWorkouts": {}, "favoriteExerciseIds": [],
        })

        self.request(LOG, method="PUT", data={"revision": 1, "records": records})
        plain, plain_get = self.request(OFFLINE)
        projected, quick_get = self.request(f"{OFFLINE}?quick=1")
        self.assertNotIn("quickWorkouts", plain)
        self.assertEqual(plain["firstDate"], dates[1].isoformat())
        self.assertEqual(set(plain["workouts"]), {*expected_quick, older_client_date})
        self.assertEqual(projected, {**plain, "quickWorkouts": expected_quick, "favoriteExerciseIds": []})
        for path, get in ((OFFLINE, plain_get), (f"{OFFLINE}?quick=1", quick_get)):
            body, head = self.request(path, method="HEAD")
            self.assertIsNone(body)
            self.assertEqual(head["headers"]["Content-Length"], get["headers"]["Content-Length"])

        for suffix in ("?quick", "?quick=", "?quick=0", "?quick=true", "?quick=1&quick=1", "?quick=1&other=1"):
            with self.subTest(suffix=suffix):
                self.request(OFFLINE + suffix, expected=400)
                self.request(OFFLINE + suffix, method="HEAD", expected=400)
        patch = self.offline_patch({}, {}, quickBaseline=None, quickWorkout=None)
        self.request(f"{OFFLINE}?quick=1", method="PUT", data=patch, expected=400)

    def test_offline_quick_metadata_only_creation_removal_and_exact_target_retry(self):
        workouts = {"monday": {PUSH_UP: sets(8), BRIDGE: sets(6)}}
        seeded, _ = self.write_log({"workouts": workouts, "notes": "Keep this entry"})
        no_change = self.offline_patch(workouts, workouts, quickBaseline=None, quickWorkout=None)
        self.assertEqual(self.request(OFFLINE, method="PUT", data=no_change)[0], {
            "date": DAY, "revision": seeded["revision"], "workouts": workouts, "quickWorkout": None,
        })
        create = {**no_change, "quickWorkout": renamed_quick(f"  {LABEL}\t")}
        created, _ = self.request(OFFLINE, method="PUT", data=create)
        self.assertEqual(created, {"date": DAY, "revision": seeded["revision"] + 1, "workouts": workouts,
                                   "quickWorkout": QUICK})
        self.assertEqual(self.request(OFFLINE, method="PUT", data=create)[0], created)
        self.assertEqual(self.request(f"{OFFLINE}?quick=1")[0]["quickWorkouts"], {DAY: QUICK})

        remove = {**create, "quickBaseline": QUICK, "quickWorkout": None}
        self.request(OFFLINE, method="PUT", data={**remove, "quickBaseline": None}, expected=409)
        self.assertEqual(self.request(LOG)[0]["records"][DAY]["quickWorkout"], QUICK)
        removed, _ = self.request(OFFLINE, method="PUT", data=remove)
        self.assertEqual(removed, {"date": DAY, "revision": created["revision"] + 1, "workouts": workouts,
                                   "quickWorkout": None})
        self.assertEqual(self.request(OFFLINE, method="PUT", data=remove)[0], removed)
        self.assertEqual(self.request(f"{OFFLINE}?quick=1")[0]["quickWorkouts"], {})
        self.assertEqual(self.request(LOG)[0], {**seeded, "revision": removed["revision"]})

    def test_offline_quick_pair_requires_exact_shape_and_matching_workout_references(self):
        other_slot = {"tuesday": {UNRELATED: sets(4)}}
        baseline = {"monday": {PUSH_UP: sets(8)}, **other_slot}
        target = {"monday": {BRIDGE: sets(6)}, **other_slot}
        quick_base = {"slot": "monday", "exercises": [EXERCISES[1]]}
        quick_target = {"slot": "monday", "exercises": [EXERCISES[0]]}
        wrong_day = {"slot": "tuesday", "exercises": [{"exerciseId": UNRELATED, "name": "Wrong day"}]}
        saved, _ = self.write_log({"workouts": baseline, "quickWorkout": quick_base})
        patch = self.offline_patch(baseline, target)
        invalid = (
            {"quickBaseline": None}, {"quickWorkout": None},
            {"quickBaseline": quick_target, "quickWorkout": quick_target},
            {"quickBaseline": quick_base, "quickWorkout": quick_base},
            {"quickBaseline": wrong_day, "quickWorkout": quick_target},
            {"quickBaseline": quick_base, "quickWorkout": wrong_day},
            {"quickBaseline": [], "quickWorkout": None},
            {"quickBaseline": quick_base, "quickWorkout": {}},
            {"quickBaseline": quick_base, "quickWorkout": quick_target,
             "rotationCompletion": {"rotationId": "test-rotation", "ordinal": 0, "routineId": "test-routine"}},
        )
        for fields in invalid:
            with self.subTest(fields=fields):
                self.request(OFFLINE, method="PUT", data={**patch, **fields}, expected=400)
        self.assertEqual(self.request(LOG)[0], saved)
        receipt, _ = self.request(OFFLINE, method="PUT", data={**patch, "quickBaseline": quick_base,
                                                              "quickWorkout": quick_target})
        self.assertEqual(receipt, {"date": DAY, "revision": saved["revision"] + 1, "workouts": target,
                                   "quickWorkout": quick_target})

    def test_offline_quick_pair_rejects_both_mixed_baseline_and_target_states(self):
        baseline = {"monday": {PUSH_UP: sets(8), BRIDGE: sets(6)}}
        target = {"monday": {PUSH_UP: sets(9), BRIDGE: sets(6)}}
        updated_quick = renamed_quick("Alternate tracking label")
        patch = self.offline_patch(baseline, target, quickBaseline=QUICK, quickWorkout=updated_quick)
        revision = 0
        for workouts, quick in ((baseline, updated_quick), (target, QUICK)):
            with self.subTest(workouts=workouts, quick=quick):
                mixed, _ = self.write_log({"workouts": workouts, "quickWorkout": quick}, revision)
                self.request(OFFLINE, method="PUT", data=patch, expected=409)
                self.assertEqual(self.request(LOG)[0], mixed)
                revision = mixed["revision"]

    def test_competing_offline_quick_edits_commit_one_sets_and_metadata_pair(self):
        baseline = {"monday": {PUSH_UP: sets(8), BRIDGE: sets(6)}}
        saved, _ = self.write_log({"workouts": baseline, "quickWorkout": QUICK})
        original = self.offline_patch(baseline, baseline, quickBaseline=QUICK, quickWorkout=QUICK)
        ready = Barrier(2, timeout=5)

        def replay(reps):
            patch = {**original, "workouts": {"monday": {PUSH_UP: sets(reps), BRIDGE: sets(6)}},
                     "quickWorkout": renamed_quick(f"Edited set of {reps}")}
            ready.wait()
            receipt, response = self.request(OFFLINE, method="PUT", data=patch, expected=(200, 409))
            return patch, receipt, response["status"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(replay, (7, 9)))
        self.assertCountEqual([status for _, _, status in results], [200, 409])
        winner, receipt, _ = next(reply for reply in results if reply[2] == 200)
        self.assertEqual(receipt, {"date": DAY, "revision": saved["revision"] + 1,
                                   "workouts": winner["workouts"], "quickWorkout": winner["quickWorkout"]})
        journal, _ = self.request(LOG)
        entry = journal["records"][DAY]
        self.assertEqual(journal["revision"], receipt["revision"])
        self.assertEqual((entry["workouts"], entry["quickWorkout"]), (winner["workouts"], winner["quickWorkout"]))
        self.assertEqual(self.request(OFFLINE, method="PUT", data=winner)[0], receipt)

    def test_owner_can_save_ordered_swap_slots_without_sets_and_clear_by_omission(self):
        substitutions = {f"retired-{index}": f"replacement-{index}" for index in reversed(range(16))}
        swaps = {"wednesday": substitutions, "friday": {"replacement-0": "a" * 48}}
        saved, _ = self.write_log({"exerciseSwaps": swaps})
        self.assertEqual(saved["revision"], 1)
        self.assertNotIn("workouts", saved["records"][DAY])
        readback, _ = self.request(LOG)
        for reply in (saved, readback):
            recorded = reply["records"][DAY]["exerciseSwaps"]
            self.assertEqual(recorded, swaps)
            self.assertEqual(list(recorded), ["friday", "wednesday"])
            self.assertEqual(list(recorded["wednesday"]), sorted(substitutions))

        self.write_log({}, revision=0, expected=409)
        self.assertEqual(self.request(LOG)[0], readback)
        cleared, _ = self.write_log({}, revision=saved["revision"])
        self.assertEqual(cleared, {"revision": 2, "records": {}})

    def test_owner_rejects_malformed_exercise_swap_maps_without_partial_write(self):
        saved, _ = self.write_log({"exerciseSwaps": {"monday": {PUSH_UP: BRIDGE}}, "notes": "Keep"})
        invalid = (
            None, [], {}, {"Monday": {PUSH_UP: BRIDGE}}, {"holiday": {PUSH_UP: BRIDGE}},
            {"monday": {}}, {"monday": []}, {"monday": None},
            *({"monday": {source: BRIDGE}} for source in ("", "a" * 49, "Az", "a_b", "-first", "1first")),
            *({"monday": {PUSH_UP: target}} for target in (None, True, [], "", "bench press", "a" * 49)),
            {"monday": {PUSH_UP: PUSH_UP}},
            {"monday": {PUSH_UP: BRIDGE, UNRELATED: BRIDGE}},
            {"monday": {PUSH_UP: BRIDGE, BRIDGE: UNRELATED}},
            {"monday": {PUSH_UP: BRIDGE, BRIDGE: UNRELATED, UNRELATED: PUSH_UP}},
            {"monday": {f"retired-{index}": f"replacement-{index}" for index in range(17)}},
        )
        for swaps in invalid:
            with self.subTest(swaps=swaps):
                self.write_log({"exerciseSwaps": swaps, "notes": "Do not save"}, saved["revision"], expected=400)
        self.assertEqual(self.request(LOG)[0], saved)

    def test_offline_swap_projection_and_old_device_write_preserve_planning_data(self):
        today = NOW.date()
        oldest, too_old, future = ((today - timedelta(days=age)).isoformat() for age in (55, 56, -1))
        original_swap = {"monday": {UNRELATED: BRIDGE}}
        latest_swap = {"monday": {"retired-source": PUSH_UP}}
        planning_swap = {"sunday": {"retired-source": "retired-replacement"}}
        workouts = {"monday": {PUSH_UP: sets(8), BRIDGE: sets(6)}}
        self.assertNotIn("exerciseSwaps", self.request(f"{OFFLINE}?quick=1")[0])
        records = {day: {"exerciseSwaps": planning_swap} for day in (oldest, too_old, future)}
        records[DAY] = {"workouts": workouts, "quickWorkout": QUICK, "exerciseSwaps": original_swap}
        seeded, _ = self.request(LOG, method="PUT", data={"revision": 0, "records": records})
        bare, _ = self.request(OFFLINE)
        self.assertNotIn("exerciseSwaps", bare)
        self.assertEqual(bare["workouts"], {DAY: workouts})
        self.assertEqual(self.request(f"{OFFLINE}?quick=1")[0], {
            **bare, "quickWorkouts": {DAY: QUICK}, "favoriteExerciseIds": [],
            "exerciseSwaps": {oldest: planning_swap, DAY: original_swap},
        })

        patch = self.offline_patch(workouts, {})
        self.request(OFFLINE, method="PUT", data={**patch, "exerciseSwaps": {}}, expected=400)
        self.assertEqual(self.request(LOG)[0], seeded)

        records[DAY] = {**records[DAY], "exerciseSwaps": latest_swap}
        updated, _ = self.request(LOG, method="PUT", data={"revision": seeded["revision"], "records": records})
        result, _ = self.request(OFFLINE, method="PUT", data=patch)
        self.assertEqual(result, {"date": DAY, "revision": updated["revision"] + 1, "workouts": {}})
        journal, _ = self.request(LOG)
        entry = journal["records"][DAY]
        self.assertEqual(entry["exerciseSwaps"], latest_swap)
        self.assertNotIn("workouts", entry)
        self.assertNotIn("quickWorkout", entry)
        offline, _ = self.request(f"{OFFLINE}?quick=1")
        self.assertEqual(offline["exerciseSwaps"], {oldest: planning_swap, DAY: latest_swap})
        self.assertEqual((offline["workouts"], offline["quickWorkouts"]), ({}, {}))

        restored, _ = self.request(LOG, method="PUT", data={"revision": journal["revision"], "records": records})
        paired_patch = self.offline_patch(workouts, {}, quickBaseline=QUICK, quickWorkout=None)
        result, _ = self.request(OFFLINE, method="PUT", data=paired_patch)
        self.assertEqual(result, {"date": DAY, "revision": restored["revision"] + 1, "workouts": {}, "quickWorkout": None})
        entry = self.request(LOG)[0]["records"][DAY]
        self.assertEqual(entry["exerciseSwaps"], latest_swap)
        self.assertNotIn("workouts", entry)
        self.assertNotIn("quickWorkout", entry)

    def test_scoped_agent_writes_preserve_snapshot_without_exposing_owner_labels(self):
        swaps = {"monday": {"private-retired-exercise": PUSH_UP}}
        self.write_log({"workouts": {"monday": {PUSH_UP: sets(8), BRIDGE: sets(6)}}, "quickWorkout": QUICK,
                        "exerciseSwaps": swaps})
        token_path = self.directory / "agent-token"
        self.app.agents.tokens.issue("fixture agent", ("workouts:write", "workouts:read"), 1, token_path)
        token = token_path.read_text(encoding="ascii").strip()
        self.request(LOG, token=token, expected=401)
        self.request(LOG, method="PUT", token=token, data={"revision": 1, "records": {}}, expected=401)
        location = {"date": DAY, "weekday": "monday", "exerciseId": PUSH_UP}
        lookup = f"{AGENT_SETS}/by-exercise?{urlencode(location)}"
        append = {"date": DAY, "exerciseId": PUSH_UP, **sets(5)[0]}
        self.request(AGENT_SETS, method="POST", token=token, data={**append, "quickWorkout": QUICK}, expected=400)
        appended, _ = self.request(AGENT_SETS, method="POST", token=token, data=append, expected=201)
        self.assertEqual(appended, {**location, **sets(5)[0], "setNumber": 2})
        owner_entry = self.request(LOG)[0]["records"][DAY]
        self.assertEqual(owner_entry["quickWorkout"], QUICK)
        self.assertEqual(owner_entry["exerciseSwaps"], swaps)

        before, _ = self.request(lookup, token=token)
        change = {**location, "setNumber": 1, "snapshot": before["snapshot"], "replacement": sets(9)[0]}
        corrected, _ = self.request(f"{AGENT_SETS}/corrections", method="POST", token=token, data=change)
        self.assertEqual(corrected, {**location, **sets(9)[0], "setNumber": 1})
        owner_entry = self.request(LOG)[0]["records"][DAY]
        self.assertEqual(owner_entry["quickWorkout"], QUICK)
        self.assertEqual(owner_entry["exerciseSwaps"], swaps)
        self.assertEqual(owner_entry["workouts"]["monday"][PUSH_UP], sets(9) + sets(5))

        after, _ = self.request(lookup, token=token)
        self.assertEqual(after["sets"], [corrected, appended])
        summary, _ = self.request(f"/api/v1/progress/weekly?from={DAY}&weeks=1", token=token)
        self.assertEqual(summary, {"items": [{"weekStart": DAY, "sessions": 1, "sets": 3, "reps": 20,
                                             "resistanceVolumeKg": 0}]})
        denied, _ = self.request(f"{OFFLINE}?quick=1", token=token, expected=401)
        agent_responses = json.dumps([appended, corrected, before, after, summary, denied])
        self.assertNotIn("quickWorkout", agent_responses)
        self.assertNotIn(LABEL, agent_responses)
        self.assertNotIn("exerciseSwaps", agent_responses)
        self.assertNotIn("private-retired-exercise", agent_responses)
