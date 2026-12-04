"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

const source = readFileSync(join(__dirname, "../app/app.js"), "utf8");
const core = { window: {} };
vm.runInNewContext(readFileSync(join(__dirname, "../app/core.js"), "utf8"), core);
const cleanEntry = core.window.FitnessLog.clean;
const scope = "a".repeat(64);
const restoredScope = "b".repeat(64);
const day = "2026-03-16";
const newerDay = "2026-03-17";
const zone = "Europe/Rome";
const entry = { workouts: { monday: { row: [{ reps: 8, resistance: "bodyweight", setup: "Synthetic setup" }] } } };

function fixture() {
  const elements = new Map(), requests = [], replies = [], restored = [], opened = [], restClears = [];
  const stored = { date: day, revision: 1, zone, scope, fingerprint: "c".repeat(64), selected: "monday", workouts: {} };
  let saved = stored;
  function element(id) {
    if (!elements.has(id)) elements.set(id, {
      addEventListener(_type, listener) { this.listener = listener; }, replaceChildren() {}
    });
    return elements.get(id);
  }
  const context = vm.createContext({
    element, document: { createElement: () => ({}) }, workoutDraftScopeHeader: "X-Fitness-Log-Draft-Scope",
    workoutSetNotesHeader: "X-Fitness-Log-Set-Notes",
    plannedSetNumbersHeader: "X-Fitness-Log-Planned-Set-Numbers",
    workoutDraftScopeChanged: "Scope changed. Your draft is still here.", api: "./api/log",
    setWrites: { set() {} }, features: {},
    workoutDraftScope: scope, workoutDraftView: 0, verifiedWorkoutDraft: undefined, storageReady: true, edited: false,
    editingWorkoutDraft: false, manualHealthDraft: new Map(), busy: false, activeView: "daily", activeDay: newerDay, dateOptions: {},
    records: { [day]: entry }, revision: 1, window: { WorkoutLogger: {} }, exerciseSwaps: {},
    library: { setHistory() {}, clearRoutineRecovery() {}, getExercise: (id) => ({ name: id }) }, workoutCalendar: { refresh() {} }, updateGettingStarted() {},
    log: { today: () => newerDay, timezone: () => zone, formatDate: (date) => date, makeBackup: (records) => JSON.stringify({ records }) },
    workoutDraft: {
      read: (current) => current === saved?.scope ? saved : null,
      verifyBaseline: async (draft, context) => draft.scope === context.scope &&
        JSON.stringify(context.entry?.workouts) === JSON.stringify(entry.workouts),
      materialize(_draft, workouts) { return workouts; }, clear() { saved = null; }
    },
    request: async (url, options) => {
      requests.push({ url, options });
      assert(replies.length, "Unexpected journal request");
      return replies.shift();
    },
    showStatus(text) { element("status").textContent = text; },
    showDay() { context.showWorkoutDraft(); }, markEdited() { context.edited = true; },
    changeDay(date) { opened.push(date); context.activeDay = date; return true; },
    updateEntryActions() { context.showWorkoutDraft(); },
    workoutLog: {
      clearRestRecovery() { restClears.push(context.workoutDraftScope); },
      restoreDraft(...args) { restored.push(args); }
    }
  });
  for (const [first, last] of [
    ["function readWorkoutDraft()", "function captureWorkoutDraft()"],
    ["function discardWorkoutDraft()", "function isPreviewDay()"],
    ["async function readStore()", "function updateGettingStarted()"],
    ["async function applyWorkoutSwapReview(", "function openDraftReviewLink()"],
    ['element("resume-workout-draft").addEventListener', 'dateInput.addEventListener("change"']
  ]) {
    const start = source.indexOf(first);
    const end = source.indexOf(last, start);
    assert(start >= 0 && end > start);
    vm.runInContext(source.slice(start, end), context, { filename: "app.js" });
  }
  function answer(draftScope, { revision = 1, status = 200, records = { [day]: entry }, savedDay } = {}) {
    replies.push({ status, ok: status === 200, headers: { get: () => draftScope ?? null },
      async json() { return savedDay ? { date: day, entry: savedDay, revision } : { records, revision }; } });
  }
  return { context, element, requests, restored, opened, answer, saved: () => saved, stored, restClears,
    async show() { context.showWorkoutDraft(); await Promise.resolve(); },
    resume() { return element("resume-workout-draft").listener(); }
  };
}

