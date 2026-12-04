"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function loadWebCore(now, extraScripts = []) {
  class Clock extends Date {
    constructor(...args) {
      super(...(args.length || !now ? args : [now]));
    }
  }
  const context = vm.createContext({ window: {}, Date: Clock, TextDecoder, URL, Blob });
  for (const script of ["core.js", "apple-health.js", ...extraScripts]) {
    const source = fs.readFileSync(path.join(__dirname, "..", "app", script), "utf8");
    vm.runInContext(source, context, { filename: script });
  }
  return context.window;
}

const quickWorkoutDate = "2026-11-30";
const quickWorkoutSet = (reps) => [{ reps, resistance: "bodyweight" }];

test("private set notes survive backup without changing setup or training comparisons", () => {
  const { FitnessLog: log } = loadWebCore();
  const workSet = { reps: 12, resistance: "external-load", load: 12.5, unit: "kg", setup: "High bar" };
  const records = (set) => ({ [quickWorkoutDate]: { workouts: { monday: { row: [set] } } } });
  const note = "Left side felt steady 🏋️\nRecheck grip next week";
  const annotated = { ...workSet, note: `  ${note.replace("\n", "\r\n")}  ` };
  const restored = log.parseBackup(log.makeBackup(records(annotated)));
  assert.equal(restored[quickWorkoutDate].workouts.monday.row[0].note, note);
  assert.equal(restored[quickWorkoutDate].workouts.monday.row[0].setup, "High bar");
  assert.deepEqual(log.exerciseTrends(restored, quickWorkoutDate, "row"),
    log.exerciseTrends(records(workSet), quickWorkoutDate, "row"));
  assert.doesNotMatch(log.makeBackup(records({ ...workSet, note: " \t\r\n " })), /"note"/);
  assert.equal(log.cleanSetNote("😀".repeat(120)).length, 240);
  for (const invalid of [null, 8, "😀".repeat(121), "\u0000x", "x\u007f", "\ud800"]) {
    assert.throws(() => log.makeBackup(records({ ...workSet, note: invalid })), /set note/);
  }
});

test("sparse planned set numbers survive JSON backup and cannot repeat on one exercise", () => {
  const { FitnessLog: log } = loadWebCore();
  const third = { reps: 6, resistance: "band-2", plannedSetNumber: 3 };
  const first = { reps: 11, resistance: "bodyweight", plannedSetNumber: 1 };
  const records = (sets) => ({ [quickWorkoutDate]: { workouts: { monday: { row: sets } } } });
  const projected = log.parseBackup(log.makeBackup(records([third, first])));
  assert.deepEqual(JSON.parse(JSON.stringify(projected[quickWorkoutDate].workouts.monday.row)), [third, first]);
  assert.throws(() => log.makeBackup(records([third, { ...first, plannedSetNumber: 3 }])), /cannot repeat/);
  for (const invalid of [0, 9, "2", null, true, 2.5]) {
    assert.throws(() => log.makeBackup(records([{ ...third, plannedSetNumber: invalid }])), /whole numbers from 1 to 8/);
  }
});

test("an unsaved set note warns on leaving only while the editor holds it", () => {
  const window = loadWebCore();
  const events = new Map();
  window.addEventListener = (name, callback) => events.set(name, callback);
  window.removeEventListener = (name, callback) => {
    assert.equal(events.get(name), callback);
    events.delete(name);
  };
  const guard = window.FitnessLog.createSetNoteGuard();
  guard.reset();
  assert.equal(events.size, 0);
  guard.mark();
  guard.mark();
  let blocked = false;
  events.get("beforeunload")({ preventDefault() { blocked = true; } });
  assert.equal(guard.pending(), true);
  assert.equal(blocked, true);
  guard.reset();
  assert.equal(guard.pending(), false);
  assert.equal(events.size, 0);
});

