import json
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools/motion"
sys.path.insert(0, str(TOOLS))

from assemble_band_terminal_knee_extension import scene_nodes, unpack_default_squat
import verify_alternating_forward_lunge
import verify_band_pull_apart
import verify_band_assisted_pull_up
import verify_band_row
import verify_band_terminal_knee_extension
import verify_barbell_hip_thrust
import verify_barbell_overhead_press
import verify_barbell_rdl
import verify_bent_over_two_dumbbell_row
import verify_bird_dog
import verify_bodyweight_bulgarian_split_squat
import verify_bodyweight_split_squat
import verify_bodyweight_squat
import verify_cable_lat_pulldown
import verify_cable_pallof_press
import verify_calf_raise
import verify_chair_rise
import verify_conventional_deadlift
import verify_curl_up
import verify_dead_bug
import verify_dumbbell_bench_press
import verify_dumbbell_biceps_curl
import verify_dumbbell_floor_press
import verify_dumbbell_goblet_squat
import verify_dumbbell_lateral_raise
import verify_dumbbell_rdl
import verify_dumbbell_split_squat
import verify_flat_barbell_bench_press
import verify_forearm_plank
import verify_glute_bridge
import verify_glute_bridge_band
import verify_glute_bridge_march
import verify_hanging_knee_raise
import verify_hanging_leg_raise
import verify_heel_slide
import verify_high_bar_back_squat
import verify_high_plank
import verify_hinge
import verify_hip_abduction
import verify_hip_abduction_band
import verify_incline_push_up
import verify_inverted_row
import verify_kettlebell_swing
import verify_kickstand_hinge
import verify_kneeling_band_lat_pulldown
import verify_knee_push_up
import verify_low_platform_step_up
import verify_forward_step_down_heel_tap
import verify_lying_leg_raise
import verify_machine_back_extension
import verify_machine_chest_press
import verify_machine_leg_press
import verify_machine_seated_knee
import verify_mountain_climbers
import verify_negative_pull_up
import verify_parallel_bar_dips
import verify_pike_push_up
import verify_prone_ywt_raises
import verify_pull_up
import verify_pushup
import verify_quad_set
import verify_resistance_band_face_pull
import verify_reverse_lunge
import verify_reverse_snow_angel
import verify_scapular_pull_up
import verify_seated_cable_row
import verify_shoulder_blade_set
import verify_shoulder_press
import verify_side_lunge
import verify_single_leg_romanian_deadlift
import verify_side_plank
import verify_single_arm_row
import verify_single_arm_dumbbell_row
import verify_single_leg_calf_raise
import verify_single_leg_glute_bridge
import verify_standard_skipping
import verify_standing_anti_rotation_hold
import verify_standing_machine_calf_raise
import verify_supine_heel_slide
import verify_supine_march
import verify_wall_pushup
import verify_wall_sit
from verify_pushup import Asset


class DetailedPushupTests(unittest.TestCase):
    def test_blended_skin_planted_hands_and_committed_framing(self):
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verify_pushup.verify(verify_pushup.DEFAULT, bounds)
            actual = json.loads(bounds.read_text())
            framing = json.loads((TOOLS / "camera-bounds.json").read_text())

        self.assertEqual(actual, framing)
        self.assertEqual(result["continuousJointRegions"], 12)
        self.assertGreater(result["weightedVertices"], 600)
        width, depth = result["palmContactSpanMm"]
        self.assertGreater(width, 70)
        self.assertGreater(depth, 95)


class DetailedPullupTests(unittest.TestCase):
    def test_closed_grip_clears_the_bar_and_matches_both_camera_frames(self):
        with TemporaryDirectory() as directory:
            full = Path(directory) / "full.json"
            grip = Path(directory) / "grip.json"
            result = verify_pull_up.verify(verify_pull_up.DEFAULT, full, grip)
            self.assertEqual(full.read_bytes(), (TOOLS / "pull-up-camera-bounds.json").read_bytes())
            self.assertEqual(grip.read_bytes(), (TOOLS / "pull-up-grip-bounds.json").read_bytes())
        self.assertGreater(result["minimumGripFaceClearanceMm"], 0)
        self.assertLess(result["maxGripGapMm"], 1)
        self.assertGreater(result["wrappedContactVertices"], 200)
        self.assertGreater(result["barClearanceAtHoldMm"], 12)

    def test_axis_distance_checks_the_triangle_surface_between_vertices(self):
        self.assertEqual(verify_pull_up.triangle_axis_distance(((1, -1), (1, 1), (3, 0))), 1)
        self.assertEqual(verify_pull_up.triangle_axis_distance(((1, 0), (-1, 1), (-1, -1))), 0)


class DetailedBandAssistedPullupTests(unittest.TestCase):
    def test_single_foot_support_fixed_hitch_and_committed_framing(self):
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verify_band_assisted_pull_up.verify(verify_band_assisted_pull_up.DEFAULT, bounds)
            self.assertEqual(bounds.read_bytes(), (TOOLS / "band-assisted-pull-up-camera-bounds.json").read_bytes())

        self.assertEqual(result["samples"], 331)
        self.assertGreater(result["closedGripVertices"], 200)
        self.assertGreater(result["elbowAngles"][0], 175)
        self.assertLess(result["maxHitchDriftMm"], .01)
        self.assertLess(result["maxSoleBandDriftMm"], .01)
        self.assertGreater(min(result["strapShorteningMm"]), 600)
        self.assertGreater(result["threeQuarterRackClearVertices"], 7_000)
        self.assertGreater(result["threeQuarterMinimumFootSeparationMm"], 75)


class DetailedHipHingeTests(unittest.TestCase):
    def test_articulation_and_committed_camera_framing(self):
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verify_hinge.verify(verify_hinge.DEFAULT, bounds)
            actual = json.loads(bounds.read_text())
            expected = json.loads((TOOLS / "hip-hinge-camera-bounds.json").read_text())

        self.assertEqual(actual, expected)
        self.assertEqual(result["animationSamples"], 121)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertLess(result["footAnchorDriftMm"], 1)
        self.assertGreater(min(min(patch) for patch in result["heelAndForefootContactAreasMm2"].values()), 500)
        self.assertGreater(result["peakHipRetreatCm"], 2 * result["maximumKneeTravelCm"])
        self.assertEqual(result["topAndPeakKneeFlexionDegrees"]["R"], result["topAndPeakKneeFlexionDegrees"]["L"])


class DetailedShoulderPressTests(unittest.TestCase):
    def test_isometric_contact_and_committed_camera_framing(self):
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verify_shoulder_press.verify(verify_shoulder_press.DEFAULT, bounds)
            actual = json.loads(bounds.read_text())
            expected = json.loads((TOOLS / "shoulder-press-camera-bounds.json").read_text())

        self.assertEqual(actual, expected)
        self.assertEqual(result["animationSamples"], 220)
        self.assertEqual(result["holdSeconds"], 5)
        self.assertGreater(result["minimumCameraClearanceMm"], 35)
        self.assertLess(result["rightArmAndTorsoDriftMm"], 1)
        self.assertGreater(result["leftWristApproachMm"], 80)
        self.assertGreaterEqual(result["palmGapMm"], 0)
        self.assertLess(result["palmGapMm"], 4)
        self.assertGreaterEqual(result["minimumLoopPalmGapMm"], 0)
        self.assertGreater(result["releasedPalmGapMm"], 80)
        self.assertGreater(result["nearContactAreaMm2"], 100)
        self.assertGreater(result["upperBodyWeightedVertices"], 350)
        effort = result["effortGeometry"]
        self.assertLess(effort["contactAnchorGapMm"], 3)
        self.assertGreater(effort["nearContactPatchMm2"], 100)
        self.assertGreater(effort["inwardDirectionAlignment"], .998)
        self.assertGreater(effort["viewProjectionRatio"]["front"], .8)
        self.assertLess(effort["viewProjectionRatio"]["side"], .20)
        self.assertLess(effort["viewProjectionRatio"]["extra"], .32)

    def test_projected_contact_detects_crossing_between_vertices(self):
        first = ((0, 0, 0), (0, 2, 0), (0, 0, 2))
        other = ((1, 1, -1), (-1, 2, 1), (1, -1, 1))
        left = verify_shoulder_press.project_faces([first])
        crossing = verify_shoulder_press.project_faces([other])
        # The limiting point is on the clipped edge y + z = 2, outside
        # the other triangle's original vertices.
        self.assertAlmostEqual(verify_shoulder_press.measured_palm_gap(left, crossing), -1 / 3)
        spaced = verify_shoulder_press.project_faces([tuple((x + 2, y, z) for x, y, z in other)])
        self.assertAlmostEqual(verify_shoulder_press.measured_palm_gap(left, spaced), 5 / 3)


class DetailedHeelSlideTests(unittest.TestCase):
    def test_sliding_heel_contact_and_committed_camera_framing(self):
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verify_heel_slide.verify(verify_heel_slide.DEFAULT, bounds)
            actual = json.loads(bounds.read_text())
            expected = json.loads((TOOLS / "heel-slide-camera-bounds.json").read_text())

        self.assertEqual(actual, expected)
        self.assertEqual(set(actual), {"front", "side", "extra"})
        self.assertEqual(result["cameraNodes"][-1], "Front · foot end")
        self.assertLess(result["gzipBytes"], 150 * 1024)
        self.assertEqual(result["contactSamples"], 241)
        self.assertLess(result["heelClearanceMm"], 1)
        self.assertLess(result["lateralDriftMm"], 1)
        self.assertLess(result["pelvisAndNonworkingSideDriftMm"], 1)
        self.assertLess(result["pelvicMeshDriftMm"], 1)
        self.assertLess(result["pelvicMeshClearanceMm"], 2.5)
        self.assertGreaterEqual(result["leastBlendedSkinClearanceMm"], 0)
        self.assertGreater(result["weightedVertices"], 700)


