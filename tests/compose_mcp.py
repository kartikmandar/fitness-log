"""Verify the opt-in MCP service on a local Docker Engine with disposable data."""

import argparse
from contextlib import closing, contextmanager
from datetime import date, timedelta
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

from compose_package import REVISION_LABEL, image_archive_ids
from compose_smoke import ROOT, SEED_PASSWORD, get_json, owner_login, save_json
from compose_smoke import request as browser_request


PROTOCOL = "2026-07-28"
DATE = "2024-08-07"
EXERCISE = "floor-push-up"
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


@contextmanager
def installation(*, app_origin="", mcp_origin="", prebuilt_app=None, prebuilt_mcp=None):
    with closing(socket.socket()) as app_socket, closing(socket.socket()) as mcp_socket:
        app_socket.bind(("127.0.0.1", 0))
        mcp_socket.bind(("127.0.0.1", 0))
        app_port, mcp_port = (sock.getsockname()[1] for sock in (app_socket, mcp_socket))
    project = f"fitness-compose-mcp-{uuid4().hex[:8]}"
    env = {key: value for key, value in os.environ.items() if not key.startswith(("COMPOSE_", "FITNESSLOG_"))}
    env.update(FITNESSLOG_PORT=str(app_port), FITNESSLOG_MCP_HTTP_PORT=str(mcp_port),
               FITNESSLOG_ORIGIN=app_origin, FITNESSLOG_MCP_HTTP_ORIGIN=mcp_origin)
    with TemporaryDirectory() as control:
        empty_env = Path(control) / "empty.env"
        empty_env.touch()

        def compose(*args, mcp=False, input=None, check=True, capture=False, backend_origin=None):
            files = ["-f", "compose.yaml"]
            if prebuilt_app:
                files.extend(("-f", str(prebuilt_app)))
            if mcp:
                files.extend(("-f", "compose.mcp.yaml"))
                if prebuilt_mcp:
                    files.extend(("-f", str(prebuilt_mcp)))
            if backend_origin:
                backend = Path(control) / "wrong-backend.json"
                backend.write_text(json.dumps({"services": {
                    "mcp": {
                        "environment": {"FITNESSLOG_BASE_URL": backend_origin},
                        "healthcheck": {"interval": "1s", "start_period": "8s", "retries": 1},
                    },
                }}))
                files.extend(("-f", str(backend)))
            return subprocess.run(
                ["docker", "compose", "--env-file", str(empty_env), "-p", project, *files, *args],
                cwd=ROOT, env=env, input=input, check=check, timeout=240, capture_output=capture,
            ).stdout

        try:
            yield compose, app_port, mcp_port
        finally:
            cleanup = () if prebuilt_app else ("--rmi", "local")
            compose("down", "--volumes", "--remove-orphans", *cleanup, mcp=True, check=False)


def credential(compose, label, *scopes):
    token_file = f"/data/synthetic-{label}.token"
    command = ["exec", "-T", "app", "python", "agent_tokens.py", "create", "--label", label,
               "--out-file", token_file]
    for scope in scopes:
        command.extend(("--scope", scope))
    details = json.loads(compose(*command, capture=True))
    token = compose("exec", "-T", "app", "cat", token_file, capture=True).decode("ascii").strip()
    compose("exec", "-T", "app", "unlink", token_file)
    return details["id"], token


def request(port, path, status, *, method="GET", token=None, body=None, headers=None):
    fields = {"Accept": "application/json, text/event-stream"}
    if token:
        fields["Authorization"] = f"Bearer {token}"
    if body is not None:
        fields["Content-Type"] = "application/json"
        body = json.dumps(body).encode()
    fields.update(headers or {})
    with closing(HTTPConnection("127.0.0.1", port, timeout=8)) as connection:
        connection.request(method, path, body=body, headers=fields)
        response = connection.getresponse()
        payload = response.read()
        if response.status != status:
            raise AssertionError(f"{path}: expected HTTP {status}, got {response.status}.")
        return json.loads(payload)


