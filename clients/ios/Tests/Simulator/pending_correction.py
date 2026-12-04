#!/usr/bin/env python3
"""Seed and verify the disposable iOS pending-correction pairing test."""

import argparse
from datetime import UTC, date, datetime
from http.client import HTTPException
import json
from pathlib import Path
import plistlib
import stat
import sys
from urllib.parse import urlencode
from uuid import uuid4

from verify_enrollment import (
    DEVICE_KEY, DEVICES, PAIRING_CODE, FixtureError, FixtureIssuer, read_fixture, require, write_private_json,
)


BASELINE_WEIGHT_KG = 75.4
ENROLL = "/api/v1/health/enroll"
BATCHES = "/api/v1/health/batches"
TEST_TARGET = "FitnessLogHealthUITests"
FIXTURE_VARIABLE = "FITNESSLOG_CORRECTION_TEST_FIXTURE"


def set_test_host_fixture(test_run, fixture):
    if "TestConfigurations" in test_run:
        targets = [target for configuration in test_run["TestConfigurations"] if configuration.get("IsEnabled", True)
                   for target in configuration["TestTargets"] if target.get("BlueprintName") == TEST_TARGET]
    else:
        targets = [test_run[TEST_TARGET]] if TEST_TARGET in test_run else []
    require(len(targets) == 1, "Expected one enabled Fitness Log UI test target in the generated xctestrun file.")
    environment = targets[0].setdefault("EnvironmentVariables", {})
    require(FIXTURE_VARIABLE not in environment, "Use a fresh xctestrun file for the pending-correction test.")
    environment[FIXTURE_VARIABLE] = json.dumps(fixture)


def private_file(path):
    mode = path.lstat().st_mode
    require(stat.S_ISREG(mode) and not mode & 0o077, "Expected a private fixture file.")
    return path


def redeem(issuer, timezone, code):
    require(PAIRING_CODE.fullmatch(code), "Expected a synthetic Apple Health invitation.")
    device, _ = issuer.request(
        "POST", ENROLL, 201, "The fixture invitation did not redeem.", body=json.dumps({"provider": "healthkit"}),
        headers={"Authorization": f"Bearer {code}", "Content-Type": "application/json"},
    )
    require(device["provider"] == "healthkit" and device["timezone"] == timezone
            and DEVICE_KEY.fullmatch(device["token"]) and device["token"].split(".", 1)[0][3:] == device["deviceId"],
            "The issuer returned an unexpected Apple Health enrollment.")
    return device


def snapshot(issuer, owner, day):
    query = urlencode({"start": day, "end": day})
    devices, _ = issuer.request("GET", DEVICES, 200, "The owner could not read fixture devices.", headers=owner)
    journal, _ = issuer.request("GET", "/api/log", 200, "The owner could not read the fixture journal.", headers=owner)
    measurements, _ = issuer.request("GET", f"/api/health-data?{query}", 200,
                                     "The owner could not read fixture measurements.", headers=owner)
    return {"devices": devices, "journal": journal, "measurements": measurements}


