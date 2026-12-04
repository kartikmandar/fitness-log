import { readFileSync, readdirSync } from "node:fs";
import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { runInNewContext } from "node:vm";
import { readCoachPhases } from "../tools/motion/coach-phases.mjs";

const app = new URL("../app/", import.meta.url);
const scripts = ["motion-3d.js", "motion-standing.js", "motion-floor.js", "motion-upper.js"]
  .map((file) => [file, readFileSync(new URL(file, app), "utf8")]);

function fixture(captureAvatar, captureProps = false) {
  const frames = new Map();
  const events = new Map();
  let time = 0;
  let frameCost = 0;
  let timerCalls = 0;
  let sequence = 0;
  const document = {
    hidden: false,
    addEventListener(name, callback) { events.set(name, callback); }
  };
  const window = {
    document,
    performance: {
      now() {
        timerCalls += 1;
        return time + (timerCalls % 2 === 0 ? frameCost : 0);
      }
    },
    requestAnimationFrame(callback) {
      frames.set(++sequence, callback);
      return sequence;
    },
    cancelAnimationFrame(id) { frames.delete(id); }
  };
  for (const [file, script] of scripts) {
    let source = script;
    if (captureAvatar && file === "motion-3d.js") {
      const beforeProps = "    props.forEach((prop) => propMesh(mesh, prop));";
      const meshCapture = captureProps ? "mesh: mesh.slice(0, avatarFaces), propMesh: mesh.slice(avatarFaces)" : "mesh: mesh.slice()";
      const capture = `    captureAvatar({ ${meshCapture}, joints, props, t,
      cameraX: optics.depth([1, 0, 0]), cameraY: optics.depth([0, 1, 0]), cameraZ: optics.depth([0, 0, 1]),
      project: optics.project });`;
      source = script.replace(beforeProps, captureProps
        ? `    const avatarFaces = mesh.length;\n${beforeProps}\n${capture}` : `${capture}\n${beforeProps}`);
      assert.notEqual(source, script);
    }
    runInNewContext(source, { window, captureAvatar }, { filename: file });
  }

  function step(elapsed) {
    time += elapsed;
    const callbacks = Array.from(frames.values());
    frames.clear();
    for (const callback of callbacks) callback(time);
  }

  return {
    api: window.FitnessMotion,
    frames,
    step,
    advance(duration, hz = 60) {
      for (let frame = 0; frame < Math.round(duration * hz / 1000); frame += 1) step(1000 / hz);
    },
    setBackground(hidden) {
      document.hidden = hidden;
      events.get("visibilitychange")();
    },
    setFrameCost(value) { frameCost = value; }
  };
}

function demo(api, id, options) {
  let paints = 0;
  let text = [];
  let points = 0;
  const coordinates = (...values) => {
    assert.ok(values.every(Number.isFinite));
    points += values.length;
  };
  const context = {
    scale: coordinates,
    fillRect(...values) {
      coordinates(...values);
      paints += 1;
      text = [];
      points = 0;
    },
    arc: coordinates,
    rect: coordinates,
    moveTo: coordinates,
    lineTo: coordinates,
    beginPath() {},
    closePath() {},
    fill() {},
    stroke() {},
    save() {},
    restore() {},
    clip() {},
    fillText(label, ...values) {
      coordinates(...values);
      text.push(label);
    }
  };
  const controller = api.mount({ getContext: () => context }, id, options);
  assert.ok(controller, id);
  return {
    controller,
    get paints() { return paints; },
    get view() { return text[0]; },
    get phase() { return text[1]; },
    get subtitle() { return text[2]; },
    get points() { return points; }
  };
}

test("all shipped motion clips render finite coordinates from both angles", () => {
  const environment = fixture();
  const ids = readdirSync(new URL("exercise-demos/", app))
    .filter((name) => name.endsWith(".gif"))
    .map((name) => name.slice(0, -4));
  for (const id of ids) {
    const view = demo(environment.api, id);
    assert.ok(view.points > 1000, id);
    assert.equal(view.view, "Side view", id);
    view.controller.setView("front");
    if (["arms-down-dead-bug", "glute-bridge", "glute-bridge-band", "short-curl-up", "supine-heel-slide", "supine-march"].includes(id)) {
      assert.equal(view.view, "Overhead view");
    }
    else if (id === "shallow-wall-push-up") assert.equal(view.view, "Rear view");
    else assert.ok(["Front view", "Front · foot-end"].includes(view.view), id);
    assert.ok(view.points > 1000, id);
    view.controller.dispose();
  }
  assert.equal(environment.frames.size, 0);
});

for (const [id, secondsPerLoop, shirtRings] of [["arms-down-dead-bug", 8, 10], ["short-curl-up", 4, 12]]) {
  test(`${id} matches authored timing and the supported core movement from Overhead and Side`, () => {
    const detailed = readFileSync(new URL(`animations/${id}.glb`, app));
    const gltf = JSON.parse(detailed.toString("utf8", 20, 20 + detailed.readUInt32LE(12)));
    const { coach } = gltf.nodes.find((node) => node.extras?.motion_id === id).extras;
    const curl = id === "short-curl-up";
    const isMovement = ({ label }) => curl || /^(?:Lower|Hover|Return) · /.test(label);
    const phaseTimes = ({ label, start, end }) => [label, start, end];
    const authored = readCoachPhases(coach, secondsPerLoop).filter(isMovement).map(phaseTimes);
    let pose;
    const { api, frames } = fixture((sample) => { pose = sample; });
    const preview = demo(api, id);
    const { controller } = preview;
    const { duration } = controller.getTimeline();
    assert.equal(duration, secondsPerLoop);
    assert.deepEqual(Array.from(controller.getPhases().filter(isMovement), phaseTimes), authored);

    const points = (mesh) => mesh.flatMap(({ face }) => face);
    const minimumY = (vertices) => Math.min(...vertices.map((point) => point[1]));
    const distance = (a, b) => Math.hypot(...a.map((value, dimension) => value - b[dimension]));
    const shirtEnd = 22 + (shirtRings - 1) * 10 + 2;
    const headStart = shirtEnd + 12;
    for (const [view, label] of [["side", "Side view"], ["front", "Overhead view"]]) {
      controller.setView(view);
      controller.seek(0);
      const setup = pose.joints;
      assert.equal(preview.view, label);
      assert.ok(pose.project(setup.head)[0] > pose.project(setup.rKnee)[0], "Both cameras put the head to the right");
      if (view === "front") {
        assert.ok(pose.project(setup.rHip)[1] > pose.project(setup.lHip)[1], "Overhead follows the authored anatomical orientation");
      }
      for (let frame = 0; frame <= duration * 60; frame += 1) {
        const seconds = frame / 60;
        controller.seek(seconds / duration);
        const { mesh, props, joints, t } = pose;
        const matY = props[0].box[1][1];
        const vertices = points(mesh);
        const shirt = points(mesh.slice(22, shirtEnd));
        const lumbar = shirt.filter(([, , z]) => z > -.061 && z < .080);
        const upperBack = shirt.filter(([, , z]) => z > -.41 && z < -.24);
        const head = points(mesh.slice(headStart, headStart + 126));
        assert.ok(minimumY(vertices) >= matY - 1e-8, "The avatar does not enter the mat");
        for (const support of [points(mesh.slice(0, 22)), lumbar]) {
          assert.ok(Math.abs(minimumY(support) - matY) < 1e-8, "The pelvis and lumbar mesh stay supported");
        }
        assert.deepEqual(joints.pelvis, setup.pelvis);
        if (!curl || t === 0) {
          assert.ok(Math.abs(minimumY(upperBack) - matY) < 1e-8);
          assert.ok(Math.abs(minimumY(head) - matY) < 1e-8);
        }
        const active = seconds < 4 || seconds === duration ? "r" : "l";
        for (const side of ["r", "l"]) {
          const hand = joints[side + "Hand"];
          const handMesh = vertices.filter(([x, y, z]) => Math.abs(x - hand[0]) < .033 && y < .080 && Math.abs(z - hand[2]) < .006);
          const expectedHandLift = curl ? .018 * t : 0;
          assert.ok(handMesh.some(([, y]) => Math.abs(y - matY - expectedHandLift) < 1e-8), "The palm rests or follows the curl close to the mat");
          for (const name of curl ? ["Knee", "Ankle", "Heel", "Toe"] : ["Shoulder", "Elbow", "Wrist", "Hand"]) {
            assert.ok(distance(joints[side + name], setup[side + name]) < 1e-8);
          }
          if (curl) {
            const heel = joints[side + "Heel"];
            const sole = vertices.filter(([x, y]) => Math.abs(x - heel[0]) < .06 && Math.abs(y - matY) < 1e-8);
            assert.ok(sole.some(([, , z]) => Math.abs(z - heel[2]) < .004) && sole.some(([, , z]) => z > heel[2] + .15), "The heels and forefeet stay planted");
          } else {
            const hip = joints[side + "Hip"];
            const knee = joints[side + "Knee"];
            const ankle = joints[side + "Ankle"];
            assert.ok(Math.abs(distance(hip, knee) - .395) < 1e-8 && Math.abs(distance(knee, ankle) - .365) < 1e-8);
            assert.ok(Math.abs(distance(hip, ankle) - Math.hypot(.395, .365)) < 1e-8, "The knee remains at 90 degrees");
            if (side !== active) {
              for (const name of ["Knee", "Ankle", "Heel", "Toe"]) assert.ok(distance(joints[side + name], setup[side + name]) < 1e-8);
            }
          }
        }
        if (t === 1 && curl) {
          assert.ok(Math.abs(joints.chest[1] - setup.chest[1] - .089190) < 1e-6);
          assert.ok(Math.abs(joints.head[2] - setup.head[2] - .018487) < 1e-6);
          assert.ok(minimumY(upperBack) > .05 && minimumY(upperBack) < .08);
          assert.ok(minimumY(head) > .105 && minimumY(head) < .16);
        }
        if (t === 1 && !curl) {
          const heel = joints[active + "Heel"];
          assert.ok(Math.abs(heel[1] - .024586) < 1e-6);
          const shoe = vertices.filter(([x, , z]) => Math.abs(x - heel[0]) < .065 && Math.abs(z - heel[2]) < .035);
          assert.ok(Math.abs(minimumY(shoe) - heel[1]) < 1e-8, "The actual heel hovers without touching the mat");
        }
      }
      for (const [name, point] of Object.entries(setup)) assert.ok(distance(pose.joints[name], point) < 1e-8, "The loop closes at setup");
    }
    assert.equal(frames.size, 0, "Seeking and changing cameras keep the preview paused");
    controller.dispose();
  });
}

test("the inline chair rise sits on the seat, transfers over planted shoes, and stands before lowering", () => {
  let pose;
  const { api, frames } = fixture((sample) => { pose = sample; });
  const { controller } = demo(api, "chair-sit-to-stand");
  const { duration } = controller.getTimeline();
  const lowering = controller.getPhases().find(({ label }) => label === "Return");
  assert.ok(Math.abs(lowering.end - lowering.start - 3) < 1e-8);
  const initialChair = pose.props;
  const initialJoints = pose.joints;

  function clipToEdge(face, axis, edge, sign) {
    const result = [];
    for (let i = 0; i < face.length; i += 1) {
      const a = face[i];
      const b = face[(i + 1) % face.length];
      const from = sign * (a[axis] - edge);
      const to = sign * (b[axis] - edge);
      if (from >= 0) result.push(a);
      if ((from < 0) !== (to < 0)) {
        const fraction = from / (from - to);
        result.push(a.map((value, dimension) => value + (b[dimension] - value) * fraction));
      }
    }
    return result;
  }

  function seatSurfaceHeight(mesh, left, right, back, front) {
    const edges = [[0, left, 1], [0, right, -1], [2, back, 1], [2, front, -1]];
    const clipped = mesh.flatMap(({ face }) => edges.reduce((points, edge) => clipToEdge(points, ...edge), face));
    return Math.min(...clipped.map((point) => point[1]));
  }

  for (const view of ["front", "side"]) {
    controller.setView(view);
    let checkedTransfer = false;
    for (let frame = 0; frame <= Math.ceil(duration * 60); frame += 1) {
      controller.seek(Math.min(1, frame / (duration * 60)));
      const { joints, mesh, props, t } = pose;
      assert.deepEqual(props, initialChair, "The chair stays still");
      const [[left, , back], [right, seatHeight, front]] = props[0].box;
      const height = seatSurfaceHeight(mesh, left, right, back, front);
      assert.ok(height >= seatHeight - .0001, `Clearing the seat at t=${t}: ${height} vs. ${seatHeight}`);
      // The first two bands of ten pants faces with their caps form the pelvis.
      if (t <= .19) assert.ok(Math.abs(seatSurfaceHeight(mesh.slice(0, 22), left, right, back, front) - seatHeight) < .0001);
      if (t > .14 && t <= .19) {
        checkedTransfer = true;
        assert.ok(Math.abs(joints.rShoulder[2] - joints.rAnkle[2]) < .055,
          "The shoulder moves over the foot before the pelvis leaves the seat");
      }
      if (t === 1) {
        assert.ok(joints.pelvis[1] - initialJoints.pelvis[1] > .35);
        assert.ok(Math.abs(joints.rShoulder[2] - joints.pelvis[2]) < .012);
      }
      const vertices = mesh.flatMap(({ face }) => face);
      assert.ok(vertices.every(([, y]) => y >= -1e-8), "The shoes never enter the floor");
      for (const side of ["r", "l"]) {
        for (const joint of ["Heel", "Toe", "Ankle"]) {
          assert.deepEqual(joints[side + joint], initialJoints[side + joint]);
        }
        const feet = vertices.filter(([x, y]) => Math.abs(x - joints[side + "Heel"][0]) < .06 && y < 1e-8);
        assert.ok(feet.some(([, , z]) => z < -.08) && feet.some(([, , z]) => z > .09),
          "Both heel and forefoot have visible floor contacts");
      }
    }
    assert.ok(checkedTransfer);
    assert.deepEqual(pose.joints, initialJoints, "The rep returns to the seated pose");
  }
  assert.equal(frames.size, 0, "Seeking and changing cameras keep the preview paused");
  controller.dispose();
});

