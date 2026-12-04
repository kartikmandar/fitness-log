"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { setImmediate: nextTurn } = require("node:timers/promises");
const test = require("node:test");
const vm = require("node:vm");

const script = readFileSync(require.resolve("../app/workout-duration-editor.js"), "utf8");
const date = "2026-12-03";
const id = "a0".repeat(16);
const reply = (value, status = 200) => ({ status, json: async () => value });

class Element {
  constructor() { this.children = []; this.events = {}; }
  addEventListener(name, callback) { this.events[name] = callback; }
  setAttribute() {}
  focus() { this.focused = true; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  click() { return this.events.click(); }
}

function fixture(request, { storage, scope, random = 0xa0 } = {}) {
  const targets = new Map();
  function node(selector) {
    if (!targets.has(selector)) targets.set(selector, new Element());
    return targets.get(selector);
  }
  const control = (name) => node(`[data-duration-${name}]`);
  const dialog = new Element();
  dialog.querySelector = node;
  dialog.showModal = () => { dialog.open = true; };
  dialog.close = () => { dialog.open = false; dialog.events.close(); };
  const opener = new Element();
  const fields = { minutes: new Element(), seconds: new Element(), include: new Element(), slot: new Element() };
  const form = control("form");
  form.elements = fields;
  form.reportValidity = () => true;
  const window = {
    sessionStorage: storage,
    FitnessLog: { formatDate: () => "Thursday" },
    FitnessActiveWorkout: { formatDuration: (seconds) => String(seconds) }
  };
  vm.runInNewContext(script, { window, URLSearchParams, document: { createElement: () => new Element() },
    crypto: { getRandomValues: (buffer) => buffer.fill(random) } });
  let changes = 0;
  const editor = window.FitnessWorkoutDurationEditor.mount(dialog, opener, {
    request, getDate: () => date, getSlot: () => "thursday", changed: () => { changes += 1; }
  });
  editor.show(true, false, scope);
  opener.click();
  return { control, fields, submit: () => form.events.submit({ preventDefault() {} }), changes: () => changes,
    open: () => opener.click(), setScope: (value) => editor.show(true, false, value) };
}

function sessionStorage() {
  const contents = new Map();
  return {
    getItem: (key) => contents.get(key) ?? null,
    setItem: (key, value) => contents.set(key, value),
    removeItem: (key) => contents.delete(key),
    contents
  };
}

test("the duration editor retries the exact manual entry when a save response is lost", async () => {
  let entries = [];
  const writes = [];
  const ui = fixture(async (_url, options) => {
    if (!options) return reply({ entries, nextBefore: null });
    writes.push(options.body);
    const body = JSON.parse(options.body);
    assert.deepEqual(body, { action: "add", id, date, slot: "thursday", seconds: 0 });
    entries = [{ id, date, slot: "thursday", source: "manual", seconds: 0, originalSeconds: 0, revision: 0, excluded: false }];
    if (writes.length === 1) throw new Error("Synthetic lost reply");
    return reply({ entry: entries[0] });
  });
  await nextTurn();
  ui.control("add").click();
  ui.fields.minutes.value = "0";
  await ui.submit();
  assert.equal(ui.control("save").textContent, "Retry save");
  assert(ui.fields.minutes.disabled);
  await ui.submit();
  await nextTurn();
  assert.equal(writes[0], writes[1]);
  assert.equal(ui.changes(), 1);
  assert.equal(ui.control("entries").children.length, 1);
});

test("an unconfirmed duration survives closing the dialog and reloading the same signed-in tab", async () => {
  const storage = sessionStorage();
  const scope = "a".repeat(64);
  const entries = new Map();
  const writes = [];
  const request = async (_url, options) => {
    if (!options) return reply({ entries: [...entries.values()], nextBefore: null });
    assert.equal(options.headers["X-Fitness-Log-Draft-Scope"], scope);
    writes.push(options.body);
    const body = JSON.parse(options.body);
    entries.set(body.id, { id: body.id, date, slot: body.slot, source: "manual",
      seconds: body.seconds, originalSeconds: body.seconds, revision: 0, excluded: false });
    if (writes.length === 1) throw new Error("Synthetic lost reply after commit");
    return reply({ entry: entries.get(body.id) });
  };

  const first = fixture(request, { storage, scope });
  await nextTurn();
  first.control("add").click();
  first.fields.minutes.value = "7";
  first.fields.seconds.value = "15";
  await first.submit();
  first.control("close").click();
  first.open();
  assert.equal(first.control("save").textContent, "Retry save");
  assert.equal(writes.length, 1);

  const reopened = fixture(request, { storage, scope, random: 0xab });
  assert.equal(reopened.control("save").textContent, "Retry save");
  assert.equal(reopened.fields.minutes.value, "7");
  assert.equal(reopened.fields.seconds.value, "15");
  assert.equal(reopened.control("back").disabled, true);
  assert.equal(writes.length, 1);
  await reopened.submit();
  await nextTurn();
  assert.equal(writes[1], writes[0]);
  assert.equal(entries.size, 1);
  assert.equal(reopened.changes(), 1);
  assert.equal(storage.contents.size, 0);
});

test("a restored original time stays in the retry, while a changed sign-in clears the old recovery", async () => {
  const storage = sessionStorage();
  const scope = "a".repeat(64);
  const entry = { id, date, slot: "thursday", source: "timer", seconds: 300, originalSeconds: 240, revision: 2, excluded: false };
  const writes = [];
  const request = async (_url, options) => {
    if (!options) return reply({ entries: [entry], nextBefore: null });
    writes.push(JSON.parse(options.body));
    throw new Error("Synthetic lost reply");
  };
  const first = fixture(request, { storage, scope });
  await nextTurn();
  first.control("entries").children[0].children[1].click();
  first.control("original-action").click();
  first.fields.include.checked = false;
  await first.submit();
  assert.deepEqual(writes, [{ action: "update", id, revision: 2, seconds: null, excluded: true }]);

  const reopened = fixture(request, { storage, scope });
  assert.equal(reopened.fields.minutes.value, "4");
  assert.equal(reopened.fields.include.checked, false);
  assert.equal(reopened.control("save").textContent, "Retry save");
  reopened.setScope("b".repeat(64));
  reopened.open();
  assert.equal(reopened.control("form").hidden, true);
  assert.equal(storage.contents.size, 0);
  assert.equal(writes.length, 1);
});

test("a conflicting edit preserves the entered time and waits for an explicit reload", async () => {
  const entry = { id, date, slot: "thursday", source: "timer", seconds: 300, originalSeconds: 240, revision: 2, excluded: false };
  let reads = 0;
  const ui = fixture(async (_url, options) => {
    if (!options) { reads += 1; return reply({ entries: [entry], nextBefore: null }); }
    assert.deepEqual(JSON.parse(options.body), { action: "update", id, revision: 2, seconds: 480, excluded: false });
    return reply({}, 409);
  });
  await nextTurn();
  ui.control("entries").children[0].children[1].click();
  ui.fields.minutes.value = "8";
  await ui.submit();
  assert.equal(ui.fields.minutes.value, "8");
  assert.equal(reads, 1);
  assert.equal(ui.changes(), 0);
  assert(ui.control("save").disabled);
  assert(ui.control("back").focused);
  ui.control("back").click();
  await nextTurn();
  assert.equal(reads, 2);
  assert.equal(ui.control("form").hidden, true);
});
