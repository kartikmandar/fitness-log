"use strict";

window.AppleHealthImport = (() => {
  const STEP_TYPE = "HKQuantityTypeIdentifierStepCount";
  const SLEEP_TYPE = "HKCategoryTypeIdentifierSleepAnalysis";
  const MINDFUL_TYPE = "HKCategoryTypeIdentifierMindfulSession";
  const QUANTITY_PREFIX = "HKQuantityTypeIdentifier";
  const ASLEEP = new Set(["Asleep", "AsleepUnspecified", "AsleepCore", "AsleepDeep", "AsleepREM"]);
  const MAX_XML_BYTES = 1024 ** 3;
  const MAX_DIRECTORY_BYTES = 16 * 1024 ** 2;
  const MAX_RECORD_TAG = 16384;
  const HOUR = 3600000;
  const DAY = 24 * HOUR;
  const MINUTE = 60000;
  const ENERGY = { kcal: 1, cal: 0.001, kj: 1 / 4.184, j: 1 / 4184 };
  const TIME = { min: 1, s: 1 / 60, h: 60, hr: 60 };
  const DISTANCE = { km: 1, m: 0.001, mi: 1.609344, yd: 0.0009144, ft: 0.0003048 };
  const MASS = { kg: 1, g: 0.001, lb: 0.45359237, lbs: 0.45359237, st: 6.35029318, oz: 0.028349523125 };
  const GRAMS = { kg: 1000, g: 1, mg: 0.001, mcg: 0.000001, μg: 0.000001, lb: 453.59237, oz: 28.349523125 };
  const MILLIGRAMS = { g: 1000, mg: 1, mcg: 0.001, μg: 0.001, µg: 0.001, ug: 0.001 };
  const MICROGRAMS = { g: 1_000_000, mg: 1000, mcg: 1, μg: 1, µg: 1, ug: 1 };
  const LENGTH = { m: 100, cm: 1, mm: 0.1, in: 2.54, ft: 30.48 };
  const VOLUME = { ml: 1, l: 1000, floz: 29.5735295625, flozus: 29.5735295625 };
  const RATE = { "count/min": 1, "1/min": 1, bpm: 1 };
  const PERCENT = { "%": 1, fraction: 100 };
  const PRESSURE = { mmhg: 1, kpa: 7.500616827 };
  const AUDIO = { dbaspl: 1, dba: 1, db: 1 };
  const TEMP = { degc: 1, "°c": 1, degf: (f) => (f - 32) * 5 / 9, "°f": (f) => (f - 32) * 5 / 9 };
  const QUANTITIES = Object.fromEntries(Object.entries({
    ActiveEnergyBurned: ["activeEnergyKcal", ENERGY, "deviceTotal"],
    BasalEnergyBurned: ["restingEnergyKcal", ENERGY, "deviceTotal"],
    AppleExerciseTime: ["exerciseMinutes", TIME, "deviceTotal"],
    AppleStandTime: ["standMinutes", TIME, "deviceTotal"],
    FlightsClimbed: ["flightsClimbed", { count: 1 }, "deviceTotal"],
    DistanceWalkingRunning: ["walkRunKm", DISTANCE, "deviceTotal"],
    DistanceCycling: ["cyclingKm", DISTANCE, "deviceTotal"],
    DistanceSwimming: ["swimmingKm", DISTANCE, "deviceTotal"],
    HeartRate: ["heartRateBpm", RATE, "average"],
    RestingHeartRate: ["restingHeartRateBpm", RATE, "average"],
    WalkingHeartRateAverage: ["walkingHeartRateBpm", RATE, "average"],
    HeartRateVariabilitySDNN: ["heartRateVariabilityMs", { ms: 1, s: 1000 }, "average"],
    RespiratoryRate: ["respiratoryRate", RATE, "average"],
    OxygenSaturation: ["bloodOxygenPct", PERCENT, "average"],
    VO2Max: ["cardioFitness", { "ml/min·kg": 1, "ml/(kg*min)": 1, "ml/(min*kg)": 1, "ml/min/kg": 1, "ml/kg/min": 1 }, "average"],
    BloodPressureSystolic: ["systolicMmHg", PRESSURE, "average"],
    BloodPressureDiastolic: ["diastolicMmHg", PRESSURE, "average"],
    BloodGlucose: ["bloodGlucoseMgDl", { "mg/dl": 1, "mmol/l": 18.01559 }, "average"],
    BodyTemperature: ["bodyTempC", TEMP, "average"],
    AppleSleepingWristTemperature: ["wristTempC", TEMP, "average"],
    BodyMass: ["weightKg", MASS, "latest"],
    BodyMassIndex: ["bmi", { count: 1, "kg/m2": 1, "kg/m^2": 1, "kg/m²": 1 }, "latest"],
    BodyFatPercentage: ["bodyFatPct", PERCENT, "latest"],
    LeanBodyMass: ["leanMassKg", MASS, "latest"],
    WaistCircumference: ["waistCm", LENGTH, "latest"],
    DietaryWater: ["waterMl", VOLUME, "total"],
    DietaryEnergyConsumed: ["dietaryEnergyKcal", ENERGY, "total"],
    DietaryCarbohydrates: ["carbohydrateG", GRAMS, "total"],
    DietaryProtein: ["proteinG", GRAMS, "total"],
    DietaryFatTotal: ["fatG", GRAMS, "total"],
    DietaryFiber: ["fiberG", GRAMS, "total"],
    DietarySugar: ["sugarG", GRAMS, "total"],
    DietarySodium: ["sodiumMg", MILLIGRAMS, "total"],
    DietaryCaffeine: ["caffeineMg", MILLIGRAMS, "total"],
    DietaryVitaminD: ["vitaminDUg", MICROGRAMS, "total"],
    DietaryVitaminB12: ["vitaminB12Ug", MICROGRAMS, "total"],
    DietaryIron: ["ironMg", MILLIGRAMS, "total"],
    DietaryCalcium: ["calciumMg", MILLIGRAMS, "total"],
    EnvironmentalAudioExposure: ["environmentalAudioDb", AUDIO, "average"],
    HeadphoneAudioExposure: ["headphoneAudioDb", AUDIO, "average"]
  }).map(([type, definition]) => [QUANTITY_PREFIX + type, definition]));
  const READ_ATTRIBUTES = new Set(["type", "value", "unit", "startDate", "endDate", "sourceName", "device", "duration", "durationUnit", "workoutActivityType"]);
  const utf8 = new TextDecoder("utf-8", { fatal: true });

  function zipError() {
    return new Error("This ZIP could not be read. In Files, unzip it and select export.xml instead.");
  }

  async function bytes(blob, start, end) {
    return new DataView(await blob.slice(start, end).arrayBuffer());
  }

  async function healthXML(file) {
    const signature = await bytes(file, 0, 4);
    if (signature.byteLength < 4 || signature.getUint32(0, true) !== 0x04034b50) {
      if (/\.zip$/i.test(file.name || "")) throw zipError();
      return { stream: file.stream(), length: file.size };
    }

    const tailOffset = Math.max(0, file.size - 65557);
    const tail = await bytes(file, tailOffset, file.size);
    let end = tail.byteLength - 22;
    while (end >= 0 && (tail.getUint32(end, true) !== 0x06054b50
      || end + 22 + tail.getUint16(end + 20, true) !== tail.byteLength)) end -= 1;
    if (end < 0 || tail.getUint16(end + 4, true) !== 0 || tail.getUint16(end + 6, true) !== 0) {
      throw zipError();
    }

    const entryCount = tail.getUint16(end + 10, true);
    const directoryLength = tail.getUint32(end + 12, true);
    const directoryOffset = tail.getUint32(end + 16, true);
    if (tail.getUint16(end + 8, true) !== entryCount || entryCount === 65535
      || directoryLength > MAX_DIRECTORY_BYTES || directoryOffset + directoryLength > tailOffset + end) {
      throw zipError();
    }

    const directory = await bytes(file, directoryOffset, directoryOffset + directoryLength);
    let cursor = 0;
    for (let entry = 0; entry < entryCount; entry += 1) {
      if (cursor + 46 > directoryLength || directory.getUint32(cursor, true) !== 0x02014b50) {
        throw zipError();
      }
      const nameLength = directory.getUint16(cursor + 28, true);
      const extraLength = directory.getUint16(cursor + 30, true);
      const commentLength = directory.getUint16(cursor + 32, true);
      const next = cursor + 46 + nameLength + extraLength + commentLength;
      if (next > directoryLength) throw zipError();
      const encodedName = new Uint8Array(directory.buffer, cursor + 46, nameLength);
      // ZIP filenames may be marked as CP437; the filename we need is ASCII in either encoding.
      const filename = new TextDecoder().decode(encodedName);
      if (/(^|\/)export\.xml$/i.test(filename)) {
        const flags = directory.getUint16(cursor + 8, true);
        const method = directory.getUint16(cursor + 10, true);
        const length = directory.getUint32(cursor + 24, true);
        const packedLength = directory.getUint32(cursor + 20, true);
        const offset = directory.getUint32(cursor + 42, true);
        if ((flags & 1) || ![0, 8].includes(method) || offset + 30 > directoryOffset) throw zipError();
        if (length > MAX_XML_BYTES) throw new Error("This Apple Health export is too large to import in the browser.");
        const local = await bytes(file, offset, offset + 30);
        if (local.getUint32(0, true) !== 0x04034b50 || local.getUint16(8, true) !== method
          || (local.getUint16(6, true) & 1)) throw zipError();
        const start = offset + 30 + local.getUint16(26, true) + local.getUint16(28, true);
        if (start + packedLength > directoryOffset) throw zipError();
        let stream = file.slice(start, start + packedLength).stream();
        if (method === 8) {
          try {
            stream = stream.pipeThrough(new DecompressionStream("deflate-raw"));
          } catch {
            throw zipError();
          }
        }
        return { stream, length };
      }
      cursor = next;
    }
    throw new Error("No export.xml was found. Choose the ZIP downloaded from Apple Health.");
  }

  function dateAtOffset(value) {
    const match = /^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2}(?:\.\d+)?)\s*(Z|[+-]\d{2}:?\d{2})$/.exec(value || "");
    if (!match) return NaN;
    const offset = match[3].replace(/^([+-]\d{2})(\d{2})$/, "$1:$2");
    return Date.parse(`${match[1]}T${match[2]}${offset}`);
  }

  function followingDay(date) {
    return new Date(Date.parse(`${date}T00:00:00Z`) + DAY).toISOString().slice(0, 10);
  }

  function localCalendar(timeZone) {
    const clock = new Intl.DateTimeFormat("en-GB", {
      timeZone, year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23"
    });
    const offsets = new Map();
    const boundaries = new Map();

    function exactOffset(time) {
      const second = Math.floor(time / 1000) * 1000;
      const parts = Object.fromEntries(clock.formatToParts(second).map(({ type, value }) => [type, value]));
      return Date.parse(`${parts.year.padStart(4, "0")}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}:${parts.second}Z`) - second;
    }

    function localTime(time) {
      const utcHour = Math.floor(time / HOUR) * HOUR;
      if (!offsets.has(utcHour)) {
        const first = exactOffset(utcHour);
        const last = exactOffset(utcHour + HOUR - 1);
        offsets.set(utcHour, first === last ? first : null);
      }
      return time + (offsets.get(utcHour) ?? exactOffset(time));
    }

    function boundary(date, hour) {
      const nominal = Date.parse(`${date}T00:00:00Z`) + hour * HOUR;
      if (boundaries.has(nominal)) return boundaries.get(nominal);
      const times = [-2 * DAY, 0, 2 * DAY].map((shift) => nominal + shift);
      const candidates = times.map((time) => nominal - exactOffset(time))
        .filter((time) => localTime(time) === nominal);
      let result = Math.min(...candidates);
      if (!Number.isFinite(result)) {
        // A clock advance can remove the boundary. Use the first instant after the gap.
        let [first, , last] = times;
        while (last - first > 1) {
          const middle = Math.floor((first + last) / 2);
          if (localTime(middle) >= nominal) last = middle;
          else first = middle;
        }
        result = last;
      }
      boundaries.set(nominal, result);
      return result;
    }

    function split(start, end, cutoff, visit) {
      while (start < end) {
        const date = new Date(localTime(start)).toISOString().slice(0, 10);
        const closingDate = start >= boundary(date, cutoff) ? followingDay(date) : date;
        const closing = boundary(closingDate, cutoff);
        const stop = Math.min(end, closing);
        if (!(stop > start)) throw new Error("An Apple Health record has an invalid date.");
        const label = cutoff === 0 ? date : new Date(localTime(closing)).toISOString().slice(0, 10);
        visit(label, start, stop);
        start = stop;
      }
    }

    return split;
  }

  function newDay(days, date) {
    if (!days.has(date)) days.set(date, { steps: [], sleep: [], mindful: [], metrics: {} });
    return days.get(date);
  }

  function readAttributes(tag) {
    const attributes = {};
    for (const match of tag.matchAll(/([\w:.-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')/g)) {
      const [, name, doubleQuoted, singleQuoted] = match;
      if (READ_ATTRIBUTES.has(name)) {
        attributes[name] = doubleQuoted ?? singleQuoted;
      }
    }
    return attributes;
  }

  function amount(raw, unit, scales) {
    if (!/^[+-]?\d+(?:\.\d+)?(?:e[+-]?\d+)?$/i.test(raw || "")) return NaN;
    const scalar = Number(raw);
    const key = (unit || "").toLowerCase().replace(/&middot;|&#183;/g, "·").replace(/[\s_]/g, "");
    if (!Object.hasOwn(scales, key)) return NaN;
    const scale = scales[key];
    return typeof scale === "function" ? scale(scalar) : scalar * scale;
  }

  function supportedValue(key, value) {
    const limits = window.FitnessLog?.healthMetrics?.[key];
    const min = limits?.min ?? (key === "wristTempC" ? -100 : 0);
    const max = limits?.max ?? 1e6;
    return Number.isFinite(value) && value >= min && value <= max;
  }

  function sourcePriority(attributes) {
    const source = `${attributes.device || ""} ${attributes.sourceName || ""}`;
    if (/apple\s*watch|model:\s*watch\b|hardware:\s*watch\d/i.test(source)) return 2;
    return /iphone/i.test(source) ? 1 : 0;
  }

  function duplicate(seen, attributes, type, start, end, value) {
    const key = JSON.stringify([type, attributes.workoutActivityType, start, end, value]);
    if (seen.has(key)) return true;
    seen.add(key);
    // Keep an exact-match window without retaining every sample in a years-long archive.
    if (seen.size > 4096) seen.delete(seen.values().next().value);
    return false;
  }

  function addMetric(day, key, mode, value, priority, start, end = start) {
    let metric = day.metrics[key];
    if (!metric) {
      metric = day.metrics[key] = { sum: 0, count: 0, priority, time: -Infinity };
    }
    if (mode === "latest") {
      if (start > metric.time || (start === metric.time && priority >= metric.priority)) {
        Object.assign(metric, { sum: value, count: 1, priority, time: start });
      }
      return;
    }
    // The export does not include Apple Health's source ordering. Preserve periods
    // covered by one device and choose a preferred sample only during overlaps.
    if (mode === "deviceTotal") {
      metric.intervals ??= [];
      metric.intervals.push({ start, end, rate: value / (end - start), priority });
      return;
    }
    metric.sum += value;
    if (mode === "average") metric.count += 1;
    else metric.count = 1;
  }

  function accumulate(tag, days, split, from, until, seen) {
    const workout = tag.startsWith("<Workout");
    const typeMatch = workout ? null : /\btype\s*=\s*(?:"([^"]+)"|'([^']+)')/.exec(tag);
    const type = typeMatch?.[1] || typeMatch?.[2];
    if (!workout && type !== STEP_TYPE && type !== SLEEP_TYPE && type !== MINDFUL_TYPE && !Object.hasOwn(QUANTITIES, type)) return;
    const attributes = readAttributes(tag);
    const start = dateAtOffset(attributes.startDate);
    const end = dateAtOffset(attributes.endDate);
    if (!Number.isFinite(start) || !Number.isFinite(end) || end < start || end - start > 7 * DAY || end < from || start > until) return;

    const finish = end === start ? end + 1 : end;
    const priority = sourcePriority(attributes);
    if (type === STEP_TYPE) {
      const count = /^\d+(?:\.\d+)?$/.test(attributes.value || "") ? Number(attributes.value) : NaN;
      if (!Number.isFinite(count) || count > 200000) return;
      // A point sample can occur with a manually entered step count.
      const rate = count / (finish - start);
      split(start, finish, 0, (day, first, last) => {
        newDay(days, day).steps.push({ start: first, end: last, rate, priority });
      });
    } else if (type === SLEEP_TYPE
      && ASLEEP.has((attributes.value || "").replace(/^HKCategoryValueSleepAnalysis/, ""))) {
      split(start, end, 12, (day, first, last) => newDay(days, day).sleep.push([first, last]));
    } else if (type === MINDFUL_TYPE) {
      split(start, end, 0, (day, first, last) => newDay(days, day).mindful.push([first, last]));
    } else if (workout) {
      const recordedDuration = amount(attributes.duration, attributes.durationUnit, TIME);
      const minutes = Number.isFinite(recordedDuration) ? recordedDuration : (end - start) / MINUTE;
      if (minutes < 0 || minutes > 7 * 1440 || duplicate(seen, attributes, "Workout", start, end, minutes)) return;
      split(start, start + 1, 0, (day) => addMetric(newDay(days, day), "workoutCount", "total", 1, priority, start));
      split(start, finish, 0, (day, first, last) => addMetric(
        newDay(days, day), "workoutMinutes", "total", minutes * (last - first) / (finish - start), priority, start
      ));
    } else if (Object.hasOwn(QUANTITIES, type)) {
      const [key, scales, mode] = QUANTITIES[type];
      const value = amount(attributes.value, attributes.unit, scales);
      const sampleKey = mode === "deviceTotal" ? `${type}:${priority}` : type;
      if (!supportedValue(key, value) || duplicate(seen, attributes, sampleKey, start, end, value)) return;
      if (mode === "average" || mode === "latest") {
        split(start, start + 1, 0, (day) => addMetric(newDay(days, day), key, mode, value, priority, start));
      } else {
        split(start, finish, 0, (day, first, last) => addMetric(
          newDay(days, day), key, mode, value * (last - first) / (finish - start), priority, first, last
        ));
      }
    }
  }

  function preferredSample(left, right) {
    return left.priority > right.priority || (left.priority === right.priority && left.rate > right.rate);
  }

  function pushSample(heap, value) {
    let index = heap.length;
    heap.push(value);
    while (index > 0) {
      const parent = Math.floor((index - 1) / 2);
      if (!preferredSample(value, heap[parent])) break;
      heap[index] = heap[parent];
      index = parent;
    }
    heap[index] = value;
  }

  function deleteHighest(heap) {
    const last = heap.pop();
    if (!heap.length) return;
    let index = 0;
    while (index * 2 + 1 < heap.length) {
      const left = index * 2 + 1;
      const right = left + 1;
      const child = right < heap.length && preferredSample(heap[right], heap[left]) ? right : left;
      if (!preferredSample(heap[child], last)) break;
      heap[index] = heap[child];
      index = child;
    }
    heap[index] = last;
  }

  function preferredIntervalTotal(samples) {
    samples.sort((left, right) => left.start - right.start);
    const heap = [];
    let current = samples[0].start;
    let index = 0;
    let count = 0;
    while (index < samples.length || heap.length) {
      while (index < samples.length && samples[index].start <= current) {
        pushSample(heap, samples[index]);
        index += 1;
      }
      while (heap.length && heap[0].end <= current) deleteHighest(heap);
      const nextStart = samples[index]?.start ?? Infinity;
      if (heap.length) {
        const until = Math.min(heap[0].end, nextStart);
        count += (until - current) * heap[0].rate;
        current = until;
      } else {
        current = nextStart;
      }
    }
    return count;
  }

  function dailySleep(intervals) {
    intervals.sort((left, right) => left[0] - right[0]);
    let coveredUntil = -Infinity;
    let total = 0;
    for (const [start, end] of intervals) {
      total += Math.max(0, end - Math.max(start, coveredUntil));
      coveredUntil = Math.max(coveredUntil, end);
    }
    return Math.min(1440, Math.round(total / MINUTE));
  }

  async function parse(file, { startDate, endDate, timeZone = window.FitnessLog?.timezone() || "UTC" } = {}) {
    if (!file || typeof file.stream !== "function" || file.size === 0) {
      throw new Error("Choose an Apple Health export ZIP or export.xml.");
    }
    const { stream, length } = await healthXML(file);
    if (length > MAX_XML_BYTES) {
      await stream.cancel();
      throw new Error("This Apple Health export is too large to import in the browser.");
    }

    const days = new Map();
    const seen = new Set();
    const splitCalendar = localCalendar(timeZone);
    const from = startDate ? Date.parse(`${startDate}T00:00:00Z`) - 2 * DAY : -Infinity;
    const until = endDate ? Date.parse(`${endDate}T00:00:00Z`) + 2 * DAY : Infinity;
    const split = (start, end, cutoff, visit) => splitCalendar(start, end, cutoff, (date, first, last) => {
      if ((!startDate || date >= startDate) && (!endDate || date <= endDate)) visit(date, first, last);
    });
    const reader = stream.getReader();
    const decoder = new TextDecoder("utf-8", { fatal: true });
    const record = /<(?:Record|Workout)(?=\s|>)(?:[^"'<>]|"[^"]*"|'[^']*')*>/g;
    let count = 0;
    let pending = "";
    let previousEnd = "";
    let hasRoot = false;
    let hasClose = false;
    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        count += value.byteLength;
        if (count > length) throw new Error("The Apple Health export was larger than expected.");
        const body = decoder.decode(value, { stream: true });
        const combined = previousEnd + body;
        hasRoot ||= /<HealthData(?=\s|>)/.test(combined);
        hasClose ||= /<\/HealthData\s*>/.test(combined);
        previousEnd = combined.slice(-24);
        const scan = pending + body;
        let last = 0;
        for (const match of scan.matchAll(record)) {
          accumulate(match[0], days, split, from, until, seen);
          last = match.index + match[0].length;
        }
        const leftover = scan.slice(last);
        const partial = leftover.search(/<(?:Record|Workout)(?=\s|$)/);
        pending = partial < 0 ? leftover.slice(-8) : leftover.slice(partial);
        if (pending.length > MAX_RECORD_TAG) throw new Error("An Apple Health record is too large to read.");
      }
      decoder.decode();
    } catch (error) {
      await reader.cancel().catch(() => {});
      if (error instanceof TypeError) throw new Error("The Apple Health export is invalid or could not be unzipped.");
      throw error;
    } finally {
      reader.releaseLock();
    }
    if (count !== length || !hasRoot || !hasClose) throw new Error("This does not appear to be a complete Apple Health export.");
    const entries = [];
    for (const [date, day] of days) {
      const health = {};
      for (const [key, { sum, count: samples, intervals }] of Object.entries(day.metrics)) {
        const total = intervals ? preferredIntervalTotal(intervals) : sum / samples;
        const value = Math.round(10000 * total) / 10000;
        if (supportedValue(key, value)) health[key] = value;
      }
      if (day.mindful.length) health.mindfulMinutes = dailySleep(day.mindful);
      const entry = {};
      if (day.steps.length) entry.steps = Math.min(200000, Math.round(preferredIntervalTotal(day.steps)));
      if (day.sleep.length) entry.sleepMinutes = dailySleep(day.sleep);
      if (Object.keys(health).length) entry.health = health;
      if (Object.keys(entry).length) entries.push([date, entry]);
    }
    if (!entries.length) throw new Error("No supported health records were found in this Apple Health export.");
    return Object.fromEntries(entries.sort(([left], [right]) => left.localeCompare(right)));
  }

  return { parse };
})();
