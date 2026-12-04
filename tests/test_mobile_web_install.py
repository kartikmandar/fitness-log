"""Verify that the owner login exposes public metadata for the same web app."""

from contextlib import closing
from html.parser import HTMLParser
from io import BytesIO
import json
from pathlib import Path
from struct import unpack_from
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import urljoin, urlsplit
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from offline_workouts import rotate_offline_write_epoch
from portable import PortableApp, WEB_RELEASE_META, WORKOUT_DRAFT_SCOPE_HEADER, web_release


ORIGIN = "https://fitness.example.test:8443"
PASSWORD = "synthetic-web-install-password"


class InstallLinks(HTMLParser):
    def __init__(self, body, address):
        super().__init__()
        self.address = address
        self.links = {}
        self.feed(body.decode("utf-8"))

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "link" and fields.get("rel") in ("manifest", "icon", "apple-touch-icon"):
            self.links[fields["rel"]] = urljoin(self.address, fields["href"])


class MobileWebInstallTests(unittest.TestCase):
    def request(self, path, *, method="GET", body=b"", cookie=None, content_type="application/x-www-form-urlencoded"):
        environ = {}
        setup_testing_defaults(environ)
        environ.update(
            REQUEST_METHOD=method,
            PATH_INFO=path,
            HTTP_HOST=urlsplit(ORIGIN).netloc,
            CONTENT_LENGTH=str(len(body)),
            **{"wsgi.input": BytesIO(body), "wsgi.url_scheme": "https"},
        )
        if body:
            environ.update(HTTP_ORIGIN=ORIGIN, CONTENT_TYPE=content_type)
        if cookie:
            environ["HTTP_COOKIE"] = cookie
        captured = []
        data = b"".join(self.app(environ, lambda status, headers: captured.extend((int(status[:3]), dict(headers)))))
        status, headers = captured
        return status, headers, data

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        password = root / "owner"
        password.write_text(PASSWORD, encoding="ascii")
        self.app = PortableApp({
            "FITNESSLOG_DB": str(root / "fitness.sqlite3"),
            "FITNESSLOG_PASSWORD_FILE": str(password),
            "FITNESSLOG_ORIGIN": ORIGIN,
        })

    def test_signed_out_and_signed_in_pages_share_the_public_install_metadata(self):
        status, headers, _ = self.request("/")
        self.assertEqual((status, headers["Location"]), (303, "/login"))
        status, headers, login = self.request("/login")
        self.assertEqual((status, headers["Cache-Control"]), (200, "no-store"))
        links = InstallLinks(login, f"{ORIGIN}/login").links
        self.assertEqual(links, {
            "manifest": f"{ORIGIN}/manifest.webmanifest",
            "icon": f"{ORIGIN}/icon.svg",
            "apple-touch-icon": f"{ORIGIN}/apple-touch-icon.png",
        })

        status, headers, manifest_bytes = self.request("/manifest.webmanifest")
        self.assertEqual((status, headers["Content-Type"]), (200, "application/manifest+json"))
        manifest = json.loads(manifest_bytes)
        self.assertEqual(manifest["display"], "standalone")
        for field in ("id", "start_url", "scope"):
            self.assertEqual(urljoin(links["manifest"], manifest[field]), f"{ORIGIN}/")
        installed_sizes = {"any": set(), "maskable": set()}
        for icon in manifest["icons"]:
            path = urlsplit(urljoin(links["manifest"], icon["src"])).path
            status, headers, data = self.request(path)
            self.assertEqual((status, headers["Content-Type"]), (200, icon["type"]))
            if icon["type"] == "image/png":
                self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
                self.assertEqual(data[12:16], b"IHDR")
                width, height, _, color_type = unpack_from(">IIBB", data, 16)
                self.assertEqual(icon["sizes"], f"{width}x{height}")
                installed_sizes[icon["purpose"]].add((width, height))
                if icon["purpose"] == "maskable":
                    self.assertEqual(color_type, 2)

        self.assertTrue({(192, 192), (512, 512)} <= installed_sizes["any"])
        self.assertIn((512, 512), installed_sizes["maskable"])

        self.assertEqual(self.request("/api/log")[0], 401)
        self.assertEqual(self.request("/api/config")[0], 401)
        self.assertEqual(self.request("/offline-worker.js")[0], 401)
        self.assertNotIn(WEB_RELEASE_META, login)
        status, headers, _ = self.request("/login", method="POST", body=f"password={PASSWORD}".encode("ascii"))
        self.assertEqual((status, headers["Location"]), (303, "/"))
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        self.assertIn("Secure", headers["Set-Cookie"])
        status, headers, main = self.request("/", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(InstallLinks(main, f"{ORIGIN}/").links, links)
        status, headers, config = self.request("/api/config", cookie=cookie)
        self.assertEqual((status, headers["Cache-Control"]), (200, "no-store"))
        release = json.loads(config)["webRelease"]
        self.assertRegex(release, r"^[a-f0-9]{64}$")
        expected = WEB_RELEASE_META.replace(b'content=""', b'content="' + release.encode("ascii") + b'"')
        self.assertIn(expected, main)
        self.assertIn(expected, self.request("/index.html", cookie=cookie)[2])

    def test_offline_navigation_uses_the_owner_login_redirect(self):
        for method in ("GET", "HEAD"):
            for path in ("/", "/offline.html"):
                with self.subTest(method=method, path=path):
                    status, headers, _ = self.request(path, method=method)
                    self.assertEqual(
                        (status, headers.get("Location"), headers.get("Cache-Control")),
                        (303, "/login", "no-store"),
                    )
            for path in ("/offline-worker.js", "/api/offline-workouts"):
                with self.subTest(method=method, path=path):
                    status, headers, _ = self.request(path, method=method)
                    self.assertEqual((status, headers.get("Cache-Control")), (401, "no-store"))

        status, headers, _ = self.request("/login", method="POST", body=f"password={PASSWORD}".encode("ascii"))
        self.assertEqual((status, headers["Location"]), (303, "/"))
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        status, headers, shell = self.request("/offline.html", cookie=cookie)
        self.assertEqual((status, headers["Cache-Control"]), (200, "no-store"))
        self.assertIn(b'name="fitness-log-offline-shell"', shell)
        status, headers, body = self.request("/offline.html", method="HEAD", cookie=cookie)
        self.assertEqual((status, headers["Cache-Control"], body), (200, "no-store", b""))

    def test_routine_draft_scope_changes_across_logins_and_database_restore(self):
        def login():
            status, headers, _ = self.request("/login", method="POST", body=f"password={PASSWORD}".encode("ascii"))
            self.assertEqual(status, 303)
            return headers["Set-Cookie"].split(";", 1)[0]

        def scope(cookie):
            status, headers, payload = self.request("/api/config", cookie=cookie)
            self.assertEqual((status, headers["Cache-Control"]), (200, "no-store"))
            value = json.loads(payload)["routineDraftScope"]
            self.assertRegex(value, r"^[a-f0-9]{64}$")
            self.assertNotIn(cookie.split("=", 1)[1], payload.decode("ascii"))
            return value

        first = login()
        second = login()
        original = scope(first)
        self.assertEqual(scope(first), original)
        self.assertNotEqual(scope(second), original)
        with closing(self.app.store.connect()) as connection, connection:
            rotate_offline_write_epoch(connection)
        self.assertNotEqual(scope(first), original)
        self.assertEqual(self.request("/logout", method="POST", cookie=first, body=b" ")[0], 303)
        self.assertEqual(self.request("/api/config", cookie=first)[0], 401)

    def test_owner_journal_rejects_a_prior_sign_in_or_restore_scope_at_the_same_revision(self):
        def login():
            status, headers, _ = self.request("/login", method="POST", body=f"password={PASSWORD}".encode("ascii"))
            self.assertEqual(status, 303)
            return headers["Set-Cookie"].split(";", 1)[0]

        def journal(cookie):
            status, headers, body = self.request("/api/log", cookie=cookie)
            self.assertEqual((status, headers["Cache-Control"]), (200, "no-store"))
            self.assertEqual(set(json.loads(body)), {"records", "revision"})
            return headers[WORKOUT_DRAFT_SCOPE_HEADER], json.loads(body)

        def write(cookie, **extra):
            body = {"records": {"2026-03-16": {"notes": "Synthetic journal entry"}}, "revision": 0, **extra}
            return self.request("/api/log", method="PUT", cookie=cookie, body=json.dumps(body).encode(),
                                content_type="application/json")

        first = login()
        original, snapshot = journal(first)
        self.assertEqual(original, json.loads(self.request("/api/config", cookie=first)[2])["routineDraftScope"])
        self.assertEqual(self.request("/logout", method="POST", cookie=first, body=b" ")[0], 303)
        self.assertEqual(self.request("/api/log", cookie=first)[0], 401)
        second = login()
        current, current_snapshot = journal(second)
        self.assertNotEqual(current, original)
        self.assertEqual(current_snapshot, snapshot)
        status, headers, _ = write(second, draftScope=original)
        self.assertEqual((status, headers[WORKOUT_DRAFT_SCOPE_HEADER]), (409, current))
        self.assertEqual(journal(second)[1], snapshot)

        with closing(self.app.store.connect()) as connection, connection:
            rotate_offline_write_epoch(connection)
        restored, restored_snapshot = journal(second)
        self.assertNotEqual(restored, current)
        self.assertEqual(restored_snapshot, snapshot)
        self.assertEqual(write(second, draftScope=current)[0], 409)
        self.assertEqual(write(second, draftScope=None)[0], 400)
        self.assertEqual(journal(second)[1], snapshot)
        status, headers, body = write(second, draftScope=restored)
        self.assertEqual((status, headers[WORKOUT_DRAFT_SCOPE_HEADER]), (200, restored))
        self.assertEqual(json.loads(body)["revision"], 1)

    def test_gateway_owner_scope_remains_usable_without_an_app_cookie(self):
        with patch.object(self.app, "has_session", return_value=True):
            status, headers, _ = self.request("/api/log")
            self.assertEqual(status, 200)
            gateway_scope = headers[WORKOUT_DRAFT_SCOPE_HEADER]
            self.assertEqual(json.loads(self.request("/api/config")[2])["routineDraftScope"], gateway_scope)
            guarded = json.dumps({"records": {}, "revision": 0, "draftScope": gateway_scope}).encode()
            self.assertEqual(self.request("/api/log", method="PUT", body=guarded, content_type="application/json")[0], 200)
            with closing(self.app.store.connect()) as connection, connection:
                rotate_offline_write_epoch(connection)
            self.assertEqual(self.request("/api/log", method="PUT", body=guarded, content_type="application/json")[0], 409)
            legacy = b'{"records":{},"revision":0}'
            status, _, body = self.request("/api/log", method="PUT", body=legacy, content_type="application/json")
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body), {"records": {}, "revision": 0})

    def test_journal_rechecks_cookie_liveness_after_request_routing(self):
        for method in ("GET", "PUT"):
            status, headers, _ = self.request("/login", method="POST", body=f"password={PASSWORD}".encode("ascii"))
            self.assertEqual(status, 303)
            cookie = headers["Set-Cookie"].split(";", 1)[0]
            scope = json.loads(self.request("/api/config", cookie=cookie)[2])["routineDraftScope"]
            dispatch = self.app.api

            def sign_out_before_transaction(environ, origin, path, operation):
                with closing(self.app.store.connect()) as connection, connection:
                    connection.execute("DELETE FROM web_sessions WHERE token_digest = ?", (self.app.session_digest(environ),))
                return dispatch(environ, origin, path, operation)

            encoded = json.dumps({"records": {}, "revision": 0, "draftScope": scope}).encode()
            with patch.object(self.app, "api", side_effect=sign_out_before_transaction):
                status, headers, _ = self.request("/api/log", method=method, cookie=cookie,
                                                  body=encoded if method == "PUT" else b"", content_type="application/json")
            self.assertEqual(status, 401)
            self.assertNotIn(WORKOUT_DRAFT_SCOPE_HEADER, headers)
        self.assertEqual(self.app.store.read(), {"records": {}, "revision": 0})

    def test_release_changes_with_web_assets_and_ignores_local_files(self):
        source = Path(self.enterContext(TemporaryDirectory()))
        style = source / "style.css"
        style.write_bytes(b"first palette")
        (source / "data").mkdir()
        catalog = source / "data" / "catalog.json"
        catalog.write_bytes(b'{"exercises":[]}')
        self.addCleanup(web_release.cache_clear)
        with patch("portable.APP", source):
            web_release.cache_clear()
            first = web_release()
            style.touch()
            (source / "local-workouts.json").write_bytes(b"{}")
            web_release.cache_clear()
            self.assertEqual(web_release(), first)
            catalog.write_bytes(b'{"exercises":[{}]}')
            web_release.cache_clear()
            second = web_release()
            self.assertNotEqual(second, first)
            style.write_bytes(b"revised palette")
            web_release.cache_clear()
            self.assertNotEqual(web_release(), second)
