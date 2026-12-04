"use strict";

const assert = require("node:assert/strict");
const { webcrypto } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const { setImmediate: finishLoading } = require("node:timers/promises");
const vm = require("node:vm");

const appScript = (file) => fs.readFileSync(path.join(__dirname, "..", "..", "app", file), "utf8");

function fixture() {
  class Element {
    constructor(tag) {
      this.tag = tag;
      this.value = "";
      this.children = [];
      this.dataset = {};
      this.attributes = new Map();
      this.listeners = new Map();
      this.classList = { toggle() {} };
    }
    get isConnected() { return this === document.body || Boolean(this.parent?.isConnected); }
    get childElementCount() { return this.children.filter((child) => child instanceof Element).length; }
    get parentElement() { return this.parent; }
    get selectedOptions() { return this.children.filter((child) => child.value === this.value); }
    get valueAsNumber() { return this.value === "" ? NaN : Number(this.value); }
    get validity() {
      const integer = Number.isInteger(this.valueAsNumber);
      return { valid: !this.customValidity && integer && this.valueAsNumber >= Number(this.min) && this.valueAsNumber <= Number(this.max) };
    }
    set inert(value) {
      if (value && this.contains(document.activeElement)) document.body.focus();
    }
    add(option) { this.append(option); }
    after(node) {
      const { parent } = this;
      parent.children.splice(parent.children.indexOf(this) + 1, 0, node);
      node.parent = parent;
    }
    append(...children) {
      for (const child of children) if (child instanceof Element) child.parent = this;
      this.children.push(...children);
    }
    prepend(child) { child.parent = this; this.children.unshift(child); }
    replaceChildren(...children) {
      for (const child of this.children) if (child instanceof Element) child.parent = undefined;
      this.children = [];
      this.append(...children);
    }
    find(predicate) {
      if (predicate(this)) return this;
      for (const child of this.children) {
        const found = child instanceof Element && child.find(predicate);
        if (found) return found;
      }
    }
    contains(candidate) { return Boolean(this.find((element) => element === candidate)); }
    closest(selector) {
      assert.equal(selector, "[hidden]");
      return this.hidden ? this : this.parent?.closest(selector);
    }
    remove() {
      this.parent.children = this.parent.children.filter((child) => child !== this);
      this.parent = undefined;
    }
    setAttribute(key, value) { this.attributes.set(key, value); }
    getAttribute(key) { return this.attributes.get(key) ?? null; }
    removeAttribute(key) { this.attributes.delete(key); }
    setCustomValidity(value) { this.customValidity = value; }
    addEventListener(type, callback) {
      if (!this.listeners.has(type)) this.listeners.set(type, new Set());
      this.listeners.get(type).add(callback);
    }
    removeEventListener(type, callback) { this.listeners.get(type)?.delete(callback); }
    dispatch(type, data) {
      for (const listener of this.listeners.get(type) ?? []) listener(data ?? {});
    }
    focus() {
      document.activeElement = this;
      document.dispatch("focusin", { target: this });
    }
    scrollIntoView() {}
    showModal() { this.open = true; }
    close() { this.open = false; this.dispatch("close"); }
  }

  const document = Object.assign(new Element("document"), {
    body: new Element("body"), createElement: (tag) => new Element(tag), activeElement: null,
    getElementById: (id) => document.body.find((element) => element.id === id)
  });
  const timers = new Map();
  let time = 0;
  const window = {
    setTimeout(callback) { timers.set(++time, callback); return time; },
    clearTimeout(id) { timers.delete(id); },
    FitnessProgressMuscles: {
      muscleGroups: { chest: "Chest" }, muscleGroup: (tag) => tag === "pectoralis_major" ? "chest" : undefined
    }
  };
  const context = vm.createContext({ window, document });
  vm.runInContext(appScript("quick-exercise-picker.js"), context);
  const opener = new Element("button");
  document.body.append(opener);
  opener.focus();
  return {
    context, document, opener, window,
    open(search, choose = () => {}, options) {
      const dialog = window.FitnessQuickExercisePicker.open({ opener, search, choose, ...options });
      const [header, label] = dialog.children[0].children;
      const [status, results] = dialog.children[0].children.slice(-2);
      const controls = dialog.find(({ className }) => className === "quick-exercise-picker-filters");
      return { dialog, close: header.children[1], query: label.children[0], controls, status, results };
    },
    flush() {
      const pending = [...timers.values()];
      timers.clear();
      for (const callback of pending) callback();
    }
  };
}

async function routineFixture(existing = [], {
  catalogVersion = 1, trackingTypes = {}, retiredNames = {}, retiredTracking = {}, beforeSave, intervals,
  catalogExercises = [], customExercises = [], useWorkoutDemos = false, useWrittenGuides = false, reviewRequest,
  swapReviewRequest, swapReviewActions, routineName = "Routine A", otherRoutines = [], planExtras = {}, tabStorage = new Map()
} = {}) {
  const app = fixture();
  const panel = app.document.createElement("main");
  panel.id = "workout-library";
  app.document.body.append(panel);
  const catalog = [{ id: "band-row", name: "Band row", aliases: ["Rémada baja"], difficulty: "beginner" }, { id: "goblet-squat", name: "Goblet squat" },
    ...catalogExercises,
    ...existing.filter(({ exerciseId }) => !["band-row", "goblet-squat", "former-band-row"].includes(exerciseId) &&
      !Object.hasOwn(retiredNames, exerciseId))
      .map(({ exerciseId }, index) => ({ id: exerciseId, name: `Exercise ${index + 1}` }))];
  const writes = [];
  app.window.sessionStorage = {
    getItem: (key) => tabStorage.get(key) ?? null,
    setItem: (key, value) => tabStorage.set(key, value),
    removeItem: (key) => tabStorage.delete(key)
  };
  let plan = { revision: 1, routines: [
    { id: "routine-a", name: routineName, exercises: existing, ...(intervals && { intervals }) }, ...otherRoutines
  ], schedule: { monday: "routine-a" }, customExercises, ...planExtras };
  app.window.WorkoutPlan = { demoExercises: [] };
  app.window.dispatchEvent = () => {};
  Object.assign(app.context, {
    AbortSignal, CustomEvent: class {}, structuredClone, crypto: webcrypto,
    Option: function Option(text, value) { return Object.assign(app.document.createElement("option"), { textContent: text, value }); },
    async fetch(url, options) {
      if (url === "./data/catalog.json") {
        return { ok: true, json: async () => ({
          schema_version: catalogVersion, redirects: { "former-band-row": "band-row" }, retired: retiredNames,
          retired_tracking: retiredTracking,
          exercises: catalog.map((item) => ({
            ...item, equipment_group: item.equipment_group ?? "minimal_equipment",
            tracking_type: trackingTypes[item.id] ?? item.tracking_type ?? "bodyweight_reps"
          }))
        }) };
      }
      if (reviewRequest && url.startsWith("./api/routine-drafts")) return reviewRequest(url, options);
      if (swapReviewRequest && url.startsWith("./api/workout-swap-drafts")) return swapReviewRequest(url, options);
      assert.equal(url, "./api/routines");
      assert.equal(options.headers?.["X-Fitness-Log-Set-Targets"], "1");
      if (options.method === "PUT") {
        const draft = JSON.parse(options.body);
        writes.push(draft);
        await beforeSave?.();
        plan = { ...draft, revision: plan.revision + 1 };
      }
      return { ok: true, json: async () => structuredClone(plan) };
    }
  });
  for (const script of ["core.js", "library.js"]) vm.runInContext(appScript(script), app.context);
  if (useWorkoutDemos) vm.runInContext(appScript("workouts.js"), app.context);
  if (useWrittenGuides) vm.runInContext(appScript("exercise-guides.js"), app.context);
  const library = app.window.FitnessLibrary;
  await library.initialize({ routineDrafts: Boolean(reviewRequest), workoutSwapDrafts: Boolean(swapReviewRequest) },
    "a".repeat(64), swapReviewActions);
  const byId = app.document.getElementById;
  return {
    ...app, byId, panel, library, writes,
    savedDraft: () => JSON.parse(tabStorage.get("fitness-log.routine-plan-draft.v1") ?? "null"),
    openForRoutine() {
      const opener = byId("library-routine-add-exercise");
      opener.dispatch("click");
      const dialog = app.document.body.children.at(-1);
      assert.equal(dialog.tag, "dialog");
      return {
        dialog,
        async search(text) {
          const label = dialog.children[0].children[1];
          const results = dialog.children[0].children.at(-1);
          label.children[0].value = text;
          label.children[0].dispatch("input");
          app.flush();
          await finishLoading();
          return results.children.map((row) => row.children[0]);
        }
      };
    }
  };
}

