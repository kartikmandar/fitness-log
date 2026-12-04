from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
from subprocess import CompletedProcess
import tarfile
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import URLError

from compose_smoke import installation, loopback_opener, owner_login, wait_for_http_health
from compose_upgrade import image_archive_ids


def write_image_archive(path, members):
    with tarfile.open(path, "w:gz") as archive:
        for name, value in members.items():
            member = tarfile.TarInfo(name)
            member.size = len(value)
            archive.addfile(member, BytesIO(value))


class ComposeReadinessTests(unittest.TestCase):
    def test_loopback_fixture_ignores_proxy_and_keeps_login_redirect_and_cookie(self):
        requests = []

        class Fixture(BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append(self.path)
                if self.path != "/login":
                    self.send_error(502)
                    return
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(303)
                self.send_header("Location", "/")
                self.send_header("Set-Cookie", "synthetic=ok; Path=/")
                self.end_headers()

            def do_GET(self):
                requests.append(self.path)
                if self.path == "/healthz":
                    reply = b'{"status":"ok"}'
                elif self.path == "/" and self.headers.get("Cookie") == "synthetic=ok":
                    reply = b"Fitness Log"
                else:
                    self.send_error(502)
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(reply)

            def log_message(self, *_):
                pass

        # A proxied HTTP request would use an absolute URL and receive 502 here.
        with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
            worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
            worker.start()
            origin = f"http://127.0.0.1:{server.server_port}"
            try:
                with patch.dict("os.environ", {"http_proxy": origin, "no_proxy": ""}, clear=True), \
                     patch("urllib.request.proxy_bypass", return_value=False):
                    wait_for_http_health(loopback_opener(), origin)
                    owner_login(origin, "synthetic-password")
            finally:
                server.shutdown()
                worker.join(timeout=3)
        self.assertEqual(requests, ["/healthz", "/login", "/"])

    def test_prebuilt_upgrade_matches_the_classic_or_containerd_image_id_to_the_archive(self):
        revision = "0123456789ab" + "0" * 28
        tag = "fitness-log-local:0123456789ab-arm64"
        config = json.dumps({
            "os": "linux", "architecture": "arm64", "config": {"Labels": {"org.opencontainers.image.revision": revision}},
        }).encode()
        config_id = "sha256:" + sha256(config).hexdigest()
        descriptor = json.dumps({"config": {"digest": config_id}}).encode()
        manifest_id = "sha256:" + sha256(descriptor).hexdigest()
        manifest_path = "blobs/sha256/" + manifest_id.split(":")[1]
        index = json.dumps({"manifests": [{"digest": manifest_id}]}).encode()
        expected = {config_id, manifest_id, "sha256:" + sha256(index).hexdigest()}
        members = {"manifest.json": json.dumps([{"RepoTags": [tag], "Config": "image-config.json"}]).encode(),
                   "image-config.json": config, "index.json": index, manifest_path: descriptor}
        with TemporaryDirectory() as scratch:
            path = Path(scratch) / "fitness-log-image-arm64.tar.gz"
            for label, files, ids in (
                ("both", members, expected),
                ("classic", {key: value for key, value in members.items() if key != "index.json"}, {config_id}),
                ("corrupt OCI manifest", {**members, manifest_path: b"{}"}, None),
            ):
                with self.subTest(layout=label):
                    write_image_archive(path, files)
                    if ids is None:
                        with self.assertRaisesRegex(ValueError, "inconsistent image metadata"):
                            image_archive_ids(path, tag, "linux/arm64", revision)
                    else:
                        self.assertEqual(image_archive_ids(path, tag, "linux/arm64", revision), ids)
                        with self.assertRaisesRegex(ValueError, "platform and public revision"):
                            image_archive_ids(path, tag, "linux/arm64", "0" * 40)

    def test_prebuilt_smoke_does_not_remove_resources_from_a_rejected_override(self):
        base = {"services": {"app": {"build": {"context": "."}}}, "volumes": {"data": {"name": "fixture_data"}}}
        app = {"image": "fitness-log-local:0123456789ab-arm64", "platform": "linux/arm64", "pull_policy": "never"}
        for altered in ({"services": {"app": app}, "volumes": {"data": {"name": "other_project_data"}}},
                        {"services": {"app": app, "additional": {"image": "anything"}}, "volumes": base["volumes"]}):
            with self.subTest(altered=altered), patch("compose_smoke.subprocess.run", side_effect=[
                CompletedProcess([], 0, stdout=json.dumps(base).encode()),
                CompletedProcess([], 0, stdout=json.dumps(altered).encode()),
            ]) as docker:
                with self.assertRaisesRegex(ValueError, "may only select"):
                    with installation(image_override="synthetic-override.yaml"):
                        self.fail("Rejected configuration was used")
                self.assertEqual(docker.call_count, 2)
                for call in docker.call_args_list:
                    self.assertEqual(call.args[0][-3:], ["config", "--format", "json"])

    def test_prebuilt_smoke_checks_the_loaded_image_before_creating_resources(self):
        tag = "fitness-log-local:0123456789ab-arm64"
        base = {"services": {"app": {"build": {"context": "."}}}}
        merged = {"services": {"app": {"image": tag, "platform": "linux/arm64", "pull_policy": "never"}}}
        parsed = [CompletedProcess([], 0, stdout=json.dumps(config).encode()) for config in (base, merged)]
        matching = {"Os": "linux", "Architecture": "arm64", "Config": {"Labels": {
            "org.opencontainers.image.revision": "0123456789ab" + "0" * 28,
        }}}
        wrong_revision = {**matching, "Config": {"Labels": {"org.opencontainers.image.revision": "a" * 40}}}
        controls = (
            ("linux/amd64", None, "requires an image package for linux/amd64"),
            ("linux/arm64", CompletedProcess([], 1), "Load the matching release image"),
            ("linux/arm64", CompletedProcess([], 0, stdout=json.dumps([wrong_revision]).encode()), "public revision"),
            ("linux/arm64", CompletedProcess([], 0, stdout=json.dumps([{
                **matching, "Architecture": "amd64",
            }]).encode()), "platform and public revision"),
        )
        for required, inspect, message in controls:
            with self.subTest(message=message), patch("compose_smoke.subprocess.run", side_effect=[
                *parsed, *([inspect] if inspect else []),
            ]) as docker:
                with self.assertRaisesRegex(ValueError, message):
                    with installation(image_override="synthetic-override.yaml", required_image_platform=required):
                        self.fail("Rejected image was used")
                self.assertEqual(docker.call_count, 3 if inspect else 2)
                if inspect:
                    self.assertEqual(docker.call_args.args[0], ["docker", "image", "inspect", tag])

        with patch("compose_smoke.subprocess.run", side_effect=[
            *parsed, CompletedProcess([], 0, stdout=json.dumps([matching]).encode()), CompletedProcess([], 0),
        ]) as docker:
            with installation(image_override="synthetic-override.yaml"):
                self.assertEqual(docker.call_args.args[0], ["docker", "image", "inspect", tag])
            self.assertEqual(docker.call_args.args[0][-3:], ["down", "--volumes", "--remove-orphans"])

    def test_strict_prebuilt_smoke_matches_the_loaded_image_to_its_archive(self):
        revision = "0123456789ab" + "0" * 28
        tag = "fitness-log-local:0123456789ab-arm64"
        platform = "linux/arm64"
        base = {"services": {"app": {"build": {"context": "."}}}}
        merged = {"services": {"app": {"image": tag, "platform": platform, "pull_policy": "never"}}}
        labels = {"org.opencontainers.image.revision": revision}
        config = json.dumps({"os": "linux", "architecture": "arm64", "config": {"Labels": labels}}).encode()
        image_id = "sha256:" + sha256(config).hexdigest()
        parsed = [CompletedProcess([], 0, stdout=json.dumps(value).encode()) for value in (base, merged)]

        def loaded(actual_id):
            image = {"Id": actual_id, "Os": "linux", "Architecture": "arm64", "Config": {"Labels": labels}}
            return CompletedProcess([], 0, stdout=json.dumps([image]).encode())

        with TemporaryDirectory() as scratch:
            override = Path(scratch) / "compose.arm64.yaml"
            archive = override.with_name("fitness-log-image-arm64.tar.gz")
            with patch("compose_smoke.subprocess.run", side_effect=[*parsed, loaded(image_id)]) as docker:
                with self.assertRaisesRegex(ValueError, "next to the generated Compose override"):
                    with installation(image_override=override, required_image_platform=platform):
                        self.fail("An image without its archive was used")
                self.assertEqual(docker.call_count, 3)

            manifest = json.dumps([{"RepoTags": [tag], "Config": "config.json"}]).encode()
            write_image_archive(archive, {"manifest.json": manifest, "config.json": config})
            with patch("compose_smoke.subprocess.run", side_effect=[*parsed, loaded("sha256:" + "1" * 64)]) as docker:
                with self.assertRaisesRegex(ValueError, "does not match its adjacent package archive"):
                    with installation(image_override=override, required_image_platform=platform):
                        self.fail("A different image was used")
                self.assertEqual(docker.call_count, 3)

            with patch("compose_smoke.subprocess.run", side_effect=[
                *parsed, loaded(image_id), CompletedProcess([], 0),
            ]) as docker:
                with installation(image_override=override, required_image_platform=platform):
                    self.assertEqual(docker.call_args.args[0], ["docker", "image", "inspect", tag])
                self.assertEqual(docker.call_args.args[0][-3:], ["down", "--volumes", "--remove-orphans"])

    def test_published_port_can_start_after_the_container_health_check(self):
        client = object()
        origin = "http://127.0.0.1:8780"
        with patch("compose_smoke.request", side_effect=[
            URLError(ConnectionRefusedError()), TimeoutError(), b'{"status":"ok"}',
        ]) as request, patch("compose_smoke.sleep") as pause:
            wait_for_http_health(client, origin)

        self.assertEqual(pause.call_count, 2)
        self.assertEqual(request.call_count, 3)
        for attempt in request.call_args_list:
            self.assertEqual(attempt.args, (client, origin, "/healthz"))
            self.assertLessEqual(attempt.kwargs["timeout"], 2)

    def test_reachability_deadline_still_fails_the_release_check(self):
        network_error = URLError(ConnectionRefusedError())
        with patch("compose_smoke.request", side_effect=network_error) as request, \
             patch("compose_smoke.monotonic", side_effect=[100, 100, 103, 103]):
            with self.assertRaisesRegex(AssertionError, "never became reachable") as failure:
                wait_for_http_health(object(), "http://127.0.0.1:8780", wait_seconds=3)

        self.assertIs(failure.exception.__cause__, network_error)
        request.assert_called_once()

    def test_a_reachable_wrong_health_response_fails_immediately(self):
        with patch("compose_smoke.request", return_value=b'{"status":"unexpected"}') as request, \
             patch("compose_smoke.sleep") as pause:
            with self.assertRaisesRegex(AssertionError, "Unexpected health response"):
                wait_for_http_health(object(), "http://127.0.0.1:8780")

        request.assert_called_once()
        pause.assert_not_called()
