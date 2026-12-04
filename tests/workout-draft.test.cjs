"use strict";

const assert = require("node:assert/strict");
const { webcrypto } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const { setImmediate: finishLoading, setTimeout: delay } = require("node:timers/promises");
const vm = require("node:vm");

function load(storage, crypto = webcrypto) {
  const values = new Map();
  const context = vm.createContext({ TextEncoder, structuredClone, window: { crypto, sessionStorage: storage ?? {
    getItem: (key) => values.get(key),
    setItem: (key, value) => values.set(key, value),
    removeItem: (key) => values.delete(key)
  } } });
  for (const file of ["core.js", "workout-draft.js"]) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "app", file), "utf8"), context);
  }
  return { draft: context.window.FitnessWorkoutDraft, values, storage: context.window.sessionStorage };
}

const day = "2026-03-16";
const zone = "Europe/Rome";
const scope = "a".repeat(64);
const otherScope = "b".repeat(64);
const baseline = { monday: { "floor-push-up": [
  { reps: 10, resistance: "bodyweight", setup: "Original first setup" },
  { reps: 12, resistance: "bodyweight", setup: "Original second setup" }
] } };
const workouts = { monday: { "floor-push-up": [
  { reps: 14, resistance: "bodyweight", savedIndex: 1, setup: "Unsaved setup note" },
  { reps: 15, resistance: "bodyweight", token: "Private token", health: { steps: 100 }, notes: "Private note" }
] } };

test("tab draft contains only bounded set fields and can reattach the unchanged journal setup", () => {
  const { draft, values } = load();
  const saved = draft.save({ date: day, revision: 6, zone, selected: "monday", baseline, workouts });
  assert.equal(saved, true);
  assert.equal(values.size, 1);
  assert.doesNotMatch([...values.values()][0], /setup|Private|health|token|notes|Original/);
  const local = draft.read();
  assert.equal(Object.hasOwn(local, "quickWorkout"), false);
  assert.equal(Object.hasOwn(local, "exerciseSwaps"), false);
  assert.equal(local.workouts.monday["floor-push-up"][0].reps, 14);
  assert.equal(draft.matchesBaseline(local, day, 6, zone, baseline), true);
  const materialized = draft.materialize(local, baseline);
  assert.equal(materialized.monday["floor-push-up"][0].setup, "Original second setup");
  assert.equal(materialized.monday["floor-push-up"][1].setup, undefined);
  assert.equal(baseline.monday["floor-push-up"][1].reps, 12);
  draft.clear();
  assert.equal(draft.read(), null);
});

test("recovery requires the same date, reporting zone, saved revision and set baseline", () => {
  const { draft } = load();
  draft.save({ date: day, revision: 6, zone, selected: "monday", baseline, workouts });
  const local = draft.read();
  assert.equal(draft.matchesBaseline(local, day, 7, zone, baseline), false);
  assert.equal(draft.matchesBaseline(local, "2026-03-15", 6, zone, baseline), false);
  assert.equal(draft.matchesBaseline(local, day, 6, "UTC", baseline), false);
  assert.equal(draft.matchesBaseline(local, day, 6, zone, {}), false);
  assert.equal(draft.changed(baseline, workouts), true);
  assert.equal(draft.changed(baseline, draft.materialize({ workouts: baseline }, baseline)), false);
});

test("the pending set write survives reload only in its journal scope and contains no annotations", () => {
  const { draft, values, storage } = load();
  const row = { reps: 12, resistance: "bodyweight", setup: "Private setup", note: "Private note" };
  const body = { operationId: `${Date.now()}.12345678-9abc-4def-8abc-123456789abc`,
    date: day, slot: "monday", exerciseId: "floor-push-up", target: { plannedSetNumber: 2 },
    baseline: null, set: draft.setMeasurement(row), draftScope: scope };
  const store = draft.createSetWriteStorage();
  store.set(body, scope);
  assert.doesNotMatch([...values.values()][0], /Private|setup|note/);
  const reloaded = load(storage).draft.createSetWriteStorage();
  assert.equal(JSON.stringify(reloaded.read(scope)), JSON.stringify(body));
  assert.equal(reloaded.read(otherScope), null);
  assert.equal(values.size, 0);
  store.set({ ...body, set: row }, scope);
  assert.equal(values.size, 0);
});