test("recorded total energy is display-only, distinguishes tiny positives and rejects backup import or export", () => {
  const { FitnessLog: log } = loadWebCore();
  const { totalEnergyKcal } = log.healthObservationMetrics;
  assert.equal(totalEnergyKcal.label, "Recorded total energy");
  assert.equal(log.healthMetrics.totalEnergyKcal, undefined);
  for (const field of ["coverageSeconds", "reportingDaySeconds", "totalEnergyCoverageSeconds"]) {
    assert.equal(log.healthObservationMetrics[field], undefined);
  }
  assert.equal(log.formatRecordedTotalEnergy(0), "0 kcal");
  assert.equal(log.formatRecordedTotalEnergy(0.00001), "<0.0001 kcal");
  assert.equal(log.formatRecordedTotalEnergy(1675.1166), "1,675.1166 kcal");
  assert.equal(log.formatTotalEnergyCoverage({ coverageSeconds: 90_000, reportingDaySeconds: 90_000 }), "Full day");
  assert.equal(log.formatTotalEnergyCoverage({ coverageSeconds: 3661, reportingDaySeconds: 82_800 }),
    "Partial day · 1 h 1 min 1 s of 23 h covered");
  for (const field of ["totalEnergyKcal", "coverageSeconds", "reportingDaySeconds", "totalEnergyCoverageSeconds"]) {
    const records = { [quickWorkoutDate]: { health: { [field]: 0 } } };
    const error = new RegExp(`Invalid daily Health metric: ${field}`);
    assert.throws(() => log.makeBackup(records), error);
    assert.throws(() => log.parseBackup(JSON.stringify({ app: "fitness-log", version: 1, records })), error);
  }
});

function quickWorkoutDay(workouts, chosen) {
  return {
    workouts: { monday: workouts },
    quickWorkout: { slot: "monday", exercises: chosen.map(([exerciseId, name]) => ({ exerciseId, name })) }
  };
}

test("Quick Workout backup preserves saved exercise names and display order", () => {
  const { FitnessLog: log } = loadWebCore();
  const source = quickWorkoutDay({ "a-press": quickWorkoutSet(8), "z-row": quickWorkoutSet(6) },
    [["z-row", "\u0085  Retired Row Variant  \u001f"], ["a-press", "Press 💪"]]);
  const backup = log.makeBackup({ [quickWorkoutDate]: source });
  const restored = log.parseBackup(backup);
  assert.deepEqual(JSON.parse(JSON.stringify(restored[quickWorkoutDate].quickWorkout)), {
    slot: "monday",
    exercises: [{ exerciseId: "z-row", name: "Retired Row Variant" }, { exerciseId: "a-press", name: "Press 💪" }]
  });
  assert.equal(log.makeBackup(restored), backup);
  assert.equal(log.clean(source).quickWorkout.slot, "monday");
});

test("Quick Workout rejects malformed metadata and date disagreements in backups", () => {
  const { FitnessLog: log } = loadWebCore();
  const dated = quickWorkoutDay({ press: quickWorkoutSet(8) }, [["press", "💪".repeat(80)]]);
  assert.equal(log.clean(dated, quickWorkoutDate).quickWorkout.exercises[0].name, "💪".repeat(80));
  for (const [chosen, error] of [
    [[], /1 to 16 exercises/],
    [Array.from({ length: 17 }, (_, index) => [`press-${index}`, "Press"]), /1 to 16 exercises/],
    [[["press", "Press"], ["press", "Repeated press"]], /distinct valid/],
    [[["Press", "Press"]], /distinct valid/],
    [[["press", "💪".repeat(81)]], /1 to 80 characters/],
    [[["press", " \u0085 "]], /1 to 80 characters/],
    [[["unknown", "Unsaved exercise"]], /needs saved sets/],
    [[["constructor", "Inherited property"]], /needs saved sets/]
  ]) {
    assert.throws(() => log.clean(quickWorkoutDay({ press: quickWorkoutSet(8) }, chosen)), error);
  }
  assert.throws(() => log.clean({ ...dated, quickWorkout: { ...dated.quickWorkout, extra: true } }), /weekday slot/);
  assert.throws(() => log.clean({ ...dated, quickWorkout: { ...dated.quickWorkout, slot: "weekday" } }), /weekday slot/);
  const invalidDate = "2026-12-01";
  assert.throws(() => log.makeBackup({ [invalidDate]: dated }), /entry date/);
  const invalidImport = JSON.stringify({ app: "fitness-log", version: 1, records: { [invalidDate]: dated } });
  assert.throws(() => log.parseBackup(invalidImport), /entry date/);
});

