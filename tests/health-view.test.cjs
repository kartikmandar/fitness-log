"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function loadHealthView() {
  const context = vm.createContext({ window: { setTimeout, clearTimeout }, AbortController, URLSearchParams });
  for (const script of ["core.js", "health-view.js"]) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "app", script), "utf8"), context);
  }
  return context.window.FitnessHealthView;
}

const first = { start: "2026-03-01", end: "2026-03-06", zone: "America/New_York" };
const second = { start: "2026-03-07", end: "2026-03-13", zone: "America/New_York" };

function apiResponse(range, value) {
  return {
    ok: true, json: async () => ({
      revision: 1, timezone: "US/Eastern", days: {
        [range.start]: { steps: { value, provider: "healthkit" } }
      }
    })
  };
}

test("device data fills gaps without mutating journal entries or treating null as zero", () => {
  const view = loadHealthView();
  const day = first.start;
  const manual = Object.freeze({
    [day]: Object.freeze({
      steps: 0, sleepMinutes: null, weight: 75, notes: "My journal",
      health: Object.freeze({ heartRateBpm: 73, waistCm: 80, vitaminDUg: 0 })
    })
  });
  const { days } = view.dailyObservations({
    revision: 2, timezone: "US/Eastern", days: {
      [day]: {
        steps: { value: 4000, provider: "healthkit" },
        sleepMinutes: { value: 420, provider: "health-connect" },
        heartRateBpm: { value: 66, provider: "healthkit" },
        waterMl: { value: null, provider: "healthkit" },
        weightKg: { value: 76, provider: "health-connect" },
        activeEnergyKcal: { value: 0, provider: "health-connect" },
        distanceKm: { value: 3.4125, provider: "health-connect" },
        walkRunKm: { value: 1.75, provider: "healthkit" },
        waistCm: { value: 81, provider: "healthkit" },
        workoutMinutes: { value: 0, provider: "healthkit" },
        vitaminDUg: { value: 20, provider: "healthkit" },
        vitaminB12Ug: { value: 0, provider: "healthkit" },
        ironMg: { value: 7.5, provider: "health-connect" },
        calciumMg: { value: null, provider: "health-connect" },
        potassiumMg: { value: 400.25, provider: "health-connect" },
        magnesiumMg: { value: null, provider: "health-connect" },
        zincMg: { value: 0, provider: "healthkit" },
        vitaminCMg: { value: 100_001, provider: "healthkit" },
        personalDeviceName: { value: 10, provider: "healthkit" }
      },
      [second.start]: { sleepMinutes: { value: 360, provider: "healthkit" } }
    }
  }, first);

  const observed = view.presentationRecords(manual, days);
  assert.notStrictEqual(manual, observed);
  assert.equal(observed[day].steps, 0);
  assert.equal(observed[day].sleepMinutes, 420);
  assert.equal(observed[day].health.heartRateBpm, 73);
  assert.equal(observed[day].weight, 75);
  assert.equal(observed[day].health.waistCm, 80);
  assert.equal(observed[day].health.workoutMinutes, 0);
  assert.equal(observed[day].health.activeEnergyKcal, 0);
  assert.equal(observed[day].health.distanceKm, 3.4125);
  assert.equal(observed[day].health.walkRunKm, 1.75);
  assert.equal(observed[day].health.vitaminDUg, 0);
  assert.equal(observed[day].health.vitaminB12Ug, 0);
  assert.equal(observed[day].health.ironMg, 7.5);
  assert.equal(observed[day].health.calciumMg, undefined);
  assert.equal(observed[day].health.potassiumMg, 400.25);
  assert.equal(observed[day].health.magnesiumMg, undefined);
  assert.equal(observed[day].health.zincMg, 0);
  assert.equal(observed[day].health.vitaminCMg, undefined);
  assert.equal(observed[day].health.weightKg, undefined);
  assert.equal(observed[day].health.waterMl, undefined);
  assert.equal(observed[day].health.personalDeviceName, undefined);
  assert.equal(observed[second.start], undefined);
  assert.equal(manual[day].sleepMinutes, null);
  assert.equal(manual[day].health.workoutMinutes, undefined);
  assert.equal(manual[day].health.potassiumMg, undefined);
  assert.equal(days[day].zincMg.source, "Apple Health");
  assert.equal(days[day].sleepMinutes.source, "Health Connect");
  assert.equal(days[day].distanceKm.source, "Health Connect");
  assert.equal(days[day].walkRunKm.source, "Apple Health");
  assert.equal(Object.keys(days[day].sleepMinutes).sort().join(","), "source,value");
});

