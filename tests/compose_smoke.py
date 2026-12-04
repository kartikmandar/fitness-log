"""Exercise the Docker installation with synthetic data and separate volumes."""

import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import http.cookiejar
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import tempfile
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener
from uuid import uuid4

from compose_package import REVISION_LABEL, image_archive_ids


ROOT = Path(__file__).resolve().parents[1]
SEED_PASSWORD = (
    "import os,sys; p='/data/owner-password'; "
    "f=os.fdopen(os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb'); "
    "f.write(sys.stdin.buffer.read()); f.close()"
)
VERIFY_MODES = (
    "import os,stat; from pathlib import Path; "
    "catalog=Path('/app/data/catalog.json'); private=Path('/data').stat(); "
    "assert os.geteuid()==10001 and catalog.stat().st_uid==0; "
    "assert catalog.is_file() and os.access(catalog,os.R_OK) and not (catalog.stat().st_mode & 0o022); "
    "assert private.st_uid==10001 and stat.S_IMODE(private.st_mode)==0o700"
)
READ_FIXTURE_ROWS = """
import json, os, sqlite3, sys
from contextlib import closing
from pathlib import Path
database = Path(os.environ["FITNESSLOG_DB"])
with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
    print(json.dumps(connection.execute(sys.argv[1]).fetchall(), default=bytes.hex))
"""
AGENT_RECEIPTS = """
SELECT operation, request_key, token_id, occurred_at, fingerprint, receipt
FROM agent_write_receipts ORDER BY operation, request_key
"""
AGENT_CREDENTIAL_STATE = "SELECT id, revoked_at FROM agent_tokens ORDER BY id"
OWNER_SESSION_COUNT = "SELECT COUNT(*) FROM web_sessions"
AGENT_ACTIVITY = "/api/agent-credentials/activity"


def inspect_prebuilt_image(expected, config, inspect, required_platform=None):
    service = config.get("services", {}).get("app", {})
    name = service.get("image", "")
    tag = re.fullmatch(r"fitness-log-local:([0-9a-f]{12})-(arm64|amd64)", name)
    if not tag:
        raise ValueError("Use a generated Fitness Log release image override.")
    platform = f"linux/{tag[2]}"
    if required_platform and platform != required_platform:
        raise ValueError(f"This engine check requires an image package for {required_platform}.")
    app = expected["services"]["app"]
    app.pop("build")
    app.update(image=name, platform=platform, pull_policy="never")
    if config != expected:
        raise ValueError("The shipped-image override may only select the local image and platform without a build or pull.")
    inspected = inspect(name)
    if inspected.returncode:
        raise ValueError(f"Load the matching release image {name} before the Compose check.")
    image, = json.loads(inspected.stdout)
    revision = (image.get("Config", {}).get("Labels") or {}).get(REVISION_LABEL, "")
    if (f'{image.get("Os")}/{image.get("Architecture")}' != platform or
            not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", revision) or
            not revision.startswith(tag[1])):
        raise ValueError(f"Loaded image does not match the platform and public revision for {name}.")
    return name, image, revision


@contextmanager
def installation(*, public_origin="", image_override=None, required_image_platform=None):
    project = "fitness-smoke-" + secrets.token_hex(4)
    with socket.socket() as test_socket:
        test_socket.bind(("127.0.0.1", 0))
        port = test_socket.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    env = {
        **os.environ,
        "FITNESSLOG_PORT": str(port),
        "FITNESSLOG_ORIGIN": public_origin,
        "FITNESSLOG_BIND_ADDRESS": "127.0.0.1",
        "FITNESSLOG_TIMEZONE": "Asia/Kolkata",
        "FITNESSLOG_UNITS": "imperial",
        "FITNESSLOG_HEALTH_TOKEN_FILE": "",
    }

    base = ["--env-file", os.devnull, "-p", project, "-f", str(ROOT / "compose.yaml")]
    files = []
    if image_override:
        files.extend(("-f", str(image_override)))

    def compose(*args, input=None, check=True, capture_output=False):
        return subprocess.run(
            ["docker", "compose", *base, *files, *args], cwd=ROOT, env=env,
            input=input, check=check, timeout=240, capture_output=capture_output,
        )

    if image_override:
        expected = json.loads(subprocess.run(
            ["docker", "compose", *base, "config", "--format", "json"], cwd=ROOT, env=env,
            check=True, timeout=60, capture_output=True,
        ).stdout)
        config = json.loads(compose("config", "--format", "json", capture_output=True).stdout)
        def inspect(name):
            return subprocess.run(["docker", "image", "inspect", name], cwd=ROOT, env=env,
                                  timeout=60, capture_output=True)

        name, image, revision = inspect_prebuilt_image(expected, config, inspect, required_image_platform)
        if required_image_platform:
            archive = Path(image_override).with_name(f"fitness-log-image-{image['Architecture']}.tar.gz")
            if not archive.is_file():
                raise ValueError(f"Keep {archive.name} next to the generated Compose override.")
            if image.get("Id") not in image_archive_ids(archive, name, required_image_platform, revision):
                raise ValueError(f"Loaded image {name} does not match its adjacent package archive.")
    try:
        if not image_override:
            compose("build")
        yield compose, origin
    except Exception:
        compose("logs", "--tail", "60", check=False)
        raise
    finally:
        images = () if image_override else ("--rmi", "local")
        compose("down", "--volumes", "--remove-orphans", *images, check=False)


def loopback_opener(*handlers):
    # These synthetic fixtures reach only the engine's published loopback ports.
    return build_opener(ProxyHandler({}), *handlers)


def request(client, origin, path, *, body=None, method=None, headers=None, status=200, timeout=8):
    req = Request(origin + path, data=body, method=method, headers=headers or {})
    try:
        response = client.open(req, timeout=timeout)
    except HTTPError as error:
        response = error
    with response:
        payload = response.read()
        if response.code != status:
            raise AssertionError(f"{req.get_method()} {path}: expected {status}, got {response.code}.")
        return payload


def wait_for_http_health(client, origin, *, wait_seconds=30):
    # Compose's health check comes from inside the container. Host forwarding
    # can still be reconnecting after the container starts or is replaced.
    deadline = monotonic() + wait_seconds
    last_error = None
    while (remaining := deadline - monotonic()) > 0:
        try:
            health = json.loads(request(client, origin, "/healthz", timeout=min(2, remaining)))
        except (URLError, TimeoutError, ConnectionError) as error:
            last_error = error
            if (remaining := deadline - monotonic()) > 0:
                sleep(min(0.25, remaining))
        else:
            if not isinstance(health, dict) or health.get("status") != "ok":
                raise AssertionError("Unexpected health response on the published Compose port.")
            return
    raise AssertionError("The published Compose port never became reachable from the host.") from last_error


def owner_login(origin, password):
    browser = loopback_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
    form = urlencode({"password": password}).encode("utf-8")
    page = request(browser, origin, "/login", body=form, headers={
        "Origin": origin, "Content-Type": "application/x-www-form-urlencoded",
    })
    if b"Fitness Log" not in page:
        raise AssertionError("Owner login did not reach the app.")
    return browser


def fixture_rows(compose, query):
    result = compose("exec", "-T", "app", "python", "-c", READ_FIXTURE_ROWS, query, capture_output=True)
    return json.loads(result.stdout)


def get_json(browser, origin, path, *, headers=None):
    return json.loads(request(browser, origin, path, headers=headers))