test("a confirmed sparse set can rebase a recovered draft without saving the sibling or masking a remote change", async () => {
  const { draft } = load({}, {});
  const { draft: recovery } = load(undefined, {});
  const create = { reps: 12, resistance: "bodyweight", plannedSetNumber: 2 };
  const sibling = { reps: 15, resistance: "bodyweight", plannedSetNumber: 3 };
  const localRows = [{ ...create, planIndex: 1 }, { ...sibling, planIndex: 2 }];
  const saved = { workouts: { monday: { "floor-push-up": [create] } } };
  const body = { date: day, slot: "monday", exerciseId: "floor-push-up", target: { plannedSetNumber: 2 }, baseline: null };
  const context = { date: day, revision: 10, previousRevision: 9, zone, scope };
  assert.equal(recovery.save({ date: day, revision: 9, zone, scope, selected: "monday", baseline: {},
    workouts: { monday: { "floor-push-up": localRows } } }), true);
  const held = recovery.read(scope);
  const remote = draft.replaceSavedSet(saved, day, body.slot, body.exerciseId, 1, { reps: 7, resistance: "bodyweight", plannedSetNumber: 1 });
  assert.equal(await recovery.rebaseVerifiedSet(held, body, remote, 0, context), false);
  assert.equal(await recovery.rebaseVerifiedSet(held, body, saved, 0, context), true);
  const rebased = recovery.read(scope);
  assert.equal(await recovery.verifyBaseline(rebased, { ...context, entry: saved }), true);
  const restored = recovery.materialize(rebased, saved.workouts).monday["floor-push-up"];
  assert.equal(restored[1].savedIndex, 0);
  assert.equal(restored[2].reps, 15);
  assert.equal(restored[2].savedIndex, undefined);
  assert.equal(saved.workouts.monday["floor-push-up"].length, 1);
});

test("a bounded rotation-only draft retains the marker without storing unrelated journal values", () => {
  const { draft, values, storage } = load();
  const rotationCompletion = { rotationId: "cycle-a", routineId: "routine-a", ordinal: 2 };
  const origin = { date: day, revision: 6, zone, scope, entry: { health: { weightKg: 76 }, notes: "Private journal note" } };
  assert.equal(draft.save({ ...origin, selected: "monday", rotationCompletion }), true);
  const restored = load(storage).draft.read(scope);
  assert.deepEqual(JSON.parse(JSON.stringify(restored.rotationCompletion)), rotationCompletion);
  assert.deepEqual(Object.keys(restored.workouts), []);
  assert.doesNotMatch([...values.values()][0], /Private|health|weightKg/);

  for (const invalid of [{ ...rotationCompletion, ordinal: -1 }, { ...rotationCompletion, extra: true }, "cycle-a"]) {
    assert.equal(draft.save({ ...origin, selected: "monday", workouts, rotationCompletion: invalid }), true);
    assert.equal(draft.read(scope).rotationCompletion, undefined);
    assert.equal(draft.read(scope).workouts.monday["floor-push-up"][0].reps, 14);
  }
  assert.equal(draft.save({ ...origin, selected: "tuesday", workouts, rotationCompletion }), true);
  assert.equal(draft.read(scope).rotationCompletion, undefined);
  const quickWorkout = { slot: "monday", exercises: [{ exerciseId: "floor-push-up", name: "Quick push-up" }] };
  assert.equal(draft.save({ ...origin, selected: "monday", workouts, rotationCompletion, quickWorkout }), true);
  assert.equal(draft.read(scope).rotationCompletion, undefined);
  assert.equal(draft.read(otherScope), null);
});

