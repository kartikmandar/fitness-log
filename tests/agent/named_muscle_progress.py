"""Exercise scoped muscle progress through named clients on a loopback-only fixture."""

from datetime import datetime, timedelta
import json
import os
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from named_clients import (
    HTTP_TOKEN_ENV, SERVER_NAME, claude_app, claude_prompt, codex_app, issue_owner_credential,
    local_messages_api, login_owner, main, mcp_http_bridge,
)
from shared_server import ALL_WORKOUT_DAYS, clean_records


TOOL = "get_muscle_progress"
CLAUDE_TOOL = f"mcp__{SERVER_NAME}__{TOOL}"
TIMEZONE = "Asia/Kolkata"
PATH = "/api/v1/progress/muscles"
CUSTOM_ID = "synthetic-private-exercise"
UNKNOWN_ID = "synthetic-unregistered-history"
ALIAS_ID = "openactivity-lib-1788127154785-e8w69v"
RETIRED_ID = "openactivity-lib-1775591936138-we2udo"
TARGETS = {"abdominals": 9, "lats": 12}
PROMPT = "Read the synthetic weekly muscle progress fixture for both reporting weeks."


def session(when, exercises):
    return {"workouts": {ALL_WORKOUT_DAYS[when.weekday()]: exercises}}


def seed_muscle_fixture(app):
    today = datetime.now(app.zone).date()
    start = today - timedelta(days=today.weekday())
    previous_day = today - timedelta(days=7)
    old_monday = start - timedelta(days=14)
    row = {"reps": 4, "resistance": "bodyweight", "setup": "Private synthetic setup"}
    warm_up = {**row, "reps": 99, "setType": "warm-up"}
    current = session(today, {
        "floor-push-up": [row, warm_up],
        "arms-down-dead-bug": [{**row, "setType": "drop"}],
        ALIAS_ID: [{**row, "setType": "failure"}],
        "oedb-129": [row],
        RETIRED_ID: [row],
        CUSTOM_ID: [row],
        UNKNOWN_ID: [row],
    })
    current.update(notes="Private synthetic journal prose", steps=2000, proteinMeals=3)
    records = {
        today.isoformat(): current,
        previous_day.isoformat(): session(previous_day, {"floor-push-up": [row, warm_up]}),
        old_monday.isoformat(): session(old_monday, {"floor-push-up": [warm_up]}),
    }
    later_previous = today.weekday() < 6
    if later_previous:
        off_cutoff = previous_day + timedelta(days=1)
        records[off_cutoff.isoformat()] = session(off_cutoff, {"arms-down-dead-bug": [row, row]})
    app.store.write(clean_records(records, portable=True), 0)
    app.routines.write({"revision": 0, "routines": [], "schedule": {}, "customExercises": [{
        "id": CUSTOM_ID, "name": "Private synthetic exercise title", "equipmentGroup": "bodyweight",
        "difficulty": "intermediate", "primaryMuscles": ["abdominals", "lats"],
    }]})
    app.preferences.write({"revision": 0, "muscleSetTargetChanges": TARGETS, "targetChanges": {"dailySteps": 7000}})
    return today, start, previous_day, later_previous


def week(first, last, total, classified, unclassified, **groups):
    return {"weekStart": first.isoformat(), "weekEnd": last.isoformat(), "totalWorkSets": total,
            "classifiedSets": classified, "unclassifiedSets": unclassified, "byMuscle": groups}


def assert_report(value, expected):
    def normalized(summary):
        groups = summary["byMuscle"]
        counts = {item["muscle"]: item["sets"] for item in groups}
        assert len(counts) == len(groups) and all(set(item) == {"muscle", "sets"} for item in groups)
        return {**summary, "byMuscle": counts}

    assert {**value, "current": normalized(value["current"]), "previous": normalized(value["previous"])} == expected


def expected_reports(app):
    today, start, previous_day, later = seed_muscle_fixture(app)
    previous_start = start - timedelta(days=7)
    old_start = start - timedelta(days=14)
    base = {"date": today.isoformat(), "timezone": TIMEZONE,
            "previous": week(previous_start, previous_day, 1, 1, 0, chest=1, triceps=1)}
    restricted = {**base, "current": week(start, today, 5, 4, 1, abdominals=1, chest=2, lats=1, triceps=1)}
    opted_in = {**base, "current": week(start, today, 7, 5, 2, abdominals=2, chest=2, lats=2, triceps=1),
                "targets": TARGETS}
    full_past_groups = {"chest": 1, "triceps": 1}
    if later:
        full_past_groups["abdominals"] = 2
    historical_total = 3 if later else 1
    historical = {"date": previous_day.isoformat(), "timezone": TIMEZONE,
                  "current": week(previous_start, start - timedelta(days=1),
                                  historical_total, historical_total, 0, **full_past_groups),
                  "previous": week(old_start, previous_start - timedelta(days=1), 0, 0, 0)}
    empty = {"date": old_start.isoformat(), "timezone": TIMEZONE,
             "current": historical["previous"],
             "previous": week(old_start - timedelta(days=7), old_start - timedelta(days=1), None, 0, 0)}
    return restricted, opted_in, historical, empty


