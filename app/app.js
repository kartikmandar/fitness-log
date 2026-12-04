"use strict";

const log = window.FitnessLog;
const element = (id) => document.getElementById(id);
const form = element("daily-form");
const dateInput = element("day");
const status = element("status");
const note = element("entry-state");
const saveButton = element("save-entry");
const storageLabel = element("storage-label");
const api = "./api/log";
const workoutSetNotesHeader = "X-Fitness-Log-Set-Notes";
const plannedSetNumbersHeader = "X-Fitness-Log-Planned-Set-Numbers";
const workoutSetNoteGuard = log.createSetNoteGuard();
const unsavedSetNoteHint = "Unsaved changes · Save the day to keep set notes";
const workoutDraftScopeHeader = "X-Fitness-Log-Draft-Scope";
const workoutDraftScopeChanged = "Your Fitness Log sign-in or server changed. Your draft is still here.";
const library = window.FitnessLibrary;
const preferences = window.FitnessPreferences;
const supplemental = window.FitnessSupplemental.mount(request);
const gettingStarted = window.FitnessGettingStarted.mount(element("getting-started"), {
  open: openGettingStarted,
  dismiss: preferences.dismissSetup,
  restoreFocus: () => element("daily-title").focus()
});
const workoutDraft = window.FitnessWorkoutDraft;
const setWrites = workoutDraft.createSetWriteStorage();
const deviceHealth = window.FitnessHealthView;
const healthWeeks = deviceHealth.createReader(fetch, renderSyncedHealth);
const healthDay = deviceHealth.createReader(fetch, renderSyncedHealth);
const healthSourceDevices = deviceHealth.createDeviceSources(fetch, updateHealthSourceOptions);
const workoutTimeReader = window.FitnessProgress.createWorkoutTimeReader?.(request, () => {
  if (activeView === "week") renderWeek();
});
const tabs = [...document.querySelectorAll("[data-view]")];
const booleanFields = new Set(["strength", "swelling", "givingWay", "slipping"]);
const numberFields = new Set(["rideMinutes", "chairReps", "proteinMeals", "produceMeals", "weight", "waist", "steps", "sleepMinutes", "kneeDuring", "kneeNext", "shoulderDuring", "shoulderNext"]);
const manualHealthFields = new Map([["manual-steps", "steps"], ["manual-sleep", "sleepMinutes"]]);
const jointFields = ["kneeDuring", "kneeNext", "shoulderDuring", "shoulderNext", "stairs", "swelling", "givingWay", "slipping"];
const trackingField = new Map([
  ...["proteinMeals", "produceMeals"].map((field) => [field, "nutrition"]),
  ...["weight", "waist"].map((field) => [field, "measurements"]),
  ...jointFields.map((field) => [field, "recovery"])
]);
const trackingLabels = [...form.querySelectorAll("[data-tracking-section]")];
const dateOptions = { weekday: "short", day: "numeric", month: "short" };
const shortDate = { day: "numeric", month: "short" };
const firstDate = "1901-01-01";
const lastCalendarDate = "9999-12-31";
const maxQuickExercises = 16;
const reloadContext = window.FitnessWebUpdates.takeContext?.(window.history);
let records = {};
let revision = -1;
let lastToday = log.today();
let activeDay = lastToday;
let activeWeek = log.monday(lastToday);
let weekHealthSource = "";
let activeView = "daily";
let renderedWorkoutKey = "";
let extraRideDay = "";
let original = null;
let originalRevision = -1;
let shownRotation = null;
let pendingRotation = null;
let quickWorkout = null;
let exerciseSwaps = {};
let edited = false;
let editingWorkoutDraft = false;
let workoutDraftScope;
let originalWorkoutDraftScope;
let workoutDraftView = 0;
let verifiedWorkoutDraft;
const editedTracking = new Set();
const manualHealthDraft = new Map();
const stagedHealthBaselines = new Map();
let storageReady = false;
const screenAwake = window.FitnessWorkoutScreenAwake?.mount({
  checkbox: element("workout-screen-awake"),
  help: element("workout-screen-awake-help"),
  status: element("workout-screen-awake-status"),
  eligible: () => storageReady && activeView === "daily" && activeDay === log.today()
});
const workoutClock = window.FitnessActiveWorkout?.mount(element("active-workout-clock"), {
  request,
  openWorkout(date, slot) {
    if (openWorkoutSession(date, slot)) focusWorkoutSession();
  }
});
const workoutDurationEditor = window.FitnessWorkoutDurationEditor?.mount(
  element("workout-duration-dialog"), element("manage-workout-duration"), {
    request,
    getDate: () => activeDay,
    getSlot: () => element("workout-session").value,
    changed() {
      workoutClock?.refresh();
      workoutTimeReader?.refresh();
    }
  }
);
let configRequest;
let serverUnits;
let features = {};
let busy = false;
let pendingSetRow = null;
let setWriteIssue;
let refreshSequence = 0;
let progressSourceSequence = 0;
const updateBanner = element("web-update");
const updateStatus = element("web-update-status");
const updateButton = element("web-update-reload");
const webUpdates = window.FitnessWebUpdates.create({
  pageRelease: document.querySelector('meta[name="fitness-log-web-release"]')?.content,
  async readRelease() {
    const response = await request("./api/config");
    return (await response.json()).webRelease;
  },
  render({ updateAvailable, applying, feedback }) {
    updateBanner.hidden = !updateAvailable;
    updateButton.disabled = applying;
    const message = updateAvailable ? feedback || "A Fitness Log update is available." : "";
    if (updateStatus.textContent !== message) updateStatus.textContent = message;
  },
  hasPendingChanges() {
    return busy || pendingSetWrite() || workoutClock?.isSaving() || edited || manualHealthDraft.size > 0 || supplemental.hasPendingChanges() ||
      library.hasPendingChanges() || preferences.hasPendingChanges() ||
      window.FitnessEquipmentProfiles?.hasPendingChanges?.() || Boolean(document.querySelector("dialog[open]"));
  },
  refresh() {
    window.FitnessWebUpdates.rememberContext?.(window.history, {
      view: activeView,
      day: activeDay === log.today() ? null : activeDay,
      week: activeWeek === log.monday(log.today()) ? null : activeWeek
    });
    window.location.reload();
  }
});
updateButton.addEventListener("click", webUpdates.reload);
const workoutLog = window.WorkoutLogger.editor(element("workout-set-editor"), element("workout-session"), () => {
  markEdited();
  captureWorkoutDraft();
}, {
  removeQuickExercise, removeAddedExercise, chooseExerciseSwap, undoExerciseSwap,
  setSaving: { status: workoutSetStatus, save: saveWorkoutSet },
  restRecovery: { mode: "connected", scope: () => workoutDraftScope }
});
const workoutCalendar = window.WorkoutPlan.monthCalendar({
  min: firstDate, max: lastCalendarDate, selected: () => activeDay, choose: changeDay
});

function restoredDate(value, minimum, maximum) {
  if (typeof value !== "string" || value < minimum || value > maximum) return undefined;
  try {
    return log.shift(value, 0);
  } catch {
    return undefined;
  }
}

function markEdited() {
  edited = true;
  form.classList.add("is-edited");
  setEntryStatus(workoutSetNoteGuard.pending() ? unsavedSetNoteHint : "Unsaved changes");
  element("resume-workout-draft").disabled = true;
}

function rotationMarker(rotation) {
  return rotation && { rotationId: rotation.id, ordinal: rotation.ordinal, routineId: rotation.routineId };
}

function sameRotation(left, right) {
  return Boolean(left && right && left.rotationId === right.rotationId &&
    left.ordinal === right.ordinal && left.routineId === right.routineId);
}

function rotationForCompletion() {
  if (quickWorkout || !shownRotation || activeDay !== log.today() || records[activeDay]?.rotationCompletion) return null;
  const { day, rotation } = library.planned(activeDay);
  const marker = rotationMarker(rotation);
  return rotation && !rotation.completed && sameRotation(marker, shownRotation) ? { day, marker } : null;
}

function updateRotationActions(disabled) {
  const saved = records[activeDay]?.rotationCompletion;
  const choice = rotationForCompletion();
  const selected = choice?.day === element("workout-session").value;
  const mark = element("mark-rotation");
  const show = element("show-rotation-workout");
  const status = element("rotation-completion-status");
  mark.hidden = !pendingRotation && !(choice && selected);
  mark.disabled = disabled;
  mark.setAttribute("aria-pressed", String(Boolean(pendingRotation)));
  show.hidden = !choice || selected || Boolean(pendingRotation);
  show.disabled = disabled;
  let message = saved ? "Rotation completion saved." : "";
  if (!saved && shownRotation && activeDay < log.today()) message = "Mark rotation completions on today’s entry.";
  if (pendingRotation && !sameRotation(saved, pendingRotation)) {
    message = selected && sameRotation(choice?.marker, pendingRotation)
      ? "Completion pending. Save day to advance the rotation."
      : "The rotation workout changed. Toggle off completion to save your other edits.";
  }
  if (status.textContent !== message) status.textContent = message;
  status.hidden = !message;
  element("workout-rotation").hidden = mark.hidden && show.hidden && status.hidden;
}

function renderDateSessionPicker(disabled) {
  const control = element("daily-workout-session");
  const selected = element("workout-session").value;
  const choices = workoutLog.dateSessions();
  const hidden = !storageReady || isPreviewDay() || choices.length < 2;
  control.disabled = disabled || hidden;
  control.parentElement.hidden = hidden;
  if (hidden) {
    if (control.options.length) control.replaceChildren();
    return;
  }
  if (!selected) choices.unshift({ slot: "", label: "Choose a session" });
  if (choices.length !== control.options.length || choices.some(({ slot, label }, index) => {
    const option = control.options[index];
    return slot !== option.value || label !== option.textContent;
  })) {
    control.replaceChildren(...choices.map(({ slot, label }) => new Option(label, slot)));
  }
  control.value = selected;
}

function updateEntryActions() {
  const preview = isPreviewDay();
  const disabled = busy || !storageReady || preview;
  form.toggleAttribute("inert", !storageReady);
  saveButton.disabled = disabled || Boolean(pendingSetWrite());
  element("open-workout-calendar").disabled = busy || !storageReady;
  const strengthButton = element("strength-done");
  const savedWorkout = Boolean(original?.workouts);
  const strengthCompleted = savedWorkout || form.elements.strength.value === "yes";
  strengthButton.textContent = strengthCompleted ? "Workout logged" : "Mark workout done";
  strengthButton.setAttribute("aria-pressed", String(strengthCompleted));
  strengthButton.disabled = disabled || savedWorkout;
  updateRotationActions(disabled);
  renderDateSessionPicker(disabled);
  updateQuickWorkoutAction(disabled);
  updateAddExerciseAction(disabled);
  const savedSession = Boolean(original?.workouts?.[element("workout-session").value]);
  const repeat = element("repeat-workout-today");
  repeat.hidden = !savedSession || activeDay >= log.today();
  repeat.disabled = disabled;
  const toRoutine = element("workout-to-routine");
  toRoutine.hidden = !savedSession;
  toRoutine.disabled = disabled;
  for (const id of ["log-extra-ride", "manual-steps", "manual-sleep", "manual-health-save"]) {
    element(id).disabled = disabled;
  }
  for (const id of ["import", "import-health"]) element(id).disabled = busy || !storageReady;
  screenAwake?.refresh();
  showWorkoutClock();
  showSetWrite();
  showWorkoutDraft();
}

