import { execFile } from "node:child_process";
import { mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { promisify } from "node:util";

const args = process.argv.slice(2);
const poster = args[0]?.startsWith("--poster=") ? args.shift().slice("--poster=".length) : undefined;
const pullUpPhases = { id: "oedb-475", model: "pull-up", width: 320, height: 230,
  stages: [["hang", 0], ["top", .421], ["lower", .641]] };
const bridgePhases = { width: 390, height: 264, stages: [["setup", 0], ["top", .48], ["lower", .78]] };
const sideLiftPhases = { width: 390, height: 264, stages: [["setup", 0], ["right-lift", .26], ["left-lift", .76]] };
const phaseModels = new Map([
  ["--band-assisted-pull-up-phases", { id: "openbody-pull-up-band-assisted-3e8addc4e3", model: "band-assisted-pull-up",
    width: 640, height: 410, views: ["front", "side", "extra"],
    stages: [["hang", 0], ["set", .42 / 5.5], ["pull", .84 / 5.5], ["top", 2.10 / 5.5],
      ["lower", 2.62 / 5.5], ["reset", 4.72 / 5.5]] }],
  ["--barbell-hip-thrust-phases", { id: "oedb-294", model: "barbell-hip-thrust", width: 640, height: 410,
    views: ["side", "front", "extra"],
    stages: [["setup", 0], ["lift", 1.30 / 5.2], ["hold", 2.25 / 5.2], ["lower", 3.55 / 5.2], ["reset", 4.90 / 5.2]] }],
  ["--glute-bridge-march-phases", { id: "fitnesslog-bent-knee-glute-bridge-march", model: "glute-bridge-march",
    width: 640, height: 410, views: ["side", "front", "extra"],
    stages: [["setup", 0], ["raise", 1.15 / 8.8], ["lift_right", 2.45 / 8.8], ["hold_right", 3.05 / 8.8],
      ["return_right", 3.72 / 8.8], ["switch_left", 4.30 / 8.8], ["lift_left", 5.04 / 8.8],
      ["hold_left", 5.67 / 8.8], ["return_left", 6.28 / 8.8], ["lower", 7.63 / 8.8], ["reset", 8.62 / 8.8]] }],
  ["--single-leg-glute-bridge-phases", { id: "oedb-1740", model: "single-leg-glute-bridge",
    width: 640, height: 410, views: ["front", "side", "extra"],
    stages: [["setup", 0], ["raise", .24], ["hold", .48], ["lower", .78]] }],
  ["--low-platform-step-up-phases", { id: "fitnesslog-low-platform-step-up",
    model: "low-platform-step-up", width: 640, height: 410, views: ["front", "side", "extra"],
    stages: [["setup", 0], ["step-up", .24], ["balance", .47], ["step-down", .75]] }],
  ["--forward-step-down-heel-tap-phases", { id: "fitnesslog-forward-step-down-heel-tap",
    model: "forward-step-down-heel-tap", width: 640, height: 410, views: ["side", "front", "extra"],
    stages: [["setup", 0], ["reach", .60 / 6.2], ["lower", 1.75 / 6.2], ["tap", 2.9 / 6.2],
      ["return", 3.15 / 6.2], ["reset", 5.38 / 6.2]] }],
  ["--kneeling-band-lat-pulldown-phases", { id: "fitnesslog-kneeling-band-lat-pulldown",
    model: "kneeling-band-lat-pulldown", width: 640, height: 410, views: ["front", "side", "extra"],
    stages: [["setup", 0], ["pull", 1.42 / 6], ["pause", 2.25 / 6], ["return", 4.23 / 6], ["reset", 5.4 / 6]] }],
  ["--cable-lat-pulldown-phases", { id: "openbody-lat-pulldown-cable-e54b244975",
    model: "cable-lat-pulldown", width: 640, height: 410, views: ["front", "side", "extra"],
    stages: [["setup", 0], ["pull", .40 / 4.8], ["hold", 1.94 / 4.8], ["return", 2.45 / 4.8], ["reset", 4.30 / 4.8]] }],
  ["--standard-skipping-phases", { id: "oedb-595", model: "standard-skipping", width: 640, height: 410,
    views: ["side", "front", "extra"],
    stages: [["swing", 0], ["jump", .375 / .75], ["land", .53 / .75], ["reset", .68 / .75]] }],
  ["--cycling-phases", { id: "oedb-177", model: "cycling", width: 640, height: 410,
    views: ["side", "front", "extra"], stages: [["setup", 0], ["press", 1.2 / 5], ["return", 3.8 / 5]] }],
  ["--hanging-knee-raise-phases", { id: "oedb-978", model: "hanging-knee-raise", width: 640, height: 410,
    views: ["side", "front", "extra"],
    stages: [["hang", 0], ["raise", 1.05 / 5.2], ["curl", 1.96 / 5.2], ["hold", 2.25 / 5.2],
      ["lower", 3.55 / 5.2], ["reset", 4.85 / 5.2]] }],
  ["--hanging-leg-raise-phases", { id: "oedb-283", model: "hanging-leg-raise", width: 640, height: 410,
    views: ["side", "front", "extra"], stages: [["hang", 0], ["raise", 1.30 / 5.2], ["hold", 2.35 / 5.2],
      ["lower", 3.64 / 5.2], ["reset", 4.90 / 5.2]] }],
  ["--parallel-bar-dips-phases", { id: "oedb-194", model: "parallel-bar-dips", width: 640, height: 410,
    views: ["side", "front", "extra"],
    stages: [["setup", 0], ["lower", 1.28 / 5.2], ["hold", 2.22 / 5.2], ["press", 3.42 / 5.2], ["reset", 4.93 / 5.2]] }],
  ["--negative-pull-up-phases", { id: "fitnesslog-negative-pull-up", model: "negative-pull-up", width: 640, height: 410,
    stages: [["setup", 0], ["release", 1.15 / 6], ["lower", 3.40 / 6], ["hang", 5.3 / 6]] }],
  ["--incline-push-up-phases", { id: "oedb-1111", model: "incline-push-up", width: 390, height: 264,
    stages: [["setup", 0], ["lower", 1.24 / 5.2], ["bottom", 2.10 / 5.2], ["press", 3.64 / 5.2], ["reset", 4.70 / 5.2]] }],
  ["--knee-push-up-phases", { id: "oedb-1218", model: "knee-push-up", width: 390, height: 264,
    stages: [["setup", 0], ["lower", 1.24 / 5.2], ["bottom", 2.10 / 5.2], ["press", 3.64 / 5.2]] }],
  ["--pike-push-up-phases", { id: "oedb-454", model: "pike-push-up", width: 390, height: 264,
    views: ["side", "front", "extra"],
    stages: [["setup", 0], ["lower", 1.24 / 5.2], ["bottom", 2.30 / 5.2], ["press", 3.64 / 5.2], ["reset", 4.95 / 5.2]] }],
  ["--band-pull-apart-phases", { id: "openbody-band-pull-apart", model: "band-pull-apart", width: 390, height: 264,
    stages: [["setup", 0], ["pull", 1.24 / 5.2], ["hold", 2.10 / 5.2], ["return", 3.64 / 5.2]] }],
  ["--resistance-band-face-pull-phases", { id: "oedb-1732", model: "resistance-band-face-pull", width: 640, height: 410,
    views: ["front", "side", "extra"], stages: [["setup", 0], ["pull", 1.30 / 5.2],
      ["hold", 2.35 / 5.2], ["return", 3.55 / 5.2], ["reset", 4.85 / 5.2]] }],
  ["--dumbbell-split-squat-phases", { id: "oedb-1366", model: "dumbbell-split-squat", width: 390, height: 264,
    stages: [["setup", 0], ["lower", 1.24 / 5.2], ["bottom", 2.10 / 5.2], ["rise", 3.64 / 5.2]] }],
  ["--bodyweight-split-squat-phases", { id: "oedb-1907", model: "bodyweight-split-squat", width: 640, height: 410,
    views: ["front", "side", "extra"],
    stages: [["right-setup", 0], ["right-bottom", 1.95 / 12], ["switch-to-left", 4.35 / 12],
      ["left-setup", 6 / 12], ["left-bottom", 7.95 / 12], ["switch-to-right", 10.35 / 12]] }],
  ["--bodyweight-bulgarian-split-squat-phases", { id: "oedb-988", model: "bodyweight-bulgarian-split-squat", width: 640, height: 410,
    views: ["front", "side", "extra"],
    stages: [["right-setup", 0], ["right-bottom", 2.10 / 14], ["switch-to-left", 4.59 / 14],
      ["left-setup", 7 / 14], ["left-bottom", 9.10 / 14], ["switch-to-right", 11.59 / 14]] }],
  ["--prone-ywt-phases", { id: "oedb-1083", model: "prone-ywt-raises", width: 390, height: 264,
    stages: [["setup", 0], ["y", 1.85 / 10.6], ["w", 4.65 / 10.6], ["t", 7.30 / 10.6], ["lower", .865]] }],
  ["--reverse-snow-angel-phases", { id: "oedb-1215", model: "reverse-snow-angel", width: 640, height: 410,
    views: ["front", "side", "extra"], stages: [["setup", 0], ["sweep", 1.60 / 6.4],
      ["pause", 3.04 / 6.4], ["return", 4.82 / 6.4]] }],
  ["--standing-anti-rotation-phases", { id: "workoutdb-resistance-band-standing-an-fe6fc7dc0d",
    model: "standing-anti-rotation-hold", width: 390, height: 264,
    stages: [["setup", 0], ["reach", .21], ["hold", .52], ["return", .81]] }],
  ["--cable-pallof-press-phases", { id: "oedb-1194", model: "cable-pallof-press",
    width: 640, height: 410, views: ["front", "side", "extra"],
    stages: [["setup", 0], ["press", .45 / 5], ["hold", 1.80 / 5], ["return", 3.05 / 5], ["reset", 4.45 / 5]] }],
  ["--scapular-pull-up-phases", { id: "oedb-1435", model: "scapular-pull-up", width: 390, height: 264,
    views: ["front", "side", "extra"], stages: [["hang", 0], ["draw", .22], ["hold", .42], ["lower", .71]] }],
  ["--inverted-row-phases", { id: "oedb-1198", model: "inverted-row", width: 390, height: 264,
    stages: [["setup", 0], ["pull", .24], ["hold", .425], ["lower", .70]] }],
  ["--dumbbell-goblet-squat-phases", { id: "oedb-203", model: "dumbbell-goblet-squat", width: 390, height: 264,
    stages: [["setup", 0], ["lower", .26], ["bottom", .455], ["stand", .655]] }],
  ["--dumbbell-lateral-raise-phases", { id: "oedb-348", model: "dumbbell-lateral-raise",
    width: 640, height: 410, views: ["front", "side", "extra"],
    stages: [["setup", 0], ["raise", 1.05 / 4.4], ["top", 2.0 / 4.4], ["lower", 3.1 / 4.4], ["reset", 4.2 / 4.4]] }],
  ["--single-leg-romanian-deadlift-phases", { id: "oedb-1388", model: "single-leg-romanian-deadlift", width: 640, height: 410,
    views: ["side", "front", "extra"],
    stages: [["setup", 0], ["balance_right", .85 / 10.4], ["hinge_right", 1.80 / 10.4],
      ["hold_right", 2.60 / 10.4], ["return_right", 3.40 / 10.4], ["replant_right", 4.65 / 10.4],
      ["balance_left", 6.05 / 10.4], ["hinge_left", 7.00 / 10.4], ["hold_left", 7.80 / 10.4],
      ["return_left", 8.60 / 10.4], ["replant_left", 9.85 / 10.4]] }],
  ["--dumbbell-rdl-phases", { id: "oedb-1652", model: "dumbbell-romanian-deadlift",
    width: 640, height: 410, views: ["front", "side", "extra"],
    stages: [["setup", 0], ["hinge", 1.3 / 4], ["bottom", 2.05 / 4], ["return", 2.95 / 4], ["reset", .95]] }],
  ["--conventional-deadlift-phases", { id: "oedb-184", model: "conventional-deadlift", width: 640, height: 410,
    views: ["side", "front", "extra"],
    stages: [["setup", 0], ["lift", 1.15 / 4.8], ["lockout", 2.10 / 4.8], ["lower", 3.25 / 4.8], ["reset", 4.55 / 4.8]] }],
  ["--kettlebell-swing-phases", { id: "oedb-960", model: "kettlebell-swing", width: 640, height: 410,
    views: ["side", "front", "extra"],
    stages: [["setup", 0], ["hike", .78 / 4.8], ["drive", 1.16 / 4.8], ["float", 1.55 / 4.8],
      ["lower", 2.07 / 4.8], ["drive_again", 2.48 / 4.8], ["float_again", 2.90 / 4.8],
      ["lower_again", 3.40 / 4.8], ["park", 4.12 / 4.8], ["reset", 4.50 / 4.8]] }],
  ["--barbell-overhead-press-phases", { id: "oedb-687", model: "barbell-overhead-press", width: 640, height: 410,
    views: ["side", "front", "extra"],
    stages: [["setup", 0], ["press", .26], ["lockout", .46], ["lower", .72], ["reset", .95]] }],
  ["--barbell-rdl-phases", { id: "oedb-1700", model: "barbell-romanian-deadlift", width: 390, height: 264,
    stages: [["setup", 0], ["hinge", .325], ["bottom", .475], ["return", .7375]] }],
  ["--dumbbell-floor-press-phases", { id: "oedb-1084", model: "dumbbell-floor-press", width: 390, height: 264,
    stages: [["setup", 0], ["lower", .26], ["bottom", .44], ["press", .69]] }],
  ["--dumbbell-bench-press-phases", { id: "oedb-75", model: "dumbbell-bench-press", width: 390, height: 264,
    stages: [["setup", 0], ["lower", .26], ["bottom", .452], ["press", .69]] }],
  ["--flat-barbell-bench-press-phases", { id: "oedb-73", model: "flat-barbell-bench-press", width: 640, height: 410,
    views: ["front", "side", "extra"], stages: [["setup", 0], ["lower", .4 / 5], ["bottom", 2.2 / 5],
      ["press", 2.6 / 5], ["reset", 4.4 / 5]] }],
  ["--machine-chest-press-phases", { id: "oedb-129", model: "machine-chest-press",
    width: 640, height: 410, views: ["front", "side", "extra"],
    stages: [["setup", 0], ["press", 1.30 / 4.8], ["hold", 2.20 / 4.8], ["return", 3.40 / 4.8], ["reset", 4.55 / 4.8]] }],
  ["--machine-leg-press-phases", { id: "oedb-371", model: "machine-leg-press",
    width: 640, height: 410, views: ["front", "side", "extra"],
    stages: [["setup", 0], ["extend", 1.28 / 5.2], ["top", 2.10 / 5.2], ["return", 3.65 / 5.2], ["reset", 4.70 / 5.2]] }],
  ["--machine-leg-curl-phases", { id: "oedb-2495", model: "machine-leg-curl",
    width: 640, height: 410, views: ["front", "side", "extra"],
    stages: [["setup", 0], ["curl", 1.28 / 5.2], ["top", 2.10 / 5.2], ["return", 3.65 / 5.2], ["reset", 4.85 / 5.2]] }],
  ["--machine-leg-extension-phases", { id: "oedb-369", model: "machine-leg-extension",
    width: 640, height: 410, views: ["front", "side", "extra"],
    stages: [["setup", 0], ["extend", 1.28 / 5.2], ["top", 2.10 / 5.2], ["return", 3.65 / 5.2], ["reset", 4.85 / 5.2]] }],
  ["--machine-back-extension-phases", { id: "oedb-1143", model: "machine-back-extension",
    width: 640, height: 410, views: ["side", "front", "extra"],
    stages: [["setup", 0], ["lower", 1.28 / 5.2], ["bottom", 2.10 / 5.2], ["rise", 3.65 / 5.2], ["reset", 4.85 / 5.2]] }],
  ["--bent-over-two-dumbbell-row-phases", { id: "openbody-row-dumbbell-bent-over-e48eb744f6", model: "bent-over-two-dumbbell-row",
    width: 640, height: 410, views: ["front", "side", "extra"],
    stages: [["setup", 0], ["pull", 1.15 / 5.2], ["hold", 2.25 / 5.2], ["lower", 3.55 / 5.2]] }],
  ["--single-arm-dumbbell-row-phases", { id: "oedb-2502", model: "single-arm-dumbbell-row", width: 390, height: 264,
    views: ["front", "side", "extra"], stages: [["setup", 0], ["pull", .25], ["hold", .45], ["lower", .78]] }],
  ["--seated-cable-row-phases", { id: "oedb-1117", model: "seated-cable-row", width: 390, height: 264,
    views: ["front", "side", "extra"], stages: [["setup", 0], ["pull", .24], ["hold", .425], ["return", .7]] }],
  ["--scapular-set-phases", { id: "shoulder-blade-set", model: "shoulder-blade-set", width: 390, height: 264,
    views: ["front", "side", "extra"], stages: [["setup", 0], ["draw", .1125], ["hold", .425], ["release", .8625]] }],
  ["--wall-pushup-phases", { id: "shallow-wall-push-up", model: "shallow-wall-push-up", width: 390, height: 264,
    stages: [["setup", 0], ["bottom", .5], ["press", .75]] }],
  ["--forearm-plank-phases", { id: "oedb-2507", model: "forearm-plank", width: 390, height: 264,
    stages: [["setup", 0], ["hold", .45], ["lower", .831]] }],
  ["--high-plank-phases", { id: "openyoga-plank", model: "high-plank", width: 640, height: 410,
    views: ["front", "side", "extra"], stages: [["setup", 0], ["extend", .45 / 8], ["hold", 1.65 / 8],
      ["lower", 5.65 / 8], ["reset", 7.20 / 8]] }],
  ["--bird-dog-phases", { id: "oedb-1572", model: "bird-dog", width: 390, height: 264,
    views: ["front", "side", "extra"],
    stages: [["setup", 0], ["hold-right", 1.75 / 8], ["switch", 3.70 / 8],
      ["hold-left", 5.75 / 8], ["reset", 7.70 / 8]] }],
  ["--side-lift-phases", { ...sideLiftPhases, id: "supported-hip-abduction", model: "supported-hip-abduction" }],
  ["--banded-side-lift-phases", { ...sideLiftPhases, id: "supported-hip-abduction-band", model: "supported-hip-abduction-band" }],
  ["--bodyweight-bridge-phases", { ...bridgePhases, id: "glute-bridge", model: "glute-bridge" }],
  ["--banded-bridge-phases", { ...bridgePhases, id: "glute-bridge-band", model: "glute-bridge-band" }],
  ["--pushup-phases", { id: "floor-push-up", model: "push-up", width: 640, height: 410,
    stages: [["setup", 0], ["bottom", 0.5], ["press", 0.717]] }],
  ["--band-resisted-pushup-phases", { id: "fitnesslog-band-resisted-push-up", model: "band-resisted-push-up",
    width: 640, height: 410, views: ["front", "side", "extra"],
    stages: [["setup", 0], ["bottom", .5], ["press", .717]] }],
  ["--shoulder-press-phases", { id: "shoulder-internal-rotation-hold", model: "shoulder-internal-rotation-hold",
    width: 320, height: 360, views: ["front", "side", "extra"], stages: [["setup", 0], ["hold", .5], ["release", 6.55 / 7.30]] }],
  ["--heel-slide-phases", { id: "knee-warmup-slide", model: "knee-warmup-slide", width: 390, height: 264,
    views: ["front", "side", "extra"], stages: [["setup", 0], ["turn", .5], ["return", .717]] }],
  ["--quad-set-phases", { id: "quad-set", model: "quad-set", width: 390, height: 264,
    views: ["front", "side", "extra"], stages: [["setup", 0], ["press", .1125], ["hold", .425], ["release", .8625]] }],
  ["--high-bar-back-squat-phases", { id: "openbody-squat-barbell-high-bar-45849dfcd0", model: "high-bar-back-squat",
    width: 640, height: 410, views: ["side", "front", "extra"],
    stages: [["setup", 0], ["lower", 1.34 / 5.2], ["hold", 2.31 / 5.2], ["stand", 3.55 / 5.2], ["reset", 4.90 / 5.2]] }],
  ["--mountain-climbers-phases", { id: "openbody-mountain-climber", model: "mountain-climbers",
    width: 640, height: 410, views: ["side", "front", "extra"],
    stages: [["setup", 0], ["drive_right", .92 / 4.6], ["switch_left", 1.70 / 4.6], ["switch_right", 2.48 / 4.6],
      ["switch_left_again", 3.28 / 4.6], ["reset", 4.25 / 4.6]] }],
  ["--squat-phases", { id: "oedb-1312", model: "bodyweight-squat", width: 320, height: 265,
    stages: [["setup", 0], ["bottom", .46], ["rise", .68]] }],
  ["--forward-lunge-phases", { id: "fitnesslog-alternating-forward-lunge", model: "forward-lunge", width: 640, height: 410,
    views: ["side", "front", "extra"],
    stages: [["setup", 0], ["step_right", .72 / 8], ["heel_touch_right", 1.10 / 8],
      ["bottom_right", 2.10 / 8], ["return_right", 3.22 / 8], ["bottom_left", 6.10 / 8], ["reset", 7.85 / 8]] }],
  ["--side-lunge-phases", { id: "oedb-986", model: "side-lunge", width: 640, height: 410,
    views: ["front", "side", "extra"],
    stages: [["setup", 0], ["lower_left", 1.25 / 8.4], ["bottom_left", 2.05 / 8.4], ["return_left", 3.10 / 8.4],
      ["lower_right", 5.00 / 8.4], ["bottom_right", 5.80 / 8.4], ["return_right", 6.85 / 8.4], ["reset", 8.00 / 8.4]] }],
  ["--reverse-lunge-phases", { id: "oedb-1102", model: "reverse-lunge", width: 320, height: 265,
    views: ["side", "front", "extra"],
    stages: [["right-step", .106], ["right-bottom", .23], ["left-step", .606], ["left-bottom", .73]] }],
  ["--hip-hinge-phases", { id: "hip-hinge", model: "hip-hinge", width: 390, height: 264,
    stages: [["setup", 0], ["hold", .5], ["return", .738]] }],
  ["--kickstand-hinge-phases", { id: "kickstand-hip-hinge", model: "kickstand-hip-hinge", width: 390, height: 264,
    stages: [["right-setup", 0], ["right-bottom", .167], ["step", .347], ["left-bottom", .667]] }],
  ["--calf-raise-phases", { id: "double-leg-calf-raise", model: "double-leg-calf-raise", width: 390, height: 264,
    stages: [["setup", 0], ["top", .5], ["lower", .725]] }],
  ["--single-leg-calf-raise-phases", { id: "oedb-1203", model: "double-leg-calf-raise", width: 640, height: 410,
    views: ["front", "side", "extra"], stages: [["setup", 0], ["right-foot-clear", 1.85 / 6.4],
      ["left-heel-peak", 3.35 / 6.4], ["left-heel-down", 4.85 / 6.4], ["reset", 6.20 / 6.4]] }],
  ["--standing-machine-calf-raise-phases", { id: "oedb-622", model: "standing-machine-calf-raise",
    width: 640, height: 410, views: ["front", "side", "extra"],
    stages: [["setup", 0], ["rise", .45 / 4.8], ["hold", 1.80 / 4.8], ["lower", 2.45 / 4.8], ["reset", 4.35 / 4.8]] }],
  ["--chair-rise-phases", { id: "chair-sit-to-stand", model: "chair-sit-to-stand", width: 390, height: 264,
    stages: [["setup", 0], ["transfer", .142], ["stand", .34], ["lower", .71]] }],
  ["--low-band-row-phases", { id: "low-band-row", model: "low-band-row", width: 390, height: 264,
    views: ["front", "side", "extra"], stages: [["setup", 0], ["stop", .5], ["return", .738]] }],
  ["--single-arm-band-row-phases", { id: "single-arm-band-row", model: "single-arm-band-row", width: 390, height: 264,
    views: ["front", "side", "extra"],
    stages: [["right-stop", 2.05 / 12], ["pass-left", 4.45 / 12], ["left-stop", 7.95 / 12], ["pass-right", 10.45 / 12]] }],
  ["--dead-bug-phases", { id: "arms-down-dead-bug", model: "arms-down-dead-bug", width: 390, height: 264,
    stages: [["setup", 0], ["right-hover", .25], ["left-hover", .75]] }],
  ["--standard-dead-bug-phases", { id: "oedb-2505", model: "dead-bug", width: 640, height: 410,
    views: ["side", "front", "extra"],
    stages: [["setup", 0], ["reach_left", 1.15 / 8], ["hover_left", 2.10 / 8],
      ["return_left", 2.95 / 8], ["switch", 4.12 / 8], ["reach_right", 5.15 / 8],
      ["hover_right", 6.10 / 8], ["return_right", 6.95 / 8], ["reset", 7.925 / 8]] }],
  ["--lying-leg-raise-phases", { id: "oedb-376", model: "lying-leg-raise", width: 640, height: 410,
    views: ["side", "front", "extra"],
    stages: [["setup", 0], ["raise", 1.10 / 4.85], ["hold", 2.00 / 4.85],
      ["lower", 3.38 / 4.85], ["reset", 4.58 / 4.85]] }],
  ["--curl-up-phases", { id: "short-curl-up", model: "short-curl-up", width: 390, height: 264,
    stages: [["setup", 0], ["top", .5], ["return", .77]] }],
  ["--side-plank-phases", { id: "fitnesslog-forearm-side-plank", model: "side-plank", width: 390, height: 264,
    stages: [["setup", 0], ["hold", .45], ["lower", .78]] }],
  ["--pull-up-phases", pullUpPhases],
  ["--pull-up-grip-phases", { ...pullUpPhases, grip: true }]
]);
const phaseModel = phaseModels.get(args[0]);
const [playwrightPath, outputPath, chromiumExecutable] = phaseModel ? args.slice(1) : args;
if (!playwrightPath || !outputPath) {
  throw new Error(`Usage: node tools/motion/capture-catalog-posters.mjs [--poster=NAME|${[...phaseModels.keys()].join("|")}] PLAYWRIGHT_MODULE OUTPUT_DIRECTORY [CHROMIUM]`);
}

const run = promisify(execFile);
const app = new URL("../../app/", import.meta.url);
const phaseRecipes = new Map();
if (phaseModel) {
  const { id, model, stages, grip, views = ["front", "side"] } = phaseModel;
  for (const view of views) {
    for (const [phase, progress] of stages) {
      phaseRecipes.set(`${model}-${view}-${phase}`, { id, model, view, progress, grip });
    }
  }
}
const { width, height } = phaseModel || { width: 640, height: 410 };
const catalogRecipes = new Map([
  ["band-resisted-push-up", { id: "fitnesslog-band-resisted-push-up", view: "extra", progress: 0 }],
  ["low-platform-step-up", { id: "fitnesslog-low-platform-step-up", view: "extra", progress: .47 }],
  ["forward-step-down-heel-tap", { id: "fitnesslog-forward-step-down-heel-tap", view: "extra", progress: 2.9 / 6.2 }],
  ["kneeling-band-lat-pulldown", { id: "fitnesslog-kneeling-band-lat-pulldown", view: "extra", progress: 2.25 / 6 }],
  ["incline-push-up", { id: "oedb-1111", view: "side", progress: 1.24 / 5.2 }],
  ["negative-pull-up", { id: "fitnesslog-negative-pull-up", view: "side", progress: 0 }],
  ["knee-push-up", { id: "oedb-1218", view: "side", progress: 0 }],
  ["pike-push-up", { id: "oedb-454", view: "extra", progress: 2.30 / 5.2 }],
  ["band-pull-apart", { id: "openbody-band-pull-apart", view: "front", progress: 2.30 / 5.2 }],
  ["resistance-band-face-pull", { id: "oedb-1732", view: "extra", progress: 2.35 / 5.2 }],
  ["band-terminal-knee-extension", { id: "oedb-2494", model: "bodyweight-squat", view: "side", progress: 0 }],
  ["dumbbell-split-squat", { id: "oedb-1366", view: "side", progress: 2.30 / 5.2 }],
  ["bodyweight-split-squat", { id: "oedb-1907", view: "side", progress: 1.95 / 12 }],
  ["bodyweight-bulgarian-split-squat", { id: "oedb-988", view: "extra", progress: 2.10 / 14 }],
  ["prone-ywt-raises", { id: "oedb-1083", view: "front", progress: 5 / 10.6 }],
  ["reverse-snow-angel", { id: "oedb-1215", view: "front", progress: 1.60 / 6.4 }],
  ["standing-anti-rotation-hold", { id: "workoutdb-resistance-band-standing-an-fe6fc7dc0d", view: "front", progress: .52 }],
  ["cable-pallof-press", { id: "oedb-1194", view: "front", progress: 2.00 / 5 }],
  ["scapular-pull-up", { id: "oedb-1435", view: "front", progress: .42 }],
  ["inverted-row", { id: "oedb-1198", view: "side", progress: 0.425 }],
  ["shoulder-blade-set", { id: "shoulder-blade-set", view: "front", progress: 0.425 }],
  ["shallow-wall-push-up", { id: "shallow-wall-push-up", view: "side", progress: 0.5 }],
  ["supported-hip-abduction", { id: "supported-hip-abduction", view: "front", progress: 0 }],
  ["supported-hip-abduction-band", { id: "supported-hip-abduction-band", view: "front", progress: 0 }],
  ["arms-down-dead-bug", { id: "arms-down-dead-bug", view: "side", progress: 0.25 }],
  ["dead-bug", { id: "oedb-2505", view: "extra", progress: 2.10 / 8 }],
  ["lying-leg-raise", { id: "oedb-376", view: "side", progress: 2.00 / 4.85 }],
  ["short-curl-up", { id: "short-curl-up", view: "side", progress: 0.5 }],
  ["reverse-crunch", { id: "oedb-1772", view: "side", progress: 1.8 / 4.8 }],
  ["hanging-knee-raise", { id: "oedb-978", view: "extra", progress: 2.25 / 5.2 }],
  ["hanging-leg-raise", { id: "oedb-283", view: "extra", progress: 2.35 / 5.2 }],
  ["hollow-body-hold", { id: "oedb-2510", view: "side", progress: 3.2 / 9.4 }],
  ["ab-wheel-rollout", { id: "oedb-1573", view: "side", progress: 2.60 / 5.6 }],
  ["low-band-row", { id: "low-band-row", view: "side", progress: 0.5 }],
  ["single-arm-band-row", { id: "single-arm-band-row", view: "front", progress: 0.37 }],
  ["double-leg-calf-raise", { id: "double-leg-calf-raise", view: "side", progress: 0.5 }],
  ["single-leg-calf-raise", { id: "oedb-1203", model: "double-leg-calf-raise", view: "extra", progress: 3.35 / 6.4 }],
  ["standing-machine-calf-raise", { id: "oedb-622", view: "front", progress: 2.00 / 4.8 }],
  ["chair-sit-to-stand", { id: "chair-sit-to-stand", view: "side", progress: 0.142 }],
  ["hip-hinge", { id: "hip-hinge", view: "side", progress: 0.5 }],
  ["kickstand-hip-hinge", { id: "kickstand-hip-hinge", view: "side", progress: 0.167 }],
  ["glute-bridge", { id: "glute-bridge", view: "side", progress: 0.48 }],
  ["barbell-hip-thrust", { id: "oedb-294", view: "extra", progress: 2.25 / 5.2 }],
  ["glute-bridge-march", { id: "fitnesslog-bent-knee-glute-bridge-march", view: "extra", progress: 3.05 / 8.8 }],
  ["single-leg-glute-bridge", { id: "oedb-1740", view: "extra", progress: 0.48 }],
  ["glute-bridge-band", { id: "glute-bridge-band", view: "front", progress: 0.48 }],
  ["dumbbell-floor-press", { id: "oedb-1084", view: "side", progress: .44 }],
  ["flat-barbell-bench-press", { id: "oedb-73", view: "front", progress: 2.2 / 5 }],
  ["dumbbell-bench-press", { id: "oedb-75", view: "front", progress: 0.452 }],
  ["machine-back-extension", { id: "oedb-1143", view: "extra", progress: 2.10 / 5.2 }],
  ["machine-chest-press", { id: "oedb-129", view: "extra", progress: 2.20 / 4.8 }],
  ["machine-leg-press", { id: "oedb-371", view: "extra", progress: 2.10 / 5.2 }],
  ["machine-leg-curl", { id: "oedb-2495", view: "extra", progress: 2.10 / 5.2 }],
  ["machine-leg-extension", { id: "oedb-369", view: "extra", progress: 2.10 / 5.2 }],
  ["cable-lat-pulldown", { id: "openbody-lat-pulldown-cable-e54b244975", view: "front", progress: .40 / 4.8 }],
  ["dumbbell-lateral-raise", { id: "oedb-348", view: "front", progress: 2.0 / 4.4 }],
  ["single-leg-romanian-deadlift", { id: "oedb-1388", view: "extra", progress: 2.60 / 10.4 }],
  ["dumbbell-romanian-deadlift", { id: "oedb-1652", view: "extra", progress: 2.05 / 4 }],
  ["barbell-overhead-press", { id: "oedb-687", view: "extra", progress: .46 }],
  ["barbell-romanian-deadlift", { id: "oedb-1700", view: "side", progress: 0.325 }],
  ["conventional-deadlift", { id: "oedb-184", view: "extra", progress: 0 }],
  ["kettlebell-swing", { id: "oedb-960", view: "extra", progress: 1.55 / 4.8 }],
  ["bent-over-two-dumbbell-row", { id: "openbody-row-dumbbell-bent-over-e48eb744f6", view: "extra", progress: 2.25 / 5.2 }],
  ["single-arm-dumbbell-row", { id: "oedb-2502", view: "front", progress: .45 }],
  ["seated-cable-row", { id: "oedb-1117", view: "front", progress: 0.36 }],
  ["high-bar-back-squat", { id: "openbody-squat-barbell-high-bar-45849dfcd0", view: "extra", progress: 2.31 / 5.2 }],
  ["mountain-climbers", { id: "openbody-mountain-climber", view: "extra", progress: .92 / 4.6 }],
  ["bodyweight-squat", { id: "oedb-1312", view: "side", progress: 0.46 }],
  ["pull-up", { id: "oedb-475", view: "front", progress: 0.36 }],
  ["band-assisted-pull-up", { id: "openbody-pull-up-band-assisted-3e8addc4e3", view: "front", progress: 2.10 / 5.50 }],
  ["parallel-bar-dips", { id: "oedb-194", view: "extra", progress: 2.22 / 5.2 }],
  ["chin-up", { id: "oedb-152", view: "extra", progress: 2.45 / 5.6 }],
  ["standard-skipping", { id: "oedb-595", view: "extra", progress: .375 / .75 }],
  ["cycling", { id: "oedb-177", view: "extra", progress: 1.2 / 5 }],
  ["forearm-plank", { id: "oedb-2507", view: "side", progress: 0.5 }],
  ["high-plank", { id: "openyoga-plank", view: "side", progress: 3.25 / 8 }],
  ["side-plank", { id: "fitnesslog-forearm-side-plank", view: "front", progress: 0.5 }],
  ["forward-lunge", { id: "fitnesslog-alternating-forward-lunge", view: "extra", progress: 2.10 / 8 }],
  ["side-lunge", { id: "oedb-986", view: "front", progress: 2.05 / 8.4 }],
  ["reverse-lunge", { id: "oedb-1102", view: "side", progress: 0.23 }],
  ["wall-sit", { id: "oedb-718", view: "side", progress: 0.5 }],
  ["dumbbell-goblet-squat", { id: "oedb-203", view: "side", progress: 0.42 }],
  ["dumbbell-biceps-curl", { id: "oedb-92", view: "front", progress: 0.42 }],
  ["bird-dog", { id: "oedb-1572", view: "extra", progress: 1.95 / 8 }]
]);
const recipes = phaseModel ? phaseRecipes : new Map([...catalogRecipes].filter(([name]) => poster === undefined || name === poster));
if (poster !== undefined && (phaseModel || !recipes.size)) throw new Error(`Unknown poster recipe: ${poster}`);
const { chromium } = await import(pathToFileURL(resolve(playwrightPath)));
const assets = new Map([
  ["animations/viewer.js", "text/javascript; charset=utf-8"],
  ...[...recipes].map(([name, recipe]) => [`animations/${recipe.model ?? name}.glb`, "model/gltf-binary"])
]);
const html = `<!doctype html><meta charset="utf-8"><style>
html, body { width: ${width}px; height: ${height}px; margin: 0; overflow: hidden; background: #f4f8f3 }
canvas { display: block; width: ${width}px; height: ${height}px }
</style><canvas></canvas>`;
const server = createServer(async (request, response) => {
  if (request.url === "/") {
    response.writeHead(200, { "Content-Type": "text/html; charset=utf-8" }).end(html);
    return;
  }
  const file = request.url.slice(1);
  if (assets.has(file)) {
    try {
      const body = await readFile(new URL(file, app));
      response.writeHead(200, { "Content-Type": assets.get(file) }).end(body);
      return;
    } catch (error) {
      console.error(error.message);
    }
  }
  response.writeHead(404).end();
});

await new Promise((done, reject) => {
  server.once("error", reject);
  server.listen(0, "127.0.0.1", done);
});
let browser;
let scratch;
try {
  await mkdir(outputPath, { recursive: true });
  scratch = await mkdtemp(join(tmpdir(), "fitness-catalog-posters-"));
  browser = await chromium.launch({ executablePath: chromiumExecutable, headless: true });
  const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: 1 });
  for (const [name, recipe] of recipes) {
    await page.goto(`http://127.0.0.1:${server.address().port}/`);
    await page.evaluate(async ({ id, view, progress, grip }) => {
      const { createPreview } = await import("/animations/viewer.js");
      window.preview = await createPreview(document.querySelector("canvas"), {
        clip: id,
        signal: AbortSignal.timeout(10_000),
        onUnavailable() { throw new Error("WebGL was lost during poster capture"); }
      });
      window.preview.setView(view);
      if (grip) window.preview.setGripFocus(true);
      window.preview.seek(progress);
      await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
    }, recipe);
    const png = join(scratch, `${name}.png`);
    const webp = join(outputPath, `${name}-still.webp`);
    await page.locator("canvas").screenshot({ path: png });
    await page.evaluate(() => window.preview.dispose());
    await run("cwebp", ["-quiet", "-q", "86", png, "-o", webp]);
    console.log(webp);
  }
} finally {
  await browser?.close();
  server.closeAllConnections();
  await new Promise((done) => server.close(done));
  if (scratch) await rm(scratch, { recursive: true, force: true });
}
