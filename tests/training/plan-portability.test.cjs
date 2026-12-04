"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = path.join(__dirname, "..", "..", "app", "library.js");
const context = vm.createContext({ window: { WorkoutPlan: { demoExercises: [] } } });
vm.runInContext(fs.readFileSync(path.join(path.dirname(script), "core.js"), "utf8"), context);
vm.runInContext(fs.readFileSync(path.join(path.dirname(script), "rotation.js"), "utf8"), context);
vm.runInContext(fs.readFileSync(path.join(path.dirname(script), "progress-muscles.js"), "utf8"), context);
vm.runInContext(fs.readFileSync(script, "utf8"), context, { filename: script });
const {
  makePlanExport, parsePlanImport, loadOfflinePlan, offlineExerciseList, clearOfflinePlan, quickExerciseSearch, exerciseSwapSearch,
  planned, scheduleChange, moveRoutineExercise, setHistory, getExercise, routineDose
} = context.window.FitnessLibrary;

function example() {
  return {
    revision: 23,
    routines: [{
      id: "routine-a",
      name: "Full Body",
      exercises: [
        { exerciseId: "catalog-exercise-on-another-version", sets: 2, reps: 10, pairedWithNext: true,
          progression: { minReps: 8, maxReps: 12, loadStep: 0.29, loadUnit: "kg" } },
        { exerciseId: "custom-press", sets: 3, reps: 8 }
      ]
    }],
    schedule: { monday: "routine-a", saturday: "routine-a" },
    dateOverrides: { "2026-03-16": null, "2026-03-17": "routine-a" },
    programs: [{ id: "program-a", name: "Two training weeks", weeks: [{ tuesday: "routine-a" }, { monday: "routine-a" }] }],
    activeProgram: { programId: "program-a", startDate: "2026-04-06" },
    rotation: null,
    customExercises: [{
      id: "custom-press", name: "Split-stance press", equipmentGroup: "minimal_equipment",
      difficulty: "intermediate", cue: "Record the load used per hand."
    }]
  };
}

function routineFileReader() {
  const classes = new Set();
  const feedback = { hidden: true, textContent: "", classList: {
    toggle(name, active) { if (active) classes.add(name); else classes.delete(name); }
  } };
  let reviewVisible = true;
  let renders = 0;
  const draft = example();
  const previous = parsePlanImport(makePlanExport(draft));
  const importContext = vm.createContext({ draft, importedPlan: previous, importSequence: 0, importFeedback: undefined,
    transferBytes: 16 * 1024 * 1024, parsePlanImport,
    render() { renders += 1; reviewVisible = true; },
    document: { getElementById(id) {
      if (id === "library-import-plan-status") return feedback;
      if (id === "library-import-plan-review" && reviewVisible) return { remove() { reviewVisible = false; } };
      if (id === "library-import-plan-preview") return { focus() {} };
      return null;
    } }
  });
  const source = fs.readFileSync(script, "utf8");
  const start = source.indexOf("function updatePlanImportFeedback(");
  const end = source.indexOf("function draftPreview()", start);
  vm.runInContext(source.slice(start, end), importContext, { filename: script });
  return { importContext, previous, draft, feedback, classes, renders: () => renders,
    reviewVisible: () => reviewVisible,
    choose(text) {
      const currentTarget = { value: "selected-file", files: text === undefined ? [] : [{ size: 1024, text: () => text }] };
      return importContext.previewPlanFile({ currentTarget });
    }
  };
}

test("a failed replacement removes the old import review and keeps the open routine draft", async () => {
  const reader = routineFileReader();
  await reader.choose();
  assert.equal(reader.importContext.importedPlan, reader.previous);
  assert.equal(reader.reviewVisible(), true);

  const reading = reader.choose(Promise.resolve("{invalid-json"));
  assert.equal(reader.importContext.importedPlan, undefined);
  assert.equal(reader.reviewVisible(), false);
  assert.match(reader.feedback.textContent, /Reading routine plan/);
  await reading;
  assert.equal(reader.importContext.importedPlan, undefined);
  assert.equal(reader.importContext.draft, reader.draft);
  assert.match(reader.feedback.textContent, /Choose a valid Fitness Log routine plan JSON file/);
  assert.equal(reader.classes.has("library-error"), true);
  assert.equal(reader.renders(), 0);
});

test("only the latest chosen routine plan can publish a preview after out-of-order reads", async () => {
  const reader = routineFileReader();
  let finishOldRead;
  const old = reader.choose(new Promise((resolve) => { finishOldRead = resolve; }));
  const updated = example();
  updated.routines[0].name = "Newest import fixture";
  await reader.choose(Promise.resolve(makePlanExport(updated)));
  finishOldRead(makePlanExport(example()));
  await old;
  assert.equal(reader.importContext.importedPlan.routines[0].name, "Newest import fixture");
  assert.equal(reader.importContext.draft, reader.draft);
  assert.equal(reader.importContext.importFeedback, undefined);
  assert.equal(reader.renders(), 1);
});

