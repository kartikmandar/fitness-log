"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const app = join(__dirname, "../../app");
const context = vm.createContext({ window: {}, document: { addEventListener() {}, getElementById: () => null } });
for (const file of ["library.js", "workouts.js", "starter-plans.js"]) {
  vm.runInContext(readFileSync(join(app, file), "utf8"), context, { filename: file });
}
const { applyToDraft } = context.window.FitnessStarters;
const { makePlanExport, parsePlanImport } = context.window.FitnessLibrary;
const plain = (value) => JSON.parse(JSON.stringify(value));
const split = "bodyweight-bands-ppl";

function draft() {
  return {
    revision: 3,
    routines: [{ id: "saved", name: "Saved routine", exercises: [{ exerciseId: "floor-push-up", sets: 3, reps: 12 }] }],
    schedule: { monday: "saved", sunday: "saved" },
    dateOverrides: { "2026-03-19": null },
    activeProgram: { programId: "program-1", startDate: "2026-05-04" },
    programs: [{ id: "program-1", name: "Existing program", weeks: [{ tuesday: "saved" }] }],
    rotation: { id: "rotation-1", startDate: "2026-03-02", routineIds: ["saved"] },
    customExercises: [{ id: "custom-1", name: "My press", equipmentGroup: "bodyweight", difficulty: "intermediate" }]
  };
}

function ids() {
  let count = 0;
  return (prefix) => `${prefix}-${++count}`;
}

function starterAssignment(plan, templateId = "bodyweight") {
  function node(tag) {
    const attributes = new Map();
    const events = new Map();
    return {
      tag, value: "", children: [],
      append(...items) { this.children.push(...items); },
      add(option) { this.children.push(option); this.value ||= option.value; },
      replaceChildren(...items) { this.children = items; },
      addEventListener(type, handler) { events.set(type, handler); },
      change() { events.get("change")(); },
      getAttribute(name) { return attributes.get(name) ?? null; },
      setAttribute(name, value) { attributes.set(name, value); },
      removeAttribute(name) { attributes.delete(name); }
    };
  }
  class TestDate extends Date {
    constructor(...args) { super(...(args.length ? args : ["2026-03-16T13:00:00Z"])); }
  }
  const window = { FitnessLibrary: context.window.FitnessLibrary };
  const environment = vm.createContext({ window, Date: TestDate, document: { createElement: node },
    Option: function Option(text, value) { Object.assign(this, { text, value }); } });
  for (const file of ["core.js", "starter-plans.js"]) {
    vm.runInContext(readFileSync(join(app, file), "utf8"), environment, { filename: file });
  }
  const parent = node("main");
  window.FitnessStarters.mount(parent, { draft: plan });
  function find(root, match) {
    return match(root) ? root : root.children?.map((child) => find(child, match)).find(Boolean);
  }
  const picker = find(parent, ({ id }) => id === "starter-template");
  picker.value = templateId;
  picker.change();
  const label = find(parent, ({ className }) => className?.includes("starter-schedule"));
  return { label, note: find(parent, ({ id }) => id === "starter-schedule-priority") };
}