test("the Library confirms a favorite separately from the routine plan and rereads a lost response", async () => {
  const { byId, document, library, panel, window, writes } = await routineFixture();
  window.WorkoutPlan.disposeDemos = () => {};
  const saved = new Set();
  const changes = [];
  let loseResponse = true;
  assert.equal(library.exercisePickerFilters().favorited, undefined);
  library.refreshExerciseFavorites(async (path, options) => {
    assert.equal(path, "./api/exercise-favorites");
    if (options) {
      assert.equal(options.method, "PUT");
      const { exerciseId, saved: want } = JSON.parse(options.body);
      changes.push({ exerciseId, saved: want });
      if (want) saved.add(exerciseId);
      else saved.delete(exerciseId);
      if (loseResponse) {
        loseResponse = false;
        throw new Error("Synthetic lost response");
      }
    }
    return { ok: true, json: async () => ({ exerciseIds: [...saved] }) };
  });
  await finishLoading();
  const filter = byId("library-filter-favorites");
  assert.equal(filter.parent.hidden, false);
  byId("library-details-band-row").dispatch("click");
  const dialog = document.body.children.at(-1);
  const toggle = dialog.find((node) => node.getAttribute("aria-label") === "Favorite Band row");
  assert.equal(toggle.getAttribute("aria-pressed"), "false");
  toggle.dispatch("click");
  toggle.dispatch("click");
  await finishLoading();
  assert.equal(toggle.getAttribute("aria-pressed"), "true");
  assert.deepEqual(changes, [{ exerciseId: "band-row", saved: true }]);

  dialog.close();
  filter.checked = true;
  filter.dispatch("change");
  const list = panel.find((node) => node.className === "library-exercises");
  assert.equal(list.childElementCount, 1);
  assert.ok(library.exercisePickerFilters().favorited({ id: "band-row" }));
  assert.equal(library.exercisePickerFilters().favorited({ id: "goblet-squat" }), false);

  byId("library-details-band-row").dispatch("click");
  const dialogAgain = document.body.children.at(-1);
  dialogAgain.find((node) => node.getAttribute("aria-label") === "Favorite Band row").dispatch("click");
  await finishLoading();
  assert.equal(list.childElementCount, 0);
  dialogAgain.close();
  assert.equal(document.activeElement.id, "library-search");
  assert.deepEqual(changes, [{ exerciseId: "band-row", saved: true }, { exerciseId: "band-row", saved: false }]);
  assert.deepEqual(writes, []);
});

function proposedRoutine(id, status = "pending") {
  return {
    id, status, baseRevision: 1,
    routine: { id: "agent-routine", name: `Proposal ${id[0]}`, exercises: [{ exerciseId: "band-row", sets: 2, reps: 6 }] }
  };
}

function reviewResponse(value, status = 200) {
  return { ok: status === 200, status, json: async () => structuredClone(value) };
}

test("the targeted proposal opens by ID and protects an unsaved routine edit", async () => {
  const proposal = proposedRoutine("a".repeat(32));
  const requests = [];
  const app = await routineFixture([], { reviewRequest(url, options) {
    requests.push({ url, method: options.method });
    if (url === `./api/routine-drafts/${proposal.id}`) return reviewResponse({ revision: 1, item: proposal });
    return reviewResponse({ revision: 1, items: [], nextOffset: null });
  } });
  app.library.openDraftReviews(proposal.id);
  await finishLoading();
  assert.deepEqual(requests, [{ url: `./api/routine-drafts/${proposal.id}`, method: undefined }]);
  const title = app.byId("routine-draft-target-title");
  assert.equal(title.textContent, "Proposal a");
  assert.equal(title.parent.open, true);
  assert.equal(app.document.activeElement, title);
  const name = app.byId("library-routine-name");
  name.value = "Unsaved owner edit";
  name.dispatch("input");
  title.parent.find(({ textContent }) => textContent === "Apply proposed routine").dispatch("click");
  assert.equal(requests.length, 1);
  assert.equal(name.value, "Unsaved owner edit");
  assert.match(app.byId("routine-drafts-content").find(({ attributes }) => attributes.get("role") === "status").textContent,
    /Save or clear your open manual draft/);

  app.library.openDraftReviews();
  await finishLoading();
  assert.equal(requests.at(-1).url, "./api/routine-drafts?offset=0&limit=20");
  assert.equal(app.byId("routine-draft-target-title"), undefined);
  assert.equal(name.value, "Unsaved owner edit");
});

test("the targeted proposal ignores late previous results and shows terminal or missing status", async () => {
  const slow = proposedRoutine("a".repeat(32));
  const dismissed = proposedRoutine("b".repeat(32), "dismissed");
  const stale = { ...proposedRoutine("c".repeat(32)), scheduleStale: true };
  let release;
  const app = await routineFixture([], { reviewRequest(url) {
    if (url.endsWith(slow.id)) return new Promise((resolve) => { release = resolve; });
    if (url.endsWith(dismissed.id)) return reviewResponse({ revision: 1, item: dismissed });
    if (url.endsWith(stale.id)) return reviewResponse({ revision: 1, item: stale });
    return reviewResponse({}, 404);
  } });
  app.library.openDraftReviews(slow.id);
  app.library.openDraftReviews(dismissed.id);
  await finishLoading();
  release(reviewResponse({ revision: 1, item: slow }));
  await finishLoading();
  const title = app.byId("routine-draft-target-title");
  assert.equal(title.textContent, "Proposal b");
  assert.equal(app.document.activeElement, title);
  assert.ok(title.parent.find(({ textContent }) => textContent === "This proposal was dismissed."));
  assert.equal(title.parent.find(({ textContent }) => textContent === "Apply proposed routine"), undefined);
  assert.equal(title.parent.find(({ textContent }) => textContent === "Dismiss proposal"), undefined);

  app.library.openDraftReviews(stale.id);
  await finishLoading();
  const staleCard = app.byId("routine-draft-target-title").parent;
  assert.equal(staleCard.find(({ textContent }) => textContent === "Apply proposed routine").disabled, true);
  assert.equal(staleCard.find(({ textContent }) => textContent === "Dismiss proposal").disabled, false);

  app.library.openDraftReviews("f".repeat(32));
  await finishLoading();
  assert.equal(app.byId("routine-draft-target-title"), undefined);
  assert.ok(app.byId("routine-drafts-content").find(({ textContent }) => textContent === "This routine proposal could not be found."));
});

test("the targeted proposal applies only its own ID and stays open with the final status", async () => {
  const proposal = proposedRoutine("d".repeat(32));
  proposal.routine.exercises[0].setTargets = [{ setNumber: 2, reps: 4, targetResistance: { resistance: "band-3" } }];
  const approval = [];
  const app = await routineFixture([], { reviewRequest(url, options) {
    if (!options.method) return reviewResponse({ revision: 1, item: proposal });
    approval.push({ url, body: JSON.parse(options.body), method: options.method, targets: options.headers["X-Fitness-Log-Set-Targets"] });
    return reviewResponse({
      draft: { ...proposal, status: "applied" },
      plan: { revision: 2, routines: [proposal.routine], schedule: {}, customExercises: [] }
    });
  } });
  app.library.openDraftReviews(proposal.id);
  await finishLoading();
  assert.ok(app.byId("routine-draft-target-title").parent.find(({ textContent }) => textContent === "Set 2 · 4 reps · Band 3"));
  app.byId("routine-draft-target-title").parent.find(({ textContent }) => textContent === "Apply proposed routine").dispatch("click");
  await finishLoading();
  assert.deepEqual(approval, [{ url: `./api/routine-drafts/${proposal.id}/apply`, body: { revision: 1 }, method: "POST", targets: "1" }]);
  const title = app.byId("routine-draft-target-title");
  assert.equal(title.textContent, "Proposal d");
  assert.equal(title.parent.open, true);
  assert.equal(app.document.activeElement, title);
  assert.ok(title.parent.find(({ textContent }) => textContent === "This proposal was applied."));
  assert.equal(title.parent.find(({ textContent }) => textContent === "Apply proposed routine"), undefined);
});