test("the full offline catalog uses the regular search and retains only searchable exercise metadata", () => {
  const plan = example();
  const listing = {
    exercises: [{
      id: "pulley-row", name: "Pulley row", aliases: ["Rémada baja", { media: "NESTED_MEDIA" }],
      equipment_group: "full_gym", equipment: ["low_pulley"], difficulty: "intermediate",
      muscles: { primary: ["latissimus_dorsi"], secondary: ["biceps"] }, movement_pattern: "horizontal_pull",
      tracking_type: "weight_reps", load_mode: "external", instructions: "PRIVATE_INSTRUCTIONS",
      media: "EXTERNAL_MEDIA", source: { url: "SOURCE_URL" }, difficulty_evidence: { note: "DIFFICULTY_EVIDENCE" }
    }],
    redirects: { "old-row": "pulley-row", "gone-row": "gone", "bad id": "pulley-row" }
  };
  assert.equal(offlineExerciseList(plan, {}, listing).length, 0);
  const stored = JSON.stringify(offlineExerciseList(plan, {}, listing, true));
  for (const excluded of ["NESTED_MEDIA", "PRIVATE_INSTRUCTIONS", "EXTERNAL_MEDIA", "SOURCE_URL", "DIFFICULTY_EVIDENCE",
    "Split-stance press", "custom-press"]) {
    assert(!stored.includes(excluded));
  }
  const projection = JSON.parse(stored);
  assert.deepEqual(projection.redirects, { "old-row": "pulley-row" });
  const originalSeeds = context.window.WorkoutPlan.demoExercises;
  context.window.WorkoutPlan.demoExercises = [{ id: "seed-bridge", name: "Seed bridge", aliases: ["Supported lift"] }];
  try {
    loadOfflinePlan(makePlanExport(plan), projection);
    for (const query of ["remada baja", "low pulley", "latissimus dorsi", "horizontal pull"]) {
      assert.equal(quickExerciseSearch(query)[0].id, "pulley-row", query);
    }
    assert.equal(quickExerciseSearch("pulley row", new Set(["pulley-row"])).length, 0);
    assert.equal(quickExerciseSearch("supported lift")[0].id, "seed-bridge");
    assert.equal(quickExerciseSearch("split stance press")[0].id, "custom-press");
    assert.equal(getExercise("old-row").id, "pulley-row");
    assert.equal(getExercise("gone-row").archived, true);
    const row = getExercise("pulley-row");
    assert.equal(row.equipmentGroup, "full_gym");
    assert.equal(row.difficulty, "intermediate");
    assert.equal(row.trackingType, "weight_reps");
    assert.equal(row.loaded, true);
    assert.deepEqual([...row.primaryMuscles], ["latissimus_dorsi"]);
  } finally {
    context.window.WorkoutPlan.demoExercises = originalSeeds;
    clearOfflinePlan();
  }
});

test("legacy offline exercise arrays still load and can be searched", () => {
  const plan = example();
  const listing = {
    exercises: [{ id: "pulley-row", name: "Pulley Row", equipment_group: "full_gym", difficulty: "beginner",
      tracking_type: "weight_reps", load_mode: "external" }],
    redirects: { "old-row": "pulley-row" }
  };
  const workouts = { "2026-03-16": { monday: { "old-row": [{ reps: 6, resistance: "external-load", load: 12, unit: "kg" }] } } };
  const existing = JSON.parse(JSON.stringify(offlineExerciseList(plan, workouts, listing)));
  assert.deepEqual(existing, [{ id: "old-row", name: "Pulley Row", equipmentGroup: "full_gym",
    difficulty: "beginner", trackingType: "weight_reps", loaded: true, loadMode: "external" }]);
  loadOfflinePlan(makePlanExport(plan), existing);
  assert.equal(quickExerciseSearch("pulley row")[0].id, "old-row");
  assert.equal(getExercise("old-row").loaded, true);
  assert.equal(getExercise("pulley-row").archived, true);
  clearOfflinePlan();
  assert.equal(getExercise("old-row").archived, true);
  assert.equal(quickExerciseSearch("pulley row").length, 0);
});

test("catalog demo lookup survives offline compaction without changing load tracking or legacy IDs", () => {
  const plan = example();
  const weighted = {
    id: "oedb-75", name: "Dumbbell Bench Press", equipment_group: "minimal_equipment",
    difficulty: "intermediate", tracking_type: "weight_reps", load_mode: "external"
  };
  const listing = { exercises: [weighted], redirects: { "old-press": weighted.id } };
  const seed = context.window.WorkoutPlan;
  seed.hasCatalogDemo = (id) => id === weighted.id;
  try {
    const projection = offlineExerciseList(plan, {}, listing, true);
    assert(!JSON.stringify(projection).includes("catalogDemo"));
    loadOfflinePlan(makePlanExport(plan), projection);
    const exercise = getExercise("old-press");
    assert.equal(exercise.id, weighted.id);
    assert.equal(exercise.catalogDemo, weighted.id);
    assert.equal(exercise.demo, undefined);
    assert.equal(exercise.trackingType, "weight_reps");
    assert.equal(exercise.loaded, true);
    assert.equal(quickExerciseSearch(weighted.name).filter(({ id }) => id === weighted.id).length, 1);
    assert.equal(getExercise("custom-press").catalogDemo, undefined);
  } finally {
    delete seed.hasCatalogDemo;
    clearOfflinePlan();
  }
});

