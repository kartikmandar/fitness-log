"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const oldRelease = "a".repeat(64);
const newRelease = "b".repeat(64);
const moduleSource = fs.readFileSync(path.join(__dirname, "../app/web-updates.js"), "utf8");

function webUpdates() {
  const context = vm.createContext({ window: {} });
  vm.runInContext(moduleSource, context);
  return context.window.FitnessWebUpdates;
}

function fixture(readRelease, pageRelease = oldRelease) {
  let state;
  let time = 0;
  let changed = false;
  let reloads = 0;
  const controller = webUpdates().create({
    pageRelease,
    readRelease,
    render: (snapshot) => { state = snapshot; },
    hasPendingChanges: () => changed,
    refresh: () => { reloads += 1; },
    now: () => time
  });
  return {
    controller,
    state: () => state,
    reloads: () => reloads,
    change: (value) => { changed = value; },
    advance: (delta) => { time += delta; }
  };
}

test("an update restores the selected dates and view once without changing other history state", () => {
  const { rememberContext, takeContext } = webUpdates();
  const history = {
    state: { existing: "kept" },
    replaceState(state) { this.state = structuredClone(state); }
  };
  const selected = { view: "week", week: "2026-11-16", day: "2026-12-03" };
  assert.equal(takeContext(history), undefined);
  rememberContext(history, selected);
  assert.deepEqual(takeContext(history), selected);
  assert.deepEqual(history.state, { existing: "kept" });
  assert.equal(takeContext(history), undefined);
});

test("restricted history state does not prevent an explicit update reload", () => {
  const { rememberContext, takeContext } = webUpdates();
  const history = { get state() { throw new Error("inactive document"); } };
  assert.doesNotThrow(() => rememberContext(history, { view: "library" }));
  assert.equal(takeContext(history), undefined);
});

test("detects a newer release and does nothing until the owner chooses to reload", async () => {
  const app = fixture(async () => newRelease);
  assert.equal(app.controller.accept(oldRelease), true);
  assert.equal(app.state().updateAvailable, false);
  assert.equal(await app.controller.check(), true);
  assert.equal(app.state().updateAvailable, true);
  assert.equal(app.reloads(), 0);
  await app.controller.reload();
  assert.equal(app.reloads(), 1);
});

test("a draft blocks reload before and after the network check", async () => {
  let finish;
  let reads = 0;
  const app = fixture(() => {
    reads += 1;
    return new Promise((resolve) => { finish = resolve; });
  });
  app.controller.accept(newRelease);
  app.change(true);
  await app.controller.reload();
  assert.equal(reads, 0);
  assert.match(app.state().feedback, /save your changes/);
  app.change(false);
  const result = app.controller.reload();
  assert.equal(app.state().applying, true);
  await Promise.resolve();
  app.change(true);
  finish(newRelease);
  await result;
  assert.equal(app.reloads(), 0);
  assert.equal(app.state().applying, false);
  assert.match(app.state().feedback, /save your changes/);
});

test("an unavailable server leaves the page in place and a rollback clears the notice", async () => {
  let reachable = false;
  const app = fixture(async () => {
    if (!reachable) throw new Error("offline");
    return oldRelease;
  });
  app.controller.accept(newRelease);
  await app.controller.reload();
  assert.equal(app.reloads(), 0);
  assert.equal(app.state().updateAvailable, true);
  assert.match(app.state().feedback, /Keep this page open/);
  reachable = true;
  await app.controller.reload();
  assert.equal(app.reloads(), 0);
  assert.equal(app.state().updateAvailable, false);
  assert.equal(app.state().feedback, "");
});

test("coalesces repeated resume events and tolerates an older or missing release marker", async () => {
  let reads = 0;
  const app = fixture(async () => { reads += 1; });
  const first = app.controller.check();
  assert.equal(app.controller.check(), first);
  assert.equal(await first, false);
  assert.equal(await app.controller.check(), false);
  assert.equal(reads, 1);
  app.advance(5_001);
  await app.controller.check();
  assert.equal(reads, 2);

  const older = fixture(async () => { throw new Error("read should not run"); }, "");
  assert.equal(older.controller.accept(newRelease), false);
  assert.equal(await older.controller.check(), false);
  assert.equal(older.state(), undefined);
});
