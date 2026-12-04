"use strict";

const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const FitnessPlateCalculator = require("../../app/plate-calculator.js");

function loadWorkoutLogger() {
  const script = path.join(__dirname, "..", "..", "app", "training-log.js");
  const scope = vm.createContext({ window: {} });
  vm.runInContext(fs.readFileSync(script, "utf8"), scope, { filename: script });
  return scope.window.WorkoutLogger;
}

function scheduleFixture(windowOptions = {}, now = Date.now) {
  class Element {
    constructor(tag, value = "") {
      this.tag = tag;
      this.value = value;
      this.children = [];
      this.dataset = {};
      this.attributes = new Map();
      this.listeners = new Map();
      this.classList = { toggle() {} };
    }

    get firstChild() { return this.text ?? this.children[0]; }
    get isConnected() { return this.tag === "body" || !!this.parentElement?.isConnected; }
    get options() { return this.children; }
    get lastElementChild() { return this.children.at(-1); }
    get valueAsNumber() { return Number(this.value); }
    get validity() {
      const empty = this.value === "";
      const withinRange = Number(this.min) <= this.valueAsNumber && this.valueAsNumber <= Number(this.max);
      const step = Number(this.step);
      const steps = (this.valueAsNumber - Number(this.min)) / step;
      const matchesStep = !step || Math.abs(steps - Math.round(steps)) < 1e-8;
      return { valid: !this.customValidity && (this.type !== "number" || (empty ? !this.required : withinRange && matchesStep)) };
    }
    get textContent() { return this.text?.textContent ?? ""; }
    set textContent(textContent) { this.text = { textContent }; }
    append(...children) {
      for (const child of children) {
        child.remove();
        child.parentElement = this;
        this.children.push(child);
      }
    }
    add(option) { this.append(option); }
    replaceChildren(...children) { this.children = []; this.append(...children); }
    remove() {
      if (!this.parentElement) return;
      const siblings = this.parentElement.children;
      const index = siblings.indexOf(this);
      if (index >= 0) siblings.splice(index, 1);
      this.parentElement = null;
    }
    focus() { fixture.focused = this; }
    showModal() { this.open = true; }
    close() {
      this.open = false;
      this.listeners.get("close")?.();
    }
    setAttribute(name, value) { this.attributes.set(name, value); }
    getAttribute(name) { return this.attributes.get(name) ?? null; }
    removeAttribute(name) { this.attributes.delete(name); }
    setCustomValidity(message) { this.customValidity = message; }
    reportValidity() {
      if (this.validity.valid) return true;
      this.dispatchEvent(new Event("invalid"));
      this.focus();
      return false;
    }
    addEventListener(name, callback) { this.listeners.set(name, callback); }
    dispatchEvent(event) {
      Object.defineProperty(event, "target", { value: this });
      for (let element = this; element; element = event.bubbles ? element.parentElement : undefined) {
        element.listeners.get(event.type)?.(event);
      }
      return true;
    }
    closest(selector) {
      if (this.matches(selector)) return this;
      return this.parentElement?.closest(selector);
    }
    contains(candidate) { return candidate === this || this.children.some((child) => child.contains(candidate)); }
    querySelector(selector) { return this.querySelectorAll(selector)[0]; }
    matches(selector) {
      if (selector === "button[data-date]") return this.tag === "button" && this.dataset.date;
      if (selector === '[tabindex="0"]') return this.tabIndex === 0;
      if (selector === "[hidden]") return Boolean(this.hidden);
      if (selector.startsWith(".")) {
        return this.className?.split(" ").includes(selector.slice(1));
      }
      if (selector.startsWith("[data-")) {
        const key = selector.slice(6, -1).replace(/-([a-z])/g, (_, letter) => letter.toUpperCase());
        return Object.hasOwn(this.dataset, key);
      }
      return this.tag === selector;
    }
    querySelectorAll(selector) {
      return this.children.flatMap((child) =>
        [...(child.matches(selector) ? [child] : []), ...child.querySelectorAll(selector)]);
    }
  }

  const fixture = {
    available: false,
    version: 1,
    opened: null,
    dates: new Map(),
    exercises: new Map(),
    elements: {},
  };
  for (const id of ["workout-adjust-schedule", "day", "daily-week", "training",
    "daily-session-title", "daily-session-note", "strength-done", "jump-to-workout",
    "open-workout-calendar", "workout-calendar", "workout-calendar-month", "workout-calendar-dates", "workout-calendar-plan",
    "workout-calendar-prev", "workout-calendar-next", "workout-calendar-latest"]) {
    fixture.elements[id] = new Element("div");
  }
  Object.assign(fixture.elements.day, { min: "1901-01-01", max: "9999-12-31" });
  const weekdays = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
  const templates = {
    monday: { name: "Regular Monday", exercises: [{ exerciseId: "regular-exercise", sets: 2, reps: 6 }] },
    tuesday: { name: "Regular Tuesday", exercises: [{ exerciseId: "alternate-exercise", sets: 2, reps: 6 }] },
  };
  const library = {
    weekdays,
    routine: (day) => templates[day],
    planned(date) {
      const index = new Date(`${date}T00:00:00Z`).getUTCDay();
      const day = weekdays[(index + 6) % 7];
      return { day, routine: templates[day], ...fixture.dates.get(date) };
    },
    getExercise: (id) => ({ id, name: id, equipmentGroup: "bodyweight", ...fixture.exercises.get(id) }),
    routineDose: (_exercise, sets, reps, _progression, durationSeconds) =>
      `${sets} × ${durationSeconds === undefined ? reps : `${durationSeconds} s`}`,
    targetResistanceLabel: (target) => {
      if (!target) return "";
      if (target.resistance === "bodyweight") return "Bodyweight";
      if (target.resistance === "external-load") return `${target.load} ${target.unit}`;
      return `Band ${target.resistance.at(-1)}`;
    },
    version: () => fixture.version,
    scheduleAvailable: () => fixture.available,
    scheduleEditor: (date, opener) => { fixture.opened = { date, opener }; },
  };
  const log = {
    today: () => "2026-03-04",
    timezone: () => "UTC",
    monday: () => "2026-03-02",
    shift(date, days) {
      const start = Date.parse(`${date}T00:00:00Z`);
      return new Date(start + days * 86_400_000).toISOString().slice(0, 10);
    },
    formatDate: (date) => date,
    setTypes: { work: "Work", "warm-up": "Warm-up", drop: "Drop set", failure: "Failure" },
    setSides: { left: "Left", right: "Right" },
    setQuantities: { reps: 99, durationSeconds: 86400, distanceMeters: 1000000 },
    setNoteLimit: 240,
    cleanSetNote(value) {
      const text = value.replace(/\r\n?/g, "\n");
      if (text.length > 240 || /[\u0000-\u0008\u000B-\u001F\u007F]/.test(text)) throw new Error("Invalid set note.");
      return text.trim() || undefined;
    },
    maxWorkoutExercises: 16,
    workoutMeasurements(trackingType) {
      if (trackingType === "distance_time") return ["durationSeconds", "distanceMeters"];
      return [["time", "time_weight"].includes(trackingType) ? "durationSeconds" : "reps"];
    },
    formatWorkoutDuration: (seconds) => `${seconds} s`,
    formatWorkoutDistance: (meters) => `${meters} m`,
    unit: () => "kg",
  };
  const body = new Element("body");
  const root = new Element("div");
  body.append(root);
  const context = vm.createContext({
    window: { FitnessLibrary: library, FitnessLog: log, clearTimeout() {}, setTimeout() {}, ...windowOptions },
    document: {
      body,
      get activeElement() { return fixture.focused; },
      getElementById: (id) => fixture.elements[id] ?? null,
      createElement: (tag) => new Element(tag),
      addEventListener() {},
    },
    Option: function Option(text, value) {
      const element = new Element("option", value);
      element.textContent = text;
      return element;
    },
    structuredClone, TextEncoder, Event,
    Date: class extends Date { static now() { return now(); } },
  });
  for (const file of ["progression.js", "workouts.js", "training-log.js", "workout-draft.js"]) {
    const script = path.join(__dirname, "..", "..", "app", file);
    vm.runInContext(fs.readFileSync(script, "utf8"), context, { filename: script });
  }
  return {
    ...fixture,
    change(settings) { Object.assign(fixture, settings); },
    useExerciseLibrary(fitnessLibrary) { library.getExercise = fitnessLibrary.getExercise; },
    get opened() { return fixture.opened; },
    get focused() { return fixture.focused; },
    plan: context.window.WorkoutPlan,
    logger: context.window.WorkoutLogger,
    draft: context.window.FitnessWorkoutDraft,
    body,
    root,
    picker: new Element("select"),
  };
}

test("the workout calendar traverses leap months, refreshes saved markers, and returns focus only after a date is chosen", () => {
  const fixture = scheduleFixture();
  const { plan, elements, body } = fixture;
  const trigger = elements["open-workout-calendar"];
  const dialog = elements["workout-calendar"];
  const dates = elements["workout-calendar-dates"];
  const latest = elements["workout-calendar-latest"];
  body.append(trigger, dialog);
  dialog.append(dates, latest);
  let allowed = false;
  let attempted;
  const calendar = plan.monthCalendar({
    min: "1901-01-01", max: "9999-12-31", selected: () => "2024-03-31",
    choose(date) { attempted = date; return allowed; }
  });
  calendar.refresh({ "2024-02-29": { strength: true }, "2026-03-02": { rideMinutes: 22 }, "2026-03-04": { weight: 75 } });
  trigger.listeners.get("click")();
  assert.equal(dialog.open, true);
  const activeCell = () => dates.querySelector('[tabindex="0"]');
  assert.equal(activeCell().dataset.date, "2024-03-31");
  assert.equal(fixture.focused, activeCell());
  const pageUp = new Event("keydown", { bubbles: true, cancelable: true });
  Object.defineProperty(pageUp, "key", { value: "PageUp" });
  activeCell().dispatchEvent(pageUp);
  assert.equal(pageUp.defaultPrevented, true);
  assert.equal(activeCell().dataset.date, "2024-02-29");
  assert.equal(fixture.focused, activeCell());
  assert.equal(dates.querySelectorAll("button[data-date]").length, 29);
  assert.match(activeCell().getAttribute("aria-label"), /workout logged/);
  calendar.refresh({ "2024-02-29": { strength: true, rideMinutes: 32 }, "2026-03-02": { rideMinutes: 22 }, "2026-03-04": { weight: 75 } });
  assert.match(activeCell().getAttribute("aria-label"), /workout logged, bike ride logged/);
  activeCell().dispatchEvent(new Event("click", { bubbles: true }));
  assert.equal(attempted, "2024-02-29");
  assert.equal(dialog.open, true);
  assert.equal(fixture.focused, activeCell());
  allowed = true;
  latest.listeners.get("click")();
  assert.equal(attempted, "2026-03-02");
  assert.equal(dialog.open, false);
  assert.equal(fixture.focused, trigger);
});

test("the month calendar marks fixed upcoming routines independently from saved activity", () => {
  const { plan, elements, body, dates, change } = scheduleFixture();
  const today = "2026-03-04";
  const fixed = "2026-03-05";
  const rotation = "2026-03-06";
  const rest = "2026-03-07";
  const planNote = elements["workout-calendar-plan"];
  const trigger = elements["open-workout-calendar"];
  const calendar = elements["workout-calendar"];
  const grid = elements["workout-calendar-dates"];
  body.append(trigger, calendar);
  calendar.append(grid, planNote);
  const move = (date, key) => {
    const event = new Event("keydown", { bubbles: true, cancelable: true });
    Object.defineProperty(event, "key", { value: key });
    day(date).dispatchEvent(event);
  };
  const day = (date) => grid.querySelectorAll("button[data-date]").find((button) => button.dataset.date === date);
  let selected;
  change({ available: true });
  dates.set(today, { routine: { name: "Upper rotation" }, rotation: { completed: false } });
  dates.set(fixed, { routine: { name: "One-off legs" }, hasOverride: true });
  dates.set(rotation, { routine: { name: "Upper rotation" }, rotation: { completed: false } });
  dates.set(rest, { routine: null, hasOverride: true });
  const controls = plan.monthCalendar({ min: "1901-01-01", max: "9999-12-31", selected: () => today,
    choose(date) { selected = date; return true; } });
  controls.refresh({ [fixed]: { strength: true, rideMinutes: 22 } });
  trigger.listeners.get("click")();
  assert.equal(planNote.textContent, "Next in rotation · Upper rotation");
  assert.equal(day(today).querySelector(".workout-month-planned"), undefined);
  assert.equal(day("2026-03-02").querySelector(".workout-month-planned"), undefined);
  assert.match(day(fixed).getAttribute("aria-label"), /workout logged, bike ride logged, Planned workout · One-off legs, preview/);
  assert.equal(day(fixed).querySelectorAll(".workout-month-marker").length, 3);
  assert.equal(day(rotation).querySelector(".workout-month-planned"), undefined);
  assert.match(day(rotation).getAttribute("aria-label"), /Rotation advances when you complete a workout/);
  assert.equal(day(rest).querySelector(".workout-month-planned"), undefined);
  assert.match(day(rest).getAttribute("aria-label"), /Workout skipped/);
  move(today, "ArrowRight");
  assert.equal(planNote.textContent, "Planned workout · One-off legs");
  dates.set(fixed, { routine: { name: "Changed independently" }, hasOverride: true });
  controls.refresh({ [fixed]: { strength: true } });
  assert.equal(planNote.textContent, "Planned workout · Changed independently");
  assert.equal(day(fixed).tabIndex, 0);
  day(fixed).dispatchEvent(new Event("click", { bubbles: true }));
  assert.equal(selected, fixed);
  assert.equal(calendar.open, false);
});

test("the weekly strip updates when a regular strength set is logged", () => {
  const { plan, elements, dates } = scheduleFixture();
  const today = "2026-03-04";
  dates.set(today, { routine: { name: "Strength today" } });
  const cell = () => elements["daily-week"].children[2];
  const label = () => cell().querySelector(".daily-week-label").textContent;
  plan.renderDay(today, {}, {});
  assert.equal(label(), "Plan");
  const entry = { workouts: { wednesday: { "floor-push-up": [{ reps: 8, resistance: "bodyweight" }] } } };
  plan.renderDay(today, entry, { [today]: entry });
  assert.equal(label(), "Logged");
  assert.match(cell().getAttribute("aria-label"), /Workout logged, Strength today/);
  plan.renderDay(today, {}, {});
  assert.equal(label(), "Plan");
});

test("an additional exercise stays in its scheduled slot and produces ordinary sets", () => {
  const { dates, exercises, root, picker, logger } = scheduleFixture();
  const date = "2026-03-04";
  const routine = { id: "planned-session", name: "Today's session", exercises: [
    { exerciseId: "planned-exercise", sets: 2, reps: 6 }
  ] };
  dates.set(date, { routine });
  exercises.set("extra-hold", { trackingType: "time" });
  let remove;
  const editor = logger.editor(root, picker, () => {}, { removeAddedExercise: (...args) => { remove = args; } });
  editor.load({}, date, "wednesday");
  assert.equal(editor.additionOptions().routineId, "planned-session");
  assert.equal(editor.addExerciseToSession("planned-exercise", "wednesday"), false);
  assert.equal(editor.addExerciseToSession("extra-hold", "tuesday"), false);
  assert.equal(editor.addExerciseToSession("extra-hold", "wednesday"), true);
  assert.equal(editor.addExerciseToSession("extra-hold", "wednesday"), false);
  assert.deepEqual([...editor.exerciseOrder()], ["planned-exercise", "extra-hold"]);
  root.querySelector(".session-remove-exercise").listeners.get("click")();
  assert.deepEqual(remove, ["extra-hold", "wednesday"]);
  assert.deepEqual([...editor.read().wednesday["extra-hold"]], []);
  assert.deepEqual(Object.keys(editor.read({ omitEmpty: true }).wednesday), []);

  editor.select("tuesday");
  assert.deepEqual([...editor.exerciseOrder()], ["alternate-exercise"]);
  editor.select("wednesday");
  const draft = editor.snapshotDraft();
  assert.deepEqual([...draft.addedExercises.wednesday], ["extra-hold"]);
  assert.equal(editor.removeAddedExercise("extra-hold", "wednesday"), true);
  assert.deepEqual([...editor.exerciseOrder()], ["planned-exercise"]);
  editor.restoreDraft({}, "wednesday", {}, draft.addedExercises);
  assert.deepEqual([...editor.exerciseOrder()], ["planned-exercise", "extra-hold"]);
  const duration = root.querySelector(".set-duration");
  duration.value = "22";
  const persisted = editor.read({ omitEmpty: true });
  assert.deepEqual(Object.keys(persisted.wednesday), ["extra-hold"]);
  assert.equal(persisted.wednesday["extra-hold"][0].durationSeconds, 22);
  assert.equal(routine.exercises.length, 1);

  editor.load(persisted, date, "wednesday");
  assert.deepEqual([...editor.exerciseOrder()], ["planned-exercise", "extra-hold"]);
  assert.equal(root.querySelector(".session-remove-exercise"), undefined);
  assert.equal(editor.additionOptions().excluded.has("extra-hold"), true);
  assert.equal(editor.removeAddedExercise("extra-hold", "wednesday"), false);
});

test("stale added picks never replace plan entries and blank plan rows leave room to log sets", () => {
  const { dates, root, picker, logger } = scheduleFixture();
  const date = "2026-03-04";
  const targets = Array.from({ length: 16 }, (_, index) => ({ exerciseId: `planned-${index}`, sets: 1, reps: 6 }));
  const routine = { id: "sixteen-targets", name: "Planned session", exercises: targets };
  dates.set(date, { routine });
  const editor = logger.editor(root, picker, () => {}, { removeAddedExercise() {} });
  editor.load({}, date, "wednesday");
  assert.equal(editor.additionOptions().atCapacity, false);
  assert.equal(editor.addExerciseToSession("extra", "wednesday"), true);
  assert.equal(Object.keys(editor.read().wednesday).length, 17);
  assert.equal(Object.keys(editor.read({ omitEmpty: true }).wednesday).length, 0);

  const saved = { wednesday: { extra: [{ reps: 8, resistance: "bodyweight" }] } };
  routine.exercises = [...targets.slice(0, 15), { exerciseId: "extra", sets: 1, reps: 8 }];
  editor.restoreDraft(saved, "wednesday", {}, { wednesday: ["extra"] });
  assert.equal(editor.exerciseOrder().filter((id) => id === "extra").length, 1);
  assert.equal(root.querySelector(".session-remove-exercise"), undefined);
  assert.equal(editor.read({ omitEmpty: true }).wednesday.extra[0].reps, 8);
  assert.equal(editor.snapshotDraft().addedExercises.wednesday, undefined);

  const full = { wednesday: Object.fromEntries(targets.map(({ exerciseId }) =>
    [exerciseId, [{ reps: 6, resistance: "bodyweight" }]])) };
  editor.load(full, date, "wednesday");
  assert.equal(editor.additionOptions().atCapacity, true);
  assert.equal(editor.addExerciseToSession("another", "wednesday"), false);
  const former = root.querySelectorAll("[data-exercise]").find((card) => card.dataset.exercise === "planned-0");
  former.querySelector(".set-reps").value = "";
  assert.equal(editor.additionOptions().atCapacity, false);
  editor.load({}, date, "wednesday", true);
  assert.equal(editor.additionOptions(), null);
  editor.load({}, date, "wednesday", false, {}, { slot: "wednesday", exercises: [] });
  assert.equal(editor.additionOptions(), null);
});

test("the selected date drives one-off routines and week cells while other slots remain available", () => {
  const app = scheduleFixture();
  const button = app.elements["workout-adjust-schedule"];
  const monday = "2026-03-02";
  const wednesday = "2026-03-04";
  const override = { name: "One-off routine", exercises: [{ exerciseId: "moved-exercise", sets: 1, reps: 5 }] };
  assert.equal(app.plan.renderDay(monday, {}), "monday");
  assert.equal(button.hidden, true);

  app.dates.set(monday, { routine: null, hasOverride: true });
  app.dates.set(wednesday, { routine: override, hasOverride: true });
  app.change({ version: 2, available: true });
  assert.equal(app.plan.renderDay(monday, {}), "");
  const mondayCell = app.elements["daily-week"].children[0];
  const wednesdayCell = app.elements["daily-week"].children[2];
  assert.match(mondayCell.attributes.get("aria-label"), /Workout skipped/);
  assert.match(wednesdayCell.attributes.get("aria-label"), /One-off routine, schedule changed/);
  assert.equal(app.plan.renderDay(wednesday, {}), "wednesday");
  assert.equal(button.hidden, false);
  button.listeners.get("click")();
  assert.equal(app.opened.date, wednesday);
  assert.equal(app.opened.opener, button);

  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load({}, wednesday, "wednesday");
  assert.equal(app.picker.value, "wednesday");
  assert.equal(app.elements["daily-session-title"].textContent, "One-off routine");
  assert.equal(app.elements["daily-session-note"].textContent, "One-off schedule change");
  assert.equal(app.root.querySelector("[data-exercise]").dataset.exercise, "moved-exercise");
  assert.deepEqual(Array.from(editor.exerciseOrder()), ["moved-exercise"]);
  editor.select("tuesday");
  assert.equal(app.elements["daily-session-title"].textContent, "Regular Tuesday");
  assert.equal(app.root.querySelector("[data-exercise]").dataset.exercise, "alternate-exercise");
  assert.deepEqual(Array.from(editor.exerciseOrder()), ["alternate-exercise"]);
});

test("a skipped date retains recorded sets and later weeks keep their normal routine", () => {
  const app = scheduleFixture();
  const editor = app.logger.editor(app.root, app.picker, () => {});
  const today = "2026-03-04";
  const monday = "2026-03-02";
  app.dates.set(today, { routine: null, hasOverride: true });
  editor.load({}, today, "");
  assert.equal(app.elements["daily-session-title"].textContent, "Workout skipped");
  assert.equal(app.root.hidden, true);

  app.dates.set(monday, { routine: null, hasOverride: true });
  const recorded = { monday: { "old-exercise": [{ reps: 11, resistance: "bodyweight" }] } };
  editor.load(recorded, monday, "");
  assert.equal(app.elements["daily-session-title"].textContent, "Recorded workout");
  assert.equal(app.root.querySelector("[data-exercise]").dataset.exercise, "old-exercise");
  assert.equal(editor.read().monday["old-exercise"][0].reps, 11);
  assert.equal(app.plan.sessionFor("monday", "2026-03-09").name, "Regular Monday");
});

test("date session choices keep the selected plan through a same-date refresh and filter unrelated weekdays", () => {
  const app = scheduleFixture();
  const editor = app.logger.editor(app.root, app.picker, () => {});
  const today = "2026-03-04";
  const plan = { name: "Today's strength", exercises: [{ exerciseId: "planned-exercise", sets: 2, reps: 6 }] };
  const savedSet = { reps: 11, resistance: "bodyweight" };
  const recorded = (set) => ({ monday: { "old-exercise": [set] } });
  const sessionLabels = () => Array.from(editor.dateSessions(), ({ slot, label }) => [slot, label]);
  app.dates.set(today, { routine: plan });

  editor.load(recorded(savedSet), today, "wednesday");
  assert.equal(app.picker.value, "monday");
  assert.deepEqual(sessionLabels(), [["monday", "Monday slot"], ["wednesday", "Today's strength · Wednesday slot"]]);
  assert.equal(app.picker.options.some(({ value }) => value === "tuesday"), true);

  editor.select("wednesday");
  editor.load(recorded({ ...savedSet, reps: 12 }), today, "wednesday");
  assert.equal(app.picker.value, "wednesday");
  assert.deepEqual(Array.from(editor.exerciseOrder()), ["planned-exercise"]);
  assert.equal(editor.read().monday["old-exercise"][0].reps, 12);

  editor.load({}, "2026-03-05", "");
  assert.equal(app.picker.value, "");
  assert.deepEqual(sessionLabels(), []);
  editor.load({}, "2026-03-09", "monday", true);
  assert.deepEqual(sessionLabels(), []);
});

function offlineCatalogFixture(...extraScripts) {
  const appPath = path.join(__dirname, "..", "..", "app");
  const listing = JSON.parse(fs.readFileSync(path.join(appPath, "data", "catalog.json"), "utf8"));
  const context = vm.createContext({
    window: { WorkoutPlan: { demoExercises: [] } },
    document: { addEventListener() {}, getElementById: () => null }
  });
  for (const file of ["core.js", "rotation.js", "library.js", ...extraScripts]) {
    vm.runInContext(fs.readFileSync(path.join(appPath, file), "utf8"), context, { filename: file });
  }
  return { listing, ...context.window };
}

test("exercise search ranks common joined and plural spellings like the named exercises", () => {
  const { listing, FitnessLibrary: library } = offlineCatalogFixture("workouts.js");
  const plan = { routines: [], schedule: {}, customExercises: [] };
  library.loadOfflinePlan(library.makePlanExport(plan), library.offlineExerciseList(plan, {}, listing, true));
  const matches = (query) => Array.from(library.quickExerciseSearch(query), ({ id }) => id);
  for (const [name, spellings, firstId] of [
    ["pull-up", ["pullups", "pull ups", "pull up"], "oedb-475"],
    ["push-up", ["pushups", "push ups", "push up"], "oedb-1551"],
    ["regular push-up", ["regular pushups", "regular push ups"], "floor-push-up"],
    ["chin-up", ["chinups", "chin ups"], "oedb-152"]
  ]) {
    const expected = matches(name);
    assert.equal(expected[0], firstId, name);
    for (const spelling of spellings) assert.deepEqual(matches(spelling), expected, spelling);
  }
  assert.equal(matches("lat pulldown")[0], "openbody-lat-pulldown-cable-e54b244975");
});

test("vendor CSV matching uses the reviewed catalog's redirects and exact historical name collisions", () => {
  const { listing, FitnessLibrary: library, FitnessWorkoutCsv: csv, FitnessWorkoutCsvMerge: merge } =
    offlineCatalogFixture("workout-csv.js", "workout-csv-merge.js");
  const plan = { routines: [], schedule: {}, customExercises: [] };
  library.loadOfflinePlan(library.makePlanExport(plan), library.offlineExerciseList(plan, {}, listing, true));
  const date = "2026-03-16";
  const old = "oedb-1753";
  const target = library.getExercise(old);
  const compatibility = library.workoutCsvCompatibility();
  const exercises = library.workoutCsvExercises();
  const lines = ["Date,Exercise,Category,Weight (kg),Weight (lbs),Reps,Distance,Distance Unit,Time,Notes,Kind"];
  const names = [target.name, "Dumbbell Side Bend", "Flexion Latérale avec haltère", "Incline Barbell Bench Press",
    "Cable One Arm Tricep Extension", "Underhand Single-Arm Cable Pressdown"];
  for (const [index, name] of names.entries()) {
    lines.push([`2026-03-${16 + index}`, name, "Synthetic", 10, "", 8, "", "", "", "", "wr"].join(","));
  }
  const parsed = csv.parse(lines.join("\n"));
  assert.equal(parsed.issues.length, 0);
  const records = { [date]: { workouts: { monday: { [old]: [{ reps: 8, resistance: "external-load", load: 10, unit: "kg" }] } } } };
  const preview = merge.preview(parsed, records, exercises, compatibility);
  assert.deepEqual(Array.from(preview.groups, ({ status }) => status),
    ["existing", "unmapped", "unmapped", "unmapped", "unmapped", "new"]);
  assert.equal(preview.groups[0].exerciseId, "oedb-1807");
  assert.equal(preview.groups[5].exerciseId, "openbody-triceps-extension-cable-one-2c0d152f82");
  for (const group of preview.groups.slice(1, 5)) {
    assert.match(group.reason, /historical exercise/);
    assert.equal(group.candidates.length, 1);
  }
  const mappings = { [preview.groups[1].mappingKey]: "oedb-1650" };
  assert.equal(merge.preview(parsed, records, exercises, { ...compatibility, mappings }).groups[1].status, "new");
  const native = csv.parse(csv.serialize(records, (id) => library.getExercise(id).name));
  const [nativeGroup] = merge.preview(native, records, exercises, compatibility).groups;
  assert.equal(nativeGroup.status, "existing");
  assert.equal(nativeGroup.exerciseId, old);
});

