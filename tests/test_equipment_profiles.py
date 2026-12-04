"""Exercise owner equipment profiles using disposable WSGI and SQLite fixtures."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlencode, urlsplit
from wsgiref.util import setup_testing_defaults

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
from equipment_profiles import EQUIPMENT_PROFILE_TAGS, EquipmentProfilesStore
from manage import backup, restore
from portable import PortableApp


PATH = "/api/equipment-profiles"
HOST = "127.0.0.1:8787"
ORIGIN = f"http://{HOST}"
EMPTY = {"revision": 0, "profiles": [], "activeId": None}
HOME = {"id": "home", "name": "Home", "equipment": ["band_anchor", "resistance_band", "stable_support"]}
TRAVEL = {"id": "travel", "name": "Travel", "equipment": []}


class EquipmentProfilesTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.database = self.directory / "profiles.sqlite3"
        self.password = "synthetic-equipment-profiles-test-password"
        password_file = self.directory / "fixture-password"
        password_file.write_text(self.password, encoding="ascii")
        self.settings = {"FITNESSLOG_DB": str(self.database), "FITNESSLOG_PASSWORD_FILE": str(password_file)}
        self.app = PortableApp(self.settings)
        self.cookie = self.login()

    def login(self, app=None):
        status, headers, _ = self.send(
            "POST", "/login", origin=ORIGIN, body=urlencode({"password": self.password}).encode(),
            app=app, content_type="application/x-www-form-urlencoded",
        )
        self.assertEqual(status, 303)
        return headers["Set-Cookie"].split(";", 1)[0]

    def send(self, method="GET", target=PATH, *, cookie=None, origin=None, body=b"", app=None,
             content_type="application/json"):
        parts = urlsplit(target)
        env = {}
        setup_testing_defaults(env)
        env.update(REQUEST_METHOD=method, PATH_INFO=parts.path, QUERY_STRING=parts.query, HTTP_HOST=HOST,
                   CONTENT_TYPE=content_type, CONTENT_LENGTH=str(len(body)))
        env["wsgi.input"] = BytesIO(body)
        if cookie is not None:
            env["HTTP_COOKIE"] = cookie
        if origin is not None:
            env["HTTP_ORIGIN"] = origin
        response = {}

        def start_response(line, headers):
            response.update(status=int(line.split()[0]), headers=dict(headers))

        output = b"".join((app or self.app)(env, start_response))
        return response["status"], response["headers"], json.loads(output) if output else None

    def owner(self, method="GET", target=PATH, *, data=None, app=None):
        body = json.dumps(data).encode() if method == "PUT" else b""
        return self.send(method, target, cookie=self.cookie, origin=ORIGIN, body=body, app=app)

    def test_owner_access_same_origin_and_head(self):
        for method in ("GET", "HEAD", "PUT"):
            with self.subTest(method=method):
                self.assertEqual(self.send(method)[0], 401)
        self.assertEqual(self.send("PUT", cookie=self.cookie, body=json.dumps(EMPTY).encode())[0], 403)
        for method in ("GET", "HEAD", "PUT"):
            with self.subTest(cross_origin_method=method):
                self.assertEqual(self.send(method, cookie=self.cookie, origin="http://elsewhere.test")[0], 403)
        self.assertEqual(self.owner("GET", PATH + "?activeId=home")[0], 400)
        self.assertEqual(self.owner("POST")[0], 405)
        status, headers, result = self.owner()
        self.assertEqual((status, result), (200, EMPTY))
        self.assertEqual(headers["Cache-Control"], "no-store")
        head_status, head_headers, head_body = self.owner("HEAD")
        self.assertEqual((head_status, head_body), (200, None))
        self.assertEqual(head_headers["Content-Length"], headers["Content-Length"])

    def test_canonical_write_noop_activation_and_stale_conflict(self):
        unsorted = {**HOME, "name": "  Home ", "equipment": list(reversed(HOME["equipment"]))}
        payload = {"revision": 0, "profiles": [unsorted, TRAVEL], "activeId": "home"}
        status, _, first = self.owner("PUT", data=payload)
        self.assertEqual((status, first), (200, {"revision": 1, "profiles": [HOME, TRAVEL], "activeId": "home"}))
        self.assertEqual(self.owner("PUT", data={**payload, "revision": 1})[2], first)
        self.assertEqual(self.owner("PUT", data=payload)[0], 409)

        second = self.owner("PUT", data={**first, "activeId": "travel"})[2]
        self.assertEqual(second, {**first, "revision": 2, "activeId": "travel"})
        self.assertEqual(self.owner("PUT", data={**second, "profiles": [HOME]})[0], 400)
        third = self.owner("PUT", data={**second, "profiles": [HOME], "activeId": None})[2]
        self.assertEqual(third, {"revision": 3, "profiles": [HOME], "activeId": None})
        self.assertEqual(EquipmentProfilesStore(self.app.store.connect).read(), third)

    def test_valid_tags_and_boundaries(self):
        listing = json.loads((APP / "data/catalog.json").read_text(encoding="utf-8"))
        catalog_tags = {tag for exercise in listing["exercises"] for tag in (exercise.get("equipment") or [])}
        # Owner profiles survive catalog removals and keep accepting previously offered equipment.
        previously_offered = {"balance_pad", "monkey_bars", "sled_strap"}
        expected = (catalog_tags - {"bodyweight", "other"}) | {"band_anchor", "stable_support"} | previously_offered
        self.assertEqual(set(EQUIPMENT_PROFILE_TAGS), expected)
        profiles = [
            {"id": "a" * 48, "name": f" {'N' * 60} ", "equipment": sorted(expected, reverse=True)},
            *({"id": f"profile-{index}", "name": f"Profile {index}", "equipment": []} for index in range(7)),
        ]
        status, _, result = self.owner("PUT", data={**EMPTY, "profiles": profiles})
        self.assertEqual(status, 200)
        self.assertEqual(result["profiles"], [{**profiles[0], "name": "N" * 60, "equipment": sorted(expected)}, *profiles[1:]])
        self.assertEqual(result["activeId"], None)
        self.assertEqual(self.owner()[2], result)

    def test_invalid_profiles_do_not_change_revision_or_data(self):
        invalid_profiles = (
            None, {}, [HOME, HOME], [None], [{**HOME, "extra": True}], [{"id": "home", "name": "Home"}],
            *([{**HOME, "id": value}] for value in ("Home", "1home", "home/second", "h" * 49, None)),
            *([{**HOME, "name": value}] for value in ("\t\n ", "x" * 61, 60)),
            *([{**HOME, "equipment": value}] for value in (
                "resistance_band", ["resistance_band", "resistance_band"], ["Resistance_Band"],
                ["bodyweight"], ["other"], ["unknown-tag"], [True], [{}],
            )),
            [{**HOME, "id": f"profile-{index}"} for index in range(9)],
        )
        invalid = [
            None, {}, {**EMPTY, "extra": None}, {**EMPTY, "revision": True}, {**EMPTY, "revision": -1},
            {**EMPTY, "activeId": "home"}, {**EMPTY, "activeId": []},
            *({**EMPTY, "profiles": profiles} for profiles in invalid_profiles),
        ]
        for payload in invalid:
            with self.subTest(payload=payload):
                self.assertEqual(self.owner("PUT", data=payload)[0], 400)
        self.assertEqual(self.owner()[2], EMPTY)

    def test_request_body_limit(self):
        payload = json.dumps(EMPTY).encode()
        body = payload + b" " * (32 * 1024 - len(payload))
        self.assertEqual(self.send("PUT", cookie=self.cookie, origin=ORIGIN, body=body)[0], 200)
        self.assertEqual(self.send("PUT", cookie=self.cookie, origin=ORIGIN, body=body + b" ")[0], 413)
        self.assertEqual(self.owner()[2], EMPTY)

    def test_competing_edits_commit_only_one_document(self):
        candidates = [{**EMPTY, "profiles": [profile], "activeId": profile["id"]} for profile in (HOME, TRAVEL)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda payload: self.owner("PUT", data=payload), candidates))
        self.assertCountEqual([status for status, _, _ in results], [200, 409])
        winner = next(payload for status, _, payload in results if status == 200)
        self.assertEqual(winner["revision"], 1)
        self.assertEqual(self.owner()[2], winner)

    def test_profiles_are_isolated_and_survive_restart_and_database_restore(self):
        unrelated = {
            "/api/log": {"revision": 0, "records": {"2026-03-16": {"steps": 4100}}},
            "/api/preferences": {"revision": 0, "targets": {"dailySteps": 7000}},
            "/api/routines": {"revision": 0, "routines": [{"id": "routine", "name": "Routine", "exercises": []}],
                              "schedule": {"monday": "routine"}, "customExercises": []},
        }
        saved = {}
        for path, payload in unrelated.items():
            status, _, saved[path] = self.owner("PUT", path, data=payload)
            self.assertEqual(status, 200)
        status, _, equipment_profiles = self.owner("PUT", data={**EMPTY, "profiles": [HOME], "activeId": "home"})
        self.assertEqual(status, 200)
        self.assertEqual(self.owner(app=PortableApp(self.settings))[2], equipment_profiles)

        snapshot, restored = self.directory / "backup.sqlite3", self.directory / "restored.sqlite3"
        with redirect_stdout(StringIO()):
            backup(self.database, snapshot)
            with snapshot.open("rb") as source:
                restore(restored, source)
        restored_app = PortableApp({**self.settings, "FITNESSLOG_DB": str(restored)})
        restored_cookie = self.login(restored_app)
        self.assertEqual(self.send(cookie=restored_cookie, origin=ORIGIN, app=restored_app)[2], equipment_profiles)
        for path, original in saved.items():
            with self.subTest(path=path):
                self.assertEqual(self.owner(target=path)[2], original)
                self.assertEqual(self.send(target=path, cookie=restored_cookie, origin=ORIGIN, app=restored_app)[2], original)
