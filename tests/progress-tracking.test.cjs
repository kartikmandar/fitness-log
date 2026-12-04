"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { setImmediate: nextTurn } = require("node:timers/promises");
const test = require("node:test");
const vm = require("node:vm");

class Element {
  constructor(tagName) {
    this.tagName = tagName;
    this.children = [];
    this.dataset = {};
    this.events = {};
    this.attributes = {};
  }

  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(name, callback) { this.events[name] = callback; }
  focus() { this.focused = true; }
  contains(element) { return this === element || this.children.some((child) => child.contains(element)); }
  getBoundingClientRect() { return { width: this.plotWidth ?? 0 }; }
  querySelectorAll(selector) { return this.findAll((element) => element.className?.split(" ").includes(selector.slice(1))); }
  findAll(matches) { return [...(matches(this) ? [this] : []), ...this.children.flatMap((child) => child.findAll(matches))]; }
  set textContent(value) { this.text = value; this.children = []; }
  get textContent() { return [this.text, ...this.children.map((child) => child.textContent)].filter(Boolean).join(" "); }
}

const week = "2026-11-30";

function fixture(selectedWeek = week, targets = {}, {
  plotWidth = 0,
  exercises = [["row", { id: "row", name: "Row", trackingType: "weight_reps" }]],
  now
} = {}) {
  const records = {
    [selectedWeek]: {
      proteinMeals: 2, produceMeals: 3, rehab: "both", kneeNext: 2, shoulderNext: 1,
      rideMinutes: 25, steps: 9200, sleepMinutes: 450, health: { weightKg: 72, waistCm: 86.5, cyclingKm: 8.5 },
      workouts: { monday: { row: [{ reps: 8, resistance: "external-load", load: 30, unit: "kg" }] } }
    }
  };
  const root = new Element("main");
  const window = {
    FitnessPreferences: { targets: () => targets },
    FitnessTrainingProgress: {
      renderMuscles(input, date) {
        assert.equal(input, records);
        assert.equal(date, selectedWeek);
        const card = new Element("section");
        card.textContent = "Sets by primary muscle";
        return card;
      }
    },
    WorkoutPlan: { knownExercises: () => new Map(exercises) }
  };
  const observers = [];
  class Clock extends Date {
    constructor(...args) { super(...(args.length || !now ? args : [now])); }
  }
  const context = vm.createContext({
    window, URLSearchParams, Date: Clock, document: {
      activeElement: null,
      getElementById(id) { return root.findAll((element) => element.id === id)[0]; },
      createElement(tag) {
        const element = new Element(tag);
        element.plotWidth = plotWidth;
        if (tag === "canvas") {
          const marks = [];
          let from;
          let to;
          const drawing = {
            scale() {},
            measureText(text) { return { width: text.length * 7 }; },
            fillText(text, x, y) { marks.push({ type: "text", alignment: this.textAlign, text, x, y }); },
            beginPath() {},
            fillRect() {},
            moveTo(x, y) { from = [x, y]; },
            lineTo(x, y) { to = [x, y]; },
            stroke() { marks.push({ type: "line", color: this.strokeStyle, from, to }); },
            arc(x, y) { marks.push({ type: "point", x, y }); },
            fill() {}
          };
          element.marks = marks;
          element.getContext = () => drawing;
        }
        return element;
      }
    },
    Option: class extends Element {
      constructor(text, value) { super("option"); this.textContent = text; this.value = value; }
    },
    ResizeObserver: class {
      observe() { observers.push(this); }
      disconnect() { this.disconnected = true; }
    }
  });
  const { renderMuscles } = window.FitnessTrainingProgress;
  for (const script of ["core.js", "health-view.js", "progress-training.js", "progress.js"]) {
    vm.runInContext(readFileSync(path.join(__dirname, "..", "app", script), "utf8"), context, { filename: script });
  }
  window.FitnessTrainingProgress.renderMuscles = renderMuscles;
  return { root, records, progress: window.FitnessProgress, log: window.FitnessLog, healthView: window.FitnessHealthView,
    training: window.FitnessTrainingProgress, observers };
}

function tileIds(root) {
  return root.findAll(({ id }) => id?.startsWith("progress-metric-")).map(({ id }) => id.slice("progress-metric-".length));
}

function workoutTimeReport(log, selectedWeek, count = 4) {
  return {
    week: selectedWeek, today: log.shift(selectedWeek, 2),
    weeks: Array.from({ length: count }, (_, index) => {
      const gap = count - 1 - index;
      return { week: log.shift(selectedWeek, -7 * gap), seconds: gap === 0 ? 3725 : gap === 1 ? 0 : null,
        sessions: gap < 2 ? 2 - gap : 0, days: gap < 2 ? 1 : 0 };
    }),
    comparison: { week: log.shift(selectedWeek, -7), through: log.shift(selectedWeek, -5), seconds: 0, sessions: 1, days: 1 },
    daily: [{ date: log.shift(selectedWeek, 1), seconds: 3725, sessions: 2 }]
  };
}

test("workout time keeps missing weeks blank and shows recorded zero, partial comparison, and daily totals", () => {
  const { root, records, progress, log } = fixture(week, {}, { plotWidth: 276 });
  const coverage = log.summarize(records, week, { workoutTimeDays: [week, "2026-12-01", "2026-12-07"] });
  assert.equal(coverage.loggedDays, 2);
  assert.equal(coverage.trainingDays, 1);
  progress.render(root, records, week, {}, null, 4, { report: workoutTimeReport(log, week) });
  const timer = root.findAll(({ id }) => id === "progress-metric-workoutTime")[0];
  assert.match(timer.textContent, /Workout time 1h 2m/);
  timer.events.click();
  const chart = root.findAll(({ tagName, attributes }) => tagName === "canvas" &&
    attributes["aria-label"].startsWith("Time in completed workouts"))[0];
  assert.match(chart.attributes["aria-label"], /16 Nov: no recording.*23 Nov: 0s.*30 Nov: 1h 2m 5s/);
  assert.match(root.textContent, /Through Wednesday\. 2 timed workouts on 1 day\. Previous week, same weekdays · 0s\./);
  const days = root.findAll(({ id }) => id === "progress-workout-time-days")[0];
  assert.equal(days.hidden, false);
  assert.match(days.textContent, /Tue,? 1 Dec 2 timed workouts 1h 2m 5s/);
  days.open = true;
  progress.render(root, records, week, {}, null, 4, { report: workoutTimeReport(log, week) });
  assert.equal(root.findAll(({ id }) => id === "progress-workout-time-days")[0].open, true);
});

