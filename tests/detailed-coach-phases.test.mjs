import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import test from "node:test";
import { coachCueAt, coachPhaseAt, readCoachPhases } from "../tools/motion/coach-phases.mjs";

const assets = new URL("../app/animations/", import.meta.url);

test("the exact hold and release seek boundaries select opposite sides of the interval", () => {
  const phases = readCoachPhases({
    approach: { start: 0, cue: "Bring the palms together." },
    hold: { start: 1.15, cue: "Press inward." },
    release: { start: 6.15, cue: "Release." }
  }, 7.3);
  const [, hold, release] = phases;
  phases.reverse();
  assert.notEqual(coachPhaseAt(phases, 1.15 - .001, 7.3), hold);
  assert.equal(coachPhaseAt(phases, 7.3 * (1.15 / 7.3), 7.3), hold);
  assert.equal(coachPhaseAt(phases, 6.15 - .001, 7.3), hold);
  assert.equal(coachPhaseAt(phases, 7.3 * (6.15 / 7.3), 7.3), release);
});
test("authored cue order sets adjacent named phase intervals and keeps the original cue text", () => {
  assert.deepEqual(readCoachPhases({
    reset: { start: 5.5, cue: "Reset both feet." },
    reach_left: { start: 2.75, cue: "Reach your left arm forward." },
    setup: { start: 0, cue: "Plant both hands." },
    switch_left: { start: 2, cue: "Switch hands." }
  }, 6), [
    { label: "Set up", start: 0, end: 2, cue: "Plant both hands." },
    { label: "Switch to left", start: 2, end: 2.75, cue: "Switch hands." },
    { label: "Reach · Left", start: 2.75, end: 5.5, cue: "Reach your left arm forward." },
    { label: "Reset", start: 5.5, end: 6, cue: "Reset both feet." }
  ]);
});

test("missing and malformed metadata cannot create navigation labels or unusable intervals", () => {
  for (const coach of [undefined, null, [], "setup", 1]) assert.deepEqual(readCoachPhases(coach, 5), []);
  for (const duration of [null, "5", 0, NaN, Infinity]) {
    assert.deepEqual(readCoachPhases({ setup: { start: 0, cue: "Find the start." } }, duration), []);
  }
  assert.deepEqual(readCoachPhases({
    lower: null,
    bottom: { start: -0.02, cue: "Before the start." },
    press: { start: 0.1, cue: " " },
    stop: { start: "1", cue: "Number in a string." },
    settle: { start: Infinity, cue: "Non-finite second." },
    reset: { start: 5.01, cue: "Beyond the clip." },
    setup: { start: 0, cue: "Get ready." },
    hold: { start: 0, cue: "Duplicate timestamp." },
    reach_not_a_side: { start: 2, cue: "A valid cue without an approved label." },
    top: { start: 5, cue: "Cue exactly at final pose." }
  }, 5), [
    { label: "Set up", start: 0, end: 2, cue: "Get ready." },
    { label: null, start: 2, end: 5, cue: "A valid cue without an approved label." },
    { label: "Top", start: 5, end: 5, cue: "Cue exactly at final pose." }
  ]);
});

test("step-up phases keep their distinct labels without exposing unknown suffixed keys", () => {
  const phases = readCoachPhases({
    setup: { start: 0, cue: "Start behind the platform." },
    step_up: { start: 1, cue: "Press through your lead foot." },
    balance: { start: 3, cue: "Keep both hips level." },
    step_down: { start: 4, cue: "Lower the trailing foot first." },
    step_up_pending: { start: 5, cue: "Unknown phase label." }
  }, 6);
  assert.deepEqual(phases.map(({ label }) => label), ["Set up", "Step up", "Balance", "Step down", null]);
});

test("Kettlebell Swing exposes each phase of both swings and the return to the floor", () => {
  const phases = readCoachPhases({
    setup: { start: 0, cue: "Grip the bell with both hands." },
    hike: { start: .45, cue: "Hike the bell between your thighs." },
    drive: { start: .9, cue: "Drive through your hips." },
    float: { start: 1.55, cue: "Let the bell float to chest height." },
    lower: { start: 1.72, cue: "Let the bell swing down to you." },
    drive_again: { start: 2.25, cue: "Drive through your hips again." },
    float_again: { start: 2.9, cue: "Keep both arms long as the bell floats." },
    lower_again: { start: 3.07, cue: "Hinge as the bell swings down." },
    park: { start: 3.6, cue: "Guide the bell to the floor in front of you." },
    reset: { start: 4.32, cue: "Let the bell settle on the floor." }
  }, 4.8);
  assert.deepEqual(phases.map(({ label }) => label), [
    "Set up", "Hike", "Drive hips", "Float", "Lower",
    "Second drive", "Second float", "Second lower", "Set bell down", "Reset"
  ]);
});

