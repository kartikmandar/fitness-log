"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const context = vm.createContext({ window: {} });
for (const name of ["core.js", "workout-csv.js"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../../app", name), "utf8"), context, { filename: name });
}
const csv = context.window.FitnessWorkoutCsv;
const parse = (...inputs) => JSON.parse(JSON.stringify(csv.parse(...inputs)));

function sample(header, rows, delimiter = ",") {
  return [header, ...rows].map((row) => row.map((field) => `"${String(field).replaceAll('"', '""')}"`).join(delimiter)).join("\r\n");
}

// Column layouts from real Hevy and Strong exports. Set values below are synthetic.
// https://www.reddit.com/r/iosdev/comments/1xmw4wz/im_collecting_export_structures_of_workout_apps/
// https://github.com/DuarteSantos8/openGym/issues/302
const hevyHeader = "title,start_time,end_time,description,exercise_title,superset_id,exercise_notes,set_index,set_type,weight_kg,reps,distance_km,duration_seconds,rpe".split(",");
const strongHeader = "Date,Workout Name,Duration,Exercise Name,Set Order,Weight,Reps,Distance,Seconds,Notes,Workout Notes,RPE".split(",");
const strongWithHeaderUnits = "Workout #;Date;Workout Name;Duration (sec);Exercise Name;Set Order;Weight (kg);Reps;RPE;Distance (meters);Seconds;Notes;Workout Notes".split(";");
const strongWithRowUnits = "Date;Workout Name;Exercise Name;Set Order;Weight;Weight Unit;Reps;RPE;Distance;Distance Unit;Seconds;Notes;Workout Notes;Workout Duration".split(";");
// Published FitNotes iOS format and observed FitNotes Android 25.1 export, respectively.
// https://www.getfitnotes.com/docs/migrate-from-other-apps.html#fitnotes-ios-csv-format
// https://kinoku.app/compare/kinoku-vs-fitnotes#moving-over
const fitNotesIosHeader = "Date,Exercise,Category,Weight (kg),Weight (lbs),Reps,Distance,Distance Unit,Time,Notes,Kind".split(",");
const fitNotesAndroidHeader = "Date,Exercise,Category,Weight,Weight Unit,Reps,Distance,Distance Unit,Time".split(",");
const date = "2026-03-16";

test("native exports keep exact set values, IDs, nonmatching weekday slots and reversible safe text", () => {
  const sets = [
    { durationSeconds: 100, distanceMeters: 512.5, resistance: "band-2", setup: '=Track "A",\r\nnear the window', setType: "warm-up", load: 0, unit: "lb", rpe: 6.5 },
    { reps: 12, resistance: "external-load", load: 1e-7, unit: "kg", setup: "'Keep elbows close", setType: "drop", rir: 10 },
    { reps: 4, resistance: "bodyweight", setType: "failure", rpe: 10, rir: 0 }
  ];
  const records = {
    [date]: { workouts: { thursday: { "custom-name": sets } }, rotationCompletion: { routineId: "private-routine" },
      steps: 3199, notes: "Private wellness log" },
    "2026-03-17": { workouts: { tuesday: { row: [{ reps: 8, resistance: "bodyweight" }] } } }
  };
  const names = { "custom-name": "\t＋Spreadsheet \"name\"", row: "'Starts with an apostrophe" };
  const text = csv.serialize(records, (id) => names[id]);
  assert.match(text.split("\r\n")[0], /,rpe,setup,rir$/);
  assert.match(text, /"'\t＋Spreadsheet/);
  assert.match(text, /"'=Track ""A"",\r\n/);
  assert.match(text, /''Keep elbows close/);
  assert.doesNotMatch(text, /Private wellness|3199|private-routine/);
  const output = parse(`\uFEFF${text}`);
  assert.deepEqual(output, {
    format: "fitness-log", rowCount: 4, issues: [], groups: [
      { date, slot: "thursday", exerciseId: "custom-name", exerciseName: names["custom-name"], sets },
      { date: "2026-03-17", slot: "tuesday", exerciseId: "row", exerciseName: names.row,
        sets: records["2026-03-17"].workouts.tuesday.row }
    ]
  });
  assert.deepEqual(parse(csv.serialize({})), { format: "fitness-log", rowCount: 0, issues: [], groups: [] });
});

test("native imports use explicit ordinal order and report duplicate ordinals", () => {
  const original = csv.serialize({ [date]: { workouts: { monday: { row: [
    { reps: 3, resistance: "bodyweight" }, { reps: 7, resistance: "bodyweight" }
  ] } } } });
  const [header, first, second] = original.split("\r\n");
  const result = parse([header, second, first, second].join("\n"));
  assert.deepEqual(result.groups[0].sets.map(({ reps }) => reps), [3, 7]);
  assert.deepEqual(result.issues.map(({ row }) => row), [4]);
});

test("native CSV round-trips the planned workout row separately from recorded set order", () => {
  const sets = [
    { reps: 7, resistance: "external-load", load: 7.5, unit: "lb", plannedSetNumber: 2, note: "First recorded set" },
    { reps: 9, resistance: "bodyweight", plannedSetNumber: 4 },
    { reps: 8, resistance: "band-2" }
  ];
  const [header, first, second, third] = csv.serialize({ [date]: { workouts: { monday: { row: sets } } } }).split("\r\n");
  assert.match(header, /,note,planned_set_number$/);
  assert.deepEqual([first, second, third].map((row) => row.split(",")[4]), ["1", "2", "3"]);
  assert.deepEqual([first, second, third].map((row) => row.split(",").at(-1)), ["2", "4", ""]);
  const reordered = parse([header, third, second, first].join("\n"));
  assert.deepEqual(reordered.issues, []);
  assert.deepEqual(reordered.groups[0].sets, sets);

  const duplicate = parse([header, first, `${second.slice(0, -1)}2`, third].join("\n"));
  assert.deepEqual(duplicate.issues.map(({ row, message }) => [row, message]), [[2, "This exercise has a duplicate planned set number."]]);
  assert.deepEqual(duplicate.groups, []);
  const invalid = parse([header, `${first.slice(0, -1)}9`, third].join("\n"));
  assert.deepEqual(invalid.issues.map(({ row }) => row), [2]);
  assert.deepEqual(invalid.groups[0].sets, [sets[2]]);
});

test("native CSV labels Quick Workout sets with the saved name only in their slot", () => {
  const sets = [{ durationSeconds: 30, resistance: "bodyweight" }];
  const records = {
    [date]: {
      workouts: { monday: { "retired-move": sets }, tuesday: { "retired-move": sets } },
      quickWorkout: { slot: "monday", exercises: [{ exerciseId: "retired-move", name: "=Original hold" }] }
    }
  };
  const parsed = parse(csv.serialize(records, () => "Catalog fallback"));
  assert.deepEqual(parsed.issues, []);
  assert.deepEqual(parsed.groups.map(({ slot, exerciseName }) => [slot, exerciseName]), [
    ["monday", "=Original hold"], ["tuesday", "Catalog fallback"]
  ]);
});

test("legacy native CSV files still import with their original effort values", () => {
  const native = csv.serialize({ [date]: { workouts: { monday: { row: [
    { reps: 8, resistance: "bodyweight", rpe: 9.5, setup: "Bench height" }
  ] } } } });
  const [header, first] = native.split("\r\n");
  const parsed = parse(`${header.slice(0, -4)}\r\n${first.slice(0, -1)}`);
  assert.equal(parsed.format, "fitness-log");
  assert.deepEqual(parsed.issues, []);
  assert.deepEqual(parsed.groups[0].sets, [{ reps: 8, resistance: "bodyweight", setup: "Bench height", rpe: 9.5 }]);
});

test("side labels round-trip on reps and timed sets alongside RIR and unlabeled sets", () => {
  const sets = [
    { reps: 8, resistance: "external-load", load: 10, unit: "kg", rir: 0, side: "left" },
    { durationSeconds: 30, resistance: "bodyweight", side: "right" },
    { reps: 7, resistance: "bodyweight" }
  ];
  const records = { [date]: { workouts: { thursday: { row: sets } } } };
  const text = csv.serialize(records);
  const [header, ...rows] = text.trimEnd().split("\r\n");
  assert.match(header, /,rpe,setup,rir,side$/);
  assert.deepEqual(rows.map((line) => line.split(",").at(-1)), ["left", "right", ""]);
  assert.ok(rows.every((line) => line.split(",").length === header.split(",").length));
  assert.deepEqual(parse(`\uFEFF${text}`), { format: "fitness-log", rowCount: 3, issues: [], groups: [
    { date, slot: "thursday", exerciseId: "row", exerciseName: "row", sets }
  ] });
});

test("native set notes round-trip with safe spreadsheet cells and canonical line breaks", () => {
  const annotated = [
    { reps: 8, resistance: "bodyweight", side: "left", rir: 0, note: '=1+1, "same tempo"\r\nSmooth return\rFinish' },
    { reps: 9, resistance: "bodyweight", note: "'Kept heel planted" },
    { durationSeconds: 30, resistance: "bodyweight", note: "  ＋12  " },
    { distanceMeters: 100.5, resistance: "bodyweight", note: "\u200e=2+2" },
    { reps: 6, resistance: "bodyweight" },
    { reps: 5, resistance: "bodyweight", note: "💪".repeat(120) },
  ];
  const records = { [date]: { workouts: { thursday: { row: annotated } }, notes: "Daily note stays in the journal" } };
  const text = csv.serialize(records);
  assert.match(text.split("\r\n")[0], /,rpe,setup,rir,side,note$/);
  assert(text.includes('"\'=1+1, ""same tempo""\nSmooth return\nFinish"'));
  assert(text.includes("''Kept heel planted"));
  assert(text.includes("'＋12"));
  assert(text.includes("'\u200e=2+2"));
  assert.doesNotMatch(text, /Daily note stays in the journal/);
  const result = parse(text);
  assert.deepEqual(result.issues, []);
  assert.deepEqual(result.groups[0].sets, [
    { ...annotated[0], note: '=1+1, "same tempo"\nSmooth return\nFinish' },
    annotated[1],
    { ...annotated[2], note: "＋12" },
    ...annotated.slice(3)
  ]);
});

test("native note headers work without RIR or side and reject invalid notes by row", () => {
  const header = [...csv.serialize({}).trimEnd().split(",").filter((column) => column !== "rir"), "note"];
  const row = (index, note) => header.map((column) => ({
    date, slot: "monday", exercise_id: "row", exercise_name: "Row", set_index: index,
    reps: 9, resistance: "bodyweight", note
  })[column] ?? "");
  const result = parse(sample(header, [
    row(1, " \t "), row(2, "  line 1\rline 2  "), row(3, "💪".repeat(120) + "!"), row(4, "bad\u0000control")
  ]));
  assert.deepEqual(result.groups[0].sets, [
    { reps: 9, resistance: "bodyweight" },
    { reps: 9, resistance: "bodyweight", note: "line 1\nline 2" }
  ]);
  assert.deepEqual(result.issues.map(({ row: line }) => line), [5, 6]);
  assert.match(result.issues[0].message, /240/);
  assert.match(result.issues[1].message, /note/i);
});

test("vendor extension columns do not get interpreted as native set notes", () => {
  const parsed = parse(sample([...hevyHeader, "note"], [
    ["Morning", "2026-03-16 07:10", "", "", "Row", "", "Vendor exercise note", 0, "normal", "", 8, "", "", "", "Custom note"]
  ]));
  assert.equal(parsed.format, "hevy");
  assert.deepEqual(parsed.issues, []);
  assert.deepEqual(parsed.groups[0].sets, [{ reps: 8, resistance: "bodyweight" }]);
});

test("the native side header is independent of RIR and blank cells stay unassigned", () => {
  const [header] = csv.serialize({}).split("\r\n");
  const required = header.split(",").slice(0, -1);
  const row = [date, "monday", "row", "Row", 1, 8, "bodyweight", "", "", "", "", "", "", ""];
  const input = sample(["SIDE", ...required], [["left", ...row], ["", ...row.map((field, index) => index === 4 ? 2 : field)]]);
  const result = parse(input);
  assert.deepEqual(result.issues, []);
  assert.deepEqual(result.groups[0].sets, [{ reps: 8, resistance: "bodyweight", side: "left" }, { reps: 8, resistance: "bodyweight" }]);
});

test("native rejects invalid side values, wrong row widths and unexpected side headers", () => {
  const [header] = csv.serialize({}).split("\r\n");
  const columns = [...header.split(","), "side"];
  const row = [date, "monday", "row", "Row", 1, 8, "bodyweight", "", "", "", "", "", "", "", ""];
  const invalid = ["Left", "RIGHT", "L", "both", "toString"];
  const result = parse(sample(columns, [...invalid.map((side) => [...row, side]), row, [...row, "right"]]));
  assert.deepEqual(result.issues.map(({ row: line }) => line), [2, 3, 4, 5, 6, 7]);
  assert.ok(result.issues.slice(0, 5).every(({ message }) => message === "Side must be left or right."));
  assert.match(result.issues[5].message, /different number of columns/);
  assert.deepEqual(result.groups[0].sets, [{ reps: 8, resistance: "bodyweight", side: "right" }]);
  assert.throws(() => parse(sample([...columns, "SIDE"], [])), /duplicate column names/);
  assert.throws(() => parse(sample([...columns, "which_side"], [])), /Use a workout CSV/);
  for (const side of [...invalid, "", null, undefined, true]) {
    const records = { [date]: { workouts: { monday: { row: [{ reps: 8, resistance: "bodyweight", side }] } } } };
    assert.throws(() => csv.serialize(records), /Side must be left or right/);
  }
});

test("native RIR requires reps, preserves zero and rejects off-range or rounded values", () => {
  const [header] = csv.serialize({}).split("\r\n");
  const set = (reps, duration, rir) => [date, "monday", "row", "Row", 1, reps, "bodyweight", "", "", duration, "", "", "", "", rir];
  const invalid = [-1, 11, "0.5", "1.00000000000000001"].map((rir) => set(8, "", rir));
  const parsed = parse(sample(header.split(","), [...invalid, set("", 30, 0), set(8, "", 0)]));
  assert.deepEqual(parsed.groups[0].sets, [{ reps: 8, resistance: "bodyweight", rir: 0 }]);
  assert.deepEqual(parsed.issues.map(({ row }) => row), [2, 3, 4, 5, 6]);
  assert.match(parsed.issues[0].message, /whole number from 0 to 10/);
  assert.match(parsed.issues[3].message, /without rounding/);
  assert.match(parsed.issues[4].message, /RIR requires recorded reps/);
  assert.throws(() => csv.serialize({ [date]: { workouts: { monday: {
    plank: [{ durationSeconds: 30, resistance: "bodyweight", rir: 0 }]
  } } } }), /RIR requires recorded reps/);
});

test("vendor effort is preserved as documented RPE and extra columns do not assign RIR or side", () => {
  const hevy = parse(sample([...hevyHeader, "rir", "side"], [[
    "Workout", `${date}T12:00:00`, "", "", "Lift", "", "", 0, "normal", "", 8, "", "", 9.5, 1, "left"
  ]]));
  const strong = parse(sample([...strongHeader, "RIR", "Side"], [[
    `${date} 07:00:00`, "Workout", "52m", "Lift", 1, 0, 8, 0, 0, "", "", 10, 0, "right"
  ]]));
  for (const [result, rpe] of [[hevy, 9.5], [strong, 10]]) {
    assert.deepEqual(result.issues, []);
    assert.deepEqual(result.groups[0].sets, [{ reps: 8, resistance: "bodyweight", rpe }]);
  }
});

test("Hevy preserves typed sets, local dates and distinct workouts on the same day", () => {
  const rows = [
    ["Morning", "16 Mar 2026, 07:10", "", "Workout\nnotes", 'Bench, "High"', "", "Group notes", 0, "warmup", "37.5", 8, "", "", 6.5],
    ["Morning", "16 Mar 2026, 07:10", "", "", 'Bench, "High"', "", "", 1, "dropset", "32.25", 7, "", "", 9],
    ["Morning", "16 Mar 2026, 07:10", "", "", "Run", "", "", 0, "normal", "", 0, "0.1255", 100, ""],
    ["Morning", "2026-03-16T23:10:00-03:00", "", "", 'Bench, "High"', "", "", 0, "failure", 40, 4, "", "", 10],
    ["Sera", "16 mar 2026, 19:10", "", "", "Plank", "", "", 0, "normal", "", "", "", 150, ""]
  ];
  const result = parse(`\uFEFF${sample(hevyHeader, rows)}`);
  assert.equal(result.format, "hevy");
  assert.equal(result.rowCount, 5);
  assert.deepEqual(result.issues, []);
  assert.deepEqual(result.groups.map(({ date: day, slot }) => [day, slot]), Array(4).fill([date, "monday"]));
  assert.equal(result.groups[0].sourceSession, result.groups[1].sourceSession);
  assert.notEqual(result.groups[0].sourceSession, result.groups[2].sourceSession);
  assert.equal(result.groups[0].exerciseName, 'Bench, "High"');
  assert.deepEqual(result.groups.map(({ sets }) => sets), [
    [{ reps: 8, resistance: "external-load", load: 37.5, unit: "kg", setType: "warm-up", rpe: 6.5 },
      { reps: 7, resistance: "external-load", load: 32.25, unit: "kg", setType: "drop", rpe: 9 }],
    [{ durationSeconds: 100, distanceMeters: 125.5, resistance: "bodyweight" }],
    [{ reps: 4, resistance: "external-load", load: 40, unit: "kg", setType: "failure", rpe: 10 }],
    [{ durationSeconds: 150, resistance: "bodyweight" }]
  ]);
});

test("Hevy imperial loads remain in pounds and vendor distances round once to the nearest tenth", () => {
  const header = hevyHeader.map((name) => ({ weight_kg: "weight_lbs", distance_km: "distance_miles" })[name] ?? name);
  const base = ["Workout", "3 févr. 2026, 18:30", "", "", "Row", "", "", 0, "normal", "42.25", 10, "6.25", 120, ""];
  const rows = [base, [...base.slice(0, 11), "1", ...base.slice(12)], [...base.slice(0, 11), "0.00005", ...base.slice(12)]];
  const { groups, issues } = parse(sample(header, rows));
  const common = { reps: 10, durationSeconds: 120, resistance: "external-load", load: 42.25, unit: "lb" };
  assert.deepEqual(groups[0].sets, [{ ...common, distanceMeters: 10058.4 }, { ...common, distanceMeters: 1609.3 }]);
  assert.equal(groups[0].date, "2026-02-03");
  assert.equal(issues[0].row, 4);
  assert.match(issues[0].message, /outside the supported range/);

  const tie = ["Workout", base[1], "", "", "Run", "", "", 0, "normal", "", "", "0.12555", "", ""];
  assert.equal(parse(sample(hevyHeader, [tie])).groups[0].sets[0].distanceMeters, 125.6);
});

test("negative assist values produce an issue in both vendors without a unit prompt or an altered set", () => {
  const negative = ["Workout", `${date}T12:00:00`, "", "", "Assisted Pull Up", "", "", 0, "normal", -25, 9, "", "", ""];
  const hevy = parse(sample(hevyHeader, [negative]));
  const strong = parse(sample(strongHeader, [[`${date} 07:00:00`, "Workout", "52m", "Assisted Pull Up", 1, -25, 5, 0, 0, "", "", ""]]));
  for (const result of [hevy, strong]) {
    assert.equal(result.groups.length, 0);
    assert.equal(result.issues.length, 1);
    assert.match(result.issues[0].message, /negative assistance or load/);
    assert.equal(result.issues[0].code, undefined);
  }
});

test("native CSV follows journal civil-date bounds and rejects a distance that would require rounding", () => {
  const record = { workouts: { monday: { row: [{ resistance: "bodyweight", distanceMeters: 100.1 }] } } };
  const edgeDates = ["0001-01-01", "9999-12-31"];
  const text = csv.serialize(Object.fromEntries(edgeDates.map((day) => [day, record])));
  assert.deepEqual(parse(text).groups.map((group) => group.date), edgeDates);
  const result = parse(text.replace("0001-01-01", "0000-01-01").replace("100.1", "100.16"));
  assert.equal(result.issues.length, 1);
  assert.equal(result.issues[0].row, 2);
  assert.match(result.issues[0].message, /year 0001 through 9999/);
  assert.match(parse(text.replace("100.1", "100.16")).issues[0].message, /exactly in tenths/);
});

test("Strong never infers units for positive generic values and does not use workout length as set time", () => {
  const rows = [
    [`${date} 07:00:00`, "Same Name", "52m", "Lift", 1, 100, 5, 0, 0, "", "", 8],
    [`${date} 07:00:00`, "Same Name", "52m", "Run", 1, 0, "", "2.25", 1550, "", "", ""],
    [`${date} 18:30:00`, "Same Name", "45m", "Lift", "F", 0, 9, 0, 0, "", "", ""]
  ];
  const text = sample(strongHeader, rows);
  const missing = parse(text);
  assert.deepEqual(missing.issues.map(({ row, code }) => [row, code]), [[2, "strong-weight-unit"], [3, "strong-distance-unit"]]);
  assert.equal(missing.groups.length, 1);
  const result = parse(text, { strongWeightUnit: "lb", strongDistanceUnit: "km" });
  assert.deepEqual(result.issues, []);
  assert.deepEqual(result.groups.map(({ sets }) => sets), [
    [{ reps: 5, resistance: "external-load", load: 100, unit: "lb", rpe: 8 }],
    [{ durationSeconds: 1550, distanceMeters: 2250, resistance: "bodyweight" }],
    [{ reps: 9, resistance: "bodyweight", setType: "failure" }]
  ]);
  assert.notEqual(result.groups[0].sourceSession, result.groups[2].sourceSession);
});

test("Strong respects units in quoted headers or rows and preserves encounter order around tagged sets", () => {
  const time = `${date} 14:50:00`;
  const rows = [
    [1, time, "Power", 5700, "Carry", "W", "12,5", 8, "6,5", "100,5", 25, "two\r\nlines", ""],
    [1, time, "Power", 5700, "Carry", 1, "17,5", 9, "8,5", 200, 30, "", ""],
    [1, time, "Power", 5700, "Carry", "D", "15,5", 7, "9,5", 100, 20, "", ""],
    [1, time, "Power", 5700, "Carry", "Rest Timer", 0, 0, "", 0, 60, "", ""],
    [1, time, "Power", 5700, "Carry", "F", "15,5", 0, "", 0, 0, "", ""],
    [2, time, "Power", 5700, "Carry", 1, "13,5", 8, "", 80, 20, "", ""]
  ];
  const options = { strongWeightUnit: "lb", strongDistanceUnit: "km" };
  const parsed = parse(sample(strongWithHeaderUnits, rows, ";"), options);
  assert.deepEqual(parsed.issues.map(({ row }) => row), [6, 7]);
  assert.match(parsed.issues[0].message, /timer or note/);
  assert.match(parsed.issues[1].message, /zero-rep failure/);
  assert.equal(parsed.groups.length, 2);
  assert.notEqual(parsed.groups[0].sourceSession, parsed.groups[1].sourceSession);
  assert.deepEqual(parsed.groups[0].sets, [
    { reps: 8, durationSeconds: 25, distanceMeters: 100.5, resistance: "external-load", load: 12.5, unit: "kg", setType: "warm-up", rpe: 6.5 },
    { reps: 9, durationSeconds: 30, distanceMeters: 200, resistance: "external-load", load: 17.5, unit: "kg", rpe: 8.5 },
    { reps: 7, durationSeconds: 20, distanceMeters: 100, resistance: "external-load", load: 15.5, unit: "kg", setType: "drop", rpe: 9.5 }
  ]);
  const mixed = parse(sample(strongWithRowUnits, [[time, "Power", "Carry", 1, "25,25", "lbs", "", "", "0,01", "km", 120, "", "", "01:24"]], ";"), options);
  assert.deepEqual(mixed.groups[0].sets, [{ durationSeconds: 120, distanceMeters: 10, resistance: "external-load", load: 25.25, unit: "lb" }]);
});

test("FitNotes iOS preserves dates, source exercise identity, set order and named units", () => {
  const result = parse(sample(fitNotesIosHeader, [
    [date, "Squat", "Legs", 55.25, "", 8, "", "", "", "note, with\nnewline", "wr"],
    [date, "Squat", "Legs", "", 130, 6, "", "", "", "", "rw"],
    [date, "Plank", "Core", "", "", "", "", "", "00:47", "", "t"],
    [date, "Carry", "Core", 0, "", "", "", "", "00:00:30", "", "wt"],
    [date, "Cycle", "Cardio", "", "", "", 3.2, "mi", "01:02:03", "", "dt"],
    ["2026-03-17", "Squat", "Legs", "", "", 7, "", "", "", "", "r"]
  ]));
  assert.equal(result.format, "fitnotes-ios");
  assert.deepEqual(result.issues, []);
  assert.deepEqual(result.groups.map(({ exerciseName, sourceSession, sourceCategory, slot }) =>
    [exerciseName, sourceSession, sourceCategory, slot]), [
    ["Squat", date, "Legs", "monday"], ["Plank", date, "Core", "monday"], ["Carry", date, "Core", "monday"],
    ["Cycle", date, "Cardio", "monday"], ["Squat", "2026-03-17", "Legs", "tuesday"]
  ]);
  assert.equal(result.groups[0].sourceExercise, '["Squat","Legs"]');
  assert.equal(Object.hasOwn(result.groups[0], "exerciseId"), false);
  assert.deepEqual(result.groups.map(({ sets }) => sets), [
    [{ reps: 8, resistance: "external-load", load: 55.25, unit: "kg" }, { reps: 6, resistance: "external-load", load: 130, unit: "lb" }],
    [{ durationSeconds: 47, resistance: "bodyweight" }],
    [{ durationSeconds: 30, resistance: "external-load", load: 0, unit: "kg" }],
    [{ durationSeconds: 3723, distanceMeters: 5149.9, resistance: "bodyweight" }],
    [{ reps: 7, resistance: "bodyweight" }]
  ]);
  assert.doesNotMatch(JSON.stringify(result), /note, with|newline/);
});

test("FitNotes Android reads declared row units and the documented optional comment column", () => {
  const result = parse(sample(fitNotesAndroidHeader, [
    [date, "Row", "Back", 14, "lbs", 7, "", "", ""],
    [date, "Row", "Back", 16, "kg", 6, "", "", ""],
    [date, "Walk", "Cardio", "", "", "", 19, "yd", "00:30"],
    [date, "Walk", "Cardio", "", "", "", 72, "in", "00:01:00"],
    [date, "Walk", "Cardio", "", "", "", 16, "cm", "00:30"],
    [date, "Walk", "Cardio", "", "", "", 20, "ft", "00:30"]
  ], ";"));
  assert.equal(result.format, "fitnotes-android");
  assert.deepEqual(result.issues, []);
  assert.deepEqual(result.groups[0].sets.map(({ load, unit }) => [load, unit]), [[14, "lb"], [16, "kg"]]);
  assert.deepEqual(result.groups[1].sets.map(({ distanceMeters }) => distanceMeters), [17.4, 1.8, 0.2, 6.1]);
  const withComment = parse(sample([...fitNotesAndroidHeader, "Comment"], [
    [date, "Row", "Back", "", "", "", "", "", "", "Private comment only"],
    [date, "Row", "Back", "", "", 8, "", "", "", "Private comment with reps"],
    [date, "Walk", "Cardio", "", "", "", 8, "", "00:15", ""],
    [date, "Lift", "Back", 21, "", 8, "", "", "", ""],
    [date, "Lift", "Back", 21, "st", 8, "", "", "", ""],
    [date, "Hold", "Core", "", "", "", "", "", 30, ""]
  ]));
  assert.equal(withComment.format, "fitnotes-android");
  assert.deepEqual(withComment.issues.map(({ row }) => row), [2, 4, 5, 6, 7]);
  assert.deepEqual(withComment.groups[0].sets, [{ reps: 8, resistance: "bodyweight" }]);
  assert.doesNotMatch(JSON.stringify(withComment), /Private comment/);
});

test("FitNotes reports ambiguous columns, unsupported kinds and disjoint same-date exercise blocks", () => {
  const result = parse(sample(fitNotesIosHeader, [
    [date, "Squat", "Legs", 50, "", 8, "", "", "", "", "wr"],
    [date, "Plank", "Core", "", "", "", "", "", "01:20", "", "t"],
    [date, "Squat", "Legs", 35, "", 6, "", "", "", "", "wr"],
    [date, "Lift", "Back", 70, 155, 6, "", "", "", "", "wr"],
    [date, "Lift", "Back", "", "", 6, "", "", "", "", "note"],
    [date, "Lift", "Back", "", "", 6, "", "", "00:30", "", "r"],
    [date, "Lift", "Back", 70, "", "", "", "", "", "", "w"],
    [date, "Lift", "Back", "", "", "", "", "", "01:61:00", "", "t"],
    [date, "Lift", "Back", "", "", "", "", "", "", "Unsupported note row", "t"]
  ]));
  assert.deepEqual(result.issues.map(({ row }) => row), [2, 5, 6, 7, 8, 9, 10]);
  assert.match(result.issues[0].message, /separate blocks/);
  assert.match(result.issues[1].message, /Both FitNotes weight columns/);
  assert.deepEqual(result.groups.map(({ exerciseName }) => exerciseName), ["Plank"]);
  assert.throws(() => parse(sample(["Date", "Time", "Measurement", "Value", "Unit", "Comment"], [])), /workout CSV/);
  assert.throws(() => parse(sample(fitNotesIosHeader.slice(0, -1), [])), /workout CSV/);
  assert.throws(() => parse(sample(["Date", "Exercise", "Category", "Weight (lbs)", "Reps", "Distance", "Distance Unit", "Time", "Comment"], [])), /workout CSV/);
});

test("FitNotes tracks exercise blocks before validating their measurements", () => {
  const first = [date, "Press", "Chest", 50, "", 8, "", "", "", "", "wr"];
  const invalidOther = [date, "Row", "Back", "", "", "", "", "", "bad time", "", "t"];
  const second = [date, "Press", "Chest", 60, "", 6, "", "", "", "", "wr"];
  const good = [date, "Plank", "Core", "", "", "", "", "", "00:30", "", "t"];
  const split = parse(sample(fitNotesIosHeader, [first, invalidOther, second, good]));
  assert.deepEqual(split.groups.map(({ exerciseName }) => exerciseName), ["Plank"]);
  assert.deepEqual(split.issues.map(({ row }) => row), [2, 3]);
  assert.match(split.issues[0].message, /separate blocks/);
  assert.match(split.issues[1].message, /set time/);

  const invalidPress = [date, "Press", "Chest", "", "", "", "", "", "bad time", "", "t"];
  const grouped = parse(sample(fitNotesIosHeader, [first, invalidPress, second]));
  assert.deepEqual(grouped.groups[0].sets.map(({ reps }) => reps), [8, 6]);
  assert.deepEqual(grouped.issues.map(({ row }) => row), [3]);

  const startsWithIssue = parse(sample(fitNotesIosHeader, [invalidPress, good, second]));
  assert.deepEqual(startsWithIssue.groups.map(({ exerciseName }) => exerciseName), ["Plank"]);
  assert.deepEqual(startsWithIssue.issues.map(({ row }) => row), [2, 4]);
  assert.match(startsWithIssue.issues[1].message, /separate blocks/);

  const android = parse(sample(fitNotesAndroidHeader, [
    [date, "Press", "Chest", 50, "kg", 8, "", "", ""],
    [date, "Row", "Back", "", "", "", "", "", "bad time"],
    [date, "Press", "Chest", 60, "kg", 6, "", "", ""]
  ]));
  assert.deepEqual(android.groups, []);
  assert.deepEqual(android.issues.map(({ row }) => row), [2, 3]);
});

test("bad individual rows are isolated and unsupported or malformed CSV is rejected", () => {
  const rows = [
    ["Workout", "2026-02-29T12:00:00", "", "", "Lift", "", "", 0, "normal", "", 8, "", "", ""],
    ["Workout", `${date}T12:00:00`, "", "", "Lift", "", "", 0, "normal", "1.00000000000000000001", 8, "", "", ""],
    ["Workout", `${date}T12:00:00`, "", "", "Lift", "", "", 0, "normal", 5, 8, "", "", 7.25],
    ["Workout", `${date}T12:00:00`, "", "", "Lift", "", "", 0, "normal", 5, 8, "", "", 7],
    ["short row"]
  ];
  const result = parse(sample(hevyHeader, rows));
  assert.deepEqual(result.issues.map(({ row }) => row), [2, 3, 4, 6]);
  assert.equal(result.groups[0].sets.length, 1);
  assert.throws(() => parse('"Date","Workout Name'), /Unclosed CSV quote/);
  assert.throws(() => parse('"Date" invalid,Something'), /Invalid CSV quoting/);
  assert.throws(() => parse("Date, Date, Reps\n2026-03-01,2026-03-01,10"), /duplicate/);
  assert.throws(() => parse("Date,Meals\n2026-03-01,2"), /Fitness Log, Hevy, Strong, or FitNotes/);
  assert.throws(() => parse("1".repeat(10 * 1024 * 1024 + 1)), /10 MiB/);
});

test("external groups keep all sets for merge review when a source stores more than eight", () => {
  const rows = Array.from({ length: 10 }, (_, index) => [
    "Workout", `${date}T12:00:00`, "", "", "Lift", "", "", index, "normal", 5, index + 1, "", "", ""
  ]);
  const result = parse(sample(hevyHeader, rows));
  assert.deepEqual(result.issues, []);
  assert.deepEqual(result.groups[0].sets.map(({ reps }) => reps), [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
});