test("scoped Resume reads the live journal and restores an unchanged workout across another date's write", async () => {
  const app = fixture();
  await app.show();
  assert.equal(app.element("resume-workout-draft").hidden, false);
  app.answer(scope, { revision: 2, records: { [day]: entry, [newerDay]: { notes: "Unrelated synthetic note" } } });
  await app.resume();
  assert.equal(app.requests.length, 1);
  assert.equal(app.requests[0].options.headers["X-Fitness-Log-Set-Notes"], "1");
  assert.equal(app.requests[0].options.headers["X-Fitness-Log-Planned-Set-Numbers"], "1");
  assert.deepEqual(app.opened, [day]);
  assert.equal(app.restored.length, 1);
  assert.equal(app.context.revision, 2);
  assert.equal(app.saved(), app.stored);
});

test("an already visible Resume cannot use a previous scope on an unchanged or lower revision", async () => {
  const app = fixture();
  await app.show();
  assert.equal(app.element("resume-workout-draft").hidden, false);
  app.answer(restoredScope, { revision: 0 });
  await app.resume();
  assert.equal(app.context.workoutDraftScope, restoredScope);
  assert.deepEqual(app.restClears, [scope]);
  assert.equal(app.element("workout-recovery").hidden, true);
  assert.equal(app.restored.length, 0);
  assert.equal(app.saved(), app.stored);
});

test("a guarded Save stops before a stale write and handles rotation after reading its baseline", async () => {
  const app = fixture();
  app.answer(restoredScope);
  await assert.rejects(app.context.writeStore(() => assert.fail("A rotated scope must not edit a snapshot"), { draftScope: scope }), /Scope changed/);
  assert.equal(app.requests.length, 1);
  assert.equal(app.saved(), app.stored);

  app.answer(scope);
  app.answer(restoredScope, { status: 409 });
  await assert.rejects(app.context.writeStore(() => true, { draftScope: scope }), /Scope changed/);
  assert.equal(app.requests.length, 3);
  assert.deepEqual(JSON.parse(app.requests.at(-1).options.body), { draftScope: scope, records: { [day]: entry }, revision: 1 });
  assert.equal(app.saved(), app.stored);

  app.answer(undefined);
  app.answer(undefined, { revision: 2 });
  assert.equal((await app.context.writeStore(() => true)).revision, 2);
  assert.equal(Object.hasOwn(JSON.parse(app.requests.at(-1).options.body), "draftScope"), false);
});

test("explicit sign-out hides and clears an open recovery before navigation", async () => {
  const app = fixture();
  await app.show();
  app.element("sign-out").listener();
  assert.equal(app.context.workoutDraftScope, undefined);
  assert.equal(app.element("workout-recovery").hidden, true);
  assert.equal(app.saved(), null);
  await app.resume();
  assert.equal(app.requests.length, 0);
});


test("scoped Resume preserves blank planned additions beside the unchanged saved journal", async () => {
  const app = fixture();
  const addedExercises = { monday: ["calf-raise"] };
  app.stored.addedExercises = addedExercises;
  await app.show();
  app.answer(scope);
  await app.resume();
  assert.equal(app.restored.length, 1);
  assert.deepEqual(JSON.parse(JSON.stringify(app.restored[0][0])), entry.workouts);
  assert.equal(app.restored[0][1], "monday");
  assert.deepEqual(app.restored[0][3], addedExercises);
});


test("owner swap approval guards a same-date local draft while retaining unrelated recoverable work", async () => {
  const app = fixture();
  const lock = [];
  app.context.supplemental = { isSaving: () => false, hasDraft: () => false };
  app.context.setBusy = (busy, lockForm) => { app.context.busy = busy; lock.push([busy, lockForm]); };
  await assert.rejects(app.context.applyWorkoutSwapReview({ date: day }, () => assert.fail("Same-date draft")), /open workout draft/);
  app.context.edited = true;
  await assert.rejects(app.context.applyWorkoutSwapReview({ date: newerDay }, () => assert.fail("Open edited form")), /open workout draft/);
  app.context.edited = false;
  const fingerprint = app.stored.fingerprint;
  delete app.stored.fingerprint;
  await assert.rejects(app.context.applyWorkoutSwapReview({ date: newerDay }, () => assert.fail("Behind a legacy recovery")), /open workout draft/);
  app.stored.fingerprint = fingerprint;
  const response = await app.context.applyWorkoutSwapReview({ date: newerDay }, () => {
    assert.equal(app.context.busy, true);
    return "approved";
  });
  assert.equal(response, "approved");
  assert.deepEqual(lock, [[true, true], [false, true]]);
  assert.equal(app.saved(), app.stored);
});

