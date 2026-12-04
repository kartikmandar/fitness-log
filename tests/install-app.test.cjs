"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = readFileSync(path.join(__dirname, "../app/install-app.js"), "utf8");

function fixture(navigator, { secure = true, installed = false } = {}) {
  const handlers = new Map();
  const elements = new Map();
  const document = { getElementById: (id) => elements.get(id), activeElement: null };
  for (const id of ["install-app-settings", "install-app-instructions", "install-app-status",
    "install-app-button", "install-app-open-browser", "settings-title"]) {
    elements.set(id, {
      hidden: true,
      addEventListener(event, callback) { handlers.set(`${id}:${event}`, callback); },
      getAttribute(name) { return this[name] ?? null; },
      focus() { document.activeElement = this; }
    });
  }
  const section = elements.get("install-app-settings");
  const button = elements.get("install-app-button");
  const browserLink = elements.get("install-app-open-browser");
  browserLink.parentElement = { hidden: true };
  section.contains = (element) => element === button;
  const screen = { matches: installed, addEventListener: (event, callback) => handlers.set(event, callback) };
  const window = {
    navigator, isSecureContext: secure,
    matchMedia: (query) => {
      assert.equal(query, "(display-mode: standalone)");
      return screen;
    },
    addEventListener: (event, callback) => handlers.set(event, callback),
  };
  vm.runInNewContext(script, { window, document });
  return {
    section, button, browserLink, status: elements.get("install-app-status"), document,
    instructions: elements.get("install-app-instructions"), settingsTitle: elements.get("settings-title"),
    listensFor(name) { return handlers.has(name); },
    send(name, event) { return handlers.get(name)(event); },
    install() { return handlers.get("install-app-button:click")(); },
    setStandalone(value) { screen.matches = value; handlers.get("change")(); },
  };
}

test("the guide covers iPhone, desktop-mode iPad, Android, and insecure browser contexts", () => {
  const iphone = fixture({ userAgent: "iPhone", platform: "iPhone" });
  const ipad = fixture({ userAgent: "Safari on Mac", platform: "MacIntel", maxTouchPoints: 5 });
  const android = fixture({ userAgent: "Android", platform: "Linux" });
  const insecure = fixture({ userAgent: "Android", platform: "Linux" }, { secure: false });
  assert.match(iphone.instructions.textContent, /Share, then Add to Home Screen/);
  assert.equal(iphone.instructions.textContent, ipad.instructions.textContent);
  assert.match(android.instructions.textContent, /browser menu/);
  assert.match(insecure.instructions.textContent, /HTTPS address/);
  for (const page of [iphone, ipad, android, insecure]) {
    assert.equal(page.section.hidden, false);
    assert.equal(page.button.hidden, true);
    assert.equal(page.instructions.hidden, false);
    assert.equal(page.browserLink.parentElement.hidden, true);
    assert.equal(page.browserLink.getAttribute("href"), null);
  }
  insecure.send("beforeinstallprompt", { prompt() {}, preventDefault: assert.fail });
  assert.equal(insecure.button.hidden, true);
});

test("the current iPhone companion offers a fixed browser handoff instead of an install prompt", () => {
  const page = fixture({ userAgent: "iPhone FitnessLogiOS/0.1 FitnessLogBrowserHandoff/1" });
  assert.equal(page.section.hidden, false);
  assert.equal(page.browserLink.parentElement.hidden, false);
  assert.equal(page.browserLink.getAttribute("href"), "fitnesslog://browser");
  assert.equal(page.button.hidden, true);
  assert.equal(page.instructions.hidden, false);
  assert.match(page.instructions.textContent, /Add to Home Screen/);
  assert.equal(page.listensFor("beforeinstallprompt"), false);
});

test("legacy and unrecognized companion versions show manual Safari instructions without a handoff", () => {
  for (const capability of ["", " FitnessLogBrowserHandoff/10", " FitnessLogBrowserHandoff/1-extra",
    " OtherFitnessLogBrowserHandoff/1"]) {
    const page = fixture({ userAgent: `iPhone FitnessLogiOS/0.1${capability}` });
    assert.match(page.instructions.textContent, /Open your Fitness Log server address in Safari/, capability);
    assert.equal(page.button.hidden, true, capability);
    assert.equal(page.browserLink.parentElement.hidden, true, capability);
    assert.equal(page.browserLink.getAttribute("href"), null, capability);
    assert.equal(page.listensFor("beforeinstallprompt"), false, capability);
  }
});

test("a capability token without an exact numeric companion product keeps the Safari install guide", () => {
  for (const product of ["", "FitnessLogiOS/beta", "FitnessLogiOS/0.1-beta", "OtherFitnessLogiOS/0.1"]) {
    const page = fixture({ userAgent: `iPhone ${product} FitnessLogBrowserHandoff/1` });
    assert.match(page.instructions.textContent, /^In Safari, tap Share/, product);
    assert.equal(page.browserLink.parentElement.hidden, true, product);
    assert.equal(page.browserLink.getAttribute("href"), null, product);
  }
});

test("a native prompt is consumed once and focus returns to instructions when canceled", async () => {
  const page = fixture({ userAgent: "Android" });
  let prompted = 0;
  let prevented = false;
  let choose;
  const userChoice = new Promise((resolve) => { choose = resolve; });
  page.send("beforeinstallprompt", {
    preventDefault() { prevented = true; },
    prompt() { prompted += 1; },
    userChoice,
  });
  assert.equal(prevented, true);
  assert.equal(prompted, 0);
  assert.equal(page.button.hidden, false);
  assert.equal(page.instructions.hidden, true);
  page.button.focus();
  const first = page.install();
  await page.install();
  assert.equal(page.button.disabled, true);
  assert.equal(prompted, 1);
  choose({ outcome: "dismissed" });
  await first;
  assert.equal(page.instructions.hidden, false);
  assert.equal(page.status.textContent, "Installation canceled.");
  assert.equal(page.document.activeElement, page.instructions);
});

test("installed app contexts hide the guide and appinstalled restores Settings focus", async () => {
  const page = fixture({ userAgent: "Android" });
  page.send("beforeinstallprompt", { preventDefault() {}, prompt() {}, userChoice: { outcome: "accepted" } });
  page.button.focus();
  page.send("appinstalled");
  assert.equal(page.section.hidden, true);
  assert.equal(page.document.activeElement, page.settingsTitle);
  const safari = fixture({ userAgent: "iPhone", standalone: true });
  assert.equal(safari.section.hidden, true);
  assert.equal(safari.browserLink.parentElement.hidden, true);
  assert.equal(safari.browserLink.getAttribute("href"), null);
  const chromium = fixture({ userAgent: "Chrome" });
  chromium.setStandalone(true);
  assert.equal(chromium.section.hidden, true);
  chromium.setStandalone(false);
  assert.equal(chromium.section.hidden, false);
});
