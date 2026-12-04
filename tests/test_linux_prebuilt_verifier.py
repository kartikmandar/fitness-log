from contextlib import contextmanager, redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import socket
import subprocess
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import verify_linux_prebuilt as verify


REVISION = "0123456789ab" + "0" * 28
PLATFORM = "linux/amd64"


def result(stdout=b"", *, stderr=b"", code=0):
    return subprocess.CompletedProcess(["docker"], code, stdout, stderr)


def archive(path, files, *, revision=None):
    headers = {"comment": revision} if revision else None
    with tarfile.open(path, "w:gz", format=tarfile.PAX_FORMAT, pax_headers=headers) as output:
        for name, content in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(content)
            output.addfile(member, BytesIO(content))


class NativeEngineTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.socket = Path(scratch.name) / "docker.sock"
        listener = socket.socket(socket.AF_UNIX)
        self.addCleanup(listener.close)
        listener.bind(str(self.socket))
        self.endpoint = f"unix://{self.socket}"
        self.info = {"OSType": "linux", "Architecture": "x86_64", "KernelVersion": "host-kernel", "ServerVersion": "29"}

    @contextmanager
    def host(self, *, system="linux", machine="x86_64"):
        with patch.object(verify.sys, "platform", system), patch.object(verify.platform, "machine", return_value=machine), \
                patch.object(verify.platform, "release", return_value="host-kernel"), patch.object(verify, "docker") as cli:
            cli.return_value = result(json.dumps(self.info).encode())
            yield cli

    def test_non_linux_or_unknown_host_fails_before_docker(self):
        for platform, machine in (("darwin", "aarch64"), ("win32", "amd64"), ("linux", "riscv64")):
            with self.subTest(platform=platform, machine=machine), self.host(system=platform, machine=machine) as cli:
                with self.assertRaisesRegex(ValueError, "supported Linux"):
                    verify.select_native_engine({})
                cli.assert_not_called()

    def test_local_socket_is_pinned_and_environment_scrubbed(self):
        with self.host() as cli:
            environment = {"DOCKER_HOST": self.endpoint, "DOCKER_DEFAULT_PLATFORM": "linux/arm64",
                           "COMPOSE_FILE": "old.yml", "FITNESSLOG_PORT": "5555", "PATH": "/bin"}
            platform, child, version = verify.select_native_engine(environment)
            self.assertEqual((platform, child, version), (PLATFORM, {"DOCKER_HOST": self.endpoint, "PATH": "/bin"}, "29"))
            cli.assert_called_once_with("info", "--format", "{{json .}}", env=child)

    def test_remote_non_socket_endpoint_is_rejected_before_daemon_call(self):
        for endpoint in ("ssh://linux.example", "tcp://127.0.0.1:2376", "npipe:////./pipe/docker", "unix:///missing"):
            with self.subTest(endpoint=endpoint), self.host() as cli:
                with self.assertRaisesRegex(ValueError, "existing local Unix socket"):
                    verify.select_native_engine({"DOCKER_HOST": endpoint})
                cli.assert_not_called()

    def test_context_override_is_used_instead_of_the_local_environment_socket(self):
        with self.host() as cli:
            cli.return_value = result(b'[{"Endpoints":{"docker":{"Host":"ssh://linux.example"}}}]')
            with self.assertRaisesRegex(ValueError, "existing local Unix socket"):
                verify.select_native_engine({"DOCKER_HOST": self.endpoint, "DOCKER_CONTEXT": "remote"})
            self.assertEqual(cli.call_args.args, ("context", "inspect", "remote"))
            self.assertEqual(cli.call_count, 1)

    def test_wrong_server_kernel_architecture_or_os_fails_closed(self):
        for key, invalid in (("OSType", "windows"), ("Architecture", "aarch64"), ("KernelVersion", "remote-kernel")):
            with self.subTest(key=key), self.host() as cli:
                cli.return_value = result(json.dumps({**self.info, key: invalid}).encode())
                with self.assertRaisesRegex(ValueError, "architecture and kernel"):
                    verify.select_native_engine({"DOCKER_HOST": self.endpoint})


class SealedPackageTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.package = self.root / "package"
        self.package.mkdir()
        archive(self.package / verify.SOURCE_ARCHIVE, {"compose.yaml": b"app\n", "compose.mcp.yaml": b"bridge\n"},
                revision=REVISION)
        (self.package / "fitness-log-public.bundle").write_bytes(b"public fixture bundle")
        for service, component in verify.SERVICES.items():
            tag = f"{component}-local:{REVISION[:12]}-amd64"
            override = "compose.amd64.yaml" if service == "app" else "compose.mcp.amd64.yaml"
            (self.package / override).write_text(f"services:\n  {service}:\n    build: !reset null\n"
                                                 f"    image: {tag}\n    platform: {PLATFORM}\n    pull_policy: never\n")
            config = json.dumps({"os": "linux", "architecture": "amd64", "kind": service,
                                 "config": {"Labels": {verify.REVISION_LABEL: REVISION}}}).encode()
            archive(self.package / f"{component}-image-amd64.tar.gz", {
                "manifest.json": json.dumps([{"RepoTags": [tag], "Config": "config.json"}]).encode(),
                "config.json": config,
            })
        for name in verify.checksum_files("amd64"):
            path = self.package / name
            if not path.exists():
                path.write_bytes(b"{}\n")
        self.write_seal()

    def write_seal(self):
        files = sorted(path for path in self.package.iterdir() if path.name != "SHA256SUMS")
        (self.package / "SHA256SUMS").write_text("".join(f"{verify.digest(path)}  {path.name}\n" for path in files))

    def remove_unselected_artifacts(self):
        unselected = [self.package / name for name in sorted(verify.checksum_files("arm64"))]
        for path in unselected:
            path.write_bytes(b"other architecture fixture artifact")
        self.write_seal()
        for path in unselected:
            path.unlink()
        return verify.digest(self.package / "SHA256SUMS")

    def test_stage_binds_both_overrides_and_image_ids_to_public_release(self):
        seal = verify.digest(self.package / "SHA256SUMS")
        staged = verify.stage_package(self.package, self.root / "stage", PLATFORM, seal)
        self.assertEqual((staged.revision, staged.seal), (REVISION, seal))
        self.assertEqual((staged.directory / "source/compose.mcp.yaml").read_bytes(), b"bridge\n")
        self.assertEqual(len(staged.images), 2)
        self.assertFalse(staged.images[0].ids & staged.images[1].ids)

    def test_manifest_digest_failure_is_distinct_from_payload_checksum_failure(self):
        with self.assertRaisesRegex(ValueError, "operator's release seal"):
            verify.stage_package(self.package, self.root / "stage", PLATFORM, "a" * 64)
        (self.package / "debian-packages.amd64.json").write_bytes(b"edited")
        with self.assertRaisesRegex(ValueError, "checksum mismatch: debian-packages"):
            verify.stage_package(self.package, self.root / "stage", PLATFORM)

    def test_unsafe_manifest_names_are_rejected(self):
        with (self.package / "SHA256SUMS").open("a") as sums:
            sums.write(f"{'a'*64}  ../secret\n")
        with self.assertRaisesRegex(ValueError, "Unexpected or duplicate entry"):
            verify.read_checksums(self.package, "amd64", None)

    def test_mixed_override_is_rejected_even_when_its_checksum_is_valid(self):
        bad = self.package / "compose.mcp.amd64.yaml"
        bad.write_text(bad.read_text().replace(REVISION[:12], "a" * 12))
        self.write_seal()
        with self.assertRaisesRegex(ValueError, "Invalid generated Compose override"):
            verify.stage_package(self.package, self.root / "stage", PLATFORM)

    def test_selected_capsule_uses_original_full_seal(self):
        seal = self.remove_unselected_artifacts()
        staged = verify.stage_package(self.package, self.root / "selected", PLATFORM, seal,
                                      host_architecture_only=True)
        self.assertEqual(staged.seal, seal)
        self.assertEqual(verify.digest(self.package / "SHA256SUMS"), seal)
        self.assertEqual({image.platform for image in staged.images}, {PLATFORM})
        with self.assertRaisesRegex(ValueError, "regular release file: .*arm64"):
            verify.stage_package(self.package, self.root / "full", PLATFORM, seal)

    def test_selected_capsule_requires_neutral_and_selected_artifacts(self):
        seal = self.remove_unselected_artifacts()
        for index, name in enumerate(("fitness-log-public.bundle", "fitness-log-mcp-sbom.amd64.cdx.json")):
            with self.subTest(name=name):
                path = self.package / name
                contents = path.read_bytes()
                path.unlink()
                with self.assertRaisesRegex(ValueError, f"regular release file: {name}"):
                    verify.stage_package(self.package, self.root / f"absent-{index}", PLATFORM, seal,
                                         host_architecture_only=True)
                path.write_bytes(contents)
        (self.package / "debian-packages.amd64.json").write_bytes(b"edited")
        with self.assertRaisesRegex(ValueError, "checksum mismatch: debian-packages"):
            verify.stage_package(self.package, self.root / "tampered", PLATFORM, seal, host_architecture_only=True)

    def test_selected_capsule_still_validates_entire_manifest(self):
        seal = self.remove_unselected_artifacts()
        with self.assertRaisesRegex(ValueError, "operator's release seal"):
            verify.stage_package(self.package, self.root / "wrong-seal", PLATFORM, "a" * 64,
                                 host_architecture_only=True)
        manifest = self.package / "SHA256SUMS"
        starting_entries = manifest.read_text().splitlines()
        unselected_entry = next(line for line in starting_entries if "arm64" in line)
        with manifest.open("a") as sums:
            sums.write(f"{unselected_entry}\n")
        with self.assertRaisesRegex(ValueError, "Unexpected or duplicate entry"):
            verify.stage_package(self.package, self.root / "duplicate", PLATFORM, verify.digest(manifest),
                                 host_architecture_only=True)
        incomplete = [line for line in starting_entries if not line.endswith("  mcp-packages.amd64.json")]
        manifest.write_text("\n".join(incomplete) + "\n")
        with self.assertRaisesRegex(ValueError, "complete amd64 app and MCP release"):
            verify.stage_package(self.package, self.root / "partial", PLATFORM, verify.digest(manifest),
                                 host_architecture_only=True)


