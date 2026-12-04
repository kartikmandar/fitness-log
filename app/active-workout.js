"use strict";

(() => {
  const endpoint = "./api/active-workout";
  const dayPattern = /^\d{4}-\d{2}-\d{2}$/;
  const idPattern = /^[a-f0-9]{32}$/;
  const scopePattern = /^[a-f0-9]{64}$/;
  const scopeHeader = "X-Fitness-Log-Draft-Scope";
  const recoveryKey = "fitness-log.shared-timer-change.v1";
  const recoveryTime = 24 * 60 * 60 * 1000;
  const slots = new Set(["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]);
  const refreshMs = 20_000;

  function sameWorkout(record, context) {
    return Boolean(record && record.date === context.date && record.slot === context.slot);
  }

  function currentWorkout(record, context) {
    return Boolean(record && record.date === context.date && (!context.slot || sameWorkout(record, context)));
  }

  function duration(seconds) {
    const whole = Math.max(0, Math.floor(seconds));
    const hours = Math.floor(whole / 3600);
    const minutes = Math.floor(whole % 3600 / 60);
    const remainder = String(whole % 60).padStart(2, "0");
    return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${remainder}` : `${minutes}:${remainder}`;
  }

  function clockSeconds(workout, serverNow) {
    const running = workout.status === "running" ? Math.max(0, serverNow - workout.resumedAt) : 0;
    return workout.elapsedSeconds + running;
  }

  function validRecord(record, finished = false) {
    return record === null || (record && idPattern.test(record.id) && dayPattern.test(record.date) &&
      slots.has(record.slot) && Number.isSafeInteger(record.revision) && record.revision > 0 &&
      Number.isSafeInteger(record.elapsedSeconds) && record.elapsedSeconds >= 0 &&
      (finished ? record.status === "finished" : ["running", "paused"].includes(record.status)) &&
      (record.status === "running" ? Number.isSafeInteger(record.resumedAt) : record.resumedAt === null));
  }

  function readSnapshot(value) {
    if (!value || !Number.isSafeInteger(value.serverNow) || !validRecord(value.active) || !validRecord(value.completed, true)) {
      throw new Error("Fitness Log returned an invalid workout timer.");
    }
    return value;
  }

  function readPending(scope) {
    try {
      const saved = window.sessionStorage.getItem(recoveryKey);
      if (!saved) return undefined;
      const entry = saved.length <= 512 ? JSON.parse(saved) : null;
      const age = Date.now() - entry?.createdAt;
      if (entry?.scope === scope && Number.isSafeInteger(entry.createdAt) && age >= 0 && age < recoveryTime &&
          typeof entry.body === "string") {
        const change = JSON.parse(entry.body);
        const valid = typeof change?.id === "string" && idPattern.test(change.id) &&
          (change.action === "start"
            ? Object.keys(change).length === 4 && typeof change.date === "string" &&
              dayPattern.test(change.date) && slots.has(change.slot)
            : Object.keys(change).length === 3 && ["pause", "resume", "finish"].includes(change.action) &&
              Number.isSafeInteger(change.revision) && change.revision > 0);
        if (valid) return entry;
      }
    } catch { /* Timer recovery is optional on devices without browser storage. */ }
    clearSavedPending();
  }

  function clearSavedPending() {
    try { window.sessionStorage.removeItem(recoveryKey); } catch { /* Storage is optional. */ }
  }

  function mount(root, { request, openWorkout }) {
    const primary = root.querySelector("[data-clock-primary]");
    const finish = root.querySelector("[data-clock-finish]");
    const display = root.querySelector(".workout-clock-display");
    const label = root.querySelector("[data-clock-label]");
    const time = root.querySelector("[data-clock-time]");
    const feedback = root.querySelector("[data-clock-feedback]");
    let context = {};
    let snapshot;
    let syncedAt = 0;
    let connected = false;
    let refreshing = false;
    let saving = false;
    let readAgain = false;
    let pending;
    let recoveryScope;
    let message = "";
    let lastRead = 0;
    let writeVersion = 0;

    function render() {
      const active = snapshot?.active;
      const completed = sameWorkout(snapshot?.completed, context) ? snapshot.completed : null;
      const elsewhere = Boolean(active && !currentWorkout(active, context));
      const workout = active ?? completed;
      const showStart = context.canStart && !active;
      const retrying = Boolean(pending);
      root.hidden = !context.ready || !(workout || showStart || retrying);
      if (root.hidden) return;
      display.hidden = !workout && !retrying;
      const description = elsewhere ? "Workout in progress" : active?.status === "paused" ? "Timer paused" :
        active ? "Workout timer" : completed ? "Last workout duration" : "Workout timer";
      if (label.textContent !== description) label.textContent = description;
      time.hidden = !workout;
      if (workout) {
        const now = snapshot.serverNow + Math.max(0, performance.now() - syncedAt) / 1000;
        const elapsed = Math.floor(clockSeconds(workout, now));
        if (time.dateTime !== `PT${elapsed}S`) {
          time.textContent = duration(elapsed);
          time.dateTime = `PT${elapsed}S`;
        }
      }
      finish.hidden = !active || elsewhere || retrying;
      finish.disabled = saving || !connected || !context.editable;
      primary.hidden = !active && !showStart && !retrying;
      const primaryAction = retrying ? (saving ? "Saving…" : "Retry timer") : elsewhere ? "Open workout" :
        active?.status === "running" ? "Pause timer" : active ? "Resume timer" : "Start workout timer";
      if (primary.textContent !== primaryAction) primary.textContent = primaryAction;
      primary.disabled = saving || (retrying ? navigator.onLine === false || !context.editable :
        (!elsewhere && (!connected || !context.editable)));
      const detail = message || (!connected && (workout || (lastRead && !refreshing))
        ? "Reconnect to update the shared timer." : "");
      if (feedback.textContent !== detail) feedback.textContent = detail;
      feedback.hidden = !detail;
    }

    function install(reply) {
      snapshot = readSnapshot(reply);
      syncedAt = performance.now();
      connected = true;
      if (message === "Sign in again to check the workout timer.") message = "";
    }

    function path() {
      const { date, slot } = context;
      return date && slots.has(slot) ? `${endpoint}?${new URLSearchParams({ date, slot })}` : endpoint;
    }

    function noteFailure(error) {
      connected = false;
      if (error.status === 401 || error.status === 403) {
        snapshot = undefined;
        clearPending();
        message = "Sign in again to check the workout timer.";
      }
    }

    function clearPending() {
      if (pending?.scope) clearSavedPending();
      pending = undefined;
    }

    function updateScope() {
      const scope = typeof context.scope === "string" && scopePattern.test(context.scope) ? context.scope : undefined;
      if (scope === recoveryScope || (!context.ready && !recoveryScope)) return false;
      recoveryScope = scope;
      snapshot = undefined;
      connected = false;
      writeVersion += 1;
      pending = scope ? readPending(scope) : undefined;
      if (!scope) clearSavedPending();
      message = pending ? "The server didn’t confirm the timer change. Retry when connected." : "";
      return true;
    }

    async function refresh() {
      if (!context.ready || document.visibilityState === "hidden") return;
      if (navigator.onLine === false) {
        connected = false;
        render();
        return;
      }
      if (refreshing || saving) {
        readAgain = true;
        return;
      }
      refreshing = true;
      lastRead = performance.now();
      const query = path();
      const version = writeVersion;
      const stillCurrent = () => context.ready && version === writeVersion && query === path();
      try {
        const reply = await (await request(query)).json();
        if (stillCurrent()) install(reply);
      } catch (error) {
        if (stillCurrent()) noteFailure(error);
      } finally {
        refreshing = false;
        render();
        if (readAgain) {
          readAgain = false;
          void refresh();
        }
      }
    }

    async function save() {
      if (saving || !context.ready || !context.editable || navigator.onLine === false || !pending) return;
      const operation = pending;
      saving = true;
      writeVersion += 1;
      message = "";
      render();
      try {
        const response = await request(endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json", ...(operation.scope && { [scopeHeader]: operation.scope }) },
          body: operation.body
        });
        if (pending !== operation) return;
        if (response.status === 409) {
          clearPending();
          connected = false;
          message = "The workout timer changed. Check its current state and try again.";
        } else {
          const value = await response.json();
          if (pending !== operation) return;
          install(value);
          clearPending();
        }
      } catch (error) {
        if (pending !== operation) return;
        noteFailure(error);
        if (pending) message = "The server didn’t confirm the timer change. Retry when connected.";
      } finally {
        saving = false;
        render();
        if (!pending) void refresh();
      }
    }

    function submit(change) {
      pending = { body: JSON.stringify(change), scope: recoveryScope, createdAt: Date.now() };
      if (recoveryScope) {
        try { window.sessionStorage.setItem(recoveryKey, JSON.stringify(pending)); } catch { /* Use the in-memory retry. */ }
      }
      void save();
    }

    function change(action) {
      if (!context.ready || !context.editable || !connected || pending) return;
      if (action === "start" && context.canStart && !snapshot?.active) {
        const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, "0")).join("");
        submit({ action, id, date: context.date, slot: context.slot });
      } else if (action !== "start" && snapshot?.active && currentWorkout(snapshot.active, context)) {
        const { id, revision } = snapshot.active;
        submit({ action, id, revision });
      }
    }

    primary.addEventListener("click", () => {
      if (pending) {
        void save();
      } else if (snapshot?.active && !currentWorkout(snapshot.active, context)) {
        openWorkout(snapshot.active.date, snapshot.active.slot);
      } else {
        const action = snapshot?.active?.status === "running" ? "pause" : snapshot?.active ? "resume" : "start";
        change(action);
      }
    });
    finish.addEventListener("click", () => change("finish"));
    window.addEventListener("offline", () => {
      connected = false;
      render();
    });
    window.addEventListener("online", refresh);
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    window.setInterval(() => {
      if (!context.ready || document.visibilityState === "hidden") return;
      if (snapshot?.active?.status === "running") render();
      if (!saving && !refreshing && performance.now() - lastRead >= refreshMs) void refresh();
    }, 1000);

    return {
      show(next) {
        const previous = path();
        const wasReady = context.ready;
        context = next;
        const scopeChanged = updateScope();
        render();
        if (next.ready && (!wasReady || scopeChanged || previous !== path())) {
          if (!pending) message = "";
          void refresh();
        }
      },
      isSaving: () => saving,
      refresh
    };
  }

  window.FitnessActiveWorkout = { mount, formatDuration: duration };
})();
