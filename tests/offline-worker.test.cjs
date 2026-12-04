"use strict";

const assert = require("node:assert/strict");
const { createHash, webcrypto } = require("node:crypto");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const { setImmediate: settle } = require("node:timers/promises");
const vm = require("node:vm");

const scope = "https://fitness.example/";
const offlinePage = scope + "offline.html";
const shellMarker = '<meta name="fitness-log-offline-shell" content="1">';
const source = readFileSync(path.join(__dirname, "../app/offline-worker.js"), "utf8");
const quickAssets = ["quick-exercise-picker.css", "quick-exercise-picker.js", "offline-quick.js", "offline-swaps.js",
  "exercise-relations.js"];
const exerciseRelations = "data/exercise-relations.json";
const shellCache = "fitness-log-offline-shell-v1";
const demoMarker = scope + ".offline-media-ready";
const demoCachePrefix = "fitness-log-offline-media:/:";
const viewer = scope + "animations/viewer.js";
const modelPosters = [
  "barbell-romanian-deadlift", "cable-lat-pulldown", "cable-pallof-press", "dumbbell-bench-press", "dumbbell-floor-press", "dumbbell-lateral-raise",
  "flat-barbell-bench-press", "conventional-deadlift", "kettlebell-swing", "barbell-hip-thrust", "barbell-overhead-press",
  "dumbbell-romanian-deadlift", "machine-back-extension", "machine-chest-press", "machine-leg-curl", "machine-leg-extension", "machine-leg-press", "seated-cable-row",
  "bodyweight-squat", "high-bar-back-squat", "pull-up", "chin-up", "parallel-bar-dips", "inverted-row", "forearm-plank", "side-plank", "mountain-climbers", "forward-lunge", "reverse-lunge", "side-lunge", "reverse-crunch",
  "hollow-body-hold", "ab-wheel-rollout", "cycling", "dead-bug", "lying-leg-raise", "hanging-knee-raise", "hanging-leg-raise",
  "wall-sit", "dumbbell-goblet-squat", "dumbbell-biceps-curl", "bird-dog", "standing-anti-rotation-hold", "scapular-pull-up",
  "single-arm-dumbbell-row", "prone-ywt-raises", "dumbbell-split-squat", "band-pull-apart", "band-resisted-push-up", "pike-push-up", "knee-push-up", "incline-push-up", "negative-pull-up",
  "bodyweight-bulgarian-split-squat",
  "kneeling-band-lat-pulldown", "low-platform-step-up", "single-leg-glute-bridge", "glute-bridge-march", "single-leg-romanian-deadlift", "bent-over-two-dumbbell-row", "reverse-snow-angel",
  "standing-machine-calf-raise", "double-leg-calf-raise", "standard-skipping",
];
const demoPosters = [...modelPosters, "single-leg-calf-raise", "band-terminal-knee-extension"];
const models = modelPosters.map((id) => scope + `animations/${id}.glb`);
const demoUrls = [viewer, ...models];
const modelBody = new Uint8Array([
  0x67, 0x6c, 0x54, 0x46, 2, 0, 0, 0, 24, 0, 0, 0, 4, 0, 0, 0,
  0x4a, 0x53, 0x4f, 0x4e, 0x7b, 0x7d, 0x20, 0x20,
]);
const viewerBody = Buffer.from("export const forms = {};");
const demoPayload = new Map([
  [viewer, viewerBody],
  ...models.map((url) => [url, modelBody]),
]);

function demoManifest(payload = demoPayload) {
  return [...payload].map(([url, bytes]) =>
    [url.slice(scope.length), bytes.byteLength, createHash("sha256").update(bytes).digest("hex")]);
}

function manifestVersion(manifest) {
  return createHash("sha256").update(JSON.stringify(manifest)).digest("hex");
}

const demoCache = demoCachePrefix + manifestVersion(demoManifest());

function networkResponse(url, body, contentType, options = {}) {
  const response = new Response(body, {
    status: options.status ?? 200,
    headers: { "Content-Type": contentType, ...options.headers },
  });
  Object.defineProperties(response, {
    url: { value: url },
    redirected: { value: Boolean(options.redirected) },
  });
  return response;
}

function staticResponse(url) {
  const types = {
    ".html": "text/html",
    ".css": "text/css",
    ".js": "text/javascript",
    ".json": "application/json",
    ".glb": "model/gltf-binary",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
    ".webmanifest": "application/manifest+json",
  };
  return networkResponse(url, url === offlinePage ? shellMarker : demoPayload.get(url) ?? url, types[path.extname(url)]);
}

function payloadResponse(url, payload) {
  if (!payload.has(url)) return staticResponse(url);
  return networkResponse(url, payload.get(url), url === viewer ? "text/javascript" : "model/gltf-binary");
}

async function downloadedPack(payload) {
  const manifest = demoManifest(payload);
  const app = fixture({ manifest });
  app.state.network = (url) => payloadResponse(url, payload);
  assert.equal((await app.media("download")).available, true);
  const cacheName = demoCachePrefix + manifestVersion(manifest);
  return { cacheName, stores: app.stores, cache: app.stores.get(cacheName) };
}

function manualTimers() {
  let now = 0;
  let nextId = 0;
  const pending = new Map();
  return {
    setTimeout(callback, delay) {
      const id = ++nextId;
      pending.set(id, { at: now + delay, callback });
      return id;
    },
    clearTimeout(id) { pending.delete(id); },
    get count() { return pending.size; },
    advance(milliseconds) {
      const end = now + milliseconds;
      for (const [id, timer] of [...pending].sort(([, first], [, second]) => first.at - second.at)) {
        if (timer.at > end) break;
        if (!pending.delete(id)) continue;
        now = timer.at;
        timer.callback();
      }
      now = end;
    },
  };
}