class LoadedImageTests(unittest.TestCase):
    def setUp(self):
        self.images = [verify.Image(Path(f"{service}.tar.gz"), service, PLATFORM, REVISION, frozenset({service + "-id"}))
                       for service in ("app", "mcp")]

    def inspection(self, name, image_id=None):
        return result(json.dumps([{"Os": "linux", "Architecture": "amd64", "Id": image_id or name + "-id",
                                  "Config": {"Labels": {verify.REVISION_LABEL: REVISION}}}]).encode())

    def test_matching_local_images_are_used_without_loading(self):
        with patch.object(verify, "docker", side_effect=lambda *args, **kwargs: self.inspection(args[-1])) as cli:
            self.assertEqual(set(verify.ensure_loaded(self.images, {})), {"app", "mcp"})
            self.assertTrue(all(call.args[:2] == ("image", "inspect") for call in cli.call_args_list))

    def test_conflicting_image_fails_before_loading_any_missing_tag(self):
        with patch.object(verify, "docker", side_effect=[result(stderr=b"No such image", code=1),
                                                       self.inspection("mcp", "wrong")]) as cli:
            with self.assertRaisesRegex(ValueError, "does not match the sealed archive"):
                verify.ensure_loaded(self.images, {})
            self.assertTrue(all(call.args[:2] == ("image", "inspect") for call in cli.call_args_list))

    def test_only_absent_tags_load_and_are_checked_afterward(self):
        with patch.object(verify, "docker", side_effect=[result(stderr=b"No such image", code=1), self.inspection("mcp"),
                                                       result(), self.inspection("app"), self.inspection("mcp")]) as cli:
            self.assertEqual(verify.ensure_loaded(self.images, {}), {"app": "app-id", "mcp": "mcp-id"})
        self.assertEqual(cli.call_args_list[2].args, ("image", "load", "--input", "app.tar.gz"))


class OrchestrationTests(unittest.TestCase):
    def test_repeated_public_revision_stops_before_loading_or_running(self):
        args = SimpleNamespace(older=Path("old"), newer=Path("new"), older_seal=None, newer_seal=None,
                               host_architecture_only=True)
        package = verify.Package(Path("sealed"), REVISION, "seal", ())
        with patch.object(verify, "select_native_engine", return_value=(PLATFORM, {}, "29")), \
                patch.object(verify, "stage_package", return_value=package) as stage, \
                patch.object(verify, "ensure_loaded") as load, \
                patch.object(verify, "verify_lifecycle") as lifecycle, redirect_stdout(StringIO()):
            with self.assertRaisesRegex(ValueError, "distinct public releases"):
                verify.run(args)
        self.assertEqual(stage.call_count, 2)
        self.assertTrue(all(call.kwargs == {"host_architecture_only": True} for call in stage.call_args_list))
        load.assert_not_called()
        lifecycle.assert_not_called()


if __name__ == "__main__":
    unittest.main()
