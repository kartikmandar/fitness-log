"use strict";

const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const appScript = (file) => fs.readFileSync(path.join(__dirname, "../app", file), "utf8");
const context = { window: {} };
for (const file of ["core.js", "offline-quick.js", "offline-swaps.js", "offline-workouts.js"]) vm.runInNewContext(appScript(file), context);
const { mergeWorkouts, queueWorkout } = context.window.FitnessOfflineWorkouts;
const plain = (value) => JSON.parse(JSON.stringify(value));
const set = (reps) => ({ reps, resistance: "bodyweight" });
const day = "2026-02-01";
const secondDay = "2026-02-02";
const firstMarker = { rotationId: "rotation-a", routineId: "push", ordinal: 0 };
const secondMarker = { rotationId: "rotation-a", routineId: "pull", ordinal: 1 };
const firstEpoch = "a".repeat(32);
const nextEpoch = "b".repeat(32);

test("merges edits to separate exercises and slots without duplicating sets", () => {
  const baseline = { monday: { row: [set(4)], pull: [set(5)] } };
  const device = { monday: { row: [set(8)], pull: [set(5)] } };
  const server = { monday: { row: [{ resistance: "bodyweight", reps: 4 }], pull: [set(9)] }, tuesday: { row: [set(3)] } };
  const { workouts, conflicts } = plain(mergeWorkouts(baseline, device, server));
  assert.deepEqual(conflicts, []);
  assert.deepEqual(workouts, { monday: { row: [set(8)], pull: [set(9)] }, tuesday: { row: [set(3)] } });
});

test("requires an explicit choice for the same exercise and preserves separate changes either way", () => {
  const baseline = { monday: { row: [set(4)], squat: [set(6)] } };
  const device = { monday: { squat: [set(7)] } };
  const server = { monday: { row: [set(9)], squat: [set(6)], pull: [set(3)] } };
  const review = plain(mergeWorkouts(baseline, device, server));
  assert.deepEqual(review.conflicts, [{ slot: "monday", exercise: "row", device: [], server: [set(9)] }]);
  assert.deepEqual(review.workouts, { monday: { row: [set(9)], squat: [set(7)], pull: [set(3)] } });
  assert.deepEqual(plain(mergeWorkouts(baseline, device, server, "device").workouts),
    { monday: { squat: [set(7)], pull: [set(3)] } });
});

test("keeps competing set notes in workout review even when the measurements match", () => {
  const baseline = { monday: { row: [{ ...set(4), note: "Original observation" }] } };
  const device = { monday: { row: [{ ...set(4), note: "Device observation" }] } };
  const server = { monday: { row: [{ ...set(4), note: "Server observation" }] } };
  const review = plain(mergeWorkouts(baseline, device, server));
  assert.deepEqual(review.conflicts, [{ slot: "monday", exercise: "row", device: device.monday.row, server: server.monday.row }]);
  assert.deepEqual(plain(mergeWorkouts(baseline, device, server, "device").workouts), device);
});

test("merges distinct tails in server order only when the entire baseline is unchanged", () => {
  const timed = (durationSeconds) => ({ durationSeconds, resistance: "external-load", load: 12, unit: "kg", rpe: 7.5 });
  const before = timed(30);
  const deviceSet = timed(45);
  const serverSet = timed(40);
  const baseline = { monday: { row: [before] } };
  const device = { monday: { row: [before, deviceSet] } };
  const server = { monday: { row: [{ ...before }, serverSet] } };

  assert.deepEqual(plain(mergeWorkouts(baseline, device, server, undefined, true)), {
    workouts: { monday: { row: [before, serverSet, deviceSet] } }, conflicts: []
  });
  assert.equal(mergeWorkouts(baseline, device, server).conflicts.length, 1);
  assert.deepEqual(plain(mergeWorkouts({}, { monday: { row: [deviceSet] } }, { monday: { row: [serverSet] } }, undefined, true)), {
    workouts: { monday: { row: [serverSet, deviceSet] } }, conflicts: []
  });
});

test("overlapping tails, reordered or modified baseline sets, and a ninth set still require review", () => {
  const cases = [
    { baseline: [set(4)], device: [set(4), set(6), set(7)], server: [set(4), set(6), set(8)] },
    { baseline: [set(4), set(5)], device: [set(5), set(4), set(7)], server: [set(4), set(5), set(8)] },
    { baseline: [set(4)], device: [set(5), set(7)], server: [set(4), set(8)] },
    { baseline: [set(4), set(5)], device: [set(4)], server: [set(4), set(5), set(8)] },
    { baseline: Array(7).fill(set(4)), device: [...Array(7).fill(set(4)), set(7)], server: [...Array(7).fill(set(4)), set(8)] },
  ];
  const workout = (sets) => ({ monday: { row: sets } });
  for (const { baseline, device, server } of cases) {
    const result = mergeWorkouts(workout(baseline), workout(device), workout(server), undefined, true);
    assert.equal(result.conflicts.length, 1);
    assert.deepEqual(plain(result.workouts), workout(server));
  }
  const firstSix = Array(6).fill(set(4));
  const left = workout([...firstSix, set(7)]);
  const right = workout([...firstSix, set(8)]);
  assert.deepEqual(plain(mergeWorkouts(workout(firstSix), left, right, undefined, true)), {
    workouts: workout([...firstSix, set(8), set(7)]), conflicts: []
  });
  assert.deepEqual(plain(mergeWorkouts(workout(firstSix), left, left, undefined, true)), { workouts: left, conflicts: [] });
});

test("offline edits to different planned rows merge while the same row stays unique", () => {
  const at = (plannedSetNumber, reps) => ({ ...set(reps), plannedSetNumber });
  const workout = (sets) => ({ monday: { row: sets } });
  const before = workout([set(4)]);
  const later = at(3, 5);
  const middle = at(2, 6);
  const device = workout([set(4), later]);
  const server = workout([set(4), middle]);
  assert.deepEqual(plain(mergeWorkouts(before, device, server, undefined, true, true)), {
    workouts: workout([set(4), middle, later]), conflicts: []
  });
  assert.deepEqual(plain(mergeWorkouts(before, device, device, undefined, true, true)), { workouts: device, conflicts: [] });
  const differentMiddle = at(2, 8);
  const conflict = workout([set(4), later, differentMiddle]);
  const review = plain(mergeWorkouts(before, conflict, server, undefined, true, true));
  assert.deepEqual(review.conflicts, [{ slot: "monday", exercise: "row", device: conflict.monday.row, server: server.monday.row }]);
  assert.deepEqual(review.workouts, workout([set(4), middle, later]));
  assert.deepEqual(plain(mergeWorkouts(before, conflict, server, "device", true, true).workouts),
    workout([set(4), differentMiddle, later]));
});

test("agreed edits remain single writes and local reversions preserve the original baseline", () => {
  const original = { monday: { row: [set(4)] } };
  const updated = { monday: { row: [set(6)] } };
  const initial = { workouts: { [day]: original }, pending: {} };
  const queued = queueWorkout(initial, day, updated);
  assert.deepEqual(plain(queued.pending[day]), { baseline: original, workouts: updated });
  assert.deepEqual(plain(mergeWorkouts(original, updated, updated)), { workouts: updated, conflicts: [] });
  // Refreshing cached history must not replace the baseline for queued edits.
  const refreshed = { ...queued, workouts: { [day]: updated } };
  assert.deepEqual(plain(queueWorkout(refreshed, day, original).pending), {});
  assert.deepEqual(initial.pending, {});
});

test("reverting a potentially sent day keeps the stale baseline ineligible for a newly queued append", () => {
  const baseline = { monday: { row: [set(4)] } };
  const updated = { monday: { row: [set(4), set(6)] } };
  const queued = queueWorkout({ workouts: { [day]: baseline }, pending: {} }, day, updated);
  const mightHaveSent = { ...queued, unsentDates: { [day]: false } };
  const reverted = queueWorkout(mightHaveSent, day, baseline);
  assert.deepEqual(plain(reverted.pending), {});
  assert.equal(reverted.unsentDates[day], false);

  const reentered = queueWorkout(reverted, day, updated);
  assert.deepEqual(plain(reentered.pending[day]), { baseline, workouts: updated });
  assert.equal(reentered.unsentDates[day], false);
});

test("queueing, editing, reverting, and discarding a marker preserves the independent set changes", () => {
  const baseline = { sunday: { row: [set(4)] } };
  const changed = { sunday: { row: [set(8)] } };
  const initial = { workouts: { [day]: baseline }, pending: {} };
  const marked = queueWorkout(initial, day, baseline, firstMarker);
  assert.deepEqual(plain(marked.pending[day]), { baseline, workouts: baseline, rotationCompletion: firstMarker });
  const edited = queueWorkout(marked, day, changed);
  assert.deepEqual(plain(edited.pending[day]), { baseline, workouts: changed, rotationCompletion: firstMarker });
  assert.deepEqual(plain(queueWorkout(edited, day, changed, null).pending[day]), { baseline, workouts: changed });
  assert.deepEqual(plain(queueWorkout(marked, day, baseline, null).pending), {});
});