function swapProposal(id, date = "2026-03-16") {
  return { id, status: "pending", date, slot: "monday", basePlanRevision: 1,
    sourceExerciseId: "band-row", replacementExerciseId: "goblet-squat" };
}

test("the exercise swap list is opt-in and links each paged proposal to its dated review", async () => {
  const disabled = await routineFixture();
  assert.equal(disabled.byId("workout-swap-drafts"), undefined);
  const first = swapProposal("a".repeat(32));
  const second = { ...swapProposal("b".repeat(32), "2026-03-23"), sourceName: "Another row" };
  const paths = [];
  const app = await routineFixture([], { swapReviewRequest(url) {
    paths.push(url);
    if (url.includes("offset=0")) return reviewResponse({ items: [first], nextOffset: 20 });
    return reviewResponse({ items: [first, second], nextOffset: null });
  } });
  assert.equal(app.byId("routine-drafts"), undefined);
  app.library.openSwapReviews();
  await finishLoading();
  const review = app.byId("workout-swap-drafts-content");
  assert.equal(review.find(({ textContent }) => textContent === "Band row → Goblet squat").href, `#workout-swap-drafts/${first.id}`);
  assert.ok(review.find(({ textContent }) => /16.*Mar.*2026/.test(textContent ?? "")));
  review.find(({ textContent }) => textContent === "Show more proposals").dispatch("click");
  await finishLoading();
  assert.equal(review.find(({ textContent }) => textContent === "Another row → Goblet squat").href, `#workout-swap-drafts/${second.id}`);
  assert.deepEqual(paths, ["./api/workout-swap-drafts?offset=0&limit=20", "./api/workout-swap-drafts?offset=20&limit=20"]);
});

test("a targeted exercise swap reloads on conflict and permits dismissing the stale proposal", async () => {
  const proposal = { ...swapProposal("c".repeat(32)), beforeReplacementId: "prior-row", beforeReplacementName: "Prior row" };
  const requests = [];
  let stale = false;
  let localEdits = true;
  const app = await routineFixture([], {
    swapReviewActions: { apply(_item, submit) {
      if (localEdits) throw new Error("Save or clear your open workout draft before applying this exercise swap.");
      return submit();
    } },
    swapReviewRequest(url, options) {
      requests.push({ url, body: options.body, method: options.method });
      if (url.endsWith("/apply")) {
        stale = true;
        return reviewResponse({}, 409);
      }
      if (url.endsWith("/dismiss")) return reviewResponse({ item: { ...proposal, status: "dismissed" } });
      return reviewResponse({ item: { ...proposal, stale } });
    }
  });
  const find = (label) => app.byId("workout-swap-drafts-content").find(({ textContent }) => textContent === label);
  app.library.openSwapReviews(proposal.id);
  await finishLoading();
  assert.equal(app.document.activeElement, app.byId("workout-swap-draft-target-title"));
  assert.ok(find("Current replacement · Prior row"));
  assert.ok(find("This replacement applies to this workout date only. Scheduled routine targets stay the same."));
  find("Apply exercise swap").dispatch("click");
  await finishLoading();
  assert.equal(requests.length, 1);
  assert.ok(find("Save or clear your open workout draft before applying this exercise swap."));
  localEdits = false;
  find("Apply exercise swap").dispatch("click");
  await finishLoading();
  assert.ok(find("The workout or proposal changed. The review was reloaded."));
  assert.equal(find("Apply exercise swap").disabled, true);
  localEdits = true;
  find("Dismiss proposal").dispatch("click");
  await finishLoading();
  assert.ok(find("This proposal was dismissed."));
  assert.equal(find("Apply exercise swap"), undefined);
  assert.equal(find("Open workout"), undefined);
  assert.deepEqual(requests, [
    { url: `./api/workout-swap-drafts/${proposal.id}`, body: undefined, method: undefined },
    { url: `./api/workout-swap-drafts/${proposal.id}/apply`, body: "{}", method: "POST" },
    { url: `./api/workout-swap-drafts/${proposal.id}`, body: undefined, method: undefined },
    { url: `./api/workout-swap-drafts/${proposal.id}/dismiss`, body: "{}", method: "POST" }
  ]);
});

test("applying an exercise swap refreshes the workout before exposing the dated workout link", async () => {
  const proposal = swapProposal("d".repeat(32), "2026-03-23");
  const events = [];
  const app = await routineFixture([], {
    swapReviewActions: {
      apply: (_item, submit) => submit(), applied: () => { events.push("refreshed"); },
      openWorkout: ({ date, slot }) => { events.push([date, slot]); }
    },
    swapReviewRequest(url, options) {
      if (options.method === "POST") {
        events.push([url, options.body]);
        return reviewResponse({ item: { ...proposal, status: "applied" } });
      }
      return reviewResponse({ item: proposal });
    }
  });
  const find = (label) => app.byId("workout-swap-drafts-content").find(({ textContent }) => textContent === label);
  app.library.openSwapReviews(proposal.id);
  await finishLoading();
  find("Apply exercise swap").dispatch("click");
  await finishLoading();
  assert.ok(find("This proposal was applied."));
  find("Open workout").dispatch("click");
  assert.deepEqual(events, [[`./api/workout-swap-drafts/${proposal.id}/apply`, "{}"], "refreshed", [proposal.date, proposal.slot]]);
  assert.equal(app.writes.length, 0);
});

test("the routine picker offers the active equipment profile and combines it with exercise metadata", async () => {
  const app = await routineFixture();
  const profile = { id: "home", name: "Home", equipment: ["resistance_band"] };
  app.window.FitnessEquipmentProfiles = {
    currentProfile: () => profile,
    supports: ({ id }, chosenProfile) => chosenProfile === profile && id === "band-row"
  };
  const picker = app.openForRoutine();
  const [group, level, toggles] = picker.dialog.find(({ className }) => className === "quick-exercise-picker-filters").children;
  const [availability] = toggles.children;
  assert.equal(availability.children[1].textContent, "Available at Home");
  group.children[0].value = "minimal_equipment";
  level.children[0].value = "beginner";
  availability.children[0].checked = true;
  assert.deepEqual(await picker.search("goblet squat"), []);
  const [match] = await picker.search("remada baja");
  assert.match(match.children[1].textContent, /Beginner/);
  match.dispatch("click");
  assert.equal(app.writes.length, 0);
});

const modeledPushUpAlias = {
  id: "oedb-1551", name: "Push-Up", aliases: ["Classic floor press"],
  difficulty: "intermediate", equipment_group: "bodyweight", tracking_type: "bodyweight_reps"
};
const customWithFormCue = {
  id: "custom-press", name: "Studio press", cue: "Lower slowly. Detailed 3D demo notes.",
  equipmentGroup: "bodyweight", difficulty: "intermediate"
};

function formDemoCheckbox(dialog) {
  return dialog.find(({ tag, children }) => tag === "label" && children[1]?.textContent === "Detailed 3D only").children[0];
}

function favoriteCheckbox(dialog) {
  return dialog.find(({ tag, children }) => tag === "label" && children[1]?.textContent === "Favorites only")?.children[0];
}