def save_json(browser, origin, path, payload, *, browser_origin=None, extra_headers=None, status=200):
    headers = {"Origin": browser_origin or origin, "Content-Type": "application/json"}
    headers.update(extra_headers or {})
    result = request(browser, origin, path, method="PUT", body=json.dumps(payload).encode(),
                     headers=headers, status=status)
    return json.loads(result)


def operation_id():
    return f"{int(datetime.now(timezone.utc).timestamp() * 1000)}.{uuid4()}"


def smoke_health_pairing(image_override=None, required_image_platform=None):
    public_origin = "https://health-pairing.example.test"
    host = urlsplit(public_origin).netloc
    with installation(public_origin=public_origin, image_override=image_override,
                      required_image_platform=required_image_platform) as (compose, upstream):
        password = secrets.token_urlsafe(24)
        compose("run", "--rm", "--no-deps", "-T", "app", "python", "-c", SEED_PASSWORD, input=password.encode())
        compose("up", "-d", "--wait", "--wait-timeout", "60")
        wait_for_http_health(loopback_opener(), upstream)
        port = urlsplit(upstream).port

        def through_proxy(method, path, status, *, origin=None, cookie=None, bearer=None, json_data=None, form=None, key=None):
            headers = {"Host": host}
            body = None
            if origin:
                headers["Origin"] = origin
            if cookie:
                headers["Cookie"] = cookie
            if bearer:
                headers["Authorization"] = f"Bearer {bearer}"
            if key:
                headers["Idempotency-Key"] = key
            if json_data is not None:
                headers["Content-Type"] = "application/json"
                body = json.dumps(json_data)
            if form is not None:
                headers["Content-Type"] = "application/x-www-form-urlencoded"
                body = urlencode(form)
            with closing(HTTPConnection("127.0.0.1", port, timeout=8)) as connection:
                connection.request(method, path, body=body, headers=headers)
                response = connection.getresponse()
                content = response.read()
                assert response.status == status, (method, path, response.status, status)
                payload = json.loads(content) if "application/json" in (response.headers.get("Content-Type") or "") else None
                return payload, response.headers

        devices = "/api/health-devices"
        coverage = "/api/health-coverage"
        register = "/api/v1/health/enroll"
        apple = {"provider": "healthkit"}
        through_proxy("GET", devices, 401)
        through_proxy("GET", coverage, 401)
        _, login = through_proxy("POST", "/login", 303, origin=public_origin, form={"password": password})
        assert "; Secure" in login["Set-Cookie"]
        owner = login["Set-Cookie"].split(";", 1)[0]
        assert through_proxy("GET", devices, 200, cookie=owner)[0] == {"enabled": True, "devices": []}
        through_proxy("POST", devices, 403, cookie=owner, json_data=apple)
        invitation, code_header = through_proxy("POST", devices, 201, origin=public_origin, cookie=owner, json_data=apple)
        assert code_header["Cache-Control"] == "no-store"
        assert re.fullmatch(r"p1_[A-Za-z0-9_-]{32}", invitation["code"])
        through_proxy("POST", register, 403, bearer=invitation["code"], origin=public_origin, json_data=apple)
        device, key_header = through_proxy("POST", register, 201, bearer=invitation["code"], json_data=apple)
        assert key_header["Cache-Control"] == "no-store"
        assert device["provider"] == "healthkit" and device["timezone"] == "Asia/Kolkata"
        through_proxy("POST", register, 401, bearer=invitation["code"], json_data=apple)
        through_proxy("GET", devices, 401, bearer=device["token"])
        capabilities = "/api/v1/health/capabilities"
        through_proxy("GET", capabilities, 401, cookie=owner)
        assert through_proxy("GET", capabilities, 200, bearer=device["token"])[0] == {
            "sleepStages": True, "micronutrients": True, "expandedMicronutrients": True,
            "hrvRmssd": True, "recordedTotalEnergy": True, "reportingTimezone": device["timezone"],
        }
        date = "2024-01-03"
        stages = {"sleepLightMinutes": 220, "sleepDeepMinutes": 80, "sleepRemMinutes": 90, "sleepAwakeMinutes": 0}
        payload = {
            "sequence": 1, "timezone": device["timezone"],
            "days": {date: {"steps": 4001, "health": {**stages, "heartRateVariabilityMs": 55.25}}},
        }
        batch_headers = {"bearer": device["token"], "json_data": payload, "key": "synthetic-pairing-receipt"}
        batches = "/api/v1/health/batches"
        declined, declined_headers = through_proxy(
            "POST", batches, 400, bearer=device["token"], key="synthetic-old-timezone",
            json_data={**payload, "timezone": "Europe/Rome"},
        )
        assert declined == {
            "error": "The reporting timezone must match this Fitness Log installation.",
            "code": "health_reporting_timezone_changed", "reportingTimezone": device["timezone"],
            "expectedSequence": 1,
        }
        assert declined_headers["Cache-Control"] == "no-store"
        receipt, _ = through_proxy("POST", batches, 200, **batch_headers)
        saved = through_proxy("GET", devices, 200, cookie=owner)[0]["devices"]
        assert len(saved) == 1 and saved[0]["deviceId"] == device["deviceId"]
        assert saved[0]["lastSync"] == receipt["lastSync"] and saved[0]["revokedAt"] is None
        assert saved[0]["hasReadings"] is True
        assert set(saved[0]) == {"deviceId", "provider", "registeredAt", "lastSync", "revokedAt", "hasReadings"}
        revocation = f"{devices}/{device['deviceId']}/revoke"
        assert through_proxy("POST", revocation, 200, cookie=owner, origin=public_origin)[0] == {"revoked": True}
        through_proxy("POST", batches, 401, **batch_headers)
        through_proxy("GET", capabilities, 401, bearer=device["token"])
        history = through_proxy("GET", f"/api/health-data?start={date}&end={date}", 200, cookie=owner)[0]
        assert history["days"][date]["steps"]["value"] == 4001
        for field, value in stages.items():
            reading = history["days"][date][field]
            assert (reading["value"], reading["deviceId"]) == (value, device["deviceId"])
        android = {"provider": "health-connect"}
        code = through_proxy("POST", devices, 201, origin=public_origin, cookie=owner, json_data=android)[0]["code"]
        android_device, _ = through_proxy("POST", register, 201, bearer=code, json_data=android)
        android_metrics = {"waterMl": 750.5, "proteinG": 28.125, "sugarG": 0,
                           "bloodGlucoseMgDl": 99.5, "hrvRmssdMs": 41.75, "totalEnergyKcal": 0,
                           "potassiumMg": 141.125, "magnesiumMg": 0, "zincMg": 2.5, "vitaminCMg": 25}
        batch = {**payload, "days": {date: {"health": {**android_metrics, "totalEnergyCoverageSeconds": 32_400}}}}
        through_proxy("POST", batches, 200, bearer=android_device["token"], json_data=batch, key="synthetic-nutrition-receipt")
        read_path = f"/api/health-data?start={date}&end={date}&preferProvider=healthkit"
        health = through_proxy("GET", read_path, 200, cookie=owner)[0]["days"][date]
        for field, value in android_metrics.items():
            assert (health[field]["value"], health[field]["provider"]) == (value, "health-connect")
        assert health["totalEnergyKcal"]["coverageSeconds"] == 32_400
        assert health["totalEnergyKcal"]["reportingDaySeconds"] == 86_400
        assert "totalEnergyCoverageSeconds" not in health
        assert (health["heartRateVariabilityMs"]["value"], health["heartRateVariabilityMs"]["provider"]) == (55.25, "healthkit")
        assert "dietaryEnergyKcal" not in health and health["sleepRemMinutes"]["provider"] == "healthkit"
        expected_day = {"days": 1, "firstDate": date, "lastDate": date}
        assert through_proxy("GET", coverage, 200, cookie=owner)[0] == {
            "source": "journal", "deviceId": None, "reportingTimezone": "Asia/Kolkata", "periods": [],
        }
        for paired, fields in ((device, ["steps", "heartRateVariabilityMs", *stages]), (android_device, android_metrics)):
            path = f"{coverage}?deviceId={paired['deviceId']}"
            through_proxy("GET", path, 401, bearer=android_device["token"])
            summary, headers = through_proxy("GET", path, 200, cookie=owner)
            assert headers["Cache-Control"] == "no-store"
            assert summary == {
                "source": paired["provider"], "deviceId": paired["deviceId"], "reportingTimezone": "Asia/Kolkata",
                "periods": [{"timezone": "Asia/Kolkata", **expected_day,
                             "metrics": [{"metric": field, **expected_day} for field in sorted(fields)]}],
            }
        for paired, metric, value in ((device, "steps", 4001), (device, "sleepAwakeMinutes", 0),
                                      (android_device, "sugarG", 0), (android_device, "magnesiumMg", 0)):
            query = urlencode({"deviceId": paired["deviceId"], "timezone": "Asia/Kolkata", "metric": metric,
                               "through": date})
            path = f"{coverage}/readings?{query}"
            through_proxy("GET", path, 401, bearer=android_device["token"])
            page, headers = through_proxy("GET", path, 200, cookie=owner)
            assert headers["Cache-Control"] == "no-store"
            assert page == {"source": paired["provider"], "deviceId": paired["deviceId"],
                            "timezone": "Asia/Kolkata", "metric": metric,
                            "readings": [{"date": date, "value": value}], "nextBefore": None}
        query = urlencode({"deviceId": android_device["deviceId"], "timezone": "Asia/Kolkata", "metric": "totalEnergyKcal"})
        page = through_proxy("GET", f"{coverage}/readings?{query}", 200, cookie=owner)[0]
        assert page["readings"] == [{"date": date, "value": 0, "coverageSeconds": 32_400, "reportingDaySeconds": 86_400}]
        journal = through_proxy("PUT", "/api/log", 200, cookie=owner, origin=public_origin,
                                json_data={"revision": 0, "records": {date: {"weight": 78.9}}})[0]
        removal = f"{devices}/{device['deviceId']}/remove-readings"
        preview = through_proxy("GET", removal, 200, cookie=owner)[0]
        assert preview == {"deviceId": device["deviceId"], "provider": "healthkit", "dates": 1,
                           "firstDate": date, "lastDate": date, "metrics": 6, "hasReadings": True}
        removed = through_proxy("POST", removal, 200, cookie=owner, origin=public_origin,
                                json_data={"deviceSuffix": device["deviceId"][-6:]})[0]
        after = through_proxy("GET", read_path, 200, cookie=owner)[0]
        assert removed == {"removed": True, "revision": after["revision"]}
        assert after["days"][date] == {field: health[field] for field in android_metrics}
        assert through_proxy("GET", "/api/log", 200, cookie=owner)[0] == journal
        assert through_proxy("GET", f"{coverage}?deviceId={device['deviceId']}", 200, cookie=owner)[0]["periods"] == []
        through_proxy("POST", batches, 401, **batch_headers)
    print("Docker health pairing passed for retained and removed readings, including sleep stages, nutrition, HRV, and recorded energy.")


