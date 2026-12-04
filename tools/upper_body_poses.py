"""Upper-body demos with fixed contact points and joint paths that can be inspected."""

import math

from demo_art import (
    ACCENT, BAND, FAR, INK, MAT, PANTS, SHIRT, SHOE, SKIN, SUPPORT,
    arrow, ellipse, head, label, lerp, line, point, polygon, scaled,
)

GUIDE = "#49796B"
GUIDE_LIGHT = "#D6E4DC"
PANEL = "#E8F0E7"
SKIN_FAR = "#AD7A62"
TRACK = "#F5BF80"


def _add(p, offset):
    return p[0] + offset[0], p[1] + offset[1]


def _dashed(draw, start, end, color=GUIDE, width=2):
    distance = math.dist(start, end)
    count = max(1, round(distance / 13))
    for step in range(count):
        line(draw, (point(start, end, step / count),
                    point(start, end, (step + 0.55) / count)), color, width)


def _pivot(ankle, distance, angle):
    radians = math.radians(angle)
    return ankle[0] + distance * math.sin(radians), ankle[1] - distance * math.cos(radians)


def _push_elbow(shoulder, wrist, upper_arm, forearm):
    """Solve two fixed-length segments, choosing the bend toward the ribs."""
    dx, dy = wrist[0] - shoulder[0], wrist[1] - shoulder[1]
    distance = math.hypot(dx, dy)
    along = (upper_arm**2 - forearm**2 + distance**2) / (2 * distance)
    bend = math.sqrt(max(0, upper_arm**2 - along**2))
    return (
        shoulder[0] + (along * dx - bend * dy) / distance,
        shoulder[1] + (along * dy + bend * dx) / distance,
    )


def _arm(draw, shoulder, elbow, wrist, *, far=False, marked=False):
    skin = SKIN_FAR if far else SKIN
    sleeve = GUIDE if far else SHIRT
    line(draw, (shoulder, elbow, wrist), skin, 11)
    line(draw, (shoulder, point(shoulder, elbow, 0.43)), sleeve, 15)
    ellipse(draw, wrist, 5, 5, skin)
    if marked:
        ellipse(draw, elbow, 3.2, 3.2, TRACK, INK)


def _standing_feet(draw, ankle, hip):
    """Two planted feet with slight depth separation in the side projection."""
    for offset, pants in (((11, -6), FAR), ((0, 0), PANTS)):
        heel = _add(ankle, offset)
        waist = _add(hip, offset)
        knee = _add(point(waist, heel, 0.5), (2, 0))
        toes = _add(heel, (20, 10))
        line(draw, (waist, knee, heel), pants, 21)
        line(draw, (_add(heel, (-4, 8)), _add(heel, (6, 11)), toes), SHOE, 9)
        line(draw, (_add(heel, (-3, 15)), _add(toes, (2, 5))), ACCENT, 2)


def _side_torso(draw, hip, shoulder, neck, face):
    line(draw, (hip, shoulder), SHIRT, 37)
    line(draw, (shoulder, neck), SKIN, 13)
    head(draw, face)


def _elbow_inset(draw, y, t):
    """Plan view to show hand spacing and a modest backward/outward elbow path."""
    draw.rounded_rectangle(scaled((426, y, 607, y + 100)), radius=8,
                           fill=PANEL, outline=GUIDE_LIGHT, width=2)
    label(draw, (437, y + 5), "Hand & elbow path")
    shoulder_y = y + 56 - 10 * t
    elbow_y = y + 53 + 18 * t
    wrist_y = y + 53
    line(draw, ((516, shoulder_y), (516, y + 84)), SHIRT, 35)
    ellipse(draw, (516, shoulder_y - 19), 9, 10, INK)
    for direction in (-1, 1):
        shoulder = (516 + direction * 19, shoulder_y)
        elbow = (516 + direction * (20 + 10 * t), elbow_y)
        hand = (516 + direction * 21, wrist_y)
        line(draw, (shoulder, elbow, hand), SKIN, 6)
        ellipse(draw, elbow, 3.4, 3.4, TRACK, INK)
        ellipse(draw, hand, 4, 6, SKIN, INK)
        if t > 0.12:
            arrow(draw, (516 + direction * 39, y + 45),
                  (516 + direction * 49, y + 67), ACCENT, 2)