class DetailedGluteBridgeTests(unittest.TestCase):
    def test_mat_contacts_and_committed_camera_framing(self):
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verify_glute_bridge.verify(verify_glute_bridge.DEFAULT, bounds)
            actual = json.loads(bounds.read_text())
            expected = json.loads((TOOLS / "glute-bridge-camera-bounds.json").read_text())

        self.assertEqual(actual, expected)
        self.assertEqual(result["animationSamples"], 169)
        self.assertEqual(result["contactSamples"], 337)
        self.assertEqual(result["holdSeconds"], 2)
        self.assertEqual(result["resetHoldSeconds"], .4)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertGreater(result["weightedFloorClearanceMm"], 0)
        self.assertLess(result["weightedHoldDriftMm"], 1)
        self.assertGreater(result["peakHipRiseMm"], 140)
        for contact in ("heelAndForefootClearanceMm", "heelAndForefootDriftMm", "upperBackClearanceMm",
                        "headClearanceMm", "headDriftMm", "lateralKneeDriftMm"):
            self.assertLess(result[contact], 1, contact)


class DetailedCalfRaiseTests(unittest.TestCase):
    def test_articulated_shoes_counter_and_committed_camera_framing(self):
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verify_calf_raise.verify(verify_calf_raise.DEFAULT, bounds)
            actual = json.loads(bounds.read_text())
            expected = json.loads((TOOLS / "calf-raise-camera-bounds.json").read_text())

        self.assertEqual(actual, expected)
        self.assertEqual(result["contactSamples"], 241)
        self.assertGreater(result["heelRiseMm"], 70)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertGreater(result["counterFingertipSpanMm"], 40)
        for contact in ("forefootFloorClearanceMm", "forefootDriftMm", "shoePivotGapMm",
                        "forefootMeshPatchGapMm", "forefootMeshPatchDriftMm",
                        "counterHandClearanceMm", "counterHandDriftMm", "kneeLateralDriftMm"):
            self.assertLess(result[contact], 1, contact)

    def test_shared_single_leg_action_plants_forefoot_and_lifts_free_shoe(self):
        candidate = verify_single_leg_calf_raise.DEFAULT
        with self.assertRaisesRegex(AssertionError, "Expected one animation"):
            verify_pushup.load_repetition(candidate, verify_calf_raise.MOTION_ID)
        with self.assertRaisesRegex(AssertionError, "Wrong motion animation"):
            verify_pushup.load_repetition(candidate, verify_calf_raise.MOTION_ID,
                                          animation_name=verify_calf_raise.SINGLE_ACTION,
                                          expected_animations=verify_calf_raise.SHARED_ACTIONS)
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verify_single_leg_calf_raise.verify(candidate, bounds)
            actual = json.loads(bounds.read_text())
            expected = json.loads((TOOLS / "single-leg-calf-raise-camera-bounds.json").read_text())

        self.assertEqual(actual, expected)
        self.assertEqual(result["selectedAction"], verify_calf_raise.SINGLE_ACTION)
        self.assertEqual(result["preservedAction"], verify_calf_raise.DOUBLE_ACTION)
        self.assertEqual(result["animationSamples"], 193)
        self.assertEqual(result["contactSamples"], 769)
        self.assertGreater(result["stanceHeelRiseMm"], 70)
        self.assertGreater(result["minimumFreeShoeClearanceMm"], 35)
        self.assertGreater(result["minimumStanceContactAreaMm2"], 500)
        self.assertLess(result["kneeFlexionDegrees"][1], 13)
        self.assertLess(result["kneeLateralDriftMm"], 10)
        self.assertLess(result["kneeFrontalTrackingErrorMm"], 20)
        self.assertEqual(set(result["cameraVisibility"]), {"front", "side", "extra"})
        for contact in ("stanceForefootFloorClearanceMm", "stanceForefootDriftMm", "shoePivotGapMm",
                        "freeFootReplantDriftMm", "counterFingertipDriftMm"):
            self.assertLess(result[contact], 1, contact)

    def test_standing_machine_calf_raise_forefoot_pads_and_load(self):
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verify_standing_machine_calf_raise.verify(verify_standing_machine_calf_raise.DEFAULT, bounds)
            self.assertEqual(json.loads(bounds.read_text()),
                             json.loads((TOOLS / "standing-machine-calf-raise-camera-bounds.json").read_text()))

        self.assertEqual(result["animationSamples"], 289)
        self.assertEqual(result["contactSamples"], 577)
        self.assertGreater(min(result["heelRiseMm"].values()), 80)
        self.assertGreater(result["minimumForefootContactAreaMm2"], 1500)
        self.assertGreater(result["minimumShoulderContactAreaMm2"], 100)
        self.assertAlmostEqual(result["carriageRiseMm"], result["stackRiseMm"], delta=1)
        for metric in ("maximumForefootDriftMm", "maximumPadToShoulderTravelErrorMm", "maximumGripToHandleGapMm",
                       "maximumGripDriftMm", "maximumCableEndGapMm", "cableLengthVariationMm"):
            self.assertLess(result[metric], 1, metric)


class DetailedChairRiseTests(unittest.TestCase):
    def test_planted_feet_seat_and_committed_camera_framing(self):
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verify_chair_rise.verify(verify_chair_rise.DEFAULT, bounds)
            actual = json.loads(bounds.read_text())
            expected = json.loads((TOOLS / "chair-rise-camera-bounds.json").read_text())

        self.assertEqual(actual, expected)
        self.assertEqual(result["animationSamples"], 181)
        self.assertEqual(result["contactSamples"], 361)
        self.assertGreater(result["peakHipRiseMm"], 250)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertGreater(min(min(patch) for patch in result["heelAndForefootContactAreasMm2"].values()), 500)
        for contact in ("footFloorClearanceMm", "footDriftMm", "seatContactClearanceMm",
                        "maximumSeatPenetrationMm", "kneeLateralDriftMm"):
            self.assertLess(result[contact], 1, contact)


class DetailedBandRowTests(unittest.TestCase):
    def test_band_attachment_torso_stop_and_committed_camera_framing(self):
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verify_band_row.verify(verify_band_row.DEFAULT, bounds)
            actual = json.loads(bounds.read_text())
            expected = json.loads((TOOLS / "band-row-camera-bounds.json").read_text())

        self.assertEqual(actual, expected)
        self.assertEqual(result["contactSamples"], 241)
        self.assertGreater(result["bandSpanIncreaseMm"], 150)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertGreater(min(result["bandExitFromFistMm"]), 10)
        self.assertLess(result["elbowForwardOffsetAtStopMm"], 7)
        for contact in ("bandAnchorGapMm", "bandGripGapMm", "footFloorClearanceMm",
                        "torsoMaximumDriftMm", "kneeLateralDriftMm"):
            self.assertLess(result[contact], 1, contact)


class DetailedDeadBugTests(unittest.TestCase):
    def test_alternating_heel_hover_and_committed_camera_framing(self):
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verify_dead_bug.verify(verify_dead_bug.DEFAULT, bounds)
            actual = json.loads(bounds.read_text())
            expected = json.loads((TOOLS / "dead-bug-camera-bounds.json").read_text())

        self.assertEqual(actual, expected)
        self.assertEqual(result["animationSamples"], 241)
        self.assertEqual(result["contactSamples"], 481)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertEqual(result["heelHoverMm"]["R"], result["heelHoverMm"]["L"])
        self.assertGreater(result["heelHoverMm"]["R"], 15)
        for contact in ("maximumTorsoAndArmsDriftMm", "maximumInactiveLegDriftMm",
                        "maximumKneeLateralDriftMm", "maximumMatContactClearanceMm"):
            self.assertLess(result[contact], 1, contact)


class DetailedCurlUpTests(unittest.TestCase):
    def test_articulated_torso_and_committed_camera_framing(self):
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verify_curl_up.verify(verify_curl_up.DEFAULT, bounds)
            actual = json.loads(bounds.read_text())
            expected = json.loads((TOOLS / "curl-up-camera-bounds.json").read_text())

        self.assertEqual(actual, expected)
        self.assertEqual(result["contactSamples"], 241)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertGreaterEqual(result["connectedTorsoTriangles"], 32)
        self.assertGreater(result["peakUpperBackClearanceMm"], 50)
        self.assertLess(result["neckDeviationDegrees"], 4)
        for contact in ("anchorsMaxClearanceMm", "maximumSoleClearanceMm", "lowerBackContactGapMm", "pelvisDriftMm", "lumbarDriftMm"):
            self.assertLess(result[contact], 1, contact)


class DetailedKickstandHingeTests(unittest.TestCase):
    def test_mirrored_hinges_steps_and_committed_camera_framing(self):
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verify_kickstand_hinge.verify(verify_kickstand_hinge.DEFAULT, bounds)
            actual = json.loads(bounds.read_text())
            expected = json.loads((TOOLS / "kickstand-hinge-camera-bounds.json").read_text())

        self.assertEqual(actual, expected)
        self.assertEqual(result["animationSamples"], 361)
        self.assertEqual(result["contactSamples"], 721)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertGreater(result["rearHeelClearanceMm"], 70)
        self.assertEqual(result["peakHipRetreatMm"]["R"], result["peakHipRetreatMm"]["L"])
        self.assertEqual(result["setupAndPeakLeadKneeDegrees"]["R"], result["setupAndPeakLeadKneeDegrees"]["L"])
        self.assertGreater(min(result["peakStepLiftMm"].values()), 53)
        for contact in ("stanceSurfaceClearanceMm", "stanceDriftMm", "shoePivotGapMm",
                        "stanceMeshPatchClearanceMm", "stanceMeshPatchDriftMm"):
            self.assertLess(result[contact], 1, contact)


class DetailedSingleArmRowTests(unittest.TestCase):
    def test_grip_handoffs_and_committed_camera_framing(self):
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verify_single_arm_row.verify(verify_single_arm_row.DEFAULT, bounds)
            actual = json.loads(bounds.read_text())
            expected = json.loads((TOOLS / "single-arm-row-camera-bounds.json").read_text())

        self.assertEqual(actual, expected)
        self.assertEqual(result["animationSamples"], 361)
        self.assertEqual(result["contactSamples"], 721)
        self.assertEqual(result["handTransfers"], 2)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertGreater(result["minimumSharedHandleContactMm"], 10)
        self.assertGreater(result["minimumHandoverViewClearanceMm"], 55)
        # Preserve aff7f50's exact raw geometry, skin and animation data,
        # plus all JSON other than camera poses, names and framing.
        self.assertEqual(result["geometryAndAnimationSha256"], "24d1110c72867f3cd1fb216fc9722f96ec3670d2c759fbfc86b6c5e222de7903")
        self.assertEqual(result["nonCameraSceneSha256"], "5a2ceeae5d30a64ade2f008b4b4de02c158279423f0b2c8d90861c071036953d")
        self.assertEqual(set(actual), {"front", "side", "extra"})
        self.assertGreater(min(result["cameraMarginMm"].values()), 35)
        for side, stages in result["workingElbowVisibility"].items():
            for stage, counts in stages.items():
                self.assertGreaterEqual(counts["visible"], 12, (side, stage))
                self.assertEqual(counts["anchorObstructed"], 0, (side, stage))
        self.assertEqual(result["bandSpanIncreaseMm"]["R"], result["bandSpanIncreaseMm"]["L"])
        self.assertEqual(result["elbowForwardOffsetAtStopMm"]["R"], result["elbowForwardOffsetAtStopMm"]["L"])
        for contact in ("bandAnchorGapMm", "workingGripGapMm", "inactiveArmDriftMm",
                        "footFloorClearanceMm", "torsoMaximumDriftMm"):
            self.assertLess(result[contact], 1, contact)