test("paired RMSSD readings never substitute for SDNN or enter the journal", () => {
  const view = loadHealthView();
  const journal = Object.freeze({
    [first.start]: Object.freeze({ health: Object.freeze({ heartRateVariabilityMs: 66 }) })
  });
  const { days } = view.dailyObservations({ revision: 3, timezone: "US/Eastern", days: {
    [first.start]: {
      hrvRmssdMs: { value: 42.375, provider: "health-connect" },
      heartRateVariabilityMs: { value: 59.125, provider: "healthkit" }
    },
    "2026-03-02": { hrvRmssdMs: { value: 1, provider: "health-connect" } },
    "2026-03-03": { heartRateVariabilityMs: { value: 64, provider: "healthkit" } },
    "2026-03-04": { hrvRmssdMs: { value: 50, provider: "healthkit" } },
    "2026-03-05": { hrvRmssdMs: { value: 0, provider: "health-connect" } },
    "2026-03-06": { hrvRmssdMs: { value: null, provider: "health-connect" } }
  } }, first);

  const projected = view.presentationRecords(journal, days);
  assert.equal(days[first.start].hrvRmssdMs.source, "Health Connect");
  assert.equal(days[first.start].heartRateVariabilityMs.source, "Apple Health");
  assert.equal(projected[first.start].health.hrvRmssdMs, 42.375);
  assert.equal(projected[first.start].health.heartRateVariabilityMs, 66);
  assert.equal(projected["2026-03-02"].health.heartRateVariabilityMs, undefined);
  assert.equal(projected["2026-03-03"].health.hrvRmssdMs, undefined);
  assert.deepEqual(Object.keys(days), [first.start, "2026-03-02", "2026-03-03"]);
  assert.equal(journal[first.start].health.hrvRmssdMs, undefined);
});

test("recorded total energy keeps zero, tiny positive amounts and exact reporting-day coverage in a separate chart input", () => {
  const view = loadHealthView();
  const journal = Object.freeze({ [first.start]: Object.freeze({ notes: "Existing journal" }) });
  const observation = (value, coverageSeconds, reportingDaySeconds, provider = "health-connect") => ({
    value, coverageSeconds, reportingDaySeconds, provider, deviceId: "paired-device", sequence: 10, revision: 12
  });
  const partial = "2026-03-02";
  const full = "2026-03-03";
  const { days } = view.dailyObservations({ revision: 12, timezone: "US/Eastern", days: {
    [first.start]: { totalEnergyKcal: observation(0, 90_000, 90_000) },
    [partial]: { totalEnergyKcal: observation(0.00001, 3661, 86_400), totalEnergyCoverageSeconds: observation(3661, 3661, 86_400) },
    [full]: { totalEnergyKcal: observation(1739.25, 82_800, 82_800) },
    "2026-03-04": { totalEnergyKcal: observation(1750, 86_400, 86_400, "healthkit") },
    "2026-03-05": { totalEnergyKcal: observation(125, 86_401, 86_400) },
    "2026-03-06": { activeEnergyKcal: { value: 420, provider: "health-connect" } },
  } }, first);

  assert.deepEqual(Object.keys(days), [first.start, partial, full, "2026-03-06"]);
  const total = view.recordedTotalEnergyDays(days);
  assert.deepEqual(Object.keys(total), [first.start, partial, full]);
  assert.deepEqual(JSON.parse(JSON.stringify(total[partial])), {
    value: 0.00001, source: "Health Connect", coverageSeconds: 3661, reportingDaySeconds: 86_400
  });
  assert.equal(total[first.start].value, 0);
  assert.equal(total[first.start].reportingDaySeconds, 90_000);
  assert.equal(total[full].reportingDaySeconds, 82_800);
  assert.equal(view.gapReadings(journal[partial], days[partial])[0][1].value, 0.00001);
  assert.equal(days[partial].totalEnergyCoverageSeconds, undefined);

  const projected = view.presentationRecords(journal, days);
  assert.strictEqual(projected[first.start], journal[first.start]);
  assert.equal(projected[partial], undefined);
  assert.equal(projected[full], undefined);
  assert.equal(projected["2026-03-06"].health.activeEnergyKcal, 420);
});