def shallow_wall_push_up(draw, t, _side):
    wall_x = 399
    ankle = (255, 305)
    angle = lerp(6, 14, t)
    shoulder = _pivot(ankle, 177, angle)
    hip = _pivot(ankle, 110, angle)
    wrist = (wall_x - 8, 159)
    elbow = _push_elbow(shoulder, wrist, 63, 59)
    back = (8, -6)

    line(draw, ((wall_x, 86), (wall_x, 320)), SUPPORT, 12)
    line(draw, ((wall_x + 6, 86), (wall_x + 6, 320)), GUIDE, 2)
    _standing_feet(draw, ankle, hip)
    _dashed(draw, _pivot(ankle, 185, angle), ankle)
    far_wrist = (wrist[0], wrist[1] - 12)
    _arm(draw, _add(shoulder, back), _add(elbow, back), far_wrist, far=True)
    line(draw, ((far_wrist[0] + 4, far_wrist[1] - 8), (far_wrist[0] + 4, far_wrist[1] + 1)), SKIN_FAR, 6)
    _side_torso(draw, hip, shoulder, _pivot(ankle, 192, angle), _pivot(ankle, 206, angle))
    _arm(draw, shoulder, elbow, wrist, marked=True)
    line(draw, ((wrist[0] + 4, wrist[1] - 1), (wrist[0] + 4, wrist[1] - 10)), SKIN, 7)
    line(draw, ((wall_x - 5, 141), (wall_x - 5, 160)), ACCENT, 2)

    label(draw, (68, 182), "Body moves together")
    arrow(draw, (167, 203), (hip[0] - 20, hip[1] + 14))
    label(draw, (424, 217), "Palms stay fixed")
    arrow(draw, (429, 212), (wall_x + 2, 163))
    label(draw, (85, 272), "Feet stay planted")
    arrow(draw, (232, 287), (252, 315))
    _elbow_inset(draw, 88, t)


def _row_joints(shoulder, t):
    # The shoulder stays still; upper arm swings down to vertical beside the ribs.
    angle = math.radians(lerp(34, 0, t))
    elbow = _add(shoulder, (56 * math.sin(angle), 56 * math.cos(angle)))
    hand_y = 197
    hand_x = elbow[0] + math.sqrt(57**2 - (hand_y - elbow[1])**2)
    return elbow, (hand_x, hand_y)


def _square_inset(draw, side):
    x, y = 81, 87
    draw.rounded_rectangle(scaled((x, y, x + 145, y + 111)), radius=8,
                           fill=PANEL, outline=GUIDE_LIGHT, width=2)
    label(draw, (x + 10, y + 5), "Stay square")
    mid = x + 72
    polygon(draw, ((mid - 27, y + 48), (mid + 27, y + 48),
                   (mid + 18, y + 77), (mid - 18, y + 77)), SHIRT)
    head(draw, (mid, y + 38), facing=0)
    _dashed(draw, (mid - 38, y + 48), (mid + 38, y + 48), GUIDE, 2)
    _dashed(draw, (mid - 38, y + 78), (mid + 38, y + 78), GUIDE, 2)
    if side is not None:
        x = mid - 24 if side == 0 else mid + 24
        ellipse(draw, (x, y + 57), 6, 6, TRACK, INK)
        label(draw, (mid - 34, y + 85), "Right" if side == 0 else "Left")


def _row(draw, t, single_side):
    anchor = (498, 197)
    line(draw, ((anchor[0] + 8, 98), (anchor[0] + 8, 321)), SUPPORT, 13)
    line(draw, ((489, 197), (506, 197)), INK, 5)
    ellipse(draw, (498, 197), 6, 6, INK, ACCENT, 2)
    shoulder, hip, ankle = (289, 128), (288, 200), (291, 305)
    far_offset = (12, -9)
    elbow, hand = _row_joints(shoulder, t)
    _standing_feet(draw, ankle, hip)

    if single_side != 0:
        far_hand = _add(hand, far_offset)
        line(draw, (far_hand, anchor), BAND, 4)
        _arm(draw, _add(shoulder, far_offset), _add(elbow, far_offset), far_hand,
             far=True, marked=True)
    else:
        _arm(draw, _add(shoulder, far_offset), _add(shoulder, (7, 48)),
             _add(shoulder, (6, 94)), far=True)
    _side_torso(draw, hip, shoulder, (291, 110), (292, 97))
    _dashed(draw, _add(shoulder, (1, 6)), _add(hip, (1, 8)), GUIDE_LIGHT, 2)
    if single_side != 1:
        line(draw, (hand, anchor), BAND, 4)
        _arm(draw, shoulder, elbow, hand, marked=True)
    else:
        _arm(draw, shoulder, _add(shoulder, (-5, 52)), _add(shoulder, (-6, 98)))

    _square_inset(draw, single_side)
    label(draw, (406, 137), "Fixed waist-high anchor")
    arrow(draw, (496, 159), (498, 187))
    label(draw, (94, 247), "Stop elbow at your side")
    working_elbow = _add(elbow, far_offset) if single_side == 1 else elbow
    arrow(draw, (196, 242), _add(working_elbow, (-11, 6)))


