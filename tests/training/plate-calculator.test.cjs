"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const { solve, limits } = require("../../app/plate-calculator.js");

function inventory(...rows) {
  return rows.map(([weight, pairs]) => ({ weight: String(weight), pairs: String(pairs) }));
}

test("counts the bar and collars once and selects the fewest plates per side", () => {
  assert.deepEqual(solve({
    target: "101.50", bar: "20", collars: "1.50", unit: "kg", plates: inventory([5, 6], [15, 2], [25, 1], [10, 4]),
  }), {
    status: "exact", total: 101.5, remaining: 0, unit: "kg",
    perSide: [{ weight: 25, count: 1 }, { weight: 15, count: 1 }],
  });
});

test("finds the best bounded combination instead of taking the largest plate first", () => {
  const inputs = { target: "32.01", bar: "20", unit: "kg", plates: inventory([4, 1], [3, 2]) };
  assert.deepEqual(solve(inputs), {
    status: "under", total: 32, remaining: 0.01, unit: "kg", perSide: [{ weight: 3, count: 2 }],
  });
  assert.deepEqual(solve({ ...inputs, plates: inventory([4, 1], [3, 1]) }), {
    status: "under", total: 28, remaining: 4.01, unit: "kg", perSide: [{ weight: 4, count: 1 }],
  });
});

test("keeps pound amounts separate and handles an odd cent in the base exactly", () => {
  const inputs = { bar: "44", collars: "2,01", unit: "lb", plates: inventory([5, 2], [2.5, 1]) };
  assert.deepEqual(solve({ ...inputs, target: "61.01" }), {
    status: "exact", total: 61.01, remaining: 0, unit: "lb",
    perSide: [{ weight: 5, count: 1 }, { weight: 2.5, count: 1 }],
  });
  assert.deepEqual(solve({ target: ".02", bar: "0", unit: "kg", plates: inventory([0.01, 1]) }), {
    status: "exact", total: 0.02, remaining: 0, unit: "kg", perSide: [{ weight: 0.01, count: 1 }],
  });
});

test("returns the bare bar when attainable and gives no recommendation below the combined base", () => {
  const inputs = { bar: "20", collars: "5", unit: "kg", plates: inventory([10, 1], [1.25, 0], ["", ""]) };
  assert.deepEqual(solve({ ...inputs, target: "25" }), {
    status: "exact", total: 25, remaining: 0, unit: "kg", perSide: [],
  });
  assert.deepEqual(solve({ ...inputs, target: "26" }), {
    status: "under", total: 25, remaining: 1, unit: "kg", perSide: [],
  });
  const tooLight = solve({ ...inputs, target: "24.99" });
  assert.equal(tooLight.status, "below-bar");
  assert.equal(tooLight.total, undefined);
});

test("merges duplicate denominations and keeps a stable tie across inventory ordering", () => {
  const inputs = { target: "44", bar: "20", unit: "kg" };
  const plates = inventory([8, 1], [7, 1], [5, 1], [4, 1]);
  const result = solve({ ...inputs, plates });
  assert.equal(result.perSide.reduce((count, plate) => count + plate.count, 0), 2);
  assert.deepEqual(solve({ ...inputs, plates: [...plates].reverse() }), result);

  assert.deepEqual(solve({ ...inputs, target: "540", plates: inventory(["10.00", 24], ["10", 2]) }), {
    status: "exact", total: 540, remaining: 0, unit: "kg", perSide: [{ weight: 10, count: 26 }],
  });
});

test("rejects bad precision, nondecimal numbers, incomplete inventory and out-of-range values", () => {
  const inputs = { target: "100", bar: "20", unit: "kg" };
  for (const invalid of ["", "-1", "+20", "1e2", " NaN ", "0.001", "12,345", "2500.01", "9007199254740991", 100]) {
    assert.equal(solve({ ...inputs, target: invalid }).status, "invalid", String(invalid));
  }
  for (const invalid of [inventory(["", 1]), inventory([25, ""]), inventory([25, "1.5"]), inventory([25, 25]),
    inventory([0, 1]), inventory(["2.571", 1]), Array(13).fill({ weight: "25", pairs: "1" }), null]) {
    assert.equal(solve({ ...inputs, plates: invalid }).status, "invalid");
  }
  assert.equal(solve({ ...inputs, bar: "" }).status, "invalid");
  assert.equal(solve({ ...inputs, collars: "0.001" }).status, "invalid");
  assert.equal(solve({ ...inputs, unit: "stones" }).status, "invalid");
  assert.equal(solve(null).status, "invalid");
  assert.deepEqual(limits, { maximumLoad: 2500, maximumPlateTypes: 12, maximumPairsPerRow: 24 });
});

test("matches a brute-force inventory reference across exact and unattainable cent values", () => {
  for (const rows of [[[2, 1], [3, 3], [5, 2]], [[1, 0], [4, 2], [7, 1]], [[2, 1], [2, 2], [7, 2]],
    [[6, 2], [8, 1], [10, 2]], [[9, 2], [10, 2], [11, 1], [12, 1]]]) {
    let candidates = [[0, 0]];
    for (const [weight, pairs] of rows) {
      candidates = candidates.flatMap(([load, count]) => Array.from({ length: pairs + 1 }, (_, used) => [
        load + weight * 2 * used, count + used,
      ]));
    }
    for (let target = 0; target < 95; target++) {
      const [best, fewest] = candidates.filter(([load]) => load <= target)
        .sort(([a, x], [b, y]) => b - a || x - y)[0];
      const result = solve({ target: String(target / 100), bar: "0", unit: "lb",
        plates: inventory(...rows.map(([weight, pairs]) => [weight / 100, pairs])) });
      assert.equal(result.total, best / 100);
      assert.equal(result.remaining, (target - best) / 100);
      assert.equal(result.perSide.reduce((count, plate) => count + plate.count, 0), fewest);
    }
  }
});

test("covers the entire logger range and exposes the same calculator to classic scripts", () => {
  const file = path.join(__dirname, "..", "..", "app", "plate-calculator.js");
  const browser = vm.createContext({ window: {} });
  vm.runInContext(readFileSync(file, "utf8"), browser, { filename: file });
  const plates = inventory(...Array.from({ length: 11 }, (_, i) => [String(i + 100.01), 24]), [0.01, 24]);
  const result = browser.window.FitnessPlateCalculator.solve({ target: "2500", bar: "20", unit: "kg", plates });
  assert.equal(result.status, "under");
  assert.ok(result.total <= limits.maximumLoad);
  assert.ok(result.total > 2400);
});
