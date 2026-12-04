const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../app/agent-credentials.js"), "utf8");
const markup = fs.readFileSync(path.join(__dirname, "../app/index.html"), "utf8");
const id = "0123456789ab4def8123456789abcdef";
const secondId = "2123456789ab4def8123456789abcdef";
const token = "fl_" + "abcdefgh".repeat(5) + "ijk";
const issuedAt = "2026-03-16T10:00:00Z";
const expiresAt = "2026-04-15T10:00:00Z";
const scope = "measurements:read";
const credential = { id, label: "Local assistant", scopes: [scope], issuedAt, expiresAt, revokedAt: null };
const idle = () => new Promise(setImmediate);

function setup({ clipboard = true } = {}) {
  const calls = [];
  const outcomes = [];
  const observers = new Map();
  const copies = [];
  const questions = [];
  const nodes = new Map();
  const listeners = new Map();
  let grantConfirmation = true;
  const document = {
    hidden: false,
    addEventListener(event, callback) { listeners.set(event, callback); },
    getElementById: (key) => nodes.get(key),
    createElement(tag) { return element(tag); },
  };
  function element(tag) {
    const callbacks = new Map();
    return {
      tag, value: "", children: [], attributes: {}, dataset: {}, isConnected: true,
      classList: { toggle() {} },
      addEventListener(event, callback) { callbacks.set(event, callback); },
      dispatch(event) { return callbacks.get(event)?.({ preventDefault() {} }); },
      append(...children) { this.children.push(...children); },
      replaceChildren(...children) {
        function detach(old) {
          if (document.activeElement === old) document.activeElement = document.body;
          old.isConnected = false;
          for (const child of old.children) detach(child);
        }
        for (const old of this.children) detach(old);
        this.children = children;
      },
      setAttribute(name, value) { this.attributes[name] = value; },
      querySelector() { return this.summary; },
      focus() { document.activeElement = this; },
      select() { this.selected = true; },
    };
  }
  document.body = element("body");
  document.activeElement = document.body;
  for (const match of markup.matchAll(/<([a-z0-9-]+)[^<>]+\bid="([^"]+)"[^<>]*>/g)) {
    const [, tag, key] = match;
    assert(!nodes.has(key), "Duplicate DOM ID " + key);
    const field = element(tag);
    field.hidden = /\bhidden(?=\s|>)/.test(match[0]);
    field.open = false;
    if (tag === "details") field.summary = element("summary");
    nodes.set(key, field);
  }
  const get = (name) => nodes.get("agent-credential-" + name);
  const activity = (name) => nodes.get(`agent-activity${name ? `-${name}` : ""}`);
  const inputs = () => get("choices").children.flatMap((group) => group.children.slice(1).map((label) => label.children[0]));
  get("form").reset = () => {
    for (const field of inputs()) field.checked = false;
    get("label").value = "";
    get("days").value = "30";
    get("password").value = "";
  };
  let uuid = id;
  const window = {
    addEventListener(event, callback) { listeners.set(event, callback); },
    crypto: { randomUUID: () => [uuid.slice(0, 8), uuid.slice(8, 12), uuid.slice(12, 16), uuid.slice(16, 20), uuid.slice(20)].join("-") },
    navigator: clipboard ? { clipboard: { async writeText(value) { copies.push(value); } } } : {},
    confirm(text) { questions.push(text); return grantConfirmation; },
    fetch(url, options) {
      calls.push({ url, options });
      assert(outcomes.length, "Unexpected request for " + url);
      return Promise.resolve(outcomes.shift());
    },
    MutationObserver: class {
      constructor(callback) { this.callback = callback; }
      observe(field) { observers.set(field, this.callback); }
    },
  };
  class Clock extends Date {
    static now() { return Date.parse(issuedAt); }
  }
  vm.runInNewContext(source, { window, document, AbortSignal, Date: Clock, URL, URLSearchParams });

  function change(key, attribute, value) {
    const field = nodes.get(key);
    field[attribute] = value;
    observers.get(field)?.();
  }

  return {
    get, activity, calls, copies, questions, document, inputs,
    formBody: () => JSON.parse(calls.find(({ options }) => options.method === "POST")?.options.body),
    answer(payload, status = 200, retry = null) {
      outcomes.push({ status, headers: { get: () => retry }, async json() { return payload; } });
    },
    hold() {
      let release;
      outcomes.push(new Promise((resolve) => { release = resolve; }));
      return release;
    },
    async open() {
      change("settings-view", "hidden", false);
      change("agent-credentials", "open", true);
      change("agent-credential-new", "open", true);
      await idle();
    },
    prepare(password = "test-owner-secret") {
      get("label").value = credential.label;
      get("days").value = "30";
      get("password").value = password;
      const option = inputs().find((field) => field.value === scope);
      option.checked = true;
      get("choices").dispatch("change");
    },
    change,
    depart() { change("settings-view", "hidden", true); },
    hideDocument(hidden = true) { document.hidden = hidden; listeners.get("visibilitychange")(); },
    lifecycle: (event) => listeners.get(event)(),
    nextId(value) { uuid = value; },
    confirm(value) { grantConfirmation = value; },
  };
}

