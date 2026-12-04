const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../app/health-devices.js"), "utf8");
const core = fs.readFileSync(path.join(__dirname, "../app/core.js"), "utf8");
const healthView = fs.readFileSync(path.join(__dirname, "../app/health-view.js"), "utf8");
const markup = fs.readFileSync(path.join(__dirname, "../app/index.html"), "utf8");
const deviceId = "0123456789ABCDEFGHIJKL";
const code = "p1_" + "abcdefgh".repeat(4);
const clockStart = Date.parse("2026-03-16T10:00:00Z");
const expiresAt = "2026-03-16T10:10:00Z";

function setup({ protocol = "https:", clipboard = true } = {}) {
  const calls = [];
  const answers = [];
  const copies = [];
  const confirmations = [];
  const events = [];
  const timers = new Map();
  const lifecycle = new Map();
  const nodes = new Map();
  let visibilityChange;
  let nextTimer = 0;
  let now = clockStart;
  let confirmation = false;

  function element(tag = "") {
    const listeners = new Map();
    let text = "";
    return {
      tagName: tag.toUpperCase(), hidden: false, value: "", children: [], isConnected: true, open: false,
      get textContent() { return text + this.children.map((child) => child.textContent ?? child).join(""); },
      set textContent(value) { text = value; this.children = []; },
      classList: { toggle() {} },
      addEventListener(event, handler) { listeners.set(event, handler); },
      dispatch(event) { return listeners.get(event)?.({ target: this, currentTarget: this, preventDefault() {} }); },
      append(...children) { this.children.push(...children); },
      contains(target) { return this === target || this.children.some((child) => child.contains?.(target)); },
      replaceChildren(...children) {
        for (const previous of this.children) {
          if (previous.children?.includes(document.activeElement)) document.activeElement = document.body;
          for (const child of previous.children ?? []) child.isConnected = false;
        }
        text = "";
        this.children = children;
      },
      setAttribute() {},
      focus() { if (!this.disabled) document.activeElement = this; },
      select() { this.selected = true; },
      showModal() { this.open = true; },
      close() { this.open = false; queueMicrotask(() => this.dispatch("close")); },
    };
  }

  const document = { body: element(), createElement: element, getElementById: (id) => nodes.get(id) };
  document.activeElement = document.body;
  for (const match of markup.matchAll(/<[^<>]+\bid="([^"]+)"[^<>]*>/g)) {
    const id = match[1];
    assert(!nodes.has(id), "Duplicate DOM ID " + id);
    const node = element(match[0].match(/^<([a-z][a-z0-9-]*)/i)[1]);
    node.hidden = /\bhidden(?=\s|>)/.test(match[0]);
    nodes.set(id, node);
  }
  nodes.get("health-device-provider").value = "healthkit";
  const window = {
    location: { protocol, origin: protocol + "//example.test" },
    navigator: clipboard ? { clipboard: { async writeText(value) { copies.push(value); } } } : {},
    confirm(text) { confirmations.push(text); return confirmation; },
    MutationObserver: class {
      constructor(callback) { visibilityChange = callback; }
      observe() {}
    },
    fetch(url, options) {
      calls.push({ url, options });
      assert(answers.length, "Unexpected request for " + url);
      return Promise.resolve(answers.shift());
    },
    setTimeout(callback, delay) {
      const handle = ++nextTimer;
      timers.set(handle, { callback, at: now + delay });
      return handle;
    },
    clearTimeout(handle) { timers.delete(handle); },
    addEventListener(event, handler) { lifecycle.set(event, handler); },
    dispatchEvent(event) { events.push(event.type); },
  };
  class Clock extends Date {
    static now() { return now; }
  }
  const context = vm.createContext({ window, document, AbortController, AbortSignal, Event, URLSearchParams, Date: Clock });
  vm.runInContext(core, context);
  vm.runInContext(healthView, context);
  vm.runInContext(source, context);

  return {
    calls, copies, confirmations, events, document,
    get: (name) => nodes.get("health-device-" + name),
    coverage: (name) => nodes.get("health-coverage-" + name),
    configure: window.FitnessLog.configure,
    answers,
    answer(payload) { answers.push({ ok: true, async json() { return payload; } }); },
    confirm(allowed) { confirmation = allowed; },
    async shown(show = true) {
      nodes.get("settings-view").hidden = !show;
      visibilityChange();
      await new Promise(setImmediate);
    },
    advance(milliseconds) {
      now += milliseconds;
      for (const [handle, timer] of timers) {
        if (timer.at > now) continue;
        timers.delete(handle);
        timer.callback();
      }
    },
    leavePage() { lifecycle.get("pagehide")(); },
  };
}

