"use strict";

(() => {
  const exercises = {
    chair: {
      id: "chair-sit-to-stand",
      name: "High-chair sit-to-stand",
      dose: "2 × 8–12",
      focus: "Front thighs and glutes",
      primaryMuscles: ["quadriceps", "gluteus_maximus"],
      cue: "Plant both feet on the floor, stand from a stable high chair without pushing off with your arms and take three seconds to sit back down. Log the chair height and tempo."
    },
    bridge: {
      id: "glute-bridge",
      name: "Glute bridge",
      dose: "2 × 10–15",
      focus: "Glutes and back of the thighs",
      primaryMuscles: ["gluteus_maximus", "hamstrings"],
      cue: "Lie on your back with knees bent, feet flat and arms relaxed. Lift your hips a short way, pause for two seconds and lower slowly.",
      bandCue: "If the paused bodyweight sets are steady, try a light loop above the knees. Keep knees in line with toes and record the band."
    },
    calves: {
      id: "double-leg-calf-raise",
      name: "Two-leg calf raise",
      dose: "2 × 12–18",
      focus: "Calves",
      primaryMuscles: ["gastrocnemius", "soleus"],
      cue: "Rise onto the balls of both feet, pause at the top and lower slowly. Touch a stable counter for balance if needed."
    },
    hinge: {
      id: "hip-hinge",
      name: "Bodyweight hip hinge",
      dose: "2 × 8–12",
      focus: "Glutes and back of the thighs",
      primaryMuscles: ["gluteus_maximus", "hamstrings"],
      cue: "Start with both feet planted. Soften your knees, send your hips back with your back steady, then stand tall. Keep your arms relaxed.",
      demoVariant: {
        clip: "kickstand-hip-hinge",
        label: "kickstand",
        cue: "Step one foot half a step back. Keep the rear toes light as you send your hips back over the front foot. Keep both hips facing forward before returning to standing. Repeat on the other side."
      }
    },
    sideLift: {
      id: "supported-hip-abduction",
      name: "Supported sideways leg lift",
      dose: "2 × 8–12 per side",
      perSide: true,
      focus: "Side of the hip and standing-leg balance",
      primaryMuscles: ["gluteus_medius"],
      cue: "Touch a stable counter for balance. Shift onto one foot, then lift the other leg a short way sideways. Keep your toes forward and hips level. Set both feet down before switching.",
      bandCue: "Place a light loop above both knees. Keep one foot planted as you lift the other leg a short way sideways, then set it back down."
    },
    heelSlide: {
      id: "supine-heel-slide",
      name: "Lying alternating heel slide",
      dose: "2 × 6–10 per side",
      perSide: true,
      focus: "Abdominal control",
      primaryMuscles: ["abdominals"],
      cue: "Lie on your back with both knees bent. Exhale and slide one heel away along the mat. Keep the other foot planted, and stop before your back arches or your pelvis shifts. Slide the heel back before switching sides."
    },
    march: {
      id: "supine-march",
      name: "Lying alternating march",
      dose: "2 × 6–10 per side",
      perSide: true,
      focus: "Abdominal control",
      primaryMuscles: ["abdominals"],
      cue: "Lie on your back with both knees bent and your feet flat. Lift one whole foot a little from the hip, keeping that knee bent and the other foot flat. Keep your pelvis still. Put your whole foot back on the mat before switching sides."
    },
    deadBug: {
      id: "arms-down-dead-bug",
      name: "Arms-down dead bug",
      dose: "2 × 6–10 per side",
      perSide: true,
      focus: "Abdominal strength",
      primaryMuscles: ["abdominals"],
      cue: "Rest your head and arms on the mat with both knees bent above your hips. Exhale as you lower one heel toward the mat. Keep the opposite leg still and stop before your lower back arches. Bring the moving leg back before switching sides. Use a short tap or the lying march if needed."
    },
    curlUp: {
      id: "short-curl-up",
      name: "Short curl-up",
      dose: "2 × 8–15",
      focus: "Abdominal strength",
      primaryMuscles: ["rectus_abdominis"],
      cue: "Lie with knees bent, feet flat and arms relaxed beside you. Exhale and draw your ribs toward your pelvis so your shoulder blades lift a little. Keep your lower back supported and let your head follow the movement with your neck relaxed. Lower your shoulders and head slowly."
    }
  };

  const upperBodyExercises = [
    {
      id: "floor-push-up",
      name: "Regular floor push-up",
      dose: "2 × 6–12",
      setupPlaceholder: "e.g. chest depth or range",
      focus: "Push",
      primaryMuscles: ["pectoralis_major", "triceps"],
      cue: "Place your hands about shoulder-width apart and keep a straight line from head to heels. Angle the elbows diagonally back as you lower. Lower under control and press up smoothly without letting your hips sag."
    },
    {
      id: "single-arm-band-row",
      name: "Single-arm band row",
      dose: "2 × 8–12 per side",
      defaultResistance: "band-1",
      perSide: true,
      setupPlaceholder: "e.g. waist-height anchor, one step back",
      focus: "Pull",
      primaryMuscles: ["latissimus_dorsi", "middle_trapezius", "lower_trapezius"],
      cue: "Face a secure waist-height anchor with a long band. Keep your chest and hips facing forward. Pull one elbow close to your ribs until the upper arm lines up with your torso, then return slowly. Repeat on the other side."
    },
    {
      id: "shallow-wall-push-up",
      name: "Shallow wall push-up",
      dose: "2 × 8–12",
      setupPlaceholder: "e.g. feet 40 cm from wall",
      focus: "Push",
      primaryMuscles: ["pectoralis_major", "triceps"],
      cue: "Stand close to a solid wall with both palms at a comfortable chest height. Keep your body in line and angle your elbows down toward your sides. Bend them a little, then press back slowly. Stand farther away to increase the difficulty."
    },
    {
      id: "low-band-row",
      name: "Short-range low band row",
      dose: "1 × 8–12 to start",
      defaultResistance: "band-1",
      setupPlaceholder: "e.g. waist-height anchor, light band",
      focus: "Pull",
      primaryMuscles: ["latissimus_dorsi", "middle_trapezius", "lower_trapezius"],
      cue: "Use a light, long band on a secure fixed anchor around waist to lower-rib height. Keep your elbows close and pull only until your upper arms are in line with your torso, then return slowly. Keep the return controlled."
    }
  ];

  const morningExercises = [
    {
      id: "knee-warmup-slide",
      name: "Right heel slide",
      dose: "8 slow reps",
      primaryMuscles: [],
      cue: "Slide your right heel toward you, then back out. Use an easy range."
    },
    {
      id: "quad-set",
      name: "Right quad hold",
      dose: "6 × 5 sec",
      trackingType: "time",
      primaryMuscles: ["quadriceps"],
      cue: "Gently press the back of your knee into a small towel, then release."
    },
    {
      id: "shoulder-blade-set",
      name: "Shoulder blade set",
      dose: "6 × 5 sec",
      trackingType: "time",
      primaryMuscles: [],
      cue: "Rest your arms. Gently draw your shoulder blades back, then release. Keep your neck relaxed."
    },
    {
      id: "shoulder-internal-rotation-hold",
      name: "Right shoulder inward press",
      dose: "5 × 5 sec",
      trackingType: "time",
      primaryMuscles: [],
      cue: "Keep your right elbow by your ribs and bent about 90°. Place your left hand against your right palm. Gently try to turn your right forearm toward your belly. Match the pressure with your left hand so your right forearm stays still. Ease off without shrugging or twisting."
    }
  ];

  const shortCues = {
    "chair-sit-to-stand": "Plant both feet. Stand using your legs and sit back down over three seconds.",
    "glute-bridge": "Lift your hips a short way. Pause two seconds with your arms relaxed.",
    "double-leg-calf-raise": "Rise on both feet, pause, lower slowly. Use a stable counter for balance.",
    "hip-hinge": "Soften the knees and send your hips back. Stand tall with your arms relaxed.",
    "supported-hip-abduction": "Use a stable counter. Shift onto one foot, then lift the other sideways with toes forward and hips level.",
    "supine-heel-slide": "Slide one heel along the mat. Keep your pelvis still and the other foot planted.",
    "supine-march": "Lift one whole foot with your knee bent. Keep the other foot flat. Lower the lifted foot fully before switching sides.",
    "arms-down-dead-bug": "Rest your head and arms on the mat. Lower one heel while keeping the other leg still.",
    "short-curl-up": "Keep your feet flat and lower back supported. Lift your shoulder blades a little, then lower slowly.",
    "floor-push-up": "Keep your body straight and elbows angled back. Lower under control.",
    "single-arm-band-row": "Face the waist-height anchor and keep your hips square. Pull your elbow to the line of your torso.",
    "shallow-wall-push-up": "Stand close to the wall. Bend your elbows slightly, then press back slowly.",
    "low-band-row": "Use a secure low anchor. Keep elbows close and stop the pull at your torso."
  };

  const variationExercises = Object.values(exercises).flatMap((exercise) => {
    const variant = exercise.demoVariant ?? (exercise.bandCue && {
      clip: `${exercise.id}-band`,
      label: "with band",
      cue: exercise.bandCue
    });
    if (!variant) return [];
    return [{
      id: variant.clip,
      name: variant.label === "kickstand" ? "Kickstand hip hinge" : `${exercise.name} (${variant.label})`,
      cue: variant.cue,
      focus: exercise.focus,
      primaryMuscles: [...exercise.primaryMuscles],
      perSide: exercise.perSide || variant.label === "kickstand",
      defaultResistance: variant.label === "with band" ? "band-1" : undefined
    }];
  });

  const demoEquipment = {
    "chair-sit-to-stand": ["chair"],
    "glute-bridge-band": ["resistance_band"],
    "supported-hip-abduction": ["stable_support"],
    "supported-hip-abduction-band": ["stable_support", "resistance_band"],
    "single-arm-band-row": ["resistance_band", "band_anchor"],
    "low-band-row": ["resistance_band", "band_anchor"],
    "shallow-wall-push-up": ["wall"],
    "quad-set": ["towel"]
  };

  const demoExercises = [...Object.values(exercises), ...upperBodyExercises, ...morningExercises, ...variationExercises]
    .map((exercise) => ({
      ...exercise,
      demo: true,
      equipment: demoEquipment[exercise.id] ?? [],
      equipmentGroup: exercise.defaultResistance ? "minimal_equipment" : "bodyweight",
      difficulty: ["floor-push-up", "arms-down-dead-bug", "kickstand-hip-hinge"].includes(exercise.id)
        ? "intermediate" : "beginner"
    }));

  function node(tag, className, value) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (value) element.textContent = value;
    return element;
  }

  const reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)");
  const demoPlayers = new Map();
  const demoCards = new Map();
  const narration = window.FitnessNarration?.create();
  let inlineModelOwner = null;
  let narrator = null;
  let narrationPlaying = false;
  let modalOpen = false;
  const inlinePlaybackThreshold = 0.1;
  const demoObserver = typeof window.IntersectionObserver === "function"
    ? new window.IntersectionObserver((entries) => {
      for (const entry of entries) {
        demoPlayers.get(entry.target)?.setIntersection(entry.isIntersecting ? entry.intersectionRatio : 0);
        demoCards.get(entry.target)?.setCardVisible(entry.isIntersecting);
      }
    }, { threshold: [0, inlinePlaybackThreshold] })
    : null;

  function updateDemos() {
    for (const player of demoPlayers.values()) player.update();
  }

  narration?.onChange(({ playing }) => {
    narrationPlaying = playing;
    for (const player of demoPlayers.values()) player.updateNarration();
  });

  document.addEventListener("visibilitychange", updateDemos);
  reducedMotion?.addEventListener?.("change", updateDemos);

  function disposeDemos(root) {
    for (const picture of root.querySelectorAll(".inline-demo-picture")) {
      const player = demoPlayers.get(picture);
      demoObserver?.unobserve(picture);
      demoPlayers.delete(picture);
      player?.dispose();
    }
  }

  function uniqueTimelinePhase(phases, label, duration) {
    if (typeof label !== "string" || !label || !Number.isFinite(duration) || !Array.isArray(phases)) return undefined;
    const matches = phases.filter((phase) => phase?.label === label);
    if (matches.length !== 1) return undefined;
    const [phase] = matches;
    return Number.isFinite(phase.start) && phase.start >= 0 &&
      Number.isFinite(phase.end) && phase.end > phase.start && phase.end <= duration ? phase : undefined;
  }

  function timelinePosition(controller) {
    const { seconds, duration } = controller?.getTimeline() ?? {};
    if (!Number.isFinite(seconds) || !Number.isFinite(duration) || duration <= 0) return undefined;
    const fraction = Math.min(1, Math.max(0, seconds / duration));
    if (fraction === 1) return { fraction };
    const phases = controller.getPhases?.();
    const at = seconds + Number.EPSILON * duration;
    const current = Array.isArray(phases)
      ? phases.find((phase) => phase?.start <= at && at < phase.end)
      : undefined;
    const phase = uniqueTimelinePhase(phases, current?.label, duration);
    if (!phase) return { fraction };
    const elapsed = Math.max(0, seconds - phase.start) / (phase.end - phase.start);
    return { fraction, phaseLabel: phase.label, phaseFraction: elapsed };
  }

  function restoreTimelinePosition(controller, position) {
    const duration = controller.getTimeline()?.duration;
    const phase = uniqueTimelinePhase(controller.getPhases?.(), position.phaseLabel, duration);
    const fraction = phase
      ? (phase.start + (phase.end - phase.start) * position.phaseFraction) / duration
      : position.fraction;
    controller.seek(fraction);
  }

  function demoPicture(lazy, onProgress, poster) {
    const canvas = node("canvas", "exercise-demo-image exercise-demo-canvas");
    canvas.width = 640;
    canvas.height = 410;
    canvas.hidden = true;
    canvas.setAttribute("role", "img");
    const image = node("img", "exercise-demo-image");
    image.width = 640;
    image.height = 410;
    image.loading = lazy ? "lazy" : "eager";
    image.decoding = "async";
    const fallback = node("p", "hint", "Demo could not load.");
    fallback.hidden = true;
    image.addEventListener("error", () => {
      image.hidden = true;
      fallback.hidden = false;
    });

    let controller;
    let attempted = false;
    let activeClip;
    let activeView;
    let activePlaying;
    let pendingPosition;
    let speed = 1;
    return {
      elements: [canvas, image, fallback],
      show({ clip, alt, animate, visible, view }) {
        if (clip !== activeClip) {
          controller?.setClip(clip);
          activeView = undefined;
          pendingPosition = undefined;
          activeClip = clip;
        }
        canvas.setAttribute("aria-label", alt);
        image.alt = alt;
        if (visible && !attempted && !poster) {
          attempted = true;
          canvas.hidden = false;
          controller = window.FitnessMotion?.mount(canvas, clip, { onProgress });
          if (controller) {
            controller.setSpeed(speed);
            image.hidden = true;
            image.removeAttribute("src");
            fallback.hidden = true;
          } else {
            canvas.hidden = true;
          }
        }
        if (controller) {
          if (view !== activeView) controller.setView(view);
          if (animate !== activePlaying) controller.setPlaying(animate);
          activeView = view;
          activePlaying = animate;
          if (pendingPosition !== undefined) {
            restoreTimelinePosition(controller, pendingPosition);
            pendingPosition = undefined;
          }
          return true;
        }
        const suffix = animate && !poster && !document.getElementById("offline-workspace") ? ".gif" : "-still.webp";
        const source = `./exercise-demos/${poster ?? clip}${suffix}`;
        if (image.getAttribute("src") !== source) {
          image.hidden = false;
          fallback.hidden = true;
          image.src = source;
        }
        return false;
      },
      getTimeline() { return controller?.getTimeline(); },
      getPosition() { return timelinePosition(controller) ?? pendingPosition; },
      seek(fraction) {
        if (controller) controller.seek(fraction);
        else pendingPosition = { fraction };
      },
      restorePosition(position) {
        if (controller) restoreTimelinePosition(controller, position);
        else pendingPosition = position;
      },
      setSpeed(next) {
        speed = next;
        controller?.setSpeed(next);
      },
      dispose() {
        controller?.dispose();
      }
    };
  }

  const detailedClips = new Set([
    "floor-push-up", "hip-hinge", "knee-warmup-slide", "shoulder-internal-rotation-hold", "glute-bridge",
    "double-leg-calf-raise", "chair-sit-to-stand", "low-band-row", "arms-down-dead-bug", "short-curl-up",
    "kickstand-hip-hinge", "single-arm-band-row", "glute-bridge-band", "supported-hip-abduction", "quad-set",
    "shoulder-blade-set", "shallow-wall-push-up", "supine-heel-slide", "supine-march", "supported-hip-abduction-band"
  ]);
  const overheadViewClips = [
    "arms-down-dead-bug", "glute-bridge", "glute-bridge-band", "short-curl-up", "supine-heel-slide", "supine-march"
  ];
  const detailedFirstViews = new Map([
    ...overheadViewClips.map((id) => [id, "Overhead"]),
    ["floor-push-up", "Foot end"],
    ["shallow-wall-push-up", "Rear"]
  ]);
  const detailedClipViews = new Map([
    ...overheadViewClips.map((id) => [id, { standardFront: "Overhead" }]),
    ["shallow-wall-push-up", { standardFront: "Rear" }],
    ["low-band-row", {
      extraView: "Three-quarter", standardExtra: true,
      extraDescription: "Three-quarter view showing both hands, the short pull and the fixed band anchor"
    }],
    ["single-arm-band-row", {
      extraView: "Left side",
      sideDescription: "Right side showing the right elbow stopping at the torso line",
      extraDescription: "Left side showing the left elbow stopping at the torso line"
    }],
    ["knee-warmup-slide", { extraView: "Overhead" }],
    ["quad-set", { extraView: "Overhead" }],
    ["shoulder-blade-set", { extraView: "Rear", standardExtra: true }],
    ["shoulder-internal-rotation-hold", { extraView: "Three-quarter" }]
  ]);

  const catalogDemos = new Map([
    ["floor-push-up", {
      poster: "floor-push-up", view: "Foot end",
      sideDescription: "Right side, showing the plank position and how the shoulders and hips move together",
      cue: shortCues["floor-push-up"]
    }],
    ["fitnesslog-band-resisted-push-up", {
      poster: "band-resisted-push-up", view: "Foot end", extraView: "Three-quarter",
      frontDescription: "Foot-end view showing both hands and the position of the elbows",
      sideDescription: "Side view showing the planted hands and forefeet and how the shoulders and hips move together",
      extraDescription: "Raised view showing the band across the upper back and its ends under the palms",
      cue: "Pin the ends of a long band under both palms with the middle across your upper back. Keep your body in one line as you lower and press up."
    }],
    ["oedb-595", {
      poster: "standard-skipping", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing the handle position and both feet taking off and landing together",
      sideDescription: "Right side showing the forward rope turn and its clearance under both feet",
      cue: "Hold the handles just in front of your hips and turn the rope forward with small wrist circles. Jump once with both feet for each turn. Stay low and land softly on the balls of both feet."
    }],
    ["oedb-177", {
      poster: "cycling", view: "Front", extraView: "Three-quarter",
      frontDescription: "View down the handlebars showing lightly bent elbows and steady hips",
      sideDescription: "Right side showing the shoe on each pedal and the knee bend at the bottom of the stroke",
      cue: "Sit evenly on the saddle with your hands light on the bars and your elbows slightly bent. Keep your hips steady and your feet supported on the pedals. Let each knee stay slightly bent at the bottom of its stroke."
    }],
    ["oedb-1203", {
      poster: "single-leg-calf-raise", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing the weight on the left foot and the right foot off the floor",
      sideDescription: "Side view showing the left heel rising and returning to the flat floor",
      extraDescription: "Three-quarter view showing the standing foot, the lifted foot, and light counter contact",
      cue: "Stand on your left foot on a flat floor and touch a stable counter lightly for balance. Keep the standing knee nearly straight and the other foot lifted. Raise your heel, pause briefly, then lower it to the floor under control."
    }],
    ["oedb-622", {
      poster: "standing-machine-calf-raise", view: "Front", extraView: "Three-quarter",
      sideDescription: "Side view of the heels rising behind the platform while the forefeet stay in place",
      cue: "Set the pads on your shoulders and place the balls of both feet on the platform. Keep a slight bend in your knees as you lift both heels evenly, pause, and lower slowly."
    }],
    ["fitnesslog-bent-knee-glute-bridge-march", {
      poster: "glute-bridge-march", view: "Overhead", extraView: "Three-quarter",
      frontDescription: "Overhead view showing which knee lifts and when each foot returns",
      sideDescription: "Right side showing the hips staying lifted as each bent knee rises",
      extraDescription: "Three-quarter view showing one foot supporting the bridge while the opposite knee lifts",
      cue: "Lift into a bridge with both feet flat. Keep your pelvis level as you lift one bent knee. Place that foot fully back down before lifting the other. Lower your hips once both feet are planted again."
    }],
    ["oedb-1740", {
      poster: "single-leg-glute-bridge", view: "Front", extraView: "Three-quarter",
      sideDescription: "Right side, showing the planted foot, supported shoulders, and controlled hip lift",
      cue: "Lie on your back with one foot flat and the other leg long. Press through the planted foot to lift your hips. Keep your pelvis level and lower slowly. Switch legs after the set."
    }],
    ["fitnesslog-low-platform-step-up", {
      poster: "low-platform-step-up", view: "Front", extraView: "Three-quarter",
      sideDescription: "Right side, showing the planted lead foot, the trailing foot hovering, and the controlled step down",
      cue: "Plant your whole lead foot on a stable low step. Rise with your knee following your toes and your hips level. Pause with your trailing foot clear, then lower it to the floor before stepping down with your lead foot."
    }],
    ["fitnesslog-forward-step-down-heel-tap", {
      poster: "forward-step-down-heel-tap", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing the supporting knee tracking over the foot and the pelvis staying level",
      sideDescription: "Side view showing the supporting foot on the step and the opposite heel touching the floor ahead",
      extraDescription: "Three-quarter view showing both foot contacts and the edge of the step",
      cue: "Stand on a stable low step with one foot flat. Bend that knee to lower the opposite heel to the floor in front. Tap lightly, then rise using the leg on the step. Keep your supporting knee in line with its toes."
    }],
    ["fitnesslog-kneeling-band-lat-pulldown", {
      poster: "kneeling-band-lat-pulldown", view: "Front", extraView: "Three-quarter",
      sideDescription: "Right side, showing the high anchor, handles in front of the shoulders, and hips over knees",
      cue: "Kneel tall facing a secure overhead anchor. Start with long arms and light band tension. Pull both elbows toward your sides, pause, then let the handles rise slowly."
    }],
    ["fitnesslog-negative-pull-up", {
      poster: "negative-pull-up", view: "Front",
      sideDescription: "Right side, showing the platform, the feet moving clear, and the controlled descent",
      cue: "Start on a stable platform with your chin above the bar. Keep an overhand grip as your feet clear the platform. Lower slowly until your arms straighten, then use the platform to reset."
    }],
    ["oedb-1111", {
      poster: "incline-push-up", view: "Front",
      sideDescription: "Right side, showing the bench, planted forefeet, and the line from shoulders through hips to ankles",
      cue: "Set your palms just wider than your shoulders on a stable bench. Keep your legs long and bend your elbows diagonally back as your chest approaches the bench. Press evenly through both hands to rise."
    }],
    ["oedb-1218", {
      poster: "knee-push-up", view: "Front",
      sideDescription: "Right side, showing stationary knees and a straight line from the knees to the shoulders",
      cue: "Keep both knees and palms on the mat. Keep your shoulders, hips, and knees in one line as you bend your elbows. Lower your chest and hips together, then press evenly through your hands."
    }],
    ["oedb-454", {
      poster: "pike-push-up", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing both hands planted and the elbows bending evenly",
      sideDescription: "Right side showing the high hips, the head moving forward and down, and the elbows over the wrists near the bottom",
      extraDescription: "Three-quarter view showing the triangle formed by the head and both hands at the bottom",
      cue: "Lift your hips into an inverted V with both palms and forefeet planted. Lower your head just in front of your hands with your elbows over your wrists near the bottom. Keep your chin gently tucked, then press through both palms."
    }],
    ["openbody-band-pull-apart", {
      poster: "band-pull-apart", view: "Front",
      sideDescription: "Right side, showing the band moving from arm’s length to the chest",
      cue: "Stand tall with your arms forward and palms down. Pull both hands apart at chest height with long elbows and quiet hips. Pause with the band near your chest, then return slowly."
    }],
    ["oedb-1732", {
      poster: "resistance-band-face-pull", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing the hands separating and both elbows tracking outward",
      sideDescription: "Side view showing the face-height anchor, straight wrists, and steady trunk",
      extraDescription: "Three-quarter view showing both grips and their connection to the fixed anchor",
      cue: "Face a secure band anchor at face height. Bend your elbows outward, draw your hands to either side of your face, then ease the band forward. Stay tall and draw your shoulder blades together without shrugging."
    }],
    ["oedb-1366", {
      poster: "dumbbell-split-squat", view: "Front",
      sideDescription: "Right side, showing a flat front foot, raised rear heel and the back knee near the floor",
      cue: "With your right foot forward and your left heel raised, hold a dumbbell at each side. Lower by bending both knees. Keep your front heel planted, then stand up in the same stance. Switch your lead foot for the other side."
    }],
    ["oedb-1907", {
      poster: "bodyweight-split-squat", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing the lead knee tracking toward its toes and the feet keeping their width",
      sideDescription: "Side view showing a flat front foot, raised rear heel and back knee above the floor",
      extraDescription: "Three-quarter view showing both feet and the steps that switch the lead leg",
      cue: "Stand with one foot forward and your back heel lifted. Bend both knees to lower your back knee toward the floor, then rise through your front foot. Keep both feet in place and aim the front knee in the same direction as your toes."
    }],
    ["oedb-988", {
      poster: "bodyweight-bulgarian-split-squat", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing the lead knee following the toes and the pelvis facing forward",
      sideDescription: "Side view showing the full front sole on the floor, the rear instep on the support, and squat depth",
      extraDescription: "Three-quarter view showing both foot contacts and how they change when you switch sides",
      cue: "Rest the top of your rear foot on a sturdy support and plant your whole front foot. Bend your front hip and knee, keeping the knee in line with your toes. Drive through your front foot to stand."
    }],
    ["oedb-1083", {
      poster: "prone-ywt-raises", view: "Overhead",
      sideDescription: "Right side, showing the small chest lift and steady hips",
      cue: "Lie face down and look towards the mat. Lift your upper chest and arms slightly. Reach into a Y, bend your elbows into a W, then extend your arms sideways into a T before lowering."
    }],
    ["oedb-1215", {
      poster: "reverse-snow-angel", view: "Front", extraView: "Three-quarter",
      sideDescription: "Right side, showing the slight chest lift, hovering hands, and hips staying on the mat",
      cue: "Lie face down and reach overhead. Lift your hands and upper chest slightly. With your hips and legs on the mat, sweep both long arms wide toward your hips. Pause, then retrace the arc."
    }],
    ["oedb-2505", {
      poster: "dead-bug", view: "Front", extraView: "Three-quarter",
      frontDescription: "Overhead view showing the opposite arm and leg reaching as the other pair stays still",
      sideDescription: "Right side showing the low reach and the lower back staying against the mat",
      cue: "Point both hands up and start with your knees bent directly over your hips. Reach one arm overhead and extend the opposite leg without letting your lower back lift. Return slowly and switch sides."
    }],
    ["oedb-376", {
      poster: "lying-leg-raise", view: "Foot end", extraView: "Overhead",
      frontDescription: "Foot end showing both legs lifting and lowering together",
      sideDescription: "Side view showing the arc of the legs while the pelvis and lower back stay supported",
      cue: "Lie on your back with your arms beside you. Raise both legs together with your knees nearly straight. Pause, then lower slowly and stop before your lower back arches."
    }],
    ["oedb-978", {
      poster: "hanging-knee-raise", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing the overhand grip and both knees rising together",
      sideDescription: "Right side showing the still hang, pelvic curl, and slow return",
      cue: "Hang from a fixed bar with an overhand grip and long arms. Start from stillness. Raise both bent knees together and curl your pelvis toward your ribs. Lower slowly and return to a still hang."
    }],
    ["oedb-283", {
      poster: "hanging-leg-raise", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing the overhand grip and both legs lifting evenly",
      sideDescription: "Right side showing the arc of the nearly straight legs and the steady trunk",
      extraDescription: "Three-quarter view showing both hands on the bar and both feet clearing the floor",
      cue: "Hang from a fixed bar with an overhand grip and long arms. Raise both legs together with your knees nearly straight and your trunk steady. Pause at about hip height, then lower slowly to a still hang."
    }],
    ["oedb-1772", {
      poster: "reverse-crunch", view: "Front", extraView: "Three-quarter",
      frontDescription: "Overhead view showing both knees and hips moving evenly",
      sideDescription: "Right side showing the pelvic curl, steady knee bend, and upper back resting on the mat",
      cue: "Start with knees bent over your hips. Exhale and curl your pelvis toward your ribs while keeping your knee bend steady. Pause, then lower slowly to the starting position."
    }],
    ["oedb-2510", {
      poster: "hollow-body-hold", view: "Front", extraView: "Three-quarter",
      frontDescription: "Overhead view showing the arms reaching evenly and the legs staying together",
      sideDescription: "Right side showing the lower back against the mat with shoulder blades and heels lifted",
      cue: "Reach past your ears and keep your legs straight and together. Tuck your pelvis to press your lower back into the mat, then lift your shoulder blades and heels. Keep breathing as you hold."
    }],
    ["oedb-1573", {
      poster: "ab-wheel-rollout", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing both hands on the handles and the straight wheel path",
      sideDescription: "Right side showing the wheel on the floor, nearly straight elbows, and hips moving forward over planted knees",
      cue: "Kneel on a pad and brace with your pelvis slightly tucked. Roll straight ahead with long arms. Stop where you can keep your lower back steady, then roll back slowly."
    }],
    ["oedb-73", {
      poster: "flat-barbell-bench-press", view: "Three-quarter", extraView: "Overhead",
      sideDescription: "Right side, showing the bar path, planted feet, and back and hip support",
      cue: "Plant both feet and grip the bar evenly with your thumbs wrapped around it. Lower toward the middle of your chest, pause, then press up and slightly back over your shoulders."
    }],
    ["oedb-75", {
      poster: "dumbbell-bench-press", view: "Overhead",
      cue: "Plant your feet and keep your head, upper back and hips supported. Lower both dumbbells beside your chest with your wrists stacked over your forearms. Press up smoothly."
    }],
    ["oedb-1084", {
      poster: "dumbbell-floor-press", view: "Overhead",
      sideDescription: "Right side, slightly raised to show upper-arm contact and planted feet",
      cue: "Lie back with knees bent and both feet planted. Lower the dumbbells until the backs of your upper arms touch down lightly, with wrists over elbows. Pause, then press both weights up together."
    }],
    ["oedb-129", {
      poster: "machine-chest-press", view: "Front", extraView: "Three-quarter",
      sideDescription: "Right side, showing the handle path, steady back and planted feet",
      cue: "Adjust the seat so the handles line up with the middle of your chest. Sit against the pad with both feet flat. Press both handles forward with straight wrists, then return them slowly."
    }],
    ["oedb-371", {
      poster: "machine-leg-press", view: "Front", extraView: "Three-quarter",
      sideDescription: "Right side, showing the platform travel, back support, and knee bend",
      cue: "Keep both feet flat on the platform and your back and hips supported. Guide your knees in the direction of your toes as you press. Stop with a slight knee bend, then return slowly."
    }],
    ["oedb-2495", {
      poster: "machine-leg-curl", view: "Front", extraView: "Three-quarter",
      sideDescription: "Right side, showing the knee pivot, thigh pad and roller behind the ankles",
      cue: "Line up your knees with the pivot. Set the roller behind your ankles and the hold-down pad across your thighs. With your back supported, curl both heels down and back, then return slowly."
    }],
    ["oedb-369", {
      poster: "machine-leg-extension", view: "Front", extraView: "Three-quarter",
      sideDescription: "Right side, showing the knee pivot, the shin roller and the supported back",
      cue: "Line up your knees with the pivot and set the roller low on the fronts of your shins. Hold the handles, straighten your legs without locking your knees and lower slowly."
    }],
    ["oedb-1143", {
      poster: "machine-back-extension", view: "Front", extraView: "Three-quarter",
      sideDescription: "Right side, showing the hip hinge, thigh support and body alignment at the top",
      cue: "Plant both feet on the platform and set your ankles against the pads. With your upper thighs supported and arms folded, lower from your hips, then rise until your torso and legs form a straight line."
    }],
    ["oedb-348", {
      poster: "dumbbell-lateral-raise", view: "Front", extraView: "Three-quarter",
      sideDescription: "Right side, showing the slight forward path of the weights and the steady torso",
      cue: "Keep your feet planted and your elbows softly bent. Raise both dumbbells out and slightly forward to just below shoulder height, then lower them slowly."
    }],
    ["oedb-294", {
      poster: "barbell-hip-thrust", view: "Foot end", extraView: "Three-quarter",
      frontDescription: "Foot-end view showing both feet planted and the knees tracking in the direction of the toes",
      sideDescription: "Right side showing upper-back contact with the bench, the pad at the hip crease, and hip alignment at the top",
      cue: "Rest your upper back across the bench edge and steady the padded bar at your hip crease. Press through both planted feet until your shoulders, hips, and knees line up with your shins nearly vertical. Pause and lower with control."
    }],
    ["oedb-1388", {
      poster: "single-leg-romanian-deadlift", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing the standing knee over the foot and the hips staying level",
      sideDescription: "Right side showing the hips moving back as the torso and raised leg move together",
      cue: "Balance on one foot with a small bend in that knee. Send your hips back as your other leg reaches behind you. Keep your back long and your hips square. Pause, stand tall through the planted foot, and set both feet down before switching sides."
    }],
    ["oedb-1652", {
      poster: "dumbbell-romanian-deadlift", view: "Front", extraView: "Three-quarter",
      sideDescription: "Right side, showing the hips moving back, the slight knee bend, and both dumbbells passing just in front of the thighs and shins",
      cue: "Hold a dumbbell in each hand in front of your thighs. Plant both feet, soften your knees, and send your hips back. Keep the weights close to your legs and stand tall with both dumbbells rising together."
    }],
    ["oedb-184", {
      poster: "conventional-deadlift", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing the stance and both hands gripping outside the shins",
      sideDescription: "Right side showing the bar leaving the floor and staying close to the legs",
      cue: "Start with the bar on the floor over the middle of your feet. Grip overhand just outside your shins. Brace and push through both feet to stand tall with the bar close. Hinge back and bend your knees after the bar passes them to set it down slowly."
    }],
    ["oedb-960", {
      poster: "kettlebell-swing", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing the two-handed grip and even stance",
      sideDescription: "Right side showing the hips moving back and the kettlebell floating to chest height",
      cue: "Start with the bell on the floor a short distance in front of you. Hike it back between your thighs. Drive through your hips so the bell floats to chest height. Hinge as it swings back, and guide it to the floor after your last swing."
    }],
    ["oedb-687", {
      poster: "barbell-overhead-press", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing grip width and both arms pressing together",
      sideDescription: "Right side showing the bar path, the head clearing the bar, and the steady hips and knees",
      cue: "Start with the bar across the front of your shoulders. Keep your feet planted and your hips and knees still. Move your chin back as the bar rises, then bring your head under it after it clears your forehead. Lower to your shoulders with control."
    }],
    ["oedb-1700", {
      poster: "barbell-romanian-deadlift", view: "Front",
      cue: "Keep both feet planted and your knees slightly bent. Send your hips back with the bar close to your legs. Drive your hips forward to stand tall."
    }],
    ["openbody-row-dumbbell-bent-over-e48eb744f6", {
      poster: "bent-over-two-dumbbell-row", view: "Front", extraView: "Three-quarter",
      sideDescription: "Right side, showing the steady hip hinge, elbow path, and controlled lowering",
      cue: "Hold the two dumbbells with palms facing in. Hinge at your hips with soft knees and let both weights hang. Keep your torso steady as you pull your elbows toward your hips. Lower both weights slowly."
    }],
    ["oedb-2502", {
      poster: "single-arm-dumbbell-row", view: "Three-quarter", extraView: "Front",
      sideDescription: "Right side, showing the dumbbell path and both feet",
      cue: "For the right side shown, stagger your feet and brace your left palm. Keep your chest and hips facing the floor as you draw your right elbow toward your hip. Lower with control."
    }],
    ["oedb-1117", {
      poster: "seated-cable-row", view: "Three-quarter", extraView: "Front",
      cue: "Brace both feet with your knees slightly bent. Sit tall and pull the handle toward your lower ribs. Extend your arms slowly without rocking your trunk."
    }],
    ["openbody-lat-pulldown-cable-e54b244975", {
      poster: "cable-lat-pulldown", view: "Front", extraView: "Three-quarter",
      sideDescription: "Right side, showing the bar path in front of the head and the steady thighs and torso",
      cue: "Secure your thighs under the pads and plant both feet. With a closed overhand grip slightly wider than your shoulders, keep your torso steady as you drive your elbows down and draw the bar toward your upper chest. Return it slowly."
    }],
    ["oedb-1194", {
      poster: "cable-pallof-press", view: "Front", extraView: "Three-quarter",
      sideDescription: "Side view of the forward handle path and steady hips",
      cue: "Stand with your left side to the chest-height cable for the side shown. Keep both feet planted. Press the handle straight ahead with both hands, pause with your ribs and hips facing forward, and return slowly. Repeat facing the other way."
    }],
    ["openbody-squat-barbell-high-bar-45849dfcd0", {
      poster: "high-bar-back-squat", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing the grip, planted feet, and knees following the toes",
      sideDescription: "Right side showing the bar high on the upper back, the bar path, and the squat depth",
      cue: "Start with the bar across your upper traps and hold it steady with both hands. Keep both feet planted. Bend your hips and knees together, with your knees following your toes. Lower toward parallel with control, pause briefly, then press through both feet to stand."
    }],
    ["oedb-1312", {
      poster: "bodyweight-squat", view: "Front",
      cue: "Plant your whole foot with your toes a little out. Bend at your hips and knees, letting your knees follow your toes. Lower to a depth you can control, then press through both feet to stand."
    }],
    ["oedb-2494", {
      poster: "band-terminal-knee-extension", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing the right knee tracking over the planted foot",
      sideDescription: "Right side showing the band anchor and the knee moving from a slight bend toward straight",
      extraDescription: "Three-quarter view showing the split stance and band contact just above the knee",
      cue: "Face a fixed anchor at knee height. The right foot is forward and flat, with the band just above the back of the knee. Keep your hips level as you gently straighten the knee, then return to the slight bend."
    }],
    ["oedb-475", {
      poster: "pull-up", view: "Front",
      cue: "Use a closed overhand grip just wider than your shoulders. Keep your legs quiet as you pull your elbows down. Bring your chin above the bar with your neck neutral, then lower under control."
    }],
    ["openbody-pull-up-band-assisted-3e8addc4e3", {
      poster: "band-assisted-pull-up", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing the overhand grip and the right foot in the loop",
      sideDescription: "Right side showing the band change length and the controlled descent",
      extraDescription: "Three-quarter view showing the bar anchor and the loop supporting the right foot",
      cue: "Keep one foot seated in the loop and both hands fixed on the bar. Draw your elbows down until your chin clears the bar. Lower steadily until your arms are long and the band stretches again."
    }],
    ["oedb-194", {
      poster: "parallel-bar-dips", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing both hands on the parallel bars and the feet clear of the floor",
      sideDescription: "Right side showing the slight forward lean, elbows bending back, and depth of the dip",
      cue: "Support yourself on stable parallel bars with straight arms and your feet clear. Let your chest lean slightly forward as you bend your elbows back. Lower with control as your shoulders approach elbow height, then press back up to straight arms."
    }],
    ["oedb-152", {
      poster: "chin-up", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing the underhand grip and both elbows tracking evenly",
      sideDescription: "Right side showing the elbows moving in front of the ribs and the chin clearing the bar",
      cue: "Hang with palms toward you and thumbs wrapped around the bar. Keep your legs still and draw your elbows down in front of your ribs. Pause with your chin above the bar, then lower slowly to a long hang."
    }],
    ["oedb-1435", {
      poster: "scapular-pull-up", view: "Rear", extraView: "Front",
      sideDescription: "Right side, angled to show the short body lift and long elbows",
      cue: "Hang with a closed overhand grip. Draw both shoulder blades down and slightly together to lift a little with straight elbows. Pause, then lower to a steady hang."
    }],
    ["oedb-1198", {
      poster: "inverted-row", view: "Overhead",
      sideDescription: "Right side, slightly raised to show the heels and torso",
      cue: "Take a closed overhand grip on a fixed low bar. Plant both heels and keep your hips and chest in one line as you pull toward the bar and lower slowly."
    }],
    ["workoutdb-resistance-band-standing-an-fe6fc7dc0d", {
      poster: "standing-anti-rotation-hold", view: "Front",
      sideDescription: "Right side, angled to show how the hands move forward against the band",
      cue: "Stand sideways to a secure chest-height band anchor. Reach straight forward with both hands. Hold and breathe without turning your shoulders or hips. Return slowly."
    }],
    ["openbody-mountain-climber", {
      poster: "mountain-climbers", view: "Front", extraView: "Three-quarter",
      frontDescription: "Elevated front view showing the planted palms and the two legs switching",
      sideDescription: "Right side showing the forward foot hovering and the hips staying steady",
      cue: "Start in a high plank with both palms flat under your shoulders. Bring one knee toward your ribs with the forward foot hovering. Switch legs quickly while keeping your hips steady, then return to a straight plank."
    }],
    ["oedb-2507", {
      poster: "forearm-plank", view: "Overhead",
      cue: "Plant your forearms with elbows under your shoulders. Tuck your toes, lift your knees, and hold a straight line from head to heels. Breathe steadily, then lower your knees under control."
    }],
    ["openyoga-plank", {
      poster: "high-plank", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing both hands under the shoulders and the level pelvis",
      sideDescription: "Side view showing the shoulders over the wrists and the line from head to heels",
      extraDescription: "Three-quarter view showing both palms and forefeet in contact with the mat",
      cue: "Set both palms under your shoulders and tuck your toes. Lift your knees into a straight line from head to heels. Breathe steadily with your hips level, then lower your knees gently."
    }],
    ["fitnesslog-forearm-side-plank", {
      poster: "side-plank", view: "Three-quarter", extraView: "Overhead",
      sideDescription: "Level with the floor, facing the model’s chest",
      cue: "For the left side shown, stack your feet and plant your left forearm with the elbow under your shoulder. Lift your hips until your trunk and legs form one line. Keep your shoulders and hips stacked. Lower under control."
    }],
    ["fitnesslog-alternating-forward-lunge", {
      poster: "forward-lunge", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing the lead knee tracking in the same direction as the toes on each side",
      sideDescription: "Side view showing the forward step, both knees bending, and the return to standing",
      cue: "Step forward and plant the whole lead foot. Bend both knees, keeping your lead knee in line with your toes. Push through the lead foot to return to standing, then switch legs."
    }],
    ["oedb-986", {
      poster: "side-lunge", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing both feet planted, one knee bending, and the opposite leg staying long",
      sideDescription: "Right side showing the hips sitting back as the loaded knee bends",
      cue: "Start in a wide stance with both feet flat. Sit your hips back and bend one knee in the direction of your toes while keeping the other leg long. Stand tall at center and repeat on the other side."
    }],
    ["oedb-1102", {
      poster: "reverse-lunge", view: "Front", extraView: "Three-quarter",
      frontDescription: "Front view showing the lead knee tracking in the direction of the toes on each side",
      sideDescription: "Side view showing the step back, the planted front heel, and the rear forefoot supporting the lunge",
      extraDescription: "Three-quarter view showing both foot contacts and the two knees as you lower",
      cue: "Step back onto the ball of one foot and bend both knees. Keep your front foot flat and let that knee follow your toes. Lower the rear knee toward the floor, then rise through your front foot and switch sides."
    }],
    ["oedb-718", {
      poster: "wall-sit", view: "Front",
      cue: "Lean against the wall with your feet forward and flat. Slide your back down to a depth you can hold. Keep your knees pointing along your toes and breathe steadily. Push through both feet to slide back up."
    }],
    ["oedb-203", {
      poster: "dumbbell-goblet-squat", view: "Front",
      cue: "Cup one end of a vertical dumbbell close to your chest. Keep both feet planted, bend at your hips and knees, and let your knees follow your toes. Press through both feet to stand."
    }],
    ["oedb-92", {
      poster: "dumbbell-biceps-curl", view: "Front",
      cue: "Start with the palms facing forward, wrists straight and elbows close to your sides. Bend both elbows to lift the dumbbells. Keep your shoulders steady as you lower the weights."
    }],
    ["oedb-1572", {
      poster: "bird-dog", view: "Overhead", extraView: "Three-quarter",
      extraDescription: "Three-quarter view showing the planted hand and opposite knee as the other arm and leg reach",
      cue: "Start with hands beneath shoulders and knees beneath hips. Reach one arm forward and the opposite leg back. Keep your shoulders and hips level, then return to the mat and switch sides."
    }]
  ]);

  const catalogDemoAliases = new Map([
    ["oedb-580", "fitnesslog-forearm-side-plank"],
    ["oedb-989", "oedb-988"],
    ["oedb-999", "oedb-1102"],
    ["oedb-1551", "floor-push-up"],
    ["oedb-2509", "fitnesslog-forearm-side-plank"],
    ["workoutdb-ab-wheel-kneeling-rollout-2e993470ef", "oedb-1573"],
    ["fitnesslog-standing-band-pallof-hold", "workoutdb-resistance-band-standing-an-fe6fc7dc0d"]
  ]);

  function catalogDemoId(exerciseId) {
    const id = catalogDemoAliases.get(exerciseId) ?? exerciseId;
    return catalogDemos.has(id) ? id : null;
  }

  function detailedPicture(clip, onViewMode, onProgress, {
    poster, onError, jointGuides = false, phasePicker, cameraControls, fallbackControls = []
  } = {}) {
    const standard = demoPicture(Boolean(poster), onProgress, poster);
    const stage = node("div");
    const standardStage = node("div");
    standardStage.append(...standard.elements);
    stage.append(standardStage);
    const choice = actionButton(poster ? "Try 3D again" : "Detailed 3D");
    choice.hidden = Boolean(poster);
    const status = node("p", "hint");
    status.setAttribute("role", "status");
    status.hidden = true;
    const guideToggle = jointGuides ? actionButton("Joint guides") : null;
    const gripToggle = jointGuides && clip === "oedb-475" ? actionButton("Grip close-up") : null;
    const guideLegend = jointGuides ? node("p", "hint demo-joint-legend",
      "L and R mark the model’s sides. Watch each upper arm at the shoulder, the thigh at the hip, and how the thigh and shin meet at the knee.") : null;
    let options;
    let request;
    let enhanced;
    let canvas;
    let outputStage;
    let guidesOn = false;
    let gripFocus = false;
    let speed = 1;

    function showGuides() {
      if (!guideToggle) return;
      const available = Boolean(enhanced?.supportsJointGuides);
      const active = available && guidesOn;
      guideToggle.hidden = !available;
      guideToggle.setAttribute("aria-pressed", String(active));
      guideLegend.hidden = !active;
      enhanced?.setJointGuides(active);
    }

    guideToggle?.addEventListener("click", () => {
      guidesOn = !guidesOn;
      showGuides();
    });
    showGuides();

    function showGrip() {
      if (!gripToggle) return;
      const available = Boolean(enhanced?.supportsGripFocus);
      gripToggle.hidden = !available;
      gripToggle.setAttribute("aria-pressed", String(available && gripFocus));
      if (available) enhanced.setGripFocus(gripFocus);
    }

    gripToggle?.addEventListener("click", () => {
      gripFocus = !gripFocus;
      showGrip();
    });
    showGrip();

    function showStatus(message) {
      status.textContent = message;
      status.hidden = !message;
    }

    function showStandard() {
      const position = timelinePosition(enhanced);
      request?.abort();
      request = null;
      enhanced?.dispose();
      enhanced = null;
      outputStage?.remove();
      outputStage = null;
      canvas = null;
      showGuides();
      showGrip();
      choice.disabled = false;
      choice.textContent = poster ? "Try 3D again" : "Detailed 3D";
      choice.hidden = Boolean(poster);
      phasePicker?.update([]);
      standardStage.hidden = false;
      onViewMode(false);
      return position;
    }

    function show(next) {
      options = next;
      if (!enhanced) return standard.show(next);
      canvas.setAttribute("aria-label", next.alt);
      enhanced.setView(next.view);
      enhanced.setPlaying(next.animate);
      return true;
    }

    function unavailable(hadRetryFocus = false) {
      const focused = document.activeElement;
      const returnFocus = (guideToggle && focused === guideToggle) || (gripToggle && focused === gripToggle) ||
        (phasePicker && focused === phasePicker.select) || cameraControls?.contains(focused) ||
        fallbackControls.some((control) => control.contains(focused)) || (hadRetryFocus && focused === document.body);
      restoreStandard();
      choice.hidden = false;
      if (returnFocus) choice.focus({ preventScroll: true });
      showStatus(poster ? "3D demo unavailable. You can still use the image and form cues."
        : "Showing the standard demo. Detailed 3D could not load.");
      onError?.();
    }

    function restoreStandard() {
      const position = showStandard();
      show(options);
      if (position !== undefined) standard.restorePosition(position);
      onProgress?.(standard.getTimeline());
    }

    async function open() {
      if (enhanced || request) return;
      const current = new AbortController();
      const hadRetryFocus = document.activeElement === choice;
      request = current;
      choice.disabled = true;
      showStatus("Loading detailed 3D…");
      try {
        const { createPreview } = await import("./animations/viewer.js");
        if (request !== current) return;
        const output = node("canvas", "exercise-demo-image exercise-demo-canvas");
        output.width = 1;
        output.height = 1;
        output.setAttribute("role", "img");
        const overlay = jointGuides ? node("canvas", "demo-joint-overlay") : null;
        const effortOverlay = clip === "shoulder-internal-rotation-hold" ? node("canvas", "demo-joint-overlay") : null;
        outputStage = output;
        if (overlay || effortOverlay) {
          outputStage = node("div", "demo-joint-stage");
          outputStage.append(output);
          for (const [layer, name] of [[overlay, "data-joint-guides"], [effortOverlay, "data-shoulder-effort"]]) {
            if (!layer) continue;
            layer.hidden = true;
            layer.setAttribute("aria-hidden", "true");
            layer.setAttribute(name, "");
            outputStage.append(layer);
          }
        }
        outputStage.hidden = true;
        stage.append(outputStage);
        canvas = output;
        const player = await createPreview(output, {
          clip,
          signal: current.signal,
          quality: window.FitnessMotionQuality?.read(),
          onProgress: (position) => { if (enhanced && canvas === output) onProgress?.(position); },
          onUnavailable: () => { if (canvas === output) unavailable(hadRetryFocus && request === current); },
          jointGuideCanvas: overlay,
          shoulderEffortCanvas: effortOverlay
        });
        if (request !== current) {
          player.dispose();
          return;
        }
        request = null;
        const position = standard.getPosition();
        enhanced = player;
        player.setSpeed(speed);
        standard.show({ ...options, animate: false, visible: false });
        standardStage.hidden = true;
        choice.disabled = false;
        choice.textContent = "Standard 3D";
        choice.hidden = Boolean(poster);
        onViewMode(true, player.supportsExtraView);
        showStatus("");
        show(options);
        if (position !== undefined) restoreTimelinePosition(player, position);
        showGuides();
        showGrip();
        phasePicker?.update(player.getPhases?.() ?? [], player.getTimeline().duration);
        outputStage.hidden = false;
        player.refreshLayout?.();
        if (hadRetryFocus && (document.activeElement === choice || document.activeElement === document.body)) {
          const target = poster ? cameraControls?.querySelector('[aria-pressed="true"]') : choice;
          target?.focus({ preventScroll: true });
        }
        onProgress?.(player.getTimeline());
      } catch {
        if (request === current) unavailable(hadRetryFocus);
      }
    }

    function release() {
      if (!enhanced && !request) return;
      restoreStandard();
      showStatus("");
    }

    choice.addEventListener("click", () => {
      if (enhanced) release();
      else open();
    });

    return {
      elements: [stage, status],
      choice,
      guideToggle,
      gripToggle,
      guideLegend,
      open,
      release,
      show,
      getTimeline() { return (enhanced ?? standard).getTimeline(); },
      getPosition() { return timelinePosition(enhanced) ?? standard.getPosition(); },
      seek(fraction) { (enhanced ?? standard).seek(fraction); },
      restorePosition(position) {
        if (enhanced) restoreTimelinePosition(enhanced, position);
        else standard.restorePosition(position);
      },
      setSpeed(next) {
        speed = next;
        standard.setSpeed(next);
        enhanced?.setSpeed(next);
      },
      dispose() {
        showStandard();
        standard.dispose();
      }
    };
  }

  const frontPreferred = new Set([
    "oedb-73", "oedb-622", "oedb-986",
    "supported-hip-abduction", "supported-hip-abduction-band", "shoulder-blade-set", "shoulder-internal-rotation-hold",
    "oedb-1083", "oedb-1435", "oedb-2502", "openbody-band-pull-apart", "fitnesslog-kneeling-band-lat-pulldown",
    "fitnesslog-low-platform-step-up", "oedb-1740", "oedb-1215", "oedb-129", "oedb-371", "oedb-2495", "oedb-369", "oedb-348", "oedb-1652",
    "openbody-lat-pulldown-cable-e54b244975", "oedb-1194", "openbody-row-dumbbell-bent-over-e48eb744f6",
    "openbody-pull-up-band-assisted-3e8addc4e3"
  ]);
  const footEndViews = new Set(["floor-push-up", "knee-warmup-slide", "quad-set"]);

  function actionButton(value, className = "demo-option") {
    const button = node("button", `button quiet ${className}`, value);
    button.type = "button";
    return button;
  }

  function demoControls(exercise, onPlayback, onView, onNarrate, onRepeat, {
    extraView, frontDescription, sideDescription, extraDescription
  } = {}) {
    const playback = actionButton("", "inline-demo-action demo-playback");
    playback.addEventListener("click", onPlayback);
    const views = node("div", "demo-choice-group");
    views.setAttribute("role", "group");
    views.setAttribute("aria-label", `Camera view for ${exercise.name}`);
    const clipViews = detailedClipViews.get(exercise.id);
    const sharedExtra = clipViews?.standardExtra;
    const standardFront = clipViews?.standardFront ?? "Front";
    const front = actionButton(standardFront);
    const side = actionButton("Side");
    front.setAttribute("aria-label", footEndViews.has(exercise.id) ? "Front view from the foot end" : `${standardFront} view`);
    side.setAttribute("aria-label", "Side view");
    if (frontDescription) {
      front.setAttribute("aria-description", frontDescription);
      front.title = frontDescription;
    }
    if (sideDescription) {
      side.setAttribute("aria-description", sideDescription);
      side.title = sideDescription;
    }
    front.addEventListener("click", () => onView("front"));
    side.addEventListener("click", () => onView("side"));
    views.append(front, side);
    const extraLabel = extraView ?? (sharedExtra ? clipViews.extraView : null);
    const extra = extraLabel ? actionButton(extraLabel) : null;
    if (extra) {
      extra.hidden = !sharedExtra;
      extra.setAttribute("aria-label", `${extraLabel} view`);
      const description = extraDescription ?? clipViews?.extraDescription;
      if (description) {
        extra.setAttribute("aria-description", description);
        extra.title = description;
      }
      extra.addEventListener("click", () => onView("extra"));
      views.append(extra);
    }
    const voice = node("div", "demo-choice-group");
    voice.setAttribute("role", "group");
    voice.setAttribute("aria-label", `Voice cues for ${exercise.name}`);
    const narrate = actionButton("Narrate");
    const repeat = actionButton("Repeat");
    narrate.addEventListener("click", onNarrate);
    repeat.setAttribute("aria-label", `Repeat narration for ${exercise.name}`);
    repeat.addEventListener("click", onRepeat);
    voice.append(narrate, repeat);
    voice.hidden = !narration;
    return { playback, views, front, side, extra, voice, narrate, repeat };
  }

  function demoTimeline(onSeek, onSpeed) {
    const field = node("label", "demo-timeline");
    field.hidden = true;
    const position = node("input");
    position.type = "range";
    position.min = "0";
    position.max = "100";
    position.step = "1";
    position.value = "0";
    const readout = node("span", "demo-timeline-time");
    readout.setAttribute("aria-hidden", "true");
    field.append(node("span", "", "Animation position"), position, readout);
    const halfSpeed = actionButton("Half speed");
    halfSpeed.hidden = true;
    halfSpeed.setAttribute("aria-pressed", "false");
    let speed = 1;
    let lastReadout;
    position.addEventListener("input", () => onSeek(Number(position.value) / 100));
    halfSpeed.addEventListener("click", () => onSpeed(speed === 1 ? 0.5 : 1));
    return {
      field,
      halfSpeed,
      setSpeed(next) {
        speed = next;
        halfSpeed.setAttribute("aria-pressed", String(next === 0.5));
      },
      update(timeline) {
        const hidden = !timeline;
        if (field.hidden !== hidden) field.hidden = halfSpeed.hidden = hidden;
        if (!timeline) return;
        const { duration, seconds } = timeline;
        const at = seconds.toFixed(1);
        const total = duration.toFixed(1);
        const nextReadout = `${at} / ${total} s`;
        if (nextReadout === lastReadout) return;
        lastReadout = nextReadout;
        position.value = String(Math.round(seconds / duration * 100));
        position.setAttribute("aria-valuetext", `${at} of ${total} seconds`);
        readout.textContent = nextReadout;
      }
    };
  }

  function demoPhasePicker(onSeek) {
    const field = node("label", "demo-phase-picker");
    field.hidden = true;
    const select = node("select");
    field.append(node("span", "", "Jump to phase"), select);
    let fractions = [];
    select.addEventListener("change", () => {
      if (select.value === "") return;
      const fraction = fractions[Number(select.value)];
      if (fraction !== undefined) onSeek(fraction);
    });
    return {
      field,
      select,
      clear() { select.value = ""; },
      update(phases, duration) {
        field.hidden = phases.length === 0;
        fractions = phases.map(({ start }) => start / duration);
        const prompt = node("option", "", "Choose a phase");
        prompt.value = "";
        const options = phases.map(({ label }, index) => {
          const option = node("option", "", label);
          option.value = String(index);
          return option;
        });
        select.replaceChildren(prompt, ...options);
        select.value = "";
      }
    };
  }

  function renderFormGuide(exercise) {
    if (!exercise.catalogId || exercise.archived) return null;
    const guide = window.FitnessExerciseGuides?.get(exercise.catalogId);
    if (!guide) return null;

    const details = node("details", "exercise-form-guide");
    details.append(node("summary", "", "How to do it"));
    const steps = node("dl");
    for (const [label, value] of [["Setup", guide.setup], ["Movement", guide.movement], ["Form check", guide.check]]) {
      steps.append(node("dt", "", label), node("dd", "", value));
    }
    details.append(steps);

    if (guide.publisher && guide.url) {
      try {
        const url = new URL(guide.url);
        if (url.protocol === "https:" && !url.username && !url.password) {
          const link = node("a", "", guide.publisher);
          link.href = url.href;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          const source = node("p", "hint", "Form reference · ");
          source.append(link);
          details.append(source);
        }
      } catch {
        // A missing reference should not hide the written guide.
      }
    }
    return details;
  }

  function renderDemo(exercise) {
    const catalogDemo = catalogDemos.get(exercise.catalogDemo);
    const formGuide = renderFormGuide(exercise);
    if (!exercise.demo && !catalogDemo) {
      return formGuide ?? node("p", "hint library-exercise-cue", exercise.cue || (exercise.archived
        ? "This exercise is preserved in your log."
        : "A form demo is not available for this exercise."));
    }
    const variant = exercise.demoVariant ?? (exercise.bandCue && {
      clip: `${exercise.id}-band`,
      label: "light loop",
      cue: exercise.bandCue
    });
    const demo = node("div", catalogDemo ? "inline-demo inline-demo-detailed" : "inline-demo");
    const picture = node("div", "inline-demo-picture");
    const caption = node("div", "inline-demo-caption");
    const cue = node("p", "inline-demo-cue", catalogDemo?.cue ?? shortCues[exercise.id] ?? exercise.cue);
    const enlarge = actionButton("Enlarge", "inline-demo-action");
    enlarge.setAttribute("aria-label", `Enlarge ${exercise.name} animation`);
    const controls = node("div", "inline-demo-controls");
    const inlineControls = demoControls(exercise, togglePlayback, selectView, toggleNarration, toggleRepeat, {
      frontDescription: catalogDemo?.frontDescription,
      sideDescription: catalogDemo?.sideDescription
    });
    const inlineTimeline = catalogDemo ? demoTimeline((fraction) => seekDemo(inline, fraction), setPlaybackSpeed) : null;
    const inline = catalogDemo ? detailedPicture(exercise.catalogDemo, (active) => {
      inlineControls.views.hidden = !active;
    }, inlineTimeline.update, {
      poster: catalogDemo.poster,
      onError() {
        inlineUnavailable = true;
        if (inlineModelOwner === player) inlineModelOwner = null;
        update();
      }
    }) : demoPicture(true);
    if (catalogDemo) {
      inlineControls.front.textContent = catalogDemo.view;
      inlineControls.front.setAttribute("aria-label", `${catalogDemo.view} view`);
    }
    controls.append(inlineControls.playback, enlarge);
    if (inlineTimeline) controls.append(inlineTimeline.halfSpeed);
    const switchVersion = actionButton("", "inline-demo-action");
    if (variant) controls.append(switchVersion);
    controls.append(inlineControls.views, inlineControls.voice);
    picture.append(...inline.elements);
    const transcript = node("details", "demo-transcript");
    const transcriptText = node("p", "hint");
    transcript.append(node("summary", "", "Voice cue transcript"), transcriptText);
    caption.append(cue);
    if (inlineTimeline) caption.append(inlineTimeline.field);
    caption.append(controls, transcript);
    if (formGuide) caption.append(formGuide);
    demo.append(picture, caption);

    let current = null;
    let intersection = demoObserver ? 0 : 1;
    let cardVisible = !demoObserver;
    let playbackOverride;
    let playbackSpeed = 1;
    let inlineUnavailable = false;
    const sharedExtra = detailedClipViews.get(exercise.id)?.standardExtra;
    let view = sharedExtra ? "extra" : frontPreferred.has(exercise.id) ? "front" : "side";
    const repeatedNarrationClips = new Set();
    let preview;
    const activeClip = () => exercise.catalogDemo ?? current?.clip ?? exercise.id;
    const player = {
      update,
      updateNarration,
      setIntersection(fraction) {
        intersection = fraction;
        update();
      },
      setCardVisible(value) {
        cardVisible = value;
        if (!canNarrate()) stopNarration();
      },
      dispose() {
        stopNarration();
        demoObserver?.unobserve(demo);
        demoCards.delete(demo);
        if (inlineModelOwner === player) inlineModelOwner = null;
        inline.dispose();
        closePreview(false);
      }
    };

    function wantsMotion() {
      if (catalogDemo && !preview && inlineModelOwner !== player) return false;
      return playbackOverride ?? !reducedMotion?.matches;
    }

    function togglePlayback() {
      if (catalogDemo && !preview && inlineModelOwner !== player) {
        if (!inlineUnavailable) playbackOverride = true;
        inlineUnavailable = false;
        inlineModelOwner = player;
        updateDemos();
        return;
      }
      playbackOverride = !wantsMotion();
      if (playbackOverride) preview?.phasePicker.clear();
      update();
    }

    function seekDemo(picture, fraction) {
      playbackOverride = false;
      update();
      picture.seek(fraction);
    }

    function setPlaybackSpeed(next) {
      playbackSpeed = next;
      inline.setSpeed(next);
      inlineTimeline?.setSpeed(next);
      preview?.picture.setSpeed(next);
      preview?.timeline.setSpeed(next);
    }

    function selectView(next) {
      view = next;
      update();
    }

    function canNarrate() {
      return !document.hidden && (Boolean(preview) || (cardVisible && !modalOpen));
    }

    function updateNarration() {
      const clip = activeClip();
      const script = window.FitnessNarration?.transcript(clip) ?? "";
      transcript.hidden = !script;
      transcriptText.textContent = script;
      const canSpeak = narration?.canSpeak(clip) ?? false;
      const speaking = narrator === player && narrationPlaying;
      for (const group of [inlineControls, preview?.controls]) {
        if (!group) continue;
        group.voice.hidden = !canSpeak;
        group.narrate.textContent = speaking ? "Mute" : "Narrate";
        group.narrate.setAttribute("aria-label", speaking ? `Mute narration for ${exercise.name}` : `Narrate ${exercise.name}`);
        group.repeat.setAttribute("aria-pressed", String(repeatedNarrationClips.has(clip)));
      }
    }

    function toggleNarration() {
      const clip = activeClip();
      if (!narration?.canSpeak(clip) || !canNarrate()) return;
      if (narrator !== player) {
        const previous = narrator;
        narrator = null;
        narration.stop();
        previous?.updateNarration();
        narrator = player;
        narration.setClip(clip);
        narration.setRepeat(repeatedNarrationClips.has(clip));
      }
      narration.toggle();
    }

    function toggleRepeat() {
      const clip = activeClip();
      const repeat = !repeatedNarrationClips.has(clip);
      if (repeat) repeatedNarrationClips.add(clip);
      else repeatedNarrationClips.delete(clip);
      if (narrator === player) narration.setRepeat(repeat);
      updateNarration();
    }

    function stopNarration() {
      if (narrator !== player) return;
      narrator = null;
      narration.stop();
      updateNarration();
    }

    function showMotion(picture, buttons, clip, alt, visible, cameraView = view) {
      const action = picture === inline && inlineUnavailable ? "Retry" : wantsMotion() ? "Pause" : "Play";
      buttons.playback.textContent = catalogDemo && action !== "Pause" ? `${action} 3D` : action;
      buttons.playback.setAttribute("aria-label", `${action} ${exercise.name} ${catalogDemo ? "3D demo" : "animation"}`);
      buttons.views.hidden = !picture.show({ clip, alt, animate: wantsMotion() && visible, visible, view: cameraView });
      buttons.front.setAttribute("aria-pressed", String(cameraView === "front"));
      buttons.side.setAttribute("aria-pressed", String(cameraView === "side"));
      buttons.extra?.setAttribute("aria-pressed", String(cameraView === "extra"));
    }

    function update() {
      const clip = activeClip();
      const alt = `Form for ${exercise.name}${current ? `, ${current.label} version` : ""}.`;
      const inlineOnscreen = intersection > 0 && !document.hidden && !modalOpen;
      const inlineVisible = inlineOnscreen && intersection >= inlinePlaybackThreshold;
      showMotion(inline, inlineControls, clip, alt, inlineVisible);
      if (catalogDemo) {
        // A partly clipped picture stops animating. Keep the existing
        // context until it leaves the viewport to avoid rebuilding on scroll.
        if (!inlineOnscreen || inlineModelOwner !== player) inline.release();
        else if (inlineVisible) inline.open();
      }
      if (preview) {
        const previewView = preview.extraSelected ? "extra" : view;
        const availableView = previewView === "extra" && preview.missingSharedExtra ? "front" : previewView;
        showMotion(preview.picture, preview.controls, clip, alt, !document.hidden && preview.visible, availableView);
        preview.timeline.update(preview.picture.getTimeline());
      }
      if (!canNarrate()) stopNarration();
      updateNarration();
    }

    function observePreviewMedia() {
      if (!preview || !window.IntersectionObserver) return;
      const presentation = preview;
      presentation.observer?.disconnect();
      const visibleMedia = new Set();
      // Observe the media itself so the dialog's visible controls do not keep it playing.
      const observer = new window.IntersectionObserver((entries) => {
        if (preview !== presentation || presentation.observer !== observer) return;
        for (const { target, isIntersecting, intersectionRatio } of entries) {
          if (isIntersecting && intersectionRatio >= inlinePlaybackThreshold) visibleMedia.add(target);
          else visibleMedia.delete(target);
        }
        const visible = visibleMedia.size > 0;
        if (presentation.visible === visible) return;
        presentation.visible = visible;
        update();
      }, { threshold: [0, inlinePlaybackThreshold] });
      presentation.observer = observer;
      for (const media of presentation.dialog.querySelectorAll(".exercise-demo-image")) observer.observe(media);
    }

    function closePreview(restoreFocus) {
      if (!preview) return;
      const { dialog, picture, observer } = preview;
      const position = picture.getPosition();
      observer?.disconnect();
      preview = null;
      picture.dispose();
      modalOpen = false;
      dialog.remove();
      updateDemos();
      if (position !== undefined) inline.restorePosition(position);
      if (restoreFocus && enlarge.isConnected) enlarge.focus({ preventScroll: true });
    }

    enlarge.addEventListener("click", () => {
      const dialog = node("dialog", "exercise-preview-dialog");
      const clip = activeClip();
      if (typeof dialog.showModal !== "function") {
        const suffix = wantsMotion() && !catalogDemo ? ".gif" : "-still.webp";
        window.open(`./exercise-demos/${catalogDemo?.poster ?? clip}${suffix}`, "_blank", "noopener");
        return;
      }
      const heading = node("div", "exercise-preview-heading");
      const title = node("h2", "", exercise.name);
      const close = actionButton("Close");
      close.autofocus = true;
      const actions = node("div", "inline-demo-controls exercise-preview-actions");
      const clipViews = detailedClipViews.get(clip);
      const expandedControls = demoControls(exercise, togglePlayback, (next) => {
        preview.extraSelected = next === "extra" && !sharedExtra;
        if (preview.extraSelected) update();
        else selectView(next);
      }, toggleNarration, toggleRepeat, catalogDemo ?? clipViews);
      expandedControls.playback.hidden = Boolean(catalogDemo);
      const phasePicker = demoPhasePicker((fraction) => seekDemo(expanded, fraction));
      const timeline = demoTimeline((fraction) => {
        phasePicker.clear();
        seekDemo(expanded, fraction);
      }, setPlaybackSpeed);
      const standardFrontText = expandedControls.front.textContent;
      const standardFrontLabel = expandedControls.front.getAttribute("aria-label");
      const expanded = catalogDemo || detailedClips.has(clip) ? detailedPicture(clip, (detailed, supportsExtraView) => {
        const alternateView = detailed && (catalogDemo?.view ?? detailedFirstViews.get(clip));
        expandedControls.front.textContent = alternateView || standardFrontText;
        expandedControls.front.setAttribute("aria-label", alternateView ? `${alternateView} view` : standardFrontLabel);
        if (catalogDemo) expandedControls.playback.hidden = expandedControls.views.hidden = !detailed;
        if (expandedControls.extra) expandedControls.extra.hidden = detailed ? !supportsExtraView : !sharedExtra;
        if (preview && !supportsExtraView) preview.extraSelected = false;
        if (preview && sharedExtra) {
          const wasMissing = Boolean(preview.missingSharedExtra);
          preview.missingSharedExtra = detailed && !supportsExtraView;
          if (view === "extra" && preview.missingSharedExtra !== wasMissing) update();
        }
        observePreviewMedia();
      }, timeline.update, {
        poster: catalogDemo?.poster, jointGuides: true, phasePicker, cameraControls: expandedControls.views,
        fallbackControls: catalogDemo ? [expandedControls.playback, timeline.halfSpeed, timeline.field] : [],
        onError: update
      }) : demoPicture(false, timeline.update);
      actions.append(expandedControls.playback, timeline.halfSpeed, expandedControls.views, expandedControls.voice);
      if (expanded.choice) actions.append(expanded.choice);
      if (expanded.guideToggle) actions.append(expanded.guideToggle);
      if (expanded.gripToggle) actions.append(expanded.gripToggle);
      heading.append(title, close);
      dialog.setAttribute("aria-label", exercise.name);
      dialog.append(heading, ...expanded.elements, timeline.field, actions, phasePicker.field);
      if (expanded.guideLegend) dialog.append(expanded.guideLegend);
      close.addEventListener("click", () => dialog.close());
      dialog.addEventListener("close", () => closePreview(true), { once: true });
      const position = inline.getPosition();
      preview = {
        dialog, picture: expanded, controls: expandedControls, timeline, phasePicker, visible: true
      };
      expanded.setSpeed(playbackSpeed);
      timeline.setSpeed(playbackSpeed);
      modalOpen = true;
      document.body.append(dialog);
      dialog.showModal();
      observePreviewMedia();
      updateDemos();
      if (position !== undefined) expanded.restorePosition(position);
      expanded.open?.();
    });
    switchVersion.addEventListener("click", () => {
      stopNarration();
      current = current ? null : variant;
      cue.textContent = current?.cue ?? shortCues[exercise.id] ?? exercise.cue;
      switchVersion.textContent = current ? "Standard" : variant.label;
      update();
    });
    if (variant) switchVersion.textContent = variant.label;
    demoPlayers.set(picture, player);
    demoObserver?.observe(picture);
    if (narration) {
      demoCards.set(demo, player);
      demoObserver?.observe(demo);
    }
    update();
    return demo;
  }

  const library = window.FitnessLibrary;
  const adjustSchedule = document.getElementById("workout-adjust-schedule");
  adjustSchedule?.addEventListener("click", () => {
    if (adjustSchedule.dataset.date && library.scheduleAvailable()) {
      library.scheduleEditor(adjustSchedule.dataset.date, adjustSchedule);
    }
  });

  function sessionFor(day, date) {
    if (!day) return null;
    const scheduled = date ? library.planned(date) : null;
    const dateSlot = scheduled?.day === day;
    const routine = dateSlot ? scheduled.routine : library.routine(day);
    if (!routine) return null;
    const exercises = routine.exercises.map(({ exerciseId, sets, reps, durationSeconds, restSeconds, pairedWithNext,
      progression, targetResistance, setTargets }) => {
      const exercise = library.getExercise(exerciseId);
      const individual = Boolean(setTargets?.length);
      return {
        ...exercise,
        id: exerciseId,
        dose: individual ? `${sets} planned ${sets === 1 ? "set" : "sets"}` : library.routineDose(exercise, sets, reps, progression, durationSeconds),
        progression: individual ? undefined : progression,
        targetSets: sets,
        targetReps: reps,
        ...(individual ? { setTargets } : {}),
        ...(targetResistance === undefined ? {} : { targetResistance }),
        ...(durationSeconds === undefined ? {} : { targetDurationSeconds: durationSeconds }),
        ...(restSeconds === undefined ? {} : { targetRestSeconds: restSeconds }),
        pairedWithNext: pairedWithNext === true
      };
    });
    return {
      day, name: routine.name, routineId: routine.id, exercises,
      intervals: routine.intervals ?? null,
      hasOverride: dateSlot && scheduled.hasOverride === true,
      program: dateSlot ? scheduled.program : undefined,
      rotation: dateSlot ? scheduled.rotation : undefined
    };
  }

  function knownExercises(records) {
    const ids = new Set(library.routineExercises());
    const savedNames = new Map();
    for (const date of Object.keys(records).sort()) {
      const entry = records[date];
      if (entry.chairReps != null) ids.add("chair-sit-to-stand");
      for (const { exerciseId, name } of entry.quickWorkout?.exercises ?? []) savedNames.set(exerciseId, name);
      for (const session of Object.values(entry.workouts ?? {})) {
        for (const id of Object.keys(session)) ids.add(id);
      }
    }
    const exercises = [...ids].map((id) => {
      const exercise = library.getExercise(id);
      return [id, exercise.archived && savedNames.has(id) ? { ...exercise, name: savedNames.get(id) } : exercise];
    });
    exercises.sort(([, a], [, b]) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id));
    return new Map(exercises);
  }

  function renderSessionHeading(session, recordedOnly, preview, date) {
    const heading = document.getElementById("daily-session-title");
    const note = document.getElementById("daily-session-note");
    document.getElementById("strength-done").hidden = preview || (!session && !recordedOnly);
    document.getElementById("jump-to-workout").hidden = !session && !recordedOnly;
    const scheduled = date ? library.planned(date) : null;
    const skipped = scheduled?.hasOverride && !scheduled.routine;
    const program = session ? session.program : scheduled?.program;
    const programNote = program && `${program.name} · Week ${program.week} of ${program.totalWeeks}`;
    const rotation = session ? session.rotation : scheduled?.rotation;
    const rotationNote = rotation && (rotation.completed ? "Rotation workout complete" : preview ?
      "Rotation preview · advances when you finish a workout" : "Next in your rotation");
    let detail = "";
    if (recordedOnly) {
      heading.textContent = "Recorded workout";
      detail = skipped ? "The planned workout for this date was skipped." : "";
    } else if (session) {
      heading.textContent = session.name;
      detail = !session.exercises.length ? "Add exercises to this routine in Library."
        : session.hasOverride ? "One-off schedule change" : "";
    } else if (skipped) {
      heading.textContent = "Workout skipped";
      detail = program ? "One-off schedule change" : "The weekly routine still applies on other dates.";
    } else {
      heading.textContent = "No workout scheduled";
      if (!program) detail = "Create a routine and assign it to weekdays.";
    }
    note.textContent = [!recordedOnly && programNote, rotationNote, detail].filter(Boolean).join(" · ");
  }

  function loggedStrength(entry) {
    return Boolean(entry?.strength || entry?.rotationCompletion ||
      Object.values(entry?.workouts ?? {}).some((session) => Object.values(session).some((sets) => sets.length)));
  }

  function renderDay(date, record, records = {}) {
    const log = window.FitnessLog;
    const strip = document.getElementById("daily-week");
    const { day, routine } = library.planned(date);
    const today = log.today();
    const start = log.monday(date);
    const version = String(library.version());
    const logged = library.weekdays.map((_, index) => {
      const key = log.shift(start, index);
      const entry = key === date ? record ?? records[key] : records[key];
      return entry?.quickWorkout ? "quick" : loggedStrength(entry) ? "strength" : "";
    });
    const recorded = logged.join(",");
    if (adjustSchedule) {
      adjustSchedule.dataset.date = date;
      adjustSchedule.hidden = !library.scheduleAvailable();
    }
    if (strip.dataset.start !== start || strip.dataset.today !== today ||
        strip.dataset.planVersion !== version || strip.dataset.logged !== recorded) {
      const { min, max } = document.getElementById("day");
      const days = library.weekdays.flatMap((_, index) => {
        const key = log.shift(start, index);
        if (key < min || key > max) return [];
        const { routine: scheduledRoutine, hasOverride, rotation } = library.planned(key);
        const quick = logged[index] === "quick";
        const saved = logged[index] === "strength";
        const scheduleLabel = scheduledRoutine
          ? `${scheduledRoutine.name}${hasOverride ? ", schedule changed" : rotation?.completed ? ", rotation workout complete"
            : rotation ? ", next in rotation if training" : ""}`
          : hasOverride ? "Workout skipped" : saved ? "" : "No workout";
        const label = quick ? "Quick workout logged" : [saved && "Workout logged", (!saved || key >= today) && scheduleLabel]
          .filter(Boolean).join(", ");
        const shortLabel = quick || rotation?.completed ? "Done" : saved ? "Logged"
          : scheduledRoutine ? (hasOverride ? "Changed" : rotation ? "Next" : "Plan")
          : (hasOverride ? "Skip" : "");
        const display = new Date(`${key}T00:00:00Z`);
        const button = node("button", "daily-week-day");
        button.type = "button";
        button.dataset.date = key;
        button.dataset.kind = quick || saved || (scheduledRoutine && (!rotation || rotation.completed)) ? "strength" : "rest";
        button.classList.toggle("daily-week-today", key === today);
        button.setAttribute("aria-label", `${log.formatDate(key, { weekday: "long", day: "numeric", month: "short" })}, ${label}${key === today ? ", today" : ""}`);
        button.append(
          node("span", "daily-week-weekday", display.toLocaleDateString(undefined, { weekday: "short", timeZone: "UTC" })),
          node("strong", "daily-week-date", String(display.getUTCDate())),
          node("span", "daily-week-label", shortLabel)
        );
        return button;
      });
      strip.replaceChildren(...days);
      strip.dataset.start = start;
      strip.dataset.today = today;
      strip.dataset.planVersion = version;
      strip.dataset.logged = recorded;
    }
    for (const button of strip.querySelectorAll("button")) {
      if (button.dataset.date === date) button.setAttribute("aria-current", "date");
      else button.removeAttribute("aria-current");
    }
    document.getElementById("training").hidden = record?.rideMinutes == null;
    return routine ? day : "";
  }

  function monthCalendar({ min, max, selected, choose }) {
    const log = window.FitnessLog;
    const byId = (id) => document.getElementById(id);
    const dialog = byId("workout-calendar");
    const opener = byId("open-workout-calendar");
    const monthTitle = byId("workout-calendar-month");
    const body = byId("workout-calendar-dates");
    const detail = byId("workout-calendar-plan");
    const previous = byId("workout-calendar-prev");
    const next = byId("workout-calendar-next");
    const latest = byId("workout-calendar-latest");
    const arrow = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };
    const monthStep = { PageUp: -1, PageDown: 1 };
    let records = {};
    let shown;
    let latestDate;

    function inRange(date) {
      return /^\d{4}-\d{2}-\d{2}$/.test(date) && date >= min && date <= max;
    }

    function nearMonth(date, amount) {
      const current = new Date(`${date}T00:00:00Z`);
      const year = current.getUTCFullYear();
      const month = current.getUTCMonth() + amount;
      const days = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
      return new Date(Date.UTC(year, month, Math.min(current.getUTCDate(), days))).toISOString().slice(0, 10);
    }

    function savedActivities(date) {
      const entry = records[date];
      return [loggedStrength(entry), entry?.rideMinutes > 0];
    }

    function marker(kind) {
      const mark = node("span", kind ? `workout-month-marker ${kind}` : "workout-month-marker");
      mark.setAttribute("aria-hidden", "true");
      return mark;
    }

    function forecast(date, today) {
      if (date < today || !library.scheduleAvailable()) return null;
      const { routine, hasOverride, rotation } = library.planned(date);
      if (!routine) return hasOverride ? { label: "Workout skipped" } : null;
      if (rotation?.completed) return null;
      if (rotation) return { label: date === today ? `Next in rotation · ${routine.name}` : "Rotation advances when you complete a workout" };
      return { label: `Planned workout · ${routine.name}`, fixed: true };
    }

    function render(focusDate = false) {
      const month = shown.slice(0, 7);
      const start = new Date(`${month}-01T00:00:00Z`);
      const mondayIndex = (start.getUTCDay() + 6) % 7;
      const days = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + 1, 0)).getUTCDate();
      const today = log.today();
      const current = selected();
      const rows = [];
      let focus;
      let focusedPlan = "";
      for (let first = 1 - mondayIndex; first <= days; first += 7) {
        const row = node("tr");
        for (let day = first; day < first + 7; day += 1) {
          const cell = node("td");
          row.append(cell);
          if (day < 1 || day > days) continue;
          const date = `${month}-${String(day).padStart(2, "0")}`;
          if (!inRange(date)) continue;
          const [workout, ride] = savedActivities(date);
          const planned = forecast(date, today);
          const button = node("button", "workout-month-day");
          button.type = "button";
          button.dataset.date = date;
          button.tabIndex = date === shown ? 0 : -1;
          if (date === shown) {
            focus = button;
            focusedPlan = planned?.label ?? "";
          }
          if (date === today) button.setAttribute("aria-current", "date");
          cell.setAttribute("aria-selected", String(date === current));
          button.setAttribute("aria-label", [log.formatDate(date, { weekday: "long", day: "numeric", month: "long", year: "numeric" }),
            date === today && "today", workout && "workout logged", ride && "bike ride logged", planned?.label,
            date > today && "preview"].filter(Boolean).join(", "));
          const markers = node("span", "workout-month-day-markers");
          if (workout) markers.append(marker());
          if (ride) markers.append(marker("workout-month-ride"));
          if (planned?.fixed) markers.append(marker("workout-month-planned"));
          button.append(node("span", "", String(day)), markers);
          cell.append(button);
        }
        rows.push(row);
      }
      const label = log.formatDate(shown, { month: "long", year: "numeric" });
      if (monthTitle.textContent !== label) monthTitle.textContent = label;
      previous.disabled = !inRange(nearMonth(shown, -1));
      next.disabled = !inRange(nearMonth(shown, 1));
      latestDate = Object.keys(records).reduce((last, date) =>
        date > last && date <= today && inRange(date) && savedActivities(date).some(Boolean) ? date : last, "");
      latest.hidden = !latestDate;
      body.replaceChildren(...rows);
      detail.textContent = focusedPlan;
      detail.hidden = !focusedPlan;
      if (focusDate) focus?.focus();
    }

    function move(date, focusDate) {
      if (!inRange(date)) return;
      shown = date;
      render(focusDate);
    }

    function selectDate(date) {
      if (inRange(date) && choose(date)) dialog.close();
    }

    function navigateMonth(amount, limit) {
      const date = nearMonth(shown, amount);
      move(date, date.slice(0, 7) === limit.slice(0, 7));
    }

    opener.addEventListener("click", () => {
      if (dialog.open) return;
      shown = selected();
      render();
      dialog.showModal();
      body.querySelector('[tabindex="0"]')?.focus();
    });
    dialog.addEventListener("close", () => {
      if (!dialog.open && !opener.closest("[hidden]")) opener.focus({ preventScroll: true });
    });
    previous.addEventListener("click", () => navigateMonth(-1, min));
    next.addEventListener("click", () => navigateMonth(1, max));
    latest.addEventListener("click", () => selectDate(latestDate));
    body.addEventListener("click", (event) => selectDate(event.target.closest("button[data-date]")?.dataset.date));
    body.addEventListener("keydown", (event) => {
      const date = event.target.closest("button[data-date]")?.dataset.date;
      if (!date || event.altKey || event.ctrlKey || event.metaKey) return;
      let destination;
      if (Object.hasOwn(arrow, event.key)) destination = log.shift(date, arrow[event.key]);
      else if (Object.hasOwn(monthStep, event.key)) destination = nearMonth(date, monthStep[event.key] * (event.shiftKey ? 12 : 1));
      else if (event.key === "Home" || event.key === "End") {
        destination = log.shift(log.monday(date), event.key === "Home" ? 0 : 6);
      } else return;
      event.preventDefault();
      move(destination, true);
    });
    return {
      refresh(newRecords) {
        records = newRecords;
        if (dialog.open) render(body.contains(document.activeElement));
      },
      close() { if (dialog.open) dialog.close(); }
    };
  }

  window.WorkoutPlan = {
    demoExercises, sessionFor, knownExercises, renderDemo, renderFormGuide, disposeDemos, renderDay, renderSessionHeading,
    monthCalendar, catalogDemoId,
    hasDetailedDemo: (exerciseId) => detailedClips.has(exerciseId) || Boolean(catalogDemoId(exerciseId)),
    hasCatalogDemo: (exerciseId) => Boolean(catalogDemoId(exerciseId))
  };
})();
