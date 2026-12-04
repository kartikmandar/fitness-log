"""Single-owner WSGI app for a local or reverse-proxied Fitness Log deployment."""

from contextlib import closing
from datetime import date, datetime
from functools import lru_cache
import gzip
import hashlib
import hmac
from http import HTTPStatus
from ipaddress import ip_address
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from active_workout import ActiveWorkoutStore, ClockConflict, MAX_REVISION, workout_context
from agent_api import APIError, AgentAPI, MAX_ROUTINE_DRAFT_BYTES, ROUTINE_DRAFTS, query_int, query_values
from agent_tokens import SCOPES, TOKEN_ID_PATTERN
from equipment_profiles import EquipmentProfilesStore
from exercise_favorites import ExerciseFavoritesStore
from health_store import (
    DEVICE_ID_PATTERN, ENROLLMENT_CODE_PATTERN, ENROLLMENT_ERROR, HEALTH_HISTORY_METRICS, PROVIDERS,
    HealthAuthError, HealthConflict, HealthReportingTimezoneChanged, HealthStore, journal_coverage, journal_readings,
)
from offline_workouts import (
    OfflineOperationError, OfflineSetSidesRequired, OfflineWorkoutConflict, OfflineWorkoutStore, read_swap_exercises,
)
from owner_set_writes import OwnerSetError, OwnerSetStore
from preference_store import PreferencesStore
from rotation import RotationConflict, merge_history, validate_completions
from routine_drafts import DraftError
from routine_store import RoutineSetTargetsRequired, RoutineStore, without_set_targets
from serve import APP, ASSETS, audio_byte_range
from supplemental_store import SupplementalError
from workout_swap_drafts import WorkoutSwapDraftStore
from shared_server import (
    DATE_PATTERN,
    EXERCISE_PATTERN,
    HEALTH_SYNC_PATH,
    LOG_PATH,
    MAX_BODY,
    MAX_HEALTH_BODY,
    LogStore,
    WorkoutSetDetailsRequired,
    clean_health_days,
    clean_records,
    connect_database,
    preserve_workout_set_details,
    project_workout_set_details,
    reject_constant,
)

WORKOUT_DRAFT_SCOPE_HEADER = "X-Fitness-Log-Draft-Scope"
LOG_DAY_PATH = f"{LOG_PATH}/day"
LOG_SET_PATH = f"{LOG_DAY_PATH}/set"
DETAILED_DEMO_MODELS = "data/detailed-demo-models.json"
DETAILED_DEMO_ALIASES = "data/detailed-demo-aliases.json"