function saveFixture(before, draft, { modern = true, originalScope = scope } = {}) {
  const app = fixture();
  const statuses = [];
  const { context } = app;
  context.log.clean = cleanEntry;
  Object.assign(context, {
    features: { dayJournalWrites: modern }, activeDay: day, edited: true, original: cleanEntry(before, day) ?? {},
    originalWorkoutDraftScope: originalScope, pendingRotation: undefined, quickWorkout: draft.quickWorkout,
    stagedHealthBaselines: new Map(), storageLabel: {}, saveButton: {}, form: { reportValidity: () => true },
    readForm: () => cleanEntry(draft, day), setBusy: (busy) => { context.busy = busy; },
    showDay: (status) => statuses.push(status), setEntryStatus: (status) => statuses.push(status), isPreviewDay: () => false,
  });
  Object.assign(context.workoutLog, { validateSetNotes: () => true, snapshotDraft: () => ({}) });
  app.element("workout-session").value = "monday";
  const start = source.indexOf("async function saveEntry(event)");
  const end = source.indexOf("function rows(items)", start);
  vm.runInContext(source.slice(start, end), context, { filename: "app.js" });
  return { ...app, statuses, async save() { await context.saveEntry({ preventDefault() {} }); } };
}

const bodyweight = (reps, details = {}) => ({ resistance: "bodyweight", reps, ...details });

test("scoped owner saves rebase independent exercises across slots while keeping complete set values", async () => {
  const row = bodyweight(8, { plannedSetNumber: 2, note: "Original setup note" });
  const editedRow = bodyweight(10, { plannedSetNumber: 2, note: "Local note" });
  const addedSquat = bodyweight(12, { plannedSetNumber: 3, note: "Other tab note" });
  const before = { workouts: { monday: { row: [row], pull: [bodyweight(4)] }, tuesday: { row: [bodyweight(4)] } } };
  const draft = { workouts: { monday: { row: [editedRow] }, tuesday: before.workouts.tuesday,
    wednesday: { row: [bodyweight(5)] } } };
  const current = { notes: "Another tab's check-in", workouts: { monday: { ...before.workouts.monday, squat: [addedSquat] },
    tuesday: { row: [bodyweight(7)] } } };
  const merged = { notes: current.notes, workouts: { monday: { row: [editedRow], squat: [addedSquat] },
    tuesday: current.workouts.tuesday, wednesday: draft.workouts.wednesday } };
  const app = saveFixture(before, draft);
  app.answer(scope, { records: { [day]: current }, revision: 6 });
  app.answer(scope, { savedDay: merged, revision: 7 });
  await app.save();
  assert.equal(app.statuses.at(-1), "Entry saved.");
  assert.equal(app.requests.length, 2);
  assert.equal(app.requests[1].url, "./api/log/day");
  const saved = JSON.parse(app.requests[1].options.body);
  assert.deepEqual(saved, { date: day, entry: JSON.parse(JSON.stringify(cleanEntry(merged, day))), revision: 6, draftScope: scope });
});

test("concurrent changes to one exercise cannot silently merge across its set rows", async () => {
  const before = { workouts: { monday: { row: [bodyweight(8), bodyweight(9)] } } };
  const draft = { workouts: { monday: { row: [bodyweight(10), bodyweight(9)] } } };
  const current = { workouts: { monday: { row: [bodyweight(8), bodyweight(12)] } } };
  const app = saveFixture(before, draft);
  app.answer(scope, { records: { [day]: current } });
  await app.save();
  assert.match(app.statuses.at(-1), /same exercise changed.*Your draft is still here/);
  assert.equal(app.requests.length, 1);
  assert.equal(app.context.edited, true);
});

test("concurrent saves still require a matching scope, modern dated endpoint, and an unchanged workout identity", async () => {
  const before = { workouts: { monday: { row: [bodyweight(4)] } } };
  const draft = { workouts: { monday: { row: [bodyweight(8)] } } };
  const current = { workouts: { monday: { row: [bodyweight(4)], squat: [bodyweight(5)] } } };
  for (const [label, app, latest, responseScope, message] of [
    ["scope mismatch", saveFixture(before, draft), current, restoredScope, /Scope changed/],
    ["no scope", saveFixture(before, draft, { originalScope: null }), current, undefined, /field changed/],
    ["legacy route", saveFixture(before, draft, { modern: false }), current, scope, /field changed/],
    ["changed replacement", saveFixture(before, draft), { ...current, exerciseSwaps: { monday: { row: "curl" } } }, scope, /field changed/],
    ["Quick Workout", saveFixture(before, draft), { ...current,
      quickWorkout: { slot: "monday", exercises: [{ exerciseId: "row", name: "Row" }] } }, scope, /workout changed/]
  ]) {
    app.answer(responseScope, { records: { [day]: latest } });
    await app.save();
    assert.match(app.statuses.at(-1), message, label);
    assert.equal(app.requests.length, 1, label);
    assert.equal(app.context.edited, true, label);
  }
});
