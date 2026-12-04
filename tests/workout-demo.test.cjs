"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const { setImmediate: finishLoading } = require("node:timers/promises");
const vm = require("node:vm");

const workouts = fs.readFileSync(path.join(__dirname, "../app/workouts.js"), "utf8");
const narration = fs.readFileSync(path.join(__dirname, "../app/narration.js"), "utf8");

test("the browser written guides match the authored active catalog registry", () => {
  const asset = fs.readFileSync(path.join(__dirname, "../app/exercise-guides.js"), "utf8");
  const authored = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/exercise-guides.json"), "utf8"));
  const { exercises } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  const window = {};
  vm.runInNewContext(asset, { window });
  const registry = window.FitnessExerciseGuides;
  const results = exercises.flatMap((exercise) => {
    const guide = registry.get(exercise.id);
    return guide ? [{ exercise, guide }] : [];
  });
  assert.deepEqual(results.map(({ exercise }) => exercise.id).sort(), Object.keys(authored).sort());
  assert.equal(new Set(results.map(({ exercise }) => exercise.equipment_group)).size, 3);
  assert.equal(registry.get("constructor"), undefined);
  assert.equal(registry.get("__proto__"), undefined);
  assert.ok(Object.isFrozen(registry));
  for (const { exercise, guide } of results) {
    assert.deepEqual({ ...guide }, authored[exercise.id]);
    assert.ok(Object.isFrozen(guide), exercise.id);
    const reference = new URL(guide.url);
    assert.equal(reference.protocol, "https:", exercise.id);
    assert.ok(!reference.username && !reference.password, exercise.id);
  }
});

class Element extends EventTarget {
  constructor(tagName) {
    super();
    this.tagName = tagName;
    this.children = [];
    this.attributes = new Map();
    this.hidden = false;
  }

  setAttribute(name, value) { this.attributes.set(name, value); }
  getAttribute(name) { return this.attributes.get(name) ?? null; }
  querySelector(selector) {
    assert.equal(selector, '[aria-pressed="true"]');
    return this.find((element) => element.getAttribute("aria-pressed") === "true");
  }
  querySelectorAll(selector) {
    assert.equal(selector, ".exercise-demo-image");
    const children = this.children.flatMap((child) => child.querySelectorAll(selector));
    return this.className?.split(" ").includes("exercise-demo-image") ? [this, ...children] : children;
  }
  removeAttribute(name) { this.attributes.delete(name); }
  showModal() { this.open = true; }
  close() {
    this.open = false;
    this.fire("close");
  }
  append(...children) {
    for (const child of children) child.parent = this;
    this.children.push(...children);
  }
  replaceChildren(...children) {
    this.children = [];
    this.append(...children);
  }
  remove() { this.parent.children = this.parent.children.filter((child) => child !== this); }
  contains(element) { return Boolean(this.find((child) => child === element)); }
  find(predicate) {
    if (predicate(this)) return this;
    for (const child of this.children) {
      const match = child.find(predicate);
      if (match) return match;
    }
  }
  fire(event) { this.dispatchEvent(new Event(event)); }
}

function viewer(onProgress, onUnavailable) {
  return {
    duration: 4,
    seconds: 0,
    speed: 1,
    disposed: false,
    getTimeline() { return { seconds: this.seconds, duration: this.duration }; },
    seek(fraction) { this.advance(fraction * this.duration); },
    advance(seconds) {
      this.seconds = seconds;
      onProgress?.(this.getTimeline());
    },
    setSpeed(speed) { this.speed = speed; },
    setPlaying(playing) { this.playing = playing; },
    setView(view) { this.view = view; },
    setClip(clip) { this.clip = clip; },
    dispose() { this.disposed = true; },
    loseContext() {
      this.dispose();
      onUnavailable();
    }
  };
}

function app(exercise, {
  supportGuides = true, phases = [], supportGrip = false, supportExtraView = false,
  includeNarration = false, resolveCatalogDemo = false, detailedDuration = 4,
  standardDuration = 4, standardPhases = [], planned, formGuides = new Map(), speechSynthesis
} = {}) {
  const detailed = [];
  const standard = [];
  const body = new Element("body");
  const documentEvents = new Map();
  const observers = [];
  let rejectNext = false;
  const document = {
    body, activeElement: body, hidden: false,
    createElement(tag) {
      const element = new Element(tag);
      element.focus = () => { document.activeElement = element; };
      return element;
    },
    getElementById: () => null,
    addEventListener(type, handler) { documentEvents.set(type, handler); }
  };
  const window = {
    FitnessExerciseGuides: formGuides,
    speechSynthesis,
    SpeechSynthesisUtterance: class {
      constructor(text) { this.text = text; }
    },
    IntersectionObserver: class {
      constructor(callback) {
        this.callback = callback;
        this.targets = new Set();
        observers.push(this);
      }
      observe(target) { this.targets.add(target); }
      unobserve(target) { this.targets.delete(target); }
      disconnect() { this.disconnected = true; }
      report(target, ratio) {
        assert.ok(this.targets.has(target));
        this.callback([{ target, isIntersecting: ratio > 0, intersectionRatio: ratio }]);
      }
    },
    FitnessMotion: {
      mount(_canvas, _clip, { onProgress }) {
        const model = viewer(onProgress);
        model.duration = standardDuration;
        model.getPhases = () => standardPhases;
        standard.push(model);
        return model;
      }
    }
  };
  if (planned) {
    window.FitnessLibrary = {
      planned(date) {
        assert.equal(date, planned.date);
        return planned;
      },
      getExercise(id) {
        assert.equal(id, planned.routine.exercises[0].exerciseId);
        return { ...exercise, catalogDemo: window.WorkoutPlan.catalogDemoId(exercise.id) };
      },
      routineDose: (_exercise, sets, reps) => `${sets} × ${reps}`
    };
  }
  if (includeNarration) vm.runInNewContext(narration, { window });
  const source = workouts.replace('import("./animations/viewer.js")', "loadViewer()");
  assert.notEqual(source, workouts);
  vm.runInNewContext(source, {
    AbortController, URL, window, document,
    loadViewer: async () => ({
      async createPreview(canvas, { clip, onProgress, onUnavailable, jointGuideCanvas, shoulderEffortCanvas }) {
        if (rejectNext) {
          rejectNext = false;
          document.activeElement = body;
          throw new Error("Synthetic unavailable model");
        }
        const model = viewer(onProgress, onUnavailable);
        model.duration = detailedDuration;
        model.clip = clip;
        model.shoulderEffortCanvas = shoulderEffortCanvas;
        model.getPhases = () => phases;
        model.supportsJointGuides = Boolean(jointGuideCanvas && supportGuides);
        model.supportsGripFocus = supportGrip;
        model.supportsExtraView = supportExtraView;
        model.setGripFocus = (enabled) => { model.gripFocus = enabled; };
        model.refreshLayout = () => {
          model.firstVisiblePose = {
            size: [canvas.width, canvas.height], view: model.view, seconds: model.seconds, playing: model.playing,
            hidden: canvas.hidden || canvas.parent.hidden
          };
        };
        model.setJointGuides = (enabled) => {
          if (model.supportsJointGuides) jointGuideCanvas.hidden = !enabled;
        };
        detailed.push(model);
        return model;
      }
    })
  });
  const { catalogDemoId, renderDemo, sessionFor } = window.WorkoutPlan;
  if (planned) {
    [exercise] = sessionFor(planned.day, planned.date).exercises;
  } else if (resolveCatalogDemo) {
    exercise = { ...exercise, catalogDemo: catalogDemoId(exercise.id) };
  }
  const demo = renderDemo(exercise);
  const picture = demo.find((element) => element.className === "inline-demo-picture");
  return {
    demo, detailed, standard, observers, catalogDemoId, exercise, renderDemo,
    activeElement: () => document.activeElement,
    rejectNextModel: () => { rejectNext = true; },
    enlarge: demo.find((element) => element.textContent === "Enlarge"),
    get dialog() { return body.find((element) => element.tagName === "dialog"); },
    timeline: demo.find((element) => element.className === "demo-timeline"),
    slider: demo.find((element) => element.type === "range"),
    halfSpeed: demo.find((element) => element.textContent === "Half speed"),
    playback: demo.find((element) => element.className?.includes("demo-playback")),
    front: demo.find((element) => element.getAttribute("aria-label") === "Front view"),
    show(visible, ratio = visible ? 1 : 0) {
      observers[0].report(picture, visible ? ratio : 0);
    },
    setDocumentHidden(hidden) {
      document.hidden = hidden;
      documentEvents.get("visibilitychange")();
    }
  };
}

const squat = { id: "oedb-1312", catalogDemo: "oedb-1312", name: "Bodyweight Squat" };

const writtenExercise = { id: "oedb-1392", catalogId: "oedb-1392", name: "Bodyweight Good Morning" };
const writtenGuide = {
  setup: "Synthetic setup cue.",
  movement: "Synthetic movement cue.",
  check: "Synthetic form check.",
  publisher: "Example training reference",
  url: "https://example.com/form-reference"
};

function guideMap(exercise = writtenExercise, guide = writtenGuide) {
  return new Map([[exercise.catalogId, guide]]);
}

test("a saved alias keeps its logging ID and shows the canonical written guide", () => {
  const alias = "oedb-268";
  const { exercise, demo } = app(writtenExercise, {
    formGuides: guideMap(),
    planned: {
      day: "monday", date: "2026-04-20",
      routine: { exercises: [{ exerciseId: alias, sets: 2, reps: 6 }] }
    }
  });
  assert.equal(exercise.id, alias);
  assert.equal(exercise.catalogId, writtenExercise.catalogId);
  assert.equal(exercise.dose, "2 × 6");
  assert.equal(demo.tagName, "details");
  assert.deepEqual(demo.children.map(({ tagName }) => tagName), ["summary", "dl", "p"]);
  assert.equal(demo.children[0].textContent, "How to do it");
  assert.deepEqual(demo.children[1].children.map(({ textContent }) => textContent), [
    "Setup", writtenGuide.setup, "Movement", writtenGuide.movement, "Form check", writtenGuide.check
  ]);
  const link = demo.find(({ tagName }) => tagName === "a");
  assert.equal(link.textContent, writtenGuide.publisher);
  assert.equal(link.href, writtenGuide.url);
  assert.equal(link.target, "_blank");
  assert.equal(link.rel, "noopener noreferrer");
});

test("an invalid form reference does not hide the three movement cues", () => {
  for (const url of ["javascript:alert(1)", "http://example.com", "https://name:secret@example.com", "invalid"]) {
    const { demo } = app(writtenExercise, { formGuides: guideMap(writtenExercise, { ...writtenGuide, url }) });
    assert.equal(demo.tagName, "details");
    assert.equal(demo.find(({ tagName }) => tagName === "a"), undefined, url);
    assert.equal(demo.find(({ textContent }) => textContent === writtenGuide.movement)?.tagName, "dd");
  }
});

