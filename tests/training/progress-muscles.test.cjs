"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const context = vm.createContext({ window: {} });
for (const file of ["core.js", "progress-muscles.js"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../../app", file), "utf8"), context);
}
const model = context.window.FitnessProgressMuscles;
const core = context.window.FitnessLog;
const summarize = (...args) => JSON.parse(JSON.stringify(model.summarize(...args)));
const work = { reps: 10, resistance: "bodyweight" };
const warmUp = { ...work, setType: "warm-up" };

test("counts work sets once overall and once per distinct primary reporting group", () => {
  const bench = { id: "barbell-bench-press", name: "Barbell bench press",
    primaryMuscles: ["pectoralis_major", "pectorals", "chest", "triceps_brachii", "triceps", "deltoid_unknown"],
    secondaryMuscles: ["deltoids"] };
  const pushup = { id: "push-up", name: "Push-up", primaryMuscles: ["pectorals"] };
  const row = { id: "cable-row", name: "Cable row", primaryMuscles: ["rhomboids", "traps_middle", "latissimus_dorsi"] };
  const catalog = { "archived-bench": bench, [bench.id]: bench, [pushup.id]: pushup, [row.id]: row };
  const records = {
    "2026-03-08": { workouts: { sunday: { "archived-bench": [work] } } },
    "2026-03-15": { workouts: { sunday: { [row.id]: [work, work] } } },
    "2026-03-16": { workouts: {
      tuesday: { "archived-bench": [work, warmUp, { ...work, setType: "failure" }] },
      sunday: { [pushup.id]: [work] }
    } },
    "2026-03-19": { workouts: { monday: { [bench.id]: [{ ...work, setType: "drop" }] } } },
    "2026-03-22": { workouts: { thursday: { [pushup.id]: [work] } } },
    "2026-03-23": { workouts: { monday: { [pushup.id]: [work] } } }
  };
  const unchanged = structuredClone(records);
  const { current, previous } = summarize(records, "2026-03-18", (id) => catalog[id]);
  assert.equal(current.totalWorkSets, core.summarize(records, "2026-03-18").workSetCount);
  assert.deepEqual(current, {
    weekStart: "2026-03-16", weekEnd: "2026-03-22", totalWorkSets: 5, classifiedSets: 5, unclassifiedSets: 0,
    coverage: 1, byMuscle: [
      { muscle: "chest", sets: 5, exercises: [
        { exerciseId: bench.id, name: bench.name, sets: 3 }, { exerciseId: pushup.id, name: pushup.name, sets: 2 }
      ] },
      { muscle: "triceps", sets: 3, exercises: [{ exerciseId: bench.id, name: bench.name, sets: 3 }] }
    ], unclassifiedExercises: []
  });
  assert.equal(previous.weekStart, "2026-03-09");
  assert.equal(previous.weekEnd, "2026-03-15");
  assert.equal(previous.totalWorkSets, 2);
  assert.deepEqual(previous.byMuscle.map(({ muscle, sets }) => [muscle, sets]), [["lats", 2], ["upper_back", 2]]);
  assert.deepEqual(records, unchanged);
});

test("counts valid timed and distance work sets and preserves unknown or non-muscle metadata separately", () => {
  const catalog = {
    "known-hold": { id: "known-hold", name: "Known hold", primaryMuscles: ["gluteus_maximus", "gluteus_medius", "glutes", "diaphragm"] },
    cardio: { id: "cardio", name: "Cardio", primaryMuscles: ["cardiovascular_system", "diaphragm"] },
    mobility: { id: "mobility", name: "Mobility", primaryMuscles: ["it_band", "ankle_stabilizers", "unknown_label"] },
    custom: { id: "custom", name: "Custom exercise" },
    secondary: { id: "secondary", name: "Secondary only", secondaryMuscles: ["quadriceps"] },
    archived: { id: "archived", name: "Archived", archived: true }
  };
  const duration = { resistance: "bodyweight", durationSeconds: 30 };
  const distance = { resistance: "bodyweight", distanceMeters: 100.1, durationSeconds: 60 };
  const records = {
    "2026-03-16": { workouts: {
      tuesday: { "known-hold": [duration, { ...duration, setType: "drop" }], cardio: [distance], mobility: [duration, duration] },
      friday: { custom: [work], secondary: [work], archived: [work], absent: [work] }
    } }
  };
  const { current } = summarize(records, "2026-03-16", (id) => catalog[id]);
  assert.equal(current.totalWorkSets, 9);
  assert.equal(current.classifiedSets, 2);
  assert.equal(current.unclassifiedSets, 7);
  assert.equal(current.coverage, 2 / 9);
  assert.deepEqual(current.byMuscle, [{ muscle: "glutes", sets: 2, exercises: [{ exerciseId: "known-hold", name: "Known hold", sets: 2 }] }]);
  assert.deepEqual(current.unclassifiedExercises[0], { exerciseId: "mobility", name: "Mobility", sets: 2 });
  assert.deepEqual(current.unclassifiedExercises.find(({ exerciseId }) => exerciseId === "absent"),
    { exerciseId: "absent", name: "absent", sets: 1 });
});

test("an in-progress week compares the same elapsed weekdays and excludes future-dated imports", () => {
  const dates = ["2025-12-22", "2025-12-24", "2025-12-25", "2025-12-28",
    "2025-12-29", "2025-12-31", "2026-01-01", "2026-01-02", "2026-01-04", "2026-01-05"];
  const records = Object.fromEntries(dates.map((date) => [date, { workouts: { thursday: { squat: [work] } } }]));
  const lookup = (id) => ({ id, name: "Squat", primaryMuscles: ["quadriceps", "rectus_femoris"] });
  const active = summarize(records, "2025-12-29", lookup, { throughDate: "2025-12-31" });
  assert.deepEqual([active.current.weekStart, active.current.weekEnd, active.current.totalWorkSets], ["2025-12-29", "2025-12-31", 2]);
  assert.deepEqual([active.previous.weekStart, active.previous.weekEnd, active.previous.totalWorkSets], ["2025-12-22", "2025-12-24", 2]);
  const complete = summarize(records, "2025-12-29", lookup, { throughDate: "2026-01-13" });
  assert.deepEqual([complete.current.weekEnd, complete.current.totalWorkSets], ["2026-01-04", 5]);
  assert.deepEqual([complete.previous.weekEnd, complete.previous.totalWorkSets], ["2025-12-28", 4]);
  assert.deepEqual(summarize(records, "2025-12-29", lookup), complete);
});

test("empty and warm-up-only weeks reflect different observations without inventing muscles", () => {
  const records = {
    "2026-03-10": { notes: "Private note", strength: true },
    "2026-03-16": { workouts: { monday: { row: [warmUp] } } }
  };
  const lookup = () => { throw new Error("Unneeded lookup"); };
  const { current, previous } = summarize(records, "2026-03-16", lookup);
  assert.equal(previous.totalWorkSets, null);
  assert.equal(current.totalWorkSets, 0);
  for (const week of [current, previous]) {
    assert.equal(week.coverage, null);
    assert.equal(week.classifiedSets, 0);
    assert.equal(week.unclassifiedSets, 0);
    assert.deepEqual(week.byMuscle, []);
    assert.deepEqual(week.unclassifiedExercises, []);
  }
  const unclassified = summarize({ "2026-03-16": { workouts: { monday: { row: [work] } } } }, "2026-03-16", () => undefined);
  assert.equal(unclassified.current.coverage, 0);
});

const comparisonRecords = {
  "2026-03-08": { workouts: { sunday: { "push-up": [work, work] } } },
  "2026-03-16": { proteinMeals: 2, strength: true },
  "2026-03-29": { workouts: { sunday: { bench: [warmUp, work, work, work] } } },
  "2026-03-30": { workouts: { monday: { "push-up": [warmUp] } } },
  "2026-04-05": { workouts: { sunday: { "push-up": [work, work] } } },
  "2026-04-06": { workouts: { monday: { "push-up": [work] } } },
  "2026-04-09": { workouts: { thursday: { bench: [work, work] } } },
  "2026-04-13": { workouts: { monday: { bench: [work] } } }
};
const exercise = (id) => ({ id, name: id === "bench" ? "Bench press" : "Push-up", primaryMuscles: ["chest"] });
const throughDate = "2026-04-08";

test("two non-adjacent completed weeks use their full dates and preserve separate workout observations", () => {
  const unchanged = structuredClone(comparisonRecords);
  const options = { throughDate, comparisonWeek: "2026-03-02" };
  const { current, comparison } = model.compare(comparisonRecords, "2026-03-23", exercise, options);
  assert.deepEqual([current.weekEnd, current.totalWorkSets, comparison.weekEnd, comparison.totalWorkSets],
    ["2026-03-29", 3, "2026-03-08", 2]);
  assert.deepEqual(Array.from(model.completedComparisonWeeks(comparisonRecords, "2026-03-23", throughDate)),
    ["2026-03-30", "2026-03-02"]);
  assert.equal(model.compare(comparisonRecords, "2026-03-23", exercise, { throughDate }).comparison.totalWorkSets, null);
  for (const comparisonWeek of ["2026-03-02", "2026-04-13"]) {
    const active = model.compare(comparisonRecords, "2026-04-06", exercise, { throughDate, comparisonWeek });
    assert.deepEqual([active.current.weekEnd, active.current.totalWorkSets, active.comparison.weekEnd, active.comparison.totalWorkSets],
      ["2026-04-08", 1, "2026-04-01", 0]);
  }
  assert.deepEqual(comparisonRecords, unchanged);
});

test("the muscle comparison picker changes the visible totals and exercise breakdown without leaving Progress", () => {
  class Element {
    constructor(tag) { this.tag = tag; this.children = []; this.attributes = new Map(); this.textContent = ""; }
    append(...children) { for (const child of children) child.parent = this; this.children.push(...children); }
    add(option) { this.append(option); }
    replaceChildren(...children) { this.children = []; this.append(...children); }
    replaceWith(replacement) {
      replacement.parent = this.parent;
      this.parent.children[this.parent.children.indexOf(this)] = replacement;
    }
    setAttribute(key, value) { this.attributes.set(key, value); }
    addEventListener(_type, listener) { this.listener = listener; }
    focus() { document.activeElement = this; }
    find(predicate) { return predicate(this) ? this : this.children.map(node => node.find(predicate)).find(Boolean); }
  }
  const root = new Element("main");
  const document = { createElement: (tag) => new Element(tag), getElementById: (id) => root.find((node) => node.id === id) };
  const window = { FitnessLog: { ...core, today: () => throughDate }, FitnessProgressMuscles: model,
    FitnessPreferences: { muscleSetTargets: () => ({}) }, FitnessLibrary: { getExercise: exercise } };
  function Option(textContent, value) { return Object.assign(new Element("option"), { textContent, value }); }
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../../app/progress-training.js"), "utf8"), { window, document, Option });
  const render = (week) => root.replaceChildren(window.FitnessTrainingProgress.renderMuscles(comparisonRecords, week));
  const picker = () => document.getElementById("muscle-comparison-week");
  const chest = () => document.getElementById("muscle-row-chest").attributes.get("aria-label");
  const unchanged = structuredClone(comparisonRecords);
  render("2026-03-23");
  assert.equal(picker().parent.textContent, "Compare with");
  assert.deepEqual(picker().children.map(option => option.value), ["", "2026-03-30", "2026-03-02"]);
  assert.equal(chest(), "Chest, selected week 3 sets, previous week no logged sets");
  picker().value = "2026-03-02";
  picker().listener();
  assert.equal(document.activeElement, picker());
  assert.equal(chest(), "Chest, selected week 3 sets, comparison week 2 sets");
  const breakdown = document.getElementById("muscle-exercise-detail").find(node => node.tag === "tbody");
  assert.deepEqual(breakdown.children.map(row => row.children.map(cell => cell.textContent)),
    [["Bench press", "3", "0"], ["Push-up", "0", "2"]]);
  render("2026-04-06");
  assert.equal(picker(), undefined);
  assert.equal(chest(), "Chest, selected week 1 set, previous week 0 sets");
  render("2026-03-23");
  assert.equal(picker().value, "2026-03-02");
  picker().value = "";
  picker().listener();
  assert.equal(chest(), "Chest, selected week 3 sets, previous week no logged sets");
  assert.deepEqual(comparisonRecords, unchanged);
});