test("the routine picker finds exact detailed demos without requiring a demo by default", async () => {
  const app = await routineFixture([], {
    catalogExercises: [modeledPushUpAlias], customExercises: [customWithFormCue], useWorkoutDemos: true
  });
  const picker = app.openForRoutine();
  const detailed = formDemoCheckbox(picker.dialog);
  const names = async (text) => (await picker.search(text)).map((row) => row.children[0].textContent);
  assert.notEqual(detailed.checked, true);
  assert.deepEqual(await names("goblet squat"), ["Goblet squat"]);
  assert.deepEqual(await names("studio press"), ["Studio press"]);
  detailed.focus();
  detailed.checked = true;
  detailed.dispatch("change");
  await finishLoading();
  assert.equal(app.document.activeElement, detailed);
  assert.equal(picker.dialog.find(({ className }) => className === "quick-exercise-picker-results").children.length, 0);
  assert.deepEqual(await names("goblet squat"), []);
  assert.deepEqual(await names("studio press"), []);
  const builtIn = app.library.getExercise("floor-push-up");
  assert.ok((await names(builtIn.name)).includes(builtIn.name));
  assert.deepEqual(await names("classic floor press"), ["Push-Up"]);
  const filters = picker.dialog.find(({ className }) => className === "quick-exercise-picker-filters");
  const difficulty = filters.children[1].children[0];
  difficulty.value = "beginner";
  assert.deepEqual(await names("classic floor press"), []);
  difficulty.value = "intermediate";
  assert.deepEqual(await names("classic floor press"), ["Push-Up"]);
  assert.equal(app.library.getExercise(modeledPushUpAlias.id).catalogDemo, builtIn.id);
  picker.dialog.close();
  assert.equal(app.document.activeElement, app.byId("library-routine-add-exercise"));
  const reopened = app.openForRoutine();
  assert.notEqual(formDemoCheckbox(reopened.dialog).checked, true);
  reopened.dialog.close();

  const detailedInLibrary = app.byId("library-filter-detailed");
  detailedInLibrary.checked = true;
  detailedInLibrary.dispatch("change");
  assert.ok(app.byId("library-details-floor-push-up"));
  assert.ok(app.byId("library-details-oedb-1551"));
  assert.equal(app.byId("library-details-goblet-squat"), undefined);
  assert.equal(app.byId("library-details-custom-press"), undefined);
});

test("the Library can find written guides alone or paired with a detailed demo", async () => {
  const both = "oedb-1907";
  const writtenOnly = "oedb-386";
  const app = await routineFixture([], {
    catalogExercises: [modeledPushUpAlias, { id: both, name: "Bodyweight Split Squat", equipment_group: "bodyweight" },
      { id: writtenOnly, name: "Diamond Push-Up", equipment_group: "bodyweight" }],
    customExercises: [customWithFormCue], useWorkoutDemos: true, useWrittenGuides: true
  });
  const find = (id) => app.byId(`library-details-${id}`);
  const written = app.byId("library-filter-written");
  assert.equal(written.parent.hidden, false);
  written.checked = true;
  written.dispatch("change");
  assert.ok(find(writtenOnly));
  const bothRow = find(both).parent.parent;
  assert.match(bothRow.children[0].children[1].textContent, /Detailed 3D demo · Written guide/);
  assert.equal(find(modeledPushUpAlias.id), undefined);
  assert.equal(find(customWithFormCue.id), undefined);

  const detailed = app.byId("library-filter-detailed");
  detailed.checked = true;
  detailed.dispatch("change");
  assert.ok(find(both));
  assert.equal(find(writtenOnly), undefined);
  assert.equal(find(modeledPushUpAlias.id), undefined);
  app.panel.find(({ textContent }) => textContent === "Clear filters").dispatch("click");
  assert.equal(written.checked, false);
  assert.equal(detailed.checked, false);
  assert.ok(find(modeledPushUpAlias.id));
  assert.deepEqual(app.writes, []);
});

test("a prepared offline catalog uses the same filter with no search request to the server", async () => {
  const app = fixture();
  for (const script of ["core.js", "library.js", "workouts.js"]) vm.runInContext(appScript(script), app.context);
  const library = app.window.FitnessLibrary;
  const plan = library.makePlanExport({ routines: [], schedule: {}, customExercises: [customWithFormCue] });
  const listing = {
    exercises: [modeledPushUpAlias, {
      id: "unmodeled-press", name: "Unmodeled press", equipment_group: "bodyweight", difficulty: "intermediate"
    }],
    redirects: { "former-push-up": modeledPushUpAlias.id }
  };
  const saved = JSON.parse(JSON.stringify(library.offlineExerciseList({ routines: [] }, {}, listing, true)));
  library.loadOfflinePlan(plan, saved);
  assert.equal(library.getExercise("former-push-up").catalogDemo, "floor-push-up");
  const picker = app.open(library.quickExerciseSearch, undefined, { filters: library.exercisePickerFilters() });
  assert.equal(favoriteCheckbox(picker.dialog), undefined);
  const detailed = formDemoCheckbox(picker.dialog);
  detailed.checked = true;
  detailed.dispatch("change");
  const names = async (text) => {
    picker.query.value = text;
    picker.query.dispatch("input");
    app.flush();
    await finishLoading();
    return picker.results.children.map((row) => row.children[0].children[0].textContent);
  };
  assert.deepEqual(await names("classic floor press"), ["Push-Up"]);
  assert.deepEqual(await names("unmodeled press"), []);
  assert.deepEqual(await names("studio press"), []);
  assert.equal(picker.status.textContent, "No exercises match these filters.");
  detailed.checked = false;
  detailed.dispatch("change");
  await finishLoading();
  assert.equal(picker.results.children[0].children[0].children[0].textContent, "Studio press");
  picker.dialog.close();

  const cachedFavorites = new Set([modeledPushUpAlias.id, "unmodeled-press"]);
  const recovered = app.open(library.quickExerciseSearch, undefined, { filters: {
    ...library.exercisePickerFilters(), favorited: ({ id }) => cachedFavorites.has(id)
  } });
  const favorites = favoriteCheckbox(recovered.dialog);
  favorites.checked = true;
  favorites.dispatch("change");
  await finishLoading();
  assert.deepEqual(recovered.results.children.map((row) => row.children[0].children[0].textContent), ["Push-Up", "Unmodeled press"]);
  const cachedDemo = formDemoCheckbox(recovered.dialog);
  cachedDemo.checked = true;
  cachedDemo.dispatch("change");
  await finishLoading();
  assert.deepEqual(recovered.results.children.map((row) => row.children[0].children[0].textContent), ["Push-Up"]);
  recovered.dialog.close();
});

test("the routine picker finds aliases and draft custom exercises and only saves on submit", async () => {
  const app = await routineFixture();
  const originalCatalogAdd = app.byId("library-add-band-row");
  const first = app.openForRoutine();
  first.dialog.close();
  assert.equal(app.document.activeElement, app.byId("library-routine-add-exercise"));
  assert.equal(app.byId("library-save-plan").disabled, true);
  app.byId("library-add-goblet-squat").dispatch("click");
  assert.equal(app.document.activeElement, app.byId("library-details-goblet-squat"));

  const create = app.panel.find(({ className }) => className === "library-custom-form");
  create.children[0].children[0].value = "Studio row";
  create.dispatch("submit", { preventDefault() {} });
  const customPicker = app.openForRoutine();
  const [customResult] = await customPicker.search("studio row");
  customResult.dispatch("click");
  assert.equal(app.document.activeElement, app.byId("library-routine-add-exercise"));

  const aliasPicker = app.openForRoutine();
  const [catalogResult] = await aliasPicker.search("remada baja");
  assert.equal(catalogResult.children[0].textContent, "Band row");
  catalogResult.dispatch("click");
  originalCatalogAdd.dispatch("click");
  const checkDuplicates = app.openForRoutine();
  assert.deepEqual(await checkDuplicates.search("remada baja"), []);
  assert.deepEqual(await checkDuplicates.search("studio row"), []);
  checkDuplicates.dialog.close();
  assert.equal(app.writes.length, 0);
  assert.equal(app.library.routine("monday").exercises.length, 0);

  app.byId("library-save-plan").parent.parent.dispatch("submit", { preventDefault() {} });
  await finishLoading();
  assert.equal(app.writes.length, 1);
  const [written] = app.writes;
  const [custom] = written.customExercises;
  assert.equal(custom.name, "Studio row");
  assert.deepEqual(written.routines[0].exercises, [
    { exerciseId: "goblet-squat", sets: 2, reps: 10 }, { exerciseId: custom.id, sets: 2, reps: 10 },
    { exerciseId: "band-row", sets: 2, reps: 10 }
  ]);
  assert.equal(app.library.routine("monday").exercises.length, 3);
});

