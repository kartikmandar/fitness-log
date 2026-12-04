"use strict";

// The portable server substitutes a content fingerprint for this source version.
const CACHE_PREFIX = "fitness-log-offline-shell-";
const CACHE_NAME = CACHE_PREFIX + "v1";
const SCOPE = new URL(self.registration.scope);
const OFFLINE_PAGE = new URL("offline.html", SCOPE);
const SHELL_MARKER = '<meta name="fitness-log-offline-shell" content="1">';
const SCRIPT_TYPE = /^(?:text|application)\/(?:java|ecma)script$/i;
const NAVIGATION_WAIT_MS = 5_000;
// This list is filled with the installed package's decoded byte lengths and SHA-256 digests.
const MEDIA_MANIFEST = [];
const MEDIA_VERSION = "";
const MEDIA_CLIP_MODELS = {};
const MEDIA_CACHE_PREFIX = "fitness-log-offline-media:" + SCOPE.pathname + ":";
const MEDIA_READY = new URL(".offline-media-ready", SCOPE).href;
const MEDIA_VIEWER = "animations/viewer.js";
const MEDIA_VIEWER_URL = new URL(MEDIA_VIEWER, SCOPE).href;
const MEDIA_MESSAGE = "fitness-offline-media";
const MODEL_TYPE = /^model\/gltf-binary$/i;
const MODEL_PATH = /^animations\/[a-z0-9-]+\.glb$/;
const MEDIA_DIGEST = /^[a-f0-9]{64}$/;
const MAX_MEDIA_BYTES = 32 * 1024 * 1024;
const MAX_FILE_BYTES = 2 * 1024 * 1024;
const MAX_MEDIA_SELECTION = 10_000;
const POSTERS = [
  "ab-wheel-rollout", "arms-down-dead-bug", "band-assisted-pull-up", "band-pull-apart", "band-resisted-push-up", "band-terminal-knee-extension", "barbell-hip-thrust", "barbell-overhead-press", "barbell-romanian-deadlift", "bent-over-two-dumbbell-row",
  "cable-lat-pulldown", "cable-pallof-press",
  "bird-dog", "bodyweight-bulgarian-split-squat", "bodyweight-split-squat", "bodyweight-squat", "chair-sit-to-stand", "chin-up", "conventional-deadlift", "cycling", "dead-bug",
  "double-leg-calf-raise", "dumbbell-bench-press", "dumbbell-biceps-curl", "dumbbell-floor-press", "dumbbell-goblet-squat",
  "dumbbell-lateral-raise", "dumbbell-romanian-deadlift", "dumbbell-split-squat", "flat-barbell-bench-press", "floor-push-up",
  "forward-lunge",
  "forearm-plank", "glute-bridge", "glute-bridge-band", "glute-bridge-march", "hanging-knee-raise", "hanging-leg-raise", "high-bar-back-squat", "high-plank", "hip-hinge", "hollow-body-hold", "incline-push-up", "inverted-row", "kettlebell-swing", "kickstand-hip-hinge", "knee-push-up", "knee-warmup-slide",
  "kneeling-band-lat-pulldown", "low-band-row", "low-platform-step-up", "lying-leg-raise", "machine-back-extension", "machine-chest-press",
  "machine-leg-curl", "machine-leg-extension", "machine-leg-press", "mountain-climbers",
  "negative-pull-up", "parallel-bar-dips", "pike-push-up", "prone-ywt-raises", "pull-up", "quad-set",
  "resistance-band-face-pull", "reverse-crunch", "reverse-lunge", "reverse-snow-angel", "scapular-pull-up", "seated-cable-row", "shallow-wall-push-up", "short-curl-up",
  "shoulder-blade-set", "shoulder-internal-rotation-hold", "side-lunge", "side-plank", "single-arm-band-row", "single-arm-dumbbell-row", "single-leg-calf-raise", "single-leg-glute-bridge", "single-leg-romanian-deadlift", "standing-anti-rotation-hold", "supine-heel-slide",
  "standard-skipping", "standing-machine-calf-raise", "supine-march", "supported-hip-abduction", "supported-hip-abduction-band", "wall-sit"
];
const FILES = new Map([
  ["offline.html", /^text\/html$/i],
  ["style.css", /^text\/css$/i],
  ["daily.css", /^text\/css$/i],
  ["library.css", /^text\/css$/i],
  ["quick-exercise-picker.css", /^text\/css$/i],
  ["icon.svg", /^image\/svg\+xml$/i],
  ["manifest.webmanifest", /^application\/manifest\+json$/i],
  ["data/exercise-relations.json", /^application\/json$/i],
  ...[
    "core.js", "rotation.js", "progression.js", "progress-muscles.js", "exercise-guides.js", "exercise-relations.js",
    "library.js", "workouts.js",
    "plate-calculator.js", "training-log.js", "workout-screen-awake.js", "motion-3d.js",
    "motion-standing.js", "motion-floor.js", "motion-upper.js", "motion-quality.js", "narration.js", "interval-audio.js",
    "quick-exercise-picker.js", "offline-vault.js", "offline-quick.js", "offline-swaps.js", "offline-workouts.js",
  ].map((file) => [file, SCRIPT_TYPE]),
  ...POSTERS.map((id) => [`exercise-demos/${id}-still.webp`, /^image\/webp$/i]),
].map(([file, type]) => [new URL(file, SCOPE).href, type]));

