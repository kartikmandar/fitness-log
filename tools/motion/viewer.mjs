import {
  AnimationMixer, Color, GridHelper, Scene, WebGLRenderer
} from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { createFrameCadence } from "./frame-cadence.mjs";
import { coachPhaseAt, readCoachPhases } from "./coach-phases.mjs";
import { createShoulderEffort } from "./shoulder-effort.mjs";
import pushUpBounds from "./camera-bounds.json";
import bandResistedPushUpBounds from "./band-resisted-push-up-camera-bounds.json";
import hipHingeBounds from "./hip-hinge-camera-bounds.json";
import shoulderPressBounds from "./shoulder-press-camera-bounds.json";
import shoulderEffortGeometry from "./shoulder-effort-geometry.json";
import heelSlideBounds from "./heel-slide-camera-bounds.json";
import gluteBridgeBounds from "./glute-bridge-camera-bounds.json";
import barbellHipThrustBounds from "./barbell-hip-thrust-camera-bounds.json";
import singleLegBridgeBounds from "./single-leg-glute-bridge-camera-bounds.json";
import bridgeMarchBounds from "./glute-bridge-march-camera-bounds.json";
import calfRaiseBounds from "./calf-raise-camera-bounds.json";
import singleLegCalfRaiseBounds from "./single-leg-calf-raise-camera-bounds.json";
import standingMachineCalfRaiseBounds from "./standing-machine-calf-raise-camera-bounds.json";
import chairRiseBounds from "./chair-rise-camera-bounds.json";
import bandRowBounds from "./band-row-camera-bounds.json";
import deadBugBounds from "./dead-bug-camera-bounds.json";
import standardDeadBugBounds from "./standard-dead-bug-camera-bounds.json";
import curlUpBounds from "./curl-up-camera-bounds.json";
import reverseCrunchBounds from "./reverse-crunch-camera-bounds.json";
import hollowBodyHoldBounds from "./hollow-body-hold-camera-bounds.json";
import hangingKneeRaiseBounds from "./hanging-knee-raise-camera-bounds.json";
import hangingLegRaiseBounds from "./hanging-leg-raise-camera-bounds.json";
import lyingLegRaiseBounds from "./lying-leg-raise-camera-bounds.json";
import abWheelRolloutBounds from "./ab-wheel-rollout-camera-bounds.json";
import kickstandBounds from "./kickstand-hinge-camera-bounds.json";
import singleArmRowBounds from "./single-arm-row-camera-bounds.json";
import bandBridgeBounds from "./glute-bridge-band-camera-bounds.json";
import hipAbductionBounds from "./hip-abduction-camera-bounds.json";
import quadSetBounds from "./quad-set-camera-bounds.json";
import supineHeelSlideBounds from "./supine-heel-slide-camera-bounds.json";
import supineMarchBounds from "./supine-march-camera-bounds.json";
import hipAbductionBandBounds from "./hip-abduction-band-camera-bounds.json";
import wallPushUpBounds from "./wall-pushup-camera-bounds.json";
import shoulderBladeBounds from "./shoulder-blade-set-camera-bounds.json";
import flatBarbellBenchBounds from "./flat-barbell-bench-press-camera-bounds.json";
import dumbbellBenchBounds from "./dumbbell-bench-press-camera-bounds.json";
import dumbbellFloorBounds from "./dumbbell-floor-press-camera-bounds.json";
import dumbbellSplitSquatBounds from "./dumbbell-split-squat-camera-bounds.json";
import bandPullApartBounds from "./band-pull-apart-camera-bounds.json";
import pikePushUpBounds from "./pike-push-up-camera-bounds.json";
import kneePushUpBounds from "./knee-push-up-camera-bounds.json";
import inclinePushUpBounds from "./incline-push-up-camera-bounds.json";
import negativePullUpBounds from "./negative-pull-up-camera-bounds.json";
import kneelingBandLatPulldownBounds from "./kneeling-band-lat-pulldown-camera-bounds.json";
import lowPlatformStepUpBounds from "./low-platform-step-up-camera-bounds.json";
import forwardStepDownBounds from "./forward-step-down-heel-tap-camera-bounds.json";
import proneYwtBounds from "./prone-ywt-raises-camera-bounds.json";
import reverseSnowAngelBounds from "./reverse-snow-angel-camera-bounds.json";
import dumbbellLateralRaiseBounds from "./dumbbell-lateral-raise-camera-bounds.json";
import singleLegRdlBounds from "./single-leg-romanian-deadlift-camera-bounds.json";
import dumbbellRdlBounds from "./dumbbell-romanian-deadlift-camera-bounds.json";
import barbellRdlBounds from "./barbell-rdl-camera-bounds.json";
import conventionalDeadliftBounds from "./conventional-deadlift-camera-bounds.json";
import barbellOverheadPressBounds from "./barbell-overhead-press-camera-bounds.json";
import kettlebellSwingBounds from "./kettlebell-swing-camera-bounds.json";
import seatedCableRowBounds from "./seated-cable-row-camera-bounds.json";
import machineBackExtensionBounds from "./machine-back-extension-camera-bounds.json";
import machineChestPressBounds from "./machine-chest-press-camera-bounds.json";
import machineLegCurlBounds from "./machine-leg-curl-camera-bounds.json";
import machineLegExtensionBounds from "./machine-leg-extension-camera-bounds.json";
import machineLegPressBounds from "./machine-leg-press-camera-bounds.json";
import cableLatPulldownBounds from "./cable-lat-pulldown-camera-bounds.json";
import twoDumbbellRowBounds from "./bent-over-two-dumbbell-row-camera-bounds.json";
import dumbbellRowBounds from "./single-arm-dumbbell-row-camera-bounds.json";
import bodyweightSquatBounds from "./bodyweight-squat-camera-bounds.json";
import bandTerminalKneeExtensionBounds from "./band-terminal-knee-extension-camera-bounds.json";
import highBarBackSquatBounds from "./high-bar-back-squat-camera-bounds.json";
import pullUpBounds from "./pull-up-camera-bounds.json";
import bandAssistedPullUpBounds from "./band-assisted-pull-up-camera-bounds.json";
import chinUpBounds from "./chin-up-camera-bounds.json";
import parallelBarDipsBounds from "./parallel-bar-dips-camera-bounds.json";
import cyclingBounds from "./cycling-camera-bounds.json";
import standardSkippingBounds from "./standard-skipping-camera-bounds.json";
import scapularPullUpBounds from "./scapular-pull-up-camera-bounds.json";
import invertedRowBounds from "./inverted-row-camera-bounds.json";
import standingAntiRotationBounds from "./standing-anti-rotation-hold-camera-bounds.json";
import cablePallofPressBounds from "./cable-pallof-press-camera-bounds.json";
import pullUpGripBounds from "./pull-up-grip-bounds.json";
import forearmPlankBounds from "./forearm-plank-camera-bounds.json";
import highPlankBounds from "./high-plank-camera-bounds.json";
import resistanceBandFacePullBounds from "./resistance-band-face-pull-camera-bounds.json";
import bodyweightSplitSquatBounds from "./bodyweight-split-squat-camera-bounds.json";
import bodyweightBulgarianSplitSquatBounds from "./bodyweight-bulgarian-split-squat-camera-bounds.json";
import mountainClimbersBounds from "./mountain-climbers-camera-bounds.json";
import sidePlankBounds from "./side-plank-camera-bounds.json";
import reverseLungeBounds from "./reverse-lunge-camera-bounds.json";
import forwardLungeBounds from "./forward-lunge-camera-bounds.json";
import sideLungeBounds from "./side-lunge-camera-bounds.json";
import wallSitBounds from "./wall-sit-camera-bounds.json";
import gobletSquatBounds from "./dumbbell-goblet-squat-camera-bounds.json";
import bicepsCurlBounds from "./dumbbell-biceps-curl-camera-bounds.json";
import birdDogBounds from "./bird-dog-camera-bounds.json";

