"""Exercise owner favorites through WSGI with a disposable SQLite database."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch
from urllib.parse import urlencode, urlsplit
from wsgiref.util import setup_testing_defaults

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
from manage import backup, restore
from portable import PortableApp


PATH = "/api/exercise-favorites"
OFFLINE = "/api/offline-workouts"
HOST = "127.0.0.1:8787"
ORIGIN = f"http://{HOST}"
PASSWORD = "synthetic-exercise-favorites-test-password"
PUSH_UP = "floor-push-up"
GLUTE_BRIDGE = "glute-bridge"
HINGE = "hip-hinge"
ALIAS = "openactivity-lib-1788127154785-e8w69v"
CANONICAL = "openbody-pull-up-band-assisted-3e8addc4e3"
RETIRED = "openactivity-lib-1775591936138-we2udo"
UNLISTED = "private-favorites-fixture"


class ExerciseFavoritesTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.database = self.directory / "favorites.sqlite3"
        password_file = self.directory / "fixture-password"
        password_file.write_text(PASSWORD, encoding="ascii")
        self.settings = {"FITNESSLOG_DB": str(self.database), "FITNESSLOG_PASSWORD_FILE": str(password_file)}
        self.app = PortableApp(self.settings)
        self.cookie = self.login()

    def send(self, method="GET", target=PATH, *, cookie=None, origin=None, body=b"", app=None,
             content_type="application/json", authorization=None, fetch_site=None):
        parts = urlsplit(target)
        env = {}
        setup_testing_defaults(env)
        env.update(REQUEST_METHOD=method, PATH_INFO=parts.path, QUERY_STRING=parts.query, HTTP_HOST=HOST,
                   CONTENT_TYPE=content_type, CONTENT_LENGTH=str(len(body)))
        env["wsgi.input"] = BytesIO(body)
        for field, value in (("HTTP_COOKIE", cookie), ("HTTP_ORIGIN", origin),
                             ("HTTP_AUTHORIZATION", authorization), ("HTTP_SEC_FETCH_SITE", fetch_site)):
            if value is not None:
                env[field] = value
        response = {}

        def start_response(line, headers):
            response.update(status=int(line.split()[0]), headers=dict(headers))

        output = b"".join((app or self.app)(env, start_response))
        return response["status"], response["headers"], json.loads(output) if output else None

    def login(self, app=None):
        status, headers, _ = self.send(
            "POST", "/login", origin=ORIGIN, body=urlencode({"password": PASSWORD}).encode(), app=app,
            content_type="application/x-www-form-urlencoded",
        )
        self.assertEqual(status, 303)
        return headers["Set-Cookie"].split(";", 1)[0]

    def owner(self, method="GET", target=PATH, *, data=None, app=None, cookie=None):
        body = json.dumps(data).encode() if method == "PUT" else b""
        return self.send(method, target, cookie=cookie or self.cookie, origin=ORIGIN, body=body, app=app)

    def favorite(self, exercise_id, saved=True, **account):
        return self.owner("PUT", data={"exerciseId": exercise_id, "saved": saved}, **account)

    def favorites(self, *expected, response=None):
        status, _, result = self.owner() if response is None else response
        self.assertEqual((status, result), (200, {"exerciseIds": sorted(expected)}))

    def custom_exercises(self, *ids):
        current = self.owner(target="/api/routines")[2]
        exercises = [{"id": exercise_id, "name": "Private fixture", "equipmentGroup": "full_gym",
                      "difficulty": "advanced"} for exercise_id in ids]
        status, _, plan = self.owner("PUT", "/api/routines", data={**current, "customExercises": exercises})
        self.assertEqual(status, 200)
        return plan

    def test_owner_access_capability_same_origin_and_head(self):
        config = self.owner(target="/api/config")[2]
        self.assertIs(config["features"]["exerciseFavorites"], True)
        body = json.dumps({"exerciseId": PUSH_UP, "saved": True}).encode()
        fixture_token = self.directory / "agent-token"
        self.app.agents.tokens.issue("Favorites scope fixture", ("catalog:read", "routines:read", "workouts:write"),
                                    1, fixture_token)
        authorization = "Bearer " + fixture_token.read_text().strip()
        for method in ("GET", "HEAD", "PUT"):
            with self.subTest(method=method):
                self.assertEqual(self.send(method)[0], 401)
                self.assertEqual(self.send(method, authorization=authorization, body=body)[0], 401)
                self.assertEqual(self.send(method, cookie=self.cookie, origin="http://elsewhere.test", body=body)[0], 403)
        self.assertEqual(self.send("PUT", cookie=self.cookie, body=body)[0], 403)
        self.assertEqual(self.send("PUT", cookie=self.cookie, origin=ORIGIN, fetch_site="cross-site", body=body)[0], 403)
        self.assertEqual(self.owner("POST")[0], 405)
        self.assertEqual(self.send("GET", "/api/v1/exercise-favorites", authorization=authorization)[0], 404)
        status, headers, content = self.send(cookie=self.cookie)
        self.assertEqual((status, headers["Cache-Control"], content), (200, "no-store", {"exerciseIds": []}))
        head_status, head_headers, head_body = self.owner("HEAD")
        self.assertEqual((head_status, head_headers["Content-Length"], head_body), (200, headers["Content-Length"], None))

    def test_invalid_favorite_payloads_preserve_existing_items(self):
        self.favorites(PUSH_UP, response=self.favorite(PUSH_UP))
        valid = {"exerciseId": PUSH_UP, "saved": False}
        payloads = [None, [], {}, {"exerciseId": PUSH_UP}, {"saved": False}, {**valid, "extra": True},
                    *({**valid, "saved": value} for value in (0, 1, "false", None, {})),
                    *({**valid, "exerciseId": value} for value in (None, {}, "", "UP", "0lift", "a_b", "a/b", "é", "a" * 49))]
        for payload in payloads:
            with self.subTest(payload=payload):
                self.assertEqual(self.owner("PUT", data=payload)[0], 400)
        for method in ("GET", "HEAD", "PUT"):
            self.assertEqual(self.owner(method, PATH + "?extra=1", data=valid)[0], 400)
        duplicate = b'{"exerciseId":"floor-push-up","saved":true,"saved":false}'
        self.assertEqual(self.send("PUT", cookie=self.cookie, origin=ORIGIN, body=duplicate)[0], 400)
        for exercise_id in (RETIRED, "unlisted-favorite-fixture", "a" * 48):
            self.assertEqual(self.favorite(exercise_id)[0], 404)
            self.favorites(PUSH_UP, response=self.favorite(exercise_id, False))
        self.favorites(PUSH_UP)

    def test_catalog_redirect_and_exact_removal_of_deleted_custom_ids(self):
        self.assertEqual(self.app.agents.redirects[ALIAS], CANONICAL)
        self.favorites(CANONICAL, response=self.favorite(ALIAS))
        self.favorites(CANONICAL, response=self.favorite(ALIAS))
        self.favorites(CANONICAL, response=self.favorite(ALIAS, False))
        self.custom_exercises(ALIAS, UNLISTED)
        self.favorites(CANONICAL, ALIAS, response=self.favorite(ALIAS))
        self.favorites(CANONICAL, ALIAS, UNLISTED, response=self.favorite(UNLISTED))

        self.custom_exercises()
        self.favorites(CANONICAL, ALIAS, UNLISTED)
        self.assertEqual(self.favorite(UNLISTED)[0], 404)
        self.favorites(CANONICAL, UNLISTED, response=self.favorite(ALIAS, False))
        self.favorites(CANONICAL, UNLISTED, response=self.favorite(ALIAS, False))
        self.favorites(CANONICAL, response=self.favorite(UNLISTED, False))
        self.favorites(response=self.favorite(CANONICAL, False))

    def test_edits_from_two_independent_owner_sessions_merge(self):
        second_app = PortableApp(self.settings)
        second_cookie = self.login(second_app)

        def simultaneous(first, second):
            start = Barrier(2, timeout=4)

            def change(exercise_id, saved, app, cookie):
                start.wait()
                return self.favorite(exercise_id, saved, app=app, cookie=cookie)

            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = (pool.submit(change, *first, self.app, self.cookie),
                           pool.submit(change, *second, second_app, second_cookie))
                responses = [future.result(timeout=10) for future in futures]
            self.assertEqual([status for status, _, _ in responses], [200, 200])

        simultaneous((PUSH_UP, True), (GLUTE_BRIDGE, True))
        self.favorites(PUSH_UP, GLUTE_BRIDGE)
        simultaneous((PUSH_UP, False), (HINGE, True))
        self.favorites(GLUTE_BRIDGE, HINGE, response=self.owner(app=second_app, cookie=second_cookie))

    def test_storage_failure_rolls_back_the_favorite_write(self):
        self.favorites(PUSH_UP, response=self.favorite(PUSH_UP))
        store = self.app.exercise_favorites
        read_ids = store.read_ids

        def fail_after_insert(connection):
            self.assertEqual(read_ids(connection), sorted([GLUTE_BRIDGE, PUSH_UP]))
            raise sqlite3.OperationalError("synthetic failure before commit")

        with patch.object(store, "read_ids", side_effect=fail_after_insert):
            self.assertEqual(self.favorite(GLUTE_BRIDGE)[0], 503)
        self.favorites(PUSH_UP)
        self.favorites(GLUTE_BRIDGE, PUSH_UP, response=self.favorite(GLUTE_BRIDGE))

    def test_private_offline_projection_and_restore_preserve_journal(self):
        journal = self.owner("PUT", "/api/log", data={"revision": 0, "records": {"2026-03-16": {"steps": 4100}}})[2]
        before = self.owner(target=OFFLINE)[2]
        self.assertNotIn("favoriteExerciseIds", before)
        self.assertEqual(self.owner(target=OFFLINE + "?quick=1")[2]["favoriteExerciseIds"], [])
        self.favorites(PUSH_UP, response=self.favorite(PUSH_UP))
        self.assertEqual(self.owner(target=OFFLINE)[2], before)
        offline = self.owner(target=OFFLINE + "?quick=1")[2]
        self.assertEqual(offline["favoriteExerciseIds"], [PUSH_UP])
        self.assertEqual(self.send("GET", OFFLINE + "?quick=1")[0], 401)
        update = {"installation": offline["installation"], "timezone": offline["timezone"],
                  "date": self.app.offline_workouts.today().isoformat(), "baseline": {}, "workouts": {}}
        self.assertEqual(self.owner("PUT", OFFLINE, data={**update, "favoriteExerciseIds": []})[0], 400)
        self.assertEqual(self.owner("PUT", OFFLINE, data=update)[0], 200)
        self.favorites(PUSH_UP)
        self.assertEqual(self.owner(target="/api/log")[2], journal)

        snapshot, restored = self.directory / "backup.sqlite3", self.directory / "restored.sqlite3"
        with redirect_stdout(StringIO()):
            backup(self.database, snapshot)
            with snapshot.open("rb") as source:
                restore(restored, source)
        restored_app = PortableApp({**self.settings, "FITNESSLOG_DB": str(restored)})
        self.assertEqual(self.owner(app=restored_app)[0], 401)
        restored_owner = {"app": restored_app, "cookie": self.login(restored_app)}
        self.favorites(PUSH_UP, response=self.owner(**restored_owner))
        self.assertEqual(self.owner(target="/api/log", **restored_owner)[2], journal)
        self.favorites(response=self.favorite(PUSH_UP, False, **restored_owner))
        self.favorites(PUSH_UP)
