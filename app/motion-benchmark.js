const DURATION_MS = 30_000;
const MAX_INTERVALS = 2_048;
const MAX_CALLBACK_INTERVALS = 16_384;
const P95_LIMIT_MS = 20;
const CLIP = "oedb-1312";
const VISIBLE_FRACTION = 0.75;
const POSITIONING_LIMIT_MS = 4_000;

function percentile95(samples, count) {
  return count ? samples.slice(0, count).sort()[Math.ceil(count * 0.95) - 1] : null;
}

export function createPlaybackSample(duration = DURATION_MS) {
  const intervals = new Float64Array(MAX_INTERVALS);
  const callbackIntervals = new Float64Array(MAX_CALLBACK_INTERVALS);
  const drawCpuSamples = new Float64Array(MAX_INTERVALS + 1);
  let first;
  let previous;
  let previousCallback;
  let count = 0;
  let callbackIntervalCount = 0;
  let cpuCount = 0;
  let currentTarget = 60;
  let cadenceDownshifts = 0;
  let cadenceRetries = 0;

  function recordCpu(ms) {
    if (Number.isFinite(ms) && ms >= 0) drawCpuSamples[cpuCount++] = ms;
  }

  return {
    addCallback(timestamp) {
      // Match the existing draw sample window, which starts at its first draw.
      if (first === undefined || !Number.isFinite(timestamp) || timestamp <= previousCallback) return;
      if (callbackIntervalCount < callbackIntervals.length) callbackIntervals[callbackIntervalCount] = timestamp - previousCallback;
      callbackIntervalCount++;
      previousCallback = timestamp;
    },
    add(timestamp, targetFps, drawCpuMs) {
      if (!Number.isFinite(timestamp) || (previous !== undefined && timestamp <= previous)) return null;
      if (targetFps === 30 && currentTarget !== 30) {
        cadenceDownshifts++;
        currentTarget = 30;
      } else if (targetFps === 60 && currentTarget !== 60) {
        cadenceRetries++;
        currentTarget = 60;
      }
      if (first === undefined) {
        first = previous = previousCallback = timestamp;
        recordCpu(drawCpuMs);
        return null;
      }
      if (count === intervals.length) return { overflow: true };
      intervals[count++] = timestamp - previous;
      previous = timestamp;
      recordCpu(drawCpuMs);
      const durationMs = timestamp - first;
      if (durationMs < duration) return null;
      const sorted = intervals.slice(0, count).sort();
      const p95Ms = sorted[Math.ceil(count * 0.95) - 1];
      // An older cached viewer may only provide submitted draw timestamps.
      const hasCallbacks = callbackIntervalCount >= count && previousCallback === timestamp;
      return {
        durationMs,
        intervals: count,
        framesPerSecond: count * 1000 / durationMs,
        p95Ms,
        longestMs: sorted[count - 1],
        adapted: cadenceDownshifts > 0,
        targetFps: currentTarget,
        cadenceDownshifts,
        cadenceRetries,
        meetsTarget: p95Ms <= P95_LIMIT_MS && cadenceDownshifts === 0,
        nativeAnimationCallbacks: hasCallbacks ? callbackIntervalCount + 1 : null,
        nativeAnimationCallbackP95Ms: hasCallbacks && callbackIntervalCount <= callbackIntervals.length
          ? percentile95(callbackIntervals, callbackIntervalCount) : null,
        cadenceSkippedCallbacks: hasCallbacks ? callbackIntervalCount - count : null,
        synchronousDrawCpuSamples: cpuCount,
        synchronousDrawCpuP95Ms: percentile95(drawCpuSamples, cpuCount)
      };
    }
  };
}

function viewportBounds() {
  const viewport = window.visualViewport;
  return {
    left: viewport?.offsetLeft ?? 0,
    top: viewport?.offsetTop ?? 0,
    width: viewport?.width ?? window.innerWidth,
    height: viewport?.height ?? window.innerHeight,
    scale: viewport?.scale ?? 1
  };
}

export function viewerVisible(bounds, viewport) {
  const width = Math.min(viewport.left + viewport.width, bounds.left + bounds.width) - Math.max(viewport.left, bounds.left);
  const height = Math.min(viewport.top + viewport.height, bounds.top + bounds.height) - Math.max(viewport.top, bounds.top);
  return width > 0 && height > 0 && width * height / (bounds.width * bounds.height) >= VISIBLE_FRACTION;
}

function sameRectangle(first, second) {
  return ["left", "top", "width", "height"].every((edge) => Math.abs(first[edge] - second[edge]) < .5);
}