function showWorkoutClock() {
  workoutDurationEditor?.show(Boolean(features.workoutDurationEditing && storageReady &&
    activeView === "daily" && !isPreviewDay()), busy, workoutDraftScope);
  if (!workoutClock) return;
  const slot = element("workout-session").value;
  workoutClock.show({
    ready: Boolean(features.activeWorkout && storageReady && activeView === "daily"),
    editable: !busy && !isPreviewDay(),
    canStart: Boolean(slot && activeDay === log.today() && !element("workout-set-editor").hidden),
    date: activeDay,
    slot,
    scope: workoutDraftScope
  });
}

function readWorkoutDraft() {
  return workoutDraft.read(workoutDraftScope);
}

function pendingSetWrite() {
  return features.ownerSetWrites && workoutDraftScope ? setWrites.read(workoutDraftScope) : null;
}

function matchesSetWrite(info, operation) {
  return info.date === operation?.date && info.slot === operation.slot && info.exerciseId === operation.exerciseId &&
    (operation.target.plannedSetNumber === info.index + 1 || operation.target.setNumber === info.savedIndex + 1);
}

function workoutSetStatus(info) {
  if (!features.ownerSetWrites || !window.crypto?.randomUUID || !storageReady || isPreviewDay() ||
      workoutDraftScope !== originalWorkoutDraftScope || !workoutDraftScope) return null;
  const pending = pendingSetWrite();
  if (matchesSetWrite(info, pending)) {
    return { label: busy ? "Saving…" : "Retry set", enabled: !busy,
      message: !busy && setWriteIssue?.message };
  }
  const slots = original?.workouts?.[info.slot];
  const sets = slots?.[info.exerciseId] ?? [];
  const saved = sets[info.savedIndex];
  if (!info.measure || (!saved && info.savedIndex !== undefined) ||
      (!saved && window.WorkoutLogger.positionedSetRows(sets)[info.index])) return null;
  const current = fieldValue(info.measure) === fieldValue(workoutDraft.setMeasurement(saved));
  const issue = matchesSetWrite(info, setWriteIssue?.body) ? setWriteIssue.message : undefined;
  if (current) return { label: "Saved", message: issue };
  const awaitingDraftReview = !editingWorkoutDraft && Boolean(readWorkoutDraft());
  return { label: "Save set", enabled: !busy && !pending && !issue && !awaitingDraftReview, message: issue };
}

function showSetWrite() {
  const pending = pendingSetWrite();
  const banner = element("set-save-recovery");
  banner.hidden = !pending || activeView !== "daily";
  element("retry-workout-set").disabled = busy || !pending;
  const hint = element("set-save-recovery-status");
  const message = pending && !busy
    ? `Confirm the set save for ${log.formatDate(pending.date, dateOptions)}.` : pending ? "Saving set…" : "";
  if (hint.textContent !== message) hint.textContent = message;
  workoutLog.refreshSetSaves();
}

function createSetWrite(info) {
  const sets = original?.workouts?.[info.slot]?.[info.exerciseId] ?? [];
  const row = sets[info.savedIndex];
  const position = row?.plannedSetNumber ?? (row ? undefined : info.index + 1);
  const target = position === undefined ? { setNumber: info.savedIndex + 1 } : { plannedSetNumber: position };
  return {
    operationId: `${Date.now()}.${window.crypto.randomUUID()}`,
    date: info.date, slot: info.slot, exerciseId: info.exerciseId, target,
    set: info.measure, baseline: workoutDraft.setMeasurement(row), draftScope: workoutDraftScope,
    ...(position === undefined && {
      compactRevision: originalRevision,
      compactBaseline: sets.map((set) => ({ ...workoutDraft.setMeasurement(set),
        ...(set.plannedSetNumber != null && { plannedSetNumber: set.plannedSetNumber }) }))
    })
  };
}

function acceptSetWrite(result, body, row, draft) {
  const { current, operation } = result ?? {};
  if (operation?.id !== body.operationId || !Number.isSafeInteger(operation.appliedRevision) ||
      current?.date !== body.date || !Number.isSafeInteger(current.revision) || current.revision < operation.appliedRevision ||
      !(current.setNumber === null || (Number.isInteger(current.setNumber) && current.setNumber >= 1 && current.setNumber <= 8)) ||
      !Object.hasOwn(current, "entry")) throw new Error("The set receipt could not be verified.");
  const entry = log.clean(current.entry, body.date);
  if (current.revision < revision) throw new Error("The journal changed while this set was being saved. Retry to check the latest value.");
  const savedIndex = current.setNumber - 1;
  const savedSet = entry?.workouts?.[body.slot]?.[body.exerciseId]?.[savedIndex];
  const next = { ...records };
  if (entry) next[body.date] = entry;
  else delete next[body.date];
  acceptStore({ records: next, revision: current.revision, draftScope: body.draftScope });
  if (fieldValue(workoutDraft.setMeasurement(savedSet)) !== fieldValue(body.set)) return false;
  if (body.date === activeDay && !draft) {
    const sets = original?.workouts?.[body.slot]?.[body.exerciseId] ?? [];
    const index = body.target.setNumber != null ? body.target.setNumber - 1 :
      sets.findIndex((set) => set.plannedSetNumber === body.target.plannedSetNumber);
    const editorIndex = index < 0 ? sets.length : index;
    const confirmedSet = workoutLog.confirmSet(row, editorIndex, sets[editorIndex], savedSet);
    original = workoutDraft.replaceSavedSet(original, body.date, body.slot, body.exerciseId, editorIndex, confirmedSet);
    if (operation.appliedRevision === originalRevision + 1 && current.revision === operation.appliedRevision) {
      originalRevision = current.revision;
    }
  }
  return { entry, savedIndex, revision: current.revision, previousRevision: operation.appliedRevision - 1 };
}

async function saveWorkoutSet(info) {
  const pending = pendingSetWrite();
  if (busy || (info && !workoutSetStatus(info)?.enabled) || (!info && !pending)) return;
  const body = pending ?? createSetWrite(info);
  const row = info?.row ?? pendingSetRow;
  if (!pending) {
    workoutLog.retainSetPositions(row);
    captureWorkoutDraft();
    pendingSetRow = row;
    setWrites.set(body, workoutDraftScope);
  }
  const recover = pending && !editingWorkoutDraft ? readWorkoutDraft() : null;
  setWriteIssue = undefined;
  setBusy(true);
  let confirmed = false;
  try {
    const response = await request("./api/log/day/set", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body)
    });
    const confirmedScope = journalDraftScope(response);
    if (confirmedScope !== body.draftScope || workoutDraftScope !== body.draftScope) {
      acceptWorkoutDraftScope(confirmedScope);
      throw new Error(workoutDraftScopeChanged);
    }
    const result = await response.json();
    if (response.status === 409) {
      setWriteIssue = { body, message: result.error || "This set changed. Review the saved workout before trying again." };
      setWrites.set(null, workoutDraftScope);
      pendingSetRow = null;
      return;
    }
    const accepted = acceptSetWrite(result, body, row, recover);
    setWrites.set(null, workoutDraftScope);
    pendingSetRow = null;
    if (!accepted) {
      setWriteIssue = { body, message: "This set was saved and then changed. Review the latest workout." };
      return;
    }
    confirmed = true;
    if (recover) {
      await workoutDraft.rebaseVerifiedSet(recover, body, accepted.entry, accepted.savedIndex, {
        date: body.date, revision: accepted.revision, previousRevision: accepted.previousRevision,
        zone: log.timezone(), scope: body.draftScope
      });
    }
    showStatus();
    setEntryStatus("Set saved.");
    workoutLog.updateHistory(records);
  } catch (error) {
    if (error.status === 401 || error.status === 403) acceptWorkoutDraftScope(undefined);
    if (error.status === 400 || error.status === 410) {
      setWrites.set(null, workoutDraftScope);
      pendingSetRow = null;
    }
    setWriteIssue = { body, message: error.message };
  } finally {
    if (!pendingSetWrite()) workoutLog.endSetWrite(row);
    setBusy(false);
    if (setWriteIssue && (!row?.isConnected || !matchesSetWrite(info ?? {}, body))) showStatus(setWriteIssue.message, true);
    if (confirmed && !recover) {
      captureWorkoutDraft();
      try {
        if (!workoutSetNoteGuard.pending() && fieldValue(readForm()) === fieldValue(original)) {
          edited = false;
          form.classList.remove("is-edited");
        }
      } catch { /* Leave any unfinished values in the form. */ }
    }
  }
}

element("retry-workout-set").addEventListener("click", () => saveWorkoutSet());

function workoutDraftContext(date, snapshot) {
  return { date, revision: snapshot?.revision ?? revision, zone: log.timezone(),
    scope: snapshot ? snapshot.draftScope : workoutDraftScope, entry: (snapshot?.records ?? records)[date] };
}

function matchesWorkoutDraft(draft, context) {
  return workoutDraft.matchesBaseline(draft, context.date, context.revision, context.zone, context.entry?.workouts, context.scope);
}

async function verifiedDraftRotation(draft, savedRecords) {
  const entry = savedRecords[draft.date];
  if (!draft.rotationCompletion || draft.date !== log.today() || entry?.rotationCompletion || entry?.quickWorkout) return null;
  try {
    const response = await request("./api/routines");
    const { day, rotation } = library.planned(draft.date, await response.json(), savedRecords);
    return day === draft.selected && !rotation?.completed && sameRotation(rotationMarker(rotation), draft.rotationCompletion)
      ? draft.rotationCompletion : null;
  } catch {
    return null;
  }
}