test("both Standard bridges follow the authored clock while keeping the upper back, head and soles on the mat", () => {
  const clipped = [
    ["glute-bridge", 5.6, "c984cc793ffbfdfeb250a4546bb304680ac87021a0476487a361441989b8fa32"],
    ["glute-bridge-band", 6, "824b640fd169d012122cdcdbfbaf093bc58ee3c993d5ae10dc5aad1e70939082"]
  ];
  // Exported Detailed mesh/contact samples from verify_glute_bridge.py at the same clock times.
  const reference = [
    [0, .109, .160, .384578, .442987, -.270],
    [1.15, .187036, .151782, .410616, .477416, -.333105],
    [1.9, .269270, .127434, .420149, .492483, -.372628],
    [3.1, .269270, .127434, .420149, .492483, -.372628],
    [4.55, .187036, .151782, .410616, .477416, -.333105],
    [5.2, .109, .160, .384578, .442987, -.270]
  ];
  let pose;
  const environment = fixture((sample) => { pose = sample; });
  const vertices = (mesh) => mesh.flatMap(({ face }) => face);
  const minimumY = (points) => Math.min(...points.map(([, y]) => y));
  const grounded = (points) => points.filter(([, y]) => Math.abs(y) < 1e-8);
  const distance = (a, b) => Math.hypot(...a.map((value, i) => value - b[i]));
  function wristSection(mesh, wrist, z) {
    const widths = [];
    for (const { face } of mesh) {
      for (let i = 0; i < face.length; i += 1) {
        const first = face[i];
        const next = face[(i + 1) % face.length];
        if ((first[2] <= z) === (next[2] <= z)) continue;
        const x = first[0] + (next[0] - first[0]) * (z - first[2]) / (next[2] - first[2]);
        if (Math.abs(x - wrist[0]) < .058) widths.push(x);
      }
    }
    return widths;
  }
  for (const [id, expectedDuration, sha] of clipped) {
    const glb = readFileSync(new URL(`animations/${id}.glb`, app));
    assert.equal(createHash("sha256").update(glb).digest("hex"), sha);
    const gltf = JSON.parse(glb.toString("utf8", 20, 20 + glb.readUInt32LE(12)));
    const { coach } = gltf.nodes.find((node) => node.extras?.motion_id === id).extras;
    const phaseTimes = ({ label, start, end }) => [label, start, end];
    const preview = demo(environment.api, id);
    const { controller } = preview;
    const { duration } = controller.getTimeline();
    assert.equal(duration, expectedDuration);
    assert.deepEqual(Array.from(controller.getPhases(), phaseTimes), readCoachPhases(coach, duration).map(phaseTimes));
    // Pants, the ten-ring shirt, neck and head are independently rendered regions.
    const back = () => vertices(pose.mesh.slice(22, 114));
    const head = () => vertices(pose.mesh.slice(126, 168));
    const shoes = () => vertices(pose.mesh).filter(([, , z]) => z >= .60);
    const firstHead = head();
    const firstSoles = grounded(shoes());
    const firstMat = pose.props[0];
    for (const sign of [-1, 1]) {
      const contact = firstSoles.filter(([x]) => x * sign > .02);
      assert.ok(contact.some(([, , z]) => Math.abs(z - .631) < .002));
      assert.ok(contact.some(([, , z]) => Math.abs(z - .831) < .002));
    }
    for (let frame = 0; frame <= Math.ceil(duration * 60); frame += 1) {
      controller.seek(Math.min(1, frame / (duration * 60)));
      assert.ok(minimumY(vertices(pose.mesh)) >= -1e-8, `${id} must not intersect the mat`);
      const upperSupport = grounded(back());
      assert.ok(upperSupport.length > 0 && upperSupport.every(([, , z]) => -.39 < z && z < -.25),
        "The supported part of the shirt is under the upper back, not the waist");
      assert.ok(Math.abs(minimumY(head())) < 1e-8);
      assert.deepEqual(head(), firstHead, "The skull stays still after the hips lift");
      assert.deepEqual(grounded(shoes()), firstSoles, "The heels and forefeet do not slide");
      assert.equal(pose.props[0], firstMat);
      assert.ok(Math.abs(distance(pose.joints.pelvis, pose.joints.chest) - .54) < 1e-8);
      for (const side of ["r", "l"]) assert.equal(pose.joints[side + "Knee"][0], pose.joints[side + "Ankle"][0]);
      if (id === "glute-bridge-band") {
        const { line } = pose.props[1];
        assert.equal(line[0], line.at(-1), "The band stays as one closed loop");
        for (const [side, first, last] of [["r", 0, 12], ["l", 13, 25]]) {
          const center = line[first].map((value, axis) => (value + line[last][axis]) / 2);
          assert.ok(Math.abs(distance(center, pose.joints[side + "Knee"]) - .094) < 1e-8);
        }
      } else assert.equal(pose.props.length, 1);
    }
    for (const [seconds, hipY, hipZ, kneeY, kneeZ, supportZ] of [...reference, [duration, ...reference[0].slice(1)]]) {
      controller.seek(seconds / duration);
      const joints = pose.joints;
      for (const view of ["front", "side"]) {
        controller.setView(view);
        assert.deepEqual(pose.joints, joints);
        assert.ok(Math.abs(controller.getTimeline().seconds - seconds) < 1e-10);
        assert.ok(distance(pose.joints.pelvis, [0, hipY, hipZ]) < .0005);
        assert.ok(distance(pose.joints.rKnee, [.100, kneeY, kneeZ]) < .0005);
        assert.ok(grounded(back()).some(([, , z]) => Math.abs(z - supportZ) < .0005));
        for (const side of ["r", "l"]) {
          const wrist = pose.joints[side + "Wrist"];
          for (let step = -2; step <= 14; step += 1) {
            // Cut the actual faces across the join from the forearm cuff into the palm.
            const section = wristSection(pose.mesh, wrist, wrist[2] + step * .002);
            assert.ok(section.some((x) => x < wrist[0] - .012) && section.some((x) => x > wrist[0] + .012),
              `Continuous ${side} wrist surface at ${seconds}s, section ${step}`);
          }
        }
        assert.ok(vertices(pose.mesh).every((point) => {
          const [x, y] = pose.project(point);
          return x > 0 && x < 640 && y > 39 && y < 365;
        }), `${id} fits the ${view} camera at ${seconds}s`);
      }
    }
    assert.equal(environment.frames.size, 0, "Camera changes and seeking both leave the demo paused");
    controller.dispose();
  }
});

test("the Standard two-leg calf raise rocks both heels around grounded forefeet with light counter contact", () => {
  const detailed = readFileSync(new URL("animations/double-leg-calf-raise.glb", app));
  assert.equal(createHash("sha256").update(detailed).digest("hex"),
    "b4209ce8ce597239d0cfad7994ac2578dc7b14e479e2ca88c17ab42fa5ab9245");
  const gltf = JSON.parse(detailed.toString("utf8", 20, 20 + detailed.readUInt32LE(12)));
  const { coach } = gltf.nodes.find((node) => node.extras?.motion_id === "double-leg-calf-raise").extras;
  const phaseTimes = ({ label, start, end }) => [label, start, end];
  let pose;
  const { api, frames } = fixture((sample) => { pose = sample; });
  const { controller } = demo(api, "double-leg-calf-raise");
  assert.equal(controller.getTimeline().duration, 4);
  assert.deepEqual(Array.from(controller.getPhases(), phaseTimes), readCoachPhases(coach, 4).map(phaseTimes));

  const home = pose.joints;
  const [[minX, , minZ], [maxX, deckY, maxZ]] = pose.props[0].box;
  const tolerance = 1e-8;
  for (const [view, expected] of [["front", [0, 0, 1]], ["side", [1, 0, 0]]]) {
    controller.setView(view);
    for (let frame = 0; frame <= 240; frame += 4) {
      controller.seek(frame / 240);
      const { joints, mesh, cameraX, cameraY, cameraZ } = pose;
      assert.deepEqual([cameraX, cameraY, cameraZ], expected);
      const vertices = mesh.flatMap(({ face }) => face);
      assert.ok(vertices.every(([, y]) => y >= -tolerance));
      const hand = vertices.filter(([x, y, z]) => x >= minX && x <= maxX && z >= minZ && z <= maxZ && y > deckY - .045);
      assert.ok(hand.every(([, y]) => y >= deckY - tolerance), "The supporting hand stays on top of the deck");
      const fingertips = hand.filter(([, y]) => Math.abs(y - deckY) < tolerance);
      assert.ok(Math.max(...fingertips.map(([x]) => x)) - Math.min(...fingertips.map(([x]) => x)) > .044);
      assert.deepEqual(joints.lWrist, home.lWrist);
      assert.equal(joints.rHeel[1], joints.lHeel[1]);

      for (const side of ["r", "l"]) {
        const [x, , ballZ] = joints[`${side}Ball`];
        const [, , toeZ] = joints[`${side}Toe`];
        assert.deepEqual(joints[`${side}Ball`], home[`${side}Ball`]);
        assert.deepEqual(joints[`${side}Toe`], home[`${side}Toe`]);
        const grounded = vertices.filter(([vx, y]) => Math.abs(vx - x) < .06 && Math.abs(y) < tolerance);
        for (const z of [ballZ, (ballZ + toeZ) / 2]) {
          assert.ok(grounded.some(([, , position]) => Math.abs(position - z) < tolerance), "The forefoot has two fixed contact rows");
        }
        const [hip, knee, ankle] = ["Hip", "Knee", "Ankle"].map((key) => joints[side + key]);
        const thigh = hip.map((value, dimension) => value - knee[dimension]);
        const shin = knee.map((value, dimension) => value - ankle[dimension]);
        const dot = thigh.reduce((sum, value, dimension) => sum + value * shin[dimension], 0);
        const bend = Math.acos(dot / (Math.hypot(...thigh) * Math.hypot(...shin))) * 180 / Math.PI;
        assert.ok(Math.abs(bend - 5.5) < tolerance, "The knees stay long through the rise and return");
      }
      if (frame >= 114 && frame <= 138) assert.ok(Math.abs(joints.rHeel[1] - .0882315) < 1e-6);
    }
    assert.deepEqual(pose.joints, home);
  }
  assert.equal(frames.size, 0, "Seeking and changing cameras keep the preview paused");
  controller.dispose();
});

