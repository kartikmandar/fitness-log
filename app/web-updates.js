"use strict";

(() => {
  const releasePattern = /^[a-f0-9]{64}$/;
  const checkSpacing = 5_000;
  const contextKey = "fitnessLogUpdateContext";
  const isRelease = (value) => typeof value === "string" && releasePattern.test(value);

  function rememberContext(history, context) {
    try {
      history.replaceState({ ...history.state, [contextKey]: context }, "");
    } catch { /* Reload is still possible when history state is unavailable. */ }
  }

  function takeContext(history) {
    try {
      if (!Object.hasOwn(history.state ?? {}, contextKey)) return undefined;
      const { [contextKey]: context, ...remaining } = history.state;
      history.replaceState(Object.keys(remaining).length ? remaining : null, "");
      return context;
    } catch {
      return undefined;
    }
  }

  function create({ pageRelease, readRelease, render, hasPendingChanges, refresh, now = Date.now }) {
    let updateAvailable = false;
    let checking;
    let lastCheck = -Infinity;
    let applying = false;
    let feedback = "";

    function show() {
      render({ updateAvailable, applying, feedback });
    }

    function accept(release) {
      if (!isRelease(pageRelease) || !isRelease(release)) return false;
      const available = pageRelease !== release;
      if (available !== updateAvailable) feedback = "";
      updateAvailable = available;
      show();
      return true;
    }

    async function read() {
      try {
        return accept(await readRelease());
      } catch {
        return false;
      } finally {
        checking = undefined;
      }
    }

    function check(force = false) {
      if (!isRelease(pageRelease)) return Promise.resolve(false);
      if (checking) return checking;
      if (!force && now() - lastCheck < checkSpacing) return Promise.resolve(false);
      lastCheck = now();
      checking = Promise.resolve().then(read);
      return checking;
    }

    async function reload() {
      if (!updateAvailable || applying) return;
      if (hasPendingChanges()) {
        feedback = "Finish or save your changes before reloading.";
        show();
        return;
      }
      applying = true;
      feedback = "";
      show();
      try {
        if (!await check(true)) {
          feedback = "Couldn’t check the update. Keep this page open and try again.";
          return;
        }
        if (!updateAvailable) return;
        if (hasPendingChanges()) {
          feedback = "Finish or save your changes before reloading.";
          return;
        }
        refresh();
      } finally {
        applying = false;
        show();
      }
    }

    return { accept, check, reload };
  }

  window.FitnessWebUpdates = { create, rememberContext, takeContext };
})();