test("public guides preserve the inline 3D demo, private custom cue and archived fallback", () => {
  const modeled = { ...squat, catalogId: squat.id };
  const { demo } = app(modeled, { formGuides: guideMap(modeled) });
  assert.equal(demo.className, "inline-demo inline-demo-detailed");
  assert.ok(demo.find(({ className }) => className === "inline-demo-picture"));
  const guide = demo.find(({ className }) => className === "exercise-form-guide");
  assert.equal(guide.children[0].textContent, "How to do it");
  assert.equal(guide.find(({ textContent }) => textContent === writtenGuide.movement)?.tagName, "dd");

  const options = { formGuides: guideMap() };
  const custom = { id: writtenExercise.id, name: "Personal variation", cue: "My own cue" };
  assert.equal(app(custom, options).demo.textContent, custom.cue);
  const archived = { ...writtenExercise, archived: true };
  assert.equal(app(archived, options).demo.textContent, "This exercise is preserved in your log.");
  assert.equal(app(writtenExercise).demo.textContent, "A form demo is not available for this exercise.");
});

test("the standard catalog Push-Up plays the floor push-up clip from the side and foot end", async () => {
  const demo = app({ id: "oedb-1551", catalogDemo: "floor-push-up", name: "Push-Up" });
  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  const model = demo.detailed[0];
  assert.equal(model.clip, "floor-push-up");
  assert.equal(model.view, "side");
  assert.equal(model.playing, true);
  const footEnd = demo.demo.find((element) => element.getAttribute("aria-label") === "Foot end view");
  assert.equal(footEnd.textContent, "Foot end");
  footEnd.fire("click");
  assert.equal(model.view, "front");
  assert.equal(model.playing, true);
});

test("Band-Resisted Push-Up has its own model, setup cues and band-visible camera", async () => {
  const id = "fitnesslog-band-resisted-push-up";
  const { exercises, redirects } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  assert.equal(redirects["workoutdb-resistance-band-resisted-pu-94ef23898b"], id);
  const exercise = exercises.find((candidate) => candidate.id === id);
  assert.equal(exercise.tracking_type, "bodyweight_reps");
  assert.deepEqual(exercise.equipment, ["resistance_band"]);
  const demo = app(exercise, { resolveCatalogDemo: true, includeNarration: true, supportExtraView: true });
  assert.equal(demo.catalogDemoId(id), id);
  assert.equal(demo.catalogDemoId("oedb-1551"), "floor-push-up");

  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  const model = demo.detailed[0];
  assert.equal(model.clip, id);
  assert.equal(model.view, "side");
  assert.equal(model.playing, true);
  findText(demo.demo, "Foot end").fire("click");
  assert.equal(model.view, "front");

  demo.enlarge.fire("click");
  await finishLoading();
  const angle = findText(demo.dialog, "Three-quarter");
  assert.match(angle.getAttribute("aria-description"), /band across the upper back.*palms/i);
  angle.fire("click");
  assert.equal(demo.detailed.at(-1).view, "extra");
  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.match(transcript.find((element) => element.tagName === "p").textContent, /band across your upper back.*below your neck.*pin one end under each palm/i);
});

test("narration repeats only the selected clip and switches between cards with one active voice", async () => {
  let speaking = null;
  const spoken = [];
  const canceled = [];
  const speechSynthesis = {
    getVoices: () => [{ localService: true, lang: "en-GB" }],
    speak(utterance) {
      assert.equal(speaking, null, "Narration submits only one utterance at a time");
      speaking = utterance;
      spoken.push(utterance);
    },
    cancel() {
      canceled.push(speaking);
      speaking = null;
    }
  };
  function finishVoice() {
    const finished = speaking;
    speaking = null;
    finished.onend();
  }
  const fixture = app({
    id: "glute-bridge", demo: true, name: "Glute bridge", bandCue: "Use a light loop"
  }, { includeNarration: true, speechSynthesis });
  const bridge = fixture.demo;
  const pushUp = fixture.renderDemo({ id: "floor-push-up", name: "Regular floor push-up", demo: true });
  for (const card of [bridge, pushUp]) fixture.observers[0].report(card, 1);

  const repeat = findText(bridge, "Repeat");
  assert.equal(repeat.getAttribute("aria-pressed"), "false");
  repeat.fire("click");
  findText(bridge, "Narrate").fire("click");
  const originalVoice = speaking;
  assert.match(originalVoice.text, /Lie on your back/i);

  findText(bridge, "light loop").fire("click");
  assert.deepEqual(canceled, [originalVoice]);
  assert.equal(speaking, null);
  assert.equal(repeat.getAttribute("aria-pressed"), "false");
  findText(bridge, "Narrate").fire("click");
  assert.match(speaking.text, /Place a light loop/i);
  finishVoice();
  assert.equal(speaking, null, "A new variant plays once by default");
  assert.equal(spoken.length, 2);

  findText(bridge, "Standard").fire("click");
  assert.equal(speaking, null, "Returning to a clip restores its setting without starting speech");
  assert.equal(repeat.getAttribute("aria-pressed"), "true");
  fixture.enlarge.fire("click");
  await finishLoading();
  const enlargedRepeat = findText(fixture.dialog, "Repeat");
  assert.equal(enlargedRepeat.getAttribute("aria-pressed"), "true");
  enlargedRepeat.fire("click");
  assert.equal(repeat.getAttribute("aria-pressed"), "false");
  enlargedRepeat.fire("click");
  findText(fixture.dialog, "Close").fire("click");
  assert.equal(repeat.getAttribute("aria-pressed"), "true");

  findText(bridge, "Narrate").fire("click");
  finishVoice();
  const repeatedVoice = speaking;
  assert.match(repeatedVoice.text, /Lie on your back/i);
  findText(pushUp, "Narrate").fire("click");
  assert.deepEqual(canceled, [originalVoice, repeatedVoice]);
  assert.match(speaking.text, /Plant both palms/i);
  repeatedVoice.onend();
  assert.equal(spoken.length, 5, "A canceled repeating cue cannot queue speech");
  assert.match(speaking.text, /Plant both palms/i);
  finishVoice();
  assert.equal(speaking, null);
});

test("matched demos use the same accessible camera controls in both renderers", async () => {
  for (const [id, name, label] of [
    ["arms-down-dead-bug", "Arms-down dead bug", "Overhead"],
    ["glute-bridge", "Glute bridge", "Overhead"],
    ["glute-bridge-band", "Glute bridge with band", "Overhead"],
    ["short-curl-up", "Short curl-up", "Overhead"],
    ["supine-heel-slide", "Lying alternating heel slide", "Overhead"],
    ["supine-march", "Lying alternating march", "Overhead"],
    ["shallow-wall-push-up", "Shallow wall push-up", "Rear"]
  ]) {
    const demo = app({ id, demo: true, name });
    demo.show(true);
    const inlineCamera = findText(demo.demo, label);
    assert.equal(inlineCamera.getAttribute("aria-label"), `${label} view`);
    inlineCamera.fire("click");
    assert.equal(demo.standard[0].view, "front");

    demo.enlarge.fire("click");
    await finishLoading();
    const camera = findText(demo.dialog, label);
    assert.equal(camera.getAttribute("aria-label"), `${label} view`);
    assert.equal(camera.getAttribute("aria-pressed"), "true");
    assert.equal(demo.detailed[0].view, "front");

    findText(demo.dialog, "Standard 3D").fire("click");
    assert.equal(camera.textContent, label);
    assert.equal(camera.getAttribute("aria-label"), `${label} view`);
    assert.equal(camera.getAttribute("aria-pressed"), "true");
    assert.equal(demo.standard[1].view, "front");
  }
});

test("inline 3D scrubbing pauses and preserves pace, pose and camera after leaving view", async () => {
  const demo = app(squat);
  demo.show(true);
  assert.equal(demo.timeline.hidden, true);
  assert.equal(demo.halfSpeed.hidden, true);
  assert.equal(demo.detailed.length, 0);

  demo.playback.fire("click");
  await finishLoading();
  const original = demo.detailed[0];
  assert.equal(demo.timeline.hidden, false);
  assert.equal(demo.halfSpeed.hidden, false);
  assert.equal(original.playing, true);
  original.advance(1);
  assert.equal(demo.slider.value, "25");

  demo.halfSpeed.fire("click");
  demo.slider.value = "75";
  demo.slider.fire("input");
  demo.front.fire("click");
  assert.equal(original.playing, false);
  assert.equal(original.seconds, 3);
  assert.equal(original.speed, 0.5);
  assert.equal(demo.slider.getAttribute("aria-valuetext"), "3.0 of 4.0 seconds");

  demo.show(false);
  assert.equal(original.disposed, true);
  assert.equal(demo.timeline.hidden, true);
  assert.equal(demo.halfSpeed.hidden, true);
  demo.show(true);
  await finishLoading();
  const reopened = demo.detailed[1];
  assert.equal(reopened.playing, false);
  assert.equal(reopened.seconds, 3);
  assert.equal(reopened.speed, 0.5);
  assert.equal(reopened.view, "front");
  assert.equal(demo.timeline.hidden, false);
  assert.equal(demo.slider.value, "75");
  assert.equal(demo.halfSpeed.getAttribute("aria-pressed"), "true");
});

test("a partly clipped inline 3D model pauses without recreating its viewer", async () => {
  const demo = app(squat);
  demo.show(true, .06);
  demo.playback.fire("click");
  await finishLoading();
  assert.equal(demo.detailed.length, 0, "A new model still waits for the playback threshold");

  demo.show(true, .28);
  await finishLoading();
  const model = demo.detailed[0];
  model.advance(1.7);
  demo.front.fire("click");
  demo.halfSpeed.fire("click");
  assert.equal(model.playing, true);

  demo.show(true, .06);
  assert.equal(model.playing, false);
  assert.equal(model.disposed, false);
  demo.show(true, .28);
  await finishLoading();
  assert.equal(demo.detailed.length, 1);
  assert.equal(model.playing, true);
  assert.equal(model.seconds, 1.7);
  assert.equal(model.view, "front");
  assert.equal(model.speed, .5);

  demo.show(true, .06);
  demo.setDocumentHidden(true);
  assert.equal(model.disposed, true, "Backgrounding releases even a paused viewer");
  demo.setDocumentHidden(false);
  await finishLoading();
  assert.equal(demo.detailed.length, 1, "Foreground restores only when the picture reaches the playback threshold");

  demo.show(true, .28);
  await finishLoading();
  const replacement = demo.detailed[1];
  demo.show(true, .06);
  demo.enlarge.fire("click");
  await finishLoading();
  assert.equal(replacement.disposed, true, "An enlarged viewer releases the paused inline context first");
  assert.equal(demo.detailed.length, 3);
  assert.equal(demo.detailed[2].view, "front");
});