test("all starters use valid rep-based entries from the built-in exercises or pinned catalog", () => {
  const { exercises } = JSON.parse(readFileSync(join(app, "data/catalog.json"), "utf8"));
  const byId = new Map(exercises.map((item) => [item.id, item]));
  for (const { id, equipmentGroup, equipment } of context.window.WorkoutPlan.demoExercises) {
    byId.set(id, { equipment_group: equipmentGroup, tracking_type: "bodyweight_reps", equipment });
  }
  const allowedGroups = {
    bodyweight: ["bodyweight"],
    "minimal-equipment": ["bodyweight", "minimal_equipment"],
    "full-gym": ["full_gym"],
    [split]: ["bodyweight", "minimal_equipment"]
  };
  for (const [template, equipment] of Object.entries(allowedGroups)) {
    const empty = { routines: [], schedule: {}, customExercises: [] };
    const { plan } = applyToDraft(empty, template, { randomId: ids() });
    assert.deepEqual(plain(plan.routines.map(({ exercises }) => exercises.length)), template === split ? [3, 4, 5] : [5, 5]);
    for (const { exercises } of plan.routines) {
      assert.equal(new Set(exercises.map(({ exerciseId }) => exerciseId)).size, exercises.length);
      for (const { exerciseId, sets, reps } of exercises) {
        const exercise = byId.get(exerciseId);
        assert.ok(exercise, exerciseId);
        assert.ok(equipment.includes(exercise.equipment_group), exerciseId);
        assert.match(exercise.tracking_type, /^(bodyweight|weight)_reps$/, exerciseId);
        assert.equal(sets, 2);
        assert.ok(reps >= 6 && reps <= 10, exerciseId);
        if (template === "minimal-equipment") {
          assert.ok(exercise.equipment.every((item) => ["dumbbell", "bodyweight", "mat"].includes(item)), exerciseId);
        }
        if (template === split) {
          assert.ok(exercise.equipment.every((item) => ["bodyweight", "mat", "resistance_band", "band_anchor"].includes(item)),
            exerciseId);
        }
      }
    }
    assert.deepEqual(plain(parsePlanImport(makePlanExport(plan)).routines), plain(plan.routines));
  }
});

test("the three routines pair strength with a different demonstrated core exercise each day", () => {
  const { plan } = applyToDraft({ routines: [], schedule: {}, customExercises: [] }, split, { randomId: ids() });
  const expected = [
    ["Push", "arms-down-dead-bug", "floor-push-up"],
    ["Pull", "short-curl-up", "single-arm-band-row"],
    ["Legs", "oedb-1572", "oedb-1312"]
  ];
  plan.routines.forEach(({ name, exercises }, index) => {
    const [title, core, strength] = expected[index];
    assert.equal(name, title);
    assert.equal(exercises[0].exerciseId, strength);
    assert.equal(exercises.at(-1).exerciseId, core);
    assert.equal(context.window.WorkoutPlan.hasDetailedDemo(core), true);
    assert.equal(context.window.WorkoutPlan.hasDetailedDemo(strength), true);
  });
});

test("the bodyweight starter and stale catalog copies use the same reverse-lunge demonstration", () => {
  const { plan } = applyToDraft(draft(), "bodyweight", { randomId: ids() });
  const current = "oedb-1102";
  assert.ok(plan.routines[2].exercises.some(({ exerciseId }) => exerciseId === current));
  assert.equal(context.window.WorkoutPlan.catalogDemoId("oedb-999"), current);
  assert.equal(context.window.WorkoutPlan.catalogDemoId(current), current);
});

test("both minimal-equipment workouts have detailed demonstrations for all five exercises", () => {
  const { plan } = applyToDraft({ routines: [], schedule: {}, customExercises: [] }, "minimal-equipment", {
    randomId: ids()
  });
  for (const [index, title, id] of [[0, "Minimal equipment A", "oedb-1652"], [1, "Minimal equipment B", "oedb-348"]]) {
    const workout = plan.routines[index];
    assert.equal(workout.name, title);
    assert.equal(workout.exercises.length, 5);
    assert.ok(workout.exercises.some(({ exerciseId }) => exerciseId === id));
    assert.equal(context.window.WorkoutPlan.catalogDemoId(id), id);
    assert.ok(workout.exercises.every(({ exerciseId }) => context.window.WorkoutPlan.hasDetailedDemo(exerciseId)));
  }
  const { exercises } = JSON.parse(readFileSync(join(app, "data/catalog.json"), "utf8"));
  const raise = exercises.find(({ id }) => id === "oedb-348");
  assert.equal(raise.name, "Dumbbell Lateral Raise");
  assert.equal(raise.tracking_type, "weight_reps");
  assert.equal(raise.load_mode, "external");
  assert.equal(raise.laterality, "bilateral");
});