function showWorkoutDraft() {
  const view = ++workoutDraftView;
  const banner = element("workout-recovery");
  const draft = storageReady && !editingWorkoutDraft ? readWorkoutDraft() : null;
  banner.hidden = !draft;
  if (!draft) return;
  const when = log.formatDate(draft.date, dateOptions);
  const resume = element("resume-workout-draft");
  element("discard-workout-draft").disabled = busy;
  const kind = draft.quickWorkout ? "Quick workout" : draft.rotationCompletion ? "Rotation workout draft"
    : draft.exerciseSwaps || draft.addedExercises ? "Workout draft" : "Sets";
  const showMatch = (matches) => {
    resume.hidden = matches !== true;
    resume.disabled = edited || manualHealthDraft.size > 0;
    element("workout-recovery-status").textContent = matches === null ? "Checking your saved log…" :
      matches ? `${kind} from ${when} can be restored for review.` :
        `The saved log or reporting date changed since ${when}. Review your workout draft here.`;
  };
  const context = workoutDraftContext(draft.date);
  if (busy) showMatch(null);
  else if (draft.date > log.today()) showMatch(false);
  else if (draft.fingerprint) {
    const key = JSON.stringify([draft.fingerprint, draft.rotationFingerprint, context.date, context.revision, context.zone, context.scope]);
    if (verifiedWorkoutDraft?.key === key) showMatch(verifiedWorkoutDraft.matches);
    else {
      showMatch(null);
      void workoutDraft.verifyBaseline(draft, context).then((matches) => {
        if (view !== workoutDraftView) return;
        verifiedWorkoutDraft = { key, matches };
        showMatch(matches);
      });
    }
  } else showMatch(matchesWorkoutDraft(draft, context));
  const items = [];
  if (draft.rotationCompletion) {
    const item = document.createElement("li");
    item.textContent = "Rotation completion was staged.";
    items.push(item);
  }
  if (draft.exerciseSwaps) {
    const savedSwaps = records[draft.date]?.exerciseSwaps ?? {};
    for (const slot of new Set([...Object.keys(savedSwaps), ...Object.keys(draft.exerciseSwaps)])) {
      const before = savedSwaps[slot] ?? {};
      const after = draft.exerciseSwaps[slot] ?? {};
      for (const id of new Set([...Object.keys(before), ...Object.keys(after)])) {
        if (before[id] === after[id]) continue;
        const item = document.createElement("li");
        const name = library.getExercise(id).name;
        item.textContent = after[id] ? `${name} → ${library.getExercise(after[id]).name}` : `Restores ${name}`;
        items.push(item);
      }
    }
  }
  const quickNames = new Map(draft.quickWorkout?.exercises.map(({ exerciseId, name }) => [exerciseId, name]));
  const quickSets = draft.workouts[draft.quickWorkout?.slot] ?? {};
  for (const [id, name] of quickNames) {
    if (quickSets[id]?.length) continue;
    const item = document.createElement("li");
    item.textContent = `${name} · No sets yet`;
    items.push(item);
  }
  for (const [slot, ids] of Object.entries(draft.addedExercises ?? {})) {
    for (const id of ids) {
      if (draft.workouts[slot]?.[id]?.length) continue;
      const item = document.createElement("li");
      item.textContent = `${library.getExercise(id).name} · No sets yet`;
      items.push(item);
    }
  }
  for (const [slot, exercises] of Object.entries(draft.workouts)) {
    for (const [id, sets] of Object.entries(exercises)) {
      const item = document.createElement("li");
      const name = (slot === draft.quickWorkout?.slot ? quickNames.get(id) : undefined) ?? library.getExercise(id).name;
      item.textContent = `${name} · ${sets.map((set) => [
        log.setSides[set.side],
        set.reps == null ? "" : `${set.reps} reps`,
        set.durationSeconds == null ? "" : log.formatWorkoutDuration(set.durationSeconds),
        set.distanceMeters == null ? "" : log.formatWorkoutDistance(set.distanceMeters),
        set.load == null ? "" : `${set.load} ${set.unit ?? ""}`.trim(),
        set.rpe == null ? "" : `RPE ${set.rpe}`,
        set.rir == null ? "" : `RIR ${set.rir}`,
        set.setType ? log.setTypes[set.setType] : "",
        set.resistance.startsWith("band-") ? `Band ${set.resistance.at(-1)}` : ""
      ].filter(Boolean).join(" · ")).join(" / ")}`;
      items.push(item);
    }
  }
  const empty = document.createElement("li");
  empty.textContent = "The draft removes the saved sets for this date.";
  element("workout-draft-values").replaceChildren(...(items.length ? items : [empty]));
}

function captureWorkoutDraft() {
  if (!storageReady || busy || isPreviewDay()) return;
  if (readWorkoutDraft() && !editingWorkoutDraft) return;
  const { workouts, selected, addedExercises } = workoutLog.snapshotDraft();
  const hasAdditions = Object.keys(addedExercises ?? {}).length > 0;
  const baseline = original?.workouts;
  const changedSwaps = fieldValue(original?.exerciseSwaps ?? {}) !== fieldValue(exerciseSwaps);
  if (pendingRotation || hasAdditions || workoutDraft.changed(baseline, workouts) ||
      fieldValue(original?.quickWorkout) !== fieldValue(quickWorkout) || changedSwaps) {
    const saved = workoutDraft.save({
      date: activeDay, revision: originalRevision, zone: log.timezone(),
      selected, baseline, workouts, scope: originalWorkoutDraftScope, entry: original, quickWorkout: quickWorkout ?? undefined,
      exerciseSwaps: changedSwaps ? exerciseSwaps : undefined, addedExercises,
      rotationCompletion: pendingRotation ?? undefined
    });
    if (saved) editingWorkoutDraft = true;
    if (editingWorkoutDraft) setEntryStatus(workoutSetNoteGuard.pending() ? unsavedSetNoteHint : "Unsaved changes · Workout draft kept in this tab");
  } else if (editingWorkoutDraft) {
    workoutDraft.clear();
    editingWorkoutDraft = false;
  }
  showWorkoutDraft();
}

function discardWorkoutDraft() {
  workoutDraft.clear();
  editingWorkoutDraft = false;
  showWorkoutDraft();
}

function isPreviewDay() {
  return activeDay > log.today();
}

function canOpenWorkoutEditor() {
  if (busy || !storageReady || isPreviewDay()) return false;
  if (readWorkoutDraft() && !editingWorkoutDraft) {
    showStatus("Resume or discard the workout draft in this tab first.");
    element("workout-recovery-title").focus();
    return false;
  }
  return true;
}

function chooseExerciseSwap(source, { slot, selectedIds, recordedIds }, opener) {
  if (!canOpenWorkoutEditor()) return;
  const date = activeDay;
  const saved = exerciseSwaps[slot] ?? {};
  const exclude = new Set([...selectedIds, ...Object.keys(saved), ...Object.values(saved), source.id]);
  const availableSlots = recordedIds.length < maxQuickExercises;
  const profile = window.FitnessEquipmentProfiles;
  const ready = profile.refresh();
  window.FitnessExerciseRelations?.load();
  window.FitnessQuickExercisePicker.open({
    opener,
    title: `Replace ${source.name}`,
    description: "The replacement applies to this workout.",
    focusSearch: false,
    async search(query) {
      await ready;
      return library.exerciseSwapSearch(source, query, exclude, profile.currentProfile())
        .filter(({ id }) => availableSlots || recordedIds.includes(id));
    },
    choose: ({ id }) => {
      if (date !== activeDay || busy || !opener.isConnected || slot !== element("workout-session").value) return;
      setExerciseSwap(slot, source.id, id);
    }
  });
}

function undoExerciseSwap(sourceId, { slot }) {
  if (canOpenWorkoutEditor()) setExerciseSwap(slot, sourceId, null);
}

function setExerciseSwap(slot, source, replacement) {
  exerciseSwaps = log.changeExerciseSwap(exerciseSwaps, slot, source, replacement);
  workoutLog.updateExerciseSwaps(exerciseSwaps);
  markEdited();
  captureWorkoutDraft();
  showStatus();
  updateEntryActions();
  const card = element("workout-set-editor").querySelector(`[data-planned-exercise="${CSS.escape(source)}"]`);
  (card?.querySelector("[data-set-quantity]") ?? element("daily-session-title")).focus();
}

function savedWorkoutForQuickContinuation(selected, planned) {
  if (!quickWorkout && library.planAvailable() && log.canContinueQuickWorkout(selected, planned, original?.workouts,
    pendingRotation ?? original?.rotationCompletion, exerciseSwaps)) return original.workouts[selected];
  return null;
}

function updateQuickWorkoutAction(disabled = busy || !storageReady || isPreviewDay()) {
  const action = element("quick-workout-action");
  const selected = element("workout-session").value;
  const planned = library.planned(activeDay);
  const continuation = savedWorkoutForQuickContinuation(selected, planned);
  const quickSelected = Boolean(quickWorkout && selected === quickWorkout.slot);
  action.hidden = !storageReady || isPreviewDay() ||
    (quickWorkout ? !quickSelected : !continuation && Boolean(original?.workouts || original?.rotationCompletion));
  const exerciseCount = quickWorkout?.exercises.length ?? (continuation ? Object.keys(continuation).length : 0);
  action.disabled = disabled || exerciseCount >= maxQuickExercises;
  const add = quickWorkout ? "Add exercise" : continuation ? "Continue as quick workout" : "Start quick workout";
  if (action.textContent !== add) action.textContent = add;
  element("open-routine-library").hidden = quickSelected ||
    Boolean(planned.routine || original?.workouts || original?.chairReps);
  if (!quickSelected) return;
  element("daily-session-title").textContent = "Quick workout";
  element("daily-session-note").textContent = action.disabled && !disabled
    ? `This workout has ${maxQuickExercises} exercises.` : "Only exercises with logged sets are saved.";
  element("strength-done").hidden = true;
  element("jump-to-workout").hidden = false;
}

function openQuickWorkout() {
  const action = element("quick-workout-action");
  if (action.disabled || action.hidden || !canOpenWorkoutEditor()) return;
  if (!quickWorkout) {
    const { workouts, addedExercises } = workoutLog.snapshotDraft();
    if (Object.keys(addedExercises ?? {}).length || workoutDraft.changed(original?.workouts, workouts) ||
        fieldValue(original?.exerciseSwaps ?? {}) !== fieldValue(exerciseSwaps)) {
      showStatus("Save or discard the current workout edits before starting a quick workout.", true);
      return;
    }
  }
  const date = activeDay;
  const planned = library.planned(date);
  const continuation = savedWorkoutForQuickContinuation(element("workout-session").value, planned);
  const continuationSnapshot = fieldValue(continuation);
  const slot = quickWorkout?.slot ?? planned.day;
  const existing = quickWorkout?.exercises ?? (continuation ? workoutLog.repeatExercises(continuation, null) : []);
  const chosen = new Set(existing.map(({ exerciseId }) => exerciseId));
  const alreadyLogged = new Set(Object.entries(workoutLog.read()[slot] ?? {})
    .filter(([, sets]) => sets.length).map(([id]) => id));
  const atCapacity = new Set([...chosen, ...alreadyLogged]).size >= maxQuickExercises;
  window.FitnessQuickExercisePicker.open({
    opener: action,
    filters: library.exercisePickerFilters(),
    search: (query) => library.quickExerciseSearch(query, chosen).filter(({ id }) => !atCapacity || alreadyLogged.has(id)),
    choose: ({ id, name }) => {
      if (busy || date !== activeDay) return;
      const current = savedWorkoutForQuickContinuation(element("workout-session").value, library.planned(date));
      if (fieldValue(current) !== continuationSnapshot) {
        showStatus("The saved workout changed. Reopen the exercise picker to continue.", true);
        return;
      }
      if (action.disabled || action.hidden) return;
      const exercises = quickWorkout?.exercises ?? existing;
      if (exercises.length >= maxQuickExercises || chosen.has(id) || (atCapacity && !alreadyLogged.has(id))) return;
      quickWorkout = { slot, exercises: [...exercises, { exerciseId: id, name }] };
      pendingRotation = null;
      workoutLog.updateQuick(quickWorkout);
      markEdited();
      captureWorkoutDraft();
      showStatus();
      updateEntryActions();
      element("workout-set-editor").querySelector(`[data-exercise="${CSS.escape(id)}"] [data-set-quantity]`)?.focus();
    }
  });
}

function updateAddExerciseAction(disabled) {
  const action = element("add-session-exercise");
  const options = storageReady && !isPreviewDay() ? workoutLog.additionOptions() : null;
  action.hidden = !options;
  action.disabled = disabled || !options || options.atCapacity;
}

function openAddSessionExercise() {
  const action = element("add-session-exercise");
  if (action.disabled || action.hidden || !canOpenWorkoutEditor()) return;
  const options = workoutLog.additionOptions();
  if (!options || options.atCapacity) return;
  const { date, slot, routineId, excluded } = options;
  window.FitnessQuickExercisePicker.open({
    opener: action,
    title: "Add exercise to this workout",
    description: "Exercises with logged sets are saved for this date. Your routine stays the same.",
    filters: library.exercisePickerFilters(),
    search: (query) => library.quickExerciseSearch(query, excluded),
    choose: ({ id }) => {
      if (activeView !== "daily" || date !== activeDay || !canOpenWorkoutEditor()) return;
      const current = workoutLog.additionOptions();
      if (!current || current.date !== date || current.slot !== slot || current.routineId !== routineId ||
          current.atCapacity || current.excluded.has(id) || !workoutLog.addExerciseToSession(id, slot)) {
        showStatus("This workout changed. Reopen the exercise picker to add an exercise.", true);
        return;
      }
      markEdited();
      captureWorkoutDraft();
      showStatus();
      updateEntryActions();
      element("workout-set-editor").querySelector(`[data-exercise="${CSS.escape(id)}"] [data-set-quantity]`)?.focus();
    }
  });
}

