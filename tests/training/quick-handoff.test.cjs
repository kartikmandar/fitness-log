"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

const appDirectory = join(__dirname, "../../app");
const source = readFileSync(join(appDirectory, "app.js"), "utf8");
const day = "2026-12-03";
const slot = "thursday";
const workouts = {
  thursday: {
    "floor-push-up": [{ reps: 7, resistance: "bodyweight", rpe: 8, side: "left" }],
    "rower-interval": [{ durationSeconds: 30, distanceMeters: 150, resistance: "external-load", load: 5, unit: "kg" }]
  },
  monday: { "glute-bridge": [{ reps: 8, resistance: "band-2" }] }
};
const orderedExercises = [
  { exerciseId: "rower-interval", name: "Rower interval" },
  { exerciseId: "floor-push-up", name: "Floor push-up" }
];

function plain(value) {
  return JSON.parse(JSON.stringify(value));
}

function fixture() {
  const elements = new Map(), captures = [], opened = [], statuses = [], repeated = [], confirmations = [], reads = [];
  function element(id) {
    if (!elements.has(id)) elements.set(id, { focus() {}, querySelector: () => null });
    return elements.get(id);
  }
  function rejectWrite() {
    assert.fail("A Quick Workout action must not write to the server.");
  }
  element("workout-session").value = slot;
  const context = vm.createContext({
    window: { FitnessQuickExercisePicker: { open: (options) => opened.push(options) },
      confirm(message) { confirmations.push(message); return context.confirmRemoval; } },
    CSS: { escape: (id) => id },
    FormData: class { *[Symbol.iterator]() {} },
    preferences: { tracking: () => ({}) }, form: { reportValidity: () => true },
    document: {}, saveButton: element("save-entry"), storageLabel: {}, activeView: "daily",
    stagedHealthBaselines: new Map(), originalWorkoutDraftScope: undefined, renderedWorkoutKey: "",
    element, maxQuickExercises: 16, busy: false, storageReady: true, edited: false,
    editingWorkoutDraft: false, activeDay: day, quickWorkout: null,
    original: { workouts: structuredClone(workouts) }, pendingRotation: null, exerciseSwaps: {},
    plan: { day: slot, routine: null }, planReady: true, displayedSets: structuredClone(workouts),
    addedExercises: {}, atCapacity: false, extraExcluded: [], confirmRemoval: true,
    readWorkoutDraft: () => null, pendingSetWrite: () => null,
    request: rejectWrite, writeStore: rejectWrite, fetch: rejectWrite,
    showStatus(message, error) { statuses.push({ message, error }); },
    setEntryStatus(message, error) { statuses.push({ message, error }); },
    setBusy(value) { context.busy = value; },
    acceptStore(snapshot) { context.records = snapshot.records; },
    showDay() {},
    updateEntryActions() {
      context.updateQuickWorkoutAction();
      context.updateAddExerciseAction(context.busy || !context.storageReady);
    },
    markEdited() { context.edited = true; },
    captureWorkoutDraft() {
      captures.push(plain({ quickWorkout: context.quickWorkout, workouts: context.displayedSets,
        ...(Object.keys(context.addedExercises).length && { addedExercises: context.addedExercises }) }));
    },
    library: {
      planned: () => context.plan,
      planAvailable: () => context.planReady,
      exercisePickerFilters: () => ({}),
      getExercise: (id) => ({ id, name: id === "calf-raise" ? "Calf raise" : id }),
      quickExerciseSearch: (_query, excluded) => [
        ...orderedExercises.map(({ exerciseId: id, name }) => ({ id, name })),
        { id: "calf-raise", name: "Calf raise" }
      ].filter(({ id }) => !excluded.has(id))
    },
    workoutLog: {
      validateSetNotes() { return true; },
      read(options) { reads.push(options); return context.displayedSets; },
      snapshotDraft: () => ({ workouts: context.displayedSets, addedExercises: context.addedExercises }),
      additionOptions() {
        const selected = element("workout-session").value;
        if (!context.plan.routine || selected === context.quickWorkout?.slot) return null;
        return {
          slot: selected, date: context.activeDay, routineId: context.plan.routine.id, atCapacity: context.atCapacity,
          excluded: new Set([...Object.keys(context.displayedSets[selected] ?? {}),
            ...(context.addedExercises[selected] ?? []), ...context.extraExcluded])
        };
      },
      addExerciseToSession(id, selected) {
        context.addedExercises[selected] ??= [];
        context.addedExercises[selected].push(id);
        return true;
      },
      removeAddedExercise(id, selected) {
        context.addedExercises[selected] = context.addedExercises[selected].filter((item) => item !== id);
        if (!context.addedExercises[selected].length) delete context.addedExercises[selected];
        if (context.displayedSets[selected]) delete context.displayedSets[selected][id];
        return true;
      },
      repeatExercises(session, savedQuick) {
        repeated.push({ session, savedQuick });
        return structuredClone(orderedExercises);
      },
      updateQuick(metadata) { element("workout-session").value = metadata.slot; }
    }
  });
  for (const script of ["core.js", "workout-draft.js"]) {
    vm.runInContext(readFileSync(join(appDirectory, script), "utf8"), context, { filename: script });
  }
  const { FitnessLog } = context.window;
  context.log = { ...FitnessLog, today: () => day };
  context.workoutDraft = context.window.FitnessWorkoutDraft;
  for (const [first, last] of [
    ["function isPreviewDay()", "function chooseExerciseSwap("],
    ["function savedWorkoutForQuickContinuation(", "function repeatWorkoutToday()"],
    ["function readForm()", "function showTrackingSections()"],
    ["async function saveEntry(", "function rows("]
  ]) {
    const start = source.indexOf(first);
    const end = source.indexOf(last, start);
    assert(start >= 0 && end > start);
    vm.runInContext(source.slice(start, end), context, { filename: "app.js" });
  }
  return { context, element, captures, opened, repeated, statuses, confirmations, reads,
    action: () => element("quick-workout-action") };
}

