"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = path.join(__dirname, "..", "app", "training-log.js");
const sandbox = { window: {} };
vm.runInNewContext(readFileSync(path.join(__dirname, "..", "app", "core.js"), "utf8"), sandbox, { filename: "core.js" });
vm.runInNewContext(readFileSync(script, "utf8"), sandbox, { filename: script });
const { createIntervalClock, intervalStations } = sandbox.window.WorkoutLogger;

const stations = [
  { id: "hang", name: "Hang", set: 1 },
  { id: "plank", name: "Plank", set: 1 }
];

function serializedSnapshot(clock) {
  return JSON.parse(JSON.stringify(clock.snapshot()));
}

test("the timer follows each set's duration through a paired workout and its resumed checkpoint", () => {
  const exercises = [[{
    id: "hold", name: "Hold", trackingType: "time", targetSets: 3, targetDurationSeconds: 20,
    setTargets: [{ setNumber: 1, durationSeconds: 12 }, { setNumber: 3, durationSeconds: 35 }]
  }, {
    id: "plank", name: "Plank", trackingType: "time", targetSets: 2, targetRestSeconds: 0,
    setTargets: [{ setNumber: 2, durationSeconds: 18 }]
  }, {
    id: "row", name: "Row", trackingType: "weight_reps", targetSets: 1,
    setTargets: [{ setNumber: 1, reps: 12 }]
  }]];
  const timed = intervalStations(exercises);
  assert.deepEqual(Array.from(timed, ({ id, set, targetDurationSeconds }) => [id, set, targetDurationSeconds]), [
    ["hold", 1, 12], ["plank", 1, undefined], ["hold", 2, 20], ["plank", 2, 18], ["hold", 3, 35]
  ]);
  let time = 0;
  const first = createIntervalClock(() => time);
  assert.equal(first.start(timed, 7, 0), true);
  assert.equal(first.read().seconds, 12);
  time = 12_000;
  assert.equal(first.read().seconds, 7);
  time = 19_000;
  assert.equal(first.read().seconds, 20);
  time = 40_000;
  const resumed = createIntervalClock(() => time);
  assert.equal(resumed.restore(serializedSnapshot(first), timed), true);
  assert.equal(resumed.read().phase.station.set, 2);
  assert.equal(resumed.read().seconds, 17);
  time = 57_000;
  assert.equal(resumed.read().seconds, 35);
});

test("a running checkpoint catches up through work and rest after restart", () => {
  let time = 10_000;
  const first = createIntervalClock(() => time);
  assert.equal(first.start(stations, 4, 2), true);
  time += 2_199;
  const saved = serializedSnapshot(first);
  assert.deepEqual(saved, { workSeconds: 4, restSeconds: 2, state: "running", index: 0, deadline: 14_000 });

  const reopened = createIntervalClock(() => time);
  time = 15_000;
  assert.equal(reopened.restore(saved, stations), true);
  assert.equal(reopened.read().phase.kind, "rest");
  assert.equal(reopened.read().seconds, 1);
  assert.equal(reopened.read().nextWork, stations[1]);
  time = 16_000;
  assert.equal(reopened.read().phase.station, stations[1]);
  assert.equal(reopened.read().seconds, 4);
  time = 20_000;
  assert.equal(reopened.read().state, "complete");
  assert.equal(reopened.read().next, undefined);
  assert.equal(reopened.read().seconds, 0);

  const afterFinish = createIntervalClock(() => time);
  time += 20_000;
  assert.equal(afterFinish.restore(saved, stations), true);
  assert.equal(afterFinish.read().state, "complete");
});

test("paused checkpoints restore exact milliseconds, including after skipping a phase", () => {
  let time = 10_000;
  const first = createIntervalClock(() => time);
  first.start(stations, 4, 2);
  time = 14_333;
  first.pause();
  const saved = serializedSnapshot(first);
  assert.deepEqual(saved, { workSeconds: 4, restSeconds: 2, state: "paused", index: 1, remaining: 1_667 });

  time = 1_000_000;
  const reopened = createIntervalClock(() => time);
  assert.equal(reopened.restore(saved, stations), true);
  assert.equal(reopened.read().state, "paused");
  reopened.resume();
  time += 1_666;
  assert.equal(reopened.read().phase.kind, "rest");
  time += 1;
  assert.equal(reopened.read().phase.station, stations[1]);
  reopened.pause();
  reopened.skip();
  const completed = serializedSnapshot(reopened);
  assert.deepEqual(completed, { workSeconds: 4, restSeconds: 2, state: "complete", index: 3 });
  assert.equal(first.restore(completed, stations), true);
  assert.equal(first.read().state, "complete");
  first.reset();
  assert.equal(first.snapshot(), null);
});

test("invalid serialized timing cannot replace the current clock", () => {
  const time = 10_000;
  const clock = createIntervalClock(() => time);
  clock.start(stations, 10, 0);
  const original = serializedSnapshot(clock);
  const invalid = [
    null, [], "running",
    { ...original, workSeconds: "10" },
    { ...original, workSeconds: 0 },
    { ...original, restSeconds: 601 },
    { ...original, restSeconds: false },
    { ...original, state: "idle" },
    { ...original, deadline: null },
    { ...original, deadline: -1 },
    { ...original, deadline: Number.MAX_SAFE_INTEGER },
    { ...original, index: -1 },
    { ...original, index: 1.5 },
    { ...original, index: 2 },
    { ...original, state: "complete", index: 1 },
    { ...original, state: "paused", remaining: 0 },
    { ...original, state: "paused", remaining: 10_001 }
  ];
  for (const saved of invalid) {
    assert.equal(clock.restore(saved, stations), false, JSON.stringify(saved));
    assert.deepEqual(serializedSnapshot(clock), original);
  }
  assert.equal(clock.restore(original, []), false);
  assert.deepEqual(serializedSnapshot(clock), original);
});

test("prescribed rest overrides the fallback with positive or zero values and restores mid-rest", () => {
  let time = 10_000;
  const schedule = [
    { ...stations[0], targetRestSeconds: 7 },
    { ...stations[1], targetRestSeconds: 0 },
    { ...stations[0], set: 2 },
    { ...stations[1], set: 2, targetRestSeconds: 600 },
  ];
  const clock = createIntervalClock(() => time);
  assert.equal(clock.start(schedule, 4, 2), true);
  time += 5_000;
  assert.equal(clock.read().phase.kind, "rest");
  assert.equal(clock.read().seconds, 6);
  const reopened = createIntervalClock(() => time);
  assert.equal(reopened.restore(serializedSnapshot(clock), schedule), true);
  time += 6_000;
  assert.equal(reopened.read().phase.station, schedule[1]);
  time += 4_000;
  assert.equal(reopened.read().phase.station, schedule[2]);
  time += 4_000;
  assert.equal(reopened.read().phase.kind, "rest");
  assert.equal(reopened.read().seconds, 2);
  time += 2_000;
  assert.equal(reopened.read().phase.station, schedule[3]);
  time += 4_000;
  assert.equal(reopened.read().state, "complete");
});