STATIC_ASSETS = {
    **ASSETS,
    "motion-benchmark.html": "text/html; charset=utf-8",
    "motion-benchmark.js": "text/javascript; charset=utf-8",
    "motion-benchmark.css": "text/css; charset=utf-8",
    "motion-quality.js": "text/javascript; charset=utf-8",
    "exercise-guides.js": "text/javascript; charset=utf-8",
    "exercise-relations.js": "text/javascript; charset=utf-8",
    "library.js": "text/javascript; charset=utf-8",
    "programs.js": "text/javascript; charset=utf-8",
    "rotation.js": "text/javascript; charset=utf-8",
    "rotation-editor.js": "text/javascript; charset=utf-8",
    "progression.js": "text/javascript; charset=utf-8",
    "progress-muscles.js": "text/javascript; charset=utf-8",
    "progress-training.js": "text/javascript; charset=utf-8",
    "starter-plans.js": "text/javascript; charset=utf-8",
    "health-view.js": "text/javascript; charset=utf-8",
    "health-devices.js": "text/javascript; charset=utf-8",
    "agent-credentials.js": "text/javascript; charset=utf-8",
    "login-review.js": "text/javascript; charset=utf-8",
    "install-app.js": "text/javascript; charset=utf-8",
    "workout-draft.js": "text/javascript; charset=utf-8",
    "workout-csv.js": "text/javascript; charset=utf-8",
    "workout-csv-merge.js": "text/javascript; charset=utf-8",
    "workout-csv-review.js": "text/javascript; charset=utf-8",
    "offline-worker.js": "text/javascript; charset=utf-8",
    "offline.html": "text/html; charset=utf-8",
    "offline-vault.js": "text/javascript; charset=utf-8",
    "offline-workouts.js": "text/javascript; charset=utf-8",
    "offline-quick.js": "text/javascript; charset=utf-8",
    "offline-swaps.js": "text/javascript; charset=utf-8",
    "preferences.js": "text/javascript; charset=utf-8",
    "getting-started.js": "text/javascript; charset=utf-8",
    "quick-exercise-picker.js": "text/javascript; charset=utf-8",
    "supplemental.js": "text/javascript; charset=utf-8",
    "web-updates.js": "text/javascript; charset=utf-8",
    "equipment-profiles.js": "text/javascript; charset=utf-8",
    "library.css": "text/css; charset=utf-8",
    "programs.css": "text/css; charset=utf-8",
    "rotation-editor.css": "text/css; charset=utf-8",
    "starter-plans.css": "text/css; charset=utf-8",
    "workout-csv.css": "text/css; charset=utf-8",
    "equipment-profiles.css": "text/css; charset=utf-8",
    "getting-started.css": "text/css; charset=utf-8",
    "quick-exercise-picker.css": "text/css; charset=utf-8",
    "health-devices.css": "text/css; charset=utf-8",
    "agent-credentials.css": "text/css; charset=utf-8",
    "icon-192.png": "image/png",
    "icon-512.png": "image/png",
    "icon-maskable-512.png": "image/png",
    "data/catalog.json": "application/json",
    "data/exercise-relations.json": "application/json",
    DETAILED_DEMO_MODELS: "application/json",
    "data/CATALOG-LICENSES.txt": "text/plain; charset=utf-8",
    "animations/viewer.js": "text/javascript; charset=utf-8",
    "animations/push-up.glb": "model/gltf-binary",
    "animations/band-resisted-push-up.glb": "model/gltf-binary",
    "animations/hip-hinge.glb": "model/gltf-binary",
    "animations/shoulder-internal-rotation-hold.glb": "model/gltf-binary",
    "animations/knee-warmup-slide.glb": "model/gltf-binary",
    "animations/glute-bridge.glb": "model/gltf-binary",
    "animations/barbell-hip-thrust.glb": "model/gltf-binary",
    "animations/single-leg-glute-bridge.glb": "model/gltf-binary",
    "animations/glute-bridge-march.glb": "model/gltf-binary",
    "animations/double-leg-calf-raise.glb": "model/gltf-binary",
    "animations/standing-machine-calf-raise.glb": "model/gltf-binary",
    "animations/chair-sit-to-stand.glb": "model/gltf-binary",
    "animations/low-band-row.glb": "model/gltf-binary",
    "animations/arms-down-dead-bug.glb": "model/gltf-binary",
    "animations/dead-bug.glb": "model/gltf-binary",
    "animations/lying-leg-raise.glb": "model/gltf-binary",
    "animations/hanging-knee-raise.glb": "model/gltf-binary",
    "animations/hanging-leg-raise.glb": "model/gltf-binary",
    "animations/short-curl-up.glb": "model/gltf-binary",
    "animations/reverse-crunch.glb": "model/gltf-binary",
    "animations/hollow-body-hold.glb": "model/gltf-binary",
    "animations/ab-wheel-rollout.glb": "model/gltf-binary",
    "animations/kickstand-hip-hinge.glb": "model/gltf-binary",
    "animations/single-leg-romanian-deadlift.glb": "model/gltf-binary",
    "animations/single-arm-band-row.glb": "model/gltf-binary",
    "animations/glute-bridge-band.glb": "model/gltf-binary",
    "animations/supported-hip-abduction.glb": "model/gltf-binary",
    "animations/quad-set.glb": "model/gltf-binary",
    "animations/shoulder-blade-set.glb": "model/gltf-binary",
    "animations/shallow-wall-push-up.glb": "model/gltf-binary",
    "animations/supine-heel-slide.glb": "model/gltf-binary",
    "animations/supine-march.glb": "model/gltf-binary",
    "animations/supported-hip-abduction-band.glb": "model/gltf-binary",
    "animations/flat-barbell-bench-press.glb": "model/gltf-binary",
    "animations/dumbbell-bench-press.glb": "model/gltf-binary",
    "animations/dumbbell-floor-press.glb": "model/gltf-binary",
    "animations/dumbbell-split-squat.glb": "model/gltf-binary",
    "animations/band-pull-apart.glb": "model/gltf-binary",
    "animations/pike-push-up.glb": "model/gltf-binary",
    "animations/knee-push-up.glb": "model/gltf-binary",
    "animations/incline-push-up.glb": "model/gltf-binary",
    "animations/negative-pull-up.glb": "model/gltf-binary",
    "animations/kneeling-band-lat-pulldown.glb": "model/gltf-binary",
    "animations/low-platform-step-up.glb": "model/gltf-binary",
    "animations/forward-step-down-heel-tap.glb": "model/gltf-binary",
    "animations/prone-ywt-raises.glb": "model/gltf-binary",
    "animations/reverse-snow-angel.glb": "model/gltf-binary",
    "animations/dumbbell-lateral-raise.glb": "model/gltf-binary",
    "animations/dumbbell-romanian-deadlift.glb": "model/gltf-binary",
    "animations/barbell-overhead-press.glb": "model/gltf-binary",
    "animations/barbell-romanian-deadlift.glb": "model/gltf-binary",
    "animations/conventional-deadlift.glb": "model/gltf-binary",
    "animations/kettlebell-swing.glb": "model/gltf-binary",
    "animations/seated-cable-row.glb": "model/gltf-binary",
    "animations/cable-lat-pulldown.glb": "model/gltf-binary",
    "animations/cable-pallof-press.glb": "model/gltf-binary",
    "animations/machine-back-extension.glb": "model/gltf-binary",
    "animations/machine-chest-press.glb": "model/gltf-binary",
    "animations/machine-leg-curl.glb": "model/gltf-binary",
    "animations/machine-leg-extension.glb": "model/gltf-binary",
    "animations/machine-leg-press.glb": "model/gltf-binary",
    "animations/bent-over-two-dumbbell-row.glb": "model/gltf-binary",
    "animations/single-arm-dumbbell-row.glb": "model/gltf-binary",
    "animations/bodyweight-squat.glb": "model/gltf-binary",
    "animations/bodyweight-split-squat.glb": "model/gltf-binary",
    "animations/bodyweight-bulgarian-split-squat.glb": "model/gltf-binary",
    "animations/high-bar-back-squat.glb": "model/gltf-binary",
    "animations/mountain-climbers.glb": "model/gltf-binary",
    "animations/pull-up.glb": "model/gltf-binary",
    "animations/band-assisted-pull-up.glb": "model/gltf-binary",
    "animations/resistance-band-face-pull.glb": "model/gltf-binary",
    "animations/chin-up.glb": "model/gltf-binary",
    "animations/parallel-bar-dips.glb": "model/gltf-binary",
    "animations/standard-skipping.glb": "model/gltf-binary",
    "animations/cycling.glb": "model/gltf-binary",
    "animations/scapular-pull-up.glb": "model/gltf-binary",
    "animations/inverted-row.glb": "model/gltf-binary",
    "animations/standing-anti-rotation-hold.glb": "model/gltf-binary",
    "animations/forearm-plank.glb": "model/gltf-binary",
    "animations/high-plank.glb": "model/gltf-binary",
    "animations/side-plank.glb": "model/gltf-binary",
    "animations/forward-lunge.glb": "model/gltf-binary",
    "animations/side-lunge.glb": "model/gltf-binary",
    "animations/reverse-lunge.glb": "model/gltf-binary",
    "animations/wall-sit.glb": "model/gltf-binary",
    "animations/dumbbell-goblet-squat.glb": "model/gltf-binary",
    "animations/dumbbell-biceps-curl.glb": "model/gltf-binary",
    "animations/bird-dog.glb": "model/gltf-binary",
    "exercise-demos/flat-barbell-bench-press-still.webp": "image/webp",
    "exercise-demos/dumbbell-bench-press-still.webp": "image/webp",
    "exercise-demos/dumbbell-floor-press-still.webp": "image/webp",
    "exercise-demos/dumbbell-split-squat-still.webp": "image/webp",
    "exercise-demos/band-pull-apart-still.webp": "image/webp",
    "exercise-demos/band-assisted-pull-up-still.webp": "image/webp",
    "exercise-demos/band-resisted-push-up-still.webp": "image/webp",
    "exercise-demos/resistance-band-face-pull-still.webp": "image/webp",
    "exercise-demos/band-terminal-knee-extension-still.webp": "image/webp",
    "exercise-demos/pike-push-up-still.webp": "image/webp",
    "exercise-demos/knee-push-up-still.webp": "image/webp",
    "exercise-demos/incline-push-up-still.webp": "image/webp",
    "exercise-demos/negative-pull-up-still.webp": "image/webp",
    "exercise-demos/standing-machine-calf-raise-still.webp": "image/webp",
    "exercise-demos/single-leg-calf-raise-still.webp": "image/webp",
    "exercise-demos/kneeling-band-lat-pulldown-still.webp": "image/webp",
    "exercise-demos/low-platform-step-up-still.webp": "image/webp",
    "exercise-demos/forward-step-down-heel-tap-still.webp": "image/webp",
    "exercise-demos/single-leg-glute-bridge-still.webp": "image/webp",
    "exercise-demos/glute-bridge-march-still.webp": "image/webp",
    "exercise-demos/single-leg-romanian-deadlift-still.webp": "image/webp",
    "exercise-demos/barbell-hip-thrust-still.webp": "image/webp",
    "exercise-demos/prone-ywt-raises-still.webp": "image/webp",
    "exercise-demos/dead-bug-still.webp": "image/webp",
    "exercise-demos/lying-leg-raise-still.webp": "image/webp",
    "exercise-demos/hanging-knee-raise-still.webp": "image/webp",
    "exercise-demos/hanging-leg-raise-still.webp": "image/webp",
    "exercise-demos/reverse-crunch-still.webp": "image/webp",
    "exercise-demos/hollow-body-hold-still.webp": "image/webp",
    "exercise-demos/ab-wheel-rollout-still.webp": "image/webp",
    "exercise-demos/reverse-snow-angel-still.webp": "image/webp",
    "exercise-demos/dumbbell-lateral-raise-still.webp": "image/webp",
    "exercise-demos/dumbbell-romanian-deadlift-still.webp": "image/webp",
    "exercise-demos/barbell-overhead-press-still.webp": "image/webp",
    "exercise-demos/barbell-romanian-deadlift-still.webp": "image/webp",
    "exercise-demos/conventional-deadlift-still.webp": "image/webp",
    "exercise-demos/kettlebell-swing-still.webp": "image/webp",
    "exercise-demos/seated-cable-row-still.webp": "image/webp",
    "exercise-demos/cable-lat-pulldown-still.webp": "image/webp",
    "exercise-demos/cable-pallof-press-still.webp": "image/webp",
    "exercise-demos/machine-back-extension-still.webp": "image/webp",
    "exercise-demos/machine-chest-press-still.webp": "image/webp",
    "exercise-demos/machine-leg-curl-still.webp": "image/webp",
    "exercise-demos/machine-leg-extension-still.webp": "image/webp",
    "exercise-demos/machine-leg-press-still.webp": "image/webp",
    "exercise-demos/bent-over-two-dumbbell-row-still.webp": "image/webp",
    "exercise-demos/single-arm-dumbbell-row-still.webp": "image/webp",
    "exercise-demos/bodyweight-squat-still.webp": "image/webp",
    "exercise-demos/high-bar-back-squat-still.webp": "image/webp",
    "exercise-demos/mountain-climbers-still.webp": "image/webp",
    "exercise-demos/pull-up-still.webp": "image/webp",
    "exercise-demos/chin-up-still.webp": "image/webp",
    "exercise-demos/parallel-bar-dips-still.webp": "image/webp",
    "exercise-demos/standard-skipping-still.webp": "image/webp",
    "exercise-demos/cycling-still.webp": "image/webp",
    "exercise-demos/scapular-pull-up-still.webp": "image/webp",
    "exercise-demos/inverted-row-still.webp": "image/webp",
    "exercise-demos/standing-anti-rotation-hold-still.webp": "image/webp",
    "exercise-demos/forearm-plank-still.webp": "image/webp",
    "exercise-demos/high-plank-still.webp": "image/webp",
    "exercise-demos/bodyweight-split-squat-still.webp": "image/webp",
    "exercise-demos/bodyweight-bulgarian-split-squat-still.webp": "image/webp",
    "exercise-demos/side-plank-still.webp": "image/webp",
    "exercise-demos/forward-lunge-still.webp": "image/webp",
    "exercise-demos/side-lunge-still.webp": "image/webp",
    "exercise-demos/reverse-lunge-still.webp": "image/webp",
    "exercise-demos/wall-sit-still.webp": "image/webp",
    "exercise-demos/dumbbell-goblet-squat-still.webp": "image/webp",
    "exercise-demos/dumbbell-biceps-curl-still.webp": "image/webp",
    "exercise-demos/bird-dog-still.webp": "image/webp",
    "animations/THIRD_PARTY_NOTICES.txt": "text/plain; charset=utf-8",
}
PUBLIC_ASSETS = {
    "/apple-touch-icon.png", "/icon.svg", "/icon-192.png", "/icon-512.png", "/icon-maskable-512.png",
    "/login-review.js", "/manifest.webmanifest", "/style.css",
}
HOST_PATTERN = re.compile(r"(?:[a-zA-Z0-9][a-zA-Z0-9.-]*|\[[0-9A-Fa-f:.]+\])(?::[0-9]{1,5})?")
MCP_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
SESSION_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
BEARER_PATTERN = re.compile(r"[A-Za-z0-9._~-]{32,1024}")
HEALTH_BATCH_PATH = "/api/v1/health/batches"
HEALTH_CAPABILITIES_PATH = "/api/v1/health/capabilities"
HEALTH_ENROLL_PATH = "/api/v1/health/enroll"
HEALTH_DATA_PATH = "/api/health-data"
HEALTH_COVERAGE_PATH = "/api/health-coverage"
HEALTH_READINGS_PATH = HEALTH_COVERAGE_PATH + "/readings"
HEALTH_DEVICES_PATH = "/api/health-devices"
HEALTH_DEVICE_REVOKE = re.compile(rf"{HEALTH_DEVICES_PATH}/({DEVICE_ID_PATTERN.pattern})/revoke")
HEALTH_DEVICE_REMOVE_READINGS = re.compile(rf"{HEALTH_DEVICES_PATH}/({DEVICE_ID_PATTERN.pattern})/remove-readings")
AGENT_CREDENTIALS_PATH = "/api/agent-credentials"
AGENT_ACTIVITY_PATH = f"{AGENT_CREDENTIALS_PATH}/activity"
AGENT_CREDENTIAL_REVOKE = re.compile(rf"{AGENT_CREDENTIALS_PATH}/({TOKEN_ID_PATTERN.pattern})/revoke")
ROUTINE_DRAFT_API = re.compile(r"/api/routine-drafts/([0-9a-f]{32})(?:/(apply|dismiss))?")
WORKOUT_SWAP_DRAFT_PATH = "/api/workout-swap-drafts"
WORKOUT_SWAP_DRAFT_API = re.compile(rf"{WORKOUT_SWAP_DRAFT_PATH}/([0-9a-f]{{32}})(?:/(apply|dismiss))?")
PROPOSAL_REVIEW_FRAGMENT = re.compile(r"#(?:routine-drafts|workout-swap-drafts)(?:/[0-9a-f]{32})?")
LOOPBACK_NAMES = ("localhost", "127.0.0.1", "::1")
SESSION_TTL = 14 * 24 * 60 * 60
LOGIN_WINDOW = 300
LOGIN_LIMIT = 12
SECURITY_HEADERS = (
    ("Content-Security-Policy", "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'self'"),
    ("X-Content-Type-Options", "nosniff"),
    # HTML POST forms send an opaque Origin under no-referrer.
    ("Referrer-Policy", "same-origin"),
)


