"use strict";

(function (window) {
  const log = window.FitnessLog;
  const emptyDays = Object.freeze({});
  const emptyReadings = Object.freeze({ days: emptyDays, sleepStages: emptyDays });
  const coreLimits = { steps: 200_000, sleepMinutes: 1440 };
  const providers = { "healthkit": "Apple Health", "health-connect": "Health Connect" };
  const deviceId = /^[A-Za-z0-9_-]{22}$/;
  const localWeightFields = { weightKg: "weight", waistCm: "waist" };
  const sleepStages = Object.freeze({
    sleepLightMinutes: "Light", sleepDeepMinutes: "Deep", sleepRemMinutes: "REM", sleepAwakeMinutes: "Awake"
  });
  const sleepStageKeys = Object.keys(sleepStages);

  function knownReading(metric, reading) {
    const { value, provider } = reading;
    if (metric === "hrvRmssdMs" && provider !== "health-connect") return false;
    if (metric === "totalEnergyKcal" && (provider !== "health-connect" || !log.isTotalEnergyCoverage(reading))) return false;
    if (Object.hasOwn(coreLimits, metric)) {
      return Number.isInteger(value) && value >= 0 && value <= coreLimits[metric];
    }
    const limits = Object.hasOwn(log.healthObservationMetrics, metric) ? log.healthObservationMetrics[metric] : null;
    return limits && Number.isFinite(value) && value >= limits.min && value <= limits.max;
  }

  function displayObservation(metric, reading) {
    const { value, provider } = reading;
    const source = Object.hasOwn(providers, provider) ? providers[provider] : "Synced device";
    if (metric !== "totalEnergyKcal") return { value, source };
    const { coverageSeconds, reportingDaySeconds, fullDayFallback } = reading;
    const observation = { value, source, coverageSeconds, reportingDaySeconds };
    if (coverageSeconds < reportingDaySeconds && fullDayFallback?.coverageSeconds === reportingDaySeconds &&
        fullDayFallback.reportingDaySeconds === reportingDaySeconds && knownReading(metric, fullDayFallback)) {
      observation.fullDayFallback = {
        value: fullDayFallback.value, source, coverageSeconds: reportingDaySeconds, reportingDaySeconds
      };
    }
    return observation;
  }

  function canonicalZone(zone) {
    return new Intl.DateTimeFormat("en", { timeZone: zone }).resolvedOptions().timeZone;
  }

  function sleepStageBundle(metrics) {
    const observations = sleepStageKeys.map((key) => metrics[key]);
    const first = observations[0];
    if (!first || !Object.hasOwn(providers, first.provider) || typeof first.deviceId !== "string" ||
        !Number.isSafeInteger(first.sequence) || !Number.isSafeInteger(first.revision) ||
        !observations.every((reading) => reading && Number.isInteger(reading.value) && reading.value >= 0 &&
          reading.provider === first.provider && reading.deviceId === first.deviceId &&
          reading.sequence === first.sequence && reading.revision === first.revision)) return null;
    if (observations.reduce((sum, { value }) => sum + value, 0) > 1500) return null;
    return {
      source: providers[first.provider],
      minutes: Object.fromEntries(observations.map(({ value }, index) => [sleepStageKeys[index], value]))
    };
  }

  function dailyObservations(body, { start, end, zone }) {
    if (!body || !Number.isSafeInteger(body.revision) || body.revision < 0 || !body.days
        || typeof body.days !== "object" || typeof body.timezone !== "string"
        || canonicalZone(body.timezone) !== canonicalZone(zone)) {
      throw new Error("Invalid health data response.");
    }
    const result = { days: {}, sleepStages: {} };
    for (const [date, metrics] of Object.entries(body.days)) {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || date < start || date > end || !metrics || typeof metrics !== "object") continue;
      const stages = sleepStageBundle(metrics);
      if (stages) result.sleepStages[date] = stages;
      const measured = Object.entries(metrics).filter(([metric, reading]) => reading && knownReading(metric, reading))
        .map(([metric, reading]) => [metric, displayObservation(metric, reading)]);
      if (measured.length) result.days[date] = Object.fromEntries(measured);
    }
    return result;
  }

  function gapReadings(entry = {}, measurements = {}) {
    return Object.entries(measurements).filter(([metric]) => {
      if (Object.hasOwn(coreLimits, metric)) return entry[metric] == null;
      const manualField = localWeightFields[metric];
      return (!manualField || entry[manualField] == null) && entry.health?.[metric] == null;
    });
  }

  function presentationRecords(records, days, showMetric = () => true) {
    let presentation;
    for (const [date, readings] of Object.entries(days)) {
      const entry = records[date] ?? {};
      const gaps = gapReadings(entry, readings).filter(([metric]) => metric !== "totalEnergyKcal" && showMetric(metric));
      if (!gaps.length) continue;
      presentation ??= { ...records };
      const projected = { ...entry };
      const health = { ...entry.health };
      for (const [metric, { value }] of gaps) {
        if (Object.hasOwn(coreLimits, metric)) projected[metric] = value;
        else health[metric] = value;
      }
      if (Object.keys(health).length) projected.health = health;
      presentation[date] = projected;
    }
    return presentation ?? records;
  }

  function recordedTotalEnergyDays(days) {
    return Object.fromEntries(Object.entries(days).flatMap(([date, { totalEnergyKcal }]) =>
      totalEnergyKcal ? [[date, totalEnergyKcal]] : []));
  }

  function sourcePreference(choice) {
    if (typeof choice !== "string") return {};
    if (Object.hasOwn(providers, choice)) return { preferProvider: choice };
    return deviceId.test(choice) ? { preferDevice: choice } : {};
  }

  function createDeviceSources(request, onChange) {
    let choices = [];
    let pending;
    let receivedAt = -Infinity;

    function update(next) {
      if (choices.length === next.length && choices.every(({ value, label }, index) =>
        value === next[index].value && label === next[index].label)) return;
      choices = next;
      onChange(choices);
    }

    function cancel() {
      const active = pending;
      pending = undefined;
      active?.abort();
    }

    function invalidate() {
      cancel();
      receivedAt = -Infinity;
    }

    async function refresh() {
      if (pending || receivedAt > Date.now() - 30_000) return;
      const active = new AbortController();
      pending = active;
      const timeout = window.setTimeout(() => active.abort(), 12_000);
      try {
        const response = await request("./api/health-devices", {
          signal: active.signal, credentials: "same-origin", cache: "no-store"
        });
        if ([401, 403, 404].includes(response.status)) {
          if (pending === active) update([]);
          return;
        }
        if (!response.ok) return;
        const { devices } = await response.json();
        if (pending !== active || !Array.isArray(devices)) return;
        const options = new Map();
        for (const device of devices) {
          if (typeof device?.deviceId !== "string" || !deviceId.test(device.deviceId) ||
              !Object.hasOwn(providers, device.provider) ||
              (device.hasReadings !== true && !(device.hasReadings === undefined && typeof device.lastSync === "string"))) continue;
          const value = device.deviceId;
          const revoked = typeof device.revokedAt === "string" ? " · revoked" : "";
          options.set(value, { value, label: `${providers[device.provider]} · ${value.slice(-6)}${revoked}` });
        }
        update([...options.values()]);
      } catch {
        // Keep any already loaded device choices when the server is temporarily unreachable.
      } finally {
        window.clearTimeout(timeout);
        if (pending === active) {
          pending = undefined;
          receivedAt = Date.now();
        }
      }
    }

    return {
      refresh, cancel, invalidate,
      clear() {
        invalidate();
        update([]);
      }
    };
  }

  function createReader(request, onChange) {
    let state;
    let pending;

    function providerFor({ preferProvider }) {
      return typeof preferProvider === "string" && Object.hasOwn(providers, preferProvider) ? preferProvider : "";
    }

    function deviceFor({ preferDevice }) {
      return typeof preferDevice === "string" && deviceId.test(preferDevice) ? preferDevice : "";
    }

    function key(range) {
      return JSON.stringify([range.start, range.end, range.zone, providerFor(range), deviceFor(range)]);
    }

    function cancel() {
      const old = pending;
      pending = undefined;
      if (old) old.controller.abort();
    }

    function clear() {
      cancel();
      state = undefined;
    }

    function current(range) {
      if (!range) return emptyReadings;
      const rangeKey = key(range);
      return state?.key === rangeKey ? state : { ...emptyReadings, loading: pending?.key === rangeKey };
    }

    function refresh(range) {
      if (!range) {
        cancel();
        return;
      }
      const rangeKey = key(range);
      if (pending?.key === rangeKey) return;
      cancel();
      if ((current(range).receivedAt ?? 0) > Date.now() - 30_000) return;
      const controller = new AbortController();
      const active = { key: rangeKey, controller };
      pending = active;

      const query = new URLSearchParams({ start: range.start, end: range.end });
      const provider = providerFor(range);
      const device = deviceFor(range);
      if (provider) query.set("preferProvider", provider);
      if (device) query.set("preferDevice", device);
      const timeout = window.setTimeout(() => controller.abort(), 12_000);
      return (async () => {
        try {
          const response = await request(`./api/health-data?${query}`, {
            signal: controller.signal, credentials: "same-origin", cache: "no-store"
          });
          if (response.status === 404) {
            if (pending === active) state = { key: rangeKey, ...emptyReadings, unsupported: true, receivedAt: Date.now() };
            return;
          }
          if (!response.ok) throw new Error("Unavailable");
          const readings = dailyObservations(await response.json(), range);
          if (pending !== active) return;
          state = { key: rangeKey, ...readings, receivedAt: Date.now() };
        } catch {
          if (pending !== active) return;
          state = { key: rangeKey, ...emptyReadings, error: true };
        } finally {
          window.clearTimeout(timeout);
          if (pending === active) {
            pending = undefined;
            onChange();
          }
        }
      })();
    }

    return { current, refresh, cancel, clear };
  }

  window.FitnessHealthView = {
    createReader, createDeviceSources, sourcePreference, dailyObservations, gapReadings, presentationRecords,
    recordedTotalEnergyDays, sleepStages
  };
})(window);
