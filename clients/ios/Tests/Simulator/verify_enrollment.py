#!/usr/bin/env python3
"""Prepare and verify a disposable Apple Health enrollment over trusted HTTPS."""

import argparse
from datetime import UTC, date, datetime
from http.client import HTTPSConnection, HTTPException
import json
import os
from pathlib import Path
import re
import ssl
import stat
import sys
from urllib.parse import urlencode, urlsplit


PAIRING_CODE = re.compile(r"p1_[A-Za-z0-9_-]{32}")
DEVICE_KEY = re.compile(r"h1_[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}")
OWNER_PASSWORD = re.compile(r"[A-Za-z0-9_-]{43}")
SESSION_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
DEVICES = "/api/health-devices"


class FixtureError(Exception):
    """A deliberately credential-free failure message."""


def require(condition, message):
    if not condition:
        raise FixtureError(message)


def read_fixture(path):
    mode = path.lstat().st_mode
    require(stat.S_ISREG(mode) and not mode & 0o077, "Expected a private fixture connection file.")
    fixture = json.loads(path.read_text(encoding="utf-8"))
    origin = urlsplit(fixture["origin"])
    require(origin.port and fixture["origin"] == f"https://127.0.0.1:{origin.port}",
            "The simulator fixture needs an exact IPv4 loopback HTTPS origin.")
    require(fixture["pairing"]["provider"] == "healthkit" and PAIRING_CODE.fullmatch(fixture["pairing"]["code"]),
            "Expected an Apple Health fixture invitation.")
    require(OWNER_PASSWORD.fullmatch(fixture["ownerPassword"]), "Expected a generated fixture owner password.")
    return fixture


def write_bundle_config(path, fixture):
    config = {
        "origin": fixture["origin"],
        "code": fixture["pairing"]["code"],
        "timezone": fixture["reportingTimezone"],
    }
    write_private_json(path, config)


def write_private_json(path, value):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        json.dump(value, file)
        file.write("\n")


def redact_log(path, fixture):
    log = path.read_text(encoding="utf-8", errors="replace")
    log = log.replace(fixture["ownerPassword"], "[redacted owner password]")
    log = PAIRING_CODE.sub("[redacted pairing code]", log)
    print(DEVICE_KEY.sub("[redacted device key]", log), end="")


class FixtureIssuer:
    def __init__(self, fixture, certificate):
        self.origin = fixture["origin"]
        self.port = urlsplit(self.origin).port
        self.context = ssl.create_default_context(cafile=str(certificate))

    def request(self, method, path, status, message, *, body=None, headers=None):
        client = HTTPSConnection("127.0.0.1", self.port, context=self.context, timeout=5)
        try:
            client.request(method, path, body=body, headers=headers or {})
            response = client.getresponse()
            require(response.status == status, message)
            content = response.read()
            data = json.loads(content) if response.getheader("Content-Type", "").startswith("application/json") else None
            return data, response.headers
        finally:
            client.close()

    def owner(self, fixture):
        _, login = self.request(
            "POST", "/login", 303, "The separate fixture owner login failed.",
            body=urlencode({"password": fixture["ownerPassword"]}),
            headers={"Origin": self.origin, "Content-Type": "application/x-www-form-urlencoded"},
        )
        cookie, *attributes = login.get("Set-Cookie", "").split(";")
        name, _, token = cookie.partition("=")
        require(name == f"__Host-fitness_session-{self.port}" and SESSION_TOKEN.fullmatch(token) and
                {"Path=/", "Secure", "HttpOnly", "SameSite=Strict"} <= {item.strip() for item in attributes},
                "The owner login did not issue the expected private session cookie.")
        return {"Cookie": cookie}


def verify_enrollment(fixture, certificate):
    issuer = FixtureIssuer(fixture, certificate)
    request = issuer.request
    request("GET", DEVICES, 401, "The device registry was accessible without owner authentication.")
    owner = issuer.owner(fixture)

    devices, _ = request("GET", DEVICES, 200, "The fixture owner could not read registered devices.", headers=owner)
    registered = devices["devices"]
    require(devices["enabled"] and len(registered) == 1 and registered[0]["provider"] == "healthkit" and
            registered[0]["revokedAt"] is None and registered[0]["lastSync"] is None,
            "Expected exactly one active Apple Health device with no accepted sync.")

    enrollment = fixture["pairing"]
    require(datetime.fromisoformat(enrollment["expiresAt"]) > datetime.now(UTC),
            "The fixture invitation expired before its one-use check.")
    request(
        "POST", "/api/v1/health/enroll", 401, "The fixture accepted an enrollment invitation twice.",
        body=json.dumps({"provider": "healthkit"}),
        headers={"Authorization": f"Bearer {enrollment['code']}", "Content-Type": "application/json"},
    )
    after_replay, _ = request("GET", DEVICES, 200, "The fixture owner could not recheck devices.", headers=owner)
    require(after_replay == devices, "The rejected enrollment changed the device registry.")

    day = date.fromisoformat(fixture["reportingDate"]).isoformat()
    journal, _ = request("GET", "/api/log", 200, "The fixture owner could not read the journal.", headers=owner)
    require(journal["revision"] == 1 and set(journal["records"]) == {day}
            and journal["records"][day]["weight"] == fixture["manualWeightKg"],
            "Enrollment changed the seeded manual journal.")
    query = urlencode({"start": day, "end": day})
    health, _ = request("GET", f"/api/health-data?{query}", 200,
                        "The fixture owner could not read health state.", headers=owner)
    require(health == {"revision": 0, "timezone": fixture["reportingTimezone"], "days": {}},
            "Pairing wrote unexpected Health data.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--prepare", type=Path, help="Write the private XCTest bundle configuration")
    mode.add_argument("--redact", type=Path, help="Print test output with fixture credentials removed")
    parser.add_argument("fixture_connection", type=Path)
    parser.add_argument("trusted_certificate", type=Path)
    args = parser.parse_args()
    try:
        fixture = read_fixture(args.fixture_connection)
        if args.prepare:
            write_bundle_config(args.prepare, fixture)
        elif args.redact:
            redact_log(args.redact, fixture)
        else:
            verify_enrollment(fixture, args.trusted_certificate)
            print("Verified one-use Apple Health pairing, separate owner access, and unchanged journal and health data.")
    except FixtureError as error:
        print(f"Simulator pairing fixture failed. {error}", file=sys.stderr)
        return 1
    except (OSError, HTTPException, AttributeError, IndexError, KeyError, TypeError, ValueError):
        print("Simulator pairing fixture failed. Could not validate the private fixture or its HTTPS response.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
