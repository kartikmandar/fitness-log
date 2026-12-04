"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const context = vm.createContext({ window: {} });
const core = readFileSync(path.join(__dirname, "../app/core.js"), "utf8");
vm.runInContext(core, context, { filename: "core.js" });
const log = context.window.FitnessLog;
const plain = (value) => JSON.parse(JSON.stringify(value));

function loaded(reps, load, unit = "kg", setup = "High bar", setType) {
  return { reps, load, unit, setup, resistance: "external-load", ...(setType ? { setType } : {}) };
}

test("completed work sets preserve date and routine-slot provenance alongside recorded warm-ups", () => {
  const fixture = {
    "2026-11-29": { workouts: { sunday: { squat: [loaded(8, 30)] } } },
    "2026-11-30": {
      workouts: {
        monday: { carry: [
          { durationSeconds: 30, distanceMeters: 53.2, resistance: "bodyweight" },
          { durationSeconds: 30, resistance: "bodyweight", setType: "warm-up" }
        ] },
        tuesday: { squat: [
          loaded(8, 60), loaded(6, 40, "kg", "High bar", "drop"),
          loaded(5, 65, "kg", "High bar", "failure")
        ] }
      }
    },
    "2026-12-02": { strength: true },
    "2026-12-06": {
      workouts: { wednesday: { squat: [loaded(3, 35, "kg", "High bar", "warm-up")] } }
    },
    "2026-12-07": {
      workouts: { monday: { squat: [loaded(3, 35, "kg", "High bar", "warm-up")] } }
    },
    "2026-12-14": { strength: true, steps: 1000 }
  };
  const during = log.summarize(fixture, "2026-12-03");
  assert.equal(during.workSetCount, 4);
  assert.deepEqual(plain(during.workSetSessions), [
    { date: "2026-11-30", slot: "monday", count: 1, warmUps: 1 },
    { date: "2026-11-30", slot: "tuesday", count: 3, warmUps: 0 },
    { date: "2026-12-06", slot: "wednesday", count: 0, warmUps: 1 }
  ]);
  assert.equal(log.summarize(fixture, "2026-12-07").workSetCount, 0);
  const quickLogOnly = log.summarize(fixture, "2026-12-14");
  assert.equal(quickLogOnly.workSetCount, null);
  assert.equal(quickLogOnly.workSetSessions.length, 0);
  assert.equal(log.summarize({}, "2026-12-14").workSetCount, null);
});

test("rep records use actual sets, keep exact resistance and load scopes, and retain the first tying set", () => {
  // Reverse chronology also verifies that object insertion order does not decide a tie.
  const records = {
    "2026-12-08": { workouts: { monday: { squat: [loaded(15, 60), loaded(2, 200)] } } },
    "2026-12-04": {
      workouts: {
        friday: { squat: [
          loaded(7, 60), loaded(9, 60, "kg", "  High bar  ", "drop"),
          loaded(2, 70, "kg", "High bar", "failure"), loaded(40, 100, "kg", "High bar", "warm-up"),
          loaded(16, 60, "lb"), loaded(11, 80, "kg", "Low bar")
        ] },
        saturday: {
          squat: [
            { reps: 15, resistance: "bodyweight" }, { reps: 10, resistance: "bodyweight", load: 5, unit: "kg" },
            { reps: 18, resistance: "band-1", setup: "Left anchor" }, { reps: 25, resistance: "band-1", setup: "Right anchor" },
            { reps: 17, resistance: "band-2", setup: "Left anchor" }
          ],
          unrelated: [loaded(8, 180)]
        }
      }
    },
    "2026-05-01": {
      workouts: {
        monday: { squat: [loaded(7, 60, "kg", "High bar", "warm-up"), loaded(9, 60)] }
      }
    }
  };
  const groups = log.exercisePersonalBests(records, "squat", "2026-12-06");
  const lookup = (set) => groups.find((group) => group.key === log.exerciseSetupKey(set));
  const high = lookup(loaded(1, 60));
  assert.deepEqual(plain(high.metrics.reps), { date: "2026-05-01", slot: "monday", setNumber: 2, value: 9 });
  assert.deepEqual(plain(high.heaviest), { date: "2026-12-04", slot: "friday", setNumber: 3, value: 70, unit: "kg", reps: 2 });
  assert.equal(lookup(loaded(1, 60, "lb")).heaviest.value, 60);
  assert.equal(lookup(loaded(1, 80, "kg", "Low bar")).heaviest.value, 80);
  assert.equal(lookup(loaded(1, 100)), undefined);
  const unweighted = lookup({ resistance: "bodyweight" });
  assert.equal(unweighted.metrics.reps.value, 15);
  assert.equal(unweighted.heaviest, undefined);
  assert.equal(lookup({ resistance: "bodyweight", load: 5, unit: "kg" }).metrics.reps.value, 10);
  assert.equal(lookup({ resistance: "band-1", setup: "Left anchor" }).metrics.reps.value, 18);
  assert.equal(lookup({ resistance: "band-2", setup: "Left anchor" }).metrics.reps.value, 17);
  assert.equal(lookup({ resistance: "band-1", setup: "Right anchor" }).metrics.reps.value, 25);
  const [following] = log.exercisePersonalBests(records, "squat", "2026-12-11");
  assert.equal(following.metrics.reps.value, 15);
  assert.equal(following.heaviest.value, 200);
  const chart = log.exerciseTrends(records, "2026-11-30", "squat");
  assert.equal(chart.find((group) => log.exerciseSetupKey(group) === high.key).sets, 2);
  assert.equal(chart.some((group) => group.load === 100), false);
});