function offlinePage(initialWorkouts = {}, initialQuick, pending = {}, exerciseSwaps, media, options = {}) {
  const nodes = new Map();
  const focusListeners = new Set();
  function node() {
    const listeners = new Map();
    return {
      hidden: true, textContent: "", children: [], classList: { add() {}, remove() {}, toggle() {} },
      addEventListener(event, listener) { listeners.set(event, listener); },
      fire(event, extra) { return listeners.get(event)({ preventDefault() {}, ...extra }); },
      replaceChildren(...children) { this.children = children; },
      append(...children) { this.children.push(...children); },
      focus() {
        document.activeElement = this;
        for (const listener of focusListeners) listener({ target: this });
      },
      get inert() { return this.isInert; },
      set inert(value) {
        this.isInert = value;
        if (value && this === byId("offline-workspace") && document.activeElement === byId("offline-sync")) {
          document.body.focus();
        }
      },
      querySelector() { return null; },
      reportValidity() { return true; }
    };
  }
  function byId(id) {
    if (!nodes.has(id)) nodes.set(id, node());
    return nodes.get(id);
  }
  byId("offline-open-browser").parentElement = { hidden: true };
  const document = {
    body: node(), activeElement: null, getElementById: byId, createElement: node,
    addEventListener(event, listener) { if (event === "focusin") focusListeners.add(listener); },
    removeEventListener(event, listener) { if (event === "focusin") focusListeners.delete(listener); }
  };
  const plan = {
    revision: options.planRevision ?? 0,
    routines: ["push", "pull"].map((id) => ({
      id, name: id, exercises: [{ exerciseId: "floor-push-up", sets: 3, reps: 6 }]
    })),
    schedule: {}, customExercises: [],
    rotation: { id: firstMarker.rotationId, startDate: day, routineIds: ["push", "pull"] },
    ...options.plan
  };
  const snapshot = {
    installation: "same-account", timezone: "Europe/Rome", firstDate: day, units: "metric",
    workouts: initialWorkouts, rotationProgress: { rotationId: firstMarker.rotationId, priorCount: 0, completions: {} },
    ...(initialQuick && { quickWorkouts: initialQuick }), ...(exerciseSwaps && { exerciseSwaps }),
    ...(options.writeEpoch && { writeEpoch: options.writeEpoch }),
    ...(options.planRevision !== undefined && { exerciseSwapWrites: 1, planRevision: options.planRevision })
  };
  let saved;
  let draft;
  let loadedSwaps;
  let repeated;
  let today = day;
  let chooseExercise;
  let quickDialog;
  let additions;
  let removeAddition;
  let chooseSwap;
  let dialogSearch;
  let readOptions;
  let confirmRemoval = true;
  const confirmations = [];
  let writeError;
  let vaultRevision = 0;
  let vaultIdentity = 0;
  let checkpoints = plain(options.savedDrafts ?? {});
  let beforeDraftDelete;
  let beforeDraftSave;
  let beforeConsumeDraft;
  const requests = [];
  const puts = [];
  const replies = [];
  const workerListeners = new Map();
  const windowListeners = new Map();
  const broadcasts = [];
  let onVaultMessage;
  const crypto = { randomUUID: options.randomUUID ?? randomUUID };
  function checkDraft(id, version) {
    if ((checkpoints[id]?.version ?? null) !== version) {
      throw Object.assign(new Error("Offline draft changed."), { code: "draft-conflict" });
    }
  }
  function unlockedVault() {
    let revision = vaultRevision;
    const identity = vaultIdentity;
    let contents = plain(saved);
    return {
      close() {},
      read: async () => plain(contents),
      storageStatus: async () => !saved ? "removed" : identity === vaultIdentity ? "current" : "replaced",
      reopen: async () => unlockedVault(),
      readDrafts: async () => plain(checkpoints),
      saveDraft: async (id, value, { expectedVersion }) => {
        checkDraft(id, expectedVersion);
        await beforeDraftSave?.(expectedVersion);
        const version = randomUUID();
        checkpoints[id] = { version, draft: plain(value) };
        return version;
      },
      deleteDraft: async (id, { expectedVersion }) => {
        await beforeDraftDelete?.();
        checkDraft(id, expectedVersion);
        delete checkpoints[id];
      },
      write: async (state, { consumeDraft } = {}) => {
        if (consumeDraft && beforeConsumeDraft) {
          const action = beforeConsumeDraft;
          beforeConsumeDraft = undefined;
          await action();
        }
        if (writeError) {
          const error = writeError;
          writeError = undefined;
          throw error;
        }
        if (!saved || identity !== vaultIdentity || revision !== vaultRevision) {
          throw Object.assign(new Error("Offline storage changed."), { code: "conflict" });
        }
        if (consumeDraft) {
          checkDraft(consumeDraft.id, consumeDraft.expectedVersion);
          delete checkpoints[consumeDraft.id];
        }
        saved = contents = plain(state);
        revision = ++vaultRevision;
      }
    };
  }
  const browser = vm.createContext({
    window: {
      setTimeout, clearTimeout, crypto: { randomUUID }, requestAnimationFrame: setImmediate,
      addEventListener: (event, listener) => windowListeners.set(event, listener),
      BroadcastChannel: class {
        addEventListener(event, listener) {
          assert.equal(event, "message");
          onVaultMessage = listener;
        }
        postMessage(message) { broadcasts.push(message); }
      },
      confirm(message) {
        confirmations.push(message);
        return confirmRemoval;
      },
      WorkoutPlan: {
        demoExercises: options.demoExercises ?? [],
        catalogDemoId: (id) => options.demoAliases?.[id] ?? null,
        hasDetailedDemo: (id) => (options.detailedDemos ?? []).includes(id)
      },
      WorkoutLogger: {
        editor(_root, picker, _onEdit, callbacks) {
          let selectedDate;
          let selectedQuick;
          additions = {};
          removeAddition = callbacks.removeAddedExercise;
          chooseSwap = callbacks.chooseExerciseSwap;
          return {
            clearRestRecovery() {},
            validateSetNotes() { return true; },
            load(workouts, date, selected, _preview, _history, quick, swaps) {
              draft = plain(workouts ?? {});
              additions = {};
              selectedDate = date;
              selectedQuick = quick;
              loadedSwaps = swaps === undefined ? undefined : plain(swaps);
              picker.value = quick?.slot ?? selected;
            },
            updateQuick(quick) {
              selectedQuick = quick;
              if (quick) picker.value = quick.slot;
            },
            updateExerciseSwaps(swaps) { loadedSwaps = plain(swaps); },
            snapshotDraft() {
              return { workouts: plain(draft), selected: picker.value,
                addedExercises: Object.fromEntries(Object.entries(additions).map(([slot, ids]) => [slot, [...ids]])) };
            },
            restoreDraft(workouts, preferredSession, swaps, addedExercises) {
              draft = plain(workouts);
              picker.value = preferredSession;
              loadedSwaps = plain(swaps);
              additions = Object.fromEntries(Object.entries(addedExercises ?? {}).map(([slot, ids]) => [slot, new Set(ids)]));
            },
            select(day) { picker.value = day; },
            additionOptions() {
              const slot = picker.value;
              const routineId = options.additionSlots?.[slot];
              if (!routineId || slot === selectedQuick?.slot) return null;
              const measured = Object.entries(draft[slot] ?? {}).filter(([, values]) => values.length).map(([id]) => id);
              const picked = new Set([...measured, ...(additions[slot] ?? [])]);
              return { slot, date: selectedDate, routineId,
                excluded: new Set(["floor-push-up", ...picked]), atCapacity: picked.size >= 16 };
            },
            addExerciseToSession(id, expectedSlot) {
              const current = this.additionOptions();
              if (current?.slot !== expectedSlot || current.excluded.has(id) || current.atCapacity) return false;
              (additions[expectedSlot] ??= new Set()).add(id);
              return true;
            },
            removeAddedExercise(id, expectedSlot) {
              if (picker.value !== expectedSlot || !additions[expectedSlot]?.delete(id)) return false;
              if (draft[expectedSlot]) delete draft[expectedSlot][id];
              return true;
            },
            repeatExercises(session, quick) {
              repeated = plain({ session, quick });
              return quick?.exercises ?? Object.keys(session).map((exerciseId) => ({
                exerciseId, name: options.exerciseNames?.[exerciseId] ?? exerciseId
              }));
            },
            read(options) {
              readOptions = options;
              if (!options?.omitEmpty) return draft;
              return Object.fromEntries(Object.entries(draft).map(([slot, session]) =>
                [slot, Object.fromEntries(Object.entries(session).filter(([, values]) => values.length))])
                .filter(([, session]) => Object.keys(session).length));
            }
          };
        }
      },
      FitnessQuickExercisePicker: { open({ choose, search }) {
        chooseExercise = choose;
        dialogSearch = search;
        quickDialog = { open: true, close() { this.open = false; } };
        return quickDialog;
      } },
      FitnessOfflineVault: {
        available: options.vaultAvailable ?? (() => true),
        exists: async () => Boolean(saved),
        remove: async () => { saved = undefined; checkpoints = {}; },
        unlock: async () => unlockedVault()
      }
    },
    document,
    navigator: { ...options.navigator, serviceWorker: {
      register: async () => ({ active: {}, update: async () => {} }),
      addEventListener: (event, listener) => workerListeners.set(event, listener),
      ...(media && { controller: { postMessage: (message, [port]) => {
        Promise.resolve(media(plain(message))).then((response) => {
          port.postMessage(response);
          port.close();
        });
      } } })
    } },
    MessageChannel,
    CSS: { escape: (value) => value },
    AbortSignal,
    AbortController,
    crypto,
    structuredClone,
    fetch: async (url, options) => {
      if (url.startsWith("./api/offline-workouts")) assert.equal(options.headers["X-Fitness-Log-Set-Sides"], "1");
      if (url === "./api/offline-workouts?quick=1") assert.equal(options.headers["X-Fitness-Log-Swap-Writes"], "1");
      const request = { url, ...(options.body && { payload: JSON.parse(options.body) }) };
      requests.push(request);
      if (options.method === "PUT") puts.push({ body: options.body, vault: plain(saved) });
      if (!replies.length) throw new Error("Unplanned request");
      const { status, body, beforeReply } = replies.shift();
      await beforeReply?.(options.signal);
      if (!status) throw new Error("No response received");
      return { status, ok: status < 400, json: async () => plain(typeof body === "function" ? body(request.payload) : body) };
    }
  });
  for (const file of ["core.js", "rotation.js", "library.js", "offline-quick.js", "offline-swaps.js"]) vm.runInContext(appScript(file), browser);
  browser.window.FitnessLog.today = () => today;
  saved = options.savedState ? plain(options.savedState) : {
    ...plain(snapshot), version: options.version ?? (options.writeEpoch ? 4 : initialQuick ? 2 : 1),
    plan: browser.window.FitnessLibrary.makePlanExport(plan), exercises: options.exercises ?? [], pending,
    ...(options.unsentDates && { unsentDates: options.unsentDates })
  };
  vm.runInContext(appScript("offline-workouts.js"), browser);
  return {
    snapshot, byId, document, requests, puts, replies, broadcasts,
    edit(workouts, { checkpoint = false } = {}) {
      draft = workouts;
      if (checkpoint) byId("offline-editor").fire("input", { target: { closest: () => true } });
    },
    editorWorkouts: () => plain(draft),
    editorAdditions: (slot) => [...(additions[slot] ?? [])],
    editorReadOptions: () => plain(readOptions),
    choose(exercise) { chooseExercise(exercise); },
    openSwap(source, slot) { chooseSwap(source, { slot, selectedIds: [source.id], recordedIds: [] }, { isConnected: true }); },
    search: (query) => plain(dialogSearch(query)),
    cancelQuick() { quickDialog.close(); },
    removeAddition: (exercise, slot) => removeAddition(exercise, slot),
    confirmRemoval(value) { confirmRemoval = value; },
    confirmations,
    failNextVaultWrite(message, code) { writeError = Object.assign(new Error(message), { code }); },
    restart() {
      return offlinePage(initialWorkouts, initialQuick, pending, exerciseSwaps, media,
        { ...options, savedState: saved, savedDrafts: checkpoints });
    },
    checkpoints: () => plain(checkpoints),
    editSharedCheckpoint(id, workouts) {
      if (!workouts) {
        delete checkpoints[id];
        return;
      }
      checkpoints[id].version = randomUUID();
      checkpoints[id].draft.snapshot.workouts = plain(workouts);
    },
    beforeDraftSave(action) { beforeDraftSave = action; },
    beforeConsumeDraft(action) { beforeConsumeDraft = action; },
    beforeDraftDelete(action) { beforeDraftDelete = action; },
    notifyPageHide: () => windowListeners.get("pagehide")(),
    async resumeDraft() {
      const actions = byId("offline-draft-list").children[0].children.at(-1);
      const resume = actions.children.find((button) => button.textContent === "Resume draft");
      await resume.fire("click");
    },
    setToday(date) { today = date; },
    swapsInEditor: () => loadedSwaps,
    repeatedSource: () => repeated,
    read: () => plain(saved),
    concurrentVaultWrite(edit) {
      saved = plain(edit(plain(saved)));
      vaultRevision += 1;
    },
    changeStoredCopy(replacement) {
      saved = replacement;
      vaultIdentity += 1;
    },
    async notifyVaultChanged() {
      onVaultMessage({ data: "changed" });
      await new Promise(setImmediate);
    },
    notifyFocus: () => windowListeners.get("focus")(),
    notifyWorkerChanged: () => workerListeners.get("controllerchange")(),
    async refresh(updatedSnapshot, listing = { schema_version: 1, exercises: [] }) {
      replies.push({ status: 200, body: { ...snapshot, quickWorkouts: {}, ...updatedSnapshot } },
        { status: 200, body: plan }, { status: 200, body: listing });
      await this.fire("offline-refresh");
    },
    async fire(id, event = "click") {
      await new Promise(setImmediate);
      await byId(id).fire(event);
      while (byId("offline-workspace").inert) await new Promise(setImmediate);
    }
  };
}

test("offline workouts send only the capable iPhone companion to its browser before checking local storage", () => {
  for (const [capability, canOpenBrowser] of [[" FitnessLogBrowserHandoff/1", true],
    ["", false], [" FitnessLogBrowserHandoff/10", false]]) {
    const page = offlinePage({}, undefined, {}, undefined, undefined, {
      navigator: { userAgent: `iPhone FitnessLogiOS/0.1${capability}` },
      vaultAvailable: () => assert.fail("The companion should avoid opening its offline store")
    });
    const link = page.byId("offline-open-browser");
    const status = page.byId("offline-status");
    assert.equal(status.hidden, false);
    assert.equal(link.parentElement.hidden, !canOpenBrowser);
    assert.equal(link.href, canOpenBrowser ? "fitnesslog://browser" : undefined);
    assert.match(status.textContent, canOpenBrowser ? /Safari or the Home Screen app/ : /server address in Safari/);
    assert.equal(page.byId("offline-access").hidden, true);
    assert.equal(page.byId("offline-workspace").hidden, true);
    assert.deepEqual(page.requests, []);
  }
});

test("Safari, the Home Screen app and Android keep the normal offline unlock flow", async () => {
  for (const navigator of [{ userAgent: "iPhone Safari" }, { userAgent: "iPhone", standalone: true },
    { userAgent: "iPhone Safari FitnessLogBrowserHandoff/1" }, { userAgent: "Android Chrome" }]) {
    const page = offlinePage({}, undefined, {}, undefined, undefined, { navigator });
    await new Promise(setImmediate);
    const link = page.byId("offline-open-browser");
    assert.equal(link.parentElement.hidden, true);
    assert.equal(link.href, undefined);
    assert.equal(page.byId("offline-access").hidden, false);
    assert.equal(page.byId("offline-open").textContent, "Unlock workouts");
    await page.fire("offline-open");
    assert.equal(page.byId("offline-workspace").hidden, false);
  }
});

function deferred() {
  let resolve;
  const promise = new Promise((handler) => { resolve = handler; });
  return { promise, resolve };
}

function keyedReceipt(operationId, workouts, {
  appliedRevision = 2, revision = appliedRevision, replayed = false, date = day,
  quickWorkout = null, rotationCompletion = null, exerciseSwaps = {}
} = {}) {
  return {
    operation: { id: operationId, appliedRevision, replayed },
    current: { date, revision, workouts, quickWorkout, rotationCompletion, exerciseSwaps }
  };
}

test("queueing a replacement and reverting it preserves independent sets and requires a keyed baseline", () => {
  const mapped = { sunday: { "floor-push-up": "oedb-1218" } };
  const original = { sunday: { "floor-push-up": [set(4)] } };
  const recorded = { ...original, sunday: { ...original.sunday, "oedb-1218": [set(6)] } };
  const state = { workouts: { [day]: original }, pending: {}, writeEpoch: firstEpoch };
  const queued = queueWorkout(state, day, original, null, undefined, firstEpoch, { exerciseSwaps: mapped, planRevision: 7 });
  assert.deepEqual(plain(queued.pending[day]), { baseline: original, workouts: original, writeEpoch: firstEpoch,
    exerciseSwapsBaseline: {}, exerciseSwaps: mapped, planRevision: 7 });
  assert.equal(queued.unsentDates[day], true);
  assert.throws(() => queueWorkout(state, day, original, null, undefined, null, { exerciseSwaps: mapped, planRevision: 7 }),
    /Refresh the saved plan/);
  const reverted = queueWorkout(queued, day, recorded, null, undefined, firstEpoch, { exerciseSwaps: {}, planRevision: 7 });
  assert.deepEqual(plain(reverted.pending[day]), { baseline: original, workouts: recorded, writeEpoch: firstEpoch });
});

test("a competing replacement opens review and keeping the server choice preserves device sets", async () => {
  const chosen = { sunday: { "floor-push-up": "oedb-1218" } };
  const remote = { sunday: { "floor-push-up": "oedb-1111" } };
  const recorded = { sunday: { "oedb-1218": [set(6)] } };
  const pending = { [day]: { baseline: {}, workouts: recorded, writeEpoch: firstEpoch,
    exerciseSwapsBaseline: {}, exerciseSwaps: chosen, planRevision: 7 } };
  const page = offlinePage({}, {}, pending, undefined, undefined, { writeEpoch: firstEpoch, planRevision: 7 });
  await page.fire("offline-open");
  assert.deepEqual(page.swapsInEditor(), chosen);
  page.replies.push({ status: 409, body: { code: "offline_baseline_conflict" } },
    { status: 200, body: { ...page.snapshot, exerciseSwaps: { [day]: remote } } });
  await page.fire("offline-sync");
  assert.equal(page.byId("offline-conflict-swaps").hidden, false);
  assert.equal(page.byId("offline-conflict-swaps").children.length, 1);
  await page.fire("offline-keep-server");
  assert.deepEqual(page.swapsInEditor(), remote);
  assert.deepEqual(page.read().pending[day], { baseline: {}, workouts: recorded, writeEpoch: firstEpoch });
  page.replies.push({ status: 200, body: ({ operationId }) => keyedReceipt(operationId, recorded, { exerciseSwaps: remote }) });
  await page.fire("offline-sync");
  assert.equal(Object.hasOwn(JSON.parse(page.puts[1].body), "exerciseSwaps"), false);
  assert.deepEqual(page.read().pending, {});
  assert.deepEqual(page.read().workouts[day], recorded);
});

test("an obsolete plan can discard only the replacement edit and requires a fresh plan for more swaps", async () => {
  const recorded = { sunday: { "oedb-1218": [set(6)] } };
  const pending = { [day]: { baseline: {}, workouts: recorded, writeEpoch: firstEpoch,
    exerciseSwapsBaseline: {}, exerciseSwaps: { sunday: { "floor-push-up": "oedb-1218" } }, planRevision: 7 } };
  const page = offlinePage({}, {}, pending, undefined, undefined, { writeEpoch: firstEpoch, planRevision: 7 });
  await page.fire("offline-open");
  page.replies.push({ status: 409, body: { code: "offline_swap_plan_conflict" } });
  await page.fire("offline-sync");
  assert.equal(page.byId("offline-swap-conflict").hidden, false);
  await page.fire("offline-discard-swaps");
  assert.equal(page.read().attempts, undefined);
  assert.equal(page.read().swapNeedsRefresh, true);
  assert.deepEqual(page.read().pending[day], { baseline: {}, workouts: recorded, writeEpoch: firstEpoch });
  page.replies.push({ status: 200, body: ({ operationId }) => keyedReceipt(operationId, recorded) });
  await page.fire("offline-sync");
  await page.refresh({ planRevision: 8 });
  assert.match(page.byId("offline-status").textContent, /plan changed/);
  assert.equal(page.read().swapNeedsRefresh, true);
  await page.refresh({ planRevision: 7 });
  assert.equal(page.read().swapNeedsRefresh, undefined);
});

test("the optional demo download and removal leave the workout vault untouched", async () => {
  const mediaRequests = [];
  let available = false;
  const page = offlinePage({}, undefined, {}, undefined, ({ type, action }) => {
    assert.equal(type, "fitness-offline-media");
    mediaRequests.push(action);
    if (action !== "status") available = action === "download";
    return { ok: true, supported: true, available, bytes: 8 * 1_048_576, models: 23 };
  });
  await page.fire("offline-open");
  assert.deepEqual(mediaRequests, []);
  const initialVault = page.read();
  page.byId("offline-demo-pack").open = true;
  await page.fire("offline-demo-pack", "toggle");
  assert.deepEqual(mediaRequests, ["status"]);
  assert.match(page.byId("offline-demo-size").textContent, /23 form demos.*8 MiB/);
  assert.equal(page.byId("offline-demo-save").hidden, false);
  assert.equal(page.byId("offline-demo-save").textContent, "Save 3D demos");
  assert.equal(page.byId("offline-demo-remove").hidden, true);

  await page.fire("offline-demo-save");
  assert.equal(page.byId("offline-demo-save").hidden, true);
  assert.equal(page.byId("offline-demo-remove").hidden, false);
  assert.match(page.byId("offline-demo-status").textContent, /ready to use offline/);
  await page.fire("offline-demo-remove");
  assert.match(page.byId("offline-demo-status").textContent, /demos removed/);
  assert.deepEqual(mediaRequests, ["status", "download", "remove"]);
  assert.deepEqual(page.read(), initialVault);
  assert.deepEqual(page.requests, []);
  assert.equal(page.byId("offline-workspace").inert, false);
});