test("owner entry loads health devices lazily and hides invitation creation on HTTP", async () => {
  const app = setup({ protocol: "http:" });
  assert.equal(app.calls.length, 0);
  app.answer({ enabled: true, devices: [] });
  await app.shown();
  assert.equal(app.calls[0].url, "./api/health-devices");
  assert.equal(app.calls[0].options.cache, "no-store");
  assert.equal(app.get("pair").hidden, true);
  assert.equal(app.get("https-note").hidden, false);
  assert.equal(app.get("empty").hidden, false);
});

const coverageEndpoint = "./api/health-coverage";
const reportingTimezone = "Europe/Rome";
const healthDate = "2026-03-16T08:00:00Z";
const revokedDevice = {
  deviceId, provider: "healthkit", registeredAt: healthDate, lastSync: healthDate, revokedAt: healthDate,
};

function coveragePeriod(timezone, metric, days, firstDate, lastDate) {
  return { timezone, days, firstDate, lastDate, metrics: [{ metric, days, firstDate, lastDate }] };
}

function assertCoverageRead(call, url) {
  assert.equal(call.url, url);
  assert.equal(call.options.credentials, "same-origin");
  assert.equal(call.options.cache, "no-store");
  assert.equal(call.options.method ?? "GET", "GET");
  assert.equal(call.options.body, undefined);
}

const readingsEndpoint = `${coverageEndpoint}/readings`;

function detailButton(app, index = 0, metricIndex = 0) {
  const section = app.coverage("results").children[index];
  const table = section.children[2];
  return table.children[1].children[metricIndex].children[0].children[0];
}

function readings(metric, values, fields = {}) {
  return { source: "journal", deviceId: null, timezone: null, metric, readings: values.map(([date, value]) => ({ date, value })),
    nextBefore: null, ...fields };
}

function deferAnswer(app) {
  let accept;
  app.answers.push(new Promise((resolve) => { accept = resolve; }));
  return (payload) => accept({ ok: true, async json() { return payload; } });
}

test("reads coverage only on request and presents the empty Journal state", async () => {
  const app = setup();
  app.answer({ enabled: true, devices: [] });
  await app.shown();
  assert.equal(app.calls.length, 1);
  app.answer({ source: "journal", deviceId: null, reportingTimezone, periods: [] });
  await app.coverage("open").dispatch("click");
  await new Promise(setImmediate);
  assert.equal(app.coverage("dialog").open, true);
  assert.equal(app.coverage("source").value, "");
  assertCoverageRead(app.calls[1], coverageEndpoint);
  assert.match(app.coverage("dialog").textContent + app.coverage("status").textContent +
    app.coverage("results").textContent, /no .*readings/i);
});

test("labels recorded metrics and keeps revoked devices available for historical coverage", async () => {
  const app = setup();
  app.answer({ enabled: true, devices: [revokedDevice] });
  await app.shown();
  app.answer({ source: "journal", deviceId: null, reportingTimezone, periods: [
    coveragePeriod(null, "workoutMinutes", 37, "2024-01-03", "2026-03-16"),
  ] });
  await app.coverage("open").dispatch("click");
  await new Promise(setImmediate);
  const journal = app.coverage("results").textContent;
  assert.match(journal, /Workout time/);
  assert.match(journal, /37 days with readings/);
  assert.match(journal, /2024/);
  assert.match(journal, /2026/);
  const source = app.coverage("source");
  assert.equal(source.children.find((choice) => choice.value === "")?.textContent, "Journal");
  const option = source.children.find((choice) => choice.value === deviceId);
  assert.match(option?.textContent, /Apple Health.*revoked/i);
  source.value = deviceId;
  app.answer({ source: "healthkit", deviceId, reportingTimezone, periods: [
    coveragePeriod("UTC", "sleepMinutes", 2, "2024-01-04", "2024-01-05"),
    coveragePeriod(reportingTimezone, "steps", 19, "2025-11-01", "2026-03-16"),
  ] });
  await source.dispatch("change");
  await new Promise(setImmediate);
  assertCoverageRead(app.calls[2], `${coverageEndpoint}?deviceId=${deviceId}`);
  const deviceCoverage = app.coverage("results").textContent;
  assert.match(deviceCoverage, /Steps/);
  assert.match(deviceCoverage, /Sleep/);
  assert.match(deviceCoverage, /19 days with readings/);
  assert.match(deviceCoverage, /Europe\/Rome/);
  assert.match(deviceCoverage, /UTC/);
  assert(deviceCoverage.indexOf(reportingTimezone) < deviceCoverage.indexOf("UTC"));
  assert.doesNotMatch(deviceCoverage, /Workout time/);
});