test("replacement suggestions prefer available gear and retain the planned measurement type", () => {
  const plan = example();
  const exercises = [
    { id: "original-row", name: "Original row", equipmentGroup: "full_gym", trackingType: "weight_reps", movementPattern: "horizontal_pull" },
    { id: "cable-row", name: "Cable row", equipmentGroup: "full_gym", equipment: ["low_pulley"],
      trackingType: "weight_reps", movementPattern: "horizontal_pull" },
    { id: "dumbbell-row", name: "Dumbbell row", equipmentGroup: "minimal_equipment", aliases: ["One-arm row"], equipment: ["dumbbell"],
      trackingType: "weight_reps", movementPattern: "horizontal_pull" },
    { id: "iso-row", name: "Row hold", equipmentGroup: "bodyweight", trackingType: "time", movementPattern: "horizontal_pull" }
  ];
  context.window.FitnessEquipmentProfiles = { supports: (exercise, selected) => exercise.equipment?.every((tag) => selected.includes(tag)) };
  try {
    loadOfflinePlan(makePlanExport(plan), exercises);
    const source = getExercise("original-row");
    const excluded = new Set([source.id, "custom-press"]);
    assert.deepEqual([...exerciseSwapSearch(source, "", excluded, ["dumbbell"])].map(({ id }) => id), ["dumbbell-row", "cable-row"]);
    assert.deepEqual([...exerciseSwapSearch(source, "one arm row", excluded, ["dumbbell"])].map(({ id }) => id), ["dumbbell-row"]);
    assert.equal(exerciseSwapSearch(source, "row hold", excluded, ["dumbbell"]).length, 0);
  } finally {
    delete context.window.FitnessEquipmentProfiles;
    clearOfflinePlan();
  }
});

test("the shipped offline catalog fits with a populated 56-day vault and pending workout changes", () => {
  const log = context.window.FitnessLog;
  const listing = require("../../app/data/catalog.json");
  const plan = example();
  const workouts = {};
  const firstDate = "2026-03-16";
  const activeIds = listing.exercises.slice(0, 12).map(({ id }) => id);
  for (let offset = 0; offset < 56; offset++) {
    const date = log.shift(firstDate, offset);
    const weekday = context.window.FitnessLibrary.weekdays[offset % 7];
    workouts[date] = { [weekday]: Object.fromEntries(activeIds.map((id) => [id, Array.from({ length: 6 }, () => ({
      reps: 8, resistance: "external-load", load: 20, unit: "kg", setup: "Repeatable fixture setup for equipment and range",
      rpe: 7.5, rir: 2
    }))])) };
  }
  const exercises = offlineExerciseList(plan, workouts, listing, true);
  assert.equal(exercises.entries.length, listing.exercises.length);
  assert.equal(Object.keys(exercises.redirects).length, Object.keys(listing.redirects).length);
  const updated = structuredClone(workouts[firstDate]);
  updated.monday[activeIds[0]][0].reps = 9;
  const pending = { [firstDate]: { baseline: workouts[firstDate], workouts: updated } };
  const prepared = {
    version: 1, installation: "test-installation", timezone: "UTC", units: "metric", firstDate, workouts, pending,
    plan: makePlanExport(plan), exercises
  };
  const bytes = Buffer.byteLength(JSON.stringify(prepared));
  assert(bytes <= 2 * 1024 * 1024, `Prepared vault requires ${bytes} bytes`);
});

test("a saved plan travels across installations with stable exercise IDs", () => {
  const { revision, ...plan } = example();
  const data = JSON.parse(makePlanExport({ revision, ...plan }));
  assert.equal(data.format, "fitness-log-routine-plan");
  assert.equal(data.version, 7);
  assert(!("revision" in data));
  assert.deepEqual(JSON.parse(JSON.stringify(parsePlanImport(JSON.stringify(data)))), plan);
});

test("export only includes the plan fields at every level", () => {
  const sample = example();
  sample.credentials = "sensitive";
  sample.health = { sleepMinutes: 420 };
  sample.routines[0].exercises[0].logs = [{"reps": 12}];
  sample.routines[0].exercises[0].progression.privateMarker = "private";
  sample.customExercises[0].accessToken = "private";
  sample.programs[0].outbox = "private";
  sample.programs[0].weeks[0].workouts = "private";
  sample.activeProgram.sessionToken = "private";
  const text = makePlanExport(sample);
  for (const name of ["credentials", "health", "logs", "accessToken", "revision", "outbox", "workouts", "sessionToken", "privateMarker"]) {
    assert(!text.includes(name));
  }
});

