#!/usr/bin/env python3
"""Verify a sealed app and MCP upgrade on an architecture-matched Linux Docker Engine."""

import argparse
from dataclasses import dataclass
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlencode

from audit_release import source_inventory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import compose_mcp as mcp
import compose_upgrade as upgrade
from compose_package import REVISION_LABEL, image_archive_ids


ARCHITECTURES = {"aarch64": "arm64", "arm64": "arm64", "x86_64": "amd64", "amd64": "amd64"}
SOURCE_ARCHIVE = "fitness-log-source.tar.gz"
SOURCE_FILES = {SOURCE_ARCHIVE, "fitness-log-public.bundle"}
SERVICES = {"app": "fitness-log", "mcp": "fitness-log-mcp"}
CHECK_BEARER = """
import os, sys
from health_store import HealthAuthError
from portable import PortableApp
try:
    PortableApp(os.environ).health.require_ingest_bearer(sys.stdin.read())
except HealthAuthError:
    print('retired')
else:
    print('active')
"""
ISSUE_BEARER = """
import os
from portable import PortableApp
print(PortableApp(os.environ).health.register_device('healthkit').token)
"""


def architecture_files(arch):
    return {
        f"{component}-image-{arch}.tar.gz": f"compose.{'' if name == 'app' else 'mcp.'}{arch}.yaml"
        for name, component in SERVICES.items()
    }


def checksum_files(arch):
    images = architecture_files(arch)
    return set(images) | set(images.values()) | {
        f"debian-packages.{arch}.json", f"mcp-packages.{arch}.json",
        f"fitness-log-sbom.{arch}.cdx.json", f"fitness-log-mcp-sbom.{arch}.cdx.json",
    }


def docker(*args, env=None, check=True, capture_output=True):
    return subprocess.run(["docker", *args], env=env, check=check, capture_output=capture_output, timeout=240)


def select_native_engine(environ):
    host_arch = ARCHITECTURES.get(platform.machine())
    if sys.platform != "linux" or not host_arch:
        raise ValueError("Run this verifier on supported Linux ARM64 or AMD64 hardware.")
    env = {key: value for key, value in environ.items() if not key.startswith(("COMPOSE_", "FITNESSLOG_"))}
    context = env.get("DOCKER_CONTEXT")
    endpoint = env.get("DOCKER_HOST")
    if context or not endpoint:
        context = context or docker("context", "show", env=env).stdout.decode().strip()
        selected, = json.loads(docker("context", "inspect", context, env=env).stdout)
        endpoint = selected["Endpoints"]["docker"]["Host"]
    if not endpoint.startswith("unix:///") or not Path(endpoint.removeprefix("unix://")).is_socket():
        raise ValueError("The Docker endpoint must be an existing local Unix socket.")
    for key in ("DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH", "DOCKER_DEFAULT_PLATFORM"):
        env.pop(key, None)
    env["DOCKER_HOST"] = endpoint
    info = json.loads(docker("info", "--format", "{{json .}}", env=env).stdout)
    if (info.get("OSType") != "linux" or ARCHITECTURES.get(info.get("Architecture")) != host_arch
            or info.get("KernelVersion") != platform.release()):
        raise ValueError("The Docker server must match this Linux host's architecture and kernel.")
    return f"linux/{host_arch}", env, info.get("ServerVersion", "unknown")


def digest(path):
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def read_checksums(package, arch, expected):
    sums = package / "SHA256SUMS"
    if sums.is_symlink() or not sums.is_file() or sums.stat().st_size > 8192:
        raise ValueError("A sealed package needs a regular SHA256SUMS file.")
    content = sums.read_bytes()
    identity = sha256(content).hexdigest()
    if expected and identity != expected:
        raise ValueError("The SHA256SUMS digest does not match the operator's release seal.")
    entries = {}
    allowed = SOURCE_FILES | checksum_files("arm64") | checksum_files("amd64")
    for line in content.decode("ascii").splitlines():
        match = re.fullmatch(r"([a-f0-9]{64})  ([a-z0-9.-]+)", line)
        if not match or match[2] not in allowed or match[2] in entries:
            raise ValueError("Unexpected or duplicate entry in SHA256SUMS.")
        entries[match[2]] = match[1]
    if not (SOURCE_FILES | checksum_files(arch)) <= entries.keys():
        raise ValueError(f"The seal must include the complete {arch} app and MCP release.")
    return entries, identity