test("backup merge tags only newly copied sets and keeps saved Quick Workout order", () => {
  const { FitnessLog: log } = loadWebCore();
  const original = quickWorkoutDay({ press: quickWorkoutSet(8), "z-row": quickWorkoutSet(6) },
    [["z-row", "Saved Row"]]);
  const incoming = quickWorkoutDay({
    press: quickWorkoutSet(8), "a-lunge": quickWorkoutSet(3), "z-row": quickWorkoutSet(10), "b-hinge": quickWorkoutSet(7)
  }, [["press", "Scheduled Press"], ["b-hinge", "Hinge"], ["z-row", "Imported Row"], ["a-lunge", "Lunge"]]);
  const merged = log.mergeMissingValues(log.clean(original), log.clean(incoming));
  assert.deepEqual(Array.from(merged.quickWorkout.exercises, ({ exerciseId, name }) => [exerciseId, name]),
    [["z-row", "Saved Row"], ["b-hinge", "Hinge"], ["a-lunge", "Lunge"]]);
  assert.equal(merged.workouts.monday["z-row"][0].reps, 6);
  assert.equal(merged.workouts.monday["b-hinge"][0].reps, 7);

  const scheduled = log.clean({ workouts: { monday: { press: quickWorkoutSet(8) } } });
  const conflicting = log.clean(quickWorkoutDay({ press: quickWorkoutSet(8) }, [["press", "Quick Press"]]));
  assert.equal(log.mergeMissingValues(scheduled, conflicting), scheduled);
  assert.equal(log.mergeMissingValues(null, conflicting), conflicting);
});

test("an owner can restore Quick Workout names and order after importing the same sets from CSV", () => {
  const { FitnessLog: log, FitnessWorkoutCsv: csv, FitnessWorkoutCsvMerge: merge } =
    loadWebCore(undefined, ["workout-csv.js", "workout-csv-merge.js"]);
  const source = quickWorkoutDay({ "a-press": quickWorkoutSet(8), "z-row": quickWorkoutSet(6) },
    [["z-row", "Original row"], ["a-press", "Original press"]]);
  const backup = log.parseBackup(log.makeBackup({ [quickWorkoutDate]: source }));
  const imported = backup[quickWorkoutDate];
  const { groups } = csv.parse(csv.serialize(backup));
  const { updates } = merge.mergeSelected({}, groups);
  const saved = { ...updates[quickWorkoutDate], notes: "Current notes" };
  const options = { restoreMatchingQuickWorkouts: true };

  assert.deepEqual(Object.keys(saved.workouts.monday), ["a-press", "z-row"]);
  assert.equal(log.mergeMissingValues(saved, imported), saved);
  const restored = log.mergeMissingValues(saved, imported, options);
  assert.equal(restored.quickWorkout, imported.quickWorkout);
  assert.deepEqual(Array.from(restored.quickWorkout.exercises, ({ exerciseId, name }) => [exerciseId, name]),
    [["z-row", "Original row"], ["a-press", "Original press"]]);
  assert.equal(restored.workouts, saved.workouts);
  assert.equal(restored.notes, "Current notes");
  assert.equal(log.mergeMissingValues(restored, imported, options), restored);
});

test("restoring Quick Workout metadata leaves conflicting or previously classified workouts alone", () => {
  const { FitnessLog: log } = loadWebCore();
  const workouts = { press: [...quickWorkoutSet(8), ...quickWorkoutSet(6)], row: quickWorkoutSet(9) };
  const incoming = log.clean(quickWorkoutDay(workouts, [["row", "Imported row"], ["press", "Imported press"]]));
  const same = log.clean({ workouts: { monday: workouts } });
  const options = { restoreMatchingQuickWorkouts: true };
  for (const saved of [
    log.clean({ workouts: { monday: { ...workouts, press: workouts.press.toReversed() } } }),
    log.clean({ workouts: { monday: { ...workouts, row: [{ ...workouts.row[0], note: "Saved set note" }] } } }),
    log.clean({ workouts: { monday: { ...workouts, extra: quickWorkoutSet(8) } } }),
    log.clean(quickWorkoutDay(workouts, [["press", "Saved press"], ["row", "Saved row"]])),
    { ...same, rotationCompletion: { rotationId: "rotation", ordinal: 0, routineId: "routine" } },
    { ...same, exerciseSwaps: { monday: { "old-row": "row" } } }
  ]) {
    assert.equal(log.mergeMissingValues(saved, incoming, options), saved);
  }
  const partial = log.clean({ workouts: { monday: { press: workouts.press } } });
  const filled = log.mergeMissingValues(partial, incoming, options);
  assert.deepEqual(Array.from(filled.quickWorkout.exercises, ({ exerciseId }) => exerciseId), ["row"]);
  const otherSlot = { ...same, workouts: { ...same.workouts, tuesday: { row: quickWorkoutSet(5) } } };
  assert.equal(log.mergeMissingValues(otherSlot, incoming, options).workouts, otherSlot.workouts);
  assert.equal(log.mergeMissingValues(otherSlot, incoming, options).quickWorkout, incoming.quickWorkout);
});