function removeAddedExercise(id, slot) {
  if (!canOpenWorkoutEditor() || slot !== element("workout-session").value) return;
  const { addedExercises } = workoutLog.snapshotDraft();
  if (!addedExercises?.[slot]?.includes(id)) return;
  const sets = workoutLog.read()[slot]?.[id] ?? [];
  if (sets.length && !window.confirm(`Remove ${library.getExercise(id).name} and its unsaved sets from this workout?`)) return;
  if (!workoutLog.removeAddedExercise(id, slot)) return;
  markEdited();
  captureWorkoutDraft();
  updateEntryActions();
  const action = element("add-session-exercise");
  (action.disabled || action.hidden ? element("daily-session-title") : action).focus();
}

function repeatWorkoutToday() {
  const action = element("repeat-workout-today");
  if (action.disabled || action.hidden || !canOpenWorkoutEditor()) return;
  if (edited || manualHealthDraft.size) {
    showStatus("Save or discard this date’s changes before repeating the workout.", true);
    return;
  }
  const today = log.today();
  if (activeDay >= today) return;
  if (records[today]?.workouts || records[today]?.rotationCompletion) {
    showStatus("Today already has a saved workout. Choose Today to continue it.", true);
    return;
  }
  const slot = element("workout-session").value;
  const savedQuick = original.quickWorkout?.slot === slot ? original.quickWorkout : null;
  const exercises = workoutLog.repeatExercises(original.workouts[slot], savedQuick);
  if (!changeDay(today)) return;
  quickWorkout = { slot: library.planned(today).day, exercises };
  workoutLog.updateQuick(quickWorkout);
  markEdited();
  captureWorkoutDraft();
  updateEntryActions();
  showStatus("Today’s quick workout is ready. Enter the sets you complete, then save.");
  element("daily-session-title").focus();
}

function useWorkoutAsRoutine() {
  const action = element("workout-to-routine");
  if (action.disabled || action.hidden) return;
  if (library.hasRoutineRecovery()) return createWorkoutRoutine();
  const slot = element("workout-session").value;
  const date = log.formatDate(activeDay, { year: "numeric", month: "short", day: "numeric" });
  const label = original.quickWorkout?.slot === slot ? "Quick workout"
    : `${slot[0].toUpperCase()}${slot.slice(1)} workout`;
  let omitted;
  try {
    omitted = library.stageSavedWorkoutRoutine({ slot, entry: original, name: `${label} · ${date}`,
      exerciseOrder: workoutLog.exerciseOrder() });
  } catch (error) {
    showStatus(error.message, true);
    return;
  }
  showView("library");
  const name = element("library-routine-name");
  name.scrollIntoView({ block: "center" });
  name.focus({ preventScroll: true });
  showStatus(omitted ? `Routine draft created. ${omitted} archived or duplicate exercise ${omitted === 1 ? "entry needs" : "entries need"} review.`
    : "Routine draft created from the saved workout. Review and save it in Library.");
}

function removeQuickExercise(exerciseId) {
  if (busy || !quickWorkout || isPreviewDay()) return;
  const { slot, exercises } = quickWorkout;
  const chosen = exercises.find((item) => item.exerciseId === exerciseId);
  if (!chosen) return;
  const sets = workoutLog.read()[slot]?.[exerciseId] ?? [];
  if (sets.length && !window.confirm(`Remove ${chosen.name} and its sets from this workout?`)) return;
  const remaining = exercises.filter((item) => item !== chosen);
  quickWorkout = remaining.length || original?.quickWorkout ? { slot, exercises: remaining } : null;
  workoutLog.removeQuick(exerciseId, quickWorkout);
  markEdited();
  captureWorkoutDraft();
  updateEntryActions();
  (element("quick-workout-action").disabled ? element("daily-session-title") : element("quick-workout-action")).focus();
}

function showStatus(message = "", error = false) {
  status.hidden = !message;
  status.textContent = message;
  status.classList.toggle("error", error);
}

function setEntryStatus(message, error = false) {
  if (note.textContent !== message) note.textContent = message;
  note.classList.toggle("error", error);
}

async function request(path, options) {
  let response;
  try {
    response = await fetch(path, {
      cache: "no-store",
      credentials: "same-origin",
      signal: AbortSignal.timeout?.(12_000),
      ...options
    });
  } catch {
    throw new Error("The Fitness Log server could not be reached. Check your connection and try again.");
  }
  if (response.status === 401 || response.status === 403) {
    const error = new Error("Access denied. Keep a copy of any unsaved changes, then reload to sign in again.");
    error.status = response.status;
    throw error;
  }
  if (!response.ok && response.status !== 409) {
    const error = new Error(`The Fitness Log server returned HTTP ${response.status}.`);
    error.status = response.status;
    throw error;
  }
  return response;
}

function initialize() {
  if (!configRequest) {
    configRequest = (async () => {
      const response = await request("./api/config");
      const config = await response.json();
      if (config.mode !== "shared" || typeof config.timezone !== "string") {
        throw new Error("The server returned an invalid configuration.");
      }
      webUpdates.accept(config.webRelease);
      log.configure(config);
      serverUnits = log.units();
      features = config.features ?? {};
      const configuredToday = log.today();
      const configuredWeek = log.monday(configuredToday);
      if (activeDay === lastToday) activeDay = restoredDate(reloadContext?.day, firstDate, lastCalendarDate) ?? configuredToday;
      if (activeWeek === log.monday(lastToday)) {
        const previousWeek = restoredDate(reloadContext?.week, log.monday(firstDate), configuredWeek);
        activeWeek = previousWeek ? log.monday(previousWeek) : configuredWeek;
      }
      lastToday = configuredToday;
      element("health-auto").hidden = !features.healthSync;
      element("sign-out").hidden = !features.logout;
      configureMeasurements();
      syncDisplayUnits();
      if (features.exerciseFavorites) library.refreshExerciseFavorites(request);
      await Promise.all([
        library.initialize(features, config.routineDraftScope, {
          apply: applyWorkoutSwapReview,
          applied: refreshShared,
          openWorkout: ({ date, slot }) => {
            if (openWorkoutSession(date, slot)) focusWorkoutSession();
          }
        }), preferences.refresh(), window.FitnessEquipmentProfiles.refresh()
      ]);
      openDraftReviewLink();
    })().catch((error) => {
      configRequest = undefined;
      throw error;
    });
  }
  return configRequest;
}

function syncDisplayUnits() {
  if (!serverUnits) return false;
  const desired = preferences.displayUnits() ?? serverUnits;
  const pending = desired !== log.units();
  const profile = element("profile-settings");
  profile.hidden = false;
  profile.textContent = `Reporting timezone ${log.timezone()} · Server default ${serverUnits === "metric" ? "metric" : "imperial"}` +
    (pending && edited ? ". New display units apply after you save or discard the open daily entry." : "");
  if (!pending || edited) return false;
  log.configure({ timezone: log.timezone(), units: desired });
  configureMeasurements();
  return true;
}

function configureMeasurements() {
  for (const [name, maximum] of [["weight", 1000], ["waist", 2000]]) {
    const control = form.elements[name];
    control.step = log.units() === "imperial" && name === "waist" ? "0.01" : "0.1";
    const decimals = control.step === "0.01" ? 2 : 1;
    control.min = log.displayMeasurement(name, 0.1).toFixed(decimals);
    control.max = log.displayMeasurement(name, maximum).toFixed(decimals);
    element(`${name}-unit`).textContent = log.unit(name);
  }
  preferences.syncTargetUnits();
}

async function readStore() {
  const response = await request(api, { headers: { [workoutSetNotesHeader]: "1", [plannedSetNumbersHeader]: "1" } });
  const snapshot = await response.json();
  if (!Number.isSafeInteger(snapshot.revision) || snapshot.revision < 0) {
    throw new Error("The shared log returned an invalid revision.");
  }
  return {
    records: JSON.parse(log.makeBackup(snapshot.records)).records,
    revision: snapshot.revision,
    draftScope: journalDraftScope(response)
  };
}

function journalDraftScope(response) {
  const scope = response.headers.get(workoutDraftScopeHeader);
  return /^[a-f0-9]{64}$/.test(scope ?? "") ? scope : undefined;
}

function acceptWorkoutDraftScope(scope) {
  if (scope === workoutDraftScope) return;
  if (workoutDraftScope) {
    workoutLog.clearRestRecovery();
    setWrites.set(null, scope);
    pendingSetRow = null;
    setWriteIssue = undefined;
  }
  workoutDraftScope = scope;
  verifiedWorkoutDraft = undefined;
  workoutDraftView += 1;
}

async function writeStore(edit, { date, restoreRotationHistory = false, draftScope } = {}) {
  const singleDay = Boolean(date && features.dayJournalWrites && !restoreRotationHistory);
  for (let attempt = 0; attempt < 3; attempt += 1) {
    const snapshot = await readStore();
    if (draftScope && draftScope !== snapshot.draftScope) {
      acceptWorkoutDraftScope(snapshot.draftScope);
      throw new Error(workoutDraftScopeChanged);
    }
    const changed = edit(snapshot.records);
    if (!changed) return snapshot;
    const journal = singleDay ? { date, entry: snapshot.records[date] ?? null } : { records: snapshot.records };
    const payload = { ...journal, revision: snapshot.revision,
      ...(restoreRotationHistory && { restoreRotationHistory: true }), ...(draftScope && { draftScope }) };
    const response = await request(singleDay ? `${api}/day` : api, {
      method: "PUT",
      headers: { "Content-Type": "application/json", [workoutSetNotesHeader]: "1", [plannedSetNumbersHeader]: "1" },
      body: JSON.stringify(payload)
    });
    const confirmedScope = journalDraftScope(response);
    if (draftScope && confirmedScope !== draftScope && (response.ok || confirmedScope)) {
      acceptWorkoutDraftScope(confirmedScope);
      throw new Error(workoutDraftScopeChanged);
    }
    if (response.ok) {
      const saved = await response.json();
      if (!Number.isSafeInteger(saved.revision) || saved.revision < snapshot.revision) {
        throw new Error("The shared log returned an invalid revision.");
      }
      if (singleDay) {
        if (saved.date !== date || !Object.hasOwn(saved, "entry")) {
          throw new Error("The shared log returned an invalid saved day.");
        }
        const entry = log.clean(saved.entry, date);
        if (saved.entry !== null && entry === null) throw new Error("The shared log returned an invalid saved day.");
        if (entry === null) delete snapshot.records[date];
        else snapshot.records[date] = entry;
        return { records: snapshot.records, revision: saved.revision, draftScope: confirmedScope };
      }
      return { records: JSON.parse(log.makeBackup(saved.records)).records, revision: saved.revision, draftScope: confirmedScope };
    }
    if (attempt === 2) {
      const conflict = await response.json().catch(() => null);
      throw new Error(typeof conflict?.error === "string" ? conflict.error : "The shared log changed during the save. Try again.");
    }
  }
}

function acceptStore(snapshot) {
  acceptWorkoutDraftScope(snapshot.draftScope);
  records = snapshot.records;
  revision = snapshot.revision;
  library.setHistory(records);
  workoutCalendar.refresh(records);
  updateGettingStarted();
}

function updateGettingStarted() {
  gettingStarted.update({
    eligible: storageReady && preferences.ready() && library.emptySavedPlan() && Object.keys(records).length === 0,
    dismissed: preferences.setupDismissed()
  });
}

