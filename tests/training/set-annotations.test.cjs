"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = path.join(__dirname, "..", "..", "app", "core.js");
const context = vm.createContext({ window: {} });
vm.runInContext(fs.readFileSync(script, "utf8"), context, { filename: script });
const log = context.window.FitnessLog;
const date = "2026-10-22";
const baseSet = { reps: 12, resistance: "bodyweight" };

function workout(set) {
  return { workouts: { thursday: { "floor-push-up": [{ ...baseSet, ...set }] } } };
}

function checkSet(entry) {
  return entry.workouts.thursday["floor-push-up"][0];
}

test("old or explicit normal work sets omit annotations unless entered", () => {
  for (const set of [{}, { setType: "work" }]) {
    const actual = checkSet(log.clean(workout(set)));
    assert.equal(actual.reps, 12);
    assert(!Object.hasOwn(actual, "setType"));
    assert(!Object.hasOwn(actual, "rpe"));
    assert(!Object.hasOwn(actual, "rir"));
    assert(!Object.hasOwn(actual, "side"));
  }
});

test("workout backup round-trips set tags and the user's selected effort", () => {
  for (const [setType, rpe] of [["warm-up", 6.5], ["drop", 8], ["failure", 10]]) {
    const records = { [date]: workout({ setType, rpe }) };
    const saved = checkSet(log.parseBackup(log.makeBackup(records))[date]);
    assert.equal(saved.setType, setType);
    assert.equal(saved.rpe, rpe);
  }
  const timed = log.clean({ workouts: { thursday: { "rower-interval": [
    { durationSeconds: 30, distanceMeters: 150, resistance: "bodyweight", rpe: 9.5 }
  ] } } });
  assert.equal(timed.workouts.thursday["rower-interval"][0].rpe, 9.5);
});

test("invalid annotation fields are rejected during normal clean or import", () => {
  for (const setType of ["unknown", "__proto__", null, 2]) {
    assert.throws(() => log.parseBackup(log.makeBackup({ [date]: workout({ setType }) })), /supported set type/);
  }
  for (const rpe of [0, 7.3, 10.5, "8", true, null]) {
    assert.throws(() => log.clean(workout({ rpe })), /half-point steps/);
  }
});

test("reps in reserve is an independent optional integer, including measured zero", () => {
  for (const rir of [0, 3, 10]) {
    const records = { [date]: workout({ rpe: 9.5, rir }) };
    const saved = checkSet(log.parseBackup(log.makeBackup(records))[date]);
    assert.equal(saved.rpe, 9.5);
    assert.equal(saved.rir, rir);
  }
  for (const rir of [-1, 0.5, 11, "3", true, null, NaN]) {
    assert.throws(() => log.clean(workout({ rir })), /Reps in reserve/);
  }
  const timed = { workouts: { thursday: { "rower-interval": [
    { durationSeconds: 30, distanceMeters: 150, resistance: "bodyweight", rir: 3 }
  ] } } };
  assert.throws(() => log.clean(timed), /requires logged reps/);
});

test("weekly RIR averages use only marked work sets in the same setup", () => {
  const hardSet = { ...baseSet, load: 10, unit: "kg", resistance: "external-load" };
  const records = { [date]: { workouts: { thursday: { "floor-push-up": [
    { ...hardSet, rir: 0 }, { ...hardSet, rpe: 8 }, { ...hardSet, rir: 3 },
    { ...hardSet, rir: 9, setType: "warm-up" }, { ...hardSet, load: 12, rir: 2 }, baseSet
  ] } } } };
  const setups = log.exerciseTrends(records, date, "floor-push-up");
  assert.equal(setups[0].sets, 3);
  assert.equal(setups[0].rirCount, 2);
  assert.equal(setups[0].averageRir, 1.5);
  assert.equal(setups[1].averageRir, 2);
  assert.equal(Object.hasOwn(setups[2], "averageRir"), false);
});

test("left and right are optional set values that survive JSON backup and scope records", () => {
  const left = { ...baseSet, reps: 6, side: "left", rir: 0 };
  const right = { ...baseSet, reps: 10, side: "right", rir: 4 };
  const records = { [date]: { workouts: { thursday: { "floor-push-up": [left, baseSet, right] } } } };
  const recovered = log.parseBackup(log.makeBackup(records));
  assert.equal(checkSet(recovered[date]).side, "left");
  assert.equal(recovered[date].workouts.thursday["floor-push-up"][2].side, "right");
  assert.equal(log.exerciseTrends(recovered, date, "floor-push-up", "left")[0].averageRir, 0);
  assert.equal(log.exerciseTrends(recovered, date, "floor-push-up", "right")[0].bestReps, 10);
  assert.equal(log.exerciseTrends(recovered, date, "floor-push-up", null)[0].bestReps, 12);
  assert.equal(log.exercisePersonalBests(recovered, "floor-push-up", date, "right")[0].metrics.reps.setNumber, 3);
  assert.equal(log.summarize(recovered, date).workSetCount, 3);
  for (const side of ["Left", "", "both", null, [], "__proto__"]) {
    assert.throws(() => log.clean(workout({ side })), /Choose Left or Right/);
  }
});