test("continuing a saved one-off workout stages its displayed order and preserves every saved set", () => {
  const app = fixture();
  const alternateSwaps = { monday: { "floor-push-up": "glute-bridge" } };
  app.context.original.exerciseSwaps = structuredClone(alternateSwaps);
  app.context.exerciseSwaps = structuredClone(alternateSwaps);
  app.context.updateQuickWorkoutAction();
  assert.equal(app.action().hidden, false);
  assert.equal(app.action().textContent, "Continue as quick workout");
  assert.equal(app.context.quickWorkout, null);
  assert.equal(app.captures.length, 0);

  app.context.openQuickWorkout();

  assert.equal(app.opened.length, 1);
  assert.deepEqual(app.opened[0].search(""), [{ id: "calf-raise", name: "Calf raise" }]);
  assert.strictEqual(app.repeated[0].session, app.context.original.workouts[slot]);
  assert.equal(app.repeated[0].savedQuick, null);
  assert.equal(app.context.quickWorkout, null, "Closing the picker without a selection leaves the workout alone.");
  assert.equal(app.context.edited, false);
  assert.equal(app.captures.length, 0);

  app.opened[0].choose({ id: "calf-raise", name: "Calf raise" });

  const marker = { slot, exercises: orderedExercises };
  const continued = { slot, exercises: [...orderedExercises, { exerciseId: "calf-raise", name: "Calf raise" }] };
  assert.deepEqual(app.captures, [{ quickWorkout: continued, workouts }]);
  assert.equal(app.context.edited, true);
  assert.deepEqual(app.context.original, { workouts, exerciseSwaps: alternateSwaps });
  assert.equal(app.action().textContent, "Add exercise");
  const nextSave = plain(app.context.readForm());
  assert.deepEqual(nextSave.quickWorkout, marker, "An exercise with no set remains a draft.");
  assert.deepEqual(nextSave.workouts, workouts);
  assert.deepEqual(nextSave.exerciseSwaps, alternateSwaps);

  const newSet = { reps: 12, resistance: "bodyweight" };
  app.context.displayedSets[slot]["calf-raise"] = [newSet];
  const newSave = plain(app.context.readForm());
  assert.deepEqual(newSave.quickWorkout, continued);
  assert.deepEqual(newSave.workouts, { ...workouts, [slot]: { ...workouts[slot], "calf-raise": [newSet] } });
});