function setBusy(value, lockForm = false) {
  busy = value;
  if (value) refreshSequence += 1;
  if (lockForm) {
    for (const control of form.querySelectorAll("[name]")) control.disabled = value;
    workoutLog.disable(value);
  }
  updateEntryActions();
}

async function refreshShared() {
  if (busy) return;
  const sequence = ++refreshSequence;
  try {
    await initialize();
    const snapshot = await readStore();
    if (sequence !== refreshSequence) return;
    const firstLoad = !storageReady;
    storageReady = true;
    if (firstLoad && features.supplementalWorkouts) supplemental.enable();
    storageLabel.textContent = "Saved on your server";
    acceptStore(snapshot);
    if (!edited && !document.activeElement?.closest?.(".set-row")) showDay();
    else updateEntryActions();
    if (activeView === "week") renderWeek();
    if (activeView === "settings") {
      supplemental.refreshSchedule();
      renderHealthDetails();
      if (firstLoad) refreshHealthStatus();
    }
    refreshSyncedHealth();
    if (firstLoad) showStatus();
  } catch (error) {
    if (sequence !== refreshSequence) return;
    if (error.status === 401 || error.status === 403) {
      healthSourceDevices.clear();
      acceptWorkoutDraftScope(undefined);
      showWorkoutClock();
      showWorkoutDraft();
    }
    storageLabel.textContent = "Server unavailable";
    if (!storageReady) showStatus(`Unable to read your log. ${error.message}`, true);
  }
}

async function refreshHealthStatus() {
  if (!features.healthSync || activeView !== "settings" || document.visibilityState === "hidden") return;
  const status = element("health-auto-status");
  try {
    const response = await fetch("./api/health-sync", {
      cache: "no-store",
      credentials: "same-origin",
      signal: AbortSignal.timeout?.(12_000)
    });
    if (!response.ok) throw new Error("Status unavailable");
    const { lastSync } = await response.json();
    status.textContent = lastSync ? `Last device sync · ${new Intl.DateTimeFormat("en-GB", {
      timeZone: log.timezone(), dateStyle: "medium", timeStyle: "short"
    }).format(new Date(lastSync))}` : "Waiting for the first device sync.";
  } catch {
    status.textContent = "Couldn’t check automatic sync. Try reopening Fitness Log.";
  }
}

function readForm() {
  const entry = {};
  const tracking = preferences.tracking();
  for (const [name, value] of new FormData(form)) {
    if (hideTracking(tracking, trackingField.get(name))) {
      entry[name] = original?.[name];
    } else if (booleanFields.has(name)) {
      entry[name] = value === "" ? null : value === "yes";
    } else if (name === "weight" || name === "waist") {
      entry[name] = value === "" ? null : log.canonicalMeasurement(name, Number(value));
    } else if (numberFields.has(name)) {
      entry[name] = value === "" ? null : Number(value);
    } else {
      entry[name] = value;
    }
  }
  entry.workouts = workoutLog.read({ omitEmpty: true });
  const savedQuick = log.pruneQuickWorkout(quickWorkout, entry.workouts);
  if (savedQuick) entry.quickWorkout = savedQuick;
  if (Object.keys(exerciseSwaps).length) entry.exerciseSwaps = exerciseSwaps;
  entry.health = original?.health;
  const completion = pendingRotation ?? original?.rotationCompletion;
  if (completion) entry.rotationCompletion = completion;
  if (pendingRotation) entry.strength = true;
  return log.clean(entry, activeDay);
}

function hideTracking(tracking, section) {
  return tracking[section] === false && !editedTracking.has(section);
}

function showTrackingSections() {
  const tracking = preferences.tracking();
  for (const label of trackingLabels) label.hidden = hideTracking(tracking, label.dataset.trackingSection);
  const hasSavedCheckIn = jointFields.some((field) => original?.[field] != null && original[field] !== "");
  const showRecovery = tracking.recovery ?? (preferences.trackingDefaults().recovery || hasSavedCheckIn);
  element("joint-response").hidden = isPreviewDay() ||
    !(showRecovery || editedTracking.has("recovery"));
  element("tracking-draft-note").hidden = isPreviewDay() ||
    ![...editedTracking].some((section) => tracking[section] === false);
}

function showDay(entryStatus) {
  workoutSetNoteGuard.reset();
  if (!pendingSetWrite()) setWriteIssue = undefined;
  const preview = isPreviewDay();
  if (storageReady) supplemental.showDate(activeDay, preview);
  original = preview ? null : records[activeDay] ?? null;
  quickWorkout = original?.quickWorkout ?? null;
  exerciseSwaps = records[activeDay]?.exerciseSwaps ?? {};
  originalRevision = revision;
  originalWorkoutDraftScope = workoutDraftScope;
  pendingRotation = null;
  shownRotation = rotationMarker(library.planned(activeDay).rotation);
  edited = false;
  editedTracking.clear();
  syncDisplayUnits();
  stagedHealthBaselines.clear();
  form.classList.remove("is-edited");
  dateInput.value = activeDay;
  const dayLabel = log.formatDate(activeDay, dateOptions);
  element("day-label").textContent = dayLabel;
  const previewNotice = element("future-day-preview");
  previewNotice.hidden = !preview;
  previewNotice.textContent = preview ? `Workout preview. Logging opens on ${dayLabel}.` : "";
  element("response-date").textContent = preview ? "" :
    `Enter how you felt on ${log.formatDate(log.shift(activeDay, 1), dateOptions)} after activity on this entry date.`;
  element("next-day").disabled = activeDay >= lastCalendarDate;
  element("prev-day").disabled = activeDay <= firstDate;
  dateInput.min = firstDate;
  dateInput.max = lastCalendarDate;
  for (const control of form.querySelectorAll("[name]")) {
    const value = original?.[control.name];
    if (value == null) control.value = "";
    else if (booleanFields.has(control.name)) control.value = value ? "yes" : "no";
    else if (control.name === "weight" || control.name === "waist") {
      const decimals = control.step === "0.01" ? 2 : 1;
      control.value = log.displayMeasurement(control.name, value).toFixed(decimals);
    } else control.value = value;
  }
  const preferredSession = window.WorkoutPlan.renderDay(activeDay, original, records);
  if (preview || extraRideDay === activeDay) element("training").hidden = preview;
  for (const id of ["food-weight", "daily-save"]) element(id).hidden = preview;
  showTrackingSections();
  const workoutKey = JSON.stringify([activeDay, preview, workoutDraftScope, original?.workouts, quickWorkout,
    exerciseSwaps, shownRotation, original?.rotationCompletion]);
  if (renderedWorkoutKey !== workoutKey) {
    workoutLog.load(original?.workouts, activeDay, preferredSession, preview, records, quickWorkout, exerciseSwaps);
    renderedWorkoutKey = workoutKey;
  } else {
    workoutLog.updateHistory(records);
  }
  element("manual-health-date").textContent = preview ? "Choose today or a past day to enter values." : dayLabel;
  for (const [id, field] of manualHealthFields) {
    if (!manualHealthDraft.has(field)) element(id).value = original?.[field] ?? "";
  }
  renderHealthDay();
  setEntryStatus(entryStatus ?? (!storageReady ? "Connecting to your server" :
    original ? "Entry saved on your server" : "No entry saved for this date"));
  updateEntryActions();
}

function changeDay(date) {
  if (date === activeDay) return true;
  if (busy || supplemental.isSaving() || !date || date < firstDate || date > lastCalendarDate ||
      ((edited || manualHealthDraft.size || supplemental.hasDraft()) &&
        !window.confirm("Discard the changes you haven’t saved?"))) {
    dateInput.value = activeDay;
    return false;
  }
  manualHealthDraft.clear();
  if (editingWorkoutDraft) discardWorkoutDraft();
  activeDay = date;
  showStatus();
  showDay();
  if (!isPreviewDay()) refreshShared();
  return true;
}

function openWorkoutSession(date, slot) {
  if (!changeDay(date)) return false;
  showView("daily");
  workoutLog.select(slot);
  workoutSessionChanged();
  return true;
}

function focusWorkoutSession() {
  const heading = element("daily-session-title");
  heading.scrollIntoView({ block: "start" });
  heading.focus({ preventScroll: true });
}

function openProgressDay(date) {
  if (activeView !== "week" || !storageReady || busy || supplemental.isSaving() || !changeDay(date)) return;
  showView("daily");
  focusWorkoutSession();
}

async function openProgressSource({ date, slot, exerciseId, setNumber, set, context }) {
  if (!storageReady || busy || supplemental.isSaving() || date > log.today()) return;
  const sequence = ++progressSourceSequence;
  const scope = workoutDraftScope;
  const stillPending = () => {
    const sources = element("progress-exercise-sources");
    return sequence === progressSourceSequence && activeView === "week" && !busy &&
      sources?.open && sources.dataset.context === context;
  };
  let snapshot;
  try {
    snapshot = await readStore();
  } catch (error) {
    if (stillPending()) showStatus(`Unable to open the saved set. ${error.message}`, true);
    return;
  }
  if (!stillPending() || supplemental.isSaving()) return;
  if (workoutDraftScope !== scope || snapshot.draftScope !== scope || snapshot.revision < revision) {
    showStatus("The journal changed. Try opening the set again.", true);
    refreshShared();
    return;
  }
  refreshSequence += 1;
  acceptStore(snapshot);
  const savedSet = snapshot.records[date]?.workouts?.[slot]?.[exerciseId]?.[setNumber - 1];
  if (JSON.stringify(savedSet) !== JSON.stringify(set)) {
    renderWeek();
    showStatus("The saved set changed. Choose a set from the refreshed chart.", true);
    return;
  }
  if (!openWorkoutSession(date, slot)) return;
  if (!workoutLog.focusSavedSet(exerciseId, setNumber)) {
    focusWorkoutSession();
    showStatus("The saved set is unavailable in this workout draft.", true);
  }
}