test("Agent access loads as a disclosure and permissions require an explicit choice", async () => {
  const app = setup();
  assert.equal(app.calls.length, 0);
  app.change("settings-view", "hidden", false);
  assert.equal(app.calls.length, 0);
  app.answer({ credentials: [], scopes: [scope, "workouts:write", "workouts:delete", "workout-timer:write"] });
  await app.open();
  assert.equal(app.calls.length, 1);
  const [{ url, options }] = app.calls;
  assert.equal(url, "./api/agent-credentials");
  assert.equal(options.cache, "no-store");
  assert.equal(options.credentials, "same-origin");
  assert.equal(options.redirect, "error");
  assert.equal(options.body, undefined);
  assert.equal(app.get("empty").hidden, false);
  assert.equal(app.get("connection").hidden, true);
  assert.match(app.get("connection-status").textContent, /command-line adapter/);
  assert.equal(app.get("issue").disabled, true);
  assert.deepEqual(app.inputs().map(({ value, checked }) => [value, checked]),
    [["workouts:write", false], ["workouts:delete", false], ["workout-timer:write", false], [scope, false]]);
  app.prepare();
  assert.equal(app.get("issue").disabled, false);
});

test("Agent access explains server-console creation and keeps credential management available", async () => {
  const app = setup();
  app.answer({ credentials: [credential], scopes: [scope], canIssue: false });
  app.get("password").value = "stale entry";
  await app.open();
  assert.equal(app.get("new").hidden, true);
  assert.equal(app.get("new").open, false);
  assert.equal(app.get("password").value, "");
  assert.equal(app.get("server-creation").hidden, false);
  const guide = markup.match(/id="agent-credential-server-creation" hidden>([\s\S]*?)<\/p>/)[1];
  assert.match(guide, /FITNESSLOG_DB/);
  assert.match(guide, /agent_tokens\.py create/);
  assert.match(guide, /FITNESSLOG_TOKEN_FILE/);
  assert.equal(app.get("issue").disabled, true);
  assert.equal(app.get("list").hidden, false);
  assert.equal(app.get("refresh").disabled, false);
  await app.get("form").dispatch("submit");
  assert.equal(app.calls.length, 1);
});

