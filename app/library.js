"use strict";

(() => {
  const weekdays = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
  const equipmentGroups = {
    bodyweight: "Bodyweight",
    minimal_equipment: "Minimal equipment",
    full_gym: "Full gym"
  };
  const difficultyLevels = {
    beginner: "Beginner", intermediate: "Intermediate", advanced: "Advanced", unknown: "Unclassified"
  };
  const trackingLabels = {
    bodyweight_reps: "Reps",
    weight_reps: "Reps and load",
    time: "Duration",
    time_weight: "Duration and load",
    distance_time: "Distance and duration"
  };
  const movementAliases = new Map([
    ["row", "horizontal_pull"], ["ankle_plantarflexion", "plantar_flexion"], ["ankle_dorsiflexion", "dorsiflexion"]
  ]);
  const unclassified = "__unclassified";
  const limits = { exercises: 16, results: 15, routines: 200, custom: 500, dateOverrides: 730, programs: 20, programWeeks: 16, rotation: 32 };
  const transferFormat = "fitness-log-routine-plan";
  const intervalTransferVersion = 7;
  const durationTransferVersion = 8;
  const restTransferVersion = 9;
  const resistanceTransferVersion = 10;
  const setTargetTransferVersion = 11;
  const setTargetHeader = "X-Fitness-Log-Set-Targets";
  const plannedResistanceLabels = {
    bodyweight: "Bodyweight", "external-load": "Weight",
    "band-1": "Band 1", "band-2": "Band 2", "band-3": "Band 3", "band-4": "Band 4", "band-5": "Band 5"
  };
  const offlineCatalogVersion = 1;
  const transferBytes = 16 * 1024 * 1024;
  const transferId = /^[a-z][a-z0-9-]{0,47}$/;
  const dayMilliseconds = 86_400_000;
  const lastScheduleDay = Date.parse("9999-12-31T00:00:00Z");
  const defaultRoutineIntervals = { workSeconds: 30, restSeconds: 20 };
  const maxExerciseDurationSeconds = 600;
  const maxExerciseRestSeconds = 600;
  const routineIntervalFields = [
    ["workSeconds", "Work seconds", "library-routine-work-seconds", 1],
    ["restSeconds", "Rest seconds", "library-routine-rest-seconds", 0]
  ];
  const recoveryKey = "fitness-log.routine-plan-draft.v1";
  const recoverySize = transferBytes;
  const recoveryLifetime = 7 * dayMilliseconds;
  let recoveryScope;
  let recovery;
  let storedDraft = false;
  let importedPlan;
  let importFeedback;
  let importSequence = 0;
  const emptyPlan = () => normalizePlan({ revision: 0, routines: [], schedule: {}, customExercises: [] });
  const seed = new Map();
  const catalog = new Map();
  const exerciseRedirects = new Map();
  const retiredExercises = new Map();
  let catalogState = "loading";
  let catalogSources = [];
  let catalogLoad;
  let activePlan = emptyPlan();
  let trainingHistory = {};
  let rotationProgress;
  let rotationHistory = trainingHistory;
  let draft = emptyPlan();
  let panel;
  let planReady = false;
  let selected = "";
  let busy = false;
  let dirty = false;
  let shown = limits.results;
  let notice;
  let settingsVersion = 0;
  const openProgressions = new Set();
  const openResistanceTargets = new Set();
  const openSetTargets = new Set();
  let query = "";
  let equipment = "";
  let difficulty = "";
  let movement = "";
  let muscle = "";
  let availableOnly = false;
  let detailedOnly = false;
  let writtenOnly = false;
  let favoritesOnly = false;
  let favoriteIds;
  let favoriteRequest;
  let favoriteRead;
  let savingFavorite = false;
  let refreshFavoriteCatalog;
  let refreshFavoriteDetail;
  let refreshAvailability;
  window.addEventListener?.("fitness:equipment-changed", () => refreshAvailability?.());

  const reviews = {
    enabled: false, open: false, loading: false, resolved: false,
    revision: 0, items: [], nextOffset: null, expanded: new Set(), message: "", error: false, target: null
  };
  const swapReviewId = /^[0-9a-f]{32}$/;
  const swapReviews = {
    enabled: false, open: false, submitting: false, target: null, actions: {},
    list: { items: [], loading: false, resolved: false, nextOffset: null, message: "", error: false }
  };

  function normalizePlan(plan) {
    return {
      ...plan, dateOverrides: plan.dateOverrides ?? {}, programs: plan.programs ?? [],
      activeProgram: plan.activeProgram ?? null, rotation: plan.rotation ?? null
    };
  }

  function weekdayAssignments(schedule) {
    return Object.fromEntries(weekdays.filter((day) => Object.hasOwn(schedule, day)).map((day) => [day, schedule[day]]));
  }

  function progressionFields({ minReps, maxReps, loadStep, loadUnit }) {
    return { minReps, maxReps, ...(loadStep !== undefined ? { loadStep, loadUnit } : {}) };
  }

  function intervalFields({ workSeconds, restSeconds }) {
    return { workSeconds, restSeconds };
  }

  function resistanceFields({ resistance, load, unit }) {
    return resistance === "external-load" ? { resistance, load, unit } : { resistance };
  }

  function setTargetFields({ setNumber, reps, durationSeconds, targetResistance }) {
    return {
      setNumber,
      ...(reps !== undefined && { reps }),
      ...(durationSeconds !== undefined && { durationSeconds }),
      ...(targetResistance !== undefined && { targetResistance: resistanceFields(targetResistance) })
    };
  }

  function planTransfer({ routines, schedule, dateOverrides = {}, customExercises, programs = [], activeProgram = null, rotation = null }) {
    const hasDurations = routines.some(({ exercises }) => exercises.some(({ durationSeconds }) => durationSeconds !== undefined));
    const hasRest = routines.some(({ exercises }) => exercises.some(({ restSeconds }) => restSeconds !== undefined));
    const hasResistance = routines.some(({ exercises }) => exercises.some(({ targetResistance }) => targetResistance !== undefined));
    const hasSetTargets = routines.some(({ exercises }) => exercises.some(({ setTargets }) => setTargets?.length));
    return {
      format: transferFormat,
      version: hasSetTargets ? setTargetTransferVersion : hasResistance ? resistanceTransferVersion : hasRest ? restTransferVersion :
        hasDurations ? durationTransferVersion : intervalTransferVersion,
      routines: routines.map(({ id, name, exercises, intervals }) => ({
        id, name, ...(intervals && { intervals: intervalFields(intervals) }),
        exercises: exercises.map(({ exerciseId, sets, reps, durationSeconds, restSeconds, pairedWithNext, progression,
          targetResistance, setTargets }) => ({
          exerciseId, sets, reps, ...(durationSeconds === undefined ? {} : { durationSeconds }),
          ...(restSeconds === undefined ? {} : { restSeconds }),
          ...(pairedWithNext === true ? { pairedWithNext } : {}),
          ...(progression && { progression: progressionFields(progression) }),
          ...(targetResistance && { targetResistance: resistanceFields(targetResistance) }),
          ...(setTargets?.length && { setTargets: setTargets.map(setTargetFields).sort((a, b) => a.setNumber - b.setNumber) })
        }))
      })),
      schedule: weekdayAssignments(schedule),
      dateOverrides: cleanDateOverrides(dateOverrides, new Set(routines.map(({ id }) => id))),
      programs: programs.map(({ id, name, weeks }) => ({ id, name, weeks: weeks.map(weekdayAssignments) })),
      activeProgram: activeProgram === null ? null : { programId: activeProgram.programId, startDate: activeProgram.startDate },
      rotation: rotation === null ? null : { id: rotation.id, startDate: rotation.startDate, routineIds: [...rotation.routineIds] },
      customExercises: customExercises.map(({ id, name, equipmentGroup, difficulty, cue, primaryMuscles }) => ({
        id, name, equipmentGroup, difficulty, ...(cue == null ? {} : { cue }),
        ...(primaryMuscles?.length ? { primaryMuscles: cleanPrimaryMuscles(primaryMuscles) } : {})
      }))
    };
  }

  function makePlanExport(plan) {
    const transfer = planTransfer(plan);
    return JSON.stringify(transfer, null, transfer.version >= setTargetTransferVersion ? 0 : 2) + "\n";
  }

  function hasKeys(value, required, optional = []) {
    return value !== null && typeof value === "object" && !Array.isArray(value) &&
      required.every((key) => Object.hasOwn(value, key)) &&
      Object.keys(value).every((key) => required.includes(key) || optional.includes(key));
  }

  function cleanPlanItems(items, maximum, normalize, message) {
    if (!Array.isArray(items) || items.length > maximum) throw new Error(message);
    const ids = new Set();
    return items.map((item) => {
      const row = normalize(item);
      const id = row.id ?? row.exerciseId;
      if (ids.has(id)) throw new Error("Each set of imported items must have unique IDs.");
      ids.add(id);
      return row;
    });
  }

  function validPlanName(value) {
    return typeof value === "string" && value.trim() !== "" && [...value].length <= 80;
  }

  function draftName(value) {
    return typeof value === "string" && [...value].length <= 80;
  }

  function draftNumber(value) {
    return value === null || Number.isFinite(value);
  }

  function validRoutineTarget(value, maximum, minimum = 1) {
    return Number.isInteger(value) && value >= minimum && value <= maximum;
  }

  function validPlanId(value) {
    return typeof value === "string" && transferId.test(value);
  }

  function validScheduleDate(value) {
    if (typeof value !== "string" || value.length !== 10 || !/^\d{4}-\d{2}-\d{2}$/.test(value) || value < "1901-01-01") {
      return false;
    }
    const date = new Date(`${value}T00:00:00Z`);
    return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value;
  }

  function cleanDateOverrides(value, routineIds) {
    if (value === null || typeof value !== "object" || Array.isArray(value) ||
        Object.keys(value).length > limits.dateOverrides) {
      throw new Error(`A plan supports up to ${limits.dateOverrides} date changes.`);
    }
    const entries = Object.entries(value);
    if (entries.some(([date, id]) => !validScheduleDate(date) || (id !== null && !routineIds.has(id)))) {
      throw new Error("Date changes require valid dates and must either skip a workout or reference a saved routine.");
    }
    return Object.fromEntries(entries.sort(([a], [b]) => a.localeCompare(b)));
  }

  function cleanPrograms(programs, routineIds, recovering) {
    return cleanPlanItems(programs, limits.programs, (program) => {
      const validName = recovering ? draftName : validPlanName;
      if (!hasKeys(program, ["id", "name", "weeks"]) || !validPlanId(program.id) || !validName(program.name)) {
        throw new Error("Each training program must include an ID, a name and weeks.");
      }
      if (!Array.isArray(program.weeks) || program.weeks.length < 1 || program.weeks.length > limits.programWeeks) {
        throw new Error(`A training program must have 1–${limits.programWeeks} weeks.`);
      }
      const weeks = program.weeks.map((week) => {
        if (!hasKeys(week, [], weekdays) || !Object.values(week).every((id) => routineIds.has(id))) {
          throw new Error("Program weekdays must reference a routine in this plan.");
        }
        return weekdayAssignments(week);
      });
      return { id: program.id, name: recovering ? program.name : program.name.trim(), weeks };
    }, `A plan supports up to ${limits.programs} training programs.`);
  }

  function cleanActiveProgram(activation, programs) {
    if (activation === null) return null;
    if (!hasKeys(activation, ["programId", "startDate"]) || !validScheduleDate(activation.startDate)) {
      throw new Error("An active program requires a program and a valid start date.");
    }
    const { programId, startDate } = activation;
    const program = programs.find(({ id }) => id === programId);
    if (!program) throw new Error("The active program must reference a program in this plan.");
    const start = new Date(`${startDate}T00:00:00Z`);
    if (start.getUTCDay() !== 1 || start.getTime() + (program.weeks.length * 7 - 1) * dayMilliseconds > lastScheduleDay) {
      throw new Error("A training program must start on Monday and end within the supported calendar.");
    }
    return { programId, startDate };
  }

  function cleanRotation(rotation, routineIds) {
    if (rotation === null) return null;
    if (!hasKeys(rotation, ["id", "startDate", "routineIds"]) || !validPlanId(rotation.id) || !validScheduleDate(rotation.startDate)) {
      throw new Error("A training rotation requires an ID and valid start date.");
    }
    const entries = rotation.routineIds;
    if (!Array.isArray(entries) || entries.length < 1 || entries.length > limits.rotation || !entries.every((id) => routineIds.has(id))) {
      throw new Error(`A rotation needs 1–${limits.rotation} saved routines in order.`);
    }
    return { id: rotation.id, startDate: rotation.startDate, routineIds: [...entries] };
  }

  function cleanProgression(rule, recovering) {
    if (!hasKeys(rule, ["minReps", "maxReps"], ["loadStep", "loadUnit"])) {
      throw new Error("Progression needs a minimum and maximum from 1–99 reps, in order.");
    }
    const { minReps, maxReps } = rule;
    const validRange = recovering ? draftNumber(minReps) && draftNumber(maxReps) :
      validRoutineTarget(minReps, 99) && validRoutineTarget(maxReps, 99, minReps);
    if (!validRange) {
      throw new Error("Progression needs a minimum and maximum from 1–99 reps, in order.");
    }
    if (Object.hasOwn(rule, "loadStep") || Object.hasOwn(rule, "loadUnit")) {
      const { loadStep, loadUnit } = rule;
      const validStep = recovering ? draftNumber(loadStep) :
        Number.isFinite(loadStep) && loadStep > 0 && loadStep <= 2500 && Math.round(loadStep * 100) / 100 === loadStep;
      if (!validStep || !Object.hasOwn(rule, "loadStep") ||
          !["kg", "lb"].includes(loadUnit)) {
        throw new Error("A progression load step needs kg or lb and a positive amount up to 2,500 with at most two decimals.");
      }
    }
    return progressionFields(rule);
  }

  function validTargetLoad(load) {
    return Number.isFinite(load) && load >= 0 && load <= 2500 && Math.round(load * 100) / 100 === load;
  }

  function cleanTargetResistance(target, recovering) {
    const resistance = target?.resistance;
    const external = resistance === "external-load";
    if (typeof resistance !== "string" || !Object.hasOwn(plannedResistanceLabels, resistance) ||
        !hasKeys(target, external ? ["resistance", "load", "unit"] : ["resistance"])) {
      throw new Error("Choose Bodyweight, a band, or Weight for the planned resistance.");
    }
    if (external && (!(recovering ? draftNumber(target.load) : validTargetLoad(target.load)) ||
        !["kg", "lb"].includes(target.unit))) {
      throw new Error("Enter a planned weight from 0 to 2,500 in kg or lb with at most two decimal places.");
    }
    return resistanceFields(target);
  }

  function targetResistanceLabel(target) {
    if (target?.resistance === "external-load") {
      return validTargetLoad(target.load) && ["kg", "lb"].includes(target.unit) ? `${target.load} ${target.unit}` : "";
    }
    return target && Object.hasOwn(plannedResistanceLabels, target.resistance) ? plannedResistanceLabels[target.resistance] : "";
  }

  function setTargetError(message, setNumber, field) {
    return Object.assign(new Error(message), { setNumber, field });
  }

  function cleanSetTargets(value, sets, recovering) {
    const maximum = recovering ? 8 : sets;
    if (!Array.isArray(value) || !value.length || value.length > maximum) {
      throw new Error("Per-set targets require a nonempty list of sets within the exercise's set count.");
    }
    const seen = new Set();
    return value.map((target) => {
      if (!hasKeys(target, ["setNumber"], ["reps", "durationSeconds", "targetResistance"]) || Object.keys(target).length === 1 ||
          !validRoutineTarget(target.setNumber, maximum) || seen.has(target.setNumber)) {
        throw new Error("Each per-set target must override a value for a distinct set within the exercise's set count.");
      }
      const { setNumber, reps, durationSeconds } = target;
      seen.add(setNumber);
      if (Object.hasOwn(target, "reps") && !(recovering ? draftNumber(reps) : validRoutineTarget(reps, 99))) {
        throw setTargetError(`Enter 1–99 whole reps for set ${setNumber}.`, setNumber, "reps");
      }
      if (Object.hasOwn(target, "durationSeconds") &&
          !(recovering ? draftNumber(durationSeconds) : validExerciseDuration(durationSeconds))) {
        throw setTargetError(`Enter 1–600 whole seconds for set ${setNumber}.`, setNumber, "duration");
      }
      let targetResistance;
      if (Object.hasOwn(target, "targetResistance")) {
        try {
          targetResistance = cleanTargetResistance(target.targetResistance, recovering);
        } catch (error) {
          const field = target.targetResistance?.resistance === "external-load" ? "weight" : "resistance";
          throw setTargetError(error.message, setNumber, field);
        }
      }
      return {
        setNumber, ...(reps !== undefined && { reps }), ...(durationSeconds !== undefined && { durationSeconds }),
        ...(targetResistance && { targetResistance })
      };
    }).sort((a, b) => a.setNumber - b.setNumber);
  }

  function cleanIntervals(intervals, recovering) {
    if (!hasKeys(intervals, ["workSeconds", "restSeconds"])) {
      throw new Error("Interval timing needs 1–600 work seconds and 0–600 rest seconds, in whole seconds.");
    }
    const { workSeconds, restSeconds } = intervals;
    const validTimes = recovering ? draftNumber(workSeconds) && draftNumber(restSeconds) :
      validRoutineTarget(workSeconds, 600) && validRoutineTarget(restSeconds, 600, 0);
    if (!validTimes) {
      throw new Error("Interval timing needs 1–600 work seconds and 0–600 rest seconds, in whole seconds.");
    }
    return intervalFields(intervals);
  }

  function validExerciseDuration(seconds) {
    return validRoutineTarget(seconds, maxExerciseDurationSeconds);
  }

  function cleanPrimaryMuscles(values) {
    const groups = window.FitnessProgressMuscles?.muscleGroups ?? {};
    if (!Array.isArray(values) || values.length > Object.keys(groups).length ||
        values.some((value) => typeof value !== "string" || !Object.hasOwn(groups, value)) ||
        new Set(values).size !== values.length) {
      throw new Error("Choose unique primary muscle groups from the exercise library.");
    }
    return [...values];
  }

  function parsePlanImport(text) {
    let source;
    try {
      source = JSON.parse(text.trim());
    } catch {
      throw new Error("Choose a valid Fitness Log routine plan JSON file.");
    }
    return parseTransfer(source);
  }

  function parseTransfer(source, { recovering = false } = {}) {
    const fields = ["format", "version", "routines", "schedule", "customExercises"];
    if (source?.version >= 2) fields.push("dateOverrides");
    if (source?.version >= 3) fields.push("programs", "activeProgram");
    if (source?.version >= 4) fields.push("rotation");
    if (!hasKeys(source, fields) || source.format !== transferFormat ||
        !Number.isInteger(source.version) || source.version < 1 || source.version > setTargetTransferVersion) {
      throw new Error("This file is not a supported Fitness Log routine plan.");
    }
    const routineOptions = source.version >= intervalTransferVersion ? ["intervals"] : [];
    const exerciseOptions = source.version >= 3 ? ["pairedWithNext"] : [];
    if (source.version >= 5) exerciseOptions.push("progression");
    if (source.version >= durationTransferVersion) exerciseOptions.push("durationSeconds");
    if (source.version >= restTransferVersion) exerciseOptions.push("restSeconds");
    if (source.version >= resistanceTransferVersion) exerciseOptions.push("targetResistance");
    if (source.version >= setTargetTransferVersion) exerciseOptions.push("setTargets");
    const validName = recovering ? draftName : validPlanName;
    const routines = cleanPlanItems(source.routines, limits.routines, (routine) => {
      if (!hasKeys(routine, ["id", "name", "exercises"], routineOptions) ||
          !validPlanId(routine.id) || !validName(routine.name)) {
        throw new Error("Each routine must include its ID, name and exercises.");
      }
      const exercises = cleanPlanItems(routine.exercises, limits.exercises, (exercise) => {
        if (!hasKeys(exercise, ["exerciseId", "sets", "reps"], exerciseOptions) || !validPlanId(exercise.exerciseId)) {
          throw new Error("Each exercise requires a valid ID, 1–8 sets and 1–99 reps.");
        }
        const { exerciseId, sets, reps, durationSeconds, restSeconds, pairedWithNext } = exercise;
        const validTargets = recovering ? draftNumber(sets) && draftNumber(reps) :
          validRoutineTarget(sets, 8) && validRoutineTarget(reps, 99);
        if (!validTargets) {
          throw new Error("Each exercise requires a valid ID, 1–8 sets and 1–99 reps.");
        }
        if (Object.hasOwn(exercise, "durationSeconds") && !(recovering ? draftNumber(durationSeconds) : validExerciseDuration(durationSeconds))) {
          throw new Error("Exercise duration must be a whole number from 1 to 600 seconds.");
        }
        if (Object.hasOwn(exercise, "restSeconds") &&
            !(recovering ? draftNumber(restSeconds) : validRoutineTarget(restSeconds, maxExerciseRestSeconds, 0))) {
          throw new Error("Exercise rest must be a whole number from 0 to 600 seconds.");
        }
        if (Object.hasOwn(exercise, "pairedWithNext") && typeof pairedWithNext !== "boolean") {
          throw new Error("Superset links must be true or false.");
        }
        const progression = Object.hasOwn(exercise, "progression") ? cleanProgression(exercise.progression, recovering) : null;
        const targetResistance = Object.hasOwn(exercise, "targetResistance")
          ? cleanTargetResistance(exercise.targetResistance, recovering) : null;
        const setTargets = Object.hasOwn(exercise, "setTargets")
          ? cleanSetTargets(exercise.setTargets, sets, recovering) : null;
        return { exerciseId, sets, reps, ...(durationSeconds === undefined ? {} : { durationSeconds }),
          ...(restSeconds === undefined ? {} : { restSeconds }),
          ...(pairedWithNext ? { pairedWithNext } : {}), ...(progression && { progression }),
          ...(targetResistance && { targetResistance }), ...(setTargets && { setTargets }) };
      }, "A routine supports up to 16 exercises.");
      if (exercises.at(-1)?.pairedWithNext) throw new Error("The last exercise cannot pair with a following exercise.");
      return {
        id: routine.id, name: recovering ? routine.name : routine.name.trim(), exercises,
        ...(Object.hasOwn(routine, "intervals") && { intervals: cleanIntervals(routine.intervals, recovering) })
      };
    }, "A plan supports up to 200 routines.");
    const customOptions = source.version >= 6 ? ["cue", "primaryMuscles"] : ["cue"];
    const customExercises = cleanPlanItems(source.customExercises, limits.custom, (entry) => {
      if (!hasKeys(entry, ["id", "name", "equipmentGroup", "difficulty"], customOptions) ||
          !validPlanId(entry.id) || !validPlanName(entry.name) ||
          typeof entry.equipmentGroup !== "string" || !Object.hasOwn(equipmentGroups, entry.equipmentGroup) ||
          typeof entry.difficulty !== "string" || !Object.hasOwn(difficultyLevels, entry.difficulty)) {
        throw new Error("Each custom exercise requires a valid ID, name, equipment group and difficulty.");
      }
      const { id, name, equipmentGroup, difficulty, cue } = entry;
      if (Object.hasOwn(entry, "cue") && (typeof cue !== "string" || [...cue].length > 400)) {
        throw new Error("Custom exercise notes support up to 400 characters.");
      }
      const primaryMuscles = Object.hasOwn(entry, "primaryMuscles") ? cleanPrimaryMuscles(entry.primaryMuscles) : [];
      return {
        id, name: name.trim(), equipmentGroup, difficulty, ...(cue === undefined ? {} : { cue: cue.trim() }),
        ...(primaryMuscles.length ? { primaryMuscles } : {})
      };
    }, "A plan supports up to 500 custom exercises.");
    const routineIds = new Set(routines.map(({ id }) => id));
    if (!hasKeys(source.schedule, [], weekdays) || !Object.values(source.schedule).every((id) => routineIds.has(id))) {
      throw new Error("Scheduled weekdays must reference a routine in this plan.");
    }
    const dateOverrides = cleanDateOverrides(source.version === 1 ? {} : source.dateOverrides, routineIds);
    const programs = cleanPrograms(source.version < 3 ? [] : source.programs, routineIds, recovering);
    const activeProgram = cleanActiveProgram(source.version < 3 ? null : source.activeProgram, programs);
    const rotation = cleanRotation(source.version < 4 ? null : source.rotation, routineIds);
    return { routines, schedule: weekdayAssignments(source.schedule), dateOverrides, programs, activeProgram, rotation, customExercises };
  }

  function clearRoutineRecovery() {
    recovery = undefined;
    storedDraft = false;
    try { window.sessionStorage.removeItem(recoveryKey); } catch { /* Tab storage can be disabled. */ }
  }

  function canonicalPlan(plan) {
    for (const exercise of plan.customExercises) {
      if (exercise.cue === "") delete exercise.cue;
    }
    return makePlanExport(plan);
  }

  function readRoutineRecovery() {
    try {
      const serialized = window.sessionStorage.getItem(recoveryKey);
      if (serialized === null) return;
      if (serialized.length > recoverySize) throw new Error("Draft is too large.");
      const stored = JSON.parse(serialized);
      const now = Date.now();
      if (!recoveryScope || !hasKeys(stored, ["scope", "revision", "selected", "updatedAt", "plan"]) ||
          stored.scope !== recoveryScope || !Number.isSafeInteger(stored.revision) || stored.revision < 0 ||
          !Number.isSafeInteger(stored.updatedAt) || stored.updatedAt <= now - recoveryLifetime || stored.updatedAt > now + 60_000 ||
          (stored.selected !== "" && !validPlanId(stored.selected))) throw new Error("Invalid routine draft.");
      const plan = parseTransfer(stored.plan, { recovering: true });
      let alreadySaved = false;
      if (stored.revision <= activePlan.revision) {
        try {
          alreadySaved = canonicalPlan(parseTransfer(stored.plan)) === canonicalPlan(parseTransfer(planTransfer(activePlan)));
        } catch { /* An incomplete draft cannot match a saved plan. */ }
      }
      if (alreadySaved) {
        clearRoutineRecovery();
        return;
      }
      return { plan: { ...plan, revision: stored.revision }, selected: stored.selected };
    } catch { clearRoutineRecovery(); }
  }

  function persistRoutineDraft() {
    try {
      if (recoveryScope) {
        const serialized = JSON.stringify({ scope: recoveryScope, revision: draft.revision, selected,
          updatedAt: Date.now(), plan: planTransfer(draft) });
        if (serialized.length <= recoverySize) {
          window.sessionStorage.setItem(recoveryKey, serialized);
          storedDraft = true;
          return;
        }
      }
    } catch { /* Editing can continue when storage is disabled or full. */ }
    clearRoutineRecovery();
  }

  function routineDraftStatus() {
    return storedDraft ? "Unsaved routine changes." : "Unsaved routine changes. This browser could not keep a copy for reload.";
  }

  function element(tag, value, className) {
    const node = document.createElement(tag);
    if (value) node.textContent = value;
    if (className) node.className = className;
    return node;
  }

  function button(value, listener, className = "button quiet") {
    const result = element("button", value, className);
    result.type = "button";
    result.addEventListener("click", listener);
    return result;
  }

  function label(value, control) {
    const node = element("label", value);
    node.append(control);
    return node;
  }

  function textInput(value, limit, required = false) {
    const node = element("input");
    node.type = "text";
    node.maxLength = limit;
    node.required = required;
    node.value = value;
    return node;
  }

  function integerInput(value, maximum, minimum = 1) {
    const node = element("input");
    node.type = "number";
    node.min = String(minimum);
    node.max = String(maximum);
    node.step = "1";
    node.required = true;
    node.value = Number.isFinite(value) ? String(value) : "";
    return node;
  }

  function selection(options, value) {
    const node = element("select");
    for (const [option, title] of options) node.add(new Option(title, option));
    node.value = value;
    return node;
  }

  function phrase(value) {
    return value.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
  }

  function exerciseSearchPhrase(value) {
    return phrase(value).replace(/\b(push|pull|chin)\s*ups?\b/gu, "$1 up");
  }

  function searchText(exercise) {
    return exerciseSearchPhrase([exercise.name, ...(exercise.aliases ?? []), ...(exercise.equipment ?? []),
      ...(exercise.primaryMuscles ?? []), ...(exercise.secondaryMuscles ?? []),
      exercise.movementPattern].filter(Boolean).join(" "));
  }

  function withSearch(exercise) {
    const groups = window.FitnessProgressMuscles;
    const primaryGroups = [...new Set((exercise.primaryMuscles ?? []).map((tag) => groups?.muscleGroup?.(tag)).filter(Boolean))];
    const { movementPattern } = exercise;
    const movementBin = movementPattern && movementPattern !== "other"
      ? movementAliases.get(movementPattern) ?? movementPattern : unclassified;
    return { ...exercise, nameIndex: exerciseSearchPhrase(exercise.name), search: searchText(exercise), primaryGroups, movementBin };
  }

  function displayId(id) {
    const words = id.replaceAll("-", " ");
    return words.charAt(0).toUpperCase() + words.slice(1);
  }

  function metadataLabels(values) {
    return (values ?? []).map((value) => displayId(value.replaceAll("_", " "))).join(", ");
  }

  const detailedDemoLabel = "Detailed 3D demo";
  const detailedDemoFilter = {
    label: "Detailed 3D only",
    includes: (exercise) => formDemoLabel(exercise) === detailedDemoLabel
  };

  function formDemoLabel(exercise) {
    if (exercise.catalogDemo) return detailedDemoLabel;
    if (!exercise.demo) return "";
    return window.WorkoutPlan?.hasDetailedDemo?.(exercise.id) ? detailedDemoLabel : "3D demo";
  }

  function hasWrittenGuide(exercise) {
    return Boolean(exercise.catalogId && !exercise.archived && window.FitnessExerciseGuides?.get(exercise.catalogId));
  }

  function exerciseDetails(exercise) {
    const { equipmentGroup, equipment, difficulty, primaryMuscles, movementPattern, trackingType } = exercise;
    const equipmentName = metadataLabels(equipment?.filter((value) => value !== "bodyweight"));
    return [
      ["Equipment group", Object.hasOwn(equipmentGroups, equipmentGroup) ? equipmentGroups[equipmentGroup] : ""],
      ["Equipment", equipmentName],
      ["Difficulty", Object.hasOwn(difficultyLevels, difficulty) ? difficultyLevels[difficulty] : ""],
      ["Primary muscles", metadataLabels(primaryMuscles)],
      ["Movement", movementPattern && movementPattern !== "other" ? metadataLabels([movementPattern]) : ""],
      ["Tracking", Object.hasOwn(trackingLabels, trackingType) ? trackingLabels[trackingType] : ""],
      ["Form demo", formDemoLabel(exercise)]
    ].filter(([, value]) => value);
  }

  function archivedExercise(id, name = displayId(id), tracking) {
    return {
      id, name, equipmentGroup: "bodyweight", difficulty: "unknown", archived: true,
      ...(tracking && {
        trackingType: tracking.tracking_type,
        loadMode: tracking.load_mode,
        loaded: ["external", "assisted"].includes(tracking.load_mode)
      })
    };
  }

  function getExercise(id, plan = activePlan) {
    const custom = plan.customExercises.find((item) => item.id === id);
    if (custom) return custom;
    return seed.get(id) ?? catalog.get(id) ?? catalog.get(exerciseRedirects.get(id)) ??
      retiredExercises.get(id) ?? archivedExercise(id);
  }

  function planChanged() {
    settingsVersion += 1;
    window.dispatchEvent(new CustomEvent("fitness:plan-changed", { detail: { version: settingsVersion } }));
  }

  function routine(day) {
    return activePlan.routines.find((item) => item.id === activePlan.schedule[day]);
  }

  function setHistory(records, progress) {
    if (records === trainingHistory && progress === rotationProgress) return;
    trainingHistory = records;
    rotationProgress = progress;
    rotationHistory = records;
    if (progress?.completions) {
      rotationHistory = { ...records };
      for (const [date, marker] of Object.entries(progress.completions)) {
        if (!rotationHistory[date]?.rotationCompletion) {
          rotationHistory[date] = { ...records[date], rotationCompletion: marker };
        }
      }
    }
    if (activePlan.rotation) settingsVersion += 1;
  }

  function planned(date, plan = activePlan, records = trainingHistory) {
    const calendarDate = new Date(`${date}T00:00:00Z`);
    const day = weekdays[(calendarDate.getUTCDay() + 6) % 7];
    const activation = plan.activeProgram;
    const program = activation && plan.programs?.find(({ id }) => id === activation.programId);
    const elapsed = program ? calendarDate.getTime() - Date.parse(`${activation.startDate}T00:00:00Z`) : -1;
    const week = Math.floor(elapsed / (dayMilliseconds * 7));
    const programWeek = program?.weeks[week];
    const overrides = plan.dateOverrides ?? {};
    const hasOverride = Object.hasOwn(overrides, date);
    const cached = records === trainingHistory && rotationProgress?.rotationId === plan.rotation?.id;
    const rotation = plan.rotation && !hasOverride && !programWeek && window.FitnessRotation.context(
      plan.rotation, date, cached ? rotationHistory : records, cached ? rotationProgress.priorCount : 0
    );
    const assigned = hasOverride ? overrides[date] : rotation?.routineId ?? (programWeek ?? plan.schedule)[day];
    return {
      day, routine: plan.routines.find((item) => item.id === assigned) ?? null, hasOverride,
      ...(programWeek && { program: { id: program.id, name: program.name, week: week + 1, totalWeeks: program.weeks.length } }),
      ...(rotation && { rotation })
    };
  }

  function scheduleChange(plan, date, action, destination, replace = false) {
    if (!validScheduleDate(date)) throw new Error("Choose a valid workout date.");
    const changes = { ...plan.dateOverrides };
    if (action === "weekly") delete changes[date];
    else if (action === "skip") changes[date] = null;
    else if (action === "move") {
      const current = planned(date, plan).routine;
      if (!current) throw new Error("This date has no planned workout to move.");
      if (!validScheduleDate(destination) || destination === date) throw new Error("Choose a different workout date.");
      const target = planned(destination, plan).routine;
      if (target && !replace) throw new Error(`Confirm that you want to replace ${target.name} on the destination date.`);
      changes[date] = null;
      changes[destination] = current.id;
    } else if (typeof action === "string" && action.startsWith("routine:")) {
      changes[date] = action.slice("routine:".length);
    } else throw new Error("Choose a schedule change.");
    return cleanDateOverrides(changes, new Set(plan.routines.map(({ id }) => id)));
  }

  function routineExercises() {
    return activePlan.routines.flatMap((item) => item.exercises.map(({ exerciseId }) => exerciseId));
  }

  function renderNotice(message, error = false) {
    if (!notice) return;
    notice.textContent = message;
    notice.classList.toggle("library-error", error);
  }

  function catalogLabels(value) {
    return Array.isArray(value) ? value.filter((label) => typeof label === "string" && label.trim()) : undefined;
  }

  function withCatalogPresentation(exercise) {
    const plan = window.WorkoutPlan;
    const catalogDemo = plan?.catalogDemoId?.(exercise.id) ?? (plan?.hasCatalogDemo?.(exercise.id) ? exercise.id : null);
    // A saved workout can retain a retired logging ID after a catalog redirect.
    return { ...exercise, catalogId: exercise.id, ...(catalogDemo && { catalogDemo }) };
  }

  function catalogExercise(item) {
    if (!validPlanId(item?.id) || typeof item.name !== "string" || !item.name.trim()
        || !Object.hasOwn(equipmentGroups, item.equipment_group)) return null;
    return withCatalogPresentation({
      id: item.id,
      name: item.name,
      aliases: catalogLabels(item.aliases),
      equipment: catalogLabels(item.equipment),
      equipmentGroup: item.equipment_group,
      difficulty: Object.hasOwn(difficultyLevels, item.difficulty) ? item.difficulty : "unknown",
      difficultyEvidence: item.difficulty_evidence,
      primaryMuscles: catalogLabels(item.muscles?.primary),
      secondaryMuscles: catalogLabels(item.muscles?.secondary),
      movementPattern: typeof item.movement_pattern === "string" ? item.movement_pattern : undefined,
      trackingType: Object.hasOwn(trackingLabels, item.tracking_type) ? item.tracking_type : undefined,
      laterality: item.laterality === "unilateral" ? item.laterality : undefined,
      source: item.source,
      additionalAttribution: item.additional_attribution,
      loadMode: typeof item.load_mode === "string" ? item.load_mode : undefined,
      loaded: ["external", "assisted"].includes(item.load_mode)
    });
  }

  function catalogRedirects(redirects, exercises) {
    return Object.entries(redirects ?? {}).filter(([id, replacement]) =>
      validPlanId(id) && !exercises.has(id) && exercises.has(replacement));
  }

  function catalogRetiredNames(retired) {
    return Object.entries(retired ?? {}).filter(([id, name]) =>
      validPlanId(id) && typeof name === "string" && name.trim());
  }

  function catalogRetiredTracking(value) {
    const { tracking_type, load_mode } = value ?? {};
    if (typeof tracking_type === "string" && Object.hasOwn(trackingLabels, tracking_type) &&
        ["bodyweight", "external", "assisted", "variable"].includes(load_mode)) {
      return { tracking_type, load_mode };
    }
  }

  function loadRetiredExercises(listing) {
    retiredExercises.clear();
    for (const [id, name] of catalogRetiredNames(listing.retired)) {
      retiredExercises.set(id, archivedExercise(id, name, catalogRetiredTracking(listing.retired_tracking?.[id])));
    }
  }

  function compactCatalog(listing) {
    const entries = [];
    for (const item of listing.exercises) {
      const exercise = catalogExercise(item);
      if (!exercise) continue;
      const { id, name, equipmentGroup, difficulty, trackingType, loadMode, aliases, equipment,
        primaryMuscles, secondaryMuscles, movementPattern, laterality } = exercise;
      // The versioned rows keep repeated property names out of the encrypted state.
      entries.push([id, name, equipmentGroup, difficulty, trackingType, loadMode, aliases, equipment,
        primaryMuscles, secondaryMuscles, movementPattern, ...(laterality ? [laterality] : [])]);
    }
    const ids = new Set(entries.map(([id]) => id));
    const retired = catalogRetiredNames(listing.retired);
    const retiredTracking = retired.flatMap(([id]) => {
      const tracking = catalogRetiredTracking(listing.retired_tracking?.[id]);
      return tracking ? [[id, tracking]] : [];
    });
    return {
      version: offlineCatalogVersion, entries, redirects: Object.fromEntries(catalogRedirects(listing.redirects, ids)),
      retired: Object.fromEntries(retired), retired_tracking: Object.fromEntries(retiredTracking)
    };
  }

  function expandOfflineExercise([id, name, equipmentGroup, difficulty, trackingType, loadMode, aliases, equipment,
    primaryMuscles, secondaryMuscles, movementPattern, laterality]) {
    return {
      id, name, equipmentGroup, difficulty, trackingType, loadMode, aliases, equipment,
      primaryMuscles, secondaryMuscles, movementPattern, ...(laterality === "unilateral" && { laterality }),
      loaded: ["external", "assisted"].includes(loadMode)
    };
  }

  function offlineExerciseList(plan, workouts, listing, includeCatalog = false) {
    if (includeCatalog) return compactCatalog(listing);
    const ids = new Set(plan.routines.flatMap((routine) => routine.exercises.map(({ exerciseId }) => exerciseId)));
    for (const day of Object.values(workouts)) {
      for (const session of Object.values(day)) {
        for (const id of Object.keys(session)) ids.add(id);
      }
    }
    const aliases = new Map(Object.entries(listing.redirects ?? {}).filter(([id]) => ids.has(id)));
    const catalogIds = new Set([...ids, ...aliases.values()]);
    const catalogById = new Map(
      listing.exercises.filter((item) => catalogIds.has(item.id))
        .map((item) => [item.id, item])
    );
    return [...ids].flatMap((id) => {
      const item = catalogById.get(id) ?? catalogById.get(aliases.get(id));
      const exercise = item && catalogExercise(item);
      if (!exercise) return [];
      const { name, equipmentGroup, difficulty, trackingType, loaded, loadMode, laterality } = exercise;
      return [{ id, name, equipmentGroup, difficulty, trackingType, loaded, loadMode, ...(laterality && { laterality }) }];
    });
  }

  function loadOfflinePlan(serializedPlan, exercises) {
    const legacy = Array.isArray(exercises);
    if (!legacy && (exercises?.version !== offlineCatalogVersion || !Array.isArray(exercises.entries))) {
      throw new Error("This offline exercise catalog uses a different format. Refresh the saved plan while connected.");
    }
    const entries = legacy ? exercises : exercises.entries.map(expandOfflineExercise);
    const restored = new Map(entries.map((exercise) => [exercise.id, withSearch(withCatalogPresentation(exercise))]));
    activePlan = { ...parsePlanImport(serializedPlan), revision: 0 };
    seed.clear();
    catalog.clear();
    exerciseRedirects.clear();
    for (const exercise of window.WorkoutPlan.demoExercises) seed.set(exercise.id, withSearch(exercise));
    for (const [id, exercise] of restored) catalog.set(id, exercise);
    for (const [id, replacement] of catalogRedirects(exercises.redirects, catalog)) exerciseRedirects.set(id, replacement);
    loadRetiredExercises(exercises);
    settingsVersion += 1;
  }

  function clearOfflinePlan() {
    activePlan = emptyPlan();
    setHistory({});
    catalog.clear();
    exerciseRedirects.clear();
    retiredExercises.clear();
    settingsVersion += 1;
  }

  function supportsCatalog(listing) {
    return [1, 2].includes(listing?.schema_version) && Array.isArray(listing.exercises);
  }

  async function loadCatalog() {
    try {
      const response = await fetch("./data/catalog.json", { signal: AbortSignal.timeout?.(12_000) });
      if (!response.ok) throw new Error("Missing catalog.");
      const listing = await response.json();
      if (!supportsCatalog(listing)) throw new Error("Unexpected catalog schema.");
      for (const item of listing.exercises) {
        const exercise = catalogExercise(item);
        if (exercise) catalog.set(exercise.id, withSearch(exercise));
      }
      for (const [id, replacement] of catalogRedirects(listing.redirects, catalog)) exerciseRedirects.set(id, replacement);
      loadRetiredExercises(listing);
      catalogSources = Object.values(listing.sources ?? {});
      catalogState = "loaded";
    } catch {
      catalogState = "unavailable";
    }
  }

  async function loadPlan({ discardDraft = false } = {}) {
    setPlanBusy(true);
    render();
    panel.inert = true;
    try {
      const response = await fetch("./api/routines", {
        cache: "no-store", headers: { [setTargetHeader]: "1" }, signal: AbortSignal.timeout?.(12_000)
      });
      if (!response.ok) throw new Error("Could not load your routines. Try again.");
      activePlan = normalizePlan(await response.json());
      draft = structuredClone(activePlan);
      if (!draft.routines.some((routine) => routine.id === selected)) selected = draft.routines[0]?.id ?? "";
      dirty = false;
      if (discardDraft) clearRoutineRecovery();
      else recovery = readRoutineRecovery();
      planReady = true;
      planChanged();
    } catch (error) {
      planReady = false;
      renderNotice(error.message, true);
    } finally {
      const message = notice.textContent;
      setPlanBusy(false);
      panel.inert = false;
      render();
      if (message) renderNotice(message, true);
    }
  }

  async function initialize(features = {}, scope, swapReviewActions = {}) {
    reviews.enabled = features.routineDrafts === true;
    swapReviews.enabled = features.workoutSwapDrafts === true;
    swapReviews.actions = swapReviewActions;
    recoveryScope = typeof scope === "string" && /^[a-f0-9]{64}$/.test(scope) ? scope : undefined;
    panel = document.getElementById("workout-library");
    if (!panel) return;
    for (const exercise of window.WorkoutPlan.demoExercises) seed.set(exercise.id, withSearch(exercise));
    catalogLoad = loadCatalog().then(() => {
      if (!panel) return;
      if (!busy && !dirty) {
        const focused = document.activeElement;
        render();
        if (focused?.id && !focused.isConnected) {
          document.getElementById(focused.id)?.focus({ preventScroll: true });
        }
      }
      planChanged();
    });
    window.FitnessExerciseRelations?.load();
    await Promise.all([loadPlan(), catalogLoad]);
  }

  function randomId(kind) {
    const entropy = crypto.getRandomValues(new Uint8Array(12));
    return kind + "-" + [...entropy].map((value) => value.toString(16).padStart(2, "0")).join("");
  }

  function edit({ redraw = true, focus } = {}) {
    dirty = true;
    persistRoutineDraft();
    if (redraw) {
      render();
      if (focus) document.getElementById(focus)?.focus();
    } else {
      document.getElementById("library-save-plan").disabled = false;
      renderNotice(routineDraftStatus());
    }
  }

  function routineProblem(routine) {
    if (!validPlanName(routine.name)) {
      return { id: "library-routine-name", message: "Enter a routine name of 1–80 characters." };
    }
    for (const item of routine.exercises) {
      const { exerciseId, progression } = item;
      const targets = [["sets", "sets", 8], ["reps", "reps", 99]];
      if (Object.hasOwn(item, "durationSeconds")) targets.push(["durationSeconds", "duration", maxExerciseDurationSeconds]);
      for (const [field, label, maximum] of targets) {
        if (validRoutineTarget(item[field], maximum)) continue;
        const name = getExercise(exerciseId, draft).name;
        const units = field === "durationSeconds" ? "seconds" : label;
        return { id: `library-routine-${label}-${exerciseId}`, message: `Enter 1–${maximum} whole ${units} for ${name}.` };
      }
      if (Object.hasOwn(item, "restSeconds") && !validRoutineTarget(item.restSeconds, maxExerciseRestSeconds, 0)) {
        const name = getExercise(exerciseId, draft).name;
        return { id: `library-routine-rest-${exerciseId}`, message: `Enter 0–600 whole rest seconds for ${name}.` };
      }
      if (Object.hasOwn(item, "targetResistance")) {
        try { cleanTargetResistance(item.targetResistance, false); } catch (error) {
          const type = item.targetResistance?.resistance === "external-load" ? "weight" : "resistance";
          return { id: `library-planned-${type}-${exerciseId}`,
            related: type === "weight" ? `library-planned-resistance-${exerciseId}` : undefined,
            resistanceTarget: `${routine.id}-${exerciseId}`, message: error.message };
        }
      }
      if (Object.hasOwn(item, "setTargets")) {
        const key = `${routine.id}-${exerciseId}`;
        try { cleanSetTargets(item.setTargets, item.sets, false); } catch (error) {
          if (Array.isArray(item.setTargets) && item.setTargets.some((target) => target?.setNumber > item.sets)) {
            return { id: `library-routine-sets-${exerciseId}`, setTargets: key,
              message: "Remove the out-of-range targets or increase the set count." };
          }
          const fallback = `library-set-targets-${exerciseId}`;
          const id = error.field ? `library-set-target-${error.field}-${exerciseId}-${error.setNumber}` : fallback;
          const related = error.field === "weight" ? `library-set-target-resistance-${exerciseId}-${error.setNumber}` : undefined;
          return { id, fallback, related, setTargets: key, message: error.message };
        }
      }
      if (progression) {
        try { cleanProgression(progression, false); } catch (error) {
          const { minReps, maxReps } = progression;
          const field = !validRoutineTarget(minReps, 99) ? "min" :
            !validRoutineTarget(maxReps, 99, minReps) ? "max" : "load";
          return { id: `library-progression-${field}-${exerciseId}`, fallback: `library-progression-${exerciseId}`,
            related: field === "max" && validRoutineTarget(maxReps, 99) ? `library-progression-min-${exerciseId}` : undefined,
            progression: `${routine.id}-${exerciseId}`, message: error.message };
        }
      }
    }
    if (routine.intervals) {
      for (const [key, title, id, minimum] of routineIntervalFields) {
        if (!validRoutineTarget(routine.intervals[key], 600, minimum)) {
          return { id, message: `${title} must be a whole number from ${minimum} to 600.` };
        }
      }
    }
  }

  function revealRoutineProblem(routine, problem) {
    selected = routine.id;
    if (problem.progression) openProgressions.add(problem.progression);
    if (problem.resistanceTarget) openResistanceTargets.add(problem.resistanceTarget);
    if (problem.setTargets) openSetTargets.add(problem.setTargets);
    persistRoutineDraft();
    render();
    const control = document.getElementById(problem.id) ?? document.getElementById(problem.fallback);
    if (!control) {
      renderNotice(problem.message, true);
      focusLibrary("library-routine-heading");
      return;
    }
    const message = element("p", problem.message, "hint library-error");
    message.id = "library-routine-field-error";
    control.parentElement.after(message);
    const previousDescription = control.getAttribute("aria-describedby");
    const previousInvalid = control.getAttribute("aria-invalid");
    control.setAttribute("aria-invalid", "true");
    control.setAttribute("aria-describedby", previousDescription ? `${previousDescription} ${message.id}` : message.id);
    const related = problem.related ? document.getElementById(problem.related) : null;
    function clearProblem() {
      message.remove();
      for (const [attribute, previous] of [["aria-invalid", previousInvalid], ["aria-describedby", previousDescription]]) {
        if (previous === null) control.removeAttribute(attribute);
        else control.setAttribute(attribute, previous);
      }
      control.removeEventListener("input", clearProblem);
      related?.removeEventListener("input", clearProblem);
      related?.removeEventListener("change", clearProblem);
    }
    control.addEventListener("input", clearProblem);
    related?.addEventListener("input", clearProblem);
    related?.addEventListener("change", clearProblem);
    focusLibrary(control.id);
  }

  async function savePlan() {
    if (!dirty || busy) return;
    for (const routine of draft.routines) {
      const problem = routineProblem(routine);
      if (problem) return revealRoutineProblem(routine, problem);
    }
    const startedInLibrary = panel.contains(document.activeElement);
    let movedFocus = false;
    let savedStatus;
    const trackFocus = (event) => {
      if (event.target !== document.body) movedFocus = true;
    };
    if (startedInLibrary) document.addEventListener("focusin", trackFocus, true);
    setPlanBusy(true);
    panel.inert = true;
    try {
      const response = await fetch("./api/routines", {
        method: "PUT",
        headers: { "Content-Type": "application/json", [setTargetHeader]: "1" },
        body: JSON.stringify(draft),
        signal: AbortSignal.timeout?.(12_000)
      });
      if (response.status === 409) {
        renderNotice("Routines changed on another device. Reload the saved plan when you’re ready to discard this draft.", true);
        return;
      }
      if (!response.ok) {
        const problem = await response.json().catch(() => ({}));
        renderNotice(problem.error || "Could not save your routines. Your draft is still here.", true);
        return;
      }
      activePlan = normalizePlan(await response.json());
      draft = structuredClone(activePlan);
      dirty = false;
      clearRoutineRecovery();
      render();
      renderNotice("Routines saved.");
      savedStatus = notice;
      planChanged();
    } catch {
      renderNotice("Could not reach Fitness Log. Your draft is still here.", true);
    } finally {
      if (startedInLibrary) document.removeEventListener("focusin", trackFocus, true);
      panel.inert = false;
      setPlanBusy(false);
      if (startedInLibrary && !movedFocus && savedStatus?.isConnected && !savedStatus.closest("[hidden]") &&
          document.activeElement === document.body) {
        savedStatus.tabIndex = -1;
        savedStatus.focus();
      }
    }
  }

  function scheduleAvailable() {
    return planReady && (activePlan.routines.length > 0 || Object.keys(activePlan.dateOverrides ?? {}).length > 0);
  }

  function adoptSchedule(next, savedByThisTab) {
    const previous = activePlan;
    next = normalizePlan(next);
    activePlan = next;
    if (!dirty) {
      draft = structuredClone(next);
      if (!draft.routines.some((routine) => routine.id === selected)) selected = draft.routines[0]?.id ?? "";
    } else if (savedByThisTab && draft.revision === previous.revision) {
      const before = previous.dateOverrides ?? {};
      const after = next.dateOverrides ?? {};
      const changes = { ...draft.dateOverrides };
      const routineIds = new Set(draft.routines.map(({ id }) => id));
      for (const date of new Set([...Object.keys(before), ...Object.keys(after)])) {
        if (changes[date] !== before[date] || before[date] === after[date]) continue;
        if (after[date] === null || routineIds.has(after[date])) changes[date] = after[date];
        else delete changes[date];
      }
      draft = { ...draft, revision: next.revision, dateOverrides: changes };
      persistRoutineDraft();
    }
    render();
    planChanged();
  }

  function scheduleEditor(date, opener) {
    if (!scheduleAvailable() || busy || !validScheduleDate(date) || document.getElementById("workout-schedule-dialog")) return;
    const dialog = element("dialog", "", "exercise-preview-dialog workout-schedule-dialog");
    dialog.id = "workout-schedule-dialog";
    dialog.setAttribute("aria-labelledby", "workout-schedule-title");
    const title = element("h2", "Adjust schedule");
    title.id = "workout-schedule-title";
    const header = element("header", "", "exercise-preview-heading");
    const close = button("Close", () => dialog.close());
    header.append(title, close);
    const format = (day) => window.FitnessLog.formatDate(day, { weekday: "short", day: "numeric", month: "short", year: "numeric" });
    const current = element("p", "", "hint");
    const form = element("form", "", "workout-schedule-form");
    const action = element("select");
    action.autofocus = true;
    const destination = element("input");
    destination.type = "date";
    destination.min = "1901-01-01";
    destination.max = "9999-12-31";
    const destinationLabel = label("Move to", destination);
    const replace = element("input");
    replace.type = "checkbox";
    const replaceText = element("span");
    const confirmation = element("label", "", "workout-schedule-confirmation");
    confirmation.append(replace, replaceText);
    const status = element("p", "", "hint library-error");
    status.setAttribute("role", "status");
    const save = element("button", "Save date change", "button primary");
    save.type = "submit";
    const reload = button("Reload saved schedule", () => submit(true));
    reload.hidden = true;
    const actions = element("div", "", "backup-actions");
    actions.append(save, reload);
    form.append(label("Workout for this date", action), destinationLabel, confirmation, actions, status);
    dialog.append(header, current, form);
    let base = activePlan;
    let initial;
    let posting = false;
    let stale = false;

    function update() {
      const moving = action.value === "move";
      destinationLabel.hidden = !moving;
      destination.required = moving;
      const target = moving && validScheduleDate(destination.value) && destination.value !== date;
      const occupied = target ? planned(destination.value, base).routine : null;
      confirmation.hidden = !occupied;
      replaceText.textContent = occupied ? `Replace ${occupied.name} on ${format(destination.value)}` : "";
      close.disabled = action.disabled = destination.disabled = replace.disabled = reload.disabled = posting;
      reload.hidden = !stale;
      save.disabled = posting || stale || action.value === initial ||
        (moving && (!target || (Boolean(occupied) && !replace.checked)));
    }

    function reset() {
      const { routine: scheduled, hasOverride, program, rotation } = planned(date, base);
      const inheritedRotation = hasOverride ? planned(date, { ...base, dateOverrides: {} }).rotation : rotation;
      current.textContent = `${format(date)} · ${scheduled?.name ?? "Rest day"}`;
      const inherited = program ? "Use program schedule" : inheritedRotation ? "Use rotation schedule" : "Use weekly plan";
      const choices = [["weekly", inherited], ["skip", "Skip workout on this date"]];
      if (scheduled && !rotation) choices.push(["move", "Move this workout to another date"]);
      choices.push(...base.routines.map(({ id, name }) => [`routine:${id}`, name]));
      action.replaceChildren(...choices.map(([value, name]) => new Option(name, value)));
      initial = hasOverride ? (scheduled ? `routine:${scheduled.id}` : "skip") : "weekly";
      action.value = initial;
      destination.value = date < destination.max ? window.FitnessLog.shift(date, 1) : "";
      replace.checked = false;
      update();
    }

    async function submit(refresh = false) {
      if (posting || busy || (!refresh && save.disabled)) return;
      posting = true;
      setPlanBusy(true);
      status.textContent = "";
      update();
      try {
        const options = { cache: "no-store", headers: { [setTargetHeader]: "1" }, signal: AbortSignal.timeout?.(12_000) };
        if (!refresh) {
          const dateOverrides = scheduleChange(base, date, action.value, destination.value, replace.checked);
          options.method = "PUT";
          options.headers["Content-Type"] = "application/json";
          options.body = JSON.stringify({ ...base, dateOverrides });
        }
        const response = await fetch("./api/routines", options);
        if (response.status === 409) {
          stale = true;
          throw new Error("The plan changed. Reload the schedule and review this date before saving again.");
        }
        if (!response.ok) {
          const problem = await response.json().catch(() => ({}));
          throw new Error(problem.error || "Could not reach the saved schedule. Try again.");
        }
        base = await response.json();
        adoptSchedule(base, !refresh);
        if (refresh) {
          stale = false;
          reset();
        } else dialog.close();
      } catch (error) {
        status.textContent = error instanceof TypeError || error.name === "TimeoutError"
          ? "Could not reach Fitness Log. Your choice is still here." : error.message;
      } finally {
        posting = false;
        setPlanBusy(false);
        update();
      }
    }

    form.addEventListener("submit", (event) => { event.preventDefault(); submit(); });
    for (const control of [action, destination, replace]) {
      control.addEventListener(control === destination ? "input" : "change", () => {
        if (control !== replace) replace.checked = false;
        update();
      });
    }
    dialog.addEventListener("cancel", (event) => { if (posting) event.preventDefault(); });
    dialog.addEventListener("close", () => {
      dialog.remove();
      opener?.focus({ preventScroll: true });
    }, { once: true });
    reset();
    document.body.append(dialog);
    dialog.showModal();
  }

  function usesReps(exercise) {
    return window.FitnessLog.workoutMeasurements(exercise.trackingType).includes("reps");
  }

  function usesDuration(exercise) {
    return window.FitnessLog.workoutMeasurements(exercise.trackingType).includes("durationSeconds");
  }

  function routineDose(exercise, sets, reps, progression, durationSeconds) {
    if (usesDuration(exercise) && validExerciseDuration(durationSeconds)) {
      return `${sets} × ${window.FitnessLog.formatWorkoutDuration(durationSeconds)}`;
    }
    const target = progression && progression.minReps < progression.maxReps
      ? `${progression.minReps}–${progression.maxReps}` : progression?.minReps ?? reps;
    return usesReps(exercise) ? `${sets} × ${target}${exercise.perSide ? " per side" : ""}`
      : `${sets} set${sets === 1 ? "" : "s"}`;
  }

  function exerciseGroups(exercises) {
    const groups = [];
    for (const [index, exercise] of exercises.entries()) {
      if (exercises[index - 1]?.pairedWithNext) groups.at(-1).push(exercise);
      else groups.push([exercise]);
    }
    return groups;
  }

  function flattenExerciseGroups(groups) {
    return groups.flatMap((group) => group.map(({ pairedWithNext, ...exercise }, index) =>
      index < group.length - 1 ? { ...exercise, pairedWithNext: true } : exercise));
  }

  function moveRoutineExercise(exercises, index, offset) {
    const member = exercises[index];
    const neighbor = exercises[index + offset];
    if (!member || !neighbor) return exercises;
    const groups = exerciseGroups(exercises);
    const memberGroup = groups.findIndex((group) => group.includes(member));
    const neighborGroup = groups.findIndex((group) => group.includes(neighbor));
    if (memberGroup === neighborGroup) {
      const current = groups[memberGroup].indexOf(member);
      const group = groups[memberGroup];
      [group[current], group[current + offset]] = [neighbor, member];
    } else [groups[memberGroup], groups[neighborGroup]] = [groups[neighborGroup], groups[memberGroup]];
    return flattenExerciseGroups(groups);
  }

  function progressionEditor(routine, item, exercise, usesRepetitions) {
    const key = `${routine.id}-${item.exerciseId}`;
    const rule = item.progression;
    const details = element("details", "", "library-progression");
    details.open = openProgressions.has(key);
    const title = element("summary", "Progression");
    details.append(title);
    const enable = element("input");
    enable.type = "checkbox";
    enable.id = `library-progression-${item.exerciseId}`;
    enable.checked = Boolean(rule);
    enable.addEventListener("change", () => {
      if (enable.checked && usesRepetitions) {
        const target = Number.isInteger(item.reps) && item.reps >= 1 && item.reps <= 99 ? item.reps : 8;
        item.progression = { minReps: target, maxReps: Math.min(99, target + 2) };
      } else delete item.progression;
      openProgressions.add(key);
      edit({ focus: enable.id });
    });
    const toggle = element("label", "", "library-progression-toggle");
    toggle.append(enable, element("span", "Suggest targets from previous sets"));
    details.append(toggle);
    details.addEventListener("toggle", () => {
      if (!details.isConnected) return;
      if (details.open) openProgressions.add(key);
      else openProgressions.delete(key);
    });
    details.addEventListener("invalid", () => { details.open = true; }, true);
    if (!rule || !usesRepetitions) return details;

    const fields = element("div", "", "library-progression-fields");
    const minimum = integerInput(rule.minReps, 99);
    const maximum = integerInput(rule.maxReps, 99);
    minimum.id = `library-progression-min-${item.exerciseId}`;
    maximum.id = `library-progression-max-${item.exerciseId}`;
    minimum.setAttribute("aria-label", `Minimum reps for ${exercise.name}`);
    maximum.setAttribute("aria-label", `Maximum reps for ${exercise.name}`);
    const refresh = () => {
      maximum.setCustomValidity(maximum.value !== "" && minimum.validity.valid && minimum.valueAsNumber > maximum.valueAsNumber
        ? "Maximum reps must be at least the minimum." : "");
      const ready = minimum.validity.valid && maximum.validity.valid;
      title.textContent = ready ? `Progression · ${rule.minReps}–${rule.maxReps} reps` : "Progression";
    };
    minimum.addEventListener("input", () => { rule.minReps = minimum.valueAsNumber; refresh(); edit({ redraw: false }); });
    maximum.addEventListener("input", () => { rule.maxReps = maximum.valueAsNumber; refresh(); edit({ redraw: false }); });
    fields.append(label("Minimum reps", minimum), label("Maximum reps", maximum));

    const assisted = exercise.loadMode === "assisted" || /\bassisted\b/i.test(exercise.name);
    if (!assisted) {
      const step = element("input");
      step.id = `library-progression-load-${item.exerciseId}`;
      step.type = "number";
      step.min = step.step = "0.01";
      step.max = "2500";
      step.inputMode = "decimal";
      step.value = rule.loadStep ?? "";
      step.setAttribute("aria-label", `Load increment for ${exercise.name}`);
      const unit = selection([["kg", "kg"], ["lb", "lb"]], rule.loadUnit ?? window.FitnessLog.unit("weight"));
      unit.setAttribute("aria-label", `Load increment unit for ${exercise.name}`);
      const updateLoadStep = () => {
        if (step.value === "") {
          delete rule.loadStep;
          delete rule.loadUnit;
        } else {
          rule.loadStep = step.valueAsNumber;
          rule.loadUnit = unit.value;
        }
        edit({ redraw: false });
      };
      step.addEventListener("input", updateLoadStep);
      unit.addEventListener("change", () => { if (step.value !== "") updateLoadStep(); });
      fields.append(label("Load increment (optional)", step), label("Unit", unit));
    } else if (Object.hasOwn(rule, "loadStep")) {
      details.append(button("Remove saved load increment", () => {
        delete rule.loadStep;
        delete rule.loadUnit;
        edit({ focus: enable.id });
      }));
    }
    details.append(fields);
    refresh();
    return details;
  }

  function plannedResistanceControls({ target, subject, prefix, suffix, empty, change }) {
    const type = selection([["", empty], ...Object.entries(plannedResistanceLabels)], target?.resistance ?? "");
    type.id = `${prefix}-resistance-${suffix}`;
    type.className = "touch-select";
    type.setAttribute("aria-label", `Planned resistance for ${subject}`);
    const load = element("input");
    load.id = `${prefix}-weight-${suffix}`;
    load.type = "number";
    load.inputMode = "decimal";
    load.min = "0";
    load.max = "2500";
    load.step = ".01";
    load.value = target?.load ?? "";
    load.setAttribute("aria-label", `Planned weight for ${subject}`);
    const unit = selection([["kg", "kg"], ["lb", "lb"]], target?.unit ?? window.FitnessLog.unit("weight"));
    unit.id = `${prefix}-unit-${suffix}`;
    unit.setAttribute("aria-label", `Planned weight unit for ${subject}`);
    const loadLabel = label("Weight", load);
    const unitLabel = label("Unit", unit);

    function refresh() {
      const external = type.value === "external-load";
      loadLabel.hidden = unitLabel.hidden = load.disabled = unit.disabled = !external;
      load.required = external;
    }

    function update() {
      const resistance = type.value;
      refresh();
      if (!resistance) change(undefined);
      else if (resistance === "external-load") change({ resistance, load: load.valueAsNumber, unit: unit.value });
      else change({ resistance });
    }

    type.addEventListener("change", update);
    load.addEventListener("input", update);
    unit.addEventListener("change", update);
    refresh();
    return [label("Resistance", type), loadLabel, unitLabel];
  }

  function resistanceTargetEditor(routine, item, exercise) {
    const key = `${routine.id}-${item.exerciseId}`;
    const details = element("details", "", "library-resistance-target");
    details.open = openResistanceTargets.has(key);
    const summary = element("summary");
    const fields = element("div", "", "library-progression-fields");
    function showTarget() {
      const target = targetResistanceLabel(item.targetResistance);
      summary.textContent = target ? `Planned resistance · ${target}` : "Planned resistance";
    }
    fields.append(...plannedResistanceControls({
      target: item.targetResistance, subject: exercise.name, prefix: "library-planned", suffix: item.exerciseId,
      empty: "No target",
      change(target) {
        if (target) item.targetResistance = target;
        else delete item.targetResistance;
        showTarget();
        edit({ redraw: false });
      }
    }));
    details.addEventListener("toggle", () => {
      if (!details.isConnected) return;
      if (details.open) openResistanceTargets.add(key);
      else openResistanceTargets.delete(key);
    });
    details.addEventListener("invalid", () => { details.open = true; }, true);
    details.append(summary, fields);
    showTarget();
    return details;
  }

  function replaceSetTargets(item, targets) {
    if (targets.length) item.setTargets = targets.sort((a, b) => a.setNumber - b.setNumber);
    else delete item.setTargets;
  }

  function perSetTargetEditor(routine, item, exercise, usesRepetitions, tracksDuration) {
    const key = `${routine.id}-${item.exerciseId}`;
    const hasOutOfRange = () => validRoutineTarget(item.sets, 8) &&
      item.setTargets?.some(({ setNumber }) => setNumber > item.sets);
    const details = element("details", "", "library-set-targets");
    details.open = openSetTargets.has(key) || Boolean(hasOutOfRange());
    const summary = element("summary", "Per-set targets");
    summary.id = `library-set-targets-${item.exerciseId}`;
    const hint = element("p", "Empty fields use the exercise defaults.", "hint");
    const progression = element("p", "Progression is paused while this exercise has per-set targets.", "hint");
    const warning = element("p", "", "hint library-error");
    warning.setAttribute("role", "status");
    const removeExcess = button("Remove out-of-range targets", () => {
      replaceSetTargets(item, item.setTargets.filter(({ setNumber }) => setNumber <= item.sets));
      openSetTargets.add(key);
      edit({ focus: summary.id });
    });
    removeExcess.id = `library-set-target-remove-excess-${item.exerciseId}`;
    const rows = element("div", "", "library-set-target-rows");
    details.append(summary, hint, progression, warning, removeExcess, rows);

    function updateProgression() {
      progression.hidden = !(item.progression && item.setTargets?.length);
    }

    function rowFor(setNumber) {
      const target = { setNumber, ...item.setTargets?.find((value) => value.setNumber === setNumber) };
      const row = element("fieldset", "", "library-set-target-row");
      row.dataset.setNumber = String(setNumber);
      const legend = element("legend", `Set ${setNumber}`);
      const fields = element("div", "", "library-progression-fields");
      const suffix = `${item.exerciseId}-${setNumber}`;
      const subject = `set ${setNumber} of ${exercise.name}`;
      const prefix = "library-set-target";
      const clear = button("Clear set targets", () => {
        replaceSetTargets(item, item.setTargets.filter((entry) => entry.setNumber !== setNumber));
        renderRows();
        edit({ redraw: false });
        document.getElementById(`${prefix}-resistance-${suffix}`)?.focus();
      });
      clear.setAttribute("aria-label", `Clear targets for ${subject}`);
      clear.hidden = Object.keys(target).length === 1;
      function update(field, value) {
        if (value === undefined) delete target[field];
        else target[field] = value;
        const remaining = (item.setTargets ?? []).filter((entry) => entry.setNumber !== setNumber);
        const configured = Object.keys(target).length > 1;
        if (configured) remaining.push(target);
        replaceSetTargets(item, remaining);
        clear.hidden = !configured;
        updateProgression();
        edit({ redraw: false });
      }
      for (const [field, controlName, name, maximum, applies] of [
        ["reps", "reps", "Reps", 99, usesRepetitions],
        ["durationSeconds", "duration", "Duration (seconds)", maxExerciseDurationSeconds, tracksDuration]
      ]) {
        if (!applies && !Object.hasOwn(target, field)) continue;
        const input = integerInput(target[field], maximum);
        input.required = false;
        input.inputMode = "numeric";
        input.placeholder = "Default";
        input.id = `${prefix}-${controlName}-${suffix}`;
        input.setAttribute("aria-label", `Target ${name.toLowerCase()} for ${subject}`);
        input.addEventListener("input", () => {
          update(field, input.value === "" && !input.validity.badInput ? undefined : input.valueAsNumber);
        });
        fields.append(label(name, input));
      }
      fields.append(...plannedResistanceControls({
        target: target.targetResistance, subject, prefix, suffix, empty: "Use exercise default",
        change: (value) => update("targetResistance", value)
      }));
      row.append(legend, fields, clear);
      return row;
    }

    function renderRows() {
      const count = validRoutineTarget(item.sets, 8) ? item.sets : 0;
      const excess = count ? (item.setTargets ?? []).filter(({ setNumber }) => setNumber > count) : [];
      removeExcess.hidden = !excess.length;
      if (!count) warning.textContent = "Enter 1–8 sets to edit per-set targets.";
      else if (excess.length) warning.textContent =
        `Targets for ${excess.length === 1 ? "set" : "sets"} ${excess.map(({ setNumber }) => setNumber).join(", ")} are outside the current count.`;
      else warning.textContent = "";
      warning.hidden = !warning.textContent;
      updateProgression();
      rows.replaceChildren(...Array.from({ length: count }, (_, index) => rowFor(index + 1)));
    }

    details.addEventListener("toggle", () => {
      if (!details.isConnected) return;
      if (details.open) {
        openSetTargets.add(key);
        if (!rows.childElementCount) renderRows();
      } else openSetTargets.delete(key);
    });
    details.addEventListener("invalid", () => { details.open = true; }, true);
    if (details.open) renderRows();
    return {
      details,
      countChanged() {
        if (hasOutOfRange()) {
          openSetTargets.add(key);
          details.open = true;
        }
        if (details.open || rows.childElementCount) renderRows();
      }
    };
  }

  function routineIntervalEditor(routine) {
    const settings = routine.intervals;
    const controls = element("fieldset", "", "library-intervals");
    controls.append(element("legend", "Interval timing"));

    const enabled = element("input");
    enabled.id = "library-routine-intervals";
    enabled.type = "checkbox";
    enabled.checked = Boolean(settings);
    enabled.addEventListener("change", () => {
      if (enabled.checked) routine.intervals = { ...defaultRoutineIntervals };
      else delete routine.intervals;
      edit({ focus: enabled.id });
    });
    const toggle = element("label", "", "checkbox-label");
    toggle.append(enabled, element("span", "Use routine interval timing"));
    controls.append(toggle);
    if (!settings) return controls;

    const fields = element("div", "", "library-interval-fields");
    for (const [key, title, id, minimum] of routineIntervalFields) {
      const input = integerInput(settings[key], 600, minimum);
      input.id = id;
      input.inputMode = "numeric";
      input.addEventListener("input", () => {
        settings[key] = input.valueAsNumber;
        edit({ redraw: false });
      });
      fields.append(label(title, input));
    }
    controls.append(fields);
    return controls;
  }

  function routineExerciseIds(routine) {
    return new Set(routine.exercises.map(({ exerciseId }) => getExercise(exerciseId, draft).id));
  }

  function addRoutineExercise(routineId, exerciseId, focus) {
    const routine = draft.routines.find(({ id }) => id === routineId);
    if (busy || selected !== routineId || !routine || routine.exercises.length >= limits.exercises ||
        routineExerciseIds(routine).has(exerciseId)) return;
    if (!seed.has(exerciseId) && !catalog.has(exerciseId) &&
        !draft.customExercises.some(({ id }) => id === exerciseId)) return;
    routine.exercises.push({ exerciseId, sets: 2, reps: 10 });
    edit({ focus: focus ?? (routine.exercises.length === limits.exercises
      ? `library-routine-exercise-${exerciseId}` : "library-routine-add-exercise") });
  }

  function stageSavedWorkoutRoutine({ slot, entry, name, exerciseOrder }) {
    if (!planReady || busy || recovery) throw new Error("Open Library and review your routines before using this workout.");
    if (draft.routines.length >= limits.routines) throw new Error("This plan already contains 200 routines.");

    const saved = Object.entries(entry?.workouts?.[slot] ?? {}).filter(([, sets]) => sets.length);
    const groups = new Map();
    for (const [id, sets] of saved) {
      const exercise = getExercise(id, draft);
      if (!exercise.archived && (id === exercise.id || !groups.has(exercise.id))) {
        groups.set(exercise.id, { exercise, sets });
      }
    }
    if (!groups.size) throw new Error("This workout has no saved exercises available for a new routine.");

    const quick = entry.quickWorkout?.slot === slot ? entry.quickWorkout : null;
    const visibleOrder = quick?.exercises.map(({ exerciseId }) => exerciseId) ?? exerciseOrder;
    const order = new Set([...visibleOrder.map((id) => getExercise(id, draft).id), ...groups.keys()]);
    const exercises = [];
    for (const exerciseId of order) {
      const group = groups.get(exerciseId);
      if (!group) continue;
      const work = group.sets.filter(({ setType }) => setType !== "warm-up");
      const source = work.length ? work : group.sets;
      const reps = source.find(({ reps }) => Number.isInteger(reps) && reps >= 1 && reps <= 99)?.reps ?? 10;
      const duration = usesDuration(group.exercise)
        ? source.find(({ durationSeconds }) => validExerciseDuration(durationSeconds))?.durationSeconds : undefined;
      exercises.push({ exerciseId, sets: source.length, reps, ...(duration !== undefined && { durationSeconds: duration }) });
    }
    selected = randomId("routine");
    draft.routines.push({ id: selected, name, exercises });
    edit();
    return saved.length - exercises.length;
  }

  function unfinishedNewRoutine() {
    const routine = draft.routines.find(({ id }) => id === selected);
    return routine && (!routine.name.trim() || !routine.exercises.length) &&
      !activePlan.routines.some(({ id }) => id === routine.id);
  }

  function canStartNewRoutine() {
    return planReady && (Boolean(recovery) || draft.routines.length < limits.routines || unfinishedNewRoutine());
  }

  function updateWorkoutShortcut() {
    const shortcut = document.getElementById("workouts-new-routine");
    if (shortcut) shortcut.disabled = busy || !canStartNewRoutine();
  }

  function setPlanBusy(value) {
    busy = value;
    updateWorkoutShortcut();
  }

  function focusLibrary(id, scrollTarget = id) {
    document.getElementById(scrollTarget)?.scrollIntoView({ block: "start" });
    document.getElementById(id)?.focus({ preventScroll: true });
  }

  function startNewRoutine() {
    if (busy || !canStartNewRoutine()) return;
    if (recovery) return focusLibrary("routine-plan-recovery-title");
    if (!unfinishedNewRoutine()) {
      selected = randomId("routine");
      draft.routines.push({ id: selected, name: "", exercises: [] });
      edit();
    }
    focusLibrary("library-routine-name", "library-routine-heading");
  }

  function copyRoutine(routine) {
    if (busy || !routine.exercises.length || draft.routines.length >= limits.routines) return;
    const problem = routineProblem(routine);
    if (problem) return revealRoutineProblem(routine, problem);

    const names = new Set(draft.routines.map(({ name }) => name.trim().toLowerCase()));
    const stem = [...routine.name.trim()];
    let name;
    for (let number = 1; ; number += 1) {
      const suffix = number === 1 ? " (copy)" : ` (copy ${number})`;
      name = stem.slice(0, 80 - suffix.length).join("").trimEnd() + suffix;
      if (!names.has(name.toLowerCase())) break;
    }
    const copy = structuredClone(routine);
    copy.id = randomId("routine");
    copy.name = name;
    draft.routines.push(copy);
    selected = copy.id;
    edit();
    focusLibrary("library-routine-name", "library-routine-heading");
  }

  function libraryShortcuts(canCreate) {
    const actions = element("div", "", "library-shortcuts");
    actions.setAttribute("role", "group");
    actions.setAttribute("aria-label", "Library shortcuts");
    const create = button("New routine", startNewRoutine, "button primary");
    create.id = "library-new-routine";
    create.disabled = !canCreate;
    const routines = button("My routines", () => focusLibrary("library-routine-heading"));
    routines.id = "library-open-routines";
    const catalog = button("Exercises", () => focusLibrary("library-catalog-heading"));
    catalog.id = "library-open-exercises";
    actions.append(create, routines, catalog);
    return actions;
  }

  function routineEditor(form) {
    const heading = element("h3", "Routine builder");
    heading.id = "library-routine-heading";
    heading.tabIndex = -1;
    form.append(heading);
    const routine = draft.routines.find((item) => item.id === selected);
    if (draft.routines.length) {
      const selector = selection(draft.routines.map(({ id, name }) => [id, name.trim() || "Untitled routine"]), selected);
      selector.id = "library-routine-select";
      selector.className = "touch-select";
      selector.addEventListener("change", () => {
        selected = selector.value;
        if (dirty) persistRoutineDraft();
        render();
        document.getElementById(selector.id)?.focus();
      });
      const toolbar = element("div", "", "library-toolbar library-routine-toolbar");
      toolbar.append(label("Edit routine", selector));
      form.append(toolbar);
    }
    if (!routine) {
      form.append(element("p", "Create a routine, choose its exercises, then assign it to weekdays.", "hint"));
      return;
    }

    const name = textInput(routine.name, 80, true);
    name.id = "library-routine-name";
    name.placeholder = "e.g. Full-body A";
    name.addEventListener("input", () => {
      routine.name = name.value;
      const current = document.getElementById("library-routine-select")?.selectedOptions[0];
      if (current) current.textContent = routine.name.trim() || "Untitled routine";
      edit({ redraw: false });
    });
    const routineActions = element("div", "", "library-toolbar library-routine-toolbar");
    const addExercise = button("Add exercise", () => window.FitnessQuickExercisePicker.open({
      opener: addExercise,
      title: "Add exercise to routine",
      filters: exercisePickerFilters(),
      search: (text) => quickExerciseSearch(text, routineExerciseIds(routine), draft),
      choose: ({ id }) => addRoutineExercise(routine.id, id)
    }));
    addExercise.id = "library-routine-add-exercise";
    addExercise.setAttribute("aria-haspopup", "dialog");
    addExercise.disabled = !window.FitnessQuickExercisePicker || routine.exercises.length >= limits.exercises;
    const copy = button("Copy routine", () => copyRoutine(routine));
    copy.id = "library-copy-routine";
    copy.disabled = !routine.exercises.length || draft.routines.length >= limits.routines;
    routineActions.append(label("Routine name", name), addExercise, copy, button("Remove routine", () => {
      const partOfRotation = draft.rotation?.routineIds.includes(routine.id);
      const message = partOfRotation ? "Remove this routine and stop its rotation? Saved workout sets will stay in your log."
        : "Remove this routine from your plan? Saved workout sets will stay in your log.";
      if (!window.confirm(message)) return;
      draft.routines = draft.routines.filter((item) => item.id !== routine.id);
      if (partOfRotation) draft.rotation = null;
      for (const day of weekdays) if (draft.schedule[day] === routine.id) delete draft.schedule[day];
      for (const [date, id] of Object.entries(draft.dateOverrides ?? {})) {
        if (id === routine.id) delete draft.dateOverrides[date];
      }
      for (const program of draft.programs) {
        for (const week of program.weeks) {
          for (const day of weekdays) if (week[day] === routine.id) delete week[day];
        }
      }
      selected = draft.routines[0]?.id ?? "";
      edit();
    }));
    form.append(routineActions);

    const list = element("ol", "", "library-routine-list");
    let hasTimedExercise = false;
    const groups = exerciseGroups(routine.exercises);
    const supersets = groups.filter((group) => group.length > 1);
    for (const [index, item] of routine.exercises.entries()) {
      const exercise = getExercise(item.exerciseId, draft);
      const tracksDuration = usesDuration(exercise);
      hasTimedExercise ||= tracksDuration;
      const entry = element("li");
      const title = element("strong", exercise.name);
      title.id = `library-routine-exercise-${item.exerciseId}`;
      title.tabIndex = -1;
      const description = element("div", "", "library-routine-exercise");
      description.append(title);
      const group = groups.find((members) => members.includes(item));
      if (group.length > 1) description.append(element("span", `Superset ${supersets.indexOf(group) + 1}`, "library-superset-name"));
      const next = routine.exercises[index + 1];
      if (next) {
        const pair = element("input");
        pair.type = "checkbox";
        pair.id = `library-pair-${item.exerciseId}`;
        pair.checked = item.pairedWithNext === true;
        pair.setAttribute("aria-label", `Pair ${exercise.name} with ${getExercise(next.exerciseId, draft).name}`);
        pair.addEventListener("change", () => {
          if (pair.checked) item.pairedWithNext = true;
          else delete item.pairedWithNext;
          edit({ focus: pair.id });
        });
        const pairLabel = element("label", "", "library-pair-exercise");
        pairLabel.append(pair, element("span", "Pair with next exercise"));
        description.append(pairLabel);
      }
      const targets = element("div", "", "library-targets");
      const fields = [["sets", "Sets", 8]];
      const usesRepetitions = usesReps(exercise);
      const perSet = perSetTargetEditor(routine, item, exercise, usesRepetitions, tracksDuration);
      if (usesRepetitions || !validRoutineTarget(item.reps, 99)) fields.push(["reps", item.progression ? "Base reps" : "Reps", 99]);
      for (const [key, title, maximum] of fields) {
        const control = integerInput(item[key], maximum);
        control.id = `library-routine-${key}-${item.exerciseId}`;
        control.setAttribute("aria-label", `Target ${key} for ${exercise.name}`);
        control.addEventListener("input", () => {
          item[key] = control.valueAsNumber;
          if (key === "sets") perSet.countChanged();
          edit({ redraw: false });
        });
        targets.append(label(title, control));
      }
      if (tracksDuration || Object.hasOwn(item, "durationSeconds")) {
        const control = integerInput(item.durationSeconds ?? "", maxExerciseDurationSeconds);
        control.id = `library-routine-duration-${item.exerciseId}`;
        control.required = false;
        control.inputMode = "numeric";
        control.placeholder = "Default";
        control.setAttribute("aria-label", `Target duration in seconds for ${exercise.name}`);
        control.addEventListener("input", () => {
          if (control.value === "") delete item.durationSeconds;
          else item.durationSeconds = control.valueAsNumber;
          edit({ redraw: false });
        });
        targets.append(label("Duration (seconds)", control));
      }
      const rest = integerInput(item.restSeconds ?? "", maxExerciseRestSeconds, 0);
      rest.id = `library-routine-rest-${item.exerciseId}`;
      rest.required = false;
      rest.inputMode = "numeric";
      rest.placeholder = "Default";
      rest.setAttribute("aria-label", `Rest in seconds after ${exercise.name}`);
      rest.setAttribute("aria-describedby", "library-exercise-rest-help");
      rest.addEventListener("input", () => {
        if (rest.value === "" && !rest.validity.badInput) delete item.restSeconds;
        else item.restSeconds = rest.valueAsNumber;
        edit({ redraw: false });
      });
      targets.append(label("Rest (s)", rest));
      const actions = element("div", "", "library-ordering");
      for (const [offset, symbol, direction] of [[-1, "↑", "up"], [1, "↓", "down"]]) {
        const move = button(symbol, () => {
          routine.exercises = moveRoutineExercise(routine.exercises, index, offset);
          const newIndex = routine.exercises.findIndex(({ exerciseId }) => exerciseId === item.exerciseId);
          const canContinue = newIndex + offset >= 0 && newIndex + offset < routine.exercises.length;
          const focusDirection = canContinue ? direction : offset < 0 ? "down" : "up";
          edit({ focus: `library-move-${focusDirection}-${item.exerciseId}` });
        });
        move.id = `library-move-${direction}-${item.exerciseId}`;
        move.disabled = index + offset < 0 || index + offset >= routine.exercises.length;
        const wholeSuperset = group.length > 1 && !group.includes(routine.exercises[index + offset]);
        move.setAttribute("aria-label", wholeSuperset ? `Move superset with ${exercise.name} ${direction}`
          : `Move ${exercise.name} ${direction}`);
        actions.append(move);
      }
      const remove = button("Remove", () => {
        routine.exercises = flattenExerciseGroups(groups.map((members) => members.filter((member) => member !== item)));
        edit();
      });
      remove.setAttribute("aria-label", `Remove ${exercise.name} from routine`);
      actions.append(remove);
      entry.append(description, targets, actions, resistanceTargetEditor(routine, item, exercise), perSet.details);
      if (usesRepetitions || item.progression) entry.append(progressionEditor(routine, item, exercise, usesRepetitions));
      list.append(entry);
    }
    if (list.childElementCount) {
      const help = element("p", "Leave rest empty to use the default. Enter 0 to skip rest. For guided supersets, the final exercise in each round sets the rest.", "hint");
      help.id = "library-exercise-rest-help";
      form.append(help, list);
    }
    if (hasTimedExercise || routine.intervals) form.append(routineIntervalEditor(routine));

    const schedule = element("fieldset", "", "library-schedule");
    schedule.append(element("legend", "Days for this routine"));
    for (const day of weekdays) {
      const check = element("input");
      check.type = "checkbox";
      check.id = `library-routine-day-${day}`;
      check.checked = draft.schedule[day] === routine.id;
      const other = draft.routines.find((item) => item.id === draft.schedule[day] && item.id !== routine.id);
      const weekday = day.charAt(0).toUpperCase() + day.slice(1);
      const weekdayLabel = label(other ? `${weekday} · ${other.name || "Untitled routine"}` : weekday, check);
      check.addEventListener("change", () => {
        if (check.checked) draft.schedule[day] = routine.id;
        else delete draft.schedule[day];
        edit({ focus: check.id });
      });
      schedule.append(weekdayLabel);
    }
    form.append(schedule);
  }

  function customExerciseForm(exercise, commit) {
    const form = element("form", "", "library-custom-form");
    const name = textInput(exercise?.name ?? "", 80, true);
    name.autofocus = Boolean(exercise);
    const formEquipment = selection(Object.entries(equipmentGroups), exercise?.equipmentGroup ?? "bodyweight");
    const level = selection(Object.entries(difficultyLevels), exercise?.difficulty ?? "unknown");
    const cue = element("textarea");
    cue.maxLength = 400;
    cue.rows = 2;
    cue.value = exercise?.cue ?? "";
    const submit = element("button", exercise ? "Update exercise" : "Add custom exercise", "button");
    submit.type = "submit";
    submit.disabled = !exercise && draft.customExercises.length >= limits.custom;
    form.append(label("Name", name), label("Equipment group", formEquipment), label("Difficulty", level),
      label("Technique note (optional)", cue));

    const muscleLabels = Object.entries(window.FitnessProgressMuscles?.muscleGroups ?? {})
      .sort(([, first], [, second]) => first.localeCompare(second));
    const chosen = new Set(exercise?.primaryMuscles ?? []);
    if (muscleLabels.length) {
      const details = element("details", "", "library-custom-muscles");
      const summary = element("summary", "Primary muscles (optional)");
      const field = element("fieldset", "", "library-muscle-options");
      field.setAttribute("aria-label", "Primary muscles");
      function updateSummary() {
        summary.textContent = chosen.size ? `Primary muscles · ${chosen.size} selected` : "Primary muscles (optional)";
      }
      for (const [id, title] of muscleLabels) {
        const check = element("input");
        check.type = "checkbox";
        check.checked = chosen.has(id);
        check.addEventListener("change", () => {
          if (check.checked) chosen.add(id);
          else chosen.delete(id);
          updateSummary();
        });
        const option = element("label");
        option.append(check, element("span", title));
        field.append(option);
      }
      updateSummary();
      details.append(summary, field);
      form.append(details);
    }
    form.append(submit);
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const value = name.value.trim();
      if (!value) {
        name.setCustomValidity("Enter a name for your exercise.");
        name.reportValidity();
        return;
      }
      commit({
        id: exercise?.id ?? randomId("custom"), name: value, equipmentGroup: formEquipment.value,
        difficulty: level.value, cue: cue.value.trim(), ...(chosen.size ? { primaryMuscles: [...chosen] } : {})
      });
    });
    name.addEventListener("input", () => name.setCustomValidity(""));
    return form;
  }

  function revealCustomExercise(exercise, focus) {
    query = exercise.name;
    equipment = "";
    difficulty = "";
    movement = "";
    muscle = "";
    availableOnly = false;
    detailedOnly = false;
    writtenOnly = false;
    shown = limits.results;
    edit({ focus });
  }

  function customEditor() {
    const details = element("details", "", "library-custom");
    details.append(element("summary", "Create a custom exercise"), customExerciseForm(null, (exercise) => {
      draft.customExercises.push(exercise);
      revealCustomExercise(exercise, "library-search");
    }));
    return details;
  }

  function editCustomExercise(id, opener) {
    const exercise = draft.customExercises.find((item) => item.id === id);
    if (!exercise || document.getElementById("library-edit-custom-dialog")) return;
    const dialog = element("dialog", "", "exercise-preview-dialog library-exercise-dialog");
    dialog.id = "library-edit-custom-dialog";
    dialog.setAttribute("aria-labelledby", "library-edit-custom-title");
    const title = element("h2", `Edit ${exercise.name}`);
    title.id = "library-edit-custom-title";
    const heading = element("header", "", "exercise-preview-heading");
    heading.append(title, button("Cancel", () => dialog.close()));
    let updated = false;
    dialog.append(heading, customExerciseForm(exercise, (value) => {
      const index = draft.customExercises.findIndex((item) => item.id === id);
      if (index < 0) return;
      updated = true;
      draft.customExercises[index] = value;
      dialog.close();
      revealCustomExercise(value, opener.id);
    }));
    dialog.addEventListener("close", () => {
      dialog.remove();
      if (!updated) (document.getElementById(opener.id) ?? document.getElementById("library-search"))?.focus();
    }, { once: true });
    document.body.append(dialog);
    dialog.showModal();
  }

  function allExercises(plan) {
    return [...seed.values(), ...catalog.values(), ...plan.customExercises.map((exercise) => withSearch({ ...exercise, custom: true }))];
  }

  function searchMatches(exercises, query) {
    const normalized = exerciseSearchPhrase(query);
    if (!normalized) return exercises;
    const words = normalized.split(" ");
    const rank = ({ nameIndex }) => nameIndex === normalized ? 0
      : nameIndex.startsWith(normalized) ? 1 : nameIndex.includes(normalized) ? 2 : 3;
    return exercises.filter(({ search }) => words.every((word) => search.includes(word)))
      .sort((left, right) => rank(left) - rank(right));
  }

  function quickExerciseSearch(query, exclude = new Set(), plan = activePlan) {
    const exercises = allExercises(plan).filter(({ id }) => !exclude.has(id))
      .sort((a, b) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id));
    if (phrase(query)) return searchMatches(exercises, query);
    const byId = new Map(exercises.map((exercise) => [exercise.id, exercise]));
    const recent = Object.keys(trainingHistory).sort().slice(-28).reverse().flatMap((date) =>
      Object.values(trainingHistory[date].workouts ?? {}).flatMap((session) => Object.keys(session))
    );
    const suggestions = new Set([
      ...recent, "floor-push-up", "hip-hinge", "glute-bridge", "chair-sit-to-stand",
      "arms-down-dead-bug", "low-band-row", "double-leg-calf-raise"
    ]);
    return [...[...suggestions].flatMap((id) => byId.has(id) ? [byId.get(id)] : []),
      ...exercises.filter(({ id }) => !suggestions.has(id))];
  }

  function exercisePickerFilters(preparedFavorites) {
    const profiles = window.FitnessEquipmentProfiles;
    const profile = profiles?.currentProfile();
    const availability = profile ? { name: profile.name, includes: (exercise) => profiles.supports(exercise, profile) } : null;
    const saved = Array.isArray(preparedFavorites) ? new Set(preparedFavorites) : favoriteIds;
    return { equipmentGroups, difficultyLevels, availability, detailedDemo: detailedDemoFilter,
      ...(saved && { favorited: ({ id }) => saved.has(id) }) };
  }

  const favoritePath = "./api/exercise-favorites";

  async function acceptFavorites(response) {
    if (!response.ok) throw new Error("Favorites could not be saved or loaded.");
    const { exerciseIds } = await response.json();
    if (!Array.isArray(exerciseIds) || exerciseIds.some((id) => typeof id !== "string" || !/^[a-z][a-z0-9-]{0,47}$/.test(id))) {
      throw new Error("The server returned an invalid favorites list.");
    }
    const next = new Set(exerciseIds);
    if (favoriteIds?.size === next.size && [...next].every((id) => favoriteIds.has(id))) return;
    favoriteIds = next;
    refreshFavoriteCatalog?.();
    refreshFavoriteDetail?.();
  }

  function forgetFavorites() {
    if (!favoriteIds) return;
    favoriteIds = undefined;
    favoritesOnly = false;
    refreshFavoriteCatalog?.();
    refreshFavoriteDetail?.();
  }

  function refreshExerciseFavorites(request) {
    favoriteRequest = request;
    if (savingFavorite || favoriteRead) return;
    favoriteRead = (async () => {
      try {
        await acceptFavorites(await request(favoritePath));
      } catch (error) {
        if (error.status === 401 || error.status === 403) forgetFavorites();
      } finally {
        favoriteRead = undefined;
      }
    })();
  }

  function favoriteAction(exercise) {
    const action = element("div", "", "library-favorite-action");
    const feedback = element("span", "", "hint");
    feedback.setAttribute("role", "status");
    const toggle = button("Favorite", async () => {
      if (!favoriteIds || savingFavorite) return;
      const saved = !favoriteIds.has(exercise.id);
      savingFavorite = true;
      reflect();
      feedback.textContent = "Saving…";
      let refreshAfterFailure = false;
      try {
        await favoriteRead;
        if (!favoriteIds) throw new Error("Favorites are unavailable.");
        const response = await favoriteRequest(favoritePath, { method: "PUT",
          headers: { "Content-Type": "application/json" }, body: JSON.stringify({ exerciseId: exercise.id, saved }) });
        await acceptFavorites(response);
        feedback.textContent = favoriteIds.has(exercise.id) ? "Added to favorites." : "Removed from favorites.";
      } catch (error) {
        if (error.status === 401 || error.status === 403) forgetFavorites();
        else refreshAfterFailure = true;
        feedback.textContent = "Couldn’t confirm the change. Check the Favorite button before trying again.";
      } finally {
        savingFavorite = false;
        refreshFavoriteDetail?.();
        if (refreshAfterFailure) refreshExerciseFavorites(favoriteRequest);
      }
    });
    toggle.setAttribute("aria-label", `Favorite ${exercise.name}`);
    action.append(toggle, feedback);

    function reflect() {
      action.hidden = !favoriteIds || (exercise.custom && !activePlan.customExercises.some(({ id }) => id === exercise.id));
      toggle.setAttribute("aria-pressed", String(Boolean(favoriteIds?.has(exercise.id))));
      toggle.setAttribute("aria-disabled", String(savingFavorite));
    }

    refreshFavoriteDetail = reflect;
    reflect();
    return action;
  }

  function exerciseSwapSearch(source, query, exclude, profile) {
    const measurements = window.FitnessLog.workoutMeasurements(source.trackingType).join(",");
    const candidates = quickExerciseSearch(query, exclude).filter((exercise) =>
      window.FitnessLog.workoutMeasurements(exercise.trackingType).join(",") === measurements);
    if (phrase(query)) return candidates;
    const equipment = window.FitnessEquipmentProfiles;
    const classify = window.FitnessProgressMuscles?.muscleGroup;
    const primary = new Set((source.primaryMuscles ?? []).map((tag) => classify?.(tag) || tag));
    const sameMovement = source.movementPattern && source.movementPattern !== "other" ? source.movementPattern : null;
    const rank = (exercise) => {
      const local = profile && equipment?.supports(exercise, profile);
      const related = exercise.primaryMuscles?.some((tag) => primary.has(classify?.(tag) || tag));
      return (local ? 4 : 0) + (sameMovement && exercise.movementPattern === sameMovement ? 2 : 0) + (related ? 1 : 0);
    };
    candidates.sort((a, b) => rank(b) - rank(a));
    const customIds = new Set(activePlan.customExercises.map(({ id }) => id));
    const relations = !customIds.has(source.id) && window.FitnessExerciseRelations?.forExercise(source.id);
    if (!relations || !Object.values(relations).some(({ length }) => length)) return candidates;

    const byId = new Map(candidates.map((exercise) => [exercise.id, exercise]));
    const curated = [];
    for (const [ids, label] of [[relations.easier, "Easier"], [relations.alternatives, "Alternative"], [relations.harder, "Harder"]]) {
      for (const id of ids) {
        const exercise = byId.get(id);
        if (!exercise || customIds.has(id) || (profile && !equipment?.supports(exercise, profile))) continue;
        curated.push({ ...exercise, swapVariation: label });
        byId.delete(id);
      }
    }
    return [...curated, ...candidates.filter(({ id }) => byId.has(id))];
  }

  function equipmentOptions() {
    const gear = [...catalog.values()].flatMap(({ equipment }) => equipment ?? []);
    return [...new Set(gear)].filter((key) => key !== "bodyweight" && key !== "other").sort();
  }

  function workoutCsvExercises() {
    const choices = new Map();
    for (const { id, name, aliases } of [...catalog.values(), ...seed.values(), ...activePlan.customExercises]) {
      choices.set(id, { id, name, aliases });
    }
    return [...choices.values()];
  }

  function workoutCsvCompatibility() {
    const historicalNames = new Set([...retiredExercises.values()].map(({ name }) => name));
    // These active labels can also describe reviewed historical variants. Keep specific names
    // available for automatic matching, including the separately verified underhand pressdown.
    for (const [retiredId, activeId, useName] of [
      ["oedb-1188", "oedb-1650", true],
      ["oedb-1778", "openbody-bench-press-barbell-incline-0e820dd91a", true],
      ["oedb-803", "openbody-triceps-extension-cable-one-2c0d152f82", false]
    ]) {
      const current = catalog.get(activeId);
      if (!current || !retiredExercises.has(retiredId)) continue;
      if (useName) historicalNames.add(current.name);
      for (const alias of current.aliases ?? []) historicalNames.add(alias);
    }
    return { redirects: new Map(exerciseRedirects), historicalNames: [...historicalNames] };
  }

  function sourceLink(title, value) {
    const link = element("a", title);
    if (value === "./data/CATALOG-LICENSES.txt") {
      link.href = value;
      return link;
    }
    try {
      const url = new URL(value);
      if (url.protocol === "https:") link.href = url.href;
    } catch {
      // Keep attribution readable if an installed catalog has an invalid URL.
    }
    return link;
  }

  function catalogCredits() {
    if (catalogState === "loading") return element("p", "Loading the full exercise collection…", "hint");
    if (catalogState === "unavailable") {
      return element("p", "The full exercise collection could not load. Built-in and custom exercises are still available.", "hint");
    }
    const credits = element("p", "Exercise data from ", "hint library-credits");
    for (const [index, source] of catalogSources.entries()) {
      if (index) credits.append(" · ");
      credits.append(
        sourceLink(source.name || "Catalog source", source.attribution || source.url),
        " · ",
        sourceLink(source.license || "License", source.license_url)
      );
    }
    const notices = element("a", "Catalog license notices");
    notices.href = "./data/CATALOG-LICENSES.txt";
    credits.append(". Fitness Log normalizes the source data for search and filtering. ", notices);
    return credits;
  }

  function exerciseVariations(exercise, openVariation) {
    const related = window.FitnessExerciseRelations?.forExercise(exercise.id);
    if (!related) return null;
    const groups = [["easier", "Easier"], ["harder", "Harder"], ["alternatives", "Alternatives"]]
      .map(([key, label]) => ({
        key, label, entries: related[key].map((id) => seed.get(id) ?? catalog.get(id)).filter(Boolean)
      }))
      .filter(({ entries }) => entries.length);
    if (!groups.length) return null;
    const section = element("section", "", "library-exercise-variations");
    const heading = element("h3", "Exercise variations");
    heading.id = "library-exercise-variations-title";
    section.setAttribute("aria-labelledby", heading.id);
    section.append(heading);
    for (const { key, label, entries } of groups) {
      const list = element("ul");
      for (const entry of entries) {
        const item = element("li");
        const control = button(entry.name, () => openVariation(entry, control), "button");
        control.id = `library-variation-${key}-${entry.id}`;
        item.append(control);
        list.append(item);
      }
      section.append(element("h4", label), list);
    }
    return section;
  }

  function exerciseDetailBody(exercise, body, openVariation) {
    const facts = element("dl", "", "library-exercise-facts");
    for (const [label, value] of exerciseDetails(exercise)) {
      facts.append(element("dt", label), element("dd", value));
    }
    body.append(facts);
    if (formDemoLabel(exercise)) {
      body.append(window.WorkoutPlan.renderDemo(exercise));
    } else {
      const guide = window.WorkoutPlan?.renderFormGuide?.(exercise);
      if (guide) {
        body.append(guide);
      } else {
        if (exercise.cue) body.append(element("p", exercise.cue, "hint library-exercise-note"));
        body.append(element("p", "Demo unavailable.", "hint"));
      }
    }
    const variationMount = element("div");
    body.append(variationMount);
    function renderVariations() {
      const variations = exerciseVariations(exercise, openVariation);
      if (variations) variationMount.append(variations);
    }
    const relations = window.FitnessExerciseRelations;
    if (relations?.exerciseIds.length && catalogState !== "loading") renderVariations();
    else if (relations) Promise.all([catalogLoad, relations.load()]).then(([, loaded]) => {
      if (loaded && variationMount.isConnected) renderVariations();
    });
    if (exercise.source?.url) {
      const local = exercise.source.url === "./data/CATALOG-LICENSES.txt";
      const link = sourceLink(local ? "Catalog license notices" : "Exercise source", exercise.source.url);
      if (link.hasAttribute("href")) {
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        const source = element("p", "", "hint library-exercise-source");
        source.append(link);
        if (typeof exercise.source.license === "string") source.append(" · " + exercise.source.license);
        body.append(source);
      }
    }
    const attribution = exercise.additionalAttribution;
    if (attribution?.scope === "english_exercise_record" && Array.isArray(attribution.contributors)) {
      const link = sourceLink(attribution.publisher, attribution.url);
      if (link.hasAttribute("href")) {
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        const license = sourceLink(attribution.license, attribution.license_url);
        license.target = "_blank";
        license.rel = "noopener noreferrer";
        const credit = element("p", "English source credit · ", "hint library-exercise-source");
        credit.append(link, ` · ${attribution.contributors.join(", ")} · `, license);
        body.append(credit);
      }
    }
    const evidence = exercise.difficultyEvidence;
    if (evidence?.publisher && evidence.url) {
      const link = sourceLink(evidence.publisher, evidence.url);
      if (link.hasAttribute("href")) {
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        const editorial = evidence.basis === "specialist-skill" || evidence.basis === "documented-demands";
        const label = editorial ? "Fitness Log difficulty assessment · " : "Difficulty reference · ";
        const source = element("p", label, "hint library-exercise-source");
        source.append(link);
        if (typeof evidence.note === "string") source.append(". " + evidence.note);
        body.append(source);
      }
    }
  }

  function showExerciseDetails(exercise, opener) {
    if (document.getElementById("library-exercise-dialog")) return;
    const dialog = element("dialog", "", "exercise-preview-dialog library-exercise-dialog");
    dialog.id = "library-exercise-dialog";
    dialog.setAttribute("aria-labelledby", "library-exercise-dialog-title");
    const header = element("header", "", "exercise-preview-heading");
    const title = element("h2");
    title.id = "library-exercise-dialog-title";
    title.tabIndex = -1;
    const navigation = element("div", "", "library-exercise-navigation");
    const back = button("Back", goBack);
    const close = button("Close", dismiss);
    close.autofocus = true;
    navigation.append(back, close);
    header.append(title, navigation);
    const body = element("div");
    dialog.append(header, body);
    const history = [];
    let activeExercise;

    function render(exercise) {
      window.WorkoutPlan.disposeDemos(body);
      body.replaceChildren();
      activeExercise = exercise;
      title.textContent = exercise.name;
      const previous = history.at(-1);
      back.hidden = !previous;
      if (previous) back.setAttribute("aria-label", `Back to ${previous.exercise.name}`);
      body.append(favoriteAction(exercise));
      exerciseDetailBody(exercise, body, openVariation);
    }

    function openVariation(exercise, control) {
      history.push({ exercise: activeExercise, focusId: control.id, scroll: dialog.scrollTop });
      render(exercise);
      dialog.scrollTop = 0;
      title.focus({ preventScroll: true });
    }

    function goBack() {
      const previous = history.pop();
      if (!previous) return;
      render(previous.exercise);
      dialog.scrollTop = previous.scroll;
      (document.getElementById(previous.focusId) ?? title).focus({ preventScroll: true });
    }

    function cleanup() {
      refreshFavoriteDetail = undefined;
      window.WorkoutPlan.disposeDemos(dialog);
      dialog.remove();
      const restore = opener.isConnected ? opener : document.getElementById(opener.id);
      (restore ?? document.getElementById("library-search"))?.focus({ preventScroll: true });
    }

    function dismiss() {
      if (typeof dialog.close === "function") dialog.close();
      else cleanup();
    }

    dialog.addEventListener("close", cleanup, { once: true });
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      dismiss();
    });
    render(exercise);
    document.body.append(dialog);
    if (typeof dialog.showModal === "function") dialog.showModal();
    else {
      dialog.open = true;
      close.focus();
      dialog.addEventListener("keydown", (event) => {
        if (event.key === "Escape") dismiss();
      });
    }
  }

  function catalogPanel({ readOnly = false } = {}) {
    const block = element("section", "", "library-catalog");
    const heading = element("h3", "Exercises");
    heading.id = "library-catalog-heading";
    heading.tabIndex = -1;
    block.setAttribute("aria-labelledby", heading.id);
    block.append(heading);
    const exercises = allExercises(draft).sort((a, b) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id));
    const movements = new Set(exercises.map(({ movementBin }) => movementBin));
    const muscles = new Set(exercises.flatMap(({ primaryGroups }) => primaryGroups));
    const movementNames = [...movements].filter((value) => value !== unclassified).map((value) => [value,
      value === "horizontal_pull" ? "Horizontal pull / row" : metadataLabels([value])
    ]).sort(([, first], [, second]) => first.localeCompare(second));
    if (movements.has(unclassified)) movementNames.push([unclassified, "Unclassified movement"]);
    const muscleNames = Object.entries(window.FitnessProgressMuscles?.muscleGroups ?? {})
      .filter(([id]) => muscles.has(id)).sort(([, first], [, second]) => first.localeCompare(second));
    if (exercises.some(({ primaryGroups }) => !primaryGroups.length)) muscleNames.push([unclassified, "Unclassified muscle"]);
    if (movement && !movements.has(movement)) movement = "";
    if (muscle && !muscleNames.some(([id]) => id === muscle)) muscle = "";
    const search = textInput(query, 100);
    search.type = "search";
    search.id = "library-search";
    search.placeholder = "e.g. pull-up, dumbbell, glutes";
    const group = selection([["", "All equipment"], ...Object.entries(equipmentGroups)], equipment);
    group.id = "library-filter-equipment";
    const level = selection([["", "Any difficulty"], ...Object.entries(difficultyLevels)], difficulty);
    level.id = "library-filter-difficulty";
    const pattern = selection([["", "Any movement"], ...movementNames], movement);
    pattern.id = "library-filter-movement";
    const primary = selection([["", "Any muscle"], ...muscleNames], muscle);
    primary.id = "library-filter-muscle";
    const toolbar = element("div", "", "library-filters");
    toolbar.append(label("Search exercises", search), label("Equipment", group), label("Difficulty", level),
      label("Movement", pattern), label("Primary muscle", primary));
    block.append(toolbar);
    const filterActions = element("div", "", "library-filter-actions");
    const available = element("input");
    available.type = "checkbox";
    available.id = "library-filter-available";
    const availability = element("label", "", "checkbox-label");
    const availabilityName = element("span");
    availability.append(available, availabilityName);
    const detailed = element("input");
    detailed.type = "checkbox";
    detailed.id = "library-filter-detailed";
    detailed.checked = detailedOnly;
    const detailedFilter = element("label", "", "checkbox-label");
    detailedFilter.append(detailed, element("span", detailedDemoFilter.label));
    detailedFilter.hidden = !exercises.some(detailedDemoFilter.includes);
    const written = element("input");
    written.type = "checkbox";
    written.id = "library-filter-written";
    written.checked = writtenOnly;
    const writtenFilter = element("label", "", "checkbox-label");
    writtenFilter.append(written, element("span", "Written guides only"));
    writtenFilter.hidden = !exercises.some(hasWrittenGuide);
    const favorites = element("input");
    favorites.type = "checkbox";
    favorites.id = "library-filter-favorites";
    const favoritesFilter = element("label", "", "checkbox-label");
    favoritesFilter.append(favorites, element("span", "Favorites only"));
    const clear = button("Clear filters", () => {
      equipment = difficulty = movement = muscle = "";
      group.value = level.value = pattern.value = primary.value = "";
      availableOnly = available.checked = false;
      detailedOnly = detailed.checked = false;
      writtenOnly = written.checked = false;
      favoritesOnly = favorites.checked = false;
      resetResults();
      group.focus({ preventScroll: true });
    });
    filterActions.append(favoritesFilter, availability, detailedFilter, writtenFilter, clear);
    block.append(filterActions);
    const count = element("p", "", "hint library-result-count");
    count.setAttribute("aria-live", "polite");
    const list = element("ul", "", "library-exercises");
    const showMore = button("Show more exercises", () => {
      shown += limits.results;
      renderResults();
    });
    const routine = draft.routines.find((item) => item.id === selected);
    const added = routine ? routineExerciseIds(routine) : new Set();
    const equipmentProfiles = window.FitnessEquipmentProfiles;
    let profile = equipmentProfiles?.currentProfile();

    function renderResults() {
      const eligible = exercises.filter((exercise) => (!equipment || exercise.equipmentGroup === equipment) &&
        (!difficulty || exercise.difficulty === difficulty) && (!movement || exercise.movementBin === movement) &&
        (!muscle || (muscle === unclassified ? !exercise.primaryGroups.length : exercise.primaryGroups.includes(muscle))) &&
        (!detailedOnly || detailedDemoFilter.includes(exercise)) &&
        (!writtenOnly || hasWrittenGuide(exercise)) &&
        (!favoritesOnly || favoriteIds?.has(exercise.id)) &&
        (!availableOnly || equipmentProfiles.supports(exercise, profile)));
      const matches = searchMatches(eligible, query);
      count.textContent = matches.length ? `Showing ${Math.min(matches.length, shown)} of ${matches.length} exercises.`
        : favoritesOnly ? "No favorite exercises match." : "No matching exercises.";
      list.replaceChildren();
      for (const exercise of matches.slice(0, shown)) {
        const entry = element("li");
        const description = element("div");
        const metadata = [equipmentGroups[exercise.equipmentGroup], difficultyLevels[exercise.difficulty],
          formDemoLabel(exercise), hasWrittenGuide(exercise) ? "Written guide" : ""];
        description.append(element("strong", exercise.name), element("span", metadata.filter(Boolean).join(" · "), "hint"));
        const controls = element("div", "", "library-exercise-actions");
        const details = button("Details", () => showExerciseDetails(exercise, details));
        details.id = `library-details-${exercise.id}`;
        details.setAttribute("aria-label", `View ${exercise.name} details`);
        details.setAttribute("aria-haspopup", "dialog");
        const alreadyAdded = added.has(exercise.id);
        const add = button(alreadyAdded ? "Added" : "Add",
          () => addRoutineExercise(routine?.id, exercise.id, details.id));
        add.id = `library-add-${exercise.id}`;
        add.setAttribute("aria-label", `Add ${exercise.name} to selected routine`);
        add.disabled = readOnly || !routine || alreadyAdded || routine.exercises.length >= limits.exercises;
        controls.append(details, add);
        if (!readOnly && exercise.custom) {
          const editExercise = button("Edit", () => editCustomExercise(exercise.id, editExercise));
          editExercise.id = `library-edit-${exercise.id}`;
          editExercise.setAttribute("aria-label", `Edit ${exercise.name}`);
          editExercise.setAttribute("aria-haspopup", "dialog");
          controls.append(editExercise);
        }
        entry.append(description, controls);
        list.append(entry);
      }
      showMore.hidden = matches.length <= shown;
      clear.hidden = !(equipment || difficulty || movement || muscle || availableOnly || detailedOnly || writtenOnly || favoritesOnly);
      filterActions.hidden = clear.hidden && availability.hidden && detailedFilter.hidden && writtenFilter.hidden && favoritesFilter.hidden;
    }

    function resetResults() {
      shown = limits.results;
      renderResults();
    }

    function applyProfile() {
      if (!profile) availableOnly = false;
      available.checked = availableOnly;
      availability.hidden = !profile;
      availabilityName.textContent = profile ? `Available at ${profile.name}` : "";
    }

    refreshAvailability = () => {
      if (!block.isConnected) return;
      profile = equipmentProfiles?.currentProfile();
      applyProfile();
      resetResults();
    };
    function showFavoritesFilter() {
      favoritesFilter.hidden = !favoriteIds;
      favorites.checked = favoritesOnly;
    }
    refreshFavoriteCatalog = () => {
      if (!block.isConnected) return;
      const hadFavoritesFilter = favorites.checked;
      showFavoritesFilter();
      if (hadFavoritesFilter || favoritesOnly || filterActions.hidden) {
        const focusId = list.contains(document.activeElement) ? document.activeElement.id : undefined;
        renderResults();
        if (focusId) (document.getElementById(focusId) ?? search).focus({ preventScroll: true });
      }
    };
    search.addEventListener("input", () => { query = search.value; resetResults(); });
    group.addEventListener("change", () => { equipment = group.value; resetResults(); });
    level.addEventListener("change", () => { difficulty = level.value; resetResults(); });
    pattern.addEventListener("change", () => { movement = pattern.value; resetResults(); });
    primary.addEventListener("change", () => { muscle = primary.value; resetResults(); });
    available.addEventListener("change", () => { availableOnly = Boolean(profile) && available.checked; resetResults(); });
    detailed.addEventListener("change", () => { detailedOnly = detailed.checked; resetResults(); });
    written.addEventListener("change", () => { writtenOnly = written.checked; resetResults(); });
    favorites.addEventListener("change", () => { favoritesOnly = favorites.checked; resetResults(); });
    applyProfile();
    showFavoritesFilter();
    renderResults();
    block.append(count, list, showMore, catalogCredits());
    if (!readOnly) block.append(customEditor());
    return block;
  }

  function downloadPlan(plan, label = transferFormat) {
    const blob = new Blob([makePlanExport(plan)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = element("a");
    link.href = url;
    link.download = `${label}-${window.FitnessLog.today()}.json`;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function updatePlanImportFeedback(status = document.getElementById("library-import-plan-status")) {
    if (!status) return;
    status.hidden = !importFeedback;
    status.textContent = importFeedback?.text ?? "";
    status.classList.toggle("library-error", Boolean(importFeedback?.error));
  }

  async function previewPlanFile(event) {
    const { currentTarget } = event;
    const file = currentTarget.files[0];
    currentTarget.value = "";
    if (!file) return;
    const sequence = ++importSequence;
    importedPlan = undefined;
    document.getElementById("library-import-plan-review")?.remove();
    importFeedback = { text: "Reading routine plan…" };
    updatePlanImportFeedback();
    try {
      if (file.size > transferBytes) throw new Error("Routine plan files must be 16 MiB or smaller.");
      const text = await file.text();
      if (sequence !== importSequence) return;
      importedPlan = parsePlanImport(text);
      importFeedback = undefined;
      render();
      document.getElementById("library-import-plan-preview")?.focus({ preventScroll: true });
    } catch (error) {
      if (sequence !== importSequence) return;
      importFeedback = { text: error.message, error: true };
      updatePlanImportFeedback();
    }
  }

  function draftPreview() {
    const plan = importedPlan;
    const { routines, schedule, dateOverrides, programs, rotation, customExercises } = plan;
    const preview = element("section", "", "secondary");
    preview.id = "library-import-plan-review";
    const title = element("h4", "Imported routine plan");
    title.id = "library-import-plan-preview";
    title.tabIndex = -1;
    const parts = [[routines.length, "routine"], [Object.keys(schedule).length, "scheduled day"],
      [Object.keys(dateOverrides).length, "date change"], [programs.length, "training program"],
      [customExercises.length, "custom exercise"]];
    if (rotation) parts.push([1, "training rotation"]);
    const counts = parts.map(([size, noun]) => `${size} ${noun}${size === 1 ? "" : "s"}`).join(" · ");
    preview.append(title, element("p", counts, "hint"));
    if (routines.length) {
      const names = element("ul");
      for (const { id, name, exercises, intervals } of routines.slice(0, 8)) {
        const days = weekdays.filter((day) => schedule[day] === id).map((day) => day.slice(0, 3));
        const overrides = exercises.reduce((count, item) => count + (item.setTargets?.length ?? 0), 0);
        const values = [name, `${exercises.length} exercise${exercises.length === 1 ? "" : "s"}`,
          overrides && `${overrides} per-set target${overrides === 1 ? "" : "s"}`,
          intervals && intervalTimingText(intervals), days.join(", ")].filter(Boolean);
        names.append(element("li", values.join(" · ")));
      }
      if (routines.length > 8) names.append(element("li", `${routines.length - 8} more routines`));
      preview.append(names);
    }
    preview.append(element("p", dirty
      ? "Use this import to replace the open draft. Save the draft to make the new plan active."
      : "Save the draft after reviewing it to make the new plan active.", "hint"));
    const actions = element("div", "", "backup-actions");
    const use = button(dirty ? "Replace open draft" : "Use as draft", () => {
      if (importedPlan !== plan) return;
      draft = { ...plan, revision: activePlan.revision };
      importedPlan = undefined;
      selected = draft.routines[0]?.id ?? "";
      edit();
      renderNotice("Imported plan ready to review and save.");
      document.getElementById("library-save-plan")?.focus({ preventScroll: true });
    }, "button");
    const cancel = button("Cancel import", () => {
      if (importedPlan !== plan) return;
      importedPlan = undefined;
      render();
      document.getElementById("library-transfer-summary")?.focus({ preventScroll: true });
    });
    actions.append(use, cancel);
    preview.append(actions);
    return preview;
  }

  function transferControls() {
    const container = element("details", "", "library-custom");
    container.open = Boolean(importedPlan || importFeedback);
    const summary = element("summary", "Import or export a routine plan");
    summary.id = "library-transfer-summary";
    container.append(summary);
    const actions = element("div", "", "backup-actions");
    const file = element("input");
    file.type = "file";
    file.accept = ".json,application/json";
    file.hidden = true;
    file.addEventListener("change", previewPlanFile);
    const open = button("Choose plan file", () => file.click());
    actions.append(button("Export saved plan", () => downloadPlan(activePlan)), open, file);
    const status = element("p", "", "hint");
    status.id = "library-import-plan-status";
    status.setAttribute("role", "status");
    updatePlanImportFeedback(status);
    container.append(actions, status);
    if (importedPlan) container.append(draftPreview());
    return container;
  }

  function reviewMessage(message, error = false, state = reviews) {
    state.message = message;
    state.error = error;
    renderDraftReviews();
  }

  function intervalTimingText({ workSeconds, restSeconds }) {
    return `${workSeconds}s work / ${restSeconds}s rest`;
  }

  function showSetTargetReview(parent, targets) {
    if (!targets?.length) return;
    const list = element("ul", "", "library-set-target-review");
    for (const { setNumber, reps, durationSeconds, targetResistance } of targets) {
      const values = [
        validRoutineTarget(reps, 99) && `${reps} reps`,
        validExerciseDuration(durationSeconds) && window.FitnessLog.formatWorkoutDuration(durationSeconds),
        targetResistanceLabel(targetResistance)
      ].filter(Boolean);
      if ((reps !== undefined && !validRoutineTarget(reps, 99)) ||
          (durationSeconds !== undefined && !validExerciseDuration(durationSeconds)) ||
          (targetResistance !== undefined && !targetResistanceLabel(targetResistance))) {
        values.push("Incomplete target");
      }
      list.append(element("li", [`Set ${setNumber}`, ...values].join(" · ")));
    }
    parent.append(list);
  }

  function showRoutineProposal(parent, title, routine) {
    const group = element("section", "", "secondary");
    group.append(element("h4", title), element("p", routine.name));
    if (routine.intervals) group.append(element("p", `Intervals · ${intervalTimingText(routine.intervals)}`, "hint"));
    const ordered = element("ol");
    for (const { exerciseId, sets, reps, durationSeconds, restSeconds, pairedWithNext, progression,
      targetResistance, setTargets } of routine.exercises) {
      const exercise = getExercise(exerciseId);
      const pair = pairedWithNext ? " · Pair with next exercise" : "";
      const step = progression?.loadStep ? `, add ${progression.loadStep} ${progression.loadUnit} at the top` : "";
      const range = progression ? ` · Progression${setTargets?.length ? " paused" : ""} ${progression.minReps}–${progression.maxReps} reps${step}` : "";
      const savedDuration = !usesDuration(exercise) && validExerciseDuration(durationSeconds)
        ? ` · Stored duration ${window.FitnessLog.formatWorkoutDuration(durationSeconds)}` : "";
      const dose = routineDose(exercise, sets, reps, undefined, durationSeconds);
      const rest = restSeconds === undefined ? "" : restSeconds === 0 ? " · Skip rest" : ` · Rest ${restSeconds}s`;
      const target = targetResistanceLabel(targetResistance);
      const entry = element("li", `${exercise.name} · ${dose}${target ? ` · ${target}` : ""}${savedDuration}${rest}${pair}${range}`);
      showSetTargetReview(entry, setTargets);
      ordered.append(entry);
    }
    group.append(ordered);
    parent.append(group);
  }

  function showScheduleProposal(parent, { scheduleChange, routine }, pending) {
    const { date, before } = scheduleChange;
    const labels = { override: "One-off schedule change", program: "Training program", rotation: "Workout rotation", weekly: "Weekly plan" };
    const group = element("section", "", "secondary");
    group.append(
      element("h4", "Proposed calendar assignment"),
      element("p", window.FitnessLog.formatDate(date, { weekday: "short", day: "numeric", month: "short", year: "numeric" })),
      element("p", `${pending ? "Current" : "Previously scheduled"} · ${before.name ?? "Rest day"} · ${labels[before.source]}`),
      element("p", `Proposed · ${routine.name}`)
    );
    if (pending && before.routineId && before.routineId !== routine.id) {
      group.append(element("p", "Approval replaces the workout scheduled for this date.", "hint"));
    }
    parent.append(group);
  }

  async function loadDraftReviews({ more = false, keepMessage = false } = {}) {
    if (reviews.loading || !reviews.enabled) return;
    if (!keepMessage) reviewMessage("");
    const offset = more ? reviews.nextOffset : 0;
    if (offset === null) return;
    reviews.loading = true;
    renderDraftReviews();
    try {
      const response = await fetch(`./api/routine-drafts?offset=${offset}&limit=20`, {
        cache: "no-store", signal: AbortSignal.timeout?.(12_000)
      });
      if (!response.ok) throw new Error("Could not load routine proposals. Try refreshing the list.");
      const envelope = await response.json();
      if (!Array.isArray(envelope.items) || !Number.isInteger(envelope.revision)) {
        throw new Error("The server returned an invalid list of routine proposals.");
      }
      const deduplicated = new Map((more ? reviews.items : []).map((item) => [item.id, item]));
      for (const item of envelope.items) deduplicated.set(item.id, item);
      reviews.items = Array.from(deduplicated.values());
      reviews.revision = envelope.revision;
      reviews.nextOffset = Number.isInteger(envelope.nextOffset) &&
        envelope.nextOffset > offset && envelope.nextOffset <= 99 ? envelope.nextOffset : null;
      reviews.resolved = true;
    } catch (error) {
      reviewMessage(error.message, true);
    } finally {
      reviews.loading = false;
      renderDraftReviews();
    }
  }

  async function loadDraftReviewTarget({ keepMessage = false, focus = false } = {}) {
    const target = reviews.target;
    if (!target || target.loading) return;
    if (!keepMessage) reviewMessage("", false, target);
    target.loading = true;
    renderDraftReviews();
    try {
      const response = await fetch(`./api/routine-drafts/${target.id}`, {
        cache: "no-store", signal: AbortSignal.timeout?.(12_000)
      });
      if (response.status === 404) throw new Error("This routine proposal could not be found.");
      if (!response.ok) throw new Error("Could not load this routine proposal. Try refreshing it.");
      const { revision, item } = await response.json();
      if (item?.id !== target.id || !Number.isSafeInteger(revision) ||
          !["pending", "applied", "dismissed"].includes(item.status)) {
        throw new Error("The server returned an invalid routine proposal.");
      }
      target.item = item;
      target.revision = revision;
    } catch (error) {
      target.item = null;
      reviewMessage(error.message, true, target);
    } finally {
      target.loading = false;
      if (reviews.target === target) {
        renderDraftReviews();
        if (focus) focusDraftReviewTarget();
      }
    }
  }

  async function resolveDraftReview(item, action) {
    const target = reviews.target;
    if (busy || (target ?? reviews).loading || !/^[0-9a-f]{32}$/.test(item.id)) return;
    const state = target ?? reviews;
    const apply = action === "apply";
    if (apply && (dirty || recovery || importedPlan)) {
      reviewMessage("Save or clear your open manual draft before applying a proposal.", true, state);
      renderDraftReviews();
      return;
    }
    setPlanBusy(true);
    panel.inert = true;
    let restoreFocus = false;
    try {
      const response = await fetch(`./api/routine-drafts/${item.id}/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...(apply && { [setTargetHeader]: "1" }) },
        body: JSON.stringify(apply ? { revision: item.baseRevision } : {}),
        signal: AbortSignal.timeout?.(12_000)
      });
      if (response.status === 409) {
        if (reviews.target === target) {
          reviewMessage("The proposal or saved plan changed. The review has been refreshed.", true, state);
          if (target) await loadDraftReviewTarget({ keepMessage: true });
          else await loadDraftReviews({ keepMessage: true });
          restoreFocus = true;
        }
        return;
      }
      if (!response.ok) {
        throw new Error(apply ? "Could not apply this proposal. Try again."
          : "Could not dismiss this proposal. Try again.");
      }
      const result = await response.json();
      reviews.items = reviews.items.filter(({ id }) => id !== item.id);
      reviews.expanded.delete(item.id);
      if (target) {
        target.item = result.draft;
        reviews.resolved = false;
      }
      if (apply) {
        activePlan = normalizePlan(result.plan);
        draft = structuredClone(activePlan);
        selected = result.draft.routine.id;
        reviews.revision = activePlan.revision;
        if (target) target.revision = activePlan.revision;
        render();
        planChanged();
      }
      const applied = item.scheduleChange ? "Routine and date applied." : "Routine proposal applied.";
      reviewMessage(apply ? applied : "Routine proposal dismissed.", false, state);
      if (reviews.target === target) {
        if (target) renderDraftReviews();
        else await loadDraftReviews({ keepMessage: true });
      }
      restoreFocus = true;
    } catch (error) {
      reviewMessage(error.message || "Could not finish reviewing this proposal.", true, state);
      if (reviews.target === target) renderDraftReviews();
    } finally {
      panel.inert = false;
      setPlanBusy(false);
      if (restoreFocus && reviews.target === target) {
        if (target) focusDraftReviewTarget();
        else document.getElementById("routine-drafts-summary")?.focus({ preventScroll: true });
      }
    }
  }

  function draftReviewStatus(state, loading) {
    const status = element("p", state.loading && !state.message ? loading : state.message,
      state.error ? "hint library-error" : "hint");
    status.setAttribute("role", "status");
    return status;
  }

  function draftReviewCard(item, state, focused = false) {
    const card = element("details", "", "library-custom");
    card.open = focused || reviews.expanded.has(item.id);
    const title = element("summary", item.routine.name);
    if (focused) title.id = "routine-draft-target-title";
    else card.addEventListener("toggle", () => {
      if (!card.isConnected) return;
      if (card.open) reviews.expanded.add(item.id);
      else reviews.expanded.delete(item.id);
    });
    card.append(title);
    const pending = item.status === "pending";
    if (!pending) {
      card.append(element("p", item.status === "applied" ? "This proposal was applied." : "This proposal was dismissed."));
    }
    if (item.scheduleChange) showScheduleProposal(card, item, pending);
    if (item.before) showRoutineProposal(card, focused && !pending ? "Routine before the proposal" : "Current routine", item.before);
    showRoutineProposal(card, item.before ? "Proposed routine" : "Proposed new routine", item.routine);
    if (!pending) return card;
    const current = item.baseRevision === Math.max(state.revision, activePlan.revision);
    if (!current) {
      card.append(element("p", "The saved plan has changed. Request an updated proposal or dismiss this one.", "hint"));
    } else if (item.scheduleStale) {
      card.append(element("p", "The workout on this date changed, or the date passed. Request an updated proposal or dismiss this one.", "hint"));
    }
    const controls = element("div", "", "backup-actions");
    const apply = button(item.scheduleChange ? "Apply routine and date" : "Apply proposed routine",
      () => resolveDraftReview(item, "apply"), "button");
    apply.disabled = !current || Boolean(item.scheduleStale) || state.loading;
    const dismiss = button("Dismiss proposal", () => resolveDraftReview(item, "dismiss"));
    dismiss.disabled = state.loading;
    controls.append(apply, dismiss);
    card.append(controls);
    return card;
  }

  function renderDraftReviewTarget(mount, target) {
    const actions = element("div", "", "backup-actions");
    const all = element("a", "All routine proposals");
    all.href = "#routine-drafts";
    const refresh = button("Refresh this proposal", () => loadDraftReviewTarget({ focus: true }));
    refresh.disabled = target.loading;
    actions.append(all, refresh);
    mount.append(actions, draftReviewStatus(target, "Loading proposal…"));
    if (target.item) mount.append(draftReviewCard(target.item, target, true));
  }

  function renderDraftReviews(mount = document.getElementById("routine-drafts-content")) {
    if (!mount) return;
    mount.replaceChildren();
    if (reviews.target) {
      renderDraftReviewTarget(mount, reviews.target);
      return;
    }
    const actions = element("div", "", "backup-actions");
    const refresh = button("Refresh proposals", () => loadDraftReviews());
    refresh.disabled = reviews.loading;
    actions.append(refresh);
    if (reviews.nextOffset !== null) {
      const more = button("Show more proposals", () => loadDraftReviews({ more: true }));
      more.disabled = reviews.loading;
      actions.append(more);
    }
    mount.append(actions);
    mount.append(draftReviewStatus(reviews, "Loading proposals…"));
    if (reviews.resolved && !reviews.items.length && !reviews.loading) {
      mount.append(element("p", "No pending routine proposals.", "hint"));
    }
    for (const item of reviews.items) mount.append(draftReviewCard(item, reviews));
  }

  function draftReviewPanel() {
    const details = element("details", "", "library-custom");
    details.id = "routine-drafts";
    details.open = reviews.open;
    const summary = element("summary", "Routine proposals");
    summary.id = "routine-drafts-summary";
    details.append(summary);
    const body = element("div");
    body.id = "routine-drafts-content";
    details.append(body);
    renderDraftReviews(body);
    details.addEventListener("toggle", () => {
      if (!details.isConnected) return;
      reviews.open = details.open;
      if (reviews.open && !reviews.target && !reviews.resolved && !reviews.message) loadDraftReviews();
    });
    return details;
  }

  function focusDraftReviewTarget() {
    if (!reviews.open || document.getElementById("library-view")?.hidden) return;
    const title = document.getElementById("routine-draft-target-title") ??
      document.getElementById("routine-drafts-summary");
    title?.scrollIntoView({ block: "start" });
    title?.focus({ preventScroll: true });
  }

  function clearDraftReviewTarget() {
    if (!reviews.target) return;
    reviews.target = null;
    renderDraftReviews();
    if (reviews.open && !reviews.resolved) loadDraftReviews();
  }

  function openDraftReviews(id) {
    const details = document.getElementById("routine-drafts");
    if (!details) return;
    reviews.open = true;
    details.open = true;
    if (id) {
      if (reviews.target?.id !== id) reviews.target = { id, item: null, loading: false, message: "", error: false };
      loadDraftReviewTarget({ focus: true });
      focusDraftReviewTarget();
      return;
    }
    clearDraftReviewTarget();
    details.scrollIntoView({ block: "start" });
    document.getElementById("routine-drafts-summary")?.focus({ preventScroll: true });
    if (!reviews.resolved && !reviews.loading) loadDraftReviews();
  }

  function validSwapReview(item) {
    return typeof item?.id === "string" && swapReviewId.test(item.id) &&
      ["pending", "applied", "dismissed"].includes(item.status) && validScheduleDate(item.date) &&
      weekdays.includes(item.slot) && validPlanId(item.sourceExerciseId) && validPlanId(item.replacementExerciseId) &&
      Number.isSafeInteger(item.basePlanRevision) && item.basePlanRevision >= 0;
  }

  function currentSwapReview() {
    return swapReviews.target ?? swapReviews.list;
  }

  function swapReviewMessage(state, message, error = false) {
    state.message = message;
    state.error = error;
  }

  async function loadSwapReviews({ more = false, focus = false, keepMessage = false } = {}) {
    const target = swapReviews.target;
    const state = currentSwapReview();
    if (!swapReviews.enabled || state.loading) return;
    const offset = more ? state.nextOffset : 0;
    if (offset === null) return;
    if (!keepMessage) swapReviewMessage(state, "");
    state.loading = true;
    renderSwapReviews();
    try {
      const path = target ? `./api/workout-swap-drafts/${target.id}` : `./api/workout-swap-drafts?offset=${offset}&limit=20`;
      const response = await fetch(path, { cache: "no-store", signal: AbortSignal.timeout?.(12_000) });
      if (target && response.status === 404) throw new Error("This exercise swap proposal could not be found.");
      if (!response.ok) throw new Error("Could not load exercise swap proposals. Try reloading.");
      const { item, items, nextOffset } = await response.json();
      if (target) {
        if (!validSwapReview(item) || item.id !== target.id) throw new Error("The server returned an invalid exercise swap proposal.");
        target.item = item;
      } else {
        if (!Array.isArray(items) || items.some((proposal) => !validSwapReview(proposal))) {
          throw new Error("The server returned an invalid list of exercise swap proposals.");
        }
        const merged = new Map((more ? state.items : []).map((proposal) => [proposal.id, proposal]));
        for (const proposal of items) {
          if (proposal.status === "pending") merged.set(proposal.id, proposal);
        }
        state.items = Array.from(merged.values());
        state.nextOffset = Number.isSafeInteger(nextOffset) && nextOffset > offset ? nextOffset : null;
        state.resolved = true;
      }
    } catch (error) {
      if (target) target.item = null;
      swapReviewMessage(state, error.message, true);
    } finally {
      state.loading = false;
      if (currentSwapReview() === state) {
        renderSwapReviews();
        if (focus) focusSwapReview();
      }
    }
  }

  async function resolveSwapReview(action) {
    const target = swapReviews.target;
    const item = target?.item;
    const apply = action === "apply";
    if (!item || item.status !== "pending" || target.loading || swapReviews.submitting || (apply && item.stale === true)) return;
    swapReviews.submitting = true;
    swapReviewMessage(target, "");
    renderSwapReviews();
    try {
      const submit = () => fetch(`./api/workout-swap-drafts/${item.id}/${action}`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
        signal: AbortSignal.timeout?.(12_000)
      });
      const response = apply ? await swapReviews.actions.apply(item, submit) : await submit();
      if (response.status === 409) {
        swapReviews.list.resolved = false;
        if (swapReviews.target === target) {
          swapReviewMessage(target, "The workout or proposal changed. The review was reloaded.", true);
          await loadSwapReviews({ keepMessage: true });
        }
        return;
      }
      if (!response.ok) throw new Error(apply ? "Could not apply this exercise swap. Try again." : "Could not dismiss this proposal. Try again.");
      const { item: result } = await response.json();
      if (!validSwapReview(result) || result.id !== item.id || result.status !== (apply ? "applied" : "dismissed")) {
        throw new Error("The server did not confirm the change. Reload this proposal to check its status.");
      }
      target.item = result;
      swapReviews.list.items = swapReviews.list.items.filter(({ id }) => id !== item.id);
      swapReviews.list.resolved = false;
      if (apply) await swapReviews.actions.applied?.();
      swapReviewMessage(target, apply ? "Exercise swap applied." : "Exercise swap proposal dismissed.");
    } catch (error) {
      swapReviewMessage(target, error.message, true);
    } finally {
      swapReviews.submitting = false;
      renderSwapReviews();
      if (swapReviews.target === target) focusSwapReview();
      else if (!swapReviews.target && !swapReviews.list.resolved) loadSwapReviews();
    }
  }

  function swapReviewNames(item) {
    const name = (label, id) => typeof label === "string" && label.trim() ? label : getExercise(id).name;
    return [name(item.sourceName, item.sourceExerciseId), name(item.replacementName, item.replacementExerciseId)];
  }

  function swapReviewDate(item) {
    return window.FitnessLog.formatDate(item.date, { weekday: "short", day: "numeric", month: "short", year: "numeric" });
  }

  function renderSwapReviewItem(mount, item) {
    const [source, replacement] = swapReviewNames(item);
    const title = element("h3", `Replace ${source} with ${replacement}`);
    title.id = "workout-swap-draft-target-title";
    title.tabIndex = -1;
    const slot = item.slot[0].toUpperCase() + item.slot.slice(1);
    mount.append(title, element("p", `${swapReviewDate(item)} · ${slot} slot`),
      element("p", "This replacement applies to this workout date only. Scheduled routine targets stay the same.", "hint"));
    if (item.beforeReplacementId || item.beforeReplacementName) {
      const name = item.beforeReplacementName || getExercise(item.beforeReplacementId).name;
      mount.append(element("p", `${item.status === "pending" ? "Current" : "Previous"} replacement · ${name}`, "hint"));
    }
    const actions = element("div", "", "backup-actions");
    if (item.status === "pending") {
      if (item.stale === true) {
        mount.append(element("p", "This workout changed or the date passed. Reload this proposal, request a new one, or dismiss it.", "hint"));
      }
      const apply = button("Apply exercise swap", () => resolveSwapReview("apply"), "button");
      apply.disabled = item.stale === true || swapReviews.submitting || typeof swapReviews.actions.apply !== "function";
      const dismiss = button("Dismiss proposal", () => resolveSwapReview("dismiss"));
      dismiss.disabled = swapReviews.submitting;
      actions.append(apply, dismiss);
    } else {
      mount.append(element("p", item.status === "applied" ? "This proposal was applied." : "This proposal was dismissed."));
      if (item.status === "applied" && swapReviews.actions.openWorkout) {
        actions.append(button("Open workout", () => swapReviews.actions.openWorkout(item), "button"));
      }
    }
    if (actions.children.length) mount.append(actions);
  }

  function renderSwapReviews(mount = document.getElementById("workout-swap-drafts-content")) {
    if (!mount) return;
    mount.replaceChildren();
    const target = swapReviews.target;
    const state = currentSwapReview();
    const actions = element("div", "", "backup-actions");
    if (target) {
      const all = element("a", "All exercise swap proposals");
      all.href = "#workout-swap-drafts";
      actions.append(all);
    }
    const refresh = button(target ? "Reload proposal" : "Reload proposals", () => loadSwapReviews({ focus: true }));
    refresh.disabled = state.loading || swapReviews.submitting;
    actions.append(refresh);
    if (!target && state.nextOffset !== null) {
      const more = button("Show more proposals", () => loadSwapReviews({ more: true, focus: true }));
      more.disabled = state.loading || swapReviews.submitting;
      actions.append(more);
    }
    mount.append(actions, draftReviewStatus(state, "Loading exercise swap proposals…"));
    if (target) {
      if (target.item) renderSwapReviewItem(mount, target.item);
      return;
    }
    if (state.resolved && !state.items.length && !state.loading) {
      mount.append(element("p", "No pending exercise swap proposals.", "hint"));
    }
    const list = element("ul", "", "row-list");
    for (const item of state.items) {
      const [source, replacement] = swapReviewNames(item);
      const row = element("li");
      const summary = element("span");
      const link = element("a", `${source} → ${replacement}`);
      link.href = `#workout-swap-drafts/${item.id}`;
      summary.append(link, element("br"), element("small", swapReviewDate(item), "hint"));
      row.append(summary);
      list.append(row);
    }
    if (list.children.length) mount.append(list);
  }

  function swapReviewPanel() {
    const details = element("details", "", "library-custom");
    details.id = "workout-swap-drafts";
    details.open = swapReviews.open;
    const summary = element("summary", "Exercise swap proposals");
    summary.id = "workout-swap-drafts-summary";
    const body = element("div");
    body.id = "workout-swap-drafts-content";
    details.append(summary, body);
    renderSwapReviews(body);
    details.addEventListener("toggle", () => {
      if (!details.isConnected) return;
      swapReviews.open = details.open;
      const list = swapReviews.list;
      if (details.open && !swapReviews.target && !list.resolved && !list.message) loadSwapReviews();
    });
    return details;
  }

  function focusSwapReview() {
    if (!swapReviews.open || document.getElementById("library-view")?.hidden) return;
    const title = document.getElementById("workout-swap-draft-target-title") ??
      document.getElementById("workout-swap-drafts-summary");
    title?.scrollIntoView({ block: "start" });
    title?.focus({ preventScroll: true });
  }

  function clearSwapReviewTarget() {
    if (!swapReviews.target) return;
    swapReviews.target = null;
    renderSwapReviews();
  }

  function openSwapReviews(id) {
    const details = document.getElementById("workout-swap-drafts");
    if (!details || (id && !swapReviewId.test(id))) return;
    swapReviews.open = true;
    details.open = true;
    if (id) {
      if (swapReviews.target?.id !== id) swapReviews.target = { id, item: null, loading: false, message: "", error: false };
      loadSwapReviews({ focus: true });
    } else {
      clearSwapReviewTarget();
      if (!swapReviews.list.resolved) loadSwapReviews({ focus: true });
    }
    focusSwapReview();
  }

  function routineRecoveryPanel() {
    const section = element("section", "", "library-recovery");
    section.id = "routine-plan-recovery";
    const title = element("h3", "Routine draft in this tab");
    title.id = "routine-plan-recovery-title";
    title.tabIndex = -1;
    section.setAttribute("aria-labelledby", title.id);
    const { plan, selected: savedSelection } = recovery;
    const canResume = plan.revision === activePlan.revision;
    const status = element("p", canResume ? "Resume the routine plan you were editing before this page reloaded."
      : "The saved plan has changed. Review or download the older draft before discarding it.", "hint");
    const actions = element("div", "", "backup-actions");
    if (canResume) {
      const resume = button("Resume draft", () => {
        if (busy || recovery?.plan.revision !== activePlan.revision) return;
        draft = plan;
        selected = draft.routines.some(({ id }) => id === savedSelection) ? savedSelection : draft.routines[0]?.id ?? "";
        recovery = undefined;
        edit();
        focusLibrary(selected ? "library-routine-name" : "library-routine-heading", "library-routine-heading");
      }, "button primary");
      resume.id = "resume-routine-plan-draft";
      actions.append(resume);
    }
    const download = button("Download draft", () => downloadPlan(plan, `${transferFormat}-draft`));
    download.id = "download-routine-plan-draft";
    actions.append(download);
    const discard = button("Discard draft", () => {
      if (busy || !recovery || !window.confirm("Discard the routine draft saved in this tab?")) return;
      clearRoutineRecovery();
      render();
      focusLibrary("library-routine-heading");
    });
    discard.id = "discard-routine-plan-draft";
    actions.append(discard);

    const details = element("details");
    details.id = "routine-plan-draft-preview";
    details.append(element("summary", "Review draft"));
    const routine = plan.routines.find(({ id }) => id === savedSelection) ?? plan.routines[0];
    if (routine) {
      const days = weekdays.filter((day) => plan.schedule[day] === routine.id);
      details.append(element("h4", routine.name.trim() || "Untitled routine"));
      if (days.length) details.append(element("p", days.map((day) => day[0].toUpperCase() + day.slice(1)).join(", "), "hint"));
      const exercises = element("ul");
      for (const { exerciseId, sets, reps, durationSeconds, restSeconds, targetResistance, setTargets } of routine.exercises) {
        const exercise = getExercise(exerciseId, plan);
        const counts = [Number.isFinite(sets) && `${sets} sets`, usesReps(exercise) && Number.isFinite(reps) && `${reps} reps`,
          Number.isFinite(durationSeconds) && `${durationSeconds} sec`, targetResistanceLabel(targetResistance),
          Number.isFinite(restSeconds) && (restSeconds === 0 ? "Skip rest" : `Rest ${restSeconds}s`)];
        const entry = element("li", [exercise.name, ...counts.filter(Boolean)].join(" · "));
        showSetTargetReview(entry, setTargets);
        exercises.append(entry);
      }
      if (exercises.childElementCount) details.append(exercises);
    }
    const counts = [[plan.routines.length, "routine"], [plan.programs.length, "training program"],
      [plan.customExercises.length, "custom exercise"]];
    details.append(element("p", counts.map(([count, noun]) => `${count} ${noun}${count === 1 ? "" : "s"}`).join(" · "), "hint"));
    section.append(title, status, actions, details);
    return section;
  }

  function render() {
    updateWorkoutShortcut();
    notice = element("p", "", "hint");
    notice.setAttribute("role", "status");
    panel.replaceChildren(element("h2", "Exercise library and routines"));
    if (!planReady) {
      panel.append(notice);
      if (busy) renderNotice("Loading routines…");
      else panel.append(button("Retry loading routines", () => loadPlan()));
      return;
    }
    if (recovery) {
      panel.append(routineRecoveryPanel());
      if (reviews.enabled) panel.append(draftReviewPanel());
      if (swapReviews.enabled) panel.append(swapReviewPanel());
      panel.append(catalogPanel({ readOnly: true }));
      return;
    }
    const form = element("form");
    routineEditor(form);
    window.FitnessStarters?.mount(form, { draft, edit, randomId, selectRoutine: (id) => { selected = id; } });
    window.FitnessPrograms?.render(form, { draft, edit, randomId });
    const footer = element("div", "", "library-toolbar library-save");
    const save = element("button", "Save routine plan", "button primary");
    save.type = "submit";
    save.id = "library-save-plan";
    save.disabled = !dirty;
    const reload = button("Reload saved plan", () => {
      if (dirty && !window.confirm("Discard your unsaved routine changes?")) return;
      importedPlan = undefined;
      importFeedback = undefined;
      importSequence += 1;
      loadPlan({ discardDraft: true });
    });
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      savePlan();
    });
    footer.append(save, reload, notice);
    form.append(footer);
    const rotationMount = element("div");
    window.FitnessRotationEditor?.render(rotationMount, { draft, edit, randomId });
    panel.append(libraryShortcuts(canStartNewRoutine()), form, rotationMount, transferControls());
    if (reviews.enabled) panel.append(draftReviewPanel());
    if (swapReviews.enabled) panel.append(swapReviewPanel());
    panel.append(catalogPanel());
    if (dirty) renderNotice(routineDraftStatus());
  }

  window.FitnessLibrary = {
    initialize,
    hasPendingChanges: () => dirty || busy || Boolean(importedPlan) || swapReviews.submitting,
    getExercise,
    equipmentOptions,
    planAvailable: () => planReady,
    emptySavedPlan: () => planReady && activePlan.routines.length === 0,
    workoutCsvExercises,
    workoutCsvCompatibility,
    quickExerciseSearch,
    exercisePickerFilters, refreshExerciseFavorites,
    exerciseSwapSearch,
    planned,
    setHistory,
    scheduleChange,
    scheduleEditor,
    scheduleAvailable,
    routine,
    routineExercises,
    routineDose,
    targetResistanceLabel,
    startNewRoutine,
    clearRoutineRecovery,
    hasRoutineRecovery: () => Boolean(recovery),
    stageSavedWorkoutRoutine,
    moveRoutineExercise,
    exerciseDetails,
    makePlanExport,
    parsePlanImport,
    supportsCatalog,
    offlineExerciseList,
    loadOfflinePlan,
    clearOfflinePlan,
    openDraftReviews,
    clearDraftReviewTarget,
    openSwapReviews,
    clearSwapReviewTarget,
    weekdays,
    version: () => settingsVersion
  };
})();