test("recorded total energy drops malformed observations while the rest of the response remains usable", () => {
  const view = loadHealthView();
  const range = { ...first, end: "2026-03-14" };
  const full = { value: 10, provider: "health-connect", coverageSeconds: 86_400, reportingDaySeconds: 86_400 };
  const invalid = [
    { coverageSeconds: undefined }, { coverageSeconds: 0 }, { coverageSeconds: 1.5 }, { coverageSeconds: "86400" },
    { reportingDaySeconds: undefined }, { reportingDaySeconds: 0 }, { reportingDaySeconds: 172_801 },
    { value: -1 }, { value: 100_001 }, { value: null }, { value: "10" }, { provider: "other-device" },
  ];
  const response = Object.fromEntries(invalid.map((fields, index) => [`2026-03-${String(index + 1).padStart(2, "0")}`, {
    totalEnergyKcal: { ...full, ...fields }, steps: { value: 10 + index, provider: "healthkit" }
  }]));
  const { days } = view.dailyObservations({ revision: 12, timezone: "US/Eastern", days: response }, range);
  assert.equal(Object.keys(days).length, invalid.length);
  assert.ok(Object.values(days).every(({ steps, totalEnergyKcal }) => steps && totalEnergyKcal === undefined));
  assert.deepEqual(Object.keys(view.recordedTotalEnergyDays(days)), []);
});

test("full-day fallback must cover the same reporting-day length with a valid Health Connect value", () => {
  const view = loadHealthView();
  const shortDay = { value: 500, coverageSeconds: 3599, reportingDaySeconds: 82_800, provider: "health-connect" };
  const full = { ...shortDay, value: 0, coverageSeconds: 82_800 };
  const candidates = [full, { ...full, coverageSeconds: 82_799 },
    { ...full, coverageSeconds: 86_400, reportingDaySeconds: 86_400 },
    { ...full, provider: "healthkit" }, { ...full, value: null }, { ...full, value: -1 }];
  const readings = Object.fromEntries(candidates.map((fullDayFallback, index) => [
    `2026-03-0${index + 1}`, { totalEnergyKcal: { ...shortDay, fullDayFallback } }
  ]));
  const { days } = view.dailyObservations({ revision: 1, timezone: "America/New_York", days: readings }, first);
  const actual = Object.values(days).map(({ totalEnergyKcal }) => totalEnergyKcal);
  assert(actual.every(({ value, coverageSeconds }) => value === 500 && coverageSeconds === 3599));
  assert.equal(actual[0].fullDayFallback.value, 0);
  assert.equal(actual[0].fullDayFallback.coverageSeconds, 82_800);
  assert(actual.slice(1).every(({ fullDayFallback }) => fullDayFallback === undefined));
});

