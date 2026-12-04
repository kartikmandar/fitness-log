"use strict";

(function (window) {
  const maxQuickExercises = 16;

  function sameExercise(left, right) {
    return left.exerciseId === right.exerciseId && left.name === right.name;
  }

  function same(left, right) {
    if (left == null || right == null) return left == null && right == null;
    return left.slot === right.slot && left.exercises.length === right.exercises.length &&
      left.exercises.every((exercise, index) => sameExercise(exercise, right.exercises[index]));
  }

  function prune(marker, workouts) {
    return window.FitnessLog.pruneQuickWorkout(marker, workouts);
  }

  function mergeAdditions(baseline, device, server) {
    if (!device || !server || device.slot !== server.slot || (baseline && baseline.slot !== server.slot)) return null;
    const prefix = baseline?.exercises ?? [];
    if (device.exercises.length <= prefix.length || server.exercises.length <= prefix.length ||
        !prefix.every((exercise, index) => sameExercise(exercise, device.exercises[index]) &&
          sameExercise(exercise, server.exercises[index]))) return null;

    const added = device.exercises.slice(prefix.length);
    const serverIds = new Set(server.exercises.map(({ exerciseId }) => exerciseId));
    if (server.exercises.length + added.length > maxQuickExercises ||
        added.some(({ exerciseId }) => serverIds.has(exerciseId))) return null;
    return { slot: server.slot, exercises: [...server.exercises, ...added] };
  }

  function reconcile(entry, serverQuick, mergedWorkouts, preference) {
    const server = prune(serverQuick, mergedWorkouts);
    if (!Object.hasOwn(entry, "quickWorkout") || !Object.hasOwn(entry, "quickBaseline")) {
      return { quickWorkout: server, conflict: null };
    }

    // Removing sets can prune the cached exercise list without editing its names or order.
    if (same(entry.quickWorkout, prune(entry.quickBaseline, entry.workouts ?? mergedWorkouts))) {
      return { quickWorkout: server, conflict: null };
    }

    const baseline = prune(entry.quickBaseline, mergedWorkouts);
    const device = prune(entry.quickWorkout, mergedWorkouts);
    if (same(device, baseline) || same(device, server)) return { quickWorkout: server, conflict: null };
    if (same(server, baseline)) return { quickWorkout: device, conflict: null };
    const combined = mergeAdditions(entry.quickBaseline, entry.quickWorkout, serverQuick);
    if (combined) return { quickWorkout: prune(combined, mergedWorkouts), conflict: null };
    return {
      quickWorkout: preference === "device" ? device : server,
      conflict: { device, server }
    };
  }

  function project(state, date) {
    const pending = state.pending?.[date];
    const marker = pending && Object.hasOwn(pending, "quickWorkout")
      ? pending.quickWorkout : state.quickWorkouts?.[date];
    return prune(marker, pending?.workouts ?? state.workouts?.[date]);
  }

  window.FitnessOfflineQuick = { same, prune, reconcile, project };
})(window);