test("the distinct Revolved Easy Pose IDs keep their timed sets and explicit CSV identities", () => {
  const { listing, FitnessLibrary: library, FitnessWorkoutCsv: csv, FitnessWorkoutCsvMerge: merge } =
    offlineCatalogFixture("workout-csv.js", "workout-csv-merge.js");
  const bound = "openyoga-parivritta-baddha-sukhasana";
  const unbound = "openyoga-parivritta-sukhasana";
  const date = "2026-03-16";
  const workouts = { monday: {
    [bound]: [{ durationSeconds: 30, resistance: "bodyweight", side: "left", setup: "Synthetic bound hold" }],
    [unbound]: [{ durationSeconds: 45, resistance: "bodyweight", side: "right", setup: "Synthetic unbound hold" }]
  } };
  const routine = { id: "routine-a", name: "Historical holds", exercises: [bound, unbound].map((exerciseId) => ({
    exerciseId, sets: 1, reps: 1, durationSeconds: 30
  })) };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  const portable = library.makePlanExport(plan);
  const oldListing = { ...listing, exercises: listing.exercises.filter(({ id }) => id !== unbound),
    redirects: { ...listing.redirects, [unbound]: bound } };
  library.loadOfflinePlan(portable, library.offlineExerciseList(plan, { [date]: workouts }, oldListing, true));
  assert.equal(library.getExercise(unbound).name, "Revolved Bound Easy Pose");
  library.loadOfflinePlan(portable, library.offlineExerciseList(plan, { [date]: workouts }, listing, true));
  assert.equal(library.getExercise(bound).name, "Revolved Bound Easy Pose");
  assert.equal(library.getExercise(bound).difficulty, "unknown");
  assert.equal(library.getExercise(unbound).name, "Revolved Easy Pose");
  assert.equal(library.getExercise(unbound).difficulty, "beginner");
  assert.deepEqual(Array.from(library.planned(date).routine.exercises, ({ exerciseId }) => exerciseId), [bound, unbound]);

  const app = scheduleFixture();
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load(workouts, date, "monday");
  const cards = app.root.querySelectorAll("[data-exercise]");
  assert.deepEqual(cards.map(({ dataset }) => dataset.exercise), [bound, unbound]);
  assert.deepEqual(cards.map((card) => card.querySelector("h3").textContent), ["Revolved Bound Easy Pose", "Revolved Easy Pose"]);
  for (const card of cards) {
    assert.deepEqual(card.querySelectorAll("[data-set-quantity]").map(({ dataset }) => dataset.setQuantity), ["durationSeconds"]);
  }
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())), workouts);

  const records = { [date]: { workouts } };
  const native = csv.parse(csv.serialize(records, (id) => library.getExercise(id).name));
  const resolved = merge.preview(native, records, library.workoutCsvExercises(), library.workoutCsvCompatibility());
  assert.deepEqual(Array.from(resolved.groups, ({ exerciseId, status }) => [exerciseId, status]), [[bound, "existing"], [unbound, "existing"]]);
  const vendor = csv.parse([
    "Date,Exercise,Category,Weight (kg),Weight (lbs),Reps,Distance,Distance Unit,Time,Notes,Kind",
    "2026-03-17,Twisted Easy Pose,Yoga,,,,,,00:00:30,,t"
  ].join("\n"));
  assert.equal(vendor.issues.length, 0);
  const unresolved = merge.preview(vendor, {}, library.workoutCsvExercises(), library.workoutCsvCompatibility());
  assert.equal(unresolved.groups[0].status, "unmapped");
});

test("the reviewed wger IDs keep saved workouts and open the new catalog model after reloading", () => {
  const { listing, FitnessLibrary: library, WorkoutPlan: motion } = offlineCatalogFixture("workouts.js");
  const date = "2026-03-02";
  const canonicalPlank = "fitnesslog-forearm-side-plank";
  const canonicalCurl = "openbody-curl-dumbbell-concentration-99ce7c1284";
  const sets = {
    "oedb-202": [{ reps: 8, resistance: "external-load", load: 7, unit: "kg", setup: "Flat bench" }],
    "oedb-260": [{ reps: 9, resistance: "bodyweight", setup: "Alternating" }],
    "oedb-580": [{ durationSeconds: 30, resistance: "bodyweight", setup: "Left" }],
    "oedb-2509": [{ durationSeconds: 45, resistance: "bodyweight", setup: "Right" }],
    "oedb-655": [{ reps: 7, resistance: "external-load", load: 5, unit: "kg", setup: "Right arm" }],
    "oedb-688": [{ reps: 6, resistance: "bodyweight", setup: "Alternating" }]
  };
  const workouts = { monday: sets };
  const routine = { id: "routine-a", name: "Historical training", exercises: Object.keys(sets).map((exerciseId) => ({
    exerciseId, sets: 1, reps: 6,
    ...(["oedb-580", "oedb-2509"].includes(exerciseId) && { durationSeconds: 25 })
  })) };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  const portable = library.makePlanExport(plan);
  const offline = JSON.parse(JSON.stringify(library.offlineExerciseList(plan, { [date]: workouts }, listing, true)));
  library.loadOfflinePlan(portable, offline);
  assert.equal(library.getExercise("oedb-202").id, canonicalCurl);
  assert.equal(library.getExercise("oedb-580").catalogDemo, canonicalPlank);
  assert.equal(library.getExercise("oedb-2509").catalogDemo, canonicalPlank);
  assert.equal(motion.hasCatalogDemo(canonicalPlank), true);
  for (const id of ["oedb-260", "oedb-655", "oedb-688"]) {
    const retired = library.getExercise(id);
    assert.equal(retired.archived, true);
    assert.equal(retired.trackingType, id === "oedb-655" ? "weight_reps" : "bodyweight_reps");
    assert.equal(retired.loadMode, id === "oedb-655" ? "external" : "bodyweight");
    assert.equal(library.quickExerciseSearch(listing.retired[id]).some((exercise) => exercise.id === id), false);
  }
  assert.deepEqual(JSON.parse(JSON.stringify(library.planned(date).routine.exercises)), routine.exercises);

  const app = scheduleFixture();
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load(workouts, date, "monday");
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())), workouts);
});

test("reviewed suspension exercises keep their old workout IDs and set values offline", () => {
  const { listing, FitnessLibrary: library } = offlineCatalogFixture("workouts.js");
  const identities = {
    "workoutdb-trx-suspension-t-fly-f9cea8c9a9": "fitnesslog-suspension-trainer-t-raise",
    "workoutdb-trx-suspension-y-fly-5bee11185b": "fitnesslog-suspension-trainer-y-raise",
    "workoutdb-trx-suspension-squat-4a9b7c7e8f": "fitnesslog-suspension-balance-assisted-squat",
    "workoutdb-trx-suspension-hamstring-cu-c70c03dd2a": "fitnesslog-hips-up-suspension-hamstring-curl",
    "workoutdb-trx-suspension-pike-46ca22ce28": "fitnesslog-straight-leg-suspension-pike"
  };
  const date = "2026-03-02";
  const exercises = Object.keys(identities).map(exerciseId => ({ exerciseId, sets: 1, reps: 12 }));
  const routine = { id: "routine-a", name: "Fixture suspension", exercises };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  const workouts = { monday: Object.fromEntries(exercises.map(({ exerciseId }, index) => [exerciseId, [
    { reps: index + 8, resistance: "bodyweight", setup: `Fixture strap length ${index + 1}` }
  ]])) };
  const offline = JSON.parse(JSON.stringify(library.offlineExerciseList(plan, { [date]: workouts }, listing, true)));
  library.loadOfflinePlan(library.makePlanExport(plan), offline);
  assert.deepEqual(JSON.parse(JSON.stringify(library.planned(date).routine.exercises)), exercises);

  for (const [oldId, currentId] of Object.entries(identities)) {
    const exercise = library.getExercise(oldId);
    assert.equal(exercise.id, currentId);
    assert.equal(exercise.trackingType, "bodyweight_reps");
    assert.equal(exercise.loadMode, "bodyweight");
    assert.equal(listing.exercises.find(record => record.id === currentId).laterality, "bilateral");
    assert.equal(exercise.laterality, undefined);
  }

  const app = scheduleFixture();
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine: library.planned(date).routine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load(workouts, date, "monday");
  assert.deepEqual(app.root.querySelectorAll("[data-exercise]").map(card => card.dataset.exercise), Object.keys(identities));
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())), workouts);
});

test("newly documented unilateral strength exercises leave existing side values untouched", () => {
  const { listing, FitnessLibrary: library } = offlineCatalogFixture("workouts.js");
  const historical = "workoutdb-kettlebell-bottom-up-press-63fd96f281";
  const current = "fitnesslog-single-arm-bottoms-up-kb-press";
  const date = "2026-03-02";
  const exercises = [{ exerciseId: historical, sets: 2, reps: 8 }];
  const routine = { id: "routine-a", name: "Fixture unilateral press", exercises };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  const workouts = { monday: { [historical]: [
    { reps: 8, resistance: "external-load", load: 10, unit: "kg", setup: "Fixture press one" },
    { reps: 6, resistance: "external-load", load: 25, unit: "lb", setup: "Fixture press two", side: "left" }
  ] } };
  const offline = JSON.parse(JSON.stringify(library.offlineExerciseList(plan, { [date]: workouts }, listing, true)));
  library.loadOfflinePlan(library.makePlanExport(plan), offline);
  assert.equal(library.getExercise(historical).id, current);
  assert.equal(library.getExercise(historical).laterality, "unilateral");
  assert.equal(library.getExercise(historical).loadMode, "external");

  const app = scheduleFixture();
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine: library.planned(date).routine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load(workouts, date, "monday");
  const card = app.root.querySelector("[data-exercise]");
  const sides = card.querySelectorAll(".set-side");
  assert.equal(card.dataset.exercise, historical);
  assert.deepEqual(sides.map(side => side.value), ["", "left"]);
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())), workouts);
  sides[0].value = "right";
  const edited = JSON.parse(JSON.stringify(editor.read()));
  assert.equal(edited.monday[historical][0].side, "right");
  assert.deepEqual(edited.monday[historical][1], workouts.monday[historical][1]);
});

test("battle rope archives and earlier slams aliases preserve their original sets", () => {
  const { listing, FitnessLibrary: library } = offlineCatalogFixture("workouts.js");
  const archived = "workoutdb-battle-rope-alternating-wav-e84d251737";
  const activitySlams = "openactivity-lib-1788215817797-nvbfl0";
  const databaseSlams = "workoutdb-battle-rope-rope-slams-b60f1c11a3";
  const slams = "fitnesslog-simultaneous-battle-rope-slams";
  const date = "2026-03-02";
  const exercises = [archived, activitySlams, databaseSlams].map(exerciseId => ({ exerciseId, sets: 1, reps: 12 }));
  const routine = { id: "routine-a", name: "Fixture rope exercises", exercises };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  const workouts = { monday: Object.fromEntries(exercises.map(({ exerciseId }, index) => [exerciseId, [
    { reps: index + 10, resistance: "external-load", load: 6, unit: "kg", setup: `Fixture rope ${index + 1}` }
  ]])) };
  const offline = JSON.parse(JSON.stringify(library.offlineExerciseList(plan, { [date]: workouts }, listing, true)));
  library.loadOfflinePlan(library.makePlanExport(plan), offline);
  assert.equal(library.getExercise(archived).archived, true);
  assert.equal(library.getExercise(archived).trackingType, "bodyweight_reps");
  assert.equal(library.getExercise(archived).loadMode, "external");
  for (const id of [activitySlams, databaseSlams]) {
    assert.equal(listing.redirects[id], slams);
    assert.equal(library.getExercise(id).id, slams);
  }

  const app = scheduleFixture();
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine: library.planned(date).routine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load(workouts, date, "monday");
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())), workouts);
});

test("server detailed demo metadata matches the browser for active exercise IDs", () => {
  const { listing, WorkoutPlan: motion } = offlineCatalogFixture("workouts.js");
  const data = path.join(__dirname, "..", "..", "app", "data");
  const models = JSON.parse(fs.readFileSync(path.join(data, "detailed-demo-models.json"), "utf8"));
  const aliases = JSON.parse(fs.readFileSync(path.join(data, "detailed-demo-aliases.json"), "utf8"));

  for (const [id, clip] of Object.entries(aliases)) {
    assert.equal(motion.catalogDemoId(id), clip);
    assert.ok(Object.hasOwn(models, clip), `Missing detailed model for ${clip}`);
  }
  for (const { id } of [...listing.exercises, ...motion.demoExercises]) {
    const clip = aliases[id] ?? id;
    assert.equal(motion.hasDetailedDemo(id), Object.hasOwn(models, clip), id);
  }
});

test("the standard catalog Push-Up shows the floor demo without changing saved sets or other variants", () => {
  const { listing, FitnessLibrary: library, WorkoutPlan: motion } = offlineCatalogFixture("workouts.js");
  const exerciseId = "oedb-1551";
  const date = "2026-03-02";
  const routine = { id: "routine-a", name: "Fixture push", exercises: [{ exerciseId, sets: 2, reps: 12 }] };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  const workouts = { monday: { [exerciseId]: [
    { reps: 12, resistance: "bodyweight", setup: "Synthetic set one" },
    { reps: 10, resistance: "bodyweight", setup: "Synthetic set two" }
  ] } };
  const offline = JSON.parse(JSON.stringify(library.offlineExerciseList(plan, { [date]: workouts }, listing, true)));
  library.loadOfflinePlan(library.makePlanExport(plan), offline);

  assert.equal(library.getExercise(exerciseId).id, exerciseId);
  assert.equal(library.getExercise(exerciseId).catalogDemo, "floor-push-up");
  assert.equal(library.getExercise("floor-push-up").catalogDemo, undefined);
  assert.equal(library.getExercise("oedb-1111").catalogDemo, "oedb-1111");
  assert.equal(library.getExercise("oedb-1218").catalogDemo, "oedb-1218");
  assert.equal(motion.hasDetailedDemo(exerciseId), true);

  const app = scheduleFixture();
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine: library.planned(date).routine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load(workouts, date, "monday");
  const card = app.root.querySelector("[data-exercise]");
  assert.equal(card.dataset.exercise, exerciseId);
  assert.equal(card.querySelector("img").src, "./exercise-demos/floor-push-up-still.webp");
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())), workouts);
});

test("the flat barbell bench press alias keeps its saved ID, load, and canonical demo offline", () => {
  const { listing, FitnessLibrary: library, WorkoutPlan: motion } = offlineCatalogFixture("workouts.js");
  const canonical = "oedb-73";
  const alias = "openbody-bench-press-barbell-flat-1fadb0d6e7";
  const date = "2026-03-02";
  const routine = { id: "routine-a", name: "Fixture bench", exercises: [{ exerciseId: alias, sets: 2, reps: 8 }] };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  const workouts = { monday: { [alias]: [
    { reps: 8, resistance: "external-load", load: 42.5, unit: "kg", setup: "Synthetic set one" },
    { reps: 6, resistance: "external-load", load: 95, unit: "lb", setup: "Synthetic set two" }
  ] } };
  assert.equal(listing.redirects[alias], canonical);
  const record = listing.exercises.find(({ id }) => id === canonical);
  assert.equal(record.laterality, "bilateral");
  const offline = JSON.parse(JSON.stringify(library.offlineExerciseList(plan, { [date]: workouts }, listing, true)));
  library.loadOfflinePlan(library.makePlanExport(plan), offline);

  for (const id of [canonical, alias]) {
    const exercise = library.getExercise(id);
    assert.equal(exercise.id, canonical);
    assert.equal(exercise.name, "Flat Barbell Bench Press");
    assert.equal(exercise.catalogDemo, canonical);
    assert.equal(exercise.trackingType, "weight_reps");
    assert.equal(exercise.loadMode, "external");
  }
  assert.equal(motion.hasDetailedDemo(canonical), true);
  assert.equal(library.getExercise("oedb-75").catalogDemo, "oedb-75");
  assert.notEqual(library.getExercise("oedb-1583").catalogDemo, canonical);
  assert.equal(library.getExercise("oedb-2536").trackingType, "time_weight");
  assert.notEqual(library.getExercise("oedb-2536").catalogDemo, canonical);
  const search = library.quickExerciseSearch("Langhantel Bankdrücken");
  assert.equal(search.filter(({ id }) => id === canonical).length, 1);
  assert.equal(search.some(({ id }) => id === alias), false);

  const scheduled = library.planned(date).routine;
  assert.equal(scheduled.exercises[0].exerciseId, alias);
  const app = scheduleFixture({ FitnessPlateCalculator });
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine: scheduled });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load(workouts, date, "monday");
  const card = app.root.querySelector("[data-exercise]");
  assert.equal(card.dataset.exercise, alias);
  assert.equal(card.querySelector("img").src, "./exercise-demos/flat-barbell-bench-press-still.webp");
  assert.deepEqual(card.querySelectorAll("[data-set-quantity]").map((input) => input.valueAsNumber), [8, 6]);
  assert.deepEqual(card.querySelectorAll(".set-load").map((input) => input.valueAsNumber), [42.5, 95]);
  assert.deepEqual(card.querySelectorAll(".set-load-unit").map((input) => input.value), ["kg", "lb"]);
  const openers = card.querySelectorAll(".set-plate-calculator");
  assert.equal(openers.length, 2);
  openers[1].listeners.get("click")();
  const calculator = app.body.querySelector(".plate-calculator-dialog");
  assert.equal(calculator.getAttribute("aria-label"), "Plate calculator · lb");
  assert.equal(calculator.querySelector(".plate-target").value, "95");
  assert.match(calculator.querySelector(".plate-result-summary").textContent, /95 lb total.*Exact target/);
  calculator.close();
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())), workouts);
});

test("recorded weights keep server-supported precision when editing another set", () => {
  const app = scheduleFixture();
  const exerciseId = "fixture-row";
  const date = "2026-03-02";
  const saved = [
    { reps: 6, resistance: "external-load", load: 20.125, unit: "kg", setup: "Cable row" },
    { reps: 5, resistance: "external-load", load: 0.005, unit: "lb", setup: "Testing fractional load" }
  ];
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load({ monday: { [exerciseId]: saved } }, date, "monday");
  const [first, second] = app.root.querySelectorAll(".set-row");
  const weight = first.querySelector(".set-load");
  assert.equal(weight.step, "any");
  assert.equal(weight.valueAsNumber, 20.125);
  assert.equal(weight.validity.valid, true);
  assert.equal(second.querySelector(".set-load").validity.valid, true);
  for (const [value, valid] of [["-0.01", false], ["0", true], ["2500", true], ["2500.001", false]]) {
    weight.value = value;
    assert.equal(weight.validity.valid, valid, value);
  }
  weight.value = "20.125";
  second.querySelector("[data-set-quantity]").value = "7";
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())).monday[exerciseId], [saved[0], { ...saved[1], reps: 7 }]);
});

test("the archived Bulgarian split squat keeps saved bodyweight sets and opens the canonical demo", () => {
  const { listing, FitnessLibrary: library, WorkoutPlan: motion } = offlineCatalogFixture("workouts.js");
  const canonical = "oedb-988";
  const alias = "oedb-989";
  const date = "2026-03-02";
  const routine = { id: "routine-a", name: "Fixture legs", exercises: [{ exerciseId: alias, sets: 2, reps: 6 }] };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  const workouts = { monday: { [alias]: [
    { reps: 6, resistance: "bodyweight", side: "right", setup: "Synthetic right set" },
    { reps: 5, resistance: "bodyweight", side: "left", setup: "Synthetic left set" }
  ] } };
  assert.equal(listing.redirects[alias], canonical);
  const offline = JSON.parse(JSON.stringify(library.offlineExerciseList(plan, { [date]: workouts }, listing, true)));
  library.loadOfflinePlan(library.makePlanExport(plan), offline);
  assert.equal(motion.catalogDemoId(alias), canonical);
  assert.equal(motion.catalogDemoId("oedb-1706"), null);
  const exercise = library.getExercise(alias);
  assert.equal(exercise.id, canonical);
  assert.equal(exercise.catalogDemo, canonical);
  assert.equal(exercise.trackingType, "bodyweight_reps");
  assert.equal(exercise.loadMode, "bodyweight");
  const search = library.quickExerciseSearch("Bodyweight Bulgarian Split Squat");
  assert.equal(search.filter(({ id }) => id === canonical).length, 1);
  assert.equal(search.some(({ id }) => id === alias), false);

  const scheduled = library.planned(date).routine;
  assert.equal(scheduled.exercises[0].exerciseId, alias);
  const app = scheduleFixture();
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine: scheduled });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load(workouts, date, "monday");
  const card = app.root.querySelector("[data-exercise]");
  assert.equal(card.dataset.exercise, alias);
  assert.equal(card.querySelector("img").src, "./exercise-demos/bodyweight-bulgarian-split-squat-still.webp");
  assert.deepEqual(card.querySelectorAll("[data-set-quantity]").map((input) => input.valueAsNumber), [6, 5]);
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())), workouts);
});

test("an older compact offline catalog attaches the side plank demo before refresh", () => {
  const { FitnessLibrary: library, WorkoutPlan: motion } = offlineCatalogFixture("workouts.js");
  // The compact vault shape from the previous schema-2 catalog, with its old canonical ID.
  const oldVaultCatalog = {
    version: 1,
    entries: [["oedb-580", "Side Plank", "bodyweight", "beginner", "time", "bodyweight",
      [], ["bodyweight", "mat"], [], [], "anti_lateral_flexion"]],
    redirects: { "oedb-2509": "oedb-580" },
    retired: {}, retired_tracking: {}
  };
  const routine = { id: "routine-a", name: "Historical training", exercises: [
    { exerciseId: "oedb-580", sets: 1, reps: 6, durationSeconds: 30 },
    { exerciseId: "oedb-2509", sets: 1, reps: 6, durationSeconds: 50 }
  ] };
  const plan = library.makePlanExport({ routines: [routine], schedule: { monday: routine.id }, customExercises: [] });
  library.loadOfflinePlan(plan, JSON.parse(JSON.stringify(oldVaultCatalog)));
  for (const id of ["oedb-580", "oedb-2509"]) {
    assert.equal(library.getExercise(id).id, "oedb-580");
    assert.equal(library.getExercise(id).catalogDemo, "fitnesslog-forearm-side-plank");
    assert.equal(library.getExercise(id).trackingType, "time");
    assert.equal(motion.hasDetailedDemo(id), true);
  }
  assert.deepEqual(JSON.parse(JSON.stringify(library.planned("2026-03-02").routine.exercises)), routine.exercises);
});

test("the inverted row detailed demo keeps the stable bodyweight catalog entry", () => {
  const { listing, FitnessLibrary: library, WorkoutPlan: motion } = offlineCatalogFixture("workouts.js");
  const routine = { id: "inverted-row-routine", name: "Synthetic workout",
    exercises: [{ exerciseId: "oedb-1198", sets: 2, reps: 8 }] };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  library.loadOfflinePlan(library.makePlanExport(plan), library.offlineExerciseList(plan, {}, listing, true));

  const exercise = library.getExercise("oedb-1198");
  assert.equal(exercise.catalogDemo, "oedb-1198");
  assert.equal(exercise.trackingType, "bodyweight_reps");
  assert.equal(exercise.loadMode, "bodyweight");
  assert.equal(motion.hasDetailedDemo("oedb-1198"), true);
  assert.deepEqual(JSON.parse(JSON.stringify(library.planned("2026-03-02").routine.exercises)), routine.exercises);
});

test("the floor press detailed demo preserves the stable external-load exercise", () => {
  const { listing, FitnessLibrary: library, WorkoutPlan: motion } = offlineCatalogFixture("workouts.js");
  const routine = { id: "floor-press-routine", name: "Synthetic workout",
    exercises: [{ exerciseId: "oedb-1084", sets: 2, reps: 8 }] };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  library.loadOfflinePlan(library.makePlanExport(plan), library.offlineExerciseList(plan, {}, listing, true));

  const exercise = library.getExercise("oedb-1084");
  assert.equal(exercise.catalogDemo, "oedb-1084");
  assert.equal(exercise.trackingType, "weight_reps");
  assert.equal(exercise.loadMode, "external");
  assert.equal(motion.hasDetailedDemo("oedb-1084"), true);
  assert.deepEqual(JSON.parse(JSON.stringify(library.planned("2026-03-02").routine.exercises)), routine.exercises);
});

for (const [id, name] of [["oedb-1083", "Prone Y-W-T Raises"], ["oedb-1215", "Reverse Snow Angel"]]) {
  test(`the ${name} detailed demo preserves the stable bodyweight reps exercise`, () => {
    const { listing, FitnessLibrary: library, WorkoutPlan: motion } = offlineCatalogFixture("workouts.js");
    const routine = { id: "prone-strength-routine", name: "Synthetic workout",
      exercises: [{ exerciseId: id, sets: 2, reps: 6 }] };
    const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
    library.loadOfflinePlan(library.makePlanExport(plan), library.offlineExerciseList(plan, {}, listing, true));

    const exercise = library.getExercise(id);
    assert.equal(exercise.catalogDemo, id);
    assert.equal(exercise.trackingType, "bodyweight_reps");
    assert.equal(exercise.loadMode, "bodyweight");
    assert.equal(motion.hasDetailedDemo(id), true);
    assert.deepEqual(JSON.parse(JSON.stringify(library.planned("2026-03-02").routine.exercises)), routine.exercises);
  });
}

test("the dumbbell split squat model preserves weighted unilateral logging", () => {
  const { listing, FitnessLibrary: library, WorkoutPlan: motion } = offlineCatalogFixture("workouts.js");
  const id = "oedb-1366";
  const routine = { id: "dumbbell-split-squat-routine", name: "Synthetic workout",
    exercises: [{ exerciseId: id, sets: 2, reps: 6 }] };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  library.loadOfflinePlan(library.makePlanExport(plan), library.offlineExerciseList(plan, {}, listing, true));

  const exercise = library.getExercise(id);
  assert.equal(exercise.catalogDemo, id);
  assert.equal(exercise.trackingType, "weight_reps");
  assert.equal(exercise.loadMode, "external");
  assert.equal(exercise.laterality, "unilateral");
  assert.equal(motion.hasDetailedDemo(id), true);
  assert.deepEqual(JSON.parse(JSON.stringify(library.planned("2026-03-02").routine.exercises)), routine.exercises);
});

test("the band pull-apart demo preserves the starter exercise and external band logging", () => {
  const { listing, FitnessLibrary: library, WorkoutPlan: motion } = offlineCatalogFixture("workouts.js");
  const id = "openbody-band-pull-apart";
  const routine = { id: "band-pull-apart-routine", name: "Synthetic workout",
    exercises: [{ exerciseId: id, sets: 2, reps: 8 }] };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  library.loadOfflinePlan(library.makePlanExport(plan), library.offlineExerciseList(plan, {}, listing, true));

  const exercise = library.getExercise(id);
  assert.equal(exercise.catalogDemo, id);
  assert.equal(exercise.trackingType, "weight_reps");
  assert.equal(exercise.loadMode, "external");
  assert.equal(motion.hasDetailedDemo(id), true);
  assert.deepEqual(JSON.parse(JSON.stringify(library.planned("2026-03-02").routine.exercises)), routine.exercises);
});

test("the pike push-up demo preserves the starter exercise and bodyweight logging", () => {
  const { listing, FitnessLibrary: library, WorkoutPlan: motion } = offlineCatalogFixture("workouts.js");
  const id = "oedb-454";
  const routine = { id: "pike-push-up-routine", name: "Synthetic workout",
    exercises: [{ exerciseId: id, sets: 2, reps: 6 }] };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  library.loadOfflinePlan(library.makePlanExport(plan), library.offlineExerciseList(plan, {}, listing, true));

  const exercise = library.getExercise(id);
  assert.equal(exercise.catalogDemo, id);
  assert.equal(exercise.trackingType, "bodyweight_reps");
  assert.equal(exercise.loadMode, "bodyweight");
  assert.equal(motion.hasDetailedDemo(id), true);
  assert.deepEqual(JSON.parse(JSON.stringify(library.planned("2026-03-02").routine.exercises)), routine.exercises);
});

test("the original knee and incline push-up demos preserve their routine and bodyweight logging", () => {
  const { listing, FitnessLibrary: library, WorkoutPlan: motion } = offlineCatalogFixture("workouts.js");
  const ids = ["oedb-1218", "oedb-1111"];
  const routine = { id: "beginner-push-up-routine", name: "Synthetic workout",
    exercises: ids.map((exerciseId) => ({ exerciseId, sets: 2, reps: 6 })) };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  library.loadOfflinePlan(library.makePlanExport(plan), library.offlineExerciseList(plan, {}, listing, true));

  for (const id of ids) {
    const exercise = library.getExercise(id);
    assert.equal(exercise.catalogDemo, id);
    assert.equal(exercise.trackingType, "bodyweight_reps");
    assert.equal(exercise.loadMode, "bodyweight");
    assert.equal(motion.hasDetailedDemo(id), true);
  }
  assert.deepEqual(JSON.parse(JSON.stringify(library.planned("2026-03-02").routine.exercises)), routine.exercises);
});