function mediaDefinition() {
  if (!MEDIA_DIGEST.test(MEDIA_VERSION) || !Array.isArray(MEDIA_MANIFEST)) return null;
  const files = new Map();
  for (const entry of MEDIA_MANIFEST) {
    if (!Array.isArray(entry) || entry.length !== 3) return null;
    const [file, size, hash] = entry;
    const viewer = file === MEDIA_VIEWER;
    if (typeof file !== "string" || (!viewer && !MODEL_PATH.test(file)) ||
        !Number.isSafeInteger(size) || size < 12 || size > MAX_FILE_BYTES ||
        typeof hash !== "string" || !MEDIA_DIGEST.test(hash)) {
      return null;
    }
    const url = new URL(file, SCOPE).href;
    if (files.has(url)) return null;
    files.set(url, { size, hash, type: viewer ? SCRIPT_TYPE : MODEL_TYPE });
  }
  if (!files.has(MEDIA_VIEWER_URL) || files.size < 2) return null;
  const clipModels = new Map();
  for (const [clip, path] of Object.entries(MEDIA_CLIP_MODELS)) {
    if (typeof path !== "string" || !MODEL_PATH.test(path)) continue;
    const url = new URL(path, SCOPE).href;
    if (files.has(url)) clipModels.set(clip, path);
  }
  return { files, clipModels };
}

const media = mediaDefinition();
let mediaWrites = Promise.resolve();

function selectionFromPaths(paths = null) {
  const selected = paths === null ? new Set(media?.files.keys()) : new Set([MEDIA_VIEWER_URL,
    ...paths.map((path) => new URL(path, SCOPE).href)]);
  const files = new Map([...(media?.files ?? [])].filter(([url]) => selected.has(url)));
  const bytes = [...files.values()].reduce((total, { size }) => total + size, 0);
  const models = Math.max(0, files.size - 1);
  return { files, paths, bytes, models, fits: models > 0 && bytes <= MAX_MEDIA_BYTES };
}

function mediaSelection(selection) {
  if (selection == null) return selectionFromPaths();
  if (!Array.isArray(selection) || selection.length > MAX_MEDIA_SELECTION ||
      selection.some((clip) => typeof clip !== "string" || clip.length > 100)) throw new Error("Invalid demo selection");
  const paths = [...new Set(selection.map((clip) => media?.clipModels.get(clip)).filter(Boolean))].sort();
  return selectionFromPaths(paths);
}

async function mediaSelectionCacheName(version, paths) {
  if (paths === null) return MEDIA_CACHE_PREFIX + version;
  const bytes = new TextEncoder().encode(JSON.stringify([version, paths]));
  return MEDIA_CACHE_PREFIX + await sha256(bytes);
}

