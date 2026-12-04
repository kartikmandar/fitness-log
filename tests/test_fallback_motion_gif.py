"""Verify the shipped browser fallback keeps the authored loop and its size budget."""

from pathlib import Path
import struct
import unittest


DEMO_DIR = Path(__file__).resolve().parents[1] / "app/exercise-demos"


def blocks(data, position):
    chunks = []
    while length := data[position]:
        start = position + 1
        position = start + length
        chunks.append(data[start:position])
    return chunks, position + 1


def palette_size(flags):
    return 3 * (2 << (flags & 7)) if flags & 0x80 else 0


class FallbackMotionGifTest(unittest.TestCase):
    def assert_motion(self, clip, size, budget, frame_count, delay_hundredths, minimum_distinct_images):
        data = (DEMO_DIR / f"{clip}.gif").read_bytes()
        self.assertEqual(data[:6], b"GIF89a")
        self.assertEqual(struct.unpack_from("<HH", data, 6), size)
        self.assertLessEqual(len(data), budget)

        position = 13 + palette_size(data[10])
        delays, images, regions = [], set(), []
        next_delay, loop_count = None, None
        while data[position] != 0x3B:
            if data[position] == 0x21:
                kind = data[position + 1]
                chunks, position = blocks(data, position + 2)
                if kind == 0xF9:
                    self.assertEqual(len(chunks[0]), 4)
                    next_delay = struct.unpack_from("<H", chunks[0], 1)[0]
                elif kind == 0xFF and chunks[0] == b"NETSCAPE2.0":
                    loop_count = struct.unpack_from("<H", chunks[1], 1)[0]
            else:
                self.assertEqual(data[position], 0x2C)
                regions.append(struct.unpack_from("<4H", data, position + 1))
                image_data = position + 10 + palette_size(data[position + 9])
                _, end = blocks(data, image_data + 1)
                images.add(data[position:end])
                delays.append(next_delay)
                next_delay, position = None, end

        self.assertEqual(position, len(data) - 1)
        self.assertEqual(loop_count, 0, "The fallback keeps looping on screen")
        self.assertEqual(delays, [delay_hundredths] * frame_count)
        self.assertGreater(len(images), minimum_distinct_images, "The GIF carries the movement through the full loop")
        return regions

    def test_single_arm_row_retains_full_motion_in_the_online_gif(self):
        # Two sides and both handovers take twelve seconds.
        self.assert_motion("single-arm-band-row", (448, 287), 178_672, 150, 8, 80)

    def test_standing_fallbacks_retain_the_four_second_authored_loop(self):
        for clip, budget in (("shallow-wall-push-up", 190_292), ("hip-hinge", 168_481)):
            with self.subTest(clip=clip):
                self.assert_motion(clip, (512, 328), budget, 80, 5, 50)

    def test_floor_push_up_shows_the_descent_and_press_in_both_views(self):
        regions = self.assert_motion("floor-push-up", (448, 287), 294_912, 80, 5, 50)
        for phase, motion, direction in (("lower", regions[9:38], 1), ("press", regions[47:72], -1)):
            with self.subTest(phase=phase):
                # Pose changes reach the Foot end inset and the large Side view below it.
                self.assertTrue(all(x < 100 and 30 < y < 70 and x + width > 340 and y + height > 205
                                    for x, y, width, height in motion))
                right_edges = [x + width for x, _, width, _ in motion]
                self.assertGreater(direction * (right_edges[-1] - right_edges[0]), 35)
        for first, last in ((1, 8), (39, 46), (73, 80)):
            self.assertTrue(all(width == height == 1 for _, _, width, height in regions[first:last]))

    def test_kickstand_hinge_shows_both_leads_and_two_step_transfers(self):
        regions = self.assert_motion("kickstand-hip-hinge", (400, 256), 540_672, 150, 8, 115)
        for lead, offset, direction in (("right", 0, 1), ("left", 75, -1)):
            with self.subTest(lead=lead):
                # The two steps change both views down to the shoes. Between them only the weight shift moves.
                for first, last in ((47, 56), (63, 73)):
                    self.assertTrue(all(x < 200 < x + width and y + height > 232
                                        for x, y, width, height in regions[offset + first:offset + last]))
                transfer = regions[offset + 57:offset + 62]
                self.assertTrue(all(x < 200 < x + width and y + height <= 230 for x, y, width, height in transfer))
                self.assertGreater(direction * (transfer[-1][0] - transfer[0][0]), 5)
                for first, last in ((25, 29), (73, 75)):
                    self.assertTrue(all(width == height == 1
                                        for _, _, width, height in regions[offset + first:offset + last]))

    def test_bridges_show_both_views_and_preserve_the_two_second_top(self):
        for clip, frame_count in (("glute-bridge", 112), ("glute-bridge-band", 120)):
            with self.subTest(clip=clip):
                regions = self.assert_motion(clip, (448, 287), 225_280, frame_count, 5, 55)
                # The changing pose reaches both panels during the raise and lower, below the captions.
                for first, last in ((9, 38), (79, 104)):
                    self.assertTrue(all(x < 224 < x + width and y > 24 and height > 6
                                        for x, y, width, height in regions[first:last]))
                for first, last in ((39, 78), (106, frame_count)):
                    self.assertTrue(all(width == height == 1 for _, _, width, height in regions[first:last]))

    def test_two_leg_calf_raise_shows_the_rise_and_return_in_both_views(self):
        regions = self.assert_motion("double-leg-calf-raise", (512, 328), 245_760, 80, 5, 55)
        for first, last in ((9, 38), (47, 72)):
            self.assertTrue(all(x < 256 < x + width and y > 24 and height > 6
                                for x, y, width, height in regions[first:last]))
        for first, last in ((39, 46), (74, 80)):
            self.assertTrue(all(width == height == 1 for _, _, width, height in regions[first:last]))

    def test_sideways_leg_lifts_shift_weight_then_show_both_holds(self):
        for clip, budget in (("supported-hip-abduction", 276_012), ("supported-hip-abduction-band", 308_738)):
            with self.subTest(clip=clip):
                regions = self.assert_motion(clip, (448, 287), budget, 200, 5, 160)
                # The upper body moves during the shift. Afterward the moving pixels begin around the legs.
                for offset in (0, 100):
                    self.assertTrue(all(35 < y < 55 and height > 190 for _, y, _, height in regions[offset + 11:offset + 18]))
                    self.assertTrue(all(y > 145 and height > 65 for _, y, _, height in regions[offset + 27:offset + 42]))
                    self.assertTrue(all(width == height == 1 for _, _, width, height in regions[offset + 51:offset + 57]))
                self.assertLessEqual(min(x for x, _, _, _ in regions[43:49]), 155)
                self.assertGreaterEqual(max(x + width for x, _, width, _ in regions[143:149]), 249)

    def test_alternating_heel_slide_shows_both_strokes_and_returns(self):
        regions = self.assert_motion("supine-heel-slide", (448, 287), 186_662, 160, 5, 100)
        overhead_lanes = []
        for side, offset in (("right", 0), ("left", 80)):
            with self.subTest(side=side):
                # Ignore phase text. A delta that reaches the Side panel must start in the moving Overhead lane.
                slide = [(x, y) for x, y, _, height in regions[offset + 8:offset + 38] if 30 < y < 130 and y + height > 240]
                returning = [x for x, y, _, height in regions[offset + 46:offset + 72] if 30 < y < 130 and y + height > 240]
                self.assertGreaterEqual(len(slide), 20)
                self.assertGreaterEqual(len(returning), 15)
                self.assertGreater(slide[0][0] - slide[-1][0], 25)
                self.assertGreater(returning[-1] - returning[0], 25)
                overhead_lanes.append(min(y for _, y in slide))
        self.assertGreater(overhead_lanes[0] - overhead_lanes[1], 25)

    def test_right_heel_slide_shows_the_working_leg_in_both_views(self):
        regions = self.assert_motion("knee-warmup-slide", (448, 287), 147_456, 80, 5, 50)
        # Between caption changes, only the working lane moves in Overhead and the same leg moves in Side.
        for first, last in ((9, 38), (47, 72)):
            self.assertTrue(all(84 < y < 120 and y + height > 250 for _, y, _, height in regions[first:last]))
        self.assertGreater(regions[37][0] - regions[9][0], 12)
        self.assertGreater(regions[47][0] - regions[71][0], 15)
        for first, last in ((1, 8), (39, 46), (73, 80)):
            self.assertTrue(all(width == height == 1 for _, _, width, height in regions[first:last]))

    def test_alternating_march_shows_and_holds_both_lifts(self):
        regions = self.assert_motion("supine-march", (448, 287), 167_476, 160, 5, 80)
        overhead_lanes = []
        for side, offset in (("right", 0), ("left", 80)):
            with self.subTest(side=side):
                # The moving leg changes one Overhead lane and the corresponding sole in the Side panel.
                lifted = [y for _, y, _, height in regions[offset + 8:offset + 28] if 30 < y < 130 and y + height > 240]
                lowered = [y for _, y, _, height in regions[offset + 48:offset + 72] if 30 < y < 130 and y + height > 240]
                self.assertGreaterEqual(len(lifted), 12)
                self.assertGreaterEqual(len(lowered), 12)
                self.assertAlmostEqual(min(lifted), min(lowered), delta=3)
                # After the hold caption appears, the held pose does not change until lowering starts.
                hold = regions[offset + 29:offset + 48]
                self.assertTrue(all(width == height == 1 for _, _, width, height in hold))
                overhead_lanes.append(min(lifted))
        self.assertGreater(overhead_lanes[0] - overhead_lanes[1], 25)

    def test_quad_hold_shows_the_press_and_release_in_both_views(self):
        regions = self.assert_motion("quad-set", (448, 287), 57_344, 160, 5, 35)
        for first, last in ((10, 28), (129, 147)):
            both_views = [rect for rect in regions[first:last] if rect[1] < 123 and rect[1] + rect[3] > 175]
            self.assertGreaterEqual(len(both_views), 15)
        # Exclude the frame where the caption changes at the start of the five-second hold.
        self.assertTrue(all(width == height == 1 for _, _, width, height in regions[29:128]))
        self.assertTrue(all(width == height == 1 for _, _, width, height in regions[148:160]))

    def test_inward_press_moves_the_supporting_arm_and_holds_it_in_place(self):
        regions = self.assert_motion("shoulder-internal-rotation-hold", (448, 287), 122_880, 146, 5, 30)
        approach = [x for x, y, _, height in regions[8:23] if y > 115 and height > 80]
        release = [x for x, y, _, height in regions[124:139] if y > 115 and height > 80]
        self.assertGreaterEqual(len(approach), 13)
        self.assertGreaterEqual(len(release), 13)
        self.assertGreater(approach[0] - approach[-1], 20)
        self.assertGreater(release[-1] - release[0], 20)
        self.assertTrue(all(width == height == 1 for _, _, width, height in regions[25:123]))

    def test_shoulder_blade_set_shows_the_bilateral_draw_and_release(self):
        regions = self.assert_motion("shoulder-blade-set", (448, 287), 122_880, 160, 5, 30)
        for first, last in ((10, 27), (128, 147)):
            bilateral = [rect for rect in regions[first:last]
                         if rect[0] < 224 < rect[0] + rect[2] and 100 < rect[1] < 175 and rect[3] > 90]
            self.assertGreaterEqual(len(bilateral), 15)
        self.assertTrue(all(width == height == 1 for _, _, width, height in regions[29:127]))

    def test_authored_setup_stills_have_the_same_dimensions_as_the_animations(self):
        stills = {
            "floor-push-up": ((448, 287), 8_192),
            "kickstand-hip-hinge": ((400, 256), 8_192),
            "knee-warmup-slide": ((448, 287), 12_288),
            "shoulder-internal-rotation-hold": ((448, 287), 12_288),
            "shoulder-blade-set": ((448, 287), 12_288),
        }
        for clip, (size, budget) in stills.items():
            with self.subTest(clip=clip):
                still = (DEMO_DIR / f"{clip}-still.webp").read_bytes()
                self.assertEqual(still[:4], b"RIFF")
                self.assertEqual(still[8:16], b"WEBPVP8 ")
                self.assertEqual(still[23:26], b"\x9d\x01\x2a")
                self.assertEqual(struct.unpack_from("<HH", still, 26), size)
                self.assertLessEqual(len(still), budget)

    def test_dead_bug_shows_both_heel_hovers_and_returns(self):
        regions = self.assert_motion("arms-down-dead-bug", (448, 287), 227_860, 160, 5, 100)
        for side, offset in (("right", 0), ("left", 80)):
            with self.subTest(side=side):
                # The heel moves toward the foot of the mat as it lowers, then follows the path back.
                lower = [x for x, y, _, height in regions[offset + 8:offset + 38] if y > 40 and height > 30]
                returning = [x for x, y, _, height in regions[offset + 46:offset + 72] if y > 40 and height > 30]
                self.assertGreaterEqual(len(lower), 23)
                self.assertGreaterEqual(len(returning), 20)
                self.assertGreater(lower[0] - lower[-1], 35)
                self.assertGreater(returning[-1] - returning[0], 35)
                hold = regions[offset + 39:offset + 46]
                self.assertTrue(all(width == height == 1 for _, _, width, height in hold))

    def test_short_curl_up_shows_shoulders_rise_and_lower_above_the_planted_feet(self):
        regions = self.assert_motion("short-curl-up", (512, 328), 174_080, 80, 5, 50)
        curl = [(x, y) for x, y, _, height in regions[8:38] if y > 40 and height > 25]
        lower = [(x, y) for x, y, _, height in regions[46:72] if y > 40 and height > 25]
        self.assertGreaterEqual(len(curl), 23)
        self.assertGreaterEqual(len(lower), 20)
        self.assertGreater(curl[0][1] - curl[-1][1], 20)
        self.assertGreater(lower[-1][1] - lower[0][1], 20)
        self.assertTrue(all(x > 175 for x, _ in curl + lower), "The foot end stays still")
