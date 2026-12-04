const labels = new Map([
  ["approach", "Bring hands together"],
  ["balance", "Balance"],
  ["bend", "Bend elbows"],
  ["bottom", "Bottom"],
  ["brace", "Brace"],
  ["curl", "Curl"],
  ["draw", "Draw shoulder blades"],
  ["drive", "Drive hips"],
  ["drive_again", "Second drive"],
  ["drive_right", "Drive · Right"],
  ["extend", "Extend"],
  ["float", "Float"],
  ["float_again", "Second float"],
  ["hang", "Hang"],
  ["hike", "Hike"],
  ["hinge", "Hinge"],
  ["hold", "Hold"],
  ["hover", "Hover"],
  ["jump", "Jump"],
  ["land", "Land"],
  ["lift", "Lift"],
  ["lockout", "Lockout"],
  ["lower", "Lower"],
  ["lower_again", "Second lower"],
  ["open", "Open arms"],
  ["park", "Set bell down"],
  ["pause", "Pause"],
  ["press", "Press"],
  ["pull", "Pull"],
  ["raise", "Raise"],
  ["reach", "Reach"],
  ["release", "Release"],
  ["replant", "Reset stance"],
  ["reseat", "Sit down"],
  ["reset", "Reset"],
  ["return", "Return"],
  ["rise", "Rise"],
  ["rollout", "Roll out"],
  ["set", "Set shoulders"],
  ["settle", "Settle"],
  ["setup", "Set up"],
  ["shift", "Shift weight"],
  ["slide", "Slide"],
  ["stand", "Stand"],
  ["step", "Step"],
  ["step_down", "Step down"],
  ["step_up", "Step up"],
  ["stop", "End of pull"],
  ["straighten", "Straighten"],
  ["sweep", "Sweep"],
  ["swing", "Swing"],
  ["switch", "Switch sides"],
  ["switch_left_again", "Switch to left again"],
  ["tap", "Heel tap"],
  ["top", "Top"],
  ["transfer", "Shift weight"],
  ["turn", "End of slide"],
  ["y", "Y"],
  ["w", "W"],
  ["t", "T"]
]);

function displayLabel(key) {
  if (labels.has(key)) return labels.get(key);
  const [action, side] = key.split("_");
  if (!labels.has(action)) return null;
  if ((side !== "left" && side !== "right") || key !== `${action}_${side}`) return null;
  if (action === "switch") return `Switch to ${side}`;
  return `${labels.get(action)} · ${side === "left" ? "Left" : "Right"}`;
}

export function readCoachPhases(coach, duration) {
  if (!coach || typeof coach !== "object" || Array.isArray(coach) || !Number.isFinite(duration) || duration <= 0) {
    return [];
  }
  const phases = [];
  const seen = new Set();
  for (const [key, phase] of Object.entries(coach)) {
    const { start, cue } = phase ?? {};
    if (!Number.isFinite(start) || start < 0 || start > duration || seen.has(start) ||
        typeof cue !== "string" || !cue.trim()) continue;
    phases.push({ label: displayLabel(key), start, cue });
    seen.add(start);
  }
  phases.sort((first, second) => first.start - second.start);
  return phases.map((phase, index) => ({ ...phase, end: phases[index + 1]?.start ?? duration }));
}

export function coachPhaseAt(newestFirst, seconds, duration) {
  // A seek passes through a fraction and can land just below the intended boundary after rounding.
  const boundary = seconds + Number.EPSILON * duration;
  return newestFirst.find(({ start }) => start <= boundary);
}

export function coachCueAt(newestFirst, seconds, duration) {
  return coachPhaseAt(newestFirst, seconds, duration)?.cue ?? "";
}
