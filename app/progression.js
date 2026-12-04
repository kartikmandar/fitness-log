"use strict";

(() => {
  const maximumSets = 8;
  const maximumReps = 99;
  const maximumLoad = 2500;
  const units = ["kg", "lb"];

  function validReps(reps) {
    return Number.isInteger(reps) && reps >= 1 && reps <= maximumReps;
  }

  function loadHundredths(value) {
    const scaled = value * 100;
    const integer = Math.round(scaled);
    // Allow floating-point noise around values that fit the logger's two decimal places.
    if (!Number.isFinite(scaled) || Math.abs(scaled - integer) > 1e-8) return null;
    return integer;
  }

  function readSetup(set) {
    const { resistance, load, unit, setup } = set;
    if (typeof resistance !== "string") return null;
    if (!["bodyweight", "external-load"].includes(resistance) && !/^band-[1-5]$/.test(resistance)) return null;
    if (setup != null && (typeof setup !== "string" || setup.length > 120)) return null;
    const hasLoad = resistance === "external-load" || Object.hasOwn(set, "load") || Object.hasOwn(set, "unit");
    if (hasLoad && (!Number.isFinite(load) || load < 0 || load > maximumLoad || !units.includes(unit))) return null;
    const cleanedSetup = setup?.trim();
    return { resistance, ...(cleanedSetup && { setup: cleanedSetup }), ...(hasLoad && { load, unit }) };
  }

  function sameSetup(first, other) {
    return first.resistance === other.resistance && first.setup === other.setup &&
      first.load === other.load && first.unit === other.unit;
  }

  function resistanceLabel({ resistance, load, unit }) {
    if (resistance === "external-load") return `${load} ${unit}`;
    const label = resistance === "bodyweight" ? "bodyweight" : `band level ${resistance.at(-1)}`;
    return load == null ? label : `${label} plus ${load} ${unit}`;
  }

  function repsLabel(count) {
    return `${count} ${count === 1 ? "rep" : "reps"}`;
  }

  function baseline(targetReps, reason, detail) {
    return {
      kind: "baseline", reason, targetReps,
      message: `Start at ${repsLabel(targetReps)} per work set.`,
      ...(detail && { detail })
    };
  }

  function targetReached(targetReps, setup, reason = "at-max", detail) {
    return {
      kind: "target-reached", reason, targetReps, ...setup,
      message: `Target reached. Keep ${repsLabel(targetReps)} per work set with ${resistanceLabel(setup)}.`,
      ...(detail && { detail })
    };
  }

  function suggest(rule, plannedSets, previousSets) {
    if (!rule || !validReps(rule.minReps) || !validReps(rule.maxReps) || rule.minReps > rule.maxReps ||
        !Number.isInteger(plannedSets) || plannedSets < 1 || plannedSets > maximumSets) return null;
    const { minReps, maxReps, loadStep, loadUnit } = rule;
    if (!Array.isArray(previousSets) || !previousSets.length) return baseline(minReps, "no-history");

    const workSets = previousSets.filter((set) => set?.setType === undefined || set.setType === "work");
    if (workSets.length < plannedSets) {
      const count = workSets.length;
      return baseline(minReps, "insufficient-work-sets",
        `The previous session had ${count} regular work ${count === 1 ? "set" : "sets"}. This routine calls for ${plannedSets}.`);
    }
    if (workSets.some((set) => !validReps(set?.reps))) {
      return baseline(minReps, "missing-reps", "The previous work sets need recorded reps to suggest a change.");
    }
    const setups = workSets.map(readSetup);
    const setup = setups[0];
    if (setups.some((candidate) => candidate === null)) {
      return baseline(minReps, "invalid-setup", "The previous work sets need a recorded resistance and any associated load and unit.");
    }
    if (setups.some((candidate) => !sameSetup(setup, candidate))) {
      return baseline(minReps, "mixed-setup", "The previous work sets used different setups, resistance, loads or units.");
    }

    const lowest = Math.min(...workSets.map(({ reps }) => reps));
    const resistance = resistanceLabel(setup);
    const lowestEvidence = `The lowest previous work set was ${repsLabel(lowest)}.`;
    if (lowest < minReps) {
      return {
        kind: "repeat", reason: "below-min", targetReps: minReps, ...setup,
        message: `Keep ${resistance} and aim for ${repsLabel(minReps)} per work set.`,
        detail: lowestEvidence
      };
    }
    if (lowest < maxReps) {
      const targetReps = lowest + 1;
      return {
        kind: "add-rep", reason: "within-range", targetReps, ...setup,
        message: `Aim for ${repsLabel(targetReps)} per work set with ${resistance}.`,
        detail: lowestEvidence
      };
    }
    if (setup.resistance !== "external-load" || loadStep == null) return targetReached(maxReps, setup);

    const step = Number.isFinite(loadStep) && loadStep > 0 && loadStep <= maximumLoad ? loadHundredths(loadStep) : null;
    if (!step) return targetReached(maxReps, setup, "invalid-step", "Use a load increase from 0.01 to 2,500 with at most two decimal places.");
    if (setup.unit !== loadUnit) {
      return targetReached(maxReps, setup, "unit-mismatch", `The load increase must use the previous session’s unit (${setup.unit}).`);
    }
    const current = loadHundredths(setup.load);
    if (current === null) {
      return targetReached(maxReps, setup, "load-precision", "The previous load uses finer precision than the workout editor supports.");
    }
    const load = (current + step) / 100;
    if (load > maximumLoad) {
      return targetReached(maxReps, setup, "load-limit", "The configured increase would exceed the workout editor’s load limit.");
    }
    return {
      kind: "add-load", reason: "configured-step", targetReps: minReps, ...setup, load,
      message: `Aim for ${repsLabel(minReps)} per work set at ${load} ${setup.unit}.`,
      detail: `Every previous regular work set reached ${repsLabel(maxReps)}, so your configured increase applies.`
    };
  }

  window.FitnessProgression = { suggest };
})();