@dataclass(frozen=True)
class Image:
    archive: Path
    tag: str
    platform: str
    revision: str
    ids: frozenset[str]

    def assert_matches(self, inspected):
        labels = inspected.get("Config", {}).get("Labels") or {}
        if (inspected.get("Id") not in self.ids or labels.get(REVISION_LABEL) != self.revision
                or f'{inspected.get("Os")}/{inspected.get("Architecture")}' != self.platform):
            raise ValueError(f"Loaded image {self.tag} does not match the sealed archive.")
        return inspected["Id"]


@dataclass(frozen=True)
class Package:
    directory: Path
    revision: str
    seal: str
    images: tuple[Image, ...]


def stage_package(package, directory, image_platform, expected=None, *, host_architecture_only=False):
    arch = image_platform.split("/")[1]
    entries, seal = read_checksums(package, arch, expected)
    selected = SOURCE_FILES | checksum_files(arch) if host_architecture_only else entries.keys()
    images = architecture_files(arch)
    staged = {SOURCE_ARCHIVE} | set(images) | set(images.values())
    directory.mkdir()
    for name, checksum in entries.items():
        if name not in selected:
            continue
        path = package / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected a regular release file: {name}.")
        if name in staged:
            shutil.copyfile(path, directory / name)
            path = directory / name
        if digest(path) != checksum:
            raise ValueError(f"Release checksum mismatch: {name}.")
    source = directory / "source"
    source.mkdir()
    with tarfile.open(directory / SOURCE_ARCHIVE) as archive:
        revision = archive.pax_headers.get("comment", "")
        if not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", revision):
            raise ValueError("The source archive must identify one public release revision.")
        if not {"compose.yaml", "compose.mcp.yaml"} <= source_inventory(archive):
            raise ValueError("The sealed source must include both Compose files.")
        for name in ("compose.yaml", "compose.mcp.yaml"):
            with archive.extractfile(name) as config:
                (source / name).write_bytes(config.read())
    checked = []
    for (service, component), (name, override) in zip(SERVICES.items(), images.items()):
        tag = f"{component}-local:{revision[:12]}-{arch}"
        required = (f"services:\n  {service}:\n    build: !reset null\n    image: {tag}\n"
                    f"    platform: {image_platform}\n    pull_policy: never\n")
        if (directory / override).read_bytes() != required.encode("ascii"):
            raise ValueError(f"Invalid generated Compose override: {override}.")
        archive = directory / name
        ids = image_archive_ids(archive, tag, image_platform, revision)
        checked.append(Image(archive, tag, image_platform, revision, frozenset(ids)))
    return Package(directory, revision, seal, tuple(checked))


def ensure_loaded(images, env):
    missing = []
    for image in images:
        status = docker("image", "inspect", image.tag, env=env, check=False)
        if status.returncode:
            if b"No such image" not in status.stderr:
                status.check_returncode()
            missing.append(image)
        else:
            inspected, = json.loads(status.stdout)
            image.assert_matches(inspected)
    for image in missing:
        docker("image", "load", "--input", str(image.archive), env=env)
    loaded = {}
    for image in images:
        inspected, = json.loads(docker("image", "inspect", image.tag, env=env).stdout)
        loaded[image.tag] = image.assert_matches(inspected)
    return loaded


class PairedInstallation:
    def __init__(self, package, control, project, app_port, bridge_port, image_platform, loaded):
        release = package.directory
        arch = image_platform.split("/")[1]
        self.app = upgrade.Installation(release / "source", control, project, app_port, None, None,
                                        image_platform, image_override=release / f"compose.{arch}.yaml")
        self.app.options.extend(("-f", str(release / "source/compose.mcp.yaml"),
                                 "-f", str(release / f"compose.mcp.{arch}.yaml")))
        self.app.env["FITNESSLOG_MCP_HTTP_PORT"] = str(bridge_port)
        self.bridge_port = bridge_port
        self.bridge_host = f"127.0.0.1:{bridge_port}"
        config = self.app.read_config()
        services = config["services"]
        assert set(services) == {"app", "mcp"} and set(config["volumes"]) == {"data"}
        for service, image in zip(SERVICES, package.images):
            expected = services[service]
            assert expected["image"] == image.tag and expected["platform"] == image_platform, service
            assert not expected.get("build") and expected["pull_policy"] == "never" and expected["read_only"], service
            assert not any(expected.get(key) for key in ("privileged", "pid", "ipc", "devices", "configs", "secrets",
                                                         "volumes_from", "cap_add")), service
        assert services["mcp"]["network_mode"] == "service:app" and not services["mcp"].get("volumes")
        assert not services["app"].get("network_mode")
        mount, = services["app"]["volumes"]
        assert (mount["type"], mount["source"], mount["target"]) == ("volume", "data", "/data")
        volume = config["volumes"]["data"]
        assert volume["name"] == self.app.volume and not volume.get("external") and not volume.get("driver_opts")
        assert set(map(tuple, mcp.app_ports(config))) == {
            ("127.0.0.1", str(app_port), 8080), ("127.0.0.1", str(bridge_port), 8781),
        }
        assert not any(network.get("external") for network in config.get("networks", {}).values())
        self.ids = {service: loaded[image.tag] for service, image in zip(SERVICES, package.images)}

    def compose(self, *args, capture=False, **kwargs):
        return self.app.run(*args, capture_output=capture, **kwargs).stdout

    def start(self, *, replace=False):
        self.app.start(self.ids["app"], replace=replace)
        mcp.wait_ready(self.bridge_port, self.bridge_host)
        identifiers = [self.compose("ps", "-q", role, capture=True, text=True).strip() for role in SERVICES]
        containers = json.loads(upgrade.docker("inspect", *identifiers, capture_output=True, check=True).stdout)
        assert len(containers) == len(SERVICES)
        observed = {}
        for service, container in zip(SERVICES, containers):
            assert container["Image"] == self.ids[service]
            if service == "mcp":
                assert not container["Mounts"]
            observed[service] = (container["Id"], container["State"]["StartedAt"])
        return observed

    def health_python(self, code, secret=None):
        return self.compose("exec", "-T", "app", "python", "-c", code, capture=True, text=True, input=secret).strip()

    def read_sets(self, token):
        return mcp.mcp(self.bridge_port, self.bridge_host, token, tool="get_workout_day",
                       arguments={"date": upgrade.DATE})["result"]["structuredContent"]["slots"]