function fixture({ manifest = [], stored = new Map(), shellVersion = "v1", mediaVersion = manifestVersion(manifest), clipModels = {},
  timers = { setTimeout, clearTimeout } } = {}) {
  const route = new Map();
  const stores = stored;
  const calls = [];
  const state = {
    network: (url) => staticResponse(url),
    failPut: false,
    failMatch: false,
    failMediaPut: false,
    claimed: false,
  };
  const context = {
    URL,
    Response,
    AbortController,
    TextEncoder,
    clearTimeout: timers.clearTimeout,
    crypto: webcrypto,
    setTimeout: timers.setTimeout,
    fetch(request, options) {
      const url = typeof request === "string" ? request : request.url;
      calls.push({ url, options, request });
      return Promise.resolve().then(() => state.network(url, options));
    },
    caches: {
      async open(name) {
        if (!stores.has(name)) stores.set(name, new Map());
        const store = stores.get(name);
        return {
          async put(url, response) {
            if (state.failPut && url === scope + "style.css") throw new Error("quota");
            if (state.failMediaPut && url === models[1]) throw new Error("quota");
            store.set(url, response);
          },
          async keys() { return [...store.keys()].map((url) => ({ url })); },
          async match(url) { return store.get(url)?.clone(); },
        };
      },
      async keys() { return [...stores.keys()]; },
      async delete(name) { return stores.delete(name); },
      async match(url, { cacheName }) {
        if (state.failMatch) throw new Error("cache access denied");
        return stores.get(cacheName)?.get(url)?.clone();
      },
    },
    self: {
      registration: { scope },
      clients: {
        async claim() { state.claimed = true; },
        async get(id) { return id === "offline-tab" ? { url: offlinePage } : { url: scope }; },
      },
      addEventListener(type, handler) { route.set(type, handler); },
    },
  };
  const served = source
    .replace('CACHE_PREFIX + "v1"', `CACHE_PREFIX + ${JSON.stringify(shellVersion)}`)
    .replace('const MEDIA_VERSION = "";', `const MEDIA_VERSION = ${JSON.stringify(mediaVersion)};`)
    .replace("const MEDIA_CLIP_MODELS = {};", `const MEDIA_CLIP_MODELS = ${JSON.stringify(clipModels)};`)
    .replace("const MEDIA_MANIFEST = [];", `const MEDIA_MANIFEST = ${JSON.stringify(manifest)};`);
  vm.runInNewContext(served, context);

  function lifetime(type) {
    let task;
    route.get(type)({ waitUntil(value) { task = value; } });
    return task;
  }

  function dispatchRequest(request, clientId = "") {
    let response;
    route.get("fetch")({
      clientId,
      request,
      respondWith(value) { response = value; },
    });
    return response;
  }

  function request(url, options = {}) {
    return dispatchRequest({
      url,
      mode: options.mode ?? "same-origin",
      method: options.method ?? "GET",
      headers: new Headers(options.headers),
      referrer: options.referrer ?? "",
    }, options.clientId);
  }

  async function media(action, options = {}) {
    let task;
    let reply;
    const port = { postMessage(value) { reply = { ...value }; } };
    route.get("message")({
      data: { type: options.type ?? "fitness-offline-media", action, selection: options.selection },
      source: options.source ?? { type: "window", url: options.url ?? offlinePage },
      ports: options.noPort ? [] : [port],
      waitUntil(value) { task = value; },
    });
    await task;
    return reply;
  }

  return { calls, state, stores, lifetime, request, dispatchRequest, media };
}

test("installs and activates only a verified static shell", async () => {
  const app = fixture();
  const previous = "fitness-log-offline-shell-v0";
  app.stores.set(previous, new Map());
  app.stores.set("other-app", new Map());
  await app.lifetime("install");
  assert.ok(app.stores.has(previous), "the previous shell remains until activation");
  assert.ok(app.calls.every(({ options }) => options.redirect === "error" &&
    options.credentials === "same-origin" && options.cache === "no-store"));
  const downloaded = app.calls.map(({ url }) => url);
  assert.ok(downloaded.includes(offlinePage));
  assert.ok(downloaded.includes(scope + "offline-workouts.js"));
  for (const asset of quickAssets) assert.ok(downloaded.includes(scope + asset), asset);
  assert.ok(downloaded.includes(scope + exerciseRelations));
  assert.ok(downloaded.includes(scope + "motion-standing.js"));
  assert.ok(downloaded.includes(scope + "exercise-demos/hip-hinge-still.webp"));
  for (const id of demoPosters) assert.ok(downloaded.includes(scope + `exercise-demos/${id}-still.webp`));
  assert.ok(demoUrls.every((url) => !downloaded.includes(url)));
  for (const suffix of ["", "index.html", "login", "logout", "api/log", "api/routines", "api/offline-workouts", "data/catalog.json"]) {
    assert.ok(!downloaded.includes(scope + suffix), suffix);
  }
  await app.lifetime("activate");
  assert.equal(app.state.claimed, true);
  assert.deepEqual([...app.stores.keys()], ["other-app", "fitness-log-offline-shell-v1"]);
  app.state.network = () => { throw new Error("offline"); };
  for (const id of demoPosters) {
    const url = scope + `exercise-demos/${id}-still.webp`;
    const response = await app.request(url, { clientId: "offline-tab", referrer: offlinePage });
    assert.equal(response.headers.get("Content-Type"), "image/webp", id);
    assert.equal(await response.text(), url, id);
  }
});

test("the offline page loads the Quick Workout assets before its controller", () => {
  const page = readFileSync(path.join(__dirname, "../app/offline.html"), "utf8");
  for (const asset of quickAssets) assert.ok(page.includes(`"./${asset}"`), asset);
  const boot = page.indexOf('"./offline-workouts.js"');
  assert.ok(boot > 0);
  assert.ok(quickAssets.filter((asset) => asset.endsWith(".js")).every((asset) => page.indexOf(`"./${asset}"`) < boot));
  assert.match(page, /id="offline-quick-action" aria-haspopup="dialog" hidden/);
  assert.match(page, /<ul id="offline-conflict-quick" hidden>/);
});

