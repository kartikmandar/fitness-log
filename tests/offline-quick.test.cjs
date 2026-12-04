"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const context = vm.createContext({ window: {} });
for (const file of ["core.js", "offline-quick.js"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "app", file), "utf8"), context);
}
const { same, prune, reconcile, project } = context.window.FitnessOfflineQuick;
const plain = (value) => JSON.parse(JSON.stringify(value));
const day = "2026-02-02";
const row = { exerciseId: "row", name: "Row" };
const press = { exerciseId: "press", name: "Press" };
const curl = { exerciseId: "curl", name: "Curl" };
const marker = (...exercises) => ({ slot: "monday", exercises });
const sets = (...ids) => ({ monday: Object.fromEntries(ids.map((id) => [id, [{ reps: 6, resistance: "bodyweight" }]])) });

test("compares canonical Quick Workout slot, exercise IDs, label and order", () => {
  assert.equal(same(null, undefined), true);
  assert.equal(same(marker(row), null), false);
  assert.equal(same(marker(row, press), marker({ ...row }, { ...press })), true);
  assert.equal(same(marker(row, press), marker(press, row)), false);
  assert.equal(same(marker(row), marker({ ...row, name: "Renamed row" })), false);
  assert.equal(same(marker(row), marker({ ...row, exerciseId: "another-row" })), false);
  assert.equal(same(marker(row), { slot: "tuesday", exercises: [row] }), false);
});

test("an older queue with no Quick fields keeps server labels for surviving sets", () => {
  const renamed = { ...row, name: "Server row" };
  const remote = marker(renamed, press);
  const oldEntry = { baseline: sets("row", "press"), workouts: sets("row") };
  assert.deepEqual(plain(reconcile(oldEntry, remote, sets("row", "curl"))), {
    quickWorkout: marker(renamed), conflict: null,
  });
  assert.equal(prune(remote, sets("curl")), null);
  assert.deepEqual(remote, marker(renamed, press));
});

test("an explicit null deletes an unchanged marker or conflicts with a remote rename", () => {
  const workouts = sets("row");
  const baseline = marker(row);
  const entry = { workouts, quickBaseline: baseline, quickWorkout: null };
  assert.deepEqual(plain(reconcile(entry, baseline, workouts)), { quickWorkout: null, conflict: null });

  const remote = marker({ ...row, name: "Server row" });
  assert.deepEqual(plain(reconcile(entry, remote, workouts)), {
    quickWorkout: remote, conflict: { device: null, server: remote },
  });
  assert.deepEqual(plain(reconcile(entry, remote, workouts, "device")), {
    quickWorkout: null, conflict: { device: null, server: remote },
  });
  assert.deepEqual(plain(reconcile({ ...entry, quickBaseline: null }, remote, workouts)), {
    quickWorkout: remote, conflict: null,
  });
});

test("a local set-only removal does not replace remote names or entries", () => {
  const entry = { workouts: sets("press"), quickBaseline: marker(row, press), quickWorkout: marker(press) };
  const renamed = { ...press, name: "Server press" };
  const remote = marker(row, renamed, curl);
  assert.deepEqual(plain(reconcile(entry, remote, sets("press", "curl"))), {
    quickWorkout: marker(renamed, curl), conflict: null,
  });
  // The set conflict may instead keep the server's row sets. Its row label can survive as well.
  assert.deepEqual(plain(reconcile(entry, remote, sets("row", "press", "curl"), "server")), {
    quickWorkout: remote, conflict: null,
  });
});

test("reports competing Quick label/order edits and applies a preference to that metadata only", () => {
  const workouts = sets("row", "press", "curl");
  const mergedWorkouts = sets("row", "press", "unrelated");
  const entry = { workouts, quickBaseline: marker(row, press, curl), quickWorkout: marker(press, row, curl) };
  const renamed = { ...row, name: "Server row" };
  const remote = marker(renamed, press, curl);
  const device = marker(press, row);
  const server = marker(renamed, press);
  for (const [preference, expected] of [[undefined, server], ["server", server], ["device", device]]) {
    assert.deepEqual(plain(reconcile(entry, remote, mergedWorkouts, preference)), {
      quickWorkout: expected, conflict: { device, server },
    });
  }
  assert.deepEqual(mergedWorkouts, sets("row", "press", "unrelated"));
});

