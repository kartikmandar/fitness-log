"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const context = vm.createContext({ window: {} });
for (const name of ["core.js", "workout-csv.js", "workout-csv-merge.js"]) {
  const file = path.join(__dirname, "..", "..", "app", name);
  vm.runInContext(fs.readFileSync(file, "utf8"), context, { filename: file });
}
const merge = context.window.FitnessWorkoutCsvMerge;
const entryDate = "2026-03-24";
const known = [
  { id: "floor-push-up", name: "Floor push-up", aliases: ["Press up", "Upper body"] },
  { id: "wall-push-up", name: "Wall push-up", aliases: ["Upper body", "Chést Press"] },
  { id: "chest-press", name: "Chest Press", aliases: [] }
];
const work = { reps: 12, resistance: "bodyweight" };

function item(fields = {}) {
  return { date: entryDate, slot: "tuesday", exerciseName: "Press-up", sets: [work], ...fields };
}

function preview(groups, records = {}, options, format = "hevy") {
  return merge.preview({ format, groups, issues: [], rowCount: groups.length }, records, known, options);
}

function json(value) {
  return JSON.parse(JSON.stringify(value));
}

test("vendor review and writes count equivalent saved keys without combining them", () => {
  const first = "old-push-up";
  const second = "second-old-push-up";
  const active = "floor-push-up";
  const redirects = new Map([[first, active], [second, active]]);
  const fitNotes = { format: "fitnotes-ios", rowCount: 1, issues: [], groups: [item({
    sourceCategory: "Chest", sourceExercise: '["Press-up","Chest"]'
  })] };
  const options = { redirects };
  const saved = (sets) => ({ [entryDate]: { workouts: { tuesday: sets } } });
  const initial = merge.preview(fitNotes, {}, known, options);
  const ready = initial.groups[0];
  assert.equal(ready.exerciseId, active);
  assert.equal(ready.status, "new");

  const exact = saved({ [first]: [work] });
  const recognised = merge.preview(fitNotes, exact, known, options).groups[0];
  assert.equal(recognised.status, "existing");
  assert.deepEqual(json(recognised.existingSets), [work]);
  assert.deepEqual(json(merge.mergeSelected(exact, [ready], options)), { updates: {}, applied: 0, existing: 1, conflicts: 0 });

  const different = saved({ [first]: [{ ...work, reps: 6 }] });
  assert.equal(merge.preview(fitNotes, different, known, options).groups[0].status, "conflict");
  assert.deepEqual(json(merge.mergeSelected(different, [ready], options)), { updates: {}, applied: 0, existing: 0, conflicts: 1 });

  const several = saved({ [first]: [work], [second]: [work] });
  const multiple = merge.preview(fitNotes, several, known, options).groups[0];
  assert.equal(multiple.status, "conflict");
  assert.match(multiple.reason, /separate records/);
  assert.equal(Object.hasOwn(multiple, "existingSets"), false);
  assert.deepEqual(json(merge.mergeSelected(several, [ready], options)), { updates: {}, applied: 0, existing: 0, conflicts: 1 });
  assert.deepEqual(several, saved({ [first]: [work], [second]: [work] }));

  const unverified = saved({ "different-retired-id": [work] });
  assert.equal(merge.preview(fitNotes, unverified, known, options).groups[0].status, "new");
  const native = { ...fitNotes, format: "fitness-log", groups: [item({ exerciseId: active })] };
  assert.equal(merge.preview(native, exact, known, options).groups[0].status, "new");
  const nativeSaved = merge.mergeSelected(exact, native.groups);
  assert.deepEqual(json(nativeSaved.updates), saved({ [first]: [work], [active]: [work] }));
  assert.equal(merge.preview({ ...native, groups: [item({ exerciseId: first })] }, exact, known, options).groups[0].status, "existing");
});

test("CSV review prefers exact library names, exposes ambiguity and applies explicit matches", () => {
  const options = { mappings: { "upper body": "wall-push-up" } };
  const rows = [item(), item({ exerciseName: "Chést Press" }), item({ exerciseName: "Upper body" }), item({ exerciseName: "My move" })];
  const review = preview(rows);
  assert.deepEqual(json(review.groups.map(({ exerciseId }) => exerciseId)), ["floor-push-up", "chest-press", null, null]);
  assert.deepEqual(json(review.counts), { new: 2, existing: 0, conflict: 0, unmapped: 2 });
  assert.deepEqual(json(review.groups[2].candidates.map(({ id }) => id)), ["floor-push-up", "wall-push-up"]);
  const remapped = preview(rows, {}, options);
  assert.equal(remapped.groups[2].exerciseId, "wall-push-up");
  assert.equal(remapped.groups[2].status, "new");
  assert.equal(remapped.groups[3].candidates.length, 0);
});

test("import distinguishes normalized duplicates from different saved set annotations", () => {
  const records = { [entryDate]: { workouts: { tuesday: { "floor-push-up": [work] } } } };
  const duplicate = preview([item({ sets: [{ resistance: "bodyweight", setType: "work", reps: 12 }] })], records);
  assert.equal(duplicate.groups[0].status, "existing");
  const changed = preview([item({ sets: [{ ...work, rpe: 9 }] })], records);
  assert.equal(changed.groups[0].status, "conflict");
  assert.deepEqual(changed.groups[0].existingSets, [work]);
});