function sameViewerLayout(first, second) {
  return sameRectangle(first.bounds, second.bounds) && sameRectangle(first.viewport, second.viewport) &&
    first.viewport.scale === second.viewport.scale && first.pixelWidth === second.pixelWidth && first.pixelHeight === second.pixelHeight;
}

export function createViewerReadiness() {
  let reference;
  let observations = 0;
  return (layout) => {
    if (!reference || !sameViewerLayout(reference, layout)) {
      reference = layout;
      observations = 0;
    }
    if (++observations < 3) return "moving";
    return viewerVisible(layout.bounds, layout.viewport) ? "ready" : "obscured";
  };
}

function measureViewer(canvas) {
  return { bounds: canvas.getBoundingClientRect(), viewport: viewportBounds(), pixelWidth: canvas.width, pixelHeight: canvas.height };
}

function displayMetrics(canvas, viewport) {
  return {
    viewportWidth: window.innerWidth,
    viewportHeight: window.innerHeight,
    visualViewportWidth: viewport.width,
    visualViewportHeight: viewport.height,
    visualViewportScale: viewport.scale,
    canvasCssWidth: canvas.clientWidth,
    canvasCssHeight: canvas.clientHeight,
    canvasPixelWidth: canvas.width,
    canvasPixelHeight: canvas.height,
    devicePixelRatio: window.devicePixelRatio || 1
  };
}

export function samePlaybackDisplay(reference, current) {
  return Math.abs(reference.visualViewportWidth - current.visualViewportWidth) < .5 &&
    Math.abs(reference.visualViewportHeight - current.visualViewportHeight) < .5 &&
    ["viewportWidth", "viewportHeight", "visualViewportScale", "canvasCssWidth", "canvasCssHeight",
      "canvasPixelWidth", "canvasPixelHeight", "devicePixelRatio"].every((field) => reference[field] === current[field]);
}