test("the standing band Pallof hold reuses its demo and preserves archived timed sets", () => {
  const { listing, FitnessLibrary: library, WorkoutPlan: motion, FitnessNarration: narration } =
    offlineCatalogFixture("workouts.js", "narration.js");
  const archivedId = "workoutdb-resistance-band-standing-an-fe6fc7dc0d";
  const activeId = "fitnesslog-standing-band-pallof-hold";
  const routine = { id: "anti-rotation-hold-routine", name: "Synthetic workout",
    exercises: [{ exerciseId: archivedId, sets: 2, reps: 8, durationSeconds: 30 },
      { exerciseId: activeId, sets: 1, reps: 8, durationSeconds: 20 }] };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  const snapshot = JSON.parse(JSON.stringify(library.offlineExerciseList(plan, {}, listing, true)));
  library.loadOfflinePlan(library.makePlanExport(plan), snapshot);

  const exercise = library.getExercise(activeId);
  assert.deepEqual(Array.from(exercise.equipment), ["band_anchor", "resistance_band"]);
  assert.equal(exercise.catalogDemo, archivedId);
  assert.equal(exercise.trackingType, "time");
  assert.equal(exercise.loadMode, "external");
  assert.equal(motion.hasDetailedDemo(activeId), true);
  assert.match(narration.transcript(exercise.catalogDemo), /anchor/i);

  const archived = library.getExercise(archivedId);
  assert.equal(archived.archived, true);
  assert.equal(archived.trackingType, "time");
  assert.equal(archived.loadMode, "external");
  const date = "2026-03-02";
  assert.equal(library.planned(date).routine.exercises[0].durationSeconds, 30);
  const app = scheduleFixture();
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load({}, date, "monday");
  const activeCard = app.root.querySelectorAll("[data-exercise]").find(({ dataset }) => dataset.exercise === activeId);
  assert.equal(activeCard.querySelector(".set-resistance").value, "band-1");
  assert.equal(activeCard.querySelector(".set-reps"), undefined);
  assert.ok(activeCard.querySelector(".set-duration"));

  const saved = { monday: { [archivedId]: [
    { durationSeconds: 30, resistance: "band-3", setup: "Chest-high anchor" },
    { durationSeconds: 35, resistance: "external-load", load: 5, unit: "kg", setup: "Measured tension" }
  ] } };
  editor.load(saved, date, "monday");
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())).monday[archivedId], saved.monday[archivedId]);
});

test("the scapular pull-up has a separate demo and keeps unweighted reps", () => {
  const { listing, FitnessLibrary: library, WorkoutPlan: motion } = offlineCatalogFixture("workouts.js");
  const routine = { id: "scapular-pull-up-routine", name: "Synthetic workout",
    exercises: [{ exerciseId: "oedb-1435", sets: 2, reps: 6 }, { exerciseId: "oedb-475", sets: 2, reps: 5 }] };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  library.loadOfflinePlan(library.makePlanExport(plan), library.offlineExerciseList(plan, {}, listing, true));

  const exercise = library.getExercise("oedb-1435");
  assert.equal(exercise.catalogDemo, "oedb-1435");
  assert.equal(exercise.trackingType, "bodyweight_reps");
  assert.equal(exercise.loadMode, "bodyweight");
  assert.equal(motion.hasDetailedDemo("oedb-1435"), true);
  assert.equal(library.getExercise("oedb-475").catalogDemo, "oedb-475");
  assert.deepEqual(JSON.parse(JSON.stringify(library.planned("2026-03-02").routine.exercises)), routine.exercises);
});

test("the standing dumbbell row demo keeps unilateral external-load logging", () => {
  const { listing, FitnessLibrary: library, WorkoutPlan: motion } = offlineCatalogFixture("workouts.js");
  const id = "oedb-2502";
  const routine = { id: "one-arm-dumbbell-row-routine", name: "Synthetic workout",
    exercises: [{ exerciseId: id, sets: 2, reps: 8 }] };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  library.loadOfflinePlan(library.makePlanExport(plan), library.offlineExerciseList(plan, {}, listing, true));

  const exercise = library.getExercise(id);
  assert.equal(exercise.catalogDemo, id);
  assert.equal(exercise.trackingType, "weight_reps");
  assert.equal(exercise.loadMode, "external");
  assert.equal(exercise.laterality, "unilateral");
  assert.equal(motion.hasDetailedDemo(id), true);
  assert.deepEqual(JSON.parse(JSON.stringify(library.planned("2026-03-02").routine.exercises)), routine.exercises);
});

test("the two-dumbbell row demo preserves bilateral weighted reps in an offline starter plan", () => {
  const { listing, FitnessLibrary: library, WorkoutPlan: motion } = offlineCatalogFixture("workouts.js");
  const id = "openbody-row-dumbbell-bent-over-e48eb744f6";
  const date = "2026-03-02";
  const routine = { id: "two-dumbbell-row-routine", name: "Synthetic workout",
    exercises: [{ exerciseId: id, sets: 2, reps: 8 }] };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  library.loadOfflinePlan(library.makePlanExport(plan), library.offlineExerciseList(plan, {}, listing, true));

  const exercise = library.getExercise(id);
  assert.equal(exercise.catalogDemo, id);
  assert.equal(exercise.trackingType, "weight_reps");
  assert.equal(exercise.loadMode, "external");
  assert.equal(listing.exercises.find((entry) => entry.id === id).laterality, "bilateral");
  assert.equal(motion.hasDetailedDemo(id), true);
  assert.deepEqual(JSON.parse(JSON.stringify(library.planned(date).routine.exercises)), routine.exercises);

  const app = scheduleFixture();
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load({}, date, "monday");
  const set = app.root.querySelector(".set-row");
  assert.equal(set.querySelector(".set-resistance").value, "external-load");
  assert.equal(set.querySelector(".set-load").disabled, false);
  assert.equal(set.querySelector(".details-fields").querySelector(".set-side").value, "");
  set.querySelector(".set-reps").value = "8";
  set.querySelector(".set-load").value = "12.5";
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read().monday[id])), [
    { reps: 8, resistance: "external-load", setup: "", load: 12.5, unit: "kg" }
  ]);
});

test("reviewed plans and old journal sets keep their logging fields after a catalog refresh", () => {
  const { listing, FitnessLibrary: library } = offlineCatalogFixture();
  const date = "2026-03-02";
  const history = {
    "oedb-1001": [{ durationSeconds: 30, resistance: "bodyweight" }],
    "oedb-996": [{ durationSeconds: 40, resistance: "bodyweight" }],
    "oedb-1104": [{ durationSeconds: 360, distanceMeters: 495, resistance: "bodyweight" }],
    "openactivity-lib-1788127167222-xq02da": [{ durationSeconds: 240, distanceMeters: 310, resistance: "bodyweight" }],
    "oedb-1832": [{ durationSeconds: 10, resistance: "bodyweight" }],
    "openbody-childs-pose": [{ durationSeconds: 18, resistance: "bodyweight" }],
    "openyoga-childs": [{ durationSeconds: 24, resistance: "bodyweight" }],
    "openyoga-supported-shoulder-stand": [{ durationSeconds: 34, resistance: "bodyweight" }],
    "openyoga-bird-dog": [{ reps: 8, resistance: "bodyweight" }],
    "oedb-1002": [{ durationSeconds: 25, resistance: "bodyweight" }],
    "openactivity-lib-1773070890279-znlgak": [{ durationSeconds: 22, resistance: "bodyweight" }],
    "oedb-1003": [{ reps: 6, resistance: "external-load", load: 16, unit: "kg" }],
    "oedb-1012": [{ reps: 11, resistance: "external-load", load: 4, unit: "kg", side: "left" }],
    "oedb-1754": [{ reps: 7, resistance: "external-load", load: 3, unit: "kg" }],
    "oedb-1006": [{ reps: 5, resistance: "bodyweight" }]
  };
  for (const [set] of Object.values(history)) set.setup = "";
  const workouts = { monday: history };
  const exerciseIds = Object.keys(history);
  const routine = { id: "routine-a", name: "Previous training", exercises: exerciseIds.map((exerciseId) => ({
    exerciseId, sets: 1, reps: 6
  })) };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  const portable = library.makePlanExport(plan);
  const snapshot = JSON.parse(JSON.stringify(library.offlineExerciseList(plan, { [date]: workouts }, listing, true)));
  library.loadOfflinePlan(portable, snapshot);

  for (const id of ["openbody-childs-pose", "openyoga-childs"]) {
    assert.equal(library.getExercise(id).archived, true);
    assert.equal(library.getExercise(id).trackingType, "time");
    assert.ok(library.quickExerciseSearch("Child’s Pose").every((exercise) => exercise.id !== id));
  }
  const shoulderStand = library.getExercise("openyoga-supported-shoulder-stand");
  assert.equal(shoulderStand.archived, true);
  assert.equal(shoulderStand.name, "Supported Shoulder Stand Pose");
  assert.equal(shoulderStand.trackingType, "time");
  assert.equal(shoulderStand.loadMode, "bodyweight");
  assert.equal(library.getExercise("openyoga-niralamba-sarvangasana").name, "Unsupported Shoulder Stand");
  const birdDog = library.getExercise("openyoga-bird-dog");
  assert.equal(birdDog.archived, true);
  assert.equal(birdDog.trackingType, "bodyweight_reps");
  assert.equal(library.getExercise("oedb-1104").id, "openbody-walk");
  assert.equal(library.getExercise("oedb-1001").difficulty, "unknown");
  assert.deepEqual(Array.from(library.planned(date).routine.exercises, ({ exerciseId }) => exerciseId), exerciseIds);

  const app = scheduleFixture();
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load(workouts, date, "monday");
  const cards = app.root.querySelectorAll("[data-exercise]");
  assert.deepEqual(cards.map(({ dataset }) => dataset.exercise), exerciseIds);
  for (const card of cards) {
    const id = card.dataset.exercise;
    const fields = card.querySelectorAll("[data-set-quantity]").map(({ dataset }) => dataset.setQuantity);
    assert.deepEqual(fields, Object.keys(history[id][0]).filter((field) =>
      ["durationSeconds", "distanceMeters", "reps"].includes(field)), id);
    assert.equal(card.querySelector(".set-load").disabled, history[id][0].resistance === "bodyweight", id);
  }
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())), workouts);
});

test("demo-backed holds use a duration target and retain earlier rep-based sets", () => {
  const { listing, FitnessLibrary: library, WorkoutPlan: motion } = offlineCatalogFixture("workouts.js");
  const holdIds = ["quad-set", "shoulder-blade-set", "shoulder-internal-rotation-hold"];
  const slideId = "knee-warmup-slide";
  const date = "2026-03-02";
  const today = "2026-03-04";
  const routine = { id: "hold-test", name: "Synthetic exercise routine", exercises: [
    ...holdIds.map((exerciseId) => ({ exerciseId, sets: 2, reps: 1, durationSeconds: 7 })),
    { exerciseId: slideId, sets: 1, reps: 9 }
  ] };
  const workouts = { monday: { "quad-set": [{ reps: 3, resistance: "bodyweight", setup: "Older entry" }] } };
  const plan = { routines: [routine], schedule: { monday: routine.id, wednesday: routine.id }, customExercises: [] };
  library.loadOfflinePlan(library.makePlanExport(plan), library.offlineExerciseList(plan, { [date]: workouts }, listing, true));

  for (const id of holdIds) {
    const exercise = library.getExercise(id);
    assert.equal(exercise.trackingType, "time");
    assert.equal(library.routineDose(exercise, 2, 1, undefined, 7), "2 × 7 s");
    assert.equal(motion.hasDetailedDemo(id), true);
  }
  assert.equal(library.routineDose(library.getExercise(slideId), 1, 9), "1 × 9");

  const app = scheduleFixture();
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine });
  app.dates.set(today, { routine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load(workouts, date, "monday");
  const olderCard = app.root.querySelector("[data-exercise]");
  assert.deepEqual(olderCard.querySelectorAll("[data-set-quantity]").map(({ dataset }) => dataset.setQuantity),
    ["durationSeconds", "reps"]);
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())), workouts);

  editor.load({}, today, "wednesday");
  const fields = Object.fromEntries(app.root.querySelectorAll("[data-exercise]").map((card) => [
    card.dataset.exercise, card.querySelectorAll(".set-row")[0].querySelectorAll("[data-set-quantity]")
      .map(({ dataset }) => dataset.setQuantity)
  ]));
  assert.deepEqual(fields, { "quad-set": ["durationSeconds"], "shoulder-blade-set": ["durationSeconds"],
    "shoulder-internal-rotation-hold": ["durationSeconds"], [slideId]: ["reps"] });
  app.root.querySelector("[data-set-quantity]").value = "8";
  assert.equal(editor.read().wednesday["quad-set"][0].durationSeconds, 8);
});

test("the public catalog keeps old workout and CSV IDs through an offline reload", () => {
  const { listing, FitnessLibrary: library, FitnessWorkoutCsv: csv, FitnessWorkoutCsvMerge: merge } =
    offlineCatalogFixture("workout-csv.js", "workout-csv-merge.js");
  const retired = "openactivity-lib-1775591936138-we2udo";
  const alias = "openactivity-lib-1788127154785-e8w69v";
  const canonical = "openbody-pull-up-band-assisted-3e8addc4e3";
  const archivedName = listing.retired[retired];
  const canonicalName = listing.exercises.find(({ id }) => id === canonical).name;
  assert.ok(archivedName);
  assert.equal(listing.redirects[alias], canonical);

  const date = "2026-03-02";
  const sets = {
    [retired]: [{ durationSeconds: 30, resistance: "external-load", load: 12, unit: "kg", setup: "Synthetic load note" }],
    [alias]: [{ reps: 6, resistance: "band-2", rir: 2, setup: "Synthetic band note" }]
  };
  const workouts = { monday: sets };
  const records = { [date]: { workouts } };
  const routine = { id: "routine-a", name: "Historical training", exercises: [
    { exerciseId: retired, sets: 1, reps: 10 }, { exerciseId: alias, sets: 1, reps: 6 }
  ] };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  const portable = library.makePlanExport(plan);
  const offline = JSON.parse(JSON.stringify(library.offlineExerciseList(plan, { [date]: workouts }, listing, true)));
  assert.equal(offline.retired[retired], archivedName);
  assert.equal(offline.redirects[alias], canonical);
  assert.equal(offline.entries.some(([id]) => id === retired || id === alias), false);
  library.loadOfflinePlan(portable, offline);
  assert.equal(library.getExercise(retired).archived, true);
  assert.equal(library.getExercise(retired).trackingType, "weight_reps");
  assert.equal(library.getExercise(alias).id, canonical);
  assert.equal(library.quickExerciseSearch(archivedName).some(({ id }) => id === retired), false);
  assert.equal(library.workoutCsvExercises().some(({ id }) => id === retired || id === alias), false);
  assert.deepEqual(Array.from(library.planned(date).routine.exercises, ({ exerciseId }) => exerciseId), [retired, alias]);

  const app = scheduleFixture();
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load(workouts, date, "monday");
  const cards = app.root.querySelectorAll("[data-exercise]");
  assert.deepEqual(cards.map((card) => [card.dataset.exercise, card.querySelector("h3").textContent]), [
    [retired, archivedName], [alias, canonicalName]
  ]);
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())), workouts);

  const serialized = csv.serialize(records, (id) => library.getExercise(id).name);
  const parsed = csv.parse(serialized);
  assert.deepEqual(Array.from(parsed.issues), []);
  assert.deepEqual(Array.from(parsed.groups, ({ exerciseId, exerciseName }) => [exerciseId, exerciseName]), [
    [retired, archivedName], [alias, canonicalName]
  ]);
  const review = merge.preview(parsed, {}, library.workoutCsvExercises());
  assert.deepEqual(Array.from(review.groups, ({ status }) => status), ["new", "new"]);
  const restored = merge.mergeSelected({}, review.groups);
  assert.deepEqual(JSON.parse(JSON.stringify(restored.updates)), records);

  // Compact vaults written before the optional property still unlock.
  const { retired: _retiredNames, retired_tracking: _retiredTracking, ...olderOffline } = offline;
  library.loadOfflinePlan(portable, olderOffline);
  assert.equal(library.getExercise(retired).archived, true);
  assert.notEqual(library.getExercise(retired).name, archivedName);
  assert.equal(library.getExercise(retired).trackingType, undefined);
  assert.equal(library.getExercise(alias).name, canonicalName);
});

test("lunge replacements preserve old set and plan IDs in the offline editor and CSV round trip", () => {
  const { listing, FitnessLibrary: library, FitnessWorkoutCsv: csv, FitnessWorkoutCsvMerge: merge } =
    offlineCatalogFixture("workout-csv.js", "workout-csv-merge.js");
  const date = "2026-03-02";
  const forward = "fitnesslog-alternating-forward-lunge";
  const walking = "openbody-lunge-barbell-walking-b3828ccacc";
  const movements = [
    ["oedb-984", forward, { reps: 12, resistance: "bodyweight", side: "left" }],
    ["oedb-1324", "oedb-1324", { reps: 10, resistance: "bodyweight" }],
    ["openactivity-lib-1788127150848-3p7f4b", forward, { reps: 8, resistance: "bodyweight", side: "right" }],
    ["oedb-1830", "fitnesslog-barbell-reverse-lunge", { reps: 6, resistance: "external-load", load: 27.5, unit: "kg", side: "right" }],
    ["oedb-802", walking, { reps: 7, resistance: "external-load", load: 55, unit: "lb" }],
    [walking, walking, { reps: 9, resistance: "external-load", load: 60, unit: "lb", side: "left" }]
  ];
  const ids = movements.map(([id]) => id);
  const workouts = { monday: Object.fromEntries(movements.map(([id, , set]) => [id, [{ ...set, setup: "Synthetic set note" }]])) };
  const journal = { [date]: { workouts } };
  const routine = { id: "routine-a", name: "Historical training", exercises: ids.map((exerciseId) => ({
    exerciseId, sets: 1, reps: 6
  })) };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  const offline = JSON.parse(JSON.stringify(library.offlineExerciseList(plan, { [date]: workouts }, listing, true)));
  library.loadOfflinePlan(library.makePlanExport(plan), offline);
  assert.deepEqual(Array.from(library.planned(date).routine.exercises, ({ exerciseId }) => exerciseId), ids);

  const app = scheduleFixture();
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load(workouts, date, "monday");
  const cards = app.root.querySelectorAll("[data-exercise]");
  assert.deepEqual(cards.map(({ dataset }) => dataset.exercise), ids);
  for (const [index, [id, canonical, set]] of movements.entries()) {
    const entry = library.getExercise(id);
    assert.equal(entry.id, canonical);
    assert.equal(entry.archived === true, id === "oedb-1324");
    assert.equal(cards[index].querySelector("h3").textContent, entry.name);
    assert.equal(cards[index].querySelector(".set-load").disabled, set.resistance === "bodyweight");
  }
  assert.equal(library.getExercise("oedb-1324").name, "Bodyweight Lunge");
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())), workouts);
  const data = csv.parse(csv.serialize(journal, (id) => library.getExercise(id).name));
  assert.deepEqual(Array.from(data.issues), []);
  assert.deepEqual(Array.from(data.groups, ({ exerciseId }) => exerciseId).sort(), [...ids].sort());
  const review = merge.preview(data, {}, library.workoutCsvExercises());
  assert.deepEqual(Array.from(review.groups, ({ status }) => status), ids.map(() => "new"));
  assert.deepEqual(JSON.parse(JSON.stringify(merge.mergeSelected({}, review.groups).updates)), journal);
});

test("archived swim plans keep the saved side, time and distance without choosing a board variant", () => {
  const { listing, FitnessLibrary: library, FitnessWorkoutCsv: csv, FitnessWorkoutCsvMerge: merge } =
    offlineCatalogFixture("workout-csv.js", "workout-csv-merge.js");
  const date = "2026-03-02";
  const history = "oedb-2484";
  const board = "fitnesslog-kickboard-side-kick-breathing";
  const bobbing = "oedb-2486";
  const ids = [history, board, bobbing];
  const routine = { id: "routine-a", name: "Fixture swim", exercises: ids.map((exerciseId) => ({
    exerciseId, sets: 1, reps: 1, durationSeconds: 30
  })) };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  const workouts = { monday: {
    [history]: [{ durationSeconds: 80, distanceMeters: 75.5, side: "left", resistance: "bodyweight", setup: "Board optional" }],
    [board]: [{ durationSeconds: 90, distanceMeters: 100, side: "right", resistance: "bodyweight", setup: "One-hand board" }],
    [bobbing]: [{ durationSeconds: 24, resistance: "bodyweight", setup: "Recorded drill" }]
  } };
  const snapshot = JSON.parse(JSON.stringify(library.offlineExerciseList(plan, { [date]: workouts }, listing, true)));
  library.loadOfflinePlan(library.makePlanExport(plan), snapshot);
  assert.equal(library.getExercise(history).name, "Side-Kick Breathing with Kickboard");
  assert.equal(library.getExercise(history).archived, true);
  assert.deepEqual(Array.from(library.planned(date).routine.exercises, ({ exerciseId }) => exerciseId), ids);

  const app = scheduleFixture();
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load(workouts, date, "monday");
  const [archived, , timed] = app.root.querySelectorAll("[data-exercise]");
  assert.equal(archived.querySelector(".set-side").value, "left");
  assert.equal(archived.querySelector(".set-distance").valueAsNumber, 75.5);
  assert.equal(timed.querySelector(".set-distance"), undefined);
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())), workouts);
  const journal = { [date]: { workouts } };
  const data = csv.parse(csv.serialize(journal, (id) => library.getExercise(id).name));
  assert.deepEqual(Array.from(data.issues), []);
  const review = merge.preview(data, {}, library.workoutCsvExercises());
  assert.deepEqual(JSON.parse(JSON.stringify(merge.mergeSelected({}, review.groups).updates)), journal);
});

test("equipment replacements keep distance, load, and original exercise IDs in offline workouts and CSV", () => {
  const { listing, FitnessLibrary: library, FitnessWorkoutCsv: csv, FitnessWorkoutCsvMerge: merge } =
    offlineCatalogFixture("workout-csv.js", "workout-csv-merge.js");
  const date = "2026-03-02";
  const entries = [
    ["oedb-1204", "oedb-624", { durationSeconds: 240, distanceMeters: 1730, resistance: "external-load", load: 5, unit: "kg" }],
    ["oedb-1752", "oedb-1707", { reps: 12, resistance: "external-load", load: 7.5, unit: "kg", side: "left" }],
    ["oedb-1753", "oedb-1807", { reps: 10, resistance: "external-load", load: 15, unit: "lb", side: "right" }],
    ["oedb-1807", "oedb-1807", { reps: 11, resistance: "external-load", load: 7.5, unit: "kg", side: "left" }],
    ["oedb-1935", "fitnesslog-machine-belt-squat", { reps: 8, resistance: "external-load", load: 55, unit: "kg" }]
  ];
  const ids = entries.map(([id]) => id);
  const monday = Object.fromEntries(entries.map(([id, , set]) => [id, [{ ...set, setup: "Synthetic set note" }]]));
  const workouts = { monday };
  const journal = { [date]: { workouts } };
  const routine = { id: "routine-a", name: "Historical training", exercises: ids.map((exerciseId) => ({
    exerciseId, sets: 1, reps: 6
  })) };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  const offline = JSON.parse(JSON.stringify(library.offlineExerciseList(plan, { [date]: workouts }, listing, true)));
  library.loadOfflinePlan(library.makePlanExport(plan), offline);
  assert.deepEqual(Array.from(library.planned(date).routine.exercises, ({ exerciseId }) => exerciseId), ids);

  const app = scheduleFixture();
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load(workouts, date, "monday");
  const cards = app.root.querySelectorAll("[data-exercise]");
  assert.deepEqual(cards.map(({ dataset }) => dataset.exercise), ids);
  for (const [index, [id, canonical]] of entries.entries()) {
    const item = library.getExercise(id);
    assert.equal(item.id, canonical);
    assert.equal(item.loadMode, index === 0 ? "bodyweight" : "external");
    assert.equal(cards[index].querySelector("h3").textContent, item.name);
    assert.deepEqual(cards[index].querySelectorAll("[data-set-quantity]").map(({ dataset }) => dataset.setQuantity),
      index === 0 ? ["durationSeconds", "distanceMeters"] : ["reps"]);
  }
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())), workouts);
  const data = csv.parse(csv.serialize(journal, (id) => library.getExercise(id).name));
  assert.deepEqual(Array.from(data.issues), []);
  assert.deepEqual(Array.from(data.groups, ({ exerciseId }) => exerciseId).sort(), [...ids].sort());
  const review = merge.preview(data, {}, library.workoutCsvExercises());
  assert.deepEqual(Array.from(review.groups, ({ status }) => status), ids.map(() => "new"));
  assert.deepEqual(JSON.parse(JSON.stringify(merge.mergeSelected({}, review.groups).updates)), journal);
});

test("the historical spider curl keeps its routine and set identity outside exercise search", () => {
  const { listing, FitnessLibrary: library, FitnessWorkoutCsv: csv, FitnessWorkoutCsvMerge: merge } =
    offlineCatalogFixture("workout-csv.js", "workout-csv-merge.js");
  const date = "2026-03-02";
  const retired = "oedb-1931";
  const active = "oedb-1465";
  const workouts = { monday: {
    [retired]: [{ reps: 8, resistance: "external-load", load: 12, unit: "kg", setup: "Fixture bench" }],
    [active]: [{ reps: 6, resistance: "external-load", load: 15, unit: "kg", setup: "Fixture incline" }]
  } };
  const journal = { [date]: { workouts } };
  const routine = { id: "history-curls", name: "Fixture curl history", exercises: [retired, active].map((exerciseId) => ({
    exerciseId, sets: 2, reps: 8
  })) };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  const offline = JSON.parse(JSON.stringify(library.offlineExerciseList(plan, journal, listing, true)));
  library.loadOfflinePlan(library.makePlanExport(plan), offline);
  const historical = library.getExercise(retired);
  assert.equal(historical.id, retired);
  assert.equal(historical.name, "Dumbbell Spider Curl");
  assert.equal(historical.trackingType, "weight_reps");
  assert.equal(historical.loadMode, "external");
  assert.equal(historical.archived, true);
  const search = library.quickExerciseSearch("Dumbbell Spider Curl");
  assert.ok(search.some(({ id }) => id === active));
  assert.ok(search.every(({ id }) => id !== retired));
  assert.deepEqual(Array.from(library.planned(date).routine.exercises, ({ exerciseId }) => exerciseId), [retired, active]);

  const app = scheduleFixture();
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load(workouts, date, "monday");
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())), workouts);
  const parsed = csv.parse(csv.serialize(journal, (id) => library.getExercise(id).name));
  assert.deepEqual(Array.from(parsed.issues), []);
  const review = merge.preview(parsed, {}, library.workoutCsvExercises());
  assert.deepEqual(JSON.parse(JSON.stringify(merge.mergeSelected({}, review.groups).updates)), journal);
});

test("the historical Cossack Squat stays separate from the searchable bodyweight listing", () => {
  const { listing, FitnessLibrary: library, FitnessWorkoutCsv: csv, FitnessWorkoutCsvMerge: merge } =
    offlineCatalogFixture("workout-csv.js", "workout-csv-merge.js");
  const date = "2026-03-02";
  const retired = "oedb-1948";
  const active = "oedb-1407";
  const workouts = { monday: {
    [retired]: [{ reps: 6, resistance: "bodyweight", side: "left", setup: "Historical set note" }],
    [active]: [{ reps: 9, resistance: "bodyweight", side: "right", setup: "Lateral squat" }]
  } };
  const journal = { [date]: { workouts } };
  const routine = { id: "history-squats", name: "Fixture squat history", exercises: [retired, active].map((exerciseId) => ({
    exerciseId, sets: 2, reps: 8
  })) };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  const offline = JSON.parse(JSON.stringify(library.offlineExerciseList(plan, journal, listing, true)));
  library.loadOfflinePlan(library.makePlanExport(plan), offline);
  const historical = library.getExercise(retired);
  assert.equal(historical.id, retired);
  assert.equal(historical.name, "Cossack Squat");
  assert.equal(historical.trackingType, "bodyweight_reps");
  assert.equal(historical.loadMode, "bodyweight");
  assert.equal(historical.archived, true);
  const search = library.quickExerciseSearch("Cossack Squat");
  assert.ok(search.some(({ id }) => id === active));
  assert.ok(search.every(({ id }) => id !== retired));
  assert.deepEqual(Array.from(library.planned(date).routine.exercises, ({ exerciseId }) => exerciseId), [retired, active]);

  const app = scheduleFixture();
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load(workouts, date, "monday");
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())), workouts);
  const parsed = csv.parse(csv.serialize(journal, (id) => library.getExercise(id).name));
  assert.deepEqual(Array.from(parsed.issues), []);
  const review = merge.preview(parsed, {}, library.workoutCsvExercises());
  assert.deepEqual(JSON.parse(JSON.stringify(merge.mergeSelected({}, review.groups).updates)), journal);
});

