"use strict";

(function (window) {
  const log = window.FitnessLog;
  const form = document.getElementById("progress-target-form");
  const controls = [...form.querySelectorAll("input[name]")];
  const weightTarget = form.elements.weightGrams;
  const weightTargetUnit = document.getElementById("target-weight-unit");
  const save = document.getElementById("save-progress-targets");
  const reload = document.getElementById("reload-progress-targets");
  const feedback = document.getElementById("progress-target-status");
  const muscleGroup = document.getElementById("muscle-set-target-group");
  const muscleValue = document.getElementById("muscle-set-target-value");
  const muscleList = document.getElementById("muscle-set-target-list");
  const muscleEditor = document.getElementById("muscle-set-target-editor");
  const muscleGroups = window.FitnessProgressMuscles.muscleGroups;
  const muscleOptions = Object.entries(muscleGroups).sort(([, left], [, right]) => left.localeCompare(right));
  for (const [id, label] of muscleOptions) muscleGroup.add(new Option(label, id));
  let selectedMuscle = muscleGroup.value;
  const muscleDraft = new Map();
  const maxMuscleSets = Number(muscleValue.max);
  const unitsForm = document.getElementById("display-units-form");
  const units = document.getElementById("display-units");
  const saveUnits = document.getElementById("save-display-units");
  const unitsFeedback = document.getElementById("display-units-status");
  const trackingForm = document.getElementById("tracking-form");
  const trackingControls = [...trackingForm.querySelectorAll("[name]")];
  const saveTracking = document.getElementById("save-tracking");
  const resetTracking = document.getElementById("reset-tracking");
  const trackingFeedback = document.getElementById("tracking-status");
  const trackingLabels = {
    nutrition: "Food habits", measurements: "Weight and waist", health: "Steps, sleep and device activity", recovery: "Joint check-ins"
  };
  const trackingDraft = new Map();
  let snapshot;
  let busy = false;
  let dirty = false;
  let targetConflict = false;
  let targetUnits = "metric";

  function unitsDirty() {
    return units.value !== (snapshot?.displayUnits ?? "");
  }

  function trackingDefaults() {
    let recovery = false;
    try { recovery = window.localStorage.getItem("fitness-log.show-joint-check-ins") === "true"; } catch {}
    return { nutrition: true, measurements: true, health: true, recovery };
  }

  function validTracking(value) {
    return value === undefined || (value !== null && typeof value === "object" && !Array.isArray(value) &&
      Object.entries(value).every(([name, enabled]) => Object.hasOwn(trackingLabels, name) && typeof enabled === "boolean"));
  }

  function reflectTracking() {
    const defaults = trackingDefaults();
    for (const control of trackingControls) {
      const { name } = control;
      const value = trackingDraft.has(name) ? trackingDraft.get(name) : snapshot?.tracking?.[name];
      if (name === "recovery") control.value = value == null ? "" : String(value);
      else control.checked = value ?? defaults[name];
    }
  }

  function adoptTracking(before, accepted, clearDraft) {
    if (clearDraft) trackingDraft.clear();
    const overlaps = [];
    for (const [name, wanted] of trackingDraft) {
      const latest = accepted?.[name];
      if (latest === (wanted ?? undefined)) trackingDraft.delete(name);
      else if (latest !== before?.[name]) overlaps.push(name);
    }
    reflectTracking();
    if (overlaps.length) {
      const changes = overlaps.map((name) => `${trackingLabels[name]} (${accepted?.[name] === undefined
        ? "default" : accepted[name] ? "on" : "off"})`);
      trackingFeedback.textContent = `Tracking changed on another device. Saved choices include ${changes.join(", ")}. Review your selection and save again.`;
    } else if (!trackingDraft.size && trackingFeedback.textContent === "Unsaved tracking preferences") {
      trackingFeedback.textContent = "";
    }
    return overlaps.length > 0;
  }

  function updateControls() {
    for (const control of controls) control.disabled = !snapshot || busy;
    muscleGroup.disabled = muscleValue.disabled = !snapshot || busy;
    save.disabled = !snapshot || busy || !dirty || targetConflict;
    reload.disabled = busy;
    units.disabled = !snapshot || busy;
    saveUnits.disabled = !snapshot || busy || !unitsDirty();
    for (const control of trackingControls) control.disabled = !snapshot || busy;
    saveTracking.disabled = !snapshot || busy || !trackingDraft.size;
    resetTracking.disabled = !snapshot || busy || (!trackingDraft.size && !Object.keys(snapshot.tracking ?? {}).length);
  }

  function showMessage(message, needsReload = false) {
    feedback.textContent = message;
    reload.hidden = !needsReload;
  }

  function displayedTarget(name, targets) {
    const stored = targets?.[name];
    if (stored == null) return "";
    if (name !== "weightGrams") return stored;
    const value = log.displayMeasurement("weight", stored / 1000, targetUnits);
    return Number(value.toFixed(value < 0.1 ? 3 : 1));
  }

  function syncTargetUnits() {
    if ((snapshot && controls.some(targetChanged)) || targetUnits === log.units()) return;
    targetUnits = log.units();
    weightTargetUnit.textContent = log.unit("weight");
    weightTarget.min = log.displayMeasurement("weight", 0.001, targetUnits).toFixed(3);
    weightTarget.max = log.displayMeasurement("weight", 1000, targetUnits).toFixed(1);
    weightTarget.value = displayedTarget(weightTarget.name, snapshot?.targets);
  }

  function targetChanged(control) {
    const entered = control.value === "" ? "" : control.valueAsNumber;
    return entered !== displayedTarget(control.name, snapshot.targets);
  }

  function validMuscleTarget(value) {
    return Number.isInteger(value) && value >= 1 && value <= maxMuscleSets;
  }

  function validMuscleTargets(targets) {
    return targets === undefined || (targets && typeof targets === "object" && !Array.isArray(targets) &&
      Object.entries(targets).every(([name, value]) => Object.hasOwn(muscleGroups, name) && validMuscleTarget(value)));
  }

  function shownMuscleTarget(name) {
    return muscleDraft.has(name) ? muscleDraft.get(name) : snapshot?.muscleSetTargets?.[name];
  }

  function refreshMuscleValue() {
    const target = shownMuscleTarget(selectedMuscle);
    muscleValue.value = validMuscleTarget(target) ? target : "";
  }

  function renderMuscleList() {
    const rows = [];
    for (const [name, label] of muscleOptions) {
      const target = shownMuscleTarget(name);
      if (!validMuscleTarget(target)) continue;
      const row = document.createElement("li");
      const title = document.createElement("span");
      const count = document.createElement("strong");
      title.textContent = label;
      count.textContent = `${target} ${target === 1 ? "set" : "sets"}`;
      row.append(title, count);
      rows.push(row);
    }
    muscleList.replaceChildren(...rows);
    muscleList.hidden = rows.length === 0;
  }

  function accept(server, { resetTargets = false, resetUnits = false, resetTrackingDraft = false } = {}) {
    if (!server || !Number.isSafeInteger(server.revision) || !server.targets || typeof server.targets !== "object" ||
        (server.setupDismissed !== undefined && server.setupDismissed !== true) ||
        (server.displayUnits !== undefined && !["metric", "imperial"].includes(server.displayUnits)) ||
        !validTracking(server.tracking) || !validMuscleTargets(server.muscleSetTargets)) {
      throw new Error("The server returned invalid preferences.");
    }
    const changed = !snapshot || snapshot.revision !== server.revision;
    const adoptUnits = resetUnits || !unitsDirty();
    if (resetTargets || !dirty) {
      for (const control of controls) control.value = displayedTarget(control.name, server.targets);
      muscleDraft.clear();
      targetConflict = false;
    } else {
      const editedTargets = controls.filter(targetChanged);
      if (editedTargets.some(({ name }) => snapshot.targets[name] !== server.targets[name])) markTargetConflict();
      for (const control of controls) {
        if (!editedTargets.includes(control)) control.value = displayedTarget(control.name, server.targets);
      }
      for (const [name, wanted] of muscleDraft) {
        const latest = server.muscleSetTargets?.[name];
        if (latest === (wanted ?? undefined)) muscleDraft.delete(name);
        else if (snapshot.muscleSetTargets?.[name] !== latest) markTargetConflict();
      }
    }
    const previousTracking = snapshot?.tracking;
    snapshot = server;
    updateTargetDirty();
    if (!muscleDraft.has(selectedMuscle)) refreshMuscleValue();
    renderMuscleList();
    if (adoptUnits) units.value = server.displayUnits ?? "";
    const trackingOverlap = adoptTracking(previousTracking, server.tracking, resetTrackingDraft);
    if (changed) window.dispatchEvent(new CustomEvent("fitness:preferences-changed"));
    syncTargetUnits();
    return trackingOverlap;
  }

  function markTargetConflict() {
    targetConflict = true;
    showMessage("Targets changed on another device. Reload the saved targets when you’re ready to discard this draft.", true);
  }

  async function request(options) {
    return fetch("./api/preferences", {
      credentials: "same-origin", cache: "no-store",
      signal: AbortSignal.timeout?.(12_000), ...options
    });
  }

  async function read() {
    const response = await request();
    if (!response.ok) throw new Error("Couldn’t load preferences.");
    return response.json();
  }

  async function refresh(force = false) {
    if (busy) return;
    busy = true;
    updateControls();
    if (!snapshot || force) showMessage("Loading preferences…");
    if (!snapshot) unitsFeedback.textContent = "Loading preferences…";
    if (!snapshot) trackingFeedback.textContent = "Loading preferences…";
    try {
      accept(await read(), { resetTargets: force });
      if (!dirty) showMessage("");
      if (unitsFeedback.textContent === "Loading preferences…") unitsFeedback.textContent = "";
      if (trackingFeedback.textContent === "Loading preferences…") trackingFeedback.textContent = "";
    } catch {
      if (!snapshot || force) showMessage("Couldn’t load your saved targets.", true);
      if (!snapshot) unitsFeedback.textContent = "Couldn’t load your saved preferences.";
      if (!snapshot) trackingFeedback.textContent = "Couldn’t load your saved tracking preferences.";
    } finally {
      busy = false;
      updateControls();
    }
  }

  function updateTargetDirty() {
    dirty = controls.some(targetChanged) || muscleDraft.size > 0;
    if (!dirty) targetConflict = false;
  }

  function editTargets() {
    if (!snapshot) return;
    updateTargetDirty();
    if (!dirty) syncTargetUnits();
    updateControls();
    if (!targetConflict) showMessage(dirty ? "Unsaved targets" : "");
  }

  form.addEventListener("input", (event) => {
    if (event.target !== muscleValue) editTargets();
  });

  muscleGroup.addEventListener("change", () => {
    if (!muscleValue.reportValidity()) {
      muscleGroup.value = selectedMuscle;
      muscleValue.focus();
      return;
    }
    selectedMuscle = muscleGroup.value;
    refreshMuscleValue();
  });

  muscleValue.addEventListener("input", () => {
    if (!snapshot) return;
    const entered = muscleValue.value === "" && !muscleValue.validity.badInput ? null : muscleValue.valueAsNumber;
    if (entered === (snapshot.muscleSetTargets?.[selectedMuscle] ?? null)) muscleDraft.delete(selectedMuscle);
    else muscleDraft.set(selectedMuscle, entered);
    renderMuscleList();
    editTargets();
  });
  muscleEditor.addEventListener("invalid", () => { muscleEditor.open = true; }, true);

  function write(patch) {
    return request({
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ revision: snapshot.revision, ...patch })
    });
  }

  function targetPatch() {
    const targetChanges = Object.fromEntries(controls.filter(targetChanged).map((control) => {
      const { name, value, valueAsNumber } = control;
      const target = name === "weightGrams" ? log.canonicalWeightGrams(valueAsNumber, targetUnits) : valueAsNumber;
      return [name, value === "" ? null : target];
    }));
    return {
      ...(Object.keys(targetChanges).length && { targetChanges }),
      ...(muscleDraft.size && { muscleSetTargetChanges: Object.fromEntries(muscleDraft) })
    };
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!snapshot || busy || !dirty || targetConflict || !form.reportValidity()) return;
    busy = true;
    updateControls();
    showMessage("Saving targets…");
    try {
      let response = await write(targetPatch());
      if (response.status === 409) {
        accept(await read());
        if (targetConflict) return;
        if (!dirty) return showMessage("Targets saved.");
        response = await write(targetPatch());
        if (response.status === 409) {
          markTargetConflict();
          return;
        }
      }
      if (!response.ok) throw new Error("Save failed");
      accept(await response.json(), { resetTargets: true });
      showMessage("Targets saved.");
    } catch {
      showMessage("Couldn’t save your targets. Your draft is still here.", true);
    } finally {
      busy = false;
      updateControls();
    }
  });

  reload.addEventListener("click", () => {
    if (!dirty || window.confirm("Discard your unsaved targets and reload?")) refresh(true);
  });

  units.addEventListener("change", () => {
    unitsFeedback.textContent = unitsDirty() ? "Unsaved display units" : "";
    updateControls();
  });

  unitsForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!snapshot || busy || !unitsDirty()) return;
    busy = true;
    updateControls();
    unitsFeedback.textContent = "Saving display units…";
    try {
      const displayUnits = units.value || null;
      const response = await write({ displayUnits });
      if (response.status === 409) {
        accept(await read());
        unitsFeedback.textContent = unitsDirty() ? "Preferences changed on another device. Review your selection and save again." :
          "Your selected display units are already saved.";
        return;
      }
      if (!response.ok) throw new Error("Save failed");
      accept(await response.json(), { resetUnits: true });
      unitsFeedback.textContent = "Display units saved.";
    } catch {
      unitsFeedback.textContent = "Couldn’t save your display units. Your selection is still here.";
    } finally {
      busy = false;
      updateControls();
    }
  });

  function trackingPatch() {
    return Object.fromEntries([...trackingDraft].filter(([name, value]) => value !== null || Object.hasOwn(snapshot.tracking ?? {}, name)));
  }

  async function persistTracking(reset = false) {
    if (!snapshot || busy || !trackingDraft.size) return;
    busy = true;
    updateControls();
    trackingFeedback.textContent = reset ? "Restoring tracking defaults…" : "Saving tracking preferences…";
    try {
      let response = await write({ tracking: trackingPatch() });
      if (response.status === 409) {
        if (accept(await read())) return;
        if (!trackingDraft.size) {
          trackingFeedback.textContent = "Your tracking preferences are already saved.";
          return;
        }
        response = await write({ tracking: trackingPatch() });
        if (response.status === 409) {
          if (!accept(await read())) trackingFeedback.textContent = trackingDraft.size
            ? "Preferences changed again. Review tracking and save again." : "Your tracking preferences are already saved.";
          return;
        }
      }
      if (!response.ok) throw new Error("Save failed");
      accept(await response.json(), { resetTrackingDraft: true });
      trackingFeedback.textContent = reset ? "Tracking defaults restored." : "Tracking preferences saved.";
    } catch {
      trackingFeedback.textContent = "Couldn’t save tracking preferences. Your selections are still here.";
    } finally {
      busy = false;
      updateControls();
    }
  }

  for (const control of trackingControls) {
    control.addEventListener("change", () => {
      if (!snapshot || busy) return;
      const { name } = control;
      const current = snapshot.tracking?.[name];
      const value = name === "recovery" ? (control.value ? control.value === "true" : null) : control.checked;
      const unchanged = name === "recovery" ? (value ?? undefined) === current : value === (current ?? trackingDefaults()[name]);
      if (unchanged) trackingDraft.delete(name);
      else trackingDraft.set(name, value);
      trackingFeedback.textContent = trackingDraft.size ? "Unsaved tracking preferences" : "";
      updateControls();
    });
  }

  trackingForm.addEventListener("submit", (event) => {
    event.preventDefault();
    return persistTracking();
  });

  resetTracking.addEventListener("click", () => {
    if (!snapshot || busy) return;
    trackingDraft.clear();
    if (Object.keys(snapshot.tracking ?? {}).length) {
      for (const name of Object.keys(trackingLabels)) trackingDraft.set(name, null);
    }
    reflectTracking();
    if (trackingDraft.size) return persistTracking(true);
    trackingFeedback.textContent = "Tracking defaults restored.";
    updateControls();
  });

  async function dismissSetup() {
    if (snapshot?.setupDismissed) return;
    if (!snapshot || busy) throw new Error("Preferences are busy.");
    busy = true;
    updateControls();
    try {
      let response = await write({ setupDismissed: true });
      if (response.status === 409) {
        accept(await read());
        if (snapshot.setupDismissed) return;
        response = await write({ setupDismissed: true });
      }
      if (!response.ok) throw new Error("Save failed");
      accept(await response.json());
    } finally {
      busy = false;
      updateControls();
    }
  }

  window.FitnessPreferences = {
    refresh, dismissSetup, syncTargetUnits,
    hasPendingChanges: () => dirty || busy || trackingDraft.size > 0,
    ready: () => Boolean(snapshot),
    targets: () => snapshot?.targets ?? {},
    muscleSetTargets: () => ({ ...snapshot?.muscleSetTargets }),
    displayUnits: () => snapshot?.displayUnits,
    setupDismissed: () => snapshot?.setupDismissed === true,
    tracking: () => ({ ...snapshot?.tracking }),
    trackingDefaults
  };
})(window);