test("inline 3D context fallback can retry at the selected paused position", async () => {
  const demo = app(squat);
  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  demo.slider.value = "50";
  demo.slider.fire("input");
  demo.detailed[0].loseContext();
  await finishLoading();
  assert.equal(demo.playback.textContent, "Retry 3D");
  assert.equal(demo.timeline.hidden, true);
  assert.equal(demo.detailed.length, 1);

  demo.playback.fire("click");
  await finishLoading();
  assert.equal(demo.detailed[1].playing, false);
  assert.equal(demo.detailed[1].seconds, 2);
  assert.equal(demo.slider.value, "50");
});

test("standard inline demos keep their existing controls and reuse their viewer", () => {
  const demo = app({ id: "floor-push-up", demo: true, name: "Floor push-up" });
  demo.show(true);
  assert.equal(demo.slider, undefined);
  assert.equal(demo.halfSpeed, undefined);
  assert.equal(demo.standard[0].playing, true);
  demo.playback.fire("click");
  assert.equal(demo.standard[0].playing, false);
  demo.show(false);
  demo.show(true);
  assert.equal(demo.standard.length, 1);
  assert.equal(demo.standard[0].playing, false);
  assert.equal(demo.standard[0].disposed, false);
});

const findText = (element, text) => element.find((child) => child.textContent === text);

test("enlarged demos pause when the media is clipped and preserve play intent and position", async () => {
  const demo = app({ id: "floor-push-up", demo: true, name: "Floor push-up" });
  demo.enlarge.fire("click");
  const firstObserver = demo.observers.at(-1);
  const standard = demo.standard[0];
  const [standardCanvas, standardImage] = firstObserver.targets;
  assert.equal(standardCanvas.tagName, "canvas");
  assert.equal(standardImage.tagName, "img");
  assert.equal(firstObserver.targets.size, 2, "Only actual media is observed");
  standard.advance(1.7);
  firstObserver.report(standardCanvas, 0.06);
  assert.equal(standard.playing, false);
  assert.equal(standard.disposed, false);
  assert.ok(findText(demo.dialog, "Pause"));
  firstObserver.report(standardCanvas, 0.1);
  assert.equal(standard.playing, true);
  assert.equal(standard.seconds, 1.7);

  firstObserver.report(standardCanvas, 0);
  await finishLoading();
  const detailedObserver = demo.observers.at(-1);
  const [, , detailedCanvas] = detailedObserver.targets;
  const detailed = demo.detailed[0];
  assert.equal(firstObserver.disconnected, true);
  assert.equal(detailed.playing, false, "Do not start a replacement renderer on an offscreen stage");
  assert.equal(detailed.seconds, 1.7);
  firstObserver.report(standardCanvas, 1);
  assert.equal(detailed.playing, false, "Ignore a delayed report for the Standard renderer");
  detailedObserver.report(detailedCanvas, 0.24);
  assert.equal(detailed.playing, true);
  assert.equal(detailed.seconds, 1.7);
  detailedObserver.report(detailedCanvas, 0);
  findText(demo.dialog, "Pause").fire("click");
  detailedObserver.report(detailedCanvas, 0.24);
  assert.equal(detailed.playing, false, "Returning to view does not undo an explicit pause");
  findText(demo.dialog, "Play").fire("click");
  demo.setDocumentHidden(true);
  assert.equal(detailed.playing, false);
  demo.setDocumentHidden(false);
  assert.equal(detailed.playing, true);
  findText(demo.dialog, "Close").fire("click");
  assert.equal(demo.dialog, undefined);
  assert.equal(detailedObserver.disconnected, true);
  assert.equal(detailed.disposed, true);
  assert.equal(standard.disposed, true);
  assert.equal(demo.observers.length, 3, "Closing may not create another observer during Standard fallback");
  detailedObserver.report(detailedCanvas, 0);
  assert.equal(detailed.disposed, true, "Ignore reports queued before cleanup");
});

for (const [id, name, specialty, initialView] of [
  ["low-band-row", "Short-range low band row", "Three-quarter", "extra"],
  ["knee-warmup-slide", "Right heel slide", "Overhead", "side"],
  ["quad-set", "Right quad hold", "Overhead", "side"],
  ["shoulder-blade-set", "Shoulder blade set", "Rear", "extra"],
  ["shoulder-internal-rotation-hold", "Right shoulder inward press", "Three-quarter", "front"]
]) {
  test(`${name} preserves the standard loop and adds three angles in detailed playback`, async () => {
    const demo = app({ id, demo: true, name }, { supportExtraView: true });
    demo.show(true);
    assert.equal(demo.standard[0].playing, true);
    const sharedExtra = initialView === "extra";
    if (sharedExtra) {
      assert.equal(findText(demo.demo, specialty).getAttribute("aria-pressed"), "true");
      assert.equal(findText(demo.demo, "Front").hidden, false);
      assert.equal(findText(demo.demo, "Side").hidden, false);
    } else assert.equal(findText(demo.demo, specialty), undefined);
    demo.enlarge.fire("click");
    await finishLoading();
    const model = demo.detailed[0];
    const extra = findText(demo.dialog, specialty);
    assert.equal(extra.hidden, false);
    assert.equal(model.view, initialView);
    model.advance(1.5);

    for (const [label, view] of [["Front", "front"], ["Side", "side"], [specialty, "extra"]]) {
      const camera = findText(demo.dialog, label);
      camera.fire("click");
      assert.equal(camera.getAttribute("aria-pressed"), "true");
      assert.equal(model.view, view);
      assert.equal(model.seconds, 1.5);
      assert.equal(model.playing, true);
    }

    model.loseContext();
    assert.equal(extra.hidden, !sharedExtra);
    assert.equal(findText(demo.dialog, "Front").hidden, false);
    if (sharedExtra) {
      assert.equal(extra.getAttribute("aria-pressed"), "true");
      assert.equal(demo.standard[1].view, "extra");
    }
  });
}

test("the low band row keeps the selected camera and paused pull across both renderers", async () => {
  const phases = [
    { label: "Set up", start: 0, end: .4 },
    { label: "Pull", start: .4, end: 1.9 },
    { label: "End of pull", start: 1.9, end: 2.3 },
    { label: "Return", start: 2.3, end: 3.6 },
    { label: "Reset", start: 3.6, end: 4 }
  ];
  const demo = app({ id: "low-band-row", demo: true, name: "Short-range low band row" }, {
    standardPhases: phases, phases, supportExtraView: true
  });
  demo.show(true);
  const inline = demo.standard[0];
  const inlineExtra = findText(demo.demo, "Three-quarter");
  assert.match(inlineExtra.getAttribute("aria-description"), /both hands.*fixed band anchor/i);
  assert.equal(inline.view, "extra");
  inline.advance(1.15);
  findText(demo.demo, "Pause").fire("click");
  demo.enlarge.fire("click");
  await finishLoading();
  const dialog = demo.dialog;
  assert.equal(demo.detailed[0].view, "extra");
  assert.equal(demo.detailed[0].seconds, 1.15);
  assert.equal(demo.detailed[0].playing, false);

  findText(dialog, "Standard 3D").fire("click");
  const enlarged = demo.standard[1];
  assert.equal(enlarged.view, "extra");
  assert.equal(enlarged.seconds, 1.15);
  assert.equal(enlarged.playing, false);
  findText(dialog, "Side").fire("click");
  assert.equal(enlarged.seconds, 1.15);
  const side = findText(dialog, "Side");
  assert.equal(side.getAttribute("aria-pressed"), "true");
  findText(dialog, "Detailed 3D").fire("click");
  await finishLoading();
  assert.equal(demo.detailed[1].view, "side");
  assert.equal(demo.detailed[1].seconds, 1.15);
  findText(dialog, "Close").fire("click");
  assert.equal(inline.view, "side");
  assert.equal(inline.seconds, 1.15);
  assert.equal(inline.playing, false);
});

test("the shoulder blade view stays named and selected across standard and detailed rendering", async () => {
  const exercise = { id: "shoulder-blade-set", demo: true, name: "Shoulder blade set" };
  for (const supportExtraView of [true, false]) {
    const demo = app(exercise, { supportExtraView });
    demo.show(true);
    assert.equal(demo.standard[0].view, "extra");
    findText(demo.demo, "Front").fire("click");
    assert.equal(demo.standard[0].view, "front");
    demo.enlarge.fire("click");
    await finishLoading();
    assert.equal(demo.detailed[0].view, "front");
    const dialog = demo.dialog;
    const rear = findText(dialog, "Rear");
    const front = findText(dialog, "Front");
    assert.equal(rear.hidden, !supportExtraView);
    assert.equal(front.getAttribute("aria-pressed"), "true");
    findText(dialog, "Standard 3D").fire("click");
    assert.equal(demo.standard[1].view, "front");
    rear.fire("click");
    assert.equal(demo.standard[1].view, "extra");
    findText(dialog, "Detailed 3D").fire("click");
    await finishLoading();
    assert.equal(demo.detailed[1].view, supportExtraView ? "extra" : "front");
    assert.equal(rear.hidden, !supportExtraView);
    assert.equal((supportExtraView ? rear : front).getAttribute("aria-pressed"), "true");
    findText(dialog, "Close").fire("click");
    assert.equal(demo.standard[0].view, "extra");
  }
});

test("the kneeling band pulldown starts at the front and offers both additional camera views", async () => {
  const id = "fitnesslog-kneeling-band-lat-pulldown";
  const demo = app({ id, catalogDemo: id, name: "Kneeling Band Lat Pulldown" }, { supportExtraView: true });
  demo.enlarge.fire("click");
  await finishLoading();

  const model = demo.detailed[0];
  assert.equal(model.view, "front");
  findText(demo.dialog, "Side").fire("click");
  assert.equal(model.view, "side");
  const extra = findText(demo.dialog, "Three-quarter");
  assert.equal(extra.hidden, false);
  extra.fire("click");
  assert.equal(model.view, "extra");
});

test("the low-platform step-up starts at the front and offers side and three-quarter views when enlarged", async () => {
  const id = "fitnesslog-low-platform-step-up";
  const demo = app({ id, catalogDemo: id, name: "Low Platform Step-Up" }, { supportExtraView: true });
  demo.enlarge.fire("click");
  await finishLoading();

  const model = demo.detailed[0];
  assert.equal(model.view, "front");
  findText(demo.dialog, "Side").fire("click");
  assert.equal(model.view, "side");
  const extra = findText(demo.dialog, "Three-quarter");
  assert.equal(extra.hidden, false);
  extra.fire("click");
  assert.equal(model.view, "extra");
});

