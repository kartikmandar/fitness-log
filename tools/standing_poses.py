"""Standing form diagrams with fixed contacts and articulated joints."""

import math

from demo_art import (
    BAND, FAR, PANTS, SCALE, SHIRT, SHOE, SKIN, SUPPORT,
    arrow, ellipse, head, label, lerp, line, point, polygon, scaled,
)


GROUND = 322
THIGH = 58
SHIN = 59
CONTACT = "#507C64"
GUIDE = "#89AA96"
BAND_SHADOW = "#8B491F"
FAR_SKIN = "#A9795F"
FOOT = (
    (-31, 0), (-32, -11), (-25, -16), (-19, -15), (-11, -11),
    (7, -12), (13, -12), (15, -11), (11, -8), (0, 0),
)


def offset(p, x=0, y=0):
    return p[0] + x, p[1] + y


def segment(draw, start, end, start_width, end_width, color):
    """Taper a limb segment without changing its joint positions."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy) or 1
    nx, ny = -dy / length, dx / length
    a, b = start_width / 2, end_width / 2
    polygon(draw, (
        offset(start, a * nx, a * ny), offset(end, b * nx, b * ny),
        offset(end, -b * nx, -b * ny), offset(start, -a * nx, -a * ny),
    ), color)
    ellipse(draw, start, a, a, color)
    ellipse(draw, end, b, b, color)


def joint(start, end, length_a, length_b, bend=1):
    """Solve two fixed limb lengths, with the bend on the requested side."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    distance = math.hypot(dx, dy)
    if distance >= length_a + length_b:
        return point(start, end, length_a / (length_a + length_b))
    along = (length_a ** 2 - length_b ** 2 + distance ** 2) / (2 * distance)
    across = bend * math.sqrt(max(0, length_a ** 2 - along ** 2))
    return (
        start[0] + (along * dx + across * dy) / distance,
        start[1] + (along * dy - across * dx) / distance,
    )


def rotate_about(pivot, xy, pitch):
    x, y = xy
    return offset(pivot, x * math.cos(pitch) - y * math.sin(pitch),
                  x * math.sin(pitch) + y * math.cos(pitch))


def ankle_at(forefoot, pitch=0):
    return rotate_about(forefoot, (-23, -15), pitch)


def shoe(draw, forefoot, pitch=0):
    polygon(draw, [rotate_about(forefoot, p, pitch) for p in FOOT], SHOE)
    line(draw, [rotate_about(forefoot, p, pitch) for p in ((-19, -9), (-11, -8), (-4, -7))],
         FAR, 1.5)


def leg(draw, hip, forefoot, color, pitch=0):
    ankle = ankle_at(forefoot, pitch)
    knee = joint(hip, ankle, THIGH, SHIN)
    segment(draw, hip, knee, 28, 22, color)
    segment(draw, knee, ankle, 20, 12, color)
    shoe(draw, forefoot, pitch)


def side_legs(draw, hip, forefoot, pitch=0):
    leg(draw, offset(hip, 5, -2), offset(forefoot, 11, -2), FAR, pitch)
    leg(draw, hip, forefoot, PANTS, pitch)


def tip_up(hip, length, angle):
    angle = math.radians(angle)
    return offset(hip, length * math.sin(angle), -length * math.cos(angle))


def side_upper(draw, hip, angle, *, left_hand=None, forward_arm=False):
    """Keep head and trunk aligned as the pelvis tips around the hips."""
    shoulder = tip_up(hip, 69, angle)

    if left_hand:
        arm_start = offset(shoulder, 3, 5)
        elbow = joint(arm_start, left_hand, 43, 42, bend=-1)
        segment(draw, arm_start, elbow, 16, 11, FAR)
        segment(draw, elbow, left_hand, 11, 8, FAR_SKIN)
        ellipse(draw, left_hand, 6, 4, SKIN)

    segment(draw, hip, shoulder, 33, 41, SHIRT)
    neck = tip_up(shoulder, 18, angle)
    segment(draw, tip_up(shoulder, 3, angle), neck, 14, 11, SKIN)
    head(draw, offset(tip_up(shoulder, 27, angle), 3, 0))
    arm_start = offset(shoulder, -2, 4)
    if forward_arm:
        elbow = offset(arm_start, 9 + math.sin(math.radians(angle)) * 18, 30)
        hand = offset(elbow, 27, 15)
    else:
        elbow = offset(arm_start, -2, 34)
        hand = offset(elbow, 2, 29)
    segment(draw, arm_start, elbow, 18, 11, SHIRT)
    segment(draw, elbow, hand, 11, 8, SKIN)
    ellipse(draw, hand, 5, 6, SKIN)