test("ignores coverage responses from a previous source or a closed dialog", async () => {
  const app = setup();
  app.answer({ enabled: true, devices: [revokedDevice] });
  await app.shown();
  let acceptJournal;
  app.answers.push(new Promise((resolve) => { acceptJournal = resolve; }));
  const journalRequest = app.coverage("open").dispatch("click");
  const source = app.coverage("source");
  source.value = deviceId;
  app.answer({ source: "healthkit", deviceId, reportingTimezone, periods: [
    coveragePeriod(reportingTimezone, "steps", 19, "2025-11-01", "2026-03-16"),
  ] });
  await source.dispatch("change");
  await new Promise(setImmediate);
  const deviceCoverage = app.coverage("results").textContent;
  assert.match(deviceCoverage, /Steps/);
  acceptJournal({ ok: true, async json() {
    return { source: "journal", deviceId: null, reportingTimezone, periods: [
      coveragePeriod(null, "sleepMinutes", 3, "2024-01-03", "2026-03-16"),
    ] };
  } });
  await journalRequest;
  await new Promise(setImmediate);
  assert.equal(app.coverage("results").textContent, deviceCoverage);

  let acceptClosed;
  app.answers.push(new Promise((resolve) => { acceptClosed = resolve; }));
  source.value = "";
  const closingRequest = source.dispatch("change");
  app.get("refresh").focus();
  app.coverage("dialog").close();
  await new Promise(setImmediate);
  assert.equal(app.document.activeElement, app.coverage("open"));
  acceptClosed({ ok: true, async json() {
    return { source: "journal", deviceId: null, reportingTimezone, periods: [
      coveragePeriod(null, "workoutMinutes", 37, "2024-01-03", "2026-03-16"),
    ] };
  } });
  await closingRequest;
  await new Promise(setImmediate);
  assert.equal(app.coverage("dialog").open, false);
  assert.equal(app.coverage("results").textContent, "");
  assert.equal(app.coverage("status").textContent, "");
});

test("reopening the Journal ignores its previous request and the delayed close event", async () => {
  const app = setup();
  app.answer({ enabled: true, devices: [] });
  await app.shown();
  let acceptPrevious;
  app.answers.push(new Promise((resolve) => { acceptPrevious = resolve; }));
  const previous = app.coverage("open").dispatch("click");
  app.coverage("dialog").close();
  app.answer({ source: "journal", deviceId: null, reportingTimezone, periods: [
    coveragePeriod(null, "steps", 13, "2024-01-03", "2026-03-16"),
  ] });
  await app.coverage("open").dispatch("click");
  const fresh = app.coverage("results").textContent;
  assert.match(fresh, /Steps/);
  acceptPrevious({ ok: true, async json() {
    return { source: "journal", deviceId: null, reportingTimezone, periods: [] };
  } });
  await previous;
  assert.equal(app.coverage("dialog").open, true);
  assert.equal(app.coverage("results").textContent, fresh);
  assert.equal(app.coverage("status").textContent, "");
});

