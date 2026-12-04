"use strict";

(() => {
  const maximumFileBytes = 10 * 1024 * 1024;
  const pageSize = 20;
  const issuePageSize = 8;
  const candidateLimit = 8;
  const categories = {
    new: "Ready to add",
    existing: "Already logged",
    conflict: "Conflicts",
    unmapped: "Needs an exercise match"
  };
  const formats = { "fitness-log": "Fitness Log", hevy: "Hevy", strong: "Strong",
    "fitnotes-android": "FitNotes Android", "fitnotes-ios": "FitNotes iOS" };
  const weekdays = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];

  function node(tag, value = "", className = "") {
    const element = document.createElement(tag);
    element.textContent = value;
    element.className = className;
    return element;
  }

  function button(label, action, className = "button") {
    const control = node("button", label, className);
    control.type = "button";
    control.addEventListener("click", action);
    return control;
  }

  function select(entries) {
    const control = node("select");
    for (const [value, label] of entries) control.add(new Option(label, value));
    return control;
  }

  function field(label, control) {
    const element = node("label", label, "workout-csv-field");
    element.append(control);
    return element;
  }

  function key(value) {
    return value.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase();
  }

  function exerciseLabel(value) {
    return value.length > 120 ? `${value.slice(0, 119)}…` : value;
  }

  function describeSet(set) {
    const type = window.FitnessLog?.setTypes?.[set.setType] ?? "";
    const side = window.FitnessLog?.setSides?.[set.side] ?? "";
    return [
      set.plannedSetNumber != null && `Planned set ${set.plannedSetNumber}`,
      side,
      set.reps != null && `${set.reps} reps`,
      set.durationSeconds != null && `${set.durationSeconds} s`,
      set.distanceMeters != null && `${set.distanceMeters} m`,
      set.load != null && `${set.load} ${set.unit}`,
      set.resistance === "bodyweight" && "Bodyweight",
      set.resistance?.startsWith("band-") && `Band ${set.resistance.slice(5)}`,
      type,
      set.rpe != null && `RPE ${set.rpe}`,
      set.rir != null && `RIR ${set.rir}`
    ].filter(Boolean).join(" · ");
  }

  function setsList(title, sets) {
    const section = node("div", "", "workout-csv-set-list");
    section.append(node("strong", title));
    const list = node("ol");
    for (const set of sets.slice(0, 8)) {
      const item = node("li", describeSet(set));
      if (set.note) {
        const note = node("p", "", "hint workout-csv-set-note");
        note.append(node("strong", "Note"), document.createTextNode(` ${set.note}`));
        item.append(note);
      }
      list.append(item);
    }
    section.append(list);
    if (sets.length > 8) section.append(node("p", `First 8 of ${groupCount(sets.length, "set")} shown.`, "hint"));
    return section;
  }

  function dateLabel(date) {
    return window.FitnessLog?.formatDate?.(date, { day: "numeric", month: "short", year: "numeric" }) ?? date;
  }

  function weekdayLabel(day) {
    return day ? day[0].toUpperCase() + day.slice(1) : "";
  }

  function groupCount(count, label = "group") {
    return `${count.toLocaleString()} ${label}${count === 1 ? "" : "s"}`;
  }

  function selectionKey(group) {
    return JSON.stringify([group.date, group.sessionKey ?? group.slot, group.mappingKey ?? group.exerciseId ?? group.exerciseName]);
  }

  function pager(label, size, render) {
    let page = 0;
    const navigation = node("nav", "", "workout-csv-pagination");
    navigation.setAttribute("aria-label", `Pages of ${label}`);
    const position = node("p", "", "hint");
    position.setAttribute("role", "status");
    const previous = button(`Previous ${label}`, () => change(-1), "button quiet");
    const next = button(`Next ${label}`, () => change(1), "button quiet");
    navigation.append(position, previous, next);

    function change(offset) {
      page += offset;
      render();
      const current = offset > 0 ? next : previous;
      if (current.disabled) (offset > 0 ? previous : next).focus();
    }

    return {
      navigation,
      reset() { page = 0; },
      items(rows) {
        const pages = Math.ceil(rows.length / size);
        page = Math.max(0, Math.min(page, pages - 1));
        navigation.hidden = pages <= 1;
        if (pages > 1) position.textContent = `Page ${page + 1} of ${pages.toLocaleString()}`;
        previous.disabled = page === 0;
        next.disabled = page >= pages - 1;
        return rows.slice(page * size, (page + 1) * size);
      }
    };
  }

  function mount(container, { getRecords, getExercises,
    getCompatibility = () => window.FitnessLibrary?.workoutCsvCompatibility?.() ?? {}, apply, exportCsv, notify, prepare }) {
    const codec = window.FitnessWorkoutCsv;
    const merge = window.FitnessWorkoutCsvMerge;
    if (!codec || !merge) return;

    let generation = 0;
    let pendingText;
    let parsed;
    let review;
    let exercises = [];
    let exerciseNames = new Map();
    let sessionNumbers = new Map();
    let sessionsPerDate = new Map();
    let mappings = Object.create(null);
    let slots = Object.create(null);
    let excluded = new Set();
    let searching;
    let applying = false;
    let showWeight = false;
    let showDistance = false;

    const section = node("details", "", "workout-csv");
    const summary = node("summary", "Import or export workout CSV");
    const workspace = node("div", "", "workout-csv-body");
    const help = node("p", "Review a workout CSV from Fitness Log, Hevy, Strong, or FitNotes before saving selected sets.", "hint");
    const actions = node("div", "", "workout-csv-actions");
    const input = node("input");
    input.type = "file";
    input.accept = ".csv,text/csv";
    input.hidden = true;
    const choose = button("Choose CSV", () => input.click(), "button primary");
    const download = button("Export workout CSV", async () => {
      try {
        await exportCsv();
      } catch {
        feedback("Could not export workout sets.", true);
      }
    });
    const clear = button("Clear review", () => {
      reset();
      choose.focus();
    }, "button quiet");
    const status = node("p", "", "hint workout-csv-status");
    status.setAttribute("role", "status");
    status.hidden = true;

    const units = node("fieldset", "", "workout-csv-units");
    const weight = select([["", "Choose a unit"], ["kg", "Kilograms (kg)"], ["lb", "Pounds (lb)"]]);
    const distance = select([["", "Choose a unit"], ["m", "Metres (m)"], ["km", "Kilometres (km)"], ["mi", "Miles (mi)"]]);
    const weightField = field("Weight in this Strong file", weight);
    const distanceField = field("Distance in this Strong file", distance);
    const unitHelp = node("p", "Choose the units used in Strong for this export.", "hint");
    units.append(node("legend", "Strong export units"), unitHelp, weightField, distanceField);
    units.hidden = true;

    const area = node("div", "", "workout-csv-review");
    const heading = node("h3", "Review workout sets");
    heading.tabIndex = -1;
    const overview = node("p", "", "hint");
    const fitNotesHelp = node("p", "FitNotes exports a calendar date for each set. Review the exercise matches and workout slots before importing.", "hint");
    const totals = node("ul", "", "workout-csv-totals");
    totals.setAttribute("role", "list");
    totals.setAttribute("aria-label", "Groups by status");
    const issues = node("div", "", "workout-csv-issues");
    const issueHeading = node("h4");
    const issueList = node("ul");
    const issuePages = pager("issues", issuePageSize, renderIssues);
    issues.append(issueHeading, issueList, issuePages.navigation);
    const controls = node("div", "", "workout-csv-controls");
    const filter = select([["all", "All groups"], ...Object.entries(categories)]);
    const filterField = field("Show groups", filter);
    const chooseAll = button("Select all ready", () => updateSelection(true), "button quiet");
    const chooseNone = button("Clear selection", () => updateSelection(false), "button quiet");
    const selectionActions = node("div", "", "workout-csv-actions");
    selectionActions.append(chooseAll, chooseNone);
    controls.append(filterField, selectionActions);
    const groupList = node("div", "", "workout-csv-group-list");
    const groupPages = pager("groups", pageSize, () => {
      searching = undefined;
      renderGroups();
    });
    const footer = node("div", "", "workout-csv-footer");
    const selection = node("p", "", "hint");
    selection.setAttribute("role", "status");
    const save = button("Import selected sets", confirmImport, "button primary");
    footer.append(selection, save);
    area.append(heading, overview, fitNotesHelp, totals, issues, controls, groupList, groupPages.navigation, footer);
    area.hidden = true;

    actions.append(choose, download, clear, input);
    workspace.append(help, actions, status, units, area);
    section.append(summary, workspace);
    container.append(section);

    function feedback(message = "", error = false) {
      status.textContent = message;
      status.hidden = !message;
      status.classList.toggle("workout-csv-error", error);
    }

    function reset() {
      generation += 1;
      pendingText = parsed = review = searching = undefined;
      exercises = [];
      exerciseNames.clear();
      sessionNumbers.clear();
      sessionsPerDate.clear();
      mappings = Object.create(null);
      slots = Object.create(null);
      excluded.clear();
      groupPages.reset();
      issuePages.reset();
      showWeight = showDistance = false;
      weight.value = distance.value = "";
      filter.value = "all";
      area.hidden = units.hidden = clear.hidden = true;
      groupList.replaceChildren();
      issueList.replaceChildren();
      feedback();
    }

    function analyse(focus = false) {
      try {
        parsed = codec.parse(pendingText, {
          strongWeightUnit: weight.value || undefined,
          strongDistanceUnit: distance.value || undefined
        });
        showWeight ||= parsed.issues.some(({ code }) => code === "strong-weight-unit");
        showDistance ||= parsed.issues.some(({ code }) => code === "strong-distance-unit");
        searching = undefined;
        groupPages.reset();
        issuePages.reset();
        weightField.hidden = !showWeight;
        distanceField.hidden = !showDistance;
        units.hidden = !showWeight && !showDistance;
        if (units.hidden) pendingText = undefined;
        feedback();
        updateReview();
        if (focus) (units.hidden ? heading : showWeight ? weight : distance).focus();
      } catch {
        reset();
        feedback("Could not read this workout CSV. Choose an intact workout export from Fitness Log, Hevy, Strong, or FitNotes.", true);
      }
    }

    input.addEventListener("change", async () => {
      const file = input.files[0];
      input.value = "";
      if (!file || applying) return;
      reset();
      if (/\.fitnotes$/i.test(file.name)) {
        feedback("Open .fitnotes backups in FitNotes. Choose its workout spreadsheet CSV here.", true);
        return;
      }
      if (file.size > maximumFileBytes) {
        feedback("Choose a workout CSV up to 10 MB.", true);
        return;
      }
      const current = generation;
      clear.hidden = false;
      feedback("Reading workout CSV…");
      try {
        const [text] = await Promise.all([file.text(), prepare?.()]);
        if (generation !== current) return;
        pendingText = text;
        analyse(true);
      } catch {
        if (generation === current) {
          reset();
          feedback("Could not prepare the CSV review. Reconnect and try again.", true);
        }
      }
    });
    for (const unit of [weight, distance]) unit.addEventListener("change", () => analyse());
    filter.addEventListener("change", () => {
      groupPages.reset();
      searching = undefined;
      renderGroups();
    });

    function updateReview() {
      exercises = getExercises();
      exerciseNames = new Map(exercises.map(({ id, name }) => [id, name]));
      review = merge.preview(parsed, getRecords(), exercises, { ...getCompatibility(), mappings, slots });
      sessionNumbers = new Map();
      sessionsPerDate = new Map();
      for (const { date, sessionKey } of review.groups) {
        if (!sessionKey || sessionNumbers.has(sessionKey)) continue;
        const ordinal = (sessionsPerDate.get(date) ?? 0) + 1;
        sessionsPerDate.set(date, ordinal);
        sessionNumbers.set(sessionKey, ordinal);
      }
      area.hidden = false;
      const format = formats[review.format] ?? "Workout";
      overview.textContent = `${format} CSV · ${groupCount(review.rowCount, "row")} · ${groupCount(review.groups.length)}`;
      fitNotesHelp.hidden = review.format !== "fitnotes-android" && review.format !== "fitnotes-ios";
      totals.replaceChildren(...Object.entries(categories).map(([id, label]) => {
        const item = node("li", label);
        item.prepend(node("strong", `${review.counts[id].toLocaleString()} `));
        return item;
      }));
      renderIssues();
      renderGroups();
      refreshSelection();
    }

    function renderIssues() {
      const entries = review.issues;
      issues.hidden = entries.length === 0;
      if (issues.hidden) return;
      issueHeading.textContent = groupCount(entries.length, "issue");
      issueList.replaceChildren(...issuePages.items(entries).map(({ row, message }) => node("li", `Row ${row}: ${message}`)));
    }

    function chosenGroups() {
      return review.groups.filter((group) => group.status === "new" && !excluded.has(selectionKey(group)));
    }

    function refreshSelection() {
      const count = chosenGroups().length;
      const needsUnits = (showWeight && !weight.value) || (showDistance && !distance.value);
      selection.textContent = needsUnits ? "Choose the units used in the Strong file to continue." : `${groupCount(count)} selected.`;
      chooseAll.disabled = count === review.counts.new;
      chooseNone.disabled = count === 0;
      save.disabled = count === 0 || needsUnits || applying;
    }

    function updateSelection(selected) {
      for (const group of review.groups) {
        if (group.status !== "new") continue;
        const id = selectionKey(group);
        if (selected) excluded.delete(id);
        else excluded.add(id);
      }
      renderGroups();
      refreshSelection();
    }

    function searchPanel(group) {
      const panel = node("div", "", "workout-csv-match");
      const search = node("input");
      search.type = "search";
      search.maxLength = 100;
      search.placeholder = "e.g. chest press";
      const results = node("ul", "", "workout-csv-search-results");
      results.setAttribute("role", "list");
      const searchStatus = node("p", "", "hint");
      searchStatus.setAttribute("role", "status");
      panel.append(field("Search the exercise library", search), searchStatus, results);

      function populateMatches() {
        const query = key(search.value.trim());
        const terms = query.split(/\s+/).filter(Boolean);
        let matches = group.candidates;
        if (query.length >= 2) {
          matches = exercises.filter(({ id, name, aliases }) => {
            const text = key([name, id, ...(aliases ?? [])].join(" "));
            return terms.every((term) => text.includes(term));
          });
        }
        searchStatus.textContent = query.length >= 2
          ? matches.length ? `${groupCount(Math.min(matches.length, candidateLimit), "match")} shown.` : "No matching exercises."
          : matches.length ? "Possible matches" : "Enter at least two characters to search.";
        results.replaceChildren(...matches.slice(0, candidateLimit).map(({ id, name }) => {
          const item = node("li");
          const duplicate = matches.some((item) => item.name === name && item.id !== id);
          const choose = button(name, () => {
            mappings[group.mappingKey] = id;
            searching = undefined;
            updateReview();
            feedback("Exercise match updated for this file.");
            filter.focus();
          }, "button quiet workout-csv-match-option");
          if (duplicate) choose.append(node("small", id));
          item.append(choose);
          return item;
        }));
      }
      search.addEventListener("input", populateMatches);
      populateMatches();
      return panel;
    }

    function slotPicker(group) {
      const dateWeekday = weekdays[(new Date(`${group.date}T00:00:00Z`).getUTCDay() + 6) % 7];
      const options = [["", `Date’s weekday (${weekdayLabel(dateWeekday)})`],
        ...weekdays.filter((day) => day !== dateWeekday).map((day) => [day, weekdayLabel(day)])];
      const control = select(options);
      control.setAttribute("aria-label", "Workout slot");
      control.value = slots[group.sessionKey] ?? "";
      control.addEventListener("change", () => {
        if (control.value) slots[group.sessionKey] = control.value;
        else delete slots[group.sessionKey];
        updateReview();
        feedback("Workout slot updated for this source session.");
        filter.focus();
      });
      const container = node("div", "", "workout-csv-slot");
      const instruction = group.sourceExercise === undefined ? "Changes the slot for all sets in this source session on this date." :
        "Changes the slot for all FitNotes sets on this date.";
      container.append(field("Workout slot", control), node("p", instruction, "hint"));
      return container;
    }

    function groupCard(group, firstFitNotesForDate) {
      const card = node("article", "", "workout-csv-group");
      const top = node("div", "", "workout-csv-group-heading");
      const label = exerciseLabel(exerciseNames.get(group.exerciseId) ?? group.exerciseName);
      top.append(node("h4", label), node("span", categories[group.status], `workout-csv-tag workout-csv-tag-${group.status}`));
      const when = node("p", "", "hint workout-csv-group-date");
      const date = node("time", dateLabel(group.date));
      date.dateTime = group.date;
      const multipleSessions = group.sessionKey && sessionsPerDate.get(group.date) > 1;
      const session = multipleSessions ? ` · Session ${sessionNumbers.get(group.sessionKey)}` : "";
      when.append(date, document.createTextNode(`${session} · ${weekdayLabel(group.slot)} slot · ${groupCount(group.sets.length, "set")}`));
      card.append(top, when);
      if (group.sourceCategory) card.append(node("p", `FitNotes category ${exerciseLabel(group.sourceCategory)}`, "hint"));
      if (group.status === "new") {
        const check = node("input");
        check.type = "checkbox";
        const id = selectionKey(group);
        check.checked = !excluded.has(id);
        check.setAttribute("aria-label", `Include ${label}, ${dateLabel(group.date)}, ${weekdayLabel(group.slot)} slot`);
        check.addEventListener("change", () => {
          if (check.checked) excluded.delete(id);
          else excluded.add(id);
          refreshSelection();
        });
        const checkLabel = node("label", "", "checkbox-label workout-csv-include");
        checkLabel.append(check, node("span", "Include these sets"));
        card.append(checkLabel);
      }
      if (group.reason) card.append(node("p", group.reason, "hint workout-csv-reason"));
      if (group.status !== "unmapped") {
        const details = node("details", "", "workout-csv-set-details");
        const comparison = node("div", "", "workout-csv-sets");
        comparison.append(setsList("From CSV", group.sets));
        if (group.existingSets?.length) comparison.append(setsList("Already logged", group.existingSets));
        details.append(node("summary", group.status === "conflict" ? "Compare sets" : "View sets"), comparison);
        card.append(details);
      }
      if (group.mappingKey !== undefined) {
        const open = searching === group.key;
        const match = button(open ? "Close exercise search" : group.status === "unmapped" ? "Match exercise" : "Change exercise match", () => {
          searching = open ? undefined : group.key;
          renderGroups();
          (open ? filter : groupList.querySelector("input[type=search]"))?.focus();
        }, "button quiet");
        match.setAttribute("aria-expanded", String(open));
        card.append(match);
        if (open) card.append(searchPanel(group));
      }
      if (group.sessionKey && (firstFitNotesForDate || multipleSessions || group.status === "conflict" ||
          (group.sourceExercise === undefined && Object.hasOwn(slots, group.sessionKey)))) {
        card.append(slotPicker(group));
      }
      return card;
    }

    function renderGroups() {
      const groups = review.groups.filter(({ status }) => filter.value === "all" || status === filter.value);
      const dates = new Set();
      groupList.replaceChildren(...groupPages.items(groups).map((group) => {
        const firstFitNotesForDate = group.sourceExercise !== undefined && !dates.has(group.date);
        if (firstFitNotesForDate) dates.add(group.date);
        return groupCard(group, firstFitNotesForDate);
      }));
      if (!groups.length) groupList.append(node("p", "No groups in this view.", "hint"));
    }

    async function confirmImport() {
      if (save.disabled || applying) return;
      const selected = chosenGroups();
      const sets = selected.reduce((total, group) => total + group.sets.length, 0);
      const issues = review.issues.length ? ` Rows with issues are excluded.` : "";
      if (!window.confirm(`Import ${groupCount(sets, "set")} from ${groupCount(selected.length)}?${issues}`)) return;
      applying = true;
      choose.disabled = download.disabled = clear.disabled = true;
      area.inert = units.inert = true;
      feedback("Saving selected workout sets…");
      try {
        const groups = selected.map(({ date, slot, exerciseId, sets }) => ({ date, slot, exerciseId, sets }));
        const result = await apply(groups, { external: review.format !== "fitness-log" });
        updateReview();
        const summary = [`${groupCount(result.applied)} imported`, result.existing && `${groupCount(result.existing)} already logged`,
          result.conflicts && `${groupCount(result.conflicts)} still in conflict`].filter(Boolean).join(" · ");
        feedback(summary);
        notify?.(summary);
      } catch {
        feedback("Could not save these workout sets. Your CSV review is still open.", true);
      } finally {
        applying = false;
        choose.disabled = download.disabled = clear.disabled = false;
        area.inert = units.inert = false;
        refreshSelection();
      }
    }

    reset();
  }

  window.FitnessWorkoutCsvReview = { mount };
})();