for (const [id, name, formCue] of [
  ["oedb-1772", "Reverse Crunch", /pelvis.*ribs/i],
  ["oedb-2510", "Hollow Body Hold", /lower back.*(?:mat|floor)/i],
  ["oedb-2505", "Dead Bug", /right arm[^.]*left leg/i]
]) {
  test(`${name} describes the overhead angle from its inline Front control`, async () => {
    const demo = app({ id, name }, {
      supportExtraView: true, includeNarration: true, resolveCatalogDemo: true
    });
    demo.show(true);
    demo.playback.fire("click");
    await finishLoading();

    const model = demo.detailed[0];
    const front = findText(demo.demo, "Front");
    assert.equal(model.view, "side");
    assert.equal(model.playing, true);
    assert.match(front.getAttribute("aria-description") ?? "", /overhead|from above/i);
    assert.equal(findText(demo.demo, "Three-quarter"), undefined);

    model.advance(1.5);
    front.fire("click");
    assert.equal(model.view, "front");
    assert.equal(model.seconds, 1.5);
    assert.equal(model.playing, true);

    const transcript = demo.demo.find((element) => element.className === "demo-transcript");
    assert.equal(transcript.hidden, false);
    assert.match(transcript.find((element) => element.tagName === "p").textContent, formCue);
  });
}

test("the floor lying leg raise resolves exactly and keeps the side camera as its starting view", async () => {
  const floorId = "oedb-376";
  const benchId = "oedb-377";
  const { exercises } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  const floor = exercises.find(({ id }) => id === floorId);
  const bench = exercises.find(({ id }) => id === benchId);
  assert.equal(floor.name, bench.name);
  assert.deepEqual(floor.equipment, ["bodyweight", "mat"]);
  assert.deepEqual(bench.equipment, ["bodyweight", "flat_bench"]);
  assert.equal(floor.tracking_type, "bodyweight_reps");
  assert.equal(floor.laterality, "bilateral");

  const demo = app(floor, { resolveCatalogDemo: true, includeNarration: true, supportExtraView: true });
  assert.equal(demo.catalogDemoId(floorId), floorId);
  assert.notEqual(demo.catalogDemoId(benchId), floorId);
  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();

  const model = demo.detailed[0];
  const footEnd = findText(demo.demo, "Foot end");
  assert.equal(model.view, "side");
  assert.equal(model.playing, true);
  assert.match(footEnd.getAttribute("aria-description"), /both legs.*together/i);
  footEnd.fire("click");
  assert.equal(model.view, "front");
  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.match(transcript.find((element) => element.tagName === "p").textContent, /stop before your lower back arches/i);
});

test("the forward and reverse lunges keep their own detailed demos and directions", async () => {
  const forwardId = "fitnesslog-alternating-forward-lunge";
  const reverseId = "oedb-1102";
  const { exercises } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  const forward = exercises.find(({ id }) => id === forwardId);
  assert.equal(forward.tracking_type, "bodyweight_reps");
  assert.equal(forward.load_mode, "bodyweight");
  assert.equal(forward.laterality, "alternating");

  const demo = app(forward, { resolveCatalogDemo: true, includeNarration: true, supportExtraView: true });
  assert.equal(demo.catalogDemoId(forwardId), forwardId);
  assert.equal(demo.catalogDemoId(reverseId), reverseId);
  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();

  const model = demo.detailed[0];
  assert.equal(model.view, "side");
  assert.equal(model.playing, true);
  assert.match(demo.front.getAttribute("aria-description"), /lead knee tracking/i);
  demo.front.fire("click");
  assert.equal(model.view, "front");
  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.match(transcript.find((element) => element.tagName === "p").textContent,
               /step forward with your right foot.*stepping forward with your left foot/i);
});

test("the scheduled reverse lunge shows both foot contacts at the same paused phase across its cameras", async () => {
  const id = "oedb-1102";
  const demo = app({ id, name: "Alternating Reverse Lunges" }, {
    planned: {
      date: "2026-03-06", day: "friday",
      routine: { id: "legs", name: "Legs", exercises: [{ exerciseId: id, sets: 2, reps: 6 }] }
    },
    includeNarration: true,
    supportExtraView: true,
    detailedDuration: 10,
    phases: [{ label: "Bottom · Right", start: 2.2 }, { label: "Bottom · Left", start: 7.2 }]
  });
  assert.equal(demo.exercise.dose, "2 × 6");
  assert.equal(demo.catalogDemoId("oedb-999"), id);
  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  assert.equal(demo.detailed[0].view, "side");
  assert.match(findText(demo.demo, "Side").getAttribute("aria-description"), /planted front heel.*rear forefoot/i);
  assert.match(findText(demo.demo, "Front").getAttribute("aria-description"), /lead knee tracking/i);

  demo.enlarge.fire("click");
  await finishLoading();
  const dialog = demo.dialog;
  const model = demo.detailed[1];
  assert.equal(model.view, "side");
  const phase = dialog.find((child) => child.tagName === "select");
  const diagonal = findText(dialog, "Three-quarter");
  assert.equal(diagonal.hidden, false);
  assert.match(diagonal.getAttribute("aria-description"), /both foot contacts.*two knees/i);
  for (const [phaseIndex, seconds] of [["0", 2.2], ["1", 7.2]]) {
    phase.value = phaseIndex;
    phase.fire("change");
    const position = model.seconds;
    assert.ok(Math.abs(position - seconds) < 1e-8);
    for (const [label, view] of [["Three-quarter", "extra"], ["Front", "front"], ["Side", "side"]]) {
      const camera = findText(dialog, label);
      camera.fire("click");
      assert.equal(camera.getAttribute("aria-pressed"), "true");
      assert.equal(model.view, view);
      assert.equal(model.seconds, position);
      assert.equal(model.playing, false);
    }
  }
});

test("keeps the archived kneeling ab wheel demo and its historical logging", async () => {
  const canonicalId = "oedb-1573";
  const counterpartId = "workoutdb-ab-wheel-kneeling-rollout-2e993470ef";
  const wallId = "fitnesslog-kneeling-wall-stop-ab-wheel-rollout";
  const { exercises, redirects, retired, retired_tracking: retiredTracking } =
    JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  assert.equal(exercises.find((exercise) => exercise.id === canonicalId)?.tracking_type, "bodyweight_reps");
  assert.ok(!exercises.some((exercise) => exercise.id === counterpartId));
  assert.equal(redirects[counterpartId], undefined);
  assert.equal(retired[counterpartId], "Kneeling Ab Rollout");
  assert.deepEqual(retiredTracking[counterpartId], { tracking_type: "bodyweight_reps", load_mode: "bodyweight" });
  assert.equal(redirects["workoutdb-ab-wheel-wall-rollout-723fdb116f"], wallId);

  const demo = app({ id: counterpartId, name: retired[counterpartId] }, {
    resolveCatalogDemo: true, includeNarration: true
  });
  assert.equal(demo.catalogDemoId(canonicalId), canonicalId);
  assert.equal(demo.catalogDemoId(counterpartId), canonicalId);
  for (const id of [
    "workoutdb-ab-wheel-wall-rollout-723fdb116f",
    wallId,
    "workoutdb-ab-wheel-standing-rollout-9696bd5892",
    "fitnesslog-standing-ab-wheel-full-rollout",
    "workoutdb-ab-wheel-oblique-rollout-4d39806a51",
    "fitnesslog-kneeling-diagonal-ab-wheel-rollout",
    "workoutdb-ab-wheel-single-arm-rollout-6ee86ed85c"
  ]) {
    assert.notEqual(demo.catalogDemoId(id), canonicalId, id);
  }

  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  const model = demo.detailed[0];
  assert.equal(model.clip, canonicalId);
  assert.equal(model.view, "side");
  assert.equal(model.playing, true);
  assert.equal(demo.enlarge.getAttribute("aria-label"), "Enlarge Kneeling Ab Rollout animation");
  demo.front.fire("click");
  assert.equal(model.view, "front");

  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.equal(transcript.hidden, false);
  assert.match(transcript.find((element) => element.tagName === "p").textContent, /wheel/i);
});

test("Chin-Up aliases lead to the underhand demo while Pull-Up keeps its own clip", async () => {
  const chinUpId = "oedb-152";
  const pullUpId = "oedb-475";
  const { redirects } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  for (const id of ["oedb-154", "oedb-1292", "openbody-pull-up-supinated-f914a1c778"]) {
    assert.equal(redirects[id], chinUpId, id);
  }
  assert.equal(redirects[pullUpId], undefined);

  const demo = app({ id: redirects["oedb-154"], name: "Chin-Up (Underhand)" }, {
    resolveCatalogDemo: true, includeNarration: true
  });
  assert.equal(demo.catalogDemoId(chinUpId), chinUpId);
  assert.equal(demo.catalogDemoId(pullUpId), pullUpId);

  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  const model = demo.detailed[0];
  assert.equal(model.clip, chinUpId);
  assert.equal(model.view, "side");
  assert.equal(model.playing, true);
  demo.front.fire("click");
  assert.equal(model.view, "front");

  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.equal(transcript.hidden, false);
  assert.match(transcript.find((element) => element.tagName === "p").textContent,
               /palms[^.]*(?:fac(?:e|ing)|towards?)\s+you/i);
});

test("Cycling shows the seated bicycle demo on the distance-and-duration catalog entry", async () => {
  const id = "oedb-177";
  const { exercises, redirects } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  assert.equal(redirects["openbody-cycling"], id);
  const exercise = exercises.find((candidate) => candidate.id === id);
  assert.equal(exercise.tracking_type, "distance_time");
  assert.deepEqual(exercise.equipment, ["bicycle"]);
  const demo = app({ id: redirects["openbody-cycling"], name: exercise.name }, {
    resolveCatalogDemo: true, includeNarration: true
  });
  assert.equal(demo.catalogDemoId(id), id);
  assert.equal(demo.catalogDemoId("cycling"), null);

  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  const model = demo.detailed[0];
  assert.equal(model.clip, id);
  assert.equal(model.view, "side");
  assert.equal(model.playing, true);
  demo.front.fire("click");
  assert.equal(model.view, "front");

  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.equal(transcript.hidden, false);
  assert.match(transcript.find((element) => element.tagName === "p").textContent, /bend[^.]*knee[^.]*bottom/i);
});

test("Conventional Deadlift uses a floor-lift demo separate from the Romanian Deadlift", async () => {
  const id = "oedb-184";
  const { exercises, redirects } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  for (const previousId of ["openbody-deadlift-barbell-conventiona-c4777334e8", "openactivity-lib-1774910700271-4ovl5u"]) {
    assert.equal(redirects[previousId], id, previousId);
  }
  const exercise = exercises.find((candidate) => candidate.id === id);
  assert.equal(exercise.tracking_type, "weight_reps");
  assert.deepEqual(exercise.equipment, ["barbell"]);
  const demo = app({ id, name: exercise.name }, { resolveCatalogDemo: true, includeNarration: true });
  assert.equal(demo.catalogDemoId(id), id);
  assert.equal(demo.catalogDemoId("oedb-1700"), "oedb-1700");
  assert.notEqual(demo.catalogDemoId("oedb-630"), id);

  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  const model = demo.detailed[0];
  assert.equal(model.clip, id);
  assert.equal(model.view, "side");
  assert.equal(model.playing, true);

  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.equal(transcript.hidden, false);
  assert.match(transcript.find((element) => element.tagName === "p").textContent, /bar on the floor.+overhand/i);
});