def low_band_row(draw, t, _side):
    _row(draw, t, None)


def single_arm_band_row(draw, t, side):
    """Side 0 demonstrates the right (near) arm; side 1 demonstrates the left."""
    _row(draw, t, side)


def _rehab_stance(draw):
    right_shoulder, left_shoulder = (282, 145), (358, 145)
    for hip_x, knee_x, foot_x in ((304, 300, 297), (336, 340, 343)):
        line(draw, ((hip_x, 217), (knee_x, 267), (foot_x, 307)), PANTS, 23)
        line(draw, ((foot_x - 8, 316), (foot_x + 8, 316)), SHOE, 9)
    polygon(draw, (right_shoulder, (307, 135), (333, 135),
                   left_shoulder, (343, 218), (297, 218)), SHIRT)
    line(draw, ((307, 139), (333, 139)), SHIRT, 12)
    line(draw, ((320, 122), (320, 139)), SKIN, 15)
    return right_shoulder, left_shoulder


def shoulder_blade_set(draw, t, _side):
    right_shoulder, left_shoulder = _rehab_stance(draw)
    # Rear projection. Blades slide inward while shoulders stay level, below ears.
    _arm(draw, right_shoulder, (277 + 2 * t, 190), (278 + 2 * t, 228))
    _arm(draw, left_shoulder, (363 - 2 * t, 190), (362 - 2 * t, 228))
    ellipse(draw, (320, 108), 16, 20, SKIN)
    ellipse(draw, (320, 106), 16, 17, INK)
    _dashed(draw, (267, 142), (373, 142), GUIDE, 2)
    _dashed(draw, (320, 145), (320, 205), GUIDE_LIGHT, 2)
    for direction in (-1, 1):
        mid = (320 + direction * lerp(23, 15, t), 167)
        blade = (_add(mid, (13 * direction, -11)), _add(mid, (-6 * direction, -9)),
                 _add(mid, (-4 * direction, 16)), _add(mid, (1 * direction, 9)),
                 _add(mid, (13 * direction, -11)))
        line(draw, blade, GUIDE_LIGHT, 3)
        if t > 0.12:
            arrow(draw, (320 + direction * 54, 172), _add(mid, (7 * direction, 2)), BAND, 2)

    label(draw, (67, 111), "Shoulders stay level")
    arrow(draw, (220, 130), (264, 141))
    label(draw, (402, 163), "Small blade glide")
    arrow(draw, (400, 184), (357, 188))
    label(draw, (401, 223), "Hands stay relaxed")
    arrow(draw, (398, 241), (370, 230))


def shoulder_internal_rotation_hold(draw, t, _side):
    right_shoulder, left_shoulder = _rehab_stance(draw)
    head(draw, (320, 109), facing=0)
    # Facing the viewer: the working right arm is drawn on the viewer's left.
    right_elbow, right_wrist = (286, 187), (316, 185)
    left_elbow, left_wrist = (355, 199), (323, 186)
    polygon(draw, ((291, 171), (305, 173), (304, 195), (293, 192)), MAT)
    line(draw, ((294, 189), (302, 190)), GUIDE, 2)
    _arm(draw, left_shoulder, left_elbow, left_wrist)
    _arm(draw, right_shoulder, right_elbow, right_wrist, marked=True)
    line(draw, ((316, 187), (317, 175)), SKIN, 6)
    line(draw, ((324, 187), (322, 175)), SKIN_FAR, 6)
    ellipse(draw, (320, 184), 3, 3, TRACK, INK)

    label(draw, (67, 173), "Right elbow stays tucked")
    arrow(draw, (224, 197), (278, 187))
    label(draw, (409, 159), "Left hand meets pressure")
    arrow(draw, (399, 182), (330, 182))
    if t > 0.16:
        arrow(draw, (278, 227), (309, 227), BAND, 3)
        arrow(draw, (362, 227), (331, 227), BAND, 3)
        label(draw, (394, 219), "Press. Keep arms still.")