test("Journal readings page over saved days, jump inclusively, and return focus to the selected metric", async () => {
  const app = setup();
  app.answer({ enabled: true, devices: [] });
  await app.shown();
  const first = "2024-01-03";
  const last = "2024-04-30";
  app.answer({ source: "journal", deviceId: null, reportingTimezone, periods: [coveragePeriod(null, "steps", 31, first, last)] });
  await app.coverage("open").dispatch("click");
  assert.equal(app.calls.length, 2);
  const many = Array.from({ length: 30 }, (_, index) => [`2024-04-${String(30 - index).padStart(2, "0")}`, 10_000 - index]);
  const nextBefore = "2024-04-01";
  const recent = readings("steps", many, { nextBefore });
  const oldest = readings("steps", [[first, 0]]);
  const button = detailButton(app);
  app.answer(recent);
  await button.dispatch("click");
  assertCoverageRead(app.calls.at(-1), `${readingsEndpoint}?metric=steps`);
  assert.equal(app.document.activeElement, app.coverage("detail-title"));
  assert.equal(app.coverage("results").hidden, true);
  assert.equal(app.coverage("detail").hidden, false);
  assert.equal(app.coverage("detail-source").textContent, "Journal");
  assert.equal(app.coverage("reading-rows").children.length, 30);
  assert.match(app.coverage("reading-rows").textContent, /30 Apr 202410,000/);
  assert.equal(app.coverage("newer").disabled, true);
  assert.equal(app.coverage("older").disabled, false);
  assert.equal(app.coverage("jump-date").min, first);
  assert.equal(app.coverage("jump-date").max, last);

  app.answer(oldest);
  app.coverage("older").focus();
  await app.coverage("older").dispatch("click");
  assertCoverageRead(app.calls.at(-1), `${readingsEndpoint}?metric=steps&before=${nextBefore}`);
  assert.equal(app.coverage("older").disabled, true);
  assert.equal(app.document.activeElement, app.coverage("detail-title"));
  assert.equal(app.coverage("reading-rows").children[0].children[1].textContent, "0");
  app.answer(recent);
  await app.coverage("newer").dispatch("click");
  assertCoverageRead(app.calls.at(-1), `${readingsEndpoint}?metric=steps`);
  assert.equal(app.coverage("jump-date").value, last);

  app.coverage("jump-date").value = "2024-02-30";
  const before = app.calls.length;
  await app.coverage("jump").dispatch("submit");
  assert.equal(app.calls.length, before);
  app.coverage("jump-date").value = "2024-02-01";
  app.answer(oldest);
  await app.coverage("jump").dispatch("submit");
  assertCoverageRead(app.calls.at(-1), `${readingsEndpoint}?metric=steps&through=2024-02-01`);
  assert.match(app.coverage("reading-status").textContent, /1 reading.*3 Jan 2024/);
  assert.equal(app.coverage("newer").textContent, "Latest readings");
  app.answer(recent);
  await app.coverage("newer").dispatch("click");
  assertCoverageRead(app.calls.at(-1), `${readingsEndpoint}?metric=steps`);
  assert.equal(app.coverage("jump-date").value, last);
  app.coverage("back").dispatch("click");
  assert.equal(app.document.activeElement, button);
  assert.equal(app.coverage("detail").hidden, true);
  assert.equal(app.coverage("results").hidden, false);
  assert.equal(app.coverage("reading-rows").textContent, "");
  assert.equal(app.coverage("jump-date").value, "");
});

test("paired readings keep their exact reporting zone, reject mismatched data and apply display units", async () => {
  const app = setup();
  app.configure({ timezone: reportingTimezone, units: "imperial" });
  app.answer({ enabled: true, devices: [revokedDevice] });
  await app.shown();
  app.answer({ source: "journal", deviceId: null, reportingTimezone, periods: [] });
  await app.coverage("open").dispatch("click");

  const date = "2024-01-03";
  const source = app.coverage("source");
  const newYork = "America/New_York";
  const current = coveragePeriod(reportingTimezone, "sleepDeepMinutes", 1, date, date);
  const original = coveragePeriod(newYork, "sleepDeepMinutes", 1, date, date);
  original.metrics.push({ metric: "waistCm", days: 1, firstDate: date, lastDate: date });
  original.metrics.push({ metric: "weightKg", days: 1, firstDate: date, lastDate: date });
  source.value = deviceId;
  app.answer({ source: "healthkit", deviceId, reportingTimezone, periods: [current, original] });
  await source.dispatch("change");

  const zone = { source: "healthkit", deviceId, timezone: newYork };
  const suffix = `&deviceId=${deviceId}&timezone=America%2FNew_York`;
  const sleepButton = detailButton(app, 1);
  assert.equal(sleepButton.textContent, "Sleep stage · Deep");
  app.answer(readings("sleepDeepMinutes", [[date, 85]], { ...zone, timezone: reportingTimezone }));
  await sleepButton.dispatch("click");
  assertCoverageRead(app.calls.at(-1), `${readingsEndpoint}?metric=sleepDeepMinutes${suffix}`);
  assert.match(app.coverage("detail-source").textContent, /Apple Health · GHIJKL · America\/New_York/);
  assert.match(app.coverage("reading-status").textContent, /Could not load/);
  assert.equal(app.coverage("readings").hidden, true);
  assert.equal(app.coverage("retry").hidden, false);
  app.answer(readings("sleepDeepMinutes", [[date, 85]], zone));
  await app.coverage("retry").dispatch("click");
  assertCoverageRead(app.calls.at(-1), `${readingsEndpoint}?metric=sleepDeepMinutes${suffix}`);
  assert.match(app.coverage("reading-rows").textContent, /1 h 25 min/);
  app.coverage("back").dispatch("click");
  assert.equal(app.document.activeElement, sleepButton);

  app.answer(readings("waistCm", [[date, 80]], zone));
  await detailButton(app, 1, 1).dispatch("click");
  assert.match(app.coverage("reading-rows").textContent, /31.5 in/);
  app.coverage("back").dispatch("click");
  app.answer(readings("weightKg", [[date, 76]], zone));
  await detailButton(app, 1, 2).dispatch("click");
  assert.match(app.coverage("reading-rows").textContent, /167.55 lb/);
  app.coverage("back").dispatch("click");
  app.configure({ timezone: reportingTimezone, units: "metric" });
  app.answer(readings("weightKg", [[date, 76.4545]], zone));
  await detailButton(app, 1, 2).dispatch("click");
  assert.match(app.coverage("reading-rows").textContent, /76.4545 kg/);
});

