"""Verify a disposable Compose upgrade between two Fitness Log Git refs or release packages."""

import argparse
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import tarfile
import tempfile
from urllib.parse import urlencode

from compose_package import REVISION_LABEL, image_archive_ids
from compose_smoke import (
    SEED_PASSWORD, VERIFY_MODES, fixture_rows, get_json, inspect_prebuilt_image, loopback_opener,
    owner_login, request, save_json, wait_for_http_health,
)


ROOT = Path(__file__).resolve().parents[1]
TIMEZONE = "Asia/Kolkata"
UNITS = "imperial"
PREFERENCES = "/api/preferences"
DATE = "2024-01-03"
HEALTH_HISTORY = f"/api/health-data?start={DATE}&end={DATE}"
HEALTH_DEVICES = "/api/health-devices"
HEALTH_RECEIPTS = """
SELECT device_id, key_digest, batch_digest, sequence, revision, accepted_at, days_updated
FROM health_ingest_receipts ORDER BY device_id, sequence
"""
HEALTH_CREDENTIAL_STATE = "SELECT device_id, revoked_at, token_digest IS NOT NULL FROM health_devices ORDER BY device_id"
SEED_HEALTH_HISTORY = f"""
import os
from portable import PortableApp
app = PortableApp(os.environ)
device = app.health.register_device("healthkit")
app.health.ingest(device.token, "synthetic-upgrade-health-receipt", {{
    "sequence": 1, "timezone": "{TIMEZONE}",
    "days": {{"{DATE}": {{"steps": 5005, "sleepMinutes": 430, "health": {{"weightKg": 68.15}}}}}}
}})
"""


def git(*args, **options):
    # Hooks and parent Git processes can export a different repository into this check.
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", GIT_ATTR_NOSYSTEM="1",
               GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")
    return subprocess.run(["git", "--no-replace-objects", "-c", "protocol.allow=never", *args],
                          cwd=ROOT, env=env, timeout=60, **options)


def resolve_refs(older, newer):
    def resolve(ref):
        result = git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}",
                     capture_output=True, text=True, check=True).stdout.strip()
        if not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", result):
            raise ValueError(f"Git did not resolve {ref!r} to one commit.")
        return result

    old_commit, new_commit = resolve(older), resolve(newer)
    if old_commit == new_commit or git("merge-base", "--is-ancestor", old_commit, new_commit).returncode:
        raise ValueError("Select distinct refs with the older commit on the newer commit's history.")
    return old_commit, new_commit


def checkout_archive(commit, target):
    target.mkdir(mode=0o700)
    with tempfile.TemporaryFile() as stream:
        git("archive", "--format=tar", commit, stdout=stream, check=True)
        stream.seek(0)
        with tarfile.open(fileobj=stream) as archive:
            members = archive.getmembers()
            if any(not (entry.isfile() or entry.isdir()) for entry in members):
                raise ValueError("The archived source must contain only regular files and directories.")
            archive.extractall(target, members=members, filter="data")
    for path in ("Dockerfile", "compose.yaml", ".dockerignore", "app/portable.py", "app/manage.py"):
        if not (target / path).is_file():
            raise ValueError(f"The archived revision is missing {path}.")


def loopback_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def docker(*args, **options):
    return subprocess.run(["docker", *args], timeout=240, **options)