test("fresh workout days keep the measurement and load fields for saved legacy IDs", () => {
  const { listing, FitnessLibrary: library } = offlineCatalogFixture();
  const timed = "openactivity-lib-1787797556396-9ichtq";
  const timedLoad = "openactivity-lib-1788127156480-scccp9";
  const distance = "openactivity-lib-1772519902674-jdjkxi";
  const weighted = "openactivity-lib-1774910663899-yw2hnq";
  const assisted = "openactivity-lib-1788215814609-tvj2mn";
  const catCow = "oedb-1938";
  const neckRotations = "oedb-1943";
  const tracking = [
    [timed, "time", "bodyweight", ["durationSeconds"]],
    [timedLoad, "time_weight", "external", ["durationSeconds"]],
    [distance, "distance_time", "bodyweight", ["durationSeconds", "distanceMeters"]],
    [weighted, "weight_reps", "external", ["reps"]],
    [assisted, "weight_reps", "assisted", ["reps"]],
    [catCow, "bodyweight_reps", "bodyweight", ["reps"]],
    [neckRotations, "bodyweight_reps", "bodyweight", ["reps"]]
  ];
  const ids = tracking.map(([id]) => id);
  const routine = { id: "routine-a", name: "Historical training", exercises: ids.map((exerciseId) => ({
    exerciseId, sets: 1, reps: 6, ...(exerciseId === timed && { durationSeconds: 30 })
  })) };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  const portable = library.makePlanExport(plan);
  const previous = { monday: {
    [timed]: [{ durationSeconds: 20, resistance: "bodyweight", setup: "Synthetic timing" }],
    [timedLoad]: [{ durationSeconds: 35, resistance: "external-load", load: 12, unit: "kg", setup: "Fixture carry" }],
    [distance]: [{ durationSeconds: 180, distanceMeters: 560, resistance: "bodyweight", setup: "Fixture route" }],
    [weighted]: [{ reps: 8, resistance: "external-load", load: 50, unit: "kg", setup: "Fixture machine" }],
    [assisted]: [{ reps: 5, resistance: "external-load", load: 25, unit: "kg", setup: "Fixture assistance" }],
    [catCow]: [{ reps: 8, resistance: "bodyweight", setup: "Fixture repetitions" }],
    [neckRotations]: [{ reps: 4, resistance: "bodyweight", setup: "Fixture rotations" }]
  } };
  const oldDate = "2026-03-02";
  const date = "2026-03-09";
  const snapshot = JSON.parse(JSON.stringify(library.offlineExerciseList(plan, { [oldDate]: previous }, listing, true)));
  assert.deepEqual(Object.keys(snapshot.retired_tracking).sort(), Object.keys(listing.retired_tracking).sort());
  assert.equal(snapshot.redirects[assisted], "oedb-1372");
  assert.equal(snapshot.redirects[neckRotations], "fitnesslog-neck-controlled-articular-rotations");
  library.loadOfflinePlan(portable, snapshot);
  const app = scheduleFixture();
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine });
  app.dates.set(oldDate, { routine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load({}, date, "monday", false, { [oldDate]: { workouts: previous } });
  const cards = app.root.querySelectorAll("[data-exercise]");
  assert.deepEqual(cards.map(({ dataset }) => dataset.exercise), ids);
  for (const [index, [id, trackingType, loadMode, expectedFields]] of tracking.entries()) {
    const exercise = library.getExercise(id);
    const card = cards[index];
    const quantities = card.querySelectorAll("[data-set-quantity]");
    const usesLoad = loadMode !== "bodyweight";
    assert.equal(exercise.trackingType, trackingType, id);
    assert.equal(exercise.loadMode, loadMode, id);
    assert.equal(exercise.loaded, usesLoad, id);
    assert.equal(exercise.archived === true, !Object.hasOwn(snapshot.redirects, id), id);
    assert.deepEqual(quantities.map(({ dataset }) => dataset.setQuantity), expectedFields, id);
    assert.ok(quantities.every(({ value }) => value === ""), id);
    assert.equal(card.querySelector(".set-resistance").value, usesLoad ? "external-load" : "bodyweight", id);
    assert.equal(card.querySelector(".set-load").disabled, !usesLoad, id);
    assert.equal(card.querySelector(".set-load").value, "", id);
  }
  assert.ok(Object.values(editor.read()).every((slot) => Object.values(slot).every((sets) => !sets.length)));
  editor.load(previous, oldDate, "monday");
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())), previous);
  assert.deepEqual(Array.from(library.planned(date).routine.exercises, ({ exerciseId }) => exerciseId), ids);
  assert.equal(library.makePlanExport(plan), portable);

  // An older compact snapshot may have historical labels and lack tracking defaults.
  const { retired_tracking: _retiredTracking, ...olderSnapshot } = snapshot;
  library.loadOfflinePlan(portable, olderSnapshot);
  assert.equal(library.getExercise(timed).archived, true);
  assert.equal(library.getExercise(timed).name, listing.retired[timed]);
  assert.equal(library.getExercise(timed).trackingType, undefined);
  assert.equal(library.getExercise(assisted).loadMode, "assisted");
});

test("band-only catalog sets start at Band 1 without changing saved resistance or weight-assisted setups", () => {
  const { listing, FitnessLibrary: library } = offlineCatalogFixture("workouts.js");
  const band = "fitnesslog-kneeling-band-lat-pulldown";
  const assistedPullUp = "openbody-pull-up-band-assisted-3e8addc4e3";
  const timed = "fitnesslog-standing-band-pallof-hold";
  const defaults = [
    [band, "band-1"],
    ["fitnesslog-partner-band-anti-rotation-squat", "band-1"],
    ["fitnesslog-band-side-plank-row", "band-1"],
    ["openbody-good-morning-band-cc23bdd62f", "band-1"],
    [assistedPullUp, "band-1"],
    [timed, "band-1"],
    ["single-arm-band-row", "band-1"],
    ["oedb-1870", "bodyweight"], // The band can support a stretch rather than add resistance.
    ["oedb-2522", "bodyweight"], // An explicitly variable entry keeps its existing default.
    ["openbody-bench-press-barbell-bands-e738217248", "external-load"],
    ["fitnesslog-band-dumbbell-bench-press", "external-load"],
    ["oedb-1372", "external-load"],
    ["oedb-1929", "external-load"]
  ];
  const routine = { id: "routine-a", name: "Fixture resistance", exercises: defaults.map(([exerciseId]) => ({
    exerciseId, sets: 1, reps: 8
  })) };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  const exported = library.makePlanExport(plan);
  const snapshot = JSON.parse(JSON.stringify(library.offlineExerciseList(plan, {}, listing, true)));
  library.loadOfflinePlan(exported, snapshot);
  const app = scheduleFixture();
  const date = "2026-03-02";
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  const card = (id) => app.root.querySelectorAll("[data-exercise]").find(({ dataset }) => dataset.exercise === id);
  editor.load({}, date, "monday");
  for (const [id, resistance] of defaults) {
    assert.equal(card(id).querySelector(".set-resistance").value, resistance, id);
    assert.equal(card(id).querySelector(".set-load").disabled, resistance !== "external-load", id);
  }
  assert.equal(card(timed).querySelector(".set-reps"), undefined);
  assert.ok(card(timed).querySelector(".set-duration"));

  const starts = { slot: "monday", exercises: [{ exerciseId: band, name: library.getExercise(band).name }] };
  editor.load({}, date, "monday", false, {}, starts);
  assert.equal(card(band).querySelector(".set-resistance").value, "band-1");
  assert.deepEqual(card(band).querySelector(".set-resistance").options.map(({ value }) => value), [
    "bodyweight", "external-load", "band-1", "band-2", "band-3", "band-4", "band-5"
  ]);
  const sets = [
    { reps: 8, resistance: "external-load", load: 10, unit: "kg", setup: "Measured tension" },
    { reps: 9, resistance: "band-3", setup: "Long band" }
  ];
  const saved = { monday: {
    [band]: sets,
    [assistedPullUp]: [{ reps: 6, resistance: "band-2", setup: "Long loop" }]
  } };
  editor.load(saved, date, "monday", false, {}, starts);
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())), saved);
  card(band).querySelector(".daily-add-set").listeners.get("click")();
  assert.equal(card(band).querySelectorAll(".set-resistance").at(-1).value, "band-3");

  const olderSnapshot = JSON.parse(JSON.stringify(library.offlineExerciseList(plan, {}, listing)));
  library.loadOfflinePlan(exported, olderSnapshot);
  editor.load({}, date, "monday", false, {}, starts);
  assert.equal(card(band).querySelector(".set-resistance").value, "external-load");
  editor.load(saved, date, "monday", false, {}, starts);
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())), saved);
});

test("planned resistance cues and defaults preserve zero, start with blank quantities, and produce no automatic draft or record", () => {
  const storage = new Map();
  const { dates, plan, root, picker, logger, draft } = scheduleFixture({
    sessionStorage: { getItem: (key) => storage.get(key), setItem: (key, value) => storage.set(key, value) }
  });
  const today = "2026-03-04";
  const tomorrow = "2026-03-05";
  const weight = { resistance: "external-load", load: 0, unit: "lb" };
  const band = { resistance: "band-3" };
  const routine = { id: "planned-resistance", name: "Planned resistance", exercises: [
    { exerciseId: "push-up", sets: 2, reps: 8, targetResistance: weight },
    { exerciseId: "squat", sets: 1, reps: 10, targetResistance: band },
    { exerciseId: "dip", sets: 1, reps: 8, targetResistance: { resistance: "bodyweight" } }
  ] };
  dates.set(today, { routine });
  dates.set(tomorrow, { routine });
  const editor = logger.editor(root, picker, () => {});
  const cues = () => root.querySelectorAll(".exercise-target-resistance").map(({ textContent }) => textContent);
  const targets = plan.sessionFor("wednesday", today).exercises.map(({ targetResistance }) => targetResistance);
  assert.deepEqual([...targets], [weight, band, { resistance: "bodyweight" }]);
  editor.load({}, tomorrow, "thursday", true);
  const expectedCues = ["Planned resistance: 0 lb", "Planned resistance: Band 3", "Planned resistance: Bodyweight"];
  assert.deepEqual(cues(), expectedCues);
  assert.equal(root.querySelectorAll(".set-row").length, 0);

  editor.load({}, today, "wednesday");
  assert.deepEqual(cues(), expectedCues);
  const [pushUp, squat] = root.querySelectorAll("[data-exercise]");
  assert.equal(pushUp.querySelector(".set-resistance").value, "external-load");
  assert.equal(pushUp.querySelector(".set-load-fields").hidden, false);
  assert.equal(pushUp.querySelector(".set-load").valueAsNumber, 0);
  assert.equal(pushUp.querySelector(".set-load-unit").value, "lb");
  assert.equal(squat.querySelector(".set-resistance").value, "band-3");
  pushUp.querySelector(".daily-add-set").listeners.get("click")();
  assert.deepEqual(pushUp.querySelectorAll(".set-reps").map(({ value }) => value), ["", "", ""]);
  assert.equal(draft.changed({}, editor.snapshotDraft().workouts), false);
  assert.equal(Object.keys(editor.read({ omitEmpty: true }).wednesday).length, 0);

  const edited = pushUp.querySelectorAll(".set-row").at(-1);
  edited.querySelector(".set-load").value = "6.25";
  edited.querySelector(".set-load-unit").value = "kg";
  pushUp.querySelector(".daily-add-set").listeners.get("click")();
  const copied = pushUp.querySelectorAll(".set-row").at(-1);
  assert.equal(copied.querySelector(".set-load").valueAsNumber, 6.25);
  assert.equal(copied.querySelector(".set-load-unit").value, "kg");
  assert.equal(copied.querySelector(".set-reps").value, "");

  const snapshot = editor.snapshotDraft();
  assert.equal(draft.changed({}, snapshot.workouts), true);
  assert.equal(draft.save({ ...snapshot, date: today, revision: 1, zone: "UTC" }), true);
  const recovered = draft.read();
  const { "push-up": recoveredSets } = recovered.workouts.wednesday;
  assert.equal(recoveredSets.length, 2);
  assert.equal(recoveredSets[0].load, 6.25);
  editor.restoreDraft(recovered.workouts, recovered.selected);
  assert.deepEqual(root.querySelectorAll(".set-load-unit").slice(0, 2).map(({ value }) => value), ["kg", "kg"]);
  assert.deepEqual(root.querySelectorAll(".set-load").slice(0, 2).map(({ valueAsNumber }) => valueAsNumber), [6.25, 6.25]);
  assert.equal(Object.keys(editor.read({ omitEmpty: true }).wednesday).length, 0);
  editor.load({}, today, "wednesday");
  root.querySelector(".set-reps").value = "7";
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read({ omitEmpty: true }).wednesday["push-up"])), [
    { resistance: "external-load", setup: "", reps: 7, load: 0, unit: "lb" }
  ]);
});

function fixtureSetPlan(app, date, exercises) {
  app.dates.set(date, { routine: { id: "planned-by-set", name: "Planned sets", exercises } });
  const sessionFor = app.plan.sessionFor;
  app.plan.sessionFor = (day, targetDate) => {
    const session = sessionFor(day, targetDate);
    if (!session) return session;
    return { ...session, exercises: session.exercises.map((exercise) => {
      const { setTargets } = exercises.find(({ exerciseId }) => exerciseId === exercise.id) ?? {};
      return setTargets ? { ...exercise, setTargets } : exercise;
    }) };
  };
}

const pressSetPlan = {
  exerciseId: "planned-press", sets: 4, reps: 8,
  targetResistance: { resistance: "external-load", load: 12, unit: "kg" },
  setTargets: [
    { setNumber: 1, reps: 12, targetResistance: { resistance: "external-load", load: 0, unit: "kg" } },
    { setNumber: 2, targetResistance: { resistance: "band-2" } },
    { setNumber: 3, reps: 6, targetResistance: { resistance: "external-load", load: 25, unit: "lb" } }
  ]
};

test("per-set workout hints and previews use inherited settings without logging quantities", () => {
  const app = scheduleFixture();
  const tomorrow = "2026-03-05";
  fixtureSetPlan(app, tomorrow, [pressSetPlan]);
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load({}, tomorrow, "thursday", true);
  const preview = app.root.querySelector(".planned-set-targets");
  assert.equal(preview.tag, "ol");
  assert.equal(preview.getAttribute("aria-label"), "Planned sets for planned-press");
  assert.deepEqual(preview.children.map(({ textContent }) => textContent), [
    "Set 1: 12 reps · 0 kg", "Set 2: 8 reps · Band 2", "Set 3: 6 reps · 25 lb", "Set 4: 8 reps · 12 kg"
  ]);
  assert.equal(app.root.querySelectorAll(".set-row").length, 0);

  editor.load({}, tomorrow, "thursday");
  const rows = app.root.querySelectorAll(".set-row");
  assert.equal(app.root.querySelector(".planned-set-targets"), undefined);
  assert.equal(app.root.querySelector(".exercise-target-resistance"), undefined);
  assert.deepEqual(rows.map((row) => row.querySelector(".set-planned-target").textContent), [
    "Target: 12 reps · 0 kg", "Target: 8 reps · Band 2", "Target: 6 reps · 25 lb", "Target: 8 reps · 12 kg"
  ]);
  assert.deepEqual(rows.map((row) => row.querySelector(".set-reps").value), ["", "", "", ""]);
  assert.deepEqual(rows.map((row) => row.querySelector(".set-resistance").value), ["external-load", "band-2", "external-load", "external-load"]);
  assert.deepEqual(rows.map((row) => row.querySelector(".set-load").value), [0, "", 25, 12]);
  assert.equal(rows[2].querySelector(".set-load-unit").value, "lb");
  assert.equal(rows[0].querySelector(".set-reps").getAttribute("aria-describedby"), rows[0].querySelector(".set-planned-target").id);
  assert.equal(app.draft.changed({}, editor.snapshotDraft().workouts), false);
  assert.deepEqual(Object.keys(editor.read({ omitEmpty: true }).thursday), []);
});

test("renumbering refreshes positional targets and leaves entered resistance and quantities on their rows", () => {
  const app = scheduleFixture();
  const today = "2026-03-04";
  fixtureSetPlan(app, today, [pressSetPlan]);
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load({}, today, "wednesday");

  const [removed, automatic, edited, measured] = app.root.querySelectorAll(".set-row");
  edited.querySelector(".set-load").value = "19";
  edited.querySelector(".set-load").dispatchEvent(new Event("input"));
  edited.querySelector(".set-note").value = "Keep while editing";
  measured.querySelector(".set-reps").value = "9";
  measured.querySelector(".set-reps").dispatchEvent(new Event("input"));
  removed.querySelector(".set-remove").dispatchEvent(new Event("click"));

  assert.equal(automatic.querySelector(".set-resistance").value, "external-load");
  assert.equal(automatic.querySelector(".set-load").valueAsNumber, 0);
  assert.equal(automatic.querySelector(".set-load-unit").value, "kg");
  assert.equal(edited.querySelector(".set-planned-target").textContent, "Target: 8 reps · Band 2");
  assert.equal(edited.querySelector(".set-load").valueAsNumber, 19);
  assert.equal(edited.querySelector(".set-load-unit").value, "lb");
  assert.equal(edited.querySelector(".set-note").value, "Keep while editing");
  assert.equal(measured.querySelector(".set-planned-target").textContent, "Target: 6 reps · 25 lb");
  assert.equal(measured.querySelector(".set-load").valueAsNumber, 12);
  assert.equal(measured.querySelector(".set-load-unit").value, "kg");
  assert.equal(measured.querySelector(".set-reps").valueAsNumber, 9);
  assert.equal(measured.querySelector(".set-reps").getAttribute("aria-describedby"), measured.querySelector(".set-planned-target").id);

  app.root.querySelector(".daily-add-set").dispatchEvent(new Event("click"));
  const added = app.root.querySelectorAll(".set-row").at(-1);
  assert.equal(added.querySelector(".set-planned-target").textContent, "Target: 8 reps · 12 kg");
  assert.equal(added.querySelector(".set-reps").value, "");
  assert.equal(added.querySelector(".set-load").valueAsNumber, 12);
  const actual = JSON.parse(JSON.stringify(editor.read({ omitEmpty: true }).wednesday["planned-press"]));
  assert.deepEqual(actual, [{ resistance: "external-load", setup: "", reps: 9, load: 12, unit: "kg", plannedSetNumber: 3 }]);
});

test("skipping a prescribed set keeps later actuals, targets, compact indices, and previous values aligned", () => {
  const app = scheduleFixture();
  const today = "2026-03-04";
  fixtureSetPlan(app, today, [pressSetPlan]);
  const editor = app.logger.editor(app.root, app.picker, () => {});
  const row = () => app.root.querySelectorAll(".set-row");
  const plain = (value) => JSON.parse(JSON.stringify(value));
  const values = () => row().map((item) => item.querySelector(".set-reps").value);
  const read = () => plain(editor.read({ omitEmpty: true }));

  editor.load({}, today, "wednesday");
  row()[2].querySelector(".set-reps").value = "7";
  const saved = read();
  assert.deepEqual(saved, { wednesday: { "planned-press": [
    { resistance: "external-load", setup: "", reps: 7, load: 25, unit: "lb", plannedSetNumber: 3 }
  ] } });
  const earlier = { "2026-03-03": { workouts: saved } };
  editor.load(saved, today, "wednesday", false, earlier);
  assert.deepEqual(values(), ["", "", 7, ""]);
  assert.match(row()[2].querySelector(".set-planned-target").textContent, /6 reps · 25 lb/);
  assert.match(row()[2].querySelector(".set-previous").textContent, /7 reps/);
  assert.equal(row()[0].querySelector(".set-previous").hidden, true);
  app.root.querySelector(".exercise-history-open").dispatchEvent(new Event("click"));
  assert.match(app.body.querySelector(".workout-history-set").textContent, /^Planned set 3/);
  app.body.querySelector(".workout-history-close").dispatchEvent(new Event("click"));
  row()[2].scrollIntoView = ({ block }) => assert.equal(block, "center");
  assert.equal(editor.focusSavedSet("planned-press", 1), true);
  assert.equal(app.focused, row()[2]);
  row()[0].querySelector(".set-remove").dispatchEvent(new Event("click"));
  assert.deepEqual(read(), saved);
  assert.deepEqual(values(), ["", "", 7, ""]);

  // An unpositioned external append fills the first vacant row without changing its compact index.
  saved.wednesday["planned-press"].push({ resistance: "bodyweight", setup: "", reps: 8 });
  editor.load(saved, today, "wednesday", false, earlier);
  assert.deepEqual(values(), [8, "", 7, ""]);
  assert.deepEqual(read(), saved);
});

test("saved positions and compact set links survive removing a routine's numbered targets", () => {
  const app = scheduleFixture();
  const today = "2026-03-04";
  const slot = "wednesday";
  const exercise = "planned-press";
  fixtureSetPlan(app, today, [{ exerciseId: exercise, sets: 3, reps: 8 }]);
  const editor = app.logger.editor(app.root, app.picker, () => {});
  const savedSet = { resistance: "bodyweight", reps: 9, plannedSetNumber: 3, note: "Saved set note" };
  const history = { "2026-03-03": { workouts: { tuesday: { [exercise]: [
    { resistance: "bodyweight", reps: 6, plannedSetNumber: 2 }
  ] } } } };
  editor.load({ [slot]: { [exercise]: [savedSet] } }, today, slot, false, history);
  const rows = () => app.root.querySelectorAll(".set-row");
  const values = () => rows().map((row) => row.querySelector(".set-reps").value);
  assert.deepEqual(values(), ["", "", 9]);
  assert.equal(rows()[0].querySelector(".set-planned-target"), undefined);
  assert.equal(rows()[0].querySelector(".set-previous").hidden, true);
  assert.match(rows()[1].querySelector(".set-previous").textContent, /6 reps/);
  rows()[0].querySelector(".set-remove").dispatchEvent(new Event("click"));
  assert.deepEqual(values(), ["", "", 9]);
  assert.equal(rows()[2].querySelector(".set-note").value, "Saved set note");
  rows()[2].scrollIntoView = () => {};
  assert.equal(editor.focusSavedSet(exercise, 1), true);
  assert.equal(app.focused, rows()[2]);
  assert.equal(rows()[2].getAttribute("aria-label"), "planned-press planned set 3");

  rows()[1].querySelector(".set-reps").value = "13";
  const changed = JSON.parse(JSON.stringify(editor.read({ omitEmpty: true })));
  assert.deepEqual(changed[slot][exercise], [
    { ...savedSet, setup: "" }, { resistance: "bodyweight", setup: "", reps: 13, plannedSetNumber: 2 }
  ]);
  editor.load(changed, today, slot, false, history);
  assert.deepEqual(values(), ["", 13, 9]);
});

test("a Quick Workout keeps mixed compact and positioned sets when copying an earlier set", () => {
  const app = scheduleFixture();
  const today = "2026-03-04";
  const slot = "wednesday";
  const exercise = "floor-push-up";
  const quick = { slot, exercises: [{ exerciseId: exercise, name: "Regular floor push-up" }] };
  const editor = app.logger.editor(app.root, app.picker, () => {});
  const positioned = { resistance: "bodyweight", setup: "", reps: 9, plannedSetNumber: 3 };
  const compact = { resistance: "bodyweight", setup: "", reps: 6 };
  const previous = { resistance: "bodyweight", reps: 13, plannedSetNumber: 2, note: "Earlier note stays private to its row" };
  const history = { "2026-03-03": { workouts: { tuesday: { [exercise]: [previous] } } } };
  editor.load({ [slot]: { [exercise]: [positioned, compact] } }, today, slot, false, history, quick);
  const rows = () => app.root.querySelectorAll(".set-row");
  const reps = () => rows().map((row) => String(row.querySelector(".set-reps").value));
  assert.deepEqual(reps(), ["6", "", "9"]);
  rows()[0].scrollIntoView = () => {};
  assert.equal(editor.focusSavedSet(exercise, 2), true);
  assert.equal(app.focused, rows()[0]);
  assert.equal(rows()[0].getAttribute("aria-label"), "Regular floor push-up saved set 2");
  const copy = rows()[1].querySelector(".set-copy-previous");
  assert.equal(copy.hidden, false);
  copy.dispatchEvent(new Event("click"));
  assert.deepEqual(reps(), ["6", "13", "9"]);
  const changed = JSON.parse(JSON.stringify(editor.read({ omitEmpty: true })));
  assert.deepEqual(changed[slot][exercise], [
    positioned, compact, { resistance: "bodyweight", setup: "", reps: 13, plannedSetNumber: 2 }
  ]);
  editor.load(changed, today, slot, false, history, quick);
  assert.deepEqual(reps(), ["6", "13", "9"]);
});

test("sparse per-set drafts restore entered work and explicit resistance at their original positions", () => {
  const storage = new Map();
  const app = scheduleFixture({
    sessionStorage: { getItem: (key) => storage.get(key), setItem: (key, value) => storage.set(key, value) }
  });
  const today = "2026-03-04";
  fixtureSetPlan(app, today, [pressSetPlan]);
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load({}, today, "wednesday");
  const [, second, third] = app.root.querySelectorAll(".set-row");
  second.querySelector(".set-resistance").value = "bodyweight";
  second.querySelector(".set-resistance").dispatchEvent(new Event("change"));
  third.querySelector(".set-reps").value = "7";
  third.querySelector(".set-note").value = "Private draft note";
  third.querySelector(".set-setup").value = "Private setup";
  const snapshot = editor.snapshotDraft();
  assert.equal(app.draft.changed({}, snapshot.workouts), true);
  assert.equal(app.draft.save({ ...snapshot, date: today, revision: 1, zone: "UTC" }), true);
  for (const serialized of storage.values()) assert.doesNotMatch(serialized, /Private draft note|Private setup/);
  const recovered = app.draft.read();
  editor.restoreDraft(app.draft.materialize(recovered, {}), recovered.selected);
  const [blank, edited, actual] = app.root.querySelectorAll(".set-row");
  assert.equal(blank.querySelector(".set-load").valueAsNumber, 0);
  assert.equal(edited.querySelector(".set-resistance").value, "bodyweight");
  assert.equal(edited.querySelector(".set-planned-target").textContent, "Target: 8 reps · Band 2");
  assert.equal(actual.querySelector(".set-planned-target").textContent, "Target: 6 reps · 25 lb");
  assert.equal(actual.querySelector(".set-reps").valueAsNumber, 7);
  assert.equal(actual.querySelector(".set-load-unit").value, "lb");
});

test("compatible substitutes inherit set-specific quantities without carrying the original exercise's planned load", () => {
  const app = scheduleFixture();
  const today = "2026-03-04";
  const hold = { exerciseId: "hold", sets: 2, reps: 1, durationSeconds: 30, setTargets: [
    { setNumber: 1, durationSeconds: 20, targetResistance: { resistance: "band-2" } }
  ] };
  fixtureSetPlan(app, today, [pressSetPlan, hold]);
  app.exercises.set("hold", { trackingType: "time" });
  app.exercises.set("alternate-hold", { trackingType: "time_weight" });
  app.exercises.set("alternate-reps", { trackingType: "weight_reps" });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load({}, today, "wednesday", false, {}, null, { wednesday: {
    "planned-press": "alternate-reps", hold: "alternate-hold"
  } });
  const [press, timed] = app.root.querySelectorAll("[data-exercise]");
  assert.equal(press.dataset.exercise, "alternate-reps");
  assert.deepEqual(press.querySelectorAll(".set-planned-target").map(({ textContent }) => textContent), [
    "Target: 12 reps", "Target: 8 reps", "Target: 6 reps", "Target: 8 reps"
  ]);
  assert.deepEqual(timed.querySelectorAll(".set-planned-target").map(({ textContent }) => textContent), ["Target: 20 s", "Target: 30 s"]);
  assert.ok(timed.querySelectorAll(".set-duration").every(({ value }) => value === ""));
  assert.ok(timed.querySelectorAll(".set-resistance").every(({ value }) => value === "bodyweight"));
});