class RequestError(Exception):
    def __init__(self, status, message, headers=()):
        super().__init__(message)
        self.status = status
        self.headers = headers


def canonical_origin(value):
    parsed = urlsplit(value)
    if (parsed.scheme not in ("http", "https") or not HOST_PATTERN.fullmatch(parsed.netloc)
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        raise ValueError("Expected an HTTP or HTTPS origin, with no path, query or fragment.")
    if parsed.port == 0:
        raise ValueError("Expected an origin with a valid port.")
    host = parsed.hostname.lower()
    authority = f"[{host}]" if ":" in host else host
    default_port = 443 if parsed.scheme == "https" else 80
    if parsed.port not in (None, default_port):
        authority = f"{authority}:{parsed.port}"
    return f"{parsed.scheme}://{authority}"


def agent_connection(settings):
    value = settings.get("FITNESSLOG_MCP_HTTP_ORIGIN")
    if not value:
        return None
    error = "FITNESSLOG_MCP_HTTP_ORIGIN must be an HTTPS or loopback HTTP origin."
    if not value.isascii() or any(ord(char) <= 32 or ord(char) == 127 or char in "?#" for char in value):
        raise ValueError(error)
    try:
        origin = canonical_origin(value)
    except ValueError:
        raise ValueError(error) from None
    parsed = urlsplit(origin)
    try:
        host_only = ip_address(parsed.hostname).is_loopback
    except ValueError:
        host = parsed.hostname
        if len(host) > 253 or not all(MCP_DNS_LABEL.fullmatch(label) for label in host.split(".")):
            raise ValueError(error) from None
        host_only = host == "localhost"
    if not host_only and parsed.scheme != "https":
        raise ValueError(error)
    return {"endpoint": origin + "/mcp", "hostOnly": host_only}


def secret_from_file(path, label, minimum, pattern=None):
    try:
        with Path(path).open("rb") as source:
            data = source.read(1027)
        if data.endswith(b"\n"):
            data = data[:-1].removesuffix(b"\r")
        cleartext = data.decode("utf-8")
        if (len(cleartext) < minimum or len(data) > 1024
                or any(char in cleartext for char in "\x00\r\n")
                or pattern is not None and not pattern.fullmatch(cleartext)):
            raise ValueError()
    except (OSError, ValueError):
        token_format = " URL-safe ASCII" if pattern is not None else " UTF-8"
        raise ValueError(
            f"{label} must be a readable file with a single{token_format} value of at least {minimum} characters."
        ) from None
    return hashlib.sha256(data).digest()


def reject_duplicate_fields(items):
    values = {}
    for key, value in items:
        if key in values:
            raise ValueError("JSON request contains a duplicate field.")
        values[key] = value
    return values


def request_body(environ, content_type, maximum):
    if environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower() != content_type:
        raise RequestError(415, "Unsupported request content type.")
    length = environ.get("CONTENT_LENGTH", "")
    if environ.get("HTTP_TRANSFER_ENCODING") or not re.fullmatch(r"[0-9]{1,10}", length):
        raise RequestError(400, "A Content-Length is required.")
    size = int(length)
    if size > maximum:
        raise RequestError(413, "Request exceeds the size limit.")
    payload = environ["wsgi.input"].read(size)
    if len(payload) != size:
        raise RequestError(400, "Request body was incomplete.")
    return payload.decode("utf-8")


def request_json(environ, maximum=MAX_BODY):
    payload = request_body(environ, "application/json", maximum)
    return json.loads(payload, parse_constant=reject_constant, object_pairs_hook=reject_duplicate_fields)


def health_provider(environ):
    payload = request_json(environ, 256)
    if not isinstance(payload, dict) or set(payload) != {"provider"}:
        raise RequestError(400, "Send a health provider.")
    provider = payload["provider"]
    if not isinstance(provider, str) or provider not in PROVIDERS:
        raise RequestError(400, "Choose a supported health provider.")
    return provider


def response(status, content_type, body=b"", headers=(), *, cache="no-store"):
    return status, headers + SECURITY_HEADERS + (
        ("Content-Type", content_type),
        ("Content-Length", str(len(body))),
        ("Cache-Control", cache),
    ), body


def json_response(status, value, headers=()):
    encoded = json.dumps(value, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return response(status, "application/json; charset=utf-8", encoded, headers)


def redirect(location, cookie=None):
    headers = (("Location", location),)
    if cookie is not None:
        headers += (("Set-Cookie", cookie),)
    return response(303, "text/plain; charset=utf-8", headers=headers)


def accepts_gzip(header):
    encodings = {}
    for item in header.split(","):
        coding, separator, parameter = item.strip().partition(";")
        key, equals, value = parameter.strip().partition("=")
        try:
            quality = float(value) if separator and key.lower() == "q" and equals else (0 if separator else 1)
        except ValueError:
            quality = 0
        encodings[coding.lower().strip()] = quality
    return 0 < encodings.get("gzip", encodings.get("*", 0)) <= 1


@lru_cache(maxsize=24)
def static_representation(file, version, compressed):
    data = file.read_bytes()
    if compressed:
        data = gzip.compress(data, compresslevel=6, mtime=0)
    return data, f'"{hashlib.sha256(data).hexdigest()}"'


def compressed_asset_response(environ, path, content_type):
    compressed = accepts_gzip(environ.get("HTTP_ACCEPT_ENCODING", ""))
    details = path.stat()
    content, tag = static_representation(path, (details.st_mtime_ns, details.st_size), compressed)
    headers = (("Vary", "Accept-Encoding"), ("ETag", tag))
    cache = "private, no-cache"
    requested = [item.strip().removeprefix("W/") for item in environ.get("HTTP_IF_NONE_MATCH", "").split(",")]
    if tag in requested or "*" in requested:
        return 304, headers + SECURITY_HEADERS + (("Cache-Control", cache),), b""
    if compressed:
        headers += (("Content-Encoding", "gzip"),)
    return response(200, content_type, content, headers, cache=cache)


@lru_cache(maxsize=len(STATIC_ASSETS))
def packaged_media_digest(path, version):
    # A worker update walks the whole media pack in order. Keep a complete pass warm.
    return hashlib.sha256(path.read_bytes()).digest()


WEB_RELEASE_META = b'<meta name="fitness-log-web-release" content="">'


@lru_cache(maxsize=1)
def web_release():
    """Fingerprint the browser files in the release loaded by this server process."""
    digest = hashlib.sha256()
    for name in sorted(STATIC_ASSETS):
        path = APP / name
        if path.is_file() and not path.is_symlink() and not path.parent.is_symlink():
            digest.update(name.encode("ascii") + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def versioned_index(data):
    marker = WEB_RELEASE_META.replace(b'content=""', b'content="' + web_release().encode("ascii") + b'"')
    return data.replace(WEB_RELEASE_META, marker, 1)


def offline_clip_models(index, media):
    try:
        models = json.loads(index)
    except ValueError:
        return {}
    paths = {name for name, _, _ in media if name.endswith(".glb")}
    if not isinstance(models, dict) or any(
        not EXERCISE_PATTERN.fullmatch(clip) or not isinstance(path, str) or path not in paths
        for clip, path in models.items()
    ):
        return {}
    return models if set(models.values()) == paths else {}


def packaged_detailed_demo_ids(app_directory):
    animations = app_directory / "animations"
    viewer = animations / "viewer.js"
    if animations.is_symlink() or viewer.is_symlink() or not viewer.is_file():
        return set()

    try:
        model_index = json.loads((app_directory / DETAILED_DEMO_MODELS).read_bytes())
        aliases = json.loads((app_directory / DETAILED_DEMO_ALIASES).read_bytes())
    except (OSError, ValueError):
        return set()
    if not isinstance(model_index, dict) or not isinstance(aliases, dict):
        return set()

    available = set()
    for clip, name in model_index.items():
        if not isinstance(name, str) or STATIC_ASSETS.get(name) != "model/gltf-binary":
            continue
        file = app_directory / name
        if not file.is_symlink() and file.is_file():
            available.add(clip)
    return available | {alias for alias, clip in aliases.items() if isinstance(clip, str) and clip in available}


def offline_worker_script():
    # Hash only packaged files. The browser checks the expected decoded bytes of each optional model.
    digest = hashlib.sha256()
    worker = None
    media = []
    media_complete = True
    clip_index = b"{}"
    for name, content_type in sorted(STATIC_ASSETS.items()):
        simple_asset = (("/" not in name and Path(name).suffix in (".js", ".css", ".html", ".svg", ".webmanifest"))
                        or name in ("data/exercise-relations.json", DETAILED_DEMO_MODELS))
        optional_media = name == "animations/viewer.js" or content_type == "model/gltf-binary"
        if not simple_asset and not name.endswith("-still.webp") and not optional_media:
            continue
        path = APP / name
        if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
            if optional_media:
                media_complete = False
            continue
        if optional_media:
            info = path.stat()
            checksum = packaged_media_digest(path, (info.st_mtime_ns, info.st_size))
            media.append([name, info.st_size, checksum.hex()])
        else:
            data = path.read_bytes()
            checksum = hashlib.sha256(data).digest()
            if name == "offline-worker.js":
                worker = data
            elif name == DETAILED_DEMO_MODELS:
                clip_index = data
        digest.update(name.encode("ascii") + b"\0" + checksum)
    if worker is None:
        raise FileNotFoundError("Offline worker is missing.")
    versioned = worker.replace(b'CACHE_PREFIX + "v1"', b'CACHE_PREFIX + "' + digest.hexdigest().encode("ascii") + b'"', 1)
    media = media if media_complete else []
    manifest = json.dumps(media, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    clip_models = json.dumps(offline_clip_models(clip_index, media), separators=(",", ":"), ensure_ascii=True).encode("ascii")
    media_version = hashlib.sha256(manifest).hexdigest().encode("ascii") if media else b""
    versioned = versioned.replace(b'const MEDIA_VERSION = "";', b'const MEDIA_VERSION = "' + media_version + b'";', 1)
    versioned = versioned.replace(b"const MEDIA_MANIFEST = [];", b"const MEDIA_MANIFEST = " + manifest + b";", 1)
    return versioned.replace(b"const MEDIA_CLIP_MODELS = {};", b"const MEDIA_CLIP_MODELS = " + clip_models + b";", 1)


def login_page(status=200, error="", headers=(), *, review=""):
    # The message is fixed application copy and review has passed PROPOSAL_REVIEW_FRAGMENT.
    message = f'<p class="status error" role="alert" id="login-error">{error}</p>' if error else ""
    description = ' aria-describedby="login-error"' if error else ""
    review_attributes = f' value="{review}"' if review else " disabled"
    page = f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#173d35">
<meta name="apple-mobile-web-app-capable" content="yes">
<title>Sign in to Fitness Log</title>
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="stylesheet" href="/style.css">
<script defer src="/login-review.js"></script></head>
<body>
<header class="top">
  <div class="shell masthead">
    <span class="brand-mark" aria-hidden="true"><i></i><i></i><i></i></span>
    <span class="brand">Fitness Log</span>
  </div>
</header>
<main class="shell login-shell">
<section class="card login-card" aria-labelledby="login-title">
<h1 id="login-title">Sign in</h1>
{message}
<form action="/login" method="post">
<input id="login-review" type="hidden" name="review"{review_attributes}>
<label for="password">Owner password</label>
<input id="password" type="password" name="password" autocomplete="current-password" maxlength="1024" required{description}>
<button type="submit" class="button primary">Sign in</button>
</form></section></main></body></html>"""
    return response(status, "text/html; charset=utf-8", page.encode("utf-8"), headers)


def only(method, *allowed):
    if method not in allowed:
        raise RequestError(405, "Method not allowed.", (("Allow", ", ".join(allowed)),))


class PortableApp:
    browser_agent_issuance = True

    def __init__(self, settings):
        self.origin = canonical_origin(settings["FITNESSLOG_ORIGIN"]) if settings.get("FITNESSLOG_ORIGIN") else None
        if self.origin and urlsplit(self.origin).scheme != "https":
            raise ValueError("FITNESSLOG_ORIGIN must use HTTPS. For loopback HTTP, leave it unset.")
        self.agent_connection = agent_connection(settings)
        self.zone = ZoneInfo(settings.get("FITNESSLOG_TIMEZONE", "UTC"))
        self.units = settings.get("FITNESSLOG_UNITS", "metric")
        if self.units not in ("metric", "imperial"):
            raise ValueError("FITNESSLOG_UNITS must be metric or imperial.")
        self.password = secret_from_file(
            settings.get("FITNESSLOG_PASSWORD_FILE", "/run/secrets/fitnesslog_password"), "Owner password", 12
        )
        self.health_token = None
        if token_file := settings.get("FITNESSLOG_HEALTH_TOKEN_FILE"):
            self.health_token = secret_from_file(token_file, "Health sync token", 32, BEARER_PATTERN)
            if hmac.compare_digest(self.health_token, self.password):
                raise ValueError("The Health sync token must differ from the owner password.")
        self.cookie_name = "__Host-fitness_session" if self.origin else "fitness_session"
        database = Path(settings.get("FITNESSLOG_DB", "/data/fitness.sqlite3"))
        self.store = LogStore(database)
        self.routines = RoutineStore(database)
        self.preferences = PreferencesStore(self.store.connect)
        self.active_workout = ActiveWorkoutStore(self.store.connect, self.zone)
        self.equipment_profiles = EquipmentProfilesStore(self.store.connect)
        catalog = APP / "data/catalog.json"
        self.agents = AgentAPI(self.store, self.routines, self.zone, catalog,
                               equipment_profiles=self.equipment_profiles, active_workout=self.active_workout,
                               detailed_demo_ids=packaged_detailed_demo_ids(APP))
        self.exercise_favorites = ExerciseFavoritesStore(
            self.store.connect, read_plan=self.routines.read_in_transaction,
            catalog=self.agents.catalog, redirects=self.agents.redirects,
        )
        self.offline_workouts = OfflineWorkoutStore(
            self.store.connect, self.zone, self.units, read_plan=self.routines.read_in_transaction,
            swap_exercises=read_swap_exercises(catalog, self.agents.catalog, self.agents.redirects),
            read_favorite_ids=self.exercise_favorites.read_ids,
        )
        self.owner_sets = OwnerSetStore(
            self.store.connect, self.routines.read_in_transaction, lambda: self.offline_workouts.clock(), self.zone,
        )
        self.agents.workout_swap_drafts = WorkoutSwapDraftStore(
            self.store, self.routines, self.offline_workouts, self.zone,
            exercise_names={**self.agents.legacy_exercise_names, **self.agents.exercise_names},
        )
        self.supplementals = self.agents.supplementals
        self.health = HealthStore(self.store.connect, self.zone)
        with closing(self.store.connect()) as connection, connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS web_sessions (
                    token_digest BLOB PRIMARY KEY NOT NULL,
                    expires_at INTEGER NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS web_failed_logins (
                    client TEXT PRIMARY KEY NOT NULL,
                    attempts INTEGER NOT NULL,
                    started_at INTEGER NOT NULL
                )
            """)

    def request_origin(self, environ):
        host = environ.get("HTTP_HOST", "")
        if not HOST_PATTERN.fullmatch(host):
            raise RequestError(400, "An allowed Host header is required.")
        try:
            if self.origin:
                configured_host = canonical_origin(f"https://{host}")
                if configured_host == self.origin:
                    return self.origin
            else:
                requested = canonical_origin(f"http://{host}")
                if urlsplit(requested).hostname in LOOPBACK_NAMES:
                    return requested
        except ValueError:
            raise RequestError(400, "Invalid Host header.") from None
        raise RequestError(403, "Use the configured Fitness Log origin.")

    @staticmethod
    def verify_origin(environ, origin, required=False):
        sent = environ.get("HTTP_ORIGIN")
        site = environ.get("HTTP_SEC_FETCH_SITE")
        if ((sent != origin and (sent is not None or required))
                or site not in (None, "same-origin", "none")):
            raise RequestError(403, "The request must come from this Fitness Log site.")

    def token_digest(self, token):
        return hmac.digest(self.password, token.encode("ascii"), "sha256")

    def scoped_cookie_name(self, origin):
        # Host-only cookies already separate hostnames, and the cookie families separate schemes.
        # The effective port is the remaining part of the origin browsers do not scope cookies by.
        port = urlsplit(origin).port or (443 if self.origin else 80)
        return f"{self.cookie_name}-{port}"

    @staticmethod
    def cookie_values(environ, name):
        values = []
        for field in environ.get("HTTP_COOKIE", "").split(";"):
            key, _, value = field.strip().partition("=")
            if key == name:
                values.append(value)
        return values

    def session_token(self, environ, origin):
        scoped = self.cookie_values(environ, self.scoped_cookie_name(origin))
        values = scoped or self.cookie_values(environ, self.cookie_name)
        token = values[0] if len(values) == 1 and SESSION_PATTERN.fullmatch(values[0]) else None
        return token, not scoped

    def session_digest(self, environ):
        token, _ = self.session_token(environ, self.request_origin(environ))
        return self.token_digest(token) if token is not None else None

    def has_session(self, digest):
        if digest is None:
            return False
        with closing(self.store.connect()) as connection:
            return self.has_session_in_transaction(connection, digest, int(time.time()))

    @staticmethod
    def has_session_in_transaction(connection, digest, now):
        return connection.execute(
            "SELECT 1 FROM web_sessions WHERE token_digest = ? AND expires_at > ?",
            (digest, now),
        ).fetchone() is not None

    def cookie(self, origin, token, lifetime):
        secure = "; Secure" if self.origin else ""
        return f"{self.scoped_cookie_name(origin)}={token}; Path=/; Max-Age={lifetime}; HttpOnly; SameSite=Strict{secure}"

    def legacy_session_cookie(self, origin, token, digest):
        with closing(self.store.connect()) as connection:
            row = connection.execute("SELECT expires_at FROM web_sessions WHERE token_digest = ?", (digest,)).fetchone()
        if row and (lifetime := row[0] - int(time.time())) > 0:
            # Keep the existing authenticated token and deadline so open client drafts keep their scope.
            return self.cookie(origin, token, lifetime)
        return None

    def verify_owner_password(self, connection, environ, password, now):
        submitted = hashlib.sha256(password.encode("utf-8")).digest()
        client = environ.get("REMOTE_ADDR", "unknown")[:64]
        connection.execute("DELETE FROM web_failed_logins WHERE started_at <= ?", (now - LOGIN_WINDOW,))
        failed = connection.execute(
            "SELECT attempts, started_at FROM web_failed_logins WHERE client = ?", (client,),
        ).fetchone()
        if failed and failed[0] >= LOGIN_LIMIT:
            wait = failed[1] + LOGIN_WINDOW - now
            return RequestError(429, "Too many sign-in attempts. Try again shortly.", (("Retry-After", str(wait)),))
        if not hmac.compare_digest(submitted, self.password):
            connection.execute("""
                INSERT INTO web_failed_logins (client, attempts, started_at) VALUES (?, 1, ?)
                ON CONFLICT(client) DO UPDATE SET attempts = attempts + 1
            """, (client, now))
            return RequestError(401, "The owner password is incorrect.")
        connection.execute("DELETE FROM web_failed_logins WHERE client = ?", (client,))
        return None

    def login(self, environ, origin, method):
        only(method, "GET", "HEAD", "POST")
        if method != "POST":
            if self.has_session(self.session_digest(environ)):
                return redirect("/")
            return login_page()
        self.verify_origin(environ, origin, required=True)
        body = request_body(environ, "application/x-www-form-urlencoded", 4096)
        fields = parse_qs(body, keep_blank_values=True, strict_parsing=True, errors="strict", max_num_fields=2)
        if ("password" not in fields or set(fields) - {"password", "review"}
                or any(len(values) != 1 for values in fields.values())):
            raise RequestError(400, "Send the owner password from the sign-in form.")
        review = fields["review"][0] if "review" in fields else ""
        if "review" in fields and not PROPOSAL_REVIEW_FRAGMENT.fullmatch(review):
            raise RequestError(400, "Use a Fitness Log proposal review target.")
        with closing(self.store.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            now = int(time.time())
            failure = self.verify_owner_password(connection, environ, fields["password"][0], now)
            if failure is not None:
                return login_page(failure.status, str(failure), failure.headers, review=review)
            token = secrets.token_urlsafe(32)
            connection.execute("DELETE FROM web_sessions WHERE expires_at <= ?", (now,))
            connection.execute(
                "INSERT INTO web_sessions VALUES (?, ?)", (self.token_digest(token), now + SESSION_TTL),
            )
        return redirect(f"/{review}", self.cookie(origin, token, SESSION_TTL))

    def logout(self, environ, origin):
        self.verify_origin(environ, origin, required=True)
        values = self.cookie_values(environ, self.scoped_cookie_name(origin)) + self.cookie_values(environ, self.cookie_name)
        digests = {self.token_digest(value) for value in values if SESSION_PATTERN.fullmatch(value)}
        if digests:
            with closing(self.store.connect()) as connection, connection:
                connection.executemany("DELETE FROM web_sessions WHERE token_digest = ?", ((digest,) for digest in digests))
        # The legacy cookie is shared with other ports. Retire only rows in this database and expire the scoped cookie.
        return redirect("/login", self.cookie(origin, "", 0))

    def sync_health(self, environ, origin):
        if self.health_token is None:
            raise RequestError(404, "Automatic Health sync is disabled.")
        self.verify_origin(environ, origin)
        if environ.get("HTTP_ORIGIN") is not None or environ.get("HTTP_SEC_FETCH_SITE") is not None:
            raise RequestError(403, "Use a native bridge for automatic Health sync.")
        scheme, _, token = environ.get("HTTP_AUTHORIZATION", "").partition(" ")
        if scheme.lower() != "bearer" or not BEARER_PATTERN.fullmatch(token) or not hmac.compare_digest(
            self.health_token, hashlib.sha256(token.encode("ascii")).digest(),
        ):
            raise RequestError(401, "Health sync needs a valid device token.", (("WWW-Authenticate", "Bearer"),))
        today = datetime.now(self.zone).date()
        totals = clean_health_days(request_json(environ, MAX_HEALTH_BODY), today)
        return json_response(200, self.store.sync_health(totals))

    def require_native_health_request(self, environ, method, allowed_method):
        only(method, allowed_method)
        if self.origin is None:
            raise RequestError(403, "Configure an HTTPS Fitness Log origin for native health sync.")
        if environ.get("HTTP_ORIGIN") is not None or environ.get("HTTP_SEC_FETCH_SITE") is not None:
            raise RequestError(403, "Use a native bridge for automatic Health sync.")
        query_values(environ.get("QUERY_STRING", ""), set())

    def health_device_bearer(self, environ):
        scheme, _, token = environ.get("HTTP_AUTHORIZATION", "").partition(" ")
        auth_headers = (("WWW-Authenticate", "Bearer"),)
        if scheme.lower() != "bearer":
            raise RequestError(401, "Health sync needs a valid device bearer.", auth_headers)
        try:
            self.health.require_ingest_bearer(token)
        except HealthAuthError as error:
            raise RequestError(401, str(error), auth_headers) from None
        return token

    def health_capabilities(self, environ, method):
        self.require_native_health_request(environ, method, "GET")
        self.health_device_bearer(environ)
        return json_response(200, {"sleepStages": True, "micronutrients": True, "expandedMicronutrients": True,
                                   "hrvRmssd": True, "recordedTotalEnergy": True, "reportingTimezone": self.zone.key})

    def ingest_health_batch(self, environ, method):
        self.require_native_health_request(environ, method, "POST")
        token = self.health_device_bearer(environ)
        try:
            result = self.health.ingest(token, environ.get("HTTP_IDEMPOTENCY_KEY"), request_json(environ, MAX_HEALTH_BODY))
        except HealthAuthError as error:
            raise RequestError(401, str(error), (("WWW-Authenticate", "Bearer"),)) from None
        except HealthConflict as error:
            return json_response(409, {"error": str(error), "expectedSequence": error.expected_sequence})
        except HealthReportingTimezoneChanged as error:
            return json_response(400, {
                "error": str(error), "code": "health_reporting_timezone_changed",
                "reportingTimezone": error.reporting_timezone, "expectedSequence": error.expected_sequence,
            })
        return json_response(200, {field: result[field] for field in ("sequence", "lastSync", "daysUpdated")})

    def enroll_health_device(self, environ, method):
        self.require_native_health_request(environ, method, "POST")
        scheme, _, code = environ.get("HTTP_AUTHORIZATION", "").partition(" ")
        auth_headers = (("WWW-Authenticate", "Bearer"),)
        if scheme.lower() != "bearer" or not ENROLLMENT_CODE_PATTERN.fullmatch(code):
            raise RequestError(401, ENROLLMENT_ERROR, auth_headers)
        provider = health_provider(environ)
        try:
            credential = self.health.redeem_enrollment(provider, code)
        except HealthAuthError as error:
            raise RequestError(401, str(error), auth_headers) from None
        return json_response(201, {
            "provider": provider, "deviceId": credential.device_id, "token": credential.token, "timezone": self.zone.key,
        })

    def owner_health_devices(self, environ, origin, path, method):
        query_values(environ.get("QUERY_STRING", ""), set())
        if path == HEALTH_DEVICES_PATH:
            only(method, "GET", "HEAD", "POST")
            self.verify_origin(environ, origin, required=method == "POST")
            if method != "POST":
                return json_response(200, {"enabled": self.origin is not None, "devices": self.health.list_devices()})
            if self.origin is None:
                raise RequestError(403, "Configure an HTTPS Fitness Log origin to create a pairing code.")
            enrollment = self.health.issue_enrollment(health_provider(environ))
            return json_response(201, {
                "provider": enrollment.provider, "expiresAt": enrollment.expires_at, "code": enrollment.code,
            })
        if removal := HEALTH_DEVICE_REMOVE_READINGS.fullmatch(path):
            return self.owner_remove_health_readings(environ, origin, method, removal[1])
        action = HEALTH_DEVICE_REVOKE.fullmatch(path)
        if action is None:
            raise RequestError(404, "Unknown health device endpoint.")
        only(method, "POST")
        self.verify_origin(environ, origin, required=True)
        if environ.get("CONTENT_LENGTH", "") not in ("", "0") or environ.get("HTTP_TRANSFER_ENCODING"):
            raise RequestError(400, "The revoke request does not accept a body.")
        if not self.health.revoke_device(action[1], allow_already_revoked=True):
            raise RequestError(404, "Health device not found.")
        return json_response(200, {"revoked": True})

    def owner_remove_health_readings(self, environ, origin, method, device_id):
        only(method, "GET", "HEAD", "POST")
        self.verify_origin(environ, origin, required=method == "POST")
        require_owner = self.workout_owner(environ)
        if method == "POST":
            payload = request_json(environ, 256)
            if not isinstance(payload, dict) or payload.keys() != {"deviceSuffix"} or payload["deviceSuffix"] != device_id[-6:]:
                raise RequestError(400, "Enter the six characters shown for this device to confirm removal.")
            operation = self.health.remove_readings
        else:
            operation = self.health.preview_readings_removal
        try:
            result = operation(device_id, require_owner=require_owner)
        except ValueError as error:
            raise RequestError(409, str(error)) from None
        if result is None:
            raise RequestError(404, "Health device not found.")
        return json_response(200, result)

    def owner_agent_credentials(self, environ, origin, path, method):
        query = environ.get("QUERY_STRING", "")
        if path == AGENT_ACTIVITY_PATH:
            only(method, "GET", "HEAD")
            self.verify_origin(environ, origin)
            return json_response(200, self.agents.owner_activity(query))

        query_values(query, set())
        tokens = self.agents.tokens
        if path == AGENT_CREDENTIALS_PATH:
            only(method, "GET", "HEAD", "POST")
            self.verify_origin(environ, origin, required=method == "POST")
            if method != "POST":
                result = {"credentials": tokens.list(), "scopes": SCOPES, "canIssue": self.browser_agent_issuance}
                if self.agent_connection:
                    result["connection"] = self.agent_connection
                return json_response(200, result)
            if not self.browser_agent_issuance:
                raise RequestError(403, "Create agent credentials from the server console for this installation.")
            payload = request_json(environ, 4096)
            fields = {"label", "scopes", "days", "password", "requestId"}
            if not isinstance(payload, dict) or payload.keys() != fields or not isinstance(payload["password"], str):
                raise RequestError(400, "Supply the label, scopes, lifetime, owner password, and request ID.")
            try:
                token, row = tokens.new_credential(payload["label"], payload["scopes"], payload["days"], payload["requestId"])
            except ValueError as error:
                raise RequestError(400, str(error)) from None
            with closing(self.store.connect()) as connection, connection:
                connection.execute("BEGIN IMMEDIATE")
                now = int(time.time())
                if not self.has_session_in_transaction(connection, self.session_digest(environ), now):
                    raise RequestError(401, "Sign in to Fitness Log.")
                failure = self.verify_owner_password(connection, environ, payload["password"], now)
                if failure is None:
                    credential = tokens.insert_credential(connection, token, row)
            if failure is not None:
                raise failure
            if credential is None:
                raise RequestError(409, "A credential already used that request ID. Refresh and revoke it if you no longer have its token.")
            return json_response(201, {"credential": credential, "token": token})

        action = AGENT_CREDENTIAL_REVOKE.fullmatch(path)
        if action is None:
            raise RequestError(404, "Unknown agent credential endpoint.")
        only(method, "POST")
        self.verify_origin(environ, origin, required=True)
        if environ.get("CONTENT_LENGTH", "") not in ("", "0") or environ.get("HTTP_TRANSFER_ENCODING"):
            raise RequestError(400, "The revoke request does not accept a body.")
        with closing(self.store.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if not self.has_session_in_transaction(connection, self.session_digest(environ), int(time.time())):
                raise RequestError(401, "Sign in to Fitness Log.")
            if not tokens.revoke_in_transaction(connection, action[1]):
                raise RequestError(404, "Agent credential not found.")
        return json_response(200, {"revoked": True})

    def owner_health_data(self, environ, origin, method):
        only(method, "GET", "HEAD")
        self.verify_origin(environ, origin)
        args = query_values(environ.get("QUERY_STRING", ""), {"start", "end", "preferProvider", "preferDevice", "device"})
        start, end = args.get("start", ""), args.get("end", "")
        if not DATE_PATTERN.fullmatch(start) or not DATE_PATTERN.fullmatch(end):
            raise RequestError(400, "Send start and end reporting dates in YYYY-MM-DD format.")
        provider = args.get("preferProvider")
        preferred_device, device = args.get("preferDevice"), args.get("device")
        if provider is not None and provider not in PROVIDERS:
            raise RequestError(400, "Choose a supported preferred provider.")
        if any(value is not None and not DEVICE_ID_PATTERN.fullmatch(value) for value in (preferred_device, device)):
            raise RequestError(400, "Choose a valid health device ID.")
        try:
            result = self.health.read_daily(
                date.fromisoformat(start), date.fromisoformat(end),
                preferred_providers=(provider,) if provider else (),
                preferred_devices=(preferred_device,) if preferred_device else (),
                device_id=device,
            )
        except ValueError:
            raise RequestError(400, "Send valid reporting dates in an inclusive window of at most 366 days.") from None
        return json_response(200, result)

    def owner_health_coverage(self, environ, origin, method):
        only(method, "GET", "HEAD")
        self.verify_origin(environ, origin)
        options = query_values(environ.get("QUERY_STRING", ""), {"deviceId"})
        if "deviceId" not in options:
            periods = journal_coverage(self.store.read()["records"])
            return json_response(200, {"source": "journal", "deviceId": None,
                                       "reportingTimezone": self.zone.key, "periods": periods})
        device_id = options["deviceId"]
        if not DEVICE_ID_PATTERN.fullmatch(device_id):
            raise RequestError(400, "Use a valid paired health device ID.")
        coverage = self.health.device_coverage(device_id)
        if coverage is None:
            raise RequestError(404, "Health device not found.")
        return json_response(200, coverage)

    def owner_health_readings(self, environ, origin, method):
        only(method, "GET", "HEAD")
        self.verify_origin(environ, origin)
        options = query_values(environ.get("QUERY_STRING", ""), {"metric", "deviceId", "timezone", "before", "through"})
        metric = options.get("metric")
        if metric not in HEALTH_HISTORY_METRICS:
            raise RequestError(400, "Choose a supported health data type.")
        if "before" in options and "through" in options:
            raise RequestError(400, "Use a page cursor or a date to jump to.")
        dates = {name: options[name] for name in ("before", "through") if name in options}
        try:
            for value in dates.values():
                if not DATE_PATTERN.fullmatch(value):
                    raise ValueError
                date.fromisoformat(value)
        except ValueError:
            raise RequestError(400, "Use a valid reporting date in YYYY-MM-DD format.") from None
        if "deviceId" not in options:
            if "timezone" in options:
                raise RequestError(400, "Choose a paired device to browse a collection time zone.")
            return json_response(200, journal_readings(self.store.read()["records"], metric, **dates))
        device_id = options["deviceId"]
        zone = options.get("timezone", "")
        if not DEVICE_ID_PATTERN.fullmatch(device_id):
            raise RequestError(400, "Use a valid paired health device ID.")
        try:
            ZoneInfo(zone)
        except (ValueError, ZoneInfoNotFoundError):
            raise RequestError(400, "Choose a valid reporting time zone for this device.") from None
        page = self.health.device_readings(device_id, zone, metric, **dates)
        if page is None:
            raise RequestError(404, "Health device not found.")
        return json_response(200, page)

    def config(self):
        return {
            "mode": "shared",
            "timezone": self.zone.key,
            "units": self.units,
            "webRelease": web_release(),
            "features": {"healthSync": self.health_token is not None, "logout": True,
                         "routines": True, "routineDrafts": True, "supplementalWorkouts": True,
                         "activeWorkout": True, "workoutDuration": True, "workoutDurationEditing": True,
                         "workoutSwapDrafts": True, "dayJournalWrites": True,
                         "ownerSetWrites": True, "exerciseFavorites": True},
        }

    def routine_draft_scope(self, environ, origin, connection=None):
        # A restore rotates the epoch. A second owner login also gets a different scope.
        if connection is None:
            with closing(self.store.connect()) as connection:
                return self.routine_draft_scope(environ, origin, connection)
        installation, epoch = connection.execute("""
            SELECT identifier, epoch FROM offline_installation
            JOIN offline_write_state USING (id) WHERE id = 1
        """).fetchone()
        session = self.session_digest(environ)
        if not isinstance(session, bytes):
            session = b"authenticated-gateway-owner"
        parts = (b"routine-plan-draft-v1", origin.encode("ascii"), installation.encode("ascii"), epoch.encode("ascii"), session)
        return hashlib.sha256(b"\0".join(parts)).hexdigest()

    def owner_routine_drafts(self, environ, origin, path, method):
        query = environ.get("QUERY_STRING", "")
        if path == "/api/routine-drafts":
            only(method, "GET", "HEAD")
            self.verify_origin(environ, origin)
            args = query_values(query, {"offset", "limit"})
            offset = query_int(args.get("offset", "0"), "offset", 99, 0)
            limit = query_int(args.get("limit", "20"), "limit", 50)
            return json_response(200, self.agents.drafts.pending(offset, limit))
        match = ROUTINE_DRAFT_API.fullmatch(path)
        if match is None:
            raise RequestError(404, "Unknown routine draft endpoint.")
        draft_id, action = match.groups()
        if action is None:
            only(method, "GET", "HEAD")
            self.verify_origin(environ, origin)
            query_values(query, set())
            return json_response(200, self.agents.drafts.review(draft_id))
        only(method, "POST")
        self.verify_origin(environ, origin, required=True)
        query_values(query, set())
        payload = request_json(environ, 1024)
        authorize = self.workout_owner(environ, allow_gateway=True)
        if action == "apply":
            if not isinstance(payload, dict) or set(payload) != {"revision"}:
                raise RequestError(400, "Send the revision shown with this proposal.")
            supports_set_targets = environ.get("HTTP_X_FITNESS_LOG_SET_TARGETS") == "1"
            data = self.agents.drafts.apply(draft_id, payload["revision"],
                                           supports_set_targets=supports_set_targets, authorize=authorize)
            if not supports_set_targets:
                data["plan"] = without_set_targets(data["plan"])
        else:
            if payload != {}:
                raise RequestError(400, "Send an empty object to dismiss this proposal.")
            data = {"draft": self.agents.drafts.dismiss(draft_id, authorize=authorize)}
        return json_response(200, data)

    def owner_workout_swap_drafts(self, environ, origin, path, method):
        drafts = self.agents.workout_swap_drafts
        query = environ.get("QUERY_STRING", "")
        if path == WORKOUT_SWAP_DRAFT_PATH:
            only(method, "GET", "HEAD")
            self.verify_origin(environ, origin)
            args = query_values(query, {"offset", "limit"})
            offset = query_int(args.get("offset", "0"), "offset", 99, 0)
            limit = query_int(args.get("limit", "20"), "limit", 50)
            return json_response(200, drafts.pending(offset, limit))
        match = WORKOUT_SWAP_DRAFT_API.fullmatch(path)
        if match is None:
            raise RequestError(404, "Unknown exercise swap proposal endpoint.")
        proposal_id, action = match.groups()
        query_values(query, set())
        if action is None:
            only(method, "GET", "HEAD")
            self.verify_origin(environ, origin)
            return json_response(200, drafts.review(proposal_id))
        only(method, "POST")
        self.verify_origin(environ, origin, required=True)
        if request_json(environ, 1024) != {}:
            raise RequestError(400, "Send an empty object to review this exercise swap proposal.")
        resolve = drafts.apply if action == "apply" else drafts.dismiss
        return json_response(200, resolve(proposal_id, authorize=self.workout_owner(environ)))

    def owner_log_scope(self, environ, origin, connection):
        session = self.session_digest(environ)
        if session is not None and not self.has_session_in_transaction(connection, session, int(time.time())):
            raise RequestError(401, "Sign in to Fitness Log.")
        return self.routine_draft_scope(environ, origin, connection)

    def read_owner_log(self, environ, origin):
        with closing(self.store.connect()) as connection, connection:
            connection.execute("BEGIN")
            scope = self.owner_log_scope(environ, origin, connection)
            return self.store.read_in_transaction(connection), scope

    def save_owner_set(self, environ, origin, method):
        only(method, "POST")
        self.verify_origin(environ, origin, required=True)
        query_values(environ.get("QUERY_STRING", ""), set())
        payload = request_json(environ, 8192)
        try:
            result, scope = self.owner_sets.save(payload, lambda connection: self.owner_log_scope(environ, origin, connection))
        except OwnerSetError as error:
            headers = ((WORKOUT_DRAFT_SCOPE_HEADER, error.scope),) if error.scope is not None else ()
            return json_response(error.status, {"code": error.code, "error": str(error)}, headers)
        except ValueError as error:
            raise RequestError(400, str(error)) from None
        return json_response(200, result, ((WORKOUT_DRAFT_SCOPE_HEADER, scope),))

    def write_owner_log(self, payload):
        result, _ = self._write_owner_log(payload, None, None)
        return result

    def _write_owner_log(self, payload, environ, origin, *, single_day=False, supports_notes=True,
                         supports_planned_set_numbers=True):
        if not isinstance(payload, dict):
            raise ValueError("Send a journal update.")
        expected_fields = {"draftScope"} if "draftScope" in payload else set()
        if single_day:
            if payload.keys() != expected_fields | {"date", "entry", "revision"}:
                raise ValueError("Send the reporting date, its entry or null, and a revision.")
            day, entry = payload["date"], payload["entry"]
            if not isinstance(day, str) or not DATE_PATTERN.fullmatch(day):
                raise ValueError("Use a valid reporting date in YYYY-MM-DD format.")
            date.fromisoformat(day)
            received = {} if entry is None else {day: entry}
        else:
            if "restoreRotationHistory" in payload and payload["restoreRotationHistory"] is True:
                expected_fields.add("restoreRotationHistory")
            if payload.keys() != expected_fields | {"records", "revision"}:
                raise ValueError("Send records and a revision.")
            received = payload["records"]
            day = None
        expected_scope = payload.get("draftScope")
        if "draftScope" in payload and (not isinstance(expected_scope, str)
                                        or not re.fullmatch(r"[a-f0-9]{64}", expected_scope)):
            raise ValueError("Invalid workout draft scope.")
        if expected_scope is not None and environ is None:
            raise ValueError("Workout draft scope requires an authenticated journal request.")
        revision = payload["revision"]
        if type(revision) is not int or revision < 0:
            raise ValueError("Invalid revision.")
        capabilities = {"supports_notes": supports_notes, "supports_planned_set_numbers": supports_planned_set_numbers}
        records = clean_records(received, portable=True, **capabilities)
        if single_day and received and not records:
            raise ValueError("Use null to clear a journal entry.")
        restore = payload.get("restoreRotationHistory", False)
        today = self.offline_workouts.today()
        with closing(self.store.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            scope = self.owner_log_scope(environ, origin, connection) if environ is not None else None
            if expected_scope is not None and not hmac.compare_digest(expected_scope, scope):
                raise RequestError(409, "The Fitness Log sign-in or restored server changed. The workout draft was not saved.",
                                   ((WORKOUT_DRAFT_SCOPE_HEADER, scope),))
            stored_revision, serialized = connection.execute("SELECT revision, records FROM fitness_log WHERE id = 1").fetchone()
            if revision != stored_revision:
                return None, scope
            previous = json.loads(serialized)
            if single_day:
                if day in records:
                    records = {**previous, day: records[day]}
                else:
                    records = previous.copy()
                    records.pop(day, None)
            if not (supports_notes and supports_planned_set_numbers):
                preserved = ((day, previous.get(day, {})),) if single_day else previous.items()
                for record_date, entry in preserved:
                    if stored_workouts := entry.get("workouts"):
                        proposed = records.get(record_date, {}).get("workouts", {})
                        try:
                            restored = preserve_workout_set_details(stored_workouts, proposed, **capabilities)
                        except WorkoutSetDetailsRequired as error:
                            raise RequestError(409, str(error), ((WORKOUT_DRAFT_SCOPE_HEADER, scope),)) from None
                        if restored:
                            records[record_date]["workouts"] = restored
            if additions := merge_history(previous, records):
                if not restore and additions.keys() != {today.isoformat()}:
                    raise RotationConflict("A rotation workout can only be completed on today's date.")
                plan = self.routines.read_in_transaction(connection)
                validate_completions(plan, previous, records, additions, today, restore=restore)
            return self.store.write_in_transaction(connection, records, revision, stored_revision, serialized), scope

    def workout_owner(self, environ, *, draft_scope_origin=None, allow_gateway=False):
        session = self.session_digest(environ)
        if session is None and not allow_gateway:
            raise RequestError(401, "Sign in to Fitness Log.")
        expected_scope = environ.get("HTTP_X_FITNESS_LOG_DRAFT_SCOPE") if draft_scope_origin is not None else None
        if expected_scope is not None and not re.fullmatch(r"[a-f0-9]{64}", expected_scope):
            raise RequestError(400, "Invalid workout timer scope.")

        def require_owner(connection):
            # Only callers that already accept an independently authenticated gateway can opt in.
            active = (self.has_session(None) if session is None
                      else self.has_session_in_transaction(connection, session, int(time.time())))
            if not active:
                raise RequestError(401, "Sign in to Fitness Log.")
            if expected_scope is not None and not hmac.compare_digest(
                    expected_scope, self.routine_draft_scope(environ, draft_scope_origin, connection)):
                raise RequestError(409, "The Fitness Log sign-in or restored server changed. The timer change was not saved.")

        return require_owner

    def owner_active_workout(self, environ, origin, method):
        only(method, "GET", "HEAD", "POST")
        self.verify_origin(environ, origin, required=method == "POST")
        require_owner = self.workout_owner(environ, draft_scope_origin=origin if method == "POST" else None)
        query = query_values(environ.get("QUERY_STRING", ""), {"date", "slot"} if method != "POST" else set())
        payload = request_json(environ, 512) if method == "POST" else None
        try:
            if method == "POST":
                data = self.active_workout.change(payload, require_owner)
            else:
                if query and query.keys() != {"date", "slot"}:
                    raise ValueError("Send both the workout date and slot, or omit both.")
                selection = workout_context(query["date"], query["slot"]) if query else None
                data = self.active_workout.read(selection, require_owner)
        except ClockConflict as error:
            raise RequestError(409, str(error)) from None
        except ValueError as error:
            raise RequestError(400, str(error)) from None
        return json_response(200, data)

    def owner_workout_duration_entries(self, environ, origin, method):
        only(method, "GET", "HEAD", "POST")
        self.verify_origin(environ, origin, required=method == "POST")
        require_owner = self.workout_owner(environ, draft_scope_origin=origin if method == "POST" else None)
        allowed = set() if method == "POST" else {"date", "before"}
        query = query_values(environ.get("QUERY_STRING", ""), allowed)
        payload = request_json(environ, 512) if method == "POST" else None
        try:
            if method == "POST":
                data = self.active_workout.change_duration_entry(payload, require_owner)
            else:
                before = query_int(query["before"], "before", MAX_REVISION) if "before" in query else None
                data = self.active_workout.duration_entries(query.get("date"), before, require_owner)
        except ClockConflict as error:
            raise RequestError(409, str(error)) from None
        except ValueError as error:
            raise RequestError(400, str(error)) from None
        return json_response(200, data)

    def api(self, environ, origin, path, method):
        if path == LOG_SET_PATH:
            return self.save_owner_set(environ, origin, method)
        if path == "/api/workout-duration-entries":
            return self.owner_workout_duration_entries(environ, origin, method)
        if path == "/api/active-workout":
            return self.owner_active_workout(environ, origin, method)
        if path == "/api/workout-duration":
            only(method, "GET", "HEAD")
            self.verify_origin(environ, origin)
            require_owner = self.workout_owner(environ)
            query = query_values(environ.get("QUERY_STRING", ""), {"week", "weeks"})
            try:
                duration = self.active_workout.duration(**query, require_owner=require_owner)
            except ValueError as error:
                raise RequestError(400, str(error)) from None
            return json_response(200, duration)
        if path == "/api/offline-workouts/day":
            only(method, "GET", "HEAD")
            self.verify_origin(environ, origin)
            query = query_values(environ.get("QUERY_STRING", ""), {"date"})
            try:
                current = self.offline_workouts.review_day(
                    query.get("date"), self.workout_owner(environ),
                    supports_sides=environ.get("HTTP_X_FITNESS_LOG_SET_SIDES") == "1",
                    supports_notes=environ.get("HTTP_X_FITNESS_LOG_SET_NOTES") == "1",
                    supports_planned_set_numbers=environ.get("HTTP_X_FITNESS_LOG_PLANNED_SET_NUMBERS") == "1",
                )
            except ValueError as error:
                raise RequestError(400, str(error)) from None
            return json_response(200, current)
        if path == "/api/offline-workouts":
            only(method, "GET", "HEAD", "PUT")
            self.verify_origin(environ, origin, required=method == "PUT")
            supports_sides = environ.get("HTTP_X_FITNESS_LOG_SET_SIDES") == "1"
            supports_notes = environ.get("HTTP_X_FITNESS_LOG_SET_NOTES") == "1"
            supports_planned_set_numbers = environ.get("HTTP_X_FITNESS_LOG_PLANNED_SET_NUMBERS") == "1"
            query = environ.get("QUERY_STRING", "")
            if method == "PUT":
                query_values(query, set())
                data = self.offline_workouts.apply(request_json(environ, 2 * 1024 * 1024),
                                                   supports_sides=supports_sides, supports_notes=supports_notes,
                                                   supports_planned_set_numbers=supports_planned_set_numbers)
            else:
                options = query_values(query, {"quick"})
                if options.get("quick", "1") != "1":
                    raise RequestError(400, "Use quick=1 to include offline Quick Workouts.")
                data = self.offline_workouts.snapshot(
                    include_quick="quick" in options, supports_sides=supports_sides, supports_notes=supports_notes,
                    supports_planned_set_numbers=supports_planned_set_numbers,
                    include_swap_writes=environ.get("HTTP_X_FITNESS_LOG_SWAP_WRITES") == "1",
                )
                data["units"] = self.preferences.read().get("displayUnits", data["units"])
            return json_response(200, data)
        if path == HEALTH_DATA_PATH:
            return self.owner_health_data(environ, origin, method)
        if path == HEALTH_COVERAGE_PATH:
            return self.owner_health_coverage(environ, origin, method)
        if path == HEALTH_READINGS_PATH:
            return self.owner_health_readings(environ, origin, method)
        if path == HEALTH_DEVICES_PATH or path.startswith(HEALTH_DEVICES_PATH + "/"):
            return self.owner_health_devices(environ, origin, path, method)
        if path == AGENT_CREDENTIALS_PATH or path.startswith(AGENT_CREDENTIALS_PATH + "/"):
            return self.owner_agent_credentials(environ, origin, path, method)
        if path == "/api/preferences":
            only(method, "GET", "HEAD", "PUT")
            self.verify_origin(environ, origin, required=method == "PUT")
            query_values(environ.get("QUERY_STRING", ""), set())
            if method == "PUT":
                data = self.preferences.write(request_json(environ, 1024))
                if data is None:
                    raise RequestError(409, "Preferences changed. Reload your saved preferences and try again.")
            else:
                data = self.preferences.read()
            return json_response(200, data)
        if path == "/api/exercise-favorites":
            only(method, "GET", "HEAD", "PUT")
            self.verify_origin(environ, origin, required=method == "PUT")
            require_owner = self.workout_owner(environ)
            query_values(environ.get("QUERY_STRING", ""), set())
            if method == "PUT":
                try:
                    data = self.exercise_favorites.write(request_json(environ, 512), require_owner)
                except ValueError as error:
                    raise RequestError(400, str(error)) from None
                if data is None:
                    raise RequestError(404, "This exercise is unavailable.")
            else:
                data = self.exercise_favorites.read(require_owner)
            return json_response(200, data)
        if path == "/api/equipment-profiles":
            only(method, "GET", "HEAD", "PUT")
            self.verify_origin(environ, origin, required=method == "PUT")
            query_values(environ.get("QUERY_STRING", ""), set())
            if method == "PUT":
                data = self.equipment_profiles.write(request_json(environ, 32 * 1024))
                if data is None:
                    raise RequestError(409, "Equipment profiles changed. Reload your saved profiles and try again.")
            else:
                data = self.equipment_profiles.read()
            return json_response(200, data)
        if path in ("/api/supplemental-schedule", "/api/supplemental-workout"):
            only(method, "GET", "HEAD", "PUT")
            self.verify_origin(environ, origin, required=method == "PUT")
            schedule = path == "/api/supplemental-schedule"
            query = query_values(environ.get("QUERY_STRING", ""), {"date"} if not schedule and method != "PUT" else set())
            if method == "PUT":
                payload = request_json(environ, 4096)
                data = self.supplementals.write_schedule(payload) if schedule else self.supplementals.write_workout(payload)
            else:
                data = self.supplementals.read_schedule() if schedule else self.supplementals.read_workout(query.get("date"))
            return json_response(200, data)
        if path == "/api/routine-drafts" or path.startswith("/api/routine-drafts/"):
            return self.owner_routine_drafts(environ, origin, path, method)
        if path == WORKOUT_SWAP_DRAFT_PATH or path.startswith(f"{WORKOUT_SWAP_DRAFT_PATH}/"):
            return self.owner_workout_swap_drafts(environ, origin, path, method)
        if path in ("/api/config", HEALTH_SYNC_PATH):
            only(method, "GET", "HEAD")
            self.verify_origin(environ, origin)
            if path == "/api/config":
                data = {**self.config(), "routineDraftScope": self.routine_draft_scope(environ, origin)}
            else:
                data = self.store.health_status()
            return json_response(200, data)
        if path not in (LOG_PATH, LOG_DAY_PATH, "/api/routines"):
            raise RequestError(404, "Unknown API endpoint.")
        single_day = path == LOG_DAY_PATH
        if single_day:
            only(method, "PUT")
            query_values(environ.get("QUERY_STRING", ""), set())
        else:
            only(method, "GET", "HEAD", "PUT")
        self.verify_origin(environ, origin, required=method == "PUT")
        if path in (LOG_PATH, LOG_DAY_PATH):
            supports_notes = environ.get("HTTP_X_FITNESS_LOG_SET_NOTES") == "1"
            supports_planned_set_numbers = environ.get("HTTP_X_FITNESS_LOG_PLANNED_SET_NUMBERS") == "1"
            capabilities = {"supports_notes": supports_notes, "supports_planned_set_numbers": supports_planned_set_numbers}
            if method == "PUT":
                payload = request_json(environ)
                data, scope = self._write_owner_log(payload, environ, origin, single_day=single_day, **capabilities)
            else:
                data, scope = self.read_owner_log(environ, origin)
            if data is not None:
                records = data["records"]
                if single_day:
                    day = payload["date"]
                    entry = records.get(day)
                    if entry and entry.get("workouts") and not (supports_notes and supports_planned_set_numbers):
                        entry = {**entry, "workouts": project_workout_set_details(entry["workouts"], **capabilities)}
                    data = {"date": day, "entry": entry, "revision": data["revision"]}
                elif not (supports_notes and supports_planned_set_numbers):
                    data = {**data, "records": {
                        day: {**entry, "workouts": project_workout_set_details(entry["workouts"], **capabilities)}
                        if entry.get("workouts") else entry
                        for day, entry in records.items()
                    }}
            headers = ((WORKOUT_DRAFT_SCOPE_HEADER, scope),)
        else:
            supports_set_targets = environ.get("HTTP_X_FITNESS_LOG_SET_TARGETS") == "1"
            if method == "PUT":
                try:
                    data = self.routines.write(request_json(environ), supports_set_targets=supports_set_targets)
                except RoutineSetTargetsRequired as error:
                    raise RequestError(409, str(error)) from None
            else:
                data = self.routines.read()
                if not supports_set_targets:
                    data = without_set_targets(data)
            headers = ()
        if data is None:
            raise RequestError(409, "The shared log changed. Refresh and try again.", headers)
        return json_response(200, data, headers)

    def readiness(self):
        # Keep SQLite's busy timeout below the Compose health check's HTTP timeout.
        with closing(connect_database(self.store.path, read_only=True, timeout=0.5)) as connection:
            ready = connection.execute("""
                SELECT journal.revision, plan.revision
                FROM fitness_log AS journal CROSS JOIN fitness_routines AS plan
                WHERE journal.id = 1 AND plan.id = 1
                  AND journal.records IS NOT NULL AND plan.content IS NOT NULL
            """).fetchone()
        if ready is None:
            raise sqlite3.DatabaseError("Fitness Log initialization rows are missing.")
        return json_response(200, {"status": "ok"})

    def route(self, environ):
        path, method = environ.get("PATH_INFO", "/"), environ["REQUEST_METHOD"]
        if path == "/healthz":
            only(method, "GET", "HEAD")
            return self.readiness()
        origin = self.request_origin(environ)
        if path == HEALTH_BATCH_PATH:
            return self.ingest_health_batch(environ, method)
        if path == HEALTH_CAPABILITIES_PATH:
            return self.health_capabilities(environ, method)
        if path == HEALTH_ENROLL_PATH:
            return self.enroll_health_device(environ, method)
        if path.startswith("/api/v1/") or path == "/api/v1":
            maximum = MAX_ROUTINE_DRAFT_BYTES if path == ROUTINE_DRAFTS else 4096
            status, value, headers = self.agents.route(environ, lambda: request_json(environ, maximum))
            return json_response(status, value, headers)
        if path == "/login":
            return self.login(environ, origin, method)
        if path == "/logout":
            only(method, "POST")
            return self.logout(environ, origin)
        if path == HEALTH_SYNC_PATH and method == "POST":
            return self.sync_health(environ, origin)
        if path in PUBLIC_ASSETS and method in ("GET", "HEAD"):
            return self.asset(environ, path, method)
        digest = self.session_digest(environ)
        if not self.has_session(digest):
            if path in ("/", "/index.html", "/offline.html") and method in ("GET", "HEAD"):
                return redirect("/login")
            raise RequestError(401, "Sign in to Fitness Log.")
        if path.startswith("/api/"):
            return self.api(environ, origin, path, method)
        only(method, "GET", "HEAD")
        status, headers, body = self.asset(environ, path, method)
        if method == "GET" and path in ("/", "/index.html") and status == 200:
            token, legacy = self.session_token(environ, origin)
            if legacy and token is not None and digest == self.token_digest(token):
                if cookie := self.legacy_session_cookie(origin, token, digest):
                    headers += (("Set-Cookie", cookie),)
        return status, headers, body

    @staticmethod
    def asset(environ, path, method):
        name = "index.html" if path == "/" else path.removeprefix("/")
        content_type = STATIC_ASSETS.get(name)
        file = APP / name
        if not content_type or file.parent.is_symlink() or file.is_symlink() or not file.is_file():
            raise RequestError(404, "Asset not found.")
        try:
            if name in ("data/catalog.json", "animations/viewer.js") or content_type == "model/gltf-binary":
                return compressed_asset_response(environ, file, content_type)
            data = offline_worker_script() if name == "offline-worker.js" else file.read_bytes()
            if name == "index.html":
                data = versioned_index(data)
        except OSError:
            raise RequestError(404, "Asset not found.") from None
        audio = content_type == "audio/mpeg"
        headers = (("Accept-Ranges", "bytes"),) if audio else ()
        cache = "no-store" if name.endswith(".html") else "private, no-cache"
        if audio and method == "GET" and (range_header := environ.get("HTTP_RANGE")):
            result = audio_byte_range(range_header, len(data))
            if result is None:
                return response(416, content_type, headers=headers + (("Content-Range", f"bytes */{len(data)}"),))
            start, end = result
            headers += (("Content-Range", f"bytes {start}-{end}/{len(data)}"),)
            return response(206, content_type, data[start:end + 1], headers, cache=cache)
        return response(200, content_type, data, headers, cache=cache)

    def __call__(self, environ, start_response):
        try:
            status, headers, body = self.route(environ)
        except (RequestError, APIError) as error:
            status, headers, body = json_response(error.status, {"error": str(error)}, error.headers)
        except (DraftError, SupplementalError) as error:
            status, headers, body = json_response(error.status, {"error": str(error)})
        except WorkoutSetDetailsRequired as error:
            status, headers, body = json_response(409, {"error": str(error)})
        except OfflineSetSidesRequired:
            status, headers, body = json_response(400, {
                "error": "Close all Fitness Log tabs and reopen while connected. Then retry offline sync or refresh to handle sets with side labels.",
            })
        except OfflineOperationError as error:
            status, headers, body = json_response(error.status, {"error": str(error), "code": error.code})
        except OfflineWorkoutConflict as error:
            status, headers, body = json_response(409, {"error": str(error)})
        except RotationConflict as error:
            status, headers, body = json_response(409, {"error": str(error), "code": "rotation_conflict"})
        except (ValueError, RecursionError):
            status, headers, body = json_response(400, {"error": "Fitness Log could not validate the request."})
        except sqlite3.Error:
            status, headers, body = json_response(503, {"error": "Fitness Log storage is temporarily unavailable."})
        start_response(f"{status} {HTTPStatus(status).phrase}", list(headers))
        return [b"" if environ["REQUEST_METHOD"] == "HEAD" else body]


@lru_cache(maxsize=1)
def init_app():
    return PortableApp(os.environ)


def application(environ, start_response):
    """WSGI entrypoint supporting per-worker startup."""
    return init_app()(environ, start_response)