test("an earlier demo download offers an explicit update and removal until the current pack is ready", async () => {
  const mediaRequests = [];
  let downloadAttempts = 0;
  const page = offlinePage({}, undefined, {}, undefined, ({ action }) => {
    mediaRequests.push(action);
    if (action === "download" && ++downloadAttempts === 1) return { ok: false, error: "Try again while connected." };
    return { ok: true, supported: true, available: action === "download", retained: action === "status", bytes: 8, models: 1 };
  });
  await page.fire("offline-open");
  assert.deepEqual(mediaRequests, []);
  const initialVault = page.read();
  page.byId("offline-demo-pack").open = true;
  await page.fire("offline-demo-pack", "toggle");
  assert.deepEqual(mediaRequests, ["status"]);

  const save = page.byId("offline-demo-save");
  const remove = page.byId("offline-demo-remove");
  const status = page.byId("offline-demo-status");
  assert.equal(save.hidden, false);
  assert.equal(save.textContent, "Update 3D demos");
  assert.equal(remove.hidden, false);
  assert.match(status.textContent, /Update 3D demos to use the current pack offline/);

  save.focus();
  await page.fire("offline-demo-save");
  assert.equal(save.hidden, false);
  assert.equal(save.disabled, false);
  assert.equal(save.textContent, "Update 3D demos");
  assert.equal(remove.hidden, false);
  assert.equal(page.document.activeElement, save);
  assert.match(status.textContent, /Try again while connected/);

  await page.fire("offline-demo-save");
  assert.equal(save.hidden, true);
  assert.equal(remove.hidden, false);
  assert.equal(page.document.activeElement, remove);
  assert.match(status.textContent, /ready to use offline/);
  assert.deepEqual(mediaRequests, ["status", "download", "download"]);
  assert.deepEqual(page.read(), initialVault);
  assert.deepEqual(page.requests, []);
});

test("an earlier demo download can be removed when the current pack is unsupported", async () => {
  const mediaRequests = [];
  const page = offlinePage({}, undefined, {}, undefined, ({ action }) => {
    mediaRequests.push(action);
    return { ok: true, supported: false, available: false, retained: action === "status", bytes: 0, models: 0 };
  });
  await page.fire("offline-open");
  const initialVault = page.read();
  const disclosure = page.byId("offline-demo-pack");
  const summary = page.byId("demo-details-summary");
  disclosure.querySelector = (selector) => selector === "summary" ? summary : null;
  disclosure.open = true;
  await page.fire("offline-demo-pack", "toggle");
  const save = page.byId("offline-demo-save");
  const remove = page.byId("offline-demo-remove");
  const status = page.byId("offline-demo-status");
  assert.equal(save.hidden, true);
  assert.equal(remove.hidden, false);
  assert.match(status.textContent, /refresh the saved plan/);
  await page.fire("offline-demo-save");
  assert.deepEqual(mediaRequests, ["status"]);

  remove.focus();
  await page.fire("offline-demo-remove");
  assert.deepEqual(mediaRequests, ["status", "remove"]);
  assert.equal(save.hidden, true);
  assert.equal(remove.hidden, true);
  assert.equal(page.document.activeElement, summary);
  assert.match(status.textContent, /Downloaded 3D demos removed/);
  assert.deepEqual(page.read(), initialVault);
  assert.deepEqual(page.requests, []);
});

test("failed demo downloads leave workout editing usable and offer a retry", async () => {
  const downloadStarted = deferred();
  const result = deferred();
  const page = offlinePage({}, undefined, {}, undefined, ({ action }) => {
    if (action === "download") {
      downloadStarted.resolve();
      return result.promise;
    }
    return { ok: true, supported: true, available: false, bytes: 8 * 1_048_576, models: 23 };
  });
  await page.fire("offline-open");
  page.byId("offline-demo-pack").open = true;
  await page.fire("offline-demo-pack", "toggle");
  const download = page.fire("offline-demo-save");
  await downloadStarted.promise;
  assert.match(page.byId("offline-demo-status").textContent, /Downloading/);
  assert.equal(page.byId("offline-demo-save").disabled, true);
  assert.equal(page.byId("offline-workspace").inert, false);
  result.resolve({ ok: false, error: "Check your connection and storage, then try again." });
  await download;
  assert.equal(page.byId("offline-demo-save").disabled, false);
  assert.equal(page.byId("offline-demo-save").hidden, false);
  assert.match(page.byId("offline-demo-status").textContent, /Check your connection/);
});

test("forgetting an offline copy also requests removal of the optional demo pack", async () => {
  const removal = deferred();
  const page = offlinePage({}, undefined, {}, undefined, ({ action }) => {
    removal.resolve(action);
    return { ok: true, supported: true, available: false, bytes: 8 * 1_048_576, models: 23 };
  });
  await page.fire("offline-remove");
  assert.equal(await removal.promise, "remove");
  assert.match(page.byId("offline-status").textContent, /Offline copy removed/);
  assert.deepEqual(page.broadcasts, ["changed"]);
});

test("another tab's removal clears private DOM data while ordinary vault revisions leave the draft open", async () => {
  const storedWorkout = { sunday: { "floor-push-up": [set(4)] } };
  const draftWorkout = { sunday: { "floor-push-up": [set(12)] } };
  const page = offlinePage({ [day]: storedWorkout });
  await page.fire("offline-open");
  page.edit(draftWorkout);
  page.concurrentVaultWrite((copy) => copy);
  await page.notifyVaultChanged();
  assert.equal(page.byId("offline-workspace").hidden, false);
  assert.deepEqual(page.editorWorkouts(), draftWorkout);

  page.changeStoredCopy(undefined);
  await page.notifyVaultChanged();
  assert.equal(page.byId("offline-workspace").hidden, true);
  assert.deepEqual(page.editorWorkouts(), {});
  assert.equal(page.byId("offline-open").textContent, "Prepare offline workouts");
  assert.match(page.byId("offline-status").textContent, /removed in another tab/);
  assert.deepEqual(page.puts, []);
});

test("foregrounding detects a replacement even without a removal message", async () => {
  const page = offlinePage({ [day]: { sunday: { "floor-push-up": [set(4)] } } });
  await page.fire("offline-open");
  page.changeStoredCopy(page.read());
  await page.notifyFocus();
  assert.equal(page.byId("offline-workspace").hidden, true);
  assert.deepEqual(page.editorWorkouts(), {});
  assert.equal(page.byId("offline-open").textContent, "Unlock workouts");
  assert.match(page.byId("offline-status").textContent, /replaced in another tab/);
});

test("removal during a sync aborts the request and prevents another upload or vault write", async () => {
  const workout = { sunday: { "floor-push-up": [set(4)] } };
  const page = offlinePage({}, undefined, {
    [day]: { baseline: {}, workouts: workout, writeEpoch: firstEpoch },
    [secondDay]: { baseline: {}, workouts: workout, writeEpoch: firstEpoch }
  }, undefined, undefined, { writeEpoch: firstEpoch });
  await page.fire("offline-open");
  const capturedSignal = deferred();
  const release = deferred();
  page.replies.push({ status: 200,
    body: ({ operationId }) => keyedReceipt(operationId, workout),
    beforeReply(signal) {
      capturedSignal.resolve(signal);
      return release.promise;
    } });
  const sync = page.fire("offline-sync");
  const signal = await capturedSignal.promise;
  assert.equal(signal.aborted, false);
  page.changeStoredCopy(undefined);
  await page.notifyVaultChanged();
  assert.equal(signal.aborted, true);
  release.resolve();
  await sync;
  assert.equal(page.puts.length, 1);
  assert.equal(page.byId("offline-workspace").hidden, true);
  assert.match(page.byId("offline-status").textContent, /removed in another tab/);
});

test("the open demo panel recognizes a replacement service worker without relocking", async () => {
  let supported = false;
  const page = offlinePage({}, undefined, {}, undefined, ({ action }) => {
    assert.equal(action, "status");
    return { ok: true, supported, available: false, bytes: 8 * 1_048_576, models: 23 };
  });
  await page.fire("offline-open");
  page.byId("offline-demo-pack").open = true;
  await page.fire("offline-demo-pack", "toggle");
  assert.equal(page.byId("offline-demo-save").hidden, true);
  assert.match(page.byId("offline-demo-status").textContent, /refresh the saved plan/);
  supported = true;
  await page.notifyWorkerChanged();
  assert.equal(page.byId("offline-workspace").hidden, false);
  assert.equal(page.byId("offline-demo-save").hidden, false);
});

function demoPackV2({ supported = true, available = false, retained = false, bytes = 2 * 1_048_576, models = 2,
  limitBytes = 32 * 1_048_576, savedAvailable = false, savedBytes = 0, savedModels = 0, savedAll = false } = {}) {
  return { ok: true, supported, available, retained, bytes, models, limitBytes,
    savedAvailable, savedBytes, savedModels, savedAll };
}

test("the scoped demo selector quotes saved routines and submits public clip IDs only", async () => {
  const mediaRequests = [];
  const page = offlinePage({}, undefined, {}, undefined, ({ action, selection }) => {
    mediaRequests.push({ action, selection });
    if (action === "download") return demoPackV2({ available: true, savedAvailable: true, savedBytes: 640 * 1024, savedModels: 1,
      bytes: 640 * 1024, models: 1 });
    if (selection === undefined) return { ok: true, supported: true, available: false, bytes: 18 * 1_048_576, models: 63 };
    if (selection === null) return demoPackV2({ bytes: 18 * 1_048_576, models: 63 });
    if (selection.length === 1) return demoPackV2({ bytes: 640 * 1024, models: 1 });
    return demoPackV2();
  }, {
    plan: { routines: [
      { id: "private-push-day", name: "Private push-day label", exercises: [{ exerciseId: "floor-push-up", sets: 3, reps: 6 }] },
      { id: "private-knee-day", name: "Private knee-day label", exercises: [
        { exerciseId: "hip-hinge", sets: 3, reps: 6 },
        { exerciseId: "oedb-1203", sets: 3, reps: 6 }
      ] }
    ], rotation: null },
    demoExercises: [{ id: "hip-hinge", name: "Hip Hinge", demoVariant: { clip: "kickstand-hip-hinge" } }],
    detailedDemos: ["floor-push-up", "hip-hinge", "kickstand-hip-hinge", "public-calf-raise"],
    demoAliases: { "oedb-1203": "public-calf-raise" },
    exercises: [{ id: "oedb-1203", name: "Calf Raise" }]
  });
  await page.fire("offline-open");
  const initialVault = page.read();
  page.byId("offline-demo-pack").open = true;
  await page.fire("offline-demo-pack", "toggle");
  const scope = page.byId("offline-demo-scope");
  assert.equal(page.byId("offline-demo-selection").hidden, false);
  assert.equal(scope.value, "saved");
  assert.match(page.byId("offline-demo-size").textContent, /2 model files.*2 MiB/);
  assert.deepEqual(mediaRequests, [
    { action: "status", selection: null },
    { action: "status", selection: ["floor-push-up", "hip-hinge", "kickstand-hip-hinge", "public-calf-raise"] }
  ]);
  assert.deepEqual(scope.children[2].children.map(({ textContent }) => textContent), ["Private push-day label", "Private knee-day label"]);

  scope.value = "routine:private-push-day";
  await page.fire("offline-demo-scope", "change");
  assert.match(page.byId("offline-demo-size").textContent, /1 model file.*640 KiB/);
  const save = page.byId("offline-demo-save");
  save.focus();
  await page.fire("offline-demo-save");
  assert.deepEqual(mediaRequests.slice(-3), [
    { action: "status", selection: ["floor-push-up"] },
    { action: "status", selection: ["floor-push-up"] },
    { action: "download", selection: ["floor-push-up"] }
  ]);
  assert.equal(page.document.activeElement, page.byId("offline-demo-remove"));
  assert.equal(page.byId("offline-demo-save").hidden, true);
  assert.match(page.byId("offline-demo-status").textContent, /ready to use offline/);
  await page.fire("offline-lock");
  assert.equal(scope.children.length, 0);
  assert.equal(page.byId("offline-demo-selection").hidden, true);
  assert.deepEqual(page.read(), initialVault);
  assert.deepEqual(page.requests, []);
});

for (const limitMiB of [24, 32]) {
  test(`the demo selector retains a saved full pack and follows the worker's ${limitMiB} MiB limit`, async () => {
    let sizeMiB = 25;
    const page = offlinePage({}, undefined, {}, undefined, ({ selection }) => {
      const limitBytes = limitMiB * 1_048_576;
      if (selection === null || selection === undefined) return demoPackV2({ supported: sizeMiB <= limitMiB,
        retained: true, savedAll: true, bytes: sizeMiB * 1_048_576, models: 70, limitBytes });
      return demoPackV2({ retained: true, limitBytes });
    }, { detailedDemos: ["floor-push-up"] });
    await page.fire("offline-open");
    page.byId("offline-demo-pack").open = true;
    await page.fire("offline-demo-pack", "toggle");
    const scope = page.byId("offline-demo-scope");
    assert.equal(scope.value, "all");
    assert.match(page.byId("offline-demo-size").textContent, /70 model files.*25 MiB/);
    assert.equal(page.byId("offline-demo-save").hidden, 25 > limitMiB);
    assert.equal(page.byId("offline-demo-remove").hidden, false);

    sizeMiB = limitMiB + 1;
    await page.fire("offline-demo-scope", "change");
    assert.match(page.byId("offline-demo-status").textContent, new RegExp(`exceeds the ${limitMiB} MiB download limit`, "i"));
    assert.equal(page.byId("offline-demo-save").hidden, true);
    assert.equal(page.byId("offline-demo-remove").hidden, false);

    scope.value = "saved";
    await page.fire("offline-demo-scope", "change");
    assert.equal(page.byId("offline-demo-save").hidden, false);
    assert.equal(page.byId("offline-demo-save").textContent, "Update 3D demos");
  });
}

test("an older worker can never widen a pending subset to the whole library", async () => {
  const calls = [];
  let scoped = true;
  const page = offlinePage({}, undefined, {}, undefined, ({ action }) => {
    calls.push(action);
    return scoped ? demoPackV2() : { ok: true, supported: true, available: false, bytes: 8, models: 1 };
  }, { detailedDemos: ["floor-push-up"] });
  await page.fire("offline-open");
  page.byId("offline-demo-pack").open = true;
  await page.fire("offline-demo-pack", "toggle");
  assert.equal(page.byId("offline-demo-scope").value, "saved");
  scoped = false;
  await page.fire("offline-demo-save");
  assert.deepEqual(calls, ["status", "status", "status"]);
  assert.match(page.byId("offline-demo-status").textContent, /refresh the saved plan/i);
});

