"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const context = vm.createContext({ window: {} });
for (const file of ["core.js", "offline-swaps.js"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "app", file), "utf8"), context);
}
const { same, merge } = context.window.FitnessOfflineSwaps;
const plain = (value) => JSON.parse(JSON.stringify(value));

test("recognizes equivalent mappings regardless of slot and source order", () => {
  const map = { monday: { row: "band-row", press: "knee-press" }, tuesday: { row: "rack-row" } };
  assert.equal(same(undefined, {}), true);
  assert.equal(same(map, { tuesday: { row: "rack-row" }, monday: { press: "knee-press", row: "band-row" } }), true);
  assert.equal(same(map, { monday: { row: "band-row", press: "rack-press" }, tuesday: { row: "rack-row" } }), false);
  assert.equal(same(map, { monday: { row: "band-row", press: "knee-press" } }), false);
});

test("clears the last saved replacement and treats matching edits as one result", () => {
  const baseline = { monday: { squat: "chair-squat" } };
  assert.deepEqual(plain(merge(baseline, {}, baseline)), { exerciseSwaps: {}, conflicts: [] });
  assert.deepEqual(plain(merge(baseline, baseline, {})), { exerciseSwaps: {}, conflicts: [] });
  assert.deepEqual(plain(merge(baseline, {}, {})), { exerciseSwaps: {}, conflicts: [] });
  const updates = { monday: { squat: "split-squat" } };
  assert.deepEqual(plain(merge(baseline, updates, updates)), { exerciseSwaps: updates, conflicts: [] });
});

test("merges different sources and slots and does not mutate any input", () => {
  const baseline = { monday: { row: "band-row", press: "knee-press" } };
  const device = { monday: { row: "rack-row", press: "knee-press" }, tuesday: { squat: "box-squat" } };
  const server = { monday: { row: "band-row", press: "wall-press" }, friday: { row: "suspension-row" } };
  const originals = structuredClone([baseline, device, server]);
  for (const preference of [undefined, "device", "server"]) {
    assert.deepEqual(plain(merge(baseline, device, server, preference)), {
      exerciseSwaps: {
        monday: { row: "rack-row", press: "wall-press" },
        tuesday: { squat: "box-squat" },
        friday: { row: "suspension-row" }
      },
      conflicts: []
    });
  }
  assert.deepEqual([baseline, device, server], originals);
});

test("reports a removal competing with another target while preserving independent changes", () => {
  const baseline = { monday: { squat: "chair-squat" } };
  const device = { monday: { row: "band-row" } };
  const server = { monday: { squat: "split-squat", press: "knee-press" } };
  const conflict = { slot: "monday", source: "squat", device: null, server: "split-squat" };
  assert.deepEqual(plain(merge(baseline, device, server)), {
    exerciseSwaps: { monday: { row: "band-row", squat: "split-squat", press: "knee-press" } },
    conflicts: [conflict]
  });
  assert.deepEqual(plain(merge(baseline, device, server, "device")), {
    exerciseSwaps: { monday: { row: "band-row", press: "knee-press" } },
    conflicts: [conflict]
  });
});

test("a duplicated target requires an explicit slot choice and displays every difference affected", () => {
  const device = { monday: { push: "incline-press", row: "band-row" }, tuesday: { press: "knee-press" } };
  const server = { monday: { press: "incline-press" }, wednesday: { squat: "box-squat" } };
  const conflicts = [
    { slot: "monday", source: "press", device: null, server: "incline-press" },
    { slot: "monday", source: "push", device: "incline-press", server: null },
    { slot: "monday", source: "row", device: "band-row", server: null }
  ];
  for (const preference of [undefined, "device", "server"]) {
    const monday = preference === "device" ? device.monday : server.monday;
    assert.deepEqual(plain(merge({}, device, server, preference)), {
      exerciseSwaps: { monday, tuesday: device.tuesday, wednesday: server.wednesday }, conflicts
    });
  }
});

test("reports a possible chain before either side is chosen", () => {
  const baseline = { monday: { row: "suspension-row" } };
  const device = { monday: { row: "band-row" } };
  const server = { monday: { row: "rack-row", "band-row": "dumbbell-row" } };
  const conflicts = [
    { slot: "monday", source: "band-row", device: null, server: "dumbbell-row" },
    { slot: "monday", source: "row", device: "band-row", server: "rack-row" }
  ];
  assert.deepEqual(plain(merge(baseline, device, server)), { exerciseSwaps: server, conflicts });
  assert.deepEqual(plain(merge(baseline, device, server, "device")), { exerciseSwaps: device, conflicts });
});

test("rejects an overfull merged slot while each complete side fits", () => {
  const device = { monday: Object.fromEntries(Array.from({ length: 10 }, (_, n) => [`a${n}`, `device${n}`])) };
  const server = { monday: Object.fromEntries(Array.from({ length: 10 }, (_, n) => [`b${n}`, `server${n}`])) };
  const result = merge({}, device, server, "device");
  assert.deepEqual(plain(result.exerciseSwaps), device);
  assert.equal(result.conflicts.length, 20);
});
