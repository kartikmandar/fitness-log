"""Bound the local adapter to the instance configured by its operator."""

from dataclasses import dataclass
from enum import Enum
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from ipaddress import ip_address
import json
import os
from pathlib import Path
import re
import stat
from urllib.parse import urlencode, urlsplit

TIMEOUT_SECONDS = 12
MAX_RESPONSE_BYTES = 256 * 1024
TOKEN_PATTERN = rb"fl_[A-Za-z0-9_-]{43}"
TOKEN_FILE_MAX_BYTES = 48  # 46 token bytes plus optional CRLF
DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


class ConfigurationError(ValueError):
    """Report a setup issue without including credential contents."""


class ApiError(Exception):
    """Stable client-visible error. API response bodies stay private."""

    def __init__(self, message, *, status=None):
        super().__init__(message)
        self.status = status


class Route(Enum):
    CREDENTIAL = ("GET", "/api/v1/credential")
    EXERCISES = ("GET", "/api/v1/exercises")
    EXERCISE_DETAILS = ("GET", "/api/v1/exercises/details")
    EXERCISE_VARIATIONS = ("GET", "/api/v1/exercises/variations")
    ACTIVE_EQUIPMENT = ("GET", "/api/v1/equipment")
    ROUTINES = ("GET", "/api/v1/routines")
    ROUTINE_DRAFTS = ("POST", "/api/v1/routine-drafts")
    WORKOUT_SWAP_DRAFTS = ("POST", "/api/v1/workout-swap-drafts")
    WORKOUT_SETS = ("POST", "/api/v1/workout-sets")
    WORKOUT_SET_BATCHES = ("POST", "/api/v1/workout-sets/batches")
    WORKOUT_ADJUSTMENTS = ("GET", "/api/v1/workout-adjustments")
    WORKOUT_DAY = ("GET", "/api/v1/workout-day")
    WORKOUT_SESSIONS = ("GET", "/api/v1/workout-sessions")
    PLANNED_WORKOUT = ("GET", "/api/v1/planned-workout")
    WORKOUT_SCHEDULE = ("GET", "/api/v1/workout-schedule")
    TRAINING_WEEK = ("GET", "/api/v1/training-week")
    EXERCISE_HISTORY = ("GET", "/api/v1/workout-history")
    WORKOUT_SETS_BY_EXERCISE = ("GET", "/api/v1/workout-sets/by-exercise")
    WORKOUT_SET_CORRECTIONS = ("POST", "/api/v1/workout-sets/corrections")
    WORKOUT_SET_REMOVALS = ("POST", "/api/v1/workout-sets/removals")
    WEEKLY_PROGRESS = ("GET", "/api/v1/progress/weekly")
    WORKOUT_DURATION = ("GET", "/api/v1/progress/workout-duration")
    ACTIVE_WORKOUT = ("GET", "/api/v1/active-workout")
    WORKOUT_TIMER = ("GET", "/api/v1/workout-timer")
    WORKOUT_TIMER_ACTIONS = ("POST", "/api/v1/workout-timer/actions")
    MUSCLE_PROGRESS = ("GET", "/api/v1/progress/muscles")
    EXERCISE_PROGRESS = ("GET", "/api/v1/progress/exercise")
    FOOD_HABITS = ("GET", "/api/v1/food-habits")
    FOOD_HABIT_UPDATES = ("POST", "/api/v1/food-habits/updates")
    BODY_MEASUREMENTS = ("GET", "/api/v1/body-measurements")
    BODY_MEASUREMENT_UPDATES = ("POST", "/api/v1/body-measurements/updates")
    SUPPLEMENTAL_WORKOUT = ("GET", "/api/v1/supplemental-workout")
    SUPPLEMENTAL_UPDATES = ("POST", "/api/v1/supplemental-workout/updates")