test("import rejects unrelated data, invalid fields, duplicates, and broken references", () => {
  const text = makePlanExport(example());
  assert.throws(() => parsePlanImport(JSON.stringify({version: 1, records: {}})), /not a supported/);
  const variants = [
    [(value) => { value.version = 12; }, /not a supported/],
    [(value) => { value.routines[0].exercises[0].sets = 9; }, /valid ID/],
    [(value) => { value.routines[0].exercises.push(value.routines[0].exercises[0]); }, /unique IDs/],
    [(value) => { value.schedule.tuesday = "missing"; }, /reference/],
    [(value) => { value.dateOverrides["2026-02-29"] = null; }, /valid dates/],
    [(value) => { value.dateOverrides["2028-02-29"] = "missing"; }, /reference/],
    [(value) => { value.dateOverrides["1900-12-31"] = null; }, /valid dates/],
    [(value) => { value.dateOverrides = []; }, /730 date changes/],
    [(value) => { value.routines[0].exercises[0].pairedWithNext = 1; }, /Superset links/],
    [(value) => { value.routines[0].exercises[1].pairedWithNext = true; }, /last exercise/],
    [(value) => { value.routines[0].exercises[0].progression.maxReps = 7; }, /minimum and maximum/],
    [(value) => { value.routines[0].exercises[0].progression.loadStep = 0.001; }, /load step/],
    [(value) => { delete value.routines[0].exercises[0].progression.loadUnit; }, /load step/],
    [(value) => { value.routines[0].exercises[0].progression = null; }, /minimum and maximum/],
    [(value) => { value.programs[0].weeks = []; }, /1–16/],
    [(value) => { value.programs[0].weeks[0].monday = "absent"; }, /Program weekdays/],
    [(value) => { value.activeProgram.startDate = "2026-04-07"; }, /Monday/],
    [(value) => { value.activeProgram.startDate = "9999-12-27"; }, /end within/],
    [(value) => { value.activeProgram.programId = "missing"; }, /reference/],
    [(value) => { value.customExercises[0].equipmentGroup = "__proto__"; }, /equipment group/],
    [(value) => { value.customExercises[0].cue = "X".repeat(401); }, /400 characters/],
    [(value) => { value.routines[0].notes = "extra"; }, /include its ID/]
  ];
  for (const [alter, expected] of variants) {
    const value = JSON.parse(text);
    alter(value);
    assert.throws(() => parsePlanImport(JSON.stringify(value)), expected);
  }
});

test("version-seven exports preserve interval timing in a portable plan and its offline copy", () => {
  const plan = example();
  const intervals = { workSeconds: 42, restSeconds: 0 };
  plan.routines[0].intervals = { ...intervals, privateTimingMarker: "extra" };
  const serialized = makePlanExport(plan);
  assert.deepEqual(JSON.parse(serialized).routines[0].intervals, intervals);
  assert.deepEqual({ ...parsePlanImport(serialized).routines[0].intervals }, intervals);
  try {
    loadOfflinePlan(serialized, []);
    assert.deepEqual({ ...planned("2026-03-17").routine.intervals }, intervals);
  } finally {
    clearOfflinePlan();
  }
});

test("routine interval imports require an exact pair of whole seconds in range", () => {
  const data = JSON.parse(makePlanExport(example()));
  const routine = data.routines[0];
  for (const invalid of [null, [], { workSeconds: 1 }, { workSeconds: 0, restSeconds: 1 },
    { workSeconds: 601, restSeconds: 0 }, { workSeconds: 10, restSeconds: -1 }, { workSeconds: 60, restSeconds: 601 },
    { workSeconds: "60", restSeconds: 0 }, { workSeconds: 60, restSeconds: 0.3 },
    { workSeconds: 60, restSeconds: 0, extra: true }]) {
    routine.intervals = invalid;
    assert.throws(() => parsePlanImport(JSON.stringify(data)), /Interval timing/);
  }
  routine.intervals = { workSeconds: 600, restSeconds: 600 };
  assert.deepEqual({ ...parsePlanImport(JSON.stringify(data)).routines[0].intervals }, routine.intervals);
  data.version = 6;
  assert.throws(() => parsePlanImport(JSON.stringify(data)), /include its ID/);
  delete routine.intervals;
  assert.equal(parsePlanImport(JSON.stringify(data)).routines[0].intervals, undefined);
});

test("version-eight plans preserve optional per-exercise durations, reps and intervals online and offline", () => {
  const plan = example();
  const [routine] = plan.routines;
  routine.intervals = { workSeconds: 30, restSeconds: 15 };
  routine.exercises[0].durationSeconds = 1;
  routine.exercises[1].durationSeconds = 600;
  const exported = makePlanExport(plan);
  assert.equal(JSON.parse(exported).version, 8);
  const parsed = parsePlanImport(exported);
  assert.deepEqual(JSON.parse(JSON.stringify(parsed.routines)), plan.routines);
  assert.equal(makePlanExport(parsed), exported);
  try {
    loadOfflinePlan(exported, []);
    const saved = planned("2026-03-23").routine;
    assert.deepEqual(JSON.parse(JSON.stringify(saved)), routine);
  } finally {
    clearOfflinePlan();
  }
  delete routine.exercises[0].durationSeconds;
  delete routine.exercises[1].durationSeconds;
  const legacy = makePlanExport(plan);
  assert.equal(JSON.parse(legacy).version, 7);
  assert(!Object.hasOwn(parsePlanImport(legacy).routines[0].exercises[0], "durationSeconds"));
});

test("plan import rejects durations outside 1–600 whole seconds and enforces the format version", () => {
  const plan = example();
  for (const invalid of [0, -1, 601, 3.5, "30", null, [], true]) {
    plan.routines[0].exercises[0].durationSeconds = invalid;
    assert.throws(() => parsePlanImport(makePlanExport(plan)), /whole number from 1 to 600 seconds/);
  }
  plan.routines[0].exercises[0].durationSeconds = 60;
  const incompatible = { ...JSON.parse(makePlanExport(plan)), version: 7 };
  assert.throws(() => parsePlanImport(JSON.stringify(incompatible)), /Each exercise requires/);
});