def counter(draw, left, right, y):
    line(draw, ((right - 13, y), (right - 13, GROUND - 2)), SUPPORT, 12)
    line(draw, ((left, y), (right, y)), SUPPORT, 11)


def planted(draw, left, right):
    line(draw, ((left, GROUND + 4), (right, GROUND + 4)), CONTACT, 3)


def dashed_vertical(draw, x, top, bottom):
    for y in range(top, bottom, 9):
        line(draw, ((x, y), (x, min(y + 4, bottom))), GUIDE, 1.5)


def chair_front_view(draw, t):
    """Show knee tracking from the front while the main view shows depth."""
    draw.rounded_rectangle(scaled((464, 105, 618, 303)), radius=11 * SCALE,
                           fill="#E9F1E8", outline="#CAD8CC", width=SCALE)
    label(draw, (482, 117), "Front view")
    line(draw, ((478, 261), (603, 261)), SUPPORT, 2)
    pelvis = lerp(204, 179, t)
    knee_height = lerp(216, 217, t)
    line(draw, ((504, pelvis), (564, pelvis)), PANTS, 15)
    for x in (507, 558):
        dashed_vertical(draw, x, 159, 265)
        segment(draw, (x, pelvis), (x, knee_height), 20, 13, PANTS)
        segment(draw, (x, knee_height), (x, 249), 13, 9, PANTS)
        ellipse(draw, (x, 253), 11, 7, SHOE)
        ellipse(draw, (x, knee_height), 3, 3, "#C6DFCD")
    line(draw, ((534, pelvis - 3), (534, pelvis - 27)), SHIRT, 33)
    label(draw, (477, 273), "Knees track toes")


def chair_sit_to_stand(draw, t, _side):
    line(draw, ((176, 195), (176, 320)), SUPPORT, 12)
    line(draw, ((203, 254), (203, 320)), SUPPORT, 9)
    line(draw, ((273, 254), (273, 320)), SUPPORT, 12)
    line(draw, ((176, 254), (289, 254)), SUPPORT, 14)

    # Move the trunk first, then raise the hips off the seat with both feet fixed.
    lift = max(0, (t - .19) / .81)
    hip = (275 + 67 * (1 - (1 - lift) ** 1.35), 239 - 48 * lift)
    lean = 12 * (1 - t) + 32 * math.sin(math.pi * min(t / .87, 1)) ** .85
    side_legs(draw, hip, (366, GROUND))
    side_upper(draw, hip, lean, forward_arm=True)
    planted(draw, 331, 379)
    chair_front_view(draw, t)
    label(draw, (78, 223), "High seat")
    arrow(draw, (154, 242), (181, 249))
    label(draw, (74, 289), "Feet stay planted")
    arrow(draw, (207, 308), (321, 322))


def double_leg_calf_raise(draw, t, _side):
    forefoot = (331, GROUND)
    pitch = math.radians(26) * t
    ankle = ankle_at(forefoot, pitch)
    hip = offset(ankle, -1, -115)
    counter(draw, 368, 471, 169)
    side_legs(draw, hip, forefoot, pitch)
    side_upper(draw, hip, 1, left_hand=(373, 163))
    if t >= 0.05:
        planted(draw, 328, 346)
        arrow(draw, (280, 313), (280, 286))
    else:
        planted(draw, 299, 345)
    label(draw, (420, 133), "Left hand")
    arrow(draw, (424, 154), (382, 162))
    label(draw, (102, 277), "Both heels rise")
    label(draw, (379, 289), "Balls of feet stay down")
    arrow(draw, (408, 311), (347, 320))


def spine_guide(draw, hip, angle, x):
    top = tip_up(hip, 75, angle)
    line(draw, (offset(hip, -20, -3), offset(top, -18, -9)), GUIDE, 2)
    label(draw, (x, 105), "Long spine")
    arrow(draw, (x - 3, 130), offset(top, -21, -4), GUIDE, 2)


def hinge_hip(t):
    return point((322, 190), (280, 205), t)