@dataclass(frozen=True)
class Origin:
    host: str
    port: int
    tls: bool

    @classmethod
    def parse(cls, value):
        invalid = "Set FITNESSLOG_BASE_URL to an HTTPS Fitness Log origin or a loopback HTTP origin."
        if not value.isascii() or any(ord(char) <= 32 or ord(char) == 127 for char in value):
            raise ConfigurationError(invalid)
        try:
            url = urlsplit(value)
            host = url.hostname
            port = url.port
        except ValueError:
            raise ConfigurationError(invalid) from None
        if (
            url.scheme not in ("http", "https")
            or host is None
            or url.username is not None
            or url.password is not None
            or url.path not in ("", "/")
            or "?" in value
            or "#" in value
            or port == 0
            or url.netloc.endswith(":")
        ):
            raise ConfigurationError(invalid)
        try:
            address = ip_address(host)
        except ValueError:
            if len(host) > 253 or not all(DNS_LABEL.fullmatch(label) for label in host.split(".")):
                raise ConfigurationError(invalid) from None
            loopback = host == "localhost"
        else:
            if address.version == 6 and address.scope_id:
                raise ConfigurationError(invalid)
            loopback = address.is_loopback
        tls = url.scheme == "https"
        if not tls and not loopback:
            raise ConfigurationError(invalid)
        return cls(host, port or (443 if tls else 80), tls)

    def request(self, method, path, headers, body):
        # Keep HTTP localhost on loopback even if a system resolver is misconfigured.
        target = self.host
        if self.host == "localhost" and not self.tls:
            target = "127.0.0.1"
            headers["Host"] = "localhost" if self.port == 80 else f"localhost:{self.port}"
        connection_type = HTTPSConnection if self.tls else HTTPConnection
        connection = connection_type(target, self.port, timeout=TIMEOUT_SECONDS)
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            if response.status not in (HTTPStatus.OK, HTTPStatus.CREATED):
                raise error_for_status(response.status, method, path)
            if response.status != HTTPStatus.OK and path in (
                Route.WORKOUT_TIMER.value[1], Route.WORKOUT_TIMER_ACTIONS.value[1],
            ):
                raise ApiError("Fitness Log returned an unexpected response.")
            if response.headers.get_content_type() != "application/json":
                raise ApiError("Fitness Log returned an unexpected response.")
            return response.read(MAX_RESPONSE_BYTES + 1)
        finally:
            connection.close()


def read_token(path):
    missing = "Set FITNESSLOG_TOKEN_FILE to a readable private Fitness Log agent credential file."
    private = "Restrict the agent token file to the current user, using mode 600 on Unix."
    descriptor = None
    try:
        if os.name == "nt":
            from .windows_token import InsecureTokenFile, open_private_token

            private = "Use a token file owned by the current user with access limited to that user, SYSTEM, and local Administrators."
            try:
                descriptor = open_private_token(path)
            except InsecureTokenFile:
                raise ConfigurationError(private) from None
        else:
            if path.is_symlink():
                raise ConfigurationError(private)
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            descriptor = os.open(path, flags)
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise ConfigurationError(private)
        if os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise ConfigurationError(private)
        with os.fdopen(descriptor, "rb") as file:
            descriptor = None
            value = file.read(TOKEN_FILE_MAX_BYTES + 1)
    except OSError:
        raise ConfigurationError(missing) from None
    finally:
        if descriptor is not None:
            os.close(descriptor)
    if len(value) > TOKEN_FILE_MAX_BYTES:
        raise ConfigurationError("The token file must contain one Fitness Log agent credential.")
    value = value.removesuffix(b"\r\n") if value.endswith(b"\r\n") else value.removesuffix(b"\n")
    if re.fullmatch(TOKEN_PATTERN, value) is None:
        raise ConfigurationError("The token file must contain one Fitness Log agent credential.")
    return value.decode("ascii")


def reject_constant(_value):
    raise ValueError("Invalid JSON number")