test("saving routines focuses the success status only if focus stayed in Library", async (t) => {
  for (const scenario of ["stayed in Library", "moved focus away", "Library was hidden"]) {
    await t.test(scenario, async () => {
      const { promise, resolve } = Promise.withResolvers();
      const app = await routineFixture([], { beforeSave: () => promise });
      app.byId("library-add-goblet-squat").dispatch("click");
      const save = app.byId("library-save-plan");
      save.focus();
      save.parent.parent.dispatch("submit", { preventDefault() {} });
      assert.equal(app.document.activeElement, app.document.body);
      if (scenario === "moved focus away") {
        app.opener.focus();
        app.document.body.focus();
      }
      if (scenario === "Library was hidden") app.panel.hidden = true;
      resolve();
      await finishLoading();
      const status = app.panel.find(({ textContent }) => textContent === "Routines saved.");
      assert.equal(status.attributes.get("role"), "status");
      if (scenario === "stayed in Library") assert.equal(status.tabIndex, -1);
      assert.equal(app.document.activeElement, scenario === "stayed in Library" ? status : app.document.body);
      assert.equal(app.writes.length, 1);
    });
  }
});

test("saving an edited routine reopens incomplete fields in other routines without sending a partial plan", async (t) => {
  const scenarios = [
    ["name", "library-routine-name", "   ", "Routine B", /routine name/],
    ["sets", "library-routine-sets-goblet-squat", "0", "3", /1–8 whole sets/],
    ["reps", "library-routine-reps-goblet-squat", "", "8", /1–99 whole reps/],
    ["duration", "library-routine-duration-goblet-squat", "601", "45", /1–600 whole seconds/],
    ["intervals", "library-routine-rest-seconds", "-1", "30", /Rest seconds/],
    ["progression", "library-progression-max-goblet-squat", "4", "2", /Progression needs/]
  ];
  for (const [blockedField, fieldId, invalid, repair, message] of scenarios) {
    await t.test(blockedField, async () => {
      const timed = blockedField === "duration";
      const progression = blockedField === "progression" ? { minReps: 6, maxReps: 8 } : undefined;
      const intervals = blockedField === "intervals" ? { workSeconds: 30, restSeconds: 20 } : undefined;
      const item = { exerciseId: "goblet-squat", sets: 2, reps: 10, ...(timed && { durationSeconds: 30 }),
        ...(progression && { progression }) };
      const app = await routineFixture([item], { trackingTypes: timed ? { "goblet-squat": "time" } : {}, intervals });
      const selector = () => app.byId("library-routine-select");
      const name = () => app.byId("library-routine-name");
      function enter(control, value) {
        control.value = value;
        control.dispatch("input");
      }
      function save() {
        const button = app.byId("library-save-plan");
        button.parent.parent.dispatch("submit", { preventDefault() {} });
      }
      if (blockedField !== "name") enter(app.byId(fieldId), invalid);
      app.byId("library-new-routine").dispatch("click");
      const second = selector().value;
      let blockedRoutine = "routine-a";
      if (blockedField === "name") {
        blockedRoutine = second;
        enter(name(), invalid);
        selector().value = "routine-a";
        selector().dispatch("change");
        enter(name(), "Renamed routine A");
      } else enter(name(), "Routine B");

      if (blockedField === "sets") {
        const byId = app.document.getElementById;
        app.document.getElementById = (id) => {
          const field = byId(id);
          if (id === fieldId && field && !field.getAttribute("aria-describedby")) {
            field.setAttribute("aria-describedby", "existing-field-help");
          }
          return field;
        };
      }
      save();
      await finishLoading();
      assert.equal(app.writes.length, 0);
      assert.equal(selector().value, blockedRoutine);
      assert.equal(app.savedDraft().selected, blockedRoutine);
      assert.equal(app.savedDraft().plan.routines.length, 2);
      const input = app.byId(fieldId);
      assert.equal(app.document.activeElement, input);
      assert.equal(input.attributes.get("aria-invalid"), "true");
      assert.match(app.byId("library-routine-field-error").textContent, message);
      assert.equal(input.getAttribute("aria-describedby"), blockedField === "sets"
        ? "existing-field-help library-routine-field-error" : "library-routine-field-error");
      if (blockedField !== "name") {
        enter(name(), name().value);
        assert.equal(input.getAttribute("aria-invalid"), "true");
        assert.match(app.byId("library-routine-field-error").textContent, message);
      }
      if (progression) assert.equal(input.parent.parent.parent.open, true);
      enter(progression ? app.byId("library-progression-min-goblet-squat") : input, repair);
      assert.equal(input.attributes.has("aria-invalid"), false);
      assert.equal(input.getAttribute("aria-describedby"), blockedField === "sets" ? "existing-field-help" : null);
      assert.equal(app.byId("library-routine-field-error"), undefined);
      save();
      await finishLoading();
      assert.equal(app.writes.length, 1);
      assert.equal(app.savedDraft(), null);
      const [saved] = app.writes;
      assert.deepEqual(saved.routines, [{
        id: "routine-a", name: blockedField === "name" ? "Renamed routine A" : "Routine A",
        exercises: [{ ...item, ...(blockedField === "sets" && { sets: 3 }), ...(blockedField === "reps" && { reps: 8 }),
          ...(blockedField === "duration" && { durationSeconds: 45 }),
          ...(progression && { progression: { minReps: 2, maxReps: 4 } }) }],
        ...(intervals && { intervals: { ...intervals, restSeconds: 30 } })
      }, { id: second, name: "Routine B", exercises: [] }]);
      assert.deepEqual(saved.schedule, { monday: "routine-a" });
    });
  }
});

test("copying a routine stages separate targets and preserves every existing assignment", async () => {
  const exercises = [
    { exerciseId: "band-row", sets: 2, reps: 8, pairedWithNext: true, restSeconds: 0,
      progression: { minReps: 8, maxReps: 12, loadStep: 2, loadUnit: "kg" },
      setTargets: [{ setNumber: 2, reps: 5 }] },
    { exerciseId: "archived-hold", sets: 2, reps: 10, durationSeconds: 40,
      setTargets: [{ setNumber: 1, durationSeconds: 30, targetResistance: { resistance: "band-1" } }] }
  ];
  const intervals = { workSeconds: 35, restSeconds: 15 };
  const planExtras = {
    dateOverrides: { "2026-03-05": "routine-a" },
    programs: [{ id: "one-week", name: "One week", weeks: [{ tuesday: "routine-a" }] }],
    activeProgram: { programId: "one-week", startDate: "2026-03-02" },
    rotation: { id: "rotation-a", startDate: "2026-03-02", routineIds: ["routine-a"] }
  };
  const routineName = "⏱".repeat(72) + "🏋️🏋️🏋️";
  const firstCopyName = [...routineName].slice(0, 73).join("") + " (copy)";
  const app = await routineFixture(exercises, { intervals, routineName, planExtras,
    retiredNames: { "archived-hold": "Archived hold" }, retiredTracking: { "archived-hold": "time" },
    otherRoutines: [{ id: "existing-copy", name: firstCopyName, exercises: [] }]
  });
  app.byId("library-copy-routine").dispatch("click");
  const staged = app.savedDraft();
  const copy = staged.plan.routines.at(-1);
  assert.equal(app.writes.length, 0);
  assert.equal(copy.id, staged.selected);
  assert.notEqual(copy.id, "routine-a");
  assert.equal(copy.name, [...routineName].slice(0, 71).join("") + " (copy 2)");
  assert.deepEqual(copy.exercises, exercises);
  assert.deepEqual(copy.intervals, intervals);
  assert.equal(app.document.activeElement, app.byId("library-routine-name"));
  assert.equal(app.byId("library-routine-day-monday").checked, false);

  const copiedReps = app.byId("library-routine-reps-band-row");
  copiedReps.value = "11";
  copiedReps.dispatch("input");
  openSetTargets(app, "band-row");
  updateSetTargetControl(app, "library-set-target-reps-band-row-2", "7");
  app.byId("library-save-plan").parent.parent.dispatch("submit", { preventDefault() {} });
  await finishLoading();
  const [saved] = app.writes;
  assert.equal(app.writes.length, 1);
  assert.deepEqual(saved.routines[0], { id: "routine-a", name: routineName, exercises, intervals });
  assert.equal(saved.routines.at(-1).exercises[0].reps, 11);
  assert.equal(saved.routines.at(-1).exercises[0].setTargets[0].reps, 7);
  assert.deepEqual(saved.schedule, { monday: "routine-a" });
  for (const [field, value] of Object.entries(planExtras)) assert.deepEqual(saved[field], value);
});

function openSetTargets(app, exerciseId) {
  const summary = app.byId(`library-set-targets-${exerciseId}`);
  assert.equal(summary.textContent, "Per-set targets");
  const details = summary.parentElement;
  details.open = true;
  details.dispatch("toggle");
  return details;
}

