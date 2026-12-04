"use strict";

(() => {
  const weekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  const maximumPrograms = 20;
  const maximumWeeks = 16;
  const maximumNameLength = 80;
  const earliestStart = "1901-01-07";
  const lastDate = "9999-12-31";
  const selectedWeeks = new Map();
  const startDates = new Map();
  let selectedProgram = "";

  function element(tag, value = "", className = "") {
    const node = document.createElement(tag);
    node.textContent = value;
    node.className = className;
    return node;
  }

  function button(value, listener, className = "button quiet") {
    const control = element("button", value, className);
    control.type = "button";
    control.addEventListener("click", listener);
    return control;
  }

  function label(value, control) {
    const node = element("label", value);
    node.append(control);
    return node;
  }

  function selection(id, options, value) {
    const control = element("select");
    control.id = id;
    for (const [option, title] of options) control.add(new Option(title, option));
    control.value = value;
    return control;
  }

  function endDate(start, weeks) {
    return window.FitnessLog.shift(start, weeks * 7 - 1);
  }

  function isProgramStart(date, weeks) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || date < earliestStart) return false;
    const lastStart = window.FitnessLog.shift(lastDate, 1 - weeks * 7);
    const day = new Date(`${date}T00:00:00Z`);
    return date <= lastStart && day.getUTCDay() === 1 && day.toISOString().slice(0, 10) === date;
  }

  function suggestedStart() {
    const today = window.FitnessLog.today();
    const thisMonday = window.FitnessLog.monday(today);
    return thisMonday === today ? today : window.FitnessLog.shift(thisMonday, 7);
  }

  function nextName(programs) {
    const names = new Set(programs.map(({ name }) => name));
    let number = programs.length + 1;
    while (names.has(`Program ${number}`)) number += 1;
    return `Program ${number}`;
  }

  function render(container, options) {
    const { draft, edit, randomId } = options;
    const programIds = new Set(draft.programs.map(({ id }) => id));
    for (const memory of [selectedWeeks, startDates]) {
      for (const id of memory.keys()) if (!programIds.has(id)) memory.delete(id);
    }
    if (!programIds.has(selectedProgram)) selectedProgram = draft.activeProgram?.programId ?? draft.programs[0]?.id;
    const program = draft.programs.find(({ id }) => id === selectedProgram);
    const name = element("input");

    function refresh(focus) {
      render(container, options);
      document.getElementById(focus)?.focus({ preventScroll: true });
    }

    const editor = element("section", "", "programs");
    const title = element("h3", "Training programs");
    title.id = "programs-title";
    editor.setAttribute("aria-labelledby", title.id);
    const header = element("div", "", "programs-header");
    const create = button("New program", () => {
      if (program && !name.reportValidity()) return;
      selectedProgram = randomId("program");
      draft.programs.push({ id: selectedProgram, name: nextName(draft.programs), weeks: [{}] });
      edit({ redraw: true, focus: "programs-name" });
      document.getElementById("programs-name")?.select();
    }, "button");
    create.id = "programs-new";
    create.disabled = draft.programs.length >= maximumPrograms;
    header.append(title, create);
    editor.append(header);
    const previous = container.querySelector(":scope > .programs");
    if (previous) previous.replaceWith(editor);
    else container.append(editor);

    if (!program) {
      editor.append(element("p", "Build a plan one week at a time using your routines.", "hint"));
      return;
    }

    const programChoice = selection("programs-select", draft.programs.map(({ id, name }) => [id, name]), program.id);
    programChoice.addEventListener("change", () => {
      if (!name.reportValidity()) {
        programChoice.value = program.id;
        return;
      }
      selectedProgram = programChoice.value;
      refresh(programChoice.id);
    });

    const active = draft.activeProgram;
    const activePlan = draft.programs.find(({ id }) => id === active?.programId);
    const isScheduled = activePlan?.id === program.id;
    const activeStatus = element("p", "", "programs-active-status");
    activeStatus.setAttribute("role", "status");

    function showSchedule() {
      if (!activePlan) {
        activeStatus.textContent = "No program scheduled";
        return;
      }
      const { today, formatDate } = window.FitnessLog;
      const lastDay = endDate(active.startDate, activePlan.weeks.length);
      const now = today();
      const status = now < active.startDate ? "Scheduled" : now > lastDay ? "Finished" : "In progress";
      activeStatus.textContent = `${status} · ${activePlan.name} · ${formatDate(active.startDate)} – ${formatDate(lastDay)}`;
    }

    name.type = "text";
    name.id = "programs-name";
    name.required = true;
    name.maxLength = maximumNameLength * 2;
    name.value = program.name;
    name.addEventListener("input", () => {
      const value = name.value.trim();
      const valid = value && [...value].length <= maximumNameLength;
      name.setCustomValidity(valid ? "" : "Enter a program name with 1–80 characters.");
      if (!valid || value === program.name) return;
      program.name = value;
      programChoice.selectedOptions[0].textContent = value;
      if (isScheduled) showSchedule();
      edit({ redraw: false });
    });

    const remove = button("Remove program", () => {
      const message = isScheduled
        ? "Remove this program and clear it from the schedule when you save?"
        : "Remove this program when you save?";
      if (!window.confirm(message)) return;
      draft.programs = draft.programs.filter(({ id }) => id !== program.id);
      if (isScheduled) draft.activeProgram = null;
      edit({ redraw: true, focus: draft.programs.length ? programChoice.id : create.id });
    });
    const management = element("div", "", "programs-toolbar");
    management.append(label("Edit program", programChoice), label("Program name", name), remove);
    editor.append(management);

    const weeks = program.weeks;
    const weekIndex = Math.min(selectedWeeks.get(program.id) ?? 0, weeks.length - 1);
    const week = weeks[weekIndex];
    const weekChoice = selection("programs-week", weeks.map((_, index) => {
      return [String(index), `Week ${index + 1} of ${weeks.length}`];
    }), String(weekIndex));
    weekChoice.addEventListener("change", () => {
      if (!name.reportValidity()) {
        weekChoice.value = String(weekIndex);
        return;
      }
      selectedWeeks.set(program.id, Number(weekChoice.value));
      refresh(weekChoice.id);
    });

    const addWeek = button("Add week", () => {
      if (!name.reportValidity()) return;
      selectedWeeks.set(program.id, weeks.length);
      weeks.push({});
      edit({ redraw: true, focus: weekChoice.id });
    }, "button");
    addWeek.disabled = weeks.length >= maximumWeeks;
    const scheduleBlocksWeek = isScheduled && !isProgramStart(active.startDate, weeks.length + 1);
    if (scheduleBlocksWeek) addWeek.disabled = true;
    const removeWeek = button("Remove week", () => {
      if (!name.reportValidity()) return;
      if (Object.keys(week).length && !window.confirm(`Remove week ${weekIndex + 1} and its routine assignments?`)) return;
      weeks.splice(weekIndex, 1);
      selectedWeeks.set(program.id, Math.min(weekIndex, weeks.length - 1));
      edit({ redraw: true, focus: weekChoice.id });
    });
    removeWeek.disabled = weeks.length === 1;
    const weekToolbar = element("div", "", "programs-toolbar");
    weekToolbar.append(label("Training week", weekChoice), addWeek, removeWeek);
    editor.append(weekToolbar);
    if (scheduleBlocksWeek && weeks.length < maximumWeeks) {
      editor.append(element("p", "Choose an earlier start date to make room for another week.", "hint"));
    }

    const assignments = element("fieldset", "", "programs-assignments");
    assignments.append(element("legend", `Week ${weekIndex + 1} schedule`));
    const grid = element("div", "", "programs-days");
    const routineOptions = [["", "Rest"], ...draft.routines.map(({ id, name }) => [id, name.trim() || "Untitled routine"])];
    for (const day of weekdays) {
      const dayKey = day.toLowerCase();
      const control = selection(`programs-day-${dayKey}`, routineOptions, week[dayKey] ?? "");
      control.addEventListener("change", () => {
        if (control.value) week[dayKey] = control.value;
        else delete week[dayKey];
        edit({ redraw: false });
      });
      grid.append(label(day, control));
    }
    assignments.append(grid);
    if (!draft.routines.length) assignments.append(element("p", "Create a routine above to add it to a training day.", "hint"));
    editor.append(assignments);

    const scheduling = element("section", "", "programs-scheduling");
    scheduling.setAttribute("aria-label", "Program schedule");
    scheduling.append(activeStatus);
    showSchedule();
    const start = element("input");
    start.type = "date";
    start.id = "programs-start";
    const scheduledStart = isScheduled ? active.startDate : "";
    const remembered = startDates.get(program.id);
    start.value = remembered?.scheduledStart === scheduledStart ? remembered.value : scheduledStart || suggestedStart();
    const startHint = element("p", "", "hint programs-start-hint");
    startHint.id = "programs-start-hint";
    startHint.setAttribute("aria-live", "polite");
    start.setAttribute("aria-describedby", startHint.id);
    const schedule = button(isScheduled ? "Update start" : active ? "Replace scheduled program" : "Schedule program", () => {
      if (!name.reportValidity() || !isProgramStart(start.value, weeks.length)) return;
      draft.activeProgram = { programId: program.id, startDate: start.value };
      startDates.delete(program.id);
      edit({ redraw: true, focus: "programs-stop" });
    }, "button");
    schedule.id = "programs-schedule";

    function showStart() {
      const validStart = isProgramStart(start.value, weeks.length);
      const unchanged = scheduledStart === start.value;
      let message = "Choose a valid Monday for the full program.";
      if (validStart) message = unchanged ? "" : `Ends ${window.FitnessLog.formatDate(endDate(start.value, weeks.length))}.`;
      if (startHint.textContent !== message) startHint.textContent = message;
      schedule.disabled = !validStart || unchanged;
    }

    start.addEventListener("input", () => {
      startDates.set(program.id, { scheduledStart, value: start.value });
      showStart();
    });
    const scheduleToolbar = element("div", "", "programs-toolbar");
    scheduleToolbar.append(label("Start Monday", start), schedule);
    if (active) {
      const stop = button("Stop program", () => {
        if (!name.reportValidity()) return;
        draft.activeProgram = null;
        startDates.delete(active.programId);
        edit({ redraw: true, focus: start.id });
      });
      stop.id = "programs-stop";
      scheduleToolbar.append(stop);
    }
    showStart();
    scheduling.append(scheduleToolbar, startHint,
      element("p", "One-off changes take priority. The recurring weekly plan applies outside program dates. Save the routine plan to apply changes.", "hint"));
    editor.append(scheduling);
  }

  window.FitnessPrograms = { render };
})();