test("Overhead Press exposes the setup, press, lockout, lowering, and reset cues", () => {
  const phases = readCoachPhases({
    setup: { start: 0, cue: "Set the bar across the front of your shoulders." },
    press: { start: .45, cue: "Move your chin back slightly as you press straight up." },
    lockout: { start: 1.95, cue: "Finish with arms straight and the bar overhead." },
    lower: { start: 2.45, cue: "Clear your chin and lower the bar under control." },
    reset: { start: 4.35, cue: "Settle the bar back onto your shoulders." }
  }, 4.8);
  assert.deepEqual(phases.map(({ label }) => label), ["Set up", "Press", "Lockout", "Lower", "Reset"]);
});

test("Hanging Knee Raise separates the knee lift from the pelvic curl", () => {
  const phases = readCoachPhases({
    hang: { start: 0, cue: "Start from a still hang." },
    raise: { start: .55, cue: "Lift both bent knees together." },
    curl: { start: 1.65, cue: "Curl your pelvis up toward your ribs." },
    hold: { start: 2.15, cue: "Pause briefly in the tuck." },
    lower: { start: 2.55, cue: "Lower both knees with control." },
    reset: { start: 4.65, cue: "Let your legs settle." }
  }, 5.2);
  assert.deepEqual(phases.map(({ label }) => label), ["Hang", "Raise", "Curl", "Hold", "Lower", "Reset"]);
});

test("Side Lunge identifies each phase on both the left and right", () => {
  const phases = readCoachPhases({
    setup: { start: 0, cue: "Stand with both feet flat." },
    lower_left: { start: .5, cue: "Sit back as your left knee bends." },
    bottom_left: { start: 1.9, cue: "Keep your right leg long." },
    return_left: { start: 2.25, cue: "Push through your left foot to stand tall at center." },
    lower_right: { start: 4.25, cue: "Sit back as your right knee bends." },
    bottom_right: { start: 5.65, cue: "Keep your left leg long." },
    return_right: { start: 6, cue: "Push through your right foot to stand tall at center." },
    reset: { start: 7.65, cue: "Reset in the same wide stance." }
  }, 8.4);
  assert.deepEqual(phases.map(({ label }) => label), [
    "Set up", "Lower · Left", "Bottom · Left", "Return · Left",
    "Lower · Right", "Bottom · Right", "Return · Right", "Reset"
  ]);
});

test("Hip Thrust gives the top position its own Hold phase", () => {
  const phases = readCoachPhases({
    setup: { start: 0, cue: "Set your upper back against the bench edge." },
    lift: { start: .5, cue: "Press through both feet to raise your hips." },
    hold: { start: 1.8, cue: "Pause with your shoulders, hips, and knees in line." },
    lower: { start: 2.45, cue: "Lower your hips with control." },
    reset: { start: 4.35, cue: "Keep both feet planted as you reset." }
  }, 4.8);
  assert.deepEqual(phases.map(({ label }) => label), ["Set up", "Lift", "Hold", "Lower", "Reset"]);
});

test("Single-Leg Romanian Deadlift identifies each hinge and return to a two-foot stance", () => {
  const phases = readCoachPhases({
    setup: { start: 0, cue: "Stand tall with both feet planted." },
    balance_right: { start: .42, cue: "Balance over your right foot." },
    hinge_right: { start: 1.15, cue: "Send your hips back as your left leg reaches behind." },
    hold_right: { start: 2.45, cue: "Pause with your hips square." },
    return_right: { start: 2.8, cue: "Press through your right foot to stand tall." },
    replant_right: { start: 4.12, cue: "Set your left foot down." },
    balance_left: { start: 5.62, cue: "Balance over your left foot." },
    hinge_left: { start: 6.35, cue: "Send your hips back as your right leg reaches behind." },
    hold_left: { start: 7.65, cue: "Pause with your hips square." },
    return_left: { start: 8, cue: "Press through your left foot to stand tall." },
    replant_left: { start: 9.32, cue: "Set your right foot down." }
  }, 10.4);
  assert.deepEqual(phases.map(({ label }) => label), [
    "Set up", "Balance · Right", "Hinge · Right", "Hold · Right", "Return · Right", "Reset stance · Right",
    "Balance · Left", "Hinge · Left", "Hold · Left", "Return · Left", "Reset stance · Left"
  ]);
});

test("High-Bar Back Squat shows separate lowering, pause, and standing phases", () => {
  const phases = readCoachPhases({
    setup: { start: 0, cue: "Stand with the bar across your upper traps and both feet planted." },
    lower: { start: .58, cue: "Bend at the hips and knees and let your knees follow your toes." },
    hold: { start: 2.15, cue: "Pause near parallel." },
    stand: { start: 2.55, cue: "Press through both feet to stand tall." },
    reset: { start: 4.65, cue: "Settle back into your standing stance." }
  }, 5.2);
  assert.deepEqual(phases.map(({ label }) => label), ["Set up", "Lower", "Hold", "Stand", "Reset"]);
});

