"use strict";

(function (window) {
  const key = "fitness-log.workout-draft.v1";
  const setWriteKey = "fitness-log.workout-set-write.v1";
  const maximumSize = 128_000;
  const maximumExercises = 16;
  // The pending editor can contain measured planned and additional cards before the journal limit is checked.
  const maximumDraftExercises = maximumExercises * 2;
  const lifetime = 7 * 24 * 60 * 60 * 1000;
  const days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
  const setTypes = ["warm-up", "drop", "failure"];
  const setQuantities = ["reps", "durationSeconds", "distanceMeters"];
  const measurements = [...setQuantities, "load", "rpe"];
  const workoutFields = ["strength", "chairReps", "workouts", "quickWorkout", "exerciseSwaps", "rotationCompletion"];
  const exerciseIdPattern = /^[a-z][a-z0-9-]{0,47}$/;
  const digestPattern = /^[a-f0-9]{64}$/;

  function isObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
  }

  function validSetIndex(index) {
    return Number.isInteger(index) && index >= 0 && index < 8;
  }

  function sanitizeWorkouts(input, { preserveIndex = false, includeAdditionalUnits = true, limit = maximumExercises } = {}) {
    const workouts = {};
    for (const day of days) {
      const session = input?.[day];
      if (!session || typeof session !== "object") continue;
      const exercises = {};
      for (const id of Object.keys(session).sort()) {
        if (!exerciseIdPattern.test(id) || !Array.isArray(session[id])) continue;
        const sets = [];
        for (const source of session[id].slice(0, 8)) {
          if (!source || typeof source !== "object") continue;
          const set = {};
          for (const field of measurements) {
            const value = source[field];
            if (Number.isFinite(value) && Math.abs(value) <= 10_000_000) set[field] = value;
          }
          if (Number.isInteger(set.reps) && set.reps >= 1 && set.reps <= 99 &&
              Number.isInteger(source.rir) && source.rir >= 0 && source.rir <= 10) set.rir = source.rir;
          if (setTypes.includes(source.setType)) set.setType = source.setType;
          if (Object.hasOwn(window.FitnessLog.setSides, source.side)) set.side = source.side;
          if (Number.isInteger(source.plannedSetNumber) && validSetIndex(source.plannedSetNumber - 1) &&
              setQuantities.some((field) => Object.hasOwn(set, field))) set.plannedSetNumber = source.plannedSetNumber;
          const validResistance = typeof source.resistance === "string" && /^(bodyweight|external-load|band-[1-5])$/.test(source.resistance);
          const resistanceEdited = validResistance && source.resistanceEdited === true;
          const positioned = validSetIndex(source.planIndex);
          const implicitResistance = positioned && source.usesPlannedLoad === true && !resistanceEdited &&
            !setQuantities.some((field) => Object.hasOwn(set, field));
          if (implicitResistance) delete set.load;
          if (!Object.keys(set).length && !resistanceEdited) continue;
          if (!implicitResistance) {
            set.resistance = validResistance ? source.resistance : "bodyweight";
            if (["kg", "lb"].includes(source.unit) &&
                (set.resistance === "external-load" || (includeAdditionalUnits && Object.hasOwn(set, "load")))) {
              set.unit = source.unit;
            }
          }
          if (preserveIndex) {
            if (validSetIndex(source.savedIndex)) set.savedIndex = source.savedIndex;
            if (positioned) set.planIndex = source.planIndex;
            if (resistanceEdited) set.resistanceEdited = true;
            if (implicitResistance) set.usesPlannedLoad = true;
          }
          sets.push(set);
        }
        if (!sets.length) continue;
        exercises[id] = sets;
        if (Object.keys(exercises).length === limit) break;
      }
      if (Object.keys(exercises).length) workouts[day] = exercises;
    }
    return workouts;
  }

  function validDate(day) {
    if (typeof day !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(day) || day < "1901-01-01") return false;
    const date = new Date(`${day}T00:00:00Z`);
    return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === day;
  }

  function validDraft(draft) {
    return draft && validDate(draft.date) && Number.isSafeInteger(draft.revision) && draft.revision >= 0
      && typeof draft.zone === "string" && draft.zone.length <= 128 && Number.isFinite(draft.updatedAt)
      && draft.updatedAt > Date.now() - lifetime && draft.updatedAt <= Date.now() + 60_000
      && (draft.selected === "" || days.includes(draft.selected)) && draft.baseline && draft.workouts;
  }

  function weekdaySlot(date) {
    return days[(new Date(`${date}T00:00:00Z`).getUTCDay() + 6) % days.length];
  }

  function sanitizeQuickWorkout(input, date) {
    const weekday = weekdaySlot(date);
    if (!isObject(input) || input.slot !== weekday ||
        !Array.isArray(input.exercises) || input.exercises.length > maximumExercises) return null;

    const ids = new Set();
    const exercises = [];
    for (const item of input.exercises) {
      if (!isObject(item)) return null;
      const { exerciseId, name } = item;
      if (typeof exerciseId !== "string" || !exerciseIdPattern.test(exerciseId) || ids.has(exerciseId) ||
          typeof name !== "string") return null;
      const label = name.trim();
      if (!label || [...label].length > 80) return null;
      ids.add(exerciseId);
      exercises.push({ exerciseId, name: label });
    }
    return { slot: weekday, exercises };
  }

  function sanitizeAddedExercises(input) {
    const added = {};
    if (!isObject(input)) return added;
    for (const slot of days) {
      const ids = input[slot];
      if (Array.isArray(ids) && ids.length > 0 && ids.length <= maximumExercises &&
          ids.every((id) => typeof id === "string" && exerciseIdPattern.test(id)) && new Set(ids).size === ids.length) {
        added[slot] = [...ids];
      }
    }
    return added;
  }

  function sanitizeRotationCompletion(input, date, selected) {
    if (input === undefined || selected !== weekdaySlot(date)) return undefined;
    try {
      return window.FitnessLog.clean({ rotationCompletion: input }, date)?.rotationCompletion;
    } catch {
      return undefined;
    }
  }

  function sanitizeDraft(draft) {
    if (!validDraft(draft)) return null;
    const { date, revision, zone, updatedAt, selected, exerciseSwaps, scope, fingerprint } = draft;
    if ((scope !== undefined && !validDigest(scope)) ||
        (fingerprint !== undefined && (!validDigest(scope) || !validDigest(fingerprint)))) return null;
    const normalized = {
      date, revision, zone, updatedAt, selected,
      baseline: sanitizeWorkouts(draft.baseline),
      workouts: sanitizeWorkouts(draft.workouts, { preserveIndex: true, limit: maximumDraftExercises })
    };
    if (scope !== undefined) normalized.scope = scope;
    if (fingerprint !== undefined) normalized.fingerprint = fingerprint;
    if (draft.quickWorkout !== undefined) {
      const quickWorkout = sanitizeQuickWorkout(draft.quickWorkout, date);
      if (!quickWorkout) return null;
      normalized.quickWorkout = quickWorkout;
    }
    const rotationCompletion = normalized.quickWorkout ? undefined
      : sanitizeRotationCompletion(draft.rotationCompletion, date, selected);
    if (rotationCompletion) {
      normalized.rotationCompletion = rotationCompletion;
      if (fingerprint && validDigest(draft.rotationFingerprint)) normalized.rotationFingerprint = draft.rotationFingerprint;
    }
    const addedExercises = sanitizeAddedExercises(draft.addedExercises);
    if (Object.keys(addedExercises).length) normalized.addedExercises = addedExercises;
    if (exerciseSwaps !== undefined) {
      normalized.exerciseSwaps = isObject(exerciseSwaps) && !Object.keys(exerciseSwaps).length
        ? {} : window.FitnessLog.normalizeExerciseSwaps(exerciseSwaps);
    }
    return normalized;
  }

  function restorePlanPositions(sets) {
    if (!sets.some(({ planIndex }) => planIndex !== undefined)) return sets;
    const ordered = sets.every(({ planIndex }, index) => validSetIndex(planIndex) &&
      (index === 0 || planIndex > sets[index - 1].planIndex));
    if (!ordered) return sets.map(({ planIndex, ...values }) => values);
    const positions = new Map(sets.map((set) => [set.planIndex, set]));
    return Array.from({ length: sets.at(-1).planIndex + 1 }, (_, index) =>
      positions.get(index) ?? { usesPlannedLoad: true });
  }

  function materialize(draft, saved) {
    const restored = {};
    const used = new Set();
    for (const [day, exercises] of Object.entries(draft.workouts)) {
      restored[day] = {};
      for (const [id, sets] of Object.entries(exercises)) {
        const materialized = sets.map(({ savedIndex, ...values }) => {
          const indexKey = `${day}/${id}/${savedIndex}`;
          const original = saved?.[day]?.[id]?.[savedIndex];
          if (!original || used.has(indexKey)) return values;
          used.add(indexKey);
          // Older tab drafts omitted the unit, or both fields, for a saved band or bodyweight load.
          if (values.resistance !== "external-load" && values.resistance === original.resistance &&
              !Object.hasOwn(values, "unit") && (!Object.hasOwn(values, "load") || values.load === original.load) &&
              Number.isFinite(original.load) && ["kg", "lb"].includes(original.unit)) {
            values.load = original.load;
            values.unit = original.unit;
          }
          return {
            ...values, savedIndex,
            ...(original.setup ? { setup: original.setup } : {}),
            ...(original.note ? { note: original.note } : {})
          };
        });
        restored[day][id] = restorePlanPositions(materialized);
      }
    }
    return restored;
  }

  function validDigest(value) {
    return typeof value === "string" && digestPattern.test(value);
  }

  function matchesContext(draft, date, zone, scope) {
    return draft.date === date && draft.zone === zone && (draft.scope === undefined || draft.scope === scope);
  }

  function matchesBaseline(draft, date, revision, zone, saved, scope) {
    if (!matchesContext(draft, date, zone, scope) || draft.fingerprint || draft.revision !== revision) return false;
    const baseline = JSON.stringify(draft.baseline);
    return baseline === JSON.stringify(sanitizeWorkouts(saved)) ||
      baseline === JSON.stringify(sanitizeWorkouts(saved, { includeAdditionalUnits: false }));
  }

  async function fingerprintFor(scope, date, zone, entry, includeRotation = true) {
    if (!validDigest(scope) || !window.crypto?.subtle) return null;
    try {
      const fields = Object.fromEntries(workoutFields.filter((field) =>
        (includeRotation || (field !== "rotationCompletion" && field !== "strength")) &&
        Object.hasOwn(entry ?? {}, field))
        .map((field) => [field, entry[field]]));
      const workout = window.FitnessLog.clean(fields, date);
      const domain = includeRotation ? "workout-draft-v1" : "workout-draft-without-rotation-v1";
      const identity = JSON.stringify([domain, scope, date, zone, workout]);
      const bytes = await window.crypto.subtle.digest("SHA-256", new TextEncoder().encode(identity));
      return Array.from(new Uint8Array(bytes), (byte) => byte.toString(16).padStart(2, "0")).join("");
    } catch { return null; }
  }

  async function verifyBaseline(draft, { date, revision, zone, entry, scope }) {
    if (!draft.fingerprint) return matchesBaseline(draft, date, revision, zone, entry?.workouts, scope);
    if (!matchesContext(draft, date, zone, scope) || !Number.isSafeInteger(revision) || revision < draft.revision) return false;
    if (draft.fingerprint === await fingerprintFor(scope, date, zone, entry)) return true;
    // Completing a rotation also marks the day as strength work without changing any saved sets.
    return Boolean(draft.rotationCompletion && draft.rotationFingerprint && entry?.rotationCompletion &&
      draft.rotationFingerprint === await fingerprintFor(scope, date, zone, entry, false));
  }

  function read(scope) {
    try {
      const serialized = window.sessionStorage.getItem(key);
      if (!serialized || serialized.length > maximumSize) return null;
      const draft = sanitizeDraft(JSON.parse(serialized));
      return draft && (draft.scope === undefined || draft.scope === scope) ? draft : null;
    } catch { return null; }
  }

  async function enrich(draft, serialized, entry) {
    const [fingerprint, rotationFingerprint] = await Promise.all([
      fingerprintFor(draft.scope, draft.date, draft.zone, entry),
      draft.rotationCompletion ? fingerprintFor(draft.scope, draft.date, draft.zone, entry, false) : undefined
    ]);
    if (!fingerprint) return;
    try {
      if (window.sessionStorage.getItem(key) !== serialized) return;
      const enriched = JSON.stringify({ ...draft, fingerprint, rotationFingerprint });
      if (enriched.length <= maximumSize) window.sessionStorage.setItem(key, enriched);
    } catch { /* The strict draft is already stored. */ }
  }

  function save({ date, revision, zone, selected, baseline, workouts, quickWorkout, exerciseSwaps, addedExercises,
    rotationCompletion, scope, entry }) {
    try {
      const draft = sanitizeDraft({
        date, revision, zone, updatedAt: Date.now(), selected,
        baseline: baseline ?? {}, workouts: workouts ?? {}, quickWorkout, exerciseSwaps, addedExercises, rotationCompletion,
        scope: validDigest(scope) ? scope : undefined
      });
      if (!draft) return false;
      const serialized = JSON.stringify(draft);
      if (serialized.length > maximumSize) return false;
      window.sessionStorage.setItem(key, serialized);
      // The strict copy remains available if the tab closes before the fingerprint is ready.
      if (draft.scope && entry !== undefined) void enrich(draft, serialized, entry);
      return true;
    } catch { return false; }
  }

  function clear() {
    try { window.sessionStorage.removeItem(key); } catch { /* Browser storage is unavailable. */ }
  }

  function changed(baseline, workouts) {
    return JSON.stringify(sanitizeWorkouts(baseline)) !== JSON.stringify(sanitizeWorkouts(workouts, { limit: maximumDraftExercises }));
  }

  function setMeasurement(set) {
    if (!set) return null;
    const { setup, note, plannedSetNumber, ...measurements } = set;
    return window.FitnessLog.normalizeSet(measurements);
  }

  function validSetWrite(body, scope) {
    if (!validDigest(scope) || body?.draftScope !== scope || !validDate(body.date) ||
        !days.includes(body.slot) || !exerciseIdPattern.test(body.exerciseId ?? "") || !isObject(body.target) ||
        Object.keys(body.target).length !== 1 || Object.keys(body).some((key) =>
          !["operationId", "date", "slot", "exerciseId", "target", "baseline", "set", "draftScope",
            "compactBaseline", "compactRevision"].includes(key))) return false;
    const match = /^(\d{13,15})\.[a-f\d]{8}-[a-f\d]{4}-4[a-f\d]{3}-[89ab][a-f\d]{3}-[a-f\d]{12}$/.exec(body.operationId);
    if (!match || Number(match[1]) <= Date.now() - 7 * 24 * 60 * 60 * 1000) return false;
    const { plannedSetNumber, setNumber } = body.target;
    const measured = (set, positioned = false) => {
      if (!isObject(set)) return false;
      const { plannedSetNumber: position, ...values } = set;
      if (position !== undefined && (!positioned || !validSetIndex(position - 1))) return false;
      try {
        const canonical = setMeasurement(values);
        return Object.keys(canonical).length === Object.keys(values).length &&
          Object.keys(canonical).every((key) => canonical[key] === values[key]);
      } catch {
        return false;
      }
    };
    if (!measured(body.set) || (body.baseline !== null && !measured(body.baseline))) return false;
    if (validSetIndex(plannedSetNumber - 1)) return body.compactBaseline === undefined && body.compactRevision === undefined;
    return validSetIndex(setNumber - 1) && Number.isSafeInteger(body.compactRevision) && body.compactRevision >= 0 &&
      Array.isArray(body.compactBaseline) && body.compactBaseline.length >= setNumber && body.compactBaseline.length <= 8 &&
      body.compactBaseline.every((set) => measured(set, true));
  }

  function createSetWriteStorage() {
    let pending = null;
    return {
      read(scope) {
        if (pending && validSetWrite(pending, scope)) return pending;
        try {
          const serialized = window.sessionStorage.getItem(setWriteKey);
          if (serialized && serialized.length <= 12_000) {
            const body = JSON.parse(serialized);
            if (validSetWrite(body, scope)) return body;
          }
          window.sessionStorage.removeItem(setWriteKey);
        } catch { /* The active tab can still retry without browser storage. */ }
        return null;
      },
      set(body, scope) {
        pending = body;
        try {
          if (validSetWrite(body, scope)) window.sessionStorage.setItem(setWriteKey, JSON.stringify(body));
          else window.sessionStorage.removeItem(setWriteKey);
        } catch { /* The active tab can still retry without browser storage. */ }
      }
    };
  }

  function replaceSavedSet(entry, date, slot, exerciseId, index, set) {
    const next = structuredClone(entry ?? {});
    const session = next.workouts?.[slot] ?? {};
    const sets = session[exerciseId] ?? [];
    if (index > sets.length || (set === null && index >= sets.length)) throw new Error("Unconfirmed saved set position");
    if (set === null) sets.splice(index, 1);
    else sets[index] = set;
    if (sets.length) session[exerciseId] = sets;
    else delete session[exerciseId];
    next.workouts ??= {};
    if (Object.keys(session).length) next.workouts[slot] = session;
    else delete next.workouts[slot];
    return window.FitnessLog.clean(next, date);
  }

  async function rebaseVerifiedSet(draft, operation, entry, savedIndex, context) {
    if (!draft || draft.date !== operation.date) return false;
    const { date, slot, exerciseId, target, baseline } = operation;
    const savedSet = entry.workouts[slot][exerciseId][savedIndex];
    const priorSet = baseline && { ...baseline,
      ...(savedSet.setup && { setup: savedSet.setup }), ...(savedSet.note && { note: savedSet.note }),
      ...(savedSet.plannedSetNumber && { plannedSetNumber: savedSet.plannedSetNumber })
    };
    const previous = replaceSavedSet(entry, date, slot, exerciseId, savedIndex, priorSet);
    if (!await verifyBaseline(draft, { ...context, entry: previous, revision: context.previousRevision })) return false;

    const workouts = materialize(draft, previous?.workouts);
    const sets = workouts[slot]?.[exerciseId];
    if (!sets) return false;
    const draftIndex = target.plannedSetNumber != null ? target.plannedSetNumber - 1 :
      sets.findIndex((set) => set.savedIndex === savedIndex);
    if (!sets[draftIndex]) return false;
    sets[draftIndex].savedIndex = savedIndex;
    if (savedSet.plannedSetNumber) sets[draftIndex].plannedSetNumber = savedSet.plannedSetNumber;
    return save({ ...draft, revision: context.revision, baseline: entry.workouts, entry, workouts });
  }

  window.FitnessWorkoutDraft = {
    read, save, clear, matchesBaseline, verifyBaseline, materialize, changed, setMeasurement,
    createSetWriteStorage, replaceSavedSet, rebaseVerifiedSet
  };
})(window);
