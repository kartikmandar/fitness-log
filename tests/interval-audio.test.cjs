"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = readFileSync(join(__dirname, "../app/interval-audio.js"), "utf8");

function audioFor(window) {
  vm.runInNewContext(source, { window });
  return window.FitnessIntervalAudio.create();
}

test("interval cues wait for user activation and play a single distinct sequence per phase", async () => {
  const oscillators = [];
  const gains = [];
  const context = {
    state: "suspended",
    currentTime: 5,
    destination: {},
    async resume() { this.state = "running"; },
    createOscillator() {
      const frequencies = [];
      const stops = [];
      const oscillator = {
        frequencies,
        stops,
        frequency: { setValueAtTime(value) { frequencies.push(value); } },
        start() {},
        stop(time) { stops.push(time); },
        connect() {},
        disconnect() {},
      };
      oscillators.push(oscillator);
      return oscillator;
    },
    createGain() {
      const gain = {
        gain: { setValueAtTime() {}, linearRampToValueAtTime() {} },
        connect() {},
        disconnect() { this.disconnected = true; },
      };
      gains.push(gain);
      return gain;
    },
  };
  const audio = audioFor({ AudioContext: function () { return context; } });
  assert.equal(audio.available, true);
  assert.equal(audio.play("work"), false);
  assert.equal(await audio.enable(), true);
  assert.equal(audio.play("work"), true);
  assert.equal(audio.play("rest"), true);
  assert.equal(gains[0].disconnected, true);
  assert.equal(oscillators[0].stops.at(-1), undefined);
  assert.equal(audio.play("complete"), true);
  assert.deepEqual(oscillators.map(({ frequencies }) => frequencies), [[660], [440], [523, 660]]);
  audio.stop();
  assert.equal(gains[2].disconnected, true);
  assert.equal(audio.play("other"), false);
});

test("interval cues degrade to the visual clock if audio is missing or denied", async () => {
  const unavailable = audioFor({});
  assert.equal(unavailable.available, false);
  assert.equal(await unavailable.enable(), false);
  const blocked = audioFor({ AudioContext: function () { throw new Error("Audio denied"); } });
  assert.equal(await blocked.enable(), false);
  assert.equal(blocked.play("rest"), false);
});