test("both full-gym workouts use the detailed bilateral chest press under the original exercise ID", () => {
  const { plan } = applyToDraft({ routines: [], schedule: {}, customExercises: [] }, "full-gym", { randomId: ids() });
  const chestPress = "oedb-129";
  for (const [index, title] of [[0, "Full gym A"], [1, "Full gym B"]]) {
    const workout = plan.routines[index];
    assert.equal(workout.name, title);
    assert.ok(workout.exercises.some(({ exerciseId }) => exerciseId === chestPress));
  }
  assert.equal(context.window.WorkoutPlan.catalogDemoId(chestPress), chestPress);
  assert.equal(context.window.WorkoutPlan.hasDetailedDemo(chestPress), true);
  const { exercises } = JSON.parse(readFileSync(join(app, "data/catalog.json"), "utf8"));
  const exercise = exercises.find(({ id }) => id === chestPress);
  assert.equal(exercise.name, "Chest Press");
  assert.equal(exercise.equipment_group, "full_gym");
  assert.equal(exercise.tracking_type, "weight_reps");
  assert.equal(exercise.load_mode, "external");
  assert.equal(exercise.laterality, "bilateral");
});

test("Full gym B uses the detailed seated cable Lat Pulldown under the original exercise ID", () => {
  const { plan } = applyToDraft({ routines: [], schedule: {}, customExercises: [] }, "full-gym", { randomId: ids() });
  const latPulldown = "openbody-lat-pulldown-cable-e54b244975";
  const workout = plan.routines.find(({ name }) => name === "Full gym B");
  assert.deepEqual({ ...workout.exercises.find(({ exerciseId }) => exerciseId === latPulldown) }, {
    exerciseId: latPulldown, sets: 2, reps: 8,
  });
  assert.equal(context.window.WorkoutPlan.catalogDemoId(latPulldown), latPulldown);
  assert.equal(context.window.WorkoutPlan.hasDetailedDemo(latPulldown), true);
  const { exercises } = JSON.parse(readFileSync(join(app, "data/catalog.json"), "utf8"));
  const exercise = exercises.find(({ id }) => id === latPulldown);
  assert.equal(exercise.name, "Lat Pulldown");
  assert.equal(exercise.equipment_group, "full_gym");
  assert.equal(exercise.movement_pattern, "vertical_pull");
  assert.equal(exercise.tracking_type, "weight_reps");
  assert.equal(exercise.load_mode, "external");
  assert.equal(exercise.laterality, "bilateral");
});

test("Full gym B has detailed demos for all five exercises and keeps bilateral Standing Calf Raises", () => {
  const { plan } = applyToDraft({ routines: [], schedule: {}, customExercises: [] }, "full-gym", { randomId: ids() });
  const machineCalfRaise = "oedb-622";
  const workout = plan.routines.find(({ name }) => name === "Full gym B");
  assert.equal(workout.exercises.length, 5);
  assert.ok(workout.exercises.every(({ exerciseId }) => context.window.WorkoutPlan.hasDetailedDemo(exerciseId)));
  assert.deepEqual({ ...workout.exercises.find(({ exerciseId }) => exerciseId === machineCalfRaise) }, {
    exerciseId: machineCalfRaise, sets: 2, reps: 10,
  });
  assert.equal(context.window.WorkoutPlan.catalogDemoId(machineCalfRaise), machineCalfRaise);
  assert.equal(context.window.WorkoutPlan.hasDetailedDemo(machineCalfRaise), true);
  const { exercises } = JSON.parse(readFileSync(join(app, "data/catalog.json"), "utf8"));
  const exercise = exercises.find(({ id }) => id === machineCalfRaise);
  assert.equal(exercise.name, "Standing Calf Raises");
  assert.equal(exercise.equipment_group, "full_gym");
  assert.equal(exercise.movement_pattern, "plantar_flexion");
  assert.equal(exercise.tracking_type, "weight_reps");
  assert.equal(exercise.load_mode, "external");
  assert.equal(exercise.laterality, "bilateral");
});