test("a concurrent completion alone permits set review only when the rest of the saved workout still matches", async () => {
  const { draft, storage } = load();
  const rotationCompletion = { rotationId: "cycle-a", routineId: "routine-a", ordinal: 2 };
  const origin = { date: day, revision: 6, zone, scope, entry: { workouts: baseline, notes: "Private journal note" } };
  assert.equal(draft.save({ ...origin, selected: "monday", baseline, workouts, rotationCompletion }), true);
  const limit = Date.now() + 3000;
  while (!draft.read(scope)?.rotationFingerprint && Date.now() < limit) await delay(5);
  const reopened = load(storage).draft;
  const local = reopened.read(scope);
  assert.match(local.rotationFingerprint, /^[a-f0-9]{64}$/);
  assert.notEqual(local.rotationFingerprint, local.fingerprint);
  const completed = { ...origin, revision: 7, entry: { ...origin.entry, strength: true, rotationCompletion } };
  assert.equal(await reopened.verifyBaseline(local, completed), true);
  assert.equal(await reopened.verifyBaseline(local, { ...completed, scope: otherScope }), false);
  assert.equal(await reopened.verifyBaseline(local, { ...completed, entry: { ...completed.entry, workouts } }), false);
  assert.equal(await reopened.verifyBaseline(local, { ...completed, entry: { ...completed.entry, chairReps: 8 } }), false);
  const savedSet = reopened.materialize(local, completed.entry.workouts).monday["floor-push-up"][0];
  assert.equal(savedSet.reps, 14);
  assert.equal(savedSet.setup, "Original second setup");
});

test("scoped recovery accepts another date's revision but rejects changes to the complete saved workout", async () => {
  const { draft, values, storage } = load();
  const journal = {
    [day]: { workouts: baseline, quickWorkout: { slot: "monday", exercises: [{ exerciseId: "floor-push-up", name: "Fixture push-up" }] },
      exerciseSwaps: { monday: { row: "floor-push-up" } },
      rotationCompletion: { rotationId: "cycle-a", routineId: "routine-a", ordinal: 2 },
      notes: "Private same-day notes should stay outside the fingerprint" },
    "2026-03-17": { workouts: { tuesday: { row: [{ reps: 6, resistance: "bodyweight" }] } } }
  };
  const origin = { date: day, revision: 6, zone, scope, entry: journal[day] };
  assert.equal(draft.save({ ...origin, selected: "monday", baseline, workouts }), true);
  const limit = Date.now() + 3000;
  while (!draft.read(scope)?.fingerprint && Date.now() < limit) await delay(5);
  const reopened = load(storage).draft;
  const local = reopened.read(scope);
  assert.match(local.fingerprint, /^[a-f0-9]{64}$/);
  const contents = [...values.values()][0];
  assert.doesNotMatch(contents, /setup|Private|notes|Original|Fixture push-up/);
  assert.equal(reopened.read(otherScope), null);
  assert.equal(await reopened.verifyBaseline(local, { ...origin, scope: otherScope }), false);

  const changedJournal = { ...journal, "2026-03-17": { notes: "Unrelated revision" } };
  assert.equal(await reopened.verifyBaseline(local, { ...origin, entry: changedJournal[day], revision: 7 }), true);
  assert.equal(await reopened.verifyBaseline(local, { ...origin, entry: { ...journal[day], notes: "A different journal note" }, revision: 7 }), true);
  assert.equal(await reopened.verifyBaseline(local, { ...origin, revision: 5 }), false);
  assert.equal(await reopened.verifyBaseline(local, { ...origin, date: "2026-03-17" }), false);
  assert.equal(await reopened.verifyBaseline(local, { ...origin, zone: "UTC" }), false);
  assert.equal(reopened.materialize(local, changedJournal[day].workouts).monday["floor-push-up"][0].setup, "Original second setup");

  const sets = baseline.monday["floor-push-up"];
  const changes = [
    { workouts: { monday: { "floor-push-up": [{ ...sets[0], setup: "Changed saved setup" }, sets[1]] } } },
    { workouts: { monday: { "floor-push-up": [{ ...sets[0], reps: 13 }, sets[1]] } } },
    { quickWorkout: { slot: "monday", exercises: [{ exerciseId: "floor-push-up", name: "Changed name" }] } },
    { exerciseSwaps: { monday: { squat: "floor-push-up" } } },
    { rotationCompletion: { ...journal[day].rotationCompletion, ordinal: 3 } },
    { strength: true }
  ];
  for (const change of changes) {
    const entry = { ...journal[day], ...change };
    assert.equal(await reopened.verifyBaseline(local, { ...origin, revision: 7, entry }), false, Object.keys(change)[0]);
  }
});