test("Kettlebell Swing uses the narrated chest-height demo only on its catalog entry", async () => {
  const id = "oedb-960";
  const { exercises, redirects } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  assert.equal(redirects["openbody-kettlebell-swing"], id);
  const exercise = exercises.find((candidate) => candidate.id === id);
  assert.equal(exercise.tracking_type, "weight_reps");
  assert.deepEqual(exercise.equipment, ["kettlebell"]);
  const demo = app({ id: redirects["openbody-kettlebell-swing"], name: exercise.name }, {
    resolveCatalogDemo: true, includeNarration: true
  });
  assert.equal(demo.catalogDemoId(id), id);
  for (const variant of ["oedb-9", "oedb-331", "openbody-kettlebell-swing-vertical-6561ba762f",
    "fitnesslog-kettlebell-hand-to-hand-swing"]) {
    assert.notEqual(demo.catalogDemoId(variant), id, variant);
  }

  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  const model = demo.detailed[0];
  assert.equal(model.clip, id);
  assert.equal(model.view, "side");
  assert.equal(model.playing, true);

  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.equal(transcript.hidden, false);
  assert.match(transcript.find((element) => element.tagName === "p").textContent, /drive through your hips[^.]*chest height/i);
});

test("Overhead Press uses the narrated standing barbell demo on its exact catalog entry", async () => {
  const id = "oedb-687";
  const { exercises, redirects } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  const redirected = redirects["openbody-overhead-press-barbell-ffab0acb54"];
  assert.equal(redirected, id);
  const exercise = exercises.find((candidate) => candidate.id === id);
  assert.equal(exercise.tracking_type, "weight_reps");
  assert.deepEqual(exercise.equipment, ["barbell", "squat_rack"]);
  const demo = app({ id: redirected, name: exercise.name }, { resolveCatalogDemo: true, includeNarration: true });
  assert.equal(demo.catalogDemoId(id), id);

  const variants = ["oedb-1440", "oedb-1445", "openbody-push-press-barbell-behind-ne-f1ec1682e7",
    "openbody-overhead-press-barbell-seate-66a7626beb"];
  for (const variant of variants) {
    assert.ok(exercises.some((candidate) => candidate.id === variant), variant);
    assert.notEqual(demo.catalogDemoId(variant), id, variant);
  }

  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  const model = demo.detailed[0];
  assert.equal(model.clip, id);
  assert.equal(model.view, "side");
  assert.equal(model.playing, true);

  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.equal(transcript.hidden, false);
  assert.match(transcript.find((element) => element.tagName === "p").textContent,
    /hips and knees still.*chin back.*clears your forehead/i);
});

test("Hanging Knee Raise uses its own bodyweight demo and narrates the pelvic curl", async () => {
  const id = "oedb-978";
  const { exercises } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  const exercise = exercises.find((candidate) => candidate.id === id);
  assert.equal(exercise.tracking_type, "bodyweight_reps");
  assert.deepEqual(exercise.equipment, ["bodyweight", "pullup_bar"]);
  const demo = app({ id, name: exercise.name }, { resolveCatalogDemo: true, includeNarration: true });
  assert.equal(demo.catalogDemoId(id), id);

  for (const variant of ["oedb-283", "fitnesslog-hanging-side-knee-raise", "openbody-hanging-leg-raise-pike-3330972d0b"]) {
    assert.ok(exercises.some((candidate) => candidate.id === variant), variant);
    assert.notEqual(demo.catalogDemoId(variant), id, variant);
  }

  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  const model = demo.detailed[0];
  assert.equal(model.clip, id);
  assert.equal(model.view, "side");
  assert.equal(model.playing, true);

  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.equal(transcript.hidden, false);
  assert.match(transcript.find((element) => element.tagName === "p").textContent,
    /both knees together.*curl your pelvis.*lower slowly/i);
});

test("Hanging Leg Raise has its own near-straight leg demo and narration", async () => {
  const { exercises } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  const exercise = exercises.find(({ id }) => id === "oedb-283");
  assert.equal(exercise.tracking_type, "bodyweight_reps");
  const demo = app(exercise, { resolveCatalogDemo: true, includeNarration: true });
  assert.equal(demo.catalogDemoId(exercise.id), exercise.id);
  assert.equal(demo.catalogDemoId("oedb-978"), "oedb-978");
  const pike = "openbody-hanging-leg-raise-pike-3330972d0b";
  assert.ok(exercises.some(({ id }) => id === pike));
  assert.notEqual(demo.catalogDemoId(pike), exercise.id);

  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  assert.equal(demo.detailed[0].clip, exercise.id);
  assert.equal(demo.detailed[0].view, "side");
  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.equal(transcript.hidden, false);
  assert.match(transcript.find((element) => element.tagName === "p").textContent,
    /knees nearly straight.*level with your hips.*lower slowly/i);
});

test("Side Lunge preserves unilateral logging and demonstrates both sides with stationary feet", async () => {
  const id = "oedb-986";
  const { exercises, redirects } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  assert.equal(redirects["oedb-987"], id);
  const exercise = exercises.find((candidate) => candidate.id === id);
  assert.equal(exercise.tracking_type, "bodyweight_reps");
  assert.equal(exercise.laterality, "unilateral");
  const demo = app(exercise, { resolveCatalogDemo: true, includeNarration: true });
  assert.equal(demo.catalogDemoId(id), id);

  for (const variant of ["oedb-1407", "oedb-1604", "fitnesslog-balance-trainer-dome-lateral-lunge",
    "fitnesslog-unloaded-one-slider-lateral-lunge"]) {
    assert.ok(exercises.some((candidate) => candidate.id === variant), variant);
    assert.notEqual(demo.catalogDemoId(variant), id, variant);
  }

  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  const model = demo.detailed[0];
  assert.equal(model.clip, id);
  assert.equal(model.view, "front");
  assert.equal(model.playing, true);

  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.equal(transcript.hidden, false);
  assert.match(transcript.find((element) => element.tagName === "p").textContent,
    /both heels.*feet planted.*left knee.*right leg stays nearly straight.*stand tall at center/i);
});

test("Hip Thrust shows the loaded bench variation and narrates pad placement and alignment", async () => {
  const id = "oedb-294";
  const { exercises, redirects } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  assert.equal(redirects["openbody-hip-thrust-barbell-8c7f455405"], id);
  const exercise = exercises.find((candidate) => candidate.id === id);
  assert.equal(exercise.tracking_type, "weight_reps");
  assert.deepEqual(exercise.equipment, ["barbell", "flat_bench"]);
  assert.equal(exercise.laterality, "bilateral");
  const demo = app(exercise, { resolveCatalogDemo: true, includeNarration: true });
  assert.equal(demo.catalogDemoId(id), id);

  for (const variant of ["openbody-glute-bridge-barbell-dc379f4630", "oedb-1642", "oedb-265", "oedb-1740"]) {
    assert.ok(exercises.some((candidate) => candidate.id === variant), variant);
    assert.notEqual(demo.catalogDemoId(variant), id, variant);
  }

  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  const model = demo.detailed[0];
  assert.equal(model.clip, id);
  assert.equal(model.view, "side");
  assert.equal(model.playing, true);
  assert.match(findText(demo.demo, "Foot end").getAttribute("aria-description"), /feet planted/i);

  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.equal(transcript.hidden, false);
  assert.match(transcript.find((element) => element.tagName === "p").textContent,
    /padded bar across your hip crease.*shins are nearly vertical.*shoulders, hips, and knees line up/i);
});

test("Bodyweight Single-Leg Romanian Deadlift keeps its unsupported form and unilateral tracking", async () => {
  const id = "oedb-1388";
  const { exercises, redirects } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  assert.equal(redirects["openactivity-lib-1773372063530-10l80a"], id);
  const exercise = exercises.find((candidate) => candidate.id === id);
  assert.equal(exercise.tracking_type, "bodyweight_reps");
  assert.deepEqual(exercise.equipment, ["bodyweight"]);
  assert.equal(exercise.laterality, "unilateral");
  const demo = app(exercise, { resolveCatalogDemo: true, includeNarration: true });
  assert.equal(demo.catalogDemoId(id), id);

  for (const variant of ["oedb-1736", "oedb-1688", "oedb-1652", "fitnesslog-single-leg-landmine-rdl"]) {
    assert.ok(exercises.some((candidate) => candidate.id === variant), variant);
    assert.notEqual(demo.catalogDemoId(variant), id, variant);
  }

  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  const model = demo.detailed[0];
  assert.equal(model.clip, id);
  assert.equal(model.view, "side");
  assert.equal(model.playing, true);
  assert.match(demo.front.getAttribute("aria-description"), /standing knee.*hips staying level/i);

  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.equal(transcript.hidden, false);
  assert.match(transcript.find((element) => element.tagName === "p").textContent,
    /right foot.*small bend.*left leg reaches behind.*repeat on the other side/i);
});

test("High-Bar Back Squat uses its own weight-and-reps demo with high bar placement", async () => {
  const id = "openbody-squat-barbell-high-bar-45849dfcd0";
  const { exercises, redirects } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  const exercise = exercises.find((candidate) => candidate.id === id);
  assert.equal(exercise.tracking_type, "weight_reps");
  assert.deepEqual(exercise.equipment, ["barbell"]);
  assert.equal(exercise.laterality, "bilateral");
  const demo = app(exercise, { resolveCatalogDemo: true, includeNarration: true });
  assert.equal(demo.catalogDemoId(id), id);

  for (const variant of ["oedb-615", "oedb-1801", "oedb-1437", "oedb-1747", "oedb-1312"]) {
    assert.ok(exercises.some((candidate) => candidate.id === variant), variant);
    assert.notEqual(redirects[variant], id, variant);
    assert.notEqual(demo.catalogDemoId(variant), id, variant);
  }

  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  const model = demo.detailed[0];
  assert.equal(model.clip, id);
  assert.equal(model.view, "side");
  assert.equal(model.playing, true);
  assert.match(demo.front.getAttribute("aria-description"), /knees following the toes/i);

  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.equal(transcript.hidden, false);
  assert.match(transcript.find((element) => element.tagName === "p").textContent,
    /already resting across your upper traps.*both hands.*knees follow your toes.*close to parallel/i);
});

test("Mountain Climbers uses the narrated hovering-foot demo and retains timed alternating tracking", async () => {
  const id = "openbody-mountain-climber";
  const { exercises, redirects } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  assert.equal(redirects["oedb-996"], id);
  const exercise = exercises.find((candidate) => candidate.id === id);
  assert.equal(exercise.tracking_type, "time");
  assert.deepEqual(exercise.equipment, ["bodyweight", "mat"]);
  assert.equal(exercise.laterality, "alternating");
  const demo = app(exercise, { resolveCatalogDemo: true, includeNarration: true });
  assert.equal(demo.catalogDemoId(id), id);

  for (const variant of ["fitnesslog-feet-on-box-mountain-climber", "fitnesslog-feet-on-sliders-mountain-climber",
    "fitnesslog-feet-suspended-mountain-climber", "fitnesslog-medicine-ball-mountain-climber",
    "fitnesslog-balance-trainer-platform-climber"]) {
    assert.ok(exercises.some((candidate) => candidate.id === variant), variant);
    assert.notEqual(demo.catalogDemoId(variant), id, variant);
  }

  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  const model = demo.detailed[0];
  assert.equal(model.clip, id);
  assert.equal(model.view, "side");
  assert.equal(model.playing, true);
  assert.match(demo.front.getAttribute("aria-description"), /elevated front view.*planted palms/i);

  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.equal(transcript.hidden, false);
  assert.match(transcript.find((element) => element.tagName === "p").textContent,
    /palms flat under your shoulders.*foot hover.*hips steady.*straight plank/i);
});

