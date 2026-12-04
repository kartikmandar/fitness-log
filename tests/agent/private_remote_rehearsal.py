"""Rehearse the private HTTPS MCP path across two disposable test machines."""

import argparse
import asyncio
import json
import os
import sqlite3
import ssl
import stat
import subprocess
import time
import unittest
from contextlib import closing
from copy import deepcopy
from http.client import HTTPConnection, HTTPSConnection, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from threading import Event, Thread
from urllib.parse import urlsplit
from uuid import uuid4

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from test_remote_mcp import (
    ACCEPT,
    DATE,
    EXERCISE,
    MODERN,
    OWNER_NOTE,
    SETUP,
    RemoteMCPTests,
    modern_request,
)

PRIVATE_NETWORKS = tuple(IPv4Network(value) for value in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
FORWARDED = {"host", "authorization", "accept", "content-type", "content-length", "origin", "cookie",
             "sec-fetch-site", "mcp-protocol-version", "mcp-method", "mcp-name", "mcp-session-id"}
RETURNED = {"content-type", "cache-control", "www-authenticate", "x-content-type-options"}
LOCATION = {"date": DATE, "weekday": "wednesday", "exercise_id": EXERCISE}


def private_address(value):
    address = IPv4Address(value)
    if not any(address in network for network in PRIVATE_NETWORKS):
        raise argparse.ArgumentTypeError("Use an IPv4 address on a private test network.")
    return str(address)


def wait_for_marker(path):
    deadline = time.monotonic() + 60
    while not path.is_file():
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Timed out waiting for the fixture marker {path.name}.")
        time.sleep(0.05)


class PeerProxy(ThreadingHTTPServer):
    def __init__(self, address, peer, tls):
        self.peer = peer
        self.tls = tls
        self.dropped = Event()
        super().__init__((address, 0), Relay)

    def get_request(self):
        socket, address = super().get_request()
        try:
            if address[0] != self.peer:
                raise OSError("Outside the fixture peer address.")
            socket.settimeout(25)
            return self.tls.wrap_socket(socket, server_side=True), address
        except OSError:
            socket.close()
            raise


class Relay(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, _format, *_args):
        pass

    def do_POST(self):
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not lengths[0].isdigit() or int(lengths[0]) > 16_384:
            self.send_error(400)
            return
        request = self.rfile.read(int(lengths[0]))
        with closing(HTTPConnection("127.0.0.1", self.server.backend_port, timeout=8)) as inner:
            inner.putrequest("POST", self.path, skip_host=True, skip_accept_encoding=True)
            for name, value in self.headers.raw_items():
                if name.lower() in FORWARDED:
                    inner.putheader(name, value)
            inner.endheaders(request)
            response = inner.getresponse()
            body = response.read()
            if response.status == 200 and not self.server.dropped.is_set():
                call = json.loads(request)
                accepted = json.loads(body).get("result", {}).get("structuredContent", {})
                if call.get("params", {}).get("name") == "log_workout_set" and accepted.get("reps") == 13:
                    # The app already committed. Close before returning any response bytes.
                    self.server.dropped.set()
                    self.close_connection = True
                    return
            self.send_response(response.status)
            for name, value in response.getheaders():
                if name.lower() in RETURNED:
                    self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)


