"""Verify offline workout replay against a disposable SQLite journal."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
import hmac
from io import BytesIO, StringIO
import json
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
from uuid import uuid4
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from manage import backup, restore
from offline_workouts import OPERATION_TTL_MS, OfflineOperationError, OfflineWorkoutConflict, OfflineWorkoutStore
import portable
from portable import PortableApp
from shared_server import ALL_WORKOUT_DAYS, LogStore


NOW = datetime(2026, 4, 1, 2, 15, tzinfo=UTC)
TODAY = "2026-03-31"
YESTERDAY = "2026-03-30"


def pushups(reps, weekday="tuesday"):
    return {weekday: {"floor-push-up": [{"reps": reps, "resistance": "bodyweight"}]}}


def operation_id(clock):
    return f"{int(clock.timestamp() * 1000)}.{uuid4()}"


class OfflineMediaManifestTests(unittest.TestCase):
    def test_all_packaged_3d_models_and_fallback_stills_have_http_content_types(self):
        app = portable.APP
        models = json.loads((app / portable.DETAILED_DEMO_MODELS).read_bytes())
        posters = (app / "exercise-demos").glob("*-still.webp")
        media = dict.fromkeys(models.values(), "model/gltf-binary")
        media.update({poster.relative_to(app).as_posix(): "image/webp" for poster in posters})
        for path, content_type in media.items():
            with self.subTest(path=path):
                self.assertTrue((app / path).is_file())
                self.assertEqual(portable.STATIC_ASSETS.get(path), content_type)

    def test_worker_reuses_digests_when_the_media_pack_exceeds_48_files(self):
        worker_name = "offline-worker.js"
        models = [f"animations/model-{index:02}.glb" for index in range(60)]
        assets = {worker_name: "text/javascript", **dict.fromkeys(models, "model/gltf-binary")}
        source = b'const CACHE_NAME = CACHE_PREFIX + "v1";\nconst MEDIA_VERSION = "";\nconst MEDIA_MANIFEST = [];\n'
        digest = portable.packaged_media_digest
        digest.cache_clear()
        self.addCleanup(digest.cache_clear)
        with TemporaryDirectory() as directory:
            app = Path(directory)
            (app / "animations").mkdir()
            (app / worker_name).write_bytes(source)
            for name in models:
                (app / name).write_bytes(name.encode("ascii"))
            with patch.object(portable, "APP", app), patch.object(portable, "STATIC_ASSETS", assets):
                first = portable.offline_worker_script()
                self.assertEqual(portable.offline_worker_script(), first)
                cached = digest.cache_info()
                self.assertEqual((cached.misses, cached.hits), (len(models), len(models)))

    def test_only_complete_packaged_media_is_manifested_and_model_changes_version_the_worker(self):
        assets = {
            "offline-worker.js": "text/javascript; charset=utf-8",
            "offline.html": "text/html; charset=utf-8",
            "animations/viewer.js": "text/javascript; charset=utf-8",
            "animations/model.glb": "model/gltf-binary",
            "data/catalog.json": "application/json",
            portable.DETAILED_DEMO_MODELS: "application/json",
        }
        source = (b'const CACHE_NAME = CACHE_PREFIX + "v1";\nconst MEDIA_VERSION = "";\n'
                  b'const MEDIA_MANIFEST = [];\nconst MEDIA_CLIP_MODELS = {};\n')
        with TemporaryDirectory() as directory:
            app = Path(directory)
            (app / "animations").mkdir()
            (app / "data").mkdir()
            (app / "offline-worker.js").write_bytes(source)
            (app / "offline.html").write_bytes(b"app shell")
            (app / "data/catalog.json").write_bytes(b"excluded contents")
            (app / "animations/viewer.js").write_bytes(b"viewer")
            model = app / "animations/model.glb"
            model.write_bytes(b"illustration")
            with patch.object(portable, "APP", app), patch.object(portable, "STATIC_ASSETS", assets):
                worker = portable.offline_worker_script()
                encoded = re.search(rb"^const MEDIA_MANIFEST = (.*);$", worker, re.MULTILINE).group(1)
                expected_version = b'const MEDIA_VERSION = "' + sha256(encoded).hexdigest().encode("ascii") + b'";'
                self.assertIn(expected_version, worker)
                self.assertEqual(json.loads(encoded), [
                    ["animations/model.glb", 12, sha256(b"illustration").hexdigest()],
                    ["animations/viewer.js", 6, sha256(b"viewer").hexdigest()],
                ])
                self.assertIn(b'const MEDIA_CLIP_MODELS = {};', worker)
                (app / "data/catalog.json").write_bytes(b"changed excluded contents")
                self.assertEqual(portable.offline_worker_script(), worker)
                (app / "offline.html").write_bytes(b"updated shell")
                shell_update = portable.offline_worker_script()
                self.assertNotEqual(shell_update.splitlines()[0], worker.splitlines()[0])
                self.assertIn(expected_version, shell_update)
                index = app / portable.DETAILED_DEMO_MODELS
                names = {"synthetic-model": "animations/model.glb", "second-pose": "animations/model.glb"}
                index.write_text(json.dumps(names))
                indexed = portable.offline_worker_script()
                projected = re.search(rb"^const MEDIA_CLIP_MODELS = (.*);$", indexed, re.MULTILINE).group(1)
                self.assertEqual(json.loads(projected), names)
                self.assertNotEqual(indexed.splitlines()[0], shell_update.splitlines()[0])
                self.assertIn(expected_version, indexed)
                for invalid in ({**names, "other": "animations/unpackaged.glb"},
                                {"__proto__": "animations/model.glb"}, {"unknown": []}, []):
                    with self.subTest(invalid=invalid):
                        index.write_text(json.dumps(invalid))
                        rejected = portable.offline_worker_script()
                        self.assertIn(b"const MEDIA_CLIP_MODELS = {};", rejected)
                        self.assertIn(expected_version, rejected)
                index.write_text(json.dumps(names))
                model.write_bytes(b"different illustration")
                model_update = portable.offline_worker_script()
                self.assertNotEqual(model_update.splitlines()[0], indexed.splitlines()[0])
                self.assertNotIn(expected_version, model_update)
                model.unlink()
                unavailable = portable.offline_worker_script()
                self.assertIn(b"const MEDIA_MANIFEST = [];", unavailable)
                self.assertIn(b"const MEDIA_CLIP_MODELS = {};", unavailable)
                self.assertIn(b'const MEDIA_VERSION = "";', unavailable)


class OfflineWorkoutStoreTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.journal = LogStore(self.home / "journal.sqlite3")
        self.zone = ZoneInfo("America/Los_Angeles")
        self.now = NOW
        self.store = self.open_store(self.journal)
        snapshot = self.store.snapshot()
        self.installation = snapshot["installation"]
        self.epoch = snapshot["writeEpoch"]

    def open_store(self, journal):
        return OfflineWorkoutStore(journal.connect, self.zone, "imperial", clock=lambda: self.now)

    def operation(self, target, baseline=None, **extra):
        return {
            "installation": self.installation, "timezone": self.zone.key, "date": TODAY,
            "writeEpoch": self.epoch, "operationId": operation_id(self.now),
            "baseline": {} if baseline is None else baseline, "workouts": target, **extra,
        }

    def enable_swaps(self):
        plan = {
            "revision": 4, "schedule": {"tuesday": "strength", "monday": "strength"}, "customExercises": [],
            "routines": [{"id": "strength", "exercises": [{"exerciseId": "floor-push-up"}, {"exerciseId": "quad-set"}]}],
        }
        self.store.read_plan = lambda _: plan
        self.store.swap_exercises = ({"floor-push-up": None, "glute-bridge": "reps", "shallow-wall-push-up": None,
                                      "quad-set": "time", "shoulder-blade-set": "time_weight"}, {})
        return plan

    def swap(self, target, baseline=None, *, revision=4, workouts=None, **extra):
        return self.operation(workouts or {}, exerciseSwapsBaseline=baseline or {}, exerciseSwaps=target,
                              planRevision=revision, **extra)

    def rejects_operation(self, payload, code, *, store=None):
        with self.assertRaises(OfflineOperationError) as raised:
            (store or self.store).apply(payload)
        self.assertEqual(raised.exception.code, code)
        return raised.exception.status

    def apply(self, target, baseline, *, day=TODAY, installation=None, timezone=None):
        return self.store.apply({
            "installation": self.installation if installation is None else installation,
            "timezone": self.zone.key if timezone is None else timezone,
            "date": day,
            "baseline": baseline,
            "workouts": target,
        })

    def test_snapshot_is_workout_only_and_bounded_by_reporting_date(self):
        start = date.fromisoformat(TODAY) - timedelta(days=55)
        previous = (start - timedelta(days=1)).isoformat()
        first = start.isoformat()
        self.journal.write({
            previous: {"workouts": pushups(2)},
            first: {"workouts": pushups(3), "steps": 1500},
            YESTERDAY: {"workouts": {"monday": {"floor-push-up": []}}, "steps": 2000},
            TODAY: {"workouts": pushups(4), "notes": "Synthetic journal text", "weight": 70.4},
            "2026-04-01": {"workouts": pushups(5)},
        }, 0)
        self.assertEqual(self.store.snapshot(), {
            "installation": self.installation,
            "writeEpoch": self.epoch,
            "timezone": "America/Los_Angeles",
            "units": "imperial",
            "firstDate": first,
            "workouts": {first: pushups(3), TODAY: pushups(4)},
        })

    def test_snapshot_clamps_the_start_of_supported_history(self):
        store = OfflineWorkoutStore(self.journal.connect, ZoneInfo("UTC"), "metric",
                                    clock=lambda: datetime(1901, 1, 15, tzinfo=UTC))
        self.assertEqual(store.snapshot()["firstDate"], "1901-01-01")

    def test_replay_preserves_other_saved_fields_and_reporting_dates(self):
        original = {TODAY: {"workouts": pushups(5), "steps": 1100, "notes": "Fixture", "strength": False}}
        self.journal.write(original, 0)
        baseline = self.store.snapshot()["workouts"][TODAY]
        changed = deepcopy(original)
        changed[TODAY]["steps"] = 2300
        changed[TODAY]["health"] = {"proteinG": 90}
        changed[YESTERDAY] = {"workouts": pushups(3, "monday"), "notes": "Another day"}
        self.journal.write(changed, 1)

        wanted = pushups(8)
        self.assertEqual(self.apply(wanted, baseline), {"date": TODAY, "workouts": wanted, "revision": 3})
        changed[TODAY]["workouts"] = wanted
        self.assertEqual(self.journal.read(), {"records": changed, "revision": 3})
        self.assertEqual(self.apply(wanted, baseline)["revision"], 3)
        self.assertEqual(self.journal.read(), {"records": changed, "revision": 3})

        changed[YESTERDAY]["notes"] = "Following an unrelated journal edit"
        self.journal.write(changed, 3)
        self.assertEqual(self.apply(wanted, baseline), {"date": TODAY, "workouts": wanted, "revision": 4})
        self.assertEqual(self.journal.read(), {"records": changed, "revision": 4})

    def test_replay_compares_canonical_typed_sets(self):
        baseline = {"tuesday": {"erg-row": [
            {"durationSeconds": 90, "distanceMeters": 121.26, "resistance": "bodyweight", "setup": "  45°  "},
        ]}}
        self.apply(baseline, {})
        self.assertEqual(self.store.snapshot()["workouts"][TODAY]["tuesday"]["erg-row"][0],
                         {"durationSeconds": 90, "distanceMeters": 121.3, "resistance": "bodyweight", "setup": "45°"})
        wanted = {"tuesday": {"erg-row": [
            {"durationSeconds": 120, "distanceMeters": 125.16, "resistance": "bodyweight", "rpe": 7.0},
        ]}}
        result = self.apply(wanted, baseline)
        self.assertEqual(result["workouts"]["tuesday"]["erg-row"][0],
                         {"durationSeconds": 120, "distanceMeters": 125.2, "resistance": "bodyweight", "rpe": 7})
        self.assertEqual(self.apply(result["workouts"], baseline), result)

    def test_same_date_conflict_leaves_newer_workouts_alone(self):
        older = pushups(4)
        newer = pushups(9)
        self.journal.write({TODAY: {"workouts": older}}, 0)
        before = self.journal.write({TODAY: {"workouts": newer, "notes": "Preserve"}}, 1)
        with self.assertRaises(OfflineWorkoutConflict):
            self.apply(pushups(6), older)
        self.assertEqual(self.journal.read(), before)

    def test_offline_rir_edits_replay_once_and_conflict_with_other_effort_edits(self):
        older = pushups(10)
        self.journal.write({TODAY: {"workouts": older, "notes": "Preserve"}}, 0)
        edited = deepcopy(older)
        edited["tuesday"]["floor-push-up"][0]["rir"] = 0
        first = self.apply(edited, older)
        self.assertEqual(first["workouts"], edited)
        self.assertEqual(self.apply(edited, older), first)
        conflicting = deepcopy(older)
        conflicting["tuesday"]["floor-push-up"][0]["rir"] = 3
        with self.assertRaises(OfflineWorkoutConflict):
            self.apply(conflicting, older)
        self.assertEqual(self.journal.read()["records"][TODAY], {"workouts": edited, "notes": "Preserve"})

    def test_offline_side_edits_replay_and_conflict_without_collapsing_rows(self):
        baseline = {"tuesday": {"single-arm-band-row": [
            {"reps": 10, "resistance": "band-2", "side": "left"},
            {"reps": 10, "resistance": "band-2", "side": "right"},
        ]}}
        self.journal.write({TODAY: {"workouts": baseline, "notes": "Preserve"}}, 0)
        changed = deepcopy(baseline)
        changed["tuesday"]["single-arm-band-row"][0]["side"] = "right"
        result = self.apply(changed, baseline)
        self.assertEqual(result["workouts"], changed)
        self.assertEqual(self.apply(changed, baseline), result)
        with self.assertRaises(OfflineWorkoutConflict):
            self.apply(pushups(4), baseline)
        invalid = deepcopy(changed)
        invalid["tuesday"]["single-arm-band-row"][1]["side"] = None
        with self.assertRaisesRegex(ValueError, "Set side must be left or right"):
            self.apply(invalid, changed)
        self.assertEqual(self.store.snapshot()["workouts"][TODAY], changed)
        self.assertEqual(self.journal.read()["records"][TODAY], {"workouts": changed, "notes": "Preserve"})

    def test_removing_sets_removes_only_empty_records_and_does_not_infer_strength(self):
        self.journal.write({
            TODAY: {"workouts": pushups(4), "notes": "", "steps": None},
            YESTERDAY: {"workouts": pushups(3), "strength": False, "steps": 0},
        }, 0)
        self.apply({}, pushups(4))
        self.apply({}, pushups(3), day=YESTERDAY)
        self.assertEqual(self.journal.read(), {
            "records": {YESTERDAY: {"strength": False, "steps": 0}},
            "revision": 3,
        })
        self.apply(pushups(5), {})
        self.assertNotIn("strength", self.journal.read()["records"][TODAY])

    def test_valid_history_can_replay_after_aging_out_of_the_snapshot(self):
        result = self.apply(pushups(2), {}, day="1901-01-01")
        self.assertEqual(result["workouts"], pushups(2))
        self.assertNotIn("1901-01-01", self.store.snapshot()["workouts"])
        self.assertEqual(self.apply(pushups(2), {}, day="1901-01-01"), result)

    def test_installation_identity_survives_reopen_and_rejects_another_database(self):
        self.assertRegex(self.installation, r"^[A-Za-z0-9_-]{32}$")
        self.assertEqual(self.open_store(self.journal).snapshot()["installation"], self.installation)
        second_journal = LogStore(self.home / "independent.sqlite3")
        second_installation = self.open_store(second_journal).snapshot()["installation"]
        self.assertNotEqual(second_installation, self.installation)
        with self.assertRaises(OfflineWorkoutConflict):
            self.apply({}, {}, installation=second_installation)
        self.assertEqual(self.journal.read(), {"records": {}, "revision": 0})

    def test_timezone_mismatch_refuses_replay_without_touching_journal(self):
        baseline = pushups(4)
        before = self.journal.write({TODAY: {"workouts": baseline, "steps": 2210}}, 0)
        with self.assertRaises(OfflineWorkoutConflict):
            self.apply(pushups(5), baseline, timezone="America/New_York")
        self.assertEqual(self.journal.read(), before)

    def test_invalid_shape_or_date_does_not_change_revision(self):
        valid = {
            "installation": self.installation, "timezone": self.zone.key, "date": TODAY,
            "baseline": {}, "workouts": pushups(3),
        }
        for invalid in (
            None,
            [],
            {key: value for key, value in valid.items() if key != "baseline"},
            {key: value for key, value in valid.items() if key != "timezone"},
            {**valid, "timezone": True},
            {**valid, "steps": 100},
            {**valid, "date": "2026-04-01"},
            {**valid, "date": "2026-3-31"},
            {**valid, "date": "2026-02-31"},
            {**valid, "date": "1900-12-31"},
            {**valid, "date": 20260331},
            {**valid, "baseline": {"tuesday": {"floor-push-up": [{"reps": True, "resistance": "bodyweight"}]}}},
            {**valid, "workouts": {"funday": pushups(3)["tuesday"]}},
            {**valid, "workouts": {"tuesday": {"floor-push-up": [{"reps": 100, "resistance": "bodyweight"}]}}},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.store.apply(invalid)
        self.assertEqual(self.journal.read(), {"records": {}, "revision": 0})

    def concurrently_apply(self, *edits):
        ready = Barrier(len(edits), timeout=5)

        def replay(edit):
            workout, day = edit
            ready.wait()
            try:
                return self.apply(workout, {}, day=day)
            except OfflineWorkoutConflict:
                return None

        with ThreadPoolExecutor(max_workers=len(edits)) as pool:
            results = [pool.submit(replay, edit) for edit in edits]
            return [job.result(timeout=10) for job in results]

    def test_concurrent_different_dates_do_not_overwrite_each_other(self):
        first, second = self.concurrently_apply((pushups(4), TODAY), (pushups(5), YESTERDAY))
        self.assertEqual({first["revision"], second["revision"]}, {1, 2})
        self.assertEqual(self.store.snapshot()["workouts"], {TODAY: pushups(4), YESTERDAY: pushups(5)})

    def test_concurrent_same_date_competing_changes_commit_once(self):
        first, second = self.concurrently_apply((pushups(4), TODAY), (pushups(5), TODAY))
        self.assertEqual((first is None) + (second is None), 1)
        winner = first or second
        self.assertEqual(winner["revision"], 1)
        self.assertEqual(self.store.snapshot()["workouts"], {TODAY: winner["workouts"]})
        self.assertEqual(self.journal.read()["revision"], 1)

    def test_concurrent_same_date_retries_do_not_increment_twice(self):
        first, second = self.concurrently_apply((pushups(4), TODAY), (pushups(4), TODAY))
        self.assertEqual(first, second)
        self.assertEqual(self.journal.read()["revision"], 1)

    def test_distinct_identical_operations_require_a_second_baseline_and_stay_terminal(self):
        baseline = pushups(8)
        appended = deepcopy(baseline)
        appended["tuesday"]["floor-push-up"].extend(pushups(10)["tuesday"]["floor-push-up"])
        self.apply(baseline, {})
        first = self.operation(appended, baseline)
        second = self.operation(appended, baseline)
        self.assertEqual(self.store.apply(first)["operation"], {
            "id": first["operationId"], "appliedRevision": 2, "replayed": False,
        })
        self.assertEqual(self.rejects_operation(second, "offline_baseline_conflict"), 409)
        both = deepcopy(appended)
        both["tuesday"]["floor-push-up"].extend(pushups(10)["tuesday"]["floor-push-up"])
        self.assertEqual(self.store.apply(self.operation(both, appended))["current"]["workouts"], both)

        # A later correction returning to the exact old baseline cannot turn either retry into a write.
        self.apply(baseline, both)
        self.assertEqual(self.rejects_operation(second, "offline_baseline_conflict"), 409)
        replay = self.store.apply(first)
        self.assertEqual(replay, {
            "operation": {"id": first["operationId"], "appliedRevision": 2, "replayed": True},
            "current": {"date": TODAY, "revision": 4, "workouts": baseline,
                        "quickWorkout": None, "rotationCompletion": None, "exerciseSwaps": {}},
        })
        self.assertEqual(self.journal.read(), {"records": {TODAY: {"workouts": baseline}}, "revision": 4})

    def test_keyed_intent_normalizes_equivalent_encodings_and_rejects_reuse(self):
        workout = {"tuesday": {"single-arm-band-row": [
            {"reps": 6, "resistance": "external-load", "load": 15, "unit": "kg", "side": "left", "setup": "  Synthetic setup  "},
        ]}}
        original = self.operation(workout)
        self.store.apply(original)
        equivalent = deepcopy(original)
        work_set = equivalent["workouts"]["tuesday"]["single-arm-band-row"][0]
        work_set.update(load=15.0, setup="Synthetic setup", setType="work")
        self.assertTrue(self.store.apply(equivalent)["operation"]["replayed"])
        work_set["side"] = "right"
        for changed in (equivalent, {**original, "date": YESTERDAY}, {**original, "baseline": pushups(2)},
                        {**original, "quickBaseline": None, "quickWorkout": None},
                        {**original, "rotationCompletion": {"rotationId": "r", "ordinal": 0, "routineId": "a"}},
                        {**original, "writeEpoch": "x" * 32}):
            self.assertEqual(self.rejects_operation(changed, "offline_operation_reused"), 409)
        with closing(self.journal.connect()) as connection:
            stored = connection.execute("SELECT key, epoch, intent, issued_ms, outcome, revision FROM offline_operation_receipts").fetchall()
        self.assertEqual(len(stored), 1)
        key, epoch, intent, issued_ms, outcome, revision = stored[0]
        self.assertEqual((type(key), len(key), type(intent), len(intent)), (bytes, 32, bytes, 32))
        self.assertEqual((epoch, issued_ms, outcome, revision), (self.epoch, int(NOW.timestamp() * 1000), "applied", 1))

    def test_receipt_made_before_replacement_writes_keeps_its_original_fingerprint(self):
        pending = self.operation(pushups(6))
        identifier = pending["operationId"].encode("ascii")
        stored_intent = [self.epoch, self.zone.key,
                         [self.installation, TODAY, {}, pending["workouts"], None, None]]
        digest = hmac.digest(identifier, json.dumps(stored_intent, sort_keys=True, separators=(",", ":")).encode("ascii"),
                             "sha256")
        self.journal.write({TODAY: {"workouts": pending["workouts"]}}, 0)
        with closing(self.journal.connect()) as connection, connection:
            connection.execute("INSERT INTO offline_operation_receipts VALUES (?, ?, ?, ?, 'applied', 1)",
                               (sha256(identifier).digest(), self.epoch, digest, int(NOW.timestamp() * 1000)))
        result = self.store.apply(pending)
        self.assertEqual(result["operation"], {"id": pending["operationId"], "appliedRevision": 1, "replayed": True})
        self.assertEqual(self.journal.read()["revision"], 1)

    def test_keyed_replacements_commit_atomically_and_exact_retry_reads_later_edits(self):
        self.enable_swaps()
        original = {TODAY: {"steps": 0, "strength": False, "notes": "Fixture note remains"},
                    YESTERDAY: {"notes": "Other day remains"}}
        self.journal.write(original, 0)
        target = {"tuesday": {"floor-push-up": "shallow-wall-push-up"}}
        workouts = {"tuesday": {"shallow-wall-push-up": [{"reps": 6, "resistance": "bodyweight"}]}}
        pending = self.swap(target, workouts=workouts)
        result = self.store.apply(pending)
        self.assertEqual(result["current"]["exerciseSwaps"], target)
        self.assertEqual(result["current"]["workouts"], workouts)
        original[TODAY].update(workouts=workouts, exerciseSwaps=target)
        self.assertEqual(self.journal.read(), {"records": original, "revision": 2})

        different = {"tuesday": {"floor-push-up": "glute-bridge"}}
        rejected = self.operation(workouts, workouts, exerciseSwapsBaseline={}, exerciseSwaps=different, planRevision=4)
        self.assertEqual(self.rejects_operation(rejected, "offline_baseline_conflict"), 409)
        self.assertEqual(self.rejects_operation({**pending, "exerciseSwaps": different}, "offline_operation_reused"), 409)
        remove = self.operation(workouts, workouts, exerciseSwapsBaseline=target, exerciseSwaps={}, planRevision=0)
        self.assertEqual(self.store.apply(remove)["current"]["exerciseSwaps"], {})
        original[TODAY].pop("exerciseSwaps")
        self.assertEqual(self.journal.read(), {"records": original, "revision": 3})
        self.assertEqual(self.rejects_operation(rejected, "offline_baseline_conflict"), 409)
        replay = self.store.apply(pending)
        self.assertEqual(replay["operation"]["appliedRevision"], 2)
        self.assertTrue(replay["operation"]["replayed"])
        self.assertEqual(replay["current"]["exerciseSwaps"], {})
        self.assertEqual(replay["current"]["revision"], 3)

    def test_swap_only_edits_add_and_remove_a_date_and_legacy_sets_preserve_a_swap(self):
        self.enable_swaps()
        target = {"tuesday": {"floor-push-up": "glute-bridge"}}
        self.store.apply(self.swap(target))
        self.assertEqual(self.journal.read(), {"records": {TODAY: {"exerciseSwaps": target}}, "revision": 1})
        self.apply(pushups(5), {})
        self.apply({}, pushups(5))
        self.assertEqual(self.store.snapshot(include_quick=True)["exerciseSwaps"], {TODAY: target})
        self.store.apply(self.swap({}, target))
        self.assertEqual(self.journal.read(), {"records": {}, "revision": 4})

    def test_two_devices_swapping_the_same_source_cannot_both_commit(self):
        self.enable_swaps()
        ready = Barrier(2, timeout=5)
        requests = [self.swap({"tuesday": {"floor-push-up": replacement}})
                    for replacement in ("glute-bridge", "shallow-wall-push-up")]

        def replay(request):
            ready.wait()
            try:
                return self.store.apply(request)["current"]["exerciseSwaps"]
            except OfflineOperationError as error:
                return error.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(replay, requests))
        self.assertIn("offline_baseline_conflict", results)
        winner = next(result for result in results if isinstance(result, dict))
        self.assertEqual(self.journal.read(), {"records": {TODAY: {"exerciseSwaps": winner}}, "revision": 1})

    def test_retired_swap_plan_failure_stays_terminal_after_plan_is_changed_back(self):
        plan = self.enable_swaps()
        target = {"tuesday": {"floor-push-up": "glute-bridge"}}
        pending = self.swap(target, workouts=pushups(9))
        plan["revision"] = 5
        self.assertEqual(self.rejects_operation(pending, "offline_swap_plan_conflict"), 409)
        plan["revision"] = 4
        self.assertEqual(self.rejects_operation(pending, "offline_swap_plan_conflict"), 409)
        self.assertEqual(self.journal.read(), {"records": {}, "revision": 0})
        accepted = self.store.apply(self.swap(target, workouts=pushups(9)))
        self.assertEqual(accepted["current"]["exerciseSwaps"], target)

    def test_swap_additions_validate_measurements_and_dated_and_named_slots(self):
        plan = self.enable_swaps()
        plan["routines"].append({"id": "special", "exercises": [{"exerciseId": "quad-set"}]})
        plan["dateOverrides"] = {TODAY: "special"}
        for invalid in (
            {"tuesday": {"floor-push-up": "glute-bridge"}},  # Dated override differs from Tuesday's normal routine.
            {"tuesday": {"quad-set": "glute-bridge"}},  # Reps do not replace a timed hold.
            {"tuesday": {"quad-set": "unknown-hold"}},
            {"monday": {"floor-push-up": "quad-set"}},  # Target is another source in Monday's routine.
        ):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.rejects_operation(self.swap(invalid), "offline_swap_plan_conflict"), 409)
        plan["customExercises"] = [{"id": "custom-exercise"}]
        target = {"tuesday": {"quad-set": "shoulder-blade-set"}, "monday": {"floor-push-up": "custom-exercise"}}
        self.assertEqual(self.store.apply(self.swap(target))["current"]["exerciseSwaps"], target)

    def test_a_current_or_submitted_quick_workout_blocks_new_replacements_in_its_slot(self):
        self.enable_swaps()
        target = {"tuesday": {"floor-push-up": "glute-bridge"}}
        workouts = pushups(8)
        quick = {"slot": "tuesday", "exercises": [{"exerciseId": "floor-push-up", "name": "Quick press"}]}
        pending = self.swap(target, workouts=workouts, quickBaseline=None, quickWorkout=quick)
        self.assertEqual(self.rejects_operation(pending, "offline_swap_plan_conflict"), 409)
        before = self.journal.write({TODAY: {"workouts": workouts, "quickWorkout": quick, "proteinMeals": 2}}, 0)
        pending = self.operation(workouts, workouts, quickBaseline=quick, quickWorkout=None,
                                 exerciseSwapsBaseline={}, exerciseSwaps=target, planRevision=4)
        self.assertEqual(self.rejects_operation(pending, "offline_swap_plan_conflict"), 409)
        self.assertEqual(self.journal.read(), before)

    def test_keyed_requests_require_matching_quick_baseline_even_when_target_matches(self):
        workouts = pushups(3)
        quick = {"slot": "tuesday", "exercises": [{"exerciseId": "floor-push-up", "name": "Quick press"}]}
        first = self.operation(workouts, quickBaseline=None, quickWorkout=quick)
        self.assertEqual(self.store.apply(first)["current"]["quickWorkout"], quick)
        second = self.operation(workouts, workouts, quickBaseline=None, quickWorkout=quick)
        self.rejects_operation(second, "offline_baseline_conflict")
        self.store.apply(self.operation(workouts, workouts, quickBaseline=quick, quickWorkout=None))
        self.rejects_operation(second, "offline_baseline_conflict")
        self.assertIsNone(self.store.apply(first)["current"]["quickWorkout"])

    def test_keyed_rotation_conflict_cannot_later_complete_the_plan(self):
        completion = {"rotationId": "rotation", "ordinal": 0, "routineId": "routine"}
        pending = self.operation(pushups(4), rotationCompletion=completion)
        self.assertEqual(self.rejects_operation(pending, "rotation_conflict"), 409)
        self.store.read_plan = lambda _connection: {
            "rotation": {"id": "rotation", "routineIds": ["routine"], "startDate": TODAY},
        }
        self.assertEqual(self.rejects_operation(pending, "rotation_conflict"), 409)
        self.assertEqual(self.journal.read()["revision"], 0)
        corrected = self.operation(pushups(4), rotationCompletion=completion)
        written = self.store.apply(corrected)
        self.assertEqual(written["current"]["rotationCompletion"], completion)
        self.assertEqual(self.store.apply(corrected)["operation"]["appliedRevision"], 1)

    def test_concurrent_exact_keyed_requests_commit_once(self):
        pending = self.operation(pushups(5))
        ready = Barrier(2, timeout=5)

        def replay():
            ready.wait()
            return self.open_store(self.journal).apply(pending)

        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(replay) for _ in range(2)]
            results = [job.result(timeout=10) for job in jobs]
        self.assertEqual({result["operation"]["replayed"] for result in results}, {False, True})
        self.assertEqual({result["operation"]["appliedRevision"] for result in results}, {1})
        self.assertEqual(self.journal.read()["revision"], 1)

    def test_failed_receipt_insertion_rolls_back_the_day_edit(self):
        pending = self.operation(pushups(7))
        with closing(self.journal.connect()) as connection, connection:
            connection.execute("""
                CREATE TRIGGER fixture_abort BEFORE INSERT ON offline_operation_receipts
                BEGIN SELECT RAISE(ABORT, 'fixture triggers rollback'); END
            """)
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.apply(pending)
        self.assertEqual(self.journal.read(), {"revision": 0, "records": {}})
        with closing(self.journal.connect()) as connection, connection:
            connection.execute("DROP TRIGGER fixture_abort")
        self.assertEqual(self.store.apply(pending)["operation"]["appliedRevision"], 1)

    def test_expiry_prunes_receipts_without_readmitting_them_on_clock_rollback(self):
        pending = self.operation(pushups(7))
        self.store.apply(pending)
        self.apply({}, pushups(7))
        self.now += timedelta(milliseconds=OPERATION_TTL_MS)
        self.assertTrue(self.store.apply(pending)["operation"]["replayed"])
        self.now += timedelta(milliseconds=1)
        self.assertEqual(self.rejects_operation(pending, "offline_operation_expired"), 410)
        self.now = NOW
        self.rejects_operation(pending, "offline_operation_expired")
        self.now += timedelta(milliseconds=OPERATION_TTL_MS + 1)
        fresh = self.operation(pushups(4), date=YESTERDAY)
        self.store.apply(fresh)
        with closing(self.journal.connect()) as connection:
            self.assertEqual(connection.execute("SELECT issued_ms FROM offline_operation_receipts").fetchall(),
                             [(int(self.now.timestamp() * 1000),)])
        self.now = NOW
        self.rejects_operation(pending, "offline_operation_expired")
        self.assertTrue(self.store.apply(fresh)["operation"]["replayed"])
        self.assertNotIn(TODAY, self.journal.read()["records"])

    def test_receipt_capacity_does_not_evict_any_still_admissible_receipt(self):
        accepted = self.operation(pushups(5))
        self.store.apply(accepted)
        with patch("offline_workouts.MAX_OPERATION_RECEIPTS", 1):
            self.assertEqual(self.rejects_operation(self.operation(pushups(2), date=YESTERDAY),
                                                   "offline_operation_capacity"), 503)
            self.assertTrue(self.store.apply(accepted)["operation"]["replayed"])
        self.assertEqual(self.journal.read()["revision"], 1)

    def test_registration_validates_operation_clock_uuid_and_fields_as_pair(self):
        valid = self.operation(pushups(5))
        for update in (
            {key: value for key, value in valid.items() if key != "operationId"},
            {key: value for key, value in valid.items() if key != "writeEpoch"},
            {**valid, "operationId": valid["operationId"].upper()},
            {**valid, "operationId": "0.0162be80-5ff7-4923-a213-573a76c43617"},
            {**valid, "writeEpoch": True},
        ):
            with self.subTest(update=update), self.assertRaises(ValueError):
                self.store.apply(update)
        future = {**valid, "operationId": operation_id(NOW + timedelta(minutes=6))}
        self.assertEqual(self.rejects_operation(future, "offline_operation_clock"), 400)
        self.assertEqual(self.journal.read()["revision"], 0)

    def test_restore_rotates_epoch_without_reopening_old_operations(self):
        pending = self.operation(pushups(8))
        snapshots = [self.home / name for name in ("before.sqlite3", "after.sqlite3")]
        with redirect_stdout(StringIO()):
            backup(self.journal.path, snapshots[0])
            self.store.apply(pending)
            backup(self.journal.path, snapshots[1])

        for index, snapshot in enumerate(snapshots):
            with self.subTest(accepted_in_backup=bool(index)):
                path = self.home / f"restored-{index}.sqlite3"
                with snapshot.open("rb") as source, redirect_stdout(StringIO()):
                    restore(path, source)
                journal = LogStore(path)
                restored = self.open_store(journal)
                state = restored.snapshot()
                self.assertEqual(state["installation"], self.installation)
                self.assertNotEqual(state["writeEpoch"], self.epoch)
                self.assertEqual(self.open_store(journal).snapshot()["writeEpoch"], state["writeEpoch"])
                if index == 0:
                    self.rejects_operation(pending, "offline_epoch_changed", store=restored)
                    self.assertEqual(journal.read()["revision"], 0)
                else:
                    journal.write({}, 1)
                    receipt = restored.apply(pending)
                    self.assertEqual(receipt["operation"]["appliedRevision"], 1)
                    self.assertTrue(receipt["operation"]["replayed"])
                    self.assertEqual(receipt["current"]["revision"], 2)
                    self.assertEqual(receipt["current"]["workouts"], {})
                    self.rejects_operation({**pending, "writeEpoch": state["writeEpoch"]},
                                           "offline_operation_reused", store=restored)
                self.assertEqual(journal.read()["records"], {})
                updated = restored.apply(self.operation(pushups(9), writeEpoch=state["writeEpoch"]))
                self.assertEqual(updated["current"]["workouts"], pushups(9))
                self.assertEqual(self.store.snapshot()["writeEpoch"], self.epoch)

    def test_restore_upgrades_a_database_that_predates_keyed_offline_updates(self):
        database = self.home / "before-offline.sqlite3"
        journal = LogStore(database)
        journal.write({TODAY: {"workouts": pushups(6)}}, 0)
        path = self.home / "after-offline.sqlite3"
        with database.open("rb") as source, redirect_stdout(StringIO()):
            restore(path, source)
        upgraded = self.open_store(LogStore(path))
        state = upgraded.snapshot()
        self.assertEqual(state["workouts"], {TODAY: pushups(6)})
        result = upgraded.apply(self.operation(pushups(8), pushups(6), installation=state["installation"],
                                               writeEpoch=state["writeEpoch"]))
        self.assertEqual(result["current"]["revision"], 2)


class OfflineWorkoutHttpTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        home = Path(directory.name)
        password = "synthetic-offline-workouts-test-password"
        fixture_password = home / "fixture-password"
        fixture_password.write_text(password, encoding="utf-8")
        self.app = PortableApp({
            "FITNESSLOG_DB": str(home / "journal.sqlite3"),
            "FITNESSLOG_PASSWORD_FILE": str(fixture_password),
            "FITNESSLOG_TIMEZONE": "UTC",
        })
        self.origin = "http://127.0.0.1:8787"
        status, headers, _ = self.send(
            "POST", "/login", origin=self.origin,
            body=urlencode({"password": password}).encode(),
            content_type="application/x-www-form-urlencoded",
        )
        self.assertEqual(status, 303)
        self.cookie = headers["Set-Cookie"].split(";", 1)[0]

    def send(self, method, path="/api/offline-workouts", *, cookie=None, origin=None,
             site=None, body=b"", content_type="application/json", set_sides=None, swap_writes=None,
             set_notes=None, planned_set_numbers=None):
        path, _, query = path.partition("?")
        environ = {
            "REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": query, "HTTP_HOST": "127.0.0.1:8787",
            "CONTENT_TYPE": content_type, "CONTENT_LENGTH": str(len(body)), "wsgi.input": BytesIO(body),
        }
        for key, value in (("HTTP_COOKIE", cookie), ("HTTP_ORIGIN", origin), ("HTTP_SEC_FETCH_SITE", site),
                           ("HTTP_X_FITNESS_LOG_SET_SIDES", set_sides), ("HTTP_X_FITNESS_LOG_SWAP_WRITES", swap_writes),
                           ("HTTP_X_FITNESS_LOG_SET_NOTES", set_notes),
                           ("HTTP_X_FITNESS_LOG_PLANNED_SET_NUMBERS", planned_set_numbers)):
            if value is not None:
                environ[key] = value
        response = {}

        def capture(status, headers):
            response.update(status=int(status.split()[0]), headers=dict(headers))

        content = b"".join(self.app(environ, capture))
        return response["status"], response["headers"], content

    def test_owner_only_clip_index_matches_packaged_worker_projection(self):
        index_path = "/" + portable.DETAILED_DEMO_MODELS
        self.assertEqual(self.send("GET", index_path)[0], 401)
        self.assertEqual(self.send("GET", "/offline-worker.js")[0], 401)
        status, headers, encoded = self.send("GET", index_path, cookie=self.cookie)
        self.assertEqual((status, headers["Content-Type"]), (200, "application/json"))
        manifest = json.loads(encoded)
        self.assertEqual(manifest["oedb-2494"], manifest["oedb-1312"])
        self.assertEqual(manifest["oedb-1203"], manifest["double-leg-calf-raise"])
        status, _, worker = self.send("GET", "/offline-worker.js", cookie=self.cookie)
        self.assertEqual(status, 200)
        projected = re.search(rb"^const MEDIA_CLIP_MODELS = (.*);$", worker, re.MULTILINE).group(1)
        self.assertEqual(json.loads(projected), manifest)

    def test_swap_write_capability_is_opt_in_and_reports_the_exact_saved_plan_revision(self):
        day = self.app.offline_workouts.today()
        slot = ALL_WORKOUT_DAYS[day.weekday()]
        plan = self.app.routines.write({"revision": 0, "routines": [{"id": "routine", "name": "Routine", "exercises": [
            {"exerciseId": "floor-push-up", "sets": 2, "reps": 7},
        ]}], "schedule": {slot: "routine"}, "customExercises": []})
        options = {"cookie": self.cookie, "set_sides": "1"}
        plain_path = "/api/offline-workouts"
        quick_path = plain_path + "?quick=1"
        older = json.loads(self.send("GET", quick_path, **options)[2])
        self.assertNotIn("exerciseSwapWrites", older)
        self.assertNotIn("planRevision", older)
        for path, headers in ((plain_path, options), (quick_path, {"cookie": self.cookie})):
            self.assertNotIn("exerciseSwapWrites", json.loads(self.send("GET", path, swap_writes="1", **headers)[2]))
        self.assertEqual(self.send("GET", quick_path, set_sides="1", swap_writes="1")[0], 401)
        snapshot = json.loads(self.send("GET", quick_path, swap_writes="1", **options)[2])
        self.assertEqual(snapshot, {**older, "exerciseSwapWrites": 1, "planRevision": plan["revision"]})

        target = {slot: {"floor-push-up": "shallow-wall-push-up"}}
        request = {
            "installation": snapshot["installation"], "writeEpoch": snapshot["writeEpoch"], "timezone": "UTC",
            "date": day.isoformat(), "baseline": {}, "workouts": {}, "operationId": operation_id(datetime.now(UTC)),
            "exerciseSwapsBaseline": {}, "exerciseSwaps": target, "planRevision": snapshot["planRevision"],
        }
        body = json.dumps(request).encode()
        self.assertEqual(self.send("PUT", origin=self.origin, body=body, set_sides="1")[0], 401)
        self.assertEqual(self.send("PUT", origin="https://elsewhere.test", body=body, **options)[0], 403)
        self.assertEqual(self.send("PUT", origin=self.origin, body=body, cookie=self.cookie)[0], 400)
        for invalid in ({**request, "planRevision": True}, {**request, "exerciseSwapsBaseline": None},
                        {key: value for key, value in request.items() if key != "exerciseSwaps"},
                        {key: value for key, value in request.items() if key not in ("operationId", "writeEpoch")}):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.send("PUT", origin=self.origin, body=json.dumps(invalid).encode(), **options)[0], 400)
        self.assertEqual(self.app.store.read(), {"records": {}, "revision": 0})
        status, headers, content = self.send("PUT", origin=self.origin, body=body, **options)
        self.assertEqual((status, headers["Cache-Control"]), (200, "no-store"))
        self.assertEqual(json.loads(content)["current"]["exerciseSwaps"], target)
        self.assertEqual(self.app.store.read()["records"], {day.isoformat(): {"exerciseSwaps": target}})

    def test_only_owner_can_read_noncached_snapshot(self):
        self.assertEqual(self.send("GET")[0], 401)
        self.assertEqual(self.send("GET", cookie=self.cookie, origin="https://elsewhere.test")[0], 403)
        status, headers, content = self.send("GET", cookie=self.cookie)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(json.loads(content)["workouts"], {})
        self.assertEqual(self.send("HEAD", cookie=self.cookie)[2], b"")

    def test_owner_can_review_one_aged_out_workout_without_broadening_snapshot(self):
        today = self.app.offline_workouts.today()
        selected = (today - timedelta(days=56)).isoformat()
        archived = (today - timedelta(days=57)).isoformat()
        empty = (today - timedelta(days=58)).isoformat()
        selected_slot = ALL_WORKOUT_DAYS[date.fromisoformat(selected).weekday()]
        exercise = "single-arm-band-row"
        workouts = {selected_slot: {exercise: [{"reps": 6, "resistance": "band-2", "side": "left",
                    "plannedSetNumber": 2, "note": "Synthetic set note"}]}}
        quick = {"slot": selected_slot, "exercises": [{"exerciseId": exercise, "name": "Synthetic Quick Row"}]}
        marker = {"rotationId": "archived-rotation", "routineId": "archived-routine", "ordinal": 0}
        archived_swaps = {"monday": {"floor-push-up": "shallow-wall-push-up"}}
        journal = self.app.store.write({
            selected: {"workouts": workouts, "quickWorkout": quick, "notes": "Private fixture journal value"},
            archived: {"rotationCompletion": marker, "exerciseSwaps": archived_swaps},
            today.isoformat(): {"workouts": pushups(12)},
        }, 0)
        default_path = "/api/offline-workouts?quick=1"
        bulk = json.loads(self.send("GET", default_path, cookie=self.cookie)[2])
        self.assertNotIn(selected, bulk["workouts"])
        self.assertNotIn(selected, bulk["quickWorkouts"])
        self.assertEqual(list(bulk["workouts"]), [today.isoformat()])

        review_path = "/api/offline-workouts/day"
        target = f"{review_path}?date={selected}"
        headers = {"cookie": self.cookie, "set_sides": "1", "set_notes": "1", "planned_set_numbers": "1"}
        self.assertEqual(self.send("GET", target)[0], 401)
        self.assertEqual(self.send("GET", target, origin="https://elsewhere.test", **headers)[0], 403)
        self.assertEqual(self.send("GET", target, site="cross-site", **headers)[0], 403)
        self.assertEqual(self.send("PUT", target, **headers)[0], 405)
        self.assertEqual(self.send("GET", target, cookie=self.cookie)[0], 400)
        for query in ("", "?date=2026-02-30", "?date=1900-12-31", f"?date={today + timedelta(days=1)}",
                      f"?date={selected}&date={archived}", f"?date={selected}&include=all"):
            with self.subTest(query=query):
                self.assertEqual(self.send("GET", review_path + query, **headers)[0], 400)
        status, response_headers, content = self.send("GET", target, **headers)
        identity = {key: bulk[key] for key in ("installation", "writeEpoch", "timezone")}
        self.assertEqual((status, response_headers["Cache-Control"]), (200, "no-store"))
        self.assertEqual(json.loads(content), {**identity, "current": {
            "date": selected, "revision": journal["revision"], "workouts": workouts, "quickWorkout": quick,
            "rotationCompletion": None, "exerciseSwaps": {},
        }})
        self.assertEqual(self.send("HEAD", target, **headers)[2], b"")
        archives = json.loads(self.send("GET", f"{review_path}?date={archived}", **headers)[2])["current"]
        self.assertEqual((archives["rotationCompletion"], archives["exerciseSwaps"]), (marker, archived_swaps))
        self.assertEqual(json.loads(self.send("GET", f"{review_path}?date={empty}", **headers)[2]), {
            **identity, "current": {"date": empty, "revision": journal["revision"], "workouts": {},
                                    "quickWorkout": None, "rotationCompletion": None, "exerciseSwaps": {}},
        })
        self.assertEqual(self.app.store.read(), journal)

    def test_snapshot_with_sides_requires_exact_capability_for_get_and_head(self):
        today = self.app.offline_workouts.today()
        outside = (today - timedelta(days=56)).isoformat()
        day = (today - timedelta(days=1)).isoformat()
        workouts = {"monday": {"single-arm-band-row": [{"reps": 6, "resistance": "band-2", "side": "left"}]}}
        data = {outside: {"workouts": workouts}}
        self.app.store.write(data, 0)
        status, _, content = self.send("GET", cookie=self.cookie)
        self.assertEqual((status, json.loads(content)["workouts"]), (200, {}))
        data[day] = {"workouts": workouts}
        before = self.app.store.write(data, 1)

        for path in ("/api/offline-workouts", "/api/offline-workouts?quick=1"):
            with self.subTest(path=path):
                self.assertEqual(self.send("GET", path, set_sides="1")[0], 401)
                self.assertEqual(self.send("HEAD", path, cookie=self.cookie, origin="https://elsewhere.test")[0], 403)
                for capability in (None, "0", "2", "1, 1", "1 "):
                    with self.subTest(capability=capability):
                        status, headers, content = self.send("GET", path, cookie=self.cookie, set_sides=capability)
                        self.assertEqual(status, 400)
                        self.assertEqual(headers["Cache-Control"], "no-store")
                        error = json.loads(content)
                        self.assertEqual(error.keys(), {"error"})
                        self.assertIn("reopen while connected", error["error"])
                        status, head_headers, head_body = self.send("HEAD", path, cookie=self.cookie, set_sides=capability)
                        self.assertEqual((status, head_body), (400, b""))
                        self.assertEqual(head_headers["Content-Length"], headers["Content-Length"])
                status, _, content = self.send("GET", path, cookie=self.cookie, set_sides="1")
                self.assertEqual((status, json.loads(content)["workouts"]), (200, {day: workouts}))
                status, _, content = self.send("HEAD", path, cookie=self.cookie, set_sides="1")
                self.assertEqual((status, content), (200, b""))
        self.assertEqual(self.app.store.read(), before)

    def test_side_capability_protects_labeled_workout_updates_but_keeps_exact_replays(self):
        today = self.app.offline_workouts.today()
        day = today.isoformat()
        slot = ALL_WORKOUT_DAYS[today.weekday()]
        exercise = "single-arm-band-row"
        sided = {"reps": 6, "resistance": "band-2", "side": "left"}
        workouts = {slot: {exercise: [sided]}}
        quick = {"slot": slot, "exercises": [{"exerciseId": exercise, "name": "Band Row"}]}
        before = self.app.store.write({day: {"workouts": workouts, "quickWorkout": quick, "steps": 3200}}, 0)
        snapshot = json.loads(self.send("GET", "/api/offline-workouts?quick=1", cookie=self.cookie, set_sides="1")[2])
        replay = {"installation": snapshot["installation"], "timezone": snapshot["timezone"], "date": day,
                  "baseline": workouts, "workouts": workouts, "quickBaseline": quick, "quickWorkout": quick}

        def put(update, capability=None):
            return self.send("PUT", cookie=self.cookie, origin=self.origin, body=json.dumps(update).encode(), set_sides=capability)

        stripped = {slot: {exercise: [{"reps": 7, "resistance": "band-2"}]}}
        renamed_quick = {"slot": slot, "exercises": [{"exerciseId": exercise, "name": "Changed Row"}]}
        completion_only = {key: value for key, value in replay.items() if key not in ("quickBaseline", "quickWorkout")}
        completion_only["rotationCompletion"] = {"rotationId": "rotation", "routineId": "routine", "ordinal": 0}
        for changed in ({**replay, "workouts": stripped}, {**replay, "workouts": {}, "quickWorkout": None},
                        {**replay, "quickWorkout": renamed_quick}, completion_only):
            for capability in (None, "2"):
                with self.subTest(changed=changed, capability=capability):
                    status, _, content = put(changed, capability)
                    self.assertEqual(status, 400)
                    self.assertIn("side labels", json.loads(content)["error"])
                    self.assertEqual(self.app.store.read(), before)

        new_workouts = {slot: {exercise: [{**sided, "side": "right"}]}}
        update = {**replay, "workouts": new_workouts, "quickWorkout": renamed_quick}
        self.assertEqual(put({**update, "baseline": stripped}, "1")[0], 409)
        self.assertEqual(self.app.store.read(), before)
        status, _, content = put(update, "1")
        self.assertEqual((status, json.loads(content)), (200, {
            "date": day, "workouts": new_workouts, "quickWorkout": renamed_quick, "revision": 2,
        }))
        replay_status, _, replay_content = put(update)
        self.assertEqual((replay_status, json.loads(replay_content)), (status, json.loads(content)))
        self.assertEqual(self.app.store.read()["records"][day], {
            "workouts": new_workouts, "quickWorkout": renamed_quick, "steps": 3200,
        })

    def test_older_client_can_replay_side_free_day_when_other_day_has_labels(self):
        today = self.app.offline_workouts.today()
        day, historical = today.isoformat(), (today - timedelta(days=1)).isoformat()
        _, _, original = self.send("GET", cookie=self.cookie)
        with_sides = {"monday": {"single-arm-band-row": [{"reps": 7, "resistance": "band-2", "side": "left"}]}}
        self.app.store.write({historical: {"workouts": with_sides}}, 0)
        self.assertEqual(self.send("GET", cookie=self.cookie)[0], 400)
        update = {"installation": json.loads(original)["installation"], "timezone": "UTC", "date": day,
                  "baseline": {}, "workouts": pushups(5)}
        sided_update = {**update, "workouts": with_sides}
        self.assertEqual(self.send("PUT", cookie=self.cookie, origin=self.origin, body=json.dumps(sided_update).encode())[0], 400)
        status, _, content = self.send("PUT", cookie=self.cookie, origin=self.origin, body=json.dumps(update).encode())
        self.assertEqual((status, json.loads(content)), (200, {"date": day, "workouts": pushups(5), "revision": 2}))
        self.assertEqual(self.app.store.read()["records"], {
            historical: {"workouts": with_sides}, day: {"workouts": pushups(5)},
        })

    def test_replay_requires_owner_and_same_origin_and_conflicts_are_409(self):
        day = datetime.now(UTC).date().isoformat()
        self.app.store.write({day: {"steps": 3200}}, 0)
        _, _, snapshot = self.send("GET", cookie=self.cookie)
        replay = {
            "installation": json.loads(snapshot)["installation"],
            "timezone": "UTC",
            "date": day, "baseline": {}, "workouts": pushups(6),
        }
        body = json.dumps(replay).encode()
        self.assertEqual(self.send("PUT", origin=self.origin, body=body)[0], 401)
        self.assertEqual(self.send("PUT", cookie=self.cookie, body=body)[0], 403)
        self.assertEqual(self.send("PUT", cookie=self.cookie, origin="https://elsewhere.test", body=body)[0], 403)
        self.assertEqual(self.send("PUT", cookie=self.cookie, origin=self.origin, site="cross-site", body=body)[0], 403)
        self.assertEqual(self.app.store.read()["records"], {day: {"steps": 3200}})
        status, _, written = self.send("PUT", cookie=self.cookie, origin=self.origin, body=body)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(written), {"date": day, "workouts": pushups(6), "revision": 2})
        stale = json.dumps({**replay, "workouts": pushups(8)}).encode()
        status, _, conflict = self.send("PUT", cookie=self.cookie, origin=self.origin, body=stale)
        self.assertEqual(status, 409)
        self.assertNotIn("steps", json.loads(conflict))
        self.assertEqual(self.app.store.read()["records"], {day: {"steps": 3200, "workouts": pushups(6)}})

    def test_keyed_http_contract_checks_owner_origin_and_side_capability(self):
        day = self.app.offline_workouts.today().isoformat()
        private_fields = {"notes": "Private fixture", "steps": 500, "health": {"proteinG": 85}}
        swaps = {"tuesday": {"press": "single-arm-band-row"}}
        self.app.store.write({day: {**private_fields, "exerciseSwaps": swaps}}, 0)
        snapshot = json.loads(self.send("GET", cookie=self.cookie, set_sides="1")[2])
        self.assertRegex(snapshot["writeEpoch"], r"^[A-Za-z0-9_-]{32}$")
        workouts = {"tuesday": {"single-arm-band-row": [{"reps": 6, "resistance": "band-2", "side": "left"}]}}
        update = {
            "installation": snapshot["installation"], "writeEpoch": snapshot["writeEpoch"], "timezone": "UTC",
            "date": day, "baseline": {}, "workouts": workouts, "operationId": operation_id(datetime.now(UTC)),
        }
        body = json.dumps(update).encode()
        self.assertEqual(self.send("PUT", origin=self.origin, body=body, set_sides="1")[0], 401)
        self.assertEqual(self.send("PUT", cookie=self.cookie, origin="https://elsewhere.test", body=body, set_sides="1")[0], 403)
        for capability in (None, "0", "1, 1"):
            self.assertEqual(self.send("PUT", cookie=self.cookie, origin=self.origin, body=body, set_sides=capability)[0], 400)
        self.assertEqual(self.app.store.read()["revision"], 1)

        def put(payload):
            return self.send("PUT", cookie=self.cookie, origin=self.origin, body=json.dumps(payload).encode(), set_sides="1")

        status, headers, content = put(update)
        self.assertEqual((status, headers["Cache-Control"]), (200, "no-store"))
        saved = json.loads(content)
        self.assertEqual(saved, {
            "operation": {"id": update["operationId"], "appliedRevision": 2, "replayed": False},
            "current": {"date": day, "revision": 2, "workouts": workouts, "quickWorkout": None,
                        "rotationCompletion": None, "exerciseSwaps": swaps},
        })
        status, headers, content = put({**update, "operationId": operation_id(datetime.now(UTC))})
        self.assertEqual((status, headers["Cache-Control"]), (409, "no-store"))
        self.assertEqual(json.loads(content)["code"], "offline_baseline_conflict")

        self.app.store.write({day: {**private_fields, "exerciseSwaps": swaps}}, 2)
        status, _, content = put(update)
        self.assertEqual(status, 200)
        replayed = json.loads(content)
        self.assertEqual(replayed["operation"], {**saved["operation"], "replayed": True})
        self.assertEqual(replayed["current"], {**saved["current"], "revision": 3, "workouts": {}})
        self.assertEqual(self.app.store.read()["revision"], 3)


if __name__ == "__main__":
    unittest.main()