test("a strict draft can recover immediately and a delayed digest cannot overwrite edits or recreate a discard", async () => {
  const pending = [];
  const crypto = { subtle: { digest(...args) {
    return new Promise((resolve) => pending.push(async () => resolve(await webcrypto.subtle.digest(...args))));
  } } };
  const { draft, storage } = load(undefined, crypto);
  const origin = { date: day, revision: 6, zone, scope, entry: { workouts: baseline } };
  const input = { ...origin, selected: "monday", baseline, workouts };
  assert.equal(draft.save(input), true);
  const reopened = load(storage).draft;
  const first = reopened.read(scope);
  assert.equal(first.fingerprint, undefined);
  assert.equal(await reopened.verifyBaseline(first, origin), true);
  assert.equal(await reopened.verifyBaseline(first, { ...origin, revision: 7 }), false);
  assert.equal(reopened.read(otherScope), null);
  assert.equal(await reopened.verifyBaseline(first, { ...origin, scope: otherScope }), false);

  const revised = { monday: { "floor-push-up": [{ reps: 19, resistance: "bodyweight" }] } };
  assert.equal(draft.save({ ...input, workouts: revised }), true);
  const [finishFirst, finishSecond] = pending;
  await finishFirst();
  await finishLoading();
  const current = reopened.read(scope);
  assert.equal(current.fingerprint, undefined);
  assert.equal(current.workouts.monday["floor-push-up"][0].reps, 19);
  reopened.clear();
  await finishSecond();
  await finishLoading();
  assert.equal(reopened.read(scope), null);
});

test("tab recovery preserves manually entered zero RIR independently from RPE", () => {
  const { draft } = load();
  const saved = { monday: { row: [{ reps: 8, resistance: "bodyweight", rpe: 7.5 }] } };
  const annotated = { monday: { row: [
    { ...saved.monday.row[0], savedIndex: 0, rir: 0 },
    { durationSeconds: 60, resistance: "bodyweight", rir: 2 },
    { reps: 9, resistance: "bodyweight", rir: 1.5 }
  ] } };
  assert.equal(draft.changed(saved, { monday: { row: [annotated.monday.row[0]] } }), true);
  assert.equal(draft.save({ date: day, revision: 6, zone, selected: "monday", baseline: saved, workouts: annotated }), true);
  const restored = draft.materialize(draft.read(), saved).monday.row;
  assert.equal(restored[0].rir, 0);
  assert.equal(restored[0].rpe, 7.5);
  assert.equal(Object.hasOwn(restored[1], "rir"), false);
  assert.equal(Object.hasOwn(restored[2], "rir"), false);
});

test("a side-only correction is a draft change and recovers without copying the saved side", () => {
  const { draft, storage } = load();
  const saved = { monday: { row: [{ reps: 8, resistance: "bodyweight", side: "left" }] } };
  const workouts = { monday: { row: [
    { ...saved.monday.row[0], savedIndex: 0, side: "right" },
    { resistance: "bodyweight", side: "left" }
  ] } };
  assert.equal(draft.changed(saved, workouts), true);
  assert.equal(draft.save({ date: day, revision: 6, zone, selected: "monday", baseline: saved, workouts }), true);
  const reopened = load(storage).draft;
  const snapshot = reopened.read();
  const restored = reopened.materialize(snapshot, saved).monday.row;
  assert.equal(restored[0].side, "right");
  assert.equal(restored[1].side, "left");
  assert.equal(reopened.matchesBaseline(snapshot, day, 6, zone, {
    monday: { row: [{ ...saved.monday.row[0], side: "right" }] }
  }), false);
});