def fixture_ports():
    ports = set()
    while len(ports) < 4:
        ports.add(upgrade.loopback_port())
    return tuple(ports)


def verify_lifecycle(old, new, workspace, image_platform, loaded):
    app_port, bridge_port, restore_port, restore_bridge = fixture_ports()
    nonce = secrets.token_hex(8)
    (workspace / "empty.env").touch(mode=0o600)
    project = f"fitness-paired-upgrade-{nonce}"
    older = PairedInstallation(old, workspace, project, app_port, bridge_port, image_platform, loaded)
    newer = PairedInstallation(new, workspace, project, app_port, bridge_port, image_platform, loaded)
    restored = PairedInstallation(new, workspace, f"fitness-paired-restore-{nonce}", restore_port, restore_bridge,
                                  image_platform, loaded)
    older.app.ensure_absent()
    restored.app.ensure_absent()
    assert older.app.volume == newer.app.volume != restored.app.volume
    password, recovery = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    try:
        older.app.seed_password(password)
        before = older.start()
        owner, saved = upgrade.seed_old(older.app, password, expect_tracking_migration=False)
        health_key = older.health_python(upgrade.SEED_HEALTH_HISTORY + "\nprint(device.token)")
        saved[upgrade.HEALTH_HISTORY] = upgrade.get_json(owner, older.app.origin, upgrade.HEALTH_HISTORY)
        readings = saved[upgrade.HEALTH_HISTORY]["days"][upgrade.DATE]
        assert [readings[key]["value"] for key in ("steps", "sleepMinutes", "weightKg")] == [5005, 430, 68.15]
        original_device, = upgrade.get_json(owner, older.app.origin, upgrade.HEALTH_DEVICES)["devices"]
        receipts = upgrade.fixture_rows(older.app.run, upgrade.HEALTH_RECEIPTS)
        receipt, = receipts
        assert receipt[0] == original_device["deviceId"] and receipt[3] == 1 and receipt[5] == original_device["lastSync"]
        _, reader = mcp.credential(older.compose, "upgrade-reader", "workouts:read")
        recorded = older.read_sets(reader)
        assert {item["exerciseId"]: item["setCount"] for item in recorded["wednesday"]} == {
            "hip-hinge": 1, "floor-push-up": 1,
        }

        changed = newer.start(replace=True)
        assert all(before[name][0] != changed[name][0] for name in SERVICES)
        newer.compose("stop", "mcp", "app")
        assert not newer.compose("ps", "-q", "--status", "running", capture=True, text=True).strip()
        restarted = newer.start()
        assert all(changed[name][0] == restarted[name][0] and changed[name][1] != restarted[name][1] for name in SERVICES)
        upgrade.verify_documents(owner, newer.app.origin, saved)
        assert newer.read_sets(reader) == recorded
        assert newer.health_python(CHECK_BEARER, health_key) == "active"
        assert upgrade.fixture_rows(newer.app.run, upgrade.HEALTH_RECEIPTS) == receipts
        device, = upgrade.get_json(owner, newer.app.origin, upgrade.HEALTH_DEVICES)["devices"]
        assert {key: device[key] for key in original_device} == original_device
        print("Paired same-volume upgrade and restart preserved the owner, workout, MCP reader, and Health receipt.", flush=True)

        snapshot = workspace / "snapshot.sqlite3"
        container_snapshot = "/data/paired-upgrade.sqlite3"
        newer.compose("exec", "-T", "app", "python", "manage.py", "backup", container_snapshot)
        newer.compose("exec", "-T", "app", "python", "manage.py", "verify-backup", container_snapshot)
        newer.compose("cp", f"app:{container_snapshot}", str(snapshot))
        snapshot.chmod(0o600)
        restored.app.seed_password(recovery)
        restored.compose("run", "--rm", "--no-deps", "-T", "app", "python", "manage.py", "restore",
                         input=snapshot.read_bytes())
        restored.start()
        upgrade.request(upgrade.loopback_opener(), restored.app.origin, "/login", status=401,
                        body=urlencode({"password": password}).encode(),
                        headers={"Origin": restored.app.origin, "Content-Type": "application/x-www-form-urlencoded"})
        new_owner = upgrade.owner_login(restored.app.origin, recovery)
        upgrade.verify_documents(new_owner, restored.app.origin, saved)
        mcp.mcp(restored.bridge_port, restored.bridge_host, reader, status=401)
        _, restored_reader = mcp.credential(restored.compose, "restored-reader", "workouts:read")
        assert restored.read_sets(restored_reader) == recorded and newer.read_sets(reader) == recorded
        recovered, = upgrade.get_json(new_owner, restored.app.origin, upgrade.HEALTH_DEVICES)["devices"]
        assert recovered["revokedAt"] and {**recovered, "revokedAt": None} == device
        assert upgrade.fixture_rows(restored.app.run, upgrade.HEALTH_RECEIPTS) == receipts
        assert restored.health_python(CHECK_BEARER, health_key) == "retired"
        fresh_key = restored.health_python(ISSUE_BEARER)
        assert fresh_key != health_key and restored.health_python(CHECK_BEARER, fresh_key) == "active"
        assert newer.health_python(CHECK_BEARER, health_key) == "active"
        print("Verified independent restore preserved the journal, routines, preferences, and Health receipt; fresh credentials work.",
              flush=True)
    finally:
        cleanup = (restored.app.down(), newer.app.down())
        if any(result.returncode for result in cleanup):
            raise RuntimeError("A disposable Compose project could not be removed.")