test("switching scope during a quote keeps the newer selection and does not replace the pack", async () => {
  const pendingAll = deferred();
  const quotingAll = deferred();
  const calls = [];
  let holdAll = false;
  const page = offlinePage({}, undefined, {}, undefined, ({ action, selection }) => {
    calls.push(action);
    const saved = { savedAvailable: true, savedBytes: 2 * 1_048_576, savedModels: 1 };
    if (selection !== null) return demoPackV2({ ...saved, available: true, models: 1 });
    if (!holdAll) return demoPackV2({ ...saved, bytes: 20 * 1_048_576, models: 65 });
    quotingAll.resolve();
    return pendingAll.promise;
  }, { detailedDemos: ["floor-push-up"] });
  await page.fire("offline-open");
  const original = page.read();
  page.byId("offline-demo-pack").open = true;
  await page.fire("offline-demo-pack", "toggle");
  const scope = page.byId("offline-demo-scope");
  assert.equal(scope.value, "saved");
  assert.equal(page.byId("offline-demo-save").hidden, true);

  holdAll = true;
  scope.value = "all";
  const older = page.fire("offline-demo-scope", "change");
  await quotingAll.promise;
  assert.equal(page.byId("offline-demo-save").disabled, true);
  scope.value = "saved";
  await page.fire("offline-demo-scope", "change");
  pendingAll.resolve(demoPackV2({ bytes: 20 * 1_048_576, models: 65 }));
  await older;
  assert.equal(scope.value, "saved");
  assert.match(page.byId("offline-demo-size").textContent, /1 model file.*2 MiB/);
  assert.match(page.byId("offline-demo-status").textContent, /ready to use offline/);
  assert.equal(page.byId("offline-demo-saved").hidden, true);
  assert.deepEqual(calls, Array(4).fill("status"));
  assert.deepEqual(page.read(), original);
});

test("refresh upgrades a legacy copy and unlock restores swaps for the selected date", async () => {
  const page = offlinePage();
  const substitutions = { sunday: { "floor-push-up": "shallow-wall-push-up" } };
  page.setToday(secondDay);
  await page.fire("offline-open");
  assert.equal(page.read().version, 1);
  assert.deepEqual(page.swapsInEditor(), {});

  await page.refresh({ exerciseSwaps: { [day]: substitutions } });
  assert.equal(page.requests[0].url, "./api/offline-workouts?quick=1");
  assert.equal(page.read().version, 5);
  assert.deepEqual(page.read().exerciseSwaps, { [day]: substitutions });
  assert.deepEqual(page.swapsInEditor(), {});
  page.byId("offline-date").value = day;
  await page.fire("offline-date", "change");
  assert.deepEqual(page.swapsInEditor(), substitutions);

  await page.fire("offline-lock");
  assert.equal(page.swapsInEditor(), undefined);
  await page.fire("offline-open");
  assert.deepEqual(page.swapsInEditor(), substitutions);
  await page.refresh({ exerciseSwaps: [] });
  assert.match(page.byId("offline-status").textContent, /substitutions could not be prepared/);
  assert.deepEqual(page.read().exerciseSwaps, { [day]: substitutions });

  await page.refresh({});
  assert.deepEqual(page.read().exerciseSwaps, {});
  assert.deepEqual(page.swapsInEditor(), {});
});

test("only supported server catalog versions can update a saved offline plan", async () => {
  const exerciseId = "recorded-timed-hold";
  const workout = { sunday: { [exerciseId]: [{ durationSeconds: 30, resistance: "bodyweight" }] } };
  const pending = { [day]: { baseline: {}, workouts: workout } };
  const page = offlinePage({}, {}, pending);
  await page.fire("offline-open");
  const before = page.read();
  for (const schema_version of [3, "2"]) {
    await page.refresh({}, { schema_version, exercises: [] });
    assert.match(page.byId("offline-status").textContent, /Close all Fitness Log tabs, reopen while connected/);
    assert.deepEqual(page.read(), before);
  }
  const retired = { [exerciseId]: "Historical timed hold" };
  const tracking = { [exerciseId]: { tracking_type: "time", load_mode: "bodyweight" } };
  await page.refresh({}, { schema_version: 2, exercises: [], retired, retired_tracking: tracking });
  assert.match(page.byId("offline-status").textContent, /Saved plan and workout history refreshed/);
  assert.equal(page.read().version, 5);
  assert.equal(page.read().exercises.version, 1);
  assert.deepEqual(page.read().exercises.retired, retired);
  assert.deepEqual(page.read().exercises.retired_tracking, tracking);
  assert.deepEqual(page.read().pending, pending);
  await page.fire("offline-lock");
  await page.fire("offline-open");
  assert.deepEqual(page.read().pending, pending);
  assert.deepEqual(page.read().exercises.retired_tracking, tracking);
});

test("replacement set IDs sync normally without writing or discarding the saved substitution", async () => {
  const substitutions = { [day]: { sunday: { "floor-push-up": "shallow-wall-push-up" } } };
  const page = offlinePage({}, {}, {}, substitutions);
  const workouts = { sunday: { "shallow-wall-push-up": [set(12)] } };
  await page.fire("offline-open");
  assert.deepEqual(page.swapsInEditor(), substitutions[day]);
  page.edit(workouts);
  await page.fire("offline-editor", "submit");
  await page.fire("offline-lock");
  await page.fire("offline-open");
  assert.deepEqual(page.read().pending[day], { baseline: {}, workouts });
  assert.deepEqual(page.swapsInEditor(), substitutions[day]);

  page.replies.push({ status: 0 }, { status: 200, body: { date: day, workouts, revision: 1 } });
  await page.fire("offline-sync");
  assert.deepEqual(page.read().pending[day], { baseline: {}, workouts });
  await page.fire("offline-sync");
  assert.deepEqual(page.requests[0], page.requests[1]);
  assert.deepEqual(page.requests[0].payload, {
    installation: page.snapshot.installation, timezone: page.snapshot.timezone, date: day, baseline: {}, workouts
  });
  assert.deepEqual(page.read().pending, {});
  assert.deepEqual(page.read().workouts, { [day]: workouts });
  assert.deepEqual(page.read().exerciseSwaps, substitutions);
  assert.deepEqual(page.swapsInEditor(), substitutions[day]);
});

test("a stale rotation completion requires explicit discard and retains merged sets after a lost response", async () => {
  const initial = { sunday: { row: [set(4)], pull: [set(3)] } };
  const local = { sunday: { row: [set(8)], pull: [set(3)] } };
  const remote = { sunday: { row: [set(4)], pull: [set(6)] } };
  const merged = { sunday: { row: [set(8)], pull: [set(6)] } };
  const page = offlinePage({ [day]: initial });
  await page.fire("offline-open");
  assert.equal(page.byId("offline-mark-rotation").hidden, false);
  page.byId("offline-routine").value = "";
  await page.fire("offline-routine", "change");
  assert.equal(page.byId("offline-mark-rotation").hidden, true);
  await page.fire("offline-show-rotation");
  assert.equal(page.byId("offline-mark-rotation").hidden, false);
  page.edit(local);
  await page.fire("offline-mark-rotation");
  assert.deepEqual(page.read().pending[day], { baseline: initial, workouts: local, rotationCompletion: firstMarker });
  page.replies.push({ status: 409, body: { error: "Sets changed" } },
    { status: 200, body: { ...page.snapshot, workouts: { [day]: remote } } }, { status: 0 });
  await page.fire("offline-sync");
  assert.equal(page.requests.length, 3);
  assert.deepEqual(page.read().pending[day], { baseline: remote, workouts: merged, rotationCompletion: firstMarker });
  page.replies.push({ status: 409, body: { code: "rotation_conflict", error: "Rotation changed" } });
  await page.fire("offline-sync");
  assert.deepEqual(page.requests[3], page.requests[2]);
  assert.equal(page.byId("offline-rotation-conflict").hidden, false);
  assert.deepEqual(page.read().pending[day].rotationCompletion, firstMarker);
  await page.fire("offline-discard-rotation");
  assert.deepEqual(page.read().pending[day], { baseline: remote, workouts: merged });
  assert.equal(page.byId("offline-mark-rotation").hidden, true);
  page.replies.push({ status: 200, body: { date: day, workouts: merged, revision: 3 } });
  await page.fire("offline-sync");
  assert.equal(Object.hasOwn(page.requests.at(-1).payload, "rotationCompletion"), false);
  assert.deepEqual(page.requests.at(-1).payload.workouts, merged);
  assert.deepEqual(page.read().pending, {});
});

test("an encrypted completion advances the next offline day and only a matching receipt clears it", async () => {
  const page = offlinePage();
  await page.fire("offline-open");
  await page.fire("offline-mark-rotation");
  await page.fire("offline-lock");
  page.setToday(secondDay);
  await page.fire("offline-open");
  assert.equal(page.byId("offline-mark-rotation").hidden, true);
  page.byId("offline-date").value = secondDay;
  await page.fire("offline-date", "change");
  await page.fire("offline-mark-rotation");
  assert.deepEqual(page.read().pending[secondDay], { baseline: {}, workouts: {}, rotationCompletion: secondMarker });
  page.replies.push(
    { status: 200, body: { date: day, workouts: {}, revision: 1, rotationCompletion: firstMarker } },
    { status: 200, body: { date: secondDay, workouts: {}, revision: 2, rotationCompletion: firstMarker } }
  );
  await page.fire("offline-sync");
  assert.deepEqual(page.read().rotationProgress.completions, { [day]: firstMarker });
  assert.deepEqual(page.read().pending[secondDay].rotationCompletion, secondMarker);
  assert.match(page.byId("offline-status").textContent, /invalid sync receipt/);
  page.replies.push({ status: 200, body: { date: secondDay, workouts: {}, revision: 2, rotationCompletion: secondMarker } });
  await page.fire("offline-sync");
  assert.deepEqual(page.requests[1], page.requests[2]);
  assert.deepEqual(page.read().rotationProgress.completions, { [day]: firstMarker, [secondDay]: secondMarker });
  assert.deepEqual(page.read().pending, {});
});

test("keeping conflicting server sets leaves the explicitly queued completion intact", async () => {
  const initial = { sunday: { row: [set(4)] } };
  const local = { sunday: { row: [set(8)] } };
  const remote = { sunday: { row: [set(6)] } };
  const page = offlinePage({ [day]: initial });
  await page.fire("offline-open");
  page.edit(local);
  await page.fire("offline-mark-rotation");
  page.replies.push({ status: 409, body: { error: "Sets changed" } },
    { status: 200, body: { ...page.snapshot, workouts: { [day]: remote } } });
  await page.fire("offline-sync");
  assert.equal(page.byId("offline-conflict").hidden, false);
  assert.equal(page.byId("offline-rotation-conflict").hidden, true);
  await page.fire("offline-keep-server");
  assert.deepEqual(page.read().pending[day], { baseline: remote, workouts: remote, rotationCompletion: firstMarker });
  page.replies.push({ status: 200, body: { date: day, workouts: remote, revision: 3, rotationCompletion: firstMarker } });
  await page.fire("offline-sync");
  assert.deepEqual(page.read().workouts, { [day]: remote });
  assert.deepEqual(page.read().pending, {});
});

test("zero RIR and an independent RPE survive offline conflict review and exact sync replay", async () => {
  const baseline = { sunday: { row: [{ ...set(8), rpe: 6, rir: 2 }] } };
  const local = { sunday: { row: [{ ...set(8), rpe: 7.5, rir: 0 }] } };
  const remote = { sunday: { row: [{ ...set(8), rpe: 8.5, rir: 1 }] } };
  const page = offlinePage({ [day]: baseline });
  await page.fire("offline-open");
  page.edit(local);
  await page.fire("offline-editor", "submit");
  await page.fire("offline-lock");
  await page.fire("offline-open");
  assert.deepEqual(page.read().pending[day], { baseline, workouts: local });

  page.replies.push({ status: 409, body: { error: "Sets changed" } },
    { status: 200, body: { ...page.snapshot, workouts: { [day]: remote } } });
  await page.fire("offline-sync");
  assert.deepEqual(page.requests[0].payload.workouts, local);
  assert.equal(page.byId("offline-conflict").hidden, false);
  const [, localDisplay, remoteDisplay] = page.byId("offline-conflict-sets").children[0].children;
  assert.match(localDisplay.textContent, /RPE 7\.5/);
  assert.match(localDisplay.textContent, /RIR 0/);
  assert.match(remoteDisplay.textContent, /RPE 8\.5/);
  assert.match(remoteDisplay.textContent, /RIR 1/);

  await page.fire("offline-keep-device");
  assert.deepEqual(page.read().pending[day], { baseline: remote, workouts: local });
  page.replies.push({ status: 0 });
  await page.fire("offline-sync");
  assert.deepEqual(page.read().pending[day], { baseline: remote, workouts: local });
  const retry = page.requests.at(-1);
  assert.deepEqual(retry.payload, {
    installation: page.snapshot.installation, timezone: page.snapshot.timezone, date: day,
    baseline: remote, workouts: local
  });
  page.replies.push({ status: 200, body: { date: day, workouts: local, revision: 3 } });
  await page.fire("offline-sync");
  assert.deepEqual(page.requests.at(-1), retry);
  assert.deepEqual(page.read().workouts, { [day]: local });
  assert.deepEqual(page.read().pending, {});
});

test("independent devices add sets to the same scheduled exercise and a merged retry is exact", async () => {
  const workout = (reps) => ({ sunday: { "floor-push-up": reps.map(set) } });
  const baseline = workout([8]);
  const macSets = workout([8, 10]);
  const phoneSets = workout([8, 12]);
  const merged = workout([8, 10, 12]);
  const mac = offlinePage({ [day]: baseline });
  const phone = offlinePage({ [day]: baseline });
  for (const [page, workouts] of [[mac, macSets], [phone, phoneSets]]) {
    await page.fire("offline-open");
    page.edit(workouts);
    await page.fire("offline-editor", "submit");
    assert.deepEqual(page.read().unsentDates, { [day]: true });
  }
  mac.replies.push({ status: 200, body: { date: day, workouts: macSets, revision: 2 } });
  await mac.fire("offline-sync");
  assert.deepEqual(mac.read().pending, {});

  await phone.refresh({ workouts: { [day]: macSets } });
  assert.deepEqual(phone.read().pending[day], { baseline, workouts: phoneSets });
  assert.deepEqual(phone.read().unsentDates, { [day]: true });
  phone.replies.push({ status: 409, body: { error: "Sets changed" } },
    { status: 200, body: { ...phone.snapshot, workouts: { [day]: macSets } } }, { status: 0 });
  await phone.fire("offline-sync");
  assert.equal(phone.byId("offline-conflict").hidden, true);
  assert.deepEqual(phone.read().unsentDates, { [day]: false });
  assert.deepEqual(phone.read().pending[day], { baseline: macSets, workouts: merged });
  const sent = phone.requests.at(-1);
  assert.deepEqual(sent.payload, {
    installation: phone.snapshot.installation, timezone: phone.snapshot.timezone, date: day,
    baseline: macSets, workouts: merged
  });

  await phone.fire("offline-lock");
  await phone.fire("offline-open");
  phone.replies.push({ status: 200, body: { date: day, workouts: merged, revision: 3 } });
  await phone.fire("offline-sync");
  assert.deepEqual(phone.requests.at(-1), sent);
  assert.deepEqual(phone.read().pending, {});
  assert.deepEqual(phone.read().workouts, { [day]: merged });
});

test("a lost receipt and a divergent correction are kept for explicit review", async () => {
  const workout = (reps) => ({ sunday: { "floor-push-up": reps.map(set) } });
  const baseline = workout([8]);
  const submitted = workout([8, 10]);
  const corrected = workout([8, 11]);
  const phone = offlinePage({ [day]: baseline });
  await phone.fire("offline-open");
  phone.edit(submitted);
  await phone.fire("offline-editor", "submit");
  phone.replies.push({ status: 0 });
  await phone.fire("offline-sync");
  const lost = phone.requests.at(-1);
  assert.deepEqual(phone.read().unsentDates, { [day]: false });
  assert.deepEqual(phone.read().pending[day], { baseline, workouts: submitted });

  await phone.fire("offline-lock");
  await phone.fire("offline-open");
  phone.replies.push({ status: 409, body: { error: "Was accepted and then corrected" } },
    { status: 200, body: { ...phone.snapshot, workouts: { [day]: corrected } } });
  await phone.fire("offline-sync");
  assert.deepEqual(phone.requests.slice(0, 2), [lost, lost]);
  assert.equal(phone.requests.length, 3);
  assert.equal(phone.byId("offline-conflict").hidden, false);
  assert.deepEqual(phone.read().pending[day], { baseline, workouts: submitted });
  await phone.fire("offline-keep-server");
  assert.deepEqual(phone.read().pending, {});
  assert.deepEqual(phone.read().workouts, { [day]: corrected });
});

