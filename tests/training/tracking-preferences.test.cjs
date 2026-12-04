"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "..", "..", "app", "preferences.js"), "utf8");
const core = fs.readFileSync(path.join(__dirname, "..", "..", "app", "core.js"), "utf8");
const muscleModel = fs.readFileSync(path.join(__dirname, "..", "..", "app", "progress-muscles.js"), "utf8");
const copy = (value) => JSON.parse(JSON.stringify(value));

function fixture(initial = {}, legacyRecovery = false) {
  class Control {
    #value = "";
    checked = false;
    textContent = "";
    max = "999";
    validity = { badInput: false };
    children = [];
    listeners = new Map();
    addEventListener(event, callback) { this.listeners.set(event, callback); }
    fire(event) { return this.listeners.get(event)?.({ preventDefault() {} }); }
    get value() { return this.#value; }
    set value(value) { this.#value = String(value); }
    get valueAsNumber() { return Number(this.value); }
    reportValidity() { return true; }
    add(option) { this.children.push(option); if (!this.value) this.value = option.value; }
    append(...children) { this.children.push(...children); }
    replaceChildren(...children) { this.children = children; }
    querySelectorAll() { return this.fields ?? []; }
  }

  const controls = new Map();
  function byId(id) {
    if (!controls.has(id)) controls.set(id, new Control());
    return controls.get(id);
  }
  function fields(id, names) {
    const form = byId(id);
    form.fields = names.map((name) => Object.assign(new Control(), { name }));
    form.elements = Object.fromEntries(form.fields.map((control) => [control.name, control]));
    return form.elements;
  }
  const targets = fields("progress-target-form",
    ["trainingDaysPerWeek", "dailySteps", "nightlySleepMinutes", "proteinMealsPerDay", "produceMealsPerDay", "weightGrams"]);
  const tracking = fields("tracking-form", ["nutrition", "measurements", "health", "recovery"]);
  let state = { revision: 0, targets: {}, ...initial };
  let beforeWrite;
  const writes = [];
  const window = {
    dispatchEvent() { window.FitnessLog.configure({ timezone: "UTC", units: state.displayUnits ?? "metric" }); },
    localStorage: {
      getItem(key) {
        assert.equal(key, "fitness-log.show-joint-check-ins");
        return legacyRecovery ? "true" : null;
      }
    }
  };
  function fetch(url, options) {
    assert.equal(url, "./api/preferences");
    const response = (status) => ({ status, ok: status === 200, json: async () => copy(state) });
    if (options.method !== "PUT") return response(200);
    const input = JSON.parse(options.body);
    writes.push(input);
    if (beforeWrite) {
      beforeWrite();
      beforeWrite = undefined;
    }
    if (input.revision !== state.revision) return response(409);
    if (Object.hasOwn(input, "displayUnits")) {
      state = { ...state, revision: state.revision + 1, displayUnits: input.displayUnits ?? undefined };
      return response(200);
    }
    if (input.targetChanges || input.muscleSetTargetChanges) {
      const saved = { ...state.targets };
      for (const [name, value] of Object.entries(input.targetChanges ?? {})) {
        if (value === null) delete saved[name];
        else saved[name] = value;
      }
      const muscles = { ...state.muscleSetTargets };
      for (const [name, value] of Object.entries(input.muscleSetTargetChanges ?? {})) {
        if (value === null) delete muscles[name];
        else muscles[name] = value;
      }
      state = { ...state, revision: state.revision + 1, targets: saved };
      if (Object.keys(muscles).length) state.muscleSetTargets = muscles;
      else delete state.muscleSetTargets;
      return response(200);
    }
    const changes = { ...(state.tracking ?? {}) };
    for (const [name, value] of Object.entries(input.tracking)) {
      if (value === null) delete changes[name];
      else changes[name] = value;
    }
    state = { ...state, revision: state.revision + 1, tracking: changes };
    return response(200);
  }
  const context = vm.createContext({
    window, document: { getElementById: byId, createElement: () => new Control() }, fetch, AbortSignal,
    Option: class { constructor(text, value) { this.text = text; this.value = value; } }, CustomEvent: class {}
  });
  vm.runInContext(core, context);
  vm.runInContext(muscleModel, context);
  vm.runInContext(source, context);
  return {
    preferences: window.FitnessPreferences, tracking, targets, byId, writes,
    get server() { return copy(state); },
    remoteOnNextWrite(patch) { beforeWrite = () => { state = { ...state, ...patch, revision: state.revision + 1 }; }; },
    select(name, value) {
      if (name === "recovery") tracking[name].value = value;
      else tracking[name].checked = value;
      tracking[name].fire("change");
    },
    save: () => byId("tracking-form").fire("submit")
  };
}

test("inheritance leaves a sparse map, and Recovery can explicitly hide on any browser", async () => {
  const app = fixture({}, true);
  await app.preferences.refresh();
  assert.deepEqual(copy(app.preferences.trackingDefaults()), { nutrition: true, measurements: true, health: true, recovery: true });
  assert.deepEqual(copy(app.preferences.tracking()), {});
  assert.equal(app.tracking.nutrition.checked, true);
  assert.equal(app.tracking.recovery.value, "");
  app.select("recovery", "false");
  await app.save();
  assert.deepEqual(app.writes[0], { revision: 0, tracking: { recovery: false } });
  assert.deepEqual(copy(app.preferences.tracking()), { recovery: false });
  const detached = app.preferences.tracking();
  detached.recovery = true;
  assert.equal(app.preferences.tracking().recovery, false);
  app.select("recovery", "");
  await app.save();
  assert.deepEqual(app.writes[1].tracking, { recovery: null });
  assert.deepEqual(copy(app.preferences.tracking()), {});
});

test("saving targets sends only edited fields and clears an emptied field explicitly", async () => {
  const app = fixture({ targets: { proteinMealsPerDay: 2, dailySteps: 7000 } });
  await app.preferences.refresh();
  const form = app.byId("progress-target-form");
  app.targets.proteinMealsPerDay.value = "";
  app.targets.produceMealsPerDay.value = "3";
  form.fire("input");
  await form.fire("submit");
  assert.deepEqual(app.writes, [{ revision: 0, targetChanges: { proteinMealsPerDay: null, produceMealsPerDay: 3 } }]);
  assert.deepEqual(app.server.targets, { produceMealsPerDay: 3, dailySteps: 7000 });
});

test("weekly muscle targets stage multiple groups and save a sparse patch with other edited targets", async () => {
  const app = fixture({ targets: { dailySteps: 7000 }, muscleSetTargets: { chest: 8, lats: 10 } });
  await app.preferences.refresh();
  const form = app.byId("progress-target-form");
  const group = app.byId("muscle-set-target-group");
  const amount = app.byId("muscle-set-target-value");
  const choose = (name) => { group.value = name; group.fire("change"); };
  const enter = (value) => { amount.value = value; amount.fire("input"); };
  assert.equal(group.value, "abdominals");
  enter("6");
  choose("lats");
  assert.equal(amount.value, "10");
  enter("");
  choose("abdominals");
  assert.equal(amount.value, "6");
  app.targets.dailySteps.value = "7500";
  form.fire("input");
  await form.fire("submit");
  assert.deepEqual(app.writes, [{ revision: 0, targetChanges: { dailySteps: 7500 }, muscleSetTargetChanges: { abdominals: 6, lats: null } }]);
  assert.deepEqual(copy(app.preferences.muscleSetTargets()), { abdominals: 6, chest: 8 });
});

test("weekly muscle target conflicts rebase disjoint groups and preserve overlapping drafts", async () => {
  const app = fixture({ muscleSetTargets: { abdominals: 8, lats: 10 } });
  await app.preferences.refresh();
  const form = app.byId("progress-target-form");
  const amount = app.byId("muscle-set-target-value");
  amount.value = "9";
  amount.fire("input");
  app.remoteOnNextWrite({ muscleSetTargets: { abdominals: 8, lats: 11 } });
  await form.fire("submit");
  assert.deepEqual(app.writes, [
    { revision: 0, muscleSetTargetChanges: { abdominals: 9 } }, { revision: 1, muscleSetTargetChanges: { abdominals: 9 } }
  ]);
  assert.deepEqual(app.server.muscleSetTargets, { abdominals: 9, lats: 11 });

  amount.value = "12";
  amount.fire("input");
  app.remoteOnNextWrite({ muscleSetTargets: { abdominals: 13, lats: 11 } });
  await form.fire("submit");
  assert.equal(app.writes.length, 3);
  assert.equal(amount.value, "12");
  assert.equal(app.server.muscleSetTargets.abdominals, 13);
  assert.equal(app.byId("save-progress-targets").disabled, true);
  await app.preferences.refresh(true);
  assert.equal(amount.value, "13");
  assert.equal(app.preferences.hasPendingChanges(), false);
});

test("the weight target draft keeps its entry unit while display preferences change", async () => {
  const app = fixture({ targets: { weightGrams: 75000, dailySteps: 7000 } });
  const form = app.byId("progress-target-form");
  const field = app.targets.weightGrams;
  const unit = app.byId("target-weight-unit");
  await app.preferences.refresh();
  assert.equal(field.value, "75");
  field.value = "72.3";
  form.fire("input");

  const display = app.byId("display-units");
  display.value = "imperial";
  display.fire("change");
  await app.byId("display-units-form").fire("submit");
  assert.equal(field.value, "72.3");
  assert.notEqual(unit.textContent, "lb");
  await form.fire("submit");
  assert.deepEqual(app.writes, [
    { revision: 0, displayUnits: "imperial" }, { revision: 1, targetChanges: { weightGrams: 72300 } }
  ]);
  assert.equal(unit.textContent, "lb");
  assert.equal(field.value, "159.4");

  field.value = "159.40";
  form.fire("input");
  await form.fire("submit");
  assert.equal(app.writes.length, 2);
  field.value = "";
  form.fire("input");
  await form.fire("submit");
  assert.deepEqual(app.writes[2], { revision: 2, targetChanges: { weightGrams: null } });
  assert.deepEqual(app.server.targets, { dailySteps: 7000 });
});

test("a weight target save keeps a disjoint target changed by another tab", async () => {
  const app = fixture({ targets: { weightGrams: 75000, dailySteps: 7000 } });
  await app.preferences.refresh();
  const form = app.byId("progress-target-form");
  app.targets.weightGrams.value = "74.5";
  form.fire("input");
  app.remoteOnNextWrite({ targets: { weightGrams: 75000, dailySteps: 9000 } });
  await form.fire("submit");
  assert.deepEqual(app.writes, [0, 1].map((revision) => ({ revision, targetChanges: { weightGrams: 74500 } })));
  assert.deepEqual(app.server.targets, { weightGrams: 74500, dailySteps: 9000 });
  assert.equal(app.targets.dailySteps.value, "9000");
});

test("disjoint server changes rebase while unrelated local drafts remain intact", async () => {
  const app = fixture({ targets: { trainingDaysPerWeek: 3 } });
  await app.preferences.refresh();
  app.targets.trainingDaysPerWeek.value = "4";
  app.byId("progress-target-form").fire("input");
  app.byId("display-units").value = "imperial";
  app.byId("display-units").fire("change");
  app.select("nutrition", false);
  app.remoteOnNextWrite({ tracking: { recovery: true }, setupDismissed: true });
  await app.save();
  assert.deepEqual(app.writes, [0, 1].map((revision) => ({ revision, tracking: { nutrition: false } })));
  assert.deepEqual(app.server.tracking, { nutrition: false, recovery: true });
  assert.equal(app.tracking.recovery.value, "true");
  assert.equal(app.server.setupDismissed, true);
  assert.equal(app.targets.trainingDaysPerWeek.value, "4");
  assert.equal(app.byId("display-units").value, "imperial");
  assert.equal(app.server.targets.trainingDaysPerWeek, 3);
  assert.equal(app.server.displayUnits, undefined);
});

test("an overlapping edit asks for an explicit re-save and describes the server setting", async () => {
  const app = fixture();
  await app.preferences.refresh();
  app.select("recovery", "false");
  app.remoteOnNextWrite({ tracking: { recovery: true, health: false } });
  await app.save();
  assert.equal(app.writes.length, 1);
  assert.equal(app.server.tracking.recovery, true);
  assert.equal(app.tracking.recovery.value, "false");
  assert.equal(app.tracking.health.checked, false);
  assert.match(app.byId("tracking-status").textContent, /Joint check-ins \(on\).*save again/);
  assert.equal(app.byId("save-tracking").disabled, false);
  await app.save();
  assert.deepEqual(app.server.tracking, { recovery: false, health: false });
});

test("reset clears explicit overrides and keeps other saved categories", async () => {
  const app = fixture({ tracking: { nutrition: false, recovery: false }, displayUnits: "imperial", targets: { dailySteps: 7000 } }, true);
  await app.preferences.refresh();
  await app.byId("reset-tracking").fire("click");
  assert.deepEqual(app.writes, [{ revision: 0, tracking: { nutrition: null, recovery: null } }]);
  assert.deepEqual(app.server.tracking, {});
  assert.equal(app.tracking.nutrition.checked, true);
  assert.equal(app.tracking.recovery.value, "");
  assert.equal(app.preferences.trackingDefaults().recovery, true);
  assert.equal(app.server.displayUnits, "imperial");
  assert.deepEqual(app.server.targets, { dailySteps: 7000 });
});

test("reset reviews a tracking override that arrived concurrently", async () => {
  const app = fixture({ tracking: { nutrition: false } });
  await app.preferences.refresh();
  app.remoteOnNextWrite({ tracking: { nutrition: false, recovery: true } });
  await app.byId("reset-tracking").fire("click");
  assert.deepEqual(app.writes, [{ revision: 0, tracking: { nutrition: null } }]);
  assert.match(app.byId("tracking-status").textContent, /Joint check-ins \(on\).*save again/);
  assert.equal(app.tracking.recovery.value, "");
  await app.save();
  assert.deepEqual(app.writes[1].tracking, { nutrition: null, recovery: null });
  assert.deepEqual(app.server.tracking, {});
});