for (const [asset, onlineBoot, offlineBoot] of [
  ["exercise-guides.js", "workouts.js", "workouts.js"],
  ["plate-calculator.js", "training-log.js", "training-log.js"],
  ["workout-screen-awake.js", "app.js", "offline-workouts.js"],
]) {
  test(`the online and offline set editors load the cached ${asset} first`, async () => {
    for (const [filename, boot] of [["index.html", onlineBoot], ["offline.html", offlineBoot]]) {
      const page = readFileSync(path.join(__dirname, "../app", filename), "utf8");
      const script = page.indexOf(`"./${asset}"`);
      assert.ok(script > 0 && script < page.indexOf(`"./${boot}"`), filename);
    }
    const app = fixture();
    await app.lifetime("install");
    app.state.network = () => { throw new Error("offline"); };
    const response = await app.request(scope + asset, { clientId: "offline-tab", referrer: offlinePage });
    assert.match(response.headers.get("Content-Type"), /javascript/);
    assert.equal(await response.text(), scope + asset);
  });
}

test("rejects authentication pages, redirections and wrong static MIME before caching", async () => {
  const bad = [
    (url) => url === offlinePage ? networkResponse(url, "<title>Sign in</title>", "text/html") : staticResponse(url),
    (url) => url === offlinePage ? networkResponse(scope + "login", shellMarker, "text/html", {
      redirected: true,
    }) : staticResponse(url),
    (url) => url === scope + "core.js" ? networkResponse(url, "<title>Sign in</title>", "text/html") : staticResponse(url),
    (url) => url === scope + "offline-vault.js" ? networkResponse(url, "Unauthorized", "text/plain", {
      status: 401,
    }) : staticResponse(url),
  ];
  for (const network of bad) {
    const app = fixture();
    app.state.network = network;
    await assert.rejects(app.lifetime("install"), /could not be verified/);
    assert.equal(app.stores.size, 0);
  }
});

test("failed cache writes remove a partial install while preserving the previous version", async () => {
  const app = fixture();
  app.state.failPut = true;
  app.stores.set("fitness-log-offline-shell-v0", new Map());
  await assert.rejects(app.lifetime("install"), /quota/);
  assert.deepEqual([...app.stores.keys()], ["fitness-log-offline-shell-v0"]);
});

test("home and direct page preserve authentication, maintenance and redirects", async () => {
  const app = fixture();
  await app.lifetime("install");
  for (const url of [scope, scope + "index.html", offlinePage]) {
    for (const options of [
      ...[401, 403, 404, 429, 500].map((status) => ({ status })),
      { status: 503, headers: { "Retry-After": "120" } },
      ...[502, 503, 504].map((status) => ({ status, redirected: true })),
    ]) {
      const online = networkResponse(url, "Server response", "text/html", options);
      app.state.network = () => online;
      assert.equal(await app.request(url, { mode: "navigate" }), online);
    }
    const redirect = networkResponse(scope + "login", "Redirect", "text/html", { status: 303 });
    app.state.network = () => redirect;
    assert.equal(await app.request(url, { mode: "navigate" }), redirect);
  }
});

test("launch navigations fall back at five seconds if the original GET has no response headers", async () => {
  for (const url of [scope, scope + "index.html", offlinePage]) {
    const timers = manualTimers();
    const app = fixture({ timers });
    await app.lifetime("install");
    const network = Promise.withResolvers();
    app.state.network = () => network.promise;
    const request = Object.freeze({
      url, mode: "navigate", method: "GET", redirect: "manual", credentials: "include",
      headers: new Headers({ "Accept-Language": "en-GB" }),
    });
    const selected = app.dispatchRequest(request);
    let answered = false;
    selected.then(() => { answered = true; }, () => { answered = true; });
    assert.strictEqual(app.calls.at(-1).request, request);
    assert.equal(app.calls.at(-1).options, undefined);
    assert.equal(timers.count, 1);

    timers.advance(4_999);
    await settle();
    assert.equal(answered, false, url);
    timers.advance(1);
    await settle();
    assert.equal(answered, true, url);
    const result = await selected;
    if (url === offlinePage) {
      assert.equal(result.status, 200);
      assert.equal(await result.text(), shellMarker);
    } else {
      assert.equal(result.status, 302);
      assert.equal(result.headers.get("Location"), offlinePage);
    }
    assert.equal(timers.count, 0);

    // Let the original fetch fail after a fallback wins. The worker must handle its rejection.
    network.reject(new Error("Original navigation eventually disconnected"));
    await settle();
    assert.strictEqual(await selected, result);
  }
});

test("timely sign-in and Retry-After responses win unchanged and clear the launch deadline", async () => {
  const timers = manualTimers();
  const app = fixture({ timers });
  await app.lifetime("install");
  for (const url of [scope, scope + "index.html", offlinePage]) {
    for (const response of [
      networkResponse(scope + "login", "Sign in", "text/html", { status: 303, headers: { Location: scope + "login" } }),
      networkResponse(url, "Sign in required", "text/html", { status: 401 }),
      networkResponse(url, "Retry later", "text/html", { status: 503, headers: { "Retry-After": "120" } }),
    ]) {
      const network = Promise.withResolvers();
      app.state.network = () => network.promise;
      const selected = app.request(url, { mode: "navigate" });
      assert.equal(timers.count, 1);
      timers.advance(4_999);
      network.resolve(response);
      assert.strictEqual(await selected, response);
      assert.equal(timers.count, 0);
    }
  }
});

test("timely headers clear the deadline without waiting for the response body", async () => {
  const timers = manualTimers();
  const app = fixture({ timers });
  await app.lifetime("install");
  const network = Promise.withResolvers();
  const body = Promise.withResolvers();
  app.state.network = () => network.promise;
  const response = networkResponse(scope, new ReadableStream({ start(controller) {
    return body.promise.then((text) => {
      controller.enqueue(new TextEncoder().encode(text));
      controller.close();
    });
  } }), "text/html");
  const selected = app.request(scope, { mode: "navigate" });
  let answered = false;
  selected.then(() => { answered = true; }, () => { answered = true; });
  timers.advance(4_999);
  network.resolve(response);
  await settle();
  assert.equal(answered, true);
  assert.strictEqual(await selected, response);
  assert.equal(timers.count, 0);
  timers.advance(10_000);
  body.resolve("Online page finished streaming");
  assert.equal(await (await selected).text(), "Online page finished streaming");
});

