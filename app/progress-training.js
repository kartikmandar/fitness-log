"use strict";

(() => {
  const log = window.FitnessLog;
  const dateOptions = { month: "short", day: "numeric" };
  const datedWeekOptions = { ...dateOptions, year: "numeric" };
  const number = new Intl.NumberFormat("en-GB");
  const initialGroupCount = 6;
  let selectedGroup;
  let comparisonWeek;
  let expanded = false;

  function node(tag, className = "", text = "") {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text) element.textContent = text;
    return element;
  }

  function shortRange({ weekStart, weekEnd }, options = dateOptions) {
    const start = log.formatDate(weekStart, options);
    return weekStart === weekEnd ? start : `${start} – ${log.formatDate(weekEnd, options)}`;
  }

  function amount(value) {
    return value == null ? "—" : number.format(value);
  }

  function dayPlan(date, today, getPlan) {
    if (date < today || !getPlan) return null;
    const { routine, hasOverride, rotation } = getPlan(date);
    if (rotation && date > today) return { status: "conditional" };
    if (routine) return { status: rotation?.completed ? "completed" : "scheduled", name: routine.name };
    return { status: hasOverride ? "skipped" : "rest" };
  }

  function planLabel(plan) {
    if (!plan) return "";
    if (plan.status === "scheduled") return `Planned workout: ${plan.name}`;
    if (plan.status === "completed") return `Completed rotation: ${plan.name}`;
    if (plan.status === "conditional") return "Workout depends on rotation progress";
    if (plan.status === "skipped") return "Workout skipped in the schedule";
    return "No workout scheduled";
  }

  function renderWorkoutWeek(records, start, { today, min, max, planned, choose }) {
    const section = node("section", "progress-workout-week");
    const heading = node("h3", "", "Workouts by day");
    heading.id = "progress-workout-week-title";
    section.setAttribute("aria-labelledby", heading.id);
    const list = node("ul", "progress-workout-days");
    const short = { scheduled: "Planned", conditional: "Rotation", completed: "Logged", skipped: "Skipped", rest: "Rest" };
    Array.from({ length: 7 }, (_, index) => log.shift(start, index)).forEach((date) => {
      if (date < min || date > max) return;
      const logged = date <= today && log.hasWorkoutDay(records[date]);
      const plan = dayPlan(date, today, planned);
      const status = logged ? "logged" : plan?.status ?? "unlogged";
      const row = node("li");
      const button = node("button", "button progress-workout-day");
      const fullDate = log.formatDate(date, { weekday: "long", day: "numeric", month: "short" });
      const description = [logged && "Workout logged", planLabel(plan)].filter(Boolean).join(", ");
      button.type = "button";
      button.id = `progress-workout-day-${date}`;
      button.dataset.status = status;
      button.setAttribute("aria-label", `${fullDate}${date === today ? ", today" : ""}. ${description || "No workout logged"}.`);
      if (date === today) button.setAttribute("aria-current", "date");
      button.append(node("span", "", log.formatDate(date, { weekday: "short" })),
        node("strong", "", String(Number(date.slice(-2)))),
        node("span", "", logged ? "Logged" : short[status] ?? "—"));
      button.addEventListener("click", () => choose(date));
      row.append(button);
      list.append(row);
    });
    section.append(heading, list);
    return section;
  }

  function comparisonRows(current, comparison, names) {
    const currentMuscles = new Map(current.byMuscle.map((item) => [item.muscle, item]));
    const comparisonMuscles = new Map(comparison.byMuscle.map((item) => [item.muscle, item]));
    const keys = new Set([...currentMuscles.keys(), ...comparisonMuscles.keys()]);
    function count(item, week) {
      return week.totalWorkSets == null ? null : (item?.sets ?? 0);
    }
    const groups = [...keys].map((muscle) => ({
      key: muscle, name: names[muscle],
      current: count(currentMuscles.get(muscle), current), comparison: count(comparisonMuscles.get(muscle), comparison),
      exercises: currentMuscles.get(muscle)?.exercises ?? [], comparisonExercises: comparisonMuscles.get(muscle)?.exercises ?? []
    }));
    groups.sort((left, right) => (right.current ?? 0) - (left.current ?? 0) ||
      (right.comparison ?? 0) - (left.comparison ?? 0) || left.name.localeCompare(right.name));
    if (current.unclassifiedSets || comparison.unclassifiedSets) {
      groups.push({
        key: "unclassified", name: "Unclassified", current: count({ sets: current.unclassifiedSets }, current),
        comparison: count({ sets: comparison.unclassifiedSets }, comparison), exercises: current.unclassifiedExercises,
        comparisonExercises: comparison.unclassifiedExercises
      });
    }
    return groups;
  }

  function bar(value, max, variant) {
    const row = node("span", `muscle-series muscle-series-${variant}`);
    const meter = node("meter");
    meter.min = 0;
    meter.max = max;
    meter.value = value ?? 0;
    row.setAttribute("aria-hidden", "true");
    row.append(meter, node("span", "", amount(value)));
    return row;
  }

  function exerciseBreakdown(panel, title, group, current, comparison) {
    title.textContent = `${group.name} by exercise`;
    const thisWeek = new Map(group.exercises.map((item) => [item.exerciseId, item]));
    const comparedWeek = new Map(group.comparisonExercises.map((item) => [item.exerciseId, item]));
    const exercises = new Map([...comparedWeek, ...thisWeek]);
    const rows = [...exercises.values()].sort((left, right) =>
      (thisWeek.get(right.exerciseId)?.sets ?? 0) - (thisWeek.get(left.exerciseId)?.sets ?? 0) ||
      (comparedWeek.get(right.exerciseId)?.sets ?? 0) - (comparedWeek.get(left.exerciseId)?.sets ?? 0) ||
      left.name.localeCompare(right.name));
    const content = [];
    for (const { exerciseId, name } of rows) {
      const row = node("tr");
      const exercise = node("th", "", name);
      exercise.scope = "row";
      row.append(exercise,
        node("td", "", amount(thisWeek.get(exerciseId)?.sets ?? (current.totalWorkSets == null ? null : 0))),
        node("td", "", amount(comparedWeek.get(exerciseId)?.sets ?? (comparison.totalWorkSets == null ? null : 0))));
      content.push(row);
    }
    panel.replaceChildren(...content);
  }

  function weeklyTargets(week, names) {
    const targets = window.FitnessPreferences.muscleSetTargets();
    const goals = Object.entries(targets).sort(([first], [second]) => names[first].localeCompare(names[second]));
    const panel = node("section", "muscle-weekly-targets");
    panel.id = "muscle-weekly-targets";
    panel.setAttribute("aria-labelledby", "muscle-weekly-target-title");
    const title = node("h3", "", "Weekly targets");
    title.id = "muscle-weekly-target-title";
    const edit = node("button", "button quiet", goals.length ? "Edit targets" : "Set targets");
    edit.id = "edit-muscle-set-targets";
    edit.type = "button";
    edit.setAttribute("aria-label", goals.length ? "Edit weekly muscle targets" : "Set weekly muscle targets");
    edit.addEventListener("click", () => window.dispatchEvent(new CustomEvent("fitness:edit-muscle-targets")));
    const header = node("div", "muscle-weekly-target-heading");
    header.append(title, edit);
    panel.append(header);
    if (!goals.length) return panel;

    const recorded = new Map(week.byMuscle.map(({ muscle, sets }) => [muscle, sets]));
    const list = node("ul", "muscle-weekly-target-list");
    for (const [muscle, target] of goals) {
      const sets = recorded.get(muscle) ?? 0;
      const row = node("li");
      row.dataset.muscleTarget = muscle;
      const meter = node("meter");
      meter.min = 0;
      meter.max = target;
      meter.value = Math.min(sets, target);
      meter.setAttribute("aria-hidden", "true");
      row.append(node("strong", "", names[muscle]), node("span", "", `${number.format(sets)} / ${number.format(target)} sets`), meter);
      list.append(row);
    }
    panel.append(list);
    return panel;
  }

  function renderMuscles(records, selectedWeek) {
    const section = node("section", "card progress-muscles");
    section.setAttribute("aria-labelledby", "progress-muscles-title");
    const heading = node("h2", "", "Work sets by muscle");
    heading.id = "progress-muscles-title";
    section.append(heading);
    const model = window.FitnessProgressMuscles;
    const today = log.today();
    const available = model.completedComparisonWeeks(records, selectedWeek, today);
    const chosen = available.includes(comparisonWeek) ? comparisonWeek : "";
    if (available.length) {
      const field = node("label", "muscle-compare-control", "Compare with");
      const picker = node("select", "touch-select");
      picker.id = "muscle-comparison-week";
      picker.add(new Option("Previous week", ""));
      for (const weekStart of available) {
        picker.add(new Option(shortRange({ weekStart, weekEnd: log.shift(weekStart, 6) }, datedWeekOptions), weekStart));
      }
      picker.value = chosen;
      picker.addEventListener("change", () => {
        comparisonWeek = picker.value;
        section.replaceWith(renderMuscles(records, selectedWeek));
        document.getElementById(picker.id)?.focus({ preventScroll: true });
      });
      field.append(picker);
      section.append(field);
    }
    const { current, comparison } = model.compare(records, selectedWeek, window.FitnessLibrary.getExercise,
      { throughDate: today, comparisonWeek: chosen });
    if (current.weekStart === log.monday(today)) section.append(weeklyTargets(current, model.muscleGroups));
    const groups = comparisonRows(current, comparison, model.muscleGroups);
    if (!groups.length) {
      section.append(node("p", "progress-empty", "Log a work set in either week to see which muscles it trained."));
      return section;
    }

    const comparisonLabel = chosen ? "Comparison week" : "Previous week";
    const legendDates = chosen ? datedWeekOptions : dateOptions;
    const legend = node("ul", "muscle-legend");
    legend.append(node("li", "muscle-legend-current", `Selected week · ${shortRange(current, legendDates)}`),
      node("li", "muscle-legend-previous", `${comparisonLabel} · ${shortRange(comparison, legendDates)}`));
    const coverage = node("p", "hint muscle-coverage");
    coverage.textContent = current.totalWorkSets ?
      `${number.format(current.classifiedSets)} of ${number.format(current.totalWorkSets)} work sets classified in the selected week.` :
      "No work sets logged in the selected week.";
    const chart = node("ul", "muscle-chart");
    chart.id = "muscle-chart";
    const max = Math.max(1, ...groups.flatMap((group) => [group.current ?? 0, group.comparison ?? 0]));
    const expand = node("button", "button quiet muscle-expand");
    expand.id = "muscle-expand";
    expand.type = "button";
    expand.setAttribute("aria-controls", chart.id);
    expand.hidden = groups.filter(({ key }) => key !== "unclassified").length <= initialGroupCount;
    const detail = node("div", "muscle-detail");
    detail.id = "muscle-exercise-detail";
    const table = node("table", "muscle-exercises");
    const title = node("caption");
    title.id = "muscle-exercise-heading";
    const headers = node("tr");
    for (const label of ["Exercise", "Selected", chosen ? "Comparison" : "Previous"]) {
      const th = node("th", "", label);
      th.scope = "col";
      headers.append(th);
    }
    const head = node("thead");
    head.append(headers);
    const body = node("tbody");
    table.append(title, head, body);
    detail.append(table);
    const visible = () => {
      if (expanded || expand.hidden) return groups;
      const main = groups.filter(({ key }) => key !== "unclassified").slice(0, initialGroupCount);
      const unclassified = groups.find(({ key }) => key === "unclassified");
      if (unclassified) main.push(unclassified);
      return main;
    };

    function draw() {
      const shown = visible();
      const selected = shown.find(({ key }) => key === selectedGroup) ?? shown[0];
      selectedGroup = selected.key;
      chart.replaceChildren();
      for (const group of shown) {
        const row = node("li");
        const button = node("button", "muscle-row");
        button.id = `muscle-row-${group.key}`;
        button.type = "button";
        button.setAttribute("aria-pressed", String(group.key === selectedGroup));
        button.setAttribute("aria-controls", detail.id);
        const describe = (value) => value == null ? "no logged sets" : `${number.format(value)} ${value === 1 ? "set" : "sets"}`;
        button.setAttribute("aria-label", `${group.name}, selected week ${describe(group.current)}, ${comparisonLabel.toLowerCase()} ${describe(group.comparison)}`);
        const bars = node("span", "muscle-bars");
        bars.append(bar(group.current, max, "current"), bar(group.comparison, max, "previous"));
        button.append(node("strong", "", group.name), bars);
        button.addEventListener("click", () => {
          selectedGroup = group.key;
          draw();
          document.getElementById(button.id)?.focus({ preventScroll: true });
        });
        row.append(button);
        chart.append(row);
      }
      expand.textContent = expanded ? "Show fewer groups" : `Show all ${groups.length} groups`;
      expand.setAttribute("aria-expanded", String(expanded));
      exerciseBreakdown(body, title, selected, current, comparison);
    }

    expand.addEventListener("click", () => { expanded = !expanded; draw(); });
    const explanation = node("p", "hint progress-caption", "Compound sets count once for each primary muscle group they train. Warm-ups are excluded.");
    section.append(legend, coverage, chart, expand, detail, explanation);
    draw();
    return section;
  }

  window.FitnessTrainingProgress = { renderMuscles, renderWorkoutWeek };
})();