test("the Standard bodyweight hip hinge keeps both soles planted and follows the authored knee and hip path", () => {
  const detailed = readFileSync(new URL("animations/hip-hinge.glb", app));
  assert.equal(createHash("sha256").update(detailed).digest("hex"),
    "590cb0e6d5e093679fa149ae3145f3ce971fde63f52b267062622661a1b6694c");
  // Measured via the independent exported GLB sampler at equivalent pose progress.
  // Each row gives Standard time, pelvis, right knee, right shoulder and right wrist.
  const reference = [
    [0, [.865763, -.005012], [.471500, .019103], [1.405434, .013834], [.838468, .006670]],
    [1.3375, [.864396, -.021080], [.471479, .019433], [1.400854, .040669], [.832610, .037391]],
    [1.725, [.852940, -.081537], [.471400, .020696], [1.346255, .138101], [.774094, .150038]],
    [2.1125, [.831868, -.139419], [.471336, .021954], [1.236717, .217929], [.662254, .245465]],
    [2.5, [.824818, -.153965], [.471319, .022283], [1.199934, .234478], [.625144, .266125]],
    [2.9, [.824818, -.153965], [.471319, .022283], [1.199934, .234478], [.625144, .266125]],
    [3.725, [.852936, -.081536], [.471395, .020698], [1.346250, .138102], [.774090, .150039]],
    [5.17, [.865763, -.005012], [.471500, .019103], [1.405434, .013834], [.838468, .006670]]
  ];
  let pose;
  const environment = fixture((sample) => { pose = sample; });
  const preview = demo(environment.api, "hip-hinge");
  const { controller } = preview;
  const { duration } = controller.getTimeline();
  assert.equal(duration, 5.17);
  assert.deepEqual(Array.from(controller.getPhases(), ({ label, start, end }) => [label, start, end]), [
    ["Set up", 0, .95], ["Move", .95, 2.5], ["Hold", 2.5, 2.9], ["Return", 2.9, 4.55], ["Reset", 4.55, 5.17]
  ]);
  const vertices = (mesh) => mesh.flatMap(({ face }) => face);
  const grounded = () => vertices(pose.mesh).filter(([, y]) => Math.abs(y) < 1e-10);
  const firstContact = grounded();
  const setup = pose.joints;
  const delta = (a, b) => a.map((value, i) => value - b[i]);
  const pitch = (from, to) => Math.atan2(to[2] - from[2], to[1] - from[1]) * 180 / Math.PI;
  for (const sign of [-1, 1]) {
    const sole = firstContact.filter(([x]) => x * sign > .02);
    for (const depth of [-.049, .151]) {
      const contact = sole.filter(([, , z]) => Math.abs(z - depth) < .001);
      assert.ok(contact.some(([x]) => x * sign < .08) && contact.some(([x]) => x * sign > .12),
        "The rendered heel and forefoot both have broad ground contact");
    }
  }
  for (let frame = 0; frame <= Math.ceil(duration * 60); frame += 1) {
    controller.seek(Math.min(1, frame / (duration * 60)));
    const { joints, mesh } = pose;
    assert.deepEqual(grounded(), firstContact, "The support points do not move");
    assert.ok(vertices(mesh).every(([, y]) => y >= -1e-10), "No mesh enters the floor");
    assert.ok(Math.abs(pitch(joints.pelvis, joints.chest) - pitch(joints.chest, joints.head)) < 1e-8,
      "The head follows the trunk through the hinge");
    for (const side of ["r", "l"]) {
      const [hip, knee, ankle] = ["Hip", "Knee", "Ankle"].map((part) => joints[side + part]);
      assert.deepEqual(ankle, setup[side + "Ankle"]);
      assert.equal(hip[0], ankle[0]);
      assert.equal(knee[0], ankle[0]);
      assert.ok(knee[2] >= setup[side + "Knee"][2] - 1e-10 && knee[2] - setup[side + "Knee"][2] < .0033);
      assert.ok(Math.abs(Math.hypot(...delta(hip, knee)) - .395) < 1e-8);
      assert.ok(Math.abs(Math.hypot(...delta(knee, ankle)) - .365) < 1e-8);
    }
  }
  for (const [seconds, ...referencePoints] of reference) {
    controller.seek(seconds / duration);
    const joints = pose.joints;
    for (const view of ["front", "side"]) {
      controller.setView(view);
      assert.ok(Math.abs(controller.getTimeline().seconds - seconds) < 1e-10);
      assert.deepEqual(pose.joints, joints);
      for (const [index, joint] of ["pelvis", "rKnee", "rShoulder", "rWrist"].entries()) {
        assert.ok(Math.hypot(...delta(joints[joint].slice(1), referencePoints[index])) < .0006,
          `${joint} follows the authored pose at ${seconds}s`);
      }
      assert.ok(vertices(pose.mesh).every((point) => {
        const [x, y] = pose.project(point);
        return x > 0 && x < 640 && y > 39 && y < 365;
      }), `The entire body stays visible in ${view}`);
    }
  }
  assert.equal(environment.frames.size, 0);
  controller.dispose();
});

test("the Standard kickstand hinge matches authored phases and changes lead one planted step at a time", () => {
  const detailed = readFileSync(new URL("animations/kickstand-hip-hinge.glb", app));
  const gltf = JSON.parse(detailed.toString("utf8", 20, 20 + detailed.readUInt32LE(12)));
  const { coach } = gltf.nodes.find((node) => node.extras?.motion_id === "kickstand-hip-hinge").extras;
  const authored = readCoachPhases(coach, 12);
  let pose;
  const { api, frames } = fixture((sample) => { pose = sample; });
  const { controller } = demo(api, "kickstand-hip-hinge");
  const { duration } = controller.getTimeline();
  assert.equal(duration, 12);
  const phases = controller.getPhases();
  assert.deepEqual(Array.from(phases, ({ start, end }) => [start, end]), authored.map(({ start, end }) => [start, end]));
  assert.deepEqual(Array.from(phases.filter(({ label }) => label.startsWith("Switch")), ({ label }) => label),
    ["Switch to left", "Switch to right"]);

  const mismatch = (a, b) => Math.hypot(...a.map((value, dimension) => value - b[dimension]));
  function seek(seconds) {
    controller.seek(seconds / duration);
    return pose.joints;
  }
  for (const view of ["front", "side"]) {
    controller.setView(view);
    const initial = seek(0);
    const opposite = seek(6);
    const final = seek(12);
    for (const name of Object.keys(initial)) {
      const mirror = name.startsWith("r") ? "l" + name.slice(1) : name.startsWith("l") ? "r" + name.slice(1) : name;
      assert.ok(mismatch(initial[name], [-opposite[mirror][0], ...opposite[mirror].slice(1)]) < 1e-8, name);
      assert.ok(mismatch(initial[name], final[name]) < 1e-8, "The last settle meets the first pose");
    }
    for (const boundary of [6, 12]) {
      const before = seek(boundary - .0001);
      const after = seek(boundary % 12);
      for (const name of Object.keys(before)) assert.ok(mismatch(before[name], after[name]) < 1e-8, name);
    }

    for (const [offset, lead, rear] of [[0, "r", "l"], [6, "l", "r"]]) {
      const planted = seek(offset);
      let previous = planted;
      let peakLeadLift = 0;
      let peakRearLift = 0;
      for (let frame = 0; frame <= 360; frame += 1) {
        const local = frame / 60;
        const joints = seek(offset + local);
        const leadBall = joints[lead + "Ball"];
        const rearBall = joints[rear + "Ball"];
        const vertices = pose.mesh.flatMap(({ face }) => face);
        assert.ok(vertices.every(([, y]) => y >= -1e-8), "The shoe never crosses the floor");
        assert.ok(Math.min(leadBall[1], rearBall[1]) < 1e-8, "At least one forefoot stays planted");
        for (const side of [lead, rear]) {
          const ball = joints[side + "Ball"];
          const heel = joints[side + "Heel"];
          const past = previous[side + "Ball"];
          const hip = joints[side + "Hip"];
          const knee = joints[side + "Knee"];
          const ankle = joints[side + "Ankle"];
          assert.ok(Math.abs(mismatch(hip, knee) - .395) < 1e-8);
          assert.ok(Math.abs(mismatch(knee, ankle) - .365) < 1e-8);
          assert.ok(mismatch(past, ball) < .014, "A foot moves continuously between samples");
          if (Math.abs(past[2] - ball[2]) > .004) assert.ok(ball[1] > .005, "A stepping foot lifts rather than slides");
          const sole = vertices.filter(([x, y]) => Math.abs(x - ball[0]) < .06 && Math.abs(y - ball[1]) < 1e-8);
          assert.ok(sole.some(([, , z]) => z >= ball[2] - 1e-8 && z <= ball[2] + .10), "Visible forefoot contact");
          if (heel[1] - ball[1] < 1e-8) {
            assert.ok(sole.some(([, , z]) => Math.abs(z - heel[2]) < 1e-8), "Visible flat heel");
          } else {
            assert.ok(vertices.some(([x, y, z]) => Math.abs(x - heel[0]) < .05 && Math.abs(y - heel[1]) < 1e-8 &&
              Math.abs(z - heel[2]) < 1e-8), "The rendered rear heel follows its raised heel marker");
          }
        }
        if (local <= 3.65) {
          for (const side of [lead, rear]) {
            for (const point of ["Heel", "Ball", "Toe"]) {
              assert.ok(mismatch(joints[side + point], planted[side + point]) < 1e-8);
            }
          }
          assert.ok(joints[rear + "Heel"][1] > .07 && joints[lead + "Heel"][1] === 0);
        } else {
          assert.ok(Math.abs(joints.chest[2] - joints.pelvis[2]) < .027, "Change sides while standing tall");
          if (local < 4.42) assert.deepEqual(leadBall, planted[lead + "Ball"]);
          if (local >= 4.42 && local <= 4.95) assert.ok(Math.abs(leadBall[2] - rearBall[2]) < 1e-8);
          if (local >= 4.95) assert.ok(rearBall[1] < 1e-8 && Math.abs(rearBall[2] - planted[lead + "Ball"][2]) < 1e-8);
        }
        peakLeadLift = Math.max(peakLeadLift, leadBall[1]);
        peakRearLift = Math.max(peakRearLift, rearBall[1]);
        previous = joints;
      }
      assert.ok(peakLeadLift > .059 && peakRearLift > .059);
      const bottom = seek(offset + 1.9);
      assert.ok(Math.abs(planted.pelvis[2] - bottom.pelvis[2] - .170) < 1e-8, "Send hips back during the hinge");
      assert.ok(Math.abs(planted.pelvis[1] - bottom.pelvis[1] - .031) < 1e-8);
    }
  }
  assert.equal(frames.size, 0, "Seeking and changing cameras keep the preview paused");
  controller.dispose();
});

test("the Standard lying alternating march lifts a level sole with a constant knee bend", () => {
  const detailed = readFileSync(new URL("animations/supine-march.glb", app));
  const gltf = JSON.parse(detailed.toString("utf8", 20, 20 + detailed.readUInt32LE(12)));
  const { coach } = gltf.nodes.find((node) => node.extras?.motion_id === "supine-march").extras;
  const isMovement = ({ label }) => /^(?:Lift|Hold|Lower) · /.test(label);
  const phaseTimes = ({ label, start, end }) => [label, start, end];
  const authoredMovement = readCoachPhases(coach, 8).filter(isMovement).map(phaseTimes);

  let pose;
  const { api, frames } = fixture((sample) => { pose = sample; });
  const { controller } = demo(api, "supine-march");
  const { duration } = controller.getTimeline();
  assert.equal(duration, 8);
  assert.deepEqual(Array.from(controller.getPhases().filter(isMovement), phaseTimes), authoredMovement);
  const points = (mesh) => mesh.flatMap(({ face }) => face);
  const minimumY = (vertices) => Math.min(...vertices.map((point) => point[1]));
  const difference = (a, b) => Math.hypot(...a.map((value, dimension) => value - b[dimension]));

  for (const view of ["front", "side"]) {
    controller.setView(view);
    controller.seek(0);
    const setup = pose.joints;
    for (let frame = 0; frame <= 480; frame += 1) {
      const seconds = frame / 60;
      controller.seek(seconds / duration);
      const { joints, mesh, props, project, t } = pose;
      const side = seconds < 4 || seconds === duration ? "r" : "l";
      const other = side === "r" ? "l" : "r";
      const matY = props[0].box[1][1];
      const vertices = points(mesh);
      assert.ok(minimumY(vertices) >= matY - 1e-8, "The avatar stays above the mat surface");
      const upperBack = points(mesh.slice(22, 114)).filter(([, , z]) => z > -.39 && z < -.23);
      for (const support of [points(mesh.slice(0, 22)), upperBack, points(mesh.slice(126, 168))]) {
        assert.ok(Math.abs(minimumY(support) - matY) < 1e-8, "Pelvis, upper back and head remain supported");
      }
      for (const name of ["pelvis", "chest", "head", "rShoulder", "lShoulder", "rWrist", "lWrist", "rHip", "lHip"]) {
        assert.deepEqual(joints[name], setup[name]);
      }
      for (const leg of [side, other]) {
        const heel = joints[leg + "Heel"];
        const hip = joints[leg + "Hip"];
        const ankle = joints[leg + "Ankle"];
        const knee = joints[leg + "Knee"];
        assert.ok(Math.abs(difference(hip, knee) - .395) < 1e-8);
        assert.ok(Math.abs(difference(knee, ankle) - .365) < 1e-8);
        assert.ok(Math.abs(difference(hip, ankle) - difference(setup[leg + "Hip"], setup[leg + "Ankle"])) < 1e-8,
          "The knee bend is constant throughout the lift");
        const shoe = vertices.filter(([x, y, z]) => Math.abs(x - heel[0]) < .06 && y < heel[1] + .065 &&
          z > heel[2] - .02 && z < heel[2] + .24);
        for (const patch of [shoe.filter(([, , z]) => Math.abs(z - heel[2]) < .006), shoe.filter(([, , z]) => z > heel[2] + .15)]) {
          assert.ok(Math.abs(minimumY(patch) - heel[1]) < 1e-8, "The heel and forefoot rise evenly");
        }
        const [screenX, screenY] = project(heel);
        assert.ok(screenX > 0 && screenX < 640 && screenY > 39 && screenY < 365, "Both soles stay in frame");
        if (leg === other || t === 0) {
          for (const name of ["Heel", "Toe", "Knee", "Ankle"]) {
            assert.ok(difference(joints[leg + name], setup[leg + name]) < 1e-8, "The opposite leg remains planted");
          }
        }
      }
      if (t === 1) {
        assert.ok(Math.abs(joints[side + "Heel"][1] - .054366) < 1e-6);
        assert.ok(Math.abs(joints[side + "Ankle"][2] - .677360) < 1e-6);
      }
    }
    for (const [name, point] of Object.entries(setup)) {
      assert.ok(difference(pose.joints[name], point) < 1e-8, "The loop closes in the grounded setup");
    }
  }
  assert.equal(frames.size, 0, "Changing cameras and seeking keep the preview paused");
  controller.dispose();
});

