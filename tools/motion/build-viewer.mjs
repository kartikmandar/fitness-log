import { build } from "esbuild";
import { readFile, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const output = new URL("../../app/animations/", import.meta.url);
const viewerSource = new URL("viewer.mjs", import.meta.url);
const viewerOutput = fileURLToPath(new URL("viewer.js", output));
const bundleOptions = {
  write: false,
  bundle: true,
  minify: true,
  format: "esm",
  platform: "browser",
  target: ["es2020", "safari15.4"],
  legalComments: "eof"
};
const bundle = await build({ ...bundleOptions, entryPoints: [fileURLToPath(viewerSource)], outfile: viewerOutput });
const license = await readFile(new URL("node_modules/three/LICENSE", import.meta.url), "utf8");
const viewer = Buffer.from(bundle.outputFiles[0].contents);
// Add the catalog export only in the build-time bundle, so generating metadata does not change the browser viewer.
const projected = await build({ ...bundleOptions, stdin: {
  contents: `${await readFile(viewerSource, "utf8")}\nexport const modelFiles = Object.fromEntries(clips);`,
  resolveDir: fileURLToPath(new URL(".", import.meta.url)), sourcefile: "viewer.mjs",
} });
const { modelFiles } = await import(`data:text/javascript;base64,${Buffer.from(projected.outputFiles[0].contents).toString("base64")}`);
const models = Object.fromEntries(Object.entries(modelFiles).map(([id, { url }]) => [id, `animations/${url}`]));
const index = JSON.stringify(Object.fromEntries(Object.keys(models).sort().map((id) => [id, models[id]])), null, 2);
const files = [
  [new URL("viewer.js", output), viewer],
  [new URL("../../app/data/detailed-demo-models.json", import.meta.url), Buffer.from(`${index}\n`)],
  [new URL("THIRD_PARTY_NOTICES.txt", output), Buffer.from("Three.js 0.187.0\n\n" + license)]
];
for (const [file, contents] of files) {
  if (process.argv.includes("--check")) {
    if (!contents.equals(await readFile(file))) {
      console.error(`${fileURLToPath(file)} must be rebuilt with npm --prefix tools/motion run build`);
      process.exitCode = 1;
    }
  } else {
    await writeFile(file, contents);
  }
}