test("removing saved sets prunes a trusted Quick Workout without changing remaining names or order", () => {
  const { FitnessLog: log } = loadWebCore();
  const source = quickWorkoutDay({ press: quickWorkoutSet(8), row: quickWorkoutSet(6) },
    [["row", "Row"], ["press", "Press"]]);
  const remaining = log.pruneQuickWorkout(source.quickWorkout, { monday: { row: [], press: quickWorkoutSet(8) } });
  assert.deepEqual(JSON.parse(JSON.stringify(remaining)), { slot: "monday", exercises: [{ exerciseId: "press", name: "Press" }] });
  assert.equal(log.pruneQuickWorkout(source.quickWorkout, {}), null);
  assert.equal(log.pruneQuickWorkout(null, {}), null);
  assert.equal(source.quickWorkout.exercises.length, 2);
});

test("dated exercise swaps round-trip canonically without requiring sets or a known exercise", () => {
  const { FitnessLog: log } = loadWebCore();
  const date = "2026-11-30";
  const exerciseSwaps = { wednesday: { "old-lift": "archived-lift" }, friday: { zed: "old-lift", alpha: "archived-lift" } };
  const backup = log.makeBackup({ [date]: { exerciseSwaps } });
  const restored = log.parseBackup(backup);
  assert.deepEqual(JSON.parse(JSON.stringify(restored[date].exerciseSwaps)), {
    friday: { alpha: "archived-lift", zed: "old-lift" }, wednesday: { "old-lift": "archived-lift" }
  });
  assert.deepEqual(Object.keys(restored[date].exerciseSwaps), ["friday", "wednesday"]);
  assert.deepEqual(Object.keys(restored[date].exerciseSwaps.friday), ["alpha", "zed"]);
  assert.equal(log.makeBackup(restored), backup);
  assert.equal(restored[date].workouts, undefined);
  assert.equal(log.clean({ notes: "No swap" }).exerciseSwaps, undefined);

  const planned = log.summarize(restored, date);
  assert.equal(planned.loggedDays, 0);
  assert.equal(planned.trainingDays, null);
  assert.equal(planned.workSetCount, null);
  restored[date].workouts = { friday: { "archived-lift": quickWorkoutSet(8) } };
  const logged = log.summarize(restored, date);
  assert.equal(logged.loggedDays, 1);
  assert.equal(logged.trainingDays, 1);
  assert.equal(logged.workSetCount, 1);
});

test("exercise swaps reject malformed slots, IDs, duplicates, self-replacements and chains", () => {
  const { FitnessLog: log } = loadWebCore();
  const cases = [
    [undefined, /weekday slot/],
    [null, /weekday slot/],
    [{}, /weekday slot/],
    [[{ monday: { row: "press" } }], /weekday slot/],
    [{ today: { row: "press" } }, /weekday slot/],
    [{ monday: {} }, /1 to 16 replacements/],
    [{ monday: ["row", "press"] }, /1 to 16 replacements/],
    [{ monday: Object.fromEntries(Array.from({ length: 17 }, (_, index) => [`from-${index}`, `to-${index}`])) }, /1 to 16 replacements/],
    [{ monday: { "row!": "press" } }, /valid exercise IDs/],
    [{ monday: { row: "Press" } }, /valid exercise IDs/],
    [{ monday: { row: 4 } }, /valid exercise IDs/],
    [{ monday: { row: "row" } }, /itself/],
    [{ monday: { row: "press", squat: "press" } }, /repeat a replacement/],
    [{ monday: { row: "press", press: "squat" } }, /form a chain/]
  ];
  for (const [exerciseSwaps, expected] of cases) {
    assert.throws(() => log.clean({ exerciseSwaps }), expected);
  }
  const badBackup = JSON.stringify({ app: "fitness-log", version: 1, records: { "2026-11-30": { exerciseSwaps: { monday: {} } } } });
  assert.throws(() => log.parseBackup(badBackup), /1 to 16 replacements/);
  assert.equal(log.normalizeExerciseSwaps({ friday: { row: "pull-up" } }).friday.row, "pull-up");
});