def run(args):
    image_platform, env, engine_version = select_native_engine(os.environ)
    print(f"Host and Docker server match {image_platform} on kernel {platform.release()}, Engine {engine_version}.", flush=True)
    with tempfile.TemporaryDirectory(prefix="fitness-linux-prebuilt-") as temporary:
        workspace = Path(temporary)
        old = stage_package(args.older, workspace / "old", image_platform, args.older_seal,
                            host_architecture_only=args.host_architecture_only)
        new = stage_package(args.newer, workspace / "new", image_platform, args.newer_seal,
                            host_architecture_only=args.host_architecture_only)
        if old.revision == new.revision or old.revision[:12] == new.revision[:12] or any(
                older.ids & newer.ids for older, newer in zip(old.images, new.images)):
            raise ValueError("Use two distinct public releases with distinct image identities.")
        print(f"Older public release {old.revision}; manifest SHA-256 {old.seal}.", flush=True)
        print(f"Newer public release {new.revision}; manifest SHA-256 {new.seal}.", flush=True)
        loaded = ensure_loaded((*old.images, *new.images), env)
        previous = dict(os.environ)
        try:
            os.environ.clear()
            os.environ.update(env)
            verify_lifecycle(old, new, workspace, image_platform, loaded)
        finally:
            os.environ.clear()
            os.environ.update(previous)


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog="Use trusted packages with app and MCP images. "
                                     "The newer release must support verify-backup. Loaded images remain available.")
    parser.add_argument("older", type=Path, help="older sealed package directory")
    parser.add_argument("newer", type=Path, help="newer sealed package directory")
    parser.add_argument("--older-seal", help="expected SHA-256 of the older SHA256SUMS file")
    parser.add_argument("--newer-seal", help="expected SHA-256 of the newer SHA256SUMS file")
    parser.add_argument("--host-architecture-only", action="store_true",
                        help="verify the source and bundle and only the local architecture's app and MCP artifacts "
                             "using the original SHA256SUMS files")
    args = parser.parse_args()
    if not __debug__:
        parser.error("The verification fixture requires assertions.")
    try:
        run(args)
    except (OSError, ValueError, KeyError, tarfile.TarError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Linux prebuilt verification failed: {error}\n")


if __name__ == "__main__":
    main()