class Installation:
    def __init__(self, source, control, name, port, commit, image, platform, *, image_override=None):
        self.source = source
        self.name = name
        self.volume = name + "-data"
        self.origin = f"http://127.0.0.1:{port}"
        self.image = image
        self.commit = commit
        self.platform = platform
        self.prebuilt = image_override is not None
        override = control / (f"{name}-{commit[:12]}.json" if commit else f"{name}.json")
        isolated = {"volumes": {"data": {"name": self.volume}}}
        if not self.prebuilt:
            app = {"image": image, "build": {"labels": {REVISION_LABEL: commit}}}
            if platform:
                app["platform"] = platform
            isolated["services"] = {"app": app}
        override.write_text(json.dumps(isolated), encoding="utf-8")
        self.options = ["--env-file", str(control / "empty.env"), "-p", name, "-f", str(source / "compose.yaml"),
                        "-f", str(override)]
        self.env = {key: value for key, value in os.environ.items() if not key.startswith(("COMPOSE_", "FITNESSLOG_"))}
        self.env.update(FITNESSLOG_BIND_ADDRESS="127.0.0.1", FITNESSLOG_PORT=str(port), FITNESSLOG_ORIGIN="",
                        FITNESSLOG_TIMEZONE=TIMEZONE, FITNESSLOG_UNITS=UNITS, FITNESSLOG_HEALTH_TOKEN_FILE="")
        if self.prebuilt:
            base_config = self.read_config()
            self.options.extend(("-f", str(image_override)))
        config = self.read_config()
        self.validate_config(config, port)
        if self.prebuilt:
            def inspect(name):
                return docker("image", "inspect", name, cwd=self.source, env=self.env, capture_output=True)

            self.image, self.loaded_image, self.commit = inspect_prebuilt_image(base_config, config, inspect, platform)
            archive = image_override.with_name(f"fitness-log-image-{self.loaded_image['Architecture']}.tar.gz")
            if self.loaded_image["Id"] not in image_archive_ids(archive, self.image, platform, self.commit):
                raise ValueError(f"Loaded image {self.image} does not match its adjacent package archive.")

    def run(self, command, *args, check=True, **options):
        if self.prebuilt and command in {"run", "up"}:
            args = ("--pull", "never", *args)
        return docker("compose", *self.options, command, *args, cwd=self.source, env=self.env, check=check, **options)

    def read_config(self):
        return json.loads(self.run("config", "--format", "json", capture_output=True).stdout)

    def validate_config(self, config, port):
        if set(config["services"]) != {"app"} or set(config.get("volumes", {})) != {"data"}:
            raise ValueError("Expected the portable app and its single named data volume.")
        app = config["services"]["app"]
        mount = app.get("volumes", [])
        volume = config["volumes"]["data"]
        ports = app.get("ports", [])
        if (len(mount) != 1 or any(mount[0].get(key) != value for key, value in
                                   {"type": "volume", "source": "data", "target": "/data"}.items())
                or volume.get("name") != self.volume or volume.get("external") or volume.get("driver_opts")):
            raise ValueError("Expected an isolated named volume mounted at /data.")
        if (len(ports) != 1 or ports[0].get("host_ip") != "127.0.0.1" or str(ports[0].get("published")) != str(port)
                or ports[0].get("target") != 8080):
            raise ValueError("Expected one loopback-only test port.")
        if not self.prebuilt:
            build = app.get("build", {})
            if (Path(build.get("context", "")).resolve() != self.source.resolve()
                    or build.get("dockerfile") != "Dockerfile" or build.get("additional_contexts")
                    or app.get("image") != self.image or build.get("labels", {}).get(REVISION_LABEL) != self.commit):
                raise ValueError("Expected to build the named image only from the verified archive.")
        if (app.get("privileged") or app.get("network_mode") or app.get("pid") or app.get("ipc")
                or app.get("devices") or app.get("volumes_from") or app.get("configs") or app.get("secrets")
                or any(network.get("external") for network in config.get("networks", {}).values())):
            raise ValueError("The fixture cannot attach to privileged or external resources.")

    def ensure_absent(self):
        if docker("volume", "inspect", self.volume, capture_output=True).returncode == 0:
            raise ValueError("The disposable volume name is already in use.")
        if docker("ps", "-aq", "--filter", f"label=com.docker.compose.project={self.name}",
                  capture_output=True, check=True).stdout.strip():
            raise ValueError("The disposable Compose project name is already in use.")

    def prepare_image(self):
        if self.prebuilt:
            image = self.loaded_image
        else:
            self.run("build", "app")
            image, = json.loads(docker("image", "inspect", self.image, capture_output=True, check=True).stdout)
        assert image["Config"]["Labels"][REVISION_LABEL] == self.commit
        if self.platform:
            assert f"{image['Os']}/{image['Architecture']}" == self.platform
        return image["Id"], image["Architecture"]

    def seed_password(self, password):
        self.run("run", "--rm", "--no-deps", "-T", "app", "python", "-c", SEED_PASSWORD, input=password.encode())

    def start(self, image_id, *, replace=False):
        recreate = ["--force-recreate"] if replace else []
        self.run("up", "-d", "--wait", "--wait-timeout", "65", "--no-build", *recreate)
        identifier = self.run("ps", "-q", "app", capture_output=True, text=True).stdout.strip()
        container, = json.loads(docker("inspect", identifier, capture_output=True, check=True).stdout)
        assert container["Image"] == image_id
        assert [(mount["Type"], mount.get("Name"), mount["Destination"]) for mount in container["Mounts"]
                if mount["Destination"] == "/data"] == [("volume", self.volume, "/data")]
        wait_for_http_health(loopback_opener(), self.origin)
        return identifier

    def down(self):
        return self.run("down", "--volumes", "--remove-orphans", check=False)


