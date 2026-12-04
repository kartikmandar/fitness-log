"""Serve the same scoped tools over private stateless Streamable HTTP."""

import argparse
from contextlib import closing
from contextvars import ContextVar
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException
import logging
import os
import re
import socket
import sys

from anyio import to_thread
from mcp.server.transport_security import TransportSecuritySettings
from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
import uvicorn

from .server import build_server
from .transport import ApiClient, ApiError, ConfigurationError, Origin, Route, TOKEN_PATTERN


MCP_PATH = "/mcp"
MAX_BODY = 16 * 1024
LOOPBACK = "127.0.0.1"
COMPOSE_APP_PORT = 8080
PROBE_TIMEOUT = 1
BROWSER_HEADERS = {b"cookie", b"origin", b"sec-fetch-site"}


def host_headers(origin):
    host = f"[{origin.host}]" if ":" in origin.host else origin.host
    with_port = f"{host}:{origin.port}"
    return [host, with_port] if origin.port == (443 if origin.tls else 80) else [with_port]


class ComposeBackend:
    """Connect only to the app socket inside the shared Docker network namespace."""

    def __init__(self, origin):
        self.local_origin = Origin(LOOPBACK, COMPOSE_APP_PORT, False)
        self.host = host_headers(origin)[0]

    def request(self, method, path, headers, body):
        return self.local_origin.request(method, path, {**headers, "Host": self.host}, body)

    def credential_boundary_ready(self):
        # A credential-free challenge verifies that the app accepts this configured Host.
        connection = HTTPConnection(self.local_origin.host, self.local_origin.port, timeout=PROBE_TIMEOUT)
        with closing(connection):
            connection.request("HEAD", Route.CREDENTIAL.value[1], headers={"Host": self.host})
            response = connection.getresponse()
            challenge = response.getheader("WWW-Authenticate", "")
            return response.status == HTTPStatus.UNAUTHORIZED and challenge.casefold() == "bearer"


def compose_ready(backend_url, port):
    backend = ComposeBackend(Origin.parse(backend_url))
    try:
        with socket.create_connection((LOOPBACK, port), timeout=PROBE_TIMEOUT):
            pass
        return backend.credential_boundary_ready()
    except (OSError, HTTPException):
        return False


class RequestClient:
    def __init__(self, backend):
        self.backend = backend
        self.credential = ContextVar("fitness_log_mcp_credential", default=None)

    def request(self, route, **arguments):
        token = self.credential.get()
        if token is None:
            raise ApiError("A valid Fitness Log agent token is required.")
        return ApiClient(self.backend, token).request(route, **arguments)


class PrivateMCP:
    def __init__(self, app, client, hosts):
        self.app = app
        self.client = client
        self.hosts = {host.encode("ascii") for host in hosts}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_private(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-store"
                headers["X-Content-Type-Options"] = "nosniff"
            await send(message)

        async def deny(status, message, headers=None):
            await JSONResponse({"error": message}, status_code=status, headers=headers)(scope, receive, send_private)

        if scope["path"] != MCP_PATH:
            await deny(404, "Unknown Fitness Log MCP endpoint.")
            return
        fields = scope["headers"]
        hosts = [value for name, value in fields if name == b"host"]
        if len(hosts) != 1 or hosts[0] not in self.hosts:
            await deny(421, "Use the configured Fitness Log MCP host.")
            return
        if any(name in BROWSER_HEADERS for name, _ in fields):
            await deny(403, "Use a non-browser MCP client with an explicit credential.")
            return
        if scope.get("query_string"):
            await deny(400, "Use the configured MCP endpoint without query parameters.")
            return
        authorizations = [value for name, value in fields if name == b"authorization"]
        scheme, _, token = authorizations[0].partition(b" ") if len(authorizations) == 1 else (b"", b"", b"")
        bearer = {"WWW-Authenticate": "Bearer"}
        if scheme.lower() != b"bearer" or not re.fullmatch(TOKEN_PATTERN, token):
            await deny(401, "A valid Fitness Log agent token is required.", bearer)
            return

        credential = token.decode("ascii")
        try:
            verify = ApiClient(self.client.backend, credential)
            status = await to_thread.run_sync(verify.request, Route.CREDENTIAL)
            if status.keys() != {"active"} or status["active"] is not True:
                raise ApiError("Unexpected credential response.")
        except ApiError as error:
            if error.status == HTTPStatus.UNAUTHORIZED:
                await deny(401, "A valid Fitness Log agent token is required.", bearer)
            else:
                await deny(502, "Fitness Log could not verify the agent credential.")
            return

        if scope["method"] != "POST":
            await deny(405, "Use POST for Fitness Log MCP requests.", {"Allow": "POST"})
            return

        context = self.client.credential.set(credential)
        try:
            await self.app(scope, receive, send_private)
        finally:
            self.client.credential.reset(context)


def build_app(backend_url, advertised_url, *, compose_network=False):
    backend = Origin.parse(backend_url)
    if compose_network:
        backend = ComposeBackend(backend)
    try:
        advertised = Origin.parse(advertised_url)
    except ConfigurationError:
        raise ConfigurationError("Set FITNESSLOG_MCP_HTTP_ORIGIN to an HTTPS or loopback HTTP origin.") from None
    hosts = host_headers(advertised)
    client = RequestClient(backend)
    app = build_server(client).streamable_http_app(
        streamable_http_path=MCP_PATH, json_response=True, stateless_http=True, max_request_body_size=MAX_BODY,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts),
    )
    return PrivateMCP(app, client, hosts)


def main():
    parser = argparse.ArgumentParser(description="Serve scoped Fitness Log tools over private HTTP.")
    parser.add_argument("--compose-network", action="store_true",
                        help="Bind the container interfaces for compose.mcp.yaml, which publishes to host loopback.")
    parser.add_argument("--check-ready", action="store_true",
                        help="Check the bridge listener and app routing from inside the shared Compose namespace.")
    options = parser.parse_args()
    if options.check_ready and not options.compose_network:
        parser.error("--check-ready requires --compose-network.")
    try:
        raw_port = os.environ.get("FITNESSLOG_MCP_HTTP_PORT", "8781")
        if not re.fullmatch(r"[1-9][0-9]{0,4}", raw_port) or int(raw_port) > 65535:
            raise ConfigurationError("Set FITNESSLOG_MCP_HTTP_PORT to a TCP port from 1 to 65535.")
        port = int(raw_port)
        local_port = COMPOSE_APP_PORT if options.compose_network else 8780
        backend_url = os.environ.get("FITNESSLOG_BASE_URL", f"http://{LOOPBACK}:{local_port}")
        if options.check_ready:
            if compose_ready(backend_url, port):
                return 0
            print("Fitness Log MCP listener or app credential boundary is not ready.", file=sys.stderr)
            return 1
        advertised_url = os.environ.get("FITNESSLOG_MCP_HTTP_ORIGIN", f"http://{LOOPBACK}:{port}")
        app = build_app(backend_url, advertised_url, compose_network=options.compose_network)
    except ConfigurationError as error:
        print(str(error), file=sys.stderr)
        return 2
    # The transport SDK may include request details in unexpected exception traces.
    logging.getLogger("mcp").setLevel(logging.CRITICAL)
    uvicorn.run(
        app, host="0.0.0.0" if options.compose_network else LOOPBACK, port=port,
        proxy_headers=False, access_log=False, server_header=False, log_level="warning",
        limit_concurrency=32, timeout_keep_alive=5,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
