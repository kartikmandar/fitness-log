import { readFileSync, readdirSync } from "node:fs";
import test from "node:test";
import assert from "node:assert/strict";
import { runInNewContext } from "node:vm";

const script = readFileSync(new URL("../app/narration.js", import.meta.url), "utf8");
const local = { lang: "en-GB", localService: true, default: true };
const cloud = { lang: "en-GB", localService: false, default: true };

function fixture(voices = [local], { supported = true } = {}) {
  const submitted = [];
  const voiceEvents = new Set();
  let cancellationCount = 0;
  let candidates = voices;

  class Utterance {
    constructor(text) {
      this.text = text;
    }
  }

  const speech = {
    getVoices: () => candidates,
    speak: (utterance) => submitted.push(utterance),
    cancel: () => { cancellationCount += 1; },
    addEventListener(type, handler) {
      if (type === "voiceschanged") voiceEvents.add(handler);
    },
    removeEventListener(type, handler) {
      if (type === "voiceschanged") voiceEvents.delete(handler);
    }
  };
  const window = supported ? {
    speechSynthesis: speech,
    SpeechSynthesisUtterance: Utterance,
    navigator: { language: "en-GB" }
  } : {};
  runInNewContext(script, { window });

  return {
    api: window.FitnessNarration,
    submitted,
    get cancellationCount() { return cancellationCount; },
    get subscriptions() { return voiceEvents.size; },
    setVoices(next) {
      candidates = next;
      voiceEvents.forEach((handler) => handler());
    }
  };
}

test("all shipped demos have original text transcripts", () => {
  const { api } = fixture();
  const demos = readdirSync(new URL("../app/exercise-demos/", import.meta.url))
    .filter((name) => name.endsWith(".gif"))
    .map((name) => name.replace(/\.gif$/, ""));
  assert.ok(demos.length > 0);
  assert.ok(demos.every((id) => api.transcript(id).length > 20));
  assert.ok(["oedb-75", "oedb-1084", "oedb-129", "oedb-371", "oedb-348", "oedb-1652", "oedb-1700", "oedb-184", "oedb-1117", "oedb-2502", "oedb-1312", "oedb-475", "oedb-2507", "fitnesslog-forearm-side-plank", "oedb-1102",
    "oedb-718", "oedb-203", "oedb-92", "oedb-1572", "oedb-622", "oedb-1203", "oedb-1435", "oedb-1198", "oedb-1083", "oedb-1215", "oedb-1366",
    "openbody-band-pull-apart", "oedb-454", "oedb-1218", "oedb-1111", "fitnesslog-negative-pull-up",
    "fitnesslog-kneeling-band-lat-pulldown", "openbody-lat-pulldown-cable-e54b244975", "fitnesslog-low-platform-step-up", "oedb-1740", "oedb-2495", "oedb-369", "oedb-1143",
    "openbody-row-dumbbell-bent-over-e48eb744f6", "workoutdb-resistance-band-standing-an-fe6fc7dc0d", "oedb-1194", "oedb-2505", "oedb-376", "fitnesslog-alternating-forward-lunge", "oedb-177", "oedb-960", "oedb-687", "oedb-978", "oedb-986", "oedb-294", "oedb-1388",
    "openbody-squat-barbell-high-bar-45849dfcd0", "openbody-mountain-climber", "oedb-194", "oedb-595",
    "fitnesslog-bent-knee-glute-bridge-march", "oedb-2494"]
    .every((id) => api.transcript(id).length > 20));
  assert.equal(api.transcript("__proto__"), "");
  assert.equal(api.transcript("custom-catalog-exercise"), "");
});

test("plays only after a tap, chooses a local English voice, and ends once by default", () => {
  const german = { lang: "de-DE", localService: true, default: true };
  const { api, submitted } = fixture([cloud, german, local]);
  const narrator = api.create();
  const phases = [];
  narrator.onChange(({ playing }) => phases.push(playing));
  narrator.setClip("hip-hinge");
  assert.equal(narrator.canSpeak("hip-hinge"), true);
  assert.equal(submitted.length, 0);
  narrator.toggle();
  assert.equal(submitted.length, 1);
  assert.equal(submitted[0].voice, local);
  assert.equal(submitted[0].text, api.transcript("hip-hinge"));
  submitted[0].onend();
  assert.equal(submitted.length, 1);
  assert.deepEqual(phases, [false, false, true, false]);
});

test("unavailable and cloud-only voices never speak and a late local voice updates availability", () => {
  const { api, submitted, setVoices } = fixture([cloud]);
  const narrator = api.create();
  const availability = [];
  narrator.onChange(() => availability.push(narrator.canSpeak("floor-push-up")));
  narrator.setClip("floor-push-up");
  narrator.toggle();
  assert.equal(submitted.length, 0);
  setVoices([cloud, local]);
  assert.deepEqual(availability, [false, false, true]);
  assert.equal(submitted.length, 0);
  narrator.toggle();
  assert.equal(submitted.length, 1);
});

test("repeat is opt-in and stops immediately when muted", () => {
  const environment = fixture();
  const narrator = environment.api.create();
  narrator.setClip("quad-set");
  narrator.setRepeat(true);
  narrator.toggle();
  environment.submitted[0].onend();
  assert.equal(environment.submitted.length, 2);
  narrator.toggle();
  assert.equal(environment.cancellationCount, 1);
  environment.submitted[1].onend();
  assert.equal(environment.submitted.length, 2);
});

test("changing exercise stops old speech, resets repeat, and ignores stale events", () => {
  const environment = fixture();
  const narrator = environment.api.create();
  let state;
  narrator.onChange((value) => { state = value; });
  narrator.setClip("floor-push-up");
  narrator.setRepeat(true);
  narrator.toggle();
  narrator.setClip("hip-hinge");
  assert.equal(environment.cancellationCount, 1);
  assert.equal(state.repeat, false);
  narrator.toggle();
  environment.submitted[0].onerror();
  assert.equal(state.playing, true);
  environment.submitted[1].onerror();
  assert.equal(state.playing, false);
});

test("controllers share one audio channel and dispose their voice subscriptions", () => {
  const environment = fixture();
  const first = environment.api.create();
  const second = environment.api.create();
  first.setClip("quad-set");
  second.setClip("hip-hinge");
  first.toggle();
  second.toggle();
  assert.equal(environment.cancellationCount, 1);
  assert.equal(environment.submitted.length, 2);
  assert.equal(environment.subscriptions, 2);
  first.dispose();
  second.dispose();
  assert.equal(environment.cancellationCount, 2);
  assert.equal(environment.subscriptions, 0);
});

test("text remains available without the Speech Synthesis API", () => {
  const { api } = fixture([], { supported: false });
  const narrator = api.create();
  assert.ok(api.transcript("shoulder-internal-rotation-hold"));
  narrator.setClip("shoulder-internal-rotation-hold");
  assert.equal(narrator.canSpeak("shoulder-internal-rotation-hold"), false);
  narrator.toggle();
  narrator.dispose();
});