test("agent activity loads on open and renders only safe labels, timestamps and supported operation names", async () => {
  const app = setup();
  const cursor = "2026-03-16T10:00:00+00:00/receipt?20=";
  const label = "<img src=x onerror=alert(1)>";
  const operations = [
    ["log_workout_set", "Logged a workout set"], ["log_workout_sets", "Logged workout sets"],
    ["replace_workout_set", "Corrected a workout set"], ["remove_workout_set", "Removed a workout set"],
    ["change_workout_timer", "Changed the workout timer"],
    ["log_food_habits", "Recorded food habits"],
    ["log_body_measurements", "Recorded body measurements"], ["log_supplemental_completion", "Recorded supplemental completion"],
    ["propose_routine_draft", "Proposed a routine draft"], ["propose_workout_swap", "Proposed an exercise swap"],
    ["__proto__", "Agent change"]
  ];
  app.answer({ credentials: [], scopes: [scope] });
  await app.open();
  assert.equal(app.calls.length, 1);
  app.answer({ entries: operations.map(([operation], index) => ({ operation, occurredAt: issuedAt,
    credentialLabel: index === 0 ? label : null, id, token, payload: { sensitive: "Do not render this" } })), nextBefore: cursor });
  app.change("agent-activity", "open", true);
  await idle();
  const { url, options } = app.calls.at(-1);
  assert.equal(url, "./api/agent-credentials/activity");
  assert.equal(options.cache, "no-store");
  assert.equal(options.credentials, "same-origin");
  assert.equal(options.method, undefined);
  assert.equal(options.body, undefined);
  const list = app.activity("list");
  assert.equal(list.hidden, false);
  assert.deepEqual(list.children.map(row => row.children[0].children[0].textContent), operations.map(([, title]) => title));
  const [detail, time] = list.children[0].children;
  assert.deepEqual(detail.children.map(node => node.tag), ["strong", "p"]);
  assert.equal(detail.children[1].textContent, label);
  assert.equal(time.tag, "time");
  assert.equal(time.dateTime, "2026-03-16T10:00:00.000Z");
  assert.equal(list.children[1].children[0].children[1].textContent, "Previous credential");
  const rendered = JSON.stringify(list.children);
  for (const value of ["Do not render this", id, token]) assert(!rendered.includes(value));
  assert.equal(app.activity("more").textContent, "Load older");
  assert.match(markup, /id="agent-activity-status" role="status"/);
  assert.equal(app.activity("status").textContent, `${operations.length} recent changes loaded.`);
  app.answer({ entries: [{ operation: "log_workout_set", occurredAt: issuedAt, credentialLabel: "Former coach" }], nextBefore: null });
  app.activity("more").focus();
  await app.activity("more").dispatch("click");
  assert.equal(app.calls.at(-1).url, `./api/agent-credentials/activity?${new URLSearchParams({ before: cursor })}`);
  assert.equal(list.children.length, operations.length + 1);
  assert.equal(app.activity("more").hidden, true);
  assert.equal(app.document.activeElement, list.children[operations.length]);
  assert.equal(app.activity("status").textContent, "1 older change loaded.");
});

test("agent activity preserves rows and cursor on failure, offers Retry, and handles an empty first page", async () => {
  const app = setup();
  app.answer({ credentials: [], scopes: [scope] });
  await app.open();
  app.answer({ entries: [], nextBefore: null });
  app.change("agent-activity", "open", true);
  await idle();
  assert.equal(app.activity("status").textContent, "No accepted agent changes yet.");
  assert.equal(app.activity("more").hidden, true);
  app.change("agent-activity", "open", false);
  app.answer({ entries: [{ operation: "log_food_habits", occurredAt: issuedAt, credentialLabel: "Food coach" }], nextBefore: "2" });
  app.change("agent-activity", "open", true);
  await idle();

  const more = app.activity("more");
  const release = app.hold();
  const loading = more.dispatch("click");
  await more.dispatch("click");
  assert.equal(app.calls.length, 4);
  assert.equal(more.attributes["aria-disabled"], "true");
  release({ status: 503, headers: { get: () => null } });
  await loading;
  assert.equal(app.activity("list").children.length, 1);
  assert.equal(more.textContent, "Retry");
  assert.match(app.activity("status").textContent, /Could not load agent activity/);
  app.answer({ entries: [{ operation: "log_food_habits", occurredAt: "invalid date" }], nextBefore: null });
  await more.dispatch("click");
  assert.equal(app.activity("list").children.length, 1);
  assert.equal(more.textContent, "Retry");

  app.get("label").focus();
  app.answer({ entries: [], nextBefore: null });
  await more.dispatch("click");
  assert.equal(app.calls.at(-1).url, "./api/agent-credentials/activity?before=2");
  assert.equal(app.activity("status").textContent, "No older agent changes.");
  assert.equal(app.document.activeElement, app.get("label"));
});

