from contextlib import closing
from http.cookiejar import CookieJar
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, HTTPCookieProcessor, HTTPRedirectHandler, ProxyHandler, Request
from wsgiref.simple_server import make_server, WSGIRequestHandler
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from portable import PortableApp, WORKOUT_DRAFT_SCOPE_HEADER


PASSWORD = "synthetic-only session scope password"
TLS_ORIGIN = "https://fitness.example.test"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *_):
        pass


class OriginSessionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.password = self.root / "password"
        self.password.write_text(PASSWORD + "\n", encoding="utf-8")

    def app(self, name, origin=""):
        return PortableApp({"FITNESSLOG_DB": str(self.root / f"{name}.sqlite3"),
                            "FITNESSLOG_PASSWORD_FILE": str(self.password), "FITNESSLOG_ORIGIN": origin})

    def request(self, app, path, *, origin=TLS_ORIGIN, cookie="", method="GET", body=b"", sender=None):
        environ = {}
        setup_testing_defaults(environ)
        environ.update(PATH_INFO=path, REQUEST_METHOD=method, HTTP_HOST=urlsplit(origin).netloc,
                       HTTP_COOKIE=cookie, CONTENT_LENGTH=str(len(body)), **{"wsgi.input": BytesIO(body)})
        if method not in ("GET", "HEAD"):
            environ["HTTP_ORIGIN"] = sender or origin
            environ["CONTENT_TYPE"] = "application/json" if method == "PUT" else "application/x-www-form-urlencoded"
        result = []
        data = b"".join(app(environ, lambda status, headers: result.extend((int(status[:3]), dict(headers)))))
        return *result, data

    def serve(self, app):
        server = self.enterContext(make_server("127.0.0.1", 0, app, handler_class=QuietHandler))
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def remember(self, app, token, expiry):
        with closing(app.store.connect()) as connection, connection:
            connection.execute("INSERT INTO web_sessions VALUES (?, ?)", (app.token_digest(token), expiry))

    def test_same_browser_can_sign_in_and_out_of_each_loopback_port_independently(self):
        first, second = [self.serve(self.app(name)) for name in ("first", "second")]
        jar = CookieJar()
        browser = build_opener(ProxyHandler({}), HTTPCookieProcessor(jar), NoRedirect())

        def visit(origin, path="/api/log", *, password=None, method=None):
            body = urlencode({"password": password}).encode() if password is not None else None
            request = Request(origin + path, data=body, method=method, headers={"Origin": origin})
            try:
                with browser.open(request, timeout=3) as response:
                    return response.status
            except HTTPError as error:
                with error:
                    return error.code

        self.assertEqual(visit(first, "/login", password=PASSWORD), 303)
        self.assertEqual(visit(first), 200)
        self.assertEqual(visit(second), 401)
        self.assertEqual(visit(second, "/login", password=PASSWORD), 303)
        self.assertEqual((visit(first), visit(second)), (200, 200))
        self.assertEqual({cookie.name for cookie in jar}, {f"fitness_session-{urlsplit(port).port}" for port in (first, second)})
        self.assertEqual(visit(second, "/logout", method="POST"), 303)
        self.assertEqual((visit(first), visit(second)), (200, 401))

    def test_legacy_cookie_promotes_without_changing_deadline_token_or_draft_scope(self):
        origin = f"{TLS_ORIGIN}:8443"
        app = self.app("migration", origin)
        now = 1_800_000_000
        token = "Z" * 43
        self.remember(app, token, now + 601)
        legacy = f"__Host-fitness_session={token}"
        scoped = f"__Host-fitness_session-8443={token}"
        with patch("portable.time.time", return_value=now):
            status, before, _ = self.request(app, "/api/log", origin=origin, cookie=legacy)
            self.assertEqual(status, 200)
            self.assertNotIn("Set-Cookie", before)
            status, headers, _ = self.request(app, "/index.html", origin=origin, cookie=legacy)
            self.assertEqual(status, 200)
            self.assertEqual(headers["Set-Cookie"], f"{scoped}; Path=/; Max-Age=601; HttpOnly; SameSite=Strict; Secure")
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
            self.assertIn("form-action 'self'", headers["Content-Security-Policy"])
            status, after, _ = self.request(app, "/api/log", origin=origin, cookie=scoped)
            self.assertEqual(status, 200)
            self.assertEqual(after[WORKOUT_DRAFT_SCOPE_HEADER], before[WORKOUT_DRAFT_SCOPE_HEADER])
        with closing(app.store.connect()) as connection:
            self.assertEqual(connection.execute("SELECT token_digest, expires_at FROM web_sessions").fetchall(),
                             [(app.token_digest(token), now + 601)])
        with patch("portable.time.time", return_value=now + 601):
            for value in (legacy, scoped):
                status, headers, _ = self.request(app, "/", origin=origin, cookie=value)
                self.assertEqual(status, 303)
                self.assertNotIn("Set-Cookie", headers)

    def test_scoped_presence_fails_closed_and_sign_out_cannot_restore_legacy_auth(self):
        app = self.app("scoped", TLS_ORIGIN)
        another = self.app("other", f"{TLS_ORIGIN}:8443")
        legacy_name = "__Host-fitness_session"
        port_name = "__Host-fitness_session-443"
        legacy_token, current_token, other_token, invalid_token = (letter * 43 for letter in "ABCD")
        legacy, scoped = f"{legacy_name}={legacy_token}", f"{port_name}={current_token}"
        other_legacy = f"{legacy_name}={other_token}"
        for owner, token in ((app, legacy_token), (app, current_token), (another, other_token)):
            self.remember(owner, token, 1_800_000_600)

        with patch("portable.time.time", return_value=1_800_000_000):
            for value in ("", "broken", invalid_token, f"{current_token}; {scoped}"):
                self.assertEqual(self.request(app, "/api/log", cookie=f"{port_name}={value}; {legacy}")[0], 401)
            self.assertEqual(self.request(app, "/api/log", cookie=f"{legacy}; {legacy}")[0], 401)
            self.assertEqual(self.request(app, "/api/log", cookie=f"__Host-fitness_session-8443={other_token}; {legacy}")[0], 200)
            self.assertEqual(self.request(app, "/api/log", cookie=f"{scoped}; {legacy}")[0], 200)

            update = json.dumps({"records": {}, "revision": 0}).encode()
            self.assertEqual(self.request(app, "/api/log", method="PUT", body=update, cookie=scoped,
                                          sender=f"{TLS_ORIGIN}:8443")[0], 403)
            self.assertEqual(self.request(app, "/api/log", method="PUT", body=update, cookie=scoped)[0], 200)
            status, headers, _ = self.request(app, "/logout", method="POST", cookie=f"{scoped}; {legacy}; {other_legacy}")
            self.assertEqual(status, 303)
            self.assertEqual(headers["Set-Cookie"], f"{port_name}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict; Secure")
            self.assertEqual(self.request(app, "/api/log", cookie=legacy)[0], 401)
            self.assertEqual(self.request(app, "/api/log", cookie=scoped)[0], 401)
            self.assertEqual(self.request(another, "/api/log", origin=f"{TLS_ORIGIN}:8443", cookie=other_legacy)[0], 200)

    def test_trusted_ingress_can_authorize_with_its_existing_session_hook(self):
        class IngressApp(PortableApp):
            marker = object()
            allowed = True

            def session_digest(self, environ):
                return self.marker if self.allowed else None

            def has_session(self, digest):
                return digest is self.marker

            def has_session_in_transaction(self, connection, digest, now):
                return self.has_session(digest)

        app = IngressApp({"FITNESSLOG_DB": str(self.root / "ingress.sqlite3"),
                          "FITNESSLOG_PASSWORD_FILE": str(self.password), "FITNESSLOG_ORIGIN": TLS_ORIGIN})
        token = "Z" * 43
        legacy = f"__Host-fitness_session={token}"
        self.remember(app, token, 1_800_000_600)
        with patch("portable.time.time", return_value=1_800_000_000):
            status, headers, _ = self.request(app, "/", cookie=legacy)
            self.assertEqual(status, 200)
            self.assertNotIn("Set-Cookie", headers)
            self.assertEqual(self.request(app, "/api/log")[0], 200)
            self.assertEqual(self.request(app, "/login")[0], 303)
            app.allowed = False
            self.assertEqual(self.request(app, "/api/log", cookie=legacy)[0], 401)


if __name__ == "__main__":
    unittest.main()