def main(image_override=None, required_image_platform=None):
    with tempfile.TemporaryDirectory(prefix="fitness-recovery-") as test_dir:
        snapshot = Path(test_dir) / "snapshot.sqlite3"
        with installation(image_override=image_override, required_image_platform=required_image_platform) as (compose, origin):
            password = secrets.token_urlsafe(24)
            compose("run", "--rm", "--no-deps", "-T", "app", "python", "-c", VERIFY_MODES)
            compose("run", "--rm", "--no-deps", "-T", "app", "python", "-c", SEED_PASSWORD,
                    input=password.encode())
            compose("up", "-d", "--wait", "--wait-timeout", "60")
            public = loopback_opener()
            wait_for_http_health(public, origin)
            request(public, origin, "/api/log", status=401)
            request(public, origin, "/api/preferences", status=401)
            request(public, origin, "/api/exercise-favorites", status=401)
            request(public, origin, "/api/health-devices", status=401)
            request(public, origin, "/api/agent-credentials", status=401)
            request(public, origin, AGENT_ACTIVITY, status=401)
            request(public, origin, "/agent-credentials.js", status=401)
            request(public, origin, "/install-app.js", status=401)
            for asset in ("manifest.webmanifest", "icon-192.png", "icon-512.png", "icon-maskable-512.png"):
                request(public, origin, f"/{asset}")
            request(public, origin, "/health-devices.js", status=401)
            request(public, origin, "/getting-started.js", status=401)
            request(public, origin, "/quick-exercise-picker.js", status=401)
            request(public, origin, "/api/offline-workouts", status=401)
            request(public, origin, "/api/offline-workouts?quick=1", status=401)
            request(public, origin, "/offline-quick.js", status=401)
            request(public, origin, "/offline-worker.js", status=401)
            request(public, origin, "/data/CATALOG-LICENSES.txt", status=401)
            request(public, origin, "/animations/viewer.js", status=401)
            for asset in ("motion-benchmark.html", "motion-benchmark.js", "motion-benchmark.css"):
                request(public, origin, f"/{asset}", status=401)
            request(public, origin, "/animations/shoulder-blade-set.glb", headers={"Accept-Encoding": "gzip"}, status=401)
            request(public, origin, "/api/log", headers={"Host": "invalid.example"}, status=403)
            browser = owner_login(origin, password)
            assert get_json(browser, origin, "/api/health-devices") == {"enabled": False, "devices": []}
            request(browser, origin, "/health-devices.js")
            request(browser, origin, "/health-devices.css")
            request(browser, origin, "/agent-credentials.js")
            request(browser, origin, "/agent-credentials.css")
            request(browser, origin, "/install-app.js")
            config = get_json(browser, origin, "/api/config")
            draft_scope = config["routineDraftScope"]
            assert re.fullmatch(r"[a-f0-9]{64}", draft_scope)
            assert config["timezone"] == "Asia/Kolkata" and config["units"] == "imperial"
            assert get_json(browser, origin, "/api/log")["records"] == {}
            assert get_json(browser, origin, "/api/routines")["routines"] == []
            favorites = "/api/exercise-favorites"
            assert config["features"]["exerciseFavorites"] is True
            assert get_json(browser, origin, favorites) == {"exerciseIds": []}
            saved_favorites = save_json(browser, origin, favorites, {"exerciseId": "floor-push-up", "saved": True})
            assert saved_favorites == {"exerciseIds": ["floor-push-up"]}
            assert get_json(browser, origin, "/api/offline-workouts?quick=1")["favoriteExerciseIds"] == saved_favorites["exerciseIds"]
            device_copy = get_json(browser, origin, "/api/offline-workouts")
            assert device_copy["timezone"] == "Asia/Kolkata" and device_copy["workouts"] == {}
            assert device_copy["units"] == "imperial"
            preferences = "/api/preferences"
            assert get_json(browser, origin, preferences) == {"revision": 0, "targets": {}}
            target = {"dailySteps": 7500}
            assert save_json(browser, origin, preferences, {"revision": 0, "targets": target}) == {
                "revision": 1, "targets": target,
            }
            saved_preferences = save_json(browser, origin, preferences, {
                "revision": 1, "displayUnits": "metric", "setupDismissed": True,
            })
            assert saved_preferences == {
                "revision": 2, "targets": target, "displayUnits": "metric", "setupDismissed": True,
            }
            save_json(browser, origin, preferences, {"revision": 1, "displayUnits": None}, status=409)
            assert save_json(browser, origin, preferences, {
                "revision": 2, "tracking": {"nutrition": False, "recovery": True},
            }) == {**saved_preferences, "revision": 3, "tracking": {"nutrition": False, "recovery": True}}
            save_json(browser, origin, preferences, {"revision": 2, "tracking": {"nutrition": True}}, status=409)
            saved_preferences = save_json(browser, origin, preferences, {
                "revision": 3, "tracking": {"health": False, "recovery": None},
            })
            assert saved_preferences == {
                "revision": 4, "targets": target, "displayUnits": "metric", "setupDismissed": True,
                "tracking": {"health": False, "nutrition": False},
            }
            additional_targets = {"proteinMealsPerDay": 2, "produceMealsPerDay": 3, "weightGrams": 73500}
            saved_preferences = save_json(browser, origin, preferences, {
                "revision": 4, "targetChanges": additional_targets,
            })
            assert saved_preferences == {
                "revision": 5, "targets": {**target, **additional_targets}, "displayUnits": "metric",
                "setupDismissed": True, "tracking": {"health": False, "nutrition": False},
            }
            save_json(browser, origin, preferences, {"revision": 4, "targets": target}, status=409)
            assert save_json(browser, origin, preferences, {"revision": 5, "targets": target}) == saved_preferences
            weekly_muscles = {"abdominals": 8, "lats": 10}
            expected_preferences = {**saved_preferences, "revision": 6, "muscleSetTargets": weekly_muscles}
            saved_preferences = save_json(browser, origin, preferences, {
                "revision": 5, "muscleSetTargetChanges": weekly_muscles,
            })
            assert saved_preferences == expected_preferences
            save_json(browser, origin, preferences, {"revision": 5, "muscleSetTargetChanges": {"lats": None}}, status=409)
            assert get_json(browser, origin, "/api/log")["records"] == {}
            assert get_json(browser, origin, "/api/config") == config
            assert get_json(browser, origin, "/api/offline-workouts")["units"] == "metric"
            assert b'id="getting-started"' in request(browser, origin, "/")
            assert b'motion-benchmark.html' in request(browser, origin, "/")
            for asset in ("motion-benchmark.html", "motion-benchmark.js", "motion-benchmark.css"):
                request(browser, origin, f"/{asset}")
            request(browser, origin, "/getting-started.js")
            request(browser, origin, "/getting-started.css")
            request(browser, origin, "/quick-exercise-picker.js")
            request(browser, origin, "/quick-exercise-picker.css")
            request(browser, origin, "/offline-quick.js")
            request(loopback_opener(), origin, "/interval-audio.js", status=401)
            assert b"FitnessIntervalAudio" in request(browser, origin, "/interval-audio.js")
            offline_shell = request(browser, origin, "/offline.html")
            assert b"fitness-log-offline-shell" in offline_shell and b"interval-audio.js" in offline_shell
            worker = request(browser, origin, "/offline-worker.js")
            assert b'const CACHE_NAME = CACHE_PREFIX + "v1"' not in worker
            assert b"fitness-log-offline-shell" in worker
            assert b'"interval-audio.js"' in worker
            assert all(f'"{name}"'.encode() in worker for name in ("inverted-row", "flat-barbell-bench-press", "dumbbell-floor-press", "dumbbell-lateral-raise",
                                                                    "dumbbell-romanian-deadlift", "conventional-deadlift", "machine-chest-press", "machine-leg-press",
                                                                    "machine-back-extension", "machine-leg-curl", "machine-leg-extension",
                                                                    "cable-lat-pulldown", "cable-pallof-press", "kettlebell-swing", "barbell-overhead-press",
                                                                    "standing-anti-rotation-hold", "scapular-pull-up", "single-arm-dumbbell-row",
                                                                    "prone-ywt-raises", "dumbbell-split-squat", "band-pull-apart", "pike-push-up", "knee-push-up", "incline-push-up", "negative-pull-up",
                                                                    "kneeling-band-lat-pulldown", "low-platform-step-up", "single-leg-glute-bridge",
                                                                    "single-leg-romanian-deadlift", "barbell-hip-thrust",
                                                                    "bent-over-two-dumbbell-row", "reverse-crunch", "reverse-snow-angel", "standing-machine-calf-raise",
                                                                    "hollow-body-hold", "ab-wheel-rollout", "chin-up", "cycling", "dead-bug",
                                                                    "lying-leg-raise", "hanging-knee-raise", "forward-lunge", "side-lunge",
                                                                    "high-bar-back-squat", "mountain-climbers", "parallel-bar-dips", "standard-skipping",
                                                                    "glute-bridge-march", "band-assisted-pull-up", "band-resisted-push-up"))
            media_match = re.search(rb"^const MEDIA_MANIFEST = (\[.*\]);$", worker, re.MULTILINE)
            assert media_match is not None
            assert b'const MEDIA_VERSION = "' + hashlib.sha256(media_match.group(1)).hexdigest().encode() + b'";' in worker
            media_entries = json.loads(media_match.group(1))
            media_manifest = {path: [size, checksum] for path, size, checksum in media_entries}
            source_models = sorted((ROOT / "app" / "animations").glob("*.glb"))
            expected_media = {"animations/viewer.js", *(f"animations/{model.name}" for model in source_models)}
            assert len(media_manifest) == len(media_entries) and set(media_manifest) == expected_media
            assert all(12 <= size <= 2 * 1024**2 for _, size, _ in media_entries)
            clip_models = re.search(rb"^const MEDIA_CLIP_MODELS = (\{.*\});$", worker, re.MULTILINE)
            assert clip_models is not None
            clips = json.loads(clip_models.group(1))
            assert set(clips.values()) == expected_media - {"animations/viewer.js"}
            assert clips["oedb-1312"] == clips["oedb-2494"] == "animations/bodyweight-squat.glb"
            assert clips["openbody-pull-up-band-assisted-3e8addc4e3"] == "animations/band-assisted-pull-up.glb"
            assert clips["fitnesslog-band-resisted-push-up"] == "animations/band-resisted-push-up.glb"
            assert clips["openyoga-plank"] == "animations/high-plank.glb"
            assert get_json(browser, origin, "/data/detailed-demo-models.json") == clips
            catalog = get_json(browser, origin, "/data/catalog.json")
            notices = request(browser, origin, "/data/CATALOG-LICENSES.txt")
            assert b"Open Yoga Poses" in notices and b"MIT License" in notices
            assert catalog["schema_version"] == 2 and len(catalog["exercises"]) >= 2_000
            assert sum(catalog["counts"]["by_difficulty"][level] for level in ("beginner", "intermediate", "advanced")) >= 2_000
            assert b"Fitness Log reviewed exercise variants" in notices
            authored = next(row for row in catalog["exercises"] if row["id"] == "fitnesslog-pilates-high-scissors")
            assert authored["difficulty"] == "advanced" and authored["equipment_group"] == "bodyweight"
            assert authored["source"]["url"] == "./data/CATALOG-LICENSES.txt"
            assert {item["equipment_group"] for item in catalog["exercises"]} == {
                "bodyweight", "minimal_equipment", "full_gym",
            }
            reviewed = next(item for item in catalog["exercises"] if item["id"] == "openbody-planche")
            assert reviewed["difficulty"] == "advanced"
            assert reviewed["difficulty_evidence"]["basis"] == "specialist-skill"
            assert catalog["difficulty_review"]["new_ratings"] > 0
            new_demo_tracking = {
                "oedb-1312": "bodyweight_reps", "oedb-475": "bodyweight_reps", "oedb-152": "bodyweight_reps", "oedb-2507": "time", "openyoga-plank": "time",
                "openbody-squat-barbell-high-bar-45849dfcd0": "weight_reps",
                "openbody-mountain-climber": "time", "oedb-194": "bodyweight_reps", "oedb-595": "time",
                "oedb-1198": "bodyweight_reps", "oedb-1084": "weight_reps", "oedb-1435": "bodyweight_reps", "oedb-2502": "weight_reps",
                "openbody-row-dumbbell-bent-over-e48eb744f6": "weight_reps",
                "fitnesslog-standing-band-pallof-hold": "time",
                "fitnesslog-forearm-side-plank": "time", "oedb-1102": "bodyweight_reps",
                "fitnesslog-alternating-forward-lunge": "bodyweight_reps", "oedb-986": "bodyweight_reps", "oedb-1388": "bodyweight_reps",
                "fitnesslog-bent-knee-glute-bridge-march": "bodyweight_reps",
                "oedb-718": "time", "oedb-203": "weight_reps", "oedb-92": "weight_reps", "oedb-1572": "bodyweight_reps",
                "oedb-622": "weight_reps", "oedb-73": "weight_reps", "oedb-294": "weight_reps",
                "oedb-1083": "bodyweight_reps", "oedb-1366": "weight_reps", "openbody-band-pull-apart": "weight_reps",
                "oedb-454": "bodyweight_reps", "oedb-1218": "bodyweight_reps", "oedb-1215": "bodyweight_reps", "oedb-348": "weight_reps",
                "oedb-129": "weight_reps", "oedb-371": "weight_reps", "openbody-lat-pulldown-cable-e54b244975": "weight_reps",
                "oedb-2495": "weight_reps", "oedb-369": "weight_reps", "oedb-1194": "weight_reps",
                "oedb-1143": "weight_reps", "oedb-184": "weight_reps", "oedb-960": "weight_reps", "oedb-687": "weight_reps",
                "oedb-177": "distance_time", "oedb-2505": "bodyweight_reps", "oedb-376": "bodyweight_reps", "oedb-978": "bodyweight_reps",
                "fitnesslog-band-resisted-push-up": "bodyweight_reps",
            }
            assert {item["id"]: item["tracking_type"] for item in catalog["exercises"]
                    if item["id"] in new_demo_tracking} == new_demo_tracking
            assert catalog["redirects"]["oedb-580"] == catalog["redirects"]["oedb-2509"] == "fitnesslog-forearm-side-plank"
            assert catalog["redirects"]["oedb-178"] == catalog["redirects"]["openbody-dead-bug"] == "oedb-2505"
            assert catalog["redirects"]["openbody-cycling"] == "oedb-177"
            assert catalog["redirects"]["oedb-987"] == "oedb-986"
            assert catalog["redirects"]["oedb-996"] == "openbody-mountain-climber"
            assert catalog["redirects"]["oedb-993"] == "oedb-595"
            assert catalog["redirects"]["workoutdb-bodyweight-glute-bridge-mar-6c966dea00"] == "fitnesslog-bent-knee-glute-bridge-march"
            assert catalog["redirects"]["openactivity-lib-1788127159372-46axs4"] == "oedb-194"
            assert catalog["redirects"]["openactivity-lib-1773372063530-10l80a"] == "oedb-1388"
            assert catalog["redirects"]["openbody-kettlebell-swing"] == "oedb-960"
            assert catalog["redirects"]["openbody-hip-thrust-barbell-8c7f455405"] == "oedb-294"
            assert catalog["redirects"]["openbody-overhead-press-barbell-ffab0acb54"] == "oedb-687"
            assert catalog["redirects"]["openbody-deadlift-barbell-conventiona-c4777334e8"] == "oedb-184"
            assert catalog["retired_tracking"]["oedb-655"] == {"tracking_type": "weight_reps", "load_mode": "external"}
            assert catalog["retired_tracking"]["workoutdb-resistance-band-standing-an-fe6fc7dc0d"] == {
                "tracking_type": "time", "load_mode": "external",
            }
            encoded = Request(origin + "/data/catalog.json", headers={"Accept-Encoding": "gzip"})
            with browser.open(encoded, timeout=8) as response:
                assert response.headers.get("Content-Encoding") == "gzip"
                tag = response.headers["ETag"]
                assert json.loads(gzip.decompress(response.read())) == catalog
            request(browser, origin, "/data/catalog.json", headers={
                "Accept-Encoding": "gzip", "If-None-Match": tag,
            }, status=304)
            for model in source_models:
                path = f"/animations/{model.name}"
                media = Request(origin + path, headers={"Accept-Encoding": "gzip;q=0"})
                with browser.open(media, timeout=8) as response:
                    assert response.headers["Content-Type"] == "model/gltf-binary"
                    assert response.headers.get("Content-Encoding") is None
                    identity_tag = response.headers["ETag"]
                    raw = response.read()
                    assert raw.startswith(b"glTF") and raw == model.read_bytes(), model.name
                    assert media_manifest[path.lstrip("/")] == [len(raw), hashlib.sha256(raw).hexdigest()]
                media = Request(origin + path, headers={"Accept-Encoding": "gzip", "If-None-Match": identity_tag})
                with browser.open(media, timeout=8) as response:
                    assert response.headers["Content-Type"] == "model/gltf-binary"
                    assert response.headers["Content-Encoding"] == "gzip"
                    assert response.headers["Vary"] == "Accept-Encoding"
                    compressed_tag = response.headers["ETag"]
                    assert compressed_tag != identity_tag
                    compressed = response.read()
                    assert len(compressed) < 150 * 1024, f"{model.name} used {len(compressed):,} bytes with serving gzip"
                    assert gzip.decompress(compressed) == raw
                request(browser, origin, path, headers={
                    "Accept-Encoding": "gzip", "If-None-Match": compressed_tag,
                }, status=304)
            viewer = Request(origin + "/animations/viewer.js", headers={"Accept-Encoding": "gzip"})
            with browser.open(viewer, timeout=8) as response:
                assert response.headers["Content-Encoding"] == "gzip"
                script = gzip.decompress(response.read())
                assert b"createPreview" in script
                assert media_manifest["animations/viewer.js"] == [len(script), hashlib.sha256(script).hexdigest()]
            for name in ("flat-barbell-bench-press", "dumbbell-bench-press", "dumbbell-floor-press", "dumbbell-lateral-raise", "dumbbell-romanian-deadlift", "barbell-romanian-deadlift",
                         "seated-cable-row", "machine-back-extension", "machine-chest-press", "machine-leg-curl", "machine-leg-extension", "machine-leg-press",
                         "cable-lat-pulldown", "cable-pallof-press", "conventional-deadlift", "kettlebell-swing", "barbell-overhead-press",
                         "bodyweight-squat", "high-bar-back-squat", "pull-up", "chin-up", "parallel-bar-dips", "cycling", "inverted-row", "forearm-plank",
                         "side-plank", "mountain-climbers", "forward-lunge", "reverse-lunge", "side-lunge", "wall-sit", "standard-skipping",
                         "dumbbell-goblet-squat", "dumbbell-biceps-curl", "bird-dog", "standing-anti-rotation-hold", "scapular-pull-up",
                         "single-arm-dumbbell-row", "prone-ywt-raises", "dumbbell-split-squat", "band-pull-apart", "pike-push-up", "knee-push-up", "incline-push-up", "negative-pull-up",
                         "kneeling-band-lat-pulldown", "low-platform-step-up", "single-leg-glute-bridge", "single-leg-romanian-deadlift",
                         "barbell-hip-thrust", "bent-over-two-dumbbell-row",
                         "reverse-crunch", "reverse-snow-angel", "standing-machine-calf-raise", "hollow-body-hold", "ab-wheel-rollout",
                         "dead-bug", "lying-leg-raise", "hanging-knee-raise", "glute-bridge-march", "single-leg-calf-raise",
                         "band-terminal-knee-extension", "band-assisted-pull-up", "band-resisted-push-up", "high-plank"):
                path = f"/exercise-demos/{name}-still.webp"
                request(loopback_opener(), origin, path, status=401)
                with browser.open(origin + path, timeout=8) as response:
                    assert response.headers["Content-Type"] == "image/webp"
                    assert response.read(12)[8:] == b"WEBP"
            request(browser, origin, "/programs.js")
            request(browser, origin, "/programs.css")
            request(browser, origin, "/rotation.js")
            request(browser, origin, "/rotation-editor.js")
            request(browser, origin, "/rotation-editor.css")
            request(browser, origin, "/progression.js")
            request(browser, origin, "/progress-muscles.js")
            request(browser, origin, "/progress-training.js")
            request(browser, origin, "/equipment-profiles.js")
            request(browser, origin, "/equipment-profiles.css")
            request(public, origin, "/api/equipment-profiles", status=401)
            assert get_json(browser, origin, "/api/equipment-profiles") == {"revision": 0, "profiles": [], "activeId": None}
            equipment = {"profiles": [{"id": "home", "name": "Home", "equipment": ["band_anchor", "resistance_band"]}],
                         "activeId": "home"}
            saved_equipment = save_json(browser, origin, "/api/equipment-profiles", {"revision": 0, **equipment})
            assert saved_equipment == {"revision": 1, **equipment}
            request(browser, origin, "/starter-plans.js")
            request(browser, origin, "/starter-plans.css")
            for path in ("workout-csv.js", "workout-csv-merge.js", "workout-csv-review.js", "workout-csv.css"):
                request(browser, origin, f"/{path}")
                request(loopback_opener(), origin, f"/{path}", status=401)
            request(browser, origin, "/owner-password", status=404)
            request(browser, origin, "/manage.py", status=404)
            # The fixture exercises current Asia/Kolkata dates, which use UTC+05:30 year-round.
            today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
            quick_date = today - timedelta(days=2)
            quick_slot = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")[quick_date.weekday()]
            routine_date = today - timedelta(days=(today.weekday() - 1) % 7 + 7)
            quick_sets = {"retired-hold": [{"durationSeconds": 22, "resistance": "bodyweight"}],
                          "floor-push-up": [{"reps": 9, "resistance": "bodyweight"}]}
            quick_metadata = {"slot": quick_slot, "exercises": [
                {"exerciseId": "retired-hold", "name": "Archived hold"},
                {"exerciseId": "floor-push-up", "name": "Floor push-up"},
            ]}
            dated_swap = {"tuesday": {"floor-push-up": "oedb-75"}}
            records = {"revision": 0, "records": {
                routine_date.isoformat(): {"workouts": {"tuesday": {
                    "floor-push-up": [{"reps": 10, "resistance": "external-load", "load": 4, "unit": "kg"}],
                }}, "exerciseSwaps": dated_swap},
                quick_date.isoformat(): {"workouts": {quick_slot: quick_sets}, "quickWorkout": quick_metadata},
            }}
            routines = {"revision": 0, "customExercises": [], "schedule": {"tuesday": "strength"},
                        "routines": [{"id": "strength", "name": "Strength",
                                      "intervals": {"workSeconds": 32, "restSeconds": 0},
                                      "exercises": [
                                          {"exerciseId": "floor-push-up", "sets": 3, "reps": 10, "pairedWithNext": True,
                                           "progression": {"minReps": 8, "maxReps": 12},
                                           "setTargets": [{"setNumber": 1, "reps": 12, "targetResistance": {"resistance": "band-2"}},
                                                          {"setNumber": 2, "reps": 8, "targetResistance": {
                                                              "resistance": "external-load", "load": 0, "unit": "lb",
                                                          }}]},
                                          {"exerciseId": "hip-hinge", "sets": 2, "reps": 10},
                                          {"exerciseId": "oedb-56", "sets": 1, "reps": 10},
                                          {"exerciseId": "oedb-2507", "sets": 2, "reps": 10, "durationSeconds": 45},
                                          {"exerciseId": "oedb-718", "sets": 1, "reps": 10},
                                      ]}]}
            target_header = {"X-Fitness-Log-Set-Targets": "1"}
            save_json(browser, origin, "/api/log", records, browser_origin="https://invalid.example", status=403)
            saved_records = save_json(browser, origin, "/api/log", records)
            saved_routines = save_json(browser, origin, "/api/routines", routines, extra_headers=target_header)
            assert saved_records["revision"] == saved_routines["revision"] == 1
            assert saved_records["records"][routine_date.isoformat()]["exerciseSwaps"] == dated_swap
            assert saved_records["records"][quick_date.isoformat()]["quickWorkout"] == quick_metadata
            save_json(browser, origin, "/api/log", records, status=409)
            save_json(browser, origin, "/api/routines", routines, extra_headers=target_header, status=409)
            legacy_routines = get_json(browser, origin, "/api/routines")
            assert "setTargets" not in legacy_routines["routines"][0]["exercises"][0]
            save_json(browser, origin, "/api/routines", legacy_routines, status=409)
            program_start = today - timedelta(days=today.weekday() + 21)
            date_overrides = {
                (program_start + timedelta(days=1)).isoformat(): None,
                (program_start + timedelta(days=2)).isoformat(): "strength",
            }
            programs = [{"id": "block-a", "name": "Two weeks", "weeks": [{"wednesday": "strength"}, {"monday": "strength"}]}]
            activation = {"programId": "block-a", "startDate": program_start.isoformat()}
            rotation = {"id": "rotation-a", "startDate": today.isoformat(), "routineIds": ["strength"]}
            saved_routines = save_json(browser, origin, "/api/routines", {
                **saved_routines, "dateOverrides": date_overrides, "programs": programs, "activeProgram": activation,
                "rotation": rotation,
            }, extra_headers=target_header)
            assert saved_routines["revision"] == 2 and saved_routines["dateOverrides"] == date_overrides
            assert saved_routines["programs"] == programs and saved_routines["activeProgram"] == activation
            assert saved_routines["routines"][0]["exercises"][0]["pairedWithNext"] is True
            assert saved_routines["routines"][0]["exercises"][0]["progression"] == {"minReps": 8, "maxReps": 12}
            assert saved_routines["routines"][0]["exercises"][0]["setTargets"] == routines["routines"][0]["exercises"][0]["setTargets"]
            assert saved_routines["routines"][0]["intervals"] == {"workSeconds": 32, "restSeconds": 0}
            assert saved_routines["routines"][0]["exercises"][-2:] == routines["routines"][0]["exercises"][-2:]
            assert saved_routines["schedule"] == routines["schedule"]
            assert get_json(browser, origin, "/api/log") == saved_records
            assert saved_routines["rotation"] == rotation
            marker = {"rotationId": "rotation-a", "ordinal": 0, "routineId": "strength"}
            saved_records = save_json(browser, origin, "/api/log", {
                **saved_records, "records": {**saved_records["records"], today.isoformat(): {"rotationCompletion": marker}},
            })
            device_copy = get_json(browser, origin, "/api/offline-workouts")
            assert "exerciseSwaps" not in device_copy
            assert device_copy["units"] == "metric"
            assert device_copy["workouts"][quick_date.isoformat()][quick_slot] == quick_sets
            assert "Archived hold" not in json.dumps(device_copy)
            assert device_copy["rotationProgress"] == {
                "rotationId": "rotation-a", "priorCount": 0, "completions": {today.isoformat(): marker},
            }
            quick_copy = get_json(browser, origin, "/api/offline-workouts?quick=1")
            assert quick_copy["exerciseSwaps"] == {routine_date.isoformat(): dated_swap}
            cached_date = quick_date.isoformat()
            assert quick_copy["quickWorkouts"] == {cached_date: quick_metadata}
            new_exercise = {"exerciseId": "arms-down-dead-bug", "name": "Arms-down dead bug"}
            extended_quick = {**quick_metadata, "exercises": [*quick_metadata["exercises"], new_exercise]}
            extended_sets = {quick_slot: {**quick_sets, new_exercise["exerciseId"]: [{"reps": 11, "resistance": "bodyweight"}]}}
            offline_update = {"installation": quick_copy["installation"], "timezone": config["timezone"],
                              "date": cached_date, "baseline": {quick_slot: quick_sets}, "workouts": extended_sets,
                              "quickBaseline": quick_metadata, "quickWorkout": extended_quick}
            receipt = save_json(browser, origin, "/api/offline-workouts", offline_update)
            assert receipt["quickWorkout"] == extended_quick and receipt["workouts"] == extended_sets
            assert save_json(browser, origin, "/api/offline-workouts", offline_update) == receipt
            exercise_id = new_exercise["exerciseId"]
            initial_set = extended_sets[quick_slot][exercise_id][0]
            appended_set = {**initial_set, "reps": 12}
            appended_sets = {quick_slot: {**extended_sets[quick_slot], exercise_id: [initial_set, appended_set]}}
            offline_path = "/api/offline-workouts"
            side_header = {"X-Fitness-Log-Set-Sides": "1"}
            keyed_update = {
                "date": cached_date, "installation": quick_copy["installation"], "timezone": config["timezone"],
                "writeEpoch": quick_copy["writeEpoch"], "operationId": operation_id(),
                "baseline": extended_sets, "workouts": appended_sets,
            }
            applied = save_json(browser, origin, offline_path, keyed_update, extra_headers=side_header)
            assert applied["operation"]["id"] == keyed_update["operationId"]
            assert applied["operation"]["replayed"] is False
            assert applied["current"]["workouts"] == appended_sets
            independent_update = {**keyed_update, "operationId": operation_id()}
            conflict = save_json(browser, origin, offline_path, independent_update, extra_headers=side_header, status=409)
            assert conflict["code"] == "offline_baseline_conflict"

            saved_records = get_json(browser, origin, "/api/log")
            saved_day = saved_records["records"][cached_date]
            assert saved_day["quickWorkout"] == extended_quick
            corrected_set = {**appended_set, "reps": 13}
            corrected_sets = {quick_slot: {**extended_sets[quick_slot], exercise_id: [initial_set, corrected_set]}}
            note = "Synthetic set observation\nFollow-up for the next session."
            annotated = {quick_slot: {**corrected_sets[quick_slot], exercise_id: [initial_set, {**corrected_set, "note": note}]}}
            notes_header = {"X-Fitness-Log-Set-Notes": "1"}
            saved_records = save_json(browser, origin, "/api/log", {
                **saved_records, "records": {**saved_records["records"], cached_date: {**saved_day, "workouts": annotated}},
            }, extra_headers=notes_header)
            assert saved_records["records"][cached_date]["workouts"] == annotated
            assert get_json(browser, origin, "/api/log")["records"][cached_date]["workouts"] == corrected_sets
            sets_header = {**notes_header, "X-Fitness-Log-Planned-Set-Numbers": "1"}
            strength_date = routine_date.isoformat()
            strength_day = saved_records["records"][strength_date]
            first_recorded = strength_day["workouts"]["tuesday"]["floor-push-up"][0]
            positioned = {"tuesday": {"floor-push-up": [{**first_recorded, "plannedSetNumber": 2}]}}
            saved_records = save_json(browser, origin, "/api/log", {
                **saved_records, "records": {**saved_records["records"], strength_date: {**strength_day, "workouts": positioned}},
            }, extra_headers=sets_header)
            assert saved_records["records"][strength_date]["workouts"] == positioned
            legacy_log = get_json(browser, origin, "/api/log", headers=notes_header)
            assert legacy_log["records"][strength_date] == strength_day
            legacy_log["records"][strength_date]["workouts"]["tuesday"]["floor-push-up"][0]["reps"] = 11
            save_json(browser, origin, "/api/log", legacy_log, extra_headers=notes_header, status=409)

            agent_credentials = "/api/agent-credentials"
            issuance = {"label": "Synthetic training reporter", "scopes": ["workouts:read", "food:read", "food:write", "targets:read"],
                        "days": 7, "password": password, "requestId": uuid4().hex}
            issue_body = json.dumps(issuance).encode()
            issue_headers = {"Origin": origin, "Content-Type": "application/json"}
            issued = json.loads(request(browser, origin, agent_credentials, method="POST",
                                        body=issue_body, headers=issue_headers, status=201))
            agent_id = issued["credential"]["id"]
            assert agent_id == issuance["requestId"]
            assert issued["credential"]["scopes"] == issuance["scopes"]
            assert get_json(browser, origin, agent_credentials)["credentials"] == [issued["credential"]]
            request(browser, origin, agent_credentials, method="POST", body=issue_body, headers=issue_headers, status=409)
            authorization = {"Authorization": f"Bearer {issued['token']}"}
            request(public, origin, AGENT_ACTIVITY, headers=authorization, status=401)
            request(browser, origin, AGENT_ACTIVITY, headers={"Origin": "https://unrelated.example"}, status=403)
            assert get_json(browser, origin, AGENT_ACTIVITY) == {"entries": [], "nextBefore": None}
            muscle_query = "/api/v1/progress/muscles"
            muscle_report = json.loads(request(public, origin, f"{muscle_query}?includeTargets=true", headers=authorization))
            assert muscle_report["targets"] == weekly_muscles and muscle_report["timezone"] == config["timezone"]
            assert "targets" not in json.loads(request(public, origin, muscle_query, headers=authorization))
            request(public, origin, f"{muscle_query}?includeCustom=true", headers=authorization, status=403)
            meal_query = f"/api/v1/food-habits?date={cached_date}"
            meal_headers = {**authorization, "Idempotency-Key": str(uuid4()), "Content-Type": "application/json"}
            meal_payload = {"date": cached_date, "proteinMeals": 2, "produceMeals": 0}
            meal_body = json.dumps({**meal_payload, "expected": {"proteinMeals": None, "produceMeals": None}}).encode()

            def submit_meal_counts(target):
                reply = request(public, target, "/api/v1/food-habits/updates", method="POST",
                                body=meal_body, headers=meal_headers)
                return json.loads(reply)

            assert json.loads(request(public, origin, meal_query, headers=authorization)) == {"date": cached_date}
            assert submit_meal_counts(origin) == meal_payload
            activity = get_json(browser, origin, AGENT_ACTIVITY)
            assert activity["nextBefore"] is None
            row, = activity["entries"]
            assert row == {"operation": "log_food_habits", "occurredAt": row["occurredAt"],
                           "credentialLabel": issuance["label"]}
            assert datetime.fromisoformat(row["occurredAt"]).utcoffset() == timedelta(0)
            measured = get_json(browser, origin, "/api/log", headers=sets_header)
            measured_day = {**saved_records["records"][cached_date], "proteinMeals": 2, "produceMeals": 0}
            assert measured == {"revision": saved_records["revision"] + 1,
                                "records": {**saved_records["records"], cached_date: measured_day}}
            saved_records = measured

            compose("restart", "app")
            compose("up", "-d", "--wait", "--wait-timeout", "60", "--no-build")
            wait_for_http_health(public, origin)
            assert get_json(browser, origin, "/api/config")["routineDraftScope"] == draft_scope
            assert submit_meal_counts(origin) == meal_payload
            assert get_json(browser, origin, AGENT_ACTIVITY) == activity
            replay = save_json(browser, origin, offline_path, keyed_update, extra_headers=side_header)
            assert replay["operation"] == {**applied["operation"], "replayed": True}
            assert replay["current"]["revision"] == saved_records["revision"]
            assert replay["current"]["workouts"] == corrected_sets
            assert save_json(browser, origin, offline_path, independent_update, extra_headers=side_header, status=409) == conflict
            assert get_json(browser, origin, "/api/log", headers=sets_header) == saved_records
            assert get_json(browser, origin, "/api/routines", headers=target_header) == saved_routines
            assert get_json(browser, origin, "/api/equipment-profiles") == saved_equipment
            assert get_json(browser, origin, preferences) == saved_preferences
            assert get_json(browser, origin, favorites) == saved_favorites
            assert fixture_rows(compose, OWNER_SESSION_COUNT) == [[1]]
            assert fixture_rows(compose, AGENT_CREDENTIAL_STATE) == [[agent_id, None]]
            meal_receipts = fixture_rows(compose, AGENT_RECEIPTS)
            receipt, = meal_receipts
            assert receipt[1:3] == [meal_headers["Idempotency-Key"], agent_id]
            assert json.loads(receipt[-1]) == meal_payload
            compose("exec", "-T", "app", "python", "manage.py", "backup", "/data/snapshot.sqlite3")
            compose("exec", "-T", "app", "python", "manage.py", "verify-backup", "/data/snapshot.sqlite3")
            compose("cp", "app:/data/snapshot.sqlite3", str(snapshot))
            assert snapshot.stat().st_size > 0
            request(browser, origin, "/logout", method="POST", headers={"Origin": origin})
            request(browser, origin, "/api/log", status=401)
        with installation(image_override=image_override, required_image_platform=required_image_platform) as (recovery, new_origin):
            new_password = secrets.token_urlsafe(24)
            recovery("run", "--rm", "--no-deps", "-T", "app", "python", "-c", SEED_PASSWORD,
                     input=new_password.encode())
            recovery("run", "--rm", "--no-deps", "-T", "app", "python", "manage.py", "restore",
                     input=snapshot.read_bytes())
            recovery("up", "-d", "--wait", "--wait-timeout", "60")
            wait_for_http_health(public, new_origin)
            assert fixture_rows(recovery, OWNER_SESSION_COUNT) == [[0]]
            (restored_agent_id, revoked_at), = fixture_rows(recovery, AGENT_CREDENTIAL_STATE)
            assert restored_agent_id == agent_id and type(revoked_at) is int
            assert fixture_rows(recovery, AGENT_RECEIPTS) == meal_receipts
            request(public, new_origin, meal_query, headers=authorization, status=401)
            request(public, new_origin, muscle_query, headers=authorization, status=401)
            request(public, new_origin, AGENT_ACTIVITY, headers=authorization, status=401)
            browser = owner_login(new_origin, new_password)
            assert get_json(browser, new_origin, "/api/config")["routineDraftScope"] != draft_scope
            credentials = get_json(browser, new_origin, agent_credentials)["credentials"]
            assert len(credentials) == 1 and credentials[0]["id"] == agent_id and credentials[0]["revokedAt"]
            assert get_json(browser, new_origin, AGENT_ACTIVITY) == activity
            restored_copy = get_json(browser, new_origin, "/api/offline-workouts?quick=1")
            assert restored_copy["writeEpoch"] != keyed_update["writeEpoch"]
            annotated_copy = get_json(browser, new_origin, "/api/offline-workouts?quick=1",
                                      headers={**side_header, **sets_header})
            assert annotated_copy["workouts"][cached_date] == annotated
            assert annotated_copy["workouts"][strength_date] == positioned
            assert save_json(browser, new_origin, offline_path, keyed_update, extra_headers=side_header) == replay
            stale_update = {**keyed_update, "operationId": operation_id()}
            stale = save_json(browser, new_origin, offline_path, stale_update, extra_headers=side_header, status=409)
            assert stale["code"] == "offline_epoch_changed"
            assert get_json(browser, new_origin, "/api/log", headers=sets_header) == saved_records
            assert get_json(browser, new_origin, "/api/routines", headers=target_header) == saved_routines
            assert get_json(browser, new_origin, "/api/equipment-profiles") == saved_equipment
            assert get_json(browser, new_origin, preferences) == saved_preferences
            assert get_json(browser, new_origin, favorites) == saved_favorites
            assert restored_copy["favoriteExerciseIds"] == saved_favorites["exerciseIds"]
    print("Docker smoke passed for login, sets with planned positions and notes, routines, preferences, exercise favorites, agent credentials and activity, restart and restore.")
    smoke_health_pairing(image_override, required_image_platform)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image-override", type=lambda path: Path(path).resolve(strict=True),
                        help="Compose override for a previously loaded package image")
    parser.add_argument("--require-image-platform", choices=("linux/arm64", "linux/amd64"),
                        help="Verify the loaded image against its adjacent archive and engine architecture")
    args = parser.parse_args()
    if args.require_image_platform and not args.image_override:
        parser.error("--require-image-platform needs --image-override")
    main(args.image_override, args.require_image_platform)