test("a delayed activity request does not block credential creation or render after closing", async () => {
  const app = setup();
  app.answer({ credentials: [], scopes: [scope] });
  await app.open();
  const release = app.hold();
  app.change("agent-activity", "open", true);
  app.prepare();
  assert.equal(app.get("issue").disabled, false);
  app.answer({ credential, token }, 201);
  await app.get("form").dispatch("submit");
  assert.equal(app.get("token").value, token);
  app.change("agent-activity", "open", false);
  release({ status: 200, async json() {
    return { entries: [{ operation: "log_workout_set", occurredAt: issuedAt, credentialLabel: "Outdated label" }], nextBefore: null };
  } });
  await idle();
  assert.equal(app.activity("list").children.length, 0);
  assert.equal(app.activity("status").textContent, "");
  assert.equal(app.get("token").value, token);
  app.answer({}, 401);
  app.change("agent-activity", "open", true);
  await idle();
  assert.match(app.activity("status").textContent, /Sign in again/);
  assert.equal(app.activity("more").textContent, "Retry");
});

test("the owner can copy the configured endpoint and both secret-free client snippets", async () => {
  const app = setup();
  const endpoint = "https://bridge.example.test:8444/mcp";
  app.answer({ credentials: [], scopes: [scope], connection: { endpoint, hostOnly: false } });
  await app.open();
  assert.equal(app.get("connection").hidden, false);
  assert.match(app.get("connection-status").textContent, /configured for this installation/);
  assert.equal(app.get("endpoint").value, endpoint);
  app.prepare();
  app.answer({ credential, token }, 201);
  await app.get("form").dispatch("submit");
  assert.equal(app.get("http-secret-help").hidden, false);
  await app.get("copy-endpoint").dispatch("click");
  await app.get("copy-codex").dispatch("click");
  await app.get("copy-claude").dispatch("click");
  assert.equal(app.copies[0], endpoint);
  assert.match(app.copies[1], /^\[mcp_servers\.fitness_log\]/);
  assert.match(app.copies[1], /bearer_token_env_var = "FITNESSLOG_AGENT_TOKEN"/);
  assert.deepEqual(JSON.parse(app.copies[2]).mcpServers["fitness-log"], {
    type: "http", url: endpoint, headers: { Authorization: "Bearer ${FITNESSLOG_AGENT_TOKEN}" }
  });
  assert.ok(app.copies.every((text) => !text.includes(token)));
  assert.equal(app.calls.length, 2);
});

test("loopback setup is labeled and offers selectable text without clipboard access", async () => {
  const app = setup({ clipboard: false });
  const endpoint = "http://127.0.0.1:8781/mcp";
  app.answer({ credentials: [], scopes: [scope], connection: { endpoint, hostOnly: true } });
  await app.open();
  assert.match(app.get("connection-status").textContent, /server computer/);
  await app.get("copy-codex").dispatch("click");
  assert.equal(app.get("config-fallback").hidden, false);
  assert.equal(app.get("config").selected, true);
  assert.match(app.get("config").value, /127\.0\.0\.1:8781\/mcp/);
  app.answer({ credentials: [], scopes: [scope], connection: { endpoint: "http://example.test/mcp", hostOnly: false } });
  await app.get("refresh").dispatch("click");
  await idle();
  assert.equal(app.get("connection").hidden, true);
  assert.equal(app.get("http-secret-help").hidden, true);
  assert.equal(app.get("config").value, "");
});

test("issue sends only the chosen scopes and scrubs credentials after leaving Settings", async () => {
  const app = setup();
  app.answer({ credentials: [], scopes: [scope, "workouts:write"] });
  await app.open();
  app.prepare();
  app.answer({ credential, token }, 201);
  const pending = app.get("form").dispatch("submit");
  assert.equal(app.get("password").value, "");
  await pending;
  assert.deepEqual(app.formBody(), {
    label: credential.label, scopes: [scope], days: 30, password: "test-owner-secret", requestId: id,
  });
  assert.equal(app.get("list").children[0].dataset.credentialId, credential.id);
  assert.equal(app.get("secret").hidden, false);
  assert.equal(app.get("http-secret-help").hidden, true);
  const hint = markup.match(/id="agent-credential-secret-help">([\s\S]*?)<\/p>/)[1];
  assert.match(hint, /For the local adapter[\s\S]+FITNESSLOG_TOKEN_FILE/);
  assert.match(hint, /id="agent-credential-http-secret-help" hidden>For the HTTP bridge[\s\S]+FITNESSLOG_AGENT_TOKEN/);
  assert.equal(app.get("token").value, token);
  assert.equal(app.document.activeElement, app.get("copy"));
  assert.deepEqual(app.copies, []);
  await app.get("copy").dispatch("click");
  assert.deepEqual(app.copies, [token]);
  app.get("password").value = "leftover password";
  app.depart();
  assert.equal(app.get("password").value, "");
  assert.equal(app.get("token").value, "");
  assert.equal(app.get("secret").hidden, true);
  app.answer({ credentials: [credential], scopes: [scope] });
  await app.open();
  assert.equal(app.calls.at(-1).options.method, undefined);
  assert.equal(app.get("token").value, "");
});