class Rehearsal(RemoteMCPTests):
    def __init__(self, args):
        super().__init__("runTest")
        self.args = args

    def runTest(self):
        exchange = self.args.exchange
        if exchange.is_symlink() or not exchange.is_dir() or any(exchange.iterdir()):
            raise ValueError("Use a new empty directory owned by the test operator.")
        details = exchange.stat()
        if details.st_uid != os.getuid() or stat.S_IMODE(details.st_mode) != 0o700:
            raise ValueError("Set the exchange directory to mode 0700 and own it as the test operator.")
        cert, key = exchange / "fixture.pem", self.directory / "key.pem"
        subprocess.run([
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-subj", "/CN=Fitness Log disposable fixture", "-addext", f"subjectAltName=IP:{self.args.listen}",
            "-keyout", str(key), "-out", str(cert),
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain(cert, key)
        proxy = self.enterContext(PeerProxy(self.args.listen, self.args.peer, tls))
        origin = f"https://{self.args.listen}:{proxy.server_port}"
        self.start_adapter(origin)
        proxy.backend_port = self.port
        thread = Thread(target=proxy.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, timeout=2)
        self.addCleanup(proxy.shutdown)
        # A local connection to the same TLS socket still falls outside the approved peer.
        trust = ssl.create_default_context(cafile=str(cert))
        with (
            closing(HTTPSConnection(self.args.listen, proxy.server_port, context=trust, timeout=2)) as other,
            self.assertRaises(OSError),
        ):
            other.connect()

        draft, connection = exchange / ".connection.tmp", exchange / "connection.json"
        draft.touch(mode=0o600, exist_ok=False)
        draft.write_text(json.dumps({"origin": origin, "read": self.tokens["read"], "write": self.tokens["write"]}))
        draft.replace(connection)
        self.addCleanup(connection.unlink, missing_ok=True)
        print("Private TLS fixture is ready for its configured peer.", flush=True)

        wait_for_marker(exchange / "peer-ready")
        self.assertTrue(proxy.dropped.is_set())
        self.assertTrue(self.app.agents.tokens.revoke(self.token_ids["read"]))
        (exchange / "owner-revoked").touch(exist_ok=False)
        wait_for_marker(exchange / "peer-verified")

        with closing(sqlite3.connect(self.directory / "fixture.sqlite3")) as db:
            revision, serialized = db.execute("SELECT revision, records FROM fitness_log WHERE id = 1").fetchone()
            count, = db.execute("SELECT count(*) FROM agent_write_receipts").fetchone()
        expected = deepcopy(self.baseline["records"])
        expected[DATE]["workouts"]["wednesday"][EXERCISE].append({"reps": 13, "resistance": "bodyweight", "side": "left"})
        self.assertEqual((revision, count, json.loads(serialized)), (self.baseline["revision"] + 1, 1, expected))
        print("Independent SQLite confirmed one saved set, one receipt, and the original owner fields.")


def post(connection, *, token=None, payload=None, headers=None):
    fields = {"Accept": ACCEPT, "Content-Type": "application/json", "MCP-Protocol-Version": MODERN,
              "Mcp-Method": "tools/list"}
    if token:
        fields["Authorization"] = f"Bearer {token}"
    fields.update(headers or {})
    connection.request("POST", "/mcp", body=json.dumps(payload or modern_request()), headers=fields)
    response = connection.getresponse()
    return response.status, {key.lower(): value for key, value in response.getheaders()}, response.read()


async def round_trip(origin, trust, credentials, arguments):
    async with (
        httpx2.AsyncClient(verify=trust, trust_env=False, timeout=8,
                           headers={"Authorization": f"Bearer {credentials['write']}"}) as writer_http,
        httpx2.AsyncClient(verify=trust, trust_env=False, timeout=8,
                           headers={"Authorization": f"Bearer {credentials['read']}"}) as reader_http,
        Client(streamable_http_client(origin + "/mcp", http_client=writer_http), mode=MODERN, read_timeout_seconds=8) as writer,
        Client(streamable_http_client(origin + "/mcp", http_client=reader_http), mode=MODERN, read_timeout_seconds=8) as reader,
    ):
        listed = await writer.list_tools()
        assert {"get_workout_sets", "log_workout_set"} <= {tool.name for tool in listed.tools}
        recovered, denied = await asyncio.gather(
            writer.call_tool("log_workout_set", arguments),
            reader.call_tool("log_workout_set", {**arguments, "reps": 14, "idempotency_key": str(uuid4())}),
        )
        assert denied.is_error and not recovered.is_error
        assert recovered.structured_content == {
            "date": DATE, "weekday": "wednesday", "exerciseId": EXERCISE, "setNumber": 2,
            "resistance": "bodyweight", "side": "left", "reps": 13,
        }
        read = await reader.call_tool("get_workout_sets", LOCATION)
        assert not read.is_error and len(read.structured_content["sets"]) == 2
        assert OWNER_NOTE not in str(read.structured_content) and SETUP not in str(read.structured_content)


def check_peer(exchange):
    credentials = json.loads((exchange / "connection.json").read_text())
    origin = credentials["origin"]
    url = urlsplit(origin)
    trust = ssl.create_default_context(cafile=str(exchange / "fixture.pem"))
    try:
        with closing(HTTPSConnection(url.hostname, url.port, timeout=8)) as unknown:
            unknown.connect()
    except ssl.SSLCertVerificationError:
        pass
    else:
        raise AssertionError("The fixture CA was accepted without explicit trust.")

    with closing(HTTPSConnection(url.hostname, url.port, context=trust, timeout=8)) as reader:
        reader.connect()
        tls_version = reader.sock.version()
        assert post(reader, token=credentials["read"], headers={"Origin": origin})[0] == 403
        assert post(reader, token=credentials["read"], headers={"Sec-Fetch-Site": "same-origin"})[0] == 403
        assert post(reader, token=credentials["read"], headers={"Cookie": "fixture=1"})[0] == 403
        assert post(reader, token=credentials["read"], headers={"Host": "mismatched.example.invalid"})[0] == 421
        missing, headers, _ = post(reader)
        assert missing == 401 and headers["www-authenticate"] == "Bearer"
        assert post(reader, token=credentials["read"])[0] == 200
        existing_connection = reader.sock

        arguments = {**LOCATION, "reps": 13, "resistance": "bodyweight", "side": "left",
                     "idempotency_key": str(uuid4())}
        payload = modern_request("tools/call", name="log_workout_set", arguments=arguments)
        with closing(HTTPSConnection(url.hostname, url.port, context=trust, timeout=8)) as first:
            try:
                post(first, token=credentials["write"], payload=payload,
                     headers={"Mcp-Method": "tools/call", "Mcp-Name": "log_workout_set"})
            except RemoteDisconnected:
                pass
            else:
                raise AssertionError("The proxy did not drop the initial write response.")
        asyncio.run(round_trip(origin, trust, credentials, arguments))

        (exchange / "peer-ready").touch(exist_ok=False)
        wait_for_marker(exchange / "owner-revoked")
        assert reader.sock is existing_connection
        revoked, headers, _ = post(reader, token=credentials["read"])
        assert revoked == 401 and headers["www-authenticate"] == "Bearer"
        assert reader.sock is existing_connection
        assert post(reader, token=credentials["write"])[0] == 200
        (exchange / "peer-verified").touch(exist_ok=False)
        print(f"Peer verified {tls_version}, scoped retry, browser rejection, and revocation on an open connection.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    server, client = commands.add_parser("server"), commands.add_parser("client")
    for command in (server, client):
        command.add_argument("--exchange", type=Path, required=True)
    server.add_argument("--listen", type=private_address, required=True)
    server.add_argument("--peer", type=private_address, required=True)
    args = parser.parse_args()
    if not __debug__:
        parser.error("Run the fixture without Python optimization so that verification remains enabled.")
    if args.mode == "server":
        if args.listen == args.peer:
            parser.error("The test peer must use a separate address.")
        result = unittest.TextTestRunner(verbosity=2).run(Rehearsal(args))
        return 0 if result.wasSuccessful() else 1
    check_peer(args.exchange)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
