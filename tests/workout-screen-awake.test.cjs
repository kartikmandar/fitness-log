"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { setImmediate: settle } = require("node:timers/promises");
const test = require("node:test");
const vm = require("node:vm");

const filename = path.join(__dirname, "..", "app", "workout-screen-awake.js");
const source = readFileSync(filename, "utf8");
const preference = "fitness-log.keep-workout-screen-awake";

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((accept, refuse) => { resolve = accept; reject = refuse; });
  return { promise, resolve, reject };
}

function screenLock({ slowRelease = false } = {}) {
  const completion = deferred();
  const lock = new EventTarget();
  lock.released = false;
  lock.releaseCalls = 0;
  lock.finishRelease = () => {
    if (lock.released) return;
    lock.released = true;
    completion.resolve();
    queueMicrotask(() => lock.dispatchEvent(new Event("release")));
  };
  lock.release = () => {
    lock.releaseCalls++;
    if (!slowRelease) lock.finishRelease();
    return completion.promise;
  };
  return lock;
}

function fixture({ saved, visible = true, eligible = true, supported = true, blockedStorage = false } = {}) {
  const values = new Map(saved === undefined ? [] : [[preference, saved]]);
  const storage = {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
    removeItem: (key) => values.delete(key),
  };
  const checkbox = Object.assign(new EventTarget(), { checked: false, disabled: false });
  const help = { textContent: "" };
  const status = { textContent: "", hidden: true };
  const requests = [];
  const document = Object.assign(new EventTarget(), { visibilityState: visible ? "visible" : "hidden" });
  const window = new EventTarget();
  Object.defineProperty(window, "localStorage", { get() {
    if (blockedStorage) throw new DOMException("Storage is unavailable", "SecurityError");
    return storage;
  } });
  window.navigator = supported ? { wakeLock: { request(type) {
    assert.equal(type, "screen");
    const request = deferred();
    requests.push(request);
    return request.promise;
  } } } : {};
  vm.runInNewContext(source, { window, document }, { filename });
  const controller = window.FitnessWorkoutScreenAwake.mount({ checkbox, help, status, eligible: () => eligible });
  return {
    values, checkbox, help, status, requests,
    refresh: () => controller.refresh(),
    optIn(enabled) {
      checkbox.checked = enabled;
      checkbox.dispatchEvent(new Event("change"));
    },
    setEligible(value) {
      eligible = value;
      controller.refresh();
    },
    setVisible(value) {
      document.visibilityState = value ? "visible" : "hidden";
      document.dispatchEvent(new Event("visibilitychange"));
    },
    navigate(event) { window.dispatchEvent(Object.assign(new Event(event), { persisted: true })); },
    storageChange(key, newValue, storageArea = storage) {
      window.dispatchEvent(Object.assign(new Event("storage"), { key, newValue, storageArea }));
    },
    grant(index, lock = screenLock()) {
      assert.ok(requests[index], `Expected screen lock request ${index + 1}`);
      requests[index].resolve(lock);
      return lock;
    },
  };
}

test("opting in stores only the device preference and requests one screen lock for the active workout", async () => {
  const app = fixture();
  assert.equal(app.checkbox.checked, false);
  assert.equal(app.requests.length, 0);
  app.optIn(true);
  app.refresh();
  assert.equal(app.requests.length, 1);
  assert.deepEqual([...app.values], [[preference, "true"]]);
  const lock = app.grant(0);
  await settle();
  app.refresh();
  assert.equal(app.requests.length, 1);
  assert.equal(lock.released, false);
  assert.equal(app.status.hidden, false);
  assert.ok(app.status.textContent);

  app.optIn(false);
  app.refresh();
  await settle();
  assert.equal(lock.releaseCalls, 1);
  assert.equal(app.requests.length, 1);
  assert.equal(app.values.has(preference), false);
  assert.equal(app.status.hidden, true);
});

test("a stored opt-in requires both a visible page and an eligible workout and resumes after either returns", async () => {
  const app = fixture({ saved: "true", visible: false, eligible: false });
  assert.equal(app.checkbox.checked, true);
  assert.equal(app.requests.length, 0);
  app.setVisible(true);
  assert.equal(app.requests.length, 0);
  app.setEligible(true);
  const first = app.grant(0);
  await settle();

  app.setVisible(false);
  await settle();
  assert.equal(first.releaseCalls, 1);
  app.refresh();
  assert.equal(app.requests.length, 1);
  app.setVisible(true);
  const second = app.grant(1);
  await settle();

  app.setEligible(false);
  await settle();
  assert.equal(second.releaseCalls, 1);
  assert.equal(app.values.get(preference), "true");
  app.setEligible(true);
  assert.equal(app.requests.length, 3);
  const active = app.grant(2);
  await settle();
  assert.equal(active.released, false);
});