test("the handoff does not convert an alternate, planned, swapped, completed, or future session", async (t) => {
  for (const [label, change] of Object.entries({
    alternate: (app) => { app.element("workout-session").value = "monday"; },
    planned: ({ context }) => { context.plan.routine = { id: "planned-strength" }; },
    "plan unavailable": ({ context }) => { context.planReady = false; },
    "selected-slot replacement": ({ context }) => { context.exerciseSwaps.thursday = { "glute-bridge": "floor-push-up" }; },
    "saved rotation completion": ({ context }) => { context.original.rotationCompletion = { ordinal: 1 }; },
    "pending rotation completion": ({ context }) => { context.pendingRotation = { ordinal: 1 }; },
    future: ({ context }) => { context.activeDay = "2026-12-04"; },
    "no recorded calendar slot": ({ context }) => { delete context.original.workouts.thursday; }
  })) {
    await t.test(label, () => {
      const app = fixture();
      change(app);
      app.context.updateQuickWorkoutAction();
      assert.equal(app.action().hidden, true);
      app.context.openQuickWorkout();
      assert.equal(app.captures.length, 0);
      assert.equal(app.opened.length, 0);
    });
  }
});

test("continuing a saved workout stops when there are unsaved sets or replacement changes", async (t) => {
  for (const [label, change] of Object.entries({
    sets: ({ context }) => { context.displayedSets.thursday["floor-push-up"][0].reps = 8; },
    "alternate-slot swap": ({ context }) => { context.exerciseSwaps.monday = { "floor-push-up": "glute-bridge" }; }
  })) {
    await t.test(label, () => {
      const app = fixture();
      change(app);
      app.context.updateQuickWorkoutAction();
      assert.equal(app.action().hidden, false);
      app.context.openQuickWorkout();
      assert.match(app.statuses.at(-1).message, /save or discard/i);
      assert.equal(app.captures.length, 0);
      assert.equal(app.opened.length, 0);
    });
  }
});

test("the open handoff rejects a changed baseline, plan, or selected slot before staging", async (t) => {
  for (const [label, change] of Object.entries({
    "saved sets": ({ context }) => { context.original.workouts[slot]["floor-push-up"][0].reps = 8; },
    "scheduled routine": ({ context }) => { context.plan = { day: slot, routine: { id: "scheduled" } }; },
    "selected slot": (app) => { app.element("workout-session").value = "monday"; }
  })) {
    await t.test(label, () => {
      const app = fixture();
      app.context.updateQuickWorkoutAction();
      app.context.openQuickWorkout();
      change(app);
      app.opened[0].choose({ id: "calf-raise", name: "Calf raise" });
      assert.equal(app.context.quickWorkout, null);
      assert.equal(app.captures.length, 0);
      assert.match(app.statuses.at(-1).message, /reopen/i);
    });
  }
});

