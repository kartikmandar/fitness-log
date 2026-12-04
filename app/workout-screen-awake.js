"use strict";

(function (window) {
  const preference = "fitness-log.keep-workout-screen-awake";

  function mount({ checkbox, help, status, eligible }) {
    const wakeLock = window.navigator.wakeLock;
    if (typeof wakeLock?.request !== "function") {
      checkbox.disabled = true;
      help.textContent = "Screen wake lock is unavailable in this browser.";
      return { refresh() {} };
    }

    let storage;
    try { storage = window.localStorage; } catch {}
    try { checkbox.checked = storage?.getItem(preference) === "true"; } catch {}

    let target = false;
    let generation = 0;
    let updating = false;
    let suspended = false;
    let sentinel;
    let state = "";

    function render() {
      const text = target ? state : "";
      if (status.textContent !== text) status.textContent = text;
      status.hidden = !text;
    }

    async function release(lock) {
      try { await lock.release(); } catch { /* Navigation can release a lock first. */ }
    }

    async function reconcile() {
      updating = true;
      let attempt;
      do {
        attempt = generation;
        if (!target && sentinel) {
          const previous = sentinel;
          sentinel = undefined;
          await release(previous);
        } else if (target && !sentinel) {
          state = "";
          render();
          try {
            const granted = await wakeLock.request("screen");
            if (!target || attempt !== generation) {
              await release(granted);
            } else if (granted.released) {
              state = "Your device is managing screen sleep.";
            } else {
              sentinel = granted;
              state = "Screen awake for this workout.";
              granted.addEventListener("release", () => {
                if (sentinel !== granted) return;
                sentinel = undefined;
                state = "Your device is managing screen sleep.";
                render();
              }, { once: true });
            }
          } catch {
            if (attempt === generation) state = "Your device is managing screen sleep.";
          }
        }
        render();
        // A request cannot be cancelled. Release any stale grant before handling a newer view.
      } while (attempt !== generation);
      updating = false;
    }

    function refresh() {
      const wanted = !suspended && checkbox.checked && document.visibilityState === "visible" && eligible();
      if (wanted === target) return;
      target = wanted;
      generation++;
      state = "";
      render();
      if (!updating) void reconcile();
    }

    checkbox.addEventListener("change", () => {
      try {
        if (checkbox.checked) storage?.setItem(preference, "true");
        else storage?.removeItem(preference);
      } catch { /* The preference still works in this tab when storage is disabled. */ }
      refresh();
    });
    window.addEventListener("storage", (event) => {
      if (!storage || event.storageArea !== storage || (event.key !== preference && event.key !== null)) return;
      checkbox.checked = event.newValue === "true";
      refresh();
    });
    document.addEventListener("visibilitychange", refresh);
    window.addEventListener("pagehide", () => {
      suspended = true;
      refresh();
    });
    window.addEventListener("pageshow", () => {
      suspended = false;
      refresh();
    });
    refresh();
    return { refresh };
  }

  window.FitnessWorkoutScreenAwake = { mount };
})(window);
