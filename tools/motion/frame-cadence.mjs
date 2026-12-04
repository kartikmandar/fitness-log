const DEFAULT_INTERVAL_MS = 1000 / 60;
const FALLBACK_INTERVAL_MS = 1000 / 30;
const SLOW_CALLBACK_MS = 20;
const SLOW_PAINT_MS = 10;
const MAX_POSE_ADVANCE_MS = 250;
const DOWNSHIFT_SCORE = 12;
const RECOVERY_WINDOW_MS = 4_000;
const MAX_RECOVERY_WINDOW_MS = 32_000;
const PROBE_WINDOW_MS = 1_200;
const RECOVERY_PAINT_MS = 6;
const PROBE_PAINT_MS = 8;
const INTERRUPTED_CALLBACK_MS = 100;

function observationsFrom(start) {
  return { start, callbacks: 0, slowCallbacks: 0, paints: 0, expensivePaints: 0, interrupted: false };
}

function hasHeadroom(observations, duration, paintInterval) {
  const callbacksPerSecond = observations.callbacks * 1000 / duration;
  return callbacksPerSecond >= 45 &&
    observations.slowCallbacks <= observations.callbacks * .05 &&
    observations.paints >= duration / paintInterval * .8 &&
    observations.expensivePaints <= observations.paints * .05;
}

export function createFrameCadence() {
  let interval = DEFAULT_INTERVAL_MS;
  let previous;
  let nextPaint;
  let callbackGap = 0;
  let elapsed = 0;
  let slowScore = 0;
  let observations;
  let probing = false;
  let recoveryWindow = RECOVERY_WINDOW_MS;

  function downshift(now) {
    if (probing) recoveryWindow = Math.min(MAX_RECOVERY_WINDOW_MS, recoveryWindow * 2);
    probing = false;
    interval = FALLBACK_INTERVAL_MS;
    nextPaint = now + interval;
    slowScore = 0;
    observations = observationsFrom(now);
  }

  function reset() {
    if (probing) interval = FALLBACK_INTERVAL_MS;
    probing = false;
    observations = undefined;
    previous = undefined;
    nextPaint = undefined;
    callbackGap = 0;
    elapsed = 0;
    slowScore = 0;
  }

  return {
    reset,
    targetFps() { return interval === FALLBACK_INTERVAL_MS ? 30 : 60; },
    advance(now) {
      callbackGap = previous === undefined ? 0 : now - previous;
      previous = now;
      if (interval === FALLBACK_INTERVAL_MS && (!observations || callbackGap > INTERRUPTED_CALLBACK_MS)) {
        observations = observationsFrom(now);
      } else if (observations && callbackGap > 0) {
        // Include callbacks that the 30 fps cap skips. Submitted draws alone
        // cannot show whether the screen can actually deliver a faster cadence.
        observations.callbacks++;
        if (callbackGap > SLOW_CALLBACK_MS) observations.slowCallbacks++;
        if (callbackGap > INTERRUPTED_CALLBACK_MS) observations.interrupted = true;
      }
      elapsed += callbackGap;
      nextPaint ??= now;
      const late = now + 0.5 - nextPaint;
      if (late < 0) return undefined;

      nextPaint += interval * (1 + Math.floor(late / interval));
      // Active callbacks keep the pose moving in bounded steps. Playback
      // controls reset this clock when the demo pauses or changes position.
      const seconds = Math.min(elapsed, MAX_POSE_ADVANCE_MS) / 1000;
      elapsed = 0;
      return seconds;
    },
    observePaint(now, cost) {
      if (observations) {
        observations.paints++;
        const costLimit = probing ? PROBE_PAINT_MS : RECOVERY_PAINT_MS;
        if (!(cost >= 0 && cost <= costLimit)) observations.expensivePaints++;
      }
      if (interval === FALLBACK_INTERVAL_MS) {
        if (!observations) return;
        const duration = now - observations.start;
        if (duration < recoveryWindow) return;
        if (hasHeadroom(observations, duration, interval)) {
          probing = true;
          interval = DEFAULT_INTERVAL_MS;
          nextPaint = now + interval;
        }
        observations = observationsFrom(now);
        return;
      }

      // Sample browser callbacks, since a 60 fps cap on a 90 Hz screen produces uneven paint gaps.
      const slow = callbackGap > SLOW_CALLBACK_MS || cost > SLOW_PAINT_MS;
      slowScore = slow ? slowScore + 1 : Math.max(0, slowScore - 2);
      if (slowScore >= DOWNSHIFT_SCORE || observations?.interrupted) {
        downshift(now);
      } else if (probing && now - observations.start >= PROBE_WINDOW_MS) {
        if (hasHeadroom(observations, now - observations.start, interval)) {
          probing = false;
          observations = undefined;
        } else {
          downshift(now);
        }
      }
    }
  };
}
