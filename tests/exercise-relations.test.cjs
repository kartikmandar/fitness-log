"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const app = path.join(__dirname, "../app");
const listing = require("../app/data/catalog.json");
const manifest = require("../app/data/exercise-relations.json");
const source = fs.readFileSync(path.join(app, "exercise-relations.js"), "utf8");

function client(fetch) {
  const context = vm.createContext({ window: { fetch, AbortSignal } });
  vm.runInContext(source, context, { filename: "exercise-relations.js" });
  return context.window.FitnessExerciseRelations;
}

const context = vm.createContext({ window: {}, document: { addEventListener() {}, getElementById: () => null } });
vm.runInContext(fs.readFileSync(path.join(app, "workouts.js"), "utf8"), context, { filename: "workouts.js" });
const knownExercises = new Map([
  ...listing.exercises,
  ...context.window.WorkoutPlan.demoExercises
].map((exercise) => [exercise.id, exercise]));
const relations = client(async () => ({ ok: true, json: async () => manifest }));
const { forExercise } = relations;

test.before(async () => {
  assert.equal(await relations.load(), true);
});

test("links only selectable stable exercise identities, without duplicate choices", () => {
  const { exerciseIds } = relations;
  const ids = new Set(exerciseIds);
  assert.equal(ids.size, exerciseIds.length);
  for (const id of ids) {
    assert.ok(knownExercises.has(id), `${id} must be a selectable catalog entry or built-in exercise`);
    assert.ok(!Object.hasOwn(listing.redirects, id), `${id} must not be a legacy redirect`);
    assert.ok(!Object.hasOwn(listing.retired, id), `${id} must not be archived`);

    const choices = forExercise(id);
    const allChoices = [...choices.easier, ...choices.harder, ...choices.alternatives];
    assert.ok(allChoices.length, `${id} must have at least one choice`);
    assert.equal(new Set(allChoices).size, allChoices.length, `${id} repeated a choice`);
    for (const choice of allChoices) {
      assert.ok(ids.has(choice), `${id} references missing relation ${choice}`);
      assert.notEqual(forExercise(choice), choices, `${id} links to itself or an equivalent identity`);
    }
  }
});

test("makes each edge reciprocal and stops short of implying a circular progression", () => {
  function linkedBack(choices, from) {
    return choices.some((id) => forExercise(id) === forExercise(from));
  }
  const visiting = new Set();
  const visited = new Set();

  function visit(id) {
    assert.ok(!visiting.has(id), `${id} participates in a progression cycle`);
    if (visited.has(id)) return;
    visiting.add(id);
    for (const harder of forExercise(id).harder) visit(harder);
    visiting.delete(id);
    visited.add(id);
  }

  for (const id of relations.exerciseIds) {
    const current = forExercise(id);
    for (const easier of current.easier) assert.ok(linkedBack(forExercise(easier).harder, id));
    for (const harder of current.harder) assert.ok(linkedBack(forExercise(harder).easier, id));
    for (const related of current.alternatives) {
      assert.ok(linkedBack(forExercise(related).alternatives, id));
    }
    visit(id);
  }
});

test("covers the bodyweight and bands starter, with both ends of common progressions", () => {
  for (const id of ["oedb-1312", "oedb-1218", "glute-bridge", "oedb-1215", "oedb-1572", "oedb-1102",
    "floor-push-up", "hip-hinge", "oedb-1083", "arms-down-dead-bug", "oedb-454", "single-arm-band-row",
    "openbody-band-pull-apart", "short-curl-up", "double-leg-calf-raise"]) {
    assert.ok(relations.exerciseIds.includes(id), `${id} is missing from the starter's variation links`);
  }

  assert.deepEqual([...forExercise("oedb-1218").easier], ["oedb-713"]);
  assert.deepEqual([...forExercise("oedb-1218").harder], ["floor-push-up"]);
  assert.deepEqual([...forExercise("oedb-1218").alternatives], ["oedb-1111"]);
  assert.ok(forExercise("oedb-475").easier.includes("openbody-pull-up-band-assisted-3e8addc4e3"));
  assert.ok(forExercise("oedb-475").harder.includes("oedb-1607"));
  assert.ok(forExercise("oedb-475").alternatives.includes("oedb-1696"));
  assert.deepEqual([...forExercise("oedb-2533").harder], ["fitnesslog-negative-pull-up"]);
  assert.deepEqual([...forExercise("fitnesslog-negative-pull-up").harder], ["oedb-475"]);
  assert.equal(knownExercises.get("oedb-2533").tracking_type, "time");
  assert.equal(knownExercises.get("fitnesslog-negative-pull-up").tracking_type, "bodyweight_reps");
  assert.deepEqual([...forExercise("fitnesslog-kneeling-band-lat-pulldown").alternatives], [
    "oedb-475", "openbody-lat-pulldown-cable-e54b244975"
  ]);
});

test("links the selectable ab-wheel progression and excludes legacy IDs", () => {
  const wall = "fitnesslog-kneeling-wall-stop-ab-wheel-rollout";
  assert.deepEqual([...forExercise("oedb-2507").harder], [wall]);
  assert.deepEqual([...forExercise(wall).harder], ["oedb-1573"]);
  assert.deepEqual([...forExercise("oedb-1573").harder], ["fitnesslog-standing-ab-wheel-full-rollout"]);
  assert.equal(forExercise("workoutdb-ab-wheel-kneeling-rollout-2e993470ef"), forExercise("custom-my-movement"));
  assert.equal(forExercise("workoutdb-ab-wheel-wall-rollout-723fdb116f"), forExercise("custom-my-movement"));
});

test("shares equivalent choices without renaming them and returns immutable empty results for unknown IDs", () => {
  assert.equal(forExercise("oedb-1551"), forExercise("floor-push-up"));
  assert.ok(Object.isFrozen(relations.exerciseIds));
  const empty = forExercise("custom-my-movement");
  assert.equal(forExercise("constructor"), empty);
  assert.deepEqual([...empty.easier, ...empty.harder, ...empty.alternatives], []);
  assert.ok(Object.isFrozen(empty));
  assert.ok(Object.isFrozen(forExercise("oedb-475").harder));
});

test("shares a pending catalog request and recovers from missing or incompatible data", async () => {
  let requests = 0;
  const graph = client(async (url, options) => {
    assert.equal(url, "./data/exercise-relations.json");
    assert.equal(options.credentials, "same-origin");
    assert.ok(options.signal instanceof AbortSignal);
    requests += 1;
    if (requests === 1) return { ok: false };
    if (requests === 2) return { ok: true, json: async () => ({ version: 2 }) };
    return { ok: true, json: async () => manifest };
  });
  const first = graph.load();
  assert.equal(graph.load(), first);
  assert.equal(await first, false);
  assert.equal(await graph.load(), false);
  assert.equal(graph.exerciseIds.length, 0);
  assert.equal(graph.forExercise("oedb-475").harder.length, 0);
  assert.equal(await graph.load(), true);
  assert.deepEqual([...graph.forExercise("oedb-1218").harder], ["floor-push-up"]);
  assert.equal(await graph.load(), true);
  assert.equal(requests, 3);
});