test("version nine distinguishes explicit zero rest from default timing online and offline", () => {
  const plan = example();
  const [routine] = plan.routines;
  routine.exercises[0].restSeconds = 0;
  routine.exercises[1].restSeconds = 600;
  routine.exercises[1].durationSeconds = 12;
  const exported = makePlanExport(plan);
  assert.equal(JSON.parse(exported).version, 9);
  assert.equal(makePlanExport(parsePlanImport(exported)), exported);
  try {
    loadOfflinePlan(exported, []);
    assert.deepEqual(JSON.parse(JSON.stringify(planned("2026-03-23").routine)), routine);
  } finally {
    clearOfflinePlan();
  }
  for (const invalid of [-1, 601, 3.5, "30", null, [], true]) {
    routine.exercises[0].restSeconds = invalid;
    assert.throws(() => parsePlanImport(makePlanExport(plan)), /whole number from 0 to 600 seconds/);
  }
  assert.throws(() => parsePlanImport(JSON.stringify({ ...JSON.parse(exported), version: 8 })), /Each exercise requires/);
  delete routine.exercises[0].restSeconds;
  delete routine.exercises[1].restSeconds;
  assert.equal(JSON.parse(makePlanExport(plan)).version, 8);
  assert.equal(parsePlanImport(makePlanExport(plan)).routines[0].exercises[0].restSeconds, undefined);
});

test("version ten preserves planned resistance through export and offline recovery", () => {
  const plan = example();
  const [routine] = plan.routines;
  routine.exercises[0].targetResistance = { resistance: "external-load", load: 0, unit: "lb" };
  routine.exercises[1].targetResistance = { resistance: "band-3" };
  const exported = makePlanExport(plan);
  assert.equal(JSON.parse(exported).version, 10);
  assert.equal(makePlanExport(parsePlanImport(exported)), exported);
  try {
    loadOfflinePlan(exported, []);
    assert.deepEqual(JSON.parse(JSON.stringify(planned("2026-03-23").routine)), routine);
  } finally {
    clearOfflinePlan();
  }
  for (const invalid of [null, { resistance: "band-8" }, { resistance: "band-3", load: 4, unit: "kg" },
    { resistance: "external-load", load: 4 }, { resistance: "external-load", load: 4, unit: "stones" },
    { resistance: "external-load", load: 4.001, unit: "kg" }, { resistance: "external-load", load: -1, unit: "kg" }]) {
    const raw = JSON.parse(exported);
    raw.routines[0].exercises[0].targetResistance = invalid;
    assert.throws(() => parsePlanImport(JSON.stringify(raw)), /planned resistance|planned weight/);
  }
  assert.throws(() => parsePlanImport(JSON.stringify({ ...JSON.parse(exported), version: 9 })), /Each exercise requires/);
  delete routine.exercises[0].targetResistance;
  delete routine.exercises[1].targetResistance;
  assert.equal(JSON.parse(makePlanExport(plan)).version, 7);
});

test("version eleven round-trips sparse per-set targets in canonical order online and offline", () => {
  const plan = example();
  const [routine] = plan.routines;
  const [strength, hold] = routine.exercises;
  strength.sets = 8;
  strength.targetResistance = { resistance: "band-2" };
  const strengthTargets = [
    { setNumber: 1, reps: 1, targetResistance: { resistance: "external-load", load: 0, unit: "lb" } },
    { setNumber: 5, targetResistance: { resistance: "bodyweight" } },
    { setNumber: 8, reps: 99 }
  ];
  strength.setTargets = [
    strengthTargets[2],
    strengthTargets[0],
    { ...strengthTargets[1], privateNote: "owner-private-row" }
  ];
  hold.durationSeconds = 30;
  const holdTargets = [
    { setNumber: 1, durationSeconds: 1 },
    { setNumber: 2, targetResistance: { resistance: "band-5" } },
    { setNumber: 3, reps: 4, durationSeconds: 600, targetResistance: { resistance: "external-load", load: 2500, unit: "kg" } }
  ];
  hold.setTargets = [
    holdTargets[0], holdTargets[1],
    { ...holdTargets[2], targetResistance: { ...holdTargets[2].targetResistance, privateMarker: "owner-private-load" } }
  ];
  routine.exercises.push({ exerciseId: "pull-up", sets: 1, reps: 5 });

  const exported = makePlanExport(plan);
  const stored = JSON.parse(exported);
  assert.equal(exported.trimEnd().includes("\n"), false);
  const [storedStrength, storedHold, storedPull] = stored.routines[0].exercises;
  assert.equal(stored.version, 11);
  assert.deepEqual(strength.setTargets.map(({ setNumber }) => setNumber), [8, 1, 5]);
  assert.deepEqual(storedStrength.setTargets, strengthTargets);
  assert.deepEqual(storedStrength.targetResistance, strength.targetResistance);
  assert.equal(storedStrength.reps, strength.reps);
  assert.deepEqual(storedHold.setTargets, holdTargets);
  assert.equal(storedHold.durationSeconds, 30);
  assert.equal(Object.hasOwn(storedPull, "setTargets"), false);
  assert.doesNotMatch(exported, /owner-private/);

  // Valid transfers from other producers may list the rows in a different order.
  const unordered = structuredClone(stored);
  unordered.routines[0].exercises[0].setTargets.reverse();
  unordered.routines[0].exercises[1].setTargets.reverse();
  const unorderedText = JSON.stringify(unordered);
  const imported = parsePlanImport(unorderedText);
  assert.equal(makePlanExport(imported), exported);
  assert.deepEqual(JSON.parse(JSON.stringify(imported.routines)), stored.routines);
  try {
    loadOfflinePlan(unorderedText, []);
    assert.deepEqual(JSON.parse(JSON.stringify(planned("2026-03-23").routine)), stored.routines[0]);
  } finally {
    clearOfflinePlan();
  }

  delete strength.setTargets;
  delete hold.setTargets;
  const legacy = makePlanExport(plan);
  assert.equal(JSON.parse(legacy).version, 10);
  assert.match(legacy, /\n  "version": 10/);
  assert.equal(makePlanExport(parsePlanImport(legacy)), legacy);
});

