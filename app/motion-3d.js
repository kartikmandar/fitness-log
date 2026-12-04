"use strict";

(() => {
  const clips = new Map();
  const width = 640;
  const height = 410;
  const maxPoseAdvanceMs = 250;
  // Pose and mesh points use three components in these per-frame operations.
  const add = (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
  const scale = (a, n) => [a[0] * n, a[1] * n, a[2] * n];
  const dot = (a, b) => 0 + a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const cross = (a, b) => [
    a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]
  ];
  const length = (a) => Math.hypot(...a);
  const unit = (a) => scale(a, 1 / (length(a) || 1));
  const mix = (a, b, t) => a.map((n, i) => n + (b[i] - n) * t);
  const mid = (a, b) => mix(a, b, 0.5);
  const ease = (t) => t * t * t * (10 + t * (-15 + 6 * t));
  const radial = Array.from({ length: 10 }, (_, i) =>
    [Math.cos(i * Math.PI / 5), Math.sin(i * Math.PI / 5)]);
  const lowerPelvis = { drop: .07, depth: .067 };
  const frontSampleRadius = Math.max(...radial.map(([, depth]) => depth));
  const rearSampleRadius = -Math.min(...radial.map(([, depth]) => depth));
  const radialNormals = radial.map((point, i) => mid(point, radial[(i + 1) % radial.length]));
  const light = unit([0.45, 0.75, 0.65]);
  const palettes = new Map();
  const cameras = new WeakMap();
  const players = new Set();
  const page = window.document;
  let scheduledFrame = null;
  let drawPlan = null;
  let slowUntil = 0;

  function scheduleFrame() {
    if (players.size && !page?.hidden) {
      if (scheduledFrame === null) scheduledFrame = window.requestAnimationFrame(tick);
    } else {
      if (scheduledFrame !== null) window.cancelAnimationFrame(scheduledFrame);
      scheduledFrame = null;
      drawPlan = null;
      slowUntil = 0;
    }
  }

  function tick(now) {
    scheduledFrame = null;
    if (!players.size || page?.hidden) return;
    const count = players.size;
    const interval = 1000 / (count > 1 || now < slowUntil ? 30 : 60);
    if (!drawPlan || drawPlan.count !== count || drawPlan.interval !== interval) {
      drawPlan = { origin: now, count, interval };
    }
    const start = window.performance?.now();
    let phase = 0;
    let painted = false;
    for (const player of players) {
      // Share a callback while giving adjacent demos different 30 fps deadlines.
      if (player.advance(now, drawPlan, phase * interval / 2)) painted = true;
      phase = 1 - phase;
    }
    if (start !== undefined) {
      const cost = window.performance.now() - start;
      if (painted && cost > 10) slowUntil = now + 1500;
    }
    scheduleFrame();
  }

  page?.addEventListener("visibilitychange", () => {
    for (const player of players) player.resetClock();
    scheduleFrame();
  });

  function ik(start, end, upper, lower, bendVector) {
    const delta = sub(end, start);
    const direction = length(delta) > 0.0001 ? unit(delta) : [0, -1, 0];
    const distance = Math.min(upper + lower, Math.max(Math.abs(upper - lower) + 0.0001, length(delta)));
    const along = (upper * upper - lower * lower + distance * distance) / (2 * distance);
    let bend = sub(bendVector, scale(direction, dot(direction, bendVector)));
    if (length(bend) < 0.0001) {
      bend = cross(direction, Math.abs(direction[0]) < 0.9 ? [1, 0, 0] : [0, 0, 1]);
    }
    return add(start, add(scale(direction, along),
      scale(unit(bend), Math.sqrt(Math.max(0, upper * upper - along * along)))));
  }

  function paint(color, normal) {
    const tint = /^#[0-9a-f]{6}$/i.test(color) ? color : "#7f9c8d";
    if (!palettes.has(tint)) {
      const rgb = [1, 3, 5].map((i) => parseInt(tint.slice(i, i + 2), 16));
      palettes.set(tint, Array.from({ length: 17 }, (_, i) => {
        const level = 0.78 + 0.28 * i / 16;
        return `rgb(${rgb.map((value) => Math.round(value * level)).join(",")})`;
      }));
    }
    return palettes.get(tint)[Math.round(16 * Math.max(0, Math.min(1, dot(normal, light))))];
  }

  function rings(mesh, profiles, right, forward, color, deform) {
    const rest = profiles.map(([center, rx, rz, rear = rz]) =>
      radial.map(([x, z]) => add(center, add(scale(right, x * rx), scale(forward, z * (z < 0 ? rear : rz))))));
    const sections = deform ? rest.map((section) => section.map(deform)) : rest;
    for (let i = 1; i < sections.length; i += 1) {
      const previous = sections[i - 1];
      const current = sections[i];
      for (let j = 0; j < radial.length; j += 1) {
        const next = (j + 1) % radial.length;
        const direction = radialNormals[j];
        const normal = unit(add(scale(right, direction[0]), scale(forward, direction[1])));
        mesh.push({ face: [previous[j], previous[next], current[next], current[j]], color: paint(color, normal) });
      }
    }
    mesh.push({ face: sections[0], color: paint(color, [0, -1, 0]) },
      { face: sections.at(-1), color: paint(color, [0, 1, 0]) });
    return sections;
  }

  function limb(mesh, start, end, a, b, color, deform) {
    const direction = unit(sub(end, start));
    const right = unit(cross(direction, Math.abs(direction[0]) < 0.9 ? [1, 0, 0] : [0, 0, 1]));
    const forward = unit(cross(direction, right));
    rings(mesh, [[start, a, a], [end, b, b]], right, forward, color, deform);
  }

  function oval(mesh, center, right, up, forward, radii, color) {
    const [rx, ry, rz] = radii;
    const profiles = [-Math.PI / 2, -Math.PI / 4, 0, Math.PI / 4, Math.PI / 2].map((angle) =>
      [add(center, scale(up, Math.sin(angle) * ry)), Math.cos(angle) * rx, Math.cos(angle) * rz]);
    rings(mesh, profiles, right, forward, color);
  }

  function heelContactShoe(mesh, heel, toe, right, color, planted, ball) {
    const flatHeel = ball ? add(ball, [0, 0, -length(sub(ball, heel))]) : heel;
    const pitch = ball ? Math.atan2(heel[1] - ball[1], ball[2] - heel[2]) : 0;
    const sine = ball ? Math.sin(pitch) : 0;
    const cosine = ball ? Math.cos(pitch) : 1;
    const extent = sub(toe, flatHeel);
    const forward = unit(extent);
    const up = unit(cross(forward, right));
    const factor = length(extent) / .270;
    // The rear ring stays tangent to the mat as the shoe pitches on its heel.
    const heelThickness = .016 * rearSampleRadius;
    const profiles = (sections, lift = 0) => sections.map(([along, width, depth]) => [
      add(flatHeel, add(scale(forward, along * factor), scale(up, (heelThickness + lift) * factor))),
      width * factor, depth * factor
    ]);
    const shapeSole = planted || ball ? ([x, y, z]) => {
      const base = Math.max(flatHeel[1], y);
      if (!ball || z >= ball[2]) return [x, base, z];
      // Bend the rear part of the shoe about the ground-facing forefoot.
      const run = z - ball[2];
      const rise = base - ball[1];
      const blend = Math.min(1, -run / .04);
      return [x, base + blend * (rise * (cosine - 1) - run * sine),
        z + blend * (run * (cosine - 1) + rise * sine)];
    } : undefined;
    rings(mesh, profiles([[0, .034, .016], [.032, .045, .026], [.159, .052, .026],
      [.232, .049, .026], [.270, .026, .015]]), right, up, "#9baaa6", shapeSole);
    rings(mesh, profiles([[.010, .032, .019], [.037, .043, .045], [.081, .047, .061], [.137, .049, .051],
      [.186, .048, .035], [.241, .044, .024], [.268, .024, .018]], .036), right, up, color, shapeSole);
  }

  function articulatedShoe(mesh, ankle, heel, ball, toe, right, color) {
    const shoeForward = unit(sub(ball, heel));
    const shoeUp = unit(cross(shoeForward, right));
    const rear = (distance, height) => add(heel, add(scale(shoeForward, distance), scale(shoeUp, height)));
    const front = (fraction, height) => add(mix(ball, toe, fraction), [0, height, 0]);
    const floor = ([x, y, z]) => [x, Math.max(ball[1], y), z];
    const rearLength = length(sub(ball, heel));
    const sole = "#9baaa6";

    // The rear shoe rotates with the ankle about the planted ball of the foot.
    rings(mesh, [
      [rear(0, .016 * rearSampleRadius), .034, .016], [rear(.031, .021), .044, .021],
      [rear(.102, .022), .048, .022], [rear(rearLength, .019), .045, .019]
    ], right, shoeUp, sole, floor);
    rings(mesh, [
      [rear(.008, .041), .033, .023], [rear(.031, .056), .043, .037],
      [ankle, .039, .035], [rear(.113, .067), .047, .039],
      [rear(rearLength, .046), .047, .025]
    ], right, shoeUp, color, floor);

    // The front sole and its two ground contacts stay in place as the heel rises.
    rings(mesh, [[front(0, .018), .045, .023], [front(.5, .018), .043, .022],
      [front(1, .013), .026, .016]], right, [0, 1, 0], sole, floor);
    rings(mesh, [[front(-.13, .046), .046, .025], [front(.40, .044), .044, .026],
      [front(.73, .038), .040, .023], [front(1, .025), .026, .016]], right, [0, 1, 0], color, floor);
  }

  function forefootContactShoe(mesh, ankle, toe, right, color) {
    // The ankle rocks on a stationary forefoot. The dark upper follows the ankle.
    const forward = [0, 0, 1];
    const contact = [toe[0], 0, toe[2] - .013];
    rings(mesh, [
      [contact, .028, .014],
      [add(contact, [0, .009, -.012]), .042, .036],
      [add(contact, [0, .029, -.014]), .038, .034]
    ], right, forward, "#9baaa6");
    const pitch = unit(sub(ankle, toe));
    rings(mesh, [
      [add(toe, [0, -.007, -.021]), .035, .031],
      [mix(toe, ankle, .32), .041, .037],
      [mix(toe, ankle, .72), .046, .044],
      [add(ankle, scale(pitch, .03)), .032, .036]
    ], right, unit(cross(right, pitch)), color);
  }

  function floorPalm(mesh, wrist, palm, side, color) {
    const right = [1, 0, 0];
    const forward = [0, 0, 1];
    const height = ([x, , z], y) => [x, y, z];
    const center = mix(wrist, palm, .58);
    rings(mesh, [
      [height(center, 0), .034, .032],
      [height(center, .009), .039, .038],
      [height(center, .022), .035, .034],
      [height(mix(center, wrist, .4), .038), .025, .027],
      [height(wrist, .054), .021, .023]
    ], right, forward, color);
    const sign = side === "r" ? 1 : -1;
    for (const [offset, reach] of [[-.025, .016], [-.009, .021], [.008, .020], [.024, .015]]) {
      const finger = add(palm, [sign * offset, 0, -.010]);
      rings(mesh, [
        [height(finger, 0), .006, reach - .002],
        [height(finger, .008), .008, reach],
        [height(finger, .014), .006, reach - .004]
      ], right, forward, color);
    }
  }

  function wallPalm(mesh, pad, side, color) {
    const direction = side === "r" ? 1 : -1;
    const across = [1, 0, 0];
    const up = [0, 1, 0];
    const center = add(pad, [direction * .004, .033, 0]);
    const profiles = [[-.039, .017, .024], [-.023, .034, .043], [-.009, .039, .049], [0, .034, .043]];
    rings(mesh, profiles.map(([depth, width, height]) => [add(center, [0, 0, depth]), width, height]), across, up, color);
    // The finger pads and the palm touch the same vertical plane.
    for (const [offset, height, reach] of [[-.026, .102, .028], [-.009, .110, .032], [.009, .104, .028], [.026, .097, .023]]) {
      const finger = add(pad, [direction * offset, height, 0]);
      rings(mesh, [
        [add(finger, [0, 0, -.023]), .007, reach - .003],
        [add(finger, [0, 0, -.012]), .009, reach],
        [finger, .007, reach - .003]
      ], across, up, color);
    }
  }

  function counterPalm(mesh, wrist, pad, color) {
    const up = [0, 1, 0];
    const along = unit([pad[0] - wrist[0], 0, pad[2] - wrist[2]]);
    const across = cross(up, along);
    const onDeck = ([x, y, z]) => [x, Math.max(pad[1], y), z];
    const knuckles = add(pad, add(scale(along, -.024), [0, .016, 0]));
    rings(mesh, [[wrist, .022, .021], [mix(wrist, knuckles, .57), .034, .021],
      [knuckles, .035, .016]], across, up, color, onDeck);
    for (const [offset, reach] of [[-.027, .011], [-.009, .017], [.009, .015], [.025, .009]]) {
      const base = add(knuckles, scale(across, offset));
      const padCenter = add(pad, scale(across, offset));
      const tip = add(padCenter, scale(along, reach));
      rings(mesh, [[base, .0075, .009], [add(padCenter, [0, .004, 0]), .007, .007],
        [add(tip, [0, .003, 0]), .005, .006]], across, up, color, onDeck);
    }
  }

  function inwardPalm(mesh, pad, side, color) {
    const outward = side === "r" ? 1 : -1;
    // The flat inner pad marks contact. The remaining sections round out the hand.
    const profiles = [[0, .015, .022], [.006, .027, .045], [.017, .030, .049], [.028, .022, .041]]
      .map(([depth, height, length]) => [add(pad, [depth * outward, 0, 0]), height, length]);
    rings(mesh, profiles, [0, 1, 0], [0, 0, 1], color);
  }

  function scapularShirt(mesh, profiles, right, forward, color, draw) {
    const [hem, waist, shoulders, collar] = profiles;
    function between([start, rx, rz], [end, sx, sz], amount) {
      return [mix(start, end, amount), rx + (sx - rx) * amount, rz + (sz - rz) * amount];
    }

    // The deformation fades out at the spine, collar, waist and front panel.
    const fade = (value) => ease(Math.min(1, Math.max(0, value)));
    const deform = ([x, y, z]) => {
      const local = fade((Math.abs(x) - .024) / .026) * fade((-z - .030) / .031) *
        fade(Math.min((y - 1.116) / .100, (1.365 - y) / .085)) * draw;
      return [x - Math.sign(x) * .016 * local, y - .006 * local, z - .009 * local];
    };
    const rows = rings(mesh, [hem, waist, between(waist, shoulders, .42), between(waist, shoulders, .72),
      shoulders, between(shoulders, collar, .4), collar], right, forward, color, deform);
    // Draw the two contrast seams along the deformed rear faces.
    for (const [inner, outer] of [[7, 6], [8, 9]]) {
      const strip = rows.slice(3, 6).map((ring) => [.22, .40].map((fraction) =>
        add(mix(ring[inner], ring[outer], fraction), [0, 0, -.002])));
      for (let row = 1; row < strip.length; row += 1) {
        const [inside, outside] = strip[row - 1];
        mesh.push({ face: [inside, outside, strip[row][1], strip[row][0]], color: "#93bdb4" });
      }
    }
  }

  function seatedPelvisOffset(lean) {
    // The front of the lowest ring tips down as the torso leans.
    return lowerPelvis.drop * Math.cos(lean) + lowerPelvis.depth * frontSampleRadius * Math.sin(lean);
  }

  function mannequin(j, { prone, floorContacts, fixedTorso, plantedShoes, articulatedShoes }, { upperBackClearance, rollingBackProfile, coreSupport, scapulae }) {
    const mesh = [];
    const right = fixedTorso ? unit(sub(j.rHip, j.lHip)) : unit(sub(j.rShoulder, j.lShoulder));
    const up = coreSupport ? [0, 0, -1] : unit(sub(j.chest, j.pelvis));
    const forward = scale(unit(cross(right, up)), prone ? -1 : 1);
    const shoulderWidth = scapulae?.restHalfWidth ?? length(sub(j.rShoulder, j.lShoulder)) / 2;
    const pelvisWidth = length(sub(j.rHip, j.lHip)) / 2;
    const skin = "#b87957";
    const pants = "#244b58";
    const shirt = "#398166";
    const shoes = "#1f363b";

    function backProfile(center, rx, rz, clearance) {
      if (upperBackClearance === undefined) return [center, rx, rz];
      // Fit the rear of the garment to the mat without lowering any joints.
      const rear = (center[1] - clearance) / (forward[1] * rearSampleRadius);
      return [center, rx, rz, rear];
    }

    rings(mesh, [
      backProfile(add(j.pelvis, scale(up, -lowerPelvis.drop)), pelvisWidth * 0.87, lowerPelvis.depth, 0.024),
      backProfile(j.pelvis, pelvisWidth * 1.21, 0.102, 0),
      backProfile(add(j.pelvis, scale(up, 0.11)), pelvisWidth * 1.1, 0.086, 0)
    ], right, forward, pants);
    const torso = [
      backProfile(mix(j.pelvis, j.chest, 0.09), pelvisWidth * 1.11, 0.088, 0),
      backProfile(mix(j.pelvis, j.chest, 0.35), shoulderWidth * 0.73, 0.094, 0),
      backProfile(mix(j.pelvis, j.chest, 0.81), shoulderWidth * 0.99, 0.111, upperBackClearance),
      backProfile(add(j.chest, scale(up, 0.036)), shoulderWidth * 0.82, 0.084, upperBackClearance)
    ];
    if (coreSupport) {
      const ringsOnMat = coreSupport.backRings.map(([center, width, depth, rear]) => [center, width, depth, rear / rearSampleRadius]);
      rings(mesh, ringsOnMat, right, forward, shirt);
    } else if (rollingBackProfile) {
      // Compensate for the sampled rear radius so the contour used to solve
      // mat contact also describes the actual rendered shirt surface.
      const supportedRings = rollingBackProfile.map(([axial, width, depth]) =>
        [add(j.pelvis, scale(up, axial)), width, depth, depth / rearSampleRadius]);
      rings(mesh, supportedRings, right, forward, shirt);
    } else if (scapulae) scapularShirt(mesh, torso, right, forward, shirt, scapulae.draw);
    else rings(mesh, torso, right, forward, shirt);
    const headDepth = .080;
    const head = coreSupport ? add(j.head, [0, headDepth * rearSampleRadius - coreSupport.headRestY, 0])
      : rollingBackProfile ? [j.head[0], headDepth * rearSampleRadius, j.head[2]] : j.head;
    const headUp = coreSupport?.headAxis ?? (rollingBackProfile ? [0, 0, -1] : unit(sub(head, j.chest)));
    const face = scale(unit(cross(right, headUp)), prone ? -1 : 1);
    limb(mesh, j.chest, head, 0.049, 0.043, skin);
    oval(mesh, head, right, headUp, face, [0.077, 0.101, headDepth], skin);
    oval(mesh, add(head, scale(headUp, 0.057)), right, headUp, face, [0.077, 0.050, 0.079], "#263c35");
    oval(mesh, add(head, scale(face, 0.077)), right, headUp, face, [0.024, 0.021, 0.025], skin);

    for (const side of ["r", "l"]) {
      const hip = j[side + "Hip"];
      const knee = j[side + "Knee"];
      const ankle = j[side + "Ankle"];
      const toe = j[side + "Toe"];
      const shoulder = j[side + "Shoulder"];
      const elbow = j[side + "Elbow"];
      const wrist = j[side + "Wrist"];
      const legColor = side === "r" ? pants : "#477183";
      const palm = j[side + "Palm"];
      const inwardContact = palm && !floorContacts;
      const sleeve = side === "r" ? (inwardContact ? "#b56758" : shirt) : (inwardContact ? "#407e94" : "#64a888");
      limb(mesh, hip, knee, 0.072, 0.048, legColor);
      oval(mesh, knee, right, up, forward, [0.048, 0.046, 0.047], legColor);
      limb(mesh, knee, ankle, 0.045, 0.032, legColor);
      const heel = j[side + "Heel"];
      const ball = j[side + "Ball"];
      if (articulatedShoes) articulatedShoe(mesh, ankle, heel, ball, toe, right, shoes);
      else if (heel) heelContactShoe(mesh, heel, toe, right, shoes, plantedShoes, ball);
      else if (floorContacts) forefootContactShoe(mesh, ankle, toe, right, shoes);
      else {
        const shoeForward = unit(sub(toe, ankle));
        const shoeUp = unit(cross(shoeForward, right));
        oval(mesh, mid(ankle, toe), right, shoeUp, shoeForward,
          [0.048, 0.036, length(sub(toe, ankle)) / 2 + 0.035], shoes);
      }
      const sleeveEnd = mix(shoulder, elbow, 0.34);
      oval(mesh, shoulder, right, up, forward, [0.059, 0.055, 0.054], sleeve);
      limb(mesh, shoulder, sleeveEnd, 0.057, 0.048, sleeve);
      limb(mesh, sleeveEnd, elbow, 0.046, 0.033, skin);
      oval(mesh, elbow, right, up, forward, [0.034, 0.035, 0.033], skin);
      const aboveMat = coreSupport ? ([x, y, z]) => [x, Math.max(0, y), z] : undefined;
      limb(mesh, elbow, wrist, 0.034, 0.023, skin, aboveMat);
      if (floorContacts) floorPalm(mesh, wrist, palm, side, skin);
      else if (palm) inwardPalm(mesh, palm, side, skin);
      else if (j[side + "WallPalm"]) wallPalm(mesh, j[side + "WallPalm"], side, skin);
      else if (j[side + "CounterPalm"]) counterPalm(mesh, wrist, j[side + "CounterPalm"], skin);
      else if (j[side + "Grip"]) {
        const grip = j[side + "Grip"];
        limb(mesh, wrist, grip, .023, .030, skin);
        oval(mesh, grip, right, up, forward, [.031, .031, .028], skin);
      } else if (rollingBackProfile || coreSupport) {
        const handDepth = .028;
        const hand = j[side + "Hand"];
        const center = coreSupport ? add(hand, [0, handDepth * (rearSampleRadius - 1), 0]) : hand;
        // Overlap the forearm cuff and palm while the back of the hand stays above the mat.
        limb(mesh, mix(wrist, elbow, .035), center, .021, .023, skin, aboveMat);
        oval(mesh, center, right, [0, 0, 1], [0, 1, 0], [.029, .054, handDepth], skin);
      } else oval(mesh, j[side + "Hand"] ?? wrist, right, up, forward, [0.031, 0.044, 0.027], skin);
    }
    return mesh;
  }

  function propMesh(mesh, prop) {
    if (prop.box) {
      const [[a, b, c], [d, e, f]] = prop.box;
      const vertices = [[a,b,c],[d,b,c],[d,e,c],[a,e,c],[a,b,f],[d,b,f],[d,e,f],[a,e,f]];
      for (const [ids, normal] of [
        [[0,1,2,3], [0,0,-1]], [[4,7,6,5], [0,0,1]], [[0,3,7,4], [-1,0,0]],
        [[1,5,6,2], [1,0,0]], [[0,4,5,1], [0,-1,0]], [[3,2,6,7], [0,1,0]]
      ]) mesh.push({ face: ids.map((i) => vertices[i]), color: paint(prop.color, normal) });
    } else if (prop.roll) {
      const { center: [x, y, z], halfWidth, radiusY, radiusZ, color } = prop.roll;
      const profiles = [[-1, .9], [-.91, 1], [.91, 1], [1, .9]].map(([offset, shape]) =>
        [[x + offset * halfWidth, y, z], radiusY * shape, radiusZ * shape / rearSampleRadius]);
      rings(mesh, profiles, [0, 1, 0], [0, 0, 1], color);
    } else if (prop.line) {
      for (let i = 1; i < prop.line.length; i += 1) {
        mesh.push({ stroke: [prop.line[i - 1], prop.line[i]], color: prop.color, width: prop.width });
      }
    }
  }

  function cameraAxes(clip, view) {
    if (view === "front" && clip.overheadCamera) return { look: [0, 1, 0], right: [0, 0, -1], up: [-1, 0, 0] };
    const floor = clip.orientation === "floor";
    const side = view === "side";
    const rear = view === "extra" || (view === "front" && clip.rearCamera);
    const slopes = floor ? { front: .83, side: .15 } : { front: .07, side: .04 };
    const slope = clip.cameraSlope?.[view] ?? (side ? slopes.side : slopes.front);
    const look = unit(clip.cameraDirections?.[view] ?? (side ? [1, slope, 0] : [0, slope, rear ? -1 : 1]));
    const worldUp = [0, 1, 0];
    const right = unit(clip.rightHandedCamera ? cross(worldUp, look) : cross(look, worldUp));
    const up = unit(sub(worldUp, scale(look, look[1])));
    return { look, right, up };
  }

  function cameraPoses(clip) {
    if (clip.poseAt) return clip.phases.map(({ start }) => clip.poseAt(start));
    const steps = [0, 0.25, 0.5, 0.75, 1];
    const poses = [];
    for (let side = 0; side < (clip.alternate ? 2 : 1); side += 1) {
      poses.push(...steps.map((t) => clip.pose(t, side)));
      if (clip.handoffMs) poses.push(...steps.map((t) => clip.pose(0, side, t * clip.handoffMs)));
    }
    return poses;
  }

  function camera(clip, view) {
    if (!cameras.has(clip)) cameras.set(clip, new Map());
    const views = cameras.get(clip);
    if (views.has(view)) return views.get(view);
    const axes = cameraAxes(clip, view);
    const points = [];
    const upperBodyJoints = ["head", "lShoulder", "rShoulder", "lElbow", "rElbow", "lWrist", "rWrist", "pelvis"];
    for (const model of cameraPoses(clip)) {
      const subjects = clip.upperBody ? upperBodyJoints.map((name) => model.joints[name]) : Object.values(model.joints);
      points.push(...subjects);
      for (const prop of model.props ?? []) {
        const roll = prop.roll;
        const radius = roll && [roll.halfWidth, roll.radiusY, roll.radiusZ];
        const bounds = prop.box ?? (roll && [sub(roll.center, radius), add(roll.center, radius)]);
        if (bounds) {
          const [[x0,y0,z0],[x1,y1,z1]] = bounds;
          for (const x of [x0,x1]) for (const y of [y0,y1]) for (const z of [z0,z1]) points.push([x,y,z]);
        } else {
          points.push(...(prop.line ?? prop.arrow ?? []));
        }
      }
    }
    const xs = points.map((p) => dot(p, axes.right));
    const ys = points.map((p) => dot(p, axes.up));
    const lowX = Math.min(...xs);
    const highX = Math.max(...xs);
    const lowY = Math.min(...ys);
    const highY = Math.max(...ys);
    const zoom = Math.min(620 / (highX - lowX + 0.38), 334 / (highY - lowY + 0.30), 385);
    const x0 = (lowX + highX) / 2;
    const y0 = (lowY + highY) / 2;
    const project = (p) => [320 + (dot(p, axes.right) - x0) * zoom, 204 - (dot(p, axes.up) - y0) * zoom];
    const grid = [];
    for (let n = -4; n <= 4; n += 1) {
      const offset = n * 0.25;
      grid.push([[-1.6, 0, offset], [1.6, 0, offset]].map(project));
      grid.push([[offset, 0, -1.65], [offset, 0, 1.65]].map(project));
    }
    const optics = {
      zoom,
      depth: (p) => dot(p, axes.look),
      project,
      grid
    };
    views.set(view, optics);
    return optics;
  }

  function timingFor(clip) {
    if (clip.phases) return { phases: clip.phases, duration: clip.phases.at(-1).end * 1000 };
    const setup = clip.setupMs ?? 950;
    const effort = clip.moveMs ?? 1550;
    const effortLabel = clip.moveLabel ?? (clip.isometric ? "Build pressure" : "Move");
    const hold = clip.holdMs ?? 400;
    const release = clip.returnMs ?? 1650;
    const releaseLabel = clip.returnLabel ?? (clip.isometric ? "Release" : "Return");
    const reset = clip.resetMs ?? 620;
    const rep = setup + effort + hold + release + reset;
    return { setup, effort, effortLabel, hold, release, releaseLabel, rep, duration: rep * (clip.alternate ? 2 : 1) };
  }

  const handoffLabel = (side) => side === 0 ? "Switch to left" : "Switch to right";

  function phasesFor(clip, { setup, effort, effortLabel, hold, release, releaseLabel, rep, phases }) {
    if (phases) return phases.map((phase) => ({ ...phase }));
    const parts = [
      ["Set up", setup],
      [effortLabel, effort],
      [clip.holdLabel ?? "Hold", hold],
      [releaseLabel, release],
      ["Reset", rep - setup - effort - hold - release]
    ];
    const sides = clip.alternate ? ["Right", "Left"] : [null];
    return sides.flatMap((side, index) => {
      let time = index * rep;
      return parts.map(([label, length]) => {
        const start = time / 1000;
        time += length;
        const name = clip.handoffMs && label === "Reset" ? handoffLabel(index)
          : side ? `${label} · ${side}` : label;
        return { label: name, start, end: time / 1000 };
      }).filter(({ start, end }) => end > start);
    });
  }

  function sample(clip, { setup, effort, effortLabel, hold, release, releaseLabel, rep, phases }, elapsed) {
    if (phases) {
      const seconds = elapsed / 1000;
      const phase = phases.find(({ end }) => seconds < end) ?? phases.at(-1);
      return { seconds, stage: phase.label };
    }
    const side = clip.alternate ? Math.floor(elapsed / rep) % 2 : 0;
    let time = elapsed % rep;
    if (time < setup) return { t: 0, side, stage: "Setup" };
    time -= setup;
    if (time < effort) return { t: ease(time / effort), side, stage: effortLabel };
    time -= effort;
    if (time < hold) {
      return { t: 1, side, stage: clip.holdLabel ?? (hold >= 1000 ? `Hold ${Math.ceil((hold - time) / 1000)}s` : "Control") };
    }
    time -= hold;
    if (time < release) {
      const moveMs = clip.returnMotionMs ?? release;
      return { t: ease(Math.max(0, 1 - time / moveMs)), side, stage: releaseLabel };
    }
    if (clip.handoffMs) {
      return { t: 0, side, stage: handoffLabel(side), handoff: Math.min(time - release, clip.handoffMs) };
    }
    return { t: 0, side, stage: clip.alternate ? "Switch sides" : "Reset" };
  }

  const landmarks = {
    "chair-sit-to-stand": ["rKnee", "lKnee", "pelvis"],
    "double-leg-calf-raise": ["rKnee", "lKnee", "rAnkle", "lAnkle"],
    "hip-hinge": ["pelvis", "rKnee", "lKnee"],
    "kickstand-hip-hinge": ["pelvis", "rKnee", "lKnee"],
    "supported-hip-abduction": ["rHip", "lHip"],
    "supported-hip-abduction-band": ["rHip", "lHip", "rKnee", "lKnee"],
    "glute-bridge": ["pelvis", "rKnee", "lKnee"],
    "glute-bridge-band": ["pelvis", "rKnee", "lKnee"],
    "supine-march": ["pelvis", "rKnee", "lKnee"],
    "supine-heel-slide": ["pelvis", "rAnkle", "lAnkle"],
    "arms-down-dead-bug": ["pelvis", "rKnee", "lKnee"],
    "short-curl-up": ["chest", "pelvis"],
    "knee-warmup-slide": ["rKnee", "rAnkle"],
    "quad-set": ["rKnee", "rAnkle"],
    "shallow-wall-push-up": ["rShoulder", "lShoulder", "rElbow", "lElbow"],
    "floor-push-up": ["rShoulder", "lShoulder", "rElbow", "lElbow", "pelvis"],
    "low-band-row": ["rElbow", "lElbow"],
    "single-arm-band-row": ["rElbow", "lElbow"],
    "shoulder-blade-set": ["rShoulder", "lShoulder"],
    "shoulder-internal-rotation-hold": ["rElbow", "rWrist"]
  };

  function path(context, points) {
    context.beginPath();
    points.forEach(([x, y], i) => {
      if (i === 0) context.moveTo(x, y);
      else context.lineTo(x, y);
    });
  }

  function stroke(context, points, color, size) {
    path(context, points);
    context.strokeStyle = color;
    context.lineWidth = size;
    context.lineCap = "round";
    context.stroke();
  }

  function draw(context, clip, id, view, optics, state) {
    const { t, side, stage, handoff, seconds } = state;
    const pose = clip.poseAt ? clip.poseAt(seconds) : clip.pose(t, side, handoff);
    const { joints, props = [], upperBackClearance, rollingBackProfile, coreSupport, scapulae } = pose;
    const project = optics.project;
    context.fillStyle = "#f4f8f3";
    context.fillRect(0, 0, width, height);
    context.save();
    context.beginPath();
    context.rect(0, 39, width, 326);
    context.clip();
    for (const line of optics.grid) stroke(context, line, "#d8e6dc", 0.8);
    const mesh = mannequin(joints, clip, { upperBackClearance, rollingBackProfile, coreSupport, scapulae });
    props.forEach((prop) => propMesh(mesh, prop));
    const depth = ({ face, stroke: line }) => {
      const vertices = face ?? line;
      return vertices.reduce((sum, p) => sum + optics.depth(p), 0) / vertices.length;
    };
    const ordered = mesh.map((part) => ({ part, z: depth(part) })).sort((a, b) => a.z - b.z);
    for (const { part } of ordered) {
      if (part.stroke) {
        stroke(context, part.stroke.map(project), part.color ?? "#b95725", Math.max(2, (part.width ?? 0.013) * optics.zoom));
      } else {
        path(context, part.face.map(project));
        context.closePath();
        context.fillStyle = part.color;
        context.fill();
      }
    }
    for (const name of landmarks[id] ?? []) {
      const [x, y] = project(joints[name]);
      context.beginPath();
      context.arc(x, y, 4.1, 0, 2 * Math.PI);
      context.fillStyle = "#ffca82";
      context.strokeStyle = "#6b4a32";
      context.lineWidth = 0.9;
      context.fill();
      context.stroke();
    }
    for (const { arrow, width: pen, color } of props) {
      if (!arrow) continue;
      const [start, end] = arrow.map(project);
      const angle = Math.atan2(end[1] - start[1], end[0] - start[0]);
      if (Math.hypot(end[0] - start[0], end[1] - start[1]) < 8) continue;
      const points = [-0.5, 0.5].map((spread) =>
        [end[0] - 8 * Math.cos(angle + spread), end[1] - 8 * Math.sin(angle + spread)]);
      stroke(context, [start, end], color ?? "#aa622c", Math.max(2, (pen ?? 0.01) * optics.zoom));
      stroke(context, [points[0], end, points[1]], color ?? "#aa622c", 2);
    }
    context.restore();

    context.fillStyle = "#1d4d3e";
    context.font = "700 20px system-ui, sans-serif";
    context.textAlign = "left";
    const frontLabel = clip.rearCamera ? "Rear view" : clip.overheadCamera ? "Overhead view"
      : clip.orientation === "floor" ? "Front · foot-end" : "Front view";
    const viewLabel = view === "side" ? "Side view" : view === "extra" ? `${clip.extraView} view` : frontLabel;
    context.fillText(viewLabel, 20, 29);
    context.textAlign = "right";
    context.fillText(stage, 620, 29);
    context.fillStyle = "#49685b";
    context.font = "600 16px system-ui, sans-serif";
    context.textAlign = "left";
    if (id === "shoulder-internal-rotation-hold") {
      context.fillText("Right arm stays still  ·  Left hand resists", 20, 392);
      return;
    }
    const attention = clip.alternate ? (side === 0 ? "Right side" : "Left side") : "Form";
    context.fillText(clip.phases ? "Joint markers" : `${attention}  ·  Joint markers`, 20, 392);
  }

  function mount(canvas, id, { onProgress } = {}) {
    if (!clips.has(id)) return null;
    const context = canvas.getContext("2d", { alpha: false });
    if (!context) return null;
    const density = Math.min(window.devicePixelRatio || 1, 1.5);
    canvas.width = width * density;
    canvas.height = height * density;
    context.scale(density, density);
    let clip = clips.get(id);
    let timing = timingFor(clip);
    let view = "side";
    let optics = camera(clip, view);
    let elapsed = 0;
    let displayedTime = 0;
    let speed = 1;
    let playing = false;
    let previous;
    let displayed;
    let lastPlan;
    let lastOffset;
    let nextDraw;
    let disposed = false;

    function getTimeline() {
      return { duration: timing.duration / 1000, seconds: displayedTime / 1000 };
    }

    function render(force = false) {
      // The exact end of the slider shows the last pose before the loop wraps.
      const state = sample(clip, timing, Math.min(elapsed + Number.EPSILON * timing.duration, timing.duration - 0.001));
      if (force || !displayed || displayed.t !== state.t || displayed.side !== state.side || displayed.stage !== state.stage ||
          displayed.handoff !== state.handoff || displayed.seconds !== state.seconds) {
        draw(context, clip, id, view, optics, state);
        displayed = state;
      }
      displayedTime = elapsed;
      if (onProgress) onProgress(getTimeline());
    }

    const player = {
      advance(now, plan, offset) {
        if (previous !== undefined) {
          const gap = now - previous;
          elapsed = (elapsed + Math.min(gap, maxPoseAdvanceMs) * speed) % timing.duration;
        }
        previous = now;
        const { origin, interval } = plan;
        if (lastPlan !== plan || lastOffset !== offset) {
          lastPlan = plan;
          lastOffset = offset;
          const anchor = origin + offset;
          nextDraw = anchor + interval * Math.max(0, Math.floor((now + 0.5 - anchor) / interval));
        }
        const late = now + 0.5 - nextDraw;
        if (late < 0) return false;
        nextDraw += interval * (1 + Math.floor(late / interval));
        render();
        return true;
      },
      resetClock() {
        previous = undefined;
        lastPlan = undefined;
      }
    };

    function setPlaying(next) {
      if (disposed || next === playing) return;
      playing = next;
      player.resetClock();
      if (playing) players.add(player);
      else players.delete(player);
      scheduleFrame();
    }

    render();
    return {
      setClip(next) {
        if (disposed || next === id || !clips.has(next)) return;
        id = next;
        clip = clips.get(id);
        if (view === "extra" && !clip.extraView) view = "side";
        timing = timingFor(clip);
        optics = camera(clip, view);
        elapsed = 0;
        player.resetClock();
        render(true);
      },
      setView(next) {
        if (disposed || view === next || !(next === "front" || next === "side" || (next === "extra" && clip.extraView))) return;
        view = next;
        optics = camera(clip, view);
        draw(context, clip, id, view, optics, displayed);
      },
      setPlaying,
      setSpeed(next) { speed = next === 0.5 ? 0.5 : 1; },
      getTimeline,
      getPhases() { return phasesFor(clip, timing); },
      seek(fraction) {
        if (disposed || !Number.isFinite(fraction)) return;
        elapsed = Math.max(0, Math.min(1, fraction)) * timing.duration;
        player.resetClock();
        render();
      },
      dispose() {
        setPlaying(false);
        disposed = true;
      }
    };
  }

  window.FitnessMotion = {
    mix, ik, mount, ease, seatedPelvisOffset,
    register(definitions) {
      for (const [id, definition] of Object.entries(definitions)) clips.set(id, definition);
    }
  };
})();