function mount() {
  const element = (id) => document.getElementById(`benchmark-${id}`);
  const form = element("form");
  const start = element("start");
  const openControls = element("preview");
  const quality = element("quality");
  const page = document.querySelector(".motion-benchmark");
  const stage = element("stage");
  const poster = element("poster");
  const actions = element("actions");
  const controls = element("controls");
  const cancel = element("cancel");
  const play = element("play");
  const position = element("position");
  const status = element("status");
  const report = element("report");
  const reportText = element("result");
  const summary = element("summary");
  const cameras = document.querySelectorAll("[data-benchmark-camera]");
  let preview;
  let canvas;
  let loading;
  let run;
  let timeout;
  let positioningFrame;
  let playing = false;
  let hiddenPosition;
  const conditionsChanged = "Playback conditions changed. Keep the viewport and demo size steady, then start a new test.";
  const movedOutOfView = "The model moved out of view. Start a new test to get a complete result.";
  quality.value = window.FitnessMotionQuality.read();
  quality.addEventListener("change", () => {
    if (!window.FitnessMotionQuality.save(quality.value)) {
      status.textContent = "This browser could not save the setting. You can still measure it here.";
    } else {
      status.textContent = "Saved for this browser. You can measure playback with this setting.";
    }
  });

  const intersectionObserver = typeof IntersectionObserver === "function" ? new IntersectionObserver((entries) => {
    if (run?.display && entries.some((entry) => entry.target === canvas && entry.intersectionRatio < VISIBLE_FRACTION)) {
      abandon(movedOutOfView);
    }
  }, { threshold: VISIBLE_FRACTION }) : null;
  const resizeObserver = typeof ResizeObserver === "function" ? new ResizeObserver((entries) => {
    if (entries.some((entry) => entry.target === canvas)) checkPlaybackConditions();
  }) : null;

  function showActions() {
    page.classList.toggle("benchmark-running", Boolean(run));
    actions.hidden = !run && !preview;
    controls.hidden = Boolean(run) || !preview;
    cancel.hidden = !run;
    start.disabled = Boolean(run || loading);
    openControls.disabled = Boolean(run || loading || preview);
    quality.disabled = Boolean(run || loading || preview);
  }

  function stopPreview() {
    if (positioningFrame !== undefined) cancelAnimationFrame(positioningFrame);
    positioningFrame = undefined;
    loading?.abort();
    loading = null;
    preview?.dispose();
    preview = null;
    playing = false;
    hiddenPosition = undefined;
    if (canvas) {
      intersectionObserver?.unobserve(canvas);
      resizeObserver?.unobserve(canvas);
      canvas.remove();
      canvas = null;
    }
    poster.hidden = false;
    showActions();
  }

  function abandon(message) {
    run = null;
    clearTimeout(timeout);
    stopPreview();
    status.textContent = message;
  }

  function checkPlaybackConditions() {
    if (!run?.display) return true;
    const layout = measureViewer(canvas);
    if (!samePlaybackDisplay(run.display, displayMetrics(canvas, layout.viewport))) {
      abandon(conditionsChanged);
    } else if (!viewerVisible(layout.bounds, layout.viewport)) {
      abandon(movedOutOfView);
    } else {
      return true;
    }
    return false;
  }

  function positionViewer(output, attempt) {
    attempt.positioningDeadline ??= performance.now() + POSITIONING_LIMIT_MS;
    status.textContent = "Positioning the demo…";
    const readiness = createViewerReadiness();
    let lastCenter;

    function center(layout) {
      lastCenter = layout;
      const { bounds, viewport } = layout;
      const top = bounds.top + bounds.height / 2 - (viewport.top + viewport.height / 2);
      if (Math.abs(top) >= .5) window.scrollBy({ top, behavior: "instant" });
    }

    function check(timestamp) {
      positioningFrame = undefined;
      if (run !== attempt || canvas !== output) return;
      if (timestamp >= attempt.positioningDeadline) {
        abandon("Could not fit the demo on screen. Close the keyboard, zoom out or use a taller window, then start a new test.");
        return;
      }
      const layout = measureViewer(output);
      const state = readiness(layout);
      if (state === "ready") {
        attempt.positionedLayout = layout;
        preview.setPlaying(true);
        return;
      }
      if (state === "obscured" && !sameViewerLayout(lastCenter, layout)) center(layout);
      positioningFrame = requestAnimationFrame(check);
    }

    center(measureViewer(output));
    positioningFrame = requestAnimationFrame(check);
  }

  function recordDraw(timestamp, targetFps, drawCpuMs) {
    if (!run || !preview) return;
    if (document.hidden) {
      abandon("Keep the model visible and start a new test.");
      return;
    }
    if (!run.display) {
      // The toolbar can move again between the readiness check and this draw.
      const current = measureViewer(canvas);
      if (!viewerVisible(current.bounds, current.viewport) || !sameViewerLayout(run.positionedLayout, current)) {
        preview.setPlaying(false);
        positionViewer(canvas, run);
        return;
      }
      run.display = displayMetrics(canvas, current.viewport);
      intersectionObserver?.observe(canvas);
      resizeObserver?.observe(canvas);
      status.textContent = "Collecting 30 seconds. Keep the demo visible and the phone awake.";
    }
    // The buffer and pixel density can change independently of the CSS layout.
    // Leave layout measurements to observer events and the final check.
    if (canvas.width !== run.display.canvasPixelWidth || canvas.height !== run.display.canvasPixelHeight ||
        (window.devicePixelRatio || 1) !== run.display.devicePixelRatio) {
      abandon(conditionsChanged);
      return;
    }
    const result = run.sample.add(timestamp, targetFps, drawCpuMs);
    if (!result) return;
    if (result.overflow) {
      abandon("The test recorded too many draw intervals. Start a new test to get a complete result.");
      return;
    }
    if (!checkPlaybackConditions()) return;

    const reportData = { device: run.device, viewport: run.display, exercise: "Bodyweight Squat", exerciseId: CLIP,
      quality: run.quality === "smoother" ? "Smoother" : "Default", antialias: preview.antialias,
      camera: "Side", speed: 1,
      method: "Animation callback timestamps for WebGL draws",
      targetMs: P95_LIMIT_MS, ...result };
    abandon("Test complete.");
    let note;
    if (result.targetFps === 30) note = "The viewer finished at the adaptive 30 fps target.";
    else if (result.adapted) note = "The viewer switched back to the 60 fps target during this run.";
    else if (result.meetsTarget) note = "The 20 ms target was met.";
    else note = "The 20 ms target was missed at the default frame-rate target.";
    summary.textContent = `p95 ${result.p95Ms.toFixed(2)} ms · ${result.framesPerSecond.toFixed(1)} fps. ${note}`;
    reportText.value = JSON.stringify(reportData, (key, value) => typeof value === "number" ?
      Number(value.toFixed(3)) : value, 2);
    report.hidden = false;
    report.scrollIntoView({ block: "nearest" });
  }

  function updatePosition({ duration, seconds }) {
    if (run) return;
    position.value = String(Math.round(seconds * 100 / duration));
    position.setAttribute("aria-valuetext", `${seconds.toFixed(2)} of ${duration.toFixed(2)} seconds`);
  }

  function setCamera(view) {
    preview.setView(view);
    for (const button of cameras) button.setAttribute("aria-pressed", String(button.dataset.benchmarkCamera === view));
  }

  function setPlayback(next) {
    playing = next;
    preview.setPlaying(next);
    play.textContent = next ? "Pause" : "Play";
  }

  async function loadPreview(benchmark) {
    const renderQuality = benchmark ? run.quality : quality.value;
    const controller = new AbortController();
    loading = controller;
    showActions();
    status.textContent = "Loading the detailed 3D demo…";
    try {
      const { createPreview } = await import("./animations/viewer.js");
      if (loading !== controller) return;
      const output = document.createElement("canvas");
      output.width = 640;
      output.height = 410;
      output.setAttribute("role", "img");
      output.setAttribute("aria-label", "Three-dimensional Bodyweight Squat form demo");
      canvas = output;
      poster.hidden = true;
      stage.append(output);
      const player = await createPreview(output, {
        clip: CLIP,
        signal: controller.signal,
        quality: renderQuality,
        onUnavailable() {
          if (canvas === output) abandon("WebGL stopped. The still image is available. You can try again.");
        },
        onProgress: benchmark ? undefined : updatePosition,
        onAnimationFrame: benchmark ? (timestamp) => run?.sample.addCallback(timestamp) : undefined,
        onAnimationDraw: benchmark ? recordDraw : undefined
      });
      if (loading !== controller) {
        player.dispose();
        return;
      }
      loading = null;
      preview = player;
      showActions();
      if (benchmark) {
        positionViewer(output, run);
      } else {
        stage.scrollIntoView({ block: "nearest" });
        setCamera("side");
        setPlayback(false);
        preview.seek(0.5);
        status.textContent = "Switch cameras to check the paused pose, or play and switch apps to check background pause.";
      }
    } catch {
      if (loading === controller) abandon("Could not load WebGL 3D. The still image is available. You can try again.");
    }
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (run || loading || document.hidden) return;
    const device = {
      model: element("device").value.trim(),
      osVersion: element("os").value.trim(),
      browserVersion: element("browser").value.trim()
    };
    if (Object.values(device).some((value) => !value)) {
      status.textContent = "Enter a device model, OS version, and browser version before starting.";
      return;
    }
    stopPreview();
    const focused = document.activeElement;
    if (focused instanceof HTMLInputElement && form.contains(focused)) focused.blur();
    report.hidden = true;
    reportText.value = "";
    run = { device, quality: quality.value, sample: createPlaybackSample() };
    timeout = setTimeout(() => abandon("Playback did not finish in one minute. Start a new test."), 60_000);
    loadPreview(true);
    stage.scrollIntoView({ block: "center", behavior: "instant" });
  });
  openControls.addEventListener("click", () => { if (!run && !loading && !preview) loadPreview(false); });
  cancel.addEventListener("click", () => {
    abandon("Test canceled. Start a new test to get a complete result.");
    start.focus({ preventScroll: true });
  });
  element("close").addEventListener("click", () => abandon("Preview closed."));
  play.addEventListener("click", () => setPlayback(!playing));
  position.addEventListener("input", () => {
    setPlayback(false);
    preview.seek(Number(position.value) / 100);
  });
  for (const button of cameras) button.addEventListener("click", () => {
    const before = preview.getTimeline().seconds;
    setCamera(button.dataset.benchmarkCamera);
    const samePose = Math.abs(preview.getTimeline().seconds - before) < 0.001;
    status.textContent = samePose ? "Camera changed. Animation position stayed the same." : "Animation position changed during the camera switch.";
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      if (run || loading) abandon("The page was hidden. Start a new test to get a complete result.");
      else if (preview && playing) {
        setPlayback(false);
        hiddenPosition = preview.getTimeline().seconds;
      }
    } else if (preview && hiddenPosition !== undefined) {
      const samePose = Math.abs(preview.getTimeline().seconds - hiddenPosition) < 0.001;
      status.textContent = samePose ? "Playback paused while the page was hidden and kept the same pose." :
        "Animation position changed while the page was hidden.";
      hiddenPosition = undefined;
    }
  });
  window.addEventListener("resize", checkPlaybackConditions);
  window.visualViewport?.addEventListener("resize", checkPlaybackConditions);
  window.visualViewport?.addEventListener("scroll", checkPlaybackConditions);
  window.addEventListener("scroll", checkPlaybackConditions, { passive: true });
  window.addEventListener("pagehide", () => {
    if (run || loading || preview) abandon("Playback ended when you left the page.");
    report.hidden = true;
    reportText.value = "";
  });
  showActions();
}

if (typeof document !== "undefined") mount();
