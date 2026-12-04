"""Verify the installed stdio adapter and real portable server share the workout log."""

import asyncio
from datetime import UTC, datetime
from http.cookiejar import CookieJar
import json
from pathlib import Path
import sys
import tempfile
from threading import Thread
import unittest
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener
from uuid import uuid4
from wsgiref.simple_server import WSGIRequestHandler, make_server

from mcp import Client, StdioServerParameters

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app"))
from portable import PortableApp
from shared_server import ALL_WORKOUT_DAYS, clean_records

FIXTURE_PASSWORD = "test-only synthetic owner password"
FIXTURE_SWAPS = {"monday": {"floor-push-up": "shallow-wall-push-up"}}
HISTORY_ALIAS = "openactivity-lib-1788127154785-e8w69v"
HISTORY_CANONICAL = "openbody-pull-up-band-assisted-3e8addc4e3"
HISTORY_CUSTOM = "history-fixture-custom"
HISTORY_ARCHIVED = "history-fixture-archived"


class SilentHandler(WSGIRequestHandler):
    def log_message(self, _format, *_args):
        pass


def adapter_client(origin, token):
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "fitness_log_mcp.server"],
        env={"FITNESSLOG_BASE_URL": origin, "FITNESSLOG_TOKEN_FILE": str(token)},
    )
    return Client(parameters, read_timeout_seconds=6)


