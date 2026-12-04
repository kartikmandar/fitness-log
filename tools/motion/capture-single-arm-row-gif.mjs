import { strict as assert } from "node:assert";
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdir, mkdtemp, readFile, rename, rm, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { promisify } from "node:util";

// Capture the checked-in authored poses through the browser's normal Detailed renderer.
const run = promisify(execFile);
const exercise = "single-arm-band-row";
const app = new URL("../../app/", import.meta.url);
const width = 448;
const height = 287;
const delay = .08;
const maximumBytes = 178_672;
const [playwright = "playwright", destinationArg = "app/exercise-demos/single-arm-band-row.gif"] = process.argv.slice(2);
const destination = resolve(destinationArg);
const driver = playwright === "playwright" ? playwright : pathToFileURL(resolve(playwright)).href;
const { chromium } = await import(driver);
const paths = new Map([
  ["/animations/viewer.js", "application/javascript"],
  [`/animations/${exercise}.glb`, "model/gltf-binary"]
]);
const assets = new Map(await Promise.all(Array.from(paths, async ([path, type]) => [path, {
  type, bytes: await readFile(new URL(path.slice(1), app))
}])));
const server = createServer((request, response) => {
  if (request.method === "GET" && request.url === "/") {
    response.writeHead(200, { "Content-Type": "text/html" });
    response.end('<!doctype html><meta charset="utf-8"><canvas style="width:640px;height:410px;display:block"></canvas>');
  } else if (request.method === "GET" && assets.has(request.url)) {
    const { type, bytes } = assets.get(request.url);
    response.writeHead(200, { "Content-Type": type });
    response.end(bytes);
  } else {
    response.writeHead(404).end();
  }
});

const work = await mkdtemp(join(tmpdir(), "fitness-row-gif-"));
let browser;
let report;
try {
  await new Promise((ready, fail) => server.listen(0, "127.0.0.1", ready).once("error", fail));
  browser = await chromium.launch({ channel: "chrome", headless: true });
  const page = await browser.newPage({ viewport: { width: 680, height: 440 }, deviceScaleFactor: 1 });
  await page.goto(`http://127.0.0.1:${server.address().port}/`);
  const captured = await page.evaluate(async ({ exercise, width, height, delay }) => {
    const { createPreview } = await import("/animations/viewer.js");
    const stage = document.querySelector("canvas");
    const preview = await createPreview(stage, {
      clip: exercise, signal: new AbortController().signal, quality: "default",
      onUnavailable() { throw new Error("Detailed capture lost the WebGL context"); }
    });
    try {
      if (!preview.supportsExtraView) throw new Error("The row requires both working-side cameras");
      const { duration } = preview.getTimeline();
      const phases = preview.getPhases();
      const toLeft = phases.find(({ label }) => label === "Switch to left");
      const toRight = phases.find(({ label }) => label === "Switch to right");
      if (duration !== 12 || !toLeft || !toRight) throw new Error("Unexpected row choreography");
      const output = document.createElement("canvas");
      output.width = width;
      output.height = height;
      const context = output.getContext("2d");
      const frames = [];
      for (let frame = 0; frame < Math.round(duration / delay); frame += 1) {
        const seconds = frame * delay;
        let view = seconds < toLeft.start ? "side" : "extra";
        if ((seconds >= toLeft.start && seconds < toLeft.end) || (seconds >= toRight.start && seconds < duration - .4)) {
          view = "front";
        } else if (seconds >= duration - .4) view = "side";
        preview.setView(view);
        preview.seek(seconds / duration);
        const label = phases.find(({ start, end }) => seconds >= start && seconds < end)?.label.split(" · ")[0];
        const caption = view === "side" ? "Right side" : view === "extra" ? "Left side" : "Front";
        // The profiles show the stance. A closer crop of the authored Front view shows both hands around the handle.
        const crop = view === "front" ? 0.74 : 1;
        const sourceWidth = stage.width * crop;
        const imageHeight = height - 27;
        const imageWidth = Math.round(imageHeight * stage.width / stage.height);
        context.fillStyle = "#f4f8f3";
        context.fillRect(0, 0, width, height);
        context.drawImage(stage, (stage.width - sourceWidth) / 2, 0, sourceWidth, stage.height * crop,
          Math.round((width - imageWidth) / 2), 27, imageWidth, imageHeight);
        context.fillStyle = "#1d4d3e";
        context.font = "bold 16px Arial, sans-serif";
        context.textAlign = "left";
        context.fillText(caption, 14, 20);
        context.textAlign = "right";
        context.fillText(label ?? "Set up", width - 14, 20);
        frames.push(output.toDataURL("image/png").split(",")[1]);
      }
      return { duration, frames };
    } finally { preview.dispose(); }
  }, { exercise, width, height, delay });
  for (const [index, frame] of captured.frames.entries()) {
    await writeFile(join(work, `${String(index).padStart(3, "0")}.png`), Buffer.from(frame, "base64"));
  }
  const gif = join(work, "preview.gif");
  await run("ffmpeg", ["-nostdin", "-v", "error", "-framerate", "25/2", "-i", join(work, "%03d.png"),
    "-filter_complex_threads", "1", "-filter_complex",
    "split[frames][colors];[colors]palettegen=stats_mode=diff:max_colors=64[palette];[frames][palette]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle",
    "-threads", "1", "-gifflags", "+offsetting+transdiff", "-loop", "0", gif]);
  const bytes = await readFile(gif);
  const digest = (data) => createHash("sha256").update(data).digest("hex");
  assert.ok(bytes.length <= maximumBytes, `GIF exceeds the ${maximumBytes}-byte predecessor: ${bytes.length} bytes`);
  await mkdir(dirname(destination), { recursive: true });
  const targetDirectory = await mkdtemp(join(dirname(destination), `.${exercise}-`));
  try {
    const targetTemp = join(targetDirectory, "output.gif");
    await writeFile(targetTemp, bytes);
    await rename(targetTemp, destination);
  } finally { await rm(targetDirectory, { recursive: true, force: true }); }
  report = { engine: browser.version(), width, height, duration: captured.duration, frames: captured.frames.length,
    bytes: bytes.length, sha256: digest(bytes), sources: Object.fromEntries([...assets].map(([path, asset]) => [path, digest(asset.bytes)])) };
} finally {
  try { await browser?.close(); }
  finally {
    server.closeAllConnections();
    await new Promise((close) => server.close(close));
    await rm(work, { recursive: true, force: true });
  }
}
console.log(JSON.stringify(report, null, 2));