test("a timely network error clears the launch deadline and uses the prepared shell", async () => {
  const timers = manualTimers();
  const app = fixture({ timers });
  await app.lifetime("install");
  const network = Promise.withResolvers();
  app.state.network = () => network.promise;
  const selected = app.request(scope, { mode: "navigate" });
  assert.equal(timers.count, 1);
  timers.advance(1_000);
  network.reject(new Error("Connection dropped"));
  const redirect = await selected;
  assert.equal(redirect.headers.get("Location"), offlinePage);
  assert.equal(timers.count, 0);
});

test("without an available verified shell the deadline keeps waiting for the original network result", async () => {
  for (const url of [scope, scope + "index.html", offlinePage]) {
    const timers = manualTimers();
    const app = fixture({ timers });
    await app.lifetime("install");
    if (url === offlinePage) app.state.failMatch = true;
    else app.stores.get(shellCache).delete(offlinePage);
    const network = Promise.withResolvers();
    app.state.network = () => network.promise;
    const selected = app.request(url, { mode: "navigate" });
    let answered = false;
    selected.then(() => { answered = true; }, () => { answered = true; });
    assert.equal(timers.count, 1);
    timers.advance(5_000);
    await settle();
    assert.equal(answered, false, url);
    assert.equal(timers.count, 0);

    if (url.endsWith("index.html")) {
      const failure = new Error("Original navigation failed after the deadline");
      network.reject(failure);
      await assert.rejects(selected, (error) => error === failure);
    } else {
      const late = networkResponse(url, "Late online page", "text/html");
      network.resolve(late);
      assert.strictEqual(await selected, late);
    }
  }
});

test("API and nonlaunch requests never start a navigation deadline", async () => {
  const timers = manualTimers();
  const app = fixture({ timers });
  await app.lifetime("install");
  const before = app.calls.length;
  assert.equal(app.request(scope + "api/log", { mode: "navigate" }), undefined);
  assert.equal(app.request(scope + "api/log", { referrer: offlinePage }), undefined);
  assert.equal(app.request(scope + "api/schedule", { method: "POST", mode: "navigate" }), undefined);
  assert.equal(app.request(scope + "login", { mode: "navigate" }), undefined);
  assert.equal(app.request(offlinePage + "?retry=1", { mode: "navigate" }), undefined);
  timers.advance(5_000);
  assert.equal(timers.count, 0);
  assert.equal(app.calls.length, before);
});

test("a prepared shell opens after a gateway outage or a rejected fetch", async () => {
  const app = fixture();
  await app.lifetime("install");
  for (const status of [502, 503, 504, null]) {
    app.state.network = (url) => {
      if (status === null) throw new Error("offline");
      return networkResponse(url, "Gateway unavailable", "text/html", { status });
    };
    for (const url of [scope, scope + "index.html"]) {
      const redirect = await app.request(url, { mode: "navigate" });
      assert.equal(redirect.status, 302, `offline redirect after ${status}`);
      assert.equal(redirect.headers.get("Location"), offlinePage);
    }
    const offline = await app.request(offlinePage, { mode: "navigate" });
    assert.equal(offline.status, 200);
    assert.equal(await offline.text(), shellMarker);
  }
  const online = networkResponse(scope, "Connected again", "text/html");
  app.state.network = () => online;
  assert.equal(await app.request(scope, { mode: "navigate" }), online);
});

test("an unavailable shell cache leaves gateway responses and fetch errors intact", async () => {
  const app = fixture();
  await app.lifetime("install");
  app.stores.get(shellCache).delete(offlinePage);
  for (const failMatch of [false, true]) {
    app.state.failMatch = failMatch;
    for (const url of [scope, scope + "index.html", offlinePage]) {
      for (const status of [502, 503, 504]) {
        const online = networkResponse(url, "Gateway unavailable", "text/html", { status });
        app.state.network = () => online;
        assert.equal(await app.request(url, { mode: "navigate" }), online);
      }
      app.state.network = () => { throw new Error("offline"); };
      await assert.rejects(app.request(url, { mode: "navigate" }), /offline/);
    }
  }
});

test("restricted cache serves the offline client without intercepting arbitrary traffic", async () => {
  const app = fixture();
  await app.lifetime("install");
  app.state.network = (url) => networkResponse(url, "Unauthenticated", "text/plain", { status: 401 });
  const css = scope + "style.css";
  const script = scope + "core.js";
  assert.equal(await (await app.request(css, { referrer: offlinePage })).text(), css);
  assert.equal(await (await app.request(script, { clientId: "offline-tab" })).text(), script);
  assert.equal((await app.request(script, { referrer: scope })).status, 401);
  assert.equal((await app.request(script, { clientId: "main-tab" })).status, 401);
  assert.equal(app.request(script, { method: "POST" }), undefined);
  assert.equal(app.request(script, { headers: { Range: "bytes=0-100" } }), undefined);
  assert.equal(app.request(script + "?v=1", { referrer: offlinePage }), undefined);
  assert.equal(app.request(scope + "app.js", { referrer: offlinePage }), undefined);
  assert.equal(app.request(scope + "api/log", { referrer: offlinePage }), undefined);
  assert.equal(app.request(scope + "login", { mode: "navigate" }), undefined);
  assert.equal(app.request(scope + "logout", { mode: "navigate" }), undefined);
  assert.equal(app.request(scope + "api/log", { mode: "navigate" }), undefined);
  assert.equal(app.request(offlinePage + "?retry=1", { mode: "navigate" }), undefined);
  assert.equal(app.request(scope, { method: "POST", mode: "navigate" }), undefined);
  assert.equal(app.request("https://external.example/core.js", { referrer: offlinePage }), undefined);
});

test("the Quick Workout shell assets are exact static URLs, with no live search or journal caching", async () => {
  const app = fixture();
  await app.lifetime("install");
  app.state.network = () => { throw new Error("offline"); };
  for (const asset of quickAssets) {
    const url = scope + asset;
    assert.equal(await (await app.request(url, { clientId: "offline-tab" })).text(), url);
    await assert.rejects(app.request(url, { clientId: "main-tab" }), /offline/);
    assert.equal(app.request(`${url}?search=bench`, { referrer: offlinePage }), undefined);
    assert.equal(app.request(url, { referrer: offlinePage, method: "POST" }), undefined);
  }
  for (const url of ["data/catalog.json", "api/offline-workouts", "api/log?search=bench"]) {
    assert.equal(app.request(scope + url, { referrer: offlinePage }), undefined);
  }
});