test("duration and distance have separate sources and keep missing reps absent", () => {
  const records = {
    "2026-12-04": {
      workouts: {
        friday: {
          swimming: [
            { durationSeconds: 7200, distanceMeters: 1000, resistance: "bodyweight", setType: "warm-up" },
            { durationSeconds: 180, distanceMeters: 230, resistance: "bodyweight" },
            { distanceMeters: 310.27, resistance: "bodyweight" }
          ]
        }
      }
    }
  };
  const [record] = log.exercisePersonalBests(records, "swimming", "2026-12-06");
  assert.deepEqual(plain(record.metrics), {
    durationSeconds: { date: "2026-12-04", slot: "friday", setNumber: 2, value: 180 },
    distanceMeters: { date: "2026-12-04", slot: "friday", setNumber: 3, value: 310.3 }
  });
  assert.equal(record.heaviest, undefined);
  assert.equal(log.exercisePersonalBests(records, "swimming", "2026-12-03").length, 0);
});

test("weekly totals count only recorded work for the same setup, week, and side", () => {
  const rep = (reps, extra = {}) => ({ resistance: "band-2", setup: "Low anchor", side: "left", reps, ...extra });
  const carry = (measurements, setType) => ({ resistance: "bodyweight", ...measurements, ...(setType && { setType }) });
  const records = {
    "2026-11-29": { workouts: { sunday: { row: [rep(20)] } } },
    "2026-11-30": { workouts: {
      monday: { row: [rep(8), rep(3, { setType: "drop" }), rep(20, { setType: "warm-up" })] },
      thursday: { row: [rep(6, { setType: "failure" }), rep(5, { side: "right" }), rep(4, { resistance: "band-3" })] }
    } },
    "2026-12-02": { workouts: { wednesday: { carry: [
      carry({ durationSeconds: 30, distanceMeters: 53.2 }), carry({ durationSeconds: 45 }),
      carry({ distanceMeters: 100.3 }), carry({ durationSeconds: 80, distanceMeters: 80 }, "warm-up")
    ] } } },
    "2026-12-07": { workouts: { monday: { carry: [carry({ distanceMeters: 0.1 }), carry({ distanceMeters: 0.2 })] } } }
  };
  const [lowAnchor, heavierBand] = log.exerciseTrends(records, "2026-11-30", "row", "left");
  assert.equal(lowAnchor.totalReps, 17);
  assert.equal(lowAnchor.bestReps, 8);
  assert.deepEqual(plain(lowAnchor.measurementCounts), { reps: 3 });
  assert.equal(heavierBand.totalReps, 4);
  assert.equal(log.exerciseTrends(records, "2026-11-30", "row", "right")[0].totalReps, 5);
  assert.equal(log.exerciseTrends(records, "2026-11-30", "row", null).length, 0);
  assert.equal(log.exerciseTrends(records, "2026-11-23", "row", "left")[0].totalReps, 20);
  const [timed] = log.exerciseTrends(records, "2026-11-30", "carry");
  assert.equal(timed.totalDurationSeconds, 75);
  assert.equal(timed.totalDistanceMeters, 153.5);
  assert.deepEqual(plain(timed.measurementCounts), { durationSeconds: 2, distanceMeters: 2 });
  const [distanceOnly] = log.exerciseTrends(records, "2026-12-07", "carry");
  assert.equal(distanceOnly.totalDurationSeconds, undefined);
  assert.equal(distanceOnly.totalDistanceMeters, 0.3);
  assert.deepEqual(plain(distanceOnly.measurementCounts), { distanceMeters: 2 });
});

