"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const app = join(__dirname, "../../app");
const context = vm.createContext({ window: {}, document: { addEventListener() {}, getElementById: () => null } });
for (const file of ["library.js", "workouts.js", "progress-muscles.js"]) {
  vm.runInContext(readFileSync(join(app, file), "utf8"), context, { filename: file });
}
const { WorkoutPlan, FitnessLibrary } = context.window;
const exercises = new Map(WorkoutPlan.demoExercises.map((exercise) => [exercise.id, exercise]));
const tags = (id) => Array.from(exercises.get(id).primaryMuscles);

test("server muscle analytics matches browser defaults and all pinned primary tags", () => {
  const { groups, aliasesByGroup, seedPrimary } = JSON.parse(readFileSync(join(app, "data/muscle-analytics.json"), "utf8"));
  const { muscleGroups, muscleGroup } = context.window.FitnessProgressMuscles;
  assert.deepEqual(groups, Object.keys(muscleGroups));
  const aliases = Object.entries(aliasesByGroup).flatMap(([group, entries]) => entries.map((tag) => [tag, group]));
  assert.equal(new Set(aliases.map(([tag]) => tag)).size, aliases.length);
  const taxonomy = new Map(aliases);
  for (const [tag, group] of aliases) {
    assert(groups.includes(group));
    assert.equal(muscleGroup(tag), group, tag);
  }
  const catalog = JSON.parse(readFileSync(join(app, "data/catalog.json"), "utf8"));
  for (const exercise of catalog.exercises) {
    for (const tag of exercise.muscles?.primary ?? []) {
      assert.equal(muscleGroup(tag), groups.includes(tag) ? tag : taxonomy.get(tag), `${exercise.id}: ${tag}`);
    }
  }
  assert.deepEqual(seedPrimary, Object.fromEntries([...exercises.keys()].map((id) => [id, tags(id)])));
});

test("every owned exercise explicitly records an evidence-backed classification or an empty list", () => {
  assert.equal(WorkoutPlan.demoExercises.length, 20);
  assert.equal(exercises.size, WorkoutPlan.demoExercises.length);
  const missing = [];
  for (const [id, exercise] of exercises) {
    assert(Array.isArray(exercise.primaryMuscles), id);
    assert.equal(new Set(exercise.primaryMuscles).size, exercise.primaryMuscles.length, id);
    if (!exercise.primaryMuscles.length) missing.push(id);
    for (const name of exercise.primaryMuscles) assert.match(name, /^[a-z]+(?:_[a-z]+)*$/);
  }
  assert.deepEqual(missing.sort(), ["knee-warmup-slide", "shoulder-blade-set", "shoulder-internal-rotation-hold"]);
});

test("owned variations carry the targets of the demonstrated movement", () => {
  for (const [exercise, variation, expected] of [
    ["glute-bridge", "glute-bridge-band", ["gluteus_maximus", "hamstrings"]],
    ["hip-hinge", "kickstand-hip-hinge", ["gluteus_maximus", "hamstrings"]],
    ["supported-hip-abduction", "supported-hip-abduction-band", ["gluteus_medius"]],
    ["floor-push-up", "shallow-wall-push-up", ["pectoralis_major", "triceps"]],
    ["single-arm-band-row", "low-band-row", ["latissimus_dorsi", "middle_trapezius", "lower_trapezius"]]
  ]) {
    assert.deepEqual(tags(exercise), expected);
    assert.deepEqual(tags(variation), expected);
  }
  assert.deepEqual(tags("chair-sit-to-stand"), ["quadriceps", "gluteus_maximus"]);
  assert.deepEqual(tags("double-leg-calf-raise"), ["gastrocnemius", "soleus"]);
});

test("abdominal control, short curl-up, and targeted quad activation retain distinct classifications", () => {
  for (const id of ["supine-heel-slide", "supine-march", "arms-down-dead-bug"]) {
    assert.deepEqual(tags(id), ["abdominals"]);
  }
  assert.deepEqual(tags("short-curl-up"), ["rectus_abdominis"]);
  assert.deepEqual(tags("quad-set"), ["quadriceps"]);
  assert.deepEqual(tags("knee-warmup-slide"), []);
});

test("the Library displays owned muscle tags and omits the row when the exercise is unclassified", () => {
  const serializedPlan = FitnessLibrary.makePlanExport({ routines: [], schedule: {}, customExercises: [] });
  FitnessLibrary.loadOfflinePlan(serializedPlan, []);
  const details = (id) => Object.fromEntries(FitnessLibrary.exerciseDetails(FitnessLibrary.getExercise(id)));
  assert.equal(details("floor-push-up")["Primary muscles"], "Pectoralis major, Triceps");
  assert(!Object.hasOwn(details("shoulder-internal-rotation-hold"), "Primary muscles"));
});