test("the verified offline page remains paired with its cached assets online", async () => {
  const app = fixture();
  await app.lifetime("install");
  app.state.network = (url) => networkResponse(url, "Next release", "text/html");
  assert.equal(await (await app.request(scope, { mode: "navigate" })).text(), "Next release");
  assert.equal(await (await app.request(offlinePage, { mode: "navigate" })).text(), shellMarker);
});

test("offline media is optional and status is unavailable until an explicit download", async () => {
  const manifest = demoManifest();
  const app = fixture({ manifest });
  const expected = {
    ok: true, supported: true, available: false, retained: false,
    bytes: viewerBody.length + models.length * modelBody.length, models: models.length,
  };
  await app.lifetime("install");
  assert.deepEqual(await app.media("status"), expected);
  assert.ok(demoUrls.every((url) => !app.calls.some((call) => call.url === url)));
  assert.deepEqual(await app.media("download"), { ...expected, available: true });
  assert.ok(demoUrls.every((url) => app.calls.some((call) =>
    call.url === url && call.options.cache === "no-store" &&
    call.options.credentials === "same-origin" && call.options.redirect === "error")));
  const downloaded = app.stores.get(demoCache);
  assert.deepEqual([...downloaded.keys()], [...demoUrls, demoMarker]);
  assert.deepEqual(await app.media("status"), { ...expected, available: true });
  assert.ok(app.stores.has(shellCache));
});

test("missing and invalid media manifests disable media without disabling the standard shell", async () => {
  const manifest = demoManifest();
  const variants = [
    [],
    [manifest[1]],
    [...manifest, manifest[1]],
    [...manifest, ["api/log", 32, "a".repeat(64)]],
    [manifest[0], ["https://external.example/model.glb", 32, "a".repeat(64)]],
    [manifest[0], [manifest[1][0], 2 * 1024 * 1024 + 1, manifest[1][2]]],
    [manifest[0], [manifest[1][0], 300, "bad digest"]],
    [manifest[0], null],
  ];
  for (const candidate of variants) {
    const app = fixture({ manifest: candidate });
    await app.lifetime("install");
    const expected = { ok: true, supported: false, available: false, retained: false, bytes: 0, models: 0 };
    assert.deepEqual(await app.media("status"), expected);
    assert.deepEqual(await app.media("download"), expected);
    assert.ok(app.stores.has(shellCache));
    assert.ok(!app.stores.has(demoCache));
    assert.equal(app.request(viewer, { clientId: "offline-tab" }), undefined);
  }
});

test("scoped downloads deduplicate shared demos, keep old workers from widening the selection, and restrict offline playback", async () => {
  const clipModels = { squat: new URL(models[0]).pathname.slice(1), knee: new URL(models[0]).pathname.slice(1) };
  const app = fixture({ manifest: demoManifest(), clipModels });
  const options = { selection: ["squat", "knee", "custom-without-demo", "squat"] };
  const first = await app.media("status", options);
  assert.equal(first.models, 1);
  assert.equal(first.bytes, viewerBody.length + modelBody.length);
  assert.equal(first.savedAvailable, false);

  assert.equal((await app.media("download")).available, true);
  const savedFull = await app.media("status", options);
  assert.equal(savedFull.savedAll, true);
  assert.equal(savedFull.savedModels, models.length);
  assert.equal(savedFull.available, false);
  const requestCount = app.calls.length;
  const selected = await app.media("download", options);
  assert.deepEqual(selected, { ...first, available: true, savedAvailable: true, savedBytes: first.bytes, savedModels: 1 });
  assert.equal(app.calls.length, requestCount);
  assert.ok(!app.stores.has(demoCache));

  const [name, cache] = [...app.stores.entries()].find(([key]) => key.startsWith(demoCachePrefix));
  // A stray model that isn't in the ready selection must never become available offline.
  cache.set(models[1], staticResponse(models[1]));
  const restarted = fixture({ manifest: demoManifest(), stored: app.stores, clipModels });
  restarted.state.network = (url) => networkResponse(url, "Sign in", "text/plain", { status: 401 });
  assert.equal((await restarted.media("download")).supported, false);
  assert.equal((await restarted.media("status", { selection: ["knee"] })).available, true);
  assert.equal((await restarted.request(models[0], { clientId: "offline-tab" })).status, 200);
  assert.equal((await restarted.request(models[1], { clientId: "offline-tab" })).status, 401);
  assert.equal((await restarted.request(models[0], { clientId: "home-tab" })).status, 401);
  assert.ok(restarted.stores.has(name));
});

test("a 32 MiB selection fits and one extra byte leaves smaller downloads available", async () => {
  const limitBytes = 32 * 1024 * 1024;
  const maxFileBytes = 2 * 1024 * 1024;
  const manifest = demoManifest().slice(0, 2);
  const originalBytes = viewerBody.length + modelBody.length;
  const large = Array.from({ length: 16 }, (_, index) => [
    `animations/large-${index}.glb`, index === 15 ? maxFileBytes - originalBytes : maxFileBytes, manifest[1][2],
  ]);
  const clipModels = { squat: manifest[1][0], ...Object.fromEntries(large.map(([file], index) => [`extra-${index}`, file])) };
  const within = fixture({ manifest: [...manifest, ...large], clipModels });
  for (const selection of [null, Object.keys(clipModels)]) {
    const quote = await within.media("status", { selection });
    assert.equal(quote.limitBytes, limitBytes);
    assert.equal(quote.bytes, limitBytes);
    assert.equal(quote.supported, true);
  }
  assert.equal(within.calls.length, 0);

  large.at(-1)[1] += 1;
  const app = fixture({ manifest: [...manifest, ...large], clipModels });
  for (const selection of [null, Object.keys(clipModels)]) {
    const rejected = await app.media("download", { selection });
    assert.equal(rejected.bytes, limitBytes + 1);
    assert.equal(rejected.supported, false);
    assert.equal(rejected.savedAvailable, false);
  }
  assert.equal(app.calls.length, 0);
  const small = await app.media("download", { selection: ["squat"] });
  assert.equal(small.available, true);
  assert.equal(small.models, 1);
  assert.deepEqual(app.calls.map(({ url }) => url), [viewer, models[0]]);
});

