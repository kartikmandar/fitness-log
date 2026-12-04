"use strict";

(function (window) {
  function same(left, right) {
    const entries = Object.entries(left ?? {});
    const other = right ?? {};
    return entries.length === Object.keys(other).length && entries.every(([slot, pairs]) => {
      const theirs = other[slot];
      const changes = Object.entries(pairs);
      return Object.hasOwn(other, slot) && changes.length === Object.keys(theirs).length &&
        changes.every(([source, target]) => Object.hasOwn(theirs, source) && theirs[source] === target);
    });
  }

  function normalizedSlot(slot, pairs) {
    if (!pairs.length) return {};
    return window.FitnessLog.normalizeExerciseSwaps({ [slot]: Object.fromEntries(pairs) })[slot];
  }

  function merge(baseline, device, server, preference) {
    const slots = new Set([baseline, device, server].flatMap((swaps) => Object.keys(swaps ?? {})));
    const exerciseSwaps = {};
    const conflicts = [];
    for (const slot of [...slots].sort()) {
      const [before, local, remote] = [baseline, device, server].map((swaps) =>
        new Map(Object.entries(swaps?.[slot] ?? {})));
      const sources = new Set([...before.keys(), ...local.keys(), ...remote.keys()]);
      const differences = [];
      const overlaps = [];
      const withDevice = [];
      const withServer = [];
      for (const source of [...sources].sort()) {
        const previous = before.get(source) ?? null;
        const mine = local.get(source) ?? null;
        const theirs = remote.get(source) ?? null;
        if (mine !== theirs) {
          const difference = { slot, source, device: mine, server: theirs };
          differences.push(difference);
          if (mine !== previous && theirs !== previous) overlaps.push(difference);
        }
        const localTarget = mine === previous ? theirs : mine;
        const remoteTarget = theirs === previous ? mine : theirs;
        if (localTarget !== null) withDevice.push([source, localTarget]);
        if (remoteTarget !== null) withServer.push([source, remoteTarget]);
      }

      let selected;
      try {
        const mergedDevice = normalizedSlot(slot, withDevice);
        const mergedServer = normalizedSlot(slot, withServer);
        selected = preference === "device" ? mergedDevice : mergedServer;
        conflicts.push(...overlaps);
      } catch {
        // A per-source choice can create a duplicate target, a chain, or an overfull slot.
        // Show every difference affected by choosing one complete version of this slot.
        selected = Object.fromEntries(preference === "device" ? local : remote);
        conflicts.push(...differences);
      }
      if (Object.keys(selected).length) exerciseSwaps[slot] = selected;
    }
    return { exerciseSwaps, conflicts };
  }

  window.FitnessOfflineSwaps = { same, merge };
})(window);