test("per-set imports reject unsupported versions and invalid, duplicate, or empty overrides", () => {
  const source = JSON.parse(makePlanExport(example()));
  source.version = 11;
  const item = source.routines[0].exercises[0];
  const valid = [{ setNumber: 1, reps: 3 }, { setNumber: 2, targetResistance: { resistance: "band-1" } }];
  item.setTargets = valid;
  assert.deepEqual(JSON.parse(JSON.stringify(parsePlanImport(JSON.stringify(source)).routines[0].exercises[0].setTargets)), valid);
  assert.throws(() => parsePlanImport(JSON.stringify({ ...source, version: 10 })), /Each exercise requires/);

  const invalidCases = {
    "null set targets": null,
    "non-array set targets": { setNumber: 1, reps: 5 },
    "empty set targets": [],
    "null row": [null],
    "array instead of a row object": [[1, 5]],
    "missing set number": [{ reps: 5 }],
    "row without any override": [{ setNumber: 1 }],
    "extra row field": [{ setNumber: 1, reps: 5, setup: "unsupported" }],
    "zero set number": [{ setNumber: 0, reps: 5 }],
    "past the exercise set count": [{ setNumber: 3, reps: 5 }],
    "non-integer set number": [{ setNumber: 1.5, reps: 5 }],
    "string set number": [{ setNumber: "1", reps: 5 }],
    "duplicate set number": [{ setNumber: 2, reps: 5 }, { setNumber: 2, durationSeconds: 30 }],
    "zero reps": [{ setNumber: 1, reps: 0 }],
    "too many reps": [{ setNumber: 1, reps: 100 }],
    "fractional reps": [{ setNumber: 1, reps: 3.5 }],
    "string reps": [{ setNumber: 1, reps: "5" }],
    "null reps alongside a valid override": [{ setNumber: 1, reps: null, durationSeconds: 30 }],
    "zero duration": [{ setNumber: 1, durationSeconds: 0 }],
    "too much duration": [{ setNumber: 1, durationSeconds: 601 }],
    "fractional duration": [{ setNumber: 1, durationSeconds: 2.5 }],
    "string duration": [{ setNumber: 1, durationSeconds: "30" }],
    "null duration alongside a valid override": [{ setNumber: 1, durationSeconds: null, reps: 3 }],
    "null resistance alongside a valid override": [{ setNumber: 1, targetResistance: null, reps: 3 }],
    "unknown band": [{ setNumber: 1, targetResistance: { resistance: "band-6" } }],
    "band with an unrelated load": [{ setNumber: 1, targetResistance: { resistance: "band-2", load: 4, unit: "kg" } }],
    "external load without a unit": [{ setNumber: 1, targetResistance: { resistance: "external-load", load: 4 } }],
    "external load above the limit": [{ setNumber: 1, targetResistance: { resistance: "external-load", load: 2500.01, unit: "lb" } }],
    "external load with too many decimals": [{ setNumber: 1, targetResistance: { resistance: "external-load", load: 4.001, unit: "kg" } }]
  };
  for (const [description, targets] of Object.entries(invalidCases)) {
    item.setTargets = targets;
    assert.throws(() => parsePlanImport(JSON.stringify(source)), undefined, description);
  }
});

test("a planned timed dose uses the logged-duration formatter and keeps legacy rep and set doses", () => {
  assert.equal(routineDose({ trackingType: "time" }, 2, 60, undefined, 75), "2 × 1 min 15 s");
  assert.equal(routineDose({ trackingType: "time_weight" }, 3, 10, undefined, 45), "3 × 45 s");
  assert.equal(routineDose({ trackingType: "distance_time" }, 1, 10, undefined, 90), "1 × 1 min 30 s");
  assert.equal(routineDose({ trackingType: "time" }, 1, 60), "1 set");
  assert.equal(routineDose({ trackingType: "bodyweight_reps", perSide: true }, 2, 10, undefined, 60), "2 × 10 per side");
  assert.equal(routineDose({ trackingType: "weight_reps" }, 2, 10, { minReps: 8, maxReps: 12 }), "2 × 8–12");
});

