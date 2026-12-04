"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const partialDate = "2026-03-06";
const fullDate = "2026-03-07";
const app = readFileSync(join(__dirname, "../app/app.js"), "utf8");
const start = app.indexOf("\nfunction rows(items) {");
const end = app.indexOf("\nfunction changeWeek(week) {", start);

class Element {
  constructor(tagName) {
    this.tagName = tagName;
    this.children = [];
    this.hidden = false;
    this.open = false;
  }
  get textContent() { return (this.text ?? "") + this.children.map((child) => child.textContent).join(""); }
  set textContent(value) { this.text = value; this.children = []; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  close() { this.open = false; }
}

function prepare({ full = true } = {}) {
  class Clock extends Date {
    constructor(...args) { super(...(args.length ? args : ["2026-03-08T12:00:00Z"])); }
  }
  const context = vm.createContext({ window: {}, Date: Clock });
  for (const script of ["core.js", "health-view.js"]) {
    vm.runInContext(readFileSync(join(__dirname, "../app", script), "utf8"), context, { filename: script });
  }
  const { FitnessLog: log, FitnessHealthView: deviceHealth } = context.window;
  log.configure({ timezone: "UTC", units: "metric" });
  const { days, sleepStages } = deviceHealth.dailyObservations({ revision: 1, timezone: "UTC", days: {
    [partialDate]: { totalEnergyKcal: { value: 0.00001, provider: "health-connect", coverageSeconds: 3661, reportingDaySeconds: 82_800 } },
    ...(full ? { [fullDate]: { totalEnergyKcal: { value: 0, provider: "health-connect", coverageSeconds: 90_000, reportingDaySeconds: 90_000 } } } : {})
  } }, { start: "2026-03-01", end: "2026-03-08", zone: "UTC" });

  const elements = new Map();
  function element(id) {
    if (!elements.has(id)) elements.set(id, new Element("fixture"));
    return elements.get(id);
  }
  element("week-trend-range").value = "4";
  element("week-health-device-options").hidden = true;
  element("week-health-details").open = true;
  element("health-details").open = true;
  const records = Object.freeze({ [partialDate]: Object.freeze({ notes: "Already recorded" }) });
  const details = [];
  const tracking = { health: true, measurements: true };
  context.window.FitnessProgress = {
    defaultTrendWeeks: 4, render() {},
    renderHealthDetails(root, entries, week, options) { details.push({ root, entries, week, options }); }
  };
  Object.assign(context, {
    log, deviceHealth, element, records, document: { createElement: (tag) => new Element(tag) },
    activeDay: partialDate, activeWeek: "2026-03-02", firstDate: "2026-02-01", weekHealthSource: "",
    features: {}, storageReady: false, openProgressSource() {},
    shortDate: { month: "short", day: "numeric" }, isPreviewDay: () => false,
    preferences: { tracking: () => tracking }, healthWeeks: { current: () => ({ days, sleepStages }) },
    healthDay: { current: () => ({ days: {} }) },
  });
  assert(start >= 0 && end > start, "Load the actual app health renderers");
  vm.runInContext(app.slice(start, end), context, { filename: "app.js" });
  return { context, element, details, records, tracking };
}

test("the selected workout date shows the synced coverage label separately from its energy value", () => {
  const { context, element, details, records } = prepare();
  context.renderHealthDetails();
  const [name, value] = element("health-day-values").children[0].children[0].children;
  assert.match(name.textContent, /^Recorded total energy · Health Connect/);
  assert.equal(name.children.at(-1).tagName, "small");
  assert.equal(name.children.at(-1).textContent, "Partial day · 1 h 1 min 1 s of 23 h covered");
  assert.equal(value.textContent, "<0.0001 kcal");
  assert.equal(element("health-device-status").hidden, false);
  assert.strictEqual(details[0].entries, records);
  assert.deepEqual(Object.keys(details[0].options.totalEnergyDays), [partialDate, fullDate]);

  context.activeDay = fullDate;
  context.renderHealthDay();
  const [fullName, fullValue] = element("health-day-values").children[0].children[0].children;
  assert.equal(fullName.children.at(-1).textContent, "Full day");
  assert.equal(fullValue.textContent, "0 kcal");
});

test("Progress exposes partial-only chart context through the health option without adding a journal value", () => {
  const { context, element, details, records, tracking } = prepare({ full: false });
  context.renderWeek();
  assert.equal(element("week-health-source-control").hidden, false);
  assert.equal(details[0].root, element("week-health-details-content"));
  assert.strictEqual(details[0].entries, records);
  assert.deepEqual(Object.keys(details[0].options.totalEnergyDays), [partialDate]);
  assert.equal(details[0].options.totalEnergyDays[partialDate].coverageSeconds, 3661);

  tracking.health = false;
  context.renderWeek();
  assert.equal(element("week-health-source-control").hidden, true);
  assert.equal(element("week-health-details").open, false);
  assert.equal(details.length, 1);
});
