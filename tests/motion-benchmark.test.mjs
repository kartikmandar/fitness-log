import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import test from "node:test";
import { createPlaybackSample, createViewerReadiness, samePlaybackDisplay, viewerVisible } from "../app/motion-benchmark.js";

const motionQuality = readFileSync(new URL("../app/motion-quality.js", import.meta.url), "utf8");

test("the 3D quality preference persists on this device and defaults if storage is unavailable", () => {
  const values = new Map();
  const storage = {
    getItem: (key) => values.get(key),
    setItem: (key, value) => values.set(key, value),
    removeItem: (key) => values.delete(key)
  };
  const browser = {};
  Object.defineProperty(browser, "localStorage", { get() { throw new Error("Unavailable"); } });
  const open = (window) => {
    runInNewContext(motionQuality, { window });
    return window.FitnessMotionQuality;
  };

  const setting = open({ localStorage: storage });
  assert.equal(setting.read(), "default");
  assert.equal(setting.save("smoother"), true);
  assert.equal(open({ localStorage: storage }).read(), "smoother");
  assert.equal(setting.save("unknown"), false);
  assert.equal(setting.read(), "smoother");
  assert.equal(setting.save("default"), true);
  assert.equal(open({ localStorage: storage }).read(), "default");
  assert.equal(open(browser).read(), "default");
  assert.equal(browser.FitnessMotionQuality.save("smoother"), false);
});

const canvasBounds = { left: 20, top: 30, width: 200, height: 100 };
const viewBounds = { left: 20, top: 30, width: 200, height: 100, scale: 1 };
const viewportSample = { bounds: canvasBounds, viewport: viewBounds, pixelWidth: 300, pixelHeight: 150 };

test("the 75% visible area uses both offsets of the visual viewport", () => {
  assert.equal(viewerVisible(canvasBounds, { ...viewBounds, left: 70 }), true);
  assert.equal(viewerVisible(canvasBounds, { ...viewBounds, left: 70.001 }), false);
  assert.equal(viewerVisible(canvasBounds, { ...viewBounds, top: 55 }), true);
  assert.equal(viewerVisible(canvasBounds, { ...viewBounds, top: 55.001 }), false);
  assert.equal(viewerVisible(canvasBounds, { ...viewBounds, left: 60, top: 40 }), false);
  assert.equal(viewerVisible({ ...canvasBounds, width: 0 }, viewBounds), false);
});

test("positioning needs three consecutive observations of stable canvas and viewport geometry", () => {
  const readiness = createViewerReadiness();
  // A change in the viewport, canvas position or drawing buffer restarts the observations.
  assert.equal(readiness(viewportSample), "moving");
  assert.equal(readiness({ ...viewportSample, viewport: { ...viewBounds, top: 35, height: 90 } }), "moving");
  assert.equal(readiness(viewportSample), "moving");
  assert.equal(readiness({ ...viewportSample, bounds: { ...canvasBounds, top: 30.3 } }), "moving");
  assert.equal(readiness({ ...viewportSample, bounds: { ...canvasBounds, top: 30.6 } }), "moving");
  const positioned = { ...viewportSample, pixelHeight: 151 };
  assert.equal(readiness(positioned), "moving");
  assert.equal(readiness(positioned), "moving");
  assert.equal(readiness(positioned), "ready");
  assert.equal(readiness({ ...positioned, viewport: { ...viewBounds, scale: 1.01 } }), "moving");
});

test("a stable but clipped canvas can become ready after the viewport moves", () => {
  const readiness = createViewerReadiness();
  const clipped = { ...viewportSample, viewport: { ...viewBounds, height: 74 } };
  assert.equal(readiness(clipped), "moving");
  assert.equal(readiness(clipped), "moving");
  assert.equal(readiness(clipped), "obscured");
  assert.equal(readiness(viewportSample), "moving");
  assert.equal(readiness(viewportSample), "moving");
  assert.equal(readiness(viewportSample), "ready");
});