test("planned resistance belongs only to its scheduled exercise and leaves saved rows intact", () => {
  const { dates, root, picker, logger } = scheduleFixture();
  const today = "2026-03-04";
  const yesterday = "2026-03-03";
  const planned = { exerciseId: "planned-press", sets: 2, reps: 8, pairedWithNext: true,
    targetResistance: { resistance: "external-load", load: 6.5, unit: "kg" } };
  dates.set(today, { routine: { id: "today", name: "Today", exercises: [
    planned, { exerciseId: "paired-row", sets: 1, reps: 7 }
  ] } });
  dates.set(yesterday, { routine: { id: "yesterday", name: "Yesterday", exercises: [
    { ...planned, pairedWithNext: false }, { exerciseId: "extra", sets: 1, reps: 10, targetResistance: { resistance: "band-4" } }
  ] } });
  const editor = logger.editor(root, picker, () => {});
  const savedSet = { resistance: "band-2", reps: 9 };
  editor.load({ wednesday: { "planned-press": [savedSet] } }, today, "wednesday");
  const card = (id) => root.querySelectorAll("[data-exercise]").find(({ dataset }) => dataset.exercise === id);
  const cue = (id) => card(id).querySelector(".exercise-target-resistance")?.textContent;
  assert.equal(cue("planned-press"), "Planned resistance: 6.5 kg");
  const [saved, blank] = card("planned-press").querySelectorAll(".set-row");
  const savedResistance = saved.querySelector(".set-resistance");
  assert.equal(savedResistance.value, "band-2");
  assert.ok(savedResistance.options.some(({ value }) => value === "external-load"));
  assert.equal(saved.querySelector(".set-reps").valueAsNumber, 9);
  assert.equal(blank.querySelector(".set-resistance").value, "external-load");
  assert.equal(blank.querySelector(".set-load").valueAsNumber, 6.5);
  assert.equal(blank.querySelector(".set-reps").value, "");
  assert.equal(editor.addExerciseToSession("extra", "wednesday"), true);
  assert.equal(card("planned-press").querySelectorAll(".set-load").at(-1).valueAsNumber, 6.5);
  assert.equal(cue("extra"), undefined);
  assert.equal(card("extra").querySelector(".set-resistance").value, "bodyweight");

  editor.updateExerciseSwaps({ wednesday: { "planned-press": "substitute" } });
  assert.equal(cue("substitute"), undefined);
  assert.equal(cue("planned-press"), undefined);
  assert.equal(card("substitute").querySelector(".set-resistance").value, "bodyweight");
  assert.equal(card("planned-press").querySelector(".set-resistance").value, "band-2");
  assert.equal(editor.read({ omitEmpty: true }).wednesday["planned-press"][0].reps, 9);

  editor.load({}, today, "wednesday", false, {}, {
    slot: "wednesday", exercises: [{ exerciseId: "planned-press", name: "Quick press" }]
  });
  assert.equal(cue("planned-press"), undefined);
  assert.equal(card("planned-press").querySelector(".set-resistance").value, "bodyweight");

  editor.load({ tuesday: { "planned-press": [savedSet] } }, yesterday, "tuesday");
  assert.equal(cue("planned-press"), undefined);
  assert.equal(card("planned-press").querySelector(".set-resistance").value, "band-2");
});

test("progression compares prescribed resistance while earlier sessions still show the actual band and weight", () => {
  const { dates, root, picker, logger } = scheduleFixture();
  const today = "2026-03-04";
  const progression = { minReps: 8, maxReps: 12 };
  dates.set(today, { routine: { name: "Compare planned resistance", exercises: [
    { exerciseId: "band-row", sets: 1, progression, targetResistance: { resistance: "band-3" } },
    { exerciseId: "weighted-press", sets: 1, progression, targetResistance: { resistance: "external-load", load: 10, unit: "lb" } }
  ] } });
  const editor = logger.editor(root, picker, () => {});
  const history = (band, load, unit) => ({ "2026-03-03": { workouts: { tuesday: {
    "band-row": [{ reps: 10, resistance: band }],
    "weighted-press": [{ reps: 10, resistance: "external-load", load, unit }]
  } } } });
  editor.load({}, today, "wednesday", false, history("band-4", 10, "kg"));
  const [band, weight] = root.querySelectorAll("[data-exercise]");
  const guidance = (card) => card.querySelector(".exercise-progression-target").textContent;
  assert.match(guidance(band), /Start at 8 reps/);
  assert.match(guidance(weight), /Start at 8 reps/);
  assert.match(band.querySelector(".set-previous").textContent, /Band 4/);
  assert.match(weight.querySelector(".set-previous").textContent, /10 kg/);
  editor.updateHistory(history("band-3", 15, "lb"));
  assert.match(guidance(band), /11 reps per work set with band level 3/);
  assert.match(guidance(weight), /Start at 8 reps/);
  editor.updateHistory(history("band-3", 10, "lb"));
  assert.match(guidance(weight), /11 reps per work set with 10 lb/);
});

test("an exercise swap keeps the superset order and logs original and replacement sets independently", () => {
  const app = scheduleFixture();
  const today = "2026-03-04";
  const routine = { name: "Fixture strength", exercises: [
    { exerciseId: "planned-press", sets: 2, reps: 8, pairedWithNext: true, progression: { minReps: 8, maxReps: 12 } },
    { exerciseId: "paired-row", sets: 1, reps: 10 }
  ] };
  app.dates.set(today, { routine });
  let replacementCall;
  let undoCall;
  const editor = app.logger.editor(app.root, app.picker, () => {}, {
    chooseExerciseSwap: (...args) => { replacementCall = args; },
    undoExerciseSwap: (...args) => { undoCall = args; }
  });
  const history = { "2026-03-03": { workouts: { tuesday: {
    "planned-press": [{ reps: 12, resistance: "bodyweight" }],
    "replacement-press": [{ reps: 5, resistance: "bodyweight" }]
  } } } };
  editor.load({}, today, "wednesday", false, history);
  let [source, partner] = app.root.querySelectorAll("[data-exercise]");
  source.querySelector(".set-reps").value = "7";
  partner.querySelector(".set-reps").value = "10";
  const replace = source.querySelector(".exercise-swap-replace");
  replace.listeners.get("click")();
  assert.equal(replacementCall[0].id, "planned-press");
  assert.equal(replacementCall[1].slot, "wednesday");
  assert.equal(replacementCall[1].currentExercise.id, "planned-press");
  assert.deepEqual([...replacementCall[1].selectedIds], ["planned-press", "paired-row"]);
  assert.deepEqual([...replacementCall[1].recordedIds], ["planned-press", "paired-row"]);
  assert.equal(replacementCall[2], replace);
  editor.updateExerciseSwaps({ wednesday: { "planned-press": "replacement-press" } });
  const group = app.root.querySelector(".workout-superset");
  const [replacement, paired] = group.querySelectorAll("[data-exercise]");
  assert.deepEqual([replacement.dataset.exercise, paired.dataset.exercise], ["replacement-press", "paired-row"]);
  assert.equal(replacement.dataset.plannedExercise, "planned-press");
  assert.equal(replacement.querySelector(".exercise-swap-note").textContent, "Replaces planned-press");
  assert.equal(replacement.querySelector(".daily-dose").textContent, "2 × 8");
  assert.equal(replacement.querySelector(".exercise-progression"), undefined);
  assert.match(replacement.querySelector(".set-previous").textContent, /5 reps/);
  assert.equal(replacement.querySelector(".set-reps").value, "");
  assert.equal(Number(paired.querySelector(".set-reps").value), 10);
  replacement.querySelector(".set-reps").value = "9";
  replacement.querySelector(".exercise-swap-undo").listeners.get("click")();
  assert.equal(undoCall[0], "planned-press");
  assert.equal(undoCall[1].currentExercise.id, "replacement-press");
  editor.updateExerciseSwaps({});

  const logged = editor.read().wednesday;
  assert.equal(logged["planned-press"][0].reps, 7);
  assert.equal(logged["replacement-press"][0].reps, 9);
  assert.equal(logged["paired-row"][0].reps, 10);
  assert.equal(app.root.querySelectorAll("[data-exercise]").at(-1).querySelector(".exercise-swap-replace"), undefined);
});

test("a saved future workout swap appears in the read-only preview without exposing performed sets", () => {
  const app = scheduleFixture();
  const date = "2026-03-05";
  app.dates.set(date, { routine: { name: "Fixture strength", exercises: [
    { exerciseId: "planned-press", sets: 2, reps: 8 }
  ] } });
  const editor = app.logger.editor(app.root, app.picker, () => {}, {
    chooseExerciseSwap: () => assert.fail("A future preview cannot change a swap"),
    undoExerciseSwap: () => assert.fail("A future preview cannot undo a swap")
  });
  const entry = { thursday: { "replacement-press": [{ reps: 10, resistance: "bodyweight" }] } };
  const swaps = { thursday: { "planned-press": "replacement-press" }, friday: { "planned-press": "obsolete-slot" } };
  editor.load(entry, date, "thursday", true, {}, null, swaps);
  const [replacement] = app.root.querySelectorAll("[data-exercise]");
  assert.equal(app.picker.value, "thursday");
  assert.equal(app.picker.disabled, true);
  assert.equal(replacement.dataset.exercise, "replacement-press");
  assert.equal(replacement.dataset.plannedExercise, "planned-press");
  assert.equal(replacement.querySelector(".exercise-swap-note").textContent, "Replaces planned-press");
  assert.equal(replacement.querySelector(".daily-dose").textContent, "2 × 8");
  assert.equal(replacement.querySelector(".set-row"), undefined);
  assert.equal(replacement.querySelector(".exercise-swap-replace"), undefined);
  assert.equal(replacement.querySelector(".exercise-swap-undo"), undefined);
});

test("historical replacements stay visible when the saved plan changes, with controls only on applicable sources", () => {
  const app = scheduleFixture();
  const past = "2026-03-02";
  const editor = app.logger.editor(app.root, app.picker, () => {}, {
    chooseExerciseSwap() {}, undoExerciseSwap() {}
  });
  const swaps = { monday: { "regular-exercise": "substitute" } };
  const logged = { monday: { substitute: [{ reps: 13, resistance: "bodyweight" }] } };
  app.dates.set(past, { routine: { name: "Edited plan", exercises: [
    { exerciseId: "regular-exercise", sets: 2, reps: 8 }, { exerciseId: "unlogged", sets: 1, reps: 10 }
  ] } });
  editor.load(logged, past, "monday", false, {}, null, swaps);
  assert.deepEqual(app.root.querySelectorAll("[data-exercise]").map(({ dataset }) => dataset.exercise), ["substitute"]);
  assert.ok(app.root.querySelector(".exercise-swap-undo"));
  app.dates.set(past, { routine: { name: "Unrelated plan", exercises: [{ exerciseId: "different", sets: 2, reps: 8 }] } });
  app.change({ version: 2 });
  editor.load(logged, past, "monday", false, {}, null, swaps);
  assert.deepEqual(app.root.querySelectorAll("[data-exercise]").map(({ dataset }) => dataset.exercise), ["substitute"]);
  assert.equal(app.root.querySelector(".exercise-swap-note").textContent, "Replacement for regular-exercise");
  assert.equal(app.root.querySelector(".exercise-swap-undo"), undefined);
  assert.equal(app.root.querySelector(".exercise-swap-replace"), undefined);
  assert.equal(editor.read().monday.substitute[0].reps, 13);
});

test("restoring a time-based substitution draft keeps each exercise's entered duration", () => {
  const app = scheduleFixture();
  const today = "2026-03-04";
  app.dates.set(today, { routine: { name: "Fixture plan", exercises: [{ exerciseId: "planned-hold", sets: 2, reps: 8 }] } });
  app.exercises.set("planned-hold", { trackingType: "time" });
  app.exercises.set("alternate-hold", { trackingType: "time" });
  const editor = app.logger.editor(app.root, app.picker, () => {}, { chooseExerciseSwap() {} });
  const set = (durationSeconds) => [{ durationSeconds, resistance: "bodyweight", setup: "" }];
  const swaps = { wednesday: { "planned-hold": "alternate-hold" } };
  editor.load({}, today, "wednesday");
  editor.restoreDraft({ wednesday: { "planned-hold": set(18), "alternate-hold": set(22) } }, "wednesday", swaps);
  const [replacement, original] = app.root.querySelectorAll("[data-exercise]");
  assert.equal(replacement.dataset.exercise, "alternate-hold");
  assert.equal(original.dataset.exercise, "planned-hold");
  assert.equal(Number(replacement.querySelector(".set-duration").value), 22);
  assert.equal(Number(original.querySelector(".set-duration").value), 18);
  assert.equal(replacement.querySelector(".set-reps"), undefined);
});

