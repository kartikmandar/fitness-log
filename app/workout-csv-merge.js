"use strict";

(() => {
  const weekdays = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
  const exercisePattern = /^[a-z][a-z0-9-]{0,47}$/;
  const maximumExercises = 16;

  function phrase(value) {
    return value.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
  }

  function namesSharedByFitNotesCategories(groups) {
    const firstCategory = new Map();
    const shared = new Set();
    for (const { exerciseName, sourceCategory, sourceExercise } of groups) {
      if (sourceExercise === undefined) continue;
      const name = phrase(exerciseName);
      if (!firstCategory.has(name)) firstCategory.set(name, sourceCategory);
      else if (firstCategory.get(name) !== sourceCategory) shared.add(name);
    }
    return shared;
  }

  function exerciseIndex(exercises) {
    const byId = new Map(exercises.map(({ id, name, aliases }) => [id, { id, name, aliases }]));
    const names = new Map();
    const alternates = new Map();
    function add(index, phrase, item) {
      if (!phrase) return;
      const entries = index.get(phrase) ?? new Map();
      entries.set(item.id, item);
      index.set(phrase, entries);
    }
    for (const { id, name, aliases } of byId.values()) {
      const choice = { id, name };
      add(names, phrase(name), choice);
      for (const value of aliases ?? []) add(alternates, phrase(value), choice);
    }
    return { byId, names, alternates };
  }

  function targetKey({ date, slot, exerciseId }) {
    return JSON.stringify([date, slot, exerciseId]);
  }

  function slotKey({ date, slot }) {
    return JSON.stringify([date, slot]);
  }

  function sessionSize(records, { date, slot }) {
    return Object.keys(records[date]?.workouts?.[slot] ?? {}).length;
  }

  function savedGroups(records, { date, slot, exerciseId }, redirects) {
    const session = records[date]?.workouts?.[slot] ?? {};
    return Object.entries(session).filter(([id, sets]) => sets.length &&
      (id === exerciseId || redirects?.get(id) === exerciseId)).map(([, sets]) => sets);
  }

  function sameSets(left, right) {
    return left.length === right.length && left.every((set, index) => {
      const other = right[index];
      const keys = Object.keys(set);
      return keys.length === Object.keys(other).length && keys.every((key) => Object.hasOwn(other, key) && set[key] === other[key]);
    });
  }

  function preview(parsed, records, exercises, { mappings = {}, slots = {}, historicalNames = [], redirects } = {}) {
    const index = exerciseIndex(exercises);
    const sharedFitNotesNames = namesSharedByFitNotesCategories(parsed.groups);
    const historicalLabels = new Set(historicalNames.map(phrase));
    const equivalents = parsed.format === "fitness-log" ? undefined : redirects;
    const targets = new Map();
    const sessions = new Map();
    const counts = { new: 0, existing: 0, conflict: 0, unmapped: 0 };
    const groups = parsed.groups.map((group, sequence) => {
      const label = group.exerciseId ? undefined : phrase(group.exerciseName);
      const mappingKey = group.sourceExercise ?? label;
      const matches = index.names.get(label) ?? index.alternates.get(label);
      const candidates = matches ? [...matches.values()] : [];
      const explicit = mappingKey !== undefined && Object.hasOwn(mappings, mappingKey);
      const sharedFitNotesName = group.sourceExercise !== undefined && sharedFitNotesNames.has(label);
      const sharedHistoricalName = candidates.length > 0 && historicalLabels.has(label);
      const autoMatch = !sharedFitNotesName && !sharedHistoricalName && candidates.length === 1 ? candidates[0] : undefined;
      const chosen = explicit ? index.byId.get(mappings[mappingKey]) : autoMatch;
      const exerciseId = group.exerciseId ?? chosen?.id;
      const sessionKey = group.sourceSession === undefined ? undefined : JSON.stringify([group.date, group.sourceSession]);
      const pickedSlot = sessionKey !== undefined && Object.hasOwn(slots, sessionKey) ? slots[sessionKey] : null;
      const slot = weekdays.includes(pickedSlot) ? pickedSlot : group.slot;
      const item = { ...group, key: String(sequence), mappingKey, sessionKey, slot, exerciseId, candidates,
        ...(sharedFitNotesName && { sharedFitNotesName }), ...(sharedHistoricalName && { sharedHistoricalName }) };
      if (exerciseId !== undefined) {
        const key = targetKey(item);
        targets.set(key, (targets.get(key) ?? 0) + 1);
      }
      if (sessionKey !== undefined) {
        const key = slotKey(item);
        const votes = sessions.get(key) ?? new Set();
        votes.add(sessionKey);
        sessions.set(key, votes);
      }
      return item;
    });
    const additions = new Map();
    for (const group of groups) {
      const { exerciseId, candidates } = group;
      if (exerciseId === undefined) {
        group.status = "unmapped";
        if (group.sharedFitNotesName) {
          group.reason = "FitNotes uses this name in several categories. Choose the exercise for this category.";
        } else if (group.sharedHistoricalName) {
          group.reason = "This name can also describe a historical exercise. Choose the matching variation.";
        } else {
          group.reason = candidates.length > 1 ? "Several exercises match this name. Choose the correct one." : "Choose a library exercise for this name.";
        }
      } else {
        const existing = savedGroups(records, group, equivalents);
        if (existing.length === 1) group.existingSets = existing[0];
        let validationError;
        try {
          group.sets = cleanGroup(group).sets;
        } catch (error) {
          validationError = error.message;
        }
        const key = slotKey(group);
        const size = additions.get(key) ?? sessionSize(records, group);
        if (validationError) {
          group.status = "conflict";
          group.reason = validationError;
        } else if ((sessions.get(key)?.size ?? 0) > 1) {
          group.status = "conflict";
          group.reason = "Several workouts in this file share a date and workout slot. Choose a separate slot for each workout.";
        } else if (targets.get(targetKey(group)) > 1) {
          group.status = "conflict";
          group.reason = "More than one group in this file targets the same exercise, date and workout slot.";
        } else if (existing.length > 1) {
          group.status = "conflict";
          group.reason = "This workout slot already contains separate records for this exercise.";
        } else if (existing.length && sameSets(existing[0], group.sets)) {
          group.status = "existing";
          group.reason = "These sets are already in your workout log.";
        } else if (existing.length) {
          group.status = "conflict";
          group.reason = "Your log already has different sets for this exercise and workout slot.";
        } else if (size >= maximumExercises) {
          group.status = "conflict";
          group.reason = "This workout slot can hold up to 16 exercises.";
        } else {
          group.status = "new";
          additions.set(key, size + 1);
        }
      }
      counts[group.status] += 1;
    }
    return { format: parsed.format, rowCount: parsed.rowCount, issues: parsed.issues, counts, groups };
  }

  function cleanGroup({ date, slot, exerciseId, sets }) {
    const parsedDate = typeof date === "string" && /^\d{4}-\d{2}-\d{2}$/.test(date) && new Date(`${date}T00:00:00Z`);
    if (!parsedDate || date.startsWith("0000") || !Number.isFinite(parsedDate.getTime()) ||
        parsedDate.toISOString().slice(0, 10) !== date || !weekdays.includes(slot) ||
        typeof exerciseId !== "string" || !exercisePattern.test(exerciseId) || !Array.isArray(sets) || !sets.length) {
      throw new Error("Invalid workout group. Review the file and choose valid exercises and workout slots.");
    }
    const workouts = window.FitnessLog.clean({ workouts: { [slot]: { [exerciseId]: sets } } }).workouts;
    return { date, slot, exerciseId, sets: workouts[slot][exerciseId] };
  }

  function mergeSelected(records, groups, { redirects } = {}) {
    const items = groups.map(cleanGroup);
    const targets = new Map();
    for (const group of items) {
      const key = targetKey(group);
      targets.set(key, (targets.get(key) ?? 0) + 1);
    }
    const updates = {};
    const result = { updates, applied: 0, existing: 0, conflicts: 0 };
    for (const group of items) {
      const { date, slot, exerciseId, sets } = group;
      const existing = savedGroups(records, group, redirects);
      const entry = updates[date] ?? records[date] ?? {};
      const workouts = entry.workouts ?? {};
      if (targets.get(targetKey(group)) > 1 || existing.length > 1) result.conflicts += 1;
      else if (existing.length) {
        if (sameSets(existing[0], sets)) result.existing += 1;
        else result.conflicts += 1;
      } else if (Object.keys(workouts[slot] ?? {}).length >= maximumExercises) result.conflicts += 1;
      else {
        updates[date] = { ...entry, workouts: { ...workouts, [slot]: { ...workouts[slot], [exerciseId]: sets } } };
        result.applied += 1;
      }
    }
    return result;
  }

  window.FitnessWorkoutCsvMerge = { preview, mergeSelected };
})();