def owner_connection(port, origin, password):
    headers = {"Host": urlsplit(origin).netloc, "Origin": origin}
    body = urlencode({"password": password.decode("ascii")})
    with closing(HTTPConnection("127.0.0.1", port, timeout=8)) as connection:
        connection.request("POST", "/login", body,
                           headers={**headers, "Content-Type": "application/x-www-form-urlencoded"})
        response = connection.getresponse()
        assert response.status == 303, "Could not sign in to the disposable owner Settings."
        headers["Cookie"] = response.getheader("Set-Cookie").split(";", 1)[0]
    return request(port, "/api/agent-credentials", 200, headers=headers).get("connection")


def mcp(port, host, token, *, tool=None, arguments=None, status=200, browser_origin=None):
    method = "tools/call" if tool else "tools/list"
    headers = {"Host": host, "MCP-Protocol-Version": PROTOCOL, "Mcp-Method": method}
    parameters = {"_meta": {
        "io.modelcontextprotocol/protocolVersion": PROTOCOL,
        "io.modelcontextprotocol/clientInfo": {"name": "Docker fixture", "version": "1"},
        "io.modelcontextprotocol/clientCapabilities": {},
    }}
    if tool:
        headers["Mcp-Name"] = tool
        parameters.update(name=tool, arguments=arguments or {})
    if browser_origin:
        headers["Origin"] = browser_origin
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": parameters}
    return request(port, "/mcp", status, method="POST", token=token, body=body, headers=headers)


def wait_ready(port, host):
    deadline = monotonic() + 10
    while True:
        try:
            mcp(port, host, None, status=401)
            return
        except (OSError, EOFError):
            if monotonic() >= deadline:
                raise
            sleep(0.1)


def check_wrong_backend_recovery(app, port, host, wrong_origin, reader, *, probe_token=None, prebuilt=False):
    options = ("--no-build", "--pull", "never") if prebuilt else ()
    arguments = {"date": DATE}
    original = mcp(port, host, reader, tool="get_workout_day", arguments=arguments)
    try:
        app("up", "-d", *options, "--wait", "--wait-timeout", "20", mcp=True, backend_origin=wrong_origin)
    except subprocess.CalledProcessError:
        pass
    else:
        raise AssertionError("Compose accepted an MCP bridge configured for the wrong app authority.")
    bridge = app("ps", "-q", "mcp", mcp=True, backend_origin=wrong_origin, capture=True).decode().strip()
    assert bridge, "The wrong-authority bridge did not start."
    health = subprocess.check_output(
        ["docker", "inspect", "--format", "{{.State.Health.Status}}", bridge], cwd=ROOT, timeout=60,
    ).decode().strip()
    assert health == "unhealthy", health
    wait_ready(port, host)
    rejected = mcp(port, host, reader if probe_token is None else probe_token,
                   tool="get_workout_day", arguments=arguments, status=502)
    assert rejected == {"error": "Fitness Log could not verify the agent credential."}
    app("up", "-d", *options, "--wait", mcp=True)
    wait_ready(port, host)
    assert mcp(port, host, reader, tool="get_workout_day", arguments=arguments) == original
    print("Compose rejected the wrong MCP backend authority. Restoring it recovered the scoped workout read.")


def assert_unpublished(port):
    try:
        with closing(socket.create_connection(("127.0.0.1", port), timeout=1)):
            raise AssertionError("MCP port is open without opting in.")
    except ConnectionRefusedError:
        pass


def app_ports(config):
    return [(port["host_ip"], port["published"], port["target"])
            for port in config["services"]["app"]["ports"]]


def check_catalog_guidance(app, app_port, port, app_host, mcp_host, workout_reader):
    _, catalog_reader = credential(app, "guidance-reader", "catalog:read")
    path = "/api/v1/exercises/details"
    for exercise_id, written, detailed in (("oedb-386", True, False),
                                           ("oedb-1551", False, True),
                                           ("openbody-pull-up-band-assisted-3e8addc4e3", True, True),
                                           ("openyoga-plank", True, True)):
        direct = request(app_port, f"{path}?exerciseId={exercise_id}", 200, token=catalog_reader,
                         headers={"Host": app_host})
        assert direct["id"] == exercise_id, direct
        assert direct["guidance"] == {"writtenGuide": written, "detailed3D": detailed}, direct
        assert ("formGuide" in direct) == written, direct
        bridged = mcp(port, mcp_host, catalog_reader, tool="get_exercise_details", arguments={"exercise_id": exercise_id})
        assert bridged["result"]["structuredContent"] == direct, bridged
    denied = mcp(port, mcp_host, workout_reader, tool="get_exercise_details", arguments={"exercise_id": "oedb-386"})
    assert denied["result"]["isError"], denied