test("reps in reserve is an independent optional detail and zero is saved and restored", () => {
  const app = scheduleFixture();
  const editor = app.logger.editor(app.root, app.picker, () => {});
  const today = "2026-03-04";
  app.dates.set(today, { routine: { name: "Workout", exercises: [{ exerciseId: "rep-exercise", sets: 1, reps: 6 }] } });
  const history = { "2026-03-03": { workouts: { tuesday: {
    "rep-exercise": [{ reps: 5, resistance: "bodyweight", rpe: 7.5, rir: 0 }]
  } } } };
  editor.load({}, today, "wednesday", false, history);
  const row = app.root.querySelector(".set-row");
  const rir = row.querySelector(".set-rir");
  assert.equal(rir.value, "");
  assert.equal(rir.parentElement.hidden, true);
  assert.match(row.querySelector(".set-previous").textContent, /RPE 7\.5 · RIR 0/);
  const reps = row.querySelector(".set-reps");
  reps.value = "6";
  reps.listeners.get("input")();
  assert.equal(rir.parentElement.hidden, false);
  assert.equal(rir.disabled, false);
  assert.deepEqual(rir.options.map((option) => option.value), ["", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10"]);
  assert.match(rir.attributes.get("aria-label"), /set 1 reps in reserve/);

  const setup = row.querySelector(".set-setup-button");
  setup.listeners.get("click")();
  const rpe = row.querySelector(".set-rpe");
  rpe.value = "8.5";
  rpe.listeners.get("change")();
  assert.equal(rir.value, "");
  rir.value = "0";
  rir.listeners.get("change")();
  setup.listeners.get("click")();
  assert.equal(row.querySelector(".set-metadata-summary").textContent, "RPE 8.5 · RIR 0");
  const saved = editor.read();
  assert.equal(saved.wednesday["rep-exercise"][0].rir, 0);
  assert.equal(saved.wednesday["rep-exercise"][0].rpe, 8.5);

  editor.load(saved, today, "wednesday");
  const restored = app.root.querySelector(".set-rir");
  assert.equal(Number(restored.value), 0);
  assert.equal(app.root.querySelector(".set-metadata-summary").textContent, "RPE 8.5 · RIR 0");
  app.root.querySelector(".daily-add-set").listeners.get("click")();
  const added = app.root.querySelectorAll(".set-row").at(-1);
  assert.equal(added.querySelector(".set-rir").value, "");
  assert.equal(added.querySelector(".set-rpe").value, "");
  restored.value = "";
  restored.listeners.get("change")();
  assert.equal(Object.hasOwn(editor.read().wednesday["rep-exercise"][0], "rir"), false);
});

test("reps in reserve is absent on time-only exercises and no longer saves when mixed-set reps are removed", () => {
  const app = scheduleFixture();
  const editor = app.logger.editor(app.root, app.picker, () => {});
  const today = "2026-03-04";
  const dose = { sets: 1, reps: 6 };
  app.exercises.set("timed-only", { trackingType: "time" });
  app.exercises.set("mixed-set", { trackingType: "time" });
  app.dates.set(today, { routine: { name: "Workout", exercises: [
    { exerciseId: "timed-only", ...dose }, { exerciseId: "mixed-set", ...dose }
  ] } });
  editor.load({ wednesday: { "mixed-set": [{ durationSeconds: 30, reps: 6, resistance: "bodyweight", rir: 2, rpe: 9 }] } },
    today, "wednesday");
  const [timed, mixed] = app.root.querySelectorAll(".set-row");
  assert.equal(timed.querySelector(".set-rir"), undefined);
  assert.notEqual(timed.querySelector(".set-rpe"), undefined);
  const rir = mixed.querySelector(".set-rir");
  assert.equal(rir.parentElement.hidden, false);
  const reps = mixed.querySelector(".set-reps");
  reps.value = "";
  reps.listeners.get("input")();
  assert.equal(rir.parentElement.hidden, true);
  assert.equal(rir.disabled, true);
  const entry = editor.read().wednesday["mixed-set"][0];
  assert.equal(entry.durationSeconds, 30);
  assert.equal(entry.rpe, 9);
  assert.equal(Object.hasOwn(entry, "rir"), false);
  assert.equal(mixed.querySelector(".set-metadata-summary").textContent, "RPE 9");
});

const supersetRoutine = {
  name: "Full body",
  exercises: [
    { exerciseId: "push-up", sets: 2, reps: 6, pairedWithNext: true },
    { exerciseId: "dead-bug", sets: 1, reps: 8, pairedWithNext: true },
    { exerciseId: "squat", sets: 2, reps: 12 },
    { exerciseId: "calf-raise", sets: 1, reps: 10 },
  ],
};

function setReps(group, input, reps) {
  input.value = String(reps);
  input.listeners.get("input")?.();
  group.listeners.get("input")({ target: input });
}

test("linked sets retain individual logs and guide the next exercise and round", () => {
  const app = scheduleFixture();
  const today = "2026-03-04";
  app.dates.set(today, { routine: supersetRoutine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load({ wednesday: { "push-up": [{ reps: 7, resistance: "bodyweight" }] } }, today, "wednesday");

  const group = app.root.querySelector(".workout-superset");
  const linked = group.querySelectorAll("[data-exercise]");
  assert.deepEqual(linked.map(({ dataset }) => dataset.exercise), ["push-up", "dead-bug", "squat"]);
  assert.equal(app.root.querySelectorAll("[data-exercise]").length, 4);
  const [pushOne, pushTwo] = linked[0].querySelectorAll("[data-set-quantity]");
  const [abs] = linked[1].querySelectorAll("[data-set-quantity]");
  const [squatOne, squatTwo] = linked[2].querySelectorAll("[data-set-quantity]");
  assert.equal(Number(pushOne.value), 7);
  assert.equal(pushTwo.value, "");
  const next = group.querySelector(".superset-next");
  const start = group.querySelector(".superset-rest");
  assert.equal(next.textContent, "Next: dead-bug");
  next.listeners.get("click")();
  assert.equal(app.focused, abs);

  setReps(group, abs, 9);
  assert.equal(next.textContent, "Next: squat");
  assert.equal(start.hidden, true);
  setReps(group, squatOne, 13);
  assert.equal(start.textContent, "Rest after round 1");
  assert.equal(start.hidden, false);
  assert.equal(next.textContent, "Round 2: push-up");
  start.listeners.get("click")();
  const timer = app.root.querySelector(".rest-timer");
  assert.equal(timer.dataset.state, "running");
  timer.children[2].listeners.get("click")();
  assert.equal(timer.dataset.state, "paused");
  start.listeners.get("click")();
  assert.equal(timer.dataset.state, "paused");

  next.listeners.get("click")();
  assert.equal(app.focused, pushTwo);
  setReps(group, pushTwo, 8);
  assert.equal(next.textContent, "Next: squat");
  next.listeners.get("click")();
  assert.equal(app.focused, squatTwo);
  setReps(group, squatTwo, 14);
  assert.equal(next.hidden, true);
  assert.equal(start.textContent, "Rest after round 2");
  const logged = editor.read().wednesday;
  assert.equal(JSON.stringify(logged["push-up"].map(({ reps }) => reps)), "[7,8]");
  assert.equal(JSON.stringify(logged["dead-bug"].map(({ reps }) => reps)), "[9]");
  assert.equal(JSON.stringify(logged.squat.map(({ reps }) => reps)), "[13,14]");
});

test("supersets can be entered out of order and never count an invalid set", () => {
  const app = scheduleFixture();
  const today = "2026-03-04";
  app.dates.set(today, { routine: supersetRoutine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load({}, today, "wednesday");
  const group = app.root.querySelector(".workout-superset");
  const [push, abs, squat] = group.querySelectorAll("[data-exercise]")
    .map((card) => card.querySelector("[data-set-quantity]"));
  setReps(group, squat, 13);
  const next = group.querySelector(".superset-next");
  const start = group.querySelector(".superset-rest");
  assert.equal(next.textContent, "Next: push-up");
  assert.equal(start.hidden, true);
  setReps(group, push, 1200);
  assert.equal(group.querySelector(".superset-guide").hidden, true);
  setReps(group, abs, 8);
  assert.equal(next.textContent, "Next: push-up");
  assert.equal(start.hidden, true);
  setReps(group, push, 7);
  assert.equal(start.hidden, false);
  push.closest(".set-row").querySelector(".set-remove").listeners.get("click")();
  assert.equal(start.hidden, true);
  assert.equal(next.textContent, "Next: push-up");
});

test("row rest follows a valid set without adding a control or recording a workout", () => {
  let time = Date.parse("2026-03-04T08:00:00Z");
  const stored = new Map([["fitnesslog:rest-duration", "61"]]);
  const app = scheduleFixture({ localStorage: {
    getItem: (key) => stored.get(key), setItem: (key, value) => stored.set(key, value),
  } }, () => time);
  const today = "2026-03-04";
  app.dates.set(today, { routine: { name: "Work and timed holds", exercises: [
    { exerciseId: "band-press", sets: 2, reps: 6, restSeconds: 18 },
    { exerciseId: "high-plank", sets: 2, durationSeconds: 30 },
    { exerciseId: "skip-rest", sets: 1, reps: 10, restSeconds: 0 },
  ] } });
  app.exercises.set("band-press", { equipmentGroup: "minimal_equipment", defaultResistance: "band-1" });
  app.exercises.set("high-plank", { trackingType: "time" });
  let edits = 0;
  const editor = app.logger.editor(app.root, app.picker, () => { edits += 1; });
  editor.load({}, today, "wednesday");
  const [press, plank, skip] = app.root.querySelectorAll("[data-exercise]");
  const [first, second] = press.querySelectorAll(".set-row");
  const bandRest = press.querySelector(".set-rest");
  const timedRest = plank.querySelector(".set-rest");
  const timer = app.root.querySelector(".rest-timer");
  const [pause, reset] = timer.querySelectorAll("button");
  const typeValue = (row, selector, value) => {
    const input = row.querySelector(selector);
    input.value = String(value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  };

  assert.equal(press.querySelectorAll(".set-rest").length, 1);
  assert.equal(bandRest.parentElement, press.querySelector(".exercise-set-actions"));
  assert.equal(skip.querySelector(".set-rest"), undefined);
  typeValue(first, ".set-reps", 0);
  assert.equal(bandRest.parentElement, press.querySelector(".exercise-set-actions"));
  assert.equal(timer.dataset.state, "idle");

  typeValue(first, ".set-reps", 8);
  assert.equal(bandRest.parentElement, first.querySelector(".set-previous-row"));
  assert.equal(bandRest.textContent, "Rest");
  assert.equal(bandRest.getAttribute("aria-label"), "Start rest after band-press set 1 (0:18)");
  const beforeRest = JSON.stringify(editor.read());
  bandRest.listeners.get("click")();
  assert.equal(timer.querySelector(".rest-time").textContent, "0:18");
  assert.equal(bandRest.getAttribute("aria-disabled"), "true");
  assert.equal(JSON.stringify(editor.read()), beforeRest);
  assert.equal(edits, 0);

  time += 6_000;
  bandRest.listeners.get("click")();
  pause.listeners.get("click")();
  assert.equal(timer.querySelector(".rest-time").textContent, "0:12");
  typeValue(second, ".set-reps", 9);
  assert.equal(bandRest.parentElement, second.querySelector(".set-previous-row"));
  assert.equal(bandRest.getAttribute("aria-label"), "Start rest after band-press set 2 (0:18)");
  press.querySelector(".daily-add-set").listeners.get("click")();
  const third = press.querySelectorAll(".set-row")[2];
  typeValue(third, ".set-reps", 10);
  assert.equal(bandRest.parentElement, third.querySelector(".set-previous-row"));
  third.querySelector(".set-remove").listeners.get("click")();
  assert.equal(bandRest.parentElement, second.querySelector(".set-previous-row"));
  bandRest.listeners.get("click")();
  assert.equal(timer.dataset.state, "running");
  assert.equal(timer.querySelector(".rest-time").textContent, "0:18");
  reset.listeners.get("click")();
  second.querySelector(".set-remove").listeners.get("click")();
  assert.equal(bandRest.parentElement, press.querySelector(".exercise-set-actions"));

  const timed = plank.querySelector(".set-row");
  typeValue(timed, ".set-duration", 23);
  assert.equal(timedRest.parentElement, timed.querySelector(".set-previous-row"));
  const beforeTimedRest = JSON.stringify(editor.read());
  timedRest.listeners.get("click")();
  assert.equal(timer.querySelector(".rest-time").textContent, "1:01");
  assert.equal(stored.get("fitnesslog:rest-duration"), "61");
  assert.equal(JSON.stringify(editor.read()), beforeTimedRest);
  assert.equal(edits, 2, "Only removing sets marked the draft edited.");

  const saved = { wednesday: { "band-press": [{ reps: 8, resistance: "band-1" }] } };
  editor.load(saved, today, "wednesday");
  const reloadedPress = app.root.querySelectorAll("[data-exercise]")[0];
  assert.equal(reloadedPress.querySelector(".set-rest").parentElement, reloadedPress.querySelector(".exercise-set-actions"));
});

test("round rest waits for all preceding sets and cannot start twice from the same round", () => {
  let time = Date.parse("2026-03-04T08:00:00Z");
  const app = scheduleFixture({}, () => time);
  const today = "2026-03-04";
  app.dates.set(today, { routine: { name: "Paired rounds", exercises: [
    { exerciseId: "push-up", sets: 2, reps: 6, pairedWithNext: true },
    { exerciseId: "squat", sets: 2, reps: 12, restSeconds: 21 },
  ] } });
  let edits = 0;
  const editor = app.logger.editor(app.root, app.picker, () => { edits += 1; });
  editor.load({}, today, "wednesday");
  const group = app.root.querySelector(".workout-superset");
  const [pressFirst, pressSecond, squatFirst, squatSecond] = group.querySelectorAll("[data-set-quantity]");
  const timer = app.root.querySelector(".rest-timer");
  const [pause, reset] = timer.querySelectorAll("button");
  setReps(group, pressSecond, 7);
  const start = group.querySelector(".superset-rest");
  assert.equal(start.hidden, true);
  start.listeners.get("click")();
  assert.equal(timer.dataset.state, "idle");
  setReps(group, squatSecond, 12);
  assert.equal(start.hidden, false);
  assert.equal(start.textContent, "Rest after round 2 (0:21)");
  start.listeners.get("click")();
  assert.equal(timer.querySelector(".rest-time").textContent, "0:21");
  reset.listeners.get("click")();
  setReps(group, pressFirst, 6);
  setReps(group, squatFirst, 11);
  assert.equal(start.textContent, "Rest after round 1 (0:21)");
  const labelNode = start.firstChild;
  group.listeners.get("change")({ target: squatFirst });
  assert.equal(start.firstChild, labelNode, "Blurring the entered set must keep the rest button label stable.");
  start.listeners.get("click")();
  assert.equal(start.getAttribute("aria-disabled"), "true");
  time += 1_000;
  start.listeners.get("click")();
  pause.listeners.get("click")();
  assert.equal(timer.querySelector(".rest-time").textContent, "0:20");
  reset.listeners.get("click")();
  start.listeners.get("click")();
  assert.equal(timer.dataset.state, "idle");
  setReps(group, squatSecond, 12);
  assert.equal(start.textContent, "Rest started after round 2");
  start.listeners.get("click")();
  assert.equal(timer.dataset.state, "idle");
  assert.equal(edits, 0);

  squatFirst.closest(".set-row").querySelector(".set-remove").listeners.get("click")();
  setReps(group, pressFirst, 6);
  assert.equal(start.getAttribute("aria-disabled"), "false");
  assert.equal(start.textContent, "Rest after round 1 (0:21)");
  start.listeners.get("click")();
  assert.equal(timer.querySelector(".rest-time").textContent, "0:21");
  assert.equal(edits, 1, "Only removing a round member marked the draft edited.");
});

test("planned rest follows replacements and the last exercise in each superset round", () => {
  const stored = new Map([["fitnesslog:rest-duration", "61"]]);
  const app = scheduleFixture({ localStorage: {
    getItem: (key) => stored.get(key), setItem: (key, value) => stored.set(key, value)
  } });
  const today = "2026-03-04";
  app.dates.set(today, { routine: { name: "Rest targets", exercises: [
    { exerciseId: "push-up", sets: 2, reps: 6, pairedWithNext: true, restSeconds: 8 },
    { exerciseId: "squat", sets: 1, reps: 12, restSeconds: 0 },
    { exerciseId: "calf-raise", sets: 1, reps: 10, restSeconds: 3 }
  ] } });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load({}, today, "wednesday", false, {}, null, { wednesday: { "calf-raise": "calf-raise-other" } });
  const single = app.root.querySelectorAll("[data-exercise]").find(({ dataset }) => dataset.exercise === "calf-raise-other");
  const start = single.querySelectorAll("button").find((button) =>
    button.attributes.get("aria-label") === "Start rest after calf-raise-other (0:03)");
  start.listeners.get("click")();
  assert.equal(app.root.querySelector(".rest-time").textContent, "0:03");
  assert.equal(stored.get("fitnesslog:rest-duration"), "61");
  assert.equal(Object.values(editor.read().wednesday).flat().length, 0);
  const reset = app.root.querySelector(".rest-timer").querySelectorAll("button")[1];
  reset.listeners.get("click")();
  assert.equal(app.root.querySelector(".rest-time").textContent, "1:01");

  const group = app.root.querySelector(".workout-superset");
  const [pushOne, pushTwo, squat] = group.querySelectorAll("[data-set-quantity]");
  setReps(group, squat, 10);
  setReps(group, pushOne, 8);
  const roundRest = group.querySelector(".superset-rest");
  assert.equal(roundRest.hidden, true);
  setReps(group, pushTwo, 7);
  assert.equal(roundRest.hidden, false);
  assert.equal(roundRest.textContent, "Rest after round 2 (0:08)");
  roundRest.listeners.get("click")();
  assert.equal(app.root.querySelector(".rest-time").textContent, "0:08");
  assert(Object.values(editor.read().wednesday).flat().every((set) => !Object.hasOwn(set, "restSeconds")));

  app.dates.set("2026-03-05", app.dates.get(today));
  editor.load({}, "2026-03-05", "thursday", true);
  const previewGroup = app.root.querySelector(".workout-superset");
  assert(previewGroup.querySelectorAll(".hint").some(({ textContent }) => textContent === "Rest 0:08"));
  assert(previewGroup.querySelectorAll(".hint").some(({ textContent }) => textContent === "Skip rest"));
  assert.equal(previewGroup.querySelector(".superset-rest"), undefined);
});

test("program context is visible on workout previews, program rest days and one-off skips", () => {
  const app = scheduleFixture();
  const program = { id: "foundations", name: "Foundations", week: 2, totalWeeks: 5 };
  app.dates.set("2026-03-05", { routine: supersetRoutine, program });
  app.dates.set("2026-03-06", { routine: null, program });
  app.dates.set("2026-03-07", { routine: null, hasOverride: true, program });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  const heading = app.elements["daily-session-title"];
  const note = app.elements["daily-session-note"];
  editor.load({}, "2026-03-05", "thursday", true);
  assert.equal(heading.textContent, "Full body");
  assert.equal(note.textContent, "Foundations · Week 2 of 5");
  assert.equal(app.root.querySelector(".workout-superset").querySelectorAll("[data-exercise]").length, 3);
  assert.equal(app.root.querySelectorAll(".set-row").length, 0);
  editor.load({}, "2026-03-06", "", true);
  assert.equal(heading.textContent, "No workout scheduled");
  assert.equal(note.textContent, "Foundations · Week 2 of 5");
  editor.load({}, "2026-03-07", "", true);
  assert.equal(heading.textContent, "Workout skipped");
  assert.equal(note.textContent, "Foundations · Week 2 of 5 · One-off schedule change");
});

test("an opted-in workout shows suggestions beside previous sets without filling rep inputs", () => {
  const app = scheduleFixture();
  const date = "2026-03-04";
  app.dates.set(date, { routine: { name: "Workout", exercises: [
    { exerciseId: "band-row", sets: 2, reps: 8, progression: { minReps: 8, maxReps: 12 } },
    { exerciseId: "push-up", sets: 2, reps: 8 },
  ] } });
  app.exercises.set("band-row", { perSide: true });
  const previousSet = { reps: 9, resistance: "band-2", setup: "Low anchor" };
  const history = { "2026-03-03": { workouts: { tuesday: {
    "band-row": [previousSet, { ...previousSet, reps: 10 }],
    "push-up": [{ reps: 8, resistance: "bodyweight" }],
  } } } };
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load({}, date, "wednesday", false, history);
  const [rowCard, pushCard] = app.root.querySelectorAll("[data-exercise]");
  const target = rowCard.querySelector(".exercise-progression-target");
  const reason = rowCard.querySelector(".exercise-progression-reason");
  const [first, second] = rowCard.querySelectorAll("[data-set-quantity]");
  assert.match(target.textContent, /10 reps per work set with band level 2.*per side/);
  assert.match(reason.textContent, /Low anchor/);
  assert.match(rowCard.querySelector(".exercise-previous-date").textContent, /2026-03-03/);
  assert.match(rowCard.querySelector(".set-previous").textContent, /9 reps per side/);
  assert.equal(first.value, "");
  assert.equal(second.value, "");
  assert.equal(pushCard.querySelector(".exercise-progression"), undefined);

  first.value = "7";
  history["2026-03-03"].workouts.tuesday["band-row"][1] = { reps: 10, resistance: "band-3" };
  editor.updateHistory(history);
  assert.match(target.textContent, /Start at 8 reps/);
  assert.match(reason.textContent, /used different setups, resistance, loads or units/);
  assert.equal(first.value, "7");
  assert.equal(second.value, "");
  assert.equal(editor.read().wednesday["band-row"][0].reps, 7);
});

test("the plate calculator only opens on eligible rows and makes an explicit draft edit", () => {
  const app = scheduleFixture({ FitnessPlateCalculator });
  const date = "2026-03-04";
  const ids = ["barbell", "curl", "dumbbell", "cable", "push-up", "assisted"];
  app.dates.set(date, { routine: { name: "Workout", exercises: ids.map(exerciseId => ({ exerciseId, sets: 1, reps: 6 })) } });
  for (const [id, equipment, loadMode] of [
    ["barbell", ["barbell"], "external"], ["curl", ["ez_bar"], "external"],
    ["dumbbell", ["dumbbell"], "external"], ["cable", ["cable_machine"], "external"],
    ["push-up", ["bodyweight"], "bodyweight"], ["assisted", ["barbell"], "assisted"],
  ]) app.exercises.set(id, { equipment, equipmentGroup: "full_gym", loaded: loadMode !== "bodyweight", loadMode });
  const workouts = { wednesday: {
    barbell: [{ reps: 6, resistance: "external-load", load: 103.01, unit: "kg" }],
    curl: [{ reps: 6, resistance: "external-load", load: 55, unit: "lb" }],
  } };
  const editor = app.logger.editor(app.root, app.picker, () => assert.fail("the calculator must not submit"));
  let draftInputs = 0;
  app.root.addEventListener("input", () => draftInputs++);
  editor.load(workouts, date, "wednesday");
  const cards = new Map(app.root.querySelectorAll("[data-exercise]").map((card) => [card.dataset.exercise, card]));
  for (const id of ids.slice(2)) assert.equal(cards.get(id).querySelector(".set-plate-calculator"), undefined, id);
  const card = cards.get("barbell");
  const resistance = card.querySelector(".set-resistance");
  const fields = card.querySelector(".set-load-fields");
  resistance.value = "bodyweight";
  resistance.dispatchEvent(new Event("change"));
  assert.equal(fields.hidden, true);
  const opener = card.querySelector(".set-plate-calculator");
  opener.listeners.get("click")();
  assert.equal(app.body.querySelector(".plate-calculator-dialog"), undefined);
  resistance.value = "external-load";
  resistance.dispatchEvent(new Event("change"));
  opener.listeners.get("click")();
  const dialog = app.body.querySelector(".plate-calculator-dialog");
  assert.equal(dialog.getAttribute("aria-label"), "Plate calculator · kg");
  assert.equal(dialog.querySelector(".plate-target").value, "103.01");
  assert.match(dialog.querySelector(".plate-result-summary").textContent, /102\.5 kg total.*0\.51 kg below target/);
  assert.match(dialog.querySelector(".plate-result-list").getAttribute("aria-label"), /each side/);
  assert.equal(editor.read().wednesday.barbell[0].load, 103.01);
  assert.equal(draftInputs, 0);

  const target = dialog.querySelector(".plate-target");
  const use = dialog.querySelector(".plate-apply");
  const collars = dialog.querySelector(".plate-collars");
  Object.defineProperty(collars, "validity", { configurable: true, value: { badInput: true } });
  collars.dispatchEvent(new Event("input", { bubbles: true }));
  assert.equal(use.disabled, true);
  assert.match(dialog.querySelector(".plate-result-summary").textContent, /Finish entering/);
  delete collars.validity;
  target.value = "10";
  target.dispatchEvent(new Event("input", { bubbles: true }));
  assert.equal(use.disabled, true);
  assert.match(dialog.querySelector(".plate-result-summary").textContent, /below the bar/);
  target.value = "37.51";
  target.dispatchEvent(new Event("input", { bubbles: true }));
  assert.equal(use.textContent, "Use 37.5 kg in set");
  use.listeners.get("click")();
  assert.equal(editor.read().wednesday.barbell[0].load, 37.5);
  assert.equal(editor.read().wednesday.barbell[0].unit, "kg");
  assert.equal(draftInputs, 1);
  assert.equal(app.body.querySelector(".plate-calculator-dialog"), undefined);
  assert.equal(app.focused, opener);

  cards.get("curl").querySelector(".set-plate-calculator").listeners.get("click")();
  const curl = app.body.querySelector(".plate-calculator-dialog");
  assert.equal(curl.getAttribute("aria-label"), "Plate calculator · lb");
  assert.equal(curl.querySelector(".plate-target").value, "55");
  assert.equal(curl.querySelector(".plate-bar").value, "");
  assert.equal(curl.querySelector(".plate-apply").disabled, true);
  curl.close();
  assert.equal(editor.read().wednesday.curl[0].load, 55);
  assert.equal(draftInputs, 1);
});

test("the plate calculator rejects a stale target row and releases its dialog on render", () => {
  const app = scheduleFixture({ FitnessPlateCalculator });
  const date = "2026-03-04";
  app.dates.set(date, { routine: { name: "Workout", exercises: [{ exerciseId: "squat", sets: 1, reps: 6 }] } });
  app.exercises.set("squat", { equipment: ["barbell"], equipmentGroup: "full_gym", loaded: true, loadMode: "external" });
  const workouts = { wednesday: { squat: [{ reps: 6, resistance: "external-load", load: 103, unit: "kg" }] } };
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load(workouts, date, "wednesday");
  app.root.querySelector(".set-plate-calculator").listeners.get("click")();
  const dialog = app.body.querySelector(".plate-calculator-dialog");
  const use = dialog.querySelector(".plate-apply");
  app.root.querySelector(".set-load-unit").value = "lb";
  use.listeners.get("click")();
  assert.match(dialog.querySelector(".plate-result-summary").textContent, /set changed/);
  assert.equal(use.disabled, true);
  assert.equal(editor.read().wednesday.squat[0].load, 103);
  editor.load(workouts, date, "wednesday", true);
  assert.equal(app.body.querySelector(".plate-calculator-dialog"), undefined);
  assert.equal(app.root.querySelector(".set-plate-calculator"), undefined);
});

test("saved band and bodyweight loads survive unrelated edits and keep their progression evidence", () => {
  const app = scheduleFixture();
  const date = "2026-03-04";
  const next = "2026-03-05";
  const routine = { name: "Loaded bodyweight and bands", exercises: [
    { exerciseId: "band-row", sets: 2, reps: 8, progression: { minReps: 8, maxReps: 12 } },
    { exerciseId: "weighted-push-up", sets: 1, reps: 8 },
    { exerciseId: "squat", sets: 1, reps: 8 },
  ] };
  app.dates.set(date, { routine });
  app.dates.set(next, { routine });
  app.exercises.set("band-row", { equipmentGroup: "minimal_equipment", perSide: true });
  const row = { reps: 12, resistance: "band-3", unit: "lb", setup: "Low anchor", side: "left" };
  const original = {
    tuesday: { "alternate-exercise": [{ reps: 4, resistance: "bodyweight" }] },
    wednesday: {
      "band-row": [{ ...row, load: 4 }, { ...row, load: 7 }],
      "weighted-push-up": [{ reps: 10, resistance: "bodyweight", load: 12, unit: "kg" }],
      squat: [{ reps: 8, resistance: "bodyweight" }],
    },
  };
  const editor = app.logger.editor(app.root, app.picker, () => {});
  const card = (id) => app.root.querySelectorAll("[data-exercise]").find(({ dataset }) => dataset.exercise === id);
  editor.load(original, date, "wednesday");
  card("squat").querySelector(".set-reps").value = "9";
  editor.select("tuesday");
  editor.select("wednesday");

  const saved = editor.read();
  assert.equal(saved.tuesday["alternate-exercise"][0].reps, 4);
  assert.equal(saved.wednesday.squat[0].reps, 9);
  assert.deepEqual(Array.from(saved.wednesday["band-row"], ({ load, unit, side }) => [load, unit, side]),
    [[4, "lb", "left"], [7, "lb", "left"]]);
  assert.equal(saved.wednesday["weighted-push-up"][0].load, 12);
  assert.equal(saved.wednesday["weighted-push-up"][0].unit, "kg");

  editor.load({}, next, "thursday", true, { [date]: { workouts: saved } });
  assert.match(card("band-row").querySelector(".exercise-progression-target").textContent, /Left · Start at 8 reps/);
  assert.match(card("band-row").querySelector(".exercise-progression-reason").textContent, /different setups, resistance, loads or units/);

  editor.load(saved, date, "wednesday");
  const resistance = card("band-row").querySelector(".set-resistance");
  resistance.value = "band-2";
  resistance.listeners.get("change")();
  const changed = editor.read().wednesday;
  assert.equal(changed["band-row"][0].resistance, "band-2");
  assert.equal(Object.hasOwn(changed["band-row"][0], "load"), false);
  assert.equal(Object.hasOwn(changed["band-row"][0], "unit"), false);
  assert.equal(changed["band-row"][1].load, 7);
  assert.equal(changed["weighted-push-up"][0].load, 12);
});

test("left and right sets restore their own measurements, suggestions, and earlier result", () => {
  const app = scheduleFixture();
  const today = "2026-03-04";
  app.dates.set(today, { routine: { name: "Workout", exercises: [
    { exerciseId: "band-row", sets: 1, reps: 6, progression: { minReps: 6, maxReps: 12 } }
  ] } });
  app.exercises.set("band-row", { perSide: true });
  const history = { "2026-03-03": { workouts: { tuesday: { "band-row": [
    { reps: 6, resistance: "bodyweight", side: "left" },
    { reps: 10, resistance: "bodyweight", side: "right" },
    { reps: 8, resistance: "bodyweight" }
  ] } } } };
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load({}, today, "wednesday", false, history);
  const first = app.root.querySelector(".set-row");
  const reps = first.querySelector(".set-reps");
  const side = first.querySelector(".set-side");
  assert.match(reps.getAttribute("aria-label"), /reps per side/);
  assert.match(first.querySelector(".set-previous").textContent, /8 reps per side/);
  const target = app.root.querySelector(".exercise-progression-target").textContent;
  assert.match(target, /Left · Aim for 7 reps/);
  assert.match(target, /Right · Aim for 11 reps/);
  side.value = "right";
  side.listeners.get("change")();
  assert.match(reps.getAttribute("aria-label"), /set 1 reps$/);
  assert.equal(first.querySelector(".set-previous").textContent, "Previous · Right · 10 reps · Bodyweight");
  reps.value = "11";
  app.root.querySelector(".daily-add-set").listeners.get("click")();
  const second = app.root.querySelectorAll(".set-row")[1];
  const leftSide = second.querySelector(".set-side");
  leftSide.value = "left";
  leftSide.listeners.get("change")();
  second.querySelector(".set-reps").value = "7";
  const saved = editor.read();
  assert.equal(saved.wednesday["band-row"][0].side, "right");
  assert.equal(saved.wednesday["band-row"][1].side, "left");
  editor.load(saved, today, "wednesday", false, history);
  const [restoredRight, restoredLeft] = app.root.querySelectorAll(".set-row");
  assert.equal(restoredRight.querySelector(".set-reps").value, 11);
  assert.equal(restoredLeft.querySelector(".set-previous").textContent, "Previous · Left · 6 reps · Bodyweight");
  restoredRight.querySelector(".set-side").value = "";
  assert.equal(Object.hasOwn(editor.read().wednesday["band-row"][0], "side"), false);
});

test("single-leg catalog demos keep unweighted reps and side selection in offline plans", () => {
  for (const id of ["fitnesslog-low-platform-step-up", "oedb-1740"]) {
    checkUnweightedSideLogging(id);
  }
});

function checkUnweightedSideLogging(id) {
  const { listing, FitnessLibrary: library } = offlineCatalogFixture("workouts.js");
  const date = "2026-03-02";
  const routine = { id: "routine-a", name: "Synthetic workout", exercises: [{ exerciseId: id, sets: 2, reps: 6 }] };
  const plan = { routines: [routine], schedule: { monday: routine.id }, customExercises: [] };
  library.loadOfflinePlan(library.makePlanExport(plan), library.offlineExerciseList(plan, {}, listing, true));
  assert.equal(library.getExercise(id).catalogDemo, id);

  const app = scheduleFixture();
  app.useExerciseLibrary(library);
  app.dates.set(date, { routine });
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load({}, date, "monday");
  const [left, right] = app.root.querySelectorAll(".set-row");
  for (const [set, side, reps] of [[left, "left", "6"], [right, "right", "7"]]) {
    const sidePicker = set.querySelector(".set-side");
    sidePicker.value = side;
    sidePicker.listeners.get("change")();
    set.querySelector(".set-reps").value = reps;
    assert.equal(set.querySelector(".set-resistance").value, "bodyweight");
    assert.equal(set.querySelector(".set-load").disabled, true);
  }
  const saved = editor.read();
  const sets = JSON.parse(JSON.stringify(saved.monday[id]));
  assert.deepEqual(sets.map(({ side, reps, resistance }) => ({ side, reps, resistance })), [
    { side: "left", reps: 6, resistance: "bodyweight" },
    { side: "right", reps: 7, resistance: "bodyweight" }
  ]);
  editor.load(saved, date, "monday");
  const restored = app.root.querySelectorAll(".set-row");
  assert.equal(restored[0].querySelector(".set-side").value, "left");
  assert.equal(restored[1].querySelector(".set-side").value, "right");
}

test("using previous values matches the side and set type and keeps today's partial input", () => {
  const app = scheduleFixture();
  const today = "2026-03-04";
  const id = "loaded-row";
  app.dates.set(today, { routine: { name: "Workout", exercises: [{ exerciseId: id, sets: 2, reps: 6 }] } });
  app.exercises.set(id, { loaded: true, perSide: true });
  const history = { "2026-03-03": { workouts: { tuesday: { [id]: [
    { reps: 4, side: "right", setType: "warm-up", resistance: "external-load", load: 6, unit: "kg" },
    { reps: 8, side: "right", resistance: "external-load", load: 20, unit: "lb", setup: "Old grip", rpe: 9, rir: 0 },
    { reps: 6, side: "left", resistance: "external-load", load: 12, unit: "kg" }
  ] } } } };
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load({}, today, "wednesday", false, history);
  const [work, warmup] = app.root.querySelectorAll(".set-row");
  const change = (row, selector, value, event = "change") => {
    const field = row.querySelector(selector);
    field.value = value;
    field.dispatchEvent(new Event(event, { bubbles: true }));
  };
  const copy = work.querySelector(".set-copy-previous");
  assert.equal(copy.hidden, true);
  change(work, ".set-side", "right");
  assert.match(work.querySelector(".set-previous").textContent, /8 reps · 20 lb/);
  change(work, ".set-load", "17", "input");
  assert.equal(copy.hidden, true);
  change(work, ".set-load", "", "input");
  change(work, ".set-setup", "Today’s grip", "input");
  change(work, ".set-rpe", "7");
  assert.equal(copy.hidden, false);
  copy.listeners.get("click")();
  assert.equal(copy.hidden, true);
  assert.equal(app.focused, work.querySelector(".set-reps"));
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read().wednesday[id][0])), {
    reps: 8, resistance: "external-load", load: 20, unit: "lb", side: "right", setup: "Today’s grip", rpe: 7
  });
  change(work, ".set-reps", "9", "input");
  copy.listeners.get("click")();
  assert.equal(work.querySelector(".set-reps").value, "9");

  change(warmup, ".set-side", "right");
  assert.equal(warmup.querySelector(".set-copy-previous").hidden, true);
  change(warmup, ".set-type", "warm-up");
  assert.match(warmup.querySelector(".set-previous").textContent, /4 reps · 6 kg · Warm-up/);
  warmup.querySelector(".set-copy-previous").listeners.get("click")();
  assert.equal(warmup.querySelector(".set-reps").value, "4");
  assert.equal(warmup.querySelector(".set-load-unit").value, "kg");
});

test("copying previous sets fills compatible blank rows and keeps today's saved and edited rows", () => {
  const storage = new Map();
  const app = scheduleFixture({
    sessionStorage: { getItem: (key) => storage.get(key), setItem: (key, value) => storage.set(key, value) }
  });
  const date = "2026-03-04";
  const id = "band-row";
  const today = { wednesday: { [id]: [{ reps: 12, resistance: "band-1" }] } };
  app.exercises.set(id, { equipmentGroup: "minimal_equipment" });
  app.dates.set(date, { routine: { name: "Workout", exercises: [{ exerciseId: id, sets: 6, reps: 10 }] } });
  const history = { "2026-03-03": { workouts: { tuesday: { [id]: [
    { reps: 6, resistance: "band-2" },
    { reps: 7, resistance: "band-3" },
    { reps: 8, resistance: "band-4" },
    { reps: 9, resistance: "band-5", setup: "Past setup", rpe: 9, rir: 2, note: "Past note" },
    { reps: 10, resistance: "bodyweight" },
    { reps: 11, resistance: "band-4" }
  ] } } } };
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load(today, date, "wednesday", false, history);
  while (app.root.querySelectorAll(".set-row").length < 6) {
    app.root.querySelector(".daily-add-set").dispatchEvent(new Event("click"));
  }
  const [, partial, edited, configured, blank, last] = app.root.querySelectorAll(".set-row");
  function change(row, selector, value, event = "input") {
    const field = row.querySelector(selector);
    field.value = value;
    field.dispatchEvent(new Event(event, { bubbles: true }));
  }
  change(partial, ".set-reps", "15");
  change(edited, ".set-resistance", "band-1", "change");
  change(configured, ".set-setup", "Today’s setup");
  const copy = app.root.querySelector(".exercise-copy-previous");
  assert.equal(copy.getAttribute("aria-disabled"), "false");
  copy.dispatchEvent(new Event("click"));
  assert.equal(app.root.querySelector(".exercise-copy-status").textContent, "2 sets copied to your draft.");
  assert.equal(copy.getAttribute("aria-disabled"), "true");
  assert.equal(edited.querySelector(".set-reps").value, "");
  assert.equal(configured.querySelector(".set-reps").value, "");
  assert.equal(configured.querySelector(".set-setup").value, "Today’s setup");
  assert.equal(blank.querySelector(".set-reps").value, "10");
  assert.equal(last.querySelector(".set-reps").value, "11");
  assert.equal(app.root.querySelector(".rest-timer").dataset.state, "idle");
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read().wednesday[id])), [
    { reps: 12, resistance: "band-1", setup: "" }, { reps: 15, resistance: "band-1", setup: "" },
    { reps: 10, resistance: "bodyweight", setup: "" }, { reps: 11, resistance: "band-4", setup: "" }
  ]);
  const draft = editor.snapshotDraft();
  assert.equal(draft.workouts.wednesday[id][2].resistanceEdited, true);
  assert.equal(app.draft.save({ ...draft, baseline: today, date, revision: 1, zone: "UTC" }), true);
  editor.restoreDraft(app.draft.materialize(app.draft.read(), today), "wednesday");
  const restored = app.root.querySelectorAll(".set-row");
  assert.equal(restored[2].querySelector(".set-resistance").value, "band-1");
  assert.equal(restored[2].querySelector(".set-reps").value, "");
  assert.equal(restored[3].querySelector(".set-reps").value, "");
  assert.equal(restored[4].querySelector(".set-reps").value, 10);
  assert.equal(restored[5].querySelector(".set-reps").value, 11);
  assert.deepEqual(today.wednesday[id], [{ reps: 12, resistance: "band-1" }]);
});

test("copying previous sets works with per-side timed rows and preserves sparse planned positions", () => {
  const app = scheduleFixture();
  const date = "2026-03-04";
  const id = "side-hold";
  const timed = (plannedSetNumber, side, durationSeconds) => ({
    plannedSetNumber, side, durationSeconds, resistance: "bodyweight"
  });
  app.exercises.set(id, { perSide: true, trackingType: "time" });
  app.dates.set(date, { routine: { name: "Workout", exercises: [
    { exerciseId: id, sets: 3, setTargets: [{ durationSeconds: 30 }, { durationSeconds: 30 }, { durationSeconds: 30 }] }
  ] } });
  const history = { "2026-03-03": { workouts: { tuesday: { [id]: [timed(1, "left", 25), timed(3, "right", 35)] } } } };
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load({}, date, "wednesday", false, history);
  const copy = app.root.querySelector(".exercise-copy-previous");
  assert.equal(copy.getAttribute("aria-disabled"), "true");
  const [first, skipped, third] = app.root.querySelectorAll(".set-row");
  for (const [row, side] of [[first, "left"], [skipped, "right"], [third, "right"]]) {
    const select = row.querySelector(".set-side");
    select.value = side;
    select.dispatchEvent(new Event("change", { bubbles: true }));
  }
  assert.equal(copy.getAttribute("aria-disabled"), "false");
  copy.dispatchEvent(new Event("click"));
  assert.equal(skipped.querySelector(".set-duration").value, "");
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read().wednesday[id])), [
    { ...timed(1, "left", 25), setup: "" }, { ...timed(3, "right", 35), setup: "" }
  ]);
  editor.load({}, date, "wednesday", true, history);
  assert.equal(app.root.querySelector(".exercise-copy-previous"), undefined);
});

test("single-set saves require the Quick Workout exercise or replacement to be saved for that date", () => {
  const app = scheduleFixture();
  const date = "2026-03-04", slot = "wednesday";
  const planned = "planned-press", substitute = "replacement-press";
  fixtureSetPlan(app, date, [{ exerciseId: planned, sets: 2, reps: 8 }]);
  const editor = app.logger.editor(app.root, app.picker, () => {}, {
    setSaving: { status: () => ({ label: "Save set", enabled: true }) }
  });
  const saveShown = (id) => !app.root.querySelectorAll("[data-exercise]")
    .find((card) => card.dataset.exercise === id).querySelector(".set-save").hidden;
  const exercise = (id) => ({ exerciseId: id, name: id });
  const savedQuick = { slot, exercises: [exercise(planned)] };
  const expandedQuick = { slot, exercises: [...savedQuick.exercises, exercise(substitute)] };
  const workouts = { [slot]: { [planned]: [{ reps: 8, resistance: "bodyweight" }] } };

  editor.load(workouts, date, slot, false, { [date]: { workouts, quickWorkout: savedQuick } }, savedQuick);
  editor.updateQuick(expandedQuick);
  assert.equal(saveShown(planned), true);
  assert.equal(saveShown(substitute), false);

  const savedSwaps = { [slot]: { [planned]: substitute } };
  editor.load({}, date, slot, false, {}, null, savedSwaps);
  assert.equal(saveShown(substitute), false);

  const swappedWorkouts = { [slot]: { [substitute]: [{ reps: 8, resistance: "bodyweight" }] } };
  editor.load(swappedWorkouts, date, slot, false, { [date]: { workouts: swappedWorkouts, exerciseSwaps: savedSwaps } },
    null, savedSwaps);
  assert.equal(saveShown(substitute), true);
  editor.updateExerciseSwaps({});
  assert.equal(saveShown(planned), false);
});

test("quick workouts use their saved slot, order and titles with live set controls", () => {
  const app = scheduleFixture();
  const date = "2026-03-04";
  const meta = { slot: "wednesday", exercises: [
    { exerciseId: "old-hold", name: "Saved hold name" },
    { exerciseId: "loaded-row", name: "Dumbbell row" }
  ] };
  app.dates.set(date, { routine: { name: "Assigned routine", exercises: [
    { exerciseId: "loaded-row", sets: 3, reps: 8, progression: { minReps: 8, maxReps: 12 } },
    { exerciseId: "regular-exercise", sets: 2, reps: 5 }
  ] } });
  app.exercises.set("old-hold", { archived: true });
  app.exercises.set("loaded-row", { loaded: true });
  const history = { "2026-03-03": { workouts: { tuesday: {
    "loaded-row": [{ reps: 6, resistance: "external-load", load: 12, unit: "kg" }]
  } } } };
  const workouts = { monday: { "regular-exercise": [{ reps: 6, resistance: "bodyweight" }] }, wednesday: {
    "agent-lift": [{ reps: 5, resistance: "bodyweight" }],
    "old-hold": [{ durationSeconds: 30, resistance: "bodyweight" }]
  } };
  const editor = app.logger.editor(app.root, app.picker, () => {}, { removeQuickExercise() {} });
  editor.load(workouts, date, "monday", false, history, meta);
  const cards = app.root.querySelectorAll("[data-exercise]");
  assert.deepEqual(cards.map(({ dataset }) => dataset.exercise), ["old-hold", "loaded-row", "agent-lift"]);
  assert.equal(app.picker.value, "wednesday");
  assert.match(app.picker.options.find(({ value }) => value === "wednesday").textContent, /Quick workout/);
  const [hold, row, agent] = cards;
  assert.equal(hold.querySelector("h3").textContent, "Saved hold name");
  assert.equal(hold.querySelector(".set-duration").valueAsNumber, 30);
  assert.equal(hold.querySelector(".set-reps"), undefined);
  assert.equal(row.querySelectorAll(".set-row").length, 1);
  assert.equal(row.querySelector(".daily-dose"), undefined);
  assert.equal(row.querySelector(".exercise-progression"), undefined);
  assert.match(row.querySelector(".set-previous").textContent, /6 reps · 12 kg/);
  assert.equal(app.root.querySelector(".rest-timer").hidden, false);
  assert.equal(agent.querySelector(".quick-remove-exercise"), undefined);
  assert.deepEqual(JSON.parse(JSON.stringify(editor.repeatExercises(workouts.wednesday, meta))), [
    { exerciseId: "old-hold", name: "Saved hold name" },
    { exerciseId: "agent-lift", name: "agent-lift" }
  ]);

  editor.select("monday");
  assert.equal(editor.snapshotDraft().selected, "monday");
  editor.select("wednesday");
  assert.deepEqual(app.root.querySelectorAll("[data-exercise]").map(({ dataset }) => dataset.exercise),
    ["old-hold", "loaded-row", "agent-lift"]);
});