test("per-set drafts restore each edited row to its planned position after compact storage", () => {
  const { draft, values, storage } = load();
  const original = { reps: 6, resistance: "band-2", setup: "Saved setup", note: "Saved note" };
  const saved = { monday: { row: [original] } };
  const planned = { planIndex: 0, resistance: "external-load", load: 12, unit: "kg", usesPlannedLoad: true };
  const measured = { ...original, reps: 7, savedIndex: 0, planIndex: 1, setup: "Private setup", note: "Private note" };
  const edited = { planIndex: 3, resistance: "external-load", load: 0, unit: "lb", resistanceEdited: true };
  const workouts = { monday: { row: [planned, measured, edited] } };
  assert.equal(draft.save({ date: day, revision: 6, zone, selected: "monday", baseline: saved, workouts }), true);
  assert.doesNotMatch([...values.values()][0], /Saved setup|Saved note|Private setup|Private note/);
  const reopened = load(storage).draft;
  const snapshot = reopened.read();
  assert.equal(reopened.matchesBaseline(snapshot, day, 6, zone, saved), true);
  const plain = (value) => JSON.parse(JSON.stringify(value));
  assert.deepEqual(plain(snapshot.workouts.monday.row), [
    { reps: 7, resistance: "band-2", savedIndex: 0, planIndex: 1 }, edited
  ]);
  assert.deepEqual(plain(reopened.materialize(snapshot, saved).monday.row), [
    { usesPlannedLoad: true }, { ...original, reps: 7, savedIndex: 0, planIndex: 1 },
    { usesPlannedLoad: true }, edited
  ]);
});

test("per-set drafts retain an explicit resistance edit and ignore untouched planned defaults", () => {
  const { draft } = load();
  const entry = { date: day, revision: 6, zone, selected: "monday", baseline: {} };
  const planned = { planIndex: 0, resistance: "external-load", load: 12, unit: "kg", usesPlannedLoad: true };
  const band = { planIndex: 1, resistance: "band-2", resistanceEdited: true };
  const side = { ...planned, planIndex: 2, side: "left" };
  assert.equal(draft.changed({}, { monday: { row: [planned] } }), false);
  assert.equal(draft.changed({}, { monday: { row: [{ resistance: "band-2" }] } }), false);
  assert.equal(draft.changed({}, { monday: { row: [planned, band] } }), true);
  assert.equal(draft.save({ ...entry, workouts: { monday: { row: [planned, band, side] } } }), true);
  assert.deepEqual(JSON.parse(JSON.stringify(draft.materialize(draft.read(), {}).monday.row)), [
    { usesPlannedLoad: true }, band, { planIndex: 2, side: "left", usesPlannedLoad: true }
  ]);
});

test("malformed or mixed per-set draft positions preserve each actual edit in sequence", () => {
  const { draft, values } = load();
  const entry = { date: day, revision: 6, zone, selected: "monday", baseline: {} };
  const first = { resistance: "band-3", resistanceEdited: true };
  const second = { resistance: "external-load", load: 0, unit: "lb", reps: 10 };
  const initial = [{ ...first, planIndex: 1 }, { ...second, planIndex: 2 }];
  assert.equal(draft.save({ ...entry, workouts: { monday: { row: initial } } }), true);
  const [key] = values.keys();
  const stored = JSON.parse(values.get(key));
  for (const [firstIndex, secondIndex] of [[2, 2], [2, 1], [1, undefined], [-1, 2], [8, 2], ["1", 2], [1.5, 2]]) {
    stored.workouts.monday.row = [{ ...first, planIndex: firstIndex }, { ...second, planIndex: secondIndex }];
    values.set(key, JSON.stringify(stored));
    assert.deepEqual(JSON.parse(JSON.stringify(draft.materialize(draft.read(), {}).monday.row)), [first, second]);
  }
});

test("tab recovery keeps the recorded weight and unit for unchanged band and bodyweight rows", () => {
  const { draft, values, storage } = load();
  const bodyweight = { reps: 6, resistance: "bodyweight", load: 0, unit: "kg" };
  const band = { reps: 10, resistance: "band-3", load: 4.125, unit: "lb", setup: "Low anchor" };
  const saved = { monday: { row: [bodyweight, band, band] } };
  const edited = { monday: { row: [
    { ...bodyweight, reps: 7, savedIndex: 0 },
    { ...band, reps: 12, savedIndex: 1 },
    { reps: 10, resistance: "band-5", savedIndex: 2, setup: band.setup },
    { reps: 5, resistance: "band-3" }
  ] } };
  assert.equal(draft.save({ date: day, revision: 6, zone, selected: "monday", baseline: saved, workouts: edited }), true);
  const reopened = load(storage).draft;
  const snapshot = reopened.read();
  const exact = (value) => JSON.parse(JSON.stringify(value));
  assert.deepEqual(exact(reopened.materialize(snapshot, saved)), edited);
  assert.equal(reopened.matchesBaseline(snapshot, day, 6, zone, saved), true);
  assert.equal(reopened.matchesBaseline(snapshot, day, 6, zone, {
    monday: { row: [bodyweight, { ...band, unit: "kg" }, band] }
  }), false);

  // The earlier format kept the load but dropped its unit on unvisited rows.
  const [key] = values.keys();
  const older = exact(snapshot);
  for (const set of older.baseline.monday.row) delete set.unit;
  for (const set of older.workouts.monday.row) delete set.unit;
  delete older.workouts.monday.row[0].load;
  values.set(key, JSON.stringify(older));
  const recovered = reopened.read();
  assert.equal(reopened.matchesBaseline(recovered, day, 6, zone, saved), true);
  assert.equal(reopened.matchesBaseline(recovered, day, 7, zone, saved), false);
  assert.deepEqual(exact(reopened.materialize(recovered, saved)), edited);
});