async function saveEntry(event) {
  event.preventDefault();
  if (busy || pendingSetWrite() || !storageReady || isPreviewDay() || !workoutLog.validateSetNotes() || !form.reportValidity()) return;
  const startedAtSave = document.activeElement === saveButton;
  let movedFocus = false;
  let failed = false;
  const trackFocus = (event) => {
    if (event.target !== document.body && event.target !== saveButton) movedFocus = true;
  };
  if (startedAtSave) document.addEventListener("focusin", trackFocus, true);
  try {
    const date = activeDay;
    const draftScope = originalWorkoutDraftScope;
    const completion = pendingRotation;
    const selected = element("workout-session").value;
    const hasAdditions = Object.keys(workoutLog.snapshotDraft().addedExercises ?? {}).length > 0;
    const entry = readForm();
    const expected = { ...original, ...Object.fromEntries(stagedHealthBaselines) };
    const draft = entry ?? {};
    setBusy(true, true);
    showStatus();
    setEntryStatus("Saving…");
    const snapshot = await writeStore((current) => {
      const actual = log.clean(current[date], date);
      const converting = !expected.quickWorkout && draft.quickWorkout?.slot;
      if (converting && expected.workouts?.[converting] &&
          (!library.planAvailable() || !log.canContinueQuickWorkout(converting, library.planned(date, undefined, current),
            actual?.workouts, actual?.rotationCompletion, actual?.exerciseSwaps))) {
        throw new Error("This workout changed on another device or tab. Your draft is still here.");
      }
      if (draft.quickWorkout && !expected.quickWorkout && !expected.rotationCompletion && actual?.rotationCompletion) {
        throw new Error("This workout changed on another device or tab. Your draft is still here.");
      }
      if (completion && !sameRotation(actual?.rotationCompletion, completion)) {
        const { day, rotation } = library.planned(date, undefined, current);
        if (date !== log.today() || day !== selected || actual?.rotationCompletion || rotation?.completed ||
            !sameRotation(rotationMarker(rotation), completion)) {
          throw new Error("This rotation workout is no longer ready to complete. Toggle off completion to save your other edits.");
        }
      }
      const entries = [expected, draft, actual];
      const hasQuickWorkout = entries.some((entry) => entry?.quickWorkout);
      if (hasQuickWorkout &&
          workoutFieldsDiffer(expected, draft) && workoutFieldsDiffer(expected, actual) && workoutFieldsDiffer(draft, actual)) {
        throw new Error("This workout changed on another device or tab. Your draft is still here.");
      }
      const revised = { ...actual };
      for (const field of new Set([...Object.keys(expected), ...Object.keys(draft)])) {
        const before = fieldValue(expected[field]);
        const next = fieldValue(draft[field]);
        const latest = fieldValue(actual?.[field]);
        if (next === before || next === latest) continue;
        if (field === "exerciseSwaps") {
          const rebased = log.rebaseExerciseSwaps(expected.exerciseSwaps, draft.exerciseSwaps, actual?.exerciseSwaps);
          if (Object.keys(rebased).length) revised.exerciseSwaps = rebased;
          else delete revised.exerciseSwaps;
          continue;
        }
        if (latest !== before) {
          if (field === "workouts" && features.dayJournalWrites && draftScope && !hasQuickWorkout &&
              entries.every((entry) => fieldValue(entry?.exerciseSwaps) === fieldValue(expected.exerciseSwaps))) {
            const workouts = rebaseWorkoutExercises(expected.workouts, draft.workouts, actual?.workouts);
            if (Object.keys(workouts).length) revised.workouts = workouts;
            else delete revised.workouts;
            continue;
          }
          throw new Error("This field changed on another device or tab. Copy your draft before reloading to review the saved entry.");
        }
        if (Object.hasOwn(draft, field)) revised[field] = draft[field];
        else delete revised[field];
      }
      const saved = log.clean(revised, date);
      if (JSON.stringify(actual) === JSON.stringify(saved)) return false;
      if (saved) current[date] = saved;
      else if (current[date]) delete current[date];
      else return false;
      return true;
    }, { date, draftScope });
    if (completion && !sameRotation(snapshot.records[date]?.rotationCompletion, completion)) {
      throw new Error("The server did not confirm the rotation completion.");
    }
    acceptStore(snapshot);
    if (editingWorkoutDraft) discardWorkoutDraft();
    if (hasAdditions || quickWorkout || fieldValue(original?.exerciseSwaps ?? {}) !== fieldValue(exerciseSwaps)) renderedWorkoutKey = "";
    const outcome = completion ? "Rotation advanced." : records[date] ? "Entry saved." : "This date has no saved entry.";
    showDay(outcome);
    if (activeView !== "daily") showStatus(outcome);
    storageLabel.textContent = "Saved on your server";
    if (activeView === "week") renderWeek();
    if (activeView === "settings") renderHealthDetails();
  } catch (error) {
    failed = true;
    const outcome = `Unable to save. ${error.message}`;
    setEntryStatus(outcome, true);
    if (activeView !== "daily") showStatus(outcome, true);
  } finally {
    if (startedAtSave) document.removeEventListener("focusin", trackFocus, true);
    setBusy(false, true);
    if (failed && startedAtSave && !movedFocus && activeView === "daily" &&
        document.activeElement === document.body && !saveButton.disabled) {
      saveButton.focus({ preventScroll: true });
    }
  }
}

function fieldValue(value) {
  return value == null || value === "" ? "" : JSON.stringify(value);
}

function workoutFieldsDiffer(left, right) {
  return ["workouts", "quickWorkout"].some((field) => fieldValue(left?.[field]) !== fieldValue(right?.[field]));
}

function rebaseWorkoutExercises(baseline = {}, desired = {}, current = {}) {
  const workouts = { ...current };
  for (const slot of new Set([...Object.keys(baseline), ...Object.keys(desired)])) {
    const before = new Map(Object.entries(baseline[slot] ?? {}));
    const after = new Map(Object.entries(desired[slot] ?? {}));
    const saved = new Map(Object.entries(current[slot] ?? {}));
    for (const id of new Set([...before.keys(), ...after.keys()])) {
      const previous = fieldValue(before.get(id));
      const next = fieldValue(after.get(id));
      if (next === previous) continue;
      const existing = fieldValue(saved.get(id));
      if (existing !== previous && existing !== next) {
        throw new Error("Sets for the same exercise changed on another device or tab. Your draft is still here.");
      }
      if (after.has(id)) saved.set(id, after.get(id));
      else saved.delete(id);
    }
    if (saved.size) workouts[slot] = Object.fromEntries(saved);
    else delete workouts[slot];
  }
  return workouts;
}

function rows(items) {
  const list = document.createElement("ul");
  list.className = "row-list";
  for (const [label, value, detail] of items) {
    const row = document.createElement("li");
    const name = document.createElement("span");
    const number = document.createElement("strong");
    name.textContent = label;
    if (detail) {
      const description = document.createElement("small");
      description.className = "hint";
      description.textContent = detail;
      name.append(document.createElement("br"), description);
    }
    number.textContent = value;
    row.append(name, number);
    list.append(row);
  }
  return list;
}

function formatHealthValue(value, { unit, displayDigits = 3 }) {
  const number = value.toLocaleString("en-GB", { maximumFractionDigits: displayDigits });
  return unit ? `${number} ${unit}` : number;
}

function weekHealthRange(source = "", weekCount = window.FitnessProgress.defaultTrendWeeks) {
  const first = log.shift(activeWeek, -7 * (weekCount - 1));
  const start = first < firstDate ? firstDate : first;
  const last = log.shift(activeWeek, 6);
  const today = log.today();
  const end = last < today ? last : today;
  return { start, end, zone: log.timezone(), ...deviceHealth.sourcePreference(source) };
}

function progressWeekCount() {
  return Number(element("week-trend-range").value);
}

function separateHealthDay(range) {
  if (isPreviewDay() || (range.start <= activeDay && activeDay <= range.end)) return null;
  return { start: activeDay, end: activeDay, zone: range.zone };
}

function refreshSyncedHealth() {
  const openHealth = activeView === "settings" && element("health-details").open;
  const tracking = preferences.tracking();
  const weeklyReadings = activeView === "week" && (tracking.health !== false || tracking.measurements !== false);
  if (storageReady && weeklyReadings) healthSourceDevices.refresh();
  else healthSourceDevices.cancel();
  if (!storageReady || (!openHealth && !weeklyReadings)) {
    healthWeeks.cancel();
    healthDay.cancel();
    return;
  }
  const range = weeklyReadings ? weekHealthRange(weekHealthSource, progressWeekCount()) : weekHealthRange();
  healthWeeks.refresh(range);
  healthDay.refresh(openHealth ? separateHealthDay(range) : null);
}

function updateHealthSourceOptions(choices) {
  const group = element("week-health-device-options");
  group.replaceChildren(...choices.map(({ label, value }) => new Option(label, value)));
  group.hidden = !choices.length;
  if (deviceHealth.sourcePreference(weekHealthSource).preferDevice &&
      !choices.some(({ value }) => value === weekHealthSource)) {
    weekHealthSource = "";
    if (activeView === "week") refreshSyncedHealth();
  }
  if (activeView === "week") renderWeek();
}

function renderSyncedHealth() {
  if (activeView === "week") renderWeek();
  if (activeView === "settings") renderHealthDetails();
}

function showDeviceHealthStatus(node, error, readingsShown, message) {
  node.hidden = !(error || readingsShown);
  node.textContent = error ? "Couldn’t load some synced device readings." : readingsShown ? message : "";
}

function renderHealthDay() {
  const saved = isPreviewDay() ? {} : records[activeDay] ?? {};
  const range = weekHealthRange();
  const days = healthWeeks.current(range).days;
  const readings = days[activeDay] ?? healthDay.current(separateHealthDay(range)).days[activeDay];
  const dailyFields = { steps: { label: "Steps", unit: "" }, sleepMinutes: { label: "Sleep", unit: "min" } };
  const healthValues = Object.entries(saved.health ?? {}).map(([key, value]) => {
    const metric = log.healthMetrics[key];
    return [metric.label, formatHealthValue(value, metric)];
  });
  for (const [key, reading] of deviceHealth.gapReadings(saved, readings)) {
    const metric = dailyFields[key] ?? log.healthObservationMetrics[key];
    const name = `${metric.label} · ${reading.source}`;
    if (key === "totalEnergyKcal") {
      healthValues.push([name, log.formatRecordedTotalEnergy(reading.value), log.formatTotalEnergyCoverage(reading)]);
    } else {
      healthValues.push([name, formatHealthValue(reading.value, metric)]);
    }
  }
  element("health-day-values").replaceChildren(...(healthValues.length ? [rows(healthValues)] : []));
}

function renderWeek() {
  const tracking = preferences.tracking();
  const weekCount = progressWeekCount();
  const device = healthWeeks.current(weekHealthRange(weekHealthSource, weekCount));
  const stages = tracking.health !== false && !device.loading && !device.error && !device.unsupported
    ? device.sleepStages : null;
  const totalEnergyDays = tracking.health !== false ? deviceHealth.recordedTotalEnergyDays(device.days) : {};
  const progressRecords = deviceHealth.presentationRecords(records, device.days, (metric) =>
    (metric === "weightKg" || metric === "waistCm" ? tracking.measurements : tracking.health) !== false);
  const workoutTime = features.workoutDuration && storageReady && activeView === "week"
    ? workoutTimeReader?.read(activeWeek, weekCount) : undefined;
  const report = log.summarize(progressRecords, activeWeek, {
    workoutTimeDays: workoutTime?.report?.daily.map(({ date }) => date)
  });
  element("week-label").textContent = `${log.formatDate(activeWeek, shortDate)} – ${log.formatDate(report.weekEnd, shortDate)}`;
  element("week-coverage").textContent = `${report.loggedDays} of 7 days with data`;
  element("next-week").disabled = activeWeek >= log.monday(log.today());
  element("prev-week").disabled = activeWeek <= log.monday(firstDate);
  const jumpDate = element("week-date");
  jumpDate.min = log.monday(firstDate);
  jumpDate.max = log.today();
  jumpDate.value = activeWeek;
  const showHealth = tracking.health !== false || tracking.measurements !== false;
  const sourceControl = element("week-health-source-control");
  sourceControl.hidden = !showHealth || device.unsupported ||
    !(progressRecords !== records || Object.keys(totalEnergyDays).length || Object.keys(stages ?? {}).length || weekHealthSource ||
      !element("week-health-device-options").hidden ||
      (device.loading && !sourceControl.hidden));
  element("week-health-source").value = weekHealthSource;
  showDeviceHealthStatus(element("week-device-health"), showHealth && device.error,
    showHealth && !sourceControl.hidden && device.loading, "Loading synced readings…");
  window.FitnessProgress.render(element("week-content"), progressRecords, activeWeek, tracking, stages, weekCount, workoutTime,
    openProgressSource, storageReady ? {
      today: log.today(), min: firstDate, max: lastCalendarDate,
      planned: library.planAvailable() ? library.planned : undefined, choose: openProgressDay
    } : undefined);
  const details = element("week-health-details");
  if (details.open && tracking.health === false) details.close();
  if (details.open) window.FitnessProgress.renderHealthDetails(element("week-health-details-content"),
    progressRecords, activeWeek, {
      pickerId: "week-health-metric", includeMeasurements: tracking.measurements !== false, weekCount, totalEnergyDays
    });
}