test("an archived quick workout exercise starts with blank measurements from its earlier tracking fields", () => {
  const app = scheduleFixture();
  const date = "2026-03-04";
  const id = "old-carry";
  app.exercises.set(id, { archived: true });
  const history = { "2026-03-03": { workouts: { tuesday: {
    [id]: [{ durationSeconds: 30, distanceMeters: 25, resistance: "bodyweight" }]
  } } } };
  const editor = app.logger.editor(app.root, app.picker, () => {}, { removeQuickExercise() {} });
  editor.load({}, date, "wednesday", false, history);
  editor.updateQuick({ slot: "wednesday", exercises: [{ exerciseId: id, name: "Saved carry" }] });
  const row = app.root.querySelector(".set-row");
  assert.equal(row.querySelector(".set-reps"), undefined);
  assert.equal(row.querySelector(".set-duration").value, "");
  assert.equal(row.querySelector(".set-distance").value, "");
  assert.match(row.querySelector(".set-previous").textContent, /30 s · 25 m/);
  assert.equal(editor.read().wednesday?.[id]?.length ?? 0, 0);
  row.querySelector(".set-distance").value = "20";
  assert.equal(editor.read().wednesday[id][0].distanceMeters, 20);
});

test("quick redraw and removal preserve unrelated typed values and saved sets", () => {
  const app = scheduleFixture();
  const date = "2026-03-03";
  const selected = { exerciseId: "loaded-row", name: "Dumbbell row" };
  const timed = { exerciseId: "plank", name: "Plank" };
  const quick = { slot: "tuesday", exercises: [selected] };
  app.exercises.set(selected.exerciseId, { loaded: true });
  app.exercises.set(timed.exerciseId, { trackingType: "time" });
  let removed = null;
  const editor = app.logger.editor(app.root, app.picker, () => {}, {
    removeQuickExercise(id) { removed = id; }
  });
  editor.load({ tuesday: { "agent-lift": [{ reps: 7, resistance: "bodyweight" }] } }, date, "tuesday", false, {}, quick);
  const row = app.root.querySelector(".set-row");
  row.querySelector(".set-reps").value = "8";
  row.querySelector(".set-load").value = "18";
  row.querySelector(".set-rpe").value = "8.5";
  editor.updateQuick({ ...quick, exercises: [timed, selected] });
  const [plank, loaded] = app.root.querySelectorAll("[data-exercise]");
  plank.querySelector(".set-duration").value = "45";
  loaded.querySelector(".quick-remove-exercise").listeners.get("click")();
  assert.equal(removed, "loaded-row");
  const draft = editor.snapshotDraft();
  assert.equal(draft.selected, "tuesday");
  assert.equal(draft.workouts.tuesday[removed][0].reps, 8);
  assert.equal(draft.workouts.tuesday[removed][0].load, 18);
  assert.equal(draft.workouts.tuesday[removed][0].rpe, 8.5);

  editor.load({}, date, "tuesday");
  editor.updateQuick({ ...quick, exercises: [timed, selected] });
  editor.restoreDraft(draft.workouts, draft.selected);
  assert.equal(app.root.querySelector(".set-duration").valueAsNumber, 45);
  assert.equal(editor.read().tuesday[removed][0].load, 18);

  editor.removeQuick(removed, { ...quick, exercises: [timed] });
  const saved = editor.read().tuesday;
  assert.equal(Object.hasOwn(saved, removed), false);
  assert.equal(saved.plank[0].durationSeconds, 45);
  assert.equal(saved["agent-lift"][0].reps, 7);

  editor.load({}, "2026-03-05", "", true, {}, quick);
  editor.updateQuick(quick);
  assert.equal(app.root.querySelectorAll(".set-row").length, 0);
});

test("a superset preview separates real load progression from assisted resistance", () => {
  const app = scheduleFixture();
  const date = "2026-03-05";
  const progression = { minReps: 8, maxReps: 10, loadStep: 2.5, loadUnit: "kg" };
  app.dates.set(date, { routine: { name: "Workout", exercises: [
    { exerciseId: "row", sets: 1, reps: 8, pairedWithNext: true, progression },
    { exerciseId: "pull-up-machine", sets: 1, reps: 8, pairedWithNext: true, progression },
    { exerciseId: "dip-machine", sets: 1, reps: 8, progression },
    { exerciseId: "hold", sets: 1, reps: 8, progression },
  ] } });
  app.exercises.set("pull-up-machine", { loadMode: "assisted" });
  app.exercises.set("dip-machine", { name: "Band-assisted dip" });
  app.exercises.set("hold", { trackingType: "time" });
  const set = { reps: 10, resistance: "external-load", load: 40, unit: "kg" };
  const history = { "2026-03-04": { workouts: { wednesday: {
    row: [set], "pull-up-machine": [set], "dip-machine": [set],
  } } } };
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load({}, date, "thursday", true);
  editor.updateHistory(history);
  const superset = app.root.querySelector(".workout-superset");
  const [unassisted, ...assisted] = superset.querySelectorAll("[data-exercise]");
  assert.match(unassisted.querySelector(".exercise-progression-target").textContent, /8 reps per work set at 42.5 kg/);
  for (const card of assisted) {
    assert.match(card.querySelector(".exercise-progression-target").textContent, /Keep 10 reps per work set with 40 kg/);
    assert.match(card.querySelector(".exercise-progression-reason").textContent, /same assistance level/);
  }
  assert.equal(superset.querySelectorAll("[data-set-quantity]").length, 0);
  const timer = app.root.querySelectorAll("[data-exercise]").at(-1);
  assert.equal(timer.querySelector(".exercise-progression-reason").textContent, "This exercise tracks time.");
});

test("previous sets follow a stable exercise ID across weekdays and exclude the selected date", () => {
  const { previousWorkoutSets } = loadWorkoutLogger();
  const recent = [{ reps: 6, resistance: "external-load", load: 31, unit: "lb" }];
  const records = {
    "2026-10-12": { workouts: { monday: { "oedb-101": [{ reps: 5 }] } } },
    "2026-10-19": { workouts: { monday: { "floor-push-up": [{ reps: 12 }] } } },
    "2026-10-16": { workouts: { friday: { "oedb-101": recent } } },
    "2026-10-23": { workouts: { friday: { "oedb-101": [{ reps: 10 }] } } },
    "2026-10-24": { workouts: { saturday: { "oedb-101": [{ reps: 8 }] } } }
  };
  const sets = previousWorkoutSets(records, "2026-10-23", "friday");
  assert.equal(sets.get("oedb-101").date, "2026-10-16");
  assert.deepEqual(sets.get("oedb-101").sets, recent);
  assert.equal(sets.get("floor-push-up").sets[0].reps, 12);
});

test("a same-date tie prefers the matching workout slot without combining set lists", () => {
  const { previousWorkoutSets } = loadWorkoutLogger();
  const day = {
    workouts: {
      thursday: { "band-row": [{ reps: 8 }, { reps: 7 }] },
      monday: { "band-row": [{ reps: 4 }] }
    }
  };
  const sets = previousWorkoutSets({ "2026-10-22": day }, "2026-10-23", "monday");
  assert.equal(sets.get("band-row").sets.length, 1);
  assert.equal(sets.get("band-row").sets[0].reps, 4);
});

test("set notes stay in Setup, need a valid measurement on the same row, and do not copy to newly added sets", () => {
  const app = scheduleFixture();
  const date = "2026-03-02";
  const editor = app.logger.editor(app.root, app.picker, () => {});
  const history = { "2026-02-23": { workouts: { monday: { "regular-exercise": [
    { resistance: "bodyweight", reps: 7, note: "Earlier note stays in history" }
  ] } } } };
  editor.load({}, date, "monday", false, history);
  const row = app.root.querySelector(".set-row");
  const quantity = row.querySelector(".set-reps");
  const note = row.querySelector(".set-note");
  const details = row.querySelector(".set-details");
  const setupButton = row.querySelector(".set-setup-button");
  const summary = row.querySelector(".set-note-summary");
  const hint = row.querySelector(".set-note-hint");
  const toggle = () => setupButton.listeners.get("click")();
  const input = (field, value) => {
    field.value = value;
    field.dispatchEvent(new Event("input", { bubbles: true }));
  };
  assert.equal(note.parentElement.firstChild.textContent, "Set note");
  assert.equal(note.maxLength, 240);
  assert.equal(note.getAttribute("aria-describedby"), hint.id);
  assert.equal(details.hidden, true);
  assert.equal(summary.hidden, true);
  assert.equal(note.validity.valid, true);
  assert.doesNotMatch(row.querySelector(".set-previous").textContent, /Earlier note/);

  toggle();
  input(note, "  Full range\r\n<hold two beats>  ");
  assert.equal(summary.hidden, true);
  assert.equal(note.validity.valid, false);
  assert.equal(hint.textContent, "Log reps, duration, or distance on this set to save its note.");
  assert.equal(editor.snapshotDraft().workouts.monday["regular-exercise"][0].note, "  Full range\r\n<hold two beats>  ");
  assert.equal(Object.keys(editor.read({ omitEmpty: true }).monday).length, 0);
  toggle();
  assert.equal(summary.textContent, "Note: Full range\n<hold two beats>");
  assert.equal(summary.hidden, false);
  assert.equal(summary.querySelector("hold"), undefined);
  note.dispatchEvent(new Event("invalid"));
  assert.equal(details.hidden, false);
  assert.equal(setupButton.getAttribute("aria-expanded"), "true");
  input(quantity, "0");
  assert.equal(note.validity.valid, false);
  input(quantity, "8");
  assert.equal(note.validity.valid, true);
  assert.equal(hint.textContent, "Save the set with the workout to keep its note.");
  input(note, "bad\u0000text");
  assert.equal(note.getAttribute("aria-invalid"), "true");
  assert.equal(hint.textContent, "Invalid set note.");
  input(note, "Full range\n<hold two beats>");
  assert.equal(note.getAttribute("aria-invalid"), null);

  const read = editor.read({ omitEmpty: true });
  assert.equal(read.monday["regular-exercise"][0].note, "Full range\n<hold two beats>");
  app.root.querySelector(".daily-add-set").listeners.get("click")();
  assert.equal(app.root.querySelectorAll(".set-note").at(-1).value, "");

  editor.load({}, date, "monday", false, history);
  const blank = app.root.querySelector(".set-row");
  blank.querySelector(".set-copy-previous").listeners.get("click")();
  const copied = editor.read({ omitEmpty: true }).monday["regular-exercise"][0];
  assert.equal(copied.reps, 7);
  assert.equal(Object.hasOwn(copied, "note"), false);
  assert.deepEqual(Object.keys(editor.repeatExercises(read.monday)[0]), ["exerciseId", "name"]);

  editor.load(read, date, "monday", false, history);
  assert.equal(app.root.querySelector(".set-note-summary").hidden, false);
  assert.equal(app.root.querySelector(".set-note-summary").textContent, "Note: Full range\n<hold two beats>");
});

test("a set receipt updates untouched annotations and keeps the baseline for local annotation edits", () => {
  const app = scheduleFixture();
  const editor = app.logger.editor(app.root, app.picker, () => {});
  const firstOriginal = { resistance: "bodyweight", reps: 6, plannedSetNumber: 1, setup: "Original setup", note: "Original note" };
  const secondOriginal = { resistance: "bodyweight", reps: 7, plannedSetNumber: 2, setup: "Second setup", note: "Second note" };
  editor.load({ monday: { "regular-exercise": [firstOriginal, secondOriginal] } }, "2026-03-02", "monday");
  const [first, second] = app.root.querySelectorAll(".set-row");
  const setForFirst = { ...firstOriginal, reps: 8, setup: "Remote setup", note: "Remote note" };
  const setForSecond = { ...secondOriginal, reps: 9, setup: "Other remote setup" };
  delete setForSecond.note;
  first.querySelector(".set-reps").value = "8";
  second.querySelector(".set-reps").value = "9";
  second.querySelector(".set-setup").value = "  Keep my local edit  ";

  assert.deepEqual({ ...editor.confirmSet(first, 0, firstOriginal, setForFirst) }, setForFirst);
  assert.equal(first.querySelector(".set-setup").value, "Remote setup");
  assert.equal(first.querySelector(".set-note-summary").textContent, "Note: Remote note");
  const confirmed = editor.confirmSet(second, 1, secondOriginal, setForSecond);
  assert.equal(confirmed.reps, 9);
  assert.equal(confirmed.setup, "Second setup");
  assert.equal(confirmed.note, undefined);
  const draft = editor.read().monday["regular-exercise"];
  assert.equal(draft[1].setup, "  Keep my local edit  ");
  assert.equal(Object.hasOwn(draft[1], "note"), false);

  first.remove();
  const detached = editor.confirmSet(first, 0, firstOriginal, setForFirst);
  assert.equal(detached.setup, "Original setup");
  assert.equal(detached.note, "Original note");
});

test("saving validates notes in every edited workout slot and returns focus to the invalid note", () => {
  const app = scheduleFixture();
  const date = "2026-03-02";
  const editor = app.logger.editor(app.root, app.picker, () => {});
  const note = () => app.root.querySelector(".set-note");
  const reps = () => app.root.querySelector(".set-reps");
  const details = () => app.root.querySelector(".set-details");
  const input = (field, value) => {
    field.value = value;
    field.dispatchEvent(new Event("input", { bubbles: true }));
  };
  editor.load({}, date, "monday");
  input(reps(), "8");
  editor.select("tuesday");
  const raw = "  Control the descent\r\nSecond line  ";
  input(note(), raw);
  input(reps(), "2.5");
  editor.select("monday");

  assert.equal(editor.validateSetNotes(), false);
  assert.equal(app.picker.value, "tuesday");
  assert.equal(app.focused, note());
  assert.equal(details().hidden, false);
  assert.equal(note().value, raw);
  assert.match(note().customValidity, /Log reps, duration, or distance/);
  input(reps(), "9");
  editor.select("monday");
  assert.equal(editor.validateSetNotes(), true);
  assert.equal(app.picker.value, "monday");
  assert.equal(editor.read().tuesday["alternate-exercise"][0].note, "Control the descent\nSecond line");

  editor.select("tuesday");
  input(note(), "Unsupported\u0000input");
  editor.select("monday");
  assert.equal(editor.validateSetNotes(), false);
  assert.equal(app.picker.value, "tuesday");
  assert.equal(app.focused, note());
  assert.equal(note().value, "Unsupported\u0000input");
  assert.equal(note().customValidity, "Invalid set note.");
  input(note(), "   ");
  assert.equal(editor.validateSetNotes(), true);
  assert.equal(Object.hasOwn(editor.read().tuesday["alternate-exercise"][0], "note"), false);
});

test("an unsaved note is still reachable for validation after its exercise is replaced", () => {
  const app = scheduleFixture();
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load({}, "2026-03-02", "monday");
  app.root.querySelector(".set-note").value = "Note before the replacement";
  editor.updateExerciseSwaps({ monday: { "regular-exercise": "substitute" } });
  assert.deepEqual([...editor.exerciseOrder()], ["substitute", "regular-exercise"]);
  assert.equal(editor.validateSetNotes(), false);
  assert.equal(app.focused.value, "Note before the replacement");
  assert.match(app.focused.customValidity, /Log reps, duration, or distance/);
});

test("tab draft serialization omits private set notes and restores the original note by saved index", () => {
  const storage = new Map();
  const app = scheduleFixture({
    sessionStorage: { getItem: (key) => storage.get(key), setItem: (key, value) => storage.set(key, value) }
  });
  const date = "2026-03-02";
  const original = { monday: { "regular-exercise": [
    { reps: 6, resistance: "bodyweight", note: "First private note" },
    { reps: 8, resistance: "bodyweight", note: "Second private note", setup: "Slow cadence" }
  ] } };
  const editor = app.logger.editor(app.root, app.picker, () => {});
  editor.load(original, date, "monday");
  app.root.querySelector(".set-remove").listeners.get("click")();
  app.root.querySelector(".set-note").value = "New note while the tab stays open";
  app.root.querySelector(".set-reps").value = "9";
  const snapshot = editor.snapshotDraft();
  assert.equal(snapshot.workouts.monday["regular-exercise"][0].note, "New note while the tab stays open");
  assert.ok(app.draft.save({ ...snapshot, baseline: original, date, revision: 1, zone: "UTC" }));
  for (const serialized of storage.values()) assert.doesNotMatch(serialized, /private note|stays open|Slow cadence/);
  const stored = app.draft.read();
  assert.equal(stored.workouts.monday["regular-exercise"][0].savedIndex, 1);
  editor.restoreDraft(app.draft.materialize(stored, original), stored.selected);
  assert.equal(app.root.querySelector(".set-note").value, "Second private note");
  assert.equal(app.root.querySelector(".set-setup").value, "Slow cadence");
  assert.equal(app.root.querySelector(".set-reps").valueAsNumber, 9);
  app.root.querySelector(".set-row").scrollIntoView = ({ block }) => assert.equal(block, "center");
  assert.equal(editor.focusSavedSet("regular-exercise", 2), true);
  assert.equal(app.focused, app.root.querySelector(".set-row"));
});

test("earlier sessions preserve saved set details, cap each page, and leave the current draft alone", () => {
  const app = scheduleFixture();
  app.exercises.set("regular-exercise", { name: "Band row", perSide: true });
  const rep = (reps) => ({ "regular-exercise": [{ reps, resistance: "bodyweight" }] });
  const records = {
    "2026-02-02": { workouts: { monday: rep(6) } },
    "2026-02-20": { workouts: { friday: rep(9) } },
    "2026-02-27": { workouts: {
      thursday: { "regular-exercise": [{ reps: 9, resistance: "external-load", load: 31, unit: "lb", setType: "failure" }] },
      monday: { "regular-exercise": [
        { reps: 6, resistance: "band-3", load: 5, unit: "kg", setType: "warm-up", rpe: 7, rir: 0, setup: "<b>Low anchor</b>",
          note: "Stopped once\n<strong>Kept pace</strong>" },
        { durationSeconds: 45, distanceMeters: 127.5, resistance: "bodyweight", setType: "drop" }
      ] }
    } },
    "2026-02-06": { workouts: { saturday: rep(7) } },
    "2026-02-13": { workouts: { friday: rep(8) } },
    "2026-01-26": { workouts: { monday: rep(5) } },
    "2026-03-02": { workouts: { monday: rep(22) } },
    "2026-03-03": { workouts: { tuesday: rep(23) } },
    "2026-02-28": { workouts: { saturday: { "alternate-exercise": [{ reps: 24, resistance: "bodyweight" }] } } }
  };
  const recordedBefore = JSON.stringify(records);
  let edits = 0;
  const editor = app.logger.editor(app.root, app.picker, () => { edits += 1; });
  editor.load({}, "2026-03-02", "monday", false, {});
  const opener = app.root.querySelector(".exercise-history-open");
  assert.equal(opener.hidden, true);
  editor.updateHistory(records);
  assert.equal(opener.hidden, false);
  assert.equal(opener.attributes.get("aria-label"), "Earlier sessions for Band row");
  assert.equal(opener.type, "button");
  const draftInput = app.root.querySelector(".set-reps");
  draftInput.value = "11";
  const draftBefore = JSON.stringify(editor.snapshotDraft());
  assert.doesNotMatch(app.root.querySelector(".set-previous").textContent, /\+ 5 kg/);

  opener.listeners.get("click")();
  const dialog = app.body.querySelector(".workout-history-dialog");
  const sessions = () => dialog.querySelectorAll(".workout-history-session");
  const sessionKeys = () => sessions().map(({ dataset: { date, slot } }) => `${date}/${slot}`);
  assert.equal(dialog.attributes.get("aria-label"), "Earlier sessions for Band row");
  assert.deepEqual(sessionKeys(), ["2026-02-27/monday", "2026-02-27/thursday", "2026-02-20/friday", "2026-02-13/friday", "2026-02-06/saturday"]);
  assert.deepEqual(sessions()[0].querySelectorAll(".workout-history-set").map(({ textContent, value }) => [value, textContent]), [
    [1, "6 reps per side · Band 3 + 5 kg · Warm-up · RPE 7 · RIR 0 · <b>Low anchor</b>"],
    [2, "45 s · 127.5 m · Bodyweight · Drop set"]
  ]);
  assert.equal(sessions()[0].querySelector("b"), undefined);
  assert.equal(sessions()[0].querySelector(".workout-history-set-note").textContent, "Note: Stopped once\n<strong>Kept pace</strong>");
  assert.equal(sessions()[0].querySelector("strong"), undefined);
  assert.equal(sessions()[1].querySelector(".workout-history-set-note"), undefined);
  assert.equal(sessions()[1].querySelector(".workout-history-set").textContent, "9 reps per side · 31 lb · Failure");
  const older = dialog.querySelector(".workout-history-older");
  assert.equal(older.hidden, false);
  older.listeners.get("click")();
  assert.equal(sessions().length, 7);
  assert.deepEqual(sessionKeys().slice(-2), ["2026-02-02/monday", "2026-01-26/monday"]);
  assert.equal(older.hidden, true);
  assert.equal(app.focused, sessions()[5].querySelector("h3"));

  dialog.querySelector(".workout-history-close").listeners.get("click")();
  assert.equal(app.body.querySelector(".workout-history-dialog"), undefined);
  assert.equal(app.focused, opener);
  assert.equal(JSON.stringify(editor.snapshotDraft()), draftBefore);
  assert.equal(JSON.stringify(records), recordedBefore);
  assert.equal(edits, 0);
});

test("closing an earlier sessions dialog restores focus and changing the viewed date disposes it", () => {
  const app = scheduleFixture();
  const editor = app.logger.editor(app.root, app.picker);
  const records = { "2026-02-23": { workouts: { monday: { "regular-exercise": [{ reps: 5, resistance: "bodyweight" }] } } } };
  editor.load({}, "2026-03-02", "monday", false, records);
  const opener = app.root.querySelector(".exercise-history-open");
  const dialog = () => app.body.querySelector(".workout-history-dialog");
  opener.listeners.get("click")();
  dialog().close();
  assert.equal(dialog(), undefined);
  assert.equal(app.focused, opener);
  opener.listeners.get("click")();
  const oldDialog = dialog();
  editor.load({}, "2026-02-23", "monday", false, records);
  assert.equal(oldDialog.open, false);
  assert.equal(dialog(), undefined);
  assert.equal(app.root.querySelector(".exercise-history-open").hidden, true);
});

test("jumping to a saved workout set uses its saved index after a draft removal", () => {
  const app = scheduleFixture();
  const edit = app.logger.editor(app.root, app.picker, () => {});
  const sets = [4, 8, 12].map((reps) => ({ reps, resistance: "bodyweight" }));
  edit.load({ monday: { "regular-exercise": sets } }, "2026-03-02", "monday");
  const card = app.root.querySelector("[data-exercise]");
  const [first, second] = card.querySelectorAll(".set-row");
  first.querySelector(".set-remove").listeners.get("click")();
  let scrolled;
  second.scrollIntoView = ({ block }) => { scrolled = block; };
  assert.equal(edit.focusSavedSet("regular-exercise", 2), true);
  assert.equal(app.focused, second);
  assert.equal(scrolled, "center");
  assert.equal(second.attributes.get("aria-label"), "regular-exercise saved set 2");
  assert.equal(edit.focusSavedSet("regular-exercise", 1), false);
  assert.equal(edit.focusSavedSet("unrelated", 2), false);
  assert.equal(edit.read().monday["regular-exercise"][0].reps, 8);
});

test("the exercise jump follows the rendered workout, preserves the draft and closes on a date change", () => {
  const app = scheduleFixture();
  let edits = 0;
  const edit = app.logger.editor(app.root, app.picker, () => { edits += 1; });
  edit.load({}, "2026-03-02", "monday");
  const toolbar = app.root.querySelector(".exercise-jump-toolbar");
  const opener = toolbar.querySelector("button");
  const dialog = toolbar.querySelector("dialog");
  const choices = () => dialog.querySelector(".exercise-jump-choices").querySelectorAll("button");
  assert.equal(toolbar.hidden, true);

  app.exercises.set("side-plank", { name: "Side plank", trackingType: "time" });
  assert.equal(edit.addExerciseToSession("side-plank", "monday"), true);
  assert.equal(toolbar.hidden, false);
  const reps = app.root.querySelector(".set-reps");
  reps.value = "11";
  opener.listeners.get("click")();
  assert.equal(dialog.open, true);
  assert.deepEqual(choices().map((button) => button.textContent), ["regular-exercise", "Side plank"]);
  const [, destination] = app.root.querySelectorAll(".workout-exercise-title");
  let scrolled;
  destination.scrollIntoView = ({ block }) => { scrolled = block; };
  choices()[1].listeners.get("click")();
  assert.equal(dialog.open, false);
  assert.equal(app.focused, destination);
  assert.equal(scrolled, "center");
  assert.equal(edit.read().monday["regular-exercise"][0].reps, 11);
  assert.equal(edits, 0);

  opener.listeners.get("click")();
  edit.load({}, "2026-03-03", "tuesday", true);
  assert.equal(dialog.open, false);
  assert.equal(toolbar.hidden, true);
  assert.equal(app.root.querySelector(".workout-exercise-title").textContent, "alternate-exercise");
});

test("rest watches the deadline across delayed ticks and pauses without losing fractional seconds", () => {
  const { createRestClock } = loadWorkoutLogger();
  let time = 10_000;
  const clock = createRestClock(() => time);
  assert.equal(clock.start(30), true);
  time += 12_500;
  assert.equal(clock.read().seconds, 18);
  clock.pause();
  time += 25_000;
  assert.equal(clock.read().seconds, 18);
  assert.equal(clock.read().state, "paused");
  clock.resume();
  time += 17_000;
  assert.equal(clock.read().seconds, 1);
  time += 500;
  assert.equal(clock.read().seconds, 0);
  assert.equal(clock.read().state, "complete");
  clock.reset();
  assert.equal(clock.read().state, "idle");
});

test("invalid timer duration cannot replace a running rest", () => {
  const { createRestClock, restDuration } = loadWorkoutLogger();
  const clock = createRestClock(() => 0);
  assert.equal(restDuration(" 105 "), 105);
  for (const invalid of ["", "8.5", "+20", "3e1", "601", "4", null, Infinity]) {
    assert.equal(restDuration(invalid), null);
  }
  assert.equal(clock.start(90), true);
  assert.equal(clock.start(1000), false);
  assert.equal(clock.read().seconds, 90);
});

test("editing the rest duration keeps the active Start button label node stable", () => {
  const app = scheduleFixture();
  const date = "2026-03-04";
  app.dates.set(date, { routine: { name: "Rest workout", exercises: [
    { exerciseId: "regular-exercise", sets: 2, reps: 6 },
  ] } });
  const editor = app.logger.editor(app.root, app.picker, () => assert.fail("Rest must not log a workout"));
  editor.load({}, date, "wednesday");
  const timer = app.root.querySelector(".rest-timer");
  const start = timer.querySelector("button");
  const labelNode = start.firstChild;
  const duration = timer.querySelector(".rest-duration");
  duration.value = "240";
  duration.dispatchEvent(new Event("change", { bubbles: true }));
  assert.equal(timer.querySelector(".rest-time").textContent, "4:00");
  assert.equal(start.firstChild, labelNode);
  assert.equal(start.getAttribute("aria-label"), "Start rest timer");
  start.listeners.get("click")();
  assert.equal(timer.dataset.state, "running");
  assert.equal(start.getAttribute("aria-label"), "Pause rest timer");
});

