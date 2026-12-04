"use strict";

(() => {
  // Original form cues tied to the exact active catalog variants and their teaching references.
  const guides = {
    "oedb-1907": {
      setup: "Stand with one foot forward and your back heel lifted.",
      movement: "Bend both knees to lower your back knee toward the floor, then rise through your front foot.",
      check: "Keep both feet in place and aim the front knee in the same direction as your toes.",
      publisher: "BumptUp",
      url: "https://info.bumptup.org/2023/06/13/split-squat/"
    },
    "openyoga-plank": {
      setup: "Support yourself on straight arms with palms under your shoulders and toes on the floor.",
      movement: "Brace your trunk and hold the position while breathing steadily.",
      check: "Keep your hips in line with your shoulders and heels.",
      publisher: "National Academy of Sports Medicine",
      url: "https://www.nasm.org/resource-center/exercise-library/straight-arm-plank"
    },
    "oedb-636": {
      setup: "Lie face down with both legs straight and both arms reaching overhead, palms facing each other.",
      movement: "Lift both arms and both legs a little, then lower them together with control.",
      check: "Keep your gaze down and your trunk steady throughout the lift.",
      publisher: "American Council on Exercise",
      url: "https://www.acefitness.org/resources/everyone/exercise-library/9/supermans/"
    },
    "oedb-1823": {
      setup: "Lie on your side with bent knees, stacked hips and feet together.",
      movement: "Slowly raise your top knee, then lower it to meet the bottom knee.",
      check: "Keep your feet touching and your upper hip stacked over the lower one.",
      publisher: "American Academy of Orthopaedic Surgeons",
      url: "https://www.orthoinfo.org/bodypart/hip-thigh/hip-conditioning-program/"
    },
    "openbody-calf-stretch-standing-gastro-63794c1ff6": {
      setup: "Rest one heel on a low, stable step with that leg straight and your standing leg slightly bent.",
      movement: "Hinge forward and gently draw the raised toes toward your shin with the hand on that side.",
      check: "Keep the heel supported and your back straight as you feel a gentle pull in the calf.",
      publisher: "FitnessProgramer",
      url: "https://fitnessprogramer.com/exercise/standing-gastrocnemius-calf-stretch/"
    },
    "oedb-1967": {
      setup: "Sit tall on a flat bench, plant both feet, and bring the dumbbells beside your shoulders.",
      movement: "Press both weights overhead, then lower them smoothly to shoulder height.",
      check: "Keep your torso steady and finish with the weights above your shoulders.",
      publisher: "Barbell Logic",
      url: "https://barbell-logic.com/gym-shorts-seated-dumbbell-press/"
    },
    "oedb-2504": {
      setup: "Stand with a dumbbell at each thigh and your palms facing inward.",
      movement: "Curl one dumbbell toward the front of your shoulder, lower it slowly, then repeat with the other arm.",
      check: "Keep your upper arm beside your ribs and your wrist straight.",
      publisher: "American Council on Exercise",
      url: "https://www.acefitness.org/resources/everyone/exercise-library/10/hammer-curl/"
    },
    "oedb-1116": {
      setup: "Stand with an equally weighted dumbbell in each hand beside your hips.",
      movement: "Walk forward at a steady, controlled pace.",
      check: "Keep your trunk upright and your shoulders level as you walk.",
      publisher: "NSCA Coach",
      url: "https://www.nsca.com/education/articles/nsca-coach/increase-hip-and-trunk-stability-with-loaded-carries"
    },
    "oedb-1706": {
      setup: "Hold the dumbbells at your sides with your rear foot on a bench and your front foot flat on the floor.",
      movement: "Bend your front hip and knee to lower, then press through the front foot to rise.",
      check: "Keep the front foot planted and let its knee follow the direction of your toes.",
      publisher: "National Academy of Sports Medicine",
      url: "https://www.nasm.org/resource-center/exercise-library/bulgarian-split-squat"
    },
    "oedb-1732": {
      setup: "Face a secure band anchor at face height with your arms reaching toward it.",
      movement: "Bend your elbows outward, draw your hands to either side of your face, then ease the band forward.",
      check: "Stay tall and draw your shoulder blades together without shrugging.",
      publisher: "NSCA Coach",
      url: "https://www.nsca.com/contentassets/b65087f4bf1a4ae4b3178735dfc0ad56/coach-6.4.1-strength-training-practices-for-rowing-part-1-reducing-injuries.pdf#page=7"
    },
    "oedb-629": {
      setup: "Face a high pulley, take a rope end in each hand, and hinge slightly at your hips.",
      movement: "Sweep the rope toward your thighs with long arms, then guide it back up.",
      check: "Keep your torso steady and your elbow angle nearly fixed.",
      publisher: "Catalyst Athletics",
      url: "https://www.catalystathletics.com/exercise/907/Straight-Arm-Pulldown/"
    },
    "oedb-805": {
      setup: "Face a high pulley and grip both rope ends with your elbows bent beside your ribs.",
      movement: "Straighten your elbows to press down, let the rope ends separate, then slowly bend your elbows again.",
      check: "Keep your upper arms beside your ribs and your wrists in line with your forearms.",
      publisher: "Carle Health & Fitness Center",
      url: "https://www.carlehealthfitness.com/2021/05/18/tricep-pushdown-tips-tricks/"
    },
    "openbody-bench-press-barbell-incline-0e820dd91a": {
      setup: "Lie back on an incline bench with your feet planted and grip the bar just wider than your shoulders.",
      movement: "Lower the bar toward your upper chest and press it back over your shoulders.",
      check: "Keep your shoulder blades against the pad and limit arching through your lower back.",
      publisher: "National Academy of Sports Medicine",
      url: "https://www.nasm.org/resource-center/exercise-library/incline-barbell-bench-press"
    },
    "oedb-1725": {
      setup: "Sit tall with feet supported and set the seat so the handles are near shoulder height.",
      movement: "Draw both handles toward you, then let your arms straighten slowly.",
      check: "Keep your torso upright and your wrists lined up with your forearms.",
      publisher: "American Council on Exercise",
      url: "https://www.acefitness.org/resources/everyone/exercise-library/168/seated-row/"
    },
    "openbody-pull-up-band-assisted-3e8addc4e3": {
      setup: "Secure a long loop band to the bar, hold the bar palms forward, and place one foot securely in the loop.",
      movement: "Draw your elbows toward your ribs until your chin clears the bar, then lower to straight arms.",
      check: "Keep your body steady and lower under control between reps.",
      publisher: "National Academy of Sports Medicine",
      url: "https://www.nasm.org/resource-center/exercise-library/band-assisted-pull-up"
    },
    "openbody-cat-cow": {
      setup: "Start on hands and knees with wrists below shoulders and knees below hips.",
      movement: "Breathe in as you lift your chest and tip your pelvis up, then breathe out as you tuck your pelvis and round your back.",
      check: "Move slowly through your spine and keep your neck long as your gaze shifts.",
      publisher: "Cleveland Clinic",
      url: "https://health.clevelandclinic.org/cat-cow-stretch"
    },
    "oedb-2496": {
      setup: "Face a wall at arm’s length and place your palms flat at chest height.",
      movement: "Bend your elbows to bring your chest toward the wall, then press back to straight arms.",
      check: "Keep your body in one line and let your elbows point back near your sides.",
      publisher: "NHS",
      url: "https://www.nhs.uk/live-well/exercise/strength-exercises/"
    },
    "oedb-386": {
      setup: "Start in a high plank with your thumbs and index fingers forming a diamond beneath your chest.",
      movement: "Bend your elbows back to lower your chest toward your hands, then press back to straight arms.",
      check: "Raise and lower your shoulders and hips together.",
      publisher: "Cleveland Clinic",
      url: "https://health.clevelandclinic.org/how-to-do-a-push-up"
    },
    "oedb-1239": {
      setup: "Place your hands on a wall and step one foot back with its heel planted.",
      movement: "Bend the front knee and ease your hips forward until you feel a gentle stretch in the rear calf.",
      check: "Keep your back knee straight and your back heel on the floor as you hold.",
      publisher: "American Academy of Orthopaedic Surgeons",
      url: "https://www.orthoinfo.org/globalassets/pdfs/foot-and-ankle-conditioning-program---2025.pdf#page=2"
    },
    "oedb-1407": {
      setup: "Stand with your feet wide apart and your toes turned slightly outward.",
      movement: "Sit over one foot as the other leg stays straight, then stand tall and switch sides.",
      check: "Let your bent knee follow its toes and keep both heels down, allowing the straight-leg toes to lift.",
      publisher: "Catalyst Athletics",
      url: "https://www.catalystathletics.com/exercise/584/Cossack-Squat/"
    },
    "oedb-988": {
      setup: "Rest the top of your rear foot on a sturdy chair and plant your front foot well ahead of it.",
      movement: "Bend your front hip and knee to lower, then drive through your front foot to rise.",
      check: "Keep the whole front foot down and guide your knee in the same direction as your toes.",
      publisher: "Rutgers Exercise Is Medicine",
      url: "https://eim-oc.rutgers.edu/images/PDFs/Simple_Effective_Program_for_All.pdf#page=3"
    },
    "fitnesslog-standing-band-biceps-curl": {
      setup: "Stand over the center of a long band with both feet pinning it down and hold one end in each hand.",
      movement: "Curl both hands toward your shoulders with an underhand grip, then lower slowly.",
      check: "Keep your upper arms beside your ribs and your torso steady.",
      publisher: "Northern Illinois University Vision Program",
      url: "https://www.niuvisionprogram.com/fitness-resources/banded-workout-program"
    },
    "fitnesslog-band-resisted-push-up": {
      setup: "Set a long band across your upper back and pin it securely under both palms in a high plank.",
      movement: "Bend your elbows to bring your chest toward the floor, then press back up against the band.",
      check: "Move your shoulders and hips together while keeping your head in line with your spine.",
      publisher: "UC Berkeley University Health Services",
      url: "https://uhs.berkeley.edu/sites/default/files/wellness-resistancebandexercises.pdf#page=2"
    },
    "oedb-1640": {
      setup: "Stand with feet about shoulder-width apart and hold a dumbbell at each shoulder with your elbows pointing forward.",
      movement: "Lower by bending at your hips and knees, then push through both feet to stand.",
      check: "Keep your heels planted and your elbows lifted so the weights stay near your shoulders.",
      publisher: "National Academy of Sports Medicine",
      url: "https://www.nasm.org/resource-center/exercise-library/dumbbell-front-squat"
    },
    "oedb-206": {
      setup: "Clear a path and stand with one dumbbell hanging at each side.",
      movement: "Step forward and lower your back knee toward the floor, then rise through the front foot and step forward with the other leg.",
      check: "Keep your torso tall and let the forward knee track in line with its foot.",
      publisher: "Fire Rescue Fitness",
      url: "https://firerescuefitness.com/wp-content/uploads/2017/11/Ladder-Two-Workout-printed-version-11-1-2017-revised.pdf#page=61"
    },
    "oedb-1698": {
      setup: "Hold the barbell with palms down. Soften your knees and hinge forward at the hips.",
      movement: "Pull the bar toward your belly button, then lower it until your arms are straight.",
      check: "Keep your back neutral and hold the same torso angle as you row.",
      publisher: "American Council on Exercise",
      url: "https://www.acefitness.org/resources/everyone/exercise-library/12/bent-over-row/"
    },
    "oedb-1969": {
      setup: "Face a high pulley. Hold a single handle palm down with your elbow bent beside your ribs.",
      movement: "Straighten your elbow to push the handle down, then let it rise slowly.",
      check: "Keep your upper arm and torso steady through the press and return.",
      publisher: "Catalyst Athletics",
      url: "https://www.catalystathletics.com/exercise/900/Single-Arm-Tricep-Pushdown/"
    },
    "oedb-95": {
      setup: "Face a low pulley with a short bar attached. Grip it with both palms up and step back slightly.",
      movement: "Bend your elbows to curl the bar toward your chest, then lower it smoothly.",
      check: "Keep your elbows near your sides and your torso steady as the bar moves.",
      publisher: "StrengthLog",
      url: "https://www.strengthlog.com/cable-curl-with-bar/"
    },
    "oedb-1593": {
      setup: "Set the Smith machine's safety stops and place the bar across your upper back. Stagger your feet with your rear heel lifted.",
      movement: "Bend both knees to lower, then press through your front foot to rise. Secure the bar before changing legs.",
      check: "Keep both feet in place and let your front knee follow your toes.",
      publisher: "REP Fitness",
      url: "https://repfitness.com/blogs/guides/smith-machine-squat"
    },
    "openbody-calf-raise-seated-machine-b758a40b85": {
      setup: "Sit with the balls of both feet on the platform and the pads resting on your thighs just above your knees.",
      movement: "Lower your heels slowly, then press through the balls of your feet to lift them.",
      check: "Keep your forefeet planted and your knees bent as your ankles move.",
      publisher: "Cybex",
      url: "https://kb.cybexintl.com/Owners_Manuals/Strength/16212-999-4.pdf#page=10"
    },
    "fitnesslog-forward-step-down-heel-tap": {
      setup: "Stand near the front of a stable low step with one foot planted. Reach the other foot out in front.",
      movement: "Slowly bend the supporting knee until the opposite heel touches the floor. Use the leg on the step to return to standing.",
      check: "Keep the supporting foot flat and the knee in line with its toes. Touch down lightly with the free heel.",
      publisher: "Royal National Orthopaedic Hospital",
      url: "https://www.rnoh.nhs.uk/patients-and-visitors/patient-information-guides/functional-fitness-exercise-pack"
    }
  };

  for (const guide of Object.values(guides)) Object.freeze(guide);
  window.FitnessExerciseGuides = Object.freeze({
    get(id) { return Object.hasOwn(guides, id) ? guides[id] : undefined; }
  });
})();