test("Full gym A keeps its bilateral Leg Press prescription with a detailed demo", () => {
  const { plan } = applyToDraft({ routines: [], schedule: {}, customExercises: [] }, "full-gym", { randomId: ids() });
  const legPress = "oedb-371";
  const workout = plan.routines.find(({ name }) => name === "Full gym A");
  assert.deepEqual({ ...workout.exercises.find(({ exerciseId }) => exerciseId === legPress) }, {
    exerciseId: legPress, sets: 2, reps: 8,
  });
  assert.equal(context.window.WorkoutPlan.catalogDemoId(legPress), legPress);
  assert.equal(context.window.WorkoutPlan.hasDetailedDemo(legPress), true);
  const { exercises } = JSON.parse(readFileSync(join(app, "data/catalog.json"), "utf8"));
  const exercise = exercises.find(({ id }) => id === legPress);
  assert.equal(exercise.name, "Leg Press");
  assert.equal(exercise.equipment_group, "full_gym");
  assert.equal(exercise.movement_pattern, "squat");
  assert.equal(exercise.tracking_type, "weight_reps");
  assert.equal(exercise.load_mode, "external");
  assert.equal(exercise.laterality, "bilateral");
});

test("full gym starters keep the seated leg curl and leg extension prescriptions with detailed demos", () => {
  const { plan } = applyToDraft({ routines: [], schedule: {}, customExercises: [] }, "full-gym", { randomId: ids() });
  const { exercises } = JSON.parse(readFileSync(join(app, "data/catalog.json"), "utf8"));
  for (const [workoutName, id, label, pattern] of [
    ["Full gym A", "oedb-2495", "Seated Leg Curl Machine", "knee_flexion"],
    ["Full gym B", "oedb-369", "Leg Extension", "knee_extension"]
  ]) {
    const workout = plan.routines.find(({ name }) => name === workoutName);
    assert.deepEqual({ ...workout.exercises.find(({ exerciseId }) => exerciseId === id) }, { exerciseId: id, sets: 2, reps: 8 });
    assert.equal(context.window.WorkoutPlan.catalogDemoId(id), id);
    assert.equal(context.window.WorkoutPlan.hasDetailedDemo(id), true);
    const exercise = exercises.find(({ id: exerciseId }) => exerciseId === id);
    assert.equal(exercise.name, label);
    assert.equal(exercise.equipment_group, "full_gym");
    assert.equal(exercise.movement_pattern, pattern);
    assert.equal(exercise.tracking_type, "weight_reps");
    assert.equal(exercise.load_mode, "external");
    assert.equal(exercise.laterality, "bilateral");
  }
});

test("Full gym A has detailed demos for all five exercises and keeps cable Pallof Press side tracking", () => {
  const { plan } = applyToDraft({ routines: [], schedule: {}, customExercises: [] }, "full-gym", { randomId: ids() });
  const workout = plan.routines.find(({ name }) => name === "Full gym A");
  const pallofPress = "oedb-1194";
  assert.equal(workout.exercises.length, 5);
  assert.ok(workout.exercises.every(({ exerciseId }) => context.window.WorkoutPlan.hasDetailedDemo(exerciseId)));
  assert.deepEqual({ ...workout.exercises.find(({ exerciseId }) => exerciseId === pallofPress) }, {
    exerciseId: pallofPress, sets: 2, reps: 8,
  });
  assert.equal(context.window.WorkoutPlan.catalogDemoId(pallofPress), pallofPress);
  const { exercises } = JSON.parse(readFileSync(join(app, "data/catalog.json"), "utf8"));
  const exercise = exercises.find(({ id }) => id === pallofPress);
  assert.equal(exercise.name, "Cable Pallof Press");
  assert.equal(exercise.equipment_group, "full_gym");
  assert.equal(exercise.movement_pattern, "anti_rotation");
  assert.equal(exercise.tracking_type, "weight_reps");
  assert.equal(exercise.load_mode, "external");
  assert.equal(exercise.laterality, "unilateral");
});