function updateSetTargetControl(app, id, value, event = "input") {
  const control = app.byId(id);
  control.value = value;
  control.dispatch(event);
  return control;
}

test("per-set controls stage only explicit targets and preserve the exercise defaults", async () => {
  const items = [
    { exerciseId: "band-row", sets: 3, reps: 8, targetResistance: { resistance: "band-1" },
      progression: { minReps: 8, maxReps: 10 } },
    { exerciseId: "hold", sets: 2, reps: 10, durationSeconds: 30 }
  ];
  const app = await routineFixture(items, { trackingTypes: { hold: "time" } });
  assert.equal(app.byId("library-set-target-reps-band-row-1"), undefined);
  const strength = openSetTargets(app, "band-row");
  const duration = openSetTargets(app, "hold");
  assert.equal(app.byId("library-set-target-reps-band-row-1").value, "");
  assert.equal(app.byId("library-set-target-duration-band-row-1"), undefined);
  assert.equal(app.byId("library-set-target-reps-hold-1"), undefined);
  assert.equal(app.byId("library-set-target-duration-hold-1").value, "");
  assert.equal(duration.find(({ dataset }) => dataset.setNumber === "2").children[0].textContent, "Set 2");
  assert.equal(app.writes.length, 0);

  updateSetTargetControl(app, "library-set-target-reps-band-row-3", "5");
  updateSetTargetControl(app, "library-set-target-resistance-band-row-1", "bodyweight", "change");
  updateSetTargetControl(app, "library-set-target-duration-hold-2", "45");
  updateSetTargetControl(app, "library-set-target-resistance-hold-2", "external-load", "change");
  updateSetTargetControl(app, "library-set-target-weight-hold-2", "0");
  updateSetTargetControl(app, "library-set-target-unit-hold-2", "lb", "change");
  assert.equal(strength.find(({ textContent }) => textContent?.startsWith("Progression is paused")).hidden, false);
  const staged = app.savedDraft();
  assert.equal(staged.plan.version, 11);
  assert.deepEqual(staged.plan.routines[0].exercises, [
    { ...items[0], setTargets: [{ setNumber: 1, targetResistance: { resistance: "bodyweight" } }, { setNumber: 3, reps: 5 }] },
    { ...items[1], setTargets: [{ setNumber: 2, durationSeconds: 45, targetResistance: { resistance: "external-load", load: 0, unit: "lb" } }] }
  ]);
  assert.equal(app.writes.length, 0);

  updateSetTargetControl(app, "library-set-target-reps-band-row-3", "");
  updateSetTargetControl(app, "library-set-target-resistance-band-row-1", "", "change");
  assert.equal(strength.find(({ textContent }) => textContent?.startsWith("Progression is paused")).hidden, true);
  assert.equal(Object.hasOwn(app.savedDraft().plan.routines[0].exercises[0], "setTargets"), false);
  app.byId("library-save-plan").parent.parent.dispatch("submit", { preventDefault() {} });
  await finishLoading();
  assert.deepEqual(app.writes[0].routines[0].exercises[0], items[0]);
  assert.deepEqual(app.writes[0].routines[0].exercises[1], staged.plan.routines[0].exercises[1]);
});

test("reducing set count exposes orphaned targets and lets the owner remove them explicitly", async () => {
  const item = { exerciseId: "band-row", sets: 3, reps: 8,
    setTargets: [{ setNumber: 1, reps: 7 }, { setNumber: 3, targetResistance: { resistance: "band-2" } }] };
  const app = await routineFixture([item]);
  const save = () => app.byId("library-save-plan").parent.parent.dispatch("submit", { preventDefault() {} });
  updateSetTargetControl(app, "library-routine-sets-band-row", "1");
  assert.equal(app.byId("library-set-targets-band-row").parent.open, true);
  assert.equal(app.byId("library-set-target-remove-excess-band-row").hidden, false);
  assert.deepEqual(app.savedDraft().plan.routines[0].exercises[0].setTargets, item.setTargets);
  save();
  assert.equal(app.writes.length, 0);
  assert.equal(app.document.activeElement.id, "library-routine-sets-band-row");
  assert.match(app.byId("library-routine-field-error").textContent, /Remove the out-of-range targets/);

  app.byId("library-set-target-remove-excess-band-row").dispatch("click");
  assert.equal(app.byId("library-routine-field-error"), undefined);
  assert.equal(app.byId("library-set-target-remove-excess-band-row").hidden, true);
  assert.equal(app.document.activeElement.id, "library-set-targets-band-row");
  save();
  await finishLoading();
  assert.deepEqual(app.writes[0].routines[0].exercises[0], { ...item, sets: 1, setTargets: [item.setTargets[0]] });
});

test("an incomplete per-set weight survives tab recovery and reopens its exact field on save", async () => {
  const tabStorage = new Map();
  const initial = [{ exerciseId: "band-row", sets: 2, reps: 9 }];
  const first = await routineFixture(initial, { tabStorage });
  openSetTargets(first, "band-row");
  updateSetTargetControl(first, "library-set-target-resistance-band-row-2", "external-load", "change");
  assert.equal(first.savedDraft().plan.version, 11);
  assert.equal(first.savedDraft().plan.routines[0].exercises[0].setTargets[0].targetResistance.load, null);
  assert.equal(first.writes.length, 0);
  assert.equal([...tabStorage.values()][0].includes("\n"), false);

  const reopened = await routineFixture(initial, { tabStorage });
  assert.ok(reopened.byId("routine-plan-draft-preview").find(({ textContent }) => textContent === "Set 2 · Incomplete target"));
  reopened.byId("resume-routine-plan-draft").dispatch("click");
  const save = () => reopened.byId("library-save-plan").parent.parent.dispatch("submit", { preventDefault() {} });
  save();
  assert.equal(reopened.writes.length, 0);
  assert.equal(reopened.byId("library-set-targets-band-row").parent.open, true);
  assert.equal(reopened.document.activeElement.id, "library-set-target-weight-band-row-2");
  assert.match(reopened.byId("library-routine-field-error").textContent, /Enter a planned weight/);
  updateSetTargetControl(reopened, "library-set-target-weight-band-row-2", "12.5");
  save();
  await finishLoading();
  assert.deepEqual(reopened.writes[0].routines[0].exercises[0].setTargets,
    [{ setNumber: 2, targetResistance: { resistance: "external-load", load: 12.5, unit: "kg" } }]);
  assert.equal(tabStorage.size, 0);
});

test("plan preflight permits named empty routines and valid optional targets from an existing plan", async () => {
  const intervals = { workSeconds: 1, restSeconds: 0 };
  const existing = [
    { exerciseId: "goblet-squat", sets: 8, reps: 99, progression: { minReps: 1, maxReps: 99, loadStep: .01, loadUnit: "lb" } },
    { exerciseId: "band-row", sets: 1, reps: 1, progression: { minReps: 1, maxReps: 1 } },
    { exerciseId: "hold", sets: 2, reps: 10 }
  ];
  const app = await routineFixture(existing, { intervals, trackingTypes: { hold: "time" } });
  app.byId("library-new-routine").dispatch("click");
  const name = app.byId("library-routine-name");
  name.value = "Room for another workout";
  name.dispatch("input");
  const submit = app.byId("library-save-plan");
  submit.parent.parent.dispatch("submit", { preventDefault() {} });
  await finishLoading();
  assert.equal(app.writes.length, 1);
  assert.deepEqual(app.writes[0].routines[0], { id: "routine-a", name: "Routine A", exercises: existing, intervals });
  assert.deepEqual(app.writes[0].routines[1].exercises, []);
});