test("pagehide releases even while visibility remains visible and pageshow reacquires after the old release", async () => {
  const app = fixture({ saved: "true" });
  const first = app.grant(0, screenLock({ slowRelease: true }));
  await settle();
  app.navigate("pagehide");
  app.refresh();
  app.setVisible(true);
  assert.equal(first.releaseCalls, 1);
  assert.equal(app.requests.length, 1);
  assert.equal(app.status.hidden, true);
  app.navigate("pageshow");
  first.finishRelease();
  await settle();
  assert.equal(app.requests.length, 2);
  const second = app.grant(1);
  await settle();
  assert.equal(second.released, false);
  assert.equal(app.status.hidden, false);
  assert.equal(app.values.get(preference), "true");
});

test("a grant arriving after opt-out is released and never announced as active", async () => {
  const app = fixture({ saved: "true" });
  app.optIn(false);
  const stale = app.grant(0);
  await settle();
  assert.equal(stale.releaseCalls, 1);
  assert.equal(app.requests.length, 1);
  assert.equal(app.status.hidden, true);
  assert.equal(app.values.has(preference), false);
});

test("a rapid leave and return discards a pending stale grant and preserves the new lock", async () => {
  const app = fixture({ saved: "true" });
  app.setEligible(false);
  app.setEligible(true);
  const stale = app.grant(0);
  await settle();
  assert.equal(stale.releaseCalls, 1);
  assert.equal(app.requests.length, 2);
  const active = app.grant(1);
  await settle();
  app.refresh();
  assert.equal(app.requests.length, 2);
  assert.equal(active.released, false);
  assert.equal(app.status.hidden, false);
  app.setEligible(false);
  await settle();
  assert.equal(active.releaseCalls, 1);
});

test("a rejection from an earlier page visit does not announce a failure for the current workout", async () => {
  const app = fixture({ saved: "true" });
  app.navigate("pagehide");
  app.navigate("pageshow");
  app.requests[0].reject(new DOMException("The earlier page was inactive", "NotAllowedError"));
  await settle();
  assert.equal(app.requests.length, 2);
  assert.equal(app.status.hidden, true);
  const active = app.grant(1);
  await settle();
  assert.equal(active.released, false);
  assert.equal(app.status.hidden, false);
});

test("a denied request waits for an explicit off/on cycle without retrying on refresh", async () => {
  const app = fixture({ saved: "true" });
  app.requests[0].reject(new DOMException("Wake lock denied", "NotAllowedError"));
  await settle();
  assert.equal(app.checkbox.checked, true);
  assert.equal(app.status.hidden, false);
  app.refresh();
  await settle();
  assert.equal(app.requests.length, 1);
  app.optIn(false);
  app.optIn(true);
  assert.equal(app.requests.length, 2);
  const retried = app.grant(1);
  await settle();
  assert.equal(retried.released, false);
});

test("an OS release does not spin up requests and a hide/show cycle offers one retry", async () => {
  const app = fixture({ saved: "true" });
  const lock = app.grant(0);
  await settle();
  const activeStatus = app.status.textContent;
  lock.finishRelease();
  await settle();
  assert.notEqual(app.status.textContent, activeStatus);
  assert.equal(app.checkbox.checked, true);
  app.refresh();
  await settle();
  assert.equal(app.requests.length, 1);
  app.setVisible(false);
  app.setVisible(true);
  assert.equal(app.requests.length, 2);
  const restored = app.grant(1);
  await settle();
  assert.equal(restored.released, false);
});

test("the matching browser storage event updates the preference without writing it back", async () => {
  const app = fixture();
  app.storageChange("another-preference", "true");
  app.storageChange(preference, "true", {});
  assert.equal(app.requests.length, 0);
  app.storageChange(preference, "true");
  assert.equal(app.checkbox.checked, true);
  const active = app.grant(0);
  await settle();
  app.storageChange(null, null);
  await settle();
  assert.equal(app.checkbox.checked, false);
  assert.equal(active.releaseCalls, 1);
  assert.equal(app.values.size, 0);
});

test("the control still works in the current tab when browser storage is blocked", async () => {
  const app = fixture({ blockedStorage: true });
  app.optIn(true);
  const active = app.grant(0);
  await settle();
  assert.equal(active.released, false);
  app.optIn(false);
  await settle();
  assert.equal(active.releaseCalls, 1);
  assert.equal(app.values.size, 0);
});

test("a browser without Screen Wake Lock API disables the checkbox and leaves the preference alone", () => {
  const app = fixture({ saved: "true", supported: false });
  assert.equal(app.checkbox.disabled, true);
  assert.match(app.help.textContent, /unavailable/i);
  app.refresh();
  app.navigate("pageshow");
  assert.equal(app.requests.length, 0);
  assert.equal(app.values.get(preference), "true");
});