test("a failed and then competing replacement leaves only a complete explicitly selected pack", async () => {
  const clipModels = { squat: new URL(models[0]).pathname.slice(1), row: new URL(models[1]).pathname.slice(1) };
  const app = fixture({ manifest: demoManifest(), clipModels });
  const original = { selection: ["squat"] };
  const next = { selection: ["row"] };
  assert.equal((await app.media("download", original)).available, true);
  app.state.network = (url) => networkResponse(url, new Uint8Array(modelBody.length), "model/gltf-binary");
  assert.equal((await app.media("download", next)).ok, false);
  assert.equal((await app.media("status", original)).available, true);

  app.state.network = (url) => staticResponse(url);
  const exerciseTab = app.media("download", next);
  const planTab = app.media("download", original);
  assert.equal((await exerciseTab).available, true);
  assert.equal((await planTab).available, true);
  assert.equal((await app.media("status", original)).available, true);
  assert.equal((await app.media("status", next)).available, false);
  assert.equal([...app.stores.keys()].filter((name) => name.startsWith(demoCachePrefix)).length, 1);
});

test("only exact un-ranged media requests from the offline page can use the media cache", async () => {
  const app = fixture({ manifest: demoManifest() });
  assert.equal((await app.media("download", { url: scope })).available, true);
  app.state.network = (url) => networkResponse(url, "Sign in", "text/plain", { status: 401 });
  const offlineViewer = await app.request(viewer, { clientId: "offline-tab", referrer: scope + "workouts.js" });
  assert.equal(await offlineViewer.text(), viewerBody.toString());
  const offlineModel = await app.request(models[0], { clientId: "offline-tab", referrer: viewer });
  assert.deepEqual(new Uint8Array(await offlineModel.arrayBuffer()), modelBody);
  assert.equal(offlineModel.headers.get("Content-Type"), "model/gltf-binary");
  assert.equal(offlineModel.headers.get("Content-Encoding"), null);
  assert.equal(offlineModel.headers.get("Content-Length"), String(modelBody.length));
  assert.equal((await app.request(viewer, { referrer: offlinePage })).status, 200);
  assert.equal((await app.request(viewer, { clientId: "main-tab", referrer: offlinePage })).status, 401);
  assert.equal((await app.request(viewer, { clientId: "main-tab" })).status, 401);
  assert.equal((await app.request(viewer, { referrer: offlinePage + "?relogin=1" })).status, 401);
  for (const [url, options] of [
    [viewer + "?v=1", {}], [models[0], { method: "HEAD" }],
    [models[0], { headers: { Range: "bytes=0-8" } }], [models[0], { mode: "navigate" }],
    [scope + "animations/other.glb", {}], [scope + "api/log", {}],
    [scope + "api/v1/health/batches", {}], [scope + "data/catalog.json", {}],
    [demoMarker, {}], ["https://elsewhere.example/animations/viewer.js", {}],
  ]) {
    assert.equal(app.request(url, { referrer: offlinePage, ...options }), undefined, url);
  }
});

test("wrong status, location, MIME, length, checksum, or GLB header cannot leave a partial pack", async () => {
  const otherBytes = modelBody.slice();
  otherBytes[otherBytes.length - 2] ^= 1;
  const badHeader = modelBody.slice();
  badHeader[4] = 4;
  const badModelManifest = demoManifest(new Map([...demoPayload, [models[1], badHeader]]));
  const variants = [
    { response: () => networkResponse(models[1], modelBody, "model/gltf-binary", { status: 401 }) },
    { response: () => networkResponse(models[1], modelBody, "text/html") },
    { response: () => networkResponse(models[1], modelBody, "model/gltf-binary", { redirected: true }) },
    { response: () => networkResponse(scope + "login", modelBody, "model/gltf-binary") },
    { response: () => networkResponse(models[1], modelBody.slice(0, -1), "model/gltf-binary") },
    { response: () => networkResponse(models[1], new ReadableStream({
      start(controller) {
        controller.enqueue(modelBody);
        controller.enqueue(new Uint8Array(1));
        controller.close();
      },
    }), "model/gltf-binary") },
    { response: () => networkResponse(models[1], otherBytes, "model/gltf-binary") },
    { manifest: badModelManifest, response: () => networkResponse(models[1], badHeader, "model/gltf-binary") },
  ];
  for (const { manifest, response } of variants) {
    const app = fixture({ manifest: manifest ?? demoManifest() });
    await app.lifetime("install");
    app.state.network = (url) => url === models[1] ? response() : staticResponse(url);
    const rejected = await app.media("download");
    assert.equal(rejected.ok, false);
    assert.match(rejected.error, /could not be saved/);
    assert.equal(app.stores.has(demoCache), false);
    assert.equal(app.stores.has(shellCache), true);
    assert.equal((await app.media("status")).available, false);
  }
});

test("quota failure preserves the shell and a later media download can retry", async () => {
  const app = fixture({ manifest: demoManifest() });
  await app.lifetime("install");
  app.state.failMediaPut = true;
  assert.equal((await app.media("download")).ok, false);
  assert.equal(app.stores.has(demoCache), false);
  assert.equal(app.stores.has(shellCache), true);
  app.state.failMediaPut = false;
  assert.equal((await app.media("download")).available, true);
});

