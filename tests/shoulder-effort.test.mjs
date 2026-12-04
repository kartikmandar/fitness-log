import assert from "node:assert/strict";
import test from "node:test";
import { createShoulderEffort, pressureArrows } from "../tools/motion/shoulder-effort.mjs";

test("the projected effort arrows oppose each other with the right label on the working side", () => {
  const contact = { x: 118, y: 120 };
  for (const [inwardX, screenSign] of [[152, 1], [84, -1]]) {
    const arrows = pressureArrows(contact, { x: inwardX, y: 120 }, false);
    assert.deepEqual(arrows.map(({ label }) => label), ["R", "L"]);
    assert.ok((arrows[0].tip[0] - arrows[0].tail[0]) * screenSign > 0);
    assert.ok((arrows[1].tip[0] - arrows[1].tail[0]) * screenSign < 0);
    for (const arrow of arrows) assert.equal(arrow.tip[1], 100);
  }
  assert.deepEqual(pressureArrows(contact, { x: 152, y: 120 }, true), []);
  assert.deepEqual(pressureArrows(contact, { x: 124, y: 120 }, false), []);
});

class SceneVector {
  constructor(x, y, z) { this.set(x, y, z); }
  set(x, y, z) { Object.assign(this, { x, y, z }); return this; }
  clone() { return new SceneVector(this.x, this.y, this.z); }
  copy(v) { return this.set(v.x, v.y, v.z); }
  applyMatrix4({ x }) { this.x += x; return this; }
  transformDirection() { return this.set(-1, 0, 0); }
  dot(v) { return this.x * v.x + this.y * v.y + this.z * v.z; }
  lerp(v, fraction) { return this.addScaledVector(new SceneVector(v.x - this.x, v.y - this.y, v.z - this.z), fraction); }
  addScaledVector(v, factor) { return this.set(this.x + v.x * factor, this.y + v.y * factor, this.z + v.z * factor); }
  project(camera) { if (camera.endOn) this.x = this.z; return this; }
}

function studyStage() {
  const paint = [];
  const context = Object.fromEntries([
    "setTransform", "beginPath", "moveTo", "lineTo", "arc", "fill", "stroke", "strokeText", "fillText"
  ].map((method) => [method, (...args) => paint.push([method, ...args])]));
  const attributes = new Map();
  const overlay = {
    hidden: true,
    getContext: () => context,
    setAttribute: (name, value) => attributes.set(name, value),
    removeAttribute: (name) => attributes.delete(name)
  };
  const model = { traverse(visit) {
    for (const [name, x] of [["Palm.R", .001], ["Palm.L", -.001]]) {
      visit({ isBone: true, userData: { name }, position: new SceneVector(0, 0, 0), matrixWorld: { x } });
    }
  } };
  const camera = (endOn) => ({
    endOn, getWorldDirection: (target) => endOn ? target.set(1, 0, 0) : target.set(0, 0, 1)
  });
  const guide = createShoulderEffort(overlay, model, { rightPalm: [0, 0, 0], leftPalm: [0, 0, 0] });
  return { paint, attributes, overlay, guide, front: camera(false), side: camera(true) };
}

test("the static hold draws once, responds to paused camera and size changes, and clears on release", () => {
  const { guide, paint, attributes, overlay, front, side } = studyStage();
  const stage = { width: 480, height: 300 };
  assert.equal(guide.show(false, front, stage, 320, 200), "");
  assert.equal(paint.length, 0);
  const frontHint = guide.show(true, front, stage, 320, 200);
  assert.match(frontHint, /right hand presses inward.*left hand resists/i);
  assert.equal(overlay.hidden, false);
  assert.equal(attributes.get("data-effort-display"), "arrows");
  assert.deepEqual(paint.filter(([method]) => method === "fillText").map(([, text]) => text), ["R", "L"]);
  const drawn = paint.length;
  assert.equal(guide.show(true, front, stage, 320, 200), frontHint);
  assert.equal(paint.length, drawn);

  assert.match(guide.show(true, side, stage, 320, 200), /dot marks palm contact.*switch to Front/i);
  assert.equal(attributes.get("data-effort-display"), "contact");
  assert.equal(paint.slice(drawn).filter(([method]) => method === "fillText").length, 0);
  assert.ok(paint.slice(drawn).some(([method]) => method === "arc"));
  guide.show(true, front, { width: 585, height: 360 }, 390, 240);
  assert.equal(attributes.get("data-effort-display"), "arrows");
  assert.equal(overlay.width, 585);

  assert.equal(guide.show(false, front, stage, 320, 200), "");
  assert.equal(overlay.hidden, true);
  assert.equal(attributes.has("data-effort-display"), false);
  guide.show(true, front, stage, 320, 200);
  guide.hide();
  assert.equal(overlay.hidden, true);
});