const clips = new Map([
  ["floor-push-up", { url: "push-up.glb", bounds: pushUpBounds, floorDepth: -0.77 }],
  ["fitnesslog-band-resisted-push-up", {
    url: "band-resisted-push-up.glb", bounds: bandResistedPushUpBounds,
    frontCamera: "Front · foot end", sideCamera: "Side · right", extraCamera: "Three-quarter · raised",
    floorDepth: -.77
  }],
  ["hip-hinge", { url: "hip-hinge.glb", bounds: hipHingeBounds, floorDepth: 0 }],
  ["shoulder-internal-rotation-hold", {
    url: "shoulder-internal-rotation-hold.glb", bounds: shoulderPressBounds,
    extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["knee-warmup-slide", {
    url: "knee-warmup-slide.glb", bounds: heelSlideBounds, frontCamera: "Front · foot end",
    extraCamera: "Front · overhead", floorDepth: 0, floorHeight: -0.017
  }],
  ["glute-bridge", { url: "glute-bridge.glb", bounds: gluteBridgeBounds, floorDepth: 0, floorHeight: -0.017 }],
  ["oedb-294", {
    url: "barbell-hip-thrust.glb", bounds: barbellHipThrustBounds,
    frontCamera: "Front · foot end", extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["fitnesslog-bent-knee-glute-bridge-march", {
    url: "glute-bridge-march.glb", bounds: bridgeMarchBounds,
    frontCamera: "Front · overhead", extraCamera: "Three-quarter · right", floorDepth: 0, floorHeight: -0.017
  }],
  ["oedb-1740", {
    url: "single-leg-glute-bridge.glb", bounds: singleLegBridgeBounds,
    extraCamera: "Three-quarter · right", floorDepth: 0, floorHeight: -0.017
  }],
  ["double-leg-calf-raise", { url: "double-leg-calf-raise.glb", bounds: calfRaiseBounds, floorDepth: 0 }],
  ["oedb-1203", {
    url: "double-leg-calf-raise.glb", actionId: "oedb-1203", bounds: singleLegCalfRaiseBounds,
    frontCamera: "Front · left stance", sideCamera: "Side · left stance",
    extraCamera: "Three-quarter · left stance", floorDepth: 0
  }],
  ["oedb-622", {
    url: "standing-machine-calf-raise.glb", bounds: standingMachineCalfRaiseBounds,
    extraCamera: "Three-quarter · right front", floorDepth: 0
  }],
  ["chair-sit-to-stand", { url: "chair-sit-to-stand.glb", bounds: chairRiseBounds, floorDepth: 0 }],
  ["low-band-row", {
    url: "low-band-row.glb", bounds: bandRowBounds, extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["arms-down-dead-bug", { url: "arms-down-dead-bug.glb", bounds: deadBugBounds, floorDepth: 0, floorHeight: -0.017 }],
  ["oedb-2505", {
    url: "dead-bug.glb", motionId: "dead-bug", bounds: standardDeadBugBounds,
    frontCamera: "Front · overhead", extraCamera: "Three-quarter · right", floorDepth: 0, floorHeight: -0.017
  }],
  ["short-curl-up", { url: "short-curl-up.glb", bounds: curlUpBounds, floorDepth: 0, floorHeight: -0.017 }],
  ["oedb-1772", {
    url: "reverse-crunch.glb", motionId: "reverse-crunch", bounds: reverseCrunchBounds,
    frontCamera: "Front · overhead", extraCamera: "Three-quarter · right", floorDepth: 0, floorHeight: -0.017
  }],
  ["oedb-2510", {
    url: "hollow-body-hold.glb", motionId: "hollow-body-hold", bounds: hollowBodyHoldBounds,
    frontCamera: "Front · overhead", extraCamera: "Three-quarter · right", floorDepth: 0, floorHeight: -0.017
  }],
  ["oedb-376", {
    url: "lying-leg-raise.glb", motionId: "lying-leg-raise", bounds: lyingLegRaiseBounds,
    frontCamera: "Front · foot end", extraCamera: "Overhead · centered", floorDepth: 0, floorHeight: -0.017
  }],
  ["oedb-978", {
    url: "hanging-knee-raise.glb", bounds: hangingKneeRaiseBounds,
    frontCamera: "Front · centered", extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["oedb-283", {
    url: "hanging-leg-raise.glb", bounds: hangingLegRaiseBounds, floorDepth: 0,
    frontCamera: "Front · centered", sideCamera: "Side · slightly forward", extraCamera: "Three-quarter · right"
  }],
  ["oedb-1573", {
    url: "ab-wheel-rollout.glb", motionId: "ab-wheel-rollout", bounds: abWheelRolloutBounds,
    frontCamera: "Front · centered", extraCamera: "Three-quarter · right front", floorDepth: 0
  }],
  ["kickstand-hip-hinge", { url: "kickstand-hip-hinge.glb", bounds: kickstandBounds, floorDepth: 0 }],
  ["single-arm-band-row", {
    url: "single-arm-band-row.glb", bounds: singleArmRowBounds,
    extraCamera: "Side · left and elevated", floorDepth: 0
  }],
  ["glute-bridge-band", { url: "glute-bridge-band.glb", bounds: bandBridgeBounds, floorDepth: 0, floorHeight: -0.017 }],
  ["supported-hip-abduction", { url: "supported-hip-abduction.glb", bounds: hipAbductionBounds, floorDepth: 0 }],
  ["quad-set", {
    url: "quad-set.glb", bounds: quadSetBounds, frontCamera: "Front · foot end",
    extraCamera: "Front · overhead", floorDepth: 0, floorHeight: -0.017
  }],
  ["shallow-wall-push-up", { url: "shallow-wall-push-up.glb", bounds: wallPushUpBounds, floorDepth: 0 }],
  ["shoulder-blade-set", {
    url: "shoulder-blade-set.glb", bounds: shoulderBladeBounds, frontCamera: "Front · upper chest",
    extraCamera: "Rear · upper back", floorDepth: 0
  }],
  ["supine-heel-slide", { url: "supine-heel-slide.glb", bounds: supineHeelSlideBounds, floorDepth: 0, floorHeight: -0.017 }],
  ["supine-march", { url: "supine-march.glb", bounds: supineMarchBounds, floorDepth: 0, floorHeight: -0.017 }],
  ["supported-hip-abduction-band", { url: "supported-hip-abduction-band.glb", bounds: hipAbductionBandBounds, floorDepth: 0 }],
  ["oedb-73", {
    url: "flat-barbell-bench-press.glb", floorDepth: 0,
    bounds: { front: flatBarbellBenchBounds.extra, side: flatBarbellBenchBounds.side, extra: flatBarbellBenchBounds.front },
    frontCamera: "Three-quarter · right foot end", extraCamera: "Overhead · bench press"
  }],
  ["oedb-75", { url: "dumbbell-bench-press.glb", bounds: dumbbellBenchBounds, floorDepth: 0 }],
  ["oedb-1084", { url: "dumbbell-floor-press.glb", bounds: dumbbellFloorBounds, floorDepth: 0, floorHeight: -0.014 }],
  ["oedb-1366", { url: "dumbbell-split-squat.glb", bounds: dumbbellSplitSquatBounds, floorDepth: 0 }],
  ["oedb-1907", {
    url: "bodyweight-split-squat.glb", bounds: bodyweightSplitSquatBounds, floorDepth: 0,
    frontCamera: "Front · knee tracking", sideCamera: "Side · split stance", extraCamera: "Three-quarter · both feet",
  }],
  ["oedb-988", {
    url: "bodyweight-bulgarian-split-squat.glb", bounds: bodyweightBulgarianSplitSquatBounds, floorDepth: 0,
    frontCamera: "Front · knee tracking", sideCamera: "Side · rear foot support", extraCamera: "Three-quarter · both contacts",
  }],
  ["openbody-band-pull-apart", { url: "band-pull-apart.glb", bounds: bandPullApartBounds, floorDepth: 0 }],
  ["oedb-1732", {
    url: "resistance-band-face-pull.glb", bounds: resistanceBandFacePullBounds, floorDepth: .59,
    frontCamera: "Front · hand paths", sideCamera: "Side · anchor and wrists", extraCamera: "Three-quarter · both grips",
  }],
  ["oedb-454", {
    url: "pike-push-up.glb", bounds: pikePushUpBounds,
    extraCamera: "Three-quarter · right", floorDepth: -.64, floorHeight: -.012
  }],
  ["oedb-1218", { url: "knee-push-up.glb", bounds: kneePushUpBounds, floorDepth: -.02, floorHeight: -.012 }],
  ["oedb-1111", { url: "incline-push-up.glb", bounds: inclinePushUpBounds, floorDepth: -.56 }],
  ["oedb-1083", { url: "prone-ywt-raises.glb", bounds: proneYwtBounds, floorDepth: 0, floorHeight: -0.012 }],
  ["oedb-1215", {
    url: "reverse-snow-angel.glb", bounds: reverseSnowAngelBounds,
    extraCamera: "Three-quarter · right", floorDepth: 0, floorHeight: -0.012
  }],
  ["oedb-348", {
    url: "dumbbell-lateral-raise.glb", bounds: dumbbellLateralRaiseBounds,
    extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["oedb-1388", {
    url: "single-leg-romanian-deadlift.glb", bounds: singleLegRdlBounds,
    frontCamera: "Front · standing and raised", extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["oedb-1652", {
    url: "dumbbell-romanian-deadlift.glb", bounds: dumbbellRdlBounds,
    extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["oedb-1700", { url: "barbell-romanian-deadlift.glb", bounds: barbellRdlBounds, floorDepth: 0 }],
  ["oedb-184", {
    url: "conventional-deadlift.glb", bounds: conventionalDeadliftBounds,
    frontCamera: "Front · standing", extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["oedb-960", {
    url: "kettlebell-swing.glb", bounds: kettlebellSwingBounds,
    frontCamera: "Front · centered", extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["oedb-687", {
    url: "barbell-overhead-press.glb", bounds: barbellOverheadPressBounds,
    frontCamera: "Front · centered", extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["openbody-lat-pulldown-cable-e54b244975", {
    url: "cable-lat-pulldown.glb", bounds: cableLatPulldownBounds,
    extraCamera: "Three-quarter · right front", floorDepth: 0
  }],
  ["oedb-129", {
    url: "machine-chest-press.glb", bounds: machineChestPressBounds,
    extraCamera: "Three-quarter · right front", floorDepth: 0
  }],
  ["oedb-371", {
    url: "machine-leg-press.glb", bounds: machineLegPressBounds,
    extraCamera: "Three-quarter · right front", floorDepth: .35
  }],
  ["oedb-2495", {
    url: "machine-leg-curl.glb", bounds: machineLegCurlBounds,
    extraCamera: "Three-quarter · right front", floorDepth: .18
  }],
  ["oedb-369", {
    url: "machine-leg-extension.glb", bounds: machineLegExtensionBounds,
    extraCamera: "Three-quarter · right front", floorDepth: .18
  }],
  ["oedb-1143", {
    url: "machine-back-extension.glb", bounds: machineBackExtensionBounds,
    extraCamera: "Three-quarter · right front", floorDepth: 0
  }],
  ["openbody-row-dumbbell-bent-over-e48eb744f6", {
    url: "bent-over-two-dumbbell-row.glb", bounds: twoDumbbellRowBounds,
    extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["oedb-2502", {
    url: "single-arm-dumbbell-row.glb", bounds: dumbbellRowBounds, extraCamera: "Front · centered", floorDepth: .22
  }],
  ["oedb-1117", {
    url: "seated-cable-row.glb", bounds: seatedCableRowBounds, extraCamera: "Front · centered", floorDepth: 0
  }],
  ["oedb-1312", { url: "bodyweight-squat.glb", bounds: bodyweightSquatBounds, floorDepth: 0 }],
  ["oedb-2494", {
    url: "bodyweight-squat.glb", sceneName: "Band terminal knee extension", actionId: "oedb-2494",
    bounds: bandTerminalKneeExtensionBounds, frontCamera: "TKE Front · standing", sideCamera: "TKE Side · right",
    extraCamera: "TKE Three-quarter · right", floorDepth: -0.34
  }],
  ["openbody-squat-barbell-high-bar-45849dfcd0", {
    url: "high-bar-back-squat.glb", bounds: highBarBackSquatBounds,
    frontCamera: "Front · centered", extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["oedb-475", { url: "pull-up.glb", bounds: pullUpBounds, gripBounds: pullUpGripBounds, floorDepth: 0 }],
  ["openbody-pull-up-band-assisted-3e8addc4e3", {
    url: "band-assisted-pull-up.glb", bounds: bandAssistedPullUpBounds,
    frontCamera: "Front · assisted hang", sideCamera: "Side · right and forward",
    extraCamera: "Three-quarter · loop and anchor", floorDepth: 0
  }],
  ["oedb-194", {
    url: "parallel-bar-dips.glb", bounds: parallelBarDipsBounds,
    frontCamera: "Front · centered", extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["oedb-152", {
    url: "chin-up.glb", motionId: "chin-up", bounds: chinUpBounds,
    frontCamera: "Front · hanging grip", extraCamera: "Three-quarter · right front", floorDepth: 0
  }],
  ["fitnesslog-negative-pull-up", { url: "negative-pull-up.glb", bounds: negativePullUpBounds, floorDepth: 0 }],
  ["fitnesslog-kneeling-band-lat-pulldown", {
    url: "kneeling-band-lat-pulldown.glb", bounds: kneelingBandLatPulldownBounds,
    extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["fitnesslog-low-platform-step-up", {
    url: "low-platform-step-up.glb", bounds: lowPlatformStepUpBounds,
    extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["fitnesslog-forward-step-down-heel-tap", {
    url: "forward-step-down-heel-tap.glb", bounds: forwardStepDownBounds,
    frontCamera: "Front · platform", sideCamera: "Side · right", extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["oedb-595", {
    url: "standard-skipping.glb", bounds: standardSkippingBounds,
    frontCamera: "Front · centered", extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["oedb-177", {
    url: "cycling.glb", motionId: "cycling", bounds: cyclingBounds,
    frontCamera: "Front · down the handlebars", extraCamera: "Three-quarter · right front", floorDepth: 0
  }],
  ["oedb-1435", {
    url: "scapular-pull-up.glb", bounds: scapularPullUpBounds, extraCamera: "Front · centered", floorDepth: 0
  }],
  ["oedb-1198", { url: "inverted-row.glb", bounds: invertedRowBounds, floorDepth: .28 }],
  ["oedb-1194", {
    url: "cable-pallof-press.glb", bounds: cablePallofPressBounds,
    extraCamera: "Three-quarter · right front", floorDepth: 0
  }],
  ["workoutdb-resistance-band-standing-an-fe6fc7dc0d", {
    url: "standing-anti-rotation-hold.glb", bounds: standingAntiRotationBounds, floorDepth: 0
  }],
  ["oedb-2507", { url: "forearm-plank.glb", bounds: forearmPlankBounds, floorDepth: 0, floorHeight: -0.014 }],
  ["openyoga-plank", {
    url: "high-plank.glb", bounds: highPlankBounds,
    frontCamera: "Front · hand alignment", sideCamera: "Side · shoulder stack",
    extraCamera: "Three-quarter · palms and toes", floorDepth: 0, floorHeight: -0.014
  }],
  ["openbody-mountain-climber", {
    url: "mountain-climbers.glb", bounds: mountainClimbersBounds,
    frontCamera: "Front · elevated", extraCamera: "Three-quarter · right", floorDepth: 0, floorHeight: -0.017
  }],
  ["fitnesslog-forearm-side-plank", {
    url: "side-plank.glb", motionId: "oedb-580", bounds: sidePlankBounds, extraCamera: "Overhead · landscape contact review",
    floorDepth: -0.86, floorHeight: -0.014
  }],
  ["oedb-986", {
    url: "side-lunge.glb", bounds: sideLungeBounds,
    frontCamera: "Front · centered", extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["oedb-1102", {
    url: "reverse-lunge.glb", bounds: reverseLungeBounds,
    frontCamera: "Front · standing and raised", extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["fitnesslog-alternating-forward-lunge", {
    url: "forward-lunge.glb", bounds: forwardLungeBounds,
    extraCamera: "Three-quarter · right", floorDepth: 0
  }],
  ["oedb-718", { url: "wall-sit.glb", bounds: wallSitBounds, floorDepth: -0.28 }],
  ["oedb-203", { url: "dumbbell-goblet-squat.glb", bounds: gobletSquatBounds, floorDepth: 0 }],
  ["oedb-92", { url: "dumbbell-biceps-curl.glb", bounds: bicepsCurlBounds, floorDepth: 0 }],
  ["oedb-1572", {
    url: "bird-dog.glb", bounds: birdDogBounds,
    extraCamera: "Three-quarter · right", floorDepth: 0, floorHeight: -0.014
  }]
]);

function releaseResources(roots) {
  const disposable = new Set();
  for (const root of roots) {
    root?.traverse((object) => {
      if (object.geometry) disposable.add(object.geometry);
      if (object.skeleton) disposable.add(object.skeleton);
      if (object.material) {
        for (const material of Array.isArray(object.material) ? object.material : [object.material]) {
          disposable.add(material);
        }
      }
    });
  }
  for (const item of disposable) item.dispose();
}

function separateJointBadges(badges) {
  const gap = 20;
  // Two sweeps let a badge move away from a cluster as well as a single neighbor.
  for (let sweep = 0; sweep < 2; sweep += 1) {
    for (let index = 0; index < badges.length - 1; index += 1) {
      const first = badges[index];
      for (let other = index + 1; other < badges.length; other += 1) {
        const second = badges[other];
        const dx = second.x - first.x;
        const dy = second.y - first.y;
        const distance = Math.hypot(dx, dy);
        if (distance >= gap) continue;
        // A view directly down a joint can collapse two anchors to one pixel.
        // Use a fixed stagger in those cases so tiny changes don't turn a badge erratically.
        const sameSide = first.letter === second.letter;
        const ux = distance > 5 ? dx / distance : Number(!sameSide);
        const uy = distance > 5 ? dy / distance : Number(sameSide);
        const cross = dx * uy - dy * ux;
        const shift = (Math.sqrt(gap * gap - cross * cross) - (dx * ux + dy * uy)) / 2;
        first.x -= ux * shift;
        first.y -= uy * shift;
        second.x += ux * shift;
        second.y += uy * shift;
      }
    }
  }
}

function createJointGuides(overlay, model) {
  if (!overlay) return null;
  const bones = new Map();
  model.traverse((object) => {
    if (object.isBone) bones.set(object.userData.name, object);
  });
  const sides = [
    { letter: "L", color: "#15575f" },
    { letter: "R", color: "#87380f" }
  ].map((side) => ({
    ...side,
    points: ["Upper arm", "Thigh", "Shin", "Forearm", "Shoe"].map((name) => {
      const bone = bones.get(`${name}.${side.letter}`);
      return bone && { bone, world: bone.position.clone(), x: 0, y: 0 };
    })
  }));
  if (sides.some(({ points }) => points.slice(0, 3).some((point) => !point))) return null;
  const badges = sides.flatMap(({ points, letter, color }) => points.slice(0, 3)
    .map((point) => ({ point, letter, color, x: 0, y: 0 })));
  let context;
  try {
    context = overlay.getContext("2d");
  } catch {
    return null;
  }
  if (!context) return null;

  function strokeLine(from, to) {
    if (!from || !to) return;
    context.beginPath();
    context.moveTo(from.x, from.y);
    context.lineTo(to.x, to.y);
    context.stroke();
  }

  function draw(camera, surface, width, height) {
    if (overlay.hidden) return;
    if (overlay.width !== surface.width) overlay.width = surface.width;
    if (overlay.height !== surface.height) overlay.height = surface.height;
    context.setTransform(overlay.width / width, 0, 0, overlay.height / height, 0, 0);
    context.clearRect(0, 0, width, height);
    context.lineCap = "round";
    context.lineJoin = "round";
    context.font = "bold 8px system-ui, sans-serif";
    context.textAlign = "center";
    context.textBaseline = "middle";
    for (const { points } of sides) {
      for (const point of points) {
        if (!point) continue;
        point.world.setFromMatrixPosition(point.bone.matrixWorld).project(camera);
        point.x = (1 + point.world.x) * width / 2;
        point.y = (1 - point.world.y) * height / 2;
      }
    }
    for (const { points: [shoulder, hip, knee, elbow, ankle], color, letter } of sides) {
      context.strokeStyle = color;
      context.lineWidth = 2;
      context.setLineDash(letter === "R" ? [4, 3] : []);
      strokeLine(shoulder, elbow);
      strokeLine(shoulder, hip);
      strokeLine(hip, knee);
      strokeLine(knee, ankle);
    }
    context.setLineDash([]);
    for (const badge of badges) {
      badge.x = badge.point.x;
      badge.y = badge.point.y;
    }
    separateJointBadges(badges);
    for (const badge of badges) {
      const { point, letter, color, x, y } = badge;
      context.strokeStyle = color;
      context.fillStyle = color;
      context.lineWidth = 1.5;
      // Keep the origin marked even where the joint is behind another in this view.
      if (Math.hypot(x - point.x, y - point.y) > 2) {
        strokeLine(point, badge);
        context.beginPath();
        context.arc(point.x, point.y, 2, 0, Math.PI * 2);
        context.fill();
      }
      context.beginPath();
      if (letter === "L") context.arc(x, y, 7, 0, Math.PI * 2);
      else {
        context.moveTo(x, y - 9);
        context.lineTo(x + 9, y);
        context.lineTo(x, y + 9);
        context.lineTo(x - 9, y);
        context.closePath();
      }
      context.fill();
      context.strokeStyle = "#fff";
      context.stroke();
      context.fillStyle = "#fff";
      context.fillText(letter, x, y + 0.4);
    }
  }

  return { draw };
}

export async function createPreview(canvas, {
  clip, signal, quality, onProgress, onUnavailable, onAnimationFrame, onAnimationDraw, jointGuideCanvas, shoulderEffortCanvas
}) {
  const definition = clips.get(clip);
  if (!definition) throw new Error("This exercise has no detailed model");
  const smoother = quality === "smoother";
  // Check for usable graphics before downloading the model.
  const context = canvas.getContext("webgl2", {
    alpha: false,
    antialias: !smoother,
    failIfMajorPerformanceCaveat: true,
    powerPreference: "low-power"
  });
  if (!context) throw new Error("WebGL2 is unavailable");

  let rig;
  let rigScene;
  let scene;
  let renderer;
  let resizeObserver;
  let animator;
  let caption;
  let shoulderEffort;
  let frame = null;
  let playing = false;
  let disposed = false;

  function onContextLost(event) {
    event.preventDefault();
    dispose();
    onUnavailable();
  }

  function dispose() {
    if (disposed) return;
    disposed = true;
    playing = false;
    cancelFrame();
    canvas.removeEventListener("webglcontextlost", onContextLost);
    resizeObserver?.disconnect();
    caption?.remove();
    shoulderEffort?.hide();
    if (animator) {
      animator.stopAllAction();
      animator.uncacheRoot(rigScene);
    }
    if (rig) releaseResources([scene, ...rig.scenes]);
    renderer?.dispose();
    if (!context.isContextLost()) context.getExtension("WEBGL_lose_context")?.loseContext();
  }

  canvas.addEventListener("webglcontextlost", onContextLost);
  try {
    const response = await fetch(new URL(definition.url, import.meta.url), { credentials: "same-origin", signal });
    if (!response.ok) throw new Error("The detailed exercise model could not load");
    const buffer = await response.arrayBuffer();
    rig = await new GLTFLoader().parseAsync(buffer, "");
    if (disposed) {
      releaseResources(rig.scenes);
      throw new Error("The graphics context was lost before the model loaded");
    }
    if (signal.aborted) throw new DOMException("The preview was cancelled", "AbortError");

    rigScene = definition.sceneName
      ? rig.scenes[rig.parser.json.scenes.findIndex((entry) => entry.name === definition.sceneName)]
      : rig.scene;
    if (!rigScene) throw new Error("The detailed model is missing its scene");

    const cameraNamed = (name) => rig.cameras[rig.parser.json.cameras.findIndex((camera) => camera.name === name)];
    const front = definition.frontCamera ? cameraNamed(definition.frontCamera) : rig.cameras[0];
    const side = definition.sideCamera ? cameraNamed(definition.sideCamera) : rig.cameras[1];
    const views = { front, side };
    const animation = definition.actionId
      ? rig.animations.find((action) => action.userData.motion_id === definition.actionId)
      : rig.animations[0];
    if (!views.front?.isOrthographicCamera || !views.side?.isOrthographicCamera || !animation) {
      throw new Error("The detailed model is missing its cameras or animation");
    }
    const extra = definition.extraCamera && cameraNamed(definition.extraCamera);
    if (extra?.isOrthographicCamera && definition.bounds.extra) views.extra = extra;
    const motionId = definition.motionId ?? clip;
    const metadata = definition.actionId ? animation.userData
      : rigScene.children.find((object) => object.userData.motion_id === motionId)?.userData;
    const phases = readCoachPhases(metadata?.coach, animation.duration);
    const cues = [...phases].reverse();
    const timelinePhases = phases.filter(({ label, start, end }) => label && end > start);
    const guides = createJointGuides(jointGuideCanvas, rigScene);
    const inwardHold = phases.find(({ start, end }) => start === metadata?.coach?.hold?.start && end > start);
    if (clip === "shoulder-internal-rotation-hold" && shoulderEffortCanvas && inwardHold) {
      shoulderEffort = createShoulderEffort(shoulderEffortCanvas, rigScene, shoulderEffortGeometry);
    }
    if (phases.length) {
      caption = document.createElement("p");
      caption.className = "hint";
      caption.dataset.motionPhase = "";
      caption.hidden = true;
      const stage = jointGuideCanvas?.parentElement ?? canvas;
      stage.after(caption);
    }
    function cameraFrames(bounds) {
      return Object.entries(views).map(([view, camera]) => {
        const { left, bottom, right, top } = bounds[view];
        return {
          camera,
          centerX: (left + right) / 2,
          centerY: (bottom + top) / 2,
          halfWidth: (right - left) / 2,
          halfHeight: (top - bottom) / 2
        };
      });
    }
    const framing = cameraFrames(definition.bounds);
    const gripFraming = definition.gripBounds && cameraFrames(definition.gripBounds);
    const rack = gripFraming && rigScene.children.find((object) => object.userData.hide_in_grip_zoom);
    let gripFocus = false;
    let camera = views.side;
    const cadence = createFrameCadence();
    let speed = 1;
    let displayedTime = 0;
    let width;
    let height;
    let pixelRatio;
    let hasLayout = false;

    renderer = new WebGLRenderer({ canvas, context });
    scene = new Scene();
    scene.background = new Color("#f4f8f3");
    scene.add(rigScene);
    const floor = new GridHelper(2.5, 10, "#adbcaf", "#dce7dc");
    floor.position.set(0, definition.floorHeight ?? -0.003, definition.floorDepth);
    scene.add(floor);
    animator = new AnimationMixer(rigScene);
    const action = animator.clipAction(animation).play();
    animator.update(0);

    function getTimeline() {
      return { duration: animation.duration, seconds: displayedTime };
    }

    function draw() {
      if (disposed) return;
      displayedTime = action.time;
      if (!hasLayout) return;
      renderer.render(scene, camera);
      if (caption) {
        const phase = coachPhaseAt(cues, displayedTime, animation.duration);
        const effortHint = shoulderEffort?.show(phase === inwardHold, camera, canvas, width, height);
        const cue = effortHint ? `${phase.cue} ${effortHint}` : phase?.cue ?? "";
        if (cue !== caption.textContent) caption.textContent = cue;
      }
      guides?.draw(camera, canvas, width, height);
      if (onProgress) onProgress(getTimeline());
    }

    function resize(reframe = false) {
      if (disposed) return;
      const nextWidth = canvas.clientWidth;
      const nextHeight = canvas.clientHeight;
      if (!nextWidth || !nextHeight) {
        if (hasLayout) cadence.reset();
        hasLayout = false;
        cancelFrame();
        return;
      }
      const firstVisibleFrame = !hasLayout;
      hasLayout = true;
      const pixelBudget = 900 * 580;
      const nextRatio = Math.min(window.devicePixelRatio || 1, 1.5, Math.sqrt(pixelBudget / (nextWidth * nextHeight)));
      if (nextWidth !== width || nextHeight !== height || nextRatio !== pixelRatio) {
        width = nextWidth;
        height = nextHeight;
        pixelRatio = nextRatio;
        // Three resizes when setPixelRatio is called, so set both together.
        renderer.setDrawingBufferSize(width, height, pixelRatio);
      } else if (!reframe && !firstVisibleFrame) {
        return;
      }
      const aspect = width / height;
      for (const item of gripFocus ? gripFraming : framing) {
        const halfHeight = Math.max(item.halfHeight, item.halfWidth / aspect) * 1.14;
        const halfWidth = halfHeight * aspect;
        item.camera.left = item.centerX - halfWidth;
        item.camera.right = item.centerX + halfWidth;
        item.camera.top = item.centerY + halfHeight;
        item.camera.bottom = item.centerY - halfHeight;
        item.camera.updateProjectionMatrix();
      }
      draw();
      scheduleFrame();
    }

    function scheduleFrame() {
      if (playing && !disposed && hasLayout && frame === null) frame = requestAnimationFrame(tick);
    }

    function tick(now) {
      frame = null;
      if (!playing || disposed || !hasLayout) return;
      onAnimationFrame?.(now);
      const seconds = cadence.advance(now);
      if (seconds !== undefined) {
        const start = performance.now();
        animator.update(seconds * speed);
        draw();
        const drawCpuMs = performance.now() - start;
        const targetFps = onAnimationDraw && cadence.targetFps();
        cadence.observePaint(now, drawCpuMs);
        onAnimationDraw?.(now, targetFps, drawCpuMs);
      }
      scheduleFrame();
    }

    function play(next) {
      if (disposed || playing === next) return;
      playing = next;
      cadence.reset();
      if (playing) scheduleFrame();
      else cancelFrame();
    }

    resize();
    if (typeof ResizeObserver === "function") {
      resizeObserver = new ResizeObserver(() => resize());
      resizeObserver.observe(canvas);
    }
    return {
      antialias: context.getContextAttributes()?.antialias ?? null,
      supportsExtraView: Boolean(views.extra),
      setView(next) {
        if (disposed || !views[next]) return;
        if (caption) caption.hidden = false;
        if (camera === views[next]) return;
        camera = views[next];
        draw();
      },
      supportsGripFocus: Boolean(gripFraming),
      setGripFocus(next) {
        if (disposed || !gripFraming || gripFocus === next) return;
        gripFocus = next;
        if (rack) rack.visible = !gripFocus;
        resize(true);
      },
      setPlaying: play,
      setSpeed(next) { speed = next === 0.5 ? 0.5 : 1; },
      refreshLayout() { resize(); },
      supportsJointGuides: Boolean(guides),
      setJointGuides(next) {
        if (disposed || !guides || jointGuideCanvas.hidden === !next) return;
        jointGuideCanvas.hidden = !next;
        if (next && hasLayout) guides.draw(camera, canvas, width, height);
      },
      getTimeline,
      getPhases() { return timelinePhases.map(({ label, start, end }) => ({ label, start, end })); },
      seek(fraction) {
        if (disposed || !Number.isFinite(fraction)) return;
        // Updating the mixer at zero delta samples the precise pose, even at the last frame.
        action.time = Math.max(0, Math.min(1, fraction)) * animation.duration;
        animator.update(0);
        cadence.reset();
        draw();
      },
      dispose
    };
  } catch (error) {
    dispose();
    throw error;
  }

  function cancelFrame() {
    if (frame !== null) cancelAnimationFrame(frame);
    frame = null;
  }
}