test("the Standard lying alternating heel slide keeps both heel contacts and a supported torso", () => {
  const detailed = readFileSync(new URL("animations/supine-heel-slide.glb", app));
  const gltf = JSON.parse(detailed.toString("utf8", 20, 20 + detailed.readUInt32LE(12)));
  const { coach } = gltf.nodes.find((node) => node.extras?.motion_id === "supine-heel-slide").extras;
  const isMovement = ({ label }) => /^(?:Slide|End of slide|Return) · /.test(label);
  const phaseTimes = ({ label, start, end }) => [label, start, end];
  const authoredMovement = readCoachPhases(coach, 8).filter(isMovement).map(phaseTimes);

  let pose;
  const { api, frames } = fixture((sample) => { pose = sample; });
  const { controller } = demo(api, "supine-heel-slide");
  const { duration } = controller.getTimeline();
  assert.equal(duration, 8);
  assert.deepEqual(Array.from(controller.getPhases().filter(isMovement), phaseTimes), authoredMovement);
  const points = (mesh) => mesh.flatMap(({ face }) => face);
  const minimumY = (vertices) => Math.min(...vertices.map((point) => point[1]));
  const difference = (a, b) => Math.hypot(...a.map((value, dimension) => value - b[dimension]));
  for (const view of ["front", "side"]) {
    controller.setView(view);
    controller.seek(0);
    const setup = pose.joints;
    for (let frame = 0; frame <= 480; frame += 1) {
      const seconds = frame / 60;
      controller.seek(seconds / duration);
      const { joints, mesh, props, project, t } = pose;
      const side = seconds < 4 || seconds === duration ? "r" : "l";
      const other = side === "r" ? "l" : "r";
      const matY = props[0].box[1][1];
      const vertices = points(mesh);
      assert.ok(minimumY(vertices) >= matY - 1e-8, "The avatar does not enter the mat");
      assert.ok(Math.abs(minimumY(points(mesh.slice(0, 22))) - matY) < 1e-8, "The pelvis rests on the mat");
      const upperBack = points(mesh.slice(22, 114)).filter(([, , z]) => z > -.39 && z < -.23);
      assert.ok(Math.abs(minimumY(upperBack) - matY) < 1e-8, "The upper back rests on the mat");
      assert.ok(Math.abs(minimumY(points(mesh.slice(126, 168))) - matY) < 1e-8, "The head rests on the mat");
      for (const name of ["pelvis", "chest", "head", "rShoulder", "lShoulder", "rWrist", "lWrist", "rHip", "lHip"]) {
        assert.deepEqual(joints[name], setup[name]);
      }
      for (const leg of [side, other]) {
        const heel = joints[leg + "Heel"];
        const ankle = joints[leg + "Ankle"];
        const knee = joints[leg + "Knee"];
        const floor = vertices.filter(([x, y]) => Math.abs(x - heel[0]) < .06 && Math.abs(y - matY) < 1e-8);
        assert.ok(floor.some(([, , z]) => Math.abs(z - heel[2]) < .004), "The shoe's heel touches the mat");
        assert.ok(Math.abs(difference(joints[leg + "Hip"], knee) - .395) < 1e-8);
        assert.ok(Math.abs(difference(knee, ankle) - .365) < 1e-8);
        const [screenX, screenY] = project(heel);
        assert.ok(screenX > 0 && screenX < 640 && screenY > 39 && screenY < 365, "Both heels stay in frame");
        if (leg === other || t === 0) {
          assert.ok(floor.some(([, , z]) => z > heel[2] + .15), "The stationary whole foot stays flat");
          for (const name of ["Heel", "Toe", "Knee", "Ankle"]) {
            assert.ok(difference(joints[leg + name], setup[leg + name]) < 1e-8);
          }
        }
      }
      assert.ok(Math.abs(joints[side + "Heel"][2] - setup[side + "Heel"][2] - .185 * t) < 1e-8);
      if (t === 1) {
        const ankle = joints[side + "Ankle"];
        const knee = joints[side + "Knee"];
        assert.ok(Math.abs(ankle[1] - .115676) < 1e-6 && Math.abs(ankle[2] - .837659) < 1e-6);
        assert.ok(Math.abs(knee[1] - .284325) < 1e-6 && Math.abs(knee[2] - .513958) < 1e-6);
      }
    }
    assert.deepEqual(pose.joints, setup, "The loop closes in the grounded setup");
  }
  assert.equal(frames.size, 0, "Changing cameras and seeking keep the preview paused");
  controller.dispose();
});

test("the Standard right quad hold matches the authored press and keeps the heel, torso and towel grounded", () => {
  const detailed = readFileSync(new URL("animations/quad-set.glb", app));
  assert.equal(createHash("sha256").update(detailed).digest("hex"),
    "565aebf817fe3624d7f0963a7d0c2db53b444ed56b34d42db90e1a16fd6b9f5b");
  const gltf = JSON.parse(detailed.toString("utf8", 20, 20 + detailed.readUInt32LE(12)));
  const { coach } = gltf.nodes.find((node) => node.extras?.motion_id === "quad-set").extras;
  const phaseTimes = ({ label, start, end }) => [label, start, end];
  // Measured on the unchanged GLB at the authored loop's endpoints and moving phases.
  const reference = [
    [0, .133719, .554226, .107010, .918247], [.9, .130754, .554401, .107258, .918644],
    [1.15, .127451, .554569, .107493, .919023], [1.4, .126426, .554615, .107558, .919127],
    [6.4, .126426, .554615, .107558, .919127], [6.65, .127451, .554569, .107493, .919023],
    [7, .132028, .554328, .107156, .918480], [8, .133719, .554226, .107010, .918247]
  ];
  let pose;
  const { api, frames } = fixture((sample) => { pose = sample; }, true);
  const preview = demo(api, "quad-set");
  const { controller } = preview;
  assert.equal(preview.view, "Side view");
  const { duration } = controller.getTimeline();
  assert.equal(duration, 8);
  assert.deepEqual(Array.from(controller.getPhases(), phaseTimes), readCoachPhases(coach, duration).map(phaseTimes));
  const hold = controller.getPhases().find(({ label }) => label === "Hold");
  assert.equal(hold.end - hold.start, 5);
  const initial = pose.joints;
  const points = (mesh) => mesh.flatMap(({ face }) => face);
  const minimumY = (vertices) => Math.min(...vertices.map((point) => point[1]));
  const distance = (a, b) => Math.hypot(...a.map((value, dimension) => value - b[dimension]));

  // Intersect rendered faces with a sagittal slice, then sample the skin and roll at the same depth.
  const surfaceHeights = (mesh, sliceX, depth) => mesh.flatMap(({ face }) => {
    const section = [];
    for (let index = 0; index < face.length; index += 1) {
      const start = face[index];
      const end = face[(index + 1) % face.length];
      if (sliceX <= Math.min(start[0], end[0]) || sliceX >= Math.max(start[0], end[0])) continue;
      const amount = (sliceX - start[0]) / (end[0] - start[0]);
      section.push([start[1] + (end[1] - start[1]) * amount, start[2] + (end[2] - start[2]) * amount]);
    }
    if (section.length !== 2) return [];
    const [[y1, z1], [y2, z2]] = section;
    if (depth < Math.min(z1, z2) || depth >= Math.max(z1, z2)) return [];
    return [y1 + (y2 - y1) * (depth - z1) / (z2 - z1)];
  });

  for (const [view, label] of [["front", "Front · foot-end"], ["side", "Side view"]]) {
    controller.setView(view);
    assert.equal(preview.view, label);
    for (const [seconds, kneeY, kneeZ, ankleY, ankleZ] of reference) {
      controller.seek(seconds / duration);
      assert.equal(controller.getTimeline().seconds, seconds);
      for (const [actual, expected] of [[pose.joints.rKnee, [.100, kneeY, kneeZ]], [pose.joints.rAnkle, [.100, ankleY, ankleZ]]]) {
        assert.ok(distance(actual, expected) < .0002, `authored leg position at ${seconds}s`);
      }
    }
    controller.seek(1.4 / duration);
    assert.equal(preview.phase, "Hold 5s");
  }
  for (let frame = 0; frame <= 480; frame += 1) {
    const seconds = frame / 60;
    controller.seek(seconds / duration);
    const { joints, mesh, propMesh, props, project, t } = pose;
    const floor = props[0].box[1][1];
    const vertices = points(mesh);
    const rollFaces = propMesh.slice(6);
    const towel = points(rollFaces);
    assert.ok(towel.length > 40, "The towel has a rendered rounded surface");
    assert.ok(minimumY(vertices) >= floor - 1e-8, "The avatar does not enter the mat");
    assert.ok(Math.abs(minimumY(points(mesh.slice(22, 114))) - floor) < 1e-8, "The back rests on the mat");
    assert.ok(Math.abs(minimumY(points(mesh.slice(126, 168))) - floor) < 1e-8, "The head rests on the mat");
    assert.ok(Math.abs(minimumY(towel) - floor) < 1e-8, "The towel does not float or slide under the mat");
    const top = Math.max(...towel.map(([, y]) => y));
    const depths = towel.map(([, , z]) => z);
    const width = Math.max(...depths) - Math.min(...depths);
    assert.ok(Math.abs(top - (.087219 - .007293 * t)) < .0002);
    assert.ok(Math.abs(width - (.099764 + .008480 * t)) < .0002);
    const sliceX = .1025;
    const depth = props[1].roll.center[2];
    const garment = surfaceHeights(mesh, sliceX, depth);
    const cloth = surfaceHeights(rollFaces, sliceX, depth);
    assert.ok(garment.length && cloth.length, "The right knee overlaps the towel");
    const gap = Math.min(...garment) - Math.max(...cloth);
    assert.ok(Math.abs(gap) < .003, `right knee stays in contact with the roll at ${seconds}s (${gap}m)`);

    for (const [key, point] of Object.entries(initial)) {
      if (!["rKnee", "rAnkle", "rToe"].includes(key)) assert.deepEqual(joints[key], point);
    }
    for (const side of ["r", "l"]) {
      const [x, , heelZ] = joints[side + "Heel"];
      const contacts = vertices.filter(([px, y]) => Math.abs(px - x) < .05 && Math.abs(y - floor) < 1e-8);
      assert.ok(contacts.some(([, , z]) => Math.abs(z - heelZ) < .0001), "Each heel has real sole contact");
      if (side === "l") assert.ok(contacts.some(([, , z]) => z > heelZ + .15), "The left forefoot remains planted");
      assert.ok(Math.abs(distance(joints[side + "Hip"], joints[side + "Knee"]) - .395) < 1e-8);
      assert.ok(Math.abs(distance(joints[side + "Knee"], joints[side + "Ankle"]) - .365) < 1e-8);
      const [screenX, screenY] = project(joints[side + "Heel"]);
      assert.ok(screenX > 0 && screenX < 640 && screenY > 39 && screenY < 365);
    }
    assert.ok(Math.abs(joints.rHeel[2] - .985469) < 1e-6);
  }
  assert.deepEqual(pose.joints, initial, "The loop closes at the resting pose");
  assert.equal(frames.size, 0, "Seeking and changing cameras keep the preview paused");
  controller.dispose();
});