test("only Health Connect offers recorded total energy and shows coverage alongside each reading", async () => {
  const app = setup();
  const android = { ...revokedDevice, deviceId: "ZYXWVUTSRQPONMLKJIHGFE", provider: "health-connect" };
  const oldest = "2026-10-23";
  const newest = "2026-10-25";
  function period(timezone) {
    const data = coveragePeriod(timezone, "totalEnergyKcal", 3, oldest, newest);
    data.metrics.push(...["coverageSeconds", "reportingDaySeconds", "totalEnergyCoverageSeconds", "workoutMinutes"].map((metric) =>
      ({ metric, days: 3, firstDate: oldest, lastDate: newest })));
    return data;
  }

  app.answer({ enabled: true, devices: [revokedDevice, android] });
  await app.shown();
  app.answer({ source: "journal", deviceId: null, reportingTimezone, periods: [period(null)] });
  await app.coverage("open").dispatch("click");
  assert.match(app.coverage("results").textContent, /Workout time/);
  assert.doesNotMatch(app.coverage("results").textContent, /total energy|coverage seconds|reporting day seconds/i);

  const source = app.coverage("source");
  source.value = deviceId;
  app.answer({ source: "healthkit", deviceId, reportingTimezone, periods: [period(reportingTimezone)] });
  await source.dispatch("change");
  assert.match(app.coverage("results").textContent, /Workout time/);
  assert.doesNotMatch(app.coverage("results").textContent, /total energy|coverage seconds|reporting day seconds/i);

  source.value = android.deviceId;
  const scope = { source: android.provider, deviceId: android.deviceId };
  app.answer({ ...scope, reportingTimezone, periods: [period(reportingTimezone)] });
  await source.dispatch("change");
  assert.doesNotMatch(app.coverage("results").textContent, /coverage seconds|reporting day seconds/i);
  const metric = detailButton(app);
  assert.equal(metric.textContent, "Recorded total energy");

  app.answer(readings("totalEnergyKcal", [], { ...scope, timezone: reportingTimezone, readings: [
    { date: newest, value: 0, coverageSeconds: 90000, reportingDaySeconds: 90000 },
    { date: "2026-10-24", value: 420.25, coverageSeconds: 43215, reportingDaySeconds: 86400 },
    { date: oldest, value: 0.00001, coverageSeconds: 86400, reportingDaySeconds: 86400 },
  ] }));
  await metric.dispatch("click");
  assertCoverageRead(app.calls.at(-1), `${readingsEndpoint}?metric=totalEnergyKcal&deviceId=${android.deviceId}&timezone=Europe%2FRome`);
  assert.match(app.coverage("detail-source").textContent, /Health Connect.*Europe\/Rome/);
  assert.equal(app.coverage("readings").hidden, false);
  const [whole, partial, tiny] = app.coverage("reading-rows").children;
  assert.equal(whole.children.length, 2);
  assert.match(whole.children[1].textContent, /^0 kcal/);
  assert.equal(whole.children[1].children[0].textContent, "Full day");
  assert.match(partial.children[1].textContent, /^420\.25 kcal/);
  assert.match(partial.children[1].children[0].textContent, /^Partial day · 12 h 15 s of 24 h covered$/);
  assert.match(tiny.children[1].textContent, /^<0\.0001 kcal/);
  app.coverage("back").dispatch("click");
  assert.equal(app.document.activeElement, metric);
});

