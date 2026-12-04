"""Side-view demonstrations for Fitness Log's floor exercises.

The heel, pelvis and shoulder landmarks stay fixed where the movement calls
for support. A second foot-end view shows what the bridge's side view hides.
"""

from math import cos, hypot, sin, sqrt

from demo_art import (
    ACCENT, BAND, BG, FAR, INK, MAT, PANTS, SHIRT, SHOE, SKIN, SUPPORT,
    arrow, ellipse, label, lerp, line, point, polygon,
)


HIP = (279, 291)
SHOULDER = (143, 296)
FEMUR = 112
SHIN = 100
ANKLES = ((434, 303), (450, 301))
MAT_TOP = 316
FAR_HIP_OFFSET = (7, -4)


def _other_hip(hip):
    return hip[0] + FAR_HIP_OFFSET[0], hip[1] + FAR_HIP_OFFSET[1]


def _mat(draw):
    polygon(draw, ((71, MAT_TOP), (545, MAT_TOP), (568, 323), (88, 323)), MAT)
    line(draw, ((88, 323), (568, 323)), SUPPORT, 2)


def _outlined_line(draw, vertices, color, width):
    line(draw, vertices, INK, width + 3)
    line(draw, vertices, color, width)


def _bent_knee(hip, ankle):
    """Solve the knee as the intersection of constant thigh and shin lengths."""
    dx, dy = ankle[0] - hip[0], ankle[1] - hip[1]
    distance = hypot(dx, dy)
    along = (FEMUR**2 - SHIN**2 + distance**2) / (2 * distance)
    height = sqrt(max(0, FEMUR**2 - along**2))
    return (
        hip[0] + (along * dx + height * dy) / distance,
        hip[1] + (along * dy - height * dx) / distance,
    )


def _loop(draw, hip, knee):
    center = point(hip, knee, .77)
    dx, dy = knee[0] - hip[0], knee[1] - hip[1]
    length = hypot(dx, dy)
    offset = (-dy * 13 / length, dx * 13 / length)
    line(draw, ((center[0] - offset[0], center[1] - offset[1]),
                (center[0] + offset[0], center[1] + offset[1])), BAND, 7)


def _shoe(draw, ankle, toes_up, angle):
    x, y = ankle
    # Sole coordinates allow a slide to raise the toes while fixing the heel.
    shoe = [
        (-12, -1), (5, -4), (15, 2 - toes_up), (30, 2 - toes_up),
        (34, 7 - toes_up), (27, 11 - toes_up), (-11, 12), (-15, 8),
    ]
    c, s = cos(angle), sin(angle)
    points = [(x + px * c - py * s, y + px * s + py * c) for px, py in shoe]
    polygon(draw, points, SHOE)
    line(draw, (points[5], points[6]), INK, 2)
    return points[6]


def _leg(draw, hip, knee, ankle, color, band, toes_up, shoe_angle):
    _outlined_line(draw, (hip, knee), color, 29)
    _outlined_line(draw, (knee, ankle), color, 22)
    ellipse(draw, knee, 13, 13, color)
    heel = _shoe(draw, ankle, toes_up, shoe_angle)
    if band:
        _loop(draw, hip, knee)
    return heel


def _resting_head(draw, curl):
    # The nose follows the chest slightly; the head never leads the curl.
    x, y = 102 + 15 * curl, 297 - 26 * curl
    angle = .31 * curl
    c, s = cos(angle), sin(angle)
    ellipse(draw, (x, y), 19, 18, SKIN)
    ellipse(draw, (x - 9, y + 1), 13, 16, INK)
    ellipse(draw, (x + 2 * c + 17 * s, y + 2 * s - 17 * c), 4, 4, SKIN)
    ellipse(draw, (x + 11 * s, y - 11 * c), 1.5, 1.5, INK)


def _figure(draw, hip, ankles, *, knees=None, band=False, toe_lifts=(0, 0), shoe_angles=(0, 0), curl=0):
    far_hip = _other_hip(hip)
    near, far = ankles
    near_knee, far_knee = knees or (_bent_knee(hip, near), _bent_knee(far_hip, far))

    far_heel = _leg(draw, far_hip, far_knee, far, FAR, band, toe_lifts[1], shoe_angles[1])
    shoulder = (SHOULDER[0] + 15 * curl, SHOULDER[1] - 25 * curl)
    lower_ribs = point((213, 294), (218, 278), curl)
    _outlined_line(draw, ((117 + 15 * curl, 293 - 26 * curl), shoulder), SKIN, 15)
    _outlined_line(draw, (shoulder, lower_ribs, hip), SHIRT, 37)
    ellipse(draw, (hip[0] - 4, hip[1] + 6), 19, 19, PANTS, INK, 1)
    near_heel = _leg(draw, hip, near_knee, near, PANTS, band, toe_lifts[0], shoe_angles[0])

    # The arm follows the upper body during a curl and otherwise rests on the mat.
    elbow = (195 + 14 * curl, 305 - 16 * curl)
    wrist = (247 + 12 * curl, 309 - 6 * curl)
    hand = (258 + 12 * curl, 309 - 6 * curl)
    _outlined_line(draw, ((shoulder[0] + 7, shoulder[1] + 3), elbow), SHIRT, 20)
    _outlined_line(draw, (elbow, wrist), SKIN, 11)
    ellipse(draw, hand, 9, 5, SKIN, INK, 1)
    _resting_head(draw, curl)
    return (near_heel, far_heel)


