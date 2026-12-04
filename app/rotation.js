"use strict";

(() => {
  function context(rotation, date, records = {}, priorCount = 0) {
    if (!rotation?.routineIds.length || date < rotation.startDate) return null;
    const { id, startDate, routineIds } = rotation;
    const result = (ordinal, completed) => ({
      id, startDate, ordinal, completed, routineId: routineIds[ordinal % routineIds.length]
    });
    const completions = Object.keys(records).filter((day) => day >= startDate && day <= date &&
      records[day]?.rotationCompletion?.rotationId === id).sort();
    let ordinal = priorCount;
    for (const day of completions) {
      const marker = records[day].rotationCompletion;
      if (marker.ordinal !== ordinal || marker.routineId !== routineIds[ordinal % routineIds.length]) continue;
      if (day === date) return result(ordinal, true);
      ordinal += 1;
    }
    return result(ordinal, false);
  }

  window.FitnessRotation = { context };
})();