async function installShell() {
  const resources = await Promise.all([...FILES].map(async ([url, type]) => {
    const response = await fetch(url, {
      cache: "no-store",
      credentials: "same-origin",
      redirect: "error",
    });
    const contentType = response.headers.get("Content-Type")?.split(";", 1)[0].trim();
    if (response.status !== 200 || response.redirected || response.url !== url ||
        !type.test(contentType ?? "")) {
      throw new Error("An offline asset could not be verified.");
    }
    if (url === OFFLINE_PAGE.href && !(await response.clone().text()).includes(SHELL_MARKER)) {
      throw new Error("The offline page could not be verified.");
    }
    return [url, response];
  }));
  try {
    const cache = await caches.open(CACHE_NAME);
    for (const [url, response] of resources) {
      await cache.put(url, response);
    }
  } catch (error) {
    await caches.delete(CACHE_NAME);
    throw error;
  }
}

async function activateShell() {
  const names = await caches.keys();
  const obsolete = names.filter((name) => name.startsWith(CACHE_PREFIX) && name !== CACHE_NAME);
  const mediaNames = sameScopeMediaCaches(names);
  const keepMedia = (await activeMediaCache(mediaNames))?.name;
  await Promise.all([
    ...obsolete.map((name) => caches.delete(name)),
    deleteMediaCaches(mediaNames, keepMedia),
  ]);
  await self.clients.claim();
}

function cachedAsset(url) {
  return caches.match(url, { cacheName: CACHE_NAME });
}

function isOfflinePage(value) {
  if (!value) return false;
  try {
    const url = new URL(value);
    return url.origin === OFFLINE_PAGE.origin && url.pathname === OFFLINE_PAGE.pathname && !url.search;
  } catch {
    return false;
  }
}

async function offlineNavigation(url) {
  const offline = await cachedAsset(OFFLINE_PAGE.href).catch(() => undefined);
  if (!offline || isOfflinePage(url)) return offline;
  return Response.redirect(OFFLINE_PAGE.href);
}

async function navigate(request, url) {
  let online;
  let timer;
  try {
    // Keep the original navigation request and its redirect behavior.
    const network = fetch(request);
    const deadline = new Promise((resolve) => {
      timer = setTimeout(() => resolve(null), NAVIGATION_WAIT_MS);
    });
    online = await Promise.race([network, deadline]);
    if (!online) {
      const offline = await offlineNavigation(url);
      if (offline) return offline;
      online = await network;
    }
  } catch (error) {
    const offline = await offlineNavigation(url);
    if (offline) return offline;
    throw error;
  } finally {
    clearTimeout(timer);
  }
  if (online.redirected) return online;
  // Keep the server's 503 when it supplies an explicit wait time.
  if (online.status === 502 || online.status === 504 ||
      (online.status === 503 && !online.headers.has("Retry-After"))) {
    return await offlineNavigation(url) ?? online;
  }
  if (isOfflinePage(url) && online.status === 200 && online.url === OFFLINE_PAGE.href) {
    // The verified shell and its static assets are from the same cache version.
    return await offlineNavigation(url) ?? online;
  }
  return online;
}

async function staticAsset(event, url) {
  const request = event.request;
  const offlineClient = isOfflinePage(request.referrer) ||
    (event.clientId && isOfflinePage((await self.clients.get(event.clientId))?.url));
  if (offlineClient) {
    const cached = await cachedAsset(url.href);
    if (cached) return cached;
  }
  return fetch(request);
}

function sameScopeMediaCaches(names) {
  // A nested scope containing a colon can share the prefix but adds its own path delimiter.
  return names.filter((name) => name.startsWith(MEDIA_CACHE_PREFIX) &&
    !/[/:]/.test(name.slice(MEDIA_CACHE_PREFIX.length)));
}

async function deleteMediaCaches(names, keep) {
  await Promise.all(names.filter((name) => name !== keep).map((name) => caches.delete(name)));
}