test("keeps independent local metadata and collapses agreeing or pruned edits", () => {
  const renamed = { ...row, name: "Device row" };
  const workouts = sets("row", "press");
  const baseline = marker(row, press);
  const local = marker(renamed, press);
  const entry = { workouts, quickBaseline: baseline, quickWorkout: local };
  assert.deepEqual(plain(reconcile(entry, baseline, sets("row", "press", "curl"))), {
    quickWorkout: local, conflict: null,
  });
  assert.deepEqual(plain(reconcile(entry, local, workouts)), { quickWorkout: local, conflict: null });
  const remote = marker({ ...row, name: "Server row" }, press);
  assert.deepEqual(plain(reconcile(entry, remote, sets("press"))), { quickWorkout: marker(press), conflict: null });
});

test("merges independently created Quick Workouts in server order followed by device order", () => {
  const pull = { exerciseId: "pull", name: "Device pull" };
  const entry = { workouts: sets("curl", "pull"), quickBaseline: null, quickWorkout: marker(curl, pull) };
  const remote = marker(press, row);
  const result = reconcile(entry, remote, sets("row", "press", "curl", "pull"));
  assert.deepEqual(plain(result), { quickWorkout: marker(press, row, curl, pull), conflict: null });
  assert.deepEqual(entry.quickWorkout, marker(curl, pull));
  assert.deepEqual(remote, marker(press, row));
});

test("merges disjoint append-only changes after an unchanged baseline prefix", () => {
  const pull = { exerciseId: "pull", name: "Pull" };
  const squat = { exerciseId: "squat", name: "Squat" };
  const baseline = marker(row, press);
  const entry = { workouts: sets("row", "press", "curl", "pull"), quickBaseline: baseline,
    quickWorkout: marker(row, press, pull, curl) };
  const remote = marker(row, press, squat);
  const workouts = sets("row", "press", "curl", "pull", "squat");
  assert.deepEqual(plain(reconcile(entry, remote, workouts, "device")), {
    quickWorkout: marker(row, press, squat, pull, curl), conflict: null,
  });
});

test("requires review of append candidates with overlapping additions or a changed baseline prefix", () => {
  const pull = { exerciseId: "pull", name: "Pull" };
  const entry = { workouts: sets("row", "press", "curl"), quickBaseline: marker(row, press),
    quickWorkout: marker(row, press, curl) };
  for (const remote of [
    marker(row, press, { ...curl, name: "Server curl" }),
    marker({ ...row, name: "Server row" }, press, pull),
    marker(press, row, pull),
    marker(row, pull)
  ]) {
    assert.deepEqual(plain(reconcile(entry, remote, sets("row", "press", "curl", "pull"))), {
      quickWorkout: remote, conflict: { device: entry.quickWorkout, server: remote },
    });
  }
});

test("merges at the 16-exercise limit and leaves an oversized union for review", () => {
  const makeExercises = (start, count) => Array.from({ length: count }, (_, index) => ({
    exerciseId: `exercise-${start + index}`, name: `Exercise ${start + index}`,
  }));
  const prefix = makeExercises(0, 14);
  const [deviceAddition, serverAddition, extra] = makeExercises(14, 3);
  const workoutSets = (exercises) => sets(...exercises.map(({ exerciseId }) => exerciseId));
  const entry = { workouts: workoutSets([...prefix, deviceAddition]), quickBaseline: marker(...prefix),
    quickWorkout: marker(...prefix, deviceAddition) };
  assert.deepEqual(plain(reconcile(entry, marker(...prefix, serverAddition),
    workoutSets([...prefix, deviceAddition, serverAddition]))), {
    quickWorkout: marker(...prefix, serverAddition, deviceAddition), conflict: null,
  });
  const remote = marker(...prefix, serverAddition, extra);
  assert.deepEqual(plain(reconcile(entry, remote, workoutSets([...prefix, deviceAddition, serverAddition, extra]))), {
    quickWorkout: remote, conflict: { device: entry.quickWorkout, server: remote },
  });
});

test("projects a pending marker or explicit removal and prunes cached labels for older entries", () => {
  const baseline = { quickWorkouts: { [day]: marker(row, press) }, workouts: { [day]: sets("row", "press") }, pending: {} };
  assert.deepEqual(plain(project(baseline, day)), marker(row, press));
  const pending = { workouts: sets("row") };
  assert.deepEqual(plain(project({ ...baseline, pending: { [day]: pending } }, day)), marker(row));
  assert.equal(project({ ...baseline, pending: { [day]: { ...pending, quickWorkout: null } } }, day), null);
  const chosen = marker({ ...row, name: "Device row" });
  assert.deepEqual(plain(project({ ...baseline, pending: { [day]: { ...pending, quickWorkout: chosen } } }, day)), chosen);
});
