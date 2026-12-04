"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "..", "..", "app", "getting-started.js"), "utf8");

function fixture(dismiss = () => {}) {
  class Element {
    constructor(tag) {
      this.tag = tag;
      this.children = [];
      this.dataset = {};
      this.attributes = new Map();
      this.handlers = new Map();
      this.classes = new Set();
      this.classList = { add: (...classes) => classes.forEach((value) => this.classes.add(value)) };
    }
    append(...children) { this.children.push(...children); }
    replaceChildren(...children) { this.children = children; }
    setAttribute(name, value) { this.attributes.set(name, value); }
    removeAttribute(name) { this.attributes.delete(name); }
    addEventListener(name, callback) { this.handlers.set(name, callback); }
    contains(target) { return this === target || this.children.some((child) => child.contains(target)); }
    click() { return this.handlers.get("click")?.(); }
  }

  const document = { createElement: (tag) => new Element(tag), activeElement: null };
  const window = {};
  vm.runInNewContext(source, { window, document });
  const root = document.createElement("section");
  root.id = "getting-started";
  const opened = [];
  let restored = 0;
  const card = window.FitnessGettingStarted.mount(root, {
    open: (action) => opened.push(action), dismiss, restoreFocus: () => { restored += 1; }
  });
  return {
    document, root, card, opened, get restored() { return restored; },
    heading: root.children[0].children[0], hide: root.children[0].children[1],
    actions: root.children[1].children, feedback: root.children[2]
  };
}

test("the small first-run region shows only when eligible and undismissed", () => {
  const app = fixture();
  assert.equal(app.root.hidden, true);
  assert.equal(app.root.attributes.get("role"), "region");
  assert.equal(app.root.attributes.get("aria-labelledby"), app.heading.id);
  assert.equal(app.heading.textContent, "Get started");
  app.card.update({ eligible: false, dismissed: false });
  assert.equal(app.root.hidden, true);
  app.card.update({ eligible: true, dismissed: false });
  assert.equal(app.root.hidden, false);
  app.card.update({ eligible: true, dismissed: true });
  assert.equal(app.root.hidden, true);
  assert.equal(app.restored, 0);
});

test("each shortcut sends its precise destination without changing card state", () => {
  const app = fixture();
  app.card.update({ eligible: true, dismissed: false });
  assert.equal(app.actions.length, 4);
  for (const control of app.actions) {
    assert.equal(control.type, "button");
    assert.match(control.textContent, /\S/);
    control.click();
  }
  assert.deepEqual(app.opened, ["starter", "routine", "history", "equipment"]);
  assert.equal(app.root.hidden, false);
});

test("a failed dismiss can be retried, pending clicks coalesce, and hiding restores focus", async () => {
  let attempt = 0;
  let fail;
  const app = fixture(() => ++attempt === 1 ? new Promise((_, reject) => { fail = reject; }) : Promise.resolve());
  app.card.update({ eligible: true, dismissed: false });
  app.document.activeElement = app.hide;
  assert.equal(app.hide.attributes.get("aria-label"), "Dismiss getting started");
  const pending = app.hide.click();
  assert.equal(app.hide.attributes.get("aria-disabled"), "true");
  await app.hide.click();
  assert.equal(attempt, 1);
  fail(new Error("Offline"));
  await pending;
  assert.match(app.feedback.textContent, /Try dismissing again/);
  assert.equal(app.feedback.attributes.get("role"), "status");
  assert.equal(app.root.hidden, false);
  await app.hide.click();
  assert.equal(attempt, 2);
  assert.equal(app.feedback.textContent, "");
  app.card.update({ eligible: true, dismissed: true });
  assert.equal(app.root.hidden, true);
  assert.equal(app.restored, 1);
});