test("the inline right heel slide matches the authored range, heel contact and timing when switching cameras", () => {
  const detailed = readFileSync(new URL("animations/knee-warmup-slide.glb", app));
  assert.equal(createHash("sha256").update(detailed).digest("hex"),
    "88ddf1988914a4208d4ac21de224df6d1d96dc48c5ec3b431fd2bf9b21348d79");
  // Measured independently from the authored GLB's joints and rear-sole point.
  // Heel depth is measured from the hip and height from the mat, in metres.
  const reference = [
    [0, 4.9224, .830197, .104599], [.400, 4.9224, .830197, .104599],
    [.700, 19.0535, .817454, .106564], [1.150, 54.1728, .720194, .118643],
    [1.900, 76.5578, .610197, .125648], [2.300, 76.5578, .610197, .125648],
    [2.650, 71.5716, .637755, .124583], [2.950, 54.1690, .720193, .118641],
    [3.600, 4.9224, .830197, .104599], [4, 4.9224, .830197, .104599]
  ];
  let pose;
  const { api, frames } = fixture((sample) => { pose = sample; });
  const preview = demo(api, "knee-warmup-slide");
  const { controller } = preview;
  assert.equal(controller.getTimeline().duration, 4);
  assert.deepEqual(Array.from(controller.getPhases(), ({ label, start }) => [label, start]),
    [["Set up", 0], ["Move", .4], ["Hold", 1.9], ["Return", 2.3], ["Reset", 3.6]]);
  const initial = pose.joints;
  const kneeBend = (hip, knee, ankle) => {
    const thigh = hip.map((point, axis) => point - knee[axis]);
    const shin = ankle.map((point, axis) => point - knee[axis]);
    const cosine = thigh.reduce((sum, point, axis) => sum + point * shin[axis], 0) /
      (Math.hypot(...thigh) * Math.hypot(...shin));
    return 180 - Math.acos(Math.max(-1, Math.min(1, cosine))) * 180 / Math.PI;
  };
  const legScale = .860 / .760;
  for (const [seconds, rightDegrees, relativeHeelDepth, ankleHeight] of reference) {
    controller.seek(seconds / 4);
    const visible = pose;
    for (const [camera, cameraLabel] of [["front", "Front · foot-end"], ["side", "Side view"]]) {
      controller.setView(camera);
      assert.equal(preview.view, cameraLabel);
      assert.equal(controller.getTimeline().seconds, seconds);
      assert.deepEqual(pose.joints, visible.joints);
      const { joints, mesh, props } = pose;
      const floor = props[0].box[1][1];
      const { rHip, rKnee, rAnkle, rHeel, lHip, lKnee, lAnkle } = joints;
      // The GLB interpolates 30 Hz poses while Standard evaluates every timestamp.
      assert.ok(Math.abs(kneeBend(rHip, rKnee, rAnkle) - rightDegrees) < .1, `right knee at ${seconds}s`);
      assert.ok(Math.abs(kneeBend(lHip, lKnee, lAnkle) - 4.9224) < .02, `left knee at ${seconds}s`);
      assert.ok(Math.abs(rHeel[2] / legScale - relativeHeelDepth) < .00015);
      assert.ok(Math.abs(rAnkle[1] / legScale - ankleHeight) < .00002);
      assert.ok(Math.abs(rKnee[0] - rHip[0]) < 1e-10 && rAnkle[0] === rHip[0] && rHeel[0] === rHip[0]);
      for (const key of ["pelvis", "chest", "head", "rHip", "lHip", "lKnee", "lAnkle", "lHeel", "lToe"]) {
        assert.deepEqual(joints[key], initial[key], key);
      }
      for (const [side, sign] of [["r", 1], ["l", -1]]) {
        const heel = joints[`${side}Heel`];
        const vertices = mesh.flatMap(({ face }) => face).filter(([x, , z]) => sign * x > .04 && z >= heel[2] - .07);
        assert.ok(vertices.length > 10, "The heel is backed by a rendered shoe");
        assert.ok(Math.abs(Math.min(...vertices.map((point) => point[1])) - floor) < 1e-10, "The shoe touches the mat");
        assert.ok(vertices.some((point) => Math.abs(point[1] - floor) < 1e-10 && Math.abs(point[2] - heel[2]) < 1e-10),
          "The lowest contact is at the heel");
      }
    }
  }
  assert.deepEqual(pose.joints, initial);
  assert.equal(frames.size, 0, "Seeking and changing cameras keep the preview paused");
  controller.dispose();
});

test("the inline shallow wall push-up matches the authored range and keeps palms and soles planted", () => {
  const detailed = readFileSync(new URL("animations/shallow-wall-push-up.glb", app));
  const gltf = JSON.parse(detailed.toString("utf8", 20, 20 + detailed.readUInt32LE(12)));
  const { coach } = gltf.nodes.find((node) => node.extras?.motion_id === "shallow-wall-push-up").extras;
  const authored = readCoachPhases(coach, 4).map(({ label, start, end }) => [label, start, end]);
  let pose;
  const { api, frames } = fixture((sample) => { pose = sample; });
  const preview = demo(api, "shallow-wall-push-up");
  const { controller } = preview;
  const { duration } = controller.getTimeline();
  assert.equal(duration, 4);
  assert.deepEqual(Array.from(controller.getPhases(), ({ label, start, end }) => [label, start, end]), authored);

  function elbowAngle({ shoulder, elbow, wrist }) {
    const upper = shoulder.map((value, dimension) => value - elbow[dimension]);
    const lower = wrist.map((value, dimension) => value - elbow[dimension]);
    const cosine = upper.reduce((sum, value, dimension) => sum + value * lower[dimension], 0) /
      (Math.hypot(...upper) * Math.hypot(...lower));
    return Math.acos(cosine) * 180 / Math.PI;
  }

  const contacts = ["rWallPalm", "lWallPalm", "rWrist", "lWrist", "rHeel", "lHeel", "rToe", "lToe"];
  for (const view of ["front", "side"]) {
    controller.setView(view);
    controller.seek(0);
    const setup = pose.joints;
    const wallOutline = pose.props;
    const { cameraX, cameraY, cameraZ, project } = pose;
    if (view === "front") {
      assert.equal(preview.view, "Rear view");
      assert.ok(Math.abs(cameraY / -cameraZ - .94 / 3.23) < 1e-10 && cameraZ < 0 && cameraX === 0);
      assert.ok(project(setup.rShoulder)[0] > project(setup.lShoulder)[0], "Rear shows the model's right shoulder on screen right");
    } else {
      assert.equal(preview.view, "Side view");
      assert.deepEqual([cameraX, cameraY, cameraZ], [1, 0, 0]);
      assert.ok(project(setup.rWrist)[0] > project(setup.rShoulder)[0], "The wall stays on screen right");
    }
    for (let frame = 0; frame <= 240; frame += 1) {
      const seconds = frame / 60;
      controller.seek(seconds / duration);
      const { joints, mesh, props } = pose;
      const wall = props[0].line[0][2];
      assert.deepEqual(props, wallOutline);
      for (const name of contacts) assert.deepEqual(joints[name], setup[name]);
      const vertices = mesh.flatMap(({ face }) => face);
      assert.ok(vertices.every(([, y, z]) => y >= -1e-8 && z <= wall + 1e-8), "The body does not enter the floor or wall");
      for (const side of ["r", "l"]) {
        const [handX] = joints[side + "WallPalm"];
        const contact = vertices.filter(([x, y, z]) => Math.abs(x - handX) < .06 && y >= 1.31 && Math.abs(z - wall) < 1e-8);
        assert.ok(contact.some(([, y]) => y < 1.34) && contact.some(([, y]) => y > 1.45),
          "The palm and fingertips touch the wall together");
        const contactXs = contact.map(([x]) => x);
        assert.ok(Math.max(...contactXs) - Math.min(...contactXs) > .06, "The palm contact spans the hand");
        const [footX] = joints[side + "Heel"];
        const floor = vertices.filter(([x, y]) => Math.abs(x - footX) < .06 && Math.abs(y) < 1e-8);
        assert.ok(floor.some(([, , z]) => z < -.075) && floor.some(([, , z]) => z > .15), "The heel and forefoot stay down");
        const feet = vertices.filter(([x, y]) => Math.abs(x - footX) < .06 && y < .105);
        const toeGap = wall - Math.max(...feet.map(([, , z]) => z));
        assert.ok(Math.abs(toeGap - .406) < 1e-8);
        const angle = elbowAngle({ shoulder: joints[side + "Shoulder"], elbow: joints[side + "Elbow"], wrist: joints[side + "Wrist"] });
        assert.ok(angle >= 123.03 && angle <= 172.26, `Shallow elbow range at ${seconds}s`);
        if (seconds === 0 || seconds >= 3.6) assert.ok(Math.abs(angle - 172.24) < .015, "Settle in the opening pose");
        if (seconds >= 1.9 && seconds <= 2.3) assert.ok(Math.abs(angle - 123.04) < .015, "Hold the authored shallow depth");
      }
      if (seconds >= 1.9 && seconds <= 2.3) {
        assert.ok(Math.abs(joints.rShoulder[2] - setup.rShoulder[2] - .069154) < 1e-6);
      }
    }
    assert.deepEqual(pose.joints, setup);
  }
  assert.equal(frames.size, 0, "Seeking and changing cameras keep the preview paused");
  controller.dispose();
});

for (const id of ["supported-hip-abduction", "supported-hip-abduction-band"]) {
  test(`${id} shifts before lifting and keeps the counter and grounded shoe contacts in either view`, () => {
    const detailed = readFileSync(new URL(`animations/${id}.glb`, app));
    const gltf = JSON.parse(detailed.toString("utf8", 20, 20 + detailed.readUInt32LE(12)));
    const { coach } = gltf.nodes.find((node) => node.extras?.motion_id === id).extras;
    const phaseTimes = ({ label, start, end }) => [label, start, end];
    const expected = readCoachPhases(coach, 10).map(phaseTimes);
    let pose;
    const { api, frames } = fixture((sample) => { pose = sample; });
    const preview = demo(api, id);
    const { controller } = preview;
    assert.equal(controller.getTimeline().duration, 10);
    assert.deepEqual(Array.from(controller.getPhases(), phaseTimes), expected);

    for (const view of ["front", "side"]) {
      controller.setView(view);
      controller.seek(0);
      const { joints: setup, props, project, cameraX, cameraY, cameraZ } = pose;
      if (view === "front") {
        assert.deepEqual([cameraX, cameraY, cameraZ], [0, 0, 1]);
        assert.ok(project(setup.lHip)[0] > project(setup.rHip)[0], "Front shows the model's left on screen right");
      } else {
        assert.ok(Math.abs(cameraY / cameraX - .26 / 2.725) < 1e-10);
        assert.ok(Math.abs(cameraZ / cameraX - 1.525 / 2.725) < 1e-10);
      }
      const [[minX, , minZ], [maxX, deckY, maxZ]] = props[0].box;
      for (const [leg, stance, sign, half] of [["r", "l", 1, 0], ["l", "r", -1, 5]]) {
        const samples = [0, .35, .76, 1.10, 1.15, 1.70, 2.45, 2.63, 2.85, 3.54, 4.10, 4.56, 4.89];
        for (const time of samples) {
          controller.seek((time + half) / 10);
          const { joints, mesh } = pose;
          const vertices = mesh.flatMap(({ face }) => face);
          const hand = vertices.filter(([x, y, z]) => x >= minX && x <= maxX && z >= minZ && z <= maxZ && y > deckY - .045);
          assert.ok(Math.min(...hand.map(([, y]) => y)) >= deckY - 1e-10, "The hand stays out of the counter");
          const fingertips = hand.filter(([, y]) => Math.abs(y - deckY) < 1e-10);
          const fingertipWidth = Math.max(...fingertips.map(([x]) => x)) - Math.min(...fingertips.map(([x]) => x));
          assert.ok(fingertipWidth > .044, "The fingertip pads stay supported across the hand");
          for (const key of ["lCounterPalm", "lWrist", `${stance}Ankle`, `${stance}Heel`, `${stance}Toe`]) {
            assert.deepEqual(joints[key], setup[key]);
          }
          assert.equal(joints.rHip[1], joints.lHip[1], "Keep the pelvis level");
          for (const side of ["r", "l"]) {
            const [x, y, back] = joints[`${side}Heel`];
            const [, , front] = joints[`${side}Toe`];
            const sole = vertices.filter(([vx, vy]) => Math.abs(vx - x) < .06 && Math.abs(vy - y) < 1e-10);
            assert.ok(sole.some(([, , z]) => Math.abs(z - back) < .001));
            assert.ok(sole.some(([, , z]) => z > front - .06), "The shoe is supported at the heel and forefoot at the same height");
          }
          if (time <= 1.15 || time >= 4.10) {
            assert.ok(joints[`${leg}Heel`].every((value, dimension) =>
              Math.abs(value - setup[`${leg}Heel`][dimension]) < 1e-10));
          }
          if (time >= 1.10 && time <= 4.10) assert.ok(Math.abs(joints.pelvis[0] + sign * .092) < 1e-10);
          if (time === 2.63) {
            assert.equal(preview.phase, `Top · ${sign === 1 ? "Right" : "Left"}`);
            assert.ok(Math.abs(joints[`${leg}Heel`][1] - .052195) < 1e-6);
            assert.ok(Math.abs((joints[`${leg}Heel`][0] - setup[`${leg}Heel`][0]) * sign - .185645) < 1e-6);
            if (id.endsWith("-band")) {
              const { line } = pose.props.at(-1);
              assert.deepEqual(line[0], line.at(-1), "The band stays closed around both thighs");
              for (const [prefix, start] of [["r", 0], ["l", 9]]) {
                assert.ok(line.slice(start, start + 9).every(([, y]) => y > joints[`${prefix}Knee`][1] + .06));
              }
            }
          }
        }
      }
      controller.seek(1);
      for (const [key, values] of Object.entries(pose.joints)) {
        assert.ok(values.every((value, dimension) => Math.abs(value - setup[key][dimension]) < 1e-10), key);
      }
    }
    assert.equal(frames.size, 0, "Seeking and changing cameras keep the preview paused");
    controller.dispose();
  });
}