def error_for_status(status, method, path=None):
    if status == HTTPStatus.CONFLICT and path and path.partition("?")[0] == Route.EXERCISES.value[1]:
        return ApiError("Choose an active equipment profile in Fitness Log Settings before searching by available gear.",
                        status=status)
    if status == HTTPStatus.CONFLICT and path == Route.WORKOUT_SET_REMOVALS.value[1]:
        return ApiError("This removal conflicts with an earlier request or the current workout. "
                        "Read the saved sets again before preparing another removal.", status=status)
    if status == HTTPStatus.CONFLICT and path == Route.WORKOUT_SWAP_DRAFTS.value[1]:
        return ApiError("This proposal conflicts with an earlier request or the current workout. "
                        "Check the planned workout and saved substitutions before proposing another swap.", status=status)
    if status == HTTPStatus.CONFLICT and path == Route.FOOD_HABIT_UPDATES.value[1]:
        return ApiError("This food habit update conflicts with an earlier request or saved counts. Read the current counts before trying a new write.", status=status)
    if status == HTTPStatus.CONFLICT and path == Route.BODY_MEASUREMENT_UPDATES.value[1]:
        return ApiError("This body measurement update conflicts with an earlier request or saved measurements. "
                        "Read the current measurements before trying a new write.", status=status)
    if status == HTTPStatus.CONFLICT and path == Route.SUPPLEMENTAL_UPDATES.value[1]:
        return ApiError("This update conflicts with an earlier request or the saved checklist. Read the current supplemental checklist before trying a new write.", status=status)
    if status == HTTPStatus.CONFLICT and path == Route.WORKOUT_TIMER_ACTIONS.value[1]:
        return ApiError("This timer action conflicts with the current timer or an earlier request. "
                        "Read the current timer before deciding on a new action.", status=status)
    if status == HTTPStatus.CONFLICT and path and path.partition("?")[0] == Route.EXERCISE_PROGRESS.value[1]:
        return ApiError("The workout journal changed. Restart the exercise progress request at offset zero.", status=status)
    messages = {
        HTTPStatus.BAD_REQUEST: "Fitness Log rejected the tool inputs. Review the exercise IDs and values.",
        HTTPStatus.UNAUTHORIZED: "Fitness Log did not accept the agent credential. Check expiry and revocation.",
        HTTPStatus.FORBIDDEN: "This operation is outside the agent credential’s permissions.",
        HTTPStatus.NOT_FOUND: "The requested record or agent API route is unavailable.",
        HTTPStatus.METHOD_NOT_ALLOWED: "The configured server does not support this Fitness Log agent tool.",
        HTTPStatus.CONFLICT: "This write conflicts with an earlier request or current records. Check what was saved and read the current routines or workout sets before trying a new write.",
        HTTPStatus.REQUEST_ENTITY_TOO_LARGE: "Fitness Log rejected the request because it was too large.",
        HTTPStatus.UNSUPPORTED_MEDIA_TYPE: "The server did not accept the adapter’s JSON request.",
        HTTPStatus.UNPROCESSABLE_ENTITY: "Fitness Log rejected the tool inputs. Review the exercise IDs and set values.",
        HTTPStatus.TOO_MANY_REQUESTS: "Fitness Log is limiting requests. Retry later with the same idempotency key for writes.",
    }
    default = "Fitness Log is temporarily unavailable."
    if method == "POST":
        default += " Check the result or retry with the same idempotency key."
    if 300 <= status < 400:
        return ApiError("Fitness Log returned a redirect. Check the configured server origin.", status=status)
    return ApiError(messages.get(status, default), status=status)


@dataclass(frozen=True, repr=False)
class ApiClient:
    origin: Origin
    token: str

    @classmethod
    def from_environment(cls):
        base_url = os.environ.get("FITNESSLOG_BASE_URL", "")
        token_file = os.environ.get("FITNESSLOG_TOKEN_FILE")
        if not token_file:
            raise ConfigurationError("Set FITNESSLOG_TOKEN_FILE to a private Fitness Log agent credential file.")
        try:
            token_path = Path(token_file).expanduser()
        except RuntimeError:
            raise ConfigurationError("The agent token path could not be resolved.") from None
        return cls(Origin.parse(base_url), read_token(token_path))

    def request(self, route, *, query=None, payload=None, key=None):
        method, path = route.value
        if query:
            path += "?" + urlencode({field: value for field, value in query.items() if value is not None})
        headers = {"Accept": "application/json", "Authorization": "Bearer " + self.token}
        if route is Route.ROUTINE_DRAFTS:
            headers["Prefer"] = "review-link=exact"
        body = None
        if payload is not None:
            body = json.dumps(payload, allow_nan=False, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if key is not None:
            headers["Idempotency-Key"] = str(key)

        try:
            raw = self.origin.request(method, path, headers, body)
        except (OSError, HTTPException):
            message = "Could not reach Fitness Log."
            if method == "POST":
                message += " Check the result or retry with the same idempotency key."
            raise ApiError(message) from None
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ApiError("Fitness Log returned too much data for one tool call.")
        try:
            parsed = json.loads(raw, parse_constant=reject_constant)
        except (UnicodeError, ValueError, RecursionError):
            raise ApiError("Fitness Log returned invalid JSON.") from None
        if not isinstance(parsed, dict):
            raise ApiError("Fitness Log returned an unexpected response.")
        return parsed