test("estimated strength keeps separate setups and sides while comparing kg and lb across weights", () => {
  const left = (set) => ({ ...set, side: "left" });
  const fixture = {
    "2026-12-07": { workouts: { monday: { squat: [left(loaded(4, 200))] } } },
    "2026-12-01": { workouts: { tuesday: { squat: [
      left(loaded(3, 200, "lb")), left(loaded(1, 150, "lb")), left(loaded(11, 200)),
      left(loaded(3, 200, "kg", "High bar", "warm-up")), left(loaded(3, 0)),
      left({ ...loaded(4, 100), resistance: "bodyweight" }), left(loaded(3, 200, "kg", "Assisted high bar")),
      { ...loaded(1, 400), side: "right" }
    ] } } },
    "2026-12-02": { workouts: { wednesday: { squat: [
      left(loaded(4, 20, "kg", "Low bar")), loaded(4, 300), left(loaded(10, 300, "kg", "Counter‑weight"))
    ] } } },
    "2026-11-25": { workouts: { wednesday: { squat: [left(loaded(5, 80)), left(loaded(5, 80))] } } },
    "2026-11-26": { workouts: { thursday: { squat: [left(loaded(5, 80))] } } }
  };
  const estimates = log.exerciseStrengthEstimates(fixture, "squat", "2026-12-06", "left");
  assert.deepEqual([...estimates.keys()], ["High bar", "Low bar"]);
  const high = estimates.get("High bar");
  const previous = high.weeks.get("2026-11-23");
  assert.equal(previous.date, "2026-11-25");
  assert.equal(previous.setNumber, 1);
  assert.ok(Math.abs(previous.value - 93.3333333333) < 1e-8);
  assert.deepEqual(plain(high.best), {
    date: "2026-12-01", slot: "tuesday", setNumber: 1, load: 200, unit: "lb", reps: 3,
    value: 200 * 0.45359237 * 1.1
  });
  assert.equal(high.weeks.get("2026-11-30"), high.best);
  assert.equal(high.weeks.has("2026-12-07"), false);
  assert.equal(log.exerciseStrengthEstimates(fixture, "squat", "2026-12-06", null).get("High bar").best.load, 300);
  const right = log.exerciseStrengthEstimates(fixture, "squat", "2026-12-06", "right").get("High bar").best;
  assert.equal(right.value, 400);
  try {
    log.configure({ timezone: "UTC", units: "imperial" });
    assert.ok(Math.abs(log.displayMeasurement("weight", high.best.value) - 220) < 1e-10);
  } finally {
    log.configure({ timezone: "UTC", units: "metric" });
  }
});

test("weekly volume adds only dated and unassisted external load across work-set types, sessions and units", () => {
  const left = (set) => ({ ...set, side: "left" });
  const fixture = {
    "2026-11-29": { workouts: { sunday: { row: [left(loaded(4, 25))] } } },
    "2026-11-30": { workouts: {
      monday: { row: [left(loaded(15, 20)), left(loaded(5, 40, "lb", "High bar", "drop")),
        left(loaded(10, 9, "kg", "High bar", "warm-up")), left(loaded(5, 20, "kg", "Assisted row")),
        left({ ...loaded(8, 8), resistance: "bodyweight" }), left({ ...loaded(8, 8), resistance: "band-3" }),
        left({ resistance: "external-load", durationSeconds: 30, load: 25, unit: "kg" })] },
      tuesday: { row: [left(loaded(6, 25, "kg", " High bar ", "failure")),
        { ...loaded(4, 30), side: "right" }, loaded(10, 10), left(loaded(2, 10, "kg", "Counter‑weight"))] }
    } },
    "2026-12-03": { workouts: { thursday: { row: [left(loaded(5, 12, "kg", "Low bar"))] } } },
    "2026-12-04": { workouts: { friday: { row: [left(loaded(7, 100))] } } },
    "2026-12-14": { workouts: { monday: { row: [left(loaded(4, 0))] } } }
  };
  const before = plain(fixture);
  const throughThursday = log.exerciseLoadVolumes(fixture, "row", "2026-12-03", "left");
  const high = throughThursday.get("High bar");
  assert.deepEqual([...throughThursday.keys()], ["High bar", "Low bar"]);
  assert.deepEqual(plain(high.get("2026-11-23")), { kilogramsReps: 100, sets: 1 });
  assert.deepEqual(plain(high.get("2026-11-30")), { kilogramsReps: 450 + 200 * 0.45359237, sets: 3 });
  assert.deepEqual(plain(throughThursday.get("Low bar").get("2026-11-30")), { kilogramsReps: 60, sets: 1 });
  assert.deepEqual(plain(log.exerciseLoadVolumes(fixture, "row", "2026-12-03", "right")
    .get("High bar").get("2026-11-30")), { kilogramsReps: 120, sets: 1 });
  assert.deepEqual(plain(log.exerciseLoadVolumes(fixture, "row", "2026-12-03", null)
    .get("High bar").get("2026-11-30")), { kilogramsReps: 100, sets: 1 });
  const later = log.exerciseLoadVolumes(fixture, "row", "2026-12-14", "left").get("High bar");
  assert.equal(later.has("2026-12-07"), false);
  assert.deepEqual(plain(later.get("2026-12-14")), { kilogramsReps: 0, sets: 1 });
  assert.deepEqual(fixture, before);
});