def main():
    app_origin = "https://app.fixture.invalid:8443"
    mcp_origin = "https://mcp.fixture.invalid:8444"
    owner = b"Synthetic Docker MCP owner password"
    with installation(app_origin=app_origin, mcp_origin=mcp_origin) as (app, app_port, port):
        app("run", "--build", "--rm", "--no-deps", "-T", "app", "python", "-c", SEED_PASSWORD, input=owner)
        app("up", "-d", "--wait")
        default = json.loads(app("config", "--format", "json", capture=True))
        assert set(default["services"]) == {"app"}
        assert app_ports(default) == [("127.0.0.1", str(app_port), 8080)]
        assert_unpublished(port)
        assert owner_connection(app_port, app_origin, owner) is None
        app("exec", "-T", "app", "python", "-c",
            "from importlib.util import find_spec; from shutil import which; "
            "assert find_spec('fitness_log_mcp') is None and which('fitness-log-mcp-http') is None")
        active_id, active = credential(app, "reader", "workouts:read")
        _, writer = credential(app, "writer", "workouts:write")
        app_host = urlsplit(app_origin).netloc

        # Create a workout on the original installation before enabling its bridge.
        request(app_port, "/api/v1/workout-sets", 201, method="POST", token=writer,
                body={"date": DATE, "exerciseId": EXERCISE, "reps": 8, "resistance": "bodyweight"},
                headers={"Host": app_host, "Idempotency-Key": str(uuid4())})

        app("up", "-d", "--build", "--wait", mcp=True)
        config = json.loads(app("config", "--format", "json", mcp=True, capture=True))
        assert app_ports(config) == [("127.0.0.1", str(app_port), 8080), ("127.0.0.1", str(port), 8781)]
        binding = app("port", "app", "8781", mcp=True, capture=True).decode().strip()
        assert binding == f"127.0.0.1:{port}", binding
        assert config["services"]["mcp"]["network_mode"] == "service:app"
        assert not config["services"]["mcp"].get("volumes")
        mcp_host = urlsplit(mcp_origin).netloc
        wait_ready(port, mcp_host)
        check_catalog_guidance(app, app_port, port, app_host, mcp_host, active)
        assert owner_connection(app_port, app_origin, owner) == {"endpoint": mcp_origin + "/mcp", "hostOnly": False}
        result = mcp(port, mcp_host, active, tool="get_workout_day", arguments={"date": DATE})
        assert result["result"]["structuredContent"]["slots"] == {
            "wednesday": [{"exerciseId": EXERCISE, "setCount": 1}],
        }, result
        denied = mcp(port, mcp_host, writer, tool="get_workout_day", arguments={"date": DATE})
        assert denied["result"]["isError"]
        mcp(port, "127.0.0.1", active, status=421)
        mcp(port, mcp_host, active, status=403, browser_origin=mcp_origin)

        other_origin = "https://other.fixture.invalid:8445"
        with installation(app_origin=other_origin) as (other, other_app_port, other_port):
            other("run", "--build", "--rm", "--no-deps", "-T", "app", "python", "-c", SEED_PASSWORD, input=owner)
            other("up", "-d", "--build", "--wait", mcp=True)
            _, other_token = credential(other, "reader", "workouts:read")
            other_host = f"127.0.0.1:{other_port}"
            wait_ready(other_port, other_host)
            assert owner_connection(other_app_port, other_origin, owner) == {"endpoint": f"http://{other_host}/mcp", "hostOnly": True}
            empty = mcp(other_port, other_host, other_token, tool="get_workout_day", arguments={"date": DATE})
            assert empty["result"]["structuredContent"]["slots"] == {}, empty
            mcp(port, mcp_host, other_token, status=401)
            mcp(other_port, other_host, active, status=401)
            # Even with the other instance's valid token and exact app authority,
            # the bridge connects to its own app socket and receives a Host rejection.
            check_wrong_backend_recovery(app, port, mcp_host, other_origin, active, probe_token=other_token)

        # A regular restart and a recreation must both retain access to the same database.
        app("restart", "app", mcp=True)
        wait_ready(port, mcp_host)
        app("up", "-d", "--force-recreate", "--wait", mcp=True)
        wait_ready(port, mcp_host)
        assert mcp(port, mcp_host, active, tool="get_workout_day", arguments={"date": DATE}) == result
        app("exec", "-T", "app", "python", "agent_tokens.py", "revoke", active_id, capture=True)
        mcp(port, mcp_host, active, status=401)

        app("rm", "--stop", "--force", "mcp", mcp=True)
        app("up", "-d", "--wait")
        assert_unpublished(port)
        assert owner_connection(app_port, app_origin, owner) is None
        request(app_port, "/api/v1/credential", 200, token=writer, headers={"Host": app_host})

    print("Docker MCP passed default isolation, empty and existing installs, exact authorities, scopes, restart, and revocation.")