async function sha256(bytes) {
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  return Array.from(digest, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

async function savedSelection(name) {
  const version = name.slice(MEDIA_CACHE_PREFIX.length);
  if (!MEDIA_DIGEST.test(version)) return null;
  const marker = await caches.match(MEDIA_READY, { cacheName: name });
  if (!marker) return null;
  const data = await marker.text();
  // Releases with a full pack used its manifest digest as the cache name and a one-byte marker.
  if (data === "1") return { version, paths: null };
  try {
    const saved = JSON.parse(data);
    if (!MEDIA_DIGEST.test(saved?.version ?? "") || !Array.isArray(saved.paths) || !saved.paths.length ||
        saved.paths.length > MAX_MEDIA_SELECTION ||
        saved.paths.some((path, index) => typeof path !== "string" || !MODEL_PATH.test(path) ||
          (index > 0 && path <= saved.paths[index - 1])) ||
        await mediaSelectionCacheName(saved.version, saved.paths) !== name) return null;
    return saved;
  } catch {
    return null;
  }
}

async function activeMediaCache(names) {
  // The committed marker is written last. Creation order survives a worker restart between commit and cleanup.
  let retained;
  for (const name of [...names].reverse()) {
    const saved = await savedSelection(name);
    if (!saved) continue;
    const { version, paths } = saved;
    const cache = await caches.open(name);
    const selection = version === MEDIA_VERSION ? selectionFromPaths(paths) : null;
    const expected = selection?.fits && (paths === null || selection.models === paths.length);
    const entries = expected ? new Set((await cache.keys()).map(({ url }) => url)) : new Set();
    const complete = Boolean(expected && [...selection.files.keys()].every((url) => entries.has(url)));
    const value = { name, cache, all: paths === null, selection, complete };
    if (complete) return value;
    retained ??= value;
  }
  return retained;
}

async function verifiedMediaResponse(response, { size, hash, type }) {
  const contentType = response.headers.get("Content-Type")?.split(";", 1)[0].trim();
  if (response.status !== 200 || response.redirected || !type.test(contentType ?? "") || !response.body) {
    throw new Error("Unverified media response");
  }
  const bytes = new Uint8Array(size);
  const reader = response.body.getReader();
  let offset = 0;
  let endOfBody = false;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        endOfBody = true;
        break;
      }
      if (offset + value.byteLength > size) throw new Error("Media size exceeded");
      bytes.set(value, offset);
      offset += value.byteLength;
    }
  } finally {
    if (!endOfBody) reader.cancel().catch(() => {});
    reader.releaseLock();
  }
  if (offset !== size) throw new Error("Incomplete media");
  if (await sha256(bytes) !== hash) throw new Error("Unverified media bytes");
  if (type === MODEL_TYPE) {
    const header = new DataView(bytes.buffer);
    if (header.getUint32(0, true) !== 0x46546c67 || header.getUint32(4, true) !== 2 ||
        header.getUint32(8, true) !== size) throw new Error("Invalid GLB header");
  }
  // Fetch exposes decoded bytes. Store that representation with matching headers.
  return new Response(bytes, { headers: {
    "Content-Type": contentType,
    "Content-Length": String(size),
    "Cache-Control": "private, no-store",
    "X-Content-Type-Options": "nosniff",
  } });
}

async function fetchMediaResponse(url, specification, signal) {
  const response = await fetch(url, {
    cache: "no-store",
    credentials: "same-origin",
    redirect: "error",
    signal,
  });
  if (response.url !== url) throw new Error("Unverified media response");
  return verifiedMediaResponse(response, specification);
}

async function reusableMediaResponse(cache, url, specification) {
  if (!cache) return undefined;
  try {
    const response = await cache.match(url);
    // Downloads store synthesized responses whose URL may be empty in Cache Storage.
    if (response && (!response.url || response.url === url)) return await verifiedMediaResponse(response, specification);
  } catch {
    // A cached entry that cannot be read or verified is treated as a cache miss.
  }
  return undefined;
}

async function downloadMedia(selection, legacy) {
  const names = sameScopeMediaCaches(await caches.keys());
  const previous = await activeMediaCache(names);
  if (!selection.fits || (legacy && previous && !previous.all)) return;
  const cacheName = await mediaSelectionCacheName(MEDIA_VERSION, selection.paths);
  if (previous?.complete && previous.name === cacheName) {
    await deleteMediaCaches(names, cacheName);
    return;
  }
  await deleteMediaCaches(names, previous?.name === cacheName ? undefined : previous?.name);
  const source = previous?.name === cacheName ? undefined : previous?.cache;
  const controller = new AbortController();
  const deadline = setTimeout(() => controller.abort(), 120_000);
  try {
    const cache = await caches.open(cacheName);
    for (const [url, specification] of selection.files) {
      if (controller.signal.aborted) throw new Error("Media download timed out");
      const response = await reusableMediaResponse(source, url, specification) ??
        await fetchMediaResponse(url, specification, controller.signal);
      await cache.put(url, response);
    }
    if (controller.signal.aborted) throw new Error("Media download timed out");
    const marker = selection.paths === null ? "1" : JSON.stringify({ version: MEDIA_VERSION, paths: selection.paths });
    await cache.put(MEDIA_READY, new Response(marker));
  } catch (error) {
    await caches.delete(cacheName);
    throw error;
  } finally {
    controller.abort();
    clearTimeout(deadline);
  }
  await deleteMediaCaches(sameScopeMediaCaches(await caches.keys()), cacheName);
}

