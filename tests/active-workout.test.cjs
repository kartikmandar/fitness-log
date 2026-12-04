const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { setImmediate: nextTurn } = require("node:timers/promises");
const test = require("node:test");
const vm = require("node:vm");

const script = readFileSync(require.resolve("../app/active-workout.js"), "utf8");
const ready = { ready: true, editable: true, canStart: true, date: "2026-12-03", slot: "thursday" };
const now = 1_800_000_000;
const id = "a0".repeat(16);
const running = { id, date: ready.date, slot: ready.slot, revision: 1, status: "running",
  startedAt: now, resumedAt: now, elapsedSeconds: 0, finishedAt: null };
const paused = { ...running, revision: 2, status: "paused", elapsedSeconds: 10, resumedAt: null };
const reply = (active) => ({ status: 200, json: async () => ({ active, completed: null, serverNow: now + 10 }) });

function fixture(request, { storage, time = Date.now() } = {}) {
  const targets = new Map();
  function node(selector) {
    if (!targets.has(selector)) targets.set(selector, {
      addEventListener(event, callback) { this[event] = callback; }
    });
    return targets.get(selector);
  }
  const events = {};
  const window = {
    sessionStorage: storage && {
      getItem: (key) => storage.get(key), setItem: (key, value) => storage.set(key, value),
      removeItem: (key) => storage.delete(key)
    },
    addEventListener(event, callback) { events[event] = callback; },
    setInterval() {}
  };
  vm.runInNewContext(script, {
    window, URLSearchParams, navigator: { onLine: true },
    Date: class extends Date { static now() { return time; } },
    performance: { now: () => 1_000 }, document: { visibilityState: "visible", addEventListener() {} },
    crypto: { getRandomValues: (buffer) => buffer.fill(0xa0) }
  });
  const clock = window.FitnessActiveWorkout.mount({ querySelector: node }, { request, openWorkout() {} });
  return { clock, events, primary: node("[data-clock-primary]"), feedback: node("[data-clock-feedback]") };
}

test("an older shared timer read cannot undo a start accepted while it was in flight", async () => {
  let active = null;
  let resolveOldRead;
  let reads = 0;
  const ui = fixture(async (_path, options) => {
    if (options) {
      assert.deepEqual(JSON.parse(options.body), { action: "start", id, date: ready.date, slot: ready.slot });
      active = running;
    } else if (++reads === 2) {
      return new Promise((resolve) => { resolveOldRead = resolve; });
    }
    return reply(active);
  });
  ui.clock.show(ready);
  await nextTurn();
  assert.equal(ui.primary.textContent, "Start workout timer");
  void ui.events.focus();
  ui.primary.click();
  await nextTurn();
  assert.equal(ui.primary.textContent, "Pause timer");
  resolveOldRead(reply(null));
  await nextTurn();
  assert.equal(ui.primary.textContent, "Pause timer");
  assert.equal(reads, 3);
});

test("an unconfirmed timer change retries the original action and revision", async () => {
  const bodies = [];
  const ui = fixture(async (_path, options) => {
    if (!options) return reply(bodies.length ? paused : running);
    bodies.push(options.body);
    if (bodies.length === 1) throw new Error("Synthetic lost response");
    return reply(paused);
  });
  ui.clock.show(ready);
  await nextTurn();
  ui.primary.click();
  await nextTurn();
  assert.equal(ui.primary.textContent, "Retry timer");
  assert.match(ui.feedback.textContent, /didn’t confirm/);
  ui.primary.click();
  await nextTurn();
  assert.equal(ui.primary.textContent, "Resume timer");
  assert.equal(bodies[0], bodies[1]);
  assert.deepEqual(JSON.parse(bodies[0]), { action: "pause", id, revision: 1 });
});

test("reloading the tab keeps an interrupted timer change and retries exactly once on request", async () => {
  const storage = new Map();
  const scope = "b3".repeat(32);
  const posts = [];
  const request = async (_path, options) => {
    if (!options) return reply(posts.length ? paused : running);
    posts.push(options);
    if (posts.length === 1) throw new Error("Synthetic lost committed reply");
    return reply(paused);
  };
  const first = fixture(request, { storage, time: now });
  first.clock.show({ ...ready, scope });
  await nextTurn();
  first.primary.click();
  await nextTurn();
  assert.equal(first.primary.textContent, "Retry timer");
  assert.equal(storage.size, 1);
  const reopened = fixture(request, { storage, time: now + 5_000 });
  reopened.clock.show({ ...ready, scope: undefined, ready: false });
  reopened.clock.show({ ...ready, scope });
  await nextTurn();
  assert.equal(reopened.primary.textContent, "Retry timer");
  assert.equal(posts.length, 1);
  reopened.primary.click();
  await nextTurn();
  assert.equal(posts.length, 2);
  assert.equal(posts[1].body, posts[0].body);
  assert.equal(posts[1].headers["X-Fitness-Log-Draft-Scope"], scope);
  assert.equal(reopened.primary.textContent, "Resume timer");
  assert.equal(storage.size, 0);
});

test("stale, invalid, and differently scoped browser timer commands cannot return after reload", async () => {
  const scope = "b3".repeat(32);
  const key = "fitness-log.shared-timer-change.v1";
  const saved = { scope, createdAt: now, body: JSON.stringify({ action: "pause", id, revision: 1 }) };
  const cases = [
    { entry: saved, scope: "a1".repeat(32), time: now + 1 },
    { entry: saved, scope, time: now + 24 * 60 * 60 * 1000 },
    { entry: { ...saved, body: JSON.stringify({ action: "pause", id, revision: 1, elapsedSeconds: 100 }) }, scope, time: now + 1 }
  ];
  for (const { entry, scope: current, time } of cases) {
    const storage = new Map([[key, JSON.stringify(entry)]]);
    let writes = 0;
    const ui = fixture(async (_path, options) => {
      if (options) writes += 1;
      return reply(running);
    }, { storage, time });
    ui.clock.show({ ...ready, scope: current });
    await nextTurn();
    assert.equal(ui.primary.textContent, "Pause timer");
    assert.equal(writes, 0);
    assert.equal(storage.size, 0);
  }
});