function restRecoveryFixture({ clock, stored, scope = "synthetic-owner-scope", mode = "connected", digest } = {}) {
  const today = "2026-03-04";
  const app = scheduleFixture({
    sessionStorage: {
      getItem: (key) => stored.get(key) ?? null,
      setItem: (key, value) => stored.set(key, value),
      removeItem: (key) => stored.delete(key),
    },
    crypto: { subtle: { async digest(_algorithm, bytes) {
      if (digest) await digest;
      return Uint8Array.from(createHash("sha256").update(bytes).digest()).buffer;
    } } },
  }, () => clock.now);
  app.dates.set(today, { routine: { id: "sample", name: "Fixture", exercises: [
    { exerciseId: "fixture-squat", restSeconds: 30, sets: 2, reps: 6 },
  ] } });
  const editor = app.logger.editor(app.root, app.picker, () => assert.fail("Rest must not log a workout"), {
    restRecovery: { mode, scope: () => scope },
  });
  editor.load({ tuesday: { row: [{ reps: 3, resistance: "bodyweight" }] } }, today, "wednesday");
  editor.select("wednesday");
  const element = () => app.root.querySelector(".rest-timer");
  return {
    editor,
    state: () => element().dataset.state,
    display: () => element().querySelector(".rest-time").textContent,
    clickAction() { element().querySelector("button").listeners.get("click")(); },
    clickExerciseRest() {
      const start = app.root.querySelectorAll("button").find((button) =>
        button.getAttribute("aria-label") === "Start rest after fixture-squat (0:30)");
      start.listeners.get("click")();
    },
  };
}

test("the same rest session restores its paused fraction and elapsed deadline without touching any set", async () => {
  const settled = () => new Promise(setImmediate);
  const clock = { now: Date.parse("2026-03-04T08:00:00Z") };
  const stored = new Map();
  const open = () => restRecoveryFixture({ clock, stored });
  const first = open();
  await settled();
  first.clickExerciseRest();
  clock.now += 12_500;
  first.clickAction();
  clock.now += 63_000;
  const paused = open();
  await settled();
  assert.equal(paused.state(), "paused");
  assert.equal(paused.display(), "0:18");
  assert.equal(paused.editor.read().tuesday.row[0].reps, 3);
  assert.equal(paused.editor.read().wednesday["fixture-squat"].length, 0);
  assert(!JSON.stringify([...stored]).match(/synthetic-owner|wednesday|fixture-squat|2026-03-04/));
  paused.clickAction();
  clock.now += 17_000;
  const running = open();
  await settled();
  assert.equal(running.state(), "running");
  assert.equal(running.display(), "0:01");
  clock.now += 500;
  const complete = open();
  await settled();
  assert.equal(complete.state(), "complete");
  assert.equal(complete.display(), "0:00");
});

test("rest recovery is bound to the workout, owner scope, connected or offline mode, and reporting day", async () => {
  const settled = () => new Promise(setImmediate);
  const clock = { now: Date.parse("2026-03-04T08:00:00Z") };
  const stored = new Map();
  const open = (options = {}) => restRecoveryFixture({ clock, stored, ...options });
  const first = open();
  await settled();
  first.clickExerciseRest();
  first.clickAction();
  first.editor.select("tuesday");
  await settled();
  assert.equal(first.state(), "idle");
  first.editor.select("wednesday");
  await settled();
  assert.equal(first.state(), "paused");
  const differentOwner = open({ scope: "rotated-owner-scope" });
  const offline = open({ mode: "offline" });
  await settled();
  assert.equal(differentOwner.state(), "idle");
  assert.equal(offline.state(), "idle");
  offline.clickExerciseRest();
  offline.editor.clearRestRecovery();
  assert.equal(offline.state(), "idle");
  const offlineReopened = open({ mode: "offline" });
  await settled();
  assert.equal(offlineReopened.state(), "idle");
  clock.now = Date.parse("2026-03-05T00:00:00Z");
  const nextDay = open();
  await settled();
  assert.equal(nextDay.state(), "idle");
});

test("an exercise rest started during checkpoint lookup wins over the older saved pause", async () => {
  const clock = { now: Date.parse("2026-03-04T08:00:00Z") };
  const stored = new Map();
  const first = restRecoveryFixture({ clock, stored });
  await new Promise(setImmediate);
  first.clickExerciseRest();
  clock.now += 20_000;
  first.clickAction();
  let release;
  const digest = new Promise((resolve) => { release = resolve; });
  const reloaded = restRecoveryFixture({ clock, stored, digest });
  reloaded.clickExerciseRest();
  release();
  await new Promise(setImmediate);
  assert.equal(reloaded.state(), "running");
  assert.equal(reloaded.display(), "0:30");
  const saved = restRecoveryFixture({ clock, stored });
  await new Promise(setImmediate);
  assert.equal(saved.display(), "0:30");
});

test("the interval clock follows the schedule after suspended ticks, without an extra rest after the final set", () => {
  const { createIntervalClock } = loadWorkoutLogger();
  let time = 10_000;
  const clock = createIntervalClock(() => time);
  const stations = [{ name: "Plank", set: 1 }, { name: "Cycling", set: 1 }, { name: "Plank", set: 2 }];
  clock.start(stations, 4, 2);
  assert.equal(clock.read().state, "running");
  assert.equal(clock.read().phase.station, stations[0]);
  assert.equal(clock.read().next.kind, "rest");
  assert.equal(clock.read().nextWork, stations[1]);
  time += 5_500;
  assert.equal(clock.read().phase.kind, "rest");
  assert.equal(clock.read().seconds, 1);
  assert.equal(clock.read().nextWork, stations[1]);
  time += 7_000;
  assert.equal(clock.read().phase.station, stations[2]);
  assert.equal(clock.read().seconds, 4);
  assert.equal(clock.read().next, undefined);
  time += 3_500;
  assert.equal(clock.read().state, "complete");
  assert.equal(clock.read().seconds, 0);
});

test("pausing intervals preserves fractional time and skipping a paused phase keeps the new phase paused", () => {
  const { createIntervalClock } = loadWorkoutLogger();
  let time = 0;
  const clock = createIntervalClock(() => time);
  clock.start([{ name: "Plank" }, { name: "Bike" }], 6, 0);
  time += 1_400;
  clock.pause();
  time += 100_000;
  assert.equal(clock.read().seconds, 5);
  assert.equal(clock.read().phase.station.name, "Plank");
  clock.resume();
  time += 4_000;
  assert.equal(clock.read().seconds, 1);
  clock.pause();
  clock.skip();
  assert.equal(clock.read().state, "paused");
  assert.equal(clock.read().seconds, 6);
  assert.equal(clock.read().phase.station.name, "Bike");
  clock.skip();
  assert.equal(clock.read().state, "complete");
  clock.reset();
  assert.equal(clock.read().state, "idle");
  assert.equal(clock.read().phase, undefined);
});

test("the clock rebuilds explicit durations on restore and falls back for absent or invalid targets", () => {
  const { createIntervalClock } = loadWorkoutLogger();
  let time = 10_000;
  const clock = createIntervalClock(() => time);
  const stations = [
    { name: "Short hold", targetDurationSeconds: 1 }, { name: "Legacy hold" },
    { name: "Long hold", targetDurationSeconds: 600 }, { name: "Imported hold", targetDurationSeconds: "91" }
  ];
  assert.equal(clock.start(stations, 35, 3), true);
  assert.equal(clock.read().phase.duration, 1);
  time += 4_000;
  assert.equal(clock.read().phase.duration, 35);
  time += 38_000;
  clock.pause();
  assert.equal(clock.read().phase.duration, 600);
  const saved = clock.snapshot();
  const restored = createIntervalClock(() => time);
  assert.equal(restored.restore(saved, stations), true);
  assert.equal(restored.read().state, "paused");
  assert.equal(restored.read().seconds, 600);
  restored.skip();
  assert.equal(restored.read().phase.duration, 3);
  restored.skip();
  assert.equal(restored.read().phase.duration, 35);
  assert.equal(restored.read().next, undefined);
});

test("a planned interval circuit follows timed superset rounds without copying targets into set fields", () => {
  const app = scheduleFixture();
  const today = "2026-03-04";
  app.dates.set(today, { routine: { name: "Timed and untimed", exercises: [
    { exerciseId: "plank", sets: 2, reps: 60, pairedWithNext: true },
    { exerciseId: "squat", sets: 3, reps: 12, pairedWithNext: true },
    { exerciseId: "hang", sets: 1, reps: 10 }
  ] } });
  app.exercises.set("plank", { name: "Plank", trackingType: "time" });
  app.exercises.set("hang", { name: "Hang", trackingType: "time" });
  let edits = 0;
  const editor = app.logger.editor(app.root, app.picker, () => { edits += 1; });
  editor.load({}, today, "wednesday");
  const launch = app.root.querySelector(".interval-launch");
  assert.equal(launch.hidden, false);
  launch.listeners.get("click")();
  const dialog = app.body.querySelector(".workout-intervals");
  assert.equal(dialog.querySelector(".interval-order").textContent, "3 timed sets");
  const [work, rest] = dialog.querySelector(".interval-setup").querySelectorAll("input");
  const action = dialog.querySelector(".interval-action");
  assert.equal(work.value, "30");
  work.value = "0";
  action.listeners.get("click")();
  assert.equal(action.textContent, "Start intervals");
  assert.equal(work.attributes.get("aria-invalid"), "true");
  work.value = "20";
  rest.value = "0";
  action.listeners.get("click")();
  assert.equal(dialog.querySelector(".interval-phase").textContent, "Work · Plank · set 1");
  assert.equal(dialog.querySelector(".interval-next").textContent, "Next · Hang · set 1");
  dialog.querySelector(".interval-skip").listeners.get("click")();
  assert.equal(dialog.querySelector(".interval-phase").textContent, "Work · Hang · set 1");
  assert.equal(dialog.querySelector(".interval-next").textContent, "Next · Plank · set 2");
  dialog.querySelector(".interval-open-set").listeners.get("click")();
  assert.equal(dialog.open, false);
  assert.equal(app.focused.attributes.get("aria-label"), "Hang set 1 seconds");
  assert.equal(app.focused.value, "");
  assert.equal(edits, 0);
  assert.equal(editor.read().wednesday.hang.length, 0);

  launch.listeners.get("click")();
  assert.equal(dialog.querySelector(".interval-phase").textContent, "Work · Hang · set 1");
  editor.load({}, "2026-03-03", "tuesday");
  assert.equal(launch.hidden, true);
  assert.equal(dialog.open, false);
  editor.load({}, today, "wednesday");
  launch.listeners.get("click")();
  assert.equal(action.textContent, "Start intervals");
});

test("a mixed circuit honors exercise durations, the routine fallback, and rest in each paired round", () => {
  const app = scheduleFixture();
  const today = "2026-03-04";
  app.dates.set(today, { routine: { name: "Mixed targets", intervals: { workSeconds: 35, restSeconds: 6 }, exercises: [
    { exerciseId: "plank", sets: 2, durationSeconds: 18, pairedWithNext: true },
    { exerciseId: "squat", sets: 3, reps: 12, pairedWithNext: true },
    { exerciseId: "hang", sets: 1, pairedWithNext: true },
    { exerciseId: "side-plank", sets: 2, durationSeconds: 42 }
  ] } });
  for (const [id, name] of [["plank", "Plank"], ["hang", "Hang"], ["side-plank", "Side Plank"]]) {
    app.exercises.set(id, { trackingType: "time", name });
  }
  const editor = app.logger.editor(app.root, app.picker, () => assert.fail("A timer must not edit sets."));
  editor.load({}, today, "wednesday");
  app.root.querySelector(".interval-launch").listeners.get("click")();
  const dialog = app.body.querySelector(".workout-intervals");
  const [work, rest] = dialog.querySelector(".interval-setup").querySelectorAll("input");
  assert.equal(work.parentElement.textContent, "Fallback work seconds");
  assert.equal(work.parentElement.hidden, false);
  assert.deepEqual([work.value, rest.value], ["35", "6"]);
  assert.equal(dialog.querySelector(".interval-order").textContent, "5 timed sets · 4 with individual duration targets");
  const action = dialog.querySelector(".interval-action");
  action.listeners.get("click")();
  const skip = dialog.querySelector(".interval-skip");
  const workPhases = [["Plank", 1, "0:18"], ["Hang", 1, "0:35"], ["Side Plank", 1, "0:42"],
    ["Plank", 2, "0:18"], ["Side Plank", 2, "0:42"]];
  for (const [index, [name, set, timer]] of workPhases.entries()) {
    assert.equal(dialog.querySelector(".interval-phase").textContent, `Work · ${name} · set ${set}`);
    assert.equal(dialog.querySelector(".interval-time").textContent, timer);
    skip.listeners.get("click")();
    if (index < workPhases.length - 1) {
      assert.equal(dialog.querySelector(".interval-phase").textContent, "Rest");
      assert.equal(dialog.querySelector(".interval-time").textContent, "0:06");
      skip.listeners.get("click")();
    }
  }
  assert.equal(action.textContent, "Start again");
  assert.ok(app.root.querySelectorAll(".set-duration").every(({ value }) => value === ""));
  assert.equal(Object.values(editor.read().wednesday).flat().length, 0);
});

test("a compatible timed replacement keeps the source duration and leaves its actual set blank", () => {
  const app = scheduleFixture();
  const today = "2026-03-04";
  app.exercises.set("planned-hold", { trackingType: "time", name: "Planned hold" });
  app.exercises.set("replacement-hold", { trackingType: "time_weight", name: "Replacement hold" });
  app.exercises.set("replacement-ride", { trackingType: "distance_time", name: "Replacement ride" });
  app.dates.set(today, { routine: { name: "Fixed duration", exercises: [
    { exerciseId: "planned-hold", sets: 2, durationSeconds: 43 }
  ] } });
  const editor = app.logger.editor(app.root, app.picker, () => assert.fail("A timer must not edit sets."));
  editor.load({}, today, "wednesday", false, {}, null, { wednesday: { "planned-hold": "replacement-hold" } });
  assert.equal(app.root.querySelector(".daily-dose").textContent, "2 × 43 s");
  const launch = app.root.querySelector(".interval-launch");
  launch.listeners.get("click")();
  const dialog = app.body.querySelector(".workout-intervals");
  const work = dialog.querySelector(".interval-setup").querySelector("input");
  assert.equal(work.parentElement.hidden, true);
  assert.match(dialog.querySelector(".interval-order").textContent, /every set uses its exercise's saved duration/);
  const action = dialog.querySelector(".interval-action");
  action.listeners.get("click")();
  assert.equal(dialog.querySelector(".interval-phase").textContent, "Work · Replacement hold · set 1");
  assert.equal(dialog.querySelector(".interval-time").textContent, "0:43");
  dialog.querySelector(".interval-open-set").listeners.get("click")();
  assert.equal(app.focused.attributes.get("aria-label"), "Replacement hold set 1 seconds");
  assert.equal(app.focused.value, "");
  assert.equal(editor.read().wednesday["replacement-hold"].length, 0);

  editor.updateExerciseSwaps({ wednesday: { "planned-hold": "replacement-ride" } });
  launch.listeners.get("click")();
  assert.equal(work.parentElement.hidden, false);
  assert.equal(work.parentElement.textContent, "Work seconds");
  action.listeners.get("click")();
  assert.equal(dialog.querySelector(".interval-phase").textContent, "Work · Replacement ride · set 1");
  assert.equal(dialog.querySelector(".interval-time").textContent, "0:30");
});

function intervalCaptureFixture(exercises, { epoch, stored = new Map(), workouts = {}, restSeconds = 0 } = {}) {
  const today = "2026-03-04";
  const clock = epoch ?? { now: Date.parse(`${today}T08:00:00Z`) };
  const pending = new Map();
  let nextTimer = 0;
  const app = scheduleFixture({
    setTimeout(callback) { pending.set(++nextTimer, callback); return nextTimer; },
    clearTimeout(id) { pending.delete(id); },
    localStorage: {
      getItem: (key) => stored.get(key) ?? null,
      setItem: (key, value) => stored.set(key, value),
      removeItem: (key) => stored.delete(key)
    },
    crypto: { subtle: { async digest(_algorithm, bytes) {
      return Uint8Array.from(createHash("sha256").update(bytes).digest()).buffer;
    } } }
  }, () => clock.now);
  for (const [id, name, trackingType] of exercises) app.exercises.set(id, { name, trackingType });
  app.dates.set(today, { routine: { id: "capture", name: "Fixture intervals", intervals: { workSeconds: 30, restSeconds },
    exercises: exercises.map(([exerciseId, , , durationSeconds]) => ({ exerciseId, durationSeconds, sets: 1 })) } });
  const editor = app.logger.editor(app.root, app.picker, () => assert.fail("An ordinary input event handles draft edits."));
  editor.load(workouts, today, "wednesday");
  const edits = [];
  app.root.addEventListener("input", (event) => edits.push(event.target));
  return {
    app, editor, edits, clock, stored,
    async open() {
      app.root.querySelector(".interval-launch").listeners.get("click")();
      await new Promise(setImmediate);
      return app.body.querySelector(".workout-intervals");
    },
    advance(milliseconds, paint = true) {
      clock.now += milliseconds;
      if (paint) {
        for (const [id, callback] of [...pending]) {
          if (pending.delete(id)) callback();
        }
      }
    }
  };
}

test("using elapsed time fills one current draft after one whole second and never overwrites its measured time", async () => {
  const workouts = { wednesday: { row: [{ distanceMeters: 120, resistance: "external-load", load: 35, unit: "lb" }] } };
  const fixture = intervalCaptureFixture([["row", "Row", "distance_time", 45], ["plank", "Plank", "time", 45]],
    { workouts, restSeconds: 5 });
  const journalBefore = JSON.stringify(workouts);
  const dialog = await fixture.open();
  const [rowTime, plankTime] = fixture.app.root.querySelectorAll(".set-duration");
  const distance = fixture.app.root.querySelector(".set-distance");
  const load = fixture.app.root.querySelector(".set-load");
  const action = dialog.querySelector(".interval-action");
  const useElapsed = () => dialog.querySelector(".interval-use-elapsed");
  assert.equal(useElapsed(), undefined);
  action.listeners.get("click")();
  assert.equal(useElapsed().disabled, true);
  fixture.advance(999);
  useElapsed().listeners.get("click")();
  assert.equal(rowTime.value, "");
  assert.equal(fixture.edits.length, 0);

  fixture.advance(37_800);
  assert.equal(useElapsed().disabled, false);
  assert.equal(rowTime.value, "");
  const checkpoint = fixture.stored.get("fitnesslog:interval-checkpoint:v1");
  useElapsed().listeners.get("click")();
  assert.equal(rowTime.value, "38");
  assert.equal(plankTime.value, "");
  assert.equal(Number(distance.value), 120);
  assert.equal(Number(load.value), 35);
  assert.equal(dialog.querySelector(".interval-status").textContent, "38 s added to Row set 1 in the draft.");
  assert.equal(dialog.open, true);
  assert.equal(action.textContent, "Pause");
  assert.equal(dialog.querySelector(".interval-phase").textContent, "Work · Row · set 1");
  assert.equal(fixture.stored.get("fitnesslog:interval-checkpoint:v1"), checkpoint);
  assert.deepEqual(fixture.edits, [rowTime]);
  assert.equal(fixture.editor.read().wednesday.row[0].durationSeconds, 38);
  assert.equal(JSON.stringify(workouts), journalBefore);

  fixture.advance(1_500);
  assert.equal(dialog.querySelector(".interval-time").textContent, "0:05");
  useElapsed().listeners.get("click")();
  assert.equal(dialog.querySelector(".interval-status").textContent, "Row set 1 already has a time.");
  assert.equal(rowTime.value, "38");
  assert.deepEqual(fixture.edits, [rowTime]);
  fixture.advance(4_800);
  assert.equal(dialog.querySelector(".interval-phase").textContent, "Rest");
  assert.equal(useElapsed(), undefined);
  dialog.querySelector(".interval-skip").listeners.get("click")();
  assert.equal(plankTime.value, "");
  assert.deepEqual(fixture.edits, [rowTime]);
});

test("a restored pause captures elapsed work without including time spent paused", async () => {
  const exercises = [["plank", "Plank", "time", 45]];
  const first = intervalCaptureFixture(exercises);
  const firstDialog = await first.open();
  const firstAction = firstDialog.querySelector(".interval-action");
  firstAction.listeners.get("click")();
  first.advance(21_990);
  firstAction.listeners.get("click")();
  first.advance(180_000);

  const recovered = intervalCaptureFixture(exercises, { epoch: first.clock, stored: first.stored });
  const dialog = await recovered.open();
  const input = recovered.app.root.querySelector(".set-duration");
  assert.equal(dialog.querySelector(".interval-action").textContent, "Resume");
  assert.equal(input.value, "");
  dialog.querySelector(".interval-use-elapsed").listeners.get("click")();
  assert.equal(input.value, "21");
  assert.equal(dialog.querySelector(".interval-action").textContent, "Resume");
  assert.equal(dialog.querySelector(".interval-time").textContent, "0:24");
  assert.deepEqual(recovered.edits, [input]);
});

test("a stale capture press crossing a phase boundary changes neither the old nor the next station", async () => {
  const fixture = intervalCaptureFixture([["plank", "Plank", "time", 5], ["hang", "Hang", "time", 6]]);
  const dialog = await fixture.open();
  const [plankTime, hangTime] = fixture.app.root.querySelectorAll(".set-duration");
  const action = dialog.querySelector(".interval-action");
  action.listeners.get("click")();
  fixture.advance(2_000);
  const staleButton = dialog.querySelector(".interval-use-elapsed");
  assert.equal(staleButton.disabled, false);
  staleButton.focus();

  fixture.advance(4_500, false);
  assert.match(dialog.querySelector(".interval-phase").textContent, /Plank/);
  staleButton.listeners.get("click")();
  assert.match(dialog.querySelector(".interval-status").textContent, /interval changed/);
  assert.match(dialog.querySelector(".interval-phase").textContent, /Hang/);
  assert.equal(fixture.app.focused, action);
  assert.deepEqual([plankTime.value, hangTime.value], ["", ""]);
  assert.deepEqual(fixture.edits, []);
  const currentButton = dialog.querySelector(".interval-use-elapsed");
  assert.notEqual(currentButton, staleButton);
  staleButton.listeners.get("click")();
  assert.deepEqual(fixture.edits, []);
  currentButton.listeners.get("click")();
  assert.equal(hangTime.value, "1");
  assert.equal(plankTime.value, "");
  assert.deepEqual(fixture.edits, [hangTime]);
});

test("a delayed capture after the reporting day ends cannot fill the previous day", async () => {
  const fixture = intervalCaptureFixture([["plank", "Plank", "time", 45]], {
    epoch: { now: Date.parse("2026-03-04T23:59:54Z") }
  });
  const dialog = await fixture.open();
  const input = fixture.app.root.querySelector(".set-duration");
  const action = dialog.querySelector(".interval-action");
  action.listeners.get("click")();
  fixture.advance(2_000);
  const button = dialog.querySelector(".interval-use-elapsed");
  assert.equal(button.disabled, false);

  fixture.advance(4_200, false);
  button.listeners.get("click")();
  assert.equal(input.value, "");
  assert.deepEqual(fixture.edits, []);
  assert.equal(dialog.open, false);
  assert.equal(fixture.stored.has("fitnesslog:interval-checkpoint:v1"), false);
});

test("interval recovery matches the saved routine and keeps a paused checkpoint private", async () => {
  const checkpoint = "fitnesslog:interval-checkpoint:v1";
  const stored = new Map([
    ["fitnesslog:interval-work", "55"],
    ["fitnesslog:interval-rest", "9"]
  ]);
  const windowOptions = {
    localStorage: {
      getItem: (key) => stored.get(key) ?? null,
      setItem: (key, value) => stored.set(key, value),
      removeItem: (key) => stored.delete(key)
    },
    crypto: { subtle: { async digest(_algorithm, bytes) {
      return Uint8Array.from(createHash("sha256").update(bytes).digest()).buffer;
    } } }
  };
  const today = "2026-03-04";
  async function open(id, intervals, durationSeconds, restSeconds, finalRest) {
    const app = scheduleFixture(windowOptions);
    app.dates.set(today, { routine: { id, name: "Private routine title", intervals, exercises: [
      { exerciseId: "private-hold", sets: finalRest === undefined ? 2 : 1,
        ...(durationSeconds === undefined ? { reps: 60 } : { durationSeconds }), ...(restSeconds === undefined ? {} : { restSeconds }) },
      ...(finalRest === undefined ? [] : [{ exerciseId: "final-hold", sets: 1, durationSeconds: 30, restSeconds: finalRest }])
    ] } });
    app.exercises.set("private-hold", { name: "Private exercise title", trackingType: "time" });
    app.exercises.set("final-hold", { name: "Final hold", trackingType: "time" });
    const editor = app.logger.editor(app.root, app.picker, () => assert.fail("A timer must not edit sets."));
    editor.load({}, today, "wednesday");
    const launch = app.root.querySelector(".interval-launch");
    assert.equal(app.body.querySelector(".workout-intervals"), undefined);
    launch.listeners.get("click")();
    await new Promise(setImmediate);
    const dialog = app.body.querySelector(".workout-intervals");
    return { app, editor, dialog, action: dialog.querySelector(".interval-action") };
  }

  const first = await open("routine-a", { workSeconds: 30, restSeconds: 5 });
  const [work, rest] = first.dialog.querySelector(".interval-setup").querySelectorAll("input");
  assert.deepEqual([work.value, rest.value], ["30", "5"]);
  work.value = "42";
  first.action.listeners.get("click")();
  first.action.listeners.get("click")();
  const raw = stored.get(checkpoint);
  assert.doesNotMatch(raw, /private|routine-a|2026-03-04|wednesday/i);
  const saved = JSON.parse(raw);
  const legacyIdentity = JSON.stringify([{ zone: "UTC", date: today, slot: "wednesday", routineId: "routine-a" },
    [["private-hold", 1], ["private-hold", 2]]]);
  assert.equal(saved.context, createHash("sha256").update(legacyIdentity).digest("hex"));
  assert.equal(saved.snapshot.state, "paused");
  assert.equal(saved.snapshot.workSeconds, 42);
  assert.equal(stored.get("fitnesslog:interval-work"), "55");

  const other = await open("routine-b");
  assert.equal(other.action.textContent, "Start intervals");
  assert.equal(stored.get(checkpoint), raw);
  assert.equal(other.dialog.querySelector(".interval-setup").querySelectorAll("input")[0].value, "55");
  const recovered = await open("routine-a", { workSeconds: 37, restSeconds: 6 });
  assert.equal(recovered.action.textContent, "Resume");
  assert.equal(recovered.dialog.querySelector(".interval-time").textContent, "0:42");
  assert.equal(recovered.editor.read().wednesday["private-hold"].length, 0);
  const targeted = await open("routine-a", undefined, 44);
  assert.equal(targeted.action.textContent, "Start intervals");
  assert.equal(stored.get(checkpoint), raw);
  targeted.action.listeners.get("click")();
  targeted.action.listeners.get("click")();
  const targetedRaw = stored.get(checkpoint);
  assert.notEqual(JSON.parse(targetedRaw).context, saved.context);
  assert.equal((await open("routine-a", undefined, 49)).action.textContent, "Start intervals");
  assert.equal((await open("routine-a")).action.textContent, "Start intervals");
  assert.equal(stored.get(checkpoint), targetedRaw);
  const sameTarget = await open("routine-a", undefined, 44);
  assert.equal(sameTarget.action.textContent, "Resume");
  assert.equal(sameTarget.dialog.querySelector(".interval-time").textContent, "0:44");
  const withExplicitZero = await open("routine-a", undefined, 44, 0);
  assert.equal(withExplicitZero.action.textContent, "Start intervals");
  const [, restInput] = withExplicitZero.dialog.querySelector(".interval-setup").querySelectorAll("input");
  assert.equal(restInput.parentElement.hidden, true);
  withExplicitZero.action.listeners.get("click")();
  withExplicitZero.action.listeners.get("click")();
  assert.notEqual(stored.get(checkpoint), targetedRaw);
  assert.equal((await open("routine-a", undefined, 44, 0)).action.textContent, "Resume");
  assert.equal((await open("routine-a", undefined, 44, 1)).action.textContent, "Start intervals");
  const finalTarget = await open("routine-a", undefined, 44, 0, 5);
  finalTarget.action.listeners.get("click")();
  finalTarget.action.listeners.get("click")();
  assert.equal((await open("routine-a", undefined, 44, 0, 10)).action.textContent, "Resume");
  finalTarget.app.logger.clearIntervalRecovery();
  assert.equal(stored.has(checkpoint), false);
  assert.equal((await open("routine-a")).action.textContent, "Start intervals");
});