test("Full gym B keeps its Machine Back Extension prescription with a detailed demo", () => {
  const { plan } = applyToDraft({ routines: [], schedule: {}, customExercises: [] }, "full-gym", { randomId: ids() });
  const workout = plan.routines.find(({ name }) => name === "Full gym B");
  const id = "oedb-1143";
  assert.deepEqual({ ...workout.exercises.find(({ exerciseId }) => exerciseId === id) }, { exerciseId: id, sets: 2, reps: 8 });
  assert.equal(context.window.WorkoutPlan.catalogDemoId(id), id);
  assert.equal(context.window.WorkoutPlan.hasDetailedDemo(id), true);
  const { exercises } = JSON.parse(readFileSync(join(app, "data/catalog.json"), "utf8"));
  const exercise = exercises.find(({ id: exerciseId }) => exerciseId === id);
  assert.equal(exercise.name, "Machine Back Extension");
  assert.equal(exercise.equipment_group, "full_gym");
  assert.equal(exercise.movement_pattern, "spinal_extension");
  assert.equal(exercise.tracking_type, "weight_reps");
  assert.equal(exercise.load_mode, "external");
  assert.equal(exercise.laterality, "bilateral");
  assert.ok(exercise.source_aliases.some(({ id: sourceId }) => sourceId === "back-extension.hyperextension-bench"));
});

test("scheduling is opt-in and fills only empty suggested weekdays", () => {
  const existing = draft();
  const original = structuredClone(existing);
  const plainDraft = applyToDraft(existing, "bodyweight", { randomId: ids() });
  assert.equal(plainDraft.firstId, "routine-1");
  assert.deepEqual(plain(plainDraft.plan.schedule), original.schedule);
  const withSchedule = applyToDraft(existing, "bodyweight", { randomId: ids(), assignDays: true });
  assert.deepEqual(plain(withSchedule.plan.schedule), { ...original.schedule, thursday: "routine-2" });
  assert.deepEqual(existing, original);
  const { routines, schedule, ...other } = withSchedule.plan;
  assert.deepEqual({ ...other, routines: [routines[0]], schedule: original.schedule }, original);

  const blank = { ...existing, schedule: {} };
  const fromScratch = applyToDraft(blank, "full-gym", { assignDays: true, randomId: ids() });
  assert.deepEqual(plain(fromScratch.plan.schedule), { monday: "routine-1", thursday: "routine-2" });
});

test("the split does not shift a routine to another weekday when its suggested day is occupied", () => {
  const existing = { ...draft(), schedule: { wednesday: "saved", thursday: "saved" } };
  const original = structuredClone(existing);
  const { plan: unscheduled } = applyToDraft(existing, split, { randomId: ids() });
  assert.deepEqual(plain(unscheduled.schedule), original.schedule);
  const { plan: partlyScheduled } = applyToDraft(existing, split, { assignDays: true, randomId: ids() });
  assert.deepEqual(plain(partlyScheduled.schedule), { ...original.schedule, monday: "routine-1", friday: "routine-3" });
  assert.equal(partlyScheduled.routines[2].name, "Pull");
  assert.deepEqual(existing, original);
  assert.deepEqual(plain(partlyScheduled.dateOverrides), original.dateOverrides);
  assert.deepEqual(plain(partlyScheduled.programs), original.programs);
  assert.deepEqual(plain(partlyScheduled.rotation), original.rotation);

  const { plan: allFree } = applyToDraft({ ...existing, schedule: {} }, split, { assignDays: true, randomId: ids() });
  assert.deepEqual(plain(allFree.schedule), { monday: "routine-1", wednesday: "routine-2", friday: "routine-3" });
  const busy = { ...allFree, schedule: { monday: "saved", wednesday: "saved", friday: "saved" } };
  assert.deepEqual(plain(applyToDraft(busy, split, { assignDays: true, randomId: ids() }).plan.schedule), busy.schedule);
});

