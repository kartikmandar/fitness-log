import assert from "node:assert/strict";
import test from "node:test";
import { createFrameCadence } from "../tools/motion/frame-cadence.mjs";

const interval60 = 1000 / 60;

function fixture() {
  const cadence = createFrameCadence();
  let now = 0;
  let elapsedSeconds = 0;

  function sample(gap, cost = 0) {
    now += gap;
    const seconds = cadence.advance(now);
    if (seconds !== undefined) {
      cadence.observePaint(now, cost);
      elapsedSeconds += seconds;
    }
    return seconds;
  }

  return {
    cadence,
    sample,
    paintCount(samples, gap, cost = 0) {
      let count = 0;
      for (let frame = 0; frame < samples; frame += 1) {
        if (sample(gap, cost) !== undefined) count += 1;
      }
      return count;
    },
    elapsedSeconds: () => elapsedSeconds,
    timestamp: () => now,
  };
}

test("the detailed viewer targets 60 paints per second on 60, 90, and 120 Hz screens", () => {
  for (const refreshRate of [60, 90, 120]) {
    const clock = fixture();
    assert.equal(clock.sample(0), 0);
    assert.equal(clock.paintCount(refreshRate * 2, 1000 / refreshRate, 3), 120);
    assert.ok(Math.abs(clock.elapsedSeconds() - 2) < 1e-8);
  }
});

test("sustained slow rendering reduces draws to 30 fps without changing the animation clock", () => {
  const clock = fixture();
  assert.equal(clock.sample(0), 0);
  assert.equal(clock.paintCount(12, interval60, 12), 12);
  assert.equal(clock.paintCount(60, interval60, 2), 30);
  assert.ok(Math.abs(clock.elapsedSeconds() - 1.2) < 1e-8);
  assert.equal(clock.paintCount(120, interval60, 2), 60);
  assert.ok(Math.abs(clock.elapsedSeconds() - 3.2) < 1e-8);
});

test("slow browser callbacks trigger fallback even when render submission is fast", () => {
  const clock = fixture();
  clock.sample(0);
  assert.equal(clock.paintCount(12, 25, 2), 12);
  assert.equal(clock.paintCount(60, interval60, 2), 30);
  assert.ok(Math.abs(clock.elapsedSeconds() - 1.3) < 1e-8);
});

test("sustained callbacks on either side of 200 ms advance the pose and reach the fallback cap", () => {
  for (const gap of [199, 201, 250]) {
    const clock = fixture();
    clock.sample(0);
    assert.equal(clock.paintCount(12, gap, 3), 12);
    assert.equal(clock.cadence.targetFps(), 30);
    assert.ok(Math.abs(clock.elapsedSeconds() - 12 * gap / 1000) < 1e-8);
  }
});

test("large visible stalls limit every pose step and eventually lower the target", () => {
  const clock = fixture();
  assert.equal(clock.sample(0), 0);
  assert.equal(clock.sample(8), undefined);
  assert.equal(clock.sample(500), 0.25);
  assert.equal(clock.sample(501), 0.25);
  for (let frame = 0; frame < 10; frame += 1) assert.equal(clock.sample(1100, 3), 0.25);
  assert.equal(clock.cadence.targetFps(), 30);
  assert.equal(clock.elapsedSeconds(), 3);
});

test("occasional slow paints and isolated callback delays keep the full cadence", () => {
  const clock = fixture();
  for (let frame = 0; frame < 60; frame += 1) {
    clock.sample(interval60, frame % 4 === 0 ? 13 : 2);
  }
  clock.sample(75);
  assert.equal(clock.paintCount(60, interval60, 2), 60);
});

test("pausing or seeking discards idle time and stale slow samples", () => {
  const clock = fixture();
  assert.equal(clock.paintCount(11, interval60, 12), 11);
  clock.cadence.reset();
  assert.equal(clock.sample(3000, 12), 0);
  assert.equal(clock.paintCount(10, interval60, 12), 10);
  clock.cadence.reset();
  assert.equal(clock.sample(3000, 12), 0);
  assert.equal(clock.paintCount(60, interval60, 2), 60);
  assert.ok(Math.abs(clock.elapsedSeconds() - 80 / 60) < 1e-8);
});

test("a paused fallback viewer resumes at the same pose and retains its cap", () => {
  const clock = fixture();
  clock.paintCount(12, interval60, 12);
  clock.cadence.reset();
  assert.equal(clock.sample(5000), 0);
  assert.equal(clock.sample(interval60), undefined);
  assert.ok(Math.abs(clock.sample(interval60) - 1 / 30) < 1e-8);
});