test("activation keeps only the newest completed same-scope prior pack and removal works without a manifest", async () => {
  const earliest = await downloadedPack(new Map([[viewer, viewerBody], [models[0], modelBody]]));
  const latest = await downloadedPack(new Map([[viewer, viewerBody], [models[1], modelBody]]));
  const partial = demoCachePrefix + "f".repeat(64);
  const malformed = demoCachePrefix + "previous";
  const nested = demoCachePrefix + "foreign/:" + "a".repeat(64);
  const sibling = "fitness-log-offline-media:/other/:" + "b".repeat(64);
  const foreignMarker = (appPath) => new Map([[scope + `${appPath}/.offline-media-ready`, new Response("1")]]);
  const stored = new Map([
    [earliest.cacheName, earliest.cache], [latest.cacheName, latest.cache],
    [partial, new Map([[viewer, new Response(viewerBody)]])],
    [demoCache, new Map([[viewer, new Response(viewerBody)]])],
    [malformed, new Map([[demoMarker, new Response("1")]])],
    [nested, foreignMarker(":foreign")], [sibling, foreignMarker("other")], ["another-app", new Map()],
  ]);
  const app = fixture({ manifest: demoManifest(), stored });
  await app.lifetime("install");
  assert.ok(stored.has(earliest.cacheName));
  await app.lifetime("activate");
  assert.deepEqual([...stored.keys()], [latest.cacheName, nested, sibling, "another-app", shellCache]);
  const status = await app.media("status");
  assert.equal(status.available, false);
  assert.equal(status.retained, true);

  const unsupported = fixture({ stored });
  const unavailable = { ok: true, supported: false, available: false, retained: true, bytes: 0, models: 0 };
  assert.deepEqual(await unsupported.media("status"), unavailable);
  assert.deepEqual(await unsupported.media("download"), unavailable);
  stored.set(partial, new Map());
  const removed = { ...unavailable, retained: false };
  assert.deepEqual(await unsupported.media("remove"), removed);
  assert.deepEqual(await unsupported.media("remove"), removed);
  assert.deepEqual([...stored.keys()], [nested, sibling, "another-app", shellCache]);
  unsupported.state.network = () => { throw new Error("offline"); };
  assert.equal(await (await unsupported.request(offlinePage, { mode: "navigate" })).text(), shellMarker);
});

test("concurrent requests never serve staged media and duplicate downloads share one completed pack", async () => {
  const app = fixture({ manifest: demoManifest() });
  const { promise: held, resolve: release } = Promise.withResolvers();
  const { promise: started, resolve: writing } = Promise.withResolvers();
  let downloadCount = 0;
  app.state.network = (url, options) => {
    if (url === models[1] && options?.signal) {
      downloadCount += 1;
      writing();
      return held.then(() => staticResponse(url));
    }
    if (!options?.signal) return networkResponse(url, "No network asset", "text/plain", { status: 503 });
    return staticResponse(url);
  };
  const first = app.media("download");
  await started;
  assert.equal(app.stores.get(demoCache).size, 2);
  assert.equal((await app.media("status")).available, false);
  assert.equal((await app.request(viewer, { clientId: "offline-tab" })).status, 503);
  const duplicate = app.media("download");
  const removal = app.media("remove");
  release();
  assert.equal((await first).available, true);
  assert.equal((await duplicate).available, true);
  assert.equal(downloadCount, 1);
  assert.equal((await removal).available, false);
  assert.equal(app.stores.has(demoCache), false);
});

test("an interrupted or evicted media pack is never served and is recoverable on re-download", async () => {
  const manifest = demoManifest();
  const first = fixture({ manifest });
  await first.media("download");
  for (const missing of [demoMarker, models[1]]) {
    first.stores.get(demoCache).delete(missing);
    const restarted = fixture({ manifest, stored: first.stores });
    assert.equal((await restarted.media("status")).available, false);
    restarted.state.network = (url, options) => options?.signal
      ? staticResponse(url) : networkResponse(url, "Offline", "text/plain", { status: 503 });
    assert.equal((await restarted.request(viewer, { clientId: "offline-tab" })).status, 503);
    assert.equal((await restarted.media("download")).available, true);
  }
});

test("shell updates reuse intact media and unsupported manifests preserve completed downloads", async () => {
  const manifest = demoManifest();
  const original = fixture({ manifest });
  await original.lifetime("install");
  assert.equal((await original.media("download")).available, true);
  const older = await downloadedPack(new Map([[viewer, viewerBody], [models[0], modelBody]]));
  original.stores.set(older.cacheName, older.cache);

  const shellUpdate = fixture({ manifest, stored: original.stores, shellVersion: "v2" });
  await shellUpdate.lifetime("install");
  await shellUpdate.lifetime("activate");
  assert.equal(shellUpdate.stores.has(shellCache), false);
  assert.equal(shellUpdate.stores.has(demoCache), true);
  assert.equal(shellUpdate.stores.has(older.cacheName), false);
  assert.deepEqual(await shellUpdate.media("status"), {
    ok: true, supported: true, available: true, retained: false,
    bytes: viewerBody.length + models.length * modelBody.length, models: models.length,
  });
  const quote = await shellUpdate.media("status", { selection: null });
  assert.equal(quote.limitBytes, 32 * 1024 * 1024);
  assert.equal(quote.available, true);
  assert.equal(quote.savedAll, true);
  assert.equal((await shellUpdate.media("download")).available, true);
  assert.ok(demoUrls.every((url) => !shellUpdate.calls.some((call) => call.url === url)));

  const incompleteRelease = fixture({ stored: original.stores, shellVersion: "v3" });
  await incompleteRelease.lifetime("activate");
  const unsupported = { ok: true, supported: false, available: false, retained: true, bytes: 0, models: 0 };
  assert.deepEqual(await incompleteRelease.media("status"), unsupported);
  assert.equal(incompleteRelease.stores.has(demoCache), true);
  const missingVersion = fixture({ manifest, mediaVersion: "unversioned" });
  assert.equal((await missingVersion.media("status")).supported, false);
});