test("the inline floor push-up matches Detailed form, timing and contact in both views", () => {
  const detailed = readFileSync(new URL("animations/push-up.glb", app));
  assert.equal(createHash("sha256").update(detailed).digest("hex"),
    "2f976aac25418f5fbe3219bdafa7ecfc793db27a23b0f9f3aae6420be7a3d4f9");
  const gltf = JSON.parse(detailed.toString("utf8", 20, 20 + detailed.readUInt32LE(12)));
  const { coach } = gltf.nodes.find((node) => node.extras?.motion_id === "floor-push-up").extras;
  const phases = readCoachPhases(coach, 4).map(({ label, start, end }) => [label, start, end]);
  // Sampled from the GLB by tools/motion/verify_pushup.py. For each second:
  // elbow angle and position, ankle height and depth, hip and head height.
  const reference = [
    [0, 161.941653, .230567, .314924, -.447286, .134809, .744886, .415134, .695458],
    [.4, 161.941653, .230567, .314924, -.447286, .134809, .744886, .415134, .695458],
    [.541, 159.567808, .233981, .314165, -.443430, .135710, .744003, .414384, .693058],
    [.767, 140.878099, .260180, .306162, -.417880, .146169, .732535, .404896, .663622],
    [1, 116.227900, .292008, .294202, -.400159, .166127, .700783, .379663, .593199],
    [1.15, 102.825125, .307987, .290287, -.402208, .176200, .671242, .355932, .535664],
    [1.501, 84.835314, .331414, .292072, -.436318, .176704, .606841, .298117, .419531],
    [1.9, 81.109939, .338505, .292646, -.454686, .170966, .586908, .277154, .383341],
    [2.1, 81.109939, .338505, .292646, -.454686, .170966, .586908, .277154, .383341],
    [2.3, 81.109939, .338505, .292646, -.454686, .170966, .586908, .277154, .383341],
    [2.512, 82.070603, .336478, .292602, -.449215, .172845, .592400, .283130, .393416],
    [2.663, 85.383627, .330517, .291928, -.434181, .177237, .609485, .300752, .424267],
    [2.95, 102.832392, .307980, .290279, -.402209, .176186, .671242, .355927, .535667],
    [3.151, 124.657558, .281518, .297911, -.403763, .158965, .714259, .390296, .621628],
    [3.42, 155.613091, .239633, .312724, -.437307, .137447, .742256, .412910, .688374],
    [3.6, 161.941653, .230567, .314924, -.447286, .134809, .744886, .415134, .695458],
    [4, 161.941653, .230567, .314924, -.447286, .134809, .744886, .415134, .695458]
  ];
  let pose;
  const environment = fixture((sample) => { pose = sample; });
  const preview = demo(environment.api, "floor-push-up");
  const { controller } = preview;
  assert.equal(controller.getTimeline().duration, 4);
  assert.deepEqual(Array.from(controller.getPhases(), ({ label, start, end }) => [label, start, end]), phases);
  const initial = pose.joints;
  const subtract = (a, b) => a.map((n, i) => n - b[i]);
  const distance = (a, b) => Math.hypot(...subtract(a, b));
  const angle = (a, b, c) => {
    const ab = subtract(a, b);
    const cb = subtract(c, b);
    const dot = ab.reduce((sum, n, i) => sum + n * cb[i], 0);
    return Math.acos(Math.max(-1, Math.min(1, dot / (Math.hypot(...ab) * Math.hypot(...cb))))) * 180 / Math.PI;
  };
  const vertices = ({ mesh }) => mesh.flatMap(({ face }) => face);
  const grounded = (points) => points.filter(([, y]) => Math.abs(y) < 1e-8);
  const initialContact = grounded(vertices(pose));
  const span = (surface, axis) => Math.max(...surface.map((point) => point[axis])) -
    Math.min(...surface.map((point) => point[axis]));
  for (const sign of [1, -1]) {
    const palm = initialContact.filter(([x, , z]) => sign * x > .17 && z < -.48);
    const forefoot = initialContact.filter(([x, , z]) => sign * x > .04 && z > .54);
    assert.ok(palm.length >= 50 && span(palm, 0) > .066 && span(palm, 2) > .088, "Palm and fingers touch the floor");
    assert.ok(forefoot.length >= 10 && span(forefoot, 0) > .05, "The forefoot rests on the floor");
  }
  for (const [seconds, degrees, elbowX, elbowY, elbowZ, ankleY, ankleZ, hipY, headY] of reference) {
    controller.seek(seconds / 4);
    const visible = pose.joints;
    for (const [camera, label, cameraX, cameraZ] of [
      ["front", "Front · foot-end", 0, .918380], ["side", "Side view", .984751, 0]
    ]) {
      controller.setView(camera);
      assert.equal(preview.view, label);
      assert.equal(controller.getTimeline().seconds, seconds);
      const [phase = "Reset"] = phases.find(([, start, end]) => seconds >= start && seconds < end) ?? [];
      assert.equal(preview.phase, phase === "Set up" ? "Setup" : phase);
      assert.deepEqual(pose.joints, visible, "The camera switch preserves the sampled pose");
      assert.ok(Math.abs(pose.cameraX - cameraX) < 1e-6 && Math.abs(pose.cameraZ - cameraZ) < 1e-6);
      const { joints, project } = pose;
      const points = vertices(pose);
      assert.ok(points.every(([, y]) => y >= -1e-8), `mesh above floor at ${seconds}s`);
      assert.deepEqual(grounded(points), initialContact, "Mesh contact points remain fixed in both views");
      assert.ok(points.every((point) => {
        const [x, y] = project(point);
        return x > 0 && x < 640 && y > 39 && y < 365;
      }), `entire body visible in ${camera} at ${seconds}s`);
      assert.ok(Math.abs(joints.pelvis[1] - hipY) < .0012 && Math.abs(joints.head[1] - headY) < .0012);
      const middleAnkle = [0, joints.rAnkle[1], joints.rAnkle[2]];
      assert.ok(angle(joints.head, joints.pelvis, middleAnkle) > 179.99, "Head, pelvis and ankles follow one line");
      for (const [side, sign] of [["r", 1], ["l", -1]]) {
        const shoulder = joints[side + "Shoulder"];
        const elbow = joints[side + "Elbow"];
        const wrist = joints[side + "Wrist"];
        const hip = joints[side + "Hip"];
        const knee = joints[side + "Knee"];
        const ankle = joints[side + "Ankle"];
        for (const key of ["Wrist", "Palm", "Toe"]) {
          assert.deepEqual(joints[side + key], initial[side + key], key);
        }
        assert.ok(Math.abs(angle(shoulder, elbow, wrist) - degrees) < .3, `${side} elbow angle at ${seconds}s`);
        assert.ok(distance(elbow, [elbowX * sign, elbowY, elbowZ]) < .0012, `${side} elbow path at ${seconds}s`);
        assert.ok(Math.hypot(ankle[1] - ankleY, ankle[2] - ankleZ) < .0012);
        assert.ok(Math.abs(distance(shoulder, elbow) - .309) < 1e-8);
        assert.ok(Math.abs(distance(elbow, wrist) - .27) < 1e-8);
        assert.ok(angle(hip, knee, ankle) > 179);
      }
    }
  }
  assert.deepEqual(pose.joints, initial);
  assert.equal(environment.frames.size, 0);
  controller.setPlaying(true);
  environment.advance(150);
  assert.ok(controller.getTimeline().seconds < .15, "The demo wraps to the start when playback resumes");
  assert.deepEqual(pose.joints, initial);
  controller.dispose();
});

test("the heel slide and floor push-up show the same anatomical sides in Standard and Detailed", () => {
  let pose;
  const { api } = fixture((sample) => { pose = sample; });
  for (const [id, file] of [["knee-warmup-slide", "knee-warmup-slide"], ["floor-push-up", "push-up"]]) {
    const bytes = readFileSync(new URL(`animations/${file}.glb`, app));
    const gltf = JSON.parse(bytes.toString("utf8", 20, 20 + bytes.readUInt32LE(12)));
    const roots = gltf.scenes[gltf.scene].nodes.map((index) => gltf.nodes[index]);
    const { controller } = demo(api, id);
    for (const [view, camera, pairs] of [
      ["front", "Front · foot end", [["rKnee", "lKnee"], ["rAnkle", "lAnkle"]]],
      ["side", "Side · right", [["head", "rAnkle"], ["rKnee", "rAnkle"]]]
    ]) {
      const { rotation: [x, y, z, w] } = roots.find((node) => node.camera !== undefined && node.name === camera);
      // Rotate the Detailed camera's local screen-right axis into model space.
      const right = [1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w)];
      controller.setView(view);
      for (const seconds of [0, .4, 1.15, 1.9, 2.3, 2.95, 4]) {
        controller.seek(seconds / 4);
        for (const [first, second] of pairs) {
          const a = pose.joints[first];
          const b = pose.joints[second];
          const detailedOffset = right.reduce((sum, axis, index) => sum + axis * (a[index] - b[index]), 0);
          const standardOffset = pose.project(a)[0] - pose.project(b)[0];
          assert.ok(detailedOffset > .1 && standardOffset > 10, `${id} ${view} ${first} should be right of ${second} at ${seconds}s`);
        }
      }
    }
    controller.dispose();
  }
});

test("supine Standard demos match the exported axes in their shared cameras", () => {
  let pose;
  const { api } = fixture((sample) => { pose = sample; });
  const clips = [
    ["glute-bridge", "Front · overhead", "Side · right"],
    ["glute-bridge-band", "Front · overhead", "Side · right"],
    ["supine-heel-slide", "Overhead", "Side · right"],
    ["supine-march", "Front · overhead", "Side · right with foot-end offset"],
    ["quad-set", "Front · foot end", "Side · right", "Front · foot-end"]
  ];
  const unit = (vector) => vector.map((value) => value / Math.hypot(...vector));
  const basis = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
  for (const [id, front, side, frontLabel = "Overhead view"] of clips) {
    const bytes = readFileSync(new URL(`animations/${id}.glb`, app));
    const gltf = JSON.parse(bytes.toString("utf8", 20, 20 + bytes.readUInt32LE(12)));
    const roots = gltf.scenes[gltf.scene].nodes.map((index) => gltf.nodes[index]);
    const preview = demo(api, id);
    for (const [view, name, label] of [["front", front, frontLabel], ["side", side, "Side view"]]) {
      const { rotation } = roots.find((node) => node.camera !== undefined && node.name === name);
      const [x, y, z, w] = unit(rotation);
      const expected = [
        [1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w)],
        [2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w)],
        [2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)]
      ];
      preview.controller.setView(view);
      assert.equal(preview.view, label);
      const { project, cameraX, cameraY, cameraZ } = pose;
      const [originX, originY] = project([0, 0, 0]);
      const actual = [
        unit(basis.map((axis) => project(axis)[0] - originX)),
        unit(basis.map((axis) => originY - project(axis)[1])),
        [cameraX, cameraY, cameraZ]
      ];
      expected.forEach((axis, index) => {
        assert.ok(Math.hypot(...axis.map((value, dimension) => value - actual[index][dimension])) < 2e-6,
          `${id} ${name} basis ${index} matches the GLB`);
      });
    }
    preview.controller.dispose();
  }
});