test("workout time retries invalid reports and discards a late response from another week", async () => {
  const { progress, log } = fixture();
  const first = week;
  const other = log.shift(first, -7);
  const requests = [];
  const reader = progress.createWorkoutTimeReader((url) => new Promise((resolve) => requests.push({ url, resolve })), () => {});
  const response = (report) => ({ ok: true, json: async () => report });
  const earlier = reader.read(first, 4);
  assert.equal(earlier.loading, true);
  assert.equal(reader.read(other, 4).loading, true);
  assert.match(requests[1].url, /week=2026-11-23&weeks=4$/);
  requests[1].resolve(response(workoutTimeReport(log, first)));
  await nextTurn();
  assert.equal(reader.read(other, 4).error, true);
  reader.read(other, 4).retry();
  requests[2].resolve(response(workoutTimeReport(log, other)));
  await nextTurn();
  requests[0].resolve(response(workoutTimeReport(log, first)));
  await nextTurn();
  assert.equal(reader.read(other, 4).report.week, other);
});

test("the Workouts chart links its selected week and keeps past activity separate from the current plan", () => {
  const today = "2026-12-02";
  const { root, records, progress, log } = fixture(week, {}, { now: `${today}T16:00:00Z` });
  records["2026-12-01"] = { notes: "Busy", rideMinutes: 45, steps: 4000 };
  records[today] = { strength: true };
  records["2026-12-04"] = { strength: true };
  const planReads = [];
  const choices = [];
  const plans = {
    [today]: { routine: { name: "Today's strength plan" } },
    "2026-12-03": { routine: { name: "Uncertain next routine" }, rotation: { completed: false } },
    "2026-12-04": { routine: null, hasOverride: true },
    "2026-12-05": { routine: { name: "Saturday strength" }, hasOverride: true },
  };
  progress.render(root, records, week, {}, null, 4, undefined, undefined, {
    today, min: "1901-01-01", max: "9999-12-31",
    planned(date) { planReads.push(date); return plans[date] ?? {}; },
    choose(date) { choices.push(date); }
  });
  const strip = root.findAll(({ className }) => className === "progress-workout-week")[0];
  const days = strip.findAll(({ className }) => className === "button progress-workout-day");
  assert.equal(strip.hidden, false);
  assert.deepEqual(days.map(({ dataset }) => dataset.status), ["logged", "unlogged", "logged", "conditional", "skipped", "scheduled", "rest"]);
  assert.deepEqual(planReads, days.slice(2).map(({ id }) => id.slice(-10)));
  assert.match(days[2].attributes["aria-label"], /today.*Workout logged, Planned workout: Today's strength plan/);
  assert.equal(days[2].attributes["aria-current"], "date");
  assert.match(days[3].attributes["aria-label"], /Workout depends on rotation progress/);
  assert.doesNotMatch(days[3].attributes["aria-label"], /Uncertain next routine/);
  assert.match(days[4].attributes["aria-label"], /Workout skipped/);
  assert.match(days[5].attributes["aria-label"], /Saturday strength/);
  assert.equal(log.compareWorkoutDays(records, week, today).current, 2);
  days[5].events.click();
  assert.deepEqual(choices, ["2026-12-05"]);

  root.findAll(({ id }) => id === "progress-metric-workSets")[0].events.click();
  assert.equal(strip.hidden, true);
  root.findAll(({ id }) => id === "progress-metric-strength")[0].events.click();
  assert.equal(strip.hidden, false);
});

test("the weekly workout strip accepts the first and last supported dates", () => {
  const { training } = fixture();
  const options = { min: "1901-01-01", max: "9999-12-31", choose() {} };
  const days = (weekStart, today) => training.renderWorkoutWeek({}, weekStart, { ...options, today })
    .findAll(({ tagName }) => tagName === "button").map(({ id }) => id.slice(-10));
  assert.deepEqual(days("1900-12-31", "2026-12-02"),
    ["1901-01-01", "1901-01-02", "1901-01-03", "1901-01-04", "1901-01-05", "1901-01-06"]);
  assert.deepEqual(days("9999-12-27", "9999-12-31"),
    ["9999-12-27", "9999-12-28", "9999-12-29", "9999-12-30", "9999-12-31"]);
});

test("the selected trend range expands exercise, measurement and health charts with aligned weeks", () => {
  const { root, records, progress } = fixture(week, {}, { plotWidth: 276 });
  records["2026-09-07"] = {
    health: { weightKg: 76, cyclingKm: 16 },
    workouts: { monday: { row: [{ reps: 6, resistance: "external-load", load: 30, unit: "kg" }] } }
  };
  const charts = () => root.findAll(({ tagName }) => tagName === "canvas");
  const chartFor = (pattern) => charts().find(({ attributes }) => pattern.test(attributes["aria-label"]));
  const selectWeight = () => root.findAll(({ id }) => id === "progress-metric-weight")[0].events.click();

  progress.render(root, records, week);
  selectWeight();
  assert.equal(charts().length, 2);
  assert.doesNotMatch(charts().map(({ attributes }) => attributes["aria-label"]).join(" "), /7 Sept/);

  progress.render(root, records, week, {}, null, 26);
  const weight = chartFor(/^Average weight/);
  assert.match(weight.attributes["aria-label"], /7 Sept: 76\.0 kg\..*14 Sept: no recording\..*30 Nov: 72\.0 kg/);
  assert.match(chartFor(/^Row/).attributes["aria-label"], /7 Sept: 6 reps\..*30 Nov: 8 reps/);
  const ticks = weight.marks.filter(({ alignment }) => alignment === "center");
  assert.equal(ticks.at(-1).text, "30 Nov");
  for (const [index, tick] of ticks.entries()) {
    assert.ok(tick.x + tick.text.length * 3.5 <= 276);
    if (index) {
      const previous = ticks[index - 1];
      assert.ok(tick.x - previous.x > (tick.text.length + previous.text.length) * 3.5);
    }
  }

  progress.renderHealthDetails(root, records, week, { weekCount: 26 });
  const picker = root.findAll(({ id }) => id === "health-metric")[0];
  picker.value = "cyclingKm";
  picker.events.change();
  assert.match(charts()[0].attributes["aria-label"], /7 Sept: 16 km\..*30 Nov: 8\.5 km/);
});

test("weight compares elapsed weekdays and shows the readings selected for the weekly average", () => {
  const { root, records, progress, log } = fixture(week, { weightGrams: 73500 }, {
    now: "2026-12-01T23:15:00Z"
  });
  log.configure({ timezone: "Europe/Rome", units: "metric" });
  Object.assign(records, {
    [week]: { weight: 75, health: { weightKg: 99 } },
    "2026-12-02": { health: { weightKg: 74 } },
    "2026-12-03": { weight: 123 },
    "2026-11-23": { health: { weightKg: 77 } },
    "2026-11-25": { weight: 76 },
    "2026-11-26": { weight: 90 }
  });
  const find = (name) => root.findAll(({ id }) => id === name)[0];
  progress.render(root, records, week);
  const weight = find("progress-metric-weight");
  assert.match(weight.textContent, /Weight 74\.5 kg/);
  weight.events.click();
  assert.match(find("progress-weight-comparison").textContent, /Previous week through Wednesday · 76\.5 kg from 2 days\. Change -2\.0 kg\./);
  const breakdown = find("progress-weight-days");
  assert.equal(breakdown.hidden, false);
  assert.match(breakdown.textContent, /Wed,? 2 Dec Synced health 74\.0 kg.*Mon,? 30 Nov Journal 75\.0 kg/);
  assert.doesNotMatch(breakdown.textContent, /99\.0|123\.0/);
  breakdown.open = true;
  log.configure({ timezone: "Europe/Rome", units: "imperial" });
  progress.render(root, records, week, {}, null, 4);
  assert.equal(find("progress-weight-days").open, true);
  assert.match(find("progress-weight-comparison").textContent, /168\.7 lb from 2 days\. Change -4\.4 lb\./);
  assert.match(find("progress-weight-days").textContent, /Synced health 163\.1 lb.*Journal 165\.3 lb/);
  progress.render(root, records, week, { measurements: false });
  assert.equal(find("progress-metric-weight"), undefined);
  assert.equal(find("progress-weight-days"), undefined);
  assert.equal(find("progress-weight-comparison"), undefined);
});

test("completed weight weeks use the whole week and gaps never become zero changes", () => {
  const { root, records, progress, log } = fixture(week, {}, { now: "2026-12-08T12:00:00Z" });
  log.configure({ timezone: "UTC", units: "metric" });
  const find = (name) => root.findAll(({ id }) => id === name)[0];
  const comparison = () => find("progress-weight-comparison").textContent;
  records["2026-12-06"] = { weight: 76 };
  records["2026-11-29"] = { weight: 72 };
  progress.render(root, records, week);
  find("progress-metric-weight").events.click();
  assert.equal(comparison(), "Previous week · 72.0 kg from 1 day. Change +2.0 kg.");
  delete records["2026-11-29"];
  progress.render(root, records, week);
  assert.equal(comparison(), "Previous week · No weigh-ins.");
  records["2026-11-29"] = { weight: 72 };
  delete records[week];
  delete records["2026-12-06"];
  progress.render(root, records, week);
  assert.equal(comparison(), "Previous week · 72.0 kg from 1 day.");
  assert.equal(find("progress-weight-days"), undefined);
  assert.match(find("progress-metric-weight").textContent, /Weight —/);
});

test("omitted tracking preferences keep the existing metrics and historical recovery summary", () => {
  const { root, records, progress } = fixture();
  progress.render(root, records, week);
  assert.deepEqual(tileIds(root), ["strength", "workSets", "weight", "waist", "steps", "sleep", "proteinMeals", "produceMeals"]);
  assert.match(root.textContent, /72\.0 kg/);
  assert.match(root.textContent, /86\.5 cm/);
  assert.match(root.textContent, /Rehab or check-ins/);
  assert.match(root.textContent, /Protein meals/);
  assert.match(root.textContent, /All health metrics/);
  assert.equal(root.findAll(({ dataset }) => dataset.action === "health-metrics")[0].attributes["aria-haspopup"], "dialog");

  progress.render(root, records, week, { nutrition: false });
  assert.equal(tileIds(root).length, 6);
  assert.doesNotMatch(root.textContent, /Protein meals|Fruit & veg/);
  assert.match(root.textContent, /Rehab or check-ins/);
});

test("food habit trends distinguish measured zeroes, missing weeks and independent coverage", () => {
  const { root, records, progress } = fixture(week, { proteinMealsPerDay: 2, produceMealsPerDay: 3 });
  records["2026-12-01"] = { proteinMeals: 0 };
  records["2026-11-23"] = { proteinMeals: 0, produceMeals: 2 };
  records["2026-11-09"] = { produceMeals: 0 };
  progress.render(root, records, week);
  const findTile = (name) => root.findAll(({ id }) => id === `progress-metric-${name}`)[0];
  const chart = () => root.findAll(({ tagName }) => tagName === "canvas")[0].attributes["aria-label"];
  assert.match(findTile("proteinMeals").textContent, /Protein meals 1$/);
  assert.match(findTile("produceMeals").textContent, /Fruit & veg 3$/);
  findTile("proteinMeals").events.click();
  assert.match(root.textContent, /Average from 2 of 7 days recorded/);
  assert.match(chart(), /16 Nov: no recording.*23 Nov: 0 meals per day.*30 Nov: 1 meal per day.*Current target 2 meals per day/);
  findTile("produceMeals").events.click();
  assert.match(root.textContent, /Average from 1 of 7 days recorded/);
  assert.match(chart(), /9 Nov: 0 meals per day.*23 Nov: 2 meals per day.*30 Nov: 3 meals per day.*Current target 3 meals per day/);
  progress.render(root, records, week, { nutrition: false });
  assert.equal(findTile("produceMeals"), undefined);
  assert.match(root.textContent, /Days with logged workouts/);
  progress.render(root, records, week, { nutrition: true });
  findTile("produceMeals").events.click();
  assert.match(chart(), /9 Nov: 0 meals per day/);
});

test("workout days use the current target and compare the same weekdays without counting future entries", () => {
  const targets = { trainingDaysPerWeek: 3 };
  const { root, records, progress, log } = fixture(week, targets, { now: "2026-12-02T12:00:00Z" });
  log.configure({ timezone: "UTC" });
  records["2026-12-01"] = { strength: true };
  records["2026-12-04"] = { strength: true };
  records["2026-11-23"] = { strength: true };
  records["2026-11-29"] = { strength: true };
  const latestChart = () => root.findAll(({ tagName }) => tagName === "canvas")[0].attributes["aria-label"];
  const show = () => progress.render(root, records, week);
  show();
  assert.match(root.textContent, /Through Wednesday\. Previous week, same weekdays · 1 workout day/);
  assert.match(root.textContent, /2 of 3 workout days logged · Current weekly target/);
  assert.match(latestChart(), /23 Nov: 2 days.*30 Nov: 2 days.*Current target 3 workout days per week/);

  targets.trainingDaysPerWeek = 4;
  records[week] = { strength: false };
  records["2026-12-01"] = { rideMinutes: 20 };
  show();
  assert.match(root.textContent, /0 of 4 workout days logged · Current weekly target/);
  assert.match(latestChart(), /30 Nov: 0 days/);

  records[week] = { steps: 500 };
  show();
  assert.match(root.textContent, /No workout days logged.*Current target 4 workout days per week/);
  assert.match(latestChart(), /30 Nov: no recording/);

  delete targets.trainingDaysPerWeek;
  show();
  assert.doesNotMatch(root.textContent, /Current target|Current weekly target/);
  assert.match(root.textContent, /Previous week, same weekdays · 1 workout day/);
});

test("the weight reference uses display units and leaves missing weeks blank", () => {
  const { root, records, progress, log } = fixture(week, { weightGrams: 70000 });
  records["2026-12-01"] = { weight: 74, health: { weightKg: 80 } };
  progress.render(root, records, week);
  const showWeight = () => root.findAll(({ id }) => id === "progress-metric-weight")[0].events.click();
  const chart = () => root.findAll(({ tagName }) => tagName === "canvas")[0].attributes["aria-label"];
  showWeight();
  assert.match(chart(), /23 Nov: no recording.*30 Nov: 73\.0 kg.*Current target 70\.0 kg/);
  log.configure({ timezone: "UTC", units: "imperial" });
  progress.render(root, records, week);
  assert.match(chart(), /23 Nov: no recording.*30 Nov: 160\.9 lb.*Current target 154\.3 lb/);
  progress.render(root, records, week, { measurements: false });
  assert.doesNotMatch(root.textContent, /Current target|Weight/);
});

test("Sleep shows stages for the selected week with their source, measured zero, and holes", () => {
  const selectedWeek = "2024-03-04";
  const { root, records, progress } = fixture(selectedWeek);
  progress.render(root, records, selectedWeek, {}, {
    [selectedWeek]: {
      source: "Apple Health",
      minutes: { sleepLightMinutes: 180, sleepDeepMinutes: 80, sleepRemMinutes: 40, sleepAwakeMinutes: 0 }
    },
    "2024-03-06": {
      source: "Health Connect",
      minutes: { sleepLightMinutes: 155, sleepDeepMinutes: 0, sleepRemMinutes: 79, sleepAwakeMinutes: 10 }
    },
    "2024-03-03": {
      source: "Outside week",
      minutes: { sleepLightMinutes: 150, sleepDeepMinutes: 60, sleepRemMinutes: 90, sleepAwakeMinutes: 8 }
    }
  });
  assert.doesNotMatch(root.textContent, /Sleep stages/);
  const [sleep] = root.findAll(({ id }) => id === "progress-metric-sleep");
  sleep.events.click();
  const [detail] = root.querySelectorAll(".progress-sleep-stages");
  assert.equal(detail.hidden, false);
  assert.match(detail.textContent, /Stages recorded on 2 of 7 nights/);
  assert.match(detail.textContent, /,? 4 Mar Apple Health 3h 00m 1h 20m 40 min 0 min/);
  assert.match(detail.textContent, /Health Connect|No stages recorded/);
  assert.doesNotMatch(detail.textContent, /Outside week/);
  const [table] = detail.findAll(({ tagName }) => tagName === "table");
  assert.equal(table.attributes["aria-labelledby"], "progress-sleep-stages-title");
  const meters = table.findAll(({ tagName }) => tagName === "meter");
  assert.deepEqual(meters.map(({ value, max, attributes }) => [value, max, attributes["aria-hidden"]]),
    [180, 80, 40, 0, 155, 0, 79, 10].map((value) => [value, 180, "true"]));

  const [steps] = root.findAll(({ id }) => id === "progress-metric-steps");
  steps.events.click();
  assert.equal(detail.hidden, true);
  progress.render(root, records, selectedWeek, { health: false }, {});
  assert.doesNotMatch(root.textContent, /Sleep stages/);
});

test("body measurements and health activity can be switched independently", () => {
  const { root, records, progress } = fixture();
  progress.render(root, records, week, { measurements: false });
  assert.deepEqual(tileIds(root), ["strength", "workSets", "steps", "sleep", "proteinMeals", "produceMeals"]);
  assert.match(root.textContent, /All health metrics/);
  assert.doesNotMatch(root.textContent, /72\.0 kg|86\.5 cm/);

  progress.render(root, records, week, { health: false, recovery: false });
  assert.deepEqual(tileIds(root), ["strength", "workSets", "weight", "waist", "proteinMeals", "produceMeals"]);
  assert.match(root.textContent, /72\.0 kg/);
  assert.match(root.textContent, /Protein meals/);
  assert.doesNotMatch(root.textContent, /All health metrics|Rehab or check-ins/);
});

test("disabled categories hide their tiles, chart and rows without suppressing training or cycling", () => {
  const { root, records, progress } = fixture();
  const saved = JSON.stringify(records);
  progress.render(root, records, week);
  const [waist] = root.findAll(({ id }) => id === "progress-metric-waist");
  waist.events.click();
  assert.match(root.textContent, /Weekly waist measurement/);

  progress.render(root, records, week, { nutrition: false, measurements: false, health: false, recovery: false });
  assert.deepEqual(tileIds(root), ["strength", "workSets"]);
  assert.equal(root.findAll(({ dataset }) => dataset.metricCount)[0].dataset.metricCount, "2");
  assert.doesNotMatch(root.textContent, /Weight|Waist|Steps|Sleep|All health metrics|Rehab or check-ins|Protein meals|Fruit & veg/);
  for (const text of [/Days with logged workouts/, /Exercise progress/, /Personal bests/, /Sets by primary muscle/, /Cycling 25 min/]) {
    assert.match(root.textContent, text);
  }
  assert.equal(JSON.stringify(records), saved);
});

test("manually opening Settings still provides the full recorded health metric list", () => {
  const { root, records, progress } = fixture();
  progress.render(root, records, week, { measurements: false, health: false });
  const settings = new Element("section");
  progress.renderHealthDetails(settings, records, week);
  const options = settings.findAll(({ tagName }) => tagName === "option").map(({ value }) => value);
  assert(options.includes("weightKg"));
  assert(options.includes("waistCm"));
  assert(options.includes("dietaryEnergyKcal"));
  assert(options.includes("cyclingKm"));
});

function chooseHealthMetric(root, value) {
  const [picker] = root.findAll(({ tagName }) => tagName === "select");
  picker.value = value;
  picker.events.change();
}

test("health trends label and summarize SDNN and RMSSD separately", () => {
  const { root, records, progress } = fixture(week, {}, { plotWidth: 276 });
  records[week].health = { heartRateVariabilityMs: 60, hrvRmssdMs: 40 };
  records["2026-12-01"] = { health: { hrvRmssdMs: 50 } };
  progress.renderHealthDetails(root, records, week);

  for (const [field, label, amount, days] of [
    ["heartRateVariabilityMs", "Heart rate variability (SDNN)", "60 ms", "1"],
    ["hrvRmssdMs", "Heart rate variability (RMSSD)", "45 ms", "2"]
  ]) {
    chooseHealthMetric(root, field);
    const [table] = root.querySelectorAll(".health-table");
    assert.equal(table.attributes["aria-label"], `Weekly averages for ${label}`);
    const [body] = table.findAll(({ tagName }) => tagName === "tbody");
    assert.deepEqual(body.children.map((row) => row.children.map((cell) => cell.textContent)), [["30 Nov", amount, days]]);
  }
});

function totalEnergy(value, coverageSeconds, reportingDaySeconds = 86400, provider = "health-connect") {
  return { value, provider, deviceId: "fixture-device", sequence: 1, revision: 1,
    updatedAt: "2026-12-05T00:00:00Z", coverageSeconds, reportingDaySeconds };
}

test("the total energy chart counts complete Health Connect days, including a recorded zero", () => {
  const { root, records, progress, healthView } = fixture(week, {}, { plotWidth: 276 });
  const { days } = healthView.dailyObservations({ revision: 1, timezone: "America/New_York", days: {
    "2026-11-01": { totalEnergyKcal: totalEnergy(0, 90000, 90000) },
    "2026-11-16": { totalEnergyKcal: totalEnergy(0.00001, 86400) },
    [week]: { totalEnergyKcal: totalEnergy(1200, 86400) },
    "2026-12-01": { totalEnergyKcal: totalEnergy(500, 3600) },
    "2026-12-02": {
      activeEnergyKcal: { value: 500, provider: "health-connect" },
      restingEnergyKcal: { value: 900, provider: "health-connect" }
    },
    "2026-12-03": { totalEnergyKcal: totalEnergy(2500, 86400, 86400, "healthkit") },
    "2026-12-04": { totalEnergyKcal: totalEnergy(1600, 86400) }
  } }, { start: "2026-10-12", end: "2026-12-06", zone: "America/New_York" });
  const projected = healthView.presentationRecords(records, days);
  assert.equal(projected["2026-12-02"].health.activeEnergyKcal, 500);
  assert.equal(projected[week].health.totalEnergyKcal, undefined);
  progress.renderHealthDetails(root, projected, week, { totalEnergyDays: healthView.recordedTotalEnergyDays(days) });
  const options = root.findAll(({ tagName }) => tagName === "option").map(({ value }) => value);
  assert(options.includes("totalEnergyKcal"));
  assert(!options.includes("coverageSeconds"));
  assert(!options.includes("reportingDaySeconds"));
  chooseHealthMetric(root, "totalEnergyKcal");

  assert.match(root.textContent, /Weekly averages use full-day Health Connect readings/);
  const [canvas] = root.findAll(({ tagName }) => tagName === "canvas");
  assert.match(canvas.attributes["aria-label"],
    /Recorded total energy by week\..*26 Oct: 0 kcal\..*16 Nov: <0\.0001 kcal\..*30 Nov: 1,400 kcal\./);
  const [table] = root.querySelectorAll(".health-table");
  assert.equal(table.attributes["aria-label"], "Weekly averages for Recorded total energy");
  assert.equal(table.findAll(({ tagName }) => tagName === "thead")[0].textContent, "Week of Average Full days");
  const [body] = table.findAll(({ tagName }) => tagName === "tbody");
  assert.deepEqual(body.children.map((row) => row.children.map((cell) => cell.textContent)),
    [["26 Oct", "0 kcal", "1"], ["16 Nov", "<0.0001 kcal", "1"], ["30 Nov", "1,400 kcal", "2"]]);
  assert.equal(records[week].health.totalEnergyKcal, undefined);
});

test("the total energy chart uses the full-day fallback without replacing a preferred partial reading", () => {
  const { root, records, progress, healthView } = fixture(week, {}, { plotWidth: 276 });
  const { days } = healthView.dailyObservations({ revision: 3, timezone: "America/New_York", days: {
    [week]: { totalEnergyKcal: {
      ...totalEnergy(500, 3600), deviceId: "preferred-device", revision: 3,
      fullDayFallback: { ...totalEnergy(0, 86400), deviceId: "full-day-device", revision: 2 }
    } }
  } }, { start: week, end: "2026-12-06", zone: "America/New_York" });
  assert.equal(days[week].totalEnergyKcal.value, 500);
  assert.equal(days[week].totalEnergyKcal.coverageSeconds, 3600);
  const projected = healthView.presentationRecords(records, days);
  assert.equal(projected, records);
  progress.renderHealthDetails(root, projected, week, { totalEnergyDays: healthView.recordedTotalEnergyDays(days) });
  chooseHealthMetric(root, "totalEnergyKcal");
  assert.match(root.textContent, /Partial days are available in Health history/);
  assert.match(root.textContent, /Some full-day readings come from another paired device/);
  assert.doesNotMatch(root.textContent, /Only partial-day readings/);
  const [table] = root.querySelectorAll(".health-table");
  const [body] = table.findAll(({ tagName }) => tagName === "tbody");
  assert.deepEqual(body.children.map((row) => row.children.map((cell) => cell.textContent)), [["30 Nov", "0 kcal", "1"]]);
});

test("total energy offers partial-day context without an average and stays out of ranges with no readings", () => {
  const { root, progress, healthView } = fixture(week, {}, { plotWidth: 276 });
  const records = {};
  const { days } = healthView.dailyObservations({ revision: 1, timezone: "America/New_York", days: {
    "2026-10-11": { totalEnergyKcal: totalEnergy(1100, 86400) },
    [week]: { totalEnergyKcal: totalEnergy(500, 3600) }
  } }, { start: "2026-10-11", end: "2026-12-06", zone: "America/New_York" });
  assert.equal(days[week].totalEnergyKcal.value, 500);
  const projected = healthView.presentationRecords(records, days);
  assert.equal(projected, records);
  const totalEnergyDays = healthView.recordedTotalEnergyDays(days);
  progress.renderHealthDetails(root, projected, week, { totalEnergyDays });
  const [picker] = root.findAll(({ tagName }) => tagName === "select");
  assert.equal(picker.value, "totalEnergyKcal");
  assert.match(root.textContent, /Only partial-day readings are available in these weeks/);
  assert.equal(root.querySelectorAll(".health-table").length, 0);
  assert.equal(root.findAll(({ tagName }) => tagName === "canvas").length, 0);

  progress.renderHealthDetails(root, records, week, { totalEnergyDays: { "2026-10-11": totalEnergyDays["2026-10-11"] } });
  const options = root.findAll(({ tagName }) => tagName === "option").map(({ value }) => value);
  assert(!options.includes("totalEnergyKcal"));
  assert.doesNotMatch(root.textContent, /partial-day|Recorded total energy/);
});

test("Progress shows micronutrient units and counts only dates with a recorded amount", () => {
  const { root, records, progress } = fixture(week, {}, { plotWidth: 276 });
  records[week].health = {
    vitaminDUg: 0, vitaminB12Ug: 2.5, ironMg: 7.5, calciumMg: 500,
    potassiumMg: 250.5, magnesiumMg: 0, zincMg: 0.0001, vitaminCMg: 30
  };
  records["2026-12-01"] = { health: { vitaminDUg: 15, calciumMg: 600, potassiumMg: 500, vitaminCMg: 75.5 } };
  records["2026-12-02"] = { health: { vitaminB12Ug: 0, magnesiumMg: 150 } };
  progress.renderHealthDetails(root, records, week);

  const [nutrition] = root.findAll(({ tagName, label }) => tagName === "optgroup" && label === "Nutrition and water");
  const options = Object.fromEntries(nutrition.children.map(({ value, textContent }) => [value, textContent]));
  for (const [field, label, amount, days] of [
    ["vitaminDUg", "Vitamin D", "7.5 µg", "2"], ["vitaminB12Ug", "Vitamin B12", "1.25 µg", "2"],
    ["ironMg", "Iron", "7.5 mg", "1"], ["calciumMg", "Calcium", "550 mg", "2"],
    ["potassiumMg", "Potassium", "375.25 mg", "2"], ["magnesiumMg", "Magnesium", "75 mg", "2"],
    ["zincMg", "Zinc", "0.0001 mg", "1"], ["vitaminCMg", "Vitamin C", "52.75 mg", "2"]
  ]) {
    assert.equal(options[field], label);
    chooseHealthMetric(root, field);
    const [table] = root.querySelectorAll(".health-table");
    assert.equal(table.attributes["aria-label"], `Weekly averages for ${label}`);
    const [body] = table.findAll(({ tagName }) => tagName === "tbody");
    assert.deepEqual(body.children.map((row) => row.children.map((cell) => cell.textContent)), [["30 Nov", amount, days]]);
  }
});

test("Progress separates a 0.0001 µg observation from a measured zero", () => {
  const { root, records, progress } = fixture(week, {}, { plotWidth: 276 });
  records["2026-11-23"] = { health: { vitaminB12Ug: 0 } };
  records[week].health.vitaminB12Ug = 0.0001;
  progress.renderHealthDetails(root, records, week);
  chooseHealthMetric(root, "vitaminB12Ug");

  const [canvas] = root.findAll(({ tagName }) => tagName === "canvas");
  assert.match(canvas.attributes["aria-label"], /23 Nov: 0 µg\. 30 Nov: 0\.0001 µg\./);
  const [table] = root.querySelectorAll(".health-table");
  const [body] = table.findAll(({ tagName }) => tagName === "tbody");
  assert.deepEqual(body.children.map((row) => row.children.map((cell) => cell.textContent)),
    [["23 Nov", "0 µg", "1"], ["30 Nov", "0.0001 µg", "1"]]);
});

test("the eight-week health chart shows a measured zero, gaps and the existing day counts", () => {
  const { root, records, progress } = fixture(week, {}, { plotWidth: 276 });
  records["2026-10-12"] = { health: { waterMl: 0 } };
  records["2026-10-26"] = { health: { waterMl: 200 } };
  records["2026-10-27"] = { health: { waterMl: 300 } };
  records["2026-11-02"] = { health: { waterMl: 900 } };
  progress.renderHealthDetails(root, records, week);
  chooseHealthMetric(root, "waterMl");

  const [plot] = root.querySelectorAll(".progress-health-plot");
  const [canvas] = plot.findAll(({ tagName }) => tagName === "canvas");
  const [table] = root.querySelectorAll(".health-table");
  assert.equal(canvas.attributes.role, "img");
  assert.match(canvas.attributes["aria-label"], /^Water by week\. 12 Oct: 0 mL\. 19 Oct: no recording\. 26 Oct: 250 mL\. 2 Nov: 900 mL\./);
  assert.equal((canvas.attributes["aria-label"].match(/no recording/g) ?? []).length, 5);
  assert.equal(table.attributes["aria-label"], "Weekly averages for Water");
  const [body] = table.findAll(({ tagName }) => tagName === "tbody");
  assert.deepEqual(body.children.map((row) => row.children.map((cell) => cell.textContent)),
    [["12 Oct", "0 mL", "1"], ["26 Oct", "250 mL", "2"], ["2 Nov", "900 mL", "1"]]);

  const points = canvas.marks.filter(({ type }) => type === "point");
  const joined = canvas.marks.filter(({ type, color }) => type === "line" && color === "#22687b");
  assert.equal(points.length, 3);
  assert.equal(points[0].y, 131);
  assert.deepEqual(joined.map(({ from, to }) => [from, to]), [[[points[1].x, points[1].y], [points[2].x, points[2].y]]]);
});

test("health chart axes fit negative wrist readings and small nonnegative readings", () => {
  const { root, records, progress } = fixture(week, {}, { plotWidth: 276 });
  records["2026-11-16"] = { health: { wristTempC: -0.035, sugarG: 0.002 } };
  records["2026-11-23"] = { health: { wristTempC: -0.021, sugarG: 0.004 } };
  records["2026-11-24"] = { health: { wristTempC: -0.02 } };
  records[week].health.wristTempC = 0.008;
  records[week].health.sugarG = 0.006;
  records[week].health.mindfulMinutes = 0;
  progress.renderHealthDetails(root, records, week);
  const chart = () => root.findAll(({ tagName }) => tagName === "canvas")[0];
  const axis = () => chart().marks.filter(({ type, alignment }) => type === "text" && alignment === "right");
  chooseHealthMetric(root, "wristTempC");
  assert.match(chart().attributes["aria-label"], /16 Nov: -0\.035 °C\. 23 Nov: -0\.021 °C\. 30 Nov: 0\.008 °C\./);
  const signed = axis();
  assert(Number(signed[0].text) <= -0.035 && Number(signed.at(-1).text) >= 0.008);
  assert(signed.every(({ text, x }) => text.length * 7 <= x));
  const points = chart().marks.filter(({ type }) => type === "point");
  assert(points[0].y > points[1].y && points[1].y > points[2].y);

  chooseHealthMetric(root, "sugarG");
  const small = axis().map(({ text }) => Number(text));
  assert(small[0] >= 0 && small[0] <= 0.002 && small.at(-1) >= 0.006);
  assert.equal(new Set(small).size, small.length);

  chooseHealthMetric(root, "mindfulMinutes");
  assert.match(chart().attributes["aria-label"], /30 Nov: 0 min\./);
  const [zero] = chart().marks.filter(({ type }) => type === "point");
  assert.equal(zero.y, 131);
});

test("health detail keeps the shared metric selection and disconnects charts when replaced", () => {
  const { root, records, progress, observers } = fixture(week, {}, { plotWidth: 276 });
  records[week].health.bloodGlucoseMgDl = 98;
  progress.renderHealthDetails(root, records, week, { pickerId: "progress-health-metric" });
  chooseHealthMetric(root, "bloodGlucoseMgDl");
  const [progressPicker] = root.findAll(({ tagName }) => tagName === "select");
  assert.equal(progressPicker.id, "progress-health-metric");
  const old = observers.at(-1);
  progress.renderHealthDetails(root, records, week, { pickerId: "progress-health-metric" });
  assert.equal(old.disconnected, true);

  const settings = new Element("section");
  progress.renderHealthDetails(settings, records, week);
  const [settingsPicker] = settings.findAll(({ tagName }) => tagName === "select");
  assert.equal(settingsPicker.id, "health-metric");
  assert.equal(settingsPicker.value, "bloodGlucoseMgDl");
  const active = observers.at(-1);
  chooseHealthMetric(settings, "sodiumMg");
  assert.equal(active.disconnected, true);
  assert.equal(settings.findAll(({ tagName }) => tagName === "canvas" || tagName === "table").length, 0);
  assert.match(settings.textContent, /No recordings for this metric in these weeks\./);
});

test("health trends count manual body measurements once and honor their visibility in Progress", () => {
  const { root, records, progress } = fixture(week, {}, { plotWidth: 276 });
  Object.assign(records[week], { weight: 71.5, waist: 82 });
  records["2026-12-01"] = { health: { weightKg: 70.5 } };
  progress.renderHealthDetails(root, records, week);
  chooseHealthMetric(root, "waistCm");
  assert.match(root.querySelectorAll(".health-table")[0].textContent, /30 Nov 82 cm 1/);
  chooseHealthMetric(root, "weightKg");
  assert.match(root.querySelectorAll(".health-table")[0].textContent, /30 Nov 71 kg 2/);

  progress.renderHealthDetails(root, records, week, { pickerId: "week-health-metric", includeMeasurements: false });
  const options = root.findAll(({ tagName }) => tagName === "option").map(({ value }) => value);
  assert(options.includes("cyclingKm"));
  assert(!options.includes("weightKg") && !options.includes("waistCm"));
  assert.doesNotMatch(root.textContent, /71 kg|82 cm/);
  assert.equal(records[week].health.weightKg, 72);
});

function exerciseProgress(root) {
  const [section] = root.querySelectorAll(".progress-lift");
  const picker = (id) => section.findAll((element) => element.id === `progress-${id}`)[0];
  return {
    records: () => section.querySelectorAll(".progress-records")[0].textContent,
    sources: () => picker("exercise-sources"),
    caption: () => section.querySelectorAll(".progress-caption")[0].textContent,
    chart: () => section.findAll(({ tagName }) => tagName === "canvas")[0]?.attributes["aria-label"],
    selected: (id) => picker(id)?.value,
    options: (id) => picker(id)?.children.map(({ textContent }) => textContent),
    choose(id, value) {
      const control = picker(id);
      control.value = value;
      control.events.change();
      return picker(id);
    }
  };
}

test("exercise side separates trends, records, loads and RIR without changing workout totals", () => {
  const { root, records, progress } = fixture(week, {}, {
    exercises: [["row", { id: "row", name: "One-arm row", trackingType: "weight_reps", perSide: true }]]
  });
  const row = (reps, rir, side, load = 30) => ({
    reps, rir, resistance: "external-load", load, unit: "kg", ...(side ? { side } : {})
  });
  records[week].workouts.monday.row = [
    row(6, 2, "left"), row(11, 0, "right"), row(8, 4, "left"), row(18, 6),
    { ...row(22, 8, "right"), setType: "warm-up" }, row(2, 1, "right", 44)
  ];
  records["2026-11-16"] = { workouts: { monday: { row: [row(5, 3, "left")] } } };
  const saved = JSON.stringify(records);
  progress.render(root, records, week);
  const lift = exerciseProgress(root);
  assert.deepEqual(lift.options("side"), ["Left", "Right", "Side not logged"]);
  assert.equal(lift.selected("side"), "left");
  assert.match(lift.chart(), /^One-arm row · Left · Most reps.*16 Nov: 5 reps.*23 Nov: no recording.*30 Nov: 8 reps\./);
  assert.equal(lift.caption(), "2 work sets this week · 8 reps");
  assert.match(lift.records(), /Set 3 8 reps/);
  assert.doesNotMatch(lift.records(), /44 kg|per side/);
  assert.match(lift.sources().textContent, /This week’s best set Work .*Monday session · Set 3 8 reps/);
  assert.doesNotMatch(lift.sources().textContent, /Set 1|11 reps|44 kg/);

  lift.choose("workout-measurement", "rir");
  assert.match(lift.chart(), /30 Nov: 3 RIR/);
  assert.equal(lift.caption(), "3 RIR across 2 recorded sets this week");
  assert.equal(lift.choose("side", "right").focused, true);
  assert.match(lift.chart(), /^One-arm row · Right · Average reps in reserve.*16 Nov: no recording.*30 Nov: 0 RIR\./);
  assert.equal(lift.caption(), "0 RIR across 1 recorded set this week");
  assert.match(lift.sources().textContent, /Monday session · Set 2 0 RIR/);
  assert.doesNotMatch(lift.sources().textContent, /Set 5|Set 6/);
  lift.choose("workout-measurement", "reps");
  assert.match(lift.records(), /Set 2 11 reps/);
  assert.match(lift.records(), /Set 6 44 kg × 2 reps/);

  lift.choose("side", "");
  assert.match(lift.chart(), /^One-arm row · Side not logged · Most reps.*30 Nov: 18 reps per side\./);
  assert.match(lift.records(), /Set 4 18 reps per side/);
  const [total] = root.findAll(({ id }) => id === "progress-metric-workSets");
  assert.match(total.textContent, /Work sets 5$/);
  assert.equal(JSON.stringify(records), saved);
});

test("load-volume and estimate details use the logged sets for their selected week and setup", () => {
  const { root, records, progress } = fixture(week, {}, {
    now: "2026-12-03T08:00:00Z",
    exercises: [["row", { id: "row", name: "Dumbbell Row", trackingType: "weight_reps", loadMode: "external" }]],
  });
  const loaded = (load, unit, reps, extra = {}) => ({ resistance: "external-load", load, unit, reps, ...extra });
  records[week].workouts = {
    monday: { row: [loaded(35, "kg", 5), loaded(55, "kg", 5, { setType: "warm-up" })] },
    thursday: { row: [loaded(80, "lb", 2), loaded(0, "kg", 3)] },
  };
  records["2026-12-04"] = { workouts: { friday: { row: [loaded(99, "kg", 15)] } } };
  records["2026-11-23"] = { workouts: { monday: { row: [loaded(60, "kg", 1)] } } };
  const before = JSON.stringify(records);
  progress.render(root, records, week);
  let lift = exerciseProgress(root);
  lift.choose("workout-measurement", "weeklyLoadVolume");
  assert.match(lift.caption(), /247.6 kg·reps across 3 work sets this week/);
  assert.match(lift.sources().textContent, /35 kg × 5 reps .*Monday session · Set 1 175 kg·reps/);
  assert.match(lift.sources().textContent, /80 lb × 2 reps .*Thursday session · Set 1 72.6 kg·reps/);
  assert.match(lift.sources().textContent, /0 kg × 3 reps .*Thursday session · Set 2 0 kg·reps/);
  assert.doesNotMatch(lift.sources().textContent, /55 kg|99 kg|60 kg/);
  lift.sources().open = true;
  progress.render(root, records, week);
  lift = exerciseProgress(root);
  assert.equal(lift.sources().open, true);
  lift.choose("workout-measurement", "estimatedOneRepMax");
  assert.equal(lift.sources().open, false);
  assert.match(lift.records(), /Best estimate through this week From 60 kg × 1 rep/);
  assert.match(lift.sources().textContent, /35 kg × 5 reps .*Monday session · Set 1 40.8 kg/);
  assert.doesNotMatch(lift.sources().textContent, /60 kg|55 kg|99 kg/);
  assert.equal(JSON.stringify(records), before);
});

test("Estimated 1RM remains available for an older qualifying setup and keeps the separate volume choice", () => {
  const { root, records, progress } = fixture(week, {}, {
    now: "2026-12-03T08:00:00Z",
    exercises: [["row", { id: "row", name: "Chest-supported Row", trackingType: "weight_reps", loadMode: "external" }]],
  });
  const older = "2026-11-23";
  records[week].workouts = {
    monday: { row: [{ resistance: "external-load", load: 25, unit: "kg", reps: 15, setup: "Machine" }] },
  };
  records[older] = {
    workouts: { monday: { row: [{ resistance: "external-load", load: 30, unit: "kg", reps: 6, setup: "Dumbbells" }] } },
  };
  const saved = JSON.stringify(records);
  progress.render(root, records, week);
  const lift = exerciseProgress(root);
  assert.equal(lift.selected("workout-measurement"), "reps");
  assert(lift.options("workout-measurement").includes("Estimated 1RM"));

  lift.choose("workout-measurement", "weeklyLoadVolume");
  assert.match(lift.selected("setup"), /Machine/);
  assert.match(lift.caption(), /375 kg·reps/);
  assert.equal(lift.choose("workout-measurement", "estimatedOneRepMax").focused, true);
  assert.equal(lift.selected("workout-measurement"), "estimatedOneRepMax");
  assert.match(root.querySelectorAll(".progress-lift-controls")[0].textContent, /Dumbbells/);
  assert.match(lift.chart(), /23 Nov: 36 kg.*30 Nov: no recording/);
  assert.match(lift.records(), /From 30 kg × 6 reps/);

  lift.choose("workout-measurement", "weeklyLoadVolume");
  assert.match(lift.selected("setup"), /Machine/);
  assert.match(lift.sources().textContent, /25 kg × 15 reps/);
  lift.choose("workout-measurement", "estimatedOneRepMax");
  assert.match(root.querySelectorAll(".progress-lift-controls")[0].textContent, /Dumbbells/);
  assert.equal(JSON.stringify(records), saved);

  delete records[older];
  progress.render(root, records, week);
  const updated = exerciseProgress(root);
  assert(!updated.options("workout-measurement").includes("Estimated 1RM"));
  assert(updated.options("workout-measurement").includes("Weekly load volume"));
  assert.equal(updated.selected("workout-measurement"), "reps");
});

test("measurement details include only recorded values and show longer source lists in batches", () => {
  const { root, records, progress } = fixture(week, {}, {
    exercises: [["carry", { id: "carry", name: "Suitcase carry", trackingType: "distance_time" }]],
  });
  const duration = (durationSeconds) => ({ durationSeconds, resistance: "bodyweight" });
  records[week].workouts = {
    monday: { carry: Array.from({ length: 8 }, (_, index) => duration(10 + index)) },
    tuesday: { carry: [
      { distanceMeters: 80, resistance: "bodyweight" },
      ...Array.from({ length: 6 }, (_, index) => duration(30 + index)),
    ] },
  };
  progress.render(root, records, week);
  const lift = exerciseProgress(root);
  lift.choose("workout-measurement", "totalDurationSeconds");
  assert.equal(lift.caption(), "5 min 3 s across 14 recorded sets this week");
  assert.equal(lift.sources().findAll(({ tagName }) => tagName === "li").length, 12);
  const [more] = lift.sources().findAll(({ id }) => id === "progress-exercise-sources-more");
  more.events.click();
  assert.equal(more.hidden, true);
  assert.equal(lift.sources().findAll(({ tagName }) => tagName === "li").length, 14);
  assert.doesNotMatch(lift.sources().textContent, /80 m|Tuesday session · Set 1/);
  lift.choose("workout-measurement", "totalDistanceMeters");
  assert.match(lift.sources().textContent, /Tuesday session · Set 1 80 m/);
  assert.doesNotMatch(lift.sources().textContent, /Monday session|Tuesday session · Set 2/);
});

test("the source action identifies the original saved set and its chart context", () => {
  const { root, records, progress } = fixture(week);
  const best = { reps: 12, resistance: "external-load", load: 30, unit: "kg", rir: 0, plannedSetNumber: 3 };
  records[week].workouts.thursday = { row: [
    { ...best, reps: 15, setType: "warm-up", plannedSetNumber: 1 }, best,
  ] };
  const opened = [];
  progress.render(root, records, week, {}, undefined, 4, undefined, (source) => opened.push(source));
  const id = `progress-source-${week}-thursday-2`;
  const [button] = root.findAll((element) => element.id === id);
  assert.match(button.attributes["aria-label"], /Open saved set.*Thursday session · Planned set 3.*12 reps/);
  button.events.click();
  assert.equal(opened.length, 1);
  const { context, ...source } = opened[0];
  assert.deepEqual(JSON.parse(JSON.stringify(source)), { date: week, slot: "thursday", exerciseId: "row", setNumber: 2, set: best });
  assert.deepEqual(JSON.parse(context).slice(0, 4), [week, "row", null, "reps"]);
});

test("exercise side choices use work sets through the selected week and hide for unlabelled-only exercises", () => {
  const { root, records, progress } = fixture(week, {}, {
    exercises: [
      ["carry", { id: "carry", name: "Suitcase carry", trackingType: "distance_time" }],
      ["row", { id: "row", name: "One-arm row", trackingType: "weight_reps", perSide: true }]
    ]
  });
  const carry = { durationSeconds: 30, distanceMeters: 50, resistance: "bodyweight" };
  records[week].workouts.monday.carry = [
    { ...carry, side: "left", setType: "warm-up" }, { ...carry, side: "right" }
  ];
  records["2026-12-07"] = { workouts: { monday: { carry: [{ ...carry, side: "left" }, carry] } } };
  progress.render(root, records, week);
  const lift = exerciseProgress(root);
  assert.deepEqual(lift.options("side"), ["Right"]);
  assert.deepEqual(lift.options("workout-measurement"), ["Longest set", "Longest distance", "Weekly duration", "Weekly distance"]);
  assert.equal(lift.selected("workout-measurement"), "durationSeconds");
  assert.match(lift.chart(), /Right · Longest set duration.*30 Nov: 30 s/);
  lift.choose("workout-measurement", "distanceMeters");
  assert.match(lift.chart(), /Right · Longest set distance.*30 Nov: 50 m/);
  lift.choose("exercise", "row");
  assert.equal(lift.options("side"), undefined);
  assert.deepEqual(lift.options("workout-measurement"), ["Best reps", "Weekly reps"]);
  assert.match(lift.chart(), /One-arm row · Most reps.*30 Nov: 8 reps per side/);
});

test("older quick chair logs stay with unspecified records when an explicit side also has data", () => {
  const { root, records, progress } = fixture(week, {}, {
    exercises: [["chair-sit-to-stand", { id: "chair-sit-to-stand", name: "Chair sit-to-stand" }]]
  });
  records[week].chairReps = 12;
  records[week].workouts.monday["chair-sit-to-stand"] = [{ reps: 6, resistance: "bodyweight", side: "left" }];
  progress.render(root, records, week);
  const lift = exerciseProgress(root);
  assert.deepEqual(lift.options("side"), ["Left", "Side not logged"]);
  assert.equal(lift.caption(), "1 work set this week · 6 reps");
  lift.choose("side", "");
  assert.equal(lift.caption(), "Earlier quick log · 12 reps this week");
  assert.equal(lift.chart(), undefined);
});
