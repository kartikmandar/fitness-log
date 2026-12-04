"use strict";

(() => {
  const { ik, mix, register } = window.FitnessMotion;
  const thigh = .43;
  const shin = .43;
  const mat = { box: [[-.40, -.012, -.82], [.40, 0, 1.07]], color: "#b9d1c2" };
  const bridgeTrunkLength = .54;
  // Axial distance, shirt half-width and shirt depth from the authored bridge torso.
  const bridgeProfile = [
    [-.04, .126, .091], [.015, .135, .093], [.10, .123, .090], [.21, .132, .096],
    [.33, .158, .104], [.43, .177, .109], [.51, .177, .100],
    [.562, .145, .082], [.598, .075, .061], [.615, .049, .043]
  ];

  function torso(pelvis) {
    return {
      pelvis,
      chest: [0, .172, -.405],
      head: [0, .108, -.666],
      rHip: [.102, pelvis[1], pelvis[2]],
      lHip: [-.102, pelvis[1], pelvis[2]],
      rShoulder: [.170, .177, -.442],
      lShoulder: [-.170, .177, -.442],
      rElbow: [.213, .060, -.183],
      lElbow: [-.213, .060, -.183],
      rWrist: [.216, .039, .052],
      lWrist: [-.216, .039, .052]
    };
  }

  function bandLoop(joints) {
    // Center the loop on the same spot above the knees as the authored band.
    const right = mix(joints.rHip, joints.rKnee, .301 / .395);
    const left = mix(joints.lHip, joints.lKnee, .301 / .395);
    const femurY = joints.rKnee[1] - joints.rHip[1];
    const femurZ = joints.rKnee[2] - joints.rHip[2];
    const sagittalLength = Math.hypot(femurY, femurZ);
    const normalY = femurZ / sagittalLength;
    const normalZ = -femurY / sagittalLength;
    const radius = .069;
    const points = [];
    // The front and rear spans join two half-wraps around each lower thigh.
    for (const [center, sign] of [[right, 1], [left, -1]]) {
      for (let n = 0; n <= 12; n += 1) {
        const angle = Math.PI * n / 12;
        const outward = sign * radius * Math.sin(angle);
        const radial = sign * radius * Math.cos(angle);
        points.push([center[0] + outward, center[1] + radial * normalY, center[2] + radial * normalZ]);
      }
    }
    points.push(points[0]);
    return { line: points, color: "#ba5525", width: .019 };
  }

  function bridge(t, band) {
    const pitch = t * Math.PI / 9;
    const sin = Math.sin(pitch);
    const cos = Math.cos(pitch);
    // The same convex contour as the authored bridge rolls on the mat, so
    // the upper back stays supported as the hips rise toward the knees.
    const chestHeight = Math.max(...bridgeProfile.map(([axial, , depth]) =>
      depth * cos + (axial - bridgeTrunkLength) * sin));
    const chest = [0, chestHeight, -.380];
    const pelvis = [0, chest[1] + bridgeTrunkLength * sin, chest[2] + bridgeTrunkLength * cos];
    const joints = { pelvis, chest, head: [0, .076, -.645] };
    for (const [side, sign] of [["r", 1], ["l", -1]]) {
      const x = sign * .100;
      const hip = [x, pelvis[1], pelvis[2]];
      const ankle = [x, .107, .680];
      const shoulder = [sign * .176, chest[1], chest[2]];
      const wrist = [sign * .261, .024, .180];
      joints[`${side}Hip`] = hip;
      joints[`${side}Knee`] = ik(hip, ankle, .395, .365, [0, 1, 0]);
      joints[`${side}Ankle`] = ankle;
      joints[`${side}Heel`] = [x, 0, .631];
      joints[`${side}Toe`] = [x, 0, .864];
      joints[`${side}Shoulder`] = shoulder;
      joints[`${side}Elbow`] = ik(shoulder, wrist, .309, .27, [sign * .58, 0, .81]);
      joints[`${side}Wrist`] = wrist;
      joints[`${side}Hand`] = [sign * .259, .031, .245];
    }
    return { joints, rollingBackProfile: bridgeProfile, props: band ? [mat, bandLoop(joints)] : [mat] };
  }

  // These authored floor clips share the supported resting bridge position.
  const supportedSupineSetup = { ...bridge(0, false), upperBackClearance: 0 };

  function march(t, side) {
    const working = side === 0 ? "r" : "l";
    const joints = { ...supportedSupineSetup.joints };
    const [, hipY, hipZ] = joints[`${working}Hip`];
    const [, ankleY, ankleZ] = joints[`${working}Ankle`];
    const pitch = t * 6 * Math.PI / 180;
    const sin = Math.sin(pitch);
    const cos = Math.cos(pitch);
    // Rotate both leg segments together so the knee angle stays constant.
    for (const joint of ["Knee", "Ankle"]) {
      const [x, y, z] = joints[working + joint];
      const rise = y - hipY;
      const depth = z - hipZ;
      joints[working + joint] = [x, hipY + rise * cos + depth * sin, hipZ + depth * cos - rise * sin];
    }
    const [, nextY, nextZ] = joints[`${working}Ankle`];
    const lift = nextY - ankleY;
    const shift = nextZ - ankleZ;
    // The entire sole follows the ankle without changing its angle.
    for (const point of ["Heel", "Toe"]) {
      const [x, y, z] = joints[working + point];
      joints[working + point] = [x, y + lift, z + shift];
    }
    return { ...supportedSupineSetup, joints };
  }

  function heelSlide(t, side) {
    const working = side === 0 ? "r" : "l";
    const joints = { ...supportedSupineSetup.joints };
    const hip = joints[`${working}Hip`];
    const [x] = hip;
    const heel = .631 + .185 * t;
    const pitch = t * 14 * Math.PI / 180;
    const [sin, cos] = [Math.sin(pitch), Math.cos(pitch)];
    // The shoe rotates on its rear sole point as that point slides on the mat.
    const ankle = [x, .049 * sin + .107 * cos, heel + .049 * cos - .107 * sin];
    joints[`${working}Heel`] = [x, 0, heel];
    joints[`${working}Ankle`] = ankle;
    joints[`${working}Knee`] = ik(hip, ankle, .395, .365, [0, 1, 0]);
    joints[`${working}Toe`] = [x, .233 * sin, heel + .233 * cos];
    return { ...supportedSupineSetup, joints };
  }

  function warmupHeelSlide(t) {
    // Scale the authored heel-slide rig onto the Standard avatar. Its legs
    // start long, and the right heel moves 22 cm in the authored clip.
    const authoredThigh = .395;
    const authoredShin = .365;
    const scale = (thigh + shin) / (authoredThigh + authoredShin);
    const hipHeight = .110;
    const joints = torso([0, hipHeight * scale, 0]);
    const setupPitch = 16 * Math.PI / 180;
    const setupHipAboveAnkle = hipHeight - (.081 * Math.cos(setupPitch) + .097 * Math.sin(setupPitch));
    const setupHeel = Math.sqrt(.7593 ** 2 - setupHipAboveAnkle ** 2) +
      .097 * Math.cos(setupPitch) - .081 * Math.sin(setupPitch);

    for (const [side, progress] of [["r", t], ["l", 0]]) {
      const pitch = setupPitch + progress * 28 * Math.PI / 180;
      const [sin, cos] = [Math.sin(pitch), Math.cos(pitch)];
      const hip = joints[`${side}Hip`];
      const heel = [hip[0], 0, (setupHeel - progress * .22) * scale];
      const ankle = [hip[0], (.081 * cos + .097 * sin) * scale, heel[2] + (.081 * sin - .097 * cos) * scale];
      joints[`${side}Heel`] = heel;
      joints[`${side}Ankle`] = ankle;
      joints[`${side}Knee`] = ik(hip, ankle, authoredThigh * scale, authoredShin * scale, [0, 1, 0]);
      joints[`${side}Toe`] = [hip[0], .270 * cos * scale, heel[2] + .270 * sin * scale];
    }
    return { joints, props: [mat], upperBackClearance: 0 };
  }

  const corePelvis = [0, .1052, .160];
  const lumbarLength = .216;
  const coreTorsoLength = .54;
  const restingPitch = Math.atan(.009);
  const radians = (degrees) => degrees * Math.PI / 180;

  const quadHip = supportedSupineSetup.joints.rHip;
  const quadSetupPitch = radians(18);
  const setupHipAboveQuadAnkle = quadHip[1] - (.081 * Math.cos(quadSetupPitch) + .097 * Math.sin(quadSetupPitch));
  const quadHeel = [quadHip[0], 0, quadHip[2] + Math.sqrt(.75825 ** 2 - setupHipAboveQuadAnkle ** 2)
    + .097 * Math.cos(quadSetupPitch) - .081 * Math.sin(quadSetupPitch)];

  function quadRightLeg(pressure) {
    // The almost-straight knee settles as the shoe rocks slightly on its fixed rear contact.
    const pitch = quadSetupPitch + radians(.47 * pressure);
    const sin = Math.sin(pitch);
    const cos = Math.cos(pitch);
    const [x, , heelZ] = quadHeel;
    const ankle = [x, .081 * cos + .097 * sin, heelZ + .081 * sin - .097 * cos];
    return {
      rHeel: quadHeel, rAnkle: ankle, rKnee: ik(quadHip, ankle, .395, .365, [0, 1, 0]),
      rToe: [x, .270 * cos, heelZ + .270 * sin]
    };
  }

  const quadSetupKnee = quadRightLeg(0).rKnee;
  const quadHoldKnee = quadRightLeg(1).rKnee;

  function quadHold(pressure) {
    const joints = { ...supportedSupineSetup.joints, ...quadRightLeg(pressure) };
    // The roll flattens and broadens around the knee while its underside stays on the mat.
    const radiusY = (quadSetupKnee[1] - .0465 - (quadSetupKnee[1] - quadHoldKnee[1]) * pressure) / 2;
    const roll = {
      center: [quadSetupKnee[0], radiusY, quadSetupKnee[2] - .008],
      halfWidth: .1116,
      radiusY,
      radiusZ: .049 * 1.018 * (1 + .085 * pressure),
      color: "#ddab61"
    };
    return { ...supportedSupineSetup, joints, props: [mat, { roll }] };
  }

  const supineAxis = (pitch) => [0, Math.sin(pitch), -Math.cos(pitch)];
  const along = (origin, direction, distance) => origin.map((value, dimension) => value + direction[dimension] * distance);
  const restingAxis = supineAxis(restingPitch);
  const lumbar = along(corePelvis, restingAxis, lumbarLength);
  const curlProfile = [...bridgeProfile.slice(0, 2), [.100, .123, .1059], [.210, .132, .1069],
    [.242, .139, .098], [.284, .149, .101], ...bridgeProfile.slice(4)];

  function coreBody(chest, head, t, wristWidth) {
    const joints = { pelvis: corePelvis, chest, head };
    for (const [side, sign] of [["r", 1], ["l", -1]]) {
      const x = sign * wristWidth;
      const shoulder = [sign * .176, chest[1], chest[2]];
      const wrist = [x, .020 + .018 * t, .165 + .014 * t];
      joints[`${side}Hip`] = [sign * .104, corePelvis[1], corePelvis[2]];
      joints[`${side}Shoulder`] = shoulder;
      joints[`${side}Elbow`] = ik(shoulder, wrist, .309, .27, [sign * .58, 0, .81]);
      joints[`${side}Wrist`] = wrist;
      joints[`${side}Hand`] = [x, .028 + .018 * t, wrist[2] + .051];
    }
    return joints;
  }

  function coreBackRings(profile, thorax) {
    return profile.map(([axial, width, depth]) => {
      const rest = along(corePelvis, restingAxis, axial);
      // The lower back stays down while the garment follows the lifted ribs.
      const blend = Math.min(1, Math.max(0, (axial - .213) / (.330 - .213)));
      const center = mix(rest, along(lumbar, thorax, axial - lumbarLength), blend);
      const rear = axial >= .100 && axial < coreTorsoLength ? rest[1] : depth;
      return [center, width, depth, rear];
    });
  }

  function deadBug(t, side) {
    const chest = along(corePelvis, restingAxis, coreTorsoLength);
    const head = [0, .108, -.540];
    const joints = coreBody(chest, head, 0, .266);
    for (const [index, key] of ["r", "l"].entries()) {
      const progress = index === side ? t : 0;
      const tilt = radians(42.4 * progress);
      const [x, y, z] = joints[`${key}Hip`];
      const knee = [x, y + .395 * Math.cos(tilt), z + .395 * Math.sin(tilt)];
      const ankle = [x, knee[1] - .365 * Math.sin(tilt), knee[2] + .365 * Math.cos(tilt)];
      const pitch = radians(13 + 34 * progress);
      const [sin, cos] = [Math.sin(pitch), Math.cos(pitch)];
      const heel = [x, ankle[1] - .081 * cos - .097 * sin, ankle[2] - .081 * sin + .097 * cos];
      joints[`${key}Knee`] = knee;
      joints[`${key}Ankle`] = ankle;
      joints[`${key}Heel`] = heel;
      joints[`${key}Toe`] = [x, heel[1] + .233 * cos, heel[2] + .233 * sin];
    }
    return {
      joints, props: [mat], upperBackClearance: 0,
      coreSupport: { backRings: coreBackRings(bridgeProfile, restingAxis), headAxis: [0, 0, -1], headRestY: .108 }
    };
  }

  const curlHeadRestY = corePelvis[1] + restingAxis[1] * (coreTorsoLength + .035) + .125 * Math.sin(radians(-1.1));

  function curlUp(t) {
    const thorax = supineAxis(restingPitch + radians(16 * t));
    const chest = along(lumbar, thorax, coreTorsoLength - lumbarLength);
    const neck = along(chest, thorax, .035);
    const head = along(neck, supineAxis(radians(-1.1 + 15.1 * t)), .125);
    const joints = coreBody(chest, head, t, .261);
    for (const side of ["r", "l"]) {
      const hip = joints[`${side}Hip`];
      const [x] = hip;
      const ankle = [x, .107, .674];
      joints[`${side}Knee`] = ik(hip, ankle, .395, .365, [0, 1, 0]);
      joints[`${side}Ankle`] = ankle;
      joints[`${side}Heel`] = [x, 0, .625];
      joints[`${side}Toe`] = [x, 0, .858];
    }
    return {
      joints, props: [mat], upperBackClearance: 0,
      coreSupport: { backRings: coreBackRings(curlProfile, thorax), headAxis: supineAxis(radians(13.5 * t)), headRestY: curlHeadRestY }
    };
  }

  const bridgeDemo = {
    orientation: "floor", plantedShoes: true,
    rightHandedCamera: true, overheadCamera: true, cameraSlope: { side: 0 },
    moveLabel: "Raise", holdLabel: "Top", returnLabel: "Lower",
    setupMs: 400, moveMs: 1500, holdMs: 2000, returnMs: 1300
  };

  register({
    "glute-bridge": { ...bridgeDemo, pose: (t) => bridge(t, false), resetMs: 400 },
    "glute-bridge-band": { ...bridgeDemo, pose: (t) => bridge(t, true), resetMs: 800 },
    "supine-march": {
      pose: march, orientation: "floor", alternate: true, plantedShoes: true,
      rightHandedCamera: true, overheadCamera: true, cameraDirections: { side: [3, .23, .612] },
      moveLabel: "Lift", returnLabel: "Lower",
      setupMs: 400, moveMs: 1000, holdMs: 1000, returnMs: 1200, resetMs: 400
    },
    "supine-heel-slide": {
      pose: heelSlide, orientation: "floor", alternate: true, plantedShoes: true,
      rightHandedCamera: true, overheadCamera: true, cameraSlope: { side: 0 },
      moveLabel: "Slide", holdLabel: "End of slide",
      setupMs: 400, moveMs: 1500, holdMs: 400, returnMs: 1300, resetMs: 400
    },
    "knee-warmup-slide": {
      pose: warmupHeelSlide, orientation: "floor", rightHandedCamera: true,
      setupMs: 400, moveMs: 1500, holdMs: 400, returnMs: 1300, resetMs: 400
    },
    "quad-set": {
      pose: quadHold, orientation: "floor", isometric: true, plantedShoes: true,
      rightHandedCamera: true, cameraDirections: { front: [0, 1.875, 2.21], side: [1, 0, 0] },
      moveLabel: "Press", setupMs: 450, moveMs: 950, holdMs: 5000, returnMs: 950, resetMs: 650
    },
    "arms-down-dead-bug": {
      pose: deadBug, orientation: "floor", alternate: true, plantedShoes: true,
      rightHandedCamera: true, overheadCamera: true, cameraSlope: { side: .43 / 3 },
      moveLabel: "Lower", holdLabel: "Hover",
      setupMs: 400, moveMs: 1500, holdMs: 400, returnMs: 1300, resetMs: 400
    },
    "short-curl-up": {
      pose: curlUp, orientation: "floor", plantedShoes: true,
      rightHandedCamera: true, overheadCamera: true, cameraSlope: { side: 0 },
      moveLabel: "Curl", holdLabel: "Top", returnLabel: "Lower",
      setupMs: 400, moveMs: 1500, holdMs: 400, returnMs: 1300, resetMs: 400
    }
  });
})();