test("native CSV review and save preserve zero RIR independently of RPE", () => {
  const { FitnessWorkoutCsv: csv } = context.window;
  const savedSet = { ...work, rir: 0, rpe: 9.5 };
  const records = { [entryDate]: { workouts: { tuesday: { "floor-push-up": [savedSet] } } } };
  const parsed = csv.parse(csv.serialize(records));
  const review = merge.preview(parsed, {}, known);
  assert.equal(review.groups[0].status, "new");
  const outcome = merge.mergeSelected({}, review.groups);
  assert.equal(outcome.applied, 1);
  assert.deepEqual(json(outcome.updates), records);
  assert.equal(merge.preview(parsed, outcome.updates, known).groups[0].status, "existing");
  const different = { ...parsed, groups: [{ ...parsed.groups[0], sets: [{ ...savedSet, rir: 1 }] }] };
  const conflicting = merge.preview(different, outcome.updates, known).groups[0];
  assert.equal(conflicting.status, "conflict");
  assert.equal(conflicting.existingSets[0].rir, 0);
  assert.equal(conflicting.existingSets[0].rpe, 9.5);
});

test("native notes take part in duplicate checks and competing notes are never overwritten", () => {
  const { FitnessWorkoutCsv: csv } = context.window;
  const savedSet = { ...work, note: "Slow descent\nNeutral wrists" };
  const records = { [entryDate]: { workouts: { tuesday: { "floor-push-up": [savedSet] } } } };
  const parsed = csv.parse(csv.serialize(records));
  const review = merge.preview(parsed, {}, known);
  assert.equal(review.groups[0].status, "new");
  assert.deepEqual(json(merge.mergeSelected({}, review.groups).updates), records);
  assert.equal(merge.preview(parsed, records, known).groups[0].status, "existing");
  assert.deepEqual(json(merge.mergeSelected(records, review.groups)), {
    updates: {}, applied: 0, existing: 1, conflicts: 0
  });

  const edited = { ...savedSet, note: "Paused at the bottom" };
  const newer = { [entryDate]: { workouts: { tuesday: { "floor-push-up": [edited] } } } };
  const conflict = merge.preview(parsed, newer, known).groups[0];
  assert.equal(conflict.status, "conflict");
  assert.equal(conflict.sets[0].note, savedSet.note);
  assert.equal(conflict.existingSets[0].note, edited.note);
  assert.deepEqual(json(merge.mergeSelected(newer, review.groups)), {
    updates: {}, applied: 0, existing: 0, conflicts: 1
  });
  assert.equal(newer[entryDate].workouts.tuesday["floor-push-up"][0].note, edited.note);

  const legacy = { [entryDate]: { workouts: { tuesday: { "floor-push-up": [work] } } } };
  const legacyFile = csv.parse(csv.serialize(legacy));
  assert.equal(merge.preview(legacyFile, newer, known).groups[0].status, "conflict");
  assert.equal(merge.preview(legacyFile, legacy, known).groups[0].status, "existing");
});

test("two distinct CSV sessions sharing a date need separate workout slots", () => {
  const rows = [item({ sourceSession: "Morning workout" }), item({ exerciseName: "Chest press", sourceSession: "Evening workout" })];
  const unassigned = preview(rows);
  assert.deepEqual(json(unassigned.counts), { new: 0, existing: 0, conflict: 2, unmapped: 0 });
  const slots = { [unassigned.groups[1].sessionKey]: "thursday" };
  const assigned = preview(rows, {}, { slots });
  assert.deepEqual(json(assigned.groups.map(({ date, slot }) => [date, slot])), [[entryDate, "tuesday"], [entryDate, "thursday"]]);
  assert.equal(assigned.counts.new, 2);
});

test("FitNotes categories identify same-named exercises without creating separate workouts", () => {
  const { FitnessWorkoutCsv: csv } = context.window;
  const parsed = csv.parse([
    "Date,Exercise,Category,Weight (kg),Weight (lbs),Reps,Distance,Distance Unit,Time,Notes,Kind",
    `${entryDate},Floor push-up,Chest,,,12,,,,,r`,
    `${entryDate},Floor push-up,Other,,,6,,,,,r`,
    `${entryDate},Chest Press,Upper,,,8,,,,,r`
  ].join("\n"));
  const competing = merge.preview(parsed, {}, known);
  assert.equal(new Set(competing.groups.map(({ sessionKey }) => sessionKey)).size, 1);
  assert.notEqual(competing.groups[0].mappingKey, competing.groups[1].mappingKey);
  assert.deepEqual(json(competing.counts), { new: 1, existing: 0, conflict: 0, unmapped: 2 });
  const breakTie = { mappings: { [competing.groups[0].mappingKey]: "floor-push-up",
    [competing.groups[1].mappingKey]: "wall-push-up" } };
  const remapped = merge.preview(parsed, {}, known, breakTie);
  assert.deepEqual(json(remapped.groups.map(({ exerciseId }) => exerciseId)), ["floor-push-up", "wall-push-up", "chest-press"]);
  assert.equal(remapped.counts.new, 3);
  const saved = merge.mergeSelected({}, remapped.groups).updates;
  assert.deepEqual(json(Object.values(saved[entryDate].workouts.tuesday).map(([{ reps }]) => reps)), [12, 6, 8]);
  assert.equal(merge.preview(parsed, saved, known, breakTie).counts.existing, 3);
  const slots = { [remapped.groups[0].sessionKey]: "thursday" };
  const moved = merge.preview(parsed, {}, known, { ...breakTie, slots });
  assert.ok(moved.groups.every(({ date, slot }) => date === entryDate && slot === "thursday"));
});