test("Dips uses the bodyweight demo on fixed parallel bars", async () => {
  const id = "oedb-194";
  const { exercises, redirects } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  assert.equal(redirects["openactivity-lib-1788127159372-46axs4"], id);
  const exercise = exercises.find((candidate) => candidate.id === id);
  assert.equal(exercise.tracking_type, "bodyweight_reps");
  assert.deepEqual(exercise.equipment, ["bodyweight", "dip_bars"]);
  assert.equal(exercise.laterality, "bilateral");
  const demo = app(exercise, { resolveCatalogDemo: true, includeNarration: true });
  assert.equal(demo.catalogDemoId(id), id);

  for (const variant of ["oedb-501", "oedb-1372", "fitnesslog-front-support-straight-bar-dip", "openbody-dip-bench-9392505bc0"]) {
    assert.ok(exercises.some((candidate) => candidate.id === variant), variant);
    assert.notEqual(demo.catalogDemoId(variant), id, variant);
  }

  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  const model = demo.detailed[0];
  assert.equal(model.clip, id);
  assert.equal(model.view, "side");
  assert.equal(model.playing, true);
  assert.match(demo.front.getAttribute("aria-description"), /both hands.*parallel bars.*feet clear/i);

  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.equal(transcript.hidden, false);
  assert.match(transcript.find((element) => element.tagName === "p").textContent,
    /parallel bars.*straight arms.*feet off the floor.*elbows back.*elbow height.*straight-arm support/i);
});

test("Skipping - Standard uses the timed two-foot demo on the exact catalog entry", async () => {
  const id = "oedb-595";
  const { exercises, redirects } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  assert.equal(redirects["oedb-993"], id);
  const exercise = exercises.find((candidate) => candidate.id === id);
  assert.equal(exercise.tracking_type, "time");
  assert.deepEqual(exercise.equipment, ["jump_rope"]);
  assert.equal(exercise.laterality, "bilateral");
  const demo = app(exercise, { resolveCatalogDemo: true, includeNarration: true });
  assert.equal(demo.catalogDemoId(id), id);

  const generic = exercises.find((candidate) => candidate.id === "openbody-jump-rope");
  assert.equal(generic.tracking_type, "distance_time");
  for (const variant of [generic.id, "fitnesslog-backward-turn-jump-rope",
    "fitnesslog-jump-rope-boxer-weight-shift", "fitnesslog-jump-rope-high-knees"]) {
    assert.ok(exercises.some((candidate) => candidate.id === variant), variant);
    assert.notEqual(demo.catalogDemoId(variant), id, variant);
  }

  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  const model = demo.detailed[0];
  assert.equal(model.clip, id);
  assert.equal(model.view, "side");
  assert.equal(model.playing, true);
  assert.match(demo.front.getAttribute("aria-description"), /both feet taking off and landing together/i);

  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.equal(transcript.hidden, false);
  assert.match(transcript.find((element) => element.tagName === "p").textContent,
    /rope forward.*small circles.*one low jump with both feet for each turn.*balls of both feet/i);
});

test("Floor Pike Push-Up explains the head and hand triangle in the enlarged view", async () => {
  const id = "oedb-454";
  const { exercises, redirects } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  const exercise = exercises.find((candidate) => candidate.id === id);
  assert.equal(exercise.tracking_type, "bodyweight_reps");
  assert.deepEqual(exercise.equipment, ["bodyweight"]);
  for (const previousId of ["oedb-2498", "oedb-1090", "openbody-push-up-pike-6b032c6298"]) {
    assert.equal(redirects[previousId], id, previousId);
  }
  const demo = app(exercise, { resolveCatalogDemo: true, includeNarration: true, supportExtraView: true });
  assert.equal(demo.catalogDemoId(id), id);

  for (const variant of ["fitnesslog-floor-feet-parallette-pike-press", "oedb-282", "oedb-1112"]) {
    assert.ok(exercises.some((candidate) => candidate.id === variant), variant);
    assert.notEqual(demo.catalogDemoId(variant), id, variant);
  }

  demo.show(true);
  demo.enlarge.fire("click");
  await finishLoading();
  const model = demo.detailed[0];
  assert.equal(model.view, "side");
  const extra = findText(demo.dialog, "Three-quarter");
  assert.equal(extra.hidden, false);
  assert.match(extra.getAttribute("aria-description"), /triangle formed by the head and both hands/i);
  extra.fire("click");
  assert.equal(model.view, "extra");
  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.match(transcript.find((element) => element.tagName === "p").textContent,
    /head moves forward and down.*elbows over your wrists.*head just above the floor/i);
});

test("Bent-Knee Glute Bridge March uses its own alternating demo and explains replanting before switching", async () => {
  const id = "fitnesslog-bent-knee-glute-bridge-march";
  const { exercises, redirects } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  assert.equal(redirects["workoutdb-bodyweight-glute-bridge-mar-6c966dea00"], id);
  const { progressions } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/exercise-relations.json"), "utf8"));
  assert.ok(progressions.some(([from, to]) => from === "glute-bridge" && to === id));
  assert.ok(progressions.some(([from, to]) => from === id && to === "oedb-1740"));
  const exercise = exercises.find((candidate) => candidate.id === id);
  assert.equal(exercise.tracking_type, "bodyweight_reps");
  assert.deepEqual(exercise.equipment, ["bodyweight"]);
  assert.equal(exercise.laterality, "alternating");
  const demo = app(exercise, { resolveCatalogDemo: true, includeNarration: true });
  assert.equal(demo.catalogDemoId(id), id);
  assert.equal(demo.catalogDemoId("oedb-1740"), "oedb-1740");
  assert.notEqual(demo.catalogDemoId("oedb-1906"), id);
  assert.notEqual(demo.catalogDemoId("supine-march"), id);

  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  const model = demo.detailed[0];
  assert.equal(model.clip, id);
  assert.equal(model.view, "side");
  const overhead = findText(demo.demo, "Overhead");
  assert.match(overhead.getAttribute("aria-description"), /which knee lifts.*each foot returns/i);
  overhead.fire("click");
  assert.equal(model.view, "front");

  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.equal(transcript.hidden, false);
  assert.match(transcript.find((element) => element.tagName === "p").textContent,
    /pelvis level.*one bent knee.*foot fully back down before lifting the other knee.*both feet are planted again/i);
});

test("Single-Leg Calf Raise uses the floor demo on the exact left-side catalog identity", async () => {
  const id = "oedb-1203";
  const { exercises, redirects } = JSON.parse(fs.readFileSync(path.join(__dirname, "../app/data/catalog.json"), "utf8"));
  assert.equal(redirects["oedb-1021"], id);
  const exercise = exercises.find((candidate) => candidate.id === id);
  assert.equal(exercise.tracking_type, "bodyweight_reps");
  assert.deepEqual(exercise.equipment, ["bodyweight"]);
  assert.equal(exercise.laterality, "unilateral");
  const demo = app(exercise, { resolveCatalogDemo: true, includeNarration: true });
  assert.equal(demo.catalogDemoId(id), id);
  assert.notEqual(demo.catalogDemoId("oedb-702"), id);
  assert.equal(demo.catalogDemoId("oedb-622"), "oedb-622");

  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  const model = demo.detailed[0];
  assert.equal(model.clip, id);
  assert.equal(model.view, "side");
  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.equal(transcript.hidden, false);
  assert.match(transcript.find((element) => element.tagName === "p").textContent,
    /left foot flat on the floor.*right foot clear.*standing knee nearly straight.*heel returns to the floor/i);
});

