import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import test from "node:test";

const app = new URL("../app/", import.meta.url);

test("the generated clip index covers all standalone and shared GLBs", async () => {
  const index = JSON.parse(await readFile(new URL("data/detailed-demo-models.json", app), "utf8"));
  assert.ok(Object.keys(index).every((id) => /^[a-z][a-z0-9-]{0,47}$/.test(id)));

  const files = await readdir(new URL("animations/", app));
  const expectedPaths = new Set(files.filter((file) => file.endsWith(".glb")).map((file) => `animations/${file}`));
  assert.deepEqual(new Set(Object.values(index)), expectedPaths);
  assert.equal(index["oedb-2494"], "animations/bodyweight-squat.glb");
  assert.equal(index["oedb-2494"], index["oedb-1312"]);
  assert.equal(index["oedb-1203"], index["double-leg-calf-raise"]);
});