test("starter weekdays explain Workouts priority only for available assignments and applicable schedules", () => {
  const initial = starterAssignment({ routines: [], schedule: {}, customExercises: [] });
  assert.equal(initial.label.children[1].textContent, "Add A on Monday and B on Thursday to the weekly schedule");
  assert.equal(initial.label.children[0].checked, false);
  assert.equal(initial.label.children[0].getAttribute("aria-describedby"), null);
  assert.equal(initial.note.hidden, true);

  const existing = { ...draft(), schedule: {}, dateOverrides: { "2026-03-20": null } };
  const overlapping = starterAssignment(existing, split);
  assert.equal(overlapping.label.children[1].textContent,
    "Add Push on Monday, Pull on Wednesday, and Legs on Friday to the weekly schedule");
  assert.equal(overlapping.note.hidden, false);
  assert.match(overlapping.note.textContent, /Workouts gives priority to date changes, the scheduled training program, and the training rotation/);
  assert.equal(overlapping.label.children[0].getAttribute("aria-describedby"), overlapping.note.id);

  const finishedProgram = { ...existing.activeProgram, startDate: "2026-03-02" };
  const finished = starterAssignment({ ...existing, activeProgram: finishedProgram, rotation: null,
    dateOverrides: { "2026-03-13": null, "2026-03-19": null } }, split);
  assert.equal(finished.note.hidden, true);
  assert.equal(finished.label.children[0].getAttribute("aria-describedby"), null);

  const active = starterAssignment({ ...existing, activeProgram: { ...finishedProgram, startDate: "2026-03-16" },
    rotation: null, dateOverrides: {} }, split);
  assert.match(active.note.textContent, /Workouts gives priority to the scheduled training program/);

  const busy = starterAssignment({ ...existing, schedule: { monday: "saved", wednesday: "saved", friday: "saved" } }, split);
  assert.equal(busy.label.hidden, true);
  assert.equal(busy.note.hidden, true);
});

test("copies can be edited independently and an over-cap addition leaves the draft intact", () => {
  const randomId = ids();
  const first = applyToDraft(draft(), "bodyweight", { randomId }).plan;
  first.routines[1].exercises[0].reps = 15;
  const { plan, firstId } = applyToDraft(first, "bodyweight", { randomId });
  assert.equal(firstId, "routine-3");
  assert.equal(plan.routines[1].exercises[0].reps, 15);
  assert.equal(plan.routines[3].exercises[0].reps, 8);
  assert.deepEqual(plain(plan.routines.slice(1).map(({ name }) => name)),
    ["Bodyweight A", "Bodyweight B", "Bodyweight A (2)", "Bodyweight B (2)"]);

  const full = { ...draft(), routines: new Array(199).fill({ name: "Saved routine" }) };
  assert.throws(() => applyToDraft(full, "bodyweight", { assignDays: true, randomId }), /Free two routine slots/);
  assert.equal(full.routines.length, 199);
  assert.deepEqual(full.schedule, draft().schedule);
});

test("the split needs three available slots and uses independent names for duplicates", () => {
  const existing = { ...draft(), routines: [{ name: " pUSh " }, { name: "Pull" }, { name: "Legs" }] };
  const { plan } = applyToDraft(existing, split, { randomId: ids() });
  assert.deepEqual(plain(plan.routines.slice(3).map(({ name }) => name)), ["Push (2)", "Pull (2)", "Legs (2)"]);

  const almostFull = { ...draft(), routines: Array.from({ length: 197 }, (_, index) => ({ name: `Saved ${index}` })) };
  assert.equal(applyToDraft(almostFull, split, { randomId: ids() }).plan.routines.length, 200);
  const twoSlots = { ...almostFull, routines: [...almostFull.routines, { name: "Extra routine" }] };
  assert.throws(() => applyToDraft(twoSlots, split, { assignDays: true, randomId: ids() }), /Free three routine slots/);
  assert.equal(twoSlots.routines.length, 198);
  assert.deepEqual(twoSlots.schedule, draft().schedule);
  assert.equal(applyToDraft(twoSlots, "minimal-equipment", { randomId: ids() }).plan.routines.length, 200);
});
