"use strict";

(() => {
  const { mix, ik, register } = window.FitnessMotion;
  const ink = "#263b38";
  const contact = "#4d8270";
  const equipment = "#8ea99a";
  const band = "#c17b38";
  const rowAnchor = [0, 1.046, .930];
  const rowFixture = [
    { box: [[-.028, 0, .951], [.028, 1.079, 1.024]], color: equipment },
    { box: [[-.148, 0, .880], [.148, .029, 1.151]], color: equipment },
    { box: [[-.047, 1.025, .930], [.047, 1.067, .964]], color: contact }
  ];
  const handoffPassStart = 660;
  const handoffPassEnd = 930;
  const handoffEnd = 1920;

  function add(p, offset) {
    return p.map((value, i) => value + offset[i]);
  }

  function subtract(a, b) { return a.map((value, i) => value - b[i]); }
  function scaled(vector, amount) { return vector.map((value) => value * amount); }
  function unit(vector) { return scaled(vector, 1 / Math.hypot(...vector)); }
  function ease(t) { return t * t * t * (10 + t * (-15 + 6 * t)); }

  function centeredBody(pelvis, chest, head, hipWidth, shoulderWidth) {
    return {
      pelvis, chest, head,
      rHip: add(pelvis, [hipWidth, 0, 0]),
      lHip: add(pelvis, [-hipWidth, 0, 0]),
      rShoulder: add(chest, [shoulderWidth, 0, 0]),
      lShoulder: add(chest, [-shoulderWidth, 0, 0])
    };
  }

  function plantedLegs(joints, rightAnkle, leftAnkle, rightToe, leftToe, softKnees = 0) {
    // Both feet remain in place. The knee point stays on the hip-to-ankle path.
    for (const [prefix, ankle, toe] of [["r", rightAnkle, rightToe], ["l", leftAnkle, leftToe]]) {
      joints[prefix + "Knee"] = add(mix(ankle, joints[prefix + "Hip"], 0.51), [0, 0, softKnees]);
      joints[prefix + "Ankle"] = ankle;
      joints[prefix + "Toe"] = toe;
    }
  }

  function stance() {
    const body = centeredBody([0, 0.93, 0], [0, 1.35, 0.025], [0, 1.60, 0.028], 0.13, 0.185);
    plantedLegs(body, [0.15, 0.075, 0], [-0.15, 0.075, 0], [0.154, 0.022, 0.15], [-0.154, 0.022, 0.15], 0.03);
    return body;
  }

  function wallPush(t) {
    // Use the authored shallow lean with the feet and hands fixed.
    const up = (distance, adjustment = 0) => {
      const pitch = (.30 + 3.05 * t + adjustment) * Math.PI / 180;
      return [0, distance * Math.cos(pitch), distance * Math.sin(pitch)];
    };
    const ankle = [0, .107, 0];
    const knee = add(ankle, up(.365, 1));
    const pelvis = add(knee, up(.395, -1));
    const chest = add(pelvis, up(.54));
    const body = centeredBody(pelvis, chest, add(chest, up(.16)), .123, .176);
    const wall = .595;
    for (const [prefix, sign] of [["r", 1], ["l", -1]]) {
      const footX = sign * .123;
      const handX = sign * .230;
      const wrist = [handX, 1.328, wall - .019];
      body[prefix + "Ankle"] = add(ankle, [footX, 0, 0]);
      body[prefix + "Knee"] = add(knee, [footX, 0, 0]);
      body[prefix + "Heel"] = [footX, 0, -.081];
      body[prefix + "Toe"] = [footX, 0, .189];
      body[prefix + "Elbow"] = ik(body[prefix + "Shoulder"], wrist, .309, .270, [sign * .52, -.85, 0]);
      body[prefix + "Wrist"] = wrist;
      body[prefix + "WallPalm"] = [handX, wrist[1], wall];
    }
    return {
      joints: body,
      // An outline keeps the planted hands visible from the rear and side.
      props: [{ line: [[-.41, 0, wall], [-.41, 1.518, wall], [.41, 1.518, wall],
        [.41, 0, wall], [-.41, 0, wall]], color: equipment, width: .017 }]
    };
  }

  function floorPush(t) {
    // Match the authored push-up rig, with depth reversed and centered in the inline scene.
    const toe = [0, .031, .638];
    const footAngle = .80 - 1.15 * t;
    const ankle = add(toe, [0, .149 * Math.cos(footAngle), .149 * Math.sin(footAngle)]);
    const ankleToChest = 1.31;
    const rise = (.618 - .264 * t - ankle[1]) / ankleToChest;
    const axis = [0, rise, -Math.sqrt(1 - rise ** 2)];
    const along = (distance) => add(ankle, axis.map((component) => component * distance));
    const body = centeredBody(along(.76), along(ankleToChest), along(1.52), .093, .176);
    for (const [side, sign] of [["r", 1], ["l", -1]]) {
      const wrist = [.229 * sign, .049, -.494];
      body[side + "Wrist"] = wrist;
      body[side + "Elbow"] = ik(body[side + "Shoulder"], wrist, .309, .27, [.58 * sign, 0, .81]);
      body[side + "Palm"] = [.24 * sign, .021, -.584];
      body[side + "Knee"] = add(along(.365), [.088 * sign, 0, 0]);
      body[side + "Ankle"] = add(ankle, [.079 * sign, 0, 0]);
      body[side + "Toe"] = add(toe, [.079 * sign, 0, 0]);
    }
    return { joints: body };
  }

  function rowStance() {
    const body = centeredBody([0, .865853, -.000986], [0, 1.405818, .005140], [0, 1.645, .008], .112, .176);
    for (const [prefix, sign] of [["r", 1], ["l", -1]]) {
      const x = sign * .112;
      body[prefix + "Knee"] = [x, .471431, .020375];
      body[prefix + "Ankle"] = [x, .107, 0];
      body[prefix + "Heel"] = [x, 0, -.052];
      body[prefix + "Toe"] = [x, 0, .165];
    }
    return body;
  }

  function bandRow(t) {
    const body = rowStance();
    const props = [...rowFixture];
    for (const [prefix, sign] of [["r", 1], ["l", -1]]) {
      const arm = rowWorkingArm(body[prefix + "Shoulder"], sign, t);
      const grip = rowGrip(arm);
      body[prefix + "Shoulder"] = arm.shoulder;
      body[prefix + "Elbow"] = arm.elbow;
      body[prefix + "Wrist"] = arm.wrist;
      body[prefix + "Grip"] = grip;
      const mount = add(rowAnchor, [sign * .023, 0, 0]);
      props.push({ line: [mount, grip], color: band, width: .011 });
    }
    return { joints: body, props };
  }

  function rowWorkingArm(shoulder, sign, t) {
    // Port the existing authored pose in build_band_row.py into Standard's forward +Z coordinates.
    shoulder = add(shoulder, [0, 0, .016 * (1 - t)]);
    const angle = 39 * Math.PI / 180 * (1 - t);
    const elbow = add(shoulder, scaled(unit([sign * .044, -Math.cos(angle), Math.sin(angle)]), .309));
    const dx = -sign * .007;
    const dy = 1.064 - elbow[1];
    const wrist = add(elbow, [dx, dy, Math.sqrt(.27 ** 2 - dx ** 2 - dy ** 2)]);
    return { shoulder, elbow, wrist, fingers: unit(subtract(wrist, elbow)) };
  }

  function rowRestingArm(shoulder, sign) {
    const elbow = add(shoulder, scaled(unit([sign * .075, -1, -.045]), .309));
    const wrist = add(elbow, scaled(unit([-sign * .032, -1, .095]), .27));
    return { shoulder, elbow, wrist, fingers: unit([-sign * .032, -1, .07]) };
  }

  function rowMeetingArm(shoulder, sign) {
    const fingers = unit([-sign * .04, -.15, 1]);
    const wrist = add([sign * .036, 1.053, .470], scaled(fingers, -.063));
    const elbow = ik(shoulder, wrist, .309, .27, [sign * .42, -1, -.14]);
    return { shoulder, elbow, wrist, fingers };
  }

  function rowArmTransition(from, to, p) {
    const shoulder = mix(from.shoulder, to.shoulder, p);
    const wrist = mix(from.wrist, to.wrist, p);
    const hint = mix(subtract(from.elbow, from.shoulder), subtract(to.elbow, to.shoulder), p);
    return { shoulder, wrist, elbow: ik(shoulder, wrist, .309, .27, hint),
      fingers: unit(mix(from.fingers, to.fingers, p)) };
  }

  function rowGrip({ wrist, fingers }) {
    return add(wrist, scaled(fingers, .063));
  }

  function singleArmRow(t, side, handoff) {
    const body = rowStance();
    const lead = side === 0 ? "r" : "l";
    const other = side === 0 ? "l" : "r";
    const arms = {};
    for (const [prefix, sign] of [["r", 1], ["l", -1]]) {
      const shoulder = body[prefix + "Shoulder"];
      if (handoff === undefined) {
        arms[prefix] = prefix === lead ? rowWorkingArm(shoulder, sign, t) : rowRestingArm(shoulder, sign);
      } else {
        // Both hands take the same handle before the outgoing hand releases it.
        const ready = rowWorkingArm(shoulder, sign, 0);
        const rest = rowRestingArm(shoulder, sign);
        const meeting = rowMeetingArm(ready.shoulder, sign);
        if (handoff < handoffPassStart) {
          arms[prefix] = rowArmTransition(prefix === lead ? ready : rest, meeting, ease(handoff / handoffPassStart));
        } else if (handoff < handoffPassEnd) {
          arms[prefix] = meeting;
        } else {
          const p = ease((handoff - handoffPassEnd) / (handoffEnd - handoffPassEnd));
          arms[prefix] = rowArmTransition(meeting, prefix === lead ? rest : ready, p);
        }
      }
      const arm = arms[prefix];
      body[prefix + "Shoulder"] = arm.shoulder;
      body[prefix + "Elbow"] = arm.elbow;
      body[prefix + "Wrist"] = arm.wrist;
      body[prefix + "Grip"] = rowGrip(arm);
    }
    let handle = body[lead + "Grip"];
    let handleAxis = arms[lead].fingers;
    if (handoff >= handoffPassEnd) {
      handle = body[other + "Grip"];
      handleAxis = arms[other].fingers;
    } else if (handoff >= handoffPassStart) {
      const p = ease((handoff - handoffPassStart) / (handoffPassEnd - handoffPassStart));
      handle = mix(handle, body[other + "Grip"], p);
      handleAxis = unit(mix(handleAxis, arms[other].fingers, p));
    }
    const crossbar = scaled(unit(subtract([1, 0, 0], scaled(handleAxis, handleAxis[0]))), .044);
    const bandEnd = add(handle, scaled(handleAxis, .020));
    return { joints: body, props: [
      ...rowFixture,
      { line: [rowAnchor, bandEnd], color: band, width: .011 },
      { line: [subtract(handle, crossbar), add(handle, crossbar)], color: ink, width: .022 },
      { line: [handle, bandEnd], color: ink, width: .018 }
    ] };
  }

  function bladeSet(t) {
    const body = stance();
    const restHalfWidth = (body.rShoulder[0] - body.lShoulder[0]) / 2;
    for (const [side, sign] of [["r", 1], ["l", -1]]) {
      const shoulder = add(body[side + "Shoulder"], [-.014 * sign * t, -.005 * t, -.022 * t]);
      const elbow = add(shoulder, [.036 * sign, -.307, .006]);
      body[side + "Shoulder"] = shoulder;
      body[side + "Elbow"] = elbow;
      body[side + "Wrist"] = add(elbow, [.007 * sign, -.268, .030]);
    }
    return { joints: body, scapulae: { restHalfWidth, draw: t } };
  }

  function inwardPress(t) {
    const body = stance();
    // The working arm stays fixed while the supporting palm comes in from the left.
    body.rElbow = [0.174, 1.04, 0.038];
    body.rWrist = [0.115, 1.043, 0.307];
    body.rPalm = [0.087, 1.047, 0.352];
    const leftAtContact = [0.063, 1.043, 0.307];
    const leftReleased = add(leftAtContact, [-0.090, -0.045, -0.034]);
    body.lWrist = mix(leftReleased, leftAtContact, t);
    body.lElbow = ik(body.lShoulder, body.lWrist, .309, .27, [0, -1, -0.4]);
    // Leave the opposed inner surfaces a fraction of a millimetre apart.
    body.lPalm = add(body.lWrist, [0.02375, 0.004, 0.045]);
    const props = [];
    if (t === 1) {
      props.push(
        { arrow: [[0.238, 1.126, 0.352], [0.124, 1.126, 0.352]], color: band, width: 0.014 },
        { arrow: [[-0.066, 1.126, 0.352], [0.049, 1.126, 0.352]], color: contact, width: 0.014 }
      );
    }
    return { joints: body, props };
  }

  register({
    "shallow-wall-push-up": {
      pose: wallPush, plantedShoes: true,
      rearCamera: true, cameraSlope: { front: .94 / 3.23, side: 0 },
      moveLabel: "Lower", holdLabel: "Bottom", returnLabel: "Press",
      setupMs: 400, moveMs: 1500, holdMs: 400, returnMs: 1300, resetMs: 400
    },
    "floor-push-up": {
      pose: floorPush, orientation: "floor", prone: true, floorContacts: true, rightHandedCamera: true,
      cameraSlope: { front: 1.34 / 3.11, side: .53 / 3 },
      moveLabel: "Lower", holdLabel: "Bottom", returnLabel: "Press",
      setupMs: 400, moveMs: 1500, holdMs: 400, returnMs: 1300, resetMs: 400
    },
    "low-band-row": {
      pose: bandRow, fixedTorso: true, plantedShoes: true,
      extraView: "Three-quarter", cameraSlope: { front: 0, side: 0 },
      cameraDirections: { extra: [2.37, .35, 1.88] },
      moveLabel: "Pull", holdLabel: "End of pull",
      setupMs: 400, moveMs: 1500, holdMs: 400, returnMs: 1300, resetMs: 400
    },
    "single-arm-band-row": {
      pose: singleArmRow, alternate: true, fixedTorso: true, plantedShoes: true,
      cameraSlope: { front: .62 / 2.72, side: .25 / 3 },
      moveLabel: "Pull", holdLabel: "End of pull", setupMs: 400, moveMs: 1500, holdMs: 400,
      returnMs: 1350, returnMotionMs: 1300, resetMs: 2350, handoffMs: handoffEnd
    },
    "shoulder-blade-set": {
      pose: bladeSet, moveLabel: "Draw shoulder blades", setupMs: 450, moveMs: 900, holdMs: 5000,
      returnMs: 1000, resetMs: 650, isometric: true, upperBody: true, extraView: "Rear"
    },
    "shoulder-internal-rotation-hold": {
      pose: inwardPress, moveLabel: "Bring hands together", setupMs: 350, moveMs: 800, holdMs: 5000,
      returnMs: 800, resetMs: 350, isometric: true, upperBody: true
    }
  });
})();