def hip_hinge(draw, t, _side):
    hip = hinge_hip(t)
    angle = lerp(1, 52, t)
    line(draw, ((192, 113), (192, GROUND)), SUPPORT, 5)
    label(draw, (76, 195), "Hips move back")
    if t >= 0.06:
        arrow(draw, (hip[0] - 25, hip[1] + 8), (hip[0] - 66, hip[1] + 8))
    forefoot = (349, GROUND)
    side_legs(draw, hip, forefoot)
    side_upper(draw, hip, angle)
    spine_guide(draw, hip, angle, 421)
    planted(draw, 316, 368)
    label(draw, (402, 255), "Soft knees")
    knee = joint(hip, ankle_at(forefoot), THIGH, SHIN)
    arrow(draw, (417, 278), offset(knee, 15, 2), GUIDE, 2)
    label(draw, (399, 298), "Feet stay flat")


def front_shoe(draw, ankle):
    x, y = ankle
    polygon(draw, (
        (x - 7, y + 3), (x + 7, y + 3), (x + 10, y + 11), (x + 10, y + 15),
        (x - 10, y + 15), (x - 10, y + 11),
    ), SHOE)
    line(draw, ((x - 3, y + 7), (x + 3, y + 7)), FAR, 1.5)


def standing_leg(draw, hip, knee, ankle, color):
    segment(draw, hip, knee, 29, 21, color)
    segment(draw, knee, ankle, 21, 12, color)
    front_shoe(draw, ankle)


def front_loop(draw, left, right, *, behind=False):
    color = BAND_SHADOW if behind else BAND
    rise = -5 if behind else 6
    line(draw, (
        offset(left, -14), offset(left, -11, rise),
        offset(right, 11, rise), offset(right, 14),
    ), color, 6)


def supported_hip_abduction(draw, t, side, band=False):
    active = -1 if side == 0 else 1
    center = 303
    body_x = center - active * min(t * 19, 13)
    hip_height = 197
    ankle_height = GROUND - 15
    stance = -active
    leg_data = {}
    band_points = {}
    for direction in (-1, 1):
        hip = (body_x + direction * 17, hip_height)
        if direction == active:
            # The heel travels on an arc about the hip with the toes facing forward.
            angle = math.atan2(10, ankle_height - hip_height) + math.radians(26) * t
            length = math.hypot(10, ankle_height - hip_height)
            ankle = offset(hip, direction * length * math.sin(angle), length * math.cos(angle))
            knee = point(hip, ankle, .52)
        else:
            ankle = (center + direction * 27, ankle_height)
            knee = point(hip, ankle, .53)
        leg_data[direction] = (hip, knee, ankle)
        band_points[direction] = point(hip, knee, .73)

    counter(draw, 389, 481, 180)
    if band:
        front_loop(draw, band_points[-1], band_points[1], behind=True)
    for direction, data in leg_data.items():
        standing_leg(draw, *data, FAR if direction == active else PANTS)
    line(draw, (leg_data[-1][0], leg_data[1][0]), PANTS, 28)
    if band:
        front_loop(draw, band_points[-1], band_points[1])

    segment(draw, (body_x, 190), (body_x, 130), 46, 49, SHIRT)
    line(draw, ((body_x - 17, 132), (body_x + 17, 132)), SHIRT, 23)
    segment(draw, (body_x + 22, 136), (body_x + 45, 164), 16, 11, SHIRT)
    segment(draw, (body_x + 45, 164), (396, 173), 11, 8, SKIN)
    ellipse(draw, (396, 173), 6, 4, SKIN)
    segment(draw, (body_x - 24, 139), (body_x - 29, 174), 17, 10, SHIRT)
    segment(draw, (body_x - 29, 174), (body_x - 30, 204), 10, 8, SKIN)
    ellipse(draw, (body_x - 30, 205), 5, 6, SKIN)
    line(draw, ((body_x, 128), (body_x, 113)), SKIN, 12)
    head(draw, (body_x, 102), facing=0)

    stance_foot = leg_data[stance][-1][0]
    planted(draw, stance_foot - 10, stance_foot + 10)
    label(draw, (431, 141), "Left hand")
    arrow(draw, (431, 165), (407, 172))
    label(draw, (83, 123), "Right leg moves" if side == 0 else "Left leg moves")
    label(draw, (80, 183), "Hips stay level")
    arrow(draw, (195, 199), (body_x - 35, 198), GUIDE, 2)
    if band:
        label(draw, (476, 227), "Loop above knees")
        arrow(draw, (471, 246), offset(band_points[1], 21, 1), BAND, 2)
    if t >= .05:
        ankle = leg_data[active][-1]
        arrow(draw, offset(ankle, active * 17, -17), offset(ankle, active * 47, -24))
    label(draw, (451, 292), "Toes forward")