def _pelvis_guide(draw):
    # A quiet reference beside the pelvis, rather than a range target.
    for y in range(244, 267, 7):
        line(draw, ((HIP[0], y), (HIP[0], y + 3)), ACCENT, 1.5)
    label(draw, (135, 223), "Pelvis stays still")
    ellipse(draw, (HIP[0], 270), 3, 3, BG, ACCENT, 1.5)


def _active_side(draw, side):
    label(draw, (30, 92), "Right leg" if side == 0 else "Left leg")


def _heel_marker(draw, heel):
    ellipse(draw, heel, 3.5, 3.5, BG, ACCENT, 2)


def _bridge_inset(draw, band):
    """Show both knees over the feet and the loop encircling both thighs."""
    x_left, x_right = 478, 548
    polygon(draw, ((440, 87), (584, 87), (584, 195), (440, 195)), "#EDF4EC")
    label(draw, (449, 92), "Foot-end view")
    for x, color in ((x_left, PANTS), (x_right, FAR)):
        # Dotted knee-to-foot alignment is made visible above and below the leg.
        line(draw, ((x, 118), (x, 124)), ACCENT, 1.5)
        _outlined_line(draw, ((x, 128), (x, 148)), color, 22)
        _outlined_line(draw, ((x, 151), (x, 170)), color, 15)
        ellipse(draw, (x, 173), 9, 12, SHOE)
        line(draw, ((x, 186), (x, 190)), ACCENT, 1.5)
    if band:
        # The front band spans both legs; the rear segment is visible at the edges.
        line(draw, ((x_left - 13, 132), (x_left - 13, 137),
                    (x_right + 13, 137), (x_right + 13, 132)), BAND, 5)
    else:
        for x in (x_left, x_right):
            ellipse(draw, (x, 147), 3, 3, BG, ACCENT, 1.5)


def glute_bridge(draw, t, side, band=False):
    _mat(draw)
    # Foot and upper-back contacts are fixed while the hip rises toward alignment.
    hip = (HIP[0] + 5 * t, HIP[1] - 43 * t)
    heels = _figure(draw, hip, ANKLES, band=band)
    for heel in heels:
        _heel_marker(draw, heel)
    arrow(draw, (263, 242), (263, 211))
    label(draw, (221, 193), "Lift hips")
    label(draw, (37, 240), "Upper back stays down")
    label(draw, (453, 275), "Feet stay flat")
    _bridge_inset(draw, band)


def supine_march(draw, t, side):
    _mat(draw)
    ankles = list(ANKLES)
    x, y = ankles[side]
    ankles[side] = (x - 9 * t, y - 16 * t)
    heels = _figure(draw, HIP, ankles)
    _heel_marker(draw, heels[side])
    _active_side(draw, side)
    _pelvis_guide(draw)
    arrow(draw, (x + 46, 309), (x + 46, 280))
    label(draw, (x + 1, 257), "Small lift")
    label(draw, (364, 164), "Other foot stays down")


def supine_heel_slide(draw, t, side):
    _mat(draw)
    ankles = list(ANKLES)
    x, y = ankles[side]
    ankles[side] = (lerp(x, 477 + 9 * side, t), y)
    toe_lifts = (4 * t, 0) if side == 0 else (0, 4 * t)
    heels = _figure(draw, HIP, ankles, toe_lifts=toe_lifts)
    _heel_marker(draw, heels[side])
    _active_side(draw, side)
    _pelvis_guide(draw)
    arrow(draw, (454, 274), (513, 274))
    label(draw, (420, 251), "Heel slides on mat")


def arms_down_dead_bug(draw, t, side):
    _mat(draw)
    knees, ankles, shoe_angles = [], [], []
    for index, hip in enumerate((HIP, _other_hip(HIP))):
        # The bent leg rotates at the hip as a unit. The other leg stays in tabletop.
        starting_angle = index * .08
        amount = t if index == side else 0
        angle = lerp(starting_angle, .87 + index * .02, amount)
        knee = (hip[0] + FEMUR * sin(angle), hip[1] - FEMUR * cos(angle))
        ankle = (knee[0] + SHIN * cos(angle), knee[1] + SHIN * sin(angle))
        knees.append(knee)
        ankles.append(ankle)
        shoe_angles.append(lerp(-1.25, -.53, amount))
    heels = _figure(draw, HIP, ankles, knees=knees, shoe_angles=shoe_angles)
    _active_side(draw, side)
    _pelvis_guide(draw)
    _heel_marker(draw, heels[side])
    label(draw, (407, 135), "Other leg stays up")
    label(draw, (464, 230), "Lower one heel")
    arrow(draw, (445, 217), (459, 277))


def short_curl_up(draw, t, side):
    _mat(draw)
    heels = _figure(draw, HIP, ANKLES, curl=t)
    for heel in heels:
        _heel_marker(draw, heel)
    label(draw, (44, 211), "Lift shoulder blades")
    arrow(draw, (175, 270), (190, 235))
    label(draw, (183, 197), "Hips stay down")
    label(draw, (457, 256), "Feet stay planted")