test("a routine requires a weight for planned external load and clears the target on request", async () => {
  const app = await routineFixture([{ exerciseId: "goblet-squat", sets: 2, reps: 6 }]);
  const type = () => app.byId("library-planned-resistance-goblet-squat");
  const weight = () => app.byId("library-planned-weight-goblet-squat");
  const save = () => app.byId("library-save-plan").parent.parent.dispatch("submit", { preventDefault() {} });
  assert.equal(weight().disabled, true);
  type().value = "external-load";
  type().dispatch("change");
  assert.equal(weight().disabled, false);
  assert.equal(weight().required, true);
  assert.deepEqual(app.savedDraft().plan.routines[0].exercises[0].targetResistance,
    { resistance: "external-load", load: null, unit: "kg" });
  save();
  assert.equal(app.writes.length, 0);
  assert.equal(app.document.activeElement, weight());
  assert.equal(weight().getAttribute("aria-invalid"), "true");

  weight().value = "0";
  weight().dispatch("input");
  save();
  await finishLoading();
  assert.deepEqual(app.writes[0].routines[0].exercises[0].targetResistance,
    { resistance: "external-load", load: 0, unit: "kg" });
  type().value = "band-3";
  type().dispatch("change");
  assert.equal(weight().disabled, true);
  assert.deepEqual(app.savedDraft().plan.routines[0].exercises[0].targetResistance, { resistance: "band-3" });
  type().value = "";
  type().dispatch("change");
  save();
  await finishLoading();
  assert.equal(app.writes.length, 2);
  assert.equal(Object.hasOwn(app.writes[1].routines[0].exercises[0], "targetResistance"), false);
});

test("adding the final routine exercise disables the picker and focuses the new row", async () => {
  const existing = Array.from({ length: 15 }, (_, index) => ({ exerciseId: `exercise-${index}`, sets: 3, reps: 5 }));
  const app = await routineFixture(existing);
  const picker = app.openForRoutine();
  const [result] = await picker.search("remada baja");
  result.dispatch("click");
  assert.equal(app.byId("library-routine-add-exercise").disabled, true);
  assert.equal(app.document.activeElement, app.byId("library-routine-exercise-band-row"));
  assert.equal(app.writes.length, 0);
});

test("the builder and catalog treat a retired exercise ID as the already added movement", async () => {
  const app = await routineFixture([{ exerciseId: "former-band-row", sets: 2, reps: 10 }]);
  const picker = app.openForRoutine();
  assert.deepEqual(await picker.search("remada baja"), []);
  picker.dialog.close();
  const catalogAdd = app.byId("library-add-band-row");
  assert.equal(catalogAdd.disabled, true);
  catalogAdd.dispatch("click");
  assert.equal(app.byId("library-save-plan").disabled, true);
  assert.equal(app.library.routine("monday").exercises[0].exerciseId, "former-band-row");
});

test("the online catalog uses historical tracking only for saved exercise lookups", async () => {
  const timed = "historical-timed-carry";
  const historicalName = "Old timed carry";
  const app = await routineFixture([{ exerciseId: timed, sets: 2, reps: 6, durationSeconds: 45 }], {
    catalogVersion: 2,
    retiredNames: { [timed]: historicalName, "bad-hint": "Historical malformed input" },
    retiredTracking: {
      [timed]: { tracking_type: "time_weight", load_mode: "external" },
      "bad-hint": { tracking_type: ["time"], load_mode: "bodyweight" },
      "orphan-hint": { tracking_type: "time", load_mode: "bodyweight" },
      "band-row": { tracking_type: "distance_time", load_mode: "bodyweight" }
    }
  });
  const exercise = app.library.getExercise(timed);
  assert.equal(exercise.name, historicalName);
  assert.equal(exercise.archived, true);
  assert.equal(exercise.trackingType, "time_weight");
  assert.equal(exercise.loadMode, "external");
  assert.equal(exercise.loaded, true);
  assert.equal(app.library.getExercise("bad-hint").trackingType, undefined);
  assert.equal(app.library.getExercise("orphan-hint").trackingType, undefined);
  assert.equal(app.library.getExercise("band-row").trackingType, "bodyweight_reps");
  assert.equal(app.byId(`library-routine-duration-${timed}`).value, "45");
  const picker = app.openForRoutine();
  assert.deepEqual(await picker.search(historicalName), []);
  assert.equal(app.writes.length, 0);
  picker.dialog.close();
});

test("the builder saves optional timed targets and lets the owner clear an old target on an incompatible exercise", async () => {
  const exercises = [
    { exerciseId: "timed-hold", sets: 2, reps: 60, pairedWithNext: true },
    { exerciseId: "retired-hold", sets: 1, reps: 10, durationSeconds: 30 },
    { exerciseId: "former-band-row", sets: 2, reps: 10, durationSeconds: 45 },
    { exerciseId: "press", sets: 2, reps: 12 }
  ];
  const app = await routineFixture(exercises, {
    trackingTypes: { "timed-hold": "time" }, retiredNames: { "retired-hold": "Historical floor hold" }
  });
  assert.equal(app.library.getExercise("retired-hold").name, "Historical floor hold");
  assert.equal(app.library.getExercise("retired-hold").archived, true);
  const picker = app.openForRoutine();
  assert.deepEqual(await picker.search("Historical floor hold"), []);
  picker.dialog.close();
  const durationFor = (id) => app.byId(`library-routine-duration-${id}`);
  const hold = durationFor("timed-hold");
  assert.equal(hold.value, "");
  assert.equal(hold.required, false);
  assert.equal(hold.min, "1");
  assert.equal(hold.max, "600");
  assert.equal(hold.step, "1");
  assert.equal(durationFor("press"), undefined);
  assert.equal(durationFor("retired-hold").value, "30");
  assert.equal(durationFor("former-band-row").value, "45");

  hold.value = "75";
  hold.dispatch("input");
  for (const id of ["retired-hold", "former-band-row"]) {
    const target = durationFor(id);
    target.value = "";
    target.dispatch("input");
  }
  assert.equal(app.writes.length, 0);
  app.byId("library-save-plan").parent.parent.dispatch("submit", { preventDefault() {} });
  await finishLoading();
  assert.equal(app.writes.length, 1);
  assert.deepEqual(app.writes[0].routines[0].exercises, [
    { ...exercises[0], durationSeconds: 75 },
    { exerciseId: "retired-hold", sets: 1, reps: 10 },
    { exerciseId: "former-band-row", sets: 2, reps: 10 },
    exercises[3]
  ]);
  assert.equal(durationFor("retired-hold"), undefined);
  assert.equal(durationFor("former-band-row"), undefined);

  app.document.addEventListener = () => {};
  vm.runInContext(appScript("workouts.js"), app.context);
  const session = app.window.WorkoutPlan.sessionFor("monday", "2026-03-16");
  assert.equal(session.exercises[0].targetDurationSeconds, 75);
  assert.equal(session.exercises[0].dose, "2 × 1 min 15 s");
  assert.equal(session.exercises[0].pairedWithNext, true);
  assert(!Object.hasOwn(session.exercises[3], "targetDurationSeconds"));
  assert.equal(session.exercises[3].dose, "2 × 12");
});

test("the picker opens one named dialog, exposes text safely, and closes before returning the exercise", async () => {
  const app = fixture();
  const row = { id: "press", name: '<img src="fixture">', equipment: ["dumbbell"], primaryMuscles: ["pectoralis_major"] };
  let returned;
  const { dialog, query, results } = app.open((text) => {
    assert.equal(text, "");
    return [row];
  }, (exercise) => {
    assert.equal(dialog.open, false);
    assert.equal(dialog.isConnected, false);
    assert.equal(app.document.activeElement, app.opener);
    returned = exercise;
  });
  assert.equal(app.document.activeElement, query);
  assert.equal(dialog.attributes.get("aria-labelledby"), "quick-exercise-picker-title");
  assert.equal(app.open(() => { throw Error("already open"); }).dialog, dialog);
  await Promise.resolve();
  const [button] = results.children[0].children;
  assert.equal(button.children[0].textContent, row.name);
  assert.equal(button.children[1].textContent, "Dumbbell · Chest");
  button.dispatch("click");
  assert.equal(returned, row);
  assert.deepEqual(app.document.body.children, [app.opener]);
});

test("the replacement picker shows the curated variation before opening the phone keyboard", async () => {
  const app = fixture();
  const exercise = { id: "variant", name: "Incline push-up", swapVariation: "Easier", equipment: ["bench"] };
  const { dialog, query, results } = app.open(() => [exercise], undefined, { focusSearch: false });
  assert.equal(app.document.activeElement.id, "quick-exercise-picker-title");
  assert.equal(query.autofocus, false);
  await finishLoading();
  assert.equal(results.children[0].children[0].children[1].textContent, "Easier · Bench");
  dialog.close();
  assert.equal(app.document.activeElement, app.opener);
});