def deployment_config(browser, origin):
    config = get_json(browser, origin, "/api/config")
    return {"mode": config["mode"], "timezone": config["timezone"], "units": config["units"],
            "healthSync": config["features"]["healthSync"]}


def seed_old(installation, password, *, expect_tracking_migration):
    origin = installation.origin
    request(loopback_opener(), origin, "/api/log", status=401)
    browser = owner_login(origin, password)
    config = deployment_config(browser, origin)
    assert config == {"mode": "shared", "timezone": TIMEZONE, "units": UNITS, "healthSync": False}
    assert get_json(browser, origin, "/api/log") == {"revision": 0, "records": {}}
    assert get_json(browser, origin, PREFERENCES) == {"revision": 0, "targets": {}}
    workout = {"hip-hinge": [{"durationSeconds": 34, "resistance": "bodyweight", "rpe": 7.5}],
               "floor-push-up": [{"reps": 10, "resistance": "external-load", "load": 12.5, "unit": "lb", "rir": 0}]}
    quick = {"slot": "wednesday", "exercises": [{"exerciseId": "hip-hinge", "name": "Archive hinge fixture"},
                                                   {"exerciseId": "floor-push-up", "name": "Archive press fixture"}]}
    entry = {"workouts": {"wednesday": workout}, "quickWorkout": quick, "steps": 4321, "sleepMinutes": 444,
             "weight": 67.6, "waist": 81, "proteinMeals": 2, "kneeNext": 1, "notes": "Disposable upgrade fixture"}
    saved_log = save_json(browser, origin, "/api/log", {"revision": 0, "records": {DATE: entry}})
    assert saved_log["revision"] == 1 and saved_log["records"][DATE]["quickWorkout"] == quick
    for field in ("workouts", "steps", "sleepMinutes", "weight", "waist", "proteinMeals", "kneeNext", "notes"):
        assert saved_log["records"][DATE][field] == entry[field]
    routines = {"revision": 0, "customExercises": [], "schedule": {"monday": "fixture-strength"},
                "routines": [{"id": "fixture-strength", "name": "Upgrade fixture routine", "exercises": [
                    {"exerciseId": "floor-push-up", "sets": 3, "reps": 8, "progression": {"minReps": 8, "maxReps": 12}},
                ]}]}
    saved_routines = save_json(browser, origin, "/api/routines", routines)
    assert saved_routines["revision"] == 1 and saved_routines["routines"] == routines["routines"]
    preferences = {"revision": 0, "targets": {"dailySteps": 7000}, "displayUnits": "metric", "setupDismissed": True}
    saved_preferences = save_json(browser, origin, PREFERENCES, preferences)
    assert saved_preferences == {**preferences, "revision": 1}
    assert get_json(browser, origin, "/api/offline-workouts")["units"] == "metric"
    if expect_tracking_migration:
        save_json(browser, origin, PREFERENCES, {"revision": 1, "tracking": {"nutrition": False}}, status=400)
        assert get_json(browser, origin, PREFERENCES) == saved_preferences
    return browser, {"/api/log": saved_log, "/api/routines": saved_routines, PREFERENCES: saved_preferences,
                     "/api/config": config}


def verify_documents(browser, origin, expected):
    for path, saved in expected.items():
        actual = deployment_config(browser, origin) if path == "/api/config" else get_json(browser, origin, path)
        assert actual == saved, f"Unexpected document after recreation or restore for {path}."
    assert get_json(browser, origin, "/api/offline-workouts")["units"] == "metric"


def tracking_after_upgrade(browser, origin, original):
    first = save_json(browser, origin, PREFERENCES, {
        "revision": original["revision"], "tracking": {"nutrition": False, "measurements": False, "recovery": True},
    })
    expect = {**original, "revision": original["revision"] + 1,
              "tracking": {"nutrition": False, "measurements": False, "recovery": True}}
    assert first == expect
    save_json(browser, origin, PREFERENCES, {"revision": original["revision"], "tracking": {"nutrition": True}}, status=409)
    second = save_json(browser, origin, PREFERENCES, {
        "revision": first["revision"], "tracking": {"recovery": None, "health": False},
    })
    expect = {**first, "revision": first["revision"] + 1,
              "tracking": {"nutrition": False, "measurements": False, "health": False}}
    assert second == expect
    assert save_json(browser, origin, PREFERENCES, {"revision": second["revision"], "tracking": {}}) == second
    return second