test("exercise swap backup merges keep the owner's pairs and add only compatible missing pairs", () => {
  const { FitnessLog: log } = loadWebCore();
  const saved = log.clean({ notes: "Saved", exerciseSwaps: { monday: { "a-press": "band-press", "z-row": "ring-row" } } });
  const imported = log.clean({ notes: "Incoming", exerciseSwaps: {
    tuesday: { "band-press": "ring-row" },
    monday: { "a-press": "dumbbell-press", "band-press": "kettlebell-press", "body-bridge": "band-bridge",
      "side-row": "ring-row", "vertical-press": "z-row" }
  } });
  const merged = log.mergeMissingValues(saved, imported);
  assert.equal(merged.notes, "Saved");
  assert.deepEqual(JSON.parse(JSON.stringify(merged.exerciseSwaps)), {
    monday: { "a-press": "band-press", "body-bridge": "band-bridge", "z-row": "ring-row" },
    tuesday: { "band-press": "ring-row" }
  });
  assert.equal(log.mergeMissingValues(merged, imported), merged);
  assert.equal(log.mergeMissingValues(log.clean({ notes: "Owner" }), imported).exerciseSwaps, imported.exerciseSwaps);

  const nearLimit = log.clean({ exerciseSwaps: { monday: Object.fromEntries(
    Array.from({ length: 15 }, (_, index) => [`from-${index}`, `to-${index}`])) } });
  const extras = log.clean({ exerciseSwaps: { monday: { zed: "press", alpha: "row" } } });
  const capped = log.mergeMissingValues(nearLimit, extras);
  assert.equal(Object.keys(capped.exerciseSwaps.monday).length, 16);
  assert.equal(capped.exerciseSwaps.monday.alpha, "row");
  assert.equal(capped.exerciseSwaps.monday.zed, undefined);
});

test("exercise swap rebasing combines independent edits and permits matching writes or removals", () => {
  const { FitnessLog: log } = loadWebCore();
  const baseline = { monday: { row: "band-row", press: "machine-press" } };
  const desired = { monday: { row: "ring-row" }, friday: { squat: "box-squat" } };
  const current = { monday: { row: "band-row", press: "machine-press", hinge: "cable-hinge" },
    sunday: { "pull-up": "pulldown" } };
  const original = JSON.stringify([baseline, desired, current]);
  const rebased = log.rebaseExerciseSwaps(baseline, desired, current);
  assert.equal(JSON.stringify(rebased), JSON.stringify({
    friday: { squat: "box-squat" }, monday: { hinge: "cable-hinge", row: "ring-row" },
    sunday: { "pull-up": "pulldown" }
  }));
  assert.equal(JSON.stringify([baseline, desired, current]), original);
  assert.equal(JSON.stringify(log.rebaseExerciseSwaps(baseline, desired, desired)), JSON.stringify({
    friday: { squat: "box-squat" }, monday: { row: "ring-row" }
  }));
  assert.equal(JSON.stringify(log.rebaseExerciseSwaps(baseline, {}, undefined)), "{}");
  assert.equal(JSON.stringify(log.rebaseExerciseSwaps(baseline, {}, baseline)), "{}");
});

test("exercise swap rebasing reports conflicting sources, combined chains and duplicate targets", () => {
  const { FitnessLog: log } = loadWebCore();
  const baseline = { monday: { row: "band-row" } };
  const local = { monday: { row: "ring-row" } };
  const conflict = /Exercise replacements changed on another device\. Your draft is still here\./;
  assert.throws(() => log.rebaseExerciseSwaps(baseline, local, { monday: { row: "cable-row" } }), conflict);
  assert.throws(() => log.rebaseExerciseSwaps(baseline, local, {}), conflict);
  assert.throws(() => log.rebaseExerciseSwaps(baseline, {}, local), conflict);
  assert.throws(() => log.rebaseExerciseSwaps({}, local, { monday: { press: "ring-row" } }), conflict);
  assert.throws(() => log.rebaseExerciseSwaps({}, local, { monday: { "ring-row": "dumbbell-row" } }), conflict);
  const full = { monday: Object.fromEntries(Array.from({ length: 16 }, (_, index) => [`from-${index}`, `to-${index}`])) };
  assert.throws(() => log.rebaseExerciseSwaps({}, local, full), conflict);
});

test("today follows the configured zone", () => {
  const { FitnessLog: log } = loadWebCore("2026-12-01T22:30:00Z");
  log.configure({ timezone: "Asia/Kathmandu", units: "metric" });
  assert.equal(log.today(), "2026-12-02");
  log.configure({ timezone: "America/New_York", units: "metric" });
  assert.equal(log.today(), "2026-12-01");
});