class DetailedBandedGluteBridgeTests(unittest.TestCase):
    def test_closed_band_hold_and_committed_camera_framing(self):
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verify_glute_bridge_band.verify(verify_glute_bridge_band.DEFAULT, bounds)
            actual = json.loads(bounds.read_text())
            expected = json.loads((TOOLS / "glute-bridge-band-camera-bounds.json").read_text())

        self.assertEqual(actual, expected)
        self.assertEqual(result["animationSamples"], 181)
        self.assertEqual(result["contactSamples"], 361)
        self.assertEqual(result["bandTriangles"], 144)
        self.assertEqual(result["holdSeconds"], 2)
        self.assertEqual(result["resetHoldSeconds"], .8)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertGreater(result["weightedFloorClearanceMm"], 0)
        self.assertLess(result["weightedHoldDriftMm"], 1)
        self.assertGreater(result["innerBandGarmentClearanceMm"], 1)
        for contact in ("kneeSpacingDriftMm", "bandSpacingDriftMm", "heelAndForefootClearanceMm", "upperBackClearanceMm"):
            self.assertLess(result[contact], 1, contact)


class DetailedSupportedHipAbductionTests(unittest.TestCase):
    def test_planted_support_mirrored_lifts_and_framing(self):
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verify_hip_abduction.verify(verify_hip_abduction.DEFAULT, bounds)
            actual = json.loads(bounds.read_text())
            expected = json.loads((TOOLS / "hip-abduction-camera-bounds.json").read_text())

        self.assertEqual(actual, expected)
        self.assertEqual(result["animationSamples"], 301)
        self.assertEqual(result["contactSamples"], 601)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertGreater(result["counterFingertipSpanMm"], 40)
        self.assertEqual(result["peakSidewaysTravelMm"]["R"], result["peakSidewaysTravelMm"]["L"])
        self.assertGreater(min(result["peakSoleLiftMm"].values()), 40)
        for contact in ("stanceSoleClearanceMm", "stanceSoleDriftMm", "counterHandDriftMm", "maximumHipHeightDifferenceMm"):
            self.assertLess(result[contact], 1, contact)


class DetailedQuadSetTests(unittest.TestCase):
    def test_isometric_hold_and_actual_towel_deformation(self):
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verify_quad_set.verify(verify_quad_set.DEFAULT, bounds)
            actual = json.loads(bounds.read_text())
            expected = json.loads((TOOLS / "quad-set-camera-bounds.json").read_text())

        self.assertEqual(actual, expected)
        self.assertEqual(set(actual), {"front", "side", "extra"})
        self.assertEqual(result["cameraNodes"][-1], "Front · foot end")
        self.assertLess(result["gzipBytes"], 150 * 1024)
        self.assertEqual(result["animationSamples"], 241)
        self.assertEqual(result["contactSamples"], 481)
        self.assertEqual(result["holdSeconds"], 5)
        self.assertAlmostEqual(result["kneeDropMm"], result["towelCompressionMm"], places=2)
        self.assertGreater(result["rightThighContourMm"], 3)
        self.assertLess(max(map(abs, result["towelSurfaceContactGapMm"])), 1)
        for contact in ("bodyDriftMm", "heelClearanceMm", "heelDriftMm"):
            self.assertLess(result[contact], 1, contact)


class DetailedWallPushupTests(unittest.TestCase):
    def test_fixed_palms_and_soles_in_short_press(self):
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verify_wall_pushup.verify(verify_wall_pushup.DEFAULT, bounds)
            self.assertEqual(json.loads(bounds.read_text()),
                             json.loads((TOOLS / "wall-pushup-camera-bounds.json").read_text()))

        self.assertEqual(result["contactSamples"], 241)
        self.assertGreater(result["wholeBodyAdvanceMm"], 60)
        self.assertGreater(result["minimumFaceClearanceMm"], 75)
        self.assertGreater(result["weightedVertices"], 450)
        self.assertGreaterEqual(result["minimumWallSurfaceClearanceMm"], 0)
        for contact in ("greatestPalmWallGapMm", "greatestPalmDriftMm", "greatestSoleFloorGapMm", "greatestSoleDriftMm"):
            self.assertLess(result[contact], 1, contact)