class PortableAdapterTest(unittest.TestCase):
    def test_scoped_adapter_app_round_trip(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            password_file = directory / "fixture-password"
            password_file.touch(mode=0o600)
            password_file.write_text(FIXTURE_PASSWORD, encoding="utf-8")
            app = PortableApp({
                "FITNESSLOG_DB": str(directory / "fixture.sqlite3"),
                "FITNESSLOG_PASSWORD_FILE": str(password_file),
            })
            token = directory / "fixture-token"
            details = app.agents.tokens.issue("MCP integration fixture", (
                "catalog:read", "equipment:read", "routines:read", "routines:draft", "workouts:write", "workouts:read",
            ), 1, token)
            removal_token = directory / "fixture-removal-token"
            app.agents.tokens.issue("MCP set removal fixture", ("workouts:read", "workouts:delete", "routines:read"),
                                    1, removal_token)
            today = datetime.now(UTC).date()
            app.store.sync_health({today.isoformat(): {"steps": 500}})
            journal = app.store.read()
            journal["records"][today.isoformat()].update(exerciseSwaps=FIXTURE_SWAPS, notes="Owner-only fixture note")
            app.store.write(clean_records(journal["records"], portable=True), journal["revision"])
            fixture_custom = {
                "id": "test-integration-custom",
                "name": "Custom test lift",
                "equipmentGroup": "full_gym",
                "difficulty": "intermediate",
                "cue": "Private test-only exercise cue",
            }
            app.routines.write({
                "revision": 0,
                "routines": [{
                    "id": "test-integration-routine",
                    "name": "Integration practice",
                    "exercises": [{"exerciseId": fixture_custom["id"], "sets": 3, "reps": 5}],
                }],
                "schedule": {"monday": "test-integration-routine"},
                "dateOverrides": {today.isoformat(): "test-integration-routine"},
                "customExercises": [fixture_custom],
            })
            app.equipment_profiles.write({
                "revision": 0, "activeId": "fixture-active",
                "profiles": [
                    {"id": "fixture-active", "name": "Private test location", "equipment": ["mat", "dumbbell"]},
                    {"id": "fixture-inactive", "name": "Another test location", "equipment": ["ski_ergometer"]},
                ],
            })
            with make_server("127.0.0.1", 0, app, handler_class=SilentHandler) as server:
                thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
                thread.start()
                try:
                    origin = f"http://127.0.0.1:{server.server_port}"
                    asyncio.run(self.perform_workout(
                        app, today, origin, token, details["id"], fixture_custom["id"], removal_token,
                    ))
                finally:
                    server.shutdown()
                    thread.join(timeout=2)

    async def perform_workout(self, app, today, origin, token, token_id, exercise_id, removal_token):
        schedule_limited = token.with_name("schedule-limited-token")
        app.agents.tokens.issue("Schedule limited fixture", ("workouts:read",), 1, schedule_limited)
        async with adapter_client(origin, schedule_limited) as client:
            for tool, parameters in (("get_workout_schedule", {"days": 1}), ("get_training_week", {}),
                                     ("get_exercise_details", {"exercise_id": "oedb-386"})):
                denied = await client.call_tool(tool, parameters)
                self.assertTrue(denied.is_error, denied.content)
                self.assertIsNone(denied.structured_content)
        catalog_only = token.with_name("catalog-only-token")
        app.agents.tokens.issue("Catalog detail fixture", ("catalog:read",), 1, catalog_only)
        async with adapter_client(origin, catalog_only) as client:
            for spelling, expected in (("pullups", "oedb-475"), ("pushups", "oedb-1551"),
                                       ("regular pushups", "floor-push-up")):
                search = await client.call_tool("search_exercises", {"q": spelling, "limit": 1})
                self.assertFalse(search.is_error, search.content)
                self.assertEqual([item["id"] for item in search.structured_content["items"]], [expected])
            first = await client.call_tool("search_exercises", {"q": "pullups", "equipment": "minimal_equipment", "limit": 1})
            self.assertFalse(first.is_error, first.content)
            next_page = await client.call_tool("search_exercises", {
                "q": "pull-ups", "equipment": "minimal_equipment", "limit": 1, "cursor": first.structured_content["nextCursor"],
            })
            self.assertFalse(next_page.is_error, next_page.content)
            self.assertNotEqual(next_page.structured_content["items"], first.structured_content["items"])
            guided = await client.call_tool("get_exercise_details", {"exercise_id": "oedb-386"})
            self.assertFalse(guided.is_error, guided.content)
            self.assertEqual(guided.structured_content["guidance"], {"writtenGuide": True, "detailed3D": False})
            self.assertEqual(guided.structured_content["formGuide"], app.agents.form_guides["oedb-386"])
            demo = await client.call_tool("get_exercise_details", {"exercise_id": "oedb-1551"})
            self.assertFalse(demo.is_error, demo.content)
            self.assertEqual(demo.structured_content["id"], "oedb-1551")
            self.assertEqual(demo.structured_content["guidance"], {"writtenGuide": False, "detailed3D": True})
            self.assertNotIn("formGuide", demo.structured_content)
            private = await client.call_tool("get_exercise_details", {"exercise_id": exercise_id})
            self.assertTrue(private.is_error, private.content)
            self.assertNotIn("Private test-only exercise cue", str(private.content))
        async with adapter_client(origin, token) as client:
            equipment = await client.call_tool("get_active_equipment", {})
            self.assertFalse(equipment.is_error, equipment.content)
            self.assertEqual(equipment.structured_content, {"equipment": ["dumbbell", "mat"]})
            schedule = await client.call_tool("get_workout_schedule", {"days": 1})
            self.assertFalse(schedule.is_error, schedule.content)
            expected_date = today.isoformat()
            self.assertEqual(schedule.structured_content, {
                "from": expected_date, "through": expected_date, "today": expected_date,
                "planRevision": app.routines.read()["revision"], "journalRevision": app.store.read()["revision"],
                "items": [{"date": expected_date, "weekday": ALL_WORKOUT_DAYS[today.weekday()], "source": "override",
                           "status": "scheduled", "routine": {"id": "test-integration-routine", "name": "Integration practice"}}],
            })
            training = await client.call_tool("get_training_week", {})
            self.assertFalse(training.is_error, training.content)
            self.assertEqual(training.structured_content["items"][today.weekday()], {
                "date": expected_date, "logged": False,
                "schedule": {"status": "scheduled", "routine": schedule.structured_content["items"][0]["routine"]},
            })
            adjustments = await client.call_tool("get_workout_adjustments", {"date": today.isoformat()})
            self.assertFalse(adjustments.is_error, adjustments.content)
            self.assertEqual(adjustments.structured_content, {
                "date": today.isoformat(), "revision": app.store.read()["revision"], "exerciseSwaps": FIXTURE_SWAPS,
            })
            exercises = await client.call_tool("search_exercises", {"q": "push up", "limit": 1})
            self.assertFalse(exercises.is_error, exercises.content)
            self.assertEqual(len(exercises.structured_content["items"]), 1)
            self.assertNotIn("details", exercises.structured_content["items"][0])
            catalog_id = "fitnesslog-kneeling-band-lat-pulldown"
            detailed = await client.call_tool("search_exercises", {"q": catalog_id, "include_details": True})
            self.assertFalse(detailed.is_error, detailed.content)
            item, = detailed.structured_content["items"]
            self.assertEqual(item["id"], catalog_id)
            self.assertEqual(item["details"], {
                "equipment": ["band_anchor", "resistance_band"], "trackingType": "weight_reps", "loadMode": "external",
            })
            variations = await client.call_tool("get_exercise_variations", {"exercise_id": "oedb-1551"})
            self.assertFalse(variations.is_error, variations.content)
            self.assertEqual(variations.structured_content["exerciseId"], "oedb-1551")
            self.assertTrue(any(item["id"] == "oedb-1218" for item in variations.structured_content["easier"]))
            custom_search = await client.call_tool("search_exercises", {
                "q": "custom test lift", "include_custom": True, "include_details": True,
            })
            self.assertFalse(custom_search.is_error, custom_search.content)
            self.assertEqual(custom_search.structured_content["items"], [{
                "id": exercise_id, "name": "Custom test lift", "equipmentGroup": "full_gym", "difficulty": "intermediate",
            }])

            routines = await client.call_tool("list_routines", {})
            self.assertFalse(routines.is_error, routines.content)
            self.assertEqual(routines.structured_content["items"][0]["id"], "test-integration-routine")
            self.assertNotIn("Custom test lift", str(routines.structured_content))
            routine = routines.structured_content["items"][0]
            proposal = {**routine, "name": "Approved integration routine", "exercises": [
                {**routine["exercises"][0], "pairedWithNext": True,
                 "progression": {"minReps": 5, "maxReps": 9, "loadStep": 0.29, "loadUnit": "kg"},
                 "targetResistance": {"resistance": "external-load", "load": 0, "unit": "kg"},
                 "setTargets": [{"setNumber": 1, "reps": 6},
                                {"setNumber": 3, "targetResistance": {"resistance": "external-load", "load": 0.29,
                                                                     "unit": "lb"}}]},
                {"exerciseId": "glute-bridge", "sets": 3, "reps": 10,
                 "progression": {"minReps": 10, "maxReps": 15}, "targetResistance": {"resistance": "band-3"}},
                {"exerciseId": "quad-set", "sets": 2, "reps": 1, "durationSeconds": 37, "restSeconds": 0,
                 "targetResistance": {"resistance": "bodyweight"},
                 "setTargets": [{"setNumber": 2, "durationSeconds": 58}]},
                {"exerciseId": "floor-push-up", "sets": 2, "reps": 6,
                 "targetResistance": {"resistance": "external-load", "load": 0.29, "unit": "lb"}},
            ]}
            first, *others = proposal["exercises"]
            unsorted_proposal = {**proposal, "exercises": [{**first, "setTargets": first["setTargets"][::-1]}, *others]}
            draft_inputs = {
                "base_revision": routines.structured_content["revision"],
                "routine": unsorted_proposal,
                "idempotency_key": str(uuid4()),
            }
            draft = await client.call_tool("draft_routine", draft_inputs)
            self.assertFalse(draft.is_error, draft.content)
            self.assertEqual(draft.structured_content["reviewPath"], f"/#routine-drafts/{draft.structured_content['draftId']}")
            self.assertEqual(draft.structured_content["status"], "pending")
            before_approval = await client.call_tool("list_routines", {})
            self.assertEqual(before_approval.structured_content, routines.structured_content)
            self.apply_as_owner(origin, draft.structured_content, proposal)
            after_approval = await client.call_tool("list_routines", {})
            self.assertEqual(after_approval.structured_content["items"], [proposal])
            self.assertEqual(after_approval.structured_content["revision"], draft_inputs["base_revision"] + 1)
            self.assertEqual(after_approval.structured_content["schedule"], routines.structured_content["schedule"])
            planned = await client.call_tool("get_planned_workout", {"date": today.isoformat()})
            self.assertFalse(planned.is_error, planned.content)
            self.assertEqual(planned.structured_content["routine"], proposal)
            draft_replayed = await client.call_tool("draft_routine", {**draft_inputs, "routine": proposal})
            self.assertEqual(draft_replayed.structured_content, draft.structured_content)

            inputs = {
                "date": today.isoformat(), "exercise_id": exercise_id, "reps": 5,
                "resistance": "external-load", "idempotency_key": str(uuid4()), "load": 17.5, "unit": "kg", "rir": 0,
            }
            logged = await client.call_tool("log_workout_set", inputs)
            self.assertFalse(logged.is_error, logged.content)
            self.assertNotIn("setType", logged.structured_content)
            self.assertNotIn("rpe", logged.structured_content)
            self.assertNotIn("side", logged.structured_content)
            self.assertEqual(logged.structured_content["rir"], 0)
            replayed = await client.call_tool("log_workout_set", {**inputs, "set_type": "work"})
            self.assertEqual(replayed.structured_content, logged.structured_content)
            weekday = logged.structured_content["weekday"]
            app_entry = app.store.read()["records"][today.isoformat()]
            self.assertEqual(app_entry["steps"], 500)
            self.assertEqual(app_entry["workouts"][weekday][exercise_id], [
                {"reps": 5, "resistance": "external-load", "load": 17.5, "unit": "kg", "rir": 0},
            ])

            training = await client.call_tool("get_training_week", {"date": expected_date})
            self.assertFalse(training.is_error, training.content)
            self.assertTrue(training.structured_content["items"][today.weekday()]["logged"])
            self.assertEqual(training.structured_content["journalRevision"], app.store.read()["revision"])

            measured_inputs = {
                "date": today.isoformat(), "exercise_id": exercise_id, "resistance": "bodyweight",
                "idempotency_key": str(uuid4()), "duration_seconds": 80, "distance_meters": 250.34,
                "set_type": "warm-up", "rpe": 6.5, "side": "left",
            }
            invalid_rpe = await client.call_tool("log_workout_set", {**measured_inputs, "rpe": 6.4})
            self.assertTrue(invalid_rpe.is_error)
            invalid_rir = await client.call_tool("log_workout_set", {**measured_inputs, "rir": 0})
            self.assertTrue(invalid_rir.is_error)
            measured = await client.call_tool("log_workout_set", measured_inputs)
            self.assertFalse(measured.is_error, measured.content)
            self.assertEqual(measured.structured_content["durationSeconds"], 80)
            self.assertEqual(measured.structured_content["distanceMeters"], 250.3)
            self.assertEqual(measured.structured_content["setType"], "warm-up")
            self.assertEqual(measured.structured_content["rpe"], 6.5)
            self.assertEqual(measured.structured_content["side"], "left")
            self.assertNotIn("reps", measured.structured_content)
            measured_replay = await client.call_tool("log_workout_set", measured_inputs)
            self.assertEqual(measured_replay.structured_content, measured.structured_content)
            app_entry = app.store.read()["records"][today.isoformat()]
            self.assertEqual(app_entry["workouts"][weekday][exercise_id][-1], {
                "resistance": "bodyweight", "durationSeconds": 80, "distanceMeters": 250.3,
                "setType": "warm-up", "rpe": 6.5, "side": "left",
            })

            progress = await client.call_tool("get_weekly_progress", {"from_date": today.isoformat(), "weeks": 1})
            self.assertFalse(progress.is_error, progress.content)
            week = progress.structured_content["items"][0]
            self.assertEqual((week["sessions"], week["sets"], week["reps"], week["resistanceVolumeKg"]), (1, 2, 5, 87.5))
            self.assertNotIn("steps", week)

            date_args = {"date": today.isoformat()}
            window = {"from_date": date_args["date"], "through": date_args["date"]}
            listed = await client.call_tool("list_workout_sessions", window)
            self.assertFalse(listed.is_error, listed.content)
            expected = {"from": window["from_date"], "through": window["through"], "revision": app.store.read()["revision"]}
            self.assertEqual(listed.structured_content, {**expected, "sessions": []})
            opted_in = await client.call_tool("list_workout_sessions", {**window, "include_custom": True})
            self.assertFalse(opted_in.is_error, opted_in.content)
            self.assertEqual(opted_in.structured_content, {**expected, "sessions": [
                {**date_args, "weekday": weekday, "kind": "standard", "exerciseCount": 1, "setCount": 2},
            ]})

            default_day = await client.call_tool("get_workout_day", date_args)
            self.assertFalse(default_day.is_error, default_day.content)
            self.assertEqual(default_day.structured_content, {
                **date_args, "revision": app.store.read()["revision"], "slots": {},
            })
            day = await client.call_tool("get_workout_day", {**date_args, "include_custom": True})
            self.assertFalse(day.is_error, day.content)
            self.assertEqual(day.structured_content, {
                **date_args, "revision": app.store.read()["revision"],
                "slots": {weekday: [{"exerciseId": exercise_id, "setCount": 2}]},
            })
            [(stored_weekday, [stored_exercise])] = day.structured_content["slots"].items()
            location = {"date": day.structured_content["date"], "weekday": stored_weekday,
                        "exercise_id": stored_exercise["exerciseId"], "include_custom": True}
            lookup = await client.call_tool("get_workout_sets", location)
            self.assertFalse(lookup.is_error, lookup.content)
            self.assertEqual(lookup.structured_content["sets"], [logged.structured_content, measured.structured_content])
            replacement = {
                "reps": 6, "resistance": "external-load", "load": 17.5, "unit": "kg", "rpe": 8.5, "rir": 3, "side": "right",
            }
            correction = {**location, "set_number": 1, "snapshot": lookup.structured_content["snapshot"],
                          "replacement": replacement, "idempotency_key": str(uuid4())}
            corrected = await client.call_tool("replace_workout_set", correction)
            self.assertFalse(corrected.is_error, corrected.content)
            self.assertEqual((corrected.structured_content["rir"], corrected.structured_content["rpe"]), (3, 8.5))
            self.assertEqual(corrected.structured_content["side"], "right")
            replay = await client.call_tool("replace_workout_set", correction)
            self.assertEqual(replay.structured_content, corrected.structured_content)
            fresh = await client.call_tool("get_workout_sets", location)
            self.assertNotEqual(fresh.structured_content["snapshot"], lookup.structured_content["snapshot"])
            self.assertEqual(fresh.structured_content["sets"], [corrected.structured_content, measured.structured_content])
            self.assertEqual(app.store.read()["records"][today.isoformat()]["workouts"][weekday][exercise_id][0], replacement)

            without_side = {field: value for field, value in replacement.items() if field != "side"}
            without_side["reps"] = 7
            legacy_correction = {
                **correction, "snapshot": fresh.structured_content["snapshot"], "replacement": without_side,
                "idempotency_key": str(uuid4()),
            }
            preserved = await client.call_tool("replace_workout_set", legacy_correction)
            self.assertFalse(preserved.is_error, preserved.content)
            self.assertEqual(preserved.structured_content, {**corrected.structured_content, "reps": 7})
            first_replay = await client.call_tool("replace_workout_set", legacy_correction)
            self.assertEqual(first_replay.structured_content, preserved.structured_content)

            clear_side = {
                **legacy_correction, "replacement": {**without_side, "side": None}, "idempotency_key": str(uuid4()),
            }
            stale_clear = await client.call_tool("replace_workout_set", clear_side)
            self.assertTrue(stale_clear.is_error, stale_clear.content)
            latest = await client.call_tool("get_workout_sets", location)
            self.assertEqual(latest.structured_content["sets"], [preserved.structured_content, measured.structured_content])
            cleared = await client.call_tool("replace_workout_set", {**clear_side, "snapshot": latest.structured_content["snapshot"]})
            self.assertFalse(cleared.is_error, cleared.content)
            self.assertNotIn("side", cleared.structured_content)
            replay_after_clear = await client.call_tool("replace_workout_set", legacy_correction)
            self.assertEqual(replay_after_clear.structured_content, preserved.structured_content)
            after_clear = await client.call_tool("get_workout_sets", location)
            self.assertFalse(after_clear.is_error, after_clear.content)
            self.assertNotEqual(after_clear.structured_content["snapshot"], latest.structured_content["snapshot"])
            self.assertEqual(after_clear.structured_content["sets"], [cleared.structured_content, measured.structured_content])
            self.assertEqual(app.store.read()["records"][today.isoformat()]["workouts"][weekday][exercise_id][0], without_side)

            removal = {**location, "set_number": 1, "snapshot": after_clear.structured_content["snapshot"],
                       "idempotency_key": str(uuid4())}
            before_removal = app.store.read()
            denied = await client.call_tool("remove_workout_set", removal)
            self.assertTrue(denied.is_error, denied.content)
            self.assertIn("outside the agent credential", denied.content[0].text)
            self.assertEqual(app.store.read(), before_removal)
            async with adapter_client(origin, removal_token) as remover:
                removed = await remover.call_tool("remove_workout_set", removal)
                self.assertFalse(removed.is_error, removed.content)
                self.assertEqual(removed.structured_content, {
                    "date": today.isoformat(), "weekday": weekday, "exerciseId": exercise_id, "setNumber": 1,
                    "remainingSets": 1,
                })
                after_removal = app.store.read()
                replay = await remover.call_tool("remove_workout_set", removal)
                self.assertFalse(replay.is_error, replay.content)
                self.assertEqual(replay.structured_content, removed.structured_content)
                self.assertEqual(app.store.read(), after_removal)
                current = await remover.call_tool("get_workout_sets", location)
                self.assertFalse(current.is_error, current.content)
                self.assertNotEqual(current.structured_content["snapshot"], after_clear.structured_content["snapshot"])
                self.assertEqual(current.structured_content["sets"], [{**measured.structured_content, "setNumber": 1}])
            self.assertEqual(after_removal["records"][today.isoformat()]["notes"], "Owner-only fixture note")

            weighted = {"date": expected_date, "exercise_id": "floor-push-up", "reps": 8, "resistance": "bodyweight",
                        "load": 4.375, "unit": "kg", "idempotency_key": str(uuid4())}
            added = await client.call_tool("log_workout_set", weighted)
            self.assertFalse(added.is_error, added.content)
            weighted_replay = await client.call_tool("log_workout_set", weighted)
            self.assertEqual(weighted_replay.structured_content, added.structured_content)
            self.assertTrue((await client.call_tool("log_workout_set", {**weighted, "load": None, "unit": None})).is_error)

            band_location = {"date": expected_date, "weekday": weekday, "exercise_id": "single-arm-band-row"}
            empty_band = await client.call_tool("get_workout_sets", band_location)
            self.assertFalse(empty_band.is_error, empty_band.content)
            self.assertEqual(empty_band.structured_content["sets"], [])
            measured_band = {"resistance": "band-2", "reps": 7, "load": 0, "unit": "lb"}
            batch = {**band_location, "snapshot": empty_band.structured_content["snapshot"],
                     "sets": [measured_band], "idempotency_key": str(uuid4())}
            saved_band = await client.call_tool("log_workout_sets", batch)
            self.assertFalse(saved_band.is_error, saved_band.content)
            self.assertEqual(saved_band.structured_content["sets"], [
                {"date": expected_date, "weekday": weekday, "exerciseId": band_location["exercise_id"],
                 "setNumber": 1, **measured_band},
            ])
            repeated_band = await client.call_tool("log_workout_sets", batch)
            self.assertEqual(repeated_band.structured_content, saved_band.structured_content)
            stored = app.store.read()["records"][expected_date]["workouts"][weekday]
            self.assertEqual(stored["floor-push-up"], [{"resistance": "bodyweight", "reps": 8, "load": 4.375, "unit": "kg"}])
            self.assertEqual(stored["single-arm-band-row"], [measured_band])

            self.assertTrue(app.agents.tokens.revoke(token_id))
            self.assertTrue((await client.call_tool("get_workout_adjustments", {"date": today.isoformat()})).is_error)
            self.assertTrue((await client.call_tool("replace_workout_set", correction)).is_error)
            denied = await client.call_tool("get_weekly_progress", {"from_date": today.isoformat(), "weeks": 1})
            self.assertTrue(denied.is_error)
            self.assertIn("did not accept the agent credential", denied.content[0].text)

    def test_scoped_adapter_exercise_history_reads_actual_saved_sessions(self):
        unlabelled = {"reps": 4, "resistance": "bodyweight"}
        left = {"reps": 6, "resistance": "external-load", "load": 12.5, "unit": "kg", "side": "left", "rir": 2}
        right = {"durationSeconds": 24, "resistance": "bodyweight", "side": "right", "setType": "warm-up", "rpe": 6.5}
        second_left = {**left, "reps": 8}
        records = {
            "2024-01-03": {"workouts": {"wednesday": {HISTORY_ALIAS: [unlabelled]}}},
            "2024-01-10": {"workouts": {"wednesday": {HISTORY_CANONICAL: [unlabelled]}}},
            "2024-01-12": {
                "notes": "Owner-only fixture note", "steps": 500,
                "workouts": {
                    "thursday": {HISTORY_ALIAS: [
                        unlabelled, {**left, "setup": "Private fixture setup"}, right, second_left,
                    ]},
                    "tuesday": {HISTORY_ALIAS: [right], HISTORY_CUSTOM: [left], HISTORY_ARCHIVED: [unlabelled]},
                },
            },
            "2024-01-13": {"workouts": {"saturday": {HISTORY_ALIAS: [right]}}},
        }
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            password = directory / "fixture-password"
            password.touch(mode=0o600)
            password.write_text(FIXTURE_PASSWORD, encoding="utf-8")
            app = PortableApp({
                "FITNESSLOG_DB": str(directory / "fixture.sqlite3"),
                "FITNESSLOG_PASSWORD_FILE": str(password),
                "FITNESSLOG_TIMEZONE": "UTC",
            })
            workout_read = directory / "workout-read"
            custom_read = directory / "workout-and-routine-read"
            workout_write = directory / "workout-write"
            for token, scopes in (
                (workout_read, ("workouts:read",)),
                (custom_read, ("workouts:read", "routines:read")),
                (workout_write, ("workouts:write",)),
            ):
                app.agents.tokens.issue(token.name, scopes, 1, token)
            app.routines.write({
                "revision": 0, "routines": [], "schedule": {}, "customExercises": [{
                    "id": HISTORY_CUSTOM, "name": "Private test lift", "equipmentGroup": "full_gym",
                    "difficulty": "intermediate", "cue": "Private fixture cue",
                }],
            })
            app.store.write(clean_records(records, portable=True), 0)
            before_reads = app.store.read()
            with make_server("127.0.0.1", 0, app, handler_class=SilentHandler) as server:
                thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
                thread.start()
                try:
                    origin = f"http://127.0.0.1:{server.server_port}"
                    sessions = [
                        self.history_session(HISTORY_ALIAS, "2024-01-12", "tuesday", {1: right}),
                        self.history_session(HISTORY_ALIAS, "2024-01-12", "thursday",
                                             {1: unlabelled, 2: left, 3: right, 4: second_left}),
                        self.history_session(HISTORY_ALIAS, "2024-01-03", "wednesday", {1: unlabelled}),
                    ]
                    asyncio.run(self.perform_history_reads(
                        origin, workout_read, custom_read, workout_write, sessions, left, right, unlabelled,
                    ))
                finally:
                    server.shutdown()
                    thread.join(timeout=2)
            self.assertEqual(app.store.read(), before_reads)

    @staticmethod
    def history_session(exercise, date, weekday, numbered_sets):
        return {"date": date, "weekday": weekday, "sets": [
            {"date": date, "weekday": weekday, "exerciseId": exercise, "setNumber": number, **value}
            for number, value in numbered_sets.items()
        ]}

    async def perform_history_reads(self, origin, workout_read, custom_read, workout_write, sessions, left, right, unlabelled):
        through = "2024-01-12"
        base = {"exercise_id": HISTORY_ALIAS, "through": through}
        tool = "get_exercise_history"
        async with adapter_client(origin, workout_read) as client:
            all_sets = await client.call_tool(tool, base)
            self.assertFalse(all_sets.is_error, all_sets.content)
            self.assertEqual(all_sets.structured_content, {
                "exerciseId": HISTORY_ALIAS, "through": through, "sessions": sessions,
            })

            default_date = await client.call_tool(tool, {"exercise_id": HISTORY_ALIAS})
            self.assertFalse(default_date.is_error, default_date.content)
            self.assertEqual(default_date.structured_content, {
                "exerciseId": HISTORY_ALIAS, "through": datetime.now(UTC).date().isoformat(),
                "sessions": [self.history_session(HISTORY_ALIAS, "2024-01-13", "saturday", {1: right}), *sessions],
            })

            for side, expected in (
                ("left", {**sessions[1], "sets": [sessions[1]["sets"][1], sessions[1]["sets"][3]]}),
                ("right", sessions[0]),
                ("unlabelled", {**sessions[1], "sets": sessions[1]["sets"][:1]}),
            ):
                with self.subTest(side=side):
                    filtered = await client.call_tool(tool, {**base, "side": side, "limit": 1})
                    self.assertFalse(filtered.is_error, filtered.content)
                    self.assertEqual(filtered.structured_content,
                                     {"exerciseId": HISTORY_ALIAS, "through": through, "sessions": [expected]})

            target = sessions[1]
            selected = await client.call_tool("get_workout_sets", {
                "date": target["date"], "weekday": target["weekday"], "exercise_id": HISTORY_ALIAS,
            })
            self.assertFalse(selected.is_error, selected.content)
            self.assertEqual(selected.structured_content["sets"], target["sets"])
            self.assertRegex(selected.structured_content["snapshot"], r"^[0-9a-f]{64}$")

            canonical = await client.call_tool(tool, {**base, "exercise_id": HISTORY_CANONICAL})
            self.assertFalse(canonical.is_error, canonical.content)
            self.assertEqual(canonical.structured_content, {
                "exerciseId": HISTORY_CANONICAL, "through": through,
                "sessions": [self.history_session(HISTORY_CANONICAL, "2024-01-10", "wednesday", {1: unlabelled})],
            })
            empty = await client.call_tool(tool, {**base, "through": "2024-01-02"})
            self.assertFalse(empty.is_error, empty.content)
            self.assertEqual(empty.structured_content, {
                "exerciseId": HISTORY_ALIAS, "through": "2024-01-02", "sessions": [],
            })
            denied = await client.call_tool(tool, {**base, "include_custom": True})
            self.assertTrue(denied.is_error, denied.content)
            self.assertIn("outside the agent credential", denied.content[0].text)

        async with adapter_client(origin, custom_read) as client:
            custom_args = {**base, "exercise_id": HISTORY_CUSTOM}
            hidden = await client.call_tool(tool, custom_args)
            archived = await client.call_tool(tool, {**base, "exercise_id": HISTORY_ARCHIVED, "include_custom": True})
            self.assertTrue(hidden.is_error, hidden.content)
            self.assertTrue(archived.is_error, archived.content)
            self.assertIn("requested record or agent API route is unavailable", hidden.content[0].text)
            self.assertEqual(hidden.content[0].text, archived.content[0].text)
            visible = await client.call_tool(tool, {**custom_args, "include_custom": True})
            self.assertFalse(visible.is_error, visible.content)
            self.assertEqual(visible.structured_content, {
                "exerciseId": HISTORY_CUSTOM, "through": through,
                "sessions": [self.history_session(HISTORY_CUSTOM, through, "tuesday", {1: left})],
            })

        async with adapter_client(origin, workout_write) as client:
            denied = await client.call_tool(tool, base)
            self.assertTrue(denied.is_error, denied.content)
            self.assertIn("outside the agent credential", denied.content[0].text)

    def test_food_habit_tools_keep_optional_scopes_and_sparse_meal_counts(self):
        date = "2024-01-12"
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            password = directory / "fixture-password"
            password.touch(mode=0o600)
            password.write_text(FIXTURE_PASSWORD, encoding="utf-8")
            app = PortableApp({
                "FITNESSLOG_DB": str(directory / "fixture.sqlite3"),
                "FITNESSLOG_PASSWORD_FILE": str(password),
                "FITNESSLOG_TIMEZONE": "UTC",
            })
            read_token = directory / "food-read"
            write_token = directory / "food-write"
            correction_token = directory / "food-read-write"
            for token, scopes in (
                (read_token, ("food:read",)),
                (write_token, ("food:write",)),
                (correction_token, ("food:read", "food:write")),
            ):
                app.agents.tokens.issue(token.name, scopes, 1, token)
            app.store.write(clean_records({
                date: {
                    "proteinMeals": 1, "notes": "Owner-only food fixture note", "steps": 500, "kneeNext": 2,
                    "workouts": {"monday": {"floor-push-up": [{"reps": 5, "resistance": "bodyweight"}]}},
                },
                "2024-01-13": {"notes": "Owner-only entry with no meal counts"},
            }, portable=True), 0)
            with make_server("127.0.0.1", 0, app, handler_class=SilentHandler) as server:
                thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
                thread.start()
                try:
                    asyncio.run(self.perform_food_habits(
                        f"http://127.0.0.1:{server.server_port}", app, date, read_token, write_token, correction_token,
                    ))
                finally:
                    server.shutdown()
                    thread.join(timeout=2)

    async def perform_food_habits(self, origin, app, date, read_token, write_token, correction_token):
        entry = {"date": date}
        update = {**entry, "idempotency_key": str(uuid4()),
                  "expected": {"proteinMeals": 1, "produceMeals": None}, "protein_meals": 0, "produce_meals": 3}
        before = app.store.read()
        async with (adapter_client(origin, read_token) as reader,
                    adapter_client(origin, write_token) as write_only,
                    adapter_client(origin, correction_token) as writer):
            read = await reader.call_tool("get_food_habits", entry)
            self.assertFalse(read.is_error, read.content)
            self.assertEqual(read.structured_content, {**entry, "proteinMeals": 1})
            empty = await reader.call_tool("get_food_habits", {"date": "2024-01-13"})
            self.assertFalse(empty.is_error, empty.content)
            self.assertEqual(empty.structured_content, {"date": "2024-01-13"})
            for denial in (
                await reader.call_tool("log_food_habits", update),
                await write_only.call_tool("get_food_habits", entry),
                await write_only.call_tool("log_food_habits", update),
                await reader.call_tool("get_workout_day", entry),
            ):
                self.assertTrue(denial.is_error, denial.content)
                self.assertIn("outside the agent credential", denial.content[0].text)
            invalid = await writer.call_tool("log_food_habits", {**update, "produce_meals": False})
            self.assertTrue(invalid.is_error, invalid.content)
            self.assertEqual(app.store.read(), before)

            recorded = await writer.call_tool("log_food_habits", update)
            self.assertFalse(recorded.is_error, recorded.content)
            self.assertEqual(recorded.structured_content, {**entry, "proteinMeals": 0, "produceMeals": 3})
            latest = await reader.call_tool("get_food_habits", entry)
            self.assertEqual(latest.structured_content, recorded.structured_content)
            before["records"][date].update(proteinMeals=0, produceMeals=3)
            self.assertEqual(app.store.read(), {**before, "revision": before["revision"] + 1})

            correction = {**entry, "idempotency_key": str(uuid4()), "protein_meals": 2}
            stale = await writer.call_tool("log_food_habits", {**correction, "expected": {"proteinMeals": 1}})
            self.assertTrue(stale.is_error, stale.content)
            corrected = await writer.call_tool("log_food_habits", {**correction, "expected": {"proteinMeals": 0}})
            self.assertFalse(corrected.is_error, corrected.content)
            self.assertEqual(corrected.structured_content, {**entry, "proteinMeals": 2})
            replayed = await writer.call_tool("log_food_habits", update)
            self.assertFalse(replayed.is_error, replayed.content)
            self.assertEqual(replayed.structured_content, recorded.structured_content)
            before["records"][date]["proteinMeals"] = 2
            self.assertEqual(app.store.read(), {**before, "revision": before["revision"] + 2})

            first_count = await write_only.call_tool("log_food_habits", {
                "date": "2024-01-13", "idempotency_key": str(uuid4()),
                "expected": {"produceMeals": None}, "produce_meals": 0,
            })
            self.assertFalse(first_count.is_error, first_count.content)
            self.assertEqual(first_count.structured_content, {"date": "2024-01-13", "produceMeals": 0})
            before["records"]["2024-01-13"]["produceMeals"] = 0
            self.assertEqual(app.store.read(), {**before, "revision": before["revision"] + 3})

    def apply_as_owner(self, origin, receipt, proposal):
        browser = build_opener(HTTPCookieProcessor(CookieJar()))
        login = Request(origin + "/login", data=urlencode({"password": FIXTURE_PASSWORD}).encode(),
                        headers={"Origin": origin})
        with browser.open(login, timeout=4) as response:
            self.assertEqual(response.status, 200)
        with browser.open(origin + "/api/routine-drafts", timeout=4) as response:
            pending = json.load(response)["items"]
            self.assertEqual([draft["id"] for draft in pending], [receipt["draftId"]])
            self.assertEqual(pending[0]["routine"], proposal)
        url = origin + f'/api/routine-drafts/{receipt["draftId"]}/apply'
        body = json.dumps({"revision": receipt["baseRevision"]}).encode()
        approval = Request(url, data=body, headers={"Origin": origin, "Content-Type": "application/json",
                                                    "X-Fitness-Log-Set-Targets": "1"})
        with browser.open(approval, timeout=4) as response:
            self.assertEqual(json.load(response)["draft"]["status"], "applied")


if __name__ == "__main__":
    unittest.main()