test("the benchmark rejects viewport, zoom, CSS and drawing-buffer size changes", () => {
  const display = {
    viewportWidth: 390, viewportHeight: 844,
    visualViewportWidth: 390, visualViewportHeight: 759, visualViewportScale: 1,
    canvasCssWidth: 356, canvasCssHeight: 228, canvasPixelWidth: 534, canvasPixelHeight: 342,
    devicePixelRatio: 3
  };
  assert.equal(samePlaybackDisplay(display, { ...display, visualViewportHeight: 758.75 }), true);
  assert.equal(samePlaybackDisplay(display, { ...display, visualViewportHeight: 758.5 }), false);
  for (const [field, value] of Object.entries(display)) {
    assert.equal(samePlaybackDisplay(display, { ...display, [field]: value + 1 }), false, field);
  }
  // Scrolling can keep the canvas visible without changing the rendered resolution.
  assert.equal(samePlaybackDisplay(display, { ...display, visualViewportTop: 20 }), true);
});

test("the playback benchmark only reports after a full 30-second sample", () => {
  const run = createPlaybackSample();
  for (let frame = 0; frame < 1_800; frame += 1) {
    assert.equal(run.add(frame * 1000 / 60, 60), null);
  }
  const result = run.add(30_000, 60);
  assert.equal(result.intervals, 1_800);
  assert.equal(result.durationMs, 30_000);
  assert.equal(result.framesPerSecond, 60);
  assert.ok(Math.abs(result.p95Ms - 1000 / 60) < 1e-8);
  assert.equal(result.adapted, false);
  assert.equal(result.targetFps, 60);
  assert.equal(result.meetsTarget, true);
});

test("the benchmark reports submitted draw cadence and adaptive target separately", () => {
  const run = createPlaybackSample(1200);
  for (let frame = 0; frame < 36; frame += 1) {
    assert.equal(run.add(frame * 1000 / 30, frame < 12 ? 60 : 30), null);
  }
  const result = run.add(1200, 30);
  assert.equal(result.intervals, 36);
  assert.equal(result.framesPerSecond, 30);
  assert.ok(Math.abs(result.p95Ms - 1000 / 30) < 1e-8);
  assert.equal(result.adapted, true);
  assert.equal(result.targetFps, 30);
  assert.equal(result.cadenceDownshifts, 1);
  assert.equal(result.cadenceRetries, 0);
  assert.equal(result.meetsTarget, false);

  const fast = createPlaybackSample(20);
  fast.add(0, 30);
  fast.add(10, 30);
  const adapted = fast.add(20, 30);
  assert.equal(adapted.p95Ms, 10);
  assert.equal(adapted.meetsTarget, false);
});

test("the benchmark reports recovered cadence without discarding earlier downshifts", () => {
  const run = createPlaybackSample(83);
  for (const [timestamp, rate] of [[0, 60], [16.7, 30], [33.3, 60], [50, 30], [66.7, 30]]) {
    assert.equal(run.add(timestamp, rate), null);
  }
  const result = run.add(83.3, 60);
  assert.equal(result.targetFps, 60);
  assert.equal(result.cadenceDownshifts, 2);
  assert.equal(result.cadenceRetries, 2);
  assert.equal(result.adapted, true);
  assert.equal(result.meetsTarget, false);
});

test("p95 uses the nearest rank, tracks the longest interval, and does not round the threshold", () => {
  const run = createPlaybackSample(401);
  run.add(0, 60);
  for (let i = 1; i < 20; i += 1) assert.equal(run.add(i * 19, 60), null);
  const result = run.add(401, 60);
  assert.equal(result.p95Ms, 19);
  assert.equal(result.longestMs, 40);
  assert.equal(result.meetsTarget, true);

  const justOver = createPlaybackSample(40);
  justOver.add(0, 60);
  justOver.add(20.001, 60);
  assert.equal(justOver.add(40.002, 60).meetsTarget, false);
});

test("invalid or duplicate callbacks do not contribute and the sampler bounds memory", () => {
  const run = createPlaybackSample();
  assert.equal(run.add(NaN, 60), null);
  assert.equal(run.add(10, 60), null);
  assert.equal(run.add(10, 60), null);
  assert.equal(run.add(9, 60), null);
  for (let frame = 1; frame <= 2_048; frame += 1) assert.equal(run.add(10 + frame, 60), null);
  assert.deepEqual(run.add(2_059, 60), { overflow: true });
});