test("a Quick Workout selection survives same-tab reload with no completed sets", () => {
  const { draft, values, storage } = load();
  const quickWorkout = { slot: "monday", exercises: [
    { exerciseId: "floor-push-up", name: "   Floor push-up  ", notes: "Private exercise note" },
    { exerciseId: "glute-bridge", name: "Glute bridge" }
  ], token: "Private token" };
  assert.equal(draft.save({ date: day, revision: 6, zone, selected: "monday", workouts: {}, quickWorkout }), true);
  assert.doesNotMatch([...values.values()][0], /Private|token|notes/);
  const reopened = load(storage).draft;
  const local = reopened.read();
  assert.deepEqual(JSON.parse(JSON.stringify(local.quickWorkout)), { slot: "monday", exercises: [
    { exerciseId: "floor-push-up", name: "Floor push-up" },
    { exerciseId: "glute-bridge", name: "Glute bridge" }
  ] });
  assert.equal(Object.keys(local.workouts).length, 0);
  assert.equal(reopened.matchesBaseline(local, day, 6, zone, {}), true);
  assert.equal(reopened.matchesBaseline(local, day, 7, zone, {}), false);
  assert.equal(reopened.matchesBaseline(local, day, 6, "UTC", {}), false);
  assert.equal(reopened.matchesBaseline(local, "2026-03-17", 6, zone, {}), false);
  assert.equal(reopened.matchesBaseline(local, day, 6, zone, baseline), false);
});

test("partial Quick Workout sets and an explicit empty removal both stay recoverable", () => {
  const { draft, storage } = load();
  const entry = { date: day, revision: 6, zone, selected: "monday", baseline };
  const exercises = [{ exerciseId: "floor-push-up", name: "Floor push-up" }];
  assert.equal(draft.save({ ...entry, workouts, quickWorkout: { slot: "monday", exercises } }), true);
  const reopened = load(storage).draft;
  const local = reopened.read();
  assert.equal(local.quickWorkout.exercises[0].exerciseId, "floor-push-up");
  assert.equal(reopened.matchesBaseline(local, day, 6, zone, baseline), true);
  assert.equal(reopened.materialize(local, baseline).monday["floor-push-up"][0].reps, 14);

  assert.equal(reopened.save({ ...entry, workouts: {}, quickWorkout: { slot: "monday", exercises: [] } }), true);
  const removal = load(storage).draft.read();
  assert.equal(removal.quickWorkout.slot, "monday");
  assert.equal(removal.quickWorkout.exercises.length, 0);
  assert.equal(Object.keys(draft.materialize(removal, baseline)).length, 0);
});