test("version-six plans preserve supported custom muscles and accept legacy plans without metadata", () => {
  const plan = example();
  const primaryMuscles = ["chest", "triceps"];
  plan.customExercises[0].primaryMuscles = primaryMuscles;
  const data = JSON.parse(makePlanExport(plan));
  data.version = 6;
  assert.deepEqual(data.customExercises[0].primaryMuscles, primaryMuscles);
  const restored = parsePlanImport(JSON.stringify(data));
  assert.deepEqual([...getExercise("custom-press", restored).primaryMuscles], primaryMuscles);
  assert.equal(restored.routines[0].exercises[1].exerciseId, "custom-press");
  loadOfflinePlan(JSON.stringify(data), []);
  const date = "2026-03-16";
  const records = {
    [date]: { workouts: { monday: { "custom-press": [{ reps: 8, resistance: "bodyweight" }] } } }
  };
  const { current } = context.window.FitnessProgressMuscles.summarize(records, date, getExercise);
  assert.equal(current.classifiedSets, 1);
  assert.deepEqual([...current.byMuscle.map(({ muscle }) => muscle)], primaryMuscles);

  data.customExercises[0].primaryMuscles = [];
  const empty = parsePlanImport(JSON.stringify(data));
  assert(!Object.hasOwn(getExercise("custom-press", empty), "primaryMuscles"));

  delete data.customExercises[0].primaryMuscles;
  data.version = 5;
  const legacy = parsePlanImport(JSON.stringify(data));
  assert(!Object.hasOwn(getExercise("custom-press", legacy), "primaryMuscles"));
  assert.equal(legacy.routines[0].exercises[0].progression.loadStep, 0.29);
});

test("custom muscle metadata rejects duplicates, raw aliases and free text", () => {
  const data = JSON.parse(makePlanExport(example()));
  const labels = Object.keys(context.window.FitnessProgressMuscles.muscleGroups);
  data.customExercises[0].primaryMuscles = labels;
  assert.deepEqual([...parsePlanImport(JSON.stringify(data)).customExercises[0].primaryMuscles], labels);
  for (const invalid of [null, "chest", ["Chest"], ["pectoralis_major"], ["constructor"], ["chest", "chest"], ["chest", {}]]) {
    data.customExercises[0].primaryMuscles = invalid;
    assert.throws(() => parsePlanImport(JSON.stringify(data)), /unique primary muscle groups/);
  }
});

test("an existing version-one offline plan unlocks and still uses its recurring weekdays", () => {
  const legacy = JSON.parse(makePlanExport(example()));
  legacy.version = 1;
  delete legacy.dateOverrides;
  delete legacy.programs;
  delete legacy.activeProgram;
  delete legacy.rotation;
  delete legacy.routines[0].exercises[0].pairedWithNext;
  delete legacy.routines[0].exercises[0].progression;
  const text = JSON.stringify(legacy);
  assert.deepEqual(Object.keys(parsePlanImport(text).dateOverrides), []);
  loadOfflinePlan(text, []);
  assert.equal(planned("2026-03-16").routine.id, "routine-a");
  assert.equal(planned("2026-03-17").routine, null);
});

test("version-two device copies keep date changes and acquire empty program metadata", () => {
  const legacy = JSON.parse(makePlanExport(example()));
  legacy.version = 2;
  delete legacy.programs;
  delete legacy.activeProgram;
  delete legacy.rotation;
  delete legacy.routines[0].exercises[0].pairedWithNext;
  delete legacy.routines[0].exercises[0].progression;
  const text = JSON.stringify(legacy);
  const parsed = parsePlanImport(text);
  assert.equal(parsed.activeProgram, null);
  assert.equal(parsed.programs.length, 0);
  loadOfflinePlan(text, []);
  assert.equal(planned("2026-03-16").hasOverride, true);
  assert.equal(planned("2026-03-16").routine, null);
  assert.equal(planned("2026-03-17").routine.id, "routine-a");
});

test("version-three plans preserve program weeks and pairings without starting a rotation", () => {
  const legacy = JSON.parse(makePlanExport(example()));
  legacy.version = 3;
  delete legacy.rotation;
  delete legacy.routines[0].exercises[0].progression;
  const parsed = parsePlanImport(JSON.stringify(legacy));
  assert.equal(parsed.rotation, null);
  assert.equal(parsed.programs[0].weeks.length, 2);
  assert.equal(parsed.routines[0].exercises[0].pairedWithNext, true);
});

test("version-four plans and encrypted device copies retain the rotation without enabling progression", () => {
  const plan = example();
  plan.rotation = { id: "rotation-a", startDate: "2026-03-25", routineIds: ["routine-a"] };
  const legacy = JSON.parse(makePlanExport(plan));
  legacy.version = 4;
  delete legacy.routines[0].exercises[0].progression;
  const text = JSON.stringify(legacy);
  const parsed = parsePlanImport(text);
  assert.equal(parsed.rotation.id, "rotation-a");
  assert.equal(parsed.routines[0].exercises[0].progression, undefined);
  loadOfflinePlan(text, []);
  assert.equal(planned("2026-03-25").rotation.id, "rotation-a");
});

