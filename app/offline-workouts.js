"use strict";

(() => {
  const snapshotPath = "./api/offline-workouts";
  const quickSnapshotPath = snapshotPath + "?quick=1";
  const dayReviewPath = snapshotPath + "/day";
  const version = 5;
  const supportedVersions = new Set([1, 2, 3, 4, version]);
  const clockRejectedCode = "offline_operation_clock";
  const baselineConflictCode = "offline_baseline_conflict";
  const rotationConflictCode = "rotation_conflict";
  const swapPlanConflictCode = "offline_swap_plan_conflict";
  const maxQuickExercises = 16;
  const maxSetsPerExercise = 8;
  const quick = window.FitnessOfflineQuick;
  const swaps = window.FitnessOfflineSwaps;

  function sameSet(left, right) {
    const keys = Object.keys(left);
    return keys.length === Object.keys(right).length && keys.every((key) => left[key] === right[key]);
  }

  function sameSets(left, right) {
    return left.length === right.length && left.every((set, index) => sameSet(set, right[index]));
  }

  function mergeSetAppends(before, device, server, distinctIntents) {
    const count = before.length;
    if (device.length <= count || server.length <= count || device.length + server.length - count > maxSetsPerExercise ||
        !sameSets(before, device.slice(0, count)) || !sameSets(before, server.slice(0, count))) return null;
    const added = device.slice(count);
    const alreadyAdded = server.slice(count);
    if (!distinctIntents && added.some((set) => alreadyAdded.some((other) => sameSet(set, other)))) return null;
    return [...server, ...added];
  }

  function mergeUnpositionedSets(before, device, server, allowAppends, distinctIntents) {
    // A rejected keyed append may match an independent append byte for byte.
    if (sameSets(server, before) || (sameSets(device, server) && !(distinctIntents && device.length > before.length))) {
      return device;
    }
    if (sameSets(device, before)) return server;
    return allowAppends ? mergeSetAppends(before, device, server, distinctIntents) : null;
  }

  function mergePositionedSets(before, device, server, preference, distinctIntents) {
    const ordinary = (sets) => sets.filter((set) => set.plannedSetNumber === undefined);
    const positioned = (sets) => new Map(sets.filter((set) => set.plannedSetNumber !== undefined)
      .map((set) => [set.plannedSetNumber, set]));
    const older = positioned(before);
    const mine = positioned(device);
    const theirs = positioned(server);
    const rows = new Map();
    const equal = (left, right) => left === right || (left && right && sameSet(left, right));
    let conflict = false;
    for (const number of new Set([...theirs.keys(), ...mine.keys(), ...older.keys()])) {
      const previous = older.get(number);
      const local = mine.get(number);
      const remote = theirs.get(number);
      if (equal(remote, previous)) rows.set(number, local);
      else if (equal(local, previous) || equal(local, remote)) rows.set(number, remote);
      else {
        conflict = true;
        rows.set(number, preference === "device" ? local : remote);
      }
    }
    const localOrdinary = ordinary(device);
    const remoteOrdinary = ordinary(server);
    const ordinaryResult = mergeUnpositionedSets(ordinary(before), localOrdinary, remoteOrdinary, true, distinctIntents);
    const unplaced = ordinaryResult ?? (preference === "device" ? localOrdinary : remoteOrdinary);
    const sets = [];
    let unplacedIndex = 0;
    // Preserve the server's compact ordering and append work absent from it.
    for (const set of [...server, ...device]) {
      const number = set.plannedSetNumber;
      if (number === undefined) {
        if (unplacedIndex < unplaced.length) sets.push(unplaced[unplacedIndex++]);
      } else {
        const row = rows.get(number);
        if (row) sets.push(row);
        rows.delete(number);
      }
    }
    if (sets.length > maxSetsPerExercise) return null;
    return { sets, conflict: conflict || ordinaryResult === null };
  }

  function mergeWorkouts(baseline, device, server, preference, allowAppends = false, distinctIntents = false) {
    const merged = {};
    const conflicts = [];
    const slots = new Set([...Object.keys(baseline), ...Object.keys(device), ...Object.keys(server)]);
    for (const slot of slots) {
      const old = baseline[slot] ?? {};
      const local = device[slot] ?? {};
      const remote = server[slot] ?? {};
      const exercises = new Set([...Object.keys(old), ...Object.keys(local), ...Object.keys(remote)]);
      const session = {};
      for (const exercise of exercises) {
        const before = old[exercise] ?? [];
        const mine = local[exercise] ?? [];
        const theirs = remote[exercise] ?? [];
        const positioned = [...before, ...mine, ...theirs].some((set) => set.plannedSetNumber !== undefined);
        const mergedRows = positioned && allowAppends ? mergePositionedSets(before, mine, theirs, preference, distinctIntents) : null;
        const sets = mergedRows?.sets ?? mergeUnpositionedSets(before, mine, theirs, allowAppends && !positioned, distinctIntents);
        if (mergedRows?.conflict || sets === null) {
          conflicts.push({ slot, exercise, device: mine, server: theirs });
        }
        const chosen = sets ?? (preference === "device" ? mine : theirs);
        if (chosen.length) session[exercise] = chosen;
      }
      if (Object.keys(session).length) merged[slot] = session;
    }
    return { workouts: merged, conflicts };
  }

  function withUnsentDate(state, date, unsent) {
    const { unsentDates, ...rest } = state;
    const dates = { ...unsentDates };
    if (unsent === undefined) delete dates[date];
    else dates[date] = unsent;
    return Object.keys(dates).length ? { ...rest, unsentDates: dates } : rest;
  }

  function queueWorkout(state, date, workouts, rotationCompletion = state.pending[date]?.rotationCompletion,
    quickWorkout = state.pending[date]?.quickWorkout, baselineEpoch = state.dayWriteEpochs?.[date] ?? state.writeEpoch,
    swapEdit = state.pending[date]) {
    const saved = state.pending[date];
    const unsent = state.unsentDates?.[date];
    const mayHaveSent = unsent === false || (saved && unsent !== true);
    const baseline = saved?.baseline ?? state.workouts[date] ?? {};
    const pending = { ...state.pending };
    const hasQuick = quickWorkout !== undefined;
    const quickBaseline = hasQuick
      ? Object.hasOwn(saved ?? {}, "quickBaseline") ? saved.quickBaseline : state.quickWorkouts?.[date] ?? null
      : undefined;
    const swapBaseline = saved?.exerciseSwapsBaseline ?? state.exerciseSwaps?.[date] ?? {};
    const swapChanged = hasSwapEdits(swapEdit) && !swaps.same(swapBaseline, swapEdit.exerciseSwaps);
    const slots = new Set([...Object.keys(baseline), ...Object.keys(workouts)]);
    const equal = [...slots].every((slot) => {
      const left = baseline[slot] ?? {};
      const right = workouts[slot] ?? {};
      const ids = new Set([...Object.keys(left), ...Object.keys(right)]);
      return [...ids].every((id) => sameSets(left[id] ?? [], right[id] ?? []));
    });
    if (equal && !rotationCompletion && !swapChanged && (!hasQuick || quick.same(quickBaseline, quickWorkout))) {
      delete pending[date];
      // Reverting locally does not prove that the server still has this old baseline.
      return withUnsentDate({ ...state, pending }, date, mayHaveSent ? false : undefined);
    }
    const writeEpoch = saved ? saved.writeEpoch : !mayHaveSent && baselineEpoch;
    if (swapChanged && (!validWriteEpoch(writeEpoch) || !validPlanRevision(swapEdit.planRevision))) {
      throw new Error("Refresh the saved plan while connected before replacing exercises.");
    }
    pending[date] = { baseline, workouts, ...(rotationCompletion && { rotationCompletion }),
      ...(hasQuick && { quickBaseline, quickWorkout }), ...(writeEpoch && { writeEpoch }),
      ...(swapChanged && { exerciseSwapsBaseline: swapBaseline, exerciseSwaps: swapEdit.exerciseSwaps,
        planRevision: swapEdit.planRevision }) };
    return saved || mayHaveSent ? { ...state, pending } : withUnsentDate({ ...state, pending }, date, true);
  }

  function rotationMarker({ id, routineId, ordinal }) {
    return { rotationId: id, routineId, ordinal };
  }

  function sameRotationCompletion(left, right) {
    return Boolean(left && right && left.rotationId === right.rotationId &&
      left.routineId === right.routineId && left.ordinal === right.ordinal);
  }

  function validWriteEpoch(value) {
    return typeof value === "string" && /^[A-Za-z0-9_-]{32}$/.test(value);
  }

  function differentWriteEpoch(before, current) {
    return (validWriteEpoch(before) || validWriteEpoch(current)) && before !== current;
  }

  function validPlanRevision(revision) {
    return Number.isSafeInteger(revision) && revision >= 0;
  }

  function hasSwapEdits(entry) {
    return Object.hasOwn(entry ?? {}, "exerciseSwaps");
  }

  function isRecord(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
  }

  window.FitnessOfflineWorkouts = { mergeWorkouts, queueWorkout };
  if (typeof document === "undefined") return;

  const byId = (id) => document.getElementById(id);
  const message = byId("offline-status");
  const userAgent = navigator.userAgent;
  if (/(?:^|\s)FitnessLogiOS\/\d+(?:\.\d+)*(?=\s|$)/.test(userAgent)) {
    const canOpenBrowser = /(?:^|\s)FitnessLogBrowserHandoff\/1(?=\s|$)/.test(userAgent);
    message.textContent = canOpenBrowser
      ? "Set up offline workouts in Safari or the Home Screen app."
      : "Open your Fitness Log server address in Safari to set up offline workouts. To install the app, tap Share, then Add to Home Screen.";
    message.hidden = false;
    if (canOpenBrowser) {
      const link = byId("offline-open-browser");
      link.href = "fitnesslog://browser";
      link.parentElement.hidden = false;
    }
    return;
  }

  const log = window.FitnessLog;
  const library = window.FitnessLibrary;
  const vaults = window.FitnessOfflineVault;
  const access = byId("offline-access");
  const workspace = byId("offline-workspace");
  const recovery = byId("offline-conflict");
  const rotationRecovery = byId("offline-rotation-conflict");
  const swapRecovery = byId("offline-swap-conflict");
  const syncButton = byId("offline-sync");
  const rotationButton = byId("offline-mark-rotation");
  const rotationSelect = byId("offline-show-rotation");
  const demoDisclosure = byId("offline-demo-pack");
  const demoSelection = byId("offline-demo-selection");
  const demoScopePicker = byId("offline-demo-scope");
  const demoSize = byId("offline-demo-size");
  const demoSaved = byId("offline-demo-saved");
  const demoMessage = byId("offline-demo-status");
  const demoSave = byId("offline-demo-save");
  const demoRemove = byId("offline-demo-remove");
  const passphrase = byId("offline-passphrase");
  const dateInput = byId("offline-date");
  const form = byId("offline-editor");
  const draftGuard = log.createSetNoteGuard();
  const draftReview = byId("offline-draft-review");
  const draftList = byId("offline-draft-list");
  const draftFeedback = byId("offline-draft-status");
  const discardEdits = byId("offline-discard-edits");
  const sets = byId("offline-sets");
  const picker = byId("offline-routine");
  const addExercise = byId("offline-add-exercise");
  const editor = window.WorkoutLogger.editor(sets, picker, markEdited, {
    removeQuickExercise, removeAddedExercise, chooseExerciseSwap, undoExerciseSwap, canEditExerciseSwaps,
    restRecovery: { mode: "offline", scope: () => state?.installation }
  });
  let vault;
  let vaultSession;
  let vaultChanges;
  let state;
  let conflict;
  let staleRotationDate;
  let staleSwapDate;
  let activeDate;
  let quickWorkout;
  let exerciseSwaps = {};
  let exerciseDialog;
  let hasCopy = false;
  let edited = false;
  let activeDraft;
  let draftTimer;
  let listedDrafts = {};
  let draftListRequest = 0;
  let busy = false;
  let demoInfo;
  let demoAction;
  let demoChecking = false;
  let demoScope;
  let demoSelections;
  let demoSelectionSupported = false;
  let demoSequence = 0;
  const screenAwake = window.FitnessWorkoutScreenAwake?.mount({
    checkbox: byId("workout-screen-awake"),
    help: byId("workout-screen-awake-help"),
    status: byId("workout-screen-awake-status"),
    eligible: () => Boolean(vault && state && activeDate === log.today())
  });
  const demoReadyHint = "Your 3D demos are ready to use offline.";
  const demoUpdateHint = "Connect and refresh the saved plan, then close and reopen Fitness Log to update the offline files.";
  const pendingEditHint = "This workout is waiting for its sync result. Choose Sync saved workouts to retry or review it before editing this date.";
  const draftCopyHint = "Could not save your edits as a separate draft. Keep this page open or free draft space in another tab, then try saving again.";
  const invalidReceiptHint = "The server returned an invalid sync receipt. Your changes remain saved on this device. Choose Sync saved workouts to retry.";
  const removedCopyHint = "The offline copy was removed in another tab.";
  const replacedCopyHint = "The offline copy was replaced in another tab. Unlock the new copy to continue.";

  function status(text = "", error = false) {
    message.hidden = !text;
    message.textContent = text;
    message.classList.toggle("error", error);
  }

  function markEdited() {
    if (!vault || pendingLocked(activeDate)) return;
    if (!activeDraft) {
      activeDraft = {
        id: window.crypto.randomUUID(),
        version: null,
        context: {
          format: 1, date: activeDate, installation: state.installation, timezone: state.timezone,
          before: structuredClone(tabWorkout(state, activeDate)),
          vaultEpoch: state.writeEpoch, dayEpoch: tabWriteEpoch(state, activeDate),
          editorPlanRevision: state.planRevision,
          planRevision: state.pending[activeDate]?.planRevision ?? state.planRevision,
        },
      };
    }
    edited = true;
    form.classList.add("is-edited");
    draftReview.hidden = true;
    discardEdits.hidden = false;
    activeDraft.dirty = true;
    draftGuard.mark();
    showDraftFeedback("Saving draft…");
    if (draftTimer === undefined && !activeDraft.saving) {
      draftTimer = window.setTimeout(() => void flushDraft(), 160);
    }
    if (!addExercise.hidden) showAddition();
  }

  function showDraftFeedback(text = "", error = false) {
    if (draftFeedback.textContent !== text) draftFeedback.textContent = text;
    draftFeedback.hidden = !text;
    draftFeedback.classList.toggle("error", error);
  }

  function cancelDraftTimer() {
    if (draftTimer === undefined) return;
    window.clearTimeout(draftTimer);
    draftTimer = undefined;
  }

  function clearDraftEditor() {
    cancelDraftTimer();
    activeDraft = undefined;
    draftGuard.reset();
    discardEdits.hidden = true;
    showDraftFeedback();
  }

  async function flushDraft() {
    cancelDraftTimer();
    const opened = vault;
    const draft = activeDraft;
    if (!opened || !draft || draft.discarding) return false;
    if (draft.saving) return draft.saving;
    if (!draft.dirty) return Boolean(draft.version);
    draft.saving = (async () => {
      while (activeDraft === draft && vault === opened && draft.dirty && !draft.discarding) {
        draft.dirty = false;
        try {
          const record = {
            ...draft.context, savedAt: Date.now(),
            snapshot: structuredClone(editor.snapshotDraft()),
            quickWorkout: structuredClone(quickWorkout),
            exerciseSwaps: structuredClone(exerciseSwaps),
          };
          if (!draft.conflict) {
            try {
              draft.version = await opened.saveDraft(draft.id, record, { expectedVersion: draft.version });
            } catch (error) {
              if (error.code !== "draft-conflict") throw error;
              draft.conflict = true;
            }
          }
          if (draft.conflict) {
            if (activeDraft !== draft || vault !== opened || draft.discarding) return false;
            const previousId = draft.id;
            const id = window.crypto.randomUUID();
            draft.version = await opened.saveDraft(id, record, { expectedVersion: null });
            draft.id = id;
            draft.conflict = false;
            draft.sharedCheckpoint = true;
            if (activeDraft === draft && vault === opened) {
              delete listedDrafts[previousId];
              await refreshDrafts(opened).catch(() => {});
            }
          }
          if (activeDraft !== draft || vault !== opened) return false;
          listedDrafts[draft.id] = { version: draft.version, draft: record };
          vaultChanges?.postMessage("drafts");
        } catch (error) {
          if (activeDraft !== draft || vault !== opened) return false;
          draft.dirty = true;
          showDraftFeedback(draft.conflict ? draftCopyHint
            : "Draft could not be saved. Keep this page open or choose Save on this device.", true);
          return false;
        }
      }
      if (activeDraft !== draft || vault !== opened || draft.discarding) return false;
      draftGuard.reset();
      showDraftFeedback("Draft saved on this device.");
      return true;
    })();
    try {
      return await draft.saving;
    } finally {
      draft.saving = undefined;
    }
  }

  function showDraftReview() {
    const records = !vault || edited ? [] : Object.entries(listedDrafts);
    records.sort(([, left], [, right]) => right.draft.savedAt - left.draft.savedAt);
    draftReview.hidden = records.length === 0;
    draftList.replaceChildren(...records.map(([id, record]) => {
      const { date, savedAt } = record.draft;
      const item = document.createElement("li");
      item.className = "draft-review-row";
      const label = document.createElement("p");
      const day = log.formatDate(date, { weekday: "short", day: "numeric", month: "short", year: "numeric" });
      label.textContent = `${day} · ${new Intl.DateTimeFormat(undefined, {
        hour: "numeric", minute: "2-digit", timeZone: state.timezone,
      }).format(savedAt)}`;
      const actions = document.createElement("div");
      actions.className = "backup-actions";
      const action = (text, className, handler) => {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = text;
        button.className = className;
        button.addEventListener("click", () => perform(handler, button));
        return button;
      };
      item.append(label);
      const issue = draftContextIssue(record.draft);
      if (issue) {
        const explanation = document.createElement("p");
        explanation.className = "hint";
        explanation.textContent = issue;
        const details = document.createElement("details");
        const summary = document.createElement("summary");
        summary.textContent = "View draft details";
        details.append(summary);
        for (const [slot, exercises] of Object.entries(record.draft.snapshot.workouts)) {
          for (const [id, sets] of Object.entries(exercises)) {
            const text = document.createElement("p");
            text.textContent = `${library.getExercise(id).name} · ${slot} · ${displaySets(sets)}`;
            details.append(text);
          }
        }
        item.append(explanation, details);
      } else {
        actions.append(action("Resume draft", "button offline-draft-resume", () => resumeDraft(id, record)));
      }
      actions.append(action("Discard draft", "button quiet offline-draft-discard", () => discardDraft(id, record)));
      item.append(actions);
      return item;
    }));
  }

  async function refreshDrafts(opened = vault) {
    if (!opened) return;
    const request = ++draftListRequest;
    const records = await opened.readDrafts();
    if (opened !== vault || request !== draftListRequest) return;
    listedDrafts = Object.fromEntries(Object.entries(records).filter(([, { draft }]) =>
      draft?.format === 1 && draft.installation === state.installation && draft.timezone === state.timezone &&
      typeof draft.date === "string" && /^\d{4}-\d{2}-\d{2}$/.test(draft.date) &&
      Number.isSafeInteger(draft.savedAt) && Math.abs(draft.savedAt) <= 8_640_000_000_000_000 &&
      isRecord(draft.before?.workouts) && isRecord(draft.snapshot?.workouts)));
    showDraftReview();
  }

  function draftContextIssue(draft) {
    if (draft.date < dateInput.min || draft.date > dateInput.max) {
      return "This draft’s date is outside the saved workout history.";
    }
    if (pendingLocked(draft.date)) return pendingEditHint;
    if (differentWriteEpoch(draft.vaultEpoch, state.writeEpoch) ||
        differentWriteEpoch(draft.dayEpoch, tabWriteEpoch(state, draft.date))) {
      return "The server restored this workout. You can still review the original draft here.";
    }
    if (draft.editorPlanRevision !== state.planRevision) {
      return "The saved plan has changed. You can still review the original draft here.";
    }
    return "";
  }

  function resumeDraft(id, { version: checkpoint, draft }) {
    if (edited) return;
    const issue = draftContextIssue(draft);
    if (issue) throw new Error(issue);
    showDay(draft.date);
    const { snapshot, quickWorkout: savedQuick, exerciseSwaps: savedSwaps, savedAt, ...context } = draft;
    quickWorkout = structuredClone(savedQuick ?? null);
    exerciseSwaps = structuredClone(savedSwaps ?? {});
    editor.updateQuick(quickWorkout);
    editor.restoreDraft(structuredClone(snapshot.workouts), snapshot.selected, exerciseSwaps, snapshot.addedExercises);
    activeDraft = { id, version: checkpoint, context, resumed: true };
    edited = true;
    form.classList.add("is-edited");
    discardEdits.hidden = false;
    showDraftReview();
    showWorkoutActions();
    showDraftFeedback("Draft restored. Choose Save on this device when it is ready to sync.");
    window.requestAnimationFrame(() => {
      if (activeDraft?.id === id && !workspace.hidden) byId("daily-session-title").focus();
    });
  }

  async function discardDraft(id, record, inEditor = false) {
    if (!window.confirm("Discard this unfinished workout draft?")) return;
    const opened = vault;
    if (inEditor) {
      record.discarding = true;
      cancelDraftTimer();
    }
    let updatedElsewhere = false;
    try {
      if (inEditor) {
        await record.saving;
        id = record.id;
      }
      if (opened !== vault) return;
      if (record.version) await opened.deleteDraft(id, { expectedVersion: record.version });
    } catch (error) {
      if (error.code !== "draft-conflict") throw error;
      await refreshDrafts();
      if (!inEditor) throw new Error("Another tab changed this draft. Check the latest draft before discarding it.");
      updatedElsewhere = Boolean(listedDrafts[id]);
    } finally {
      if (inEditor) record.discarding = false;
    }
    if (!updatedElsewhere) {
      delete listedDrafts[id];
      vaultChanges?.postMessage("drafts");
    }
    if (inEditor) {
      clearDraftEditor();
      hideReviews();
      showDay(activeDate);
    }
    await refreshDrafts();
    status(updatedElsewhere ? "Local edits discarded. A newer saved draft is still available."
      : "Draft discarded. Saved workouts are still available.");
    if (inEditor) window.requestAnimationFrame(() => {
      if (!workspace.hidden) byId("daily-session-title").focus();
    });
  }

  function setText(id, text) {
    byId(id).textContent = text;
  }

  async function demoWorker() {
    const service = navigator.serviceWorker;
    const worker = service.controller ?? (await service.getRegistration?.("./"))?.active;
    if (!worker || typeof MessageChannel !== "function") throw new Error(demoUpdateHint);
    return worker;
  }

  async function demoPackRequest(action, selection, target) {
    const worker = target ?? await demoWorker();
    return new Promise((resolve, reject) => {
      const { port1, port2 } = new MessageChannel();
      const timeout = window.setTimeout(() => {
        finish(action === "status" ? demoUpdateHint : "This took too long. Reopen this section to check the download status.");
      }, action === "status" ? 3_000 : 135_000);
      function finish(error, info) {
        window.clearTimeout(timeout);
        port1.close();
        if (error) reject(new Error(error));
        else resolve(info);
      }
      port1.onmessage = ({ data }) => {
        if (data?.ok === true && typeof data.supported === "boolean" && typeof data.available === "boolean" &&
            (data.retained === undefined || typeof data.retained === "boolean") &&
            Number.isSafeInteger(data.bytes) && data.bytes >= 0 && Number.isSafeInteger(data.models) && data.models >= 0 &&
            (data.limitBytes === undefined || (Number.isSafeInteger(data.limitBytes) && data.limitBytes > 0 &&
              typeof data.savedAvailable === "boolean" && typeof data.savedAll === "boolean" &&
              Number.isSafeInteger(data.savedBytes) && data.savedBytes >= 0 &&
              Number.isSafeInteger(data.savedModels) && data.savedModels >= 0))) {
          finish(null, data);
        } else {
          finish(typeof data?.error === "string" && data.error.length <= 240 ? data.error : demoUpdateHint);
        }
      };
      port1.onmessageerror = () => finish(demoUpdateHint);
      try {
        worker.postMessage({ type: "fitness-offline-media", action,
          ...(selection !== undefined && { selection }) }, [port2]);
      } catch {
        port2.close();
        finish(demoUpdateHint);
      }
    });
  }

  function setDemoSelections() {
    const plan = library.parsePlanImport(state.plan);
    const moves = window.WorkoutPlan;
    const routines = plan.routines.map(({ id, name, exercises }) => {
      const clips = new Set();
      for (const { exerciseId } of exercises) {
        const exercise = library.getExercise(exerciseId);
        const key = exercise.catalogDemo ?? exercise.id;
        const variant = exercise.demoVariant?.clip ?? (exercise.bandCue ? `${exercise.id}-band` : undefined);
        if (moves.hasDetailedDemo?.(key)) clips.add(key);
        if (variant && moves.hasDetailedDemo?.(variant)) clips.add(variant);
      }
      return { id: `routine:${id}`, name, clips: [...clips].sort() };
    }).filter(({ clips }) => clips.length);
    demoSelections = new Map([["all", null]]);
    const all = document.createElement("option");
    all.value = "all";
    all.textContent = "All available demos";
    const choices = [all];
    if (routines.length) {
      const planned = document.createElement("option");
      planned.value = "saved";
      planned.textContent = "Demos in my saved routines";
      demoSelections.set("saved", [...new Set(routines.flatMap(({ clips }) => clips))].sort());
      choices.push(planned);
      const individual = document.createElement("optgroup");
      individual.label = "Individual routines";
      for (const { id, name, clips } of routines) {
        const option = document.createElement("option");
        option.value = id;
        option.textContent = name;
        individual.append(option);
        demoSelections.set(id, clips);
      }
      choices.push(individual);
    }
    demoScopePicker.replaceChildren(...choices);
    if (demoScope && !demoSelections.has(demoScope)) demoScope = demoSelections.has("saved") ? "saved" : "all";
    demoScopePicker.value = demoScope ?? "all";
  }

  function demoCapacity(bytes) {
    const unit = bytes < 1_048_576 ? "KiB" : "MiB";
    const size = (bytes / (unit === "MiB" ? 1_048_576 : 1024)).toLocaleString(undefined, { maximumFractionDigits: 1 });
    return `${size} ${unit}`;
  }

  function demoStorageLabel(models, bytes, scoped) {
    const label = scoped ? models === 1 ? "model file" : "model files" : models === 1 ? "form demo" : "form demos";
    return `${models} ${label} · about ${demoCapacity(bytes)} of device storage`;
  }

  function showDemoPack(text, error = false) {
    const supported = demoInfo?.supported ?? false;
    const available = demoInfo?.available ?? false;
    const retained = demoInfo?.retained ?? false;
    const scoped = demoInfo?.limitBytes !== undefined;
    demoSelection.hidden = !demoSelectionSupported;
    demoSize.hidden = !supported && !(scoped && demoInfo.models);
    if (!demoSize.hidden) {
      demoSize.textContent = demoStorageLabel(demoInfo.models, demoInfo.bytes, scoped);
    }
    demoSaved.hidden = !scoped || !demoInfo.savedAvailable || available;
    if (!demoSaved.hidden) demoSaved.textContent = `Current download · ${demoStorageLabel(demoInfo.savedModels, demoInfo.savedBytes, true)}`;
    demoSave.hidden = !supported || available;
    demoSave.textContent = demoInfo?.savedAvailable && !available ? "Change offline download" :
      supported && retained ? "Update 3D demos" : "Save 3D demos";
    demoRemove.hidden = !available && !retained && !demoInfo?.savedAvailable;
    demoScopePicker.disabled = Boolean(demoAction);
    demoSave.disabled = demoRemove.disabled = Boolean(demoAction) || demoChecking;
    demoMessage.hidden = !text;
    demoMessage.textContent = text ?? "";
    demoMessage.classList.toggle("error", error);
  }

  function demoPackStatusText(info) {
    if (info.available) return demoReadyHint;
    if (info.limitBytes !== undefined) {
      if (info.bytes > info.limitBytes) return `This selection exceeds the ${demoCapacity(info.limitBytes)} download limit. Choose a smaller scope.`;
      if (info.models === 0) return "This selection has no detailed 3D demos.";
      if (info.savedAvailable) return "Your current download is ready. Save this selection to change it.";
    }
    if (!info.supported) return demoUpdateHint;
    return info.retained ? "Update 3D demos to use the current pack offline." : "";
  }

  async function checkDemoPack() {
    if (!vault || !demoDisclosure.open || demoAction) return;
    const sequence = ++demoSequence;
    demoChecking = true;
    showDemoPack("Checking for downloaded demos…");
    let text;
    let failed = false;
    try {
      const selected = demoSelections?.get(demoScope) ?? null;
      let info = await demoPackRequest("status", selected);
      if (sequence !== demoSequence) return;
      if (info.limitBytes !== undefined && !demoSelections) setDemoSelections();
      if (info.limitBytes !== undefined && !demoScope) {
        demoScope = !info.savedAll && demoSelections.has("saved") ? "saved" : "all";
        demoScopePicker.value = demoScope;
        if (demoScope === "saved") info = await demoPackRequest("status", demoSelections.get(demoScope));
      }
      if (sequence !== demoSequence) return;
      demoSelectionSupported = info.limitBytes !== undefined;
      if (Array.isArray(demoSelections?.get(demoScope)) && info.limitBytes === undefined) {
        demoInfo = { ...info, available: false, retained: info.available || info.retained, supported: false };
        text = demoUpdateHint;
        return;
      }
      demoInfo = info;
      text = demoPackStatusText(info);
    } catch (error) {
      if (sequence !== demoSequence) return;
      if (demoInfo) demoInfo = { ...demoInfo, available: false, supported: false, bytes: 0, models: 0,
        retained: demoInfo.available || demoInfo.retained };
      text = error.message;
      failed = true;
    } finally {
      if (sequence === demoSequence) {
        demoChecking = false;
        showDemoPack(text, failed);
      }
    }
  }

  async function changeDemoPack(action) {
    const download = action === "download";
    const initiatingButton = download ? demoSave : demoRemove;
    if (!vault || demoAction || demoChecking || initiatingButton.hidden) return;
    const sequence = ++demoSequence;
    demoAction = action;
    const selection = demoSelections?.get(demoScope);
    const controlWasFocused = document.activeElement === initiatingButton;
    let text = download ? "Downloading 3D demos…" : "Removing downloaded demos…";
    let failed = false;
    showDemoPack(text);
    try {
      const worker = await demoWorker();
      if (download && Array.isArray(selection)) {
        // An older worker ignores selection arguments and would download the whole library.
        // Quote this selection with the same worker that will receive the explicit download.
        const quote = await demoPackRequest("status", selection, worker);
        if (sequence !== demoSequence) return;
        if (quote.limitBytes === undefined) throw new Error(demoUpdateHint);
        if (!quote.supported) throw new Error(demoPackStatusText(quote));
      }
      const info = await demoPackRequest(action, selection, worker);
      if (sequence !== demoSequence) return;
      demoInfo = info;
      if (download && !demoInfo.supported) throw new Error(demoUpdateHint);
      if (download && !demoInfo.available) throw new Error("The 3D demos are still unavailable. Connect and try again.");
      text = demoInfo.available ? demoReadyHint : "Downloaded 3D demos removed.";
    } catch (error) {
      text = error.message;
      failed = true;
    } finally {
      demoAction = undefined;
      if (sequence !== demoSequence) {
        void checkDemoPack();
        return;
      }
      const focused = document.activeElement;
      showDemoPack(text, failed);
      if (demoDisclosure.open && vault && !failed && controlWasFocused &&
          (focused === initiatingButton || focused === document.body)) {
        const nextButton = demoSave.hidden ? demoRemove : demoSave;
        const nextControl = nextButton.hidden ? demoDisclosure.querySelector("summary") : nextButton;
        nextControl?.focus({ preventScroll: true });
      }
    }
  }

  function showAccess() {
    access.hidden = Boolean(vault);
    workspace.hidden = !vault;
    passphrase.value = "";
    setText("offline-access-title", hasCopy ? "Unlock this device" : "Prepare this device");
    setText("offline-access-hint", hasCopy
      ? "Unlock your local workouts with the passphrase you chose for this device."
      : "While signed in and connected, choose an offline passphrase of at least 12 characters. Your plan and recent workout sets will be encrypted on this device.");
    setText("offline-open", hasCopy ? "Unlock workouts" : "Prepare offline workouts");
    byId("offline-remove").hidden = !hasCopy;
  }

  function hideReviews() {
    if (conflict?.tabVault && conflict.tabVault !== vault) conflict.tabVault.close();
    conflict = staleRotationDate = staleSwapDate = undefined;
    recovery.hidden = rotationRecovery.hidden = swapRecovery.hidden = true;
    form.inert = false;
    byId("offline-conflict-quick").replaceChildren();
    byId("offline-conflict-quick").hidden = true;
    byId("offline-conflict-swaps").replaceChildren();
    byId("offline-conflict-swaps").hidden = true;
  }

  function pendingLocked(date, saved = state) {
    return Boolean(saved?.pending[date] && (saved.attempts?.[date] || saved.unsentDates?.[date] !== true));
  }

  function lock() {
    vaultSession?.abort();
    vaultSession = undefined;
    clearDraftEditor();
    listedDrafts = {};
    draftListRequest += 1;
    draftList.replaceChildren();
    draftReview.hidden = true;
    if (vault) vault.close();
    vault = state = undefined;
    editor.clearRestRecovery();
    screenAwake?.refresh();
    if (exerciseDialog?.open) exerciseDialog.close();
    exerciseDialog = quickWorkout = undefined;
    demoSequence += 1;
    demoChecking = false;
    demoInfo = demoScope = demoSelections = undefined;
    demoSelectionSupported = false;
    demoScopePicker.replaceChildren();
    showDemoPack();
    exerciseSwaps = {};
    hideReviews();
    library.clearOfflinePlan();
    editor.load({}, log.today());
    byId("offline-queue").replaceChildren();
    byId("offline-conflict-sets").replaceChildren();
    picker.replaceChildren();
    edited = false;
    showAccess();
  }

  function showCopyChange(copyStatus) {
    hasCopy = copyStatus === "replaced";
    lock();
    status(hasCopy ? replacedCopyHint : removedCopyHint, true);
  }

  async function checkStoredCopy() {
    const opened = vault;
    if (!opened) {
      if (busy) return true;
      const exists = await vaults.exists();
      if (!busy && !vault && hasCopy !== exists) {
        hasCopy = exists;
        showAccess();
      }
      return true;
    }
    const copyStatus = await opened.storageStatus();
    if (opened !== vault) return Boolean(vault);
    if (copyStatus === "current") return true;
    showCopyChange(copyStatus);
    return false;
  }

  function checkCopyInBackground() {
    // Messages are hints. IndexedDB determines whether this tab's copy really changed.
    return checkStoredCopy().catch(() => {});
  }

  function showQueue() {
    const entries = Object.entries(state.pending).sort(([a], [b]) => a.localeCompare(b));
    setText("offline-queue-summary", entries.length
      ? `${entries.length} ${entries.length === 1 ? "day has" : "days have"} changes waiting to sync.`
      : "All saved workouts are up to date.");
    syncButton.disabled = entries.length === 0;
    byId("offline-queue").replaceChildren(...entries.map(([date, entry]) => {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "button quiet";
      const formatted = log.formatDate(date, { weekday: "short", day: "numeric", month: "short", year: "numeric" });
      button.textContent = entry.rotationCompletion ? `${formatted} · rotation completion`
        : entry.quickWorkout ? `${formatted} · Quick workout` : formatted;
      button.addEventListener("click", () => selectDay(date));
      item.append(button);
      return item;
    }));
  }

  function setHistory(history) {
    const progress = state.rotationProgress;
    library.setHistory(history, progress);
    if (!progress || state.rotationNeedsRefresh) return;
    const completions = { ...progress.completions };
    for (const [date, entry] of Object.entries(state.pending).sort(([a], [b]) => a.localeCompare(b))) {
      if (date < state.firstDate || !entry.rotationCompletion || Object.hasOwn(completions, date)) continue;
      const rotation = library.planned(date).rotation;
      if (!rotation || rotation.completed || !sameRotationCompletion(entry.rotationCompletion, rotationMarker(rotation))) continue;
      completions[date] = entry.rotationCompletion;
      library.setHistory(history, { ...progress, completions });
    }
  }

  function canMarkRotation(date, rotation) {
    return !pendingLocked(date) && !quickWorkout && date === log.today() && rotation && !rotation.completed &&
      state.rotationProgress?.rotationId === rotation.id && !state.rotationNeedsRefresh &&
      !state.pending[date]?.rotationCompletion;
  }

  function showRotation(date, session) {
    const { day, rotation } = session;
    const queued = state.pending[date]?.rotationCompletion;
    const available = canMarkRotation(date, rotation);
    const selected = picker.value === day;
    const section = byId("offline-rotation");
    section.hidden = Boolean(quickWorkout) || (!rotation && !queued);
    rotationButton.hidden = !available || !selected;
    rotationSelect.hidden = !available || selected;
    if (section.hidden) return;
    let text = "Refresh the saved plan while connected to mark a rotation workout here.";
    if (queued) text = "Rotation completion is saved on this device and will sync with your workout.";
    else if (rotation.completed) text = "Rotation workout completed.";
    else if (date !== log.today()) text = "You can mark today’s rotation workout here.";
    else if (available) text = selected
      ? "Mark this workout complete when you’re ready to advance the rotation."
      : "Open the planned rotation workout to mark it complete.";
    setText("offline-rotation-status", text);
  }

  function savedWorkouts(date) {
    return state.pending[date]?.workouts ?? state.workouts[date];
  }

  function savedExerciseSwaps(date) {
    return state.pending[date]?.exerciseSwaps ?? state.exerciseSwaps?.[date] ?? {};
  }

  function hasSavedWorkout(date) {
    return Boolean(Object.keys(savedWorkouts(date) ?? {}).length || state.pending[date]?.rotationCompletion ||
      state.rotationProgress?.completions?.[date] || Object.keys(date === activeDate ? exerciseSwaps : savedExerciseSwaps(date)).length);
  }

  function canContinueSavedWorkout(date, workouts = savedWorkouts(date)) {
    const completed = state.pending[date]?.rotationCompletion ?? state.rotationProgress?.completions?.[date];
    return log.canContinueQuickWorkout(picker.value, library.planned(date), workouts, completed, exerciseSwaps);
  }

  function showQuick() {
    const action = byId("offline-quick-action");
    const selected = Boolean(quickWorkout && picker.value === quickWorkout.slot);
    const workouts = savedWorkouts(activeDate);
    const canContinue = !quickWorkout && canContinueSavedWorkout(activeDate, workouts);
    const exerciseCount = quickWorkout?.exercises.length ?? Object.keys(workouts?.[picker.value] ?? {}).length;
    action.hidden = !state.quickWorkouts || (quickWorkout ? !selected : hasSavedWorkout(activeDate) && !canContinue);
    action.disabled = pendingLocked(activeDate) || exerciseCount >= maxQuickExercises;
    action.textContent = quickWorkout ? "Add exercise" : canContinue ? "Continue as quick workout" : "Start quick workout";
    const repeat = byId("offline-repeat-today");
    repeat.hidden = !state.quickWorkouts || activeDate >= log.today() || !savedWorkouts(activeDate)?.[picker.value];
    repeat.disabled = pendingLocked(activeDate);
    byId("offline-quick-help").hidden = Boolean(state.quickWorkouts);
    if (selected) {
      setText("daily-session-title", "Quick workout");
      setText("daily-session-note", pendingLocked(activeDate) ? pendingEditHint : action.disabled
        ? `This workout has ${maxQuickExercises} exercises.` : "Only exercises with logged sets are saved.");
    }
  }

  function additionOptions() {
    if (!activeDate || !state?.plan || !state.exercises || state.swapNeedsRefresh || state.rotationNeedsRefresh ||
        pendingLocked(activeDate)) return null;
    const pending = state.pending[activeDate];
    if (hasSwapEdits(pending) && pending.planRevision !== state.planRevision) return null;
    const options = editor.additionOptions?.();
    return options?.date === activeDate && options.slot === picker.value ? options : null;
  }

  function showAddition() {
    const options = additionOptions();
    addExercise.hidden = !options;
    addExercise.disabled = !options || options.atCapacity;
  }

  function showWorkoutActions(session = library.planned(activeDate)) {
    showQuick();
    showAddition();
    showRotation(activeDate, session);
  }

  function openAddition() {
    if (busy || addExercise.hidden || addExercise.disabled) return;
    const options = additionOptions();
    if (!options || options.atCapacity) return;
    const { date, slot, routineId, excluded } = options;
    exerciseDialog = window.FitnessQuickExercisePicker.open({
      opener: addExercise,
      title: "Add to this workout",
      description: "Only exercises with logged sets are saved.",
      filters: library.exercisePickerFilters(state.favoriteExerciseIds),
      search: (query) => library.quickExerciseSearch(query, excluded),
      choose: ({ id }) => {
        const current = additionOptions();
        if (busy || !current || current.atCapacity || current.date !== date || current.slot !== slot ||
            current.routineId !== routineId || current.excluded.has(id)) return;
        if (!editor.addExerciseToSession(id, slot)) {
          showAddition();
          return;
        }
        markEdited();
        status();
        showWorkoutActions();
        sets.querySelector(`[data-exercise="${CSS.escape(id)}"] [data-set-quantity]`)?.focus();
      }
    });
  }

  function removeAddedExercise(id, slot) {
    if (busy || additionOptions()?.slot !== slot) return;
    if (editor.read()[slot]?.[id]?.length &&
        !window.confirm(`Remove ${library.getExercise(id).name} and its sets from this workout?`)) return;
    if (!editor.removeAddedExercise(id, slot)) return;
    markEdited();
    showWorkoutActions();
    (addExercise.hidden || addExercise.disabled ? byId("daily-session-title") : addExercise).focus();
  }

  function openQuick() {
    const action = byId("offline-quick-action");
    if (!state || busy || action.hidden || action.disabled) return;
    if (edited && !quickWorkout) {
      status("Save the current set edits before starting a quick workout.", true);
      return;
    }
    const date = activeDate;
    const { day: slot } = library.planned(date);
    const saved = savedWorkouts(date);
    const continuing = !quickWorkout && canContinueSavedWorkout(date, saved);
    const initialExercises = quickWorkout?.exercises ?? (continuing ? editor.repeatExercises(saved[slot], null) : []);
    const chosen = new Set(initialExercises.map(({ exerciseId }) => exerciseId));
    const logged = new Set(Object.entries(editor.read()[slot] ?? {}).filter(([, values]) => values.length).map(([id]) => id));
    const atCapacity = new Set([...chosen, ...logged]).size >= maxQuickExercises;
    exerciseDialog = window.FitnessQuickExercisePicker.open({
      opener: action,
      filters: library.exercisePickerFilters(state.favoriteExerciseIds),
      search: (query) => library.quickExerciseSearch(query, chosen).filter(({ id }) => !atCapacity || logged.has(id)),
      choose: ({ id, name }) => {
        if (!state || busy || activeDate !== date || action.hidden || action.disabled || pendingLocked(date)) return;
        if (continuing && (edited || savedWorkouts(date) !== saved || !canContinueSavedWorkout(date, saved))) return;
        const exercises = quickWorkout?.exercises ?? initialExercises;
        if (exercises.length >= maxQuickExercises || chosen.has(id) || (atCapacity && !logged.has(id))) return;
        quickWorkout = { slot, exercises: [...exercises, { exerciseId: id, name }] };
        editor.updateQuick(quickWorkout);
        markEdited();
        status();
        showWorkoutActions();
        sets.querySelector(`[data-exercise="${CSS.escape(id)}"] [data-set-quantity]`)?.focus();
      }
    });
  }

  function canEditExerciseSwaps() {
    if (!activeDate || state?.exerciseSwapWrites !== 1 || state.swapNeedsRefresh || !validPlanRevision(state.planRevision) ||
        !validWriteEpoch(state.writeEpoch) || pendingLocked(activeDate) || state.unsentDates?.[activeDate] === false) return false;
    const pending = state.pending[activeDate];
    const epoch = pending ? pending.writeEpoch : state.dayWriteEpochs?.[activeDate] ?? state.writeEpoch;
    return epoch === state.writeEpoch && (!hasSwapEdits(pending) || pending.planRevision === state.planRevision);
  }

  function chooseExerciseSwap(source, { slot, selectedIds, recordedIds }, opener) {
    if (busy || !canEditExerciseSwaps()) return;
    const date = activeDate;
    const current = exerciseSwaps[slot] ?? {};
    const exclude = new Set([...selectedIds, ...Object.keys(current), ...Object.values(current), source.id]);
    const atCapacity = recordedIds.length >= maxQuickExercises;
    exerciseDialog = window.FitnessQuickExercisePicker.open({
      opener,
      title: `Replace ${source.name}`,
      description: "The replacement applies to this workout.",
      focusSearch: false,
      search: (query) => library.exerciseSwapSearch(source, query, exclude)
        .filter(({ id }) => !atCapacity || recordedIds.includes(id)),
      choose: ({ id }) => {
        if (date === activeDate && !busy && opener.isConnected && slot === picker.value && canEditExerciseSwaps()) {
          setExerciseSwap(slot, source.id, id);
        }
      }
    });
  }

  function undoExerciseSwap(source, { slot }) {
    if (!busy && canEditExerciseSwaps()) setExerciseSwap(slot, source, null);
  }

  function setExerciseSwap(slot, source, replacement) {
    exerciseSwaps = log.changeExerciseSwap(exerciseSwaps, slot, source, replacement);
    editor.updateExerciseSwaps(exerciseSwaps);
    markEdited();
    showWorkoutActions();
    status();
    const card = sets.querySelector(`[data-planned-exercise="${CSS.escape(source)}"]`);
    (card?.querySelector("[data-set-quantity]") ?? byId("daily-session-title")).focus();
  }

  function repeatToday() {
    const action = byId("offline-repeat-today");
    if (!state || busy || action.hidden || action.disabled) return;
    if (edited) {
      status("Save this workout on the device before repeating it.", true);
      return;
    }
    const today = log.today();
    if (today <= activeDate) return;
    if (today > dateInput.max) {
      status("Reopen offline workouts to update the reporting date.", true);
      return;
    }
    if (pendingLocked(today)) {
      status(pendingEditHint, true);
      return;
    }
    if (hasSavedWorkout(today)) {
      status("Today already has a workout on this device. Choose today’s date to continue it.", true);
      return;
    }
    const slot = picker.value;
    const savedQuick = quickWorkout?.slot === slot ? quickWorkout : null;
    const exercises = editor.repeatExercises(savedWorkouts(activeDate)[slot], savedQuick);
    showDay(today);
    const session = library.planned(today);
    quickWorkout = { slot: session.day, exercises };
    editor.updateQuick(quickWorkout);
    markEdited();
    showWorkoutActions(session);
    status("Enter the sets you complete, then choose Save on this device.");
    byId("daily-session-title").focus();
  }

  function removeQuickExercise(exerciseId) {
    if (!quickWorkout || busy || pendingLocked(activeDate)) return;
    const { slot, exercises } = quickWorkout;
    const exercise = exercises.find((item) => item.exerciseId === exerciseId);
    if (!exercise) return;
    if (editor.read()[slot]?.[exerciseId]?.length &&
        !window.confirm(`Remove ${exercise.name} and its sets from this workout?`)) return;
    const remaining = exercises.filter((item) => item !== exercise);
    quickWorkout = remaining.length || quick.project(state, activeDate) ? { slot, exercises: remaining } : null;
    editor.removeQuick(exerciseId, quickWorkout);
    markEdited();
    showWorkoutActions();
    (byId("offline-quick-action").disabled ? byId("daily-session-title") : byId("offline-quick-action")).focus();
  }

  function showDay(date) {
    draftGuard.reset();
    const history = Object.fromEntries(Object.entries(state.workouts).map(([key, workouts]) => [key, { workouts }]));
    for (const [key, { workouts }] of Object.entries(state.pending)) history[key] = { workouts };
    setHistory(history);
    const session = library.planned(date);
    activeDate = date;
    quickWorkout = quick.project(state, date);
    exerciseSwaps = savedExerciseSwaps(date);
    dateInput.value = date;
    editor.load(savedWorkouts(date), date, session.routine ? session.day : "", false,
      history, quickWorkout, exerciseSwaps);
    edited = false;
    form.classList.remove("is-edited");
    showWorkoutActions(session);
    screenAwake?.refresh();
    const locked = pendingLocked(date);
    sets.inert = byId("offline-save").disabled = locked;
    if (locked) setText("daily-session-note", pendingEditHint);
    byId("offline-swap-help").hidden = canEditExerciseSwaps() || locked || !session.routine;
    showQueue();
    showDraftReview();
  }

  function selectDay(date) {
    if (date === activeDate || busy) return;
    if (!date || date < dateInput.min || date > dateInput.max) {
      dateInput.value = activeDate;
      return;
    }
    if (edited) {
      dateInput.value = activeDate;
      return perform(async () => {
        if (!await flushDraft()) throw new Error("Save or discard this workout before changing the date.");
        clearDraftEditor();
        hideReviews();
        showDay(date);
        status("The previous workout draft was kept on this device.");
      });
    }
    status();
    showDay(date);
  }

  function configureWorkspace() {
    log.configure(state);
    library.loadOfflinePlan(state.plan, state.exercises);
    if (demoSelections) {
      demoSequence += 1;
      demoChecking = false;
      setDemoSelections();
    }
    window.FitnessExerciseRelations?.load();
    const firstPending = Object.keys(state.pending).sort()[0];
    dateInput.min = firstPending && firstPending < state.firstDate ? firstPending : state.firstDate;
    dateInput.max = log.today();
    const date = activeDate >= dateInput.min && activeDate <= dateInput.max ? activeDate : dateInput.max;
    showAccess();
    showDay(date);
    void checkDemoPack();
  }

  async function saveState(next, target = vault, checkpoint) {
    const session = vaultSession;
    if (!session || !target) throw new Error(removedCopyHint);
    const updated = { ...next, version };
    await target.write(updated, checkpoint ? { consumeDraft: checkpoint } : undefined);
    if (session.signal.aborted) throw new Error(removedCopyHint);
    if (target !== vault) {
      vault.close();
      vault = target;
    }
    state = updated;
  }

  class OfflineRequestError extends Error {
    constructor(message, status, responseCode) {
      super(message);
      this.status = status;
      this.responseCode = responseCode;
    }
  }

  async function getJSON(path, options) {
    const headers = path === snapshotPath || path === quickSnapshotPath || path.startsWith(`${dayReviewPath}?`)
      ? { ...options?.headers, "X-Fitness-Log-Set-Sides": "1",
        "X-Fitness-Log-Set-Notes": "1",
        "X-Fitness-Log-Planned-Set-Numbers": "1",
        ...(path === quickSnapshotPath && { "X-Fitness-Log-Swap-Writes": "1" }) } : options?.headers;
    const session = vaultSession?.signal;
    const request = session && new AbortController();
    const cancel = () => request.abort();
    const timeout = request && window.setTimeout(cancel, 12_000);
    session?.addEventListener("abort", cancel, { once: true });
    try {
      let response;
      try {
        response = await fetch(path, {
          credentials: "same-origin", cache: "no-store", redirect: "error", ...options, headers,
          signal: request?.signal ?? AbortSignal.timeout?.(12_000)
        });
      } catch {
        throw new OfflineRequestError("Connect to your Fitness Log server and try again.");
      }
      if (!response.ok) {
        const reply = await response.json().catch(() => ({}));
        throw new OfflineRequestError(response.status === 401 || response.status === 403
          ? "Sign in to the online log, then return to offline workouts."
          : reply?.error ?? `The server returned HTTP ${response.status}.`, response.status, reply?.code);
      }
      const body = await response.json().catch(() => {
        throw new OfflineRequestError("The server returned unreadable data. Try again.");
      });
      if (session?.aborted) throw new Error(removedCopyHint);
      return body;
    } finally {
      if (request) {
        session.removeEventListener("abort", cancel);
        window.clearTimeout(timeout);
      }
    }
  }

  async function prepareWorker() {
    const registration = await navigator.serviceWorker.register("./offline-worker.js", { scope: "./" });
    if (registration.active) {
      await registration.update();
      return;
    }
    const worker = registration.installing ?? registration.waiting;
    if (!worker) throw new Error("Offline files could not be prepared.");
    await new Promise((resolve, reject) => {
      const finish = (error) => {
        worker.removeEventListener("statechange", check);
        window.clearTimeout(timeout);
        if (error) reject(error);
        else resolve();
      };
      const check = () => {
        if (worker.state === "activated") finish();
        if (worker.state === "redundant") finish(new Error("Offline files could not be prepared. Reconnect and try again."));
      };
      const timeout = window.setTimeout(() => finish(new Error("Preparing offline files took too long. Try again on your server.")), 30_000);
      worker.addEventListener("statechange", check);
      check();
    });
  }

  async function fetchPreparation() {
    const [snapshot, plan, listing] = await Promise.all([
      getJSON(quickSnapshotPath), getJSON("./api/routines", { headers: { "X-Fitness-Log-Set-Targets": "1" } }),
      getJSON("./data/catalog.json")
    ]);
    if (!library.supportsCatalog(listing)) {
      throw new Error("This app could not read the exercise catalog. Close all Fitness Log tabs, reopen while connected, then refresh the saved plan.");
    }
    if (Object.hasOwn(snapshot, "writeEpoch") && !validWriteEpoch(snapshot.writeEpoch)) {
      throw new Error("This server returned an invalid offline sync configuration. Your saved workouts remain on this device.");
    }
    if (snapshot.exerciseSwapWrites === 1 && (!validWriteEpoch(snapshot.writeEpoch) ||
        !validPlanRevision(snapshot.planRevision) || snapshot.planRevision !== plan.revision)) {
      throw new Error("The saved routine plan changed during preparation. Refresh it again while connected.");
    }
    if (!isRecord(snapshot.quickWorkouts)) {
      throw new Error("Saved Quick Workouts could not be prepared.");
    }
    const { exerciseSwaps = {} } = snapshot;
    if (!isRecord(exerciseSwaps)) {
      throw new Error("Saved exercise substitutions could not be prepared.");
    }
    const exercises = library.offlineExerciseList(plan, snapshot.workouts, listing, true);
    return { ...snapshot, version, plan: library.makePlanExport(plan), exercises, exerciseSwaps };
  }

  async function perform(action, retryControl) {
    if (busy) return;
    const session = vaultSession;
    const startedAtRetry = retryControl && document.activeElement === retryControl;
    const previousReview = conflict;
    let movedFocus = false;
    let failed = false;
    const trackFocus = (event) => {
      if (event.target !== document.body && event.target !== retryControl) movedFocus = true;
    };
    if (startedAtRetry) document.addEventListener("focusin", trackFocus, true);
    busy = true;
    access.inert = workspace.inert = true;
    status();
    try {
      if (session && (!await checkStoredCopy() || session.signal.aborted)) return;
      await action();
    } catch (error) {
      if (session?.signal.aborted) return;
      if ((error.code === "conflict" || error.code === "replaced") && !await checkStoredCopy().catch(() => true)) return;
      if (error.code === "conflict") {
        lock();
        status("This offline copy changed in another tab. Unlock it again to review the latest saved data.", true);
      } else {
        failed = true;
        status(error.message, true);
      }
    } finally {
      if (startedAtRetry) document.removeEventListener("focusin", trackFocus, true);
      busy = false;
      access.inert = workspace.inert = false;
      if (conflict?.mode === "tab" && conflict !== previousReview) byId("offline-conflict-title").focus();
      if (failed && startedAtRetry && !movedFocus && !workspace.hidden && !document.hidden &&
          document.activeElement === document.body && !retryControl.disabled) {
        retryControl.focus({ preventScroll: true });
      }
    }
  }

  async function openCopy() {
    const key = passphrase.value;
    passphrase.value = "";
    if (!hasCopy && key.length < 12) throw new Error("Choose an offline passphrase of at least 12 characters.");
    const creating = !hasCopy;
    let opened;
    if (!creating) {
      try {
        opened = await vaults.unlock(key);
      } catch (error) {
        if (error.code !== "missing") throw error;
        showCopyChange("removed");
        return;
      }
    } else {
      status("Preparing offline files and workouts…");
      const [prepared] = await Promise.all([fetchPreparation(), prepareWorker()]);
      try {
        opened = await vaults.create(key, { ...prepared, pending: {} });
      } catch (error) {
        if (error.code !== "exists") throw error;
        showCopyChange("replaced");
        return;
      }
    }
    try {
      const content = await opened.read();
      const copyStatus = await opened.storageStatus();
      if (copyStatus !== "current") {
        showCopyChange(copyStatus);
        return;
      }
      if (!supportedVersions.has(content.version)) throw new Error("This offline copy uses a different format.");
      hasCopy = true;
      vault = opened;
      vaultSession = new AbortController();
      state = content;
      configureWorkspace();
      await refreshDrafts().catch(() => showDraftFeedback("This browser could not read the workout drafts.", true));
      if (creating) vaultChanges?.postMessage("changed");
      status("Offline workouts are ready.");
    } finally {
      if (vault !== opened) opened.close();
    }
  }

  function assertInstallation(snapshot) {
    if (snapshot.installation !== state.installation) {
      throw new Error("This server is a different Fitness Log installation. The local workouts are still on this device.");
    }
    if (snapshot.timezone !== state.timezone) {
      throw new Error("The reporting timezone changed. Keep this offline copy for review until the server timezone matches.");
    }
  }

  function displaySets(values) {
    if (!values.length) return "No sets";
    return values.map((set) => [
      set.plannedSetNumber && `Planned set ${set.plannedSetNumber}`,
      log.setSides[set.side],
      set.reps != null && `${set.reps} reps`,
      set.durationSeconds != null && log.formatWorkoutDuration(set.durationSeconds),
      set.distanceMeters != null && log.formatWorkoutDistance(set.distanceMeters),
      set.resistance === "bodyweight" && "Bodyweight",
      set.resistance?.startsWith("band-") && `Band ${set.resistance.at(-1)}`,
      set.load != null && `${set.load} ${set.unit}`,
      set.setType && log.setTypes[set.setType],
      set.rpe != null && `RPE ${set.rpe}`,
      set.rir != null && `RIR ${set.rir}`,
      set.setup,
      set.note && `Note: ${set.note}`
    ].filter(Boolean).join(" · ")).join(" / ");
  }

  function showConflict(date, current, conflicts, quickConflict, swapConflicts, mode, writeEpoch, resetReason) {
    conflict = { date, current, mode, writeEpoch, resetReason };
    const anotherTab = mode === "tab";
    const localLabel = anotherTab ? "This tab" : "On this device";
    const remoteLabel = anotherTab ? "Saved in another tab" : "On the server";
    setText("offline-conflict-title", anotherTab ? `Review changes from two tabs for ${date}`
      : resetReason === "offline_epoch_changed" ? `Review the restored workout for ${date}`
      : resetReason ? `Review the unconfirmed workout for ${date}` : `Review overlapping changes for ${date}`);
    setText("offline-keep-server", anotherTab ? "Keep other tab’s changes for conflicts"
      : resetReason ? "Keep server workout" : "Keep server changes for conflicts");
    setText("offline-keep-device", anotherTab ? "Keep this tab’s changes for conflicts"
      : resetReason ? "Keep device workout" : "Keep device changes for conflicts");
    byId("offline-keep-server").hidden = false;
    byId("offline-review-return").hidden = !anotherTab;
    byId("offline-conflict-sets").replaceChildren(...conflicts.map(({ slot, exercise, device, server }) => {
      const row = document.createElement("li");
      const name = document.createElement("strong");
      const local = document.createElement("p");
      const remote = document.createElement("p");
      name.textContent = `${library.getExercise(exercise).name} · ${slot}`;
      local.textContent = `${localLabel}: ${displaySets(device)}`;
      remote.textContent = `${remoteLabel}: ${displaySets(server)}`;
      row.append(name, local, remote);
      return row;
    }));
    const choices = byId("offline-conflict-quick");
    choices.hidden = !quickConflict;
    choices.replaceChildren(...(quickConflict ? Object.entries(quickConflict).map(([source, marker]) => {
      const row = document.createElement("li");
      const name = document.createElement("strong");
      const summary = document.createElement("p");
      name.textContent = anotherTab ? `Quick workout · ${source === "device" ? localLabel : remoteLabel}`
        : source === "device" ? "Quick workout on this device" : "Quick workout on the server";
      summary.textContent = marker?.exercises.map(({ name }) => name).join(" → ") || "No quick workout";
      row.append(name, summary);
      return row;
    }) : []));
    const replacements = byId("offline-conflict-swaps");
    replacements.hidden = !swapConflicts.length;
    replacements.replaceChildren(...swapConflicts.map(({ slot, source, device, server }) => {
      const row = document.createElement("li");
      const name = document.createElement("strong");
      const local = document.createElement("p");
      const remote = document.createElement("p");
      name.textContent = `Replacement for ${library.getExercise(source).name} · ${slot}`;
      local.textContent = `${localLabel}: ${device ? library.getExercise(device).name : "Planned exercise"}`;
      remote.textContent = `${remoteLabel}: ${server ? library.getExercise(server).name : "Planned exercise"}`;
      row.append(name, local, remote);
      return row;
    }));
    byId("offline-conflict-rotation-choice").hidden = true;
    recovery.hidden = false;
  }

  function updateCachedQuick(current, date, marker) {
    if (!current.quickWorkouts) return current;
    const quickWorkouts = { ...current.quickWorkouts };
    if (marker) quickWorkouts[date] = marker;
    else delete quickWorkouts[date];
    return { ...current, quickWorkouts };
  }

  function verifyMergedCapacity(workouts) {
    if (Object.values(workouts).some((session) => Object.keys(session).length > maxQuickExercises)) {
      throw new Error(`The combined workout has more than ${maxQuickExercises} exercises. Your changes are still on this device. Remove an exercise before syncing again.`);
    }
  }

  function withAttempt(current, date, body) {
    const { attempts, ...rest } = current;
    const updated = { ...attempts };
    if (body === undefined) delete updated[date];
    else updated[date] = body;
    return Object.keys(updated).length ? { ...rest, attempts: updated } : rest;
  }

  function withDayWriteEpoch(current, date, epoch) {
    // Reviewing one date does not refresh the cached baselines for other dates.
    const { dayWriteEpochs, ...rest } = current;
    const updated = { ...dayWriteEpochs };
    if (epoch === current.writeEpoch) delete updated[date];
    else updated[date] = epoch;
    return Object.keys(updated).length ? { ...rest, dayWriteEpochs: updated } : rest;
  }

  function cacheCurrentDay(cache, date, current) {
    const next = updateCachedQuick({ ...cache, quickWorkouts: cache.quickWorkouts ?? {},
      workouts: { ...cache.workouts, [date]: current.workouts } }, date, current.quickWorkout);
    const exerciseSwaps = { ...next.exerciseSwaps };
    if (Object.keys(current.exerciseSwaps).length) exerciseSwaps[date] = current.exerciseSwaps;
    else delete exerciseSwaps[date];
    next.exerciseSwaps = exerciseSwaps;
    const progress = cache.rotationProgress;
    const marker = current.rotationCompletion;
    if (progress && date >= cache.firstDate) {
      const completions = { ...progress.completions };
      if (marker?.rotationId === progress.rotationId) completions[date] = marker;
      else delete completions[date];
      next.rotationProgress = { ...progress, completions };
    }
    if (marker && marker.rotationId !== progress?.rotationId) next.rotationNeedsRefresh = true;
    return next;
  }

  function checkedCurrentDay(current, date, message, minimumRevision = 0) {
    if (current?.date !== date || !Number.isSafeInteger(current.revision) || current.revision < minimumRevision ||
        !isRecord(current.workouts) || !isRecord(current.exerciseSwaps) ||
        !Object.hasOwn(current, "quickWorkout") || !Object.hasOwn(current, "rotationCompletion")) {
      throw new Error(message);
    }
    try {
      log.clean({ workouts: current.workouts, ...(current.quickWorkout !== null && { quickWorkout: current.quickWorkout }),
        ...(current.rotationCompletion !== null && { rotationCompletion: current.rotationCompletion }),
        ...(Object.keys(current.exerciseSwaps).length && { exerciseSwaps: current.exerciseSwaps }) }, date);
    } catch {
      throw new Error(message);
    }
    return current;
  }

  function keyedCurrent(receipt, operationId, date) {
    const { operation, current } = receipt ?? {};
    if (operation?.id !== operationId || typeof operation.replayed !== "boolean" ||
        !Number.isSafeInteger(operation.appliedRevision) || operation.appliedRevision < 0) {
      throw new Error(invalidReceiptHint);
    }
    return checkedCurrentDay(current, date, invalidReceiptHint, operation.appliedRevision);
  }

  function wireBody(date, entry) {
    const identity = entry.writeEpoch ? {
      operationId: `${Date.now()}.${window.crypto.randomUUID()}`, writeEpoch: entry.writeEpoch
    } : {};
    return JSON.stringify({ installation: state.installation, timezone: state.timezone, date, ...entry, ...identity });
  }

  async function putDay(date) {
    const session = vaultSession;
    const entry = state.pending[date];
    if (hasSwapEdits(entry) && state.exerciseSwapWrites !== 1) {
      throw new Error("This server does not currently accept replacement edits. Your workout is still saved on this device.");
    }
    const { rotationCompletion, quickWorkout } = entry;
    const paired = Object.hasOwn(entry, "quickWorkout");
    const unsent = state.unsentDates?.[date] === true;
    const body = state.attempts?.[date] ?? wireBody(date, entry);
    const { operationId } = JSON.parse(body);
    if (hasSwapEdits(entry) && !operationId) throw new Error("The workout’s replacement edits need a recoverable sync request.");
    // Persist the wire request before sending, including a CAS check when reusing it from another session.
    await saveState(withUnsentDate(withAttempt(state, date, body), date, false));
    if (!await checkStoredCopy() || session.signal.aborted) throw new Error(removedCopyHint);
    let result;
    try {
      result = await getJSON(snapshotPath, {
        method: "PUT", headers: { "Content-Type": "application/json" }, body
      });
    } catch (error) {
      if (operationId && error.status === 400 && error.responseCode === clockRejectedCode &&
          vaultSession === session && !session.signal.aborted && state.attempts?.[date] === body) {
        // Retry only from the same vault revision. A different tab may already have resent this request.
        await saveState(withUnsentDate(withAttempt(state, date), date, true));
        throw new Error("Check this device’s clock, then choose Sync saved workouts. Your changes remain saved on this device.");
      }
      if (vault && !operationId && unsent && error.status === 409) await saveState(withUnsentDate(state, date, true));
      throw error;
    }
    if (!operationId && (result?.date !== date || !result.workouts || !Number.isSafeInteger(result.revision) ||
        (rotationCompletion && !sameRotationCompletion(result.rotationCompletion, rotationCompletion)) ||
        (paired && (!Object.hasOwn(result, "quickWorkout") || !quick.same(result.quickWorkout, quickWorkout))))) {
      throw new Error(invalidReceiptHint);
    }
    const pending = { ...state.pending };
    delete pending[date];
    const received = withUnsentDate(withAttempt({ ...state, pending }, date), date);
    if (operationId) {
      await saveState(cacheCurrentDay(received, date, keyedCurrent(result, operationId, date)));
      return;
    }
    const marker = quick.prune(paired ? result.quickWorkout : state.quickWorkouts?.[date], result.workouts);
    const updated = updateCachedQuick({ ...received, workouts: { ...state.workouts, [date]: result.workouts } }, date, marker);
    const progress = state.rotationProgress;
    if (rotationCompletion && progress?.rotationId === rotationCompletion.rotationId && date >= state.firstDate) {
      updated.rotationProgress = { ...progress, completions: { ...progress.completions, [date]: result.rotationCompletion } };
    }
    await saveState(updated);
  }

  function workoutDifferences(device, server) {
    const differences = [];
    for (const slot of new Set([...Object.keys(device), ...Object.keys(server)])) {
      const local = device[slot] ?? {};
      const remote = server[slot] ?? {};
      for (const exercise of new Set([...Object.keys(local), ...Object.keys(remote)])) {
        const mine = local[exercise] ?? [];
        const theirs = remote[exercise] ?? [];
        if (!sameSets(mine, theirs)) differences.push({ slot, exercise, device: mine, server: theirs });
      }
    }
    return differences;
  }

  function swapDifferences(device, server) {
    const differences = [];
    for (const slot of new Set([...Object.keys(device), ...Object.keys(server)])) {
      const local = device[slot] ?? {};
      const remote = server[slot] ?? {};
      for (const source of new Set([...Object.keys(local), ...Object.keys(remote)])) {
        const mine = local[source] ?? null;
        const theirs = remote[source] ?? null;
        if (mine !== theirs) differences.push({ slot, source, device: mine, server: theirs });
      }
    }
    return differences;
  }

  function snapshotDay(snapshot, date) {
    if (!isRecord(snapshot.workouts)) {
      throw new Error("This server could not load the current workout. Your saved workouts remain on this device.");
    }
    return { workouts: snapshot.workouts[date] ?? {}, quickWorkout: snapshot.quickWorkouts?.[date] ?? null,
      rotationCompletion: snapshot.rotationProgress?.completions?.[date] ?? null,
      exerciseSwaps: snapshot.exerciseSwaps?.[date] ?? {} };
  }

  function showResetReview(date, entry, current, writeEpoch, reason) {
    const differences = workoutDifferences(entry.workouts, current.workouts);
    const quickConflict = Object.hasOwn(entry, "quickWorkout") && !quick.same(entry.quickWorkout, current.quickWorkout)
      ? { device: entry.quickWorkout, server: current.quickWorkout } : null;
    const swapConflicts = hasSwapEdits(entry) ? swapDifferences(entry.exerciseSwaps, current.exerciseSwaps) : [];
    showConflict(date, current, differences, quickConflict, swapConflicts, "keyed", writeEpoch, reason);
    const explanation = reason === "offline_epoch_changed"
      ? "Fitness Log’s saved data was restored. Review the current server workout and this saved device workout before syncing."
      : "Fitness Log could not confirm what happened to this save. Review the current server workout and this saved device workout before syncing.";
    const rotation = entry.rotationCompletion ? " If needed, mark the rotation complete again using the current plan." : "";
    status(`${explanation}${rotation}`, true);
  }

  function showRotationReview(date) {
    staleRotationDate = date;
    setText("offline-rotation-conflict-title", `Review rotation completion for ${date}`);
    rotationRecovery.hidden = false;
    status("Review the rotation completion to continue syncing.", true);
  }

  function showSwapReview(date) {
    staleSwapDate = date;
    setText("offline-swap-conflict-title", `Review exercise replacements for ${date}`);
    swapRecovery.hidden = false;
    status("The plan changed before these replacements could sync. Your sets are still saved on this device.", true);
  }

  async function reviewRejectedDay(date, error) {
    const entry = state.pending[date];
    const { writeEpoch } = entry;
    const code = error.responseCode;
    if (error.status === 409 && code === rotationConflictCode && entry.rotationCompletion) {
      showRotationReview(date);
      return false;
    }
    if (error.status === 409 && code === swapPlanConflictCode && hasSwapEdits(entry)) {
      showSwapReview(date);
      return false;
    }
    const resetReason = writeEpoch && ((error.status === 409 && ["offline_epoch_changed", "offline_operation_reused"].includes(code)) ||
      (error.status === 410 && code === "offline_operation_expired")) ? code : undefined;
    const baselineConflict = error.status === 409 && (writeEpoch ? code === baselineConflictCode : code !== rotationConflictCode);
    if (!resetReason && !baselineConflict) throw error;

    let latest = await getJSON(quickSnapshotPath);
    assertInstallation(latest);
    const outsideSnapshot = date < latest.firstDate;
    if (outsideSnapshot) {
      try {
        latest = await getJSON(`${dayReviewPath}?date=${encodeURIComponent(date)}`);
      } catch (error) {
        if (error.status !== 404) throw error;
        throw new Error(`The server's workout for ${date} is outside the sync review window. Your sets remain saved on this device.`);
      }
      assertInstallation(latest);
    }
    const unavailable = "The server could not prepare this save for review. Your sets remain saved on this device.";
    if (writeEpoch && !validWriteEpoch(latest.writeEpoch)) throw new Error(unavailable);
    const current = outsideSnapshot ? checkedCurrentDay(latest.current, date, unavailable) : snapshotDay(latest, date);
    if (resetReason || (writeEpoch && latest.writeEpoch !== writeEpoch)) {
      showResetReview(date, entry, current, latest.writeEpoch, resetReason ?? "offline_epoch_changed");
      return false;
    }

    const mode = writeEpoch ? "keyed" : state.unsentDates?.[date] === true ? "unsent" : "legacy";
    const { workouts, conflicts } = mergeWorkouts(entry.baseline, entry.workouts, current.workouts,
      undefined, mode !== "legacy", mode === "keyed");
    const reconciled = quick.reconcile(entry, current.quickWorkout, workouts);
    const swapMerge = hasSwapEdits(entry) ? swaps.merge(entry.exerciseSwapsBaseline, entry.exerciseSwaps, current.exerciseSwaps) : null;
    if (conflicts.length || reconciled.conflict || swapMerge?.conflicts.length) {
      showConflict(date, current, conflicts, reconciled.conflict, swapMerge?.conflicts ?? [], mode, writeEpoch);
      status("Review the changes made in both places. Other pending days will sync after review.", true);
      return false;
    }
    // The rejected key cannot write again. Preserve its data if even a clean merge needs an edit.
    const ready = withAttempt(state, date);
    if (mode === "keyed" && Object.values(workouts).some((session) => Object.keys(session).length > maxQuickExercises)) {
      await saveState(withUnsentDate(ready, date, true));
    }
    verifyMergedCapacity(workouts);
    const { exerciseSwapsBaseline, exerciseSwaps: previousSwaps, planRevision, ...previous } = entry;
    const changedSwaps = swapMerge && !swaps.same(swapMerge.exerciseSwaps, current.exerciseSwaps);
    const rebased = { ...previous, baseline: current.workouts, workouts,
      ...(Object.hasOwn(entry, "quickWorkout") && { quickBaseline: current.quickWorkout, quickWorkout: reconciled.quickWorkout }),
      ...(changedSwaps && { exerciseSwapsBaseline: current.exerciseSwaps, exerciseSwaps: swapMerge.exerciseSwaps, planRevision }) };
    const cache = writeEpoch ? cacheCurrentDay(ready, date, current) : updateCachedQuick(ready, date, current.quickWorkout);
    await saveState(withUnsentDate({ ...cache, pending: { ...state.pending, [date]: rebased } }, date, mode !== "legacy"));
    return true;
  }

  async function syncDay(date) {
    for (let attempt = 0; attempt < 2; attempt += 1) {
      try {
        await putDay(date);
        return true;
      } catch (error) {
        if (!vault) throw error;
        if (!(await reviewRejectedDay(date, error))) return false;
      }
    }
    throw new Error("The workout changed again during sync. Your changes remain saved. Choose Sync saved workouts to try again.");
  }

  async function sync() {
    if (edited) throw new Error("Save the current workout on this device before syncing.");
    hideReviews();
    let synced = 0;
    for (const date of Object.keys(state.pending).sort()) {
      try {
        if (!(await syncDay(date))) return;
        synced += 1;
      } finally {
        if (state) showDay(activeDate);
      }
    }
    status(synced ? `Synced ${synced} ${synced === 1 ? "day" : "days"} to Fitness Log.` : "There are no saved changes to sync.");
  }

  async function resolveConflict(preference) {
    if (conflict?.mode === "tab") {
      await recoverTabWorkout(conflict.draft, conflict.tabVault, preference);
      return;
    }
    if (!conflict || edited) throw new Error("Save the current workout before resolving conflicting sets.");
    const { date, current, mode, writeEpoch, resetReason } = conflict;
    const entry = state.pending[date];
    const pending = { ...state.pending };
    delete pending[date];
    const reviewed = withUnsentDate(withAttempt({ ...state, pending, workouts: { ...state.workouts, [date]: current.workouts } }, date),
      date, mode !== "legacy");
    const cached = writeEpoch ? withDayWriteEpoch(cacheCurrentDay(reviewed, date, current), date, writeEpoch)
      : updateCachedQuick(reviewed, date, current.quickWorkout);
    let resolved = cached;
    if (!resetReason || preference === "device") {
      const workouts = resetReason ? entry.workouts : mergeWorkouts(entry.baseline, entry.workouts, current.workouts,
        preference, mode !== "legacy", mode === "keyed").workouts;
      verifyMergedCapacity(workouts);
      const quickWorkout = resetReason ? entry.quickWorkout : quick.reconcile(entry, current.quickWorkout, workouts, preference).quickWorkout;
      const swapEdit = hasSwapEdits(entry) ? {
        exerciseSwaps: resetReason ? entry.exerciseSwaps
          : swaps.merge(entry.exerciseSwapsBaseline, entry.exerciseSwaps, current.exerciseSwaps, preference).exerciseSwaps,
        planRevision: entry.planRevision
      } : null;
      resolved = queueWorkout(cached, date, workouts, resetReason ? undefined : entry.rotationCompletion,
        Object.hasOwn(entry, "quickWorkout") ? quickWorkout : undefined, writeEpoch ?? null, swapEdit);
    }
    if (resetReason && entry.rotationCompletion) resolved.rotationNeedsRefresh = true;
    await saveState(resolved.pending[date] ? resolved : withUnsentDate(resolved, date));
    hideReviews();
    showDay(activeDate);
    status(resolved.pending[date] ? "Review saved on this device. Choose Sync saved workouts to apply any pending changes."
      : "Review saved. This workout matches your choice.");
  }

  async function discardRotationCompletion() {
    if (edited) throw new Error("Save the current workout before discarding a rotation completion.");
    const entry = state.pending[staleRotationDate];
    if (!entry?.rotationCompletion) return;
    const prepared = withAttempt(state, staleRotationDate);
    const safe = entry.writeEpoch ? withUnsentDate(prepared, staleRotationDate, true) : prepared;
    const next = queueWorkout(safe, staleRotationDate, entry.workouts, null);
    await saveState({ ...next, rotationNeedsRefresh: true });
    hideReviews();
    showDay(activeDate);
    status("Rotation completion removed. Any set changes remain saved on this device.");
  }

  async function discardSwapEdits() {
    if (edited) throw new Error("Save the current workout before discarding replacement edits.");
    const date = staleSwapDate;
    const entry = state.pending[date];
    if (!hasSwapEdits(entry)) return;
    const safe = withUnsentDate(withAttempt(state, date), date, true);
    const next = queueWorkout(safe, date, entry.workouts, entry.rotationCompletion, entry.quickWorkout, entry.writeEpoch, null);
    await saveState({ ...next, swapNeedsRefresh: true });
    hideReviews();
    showDay(activeDate);
    status("Replacement edits discarded. Your saved sets can still sync. Refresh the saved plan before making new replacements.");
  }

  function tabWorkout(saved, date) {
    const queued = saved.pending[date];
    return {
      workouts: queued?.workouts ?? saved.workouts[date] ?? {},
      quickWorkout: quick.project(saved, date),
      exerciseSwaps: queued?.exerciseSwaps ?? saved.exerciseSwaps?.[date] ?? {},
      rotationCompletion: queued?.rotationCompletion ?? saved.rotationProgress?.completions?.[date],
    };
  }

  function tabWriteEpoch(saved, date) {
    return saved.pending[date]?.writeEpoch ?? saved.dayWriteEpochs?.[date] ?? saved.writeEpoch;
  }

  function finishTabWorkout(draft, refreshed = false) {
    if (draft.checkpoint) {
      delete listedDrafts[draft.checkpoint.id];
      vaultChanges?.postMessage("drafts");
    }
    clearDraftEditor();
    hideReviews();
    if (refreshed) configureWorkspace();
    else showDay(draft.date);
    if (activeDate === draft.date && draft.slot && picker.value !== draft.slot && !pendingLocked(activeDate)) {
      editor.select(draft.slot);
      showWorkoutActions();
    }
    status(draft.marker && state.pending[draft.date]?.rotationCompletion
      ? "Workout and rotation completion saved on this device." : "Workout saved on this device.");
  }

  async function keepConflictingCheckpoint(draft) {
    const stored = activeDraft;
    if (!stored || !draft.checkpoint || stored.id !== draft.checkpoint.id || stored.version !== draft.checkpoint.expectedVersion) {
      throw new Error(draftCopyHint);
    }
    stored.conflict = stored.dirty = true;
    if (!await flushDraft()) throw new Error(draftCopyHint);
    draft.checkpoint = { id: stored.id, expectedVersion: stored.version };
    draft.sharedCheckpoint = true;
  }

  async function recoverTabWorkout(draft, target, preference) {
    const session = vaultSession;
    for (let attempt = 0; attempt < 3; attempt += 1) {
      try {
        target ??= await vault.reopen();
        const latest = await target.read();
        if (session?.signal.aborted) throw new Error(removedCopyHint);
        if (!supportedVersions.has(latest.version)) {
          throw new Error("Another tab saved a newer offline copy. Your edits are still here. Keep this tab open while you review the newer copy.");
        }
        assertInstallation(latest);
        const queued = latest.pending[draft.date];
        if (draft.date < latest.firstDate && !queued && !Object.hasOwn(latest.workouts, draft.date)) {
          throw new Error("This date is outside the newer offline copy’s workout history. Keep this tab open to retain your edits while you open that date in the online log.");
        }
        const changedEpoch = draft.recovered ? differentWriteEpoch : (before, current) =>
          validWriteEpoch(before) && before !== current;
        if (changedEpoch(draft.vaultEpoch, latest.writeEpoch) ||
            changedEpoch(draft.dayEpoch, tabWriteEpoch(latest, draft.date))) {
          throw new Error("This offline copy changed after a server restore. Your edits are still here. Keep this tab open while you review the restored workout.");
        }
        if (draft.recovered && draft.editorPlanRevision !== latest.planRevision) {
          throw new Error("The saved plan changed in another tab. The draft stays on this device. Lock and reopen to review the original entries.");
        }
        if (pendingLocked(draft.date, latest)) {
          throw new Error("Another tab is waiting for this workout’s sync result. Your edits are still here. Finish that sync from another tab, then save again.");
        }
        const current = tabWorkout(latest, draft.date);
        const localSwapsChanged = draft.swapEdit && !swaps.same(draft.before.exerciseSwaps, draft.swapEdit.exerciseSwaps);
        if (localSwapsChanged && hasSwapEdits(queued) && queued.planRevision !== draft.swapEdit.planRevision) {
          throw new Error("The tabs edited replacements using different versions of the plan. Your edits are still here. Sync the other tab’s replacements or undo this tab’s replacement before saving.");
        }
        // A resumed or forked checkpoint may already have contributed the same unpositioned sets.
        const distinctIntents = !draft.recovered && !draft.sharedCheckpoint;
        const merged = mergeWorkouts(draft.before.workouts, draft.workouts, current.workouts, preference, true, distinctIntents);
        const quickResult = quick.reconcile({
          quickBaseline: draft.before.quickWorkout, quickWorkout: draft.quickTarget ?? null, workouts: draft.workouts,
        }, current.quickWorkout, merged.workouts, preference);
        const swapResult = swaps.merge(draft.before.exerciseSwaps, draft.swapEdit?.exerciseSwaps ?? draft.before.exerciseSwaps,
          current.exerciseSwaps, preference);
        const rotationConflict = Boolean(draft.marker && current.rotationCompletion &&
          !sameRotationCompletion(draft.marker, current.rotationCompletion));
        const confirmed = latest.rotationProgress?.completions?.[draft.date];
        const confirmedConflict = Boolean(draft.marker && confirmed && !sameRotationCompletion(draft.marker, confirmed));
        const otherConflicts = merged.conflicts.length || quickResult.conflict || swapResult.conflicts.length;
        if (!preference && (otherConflicts || rotationConflict || confirmedConflict)) {
          showConflict(draft.date, current, merged.conflicts, quickResult.conflict, swapResult.conflicts, "tab");
          Object.assign(conflict, { draft, tabVault: target });
          target = undefined;
          byId("offline-conflict-rotation-choice").hidden = !rotationConflict && !confirmedConflict;
          setText("offline-conflict-rotation-choice", confirmedConflict
            ? "This date already has a recorded rotation completion. You can save the sets and keep that completion."
            : "Both tabs marked a different rotation completion.");
          if (confirmedConflict && !otherConflicts) {
            byId("offline-keep-server").hidden = true;
            setText("offline-keep-device", "Save sets and keep the recorded completion");
          }
          form.inert = true;
          status("Another tab saved changes to this workout. Review the differences to save your edits.");
          return;
        }
        verifyMergedCapacity(merged.workouts);
        const completion = confirmedConflict ? null : rotationConflict && preference === "server"
          ? current.rotationCompletion : draft.marker ?? queued?.rotationCompletion;
        const rotation = sameRotationCompletion(completion, confirmed) ? null : completion;
        const quickTarget = draft.quickTarget !== undefined || current.quickWorkout ? quickResult.quickWorkout : undefined;
        const swapBaseline = queued?.exerciseSwapsBaseline ?? latest.exerciseSwaps?.[draft.date] ?? {};
        const quickSlots = [quickTarget?.slot, latest.quickWorkouts?.[draft.date]?.slot];
        const swapInQuickSlot = quickSlots.some((slot) => slot && Object.entries(swapResult.exerciseSwaps[slot] ?? {})
          .some(([id, replacement]) => swapBaseline[slot]?.[id] !== replacement));
        if ((quickTarget && rotation) || swapInQuickSlot) {
          throw new Error("The tabs saved incompatible Quick Workout and planned workout changes. Your edits are still here. Review the saved workout in the other tab before you change or remove its Quick Workout, rotation completion, or replacements.");
        }
        const planRevision = localSwapsChanged ? draft.swapEdit.planRevision : queued?.planRevision;
        const swapEdit = planRevision === undefined ? null : { exerciseSwaps: swapResult.exerciseSwaps, planRevision };
        const next = queueWorkout(latest, draft.date, merged.workouts, rotation, quickTarget, undefined, swapEdit);
        await saveState(next, target, draft.checkpoint);
        finishTabWorkout(draft, true);
        return;
      } catch (error) {
        hideReviews();
        if (error.code === "draft-conflict") await keepConflictingCheckpoint(draft);
        else if (error.code !== "conflict") throw error;
        // A new winning revision needs another review before applying the previous choice.
        preference = undefined;
      } finally {
        if (target && target !== vault) target.close();
        target = undefined;
      }
    }
    throw new Error("The offline copy changed again. Your edits are still here. Try saving again.");
  }

  async function saveWorkout(completeRotation = false) {
    if (pendingLocked(activeDate)) throw new Error(pendingEditHint);
    await flushDraft();
    const stored = activeDraft;
    if (stored?.conflict) throw new Error(draftCopyHint);
    const workouts = log.clean({ workouts: editor.read({ omitEmpty: true }) })?.workouts ?? {};
    const quickTarget = quickWorkout || quick.project(state, activeDate) ? quick.prune(quickWorkout, workouts) : undefined;
    let marker;
    if (completeRotation) {
      const { day, rotation } = library.planned(activeDate);
      if (!canMarkRotation(activeDate, rotation) || picker.value !== day) {
        throw new Error("Open today’s planned rotation workout before marking it complete.");
      }
      marker = rotationMarker(rotation);
    }
    const revision = stored?.context.planRevision ?? state.pending[activeDate]?.planRevision ?? state.planRevision;
    const swapEdit = canEditExerciseSwaps() || hasSwapEdits(state.pending[activeDate]) ||
        (stored?.resumed && !swaps.same(stored.context.before.exerciseSwaps, exerciseSwaps))
      ? { exerciseSwaps, planRevision: revision } : null;
    const context = stored?.context;
    const checkpoint = stored?.version ? { id: stored.id, expectedVersion: stored.version } : undefined;
    const draft = { date: activeDate, slot: picker.value, before: context?.before ?? tabWorkout(state, activeDate),
      vaultEpoch: context ? context.vaultEpoch : state.writeEpoch,
      dayEpoch: context ? context.dayEpoch : tabWriteEpoch(state, activeDate),
      workouts, marker, quickTarget, swapEdit, checkpoint, recovered: stored?.resumed,
      sharedCheckpoint: stored?.sharedCheckpoint, editorPlanRevision: context?.editorPlanRevision };
    if (stored?.resumed) {
      await recoverTabWorkout(draft);
      return;
    }
    try {
      await saveState(queueWorkout(state, activeDate, workouts, marker, quickTarget, undefined, swapEdit), vault, checkpoint);
    } catch (error) {
      if (error.code === "draft-conflict") await keepConflictingCheckpoint(draft);
      else if (error.code !== "conflict") throw error;
      edited = true;
      form.classList.add("is-edited");
      await recoverTabWorkout(draft);
      return;
    }
    finishTabWorkout(draft);
  }

  byId("offline-open").addEventListener("click", () => perform(openCopy));
  passphrase.addEventListener("keydown", (event) => {
    if (event.key === "Enter") perform(openCopy);
  });
  byId("offline-remove").addEventListener("click", () => {
    if (!window.confirm("Remove this device’s offline copy and any unsynced workouts?")) return;
    perform(async () => {
      await vaults.remove();
      window.WorkoutLogger.clearIntervalRecovery?.();
      void demoPackRequest("remove").catch(() => {});
      hasCopy = false;
      lock();
      vaultChanges?.postMessage("changed");
      status("Offline copy removed.");
    });
  });
  byId("offline-lock").addEventListener("click", () => perform(async () => {
    if (!edited || await flushDraft() || window.confirm("This draft could not be saved. Lock and discard these local edits?")) {
      lock();
      status("Offline workouts locked.");
    }
  }));
  discardEdits.addEventListener("click", () => perform(async () => {
    if (activeDraft) await discardDraft(activeDraft.id, activeDraft, true);
  }));
  form.addEventListener("input", (event) => {
    if (!event.target.closest(".set-row")) return;
    markEdited();
  });
  dateInput.addEventListener("change", () => selectDay(dateInput.value));
  picker.addEventListener("change", () => {
    if (activeDraft) markEdited();
    showWorkoutActions();
  });
  addExercise.addEventListener("click", openAddition);
  byId("offline-quick-action").addEventListener("click", openQuick);
  byId("offline-repeat-today").addEventListener("click", repeatToday);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (editor.validateSetNotes()) perform(saveWorkout);
  });
  rotationButton.addEventListener("click", () => {
    if (editor.validateSetNotes() && form.reportValidity()) perform(() => saveWorkout(true));
  });
  rotationSelect.addEventListener("click", () => {
    const session = library.planned(activeDate);
    editor.select(session.day);
    showAddition();
    showRotation(activeDate, session);
  });
  syncButton.addEventListener("click", () => perform(sync, syncButton));
  demoDisclosure.addEventListener("toggle", checkDemoPack);
  demoScopePicker.addEventListener("change", () => {
    if (!vault || demoAction || !demoSelections?.has(demoScopePicker.value)) return;
    demoScope = demoScopePicker.value;
    return checkDemoPack();
  });
  demoSave.addEventListener("click", () => changeDemoPack("download"));
  demoRemove.addEventListener("click", () => changeDemoPack("remove"));
  byId("offline-keep-server").addEventListener("click", () => perform(() => resolveConflict("server")));
  byId("offline-keep-device").addEventListener("click", () => perform(() => resolveConflict("device")));
  byId("offline-review-return").addEventListener("click", () => {
    if (conflict?.mode !== "tab" || busy) return;
    hideReviews();
    status("Your edits are still in this workout.");
    byId("offline-save").focus();
  });
  byId("offline-discard-rotation").addEventListener("click", () => perform(discardRotationCompletion));
  byId("offline-discard-swaps").addEventListener("click", () => perform(discardSwapEdits));
  byId("offline-refresh").addEventListener("click", () => perform(async () => {
    if (edited) throw new Error("Save the current workout on this device before refreshing the plan.");
    const [prepared] = await Promise.all([fetchPreparation(), prepareWorker()]);
    assertInstallation(prepared);
    const unsentDates = Object.fromEntries(Object.entries(state.unsentDates ?? {})
      .filter(([date]) => Object.hasOwn(state.pending, date)));
    const attempts = state.attempts;
    await saveState({ ...prepared, pending: state.pending, ...(attempts && { attempts }),
      ...(Object.keys(unsentDates).length && { unsentDates }) });
    hideReviews();
    configureWorkspace();
    status("Saved plan and workout history refreshed.");
  }));

  if (!vaults.available() || !navigator.serviceWorker) {
    status("Offline workouts need an HTTPS or localhost connection and a browser with private local storage.", true);
    return;
  }
  if (typeof window.BroadcastChannel === "function") {
    try {
      vaultChanges = new window.BroadcastChannel("fitness-log-offline-copy");
      vaultChanges.addEventListener("message", (event) => {
        if (event.data === "changed") void checkCopyInBackground();
        else if (event.data === "drafts" && !edited) void refreshDrafts().catch(() => {});
      });
    } catch { /* Focus and visibility recheck storage without a notification channel. */ }
  }
  navigator.serviceWorker.addEventListener?.("controllerchange", checkDemoPack);
  document.addEventListener?.("visibilitychange", () => {
    if (document.hidden) void flushDraft();
    else {
      void checkCopyInBackground();
      void checkDemoPack();
      if (!edited) void refreshDrafts().catch(() => {});
    }
  });
  window.addEventListener?.("pagehide", () => void flushDraft());
  window.addEventListener?.("focus", checkCopyInBackground);
  window.addEventListener?.("pageshow", checkCopyInBackground);
  if (screenAwake) window.setInterval(screenAwake.refresh, 90_000);
  perform(async () => {
    hasCopy = await vaults.exists();
    showAccess();
  });
})();