test("a transient callback slowdown recovers full cadence with a healthy native clock and cheap paints", () => {
  const clock = fixture();
  clock.sample(0);
  clock.paintCount(13, 25, 2);
  assert.equal(clock.cadence.targetFps(), 30);
  assert.equal(clock.paintCount(180, interval60, 2), 90);
  assert.equal(clock.cadence.targetFps(), 30);
  clock.paintCount(360, interval60, 2);
  assert.equal(clock.cadence.targetFps(), 60);
  assert.equal(clock.paintCount(60, interval60, 2), 60);
  assert.ok(Math.abs(clock.elapsedSeconds() - clock.timestamp() / 1000) < 1e-8);
});

test("native 30 Hz, skipped long callbacks, and expensive fallback paints stay at 30", () => {
  const native30 = fixture();
  native30.sample(0);
  native30.paintCount(600, 1000 / 30, 2);
  assert.equal(native30.cadence.targetFps(), 30);
  assert.equal(native30.paintCount(30, 1000 / 30, 2), 30);

  const uneven = fixture();
  uneven.sample(0);
  uneven.paintCount(12, 25, 2);
  for (let frame = 0; frame < 360; frame += 1) {
    assert.equal(uneven.sample(22, 2), undefined);
    assert.ok(uneven.sample(1000 / 30 - 22, 2) > 0);
  }
  assert.equal(uneven.cadence.targetFps(), 30);

  const costly = fixture();
  costly.sample(0);
  costly.paintCount(12, interval60, 12);
  assert.equal(costly.paintCount(600, interval60, 9), 300);
  assert.equal(costly.cadence.targetFps(), 30);
});

test("isolated jitter does not block a healthy recovery", () => {
  for (const refreshRate of [60, 90, 120]) {
    const clock = fixture();
    clock.sample(0);
    clock.paintCount(12, interval60, 12);
    for (let frame = 0; frame < refreshRate * 7; frame += 1) {
      clock.sample(frame % refreshRate === 0 ? 25 : 1000 / refreshRate, 3);
    }
    assert.equal(clock.cadence.targetFps(), 60);
    assert.ok(Math.abs(clock.elapsedSeconds() - clock.timestamp() / 1000) < .02);
  }
});

test("failed full-rate trials back off without stretching or skipping pose time", () => {
  for (const fullRateCost of [9, 12]) {
    const clock = fixture();
    clock.sample(0);
    clock.paintCount(12, interval60, 12);
    const transitions = [{ fps: 30, at: clock.timestamp() }];
    for (let frame = 0; frame < 105 * 60; frame += 1) {
      const before = clock.cadence.targetFps();
      clock.sample(interval60, before === 30 ? 2 : fullRateCost);
      const fps = clock.cadence.targetFps();
      if (fps !== before) transitions.push({ fps, at: clock.timestamp() });
    }
    assert.deepEqual(transitions.map(({ fps }) => fps), [30, 60, 30, 60, 30, 60, 30, 60, 30, 60, 30]);
    for (const [index, minimum] of [4000, 8000, 16000, 32000, 32000].entries()) {
      const start = index * 2;
      const wait = transitions[start + 1].at - transitions[start].at;
      assert.ok(wait >= minimum - .01 && wait <= minimum + 50);
      assert.ok(transitions[start + 2].at - transitions[start + 1].at <= 1250);
    }
    assert.ok(Math.abs(clock.elapsedSeconds() - clock.timestamp() / 1000) <= interval60 / 1000 + 1e-8);
  }
});

test("pausing discards an unproven trial and later active playback can recover", () => {
  const clock = fixture();
  clock.sample(0);
  clock.paintCount(12, interval60, 12);
  for (let frame = 0; frame < 260 && clock.cadence.targetFps() === 30; frame += 1) {
    clock.sample(interval60, 2);
  }
  assert.equal(clock.cadence.targetFps(), 60);
  const active = clock.elapsedSeconds();
  clock.cadence.reset();
  assert.equal(clock.sample(5000, 2), 0);
  assert.equal(clock.cadence.targetFps(), 30);
  assert.equal(clock.paintCount(180, interval60, 2), 90);
  assert.equal(clock.cadence.targetFps(), 30);
  clock.paintCount(240, interval60, 2);
  assert.equal(clock.cadence.targetFps(), 60);
  assert.ok(Math.abs(clock.elapsedSeconds() - active - 7) < 1e-8);
});

test("a visible stall interrupts a full-rate trial while preserving its bounded pose advance", () => {
  const clock = fixture();
  clock.sample(0);
  clock.paintCount(12, 25, 2);
  for (let frame = 0; frame < 260 && clock.cadence.targetFps() === 30; frame += 1) {
    clock.sample(interval60, 2);
  }
  assert.equal(clock.cadence.targetFps(), 60);
  assert.equal(clock.sample(500, 2), .25);
  assert.equal(clock.cadence.targetFps(), 30);
  assert.equal(clock.paintCount(360, interval60, 2), 180);
  assert.equal(clock.cadence.targetFps(), 30);
});