test("a media update reuses unchanged bytes and keeps the previous pack until all current files are ready", async () => {
  const [unchanged, changed, added, removed] = models;
  const original = await downloadedPack(new Map([
    [viewer, viewerBody], [unchanged, modelBody], [changed, modelBody], [removed, modelBody],
  ]));
  assert.equal(original.cache.get(unchanged).url, "", "previous downloads store synthesized responses");
  const newViewer = Buffer.from("export const forms = { updated: true };");
  const newModel = modelBody.slice();
  newModel.set([0x7b, 0x20, 0x7d, 0x20], newModel.length - 4);
  const payload = new Map([[viewer, newViewer], [unchanged, modelBody], [changed, newModel], [added, modelBody]]);
  const updatedManifest = demoManifest(payload);
  const updatedCache = demoCachePrefix + manifestVersion(updatedManifest);
  const mediaUpdate = fixture({ manifest: updatedManifest, stored: original.stores, shellVersion: "v4" });
  await mediaUpdate.lifetime("activate");
  assert.equal(mediaUpdate.stores.has(original.cacheName), true);
  const pendingStatus = {
    ok: true, supported: true, available: false, retained: true,
    bytes: newViewer.length + 3 * modelBody.length, models: 3,
  };
  assert.deepEqual(await mediaUpdate.media("status"), pendingStatus);

  const { promise: paused, resolve: resume } = Promise.withResolvers();
  const { promise: started, resolve: notify } = Promise.withResolvers();
  mediaUpdate.state.network = (url, options) => {
    if (!options?.signal) return networkResponse(url, "Offline", "text/plain", { status: 503 });
    if (url !== added) return payloadResponse(url, payload);
    notify();
    return paused.then(() => payloadResponse(url, payload));
  };
  const download = mediaUpdate.media("download");
  try {
    assert.equal(await Promise.race([started.then(() => true), download.then(() => false)]), true);
    assert.deepEqual(await mediaUpdate.media("status"), pendingStatus);
    assert.equal(mediaUpdate.stores.has(original.cacheName), true);
    assert.equal(mediaUpdate.stores.get(updatedCache).has(demoMarker), false);
    for (const url of [viewer, unchanged, changed]) {
      assert.equal((await mediaUpdate.request(url, { clientId: "offline-tab" })).status, 503);
    }
    assert.equal(mediaUpdate.request(removed, { clientId: "offline-tab" }), undefined);
  } finally {
    resume();
  }
  assert.deepEqual(await download, { ...pendingStatus, available: true, retained: false });
  assert.deepEqual(mediaUpdate.calls.filter(({ options }) => options?.signal).map(({ url }) => url), [viewer, changed, added]);
  assert.equal(mediaUpdate.stores.has(original.cacheName), false);
  assert.equal(await (await mediaUpdate.request(viewer, { clientId: "offline-tab" })).text(), newViewer.toString());
  assert.deepEqual(new Uint8Array(await (await mediaUpdate.request(changed, { clientId: "offline-tab" })).arrayBuffer()), newModel);
});

test("wrong MIME and checksum in a retained pack trigger refetch, and failed updates can retry", async () => {
  const [wrongType, wrongHash, unchanged, added] = models;
  const payload = new Map([[viewer, viewerBody], [wrongType, modelBody], [wrongHash, modelBody], [unchanged, modelBody]]);
  const original = await downloadedPack(payload);
  original.cache.set(wrongType, new Response(modelBody, { headers: { "Content-Type": "text/plain" } }));
  const corrupt = modelBody.slice();
  corrupt.set([0x7b, 0x20, 0x7d, 0x20], corrupt.length - 4);
  original.cache.set(wrongHash, new Response(corrupt, { headers: { "Content-Type": "model/gltf-binary" } }));
  payload.set(added, modelBody);
  const manifest = demoManifest(payload);
  const cacheName = demoCachePrefix + manifestVersion(manifest);
  const app = fixture({ manifest, stored: original.stores });
  await app.lifetime("activate");
  app.state.network = (url) => url === wrongType
    ? networkResponse(url, modelBody, "text/plain") : payloadResponse(url, payload);
  assert.equal((await app.media("download")).ok, false);
  assert.equal(app.stores.has(cacheName), false);
  assert.equal(app.stores.has(original.cacheName), true);
  assert.equal((await app.media("status")).retained, true);

  app.state.network = (url) => payloadResponse(url, payload);
  app.state.failMediaPut = true;
  assert.equal((await app.media("download")).ok, false);
  assert.equal(app.stores.has(cacheName), false);
  assert.equal(app.stores.has(original.cacheName), true);
  assert.equal((await app.media("status")).available, false);
  assert.equal((await app.media("status")).retained, true);

  app.state.failMediaPut = false;
  app.calls.length = 0;
  const result = await app.media("download");
  assert.equal(result.available, true);
  assert.equal(result.retained, false);
  assert.deepEqual(app.calls.map(({ url }) => url), [wrongType, wrongHash, added]);
  assert.equal(app.stores.has(original.cacheName), false);
});

test("a retained model with a matching checksum but invalid GLB header is not reused", async () => {
  const model = models[0];
  const original = await downloadedPack(new Map([[viewer, viewerBody], [model, modelBody]]));
  const invalid = modelBody.slice();
  invalid[4] = 4;
  original.cache.set(model, new Response(invalid, { headers: { "Content-Type": "model/gltf-binary" } }));
  const payload = new Map([[viewer, viewerBody], [model, invalid]]);
  const manifest = demoManifest(payload);
  const cacheName = demoCachePrefix + manifestVersion(manifest);
  const app = fixture({ manifest, stored: original.stores });
  await app.lifetime("activate");
  app.state.network = (url) => payloadResponse(url, payload);
  assert.equal((await app.media("download")).ok, false);
  assert.deepEqual(app.calls.map(({ url }) => url), [model]);
  assert.equal(app.stores.has(cacheName), false);
  assert.equal(app.stores.has(original.cacheName), true);
  assert.equal((await app.media("status")).retained, true);
});

test("unexpected and unauthorized message sources cannot mutate the media cache", async () => {
  const app = fixture({ manifest: demoManifest() });
  await app.media("download");
  for (const options of [
    { url: scope + "login" }, { url: scope + "unrelated" }, { url: "https://external.example/" },
    { source: { type: "worker", url: offlinePage } }, { type: "other-action" }, { noPort: true },
  ]) {
    assert.equal(await app.media("remove", options), undefined);
  }
  assert.equal(await app.media("mutate"), undefined);
  assert.equal((await app.media("status")).available, true);
});