function renderHealthDetails() {
  if (element("health-details").open) {
    const range = weekHealthRange();
    const device = healthWeeks.current(range);
    const day = healthDay.current(separateHealthDay(range));
    const progressRecords = deviceHealth.presentationRecords(records, device.days);
    const totalEnergyDays = deviceHealth.recordedTotalEnergyDays(device.days);
    showDeviceHealthStatus(element("health-device-status"), device.error || day.error,
      progressRecords !== records || Object.keys(totalEnergyDays).length > 0 ||
        deviceHealth.gapReadings(records[activeDay], day.days[activeDay]).length > 0,
      "Synced readings fill missing values. Use the manual fields to enter your own steps or sleep.");
    window.FitnessProgress.renderHealthDetails(element("health-details-content"), progressRecords, activeWeek, { totalEnergyDays });
    renderHealthDay();
  }
}

function changeWeek(week) {
  if (week !== activeWeek) progressSourceSequence += 1;
  activeWeek = week;
  refreshSyncedHealth();
  renderWeek();
  refreshShared();
}

function showView(view) {
  if (view === activeView) return;
  progressSourceSequence += 1;
  activeView = view;
  if (view !== "week") workoutTimeReader?.clear();
  if (view !== "week" && element("week-health-details").open) element("week-health-details").close();
  if (view !== "daily") workoutCalendar.close();
  for (const tab of tabs) {
    const active = tab.dataset.view === view;
    if (active) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
    element(`${tab.dataset.view}-view`).hidden = !active;
  }
  screenAwake?.refresh();
  showWorkoutClock();
  showStatus();
  if (view === "week") renderWeek();
  if (view === "settings") renderHealthDetails();
  if (view === "week" || view === "settings") preferences.refresh();
  if (view === "library" && features.exerciseFavorites) library.refreshExerciseFavorites(request);
  if (view === "library" || view === "settings") window.FitnessEquipmentProfiles.refresh();
  refreshSyncedHealth();
  refreshShared();
  refreshHealthStatus();
  window.scrollTo(0, 0);
  element(`${view}-title`).focus({ preventScroll: true });
}

function openGettingStarted(action) {
  if (action === "routine") return createWorkoutRoutine();
  showView(action === "starter" ? "library" : "settings");
  const selector = {
    starter: ".starter-plans > summary",
    history: "#workout-csv-tools details > summary",
    equipment: "#equipment-profiles-title"
  }[action];
  const target = document.querySelector(selector);
  if (!target) return;
  if (target.parentElement.tagName === "DETAILS") target.parentElement.open = true;
  target.scrollIntoView({ block: "start" });
  target.focus({ preventScroll: true });
}

function createWorkoutRoutine() {
  showView("library");
  library.startNewRoutine();
}

async function applyWorkoutSwapReview({ date }, submit) {
  if (!storageReady || busy || supplemental.isSaving()) {
    throw new Error("Wait for the current workout request to finish and try again.");
  }
  const stored = readWorkoutDraft();
  if ((stored && (stored.date === date || !stored.fingerprint)) ||
      (date === activeDay && (edited || manualHealthDraft.size || supplemental.hasDraft()))) {
    throw new Error("Save or clear your open workout draft before applying this exercise swap.");
  }
  setBusy(true, true);
  try {
    return await submit();
  } finally {
    setBusy(false, true);
  }
}

function openDraftReviewLink() {
  const hash = window.location.hash;
  const routine = features.routineDrafts && /^#routine-drafts(?:\/([0-9a-f]{32}))?$/.exec(hash);
  const swap = features.workoutSwapDrafts && /^#workout-swap-drafts(?:\/([0-9a-f]{32}))?$/.exec(hash);
  if (!routine) library.clearDraftReviewTarget();
  if (!swap) library.clearSwapReviewTarget();
  if (!routine && !swap) return;
  showView("library");
  if (routine) library.openDraftReviews(routine[1]);
  else library.openSwapReviews(swap[1]);
}

window.addEventListener("hashchange", openDraftReviewLink);

function downloadFile(filename, data, type) {
  const url = URL.createObjectURL(new Blob([data], { type }));
  const download = document.createElement("a");
  download.download = filename;
  download.href = url;
  document.body.append(download);
  download.click();
  download.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

async function exportBackup() {
  try {
    const data = log.makeBackup((await readStore()).records);
    downloadFile(`fitness-log-${log.today()}.json`, data, "application/json");
    showStatus("Backup prepared. Find it in your browser’s downloads.");
  } catch (error) {
    showStatus(`Unable to export. ${error.message}`, true);
  }
}

async function exportWorkoutCsv() {
  await initialize();
  const snapshot = await readStore();
  const data = window.FitnessWorkoutCsv.serialize(snapshot.records, (id) => library.getExercise(id).name);
  downloadFile(`fitness-log-workouts-${log.today()}.csv`, data, "text/csv;charset=utf-8");
}

async function applyWorkoutCsv(groups, { external = false } = {}) {
  if (busy || !storageReady) throw new Error("Wait for the shared log to be ready and try again.");
  setBusy(true);
  try {
    let result;
    acceptStore(await writeStore((current) => {
      const options = external ? library.workoutCsvCompatibility?.() ?? {} : {};
      result = window.FitnessWorkoutCsvMerge.mergeSelected(current, groups, options);
      Object.assign(current, result.updates);
      return result.applied > 0;
    }));
    storageLabel.textContent = "Saved on your server";
    if (!edited) showDay();
    if (activeView === "week") renderWeek();
    return { applied: result.applied, existing: result.existing, conflicts: result.conflicts };
  } finally {
    setBusy(false);
  }
}

async function importBackup(event) {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file || busy || !storageReady) return;
  const restoreQuickOption = element("restore-matching-quick-workouts");
  const restoreMatchingQuickWorkouts = restoreQuickOption?.checked === true;
  if (restoreQuickOption) restoreQuickOption.checked = false;
  setBusy(true);
  try {
    const imported = log.parseBackup(await file.text());
    const restoreRotationHistory = Object.values(imported).some(({ rotationCompletion }) => Boolean(rotationCompletion));
    let updated = 0;
    let restoredQuick = 0;
    acceptStore(await writeStore((current) => {
      updated = restoredQuick = 0;
      for (const [date, entry] of Object.entries(imported)) {
        const before = current[date];
        const merged = log.mergeMissingValues(before, entry, { restoreMatchingQuickWorkouts });
        if (merged === before) continue;
        if (restoreMatchingQuickWorkouts && merged.quickWorkout && !before?.quickWorkout) restoredQuick += 1;
        current[date] = merged;
        updated += 1;
      }
      return updated > 0;
    }, { restoreRotationHistory }));
    storageReady = true;
    storageLabel.textContent = "Saved on your server";
    if (!edited) showDay();
    if (activeView === "week") renderWeek();
    if (activeView === "settings") renderHealthDetails();
    const restored = restoredQuick
      ? ` Restored the exercise names and order for ${restoredQuick} Quick ${restoredQuick === 1 ? "Workout" : "Workouts"}.` : "";
    showStatus(updated
      ? `Filled missing values on ${updated} ${updated === 1 ? "day" : "days"}. Previously saved values were kept.${restored}`
      : "This backup has no additional values to import.");
  } catch (error) {
    showStatus(`Unable to import. ${error.message}`, true);
  } finally {
    setBusy(false);
  }
}

async function importHealth(event) {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file || busy || !storageReady) return;
  const feedback = element("health-import-status");
  setBusy(true);
  feedback.classList.remove("error");
  feedback.textContent = "Reading your export on this device…";
  try {
    const today = log.today();
    const daily = await window.AppleHealthImport.parse(file, {
      startDate: firstDate, endDate: today, timeZone: log.timezone()
    });
    const imported = Object.entries(daily);
    if (!imported.length) throw new Error("No supported Health records were found in this export.");
    let updated = 0;
    let retained = 0;
    acceptStore(await writeStore((current) => {
      updated = 0;
      retained = 0;
      for (const [date, counts] of imported) {
        const payload = { ...current[date], health: { ...current[date]?.health } };
        let keptExisting = false;
        function fill(target, key, value) {
          if (value == null) return;
          if (target[key] == null) target[key] = value;
          else if (target[key] !== value) keptExisting = true;
        }
        for (const key of ["steps", "sleepMinutes"]) fill(payload, key, counts[key]);
        for (const [key, value] of Object.entries(counts.health ?? {})) fill(payload.health, key, value);
        if (keptExisting) retained += 1;
        const next = log.clean(payload);
        if (JSON.stringify(current[date]) === JSON.stringify(next)) continue;
        current[date] = next;
        updated += 1;
      }
      return updated > 0;
    }));
    storageReady = true;
    storageLabel.textContent = "Saved on your server";
    if (!edited) showDay();
    if (activeView === "week") renderWeek();
    if (activeView === "settings") renderHealthDetails();
    const outcome = updated
      ? `Filled missing Health values on ${updated.toLocaleString("en-GB")} ${updated === 1 ? "day" : "days"}.`
      : "No new Health values to import.";
    const conflicts = retained
      ? ` Kept existing readings where they differed on ${retained.toLocaleString("en-GB")} ${retained === 1 ? "day" : "days"}.`
      : "";
    feedback.textContent = outcome + conflicts;
  } catch (error) {
    feedback.classList.add("error");
    feedback.textContent = `Unable to import. ${error.message}`;
  } finally {
    setBusy(false);
  }
}

