"use strict";

(function (window) {
  const muscleGroups = Object.freeze({
    abdominals: "Abdominals",
    biceps: "Biceps and brachialis",
    calves: "Calves",
    chest: "Chest",
    core: "Core (general)",
    deltoids: "Deltoids",
    forearms: "Forearms",
    glutes: "Glutes",
    hamstrings: "Hamstrings",
    hip_adductors: "Hip adductors",
    hip_flexors: "Hip flexors",
    lats: "Lats",
    lower_back: "Lower back",
    neck: "Neck",
    obliques: "Obliques",
    quadriceps: "Quadriceps",
    rotator_cuff: "Rotator cuff",
    serratus_anterior: "Serratus anterior",
    teres_major: "Teres major",
    tibialis: "Tibialis muscles",
    triceps: "Triceps",
    upper_back: "Upper back"
  });

  // Translate known catalog anatomy tags to broad, stable reporting groups.
  const catalogGroups = new Map(Object.entries({
    abdominals: ["rectus_abdominis", "transverse_abdominis", "transversus_abdominis"],
    biceps: ["biceps_brachii", "biceps_long_head", "biceps_short_head", "brachialis"],
    calves: ["gastrocnemius", "soleus"],
    chest: ["pectorals", "pectoralis_major", "pecs_clavicular", "pecs_sternocostal"],
    deltoids: ["deltoid", "anterior_deltoid", "lateral_deltoid", "posterior_deltoid", "delt_anterior", "delt_lateral", "delt_posterior"],
    forearms: ["brachioradialis", "wrist_flexors", "wrist_extensors"],
    glutes: ["gluteus_maximus", "gluteus_medius", "gluteus_minimus"],
    hamstrings: ["hamstring_complex"],
    hip_adductors: ["adductors"],
    lats: ["latissimus_dorsi"],
    lower_back: ["erector_spinae", "spinal_erectors", "quadratus_lumborum"],
    neck: ["neck_extensors", "neck_flexors"],
    obliques: ["obliques_external"],
    quadriceps: ["rectus_femoris"],
    tibialis: ["tibialis_anterior", "tibialis_posterior"],
    triceps: ["triceps_brachii", "triceps_long_head", "triceps_lateral_head"],
    upper_back: ["rhomboids", "trapezius", "traps_upper", "traps_middle", "traps_lower",
      "upper_trapezius", "middle_trapezius", "lower_trapezius"]
  }).flatMap(([group, tags]) => tags.map((tag) => [tag, group])));

  function muscleGroup(tag) {
    if (typeof tag !== "string") return undefined;
    return Object.hasOwn(muscleGroups, tag) ? tag : catalogGroups.get(tag);
  }

  function profile(id, lookup) {
    const exercise = lookup(id);
    const groups = Array.isArray(exercise?.primaryMuscles)
      ? [...new Set(exercise.primaryMuscles.map(muscleGroup).filter(Boolean))] : [];
    return { exerciseId: exercise?.id || id, name: exercise?.name || id, groups };
  }

  function addExercise(breakdown, { exerciseId, name }, sets) {
    const previous = breakdown.get(exerciseId);
    if (previous) previous.sets += sets;
    else breakdown.set(exerciseId, { exerciseId, name, sets });
  }

  function orderedExercises(breakdown) {
    return [...breakdown.values()].sort((first, second) => second.sets - first.sets ||
      first.name.localeCompare(second.name) || first.exerciseId.localeCompare(second.exerciseId));
  }

  function summarizeWeek(records, weekStart, dayCount, getProfile) {
    const log = window.FitnessLog;
    const classified = new Map();
    const unclassified = new Map();
    let totalWorkSets = null;
    let classifiedSets = 0;
    let unclassifiedSets = 0;

    for (let offset = 0; offset < dayCount; offset += 1) {
      const source = records[log.shift(weekStart, offset)]?.workouts;
      if (!source) continue;
      const workouts = log.clean({ workouts: source })?.workouts ?? {};
      for (const session of Object.values(workouts)) {
        for (const [id, sets] of Object.entries(session)) {
          const count = sets.filter((set) => set.setType !== "warm-up").length;
          totalWorkSets = (totalWorkSets ?? 0) + count;
          if (!count) continue;
          const exercise = getProfile(id);
          if (!exercise.groups.length) {
            unclassifiedSets += count;
            addExercise(unclassified, exercise, count);
            continue;
          }
          classifiedSets += count;
          // A work set contributes one exposure to every distinct reported primary group.
          for (const muscle of exercise.groups) {
            if (!classified.has(muscle)) classified.set(muscle, { sets: 0, exercises: new Map() });
            const group = classified.get(muscle);
            group.sets += count;
            addExercise(group.exercises, exercise, count);
          }
        }
      }
    }

    const byMuscle = [...classified].map(([muscle, { sets, exercises }]) => ({
      muscle, sets, exercises: orderedExercises(exercises)
    })).sort((first, second) => second.sets - first.sets || first.muscle.localeCompare(second.muscle));
    return {
      weekStart, weekEnd: log.shift(weekStart, dayCount - 1), totalWorkSets, classifiedSets, unclassifiedSets,
      coverage: totalWorkSets > 0 ? classifiedSets / totalWorkSets : null,
      byMuscle, unclassifiedExercises: orderedExercises(unclassified)
    };
  }

  function completedComparisonWeeks(records, selectedDate, throughDate) {
    const log = window.FitnessLog;
    const selected = log.monday(selectedDate);
    const reportingWeek = log.monday(throughDate);
    if (selected >= reportingWeek) return [];
    const previous = log.shift(selected, -7);
    const weeks = new Set();
    for (const [date, entry] of Object.entries(records)) {
      if (date >= reportingWeek || !entry?.workouts || !Object.keys(entry.workouts).length) continue;
      const week = log.monday(date);
      if (week !== selected && week !== previous) weeks.add(week);
    }
    return [...weeks].sort().reverse();
  }

  function compare(records, selectedDate, lookupExercise, { throughDate, comparisonWeek } = {}) {
    const log = window.FitnessLog;
    const profiles = new Map();
    const getProfile = (id) => {
      if (!profiles.has(id)) profiles.set(id, profile(id, lookupExercise));
      return profiles.get(id);
    };
    const weekStart = log.monday(selectedDate);
    const dates = Array.from({ length: 7 }, (_, offset) => log.shift(weekStart, offset));
    const dayCount = dates.indexOf(throughDate) + 1 || dates.length;
    const reportingWeek = throughDate && log.monday(throughDate);
    const chosen = comparisonWeek && log.monday(comparisonWeek);
    const comparisonStart = reportingWeek && chosen && weekStart < reportingWeek && chosen < reportingWeek && chosen !== weekStart
      ? chosen : log.shift(weekStart, -7);
    return {
      current: summarizeWeek(records, weekStart, dayCount, getProfile),
      comparison: summarizeWeek(records, comparisonStart, dayCount, getProfile)
    };
  }

  function summarize(records, selectedDate, lookupExercise, { throughDate } = {}) {
    const { current, comparison } = compare(records, selectedDate, lookupExercise, { throughDate });
    return { current, previous: comparison };
  }

  window.FitnessProgressMuscles = { summarize, compare, completedComparisonWeeks, muscleGroups, muscleGroup };
})(window);
