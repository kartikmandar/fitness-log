#!/usr/bin/env python3
"""Serve the static fitness app to devices on the selected local network."""

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit


PORT = 8787
APP = Path(__file__).resolve().parent
PRIVATE_NETWORKS = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
ASSETS = {
    "index.html": "text/html; charset=utf-8",
    "style.css": "text/css; charset=utf-8",
    "daily.css": "text/css; charset=utf-8",
    "progress.css": "text/css; charset=utf-8",
    "core.js": "text/javascript; charset=utf-8",
    "motion-3d.js": "text/javascript; charset=utf-8",
    "motion-standing.js": "text/javascript; charset=utf-8",
    "motion-floor.js": "text/javascript; charset=utf-8",
    "motion-upper.js": "text/javascript; charset=utf-8",
    "narration.js": "text/javascript; charset=utf-8",
    "interval-audio.js": "text/javascript; charset=utf-8",
    "app.js": "text/javascript; charset=utf-8",
    "workouts.js": "text/javascript; charset=utf-8",
    "plate-calculator.js": "text/javascript; charset=utf-8",
    "training-log.js": "text/javascript; charset=utf-8",
    "active-workout.js": "text/javascript; charset=utf-8",
    "workout-duration-editor.js": "text/javascript; charset=utf-8",
    "workout-screen-awake.js": "text/javascript; charset=utf-8",
    "progress.js": "text/javascript; charset=utf-8",
    "apple-health.js": "text/javascript; charset=utf-8",
    "manifest.webmanifest": "application/manifest+json",
    "icon.svg": "image/svg+xml",
    "icon.png": "image/png",
    "apple-touch-icon.png": "image/png",
    "sw.js": "text/javascript; charset=utf-8",
    "exercise-demos/chair-sit-to-stand.gif": "image/gif",
    "exercise-demos/glute-bridge.gif": "image/gif",
    "exercise-demos/glute-bridge-band.gif": "image/gif",
    "exercise-demos/double-leg-calf-raise.gif": "image/gif",
    "exercise-demos/supine-march.gif": "image/gif",
    "exercise-demos/hip-hinge.gif": "image/gif",
    "exercise-demos/kickstand-hip-hinge.gif": "image/gif",
    "exercise-demos/supported-hip-abduction.gif": "image/gif",
    "exercise-demos/supported-hip-abduction-band.gif": "image/gif",
    "exercise-demos/supine-heel-slide.gif": "image/gif",
    "exercise-demos/arms-down-dead-bug.gif": "image/gif",
    "exercise-demos/short-curl-up.gif": "image/gif",
    "exercise-demos/shallow-wall-push-up.gif": "image/gif",
    "exercise-demos/low-band-row.gif": "image/gif",
    "exercise-demos/floor-push-up.gif": "image/gif",
    "exercise-demos/single-arm-band-row.gif": "image/gif",
    "exercise-demos/knee-warmup-slide.gif": "image/gif",
    "exercise-demos/quad-set.gif": "image/gif",
    "exercise-demos/shoulder-blade-set.gif": "image/gif",
    "exercise-demos/shoulder-internal-rotation-hold.gif": "image/gif",
}
for animation in tuple(ASSETS):
    if animation.startswith("exercise-demos/") and animation.endswith(".gif"):
        ASSETS[f"{animation.removesuffix('.gif')}-still.webp"] = "image/webp"
        ASSETS[f"exercise-audio/{Path(animation).stem}.mp3"] = "audio/mpeg"


def command(*args):
    return subprocess.check_output(args, stderr=subprocess.DEVNULL, text=True).strip()


def audio_byte_range(header, size):
    match = re.fullmatch(r"bytes=([0-9]{0,18})-([0-9]{0,18})", header)
    if match is None or size == 0:
        return None
    start, end = match.groups()
    if not start:
        return (max(0, size - int(end)), size - 1) if end and int(end) else None
    start = int(start)
    end = min(size - 1, int(end)) if end else size - 1
    return (start, end) if start <= end else None


def local_network(interface):
    if interface is None:
        route = command("/sbin/route", "-n", "get", "default")
        match = re.search(r"^\s*interface:\s*(en\d+)\s*$", route, re.MULTILINE)
        if match is None:
            raise ValueError("Connect this Mac to your home network first.")
        interface = match[1]
    if re.fullmatch(r"en\d+", interface) is None:
        raise ValueError("Choose a Mac Ethernet or Wi-Fi interface such as en0.")

    address = IPv4Address(command("/usr/sbin/ipconfig", "getifaddr", interface))
    if not any(address in network for network in PRIVATE_NETWORKS):
        raise ValueError("Choose an interface connected to your private home network.")
    mask = command("/usr/sbin/ipconfig", "getoption", interface, "subnet_mask")
    return address, IPv4Network(f"{address}/{mask}", strict=False)


class AppHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_asset(include_body=True)

    def do_HEAD(self):
        self.send_asset(include_body=False)

    def send_asset(self, include_body):
        try:
            path = urlsplit(self.path).path
        except ValueError:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        name = "index.html" if path == "/" else path.removeprefix("/")
        content_type = ASSETS.get(name)
        file = APP / name
        if not content_type or file.parent.is_symlink() or file.is_symlink() or not file.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            data = file.read_bytes()
        except OSError:
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        # WebKit probes audio with a short byte range before allowing playback.
        audio = content_type == "audio/mpeg"
        range_header = self.headers.get("Range") if audio and include_body else None
        if range_header:
            size = len(data)
            partial = audio_byte_range(range_header, size)
            if partial is None:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            start, end = partial
            data = data[start:end + 1]
            self.send_response(HTTPStatus.PARTIAL_CONTENT)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(HTTPStatus.OK)
        if audio:
            self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        if include_body:
            self.wfile.write(data)

    def log_message(self, _format, *_args):
        pass


class LocalServer(ThreadingHTTPServer):
    def __init__(self, address, network):
        self.network = network
        super().__init__((str(address), PORT), AppHandler)

    def verify_request(self, _request, client_address):
        return IPv4Address(client_address[0]) in self.network


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interface", help="Mac network interface. Uses the default route if omitted.")
    args = parser.parse_args()
    if not (APP / "index.html").is_file():
        parser.exit(1, "The app's index.html is missing from this folder.\n")
    try:
        address, network = local_network(args.interface)
        server = LocalServer(address, network)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Fitness Log could not start: {error}\n")

    print(f"Fitness Log is available at http://{address}:{PORT}/", flush=True)
    print("Open this address on your phone on the same home network. Press Control-C to stop.", flush=True)
    try:
        with server:
            server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