test("Mountain Climbers gives each knee drive and the final plank a selectable phase", () => {
  const phases = readCoachPhases({
    setup: { start: 0, cue: "Plant your palms under your shoulders." },
    drive_right: { start: .42, cue: "Bring your right knee in and let your foot hover." },
    switch_left: { start: .98, cue: "Send your right leg back and bring the left knee in." },
    switch_right: { start: 1.76, cue: "Switch legs and keep your hips steady." },
    switch_left_again: { start: 2.54, cue: "Bring the left knee in again." },
    reset: { start: 3.44, cue: "Extend both legs to return to a straight plank." }
  }, 4.6);
  assert.deepEqual(phases.map(({ label }) => label),
    ["Set up", "Drive · Right", "Switch to left", "Switch to right", "Switch to left again", "Reset"]);
});

test("Dips separates the lowering, pause, and press back to support", () => {
  const phases = readCoachPhases({
    setup: { start: 0, cue: "Support yourself on straight arms." },
    lower: { start: .55, cue: "Bend your elbows back and lower with control." },
    hold: { start: 2.06, cue: "Pause near elbow height." },
    press: { start: 2.45, cue: "Press through both hands to return to support." },
    reset: { start: 4.63, cue: "Keep both feet clear as you settle." }
  }, 5.2);
  assert.deepEqual(phases.map(({ label }) => label), ["Set up", "Lower", "Hold", "Press", "Reset"]);
});

test("Skipping - Standard exposes all four phases in one short rope turn", () => {
  const phases = readCoachPhases({
    swing: { start: 0, cue: "Turn the rope forward with your wrists." },
    jump: { start: .27, cue: "Lift both feet just enough to clear the rope." },
    land: { start: .48, cue: "Land softly on the balls of both feet." },
    reset: { start: .63, cue: "Keep both handles near your hips as the next turn begins." }
  }, .75);
  assert.deepEqual(phases.map(({ label }) => label), ["Swing", "Jump", "Land", "Reset"]);
  assert.equal(phases.at(-1).end, .75);
});

test("Glute Bridge March identifies both bent-knee holds and the final lowering phase", () => {
  const phases = readCoachPhases({
    setup: { start: 0, cue: "Start with both feet flat." },
    raise: { start: .4, cue: "Lift your hips into a bridge." },
    lift_right: { start: 1.9, cue: "Lift your right knee with the knee still bent." },
    hold_right: { start: 2.9, cue: "Keep both hips level." },
    return_right: { start: 3.25, cue: "Set your right foot down." },
    switch_left: { start: 4.15, cue: "Settle both feet before changing sides." },
    lift_left: { start: 4.5, cue: "Lift your left knee with the knee still bent." },
    hold_left: { start: 5.5, cue: "Keep both hips level." },
    return_left: { start: 5.85, cue: "Set your left foot down." },
    lower: { start: 7.1, cue: "With both feet flat, lower your hips." },
    reset: { start: 8.32, cue: "Rest with both feet flat." }
  }, 8.8);
  assert.deepEqual(phases.map(({ label }) => label), [
    "Set up", "Raise", "Lift · Right", "Hold · Right", "Return · Right", "Switch to left",
    "Lift · Left", "Hold · Left", "Return · Left", "Lower", "Reset"
  ]);
});

test("jumping to Hold shows the Hold cue even when fractional seeking rounds below its start", () => {
  const duration = 6.5;
  const start = 1.9;
  const cues = readCoachPhases({
    lift: { start: 0.6, cue: "Lift your hips." },
    hold: { start, cue: "Keep breathing steadily." }
  }, duration).reverse();
  const seekTime = (start / duration) * duration;
  assert.ok(seekTime < start);
  assert.equal(coachCueAt(cues, seekTime, duration), "Keep breathing steadily.");
  assert.equal(coachCueAt(cues, start - 0.001, duration), "Lift your hips.");
  assert.equal(coachCueAt(cues, 0, duration), "");
});

test("every authored cue in the shipped GLBs has a reviewed label and spans its clip", async () => {
  const files = (await readdir(assets)).filter((file) => file.endsWith(".glb"));
  assert.ok(files.includes("bird-dog.glb"));
  assert.ok(files.includes("shoulder-internal-rotation-hold.glb"));
  for (const file of files) {
    const bytes = await readFile(new URL(file, assets));
    const document = JSON.parse(bytes.toString("utf8", 20, 20 + bytes.readUInt32LE(12)));
    const defaultCoach = document.nodes.find((node) => node.extras?.motion_id)?.extras.coach;
    for (const [index, animation] of document.animations.entries()) {
      const { extras, samplers } = animation;
      const coach = extras?.motion_id ? extras.coach : index === 0 ? defaultCoach : undefined;
      const title = `${file} (${animation.name})`;
      assert.ok(coach, `${title} should publish authored phase cues`);
      const duration = Math.max(...samplers.map(({ input }) => document.accessors[input].max[0]));
      const phases = readCoachPhases(coach, duration);
      assert.equal(phases.length, Object.keys(coach).length, title);
      assert.equal(phases[0].start, 0, title);
      assert.equal(phases.at(-1).end, duration, title);
      assert.ok(phases.every((phase) => phase.label && phase.end > phase.start), title);
      if (extras?.motion_id === "oedb-2494") {
        assert.deepEqual(phases.map(({ label }) => label), ["Set up", "Straighten", "Hold", "Return", "Reset"]);
      }
    }
  }
});