for (const [id, name, posterName, initialView = "front", frontLabel = "Front", extraLabel = "Three-quarter"] of [
  ["oedb-622", "Standing Calf Raises", "standing-machine-calf-raise"],
  ["oedb-1203", "Single-Leg Calf Raise", "single-leg-calf-raise", "side"],
  ["oedb-2494", "Band Terminal Knee Extension (TKE)", "band-terminal-knee-extension", "side"],
  ["oedb-177", "Cycling", "cycling", "side"],
  ["oedb-595", "Skipping - Standard", "standard-skipping", "side"],
  ["oedb-1740", "Single-Leg Glute Bridge", "single-leg-glute-bridge"],
  ["fitnesslog-bent-knee-glute-bridge-march", "Bent-Knee Glute Bridge March", "glute-bridge-march", "side", "Overhead"],
  ["oedb-294", "Hip Thrust", "barbell-hip-thrust", "side", "Foot end"],
  ["oedb-1215", "Reverse Snow Angel", "reverse-snow-angel"],
  ["oedb-129", "Chest Press", "machine-chest-press"],
  ["oedb-454", "Pike Push-Up", "pike-push-up", "side"],
  ["oedb-73", "Flat Barbell Bench Press", "flat-barbell-bench-press", "front", "Three-quarter", "Overhead"],
  ["oedb-371", "Leg Press", "machine-leg-press"],
  ["oedb-2495", "Seated Leg Curl Machine", "machine-leg-curl"],
  ["oedb-369", "Leg Extension", "machine-leg-extension"],
  ["oedb-1143", "Machine Back Extension", "machine-back-extension", "side"],
  ["oedb-1772", "Reverse Crunch", "reverse-crunch", "side"],
  ["oedb-2510", "Hollow Body Hold", "hollow-body-hold", "side"],
  ["oedb-2505", "Dead Bug", "dead-bug", "side"],
  ["oedb-376", "Lying Leg Raise", "lying-leg-raise", "side", "Foot end", "Overhead"],
  ["oedb-978", "Hanging Knee Raise", "hanging-knee-raise", "side"],
  ["oedb-283", "Hanging Leg Raise", "hanging-leg-raise", "side"],
  ["fitnesslog-alternating-forward-lunge", "Alternating Forward Lunge", "forward-lunge", "side"],
  ["oedb-986", "Side Lunge", "side-lunge"],
  ["oedb-1573", "Ab Wheel Rollout", "ab-wheel-rollout", "side"],
  ["oedb-152", "Chin-Up (Underhand)", "chin-up", "side"],
  ["openbody-pull-up-band-assisted-3e8addc4e3", "Band-Assisted Pull-Up", "band-assisted-pull-up"],
  ["openyoga-plank", "High Plank", "high-plank", "side"],
  ["oedb-1907", "Bodyweight Split Squat", "bodyweight-split-squat", "side"],
  ["oedb-988", "Bodyweight Bulgarian Split Squat", "bodyweight-bulgarian-split-squat", "side"],
  ["oedb-1732", "Resistance Band Face Pull", "resistance-band-face-pull", "side"],
  ["oedb-194", "Dips", "parallel-bar-dips", "side"],
  ["openbody-lat-pulldown-cable-e54b244975", "Lat Pulldown", "cable-lat-pulldown"],
  ["oedb-1194", "Cable Pallof Press", "cable-pallof-press"],
  ["oedb-348", "Dumbbell Lateral Raise", "dumbbell-lateral-raise"],
  ["openbody-squat-barbell-high-bar-45849dfcd0", "High-Bar Back Squat", "high-bar-back-squat", "side"],
  ["openbody-mountain-climber", "Mountain Climbers", "mountain-climbers", "side"],
  ["oedb-1652", "Dumbbell Romanian Deadlift", "dumbbell-romanian-deadlift"],
  ["oedb-1388", "Bodyweight Single-Leg Romanian Deadlift", "single-leg-romanian-deadlift", "side"],
  ["oedb-184", "Conventional Deadlift", "conventional-deadlift", "side"],
  ["oedb-960", "Kettlebell Swing", "kettlebell-swing", "side"],
  ["oedb-687", "Overhead Press", "barbell-overhead-press", "side"],
  ["openbody-row-dumbbell-bent-over-e48eb744f6", "Bent Over Two-Dumbbell Row", "bent-over-two-dumbbell-row"]
]) {
  test(`${name} keeps its poster on failure and restores all cameras after retry`, async () => {
    const demo = app({ id, catalogDemo: id, name }, { supportExtraView: true });
    demo.rejectNextModel();
    demo.enlarge.fire("click");
    await finishLoading();

    const poster = demo.dialog.find((child) => child.tagName === "img");
    assert.equal(poster.src, `./exercise-demos/${posterName}-still.webp`);
    assert.equal(poster.hidden, false);
    findText(demo.dialog, "Try 3D again").fire("click");
    await finishLoading();

    const model = demo.detailed[0];
    const front = findText(demo.dialog, frontLabel);
    const side = findText(demo.dialog, "Side");
    assert.equal(model.clip, id);
    assert.equal(model.view, initialView);
    assert.equal(front.getAttribute("aria-pressed"), String(initialView === "front"));
    assert.equal(side.getAttribute("aria-pressed"), String(initialView === "side"));
    model.advance(1.25);
    front.fire("click");
    assert.equal(model.view, "front");
    side.fire("click");
    assert.equal(model.view, "side");
    const extra = findText(demo.dialog, extraLabel);
    assert.equal(extra.hidden, false);
    extra.fire("click");
    assert.equal(model.view, "extra");
    assert.equal(model.seconds, 1.25);
    assert.equal(model.playing, true);
  });
}

test("enlarged catalogue joint guides preserve the paused phase and start off in a fresh dialog", async () => {
  const demo = app(squat);
  demo.show(true);
  assert.equal(findText(demo.demo, "Joint guides"), undefined);
  demo.enlarge.fire("click");
  await finishLoading();
  const dialog = demo.dialog;
  const button = findText(dialog, "Joint guides");
  const overlay = dialog.find((child) => child.getAttribute("data-joint-guides") !== null);
  const legend = dialog.find((child) => child.className?.includes("demo-joint-legend"));
  const slider = dialog.find((child) => child.type === "range");
  const model = demo.detailed[0];
  assert.equal(button.hidden, false);
  assert.equal(button.getAttribute("aria-pressed"), "false");
  assert.equal(overlay.getAttribute("aria-hidden"), "true");
  assert.equal(overlay.hidden, true);
  assert.equal(legend.hidden, true);

  slider.value = "75";
  slider.fire("input");
  button.fire("click");
  findText(dialog, "Front").fire("click");
  assert.equal(button.getAttribute("aria-pressed"), "true");
  assert.equal(overlay.hidden, false);
  assert.equal(legend.hidden, false);
  assert.equal(model.seconds, 3);
  assert.equal(model.playing, false);
  assert.equal(model.view, "front");

  model.loseContext();
  assert.equal(button.hidden, true);
  assert.equal(legend.hidden, true);
  findText(dialog, "Try 3D again").fire("click");
  await finishLoading();
  assert.equal(button.getAttribute("aria-pressed"), "true");
  assert.equal(demo.detailed[1].seconds, 3);

  findText(dialog, "Close").fire("click");
  demo.enlarge.fire("click");
  await finishLoading();
  assert.equal(findText(demo.dialog, "Joint guides").getAttribute("aria-pressed"), "false");
});

test("enlarging an authored demo loads its detailed model and can return to the standard view", async () => {
  const exercise = { id: "shoulder-internal-rotation-hold", demo: true, name: "Shoulder inward press" };
  for (const supportGuides of [true, false]) {
    const demo = app(exercise, { supportGuides });
    demo.enlarge.fire("click");
    const button = findText(demo.dialog, "Joint guides");
    const detailed = findText(demo.dialog, "Detailed 3D");
    assert.equal(button.hidden, true);
    assert.equal(detailed.disabled, true);
    await finishLoading();
    assert.equal(button.hidden, !supportGuides);
    assert.equal(detailed.textContent, "Standard 3D");
    if (supportGuides) {
      button.fire("click");
      assert.equal(button.getAttribute("aria-pressed"), "true");
    }
    detailed.fire("click");
    assert.equal(button.hidden, true);
    assert.equal(detailed.textContent, "Detailed 3D");
  }
});

test("the shoulder effort layer stays separate from joint guides and is removed with the detailed renderer", async () => {
  const demo = app({ id: "shoulder-internal-rotation-hold", demo: true, name: "Right shoulder inward press" });
  demo.enlarge.fire("click");
  await finishLoading();
  const dialog = demo.dialog;
  const layer = dialog.find((element) => element.getAttribute("data-shoulder-effort") !== null);
  assert.equal(layer, demo.detailed[0].shoulderEffortCanvas);
  assert.equal(layer.hidden, true);
  assert.equal(layer.getAttribute("aria-hidden"), "true");
  assert.notEqual(layer, dialog.find((element) => element.getAttribute("data-joint-guides") !== null));
  demo.detailed[0].loseContext();
  assert.equal(dialog.contains(layer), false);
  findText(dialog, "Detailed 3D").fire("click");
  await finishLoading();
  const restored = dialog.find((element) => element.getAttribute("data-shoulder-effort") !== null);
  assert.equal(restored, demo.detailed[1].shoulderEffortCanvas);
  assert.notEqual(restored, layer);
  findText(dialog, "Standard 3D").fire("click");
  assert.equal(dialog.contains(restored), false);
});

test("the shoulder Hold keeps its phase progress across renderer changes and context loss", async () => {
  const demo = app({ id: "shoulder-internal-rotation-hold", demo: true, name: "Right shoulder inward press" }, {
    detailedDuration: 7.3,
    phases: [
      { label: "Set up", start: 0, end: .35 },
      { label: "Bring hands together", start: .35, end: 1.15 },
      { label: "Hold", start: 1.15, end: 6.15 },
      { label: "Release", start: 6.15, end: 6.95 },
      { label: "Reset", start: 6.95, end: 7.3 }
    ],
    standardDuration: 9.77,
    standardPhases: [
      { label: "Set up", start: 0, end: .95 },
      { label: "Build pressure", start: .95, end: 2.5 },
      { label: "Hold", start: 2.5, end: 7.5 },
      { label: "Release", start: 7.5, end: 9.15 },
      { label: "Reset", start: 9.15, end: 9.77 }
    ]
  });
  demo.show(true);
  demo.standard[0].advance(5);
  demo.enlarge.fire("click");
  await finishLoading();
  const dialog = demo.dialog;
  const firstModel = demo.detailed[0];
  const standard = demo.standard[1];
  assert.ok(Math.abs(firstModel.seconds - 3.65) < 1e-10);

  const picker = dialog.find((child) => child.tagName === "select");
  picker.value = "2";
  picker.fire("change");
  findText(dialog, "Side").fire("click");
  assert.ok(Math.abs(firstModel.seconds - 1.15) < 1e-10);
  assert.equal(firstModel.playing, false);
  findText(dialog, "Standard 3D").fire("click");
  assert.equal(standard.seconds, 2.5);
  assert.equal(standard.view, "side");
  assert.equal(standard.playing, false);

  standard.advance(5.5);
  findText(dialog, "Detailed 3D").fire("click");
  await finishLoading();
  const reopened = demo.detailed[1];
  assert.ok(Math.abs(reopened.seconds - 4.15) < 1e-10);
  assert.equal(reopened.view, "side");
  assert.equal(reopened.playing, false);
  assert.deepEqual(reopened.firstVisiblePose, {
    size: [1, 1], view: "side", seconds: reopened.seconds, playing: false, hidden: false
  });
  reopened.loseContext();
  assert.equal(standard.seconds, 5.5);
  assert.equal(standard.playing, false);

  findText(dialog, "Detailed 3D").fire("click");
  await finishLoading();
  demo.detailed[2].advance(4.65);
  findText(dialog, "Close").fire("click");
  assert.ok(Math.abs(demo.standard[0].seconds - 6) < 1e-10);
  assert.equal(demo.standard[0].view, "side");
  assert.equal(demo.standard[0].playing, false);
});

test("handoff uses the original loop position for different or repeated phase labels and the exact endpoint", async () => {
  const demo = app({ id: "hip-hinge", demo: true, name: "Bodyweight hip hinge" }, {
    detailedDuration: 5,
    phases: [
      { label: "Set up", start: 0, end: 1 },
      { label: "Hinge", start: 1, end: 2 },
      { label: "Hold", start: 2, end: 3 },
      { label: "Reset", start: 3, end: 5 }
    ],
    standardDuration: 6,
    standardPhases: [
      { label: "Set up", start: 0, end: .8 },
      { label: "Move", start: .8, end: 1.6 },
      { label: "Hold", start: 1.6, end: 2.1 },
      { label: "Hold", start: 2.1, end: 3 },
      { label: "Reset", start: 3, end: 6 }
    ]
  });
  demo.enlarge.fire("click");
  await finishLoading();
  const dialog = demo.dialog;
  const standard = demo.standard[0];
  for (const [seconds, expected] of [[1.5, 1.8], [2.5, 3], [5, 6]]) {
    const model = demo.detailed.at(-1);
    model.advance(seconds);
    findText(dialog, "Standard 3D").fire("click");
    assert.ok(Math.abs(standard.seconds - expected) < 1e-10);
    findText(dialog, "Detailed 3D").fire("click");
    await finishLoading();
  }
  assert.equal(demo.detailed.at(-1).seconds, 5);
});