test("a delayed successful issue cannot redisplay its token after switching tabs or closing the form", async () => {
  for (const leave of [
    (app) => app.hideDocument(),
    (app) => app.lifecycle("pagehide"),
    (app) => app.change("agent-credential-new", "open", false),
  ]) {
    const app = setup();
    app.answer({ credentials: [], scopes: [scope] });
    await app.open();
    app.prepare();
    const response = app.hold();
    const pending = app.get("form").dispatch("submit");
    leave(app);
    response({ status: 201, async json() { return { credential, token }; } });
    await pending;
    assert.equal(app.get("secret").hidden, true);
    assert.equal(app.get("token").value, "");
    assert.equal(app.get("password").value, "");
    assert.equal(app.calls.filter(({ options }) => options.method === "POST").length, 1);
  }
});

test("creation handles password failures and reconciles a collision through GET only", async () => {
  const app = setup();
  app.answer({ credentials: [], scopes: [scope] });
  await app.open();
  app.prepare("wrong secret");
  app.answer({}, 401);
  await app.get("form").dispatch("submit");
  assert.equal(app.get("password").value, "");
  assert.match(app.get("status").textContent, /owner password/);
  app.prepare();
  app.answer({}, 429, "120");
  await app.get("form").dispatch("submit");
  assert.match(app.get("status").textContent, /2 min/);
  app.prepare();
  app.answer({}, 409);
  app.answer({ credentials: [credential], scopes: [scope] });
  await app.get("form").dispatch("submit");
  assert.equal(app.calls.length, 5);
  assert.equal(app.calls.at(-1).options.method, undefined);
  assert.equal(app.calls.at(-1).options.body, undefined);
  assert.equal(app.get("secret").hidden, true);
  assert.equal(app.get("token").value, "");
  assert.match(app.get("status").textContent, /Revoke it before creating another/);
  assert.ok(app.get("status").textContent.includes(id));
  assert.equal(app.get("list").children[0].dataset.credentialId, id);
  assert.equal(app.get("list").children[0].children[0].children.at(-1).textContent, `ID ${id}`);
});

test("revocation requires confirmation, clears a displayed token and uses a bodyless request", async () => {
  const app = setup({ clipboard: false });
  const expired = { ...credential, id: secondId, expiresAt: "2026-03-15T10:00:00Z" };
  app.answer({ credentials: [expired], scopes: [scope] });
  await app.open();
  assert.match(app.get("list").children[0].children[0].children[1].textContent, /^Expired /);
  assert.equal(app.get("list").children[0].children.length, 1);
  app.prepare();
  app.answer({ credential, token }, 201);
  await app.get("form").dispatch("submit");
  await app.get("copy").dispatch("click");
  assert.equal(app.get("token").selected, true);
  const revoke = app.get("list").children[0].children[1];
  app.confirm(false);
  await revoke.dispatch("click");
  assert.equal(app.calls.length, 2);
  assert.equal(app.questions.length, 1);
  app.confirm(true);
  revoke.focus();
  app.answer({ revoked: true });
  await revoke.dispatch("click");
  assert.equal(app.calls.at(-1).url, `./api/agent-credentials/${credential.id}/revoke`);
  assert.equal(app.calls.at(-1).options.body, undefined);
  assert.equal(app.get("token").value, "");
  assert.equal(app.get("secret").hidden, true);
  assert.equal(app.get("list").children[0].children[0].children[1].textContent, "Revoked");
  assert.equal(app.get("list").children[0].children.length, 1);
  assert.equal(app.document.activeElement, app.get("refresh"));
});