test("legacy queued workouts require review when same-exercise tails could have been sent already", async () => {
  const baseline = { sunday: { row: [set(8)] } };
  const local = { sunday: { row: [set(8), set(12)] } };
  const remote = { sunday: { row: [set(8), set(10)] } };
  const phone = offlinePage({ [day]: baseline }, undefined, { [day]: { baseline, workouts: local } });
  await phone.fire("offline-open");
  phone.replies.push({ status: 409, body: { error: "Sets changed" } },
    { status: 200, body: { ...phone.snapshot, workouts: { [day]: remote } } });
  await phone.fire("offline-sync");
  assert.equal(phone.byId("offline-conflict").hidden, false);
  assert.equal(phone.requests.length, 2);
  assert.deepEqual(phone.read().pending[day], { baseline, workouts: local });
});

test("reviewing another exercise does not make an uncertain set safe to append in the next retry", async () => {
  const workout = (row, pull) => ({ sunday: { row: row.map(set), pull: [set(pull)] } });
  const baseline = workout([8], 3);
  const local = workout([8, 10], 4);
  const remote = workout([8], 5);
  const phone = offlinePage({ [day]: baseline }, undefined, { [day]: { baseline, workouts: local } });
  await phone.fire("offline-open");
  phone.replies.push({ status: 409, body: { error: "Sets changed" } },
    { status: 200, body: { ...phone.snapshot, workouts: { [day]: remote } } });
  await phone.fire("offline-sync");
  assert.equal(phone.byId("offline-conflict-sets").children.length, 1);
  await phone.fire("offline-keep-server");
  const reviewed = { baseline: remote, workouts: workout([8, 10], 5) };
  assert.deepEqual(phone.read().pending[day], reviewed);
  assert.deepEqual(phone.read().unsentDates, { [day]: false });

  phone.replies.push({ status: 409, body: { error: "Another device added a row set" } },
    { status: 200, body: { ...phone.snapshot, workouts: { [day]: workout([8, 11], 5) } } });
  await phone.fire("offline-sync");
  assert.equal(phone.requests.length, 4);
  assert.equal(phone.byId("offline-conflict").hidden, false);
  assert.deepEqual(phone.read().pending[day], reviewed);
});