test("imperial display leaves canonical measurements unchanged after form rounding", () => {
  const { FitnessLog: log } = loadWebCore();
  log.configure({ timezone: "UTC", units: "imperial" });
  assert.equal(log.unit("weight"), "lb");
  assert.equal(log.unit("waist"), "in");
  for (const [field, values, precision] of [["weight", [0.1, 76.4, 1000], 1], ["waist", [0.1, 82.4, 2000], 2]]) {
    for (const original of values) {
      const shown = Number(log.displayMeasurement(field, original).toFixed(precision));
      assert.equal(log.canonicalMeasurement(field, shown), original);
    }
  }
});

test("old backups keep set IDs and custom gym loads stay grouped by resistance", () => {
  const { FitnessLog: log } = loadWebCore();
  const records = {
    "2026-11-30": {
      workouts: {
        monday: { "floor-push-up": [{ reps: 6, resistance: "bodyweight" }] },
        sunday: { "barbell-squat": [{ reps: 5, resistance: "external-load", load: 60, unit: "kg" },
          { reps: 3, resistance: "external-load", load: 70, unit: "kg" }] }
      }
    }
  };
  const clean = log.parseBackup(log.makeBackup(records));
  assert.equal(clean["2026-11-30"].workouts.monday["floor-push-up"][0].reps, 6);
  assert.equal(clean["2026-11-30"].workouts.sunday["barbell-squat"][1].load, 70);
  const groups = log.exerciseTrends(clean, "2026-11-30", "barbell-squat");
  assert.equal(groups.length, 2);
  assert.deepEqual(Array.from(groups, ({ load, bestReps }) => [load, bestReps]), [[60, 5], [70, 3]]);
  assert.throws(() => log.clean({ workouts: { friday: { "barbell-squat": [
    { reps: 5, resistance: "external-load", load: 60 }
  ] } } }), /requires/);
});

test("timed and distance sets round-trip without synthetic reps and chart independently", () => {
  const { FitnessLog: log } = loadWebCore();
  const day = "2026-11-30";
  const fixture = {
    [day]: {
      workouts: {
        monday: {
          "farmer-carry": [{ durationSeconds: 30, distanceMeters: 45.26, resistance: "external-load", load: 16, unit: "kg" }],
          cycling: [{ durationSeconds: 1200, distanceMeters: 9000.04, resistance: "bodyweight" },
            { distanceMeters: 2500, resistance: "bodyweight" }, { durationSeconds: 1300, resistance: "bodyweight" }]
        }
      }
    }
  };
  const records = log.parseBackup(log.makeBackup(fixture));
  const { monday } = records[day].workouts;
  assert.equal(monday["farmer-carry"][0].distanceMeters, 45.3);
  assert.equal(monday["farmer-carry"][0].durationSeconds, 30);
  assert.equal(monday["farmer-carry"][0].load, 16);
  assert.ok(monday.cycling.every((set) => !Object.hasOwn(set, "reps")));
  const [trend] = log.exerciseTrends(records, day, "cycling");
  assert.equal(trend.bestReps, null);
  assert.equal(trend.bestDurationSeconds, 1300);
  assert.equal(trend.bestDistanceMeters, 9000);
  assert.equal(log.summarize(records, day).trainingDays, 1);
});

test("work set quantities enforce their type and bounds", () => {
  const { FitnessLog: log } = loadWebCore();
  for (const [invalid, detail] of [
    [{}, /needs reps, duration, or distance/],
    [{ durationSeconds: 0 }, /Duration/],
    [{ durationSeconds: 1.1 }, /Duration/],
    [{ durationSeconds: true }, /Duration/],
    [{ durationSeconds: 86401 }, /Duration/],
    [{ durationSeconds: 90, reps: null }, /Reps/],
    [{ distanceMeters: 0.02 }, /Distance/],
    [{ distanceMeters: 1000001 }, /Distance/],
    [{ distanceMeters: "100" }, /Distance/]
  ]) {
    const workout = { workouts: { tuesday: { "test-exercise": [{ resistance: "bodyweight", ...invalid }] } } };
    assert.throws(() => log.clean(workout), detail);
  }
});

function healthExport(...records) {
  return new Blob([`<HealthData>${records.join("")}</HealthData>`]);
}