test("the Standard low band row follows the authored wrists, grips and separate fixed mounts", () => {
  const detailed = readFileSync(new URL("animations/low-band-row.glb", app));
  assert.equal(createHash("sha256").update(detailed).digest("hex"),
    "b0f4a739df3784702d61ebd235a4f6cf1c1954a2a24b5210a1a9b9f4120675b5");
  const gltf = JSON.parse(detailed.toString("utf8", 20, 20 + detailed.readUInt32LE(12)));
  const { coach } = gltf.nodes.find((node) => node.extras?.motion_id === "low-band-row").extras;
  const phaseTimes = ({ label, start, end }) => [label, start, end];
  // Sampled independently from the authored GLB in Standard's +Z-forward coordinates.
  const reference = [
    [0, [.182583, 1.064, .465342], [.180950, 1.040221, .523659], [.189583, 1.165912, .215412]],
    [.70, [.182583, 1.064, .457726], [.180950, 1.041964, .516723], [.189583, 1.158441, .204878]],
    [1.15, [.182583, 1.063970, .381262], [.180950, 1.052104, .443113], [.189583, 1.114823, .116186]],
    [1.90, [.182583, 1.064, .273010], [.180950, 1.056273, .335513], [.189583, 1.097117, .005140]],
    [2.30, [.182583, 1.064, .273010], [.180950, 1.056273, .335513], [.189583, 1.097117, .005140]],
    [2.82, [.182583, 1.063967, .343332], [.180950, 1.054555, .405604], [.189583, 1.104306, .076454]],
    [3.60, [.182583, 1.064, .465342], [.180950, 1.040221, .523659], [.189583, 1.165912, .215412]],
    [4, [.182583, 1.064, .465342], [.180950, 1.040221, .523659], [.189583, 1.165912, .215412]]
  ];
  let pose;
  const { api, frames } = fixture((sample) => { pose = sample; });
  const preview = demo(api, "low-band-row");
  const { controller } = preview;
  assert.equal(controller.getTimeline().duration, 4);
  assert.deepEqual(Array.from(controller.getPhases(), phaseTimes), readCoachPhases(coach, 4).map(phaseTimes));
  const distance = (a, b) => Math.hypot(...a.map((value, i) => value - b[i]));
  const grounded = () => pose.mesh.flatMap(({ face }) => face).filter(([, y]) => Math.abs(y) < 1e-10);
  const setup = pose.joints;
  const shoeContacts = grounded();
  for (const sign of [-1, 1]) {
    const sole = shoeContacts.filter(([x]) => x * sign > .08);
    assert.ok(sole.some(([, , z]) => z < -.04) && sole.some(([, , z]) => z > .12));
  }
  for (const [view, label] of [["front", "Front view"], ["side", "Side view"], ["extra", "Three-quarter view"]]) {
    controller.setView(view);
    assert.equal(preview.view, label);
    for (const [seconds, wrist, grip, elbow] of reference) {
      controller.seek(seconds / 4);
      assert.ok(Math.abs(controller.getTimeline().seconds - seconds) < 1e-10);
      const bands = pose.props.filter(({ line }) => line);
      assert.equal(bands.length, 2);
      for (const [index, [prefix, sign]] of [["r", 1], ["l", -1]].entries()) {
        const [mount, endpoint] = bands[index].line;
        assert.deepEqual(Array.from(mount), [sign * .023, 1.046, .930]);
        assert.deepEqual(endpoint, pose.joints[`${prefix}Grip`]);
        assert.ok(Math.abs(distance(endpoint, pose.joints[`${prefix}Wrist`]) - .063) < 1e-10);
        for (const [joint, target] of [["Wrist", wrist], ["Grip", grip], ["Elbow", elbow]]) {
          assert.ok(distance(pose.joints[prefix + joint], [target[0] * sign, target[1], target[2]]) < .00025,
            `${prefix} ${joint} follows the authored motion at ${seconds}s`);
        }
      }
      assert.deepEqual(pose.joints.pelvis, setup.pelvis);
      assert.deepEqual(grounded(), shoeContacts);
    }
  }
  const { cameraX, cameraY, cameraZ, project } = pose;
  assert.ok(distance([cameraX, cameraY, cameraZ], [.778251, .114931, .617347]) < .000002);
  const gripSpacing = Math.abs(project(pose.joints.rGrip)[0] - project(pose.joints.lGrip)[0]);
  const setupGrip = project(pose.joints.rGrip);
  controller.seek(1.9 / 4);
  assert.ok(gripSpacing > 30 && Math.abs(project(pose.joints.rGrip)[0] - setupGrip[0]) > 20);
  assert.equal(frames.size, 0, "Changing views and seeking preserve the paused preview");
  controller.dispose();
});

test("the Standard single-arm row carries the same handle through both authored handovers", () => {
  const detailed = readFileSync(new URL("animations/single-arm-band-row.glb", app));
  assert.equal(createHash("sha256").update(detailed).digest("hex"),
    "4e3443e7969c378518b5b4866fb47ba4659b2b836311b505aa6f904b096845c4");
  const gltf = JSON.parse(detailed.toString("utf8", 20, 20 + detailed.readUInt32LE(12)));
  const { coach } = gltf.nodes.find((node) => node.extras?.motion_id === "single-arm-band-row").extras;
  const phases = readCoachPhases(coach, 12).map(({ label, start, end }) => [label, start, end]);
  // Measured via the independent exported GLB sampler in verify_pushup.py.
  // The triplets are the band handle and both elbows in Standard's +Z-forward coordinates.
  const reference = [
    [0, [.180950, 1.040220, .523658], [.189583, 1.165912, .215412], [-.199087, 1.097993, -.008712]],
    [.9, [.180950, 1.046104, .495084], [.189583, 1.140697, .175919], [-.199087, 1.097993, -.008712]],
    [1.9, [.180950, 1.056273, .335513], [.189583, 1.097117, .005140], [-.199087, 1.097993, -.008712]],
    [3.05, [.180950, 1.049501, .469935], [.189583, 1.126107, .146016], [-.199087, 1.097993, -.008712]],
    [4, [.100244, 1.047223, .494215], [.178157, 1.145489, .187588], [-.226906, 1.102155, .040088]],
    [4.31, [.035881, 1.053000, .470001], [.160144, 1.141249, .179988], [-.160148, 1.141244, .179979]],
    [4.45, [-.002422, 1.053000, .470000], [.160143, 1.141249, .179988], [-.160143, 1.141249, .179988]],
    [4.58, [-.035956, 1.053000, .470002], [.160150, 1.141242, .179976], [-.160145, 1.141249, .179988]],
    [5, [-.088184, 1.048302, .489724], [.217893, 1.103338, .062619], [-.175607, 1.144162, .185508]],
    [6, [-.180950, 1.040220, .523659], [.199087, 1.097993, -.008713], [-.189583, 1.165912, .215412]],
    [7.9, [-.180950, 1.056273, .335513], [.199087, 1.097993, -.008713], [-.189583, 1.097117, .005140]],
    [10.45, [.002422, 1.053000, .470000], [.160143, 1.141249, .179988], [-.160143, 1.141249, .179988]],
    [11, [.088184, 1.048302, .489724], [.175607, 1.144162, .185508], [-.217893, 1.103338, .062619]],
    [12, [.180950, 1.040220, .523658], [.189583, 1.165912, .215412], [-.199087, 1.097993, -.008712]]
  ];
  let pose;
  const environment = fixture((sample) => { pose = sample; });
  const preview = demo(environment.api, "single-arm-band-row");
  const { controller } = preview;
  assert.equal(controller.getTimeline().duration, 12);
  assert.deepEqual(Array.from(controller.getPhases(), ({ label, start, end }) => [label, start, end]), phases);
  const distance = (a, b) => Math.hypot(...a.map((value, i) => value - b[i]));
  const renderedProps = () => pose.props.filter(({ line }) => line).map(({ line }) => line);
  const grounded = () => pose.mesh.flatMap(({ face }) => face).filter(([, y]) => Math.abs(y) < 1e-10);
  const firstContact = grounded();
  for (const sign of [-1, 1]) {
    const sole = firstContact.filter(([x]) => x * sign > .08);
    assert.ok(sole.some(([, , z]) => z < -.04) && sole.some(([, , z]) => z > .12),
      "Both shoe meshes have fixed heel and forefoot contacts");
  }
  for (const [seconds, handle, rightElbow, leftElbow] of reference) {
    controller.seek(seconds / 12);
    const initialPose = pose.joints;
    for (const camera of ["front", "side"]) {
      controller.setView(camera);
      assert.ok(Math.abs(controller.getTimeline().seconds - seconds) < 1e-10);
      assert.deepEqual(pose.joints, initialPose);
      const [[anchor, bandEnd], [barStart, barEnd], [barCenter, latch]] = renderedProps();
      assert.deepEqual(Array.from(anchor), [0, 1.046, .930]);
      assert.deepEqual(bandEnd, latch, "The single elastic strip stays connected to the same handle");
      assert.ok(Math.abs(distance(barStart, barEnd) - .088) < 1e-10);
      assert.ok(distance(barCenter, handle) < .0014, `Handle follows the GLB at ${seconds}s`);
      assert.ok(distance(pose.joints.rElbow, rightElbow) < .0014, `Right elbow at ${seconds}s`);
      assert.ok(distance(pose.joints.lElbow, leftElbow) < .0014, `Left elbow at ${seconds}s`);
      assert.deepEqual(grounded(), firstContact);
      if (camera === "front" && (seconds === 4.45 || seconds === 10.45)) {
        const [leftX, rightX] = [pose.joints.rGrip, pose.joints.lGrip].map((grip) => pose.project(grip)[0]);
        const [barX, barY] = pose.project(barCenter);
        assert.ok(leftX < barX && barX < rightX, "Both hands share the same visible crossbar");
        assert.ok(barY < pose.project([0, 1.067, .930])[1] - 8, "The Front handover is above the mount");
      }
    }
  }
  controller.setView("front");
  const sampleHandle = (seconds) => {
    controller.seek(seconds / 12);
    return renderedProps()[2][0];
  };
  for (const boundary of [6, 12]) {
    assert.ok(distance(sampleHandle(boundary - .001), sampleHandle(boundary)) < 1e-7,
      "The same handle spans the side and loop boundary without a jump");
  }
  for (const [start, end] of [[3.65, 5.57], [9.65, 11.57]]) {
    let previous = sampleHandle(start);
    for (let frame = 1; frame <= 116; frame += 1) {
      const center = sampleHandle(start + (end - start) * frame / 116);
      assert.ok(distance(previous, center) < .015, "The band stays under control between frames");
      const [barStart, barEnd] = renderedProps()[1];
      const handNearBar = (grip) => distance(grip, barStart) + distance(grip, barEnd) < .092;
      assert.ok([pose.joints.rGrip, pose.joints.lGrip].some(handNearBar), "At least one hand stays on the crossbar");
      if (Math.abs(center[0]) < .007) {
        assert.ok([pose.joints.rGrip, pose.joints.lGrip].every(handNearBar), "Both hands grasp the crossbar during the pass");
      }
      previous = center;
    }
  }
  assert.equal(environment.frames.size, 0, "Seeking and changing cameras keep the preview paused");
  controller.dispose();
});

test("the inline shoulder press brings the left palm into contact without moving the working arm", () => {
  let pose;
  const { api } = fixture((sample) => { pose = sample; });
  const { controller } = demo(api, "shoulder-internal-rotation-hold");
  const { duration } = controller.getTimeline();
  const initial = pose.joints;
  const movingJoints = ["lElbow", "lWrist", "lPalm"];
  const distance = (a, b) => Math.hypot(...a.map((value, index) => value - b[index]));
  const pad = (mesh, x) => {
    const surface = mesh.find(({ face }) => face.length === 10 && face.every((point) => Math.abs(point[0] - x) < 1e-8));
    assert.ok(surface, "The rendered palm has a flat contact surface");
    return surface.face;
  };
  for (const view of ["front", "side"]) {
    controller.setView(view);
    for (const seconds of [0, .35, .55, .75, .95, 1.15, 3.65, 6.14, 6.35, 6.55, 6.75, 6.95, 7.3]) {
      controller.seek(seconds / duration);
      const { joints, mesh, props } = pose;
      for (const key of Object.keys(initial).filter((name) => !movingJoints.includes(name))) {
        assert.deepEqual(joints[key], initial[key], key);
      }
      assert.ok(Math.abs(distance(joints.lShoulder, joints.lElbow) - .309) < 1e-8);
      assert.ok(Math.abs(distance(joints.lWrist, joints.lElbow) - .27) < 1e-8);
      const right = pad(mesh, joints.rPalm[0]);
      const left = pad(mesh, joints.lPalm[0]);
      const gap = right[0][0] - left[0][0];
      assert.ok(gap > 0, "The opposed palm surfaces never cross");
      if (seconds >= 1.15 && seconds < 6.15) {
        assert.ok(gap < .0003 && gap > .0002);
        assert.ok(right.every((point, index) => distance(point.slice(1), left[index].slice(1)) < 1e-8));
        assert.ok(Math.abs(distance(joints.lWrist, initial.lWrist) - .106212) < 1e-6);
        assert.equal(props.filter((part) => part.arrow).length, 2);
      } else {
        assert.equal(props.length, 0, "Pressure arrows appear only during contact");
        if (seconds <= .35 || seconds >= 6.95) assert.ok(gap > .09);
      }
    }
  }
  controller.dispose();
});

