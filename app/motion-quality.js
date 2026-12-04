"use strict";

(function (window) {
  const key = "fitness-log.detailed-3d-quality";

  function read() {
    try {
      if (window.localStorage.getItem(key) === "smoother") return "smoother";
    } catch { /* Device storage may be unavailable. */ }
    return "default";
  }

  function save(quality) {
    if (quality !== "default" && quality !== "smoother") return false;
    try {
      if (quality === "smoother") window.localStorage.setItem(key, quality);
      else window.localStorage.removeItem(key);
      return true;
    } catch {
      return false;
    }
  }

  window.FitnessMotionQuality = { read, save };
})(window);
