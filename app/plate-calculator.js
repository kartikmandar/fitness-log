"use strict";

(() => {
  const maximumLoad = 2500;
  const maximumPlateTypes = 12;
  const maximumPairsPerRow = 24;
  const unreachable = maximumPlateTypes * maximumPairsPerRow + 1;

  function hundredths(value) {
    if (typeof value !== "string") return null;
    const text = value.trim().replace(/^0+(?=\d)/, "");
    const match = /^(?:(\d{1,4})(?:[.,](\d{0,2}))?|[.,](\d{1,2}))$/.exec(text);
    if (!match) return null;
    const [, whole = "0", fraction, leadingFraction] = match;
    const amount = Number(whole) * 100 + Number((fraction ?? leadingFraction ?? "").padEnd(2, "0"));
    return amount <= maximumLoad * 100 ? amount : null;
  }

  function readInventory(plates) {
    if (!Array.isArray(plates) || plates.length > maximumPlateTypes) return null;
    const counts = new Map();
    for (const plate of plates) {
      const { weight, pairs } = plate ?? {};
      if (typeof weight !== "string" || typeof pairs !== "string") return null;
      const count = pairs.trim();
      if (!weight.trim() && !count) continue;
      const amount = hundredths(weight);
      if (!amount || !/^\d{1,2}$/.test(count) || Number(count) > maximumPairsPerRow) return null;
      counts.set(amount, (counts.get(amount) ?? 0) + Number(count));
    }
    return [...counts].sort(([first], [second]) => second - first);
  }

  function greatestCommonDivisor(first, second) {
    while (second) [first, second] = [second, first % second];
    return first;
  }

  function closestCombination(capacity, inventory) {
    const available = inventory.filter(([weight, pairs]) => pairs && weight <= capacity);
    if (!available.length) return { used: 0, perSide: [] };
    const divisor = available.reduce((common, [weight]) => greatestCommonDivisor(common, weight), 0);
    const inventoryWeight = available.reduce((sum, [weight, pairs]) => sum + weight * pairs, 0);
    const limit = Math.floor(Math.min(capacity, inventoryWeight) / divisor);
    let best = new Uint16Array(limit + 1).fill(unreachable);
    best[0] = 0;
    const steps = new Int32Array(limit + 1);
    const costs = new Int32Array(limit + 1);

    // Eligible amounts for a plate size share a remainder when divided by that
    // size. Keep the cheapest previous states in a sliding inventory window.
    const choices = available.map(([weight, pairs]) => {
      const stride = weight / divisor;
      const next = new Uint16Array(limit + 1).fill(unreachable);
      const used = new Uint16Array(limit + 1);
      for (let remainder = 0; remainder < stride; remainder++) {
        let head = 0;
        let tail = 0;
        for (let amount = remainder, step = 0; amount <= limit; amount += stride, step++) {
          if (head < tail && steps[head] < step - pairs) head++;
          if (best[amount] !== unreachable) {
            // Removing the predecessor's step from its plate count lets the
            // same costs be compared as the window advances. Keep the newest
            // predecessor on ties to use fewer plates of this smaller size.
            const cost = best[amount] - step;
            while (head < tail && costs[tail - 1] >= cost) tail--;
            steps[tail] = step;
            costs[tail] = cost;
            tail++;
          }
          if (head < tail) {
            next[amount] = costs[head] + step;
            used[amount] = step - steps[head];
          }
        }
      }
      best = next;
      return used;
    });

    let attainable = limit;
    while (best[attainable] === unreachable) attainable--;
    let rest = attainable;
    const perSide = [];
    for (let index = choices.length - 1; index >= 0; index--) {
      const count = choices[index][rest];
      const weight = available[index][0];
      rest -= count * (weight / divisor);
      if (count) perSide.push({ weight: weight / 100, count });
    }
    return { used: attainable * divisor, perSide: perSide.reverse() };
  }

  function solve(input) {
    const { target, bar, collars = "", unit, plates = [] } = input ?? {};
    const invalid = (message) => ({ status: "invalid", message });
    if (unit !== "kg" && unit !== "lb") return invalid("Choose kilograms or pounds.");
    const requested = hundredths(target);
    const barWeight = hundredths(bar);
    const collarWeight = typeof collars === "string" && !collars.trim() ? 0 : hundredths(collars);
    if (requested === null || barWeight === null || collarWeight === null) {
      return invalid("Enter weights from 0 to 2,500 with up to two decimal places.");
    }
    const base = barWeight + collarWeight;
    if (requested < base) return { status: "below-bar", message: "The target is below the bar and collar weight." };
    const inventory = readInventory(plates);
    if (!inventory) return invalid("Enter a positive weight and 0 to 24 pairs for each of up to 12 plate rows.");

    const { used, perSide } = closestCombination(Math.floor((requested - base) / 2), inventory);
    const total = base + 2 * used;
    return {
      status: total === requested ? "exact" : "under", total: total / 100, remaining: (requested - total) / 100,
      unit, perSide,
    };
  }

  const api = { solve, limits: Object.freeze({ maximumLoad, maximumPlateTypes, maximumPairsPerRow }) };
  if (typeof window !== "undefined") window.FitnessPlateCalculator = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})();