test("Save day rechecks the handoff against the latest plan and journal", async (t) => {
  for (const [label, change] of Object.entries({
    "routine assigned after the draft": (context) => { context.plan = { day: slot, routine: { id: "scheduled" } }; },
    "selected-slot replacement since the draft": (_context, latest) => {
      latest[day].exerciseSwaps = { [slot]: { "glute-bridge": "floor-push-up" } };
    },
    "same-slot set changed since the draft": (_context, latest) => { latest[day].workouts[slot]["floor-push-up"][0].reps = 8; },
    "alternate-slot replacement since the draft": (_context, latest) => {
      latest[day].exerciseSwaps = { monday: { "floor-push-up": "glute-bridge" } };
      return true;
    }
  })) {
    await t.test(label, async () => {
      const app = fixture();
      app.context.original = app.context.log.clean(app.context.original, day);
      app.context.updateQuickWorkoutAction();
      app.context.openQuickWorkout();
      app.opened[0].choose({ id: "calf-raise", name: "Calf raise" });
      app.context.displayedSets[slot]["calf-raise"] = [{ reps: 12, resistance: "bodyweight" }];

      const writes = [];
      const latest = { [day]: { workouts: structuredClone(workouts) } };
      const canSave = change(app.context, latest);
      app.context.writeStore = async (edit) => {
        const records = structuredClone(latest);
        if (edit(records)) writes.push(plain(records[day]));
        return { records };
      };
      await app.context.saveEntry({ preventDefault() {} });

      if (canSave) {
        assert.equal(writes.length, 1, app.statuses.at(-1)?.message);
        assert.equal(writes[0].quickWorkout.slot, slot);
        assert.deepEqual(writes[0].workouts.monday, workouts.monday);
        assert.deepEqual(writes[0].exerciseSwaps, latest[day].exerciseSwaps);
      } else {
        assert.equal(writes.length, 0);
        assert.match(app.statuses.at(-1).message, /changed on another device or tab/i);
        assert.equal(app.context.quickWorkout.exercises.length, 3, "The uncommitted draft stays available.");
      }
    });
  }
});

test("continuing a saved workout with sixteen exercises does not open a picker", () => {
  const app = fixture();
  app.context.original.workouts[slot] = Object.fromEntries(
    Array.from({ length: 16 }, (_, index) => [`fixture-${index}`, [{ reps: 8, resistance: "bodyweight" }]])
  );
  app.context.displayedSets = structuredClone(app.context.original.workouts);
  app.context.updateQuickWorkoutAction();
  assert.equal(app.action().hidden, false);
  assert.equal(app.action().disabled, true);
  app.context.openQuickWorkout();
  assert.equal(app.opened.length, 0);
});

test("an empty date still starts a fresh Quick Workout through the picker", () => {
  const app = fixture();
  app.context.original = null;
  app.context.displayedSets = {};
  app.element("workout-session").value = "";
  app.context.updateQuickWorkoutAction();
  assert.equal(app.action().textContent, "Start quick workout");
  app.context.openQuickWorkout();
  assert.equal(app.opened.length, 1);
  app.opened[0].choose({ id: "calf-raise", name: "Calf raise" });
  assert.deepEqual(app.captures, [{ quickWorkout: { slot, exercises: [{ exerciseId: "calf-raise", name: "Calf raise" }] }, workouts: {} }]);
});

test("an existing Quick Workout adds an exercise without reclassifying the saved workout", () => {
  const app = fixture();
  const marker = { slot, exercises: structuredClone(orderedExercises) };
  app.context.quickWorkout = structuredClone(marker);
  app.context.original.quickWorkout = marker;
  app.context.updateQuickWorkoutAction();
  assert.equal(app.action().textContent, "Add exercise");

  app.context.openQuickWorkout();
  app.opened[0].choose({ id: "calf-raise", name: "Calf raise" });
  assert.equal(app.repeated.length, 0);
  assert.deepEqual(app.captures, [{
    quickWorkout: { slot, exercises: [...orderedExercises, { exerciseId: "calf-raise", name: "Calf raise" }] }, workouts
  }]);
  assert.deepEqual(app.context.original.quickWorkout, marker);
});

function openForPlannedSession(app) {
  app.context.plan.routine = { id: "planned-session" };
  app.context.updateEntryActions();
  app.context.openAddSessionExercise();
  return app.opened[0];
}