test("Quick Workout metadata must match the date and have distinct bounded exercises", () => {
  const { draft, values } = load();
  const entry = { date: day, revision: 6, zone, selected: "monday", baseline, workouts };
  const row = { exerciseId: "floor-push-up", name: "Floor push-up" };
  const exercises = [{ ...row, name: "😀".repeat(80) }, ...Array.from({ length: 15 }, (_, index) => ({
    exerciseId: `exercise-${index}`, name: `Exercise ${index}`
  }))];
  assert.equal(draft.save({ ...entry, quickWorkout: { slot: "monday", exercises } }), true);
  const [key] = values.keys();
  const original = JSON.parse(values.get(key));
  for (const quickWorkout of [
    null,
    { slot: "sunday", exercises: [row] },
    { slot: "monday", exercises: [row, row] },
    { slot: "monday", exercises: [...exercises, { exerciseId: "extra", name: "Extra" }] },
    { slot: "monday", exercises: [{ ...row, name: "😀".repeat(81) }] },
    { slot: "monday", exercises: [{ ...row, name: "   " }] },
    { slot: "monday", exercises: [{ ...row, exerciseId: "../private" }] },
    { slot: "monday", exercises: [null] }
  ]) {
    assert.equal(draft.save({ ...entry, quickWorkout }), false);
    values.set(key, JSON.stringify({ ...original, quickWorkout }));
    assert.equal(draft.read(), null);
  }
  assert.equal(draft.save({ ...entry, selected: "tuesday", quickWorkout: { slot: "monday", exercises } }), true);
  assert.equal(draft.read().selected, "tuesday");
  assert.equal(draft.read().quickWorkout.slot, "monday");
  values.set(key, JSON.stringify({ ...original, selected: "tuesday" }));
  assert.equal(draft.read().selected, "tuesday");
  assert.equal(draft.save({ ...entry, date: "2026-03-15", selected: "sunday",
    quickWorkout: { slot: "sunday", exercises: [row] } }), true);
});

test("exercise swaps survive reload without sets and keep the original recovery safeguards", () => {
  const { draft, values, storage } = load();
  const exerciseSwaps = {
    sunday: { row: "band-row" },
    wednesday: { bridge: "single-leg-bridge" },
    monday: { row: "band-row", deadlift: "hinge", curl: "band-curl" },
    friday: { lunge: "split-squat" },
    tuesday: { push: "incline-push" },
    thursday: { press: "floor-press" },
    saturday: { pull: "band-pull" }
  };
  assert.equal(draft.save({ date: day, revision: 6, zone, selected: "", baseline,
    exerciseSwaps, notes: "Private journal text" }), true);
  const raw = [...values.values()][0];
  assert.doesNotMatch(raw, /notes|Private|Original/);
  const reopened = load(storage).draft;
  const local = reopened.read();
  assert.deepEqual(Object.keys(local.exerciseSwaps), [
    "friday", "monday", "saturday", "sunday", "thursday", "tuesday", "wednesday"
  ]);
  assert.deepEqual(Object.entries(local.exerciseSwaps.monday), [
    ["curl", "band-curl"], ["deadlift", "hinge"], ["row", "band-row"]
  ]);
  assert.equal(local.exerciseSwaps.sunday.row, "band-row");
  assert.equal(Object.keys(local.workouts).length, 0);
  assert.equal(local.selected, "");
  assert.equal(reopened.matchesBaseline(local, day, 6, zone, baseline), true);
  assert.equal(reopened.matchesBaseline(local, "2026-03-17", 6, zone, baseline), false);
  assert.equal(reopened.matchesBaseline(local, day, 7, zone, baseline), false);
  assert.equal(reopened.matchesBaseline(local, day, 6, "UTC", baseline), false);
  const changedSets = { monday: { "floor-push-up": [{ reps: 11, resistance: "bodyweight" }] } };
  assert.equal(reopened.matchesBaseline(local, day, 6, zone, changedSets), false);
});

test("an explicit empty swap draft survives reload as a removal", () => {
  const { draft, storage } = load();
  const entry = { date: day, revision: 6, zone, selected: "monday", baseline, workouts };
  assert.equal(draft.save(entry), true);
  assert.equal(Object.hasOwn(load(storage).draft.read(), "exerciseSwaps"), false);
  assert.equal(draft.save({ ...entry, exerciseSwaps: {} }), true);
  const removal = load(storage).draft.read();
  assert.equal(Object.hasOwn(removal, "exerciseSwaps"), true);
  assert.deepEqual(Object.entries(removal.exerciseSwaps), []);
  assert.equal(removal.workouts.monday["floor-push-up"][0].reps, 14);
});

