import { strict as assert } from "node:assert";
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdir, mkdtemp, readFile, rename, rm, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { promisify } from "node:util";

const run = promisify(execFile);
const recipes = new Map([
  ["shallow-wall-push-up", { duration: 4, gifBudget: 190_292 }],
  ["hip-hinge", { duration: 4, gifBudget: 168_481 }],
  ["floor-push-up", {
    model: "push-up", duration: 4, gifBudget: 294_912, posterBudget: 8_192, width: 448, height: 287, dither: "none"
  }],
  ["knee-warmup-slide", {
    duration: 4, gifBudget: 147_456, posterBudget: 12_288, width: 448, height: 287,
    view: "extra", cameraLabel: "Overhead", contactProfile: true
  }],
  ["supine-heel-slide", {
    duration: 8, gifBudget: 186_662, posterBudget: 15_482, width: 448, height: 287,
    view: "front", cameraLabel: "Overhead", contactProfile: true
  }],
  ["supine-march", {
    duration: 8, gifBudget: 167_476, posterBudget: 15_712, width: 448, height: 287,
    view: "front", cameraLabel: "Overhead", contactProfile: true
  }],
  ["quad-set", {
    duration: 8, gifBudget: 57_344, posterBudget: 12_288, width: 448, height: 287,
    view: "extra", cameraLabel: "Overhead", wideStacked: true, dither: "none"
  }],
  ["shoulder-internal-rotation-hold", {
    duration: 7.3, gifBudget: 122_880, posterBudget: 12_288, width: 448, height: 287,
    view: "front", cameraLabel: "Front", shoulderEffort: true, dither: "none"
  }],
  ["shoulder-blade-set", {
    duration: 8, gifBudget: 122_880, posterBudget: 12_288, width: 448, height: 287,
    view: "extra", cameraLabel: "Rear", dither: "none"
  }],
  ["arms-down-dead-bug", {
    duration: 8, gifBudget: 227_860, posterBudget: 8_300, width: 448, height: 287, dither: "none"
  }],
  ["short-curl-up", { duration: 4, gifBudget: 174_080, posterBudget: 6_480, dither: "none" }],
  ["supported-hip-abduction", {
    duration: 10, gifBudget: 276_012, posterBudget: 8_192, width: 448, height: 287,
    view: "front", cameraLabel: "Front", dither: "none"
  }],
  ["supported-hip-abduction-band", {
    duration: 10, gifBudget: 308_738, posterBudget: 8_192, width: 448, height: 287,
    view: "front", cameraLabel: "Front", dither: "none"
  }],
  ["glute-bridge", {
    duration: 5.6, gifBudget: 225_280, posterBudget: 12_288, width: 448, height: 287,
    view: "front", cameraLabel: "Overhead", contactProfile: true
  }],
  ["glute-bridge-band", {
    duration: 6, gifBudget: 225_280, posterBudget: 12_288, width: 448, height: 287,
    view: "front", cameraLabel: "Overhead", contactProfile: true
  }],
  ["kickstand-hip-hinge", {
    duration: 12, gifBudget: 540_672, posterBudget: 8_192, width: 400, height: 256, frameRate: 12.5,
    view: "front", cameraLabel: "Front", sideBySide: true, dither: "none"
  }],
  ["double-leg-calf-raise", {
    duration: 4, gifBudget: 245_760, posterBudget: 8_192,
    view: "front", cameraLabel: "Front", sideBySide: true, dither: "none"
  }]
]);
const [clip, playwright = "playwright", destinationArg = `app/exercise-demos/${clip}.gif`] = process.argv.slice(2);
const recipe = recipes.get(clip);
if (!recipe) throw new Error(`Choose a clip: ${[...recipes.keys()].join(", ")}.`);
const { chromium } = await import(playwright === "playwright" ? playwright : pathToFileURL(resolve(playwright)).href);
const destination = resolve(destinationArg);
const {
  model = clip, duration: expectedDuration, gifBudget, posterBudget, width = 512, height = 328,
  view = "side", cameraLabel = "Side", contactProfile = false, sideBySide = false, wideStacked = false,
  shoulderEffort = false, frameRate = 20
} = recipe;
if (posterBudget && !destination.endsWith(".gif")) throw new Error("A GIF filename is required to name the companion still.");
const app = new URL("../../app/", import.meta.url);
// Wide captures expand the authored knee-focused frustum horizontally to show the supported trunk.
const stageWidth = wideStacked ? 928 : width;
const stageHeight = wideStacked ? 160 : height;
const assetTypes = new Map([
  ["/animations/viewer.js", "application/javascript"],
  [`/animations/${model}.glb`, "model/gltf-binary"]
]);
const assets = new Map(await Promise.all([...assetTypes].map(async ([path, type]) => [path, {
  type, bytes: await readFile(new URL(path.slice(1), app))
}])));
const server = createServer((request, response) => {
  if (request.method === "GET" && request.url === "/") {
    response.writeHead(200, { "Content-Type": "text/html" });
    response.end(`<!doctype html><meta charset="utf-8"><canvas style="width:${stageWidth}px;height:${stageHeight}px;display:block"></canvas>`);
  } else if (request.method === "GET" && assets.has(request.url)) {
    const { type, bytes } = assets.get(request.url);
    response.writeHead(200, { "Content-Type": type });
    response.end(bytes);
  } else response.writeHead(404).end();
});

