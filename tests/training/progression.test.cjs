"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = path.join(__dirname, "..", "..", "app", "progression.js");
const context = vm.createContext({ window: {} });
vm.runInContext(fs.readFileSync(script, "utf8"), context, { filename: script });
const { suggest } = context.window.FitnessProgression;
const range = Object.freeze({ minReps: 8, maxReps: 12 });
const increment = Object.freeze({ ...range, loadStep: 2.5, loadUnit: "kg" });

function set(reps, fields = {}) {
  return Object.freeze({ reps, resistance: "bodyweight", ...fields });
}

function loaded(reps, load = 62.5, fields = {}) {
  return set(reps, { resistance: "external-load", load, unit: "kg", ...fields });
}

test("only valid opt-in rules and routine set counts produce suggestions", () => {
  for (const rule of [undefined, null, {}, { minReps: 13, maxReps: 12 }, { minReps: 0, maxReps: 3 }, { minReps: 8, maxReps: 100 }]) {
    assert.equal(suggest(rule, 3, []), null);
  }
  for (const count of [0, 9, 3.5, "3", undefined]) assert.equal(suggest(range, count, []), null);
  const first = suggest({ minReps: 1, maxReps: 4 }, 3, []);
  assert.equal(first.kind, "baseline");
  assert.equal(first.reason, "no-history");
  assert.equal(first.targetReps, 1);
  assert.match(first.message, /1 rep per work set/);
  assert(!Object.hasOwn(first, "resistance"));
  assert(!Object.hasOwn(first, "load"));
});

test("warm-up, drop and failure annotations do not count as progression evidence", () => {
  const sets = Object.freeze([
    loaded(5, 40, { setType: "warm-up" }), loaded(12), loaded(12, 62.5, { setType: "work" }),
    loaded(5, 70, { setType: "failure" }), loaded(3, 60, { setType: "drop" })
  ]);
  const incomplete = suggest(increment, 3, sets);
  assert.equal(incomplete.kind, "baseline");
  assert.equal(incomplete.reason, "insufficient-work-sets");
  assert.match(incomplete.detail, /2 regular work sets.*calls for 3/);
  const enough = suggest(increment, 2, sets);
  assert.equal(enough.kind, "add-load");
  assert.equal(enough.load, 65);
});

test("reps and a uniform prior setup are needed without falling back to separate sessions", () => {
  for (const [left, right] of [
    [set(12), set(12, { resistance: "band-1" })],
    [loaded(12, 62.5), loaded(12, 65)],
    [loaded(12), loaded(12, 62.5, { unit: "lb" })],
    [loaded(12, 62.5, { setup: "High bar" }), loaded(12, 62.5, { setup: "Low bar" })],
    [set(12), set(12, { load: 5, unit: "kg" })]
  ]) {
    const result = suggest(increment, 2, [left, right]);
    assert.equal(result.kind, "baseline");
    assert.equal(result.reason, "mixed-setup");
    assert(!Object.hasOwn(result, "load"));
  }
  const timed = Object.freeze({ resistance: "bodyweight", durationSeconds: 60 });
  assert.equal(suggest(range, 2, [set(10), set(11), timed]).reason, "missing-reps");
  assert.equal(suggest(range, 1, [set("12")]).reason, "missing-reps");
  assert.equal(suggest(range, 1, [set(12, { resistance: "external-load" })]).reason, "invalid-setup");
  assert.equal(suggest(range, 1, { lastWeek: [set(12)], today: [set(12)] }).reason, "no-history");
});

test("below floor keeps the setup, and the weakest set sets the within-range target", () => {
  const band = { resistance: "band-3", setup: "  Double loop  ", load: 4, unit: "lb" };
  const below = suggest(increment, 2, [set(10, band), set(7, band)]);
  assert.equal(below.kind, "repeat");
  assert.equal(below.targetReps, 8);
  assert.equal(below.setup, "Double loop");
  assert.equal(below.load, 4);
  assert.match(below.message, /band level 3 plus 4 lb/);
  assert.match(below.detail, /7 reps/);

  const work = Object.freeze([loaded(12), loaded(12), loaded(10)]);
  const withinRange = suggest(increment, 2, work);
  assert.equal(withinRange.kind, "add-rep");
  assert.equal(withinRange.targetReps, 11);
  assert.equal(withinRange.load, 62.5);
  assert.match(withinRange.detail, /10 reps/);
  assert.equal(suggest(range, 1, [set(11)]).targetReps, 12);
});

test("top reps hold for bodyweight or band, and loaded lifts use only the configured unit and increment", () => {
  for (const setup of [set(13), set(12, { resistance: "band-2", load: 5, unit: "kg" })]) {
    const held = suggest(increment, 1, [setup]);
    assert.equal(held.kind, "target-reached");
    assert.equal(held.targetReps, 12);
    assert.equal(held.load, setup.load);
  }
  assert.equal(suggest(range, 1, [loaded(12)]).kind, "target-reached");
  const mismatch = suggest(increment, 1, [loaded(12, 50, { unit: "lb" })]);
  assert.equal(mismatch.reason, "unit-mismatch");
  assert.equal(mismatch.load, 50);
  assert.equal(mismatch.unit, "lb");

  const add = suggest({ ...range, loadStep: 0.2, loadUnit: "lb" }, 2, [
    loaded(12, 0.1, { unit: "lb" }), loaded(15, 0.1, { unit: "lb" })
  ]);
  assert.equal(add.kind, "add-load");
  assert.equal(add.targetReps, 8);
  assert.equal(add.load, 0.3);
  assert.equal(add.unit, "lb");
  assert.match(add.message, /8 reps per work set at 0\.3 lb/);
  assert.match(add.detail, /reached 12 reps/);
});

test("never rounds old loads or invents increments beyond the permitted logger values", () => {
  assert.equal(suggest(increment, 1, [loaded(12, 2497.5)]).load, 2500);
  const excessive = suggest(increment, 1, [loaded(12, 2497.51)]);
  assert.equal(excessive.reason, "load-limit");
  assert.equal(excessive.load, 2497.51);
  for (const step of [0, -2.5, 0.015, 2500.01, Number.POSITIVE_INFINITY, "2.5"]) {
    assert.equal(suggest({ ...increment, loadStep: step }, 1, [loaded(12)]).reason, "invalid-step");
  }
  const legacy = suggest(increment, 1, [loaded(12, 40.125)]);
  assert.equal(legacy.reason, "load-precision");
  assert.equal(legacy.load, 40.125);
});
