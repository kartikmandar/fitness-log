const press = "#9b461e";
const resist = "#17604d";
const paper = "#f4f8f3";

export function pressureArrows(contact, towardInward, endOn) {
  const dx = towardInward.x - contact.x;
  const dy = towardInward.y - contact.y;
  const length = Math.hypot(dx, dy);
  if (endOn || length < 24) return [];

  // Lift the arrows above the palms so their outlines stay visible.
  const centerY = Math.max(16, contact.y - 20);
  const unitX = dx / length;
  const unitY = dy / length;
  return [["R", -1, press], ["L", 1, resist]].map(([label, side, color]) => {
    const point = (distance) => [contact.x + unitX * distance * side, centerY + unitY * distance * side];
    return { label, color, tail: point(Math.min(46, length)), tip: point(8) };
  });
}

function drawArrow(context, { label, color, tail, tip }) {
  const heading = Math.atan2(tip[1] - tail[1], tip[0] - tail[0]);
  context.beginPath();
  context.moveTo(...tail);
  context.lineTo(...tip);
  for (const spread of [-.54, .54]) {
    context.moveTo(...tip);
    context.lineTo(tip[0] - 7 * Math.cos(heading + spread), tip[1] - 7 * Math.sin(heading + spread));
  }
  context.strokeStyle = paper;
  context.lineWidth = 5;
  context.stroke();
  context.strokeStyle = color;
  context.lineWidth = 2.5;
  context.stroke();
  context.strokeStyle = paper;
  context.lineWidth = 2;
  context.strokeText(label, tail[0], tail[1] - 7);
  context.fillStyle = color;
  context.fillText(label, tail[0], tail[1] - 7);
}

export function createShoulderEffort(overlay, model, geometry) {
  let context;
  try { context = overlay.getContext("2d"); } catch { return null; }
  if (!context) return null;

  const palms = {};
  model.traverse((object) => {
    if (object.isBone && ["Palm.R", "Palm.L"].includes(object.userData.name)) palms[object.userData.name] = object;
  });
  const { "Palm.R": right, "Palm.L": left } = palms;
  if (!right || !left) return null;

  const rightAnchor = right.position.clone().set(...geometry.rightPalm);
  const leftAnchor = left.position.clone().set(...geometry.leftPalm);
  const direction = right.position.clone();
  const cameraRay = right.position.clone();
  const origin = right.position.clone();
  const offset = right.position.clone();
  let frame;

  function hide() {
    if (!overlay.hidden) overlay.hidden = true;
    overlay.removeAttribute("data-effort-display");
    frame = null;
  }

  function show(active, camera, surface, width, height) {
    if (!active) {
      if (frame) hide();
      return "";
    }
    const { width: backingWidth, height: backingHeight } = surface;
    if (frame?.camera === camera && frame.width === width && frame.height === height &&
        overlay.width === backingWidth && overlay.height === backingHeight) return frame.hint;

    // Both palm anchors are on the measured contact patch. The right palm's
    // inward normal agrees with the forearm's inward rotation direction.
    origin.copy(rightAnchor).applyMatrix4(right.matrixWorld);
    offset.copy(leftAnchor).applyMatrix4(left.matrixWorld);
    origin.lerp(offset, .5);
    direction.set(0, 0, -1).transformDirection(right.matrixWorld);
    const endOn = Math.abs(direction.dot(camera.getWorldDirection(cameraRay))) > .9;
    offset.copy(origin).addScaledVector(direction, .22).project(camera);
    origin.project(camera);
    const point = (vector) => ({ x: (1 + vector.x) * width / 2, y: (1 - vector.y) * height / 2 });
    const contact = point(origin);
    const arrows = pressureArrows(contact, point(offset), endOn);

    overlay.width = backingWidth;
    overlay.height = backingHeight;
    context.setTransform(backingWidth / width, 0, 0, backingHeight / height, 0, 0);
    context.lineCap = "round";
    context.lineJoin = "round";
    context.font = "bold 11px system-ui, sans-serif";
    context.textAlign = "center";
    context.beginPath();
    context.arc(contact.x, contact.y, 4.5, 0, Math.PI * 2);
    context.fillStyle = paper;
    context.fill();
    context.strokeStyle = "#284541";
    context.lineWidth = 1.8;
    context.stroke();
    for (const arrow of arrows) drawArrow(context, arrow);

    const hint = arrows.length
      ? "Right hand presses inward. Left hand resists."
      : endOn ? "The dot marks palm contact. Switch to Front for the pressure directions."
        : "The dot marks palm contact. Your left hand matches the inward pressure.";
    overlay.setAttribute("data-effort-display", arrows.length ? "arrows" : "contact");
    overlay.hidden = false;
    frame = { camera, width, height, hint };
    return hint;
  }

  return { show, hide };
}