async function mediaStatus(selection, legacy) {
  const saved = await activeMediaCache(sameScopeMediaCaches(await caches.keys()));
  const name = selection.fits && await mediaSelectionCacheName(MEDIA_VERSION, selection.paths);
  const available = Boolean(saved?.complete && saved.name === name);
  const supported = selection.fits && !(legacy && saved && !saved.all);
  const status = { ok: true, supported, available, retained: Boolean(saved) && !available,
    bytes: supported || !legacy ? selection.bytes : 0, models: supported || !legacy ? selection.models : 0 };
  if (!legacy) Object.assign(status, { limitBytes: MAX_MEDIA_BYTES, savedAvailable: saved?.complete ?? false,
    savedBytes: saved?.selection?.bytes ?? 0, savedModels: saved?.selection?.models ?? 0, savedAll: saved?.all ?? false });
  return status;
}

async function mediaAsset(event, url) {
  const client = event.clientId && await self.clients.get(event.clientId);
  if (isOfflinePage(client?.url ?? event.request.referrer)) {
    const saved = await activeMediaCache(sameScopeMediaCaches(await caches.keys()));
    if (saved?.complete && saved.selection.files.has(url.href)) {
      const response = await saved.cache.match(url.href);
      if (response) return response;
    }
  }
  return fetch(event.request);
}

function mediaMessageSource(source) {
  if (source?.type !== "window") return false;
  try {
    const url = new URL(source.url);
    if (url.origin !== SCOPE.origin) return false;
    return url.pathname === SCOPE.pathname || url.pathname === new URL("index.html", SCOPE).pathname ||
      isOfflinePage(url);
  } catch {
    return false;
  }
}

self.addEventListener("install", (event) => {
  event.waitUntil(installShell());
});

self.addEventListener("activate", (event) => {
  event.waitUntil(activateShell());
});

self.addEventListener("message", (event) => {
  const { type, action, selection } = event.data ?? {};
  const port = event.ports[0];
  if (type !== MEDIA_MESSAGE || !port || !mediaMessageSource(event.source)) return;
  if (!["status", "download", "remove"].includes(action)) return;
  const legacy = selection === undefined;
  const task = async () => {
    const desired = mediaSelection(selection);
    if (action === "download") await downloadMedia(desired, legacy);
    if (action === "remove") await deleteMediaCaches(sameScopeMediaCaches(await caches.keys()));
    return mediaStatus(desired, legacy);
  };
  const operation = action === "status" ? task() : mediaWrites.then(task);
  if (action !== "status") mediaWrites = operation.catch(() => {});
  event.waitUntil(operation.then((result) => port.postMessage(result), () => {
    const messages = {
      status: "Detailed demo storage could not be checked. Try again.",
      download: "Detailed demos could not be saved. Check your connection and storage, then try again.",
      remove: "Detailed demos could not be removed. Try again.",
    };
    port.postMessage({ ok: false, error: messages[action] });
  }));
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== SCOPE.origin) return;
  if (request.mode === "navigate") {
    if (url.pathname === SCOPE.pathname || url.pathname === new URL("index.html", SCOPE).pathname ||
        isOfflinePage(url)) {
      event.respondWith(navigate(request, url));
    }
    return;
  }
  if (request.headers.has("Range")) return;
  if (media?.files.has(url.href)) {
    event.respondWith(mediaAsset(event, url));
  } else if (url.href !== OFFLINE_PAGE.href && FILES.has(url.href)) {
    event.respondWith(staticAsset(event, url));
  }
});
