"use strict";

(() => {
  const { ik, mix, ease, seatedPelvisOffset, register } = window.FitnessMotion;
  const LEFT = -1;
  const RIGHT = 1;
  const STANDING_LEG = { hipHalf: .108, thigh: .42, shin: .405 };
  const AUTHORED_HINGE_LEG = { hipHalf: .100, thigh: .395, shin: .365 };
  const ANKLE_HEIGHT = .076;
  const BENT_FORWARD = [0, 0, 1];
  const SUPPORT_COLOR = "#a6b7a7";
  const BAND_COLOR = "#b95725";
  const CHAIR_SEAT_HEIGHT = .454;
  const CHAIR_TRANSFER = .19;
  const KICKSTAND_STEP_MS = 770;
  const KICKSTAND_STEP_BACK_AT = KICKSTAND_STEP_MS + 530;
  const KICKSTAND_SWITCH_MS = KICKSTAND_STEP_BACK_AT + KICKSTAND_STEP_MS;
  const KICKSTAND_FRONT = { depth: .043, tilt: 0, lift: 0 };
  const KICKSTAND_REAR = { depth: -.224, tilt: 28, lift: 0 };

  const offset = ([x, y, z], dx = 0, dy = 0, dz = 0) => [x + dx, y + dy, z + dz];
  const lerp = (a, b, t) => a + (b - a) * t;
  const radians = (degrees) => degrees * Math.PI / 180;
  const smooth = (t) => t * t * (3 - 2 * t);

  function lowerBody(joints, right, left, leg = STANDING_LEG) {
    for (const [prefix, direction, { ankle, toe, heel, ball }] of [
      ["r", RIGHT, right],
      ["l", LEFT, left]
    ]) {
      const hip = offset(joints.pelvis, direction * leg.hipHalf);
      joints[prefix + "Hip"] = hip;
      joints[prefix + "Knee"] = ik(hip, ankle, leg.thigh, leg.shin, BENT_FORWARD);
      joints[prefix + "Ankle"] = ankle;
      joints[prefix + "Toe"] = toe;
      if (heel) joints[prefix + "Heel"] = heel;
      if (ball) joints[prefix + "Ball"] = ball;
    }
  }

  function upperBody(joints, lean, chair) {
    const { pelvis } = joints;
    const chest = offset(pelvis, 0, .51 * Math.cos(lean), .51 * Math.sin(lean));
    joints.chest = chest;
    joints.head = offset(chest, 0, .237 * Math.cos(lean), .237 * Math.sin(lean) + .012);
    for (const [prefix, direction] of [["r", RIGHT], ["l", LEFT]]) {
      const shoulder = offset(chest, direction * .19);
      const elbow = offset(shoulder, direction * .018, chair ? -.25 : -.28, chair ? .118 : .032);
      joints[prefix + "Shoulder"] = shoulder;
      joints[prefix + "Elbow"] = elbow;
      joints[prefix + "Wrist"] = offset(elbow, direction * -.005,
        chair ? -.195 : -.258, chair ? .173 : .027);
    }
  }

  function figure(pelvis, feet, options = {}) {
    const joints = { pelvis };
    lowerBody(joints, ...feet, options.leg);
    upperBody(joints, options.lean ?? 0, options.chair);
    return { joints, props: options.props ?? [] };
  }

  const chair = [
    { box: [[-.28, .414, -.72], [.28, CHAIR_SEAT_HEIGHT, -.27]], color: SUPPORT_COLOR },
    { box: [[-.28, CHAIR_SEAT_HEIGHT, -.76], [.28, .87, -.708]], color: SUPPORT_COLOR },
    ...[-.25, .2].flatMap((x) => [-.7, -.34].map((z) =>
      ({ box: [[x, 0, z], [x + .05, .414, z + .05]], color: SUPPORT_COLOR })))
  ];

  const chairFeet = [RIGHT, LEFT].map((side) => {
    const x = side * .123;
    return { ankle: [x, ANKLE_HEIGHT, 0], heel: [x, 0, -.116], toe: [x, 0, .154] };
  });

  function chairRise(t) {
    // Transfer over the planted feet before standing. The same path seats the hips on return.
    const transfer = smooth(Math.min(1, t / CHAIR_TRANSFER));
    const rise = smooth(Math.max(0, (t - CHAIR_TRANSFER) / (1 - CHAIR_TRANSFER)));
    const lean = radians(lerp(lerp(7, 38, transfer), 1.1, rise));
    const seatedHeight = CHAIR_SEAT_HEIGHT + seatedPelvisOffset(lean);
    const forward = 1 - (1 - rise) ** 2.1;
    const pelvis = [0, lerp(seatedHeight, .899, rise), lerp(-.328, .018, forward)];
    return figure(pelvis, chairFeet, { lean, chair: true, props: chair });
  }

  function calfRaise(t) {
    const pitch = radians(33 * t);
    const sine = Math.sin(pitch);
    const cosine = Math.cos(pitch);
    const ball = [0, 0, .113];
    const ankle = offset(ball, 0, .113 * sine + .107 * cosine, -.113 * cosine + .107 * sine);
    const knee = alongPitch(ankle, .365, 4.5);
    const pelvis = alongPitch(knee, .395, -1);
    const chest = alongPitch(pelvis, .54, .75);
    const joints = { pelvis, chest, head: alongPitch(chest, .160, .75) };
    // The rear shoe rotates around the ball. The separate forefoot stays flat.
    const heel = offset(ball, 0, .162 * sine, -.162 * cosine);
    const toe = offset(ball, 0, 0, .076);
    for (const [prefix, sign] of [["r", RIGHT], ["l", LEFT]]) {
      const x = sign * .100;
      joints[prefix + "Hip"] = offset(pelvis, x);
      joints[prefix + "Knee"] = offset(knee, x);
      joints[prefix + "Ankle"] = offset(ankle, x);
      joints[prefix + "Heel"] = offset(heel, x);
      joints[prefix + "Ball"] = offset(ball, x);
      joints[prefix + "Toe"] = offset(toe, x);
    }
    const rShoulder = offset(chest, .176);
    const lShoulder = offset(chest, -.176);
    const rElbow = alongDirection(rShoulder, .309, [.076, -1, -.064]);
    const lWrist = [-.314, 1.024, .197];
    Object.assign(joints, {
      rShoulder, lShoulder, rElbow, lWrist,
      rWrist: alongDirection(rElbow, .270, [-.037, -1, .106]),
      lElbow: ik(lShoulder, lWrist, .309, .270, [-.58, 0, -.81]),
      lCounterPalm: [-.389, 1, .280]
    });
    return { joints, props: liftCounter };
  }

  const hingeFeet = [RIGHT, LEFT].map((side) => {
    const x = side * AUTHORED_HINGE_LEG.hipHalf;
    return { ankle: [x, .107, 0], heel: [x, 0, -.081], ball: [x, 0, .151], toe: [x, 0, .189] };
  });

  function alongPitch(origin, length, pitch) {
    const angle = radians(pitch);
    return offset(origin, 0, length * Math.cos(angle), length * Math.sin(angle));
  }

  function alongDirection(origin, length, [x, y, z]) {
    const scale = length / Math.hypot(x, y, z);
    return offset(origin, x * scale, y * scale, z * scale);
  }

  function hinge(t) {
    // The Detailed hinge keeps the shins nearly still and rotates the thighs
    // and trunk around the planted stance. Keep that path on the Standard clock.
    const knee = alongPitch([0, .107, 0], AUTHORED_HINGE_LEG.shin, 3 + .5 * t);
    const pelvis = alongPitch(knee, AUTHORED_HINGE_LEG.thigh, -3.5 - 23 * t);
    const torsoPitch = 2 + 44 * t;
    const chest = alongPitch(pelvis, .54, torsoPitch);
    const joints = { pelvis, chest, head: alongPitch(chest, .252, torsoPitch) };
    lowerBody(joints, ...hingeFeet, AUTHORED_HINGE_LEG);
    for (const [prefix, sign] of [["r", RIGHT], ["l", LEFT]]) {
      const shoulder = offset(chest, sign * .176);
      const elbow = alongDirection(shoulder, .309, [sign * .092, -1, -.19 + .18 * t]);
      joints[prefix + "Shoulder"] = shoulder;
      joints[prefix + "Elbow"] = elbow;
      joints[prefix + "Wrist"] = alongDirection(elbow, .270, [-sign * .07, -1, .19 - .06 * t]);
    }
    return { joints };
  }

  function kickstandFoot(side, { depth, tilt, lift }) {
    const pitch = radians(tilt);
    const sine = Math.sin(pitch);
    const cosine = Math.cos(pitch);
    const ball = [side * .123, lift, depth + .113];
    return {
      ball,
      toe: offset(ball, 0, 0, .111),
      heel: offset(ball, 0, .159 * sine, -.159 * cosine),
      ankle: offset(ball, 0, .113 * sine + .107 * cosine, -.113 * cosine + .107 * sine)
    };
  }

  function kickstandStance(handoff) {
    const front = KICKSTAND_FRONT;
    const rear = KICKSTAND_REAR;
    const bias = .048;
    if (handoff === undefined) return { lead: front, trail: rear, bias, dip: 0 };
    if (handoff >= KICKSTAND_SWITCH_MS) return { lead: rear, trail: front, bias: -bias, dip: 0 };
    const dip = .015 * Math.sin(Math.PI * handoff / KICKSTAND_SWITCH_MS) ** 2;

    function step(from, to, elapsed) {
      const progress = ease(elapsed / KICKSTAND_STEP_MS);
      return {
        depth: lerp(from.depth, to.depth, progress),
        tilt: lerp(from.tilt, to.tilt, progress),
        lift: .060 * Math.sin(Math.PI * progress)
      };
    }

    // Bring the rear foot forward, shift over it, then step the old lead back.
    if (handoff < KICKSTAND_STEP_MS) {
      const trail = step(rear, front, handoff);
      return { lead: front, trail, bias: bias + .65 * trail.lift, dip };
    }
    if (handoff < KICKSTAND_STEP_BACK_AT) {
      const progress = ease((handoff - KICKSTAND_STEP_MS) / (KICKSTAND_STEP_BACK_AT - KICKSTAND_STEP_MS));
      return { lead: front, trail: front, bias: lerp(bias, -bias, progress), dip };
    }
    const lead = step(front, rear, handoff - KICKSTAND_STEP_BACK_AT);
    return { lead, trail: front, bias: -bias - .65 * lead.lift, dip };
  }

  function kickstand(t, side, handoff) {
    const direction = side === 0 ? RIGHT : LEFT;
    const { lead, trail, bias, dip } = kickstandStance(handoff);
    const front = kickstandFoot(direction, lead);
    const back = kickstandFoot(-direction, trail);
    const pelvis = [direction * bias, .8625 - .031 * t - dip, KICKSTAND_FRONT.depth - .170 * t];
    return figure(pelvis, direction === RIGHT ? [front, back] : [back, front], {
      lean: radians(2 + 46 * t), leg: AUTHORED_HINGE_LEG
    });
  }

  const liftHalfDuration = 5;
  const liftPhases = ["Right", "Left"].flatMap((side, index) => {
    const start = index * liftHalfDuration;
    return [
      ["Set up", 0, .35], ["Shift weight", .35, 1.15], ["Lift", 1.15, 2.45],
      ["Top", 2.45, 2.85], ["Return", 2.85, 4.10], ["Settle", 4.10, liftHalfDuration]
    ].map(([label, from, to]) => ({ label: `${label} · ${side}`, start: start + from, end: start + to }));
  });
  const liftCounter = [
    { box: [[-.70, .963, .098], [-.362, 1, .435]], color: "#9fb8a5" },
    { box: [[-.677, 0, .124], [-.624, .963, .408]], color: "#698478" },
    { box: [[-.439, 0, .124], [-.387, .963, .408]], color: "#7c9686" }
  ];
  const liftAnkleHeight = .107;
  const liftDepth = -.012;

  function phaseProgress(seconds, start, end) {
    return ease(Math.max(0, Math.min(1, (seconds - start) / (end - start))));
  }

  function liftFoot(ankle) {
    const [x, y, z] = ankle;
    const sole = y - liftAnkleHeight;
    return { ankle, heel: [x, sole, z - .081], toe: [x, sole, z + .189] };
  }

  function thighWrap(hip, knee, side) {
    const thigh = AUTHORED_HINGE_LEG.thigh;
    const center = mix(hip, knee, .301 / thigh);
    const [x, y, z] = knee.map((value, dimension) => (value - hip[dimension]) / thigh);
    // Each half-wrap follows the thigh frame as the two straight spans lengthen.
    const lateral = Math.hypot(y, z);
    const across = [lateral, -x * y / lateral, -x * z / lateral];
    const front = [0, z / lateral, -y / lateral];
    return Array.from({ length: 9 }, (_, index) => {
      const angle = Math.PI * index / 8;
      return center.map((value, dimension) => value + side * .056 *
        (across[dimension] * Math.sin(angle) + front[dimension] * Math.cos(angle)));
    });
  }

  function liftBand(joints) {
    const right = thighWrap(joints.rHip, joints.rKnee, RIGHT);
    const left = thighWrap(joints.lHip, joints.lKnee, LEFT);
    return { line: [...right, ...left, right[0]], color: BAND_COLOR, width: .029 };
  }

  function lateralLift(seconds, band) {
    const side = seconds < liftHalfDuration ? RIGHT : LEFT;
    const local = seconds - (side === LEFT ? liftHalfDuration : 0);
    const shift = .092 * (phaseProgress(local, .35, 1.10) - phaseProgress(local, 4.25, 4.89));
    const lift = phaseProgress(local, 1.15, 2.45) - phaseProgress(local, 2.85, 4.10);
    const stanceHalf = .119;
    const offsetFromHip = stanceHalf - AUTHORED_HINGE_LEG.hipHalf + shift;
    const legReach = .7593;
    const vertical = Math.sqrt(legReach ** 2 - liftDepth ** 2 - offsetFromHip ** 2);
    const pelvis = [-side * shift, liftAnkleHeight + vertical, liftDepth];
    const chest = offset(pelvis, 0, .54);
    const joints = { pelvis, chest, head: offset(pelvis, 0, .70) };
    const feet = [RIGHT, LEFT].map((sign) => {
      const ankle = [sign * stanceHalf, liftAnkleHeight, 0];
      if (sign === side && lift > 0) {
        const radius = Math.hypot(offsetFromHip, vertical);
        const angle = lerp(Math.atan2(offsetFromHip, vertical), radians(23), lift);
        ankle[0] = pelvis[0] + sign * (AUTHORED_HINGE_LEG.hipHalf + radius * Math.sin(angle));
        ankle[1] = Math.max(liftAnkleHeight, pelvis[1] - radius * Math.cos(angle));
      }
      return liftFoot(ankle);
    });
    lowerBody(joints, ...feet, AUTHORED_HINGE_LEG);

    const rShoulder = offset(chest, .176);
    const lShoulder = offset(chest, -.176);
    const rElbow = alongDirection(rShoulder, .309, [.076, -1, -.064]);
    const lWrist = [-.314, 1.024, .197];
    Object.assign(joints, {
      rShoulder, lShoulder, rElbow, lWrist,
      rWrist: alongDirection(rElbow, .270, [-.037, -1, .106]),
      lElbow: ik(lShoulder, lWrist, .309, .270, [-.58, 0, -.81]),
      lCounterPalm: [-.389, 1, .280]
    });
    return { joints, props: band ? [...liftCounter, liftBand(joints)] : liftCounter };
  }

  const liftMotion = {
    phases: liftPhases, plantedShoes: true,
    cameraDirections: { front: [0, 0, 1], side: [2.725, .26, 1.525] }
  };

  register({
    "chair-sit-to-stand": { pose: chairRise, returnMs: 3000, plantedShoes: true },
    "double-leg-calf-raise": {
      pose: calfRaise, articulatedShoes: true, cameraSlope: { front: 0, side: 0 },
      moveLabel: "Raise", holdLabel: "Top", returnLabel: "Lower",
      setupMs: 400, moveMs: 1500, holdMs: 400, returnMs: 1300, resetMs: 400
    },
    "hip-hinge": { pose: hinge, plantedShoes: true },
    "kickstand-hip-hinge": {
      pose: kickstand, alternate: true, moveLabel: "Hinge", holdLabel: "Bottom", returnLabel: "Stand",
      setupMs: 400, moveMs: 1500, holdMs: 400, returnMs: 1350, returnMotionMs: 1300,
      resetMs: 2350, handoffMs: KICKSTAND_SWITCH_MS
    },
    "supported-hip-abduction": { ...liftMotion, poseAt: (seconds) => lateralLift(seconds, false) },
    "supported-hip-abduction-band": { ...liftMotion, poseAt: (seconds) => lateralLift(seconds, true) }
  });
})();