test("recorded total energy history rejects missing or invalid coverage and can retry a valid reading", async () => {
  const app = setup();
  const device = { ...revokedDevice, provider: "health-connect" };
  const date = "2026-03-16";
  const scope = { source: device.provider, deviceId, timezone: reportingTimezone };
  app.answer({ enabled: true, devices: [device] });
  await app.shown();
  app.answer({ source: "journal", deviceId: null, reportingTimezone, periods: [] });
  await app.coverage("open").dispatch("click");
  const source = app.coverage("source");
  source.value = deviceId;
  app.answer({ ...scope, reportingTimezone, periods: [coveragePeriod(reportingTimezone, "totalEnergyKcal", 1, date, date)] });
  await source.dispatch("change");

  const reading = { date, value: 0, coverageSeconds: 1, reportingDaySeconds: 172800 };
  app.answer(readings("totalEnergyKcal", [[date, 0]], scope));
  await detailButton(app).dispatch("click");
  assert.match(app.coverage("reading-status").textContent, /Could not load/);
  for (const invalid of [
    { coverageSeconds: 0 }, { coverageSeconds: 1.5 }, { coverageSeconds: 172801 },
    { reportingDaySeconds: 172801 }, { reportingDaySeconds: "86400" }, { value: -1 }, { value: 100001 },
  ]) {
    app.answer(readings("totalEnergyKcal", [], { ...scope, readings: [{ ...reading, ...invalid }] }));
    await app.coverage("retry").dispatch("click");
    assert.match(app.coverage("reading-status").textContent, /Could not load/);
    assert.equal(app.coverage("readings").hidden, true);
  }
  app.answer(readings("totalEnergyKcal", [], { ...scope, readings: [reading] }));
  await app.coverage("retry").dispatch("click");
  assert.equal(app.coverage("retry").hidden, true);
  assert.equal(app.coverage("readings").hidden, false);
  assert.match(app.coverage("reading-rows").textContent, /0 kcalPartial day · 1 s of 48 h covered/);
});

test("late readings cannot replace a newer jump, source selection, overview, or reopened journal", async () => {
  const app = setup();
  app.answer({ enabled: true, devices: [revokedDevice] });
  await app.shown();
  const oldest = "2024-01-03";
  const newest = "2026-03-16";
  const journal = { source: "journal", deviceId: null, reportingTimezone,
    periods: [coveragePeriod(null, "sleepMinutes", 2, oldest, newest)] };
  app.answer(journal);
  await app.coverage("open").dispatch("click");

  const acceptLatest = deferAnswer(app);
  const latest = detailButton(app).dispatch("click");
  app.coverage("jump-date").value = oldest;
  app.answer(readings("sleepMinutes", [[oldest, 0]]));
  await app.coverage("jump").dispatch("submit");
  acceptLatest(readings("sleepMinutes", [[newest, 500]]));
  await latest;
  assert.match(app.coverage("reading-rows").textContent, /3 Jan 20240 min/);
  assert.doesNotMatch(app.coverage("reading-rows").textContent, /2026/);

  const acceptSource = deferAnswer(app);
  const switching = app.coverage("newer").dispatch("click");
  const source = app.coverage("source");
  source.value = deviceId;
  app.answer({ source: "healthkit", deviceId, reportingTimezone, periods: [] });
  await source.dispatch("change");
  acceptSource(readings("sleepMinutes", [[newest, 500]]));
  await switching;
  assert.equal(app.coverage("detail").hidden, true);
  assert.equal(app.coverage("reading-rows").textContent, "");

  source.value = "";
  app.answer(journal);
  await source.dispatch("change");
  const acceptBack = deferAnswer(app);
  const back = detailButton(app).dispatch("click");
  app.coverage("back").dispatch("click");
  acceptBack(readings("sleepMinutes", [[newest, 500]]));
  await back;
  assert.equal(app.coverage("detail").hidden, true);
  assert.equal(app.coverage("reading-rows").textContent, "");

  const acceptClosed = deferAnswer(app);
  const closing = detailButton(app).dispatch("click");
  app.coverage("dialog").close();
  app.answer(journal);
  await app.coverage("open").dispatch("click");
  app.answer(readings("sleepMinutes", [[newest, 525]]));
  await detailButton(app).dispatch("click");
  acceptClosed(readings("sleepMinutes", [[newest, 500]]));
  await closing;
  assert.equal(app.coverage("detail").hidden, false);
  assert.match(app.coverage("reading-rows").textContent, /8 h 45 min/);
});

test("generates and copies an invitation only on request, and removes it when it expires", async () => {
  const app = setup();
  app.answer({ enabled: true, devices: [] });
  await app.shown();
  app.get("provider").value = "health-connect";
  app.get("generate").focus();
  app.answer({ code, provider: "health-connect", expiresAt });
  await app.get("pair").dispatch("submit");
  assert.equal(app.calls[1].url, "./api/health-devices");
  assert.equal(app.calls[1].options.method, "POST");
  assert.deepEqual(JSON.parse(app.calls[1].options.body), { provider: "health-connect" });
  assert.equal(app.get("code").value, code);
  assert.equal(app.get("code-panel").hidden, false);
  assert.equal(app.get("code-label").textContent, "Health Connect pairing code");
  assert.equal(app.get("origin").textContent, "https://example.test");
  assert.match(app.get("code-expiry").textContent, /Expires.*Each code pairs one device/);
  assert.equal(app.document.activeElement, app.get("copy"));
  assert.deepEqual(app.copies, []);
  await app.get("copy").dispatch("click");
  assert.deepEqual(app.copies, [code]);
  assert.doesNotMatch(app.get("manager-status").textContent, /p1_/);
  app.advance(600_000);
  assert.equal(app.get("code").value, "");
  assert.equal(app.get("code-panel").hidden, true);
});