test("completion order advances the rotation through an offline snapshot and yields to date and program assignments", () => {
  const plan = example();
  plan.routines.push({ id: "routine-b", name: "B", exercises: [] });
  plan.rotation = { id: "rotation-a", startDate: "2026-03-25", routineIds: ["routine-a", "routine-b"] };
  loadOfflinePlan(makePlanExport(plan), []);
  assert.equal(planned("2026-03-25").rotation.ordinal, 0);
  assert.equal(planned("2026-03-30").routine.id, "routine-a");
  const current = { rotationId: "rotation-a", ordinal: 1, routineId: "routine-b" };
  setHistory({}, { rotationId: "rotation-a", priorCount: 1, completions: { "2026-04-01": current } });
  assert.equal(planned("2026-04-01").routine.id, "routine-b");
  assert.equal(planned("2026-04-01").rotation.completed, true);
  assert.equal(planned("2026-04-03").rotation.ordinal, 2);
  assert.equal(planned("2026-04-03").routine.id, "routine-a");
  assert.equal(planned("2026-04-06").rotation, undefined);
  assert.equal(planned("2026-04-06").routine, null);
  assert.equal(planned("2026-04-20").rotation.ordinal, 2);
  const skipped = { ...plan, dateOverrides: { "2026-04-21": null } };
  assert.equal(planned("2026-04-21", skipped).rotation, undefined);
  assert.equal(planned("2026-04-21", skipped).routine, null);
  setHistory({});
});

test("two program weeks override recurring days only within their dates and respect one-off changes", () => {
  const plan = example();
  const fresh = makePlanExport(plan);
  loadOfflinePlan(fresh, []);
  const before = planned("2026-04-04");
  assert.equal(before.routine.id, "routine-a");
  assert.equal(before.program, undefined);
  const rest = planned("2026-04-06");
  assert.equal(rest.routine, null);
  assert.equal(rest.program.week, 1);
  const first = planned("2026-04-07");
  assert.equal(first.routine.id, "routine-a");
  assert.equal(first.routine.exercises[0].pairedWithNext, true);
  assert.equal(first.program.totalWeeks, 2);
  const second = planned("2026-04-13");
  assert.equal(second.routine.id, "routine-a");
  assert.equal(second.program.week, 2);
  assert.equal(planned("2026-04-20").program, undefined);
  assert.equal(planned("2026-04-20").routine.id, "routine-a");
  const dateOverrides = scheduleChange(plan, "2026-04-07", "move", "2026-04-08");
  const moved = { ...plan, dateOverrides };
  assert.equal(planned("2026-04-07", moved).routine, null);
  assert.equal(planned("2026-04-07", moved).program.week, 1);
  assert.equal(planned("2026-04-08", moved).routine.id, "routine-a");
  const restored = { ...moved, dateOverrides: scheduleChange(moved, "2026-04-07", "weekly") };
  assert.equal(planned("2026-04-07", restored).routine.id, "routine-a");
});

test("moving a superset between exercises keeps its members and changing its internal order keeps its link", () => {
  const rows = [
    { exerciseId: "press", pairedWithNext: true }, { exerciseId: "row" }, { exerciseId: "squat" },
    { exerciseId: "curl", pairedWithNext: true }, { exerciseId: "plank" }
  ];
  const order = (exercises) => Array.from(exercises, ({ exerciseId, pairedWithNext }) => [exerciseId, Boolean(pairedWithNext)]);
  assert.deepEqual(order(moveRoutineExercise(rows, 1, 1)), [
    ["squat", false], ["press", true], ["row", false], ["curl", true], ["plank", false]
  ]);
  assert.deepEqual(order(moveRoutineExercise(rows, 0, 1)), [
    ["row", true], ["press", false], ["squat", false], ["curl", true], ["plank", false]
  ]);
});

test("moving once changes only those dates, confirms an occupied target, and refreshes the offline view", () => {
  const plan = example();
  assert.throws(() => scheduleChange(plan, "2026-03-23", "move", "2026-03-28"), /Confirm/);
  assert.throws(() => scheduleChange(plan, "2026-03-23", "move", "2026-03-23"), /different/);
  assert.throws(() => scheduleChange(plan, "2026-03-16", "move", "2026-03-19"), /no planned/);
  const dateOverrides = scheduleChange(plan, "2026-03-23", "move", "2026-04-01");
  assert.equal(dateOverrides["2026-03-23"], null);
  assert.equal(dateOverrides["2026-04-01"], "routine-a");
  assert.equal(dateOverrides["2026-03-17"], "routine-a");
  assert.equal(plan.dateOverrides["2026-03-23"], undefined);
  const replacement = scheduleChange(plan, "2026-03-23", "move", "2026-03-28", true);
  assert.equal(replacement["2026-03-28"], "routine-a");
  const moved = { ...plan, dateOverrides };
  loadOfflinePlan(makePlanExport(moved), []);
  assert.equal(planned("2026-03-23").routine, null);
  assert.equal(planned("2026-03-23").hasOverride, true);
  assert.equal(planned("2026-03-30").routine.id, "routine-a");
  assert.equal(planned("2026-04-01").routine.id, "routine-a");
  assert.equal(planned("2026-04-01").day, "wednesday");
  const restored = scheduleChange(moved, "2026-03-23", "weekly");
  assert.equal(planned("2026-03-23", { ...moved, dateOverrides: restored }).routine.id, "routine-a");
  assert.equal(restored["2026-04-01"], "routine-a");
});