test("daily backup restores missing values without replacing measured values or existing set lists", () => {
  const { FitnessLog: log } = loadWebCore();
  const savedSet = [{ reps: 12, resistance: "bodyweight" }];
  const saved = {
    strength: false, steps: 0, proteinMeals: 0, notes: "",
    health: { weightKg: 76 },
    workouts: { tuesday: { "floor-push-up": savedSet } }
  };
  const imported = {
    strength: true, steps: 2000, proteinMeals: 3, produceMeals: 2, notes: "Workout diary",
    health: { weightKg: 74, activeEnergyKcal: 400 },
    workouts: { tuesday: {
      "floor-push-up": [{ reps: 8, resistance: "bodyweight" }],
      "hip-hinge": [{ reps: 10, resistance: "band-1" }]
    } }
  };
  const merged = log.mergeMissingValues(saved, imported);
  assert.equal(merged.strength, false);
  assert.equal(merged.steps, 0);
  assert.equal(merged.proteinMeals, 0);
  assert.equal(merged.produceMeals, 2);
  const restored = log.parseBackup(log.makeBackup({ "2026-12-01": merged }))["2026-12-01"];
  assert.equal(restored.proteinMeals, 0);
  assert.equal(restored.produceMeals, 2);
  assert.equal(merged.notes, "Workout diary");
  assert.equal(merged.health.weightKg, 76);
  assert.equal(merged.health.activeEnergyKcal, 400);
  assert.equal(merged.workouts.tuesday["floor-push-up"], savedSet);
  assert.equal(merged.workouts.tuesday["hip-hinge"][0].reps, 10);
  assert.equal(saved.notes, "");
  assert.equal(log.mergeMissingValues(merged, imported), merged);
});

test("journal backups keep rotation completions atomic and count marker-only workouts", () => {
  const { FitnessLog: log } = loadWebCore();
  const date = "2026-12-01";
  const marker = { rotationId: "rotation-a", ordinal: 0, routineId: "routine-a" };
  const records = { [date]: { rotationCompletion: marker } };
  const restored = log.parseBackup(log.makeBackup(records));
  assert.deepEqual(JSON.parse(JSON.stringify(restored[date].rotationCompletion)), marker);
  assert.equal(log.summarize(restored, date).trainingDays, 1);
  assert.equal(log.mergeMissingValues(restored[date], { rotationCompletion: { ...marker, ordinal: 1 } }), restored[date]);
  assert.throws(() => log.clean({ rotationCompletion: { ...marker, ordinal: -1 } }), /Invalid rotation completion/);
  assert.throws(() => log.clean({ rotationCompletion: { ...marker, extra: true } }), /Invalid rotation completion/);
});

test("workout-day comparison matches elapsed weekdays and keeps explicit rest separate from no log", () => {
  const { FitnessLog: log } = loadWebCore("2024-03-05T12:00:00Z");
  log.configure({ timezone: "Pacific/Kiritimati" });
  const week = "2024-03-04";
  const marker = { rotationId: "rotation-a", ordinal: 0, routineId: "routine-a" };
  const records = {
    [week]: { workouts: { thursday: { row: quickWorkoutSet(8) }, monday: {
      plank: [{ durationSeconds: 30, resistance: "bodyweight", setType: "warm-up" }]
    } } },
    "2024-03-05": { rotationCompletion: marker },
    "2024-03-06": { rideMinutes: 45, steps: 2000, strength: false },
    "2024-03-07": { strength: true },
    "2024-02-26": { strength: true },
    "2024-03-02": { strength: true },
    "2024-03-03": { exerciseSwaps: { sunday: { row: "band-row" } } }
  };
  const compare = (source, selected, through) => ({ ...log.compareWorkoutDays(source, selected, through) });
  assert.deepEqual(compare(records, week), { current: 2, previous: 1, through: "2024-03-06" });
  assert.deepEqual(compare(records, week, "2024-03-18"), { current: 3, previous: 2, through: "2024-03-10" });
  assert.equal(log.summarize(records, week).trainingDays, 3);
  assert.deepEqual(compare({ "2024-03-06": { strength: false }, "2024-02-26": { rideMinutes: 20 } }, week),
    { current: 0, previous: null, through: "2024-03-06" });
  assert.deepEqual(compare({ "2024-03-06": { proteinMeals: 2 } }, week),
    { current: null, previous: null, through: "2024-03-06" });
});

function steps(start, end) {
  return `<Record type="HKQuantityTypeIdentifierStepCount" unit="count" value="300" startDate="${start}" endDate="${end}" />`;
}