test("a lost keyed request stays byte-identical across saved plan refresh and browser restart", async () => {
  const workout = (reps) => ({ sunday: { "floor-push-up": reps.map(set) } });
  const baseline = workout([8]);
  const submitted = workout([8, 10]);
  const corrected = workout([8, 11]);
  const quickBefore = { slot: "sunday", exercises: [{ exerciseId: "floor-push-up", name: "Fixture push-up" }] };
  const quickAfter = { ...quickBefore, exercises: [{ exerciseId: "floor-push-up", name: "Later server label" }] };
  const laterSwaps = { sunday: { "floor-push-up": "shallow-wall-push-up" } };
  const page = offlinePage({ [day]: baseline }, { [day]: quickBefore }, {}, undefined, undefined,
    { writeEpoch: firstEpoch });
  await page.fire("offline-open");
  await page.fire("offline-quick-action");
  page.edit(submitted);
  await page.fire("offline-editor", "submit");
  page.replies.push({ status: 0 });
  page.byId("offline-sync").focus();
  await page.fire("offline-sync");

  const [first] = page.puts;
  assert.equal(page.puts.length, 1);
  assert.equal(first.vault.attempts[day], first.body);
  const request = JSON.parse(first.body);
  assert.match(request.operationId, /^\d{13}\.[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/);
  assert.equal(request.writeEpoch, firstEpoch);
  assert.deepEqual(request.workouts, submitted);
  assert.deepEqual(request.quickWorkout, quickBefore);
  assert.equal(page.byId("offline-save").disabled, true);
  assert.equal(page.document.activeElement, page.byId("offline-sync"));
  assert.equal(page.byId("offline-sets").inert, true);
  assert.equal(page.byId("offline-quick-action").disabled, true);

  const pending = page.read().pending;
  page.choose({ id: "glute-bridge", name: "Stale picker callback" });
  page.edit(workout([99]));
  await page.fire("offline-editor", "submit");
  assert.deepEqual(page.read().pending, pending);
  assert.equal(page.read().attempts[day], first.body);
  assert.equal(page.puts.length, 1);

  await page.refresh({ writeEpoch: nextEpoch, workouts: { [day]: submitted }, quickWorkouts: { [day]: quickBefore } });
  assert.equal(page.read().writeEpoch, nextEpoch);
  assert.equal(page.read().pending[day].writeEpoch, firstEpoch);
  assert.equal(page.read().attempts[day], first.body);
  await page.fire("offline-lock");

  const recovered = page.restart();
  await recovered.fire("offline-open");
  assert.equal(recovered.byId("offline-save").disabled, true);
  recovered.replies.push({ status: 200, body: keyedReceipt("different-operation", corrected) });
  recovered.byId("offline-sync").focus();
  await recovered.fire("offline-sync");
  assert.equal(recovered.puts[0].body, first.body);
  assert.equal(recovered.read().attempts[day], first.body);
  assert.deepEqual(recovered.read().pending, pending);
  assert.equal(recovered.document.activeElement, recovered.byId("offline-sync"));

  recovered.replies.push({ status: 200, body: keyedReceipt(request.operationId, corrected, {
    revision: 5, replayed: true, quickWorkout: quickAfter, exerciseSwaps: laterSwaps
  }) });
  await recovered.fire("offline-sync");
  assert.equal(recovered.puts[1].body, first.body);
  assert.deepEqual(recovered.read().pending, {});
  assert.equal(recovered.read().attempts?.[day], undefined);
  assert.deepEqual(recovered.read().workouts[day], corrected);
  assert.deepEqual(recovered.read().quickWorkouts[day], quickAfter);
  assert.deepEqual(recovered.read().exerciseSwaps[day], laterSwaps);
  assert.equal(recovered.byId("offline-save").disabled, false);
  assert.equal(recovered.byId("offline-sync").disabled, true);
  assert.equal(recovered.document.activeElement, recovered.document.body);
});

test("two keyed operations preserve both identical appended sets through a lost merged receipt", async () => {
  const workout = (reps) => ({ sunday: { "floor-push-up": reps.map(set) } });
  const baseline = workout([8]);
  const appended = workout([8, 10]);
  const both = workout([8, 10, 10]);
  const makeDevice = () => offlinePage({ [day]: baseline }, {}, {}, undefined, undefined, { writeEpoch: firstEpoch });
  const firstDevice = makeDevice();
  const secondDevice = makeDevice();
  for (const page of [firstDevice, secondDevice]) {
    await page.fire("offline-open");
    page.edit(appended);
    await page.fire("offline-editor", "submit");
  }
  firstDevice.replies.push({ status: 200, body: ({ operationId }) => keyedReceipt(operationId, appended) });
  await firstDevice.fire("offline-sync");
  assert.deepEqual(firstDevice.read().pending, {});

  secondDevice.replies.push({ status: 409, body: { code: "offline_baseline_conflict" } },
    { status: 200, body: { ...secondDevice.snapshot, workouts: { [day]: appended } } }, { status: 0 });
  await secondDevice.fire("offline-sync");
  assert.equal(secondDevice.byId("offline-conflict").hidden, true);
  assert.equal(secondDevice.puts.length, 2);
  const [conflicting, rebased] = secondDevice.puts.map(({ body }) => JSON.parse(body));
  assert.deepEqual(conflicting.baseline, baseline);
  assert.deepEqual(conflicting.workouts, appended);
  assert.deepEqual(rebased.baseline, appended);
  assert.deepEqual(rebased.workouts, both);
  assert.equal(rebased.writeEpoch, firstEpoch);
  assert.equal(new Set([JSON.parse(firstDevice.puts[0].body).operationId, conflicting.operationId, rebased.operationId]).size, 3);
  assert.equal(secondDevice.puts[1].vault.attempts[day], secondDevice.puts[1].body);

  const recovered = secondDevice.restart();
  await recovered.fire("offline-open");
  recovered.replies.push({ status: 200, body: keyedReceipt(rebased.operationId, both, { appliedRevision: 3, replayed: true }) });
  await recovered.fire("offline-sync");
  assert.equal(recovered.puts[0].body, secondDevice.puts[1].body);
  assert.deepEqual(recovered.read().workouts[day], both);
  assert.deepEqual(recovered.read().pending, {});
});

test("v3 uncertain queues still use the legacy wire request after an upgrade and restart", async () => {
  const baseline = { sunday: { row: [set(8)] } };
  const workouts = { sunday: { row: [set(8), set(10)] } };
  for (const unsentDates of [{ [day]: false }, undefined]) {
    const page = offlinePage({ [day]: baseline }, {}, { [day]: { baseline, workouts } }, undefined, undefined, {
      version: 3, unsentDates, randomUUID: () => { throw new Error("An uncertain legacy replay cannot mint an operation ID."); }
    });
    await page.fire("offline-open");
    await page.refresh({ writeEpoch: firstEpoch, workouts: { [day]: workouts } });
    assert.equal(page.read().version, 5);
    assert.equal(page.read().writeEpoch, firstEpoch);
    const recovered = page.restart();
    await recovered.fire("offline-open");
    recovered.replies.push({ status: 200, body: { date: day, revision: 2, workouts } });
    await recovered.fire("offline-sync");
    assert.deepEqual(JSON.parse(recovered.puts[0].body), {
      installation: page.snapshot.installation, timezone: page.snapshot.timezone, date: day, baseline, workouts
    });
    assert.deepEqual(recovered.read().pending, {});
  }
});

test("a definite clock rejection releases only that keyed attempt for the next explicit sync", async () => {
  const followingDay = "2026-02-02";
  const first = { sunday: { row: [set(11)] } };
  const second = { monday: { row: [set(8)] } };
  const pending = { [day]: { baseline: {}, workouts: first, writeEpoch: firstEpoch },
    [followingDay]: { baseline: {}, workouts: second, writeEpoch: firstEpoch } };
  const page = offlinePage({}, {}, pending, undefined, undefined, { writeEpoch: firstEpoch, unsentDates: { [day]: true } });
  const otherBody = JSON.stringify({ installation: page.snapshot.installation, timezone: page.snapshot.timezone,
    date: followingDay, ...pending[followingDay], operationId: "1769958000000.d5077dd0-e612-4bfc-a0da-251b12769f07" });
  page.concurrentVaultWrite((saved) => ({ ...saved, attempts: { [followingDay]: otherBody } }));
  await page.fire("offline-open");
  page.replies.push({ status: 400, body: { code: "offline_operation_clock" } });
  await page.fire("offline-sync");
  assert.equal(page.puts.length, 1);
  assert.deepEqual(page.read().pending, pending);
  assert.deepEqual(page.read().attempts, { [followingDay]: otherBody });
  assert.equal(page.read().unsentDates[day], true);
  assert.match(page.byId("offline-status").textContent, /clock, then choose Sync saved workouts/);
  const firstId = JSON.parse(page.puts[0].body).operationId;

  const reopened = page.restart();
  await reopened.fire("offline-open");
  assert.equal(reopened.byId("offline-save").disabled, false);
  reopened.replies.push({ status: 200, body: ({ operationId }) => keyedReceipt(operationId, first) },
    { status: 200, body: ({ operationId }) => keyedReceipt(operationId, second, { date: followingDay }) });
  await reopened.fire("offline-sync");
  assert.equal(reopened.puts.length, 2);
  assert.notEqual(JSON.parse(reopened.puts[0].body).operationId, firstId);
  assert.equal(reopened.puts[1].body, otherBody);
  assert.deepEqual(reopened.read().workouts, { [day]: first, [followingDay]: second });
  assert.deepEqual(reopened.read().pending, {});
});

test("clock recovery leaves ambiguous requests and a concurrent tab's newer vault revision intact", async () => {
  const workouts = { sunday: { row: [set(11)] } };
  const followingDay = "2026-02-02";
  for (const [status, code, concurrent] of [
    [0, undefined, false], [400, "different_code", false], [409, "offline_operation_clock", false],
    [400, "offline_operation_clock", true]
  ]) {
    const page = offlinePage({}, {}, {}, undefined, undefined, { writeEpoch: firstEpoch });
    await page.fire("offline-open");
    page.edit(workouts);
    await page.fire("offline-editor", "submit");
    const shared = { baseline: {}, workouts: { monday: { row: [set(9)] } }, writeEpoch: firstEpoch };
    page.replies.push({ status, body: { code }, ...(concurrent && {
      beforeReply: () => page.concurrentVaultWrite((saved) => ({ ...saved,
        pending: { ...saved.pending, [followingDay]: shared } }))
    }) });
    await page.fire("offline-sync");
    assert.equal(page.puts.length, 1);
    assert.equal(page.read().attempts[day], page.puts[0].body);
    assert.equal(page.read().unsentDates[day], false);
    assert.deepEqual(page.read().pending[day].workouts, workouts);
    if (concurrent) {
      assert.deepEqual(page.read().pending[followingDay], shared);
      assert.match(page.byId("offline-status").textContent, /changed in another tab/);
    }
  }
});

test("a changed epoch or expired receipt requires review even when the saved and device sets are equal", async () => {
  const baseline = { sunday: { row: [set(8)] } };
  const workouts = { sunday: { row: [set(8), set(10)] } };
  for (const [status, code, writeEpoch] of [
    [409, "offline_epoch_changed", nextEpoch], [410, "offline_operation_expired", firstEpoch]
  ]) {
    const page = offlinePage({ [day]: baseline }, {}, {}, undefined, undefined, { writeEpoch: firstEpoch });
    await page.fire("offline-open");
    page.edit(workouts);
    await page.fire("offline-editor", "submit");
    page.replies.push({ status, body: { code } },
      { status: 200, body: { ...page.snapshot, writeEpoch, workouts: { [day]: workouts } } });
    await page.fire("offline-sync");
    assert.equal(page.puts.length, 1);
    assert.equal(page.byId("offline-conflict").hidden, false);
    assert.deepEqual(page.read().pending[day].workouts, workouts);
    assert.equal(page.read().attempts[day], page.puts[0].body);

    await page.fire("offline-keep-server");
    assert.equal(page.puts.length, 1);
    assert.equal(page.byId("offline-conflict").hidden, true);
    assert.deepEqual(page.read().workouts[day], workouts);
    assert.deepEqual(page.read().pending, {});
    assert.equal(page.read().attempts?.[day], undefined);

    page.edit({ sunday: { row: [set(8), set(10), set(12)] } });
    await page.fire("offline-editor", "submit");
    assert.equal(page.read().pending[day].writeEpoch, writeEpoch);
    assert.equal(page.read().writeEpoch, firstEpoch);
  }
});

test("an aged-out conflict uses one exact day and older servers leave the queue intact", async () => {
  const baseline = { sunday: { row: [set(8)] } };
  const device = { sunday: { row: [set(11)] } };
  const online = { sunday: { row: [set(9)] } };
  const followingDay = "2026-02-02";
  for (const result of ["exact day", "older server", "wrong date"]) {
    const page = offlinePage({ [day]: baseline }, {}, {}, undefined, undefined, { writeEpoch: firstEpoch });
    await page.fire("offline-open");
    page.edit(device);
    await page.fire("offline-editor", "submit");
    const current = { date: result === "wrong date" ? followingDay : day, revision: 3,
      workouts: online, quickWorkout: null, rotationCompletion: null, exerciseSwaps: {} };
    page.replies.push({ status: 409, body: { code: "offline_baseline_conflict" } },
      { status: 200, body: { ...page.snapshot, firstDate: followingDay, workouts: {} } },
      result === "older server" ? { status: 404, body: {} } :
        { status: 200, body: { installation: page.snapshot.installation, timezone: page.snapshot.timezone,
          writeEpoch: firstEpoch, current } });
    await page.fire("offline-sync");
    assert.deepEqual(page.requests.map(({ url }) => url), [
      "./api/offline-workouts", "./api/offline-workouts?quick=1", `./api/offline-workouts/day?date=${day}`
    ]);
    assert.equal(page.byId("offline-conflict").hidden, result !== "exact day");
    assert.deepEqual(page.read().pending[day].workouts, device);
    assert.equal(page.read().attempts[day], page.puts[0].body);
    if (result !== "exact day") {
      assert.match(page.byId("offline-status").textContent, /sets remain saved on this device/);
      continue;
    }
    await page.fire("offline-keep-device");
    assert.deepEqual(page.read().pending[day].baseline, online);
    assert.equal(page.read().attempts?.[day], undefined);
    page.replies.push({ status: 200, body: ({ operationId }) => keyedReceipt(operationId, device) });
    await page.fire("offline-sync");
    assert.deepEqual(page.read().pending, {});
    assert.deepEqual(page.read().workouts[day], device);
  }
});

test("keeping the device workout after a restore creates a new conditional operation only on sync", async () => {
  const baseline = { sunday: { row: [set(8)] } };
  const workouts = { sunday: { row: [set(8), set(10)] } };
  const restored = { sunday: { row: [set(6)] } };
  const page = offlinePage({ [day]: baseline }, {}, {}, undefined, undefined, { writeEpoch: firstEpoch });
  await page.fire("offline-open");
  page.edit(workouts);
  await page.fire("offline-editor", "submit");
  page.replies.push({ status: 409, body: { code: "offline_epoch_changed" } },
    { status: 200, body: { ...page.snapshot, writeEpoch: nextEpoch, workouts: { [day]: restored } } });
  await page.fire("offline-sync");
  assert.equal(page.byId("offline-conflict").hidden, false);
  const original = JSON.parse(page.puts[0].body);

  const requestsBeforeReview = page.requests.length;
  await page.fire("offline-keep-device");
  assert.equal(page.requests.length, requestsBeforeReview);
  assert.deepEqual(page.read().pending[day], { baseline: restored, workouts, writeEpoch: nextEpoch });
  assert.equal(page.read().attempts?.[day], undefined);

  page.replies.push({ status: 200, body: ({ operationId }) => keyedReceipt(operationId, workouts) });
  await page.fire("offline-sync");
  assert.equal(page.puts.length, 2);
  const next = JSON.parse(page.puts[1].body);
  assert.notEqual(next.operationId, original.operationId);
  assert.equal(original.writeEpoch, firstEpoch);
  assert.equal(next.writeEpoch, nextEpoch);
  assert.deepEqual(next.baseline, restored);
  assert.deepEqual(next.workouts, workouts);
  assert.deepEqual(page.read().workouts[day], workouts);
  assert.deepEqual(page.read().pending, {});

  const restarted = page.restart();
  restarted.setToday(secondDay);
  await restarted.fire("offline-open");
  restarted.edit({ monday: { row: [set(4)] } });
  await restarted.fire("offline-editor", "submit");
  restarted.byId("offline-date").value = day;
  await restarted.fire("offline-date", "change");
  restarted.edit({ sunday: { row: [set(8), set(10), set(12)] } });
  await restarted.fire("offline-editor", "submit");
  assert.equal(restarted.read().pending[day].writeEpoch, nextEpoch);
  assert.equal(restarted.read().pending[secondDay].writeEpoch, firstEpoch);
});

test("an untyped conflict retains the original keyed request and does not fetch a rebase", async () => {
  const workouts = { sunday: { row: [set(8)] } };
  const page = offlinePage({}, {}, {}, undefined, undefined, { writeEpoch: firstEpoch });
  await page.fire("offline-open");
  page.edit(workouts);
  await page.fire("offline-editor", "submit");
  page.replies.push({ status: 409, body: { error: "The result is unknown." } });
  page.byId("offline-sync").focus();
  await page.fire("offline-sync");
  assert.equal(page.requests.length, 1);
  assert.equal(page.read().attempts[day], page.puts[0].body);
  assert.equal(page.byId("offline-save").disabled, true);
  assert.equal(page.byId("offline-conflict").hidden, true);
  assert.equal(page.document.activeElement, page.byId("offline-sync"));

  page.replies.push({ status: 200, body: ({ operationId }) => keyedReceipt(operationId, workouts) });
  await page.fire("offline-sync");
  assert.equal(page.puts[1].body, page.puts[0].body);
  assert.deepEqual(page.read().pending, {});
});

test("failed sync preserves deliberately moved focus and does not focus a locked workspace", async () => {
  const workouts = { sunday: { row: [set(8)] } };
  const page = offlinePage({}, {}, {}, undefined, undefined, { writeEpoch: firstEpoch });
  await page.fire("offline-open");
  page.edit(workouts);
  await page.fire("offline-editor", "submit");
  const sync = page.byId("offline-sync");
  page.replies.push({ status: 503, body: { error: "Retry after the connection returns." }, beforeReply() {
    page.byId("online-log").focus();
    page.document.body.focus();
  } });
  sync.focus();
  await page.fire("offline-sync");
  assert.equal(page.document.activeElement, page.document.body);
  assert.equal(page.read().attempts[day], page.puts[0].body);

  page.failNextVaultWrite("Offline storage changed.", "conflict");
  sync.focus();
  await page.fire("offline-sync");
  assert.equal(page.byId("offline-workspace").hidden, true);
  assert.equal(page.document.activeElement, page.document.body);
  assert.equal(page.read().attempts[day], page.puts[0].body);
  assert.equal(page.puts.length, 1);
});

test("stale offline tabs recover disjoint dates and keep notes with the dated draft", async () => {
  const first = { sunday: { row: [set(7)] } };
  const second = { monday: { row: [{ ...set(11), note: "The second tab’s set note" }] } };
  const page = offlinePage({}, {}, {}, undefined, undefined, { writeEpoch: firstEpoch });
  page.setToday(secondDay);
  await page.fire("offline-open");
  assert.equal(page.byId("offline-date").value, secondDay);
  page.edit(second);
  page.concurrentVaultWrite((state) => queueWorkout(state, day, first));
  await page.fire("offline-editor", "submit");
  assert.equal(page.byId("offline-workspace").hidden, false);
  assert.equal(page.byId("offline-date").value, secondDay);
  assert.deepEqual(page.read().pending[day].workouts, first);
  assert.deepEqual(page.read().pending[secondDay].workouts, second);
  assert.deepEqual(page.editorWorkouts(), second);
  assert.deepEqual(page.requests, []);
});

test("same-date tab review retains the live draft and never reuses a choice after another vault write", async () => {
  const entered = { sunday: { row: [{ ...set(11), note: "Still in this tab" }] } };
  const winning = { sunday: { row: [{ ...set(7), note: "First winner" }], press: [set(5)] } };
  const changedWinner = { sunday: { ...winning.sunday, row: [{ ...set(9), note: "New winner" }] } };
  const page = offlinePage({ [day]: { sunday: { row: [set(4)] } } }, {}, {}, undefined, undefined, { writeEpoch: firstEpoch });
  await page.fire("offline-open");
  page.edit(entered);
  page.concurrentVaultWrite((state) => queueWorkout(state, day, winning));
  await page.fire("offline-editor", "submit");
  assert.equal(page.byId("offline-conflict").hidden, false);
  assert.match(page.byId("offline-conflict-title").textContent, /changes from two tabs/);
  assert.equal(page.byId("offline-editor").inert, true);
  assert.deepEqual(page.editorWorkouts(), entered);
  assert.deepEqual(page.read().pending[day].workouts, winning);

  await page.fire("offline-review-return");
  assert.equal(page.byId("offline-editor").inert, false);
  assert.deepEqual(page.editorWorkouts(), entered);
  await page.fire("offline-editor", "submit");
  assert.equal(page.byId("offline-conflict").hidden, false);
  assert.deepEqual(page.read().pending[day].workouts, winning);

  page.concurrentVaultWrite((state) => queueWorkout(state, day, changedWinner));
  await page.fire("offline-keep-device");
  assert.equal(page.byId("offline-conflict").hidden, false);
  const [, local, remote] = page.byId("offline-conflict-sets").children[0].children;
  assert.match(local.textContent, /11 reps.*Still in this tab/);
  assert.match(remote.textContent, /9 reps.*New winner/);
  assert.deepEqual(page.read().pending[day].workouts, changedWinner);
  await page.fire("offline-keep-device");
  assert.equal(page.byId("offline-conflict").hidden, true);
  assert.deepEqual(page.read().pending[day].workouts,
    { sunday: { row: entered.sunday.row, press: winning.sunday.press } });
  assert.deepEqual(page.requests, []);
});

test("a stale tab never overwrites a same-date operation while its sync result is unconfirmed", async () => {
  const prefix = { sunday: { row: [set(4)] } };
  const entered = { sunday: { row: [set(11)] } };
  const winning = { sunday: { row: [set(7)] } };
  const page = offlinePage({ [day]: prefix }, {}, {}, undefined, undefined, { writeEpoch: firstEpoch });
  await page.fire("offline-open");
  page.edit(entered);
  page.concurrentVaultWrite((state) => ({
    ...queueWorkout(state, day, winning),
    attempts: { [day]: "existing attempted request" }, unsentDates: { [day]: false },
  }));
  const pending = page.read();
  await page.fire("offline-editor", "submit");
  await page.fire("offline-editor", "submit");
  assert.equal(page.byId("offline-workspace").hidden, false);
  assert.match(page.byId("offline-status").textContent, /waiting for this workout’s sync result/);
  assert.deepEqual(page.editorWorkouts(), entered);
  assert.deepEqual(page.read(), pending);
  assert.deepEqual(page.requests, []);

  page.concurrentVaultWrite((state) => ({
    ...state, workouts: { [day]: winning }, pending: {}, attempts: {}, unsentDates: {},
  }));
  await page.fire("offline-editor", "submit");
  assert.equal(page.byId("offline-conflict").hidden, false);
  await page.fire("offline-keep-server");
  assert.deepEqual(page.editorWorkouts(), winning);
  assert.deepEqual(page.read().pending, {});
});

test("tab recovery preserves live edits across incompatible copies, restore epochs and evicted history", async () => {
  const entered = { sunday: { row: [{ ...set(11), note: "Keep the unsaved details" }] } };
  for (const [changes, status] of [
    [{ version: 6 }, /newer offline copy/],
    [{ writeEpoch: nextEpoch }, /server restore/],
    [{ dayWriteEpochs: { [day]: nextEpoch } }, /server restore/],
    [{ firstDate: secondDay }, /outside the newer offline copy’s workout history/],
  ]) {
    const page = offlinePage({}, {}, {}, undefined, undefined, { writeEpoch: firstEpoch });
    await page.fire("offline-open");
    page.edit(entered);
    page.concurrentVaultWrite((state) => ({ ...state, ...changes }));
    const latest = page.read();
    await page.fire("offline-editor", "submit");
    assert.match(page.byId("offline-status").textContent, status);
    assert.equal(page.byId("offline-workspace").hidden, false);
    assert.deepEqual(page.editorWorkouts(), entered);
    assert.deepEqual(page.read(), latest);
    assert.deepEqual(page.requests, []);
  }
});

test("tab recovery can use cached authoritative dates older than the rolling history window", async () => {
  const entered = { sunday: { row: [set(11)] } };
  for (const authoritative of [{}, { sunday: { row: [set(7)] } }]) {
    const page = offlinePage({ [day]: authoritative }, {}, {}, undefined, undefined, { writeEpoch: firstEpoch });
    await page.fire("offline-open");
    page.edit(entered);
    page.concurrentVaultWrite((state) => ({ ...state, firstDate: secondDay }));
    await page.fire("offline-editor", "submit");
    assert.deepEqual(page.read().pending[day].baseline, authoritative);
    assert.deepEqual(page.read().pending[day].workouts, entered);
    assert.equal(page.byId("offline-date").value, day);
    assert.deepEqual(page.requests, []);
  }
});

test("tab recovery preserves measured Quick Workout picks and winning replacements on another date", async () => {
  const workouts = { monday: { row: [{ ...set(11), note: "Keep this quick set" }] } };
  const replacements = { sunday: { "floor-push-up": "oedb-1218" } };
  const page = offlinePage({}, {}, {}, {}, undefined, { writeEpoch: firstEpoch, planRevision: 7 });
  page.setToday(secondDay);
  await page.fire("offline-open");
  await page.fire("offline-quick-action");
  page.choose({ id: "row", name: "Quick row" });
  page.edit(workouts);
  page.concurrentVaultWrite((state) => queueWorkout(state, day, {}, undefined, undefined, firstEpoch,
    { exerciseSwaps: replacements, planRevision: 7 }));
  await page.fire("offline-editor", "submit");
  assert.deepEqual(page.read().pending[day].exerciseSwaps, replacements);
  assert.deepEqual(page.read().pending[secondDay].quickWorkout, {
    slot: "monday", exercises: [{ exerciseId: "row", name: "Quick row" }],
  });
  assert.deepEqual(page.read().pending[secondDay].workouts, workouts);
  assert.equal(page.byId("daily-session-title").textContent, "Quick workout");
});

test("reopening an encrypted draft queues only explicit saves and keeps another tab's disjoint set", async () => {
  const workouts = (first, second) => ({ sunday: { row: [
    { ...set(first), plannedSetNumber: 1 }, { ...set(second), plannedSetNumber: 2 }
  ] } });
  const page = offlinePage({ [day]: workouts(5, 7) }, {}, {}, undefined, undefined,
    { writeEpoch: firstEpoch, planRevision: 7 });
  await page.fire("offline-open");
  page.edit(workouts(5, 9), { checkpoint: true });
  await page.fire("offline-lock");
  assert.equal(Object.keys(page.checkpoints()).length, 1);
  assert.deepEqual(page.read().pending, {});
  const reopened = page.restart();
  await reopened.fire("offline-open");
  await reopened.resumeDraft();
  assert.deepEqual(reopened.editorWorkouts(), workouts(5, 9));
  assert.deepEqual(reopened.read().pending, {});
  reopened.concurrentVaultWrite((state) => queueWorkout(state, day, workouts(8, 7)));
  await reopened.fire("offline-editor", "submit");
  assert.deepEqual(reopened.read().pending[day].workouts, workouts(8, 9));
  assert.deepEqual(reopened.checkpoints(), {});
  assert.deepEqual(reopened.requests, []);
});

const positionedRows = (first, second, note) => ({ sunday: { row: [
  { ...set(first), plannedSetNumber: 1 }, { ...set(second), plannedSetNumber: 2, ...(note && { note }) }
] } });

async function reopenSharedDraft(before, draft) {
  const page = offlinePage({ [day]: before }, {}, {}, undefined, undefined, { writeEpoch: firstEpoch, planRevision: 7 });
  await page.fire("offline-open");
  page.edit(draft, { checkpoint: true });
  await page.fire("offline-lock");
  const reopened = page.restart();
  await reopened.fire("offline-open");
  await reopened.resumeDraft();
  return reopened;
}

test("editing the same resumed draft in two tabs preserves both checkpoints through a lock and restart", async () => {
  const local = positionedRows(5, 9, "Second tab's new typed note");
  const winner = positionedRows(10, 9, "Shared note");
  const page = await reopenSharedDraft(positionedRows(5, 7), positionedRows(5, 9, "Shared note"));
  const originalId = Object.keys(page.checkpoints())[0];
  page.editSharedCheckpoint(originalId, winner);
  const originalVersion = page.checkpoints()[originalId];
  page.edit(local, { checkpoint: true });
  await page.fire("offline-lock");

  const restarted = page.restart();
  await restarted.fire("offline-open");
  assert.deepEqual(restarted.checkpoints()[originalId], originalVersion);
  const [fork] = Object.entries(restarted.checkpoints()).filter(([id]) => id !== originalId);
  assert.ok(fork);
  assert.equal(Object.keys(restarted.checkpoints()).length, 2);
  assert.deepEqual(fork[1].draft.snapshot.workouts, local);
  assert.deepEqual(fork[1].draft.before.workouts, positionedRows(5, 7));
  assert.equal(fork[1].draft.editorPlanRevision, 7);
  assert.equal(fork[1].draft.vaultEpoch, firstEpoch);
  assert.deepEqual(restarted.read().pending, {});
  assert.deepEqual(restarted.requests, []);
});

test("a late shared checkpoint update or consumption preserves newer drafts and merges compatible workout changes", async () => {
  const before = positionedRows(5, 7);
  const other = positionedRows(10, 7, "Other tab's checkpoint");
  const local = positionedRows(5, 9, "This tab's typed note");
  for (const consumed of [false, true]) {
    const page = await reopenSharedDraft(before, positionedRows(5, 8));
    const id = Object.keys(page.checkpoints())[0];
    page.edit(local, { checkpoint: true });
    page.beforeConsumeDraft(() => {
      page.editSharedCheckpoint(id, consumed ? undefined : other);
      if (consumed) page.concurrentVaultWrite((state) => queueWorkout(state, day, positionedRows(10, 7)));
    });
    await page.fire("offline-editor", "submit");
    const wanted = consumed ? positionedRows(10, 9, "This tab's typed note") : local;
    assert.deepEqual(page.read().pending[day].workouts, wanted);
    assert.deepEqual(page.editorWorkouts(), wanted);
    assert.equal(Object.keys(page.checkpoints()).length, consumed ? 0 : 1);
    assert.deepEqual(page.checkpoints()[id]?.draft.snapshot.workouts, consumed ? undefined : other);
    assert.deepEqual(page.requests, []);
  }
});

test("a full encrypted draft store preserves the other tab's checkpoint and keeps the current edits open for retry", async () => {
  const local = positionedRows(5, 12, "Typed but not yet copied");
  const page = await reopenSharedDraft(positionedRows(5, 7), positionedRows(5, 8));
  const id = Object.keys(page.checkpoints())[0];
  page.editSharedCheckpoint(id, positionedRows(9, 8));
  const originalVersion = page.checkpoints()[id];
  page.beforeDraftSave((expectedVersion) => {
    if (expectedVersion === null) throw Object.assign(new Error("Offline draft storage is full."), { code: "format" });
  });
  page.edit(local, { checkpoint: true });
  await page.fire("offline-editor", "submit");
  assert.match(page.byId("offline-status").textContent, /Could not save your edits as a separate draft/);
  assert.deepEqual(page.read().pending, {});
  assert.deepEqual(page.checkpoints(), { [id]: originalVersion });
  assert.deepEqual(page.editorWorkouts(), local);

  page.beforeDraftSave(undefined);
  await page.fire("offline-editor", "submit");
  assert.deepEqual(page.read().pending[day].workouts, local);
  assert.deepEqual(page.checkpoints(), { [id]: originalVersion });
  assert.deepEqual(page.requests, []);
});

test("discard during a conflicting draft copy removes only this tab's fork", async () => {
  const page = await reopenSharedDraft(positionedRows(5, 7), positionedRows(5, 8));
  const id = Object.keys(page.checkpoints())[0];
  page.editSharedCheckpoint(id, positionedRows(10, 8, "Keep other tab's note"));
  const originalVersion = page.checkpoints()[id];
  const copying = deferred();
  const allowCopy = deferred();
  page.beforeDraftSave(async (expectedVersion) => {
    if (expectedVersion === null) {
      copying.resolve();
      await allowCopy.promise;
    }
  });
  page.edit(positionedRows(5, 12, "Discard only this draft"), { checkpoint: true });
  page.notifyPageHide();
  await copying.promise;
  const discard = page.fire("offline-discard-edits");
  await new Promise(setImmediate);
  allowCopy.resolve();
  await discard;
  assert.deepEqual(page.checkpoints(), { [id]: originalVersion });
  assert.deepEqual(page.read().pending, {});
});

test("resumed checkpoints do not duplicate common ordinary rows and review ambiguous append tails", async () => {
  const rows = (...reps) => ({ sunday: { row: reps.map(set) } });
  const page = await reopenSharedDraft(rows(6), rows(6, 8));
  page.concurrentVaultWrite((state) => queueWorkout(state, day, rows(6, 8)));
  await page.fire("offline-editor", "submit");
  assert.deepEqual(page.read().pending[day].workouts, rows(6, 8));
  assert.deepEqual(page.checkpoints(), {});

  const ambiguous = await reopenSharedDraft(rows(6), rows(6, 8, 11));
  ambiguous.concurrentVaultWrite((state) => queueWorkout(state, day, rows(6, 8, 12)));
  await ambiguous.fire("offline-editor", "submit");
  assert.match(ambiguous.byId("offline-status").textContent, /Review the differences/);
  assert.deepEqual(ambiguous.read().pending[day].workouts, rows(6, 8, 12));
  assert.deepEqual(ambiguous.editorWorkouts(), rows(6, 8, 11));
  assert.equal(Object.keys(ambiguous.checkpoints()).length, 1);
  assert.deepEqual(ambiguous.requests, []);
});

test("a recovered draft cannot adopt a new restore epoch or plan while it is open", async () => {
  const draft = { sunday: { row: [set(11)] } };
  const mapped = { sunday: { "floor-push-up": "oedb-1218" } };
  const oldPending = { [day]: { baseline: {}, workouts: {}, writeEpoch: firstEpoch,
    exerciseSwapsBaseline: {}, exerciseSwaps: mapped, planRevision: 7 } };
  for (const [options, change, reason, pending] of [
    [{ planRevision: 7 }, { writeEpoch: nextEpoch }, /server restore/, {}],
    [{ writeEpoch: firstEpoch, planRevision: 7 }, { dayWriteEpochs: { [day]: nextEpoch } }, /server restore/, {}],
    [{ writeEpoch: firstEpoch, planRevision: 7 }, { planRevision: 8 }, /saved plan changed/, {}],
    [{ writeEpoch: firstEpoch, planRevision: 7, unsentDates: { [day]: true } },
      { planRevision: 8 }, /saved plan changed/, oldPending],
  ]) {
    const page = offlinePage({}, {}, pending, undefined, undefined, options);
    await page.fire("offline-open");
    page.edit(draft, { checkpoint: true });
    await page.fire("offline-lock");
    const reopened = page.restart();
    await reopened.fire("offline-open");
    await reopened.resumeDraft();
    reopened.concurrentVaultWrite((state) => ({ ...state, ...change }));
    await reopened.fire("offline-editor", "submit");
    assert.match(reopened.byId("offline-status").textContent, reason);
    assert.deepEqual(reopened.read().pending, pending);
    assert.deepEqual(reopened.editorWorkouts(), draft);
    assert.equal(Object.keys(reopened.checkpoints()).length, 1);
    assert.deepEqual(reopened.requests, []);
  }
});

test("page hiding during confirmed discard cannot checkpoint the discarded edits", async () => {
  const entered = { sunday: { row: [set(11)] } };
  const page = offlinePage({}, {}, {}, undefined, undefined, { writeEpoch: firstEpoch, planRevision: 7 });
  await page.fire("offline-open");
  page.edit(entered, { checkpoint: true });
  await page.fire("offline-lock");
  const reopened = page.restart();
  await reopened.fire("offline-open");
  await reopened.resumeDraft();
  reopened.edit({ sunday: { row: [set(12)] } }, { checkpoint: true });
  const deleting = deferred();
  const allowDelete = deferred();
  reopened.beforeDraftDelete(async () => {
    deleting.resolve();
    await allowDelete.promise;
  });
  const discard = reopened.fire("offline-discard-edits");
  await deleting.promise;
  reopened.notifyPageHide();
  await new Promise(setImmediate);
  allowDelete.resolve();
  await discard;
  assert.deepEqual(reopened.checkpoints(), {});
  assert.deepEqual(reopened.read().pending, {});
  assert.match(reopened.byId("offline-status").textContent, /^Draft discarded/);
});

test("tab recovery retains original replacement provenance and blocks mixed plan revisions", async () => {
  const source = { id: "floor-push-up", name: "Regular floor push-up" };
  const replacements = { sunday: { [source.id]: "oedb-1218" } };
  const remote = { sunday: { "short-curl-up": "openyoga-plank" } };
  const recorded = { sunday: { "oedb-1218": [set(11)] } };
  for (const alsoReplaced of [false, true]) {
    const page = offlinePage({}, {}, {}, {}, undefined, { writeEpoch: firstEpoch, planRevision: 7 });
    await page.fire("offline-open");
    page.openSwap(source, "sunday");
    page.choose({ id: "oedb-1218", name: "Synthetic replacement" });
    page.edit(recorded);
    page.concurrentVaultWrite((current) => {
      const state = { ...current, planRevision: 8 };
      return alsoReplaced ? queueWorkout(state, day, {}, undefined, undefined, firstEpoch,
        { exerciseSwaps: remote, planRevision: 8 }) : state;
    });
    const latest = page.read();
    await page.fire("offline-editor", "submit");
    if (alsoReplaced) {
      assert.match(page.byId("offline-status").textContent, /different versions of the plan/);
      assert.deepEqual(page.read(), latest);
      assert.deepEqual(page.editorWorkouts(), recorded);
      assert.deepEqual(page.swapsInEditor(), replacements);
    } else {
      assert.deepEqual(page.read().pending[day].exerciseSwaps, replacements);
      assert.equal(page.read().pending[day].planRevision, 7);
    }
    assert.deepEqual(page.requests, []);
  }
});

test("tab recovery recognizes confirmed rotation history and does not enqueue its marker again", async () => {
  const recorded = { sunday: { "floor-push-up": [set(11)] } };
  for (const confirmed of [firstMarker, { ...firstMarker, routineId: "pull" }]) {
    const page = offlinePage({}, {}, {}, undefined, undefined, { writeEpoch: firstEpoch });
    await page.fire("offline-open");
    page.edit(recorded);
    page.concurrentVaultWrite((state) => ({
      ...state, rotationProgress: { ...state.rotationProgress, completions: { [day]: confirmed } },
    }));
    await page.fire("offline-mark-rotation");
    if (confirmed !== firstMarker) {
      assert.equal(page.byId("offline-conflict").hidden, false);
      assert.equal(page.byId("offline-conflict-rotation-choice").hidden, false);
      assert.match(page.byId("offline-conflict-rotation-choice").textContent, /already has a recorded rotation/);
      assert.equal(page.byId("offline-keep-server").hidden, true);
      await page.fire("offline-keep-device");
    }
    assert.deepEqual(page.read().pending[day].workouts, recorded);
    assert.equal(page.read().pending[day].rotationCompletion, undefined);
    assert.deepEqual(page.read().rotationProgress.completions[day], confirmed);
  }
});

test("tab recovery keeps drafts when a Quick Workout cannot coexist with planned changes", async () => {
  const quickSets = { sunday: { row: [set(5)] } };
  const quickMarker = { slot: "sunday", exercises: [{ exerciseId: "row", name: "Quick row" }] };
  for (const completeRotation of [false, true]) {
    const page = offlinePage({}, {}, {}, {}, undefined, { writeEpoch: firstEpoch, planRevision: 7 });
    await page.fire("offline-open");
    if (!completeRotation) {
      page.openSwap({ id: "floor-push-up", name: "Regular floor push-up" }, "sunday");
      page.choose({ id: "oedb-1218", name: "Synthetic replacement" });
    }
    const recorded = { sunday: { [completeRotation ? "floor-push-up" : "oedb-1218"]: [set(11)] } };
    page.edit(recorded);
    page.concurrentVaultWrite((state) => queueWorkout(state, day, quickSets, undefined, quickMarker));
    const winning = page.read();
    await (completeRotation ? page.fire("offline-mark-rotation") : page.fire("offline-editor", "submit"));
    assert.match(page.byId("offline-status").textContent, /incompatible Quick Workout and planned workout changes/);
    assert.deepEqual(page.read(), winning);
    assert.deepEqual(page.editorWorkouts(), recorded);
    assert.equal(page.byId("offline-workspace").hidden, false);
    assert.equal(page.byId("offline-editor").inert, false);
    assert.deepEqual(page.requests, []);
  }
});

test("tab recovery refuses a new swap while a server Quick Workout removal is still queued", async () => {
  const quickSets = { sunday: { row: [set(5)] } };
  const quickMarker = { slot: "sunday", exercises: [{ exerciseId: "row", name: "Quick row" }] };
  const recorded = { sunday: { "oedb-1218": [set(11)] } };
  const page = offlinePage({}, {}, {}, {}, undefined, { writeEpoch: firstEpoch, planRevision: 7 });
  await page.fire("offline-open");
  page.openSwap({ id: "floor-push-up", name: "Regular floor push-up" }, "sunday");
  page.choose({ id: "oedb-1218", name: "Synthetic replacement" });
  page.edit(recorded);
  page.concurrentVaultWrite((state) => queueWorkout({
    ...state, workouts: { [day]: quickSets }, quickWorkouts: { [day]: quickMarker },
  }, day, {}, undefined, null));
  const winning = page.read();
  await page.fire("offline-editor", "submit");
  assert.match(page.byId("offline-status").textContent, /incompatible Quick Workout and planned workout changes/);
  assert.deepEqual(page.read(), winning);
  assert.deepEqual(page.editorWorkouts(), recorded);
  assert.deepEqual(page.requests, []);
});

test("a failed vault write blocks the sync request until the attempt can be saved", async () => {
  const workouts = { sunday: { row: [set(8)] } };
  const page = offlinePage({}, {}, {}, undefined, undefined, { writeEpoch: firstEpoch });
  await page.fire("offline-open");
  page.edit(workouts);
  await page.fire("offline-editor", "submit");
  const queued = page.read();
  page.failNextVaultWrite("The test vault could not persist the sync request.");
  await page.fire("offline-sync");
  assert.equal(page.requests.length, 0);
  assert.deepEqual(page.read(), queued);
  assert.match(page.byId("offline-status").textContent, /could not persist/);

  page.replies.push({ status: 200, body: ({ operationId }) => keyedReceipt(operationId, workouts) });
  await page.fire("offline-sync");
  assert.equal(page.puts.length, 1);
  assert.equal(page.puts[0].vault.attempts[day], page.puts[0].body);
  assert.deepEqual(page.read().pending, {});
});

test("a new offline Quick Workout opens from the encrypted queue and waits for an exact labeled receipt", async () => {
  const page = offlinePage({}, {});
  const workouts = { sunday: { row: [set(4)] } };
  const marker = { slot: "sunday", exercises: [{ exerciseId: "row", name: "Quick row" }] };
  await page.fire("offline-open");
  assert.equal(page.byId("offline-quick-action").hidden, false);
  await page.fire("offline-quick-action");
  page.choose({ id: "row", name: "Quick row" });
  assert.equal(page.byId("offline-mark-rotation").hidden, true);
  page.edit(workouts);
  await page.fire("offline-editor", "submit");
  assert.deepEqual(page.read().pending[day], { baseline: {}, workouts, quickBaseline: null, quickWorkout: marker });
  await page.fire("offline-lock");
  await page.fire("offline-open");
  assert.equal(page.byId("daily-session-title").textContent, "Quick workout");
  page.replies.push({ status: 200, body: { date: day, workouts, revision: 1 } });
  await page.fire("offline-sync");
  assert.match(page.byId("offline-status").textContent, /invalid sync receipt/);
  assert.equal(page.read().pending[day].quickWorkout.exercises[0].name, "Quick row");
  page.replies.push({ status: 200, body: { date: day, workouts, revision: 1, quickWorkout: marker } });
  await page.fire("offline-sync");
  assert.deepEqual(page.requests[0], page.requests[1]);
  assert.deepEqual(page.read().pending, {});
  assert.deepEqual(page.read().quickWorkouts, { [day]: marker });
});

test("continuing an unscheduled saved workout offline keeps both slots and labels only the selected workout", async () => {
  const baseline = { sunday: { row: [set(4)] }, monday: { row: [set(9)] } };
  const page = offlinePage({ [day]: baseline }, {}, {}, undefined, undefined, {
    plan: { rotation: null }, exerciseNames: { row: "Saved row" }
  });
  const action = page.byId("offline-quick-action");
  await page.fire("offline-open");
  page.byId("offline-routine").value = "sunday";
  await page.fire("offline-routine", "change");
  assert.equal(action.hidden, false);
  assert.equal(action.textContent, "Continue as quick workout");

  await page.fire("offline-quick-action");
  page.cancelQuick();
  assert.equal(action.textContent, "Continue as quick workout");
  assert.deepEqual(page.read().pending, {});

  await page.fire("offline-quick-action");
  page.choose({ id: "row", name: "Duplicate" });
  assert.equal(action.textContent, "Continue as quick workout");
  page.choose({ id: "press", name: "New press" });
  assert.deepEqual(page.repeatedSource(), { session: baseline.sunday, quick: null });
  assert.equal(action.textContent, "Add exercise");
  assert.deepEqual(page.read().pending, {});
  assert.deepEqual(page.requests, []);

  const workouts = { ...baseline, sunday: { ...baseline.sunday, press: [set(6)] } };
  const marker = { slot: "sunday", exercises: [
    { exerciseId: "row", name: "Saved row" }, { exerciseId: "press", name: "New press" }
  ] };
  page.edit(workouts);
  await page.fire("offline-editor", "submit");
  assert.deepEqual(page.read().pending[day], { baseline, workouts, quickBaseline: null, quickWorkout: marker });
  await page.fire("offline-lock");
  await page.fire("offline-open");
  assert.equal(page.byId("daily-session-title").textContent, "Quick workout");
  page.replies.push({ status: 200, body: { date: day, workouts, revision: 1, quickWorkout: marker } });
  await page.fire("offline-sync");
  assert.equal(page.puts.length, 1);
  assert.deepEqual(page.read().workouts[day], workouts);
  assert.deepEqual(page.read().quickWorkouts[day], marker);
  assert.deepEqual(page.read().pending, {});
});

test("an alternate or scheduled offline slot does not offer Quick Workout continuation", async () => {
  const workouts = { [day]: { monday: { row: [set(4)] }, sunday: { row: [set(5)] } } };
  for (const [slot, schedule] of [["monday", {}], ["sunday", { sunday: "push" }]]) {
    const page = offlinePage(workouts, {}, {}, undefined, undefined, { plan: { rotation: null, schedule } });
    await page.fire("offline-open");
    page.byId("offline-routine").value = slot;
    await page.fire("offline-routine", "change");
    assert.equal(page.byId("offline-quick-action").hidden, true);
  }
});

const additionFixture = {
  plan: { rotation: null, schedule: { sunday: "push", monday: "pull" } },
  additionSlots: { sunday: "push", monday: "pull" },
  exercises: [
    { id: "floor-push-up", name: "Regular floor push-up" },
    { id: "row", name: "Catalog row" },
    { id: "press", name: "Catalog press" }
  ],
  writeEpoch: firstEpoch, planRevision: 7
};

test("offline scheduled additions survive slot changes and sync as sets without a quick marker", async () => {
  const baseline = { sunday: { "floor-push-up": [set(4)] }, monday: { row: [set(5)] } };
  const page = offlinePage({ [day]: baseline }, {}, {}, undefined, undefined, additionFixture);
  const plan = page.read().plan;
  await page.fire("offline-open");
  assert.equal(page.byId("offline-routine").value, "sunday");
  assert.equal(page.byId("offline-add-exercise").hidden, false);
  assert.equal(page.byId("offline-quick-action").hidden, true);

  await page.fire("offline-add-exercise");
  assert.deepEqual(page.search("").map(({ id }) => id).sort(), ["press", "row"]);
  page.choose({ id: "floor-push-up" });
  assert.deepEqual(page.editorAdditions("sunday"), []);
  page.choose({ id: "row" });
  assert.deepEqual(page.editorAdditions("sunday"), ["row"]);
  await page.fire("offline-add-exercise");
  assert.deepEqual(page.search("").map(({ id }) => id), ["press"]);
  page.choose({ id: "press" });
  page.byId("offline-routine").value = "monday";
  await page.fire("offline-routine", "change");
  assert.deepEqual(page.editorAdditions("monday"), []);
  page.byId("offline-routine").value = "sunday";
  await page.fire("offline-routine", "change");
  assert.deepEqual(page.editorAdditions("sunday"), ["row", "press"]);
  assert.deepEqual(page.read().pending, {});
  assert.deepEqual(page.requests, []);

  const workouts = { ...baseline, sunday: { ...baseline.sunday, row: [set(11)] } };
  page.edit({ ...workouts, sunday: { ...workouts.sunday, press: [] } });
  await page.fire("offline-editor", "submit");
  assert.deepEqual(page.editorReadOptions(), { omitEmpty: true });
  assert.deepEqual(page.read().pending[day], { baseline, workouts, writeEpoch: firstEpoch });
  assert.deepEqual(page.read().plan, plan);
  assert.deepEqual(page.requests, []);

  const reopened = page.restart();
  await reopened.fire("offline-open");
  assert.deepEqual(reopened.editorWorkouts(), workouts);
  assert.deepEqual(reopened.editorAdditions("sunday"), []);
  reopened.replies.push({ status: 200, body: ({ operationId }) => keyedReceipt(operationId, workouts) });
  await reopened.fire("offline-sync");
  const [request] = reopened.requests;
  assert.deepEqual(request.payload.workouts, workouts);
  assert.equal(Object.hasOwn(request.payload, "quickWorkout"), false);
  assert.equal(Object.hasOwn(request.payload, "exerciseSwaps"), false);
  assert.deepEqual(reopened.read().plan, plan);
  assert.deepEqual(reopened.read().workouts[day], workouts);
  assert.deepEqual(reopened.read().pending, {});
});

test("offline addition rechecks the selected slot and confirms removing one unsaved pick with sets", async () => {
  const baseline = { sunday: { "floor-push-up": [set(4)] } };
  const page = offlinePage({ [day]: baseline }, {}, {}, undefined, undefined, additionFixture);
  await page.fire("offline-open");
  await page.fire("offline-add-exercise");
  page.byId("offline-routine").value = "monday";
  await page.fire("offline-routine", "change");
  page.choose({ id: "row" });
  assert.deepEqual(page.editorAdditions("sunday"), []);
  assert.deepEqual(page.editorAdditions("monday"), []);
  page.byId("offline-routine").value = "sunday";
  await page.fire("offline-routine", "change");
  await page.fire("offline-add-exercise");
  page.choose({ id: "row" });
  page.edit({ sunday: { ...baseline.sunday, row: [set(10)] } });
  page.confirmRemoval(false);
  page.removeAddition("row", "sunday");
  assert.deepEqual(page.editorAdditions("sunday"), ["row"]);
  assert.deepEqual(page.editorWorkouts().sunday.row, [set(10)]);
  assert.deepEqual(page.confirmations, ["Remove Catalog row and its sets from this workout?"]);
  page.confirmRemoval(true);
  page.removeAddition("row", "sunday");
  assert.deepEqual(page.editorAdditions("sunday"), []);
  assert.deepEqual(page.editorWorkouts(), baseline);
  assert.equal(page.document.activeElement, page.byId("offline-add-exercise"));
  assert.deepEqual(page.read().pending, {});
});

test("offline one-off additions stay unavailable for a stale plan, pending lock, Quick Workout, or full slot", async () => {
  const baseline = { sunday: { "floor-push-up": [set(4)] } };
  const existing = { [day]: baseline };
  const seed = offlinePage(existing, {}, {}, undefined, undefined, additionFixture).read();
  for (const savedState of [
    { ...seed, swapNeedsRefresh: true },
    { ...seed, rotationNeedsRefresh: true },
    { ...seed, pending: { [day]: { baseline, workouts: baseline, writeEpoch: firstEpoch } } },
    { ...seed, quickWorkouts: { [day]: { slot: "sunday", exercises: [{ exerciseId: "floor-push-up", name: "Saved push-up" }] } } }
  ]) {
    const page = offlinePage(existing, {}, {}, undefined, undefined, { ...additionFixture, savedState });
    await page.fire("offline-open");
    assert.equal(page.byId("offline-add-exercise").hidden, true);
  }
  const full = { [day]: { sunday: Object.fromEntries(Array.from({ length: 16 },
    (_, index) => [`saved-${index}`, [set(index + 1)]])) } };
  const page = offlinePage(full, {}, {}, undefined, undefined, additionFixture);
  await page.fire("offline-open");
  assert.equal(page.byId("offline-add-exercise").hidden, false);
  assert.equal(page.byId("offline-add-exercise").disabled, true);
});

test("repeating a saved offline session changes the encrypted queue only on save", async () => {
  const sets = { row: [set(4)] };
  const history = { [day]: { monday: { row: [set(9)] }, sunday: sets } };
  const source = { slot: "sunday", exercises: [{ exerciseId: "row", name: "Saved row" }] };
  const page = offlinePage(history, { [day]: source });
  page.setToday(secondDay);
  await page.fire("offline-open");
  assert.equal(page.byId("offline-repeat-today").hidden, true);
  page.byId("offline-date").value = day;
  await page.fire("offline-date", "change");
  assert.equal(page.byId("offline-repeat-today").hidden, false);
  await page.fire("offline-repeat-today");
  assert.deepEqual(page.repeatedSource(), { session: sets, quick: source });
  assert.equal(page.byId("offline-date").value, secondDay);
  assert.equal(page.byId("daily-session-title").textContent, "Quick workout");
  assert.deepEqual(page.read().pending, {});

  const workouts = { monday: { row: [set(6)] } };
  page.edit(workouts);
  await page.fire("offline-editor", "submit");
  assert.deepEqual(page.read().pending[secondDay], {
    baseline: {}, workouts, quickBaseline: null, quickWorkout: { ...source, slot: "monday" }
  });
  assert.deepEqual(page.read().workouts, history);
  assert.deepEqual(page.requests, []);
  page.byId("offline-date").value = day;
  await page.fire("offline-date", "change");
  await page.fire("offline-repeat-today");
  assert.match(page.byId("offline-status").textContent, /Today already has a workout/);
  assert.equal(page.byId("offline-date").value, day);
});

test("conflicting Quick Workout labels require a choice and keeping the server preserves separate device sets", async () => {
  const baseline = { sunday: { row: [set(4)], squat: [set(6)] } };
  const local = { sunday: { row: [set(4)], squat: [set(8)] } };
  const before = { slot: "sunday", exercises: [{ exerciseId: "row", name: "Row" }] };
  const device = { slot: "sunday", exercises: [{ exerciseId: "row", name: "Local row" }] };
  const remote = { slot: "sunday", exercises: [{ exerciseId: "row", name: "Server row" }] };
  const page = offlinePage({ [day]: baseline }, { [day]: before },
    { [day]: { baseline, workouts: local, quickBaseline: before, quickWorkout: device } });
  await page.fire("offline-open");
  page.replies.push({ status: 409, body: { error: "Quick Workout changed" } },
    { status: 200, body: { ...page.snapshot, quickWorkouts: { [day]: remote } } });
  await page.fire("offline-sync");
  assert.equal(page.requests[1].url, "./api/offline-workouts?quick=1");
  assert.equal(page.byId("offline-conflict-quick").hidden, false);
  assert.deepEqual(page.byId("offline-conflict-quick").children.map(({ children }) => children[1].textContent),
    ["Local row", "Server row"]);
  await page.fire("offline-keep-server");
  assert.deepEqual(page.read().pending[day], { baseline, workouts: local, quickBaseline: remote, quickWorkout: remote });
  assert.equal(page.byId("offline-conflict-quick").hidden, true);
});

test("independent new Quick Workout exercises merge and replay the exact paired update after a lost response", async () => {
  const local = { sunday: { row: [set(4)] } };
  const server = { sunday: { squat: [set(9)] } };
  const merged = { sunday: { row: [set(4)], squat: [set(9)] } };
  const deviceQuick = { slot: "sunday", exercises: [{ exerciseId: "row", name: "Local row" }] };
  const serverQuick = { slot: "sunday", exercises: [{ exerciseId: "squat", name: "Server squat" }] };
  const mergedQuick = { slot: "sunday", exercises: [...serverQuick.exercises, ...deviceQuick.exercises] };
  const page = offlinePage({}, {}, { [day]: { baseline: {}, workouts: local, quickBaseline: null, quickWorkout: deviceQuick } });
  await page.fire("offline-open");
  page.replies.push({ status: 409, body: { error: "Quick Workout changed" } },
    { status: 200, body: { ...page.snapshot, workouts: { [day]: server }, quickWorkouts: { [day]: serverQuick } } },
    { status: 0 });
  await page.fire("offline-sync");
  assert.equal(page.byId("offline-conflict").hidden, true);
  assert.deepEqual(page.read().pending[day],
    { baseline: server, workouts: merged, quickBaseline: serverQuick, quickWorkout: mergedQuick });
  page.replies.push({ status: 200, body: { date: day, workouts: merged, revision: 3, quickWorkout: mergedQuick } });
  await page.fire("offline-sync");
  assert.deepEqual(page.requests.at(-1), page.requests.at(-2));
  assert.deepEqual(page.read().quickWorkouts, { [day]: mergedQuick });
  assert.deepEqual(page.read().pending, {});
});

test("sync preserves its queue when independent changes exceed the per-session limit", async () => {
  const workouts = (side) => ({ sunday: Object.fromEntries(
    Array.from({ length: 9 }, (_, i) => [`${side}-${i}`, [set(i + 1)]])
  ) });
  const local = { baseline: {}, workouts: workouts("device") };
  const page = offlinePage({}, {}, { [day]: local });
  await page.fire("offline-open");
  page.replies.push({ status: 409, body: { error: "Sets changed" } },
    { status: 200, body: { ...page.snapshot, workouts: { [day]: workouts("server") } } });
  await page.fire("offline-sync");
  assert.match(page.byId("offline-status").textContent, /combined workout has more than 16/);
  assert.deepEqual(page.read().pending[day], local);
  assert.equal(page.requests.length, 2);
});
