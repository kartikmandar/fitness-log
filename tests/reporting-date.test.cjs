"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const core = readFileSync(join(__dirname, "../app/core.js"), "utf8");
const app = readFileSync(join(__dirname, "../app/app.js"), "utf8");
const entry = app.indexOf("\nfunction refreshReportingDate() {");
const sunday = "2026-12-06";
const monday = "2026-12-07";
const previousWeek = "2026-11-30";
const nextMidnight = "2026-12-06T23:00:02Z";

function prepare() {
  let now = "2026-12-06T22:59:58Z";
  class Clock extends Date {
    constructor(...args) { super(...(args.length ? args : [now])); }
  }

  const callbacks = new Map();
  const renders = [];
  const wakeRefreshDays = [];
  const workoutTimeRefreshWeeks = [];
  const window = {
    navigator: { onLine: true },
    addEventListener(event, callback) { callbacks.set(event, callback); },
    setInterval(callback) { callbacks.set("interval", callback); }
  };
  const document = {
    visibilityState: "visible",
    dialog: false,
    querySelector(selector) {
      assert.equal(selector, "dialog[open]");
      return this.dialog ? {} : null;
    },
    addEventListener(event, callback) { callbacks.set(event, callback); }
  };
  const context = vm.createContext({ window, document, Date: Clock });
  vm.runInContext(core, context, { filename: "core.js" });
  const log = window.FitnessLog;
  log.configure({ timezone: "Europe/Rome", units: "metric" });

  let requests = 0;
  const supplemental = {
    draft: false,
    saving: false,
    hasDraft() { return this.draft; },
    isSaving() { return this.saving; },
    refreshDate() {}
  };
  Object.assign(context, {
    log, activeDay: sunday, lastToday: sunday, activeWeek: previousWeek, activeView: "daily",
    storageReady: true, edited: false, manualHealthDraft: new Map(), busy: false, supplemental,
    showDay() { renders.push({ day: context.activeDay, preview: context.activeDay > log.today() }); },
    renderWeek() { renders.push({ week: context.activeWeek }); },
    renderHealthDetails() { renders.push({ healthDay: context.activeDay }); },
    refreshShared() { requests += 1; },
    features: {}, webUpdates: { check() {} }, preferences: { refresh() {} }, refreshHealthStatus() {},
    screenAwake: { refresh() { wakeRefreshDays.push(context.activeDay); } },
    workoutTimeReader: { refresh() { workoutTimeRefreshWeeks.push(context.activeWeek); } }
  });
  assert.notEqual(entry, -1, "The app must install its reporting calendar handlers");
  vm.runInContext(app.slice(entry), context, { filename: "app.js" });
  return {
    context, renders, wakeRefreshDays, workoutTimeRefreshWeeks, window, document, supplemental,
    setTime(value) { now = value; },
    requests: () => requests,
    event: (name) => callbacks.get(name)()
  };
}

test("the visible app rolls Workouts and Progress forward at reporting midnight", () => {
  const fixture = prepare();
  fixture.context.activeView = "week";
  fixture.event("interval");
  assert.deepEqual(fixture.renders, []);
  assert.equal(fixture.requests(), 0);

  fixture.setTime(nextMidnight);
  fixture.event("interval");
  fixture.event("interval");
  assert.deepEqual(fixture.renders, [{ day: monday, preview: false }, { week: monday }]);
  assert.deepEqual(fixture.wakeRefreshDays, [sunday, monday, monday]);
  assert.deepEqual(fixture.workoutTimeRefreshWeeks, [previousWeek, monday, monday]);
  assert.equal(fixture.requests(), 1);
});

test("midnight opens logging for a preview and respects an earlier selected progress week", () => {
  const fixture = prepare();
  Object.assign(fixture.context, { activeDay: monday, activeView: "week", activeWeek: "2026-11-23" });
  fixture.window.navigator.onLine = false;
  fixture.setTime(nextMidnight);
  fixture.event("interval");
  assert.deepEqual(fixture.renders, [{ day: monday, preview: false }, { week: "2026-11-23" }]);
  assert.deepEqual(fixture.workoutTimeRefreshWeeks, []);
  assert.equal(fixture.requests(), 0);
});

test("an unsaved entry, save in progress or open picker can defer rollover until it is safe", () => {
  const fixture = prepare();
  const { context, supplemental, document } = fixture;
  fixture.setTime(nextMidnight);
  const blockers = [
    () => { context.storageReady = false; return () => { context.storageReady = true; }; },
    () => { context.edited = true; return () => { context.edited = false; }; },
    () => { context.busy = true; return () => { context.busy = false; }; },
    () => { context.manualHealthDraft.set("steps", 10); return () => context.manualHealthDraft.clear(); },
    () => { supplemental.draft = true; return () => { supplemental.draft = false; }; },
    () => { supplemental.saving = true; return () => { supplemental.saving = false; }; },
    () => { document.dialog = true; return () => { document.dialog = false; }; }
  ];
  for (const block of blockers) {
    const release = block();
    fixture.event("interval");
    assert.equal(context.lastToday, sunday);
    assert.deepEqual(fixture.renders, []);
    release();
  }
  context.activeDay = "2026-12-04";
  document.visibilityState = "hidden";
  fixture.event("interval");
  assert.deepEqual(fixture.renders, []);
  document.visibilityState = "visible";
  fixture.event("visibilitychange");
  assert.deepEqual(fixture.renders, [{ day: "2026-12-04", preview: false }]);
  assert.equal(context.activeWeek, monday);
});