test("sleep stages require a complete bundle from one revision and preserve recorded zeros outside journal fields", () => {
  const view = loadHealthView();
  const stageBundle = Object.fromEntries(Object.keys(view.sleepStages).map((field) => [field, {
    value: field === "sleepLightMinutes" ? 205 : 0,
    provider: "healthkit", deviceId: "paired-device", sequence: 10, revision: 12
  }]));
  const { days, sleepStages } = view.dailyObservations({
    revision: 12, timezone: "US/Eastern", days: {
      "2026-03-01": { ...stageBundle, sleepMinutes: { value: 430, provider: "health-connect" } },
      "2026-03-02": { ...stageBundle, sleepRemMinutes: { ...stageBundle.sleepRemMinutes, revision: 11 } },
      "2026-03-03": { ...stageBundle, sleepAwakeMinutes: { ...stageBundle.sleepAwakeMinutes, value: null } },
      "2026-03-04": { sleepLightMinutes: stageBundle.sleepLightMinutes },
      "2026-03-05": { ...stageBundle, sleepAwakeMinutes: { ...stageBundle.sleepAwakeMinutes, deviceId: "another-device" } },
      "2026-03-06": { ...stageBundle, sleepAwakeMinutes: { ...stageBundle.sleepAwakeMinutes, value: 1400 } },
      "2026-03-07": stageBundle
    }
  }, first);
  assert.deepEqual(Object.keys(sleepStages), ["2026-03-01"]);
  assert.deepEqual(Object.keys(days), ["2026-03-01"]);
  assert.equal(days[first.start].sleepMinutes.source, "Health Connect");
  assert.equal(sleepStages[first.start].source, "Apple Health");
  assert.equal(sleepStages[first.start].minutes.sleepLightMinutes, 205);
  assert.equal(sleepStages[first.start].minutes.sleepAwakeMinutes, 0);
  const manual = { [first.start]: { sleepMinutes: 390 } };
  assert.strictEqual(view.presentationRecords(manual, days), manual);
});

test("a stale delayed response cannot replace a newer week or an already cached week", async () => {
  const view = loadHealthView();
  const pending = [];
  let renders = 0;
  const reader = view.createReader((url, options) => new Promise((resolve) => {
    pending.push({ url, options, resolve });
  }), () => { renders += 1; });

  const previous = reader.refresh(first);
  const recent = reader.refresh(second);
  assert.match(pending[0].url, /start=2026-03-01&end=2026-03-06/);
  assert.equal(pending[0].options.signal.aborted, true);
  assert.equal(pending[1].options.credentials, "same-origin");
  pending[1].resolve(apiResponse(second, 7100));
  await recent;
  pending[0].resolve(apiResponse(first, 5100));
  await previous;
  assert.equal(reader.current(second).days[second.start].steps.value, 7100);
  assert.equal(Object.keys(reader.current(first).days).length, 0);
  assert.equal(renders, 1);

  const reloadingOld = reader.refresh(first);
  assert.equal(reader.refresh(second), undefined);
  assert.equal(pending[2].options.signal.aborted, true);
  pending[2].resolve(apiResponse(first, 5100));
  await reloadingOld;
  assert.equal(reader.current(second).days[second.start].steps.value, 7100);
  assert.equal(renders, 1);
});

test("clearing health data drops cached and in-flight readings and rechecks the same range", async () => {
  const view = loadHealthView();
  const pending = [];
  let renders = 0;
  const reader = view.createReader((_url, options) => new Promise((resolve) => {
    pending.push({ options, resolve });
  }), () => { renders += 1; });

  const prior = reader.refresh(first);
  pending[0].resolve(apiResponse(first, 5100));
  await prior;
  assert.equal(reader.current(first).days[first.start].steps.value, 5100);
  const inFlight = reader.refresh(second);
  reader.clear();
  assert.equal(pending[1].options.signal.aborted, true);
  assert.deepEqual(Object.keys(reader.current(first).days), []);
  const updated = reader.refresh(first);
  pending[2].resolve(apiResponse(first, 7100));
  await updated;
  pending[1].resolve(apiResponse(second, 8100));
  await inFlight;
  assert.equal(reader.current(first).days[first.start].steps.value, 7100);
  assert.deepEqual(Object.keys(reader.current(second).days), []);
  assert.equal(renders, 2);
});

