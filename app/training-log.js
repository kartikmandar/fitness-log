"use strict";

(function (window) {
  const resistanceOptions = [
    ["bodyweight", "Bodyweight"],
    ["external-load", "Weight"],
    ...Array.from({ length: 5 }, (_, i) => [`band-${i + 1}`, `Band ${i + 1}`])
  ];
  const resistanceLabels = Object.fromEntries(resistanceOptions);
  const bandSetupEquipment = new Set([
    "resistance_band", "band_anchor", "bodyweight", "chair", "mat", "partner", "pullup_bar", "stable_support", "wall"
  ]);
  const library = window.FitnessLibrary;
  const plan = window.WorkoutPlan;
  const log = window.FitnessLog;
  const plateCalculator = window.FitnessPlateCalculator;
  const historyPageSize = 5;
  const setNoteMeasurementHint = "Log reps, duration, or distance on this set to save its note.";
  const quantityNames = {
    reps: { className: "set-reps", inputMode: "numeric", label: "reps" },
    durationSeconds: { className: "set-duration", inputMode: "numeric", label: "seconds" },
    distanceMeters: { className: "set-distance", inputMode: "decimal", label: "distance (m)" }
  };

  function node(tag, value, className) {
    const result = document.createElement(tag);
    if (value) result.textContent = value;
    if (className) result.className = className;
    return result;
  }

  function label(text, control) {
    const result = node("label", text);
    result.append(control);
    return result;
  }

  function makeButton(text, className = "button") {
    const button = node("button", text, className);
    button.type = "button";
    return button;
  }

  function createExerciseJump(root) {
    const toolbar = node("div", "", "exercise-jump-toolbar");
    const opener = makeButton("Jump to exercise");
    const dialog = node("dialog", "", "exercise-jump-dialog");
    const title = node("h2", opener.textContent);
    const header = node("div", "", "workout-history-header");
    const closeButton = makeButton("Close", "button quiet");
    const choices = node("ul", "", "exercise-jump-choices");
    const headings = () => [...root.querySelectorAll(".workout-exercise-title")];

    function close() {
      if (dialog.open) dialog.close();
    }

    opener.setAttribute("aria-haspopup", "dialog");
    dialog.setAttribute("aria-label", title.textContent);
    closeButton.autofocus = true;
    closeButton.addEventListener("click", close);
    dialog.addEventListener("close", () => {
      if (!dialog.open) choices.replaceChildren();
    });
    opener.addEventListener("click", () => {
      choices.replaceChildren(...headings().map((heading) => {
        const row = node("li");
        const button = makeButton(heading.textContent, "button quiet");
        button.addEventListener("click", () => {
          close();
          if (!root.contains(heading)) return;
          heading.scrollIntoView({ block: "center" });
          heading.focus({ preventScroll: true });
        });
        row.append(button);
        return row;
      }));
      opener.focus({ preventScroll: true });
      dialog.showModal();
    });
    header.append(title, closeButton);
    dialog.append(header, choices);
    toolbar.append(opener, dialog);
    return {
      toolbar, close,
      refresh() { toolbar.hidden = typeof dialog.showModal !== "function" || headings().length < 2; }
    };
  }

  function canCalculatePlates(exercise) {
    return plateCalculator && exercise.loadMode === "external" && Array.isArray(exercise.equipment) &&
      (exercise.equipment?.includes("barbell") || exercise.equipment?.includes("ez_bar"));
  }

  function createPlateDialog({ exercise, initialWeight, unit, apply, close }) {
    const dialog = node("dialog", "", "plate-calculator-dialog");
    if (typeof dialog.showModal !== "function") return null;
    const { maximumLoad, maximumPlateTypes, maximumPairsPerRow } = plateCalculator.limits;
    const heading = node("h2", `Plate calculator · ${unit}`);
    dialog.setAttribute("aria-label", heading.textContent);
    const dismiss = makeButton("Close", "button quiet");
    dismiss.autofocus = true;
    dismiss.addEventListener("click", close);
    const header = node("div", "", "plate-calculator-header");
    header.append(heading, dismiss);

    function numberInput(className, value, minimum = 0, maximum = maximumLoad, step = ".01") {
      const input = node("input", "", className);
      input.type = "number";
      input.inputMode = step === "1" ? "numeric" : "decimal";
      input.min = String(minimum);
      input.max = String(maximum);
      input.step = step;
      input.value = String(value);
      return input;
    }

    const initialBar = exercise.equipment.includes("ez_bar") ? "" : unit === "kg" ? 20 : 45;
    const target = numberInput("plate-target", initialWeight);
    const bar = numberInput("plate-bar", initialBar);
    const collars = numberInput("plate-collars", "");
    const inputs = node("div", "", "fields plate-calculator-fields");
    const targetField = label(`Target total (${unit})`, target);
    targetField.className = "wide";
    inputs.append(targetField, label(`Bar (${unit})`, bar), label(`Collars total (${unit}) · optional`, collars));

    const inventory = node("fieldset", "", "plate-inventory");
    const columns = node("div", "", "plate-kit-row plate-kit-columns");
    columns.setAttribute("aria-hidden", "true");
    columns.append(node("span", `Plate (${unit})`), node("span", "Pairs available"));
    const rows = node("div", "", "plate-kit");
    const add = makeButton("Add plate size", "button quiet");
    const inventoryHelp = node("p", "One pair is one plate for each side.", "hint");
    inventory.append(node("legend", "Available plates"), inventoryHelp, columns, rows, add);

    const summary = node("p", "", "plate-result-summary");
    summary.setAttribute("role", "status");
    const details = node("ul", "", "plate-result-list");
    details.setAttribute("aria-label", "Plates on each side");
    const use = makeButton("Use in set", "button primary plate-apply");
    const actions = node("div", "", "plate-calculator-actions");
    actions.append(use);

    function update() {
      const plates = Array.from(rows.children, (row) => ({
        weight: row.querySelector(".plate-weight").value,
        pairs: row.querySelector(".plate-pairs").value,
      }));
      const badNumber = [...dialog.querySelectorAll("input")].some((input) => input.validity.badInput);
      const result = badNumber ? { status: "invalid", message: "Finish entering each weight and pair count." }
        : plateCalculator.solve({ target: target.value, bar: bar.value, collars: collars.value, unit, plates });
      details.replaceChildren();
      use.disabled = result.status !== "exact" && result.status !== "under";
      use.textContent = "Use in set";
      if (use.disabled) {
        summary.textContent = result.message;
        return null;
      }
      const { total, remaining, perSide } = result;
      const load = `${total} ${unit}`;
      const match = result.status === "exact" ? "Exact target" : `${remaining} ${unit} below target`;
      const kit = perSide.length ? "Plates on each side" : "No plates needed";
      summary.textContent = `${load} total · ${match}. ${kit}.`;
      details.append(...perSide.map(({ weight, count }) => node("li", `${count} × ${weight} ${unit}`)));
      use.textContent = `Use ${load} in set`;
      return total;
    }

    function identifyRows() {
      Array.from(rows.children).forEach((row, index) => {
        const number = index + 1;
        row.querySelector(".plate-weight").setAttribute("aria-label", `Plate ${number} weight in ${unit}`);
        row.querySelector(".plate-pairs").setAttribute("aria-label", `Plate ${number} pairs available`);
        row.querySelector(".plate-remove").setAttribute("aria-label", `Remove plate row ${number}`);
      });
      add.disabled = rows.children.length >= maximumPlateTypes;
    }

    function addRow(weight = "", pairs = "") {
      const row = node("div", "", "plate-kit-row");
      const amount = numberInput("plate-weight", weight, .01);
      const count = numberInput("plate-pairs", pairs, 0, maximumPairsPerRow, "1");
      const remove = makeButton("×", "button quiet plate-remove");
      remove.addEventListener("click", () => {
        const next = row.nextElementSibling?.querySelector(".plate-weight") ?? add;
        row.remove();
        identifyRows();
        update();
        next.focus({ preventScroll: true });
      });
      row.append(amount, count, remove);
      rows.append(row);
      return amount;
    }

    const defaults = unit === "kg" ? [[20, 2], [15, 1], [10, 1], [5, 1], [2.5, 1], [1.25, 1]]
      : [[45, 2], [35, 1], [25, 1], [10, 1], [5, 1], [2.5, 1]];
    for (const [weight, pairs] of defaults) addRow(weight, pairs);
    identifyRows();
    add.addEventListener("click", () => {
      if (add.disabled) return;
      const amount = addRow();
      identifyRows();
      amount.focus();
    });
    dialog.addEventListener("input", update);
    use.addEventListener("click", () => {
      const total = update();
      if (total !== null && !apply(total)) {
        summary.textContent = "This set changed. Close the calculator and reopen it from the current set.";
        use.disabled = true;
      }
    });
    dialog.append(header, node("p", "Confirm your actual bar, collar, and plate weights. All values use your set’s unit.", "hint"),
      inputs, summary, details, actions, inventory);
    update();
    return dialog;
  }

  function hasReps(reps) {
    return Number.isInteger(reps) && reps >= 1 && reps <= log.setQuantities.reps;
  }

  function hasMeasurement(set) {
    return Object.keys(log.setQuantities).some((field) => Object.hasOwn(set, field));
  }

  function setNoteValue(value) {
    if (!value) return {};
    try {
      return { text: log.cleanSetNote(value) };
    } catch (error) {
      return { text: value, problem: error.message };
    }
  }

  function hasValidSetMeasurement(set) {
    return Object.entries(log.setQuantities).some(([field, maximum]) => {
      const value = set[field];
      if (!Number.isFinite(value) || value > maximum) return false;
      if (field !== "distanceMeters") return Number.isInteger(value) && value >= 1;
      const tenths = value * 10;
      return value >= 0.1 && Math.abs(tenths - Math.round(tenths)) < 1e-8;
    });
  }

  function matchesTargetResistance(set, target) {
    return set.resistance === target.resistance && set.load === target.load && set.unit === target.unit;
  }

  function plannedSetTarget(exercise, setNumber) {
    const row = exercise.setTargets?.find((target) => target.setNumber === setNumber);
    return {
      reps: row?.reps ?? exercise.targetReps,
      durationSeconds: row?.durationSeconds ?? exercise.targetDurationSeconds,
      targetResistance: row?.targetResistance ?? exercise.targetResistance
    };
  }

  function describePlannedSet(exercise, setNumber) {
    const { reps, durationSeconds, targetResistance } = plannedSetTarget(exercise, setNumber);
    const measurements = log.workoutMeasurements(exercise.trackingType);
    return [
      measurements.includes("reps") && hasReps(reps) && `${reps} ${exercise.perSide ? "reps per side" : "reps"}`,
      measurements.includes("durationSeconds") && workDurationTarget(durationSeconds) && log.formatWorkoutDuration(durationSeconds),
      library.targetResistanceLabel?.(targetResistance)
    ].filter(Boolean).join(" · ");
  }

  function hasSetTargets(exercise) {
    return Boolean(exercise?.setTargets?.length);
  }

  function positionedSetRows(sets) {
    const rows = [];
    const ordinary = [];
    for (const set of sets) {
      if (set.plannedSetNumber === undefined) ordinary.push(set);
      else rows[set.plannedSetNumber - 1] = set;
    }
    let position = 0;
    for (const set of ordinary) {
      while (rows[position]) position += 1;
      rows[position] = set;
    }
    return rows;
  }

  function defaultSetResistance(exercise) {
    if (exercise.defaultResistance != null) return exercise.defaultResistance;
    // The catalog counts bands as external load even when the band is the only resistance.
    if (exercise.equipmentGroup === "minimal_equipment" && exercise.loadMode === "external" &&
        exercise.equipment?.includes("resistance_band") && exercise.equipment.every((tag) => bandSetupEquipment.has(tag))) {
      return "band-1";
    }
    return exercise.loaded ? "external-load" : "bodyweight";
  }

  function previousWorkoutSets(records, before, preferred) {
    const history = new Map();
    for (const [date, entry] of Object.entries(records ?? {})) {
      if (date >= before) continue;
      for (const [session, exercises] of Object.entries(entry.workouts ?? {})) {
        for (const [id, sets] of Object.entries(exercises)) {
          if (!sets.length) continue;
          const existing = history.get(id);
          if (!existing || date > existing.date || (date === existing.date && session === preferred)) {
            history.set(id, { date, sets });
          }
        }
      }
    }
    return history;
  }

  function* earlierSessions(records, before, exerciseId) {
    const dates = Object.keys(records ?? {}).filter((date) => date < before).sort().reverse();
    for (const date of dates) {
      for (const slot of library.weekdays) {
        const sets = records[date].workouts?.[slot]?.[exerciseId];
        if (sets?.some(hasMeasurement)) yield { date, slot, sets };
      }
    }
  }

  function timerDuration(value, minimum) {
    const text = String(value ?? "").trim();
    if (!/^[0-9]{1,3}$/.test(text)) return null;
    const seconds = Number(text);
    return seconds >= minimum && seconds <= 600 ? seconds : null;
  }

  function restDuration(value) {
    return timerDuration(value, 5);
  }

  function createRestClock(now = () => Date.now()) {
    let deadline = 0;
    let remaining = 0;
    let state = "idle";
    function read() {
      if (state === "running") {
        remaining = Math.max(0, deadline - now());
        if (!remaining) state = "complete";
      }
      return { state, seconds: Math.ceil(remaining / 1000) };
    }
    return {
      read,
      start(seconds, minimum = 5) {
        const duration = timerDuration(seconds, minimum);
        if (duration === null) return false;
        remaining = duration * 1000;
        deadline = now() + remaining;
        state = "running";
        return true;
      },
      pause() {
        if (read().state === "running") state = "paused";
      },
      resume() {
        if (state !== "paused") return;
        deadline = now() + remaining;
        state = "running";
      },
      snapshot() {
        if (state === "running") return { state, deadline };
        if (state === "paused") return { state, remaining };
        return null;
      },
      restore(saved) {
        if (saved?.state === "running" && Number.isSafeInteger(saved.deadline) &&
            saved.deadline > 0 && saved.deadline <= now() + 600_000) {
          deadline = saved.deadline;
          state = "running";
          read();
          return true;
        }
        if (saved?.state === "paused" && Number.isSafeInteger(saved.remaining) &&
            saved.remaining > 0 && saved.remaining <= 600_000) {
          remaining = saved.remaining;
          state = "paused";
          return true;
        }
        return false;
      },
      reset() {
        remaining = 0;
        state = "idle";
      }
    };
  }

  function formatRest(seconds) {
    return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  }

  function exerciseGroups(exercises) {
    const groups = [];
    for (const [index, exercise] of exercises.entries()) {
      if (exercises[index - 1]?.pairedWithNext) groups.at(-1).push(exercise);
      else groups.push([exercise]);
    }
    return groups;
  }

  function workDurationTarget(value) {
    return Number.isInteger(value) && value >= 1 && value <= 600 ? value : undefined;
  }

  function restTarget(value) {
    return Number.isInteger(value) && value >= 0 && value <= 600 ? value : undefined;
  }

  function intervalStations(groups) {
    return groups.flatMap((group) => {
      const timed = group.filter((exercise) => Number.isInteger(exercise.targetSets) && exercise.targetSets >= 1 &&
        exercise.targetSets <= 8 && log.workoutMeasurements(exercise.trackingType).includes("durationSeconds"));
      const sets = Math.max(0, ...timed.map((exercise) => exercise.targetSets));
      return Array.from({ length: sets }, (_, index) => timed.flatMap((exercise) => {
        if (index >= exercise.targetSets) return [];
        return [{ id: exercise.id, name: exercise.name, set: index + 1,
          targetDurationSeconds: workDurationTarget(plannedSetTarget(exercise, index + 1).durationSeconds),
          targetRestSeconds: restTarget(exercise.targetRestSeconds) }];
      })).flat();
    });
  }

  function createIntervalClock(now = () => Date.now()) {
    let remaining = 0;
    let deadline = 0;
    let phases = [];
    let durations;
    let index = 0;
    let state = "idle";

    function buildPhases(stations, workSeconds, restSeconds) {
      return stations.flatMap((station, position) => {
        const work = { kind: "work", station, duration: workDurationTarget(station.targetDurationSeconds) ?? workSeconds };
        const rest = restTarget(station.targetRestSeconds) ?? restSeconds;
        return position < stations.length - 1 && rest ? [work, { kind: "rest", duration: rest }] : [work];
      });
    }

    function advance() {
      index += 1;
      remaining = (phases[index]?.duration ?? 0) * 1000;
      if (index >= phases.length) state = "complete";
    }

    function read() {
      if (state === "running") {
        const time = now();
        while (state === "running" && time >= deadline) {
          advance();
          deadline += remaining;
        }
        if (state === "running") remaining = deadline - time;
      }
      const phase = phases[index];
      return {
        state,
        index,
        seconds: Math.ceil(remaining / 1000),
        elapsedWorkSeconds: phase?.kind === "work" ? Math.max(0, Math.floor((phase.duration * 1000 - remaining) / 1000)) : 0,
        phase,
        next: phases[index + 1],
        nextWork: phases[index + 1]?.station ?? phases[index + 2]?.station
      };
    }

    return {
      read,
      start(stations, work, rest) {
        const workSeconds = timerDuration(work, 1);
        const restSeconds = timerDuration(rest, 0);
        if (!stations.length || workSeconds === null || restSeconds === null) return false;
        phases = buildPhases(stations, workSeconds, restSeconds);
        durations = { workSeconds, restSeconds };
        index = 0;
        remaining = phases[0].duration * 1000;
        deadline = now() + remaining;
        state = "running";
        return true;
      },
      snapshot() {
        read();
        if (state === "idle") return null;
        const saved = { ...durations, index, state };
        if (state === "running") saved.deadline = deadline;
        if (state === "paused") saved.remaining = remaining;
        return saved;
      },
      restore(saved, stations) {
        if (!saved || typeof saved !== "object" || Array.isArray(saved) || !Array.isArray(stations) || !stations.length) return false;
        const { workSeconds, restSeconds, index: savedIndex, state: savedState } = saved;
        if (![workSeconds, restSeconds, savedIndex].every(Number.isSafeInteger) ||
            timerDuration(workSeconds, 1) === null || timerDuration(restSeconds, 0) === null) return false;

        const restored = buildPhases(stations, workSeconds, restSeconds);
        if (savedState === "complete") {
          if (savedIndex !== restored.length) return false;
        } else {
          const phase = restored[savedIndex];
          if (savedIndex < 0 || !phase) return false;
          const duration = phase.duration * 1000;
          if (savedState === "running") {
            if (!Number.isSafeInteger(saved.deadline) || saved.deadline <= 0 || saved.deadline > now() + duration) return false;
          } else if (savedState === "paused") {
            if (!Number.isSafeInteger(saved.remaining) || saved.remaining <= 0 || saved.remaining > duration) return false;
          } else {
            return false;
          }
        }

        phases = restored;
        durations = { workSeconds, restSeconds };
        index = savedIndex;
        state = savedState;
        deadline = savedState === "running" ? saved.deadline : 0;
        remaining = savedState === "paused" ? saved.remaining : 0;
        read();
        return true;
      },
      pause() {
        if (read().state === "running") state = "paused";
      },
      resume() {
        if (state !== "paused") return;
        deadline = now() + remaining;
        state = "running";
      },
      skip() {
        if (!["running", "paused"].includes(read().state)) return;
        advance();
        deadline = now() + remaining;
      },
      reset() {
        remaining = 0;
        deadline = 0;
        phases = [];
        durations = undefined;
        index = 0;
        state = "idle";
      }
    };
  }

  const intervalRecoveryKey = "fitnesslog:interval-checkpoint:v1";
  const intervalRecoveryClearEvent = "fitnesslog:interval-recovery-cleared";
  const maximumRecoveryTime = 36 * 60 * 60 * 1000;

  function readIntervalRecovery() {
    try {
      return window.localStorage.getItem(intervalRecoveryKey);
    } catch { return undefined; }
  }

  function clearIntervalRecovery() {
    try { window.localStorage.removeItem(intervalRecoveryKey); } catch { /* Storage is optional. */ }
    window.dispatchEvent?.(new Event(intervalRecoveryClearEvent));
  }

  function decodeIntervalRecovery(raw) {
    if (!raw || raw.length > 1024) return null;
    try {
      const { version, context, expiresAt, snapshot } = JSON.parse(raw);
      if (version === 1 && typeof context === "string" && /^[a-f0-9]{64}$/.test(context) &&
          Number.isSafeInteger(expiresAt) && expiresAt > Date.now() &&
          expiresAt <= Date.now() + maximumRecoveryTime && snapshot) {
        return { context, expiresAt, snapshot };
      }
    } catch { /* Ignore an unreadable checkpoint and start fresh. */ }
    return null;
  }

  function removeIntervalRecovery(raw) {
    try {
      if (window.localStorage.getItem(intervalRecoveryKey) === raw) window.localStorage.removeItem(intervalRecoveryKey);
    } catch { /* The timer still runs in memory. */ }
  }

  function reportingDayEnd(zone) {
    const format = new Intl.DateTimeFormat("en-CA", { timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit" });
    let start = Date.now();
    let end = start + maximumRecoveryTime;
    const date = format.format(start);
    // Find the next civil date without assuming that today lasts exactly 24 hours.
    while (end - start > 1) {
      const mid = start + Math.floor((end - start) / 2);
      if (format.format(mid) === date) start = mid;
      else end = mid;
    }
    return end;
  }

  async function timerContext(identity) {
    const bytes = await window.crypto.subtle.digest("SHA-256", new TextEncoder().encode(identity));
    return Array.from(new Uint8Array(bytes), (value) => value.toString(16).padStart(2, "0")).join("");
  }

  function createIntervalTimer({ focusSet, draftElapsed, stopRest }) {
    const clock = createIntervalClock();
    const launch = makeButton("Intervals", "button quiet interval-launch");
    launch.setAttribute("aria-haspopup", "dialog");
    launch.hidden = true;
    const dialog = node("dialog", "", "workout-intervals");
    dialog.setAttribute("aria-label", "Workout intervals");
    const heading = node("h3", "Workout intervals");
    const close = makeButton("Close", "button quiet");
    const header = node("div", "", "interval-header");
    header.append(heading, close);
    const setup = node("div", "", "interval-setup");
    function durationInput(title, minimum) {
      const input = node("input");
      input.type = "number";
      input.inputMode = "numeric";
      input.min = String(minimum);
      input.max = "600";
      input.step = "1";
      setup.append(label(title, input));
      return input;
    }
    const workInput = durationInput("Work seconds", 1);
    const workLabel = workInput.parentElement;
    const restInput = durationInput("Rest seconds", 0);
    const restLabel = restInput.parentElement;
    const order = node("p", "", "hint interval-order");
    const digits = node("output", "", "interval-time");
    digits.setAttribute("role", "timer");
    digits.setAttribute("aria-label", "Interval time remaining");
    const phaseText = node("p", "", "interval-phase");
    phaseText.setAttribute("role", "status");
    const nextText = node("p", "", "hint interval-next");
    const hint = node("p", "", "hint");
    const instructions = node("div", "", "interval-instructions");
    instructions.append(order, phaseText, nextText, hint);
    const audio = window.FitnessIntervalAudio?.create();
    const sound = node("input");
    sound.type = "checkbox";
    if (audio?.available) {
      const soundLabel = node("label", "", "checkbox-label interval-cues");
      soundLabel.append(sound, node("span", "Interval sounds"));
      instructions.append(soundLabel);
      sound.addEventListener("change", () => {
        if (sound.checked) void audio.enable();
        else audio.stop();
      });
    }
    const action = makeButton("Start intervals", "button interval-action");
    const skip = makeButton("Skip phase", "button quiet interval-skip");
    const reset = makeButton("Reset", "button quiet interval-reset");
    const goToSet = makeButton("Go to set", "button quiet interval-open-set");
    const actions = node("div", "", "interval-actions");
    actions.append(action, skip, reset, goToSet);
    const status = node("p", "", "hint interval-status");
    status.setAttribute("role", "status");
    dialog.append(header, setup, digits, instructions, actions, status);
    let stations = [];
    let identity = "";
    let context = "";
    let lookup;
    let expiresAt = 0;
    let lastStored;
    let defaults;
    let selectedSet;
    let setLabel = "";
    let elapsedPhase;
    let elapsedButton;
    let leavingForSet = false;
    let lastPhase = "";
    let lastIndex = -1;
    let lastUpdate = 0;
    let tick;

    function storageGet(key, minimum, fallback) {
      try {
        return timerDuration(window.localStorage.getItem(key), minimum) ?? fallback;
      } catch {
        return fallback;
      }
    }

    const workKey = "fitnesslog:interval-work";
    const restKey = "fitnesslog:interval-rest";
    function prefill() {
      workInput.value = String(defaults?.workSeconds ?? storageGet(workKey, 1, 30));
      restInput.value = String(defaults?.restSeconds ?? storageGet(restKey, 0, 20));
      workInput.removeAttribute("aria-invalid");
      restInput.removeAttribute("aria-invalid");
    }

    function readCheckpoint() {
      if (!context) return false;
      const raw = readIntervalRecovery();
      if (raw === undefined || raw === lastStored) return false;
      lastStored = raw;
      audio?.stop();
      const saved = decodeIntervalRecovery(raw);
      if (saved?.context === context && clock.restore(saved.snapshot, stations)) {
        workInput.value = String(saved.snapshot.workSeconds);
        restInput.value = String(saved.snapshot.restSeconds);
      } else {
        if (raw && (!saved || saved.context === context)) removeIntervalRecovery(raw);
        clock.reset();
        prefill();
      }
      return true;
    }

    function writeCheckpoint() {
      if (!context || Date.now() >= expiresAt) return;
      const snapshot = clock.snapshot();
      try {
        if (snapshot) {
          const raw = JSON.stringify({ version: 1, context, expiresAt, snapshot });
          window.localStorage.setItem(intervalRecoveryKey, raw);
          lastStored = raw;
        } else {
          removeIntervalRecovery(lastStored);
          lastStored = null;
        }
      } catch { /* The timer still runs in memory. */ }
    }

    function refreshCheckpoint() {
      if (!readCheckpoint()) return false;
      update();
      return true;
    }

    const savedAtLaunch = readIntervalRecovery();
    if (savedAtLaunch && !decodeIntervalRecovery(savedAtLaunch)) removeIntervalRecovery(savedAtLaunch);
    prefill();

    function announce(message) {
      if (status.textContent !== message) status.textContent = message;
      status.hidden = !message;
    }

    function describe({ name, set }) {
      return `${name} · set ${set}`;
    }

    function soundPhase(kind, activate) {
      if (!sound.checked || !dialog.open || document.hidden || !audio?.available) return;
      if (audio.play(kind) || !activate) return;
      const expected = lastPhase;
      void audio.enable().then((enabled) => {
        if (enabled && expected === lastPhase && sound.checked && dialog.open && !document.hidden) audio.play(kind);
      });
    }

    function renderElapsedAction(phase, elapsedWorkSeconds) {
      if (phase !== elapsedPhase) {
        const hadFocus = elapsedButton && document.activeElement === elapsedButton;
        elapsedButton?.remove();
        elapsedButton = undefined;
        elapsedPhase = phase;
        if (phase) {
          const button = makeButton("Use elapsed time", "button quiet interval-use-elapsed");
          // A press on an old button must never capture the next work phase.
          button.addEventListener("click", () => {
            if (!dialog.open || document.hidden || refreshCheckpoint()) return;
            const current = clock.read();
            if (expiresAt && Date.now() >= expiresAt) {
              update();
              return;
            }
            if (current.phase !== phase) {
              update("The interval changed. Check the current set before using its time.");
              return;
            }
            if (current.elapsedWorkSeconds >= 1) update(draftElapsed(phase.station, current.elapsedWorkSeconds));
          });
          actions.append(button);
          elapsedButton = button;
        }
        if (hadFocus && dialog.open) action.focus();
      }
      if (elapsedButton) elapsedButton.disabled = elapsedWorkSeconds < 1;
    }

    function update(message, cue = "") {
      window.clearTimeout(tick);
      if (expiresAt && Date.now() >= expiresAt) {
        clock.reset();
        audio?.stop();
        const raw = readIntervalRecovery();
        if (raw && !decodeIntervalRecovery(raw)) removeIntervalRecovery(raw);
        context = "";
        expiresAt = 0;
        launch.hidden = true;
        if (dialog.open) dialog.close();
      }
      const { state, index, seconds, elapsedWorkSeconds, phase, next, nextWork } = clock.read();
      const active = state === "running" || state === "paused";
      const current = phase?.station;
      const clockTime = formatRest(seconds);
      const phaseKey = active ? `${index}:${state}` : state;
      const phaseLabel = current ? `Work · ${describe(current)}` : active ? "Rest" : "Intervals complete";
      const guidance = active ? "You can close the timer and enter your sets in the workout."
        : "Only timed exercises appear here. Enter your actual sets in the workout.";
      if (hint.textContent !== guidance) hint.textContent = guidance;
      setup.hidden = active;
      order.hidden = active;
      phaseText.hidden = state === "idle";
      const currentLabel = state === "paused" ? `Paused · ${phaseLabel}` : phaseLabel;
      if (phaseText.textContent !== currentLabel) phaseText.textContent = currentLabel;
      nextText.hidden = !active;
      let nextLabel = "";
      if (nextWork) nextLabel = next.kind === "rest" ? `After rest · ${describe(nextWork)}` : `Next · ${describe(nextWork)}`;
      else if (active) nextLabel = "Last interval";
      if (nextText.textContent !== nextLabel) nextText.textContent = nextLabel;
      digits.hidden = !active;
      if (digits.textContent !== clockTime) digits.textContent = clockTime;
      dialog.dataset.state = state;
      const label = { idle: "Start intervals", running: "Pause", paused: "Resume", complete: "Start again" }[state];
      if (action.textContent !== label) action.textContent = label;
      skip.hidden = !active;
      reset.hidden = state === "idle";
      selectedSet = current ?? nextWork;
      goToSet.hidden = !selectedSet;
      const nextSetLabel = selectedSet ? `Go to set ${selectedSet.set} for ${selectedSet.name}` : "";
      if (nextSetLabel !== setLabel) {
        setLabel = nextSetLabel;
        if (setLabel) goToSet.setAttribute("aria-label", setLabel);
      }
      renderElapsedAction(active && current ? phase : undefined, elapsedWorkSeconds);
      if (dialog.open && [skip, reset, goToSet].some((button) => button.hidden && button === document.activeElement)) {
        action.focus();
      }
      if (typeof message === "string") announce(message);
      else if (phaseKey !== lastPhase) announce("");
      const now = Date.now();
      const shouldCue = phaseKey !== lastPhase && (state === "running" || state === "complete") &&
        (cue === "action" || (cue === "tick" && index === lastIndex + 1 && now - lastUpdate < 1500));
      lastPhase = phaseKey;
      lastIndex = index;
      lastUpdate = now;
      if (shouldCue) soundPhase(phase?.kind ?? "complete", cue === "action");
      if (state === "running" && dialog.open && !document.hidden) tick = window.setTimeout(() => update(undefined, "tick"), 250);
    }

    function start() {
      const work = timerDuration(workInput.value, 1);
      const rest = timerDuration(restInput.value, 0);
      workInput.setAttribute("aria-invalid", String(work === null));
      restInput.setAttribute("aria-invalid", String(rest === null));
      if (work === null || rest === null) {
        announce(work === null ? "Enter 1 to 600 work seconds." : "Enter 0 to 600 rest seconds.");
        (work === null ? workInput : restInput).focus();
        return;
      }
      if (!defaults) {
        try {
          if (!workLabel.hidden) window.localStorage.setItem(workKey, String(work));
          if (!restLabel.hidden) window.localStorage.setItem(restKey, String(rest));
        } catch { /* The entered durations remain usable for this visit. */ }
      }
      stopRest();
      clock.start(stations, work, rest);
      writeCheckpoint();
      update(undefined, "action");
    }

    launch.addEventListener("click", () => {
      const expected = identity;
      function open() {
        if (expected !== identity || launch.hidden || dialog.open) return;
        leavingForSet = false;
        readCheckpoint();
        document.body.append(dialog);
        dialog.showModal();
        update();
        action.focus();
      }
      if (lookup) void lookup.then(open);
      else open();
    });
    close.addEventListener("click", () => dialog.close());
    dialog.addEventListener("close", () => {
      audio?.stop();
      dialog.remove();
      update("");
      if (!leavingForSet && !launch.hidden) launch.focus({ preventScroll: true });
    });
    action.addEventListener("click", () => {
      if (refreshCheckpoint()) return;
      const { state } = clock.read();
      if (state === "running") {
        clock.pause();
        audio?.stop();
      } else if (state === "paused") {
        stopRest();
        clock.resume();
      } else {
        start();
        return;
      }
      writeCheckpoint();
      update();
    });
    skip.addEventListener("click", () => {
      if (refreshCheckpoint()) return;
      clock.skip();
      writeCheckpoint();
      update(undefined, "action");
      if (skip.hidden) action.focus();
    });
    reset.addEventListener("click", () => {
      if (refreshCheckpoint()) return;
      clock.reset();
      audio?.stop();
      writeCheckpoint();
      prefill();
      update("Intervals reset.");
      action.focus();
    });
    goToSet.addEventListener("click", () => {
      if (refreshCheckpoint()) return;
      update();
      if (!selectedSet) return;
      leavingForSet = true;
      dialog.close();
      focusSet(selectedSet);
    });
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) audio?.stop();
      else readCheckpoint();
      update();
    });
    window.addEventListener?.("storage", ({ key }) => {
      if (key === intervalRecoveryKey || key === null) refreshCheckpoint();
    });
    window.addEventListener?.("pageshow", ({ persisted }) => {
      if (persisted) {
        readCheckpoint();
        update();
      }
    });
    window.addEventListener?.(intervalRecoveryClearEvent, () => {
      clock.reset();
      lastStored = null;
      audio?.stop();
      prefill();
      if (dialog.open) dialog.close();
      update();
    });

    return {
      launch,
      pause() {
        readCheckpoint();
        const wasRunning = clock.read().state === "running";
        clock.pause();
        if (wasRunning) writeCheckpoint();
        audio?.stop();
        update();
      },
      setSession(scope, groups, timing) {
        const nextStations = intervalStations(groups);
        // Keep existing checkpoints when none of the new rest prescriptions are set.
        const nextIdentity = nextStations.length
          ? JSON.stringify([scope, nextStations.map(({ id, set, targetDurationSeconds, targetRestSeconds }, index) => {
            if (index < nextStations.length - 1 && targetRestSeconds != null) {
              return [id, set, targetDurationSeconds ?? null, targetRestSeconds];
            }
            return targetDurationSeconds == null ? [id, set] : [id, set, targetDurationSeconds];
          })]) : "";
        const changedTiming = defaults?.workSeconds !== timing?.workSeconds || defaults?.restSeconds !== timing?.restSeconds;
        defaults = timing;
        if (nextIdentity === identity) {
          if (changedTiming && clock.read().state === "idle") prefill();
          // Use current names if the library changed without changing the timed exercises.
          for (const [index, station] of stations.entries()) station.name = nextStations[index].name;
          if (dialog.open) update();
          return;
        }
        identity = nextIdentity;
        stations = nextStations;
        context = "";
        lookup = undefined;
        expiresAt = 0;
        lastStored = undefined;
        launch.hidden = !identity;
        clock.reset();
        audio?.stop();
        if (dialog.open) dialog.close();
        prefill();
        const targetCount = stations.filter(({ targetDurationSeconds }) => targetDurationSeconds != null).length;
        workLabel.firstChild.textContent = targetCount ? "Fallback work seconds" : "Work seconds";
        workLabel.hidden = targetCount > 0 && targetCount === stations.length;
        const restCount = stations.slice(0, -1).filter(({ targetRestSeconds }) => targetRestSeconds != null).length;
        restLabel.firstChild.textContent = restCount ? "Fallback rest seconds" : "Rest seconds";
        restLabel.hidden = restCount > 0 && restCount === stations.length - 1;
        const schedule = `${stations.length} timed ${stations.length === 1 ? "set" : "sets"}`;
        const targets = workLabel.hidden ? " · every set uses its exercise's saved duration"
          : targetCount ? ` · ${targetCount} with individual duration targets` : "";
        order.textContent = schedule + targets + (restCount ? " · includes exercise rest targets" : "");
        if (identity && scope?.zone) expiresAt = reportingDayEnd(scope.zone);
        if (expiresAt && window.crypto?.subtle) {
          const pending = timerContext(nextIdentity).then((value) => {
            if (lookup !== pending) return;
            context = value;
            refreshCheckpoint();
          }).catch(() => { /* Keep the timer usable when Web Crypto is unavailable. */ }).finally(() => {
            if (lookup === pending) lookup = undefined;
          });
          lookup = pending;
        }
        update("");
      }
    };
  }

  function createRestTimer(onStart, recoveryMode) {
    const clock = createRestClock();
    const ui = node("section", "", "rest-timer");
    ui.setAttribute("aria-label", "Rest timer");
    const digits = node("output", "", "rest-time");
    digits.setAttribute("role", "timer");
    digits.setAttribute("aria-label", "Rest time remaining");
    const title = node("strong", "Rest timer");
    const readout = node("div", "", "rest-readout");
    readout.append(title, digits);
    const duration = node("input", "", "rest-duration");
    duration.type = "text";
    duration.inputMode = "numeric";
    duration.maxLength = 3;
    duration.setAttribute("data-ignore-edit", "");
    const durationLabel = label("Seconds", duration);
    const action = makeButton("Start", "button quiet");
    const reset = makeButton("Reset", "button quiet");
    const status = node("p", "", "hint rest-status");
    status.setAttribute("role", "status");
    ui.append(readout, durationLabel, action, reset, status);
    ui.hidden = true;
    const preferenceKey = "fitnesslog:rest-duration";
    let savedDuration = 90;
    try {
      savedDuration = restDuration(window.localStorage.getItem(preferenceKey)) ?? savedDuration;
    } catch { /* Timer still works if browser storage is disabled. */ }
    duration.value = String(savedDuration);
    let tick;
    const recoveryKey = recoveryMode && `fitnesslog:rest-checkpoint:v1:${recoveryMode}`;
    let identity = "";
    let context = "";
    let expiresAt = 0;
    let lookup;
    let changed = false;

    function savedCheckpoint() {
      try {
        const raw = window.sessionStorage.getItem(recoveryKey);
        if (raw && raw.length <= 1024) return JSON.parse(raw);
      } catch { /* The timer still works without browser storage. */ }
    }

    function saveCheckpoint() {
      changed = true;
      if (!context || Date.now() >= expiresAt) return;
      try {
        const snapshot = clock.snapshot();
        if (snapshot) window.sessionStorage.setItem(recoveryKey, JSON.stringify({ context, expiresAt, snapshot }));
        else if (savedCheckpoint()?.context === context) window.sessionStorage.removeItem(recoveryKey);
      } catch { /* The timer still works without browser storage. */ }
    }

    function announce(message) {
      if (status.textContent !== message) status.textContent = message;
      status.hidden = !message;
    }

    function update(message) {
      window.clearTimeout(tick);
      const { state, seconds } = clock.read();
      const time = formatRest(state === "idle" ? savedDuration : seconds);
      if (digits.textContent !== time) digits.textContent = time;
      const labels = { idle: "Start", running: "Pause", paused: "Resume", complete: "Start" };
      const label = labels[state];
      const accessibleLabel = `${label} rest timer`;
      // Replacing the label on input blur can cancel the click that should start the timer.
      if (action.textContent !== label) action.textContent = label;
      if (action.getAttribute("aria-label") !== accessibleLabel) action.setAttribute("aria-label", accessibleLabel);
      reset.hidden = state === "idle";
      ui.dataset.state = state;
      if (state === "complete") announce("Rest complete.");
      else if (typeof message === "string") announce(message);
      if (state === "running" && !ui.hidden && !document.hidden) tick = window.setTimeout(update, 250);
    }

    function saveDuration() {
      const seconds = restDuration(duration.value);
      duration.setAttribute("aria-invalid", String(seconds === null));
      if (seconds === null) {
        announce("Enter 5 to 600 seconds.");
        return false;
      }
      savedDuration = seconds;
      try {
        window.localStorage.setItem(preferenceKey, String(savedDuration));
      } catch { /* The duration remains available for this visit. */ }
      return true;
    }

    function start() {
      if (!saveDuration()) {
        duration.focus();
        return false;
      }
      onStart();
      clock.start(savedDuration);
      saveCheckpoint();
      update("Rest started.");
      return true;
    }

    function startAfterTarget(seconds) {
      if (seconds === undefined) return start();
      if (!seconds || !clock.start(seconds, 1)) return false;
      onStart();
      saveCheckpoint();
      update("Rest started.");
      return true;
    }

    function applyDuration() {
      if (saveDuration()) update("");
    }
    duration.addEventListener("change", applyDuration);
    duration.addEventListener("keydown", (event) => {
      if (event.key !== "Enter") return;
      event.preventDefault();
      applyDuration();
    });
    action.addEventListener("click", () => {
      const { state } = clock.read();
      if (state === "running") {
        clock.pause();
        saveCheckpoint();
        update("Rest paused.");
      } else if (state === "paused") {
        clock.resume();
        saveCheckpoint();
        update("Rest resumed.");
      } else start();
    });
    reset.addEventListener("click", () => {
      clock.reset();
      saveCheckpoint();
      update("Rest timer reset.");
    });
    document.addEventListener("visibilitychange", () => update());

    return {
      ui,
      startAfterTarget,
      stop() {
        if (clock.read().state === "idle") return;
        clock.reset();
        saveCheckpoint();
        update("");
      },
      startBetweenRounds(seconds) {
        const { state } = clock.read();
        if (state === "idle" || state === "complete") return startAfterTarget(seconds);
        announce(state === "paused" ? "Resume or reset the current rest timer first." : "Rest is already running.");
        return false;
      },
      clearRecovery() {
        changed = true;
        if (recoveryKey) {
          try { window.sessionStorage.removeItem(recoveryKey); } catch { /* Storage is optional. */ }
        }
        clock.reset();
        update("");
      },
      setSession(active, scope) {
        const nextIdentity = active ? JSON.stringify(scope) : "";
        ui.hidden = !active;
        if (nextIdentity !== identity) {
          identity = nextIdentity;
          context = "";
          lookup = undefined;
          changed = false;
          clock.reset();
          update("");
          if (active && recoveryKey && scope.access && scope.zone && window.crypto?.subtle) {
            expiresAt = reportingDayEnd(scope.zone);
            const pending = timerContext(nextIdentity).then((value) => {
              if (lookup !== pending) return;
              context = value;
              if (changed) saveCheckpoint();
              else {
                const saved = savedCheckpoint();
                if (saved?.context === context && saved.expiresAt === expiresAt && Date.now() < expiresAt &&
                    clock.restore(saved.snapshot)) update();
              }
            }).catch(() => { /* Keep the timer usable when Web Crypto is unavailable. */ });
            lookup = pending;
          }
        } else if (active) {
          update();
        }
      }
    };
  }

  function editor(root, picker, onEdit, {
    removeQuickExercise, removeAddedExercise, chooseExerciseSwap, undoExerciseSwap, canEditExerciseSwaps = () => true,
    restRecovery, setSaving
  } = {}) {
    let scratch = {};
    let selected = "";
    let explicitSelection = false;
    let quick = null;
    let swaps = {};
    let additions = {};
    let savedSlotsForDate = [];
    let historicalSlots = new Set();
    let lastDate;
    let planVersion = -1;
    let previousPreferred = "";
    let preview = false;
    let plannedSetIds = new Set();
    let records = {};
    let previous = new Map();
    let historyDialog;
    let activePlateDialog;
    const exerciseCards = new Map();
    const savedAdditionalLoads = new WeakMap();
    const editedResistance = new WeakSet();
    const plannedRowUpdates = new WeakMap();
    const previousSetUpdates = new WeakMap();
    const setSaveControls = new WeakMap();
    const justSavedSets = new WeakSet();
    const workoutTools = node("div", "", "workout-tools");
    const exerciseJump = createExerciseJump(root);
    const rest = createRestTimer(() => intervals.pause(), restRecovery?.mode);
    const intervalCard = (id) => [...exerciseCards].find(([, exercise]) => exercise.id === id)?.[0];
    const intervals = createIntervalTimer({
      focusSet({ id, set }) {
        const card = intervalCard(id);
        const target = card?.querySelectorAll(".set-duration")[set - 1] ?? card?.querySelector(".daily-add-set");
        target?.focus();
      },
      draftElapsed({ id, name, set }, seconds) {
        const input = intervalCard(id)?.querySelectorAll(".set-duration")[set - 1];
        if (!input || input.disabled || input.readOnly || input.closest("[hidden], [inert]")) {
          return "This set is unavailable. Check the workout before using its time.";
        }
        if (input.value !== "" || input.validity.badInput) return `${name} set ${set} already has a time.`;
        input.value = String(seconds);
        input.dispatchEvent(new Event("input", { bubbles: true }));
        return `${log.formatWorkoutDuration(seconds)} added to ${name} set ${set} in the draft.`;
      },
      stopRest: rest.stop
    });
    rest.ui.append(intervals.launch);

    function describeSet(set, perSide, previousSet = false) {
      const load = set.load == null ? "" : `${set.load} ${set.unit}`;
      const resistance = set.resistance === "external-load"
        ? load : resistanceLabels[set.resistance];
      const addedLoad = !previousSet && load && set.resistance !== "external-load" ? ` + ${load}` : "";
      return [
        previousSet && "Previous",
        !previousSet && set.plannedSetNumber && `Planned set ${set.plannedSetNumber}`,
        set.side && log.setSides[set.side],
        set.reps != null && `${set.reps} ${perSide && !set.side ? "reps per side" : "reps"}`,
        set.durationSeconds != null && log.formatWorkoutDuration(set.durationSeconds),
        set.distanceMeters != null && log.formatWorkoutDistance(set.distanceMeters),
        resistance && resistance + addedLoad,
        set.setType && log.setTypes[set.setType],
        set.rpe != null && `RPE ${set.rpe}`,
        set.rir != null && `RIR ${set.rir}`,
        set.setup
      ]
        .filter(Boolean).join(" · ");
    }

    function matchingPreviousSet(row, exercise) {
      const side = row.querySelector(".set-side").value;
      const type = row.querySelector(".set-type").value;
      const rows = [...row.parentElement.children];
      const history = previous.get(exercise.id)?.sets ?? [];
      const index = rows.indexOf(row);
      const compatible = (item) => (item.side ?? "") === side && (item.setType ?? "work") === type;
      if (row.parentElement.dataset.keepPositions !== undefined && history.some((item) => item.plannedSetNumber !== undefined)) {
        const positioned = positionedSetRows(history)[index];
        return positioned && compatible(positioned) ? positioned : undefined;
      }
      const ordinal = rows.slice(0, index).filter((item) =>
        item.querySelector(".set-side").value === side && item.querySelector(".set-type").value === type).length;
      return history.filter(compatible)[ordinal];
    }

    function canUsePrevious(row, set) {
      if (!set || row.dataset.savedIndex !== undefined) return false;
      const quantities = [...row.querySelectorAll("[data-set-quantity]")];
      if (quantities.some((input) => input.value !== "" || input.validity.badInput)) return false;
      const measurements = Object.keys(log.setQuantities).filter((field) => Object.hasOwn(set, field));
      if (!measurements.length || measurements.some((field) => !quantities.some((input) => input.dataset.setQuantity === field))) return false;
      const resistance = row.querySelector(".set-resistance");
      if (![...resistance.options].some(({ value }) => value === set.resistance)) return false;
      const load = row.querySelector(".set-load");
      if (set.resistance !== "external-load" && set.load != null) return false;
      if (set.resistance === "external-load" && (set.load == null || !["kg", "lb"].includes(set.unit))) return false;
      return load.disabled || (!load.validity.badInput && (load.value === "" ||
        (set.resistance === "external-load" && load.valueAsNumber === set.load &&
          row.querySelector(".set-load-unit").value === set.unit)));
    }

    function updateRowPrevious(row, exercise) {
      const earlier = row.querySelector(".set-previous");
      const set = matchingPreviousSet(row, exercise);
      earlier.textContent = set ? describeSet(set, exercise.perSide, true) : "";
      earlier.hidden = !set;
      row.querySelector(".set-copy-previous").hidden = !canUsePrevious(row, set);
    }

    function fillPreviousSet(row, set, focus = false) {
      editedResistance.add(row);
      row.querySelector(".set-resistance").value = set.resistance;
      if (set.resistance === "external-load") {
        row.querySelector(".set-load").value = String(set.load);
        row.querySelector(".set-load-unit").value = set.unit;
      }
      const inputs = [...row.querySelectorAll("[data-set-quantity]")].filter(
        (input) => Object.hasOwn(set, input.dataset.setQuantity));
      for (const input of inputs) input.value = String(set[input.dataset.setQuantity]);
      if (focus) inputs[0].focus({ preventScroll: true });
      const primary = inputs.find((input) => input.dataset.setQuantity === "reps") ?? inputs[0];
      primary.dispatchEvent(new Event("input", { bubbles: true }));
    }

    function bindPreviousSets(card, list, exercise, controls) {
      const copy = makeButton("Copy previous sets", "button quiet exercise-copy-previous");
      copy.setAttribute("aria-label", `Copy previous sets for ${exercise.name}`);
      copy.hidden = true;
      const status = node("p", "", "hint exercise-copy-status");
      status.setAttribute("role", "status");
      controls.append(copy, status);

      function matches() {
        return [...list.children].flatMap((row) => {
          if (editedResistance.has(row) || [".set-setup", ".set-note", ".set-rpe", ".set-rir"].some(
            (selector) => Boolean(row.querySelector(selector)?.value))) return [];
          const set = matchingPreviousSet(row, exercise);
          return canUsePrevious(row, set) ? [{ row, set }] : [];
        });
      }

      function refresh() {
        const history = previous.get(exercise.id)?.sets ?? [];
        copy.hidden = list.children.length < 2 || history.filter(hasMeasurement).length < 2;
        copy.setAttribute("aria-disabled", String(copy.hidden || !matches().length));
      }

      copy.addEventListener("click", () => {
        if (copy.hidden || copy.disabled || copy.getAttribute("aria-disabled") === "true") return;
        const pending = matches();
        for (const { row, set } of pending) fillPreviousSet(row, set);
        if (pending.length) status.textContent = `${pending.length} ${pending.length === 1 ? "set" : "sets"} copied to your draft.`;
        refresh();
      });
      list.addEventListener("input", refresh);
      list.addEventListener("change", refresh);
      previousSetUpdates.set(card, refresh);
      return refresh;
    }

    function closeHistory(restoreFocus = false) {
      if (!historyDialog) return;
      const { dialog, opener, observer } = historyDialog;
      historyDialog = null;
      observer?.disconnect();
      if (dialog.open) dialog.close();
      dialog.remove();
      if (restoreFocus && opener.isConnected) opener.focus({ preventScroll: true });
    }

    function showHistory(exercise, opener) {
      if (historyDialog || opener.hidden) return;
      const title = `Earlier sessions for ${exercise.name}`;
      const dialog = node("dialog", "", "workout-history-dialog");
      if (typeof dialog.showModal !== "function") return;
      dialog.setAttribute("aria-label", title);
      const header = node("div", "", "workout-history-header");
      const close = makeButton("Close", "button workout-history-close");
      close.autofocus = true;
      header.append(node("h2", title), close);
      const list = node("div", "", "workout-history-sessions");
      const older = makeButton("Show older sessions", "button workout-history-older");
      const sessions = earlierSessions(records, lastDate, exercise.id);
      let next = sessions.next();
      if (next.done) return;

      function showPage() {
        let firstHeading;
        for (let count = 0; count < historyPageSize && !next.done; count += 1) {
          const { date, slot, sets } = next.value;
          const group = node("section", "", "workout-history-session");
          group.dataset.date = date;
          group.dataset.slot = slot;
          const dateLabel = log.formatDate(date, { month: "short", day: "numeric", year: "numeric" });
          const heading = node("h3", dateLabel);
          heading.tabIndex = -1;
          firstHeading ??= heading;
          const slotLabel = `${slot[0].toUpperCase()}${slot.slice(1)} session`;
          const setList = node("ol", "", "workout-history-sets");
          for (const [index, set] of sets.entries()) {
            if (!hasMeasurement(set)) continue;
            const item = node("li", describeSet(set, exercise.perSide), "workout-history-set");
            item.value = index + 1;
            if (set.note) item.append(node("p", `Note: ${set.note}`, "hint workout-history-set-note"));
            setList.append(item);
          }
          group.append(heading, node("p", slotLabel, "hint"), setList);
          list.append(group);
          next = sessions.next();
        }
        older.hidden = next.done;
        return firstHeading;
      }

      close.addEventListener("click", () => closeHistory(true));
      dialog.addEventListener("close", () => { if (historyDialog?.dialog === dialog) closeHistory(true); }, { once: true });
      older.addEventListener("click", () => showPage()?.focus());
      showPage();
      dialog.append(header, list, older);
      const observer = typeof window.MutationObserver === "function" ? new window.MutationObserver(() => {
        if (root.closest("[hidden], [inert]")) closeHistory();
      }) : null;
      for (let container = root; observer && container; container = container.parentElement) {
        observer.observe(container, { attributes: true, attributeFilter: ["hidden", "inert"] });
      }
      historyDialog = { dialog, opener, observer };
      document.body.append(dialog);
      dialog.showModal();
    }

    function closePlateDialog(restoreFocus = false) {
      if (!activePlateDialog) return;
      const { dialog, opener } = activePlateDialog;
      activePlateDialog = null;
      if (dialog.open) dialog.close();
      dialog.remove();
      if (restoreFocus && opener.isConnected && !opener.closest("[hidden], [inert]")) {
        opener.focus({ preventScroll: true });
      }
    }

    function addPlateCalculator(exercise, row, loadFields, load, loadUnit, setNumber) {
      if (!canCalculatePlates(exercise)) return;
      const opener = makeButton("Plate calculator", "button quiet set-plate-calculator");
      opener.setAttribute("aria-label", `Plate calculator for ${exercise.name} set ${setNumber}`);
      opener.setAttribute("aria-haspopup", "dialog");
      opener.addEventListener("click", () => {
        if (activePlateDialog || loadFields.hidden) return;
        const unit = loadUnit.value;
        const initialWeight = load.value;
        const close = () => closePlateDialog(true);
        const dialog = createPlateDialog({ exercise, initialWeight, unit, apply(total) {
          if (!root.contains(row) || loadFields.hidden || load.disabled || load.readOnly ||
              load.closest("[hidden], [inert]") || load.value !== initialWeight || loadUnit.value !== unit) return false;
          const changed = load.value === "" || load.valueAsNumber !== total;
          if (changed) load.value = String(total);
          close();
          if (changed) load.dispatchEvent(new Event("input", { bubbles: true }));
          return true;
        }, close });
        if (!dialog) return;
        dialog.addEventListener("close", () => { if (activePlateDialog?.dialog === dialog) close(); }, { once: true });
        activePlateDialog = { dialog, opener };
        document.body.append(dialog);
        dialog.showModal();
      });
      loadFields.append(opener);
    }

    window.addEventListener?.("pagehide", () => {
      closeHistory();
      closePlateDialog();
      exerciseJump.close();
    });

    function updateProgression(progression, exercise, previousSets) {
      const { minReps, maxReps, loadStep } = exercise.progression;
      const assisted = exercise.loadMode === "assisted" || /\bassisted\b/i.test(exercise.name);
      const rule = assisted ? { minReps, maxReps } : exercise.progression;
      const measurements = log.workoutMeasurements(exercise.trackingType);
      const groups = new Map();
      for (const set of previousSets) {
        if (exercise.targetResistance && !matchesTargetResistance(set, exercise.targetResistance)) continue;
        const side = set.side ?? "";
        if (!groups.has(side)) groups.set(side, []);
        groups.get(side).push(set);
      }
      if (!groups.size) groups.set("", []);
      const labelled = groups.has("left") || groups.has("right");
      const suggestions = measurements.includes("reps")
        ? ["", ...Object.keys(log.setSides)].filter((side) => groups.has(side)).flatMap((side) => {
          const result = window.FitnessProgression?.suggest(rule, exercise.targetSets, groups.get(side));
          return result ? [{ side, ...result }] : [];
        })
        : [{
          side: "",
          message: "Rep target unavailable",
          detail: measurements.includes("distanceMeters") ? "This exercise tracks time and distance." : "This exercise tracks time."
        }];
      progression.hidden = !suggestions.length;
      if (progression.hidden) return;
      const target = progression.querySelector(".exercise-progression-target");
      const reason = progression.querySelector(".exercise-progression-reason");
      const labelSide = ({ side, targetReps }) => labelled && targetReps ? `${log.setSides[side] ?? "Unspecified"} · ` : "";
      target.textContent = suggestions.map((suggestion) => {
        const unit = exercise.perSide && !suggestion.side && suggestion.targetReps ? " · per side" : "";
        return `${labelSide(suggestion)}${suggestion.message}${unit}`;
      }).join(" / ");
      reason.textContent = suggestions.map((suggestion) => {
        const detail = [
          suggestion.detail,
          assisted && loadStep && suggestion.kind === "target-reached" && "Keep the same assistance level for this target.",
          suggestion.setup && `Previous setup · ${suggestion.setup}`
        ].filter(Boolean).join(" ");
        return detail && `${labelSide(suggestion)}${detail}`;
      }).filter(Boolean).join(" / ");
      reason.hidden = !reason.textContent;
    }

    function updateCardHistory(card, exercise) {
      const earlier = previous.get(exercise.id);
      const date = card.querySelector(".exercise-previous-date");
      date.hidden = !earlier;
      date.textContent = earlier
        ? `Last logged ${window.FitnessLog.formatDate(earlier.date, { month: "short", day: "numeric", year: "numeric" })}` : "";
      card.querySelector(".exercise-history-open").hidden = !earlier || preview;
      const progression = card.querySelector(".exercise-progression");
      if (progression) updateProgression(progression, exercise, earlier?.sets ?? []);
      for (const row of card.querySelectorAll(".set-row")) updateRowPrevious(row, exercise);
      previousSetUpdates.get(card)?.();
    }

    function updateHistory(nextRecords) {
      records = nextRecords;
      previous = previousWorkoutSets(records, lastDate, selected);
      for (const [card, exercise] of exerciseCards) updateCardHistory(card, exercise);
    }

    function rowValues(row, index, exercise) {
      const resistance = row.querySelector(".set-resistance").value;
      const values = { resistance, setup: row.querySelector(".set-setup").value };
      if (editedResistance.has(row) && row.dataset.savedIndex === undefined) values.resistanceEdited = true;
      const note = row.querySelector(".set-note").value;
      if (note) values.note = note;
      if (row.dataset.savedIndex !== undefined) values.savedIndex = Number(row.dataset.savedIndex);
      for (const input of row.querySelectorAll("[data-set-quantity]")) {
        if (input.value !== "") values[input.dataset.setQuantity] = input.valueAsNumber;
      }
      const setType = row.querySelector(".set-type").value;
      const effort = row.querySelector(".set-rpe").value;
      const reserve = row.querySelector(".set-rir")?.value;
      const side = row.querySelector(".set-side").value;
      if (setType !== "work") values.setType = setType;
      if (effort !== "") values.rpe = Number(effort);
      if (reserve != null && reserve !== "" && hasReps(values.reps)) values.rir = Number(reserve);
      if (side) values.side = side;
      const additional = savedAdditionalLoads.get(row);
      const perSet = hasSetTargets(exercise);
      const implicit = perSet && index < exercise.targetSets && !values.resistanceEdited &&
        values.savedIndex === undefined && !hasMeasurement(values);
      if (implicit) {
        values.usesPlannedLoad = true;
      } else if (resistance === "external-load") {
        const load = row.querySelector(".set-load").valueAsNumber;
        const unit = row.querySelector(".set-load-unit").value;
        const target = !perSet && exercise?.targetResistance;
        if (target && matchesTargetResistance({ resistance, load, unit }, target) &&
            values.savedIndex === undefined && !hasMeasurement(values) && !values.setup &&
            setType === "work" && effort === "" && !side) {
          // Keep implicit weight available on rerender without counting it as draft data.
          values.usesPlannedLoad = true;
        } else {
          values.load = load;
          values.unit = unit;
        }
      } else if (additional?.resistance === resistance) {
        values.load = additional.load;
        values.unit = additional.unit;
      }
      return values;
    }

    function preserve() {
      if (!selected) return;
      const session = { ...scratch[selected] };
      for (const card of root.querySelectorAll("[data-exercise]")) {
        const exercise = exerciseCards.get(card);
        const positioned = card.querySelector(".set-list")?.dataset.keepPositions !== undefined;
        const rows = [...card.querySelectorAll(".set-row")];
        const keepPositions = positioned || rows.some((row) => editedResistance.has(row) && row.dataset.savedIndex === undefined);
        session[card.dataset.exercise] = rows.map((row, index) => {
          const values = rowValues(row, index, exercise);
          if (keepPositions) values.planIndex = index;
          const located = row.dataset.plannedSetNumber !== undefined;
          if (hasMeasurement(values) && (located || (positioned && values.savedIndex === undefined))) {
            values.plannedSetNumber = positioned ? index + 1 : Number(row.dataset.plannedSetNumber);
          }
          return values;
        });
      }
      scratch[selected] = session;
    }

    function rowSetInfo(row, exercise) {
      if (preview || !selected) return null;
      const saved = records[lastDate];
      if (quick?.slot === selected) {
        const savedQuick = saved?.quickWorkout;
        if (savedQuick?.slot !== selected || !savedQuick.exercises.some(({ exerciseId }) => exerciseId === exercise.id)) return null;
      } else {
        const source = exercise.swap?.source.id ?? exercise.id;
        const savedReplacement = saved?.exerciseSwaps?.[selected]?.[source];
        if (exercise.swap?.replacement) {
          if (exercise.id === source || savedReplacement !== exercise.id) return null;
        } else if (savedReplacement || !plannedSetIds.has(exercise.id)) {
          return null;
        }
      }
      const index = [...row.parentElement.children].indexOf(row);
      const { savedIndex, setup, note, resistanceEdited, usesPlannedLoad, ...values } = rowValues(row, index, exercise);
      const inputs = row.querySelectorAll("[data-set-quantity], .set-load:not(:disabled)");
      let measure;
      if (hasMeasurement(values) && [...inputs].every((input) => input.validity.valid)) {
        try { measure = log.normalizeSet(values); } catch { /* The full form shows detailed validation. */ }
      }
      return { date: lastDate, slot: selected, exerciseId: exercise.id, name: exercise.name, index, savedIndex, measure, row };
    }

    function refreshSetSave(row) {
      const controls = setSaveControls.get(row);
      if (!controls) return;
      const info = rowSetInfo(row, controls.exercise);
      const state = info && setSaving.status(info);
      controls.button.hidden = !state;
      controls.button.setAttribute("aria-disabled", String(!state?.enabled));
      controls.message.hidden = !state?.message;
      if (!state) return;
      if (controls.button.textContent !== state.label) controls.button.textContent = state.label;
      controls.button.setAttribute("aria-label", `${state.label} · ${info.name} set ${info.index + 1}`);
      if (controls.message.textContent !== (state.message ?? "")) controls.message.textContent = state.message ?? "";
    }

    function refreshSetSaves() {
      if (setSaving) for (const row of root.querySelectorAll(".set-row")) refreshSetSave(row);
    }

    function quantityLabel(field, exercise, setNumber, side) {
      const description = field === "reps" && exercise.perSide && !side ? "reps per side" : quantityNames[field].label;
      return `Set ${setNumber} ${description}`;
    }

    function updateQuantityLabel(input, exercise, setNumber, side) {
      const title = quantityLabel(input.dataset.setQuantity, exercise, setNumber, side);
      input.parentElement.firstChild.textContent = title;
      input.setAttribute("aria-label", `${exercise.name} ${title.toLowerCase()}`);
    }

    function quantityInput(field, exercise, values, setNumber) {
      const { className, inputMode } = quantityNames[field];
      const input = node("input", "", className);
      input.type = "number";
      input.inputMode = inputMode;
      input.dataset.setQuantity = field;
      input.min = input.step = field === "distanceMeters" ? "0.1" : "1";
      input.max = String(log.setQuantities[field]);
      input.placeholder = "—";
      input.value = values?.[field] ?? "";
      label(quantityLabel(field, exercise, setNumber, values?.side), input);
      updateQuantityLabel(input, exercise, setNumber, values?.side);
      return input;
    }

    function setRow(exercise, fields, values, index, list, add, onSetsChanged) {
      const item = node("div", "", "set-row");
      if (Number.isInteger(values?.savedIndex)) item.dataset.savedIndex = String(values.savedIndex);
      if (Number.isInteger(values?.plannedSetNumber)) item.dataset.plannedSetNumber = String(values.plannedSetNumber);
      const perSet = hasSetTargets(exercise);
      if (values?.resistanceEdited) editedResistance.add(item);
      if (values?.resistance !== "external-load" && Number.isFinite(values?.load) && ["kg", "lb"].includes(values.unit)) {
        const { resistance, load, unit } = values;
        savedAdditionalLoads.set(item, { resistance, load, unit });
      }
      const setNumber = index + 1;
      const quantities = fields.map((field) => quantityInput(field, exercise, values, setNumber));
      const resistance = node("select", "", "set-resistance touch-select");
      const target = perSet && setNumber > exercise.targetSets ? undefined : plannedSetTarget(exercise, setNumber).targetResistance;
      const defaults = values && !values.usesPlannedLoad ? values : target;
      const allowsBands = exercise.bandCue || exercise.equipmentGroup === "minimal_equipment" || exercise.archived;
      const allowsWeight = exercise.loaded || exercise.equipmentGroup === "full_gym" ||
        (!exercise.demo && exercise.equipmentGroup === "minimal_equipment") || exercise.archived;
      for (const [value, name] of resistanceOptions) {
        if (value === "bodyweight" || value === values?.resistance || value === target?.resistance ||
            (value === "external-load" ? allowsWeight : allowsBands)) resistance.add(new Option(name, value));
      }
      resistance.value = defaults?.resistance ?? defaultSetResistance(exercise);
      resistance.setAttribute("aria-label", `${exercise.name} set ${setNumber} resistance`);
      const load = node("input", "", "set-load");
      load.type = "number";
      load.inputMode = "decimal";
      load.min = "0";
      load.max = "2500";
      load.step = "any";
      load.value = defaults?.load ?? "";
      const loadUnit = node("select", "", "set-load-unit");
      loadUnit.add(new Option("kg", "kg"));
      loadUnit.add(new Option("lb", "lb"));
      loadUnit.value = defaults?.unit ?? window.FitnessLog.unit("weight");
      load.setAttribute("aria-label", `${exercise.name} set ${setNumber} weight`);
      loadUnit.setAttribute("aria-label", `${exercise.name} set ${setNumber} weight unit`);
      const loadFields = node("div", "", "set-load-fields");
      loadFields.append(label("Weight", load), label("Unit", loadUnit));
      addPlateCalculator(exercise, item, loadFields, load, loadUnit, setNumber);
      function updateLoad() {
        loadFields.hidden = resistance.value !== "external-load";
        load.required = !loadFields.hidden && quantities.some((input) => input.value !== "");
        load.disabled = loadFields.hidden;
        loadUnit.disabled = loadFields.hidden;
      }
      resistance.addEventListener("change", () => {
        editedResistance.add(item);
        updateLoad();
        updateRowPrevious(item, exercise);
      });
      const changeLoad = () => {
        editedResistance.add(item);
        updateRowPrevious(item, exercise);
      };
      load.addEventListener("input", changeLoad);
      loadUnit.addEventListener("change", changeLoad);
      const setup = node("input", "", "set-setup");
      setup.type = "text";
      setup.maxLength = 120;
      setup.placeholder = exercise.setupPlaceholder ?? "e.g. grip, range, or tempo";
      setup.value = values?.setup ?? "";
      setup.setAttribute("aria-label", `${exercise.name} set ${setNumber} setup`);
      const remove = makeButton("×", "button set-remove");
      remove.setAttribute("aria-label", `Remove ${exercise.name} set ${setNumber}`);
      remove.addEventListener("click", () => {
        const rows = [...list.children];
        const index = rows.indexOf(item);
        const lastSavedPosition = rows.findLastIndex((row) => row.dataset.setWritePosition !== undefined ||
          (row.dataset.plannedSetNumber !== undefined && row.dataset.savedIndex !== undefined));
        if (lastSavedPosition >= 0 && (index <= lastSavedPosition || (perSet && index < exercise.targetSets))) {
          // Clearing a row keeps the remaining saved sets in their original positions.
          rows[index] = setRow(exercise, fields, null, index, list, add, onSetsChanged);
          item.remove();
          list.replaceChildren(...rows);
        } else {
          item.remove();
        }
        if (!list.children.length) list.append(setRow(exercise, fields, null, 0, list, add, onSetsChanged));
        add.disabled = list.children.length >= 8;
        renumber(list, exercise);
        onSetsChanged?.();
        onEdit();
        add.focus({ preventScroll: true });
      });
      const resistanceLabel = label("Resistance", resistance);
      resistanceLabel.hidden = resistance.options.length === 1 && resistance.value === "bodyweight";
      const setupLabel = label("Setup note · optional", setup);
      const setType = node("select", "", "set-type");
      for (const [value, name] of Object.entries(log.setTypes)) setType.add(new Option(name, value));
      setType.value = values?.setType ?? "work";
      setType.setAttribute("aria-label", `${exercise.name} set ${setNumber} type`);
      const side = node("select", "", "set-side");
      side.add(new Option("Unspecified", ""));
      for (const [value, name] of Object.entries(log.setSides)) side.add(new Option(name, value));
      side.value = values?.side ?? "";
      side.setAttribute("aria-label", `${exercise.name} set ${setNumber} side`);
      const sideLabel = label("Side", side);
      sideLabel.className = "set-side-field";
      const showSide = exercise.perSide || exercise.laterality === "unilateral" || Boolean(values?.side);
      const rpe = node("select", "", "set-rpe");
      rpe.add(new Option("Unlogged", ""));
      for (let half = 2; half <= 20; half += 1) rpe.add(new Option(String(half / 2), String(half / 2)));
      rpe.value = values?.rpe ?? "";
      rpe.setAttribute("aria-label", `${exercise.name} set ${setNumber} RPE`);
      const extras = node("div", "", "fields details-fields");
      extras.append(label("Set type", setType), label("Effort (RPE) · optional", rpe));
      if (!showSide) extras.append(sideLabel);
      const reps = quantities.find((input) => input.dataset.setQuantity === "reps");
      const rir = reps ? node("select", "", "set-rir") : null;
      if (rir) {
        rir.add(new Option("Unlogged", ""));
        for (let count = 0; count <= 10; count += 1) rir.add(new Option(String(count), String(count)));
        rir.value = values?.rir ?? "";
        rir.setAttribute("aria-label", `${exercise.name} set ${setNumber} reps in reserve (RIR)`);
        extras.append(label("Reps in reserve (RIR) · optional", rir));
      }
      const details = node("div", "", "set-details");
      details.id = `set-details-${exercise.id}-${setNumber}`;
      details.hidden = !setup.value;
      const noteGuidance = "Save the set with the workout to keep its note.";
      const note = node("textarea", "", "set-note");
      note.rows = 2;
      note.maxLength = log.setNoteLimit;
      note.value = values?.note ?? "";
      const noteHint = node("p", noteGuidance, "hint set-note-hint");
      noteHint.id = `${details.id}-note-hint`;
      note.setAttribute("aria-describedby", noteHint.id);
      const noteSummary = node("p", "", "hint set-note-summary");
      details.append(setupLabel, label("Set note", note), noteHint, extras);
      function updateNote() {
        const { text, problem } = setNoteValue(note.value);
        const needsMeasurement = text && !quantities.some((input) => input.value !== "" && input.validity.valid);
        const error = problem ?? (needsMeasurement ? setNoteMeasurementHint : "");
        note.setCustomValidity(error);
        noteHint.textContent = error || noteGuidance;
        noteHint.classList.toggle("error", Boolean(error));
        if (error) note.setAttribute("aria-invalid", "true");
        else note.removeAttribute("aria-invalid");
        noteSummary.textContent = text && !problem ? `Note: ${text}` : "";
        noteSummary.hidden = !details.hidden || !noteSummary.textContent;
      }
      note.addEventListener("input", updateNote);
      const summary = node("p", "", "hint set-metadata-summary");
      function updateSummary() {
        const tags = [!showSide && log.setSides[side.value], setType.value !== "work" && log.setTypes[setType.value], rpe.value && `RPE ${rpe.value}`,
          rir && !rir.parentElement.hidden && rir.value !== "" && `RIR ${rir.value}`];
        summary.textContent = tags.filter(Boolean).join(" · ");
        summary.hidden = !details.hidden || !summary.textContent;
      }
      function updateRir() {
        if (!rir) return;
        const hidden = !hasReps(reps.valueAsNumber);
        rir.disabled = hidden;
        rir.parentElement.hidden = hidden;
      }
      setType.addEventListener("change", () => {
        for (const row of list.children) updateRowPrevious(row, exercise);
        updateSummary();
      });
      rpe.addEventListener("change", updateSummary);
      rir?.addEventListener("change", updateSummary);
      side.addEventListener("change", () => {
        renumber(list, exercise);
        updateSummary();
      });
      for (const input of quantities) {
        input.addEventListener("input", () => {
          updateLoad();
          if (input === reps) {
            updateRir();
            updateSummary();
          }
          updateNote();
          updateRowPrevious(item, exercise);
        });
      }
      const setupButton = makeButton("Setup", "button quiet set-setup-button");
      setupButton.setAttribute("aria-controls", details.id);
      setupButton.setAttribute("aria-expanded", String(!details.hidden));
      setupButton.addEventListener("click", () => {
        details.hidden = !details.hidden;
        setupButton.setAttribute("aria-expanded", String(!details.hidden));
        updateSummary();
        updateNote();
        if (!details.hidden) setup.focus();
      });
      note.addEventListener("invalid", () => {
        if (!details.hidden) return;
        details.hidden = false;
        setupButton.setAttribute("aria-expanded", "true");
        updateSummary();
        updateNote();
      });
      updateLoad();
      updateRir();
      updateSummary();
      updateNote();
      const main = node("div", "", `set-main${resistanceLabel.hidden ? " set-main-bodyweight" : ""}`);
      main.append(quantities[0].parentElement, resistanceLabel, setupButton, remove);
      if (showSide) main.append(sideLabel);
      const copyPrevious = makeButton("Use previous", "button quiet set-copy-previous");
      copyPrevious.hidden = true;
      copyPrevious.setAttribute("aria-label", `Use previous values for ${exercise.name} set ${setNumber}`);
      copyPrevious.addEventListener("click", () => {
        if (copyPrevious.hidden || copyPrevious.disabled) return;
        const set = matchingPreviousSet(item, exercise);
        if (!canUsePrevious(item, set)) return;
        fillPreviousSet(item, set, true);
      });
      const previousRow = node("div", "", "set-previous-row");
      previousRow.append(node("p", "", "hint set-previous"), copyPrevious);
      if (setSaving) {
        const button = makeButton("Save set", "button quiet set-save");
        button.hidden = true;
        const message = node("p", "", "hint set-save-status");
        message.setAttribute("role", "status");
        message.hidden = true;
        button.addEventListener("click", () => {
          if (button.hidden || button.getAttribute("aria-disabled") === "true") return;
          const info = rowSetInfo(item, exercise);
          if (info) setSaving.save(info);
        });
        setSaveControls.set(item, { button, message, exercise });
        previousRow.append(button, message);
      }
      if (perSet) {
        const targetHint = node("p", "", "hint set-planned-target");
        const describedControls = [...quantities, resistance, load, loadUnit];
        let currentNumber = setNumber;
        function updateTarget(number) {
          const planned = number <= exercise.targetSets;
          const description = planned ? describePlannedSet(exercise, number) : "";
          targetHint.id = `set-plan-${exercise.id}-${number}`;
          targetHint.hidden = !description;
          targetHint.textContent = description ? `Target: ${description}` : "";
          for (const control of describedControls) {
            if (description) control.setAttribute("aria-describedby", targetHint.id);
            else control.removeAttribute("aria-describedby");
          }
          if (planned && number !== currentNumber && item.dataset.savedIndex === undefined &&
              !editedResistance.has(item) && !quantities.some((input) => input.value !== "" || input.validity.badInput)) {
            const next = plannedSetTarget(exercise, number).targetResistance;
            const value = next?.resistance ?? defaultSetResistance(exercise);
            if (![...resistance.options].some((option) => option.value === value)) {
              resistance.add(new Option(resistanceLabels[value], value));
            }
            resistance.value = value;
            load.value = next?.load ?? "";
            loadUnit.value = next?.unit ?? log.unit("weight");
            resistanceLabel.hidden = resistance.options.length === 1 && resistance.value === "bodyweight";
            main.classList.toggle("set-main-bodyweight", resistanceLabel.hidden);
            updateLoad();
          }
          currentNumber = number;
        }
        updateTarget(setNumber);
        plannedRowUpdates.set(item, updateTarget);
        item.append(targetHint);
      }
      item.append(main, ...quantities.slice(1).map((input) => input.parentElement), loadFields, details, summary, noteSummary, previousRow);
      return item;
    }

    function renumber(list, exercise) {
      [...list.children].forEach((row, i) => {
        const number = i + 1;
        const side = row.querySelector(".set-side");
        for (const input of row.querySelectorAll("[data-set-quantity]")) updateQuantityLabel(input, exercise, number, side.value);
        side.setAttribute("aria-label", `${exercise.name} set ${number} side`);
        row.querySelector(".set-resistance").setAttribute("aria-label", `${exercise.name} set ${number} resistance`);
        row.querySelector(".set-setup").setAttribute("aria-label", `${exercise.name} set ${number} setup`);
        row.querySelector(".set-type").setAttribute("aria-label", `${exercise.name} set ${number} type`);
        row.querySelector(".set-rpe").setAttribute("aria-label", `${exercise.name} set ${number} RPE`);
        row.querySelector(".set-rir")?.setAttribute("aria-label", `${exercise.name} set ${number} reps in reserve (RIR)`);
        const details = row.querySelector(".set-details");
        details.id = `set-details-${exercise.id}-${number}`;
        row.querySelector(".set-setup-button").setAttribute("aria-controls", details.id);
        const noteHint = row.querySelector(".set-note-hint");
        noteHint.id = `${details.id}-note-hint`;
        row.querySelector(".set-note").setAttribute("aria-describedby", noteHint.id);
        row.querySelector(".set-load").setAttribute("aria-label", `${exercise.name} set ${number} weight`);
        row.querySelector(".set-load-unit").setAttribute("aria-label", `${exercise.name} set ${number} weight unit`);
        row.querySelector(".set-plate-calculator")?.setAttribute("aria-label", `Plate calculator for ${exercise.name} set ${number}`);
        row.querySelector(".set-remove").setAttribute("aria-label", `Remove ${exercise.name} set ${number}`);
        row.querySelector(".set-copy-previous").setAttribute("aria-label", `Use previous values for ${exercise.name} set ${number}`);
        plannedRowUpdates.get(row)?.(number);
        updateRowPrevious(row, exercise);
        refreshSetSave(row);
      });
    }

    function renderExerciseCard(exercise, dose = exercise.dose, onSetsChanged, quickChoice = false, addedChoice = false) {
      const card = node("section", "", "exercise-log");
      card.dataset.exercise = exercise.id;
      const { swap } = exercise;
      if (swap) card.dataset.plannedExercise = swap.source.id;
      const head = node("div", "", "daily-exercise-head");
      const heading = node(onSetsChanged ? "h4" : "h3", exercise.name, "workout-exercise-title");
      heading.tabIndex = -1;
      head.append(heading);
      if (dose) head.append(node("p", dose, "daily-dose"));
      const prescribedRest = restTarget(exercise.targetRestSeconds);
      if ((preview || (rest.ui.hidden && !onSetsChanged)) && prescribedRest !== undefined) {
        head.append(node("p", prescribedRest ? `Rest ${formatRest(prescribedRest)}` : "Skip rest", "hint"));
      }
      card.append(head);
      const perSet = hasSetTargets(exercise);
      const plannedResistance = !perSet && library.targetResistanceLabel?.(exercise.targetResistance);
      if (plannedResistance) card.append(node("p", `Planned resistance: ${plannedResistance}`, "hint exercise-target-resistance"));
      if (perSet && preview) {
        const targets = node("ol", "", "hint planned-set-targets");
        targets.setAttribute("aria-label", `Planned sets for ${exercise.name}`);
        for (let number = 1; number <= exercise.targetSets; number += 1) {
          const description = describePlannedSet(exercise, number);
          if (description) targets.append(node("li", `Set ${number}: ${description}`));
        }
        if (targets.children.length) card.append(targets);
      }
      if (swap?.replacement) {
        const note = swap.archived ? `Replacement for ${swap.source.name}`
          : swap.applied ? `Replaces ${swap.source.name}` : `Saved replacement · ${swap.replacement.name}`;
        card.append(node("p", note, "hint exercise-swap-note"));
      }
      card.append(window.WorkoutPlan.renderDemo(exercise));
      if (preview && !exercise.progression) return card;
      exerciseCards.set(card, exercise);
      const historyControls = node("div", "", "exercise-history-controls");
      const historyButton = makeButton("Earlier sessions", "button quiet exercise-history-open");
      historyButton.setAttribute("aria-label", `Earlier sessions for ${exercise.name}`);
      historyButton.setAttribute("aria-haspopup", "dialog");
      historyButton.addEventListener("click", () => showHistory(exercise, historyButton));
      historyControls.append(node("p", "", "hint exercise-previous-date"), historyButton);
      card.append(historyControls);
      if (exercise.progression) {
        const progression = node("div", "", "exercise-progression");
        progression.append(node("p", "", "exercise-progression-target"), node("p", "", "hint exercise-progression-reason"));
        card.append(progression);
      }
      if (preview) {
        updateCardHistory(card, exercise);
        return card;
      }
      const list = node("div", "", "set-list");
      const add = makeButton("Add set", "button quiet daily-add-set");
      add.setAttribute("aria-label", `Add set for ${exercise.name}`);
      let refreshSetRest;
      const refreshPreviousSets = bindPreviousSets(card, list, exercise, historyControls);
      const onRowsChanged = () => {
        onSetsChanged?.();
        refreshSetRest?.();
        refreshPreviousSets();
        refreshSetSaves();
      };
      const saved = scratch[selected]?.[exercise.id] ?? [];
      const hasSavedPositions = saved.some((set) => set.plannedSetNumber !== undefined);
      if (perSet || hasSavedPositions) list.dataset.keepPositions = "";
      const initial = hasSavedPositions && !saved.some((set) => set.planIndex !== undefined)
        ? positionedSetRows(saved) : saved;
      const loggedFields = Object.keys(log.setQuantities).filter((key) => saved.some((set) => Object.hasOwn(set, key)));
      const historicalSets = exercise.archived && quickChoice && !loggedFields.length ? previous.get(exercise.id)?.sets ?? [] : [];
      const historicalFields = Object.keys(log.setQuantities).filter((key) => historicalSets.some((set) => Object.hasOwn(set, key)));
      const defaults = exercise.archived && (loggedFields.length || historicalFields.length)
        ? historicalFields : log.workoutMeasurements(exercise.trackingType);
      const fields = [...new Set(defaults.concat(loggedFields))];
      const target = exercise.targetSets ?? 1;
      const rowCount = perSet || hasSavedPositions || onSetsChanged ? Math.max(initial.length, target) : initial.length || target;
      for (let index = 0; index < rowCount; index += 1) {
        list.append(setRow(exercise, fields, initial[index], index, list, add, onRowsChanged));
      }
      add.disabled = list.children.length >= 8;
      add.addEventListener("click", () => {
        if (list.children.length >= 8) return;
        const last = list.lastElementChild;
        const setup = last.querySelector(".set-setup").value;
        const values = perSet && list.children.length < target ? { setup, usesPlannedLoad: true } : {
          setup,
          resistance: last.querySelector(".set-resistance").value,
          load: last.querySelector(".set-load").value,
          unit: last.querySelector(".set-load-unit").value
        };
        const row = setRow(exercise, fields, values, list.children.length, list, add, onRowsChanged);
        list.append(row);
        updateRowPrevious(row, exercise);
        add.disabled = list.children.length >= 8;
        onRowsChanged();
        row.querySelector("[data-set-quantity]").focus();
      });
      const footer = node("div", "", "exercise-set-actions");
      footer.append(add);
      if (!rest.ui.hidden && !onSetsChanged) {
        if (prescribedRest === 0) {
          footer.append(node("span", "Skip rest", "hint"));
        } else {
          refreshSetRest = bindSetRest(card, list, footer, exercise, prescribedRest);
        }
      }
      const onRemove = quickChoice ? removeQuickExercise : addedChoice ? removeAddedExercise : undefined;
      if (onRemove) {
        const slot = selected;
        const style = quickChoice ? "quick-remove-exercise" : "session-remove-exercise";
        const remove = makeButton("Remove exercise", `button quiet ${style}`);
        remove.setAttribute("aria-label", `Remove ${exercise.name} from this workout`);
        remove.addEventListener("click", () => {
          if (quickChoice) onRemove(exercise.id);
          else onRemove(exercise.id, slot);
        });
        footer.append(remove);
      }
      const editableSwap = swap?.canReplace && canEditExerciseSwaps();
      if (editableSwap && chooseExerciseSwap) {
        const replace = makeButton("Replace exercise", "button quiet exercise-swap-replace");
        replace.setAttribute("aria-label", `Replace ${exercise.name} for this workout`);
        replace.setAttribute("aria-haspopup", "dialog");
        replace.addEventListener("click", () => chooseExerciseSwap(swap.source, swapContext(exercise), replace));
        footer.append(replace);
      }
      if (editableSwap && swap.replacement && undoExerciseSwap) {
        const undo = makeButton("Undo replacement", "button quiet exercise-swap-undo");
        undo.setAttribute("aria-label", `Restore ${swap.source.name} for this workout`);
        undo.addEventListener("click", () => undoExerciseSwap(swap.source.id, swapContext(exercise), undo));
        footer.append(undo);
      }
      card.append(list, footer);
      updateCardHistory(card, exercise);
      return card;
    }

    function setEntered(row) {
      const valid = (input) => input.value !== "" && input.validity.valid;
      const measurements = [...row.querySelectorAll("[data-set-quantity]")];
      return measurements.some(valid) && measurements.every((input) => input.validity.valid) &&
        (row.querySelector(".set-resistance").value !== "external-load" || valid(row.querySelector(".set-load")));
    }

    function bindSetRest(card, list, footer, exercise, target) {
      const start = makeButton("", "button quiet set-rest");
      const duration = target ? ` (${formatRest(target)})` : "";
      const started = new WeakSet();
      let enteredRow;

      function eligible(row) {
        return row && list.contains(row) && (row.dataset.savedIndex === undefined || justSavedSets.has(row)) && setEntered(row);
      }

      function update(row = enteredRow) {
        const rows = [...list.children];
        enteredRow = eligible(row) ? row : rows.findLast((candidate) => !started.has(candidate) && eligible(candidate));
        const setNumber = rows.indexOf(enteredRow) + 1;
        const didStart = started.has(enteredRow);
        const label = enteredRow ? (didStart ? "Rest started" : "Rest") : `Start rest${duration}`;
        const subject = `${exercise.name}${enteredRow ? ` set ${setNumber}` : ""}`;
        if (start.textContent !== label) start.textContent = label;
        start.setAttribute("aria-label", didStart ? `Rest started after ${subject}` : `Start rest after ${subject}${duration}`);
        start.setAttribute("aria-disabled", String(didStart));
        const host = enteredRow?.querySelector(".set-previous-row") ?? footer;
        if (start.parentElement !== host) host.append(start);
      }

      start.addEventListener("click", () => {
        if (!enteredRow) {
          rest.startAfterTarget(target);
        } else if (!started.has(enteredRow) && eligible(enteredRow) && rest.startAfterTarget(target)) {
          started.add(enteredRow);
          update();
        }
      });
      function updateFromInput(event) {
        const row = event.target.closest(".set-row");
        if (row) update(row);
      }
      card.addEventListener("input", updateFromInput);
      card.addEventListener("change", updateFromInput);
      update();
      return update;
    }

    function renderSuperset(exercises, number) {
      const name = `Superset ${number}`;
      const group = node("section", "", "workout-superset");
      group.setAttribute("aria-label", name);
      const heading = node("div", "", "workout-superset-heading");
      heading.append(node("h3", name), node("p", exercises.map(({ name }) => name).join(" → "), "hint"));
      const cards = exercises.map((exercise) => renderExerciseCard(exercise, exercise.dose, () => updateGuide()));
      group.append(heading, ...cards);
      if (preview) return group;

      const guide = node("div", "", "superset-guide");
      const next = makeButton("", "button quiet superset-next");
      const start = makeButton("", "button quiet superset-rest");
      guide.append(next, start);
      let destination;
      let roundRest;
      let roundRows;
      const restedRounds = new WeakMap();
      function roundRested() {
        const previous = restedRounds.get(roundRows[0]);
        return previous?.length === roundRows.length && previous.every((row, index) => row === roundRows[index]);
      }
      next.addEventListener("click", () => destination?.focus());
      start.addEventListener("click", () => {
        updateGuide();
        if (guide.hidden || start.hidden || roundRested()) return;
        if (rest.startBetweenRounds(roundRest)) {
          restedRounds.set(roundRows[0], roundRows);
          updateGuide();
        }
      });

      function updateGuide(editedRow = guide.parentElement) {
        const lists = cards.map((card) => [...card.querySelectorAll(".set-row")]);
        const rounds = Array.from({ length: Math.max(...lists.map(({ length }) => length)) }, (_, index) =>
          lists.flatMap((rows, position) => {
            const row = rows[index];
            return row ? [{ row, exercise: exercises[position], entered: setEntered(row) }] : [];
          }));
        let current = rounds.findIndex((round) => round.some(({ row }) => row === editedRow));
        if (current < 0) {
          const started = (round) => round.some(({ entered }) => entered);
          current = rounds.findIndex((round) => started(round) && round.some(({ entered }) => !entered));
          if (current < 0) current = rounds.findLastIndex(started);
          editedRow = rounds[current]?.findLast(({ entered }) => entered).row;
        }
        const round = rounds[current] ?? [];
        const position = round.findIndex(({ row }) => row === editedRow);
        if (!round[position]?.entered) {
          guide.hidden = true;
          return;
        }

        const inRound = [...round.slice(position + 1), ...round.slice(0, position)].find(({ entered }) => !entered);
        const remaining = rounds.findIndex((items) => items.some(({ entered }) => !entered));
        const upcoming = inRound ?? rounds[remaining]?.find(({ entered }) => !entered);
        destination = upcoming?.row.querySelector("[data-set-quantity]");
        next.hidden = !destination;
        if (upcoming) {
          const label = inRound ? `Next: ${upcoming.exercise.name}` : `Round ${remaining + 1}: ${upcoming.exercise.name}`;
          if (next.textContent !== label) next.textContent = label;
        }
        roundRest = restTarget(round.at(-1)?.exercise.targetRestSeconds);
        roundRows = round.map(({ row }) => row);
        start.hidden = Boolean(inRound) || rest.ui.hidden || roundRest === 0;
        if (!start.hidden) {
          const didStart = roundRested();
          const label = didStart ? `Rest started after round ${current + 1}` :
            `Rest after round ${current + 1}${roundRest ? ` (${formatRest(roundRest)})` : ""}`;
          if (start.textContent !== label) start.textContent = label;
          start.setAttribute("aria-disabled", String(didStart));
        }
        guide.hidden = next.hidden && start.hidden;
        if (guide.parentElement !== editedRow) editedRow.append(guide);
      }

      function updateFromInput(event) {
        const row = event.target.closest(".set-row");
        if (row) updateGuide(row);
      }
      group.addEventListener("input", updateFromInput);
      group.addEventListener("change", updateFromInput);
      updateGuide();
      return group;
    }

    function rebuildPicker(recordedDays) {
      picker.replaceChildren(new Option("No workout selected", ""));
      for (const day of library.weekdays) {
        const quickSlot = quick?.slot === day;
        const session = quickSlot ? null : plan.sessionFor(day, lastDate);
        const savedSwap = !preview && Object.hasOwn(swaps, day);
        if (!quickSlot && !session && !recordedDays.includes(day) && !savedSwap) continue;
        const weekday = day.charAt(0).toUpperCase() + day.slice(1);
        const name = quickSlot ? "Quick workout" : session?.name ?? "recorded workout";
        picker.add(new Option(`${weekday} · ${name}`, day));
      }
      picker.value = selected;
    }

    function hasSession(slot, date = lastDate) {
      return slot && (slot === quick?.slot || scratch[slot] || Object.hasOwn(swaps, slot) || plan.sessionFor(slot, date));
    }

    function dateSessions() {
      if (preview) return [];
      const logged = new Set([...savedSlotsForDate, ...Object.keys(swaps)]);
      for (const [slot, session] of Object.entries(scratch)) {
        if (Object.values(session).some((sets) => sets.some(hasMeasurement))) logged.add(slot);
      }
      return library.weekdays.filter((slot) => logged.has(slot) || slot === previousPreferred
        || slot === quick?.slot || slot === selected).map((slot) => {
        const label = `${slot[0].toUpperCase()}${slot.slice(1)} slot`;
        const showRoutineName = !historicalSlots.has(slot) && (slot === previousPreferred || !logged.has(slot));
        const name = slot === quick?.slot ? "Quick workout"
          : showRoutineName ? plan.sessionFor(slot, lastDate)?.name : "";
        return { slot, label: name ? `${name} · ${label}` : label };
      });
    }

    function assignedExerciseIds(slot, session = plan.sessionFor(slot, lastDate)) {
      return [...(session?.exercises ?? []).map(({ id }) => id), ...Object.values(swaps[slot] ?? {})];
    }

    function selectableAddition(id) {
      return typeof id === "string" && /^[a-z][a-z0-9-]{0,47}$/.test(id) && !library.getExercise(id).archived;
    }

    function additionOptions() {
      if (preview || !selected || selected === quick?.slot) return null;
      const session = plan.sessionFor(selected, lastDate);
      if (!session) return null;
      preserve();
      const performed = Object.entries(scratch[selected] ?? {}).filter(([, sets]) => sets.some(hasMeasurement));
      const picked = additions[selected] ?? [];
      const reserved = new Set([...performed.map(([id]) => id), ...picked]);
      return {
        slot: selected, date: lastDate, routineId: session.routineId,
        excluded: new Set([...assignedExerciseIds(selected, session), ...reserved]),
        atCapacity: reserved.size >= log.maxWorkoutExercises
      };
    }

    function restoreAdditions(saved) {
      additions = {};
      for (const slot of library.weekdays) {
        if (slot === quick?.slot || !Array.isArray(saved?.[slot])) continue;
        const session = plan.sessionFor(slot, lastDate);
        if (!session) continue;
        const assigned = new Set(assignedExerciseIds(slot, session));
        const eligible = [...new Set(saved[slot].filter((id) => !assigned.has(id) && selectableAddition(id)))];
        if (eligible.length) additions[slot] = eligible.slice(0, log.maxWorkoutExercises);
      }
    }

    function swapContext(currentExercise) {
      preserve();
      const recordedIds = Object.keys(scratch[selected] ?? {}).filter((id) => scratch[selected][id].some(hasMeasurement));
      const selectedIds = [...new Set([...assignedExerciseIds(selected), ...(additions[selected] ?? [])])];
      return { slot: selected, currentExercise, selectedIds, recordedIds };
    }

    function replacementTargets(source, replacement) {
      const { targetSets, targetReps } = source;
      const measurements = log.workoutMeasurements(source.trackingType);
      if (measurements.join("/") === log.workoutMeasurements(replacement.trackingType).join("/")) {
        const targetDurationSeconds = measurements.includes("durationSeconds")
          ? workDurationTarget(source.targetDurationSeconds) : undefined;
        const compatibleTargets = source.setTargets?.flatMap(({ setNumber, reps, durationSeconds }) => {
          const fields = {
            ...(reps !== undefined && measurements.includes("reps") && { reps }),
            ...(durationSeconds !== undefined && measurements.includes("durationSeconds") && { durationSeconds })
          };
          return Object.keys(fields).length ? [{ setNumber, ...fields }] : [];
        });
        if (compatibleTargets?.length) {
          return { targetReps, targetDurationSeconds, setTargets: compatibleTargets,
            dose: `${targetSets} ${targetSets === 1 ? "planned set" : "planned sets"}` };
        }
        if (targetDurationSeconds !== undefined) {
          return { targetDurationSeconds, dose: library.routineDose(replacement, targetSets, undefined, undefined, targetDurationSeconds) };
        }
        if (Number.isInteger(targetReps)) return { dose: library.routineDose(replacement, targetSets, targetReps) };
        if (!source.progression) return { dose: source.dose };
      }
      return { dose: `${targetSets} ${targetSets === 1 ? "set" : "sets"}` };
    }

    function plannedExercises(sources, replacements) {
      if (!chooseExerciseSwap && !undoExerciseSwap && !Object.keys(replacements).length) return sources;
      const used = new Set(sources.map(({ id }) => id));
      return sources.map((source) => {
        const id = Object.hasOwn(replacements, source.id) ? replacements[source.id] : undefined;
        const replacement = id ? { ...library.getExercise(id), id } : null;
        const applied = Boolean(replacement && !used.has(id));
        const swap = { source, replacement, applied, canReplace: true };
        if (!applied) return { ...source, swap };
        used.add(id);
        return {
          ...replacement, swap, progression: undefined, targetSets: source.targetSets,
          pairedWithNext: source.pairedWithNext, targetRestSeconds: source.targetRestSeconds,
          targetDurationSeconds: undefined, targetResistance: undefined, ...replacementTargets(source, replacement)
        };
      });
    }

    function render() {
      closeHistory();
      closePlateDialog();
      exerciseJump.close();
      plan.disposeDemos(root);
      root.replaceChildren();
      exerciseCards.clear();
      root.hidden = !selected;
      const quickSelected = quick?.slot === selected;
      const session = quickSelected ? null : plan.sessionFor(selected, lastDate);
      const logged = scratch[selected] ?? {};
      const recorded = new Set(Object.keys(logged).filter((id) => logged[id].some(hasMeasurement)));
      const noted = preview ? [] : Object.keys(logged).filter((id) => logged[id].some((set) => setNoteValue(set.note).text));
      const replacements = quickSelected ? {} : swaps[selected] ?? {};
      const sources = session?.exercises ?? [];
      const sourceIds = new Set(sources.map(({ id }) => id));
      plannedSetIds = sourceIds;
      const savedSwaps = Object.entries(replacements);
      const historical = historicalSlots.has(selected);
      const recordedOnly = (recorded.size > 0 && !session) || (historical && !savedSwaps.some(([id]) => sourceIds.has(id)));
      if (!quickSelected) plan.renderSessionHeading(session, recordedOnly, preview, lastDate);
      const exercises = quickSelected ? quick.exercises.map(({ exerciseId, name }) => {
        const { progression, targetSets, targetReps, setTargets, targetDurationSeconds, targetRestSeconds, targetResistance, pairedWithNext,
          ...exercise } = library.getExercise(exerciseId);
        return { ...exercise, id: exerciseId, name };
      }) : recordedOnly ? [] : preview && !savedSwaps.length ? sources : plannedExercises(sources, replacements);
      rest.setSession(Boolean(selected) && !preview && lastDate === log.today() && (exercises.length > 0 || recorded.size > 0), {
        access: restRecovery?.scope(), zone: log.timezone?.(), date: lastDate, slot: selected,
        quick: quickSelected, routineId: session?.routineId
      });
      if (!selected) {
        intervals.setSession(null, []);
        return;
      }
      workoutTools.replaceChildren(...(rest.ui.hidden ? [] : [rest.ui]), exerciseJump.toolbar);
      root.append(workoutTools);
      previous = previousWorkoutSets(records, lastDate, selected);
      const archivedSwaps = new Map();
      for (const [sourceId, replacementId] of savedSwaps) {
        if (sourceIds.has(sourceId) || !recorded.has(replacementId)) continue;
        const source = { ...library.getExercise(sourceId), id: sourceId };
        archivedSwaps.set(replacementId, { source, replacement: library.getExercise(replacementId), archived: true });
      }
      const displayPlanned = ({ id, swap }) => !historical || quickSelected || (swap?.replacement || (recorded.has(id) && !archivedSwaps.has(id)));
      const plannedIds = new Set(exercises.filter(displayPlanned).map(({ id }) => id));
      const groups = exerciseGroups(exercises).map((group) => group.filter(displayPlanned));
      intervals.setSession(
        { zone: log.timezone?.(), date: lastDate, slot: selected, routineId: session?.routineId },
        !rest.ui.hidden && !quickSelected ? groups : [],
        session?.intervals
      );
      let groupNumber = 0;
      for (const group of groups) {
        if (!group.length) continue;
        root.append(group.length > 1 ? renderSuperset(group, ++groupNumber) :
          renderExerciseCard(group[0], quickSelected ? "" : undefined, undefined, quickSelected));
      }
      const picked = preview || quickSelected || !session ? [] : additions[selected] ?? [];
      const assigned = new Set(assignedExerciseIds(selected, session));
      const addedIds = new Set(picked.filter((id) => !assigned.has(id)));
      for (const id of addedIds) {
        const exercise = { ...library.getExercise(id), id };
        root.append(renderExerciseCard(exercise, "Added to this workout", undefined, false, true));
      }
      for (const id of new Set([...recorded, ...noted])) {
        if (plannedIds.has(id) || addedIds.has(id)) continue;
        const exercise = { ...library.getExercise(id), id, swap: archivedSwaps.get(id) };
        root.append(renderExerciseCard(exercise, recorded.has(id) ? "Previously logged in this session" : "Unsaved set note"));
      }
      exerciseJump.refresh();
      refreshSetSaves();
    }

    function select(session) {
      if (preview || session === selected) return;
      preserve();
      selected = hasSession(session) ? session : "";
      explicitSelection = Boolean(selected);
      picker.value = selected;
      render();
    }

    function validateSetNotes() {
      if (preview) return true;
      preserve();
      for (const [slot, exercises] of Object.entries(scratch)) {
        for (const [id, sets] of Object.entries(exercises)) {
          const index = sets.findIndex((set) => {
            const { text, problem } = setNoteValue(set.note);
            return Boolean(problem || (text && !hasValidSetMeasurement(set)));
          });
          if (index < 0) continue;
          if (slot !== selected) {
            select(slot);
            picker.dispatchEvent(new Event("change", { bubbles: true }));
          }
          const card = [...exerciseCards.keys()].find((element) => element.dataset.exercise === id);
          card?.querySelectorAll(".set-row")[index]?.querySelector(".set-note").reportValidity();
          return false;
        }
      }
      return true;
    }

    function exerciseOrder() {
      return [...exerciseCards.values()].map(({ id }) => id);
    }

    function focusSavedSet(exerciseId, setNumber) {
      if (!Number.isInteger(setNumber) || setNumber < 1) return false;
      const card = [...exerciseCards.keys()].find((element) => element.dataset.exercise === exerciseId);
      const row = card && [...card.querySelectorAll(".set-row")].find((item) =>
        item.dataset.savedIndex === String(setNumber - 1));
      if (!row) return false;
      row.tabIndex = -1;
      row.setAttribute("role", "group");
      const position = row.dataset.plannedSetNumber;
      const label = position === undefined ? `saved set ${setNumber}` : `planned set ${position}`;
      row.setAttribute("aria-label", `${exerciseCards.get(card).name} ${label}`);
      row.scrollIntoView({ block: "center" });
      row.focus({ preventScroll: true });
      return true;
    }

    function applyQuick(metadata) {
      const lastQuickSlot = quick?.slot;
      quick = structuredClone(metadata);
      if (quick) {
        selected = quick.slot;
        explicitSelection = false;
      } else if (lastQuickSlot && selected === lastQuickSlot &&
                 !Object.values(scratch[lastQuickSlot] ?? {}).some((sets) => sets.some(hasMeasurement))) {
        delete scratch[lastQuickSlot];
        selected = Object.keys(scratch)[0] ?? previousPreferred;
        explicitSelection = false;
      }
      rebuildPicker(Object.keys(scratch));
      render();
    }

    picker.addEventListener("change", () => select(picker.value));
    if (setSaving) {
      const updateSet = (event) => {
        const row = event.target.closest(".set-row");
        if (row) refreshSetSave(row);
      };
      root.addEventListener("input", updateSet);
      root.addEventListener("change", updateSet);
    }
    return {
      select,
      validateSetNotes,
      refreshSetSaves,
      retainSetPositions(row) {
        row.parentElement.dataset.keepPositions = "";
        row.dataset.setWritePosition = "";
      },
      endSetWrite(row) {
        if (row) delete row.dataset.setWritePosition;
      },
      confirmSet(row, savedIndex, previous, saved) {
        // A set receipt confirms measurements. Keep the edit baseline for annotations still being edited.
        const confirmed = { ...saved, setup: previous?.setup, note: previous?.note };
        if (!row?.isConnected || !root.contains(row)) return confirmed;
        row.dataset.savedIndex = String(savedIndex);
        if (saved.plannedSetNumber != null) row.dataset.plannedSetNumber = String(saved.plannedSetNumber);
        const setup = row.querySelector(".set-setup");
        if (setup.validity.valid && (setup.value.trim() || undefined) === previous?.setup) {
          confirmed.setup = saved.setup;
          if (saved.setup !== previous?.setup) setup.value = saved.setup ?? "";
        }
        const note = row.querySelector(".set-note");
        const { text, problem } = setNoteValue(note.value);
        if (!problem && text === previous?.note) {
          confirmed.note = saved.note;
          if (saved.note !== previous?.note) {
            note.value = saved.note ?? "";
            note.dispatchEvent(new Event("input"));
          }
        }
        editedResistance.delete(row);
        justSavedSets.add(row);
        return confirmed;
      },
      focusSavedSet,
      clearRestRecovery: rest.clearRecovery,
      dateSessions,
      exerciseOrder,
      additionOptions,
      addExerciseToSession(id, expectedSlot) {
        if (preview || selected !== expectedSlot || !selectableAddition(id)) return false;
        const options = additionOptions();
        if (!options || options.atCapacity || options.excluded.has(id)) return false;
        (additions[selected] ??= []).push(id);
        render();
        return true;
      },
      removeAddedExercise(id, expectedSlot) {
        if (preview || selected !== expectedSlot || selected === quick?.slot || !additions[selected]?.includes(id) ||
            assignedExerciseIds(selected).includes(id)) return false;
        preserve();
        const remaining = additions[selected].filter((exerciseId) => exerciseId !== id);
        if (remaining.length) additions[selected] = remaining;
        else delete additions[selected];
        delete scratch[selected]?.[id];
        render();
        return true;
      },
      repeatExercises(session, savedQuick) {
        const names = new Map(savedQuick?.exercises.map(({ exerciseId, name }) => [exerciseId, name]));
        const order = new Set([...names.keys(), ...exerciseOrder(), ...Object.keys(session)]);
        return [...order].filter((id) => Object.hasOwn(session, id)).map((exerciseId) => ({
          exerciseId,
          name: names.get(exerciseId) ?? [...library.getExercise(exerciseId).name].slice(0, 80).join("")
        }));
      },
      load(workouts, date, preferredSession = "", previewOnly = false, history = {}, quickWorkout = null, exerciseSwaps = {}) {
        const modeChanged = preview !== previewOnly;
        preview = previewOnly;
        const lastQuickSlot = quick?.slot;
        quick = preview ? null : structuredClone(quickWorkout);
        swaps = structuredClone(exerciseSwaps ?? {});
        additions = {};
        scratch = preview ? {} : structuredClone(workouts ?? {});
        const recordedSlots = Object.keys(scratch).filter((slot) => Object.values(scratch[slot]).some((sets) => sets.some(hasMeasurement)));
        savedSlotsForDate = recordedSlots;
        historicalSlots = date < log.today() ? new Set([...Object.keys(swaps), ...recordedSlots]) : new Set();
        for (const session of Object.values(scratch)) {
          for (const sets of Object.values(session)) sets.forEach((set, index) => { set.savedIndex = index; });
        }
        records = history;
        const savedSlots = new Set([...Object.keys(scratch), ...(preview ? [] : Object.keys(swaps))]);
        const recordedSession = savedSlots.has(preferredSession) ? preferredSession : [...savedSlots][0];
        const newVersion = library.version();
        const keepSelection = explicitSelection && date === lastDate && !modeChanged && hasSession(selected, date);
        if (quick) {
          if (date !== lastDate || modeChanged || lastQuickSlot !== quick.slot || !hasSession(selected, date)) {
            selected = quick.slot;
            explicitSelection = false;
          }
        } else if (!keepSelection && (date !== lastDate || modeChanged || lastQuickSlot || newVersion !== planVersion ||
                   previousPreferred !== preferredSession || (recordedSession && !savedSlots.has(selected)))) {
          selected = recordedSession ?? preferredSession;
          explicitSelection = false;
        }
        lastDate = date;
        planVersion = newVersion;
        previousPreferred = preferredSession;
        rebuildPicker(Object.keys(scratch));
        picker.disabled = preview;
        render();
      },
      updateQuick(metadata) {
        if (preview || !lastDate) return;
        preserve();
        applyQuick(metadata);
      },
      updateExerciseSwaps(exerciseSwaps) {
        if (preview || !lastDate) return;
        preserve();
        swaps = structuredClone(exerciseSwaps ?? {});
        rebuildPicker(Object.keys(scratch));
        render();
      },
      removeQuick(exerciseId, nextMetadata) {
        if (preview || !quick || selected !== quick.slot || (nextMetadata && nextMetadata.slot !== quick.slot) ||
            !quick.exercises.some((exercise) => exercise.exerciseId === exerciseId)) return;
        preserve();
        delete scratch[quick.slot][exerciseId];
        applyQuick(nextMetadata);
      },
      updateHistory,
      snapshotDraft() {
        preserve();
        return { workouts: scratch, selected, addedExercises: structuredClone(additions) };
      },
      restoreDraft(workouts, preferredSession, exerciseSwaps = swaps, addedExercises = {}) {
        if (preview) return;
        scratch = workouts;
        swaps = structuredClone(exerciseSwaps ?? {});
        restoreAdditions(addedExercises);
        explicitSelection = Boolean(hasSession(preferredSession));
        selected = explicitSelection ? preferredSession : quick?.slot ?? Object.keys(scratch)[0] ?? Object.keys(swaps)[0] ?? "";
        rebuildPicker(Object.keys(scratch));
        render();
      },
      read({ omitEmpty = false } = {}) {
        preserve();
        return Object.fromEntries(Object.entries(scratch).map(([key, session]) => [key, Object.fromEntries(
          Object.entries(session).map(([exercise, sets]) => {
            const performed = sets.filter(hasMeasurement);
            if (performed.some((set) => set.plannedSetNumber !== undefined)) {
              // Keep compact record indices stable when a saved set is shown in a different planned row.
              performed.sort((left, right) => (left.savedIndex ?? 8) - (right.savedIndex ?? 8));
            }
            return [exercise, performed
              .map(({ savedIndex, planIndex, resistanceEdited, usesPlannedLoad, note, ...set }) => {
                const { text } = setNoteValue(note);
                return text ? { ...set, note: text } : set;
              })];
          }).filter(([, sets]) => !omitEmpty || sets.length)
        )]));
      },
      disable(value) {
        if (value) {
          closeHistory();
          exerciseJump.close();
        }
        picker.disabled = value || preview;
        if (preview) return;
        for (const control of root.querySelectorAll(".exercise-log :is(input, select, textarea, button)")) control.disabled = value;
        if (!value) {
          for (const list of root.querySelectorAll(".set-list")) {
            list.nextElementSibling.querySelector(".daily-add-set").disabled = list.children.length >= 8;
          }
          for (const row of root.querySelectorAll(".set-row")) {
            const loads = row.querySelector(".set-load-fields");
            for (const field of loads.querySelectorAll("input, select")) field.disabled = loads.hidden;
            const rir = row.querySelector(".set-rir");
            if (rir) rir.disabled = rir.parentElement.hidden;
          }
        }
      }
    };
  }

  window.WorkoutLogger = { editor, previousWorkoutSets, restDuration, createRestClock, createIntervalClock, intervalStations,
    describePlannedSet, clearIntervalRecovery, positionedSetRows };
})(window);