test("Health imports split an interval at midnight in a fractional-offset zone", async () => {
  const { AppleHealthImport: importer } = loadWebCore();
  const exportFile = healthExport(steps("2026-12-01 18:05:00 +0000", "2026-12-01 18:35:00 +0000"));
  const entries = await importer.parse(exportFile, { timeZone: "Asia/Kathmandu" });
  assert.equal(entries["2026-12-01"].steps, 100);
  assert.equal(entries["2026-12-02"].steps, 200);
});

test("Health imports keep a spring-forward sleep record on its morning date", async () => {
  const { AppleHealthImport: importer } = loadWebCore();
  const record = '<Record type="HKCategoryTypeIdentifierSleepAnalysis" value="HKCategoryValueSleepAnalysisAsleepCore" startDate="2026-03-08 03:00:00 +0000" endDate="2026-03-08 11:00:00 +0000" />';
  const entries = await importer.parse(healthExport(record), { timeZone: "America/New_York" });
  assert.deepEqual(Object.keys(entries), ["2026-03-08"]);
  assert.equal(entries["2026-03-08"].sleepMinutes, 480);
});

test("Health imports split at the first valid instant if local midnight was skipped", async () => {
  const { AppleHealthImport: importer } = loadWebCore();
  const exportFile = healthExport(steps("2018-11-04 02:50:00 +0000", "2018-11-04 03:20:00 +0000"));
  const entries = await importer.parse(exportFile, { timeZone: "America/Sao_Paulo" });
  assert.equal(entries["2018-11-03"].steps, 100);
  assert.equal(entries["2018-11-04"].steps, 200);
});

test("Health imports keep a phone-only distance interval in the same hour as a Watch interval", async () => {
  const { AppleHealthImport: importer } = loadWebCore();
  const distance = (source, start, end, value) =>
    `<Record type="HKQuantityTypeIdentifierDistanceWalkingRunning" sourceName="${source}" unit="km" value="${value}" startDate="2026-12-01 ${start} +0000" endDate="2026-12-01 ${end} +0000" />`;
  const entries = await importer.parse(healthExport(
    distance("iPhone", "10:25:00", "10:35:00", 0.8),
    distance("Apple Watch", "10:00:00", "10:10:00", 0.6)
  ), { timeZone: "UTC" });
  assert.equal(entries["2026-12-01"].health.walkRunKm, 1.4);
});

test("Health imports use the preferred device only for the overlapping part of a distance interval", async () => {
  const { AppleHealthImport: importer } = loadWebCore();
  const entries = await importer.parse(healthExport(
    '<Record type="HKQuantityTypeIdentifierDistanceWalkingRunning" sourceName="iPhone" unit="km" value="2" startDate="2026-12-01 10:00:00 +0000" endDate="2026-12-01 10:20:00 +0000" />',
    '<Record type="HKQuantityTypeIdentifierDistanceWalkingRunning" sourceName="Apple Watch" unit="km" value="1.5" startDate="2026-12-01 10:10:00 +0000" endDate="2026-12-01 10:20:00 +0000" />'
  ), { timeZone: "UTC" });
  assert.equal(entries["2026-12-01"].health.walkRunKm, 2.5);
});

test("Apple Health imports the four micronutrients in canonical units, keeping zeros and omitted fields distinct", async () => {
  const { AppleHealthImport: importer, FitnessLog: log } = loadWebCore();
  const record = (type, unit, value, day, hour = 10) => {
    const time = `2026-12-${day} ${hour}:00:00 +0000`;
    return `<Record type="HKQuantityTypeIdentifierDietary${type}" unit="${unit}" value="${value}" startDate="${time}" endDate="${time}" />`;
  };
  const entries = await importer.parse(healthExport(
    record("VitaminD", "mg", 0.012, "01"), record("VitaminD", "µg", 0.5, "01", 11),
    record("VitaminB12", "mcg", 0, "01"), record("Iron", "µg", 8700, "01"),
    record("Calcium", "g", 0.625, "01"), record("VitaminB12", "μg", 3, "02"),
    record("VitaminD", "IU", 400, "02"), record("Iron", "g", 101, "02")
  ), { timeZone: "UTC" });
  const restored = log.parseBackup(log.makeBackup(entries));
  assert.deepEqual({ ...restored["2026-12-01"].health }, {
    vitaminDUg: 12.5, vitaminB12Ug: 0, ironMg: 8.7, calciumMg: 625
  });
  assert.deepEqual({ ...restored["2026-12-02"].health }, { vitaminB12Ug: 3 });
  assert.equal(log.mergeMissingValues(restored["2026-12-01"], { health: { vitaminB12Ug: 3 } }), restored["2026-12-01"]);
});