def main():
    if not __debug__:
        raise SystemExit("Run this release check with Python assertions enabled.")
    parser = argparse.ArgumentParser(description=__doc__,
                                     epilog="Use trusted releases with owner preferences and Quick Workout support.")
    parser.add_argument("older", nargs="?", help="Git ref for the installation being upgraded")
    parser.add_argument("newer", nargs="?", help="Descendant Git ref with tracking preferences")
    parser.add_argument("--platform", choices=("linux/arm64", "linux/amd64"), help="Build and run on this Docker platform")
    parser.add_argument("--older-source", type=Path, help="Extracted source directory for the older image package")
    parser.add_argument("--older-image-override", type=Path, help="Compose override next to the older image archive")
    parser.add_argument("--newer-image-override", type=Path, help="Compose override next to the newer image archive")
    parser.add_argument("--expect-tracking-migration", action="store_true",
                        help="Also prove that the older revision rejects tracking preferences")
    parser.add_argument("--with-health", action="store_true",
                        help="Also retain measured health data and its device through the upgrade and restore")
    args = parser.parse_args()
    package_inputs = (args.older_source, args.older_image_override, args.newer_image_override)
    prebuilt = any(package_inputs)
    if prebuilt:
        if not (all(package_inputs) and args.platform) or args.older or args.newer:
            parser.error("For a prebuilt upgrade, pass both overrides, the older source and the platform without Git refs.")
        if not (args.older_source / "compose.yaml").is_file() or not all(path.is_file() for path in package_inputs[1:]):
            parser.error("Use an extracted older release directory and two generated Compose override files.")
        old_source = args.older_source.resolve()
        old_override, new_override = (path.resolve() for path in package_inputs[1:])
        if old_override == new_override:
            parser.error("Use different packages for the older and newer releases.")
        old_ref = new_ref = old_image = new_image = None
    elif not args.older or not args.newer:
        parser.error("Pass both Git refs or the prebuilt package arguments.")
    else:
        try:
            old_ref, new_ref = resolve_refs(args.older, args.newer)
        except ValueError as error:
            parser.error(str(error))
        except subprocess.CalledProcessError:
            parser.error("Resolve both Git refs to local commits before running the check.")
        old_override = new_override = None
    nonce = secrets.token_hex(8)
    project = "fitness-upgrade-" + nonce

    with tempfile.TemporaryDirectory(prefix="fitness-compose-upgrade-") as temporary:
        control = Path(temporary)
        (control / "empty.env").touch(mode=0o600)
        if prebuilt:
            new_source = ROOT
        else:
            old_source, new_source = control / "older-source", control / "newer-source"
            checkout_archive(old_ref, old_source)
            checkout_archive(new_ref, new_source)
            old_image = f"fitness-log-upgrade:{nonce}-old-{old_ref[:12]}"
            new_image = f"fitness-log-upgrade:{nonce}-new-{new_ref[:12]}"
        upgrade_port = loopback_port()
        restore_port = loopback_port()
        while restore_port == upgrade_port:
            restore_port = loopback_port()
        older = Installation(old_source, control, project, upgrade_port, old_ref, old_image, args.platform,
                             image_override=old_override)
        newer = Installation(new_source, control, project, upgrade_port, new_ref, new_image, args.platform,
                             image_override=new_override)
        restored = Installation(new_source, control, "fitness-restore-" + nonce, restore_port, new_ref, new_image,
                                args.platform, image_override=new_override)
        mode = "source"
        if prebuilt:
            old_ref, new_ref = older.commit, newer.commit
            if old_ref == new_ref or older.loaded_image["Id"] == newer.loaded_image["Id"]:
                parser.error("Use prebuilt packages with distinct public revisions and loaded image IDs.")
            mode = "prebuilt public"
        print(f"Compose fixture upgrade ({mode}) {old_ref[:12]} -> {new_ref[:12]}", flush=True)
        older.ensure_absent()
        restored.ensure_absent()

        passed = False
        try:
            old_id, architecture = older.prepare_image()
            older.run("run", "--rm", "--no-deps", "-T", "app", "python", "-c", VERIFY_MODES)
            password = secrets.token_urlsafe(24)
            older.seed_password(password)
            old_container = older.start(old_id)
            old_browser, expected = seed_old(older, password, expect_tracking_migration=args.expect_tracking_migration)
            print(f"Older image on {architecture} seeded the journal, routine and preferences.", flush=True)
            if args.with_health:
                older.run("exec", "-T", "app", "python", "-c", SEED_HEALTH_HISTORY)
                history = get_json(old_browser, older.origin, HEALTH_HISTORY)
                measurements = history["days"][DATE]
                assert measurements["steps"]["value"] == 5005 and measurements["sleepMinutes"]["value"] == 430
                assert measurements["weightKg"]["value"] == 68.15
                expected[HEALTH_HISTORY] = history
                print("Older image seeded an existing health device and an acknowledged batch.", flush=True)

            new_id, current_architecture = newer.prepare_image()
            assert old_id != new_id and architecture == current_architecture
            assert newer.volume == older.volume and newer.origin == older.origin
            assert newer.start(new_id, replace=True) != old_container
            verify_documents(old_browser, newer.origin, expected)
            new_browser = owner_login(newer.origin, password)
            verify_documents(new_browser, newer.origin, expected)
            if args.with_health:
                devices = get_json(new_browser, newer.origin, HEALTH_DEVICES)
                assert devices["enabled"] is False and len(devices["devices"]) == 1
                device, = devices["devices"]
                measured = expected[HEALTH_HISTORY]["days"][DATE]["steps"]
                assert device["deviceId"] == measured["deviceId"] and device["provider"] == measured["provider"]
                assert device["lastSync"] == measured["updatedAt"] and device["revokedAt"] is None
                assert fixture_rows(newer.run, HEALTH_CREDENTIAL_STATE) == [[device["deviceId"], None, 1]]
                health_receipts = fixture_rows(newer.run, HEALTH_RECEIPTS)
                receipt, = health_receipts
                assert receipt[0] == device["deviceId"] and receipt[3] == 1 and receipt[5] == device["lastSync"]
                expected[HEALTH_DEVICES] = devices
            expected[PREFERENCES] = tracking_after_upgrade(new_browser, newer.origin, expected[PREFERENCES])
            verify_documents(new_browser, newer.origin, expected)
            print("New image preserved existing credentials and data and applied sparse tracking writes.", flush=True)

            snapshot = control / "snapshot.sqlite3"
            newer.run("exec", "-T", "app", "python", "manage.py", "backup", "/data/upgrade-fixture.sqlite3")
            newer.run("cp", "app:/data/upgrade-fixture.sqlite3", str(snapshot))
            snapshot.chmod(0o600)
            new_password = secrets.token_urlsafe(24)
            restored.seed_password(new_password)
            restored.run("run", "--rm", "--no-deps", "-T", "app", "python", "manage.py", "restore",
                         input=snapshot.read_bytes())
            restored.start(new_id)
            denied = urlencode({"password": password}).encode()
            request(loopback_opener(), restored.origin, "/login", body=denied, status=401,
                    headers={"Origin": restored.origin, "Content-Type": "application/x-www-form-urlencoded"})
            recovered_browser = owner_login(restored.origin, new_password)
            if args.with_health:
                recovered_devices = get_json(recovered_browser, restored.origin, HEALTH_DEVICES)
                recovered_device, = recovered_devices["devices"]
                assert recovered_device["revokedAt"] and {**recovered_device, "revokedAt": None} == device
                assert fixture_rows(restored.run, HEALTH_CREDENTIAL_STATE) == [
                    [device["deviceId"], recovered_device["revokedAt"], 0],
                ]
                assert fixture_rows(restored.run, HEALTH_RECEIPTS) == health_receipts
                expected[HEALTH_DEVICES] = {**devices, "devices": [recovered_device]}
                print("Upgrade kept the health key active. Restore kept the measurements and receipt and required a new key.",
                      flush=True)
            verify_documents(recovered_browser, restored.origin, expected)
            passed = True
        except Exception:
            newer.run("logs", "--tail", "40", check=False)
            restored.run("logs", "--tail", "40", check=False)
            raise
        finally:
            cleanup = [restored.down(), newer.down()]
            if not prebuilt:
                cleanup.append(docker("image", "rm", old_image, new_image))
            if passed and any(result.returncode for result in cleanup):
                raise RuntimeError("The upgrade passed but a disposable Docker resource could not be removed.")
    print(f"Compose upgrade and independent restore passed on linux/{architecture} ({old_ref[:12]} -> {new_ref[:12]}).")


if __name__ == "__main__":
    main()