test("matching phases translate even when two renderer timelines have the same total length", async () => {
  const demo = app({ id: "hip-hinge", demo: true, name: "Bodyweight hip hinge" }, {
    phases: [{ label: "Hold", start: 1, end: 3 }],
    standardPhases: [{ label: "Hold", start: 2, end: 3 }]
  });
  demo.enlarge.fire("click");
  await finishLoading();
  demo.detailed[0].advance(2);
  findText(demo.dialog, "Standard 3D").fire("click");
  assert.equal(demo.standard[0].seconds, 2.5);
});

test("phase jumps pause at the authored time across camera and model switches", async () => {
  const demo = app({ id: "chair-sit-to-stand", demo: true, name: "Chair sit-to-stand" }, { phases: [
    { label: "Set up", start: 0, end: 1.15 },
    { label: "Stand", start: 1.15, end: 4 }
  ] });
  demo.enlarge.fire("click");
  await finishLoading();
  const dialog = demo.dialog;
  const field = dialog.find((child) => child.className === "demo-phase-picker");
  const picker = field.find((child) => child.tagName === "select");
  const model = demo.detailed[0];
  assert.equal(field.hidden, false);
  assert.deepEqual(picker.children.map((option) => option.textContent), ["Choose a phase", "Set up", "Stand"]);
  assert.equal(model.playing, true);
  picker.value = "1";
  picker.fire("change");
  findText(dialog, "Front").fire("click");
  assert.equal(picker.value, "1");
  assert.equal(model.seconds, 1.15);
  assert.equal(model.playing, false);
  assert.equal(model.view, "front");
  findText(dialog, "Standard 3D").fire("click");
  assert.equal(field.hidden, true);
  assert.equal(demo.standard[0].seconds, 1.15);
  findText(dialog, "Detailed 3D").fire("click");
  await finishLoading();
  assert.equal(field.hidden, false);
  assert.equal(demo.detailed[1].seconds, 1.15);
  assert.equal(demo.detailed[1].playing, false);

  picker.value = "1";
  picker.fire("change");
  const slider = dialog.find((child) => child.type === "range");
  slider.value = "50";
  slider.fire("input");
  assert.equal(picker.value, "");
  picker.value = "1";
  picker.fire("change");
  findText(dialog, "Play").fire("click");
  assert.equal(picker.value, "");
  assert.equal(demo.detailed[1].playing, true);
});

test("the inline and enlarged players keep the same playback speed", async () => {
  const demo = app(squat);
  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  demo.halfSpeed.fire("click");
  demo.enlarge.fire("click");
  await finishLoading();
  const enlargedSpeed = findText(demo.dialog, "Half speed");
  assert.equal(enlargedSpeed.getAttribute("aria-pressed"), "true");
  assert.equal(demo.detailed[1].speed, 0.5);
  enlargedSpeed.fire("click");
  findText(demo.dialog, "Close").fire("click");
  await finishLoading();
  assert.equal(demo.detailed[2].speed, 1);
  assert.equal(demo.halfSpeed.getAttribute("aria-pressed"), "false");
});


test("pull-up grip close-up preserves the selected phase and camera", async () => {
  const exercise = { id: "oedb-475", catalogDemo: "oedb-475", name: "Pull-up" };
  const demo = app(exercise, { supportGrip: true });
  demo.show(true);
  assert.equal(findText(demo.demo, "Grip close-up"), undefined);
  demo.enlarge.fire("click");
  await finishLoading();
  const dialog = demo.dialog;
  const button = findText(dialog, "Grip close-up");
  const slider = dialog.find((child) => child.type === "range");
  const model = demo.detailed[0];
  assert.equal(button.hidden, false);
  assert.equal(button.getAttribute("aria-pressed"), "false");

  slider.value = "50";
  slider.fire("input");
  button.fire("click");
  findText(dialog, "Side").fire("click");
  assert.equal(button.getAttribute("aria-pressed"), "true");
  assert.equal(model.gripFocus, true);
  assert.equal(model.seconds, 2);
  assert.equal(model.playing, false);
  assert.equal(model.view, "side");

  model.loseContext();
  assert.equal(button.hidden, true);
  findText(dialog, "Try 3D again").fire("click");
  await finishLoading();
  const reopened = demo.detailed[1];
  assert.equal(button.getAttribute("aria-pressed"), "true");
  assert.equal(reopened.gripFocus, true);
  assert.equal(reopened.seconds, 2);
  button.fire("click");
  assert.equal(reopened.gripFocus, false);
  assert.equal(reopened.seconds, 2);
});

const seatedRow = { id: "oedb-1117", catalogDemo: "oedb-1117", name: "Seated Cable Row" };

test("enlarged catalogue context loss and a failed retry retain a visible focus target", async () => {
  const demo = app(seatedRow, { supportExtraView: true });
  demo.enlarge.fire("click");
  await finishLoading();
  const dialog = demo.dialog;
  findText(dialog, "Half speed").focus();
  demo.detailed[0].loseContext();
  const retry = findText(dialog, "Try 3D again");
  assert.equal(demo.activeElement(), retry);
  assert.equal(retry.hidden, false);

  demo.rejectNextModel();
  retry.fire("click");
  await finishLoading();
  assert.equal(demo.activeElement(), retry);
  assert.equal(retry.disabled, false);

  retry.fire("click");
  await finishLoading();
  assert.equal(demo.activeElement().getAttribute("aria-pressed"), "true");
  assert.equal(demo.activeElement().hidden, false);
  assert.equal(retry.hidden, true);
});

test("the third camera keeps the paused pose and leaves the inline camera selected", async () => {
  const demo = app(seatedRow, { supportExtraView: true });
  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  assert.equal(demo.front, undefined);
  findText(demo.demo, "Three-quarter").fire("click");

  demo.enlarge.fire("click");
  const dialog = demo.dialog;
  const views = dialog.find((child) => child.getAttribute("aria-label") === `Camera view for ${seatedRow.name}`);
  const front = views.children.at(-1);
  assert.equal(front.hidden, true);
  await finishLoading();
  assert.equal(front.hidden, false);
  assert.equal(front.getAttribute("aria-pressed"), "false");
  assert.equal(demo.detailed[1].view, "front");

  const slider = dialog.find((child) => child.type === "range");
  slider.value = "50";
  slider.fire("input");
  front.fire("click");
  assert.equal(front.getAttribute("aria-pressed"), "true");
  assert.equal(demo.detailed[1].view, "extra");
  assert.equal(demo.detailed[1].seconds, 2);
  assert.equal(demo.detailed[1].playing, false);

  demo.detailed[1].loseContext();
  assert.equal(front.hidden, true);
  assert.equal(front.getAttribute("aria-pressed"), "false");
  findText(dialog, "Try 3D again").fire("click");
  await finishLoading();
  assert.equal(front.hidden, false);
  assert.equal(demo.detailed[2].view, "front");
  assert.equal(demo.detailed[2].seconds, 2);

  front.fire("click");
  findText(dialog, "Close").fire("click");
  await finishLoading();
  assert.equal(demo.detailed[3].view, "front");
  assert.equal(demo.detailed[3].seconds, 2);
});

test("the enlarged single-arm band row shows both side views at the same paused phase", async () => {
  const exercise = { id: "single-arm-band-row", name: "Single-arm band row", demo: true };
  const phases = [{ label: "End of pull · Left", start: 7.9 }];
  const demo = app(exercise, { supportExtraView: true, detailedDuration: 12, phases });
  demo.show(true);
  assert.equal(findText(demo.demo, "Left side"), undefined);

  demo.enlarge.fire("click");
  await finishLoading();
  const dialog = demo.dialog;
  const model = demo.detailed[0];
  const rightSide = findText(dialog, "Side");
  const leftSide = findText(dialog, "Left side");
  assert.equal(model.view, "side");
  assert.equal(rightSide.hidden, false);
  assert.equal(leftSide.hidden, false);
  assert.match(rightSide.getAttribute("aria-description"), /right elbow stopping at the torso line/i);
  assert.match(leftSide.getAttribute("aria-description"), /left elbow stopping at the torso line/i);

  const phase = dialog.find((child) => child.tagName === "select");
  phase.value = "0";
  phase.fire("change");
  assert.equal(model.seconds, 7.9);
  assert.equal(model.playing, false);
  leftSide.fire("click");
  assert.equal(model.view, "extra");
  assert.equal(leftSide.getAttribute("aria-pressed"), "true");
  assert.equal(model.seconds, 7.9);
  assert.equal(model.playing, false);

  rightSide.fire("click");
  assert.equal(model.view, "side");
  assert.equal(model.seconds, 7.9);
});

test("scheduled Bird Dog keeps its Side and Overhead views and can show a paused diagonal reach from Three-quarter", async () => {
  const id = "oedb-1572";
  const demo = app({ id, name: "Bird Dog" }, {
    planned: {
      date: "2026-03-06", day: "friday",
      routine: { id: "legs", name: "Legs", exercises: [{ exerciseId: id, sets: 2, reps: 6 }] }
    },
    includeNarration: true,
    supportExtraView: true,
    detailedDuration: 8,
    phases: [{ label: "Hold · Left", start: 5.75 }]
  });
  assert.equal(demo.exercise.targetSets, 2);
  assert.equal(demo.exercise.targetReps, 6);
  assert.equal(demo.exercise.dose, "2 × 6");

  demo.show(true);
  demo.playback.fire("click");
  await finishLoading();
  const inline = demo.detailed[0];
  assert.equal(inline.clip, id);
  assert.equal(inline.view, "side");
  findText(demo.demo, "Overhead").fire("click");
  assert.equal(inline.view, "front");
  assert.equal(findText(demo.demo, "Three-quarter"), undefined);
  const transcript = demo.demo.find((element) => element.className === "demo-transcript");
  assert.equal(transcript.hidden, false);
  assert.match(transcript.find((element) => element.tagName === "p").textContent, /right arm forward.*left leg back/i);

  demo.enlarge.fire("click");
  await finishLoading();
  const dialog = demo.dialog;
  const model = demo.detailed[1];
  assert.equal(model.view, "front");
  const phase = dialog.find((child) => child.tagName === "select");
  phase.value = "0";
  phase.fire("change");

  const threeQuarter = findText(dialog, "Three-quarter");
  assert.equal(threeQuarter.hidden, false);
  assert.match(threeQuarter.getAttribute("aria-description"), /planted hand and opposite knee/i);
  threeQuarter.fire("click");
  assert.equal(model.view, "extra");
  assert.equal(model.seconds, 5.75);
  assert.equal(model.playing, false);
  findText(dialog, "Side").fire("click");
  assert.equal(model.view, "side");
  assert.equal(model.seconds, 5.75);
});

test("a cached two-view model keeps its original camera choices", async () => {
  const demo = app(seatedRow);
  demo.enlarge.fire("click");
  await finishLoading();
  assert.equal(findText(demo.dialog, "Front").hidden, true);
  assert.equal(findText(demo.dialog, "Side").getAttribute("aria-pressed"), "true");
  assert.equal(findText(demo.dialog, "Three-quarter").getAttribute("aria-pressed"), "false");
  assert.equal(demo.detailed[0].view, "side");
});