test("clipboard fallback selects the code without publishing it, and page exit clears it", async () => {
  const app = setup({ clipboard: false });
  app.answer({ enabled: true, devices: [] });
  await app.shown();
  app.answer({ code, provider: "healthkit", expiresAt });
  await app.get("pair").dispatch("submit");
  await app.get("copy").dispatch("click");
  assert.equal(app.document.activeElement, app.get("code"));
  assert.equal(app.get("code").selected, true);
  assert.doesNotMatch(app.get("manager-status").textContent, /p1_/);
  app.leavePage();
  assert.equal(app.get("code").value, "");
  assert.equal(app.get("code-panel").hidden, true);
});

test("does not display an invitation that arrives after leaving Settings", async () => {
  const app = setup();
  app.answer({ enabled: true, devices: [] });
  await app.shown();
  let accept;
  app.answers.push(new Promise((resolve) => { accept = resolve; }));
  const pending = app.get("pair").dispatch("submit");
  await app.shown(false);
  accept({ ok: true, async json() { return { code, provider: "healthkit", expiresAt }; } });
  await pending;
  assert.equal(app.get("code").value, "");
  assert.equal(app.get("code-panel").hidden, true);
});

test("revocation requires confirmation, keeps last sync visible and marks the device revoked", async () => {
  const app = setup();
  const syncedAt = "2026-03-16T08:00:00Z";
  app.answer({
    enabled: true,
    devices: [{ deviceId, provider: "healthkit", registeredAt: syncedAt, lastSync: syncedAt, revokedAt: null }],
  });
  await app.shown();
  const revoke = app.get("list").children[0].children[1];
  await revoke.dispatch("click");
  assert.equal(app.calls.length, 1);
  app.confirm(true);
  app.answer({ revoked: true });
  revoke.focus();
  await revoke.dispatch("click");
  assert.equal(app.calls[1].url, "./api/health-devices/" + deviceId + "/revoke");
  assert.equal(app.calls[1].options.method, "POST");
  assert.equal(app.calls[1].options.body, undefined);
  assert.match(app.confirmations[0], /Previously synced readings will stay/);
  const item = app.get("list").children[0];
  assert.equal(item.children.length, 1);
  assert.match(item.children[0].children[1].textContent, /Access revoked · Last synced/);
  assert.match(app.get("manager-status").textContent, /Synced readings were kept/);
  assert.equal(app.document.activeElement, app.get("refresh"));
});

const removalEndpoint = `./api/health-devices/${deviceId}/remove-readings`;
const suffix = deviceId.slice(-6);
const removalDevice = { ...revokedDevice, hasReadings: true };
const measuredRemoval = { deviceId, provider: "healthkit", dates: 2, firstDate: "2026-03-15",
  lastDate: "2026-03-16", metrics: 3, hasReadings: true };
const emptyRemoval = { ...measuredRemoval, dates: 0, firstDate: null, lastDate: null, metrics: 0, hasReadings: false };
const removalList = (device = removalDevice) => ({ enabled: true, devices: [device] });

function typeSuffix(app, value) {
  app.get("remove-suffix").value = value;
  app.get("remove-suffix").dispatch("input");
}