const work = await mkdtemp(join(tmpdir(), "fitness-standing-gif-"));
let browser;
try {
  await new Promise((ready, fail) => server.listen(0, "127.0.0.1", ready).once("error", fail));
  const origin = `http://127.0.0.1:${server.address().port}`;
  browser = await chromium.launch({ channel: "chrome", headless: true });
  const page = await browser.newPage({ viewport: { width: stageWidth + 40, height: stageHeight + 30 }, deviceScaleFactor: 1 });
  await page.route("**/*", (route) => new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
  await page.goto(`${origin}/`);
  const captured = await page.evaluate(async ({ clip, width, height, frameRate, expectedDuration, view, cameraLabel,
    contactProfile, sideBySide, wideStacked, shoulderEffort }) => {
    const { createPreview } = await import("/animations/viewer.js");
    const stage = document.querySelector("canvas");
    const effort = shoulderEffort ? document.createElement("canvas") : undefined;
    if (effort) effort.hidden = true;
    const preview = await createPreview(stage, {
      clip, signal: new AbortController().signal, quality: "default",
      shoulderEffortCanvas: effort,
      onUnavailable() { throw new Error("Detailed capture lost the WebGL context"); }
    });
    try {
      const { duration } = preview.getTimeline();
      const phases = preview.getPhases();
      const frames = [];
      if (Math.abs(duration - expectedDuration) > 0.001 || phases.length < 3) throw new Error("Unexpected fallback choreography");
      const output = document.createElement("canvas");
      output.width = width;
      output.height = height;
      const context = output.getContext("2d");
      const imageHeight = height - 27;
      const imageWidth = Math.round(imageHeight * stage.width / stage.height);
      const proportion = height / 328;
      const paneWidth = width / 2;
      const stripInset = wideStacked ? Math.round(stage.width / 6) : 0;
      const stripWidth = stage.width - stripInset;
      const stripHeight = Math.round(width * stage.height / stripWidth);
      const lowerStripTop = height - stripHeight - 4;
      // These standing views are narrow enough to show both at full height.
      function drawStandingPane(x) {
        const sourceWidth = paneWidth * stage.height / imageHeight;
        context.drawImage(stage, (stage.width - sourceWidth) / 2, 0, sourceWidth, stage.height,
          x, 27, paneWidth, imageHeight);
      }
      // Crop blank vertical space so both views fit without further reducing their horizontal scale.
      function drawStrip(top, stripHeight, outputTop) {
        const transform = 0.86;
        const stripWidth = Math.round(stage.width * transform);
        context.drawImage(stage, 0, top * proportion, stage.width, stripHeight * proportion,
          Math.round((width - stripWidth) / 2), outputTop * proportion, stripWidth, Math.round(stripHeight * proportion * transform));
      }
      preview.setView(view);
      for (let frame = 0; frame < Math.round(duration * frameRate); frame += 1) {
        const time = frame / frameRate;
        if (contactProfile || sideBySide || wideStacked) preview.setView(view);
        preview.seek(time / duration);
        const phase = phases.find(({ start, end }) => time >= start && time < end);
        context.fillStyle = "#f4f8f3";
        context.fillRect(0, 0, width, height);
        if (contactProfile) {
          drawStrip(77, 174, 27);
          preview.setView("side");
          drawStrip(86, 148, 198);
        } else if (sideBySide) {
          drawStandingPane(0);
          preview.setView("side");
          drawStandingPane(paneWidth);
        } else if (wideStacked) {
          context.drawImage(stage, stripInset, 0, stripWidth, stage.height, 0, 27, width, stripHeight);
          preview.setView("side");
          context.drawImage(stage, stripInset, 0, stripWidth, stage.height, 0, lowerStripTop, width, stripHeight);
        } else {
          const x = Math.round((width - imageWidth) / 2);
          context.drawImage(stage, x, 27, imageWidth, imageHeight);
          if (clip === "floor-push-up") {
            // The upper-left inset shows both elbows without covering the side view.
            const inset = { x: 14, y: 30, width: 134, height: 116 };
            const scale = inset.height / stage.height;
            const sourceWidth = inset.width / scale;
            preview.setView("front");
            context.drawImage(stage, (stage.width - sourceWidth) / 2, 0, sourceWidth, stage.height,
              inset.x, inset.y, inset.width, inset.height);
            context.strokeStyle = "#b9d1c5";
            context.strokeRect(inset.x, inset.y, inset.width, inset.height);
            context.fillStyle = "#1d4d3e";
            context.font = "bold 15px Arial, sans-serif";
            context.textAlign = "left";
            context.fillText("Foot end", inset.x + 7, inset.y + 16);
            preview.setView(view);
          }
          if (effort && phase?.label === "Hold") {
            if (effort.hidden || effort.dataset.effortDisplay !== "arrows") throw new Error("The hold lost its pressure arrows");
            context.drawImage(effort, x, 27, imageWidth, imageHeight);
          } else if (effort && !effort.hidden) {
            throw new Error("The pressure arrows appeared outside the hold");
          }
        }
        context.fillStyle = "#1d4d3e";
        context.font = `bold ${Math.round(17 * proportion)}px Arial, sans-serif`;
        context.textAlign = "left";
        context.fillText(cameraLabel, 15, Math.round(21 * proportion));
        if (contactProfile) context.fillText("Side", 15, Math.round(194 * proportion));
        if (sideBySide) context.fillText("Side", paneWidth + 15, Math.round(21 * proportion));
        if (wideStacked) context.fillText("Side", 15, lowerStripTop - 5);
        context.textAlign = "right";
        context.fillText(phase?.label ?? "Setup", width - 15, Math.round(21 * proportion));
        frames.push(output.toDataURL("image/png").split(",")[1]);
      }
      return { duration, frames, phases };
    } finally { preview.dispose(); }
  }, { clip, width, height, frameRate, expectedDuration, view, cameraLabel, contactProfile, sideBySide, wideStacked, shoulderEffort });
  for (const [index, frame] of captured.frames.entries()) {
    await writeFile(join(work, `${String(index).padStart(3, "0")}.png`), Buffer.from(frame, "base64"));
  }
  const gif = join(work, "preview.gif");
  const dither = recipe.dither ?? (contactProfile ? "none" : "bayer:bayer_scale=4");
  await run("ffmpeg", ["-nostdin", "-v", "error", "-framerate", String(frameRate), "-i", join(work, "%03d.png"),
    "-filter_complex_threads", "1", "-filter_complex",
    `split[frames][colors];[colors]palettegen=stats_mode=diff:max_colors=48[palette];[frames][palette]paletteuse=dither=${dither}:diff_mode=rectangle`,
    "-threads", "1", "-gifflags", "+offsetting+transdiff", "-loop", "0", gif]);
  const bytes = await readFile(gif);
  assert.ok(bytes.length <= gifBudget, `${clip} exceeds its ${gifBudget}-byte GIF budget (${bytes.length} bytes)`);
  let poster;
  if (posterBudget) {
    const still = join(work, "preview-still.webp");
    await run("cwebp", ["-quiet", "-q", "86", "-m", "6", "-metadata", "none", join(work, "000.png"), "-o", still]);
    poster = await readFile(still);
    assert.ok(poster.length <= posterBudget, `${clip} exceeds its ${posterBudget}-byte still budget (${poster.length} bytes)`);
  }
  await mkdir(dirname(destination), { recursive: true });
  const targetDirectory = await mkdtemp(join(dirname(destination), `.${clip}-`));
  try {
    const pending = join(targetDirectory, "output.gif");
    await writeFile(pending, bytes);
    if (poster) {
      const pendingPoster = join(targetDirectory, "output-still.webp");
      await writeFile(pendingPoster, poster);
      await rename(pendingPoster, destination.replace(/\.gif$/, "-still.webp"));
    }
    await rename(pending, destination);
  } finally { await rm(targetDirectory, { recursive: true, force: true }); }
  const digest = (data) => createHash("sha256").update(data).digest("hex");
  const sources = Object.fromEntries([...assets].map(([path, asset]) => [path, digest(asset.bytes)]));
  console.log(JSON.stringify({ clip, view, cameraLabel, ...((contactProfile || sideBySide || wideStacked) && { contactView: "side" }),
    engine: browser.version(), width, height, duration: captured.duration,
    frames: captured.frames.length, bytes: bytes.length, sha256: digest(bytes), phases: captured.phases, sources,
    ...(poster && { poster: { bytes: poster.length, sha256: digest(poster) } }) }, null, 2));
} finally {
  try { await browser?.close(); }
  finally {
    server.closeAllConnections();
    if (server.listening) await new Promise((done) => server.close(done));
    await rm(work, { recursive: true, force: true });
  }
}
