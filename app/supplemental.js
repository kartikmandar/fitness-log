"use strict";

(() => {
  const scheduleEndpoint = "./api/supplemental-schedule";
  const workoutEndpoint = "./api/supplemental-workout";

  function report(status, message, error = false) {
    status.textContent = message;
    status.classList.toggle("error", error);
  }

  function equalList(first, second) {
    return first.length === second.length && first.every((value) => second.includes(value));
  }

  function mount(request) {
    const element = (id) => document.getElementById(id);
    const library = window.FitnessLibrary;
    const workoutPlan = window.WorkoutPlan;
    const card = element("supplemental-workout");
    const title = element("supplemental-workout-title");
    const count = element("supplemental-count");
    const items = element("supplemental-checklist");
    const checkboxForm = element("supplemental-workout-form");
    const checklistSave = element("save-supplemental-workout");
    const checklistReload = element("reload-supplemental-workout");
    const checklistStatus = element("supplemental-workout-status");
    const settings = element("supplemental-settings");
    const scheduleForm = element("supplemental-schedule-form");
    const routine = element("supplemental-routine");
    const dayFieldset = element("supplemental-weekdays");
    const dayChoices = [...dayFieldset.querySelectorAll("input[value]")];
    const everyDay = element("supplemental-every-day");
    const scheduleSave = element("save-supplemental-schedule");
    const scheduleReload = element("reload-supplemental-schedule");
    const scheduleStatus = element("supplemental-schedule-status");

    let enabled = false;
    let date;
    let preview;
    let readSequence = 0;
    let loadingChecklist = false;
    let savingChecklist = false;
    let checklistChangedRemotely = false;
    let checklist;
    let renderedRoutine;
    let observedRoutine = false;
    let schedule;
    let workingOnSchedule = false;
    let scheduleChangedRemotely = false;

    function put(url, payload) {
      return request(url, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
    }

    function completionInputs() {
      return [...items.querySelectorAll("input[type=checkbox]")];
    }

    function selectedExercises() {
      return completionInputs().filter((input) => input.checked).map((input) => input.value);
    }

    function hasDraft() {
      return Boolean(checklist?.routine && !preview && !equalList(selectedExercises(), checklist.completed));
    }

    function updateChecklist() {
      const inputs = completionInputs();
      const savingDisabled = loadingChecklist || savingChecklist;
      checklistSave.disabled = savingDisabled || checklistChangedRemotely || !hasDraft();
      checklistSave.hidden = preview || !checklist?.routine;
      checklistReload.disabled = savingDisabled;
      for (const input of inputs) input.disabled = savingDisabled;
      count.textContent = !checklist?.routine ? "" :
        preview ? "Preview" : `${selectedExercises().length} of ${inputs.length} complete`;
    }

    function exerciseCard({ exerciseId, name, sets, reps, durationSeconds, restSeconds, progression, targetResistance, setTargets }) {
      const saved = library.getExercise(exerciseId);
      const exercise = { ...saved, name: name ?? saved.name };
      const individual = Boolean(setTargets?.length);
      if (exercise.archived && (durationSeconds !== undefined || setTargets?.some((set) => set.durationSeconds !== undefined))) {
        exercise.trackingType = "time";
      }
      const section = document.createElement("section");
      section.className = "supplemental-item";
      const nameHeading = document.createElement("h3");
      nameHeading.textContent = exercise.name;
      const dose = document.createElement("p");
      dose.className = "daily-dose";
      dose.textContent = individual ? `${sets} planned ${sets === 1 ? "set" : "sets"}`
        : library.routineDose(exercise, sets, reps, progression, durationSeconds);
      if (!individual && targetResistance) {
        const target = library.targetResistanceLabel(targetResistance);
        if (target) dose.textContent += ` · ${target}`;
      }
      if (Number.isInteger(restSeconds)) {
        dose.textContent += restSeconds === 0 ? " · Skip rest" : ` · Rest ${window.FitnessLog.formatWorkoutDuration(restSeconds)}`;
      }
      section.append(nameHeading, dose);
      if (individual) {
        const planned = { ...exercise, targetSets: sets, targetReps: reps, targetDurationSeconds: durationSeconds,
          targetResistance, setTargets };
        const list = document.createElement("ol");
        list.className = "planned-set-targets";
        list.setAttribute("aria-label", `Planned sets for ${exercise.name}`);
        for (let setNumber = 1; setNumber <= sets; setNumber += 1) {
          const item = document.createElement("li");
          item.textContent = window.WorkoutLogger.describePlannedSet(planned, setNumber) || "Use exercise defaults";
          list.append(item);
        }
        section.append(list);
      }
      if (!preview) {
        const label = document.createElement("label");
        label.className = "checkbox-label supplemental-completion";
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.value = exerciseId;
        checkbox.setAttribute("aria-label", `Mark ${exercise.name} complete`);
        label.append(checkbox, "Complete");
        section.append(label);
      }
      section.append(workoutPlan.renderDemo(exercise));
      return section;
    }

    function drawChecklist() {
      const routineKey = JSON.stringify([preview, checklist?.routine]);
      if (renderedRoutine !== routineKey) {
        workoutPlan.disposeDemos(items);
        items.replaceChildren(...(checklist?.routine?.exercises.map(exerciseCard) ?? []));
        renderedRoutine = routineKey;
      }
      card.hidden = !checklist?.routine;
      if (card.hidden) return;
      observedRoutine = true;
      title.textContent = checklist.routine.name;
      for (const input of completionInputs()) input.checked = checklist.completed.includes(input.value);
      updateChecklist();
    }

    async function refreshDate(discard = false) {
      if (!enabled || !date || savingChecklist || (!discard && hasDraft())) return;
      const sequence = ++readSequence;
      loadingChecklist = true;
      updateChecklist();
      try {
        const response = await request(`${workoutEndpoint}?date=${encodeURIComponent(date)}`);
        const snapshot = await response.json();
        if (sequence !== readSequence) return;
        if (!response.ok || snapshot.date !== date) throw new Error("The requested checklist is unavailable.");
        checklist = snapshot;
        checklistChangedRemotely = false;
        checklistReload.hidden = true;
        drawChecklist();
        report(checklistStatus, "");
      } catch (error) {
        if (sequence !== readSequence) return;
        if (card.hidden && (schedule ? schedule.routineId : observedRoutine)) {
          title.textContent = "Supplemental routine";
          card.hidden = false;
        }
        checklistReload.hidden = false;
        report(checklistStatus, `Couldn’t load the checklist. ${error.message}`, true);
      } finally {
        if (sequence === readSequence) {
          loadingChecklist = false;
          updateChecklist();
        }
      }
    }

    function showDate(nextDate, nextPreview) {
      if (!enabled || (date === nextDate && preview === nextPreview)) return;
      date = nextDate;
      preview = nextPreview;
      checklist = undefined;
      checklistChangedRemotely = false;
      checklistReload.hidden = true;
      report(checklistStatus, "");
      drawChecklist();
      refreshDate();
    }

    checkboxForm.addEventListener("change", (event) => {
      if (!items.contains(event.target)) return;
      if (!checklistChangedRemotely) report(checklistStatus, hasDraft() ? "Unsaved checks." : "");
      updateChecklist();
    });

    checkboxForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (checklistSave.disabled || checklistSave.hidden) return;
      const { revision, scheduleRevision, planRevision } = checklist;
      const completed = selectedExercises();
      savingChecklist = true;
      updateChecklist();
      report(checklistStatus, "Saving checklist…");
      try {
        const response = await put(workoutEndpoint, { date, revision, scheduleRevision, planRevision, completed });
        if (response.status === 409) {
          checklistChangedRemotely = true;
          checklistReload.hidden = false;
          report(checklistStatus, "This checklist or its schedule changed. Reload to review the saved version.", true);
          return;
        }
        checklist = await response.json();
        drawChecklist();
        report(checklistStatus, "Checklist saved.");
      } catch (error) {
        report(checklistStatus, `Couldn’t save the checklist. ${error.message}`, true);
      } finally {
        savingChecklist = false;
        updateChecklist();
      }
    });

    checklistReload.addEventListener("click", () => {
      if (!hasDraft() || window.confirm("Discard your unsaved checks and reload the checklist?")) refreshDate(true);
    });

    function selectedDays() {
      return routine.value ? dayChoices.filter((input) => input.checked).map((input) => input.value) : [];
    }

    function scheduleHasDraft() {
      return Boolean(schedule && (routine.value !== (schedule.routineId ?? "") || !equalList(selectedDays(), schedule.weekdays)));
    }

    function updateSchedule() {
      const days = selectedDays();
      routine.disabled = workingOnSchedule || !schedule || (!schedule.options.length && !schedule.routineId);
      dayFieldset.hidden = !routine.value;
      dayFieldset.disabled = workingOnSchedule;
      everyDay.checked = days.length === dayChoices.length;
      everyDay.indeterminate = days.length > 0 && days.length < dayChoices.length;
      scheduleSave.disabled = workingOnSchedule || scheduleChangedRemotely || !scheduleHasDraft() || Boolean(routine.value && !days.length);
      scheduleReload.disabled = workingOnSchedule;
    }

    function applySchedule(snapshot, message = "") {
      schedule = snapshot;
      scheduleChangedRemotely = false;
      scheduleReload.hidden = true;
      const options = snapshot.options.map(({ id, name }) => new Option(name, id));
      if (snapshot.routineId && !snapshot.options.some(({ id }) => id === snapshot.routineId)) {
        options.push(new Option("Unavailable routine", snapshot.routineId));
      }
      routine.replaceChildren(new Option("Off", ""), ...options);
      routine.value = snapshot.routineId ?? "";
      for (const input of dayChoices) input.checked = snapshot.weekdays.includes(input.value);
      report(scheduleStatus, message || (options.length ? "" : "Save a routine in Library to use it here."));
    }

    async function refreshSchedule(discard = false) {
      if (!enabled || workingOnSchedule || (!discard && scheduleHasDraft())) return;
      workingOnSchedule = true;
      updateSchedule();
      try {
        const response = await request(scheduleEndpoint);
        if (!response.ok) throw new Error("The supplemental schedule is unavailable.");
        applySchedule(await response.json());
      } catch (error) {
        scheduleReload.hidden = false;
        report(scheduleStatus, `Couldn’t load the schedule. ${error.message}`, true);
      } finally {
        workingOnSchedule = false;
        updateSchedule();
      }
    }

    scheduleForm.addEventListener("change", (event) => {
      if (event.target === everyDay) {
        for (const input of dayChoices) input.checked = everyDay.checked;
      }
      if (!scheduleChangedRemotely) {
        const message = routine.value && !selectedDays().length ? "Choose at least one day." :
          scheduleHasDraft() ? "Unsaved schedule." : "";
        report(scheduleStatus, message);
      }
      updateSchedule();
    });

    scheduleForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (scheduleSave.disabled) return;
      const payload = { revision: schedule.revision, routineId: routine.value || null, weekdays: selectedDays() };
      workingOnSchedule = true;
      updateSchedule();
      report(scheduleStatus, "Saving schedule…");
      try {
        const response = await put(scheduleEndpoint, payload);
        if (response.status === 409) {
          scheduleChangedRemotely = true;
          scheduleReload.hidden = false;
          report(scheduleStatus, "The schedule changed in another tab or device. Reload to review it.", true);
          return;
        }
        applySchedule(await response.json(), "Schedule saved.");
        refreshDate();
      } catch (error) {
        report(scheduleStatus, `Couldn’t save the schedule. ${error.message}`, true);
      } finally {
        workingOnSchedule = false;
        updateSchedule();
      }
    });

    scheduleReload.addEventListener("click", () => {
      if (!scheduleHasDraft() || window.confirm("Discard your unsaved schedule and reload it?")) refreshSchedule(true);
    });

    function enable() {
      enabled = true;
      settings.hidden = false;
      element("supplemental-backup-note").hidden = false;
    }

    return { enable, showDate, refreshDate, refreshSchedule, hasDraft, isSaving: () => savingChecklist,
      hasPendingChanges: () => hasDraft() || savingChecklist || scheduleHasDraft() || workingOnSchedule };
  }

  window.FitnessSupplemental = { mount };
})();