def check_denial(origin, status, token=None, **query):
    headers = {} if token is None else {"Authorization": f"Bearer {token}"}
    request = Request(f"{origin}{PATH}?{urlencode(query)}", headers=headers)
    try:
        with urlopen(request, timeout=6):
            raise AssertionError(f"Expected the fixture endpoint to return {status}.")
    except HTTPError as error:
        with error:
            assert error.code == status and error.headers["Cache-Control"] == "no-store"
            assert set(json.load(error)) == {"error"}


async def check_codex_reports(directory, transport, env, checks):
    async with codex_app(directory, transport, env) as call_tool:
        for request_id, (arguments, expected) in enumerate(checks, 4):
            result = await call_tool(request_id, TOOL, arguments)
            if expected is None:
                assert result["isError"] and not result.get("structuredContent")
            else:
                assert not result.get("isError")
                assert_report(result["structuredContent"], expected)


async def check_claude_reports(directory, transport, env, checks):
    calls = {}
    previous = None
    for index, (arguments, _) in enumerate(checks, 1):
        call_id = f"toolu_muscle_progress_{index}"
        calls[previous] = (call_id, CLAUDE_TOOL, arguments)
        previous = call_id
    with local_messages_api(PROMPT, calls) as (provider, observed):
        async with claude_app(directory, transport, provider, (CLAUDE_TOOL,), env) as process:
            await claude_prompt(process, PROMPT)
            assert set(observed) == {call_id for call_id, _, _ in calls.values()}
            for (call_id, _, _), (_, expected) in zip(calls.values(), checks, strict=True):
                assert_report(json.loads(observed[call_id]["content"]), expected)


async def run_muscle_checks(directory, adapter, origin, app):
    restricted, opted_in, historical, empty = expected_reports(app)
    before = (app.store.read(), app.routines.read(), app.preferences.read())
    owner = login_owner(origin)
    read = issue_owner_credential(owner, origin, "Synthetic muscle progress read", ("workouts:read",))
    full = issue_owner_credential(owner, origin, "Synthetic muscle progress goals",
                                  ("workouts:read", "routines:read", "targets:read"))
    targets_only = issue_owner_credential(owner, origin, "Synthetic targets only", ("targets:read",))
    today, past = {"date": restricted["date"]}, {"date": historical["date"]}
    requested = {"include_custom": True, "include_targets": True}
    check_denial(origin, 401, **today)
    check_denial(origin, 403, targets_only, **today, includeTargets="true")
    check_denial(origin, 403, read, **today, includeTargets="true")
    check_denial(origin, 403, read, **today, includeCustom="true")

    environment = {}
    for label, token in (("read", read), ("full", full)):
        token_file = directory / f"fixture-token-{label}"
        with os.fdopen(os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="ascii") as output:
            output.write(token + "\n")
        environment[label] = {"FITNESSLOG_BASE_URL": origin, "FITNESSLOG_TOKEN_FILE": str(token_file)}
    narrow_checks = ((today, restricted), (past, historical), ({"date": empty["date"]}, empty))
    full_checks = (({**today, **requested}, opted_in), ({**past, **requested}, historical))
    denied = (({**today, "include_custom": True}, None), ({**today, "include_targets": True}, None))
    await check_codex_reports(directory, {"command": adapter, "env_vars": list(environment["read"])},
                              environment["read"], (*narrow_checks, *denied))
    await check_claude_reports(directory, {"type": "stdio", "command": adapter, "env": environment["full"]},
                               None, full_checks)
    print("Named Codex and Claude Code calls passed through the installed stdio command.", flush=True)

    async with mcp_http_bridge(directory, adapter, origin) as endpoint:
        await check_codex_reports(directory, {"url": endpoint, "bearer_token_env_var": HTTP_TOKEN_ENV},
                                  {HTTP_TOKEN_ENV: full}, full_checks)
        await check_claude_reports(directory, {"type": "http", "url": endpoint,
                                              "headers": {"Authorization": f"Bearer ${{{HTTP_TOKEN_ENV}}}"}},
                                   {HTTP_TOKEN_ENV: read}, narrow_checks)
    print("Named Codex and Claude Code calls passed through bearer-authenticated MCP HTTP.", flush=True)
    assert (app.store.read(), app.routines.read(), app.preferences.read()) == before
    print("Current and historical counts, aliases, warm-ups, scopes and unchanged owner records verified.", flush=True)


if __name__ == "__main__":
    main(run_muscle_checks, timezone=TIMEZONE)