def prepare(fixture, issuer, args):
    test_run_path = private_file(args.xctestrun)
    test_run = plistlib.loads(test_run_path.read_bytes())
    owner = issuer.owner(fixture)
    day = date.fromisoformat(fixture["reportingDate"]).isoformat()
    timezone = fixture["reportingTimezone"]
    require(timezone == "UTC", "The pending-correction fixture must use UTC.")
    before = snapshot(issuer, owner, day)
    journal = before["journal"]
    require(before["devices"] == {"enabled": True, "devices": []}
            and before["measurements"] == {"revision": 0, "timezone": timezone, "days": {}}
            and journal["revision"] == 1 and set(journal["records"]) == {day}
            and journal["records"][day]["weight"] == fixture["manualWeightKg"],
            "Expected a clean disposable issuer with one seeded manual journal entry.")
    primary = redeem(issuer, timezone, fixture["pairing"]["code"])
    receipt, _ = issuer.request(
        "POST", BATCHES, 200, "The fixture did not accept the synthetic sequence-1 weight.",
        body=json.dumps({"sequence": 1, "timezone": timezone, "days": {day: {"health": {"weightKg": BASELINE_WEIGHT_KG}}}}),
        headers={"Authorization": f"Bearer {primary['token']}", "Idempotency-Key": str(uuid4()),
                 "Content-Type": "application/json"},
    )
    require(receipt["sequence"] == 1 and receipt["daysUpdated"] == 1, "The synthetic baseline receipt was unexpected.")
    invitation, _ = issuer.request(
        "POST", DEVICES, 201, "The fixture owner could not create the second invitation.",
        body=json.dumps({"provider": "healthkit"}),
        headers={**owner, "Origin": issuer.origin, "Content-Type": "application/json"},
    )
    require(invitation["provider"] == "healthkit" and PAIRING_CODE.fullmatch(invitation["code"])
            and invitation["code"] != fixture["pairing"]["code"], "Expected a distinct Apple Health invitation.")
    saved = snapshot(issuer, owner, day)
    devices = saved["devices"]["devices"]
    require(len(devices) == 1 and devices[0]["deviceId"] == primary["deviceId"]
            and devices[0]["provider"] == "healthkit" and devices[0]["revokedAt"] is None
            and devices[0]["lastSync"] == receipt["lastSync"], "Expected exactly one active Apple Health device.")
    require(saved["journal"] == journal and saved["measurements"] == {
        "revision": 1, "timezone": timezone, "days": {day: {"weightKg": {
            "value": BASELINE_WEIGHT_KG, "deviceId": primary["deviceId"], "provider": "healthkit",
            "sequence": 1, "revision": 1, "updatedAt": receipt["lastSync"],
        }}},
    }, "The synthetic baseline changed the journal or unexpected measurements.")
    set_test_host_fixture(test_run, {"origin": issuer.origin, "timezone": timezone,
                                    "existingKey": primary["token"], "blockedCode": invitation["code"]})
    test_run_path.write_bytes(plistlib.dumps(test_run))
    write_private_json(args.outbox_seed, {"origin": issuer.origin, "deviceID": primary["deviceId"], "day": day,
                                          "timezone": timezone, "weightKg": BASELINE_WEIGHT_KG})
    write_private_json(args.checkpoint, {"origin": issuer.origin, "expiresAt": invitation["expiresAt"],
                                          "code": invitation["code"], "snapshot": saved})
    print("Prepared the synthetic baseline, a fresh invitation, and the witness checkpoint.")


def verify_saved_outbox(seed_dir, simulator_dir):
    seed_files = list(seed_dir.glob("*.json"))
    require(len(seed_files) == 1, "Expected one staged correction outbox.")
    original = json.loads(seed_files[0].read_text())["pending"]
    retained = json.loads((simulator_dir / seed_files[0].name).read_text())["pending"]
    require(original["sequence"] == 2 and original == retained, "The app changed the approved correction outbox.")


def verify(fixture, issuer, args):
    verify_saved_outbox(args.staged_outbox, args.simulator_outbox)
    checkpoint = json.loads(private_file(args.checkpoint).read_text())
    require(checkpoint["origin"] == issuer.origin, "The checkpoint belongs to a different fixture.")
    require(datetime.fromisoformat(checkpoint["expiresAt"]) > datetime.now(UTC),
            "The second fixture invitation expired before verification.")
    owner = issuer.owner(fixture)
    day = date.fromisoformat(fixture["reportingDate"]).isoformat()
    before = checkpoint["snapshot"]
    require(len(before["devices"]["devices"]) == 1 and snapshot(issuer, owner, day) == before,
            "The UI attempt changed device, journal or Health state.")
    second = redeem(issuer, fixture["reportingTimezone"], checkpoint["code"])
    after = snapshot(issuer, owner, day)
    primary = before["devices"]["devices"][0]
    devices = {item["deviceId"]: item for item in after["devices"]["devices"]}
    require(second["deviceId"] != primary["deviceId"] and set(devices) == {primary["deviceId"], second["deviceId"]}
            and devices[primary["deviceId"]] == primary and devices[second["deviceId"]]["provider"] == "healthkit"
            and devices[second["deviceId"]]["lastSync"] is None and devices[second["deviceId"]]["revokedAt"] is None,
            "The owner probe did not create only the expected second device.")
    require(after["journal"] == before["journal"] and after["measurements"] == before["measurements"],
            "The owner probe changed the manual journal or Health measurements.")
    print("Verified the saved correction, the unused invitation, and the unchanged manual journal and baseline.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action", required=True)
    for action, paths in (("prepare", ("xctestrun", "outbox-seed")),
                          ("verify", ("staged-outbox", "simulator-outbox"))):
        command = modes.add_parser(action)
        for path in ("connection", "ca", "checkpoint", *paths):
            command.add_argument(f"--{path}", type=Path, required=True)
    args = parser.parse_args()
    try:
        fixture = read_fixture(args.connection)
        issuer = FixtureIssuer(fixture, args.ca)
        (prepare if args.action == "prepare" else verify)(fixture, issuer, args)
    except FixtureError as error:
        print(f"Pending-correction fixture failed. {error}", file=sys.stderr)
        return 1
    except (OSError, HTTPException, AttributeError, IndexError, KeyError, TypeError, ValueError, plistlib.InvalidFileException):
        print("Pending-correction fixture failed. Could not validate a private input or the HTTPS response.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
