"use strict";

(() => {
  const noChoices = Object.freeze([]);
  const empty = Object.freeze({ easier: noChoices, harder: noChoices, alternatives: noChoices });
  let index;
  let pending;

  function build({ progressions, alternatives, equivalents }) {
    const byId = new Map();
    const equivalent = new Map(Object.entries(equivalents));

    function add(id, direction, relatedId) {
      if (!byId.has(id)) byId.set(id, { easier: [], harder: [], alternatives: [] });
      byId.get(id)[direction].push(relatedId);
    }

    for (const [easier, harder] of progressions) {
      add(easier, "harder", harder);
      add(harder, "easier", easier);
    }
    for (const [left, right] of alternatives) {
      add(left, "alternatives", right);
      add(right, "alternatives", left);
    }
    for (const result of byId.values()) {
      for (const choices of Object.values(result)) Object.freeze(choices);
      Object.freeze(result);
    }
    return { byId, equivalent, exerciseIds: Object.freeze([...byId.keys(), ...equivalent.keys()]) };
  }

  async function read() {
    try {
      const response = await window.fetch("./data/exercise-relations.json", {
        credentials: "same-origin",
        signal: window.AbortSignal?.timeout?.(12_000)
      });
      if (!response.ok) return false;
      const data = await response.json();
      if (data.version !== 1) return false;
      index = build(data);
      return true;
    } catch {
      return false;
    } finally {
      pending = undefined;
    }
  }

  function load() {
    if (index) return Promise.resolve(true);
    pending ??= Promise.resolve().then(read);
    return pending;
  }

  function forExercise(id) {
    return index?.byId.get(index.equivalent.get(id) ?? id) ?? empty;
  }

  window.FitnessExerciseRelations = Object.freeze({
    load,
    forExercise,
    get exerciseIds() { return index?.exerciseIds ?? noChoices; }
  });
})();