window.addEventListener("fitness:plan-changed", () => {
  updateGettingStarted();
  workoutCalendar.refresh(records);
  renderedWorkoutKey = "";
  if (storageReady) {
    supplemental.refreshDate();
    if (activeView === "settings") supplemental.refreshSchedule();
  }
  if (storageReady && !edited && !busy) showDay();
  else updateRotationActions(busy || !storageReady || isPreviewDay());
  if (storageReady && activeView === "week") renderWeek();
});
window.addEventListener("fitness:preferences-changed", () => {
  updateGettingStarted();
  if (syncDisplayUnits() && storageReady) showDay();
  else showTrackingSections();
  if (activeView === "week") renderWeek();
  refreshSyncedHealth();
});
window.addEventListener("fitnesslog-health-readings-removed", () => {
  healthSourceDevices.invalidate();
  healthWeeks.clear();
  healthDay.clear();
  refreshSyncedHealth();
  renderSyncedHealth();
});
window.addEventListener("fitness:edit-muscle-targets", () => {
  showView("settings");
  element("muscle-set-target-editor").open = true;
  const summary = element("muscle-set-target-summary");
  summary.scrollIntoView({ block: "start" });
  summary.focus({ preventScroll: true });
});
showDay();
if (reloadContext?.view !== "daily" && tabs.some((tab) => tab.dataset.view === reloadContext?.view)) {
  showView(reloadContext.view);
} else {
  refreshShared();
}
form.addEventListener("submit", saveEntry);
form.addEventListener("input", (event) => {
  if (!storageReady || isPreviewDay() || event.target.matches("[data-ignore-edit]")) return;
  if (event.target.matches(".set-note")) workoutSetNoteGuard.mark();
  markEdited();
  const section = trackingField.get(event.target.name);
  if (section) {
    editedTracking.add(section);
    showTrackingSections();
  }
  if (event.target.closest(".set-row") && !event.target.matches(".set-setup, .set-note")) captureWorkoutDraft();
});
element("resume-workout-draft").addEventListener("click", async () => {
  const draft = readWorkoutDraft();
  if (!draft || busy || edited || manualHealthDraft.size || !storageReady || draft.date > log.today()) return;
  const opened = workoutDraftContext(draft.date);
  const openedDay = activeDay;
  const serialized = JSON.stringify(draft);
  const stillCurrent = () => !busy && !edited && !manualHealthDraft.size && activeView === "daily" && activeDay === openedDay &&
    revision === opened.revision && log.timezone() === opened.zone && workoutDraftScope === opened.scope &&
    draft.date <= log.today() && JSON.stringify(readWorkoutDraft()) === serialized;
  let snapshot;
  if (draft.scope) {
    try { snapshot = await readStore(); } catch (error) {
      if (stillCurrent()) {
        if (error.status === 401 || error.status === 403) {
          acceptWorkoutDraftScope(undefined);
          showWorkoutDraft();
        }
        showStatus(`Unable to verify this workout draft. ${error.message}`, true);
      }
      return;
    }
    if (!stillCurrent() || (snapshot.draftScope === opened.scope && snapshot.revision < opened.revision)) return;
  }
  const context = snapshot ? workoutDraftContext(draft.date, snapshot) : opened;
  const matches = draft.fingerprint ? await workoutDraft.verifyBaseline(draft, context) : matchesWorkoutDraft(draft, context);
  if (!stillCurrent()) return;
  const verifiedRotation = matches && draft.rotationCompletion
    ? await verifiedDraftRotation(draft, snapshot?.records ?? records) : null;
  if (!stillCurrent()) return;
  if (snapshot) {
    acceptStore(snapshot);
    if (!matches || activeDay === draft.date) showDay();
  }
  if (!matches) {
    showWorkoutDraft();
    if (context.scope !== opened.scope) showStatus(workoutDraftScopeChanged, true);
    return;
  }
  if (!changeDay(draft.date)) return;
  if (draft.quickWorkout) {
    quickWorkout = draft.quickWorkout;
    workoutLog.updateQuick(quickWorkout);
  }
  if (draft.exerciseSwaps !== undefined) exerciseSwaps = draft.exerciseSwaps;
  workoutLog.restoreDraft(workoutDraft.materialize(draft, context.entry?.workouts), draft.selected, exerciseSwaps, draft.addedExercises);
  editingWorkoutDraft = true;
  markEdited();
  if (draft.rotationCompletion) {
    const choice = rotationForCompletion();
    if (verifiedRotation && choice?.day === element("workout-session").value && sameRotation(choice.marker, verifiedRotation)) {
      pendingRotation = verifiedRotation;
    } else {
      captureWorkoutDraft();
      if (!editingWorkoutDraft) {
        edited = false;
        form.classList.remove("is-edited");
        setEntryStatus("");
      }
      showStatus(context.entry?.rotationCompletion ? "This date’s rotation completion was already saved."
        : draft.date !== log.today() ? "Rotation completion can only be marked on today’s workout."
          : "The staged completion could not be verified. Review the current rotation before marking it again.");
    }
  }
  updateEntryActions();
});
element("discard-workout-draft").addEventListener("click", () => {
  if (!busy && window.confirm("Discard the workout draft saved in this tab?")) {
    discardWorkoutDraft();
  }
});
element("sign-out").addEventListener("submit", () => {
  if (!workoutDraftScope) workoutLog.clearRestRecovery();
  acceptWorkoutDraftScope(undefined);
  discardWorkoutDraft();
  library.clearRoutineRecovery();
  window.WorkoutLogger.clearIntervalRecovery?.();
});
dateInput.addEventListener("change", () => changeDay(dateInput.value));
element("prev-day").addEventListener("click", () => changeDay(log.shift(activeDay, -1)));
element("next-day").addEventListener("click", () => changeDay(log.shift(activeDay, 1)));
element("today").addEventListener("click", () => changeDay(log.today()));
element("jump-to-workout").addEventListener("click", (event) => {
  event.preventDefault();
  const heading = element("daily-session-title");
  heading.scrollIntoView({ block: "start" });
  heading.focus({ preventScroll: true });
});
element("edit-supplemental-schedule").addEventListener("click", () => {
  showView("settings");
  const heading = element("supplemental-settings-title");
  heading.scrollIntoView({ block: "start" });
  heading.focus({ preventScroll: true });
});
element("daily-week").addEventListener("click", (event) => {
  const day = event.target.closest("button[data-date]");
  if (day && changeDay(day.dataset.date)) {
    element("daily-week").querySelector('[aria-current="date"]')?.focus({ preventScroll: true });
  }
});
element("strength-done").addEventListener("click", () => {
  if (busy || !storageReady || isPreviewDay()) return;
  const hadDraft = edited;
  const field = form.elements.strength;
  field.value = field.value === "yes" ? "" : "yes";
  markEdited();
  updateEntryActions();
  if (!hadDraft) form.requestSubmit(saveButton);
});
element("mark-rotation").addEventListener("click", () => {
  if (busy || !storageReady || isPreviewDay()) return;
  const choice = rotationForCompletion();
  if (!pendingRotation && (!choice || choice.day !== element("workout-session").value)) return;
  pendingRotation = pendingRotation ? null : choice.marker;
  markEdited();
  captureWorkoutDraft();
  updateEntryActions();
});
element("show-rotation-workout").addEventListener("click", () => {
  if (busy || !storageReady) return;
  const choice = rotationForCompletion();
  if (!choice) return;
  workoutLog.select(choice.day);
  updateEntryActions();
  element("daily-session-title").focus();
});
element("yesterday").addEventListener("click", () => {
  const yesterday = log.shift(log.today(), -1);
  if (activeDay === yesterday || changeDay(yesterday)) {
    element("next-morning").open = true;
    element("next-morning").scrollIntoView({ block: "nearest" });
    form.elements.kneeNext.focus({ preventScroll: true });
  }
});
tabs.forEach((tab) => tab.addEventListener("click", () => showView(tab.dataset.view)));
element("workouts-new-routine").addEventListener("click", createWorkoutRoutine);
element("open-routine-library").addEventListener("click", () => showView("library"));
element("quick-workout-action").addEventListener("click", openQuickWorkout);
element("add-session-exercise").addEventListener("click", openAddSessionExercise);
element("repeat-workout-today").addEventListener("click", repeatWorkoutToday);
element("workout-to-routine").addEventListener("click", useWorkoutAsRoutine);
element("prev-week").addEventListener("click", () => changeWeek(log.shift(activeWeek, -7)));
element("next-week").addEventListener("click", () => changeWeek(log.shift(activeWeek, 7)));
element("this-week").addEventListener("click", () => changeWeek(log.monday(log.today())));
element("week-date").addEventListener("change", (event) => {
  if (event.target.value && event.target.checkValidity()) changeWeek(log.monday(event.target.value));
  else renderWeek();
});
element("week-trend-range").addEventListener("change", () => {
  refreshSyncedHealth();
  renderWeek();
});
element("week-health-source").addEventListener("change", (event) => {
  weekHealthSource = event.currentTarget.value;
  refreshSyncedHealth();
  renderWeek();
});
element("week-content").addEventListener("click", (event) => {
  if (preferences.tracking().health === false || !event.target.closest("[data-action='health-metrics']")) return;
  const details = element("week-health-details");
  if (!details.open) details.showModal();
  renderWeek();
});
element("week-health-details").addEventListener("close", () => {
  if (activeView === "week") {
    document.querySelector("#week-content [data-action='health-metrics']")?.focus({ preventScroll: true });
  }
});
element("health-details").addEventListener("toggle", () => {
  renderHealthDetails();
  refreshSyncedHealth();
});
function workoutSessionChanged() {
  const cleared = pendingRotation && rotationForCompletion()?.day !== element("workout-session").value;
  if (cleared) pendingRotation = null;
  if (edited) captureWorkoutDraft();
  updateEntryActions();
  if (activeView === "settings" && !isPreviewDay()) {
    showView("daily");
    element("daily-session-title").scrollIntoView({ block: "start" });
  }
  if (cleared) showStatus("Rotation completion cleared after selecting a different workout.");
}

element("workout-session").addEventListener("change", workoutSessionChanged);
element("daily-workout-session").addEventListener("change", ({ currentTarget }) => {
  if (currentTarget.disabled || currentTarget.parentElement.hidden || !currentTarget.value) return;
  workoutLog.select(currentTarget.value);
  workoutSessionChanged();
});
element("log-extra-ride").addEventListener("click", () => {
  if (busy || isPreviewDay()) return;
  extraRideDay = activeDay;
  element("training").hidden = false;
  showView("daily");
  form.elements.rideMinutes.focus();
});
const manualHealthForm = element("manual-health-form");
manualHealthForm.addEventListener("input", (event) => {
  const field = manualHealthFields.get(event.target.id);
  if (!field || !storageReady || isPreviewDay() || manualHealthDraft.has(field)) return;
  manualHealthDraft.set(field, original?.[field]);
});
manualHealthForm.addEventListener("submit", (event) => {
  event.preventDefault();
  if (busy || !storageReady || isPreviewDay() || !manualHealthDraft.size) return;
  const hadDraft = edited;
  for (const [id, field] of manualHealthFields) {
    if (!manualHealthDraft.has(field)) continue;
    if (!stagedHealthBaselines.has(field)) stagedHealthBaselines.set(field, manualHealthDraft.get(field));
    form.elements[field].value = element(id).value;
  }
  manualHealthDraft.clear();
  markEdited();
  if (hadDraft) {
    showStatus("Health values added to your open entry. Save it in Workouts.");
  } else {
    form.requestSubmit(saveButton);
  }
});
element("export").addEventListener("click", exportBackup);
element("import").addEventListener("click", () => element("backup-file").click());
element("backup-file").addEventListener("change", importBackup);
window.FitnessWorkoutCsvReview.mount(element("workout-csv-tools"), {
  prepare: async () => {
    await initialize();
    const snapshot = await readStore();
    if (snapshot.revision >= revision) acceptStore(snapshot);
  },
  getRecords: () => records,
  getExercises: library.workoutCsvExercises,
  getCompatibility: library.workoutCsvCompatibility,
  apply: applyWorkoutCsv,
  exportCsv: exportWorkoutCsv,
  notify: showStatus
});
element("import-health").addEventListener("click", () => element("health-file").click());
element("health-file").addEventListener("change", importHealth);
function refreshReportingDate() {
  const today = log.today();
  if (today === lastToday || !storageReady || busy || edited || manualHealthDraft.size ||
      supplemental.hasDraft() || supplemental.isSaving() || document.querySelector("dialog[open]")) return false;
  if (activeDay === lastToday) activeDay = today;
  if (activeWeek === log.monday(lastToday)) activeWeek = log.monday(today);
  lastToday = today;
  showDay();
  if (activeView === "week") renderWeek();
  if (activeView === "settings") renderHealthDetails();
  return true;
}

function refreshAfterResume() {
  refreshReportingDate();
  if (activeView === "week") workoutTimeReader?.refresh();
  refreshShared();
  webUpdates.check();
  supplemental.refreshDate();
  preferences.refresh();
  if (features.exerciseFavorites) library.refreshExerciseFavorites(request);
  refreshHealthStatus();
}

window.addEventListener("focus", refreshAfterResume);
window.addEventListener("online", refreshAfterResume);
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") refreshAfterResume();
});
window.setInterval(() => {
  if (document.visibilityState !== "visible") return;
  const dateChanged = refreshReportingDate();
  screenAwake?.refresh();
  if (window.navigator.onLine !== false) {
    if (dateChanged) refreshShared();
    if (activeView === "week") workoutTimeReader?.refresh();
    webUpdates.check();
  }
}, 90_000);