test("FitNotes requires individual matches for the same normalized name across category dates", () => {
  const { FitnessWorkoutCsv: csv } = context.window;
  const parsed = csv.parse([
    "Date,Exercise,Category,Weight,Weight Unit,Reps,Distance,Distance Unit,Time",
    `${entryDate},Floor push-up,Chest,,,12,,,`,
    "2026-03-25,Flóor Push Up,Warm-up,,,6,,,",
    "2026-03-26,Floor push-up,Chest,,,9,,,",
    "2026-03-26,Chest Press,Upper,,,8,,,"
  ].join("\n"));
  const initial = merge.preview(parsed, {}, known);
  assert.deepEqual(json(initial.groups.map(({ status }) => status)), ["unmapped", "unmapped", "unmapped", "new"]);
  for (const group of initial.groups.slice(0, 3)) {
    assert.match(group.reason, /several categories/);
    assert.deepEqual(json(group.candidates.map(({ id }) => id)), ["floor-push-up"]);
  }
  const mappings = { [initial.groups[0].mappingKey]: "floor-push-up" };
  const partial = merge.preview(parsed, {}, known, { mappings });
  assert.deepEqual(json(partial.groups.map(({ status }) => status)), ["new", "unmapped", "new", "new"]);
  mappings[initial.groups[1].mappingKey] = "wall-push-up";
  const ready = merge.preview(parsed, {}, known, { mappings });
  assert.deepEqual(json(ready.groups.map(({ exerciseId }) => exerciseId)),
    ["floor-push-up", "wall-push-up", "floor-push-up", "chest-press"]);
  assert.equal(ready.counts.new, 4);
});

test("fresh merge preserves unrelated log fields and prevents duplicate or concurrent overwrites", () => {
  const original = Object.freeze({ steps: 6100, weight: 75.5, notes: "Private note",
    rotationCompletion: { rotationId: "rotation-a", ordinal: 3, routineId: "routine-b" },
    workouts: { tuesday: { "wall-push-up": [{ reps: 7, resistance: "bodyweight" }] }, thursday: {} }
  });
  const records = { [entryDate]: original };
  const selected = [item({ exerciseId: "floor-push-up" }), item({ exerciseId: "archived-exercise" })];
  const first = merge.mergeSelected(records, selected);
  assert.equal(first.applied, 2);
  const merged = first.updates[entryDate];
  assert.deepEqual(json(merged), { ...original, workouts: { tuesday: { ...original.workouts.tuesday,
    "floor-push-up": [work], "archived-exercise": [work] }, thursday: {} } });
  assert.equal(records[entryDate], original);
  const after = { [entryDate]: merged };
  const retry = merge.mergeSelected(after, [...selected.slice(0, 1), item({ exerciseId: "archived-exercise", sets: [{ ...work, reps: 6 }] })]);
  assert.deepEqual(json(retry), { updates: {}, applied: 0, existing: 1, conflicts: 1 });
  assert.equal(preview([item({ exerciseId: "archived-exercise" })], after, {}, "fitness-log").groups[0].status, "existing");
  assert.throws(() => merge.mergeSelected({}, [item({ exerciseId: "floor-push-up", date: "2026-02-30" })]), /Invalid workout group/);
  assert.throws(() => merge.mergeSelected({}, [item({ exerciseId: "__proto__" })]), /Invalid workout group/);
});

test("review reports over-capacity sets and rechecks slot capacity on a fresh save", () => {
  const slot = Object.fromEntries(Array.from({ length: 15 }, (_, id) => [`movement-${id}`, [work]]));
  const records = { [entryDate]: { workouts: { tuesday: slot } } };
  const overlyLong = item({ exerciseId: "extra-movement", sets: Array(9).fill(work) });
  const selected = [item({ exerciseId: "floor-push-up" }), item({ exerciseId: "wall-push-up" })];
  const result = preview([overlyLong, ...selected], records);
  assert.deepEqual(json(result.counts), { new: 1, existing: 0, conflict: 2, unmapped: 0 });
  assert.match(result.groups[0].reason, /eight sets/);
  assert.match(result.groups[2].reason, /16 exercises/);
  const latest = merge.mergeSelected(records, selected);
  assert.equal(latest.applied, 1);
  assert.equal(latest.conflicts, 1);
  assert.equal(Object.keys(latest.updates[entryDate].workouts.tuesday).length, 16);
});