test("switching source on the same week ignores stale results and keeps the selected source's fallback", async () => {
  const view = loadHealthView();
  const requests = [];
  let renders = 0;
  const reader = view.createReader((url, options) => new Promise((resolve) => {
    requests.push({ url, options, resolve });
  }), () => { renders += 1; });

  const day = first.start;
  const apple = { ...first, preferProvider: "healthkit" };
  const android = { ...first, preferProvider: "health-connect" };
  const defaultLoad = reader.refresh(first);
  const appleLoad = reader.refresh(apple);
  const androidLoad = reader.refresh(android);
  assert.doesNotMatch(requests[0].url, /preferProvider/);
  assert.match(requests[1].url, /start=2026-03-01&end=2026-03-06&preferProvider=healthkit$/);
  assert.match(requests[2].url, /start=2026-03-01&end=2026-03-06&preferProvider=health-connect$/);
  assert.equal(requests[0].options.signal.aborted, true);
  assert.equal(requests[1].options.signal.aborted, true);
  assert.equal(reader.current(android).loading, true);

  requests[2].resolve({
    ok: true, json: async () => ({
      revision: 1, timezone: "US/Eastern", days: {
        [day]: {
          steps: { value: 8100, provider: "health-connect" },
          sleepMinutes: { value: 420, provider: "healthkit" },
          weightKg: { value: null, provider: "health-connect" },
          ...Object.fromEntries(Object.keys(view.sleepStages).map((field) => [field, {
            value: field === "sleepRemMinutes" ? 45 : 0,
            provider: "healthkit", deviceId: "paired-device", sequence: 10, revision: 1
          }]))
        }
      }
    })
  });
  await androidLoad;
  requests[1].resolve(apiResponse(first, 5100));
  requests[0].resolve(apiResponse(first, 6100));
  await Promise.all([defaultLoad, appleLoad]);

  const { days, sleepStages } = reader.current(android);
  assert.equal(days[day].steps.source, "Health Connect");
  assert.equal(days[day].sleepMinutes.source, "Apple Health");
  assert.equal(sleepStages[day].source, "Apple Health");
  assert.equal(sleepStages[day].minutes.sleepRemMinutes, 45);
  const journal = { [day]: { steps: 0, health: { weightKg: 76 } } };
  const progress = view.presentationRecords(journal, days);
  assert.equal(progress[day].steps, 0);
  assert.equal(progress[day].sleepMinutes, 420);
  assert.equal(progress[day].health.weightKg, 76);
  assert.equal(journal[day].sleepMinutes, undefined);
  assert.equal(Object.keys(reader.current(first).days).length, 0);
  assert.equal(Object.keys(reader.current(apple).days).length, 0);
  assert.equal(renders, 1);
});

test("paired connections of the same provider use distinct cache keys and send a device preference", async () => {
  const view = loadHealthView();
  const requests = [];
  const reader = view.createReader((url, options) => new Promise((resolve) => {
    requests.push({ url, options, resolve });
  }), () => {});
  const idA = "abcdefghijklmnopQRstuv";
  const idB = "zyxwvutsrqponmlkJIhgfe";
  const a = { ...first, ...view.sourcePreference(idA) };
  const b = { ...first, ...view.sourcePreference(idB) };
  const old = reader.refresh(a);
  const selected = reader.refresh(b);
  assert.equal(requests[0].options.signal.aborted, true);
  assert.equal(requests[1].options.signal.aborted, false);
  assert.match(requests[0].url, new RegExp(`&preferDevice=${idA}$`));
  assert.match(requests[1].url, new RegExp(`&preferDevice=${idB}$`));
  assert.doesNotMatch(requests[1].url, /preferProvider/);
  requests[1].resolve(apiResponse(first, 7890));
  requests[0].resolve(apiResponse(first, 5432));
  await Promise.all([old, selected]);
  assert.equal(reader.current(b).days[first.start].steps.value, 7890);
  assert.deepEqual(Object.keys(reader.current(a).days), []);
  assert.deepEqual(Object.keys(reader.current(first).days), []);
  assert.equal(reader.refresh(b), undefined);
  assert.equal(view.sourcePreference("healthkit").preferProvider, "healthkit");
  assert.deepEqual(Object.keys(view.sourcePreference("malformed?device")), []);
});