test("the inline shoulder blade set moves both rear seams while keeping the torso fixed", () => {
  let pose;
  const { api } = fixture((sample) => { pose = sample; });
  const preview = demo(api, "shoulder-blade-set");
  const { controller } = preview;
  const { duration } = controller.getTimeline();
  assert.equal(duration, 8);
  assert.deepEqual(Array.from(controller.getPhases(), ({ start }) => start), [0, .45, 1.35, 6.35, 7.35]);
  const seamSpan = ({ mesh }) => {
    const panels = mesh.filter(({ color }) => color === "#93bdb4");
    assert.equal(panels.length, 4);
    const xs = panels.flatMap(({ face }) => face.map(([x]) => x));
    return xs.reduce((sum, x) => sum + Math.abs(x), 0) / (xs.length / 2);
  };
  for (const [view, label, nearX, nearZ] of [
    ["extra", "Rear view", 0, -1], ["front", "Front view", 0, 1], ["side", "Side view", 1, 0]
  ]) {
    controller.setView(view);
    controller.seek(0);
    const resting = pose;
    assert.equal(preview.view, label);
    assert.ok(Math.abs(resting.cameraX - nearX) < .003);
    assert.ok(Math.abs(resting.cameraZ - nearZ) < .003);
    for (const seconds of [1.35, 3.85, 6.34]) {
      controller.seek(seconds / duration);
      for (const key of ["chest", "pelvis", "head", "rAnkle", "lAnkle"]) {
        assert.deepEqual(pose.joints[key], resting.joints[key], key);
      }
      for (const [side, sign] of [["r", -1], ["l", 1]]) {
        for (const part of ["Shoulder", "Elbow", "Wrist"]) {
          const key = side + part;
          const delta = pose.joints[key].map((n, index) => n - resting.joints[key][index]);
          assert.ok(Math.abs(delta[0] - sign * .014) < 1e-8);
          assert.ok(Math.abs(delta[1] + .005) < 1e-8);
          assert.ok(Math.abs(delta[2] + .022) < 1e-8);
        }
      }
      const closure = seamSpan(resting) - seamSpan(pose);
      assert.ok(closure > .020 && closure < .034);
    }
    controller.seek(7.5 / duration);
    assert.deepEqual(pose, resting);
  }
  controller.setView("extra");
  controller.setClip("short-curl-up");
  assert.equal(preview.view, "Side view");
  controller.setView("extra");
  assert.equal(preview.view, "Side view");
  controller.dispose();
});

test("one visible motion approaches 60 fps on a 120 Hz clock and skips static redraws", () => {
  const environment = fixture();
  const view = demo(environment.api, "hip-hinge");
  view.controller.setPlaying(true);
  environment.advance(915, 120);
  assert.equal(view.paints, 1, "setup stays unchanged");
  environment.advance(115, 120);
  assert.equal(view.phase, "Move");
  const inMotion = view.paints;
  environment.advance(1000, 120);
  assert.ok(view.paints - inMotion >= 58 && view.paints - inMotion <= 61, view.paints - inMotion);
  view.controller.dispose();
  assert.equal(environment.frames.size, 0);
});

test("adjacent active demos share a callback and stagger 30 fps draws when the display allows it", () => {
  for (const hz of [30, 60, 120]) {
    const environment = fixture();
    const first = demo(environment.api, "hip-hinge");
    const second = demo(environment.api, "floor-push-up");
    first.controller.setPlaying(true);
    second.controller.setPlaying(true);
    assert.equal(environment.frames.size, 1);
    environment.advance(1100, hz);
    assert.equal(first.phase, "Move");
    assert.equal(second.phase, "Lower");
    const before = [first.paints, second.paints];
    let combinedPaints = 0;
    for (let frame = 0; frame < Math.round(hz * .75); frame += 1) {
      const previous = [first.paints, second.paints];
      environment.step(1000 / hz);
      if (first.paints > previous[0] && second.paints > previous[1]) combinedPaints += 1;
    }
    for (const [view, initial] of [[first, before[0]], [second, before[1]]]) {
      assert.ok(view.paints - initial >= 21 && view.paints - initial <= 24, `${hz} Hz`);
    }
    if (hz > 30) assert.equal(combinedPaints, 0, `${hz} Hz`);
    else assert.ok(combinedPaints >= 21, "both demos keep pace on a 30 Hz display");
    assert.equal(environment.frames.size, 1);
    first.controller.dispose();
    assert.equal(environment.frames.size, 1);
    second.controller.dispose();
    assert.equal(environment.frames.size, 0);
  }
});

test("high rendering cost reduces paint frequency for a single demo", () => {
  const environment = fixture();
  const view = demo(environment.api, "hip-hinge");
  environment.setFrameCost(12);
  view.controller.setPlaying(true);
  environment.advance(1100, 60);
  const before = view.paints;
  environment.advance(1000, 60);
  assert.ok(view.paints - before >= 29 && view.paints - before <= 31);
});

test("switching cameras redraws the exact last shown pose during a rep", () => {
  const environment = fixture();
  const seen = [];
  environment.api.register({
    "test-motion": {
      pose(t, side) {
        seen.push([t, side]);
        return { joints: Object.fromEntries([
          "pelvis", "chest", "head", "rHip", "rKnee", "rAnkle", "rToe",
          "rShoulder", "rElbow", "rWrist", "lHip", "lKnee", "lAnkle",
          "lToe", "lShoulder", "lElbow", "lWrist"
        ].map((joint, i) => [joint, [i / 100 + t, i / 10, i / 40]])) };
      }
    }
  });
  const view = demo(environment.api, "test-motion");
  view.controller.setPlaying(true);
  environment.advance(1450, 120);
  assert.equal(view.phase, "Move");
  const previous = seen.at(-1);
  environment.step(3);
  view.controller.setView("front");
  assert.deepEqual(seen.at(-1), previous);
  assert.equal(view.view, "Front view");
  assert.equal(view.phase, "Move");
  view.controller.setView("side");
  assert.deepEqual(seen.at(-1), previous);
});

test("hidden and paused demos preserve the phase with no pending animation frame", () => {
  const environment = fixture();
  const view = demo(environment.api, "shoulder-internal-rotation-hold");
  view.controller.setPlaying(true);
  environment.advance(2250);
  assert.match(view.phase, /^Hold [45]s$/);
  const before = view.phase;
  environment.setBackground(true);
  assert.equal(environment.frames.size, 0);
  environment.step(5000);
  environment.setBackground(false);
  environment.step(17);
  assert.equal(view.phase, before);
  view.controller.setPlaying(false);
  assert.equal(environment.frames.size, 0);
  environment.step(5000);
  view.controller.setView("front");
  assert.equal(view.phase, before);
  assert.equal(view.subtitle, "Right arm stays still  ·  Left hand resists");
  view.controller.setPlaying(true);
  environment.step(16.7);
  assert.equal(view.phase, before);
  view.controller.dispose();
  view.controller.setPlaying(true);
  assert.equal(environment.frames.size, 0);
});

test("changing exercise starts its setup and a long stall does not skip the rep", () => {
  const environment = fixture();
  const view = demo(environment.api, "hip-hinge");
  view.controller.setPlaying(true);
  environment.advance(1400);
  assert.equal(view.phase, "Move");
  const before = view.controller.getTimeline().seconds;
  environment.step(600);
  assert.ok(Math.abs(view.controller.getTimeline().seconds - before - 0.25) < 1e-8);
  assert.equal(view.phase, "Move");
  view.controller.setClip("floor-push-up");
  assert.equal(view.phase, "Setup");
  environment.step(17);
  assert.equal(view.phase, "Setup");
});

test("scrubbing samples both sides and the final loop pose while stopped", () => {
  const environment = fixture();
  const positions = [];
  const view = demo(environment.api, "arms-down-dead-bug", { onProgress: (entry) => positions.push(entry.seconds) });
  const { duration } = view.controller.getTimeline();
  assert.equal(duration, 8);
  view.controller.seek(0.25);
  assert.equal(view.controller.getTimeline().seconds, duration / 4);
  assert.match(view.subtitle, /^Right side/);
  view.controller.seek(0.75);
  assert.equal(view.controller.getTimeline().seconds, duration * 0.75);
  assert.match(view.subtitle, /^Left side/);
  assert.equal(view.phase, "Hover");
  view.controller.setView("front");
  assert.equal(view.phase, "Hover");
  assert.equal(view.controller.getTimeline().seconds, duration * 0.75);
  view.controller.seek(NaN);
  assert.equal(positions.at(-1), duration * 0.75);
  view.controller.seek(1);
  assert.equal(positions.at(-1), duration);
  assert.match(view.subtitle, /^Left side/);
  assert.equal(view.phase, "Switch sides");
  assert.equal(environment.frames.size, 0);
  view.controller.setPlaying(true);
  environment.advance(150);
  assert.ok(view.controller.getTimeline().seconds < 0.15);
  assert.match(view.subtitle, /^Right side/);
  view.controller.setClip("hip-hinge");
  assert.equal(positions.at(-1), 0);
  assert.ok(view.controller.getTimeline().duration < duration);
});

test("standard preview exposes phase intervals from its real clock and identifies alternating sides", () => {
  const environment = fixture();
  const shoulder = demo(environment.api, "shoulder-internal-rotation-hold");
  const phases = shoulder.controller.getPhases();
  assert.equal(phases.map(({ label }) => label).join("|"), "Set up|Bring hands together|Hold|Release|Reset");
  const hold = phases.find(({ label }) => label === "Hold");
  assert.equal(shoulder.controller.getTimeline().duration, 7.3);
  assert.deepEqual(Array.from(phases, ({ start }) => start), [0, .35, 1.15, 6.15, 6.95]);
  assert.equal(hold.end - hold.start, 5);
  shoulder.controller.seek(hold.start / shoulder.controller.getTimeline().duration);
  assert.equal(shoulder.phase, "Hold 5s");
  const alternating = demo(environment.api, "arms-down-dead-bug");
  const alternatingPhases = alternating.controller.getPhases();
  assert.equal(alternatingPhases.length, 10);
  const [right, left] = alternatingPhases.filter(({ label }) => label.startsWith("Hover"));
  assert.equal(right.label, "Hover · Right");
  assert.equal(left.label, "Hover · Left");
  assert.ok(Math.abs(left.start - right.start - alternating.controller.getTimeline().duration / 2) < 1e-10);
});

test("changing speed preserves the visible pose and halves timeline advancement", () => {
  const environment = fixture();
  const view = demo(environment.api, "hip-hinge");
  view.controller.seek(0.3);
  const beginning = view.controller.getTimeline().seconds;
  const initialPaints = view.paints;
  view.controller.setSpeed(0.5);
  assert.equal(view.controller.getTimeline().seconds, beginning);
  assert.equal(view.paints, initialPaints);
  view.controller.setPlaying(true);
  environment.step(1000 / 60);
  environment.advance(600);
  const halfway = view.controller.getTimeline().seconds;
  assert.ok(Math.abs(halfway - beginning - 0.3) < 0.01);
  view.controller.setSpeed(1);
  assert.equal(view.controller.getTimeline().seconds, halfway);
  environment.advance(600);
  assert.ok(Math.abs(view.controller.getTimeline().seconds - halfway - 0.6) < 0.01);
});

test("the standard preview advances through slow visible callbacks and rebases after hiding", () => {
  const environment = fixture();
  const view = demo(environment.api, "hip-hinge");
  view.controller.seek(0.25);
  const initial = view.controller.getTimeline().seconds;
  view.controller.setPlaying(true);
  environment.step(0);
  environment.step(199);
  environment.step(201);
  assert.ok(Math.abs(view.controller.getTimeline().seconds - initial - 0.4) < 1e-8);
  environment.step(500);
  assert.ok(Math.abs(view.controller.getTimeline().seconds - initial - 0.65) < 1e-8);
  for (let frame = 0; frame < 3; frame += 1) environment.step(1100);
  const beforeBackground = view.controller.getTimeline().seconds;
  assert.ok(Math.abs(beforeBackground - initial - 1.4) < 1e-8);

  environment.setBackground(true);
  assert.equal(environment.frames.size, 0);
  environment.step(5000);
  environment.setBackground(false);
  environment.step(201);
  assert.equal(view.controller.getTimeline().seconds, beforeBackground);
  environment.step(201);
  assert.ok(Math.abs(view.controller.getTimeline().seconds - beforeBackground - 0.201) < 1e-8);
  view.controller.dispose();
  assert.equal(environment.frames.size, 0);
});