test("adding to a scheduled session stages only the date and saves ordinary sets", async () => {
  const app = fixture();
  app.context.original = app.context.log.clean(app.context.original, day);
  const picker = openForPlannedSession(app);
  assert.equal(app.element("add-session-exercise").hidden, false);
  assert.deepEqual(picker.search(""), [{ id: "calf-raise", name: "Calf raise" }]);
  assert.equal(app.captures.length, 0, "Closing without a selection leaves the draft alone.");
  picker.choose({ id: "calf-raise", name: "Calf raise" });
  assert.deepEqual(app.captures, [{ quickWorkout: null, workouts, addedExercises: { [slot]: ["calf-raise"] } }]);
  assert.equal(app.context.edited, true);
  const entry = plain(app.context.readForm());
  assert.deepEqual(entry.workouts, workouts);
  assert.equal(Object.hasOwn(entry, "quickWorkout") || Object.hasOwn(entry, "addedExercises"), false);
  assert.deepEqual(plain(app.reads.at(-1)), { omitEmpty: true });

  const writes = [];
  const latest = { [day]: { workouts: structuredClone(workouts) } };
  app.context.writeStore = async (edit) => {
    const records = structuredClone(latest);
    if (edit(records)) writes.push(plain(records[day]));
    return { records };
  };
  app.context.renderedWorkoutKey = "before-blank-save";
  await app.context.saveEntry({ preventDefault() {} });
  assert.equal(writes.length, 0);
  assert.equal(app.context.renderedWorkoutKey, "", "Blank picks must disappear after a successful no-op save.");

  const set = { reps: 12, resistance: "bodyweight" };
  app.context.displayedSets[slot]["calf-raise"] = [set];
  await app.context.saveEntry({ preventDefault() {} });
  assert.equal(writes.length, 1);
  assert.deepEqual(writes[0].workouts, { ...workouts, [slot]: { ...workouts[slot], "calf-raise": [set] } });
  assert.equal(Object.hasOwn(writes[0], "quickWorkout") || Object.hasOwn(writes[0], "addedExercises"), false);
  assert.deepEqual(app.context.plan.routine, { id: "planned-session" });
});

test("a scheduled exercise picker cannot apply an old selection after the workout changes", async (t) => {
  for (const [label, change] of Object.entries({
    date: ({ context }) => { context.activeDay = "2026-12-02"; },
    slot: (app) => { app.element("workout-session").value = "monday"; },
    routine: ({ context }) => { context.plan.routine = { id: "another-session" }; },
    capacity: ({ context }) => { context.atCapacity = true; },
    exclusion: ({ context }) => { context.extraExcluded = ["calf-raise"]; },
  })) {
    await t.test(label, () => {
      const app = fixture();
      const picker = openForPlannedSession(app);
      change(app);
      picker.choose({ id: "calf-raise", name: "Calf raise" });
      assert.deepEqual(app.context.addedExercises, {});
      assert.equal(app.captures.length, 0);
    });
  }
});

test("removing an added exercise requires confirming its unsaved sets and keeps the selected slot", () => {
  const app = fixture();
  openForPlannedSession(app).choose({ id: "calf-raise", name: "Calf raise" });
  app.context.displayedSets[slot]["calf-raise"] = [{ reps: 12, resistance: "bodyweight" }];
  app.context.confirmRemoval = false;
  app.context.removeAddedExercise("calf-raise", slot);
  assert.equal(app.context.displayedSets[slot]["calf-raise"][0].reps, 12);
  assert.deepEqual(app.context.addedExercises, { [slot]: ["calf-raise"] });
  assert.match(app.confirmations[0], /Calf raise.*unsaved sets/);
  app.context.confirmRemoval = true;
  app.context.removeAddedExercise("calf-raise", slot);
  assert.deepEqual(app.context.displayedSets, workouts);
  assert.deepEqual(app.context.addedExercises, {});
  assert.equal(app.element("workout-session").value, slot);
});
