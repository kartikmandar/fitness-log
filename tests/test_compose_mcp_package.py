from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from compose_mcp import verify_prebuilt_pair
from compose_smoke import REVISION_LABEL


PLATFORM = "linux/amd64"
REVISION = "0123456789ab" + "0" * 28


class ComposeMcpPackageTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(prefix="Fitness Log release ")
        self.addCleanup(temporary.cleanup)
        self.package = Path(temporary.name)
        self.app = self.package / "compose.amd64.yaml"
        self.bridge = self.package / "compose.mcp.amd64.yaml"
        self.images = {}
        self.add_image("app", "fitness-log-local", self.app, "fitness-log-image-amd64.tar.gz")
        self.add_image("mcp", "fitness-log-mcp-local", self.bridge, "fitness-log-mcp-image-amd64.tar.gz")
        self.inspect = Mock(side_effect=lambda tag: subprocess.CompletedProcess(
            [], 0, stdout=json.dumps([self.images[tag]]).encode(),
        ))

    def add_image(self, service, repository, override, archive, revision=REVISION):
        tag = f"{repository}:{revision[:12]}-amd64"
        override.write_text(f"services:\n  {service}:\n    build: !reset null\n    image: {tag}\n"
                            f"    platform: {PLATFORM}\n    pull_policy: never\n", encoding="ascii")
        config = json.dumps({"os": "linux", "architecture": "amd64", "fixture": service,
                             "config": {"Labels": {REVISION_LABEL: revision}}}).encode()
        recipe = json.dumps([{"RepoTags": [tag], "Config": "config.json"}]).encode()
        with tarfile.open(self.package / archive, "w:gz") as output:
            for name, data in (("manifest.json", recipe), ("config.json", config)):
                member = tarfile.TarInfo(name)
                member.size = len(data)
                output.addfile(member, BytesIO(data))
        self.images[tag] = {"Os": "linux", "Architecture": "amd64", "Id": "sha256:" + sha256(config).hexdigest(),
                            "Config": {"Labels": {REVISION_LABEL: revision}}}
        return self.images[tag]

    def test_exact_package_app_and_bridge_pass(self):
        verify_prebuilt_pair(self.app, self.bridge, PLATFORM, self.inspect)
        self.assertEqual([call.args[0] for call in self.inspect.call_args_list], list(self.images))

    def test_wrong_platform_and_mixed_package_paths_fail_before_inspecting_images(self):
        for bridge, platform in ((self.bridge, "linux/arm64"), (self.package / "other" / self.bridge.name, PLATFORM)):
            with self.subTest(bridge=bridge, platform=platform):
                with self.assertRaisesRegex(ValueError, "both generated overrides from one package"):
                    verify_prebuilt_pair(self.app, bridge, platform, self.inspect)
        self.inspect.assert_not_called()

    def test_modified_override_and_mixed_tags_fail_before_inspecting_images(self):
        with self.bridge.open("a", encoding="ascii") as output:
            output.write("    privileged: true\n")
        with self.assertRaisesRegex(ValueError, "Invalid generated mcp Compose override"):
            verify_prebuilt_pair(self.app, self.bridge, PLATFORM, self.inspect)
        self.add_image("mcp", "fitness-log-mcp-local", self.bridge, "fitness-log-mcp-image-amd64.tar.gz", "f" * 40)
        with self.assertRaisesRegex(ValueError, "same release revision"):
            verify_prebuilt_pair(self.app, self.bridge, PLATFORM, self.inspect)
        self.inspect.assert_not_called()

    def test_matching_short_tags_still_require_the_same_full_revision(self):
        self.add_image("mcp", "fitness-log-mcp-local", self.bridge, "fitness-log-mcp-image-amd64.tar.gz",
                       REVISION[:12] + "f" * 28)
        with self.assertRaisesRegex(ValueError, "one full public release revision"):
            verify_prebuilt_pair(self.app, self.bridge, PLATFORM, self.inspect)

    def test_both_loaded_images_must_match_archive_contents(self):
        for image in self.images.values():
            previous = image["Id"]
            image["Id"] = "sha256:" + "f" * 64
            with self.subTest(previous=previous):
                with self.assertRaisesRegex(ValueError, "does not match its adjacent package archive"):
                    verify_prebuilt_pair(self.app, self.bridge, PLATFORM, self.inspect)
            image["Id"] = previous

    def test_required_platform_needs_both_overrides_at_command_line(self):
        runner = Path(__file__).with_name("compose_mcp.py")
        for arguments in ((), ("--app-override", str(self.app)), ("--mcp-override", str(self.bridge))):
            with self.subTest(arguments=arguments):
                result = subprocess.run([sys.executable, str(runner), "--require-image-platform", PLATFORM, *arguments],
                                        capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 2)
                self.assertIn(b"needs both image overrides", result.stderr)
