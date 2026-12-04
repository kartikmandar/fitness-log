"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "..", "..", "app", "equipment-profiles.js"), "utf8");
const context = { window: { addEventListener() {} }, document: { getElementById() { return null; } } };
vm.runInNewContext(source, context);
const { supports } = context.window.FitnessEquipmentProfiles;

test("a kickboard drill requires a pool and the distinct kickboard tag", () => {
  const { exercises } = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "..", "app", "data", "catalog.json"), "utf8"));
  const exercise = exercises.find(({ id }) => id === "openbody-swim-kick-kickboard-dbd1aeb947");
  const candidate = { equipmentGroup: exercise.equipment_group, equipment: exercise.equipment };
  assert.equal(supports(candidate, { equipment: ["pool"] }), false);
  assert.equal(supports(candidate, { equipment: ["kickboard"] }), false);
  assert.equal(supports(candidate, { equipment: ["kickboard", "pool"] }), true);
});

test("reviewed exercises require their actual portable supports", () => {
  const { exercises } = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "..", "app", "data", "catalog.json"), "utf8"));
  const testCases = [
    ["openbody-posterior-tibialis-stretch", ["stretch_strap"]],
    ["openbody-pull-through-band-07fe3d9a43", ["band_anchor", "resistance_band"]],
    ["fitnesslog-kneeling-band-lat-pulldown", ["band_anchor", "resistance_band"]],
    ["oedb-2494", ["band_anchor", "resistance_band"]],
  ];
  for (const [id, gear] of testCases) {
    const exercise = exercises.find((entry) => entry.id === id);
    const candidate = { equipmentGroup: exercise.equipment_group, equipment: exercise.equipment };
    assert.equal(supports(candidate, { equipment: ["resistance_band"] }), false);
    assert.equal(supports(candidate, { equipment: ["band_anchor"] }), false);
    assert.equal(supports(candidate, { equipment: gear }), true);
  }
});

test("the reviewed cardio and seated raise require their specific equipment", () => {
  const { exercises } = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "..", "app", "data", "catalog.json"), "utf8"));
  const setups = [
    ["openbody-air-bike", ["air_bike"], ["machine", "cardio_machine"]],
    ["openbody-run-deep-water-a9e8b0daab", ["pool"], []],
    ["openbody-swim-kick", ["pool"], ["kickboard"]],
    ["openbody-reverse-fly-dumbbell-seated-d3faedead5", ["dumbbell", "flat_bench"], ["dumbbell"]]
  ];
  for (const [id, complete, incomplete] of setups) {
    const exercise = exercises.find((entry) => entry.id === id);
    const candidate = { equipmentGroup: exercise.equipment_group, equipment: exercise.equipment };
    assert.equal(supports(candidate, { equipment: complete }), true, id);
    assert.equal(supports(candidate, { equipment: incomplete }), false, id);
  }
});

test("equipment availability requires every concrete item", () => {
  const press = { equipmentGroup: "minimal_equipment", equipment: ["dumbbell", "flat_bench"] };
  assert.equal(supports(press, { equipment: ["dumbbell"] }), false);
  assert.equal(supports(press, { equipment: ["flat_bench", "dumbbell", "resistance_band"] }), true);
  const row = { equipmentGroup: "minimal_equipment", equipment: ["resistance_band", "band_anchor"] };
  assert.equal(supports(row, { equipment: ["resistance_band", "cable"] }), false);
  assert.equal(supports(row, { equipment: ["band_anchor", "resistance_band"] }), true);
});

test("the low-platform and chair step-ups require their own supports", () => {
  const { exercises } = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "..", "app", "data", "catalog.json"), "utf8"));
  const equipmentFor = (id) => {
    const exercise = exercises.find((entry) => entry.id === id);
    return { equipmentGroup: exercise.equipment_group, equipment: exercise.equipment };
  };
  const low = equipmentFor("fitnesslog-low-platform-step-up");
  const chair = equipmentFor("oedb-981");
  assert.equal(supports(low, { equipment: [] }), false);
  assert.equal(supports(low, { equipment: ["chair"] }), false);
  assert.equal(supports(low, { equipment: ["platform"] }), true);
  assert.equal(supports(chair, { equipment: ["platform"] }), false);
  assert.equal(supports(chair, { equipment: ["chair"] }), true);
});

test("implicit bodyweight leaves explicit supports in force and uncertain gear stays out", () => {
  const noGear = { equipment: [] };
  assert.equal(supports({ equipmentGroup: "bodyweight", equipment: ["bodyweight"] }, noGear), true);
  assert.equal(supports({ equipmentGroup: "bodyweight" }, noGear), true);
  assert.equal(supports({ equipmentGroup: "bodyweight", equipment: ["bodyweight", "chair"] }, noGear), false);
  assert.equal(supports({ equipmentGroup: "bodyweight", equipment: ["wall"] }, { equipment: ["wall"] }), true);
  assert.equal(supports({ equipmentGroup: "full_gym" }, noGear), false);
  assert.equal(supports({ equipmentGroup: "full_gym", equipment: ["other"] }, { equipment: ["other"] }), false);
  assert.equal(supports({ equipmentGroup: "bodyweight", archived: true }, noGear), false);
  assert.equal(supports({ equipmentGroup: "full_gym" }, undefined), true);
});

test("a fully equipped profile finds at least 2,000 rated entries", () => {
  const { exercises } = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "..", "app", "data", "catalog.json"), "utf8"));
  // The equipment profile server tests verify that it accepts every concrete catalog tag.
  const equipment = [...new Set(exercises.flatMap((row) => row.equipment))]
    .filter((tag) => tag !== "bodyweight" && tag !== "other");
  const selected = exercises.filter((entry) => {
    const level = ["beginner", "intermediate", "advanced"].includes(entry.difficulty);
    return level && supports({ equipmentGroup: entry.equipment_group, equipment: entry.equipment }, { equipment });
  });
  assert.ok(selected.length >= 2000, `Combined profile and rating count was ${selected.length}`);
  assert.equal(new Set(selected.map(({ id }) => id)).size, selected.length);
});

test("reviewed exact variants require the verified portable or specialist gear", () => {
  const { exercises } = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "..", "app", "data", "catalog.json"), "utf8"));
  const requirements = [
    ["oedb-279", ["hand_gripper"]],
    ["oedb-623", ["wrist_roller"]],
    ["oedb-1092", ["punching_bag"]],
    ["oedb-1575", ["dowel"]],
    ["openbody-lateral-raise-dumbbell-incli-771b3cc033", ["dumbbell", "incline_bench"]],
    ["openbody-row-barbell-cambered-7bd8c9b730", ["cambered_barbell", "flat_bench"]],
    ["fitnesslog-chair-knee-extension", ["chair"]],
    ["fitnesslog-chair-single-arm-band-diagonal", ["band_anchor", "chair", "resistance_band"]],
    ["fitnesslog-self-resisted-wrist-extension-hold", ["stable_support"]],
    ["fitnesslog-dumbbell-wrist-radial-deviation", ["dumbbell", "stable_support"]],
  ];
  for (const [id, equipment] of requirements) {
    const exercise = exercises.find((entry) => entry.id === id);
    const candidate = { equipmentGroup: exercise.equipment_group, equipment: exercise.equipment };
    assert.equal(supports(candidate, { equipment }), true, id);
    assert.equal(supports(candidate, { equipment: equipment.slice(1).concat(["barbell", "ez_bar"]) }), false, id);
  }
});