test("Progress device options use retained readings and disregard cancelled or unauthorized discovery", async () => {
  const view = loadHealthView();
  const requests = [];
  const updates = [];
  const connected = "abcdefghijklmnopQRstuv";
  const retained = "zyxwvutsrqponmlkJIhgfe";
  const empty = "abcdefghijklmnopqrstuvwxyz".slice(0, 22);
  const device = (deviceId, provider, extra) => ({ deviceId, provider, ...extra });
  const response = (devices) => ({ ok: true, json: async () => ({ devices }) });
  const sources = view.createDeviceSources((url, options) => new Promise((resolve) => {
    requests.push({ url, options, resolve });
  }), (choices) => updates.push(Array.from(choices, ({ value, label }) => ({ value, label }))));

  const cancelled = sources.refresh();
  sources.cancel();
  const active = sources.refresh();
  assert.equal(requests[0].url, "./api/health-devices");
  assert.equal(requests[0].options.signal.aborted, true);
  assert.equal(requests[1].options.credentials, "same-origin");
  assert.equal(requests[1].options.cache, "no-store");
  requests[0].resolve(response([device(empty, "healthkit", { hasReadings: true })]));
  requests[1].resolve(response([
    device(connected, "healthkit", { hasReadings: true }),
    device(retained, "healthkit", { hasReadings: true, revokedAt: "2026-03-05T00:00:00Z" }),
    device(empty, "health-connect", { hasReadings: false, lastSync: "2026-03-05T00:00:00Z" }),
    device("unsafe?<option>", "healthkit", { hasReadings: true })
  ]));
  await Promise.all([cancelled, active]);
  assert.deepEqual(updates, [[
    { value: connected, label: "Apple Health · QRstuv" },
    { value: retained, label: "Apple Health · JIhgfe · revoked" }
  ]]);
  await sources.refresh();
  assert.equal(requests.length, 2);

  sources.invalidate();
  const temporary = sources.refresh();
  requests[2].resolve({ status: 503, ok: false });
  await temporary;
  assert.equal(updates.length, 1);

  sources.invalidate();
  const unauthorized = sources.refresh();
  requests[3].resolve({ status: 401, ok: false });
  await unauthorized;
  assert.deepEqual(updates.at(-1), []);
});

test("a missing legacy route does not advertise an unavailable synced reading", async () => {
  const view = loadHealthView();
  const requested = [];
  const reader = view.createReader(async (url) => {
    requested.push(url);
    return { status: 404, ok: false };
  }, () => {});

  await reader.refresh({ ...first, preferProvider: "unsupported" });
  assert.equal(reader.current(first).unsupported, true);
  assert.equal(reader.current(first).error, undefined);
  assert.deepEqual(requested, ["./api/health-data?start=2026-03-01&end=2026-03-06"]);
  assert.equal(reader.refresh(first), undefined);
});

test("a progress projection can display synced body measurements independently of other health data", () => {
  const view = loadHealthView();
  const day = first.start;
  const records = {};
  const readings = { [day]: {
    steps: { value: 4000, source: "Apple Health" },
    weightKg: { value: 72.3, source: "Apple Health" },
    waistCm: { value: 80.1, source: "Apple Health" }
  } };
  const bodyOnly = view.presentationRecords(records, readings, (metric) => ["weightKg", "waistCm"].includes(metric));
  assert.equal(bodyOnly[day].health.weightKg, 72.3);
  assert.equal(bodyOnly[day].health.waistCm, 80.1);
  assert.equal(bodyOnly[day].steps, undefined);
  assert.strictEqual(view.presentationRecords(records, readings, () => false), records);
  assert.equal(view.presentationRecords(records, readings)[day].steps, 4000);
});

test("an unavailable health feed leaves saved data usable", async () => {
  const view = loadHealthView();
  const reader = view.createReader(async () => ({ ok: false }), () => {});
  await reader.refresh(first);
  const journal = { [first.start]: { steps: 10 } };
  assert.equal(reader.current(first).error, true);
  assert.strictEqual(view.presentationRecords(journal, reader.current(first).days), journal);
});
