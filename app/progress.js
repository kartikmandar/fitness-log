"use strict";

(function (window) {
  const log = window.FitnessLog;
  const dateOptions = { month: "short", day: "numeric" };
  const nightDateOptions = { weekday: "short", ...dateOptions };
  const whole = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 });
  const decimal = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 1 });
  const compact = new Intl.NumberFormat("en-GB", { notation: "compact", maximumFractionDigits: 1 });
  const signedWeight = new Intl.NumberFormat("en-GB", {
    minimumFractionDigits: 1, maximumFractionDigits: 1, signDisplay: "exceptZero"
  });
  const defaultTrendWeeks = 8;
  const observers = new WeakMap();
  let selectedMetric = "strength";
  let selectedExercise = "";
  let selectedExerciseSide;
  let selectedSetup = "";
  const selectedLoadSetups = new Map();
  let selectedExerciseMetric = "";
  let selectedHealth = "";

  function node(tag, className = "", text = "") {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text) element.textContent = text;
    return element;
  }

  function label(text, control) {
    const element = node("label", "progress-label");
    element.append(node("span", "", text), control);
    return element;
  }

  function weekLabel(week) {
    return log.formatDate(week, dateOptions);
  }

  function sleepTime(minutes) {
    const rounded = Math.round(minutes);
    return `${Math.floor(rounded / 60)}h ${String(rounded % 60).padStart(2, "0")}m`;
  }

  function weeklyWeight(records, start, through) {
    const readings = [];
    for (let offset = 0; offset < 7; offset += 1) {
      const date = log.shift(start, offset);
      if (date > through) break;
      const entry = records[date];
      const fromJournal = entry?.weight != null;
      const value = fromJournal ? entry.weight : entry?.health?.weightKg;
      if (Number.isFinite(value) && value > 0) readings.push({ date, value, fromJournal });
    }
    const count = readings.length;
    const average = count ? readings.reduce((sum, { value }) => sum + value, 0) / count : null;
    return { average, count, readings };
  }

  function formatWeight(value) {
    return `${value.toFixed(1)} ${log.unit("weight")}`;
  }

  function weightDayCount(count) {
    return `${count} ${count === 1 ? "day" : "days"}`;
  }

  function weightComparisonText({ previous, through, partial }, current) {
    const period = partial ? `Previous week through ${log.formatDate(through, { weekday: "long" })}` : "Previous week";
    if (!previous.count) return `${period} · No weigh-ins.`;
    const average = formatWeight(log.displayMeasurement("weight", previous.average));
    const baseline = `${period} · ${average} from ${weightDayCount(previous.count)}.`;
    if (!current.count) return baseline;
    const change = log.displayMeasurement("weight", current.average - previous.average);
    return `${baseline} Change ${signedWeight.format(change)} ${log.unit("weight")}.`;
  }

  function weeklyWaist(records, start) {
    for (let day = 6; day >= 0; day -= 1) {
      const date = log.shift(start, day);
      const entry = records[date];
      const value = entry?.waist ?? entry?.health?.waistCm;
      if (Number.isFinite(value) && value > 0) return { date, value };
    }
    return null;
  }

  function measurementTicks(values) {
    const low = Math.max(0, Math.floor((Math.min(...values) - 0.2) * 2) / 2);
    const half = Math.max(0.5, Math.ceil(Math.max(...values) - low + 0.2) / 2);
    return [low, low + half, low + 2 * half];
  }

  function healthTicks(values, minimum) {
    const low = Math.min(...values);
    const high = Math.max(...values);
    if (low === 0 && high === 0) return minimum < 0 ? [-0.1, 0, 0.1] : [0, 0.5, 1];
    const range = high - low || Math.abs(high) * 0.06;
    const approximateStep = Math.max(0.001, range / 3);
    const magnitude = 10 ** Math.floor(Math.log10(approximateStep));
    const step = magnitude * ([1, 2, 2.5, 5].find((factor) => magnitude * factor >= approximateStep) ?? 10);
    const floor = Math.max(minimum === 0 ? 0 : -Infinity, Math.floor(low / step - 0.15));
    const ceiling = Math.ceil(high / step + 0.15);
    return Array.from({ length: ceiling - floor + 1 }, (_, index) => (floor + index) * step);
  }

  function mealMetric({ label, title, average, days, targetKey }) {
    const mealsPerDay = (value) => `${decimal.format(value)} ${value === 1 ? "meal" : "meals"} per day`;
    return {
      tracking: "nutrition",
      label,
      title,
      color: "#804b62",
      value: (week) => week[average],
      format: decimal.format,
      point: mealsPerDay,
      targetKey,
      targetText: mealsPerDay,
      axis: () => [0, 1, 2, 3],
      axisLabel: whole.format,
      coverage: (week) => week[days] ? `Average from ${week[days]} of 7 days recorded` : "No counts recorded this week",
      missing: "Record a meal count in Workouts → Daily check-in to see a trend."
    };
  }

  function workoutDayCoverage(week, comparison) {
    const partial = comparison.through && comparison.through < week.weekEnd;
    const cutoff = partial ? `Through ${log.formatDate(comparison.through, { weekday: "long" })}. ` : "";
    const gap = week.trainingDays == null ? "No workout days logged. " : "";
    const label = partial ? "Previous week, same weekdays" : "Previous week";
    const count = comparison.previous == null
      ? "no workout days logged"
      : `${comparison.previous} workout ${comparison.previous === 1 ? "day" : "days"}`;
    return `${cutoff}${gap}${label} · ${count}.`;
  }

  function workoutTime(seconds, precise = false) {
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor(seconds % 3600 / 60);
    const remainder = seconds % 60;
    const parts = [];
    if (hours) parts.push(`${hours}h`);
    if (minutes) parts.push(`${minutes}m`);
    if (!parts.length || (precise && remainder)) parts.push(`${remainder}s`);
    return parts.join(" ");
  }

  function workoutTimeCoverage(week, { comparison, today }) {
    const timed = week.workoutTime;
    const current = timed.sessions
      ? `${timed.sessions} timed ${timed.sessions === 1 ? "workout" : "workouts"} on ${timed.days} ${timed.days === 1 ? "day" : "days"}.`
      : "No workout time saved this week.";
    const partial = comparison.through < log.shift(comparison.week, 6);
    const cutoff = partial ? `Through ${log.formatDate(today, { weekday: "long" })}. ` : "";
    const previous = comparison.seconds == null ? "no timed workouts" : workoutTime(comparison.seconds, true);
    return `${cutoff}${current} Previous week${partial ? ", same weekdays" : ""} · ${previous}.`;
  }

  const metrics = {
    strength: {
      label: "Workouts",
      title: "Days with logged workouts",
      color: "#396c53",
      value: (week) => week.trainingDays,
      format: whole.format,
      point: (value) => `${value} ${value === 1 ? "day" : "days"}`,
      targetKey: "trainingDaysPerWeek",
      targetText: (value) => `${value} workout ${value === 1 ? "day" : "days"} per week`,
      axis: (values) => {
        const top = Math.max(3, ...values);
        return top === 3 ? [0, 1, 2, 3] : [0, Math.ceil(top / 2), top];
      },
      axisLabel: whole.format,
      coverage: workoutDayCoverage,
      targetSummary: (week, target) => week.trainingDays == null ? null :
        `${week.trainingDays} of ${target} workout ${target === 1 ? "day" : "days"} logged · Current weekly target`,
      missing: "Log a workout to see your training consistency.",
      bars: true
    },
    workSets: {
      label: "Work sets",
      title: "Completed work sets",
      color: "#396c53",
      value: (week) => week.workSetCount,
      format: whole.format,
      point: (value) => `${value} work ${value === 1 ? "set" : "sets"}`,
      axis: (values) => {
        const step = Math.max(1, Math.ceil(Math.max(...values) / 4));
        return [0, step, step * 2, step * 3, step * 4];
      },
      axisLabel: whole.format,
      coverage: (week) => week.workSetCount == null ? "No set data this week" : "Counts recorded work, drop, and failure sets.",
      missing: "Log your sets to see a weekly total.",
      bars: true
    },
    workoutTime: {
      label: "Workout time",
      title: "Time in completed workouts",
      color: "#286865",
      value: (week) => week.workoutTime?.seconds,
      format: workoutTime,
      point: (value) => workoutTime(value, true),
      axis: (values) => {
        const peak = Math.max(...values);
        const quantum = peak >= 3600 ? 900 : peak >= 60 ? 60 : 15;
        const step = Math.max(quantum, Math.ceil(peak / (4 * quantum)) * quantum);
        return [0, step, step * 2, step * 3, step * 4];
      },
      axisLabel: (value) => workoutTime(value),
      fitAxisLabels: true,
      missing: "Save a workout duration to see a trend.",
      bars: true
    },
    weight: {
      tracking: "measurements",
      label: "Weight",
      title: "Average weight",
      color: "#22687b",
      value: (week) => log.displayMeasurement("weight", week.weight.average),
      format: formatWeight,
      targetKey: "weightGrams",
      chartTarget: (grams) => log.displayMeasurement("weight", grams / 1000),
      targetText: formatWeight,
      axis: measurementTicks,
      axisLabel: (value) => value.toLocaleString("en-GB", { maximumFractionDigits: 1 }),
      coverage: (week) => week.weight.count ? `From ${weightDayCount(week.weight.count)}` : "No weigh-ins this week",
      missing: "Add a weigh-in or import weight to see a trend."
    },
    waist: {
      tracking: "measurements",
      label: "Waist",
      title: "Weekly waist measurement",
      color: "#22687b",
      value: (week) => log.displayMeasurement("waist", week.waist?.value ?? null),
      format: (value) => `${value.toFixed(1)} ${log.unit("waist")}`,
      axis: measurementTicks,
      axisLabel: (value) => value.toLocaleString("en-GB", { maximumFractionDigits: 1 }),
      coverage: (week) => week.waist ? `Latest this week · ${weekLabel(week.waist.date)}` : "No waist measurement this week",
      missing: "Enter a waist measurement in Workouts → Food and measurements."
    },
    steps: {
      tracking: "health",
      label: "Steps",
      title: "Average daily steps",
      color: "#8a5d22",
      value: (week) => week.averageSteps,
      format: (value) => whole.format(value),
      point: (value) => `${whole.format(value)} steps per day`,
      targetKey: "dailySteps",
      targetText: (value) => `${whole.format(value)} steps per day`,
      axis: (values) => {
        const half = Math.ceil(Math.max(2_000, ...values) / 2_000) * 1_000;
        return [0, half, half * 2];
      },
      axisLabel: compact.format,
      coverage: (week) => week.stepDays ? `From ${week.stepDays} of 7 days` : "No step data this week",
      missing: "Enter steps in Settings or import health data."
    },
    sleep: {
      tracking: "health",
      label: "Sleep",
      title: "Average nightly sleep",
      color: "#5c527d",
      value: (week) => week.averageSleepMinutes,
      format: sleepTime,
      targetKey: "nightlySleepMinutes",
      targetText: (value) => `${sleepTime(value)} per night`,
      axis: (values) => {
        const half = Math.ceil(Math.max(480, ...values) / 120) * 60;
        return [0, half, half * 2];
      },
      axisLabel: (value) => `${value / 60}h`,
      coverage: (week) => week.sleepDays ? `From ${week.sleepDays} of 7 nights` : "No sleep data this week",
      missing: "Enter sleep in Settings or import health data."
    },
    proteinMeals: mealMetric({ label: "Protein meals", title: "Meals with protein", average: "averageProteinMeals",
      days: "proteinMealDays", targetKey: "proteinMealsPerDay" }),
    produceMeals: mealMetric({ label: "Fruit & veg", title: "Meals with fruit or veg", average: "averageProduceMeals",
      days: "produceMealDays", targetKey: "produceMealsPerDay" })
  };

  function clearPlot(plot) {
    observers.get(plot)?.disconnect();
    observers.delete(plot);
  }

  function drawChart(context, width, height, samples, ticks, metric) {
    context.font = "11px system-ui, sans-serif";
    const axisLabels = ticks.map(metric.axisLabel);
    const left = metric.fitAxisLabels
      ? Math.max(40, Math.ceil(Math.max(...axisLabels.map((text) => context.measureText(text).width))) + 10)
      : 40;
    const right = 10;
    const top = 12;
    const bottom = height - 23;
    const column = (width - left - right) / samples.length;
    const x = (index) => left + column * (index + 0.5);
    const y = (value) => bottom - (bottom - top) * ((value - ticks[0]) / (ticks.at(-1) - ticks[0]));
    context.textBaseline = "middle";
    context.textAlign = "right";
    for (const [index, tick] of ticks.entries()) {
      const position = y(tick);
      context.fillStyle = "#526961";
      context.fillText(axisLabels[index], left - 7, position);
      context.strokeStyle = "#dce6de";
      context.beginPath();
      context.moveTo(left, position);
      context.lineTo(width - right, position);
      context.stroke();
    }
    const dateLabels = samples.map(({ date }) => weekLabel(date));
    const dateWidths = dateLabels.map((label) => context.measureText(label).width);
    const labelStep = Math.max(1, Math.ceil((Math.max(...dateWidths) + 10) / column));
    context.textAlign = "center";
    samples.forEach(({ value }, i) => {
      if ((samples.length - i - 1) % labelStep === 0) {
        const halfLabel = dateWidths[i] / 2;
        const center = Math.max(halfLabel, Math.min(x(i), width - halfLabel));
        context.fillStyle = "#526961";
        context.fillText(dateLabels[i], center, bottom + 13);
      }
      if (value == null) return;
      const position = y(value);
      context.fillStyle = metric.color;
      context.strokeStyle = metric.color;
      context.lineWidth = 2.5;
      if (metric.bars) {
        const barWidth = Math.min(24, column * 0.6);
        const barHeight = Math.max(2, bottom - position);
        context.fillRect(x(i) - barWidth / 2, bottom - barHeight, barWidth, barHeight);
        return;
      }
      const previous = samples[i - 1]?.value;
      if (previous != null) {
        context.beginPath();
        context.moveTo(x(i - 1), y(previous));
        context.lineTo(x(i), position);
        context.stroke();
      }
      context.beginPath();
      context.arc(x(i), position, Math.max(2, Math.min(4, column / 4)), 0, Math.PI * 2);
      context.fill();
    });
    if (metric.target != null) {
      const position = y(metric.target);
      context.strokeStyle = "#5b6d64";
      context.lineWidth = 1.5;
      context.setLineDash([5, 4]);
      context.beginPath();
      context.moveTo(left, position);
      context.lineTo(width - right, position);
      context.stroke();
      context.setLineDash([]);
    }
  }

  function plotChart(plot, samples, metric) {
    clearPlot(plot);
    plot.replaceChildren();
    const values = samples.flatMap(({ value }) => value == null ? [] : [value]);
    if (!values.length) {
      plot.append(node("p", "progress-empty", metric.missing));
      return;
    }
    const ticks = metric.axis(metric.target == null ? values : [...values, metric.target]);
    const canvas = node("canvas", "progress-canvas");
    const descriptions = samples.map(({ date, value }) =>
      `${weekLabel(date)}: ${value == null ? "no recording" : (metric.point ?? metric.format)(value)}`);
    canvas.setAttribute("role", "img");
    const target = metric.target == null ? "" : ` Current target ${metric.targetText(metric.target)}.`;
    canvas.setAttribute("aria-label", `${metric.title} by week. ${descriptions.join(". ")}.${target}`);
    plot.append(canvas);
    const draw = () => {
      const width = Math.floor(plot.getBoundingClientRect().width);
      if (width <= 80) return;
      const height = 154;
      const pixelRatio = window.devicePixelRatio || 1;
      canvas.width = width * pixelRatio;
      canvas.height = height * pixelRatio;
      const context = canvas.getContext("2d");
      context.scale(pixelRatio, pixelRatio);
      drawChart(context, width, height, samples, ticks, metric);
    };
    const observer = new ResizeObserver(draw);
    observers.set(plot, observer);
    observer.observe(plot);
    draw();
  }

  function sleepStagesCard(start, stages) {
    const section = node("section", "progress-sleep-stages");
    const title = node("h3", "", "Sleep stages");
    title.id = "progress-sleep-stages-title";
    section.setAttribute("aria-labelledby", title.id);
    section.append(title);
    const today = log.today();
    const nights = Array.from({ length: 7 }, (_, index) => {
      const date = log.shift(start, index);
      return { date, reading: stages[date] };
    }).filter(({ date }) => date <= today);
    const measured = nights.filter(({ reading }) => reading);
    if (!measured.length) {
      section.append(node("p", "hint", "No synced sleep stages this week."));
      return section;
    }

    section.append(node("p", "hint", `Stages recorded on ${measured.length} of ${nights.length} ${nights.length === 1 ? "night" : "nights"}. Only intervals your device classified are shown.`));
    const table = node("table", "progress-sleep-nights");
    table.setAttribute("aria-labelledby", title.id);
    const labels = Object.entries(window.FitnessHealthView.sleepStages);
    const scale = Math.max(1, ...measured.flatMap(({ reading }) => Object.values(reading.minutes)));
    const thead = node("thead");
    const header = node("tr");
    for (const name of ["Night ending", ...labels.map(([, title]) => title)]) {
      const heading = node("th", "", name);
      heading.scope = "col";
      header.append(heading);
    }
    thead.append(header);
    const tbody = node("tbody");
    for (const { date, reading } of nights) {
      const row = node("tr");
      const day = node("th", "", log.formatDate(date, nightDateOptions));
      day.scope = "row";
      row.append(day);
      if (reading) {
        day.append(node("small", "", reading.source));
        for (const [key] of labels) {
          const value = reading.minutes[key];
          const cell = node("td", `progress-${key}`, value >= 60 ? sleepTime(value) : `${value} min`);
          const meter = node("meter");
          meter.min = 0;
          meter.max = scale;
          meter.value = value;
          meter.setAttribute("aria-hidden", "true");
          cell.append(meter);
          row.append(cell);
        }
      } else {
        const missing = node("td", "hint", "No stages recorded");
        missing.colSpan = labels.length;
        row.append(missing);
      }
      tbody.append(row);
    }
    table.append(thead, tbody);
    section.append(table);
    return section;
  }

  function overview(weeks, trackingEnabled, sleepStages, workoutComparison, durationState, durationOpen, workoutWeek, weightComparison) {
    const latest = { ...weeks.at(-1), trainingDays: workoutComparison.current };
    const section = node("section", "card progress-overview");
    const tiles = node("div", "progress-metrics");
    const chart = node("div", "progress-chart");
    const title = node("h2");
    const range = node("p", "progress-chart-range");
    const chartHeading = node("div", "progress-chart-heading");
    const graphic = node("div", "progress-plot");
    const caption = node("p", "hint progress-caption");
    const targetCaption = node("p", "hint progress-caption progress-target");
    const sources = sessionSources(latest.workSetSessions);
    const durationReport = durationState?.report;
    const durationSources = dailyWorkoutTimes(durationReport?.daily ?? [], durationOpen);
    const weightSummary = weightComparison && node("p", "hint progress-caption", weightComparisonText(weightComparison, latest.weight));
    if (weightSummary) weightSummary.id = "progress-weight-comparison";
    const weightSources = latest.weight?.count && dailyWeights(latest, weightComparison.open);
    const retryDuration = node("button", "button quiet", "Retry workout time");
    retryDuration.type = "button";
    retryDuration.id = "retry-workout-time";
    retryDuration.addEventListener("click", () => durationState?.retry?.());
    let stages;
    const buttons = new Map();
    chartHeading.append(title, range);
    chart.append(chartHeading, graphic, caption);
    if (weightSummary) chart.append(weightSummary);
    chart.append(targetCaption, sources, durationSources, retryDuration);
    if (weightSources) chart.append(weightSources);
    if (workoutWeek) chart.append(workoutWeek);
    const update = () => {
      const metric = metrics[selectedMetric];
      if (workoutWeek) workoutWeek.hidden = selectedMetric !== "strength";
      const showingDuration = selectedMetric === "workoutTime";
      const savedTarget = window.FitnessPreferences.targets()[metric.targetKey];
      const target = savedTarget == null || !metric.chartTarget ? savedTarget : metric.chartTarget(savedTarget);
      buttons.forEach((button, key) => button.setAttribute("aria-pressed", String(key === selectedMetric)));
      title.textContent = metric.title;
      range.textContent = `${weekLabel(weeks[0].weekStart)} – ${weekLabel(latest.weekStart)}`;
      caption.textContent = showingDuration
        ? (durationReport ? workoutTimeCoverage(latest, durationReport) : "")
        : metric.coverage(latest, workoutComparison);
      targetCaption.hidden = target == null;
      targetCaption.textContent = target == null ? "" :
        (metric.targetSummary?.(latest, target) ?? `Current target ${metric.targetText(target)}`);
      sources.hidden = selectedMetric !== "workSets" || !latest.workSetSessions.length;
      durationSources.hidden = !showingDuration || !durationReport?.daily.length;
      if (weightSummary) weightSummary.hidden = selectedMetric !== "weight";
      if (weightSources) weightSources.hidden = selectedMetric !== "weight";
      retryDuration.hidden = !showingDuration || !durationState?.error;
      if (selectedMetric === "sleep" && sleepStages && !stages) {
        stages = sleepStagesCard(latest.weekStart, sleepStages);
        chart.append(stages);
      }
      if (stages) stages.hidden = selectedMetric !== "sleep";
      const points = [...weeks.slice(0, -1), latest].map((week) => ({ date: week.weekStart, value: metric.value(week) }));
      const missing = showingDuration && !durationReport
        ? (durationState.error ? "Workout time couldn’t be loaded." : "Loading workout time…") : metric.missing;
      plotChart(graphic, points, { ...metric, target, missing });
      if (showingDuration) graphic.setAttribute("aria-busy", String(Boolean(durationState.loading)));
      else graphic.setAttribute("aria-busy", "false");
    };
    for (const [key, metric] of Object.entries(metrics)) {
      if (metric.tracking && !trackingEnabled(metric.tracking)) continue;
      if (key === "workoutTime" && !durationState) continue;
      const value = metric.value(latest);
      const button = node("button", `progress-metric progress-metric-${key}`);
      button.type = "button";
      button.id = `progress-metric-${key}`;
      button.append(node("span", "progress-metric-label", metric.label),
        node("strong", "progress-metric-value", value == null ? "—" : metric.format(value)));
      button.addEventListener("click", () => { selectedMetric = key; update(); });
      buttons.set(key, button);
      tiles.append(button);
    }
    tiles.dataset.metricCount = String(buttons.size);
    if (!buttons.has(selectedMetric)) selectedMetric = "strength";
    section.append(tiles, chart);
    update();
    return section;
  }

  function slotLabel(slot) {
    return `${slot[0].toUpperCase()}${slot.slice(1)} session`;
  }

  function sessionSources(sessions) {
    const details = node("details", "progress-sources");
    const list = node("ul", "progress-stat-list");
    for (const { date, slot, count, warmUps } of sessions) {
      const row = node("li");
      const label = node("span");
      label.append(node("strong", "", log.formatDate(date)), node("small", "", slotLabel(slot)));
      row.append(label, node("span", "", `${whole.format(count)} work ${count === 1 ? "set" : "sets"}` +
        (warmUps ? ` · ${warmUps} ${warmUps === 1 ? "warm-up" : "warm-ups"} excluded` : "")));
      list.append(row);
    }
    details.append(node("summary", "", "Work sets by session this week"), list);
    return details;
  }

  function dailyWorkoutTimes(days, open) {
    const details = node("details", "progress-sources");
    details.id = "progress-workout-time-days";
    details.open = open;
    const summary = node("summary", "", "Workout time by day");
    summary.id = "progress-workout-time-days-toggle";
    const list = node("ul", "progress-stat-list");
    for (const { date, seconds, sessions } of days) {
      const row = node("li");
      const label = node("span");
      label.append(node("strong", "", log.formatDate(date, nightDateOptions)),
        node("small", "", `${sessions} timed ${sessions === 1 ? "workout" : "workouts"}`));
      row.append(label, node("strong", "", workoutTime(seconds, true)));
      list.append(row);
    }
    details.append(summary, list);
    return details;
  }

  function dailyWeights(week, open) {
    const details = node("details", "progress-sources");
    details.id = "progress-weight-days";
    details.dataset.week = week.weekStart;
    details.open = open;
    const summary = node("summary", "", "Weigh-ins this week");
    summary.id = "progress-weight-days-toggle";
    const list = node("ul", "progress-stat-list");
    for (const { date, value, fromJournal } of [...week.weight.readings].reverse()) {
      const row = node("li");
      const label = node("span");
      label.append(node("strong", "", log.formatDate(date, nightDateOptions)),
        node("small", "", fromJournal ? "Journal" : "Synced health"));
      row.append(label, node("strong", "", formatWeight(log.displayMeasurement("weight", value))));
      list.append(row);
    }
    details.append(summary, list);
    return details;
  }

  function validWorkoutTime(report, week, count) {
    const isoDay = /^\d{4}-\d{2}-\d{2}$/;
    const wholeCount = (value) => Number.isSafeInteger(value) && value >= 0;
    const period = (value) => value && wholeCount(value.sessions) && wholeCount(value.days) &&
      value.days <= Math.min(value.sessions, 7) && (value.sessions
        ? value.days > 0 && wholeCount(value.seconds) : value.seconds === null);
    const comparison = report?.comparison;
    const end = log.shift(week, 6);
    return report?.week === week && isoDay.test(report.today) && Array.isArray(report.weeks) &&
      report.weeks.length === count && report.weeks.every((row, index) => period(row) &&
        row.week === log.shift(week, -7 * (count - 1 - index))) &&
      period(comparison) && comparison.week === log.shift(week, -7) &&
      isoDay.test(comparison.through) && comparison.through >= comparison.week && comparison.through < week &&
      Array.isArray(report.daily) && report.daily.length === report.weeks.at(-1).days &&
      report.daily.every((row, index, list) => row && isoDay.test(row.date) && row.date >= week &&
        row.date <= end && row.date <= report.today && (!index || row.date > list[index - 1].date) &&
        wholeCount(row.seconds) && Number.isSafeInteger(row.sessions) && row.sessions > 0);
  }

  function createWorkoutTimeReader(request, notify) {
    let active;
    let state;
    let sequence = 0;

    function load() {
      if (!active || state?.loading) return false;
      const { week, count } = active;
      const launched = ++sequence;
      state = { report: state?.report, loading: true, retry };
      void (async () => {
        try {
          const query = new URLSearchParams({ week, weeks: String(count) });
          const response = await request(`./api/workout-duration?${query}`);
          if (!response.ok) throw new Error("Workout time unavailable");
          const report = await response.json();
          if (!validWorkoutTime(report, week, count)) throw new Error("Invalid workout time report");
          if (launched !== sequence) return;
          state = { report, retry };
        } catch {
          if (launched !== sequence) return;
          state = { error: true, retry };
        }
        notify();
      })();
      return true;
    }

    function retry() {
      if (load()) notify();
    }

    return {
      read(week, count) {
        if (active?.week !== week || active.count !== count) {
          active = { week, count };
          state = undefined;
          load();
        }
        return state;
      },
      refresh: retry,
      clear() {
        sequence += 1;
        active = undefined;
        state = undefined;
      }
    };
  }

  function setupName({ resistance, setup, load, unit }) {
    const equipment = resistance === "bodyweight" ? "Bodyweight" :
      resistance === "external-load" ? `${load} ${unit}` : `Band ${resistance.slice(-1)}`;
    const additionalWeight = resistance !== "external-load" && load != null ? ` + ${load} ${unit}` : "";
    return [equipment + additionalWeight, setup].filter(Boolean).join(" · ");
  }

  function exerciseAxis(values, step) {
    const half = Math.ceil(Math.max(...values) / (step * 2)) * step;
    return [0, half, half * 2];
  }

  const bestSetMetrics = {
    reps: {
      label: "Best reps", field: "bestReps", title: "Most reps in one set",
      format: metricRepLabel,
      axis: (values) => exerciseAxis(values, 5), axisLabel: whole.format
    },
    durationSeconds: {
      label: "Longest set", field: "bestDurationSeconds", title: "Longest set duration",
      format: log.formatWorkoutDuration,
      axis: (values) => exerciseAxis(values, Math.max(...values) >= 3600 ? 1800 : Math.max(...values) > 60 ? 60 : 5),
      axisLabel: (value) => value >= 3600 ? `${value / 3600}h` : value >= 60 ? `${value / 60}m` : `${value}s`
    },
    distanceMeters: {
      label: "Longest distance", field: "bestDistanceMeters", title: "Longest set distance",
      format: log.formatWorkoutDistance,
      axis: (values) => exerciseAxis(values, Math.max(...values) > 5000 ? 1000 : Math.max(...values) > 100 ? 100 : 10),
      axisLabel: log.formatWorkoutDistance
    }
  };

  const exerciseMetrics = {
    ...bestSetMetrics,
    totalReps: {
      ...bestSetMetrics.reps, label: "Weekly reps", title: "Total reps", field: "totalReps",
      measurement: "reps", bars: true, fitAxisLabels: true, missingWeek: "No reps recorded for this setup this week."
    },
    totalDurationSeconds: {
      ...bestSetMetrics.durationSeconds, label: "Weekly duration", title: "Total duration", field: "totalDurationSeconds",
      measurement: "durationSeconds", bars: true, fitAxisLabels: true, missingWeek: "No time recorded for this setup this week."
    },
    totalDistanceMeters: {
      ...bestSetMetrics.distanceMeters, label: "Weekly distance", title: "Total distance", field: "totalDistanceMeters",
      measurement: "distanceMeters", bars: true, fitAxisLabels: true, missingWeek: "No distance recorded for this setup this week."
    },
    rir: {
      label: "Reps in reserve", field: "averageRir", title: "Average reps in reserve",
      format: (value) => `${decimal.format(value)} RIR`,
      axis: () => [0, 2, 4, 6, 8, 10], axisLabel: whole.format
    },
    estimatedOneRepMax: {
      label: "Estimated 1RM", title: "Estimated one-rep max",
      format: (value) => `${decimal.format(value)} ${log.unit("weight")}`,
      axis: (values) => healthTicks(values, 0),
      axisLabel: (value) => `${decimal.format(value)} ${log.unit("weight")}`,
      fitAxisLabels: true
    },
    weeklyLoadVolume: {
      label: "Weekly load volume", title: "Load volume",
      format: (value) => `${decimal.format(value)} ${log.unit("weight")}·reps`,
      axis: (values) => healthTicks([0, ...values], 0), axisLabel: compact.format,
      bars: true, fitAxisLabels: true
    }
  };

  function recordRow(name, value, { date, slot, setNumber, plannedSetNumber }, openSet) {
    const item = node("li");
    const position = plannedSetNumber === undefined ? `Set ${setNumber}` : `Planned set ${plannedSetNumber}`;
    const location = `${log.formatDate(date)} · ${slotLabel(slot)} · ${position}`;
    const details = node("span");
    details.append(node("strong", "", name), node("small", "", location));
    const amount = node("strong", "progress-best-value", value);
    if (openSet) {
      const button = node("button", "progress-source-set");
      button.type = "button";
      button.id = `progress-source-${date}-${slot}-${setNumber}`;
      button.setAttribute("aria-label", `Open saved set · ${location} · ${name} · ${value}`);
      button.append(details, amount);
      button.addEventListener("click", openSet);
      item.className = "progress-source-row";
      item.append(button);
    } else item.append(details, amount);
    return item;
  }

  function renderExerciseSources(details, context, title, rows, openSource) {
    details.open = Boolean(rows.length && details.open && details.dataset.context === context);
    details.dataset.context = context;
    details.hidden = !rows.length;
    details.replaceChildren();
    if (!rows.length) return;
    const summary = node("summary", "", title);
    summary.id = "progress-exercise-sources-toggle";
    const list = node("ul", "progress-stat-list");
    list.id = "progress-exercise-source-sets";
    const more = node("button", "button quiet", "Show more sets");
    more.type = "button";
    more.id = "progress-exercise-sources-more";
    more.setAttribute("aria-controls", list.id);
    let shown = 0;
    function showNext() {
      const batch = rows.slice(shown, shown + 12).map(({ label, value, source }) => recordRow(label, value, source,
        openSource && source.date <= log.today() ? () => openSource(source, context) : undefined));
      list.append(...batch);
      shown += batch.length;
      if (batch.length && document.activeElement === more) {
        const first = batch[0];
        const target = first.className === "progress-source-row" ? first.firstElementChild : first;
        if (target === first) target.tabIndex = -1;
        target.focus();
      }
      more.hidden = shown === rows.length;
    }
    more.addEventListener("click", showNext);
    details.append(summary, list, more);
    showNext();
  }

  function renderPersonalBests(panel, setup, exercise, measurement) {
    panel.replaceChildren();
    const best = setup?.metrics[measurement];
    panel.hidden = !best;
    if (!best) return;
    const metric = exerciseMetrics[measurement];
    const list = node("ul", "progress-stat-list");
    list.append(recordRow(metric.title, metric.format(best.value, exercise), best));
    const assisted = log.isAssistedLoad(`${exercise.name} ${setup.setup}`);
    const heaviest = assisted ? null : setup.heaviest;
    if (heaviest) {
      const load = `${heaviest.value} ${heaviest.unit}`;
      const context = heaviest.reps == null ? load : `${load} × ${metricRepLabel(heaviest.reps, exercise)}`;
      list.append(recordRow("Heaviest load in this setup", context, heaviest));
    }
    panel.append(node("h3", "", "Personal bests through this week"), list);
  }

  function metricRepLabel(reps, exercise) {
    return `${reps} ${reps === 1 ? "rep" : "reps"}${exercise.perSide ? " per side" : ""}`;
  }

  function exerciseSides(records, exerciseId, throughDate) {
    const observed = new Set();
    for (const [date, entry] of Object.entries(records)) {
      if (date > throughDate) continue;
      if (exerciseId === "chair-sit-to-stand" && entry.chairReps != null) observed.add("");
      for (const session of Object.values(entry.workouts ?? {})) {
        if (!Object.hasOwn(session, exerciseId)) continue;
        for (const set of session[exerciseId]) {
          if (set.setType !== "warm-up") observed.add(set.side ?? "");
        }
      }
    }
    const choices = Object.entries(log.setSides ?? {}).filter(([side]) => observed.has(side));
    if (choices.length && observed.has("")) choices.push(["", "Side not logged"]);
    return new Map(choices);
  }

  function canAnalyzeExternalLoad(exercise) {
    return exercise.loadMode === "external" && exercise.trackingType === "weight_reps"
      && !exercise.equipment?.some((gear) => gear === "bodyweight" || gear === "band" || gear === "resistance_band")
      && !log.isAssistedLoad(exercise.name)
      && !/\b(?:(?:pull|chin|push)[\s\p{Dash}]*ups?|dips?)\b/iu.test(exercise.name);
  }

  function renderStrengthEstimate(graphic, caption, panel, weeks, strength, exercise, side) {
    const metric = exerciseMetrics.estimatedOneRepMax;
    const series = weeks.map(({ weekStart }) => ({
      date: weekStart, value: log.displayMeasurement("weight", strength.weeks.get(weekStart)?.value)
    }));
    plotChart(graphic, series, {
      ...metric, title: [exercise.name, side, metric.title].filter(Boolean).join(" · "), color: "#396c53",
      missing: "No eligible work sets for this setup in these weeks."
    });
    caption.textContent = "Based on work sets with 1–10 reps and a recorded external load.";
    caption.hidden = false;
    const { best } = strength;
    const list = node("ul", "progress-stat-list");
    list.append(recordRow(`From ${decimal.format(best.load)} ${best.unit} × ${metricRepLabel(best.reps, exercise)}`,
      metric.format(log.displayMeasurement("weight", best.value)), best));
    panel.replaceChildren(node("h3", "", "Best estimate through this week"), list);
    panel.hidden = false;
  }

  function renderLoadVolume(graphic, caption, panel, weeks, volume, exercise, side) {
    const metric = exerciseMetrics.weeklyLoadVolume;
    const series = weeks.map(({ weekStart }) => ({
      date: weekStart, value: log.displayMeasurement("weight", volume.get(weekStart)?.kilogramsReps)
    }));
    plotChart(graphic, series, {
      ...metric, title: [exercise.name, side, metric.title].filter(Boolean).join(" · "), color: "#396c53",
      missing: "No sets with load and reps for this setup in these weeks."
    });
    const latest = volume.get(weeks.at(-1).weekStart);
    caption.textContent = latest
      ? `${metric.format(series.at(-1).value)} across ${latest.sets} work ${latest.sets === 1 ? "set" : "sets"} this week`
      : "No sets with load and reps for this setup this week.";
    caption.hidden = false;
    panel.replaceChildren();
    panel.hidden = true;
  }

  function liftCard(records, weeks, openSources, openSet) {
    const exercises = window.WorkoutPlan.knownExercises(records);
    const section = node("section", "card progress-lift");
    section.append(node("h2", "", "Exercise progress"));
    if (!exercises.size) {
      section.append(node("p", "hint", "Log an exercise to start seeing its progress."));
      return section;
    }
    const picker = node("select");
    picker.id = "progress-exercise";
    for (const [id, exercise] of exercises) picker.append(new Option(exercise.name, id));
    if (!exercises.has(selectedExercise)) {
      const latest = weeks.at(-1);
      selectedExercise = [...exercises.keys()].find((id) => log.exerciseTrends(records, latest.weekStart, id).length)
        ?? exercises.keys().next().value;
    }
    picker.value = selectedExercise;
    const controls = node("div", "progress-lift-controls");
    const graphic = node("div", "progress-plot");
    const caption = node("p", "hint progress-caption");
    const recordsPanel = node("div", "progress-records");
    const sourceDetails = node("details", "progress-sources progress-exercise-sources");
    sourceDetails.id = "progress-exercise-sources";
    sourceDetails.open = Boolean(openSources);
    sourceDetails.dataset.context = openSources ?? "";
    const draw = () => {
      const selectedWeek = weeks.at(-1);
      const throughDate = selectedWeek.weekEnd;
      const sides = exerciseSides(records, selectedExercise, throughDate);
      if (!sides.has(selectedExerciseSide)) selectedExerciseSide = sides.keys().next().value;
      const sideFilter = selectedExerciseSide === "" ? null : selectedExerciseSide;
      const savedExercise = exercises.get(selectedExercise);
      const exercise = sideFilter ? { ...savedExercise, perSide: false } : savedExercise;
      const available = log.exercisePersonalBests(records, selectedExercise, throughDate, sideFilter);
      controls.replaceChildren();
      if (sides.size) {
        const sidePicker = node("select");
        sidePicker.id = "progress-side";
        for (const [side, name] of sides) sidePicker.append(new Option(name, side));
        sidePicker.value = selectedExerciseSide;
        sidePicker.addEventListener("change", () => {
          selectedExerciseSide = sidePicker.value;
          draw();
          document.getElementById(sidePicker.id)?.focus({ preventScroll: true });
        });
        controls.append(label("Side", sidePicker));
      }
      const analyzeLoad = canAnalyzeExternalLoad(exercise);
      const strengthSetups = analyzeLoad
        ? log.exerciseStrengthEstimates(records, selectedExercise, throughDate, sideFilter) : null;
      const currentDate = log.today();
      const volumeThrough = throughDate < currentDate ? throughDate : currentDate;
      const volumeSetups = analyzeLoad
        ? log.exerciseLoadVolumes(records, selectedExercise, volumeThrough, sideFilter) : null;
      const setupOptionsFor = (data) => {
        const options = new Map();
        for (const item of available) {
          if (item.resistance === "external-load" && data?.has(item.setup) && !options.has(item.setup)) {
            options.set(item.setup, item);
          }
        }
        return options;
      };
      const combinedSetups = new Map([
        ["estimatedOneRepMax", setupOptionsFor(strengthSetups)],
        ["weeklyLoadVolume", setupOptionsFor(volumeSetups)]
      ]);
      const chooseSetup = (metric, current) => {
        const combined = combinedSetups.get(metric);
        if (!combined?.size) return current;
        const selected = combined.get(selectedLoadSetups.get(metric)) ?? combined.get(current?.setup)
          ?? combined.values().next().value;
        if (!selectedLoadSetups.has(metric)) selectedLoadSetups.set(metric, selected.setup);
        return current?.resistance === "external-load" && current.setup === selected.setup ? current : selected;
      };
      let active = chooseSetup(selectedExerciseMetric, available.find(({ key }) => key === selectedSetup) ?? available[0]);
      const weeklyGroups = weeks.map(({ weekStart }) => ({
        date: weekStart, groups: log.exerciseTrends(records, weekStart, selectedExercise, sideFilter)
      }));
      const groupsForSetup = (key) => weeklyGroups.map(({ date, groups }) => ({
        date, group: groups.find((group) => log.exerciseSetupKey(group) === key)
      }));
      let selectedWeeks = groupsForSetup(active?.key);
      const hasRir = selectedWeeks.some(({ group }) => group?.rirCount);
      const observedMetrics = Object.entries(exerciseMetrics).filter(([key, metric]) => {
        if (key === "rir") return hasRir;
        const setupOptions = combinedSetups.get(key);
        if (setupOptions) return setupOptions.size > 0;
        if (metric.measurement) return selectedWeeks.some(({ group }) => group?.measurementCounts[metric.measurement]);
        return active?.metrics[key] != null;
      });
      const preferredMetrics = log.workoutMeasurements(exercise.trackingType);
      if (!observedMetrics.some(([key]) => key === selectedExerciseMetric)) {
        selectedExerciseMetric = preferredMetrics.find((key) => observedMetrics.some(([observed]) => observed === key))
          ?? observedMetrics[0]?.[0] ?? preferredMetrics[0];
        const nextSetup = chooseSetup(selectedExerciseMetric, active);
        if (nextSetup?.key !== active?.key) selectedWeeks = groupsForSetup(nextSetup?.key);
        active = nextSetup;
      }
      selectedSetup = active?.key ?? "";
      const setupChoices = combinedSetups.get(selectedExerciseMetric);
      const setupOptions = setupChoices ? [...setupChoices.values()] : available;
      const setupLabel = (item) => setupChoices ? item.setup || "No setup recorded" : setupName(item);
      if (setupOptions.length > 1) {
        const setups = node("select");
        setups.id = "progress-setup";
        for (const item of setupOptions) setups.append(new Option(setupLabel(item), item.key));
        setups.value = setupChoices ? setupChoices.get(active.setup).key : selectedSetup;
        setups.addEventListener("change", () => {
          selectedSetup = setups.value;
          if (setupChoices) selectedLoadSetups.set(selectedExerciseMetric,
            setupOptions.find((item) => item.key === selectedSetup).setup);
          draw();
          document.getElementById(setups.id)?.focus({ preventScroll: true });
        });
        controls.append(label(setupChoices ? "Setup" : "Resistance and setup", setups));
      } else if (setupOptions.length) {
        controls.append(node("p", "hint", setupLabel(setupOptions[0])));
      }
      if (observedMetrics.length > 1) {
        const measurements = node("select");
        measurements.id = "progress-workout-measurement";
        for (const [key, item] of observedMetrics) measurements.append(new Option(item.label, key));
        measurements.value = selectedExerciseMetric;
        measurements.addEventListener("change", () => {
          selectedExerciseMetric = measurements.value;
          draw();
          document.getElementById(measurements.id)?.focus({ preventScroll: true });
        });
        controls.append(label("Measurement", measurements));
      }
      const sourceContext = JSON.stringify([selectedWeek.weekStart, selectedExercise, sideFilter, selectedExerciseMetric,
        setupChoices ? active?.setup : active?.key]);
      const exerciseId = selectedExercise;
      const openSource = openSet && (({ date, slot, setNumber }, context) => {
        const set = records[date]?.workouts?.[slot]?.[exerciseId]?.[setNumber - 1];
        if (set) openSet({ date, slot, exerciseId, setNumber, set, context });
      });
      const setsForWeek = () => [...log.exerciseWeekSets(records, selectedWeek.weekStart, selectedExercise, sideFilter)]
        .sort((left, right) => right.source.date.localeCompare(left.source.date));
      if (selectedExerciseMetric === "estimatedOneRepMax") {
        const estimates = strengthSetups.get(active.setup);
        renderStrengthEstimate(graphic, caption, recordsPanel, weeks, estimates, exercise,
          sides.get(selectedExerciseSide));
        const estimate = estimates.weeks.get(selectedWeek.weekStart);
        const rows = estimate ? [{ source: estimate, label: `${estimate.load} ${estimate.unit} × ${metricRepLabel(estimate.reps, exercise)}`,
          value: exerciseMetrics.estimatedOneRepMax.format(log.displayMeasurement("weight", estimate.value)) }] : [];
        renderExerciseSources(sourceDetails, sourceContext, "Set behind this week’s estimate", rows, openSource);
        return;
      }
      if (selectedExerciseMetric === "weeklyLoadVolume") {
        renderLoadVolume(graphic, caption, recordsPanel, weeks, volumeSetups.get(active.setup), exercise,
          sides.get(selectedExerciseSide));
        const rows = setsForWeek().flatMap(({ set, source }) => {
          if (source.date > volumeThrough || (set.setup ?? "") !== active.setup) return [];
          const value = log.setLoadVolume(set);
          if (value == null) return [];
          return [{ source, label: `${set.load} ${set.unit} × ${metricRepLabel(set.reps, exercise)}`,
            value: exerciseMetrics.weeklyLoadVolume.format(log.displayMeasurement("weight", value)) }];
        });
        renderExerciseSources(sourceDetails, sourceContext, "Sets behind this week’s load volume", rows, openSource);
        return;
      }
      const metric = exerciseMetrics[selectedExerciseMetric];
      const valueFor = (group) => metric.measurement && !group?.measurementCounts[metric.measurement]
        ? null : group?.[metric.field];
      const latest = selectedWeeks.at(-1).group;
      const value = valueFor(latest);
      const previousChair = selectedExercise === "chair-sit-to-stand" && !sideFilter
        ? weeks.at(-1).chairRepsMax : null;
      if (selectedExerciseMetric === "rir") {
        const count = latest?.rirCount ?? 0;
        caption.textContent = count ? `${metric.format(value)} across ${count} recorded ${count === 1 ? "set" : "sets"} this week` :
          "No reps in reserve recorded this week.";
      } else if (metric.measurement) {
        const count = latest?.measurementCounts[metric.measurement] ?? 0;
        caption.textContent = count ? `${metric.format(value, exercise)} across ${count} recorded ${count === 1 ? "set" : "sets"} this week` :
          metric.missingWeek;
      } else {
        caption.textContent = latest
          ? `${latest.sets} work ${latest.sets === 1 ? "set" : "sets"} this week${value == null ? "" : ` · ${metric.format(value, exercise)}`}`
          : previousChair == null ? "" : `Earlier quick log · ${previousChair} reps this week`;
      }
      caption.hidden = !caption.textContent;
      plotChart(graphic, selectedWeeks.map(({ date, group }) => ({
        date, value: valueFor(group)
      })), {
        ...metric, title: [exercise.name, sides.get(selectedExerciseSide), metric.title].filter(Boolean).join(" · "), color: "#396c53",
        format: (value) => metric.format(value, exercise),
        missing: active ? "No work sets for this setup and measurement in these weeks."
          : "Log a work set with this measurement to see the chart."
      });
      renderPersonalBests(recordsPanel, active, exercise, selectedExerciseMetric);
      const measuredField = metric.measurement ?? selectedExerciseMetric;
      const bestSet = Object.hasOwn(bestSetMetrics, selectedExerciseMetric);
      const rows = value == null ? [] : setsForWeek().flatMap(({ set, source }) => {
        if (log.exerciseSetupKey(set) !== selectedSetup || set[measuredField] == null ||
            (bestSet && set[measuredField] !== value)) return [];
        return [{ source, label: log.setTypes[set.setType ?? "work"],
          value: metric.format(set[measuredField], exercise) }];
      });
      renderExerciseSources(sourceDetails, sourceContext,
        bestSet ? `This week’s best ${rows.length === 1 ? "set" : "sets"}` : "Sets contributing this week", rows, openSource);
    };
    picker.addEventListener("change", () => {
      selectedExercise = picker.value;
      selectedExerciseSide = undefined;
      selectedSetup = "";
      selectedLoadSetups.clear();
      selectedExerciseMetric = "";
      draw();
    });
    section.append(label("Exercise", picker), controls, graphic, caption, sourceDetails, recordsPanel);
    draw();
    return section;
  }

  function render(root, records, activeWeek, tracking, sleepStages, weekCount = defaultTrendWeeks, durationState, openSet, dayNavigation) {
    const trackingEnabled = (key) => tracking?.[key] !== false;
    const focused = root.contains(document.activeElement) ? document.activeElement.id : "";
    const today = log.today();
    root.querySelectorAll(".progress-plot").forEach(clearPlot);
    let weeks = log.recentWeeks(records, activeWeek, weekCount);
    let weightComparison;
    if (trackingEnabled("measurements")) {
      weeks = weeks.map((week) => ({
        ...week,
        weight: weeklyWeight(records, week.weekStart, today),
        waist: weeklyWaist(records, week.weekStart)
      }));
      const { weekStart, weekEnd } = weeks.at(-1);
      const partial = today < weekEnd;
      const through = partial ? today : weekEnd;
      const previous = weeklyWeight(records, log.shift(weekStart, -7), log.shift(through, -7));
      const details = document.getElementById("progress-weight-days");
      weightComparison = { previous, through, partial, open: Boolean(details?.open && details.dataset.week === weekStart) };
    }
    const report = weeks.at(-1);
    const habits = [
      ["Rehab or check-ins", trackingEnabled("recovery") ? report.rehabDays : null, " days"],
      ["Cycling", report.rideMinutes, " min"]
    ].filter(([, value]) => value != null);
    const workoutComparison = log.compareWorkoutDays(records, activeWeek, today);
    const durations = durationState?.report?.weeks;
    if (durations) weeks = weeks.map((week, index) => ({ ...week, workoutTime: durations[index] }));
    const durationOpen = Boolean(document.getElementById("progress-workout-time-days")?.open);
    const previousSources = document.getElementById("progress-exercise-sources");
    const openSources = previousSources?.open ? previousSources.dataset.context : undefined;
    const workoutWeek = dayNavigation && window.FitnessTrainingProgress.renderWorkoutWeek(records, activeWeek, dayNavigation);
    root.replaceChildren(overview(weeks, trackingEnabled, sleepStages, workoutComparison, durationState, durationOpen, workoutWeek, weightComparison),
      window.FitnessTrainingProgress.renderMuscles(records, activeWeek), liftCard(records, weeks, openSources, openSet));
    if (habits.length) {
      const summary = node("section", "card content-card");
      const list = node("ul", "row-list");
      for (const [name, value, unit] of habits) {
        const row = node("li");
        row.append(node("span", "", name), node("strong", "", `${value}${unit}`));
        list.append(row);
      }
      summary.append(node("h2", "", "Habits this week"), list);
      root.append(summary);
    }
    if (trackingEnabled("health")) {
      const deeper = node("button", "button quiet progress-deeper", "All health metrics");
      deeper.type = "button";
      deeper.dataset.action = "health-metrics";
      deeper.setAttribute("aria-haspopup", "dialog");
      root.append(deeper);
    }
    if (focused) document.getElementById(focused)?.focus({ preventScroll: true });
  }

  function weeklyTotalEnergy(weeks, totalEnergyDays) {
    const { min, max } = log.healthObservationMetrics.totalEnergyKcal;
    const byWeek = new Map();
    let hasPartial = false;
    let usedFallback = false;
    for (const { weekStart } of weeks) {
      let sum = 0;
      let days = 0;
      for (let offset = 0; offset < 7; offset += 1) {
        const reading = totalEnergyDays[log.shift(weekStart, offset)];
        if (reading?.source !== "Health Connect" || !log.isTotalEnergyCoverage(reading) ||
            !Number.isFinite(reading.value) || reading.value < min || reading.value > max) continue;
        const fullyCovered = reading.coverageSeconds === reading.reportingDaySeconds;
        if (!fullyCovered) hasPartial = true;
        const fullDay = fullyCovered ? reading : reading.fullDayFallback;
        if (fullDay?.source !== "Health Connect" || fullDay.coverageSeconds !== reading.reportingDaySeconds ||
            fullDay.reportingDaySeconds !== reading.reportingDaySeconds ||
            !Number.isFinite(fullDay.value) || fullDay.value < min || fullDay.value > max) continue;
        sum += fullDay.value;
        days += 1;
        if (!fullyCovered) usedFallback = true;
      }
      if (days) byWeek.set(weekStart, { average: sum / days, days });
    }
    return { byWeek, hasPartial, usedFallback };
  }

  function renderHealthDetails(root, records, activeWeek, {
    pickerId = "health-metric", includeMeasurements = true, weekCount = defaultTrendWeeks,
    totalEnergyDays = {}
  } = {}) {
    root.querySelectorAll(".progress-plot").forEach(clearPlot);
    const weeks = log.recentWeeks(records, activeWeek, weekCount);
    const { byWeek: totalEnergyWeeks, hasPartial: hasPartialTotalEnergy, usedFallback } = weeklyTotalEnergy(weeks, totalEnergyDays);
    const readingFor = (week, key) => key === "totalEnergyKcal" ? totalEnergyWeeks.get(week.weekStart) : week.health?.[key];
    const metrics = Object.entries(log.healthObservationMetrics).filter(([key]) =>
      (includeMeasurements || (key !== "weightKg" && key !== "waistCm")) &&
      (key !== "totalEnergyKcal" || hasPartialTotalEnergy || totalEnergyWeeks.size > 0));
    const groups = new Map();
    const picker = node("select");
    picker.id = pickerId;
    for (const [key, metric] of metrics) {
      if (!groups.has(metric.group)) {
        const group = node("optgroup");
        group.label = metric.group;
        groups.set(metric.group, group);
        picker.append(group);
      }
      groups.get(metric.group).append(new Option(metric.label, key));
    }
    picker.value = metrics.some(([key]) => key === selectedHealth) ? selectedHealth :
      metrics.find(([key]) => weeks.some((week) => readingFor(week, key)))?.[0] ??
        (hasPartialTotalEnergy ? "totalEnergyKcal" : metrics[0][0]);
    const results = node("div", "progress-health-results");
    const graphic = node("div", "progress-plot progress-health-plot");
    const draw = () => {
      const key = picker.value;
      const metric = log.healthObservationMetrics[key];
      const totalEnergy = key === "totalEnergyKcal";
      const notes = totalEnergy ? [node("p", "hint", "Weekly averages use full-day Health Connect readings.")] : [];
      const observed = weeks.filter((week) => readingFor(week, key));
      if (totalEnergy && usedFallback) {
        notes.push(node("p", "hint", "Some full-day readings come from another paired device."));
      }
      if (totalEnergy && hasPartialTotalEnergy && observed.length) {
        notes.push(node("p", "hint", "Partial days are available in Health history."));
      }
      if (!metric || !observed.length) {
        clearPlot(graphic);
        const empty = totalEnergy && hasPartialTotalEnergy ? "Only partial-day readings are available in these weeks."
          : "No recordings for this metric in these weeks.";
        results.replaceChildren(...notes, node("p", "hint", empty));
        return;
      }
      const healthNumber = new Intl.NumberFormat("en-GB", { maximumFractionDigits: metric.displayDigits ?? 3 });
      const format = totalEnergy ? log.formatRecordedTotalEnergy
        : (value) => `${healthNumber.format(value)}${metric.unit ? ` ${metric.unit}` : ""}`;
      const table = node("table", "history health-table");
      table.setAttribute("aria-label", `Weekly averages for ${metric.label}`);
      const heading = node("tr");
      for (const text of ["Week of", "Average", totalEnergy ? "Full days" : "Days"]) {
        const cell = node("th", "", text);
        cell.scope = "col";
        heading.append(cell);
      }
      const head = node("thead");
      const body = node("tbody");
      head.append(heading);
      for (const week of observed) {
        const row = node("tr");
        const { average, days } = readingFor(week, key);
        row.append(node("td", "", weekLabel(week.weekStart)), node("td", "", format(average)), node("td", "", String(days)));
        body.append(row);
      }
      table.append(head, body);
      results.replaceChildren(...notes, graphic, table);
      plotChart(graphic, weeks.map((week) => ({ date: week.weekStart, value: readingFor(week, key)?.average })), {
        title: metric.label, color: "#22687b", format, axis: (values) => healthTicks(values, metric.min),
        axisLabel: healthNumber.format, fitAxisLabels: true
      });
    };
    picker.addEventListener("change", () => {
      selectedHealth = picker.value;
      draw();
    });
    const focused = root.contains(document.activeElement) && document.activeElement.id === picker.id;
    root.replaceChildren(node("p", "hint", `Weekly averages through the week of ${weekLabel(activeWeek)}.`), label("Metric", picker), results);
    draw();
    if (focused) picker.focus({ preventScroll: true });
  }

  window.FitnessProgress = { render, renderHealthDetails, defaultTrendWeeks, createWorkoutTimeReader };
})(window);
