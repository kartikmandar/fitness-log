"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = path.join(__dirname, "..", "..", "app", "library.js");
const context = vm.createContext({ window: {} });
vm.runInContext(fs.readFileSync(script, "utf8"), context, { filename: script });
const { exerciseDetails } = context.window.FitnessLibrary;

test("exercise details present available catalog metadata in readable labels", () => {
  const values = exerciseDetails({
    equipment: ["dumbbell", "adjustable_bench"], equipmentGroup: "minimal_equipment",
    difficulty: "intermediate", primaryMuscles: ["gluteus_maximus", "quadriceps"],
    movementPattern: "single_leg_squat", trackingType: "weight_reps"
  });
  assert.deepEqual(Object.fromEntries(values), {
    "Equipment group": "Minimal equipment",
    Equipment: "Dumbbell, Adjustable bench",
    Difficulty: "Intermediate",
    "Primary muscles": "Gluteus maximus, Quadriceps",
    Movement: "Single leg squat",
    Tracking: "Reps and load"
  });
});

test("unspecified equipment, muscles and generic movement labels stay omitted", () => {
  const values = exerciseDetails({
    equipment: ["bodyweight"], equipmentGroup: "bodyweight", difficulty: "unknown",
    primaryMuscles: [], movementPattern: "other", trackingType: "distance_time"
  });
  assert.deepEqual(Object.fromEntries(values), {
    "Equipment group": "Bodyweight",
    Difficulty: "Unclassified",
    Tracking: "Distance and duration"
  });
});

test("unknown taxonomy values do not create invented labels", () => {
  const values = exerciseDetails({
    equipmentGroup: "__proto__", difficulty: "constructor", trackingType: "valueOf"
  });
  assert.equal(values.length, 0);
});

test("exercise details distinguish the detailed viewer and standard demo from catalog-only entries", () => {
  context.window.WorkoutPlan = { hasDetailedDemo: (id) => id === "floor-push-up" };
  assert.equal(Object.fromEntries(exerciseDetails({ id: "floor-push-up", demo: true }))["Form demo"], "Detailed 3D demo");
  assert.equal(Object.fromEntries(exerciseDetails({ id: "supine-march", demo: true }))["Form demo"], "3D demo");
  assert.equal(Object.fromEntries(exerciseDetails({ id: "oedb-75", catalogDemo: "oedb-75" }))["Form demo"], "Detailed 3D demo");
  assert.equal(Object.fromEntries(exerciseDetails({ id: "oedb-75", custom: true }))["Form demo"], undefined);
  assert.equal(Object.fromEntries(exerciseDetails({ id: "unrelated" }))["Form demo"], undefined);
});