test("callback delivery and draw work distinguish identical adaptive draw reports", () => {
  function sample(nativeHz, cpuMs) {
    const run = createPlaybackSample(1000);
    let result;
    for (let frame = 0; frame <= nativeHz; frame += 1) {
      const timestamp = frame * 1000 / nativeHz;
      run.addCallback(timestamp);
      if (frame % (nativeHz / 30) === 0) result = run.add(timestamp, 30, cpuMs);
    }
    return result;
  }
  const slowCallbacks = sample(30, 1);
  const slowDraws = sample(60, 12);
  for (const field of ["durationMs", "intervals", "framesPerSecond", "p95Ms", "longestMs", "adapted", "targetFps", "meetsTarget"]) {
    assert.equal(slowCallbacks[field], slowDraws[field], field);
  }
  assert.equal(slowCallbacks.nativeAnimationCallbacks, 31);
  assert.equal(slowDraws.nativeAnimationCallbacks, 61);
  assert.ok(Math.abs(slowCallbacks.nativeAnimationCallbackP95Ms - 1000 / 30) < 1e-8);
  assert.ok(Math.abs(slowDraws.nativeAnimationCallbackP95Ms - 1000 / 60) < 1e-8);
  assert.equal(slowCallbacks.cadenceSkippedCallbacks, 0);
  assert.equal(slowDraws.cadenceSkippedCallbacks, 30);
  assert.equal(slowCallbacks.synchronousDrawCpuSamples, 31);
  assert.equal(slowDraws.synchronousDrawCpuSamples, 31);
  assert.equal(slowCallbacks.synchronousDrawCpuP95Ms, 1);
  assert.equal(slowDraws.synchronousDrawCpuP95Ms, 12);
});

test("only callbacks in the measured window and valid draw CPU time contribute", () => {
  const run = createPlaybackSample(30);
  run.addCallback(10);
  run.addCallback(20);
  run.add(20, 60, 99);
  run.addCallback(NaN);
  run.addCallback(19);
  run.addCallback(30);
  run.addCallback(30);
  run.add(30, 60, -1);
  run.add(30, 60, 1000);
  run.addCallback(40);
  run.add(40, 60, 0);
  run.addCallback(50);
  const result = run.add(50, 60, 5);
  assert.equal(result.nativeAnimationCallbacks, 4);
  assert.equal(result.nativeAnimationCallbackP95Ms, 10);
  assert.equal(result.cadenceSkippedCallbacks, 0);
  assert.equal(result.synchronousDrawCpuSamples, 3);
  assert.equal(result.synchronousDrawCpuP95Ms, 99);
  assert.equal(result.meetsTarget, true);

  const legacy = createPlaybackSample(20);
  legacy.add(0, 60);
  const old = legacy.add(20, 60);
  assert.equal(old.nativeAnimationCallbacks, null);
  assert.equal(old.nativeAnimationCallbackP95Ms, null);
  assert.equal(old.cadenceSkippedCallbacks, null);
  assert.equal(old.synchronousDrawCpuSamples, 0);
  assert.equal(old.synchronousDrawCpuP95Ms, null);
  assert.equal(old.meetsTarget, true);
});

test("high refresh can complete a 30-second diagnostic at the default draw cap", () => {
  const run = createPlaybackSample();
  let result;
  for (let frame = 0; frame <= 14_400; frame += 1) {
    const timestamp = frame * 1000 / 480;
    run.addCallback(timestamp);
    if (frame % 8 === 0) result = run.add(timestamp, 60, 3);
  }
  assert.equal(result.durationMs, 30_000);
  assert.equal(result.framesPerSecond, 60);
  assert.ok(result.meetsTarget);
  assert.equal(result.nativeAnimationCallbacks, 14_401);
  assert.equal(result.cadenceSkippedCallbacks, 12_600);
  assert.ok(Math.abs(result.nativeAnimationCallbackP95Ms - 1000 / 480) < 1e-8);
  assert.equal(result.synchronousDrawCpuSamples, 1_801);
  assert.equal(result.synchronousDrawCpuP95Ms, 3);
});

test("extreme callback counts remain exact while an overfull percentile sample is omitted", () => {
  const run = createPlaybackSample(20);
  run.addCallback(0);
  run.add(0, 60, 2);
  for (let frame = 1; frame <= 20_000; frame += 1) run.addCallback(frame / 1000);
  const result = run.add(20, 60, 3);
  assert.equal(result.durationMs, 20);
  assert.equal(result.nativeAnimationCallbacks, 20_001);
  assert.equal(result.cadenceSkippedCallbacks, 19_999);
  assert.equal(result.nativeAnimationCallbackP95Ms, null);
  assert.equal(result.synchronousDrawCpuP95Ms, 3);
  assert.equal(result.meetsTarget, true);
});
