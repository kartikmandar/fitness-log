"use strict";

(() => {
  const endpoint = "./api/workout-duration-entries";
  const recoveryKey = "fitness-log.workout-duration-change.v1";
  const scopeHeader = "X-Fitness-Log-Draft-Scope";
  const scopePattern = /^[a-f0-9]{64}$/;
  const idPattern = /^[a-f0-9]{32}$/;
  const maxSeconds = 86_400;
  const slots = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];

  function node(tag, value) {
    const element = document.createElement(tag);
    element.textContent = value;
    return element;
  }

  function slotLabel(slot) {
    return `${slot[0].toUpperCase()}${slot.slice(1)} session`;
  }

  function validEntry(entry, date) {
    return entry && idPattern.test(entry.id) && entry.date === date && slots.includes(entry.slot) &&
      [entry.revision, entry.seconds, entry.originalSeconds].every((value) => Number.isSafeInteger(value) && value >= 0) &&
      typeof entry.excluded === "boolean" && ["timer", "manual"].includes(entry.source);
  }

  function readPage(value, date) {
    if (!Array.isArray(value?.entries) || value.entries.length > 20 ||
        value.entries.some((entry) => !validEntry(entry, date)) ||
        !(value.nextBefore === null || (Number.isSafeInteger(value.nextBefore) && value.nextBefore > 0))) {
      throw new Error("Invalid workout time entries");
    }
    return value;
  }

  function validOperation(change, date) {
    const body = change?.body;
    if (!body || typeof body.id !== "string" || !idPattern.test(body.id) ||
        Object.keys(body).length !== 5 || !slots.includes(change.slot) ||
        !Number.isSafeInteger(change.originalSeconds) || change.originalSeconds < 0) return false;
    const hasTime = Number.isSafeInteger(body.seconds) && body.seconds >= 0 && body.seconds <= maxSeconds;
    if (body.action === "add") return body.date === date && body.slot === change.slot && hasTime;
    return body.action === "update" && Number.isSafeInteger(body.revision) && body.revision >= 0 &&
      (hasTime || body.seconds === null) && typeof body.excluded === "boolean";
  }

  function mount(dialog, opener, { request, getDate, getSlot, changed }) {
    const log = window.FitnessLog;
    const format = window.FitnessActiveWorkout.formatDuration;
    const controls = Object.fromEntries(["history", "entries", "date", "feedback", "close", "add", "more", "reload", "form",
      "form-title", "session", "original", "inclusion", "save", "original-action", "back"].map((name) =>
      [name, dialog.querySelector(`[data-duration-${name}]`)]));
    const title = dialog.querySelector("h2");
    const { minutes, seconds, include, slot } = controls.form.elements;
    let activeDate;
    let defaultSlot;
    let nextBefore = null;
    let draft;
    let pending;
    let recoveryScope;
    let ready = false;
    let loading = false;
    let saving = false;
    let conflict = false;
    let sequence = 0;

    function status(message) {
      controls.feedback.textContent = message;
      controls.feedback.hidden = !message;
    }

    function savedOperations() {
      if (!recoveryScope) return {};
      try {
        const saved = JSON.parse(window.sessionStorage.getItem(recoveryKey) ?? "null");
        if (saved?.scope === recoveryScope && saved.dates && typeof saved.dates === "object" && !Array.isArray(saved.dates)) {
          return saved.dates;
        }
        window.sessionStorage.removeItem(recoveryKey);
      } catch { /* Continue without browser storage. */ }
      return {};
    }

    function rememberOperation(change) {
      if (!recoveryScope) return;
      const dates = savedOperations();
      if (change) dates[activeDate] = change;
      else delete dates[activeDate];
      try {
        if (Object.keys(dates).length) window.sessionStorage.setItem(recoveryKey, JSON.stringify({ scope: recoveryScope, dates }));
        else window.sessionStorage.removeItem(recoveryKey);
      } catch { /* Keep the retry in this dialog if browser storage is unavailable. */ }
    }

    function setRecoveryScope(value) {
      const scope = typeof value === "string" && scopePattern.test(value) ? value : undefined;
      if (scope === recoveryScope) return;
      recoveryScope = scope;
      if (scope) savedOperations();
      else {
        try { window.sessionStorage.removeItem(recoveryKey); } catch { /* Storage is optional. */ }
      }
      if (dialog.open) dialog.close();
    }

    function updateControls() {
      controls.close.disabled = saving;
      controls.add.disabled = loading || !ready;
      controls.more.hidden = nextBefore === null;
      controls.more.disabled = loading;
      controls.reload.disabled = loading;
      controls.history.setAttribute("aria-busy", String(loading));
      controls.save.disabled = saving || conflict;
      controls.save.textContent = saving ? "Saving…" : pending ? "Retry save" : "Save duration";
      controls.back.textContent = conflict ? "Reload entries" : "Back to entries";
      controls.back.disabled = saving || Boolean(pending);
      controls.form.setAttribute("aria-busy", String(saving));
      for (const control of [minutes, seconds, include, slot, controls["original-action"]]) {
        control.disabled = saving || Boolean(pending) || conflict;
      }
    }

    function recordRow(entry) {
      const row = node("li", "");
      const details = node("span", "");
      const time = format(entry.seconds);
      const session = slotLabel(entry.slot);
      const state = [session, entry.source === "timer" ? "Timer" : "Manual entry"];
      if (entry.excluded) state.push("Excluded from workout time");
      details.append(node("strong", time), node("small", state.join(" · ")));
      const edit = node("button", "Edit");
      edit.type = "button";
      edit.className = "button quiet";
      edit.setAttribute("aria-label", `Edit ${time} · ${session}${entry.excluded ? " · excluded" : ""}`);
      edit.addEventListener("click", () => openForm(entry));
      row.append(details, edit);
      return row;
    }

    async function load({ before = null, message = "" } = {}) {
      const launched = ++sequence;
      const date = activeDate;
      const query = new URLSearchParams({ date });
      if (before !== null) query.set("before", String(before));
      loading = true;
      if (before === null) {
        ready = false;
        nextBefore = null;
        controls.entries.replaceChildren();
      }
      controls.reload.hidden = true;
      status("Loading workout times…");
      updateControls();
      try {
        const response = await request(`${endpoint}?${query}`);
        const page = readPage(await response.json(), date);
        if (launched !== sequence) return;
        controls.entries.append(...page.entries.map(recordRow));
        nextBefore = page.nextBefore;
        ready = true;
        status(message || (controls.entries.children.length ? "" : "No workout time saved for this date."));
      } catch {
        if (launched !== sequence) return;
        controls.reload.hidden = before !== null;
        status(before === null ? "Workout times couldn’t be loaded." : "Older entries couldn’t be loaded. Try again.");
      } finally {
        if (launched === sequence) {
          loading = false;
          updateControls();
        }
      }
    }

    function fillDuration(value) {
      minutes.value = String(Math.floor(value / 60));
      seconds.value = String(value % 60);
    }

    function openForm(entry) {
      draft = { entry };
      pending = undefined;
      conflict = false;
      controls.history.hidden = true;
      controls.form.hidden = false;
      controls["form-title"].textContent = entry ? `Edit time · ${slotLabel(entry.slot)}` : "Add duration";
      controls.session.hidden = Boolean(entry);
      slot.value = entry?.slot ?? defaultSlot;
      controls.inclusion.hidden = !entry;
      include.checked = !entry?.excluded;
      controls.original.hidden = !entry || entry.seconds === entry.originalSeconds;
      controls.original.textContent = entry ? `Original time · ${format(entry.originalSeconds)}` : "";
      controls["original-action"].hidden = controls.original.hidden;
      minutes.max = String(Math.max(maxSeconds / 60, Math.floor((entry?.originalSeconds ?? 0) / 60)));
      if (entry) fillDuration(entry.seconds);
      else {
        minutes.value = "";
        seconds.value = "0";
      }
      status("");
      updateControls();
      (entry ? minutes : slot).focus({ preventScroll: true });
    }

    function showHistory(message) {
      draft = undefined;
      pending = undefined;
      conflict = false;
      controls.form.hidden = true;
      controls.history.hidden = false;
      void load({ message });
      title.focus({ preventScroll: true });
    }

    function reopenPending(change) {
      const { body, originalSeconds } = change;
      openForm(body.action === "update" ? {
        slot: change.slot, originalSeconds, seconds: body.seconds ?? originalSeconds, excluded: body.excluded
      } : null);
      if (body.action === "add") {
        slot.value = body.slot;
        fillDuration(body.seconds);
      }
      pending = body;
      updateControls();
      status("The last workout time save wasn’t confirmed. Retry it to check the result.");
      controls.save.focus({ preventScroll: true });
    }

    function writeBody() {
      if (!draft || !controls.form.reportValidity()) return null;
      const total = Number(minutes.value) * 60 + Number(seconds.value);
      const entry = draft.entry;
      if (total > maxSeconds && total !== entry?.originalSeconds) {
        status(entry ? "Enter up to 24 hours, or restore the original time." : "Enter a duration of up to 24 hours.");
        minutes.focus();
        return null;
      }
      if (entry) return { action: "update", id: entry.id, revision: entry.revision,
        seconds: total === entry.originalSeconds ? null : total, excluded: !include.checked };
      const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, "0")).join("");
      return { action: "add", id, date: activeDate, slot: slot.value, seconds: total };
    }

    async function submit(event) {
      event.preventDefault();
      if (saving || conflict) return;
      const body = pending ?? writeBody();
      if (!body) return;
      const date = activeDate;
      const scope = recoveryScope;
      const stillOpen = () => dialog.open && activeDate === date && recoveryScope === scope;
      if (!pending) rememberOperation({ body, slot: draft.entry?.slot ?? body.slot,
        originalSeconds: draft.entry?.originalSeconds ?? body.seconds });
      pending = body;
      saving = true;
      status("");
      updateControls();
      try {
        const response = await request(endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json", ...(scope && { [scopeHeader]: scope }) },
          body: JSON.stringify(body)
        });
        if (!stillOpen()) return;
        if (response.status === 409) {
          rememberOperation();
          pending = undefined;
          conflict = true;
          status("Workout time changed. Reload entries to edit the current value.");
          controls.back.disabled = false;
          controls.back.focus({ preventScroll: true });
          return;
        }
        const { entry } = await response.json();
        if (!stillOpen()) return;
        if (!validEntry(entry, date) || entry.id !== body.id) throw new Error("Unconfirmed duration save");
        rememberOperation();
        changed();
        showHistory("Workout time saved.");
      } catch {
        if (stillOpen()) status("The server didn’t confirm the save. You can retry the same change.");
      } finally {
        saving = false;
        updateControls();
      }
    }

    opener.addEventListener("click", () => {
      if (dialog.open || saving || opener.hidden || opener.disabled) return;
      activeDate = getDate();
      const selectedSlot = getSlot();
      defaultSlot = slots.includes(selectedSlot) ? selectedSlot : log.formatDate(activeDate, { weekday: "long" }).toLowerCase();
      controls.date.textContent = log.formatDate(activeDate, { weekday: "long", day: "numeric", month: "long", year: "numeric" });
      dialog.showModal();
      const saved = savedOperations()[activeDate];
      if (validOperation(saved, activeDate)) reopenPending(saved);
      else showHistory();
    });
    controls.add.addEventListener("click", () => openForm(null));
    controls.more.addEventListener("click", () => void load({ before: nextBefore }));
    controls.reload.addEventListener("click", () => void load());
    controls.back.addEventListener("click", () => { if (!pending) showHistory(); });
    controls["original-action"].addEventListener("click", () => fillDuration(draft.entry.originalSeconds));
    controls.form.addEventListener("submit", submit);
    controls.close.addEventListener("click", () => { if (!saving) dialog.close(); });
    dialog.addEventListener("cancel", (event) => { if (saving) event.preventDefault(); });
    dialog.addEventListener("close", () => {
      sequence += 1;
      pending = undefined;
      draft = undefined;
      loading = false;
      opener.focus({ preventScroll: true });
    });
    return {
      show(visible, disabled, scope) {
        setRecoveryScope(scope);
        opener.hidden = !visible;
        opener.disabled = disabled;
      }
    };
  }

  window.FitnessWorkoutDurationEditor = { mount };
})();