def verify_prebuilt_pair(app_override, mcp_override, platform, inspect):
    architecture = platform.split("/", 1)[1]
    if (mcp_override.parent != app_override.parent or app_override.name != f"compose.{architecture}.yaml"
            or mcp_override.name != f"compose.mcp.{architecture}.yaml"):
        raise ValueError(f"Use both generated overrides from one package for {platform}.")

    images = []
    for service, override, repository, archive in (
        ("app", app_override, "fitness-log-local", f"fitness-log-image-{architecture}.tar.gz"),
        ("mcp", mcp_override, "fitness-log-mcp-local", f"fitness-log-mcp-image-{architecture}.tar.gz"),
    ):
        template = (f"services:\n  {service}:\n    build: !reset null\n"
                    rf"    image: ({repository}:([0-9a-f]{{12}})-{architecture})\n"
                    f"    platform: {platform}\n    pull_policy: never\n")
        entry = re.fullmatch(template, override.read_text(encoding="ascii"))
        if not entry:
            raise ValueError(f"Invalid generated {service} Compose override for {platform}.")
        images.append((entry[1], entry[2], override.with_name(archive)))
    if images[0][1] != images[1][1]:
        raise ValueError("The app and MCP overrides must come from the same release revision.")

    revisions = []
    for tag, short_revision, archive in images:
        inspected = inspect(tag)
        if inspected.returncode:
            raise ValueError(f"Load the matching release image {tag} before the Compose check.")
        image, = json.loads(inspected.stdout)
        revision = (image.get("Config", {}).get("Labels") or {}).get(REVISION_LABEL, "")
        if (f'{image.get("Os")}/{image.get("Architecture")}' != platform or not isinstance(revision, str)
                or not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", revision) or not revision.startswith(short_revision)):
            raise ValueError(f"Loaded image does not match the platform and public revision for {tag}.")
        if image.get("Id") not in image_archive_ids(archive, tag, platform, revision):
            raise ValueError(f"Loaded image {tag} does not match its adjacent package archive.")
        revisions.append(revision)
    if revisions[0] != revisions[1]:
        raise ValueError("The app and MCP images must share one full public release revision.")


def check_prebuilt_schedule(app, app_port, port, password, workout_reader):
    _, routine_reader = credential(app, "schedule-routines", "routines:read")
    _, schedule_reader = credential(app, "schedule-reader", "routines:read", "workouts:read")
    route = "/api/v1/workout-schedule"
    today = date.fromisoformat(request(app_port, route + "?days=1", 200, token=schedule_reader)["today"])
    first, skip, rotation = (today + timedelta(days=offset) for offset in range(1, 4))
    origin = f"http://127.0.0.1:{app_port}"
    owner = owner_login(origin, password.decode("ascii"))
    original = get_json(owner, origin, "/api/routines")
    journal = get_json(owner, origin, "/api/log")
    routine = {"id": "schedule-fixture", "name": "Synthetic strength"}
    target = {"resistance": "external-load", "load": 0.29, "unit": "lb"}
    set_targets = [{"setNumber": 1, "reps": 12, "targetResistance": {"resistance": "band-2"}}]
    target_header = {"X-Fitness-Log-Set-Targets": "1"}
    saved = save_json(owner, origin, "/api/routines", {
        **original,
        "routines": [{**routine, "exercises": [{"exerciseId": EXERCISE, "sets": 2, "reps": 8, "targetResistance": target,
                                               "setTargets": set_targets}]}],
        "schedule": {WEEKDAYS[first.weekday()]: routine["id"]},
        "dateOverrides": {skip.isoformat(): None},
        "rotation": {"id": "schedule-rotation", "startDate": rotation.isoformat(), "routineIds": [routine["id"]]},
    }, extra_headers=target_header)
    arguments = {"date": first.isoformat(), "days": 3}
    query = route + "?" + urlencode(arguments)
    host = f"127.0.0.1:{port}"
    for token in (routine_reader, workout_reader):
        request(app_port, query, 403, token=token)
        denied = mcp(port, host, token, tool="get_workout_schedule", arguments=arguments)
        assert denied["result"]["isError"], denied
    result = request(app_port, query, 200, token=schedule_reader)
    assert result == {"from": first.isoformat(), "through": rotation.isoformat(), "today": today.isoformat(),
                      "planRevision": saved["revision"], "journalRevision": journal["revision"], "items": [
        {"date": day.isoformat(), "weekday": WEEKDAYS[day.weekday()], "source": source,
         "status": status, "routine": summary}
        for day, source, status, summary in ((first, "weekly", "scheduled", routine),
                                             (skip, "override", "skipped", None),
                                             (rotation, "rotation", "conditional", None))
    ]}, result
    bridged = mcp(port, host, schedule_reader, tool="get_workout_schedule", arguments=arguments)
    assert bridged["result"]["structuredContent"] == result, bridged
    prescription = mcp(port, host, schedule_reader, tool="get_planned_workout", arguments={"date": first.isoformat()})
    exercises = prescription["result"]["structuredContent"]["routine"]["exercises"]
    assert exercises[0]["targetResistance"] == target, prescription
    assert exercises[0]["setTargets"] == set_targets, prescription

    week_route = "/api/v1/training-week?" + urlencode({"date": DATE})
    for token in (routine_reader, workout_reader):
        request(app_port, week_route, 403, token=token)
        denied = mcp(port, host, token, tool="get_training_week", arguments={"date": DATE})
        assert denied["result"]["isError"], denied
    week = request(app_port, week_route, 200, token=schedule_reader)
    assert week["planRevision"] == saved["revision"] and week["journalRevision"] == journal["revision"], week
    assert [day for day in week["items"] if day["logged"]] == [{"date": DATE, "logged": True, "schedule": None}], week
    assert all(day["schedule"] is None for day in week["items"]), week
    bridged_week = mcp(port, host, schedule_reader, tool="get_training_week", arguments={"date": DATE})
    assert bridged_week["result"]["structuredContent"] == week, bridged_week

    assert get_json(owner, origin, "/api/routines", headers=target_header) == saved
    assert get_json(owner, origin, "/api/log") == journal
    print("Prebuilt app and MCP agreed on the upcoming schedule, per-set targets, and historical training week with both read scopes, denied either scope alone, and made no plan or journal writes.")


def check_prebuilt_active_workout(app_port, port, password, reader, writer):
    origin = f"http://127.0.0.1:{app_port}"
    host = f"127.0.0.1:{port}"
    owner = owner_login(origin, password.decode("ascii"))
    journal = get_json(owner, origin, "/api/log")
    route = "/api/v1/active-workout"
    assert request(app_port, route, 403, token=writer)["error"]
    denied = mcp(port, host, writer, tool="get_active_workout")
    assert denied["result"]["isError"], denied
    initial = request(app_port, route, 200, token=reader)
    assert initial["active"] is None
    reporting_date = date.fromisoformat(initial["today"])
    slot = WEEKDAYS[reporting_date.weekday()]
    clock_id = uuid4().hex

    def clock_action(payload):
        response = browser_request(owner, origin, "/api/active-workout", method="POST",
                                   body=json.dumps({"id": clock_id, **payload}).encode(),
                                   headers={"Origin": origin, "Content-Type": "application/json"})
        return json.loads(response)["active"]

    started = clock_action({"action": "start", "date": reporting_date.isoformat(), "slot": slot})
    running = mcp(port, host, reader, tool="get_active_workout")["result"]["structuredContent"]["active"]
    assert {key: running[key] for key in ("date", "slot", "status")} == {
        "date": reporting_date.isoformat(), "slot": slot, "status": "running",
    }, running
    paused = clock_action({"action": "pause", "revision": started["revision"]})
    sampled = mcp(port, host, reader, tool="get_active_workout")["result"]["structuredContent"]
    direct = request(app_port, route, 200, token=reader)
    assert direct["active"] == sampled["active"] == {**running, "status": "paused", "elapsedSeconds": paused["elapsedSeconds"]}
    assert clock_action({"action": "finish", "revision": paused["revision"]}) is None
    cleared = mcp(port, host, reader, tool="get_active_workout")["result"]["structuredContent"]
    assert cleared["active"] is None
    assert get_json(owner, origin, "/api/log") == journal
    print("Prebuilt app and bridge agreed on the active workout, checked the read scope, and kept the journal unchanged.")


def check_agent_workout_timer(app, app_port, port, password, reader, writer):
    origin = f"http://127.0.0.1:{app_port}"
    host = f"127.0.0.1:{port}"
    _, credential_value = credential(app, "prebuilt-timer", "workout-timer:write")
    owner = owner_login(origin, password.decode("ascii"))
    journal = get_json(owner, origin, "/api/log")
    read_route = "/api/v1/workout-timer"
    write_route = f"{read_route}/actions"
    for token in (reader, writer):
        request(app_port, read_route, 403, token=token)
        denied = mcp(port, host, token, tool="get_workout_timer")
        assert denied["result"]["isError"], denied
    request(app_port, "/api/v1/active-workout", 403, token=credential_value)
    initial = request(app_port, read_route, 200, token=credential_value)
    assert initial["active"] is None
    day = initial["today"]
    slot = WEEKDAYS[date.fromisoformat(day).weekday()]

    def control(change, key):
        result = mcp(port, host, credential_value, tool="change_workout_timer",
                     arguments={"change": change, "idempotency_key": str(key)})["result"]
        return result["structuredContent"]

    start_key = uuid4()
    started = control({"action": "start", "date": day, "slot": slot}, start_key)["timer"]
    assert started["id"] == start_key.hex and started["revision"] == 1 and started["status"] == "running", started
    active = get_json(owner, origin, "/api/active-workout")["active"]
    assert active["id"] == started["id"] and active["status"] == "running", active
    pause_key = uuid4()
    pause = {"action": "pause", "id": started["id"], "revision": started["revision"]}
    paused = control(pause, pause_key)
    sampled = mcp(port, host, credential_value, tool="get_workout_timer")["result"]["structuredContent"]
    assert sampled["active"] == paused["timer"] and sampled["active"]["status"] == "paused", sampled
    request(app_port, write_route, 409, method="POST", token=credential_value, body=pause,
            headers={"Idempotency-Key": str(uuid4())})

    resumed = json.loads(browser_request(owner, origin, "/api/active-workout", method="POST",
                                        body=json.dumps({"action": "resume", "id": started["id"],
                                                         "revision": paused["timer"]["revision"]}).encode(),
                                        headers={"Origin": origin, "Content-Type": "application/json"}))["active"]
    finished = control({"action": "finish", "id": started["id"], "revision": resumed["revision"]}, uuid4())["timer"]
    assert finished["status"] == "finished" and finished["date"] == day and finished["slot"] == slot, finished
    assert control(pause, pause_key) == paused
    assert get_json(owner, origin, "/api/active-workout")["active"] is None
    assert get_json(owner, origin, "/api/log") == journal
    print("Prebuilt MCP and the owner controlled one scoped workout timer, replayed its original receipt, and kept the journal unchanged.")


def prebuilt(app_override, mcp_override, required_platform=None):
    if required_platform:
        def inspect(tag):
            return subprocess.run(["docker", "image", "inspect", tag], cwd=ROOT, timeout=60, capture_output=True)

        verify_prebuilt_pair(app_override, mcp_override, required_platform, inspect)
        print(f"Loaded app and MCP images match the adjacent package archives for {required_platform}.")
    password = b"Synthetic owner using prebuilt MCP"
    with installation(prebuilt_app=app_override, prebuilt_mcp=mcp_override) as (app, app_port, port):
        configuration = json.loads(app("config", "--format", "json", capture=True, mcp=True))
        services = configuration["services"]
        assert set(services) == {"app", "mcp"}
        for name, prefix in (("app", "fitness-log-local:"), ("mcp", "fitness-log-mcp-local:")):
            assert services[name].get("build") is None and services[name]["pull_policy"] == "never", name
            assert services[name]["image"].startswith(prefix), services[name]["image"]
        assert services["app"]["image"].split(":", 1)[1] == services["mcp"]["image"].split(":", 1)[1]
        assert services["app"]["platform"] == services["mcp"]["platform"]
        assert app_ports(configuration) == [("127.0.0.1", str(app_port), 8080), ("127.0.0.1", str(port), 8781)]
        assert not services["mcp"].get("volumes")
        app("run", "--pull", "never", "--rm", "--no-deps", "-T", "app", "python", "-c", SEED_PASSWORD, input=password)
        app("up", "-d", "--no-build", "--pull", "never", "--wait")
        assert_unpublished(port)
        reader_id, reader = credential(app, "prebuilt-reader", "workouts:read")
        _, writer = credential(app, "prebuilt-writer", "workouts:write")
        request(app_port, "/api/v1/workout-sets", 201, method="POST", token=writer,
                body={"date": DATE, "exerciseId": EXERCISE, "reps": 8, "resistance": "bodyweight"},
                headers={"Idempotency-Key": str(uuid4())})

        app("up", "-d", "--no-build", "--pull", "never", "--wait", mcp=True)
        host = f"127.0.0.1:{port}"
        wait_ready(port, host)
        check_catalog_guidance(app, app_port, port, f"127.0.0.1:{app_port}", host, reader)
        app("exec", "-T", "mcp", "python", "-c",
            "import os; assert (os.geteuid(), os.getegid()) == (10001, 10001); assert not os.path.exists('/data')", mcp=True)
        result = mcp(port, host, reader, tool="get_workout_day", arguments={"date": DATE})
        assert result["result"]["structuredContent"]["slots"] == {
            "wednesday": [{"exerciseId": EXERCISE, "setCount": 1}],
        }, result
        check_wrong_backend_recovery(app, port, host, "https://wrong-backend.fixture.invalid:8445", reader,
                                     prebuilt=True)
        denied = mcp(port, host, writer, tool="get_workout_day", arguments={"date": DATE})
        assert denied["result"]["isError"], denied
        check_prebuilt_schedule(app, app_port, port, password, reader)
        check_prebuilt_active_workout(app_port, port, password, reader, writer)
        check_agent_workout_timer(app, app_port, port, password, reader, writer)
        app("exec", "-T", "app", "python", "agent_tokens.py", "revoke", reader_id, capture=True, mcp=True)
        mcp(port, host, reader, status=401)
    print("Prebuilt Docker MCP passed with exclusively local images, no builds or pulls, and isolated scoped access.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-override", type=Path)
    parser.add_argument("--mcp-override", type=Path)
    parser.add_argument("--require-image-platform", choices=("linux/arm64", "linux/amd64"),
                        help="Verify both loaded images against their adjacent archives and engine architecture")
    args = parser.parse_args()
    if bool(args.app_override) != bool(args.mcp_override) or (args.require_image_platform and not args.app_override):
        parser.error("The prebuilt check needs both image overrides.")
    if args.app_override:
        prebuilt(args.app_override.resolve(strict=True), args.mcp_override.resolve(strict=True), args.require_image_platform)
    else:
        main()
