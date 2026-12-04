"use strict";

(function (window) {
  const backupApp = "fitness-log";
  const backupVersion = 1;
  const dayMilliseconds = 86_400_000;
  const kilogramsPerPound = 0.45359237;
  const datePattern = /^\d{4}-\d{2}-\d{2}$/;
  let reportingZone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  let displayUnits = "metric";
  let reportingCalendar = calendarFormatter(reportingZone);
  const rehabValues = ["", "check", "drills", "both"];
  const stairsValues = ["", "usual", "worse", "better"];
  const workoutDays = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
  const exercisePattern = /^[a-z][a-z0-9-]{0,47}$/;
  const maxWorkoutExercises = 16;
  // Match Python's str.strip() for names stored by the server.
  const nameEdgeWhitespace = /^[\p{White_Space}\u001c-\u001f]+|[\p{White_Space}\u001c-\u001f]+$/gu;
  const resistances = ["bodyweight", "band-1", "band-2", "band-3", "band-4", "band-5", "external-load"];
  const setQuantities = Object.freeze({ reps: 99, durationSeconds: 86_400, distanceMeters: 1_000_000 });
  const setTypes = Object.freeze({ work: "Work", "warm-up": "Warm-up", drop: "Drop set", failure: "Failure" });
  const setSides = Object.freeze({ left: "Left", right: "Right" });
  const setNoteLimit = 240;
  const setFields = new Set([...Object.keys(setQuantities), "resistance", "setup", "load", "unit", "setType", "rpe", "rir", "side", "note",
    "plannedSetNumber"]);
  const healthMetrics = Object.freeze(Object.fromEntries([
    ["Activity", [
      ["activeEnergyKcal", "Active energy", "kcal", 100_000],
      ["restingEnergyKcal", "Resting energy", "kcal", 100_000],
      ["exerciseMinutes", "Exercise time", "min", 3_000],
      ["standMinutes", "Stand time", "min", 3_000],
      ["flightsClimbed", "Flights climbed", "flights", 100_000],
      ["distanceKm", "Activity distance (all types)", "km", 20_000],
      ["walkRunKm", "Walking and running distance", "km", 20_000],
      ["cyclingKm", "Cycling distance", "km", 20_000],
      ["swimmingKm", "Swimming distance", "km", 20_000],
      ["workoutMinutes", "Workout time", "min", 3_000],
      ["workoutCount", "Recorded workouts", "workouts", 10_000]
    ]],
    ["Heart and vitals", [
      ["heartRateBpm", "Heart rate", "bpm", 1_000],
      ["restingHeartRateBpm", "Resting heart rate", "bpm", 1_000],
      ["walkingHeartRateBpm", "Walking heart rate", "bpm", 1_000],
      ["heartRateVariabilityMs", "Heart rate variability (SDNN)", "ms", 100_000],
      ["hrvRmssdMs", "Heart rate variability (RMSSD)", "ms", 200, 1],
      ["respiratoryRate", "Respiratory rate", "breaths/min", 1_000],
      ["bloodOxygenPct", "Blood oxygen", "%", 100],
      ["cardioFitness", "Cardio fitness (VO₂ max)", "mL/kg/min", 1_000],
      ["systolicMmHg", "Systolic blood pressure", "mmHg", 1_000],
      ["diastolicMmHg", "Diastolic blood pressure", "mmHg", 1_000],
      ["bloodGlucoseMgDl", "Blood glucose", "mg/dL", 10_000],
      ["bodyTempC", "Body temperature", "°C", 100],
      ["wristTempC", "Wrist temperature", "°C", 100, -100]
    ]],
    ["Body measurements", [
      ["weightKg", "Weight", "kg", 2_000],
      ["bmi", "Body mass index", "kg/m²", 1_000],
      ["bodyFatPct", "Body fat", "%", 100],
      ["leanMassKg", "Lean body mass", "kg", 2_000],
      ["waistCm", "Waist circumference", "cm", 2_000]
    ]],
    ["Nutrition and water", [
      ["waterMl", "Water", "mL", 1_000_000],
      ["dietaryEnergyKcal", "Dietary energy", "kcal", 100_000],
      ["carbohydrateG", "Carbohydrates", "g", 100_000],
      ["proteinG", "Protein", "g", 100_000],
      ["fatG", "Fat", "g", 100_000],
      ["fiberG", "Fibre", "g", 100_000],
      ["sugarG", "Sugar", "g", 100_000],
      ["sodiumMg", "Sodium", "mg", 1_000_000],
      ["caffeineMg", "Caffeine", "mg", 100_000],
      ["vitaminDUg", "Vitamin D", "µg", 100_000_000, 0, 4],
      ["vitaminB12Ug", "Vitamin B12", "µg", 100_000_000, 0, 4],
      ["ironMg", "Iron", "mg", 100_000, 0, 4],
      ["calciumMg", "Calcium", "mg", 100_000, 0, 4]
    ]],
    ["Wellbeing", [
      ["mindfulMinutes", "Mindful time", "min", 3_000],
      ["environmentalAudioDb", "Environmental audio", "dB", 300],
      ["headphoneAudioDb", "Headphone audio", "dB", 300]
    ]]
  ].flatMap(([group, metrics]) => metrics.map(([key, label, unit, max, min = 0, displayDigits]) =>
    [key, { label, unit, group, min, max, ...(displayDigits !== undefined && { displayDigits }) }]))));
  const healthObservationMetrics = Object.freeze({
    ...healthMetrics,
    ...Object.fromEntries([
      ["potassiumMg", "Potassium"], ["magnesiumMg", "Magnesium"], ["zincMg", "Zinc"], ["vitaminCMg", "Vitamin C"]
    ].map(([key, label]) => [key, Object.freeze({
      label, unit: "mg", group: "Nutrition and water", min: 0, max: 100_000, displayDigits: 4
    })])),
    totalEnergyKcal: Object.freeze({
      label: "Recorded total energy", unit: "kcal", group: "Activity", min: 0, max: 100_000, displayDigits: 4
    })
  });
  const knownFields = new Set([
    ...Object.keys(normalizeRecord({})), "workouts", "steps", "sleepMinutes", "health", "waist", "rotationCompletion",
    "quickWorkout", "exerciseSwaps"
  ]);

  function calendarFormatter(timeZone) {
    return new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" });
  }

  function configure({ timezone, units }) {
    reportingCalendar = calendarFormatter(timezone);
    reportingZone = reportingCalendar.resolvedOptions().timeZone;
    displayUnits = units === "imperial" ? "imperial" : "metric";
  }

  function unit(field) {
    return field === "weight" ? (displayUnits === "imperial" ? "lb" : "kg") :
      (displayUnits === "imperial" ? "in" : "cm");
  }

  function displayMeasurement(field, value, units = displayUnits) {
    if (value == null || units === "metric") return value;
    return value / (field === "weight" ? kilogramsPerPound : 2.54);
  }

  function canonicalWeightGrams(value, units = displayUnits) {
    return Math.round(value * (units === "imperial" ? kilogramsPerPound * 1000 : 1000));
  }

  function canonicalMeasurement(field, value) {
    if (value == null || displayUnits === "metric") return value;
    const metric = value * (field === "weight" ? kilogramsPerPound : 2.54);
    return Math.round(metric * 10) / 10;
  }

  function calendarDate(date) {
    if (typeof date !== "string" || !datePattern.test(date)) {
      throw new Error("Use a date in YYYY-MM-DD format.");
    }
    const result = new Date(`${date}T00:00:00.000Z`);
    if (Number.isNaN(result.getTime()) || result.toISOString().slice(0, 10) !== date) {
      throw new Error(`Invalid calendar date: ${date}.`);
    }
    return result;
  }

  function today() {
    const parts = Object.fromEntries(reportingCalendar.formatToParts(new Date()).map(({ type, value }) => [type, value]));
    return `${parts.year}-${parts.month}-${parts.day}`;
  }

  function shift(date, days) {
    if (!Number.isInteger(days)) {
      throw new Error("Shift by a whole number of days.");
    }
    return new Date(calendarDate(date).getTime() + days * dayMilliseconds).toISOString().slice(0, 10);
  }

  function monday(date) {
    const offset = (calendarDate(date).getUTCDay() + 6) % 7;
    return shift(date, -offset);
  }

  function formatDate(date, options = { day: "numeric", month: "short", year: "numeric" }) {
    return new Intl.DateTimeFormat("en-GB", { ...options, timeZone: "UTC" }).format(calendarDate(date));
  }

  function isObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
  }

  function optionalBoolean(value, name) {
    if (value == null || typeof value === "boolean") {
      return value ?? null;
    }
    throw new Error(`${name} must be true, false, or blank.`);
  }

  function optionalInteger(value, name, maximum) {
    if (value == null) {
      return null;
    }
    if (!Number.isInteger(value) || value < 0 || value > maximum) {
      throw new Error(`${name} must be a whole number from 0 to ${maximum}.`);
    }
    return value;
  }

  function option(value, name, choices) {
    const resolved = value ?? "";
    if (!choices.includes(resolved)) {
      throw new Error(`Invalid ${name} choice.`);
    }
    return resolved;
  }

  function normalizeWeight(value) {
    if (value == null) {
      return null;
    }
    if (typeof value !== "number" || !Number.isFinite(value) || value < 0.1 || value > 1000) {
      throw new Error("Weight must be a positive number in kilograms.");
    }
    return Math.round(value * 10) / 10;
  }

  function normalizeNotes(value) {
    if (value == null) {
      return "";
    }
    if (typeof value !== "string") {
      throw new Error("Notes must be text.");
    }
    return value.trim();
  }

  function workoutMeasurements(trackingType) {
    if (trackingType === "distance_time") return ["durationSeconds", "distanceMeters"];
    if (trackingType === "time" || trackingType === "time_weight") return ["durationSeconds"];
    return ["reps"];
  }

  function formatWorkoutDuration(seconds) {
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor(seconds / 60) % 60;
    const remainder = seconds % 60;
    return [hours && `${hours} h`, minutes && `${minutes} min`, (remainder || !seconds) && `${remainder} s`]
      .filter(Boolean).join(" ");
  }

  function isTotalEnergyCoverage(reading) {
    const { coverageSeconds, reportingDaySeconds } = reading ?? {};
    return Number.isSafeInteger(coverageSeconds) && Number.isSafeInteger(reportingDaySeconds) &&
      coverageSeconds > 0 && coverageSeconds <= reportingDaySeconds && reportingDaySeconds <= 172_800;
  }

  function formatTotalEnergyCoverage({ coverageSeconds, reportingDaySeconds }) {
    if (coverageSeconds === reportingDaySeconds) return "Full day";
    return `Partial day · ${formatWorkoutDuration(coverageSeconds)} of ${formatWorkoutDuration(reportingDaySeconds)} covered`;
  }

  function formatRecordedTotalEnergy(value) {
    return value > 0 && value < 0.0001 ? "<0.0001 kcal" :
      `${value.toLocaleString("en-GB", { maximumFractionDigits: healthObservationMetrics.totalEnergyKcal.displayDigits })} kcal`;
  }

  function formatWorkoutDistance(meters) {
    return meters < 1000 ? `${meters} m` : `${Number((meters / 1000).toFixed(3))} km`;
  }

  function cleanSetNote(value) {
    if (value === undefined) return undefined;
    if (typeof value !== "string") throw new Error("A set note must be plain text.");
    const text = value.replace(/\r\n?/g, "\n");
    if (/[\u0000-\u0008\u000b-\u001f\u007f\ud800-\udfff]/u.test(text)) {
      throw new Error("A set note contains an unsupported character.");
    }
    const trimmed = text.trim();
    if (trimmed.length > setNoteLimit) throw new Error(`A set note can be at most ${setNoteLimit} characters.`);
    return trimmed || undefined;
  }

  function createSetNoteGuard() {
    let active = false;
    function warn(event) {
      event.preventDefault();
      event.returnValue = true;
    }
    return {
      pending: () => active,
      mark() {
        if (active) return;
        window.addEventListener?.("beforeunload", warn);
        active = true;
      },
      reset() {
        if (!active) return;
        window.removeEventListener?.("beforeunload", warn);
        active = false;
      }
    };
  }

  function normalizeSet(value) {
    if (!isObject(value) || Object.keys(value).some((key) => !setFields.has(key))) {
      throw new Error("Invalid work set fields.");
    }
    const { reps, durationSeconds, distanceMeters, resistance, setup, load, unit, setType, rpe, rir, side, plannedSetNumber } = value;
    if (!resistances.includes(resistance)) throw new Error("Each work set needs a valid resistance.");
    const quantities = {};
    for (const [key, quantity, message] of [
      ["reps", reps, "Reps must be a whole number from 1 to 99."],
      ["durationSeconds", durationSeconds, "Duration must be a whole number from 1 to 86,400 seconds."],
      ["distanceMeters", distanceMeters, "Distance must be from 0.1 to 1,000,000 meters."]
    ]) {
      if (!Object.hasOwn(value, key)) continue;
      const distance = key === "distanceMeters";
      if (!(distance ? Number.isFinite(quantity) : Number.isInteger(quantity))
          || quantity < (distance ? 0.1 : 1) || quantity > setQuantities[key]) throw new Error(message);
      quantities[key] = distance ? Math.round(quantity * 10) / 10 : quantity;
    }
    if (!Object.keys(quantities).length) throw new Error("Each work set needs reps, duration, or distance.");
    const hasLoad = Object.hasOwn(value, "load") || Object.hasOwn(value, "unit") || resistance === "external-load";
    if (hasLoad && (!Number.isFinite(load) || load < 0 || load > 2500 || !["kg", "lb"].includes(unit))) {
      throw new Error("An external load requires a number from 0 to 2,500 and a unit of kg or lb.");
    }
    if (setup != null && (typeof setup !== "string" || setup.length > 120)) {
      throw new Error("A setup note must be at most 120 characters.");
    }
    if (Object.hasOwn(value, "setType") && (typeof setType !== "string" || !Object.hasOwn(setTypes, setType))) {
      throw new Error("Choose a supported set type.");
    }
    if (Object.hasOwn(value, "side") && (typeof side !== "string" || !Object.hasOwn(setSides, side))) {
      throw new Error("Choose Left or Right for the set side.");
    }
    if (Object.hasOwn(value, "plannedSetNumber") && (!Number.isInteger(plannedSetNumber) || plannedSetNumber < 1 || plannedSetNumber > 8)) {
      throw new Error("Planned set numbers must be whole numbers from 1 to 8.");
    }
    const hasRpe = Object.hasOwn(value, "rpe");
    if (hasRpe && (!Number.isFinite(rpe) || rpe < 1 || rpe > 10 || !Number.isInteger(rpe * 2))) {
      throw new Error("RPE must be from 1 to 10 in half-point steps.");
    }
    const hasRir = Object.hasOwn(value, "rir");
    if (hasRir && (quantities.reps == null || !Number.isInteger(rir) || rir < 0 || rir > 10)) {
      throw new Error("Reps in reserve requires logged reps and a whole number from 0 to 10.");
    }
    const setupText = setup?.trim();
    const note = cleanSetNote(value.note);
    return {
      ...quantities, resistance, ...(setupText ? { setup: setupText } : {}), ...(hasLoad ? { load, unit } : {}),
      ...(setType && setType !== "work" ? { setType } : {}), ...(hasRpe ? { rpe } : {}), ...(hasRir ? { rir } : {}),
      ...(side ? { side } : {}), ...(note ? { note } : {}), ...(plannedSetNumber && { plannedSetNumber })
    };
  }

  function normalizeWorkouts(value) {
    if (value == null) return null;
    if (!isObject(value) || Object.keys(value).some((day) => !workoutDays.includes(day))) {
      throw new Error("Workout entries must use a supported weekday.");
    }
    const workouts = {};
    for (const day of workoutDays) {
      if (!Object.hasOwn(value, day)) continue;
      const session = value[day];
      if (!isObject(session) || Object.keys(session).length > maxWorkoutExercises) {
        throw new Error("Each workout can contain up to 16 exercises.");
      }
      const normalized = {};
      for (const id of Object.keys(session).sort()) {
        const sets = session[id];
        if (!exercisePattern.test(id) || !Array.isArray(sets) || sets.length > 8) {
          throw new Error("Each exercise needs a valid ID and can contain up to eight sets.");
        }
        if (!sets.length) continue;
        const group = Array.from(sets, normalizeSet);
        const positions = group.flatMap(({ plannedSetNumber }) => plannedSetNumber === undefined ? [] : [plannedSetNumber]);
        if (new Set(positions).size !== positions.length) throw new Error("Planned set numbers cannot repeat for one exercise.");
        normalized[id] = group;
      }
      if (Object.keys(normalized).length) workouts[day] = normalized;
    }
    return Object.keys(workouts).length ? workouts : null;
  }

  function normalizeExerciseSwaps(value) {
    const days = isObject(value) ? Object.keys(value).sort() : [];
    if (!days.length || days.some((day) => !workoutDays.includes(day))) {
      throw new Error("Exercise swaps need at least one supported weekday slot.");
    }
    const swaps = {};
    for (const day of days) {
      const session = value[day];
      const plannedIds = isObject(session) ? Object.keys(session).sort() : [];
      if (!plannedIds.length || plannedIds.length > maxWorkoutExercises) {
        throw new Error("Each exercise swap slot needs 1 to 16 replacements.");
      }
      const replacements = new Set();
      const pairs = plannedIds.map((plannedId) => {
        const replacementId = session[plannedId];
        if (!exercisePattern.test(plannedId) || typeof replacementId !== "string" || !exercisePattern.test(replacementId)) {
          throw new Error("Exercise swaps need valid exercise IDs.");
        }
        if (replacements.has(replacementId) || Object.hasOwn(session, replacementId)) {
          throw new Error("Exercise swaps cannot repeat a replacement, replace an exercise with itself, or form a chain.");
        }
        replacements.add(replacementId);
        return [plannedId, replacementId];
      });
      swaps[day] = Object.fromEntries(pairs);
    }
    return swaps;
  }

  function rebaseExerciseSwaps(baseline, desired, current) {
    const [before, after, latest] = [baseline ?? {}, desired ?? {}, current ?? {}].map((swaps) =>
      isObject(swaps) && !Object.keys(swaps).length ? {} : normalizeExerciseSwaps(swaps));
    const conflict = "Exercise replacements changed on another device. Your draft is still here.";
    const rebased = { ...latest };
    for (const day of new Set([...Object.keys(before), ...Object.keys(after)])) {
      const original = new Map(Object.entries(before[day] ?? {}));
      const planned = new Map(Object.entries(after[day] ?? {}));
      const saved = new Map(Object.entries(latest[day] ?? {}));
      for (const id of new Set([...original.keys(), ...planned.keys()])) {
        const previous = original.get(id);
        const next = planned.get(id);
        const existing = saved.get(id);
        if (previous === next) continue;
        if (existing !== previous && existing !== next) throw new Error(conflict);
        if (next === undefined) saved.delete(id);
        else saved.set(id, next);
      }
      if (saved.size) rebased[day] = Object.fromEntries(saved);
      else delete rebased[day];
    }
    if (!Object.keys(rebased).length) return {};
    try {
      return normalizeExerciseSwaps(rebased);
    } catch (error) {
      throw new Error(conflict, { cause: error });
    }
  }

  function changeExerciseSwap(swaps, slot, source, replacement) {
    const updated = { ...swaps };
    const pairs = { ...updated[slot] };
    if (replacement) pairs[source] = replacement;
    else delete pairs[source];
    if (Object.keys(pairs).length) updated[slot] = pairs;
    else delete updated[slot];
    return Object.keys(updated).length ? normalizeExerciseSwaps(updated) : {};
  }

  function normalizeHealth(value, descriptions) {
    if (value == null) return null;
    if (!isObject(value)) {
      throw new Error("Daily Health metrics must be an object.");
    }
    const entries = Object.keys(value).sort().map((field) => {
      const number = value[field];
      const description = Object.hasOwn(descriptions, field) ? descriptions[field] : null;
      if (!description || typeof number !== "number" || !Number.isFinite(number)
          || number < description.min || number > description.max) {
        throw new Error(`Invalid daily Health metric: ${field}.`);
      }
      return [field, Math.floor(number * 10_000 + 0.5) / 10_000];
    });
    return entries.length ? Object.fromEntries(entries) : null;
  }

  function normalizeRotationCompletion(marker) {
    if (!isObject(marker) || Object.keys(marker).length !== 3 ||
        typeof marker.rotationId !== "string" || !exercisePattern.test(marker.rotationId) ||
        typeof marker.routineId !== "string" || !exercisePattern.test(marker.routineId) ||
        !Number.isInteger(marker.ordinal) || marker.ordinal < 0 || marker.ordinal > 3_000_000) {
      throw new Error("Invalid rotation completion.");
    }
    return { rotationId: marker.rotationId, ordinal: marker.ordinal, routineId: marker.routineId };
  }

  function hasWorkoutSets(session, exerciseId) {
    return session != null && Object.hasOwn(session, exerciseId)
      && Array.isArray(session[exerciseId]) && session[exerciseId].length > 0;
  }

  function canContinueQuickWorkout(slot, planned, workouts, rotationCompletion, exerciseSwaps) {
    if (!workoutDays.includes(slot) || slot !== planned.day || planned.routine || planned.rotation ||
        rotationCompletion || Object.keys(exerciseSwaps?.[slot] ?? {}).length) return false;
    const session = workouts?.[slot];
    return Object.keys(session ?? {}).some((exerciseId) => hasWorkoutSets(session, exerciseId));
  }

  function normalizeQuickWorkout(marker, workouts, date) {
    if (!isObject(marker) || Object.keys(marker).length !== 2 || !Object.hasOwn(marker, "slot")
        || !Object.hasOwn(marker, "exercises") || !workoutDays.includes(marker.slot)
        || !Array.isArray(marker.exercises) || marker.exercises.length < 1 || marker.exercises.length > maxWorkoutExercises) {
      throw new Error("A Quick Workout needs a weekday slot and 1 to 16 exercises.");
    }
    if (date !== undefined && marker.slot !== workoutDays[(calendarDate(date).getUTCDay() + 6) % 7]) {
      throw new Error("A Quick Workout must use the entry date's weekday.");
    }
    const seen = new Set();
    const session = workouts?.[marker.slot];
    const exercises = Array.from(marker.exercises, (exercise) => {
      if (!isObject(exercise) || Object.keys(exercise).length !== 2 || !Object.hasOwn(exercise, "exerciseId")
          || !Object.hasOwn(exercise, "name") || typeof exercise.exerciseId !== "string"
          || !exercisePattern.test(exercise.exerciseId) || seen.has(exercise.exerciseId)) {
        throw new Error("Quick Workout exercises need distinct valid exercise IDs.");
      }
      const { exerciseId } = exercise;
      const name = typeof exercise.name === "string" ? exercise.name.replace(nameEdgeWhitespace, "") : "";
      if (!name || [...name].length > 80) throw new Error("A Quick Workout exercise name needs 1 to 80 characters.");
      if (!hasWorkoutSets(session, exerciseId)) throw new Error("Each Quick Workout exercise needs saved sets in its slot.");
      seen.add(exerciseId);
      return { exerciseId, name };
    });
    return { slot: marker.slot, exercises };
  }

  function pruneQuickWorkout(marker, workouts) {
    if (!marker) return null;
    const session = workouts?.[marker.slot];
    const exercises = marker.exercises.filter(({ exerciseId }) => hasWorkoutSets(session, exerciseId));
    return exercises.length ? { slot: marker.slot, exercises } : null;
  }

  function normalizeRecord(record, date, { healthDescriptions = healthMetrics } = {}) {
    const normalized = {
      strength: optionalBoolean(record.strength, "Strength"),
      chairReps: optionalInteger(record.chairReps, "Sit-to-stand reps", 30),
      rideMinutes: optionalInteger(record.rideMinutes, "Ride minutes", 1440),
      rehab: option(record.rehab, "morning routine", rehabValues),
      proteinMeals: optionalInteger(record.proteinMeals, "Protein meals", 3),
      produceMeals: optionalInteger(record.produceMeals, "Fruit and vegetable meals", 3),
      weight: normalizeWeight(record.weight),
      kneeDuring: optionalInteger(record.kneeDuring, "Knee during", 10),
      kneeNext: optionalInteger(record.kneeNext, "Knee next morning", 10),
      shoulderDuring: optionalInteger(record.shoulderDuring, "Shoulder during", 10),
      shoulderNext: optionalInteger(record.shoulderNext, "Shoulder next morning", 10),
      stairs: option(record.stairs, "stairs", stairsValues),
      swelling: optionalBoolean(record.swelling, "Swelling"),
      givingWay: optionalBoolean(record.givingWay, "Knee giving way"),
      slipping: optionalBoolean(record.slipping, "Shoulder slipping"),
      notes: normalizeNotes(record.notes)
    };
    const workouts = normalizeWorkouts(record.workouts);
    const waist = record.waist;
    if (waist != null) {
      if (typeof waist !== "number" || !Number.isFinite(waist) || waist < 0.1 || waist > 2000) {
        throw new Error("Waist must be a positive number in centimetres.");
      }
      normalized.waist = Math.round(waist * 10) / 10;
    }
    const steps = optionalInteger(record.steps, "Steps", 200000);
    const sleepMinutes = optionalInteger(record.sleepMinutes, "Sleep minutes", 1440);
    const health = normalizeHealth(record.health, healthDescriptions);
    if (workouts !== null) normalized.workouts = workouts;
    if (steps !== null) normalized.steps = steps;
    if (sleepMinutes !== null) normalized.sleepMinutes = sleepMinutes;
    if (health !== null) normalized.health = health;
    if (Object.hasOwn(record, "rotationCompletion")) {
      normalized.rotationCompletion = normalizeRotationCompletion(record.rotationCompletion);
    }
    if (Object.hasOwn(record, "quickWorkout")) {
      normalized.quickWorkout = normalizeQuickWorkout(record.quickWorkout, workouts, date);
    }
    if (Object.hasOwn(record, "exerciseSwaps")) {
      normalized.exerciseSwaps = normalizeExerciseSwaps(record.exerciseSwaps);
    }
    return normalized;
  }

  function clean(record, date, options) {
    if (record == null) {
      return null;
    }
    if (!isObject(record)) {
      throw new Error("An entry must be an object with fields for one day.");
    }
    const result = normalizeRecord(record, date, options);
    return Object.values(result).some(isObserved) ? result : null;
  }

  function isObserved(value) {
    return value != null && value !== "";
  }

  function observedValues(rows, field) {
    return rows.map((row) => row[field]).filter(isObserved);
  }

  function countWhere(rows, field, predicate) {
    const values = observedValues(rows, field);
    return values.length ? values.filter(predicate).length : null;
  }

  function add(values) {
    return values.reduce((total, value) => total + value, 0);
  }

  function peak(rows, field) {
    const values = observedValues(rows, field);
    return values.length ? Math.max(...values) : null;
  }

  function weekEntries(records, start, dayCount = 7) {
    return Array.from({ length: dayCount }, (_, index) => {
      const date = shift(start, index);
      return { date, entry: clean(records[date], date, { healthDescriptions: healthObservationMetrics }) };
    }).filter(({ entry }) => entry && (!entry.exerciseSwaps || Object.entries(entry).some(([field, value]) =>
      field !== "exerciseSwaps" && isObserved(value))));
  }

  function countWorkoutDays(days) {
    const training = days.filter(({ entry }) => entry.strength !== null || entry.workouts || entry.rotationCompletion);
    return training.length ? training.filter(({ entry }) => hasWorkoutDay(entry)).length : null;
  }

  function hasWorkoutDay(entry) {
    return Boolean(entry?.strength === true || entry?.rotationCompletion ||
      Object.values(entry?.workouts ?? {}).some((session) => Object.values(session).some((sets) => sets.length)));
  }

  function compareWorkoutDays(records, weekStart, through = today()) {
    const start = monday(weekStart);
    const elapsed = (calendarDate(through) - calendarDate(start)) / dayMilliseconds + 1;
    const dayCount = Math.max(0, Math.min(7, elapsed));
    return {
      current: countWorkoutDays(weekEntries(records, start, dayCount)),
      previous: countWorkoutDays(weekEntries(records, shift(start, -7), dayCount)),
      through: dayCount ? shift(start, dayCount - 1) : null
    };
  }

  function isWorkSet(set) {
    return set.setType !== "warm-up";
  }

  function summarizeWorkSets(days) {
    const sessions = [];
    for (const { date, entry } of days) {
      for (const [slot, exercises] of Object.entries(entry.workouts ?? {})) {
        let count = 0;
        let warmUps = 0;
        for (const sets of Object.values(exercises)) {
          for (const set of sets) {
            if (isWorkSet(set)) count += 1;
            else warmUps += 1;
          }
        }
        if (count || warmUps) sessions.push({ date, slot, count, warmUps });
      }
    }
    return {
      workSetCount: sessions.length ? add(sessions.map(({ count }) => count)) : null,
      workSetSessions: sessions
    };
  }

  function summarizeHealth(entries) {
    const totals = {};
    for (const entry of entries) {
      const readings = { ...entry.health };
      if (entry.weight != null) readings.weightKg = entry.weight;
      if (entry.waist != null) readings.waistCm = entry.waist;
      for (const [field, value] of Object.entries(readings)) {
        const total = totals[field] ??= { sum: 0, days: 0 };
        total.sum += value;
        total.days += 1;
      }
    }
    return Object.fromEntries(Object.entries(totals).map(([field, { sum, days }]) =>
      [field, { average: sum / days, days }]));
  }

  function summarize(records, weekStart, { workoutTimeDays = [] } = {}) {
    const start = monday(weekStart);
    const days = weekEntries(records, start);
    const entries = days.map(({ entry }) => entry);
    const end = shift(start, 6);
    const coverage = new Set([...days.map(({ date }) => date), ...workoutTimeDays.filter((date) => date >= start && date <= end)]);
    const rides = observedValues(entries, "rideMinutes");
    const weights = observedValues(entries, "weight");
    const steps = observedValues(entries, "steps");
    const sleep = observedValues(entries, "sleepMinutes");
    const protein = observedValues(entries, "proteinMeals");
    const produce = observedValues(entries, "produceMeals");
    return {
      weekStart: start,
      weekEnd: end,
      loggedDays: coverage.size,
      trainingDays: countWorkoutDays(days),
      ...summarizeWorkSets(days),
      chairRepsMax: peak(entries, "chairReps"),
      rideDays: countWhere(entries, "rideMinutes", (value) => value > 0),
      rideMinutes: rides.length ? add(rides) : null,
      rehabDays: observedValues(entries, "rehab").length || null,
      averageProteinMeals: protein.length ? add(protein) / protein.length : null,
      proteinMealDays: protein.length,
      averageProduceMeals: produce.length ? add(produce) / produce.length : null,
      produceMealDays: produce.length,
      averageWeight: weights.length ? add(weights) / weights.length : null,
      weightCount: weights.length,
      averageSteps: steps.length ? add(steps) / steps.length : null,
      stepDays: steps.length,
      averageSleepMinutes: sleep.length ? add(sleep) / sleep.length : null,
      sleepDays: sleep.length,
      health: summarizeHealth(entries),
      kneeNextMax: peak(entries, "kneeNext"),
      shoulderNextMax: peak(entries, "shoulderNext"),
      stairsWorseDays: countWhere(entries, "stairs", (value) => value === "worse"),
      swellingDays: countWhere(entries, "swelling", (value) => value),
      givingWayDays: countWhere(entries, "givingWay", (value) => value),
      slippingDays: countWhere(entries, "slipping", (value) => value)
    };
  }

  function exerciseSetupKey({ resistance, setup = "", load, unit }) {
    return JSON.stringify([resistance, setup, load, unit]);
  }

  const trendMeasurements = [
    ["reps", "bestReps", "totalReps"],
    ["durationSeconds", "bestDurationSeconds", "totalDurationSeconds"],
    ["distanceMeters", "bestDistanceMeters", "totalDistanceMeters"]
  ];

  function* exerciseWeekSets(records, weekStart, exerciseId, side) {
    for (const { date, entry } of weekEntries(records, monday(weekStart))) {
      for (const [slot, session] of Object.entries(entry.workouts ?? {})) {
        if (!Object.hasOwn(session, exerciseId)) continue;
        for (const [index, set] of session[exerciseId].entries()) {
          if (!isWorkSet(set) || (side !== undefined && (set.side ?? null) !== side)) continue;
          yield { set, source: { date, slot, setNumber: index + 1,
            ...(set.plannedSetNumber !== undefined && { plannedSetNumber: set.plannedSetNumber }) } };
        }
      }
    }
  }

  function exerciseTrends(records, weekStart, exerciseId, side) {
    const groups = new Map();
    for (const { set } of exerciseWeekSets(records, weekStart, exerciseId, side)) {
      const { resistance, setup = "", load, unit } = set;
      const key = exerciseSetupKey(set);
      if (!groups.has(key)) {
        groups.set(key, {
          resistance, setup, load, unit, sets: 0, bestReps: null, totalReps: 0,
          bestDurationSeconds: null, bestDistanceMeters: null, measurementCounts: {}
        });
      }
      const group = groups.get(key);
      group.sets += 1;
      for (const [measurement, best, total] of trendMeasurements) {
        const value = set[measurement];
        if (value == null) continue;
        group[best] = Math.max(group[best] ?? 0, value);
        group[total] = (group[total] ?? 0) + value;
        group.measurementCounts[measurement] = (group.measurementCounts[measurement] ?? 0) + 1;
      }
      if (set.rir != null) {
        group.rirTotal = (group.rirTotal ?? 0) + set.rir;
        group.rirCount = (group.rirCount ?? 0) + 1;
      }
    }
    return [...groups.values()].map(({ rirTotal, ...group }) => {
      if (group.totalDistanceMeters != null) group.totalDistanceMeters = Math.round(group.totalDistanceMeters * 10) / 10;
      if (rirTotal != null) group.averageRir = rirTotal / group.rirCount;
      return group;
    });
  }

  function loadFamily(setup = "", unit) {
    return JSON.stringify([setup, unit]);
  }

  function* recordedExerciseSets(records, exerciseId, throughDate, side) {
    const dates = Object.keys(records).filter((date) => date <= throughDate).sort();
    for (const date of dates) {
      const workouts = records[date]?.workouts;
      if (!workouts) continue;
      for (const slot of workoutDays) {
        const session = workouts[slot];
        if (!session || !Object.hasOwn(session, exerciseId)) continue;
        for (const [index, value] of session[exerciseId].entries()) {
          const set = normalizeSet(value);
          if (!isWorkSet(set) || (side !== undefined && (set.side ?? null) !== side)) continue;
          yield { set, source: { date, slot, setNumber: index + 1,
            ...(set.plannedSetNumber !== undefined && { plannedSetNumber: set.plannedSetNumber }) } };
        }
      }
    }
  }

  function exercisePersonalBests(records, exerciseId, throughDate, side) {
    const groups = new Map();
    const highestLoads = new Map();
    for (const { set, source } of recordedExerciseSets(records, exerciseId, throughDate, side)) {
      const key = exerciseSetupKey(set);
      const { resistance, setup = "", load, unit } = set;
      const group = groups.get(key) ?? { key, resistance, setup, load, unit, metrics: {} };
      group.lastDate = source.date;
      for (const measurement of ["reps", "durationSeconds", "distanceMeters"]) {
        const amount = set[measurement];
        const previous = group.metrics[measurement];
        if (amount != null && (!previous || amount > previous.value)) {
          group.metrics[measurement] = { ...source, value: amount };
        }
      }
      groups.set(key, group);
      if (resistance === "external-load" && load != null) {
        const family = loadFamily(setup, unit);
        const previous = highestLoads.get(family);
        if (!previous || load > previous.value) {
          highestLoads.set(family, { ...source, value: load, unit, reps: set.reps });
        }
      }
    }
    return [...groups.values()].map((group) => ({
      ...group,
      heaviest: group.resistance === "external-load"
        ? highestLoads.get(loadFamily(group.setup, group.unit)) : undefined
    })).sort((left, right) => right.lastDate.localeCompare(left.lastDate));
  }

  function isAssistedLoad(value) {
    return /\b(?:assist(?:ed|ance)?|counter[\s\p{Dash}]*weight)\b/iu.test(value);
  }

  function exerciseStrengthEstimates(records, exerciseId, throughDate, side) {
    const setups = new Map();
    for (const { set, source } of recordedExerciseSets(records, exerciseId, throughDate, side)) {
      const { setup = "", resistance, load, unit, reps } = set;
      if (resistance !== "external-load" || !(load > 0) || reps == null || reps > 10 || isAssistedLoad(setup)) continue;
      const kilograms = unit === "lb" ? load * kilogramsPerPound : load;
      const value = reps === 1 ? kilograms : kilograms * (1 + reps / 30);
      const estimate = { ...source, load, unit, reps, value };
      const group = setups.get(setup) ?? { weeks: new Map(), best: estimate };
      const week = monday(source.date);
      const weekly = group.weeks.get(week);
      if (!weekly || value > weekly.value) group.weeks.set(week, estimate);
      if (value > group.best.value) group.best = estimate;
      setups.set(setup, group);
    }
    return setups;
  }

  function setLoadVolume({ setup = "", resistance, load, unit, reps }) {
    if (resistance !== "external-load" || reps == null || isAssistedLoad(setup)) return null;
    const kilograms = unit === "lb" ? load * kilogramsPerPound : load;
    return kilograms * reps;
  }

  function exerciseLoadVolumes(records, exerciseId, throughDate, side) {
    const setups = new Map();
    for (const { set, source } of recordedExerciseSets(records, exerciseId, throughDate, side)) {
      const contribution = setLoadVolume(set);
      if (contribution == null) continue;
      const { setup = "" } = set;
      const weeks = setups.get(setup) ?? new Map();
      const week = monday(source.date);
      const total = weeks.get(week) ?? { kilogramsReps: 0, sets: 0 };
      total.kilogramsReps += contribution;
      total.sets += 1;
      weeks.set(week, total);
      setups.set(setup, weeks);
    }
    return setups;
  }

  function recentWeeks(records, weekStart, count = 8) {
    if (!Number.isInteger(count) || count < 0 || count > 520) {
      throw new Error("Choose between 0 and 520 weeks.");
    }
    const start = monday(weekStart);
    return Array.from({ length: count }, (_, index) => summarize(records, shift(start, -7 * (count - index - 1))));
  }

  function validateRecords(records) {
    if (!isObject(records)) {
      throw new Error("The backup must contain an object of dated entries.");
    }
    const normalized = {};
    for (const [date, entry] of Object.entries(records)) {
      calendarDate(date);
      if (!isObject(entry)) {
        throw new Error(`Invalid entry for ${date}.`);
      }
      if (Object.keys(entry).some((field) => !knownFields.has(field))) {
        throw new Error(`Unknown entry field for ${date}.`);
      }
      const result = clean(entry, date);
      if (result?.health && Object.hasOwn(result.health, "hrvRmssdMs")) {
        throw new Error("HRV (RMSSD) requires a paired Health Connect device.");
      }
      if (result) {
        normalized[date] = result;
      }
    }
    return normalized;
  }

  function makeBackup(records) {
    return JSON.stringify({ app: backupApp, version: backupVersion, records: validateRecords(records) }, null, 2);
  }

  function parseBackup(text) {
    let backup;
    try {
      backup = JSON.parse(text);
    } catch {
      throw new Error("The backup file must contain valid JSON.");
    }
    if (!isObject(backup) || backup.app !== backupApp || backup.version !== backupVersion) {
      throw new Error("This file is not a supported Fitness Log backup.");
    }
    return validateRecords(backup.records);
  }

  function mergeMissingFields(saved, imported) {
    const merged = { ...saved };
    let updated = false;
    for (const [field, value] of Object.entries(imported)) {
      if (value == null || value === "") continue;
      const current = Object.hasOwn(saved, field) ? saved[field] : undefined;
      if (current == null || current === "") {
        merged[field] = value;
      } else if (field !== "rotationCompletion" && isObject(current) && isObject(value)) {
        merged[field] = mergeMissingFields(current, value);
      }
      if (merged[field] !== current) updated = true;
    }
    return updated ? merged : saved;
  }

  function mergeExerciseSwaps(saved, imported) {
    if (!imported) return saved;
    if (!saved) return imported;
    const merged = { ...saved };
    let updated = false;
    for (const [day, incoming] of Object.entries(imported)) {
      const pairs = new Map(Object.entries(saved[day] ?? {}));
      const replacements = new Set(pairs.values());
      const previousSize = pairs.size;
      for (const plannedId of Object.keys(incoming).sort()) {
        if (pairs.size === maxWorkoutExercises) break;
        const replacementId = incoming[plannedId];
        if (pairs.has(plannedId) || pairs.has(replacementId) || replacements.has(plannedId) || replacements.has(replacementId)) {
          continue;
        }
        pairs.set(plannedId, replacementId);
        replacements.add(replacementId);
      }
      if (pairs.size === previousSize) continue;
      merged[day] = Object.fromEntries(pairs);
      updated = true;
    }
    return updated ? normalizeExerciseSwaps(merged) : saved;
  }

  function sameWorkoutSlot(saved, imported) {
    if (!saved || !imported) return false;
    const exercises = Object.keys(imported);
    return exercises.length === Object.keys(saved).length && exercises.every((id) =>
      hasWorkoutSets(saved, id) && saved[id].length === imported[id].length && imported[id].every((set, index) => {
        const recorded = saved[id][index];
        const fields = Object.keys(set);
        return fields.length === Object.keys(recorded).length &&
          fields.every((field) => Object.hasOwn(recorded, field) && set[field] === recorded[field]);
      }));
  }

  function mergeMissingValues(saved, imported, { restoreMatchingQuickWorkouts = false } = {}) {
    if (!saved) return imported;
    const { quickWorkout, exerciseSwaps, ...fields } = imported;
    let merged = mergeMissingFields(saved, fields);
    const swaps = mergeExerciseSwaps(saved.exerciseSwaps, exerciseSwaps);
    if (swaps !== saved.exerciseSwaps) merged = { ...merged, exerciseSwaps: swaps };
    if (!quickWorkout || (saved.quickWorkout && saved.quickWorkout.slot !== quickWorkout.slot)) return merged;
    const { slot } = quickWorkout;
    const existing = saved.workouts?.[slot];
    if (restoreMatchingQuickWorkouts && !saved.quickWorkout && !merged.rotationCompletion &&
        !Object.hasOwn(merged.exerciseSwaps ?? {}, slot) && sameWorkoutSlot(existing, imported.workouts?.[slot])) {
      return { ...merged, quickWorkout };
    }
    const combined = merged.workouts?.[slot];
    const added = quickWorkout.exercises.filter(({ exerciseId }) =>
      !hasWorkoutSets(existing, exerciseId) && hasWorkoutSets(combined, exerciseId));
    if (!added.length) return merged;
    const exercises = [...(saved.quickWorkout?.exercises ?? []), ...added].slice(0, maxWorkoutExercises);
    return { ...merged, quickWorkout: { slot, exercises } };
  }

  window.FitnessLog = {
    configure, timezone: () => reportingZone, units: () => displayUnits, unit,
    displayMeasurement, canonicalMeasurement, canonicalWeightGrams, today, shift, monday, formatDate, clean,
    summarize, compareWorkoutDays, hasWorkoutDay, exerciseTrends, exercisePersonalBests, exerciseSetupKey, exerciseStrengthEstimates,
    exerciseWeekSets, exerciseLoadVolumes, setLoadVolume, isAssistedLoad,
    recentWeeks,
    makeBackup, parseBackup, mergeMissingValues, pruneQuickWorkout, canContinueQuickWorkout,
    normalizeExerciseSwaps, rebaseExerciseSwaps, changeExerciseSwap, healthMetrics, healthObservationMetrics,
    isTotalEnergyCoverage, formatTotalEnergyCoverage, formatRecordedTotalEnergy,
    setQuantities, setTypes, setSides, setNoteLimit, cleanSetNote, normalizeSet, createSetNoteGuard, maxWorkoutExercises, workoutMeasurements,
    formatWorkoutDuration, formatWorkoutDistance
  };
})(window);