test("replacement recommendations observe equipment, logging measurements, and excluded exercises", async () => {
  const extras = ["match", "harder", "timed", "in-plan"].map((exerciseId) => ({ exerciseId, sets: 2, reps: 6 }));
  const app = await routineFixture(extras, { trackingTypes: { timed: "time" } });
  const profile = { equipment: [] };
  app.window.FitnessEquipmentProfiles = { supports: ({ id }) => id !== "harder" };
  app.window.FitnessExerciseRelations = { forExercise(id) {
    assert.equal(id, "band-row");
    return { easier: ["match", "in-plan"], alternatives: ["timed"], harder: ["harder"] };
  } };
  const source = app.library.getExercise("band-row");
  const excluded = new Set(["in-plan", source.id]);
  const find = (query, gear) => Array.from(app.library.exerciseSwapSearch(source, query, excluded, gear));

  const suggested = find("", profile);
  assert.equal(suggested[0].id, "match");
  assert.equal(suggested[0].swapVariation, "Easier");
  assert.equal(suggested.find(({ id }) => id === "harder")?.swapVariation, undefined);
  assert.deepEqual(find("Exercise 2", profile).map(({ id }) => id), ["harder"]);
  assert.ok(suggested.every(({ id }) => !["timed", "in-plan", source.id].includes(id)));

  assert.deepEqual(find("", undefined).slice(0, 2).map(({ id, swapVariation }) => [id, swapVariation]),
    [["match", "Easier"], ["harder", "Harder"]]);
  assert.equal(app.library.getExercise("match").swapVariation, undefined);
  assert.equal(app.writes.length, 0);
});

test("query changes debounce, late search responses are ignored, and empty results are announced", async () => {
  const app = fixture();
  let finishOld;
  const searches = [];
  const { close, query, status, results } = app.open((text) => {
    searches.push(text);
    if (!text) return new Promise((resolve) => { finishOld = resolve; });
    return [];
  });
  assert.equal(status.textContent, "Searching exercises…");
  assert.equal(status.attributes.get("role"), "status");
  query.value = "  first  ";
  query.dispatch("input");
  query.value = "  next  ";
  query.dispatch("input");
  assert.deepEqual(searches, [""]);
  app.flush();
  await Promise.resolve();
  assert.deepEqual(searches, ["", "next"]);
  assert.equal(status.textContent, "No exercises match your search.");
  assert.equal(results.attributes.get("aria-busy"), "false");
  finishOld([{ id: "prior", name: "Stale result" }]);
  await Promise.resolve();
  assert.equal(results.children.length, 0);
  close.dispatch("click");
  assert.equal(app.document.activeElement, app.opener);
});

test("an input can recover after a search error and a broad list stays bounded", async () => {
  const app = fixture();
  const hits = Array.from({ length: 28 }, (_, index) => ({ id: `row-${index}`, name: `Row ${index}` }));
  const { query, status, results } = app.open((text) => {
    if (!text) throw Error("fixture error");
    return hits;
  });
  assert.match(status.textContent, /Couldn’t load exercises/);
  query.value = "row";
  query.dispatch("keydown", { key: "Enter" });
  await Promise.resolve();
  assert.equal(results.children.length, 20);
  assert.match(status.textContent, /20 of 28/);
});

test("filters search the complete result set and cannot be overwritten by a stale response", async () => {
  const app = fixture();
  const other = Array.from({ length: 22 }, (_, index) => ({ id: `cable-${index}`, name: `Cable exercise ${index}`,
    equipmentGroup: "full_gym", difficulty: "advanced" }));
  const last = { id: "push-up", name: "Floor push-up", equipmentGroup: "bodyweight", difficulty: "beginner" };
  const hits = [...other, last];
  let settleFirst;
  let firstCall = true;
  const { controls, status, results } = app.open(() => {
    if (!firstCall) return hits;
    firstCall = false;
    return new Promise((resolve) => { settleFirst = resolve; });
  }, undefined, { filters: {
    equipmentGroups: { bodyweight: "Bodyweight", full_gym: "Full gym" },
    difficultyLevels: { beginner: "Beginner", advanced: "Advanced" }
  } });
  const [group, level] = controls.children.map(({ children }) => children[0]);
  group.value = "bodyweight";
  group.dispatch("change");
  await finishLoading();
  settleFirst(other);
  await finishLoading();
  assert.equal(results.children.length, 1);
  assert.equal(results.children[0].children[0].children[0].textContent, last.name);
  level.value = "advanced";
  level.dispatch("change");
  await finishLoading();
  assert.equal(status.textContent, "No exercises match these filters.");
});

test("Favorites only is opt-in and combines with search and every other picker filter before the result limit", async () => {
  const app = fixture();
  const prefix = Array.from({ length: 22 }, (_, index) => ({
    id: `row-${index}`, name: `Row ${index}`, equipmentGroup: "bodyweight", difficulty: "beginner"
  }));
  const exercise = (id, name, overrides) => ({ id, name, equipmentGroup: "bodyweight", difficulty: "beginner", ...overrides });
  const favorites = [
    exercise("match", "Floor drill"),
    exercise("no-gear", "Floor drill without gear access"),
    exercise("no-demo", "Floor drill without a demo"),
    exercise("hard", "Advanced floor drill", { difficulty: "advanced" }),
    exercise("full-gym", "Gym floor drill", { equipmentGroup: "full_gym" })
  ];
  const favoriteIds = new Set(favorites.map(({ id }) => id));
  const hits = [...prefix, ...favorites];
  const predicateCalls = [];
  let chosen;
  const { dialog, query, controls, status, results } = app.open(
    (text) => hits.filter(({ name }) => name.toLowerCase().includes(text)),
    (exercise) => { chosen = exercise; },
    { filters: {
      equipmentGroups: { bodyweight: "Bodyweight", full_gym: "Full gym" },
      difficultyLevels: { beginner: "Beginner", advanced: "Advanced" },
      availability: { name: "Home", includes: ({ id }) => id !== "no-gear" },
      detailedDemo: { label: "Detailed 3D only", includes: ({ id }) => id !== "no-demo" },
      favorited({ id }) {
        predicateCalls.push(id);
        return favoriteIds.has(id);
      }
    } }
  );
  const toggle = favoriteCheckbox(dialog);
  const names = () => results.children.map((row) => row.children[0].children[0].textContent);
  assert.notEqual(toggle.checked, true);
  await finishLoading();
  assert.equal(names().length, 20);
  assert.deepEqual(predicateCalls, []);
  toggle.focus();
  toggle.checked = true;
  toggle.dispatch("change");
  await finishLoading();
  assert.equal(app.document.activeElement, toggle);
  assert.deepEqual(names(), favorites.map(({ name }) => name));

  const [equipment, difficulty, filterToggles] = controls.children;
  equipment.children[0].value = "bodyweight";
  difficulty.children[0].value = "beginner";
  filterToggles.children[0].children[0].checked = true;
  formDemoCheckbox(dialog).checked = true;
  query.value = "floor";
  query.dispatch("input");
  app.flush();
  await finishLoading();
  assert.deepEqual(names(), ["Floor drill"]);

  query.value = "row";
  query.dispatch("input");
  app.flush();
  await finishLoading();
  assert.deepEqual(names(), []);
  assert.equal(status.getAttribute("role"), "status");
  assert.equal(status.textContent, "No favorite exercises match.");
  assert.equal(chosen, undefined);
  toggle.checked = false;
  toggle.dispatch("change");
  await finishLoading();
  assert.equal(names().length, 20);
  results.children[0].children[0].dispatch("click");
  assert.equal(chosen.id, "row-0");
  assert.equal(app.document.activeElement, app.opener);
});

test("Escape dismisses the picker from its search field and restores focus", () => {
  const app = fixture();
  const { dialog, query } = app.open(() => []);
  let prevented = false;
  const preventDefault = () => { prevented = true; };
  dialog.dispatch("keydown", { key: "Escape", isComposing: true, preventDefault });
  assert.equal(app.document.activeElement, query);
  assert.equal(dialog.open, true);
  assert.equal(prevented, false);
  dialog.dispatch("keydown", { key: "Escape", isComposing: false, preventDefault });
  assert.equal(dialog.open, false);
  assert.equal(prevented, true);
  assert.equal(app.document.activeElement, app.opener);
});