test("previews only eligible revoked sources and confirms the exact case-sensitive suffix once", async () => {
  const app = setup();
  app.answer({ enabled: true, devices: [
    removalDevice,
    { ...removalDevice, deviceId: "A".repeat(22), revokedAt: null },
    { ...revokedDevice, deviceId: "B".repeat(22) },
    { ...revokedDevice, deviceId: "C".repeat(22), hasReadings: false },
  ] });
  await app.shown();
  const buttons = app.get("list").children.map(({ children }) => children[1]?.textContent);
  assert.deepEqual(buttons, ["Remove synced readings", "Revoke access", undefined, undefined]);

  app.answer(measuredRemoval);
  const trigger = app.get("list").children[0].children[1];
  await trigger.dispatch("click");
  assertCoverageRead(app.calls[1], removalEndpoint);
  assert.match(app.get("remove-source").textContent, new RegExp(`Apple Health · ${suffix}`));
  assert.match(app.get("remove-preview").textContent, /2 reporting dates · 3 measurement types/);
  assert.equal(app.get("remove-dialog").open, true);
  assert.equal(app.document.activeElement, app.get("remove-title"));
  assert.equal(app.get("remove-confirm").disabled, true);
  typeSuffix(app, suffix.toLowerCase());
  assert.equal(app.get("remove-confirm").disabled, true);
  await app.get("remove-form").dispatch("submit");
  typeSuffix(app, `${suffix} `);
  assert.equal(app.get("remove-confirm").disabled, true);
  await app.get("remove-form").dispatch("submit");
  assert.equal(app.calls.length, 2);

  typeSuffix(app, suffix);
  assert.equal(app.get("remove-confirm").disabled, false);
  const complete = deferAnswer(app);
  const pending = app.get("remove-form").dispatch("submit");
  assert.equal(app.get("remove-cancel").disabled, true);
  await app.get("remove-form").dispatch("submit");
  app.get("remove-dialog").dispatch("cancel");
  assert.equal(app.get("remove-dialog").open, true);
  assert.deepEqual(JSON.parse(app.calls[2].options.body), { deviceSuffix: suffix });
  assert.equal(app.calls[2].url, removalEndpoint);
  assert.equal(app.calls[2].options.method, "POST");
  assert.equal(app.calls.length, 3);

  app.answer(removalList()); // A stale list reply must not restore the action.
  complete({ removed: true, revision: 6 });
  await pending;
  assert.deepEqual(app.events, ["fitnesslog-health-readings-removed"]);
  assert.equal(app.get("remove-dialog").open, false);
  assert.equal(app.get("remove-suffix").value, "");
  assert.equal(app.get("list").children[0].children.length, 1);
  assert.equal(app.get("manager-status").textContent, "Synced readings removed.");
  assert.equal(app.document.activeElement, app.get("refresh"));
  assert.equal(app.calls[3].url, "./api/health-devices");
});

test("cancel ignores an in-flight preview and clears confirmation without any writes", async () => {
  const app = setup();
  app.answer(removalList());
  await app.shown();
  const trigger = app.get("list").children[0].children[1];
  const finish = deferAnswer(app);
  const pending = trigger.dispatch("click");
  app.get("remove-cancel").dispatch("click");
  assert.equal(app.get("remove-dialog").open, false);
  assert.equal(app.document.activeElement, trigger);
  finish(measuredRemoval);
  await pending;
  assert.equal(app.get("remove-form").hidden, true);
  assert.equal(app.get("remove-preview").textContent, "");
  assert.equal(app.get("remove-suffix").value, "");
  assert.equal(app.calls.length, 2);
  assert.deepEqual(app.events, []);
});

test("lost removal responses recheck, and confirmed absence hides the action and refreshes charts", async () => {
  const app = setup();
  app.answer(removalList());
  await app.shown();
  app.answer(measuredRemoval);
  await app.get("list").children[0].children[1].dispatch("click");
  typeSuffix(app, suffix);
  app.answers.push({ ok: false });
  app.answer(emptyRemoval);
  app.answer(removalList({ ...removalDevice, hasReadings: false }));
  await app.get("remove-form").dispatch("submit");
  assert.deepEqual(app.calls.map(({ options }) => options.method ?? "GET"), ["GET", "GET", "POST", "GET", "GET"]);
  assertCoverageRead(app.calls[3], removalEndpoint);
  assert.deepEqual(app.events, ["fitnesslog-health-readings-removed"]);
  assert.equal(app.get("list").children[0].children.length, 1);
  assert.equal(app.get("manager-status").textContent, "No synced readings remain for this device.");
});

test("failed removal requires the suffix again and offers a preview for correction records alone", async () => {
  const app = setup();
  app.answer(removalList());
  await app.shown();
  app.answer({ ...emptyRemoval, hasReadings: true });
  await app.get("list").children[0].children[1].dispatch("click");
  assert.match(app.get("remove-preview").textContent, /0 reporting dates · 0 measurement types. Saved correction records/);
  typeSuffix(app, suffix);
  app.answers.push({ ok: false });
  app.answer(measuredRemoval);
  await app.get("remove-form").dispatch("submit");
  assert.equal(app.get("remove-dialog").open, true);
  assert.equal(app.get("remove-suffix").value, "");
  assert.equal(app.get("remove-confirm").disabled, true);
  assert.match(app.get("remove-status").textContent, /Readings are still saved/);
  await app.get("remove-form").dispatch("submit");
  assert.equal(app.calls.filter(({ options }) => options.method === "POST").length, 1);
  assert.deepEqual(app.events, []);
});
