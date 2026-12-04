import { readdir, readFile } from "node:fs/promises";
import validator from "gltf-validator";

const directory = new URL("../../app/animations/", import.meta.url);
const entries = await readdir(directory, { withFileTypes: true });
const files = entries.filter((entry) => entry.isFile() && entry.name.endsWith(".glb"))
  .map((entry) => entry.name).sort();
if (!files.length) throw new Error("No GLB assets found for validation");

for (const name of files) {
  const asset = await readFile(new URL(name, directory));
  const report = await validator.validateBytes(asset, { uri: name, format: "glb" });
  const { numErrors, numWarnings, messages } = report.issues;
  console.log(`${name}: ${numErrors} errors, ${numWarnings} warnings`);
  if (numErrors || numWarnings) {
    process.exitCode = 1;
    for (const { code, message, pointer } of messages.filter((issue) => issue.severity < 2)) {
      console.error(`${code} ${pointer ?? ""} ${message}`);
    }
  }
}