test("drafts reject malformed swaps, chains, and more than sixteen swaps in a slot", () => {
  const { draft, values } = load();
  const entry = { date: day, revision: 6, zone, selected: "tuesday", baseline, workouts };
  const limit = Object.fromEntries(Array.from({ length: 16 }, (_, index) => [`from-${index}`, `to-${index}`]));
  assert.equal(draft.save({ ...entry, exerciseSwaps: { sunday: limit } }), true);
  const [key] = values.keys();
  const original = JSON.parse(values.get(key));
  for (const [label, exerciseSwaps] of [
    ["null", null],
    ["array", []],
    ["unknown slot", { holiday: { row: "band-row" } }],
    ["empty slot", { monday: {} }],
    ["slot array", { monday: ["band-row"] }],
    ["null slot", { monday: null }],
    ["invalid source ID", { monday: { "../row": "band-row" } }],
    ["invalid target ID", { monday: { row: "Band row" } }],
    ["nonstring target ID", { monday: { row: 1 } }],
    ["self swap", { monday: { row: "row" } }],
    ["duplicate target", { monday: { row: "band-row", pull: "band-row" } }],
    ["chain", { monday: { row: "band-row", "band-row": "ring-row" } }],
    ["cycle", { monday: { row: "band-row", "band-row": "row" } }],
    ["too many swaps", { monday: { ...limit, "from-extra": "to-extra" } }]
  ]) {
    assert.equal(draft.save({ ...entry, exerciseSwaps }), false, label);
    values.set(key, JSON.stringify({ ...original, exerciseSwaps }));
    assert.equal(draft.read(), null, label);
  }
});

test("bad metadata and unavailable session storage leave logging usable", () => {
  const { draft, values } = load();
  const item = { date: "2026-02-31", revision: 6, zone, selected: "monday", baseline, workouts };
  assert.equal(draft.save(item), false);
  assert.equal(draft.save({ ...item, date: day }), true);
  const key = [...values.keys()][0];
  const expired = JSON.parse(values.get(key));
  expired.updatedAt -= 8 * 24 * 60 * 60 * 1000;
  values.set(key, JSON.stringify(expired));
  assert.equal(draft.read(), null);
  const broken = load({
    getItem() { throw new Error("Disabled"); },
    setItem() { throw new Error("Disabled"); },
    removeItem() { throw new Error("Disabled"); }
  }).draft;
  assert.equal(broken.read(), null);
  assert.equal(broken.save({ ...item, date: day }), false);
  assert.doesNotThrow(broken.clear);
});


test("the tab draft restores blank additions by slot without copying their labels or changing saved workouts", () => {
  const { draft, values, storage } = load();
  const addedExercises = { monday: ["calf-raise", "plank"], tuesday: ["row"] };
  assert.equal(draft.save({ date: day, revision: 6, zone, selected: "monday", baseline, workouts: baseline, addedExercises }), true);
  const reopened = load(storage).draft;
  const local = reopened.read();
  assert.deepEqual(JSON.parse(JSON.stringify(local.addedExercises)), addedExercises);
  assert.equal(reopened.matchesBaseline(local, day, 6, zone, baseline), true);
  assert.equal(reopened.materialize(local, baseline).monday["calf-raise"], undefined);
  const saved = [...values.values()][0];
  assert.doesNotMatch(saved, /No sets yet|Calf raise|Original/);

  const invalid = { ...local, addedExercises: { ...addedExercises, monday: ["plank", "plank"], sunday: ["Invalid ID"] } };
  storage.setItem([...values.keys()][0], JSON.stringify(invalid));
  const repaired = reopened.read();
  assert.deepEqual(JSON.parse(JSON.stringify(repaired.addedExercises)), { tuesday: ["row"] });
  assert.deepEqual(JSON.parse(JSON.stringify(repaired.workouts)), JSON.parse(JSON.stringify(local.workouts)));
});

test("blank scheduled rows do not crowd out measured additions, including a draft above the journal limit", () => {
  const { draft } = load();
  const blanks = Object.fromEntries(Array.from({ length: 16 }, (_, index) => [`blank-${index}`, [{ resistance: "bodyweight" }]]));
  const measured = Object.fromEntries(Array.from({ length: 17 }, (_, index) => [`logged-${index}`, [{ reps: index + 1, resistance: "bodyweight" }]]));
  const selected = { monday: { ...blanks, ...measured } };
  assert.equal(draft.save({ date: day, revision: 6, zone, selected: "monday", baseline, workouts: selected }), true);
  assert.equal(draft.changed(baseline, selected), true);
  assert.deepEqual(JSON.parse(JSON.stringify(draft.read().workouts)), { monday: measured });
});
