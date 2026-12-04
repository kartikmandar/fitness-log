"use strict";

(function (window) {
  const maximumText = 10 * 1024 * 1024;
  const maximumRows = 100_000;
  const maximumFields = 100;
  const weekdays = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];
  const requiredNativeColumns = ["date", "slot", "exercise_id", "exercise_name", "set_index", "reps", "resistance",
    "load", "load_unit", "duration_seconds", "distance_meters", "set_type", "rpe", "setup"];
  const nativeColumns = [...requiredNativeColumns, "rir"];
  const supportedNativeColumns = [...nativeColumns, "side", "note", "planned_set_number"];
  const exerciseIdPattern = /^[a-z][a-z0-9-]{0,47}$/;
  const resistances = ["bodyweight", "band-1", "band-2", "band-3", "band-4", "band-5", "external-load"];
  const sides = new Set(["left", "right"]);
  const setTypes = new Map([
    ["normal", "work"], ["work", "work"], ["warmup", "warm-up"], ["warm-up", "warm-up"], ["w", "warm-up"],
    ["drop", "drop"], ["dropset", "drop"], ["drop-set", "drop"], ["d", "drop"], ["f", "failure"], ["failure", "failure"]
  ]);
  const hevyWeightColumns = [["weight_kg", "kg"], ["weight_lbs", "lb"], ["weight_lb", "lb"]];
  const hevyDistanceColumns = [["distance_km", "km"], ["distance_miles", "mi"], ["distance_meters", "m"]];
  const strongWeightColumns = [["weight", ""], ["weight (kg)", "kg"], ["weight (lbs)", "lb"], ["weight (lb)", "lb"]];
  const strongDistanceColumns = [["distance", ""], ["distance (m)", "m"], ["distance (meters)", "m"],
    ["distance (metres)", "m"], ["distance (km)", "km"], ["distance (mi)", "mi"], ["distance (miles)", "mi"]];
  const fitNotesAndroidColumns = ["date", "exercise", "category", "weight", "weight unit", "reps", "distance", "distance unit", "time"];
  const fitNotesIosColumns = ["date", "exercise", "category", "weight (kg)", "weight (lbs)", "reps", "distance",
    "distance unit", "time", "notes", "kind"];
  const weightUnits = new Map([["kg", "kg"], ["kilograms", "kg"], ["lb", "lb"], ["lbs", "lb"], ["pounds", "lb"]]);
  const distanceUnits = new Map([["m", "m"], ["meters", "m"], ["metres", "m"], ["km", "km"],
    ["kilometers", "km"], ["kilometres", "km"], ["mi", "mi"], ["miles", "mi"]]);
  const metersPerUnit = { m: [1n, 0], km: [1000n, 0], mi: [1609344n, 3], cm: [1n, 2],
    in: [254n, 4], ft: [3048n, 4], yd: [9144n, 4] };
  const formulaPrefix = /^(?:[\t\r\n]|[\s\u200b-\u200d]*[=+\-@＝＋－＠])/u;
  const noteFormulaPrefix = /^(?:[\p{Cc}\p{Cf}]|[\s\p{Cc}\p{Cf}]*[=+\-@＝＋－＠])/u;

  function headerDelimiter(text) {
    let commas = 0;
    let semicolons = 0;
    let seen = false;
    let quoted = false;
    for (const character of text) {
      if (character === '"') quoted = !quoted;
      if (!quoted) {
        if ((character === "\r" || character === "\n") && seen) break;
        if (character === ",") commas += 1;
        if (character === ";") semicolons += 1;
      }
      if (character.trim()) seen = true;
    }
    return semicolons > commas ? ";" : ",";
  }

  function readRows(text, delimiter) {
    const rows = [];
    let fields = [];
    let cell = "";
    let line = 1;
    let row = line;
    let quoted = false;
    let closed = false;
    function endCell() {
      fields.push(cell);
      if (fields.length > maximumFields) throw new Error("This CSV has too many columns.");
      cell = "";
      closed = false;
    }
    function endRow() {
      endCell();
      if (fields.some((value) => value.trim())) {
        rows.push({ row, fields });
        if (rows.length > maximumRows + 1) throw new Error("This CSV has more than 100,000 set rows.");
      }
      fields = [];
    }
    for (let cursor = 0; cursor < text.length; cursor += 1) {
      const character = text[cursor];
      if (character === "\r" || character === "\n") {
        const newline = character === "\r" && text[cursor + 1] === "\n" ? "\r\n" : character;
        if (quoted) cell += newline;
        else endRow();
        if (newline.length === 2) cursor += 1;
        line += 1;
        if (!quoted) row = line;
      } else if (quoted) {
        if (character !== '"') cell += character;
        else if (text[cursor + 1] === '"') {
          cell += '"';
          cursor += 1;
        } else {
          quoted = false;
          closed = true;
        }
      } else if (character === delimiter) {
        endCell();
      } else if (closed || (character === '"' && cell)) {
        throw new Error(`Invalid CSV quoting at line ${line}.`);
      } else if (character === '"') {
        quoted = true;
      } else {
        cell += character;
      }
    }
    if (quoted) throw new Error(`Unclosed CSV quote on line ${row}.`);
    if (fields.length || cell || closed) endRow();
    return rows;
  }

  function calendarDate(value) {
    if (!/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(value) || value.startsWith("0000")) {
      throw new Error("Use a valid YYYY-MM-DD workout date from year 0001 through 9999.");
    }
    const timestamp = new Date(`${value}T00:00:00.000Z`);
    if (!Number.isFinite(timestamp.getTime()) || timestamp.toISOString().slice(0, 10) !== value) {
      throw new Error("Use a valid YYYY-MM-DD workout date from year 0001 through 9999.");
    }
    return timestamp;
  }

  function monthKey(value) {
    return value.normalize("NFKD").replace(/[\p{M}.]/gu, "").toLowerCase();
  }

  // Hevy writes abbreviated local month names in its CSV exports.
  function monthNames() {
    const names = new Map();
    for (const locale of ["en", "it", "fr", "es", "de", "pt", "nl", "pl"]) {
      for (const month of ["short", "long"]) {
        const formatter = new Intl.DateTimeFormat(locale, { month, day: "numeric", timeZone: "UTC" });
        for (let index = 0; index < 12; index += 1) {
          const date = new Date(Date.UTC(2024, index, 1));
          const label = formatter.formatToParts(date).find(({ type }) => type === "month").value;
          const key = monthKey(label);
          names.set(key, names.has(key) && names.get(key) !== index + 1 ? null : index + 1);
        }
      }
    }
    names.set("sept", 9);
    return names;
  }

  let localizedMonths;
  const twoDigits = (value) => String(value).padStart(2, "0");

  function workoutStart(value, hevy) {
    const iso = /^([0-9]{4}-[0-9]{2}-[0-9]{2})(?:[T ]([0-9]{2}):([0-9]{2})(?::([0-9]{2})(\.[0-9]{1,9})?)?(?:\s*(Z|[+-][0-9]{2}:?[0-9]{2}))?)?$/.exec(value);
    const local = hevy && !iso ? /^([0-9]{1,2})\.?\s+([\p{L}\p{M}.]+)\s+([0-9]{4}),?\s+([0-9]{1,2}):([0-9]{2})(?::([0-9]{2}))?(?:\s+(AM|PM))?$/iu.exec(value) : null;
    let date, hours, minutes, seconds, fraction = "", offset = "";
    if (iso) {
      [, date, hours, minutes, seconds, fraction = "", offset = ""] = iso;
    } else if (local) {
      localizedMonths ??= monthNames();
      const [, day, label, year, hour, minute, second, period] = local;
      const month = localizedMonths.get(monthKey(label));
      const clock = Number(hour);
      if (!month || (period && (clock < 1 || clock > 12))) throw new Error("The workout start date or time is unsupported.");
      date = `${year}-${twoDigits(month)}-${twoDigits(day)}`;
      hours = period ? clock % 12 + (period.toUpperCase() === "PM" ? 12 : 0) : clock;
      minutes = minute;
      seconds = second;
    } else {
      throw new Error("The workout start date or time is unsupported.");
    }
    const slot = weekdays[calendarDate(date).getUTCDay()];
    if (offset && offset !== "Z") {
      const digits = offset.replace(":", "");
      if (Number(digits.slice(1, 3)) > 23 || Number(digits.slice(3)) > 59) {
        throw new Error("The workout start time has an invalid offset.");
      }
      offset = `${digits.slice(0, 3)}:${digits.slice(3)}`;
    }
    if (Number(hours) > 23 || Number(minutes) > 59 || Number(seconds) > 59) {
      throw new Error("The workout start time is invalid.");
    }
    if (hours === undefined) return { date, slot, timestamp: date };
    fraction = fraction.replace(/0+$/, "").replace(/^\.$/, "");
    return { date, slot, timestamp: `${date}T${twoDigits(hours)}:${twoDigits(minutes)}:${twoDigits(seconds ?? 0)}${fraction}${offset}` };
  }

  function decimalParts(text) {
    if (text.length > 64) return null;
    const match = /^([+-]?)([0-9]*)(?:\.([0-9]*))?(?:e([+-]?[0-9]+))?$/i.exec(text);
    if (!match) return null;
    const [, sign, whole, fraction = "", exponent = "0"] = match;
    const digits = `${whole}${fraction}`;
    const power = Number(exponent);
    if (!digits || !Number.isInteger(power) || Math.abs(power) > 400) return null;
    const significant = digits.replace(/0+$/, "");
    if (!significant) return { coefficient: 0n, places: 0 };
    return {
      coefficient: BigInt(sign + significant),
      places: fraction.length - power - (digits.length - significant.length)
    };
  }

  function numberCell(value, label, decimalComma) {
    if (!value) return null;
    const text = decimalComma ? value.replace(",", ".") : value;
    const exact = decimalParts(text);
    const number = Number(text);
    const recorded = Number.isFinite(number) ? decimalParts(String(number)) : null;
    if (!exact || !recorded || exact.coefficient !== recorded.coefficient || exact.places !== recorded.places) {
      throw new Error(`${label} must be a supported number without rounding.`);
    }
    return { ...exact, number };
  }

  function quantity(cell, label, maximum, external) {
    if (cell === null || (external && cell.number === 0)) return undefined;
    if (!Number.isInteger(cell.number) || cell.number < 1 || cell.number > maximum) {
      throw new Error(`${label} is outside the supported whole-number range.`);
    }
    return cell.number;
  }

  function distanceMeters(cell, unit, external = false) {
    if (cell === null) return undefined;
    const [factor, factorPlaces] = metersPerUnit[unit];
    const places = cell.places + factorPlaces - 1;
    const divisor = 10n ** BigInt(Math.max(0, places));
    const scaled = cell.coefficient * factor * 10n ** BigInt(Math.max(0, -places));
    if (scaled < divisor || scaled > 10_000_000n * divisor) throw new Error("Distance is outside the supported range.");
    const remainder = scaled % divisor;
    if (!external && remainder) throw new Error("Native distance must be stored exactly in tenths of a meter.");
    // Vendor exports use different units and precision. Quantize once, half up, in Fitness Log's meter unit.
    const tenths = scaled / divisor + (remainder * 2n >= divisor ? 1n : 0n);
    return Number(tenths) / 10;
  }

  function parsedSetType(value) {
    if (!value) return "work";
    const type = setTypes.get(value.toLowerCase().replace(/[\s_]+/g, "-"));
    if (!type) throw new Error("The set type is unsupported.");
    return type;
  }

  function typedSet({ reps, duration, distance, resistance, load, unit, setType, rpe, setup, rir }) {
    if (reps === undefined && duration === undefined && distance === undefined) {
      throw new Error("A set needs positive reps, duration, or distance.");
    }
    if (load !== undefined || unit || resistance === "external-load") {
      if (load === undefined || load < 0 || load > 2500 || !["kg", "lb"].includes(unit)) {
        throw new Error("A recorded load needs kg or lb and a value from 0 to 2,500.");
      }
    }
    if (rpe !== undefined && (rpe < 1 || rpe > 10 || !Number.isInteger(rpe * 2))) {
      throw new Error("RPE must be from 1 to 10 in half-point steps.");
    }
    if (rir !== undefined) {
      if (!Number.isInteger(rir) || rir < 0 || rir > 10) throw new Error("RIR must be a whole number from 0 to 10.");
      if (reps === undefined) throw new Error("RIR requires recorded reps.");
    }
    if (setup && (setup.length > 120 || setup !== setup.trim())) {
      throw new Error("Setup must be saved text of up to 120 characters without leading or trailing whitespace.");
    }
    return {
      ...(reps !== undefined && { reps }), ...(duration !== undefined && { durationSeconds: duration }),
      ...(distance !== undefined && { distanceMeters: distance }), resistance,
      ...(load !== undefined && { load, unit }), ...(setup && { setup }),
      ...(setType !== "work" && { setType }), ...(rpe !== undefined && { rpe }), ...(rir !== undefined && { rir })
    };
  }

  function escapedSpreadsheetText(value, prefix = formulaPrefix) {
    return value.startsWith("'") || prefix.test(value) ? `'${value}` : value;
  }

  function originalSpreadsheetText(value, prefix = formulaPrefix) {
    const unescaped = value.slice(1);
    return value.startsWith("'") && escapedSpreadsheetText(unescaped, prefix) === value ? unescaped : value;
  }

  function checkedSide(value) {
    if (!sides.has(value)) throw new Error("Side must be left or right.");
    return value;
  }

  function nativeRow(values, raw) {
    const date = values("date");
    calendarDate(date);
    const slot = values("slot");
    if (!weekdays.includes(slot)) throw new Error("The workout slot must be a lowercase weekday.");
    const exerciseId = values("exercise_id");
    if (!exerciseIdPattern.test(exerciseId)) throw new Error("The exercise ID is invalid.");
    const exerciseName = originalSpreadsheetText(raw("exercise_name")) || exerciseId;
    const index = Number(values("set_index"));
    if (!/^[1-8]$/.test(values("set_index"))) throw new Error("Set index must be a whole number from 1 to 8.");
    const resistance = values("resistance");
    if (!resistances.includes(resistance)) throw new Error("The resistance is unsupported.");
    const setType = values("set_type") || "work";
    if (!["work", "warm-up", "drop", "failure"].includes(setType)) throw new Error("The set type is unsupported.");
    const side = values("side");
    const number = (column, label) => numberCell(values(column), label, false);
    const set = typedSet({
      reps: quantity(number("reps", "Reps"), "Reps", 99),
      duration: quantity(number("duration_seconds", "Duration"), "Duration", 86_400),
      distance: distanceMeters(number("distance_meters", "Distance"), "m"),
      resistance, load: number("load", "Load")?.number, unit: values("load_unit"), setType,
      setup: originalSpreadsheetText(raw("setup")), rpe: number("rpe", "RPE")?.number, rir: number("rir", "RIR")?.number
    });
    if (side) set.side = checkedSide(side);
    const noteCell = raw("note");
    if (noteCell) {
      const note = window.FitnessLog.cleanSetNote(originalSpreadsheetText(noteCell, noteFormulaPrefix));
      if (note !== undefined) set.note = note;
    }
    const plannedNumber = values("planned_set_number");
    if (plannedNumber) {
      if (!/^[1-8]$/.test(plannedNumber)) throw new Error("Planned set number must be a whole number from 1 to 8.");
      set.plannedSetNumber = Number(plannedNumber);
    }
    return { date, slot, exerciseName, exerciseId, index, set };
  }

  function measurement(values, columns, label, decimalComma) {
    let result = null;
    for (const [column, unit] of columns) {
      const cell = numberCell(values(column), label, decimalComma);
      if (!cell?.number) continue;  // Vendor exports use zero as a placeholder for unloaded or absent measurements.
      if (result) throw new Error(`${label} appears in multiple columns.`);
      result = { cell, unit };
    }
    return result;
  }

  function selectedUnit(measurement, declared, choice, units, label) {
    if (!measurement) return undefined;
    const normalized = units.get(declared.toLowerCase());
    if (declared && (!normalized || (measurement.unit && measurement.unit !== normalized))) {
      throw new Error(`The declared ${label} unit is unsupported or conflicts with its column.`);
    }
    const unit = measurement.unit || normalized || units.get(choice);
    if (unit) return unit;
    const error = new Error(`Choose the Strong ${label} unit used in this file.`);
    error.code = `strong-${label}-unit`;
    throw error;
  }

  function externalRow(values, format, decimalComma, options) {
    const hevy = format === "hevy";
    const exerciseName = values(hevy ? "exercise_title" : "exercise name");
    const order = values(hevy ? "set_index" : "set order");
    const numericOrder = /^[0-9]+$/.test(order) && Number.isSafeInteger(Number(order));
    if (!hevy && /^(?:rest timer|note)$/i.test(order)) throw new Error("This row contains a Strong timer or note instead of a set.");
    if (!exerciseName) throw new Error("A set needs an exercise name.");
    if (!numericOrder && (hevy || !order)) throw new Error("The set order is missing or invalid.");
    const orderType = numericOrder ? "work" : parsedSetType(order);
    const explicitType = values(hevy ? "set_type" : "set type");
    const setType = explicitType ? parsedSetType(explicitType) : orderType;
    if (!numericOrder && orderType !== setType) throw new Error("The set order conflicts with its recorded set type.");

    const { date, slot, timestamp } = workoutStart(values(hevy ? "start_time" : "date"), hevy);
    const sourceSession = JSON.stringify([timestamp, values(hevy ? "title" : "workout name"), hevy ? "" : values("workout #")]);
    const weight = measurement(values, hevy ? hevyWeightColumns : strongWeightColumns, "Weight", decimalComma);
    const distance = measurement(values, hevy ? hevyDistanceColumns : strongDistanceColumns, "Distance", decimalComma);
    if (weight?.cell.number < 0) throw new Error("A negative assistance or load value cannot be saved as a Fitness Log set.");
    if (weight?.cell.number > 2500) throw new Error("The recorded load exceeds the supported range.");
    if (distance?.cell.number < 0) throw new Error("The recorded distance cannot be negative.");
    const unit = selectedUnit(weight, values("weight unit"), options.strongWeightUnit, weightUnits, "weight");
    const distanceUnit = selectedUnit(distance, values("distance unit"), options.strongDistanceUnit, distanceUnits, "distance");
    const number = (column, label) => numberCell(values(column), label, decimalComma);
    const reps = number("reps", "Reps");
    if (reps?.number === 0 && setType === "failure") throw new Error("Fitness Log cannot store a zero-rep failure set.");
    const set = typedSet({
      reps: quantity(reps, "Reps", 99, true),
      duration: quantity(number(hevy ? "duration_seconds" : "seconds", "Duration"), "Duration", 86_400, true),
      distance: distance ? distanceMeters(distance.cell, distanceUnit, true) : undefined,
      resistance: weight ? "external-load" : "bodyweight", load: weight?.cell.number, unit, setType,
      rpe: number("rpe", "RPE")?.number
    });
    return { date, slot, exerciseName, sourceSession, set };
  }

  function fitNotesDuration(value) {
    if (!value) return undefined;
    const time = /^(?:([0-9]{1,2}):)?([0-9]{1,2}):([0-5][0-9])$/.exec(value);
    if (!time || (time[1] !== undefined && Number(time[2]) > 59)) {
      throw new Error("FitNotes set time must use MM:ss or HH:MM:ss.");
    }
    const seconds = Number(time[1] ?? 0) * 3600 + Number(time[2]) * 60 + Number(time[3]);
    return quantity({ number: seconds }, "Duration", 86_400, true);
  }

  function fitNotesIdentity(values) {
    const date = values("date");
    const slot = weekdays[calendarDate(date).getUTCDay()];
    const exerciseName = values("exercise");
    if (!exerciseName) throw new Error("A set needs an exercise name.");
    const sourceCategory = values("category");
    // FitNotes identifies workouts by date. Category describes an exercise, not a workout.
    return { date, slot, exerciseName, sourceCategory, sourceExercise: JSON.stringify([exerciseName, sourceCategory]),
      sourceSession: date };
  }

  function fitNotesSet(values, ios, decimalComma) {
    const declaredWeightUnit = values("weight unit").toLowerCase();
    let unit = declaredWeightUnit === "kgs" ? "kg" : weightUnits.get(declaredWeightUnit);
    let weight = values("weight");
    if (ios) {
      const kg = values("weight (kg)");
      const lb = values("weight (lbs)");
      if (kg && lb) throw new Error("Both FitNotes weight columns are filled. Keep the one recorded weight and its unit.");
      weight = kg || lb;
      unit = kg ? "kg" : "lb";
    }
    const load = numberCell(weight, "Weight", decimalComma)?.number;
    if (load !== undefined && !unit) throw new Error("FitNotes weight needs an explicit kg or lb unit.");
    if (load < 0) throw new Error("A negative assistance or load value cannot be saved as a Fitness Log set.");

    const reps = quantity(numberCell(values("reps"), "Reps", decimalComma), "Reps", 99, true);
    const duration = fitNotesDuration(values("time"));
    const length = numberCell(values("distance"), "Distance", decimalComma);
    const distanceUnit = values("distance unit").toLowerCase();
    if (length?.number && !Object.hasOwn(metersPerUnit, distanceUnit)) {
      throw new Error("FitNotes distance needs an explicit m, km, cm, in, ft, yd, or mi unit.");
    }
    const distance = length?.number ? distanceMeters(length, distanceUnit, true) : undefined;
    if (ios) {
      const kind = values("kind").toLowerCase();
      if (!/^[wrdt]{1,4}$/.test(kind) || new Set(kind).size !== kind.length) {
        throw new Error("This FitNotes iOS row has an unsupported measurement kind.");
      }
      if ([["w", load], ["r", reps], ["d", distance], ["t", duration]].some(([letter, value]) =>
        value !== undefined && !kind.includes(letter))) {
        throw new Error("The FitNotes iOS kind conflicts with the row’s measurements.");
      }
    }
    return typedSet({ reps, duration, distance, resistance: load === undefined ? "bodyweight" : "external-load",
      load, unit: load === undefined ? undefined : unit, setType: "work" });
  }

  function groupKey({ date, slot, exerciseId, sourceExercise, exerciseName, sourceSession }) {
    return JSON.stringify([date, slot, exerciseId ?? sourceExercise ?? exerciseName, sourceSession]);
  }

  function hasDuplicatePlannedNumbers(sets) {
    const planned = sets.flatMap(({ plannedSetNumber }) => plannedSetNumber === undefined ? [] : [plannedSetNumber]);
    return new Set(planned).size !== planned.length;
  }

  function parse(text, options = {}) {
    if (typeof text !== "string") throw new Error("Choose a text CSV export.");
    if (text.length > maximumText) throw new Error("This CSV exceeds the 10 MiB text limit.");
    const source = text.replace(/^\ufeff/, "");
    const delimiter = headerDelimiter(source);
    const [header, ...rows] = readRows(source, delimiter);
    if (!header) throw new Error("The CSV contains no header.");
    const names = header.fields.map((name) => name.trim().toLowerCase().replace(/\s+/g, " "));
    const columns = new Map(names.map((name, index) => [name, index]));
    if (columns.size !== names.length || columns.has("")) throw new Error("The CSV has blank or duplicate column names.");
    const includes = (...required) => required.every((name) => columns.has(name));
    const matches = (required) => names.length === required.length && includes(...required);
    let format;
    if (includes(...requiredNativeColumns) && names.every((name) => supportedNativeColumns.includes(name))) {
      format = "fitness-log";
    } else if (includes("title", "start_time", "exercise_title", "set_index")) format = "hevy";
    else if (includes("date", "workout name", "exercise name", "set order")) format = "strong";
    else if (matches(fitNotesIosColumns)) format = "fitnotes-ios";
    else if (matches(fitNotesAndroidColumns) || matches([...fitNotesAndroidColumns, "comment"])) format = "fitnotes-android";
    else throw new Error("Use a workout CSV from Fitness Log, Hevy, Strong, or FitNotes.");

    const grouped = new Map();
    const issues = [];
    const fitNotesIos = format === "fitnotes-ios";
    const fitNotes = fitNotesIos || format === "fitnotes-android";
    const decimalComma = delimiter === ";";
    const seenFitNotes = new Set();
    const repeatedFitNotes = new Set();
    let previousFitNotesGroup;
    for (const { row, fields } of rows) {
      try {
        if (fields.length !== names.length) throw new Error("This row has a different number of columns than its header.");
        const raw = (column) => fields[columns.get(column)] ?? "";
        const values = (column) => raw(column).trim();
        let parsedRow;
        let key;
        if (fitNotes) {
          const identity = fitNotesIdentity(values);
          key = groupKey(identity);
          if (key !== previousFitNotesGroup && seenFitNotes.has(key)) repeatedFitNotes.add(key);
          seenFitNotes.add(key);
          previousFitNotesGroup = key;
          parsedRow = { ...identity, set: fitNotesSet(values, fitNotesIos, decimalComma) };
        } else {
          parsedRow = format === "fitness-log" ? nativeRow(values, raw) : externalRow(values, format, decimalComma, options);
        }
        const { index, set, ...entry } = parsedRow;
        key ??= groupKey(entry);
        if (!grouped.has(key)) grouped.set(key, { entry, row, sets: new Map() });
        const target = grouped.get(key).sets;
        const position = index ?? target.size;
        if (target.has(position)) throw new Error("This exercise has a duplicate set index.");
        target.set(position, set);
      } catch (error) {
        issues.push({ row, message: error.message, ...(error.code && { code: error.code }) });
      }
    }
    const groups = [];
    for (const [key, { entry, row, sets }] of grouped) {
      const sortedSets = [...sets].sort(([first], [second]) => first - second).map(([, set]) => set);
      if (repeatedFitNotes.has(key)) {
        issues.push({ row, message: "This FitNotes exercise occurs in separate blocks on one date. Split the file using the original workouts and review again." });
      } else if (hasDuplicatePlannedNumbers(sortedSets)) {
        issues.push({ row, message: "This exercise has a duplicate planned set number." });
      } else {
        groups.push({ ...entry, sets: sortedSets });
      }
    }
    issues.sort((first, second) => first.row - second.row);
    return { format, groups, issues, rowCount: rows.length };
  }

  function encodeRow(fields) {
    return fields.map((value) => {
      const text = value == null ? "" : String(value);
      return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
    }).join(",");
  }

  function serialize(records, lookupExerciseName = (id) => id) {
    const includesSetField = (field) => Object.values(records).some((entry) => Object.values(entry?.workouts ?? {}).some((workout) =>
      Object.values(workout).some((sets) => sets.some((set) => Object.hasOwn(set, field)))));
    const withSide = includesSetField("side");
    const withNote = includesSetField("note");
    const withPlannedNumber = includesSetField("plannedSetNumber");
    const columns = [...nativeColumns, ...(withSide ? ["side"] : []), ...(withNote ? ["note"] : []),
      ...(withPlannedNumber ? ["planned_set_number"] : [])];
    const lines = [encodeRow(columns)];
    for (const date of Object.keys(records).sort()) {
      const { workouts = {}, quickWorkout } = records[date] ?? {};
      for (const [slot, exercises] of Object.entries(workouts).sort(([first], [second]) => weekdays.indexOf(first) - weekdays.indexOf(second))) {
        calendarDate(date);
        if (!weekdays.includes(slot)) throw new Error("The workout slot must be a lowercase weekday.");
        const names = new Map(quickWorkout?.slot === slot ? quickWorkout.exercises.map(({ exerciseId, name }) => [exerciseId, name]) : []);
        for (const exerciseId of Object.keys(exercises).sort()) {
          if (!exerciseIdPattern.test(exerciseId)) throw new Error("The exercise ID is invalid.");
          if (hasDuplicatePlannedNumbers(exercises[exerciseId])) throw new Error("This exercise has a duplicate planned set number.");
          const name = names.get(exerciseId) ?? lookupExerciseName(exerciseId);
          const exerciseName = escapedSpreadsheetText(typeof name === "string" && name ? name : exerciseId);
          exercises[exerciseId].forEach((set, index) => {
            const fields = [
              date, slot, exerciseId, exerciseName, index + 1, set.reps, set.resistance, set.load, set.unit,
              set.durationSeconds, set.distanceMeters, set.setType, set.rpe, escapedSpreadsheetText(set.setup ?? ""), set.rir
            ];
            if (withSide) fields.push(Object.hasOwn(set, "side") ? checkedSide(set.side) : undefined);
            if (withNote) {
              const note = window.FitnessLog.cleanSetNote(set.note);
              fields.push(escapedSpreadsheetText(note ?? "", noteFormulaPrefix));
            }
            if (withPlannedNumber) fields.push(set.plannedSetNumber);
            // Validate exported rows with the same rules as their native import.
            const cell = (column) => String(fields[columns.indexOf(column)] ?? "");
            nativeRow((column) => cell(column).trim(), cell);
            lines.push(encodeRow(fields));
          });
        }
      }
    }
    return `${lines.join("\r\n")}\r\n`;
  }

  window.FitnessWorkoutCsv = { parse, serialize };
})(window);