class DetailedContactMotionTests(unittest.TestCase):
    def verify_framing(self, verifier, framing):
        with TemporaryDirectory() as directory:
            bounds = Path(directory) / "camera-bounds.json"
            result = verifier.verify(verifier.DEFAULT, bounds)
            self.assertEqual(json.loads(bounds.read_text()), json.loads((TOOLS / framing).read_text()))
            return result

    def test_alternating_forward_lunge_foot_contacts_and_mirrored_repetitions(self):
        result = self.verify_framing(verify_alternating_forward_lunge, "forward-lunge-camera-bounds.json")
        self.assertEqual(result["animationSamples"], 481)
        self.assertEqual(result["contactSamples"], 961)
        self.assertLess(result["maximumMirrorErrorMm"], 4)
        self.assertGreaterEqual(result["minimumAvatarFloorClearanceMm"], -1)
        for side, values in result["sides"].items():
            self.assertGreater(values["forwardStepMm"], 400, side)
            self.assertGreater(values["pelvisDropMm"], 190, side)
            self.assertGreater(values["rearHeelRiseMm"], 45, side)
            self.assertGreater(values["leadToeClearanceAtHeelStrikeMm"], 8, side)
            self.assertGreater(values["minimumRearKneeMeshClearanceMm"], 26, side)
            for drift in ("frontSoleDriftMm", "rearForefootDriftMm", "heelStrikeDriftMm"):
                self.assertLess(values[drift], 4, (side, drift))

    def test_lying_leg_raise_stable_support_and_matching_bilateral_arc(self):
        result = self.verify_framing(verify_lying_leg_raise, "lying-leg-raise-camera-bounds.json")
        self.assertEqual(result["animationSamples"], 292)
        self.assertEqual(result["contactSamples"], 583)
        self.assertEqual(result["holdSeconds"], .55)
        self.assertGreater(result["matSupportAreaMm2"]["lumbar"], 250)
        for region in ("pelvis", "upperBack", "head", "palmR", "palmL"):
            self.assertGreater(result["matSupportAreaMm2"][region], 70, region)
        for side in ("R", "L"):
            self.assertGreater(result["ankleTravelMm"][side], 520, side)
            self.assertGreater(result["minimumShoeClearanceMm"][side], 8, side)
            minimum, maximum = result["kneeFlexionRangeDegrees"][side]
            self.assertLess(maximum - minimum, 3, side)
        for drift in ("maximumUpperBodyDriftMm", "maximumHipPivotDriftMm", "maximumBilateralAsymmetryMm"):
            self.assertLess(result[drift], 1, drift)

    def test_scapular_hold_deforms_shirt_without_upper_body_sway(self):
        result = self.verify_framing(verify_shoulder_blade_set, "shoulder-blade-set-camera-bounds.json")
        self.assertEqual(result["cameraCount"], 4)
        self.assertGreater(result["minimumCameraClearanceMm"], 35)
        self.assertEqual(result["holdSeconds"], 5)
        self.assertGreater(result["bilateralShirtSurfaceClosureMm"], 25)
        self.assertLess(result["stationaryBodyDriftMm"], 1)
        self.assertGreater(result["deformingScapularVertices"], 250)
        self.assertGreater(result["weightedVertices"], 450)
        self.assertLess(result["maximumSleeveRiseMm"], 1)
        self.assertGreater(result["minimumScapularNormalAlignment"], .9)

    def test_alternating_heel_slide_keeps_both_heels_supported(self):
        result = self.verify_framing(verify_supine_heel_slide, "supine-heel-slide-camera-bounds.json")
        self.assertEqual(result["heelTravelMm"]["R"], result["heelTravelMm"]["L"])
        self.assertGreater(result["heelTravelMm"]["R"], 150)
        self.assertLess(result["heelClearanceMm"], 1)
        self.assertLess(result["inactiveLegDriftMm"], 1)

    def test_march_lifts_each_whole_foot_with_a_still_support_leg(self):
        result = self.verify_framing(verify_supine_march, "supine-march-camera-bounds.json")
        self.assertEqual(result["holdSecondsPerSide"], 1)
        self.assertEqual(result["footLiftHeightMm"]["R"], result["footLiftHeightMm"]["L"])
        self.assertGreater(result["footLiftHeightMm"]["R"], 45)
        self.assertLess(result["supportingFootFloorClearanceMm"], 1)
        self.assertLess(result["supportingLegDriftMm"], 1)

    def test_closed_abduction_band_tracks_both_knees(self):
        result = self.verify_framing(verify_hip_abduction_band, "hip-abduction-band-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 601)
        self.assertEqual(result["bandTriangles"], 144)
        self.assertEqual(result["bandSpanTrianglesChecked"], 16)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertGreater(result["bandCenterAboveKneeMm"], 80)
        self.assertEqual(result["bandSpanIncreaseMm"]["R"], result["bandSpanIncreaseMm"]["L"])
        self.assertGreater(result["bandSpanIncreaseMm"]["R"], 60)
        self.assertGreater(result["innerBandGarmentClearanceMm"], 0)
        self.assertLess(result["counterHandDriftMm"], 1)

    def test_dumbbell_press_keeps_both_grips_and_four_support_contacts(self):
        result = self.verify_framing(verify_dumbbell_bench_press, "dumbbell-bench-press-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 301)
        self.assertAlmostEqual(result["handleTravelMm"]["R"], result["handleTravelMm"]["L"], delta=.002)
        self.assertGreater(result["handleTravelMm"]["R"], 300)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertGreater(result["minimumHandShaftClearanceMm"], 0)
        self.assertGreater(result["lowestPadSurfaceClearanceMm"], 0)
        self.assertGreater(min(result["solePatchAreasMm2"].values()), 10_000)
        for contact in ("heelAndForefootClearanceMm", "greatestBodyPadContactGapMm", "largestFourQuadrantGripClearanceMm"):
            self.assertLess(result[contact], 1, contact)

    def test_flat_barbell_bench_press_keeps_level_shaft_and_support_contacts(self):
        result = self.verify_framing(verify_flat_barbell_bench_press, "flat-barbell-bench-press-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 601)
        self.assertGreater(result["shaftTravelMm"], 400)
        self.assertLess(result["greatestGripDriftMm"], 1)
        self.assertLess(result["soleDriftMm"], 1)
        self.assertGreater(result["minimumChestShaftClearanceMm"], 0)
        self.assertGreater(result["minimumRackShaftClearanceMm"], 0)
        self.assertLess(result["gzipBytes"], 150 * 1024)

    def test_barbell_hinge_has_a_rigid_grip_and_clearance_along_both_legs(self):
        result = self.verify_framing(verify_barbell_rdl, "barbell-rdl-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 241)
        self.assertGreater(result["barDropMm"], 300)
        self.assertGreater(result["hipRetreatMm"], result["maximumKneeTravelMm"])
        self.assertGreater(min(result["shaftSurfaceClearanceMm"]), 0)
        self.assertLess(max(result["shaftSurfaceClearanceMm"]), 12)
        self.assertLess(max(result["fingerSurfaceClearanceMm"]), 2)
        self.assertGreater(result["minimumHandShaftClearanceMm"], 0)
        self.assertGreater(result["minimumPlateFloorClearanceMm"], 250)
        self.assertGreater(min(result["solePatchAreasMm2"].values()), 10_000)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertLess(result["soleDriftMm"], 1)

    def test_conventional_deadlift_returns_both_plates_to_the_floor(self):
        result = self.verify_framing(verify_conventional_deadlift, "conventional-deadlift-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 289)
        self.assertGreater(result["barTravelMm"], 490)
        self.assertLess(result["barForeAftSpanMm"], 65)
        self.assertGreater(min(result["shaftToGarmentGapMm"]), 0)
        self.assertLess(max(result["gripShaftGapMm"]), 3)
        for side, plate in result["plateFloor"].items():
            self.assertLess(max(map(abs, plate["restGapMm"])), 1.2, side)
        before, after = result["kneeFlexionBeforeAndAfterClearanceDegrees"]
        self.assertGreater(after, before)

    def test_side_lunge_keeps_both_feet_planted_through_the_mirrored_holds(self):
        result = self.verify_framing(verify_side_lunge, "side-lunge-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 505)
        self.assertLess(result["maximumMirrorPositionErrorMm"], 1)
        for side, foot in result["feet"].items():
            self.assertLess(foot["maximumContactDriftMm"], 1, side)
            self.assertGreater(foot["heelPatchMm2"], 1_000, side)
            self.assertGreater(foot["forefootPatchMm2"], 2_000, side)
        for side, hold in result["sides"].items():
            self.assertLess(hold["maxLoadedKneeFrontalOffsetMm"], 10, side)
            self.assertLess(abs(hold["loadedThighPitchDegrees"]), 15, side)
            self.assertLess(hold["oppositeKneeFlexionDegrees"], 15, side)

    def test_barbell_hip_thrust_retains_foot_bench_and_padded_bar_support(self):
        result = self.verify_framing(verify_barbell_hip_thrust, "barbell-hip-thrust-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 313)
        self.assertGreater(result["hipTravelMm"], 280)
        self.assertGreater(result["hipAngleAtSetupAndHoldDegrees"][-1], 172)
        self.assertLess(max(result["shinFromVerticalAtHoldDegrees"].values()), 5)
        self.assertLess(max(result["scapularSupportGapMm"]), 3)
        self.assertGreater(min(result["sideLandmarkClearanceMm"].values()), 3)
        for side, foot in result["footContacts"].items():
            self.assertLess(foot["maximumSolePointDriftMm"], 1, side)
            self.assertGreater(foot["heelPatchMm2"], 1_000, side)
            self.assertGreater(foot["forefootPatchMm2"], 2_000, side)
            self.assertLess(max(result["lapGapsMm"][side]), 5, side)
            self.assertLess(result["grips"][side]["maximumGripDriftMm"], 1, side)

    def test_mountain_climbers_keep_both_palms_planted_through_four_hovering_drives(self):
        result = self.verify_framing(verify_mountain_climbers, "mountain-climbers-camera-bounds.json")
        self.assertEqual(result["animationSamples"], 277)
        self.assertEqual([drive["side"] for drive in result["kneeDrives"]], ["R", "L", "R", "L"])
        self.assertGreater(min(drive["forwardShoeHeightMm"] for drive in result["kneeDrives"]), 45)
        self.assertLess(result["maximumHipRiseMm"], 5)
        self.assertGreater(min(result["minimumKneeSurfaceToFloorMm"].values()), 40)
        self.assertEqual(len(result["handOnlyIntervalsSeconds"]), 3)
        for start, end in result["handOnlyIntervalsSeconds"]:
            self.assertLess(end - start, .09)
        for side, palm in result["hands"].items():
            self.assertGreater(palm["palmAreaMm2"], 3_500, side)
            self.assertLess(palm["maximumPalmDriftMm"], 1, side)

    def test_parallel_bar_dips_keep_closed_grips_and_control_the_bottom(self):
        result = self.verify_framing(verify_parallel_bar_dips, "parallel-bar-dips-camera-bounds.json")
        self.assertEqual(result["animationSamples"], 313)
        self.assertGreater(result["minimumFootHeightMm"], 300)
        self.assertGreater(result["shoulderDescentMm"], 280)
        for side, grip in result["grips"].items():
            self.assertLess(grip["maximumHandDriftMm"], 1, side)
            self.assertGreater(grip["innerFingerCount"], 100, side)
            self.assertGreater(min(grip["shaftClearanceMm"]), 0, side)
            self.assertGreater(result["elbowAnglesDegrees"][side][-1], 170, side)
            self.assertLess(abs(result["elbowAnglesDegrees"][side][0] - 90), 6, side)
            self.assertLess(abs(result["bottomShoulderMinusElbowMm"][side]), 12, side)
            self.assertGreater(result["minimumOppositeHandOrBodyToRailMm"][side], 55, side)

    def test_standard_skipping_turns_once_under_both_airborne_shoes(self):
        result = self.verify_framing(verify_standard_skipping, "standard-skipping-camera-bounds.json")
        self.assertEqual(result["animationSamples"], 46)
        self.assertGreater(result["collisionSamples"], 100)
        self.assertAlmostEqual(result["actualForwardRotationDegrees"], 360, places=2)
        self.assertGreater(result["minimumCableToFloorMm"], 8)
        self.assertGreater(result["minimumCableAboveHeadMm"], 100)
        self.assertGreater(min(result["staticForefootProjectionMarginMm"].values()), 0)
        for side, feet in result["feet"].items():
            self.assertGreater(result["underfootOverlapSamples"][side], 4)
            self.assertGreater(result["minimumCableToSoleMm"][side], 8)
            self.assertGreater(feet["minimumHeelHeightMm"], 20)
            self.assertGreater(feet["plantedForefootAreaMm2"], 150)
            self.assertLess(result["sockets"][side]["maximumSocketCenterOffsetMm"], 1)
            self.assertLess(result["hands"][side]["maximumHandleGripDriftMm"], 1)
        self.assertEqual(result["feet"]["R"]["firstLandingContactSeconds"], result["feet"]["L"]["firstLandingContactSeconds"])

    def test_high_bar_back_squat_keeps_the_shaft_on_the_traps_over_both_feet(self):
        result = self.verify_framing(verify_high_bar_back_squat, "high-bar-back-squat-camera-bounds.json")
        self.assertEqual(result["animationSamples"], 313)
        self.assertLess(max(map(abs, result["shaftOffsetFromMidfootMm"])), 5)
        self.assertGreater(result["shaftTravelMm"], 450)
        self.assertGreater(result["minimumHeadAndNeckToShaftMm"], 15)
        for side, contact in result["footContacts"].items():
            self.assertLess(contact["maximumSolePointDriftMm"], 1, side)
            self.assertLess(max(result["upperTrapSupport"][side]["shaftToTrapGapMm"]), 4, side)
            self.assertLess(result["grips"][side]["maximumGripDriftMm"], 1, side)
        for visibility in result["rearVisibility"].values():
            self.assertEqual(visibility["visibleNearGripProbes"], 12)

    def test_single_leg_romanian_deadlift_keeps_a_planted_foot_through_both_hinges(self):
        result = self.verify_framing(verify_single_leg_romanian_deadlift, "single-leg-romanian-deadlift-camera-bounds.json")
        self.assertEqual(result["animationSamples"], 625)
        self.assertLess(result["maximumMirrorErrorMm"], 1)
        for side, stance in result["feetAndBalance"].items():
            self.assertLess(stance["stanceFootMaximumDriftMm"], 1, side)
            self.assertGreater(stance["freeShoeAtHingeMm"], 25, side)
            self.assertGreater(stance["freeShoeAtHoldMm"], 350, side)
            self.assertGreater(min(stance["massProjectionToSupportEdgeMm"]), 0, side)
        for side, hinge in result["hinges"].items():
            self.assertGreater(hinge["hipTravelBackwardMm"], 140, side)
            self.assertLess(max(hinge["stanceKneeFlexionDegrees"]), 24, side)
            self.assertLess(hinge["rearKneeFlexionAtHoldDegrees"], 12, side)
            self.assertLess(max(map(abs, hinge["hipRollDegrees"] + hinge["hipYawDegrees"])), 1, side)

    def test_hanging_knee_raise_separates_the_knee_lift_from_the_pelvic_curl(self):
        result = self.verify_framing(verify_hanging_knee_raise, "hanging-knee-raise-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 313)
        self.assertLess(result["maximumUpperBodyDriftMm"], 1)
        self.assertGreater(result["minimumShoeFloorClearanceMm"], 300)
        self.assertGreater(result["anteriorHemRiseRelativeToRearMm"], 25)
        self.assertGreater(result["posteriorPelvicCurlDegrees"], 15)
        self.assertEqual(result["attachedShaftEnds"], 2)
        self.assertEqual(result["sideKneeOccludedProbes"], 0)
        for side, leg in result["legs"].items():
            self.assertGreater(leg["kneeAboveHipAtHoldMm"], 30, side)
            self.assertGreater(leg["additionalKneeRiseInCurlMm"], 25, side)
            self.assertLess(leg["maximumRearwardAnkleOvershootMm"], 2, side)

    def test_hanging_leg_raise_lifts_both_long_legs_and_keeps_shoes_and_grips_in_view(self):
        result = self.verify_framing(verify_hanging_leg_raise, "hanging-leg-raise-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 313)
        self.assertLess(result["maximumUpperBodyDriftMm"], 1)
        self.assertLess(result["maximumMirrorErrorMm"], 1)
        self.assertGreater(result["minimumShoeFloorClearanceMm"], 250)
        self.assertEqual(result["attachedShaftEnds"], 2)
        for side, leg in result["legs"].items():
            self.assertGreater(min(leg["kneeAnglesDegrees"]), 170, side)
            self.assertLess(max(leg["ankleAnglesDegrees"]) - min(leg["ankleAnglesDegrees"]), 14, side)
            self.assertLess(abs(leg["ankleHeightRelativeToHipAtHoldMm"]), 85, side)
            self.assertGreater(leg["ankleLiftMm"], 650, side)
            self.assertLess(leg["settledHangDriftMm"], 1, side)
        for view, visibility in result["viewVisibility"].items():
            self.assertGreater(visibility["clearGripVertices"], 240, view)
            self.assertGreater(visibility["clearShoeVertices"], 5000, view)
            self.assertGreater(visibility["projectedAnkleTravelMm"], 550, view)

    def test_overhead_press_keeps_the_bar_clear_and_lower_body_planted(self):
        result = self.verify_framing(verify_barbell_overhead_press, "barbell-overhead-press-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 313)
        self.assertLess(result["maximumLowerBodyDriftMm"], 1)
        self.assertLess(abs(result["barOverMidfootOffsetMm"]), 15)
        self.assertGreater(result["minimumHeadClearanceMm"], 2)
        self.assertGreater(result["minimumTorsoShaftGapMm"], 0)
        for side, patch in result["frontRack"].items():
            self.assertGreaterEqual(patch["visibleSupportSpanMm"], 16, side)
            self.assertLess(max(patch["shaftGapMm"]), 2, side)

    def test_kettlebell_swing_keeps_the_hands_on_the_handle_and_parks_the_bell(self):
        result = self.verify_framing(verify_kettlebell_swing, "kettlebell-swing-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 289)
        self.assertEqual(result["gripMarkerSamples"], 577)
        self.assertGreater(result["bellClearanceLowerBoundMm"], 0)
        self.assertLess(max(map(abs, result["bellFloor"]["restGapMm"])), 1)

    def test_dumbbell_rdl_keeps_two_grips_clear_of_trousers_as_the_hips_hinge(self):
        result = self.verify_framing(verify_dumbbell_rdl, "dumbbell-romanian-deadlift-camera-bounds.json")
        self.assertEqual(result["animationSamples"], 241)
        self.assertEqual(result["contactSamples"], 481)
        self.assertGreater(result["minimumHandShaftClearanceMm"], 0)
        self.assertGreater(result["minimumLoadFloorClearanceMm"], 250)
        self.assertGreater(result["minimumLoadSpacingMm"], 120)
        self.assertLess(result["maximumFootDriftMm"], .1)
        self.assertLess(result["maximumLoadSymmetryErrorMm"], 2)
        for side in "RL":
            with self.subTest(side=side):
                nearest, farthest = result["loadToTrouserClearancesMm"][side]
                self.assertGreater(nearest, 0)
                self.assertLess(farthest, 40)
                self.assertGreater(min(result["solePatchAreasMm2"][side]), 500)
                stroke = result["stroke"][side]
                self.assertGreater(stroke["handleDropMm"], 260)
                self.assertGreater(stroke["hipRetreatMm"], 2 * stroke["maximumKneeTravelMm"])

    def test_dumbbell_lateral_raise_keeps_two_grips_and_a_quiet_stance(self):
        result = self.verify_framing(verify_dumbbell_lateral_raise, "dumbbell-lateral-raise-camera-bounds.json")
        self.assertEqual(result["animationSamples"], 265)
        self.assertEqual(result["contactSamples"], 529)
        self.assertGreater(result["minimumHandShaftClearanceMm"], 0)
        self.assertGreater(result["minimumLoadToBodyClearanceMm"], 1)
        self.assertLess(result["maximumBodyDriftMm"], .1)
        self.assertLess(result["maximumFootDriftMm"], .1)
        self.assertLess(result["maximumShoulderDriftMm"], 12)
        self.assertLess(result["maximumLoadSymmetryErrorMm"], 2)
        for side in "RL":
            with self.subTest(side=side):
                self.assertGreater(min(result["solePatchAreasMm2"][side]), 500)
                stroke = result["stroke"][side]
                self.assertGreater(stroke["handleRiseMm"], 530)
                self.assertGreater(stroke["upperArmElevationDegrees"][1], 84)
                self.assertGreater(min(stroke["elbowFlexionDegrees"]), 8)

    def test_machine_back_extension_keeps_both_legs_supported_through_the_hinge(self):
        result = self.verify_framing(verify_machine_back_extension, "machine-back-extension-camera-bounds.json")
        self.assertEqual(result["animationSamples"], 313)
        self.assertEqual(result["contactSamples"], 625)
        self.assertLess(result["gzipBytes"], 150 * 1024)
        self.assertGreater(result["hipHingeSweepDegrees"], 53)
        self.assertLess(result["maximumHipDriftMm"], 2)
        self.assertLess(result["maximumLegDriftMm"], .2)
        self.assertLess(result["maximumUpperBodyLocalDriftMm"], 2)
        self.assertTrue(all(155 < angle < 180 for angle in result["kneeAngleDegrees"]))
        for side in "RL":
            with self.subTest(side=side):
                contact = result["contacts"][side]
                self.assertGreater(min(contact["soleAreasMm2"]), 550)
                self.assertGreater(contact["thighAreaMm2"], 250)
                self.assertLess(contact["soleGapMm"], 1.5)
                self.assertGreater(contact["ankleGapMm"], 0)
                self.assertLess(contact["ankleGapMm"], 2.5)

    def test_machine_chest_press_keeps_both_grips_and_a_supported_seat(self):
        result = self.verify_framing(verify_machine_chest_press, "machine-chest-press-camera-bounds.json")
        self.assertEqual(result["animationSamples"], 289)
        self.assertEqual(result["contactSamples"], 577)
        self.assertGreater(result["minimumHandShaftClearanceMm"], 0)
        self.assertLess(result["maximumBodyDriftMm"], 1)
        self.assertLess(result["maximumFootDriftMm"], 1)
        self.assertLess(result["maximumPivotDriftMm"], 1)
        self.assertLess(result["maxCarrierBearingGapMm"], 1)
        self.assertLess(result["maxWristBendDegrees"], 4)
        self.assertLess(result["maxSymmetryErrorMm"], 2)
        self.assertLess(max(map(abs, result["seatAndBackPadGapsMm"].values())), 5)
        for side in "RL":
            with self.subTest(side=side):
                self.assertGreater(min(result["solePatchAreasMm2"][side]), 500)
                self.assertGreater(result["stroke"][side]["forwardTravelMm"], 285)
                self.assertGreater(result["leverSweepDegrees"][side], 20)

    def test_machine_leg_press_keeps_both_feet_planted_and_raises_the_weight_stack(self):
        result = self.verify_framing(verify_machine_leg_press, "machine-leg-press-camera-bounds.json")
        self.assertEqual(result["animationSamples"], 313)
        self.assertEqual(result["contactSamples"], 625)
        self.assertLess(result["maximumSoleSlipMm"], .5)
        self.assertLess(result["maximumBodyDriftMm"], .2)
        self.assertLess(result["maximumMirroringErrorMm"], 1)
        self.assertLess(result["maximumKneeTrackingOffsetMm"], 25)
        self.assertLess(result["maximumPulleyGapMm"], 3)
        self.assertLess(result["cableLengthVariationMm"], .2)
        self.assertLess(max(map(abs, result["seatAndBackPadGapsMm"].values())), 5)
        stroke = result["stroke"]
        self.assertAlmostEqual(stroke["footplateTravelMm"], stroke["stackRiseMm"], delta=.15)
        settled, raised = result["stackGapAtSetupAndTopMm"]
        self.assertGreater(settled, 0)
        self.assertAlmostEqual(raised - settled, stroke["stackRiseMm"], delta=.15)
        for side in "RL":
            with self.subTest(side=side):
                self.assertGreater(result["minimumHandShaftClearanceMm"][side], 0)
                self.assertGreater(min(result["solePatchAreasMm2"][side]), 500)
                self.assertLess(result["soleClearanceMm"][side], 1)
                setup, top = stroke["startAndTopKneeDegrees"][side]
                self.assertAlmostEqual(setup, 90, delta=10)
                self.assertAlmostEqual(top, 155, delta=12)

    def test_seated_leg_machines_place_the_rollers_on_opposite_sides_and_preserve_framing(self):
        for kind, exercise in verify_machine_seated_knee.EXERCISES.items():
            with self.subTest(kind=kind), TemporaryDirectory() as directory:
                bounds = Path(directory) / "camera-bounds.json"
                result = verify_machine_seated_knee.verify(kind, bounds_output=bounds)
                self.assertEqual(bounds.read_bytes(), (TOOLS / f"{kind}-camera-bounds.json").read_bytes())
                self.assertEqual(result["animationSamples"], 313)
                self.assertEqual(result["contactSamples"], 625)
                self.assertLess(result["maximumFixedBodyDriftMm"], .25)
                self.assertLess(result["maximumLegSymmetryErrorMm"], 1.5)
                self.assertLess(result["cableLengthVariationMm"], 2)
                self.assertLess(result["stackToCamTravelErrorMm"], 1.5)
                self.assertGreater(result["stackRiseMm"], 120)
                self.assertGreater(min(result["rollerClearanceRangeMm"]), 0)
                self.assertLess(max(result["rollerClearanceRangeMm"]), 2.5)
                sides_with_restraint = {"thighR", "thighL"} & result["supportGapsMm"].keys()
                self.assertEqual(sides_with_restraint, {"thighR", "thighL"} if exercise.direction < 0 else set())
                for side in "RL":
                    setup, top = result["startAndTopKneeDegrees"][side]
                    self.assertGreater(exercise.direction * (top - setup), 50)
                    self.assertGreater(result["handShaftClearanceMm"][side], 0)

    def test_cable_lat_pulldown_keeps_its_grip_and_raises_the_weight_stack(self):
        result = self.verify_framing(verify_cable_lat_pulldown, "cable-lat-pulldown-camera-bounds.json")
        self.assertEqual(result["animationSamples"], 289)
        self.assertEqual(result["contactSamples"], 577)
        self.assertLess(result["maximumBodyDriftMm"], 1)
        self.assertLess(result["maximumMirroringErrorMm"], 2)
        self.assertLess(result["maximumPulleyGapMm"], 2)
        self.assertLess(result["cableLengthVariationMm"], 4)
        self.assertGreater(result["minimumHandShaftClearanceMm"], 0)
        self.assertGreater(result["minimumBarToTorsoClearanceMm"], 12)
        self.assertLess(max(map(abs, result["seatAndThighPadGapsMm"].values())), 7)
        self.assertGreater(min(result["thighPadNearContactAreasMm2"].values()), 160)
        self.assertLess(max(result["sampledSkinEdgeScale"]), 2.3)
        self.assertGreater(result["stroke"]["barDescentMm"], 450)
        self.assertAlmostEqual(result["stroke"]["barDescentMm"], result["stroke"]["stackRiseMm"], delta=12)
        for side in "RL":
            with self.subTest(side=side):
                self.assertGreater(min(result["solePatchAreasMm2"][side]), 500)

    def test_cable_row_stays_braced_with_a_fixed_anchor(self):
        result = self.verify_framing(verify_seated_cable_row, "seated-cable-row-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 361)
        self.assertEqual(result["holdSeconds"], 1)
        self.assertGreater(result["handleTravelMm"], 400)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertGreater(result["minimumGripSkinClearanceMm"], 0)
        self.assertGreater(result["gripContactVertices"], 200)
        self.assertGreater(min(result["footplatePatchAreasMm2"].values()), 4_000)
        for contact in ("cableAnchorGapMm", "footplateClearanceMm", "seatClearanceMm", "torsoMaximumDriftMm"):
            self.assertLess(result[contact], 1, contact)

    def test_bodyweight_squat_keeps_whole_feet_planted_as_knees_track_toes(self):
        result = self.verify_framing(verify_bodyweight_squat, "bodyweight-squat-camera-bounds.json")
        for contact in ("footDriftMm", "footFloorClearanceMm", "kneeTrackingDeviationMm"):
            self.assertLess(result[contact], 1, contact)
        self.assertGreater(result["peakHipDropMm"], 300)
        self.assertGreater(result["peakHipTravelMm"], 200)
        self.assertGreater(result["peakHipFlexionDegrees"], 105)
        self.assertGreater(result["leastWeightedFabricClearanceMm"], 0)
        for heel, forefoot in result["solePatchAreasMm2"].values():
            self.assertGreater(heel, 1_500)
            self.assertGreater(forefoot, 3_000)

    def test_band_terminal_knee_extension_tracks_the_knee_and_keeps_elastic_contact(self):
        result = self.verify_framing(verify_band_terminal_knee_extension, "band-terminal-knee-extension-camera-bounds.json")
        self.assertEqual(result["samples"], 301)
        self.assertEqual(result["kneeFlexionDegrees"], [18.5, 2.0])
        self.assertLess(result["maxSoleDriftMm"], .5)
        self.assertLess(result["maxBandAnchorGapMm"], .5)
        self.assertGreater(min(result["bandSpanIncreasesMm"]), 50)
        self.assertLess(max(result["posteriorBandShellDistanceMm"]), 8)

    def test_band_terminal_knee_extension_keeps_the_original_squat_scene_and_its_own_skeleton(self):
        asset = Asset(verify_bodyweight_squat.DEFAULT)
        model = asset.model
        self.assertEqual(verify_band_terminal_knee_extension.DEFAULT, verify_bodyweight_squat.DEFAULT)
        squat, band_extension = model["scenes"]
        self.assertEqual(model["scene"], 0)
        self.assertEqual(band_extension["name"], "Band terminal knee extension")
        squat_nodes, tke_nodes = (set(scene_nodes(model, scene["nodes"])) for scene in (squat, band_extension))
        self.assertFalse(squat_nodes & tke_nodes)
        for clip, nodes in zip(model["animations"], (squat_nodes, tke_nodes), strict=True):
            self.assertTrue({channel["target"]["node"] for channel in clip["channels"]} <= nodes)
        default_skin, band_skin = model["skins"]
        self.assertTrue(set(default_skin["joints"]) <= squat_nodes)
        self.assertTrue(set(band_skin["joints"]) <= tke_nodes)
        self.assertEqual(default_skin["inverseBindMatrices"], band_skin["inverseBindMatrices"])
        variant_clip = model["animations"][1]["extras"]
        self.assertEqual(variant_clip["motion_id"], "oedb-2494")
        self.assertTrue(all(phase["cue"] for phase in variant_clip["coach"].values()))
        original_squat = unpack_default_squat(asset)
        self.assertEqual(sha256(original_squat).hexdigest(), "fc3039ce4e137ff0273d7c9334dd751076358dbf5a7e44cb7e4f8df88cc5dc6e")
        self.assertLess(asset.bytes - len(original_squat), 45 * 1024)

    def test_sole_area_includes_the_part_of_a_triangle_beyond_the_zone_boundary(self):
        triangle = ((-1, 0), (1, 0), (0, 2))
        self.assertAlmostEqual(verify_bodyweight_squat.zone_area(triangle, 1, 1), .5)
        self.assertAlmostEqual(verify_bodyweight_squat.zone_area(triangle, 1, -1), 1.5)

    def test_forearm_plank_keeps_supports_fixed_and_holds_with_knees_clear(self):
        result = self.verify_framing(verify_forearm_plank, "forearm-plank-camera-bounds.json")
        for contact in ("worstContactDriftMm", "highestPlantedContactMm", "holdJointDriftMm",
                        "holdShoulderElbowOffsetMm"):
            self.assertLess(result[contact], 2, contact)
        self.assertGreater(result["holdSeconds"], 2.5)
        self.assertGreater(result["minimumHeldKneeClearanceMm"], 100)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertGreaterEqual(result["plantedForearmMeshPoints"], 8)

    def test_high_plank_keeps_palms_and_toes_planted_with_straight_arms(self):
        result = self.verify_framing(verify_high_plank, "high-plank-camera-bounds.json")
        self.assertEqual(result["samples"], 481)
        self.assertAlmostEqual(result["holdSeconds"], 4)
        self.assertGreater(result["minHoldElbowDegrees"], 175)
        self.assertGreater(result["minHoldBodyLineDegrees"], 179)
        self.assertGreater(result["minHoldKneeClearanceMm"], 160)
        self.assertLess(result["maxShoulderWristOffsetMm"], 20)
        self.assertLess(result["maxContactDriftMm"], 1)

    def test_bird_dog_keeps_opposite_hand_and_knee_on_the_mat(self):
        result = self.verify_framing(verify_bird_dog, "bird-dog-camera-bounds.json")
        self.assertEqual(result["animationSamples"], 241)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertGreaterEqual(result["plantedKneeMeshPoints"], 5)
        self.assertGreaterEqual(result["plantedPalmMeshPoints"], 12)
        self.assertLess(result["highestPlantedContactMm"], 1)
        self.assertLess(result["worstTrunkDriftMm"], 1)
        # 07ec6a4's immutable non-camera scene, model bytes, and tracks.
        self.assertEqual(result["geometryAndAnimationSha256"], "8ef148a09a1777510117e4c6265176604b0488b555f5b941d60e16cdfe15853c")
        self.assertEqual(result["nonCameraSceneSha256"], "40b21cfb447f7ddc9ee18e1074a0c577da78f9987ae36add01d0951082a62588")
        self.assertEqual(set(result["cameraMarginMm"]), {"front", "side", "extra"})
        self.assertGreater(min(result["cameraMarginMm"].values()), 50)
        visible = result["visibleSkinWitnesses"]["extra"]
        self.assertGreaterEqual(min(visible["setup"].values()), 10)
        for side in ("left", "right"):
            for phase in ("early", "middle", "late"):
                landmarks = visible[f"{side}.{phase}"]
                self.assertGreaterEqual(min(landmarks.values()), 9, (side, phase))
                self.assertGreaterEqual(landmarks["plantedKnee"], 13, (side, phase))

    def test_strict_pull_up_keeps_both_grips_and_clears_the_bar(self):
        result = self.verify_framing(verify_pull_up, "pull-up-camera-bounds.json")
        self.assertLess(result["maxGripDriftMm"], 1)
        self.assertGreater(result["barClearanceAtHoldMm"], 10)
        self.assertGreater(result["torsoLiftCm"], 50)
        self.assertLess(result["maxBodySwayCm"], 3)

    def test_single_arm_dumbbell_row_keeps_three_support_points(self):
        result = self.verify_framing(verify_single_arm_dumbbell_row, "single-arm-dumbbell-row-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 313)
        self.assertLess(result["footDriftMm"], .01)
        self.assertGreater(result["supportPalmPatchAreaMm2"], 500)
        self.assertGreater(result["elbowRetreatMm"], 250)
        self.assertGreater(result["minimumHandShaftClearanceMm"], 0)

    def test_bent_over_two_dumbbell_row_keeps_a_planted_hinge_and_two_neutral_grips(self):
        result = self.verify_framing(verify_bent_over_two_dumbbell_row, "bent-over-two-dumbbell-row-camera-bounds.json")
        self.assertEqual(result["animationSamples"], 313)
        self.assertEqual(result["contactSamples"], 625)
        self.assertLess(result["footDriftMm"], .05)
        self.assertLess(result["maximumArmSymmetryErrorMm"], 3)
        self.assertGreater(result["minimumHandShaftClearanceMm"], 0)
        self.assertGreater(result["minimumLoadFloorClearanceMm"], 200)
        for side in ("R", "L"):
            self.assertGreater(min(result["solePatchAreasMm2"][side]), 500)
            self.assertGreater(result["arms"][side]["loadRiseMm"], 200)
            self.assertGreater(result["arms"][side]["elbowRetreatMm"], 240)

    def test_floor_press_checks_mat_support_and_bilateral_grip(self):
        result = self.verify_framing(verify_dumbbell_floor_press, "dumbbell-floor-press-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 301)
        self.assertGreater(result["minimumHandShaftClearanceMm"], 0)
        self.assertGreater(min(result["bottomUpperArmPatchAreasMm2"].values()), 60)
        self.assertLess(max(result["bottomUpperArmClearanceMm"].values()), 1)

    def test_prone_ywt_raises_has_three_positions_and_stable_support(self):
        result = self.verify_framing(verify_prone_ywt_raises, "prone-ywt-raises-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 637)
        geometry = result["upperBearingAndElbowDegrees"]
        self.assertEqual(geometry["y"]["R"], [44, 178])
        self.assertEqual(geometry["t"]["L"], [90, 180])
        self.assertLess(geometry["w"]["R"][1], 85)
        self.assertGreater(result["supportPatchAreasMm2"]["hips"], 4000)
        self.assertLess(result["upperTrunkLiftMm"], 28)

    def test_reverse_snow_angel_sweeps_both_long_arms_over_a_stable_base(self):
        result = self.verify_framing(verify_reverse_snow_angel, "reverse-snow-angel-camera-bounds.json")
        self.assertEqual(result["animationSamples"], 385)
        self.assertEqual(result["contactSamples"], 769)
        for start, hips, finish in result["overheadHipAndReturnDegrees"].values():
            self.assertGreater(hips - start, 115)
            self.assertAlmostEqual(start, finish, delta=1)
        self.assertGreater(result["minimumHandMatClearanceMm"], 8)
        self.assertGreater(result["minimumElbowAngleDegrees"], 170)
        self.assertLess(result["maximumHandSymmetryErrorMm"], 2)
        self.assertLess(result["maximumLowerBodyDriftMm"], 1)
        self.assertLess(result["maximumActiveTorsoDriftMm"], 10)
        self.assertGreater(result["upperChestRiseMm"], 10)
        self.assertGreater(min(result["supportPatchAreasMm2"].values()), 1500)

    def test_pike_push_up_keeps_its_inverted_v_and_fixed_supports(self):
        result = self.verify_framing(verify_pike_push_up, "pike-push-up-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 313)
        self.assertGreater(result["minimumHeadClearanceMm"], 38)
        self.assertLess(result["minimumHeadClearanceMm"], 60)
        self.assertGreater(result["shoulderAdvanceMm"], 325)
        self.assertGreater(result["bottomHipAboveShoulderMm"], 360)
        self.assertGreater(result["crownAdvancePastHandsMm"], 280)
        self.assertGreater(min(result["projectedHeadMatGapMm"].values()), 35)
        self.assertGreater(result["supportPatchAreasMm2"]["palm.R"], 3000)
        self.assertGreater(result["supportPatchAreasMm2"]["forefoot.L"], 1500)
        for side, stack in result["forearmStack"].items():
            self.assertLess(max(stack["forearmInclinationDegrees"]), 8, side)
            self.assertLess(stack["maximumElbowWristFrontalOffsetMm"], 18, side)
            self.assertGreater(stack["topElbowOpeningDegrees"], 173, side)
            self.assertLess(abs(stack["bottomElbowOpeningDegrees"] - 95), 5, side)
            self.assertGreaterEqual(result["visibleSkinProbes"]["extra"]["bottom"][f"wrist.{side}"], 8, side)

    def test_knee_push_up_anchors_both_palms_and_knees(self):
        result = self.verify_framing(verify_knee_push_up, "knee-push-up-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 313)
        self.assertGreater(result["shoulderDropMm"], 310)
        self.assertLess(result["supportDriftMm"], .01)
        self.assertGreater(result["supportPatchAreasMm2"]["palm.R"], 3000)
        self.assertGreater(result["supportPatchAreasMm2"]["knee.L"], 1300)

    def test_incline_push_up_anchors_both_palms_above_planted_forefeet(self):
        result = self.verify_framing(verify_incline_push_up, "incline-push-up-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 313)
        self.assertGreater(result["shoulderDropMm"], 335)
        self.assertLess(result["supportDriftMm"], .01)
        self.assertGreater(result["supportPatchAreasMm2"]["palm.R"], 3000)
        self.assertGreater(result["supportPatchAreasMm2"]["forefoot.L"], 1300)
        self.assertGreater(result["bottomTorsoClearanceMm"], 8)

    def test_negative_pull_up_clears_the_step_and_finishes_without_an_ascent(self):
        result = self.verify_framing(verify_negative_pull_up, "negative-pull-up-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 361)
        self.assertGreater(min(result["shoeSupportAreasMm2"].values()), 1500)
        self.assertLess(result["maxShoeSupportDriftMm"], 1)
        self.assertGreater(result["wrappedContactVertices"], 200)
        self.assertLess(result["maxGripDriftMm"], 1)
        self.assertGreater(result["minimumShaftClearanceMm"], 0)
        self.assertGreater(result["hipDropMm"], 520)
        self.assertGreater(result["startAndFinishElbowDegrees"][1], 170)

    def test_kneeling_band_lat_pulldown_keeps_its_anchor_and_knees_planted(self):
        result = self.verify_framing(verify_kneeling_band_lat_pulldown, "kneeling-band-lat-pulldown-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 361)
        self.assertGreater(result["bandLengthIncreaseMm"], 350)
        self.assertGreater(result["minimumGripSurfaceClearanceMm"], 0)
        self.assertLess(result["maximumKneelTorsoAndAnchorDriftMm"], .02)
        self.assertGreater(min(result["kneeSupportAreasMm2"].values()), 1000)

    def test_low_platform_step_up_supports_one_foot_through_rise_balance_and_return(self):
        result = self.verify_framing(verify_low_platform_step_up, "low-platform-step-up-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 433)
        self.assertAlmostEqual(result["platformHeightMm"], 150, delta=1)
        self.assertGreater(min(result["leadPlatformSolePatchesMm2"].values()), 1200)
        self.assertLess(result["leadFootMaximumDriftMm"], 1)
        self.assertGreater(result["trailFootMinimumBalanceClearanceMm"], 45)
        self.assertLess(result["maximumKneeTrackingErrorMm"], 4)
        self.assertLess(result["maximumSegmentLengthErrorMm"], .1)
        loaded, standing = result["leadKneeLoadedAndStandingDegrees"]
        self.assertGreater(standing - loaded, 28)
        self.assertLess(standing, 178)

    def test_forward_step_down_keeps_one_foot_planted_and_taps_with_the_other_heel(self):
        result = self.verify_framing(verify_forward_step_down_heel_tap, "forward-step-down-heel-tap-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 373)
        self.assertAlmostEqual(result["platformHeightMm"], 105, delta=1)
        self.assertLess(result["supportFootMaximumDriftMm"], 1)
        self.assertLess(result["maximumTapHeelErrorMm"], 1)
        self.assertGreater(result["minimumTapToeClearanceMm"], 30)
        self.assertGreater(result["minimumTapPlatformEdgeGapMm"], 15)

    def test_single_leg_glute_bridge_keeps_its_working_sole_and_upper_back_on_the_mat(self):
        result = self.verify_framing(verify_single_leg_glute_bridge, "single-leg-glute-bridge-camera-bounds.json")
        self.assertEqual(result["animationSamples"], 361)
        self.assertEqual(result["contactSamples"], 721)
        self.assertGreater(min(result["plantedSolePatchesMm2"].values()), 1200)
        self.assertLess(result["plantedFootMaximumDriftMm"], 1)
        self.assertGreater(result["minimumUpperBackContactMm2"], 150)
        self.assertGreater(result["minimumFloatingShoeHeightMm"], 300)
        self.assertLess(result["largestPelvisSideTiltDegrees"], 1)
        self.assertGreater(result["peakHipRiseMm"], 120)

    def test_glute_bridge_march_keeps_the_raised_pelvis_and_opposite_sole_steady(self):
        result = self.verify_framing(verify_glute_bridge_march, "glute-bridge-march-camera-bounds.json")
        self.assertEqual(result["animationSamples"], 265)
        self.assertEqual(result["contactSamples"], 1057)
        self.assertEqual(result["holdSeconds"], {"R": .35, "L": .35})
        self.assertGreater(min(result["plantedSolePatchesMm2"].values()), 1200)
        self.assertGreater(min(result["minimumContactAreasMm2"][side] for side in ("back.R", "back.L")), 75)
        self.assertLess(result["maximumRaisedPelvisRotationDegrees"], .25)
        self.assertLess(result["plantedFootMaximumDriftMm"], 1)
        self.assertLess(result["maximumMirrorErrorMm"], 1)
        self.assertGreater(min(result["minimumHeldShoeHeightMm"].values()), 210)
        for side in ("R", "L"):
            self.assertGreater(result["thighTurnDegrees"][side], 56)
            lo, hi = result["movingKneeAngleRangeDegrees"][side]
            self.assertLess(hi - lo, 8)
            self.assertGreaterEqual(result["visibleLandmarks"]["side"][side]["supportForefoot"], 8)
            self.assertGreaterEqual(result["visibleLandmarks"]["extra"][side]["raisedKnee"], 8)

    def test_resistance_band_face_pull_keeps_its_anchor_and_both_grips_clear(self):
        result = self.verify_framing(verify_resistance_band_face_pull, "resistance-band-face-pull-camera-bounds.json")
        self.assertEqual(result["samples"], 313)
        self.assertGreater(result["branchLengthsMm"][1] - result["branchLengthsMm"][0], 350)
        self.assertGreater(result["minFaceClearanceMm"], 90)
        self.assertGreater(result["minFingerShaftClearanceMm"], 0)
        self.assertLess(result["maxAnchorDriftMm"], .2)
        self.assertGreater(result["clearGripRays"], 10_000)

    def test_band_pull_apart_stretches_between_both_closed_grips(self):
        result = self.verify_framing(verify_band_pull_apart, "band-pull-apart-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 313)
        relaxed, held = result["gripSpanMm"]
        self.assertGreater(held, relaxed * 2.5)
        self.assertLess(result["midStripSagMm"][1], 2)
        self.assertLess(result["midStripWidthMm"][1], result["midStripWidthMm"][0])
        self.assertGreater(result["minimumCentralShirtClearanceMm"], 4)
        self.assertGreater(min(result["handApertureClearancesMm"].values()), .4)

    def test_dumbbell_split_squat_keeps_both_feet_and_both_grips(self):
        result = self.verify_framing(verify_dumbbell_split_squat, "dumbbell-split-squat-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 313)
        self.assertLess(result["maxKneeTrackingErrorMm"], 1)
        self.assertLess(result["rearKneeBottomClearanceMm"], 36)
        self.assertGreater(result["minimumHandShaftClearanceMm"], 0)
        self.assertGreater(result["footPatchAreasMm2"]["rear forefoot"], 2000)
        self.assertEqual(result["footPatchAreasMm2"]["rear heel"], 0)

    def test_bodyweight_split_squat_keeps_its_stance_then_steps_to_the_other_lead(self):
        result = self.verify_framing(verify_bodyweight_split_squat, "bodyweight-split-squat-camera-bounds.json")
        self.assertEqual(result["samples"], 721)
        self.assertEqual(result["hipDropMm"], [323, 323])
        self.assertLess(result["maxStanceFootDriftMm"], .04)
        self.assertGreater(min(result["rearKneeBottomClearanceMm"]), 6)
        self.assertEqual(len(result["switchFootLiftMm"]), 4)
        self.assertGreater(min(result["switchFootLiftMm"]), 80)

    def test_bodyweight_bulgarian_split_squat_keeps_both_contact_planes_and_changes_lead(self):
        result = self.verify_framing(verify_bodyweight_bulgarian_split_squat,
                                     "bodyweight-bulgarian-split-squat-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 841)
        self.assertLess(result["maximumFootDriftMm"], 1.5)
        self.assertLess(result["maximumKneeTrackingErrorMm"], 4)
        self.assertLess(result["maximumLeadMirrorErrorMm"], 4)
        self.assertEqual([step["movingSide"] for step in result["switches"]], ["L", "R", "R", "L"])
        for lead, stance in result["stance"].items():
            with self.subTest(lead=lead):
                self.assertGreater(min(stance["frontHeelPatchMm2"], stance["frontForefootPatchMm2"]), 1500)
                self.assertGreater(stance["rearInstepPatchMm2"], 150)
                self.assertGreater(stance["minimumRearKneeFloorGapMm"], 5)
        for view in result["cameraViews"].values():
            self.assertGreater(view["clearSupportAndKneeRays"], .98 * view["testedSupportAndKneeRays"])

    def test_cable_pallof_press_resists_rotation_and_keeps_the_cable_and_handle_connected(self):
        result = self.verify_framing(verify_cable_pallof_press, "cable-pallof-press-camera-bounds.json")
        self.assertEqual(result["animationSamples"], 301)
        self.assertEqual(result["contactSamples"], 601)
        self.assertLess(result["maximumBodyDriftMm"], 1)
        self.assertLess(result["maximumFootDriftMm"], 1)
        self.assertLess(result["maximumCableEndGapMm"], 2)
        self.assertLess(result["cableLengthVariationMm"], 3)
        self.assertGreater(result["minimumHandShaftClearanceMm"], 0)
        self.assertLess(result["maximumWristBendDegrees"], 20)
        self.assertGreater(result["stroke"]["forwardTravelMm"], 240)
        self.assertGreater(result["stroke"]["stackRiseMm"], 20)
        for side in "RL":
            with self.subTest(side=side):
                self.assertGreater(min(result["solePatchAreasMm2"][side]), 500)
                self.assertGreater(result["stroke"]["startAndHoldElbowDegrees"][side][1], 147)

    def test_standing_anti_rotation_hold_keeps_its_anchor_and_stance_fixed(self):
        result = self.verify_framing(verify_standing_anti_rotation_hold, "standing-anti-rotation-hold-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 391)
        self.assertLess(result["footDriftMm"], 1)
        self.assertGreater(result["minimumPalmShaftClearanceMm"], 0)
        self.assertGreater(min(result["holdElbowsDegrees"].values()), 161)

    def test_scapular_pull_up_rises_with_fixed_grips_and_straight_elbows(self):
        result = self.verify_framing(verify_scapular_pull_up, "scapular-pull-up-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 331)
        self.assertGreater(result["scapularFabricDepressionMm"], 18)
        self.assertAlmostEqual(result["verticalRiseMm"], 55, places=2)
        self.assertLess(result["gripDriftMm"], .03)
        self.assertGreater(result["minimumHandShaftClearanceMm"], 0)

    def test_inverted_row_uses_fixed_grips_and_heel_supports(self):
        result = self.verify_framing(verify_inverted_row, "inverted-row-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 301)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertGreater(result["minimumHandShaftClearanceMm"], 0)
        self.assertLess(result["setupAndHoldTorsoShaftGapMm"][1], 10)
        self.assertLess(result["heelDriftMm"], 1)
        self.assertGreater(min(result["heelPatchAreasMm2"].values()), 3_000)
        self.assertGreater(result["hipLiftMm"], 250)

    def test_reverse_lunge_keeps_the_lead_foot_planted_on_each_side(self):
        result = self.verify_framing(verify_reverse_lunge, "reverse-lunge-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 601)
        for contact in ("worstFrontSoleDriftMm", "worstRearForefootDriftMm", "worstRearForefootMeshDriftMm",
                        "worstRearForefootFloorClearanceMm", "worstKneeTrackingDeviationMm",
                        "floorCrossingMm", "worstReflectionDeltaMm"):
            self.assertLess(result[contact], 1, contact)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertEqual(result["peakForm"]["R"], result["peakForm"]["L"])
        self.assertGreater(result["peakForm"]["R"]["minRearKneeMeshClearanceMm"], 75)
        self.assertGreater(min(result["rawCameraMarginMm"].values()), 32)
        views = result["bottomVisibleMeshPoints"]
        self.assertEqual(set(views), {"front", "side", "extra"})
        for lead in ("R", "L"):
            self.assertGreaterEqual(views["front"][lead]["leadKnee"], 16)
            self.assertGreaterEqual(views["side"][lead]["rearForefoot"], 12)
            self.assertGreaterEqual(views["extra"][lead]["leadHeel"], 9)
            self.assertGreaterEqual(views["extra"][lead]["rearForefoot"], 8)

    def test_left_side_plank_keeps_its_supports_fixed_in_the_hold(self):
        result = self.verify_framing(verify_side_plank, "side-plank-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 391)
        for contact in ("contactDriftMm", "shoulderOverElbowOffsetMm", "holdDriftMm"):
            self.assertLess(result[contact], 2, contact)
        self.assertGreater(result["pelvisRiseMm"], 150)
        self.assertGreater(result["forearmContactAreaMm2"], 4_000)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertGreater(result["weightedFabricClearanceMm"], 0)
        self.assertLess(result["weightedHoldDriftMm"], 1)

    def test_wall_sit_keeps_its_feet_and_torso_supported(self):
        result = self.verify_framing(verify_wall_sit, "wall-sit-camera-bounds.json")
        self.assertLess(result["footContactDriftMm"], 1)
        self.assertLess(result["wallSlideErrorMm"], 1)
        self.assertLess(result["holdDriftMm"], 1)

    def test_dumbbell_curl_keeps_closed_grips_with_a_quiet_stance(self):
        result = self.verify_framing(verify_dumbbell_biceps_curl, "dumbbell-biceps-curl-camera-bounds.json")
        self.assertLess(result["worstSoleDriftMm"], 1)
        self.assertLess(result["largestFourQuadrantGripClearanceMm"], 2)
        self.assertGreater(result["minimumPlateBodySeparationMm"], 0)

    def test_foundational_catalog_demos_expose_phase_cues_under_their_stable_ids(self):
        for verifier, motion_id in ((verify_bodyweight_squat, "oedb-1312"), (verify_pull_up, "oedb-475"),
                                    (verify_inverted_row, "oedb-1198"),
                                    (verify_scapular_pull_up, "oedb-1435"),
                                    (verify_single_arm_dumbbell_row, "oedb-2502"),
                                    (verify_dumbbell_floor_press, "oedb-1084"),
                                    (verify_standing_anti_rotation_hold, "workoutdb-resistance-band-standing-an-fe6fc7dc0d"),
                                    (verify_forearm_plank, "oedb-2507"), (verify_side_plank, "oedb-580"),
                                    (verify_reverse_lunge, "oedb-1102"), (verify_wall_sit, "oedb-718"),
                                    (verify_dumbbell_goblet_squat, "oedb-203"), (verify_dumbbell_biceps_curl, "oedb-92"),
                                    (verify_bird_dog, "oedb-1572"), (verify_conventional_deadlift, "oedb-184"),
                                    (verify_kettlebell_swing, "oedb-960")):
            with self.subTest(motion_id=motion_id):
                model = Asset(verifier.DEFAULT).model
                roots = model["scenes"][model.get("scene", 0)]["nodes"]
                metadata = [model["nodes"][index].get("extras", {}) for index in roots]
                phases = next((node["coach"] for node in metadata if node.get("motion_id") == motion_id), {})
                self.assertGreaterEqual(len(phases), 4)
                self.assertTrue(all(phase["cue"].strip() for phase in phases.values()))

    def test_goblet_squat_cups_the_weight_and_preserves_knee_tracking(self):
        result = self.verify_framing(verify_dumbbell_goblet_squat, "dumbbell-goblet-squat-camera-bounds.json")
        self.assertEqual(result["contactSamples"], 331)
        self.assertGreater(result["weightedVertices"], 700)
        self.assertLess(result["kneeTrackingDeviationMm"], 1)
        self.assertLess(result["footDriftMm"], 1)
        self.assertLess(result["gripFrameDriftMm"], .01)
        self.assertLess(result["handSupportClearanceMm"], 1)
        self.assertGreater(min(result["handSupportPatchAreasMm2"].values()), 900)
        self.assertGreater(min(result["solePatchAreasMm2"].values()), 10_000)
        self.assertEqual(result["handHeadPenetrationMm"], 0)


if __name__ == "__main__":
    unittest.main()
