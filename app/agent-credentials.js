"use strict";

(function (window, document) {
  const endpoint = "./api/agent-credentials";
  const scopeGroups = [
    ["Planning", [
      ["catalog:read", "Search the exercise catalog"],
      ["equipment:read", "Read active equipment"],
    ]],
    ["Routines", [
      ["routines:read", "Read routines and schedule"],
      ["routines:draft", "Propose routine changes (requires routine read access)"],
    ]],
    ["Workout log", [
      ["workouts:read", "Read workouts and sets"],
      ["workouts:write", "Record and correct workout sets"],
      ["workouts:delete", "Remove individual workout sets (requires workout read access)"],
      ["workout-timer:write", "Start, pause, resume, and end the shared workout timer"],
      ["targets:read", "Read weekly muscle targets"],
    ]],
    ["Food habits", [
      ["food:read", "Read food habits"],
      ["food:write", "Record food habits"],
    ]],
    ["Measurements", [
      ["measurements:read", "Read weight and waist"],
      ["measurements:write", "Record weight and waist"],
    ]],
    ["Supplemental routines", [
      ["supplemental:read", "Read supplemental checklists"],
      ["supplemental:write", "Record supplemental checklists"],
    ]],
  ];
  const scopeLabels = new Map(scopeGroups.flatMap(([, scopes]) => scopes));
  const activityLabels = new Map([
    ["log_workout_set", "Logged a workout set"],
    ["log_workout_sets", "Logged workout sets"],
    ["replace_workout_set", "Corrected a workout set"],
    ["remove_workout_set", "Removed a workout set"],
    ["change_workout_timer", "Changed the workout timer"],
    ["log_food_habits", "Recorded food habits"],
    ["log_body_measurements", "Recorded body measurements"],
    ["log_supplemental_completion", "Recorded supplemental completion"],
    ["propose_routine_draft", "Proposed a routine draft"],
    ["propose_workout_swap", "Proposed an exercise swap"],
  ]);
  const byId = (id) => document.getElementById(id);
  const settings = byId("settings-view");
  const card = byId("agent-credentials");
  if (!settings || !card) return;

  const connection = byId("agent-credential-connection");
  const connectionStatus = byId("agent-credential-connection-status");
  const mcpEndpoint = byId("agent-credential-endpoint");
  const configFallback = byId("agent-credential-config-fallback");
  const configText = byId("agent-credential-config");
  const refresh = byId("agent-credential-refresh");
  const activity = byId("agent-activity");
  const activityList = byId("agent-activity-list");
  const activityStatus = byId("agent-activity-status");
  const activityMore = byId("agent-activity-more");
  const list = byId("agent-credential-list");
  const empty = byId("agent-credential-empty");
  const feedback = byId("agent-credential-status");
  const serverCreation = byId("agent-credential-server-creation");
  const newCredential = byId("agent-credential-new");
  const form = byId("agent-credential-form");
  const label = byId("agent-credential-label");
  const days = byId("agent-credential-days");
  const choices = byId("agent-credential-choices");
  const password = byId("agent-credential-password");
  const issue = byId("agent-credential-issue");
  const secret = byId("agent-credential-secret");
  const token = byId("agent-credential-token");
  const httpSecretHelp = byId("agent-credential-http-secret-help");
  const copy = byId("agent-credential-copy");
  const dismiss = byId("agent-credential-dismiss");
  const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
  const scopePattern = /^[a-z][a-z0-9-]*:[a-z][a-z0-9-]*$/;
  const idPattern = /^[a-f0-9]{32}$/;
  const tokenPattern = /^fl_[A-Za-z0-9_-]{43}$/;
  const hasSecureRandom = typeof window.crypto?.randomUUID === "function";
  const locallyRevoked = new Set();
  let visible = false;
  let pageSuspended = false;
  let viewVersion = 0;
  let secretVersion = 0;
  let busy = false;
  let ready = false;
  let canIssue = false;
  let credentials = [];
  let scopeInputs = [];
  let revokeButtons = [];
  let activityVisible = false;
  let activityVersion = 0;
  let activityBusy = false;
  let activityBefore = null;

  function node(tag, className = "", text = "") {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text) element.textContent = text;
    return element;
  }

  function status(text = "", error = false) {
    feedback.textContent = text;
    feedback.classList.toggle("error", error);
  }

  function shown() {
    return !pageSuspended && !document.hidden && !settings.hidden && card.open;
  }

  function clearSensitive() {
    secretVersion += 1;
    password.value = "";
    token.value = "";
    secret.hidden = true;
  }

  function disableControls() {
    refresh.disabled = busy;
    issue.disabled = busy || !ready || !canIssue || !hasSecureRandom || !scopeInputs.some((input) => input.checked);
    for (const button of revokeButtons) button.disabled = busy;
  }

  async function request(url, expected, options = {}) {
    const response = await window.fetch(url, {
      credentials: "same-origin", cache: "no-store", redirect: "error",
      signal: AbortSignal.timeout?.(12_000), ...options,
    });
    if (response.status !== expected) {
      const error = new Error("Agent access request failed.");
      error.status = response.status;
      error.retryAfter = Number(response.headers.get("Retry-After"));
      throw error;
    }
    return response.json();
  }

  function validScopes(scopes) {
    return Array.isArray(scopes) && scopes.every((scope) => typeof scope === "string" && scopePattern.test(scope)) &&
      new Set(scopes).size === scopes.length;
  }

  function configuredEndpoint(value) {
    if (typeof value?.endpoint !== "string" || typeof value.hostOnly !== "boolean") return null;
    let url;
    try { url = new URL(value.endpoint); } catch { return null; }
    if (url.username || url.password || url.pathname !== "/mcp" || url.search || url.hash ||
        !(url.protocol === "https:" || (value.hostOnly && url.protocol === "http:"))) return null;
    return { endpoint: url.href, hostOnly: value.hostOnly };
  }

  function renderConnection(value) {
    const configured = configuredEndpoint(value);
    mcpEndpoint.value = configured?.endpoint ?? "";
    connection.hidden = !configured;
    if (httpSecretHelp) httpSecretHelp.hidden = !configured;
    configFallback.hidden = true;
    configText.value = "";
    if (!configured) {
      connectionStatus.textContent = "Use the command-line adapter for local access, or enable the optional HTTP bridge.";
      return;
    }
    connectionStatus.textContent = configured.hostOnly ? "HTTP bridge configured for clients on the server computer." :
      "HTTP bridge configured for this installation.";
  }

  function validDate(value) {
    return typeof value === "string" && Number.isFinite(Date.parse(value));
  }

  function showActivityStatus(text = "", error = false) {
    activityStatus.textContent = text;
    activityStatus.classList.toggle("error", error);
  }

  function activityShown() {
    return shown() && Boolean(activity?.open);
  }

  function activityRow(entry) {
    if (typeof entry?.operation !== "string" || !validDate(entry.occurredAt)) {
      throw new Error("Agent activity could not be verified.");
    }
    const item = node("li");
    const date = new Date(entry.occurredAt);
    const time = node("time", "hint", dateTime.format(date));
    time.dateTime = date.toISOString();
    const credential = typeof entry.credentialLabel === "string" ? entry.credentialLabel.trim() : "";
    const details = node("div", "agent-credential-summary");
    details.append(node("strong", "", activityLabels.get(entry.operation) ?? "Agent change"),
      node("p", "hint", credential || "Previous credential"));
    item.append(details, time);
    return item;
  }

  async function loadActivity() {
    if (!activityShown() || activityBusy) return;
    const version = activityVersion;
    const current = () => version === activityVersion && activityShown();
    const before = activityBefore;
    activityBusy = true;
    activityMore.setAttribute("aria-disabled", "true");
    activityList.setAttribute("aria-busy", "true");
    showActivityStatus(before === null ? "Loading agent changes…" : "Loading older changes…");
    try {
      const query = before === null ? "" : `?${new URLSearchParams({ before })}`;
      const data = await request(`${endpoint}/activity${query}`, 200);
      if (!current()) return;
      if (!Array.isArray(data?.entries) || (data.nextBefore !== null &&
          (typeof data.nextBefore !== "string" || !data.nextBefore.trim() || data.nextBefore.length > 512 ||
            data.nextBefore === before || data.entries.length === 0))) {
        throw new Error("Agent activity could not be verified.");
      }
      const rows = data.entries.map(activityRow);
      const moveFocus = data.nextBefore === null && document.activeElement === activityMore;
      activityList.append(...rows);
      if (rows.length) activityList.hidden = false;
      activityBefore = data.nextBefore;
      activityMore.hidden = activityBefore === null;
      activityMore.textContent = "Load older";
      const count = rows.length;
      const changes = count === 1 ? "change" : "changes";
      showActivityStatus(count ? `${count} ${before === null ? "recent" : "older"} ${changes} loaded.` :
        before === null ? "No accepted agent changes yet." : "No older agent changes.");
      if (moveFocus) {
        if (rows[0]) rows[0].tabIndex = -1;
        (rows[0] ?? activity.querySelector("summary")).focus();
      }
    } catch (error) {
      if (!current()) return;
      showActivityStatus(error.status === 401 || error.status === 403 ? "Sign in again to view agent activity." :
        "Could not load agent activity. Try again.", true);
      activityMore.hidden = false;
      activityMore.textContent = "Retry";
    } finally {
      if (current()) {
        activityBusy = false;
        activityMore.setAttribute("aria-disabled", "false");
        activityList.setAttribute("aria-busy", "false");
      }
    }
  }

  function syncActivityVisibility() {
    const next = activityShown();
    if (activityVisible === next) return;
    activityVisible = next;
    activityVersion += 1;
    if (next) loadActivity();
    else {
      activityBusy = false;
      activityBefore = null;
      activityMore.hidden = true;
      activityList.hidden = true;
      activityList.replaceChildren();
      showActivityStatus();
    }
  }

  function metadata(value) {
    if (!value || typeof value.id !== "string" || !idPattern.test(value.id) ||
        typeof value.label !== "string" || !value.label.trim() || !validScopes(value.scopes) ||
        !validDate(value.issuedAt) || !validDate(value.expiresAt) ||
        (value.revokedAt !== null && !validDate(value.revokedAt))) {
      throw new Error("Credential details could not be verified.");
    }
    const { id, label, scopes, issuedAt, expiresAt, revokedAt } = value;
    return { id, label, scopes, issuedAt, expiresAt, revokedAt };
  }

  function renderChoices(scopes) {
    const checked = new Set(scopeInputs.filter((input) => input.checked).map((input) => input.value));
    const other = scopes.filter((scope) => !scopeLabels.has(scope)).map((scope) => [scope, scope]);
    scopeInputs = [];
    choices.replaceChildren(...[...scopeGroups, ["Other permissions", other]].flatMap(([name, group]) => {
      const available = group.filter(([scope]) => scopes.includes(scope));
      if (!available.length) return [];
      const fieldset = node("fieldset");
      fieldset.append(node("legend", "", name));
      for (const [scope, title] of available) {
        const option = node("label", "checkbox-label");
        const input = node("input");
        input.type = "checkbox";
        input.name = "scope";
        input.value = scope;
        input.checked = checked.has(scope);
        option.append(input, node("span", "", title));
        fieldset.append(option);
        scopeInputs.push(input);
      }
      return [fieldset];
    }));
  }

  function renderCredentials() {
    empty.hidden = credentials.length > 0;
    list.hidden = !credentials.length;
    revokeButtons = [];
    list.replaceChildren(...credentials.map((credential) => {
      const { id, label, scopes, expiresAt, revokedAt } = credential;
      const item = node("li");
      item.dataset.credentialId = id;
      const summary = node("div", "agent-credential-summary");
      const revoked = revokedAt !== null || locallyRevoked.has(id);
      const expired = Date.parse(expiresAt) <= Date.now();
      const date = dateTime.format(new Date(revokedAt ?? expiresAt));
      const expiry = revokedAt ? `Revoked ${date}` : revoked ? "Revoked" : expired ? `Expired ${date}` : `Expires ${date}`;
      const reference = node("p", "hint agent-credential-reference", `ID ${id}`);
      reference.id = `agent-credential-reference-${id}`;
      summary.append(node("strong", "", label), node("p", "hint", expiry),
        node("p", "hint", scopes.map((scope) => scopeLabels.get(scope) ?? scope).join(", ")), reference);
      item.append(summary);
      if (!revoked && !expired) {
        const button = node("button", "button quiet", "Revoke");
        button.type = "button";
        button.setAttribute("aria-label", `Revoke access for ${label}`);
        button.setAttribute("aria-describedby", reference.id);
        button.addEventListener("click", () => revoke(credential, button));
        revokeButtons.push(button);
        item.append(button);
      }
      return item;
    }));
    disableControls();
  }

  async function readList(current) {
    const data = await request(endpoint, 200);
    if (!current()) return false;
    if (!Array.isArray(data?.credentials) || !validScopes(data.scopes)) {
      throw new Error("Credential list could not be verified.");
    }
    credentials = data.credentials.map(metadata);
    if (new Set(credentials.map(({ id }) => id)).size !== credentials.length) {
      throw new Error("Credential list contained duplicate entries.");
    }
    canIssue = data.canIssue !== false;
    newCredential.hidden = !canIssue;
    if (serverCreation) serverCreation.hidden = canIssue;
    if (!canIssue && newCredential.open) {
      newCredential.open = false;
      clearSensitive();
    }
    renderChoices(canIssue ? data.scopes : []);
    renderConnection(data.connection);
    ready = true;
    renderCredentials();
    return true;
  }

  async function perform(action) {
    if (busy || !shown()) return;
    const version = viewVersion;
    const current = () => version === viewVersion && shown();
    busy = true;
    disableControls();
    try {
      await action(current);
    } finally {
      busy = false;
      disableControls();
      if (shown() && !current()) loadCredentials();
    }
  }

  function loadCredentials(manual = false) {
    return perform(async (current) => {
      if (manual) clearSensitive();
      ready = false;
      connectionStatus.textContent = "";
      connection.hidden = true;
      if (httpSecretHelp) httpSecretHelp.hidden = true;
      status("Checking credentials…");
      try {
        if (await readList(current)) {
          status(canIssue && !hasSecureRandom ? "Open Fitness Log over HTTPS or loopback to create a credential." :
            manual ? "Credential list refreshed." : "");
        }
      } catch (error) {
        if (current()) status(error.status === 401 ? "Sign in again to manage agent access." :
          "Could not load credentials. Use Refresh credentials to try again.", true);
      }
    });
  }

  async function reconcile(current, missing, found, predicate) {
    ready = false;
    try {
      if (await readList(current)) status(credentials.some(predicate) ? found : missing, true);
    } catch {
      if (current()) status("Could not check the result. Refresh credentials before trying again.", true);
    }
  }

  function issueCredential(event) {
    event.preventDefault();
    const proof = password.value;
    clearSensitive();
    if (!ready || !canIssue || !newCredential.open || !hasSecureRandom || busy || !shown()) return;
    const requestedScopes = scopeInputs.filter((input) => input.checked).map((input) => input.value);
    const name = label.value.trim();
    const lifetime = Number(days.value);
    if (!name || !Number.isInteger(lifetime) || lifetime < 1 || lifetime > 365 || !requestedScopes.length || !proof) {
      status("Enter a label, an expiry of 1–365 days, at least one permission, and your owner password.", true);
      return;
    }
    const requestId = window.crypto.randomUUID().replaceAll("-", "");
    const displayVersion = secretVersion;
    return perform(async (current) => {
      status("Creating credential…");
      try {
        const created = await request(endpoint, 201, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ label: name, scopes: requestedScopes, days: lifetime, password: proof, requestId }),
        });
        if (!current()) return;
        const credential = metadata(created?.credential);
        if (credential.id !== requestId || credential.label !== name || credential.revokedAt !== null ||
            typeof created.token !== "string" || !tokenPattern.test(created.token) ||
            credential.scopes.length !== requestedScopes.length ||
            !requestedScopes.every((scope) => credential.scopes.includes(scope))) {
          throw new Error("Issued credential could not be verified.");
        }
        credentials = [credential, ...credentials.filter(({ id }) => id !== credential.id)];
        renderCredentials();
        if (!newCredential.open || displayVersion !== secretVersion) {
          status(`Credential ${requestId} was created. Revoke it from the list if you need a new token.`, true);
          return;
        }
        form.reset();
        token.value = created.token;
        secret.hidden = false;
        status("Credential created.");
        copy.focus();
      } catch (error) {
        if (!current()) return;
        if (error.status === 401) {
          status("Check your owner password or sign in again.", true);
        } else if (error.status === 429) {
          const minutes = Math.ceil(error.retryAfter / 60);
          status(minutes > 0 ? `Too many password attempts. Try again in about ${minutes} min.` :
            "Too many password attempts. Wait briefly before trying again.", true);
        } else if (error.status === 400 || error.status === 403) {
          status("Credential creation was denied. Check the form and confirm you are on your Fitness Log site.", true);
        } else {
          await reconcile(current, "Credential creation could not be confirmed. Check the refreshed list before trying again.",
            `Credential ${requestId} was created, but its token could not be shown. Revoke it before creating another.`,
            ({ id }) => id === requestId);
        }
      }
    });
  }

  async function revoke(credential, button) {
    if (!shown() || busy || !window.confirm(`Revoke access for ${credential.label}? Its token will stop working.`)) return;
    clearSensitive();
    const moveFocus = document.activeElement === button;
    await perform(async (current) => {
      status("Revoking access…");
      try {
        const result = await request(`${endpoint}/${credential.id}/revoke`, 200, { method: "POST" });
        if (!current()) return;
        if (result?.revoked !== true) throw new Error("Credential revocation could not be verified.");
        locallyRevoked.add(credential.id);
        renderCredentials();
        status("Agent access revoked.");
      } catch {
        if (current()) await reconcile(current, "Could not confirm revocation. Check the refreshed list.",
          "Agent access has been revoked.", ({ id, revokedAt }) => id === credential.id && revokedAt !== null);
      }
    });
    if (moveFocus && shown() && document.activeElement === document.body && !button.isConnected) refresh.focus();
  }

  async function copyCredential() {
    if (!shown() || !newCredential.open || secret.hidden || !token.value) return;
    const value = token.value;
    try {
      await window.navigator.clipboard.writeText(value);
      if (token.value === value) status("Credential copied.");
    } catch {
      if (token.value !== value || !shown()) return;
      token.focus();
      token.select();
      status("Credential selected. Use your browser’s copy command.");
    }
  }

  async function copySetup(client) {
    const value = mcpEndpoint.value;
    if (!shown() || connection.hidden || !value) return;
    let text = value;
    if (client === "codex") {
      text = `[mcp_servers.fitness_log]\nurl = ${JSON.stringify(value)}\nbearer_token_env_var = "FITNESSLOG_AGENT_TOKEN"\n`;
    } else if (client === "claude") {
      text = JSON.stringify({ mcpServers: { "fitness-log": {
        type: "http", url: value, headers: { Authorization: "Bearer ${FITNESSLOG_AGENT_TOKEN}" }
      } } }, null, 2);
    }
    try {
      await window.navigator.clipboard.writeText(text);
      if (shown() && value === mcpEndpoint.value) {
        configFallback.hidden = true;
        status(client ? "Client configuration copied." : "MCP endpoint copied.");
      }
    } catch {
      if (!shown() || value !== mcpEndpoint.value) return;
      if (client) {
        configText.value = text;
        configFallback.hidden = false;
      }
      const field = client ? configText : mcpEndpoint;
      field.focus();
      field.select();
      status("Text selected. Use your browser’s copy command.");
    }
  }

  function syncVisibility() {
    const next = shown();
    if (visible !== next) {
      visible = next;
      viewVersion += 1;
      if (visible) loadCredentials();
      else {
        clearSensitive();
        status();
      }
    }
    syncActivityVisibility();
  }

  const visibility = new window.MutationObserver(syncVisibility);
  visibility.observe(settings, { attributeFilter: ["hidden"] });
  visibility.observe(card, { attributeFilter: ["open"] });
  if (activity) visibility.observe(activity, { attributeFilter: ["open"] });
  new window.MutationObserver(() => {
    if (!newCredential.open) clearSensitive();
  }).observe(newCredential, { attributeFilter: ["open"] });
  document.addEventListener("visibilitychange", syncVisibility);
  window.addEventListener("pagehide", () => {
    pageSuspended = true;
    syncVisibility();
  });
  window.addEventListener("pageshow", () => {
    pageSuspended = false;
    syncVisibility();
  });
  refresh.addEventListener("click", () => loadCredentials(true));
  activityMore?.addEventListener("click", loadActivity);
  choices.addEventListener("change", disableControls);
  form.addEventListener("submit", issueCredential);
  byId("agent-credential-copy-endpoint").addEventListener("click", () => copySetup());
  byId("agent-credential-copy-codex").addEventListener("click", () => copySetup("codex"));
  byId("agent-credential-copy-claude").addEventListener("click", () => copySetup("claude"));
  copy.addEventListener("click", copyCredential);
  dismiss.addEventListener("click", () => {
    clearSensitive();
    newCredential.open = false;
    newCredential.querySelector("summary").focus();
    status();
  });
  syncVisibility();
})(window, document);
